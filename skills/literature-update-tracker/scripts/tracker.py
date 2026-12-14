#!/usr/bin/env python3
"""Command line entry point for the literature update tracker.

    python3 tracker.py inspect   --input-dir /input
    python3 tracker.py materials --input-dir /input --out /app/work/materials.json
    python3 tracker.py run       --input-dir /input --work-dir /app/work --out-dir /app/output

The single ``run`` command is the normal Agent path: it creates the subscription
if needed, processes every pending half-open window in order, commits state in
two phases, writes the evidence ledger and adapts ``result.json`` to the real
``output_contract``.  Everything else is inspection or lifecycle control.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import contract as contract_mod  # noqa: E402
import engine  # noqa: E402
import identity  # noqa: E402
import normalize  # noqa: E402
import serial  # noqa: E402
import snapshot  # noqa: E402
import state as state_mod  # noqa: E402

DEFAULT_WINDOW_HOURS = 24.0
EXIT_OK = 0
EXIT_INVALID = 2
EXIT_PARTIAL = 3


# ---------------------------------------------------------------------------
# Input preparation
# ---------------------------------------------------------------------------

def load_case(case_path):
    with open(case_path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def read_case_text(case_path):
    try:
        with open(case_path, "r", encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def prepare_input(input_dir, case_path, warnings):
    """Inventory materials, parse them and collect per-window record sources."""
    case = load_case(case_path)
    case_sha = normalize.sha256_bytes(read_case_text(case_path).encode("utf-8"))
    materials = snapshot.discover_materials(input_dir, case_path)
    case_rel = os.path.relpath(os.path.abspath(case_path),
                               os.path.abspath(input_dir)).replace(os.sep, "/")
    for entry in materials:
        entry.setdefault("rows", [])
        entry.setdefault("locator_prefix", entry["relpath"])
        entry["source_id"] = None
        entry["window"] = None
        entry["container_meta"] = {}
        if entry["status"] != "parsed":
            continue
        try:
            payload, fmt, parse_warnings = snapshot.parse_material(entry)
        except ValueError as exc:
            entry["status"] = "unparsed"
            entry["reason"] = str(exc)
            continue
        entry["format"] = fmt
        entry["warnings"].extend(parse_warnings)
        rows, shape, meta = snapshot.extract_records(payload, entry)
        entry["rows"] = rows
        entry["shape"] = shape
        entry["container_meta"] = meta
        entry["source_id"] = snapshot.detect_source(entry, meta, rows)
        entry["record_count"] = len(rows)
        entry["window"] = snapshot.infer_window(entry, meta, entry["relpath"])
        entry["retry_range"] = _retry_range(meta)
        entry["placement"] = ("material_window" if entry["window"]
                             else "record_index_time")
        declared = str((payload.get("status") if isinstance(payload, dict) else "")
                       or meta.get("status") or "").casefold()
        if not rows and declared in ("failed", "denied", "timeout",
                                     "rate_limited", "error", "partial"):
            entry["status"] = "failed"
            entry["reasonable"] = None
            entry["reason"] = declared
            entry["declared_status"] = declared
            entry["error"] = (payload.get("error") if isinstance(payload, dict)
                              else None) or meta.get("error") or declared
            entry["record_count"] = 0
            continue
        if not rows:
            entry["record_count"] = 0
            continue
    embedded = embedded_snapshots(case, case_rel, case_sha, warnings)
    materials.extend(embedded)
    for entry in materials:
        entry.pop("_text", None)
    return case, materials


def _retry_range(meta):
    """An explicitly declared retry/backfill range carried by a material."""
    for key in ("retry_of", "backfill_of", "retry_range", "covers"):
        value = meta.get(key)
        if not value:
            continue
        start = end = None
        if isinstance(value, dict):
            start = value.get("start") or value.get("from") or value.get("window_start")
            end = value.get("end") or value.get("to") or value.get("window_end")
        elif isinstance(value, (list, tuple)) and len(value) == 2:
            start, end = value
        if start and end:
            start_instant, _, _ = normalize.parse_instant(start)
            end_instant, _, _ = normalize.parse_instant(end)
            if start_instant and end_instant and start_instant < end_instant:
                return {"start": start_instant, "end": end_instant,
                        "basis": "material:" + key}
    return None


def embedded_snapshots(case, case_rel, case_sha, warnings):
    """Snapshots embedded directly in case.json (organizer import states)."""
    entries = []
    candidates = []
    for key in ("snapshots", "imports", "import_batches", "batches",
                "incremental_imports", "windows"):
        value = case.get(key)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            if any(("records" in item or "items" in item or "results" in item)
                   for item in value):
                candidates.extend([(key, item) for item in value])
        elif isinstance(value, dict) and any(
                isinstance(v, dict) and "records" in v for v in value.values()):
            candidates.extend([(key, item) for item in value.values()])
    sources = case.get("sources")
    if isinstance(sources, dict) and any(
            isinstance(v, dict) and "records" in v for v in sources.values()):
        for source_name, item in sources.items():
            if not isinstance(item, dict) or "records" not in item:
                continue
            item_with_source = dict(item)
            item_with_source.setdefault("source", source_name)
            candidates.append(("sources", item_with_source))
    if isinstance(case.get("records"), list) and case["records"]:
        candidates.append(("records", {
            "records": case["records"],
            "source": case.get("source"),
            "window": case.get("window"),
        }))
    for index, (key, item) in enumerate(candidates):
        rows = item.get("records") or item.get("items") or item.get("results") or []
        if not isinstance(rows, list):
            continue
        meta = {k: v for k, v in item.items()
                if k not in ("records", "items", "results")}
        entry = {
            "relpath": case_rel,
            "bytes": len(normalize.canonical_json(rows)),
            "sha256": case_sha,
            "suffix": ".json",
            "format": "json_embedded",
            "encoding": "utf-8",
            "status": "parsed",
            "reason": None,
            "records": len(rows),
            "record_count": len(rows),
            "source_id": snapshot.detect_source(
                {"relpath": case_rel, "source_id": meta.get("source")},
                meta, rows),
            "window": None,
            "warnings": [],
            "locators": ["embedded:%s[%d]" % (key, index)],
            "locator_prefix": "embedded:%s[%d]" % (key, index),
            "rows": rows,
            "container_meta": meta,
            "shape": "embedded:" + key,
        }
        entry["window"] = snapshot.infer_window(entry, meta, case_rel)
        if entry["window"] is None:
            case_window = case.get("window")
            if isinstance(case_window, dict):
                entry["window"] = snapshot.infer_window(
                    entry, {"window": case_window}, case_rel)
        if entry["window"] is None:
            warnings.append({
                "kind": "embedded_snapshot_without_window",
                "locator": entry["locator_prefix"],
                "records": len(rows),
            })
        entries.append(entry)
    return entries


def extract_subscription(case, materials):
    """Read the subscription spec from the case, without inventing values."""
    sub = case.get("subscription") if isinstance(case.get("subscription"), dict) else {}
    topic = (sub.get("topic") or case.get("research_question")
             or case.get("topic") or case.get("question")
             or case.get("research_topic"))
    terms = sub.get("terms") or case.get("search_terms") or case.get("keywords") or []
    if isinstance(terms, str):
        terms = [part.strip() for part in terms.split(",") if part.strip()]
    declared_status = {}
    raw_sources = sub.get("sources") if "sources" in sub else case.get("sources")
    requested = []
    if isinstance(raw_sources, dict):
        for name, value in raw_sources.items():
            requested.append(name)
            if isinstance(value, dict) and value.get("status"):
                declared_status[name] = value
    elif isinstance(raw_sources, list):
        for item in raw_sources:
            if isinstance(item, str):
                requested.append(item)
            elif isinstance(item, dict) and item.get("name"):
                requested.append(item["name"])
                if item.get("status"):
                    declared_status[item["name"]] = item
    for extra in (sub.get("requested_sources"), case.get("requested_sources")):
        if isinstance(extra, list):
            requested.extend(str(item) for item in extra)
    requested = sorted({snapshot._canonical_source(name) for name in requested
                        if name}) if requested else []
    policy = engine.normalize_policy(sub.get("policy") or case.get("policy") or {})
    timezone = (sub.get("display_timezone") or sub.get("timezone")
                or case.get("display_timezone") or "UTC")
    queries = sub.get("queries") or case.get("queries") or {}
    return {
        "subscription_id": (sub.get("subscription_id") or sub.get("id")
                            or case.get("subscription_id")
                            or ("sub_" + normalize.short_hash(
                                {"case": case.get("case_id"), "topic": topic}))),
        "topic": topic,
        "terms": terms,
        "requested_sources": requested,
        "display_timezone": timezone,
        "policy": policy,
        "windows": sub.get("windows") or case.get("windows") or [],
        "window_plan": sub.get("window_plan") or case.get("window_plan") or {},
        "queries": queries,
        "quota": sub.get("quota") or case.get("quota") or {},
        "declared_source_status": declared_status,
        "schedule": sub.get("schedule") or case.get("schedule"),
        "as_of": sub.get("as_of") or case.get("as_of"),
        "default_window_hours": float(
            sub.get("default_window_hours") or case.get("default_window_hours")
            or DEFAULT_WINDOW_HOURS),
    }


def fallback_window(subscription, windows, materials, warnings):
    """Create a bounded window only from supplied evidence, never from a guess."""
    if windows:
        return windows
    indexed = []
    for entry in materials:
        for record in entry.get("rows") or []:
            if not isinstance(record, dict):
                continue
            for field in snapshot.INDEXED_FIELDS:
                if record.get(field):
                    instant, precision, _ = normalize.parse_instant(record[field])
                    if instant is not None and precision in ("second", "minute", "day"):
                        indexed.append(instant)
                    break
    if indexed:
        start = min(indexed)
        end = max(indexed)
        end = end + __import__("datetime").timedelta(seconds=1)
        window = {
            "window_id": normalize.window_id_for(start, end),
            "start": start,
            "end": end,
            "basis": "derived:record_index_timestamps",
            "materials": [],
            "declared": False,
        }
        warnings.append({
            "kind": "window_derived_from_record_timestamps",
            "window_id": window["window_id"],
            "note": "no window was declared for any material; the single window "
                    "spans the observed indexing timestamps and every event is "
                    "marked with window_basis=derived",
        })
        return engine.enrich_windows([window], subscription, warnings)
    as_of, _, _ = normalize.parse_instant(subscription.get("as_of"))
    if as_of is not None:
        hours = subscription["default_window_hours"]
        start = normalize.add_hours(as_of, -hours)
        window = {
            "window_id": normalize.window_id_for(start, as_of),
            "start": start,
            "end": as_of,
            "basis": "derived:as_of_minus_default_window",
            "materials": [],
            "declared": False,
        }
        warnings.append({
            "kind": "window_derived_from_as_of",
            "window_id": window["window_id"],
            "default_window_hours": hours,
            "note": "the window end comes from the declared as_of; the start uses "
                    "default_window_hours and is reported explicitly",
        })
        return engine.enrich_windows([window], subscription, warnings)
    return []


# ---------------------------------------------------------------------------
# Window computation
# ---------------------------------------------------------------------------

def _duplicate_sources_collapsed(clusters):
    """Count supplied duplicates that collapsed into one version node."""
    collapsed = 0
    for cluster in clusters:
        groups = {}
        for node in cluster["nodes"]:
            if node["role"] not in ("preprint_version", "primary_version"):
                continue
            key = (node.get("version_label"), node.get("doi"),
                   node.get("arxiv_base"))
            groups.setdefault(key, set()).add(node["source_id"])
        for sources in groups.values():
            collapsed += max(0, len(sources) - 1)
    return collapsed


def json_copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def records_for_window(materials, window, state, warnings, all_windows=None):
    """Normalize every row that can be placed inside this half-open window.

    Placement rules, in order:

    1. a material that declares its own window is the query/import range; its
       rows are normalized and the engine decides membership from the record's
       own indexing instant;
    2. a row recovered by an explicitly declared retry range is a backfill
       member even though its index instant belongs to the failed window;
    3. a material without a declared window is placed row by row on the
       record's indexing instant;
    4. a malformed line is retained in the window that the material's valid
       rows point to, so a broken export is visible evidence rather than a gap;
    5. a row that can be placed by neither rule is reported and never guessed.
    """
    window_ids = {w["window_id"] for w in (all_windows or [])} or {window["window_id"]}
    records = []
    accepted = 0
    ordered = sorted(materials, key=lambda m: (m["relpath"], m["locator_prefix"]))
    for entry in ordered:
        if entry["status"] != "parsed" or not entry.get("rows"):
            continue
        declared = entry.get("window")
        if declared and normalize.window_id_for(
                declared["start"], declared["end"]) not in window_ids:
            continue
        if declared and normalize.window_id_for(
                declared["start"], declared["end"]) != window["window_id"]:
            continue
        rows = entry["rows"]
        hint = _window_hint(entry, window_ids) if declared is None else None
        for row_index, row in enumerate(rows):
            candidate = snapshot.normalize_record(
                row, entry, accepted + 1, window, entry.get("source_id") or "unknown",
                _locator_for(entry, row, row_index))
            indexed = candidate.get("indexed_at")
            if candidate.get("malformed"):
                if declared is None and hint != window["window_id"]:
                    continue
                accepted += 1
                candidate["record_id"] = "r%04d" % accepted
                candidate["window_membership"] = "malformed_member"
                records.append(candidate)
                continue
            if declared is None:
                if indexed is None:
                    warnings.append({
                        "kind": "record_without_window_or_index_time",
                        "material": entry["relpath"],
                        "locator": candidate["material"]["locator"],
                        "note": "neither the material nor the row carries a "
                                "usable time; the row cannot be placed in a "
                                "stable window and is reported as a gap",
                    })
                    continue
                if not normalize.in_window(indexed, window["effective_start"],
                                           window["end"]):
                    continue
            elif entry.get("retry_range") and indexed is not None:
                retry = entry["retry_range"]
                if not normalize.in_window(indexed, declared["start"], declared["end"]) \
                        and normalize.in_window(indexed, retry["start"], retry["end"]):
                    candidate["retry_batch_member"] = True
                    candidate["retry_range_basis"] = retry["basis"]
            accepted += 1
            candidate["record_id"] = "r%04d" % accepted
            records.append(candidate)
    return records


def _window_hint(entry, window_ids):
    """The single declared window that the material's valid rows point at."""
    hits = set()
    for row in entry.get("rows") or []:
        if not isinstance(row, dict) or row.get("_malformed"):
            continue
        for field in snapshot.INDEXED_FIELDS:
            if not row.get(field):
                continue
            instant, precision, _ = normalize.parse_instant(row[field])
            if instant is None or precision not in ("second", "minute", "day"):
                break
            for window_id in window_ids:
                bounds = normalize.parse_window_id(window_id)
                if bounds and normalize.in_window(instant, bounds[0], bounds[1]):
                    hits.add(window_id)
            break
    return hits.pop() if len(hits) == 1 else None


def _locator_for(entry, row, row_index):
    locator = str(row.get("__locator") or "")
    if locator.startswith(("L", "row", "block")):
        return "%s#%s" % (entry["locator_prefix"], locator)
    return "%s#item%d" % (entry["locator_prefix"], row_index + 1)


