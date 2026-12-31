#!/usr/bin/env python3
"""Window resolution, incremental diffing, alert policy and evidence ledger.

The engine is a pure function of (state, policy, supplied material).  It never
reads the clock, never touches the network, and produces the same bundle for
the same inputs so that a re-run is byte-identical and therefore idempotent.
"""

from __future__ import annotations

import copy

from identity import (
    build_chain,
    cluster_window,
    node_role,
    record_fingerprint,
    stage_index,
    work_status,
)
from normalize import (
    add_days,
    content_hash,
    ensure_utc,
    in_window,
    iso_z,
    parse_instant,
    sha256_text,
    token_set,
    window_id_for,
)
from snapshot import plan_id_for

SEVERITY_RANK = {"info": 0, "low": 1, "normal": 2, "high": 3, "critical": 4}
RANK_SEVERITY = {v: k for k, v in SEVERITY_RANK.items()}

DEFAULT_POLICY = {
    "min_severity": "normal",
    "alert_mode": "digest",
    "digest_window_hours": 24,
    "cooldown_hours": 24,
    "max_alerts_per_window": 25,
    "suppress_types": ["duplicate_source_addition", "metadata_update"],
    "escalate_on_severity_increase": True,
    "late_index_threshold_days": 90,
    "lookback_hours": 0,
    "fuzzy_title_threshold": 0.92,
    "quiet_hours": None,
}

EVENT_TYPES = (
    "new_work",
    "revised_preprint",
    "preprint_posted",
    "preprint_to_published",
    "new_published_version",
    "correction",
    "retraction",
    "metadata_update",
    "duplicate_source_addition",
    "late_index_backfill",
    "retry_backfill",
    "no_change",
)

BASE_SEVERITY = {
    "new_work": "normal",
    "revised_preprint": "low",
    "preprint_posted": "low",
    "preprint_to_published": "high",
    "new_published_version": "normal",
    "correction": "high",
    "retraction": "critical",
    "metadata_update": "info",
    "duplicate_source_addition": "info",
    "late_index_backfill": "low",
    "retry_backfill": "low",
    "no_change": "info",
}


def normalize_policy(policy):
    merged = dict(DEFAULT_POLICY)
    for key, value in (policy or {}).items():
        if value is None:
            continue
        merged[key] = value
    if merged["min_severity"] not in SEVERITY_RANK:
        merged["min_severity"] = DEFAULT_POLICY["min_severity"]
    if merged["alert_mode"] not in ("digest", "immediate"):
        merged["alert_mode"] = "digest"
    merged["lookback_hours"] = float(merged["lookback_hours"] or 0)
    merged["late_index_threshold_days"] = float(
        merged["late_index_threshold_days"] or 0)
    merged["cooldown_hours"] = float(merged["cooldown_hours"] or 0)
    merged["max_alerts_per_window"] = max(
        1, int(merged["max_alerts_per_window"] or 25))
    merged["suppress_types"] = list(merged.get("suppress_types") or [])
    return merged


def policy_digest(policy):
    return "pol_" + sha256_text(content_hash(policy))[:16]


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

def build_windows(subscription, window_materials, warnings):
    """Merge declared windows with windows discovered on the supplied material."""
    declared = []
    for item in subscription.get("windows") or []:
        if isinstance(item, dict):
            start, end = item.get("start"), item.get("end")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            start, end = item
        else:
            continue
        start_instant, start_precision, _ = parse_instant(start)
        end_instant, end_precision, _ = parse_instant(end)
        if start_instant is None or end_instant is None:
            warnings.append({"kind": "declared_window_unparsed",
                             "start": str(start), "end": str(end)})
            continue
        if start_precision in ("year", "month") or end_precision in ("year", "month"):
            warnings.append({"kind": "declared_window_too_coarse",
                             "start": str(start), "end": str(end)})
            continue
        declared.append({"start": start_instant, "end": end_instant,
                         "basis": "subscription:declared"})
    plan = subscription.get("window_plan") or {}
    if plan and not declared:
        start_instant, _, _ = parse_instant(plan.get("start"))
        step = float(plan.get("step_hours") or 0)
        count = int(plan.get("count") or 0)
        if start_instant is not None and step > 0 and count > 0:
            for index in range(count):
                window_start = start_instant + _hours(index * step)
                declared.append({"start": window_start,
                                 "end": window_start + _hours(step),
                                 "basis": "subscription:window_plan"})

    by_id = {}
    for window in declared:
        window["window_id"] = window_id_for(window["start"], window["end"])
        window.setdefault("basis", "subscription:declared")
        window["materials"] = []
        window["declared"] = True
        by_id[window["window_id"]] = window

    for entry in window_materials:
        info = entry.get("window")
        if not info:
            continue
        wid = window_id_for(info["start"], info["end"])
        window = by_id.get(wid)
        if window is None:
            window = {
                "window_id": wid,
                "start": info["start"],
                "end": info["end"],
                "basis": info["basis"],
                "materials": [],
                "declared": False,
            }
            by_id[wid] = window
            if declared:
                warnings.append({
                    "kind": "undeclared_window_adopted",
                    "window_id": wid,
                    "basis": info["basis"],
                    "note": "material declares a window the subscription did "
                            "not list; it is adopted and reported rather than "
                            "silently dropped",
                })
        window["materials"].append(entry)
        if info.get("basis", "").startswith("material:"):
            window["basis"] = window.get("basis", "") or info["basis"]

    return enrich_windows(by_id.values(), subscription, warnings)


def enrich_windows(windows, subscription, warnings):
    """Add derived fields (ISO bounds, lookback, gaps) to window dicts.

    Shared by declared/planned windows and by the fallback window derived from
    observed indexing instants, so every window downstream has the same shape.
    """
    windows = sorted(windows, key=lambda w: (w["start"], w["end"]))
    for index, window in enumerate(windows):
        window["start_iso"] = iso_z(window["start"])
        window["end_iso"] = iso_z(window["end"])
        window["duration_hours"] = round(
            (window["end"] - window["start"]).total_seconds() / 3600.0, 3)
        lookback = float(subscription.get("policy", {}).get("lookback_hours", 0) or 0)
        window["lookback_hours"] = lookback
        window["effective_start"] = add_days(window["start"], 0) - _hours(lookback)
        window["effective_start_iso"] = iso_z(window["effective_start"])
        if index:
            previous = windows[index - 1]
            gap = (window["start"] - previous["end"]).total_seconds()
            window["gap_from_previous_seconds"] = gap
            if gap > 0:
                warnings.append({
                    "kind": "window_gap",
                    "after": previous["window_id"],
                    "before": window["window_id"],
                    "gap_seconds": gap,
                    "note": "no material covers this interval; late-indexed rows "
                            "inside the gap are only recoverable if a later "
                            "snapshot re-supplies them",
                })
            elif gap < 0:
                warnings.append({
                    "kind": "window_overlap",
                    "after": previous["window_id"],
                    "before": window["window_id"],
                    "overlap_seconds": -gap,
                    "note": "overlapping windows are allowed; the same record is "
                            "deduplicated by content fingerprint",
                })
        else:
            window["gap_from_previous_seconds"] = None
    return windows


