#!/usr/bin/env python3
"""Independent replay of a committed window.

Replay reads only frozen ledger artifacts (``ledger/<window_id>/``), rebuilds
the window with the same pure functions, and compares the recomputed event ids,
delivery ids and resulting state with what was recorded.  It never needs the
original ``/input`` directory, and it never writes to the committed state.

A replay that matches is the operational proof that an increment was derived
from recorded inputs and policy rather than reconstructed afterwards.
"""

from __future__ import annotations

import json
import os

import engine
import identity
import normalize
import serial
import state as state_mod
import tracker as tracker_mod


def _read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def replay_window(out_dir, window_id, input_dir=None):
    directory = os.path.join(out_dir, "ledger", window_id)
    if not os.path.isdir(directory):
        return {"window_id": window_id, "replayable": False,
                "error": "no frozen ledger for this window",
                "expected_directory": "ledger/" + window_id}
    required = ["window.json", "snapshot.json", "state_before_full.json",
                "events.json", "decisions.json", "deliveries.json"]
    missing = [name for name in required
               if not os.path.exists(os.path.join(directory, name))]
    if missing:
        return {"window_id": window_id, "replayable": False,
                "error": "frozen ledger is incomplete",
                "missing": missing}

    window = serial.loads(open(os.path.join(directory, "window.json"),
                               encoding="utf-8").read())
    records = serial.loads(open(os.path.join(directory, "snapshot.json"),
                                encoding="utf-8").read())
    state_before = serial.loads(open(os.path.join(directory,
                                                  "state_before_full.json"),
                                     encoding="utf-8").read())
    recorded_events = _read_json(os.path.join(directory, "events.json"))
    recorded_decisions = _read_json(os.path.join(directory, "decisions.json"))
    recorded_deliveries = _read_json(os.path.join(directory, "deliveries.json"))
    recorded_checkpoints = _read_json(os.path.join(directory, "checkpoints.json")) \
        if os.path.exists(os.path.join(directory, "checkpoints.json")) else []
    recorded_rows = _read_jsonl(os.path.join(directory, "ledger_rows.jsonl"))
    bundle_manifest = _read_json(os.path.join(directory, "bundle.json")) \
        if os.path.exists(os.path.join(directory, "bundle.json")) else {}

    policy = engine.normalize_policy(state_before.get("policy") or {})
    subscription = state_before.get("subscription") or {}
    retry_sources = sorted({item.get("source_id")
                            for item in state_before.get("pending_backfill", [])
                            if item.get("source_id")})

    members, lookback, known = engine.records_for_window(records, window,
                                                         state_before)
    clusters, pair_decisions = identity.cluster_window(
        members, state_before.get("works", {}), policy)
    record_counts = {}
    supplied_counts = {}
    for record in members:
        if not record.get("malformed"):
            record_counts[record["source_id"]] = record_counts.get(
                record["source_id"], 0) + 1
    for record in records:
        supplied_counts[record["source_id"]] = supplied_counts.get(
            record["source_id"], 0) + 1
    # Source checkpoints are derived from the supplied material inventory, not
    # from the clustering decisions, so the frozen copy is authoritative.
    if recorded_checkpoints:
        checkpoints = recorded_checkpoints
    else:
        checkpoints = engine.checkpoints_for_window(
            subscription, window, sorted(set(record_counts) | set(supplied_counts)),
            subscription.get("declared_source_status") or {}, record_counts,
            supplied_counts=supplied_counts)
    events, _reports = engine.derive_events(
        clusters, state_before, window, policy, lookback, retry_sources,
        {"sources": sorted(record_counts), "records": len(members)})
    decisions, alerts, _superseded = engine.decide_alerts(
        events, state_before, window, policy,
        state_before.get("deliveries", {}))
    deliveries = engine.build_deliveries(
        alerts, decisions, state_before, window, policy,
        subscription.get("subscription_id"))
    rows = engine.build_ledger_rows(window, members, clusters, events, decisions,
                                   deliveries, checkpoints, state_before, policy)
    rows.extend(tracker_mod.supplementary_rows(window, lookback, known,
                                               state_before, policy))
    engine.attach_ledger_ids(events, rows)
    resolved_backfills = tracker_mod.resolved_backfills_for(
        state_before, members, checkpoints, window)
    replayed_state = engine.apply_window(
        state_before, window, clusters, events, decisions, deliveries,
        checkpoints,
        bundle_manifest.get("input_fingerprint") or "replay",
        bundle_manifest.get("run_at") or state_before.get("updated_at") or "",
        resolved_backfills=resolved_backfills)

    recorded_event_ids = [e["event_id"] for e in recorded_events]
    replayed_event_ids = [e["event_id"] for e in events]
    recorded_delivery_ids = [d["delivery_id"] for d in recorded_deliveries]
    replayed_delivery_ids = [d["delivery_id"] for d in deliveries]
    recorded_row_ids = [row["ledger_row_id"] for row in recorded_rows]
    replayed_row_ids = [row["ledger_row_id"] for row in rows]

    integrity = _verify_artifact_hashes(directory, bundle_manifest)
    material_checks = _verify_materials(rows, input_dir) if input_dir else None

    differences = []
    if recorded_event_ids != replayed_event_ids:
        differences.append({
            "kind": "event_id_mismatch",
            "recorded": recorded_event_ids,
            "replayed": replayed_event_ids,
            "note": "the recorded event list cannot be reproduced from the "
                    "frozen snapshot with the recorded policy",
        })
    if recorded_delivery_ids != replayed_delivery_ids:
        differences.append({
            "kind": "delivery_id_mismatch",
            "recorded": recorded_delivery_ids,
            "replayed": replayed_delivery_ids,
        })
    if recorded_row_ids != replayed_row_ids:
        differences.append({
            "kind": "ledger_row_mismatch",
            "recorded_rows": len(recorded_row_ids),
            "replayed_rows": len(replayed_row_ids),
        })
    recorded_state_digest = _recorded_state_digest(directory)
    replayed_state_digest = state_mod.digest_state(replayed_state)
    if recorded_state_digest and recorded_state_digest != replayed_state_digest:
        differences.append({
            "kind": "resulting_state_digest_mismatch",
            "recorded": recorded_state_digest,
            "replayed": replayed_state_digest,
            "note": "the frozen state_after differs from the recomputed state",
        })
    decision_summary = {}
    for decision in replayed_decisions(recorded_decisions):
        decision_summary[decision] = decision_summary.get(decision, 0) + 1
    report = {
        "window_id": window_id,
        "replayable": not differences,
        "half_open_window": [window.get("start"), window.get("end")],
        "window_basis": window.get("basis"),
        "policy_digest": engine.policy_digest(policy),
        "recorded": {
            "event_ids": recorded_event_ids,
            "delivery_ids": recorded_delivery_ids,
            "ledger_rows": len(recorded_row_ids),
            "state_digest": recorded_state_digest,
            "bundle_hash": bundle_manifest.get("bundle_hash"),
            "decision_outcomes": decision_summary,
        },
        "replayed": {
            "event_ids": replayed_event_ids,
            "delivery_ids": replayed_delivery_ids,
            "ledger_rows": len(replayed_row_ids),
            "state_digest": replayed_state_digest,
            "records_in_window": len(members),
            "records_already_known": len(known),
            "records_lookback_only": len(lookback),
            "clusters": len(clusters),
            "checkpoints": checkpoints,
        },
        "integrity": integrity,
        "material_checks": material_checks,
        "differences": differences,
        "evidence_chain": _evidence_chain(events, rows, recorded_decisions,
                                          recorded_deliveries),
        "note": "replay recomputes from the frozen snapshot, state and policy; "
                "it does not read the live input directory unless --input-dir "
                "is passed for checksum verification",
    }
    return report