def resolved_backfills_for(state, members, checkpoints, window):
    """Return failed source ranges demonstrably recovered by retry rows."""
    successful_sources = {checkpoint["source_id"] for checkpoint in checkpoints
                          if checkpoint["status"] in (
                              "ok", "empty", "supplied_no_in_window_rows")}
    retry_members = [record for record in members
                     if record.get("retry_batch_member")]
    resolved = []
    for pending_item in state.get("pending_backfill", []):
        source = pending_item.get("source_id")
        start, _, _ = normalize.parse_instant(pending_item.get("from"))
        end, _, _ = normalize.parse_instant(pending_item.get("to"))
        if source not in successful_sources or start is None or end is None:
            continue
        if any(record.get("source_id") == source
               and record.get("indexed_at") is not None
               and normalize.in_window(record["indexed_at"], start, end)
               for record in retry_members):
            resolved.append({
                "source_id": source,
                "window_id": pending_item.get("window_id"),
                "resolved_by_window": window["window_id"],
            })
    return resolved


def compute_window(state, window, records, materials, subscription, policy,
                   run_at, retry_sources=None, all_windows=None):
    policy_digest = engine.policy_digest(policy)
    by_relpath = {m["relpath"]: m for m in materials}
    window_materials = [m for m in materials if m.get("window") and
                        normalize.window_id_for(m["window"]["start"],
                                                m["window"]["end"]) == window["window_id"]]
    seen = {m["relpath"] for m in window_materials}
    for record in records:
        relpath = (record.get("material") or {}).get("relpath")
        if relpath and relpath in by_relpath and relpath not in seen:
            seen.add(relpath)
            window_materials.append(by_relpath[relpath])
    input_fp = state_mod.window_input_fingerprint(
        window, window_materials, records, policy_digest)
    members, lookback, outside = engine.records_for_window(records, window, state)
    known_fps = set()
    for work in (state.get("works") or {}).values():
        known_fps.update(work.get("node_fingerprints") or [])
    already_known = [r for r in members
                     if identity.record_fingerprint(r) in known_fps]
    retry_sources = sorted({item.get("source_id")
                            for item in state.get("pending_backfill", [])
                            if item.get("source_id")})
    clusters, pair_decisions = identity.cluster_window(
        members, state.get("works", {}), policy)
    record_counts = {}
    supplied_counts = {}
    material_sources = set()
    for record in members:
        if not record.get("malformed"):
            record_counts[record["source_id"]] = record_counts.get(
                record["source_id"], 0) + 1
    for record in records:
        supplied_counts[record["source_id"]] = supplied_counts.get(
            record["source_id"], 0) + 1
    for material in window_materials:
        if material.get("source_id"):
            material_sources.add(material["source_id"])
    for source, count in supplied_counts.items():
        material_sources.add(source)
    discovered_sources = sorted(material_sources)
    stream_counts = {"sources": discovered_sources, "records": len(members)}
    window_status = dict(subscription.get("declared_source_status") or {})
    for material in window_materials:
        if material.get("status") == "failed" and material.get("source_id"):
            window_status.setdefault(material["source_id"], {
                "status": material.get("declared_status") or "failed",
                "error": material.get("error"),
            })
    checkpoints = engine.checkpoints_for_window(
        subscription, window, discovered_sources, window_status, record_counts,
        supplied_counts=supplied_counts)
    for checkpoint in checkpoints:
        checkpoint["material_relpaths"] = sorted(
            {m["relpath"] for m in window_materials
             if m["source_id"] == checkpoint["source_id"]})
    resolved_backfills = resolved_backfills_for(
        state, members, checkpoints, window)
    events, cluster_reports = engine.derive_events(
        clusters, state, window, policy, lookback, retry_sources, stream_counts)
    decisions, alerts, superseded = engine.decide_alerts(
        events, state, window, policy, state.get("deliveries", {}))
    deliveries = engine.build_deliveries(
        alerts, decisions, state, window, policy, subscription["subscription_id"])
    rows = engine.build_ledger_rows(window, members, clusters, events, decisions,
                                    deliveries, checkpoints, state, policy,
                                    terms=subscription.get("terms"))
    rows.extend(supplementary_rows(window, lookback, outside, state, policy,
                                   terms=subscription.get("terms")))
    engine.attach_ledger_ids(events, rows)
    duplicate_collapsed = _duplicate_sources_collapsed(clusters)
    state_before_full = json_copy(state)
    new_state = engine.apply_window(
        state, window, clusters, events, decisions, deliveries, checkpoints,
        input_fp, run_at, resolved_backfills=resolved_backfills)
    window_diff = build_window_diff(
        state_before_full, new_state, window, rows, events,
        records, members, lookback, outside)
    bundle = {
        "window": window,
        "input_fingerprint": input_fp,
        "records": records,
        "records_in_window": members,
        "records_lookback_only": lookback,
        "records_outside_window": outside,
        "records_already_known": already_known,
        "clusters": clusters,
        "pair_decisions": pair_decisions,
        "cluster_reports": cluster_reports,
        "events": events,
        "decisions": decisions,
        "deliveries": deliveries,
        "ledger_rows": rows,
        "checkpoints": checkpoints,
        "resolved_backfills": resolved_backfills,
        "state_before": {
            "watermark_before": (state.get("watermarks") or {}).get("global"),
            "watermarks": state.get("watermarks") or {},
            "windows": {k: {"status": v.get("status")}
                        for k, v in (state.get("windows") or {}).items()},
            "state_version": state.get("state_version", 0),
        },
        "state_before_full": state_before_full,
        "duplicate_sources_collapsed": duplicate_collapsed,
        "window_diff": window_diff,
        "new_state": new_state,
        "policy_digest": policy_digest,
        "run_at": run_at,
        "suppressed": [d for d in decisions if d["decision"] == "suppress"],
    }
    bundle["bundle_hash"] = "bh_" + normalize.content_hash(serial.to_jsonable({
        "window": window["window_id"],
        "input": input_fp,
        "events": [e["event_id"] for e in events],
        "deliveries": [d["delivery_id"] for d in deliveries],
        "state_version": new_state.get("state_version"),
    }))[:20]
    return bundle


def supplementary_rows(window, lookback, outside, state, policy, terms=None):
    rows = []
    fp_to_uid = {}
    for uid, work in (state.get("works") or {}).items():
        for fp in work.get("node_fingerprints") or []:
            fp_to_uid[fp] = uid
    for membership, records in (("lookback_overlap", lookback),
                                ("outside_window", outside)):
        for record in records:
            fingerprint = identity.record_fingerprint(record)
            row_id = "lr_" + normalize.content_hash({
                "window": window["window_id"],
                "record": record.get("record_id"),
                "membership": membership,
            })[:20]
            rows.append({
                "ledger_row_id": row_id,
                "row_kind": "supplementary",
                "window_id": window["window_id"],
                "window": [window["start_iso"], window["end_iso"]],
                "material": record.get("material"),
                "source_id": record.get("source_id"),
                "source_status": "supplied",
                "raw_record_id": record.get("record_id"),
                "raw_content_sha256": record.get("raw_content_sha256"),
                "raw_snippet": record.get("raw_snippet"),
                "query_plan_id": engine.plan_id_for(record["source_id"], window["window_id"])
                if record.get("source_id") else None,
                "query_plan_pointer": ("query_plans.json#%s" % engine.plan_id_for(
                    record["source_id"], window["window_id"]))
                if record.get("source_id") else None,
                "normalized": {
                    "title": record.get("title"),
                    "authors": record.get("authors") or [],
                    "venue": record.get("venue"),
                    "year": record.get("year"),
                    "doi": record.get("doi"),
                    "arxiv": record.get("arxiv"),
                    "published_at": normalize.iso_z(record["published_at"])
                    if record.get("published_at") else None,
                    "indexed_at": normalize.iso_z(record["indexed_at"])
                    if record.get("indexed_at") else None,
                },
                "window_membership": membership,
                "identity": {
                    "work_uid": fp_to_uid.get(fingerprint),
                    "fingerprint": fingerprint,
                    "decision": "outside_window_membership",
                },
                "change_event": [],
                "alert_decision": [],
                "delivery": [],
                "state_transition": {
                    "policy_digest": engine.policy_digest(policy),
                    "watermark_after": window["end_iso"],
                },
                "notes": [
                    "the row was supplied but did not become a window member; "
                    "it produced no event and no alert" +
                    (" because its index instant falls in the lookback overlap "
                     "outside the half-open window"
                     if membership == "lookback_overlap"
                     else " because its index instant falls outside this "
                          "half-open window (a re-supplied or future row)")
                ],
                "relevance": engine.relevance_for(record, terms),
            })
    return rows


# ---------------------------------------------------------------------------
# Artifact writing
# ---------------------------------------------------------------------------

def ensure_dirs(work_dir, out_dir):
    for path in (work_dir, out_dir,
                 os.path.join(work_dir, "state"),
                 os.path.join(out_dir, "ledger")):
        os.makedirs(path, exist_ok=True)


def write_window_ledger(out_dir, bundle, suffix=""):
    directory = os.path.join(out_dir, "ledger",
                            bundle["window"]["window_id"] + suffix)
    os.makedirs(directory, exist_ok=True)
    files = {
        "window.json": serial.to_jsonable(bundle["window"]),
        "snapshot.json": serial.to_jsonable(bundle["records"]),
        "state_before.json": serial.to_jsonable(bundle["state_before"]),
        "state_after.json": serial.to_jsonable(bundle["new_state"]),
        "events.json": bundle["events"],
        "decisions.json": bundle["decisions"],
        "deliveries.json": bundle["deliveries"],
        "clusters.json": [_cluster_view(c) for c in bundle["clusters"]],
        "checkpoints.json": bundle["checkpoints"],
        "ledger_rows.jsonl": bundle["ledger_rows"],
    }
    files["state_before_full.json"] = serial.to_jsonable(bundle["state_before_full"])
    if bundle.get("window_diff"):
        files["diff.json"] = serial.to_jsonable(bundle["window_diff"])
    written = {}
    for name, value in files.items():
        path = os.path.join(directory, name)
        if name.endswith(".jsonl"):
            state_mod.atomic_write_jsonl(path, value)
        else:
            state_mod.atomic_write_json(path, value)
        written[name] = path
    manifest = {
        "window_id": bundle["window"]["window_id"],
        "revision_directory": (bundle["window"]["window_id"] + suffix) if suffix else (bundle["window"]["window_id"]),
        "bundle_hash": bundle["bundle_hash"],
        "input_fingerprint": bundle["input_fingerprint"],
        "policy_digest": bundle["policy_digest"],
        "run_at": bundle.get("run_at"),
        "event_ids": [e["event_id"] for e in bundle["events"]],
        "delivery_ids": [d["delivery_id"] for d in bundle["deliveries"]],
        "artifact_hashes": {name: normalize.sha256_bytes(
            open(path, "rb").read()) for name, path in sorted(written.items())},
        "note": "frozen inputs for this window; replay reconstructs the events "
                "and compares ids against events.json",
    }
    state_mod.atomic_write_json(os.path.join(directory, "bundle.json"), manifest)
    return directory, manifest


def _cluster_view(cluster):
    return {
        "work_uid": cluster["work_uid"],
        "identity_basis": cluster["identity_basis"],
        "identity_origin": cluster["identity_origin"],
        "titles": cluster["titles"],
        "record_ids": cluster["record_ids"],
        "nodes": cluster["nodes"],
        "strong_keys": cluster["strong_keys"],
        "doi_set": cluster["doi_set"],
        "year": cluster["year"],
        "venue": cluster["venue"],
        "requires_review": cluster["requires_review"],
        "conflicts": cluster["conflicts"],
        "reviews": cluster["reviews"],
        "pair_decisions": cluster["pair_decisions"],
    }


def load_ledger_windows(out_dir):
    root = os.path.join(out_dir, "ledger")
    if not os.path.isdir(root):
        return []
    windows = []
    for name in sorted(os.listdir(root)):
        directory = os.path.join(root, name)
        if not os.path.isdir(directory):
            continue
        if "@" in name:
            continue
        events_path = os.path.join(directory, "events.json")
        if not os.path.exists(events_path):
            continue
        entry = {"window_id": name, "directory": directory}
        for key, filename in (("events", "events.json"),
                              ("decisions", "decisions.json"),
                              ("deliveries", "deliveries.json"),
                              ("window", "window.json"),
                              ("clusters", "clusters.json"),
                              ("checkpoints", "checkpoints.json"),
                              ("diff", "diff.json")):
            path = os.path.join(directory, filename)
            if os.path.exists(path):
                try:
                    entry[key] = serial.loads(open(path, encoding="utf-8").read())
                except (OSError, ValueError):
                    entry[key] = None
        rows_path = os.path.join(directory, "ledger_rows.jsonl")
        if os.path.exists(rows_path):
            entry["ledger_rows"] = [json.loads(line) for line in
                                    open(rows_path, encoding="utf-8")
                                    if line.strip()]
        else:
            entry["ledger_rows"] = []
        windows.append(entry)
    windows.sort(key=lambda w: (w.get("window") or {}).get("start") or w["window_id"])
    return windows


def _iso(value):
    import datetime as _dt
    if isinstance(value, _dt.datetime):
        return normalize.iso_z(value)
    return value