def _hours(value):
    import datetime as _dt
    return _dt.timedelta(hours=float(value))


# ---------------------------------------------------------------------------
# Records for one window
# ---------------------------------------------------------------------------

def records_for_window(records, window, state):
    """Split a window's records into members, lookback-only and outside rows.

    Membership is decided on the record's own indexing instant when the source
    supplied one; otherwise the record inherits the material's declared window.
    A row that is merely re-supplied by a cumulative export is ``outside_window``
    and produces no event.
    """
    members, lookback_only, outside = [], [], []
    for record in records:
        if record.get("malformed"):
            record["window_membership"] = "malformed_member"
            members.append(record)
            continue
        if record.get("retry_batch_member"):
            record["window_membership"] = "retry_batch"
            members.append(record)
            continue
        indexed = record.get("indexed_at")
        basis = record.get("indexed_basis") or ""
        if indexed is not None and basis.startswith("record:"):
            if not in_window(indexed, window["start"], window["end"]):
                if in_window(indexed, window["effective_start"], window["start"]):
                    record["window_membership"] = "lookback_overlap"
                    lookback_only.append(record)
                else:
                    record["window_membership"] = "outside_window"
                    outside.append(record)
                continue
        record["window_membership"] = "member"
        members.append(record)
    return members, lookback_only, outside


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def _family_chain(cluster, prior):
    """Version chain of the whole work family, not just this window's nodes.

    A window that only carries a correction or a revised preprint must still
    show the earlier preprint and published nodes, and must not regress the
    work status to `preprint_only` because those older nodes are absent from
    today's snapshot.
    """
    nodes = list(cluster["nodes"])
    if prior:
        seen = {node.get("fingerprint") for node in nodes}
        for node in prior.get("nodes") or []:
            if node.get("fingerprint") in seen:
                continue
            nodes.append(node)
            seen.add(node.get("fingerprint"))
    return build_chain({"nodes": nodes})


def derive_events(clusters, state, window, policy, lookback_records,
                  retry_sources, stream_counts):
    events = []
    cluster_reports = []
    prior_works = state.get("works", {})
    late_days = float(policy["late_index_threshold_days"])

    for cluster in clusters:
        uid = cluster["work_uid"]
        prior = prior_works.get(uid)
        known_fps = set(prior.get("node_fingerprints") or []) if prior else set()
        known_keys = set(prior.get("strong_keys") or []) if prior else set()
        new_nodes = [n for n in cluster["nodes"] if n["fingerprint"] not in known_fps]
        chain = _family_chain(cluster, prior)
        status = work_status(chain)
        prior_status = prior.get("status") if prior else None

        cluster_events = []
        if prior is None:
            if cluster["nodes"]:
                cluster_events.append(_make_event(
                    "new_work", cluster, chain, status,
                    [n["record_id"] for n in cluster["nodes"]],
                    window, policy, prior_status=None,
                    lookback_records=lookback_records,
                    retry_sources=retry_sources))
        else:
            new_by_role = {}
            for node in new_nodes:
                new_by_role.setdefault(node["role"], []).append(node)
            retraction_nodes = new_by_role.pop("retraction", [])
            correction_nodes = new_by_role.pop("correction", [])
            published_nodes = new_by_role.pop("primary_version", [])
            preprint_nodes = new_by_role.pop("preprint_version", [])
            commentary_nodes = new_by_role.pop("commentary", [])
            other_nodes = new_by_role.pop("related_update", [])

            if retraction_nodes:
                cluster_events.append(_make_event(
                    "retraction", cluster, chain, status,
                    [n["record_id"] for n in retraction_nodes], window, policy,
                    prior_status, lookback_records, retry_sources))
            if correction_nodes:
                cluster_events.append(_make_event(
                    "correction", cluster, chain, status,
                    [n["record_id"] for n in correction_nodes], window, policy,
                    prior_status, lookback_records, retry_sources))
            if published_nodes:
                prior_max_preprint = _max_preprint_version(prior)
                if prior_status == "preprint_only" or (
                        prior_max_preprint and not prior.get("has_published")):
                    event_type = "preprint_to_published"
                elif any(_same_strong_key(n, known_keys) for n in published_nodes):
                    event_type = "metadata_update"
                else:
                    event_type = "new_published_version"
                cluster_events.append(_make_event(
                    event_type, cluster, chain, status,
                    [n["record_id"] for n in published_nodes], window, policy,
                    prior_status, lookback_records, retry_sources))
            if preprint_nodes:
                prior_version = _max_preprint_version(prior)
                new_versions = [n.get("arxiv_version") or 1 for n in preprint_nodes]
                if prior_version and max(new_versions) > prior_version:
                    event_type = "revised_preprint"
                elif prior_version:
                    event_type = "duplicate_source_addition"
                else:
                    event_type = "preprint_posted"
                cluster_events.append(_make_event(
                    event_type, cluster, chain, status,
                    [n["record_id"] for n in preprint_nodes], window, policy,
                    prior_status, lookback_records, retry_sources))
            if commentary_nodes or other_nodes:
                nodes = commentary_nodes + other_nodes
                if any(_same_strong_key(n, known_keys) for n in nodes):
                    event_type = "duplicate_source_addition"
                else:
                    event_type = "metadata_update"
                cluster_events.append(_make_event(
                    event_type, cluster, chain, status,
                    [n["record_id"] for n in nodes], window, policy,
                    prior_status, lookback_records, retry_sources))
            if not cluster_events and new_nodes:
                # Same role and version as a known node, but a new supplying source.
                event = _make_event(
                    "duplicate_source_addition", cluster, chain, status,
                    [n["record_id"] for n in new_nodes], window, policy,
                    prior_status, lookback_records, retry_sources)
                cluster_events.append(event)

        for event in cluster_events:
            if event["timing"]["late_index"] and event["event_type"] in (
                    "new_work", "new_published_version", "preprint_to_published"):
                event["underlying_event_type"] = event["event_type"]
                event["event_type"] = "late_index_backfill"
                event["severity"] = "low"
                event["notes"].append(
                    "publication date precedes the window by more than "
                    "%d days; this is a late indexing event, not a newly "
                    "published article" % int(late_days))
            if event.get("retry_sources") \
                    and event["event_type"] in ("new_work", "new_published_version",
                                                 "preprint_posted", "revised_preprint",
                                                 "preprint_to_published"):
                event["underlying_event_type"] = event["event_type"]
                event["event_type"] = "retry_backfill"
                event["timing"]["newly_published"] = False
                event["newly_published_claim"] = False
                event["severity"] = "low"
                event["notes"].append(
                    "recovered by a retry of a previously failed source window; "
                    "it is reported as a backfill so that a service outage is "
                    "never presented as a fresh publication")
            if event["sources"] and len(set(event["sources"])) > 1:
                event["notes"].append(
                    "the same change is corroborated by %d supplied sources; it "
                    "is reported once" % len(set(event["sources"])))
            events.append(event)

        cluster_reports.append({
            "work_uid": uid,
            "identity_origin": cluster["identity_origin"],
            "title": cluster["titles"][0] if cluster["titles"] else None,
            "status": status,
            "prior_status": prior_status,
            "new_record_ids": [n["record_id"] for n in new_nodes],
            "known_record_ids": [n["record_id"] for n in cluster["nodes"]
                                if n["fingerprint"] in known_fps],
            "requires_review": cluster["requires_review"],
            "event_ids": [e["event_id"] for e in cluster_events],
            "chain": chain,
        })

    # A window that produced nothing is still a valid, recorded window.
    if not events:
        events.append(_no_change_event(window, state, stream_counts))
    events.sort(key=lambda e: (stage_index(_role_for_type(e["event_type"])),
                               -SEVERITY_RANK[e["severity"]],
                               e["work_uid"], e["event_id"]))
    return events, cluster_reports