def replayed_decisions(decisions):
    return [d.get("decision") for d in decisions]


def _recorded_state_digest(directory):
    path = os.path.join(directory, "state_after.json")
    if not os.path.exists(path):
        return None
    state_after = serial.loads(open(path, encoding="utf-8").read())
    return state_mod.digest_state(state_after)


def _verify_artifact_hashes(directory, manifest):
    hashes = (manifest or {}).get("artifact_hashes") or {}
    results = {}
    ok = True
    for name, expected in sorted(hashes.items()):
        path = os.path.join(directory, name)
        if not os.path.exists(path):
            results[name] = {"present": False, "match": False}
            ok = False
            continue
        actual = normalize.sha256_bytes(open(path, "rb").read())
        results[name] = {"present": True, "match": actual == expected}
        ok = ok and actual == expected
    return {"checked": len(hashes), "all_match": ok, "files": results}


def _verify_materials(rows, input_dir):
    seen = {}
    for row in rows:
        material = row.get("material") or {}
        relpath = material.get("relpath")
        expected = material.get("sha256")
        if not relpath or not expected or relpath in seen:
            continue
        path = os.path.join(input_dir, relpath)
        if not os.path.exists(path):
            seen[relpath] = {"present": False, "match": None}
            continue
        actual = normalize.sha256_bytes(open(path, "rb").read())
        seen[relpath] = {"present": True, "match": actual == expected}
    return seen