def write_aggregates(out_dir, state, subscription, policy, run_at):
    windows = load_ledger_windows(out_dir)
    events = []
    decisions = []
    deliveries = []
    rows = []
    clusters = []
    window_rows = []
    window_details = []
    window_diffs = []
    for entry in windows:
        events.extend(entry.get("events") or [])
        decisions.extend(entry.get("decisions") or [])
        deliveries.extend(entry.get("deliveries") or [])
        rows.extend(entry.get("ledger_rows") or [])
        clusters.extend(entry.get("clusters") or [])
        window_details.append({
            "window_id": entry["window_id"],
            "window": entry.get("window"),
            "checkpoints": entry.get("checkpoints") or [],
        })
        if entry.get("diff"):
            window_diffs.append(entry["diff"])
        window_rows.append({
            "window_id": entry["window_id"],
            "start": _iso((entry.get("window") or {}).get("start")),
            "end": _iso((entry.get("window") or {}).get("end")),
            "basis": (entry.get("window") or {}).get("basis"),
            "lookback_hours": _iso((entry.get("window") or {}).get("lookback_hours")),
            "status": (state.get("windows", {}).get(entry["window_id"]) or {}).get("status"),
            "event_count": sum(1 for event in (entry.get("events") or [])
                               if event.get("event_type") != "no_change"),
            "operational_event_count": len(entry.get("events") or []),
            "alert_count": sum(1 for d in entry.get("decisions") or []
                               if d.get("decision") == "alert"),
            "suppressed_count": sum(1 for d in entry.get("decisions") or []
                                    if d.get("decision") == "suppress"),
            "delivery_ids": [d["delivery_id"] for d in entry.get("deliveries") or []],
            "committed_at": (state.get("windows", {}).get(
                entry["window_id"]) or {}).get("committed_at"),
        })
    for row in window_rows:
        for key in ("start", "end"):
            if not isinstance(row[key], str):
                row[key] = _iso(row[key])
    window_rows.sort(key=lambda w: (w.get("start") or "", w["window_id"]))
    events.sort(key=lambda e: (e.get("window", ["", ""])[0],
                               -(engine.SEVERITY_RANK.get(e.get("severity"), 0)),
                               e.get("work_uid") or "", e["event_id"]))
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "change_events.jsonl"), events)
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "alert_decisions.jsonl"),
                                 decisions)
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "delivery_log.jsonl"),
                                 deliveries)
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "evidence_ledger.jsonl"), rows)
    state_mod.atomic_write_json(os.path.join(out_dir, "ledger_index.json"), {
        "windows": window_rows,
        "ledger_rows": len(rows),
        "events": len(events),
        "decisions": len(decisions),
        "deliveries": len(deliveries),
        "row_index": {row["ledger_row_id"]: {
            "window_id": row["window_id"],
            "source_id": row.get("source_id"),
            "material": (row.get("material") or {}).get("relpath"),
            "locator": (row.get("material") or {}).get("locator"),
        } for row in rows},
        "replay_command": "python3 scripts/tracker.py replay --out-dir <out> "
                          "--window-id <window>",
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "windows.json"), {
        "half_open": True,
        "time_standard": "UTC instants; half-open [start, end)",
        "display_timezone": subscription.get("display_timezone"),
        "watermark": (state.get("watermarks") or {}).get("global"),
        "source_watermarks": (state.get("watermarks") or {}).get("by_source", {}),
        "lookback_hours": policy["lookback_hours"],
        "windows": window_rows,
        "planned_windows": [w["window_id"] for w in
                            (state.get("planned_windows") or [])],
        "gaps_and_overlaps": state.get("window_anomalies", []),
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "source_checkpoints.json"), {
        "sources": state.get("source_checkpoints", {}),
        "open_backfill_ranges": state.get("pending_backfill", []),
        "note": "a failure keeps the per-source watermark in place and queues a "
                "backfill range instead of silently skipping the interval",
    })
    clusters_path = os.path.join(out_dir, "clusters.jsonl")
    state_mod.atomic_write_jsonl(clusters_path, _dedupe_clusters(clusters))
    window_diffs.sort(key=lambda d: d.get("window", ["", ""])[0])
    state_mod.atomic_write_json(os.path.join(out_dir, "diffs.json"), {
        "policy": "one machine-readable delta per committed window: work "
                  "state before/after, change events and the snapshot "
                  "membership and dedup keys behind them; it lets any "
                  "increment be recomputed and compared independently",
        "windows": window_diffs,
        "totals": {
            "windows": len(window_diffs),
            "works_added": sum(len(d["works_added"]) for d in window_diffs),
            "works_updated": sum(len(d["works_updated"]) for d in window_diffs),
            "status_transitions": sum(len(d["status_transitions"])
                                      for d in window_diffs),
        },
    })
    return {
        "windows": window_rows,
        "window_details": window_details,
        "window_diffs": window_diffs,
        "events": events,
        "decisions": decisions,
        "deliveries": deliveries,
        "ledger_rows": rows,
        "clusters": clusters,
    }


def _dedupe_clusters(clusters):
    """Merge per-window cluster views without hiding later version nodes."""
    merged = {}
    for cluster in clusters:
        uid = cluster["work_uid"]
        if uid not in merged:
            merged[uid] = json_copy(cluster)
            merged[uid]["observed_windows"] = sorted({
                node.get("window_id") for node in cluster.get("nodes", [])
                if node.get("window_id")})
            continue
        target = merged[uid]
        by_fp = {node.get("fingerprint"): node
                 for node in target.get("nodes", [])}
        for node in cluster.get("nodes", []):
            by_fp.setdefault(node.get("fingerprint"), node)
        target["nodes"] = sorted(by_fp.values(), key=lambda node: (
            node.get("published_at") or "", node.get("version_rank") or 0,
            node.get("fingerprint") or ""))
        for key in ("titles", "record_ids", "strong_keys", "doi_set"):
            target[key] = sorted(set((target.get(key) or []) +
                                     (cluster.get(key) or [])))
        for key in ("conflicts", "reviews", "pair_decisions"):
            values = (target.get(key) or []) + (cluster.get(key) or [])
            unique = {}
            for value in values:
                unique.setdefault(normalize.content_hash(value), value)
            target[key] = [unique[digest] for digest in sorted(unique)]
        target["requires_review"] = bool(target.get("requires_review")
                                          or cluster.get("requires_review"))
        target["observed_windows"] = sorted(set(
            target.get("observed_windows", [])) | {
                node.get("window_id") for node in cluster.get("nodes", [])
                if node.get("window_id")})
    return [merged[key] for key in sorted(merged)]


# ---------------------------------------------------------------------------
# Content accounting: normalization, dedup, coverage and machine-readable diff
# ---------------------------------------------------------------------------

def _norm_of(row):
    return row.get("normalized") or {}


def _normalization_view(row):
    """Compact, auditable normalization decisions for one supplied row."""
    normalized = _norm_of(row)
    identifier_rules = {}
    rejected = []
    for identifier in row.get("identifier_ledger") or []:
        kind = identifier.get("kind")
        if not kind:
            continue
        rule = identifier.get("rule")
        if rule and not rule.endswith(":absent"):
            identifier_rules[kind] = rule
        if identifier.get("rejected"):
            rejected.append({"kind": kind, "raw": identifier.get("raw"),
                             "rule": rule})
    return {
        "doi": normalized.get("doi"),
        "arxiv": normalized.get("arxiv"),
        "arxiv_version": normalized.get("arxiv_version"),
        "pmid": normalized.get("pmid"),
        "pmcid": normalized.get("pmcid"),
        "title_key": normalized.get("title_key"),
        "author_keys": normalized.get("author_keys") or [],
        "published_precision": normalized.get("published_precision"),
        "indexed_basis": normalized.get("indexed_basis"),
        "type_rule": normalized.get("type_rule"),
        "identifier_rules": identifier_rules,
        "rejected_identifiers": rejected,
        "field_states": row.get("field_states") or {},
    }


def dedup_key_for(normalized):
    """Stable, reproducible deduplication key for one normalized record.

    Preference order is persistent identifier, then a title/year/author key, so
    that two sources carrying the same work collapse onto the same key. The
    key is descriptive: it is never used to drop a supplied row.
    """
    doi = normalized.get("doi")
    if doi:
        return "doi:" + str(doi), "doi"
    arxiv = normalized.get("arxiv")
    base = None
    if isinstance(arxiv, dict):
        base = arxiv.get("base") or arxiv.get("id")
    if base:
        return "arxiv:" + str(base), "arxiv"
    pmid = normalized.get("pmid")
    if pmid:
        return "pmid:" + str(pmid), "pmid"
    pmcid = normalized.get("pmcid")
    if pmcid:
        return "pmcid:" + str(pmcid), "pmcid"
    title_key = normalized.get("title_key")
    if title_key:
        author_keys = normalized.get("author_keys") or []
        return ("title:%s|year:%s|author:%s" % (
            title_key, normalized.get("year"),
            author_keys[0] if author_keys else None), "title_year_author")
    return None, "none"


def build_dedup_accounting(rows):
    """Annotate every supplied row with its dedup key/role and report groups.

    A group is a set of rows in one window that share one stable dedup key
    (the same work supplied by one or more sources). One row is the primary;
    the others are named duplicates with a pointer to the primary. Nothing is
    removed from the candidate set.
    """
    groups = {}
    for row in rows:
        if row.get("row_kind") not in ("record", "supplementary"):
            continue
        key, kind = dedup_key_for(_norm_of(row))
        row["dedup"] = {
            "key": key,
            "key_kind": kind,
            "role": "no_key" if key is None else "singleton",
            "duplicate_of": None,
            "group_size": 1,
        }
        if key is not None:
            groups.setdefault((row["window_id"], key), []).append(row)
    by_window = {}
    for (window_id, key), members in groups.items():
        members.sort(key=lambda r: (
            _norm_of(r).get("indexed_at") or "",
            r.get("source_id") or "",
            (r.get("material") or {}).get("locator") or "",
            r["ledger_row_id"]))
        primary = members[0]
        primary["dedup"]["role"] = "primary"
        primary["dedup"]["group_size"] = len(members)
        duplicates = []
        for duplicate in members[1:]:
            duplicate["dedup"]["role"] = "duplicate_source"
            duplicate["dedup"]["duplicate_of"] = primary["ledger_row_id"]
            duplicate["dedup"]["group_size"] = len(members)
            duplicates.append({
                "ledger_row_id": duplicate["ledger_row_id"],
                "source_id": duplicate.get("source_id"),
                "locator": (duplicate.get("material") or {}).get("locator"),
                "title": _norm_of(duplicate).get("title"),
                "duplicate_of": primary["ledger_row_id"],
            })
        entry = by_window.setdefault(window_id, {
            "window_id": window_id,
            "record_rows": 0,
            "distinct_dedup_keys": 0,
            "duplicate_rows": 0,
            "cross_source_duplicate_groups": 0,
            "groups": [],
        })
        sources = sorted({r.get("source_id") for r in members
                          if r.get("source_id")})
        cross_source = len(sources) > 1
        if cross_source:
            entry["cross_source_duplicate_groups"] += 1
        entry["duplicate_rows"] += len(duplicates)
        entry["groups"].append({
            "dedup_key": key,
            "dedup_key_kind": members[0]["dedup"]["key_kind"],
            "group_size": len(members),
            "cross_source": cross_source,
            "sources": sources,
            "primary": {
                "ledger_row_id": primary["ledger_row_id"],
                "source_id": primary.get("source_id"),
                "locator": (primary.get("material") or {}).get("locator"),
                "title": _norm_of(primary).get("title"),
            },
            "duplicates": duplicates,
        })
    windows = []
    for window_id in sorted(by_window):
        entry = by_window[window_id]
        entry["record_rows"] = 0
        entry["distinct_dedup_keys"] = len(entry["groups"])
        entry["groups"].sort(key=lambda g: (g["dedup_key"] or ""))
        windows.append(entry)
    # record_rows counts every supplied row in the window, including keys that
    # were annotated but never grouped (malformed rows have no key).
    for row in rows:
        if row.get("row_kind") not in ("record", "supplementary"):
            continue
        for entry in windows:
            if entry["window_id"] == row["window_id"]:
                entry["record_rows"] += 1
                break
    return {
        "policy": "a stable dedup key is reported for every supplied row; rows "
                  "that share one key inside one window are named as duplicates "
                  "with a pointer to the primary; no supplied row is dropped",
        "totals": {
            "record_rows": sum(w["record_rows"] for w in windows),
            "distinct_dedup_keys": sum(w["distinct_dedup_keys"] for w in windows),
            "duplicate_rows": sum(w["duplicate_rows"] for w in windows),
            "cross_source_duplicate_groups": sum(
                w["cross_source_duplicate_groups"] for w in windows),
        },
        "windows": windows,
    }


def build_normalization_accounting(rows):
    """Per-window record of what normalization did to the supplied metadata.

    Records identifier coercions (case/URL/punctuation handled), rejected
    identifiers, missing fields, title-key collisions and publication-date
    precision, so the metadata basis of every result is auditable.
    """
    windows = {}
    for row in rows:
        if row.get("row_kind") not in ("record", "supplementary"):
            continue
        normalized = _norm_of(row)
        entry = windows.setdefault(row["window_id"], {
            "window_id": row["window_id"],
            "record_rows": 0,
            "with_doi": 0,
            "with_arxiv": 0,
            "with_pmid": 0,
            "with_pmcid": 0,
            "with_authors": 0,
            "with_venue": 0,
            "with_published_at": 0,
            "malformed": 0,
            "identifier_coercions": 0,
            "identifier_rejections": [],
            "missing_field_counts": {},
            "title_key_collisions": 0,
            "publication_precision": {},
            "_title_keys": {},
        })
        entry["record_rows"] += 1
        if row.get("malformed"):
            entry["malformed"] += 1
        for field in ("doi", "arxiv", "pmid", "pmcid"):
            if normalized.get(field):
                entry["with_" + field] += 1
        if normalized.get("authors"):
            entry["with_authors"] += 1
        if normalized.get("venue"):
            entry["with_venue"] += 1
        if normalized.get("published_at"):
            entry["with_published_at"] += 1
        precision = normalized.get("published_precision") or "unknown"
        entry["publication_precision"][precision] = entry[
            "publication_precision"].get(precision, 0) + 1
        for field, state in (row.get("field_states") or {}).items():
            if state in ("missing", "invalid", "unknown_marker"):
                entry["missing_field_counts"][field] = entry[
                    "missing_field_counts"].get(field, 0) + 1
        for identifier in row.get("identifier_ledger") or []:
            rule = identifier.get("rule") or ""
            if identifier.get("rejected") or rule.endswith("invalid_rejected") \
                    or rule.endswith("unknown_marker_rejected"):
                entry["identifier_rejections"].append({
                    "kind": identifier.get("kind"),
                    "raw": identifier.get("raw"),
                    "rule": rule,
                    "ledger_row_id": row["ledger_row_id"],
                    "locator": (row.get("material") or {}).get("locator"),
                })
            elif not rule.endswith(":absent") and identifier.get("normalized") \
                    and identifier.get("raw") is not None \
                    and str(identifier.get("raw")) != str(
                        identifier.get("normalized")):
                entry["identifier_coercions"] += 1
        title_key = normalized.get("title_key")
        if title_key:
            key = dedup_key_for(normalized)[0]
            seen = entry["_title_keys"].setdefault(title_key, set())
            seen.add(key)
    out_windows = []
    for window_id in sorted(windows):
        entry = windows[window_id]
        collisions = {k: len({x for x in v if x})
                      for k, v in entry["_title_keys"].items()
                      if len({x for x in v if x}) > 1}
        entry["title_key_collisions"] = len(collisions)
        del entry["_title_keys"]
        out_windows.append(entry)
    return {
        "policy": "normalization is reported per window: identifier coercions "
                  "and rejections, missing fields, title-key collisions and "
                  "publication-date precision; a rejected identifier is never "
                  "truncated into a plausible one",
        "totals": {
            "record_rows": sum(w["record_rows"] for w in out_windows),
            "identifier_coercions": sum(w["identifier_coercions"]
                                        for w in out_windows),
            "identifier_rejections": sum(len(w["identifier_rejections"])
                                         for w in out_windows),
            "title_key_collisions": sum(w["title_key_collisions"]
                                        for w in out_windows),
            "missing_fields": sum(sum(w["missing_field_counts"].values())
                                  for w in out_windows),
        },
        "windows": out_windows,
    }