def _role_for_type(event_type):
    return {
        "retraction": "retraction",
        "correction": "correction",
        "preprint_to_published": "primary_version",
        "new_published_version": "primary_version",
        "new_work": "primary_version",
        "late_index_backfill": "primary_version",
        "revised_preprint": "preprint_version",
        "preprint_posted": "preprint_version",
        "metadata_update": "related_update",
        "duplicate_source_addition": "related_update",
        "retry_backfill": "primary_version",
        "no_change": "related_update",
    }.get(event_type, "related_update")


def _same_strong_key(node, known_keys):
    node_keys = set()
    if node.get("doi"):
        node_keys.add("doi:" + node["doi"])
    if node.get("arxiv_base"):
        node_keys.add("arxiv:" + node["arxiv_base"])
    if node.get("pmid"):
        node_keys.add("pmid:" + node["pmid"])
    if node.get("pmcid"):
        node_keys.add("pmcid:" + node["pmcid"])
    return bool(node_keys & set(known_keys))


def _max_preprint_version(prior):
    if not prior:
        return 0
    versions = [n.get("arxiv_version") or 0 for n in prior.get("nodes", [])
                if n.get("role") == "preprint_version"]
    return max(versions) if versions else 0


def _make_event(event_type, cluster, chain, status, record_ids, window, policy,
                prior_status, lookback_records, retry_sources):
    nodes = [n for n in cluster["nodes"] if n["record_id"] in set(record_ids)]
    primary = _primary_node(nodes)
    timing = _timing(primary, window, policy)
    sources = sorted({n["source_id"] for n in nodes})
    retry_node_sources = sorted({n["source_id"] for n in nodes
                                 if n.get("retry_batch_member")})
    event_id = "ev_" + content_hash({
        "work": cluster["work_uid"],
        "event_type": event_type,
        "window": window["window_id"],
        "nodes": sorted(n["fingerprint"] for n in nodes),
    })[:20]
    severity = BASE_SEVERITY.get(event_type, "normal")
    if event_type == "new_work" and status == "retracted":
        severity = "critical"
        event_type = "retraction"
        event_id = "ev_" + content_hash({
            "work": cluster["work_uid"],
            "event_type": event_type,
            "window": window["window_id"],
            "nodes": sorted(n["fingerprint"] for n in nodes),
        })[:20]
    notes = []
    if timing["relation"] == "before_window":
        notes.append("published before the window start and indexed inside it")
    if timing["relation"] == "after_window_end":
        notes.append("publication date falls after the window end "
                     "(ahead-of-print or a future-dated record)")
    if timing["relation"] == "unknown":
        notes.append("no usable publication instant was supplied; the event "
                     "makes no newly-published claim")
    if event_type == "new_work" and not (chain or {}).get("has_published"):
        notes.append("first observation of a preprint-only work; this is not a "
                     "peer-reviewed publication and it is not a newly published "
                     "journal article")
    if prior_status and prior_status != status:
        notes.append("work status changed from %s to %s" % (prior_status, status))
    return {
        "event_id": event_id,
        "event_type": event_type,
        "work_uid": cluster["work_uid"],
        "severity": severity,
        "window_id": window["window_id"],
        "window": [window["start_iso"], window["end_iso"]],
        "identity": {
            "title": cluster["titles"][0] if cluster["titles"] else None,
            "titles": cluster["titles"],
            "authors": cluster.get("authors") or [],
            "doi": primary.get("doi"),
            "arxiv": primary.get("arxiv"),
            "arxiv_version": primary.get("arxiv_version"),
            "pmid": primary.get("pmid"),
            "pmcid": primary.get("pmcid"),
            "venue": cluster.get("venue"),
            "year": cluster.get("year"),
            "identity_basis": cluster["identity_basis"],
            "nodes": [n["record_id"] for n in nodes],
        },
        "timing": timing,
        "work_status": status,
        "prior_work_status": prior_status,
        "version_chain": chain,
        "records": [n["record_id"] for n in nodes],
        "sources": sources,
        "retry_sources": retry_node_sources,
        "notes": notes,
        "first_observation": prior_status is None,
        "newly_published_claim": bool(
            timing["newly_published"] and (
                event_type in ("preprint_to_published", "new_published_version")
                or (event_type == "new_work"
                    and (chain or {}).get("has_published")))),
        "ledger_row_ids": [],
    }