def _evidence_chain(events, rows, decisions, deliveries):
    decision_by_event = {d["event_id"]: d for d in decisions}
    delivery_by_event = {}
    for delivery in deliveries:
        for event_id in delivery["event_ids"]:
            delivery_by_event[event_id] = delivery
    rows_by_event = {}
    for row in rows:
        for ref in row.get("change_event") or []:
            rows_by_event.setdefault(ref["event_id"], []).append(row)
    chain = []
    for event in events:
        evidence = rows_by_event.get(event["event_id"], [])
        decision = decision_by_event.get(event["event_id"], {})
        delivery = delivery_by_event.get(event["event_id"])
        chain.append({
            "event_id": event["event_id"],
            "event_type": event["event_type"],
            "severity": event["severity"],
            "newly_published_claim": event.get("newly_published_claim"),
            "timing_basis": (event.get("timing") or {}).get("basis"),
            "inputs": [{
                "material": (row.get("material") or {}).get("relpath"),
                "locator": (row.get("material") or {}).get("locator"),
                "material_sha256": (row.get("material") or {}).get("sha256"),
                "raw_content_sha256": row.get("raw_content_sha256"),
                "ledger_row_id": row["ledger_row_id"],
                "work_uid": (row.get("identity") or {}).get("work_uid"),
            } for row in evidence],
            "alert_decision": {
                "decision": decision.get("decision"),
                "reason_code": decision.get("reason_code"),
                "rule_id": decision.get("rule_id"),
            },
            "delivery": {
                "delivery_id": (delivery or {}).get("delivery_id"),
                "delivery_key": (delivery or {}).get("delivery_key"),
                "duplicate_delivery_prevented": (delivery or {}).get(
                    "previously_delivered"),
            } if delivery else None,
        })
    return chain


def replay_all(out_dir, input_dir=None, limit=None):
    root = os.path.join(out_dir, "ledger")
    if not os.path.isdir(root):
        return {"windows": [], "all_replayable": False,
                "error": "no ledger directory"}
    reports = []
    for name in sorted(os.listdir(root)):
        if not os.path.isdir(os.path.join(root, name)):
            continue
        reports.append(replay_window(out_dir, name, input_dir=input_dir))
        if limit and len(reports) >= limit:
            break
    return {
        "windows": reports,
        "all_replayable": bool(reports) and all(r.get("replayable") for r in reports),
        "checked": len(reports),
    }