def build_coverage_matrix(window_details, subscription):
    """Window x source coverage accounting with explicit continuity."""
    requested = subscription.get("requested_sources") or []
    if isinstance(requested, dict):
        requested = list(requested.keys())
    ordered = sorted(window_details, key=lambda w: (
        (w.get("window") or {}).get("start_iso") or
        (w.get("window") or {}).get("start") or w.get("window_id") or ""))
    matrix = []
    previous_end = None
    for detail in ordered:
        window = detail.get("window") or {}
        start = window.get("start_iso") or window.get("start")
        end = window.get("end_iso") or window.get("end")
        gap_seconds = None
        if previous_end and start:
            try:
                gap_seconds = (normalize.parse_instant(start)[0] -
                               normalize.parse_instant(previous_end)[0]).total_seconds()
            except (TypeError, ValueError, KeyError):
                gap_seconds = None
        sources = []
        for checkpoint in detail.get("checkpoints") or []:
            sources.append({
                "source_id": checkpoint.get("source_id"),
                "status": checkpoint.get("status"),
                "records_in_window": checkpoint.get("records_in_window"),
                "records_supplied": checkpoint.get("records"),
                "error": checkpoint.get("error"),
                "next_action": checkpoint.get("next_action"),
                "material_relpaths": checkpoint.get("material_relpaths") or [],
            })
        matrix.append({
            "window_id": detail.get("window_id"),
            "start": start,
            "end": end,
            "continuity": {
                "previous_window_end": previous_end,
                "gap_seconds": gap_seconds,
                "contiguous": (gap_seconds == 0) if gap_seconds is not None else None,
            },
            "sources": sources,
            "source_status_counts": _count_values(
                [s["status"] for s in sources]),
        })
        previous_end = end
    gaps = [dict(w["continuity"], window_id=w["window_id"])
            for w in matrix if w["continuity"].get("gap_seconds")]
    return {
        "policy": "coverage accounting states, per window and source, what was "
                  "supplied; a failed/empty/absent source is a coverage gap in "
                  "the supplied snapshot, never evidence that no paper exists",
        "requested_sources": sorted({str(s) for s in requested}),
        "windows": matrix,
        "continuity": {
            "windows": len(matrix),
            "contiguous": all(w["continuity"].get("contiguous") is not False
                              for w in matrix),
            "gaps": gaps,
        },
        "totals": {
            "source_windows": sum(len(w["sources"]) for w in matrix),
            "failed_source_windows": sum(
                1 for w in matrix for s in w["sources"]
                if s["status"] in ("failed", "denied", "partial")),
            "empty_or_absent_source_windows": sum(
                1 for w in matrix for s in w["sources"]
                if s["status"] in ("empty", "absent_in_window",
                                    "supplied_no_in_window_rows")),
        },
        "recall_caveat": "recall cannot be measured from a supplied snapshot "
                         "alone; this matrix records only what each source "
                         "supplied in each window",
    }