def _primary_node(nodes):
    if not nodes:
        return {}
    ranked = sorted(nodes, key=lambda n: (-stage_index(n["role"]),
                                         -(n.get("version_rank") or 0),
                                         n["record_id"]))
    return ranked[0]


def _timing(node, window, policy):
    published = node.get("published_at")
    precision = node.get("published_precision")
    published_instant, _, rule = parse_instant(published) if published else (None, None, None)
    late_days = float(policy["late_index_threshold_days"])
    timing = {
        "indexed_at": node.get("indexed_at"),
        "indexed_basis": node.get("indexed_basis"),
        "published_at": iso_z(published_instant) if published_instant else None,
        "published_precision": precision,
        "published_rule": rule,
        "relation": "unknown",
        "late_index": False,
        "late_index_days": None,
        "newly_published": False,
        "basis": "no_publication_instant",
    }
    if published_instant is None:
        return timing
    if precision in ("year", "month"):
        timing["relation"] = "coarse_publication_date"
        timing["basis"] = "coarse_publication_date_%s" % precision
        # Anchoring for storage is not proof that a whole period is old.
        if published_instant >= window["end"]:
            timing.update(relation="after_window_end", basis="coarse_publication_date_after_window")
        elif published_instant < window["start"] and published_instant.year < 9999:
            advance_year = precision == "year" or published_instant.month == 12
            end_exclusive = published_instant.replace(
                year=published_instant.year + int(advance_year),
                month=1 if advance_year else published_instant.month + 1, day=1)
            if end_exclusive <= window["start"]:
                lag = (window["start"] - end_exclusive).total_seconds() / 86400.0
                timing.update(relation="before_window", basis="coarse_publication_date_before_window",
                              late_index=lag >= late_days,
                              late_index_days=int((window["start"] - published_instant).total_seconds()/86400),
                              lag_lower_exclusive_days=lag)
        return timing
    start, end = window["start"], window["end"]
    if in_window(published_instant, start, end):
        timing["relation"] = "in_window"
        timing["newly_published"] = True
        timing["basis"] = "publication_and_index_instant_in_window"
    elif published_instant < start:
        timing["relation"] = "before_window"
        lag_days = (start - published_instant).total_seconds() / 86400.0
        timing["late_index_days"] = int(lag_days)
        if lag_days > late_days:
            timing["late_index"] = True
            timing["basis"] = "late_indexed_old_publication"
        else:
            timing["basis"] = "published_shortly_before_window"
    else:
        timing["relation"] = "after_window_end"
        timing["basis"] = "publication_after_window_end"
    return timing


def _no_change_event(window, state, stream_counts):
    payload = {
        "work": "no_change",
        "event_type": "no_change",
        "window": window["window_id"],
    }
    return {
        "event_id": "ev_" + content_hash(payload)[:20],
        "event_type": "no_change",
        "work_uid": None,
        "severity": "info",
        "window_id": window["window_id"],
        "window": [window["start_iso"], window["end_iso"]],
        "identity": {"title": None, "nodes": []},
        "timing": {"relation": "not_applicable", "late_index": False,
                   "newly_published": False, "basis": "empty_window"},
        "work_status": "not_applicable",
        "prior_work_status": None,
        "version_chain": {"nodes": [], "edges": []},
        "records": [],
        "sources": sorted(stream_counts.get("sources") or []),
        "retry_sources": [],
        "notes": ["no new or changed work was found in this window; the "
                  "watermark still advances so the window is never re-scanned "
                  "as if it were unprocessed"],
        "first_observation": False,
        "newly_published_claim": False,
        "ledger_row_ids": [],
    }


# ---------------------------------------------------------------------------
# Alert policy
# ---------------------------------------------------------------------------

def decide_alerts(events, state, window, policy, deliveries_index):
    """Return per-event alert decisions plus the ordered alert set."""
    cooldowns = state.get("alert_cooldowns", {}) or {}
    min_rank = SEVERITY_RANK.get(policy["min_severity"], 2)
    decisions = []
    eligible = []
    window_end_iso = window["end_iso"]
    for event in events:
        decision = _alert_decision(event, policy, cooldowns, min_rank,
                                   deliveries_index)
        decisions.append(decision)
        if decision["decision"] == "alert":
            eligible.append(event)
    # -- supersession inside the window ------------------------------------
    by_work = {}
    for event in eligible:
        by_work.setdefault(event["work_uid"], []).append(event)
    superseded = {}
    for work_uid, work_events in sorted(by_work.items()):
        if len(work_events) < 2:
            continue
        ordered = sorted(work_events, key=lambda e: (
            -SEVERITY_RANK[e["severity"]],
            stage_index(_role_for_type(e["event_type"])),
            e["event_id"]))
        keeper = ordered[0]
        for other in ordered[1:]:
            superseded[other["event_id"]] = keeper["event_id"]
    for decision in decisions:
        if decision["decision"] != "alert":
            continue
        if decision["event_id"] in superseded:
            decision["decision"] = "suppress"
            decision["reason_code"] = "superseded_by_higher_severity_event"
            decision["superseded_by"] = superseded[decision["event_id"]]
            decision["rule_id"] = "alert.supersession"
    alerts = [e for e in events if _decision_for(e, decisions)["decision"] == "alert"]
    alerts.sort(key=lambda e: (-SEVERITY_RANK[e["severity"]],
                               e["work_uid"] or "",
                               e["event_id"]))
    return decisions, alerts, superseded


def _decision_for(event, decisions):
    for decision in decisions:
        if decision["event_id"] == event["event_id"]:
            return decision
    return {"decision": "suppress", "reason_code": "no_decision"}


def _alert_decision(event, policy, cooldowns, min_rank, deliveries_index):
    base = {
        "event_id": event["event_id"],
        "work_uid": event["work_uid"],
        "window_id": event["window_id"],
        "event_type": event["event_type"],
        "severity": event["severity"],
        "decision": "alert",
        "reason_code": "alerted",
        "rule_id": "alert.default",
        "cooldown_hours": policy["cooldown_hours"],
        "cooldown_until": None,
        "superseded_by": None,
        "delivery_key": None,
        "delivery_id": None,
        "notes": [],
    }
    if event["event_type"] in policy["suppress_types"]:
        base["decision"] = "suppress"
        base["reason_code"] = "suppressed_type"
        base["rule_id"] = "alert.suppressed_type"
        base["notes"].append("event type is listed in policy.suppress_types; "
                             "the evidence is still recorded")
        return base
    if event["event_type"] == "no_change":
        base["decision"] = "suppress"
        base["reason_code"] = "no_change_window"
        base["rule_id"] = "alert.no_change"
        return base
    rank = SEVERITY_RANK.get(event["severity"], 0)
    if rank < min_rank:
        base["decision"] = "suppress"
        base["reason_code"] = "below_min_severity"
        base["rule_id"] = "alert.threshold"
        base["notes"].append("severity %s is below policy.min_severity %s"
                             % (event["severity"], policy["min_severity"]))
        return base
    prior = cooldowns.get(event["work_uid"]) if event["work_uid"] else None
    if prior and policy["cooldown_hours"] > 0:
        last_end, _, _ = parse_instant(prior.get("last_alert_window_end"))
        current_start, _, _ = parse_instant(event["window"][0])
        if last_end is not None and current_start is not None:
            elapsed = (current_start - last_end).total_seconds() / 3600.0
            until = iso_z(add_days(last_end, policy["cooldown_hours"] / 24.0))
            base["cooldown_until"] = until
            if elapsed < policy["cooldown_hours"]:
                if (policy["escalate_on_severity_increase"]
                        and rank > int(prior.get("last_severity_rank", 0))):
                    base["reason_code"] = "cooldown_overridden_by_escalation"
                    base["rule_id"] = "alert.cooldown_escalation"
                    base["notes"].append(
                        "cooldown active but severity increased from %s to %s"
                        % (prior.get("last_severity"), event["severity"]))
                else:
                    base["decision"] = "suppress"
                    base["reason_code"] = "cooldown_active"
                    base["rule_id"] = "alert.cooldown"
                    base["notes"].append(
                        "the same work was delivered inside the cooldown window")
                    return base
    return base


def build_deliveries(alerts, decisions, state, window, policy, subscription_id):
    """Deterministic delivery ids with duplicate-delivery prevention."""
    deliveries_index = state.get("deliveries", {}) or {}
    chunk_size = policy["max_alerts_per_window"]
    windows_events = [e for e in alerts]
    chunks = [windows_events[i:i + chunk_size]
              for i in range(0, len(windows_events), chunk_size)] or []
    deliveries = []
    suppressed = {d["event_id"] for d in decisions if d["decision"] == "suppress"}
    for index, chunk in enumerate(chunks, 1):
        event_ids = sorted(e["event_id"] for e in chunk)
        delivery_key = "dlk_" + content_hash({
            "subscription": subscription_id,
            "window": window["window_id"],
            "chunk": index,
            "events": event_ids,
        })[:20]
        delivery_id = "dlv_" + content_hash({"key": delivery_key})[:20]
        duplicate = delivery_key in deliveries_index
        delivery = {
            "delivery_id": delivery_id,
            "delivery_key": delivery_key,
            "kind": "digest" if policy["alert_mode"] == "digest" else "instant",
            "chunk_index": index,
            "chunk_total": len(chunks),
            "window_id": window["window_id"],
            "window": [window["start_iso"], window["end_iso"]],
            "subscription_id": subscription_id,
            "event_ids": event_ids,
            "item_count": len(event_ids),
            "suppressed_in_window": len(suppressed),
            "previously_delivered": duplicate,
            "duplicate_delivery_prevented": duplicate,
            "created_for_window_end": window["end_iso"],
            "items": [_delivery_item(e) for e in sorted(
                chunk, key=lambda e: (-SEVERITY_RANK[e["severity"]],
                                      e["work_uid"] or "", e["event_id"]))],
        }
        for event_id in event_ids:
            for decision in decisions:
                if decision["event_id"] != event_id:
                    continue
                decision["delivery_key"] = delivery_key
                decision["delivery_id"] = delivery_id
                if duplicate:
                    decision["decision"] = "suppress"
                    decision["reason_code"] = "duplicate_delivery_prevented"
                    decision["rule_id"] = "alert.idempotent_delivery"
                    decision["notes"].append(
                        "this exact delivery key is already committed in the "
                        "subscription state, so no second notification is sent")
        deliveries.append(delivery)
    return deliveries


def _delivery_item(event):
    identity = event.get("identity") or {}
    timing = event.get("timing") or {}
    return {
        "event_id": event["event_id"],
        "event_type": event["event_type"],
        "severity": event["severity"],
        "work_uid": event["work_uid"],
        "title": identity.get("title"),
        "authors": identity.get("authors") or [],
        "doi": identity.get("doi"),
        "arxiv": identity.get("arxiv"),
        "pmid": identity.get("pmid"),
        "venue": identity.get("venue"),
        "year": identity.get("year"),
        "published_at": timing.get("published_at"),
        "published_precision": timing.get("published_precision"),
        "indexed_at": timing.get("indexed_at"),
        "newly_published_claim": event.get("newly_published_claim", False),
        "work_status": event.get("work_status"),
        "version_chain_stages": [node.get("stage")
                                 for node in (event.get("version_chain") or {}).get("nodes", [])],
        "sources": event.get("sources"),
        "evidence_rows": event.get("ledger_row_ids", []),
    }


def relevance_for(record, terms):
    """Deterministic, conservative lexical relevance of a supplied record.

    The organizer's query result is accepted as supplied; this only states how
    the record's own normalized title overlaps the declared subscription terms
    so that a reviewer can see a selection basis per result. It is **not** a
    topical judgement and it never filters a supplied row out of the candidate
    ledger.
    """
    declared = [t for t in (terms or []) if isinstance(t, str) and t.strip()]
    title_tokens = token_set(record.get("title") or "")
    if not declared:
        return {
            "matched_terms": [],
            "declared_terms": [],
            "score": None,
            "basis": "no_declared_terms",
            "note": "no subscription terms were declared, so no lexical "
                    "relevance is claimed; the organizer's query result is "
                    "accepted as supplied",
        }
    matched = []
    for term in declared:
        term_tokens = token_set(term)
        if term_tokens and term_tokens.issubset(title_tokens):
            matched.append(term)
    return {
        "matched_terms": matched,
        "declared_terms": declared,
        "score": round(len(matched) / float(len(declared)), 3),
        "basis": "declared_terms_vs_normalized_title_tokens",
        "note": "lexical overlap with the declared subscription terms, not a "
                "topical judgement; rows are never dropped for a low score",
    }


# ---------------------------------------------------------------------------
# Evidence ledger rows
# ---------------------------------------------------------------------------