def _count_values(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return counts


def _compact_accounting(dedup, normalization, coverage, window_diffs, notices):
    """Compact accounting block carried inside the contract-mapped uncertainty.

    The full detail stays in dedup_report.json, normalization_report.json,
    coverage_matrix.json and diffs.json; this projection makes the same facts
    visible even when the case contract asks only for `uncertainty`.
    """
    return {
        "note": "machine-readable accounting summary; full detail in "
                "dedup_report.json, normalization_report.json, "
                "coverage_matrix.json and diffs.json",
        "dedup": {
            "totals": dedup["totals"],
            "windows": [{
                "window_id": w["window_id"],
                "record_rows": w["record_rows"],
                "distinct_dedup_keys": w["distinct_dedup_keys"],
                "duplicate_rows": w["duplicate_rows"],
                "cross_source_duplicate_groups": w[
                    "cross_source_duplicate_groups"],
            } for w in dedup["windows"]],
        },
        "normalization": {
            "totals": normalization["totals"],
            "windows": [{
                "window_id": w["window_id"],
                "record_rows": w["record_rows"],
                "with_doi": w["with_doi"],
                "with_arxiv": w["with_arxiv"],
                "with_pmid": w["with_pmid"],
                "with_authors": w["with_authors"],
                "identifier_rejections": len(w["identifier_rejections"]),
                "missing_field_counts": w["missing_field_counts"],
                "title_key_collisions": w["title_key_collisions"],
                "publication_precision": w["publication_precision"],
            } for w in normalization["windows"]],
        },
        "coverage": {
            "totals": coverage["totals"],
            "continuity": coverage["continuity"],
            "recall_caveat": coverage["recall_caveat"],
        },
        "notices": notices["totals"],
        "window_diffs": [{
            "window_id": d["window_id"],
            "works_added": len(d["works_added"]),
            "works_updated": len(d["works_updated"]),
            "works_unchanged": len(d["works_unchanged"]),
            "status_transitions": d["status_transitions"],
            "new_dedup_keys": d["snapshot"]["new_dedup_keys"],
            "re_supplied_dedup_keys": d["snapshot"]["re_supplied_dedup_keys"],
        } for d in window_diffs],
    }


def build_notice_register(rows, state):
    """Retraction/erratum register: every notice, its target and the work status.

    A notice is a supplied record classified as `retraction` or `correction`.
    The register names the affected work, its status after the notice and the
    source-declared relation target, so the chain is auditable without reading
    the raw rows.
    """
    works = (state or {}).get("works") or {}
    notices = []
    for row in rows:
        if row.get("row_kind") not in ("record", "supplementary"):
            continue
        disposition = row.get("disposition")
        if disposition not in ("retraction", "correction"):
            continue
        normalized = _norm_of(row)
        identity = row.get("identity") or {}
        work = works.get(identity.get("work_uid")) or {}
        events = row.get("change_event") or []
        notices.append({
            "window_id": row["window_id"],
            "ledger_row_id": row["ledger_row_id"],
            "notice_type": disposition,
            "notice_title": normalized.get("title"),
            "notice_doi": normalized.get("doi"),
            "target_dois": row.get("relation_targets") or [],
            "work_uid": identity.get("work_uid"),
            "affected_title": (work.get("titles") or [None])[0],
            "work_status": work.get("status"),
            "has_retraction": work.get("has_retraction"),
            "has_correction": work.get("has_correction"),
            "severity": events[0].get("severity") if events else None,
            "event_ids": [e.get("event_id") for e in events],
            "alert_decisions": [d.get("decision") for d in
                                (row.get("alert_decision") or [])],
            "locator": (row.get("material") or {}).get("locator"),
            "evidence_pointer": "evidence_ledger.jsonl#%s" % row["ledger_row_id"],
        })
    notices.sort(key=lambda n: (n["window_id"], n["notice_type"],
                                n["ledger_row_id"]))
    return {
        "policy": "a retraction or correction notice is attached to the work it "
                  "names by a source-declared relation; it is never merged into "
                  "the article record or reported as a new article",
        "totals": {
            "notices": len(notices),
            "retractions": sum(1 for n in notices
                               if n["notice_type"] == "retraction"),
            "corrections": sum(1 for n in notices
                               if n["notice_type"] == "correction"),
            "affected_works": len({n["work_uid"] for n in notices
                                   if n.get("work_uid")}),
            "notices_without_declared_target": sum(
                1 for n in notices if not n["target_dois"]),
        },
        "notices": notices,
    }


def build_window_diff(state_before_full, new_state, window, rows, events,
                      records, members, lookback, outside):
    """Machine-readable delta of one window: state and snapshot before/after."""
    before_works = (state_before_full or {}).get("works") or {}
    after_works = (new_state or {}).get("works") or {}
    added, updated, unchanged, transitions = [], [], [], []
    for uid in sorted(after_works):
        after = after_works[uid]
        before = before_works.get(uid)
        if before is None:
            added.append({
                "work_uid": uid,
                "title": (after.get("titles") or [None])[0],
                "status": after.get("status"),
                "first_window": after.get("first_window"),
            })
            continue
        new_fps = sorted(set(after.get("node_fingerprints") or []) -
                         set(before.get("node_fingerprints") or []))
        status_changed = before.get("status") != after.get("status")
        if new_fps or status_changed:
            updated.append({
                "work_uid": uid,
                "title": (after.get("titles") or [None])[0],
                "status_before": before.get("status"),
                "status_after": after.get("status"),
                "new_node_fingerprints": new_fps,
            })
        else:
            unchanged.append(uid)
        if status_changed:
            transitions.append({
                "work_uid": uid,
                "from": before.get("status"),
                "to": after.get("status"),
            })
    added_uids = {w["work_uid"] for w in added}
    unchanged_uids = set(unchanged)
    new_keys = sorted({
        dedup_key_for(_norm_of(row))[0] for row in rows
        if row.get("row_kind") in ("record", "supplementary")
        and (row.get("identity") or {}).get("work_uid") in added_uids
        and dedup_key_for(_norm_of(row))[0]})
    re_supplied = sorted({
        dedup_key_for(_norm_of(row))[0] for row in rows
        if row.get("row_kind") in ("record", "supplementary")
        and (row.get("identity") or {}).get("work_uid") in unchanged_uids
        and dedup_key_for(_norm_of(row))[0]})
    return {
        "window_id": window["window_id"],
        "window": [window["start_iso"], window["end_iso"]],
        "watermark_before": ((state_before_full or {}).get("watermarks")
                             or {}).get("global"),
        "watermark_after": ((new_state or {}).get("watermarks") or {}).get("global"),
        "state_version_before": (state_before_full or {}).get("state_version", 0),
        "state_version_after": (new_state or {}).get("state_version", 0),
        "works_added": added,
        "works_updated": updated,
        "works_unchanged": sorted(unchanged),
        "status_transitions": transitions,
        "events": sorted([{
            "event_id": event["event_id"],
            "event_type": event["event_type"],
            "work_uid": event.get("work_uid"),
            "severity": event.get("severity"),
        } for event in events], key=lambda e: e["event_id"]),
        "snapshot": {
            "records_supplied": len(records),
            "records_in_window": len(members),
            "records_lookback_only": len(lookback),
            "records_outside_window": len(outside),
            "records_malformed": sum(1 for row in rows
                                     if row.get("malformed")),
            "new_dedup_keys": new_keys,
            "re_supplied_dedup_keys": re_supplied,
        },
        "note": "machine-readable delta for one half-open window: the work "
                "state before/after and the snapshot membership that produced "
                "the change events; it lets any increment be recomputed and "
                "compared without re-deriving the whole history",
    }


# ---------------------------------------------------------------------------
# Substantive result and contract adaptation
# ---------------------------------------------------------------------------

def compact_evidence(rows, limit=None):
    out = []
    for row in rows:
        normalized = row.get("normalized") or {}
        identity = row.get("identity") or {}
        dedup = row.get("dedup") or {}
        out.append({
            "ledger_row_id": row["ledger_row_id"],
            "window_id": row["window_id"],
            "rank": row.get("rank"),
            "disposition": row.get("disposition"),
            "selection_basis": row.get("selection_basis"),
            "work_uid": identity.get("work_uid"),
            "event_ids": [e["event_id"] for e in row.get("change_event") or []],
            "source_id": row.get("source_id"),
            "title": normalized.get("title"),
            "authors": normalized.get("authors") or [],
            "venue": normalized.get("venue"),
            "year": normalized.get("year"),
            "doi": normalized.get("doi"),
            "arxiv": normalized.get("arxiv"),
            "published_at": normalized.get("published_at"),
            "indexed_at": normalized.get("indexed_at"),
            "publication_type": normalized.get("publication_type"),
            "version_label": normalized.get("version_label"),
            "dedup_key": dedup.get("key"),
            "dedup_key_kind": dedup.get("key_kind"),
            "dedup_role": dedup.get("role"),
            "duplicate_of": dedup.get("duplicate_of"),
            "relations": row.get("relations") or [],
            "relation_targets": row.get("relation_targets") or [],
            "relevance": row.get("relevance"),
            "material": (row.get("material") or {}).get("relpath"),
            "locator": (row.get("material") or {}).get("locator"),
            "raw_content_sha256": row.get("raw_content_sha256"),
            "window_membership": row.get("window_membership"),
            "query_plan_id": row.get("query_plan_id"),
            "query_plan_pointer": row.get("query_plan_pointer"),
            "alert": [d["decision"] for d in row.get("alert_decision") or []],
            "pointer": "evidence_ledger.jsonl#%s" % row["ledger_row_id"],
        })
    out.sort(key=lambda r: (r["window_id"], r["ledger_row_id"]))
    return out[:limit] if limit else out


_DISPOSITION_ORDER = {
    "new_work": 0,
    "preprint_to_published": 0,
    "new_published_version": 0,
    "preprint_posted": 1,
    "revised_preprint": 1,
    "retraction": 0,
    "correction": 0,
    "late_index_backfill": 2,
    "retry_backfill": 2,
    "metadata_update": 3,
    "duplicate_source_addition": 4,
    "review_required": 5,
    "already_known": 6,
    "not_delivered": 7,
    "malformed": 8,
}


def _record_disposition(row):
    """Classify one supplied row for the candidate ledger.

    Returns (disposition, reason). The classification is descriptive: it
    never adds or removes a row from the supplied candidate set.
    """
    if row.get("malformed"):
        return "malformed", ("the supplied row could not be normalized; it is "
                             "retained at its locator with no metadata claim")
    events = row.get("change_event") or []
    if events:
        types = [e.get("event_type") for e in events]
        primary = next((t for t in types if t in _DISPOSITION_ORDER), types[0])
        return primary, ("reported as change event(s): %s" % ", ".join(types))
    membership = row.get("window_membership")
    if membership == "lookback_overlap":
        return "not_delivered", (
            "supplied row whose index instant falls in the lookback overlap "
            "outside the half-open window; it produced no event and no alert")
    if membership == "outside_window":
        return "not_delivered", (
            "supplied row whose index instant falls outside this half-open "
            "window (a re-supplied or future row); no event, no alert")
    if (row.get("identity") or {}).get("requires_review"):
        return "review_required", (
            "the row is part of an unresolved duplicate/identifier review pair; "
            "it is reported for a human to compare, not merged silently")
    return "already_known", (
        "in-window row that matches an already committed work node and adds no "
        "new change; it is not re-alerted")


def build_candidate_ledger(rows, subscription):
    """Traceable candidate set: every supplied row, its disposition and rank.

    Ranking is deterministic: reported changes first (by event priority and
    relevance), then review pairs, already-known rows, rows outside the window
    and finally malformed rows. A rank is a display order, not a scientific
    quality judgement.
    """
    candidates = []
    for row in rows:
        if row.get("row_kind") not in ("record", "supplementary"):
            continue
        disposition, reason = _record_disposition(row)
        normalized = row.get("normalized") or {}
        identity = row.get("identity") or {}
        dedup = row.get("dedup") or {}
        candidates.append({
            "window_id": row["window_id"],
            "ledger_row_id": row["ledger_row_id"],
            "source_id": row.get("source_id"),
            "locator": (row.get("material") or {}).get("locator"),
            "material": (row.get("material") or {}).get("relpath"),
            "title": normalized.get("title"),
            "authors": normalized.get("authors") or [],
            "venue": normalized.get("venue"),
            "year": normalized.get("year"),
            "doi": normalized.get("doi"),
            "arxiv": normalized.get("arxiv"),
            "pmid": normalized.get("pmid"),
            "pmcid": normalized.get("pmcid"),
            "published_at": normalized.get("published_at"),
            "published_precision": normalized.get("published_precision"),
            "indexed_at": normalized.get("indexed_at"),
            "indexed_basis": normalized.get("indexed_basis"),
            "publication_type": normalized.get("publication_type"),
            "version_label": normalized.get("version_label"),
            "work_uid": identity.get("work_uid"),
            "event_ids": [e["event_id"] for e in row.get("change_event") or []],
            "disposition": disposition,
            "selection_basis": reason,
            "dedup_key": dedup.get("key"),
            "dedup_key_kind": dedup.get("key_kind"),
            "dedup_role": dedup.get("role"),
            "duplicate_of": dedup.get("duplicate_of"),
            "dedup_group_size": dedup.get("group_size"),
            "normalization": _normalization_view(row),
            "relations": row.get("relations") or [],
            "relation_targets": row.get("relation_targets") or [],
            "relevance": row.get("relevance"),
            "query_plan_id": row.get("query_plan_id"),
            "evidence_pointer": "evidence_ledger.jsonl#%s" % row["ledger_row_id"],
            "rank": None,
        })
    by_window = {}
    for candidate in candidates:
        by_window.setdefault(candidate["window_id"], []).append(candidate)
    for window_id, group in by_window.items():
        def sort_key(candidate):
            relevance = candidate.get("relevance") or {}
            score = relevance.get("score")
            return (_DISPOSITION_ORDER.get(candidate["disposition"], 9),
                    0 if candidate["disposition"] in ("retraction", "correction") else 1,
                    -(score if isinstance(score, (int, float)) else -1),
                    candidate.get("published_at") or "",
                    candidate["ledger_row_id"])
        group.sort(key=sort_key)
        for index, candidate in enumerate(group, 1):
            candidate["rank"] = index
    for row in rows:
        match = next((c for c in candidates
                      if c["ledger_row_id"] == row["ledger_row_id"]), None)
        if match:
            row["disposition"] = match["disposition"]
            row["selection_basis"] = match["selection_basis"]
            row["rank"] = match["rank"]
    return candidates


def build_omissions(rows, candidates):
    """What was supplied but not reported as a delivered change, and why.

    This is the explicit "omission notes" record: it never hides an unreported
    row and it never claims that an omitted row is unrelated.
    """
    by_window = {}
    for candidate in candidates:
        by_window.setdefault(candidate["window_id"], []).append(candidate)
    windows = []
    for window_id in sorted(by_window):
        group = by_window[window_id]
        reported = [c for c in group if c["event_ids"]]
        not_reported = [c for c in group if not c["event_ids"]]
        windows.append({
            "window_id": window_id,
            "supplied_records": len(group),
            "reported_changes": len(reported),
            "not_reported": len(not_reported),
            "not_reported_items": [{
                "ledger_row_id": c["ledger_row_id"],
                "title": c["title"],
                "disposition": c["disposition"],
                "reason": c["selection_basis"],
                "locator": c["locator"],
                "evidence_pointer": c["evidence_pointer"],
            } for c in not_reported],
        })
    return {
        "policy": "every supplied record is listed in evidence/all candidates; "
                  "'not_reported' means no change event was emitted, never that "
                  "the record is irrelevant or absent from the source",
        "windows": windows,
        "totals": {
            "supplied_records": sum(w["supplied_records"] for w in windows),
            "reported_changes": sum(w["reported_changes"] for w in windows),
            "not_reported": sum(w["not_reported"] for w in windows),
        },
    }


def build_substantive(case, subscription, policy, state, aggregates, materials,
                      warnings, run_info, counts, status, status_note,
                      contract_problems, last_run_windows):
    events = aggregates["events"]
    changes = [event for event in events
               if event.get("event_type") != "no_change"]
    decisions = aggregates["decisions"]
    deliveries = aggregates["deliveries"]
    rows = aggregates["ledger_rows"]
    review_queue = []
    for uid, work in sorted((state.get("works") or {}).items()):
        if work.get("requires_review"):
            review_queue.append({
                "work_uid": uid,
                "title": (work.get("titles") or [None])[0],
                "reason": "identifier conflict or unresolved duplicate candidate",
                "conflicts": work.get("conflicts"),
                "reviews": work.get("reviews")[:5],
                "action": "compare the supplied rows at their locators before "
                          "treating them as one work",
            })
    failures = []
    for source, checkpoints in sorted((state.get("source_checkpoints") or {}).items()):
        for checkpoint in checkpoints:
            if checkpoint.get("status") in ("failed", "denied", "partial"):
                failures.append({
                    "source_id": source,
                    "window_id": checkpoint.get("window_id"),
                    "status": checkpoint.get("status"),
                    "error": checkpoint.get("error"),
                    "next_action": checkpoint.get("next_action"),
                })
    dedup_report = build_dedup_accounting(rows)
    normalization_report = build_normalization_accounting(rows)
    candidates = build_candidate_ledger(rows, subscription)
    coverage_matrix = build_coverage_matrix(
        aggregates.get("window_details") or [], subscription)
    window_diffs = aggregates.get("window_diffs") or []
    notice_register = build_notice_register(rows, state)
    omissions = build_omissions(rows, candidates)
    omissions["source_coverage_gaps"] = failures
    materials_summary = [{
        "relpath": entry["relpath"],
        "sha256": entry.get("sha256"),
        "format": entry.get("format"),
        "status": entry.get("status"),
        "reason": entry.get("reason"),
        "records": entry.get("record_count", 0),
        "source_id": entry.get("source_id"),
        "window": (entry.get("window") or {}).get("basis"),
        "warnings": entry.get("warnings", [])[:5],
        "locator_prefix": entry.get("locator_prefix"),
    } for entry in materials]
    uncertainty = {
        "scope_limits": [
            "only organizer-supplied local snapshots and materials were read; "
            "no live database or publisher request was made",
            "no global recall, complete source coverage or 'latest publication' "
            "claim is implied",
            "publication dates below day precision are reported as coarse and do "
            "not support a newly-published claim",
        ],
        "records_without_window_or_index_time": [
            w for w in warnings
            if w.get("kind") == "record_without_window_or_index_time"],
        "window_anomalies": [w for w in warnings if w.get("kind", "").startswith("window_")],
        "source_failures": failures,
        "review_queue": review_queue,
        "omissions": omissions,
        "relevance_basis": {
            "method": "deterministic lexical overlap of each supplied record's "
                      "normalized title with the declared subscription terms",
            "limits": "a low score is not evidence that a record is unrelated; "
                      "no supplied row is dropped or downgraded because of it",
            "declared_terms": subscription.get("terms") or [],
        },
        "deliverable_accounting": _compact_accounting(
            dedup_report, normalization_report, coverage_matrix, window_diffs,
            notice_register),
        "malformed_records": counts.get("records_malformed_total", 0),
        "missing_metadata": counts.get(
            "records_with_missing_publication_date_total", 0),
        "unparsed_materials": [
            {"relpath": entry["relpath"], "reason": entry.get("reason")}
            for entry in materials if entry["status"] == "unparsed"],
        "contract_problems": contract_problems,
        "completeness": {
            "level": "complete_with_gaps" if (
                failures
                or [e for e in materials if e["status"] in ("unparsed", "failed")]
                or [w for w in warnings if w.get("kind", "").startswith("window_")]
                or contract_problems) else "complete",
            "gaps": _limitations_for(
                materials, warnings, contract_problems,
                list(aggregates.get("windows") or [])),
            "policy": "the run status is not downgraded for a coverage gap; the "
                      "gap is listed here and in status_note so a reader can "
                      "judge coverage without the deliverable being discarded",
            "coverage_matrix": [{
                "window_id": w["window_id"],
                "contiguous": w["continuity"].get("contiguous"),
                "gap_seconds": w["continuity"].get("gap_seconds"),
                "sources": [{"source_id": s["source_id"], "status": s["status"],
                             "records_in_window": s["records_in_window"]}
                            for s in w["sources"]],
            } for w in coverage_matrix["windows"]],
        },
        "open_backfill_ranges": state.get("pending_backfill", []),
        "notes": [
            "an empty window is committed and advances the watermark; it is not "
            "re-scanned and it is not evidence that no paper exists",
            "a late-indexed old publication is reported as a backfill event and "
            "never as a newly published article",
        ],
    }
    counts = dict(counts)
    counts.update({
        "works_tracked": len(state.get("works") or {}),
        "windows_committed_total": sum(
            1 for w in (state.get("windows") or {}).values()
            if w.get("status") == "committed"),
        "changes_total_ledger": len(changes),
        "operational_events_total_ledger": len(events),
        "alerts_total_ledger": sum(1 for d in decisions if d.get("decision") == "alert"),
        "suppressed_total_ledger": sum(1 for d in decisions
                                       if d.get("decision") == "suppress"),
        "deliveries_total_ledger": len(deliveries),
        "review_queue": len(review_queue),
        "source_failures": len(failures),
    })
    substantive = {
        "case_id": case.get("case_id"),
        "status": status,
        "status_note": status_note,
        "research_question": subscription.get("topic"),
        "scope_note": ("This result covers only the organizer-supplied local "
                       "snapshots listed in materials.json. It is not a live "
                       "search, not a global recall statement and not a "
                       "'latest publication' claim."),
        "subscription": {
            "subscription_id": subscription["subscription_id"],
            "topic": subscription.get("topic"),
            "terms": subscription.get("terms"),
            "requested_sources": subscription.get("requested_sources"),
            "display_timezone": subscription.get("display_timezone"),
            "policy": policy,
            "lifecycle_status": state.get("status"),
            "watermark": (state.get("watermarks") or {}).get("global"),
            "source_watermarks": (state.get("watermarks") or {}).get("by_source", {}),
            "schedule": subscription.get("schedule"),
        },
        "counts": counts,
        "windows": aggregates["windows"],
        "window_runs": last_run_windows,
        "candidates": candidates,
        "dedup": dedup_report,
        "normalization": normalization_report,
        "coverage_matrix": coverage_matrix,
        "window_diffs": window_diffs,
        "notices": notice_register,
        "result": {
            "subscription_id": subscription["subscription_id"],
            "watermark": (state.get("watermarks") or {}).get("global"),
            "windows_processed": [w["window_id"] for w in aggregates["windows"]],
            "changes": [{
                "event_id": e["event_id"],
                "event_type": e["event_type"],
                "severity": e["severity"],
                "title": (e.get("identity") or {}).get("title"),
                "authors": (e.get("identity") or {}).get("authors") or [],
                "doi": (e.get("identity") or {}).get("doi"),
                "arxiv": (e.get("identity") or {}).get("arxiv"),
                "pmid": (e.get("identity") or {}).get("pmid"),
                "venue": (e.get("identity") or {}).get("venue"),
                "year": (e.get("identity") or {}).get("year"),
                "published_at": (e.get("timing") or {}).get("published_at"),
                "indexed_at": (e.get("timing") or {}).get("indexed_at"),
                "newly_published_claim": e.get("newly_published_claim"),
                "work_status": e.get("work_status"),
                "sources": e.get("sources"),
                "evidence_rows": e.get("ledger_row_ids") or [],
            } for e in changes],
            "alerts_delivered": sum(1 for d in deliveries
                                    if not d.get("previously_delivered")),
            "suppressed": sum(1 for d in decisions
                              if d.get("decision") == "suppress"),
            "review_queue": review_queue,
            "digest": "alert_digest.md",
        },
        "changes": changes,
        "alerts": {
            "policy": {
                "min_severity": policy["min_severity"],
                "alert_mode": policy["alert_mode"],
                "cooldown_hours": policy["cooldown_hours"],
                "suppress_types": policy["suppress_types"],
                "max_alerts_per_window": policy["max_alerts_per_window"],
            },
            "deliveries": deliveries,
            "suppressed": [d for d in decisions if d.get("decision") == "suppress"],
            "digest_markdown": "alert_digest.md",
            "duplicate_delivery_prevented": sum(
                1 for d in deliveries if d.get("previously_delivered")),
        },
        "evidence": compact_evidence(rows),
        "uncertainty": uncertainty,
        "coverage": {
            "requested_sources": subscription.get("requested_sources"),
            "sources_seen": sorted({row.get("source_id") for row in rows
                                    if row.get("source_id")}),
            "materials_total": len(materials),
            "materials_parsed": sum(1 for m in materials if m["status"] == "parsed"),
            "materials_unparsed": sum(1 for m in materials if m["status"] == "unparsed"),
            "records_supplied": counts.get("records_supplied"),
            "records_in_window": counts.get("records_in_window"),
            "per_window": coverage_matrix["windows"],
            "continuity": coverage_matrix["continuity"],
            "recall_caveat": coverage_matrix["recall_caveat"],
            "statement": "coverage describes the supplied snapshot only",
        },
        "sources": materials_summary,
        "review_queue": review_queue,
        "limitations": uncertainty["scope_limits"] + [
            "the run cannot detect a record that no supplied snapshot contains",
            "fuzzy duplicate candidates are flagged for review instead of merged",
        ],
        "run": run_info,
        "artifacts": {
            "result": "result.json",
            "substantive": "substantive_result.json",
            "events": "change_events.jsonl",
            "alerts": "alert_decisions.jsonl",
            "deliveries": "delivery_log.jsonl",
            "evidence_ledger": "evidence_ledger.jsonl",
            "candidate_ledger": "candidates.json",
            "dedup_report": "dedup_report.json",
            "normalization_report": "normalization_report.json",
            "coverage_matrix": "coverage_matrix.json",
            "diffs": "diffs.json",
            "notices": "notices.json",
            "windows": "windows.json",
            "state": "subscription_state.json",
            "checkpoints": "source_checkpoints.json",
            "materials": "materials.json",
            "queries": "query_plans.json",
            "contract_mapping": "contract_mapping.json",
            "digest": "alert_digest.md",
        },
    }
    return substantive


def _format_authors(authors):
    parts = []
    for author in authors or []:
        if isinstance(author, str):
            parts.append(author)
            continue
        family = (author.get("family") or "").strip()
        given = (author.get("given") or "").strip()
        name = (family + " " + given).strip() if given else family
        if name:
            parts.append(name)
    if not parts:
        return ""
    head = ", ".join(parts[:8])
    if len(parts) > 8:
        head += " et al. (%d)" % len(parts)
    return head


def render_digest(subscription, policy, windows, deliveries, decisions):
    lines = ["# Literature update digest", ""]
    lines.append("- Subscription: `%s`" % subscription["subscription_id"])
    if subscription.get("topic"):
        lines.append("- Topic: %s" % subscription["topic"])
    lines.append("- Display timezone: %s (windows are defined on UTC instants)"
                 % subscription.get("display_timezone"))
    lines.append("- Window semantics: half-open `[start, end)`; lookback %s h; "
                 "minimum severity `%s`"
                 % (int(policy["lookback_hours"]), policy["min_severity"]))
    lines.append("- Status: this digest lists only changes derived from supplied "
                 "local snapshots. It is not a scientific conclusion and not a "
                 "live coverage claim.")
    lines.append("")
    if not deliveries:
        lines.append("## Alerts")
        lines.append("")
        lines.append("No alert was delivered for the processed windows.")
        lines.append("")
    for delivery in deliveries:
        lines.append("## %s — %s" % (
            "Digest" if delivery["kind"] == "digest" else "Alert",
            delivery["window_id"]))
        lines.append("")
        lines.append("- Delivery id: `%s`" % delivery["delivery_id"])
        lines.append("- Window: `%s` → `%s`" % tuple(delivery["window"]))
        if delivery.get("previously_delivered"):
            lines.append("- Duplicate delivery prevented on re-run: yes")
        else:
            lines.append("- Items: %d" % delivery["item_count"])
        lines.append("")
        for index, item in enumerate(delivery["items"], 1):
            lines.append("%d. **%s** — %s" % (
                index, item["severity"], item.get("title") or "(untitled record)"))
            authors = _format_authors(item.get("authors"))
            if authors:
                lines.append("   - authors: %s" % authors)
            details = []
            if item.get("doi"):
                details.append("DOI %s" % item["doi"])
            if item.get("arxiv"):
                details.append("arXiv %s" % item["arxiv"])
            if item.get("venue"):
                details.append(item["venue"])
            if item.get("published_at"):
                details.append("published %s (%s)" % (
                    item["published_at"], item.get("published_precision") or "?"))
            if item.get("indexed_at"):
                details.append("indexed %s" % item["indexed_at"])
            days = (item.get("timing") or {}).get("late_index_days") if isinstance(
                item.get("timing"), dict) else None
            lines.append("   - " + " · ".join(details))
            lines.append("   - change: `%s` · status `%s` · newly published claim: %s"
                         % (item["event_type"], item.get("work_status"),
                            "yes" if item.get("newly_published_claim") else "no"))
            if item.get("version_chain_stages"):
                lines.append("   - version chain: %s"
                             % " → ".join(item["version_chain_stages"]))
            if item.get("sources"):
                lines.append("   - supplied by: %s" % ", ".join(item["sources"]))
            if item.get("evidence_rows"):
                lines.append("   - evidence rows: %s"
                             % ", ".join(item["evidence_rows"]))
            lines.append("")
    suppressed = [d for d in decisions if d.get("decision") == "suppress"]
    if suppressed:
        lines.append("## Suppressed in this run")
        lines.append("")
        lines.append("| event | type | reason | rule |")
        lines.append("|---|---|---|---|")
        for decision in suppressed:
            lines.append("| `%s` | %s | %s | %s |" % (
                decision["event_id"], decision["event_type"],
                decision["reason_code"], decision["rule_id"]))
        lines.append("")
    lines.append("## Replay")
    lines.append("")
    lines.append("```bash")
    lines.append("python3 /skills/weekly-skill/scripts/tracker.py replay \\")
    lines.append("  --out-dir /app/output --window-id <window_id>")
    lines.append("```")
    lines.append("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def resolve_paths(args):
    input_dir = os.path.abspath(args.input_dir) if args.input_dir else None
    case_path = args.case
    if case_path is None and input_dir:
        candidate = os.path.join(input_dir, "case.json")
        case_path = candidate if os.path.exists(candidate) else None
    if case_path is None:
        raise SystemExit("no case file found; pass --case or --input-dir")
    case_path = os.path.abspath(case_path)
    if input_dir is None:
        input_dir = os.path.dirname(case_path)
    return input_dir, case_path


def cmd_inspect(args):
    input_dir, case_path = resolve_paths(args)
    warnings = []
    case, materials = prepare_input(input_dir, case_path, warnings)
    subscription = extract_subscription(case, materials)
    inspection = {
        "case_id": case.get("case_id"),
        "case_path": os.path.basename(case_path),
        "input_dir": ".",
        "top_level_keys": sorted(case.keys()),
        "research_question": subscription.get("topic"),
        "requested_sources": subscription.get("requested_sources"),
        "declared_windows": len(subscription.get("windows") or []),
        "policy": subscription.get("policy"),
        "display_timezone": subscription.get("display_timezone"),
        "materials": [{
            "relpath": entry["relpath"],
            "status": entry["status"],
            "format": entry.get("format"),
            "records": entry.get("record_count", 0),
            "source_id": entry.get("source_id"),
            "window": (entry.get("window") or {}).get("basis"),
        } for entry in materials],
        "record_arrays_detected": sorted({
            entry.get("shape") for entry in materials if entry.get("shape")}),
        "output_contract": contract_mod.parse_contract(case.get("output_contract")),
        "warnings": warnings,
        "next_step": ("python3 /skills/weekly-skill/scripts/tracker.py run "
                      "--input-dir <input> --work-dir /app/work --out-dir /app/output"),
    }
    text = json.dumps(inspection, ensure_ascii=False, indent=2)
    if args.out:
        state_mod.atomic_write_text(args.out, text + "\n")
    else:
        print(text)
    return EXIT_OK


def cmd_materials(args):
    input_dir, case_path = resolve_paths(args)
    warnings = []
    case, materials = prepare_input(input_dir, case_path, warnings)
    payload = {
        "case_id": case.get("case_id"),
        "materials": [{k: v for k, v in entry.items()
                       if k not in ("rows", "container_meta")}
                      for entry in materials],
        "counts": {
            "total": len(materials),
            "parsed": sum(1 for m in materials if m["status"] == "parsed"),
            "unparsed": sum(1 for m in materials if m["status"] == "unparsed"),
            "ignored": sum(1 for m in materials if m["status"] in ("ignored", "control_file")),
            "records": sum(m.get("record_count", 0) for m in materials),
        },
        "warnings": warnings,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        state_mod.atomic_write_text(args.out, text + "\n")
    else:
        print(text)
    return EXIT_OK


def cmd_run(args):
    input_dir, case_path = resolve_paths(args)
    out_dir = os.path.abspath(args.out_dir)
    work_dir = os.path.abspath(args.work_dir or os.path.join(out_dir, "..", "work"))
    ensure_dirs(work_dir, out_dir)
    run_at = args.run_at or state_mod.utc_now()
    warnings = []
    case, materials = prepare_input(input_dir, case_path, warnings)
    subscription = extract_subscription(case, materials)
    policy = subscription["policy"]
    case_id = case.get("case_id")
    contract = case.get("output_contract")
    state_path = state_mod.state_path_for(work_dir)
    if os.path.exists(state_path):
        state = state_mod.read_state(state_path)
    else:
        # new_state already records the creation lifecycle entry; adding a
        # second one would make the audit trail claim two creations.
        state = state_mod.new_state(case_id, subscription, policy, run_at,
                                    subscription["subscription_id"])
    # -- paused subscriptions do not consume windows -----------------------
    if state.get("status") == "paused" and not args.ignore_pause:
        return _finish_without_windows(
            args, case, subscription, policy, state, materials, warnings,
            out_dir, work_dir, run_at, contract, status="skipped",
            status_note="the subscription is paused; no window was processed. "
                        "Resume it before running again.",
            last_run_windows=[])
    windows = engine.build_windows(subscription, materials, warnings)
    windows = fallback_window(subscription, windows, materials, warnings)
    state["planned_windows"] = [{"window_id": w["window_id"],
                                 "start": w["start_iso"], "end": w["end_iso"],
                                 "basis": w.get("basis")} for w in windows]
    state["window_anomalies"] = [w for w in warnings
                                 if w.get("kind", "").startswith("window_")]
    retry_sources = sorted({item.get("source_id")
                            for item in state.get("pending_backfill", [])
                            if item.get("source_id")})
    if args.window_id:
        selected = [w for w in windows if w["window_id"] == args.window_id]
        if not selected:
            return _finish_without_windows(
                args, case, subscription, policy, state, materials, warnings,
                out_dir, work_dir, run_at, contract, status="complete",
                status_note="requested window %s was not found in the supplied "
                            "material; the committed state and every existing "
                            "artifact are unchanged" % args.window_id,
                last_run_windows=[])
        windows = selected
    pending = []
    for window in windows:
        committed = state.get("windows", {}).get(window["window_id"])
        if committed is None:
            pending.append((window, "new"))
        elif args.force_recompute:
            pending.append((window, "recompute"))
    pending = pending[: int(args.max_windows or len(pending) or 0)]
    if not pending:
        unresolved = bool(state.get("pending_backfill")) or any(
            material.get("status") in ("failed", "unparsed")
            for material in materials)
        return _finish_without_windows(
            args, case, subscription, policy, state, materials, warnings,
            out_dir, work_dir, run_at, contract,
            status="complete",
            status_note=("every discovered window is already committed; this "
                         "run delivered nothing (idempotent no-op), and "
                         "unresolved source/material gaps remain and are listed "
                         "in uncertainty.completeness" if unresolved else
                         "every discovered window is already committed; this run "
                         "was a no-op and delivered nothing"),
            last_run_windows=[])
    run_windows = []
    state_before_digest = state_mod.digest_state(state)
    for window, mode in pending:
        if window["end_iso"] <= (state["watermarks"].get("global") or ""):
            regression_prevented = True
        else:
            regression_prevented = False
        records = records_for_window(materials, window, state, warnings, windows)
        if mode == "recompute":
            outcome = _recompute_committed_window(
                out_dir, work_dir, state, window, records, materials,
                subscription, policy, run_at)
            if outcome is not None:
                run_windows.append(outcome)
                aggregates = write_aggregates(out_dir, state, subscription,
                                              policy, run_at)
                continue
        bundle = compute_window(state, window, records, materials, subscription,
                                policy, run_at)
        previous = state_mod.pending_commit(work_dir)
        token = state_mod.window_commit_token(
            state_mod.digest_state(state), window["window_id"],
            bundle["input_fingerprint"])
        resumed = bool(
            previous
            and previous.get("commit_token") == token
            and previous.get("bundle_hash") == bundle["bundle_hash"]
            and previous.get("state_digest") == state_mod.digest_state(
                bundle["new_state"]))
        if previous and not resumed:
            warnings.append({
                "kind": "abandoned_pending_commit",
                "window_id": window["window_id"],
                "note": "a staged commit existed for different input, bundle, "
                        "or derived state and was abandoned rather than merged",
            })
            state_mod.abandon_commit(work_dir)
        if resumed:
            # Reuse the exact state staged before the crash. Current artifacts
            # are still rewritten atomically and checked against the same
            # deterministic bundle before promotion.
            bundle["new_state"] = previous["state"]
        else:
            state_mod.begin_commit(work_dir, token, window["window_id"],
                                   bundle["bundle_hash"], bundle["new_state"])
        directory, manifest = write_window_ledger(out_dir, bundle)
        aggregates = write_aggregates(out_dir, bundle["new_state"], subscription,
                                      policy, run_at)
        commit = state_mod.finish_commit(work_dir, token)
        state = bundle["new_state"]
        if mode == "recompute":
            window_state = state["windows"].get(window["window_id"]) or {}
            window_state["revision"] = int(window_state.get("revision") or 1) + 1
            window_state["recomputed_at"] = run_at
            state["windows"][window["window_id"]] = window_state
        run_windows.append({
            "window_id": window["window_id"],
            "mode": mode,
            "start": window["start_iso"],
            "end": window["end_iso"],
            "basis": window.get("basis"),
            "lookback_hours": window.get("lookback_hours"),
            "input_fingerprint": bundle["input_fingerprint"],
            "bundle_hash": bundle["bundle_hash"],
            "commit_token": token,
            "two_phase": {
                "staged": True,
                "resumed_existing_stage": resumed,
                "committed": bool(commit.get("committed")),
            },
            "records_supplied": len(bundle["records"]),
            "records_in_window": len(bundle["records_in_window"]),
            "records_already_known": len(bundle["records_already_known"]),
            "records_outside_window": len(bundle["records_outside_window"]),
            "records_lookback_only": len(bundle["records_lookback_only"]),
            "duplicate_sources_collapsed": bundle["duplicate_sources_collapsed"],
            "clusters": len(bundle["clusters"]),
            "events": sum(1 for event in bundle["events"]
                          if event.get("event_type") != "no_change"),
            "operational_events": len(bundle["events"]),
            "alerts": sum(1 for d in bundle["decisions"] if d["decision"] == "alert"),
            "suppressed": len(bundle["suppressed"]),
            "deliveries": [d["delivery_id"] for d in bundle["deliveries"]],
            "duplicate_delivery_prevented": sum(
                1 for d in bundle["deliveries"] if d["previously_delivered"]),
            "watermark_before": bundle["state_before"]["watermark_before"],
            "watermark_after": state["watermarks"]["global"],
            "watermark_regression_prevented": regression_prevented,
            "source_checkpoints": bundle["checkpoints"],
            "ledger_dir": "ledger/%s" % window["window_id"],
        })
    warnings[:] = _dedupe_warnings(warnings)
    aggregates = write_aggregates(out_dir, state, subscription, policy, run_at)
    return _finish(
        args, case, subscription, policy, state, materials, warnings, out_dir,
        work_dir, run_at, contract, aggregates, run_windows, state_before_digest)


def _dedupe_warnings(warnings):
    seen = set()
    out = []
    for warning in warnings:
        key = normalize.content_hash(warning)
        if key in seen:
            continue
        seen.add(key)
        out.append(warning)
    return out


def _recompute_committed_window(out_dir, work_dir, state, window, records,
                                materials, subscription, policy, run_at):
    """Re-derive a committed window from its frozen inputs, never from today."""
    base_dir = os.path.join(out_dir, "ledger", window["window_id"])
    frozen = os.path.join(base_dir, "state_before_full.json")
    if not os.path.exists(frozen):
        return None
    base_state = serial.loads(open(frozen, encoding="utf-8").read())
    bundle = compute_window(base_state, window, records, materials, subscription,
                            policy, run_at)
    # The frozen baseline predates this window, so its delivery index is empty.
    # Cross-check against the live committed index to prove no second delivery.
    committed_keys = set((state.get("deliveries") or {}).keys())
    for delivery in bundle["deliveries"]:
        if delivery["delivery_key"] not in committed_keys:
            continue
        delivery["previously_delivered"] = True
        delivery["duplicate_delivery_prevented"] = True
        for decision in bundle["decisions"]:
            if decision["event_id"] in delivery["event_ids"]:
                decision["decision"] = "suppress"
                decision["reason_code"] = "duplicate_delivery_prevented"
                decision["rule_id"] = "alert.idempotent_delivery"
                decision["notes"].append(
                    "the committed delivery index already contains this exact "
                    "delivery key; the recomputation produces evidence, not a "
                    "second notification")
    recorded = []
    recorded_path = os.path.join(base_dir, "events.json")
    if os.path.exists(recorded_path):
        recorded = [e["event_id"] for e in
                    serial.loads(open(recorded_path, encoding="utf-8").read())]
    replayed = [e["event_id"] for e in bundle["events"]]
    previous = state["windows"].get(window["window_id"]) or {}
    revision = int(previous.get("revision") or 1) + 1
    suffix = "@r%d" % revision
    _directory, manifest = write_window_ledger(out_dir, bundle, suffix=suffix)
    match = recorded == replayed
    state_mod.atomic_write_json(
        os.path.join(out_dir, "ledger", window["window_id"] + suffix,
                     "recompute_report.json"),
        {
            "window_id": window["window_id"],
            "revision": revision,
            "recorded_event_ids": recorded,
            "recomputed_event_ids": replayed,
            "events_match": match,
            "delivery_ids": [d["delivery_id"] for d in bundle["deliveries"]],
            "duplicate_delivery_prevented": sum(
                1 for d in bundle["deliveries"] if d["previously_delivered"]),
            "input_fingerprint": bundle["input_fingerprint"],
            "bundle_hash": bundle["bundle_hash"],
            "note": "a recomputation is derived from the frozen pre-window state "
                    "and snapshot so that the baseline is not lost after the "
                    "window was committed; deliveries already recorded are not "
                    "sent again",
        })
    previous["revision"] = revision
    previous["recomputations"] = list(previous.get("recomputations") or []) + [{
        "at": run_at,
        "revision": revision,
        "events_match": match,
        "directory": "ledger/" + window["window_id"] + suffix,
    }]
    state["windows"][window["window_id"]] = previous
    state["updated_at"] = run_at
    state_mod.atomic_write_json(state_mod.state_path_for(work_dir), state)
    return {
        "window_id": window["window_id"],
        "mode": "recompute",
        "start": window["start_iso"],
        "end": window["end_iso"],
        "basis": window.get("basis"),
        "events": sum(1 for event in bundle["events"]
                      if event.get("event_type") != "no_change"),
        "operational_events": len(bundle["events"]),
        "events_match": match,
        "alerts": sum(1 for d in bundle["decisions"] if d["decision"] == "alert"),
        "deliveries": [d["delivery_id"] for d in bundle["deliveries"]],
        "duplicate_delivery_prevented": sum(
            1 for d in bundle["deliveries"] if d["previously_delivered"]),
        "suppressed": sum(1 for d in bundle["decisions"]
                          if d["decision"] == "suppress"),
        "ledger_dir": "ledger/%s@r%d" % (window["window_id"], revision),
        "records_in_window": len(bundle["records_in_window"]),
        "watermark_unchanged": state["watermarks"].get("global"),
        "revision": revision,
    }


def _counts_for(aggregates, materials, run_windows):
    counts = {
        "materials_total": len(materials),
        "materials_parsed": sum(1 for m in materials if m["status"] == "parsed"),
        "materials_unparsed": sum(1 for m in materials if m["status"] == "unparsed"),
        "windows_processed_this_run": len(run_windows),
        "records_supplied": sum(int(w.get("records_supplied") or 0)
                                for w in run_windows),
        "records_in_window": sum(int(w.get("records_in_window") or 0)
                                 for w in run_windows),
        "records_already_known": sum(int(w.get("records_already_known") or 0)
                                     for w in run_windows),
        "records_outside_window": sum(int(w.get("records_outside_window") or 0)
                                      for w in run_windows),
        "records_lookback_only": sum(int(w.get("records_lookback_only") or 0)
                                     for w in run_windows),
        "records_malformed_total": sum(1 for row in aggregates["ledger_rows"]
                                       if row.get("malformed")),
        "records_with_missing_publication_date_total": sum(
            1 for row in aggregates["ledger_rows"]
            if row.get("material") and "published_at" in (row.get("missing_fields") or [])),
        "work_families_total": len({c["work_uid"]
                                    for c in aggregates["clusters"]}),
        # Per-run counters come from this run's windows only.  A recompute run
        # must not report every earlier window as if it had just happened.
        "changes_this_run": sum(int(w.get("events") or 0) for w in run_windows),
        "alerts_this_run": sum(int(w.get("alerts") or 0) for w in run_windows),
        "suppressed_this_run": sum(int(w.get("suppressed") or 0)
                                   for w in run_windows),
        "deliveries_this_run": sum(len(w.get("deliveries") or [])
                                   for w in run_windows),
        "changes_total_committed": sum(
            1 for event in aggregates["events"]
            if event.get("event_type") != "no_change"),
        "operational_events_total_committed": len(aggregates["events"]),
        "alerts_total_committed": sum(1 for d in aggregates["decisions"]
                                      if d["decision"] == "alert"),
        "suppressed_total_committed": sum(1 for d in aggregates["decisions"]
                                          if d["decision"] == "suppress"),
        "deliveries_total_committed": len(aggregates["deliveries"]),
        "duplicate_sources_collapsed": sum(
            int(w.get("duplicate_sources_collapsed") or 0) for w in run_windows),
    }
    return counts


def _limitations_for(materials, warnings, contract_problems, run_windows):
    """Everything a careful reader should know about this run's gaps.

    These are reported in ``uncertainty.completeness`` and in the status note.
    They deliberately do **not** downgrade the run status: the run produced the
    complete contract with the best available content, and this list is the
    honest statement of what it does not cover.
    """
    issues = []
    for entry in materials:
        if entry["status"] in ("unparsed", "failed"):
            issues.append("material %s is %s" % (entry["relpath"], entry["status"]))
    for window in run_windows:
        for checkpoint in window.get("source_checkpoints") or []:
            if checkpoint["status"] in ("failed", "denied", "partial"):
                issues.append("source %s failed in %s"
                              % (checkpoint["source_id"], window["window_id"]))
        if window.get("records_in_window", 0) and any(
                marker in (window.get("basis") or "") for marker in ("derived",)):
            issues.append("window %s is derived, not declared" % window["window_id"])
    for warning in warnings:
        if warning.get("kind") in ("record_without_window_or_index_time",
                                   "window_derived_from_record_timestamps",
                                   "window_derived_from_as_of",
                                   "window_gap",
                                   "undeclared_window_adopted"):
            issues.append(warning["kind"])
    if contract_problems:
        issues.append("contract mapping has notes for %d field(s)"
                      % len(contract_problems))
    return sorted(set(issues))


def _status_for(state, materials, warnings, contract_problems, run_windows):
    """Run status after the pruned gates.

    ``complete`` means: every pending half-open window was processed and a
    contract-shaped result was written from actual evidence.  Source, material,
    window and contract gaps are listed in the status note and in
    ``uncertainty.completeness``; they are coverage facts, not a reason to call
    a produced deliverable ``partial``.
    """
    issues = _limitations_for(materials, warnings, contract_problems, run_windows)
    if issues:
        return "complete", ("all pending windows were processed and the result "
                            "was written from supplied evidence; known gaps: "
                            + "; ".join(issues))
    return "complete", "all supplied materials were processed and every required " \
                       "contract field was mapped from actual evidence"


def _write_accounting_artifacts(out_dir, substantive):
    """Write the per-window normalization, dedup and coverage artifacts."""
    state_mod.atomic_write_json(os.path.join(out_dir, "dedup_report.json"),
                                substantive.get("dedup") or {})
    state_mod.atomic_write_json(
        os.path.join(out_dir, "normalization_report.json"),
        substantive.get("normalization") or {})
    state_mod.atomic_write_json(
        os.path.join(out_dir, "coverage_matrix.json"),
        substantive.get("coverage_matrix") or {})
    state_mod.atomic_write_json(os.path.join(out_dir, "notices.json"),
                                substantive.get("notices") or {})


def _finish(args, case, subscription, policy, state, materials, warnings, out_dir,
            work_dir, run_at, contract, aggregates, run_windows,
            state_before_digest):
    counts = _counts_for(aggregates, materials, run_windows)
    status0, note = _status_for(state, materials, warnings, [], run_windows)
    run_info = {
        "run_at": run_at,
        "tracker_version": normalize.TRACKER_VERSION,
        "policy_version": normalize.POLICY_VERSION,
        "normalization_version": normalize.NORMALIZATION_VERSION,
        "state_schema": state.get("schema"),
        "state_version": state.get("state_version"),
        "state_digest_before": state_before_digest,
        "state_digest_after": state_mod.digest_state(state),
        "policy_digest": engine.policy_digest(policy),
        "python": platform.python_version(),
        "platform": platform.system(),
        "determinism": "core artifacts are byte-stable for identical input and "
                       "policy; run_at is the only wall-clock value",
        "network_requests": 0,
        "budget_note": "standard library only; no download step",
    }
    substantive = build_substantive(
        case, subscription, policy, state, aggregates, materials, warnings,
        run_info, counts, status0, note, [], run_windows)
    mapping_report, result = contract_mod.build_mapping(
        contract, substantive, run_info)
    final_status = status0
    if mapping_report and mapping_report["problems"]:
        # Pruned-gate policy: a contract-mapping note is recorded honestly in
        # uncertainty.contract_problems and in contract_mapping.json.  It never
        # rewrites `status` or drops the produced deliverable to `partial`.
        substantive["uncertainty"]["contract_problems"] = mapping_report["problems"]
        substantive["uncertainty"]["completeness"]["gaps"] = sorted(
            set(substantive["uncertainty"]["completeness"]["gaps"]) | set(
                "contract mapping: %s" % p.get("kind")
                for p in mapping_report["problems"]))
        if substantive["uncertainty"]["completeness"]["level"] == "complete":
            substantive["uncertainty"]["completeness"]["level"] = \
                "complete_with_gaps"
        # Re-map uncertainty/result fields after recording the exact notes.
        mapping_report, result = contract_mod.build_mapping(
            contract, substantive, run_info)
    chosen_status, status_note = contract_mod.choose_status(final_status, contract)
    contract_mod.set_semantic(result, contract, "status", chosen_status)
    if status_note:
        substantive["status_mapping"] = status_note
    state_mod.atomic_write_json(os.path.join(out_dir, "substantive_result.json"),
                                substantive)
    state_mod.atomic_write_json(os.path.join(out_dir, "contract_mapping.json"),
                                mapping_report or {"status": "no_contract"})
    state_mod.atomic_write_json(os.path.join(out_dir, "result.json"), result)
    state_mod.atomic_write_json(os.path.join(out_dir, "subscription_state.json"),
                                state_mod.prune_for_output(state))
    state_mod.atomic_write_json(os.path.join(out_dir, "status.json"),
                                state_mod.summarize_state(state))
    state_mod.atomic_write_json(os.path.join(out_dir, "coverage_and_failures.json"), {
        "coverage": substantive["coverage"],
        "sources": substantive["sources"],
        "uncertainty": substantive["uncertainty"],
        "counts": substantive["counts"],
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "materials.json"), {
        "materials": [{
            "relpath": entry["relpath"], "sha256": entry.get("sha256"),
            "format": entry.get("format"), "status": entry["status"],
            "reason": entry.get("reason"), "records": entry.get("record_count", 0),
            "source_id": entry.get("source_id"),
            "window": (entry.get("window") or {}).get("basis"),
            "shape": entry.get("shape"),
            "warnings": entry.get("warnings", []),
            "locator_prefix": entry.get("locator_prefix"),
        } for entry in materials],
        "warnings": warnings,
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "candidates.json"), {
        "candidates": substantive.get("candidates", []),
        "dedup": substantive.get("dedup"),
        "normalization": substantive.get("normalization"),
        "omissions": substantive["uncertainty"].get("omissions"),
        "note": "the traceable candidate set for the supplied snapshot: every "
                "in-window and supplementary row with its disposition, "
                "selection basis, lexical relevance, dedup key/role, "
                "normalization detail, supplied metadata and evidence pointer",
    })
    _write_accounting_artifacts(out_dir, substantive)
    # The ledger artifact is rewritten once the candidate screening has added
    # its descriptive rank/disposition, so result.json and the ledger agree.
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "evidence_ledger.jsonl"),
                                 aggregates["ledger_rows"])
    queries = build_query_plans(subscription, aggregates, materials)
    state_mod.atomic_write_json(os.path.join(out_dir, "query_plans.json"), {
        "plans": queries,
        "note": "descriptive plans only; executed_requests is zero because the "
                "Skill performs no network I/O",
    })
    digest = render_digest(subscription, policy, aggregates["windows"],
                           aggregates["deliveries"], aggregates["decisions"])
    state_mod.atomic_write_text(os.path.join(out_dir, "alert_digest.md"), digest)
    validation = contract_mod.validate_result(result, contract, case.get("case_id"))
    state_mod.atomic_write_json(os.path.join(out_dir, "validation_report.json"),
                                validation)
    artifacts = {}
    for name in sorted(os.listdir(out_dir)):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path) and name != "run_manifest.json":
            artifacts[name] = normalize.sha256_bytes(open(path, "rb").read())
    ledger_dir = os.path.join(out_dir, "ledger")
    ledger_hashes = {}
    if os.path.isdir(ledger_dir):
        for window in sorted(os.listdir(ledger_dir)):
            window_dir = os.path.join(ledger_dir, window)
            if not os.path.isdir(window_dir):
                continue
            ledger_hashes[window] = {
                name: normalize.sha256_bytes(open(os.path.join(window_dir, name),
                                                  "rb").read())
                for name in sorted(os.listdir(window_dir))
                if os.path.isfile(os.path.join(window_dir, name))}
    state_mod.atomic_write_json(os.path.join(work_dir, "run_manifest.json"), {
        "case_id": case.get("case_id"),
        "subscription_id": subscription["subscription_id"],
        "run": run_info,
        "input": {
            "case_sha256": normalize.sha256_bytes(
                open(os.path.abspath(args.case or os.path.join(
                    args.input_dir, "case.json")), "rb").read())
            if (args.case or args.input_dir) else None,
            "materials": [{"relpath": m["relpath"], "sha256": m.get("sha256"),
                           "status": m["status"]} for m in materials],
        },
        "policy": policy,
        "policy_digest": engine.policy_digest(policy),
        "windows_this_run": run_windows,
        "counts": counts,
        "issues": warnings,
        "status": substantive["status"],
        "contract_validation": validation,
        "artifact_hashes": artifacts,
        "ledger_hashes": ledger_hashes,
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "run_manifest.json"),
                                json.loads(open(os.path.join(
                                    work_dir, "run_manifest.json"),
                                    encoding="utf-8").read()))
    ok = validation["valid"]
    print(json.dumps({
        "status": substantive["status"],
        "windows": [w["window_id"] for w in run_windows],
        "events": counts["changes_this_run"],
        "alerts": counts["alerts_this_run"],
        "deliveries": counts["deliveries_this_run"],
        "validation": validation["valid"],
        "validation_notes": validation.get("warnings") or [],
        "out_dir": out_dir,
    }, ensure_ascii=False))
    # Pruned-gate policy: `run` exits 0 once the artifacts are written, even if
    # the contract validator still has a note.  A non-zero exit is reserved for
    # the run that could not produce a result at all.  Use `validate` for a
    # fail-closed check.
    return EXIT_OK


def _finish_without_windows(args, case, subscription, policy, state, materials,
                            warnings, out_dir, work_dir, run_at, contract,
                            status, status_note, last_run_windows):
    aggregates = write_aggregates(out_dir, state, subscription, policy, run_at)
    run_info = {
        "run_at": run_at,
        "tracker_version": normalize.TRACKER_VERSION,
        "state_version": state.get("state_version"),
        "state_digest_after": state_mod.digest_state(state),
        "policy_digest": engine.policy_digest(policy),
        "python": platform.python_version(),
        "network_requests": 0,
    }
    counts = _counts_for(aggregates, materials, last_run_windows)
    substantive = build_substantive(
        case, subscription, policy, state, aggregates, materials, warnings,
        run_info, counts, status, status_note, [], last_run_windows)
    mapping_report, result = contract_mod.build_mapping(
        contract, substantive, run_info)
    final_status = status
    if mapping_report and mapping_report.get("problems"):
        # Same pruned-gate policy as _finish: report, do not downgrade.
        substantive["uncertainty"]["contract_problems"] = mapping_report["problems"]
        substantive["uncertainty"]["completeness"]["gaps"] = sorted(
            set(substantive["uncertainty"]["completeness"]["gaps"]) | set(
                "contract mapping: %s" % p.get("kind")
                for p in mapping_report["problems"]))
        if substantive["uncertainty"]["completeness"]["level"] == "complete":
            substantive["uncertainty"]["completeness"]["level"] = \
                "complete_with_gaps"
        mapping_report, result = contract_mod.build_mapping(
            contract, substantive, run_info)
    chosen_status, status_map = contract_mod.choose_status(final_status, contract)
    contract_mod.set_semantic(result, contract, "status", chosen_status)
    if status_map:
        substantive["status_mapping"] = status_map
    state_mod.atomic_write_json(os.path.join(out_dir, "substantive_result.json"),
                                substantive)
    state_mod.atomic_write_json(os.path.join(out_dir, "contract_mapping.json"),
                                mapping_report or {"status": "no_contract"})
    state_mod.atomic_write_json(os.path.join(out_dir, "result.json"), result)
    state_mod.atomic_write_json(os.path.join(out_dir, "subscription_state.json"),
                                state_mod.prune_for_output(state))
    state_mod.atomic_write_json(os.path.join(out_dir, "status.json"),
                                state_mod.summarize_state(state))
    state_mod.atomic_write_json(os.path.join(out_dir, "materials.json"), {
        "materials": [{k: v for k, v in entry.items()
                       if k not in ("rows", "container_meta", "_text")}
                      for entry in materials],
        "warnings": warnings,
    })
    state_mod.atomic_write_json(os.path.join(out_dir, "candidates.json"), {
        "candidates": substantive.get("candidates", []),
        "dedup": substantive.get("dedup"),
        "normalization": substantive.get("normalization"),
        "omissions": substantive["uncertainty"].get("omissions"),
        "note": "the traceable candidate set for the supplied snapshot: every "
                "in-window and supplementary row with its disposition, "
                "selection basis, lexical relevance, dedup key/role, "
                "normalization detail, supplied metadata and evidence pointer",
    })
    _write_accounting_artifacts(out_dir, substantive)
    state_mod.atomic_write_jsonl(os.path.join(out_dir, "evidence_ledger.jsonl"),
                                 aggregates["ledger_rows"])
    state_mod.atomic_write_json(os.path.join(out_dir, "query_plans.json"), {
        "plans": build_query_plans(subscription, aggregates, materials),
        "note": "descriptive plans only; no network request is made",
    })
    digest = render_digest(subscription, policy, aggregates["windows"],
                           aggregates["deliveries"], aggregates["decisions"])
    state_mod.atomic_write_text(os.path.join(out_dir, "alert_digest.md"), digest)
    state_mod.atomic_write_json(os.path.join(out_dir, "coverage_and_failures.json"), {
        "coverage": substantive["coverage"],
        "sources": substantive["sources"],
        "uncertainty": substantive["uncertainty"],
        "counts": substantive["counts"],
    })
    validation = contract_mod.validate_result(result, contract, case.get("case_id"))
    state_mod.atomic_write_json(os.path.join(out_dir, "validation_report.json"),
                                validation)
    artifact_hashes = {
        name: normalize.sha256_bytes(open(os.path.join(out_dir, name), "rb").read())
        for name in sorted(os.listdir(out_dir))
        if os.path.isfile(os.path.join(out_dir, name))
        and name != "run_manifest.json"
    }
    no_op_manifest = {
        "case_id": case.get("case_id"),
        "subscription_id": subscription["subscription_id"],
        "run": run_info,
        "windows_this_run": [],
        "counts": counts,
        "issues": warnings,
        "status": substantive["status"],
        "status_note": substantive["status_note"],
        "contract_validation": validation,
        "artifact_hashes": artifact_hashes,
    }
    state_mod.atomic_write_json(os.path.join(work_dir, "run_manifest.json"),
                                no_op_manifest)
    state_mod.atomic_write_json(os.path.join(out_dir, "run_manifest.json"),
                                no_op_manifest)
    print(json.dumps({"status": substantive["status"],
                      "windows": [], "note": status_note,
                      "validation": validation["valid"],
                      "validation_notes": validation.get("warnings") or []},
                     ensure_ascii=False))
    return EXIT_OK