def build_ledger_rows(window, records, clusters, events, decisions, deliveries,
                      checkpoint_rows, state_before, policy, terms=None):
    record_to_cluster = {}
    for cluster in clusters:
        for record in cluster["records"]:
            record_to_cluster[record["record_id"]] = cluster
    event_by_record = {}
    for event in events:
        for record_id in event["records"]:
            event_by_record.setdefault(record_id, []).append(event)
    decision_by_event = {d["event_id"]: d for d in decisions}
    delivery_by_event = {}
    for delivery in deliveries:
        for event_id in delivery["event_ids"]:
            delivery_by_event[event_id] = delivery
    rows = []
    for record in records:
        row_id = "lr_" + content_hash({
            "window": window["window_id"],
            "record": record.get("record_id"),
            "fp": record.get("raw_content_sha256"),
        })[:20]
        cluster = record_to_cluster.get(record["record_id"])
        related_events = event_by_record.get(record["record_id"], [])
        event_ids = [e["event_id"] for e in related_events]
        decision_refs = []
        delivery_refs = []
        for event_id in event_ids:
            decision = decision_by_event.get(event_id)
            if decision:
                decision_refs.append({
                    "event_id": event_id,
                    "decision": decision["decision"],
                    "reason_code": decision["reason_code"],
                    "rule_id": decision["rule_id"],
                })
            delivery = delivery_by_event.get(event_id)
            if delivery:
                delivery_refs.append({
                    "event_id": event_id,
                    "delivery_id": delivery["delivery_id"],
                    "delivery_key": delivery["delivery_key"],
                    "previously_delivered": delivery["previously_delivered"],
                })
        rows.append({
            "ledger_row_id": row_id,
            "row_kind": "record",
            "window_id": window["window_id"],
            "window": [window["start_iso"], window["end_iso"]],
            "window_basis": window.get("basis"),
            "material": record["material"],
            "source_id": record["source_id"],
            "source_status": "supplied",
            "query_plan_id": plan_id_for(record["source_id"], window["window_id"])
            if record.get("source_id") else None,
            "query_plan_pointer": ("query_plans.json#%s" % plan_id_for(
                record["source_id"], window["window_id"]))
            if record.get("source_id") else None,
            "raw_record_id": record["record_id"],
            "raw_content_sha256": record.get("raw_content_sha256"),
            "raw_snippet": record.get("raw_snippet"),
            "normalized": {
                "title": record.get("title"),
                "title_key": record.get("title_key"),
                "authors": record.get("authors") or [],
                "author_keys": record.get("author_keys") or [],
                "venue": record.get("venue"),
                "year": record.get("year"),
                "doi": record.get("doi"),
                "arxiv": record.get("arxiv"),
                "arxiv_version": record.get("arxiv_version"),
                "pmid": record.get("pmid"),
                "pmcid": record.get("pmcid"),
                "published_at": iso_z(record["published_at"])
                if record.get("published_at") else None,
                "published_precision": record.get("published_precision"),
                "indexed_at": iso_z(record["indexed_at"])
                if record.get("indexed_at") else None,
                "indexed_basis": record.get("indexed_basis"),
                "publication_type": record.get("publication_type"),
                "version_label": record.get("version_label"),
                "type_rule": record.get("type_rule"),
            },
            "identifier_ledger": record.get("identifier_ledger"),
            "field_states": record.get("field_states"),
            "window_membership": record.get("window_membership"),
            "identity": {
                "work_uid": cluster["work_uid"] if cluster else None,
                "identity_basis": cluster["identity_basis"] if cluster else None,
                "identity_origin": cluster["identity_origin"] if cluster else None,
                "node_role": node_role(record) if not record.get("malformed") else "malformed",
                "requires_review": cluster["requires_review"] if cluster else None,
                "pair_decisions": cluster["pair_decisions"] if cluster else [],
                "conflicts": cluster["conflicts"] if cluster else [],
                "rejected_identifiers": cluster["reviews"] if cluster else [],
            },
            "change_event": [{
                "event_id": event["event_id"],
                "event_type": event["event_type"],
                "severity": event["severity"],
                "newly_published_claim": event.get("newly_published_claim"),
                "late_index": (event.get("timing") or {}).get("late_index"),
            } for event in related_events],
            "alert_decision": decision_refs,
            "delivery": delivery_refs,
            "state_transition": {
                "watermark_before": state_before["watermarks"]["global"],
                "watermark_after": window["end_iso"],
                "window_status_before": state_before["windows"].get(
                    window["window_id"], {}).get("status", "unseen"),
                "window_status_after": "committed",
                "policy_digest": policy_digest(policy),
            },
            "malformed": record.get("malformed", False),
            "missing_fields": sorted(k for k, v in (record.get("field_states") or {}).items()
                                     if v in ("missing", "unknown_marker", "invalid")),
            "relevance": relevance_for(record, terms),
        })
    for checkpoint in checkpoint_rows:
        row_id = "lr_" + content_hash({
            "window": window["window_id"],
            "source": checkpoint["source_id"],
            "status": checkpoint["status"],
        })[:20]
        rows.append({
            "ledger_row_id": row_id,
            "row_kind": "source_checkpoint",
            "window_id": window["window_id"],
            "window": [window["start_iso"], window["end_iso"]],
            "window_membership": "not_applicable",
            "material": None,
            "source_id": checkpoint["source_id"],
            "source_status": checkpoint["status"],
            "raw_record_id": None,
            "identity": {"work_uid": None},
            "change_event": [],
            "alert_decision": [],
            "delivery": [],
            "failure": checkpoint,
            "state_transition": {
                "watermark_before": state_before["watermarks"]["global"],
                "watermark_after": window["end_iso"],
                "policy_digest": policy_digest(policy),
            },
        })
    return rows


def attach_ledger_ids(events, rows):
    by_event = {}
    for row in rows:
        for ref in row.get("change_event") or []:
            by_event.setdefault(ref["event_id"], []).append(row["ledger_row_id"])
    for event in events:
        event["ledger_row_ids"] = sorted(by_event.get(event["event_id"], []))


# ---------------------------------------------------------------------------
# State transition
# ---------------------------------------------------------------------------