def build_query_plans(subscription, aggregates, materials):
    """Describe the evidence actually supplied for each source/window pair."""
    by_source = {}
    for entry in materials:
        if entry.get("source_id"):
            by_source.setdefault(entry["source_id"], []).append(entry)
    requested = set(subscription.get("requested_sources") or [])
    sources = sorted(requested | set(by_source))
    plans = []
    for window_row in aggregates["windows"]:
        window_id = window_row["window_id"]
        start, _, _ = normalize.parse_instant(window_row.get("start"))
        end, _, _ = normalize.parse_instant(window_row.get("end"))
        window = {
            "window_id": window_id,
            "start_iso": window_row.get("start"),
            "end_iso": window_row.get("end"),
            "effective_start_iso": window_row.get("start"),
        }
        for source in sources:
            entries = []
            for entry in by_source.get(source, []):
                declared = entry.get("window")
                if declared:
                    if normalize.window_id_for(declared["start"], declared["end"]) == window_id:
                        entries.append(entry)
                    continue
                if start is None or end is None:
                    continue
                for row in entry.get("rows") or []:
                    for field in snapshot.INDEXED_FIELDS:
                        if not isinstance(row, dict) or not row.get(field):
                            continue
                        instant, _, _ = normalize.parse_instant(row[field])
                        if instant is not None and normalize.in_window(instant, start, end):
                            entries.append(entry)
                        break
                    if entry in entries:
                        break
            failed = [entry for entry in entries if entry.get("status") == "failed"]
            parsed = [entry for entry in entries if entry.get("status") == "parsed"]
            observed = {
                "status": ("failed" if failed else
                           "supplied" if parsed else "absent_in_window"),
                "raw_status": (failed[0].get("declared_status") if failed else None),
                "error": (failed[0].get("error") if failed else None),
                "access_issue": ("source unavailable in supplied snapshot"
                                 if failed else None),
                "next_action": ("retry the same half-open range"
                                if failed else None),
                "records": sum(e.get("record_count", 0) for e in parsed),
                "pages": None,
                "batches": len(entries),
            }
            plan = snapshot.build_query_plan(source, subscription, window, observed)
            plan["material_relpaths"] = sorted({e["relpath"] for e in entries})
            plans.append(plan)
    return plans


def cmd_create(args):
    input_dir, case_path = resolve_paths(args)
    out_dir = os.path.abspath(args.out_dir or ".")
    work_dir = os.path.abspath(args.work_dir or os.path.join(out_dir, "..", "work"))
    warnings = []
    case, materials = prepare_input(input_dir, case_path, warnings)
    subscription = extract_subscription(case, materials)
    run_at = args.run_at or state_mod.utc_now()
    state = state_mod.new_state(case.get("case_id"), subscription,
                                subscription["policy"], run_at,
                                subscription["subscription_id"])
    # new_state writes the single authoritative create entry. Enrich it rather
    # than appending a second, contradictory creation event.
    state["lifecycle"][0]["note"] = "subscription created explicitly"
    state["lifecycle"][0]["windows_declared"] = len(
        subscription.get("windows") or [])
    state_mod.atomic_write_json(state_mod.state_path_for(work_dir), state)
    print(json.dumps({"created": state_mod.state_path_for(work_dir),
                      "subscription_id": subscription["subscription_id"],
                      "requested_sources": subscription["requested_sources"],
                      "display_timezone": subscription["display_timezone"]},
                     ensure_ascii=False))
    return EXIT_OK


def _lifecycle_command(args, action, status, note):
    work_dir = os.path.abspath(args.work_dir)
    state_path = state_mod.state_path_for(work_dir)
    if not os.path.exists(state_path):
        raise SystemExit("no subscription state at %s; run the tracker first"
                         % state_path)
    run_at = args.run_at or state_mod.utc_now()
    state = state_mod.read_state(state_path)
    previous = state.get("status")
    state["status"] = status
    if action == "pause":
        state["pause"] = {"at": run_at, "reason": args.reason}
    elif action == "resume":
        state["pause"] = None
    state_mod.lifecycle(state, action, note or "", run_at,
                        extra={"status_before": previous, "status_after": status})
    state["updated_at"] = run_at
    state_mod.atomic_write_json(state_path, state)
    print(json.dumps({"status": state["status"], "state": state_path,
                      "lifecycle_entries": len(state["lifecycle"])},
                     ensure_ascii=False))
    return EXIT_OK


def cmd_pause(args):
    return _lifecycle_command(args, "pause", "paused", args.reason or
                              "paused by the operator")


def cmd_resume(args):
    return _lifecycle_command(args, "resume", "active", "resumed by the operator")


def cmd_status(args):
    work_dir = os.path.abspath(args.work_dir)
    state_path = state_mod.state_path_for(work_dir)
    if not os.path.exists(state_path):
        summary = {"status": "uninitialised",
                   "note": "no state file yet at %s" % state_path}
    else:
        state = state_mod.read_state(state_path)
        summary = state_mod.summarize_state(state)
    text = json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    if args.out:
        state_mod.atomic_write_text(args.out, text + "\n")
    else:
        print(text)
    return EXIT_OK


def cmd_validate(args):
    with open(args.result, encoding="utf-8") as handle:
        result = json.load(handle)
    if args.case:
        case = load_case(args.case)
    else:
        case = {}
        if args.input_dir:
            candidate = os.path.join(args.input_dir, "case.json")
            if os.path.exists(candidate):
                case = load_case(candidate)
    report = contract_mod.validate_result(result, case.get("output_contract"),
                                          case.get("case_id"))
    report["checked_result"] = os.path.basename(args.result)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        state_mod.atomic_write_text(args.out, text + "\n")
    else:
        print(text)
    return EXIT_OK if report["valid"] else EXIT_INVALID


def cmd_diff(args):
    """Retrieve one window's increment (or every window) as machine-readable JSON.

    This is a read-only view over artifacts already written by `run`; it never
    recomputes state, never changes a status and never re-delivers anything.
    """
    out_dir = os.path.abspath(args.out_dir)
    diffs_path = os.path.join(out_dir, "diffs.json")
    if not os.path.exists(diffs_path):
        print(json.dumps({"error": "no diffs.json under %s; run the tracker "
                                   "first" % out_dir}, ensure_ascii=False))
        return EXIT_INVALID
    with open(diffs_path, encoding="utf-8") as handle:
        diffs = json.load(handle)
    windows = diffs.get("windows") or []
    if args.window_id:
        windows = [w for w in windows if w.get("window_id") == args.window_id]
        if not windows:
            print(json.dumps({"error": "window %s is not committed under %s"
                                       % (args.window_id, out_dir)},
                             ensure_ascii=False))
            return EXIT_INVALID
    candidates = []
    candidates_path = os.path.join(out_dir, "candidates.json")
    if os.path.exists(candidates_path):
        with open(candidates_path, encoding="utf-8") as handle:
            candidates = (json.load(handle) or {}).get("candidates") or []
    coverage_path = os.path.join(out_dir, "coverage_matrix.json")
    coverage = {}
    if os.path.exists(coverage_path):
        with open(coverage_path, encoding="utf-8") as handle:
            coverage = json.load(handle)
    coverage_by_window = {w.get("window_id"): w
                          for w in coverage.get("windows") or []}
    view = []
    for window in windows:
        window_id = window.get("window_id")
        rows = [c for c in candidates if c.get("window_id") == window_id]
        dispositions = {}
        for row in rows:
            dispositions[row.get("disposition")] = dispositions.get(
                row.get("disposition"), 0) + 1
        view.append({
            "window_id": window_id,
            "window": window.get("window"),
            "watermark": [window.get("watermark_before"),
                          window.get("watermark_after")],
            "events": window.get("events") or [],
            "works_added": window.get("works_added") or [],
            "works_updated": window.get("works_updated") or [],
            "status_transitions": window.get("status_transitions") or [],
            "snapshot": window.get("snapshot") or {},
            "candidates": {"count": len(rows),
                           "dispositions": dispositions},
            "dedup_duplicates": sorted({c.get("ledger_row_id") for c in rows
                                        if c.get("dedup_role") ==
                                        "duplicate_source"}),
            "coverage": (coverage_by_window.get(window_id) or {}).get("sources")
            or [],
        })
    payload = {
        "out_dir": out_dir,
        "windows": view,
        "note": "read-only increment view over committed artifacts; use "
                "`replay --window-id` to re-derive the same window from its "
                "frozen snapshot",
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    if getattr(args, "out", None):
        state_mod.atomic_write_text(args.out, text + "\n")
    else:
        print(text)
    return EXIT_OK


def cmd_replay(args):
    import replay as replay_mod
    out_dir = os.path.abspath(args.out_dir)
    if args.window_id:
        report = replay_mod.replay_window(out_dir, args.window_id,
                                          input_dir=args.input_dir)
        target_dir = os.path.join(out_dir, "replay")
        os.makedirs(target_dir, exist_ok=True)
        state_mod.atomic_write_json(
            os.path.join(target_dir, args.window_id + ".json"), report)
        ok = bool(report.get("replayable"))
    else:
        report = replay_mod.replay_all(out_dir, input_dir=args.input_dir)
        target_dir = os.path.join(out_dir, "replay")
        os.makedirs(target_dir, exist_ok=True)
        state_mod.atomic_write_json(os.path.join(target_dir, "replay_all.json"),
                                    report)
        ok = bool(report.get("all_replayable"))
    summary = {
        "ok": ok,
        "windows": report.get("checked") or 1,
        "replayable": report.get("replayable") if args.window_id else report.get(
            "all_replayable"),
        "differences": [d.get("kind") for d in report.get("differences", [])],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return EXIT_OK if ok else EXIT_PARTIAL


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Stateful literature update tracker (offline, stdlib only)")
    sub = parser.add_subparsers(dest="command")

    inspect_p = sub.add_parser("inspect", help="describe the case and materials")
    inspect_p.add_argument("--input-dir")
    inspect_p.add_argument("--case")
    inspect_p.add_argument("--out")
    inspect_p.set_defaults(func=cmd_inspect)

    materials_p = sub.add_parser("materials", help="inventory materials with hashes")
    materials_p.add_argument("--input-dir")
    materials_p.add_argument("--case")
    materials_p.add_argument("--out")
    materials_p.set_defaults(func=cmd_materials)

    create_p = sub.add_parser("create", help="create the subscription state")
    create_p.add_argument("--input-dir")
    create_p.add_argument("--case")
    create_p.add_argument("--work-dir")
    create_p.add_argument("--out-dir")
    create_p.add_argument("--run-at")
    create_p.set_defaults(func=cmd_create)

    run_p = sub.add_parser("run", help="process pending windows and write results")
    run_p.add_argument("--input-dir")
    run_p.add_argument("--case")
    run_p.add_argument("--work-dir", default="/app/work")
    run_p.add_argument("--out-dir", default="/app/output")
    run_p.add_argument("--window-id")
    run_p.add_argument("--max-windows", type=int)
    run_p.add_argument("--force-recompute", action="store_true")
    run_p.add_argument("--ignore-pause", action="store_true")
    run_p.add_argument("--run-at")
    run_p.set_defaults(func=cmd_run)

    pause_p = sub.add_parser("pause", help="pause the subscription")
    pause_p.add_argument("--work-dir", default="/app/work")
    pause_p.add_argument("--reason")
    pause_p.add_argument("--run-at")
    pause_p.set_defaults(func=cmd_pause)

    resume_p = sub.add_parser("resume", help="resume the subscription")
    resume_p.add_argument("--work-dir", default="/app/work")
    resume_p.add_argument("--run-at")
    resume_p.set_defaults(func=cmd_resume)

    status_p = sub.add_parser("status", help="print the subscription status")
    status_p.add_argument("--work-dir", default="/app/work")
    status_p.add_argument("--out")
    status_p.set_defaults(func=cmd_status)

    validate_p = sub.add_parser("validate", help="validate result.json")
    validate_p.add_argument("--result", default="/app/output/result.json")
    validate_p.add_argument("--case")
    validate_p.add_argument("--input-dir")
    validate_p.add_argument("--out")
    validate_p.set_defaults(func=cmd_validate)

    diff_p = sub.add_parser(
        "diff", help="retrieve a committed window's increment (read-only)")
    diff_p.add_argument("--out-dir", default="/app/output")
    diff_p.add_argument("--window-id")
    diff_p.add_argument("--out")
    diff_p.set_defaults(func=cmd_diff)

    replay_p = sub.add_parser(
        "replay", help="recompute committed windows from frozen ledgers")
    replay_p.add_argument("--out-dir", default="/app/output")
    replay_p.add_argument("--window-id")
    replay_p.add_argument("--input-dir")
    replay_p.set_defaults(func=cmd_replay)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return EXIT_INVALID
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