def apply_window(state, window, clusters, events, decisions, deliveries,
                 checkpoints, input_fingerprint, run_at,
                 resolved_backfills=None):
    """Return a new state dict with this window committed."""
    new_state = copy.deepcopy(state)
    new_state["watermarks"]["global"] = _max_iso(
        new_state["watermarks"].get("global"), window["end_iso"])
    works = new_state.setdefault("works", {})
    for cluster in clusters:
        uid = cluster["work_uid"]
        prior = works.get(uid)
        chain = _family_chain(cluster, prior)
        status = work_status(chain)
        record = {
            "work_uid": uid,
            "identity_basis": cluster["identity_basis"] if not prior else prior.get(
                "identity_basis") or cluster["identity_basis"],
            "identity_history": (prior.get("identity_history", []) if prior else []),
            "title_keys": sorted(set((prior or {}).get("title_keys", []) +
                                     cluster["title_keys"])),
            "titles": _merge_list((prior or {}).get("titles", []), cluster["titles"]),
            "author_keys": sorted(set((prior or {}).get("author_keys", []) +
                                      cluster["author_keys"])),
            "strong_keys": sorted(set((prior or {}).get("strong_keys", []) +
                                      cluster["strong_keys"])),
            "doi_set": sorted(set((prior or {}).get("doi_set", []) + cluster["doi_set"])),
            "arxiv_bases": sorted(set((prior or {}).get("arxiv_bases", []) +
                                      cluster["arxiv_bases"])),
            "venues": _merge_list((prior or {}).get("venues", []),
                                  [cluster["venue"]] if cluster.get("venue") else []),
            "year": cluster.get("year") if not prior else prior.get("year"),
            "status": status,
            "has_published": bool(chain["has_published"]),
            "has_preprint": bool(chain["has_preprint"]),
            "has_correction": bool(chain["has_correction"]),
            "has_retraction": bool(chain["has_retraction"]),
            "first_window": (prior or {}).get("first_window") or window["window_id"],
            "last_window": window["window_id"],
            "nodes": _merge_nodes((prior or {}).get("nodes", []), cluster["nodes"]),
            "node_fingerprints": sorted(set(
                (prior or {}).get("node_fingerprints", []) +
                [n["fingerprint"] for n in cluster["nodes"]])),
            "event_ids": sorted(set((prior or {}).get("event_ids", []) +
                                    [e["event_id"] for e in events
                                     if e["work_uid"] == uid])),
            "requires_review": bool(cluster["requires_review"]),
            "reviews": _merge_review((prior or {}).get("reviews", []),
                                     cluster["reviews"]),
            "conflicts": _merge_review((prior or {}).get("conflicts", []),
                                       cluster["conflicts"]),
            "aliases": (prior or {}).get("aliases", []),
        }
        if prior and cluster["identity_basis"] not in (
                prior.get("identity_history") or []):
            record["identity_history"] = (prior.get("identity_history") or []) + [
                cluster["identity_basis"]]
        elif not prior:
            record["identity_history"] = [cluster["identity_basis"]]
        works[uid] = record
    for event in events:
        entry = new_state.setdefault("event_index", {}).setdefault(
            event["event_id"], {
                "event_id": event["event_id"],
                "event_type": event["event_type"],
                "work_uid": event["work_uid"],
                "severity": event["severity"],
                "first_window": window["window_id"],
                "last_window": window["window_id"],
                "delivery_ids": [],
                "newly_published_claim": event.get("newly_published_claim", False),
            })
        entry["last_window"] = window["window_id"]
        for delivery in deliveries:
            if event["event_id"] in delivery["event_ids"] and not delivery["previously_delivered"]:
                if delivery["delivery_id"] not in entry["delivery_ids"]:
                    entry["delivery_ids"].append(delivery["delivery_id"])
    for delivery in deliveries:
        if delivery["previously_delivered"]:
            continue
        new_state.setdefault("deliveries", {})[delivery["delivery_key"]] = {
            "delivery_id": delivery["delivery_id"],
            "delivery_key": delivery["delivery_key"],
            "window_id": delivery["window_id"],
            "event_ids": delivery["event_ids"],
            "item_count": delivery["item_count"],
            "kind": delivery["kind"],
            "chunk_index": delivery["chunk_index"],
            "chunk_total": delivery["chunk_total"],
            "committed_at": run_at,
        }
        for event_id in delivery["event_ids"]:
            event_entry = new_state["event_index"].get(event_id)
            if not event_entry:
                continue
            work = works.get(event_entry.get("work_uid") or "")
            severity = event_entry["severity"]
            if work is not None:
                new_state.setdefault("alert_cooldowns", {})[work["work_uid"]] = {
                    "last_alert_window_end": window["end_iso"],
                    "last_severity": severity,
                    "last_severity_rank": SEVERITY_RANK.get(severity, 0),
                }
    for checkpoint in checkpoints:
        source = checkpoint["source_id"]
        new_state.setdefault("source_checkpoints", {}).setdefault(source, [])
        new_state["source_checkpoints"][source].append({
            "window_id": window["window_id"],
            "status": checkpoint["status"],
            "raw_status": checkpoint.get("raw_status"),
            "records": checkpoint.get("records", 0),
            "records_in_window": checkpoint.get("records_in_window", 0),
            "error": checkpoint.get("error"),
            "next_action": checkpoint.get("next_action"),
            "at": run_at,
        })
        marks = new_state["watermarks"].setdefault("by_source", {}).setdefault(
            source, {"window_end": None, "last_success_window": None,
                     "last_failure_window": None, "pending_backfill_from": None})
        if checkpoint["status"] in ("ok", "empty",
                                    "supplied_no_in_window_rows"):
            marks["window_end"] = _max_iso(marks.get("window_end"), window["end_iso"])
            marks["last_success_window"] = window["window_id"]
        elif checkpoint["status"] in ("failed", "denied", "partial"):
            marks["last_failure_window"] = window["window_id"]
            marks["pending_backfill_from"] = _min_iso(
                marks.get("pending_backfill_from"), window["start_iso"])
        elif checkpoint["status"] == "absent_in_window":
            pass
    resolved_keys = {(item.get("source_id"), item.get("window_id"))
                     for item in (resolved_backfills or [])}
    pending = [item for item in new_state.get("pending_backfill", [])
               if item.get("window_id") != window["window_id"]
               and (item.get("source_id"), item.get("window_id"))
               not in resolved_keys]
    for item in resolved_backfills or []:
        marks = new_state["watermarks"].setdefault("by_source", {}).setdefault(
            item.get("source_id"), {"window_end": None,
                                    "last_success_window": None,
                                    "last_failure_window": None,
                                    "pending_backfill_from": None})
        remaining = [p for p in pending
                     if p.get("source_id") == item.get("source_id")]
        marks["pending_backfill_from"] = min(
            (p.get("from") for p in remaining if p.get("from")), default=None)
    for checkpoint in checkpoints:
        if checkpoint["status"] in ("failed", "denied", "partial"):
            pending.append({
                "source_id": checkpoint["source_id"],
                "window_id": window["window_id"],
                "from": window["start_iso"],
                "to": window["end_iso"],
                "reason": checkpoint.get("error") or checkpoint["status"],
                "created_at": run_at,
            })
    new_state["pending_backfill"] = pending
    new_state["windows"][window["window_id"]] = {
        "window_id": window["window_id"],
        "start": window["start_iso"],
        "end": window["end_iso"],
        "basis": window.get("basis"),
        "status": "committed",
        "event_count": sum(1 for event in events
                           if event.get("event_type") != "no_change"),
        "operational_event_count": len(events),
        "alert_count": sum(1 for d in decisions if d["decision"] == "alert"),
        "suppressed_count": sum(1 for d in decisions if d["decision"] == "suppress"),
        "delivery_ids": [d["delivery_id"] for d in deliveries
                         if not d["previously_delivered"]],
        "input_fingerprint": input_fingerprint,
        "committed_at": run_at,
        "revision": 1,
        "requires_review": any(c["requires_review"] for c in clusters),
        "partial_sources": [c["source_id"] for c in checkpoints
                            if c["status"] in ("failed", "denied", "partial")],
    }
    counters = new_state.setdefault("counters", {})
    counters["windows_committed"] = int(counters.get("windows_committed") or 0) + 1
    counters["events_total"] = int(counters.get("events_total") or 0) + sum(
        1 for event in events if event.get("event_type") != "no_change")
    counters["operational_events_total"] = int(
        counters.get("operational_events_total") or 0) + len(events)
    counters["alerts_total"] = int(counters.get("alerts_total") or 0) + sum(
        1 for decision in decisions if decision["decision"] == "alert")
    counters["suppressed_total"] = int(
        counters.get("suppressed_total") or 0) + sum(
            1 for decision in decisions if decision["decision"] == "suppress")
    counters["deliveries_total"] = int(
        counters.get("deliveries_total") or 0) + sum(
            1 for delivery in deliveries if not delivery["previously_delivered"])
    new_state["state_version"] = int(new_state.get("state_version", 0)) + 1
    new_state["updated_at"] = run_at
    return new_state


def _merge_list(left, right):
    out = list(left or [])
    for value in right or []:
        if value and value not in out:
            out.append(value)
    return out


def _merge_nodes(existing, incoming):
    by_fp = {n["fingerprint"]: n for n in existing or []}
    for node in incoming or []:
        by_fp.setdefault(node["fingerprint"], node)
    return sorted(by_fp.values(), key=lambda n: (
        0 if n["role"] in ("preprint_version", "primary_version") else 1,
        n.get("version_rank") or 0,
        n.get("published_at") or "",
        n["record_id"]))


def _merge_review(existing, incoming):
    out = list(existing or [])
    seen = {content_hash(item) for item in out}
    for item in incoming or []:
        digest = content_hash(item)
        if digest not in seen:
            seen.add(digest)
            out.append(item)
    return out


def _max_iso(left, right):
    values = [v for v in (left, right) if v]
    if not values:
        return None
    return max(values, key=lambda v: parse_instant(v)[0] or _fallback_epoch())


def _min_iso(left, right):
    values = [v for v in (left, right) if v]
    if not values:
        return None
    return min(values, key=lambda v: parse_instant(v)[0] or _fallback_epoch())


def _fallback_epoch():
    import datetime as _dt
    return _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


# ---------------------------------------------------------------------------
# Source accounting for one window
# ---------------------------------------------------------------------------

def checkpoints_for_window(subscription, window, discovered_sources,
                           declared_status, record_counts, supplied_counts=None):
    """Per-source window accounting, including absent and failed sources."""
    supplied_counts = supplied_counts or {}
    rows = []
    requested = subscription.get("requested_sources") or subscription.get("sources") or []
    if isinstance(requested, dict):
        requested = list(requested.keys())
    requested = sorted({str(source) for source in requested} |
                       set(discovered_sources) | set(supplied_counts))
    for source in requested:
        declared = (declared_status or {}).get(source) or {}
        member_count = record_counts.get(source, 0)
        supplied = supplied_counts.get(source, 0)
        status = str(declared.get("status") or "").casefold()
        if status in ("failed", "denied", "timeout", "rate_limited", "partial",
                      "error"):
            mapped = {"timeout": "failed", "rate_limited": "failed",
                      "error": "failed"}.get(status, status)
            rows.append({
                "source_id": source,
                "status": mapped,
                "raw_status": status,
                "records": supplied,
                "records_in_window": member_count,
                "error": declared.get("error") or declared.get("message") or status,
                "next_action": declared.get("next_action") or (
                    "retry the same half-open range; the per-source watermark is "
                    "not advanced and a backfill range is queued"),
                "access_issue": declared.get("access_issue") or (
                    "source unavailable in the supplied snapshot"),
            })
            continue
        if member_count > 0:
            rows.append({
                "source_id": source,
                "status": "ok",
                "raw_status": declared.get("status") or "supplied",
                "records": supplied,
                "records_in_window": member_count,
                "error": None,
                "next_action": None,
                "access_issue": None,
            })
            continue
        if supplied > 0:
            rows.append({
                "source_id": source,
                "status": "supplied_no_in_window_rows",
                "raw_status": declared.get("status") or "supplied",
                "records": supplied,
                "records_in_window": 0,
                "error": None,
                "next_action": None,
                "access_issue": None,
            })
            continue
        if source in discovered_sources:
            rows.append({
                "source_id": source,
                "status": "empty",
                "raw_status": declared.get("status") or "supplied_empty",
                "records": 0,
                "records_in_window": 0,
                "error": None,
                "next_action": None,
                "access_issue": None,
            })
            continue
        rows.append({
            "source_id": source,
            "status": "absent_in_window",
            "raw_status": declared.get("status"),
            "records": 0,
            "records_in_window": 0,
            "error": declared.get("error"),
            "next_action": declared.get("next_action") or (
                "no rows were supplied for this source in this window; this is "
                "a coverage gap in the supplied snapshot, not an absence of "
                "papers in the world"),
            "access_issue": None,
        })
    rows.sort(key=lambda row: row["source_id"])
    return rows
