#!/usr/bin/env python3
"""Deterministic, bounded behaviour tests for the literature update tracker.

Run from anywhere:

    python3 tests/run_tests.py            # full suite
    python3 tests/run_tests.py -v         # per-check output

The suite never touches the network, never writes inside the package and always
works in a throwaway temporary directory. It exits 0 only when every check
passes. Fixtures are explicitly synthetic; passing them proves the mechanics,
not real-world tracking quality.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
FIXTURES = os.path.join(HERE, "fixtures")
TRACKER = os.path.join(SCRIPTS, "tracker.py")

sys.path.insert(0, SCRIPTS)

import contract  # noqa: E402
import engine  # noqa: E402
import identity  # noqa: E402
import normalize  # noqa: E402
import serial  # noqa: E402
import state as state_mod  # noqa: E402

UTC = _dt.timezone.utc
CHECKS = []
VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

def check(check_id, description, condition, detail=None):
    ok = bool(condition)
    CHECKS.append({"id": check_id, "description": description, "ok": ok,
                   "detail": detail})
    if VERBOSE or not ok:
        print("%s %-6s %s" % ("PASS" if ok else "FAIL", check_id, description))
        if not ok and detail is not None:
            print("        %s" % (detail,))
    return ok


def run_tracker(input_dir, work_dir, out_dir, extra=(), run_at="2026-02-10T00:00:00Z",
                timeout=300):
    args = [sys.executable, "-B", TRACKER, "run",
            "--input-dir", input_dir,
            "--work-dir", work_dir,
            "--out-dir", out_dir,
            "--run-at", run_at] + list(extra)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(args, capture_output=True, text=True, env=env,
                          timeout=timeout, cwd=PKG)


def run_command(args, timeout=300):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([sys.executable, "-B", TRACKER] + list(args),
                          capture_output=True, text=True, env=env,
                          timeout=timeout, cwd=PKG)


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def read_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def workspace(prefix):
    root = tempfile.mkdtemp(prefix="lut-%s-" % prefix)
    work = os.path.join(root, "work")
    out = os.path.join(root, "out")
    os.makedirs(work)
    os.makedirs(out)
    return root, work, out


def events_by_doi(events):
    grouped = {}
    for event in events:
        doi = (event.get("identity") or {}).get("doi")
        if doi:
            grouped.setdefault(doi, []).append(event)
    return grouped


def decision_for(decisions, event_id):
    for decision in decisions:
        if decision["event_id"] == event_id:
            return decision
    return None


def stage_names(event):
    return [node["stage"] for node in (event.get("version_chain") or {}).get("nodes", [])]


# ---------------------------------------------------------------------------
# 1. Multi-window end-to-end
# ---------------------------------------------------------------------------

def test_multiwindow(root):
    case_dir = os.path.join(FIXTURES, "multiwindow")
    work = os.path.join(root, "work")
    out = os.path.join(root, "out")
    proc = run_tracker(case_dir, work, out)
    check("M01", "multiwindow run exits 0", proc.returncode == 0,
          proc.stderr[-600:] or proc.stdout[-600:])
    if proc.returncode != 0:
        return

    result = load_json(os.path.join(out, "result.json"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    windows = load_json(os.path.join(out, "windows.json"))
    checkpoints = load_json(os.path.join(out, "source_checkpoints.json"))
    state = load_json(os.path.join(out, "subscription_state.json"))
    status = load_json(os.path.join(out, "status.json"))
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    decisions = read_jsonl(os.path.join(out, "alert_decisions.jsonl"))
    deliveries = read_jsonl(os.path.join(out, "delivery_log.jsonl"))
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl"))
    materials = load_json(os.path.join(out, "materials.json"))

    by_doi = events_by_doi(events)

    # -- contract ---------------------------------------------------------
    fixture_case = load_json(os.path.join(case_dir, "case.json"))
    check("M02", "result keeps the exact case_id",
          result.get("case_id") == fixture_case["case_id"], result.get("case_id"))
    required = fixture_case["output_contract"]["required"]
    check("M03", "every required contract field is present",
          all(name in result for name in required),
          [name for name in required if name not in result])
    check("M04", "status is inside the contract enum",
          result.get("status") in fixture_case["output_contract"]["properties"]["status"]["enum"],
          result.get("status"))
    types_ok = (isinstance(result.get("result"), dict)
                and isinstance(result.get("changes"), list)
                and isinstance(result.get("evidence"), list)
                and isinstance(result.get("uncertainty"), dict))
    check("M05", "contract fields carry the declared types", types_ok,
          {k: type(result.get(k)).__name__ for k in
           ("result", "changes", "evidence", "uncertainty")})
    validation = load_json(os.path.join(out, "validation_report.json"))
    check("M06", "contract validation passes", validation.get("valid") is True,
          validation.get("errors"))
    check("M07", "no extra top-level fields for additionalProperties=false",
          not any("additional properties" in w for w in validation.get("warnings", [])),
          validation.get("warnings"))

    # -- windows and watermark -------------------------------------------
    window_ids = [w["window_id"] for w in windows["windows"]]
    check("M08", "five declared windows are committed", len(window_ids) == 5,
          window_ids)
    check("M09", "windows are half-open and documented",
          windows.get("half_open") is True
          and windows.get("time_standard", "").find("half-open") >= 0,
          windows.get("time_standard"))
    check("M10", "global watermark reaches the last window end",
          state["watermarks"]["global"] == "2026-02-09T00:00:00Z",
          state["watermarks"]["global"])
    check("M11", "watermark is monotonic across the run",
          status["state_version"] == 5 and status["windows_committed"] == 5,
          status["state_version"])

    # -- half-open boundary ----------------------------------------------
    boundary = by_doi.get("10.9999/synth.2026.0006", [])
    check("M12", "a record at the window end is reported exactly once",
          len(boundary) == 1, [e["window_id"] for e in boundary])
    check("M13", "the boundary record belongs to the later window",
          bool(boundary) and boundary[0]["window_id"].startswith(
              "w_20260112T000000Z"), boundary[0]["window_id"] if boundary else None)

    # -- duplicate source collapse ---------------------------------------
    duplicate = by_doi.get("10.9999/synth.2026.0001", [])
    check("M14", "duplicate rows from two sources produce one change",
          len(duplicate) == 1, [e["event_type"] for e in duplicate])
    first_duplicate = duplicate[0] if duplicate else {}
    check("M15", "the duplicate cluster keeps both source rows visible",
          len(first_duplicate.get("records") or []) == 2
          and set(first_duplicate.get("sources") or []) == {"crossref", "europe_pmc"},
          (first_duplicate.get("records"), first_duplicate.get("sources")))
    run_window = load_json(os.path.join(work, "run_manifest.json"))["windows_this_run"][0]
    check("M16", "duplicate sources are counted, not hidden",
          run_window["duplicate_sources_collapsed"] >= 1,
          run_window["duplicate_sources_collapsed"])

    # -- identifier normalization ----------------------------------------
    crossref_row = next((row for row in rows
                         if (row.get("material") or {}).get("relpath", "").endswith(
                             "window-01/crossref.json")
                         and "10.9999/synth.2026.0001"
                         in json.dumps(row.get("identifier_ledger"), default=str)), None)
    doi_ledger = None
    if crossref_row:
        doi_ledger = next((entry for entry in crossref_row["identifier_ledger"]
                           if entry["kind"] == "doi"), None)
    check("M17", "DOI URL, uppercase and trailing punctuation normalize to one value",
          bool(doi_ledger) and doi_ledger["normalized"] == "10.9999/synth.2026.0001",
          doi_ledger)

    # -- malformed row retained ------------------------------------------
    counts = substantive["counts"]
    check("M18", "a malformed JSONL row is retained and counted",
          counts["records_malformed_total"] == 1, counts["records_malformed_total"])
    epmc_material = next((m for m in materials["materials"]
                          if m["relpath"].endswith("window-01/europepmc.jsonl")), None)
    check("M19", "the malformed material is flagged with its warning",
          bool(epmc_material) and any("malformed_line" in w
                                      for w in epmc_material.get("warnings") or []),
          epmc_material.get("warnings") if epmc_material else None)

    # -- late index backfill ---------------------------------------------
    late = by_doi.get("10.9999/synth.2026.0002", [])
    check("M20", "an old paper newly indexed becomes a backfill event",
          len(late) == 1 and late[0]["event_type"] == "late_index_backfill",
          [e["event_type"] for e in late])
    if late:
        check("M21", "a late-index event makes no newly-published claim",
              late[0]["newly_published_claim"] is False
              and late[0]["timing"]["late_index"] is True
              and late[0]["underlying_event_type"] == "new_work",
              late[0]["timing"])
        check("M22", "late index is downgraded to low severity",
              late[0]["severity"] == "low", late[0]["severity"])

    # -- preprint -> published chain --------------------------------------
    preprint_work = by_doi.get("10.9999/synth.2026.0003", [])
    preprint_uid = preprint_work[0]["work_uid"] if preprint_work else None
    preprint_events = [e for e in events if e["work_uid"] == preprint_uid]
    event_types = [e["event_type"] for e in preprint_events]
    check("M23", "preprint and its journal version share one work_uid",
          len(preprint_events) >= 2 and
          any(t == "new_work" for t in event_types) and
          any(t == "preprint_to_published" for t in event_types),
          event_types)
    published_event = next((e for e in preprint_events
                            if e["event_type"] == "preprint_to_published"), None)
    check("M24", "the published event claims a new publication with day precision",
          bool(published_event) and published_event["newly_published_claim"] is True
          and published_event["timing"]["published_precision"] == "day",
          published_event["timing"] if published_event else None)
    check("M25", "the family chain shows preprint and published stages",
          bool(published_event)
          and "preprint" in stage_names(published_event)
          and "published" in stage_names(published_event),
          stage_names(published_event) if published_event else None)
    check("M26", "a revised preprint is reported as a revision, not a new work",
          any(e["event_type"] == "revised_preprint" and
              (e.get("identity") or {}).get("arxiv_version") == 2
              for e in preprint_events),
          [(e["event_type"], (e.get("identity") or {}).get("arxiv_version"))
           for e in preprint_events])
    check("M27", "the published version keeps the older preprint in the chain",
          bool(published_event)
          and any((n.get("window_id") or "").startswith("w_20260105T000000Z")
                  for n in published_event["version_chain"]["nodes"]),
          [(n["stage"], n.get("window_id"))
           for n in (published_event or {}).get("version_chain", {}).get("nodes", [])])

    # -- correction and retraction ---------------------------------------
    first_uid = duplicate[0]["work_uid"] if duplicate else None
    correction = next((e for e in events if e["event_type"] == "correction"), None)
    retraction = next((e for e in events if e["event_type"] == "retraction"), None)
    check("M28", "a correction joins the article's work family",
          bool(correction) and correction["work_uid"] == first_uid,
          (correction or {}).get("work_uid"))
    check("M29", "the correction is high severity with no new-publication claim",
          bool(correction) and correction["severity"] == "high"
          and correction["newly_published_claim"] is False,
          (correction or {}).get("severity"))
    check("M30", "a retraction joins the same family and is critical",
          bool(retraction) and retraction["work_uid"] == first_uid
          and retraction["severity"] == "critical",
          (retraction or {}).get("severity"))
    check("M31", "work status progresses to corrected and then retracted",
          bool(correction) and correction["work_status"] == "corrected"
          and bool(retraction) and retraction["work_status"] == "retracted",
          ((correction or {}).get("work_status"), (retraction or {}).get("work_status")))
    check("M32", "the retraction chain keeps correction and article nodes",
          bool(retraction) and {"published", "correction", "retraction"}
          <= set(stage_names(retraction)), stage_names(retraction or {}))

    # -- retry backfill ---------------------------------------------------
    recovered = by_doi.get("10.9999/synth.2026.0008", [])
    check("M33", "a row recovered by retry is a backfill, not a new publication",
          len(recovered) == 1 and recovered[0]["event_type"] == "retry_backfill"
          and recovered[0]["newly_published_claim"] is False,
          [(e["event_type"], e["newly_published_claim"]) for e in recovered])

    # -- empty window -----------------------------------------------------
    empty_window = next((w for w in windows["windows"]
                         if w["window_id"].startswith("w_20260202T000000Z")), None)
    empty_events = [e for e in events if e["window_id"] ==
                    (empty_window or {}).get("window_id")]
    check("M34", "an empty window is committed as no_change",
          len(empty_events) == 1 and empty_events[0]["event_type"] == "no_change",
          [e["event_type"] for e in empty_events])
    if empty_events:
        decision = decision_for(decisions, empty_events[0]["event_id"])
        check("M35", "the empty window produces no alert",
              bool(decision) and decision["reason_code"] == "no_change_window",
              decision)

    # -- source failure ---------------------------------------------------
    crossref_checkpoints = checkpoints["sources"].get("crossref") or []
    failed = [c for c in crossref_checkpoints if c["status"] == "failed"]
    check("M36", "the failed source is checkpointed with its window",
          len(failed) == 1 and failed[0]["window_id"].startswith(
              "w_20260119T000000Z"), crossref_checkpoints)
    check("M37", "the explicit retry resolves the queued backfill range",
          not any(item["source_id"] == "crossref"
                  and item["from"] == "2026-01-19T00:00:00Z"
                  and item["to"] == "2026-01-26T00:00:00Z"
                  for item in checkpoints["open_backfill_ranges"]),
          checkpoints["open_backfill_ranges"])
    check("M38", "the recovered source clears its pending-backfill watermark",
          windows["source_watermarks"]["crossref"]["pending_backfill_from"] is None
          and windows["source_watermarks"]["crossref"]["last_failure_window"].startswith(
              "w_20260119T000000Z"),
          windows["source_watermarks"]["crossref"])
    check("M39", "a failed source keeps the run honest (partial)",
          substantive["status"] == "partial"
          and "crossref" in substantive["status_note"],
          (substantive["status"], substantive["status_note"]))

    # -- alerts -----------------------------------------------------------
    alerted = [d for d in decisions if d["decision"] == "alert"]
    suppressed = [d for d in decisions if d["decision"] == "suppress"]
    check("M40", "eight alerts and four suppressions are recorded",
          len(alerted) == 8 and len(suppressed) == 4,
          (len(alerted), len(suppressed)))
    check("M41", "every suppression carries a reason code and a rule id",
          all(d.get("reason_code") and d.get("rule_id") for d in suppressed),
          [(d.get("reason_code"), d.get("rule_id")) for d in suppressed])
    escalated = [d for d in decisions
                 if d["reason_code"] == "cooldown_overridden_by_escalation"]
    check("M42", "a severity increase can break a cooldown",
          len(escalated) >= 1, [d["event_type"] for d in escalated])
    superseded = [d for d in decisions
                  if d["reason_code"] == "superseded_by_higher_severity_event"]
    check("M43", "in-window supersession is a declared rule",
          all(d["rule_id"] == "alert.supersession" for d in superseded),
          [(d["event_id"], d["superseded_by"]) for d in superseded])
    delivery_events = [event_id for delivery in deliveries
                       for event_id in delivery["event_ids"]]
    check("M44", "no event is delivered twice",
          len(delivery_events) == len(set(delivery_events)), delivery_events)
    check("M45", "each delivery item is an alerted event",
          all(item["event_id"] in {d["event_id"] for d in alerted}
              for delivery in deliveries for item in delivery["items"]),
          None)
    suppressed_types = [d for d in decisions
                        if d["reason_code"] == "suppressed_type"]
    check("M46", "every suppression points at a real event and the policy is echoed",
          all(d["event_id"] in {e["event_id"] for e in events}
              for d in suppressed)
          and substantive["alerts"]["policy"]["suppress_types"]
          == ["duplicate_source_addition", "metadata_update"],
          (substantive["alerts"]["policy"], [d["event_id"] for d in suppressed]))

    # -- evidence ledger ---------------------------------------------------
    row_ids = {row["ledger_row_id"] for row in rows}
    unresolved = [event["event_id"] for event in events
                  if event["event_type"] != "no_change"
                  and (not event.get("ledger_row_ids")
                       or not set(event["ledger_row_ids"]) <= row_ids)]
    check("M47", "every event resolves to existing ledger rows",
          not unresolved, unresolved)
    immutable = all((row.get("material") or {}).get("sha256") for row in rows
                    if row.get("row_kind") == "record")
    check("M48", "every record row carries a material checksum", immutable, None)
    bad_checksums = []
    for row in rows:
        material = row.get("material") or {}
        relpath = material.get("relpath")
        if not relpath or not material.get("sha256"):
            continue
        path = os.path.join(case_dir, relpath)
        if os.path.exists(path) and sha256_file(path) != material["sha256"]:
            bad_checksums.append(relpath)
    check("M49", "material checksums match the supplied bytes",
          not bad_checksums, bad_checksums)
    with_alert = [row for row in rows if row.get("alert_decision")]
    check("M50", "alert decisions are linked back from the ledger",
          bool(with_alert)
          and all("decision" in d for row in with_alert
                  for d in row["alert_decision"]), None)
    transition = [row for row in rows if row.get("row_kind") == "record"
                  and (row.get("state_transition") or {}).get("watermark_after")]
    check("M51", "record rows record the watermark transition",
          bool(transition), len(transition))
    membership = {row.get("window_membership") for row in rows}
    check("M52", "out-of-window rows are kept as supplementary evidence",
          "outside_window" in membership and "member" in membership, membership)

    # -- query plans are descriptive only ---------------------------------
    plans = load_json(os.path.join(out, "query_plans.json"))["plans"]
    check("M53", "query plans declare zero executed requests",
          bool(plans) and all(plan["budget"]["executed_requests"] == 0
                              for plan in plans), len(plans))
    check("M54", "query variants are never marked executed",
          all(variant["executed"] is False for plan in plans
              for variant in plan["variants"]), None)

    # -- state ------------------------------------------------------------
    check("M55", "two-phase commit leaves no staged state behind",
          not os.path.exists(os.path.join(work, "state",
                                          "state.pending.json")), None)
    check("M56", "state counters accumulate the committed work",
          state["counters"]["windows_committed"] == 5
          and state["counters"]["deliveries_total"] == len(deliveries),
          state["counters"])
    check("M57", "the creation lifecycle entry is recorded once",
          [entry["action"] for entry in state["lifecycle"]] == ["create"],
          [entry["action"] for entry in state["lifecycle"]])
    check("M58", "deliveries are indexed in state for idempotency",
          len(state["deliveries"]) == len(deliveries), len(state["deliveries"]))
    check("M59", "alert cooldowns are persisted per work",
          len(state["alert_cooldowns"]) >= 1, len(state["alert_cooldowns"]))

    # -- replay ------------------------------------------------------------
    replay = run_command(["replay", "--out-dir", out])
    replay_report = load_json(os.path.join(out, "replay", "replay_all.json"))
    check("M60", "replay of every window reproduces the recorded evidence",
          replay.returncode == 0 and replay_report.get("all_replayable") is True
          and replay_report.get("checked") == 5,
          (replay.returncode, replay_report.get("checked"),
           [w.get("differences") for w in replay_report["windows"]
            if not w.get("replayable")]))

    # -- rerun is a no-op --------------------------------------------------
    delivery_bytes = open(os.path.join(out, "delivery_log.jsonl"), "rb").read()
    state_version = state["state_version"]
    rerun = run_tracker(case_dir, work, out, run_at="2026-02-11T00:00:00Z")
    rerun_payload = json.loads(rerun.stdout.strip().splitlines()[-1]) if rerun.stdout else {}
    check("M61", "a rerun over committed windows is a no-op",
          rerun.returncode == 0 and rerun_payload.get("windows") == []
          and rerun_payload.get("status") in ("complete", "partial"), rerun_payload)
    check("M62", "a rerun delivers nothing and keeps the delivery log",
          open(os.path.join(out, "delivery_log.jsonl"), "rb").read() == delivery_bytes,
          None)
    check("M63", "a rerun does not advance the state version",
          load_json(os.path.join(out, "subscription_state.json"))["state_version"]
          == state_version, None)

    # -- recompute proves no second delivery -------------------------------
    recompute = run_tracker(case_dir, work, out, run_at="2026-02-12T00:00:00Z",
                            extra=["--force-recompute",
                                   "--window-id", "w_20260112T000000Z_20260119T000000Z"])
    recompute_payload = (json.loads(recompute.stdout.strip().splitlines()[-1])
                         if recompute.stdout else {})
    report_path = os.path.join(out, "ledger",
                               "w_20260112T000000Z_20260119T000000Z@r2",
                               "recompute_report.json")
    report = load_json(report_path) if os.path.exists(report_path) else {}
    check("M64", "a recompute reproduces the recorded events",
          recompute.returncode == 0 and report.get("events_match") is True,
          (recompute_payload, report.get("recorded_event_ids"),
           report.get("recomputed_event_ids")))
    check("M65", "a recompute prevents duplicate deliveries",
          report.get("duplicate_delivery_prevented", 0) >= 1,
          report.get("duplicate_delivery_prevented"))

    check("M66", "the contract change list excludes the no-change sentinel",
          all(change.get("event_type") != "no_change"
              for change in result.get("changes", []))
          and len(result.get("changes", [])) == len([
              event for event in events if event["event_type"] != "no_change"]),
          [change.get("event_type") for change in result.get("changes", [])])
    aggregate_clusters = read_jsonl(os.path.join(out, "clusters.jsonl"))
    tracked = next((cluster for cluster in aggregate_clusters
                    if cluster["work_uid"] == first_uid), None)
    tracked_roles = {node.get("role") for node in (tracked or {}).get("nodes", [])}
    check("M67", "aggregate clusters retain later correction/retraction nodes",
          {"primary_version", "correction", "retraction"} <= tracked_roles
          and len((tracked or {}).get("observed_windows", [])) >= 3,
          (tracked_roles, (tracked or {}).get("observed_windows")))
    failed_plan = next((plan for plan in plans
                        if plan["source_id"] == "crossref"
                        and plan["window_id"].startswith("w_20260119T000000Z")), None)
    check("M68", "query plans report per-window failure rather than global totals",
          bool(failed_plan)
          and failed_plan["status_ledger"][0]["source_status"] == "failed"
          and failed_plan["budget"]["observed_records"] == 0,
          failed_plan)


def test_determinism(root):
    case_dir = os.path.join(FIXTURES, "multiwindow")
    hashes = []
    for index in (1, 2):
        work = os.path.join(root, "det-work-%d" % index)
        out = os.path.join(root, "det-out-%d" % index)
        os.makedirs(work)
        os.makedirs(out)
        proc = run_tracker(case_dir, work, out)
        if proc.returncode != 0:
            check("D01", "determinism run %d succeeds" % index, False,
                  proc.stderr[-400:])
            return
        digest = {}
        for name in ("result.json", "substantive_result.json",
                     "change_events.jsonl", "alert_decisions.jsonl",
                     "delivery_log.jsonl", "evidence_ledger.jsonl",
                     "windows.json", "subscription_state.json", "clusters.jsonl",
                     "alert_digest.md", "run_manifest.json"):
            digest[name] = sha256_file(os.path.join(out, name))
        hashes.append(digest)
    differing = [name for name in hashes[0] if hashes[0][name] != hashes[1][name]]
    check("D01", "identical input, policy and run_at give byte-identical artifacts",
          not differing, differing)
    events = read_jsonl(os.path.join(root, "det-out-1", "change_events.jsonl"))
    repeated = [event["event_id"] for event in events]
    check("D02", "event ids are deterministic content hashes",
          len(repeated) == len(set(repeated)) and all(
              event_id.startswith("ev_") and len(event_id) == 23
              for event_id in repeated), repeated[:3])


# ---------------------------------------------------------------------------
# 2. Cooldown fixture
# ---------------------------------------------------------------------------

def test_cooldown(root):
    case_dir = os.path.join(FIXTURES, "cooldown")
    work = os.path.join(root, "cd-work")
    out = os.path.join(root, "cd-out")
    os.makedirs(work)
    os.makedirs(out)
    proc = run_tracker(case_dir, work, out, run_at="2026-04-21T00:00:00Z")
    check("C01", "cooldown fixture runs", proc.returncode == 0, proc.stderr[-400:])
    if proc.returncode != 0:
        return
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    decisions = read_jsonl(os.path.join(out, "alert_decisions.jsonl"))
    deliveries = read_jsonl(os.path.join(out, "delivery_log.jsonl"))
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl"))
    check("C02", "two windows produce exactly two changes", len(events) == 2,
          [e["event_type"] for e in events])
    check("C03", "the two changes belong to one work family",
          len({e["work_uid"] for e in events}) == 1,
          [e["work_uid"] for e in events])
    revised = next((e for e in events if e["event_type"] == "revised_preprint"), None)
    check("C04", "the second arXiv version is a revision of the first",
          bool(revised) and revised["identity"]["arxiv_version"] == 2
          and [n["stage"] for n in revised["version_chain"]["nodes"]] == ["preprint", "preprint"],
          [n.get("arxiv_version") for n in (revised or {}).get("version_chain", {}).get("nodes", [])])
    second_decision = decision_for(decisions, revised["event_id"]) if revised else None
    check("C05", "the second alert is suppressed by the cooldown",
          bool(second_decision) and second_decision["decision"] == "suppress"
          and second_decision["reason_code"] == "cooldown_active"
          and second_decision["rule_id"] == "alert.cooldown",
          second_decision)
    check("C06", "the suppressed change keeps its evidence row",
          bool(revised) and bool(revised.get("ledger_row_ids"))
          and any(row["ledger_row_id"] in revised["ledger_row_ids"] for row in rows),
          (revised or {}).get("ledger_row_ids"))
    check("C07", "only one delivery is produced for the work", len(deliveries) == 1,
          len(deliveries))


# ---------------------------------------------------------------------------
# 3. Review-conflict fixture
# ---------------------------------------------------------------------------

def test_review_conflict(root):
    case_dir = os.path.join(FIXTURES, "review-conflict")
    work = os.path.join(root, "rc-work")
    out = os.path.join(root, "rc-out")
    os.makedirs(work)
    os.makedirs(out)
    proc = run_tracker(case_dir, work, out, run_at="2026-03-10T00:00:00Z")
    check("R01", "review-conflict fixture runs", proc.returncode == 0,
          proc.stderr[-400:])
    if proc.returncode != 0:
        return
    clusters = read_jsonl(os.path.join(out, "clusters.jsonl"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    windows = load_json(os.path.join(out, "windows.json"))
    check("R02", "conflicting identifiers keep two separate works",
          len(clusters) == 2 and len({c["work_uid"] for c in clusters}) == 2,
          [c["work_uid"] for c in clusters])
    check("R03", "both works require manual review",
          all(c["requires_review"] for c in clusters),
          [c["requires_review"] for c in clusters])
    check("R04", "the duplicate decision is manual_review, never auto_merge",
          all(p["decision"] == "manual_review" for c in clusters
              for p in c["pair_decisions"])
          and not any(p["decision"] == "auto_merge" for c in clusters
                      for p in c["pair_decisions"]),
          [[p["decision"] for p in c["pair_decisions"]] for c in clusters])
    check("R05", "the review queue exposes both works",
          len(substantive["review_queue"]) == 2, len(substantive["review_queue"]))
    check("R06", "the display timezone is declared without changing window instants",
          windows["display_timezone"] == "Asia/Shanghai"
          and all(w["start"].endswith("Z") for w in windows["windows"]),
          windows["display_timezone"])
    decisions = read_jsonl(os.path.join(out, "alert_decisions.jsonl"))
    check("R07", "coarse publication dates are late-index, so nothing alerts",
          all(d["reason_code"] == "below_min_severity" for d in decisions)
          and len(decisions) == 2, [d["reason_code"] for d in decisions])


# ---------------------------------------------------------------------------
# 4. Lookback overlap in a generated case
# ---------------------------------------------------------------------------

def build_lookback_case(root_dir):
    case = {
        "_synthetic": True,
        "case_id": "synthetic-lookback-001",
        "research_question": "Synthetic lookback overlap placement",
        "subscription": {
            "subscription_id": "sub_synth_lookback",
            "topic": "Lookback overlap",
            "display_timezone": "Asia/Shanghai",
            "requested_sources": ["crossref"],
            "policy": {"min_severity": "normal", "cooldown_hours": 0,
                       "lookback_hours": 48, "late_index_threshold_days": 90},
            "windows": [
                {"start": "2026-01-05T00:00:00Z", "end": "2026-01-12T00:00:00Z"},
                {"start": "2026-01-12T00:00:00Z", "end": "2026-01-19T00:00:00Z"},
            ],
        },
        "output_contract": {"fields": {"case_id": "string", "status": "string",
                                       "changes": "array"},
                            "required": ["case_id", "status", "changes"]},
    }
    first = {
        "source": "crossref",
        "window_start": "2026-01-05T00:00:00Z",
        "window_end": "2026-01-12T00:00:00Z",
        "message": {"items": [{
            "DOI": "10.9999/synth.7001",
            "title": ["Synthetic lookback overlap record"],
            "author": [{"family": "Serrano", "given": "M."}],
            "published-online": {"date-parts": [[2026, 1, 6]]},
            "container-title": ["Synthetic Journal"],
            "type": "journal-article",
            "indexed_at": "2026-01-06T03:00:00Z",
        }]},
    }
    second = {
        "source": "crossref",
        "window_start": "2026-01-12T00:00:00Z",
        "window_end": "2026-01-19T00:00:00Z",
        "message": {"items": [
            {
                "DOI": "10.9999/synth.7001",
                "title": ["Synthetic lookback overlap record"],
                "author": [{"family": "Serrano", "given": "M."}],
                "published-online": {"date-parts": [[2026, 1, 6]]},
                "container-title": ["Synthetic Journal"],
                "type": "journal-article",
                "indexed_at": "2026-01-11T22:00:00Z",
            },
            {
                "DOI": "10.9999/synth.7002",
                "title": ["Synthetic in-window record"],
                "author": [{"family": "Takeda", "given": "K."}],
                "published-online": {"date-parts": [[2026, 1, 13]]},
                "container-title": ["Synthetic Journal"],
                "type": "journal-article",
                "indexed_at": "2026-01-13T01:00:00Z",
            },
        ]},
    }
    os.makedirs(os.path.join(root_dir, "materials", "w1"))
    os.makedirs(os.path.join(root_dir, "materials", "w2"))
    with open(os.path.join(root_dir, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(case, handle, ensure_ascii=False, indent=2)
    with open(os.path.join(root_dir, "materials", "w1", "crossref.json"), "w",
              encoding="utf-8") as handle:
        json.dump(first, handle, ensure_ascii=False, indent=2)
    with open(os.path.join(root_dir, "materials", "w2", "crossref.json"), "w",
              encoding="utf-8") as handle:
        json.dump(second, handle, ensure_ascii=False, indent=2)
    return root_dir


def test_lookback_and_timezone(root):
    case_dir = build_lookback_case(os.path.join(root, "lookback-case"))
    work = os.path.join(root, "lb-work")
    out = os.path.join(root, "lb-out")
    os.makedirs(work)
    os.makedirs(out)
    proc = run_tracker(case_dir, work, out, run_at="2026-01-20T00:00:00Z")
    check("L01", "lookback fixture runs", proc.returncode == 0, proc.stderr[-400:])
    if proc.returncode != 0:
        return
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl"))
    windows = load_json(os.path.join(out, "windows.json"))
    second_window = "w_20260112T000000Z_20260119T000000Z"
    second_events = [e for e in events if e["window_id"] == second_window]
    check("L02", "the lookback row produces no event in the later window",
          len(second_events) == 1
          and (second_events[0].get("identity") or {}).get("doi")
          == "10.9999/synth.7002",
          [(e["event_type"], (e.get("identity") or {}).get("doi")) for e in second_events])
    lookback_rows = [row for row in rows
                     if row.get("window_id") == second_window
                     and row.get("window_membership") == "lookback_overlap"]
    check("L03", "the lookback row is retained as overlap evidence",
          len(lookback_rows) == 1, [r.get("window_membership") for r in rows
                                    if r.get("window_id") == second_window])
    check("L04", "a lookback-only row creates no change event",
          bool(lookback_rows) and lookback_rows[0]["change_event"] == [],
          lookback_rows[0]["change_event"] if lookback_rows else None)
    check("L05", "the lookback horizon is recorded on the window",
          any(w.get("lookback_hours") == 48.0 for w in windows["windows"]),
          [w.get("lookback_hours") for w in windows["windows"]])
    check("L06", "the display timezone is declarative, windows stay UTC",
          windows["display_timezone"] == "Asia/Shanghai"
          and all(w["start"].endswith("Z") for w in windows["windows"]),
          windows["display_timezone"])
    check("L07", "Asia/Shanghai rendering is +08:00",
          normalize.format_instant(
              _dt.datetime(2026, 1, 12, tzinfo=UTC), "Asia/Shanghai").endswith("+0800"),
          normalize.format_instant(_dt.datetime(2026, 1, 12, tzinfo=UTC),
                                   "Asia/Shanghai"))


# ---------------------------------------------------------------------------
# 5. Two-phase commit and stale stage recovery
# ---------------------------------------------------------------------------

def test_two_phase(root):
    work = os.path.join(root, "tp-work")
    out = os.path.join(root, "tp-out")
    case_dir = os.path.join(FIXTURES, "cooldown")
    os.makedirs(work)
    os.makedirs(out)

    # -- unit-level two-phase behaviour -----------------------------------
    run_at = "2026-04-01T00:00:00Z"
    state = state_mod.new_state("case-x", {"subscription_id": "sub_x"}, {}, run_at,
                                "sub_x")
    state["updated_at"] = "2026-04-01T00:00:00Z"
    digest_a = state_mod.digest_state(state)
    state["updated_at"] = "2027-01-01T00:00:00Z"
    check("T01", "the state digest ignores volatile timestamps",
          digest_a == state_mod.digest_state(state), None)
    token_one = state_mod.window_commit_token(digest_a, "w_a", "in_1")
    token_two = state_mod.window_commit_token(digest_a, "w_a", "in_1")
    token_three = state_mod.window_commit_token(digest_a, "w_b", "in_1")
    check("T02", "commit tokens are deterministic and input-bound",
          token_one == token_two and token_one != token_three,
          (token_one, token_three))
    state_mod.begin_commit(work, token_one, "w_a", "bh_x", state)
    check("T03", "phase one stages the state without committing it",
          os.path.exists(state_mod.pending_path_for(work))
          and not os.path.exists(state_mod.state_path_for(work)), None)
    wrong = state_mod.finish_commit(work, "ct_wrong")
    check("T04", "a mismatched token does not commit",
          wrong.get("committed") is False
          and os.path.exists(state_mod.pending_path_for(work)), wrong)
    right = state_mod.finish_commit(work, token_one)
    check("T05", "the matching token promotes the state and clears the stage",
          right.get("committed") is True
          and os.path.exists(state_mod.state_path_for(work))
          and not os.path.exists(state_mod.pending_path_for(work)), right)

    # -- CLI recovery from a stale stage ----------------------------------
    os.makedirs(os.path.join(work, "state"), exist_ok=True)
    with open(os.path.join(work, "state", "state.pending.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"commit_token": "ct_stale_from_a_crashed_run",
                   "window_id": "w_stale", "state": {}}, handle)
    proc = run_tracker(case_dir, work, out, run_at="2026-04-21T00:00:00Z")
    manifest = load_json(os.path.join(work, "run_manifest.json"))
    issues = [issue for issue in manifest.get("issues") or []
              if issue.get("kind") == "abandoned_pending_commit"]
    check("T06", "a stale staged commit is abandoned and reported",
          proc.returncode == 0 and issues, manifest.get("issues"))
    check("T07", "the abandoned stage leaves a single committed state",
          os.path.exists(state_mod.state_path_for(work))
          and not os.path.exists(state_mod.pending_path_for(work)), None)
    state_after = load_json(state_mod.state_path_for(work))
    check("T08", "the recovered run still commits both windows",
          len(state_after["windows"]) == 2, sorted(state_after["windows"]))

    create_work = os.path.join(root, "create-work")
    create_out = os.path.join(root, "create-out")
    created = run_command(["create", "--input-dir", case_dir,
                           "--work-dir", create_work, "--out-dir", create_out,
                           "--run-at", "2026-04-01T00:00:00Z"])
    created_state = load_json(state_mod.state_path_for(create_work))
    check("T09", "explicit create records exactly one lifecycle creation",
          created.returncode == 0
          and [entry["action"] for entry in created_state["lifecycle"]]
          == ["create"], created_state["lifecycle"])


# ---------------------------------------------------------------------------
# 6. Normalization units
# ---------------------------------------------------------------------------

def test_normalize_units():
    variants = ["10.1000/ABC.123", "https://doi.org/10.1000/abc.123",
                "http://dx.doi.org/10.1000/abc.123", "doi:10.1000/abc.123",
                "  <10.1000/abc.123.>  "]
    normalized = {normalize.normalize_doi(value)["value"] for value in variants}
    check("N01", "DOI variants normalize to one value",
          normalized == {"10.1000/abc.123"}, normalized)
    rejected = normalize.normalize_doi("10.1000")
    check("N02", "a malformed DOI is rejected, not truncated",
          rejected["ok"] is False and rejected["value"] is None
          and rejected["rule"] == "doi:shape_rejected", rejected)
    unknown = normalize.normalize_doi("N/A")
    check("N03", "an unknown marker is not an identifier",
          unknown["ok"] is False
          and unknown["rule"] == "doi:unknown_marker_rejected", unknown)
    data_doi = normalize.normalize_doi("10.48550/arXiv.2601.99001")
    check("N04", "an arXiv data DOI is not treated as a journal DOI",
          data_doi["ok"] is False
          and data_doi["rule"] == "doi:arxiv_data_doi_not_a_journal_doi", data_doi)

    arxiv = normalize.normalize_arxiv("arXiv:2601.99001v3")
    check("N05", "arXiv version is kept separate from the base id",
          arxiv["value"] == {"id": "2601.99001", "base": "2601.99001", "version": 3},
          arxiv["value"])
    old = normalize.normalize_arxiv("hep-th/9901001v2")
    check("N06", "old-style arXiv ids are supported",
          old["value"]["base"] == "hep-th/9901001" and old["value"]["version"] == 2,
          old["value"])
    from_url = normalize.normalize_arxiv("https://arxiv.org/pdf/2601.99001v1.pdf")
    check("N07", "arXiv URLs normalize",
          from_url["value"]["base"] == "2601.99001", from_url["value"])

    pmid = normalize.normalize_pmid("PMID: 12345678")
    pmcid = normalize.normalize_pmcid("https://ncbi.nlm.nih.gov/pmc/articles/PMC7654321/")
    check("N08", "PMID and PMCID normalize",
          pmid["value"] == "12345678" and pmcid["value"] == "PMC7654321",
          (pmid["value"], pmcid["value"]))
    check("N09", "a non-numeric PMID is rejected",
          normalize.normalize_pmid("abc")["ok"] is False, None)

    offset = normalize.parse_instant("2026-01-12T08:30:00+08:00")
    check("N10", "an offset instant converts to UTC",
          offset[0] == _dt.datetime(2026, 1, 12, 0, 30, tzinfo=UTC)
          and offset[1] == "second", offset)
    coarse = normalize.parse_instant("2025-10")
    check("N11", "a month-only date is anchored and marked coarse",
          coarse[0] == _dt.datetime(2025, 10, 1, tzinfo=UTC)
          and coarse[1] == "month", coarse)
    year = normalize.parse_instant("2025")
    check("N12", "a year-only date is anchored and marked coarse",
          year[0] == _dt.datetime(2025, 1, 1, tzinfo=UTC) and year[1] == "year",
          year)
    parts = normalize.parse_instant({"date-parts": [[2026, 1, 6]]})
    check("N13", "Crossref date-parts parse with day precision",
          parts[0] == _dt.datetime(2026, 1, 6, tzinfo=UTC) and parts[1] == "day",
          parts)
    check("N14", "an unknown marker never becomes a date",
          normalize.parse_instant("N/A")[0] is None, None)
    start = _dt.datetime(2026, 1, 5, tzinfo=UTC)
    end = _dt.datetime(2026, 1, 12, tzinfo=UTC)
    check("N15", "window membership is half-open at both ends",
          normalize.in_window(start, start, end) is True
          and normalize.in_window(end, start, end) is False, None)

    check("N16", "title keys ignore punctuation, case and version suffixes",
          normalize.title_key("Deep Learning: A Study (v2)")
          == normalize.title_key("deep   learning — a study"), None)
    check("N17", "version ranking orders preprint < published < correction < retraction",
          normalize.version_rank("preprint_v1")
          < normalize.version_rank("published")
          < normalize.version_rank("correction")
          < normalize.version_rank("retraction"), None)
    check("N18", "preprint classification is derived from the supplied row",
          normalize.classify_publication(["preprint"], "T", "arXiv", None,
                                         {"base": "x", "version": 2})[1]
          == "preprint_v2", None)
    check("N19", "a retraction title prefix is recognised",
          normalize.classify_publication([], "Retraction Note: T", "J", "10.1/x",
                                         None)[0] == "retraction", None)


# ---------------------------------------------------------------------------
# 7. Identity units
# ---------------------------------------------------------------------------

def fake_record(record_id, doi=None, title="A synthetic work", authors=("lee",),
                year=2026, venue="Synthetic Journal", ptype="published",
                label="published"):
    return {
        "record_id": record_id,
        "malformed": False,
        "source_id": "crossref",
        "window_id": "w_test",
        "doi": doi,
        "arxiv": None,
        "arxiv_base": None,
        "arxiv_version": None,
        "pmid": None,
        "pmcid": None,
        "title": title,
        "title_key": normalize.title_key(title),
        "title_tokens": sorted(normalize.token_set(title)),
        "authors": list(authors),
        "author_keys": list(authors),
        "year": year,
        "venue": venue,
        "publication_type": ptype,
        "version_label": label,
        "relations": [],
        "published_at": _dt.datetime(year, 1, 1, tzinfo=UTC),
        "published_precision": "day",
        "indexed_at": _dt.datetime(year, 1, 2, tzinfo=UTC),
        "indexed_basis": "record:indexed_at",
        "raw_content_sha256": "hash-" + record_id,
        "material": {"relpath": "m.json", "locator": "m.json#L1", "sha256": "abc"},
    }


def test_identity_units():
    same_doi = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x"), fake_record("r0002", doi="10.1000/x")],
        {}, {"fuzzy_title_threshold": 0.92})
    clusters, pairs = same_doi
    check("I01", "a shared DOI merges automatically",
          len(clusters) == 1 and pairs and pairs[0]["decision"] == "auto_merge",
          [p["decision"] for p in pairs])

    conflict = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x"), fake_record("r0002", doi="10.1000/y")],
        {}, {"fuzzy_title_threshold": 0.92})
    clusters, pairs = conflict
    check("I02", "conflicting DOIs on an identical title never auto-merge",
          len(clusters) == 2 and all(p["decision"] == "manual_review" for p in pairs)
          and all(c["requires_review"] for c in clusters),
          [p["decision"] for p in pairs])

    no_support = identity.cluster_window(
        [fake_record("r0001", title="Shared synthetic title", authors=("lee",)),
         fake_record("r0002", title="Shared synthetic title", authors=("park",))],
        {}, {"fuzzy_title_threshold": 0.92})
    clusters, pairs = no_support
    check("I03", "an identical title without author support is review, not a merge",
          len(clusters) == 2 and pairs and pairs[0]["decision"] == "manual_review",
          [p["decision"] for p in pairs])

    long_left = " ".join("token%02d" % index for index in range(13))
    long_right = " ".join("token%02d" % index for index in range(12)) + " token99"
    near = identity.cluster_window(
        [fake_record("r0001", title=long_left, authors=("lee",)),
         fake_record("r0002", title=long_right, authors=("park",))],
        {}, {"fuzzy_title_threshold": 0.92})
    clusters, pairs = near
    check("I04", "near-title similarity alone yields distinct or review only",
          len(clusters) == 2
          and all(p["decision"] in ("manual_review", "distinct") for p in pairs)
          and not any(p["decision"] == "auto_merge" for p in pairs),
          [p["decision"] for p in pairs])

    article = fake_record("r0001", doi="10.1000/x")
    notice = fake_record("r0002", doi="10.1000/x.c1", title="Correction to: A synthetic work",
                         ptype="correction", label="correction")
    notice["relations"] = [{"target_doi": "10.1000/x", "kind": "declared_relation"}]
    clusters, pairs = identity.cluster_window([article, notice], {},
                                              {"fuzzy_title_threshold": 0.92})
    check("I05", "a correction joins its article as a related node",
          len(clusters) == 1
          and any(p["rule"] == "declared_relation_target" for p in pairs),
          [(p["rule"], p["decision"]) for p in pairs])
    chain = identity.build_chain(clusters[0])
    check("I06", "the chain places correction after the article",
          [node["stage"] for node in chain["nodes"]] == ["published", "correction"]
          and identity.work_status(chain) == "corrected",
          ([node["stage"] for node in chain["nodes"]], identity.work_status(chain)))

    prior_work = {
        "w_existing": {"strong_keys": ["doi:10.1000/x"], "title_keys": [],
                       "author_keys": [], "first_window": "w_1",
                       "node_fingerprints": [], "nodes": [],
                       "status": "preprint_only"},
    }
    clusters, _pairs = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x")], prior_work,
        {"fuzzy_title_threshold": 0.92})
    check("I07", "a later DOI keeps the existing work uid",
          clusters[0]["work_uid"] == "w_existing"
          and clusters[0]["identity_origin"] == "matched_existing_work",
          (clusters[0]["work_uid"], clusters[0]["identity_origin"]))

    preprint = fake_record("r0001", doi="10.1101/2026.01.01.123456",
                           ptype="preprint", label="preprint_v1")
    journal = fake_record("r0002", doi="10.1000/journal.1",
                          ptype="published", label="published")
    clusters, pairs = identity.cluster_window(
        [preprint, journal], {}, {"fuzzy_title_threshold": 0.92})
    check("I08", "distinct preprint and journal DOIs can form one version family",
          len(clusters) == 1 and not clusters[0]["conflicts"]
          and any(pair["decision"] == "auto_merge" for pair in pairs),
          (len(clusters), clusters[0]["conflicts"] if clusters else None, pairs))

    left = fake_record("r0001", doi="10.1000/article.a")
    right = fake_record("r0002", doi="10.1000/article.b")
    for record in (left, right):
        record["arxiv_base"] = "2601.12345"
        record["arxiv"] = {"id": "2601.12345", "base": "2601.12345", "version": 1}
    clusters, pairs = identity.cluster_window(
        [left, right], {}, {"fuzzy_title_threshold": 0.92})
    check("I09", "a shared arXiv id does not override conflicting article DOIs",
          len(clusters) == 2
          and any(pair["decision"] == "manual_review" for pair in pairs),
          (len(clusters), pairs))

    fresh = fake_record("r0001", doi="10.1000/future.normal")
    clusters, _pairs = identity.cluster_window(
        [fresh], {}, {"fuzzy_title_threshold": 0.92})
    window = {"window_id": "w_test", "start": _dt.datetime(2026, 1, 1, tzinfo=UTC),
              "end": _dt.datetime(2026, 1, 8, tzinfo=UTC),
              "start_iso": "2026-01-01T00:00:00Z",
              "end_iso": "2026-01-08T00:00:00Z"}
    pending_state = {"works": {}, "pending_backfill": [{"source_id": "crossref"}]}
    events, _reports = engine.derive_events(
        clusters, pending_state, window, engine.normalize_policy({}), [],
        ["crossref"], {"sources": ["crossref"], "records": 1})
    check("I10", "a future normal row is not mislabeled as retry backfill",
          events[0]["event_type"] == "new_work"
          and events[0]["retry_sources"] == [], events[0])


# ---------------------------------------------------------------------------
# 8. Contract adaptation units
# ---------------------------------------------------------------------------

def test_contract_units():
    schema = contract.parse_contract({"the_shape": {"type": "object"}})
    check("K01", "a plain field map is parsed as a contract",
          schema["shape"] == "plain_map" and "the_shape" in schema["properties"],
          schema["shape"])
    fields = contract.parse_contract({"fields": {"a": "string"}, "required": ["a"]})
    check("K02", "a fields map keeps its required list",
          fields["shape"] == "fields_map" and fields["required"] == ["a"],
          (fields["shape"], fields["required"]))
    jsonschema = contract.parse_contract(
        {"type": "object",
         "properties": {"case_id": {"type": "string"}},
         "required": ["case_id"]})
    check("K03", "JSON-Schema properties are parsed",
          jsonschema["shape"] == "json_schema"
          and jsonschema["required"] == ["case_id"], jsonschema["shape"])

    substantive = {
        "case_id": "case-1", "status": "partial", "status_note": "note",
        "research_question": "q", "counts": {"a": 1}, "windows": [],
        "changes": [], "alerts": {}, "evidence": [], "uncertainty": {},
        "coverage": {}, "queries": [], "subscription": {}, "result": {},
        "run": {}, "summary": "s", "artifacts": {},
    }
    report, mapped = contract.build_mapping(
        {"properties": {"case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "changes": {"type": "array"}},
         "required": ["case_id", "status", "changes"]},
        substantive, {})
    check("K04", "a supported contract maps without problems",
          report["status"] == "supported" and not report["problems"]
          and mapped["case_id"] == "case-1", report)
    report, mapped = contract.build_mapping(
        {"properties": {"case_id": {"type": "string"},
                        "totally_custom_field": {"type": "string"}},
         "required": ["case_id", "totally_custom_field"]},
        substantive, {})
    check("K05", "an unmappable required field is null and reported",
          mapped["totally_custom_field"] is None and report["problems"]
          and report["status"] == "partial", report)

    validation = contract.validate_result({"case_id": "other"}, None, "case-1")
    check("K06", "a case_id mismatch fails validation",
          validation["valid"] is False, validation["errors"])
    status, note = contract.choose_status(
        "complete", {"properties": {"status": {"enum": ["partial", "failed"]}}})
    check("K07", "status is mapped into the contract enum with a note",
          status == "partial" and note is not None, (status, note))
    strict = {"properties": {"case_id": {"type": "string"},
                             "result": {"type": "object"}},
              "required": ["case_id"], "additionalProperties": False}
    validation = contract.validate_result(
        {"case_id": "case-1", "result": "not-an-object", "extra": 1}, strict,
        "case-1")
    check("K08", "type mismatches and strict extra keys fail closed",
          validation["valid"] is False
          and any("expected type" in error for error in validation["errors"])
          and any("additional properties" in error
                  for error in validation["errors"]),
          (validation["errors"], validation["warnings"]))

    nested = {
        "properties": {
            "caseId": {"type": "string"},
            "run_status": {"type": "string", "enum": ["success", "partial"]},
            "changes": {"type": "array", "items": {"type": "object",
                        "required": ["event_id"],
                        "properties": {"event_id": {"type": "string"}}}},
        },
        "required": ["caseId", "run_status", "changes"],
        "additionalProperties": False,
    }
    mapped_report, mapped = contract.build_mapping(
        nested, {**substantive, "status": "complete", "changes": []}, {})
    contract.set_semantic(mapped, nested, "status", "success")
    nested_validation = contract.validate_result(mapped, nested, "case-1")
    check("K09", "strict alias fields preserve exact names without extra case_id/status",
          mapped_report["status"] == "supported"
          and set(mapped) == {"caseId", "run_status", "changes"}
          and nested_validation["valid"],
          (mapped, nested_validation))

    bad_nested = dict(mapped)
    bad_nested["changes"] = [{}]
    nested_invalid = contract.validate_result(bad_nested, nested, "case-1")
    check("K10", "nested array item requirements are validated",
          not nested_invalid["valid"]
          and any("event_id" in error for error in nested_invalid["errors"]),
          nested_invalid["errors"])

    unsupported = {"properties": {"case_id": {"$ref": "#/defs/id"}},
                   "required": ["case_id"]}
    unsupported_report = contract.validate_result(
        {"case_id": "case-1"}, unsupported, "case-1")
    check("K11", "unsupported schema composition fails closed",
          not unsupported_report["valid"]
          and any("unsupported output_contract" in error
                  for error in unsupported_report["errors"]),
          unsupported_report["errors"])


# ---------------------------------------------------------------------------
# 8b. Fallback window when nothing declares one
# ---------------------------------------------------------------------------

def build_no_window_case(root_dir):
    case = {
        "_synthetic": True,
        "case_id": "synthetic-no-window-001",
        "research_question": "Synthetic fallback window derivation",
        "subscription": {"subscription_id": "sub_synth_nowindow", "topic": "t",
                         "requested_sources": ["local_import"],
                         "policy": {"min_severity": "normal"}},
        "output_contract": {"fields": {"case_id": "string", "status": "string",
                                       "changes": "array"},
                            "required": ["case_id", "status", "changes"]},
    }
    os.makedirs(os.path.join(root_dir, "materials"))
    with open(os.path.join(root_dir, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(case, handle, ensure_ascii=False, indent=2)
    rows = [
        {"doi": "10.1000/fb1", "title": "Synthetic fallback record one",
         "authors": [{"family": "Alvarez"}],
         "published_at": "2026-06-02T00:00:00Z",
         "indexed_at": "2026-06-03T00:00:00Z", "type": "journal-article",
         "venue": "Synthetic Journal"},
        {"doi": "10.1000/fb2", "title": "Synthetic fallback record two",
         "authors": [{"family": "Brandt"}],
         "published_at": "2026-06-05T00:00:00Z",
         "indexed_at": "2026-06-05T12:00:00Z", "type": "journal-article",
         "venue": "Synthetic Journal"},
    ]
    with open(os.path.join(root_dir, "materials", "batch.jsonl"), "w",
              encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return root_dir


def test_fallback_window(root):
    case_dir = build_no_window_case(os.path.join(root, "nowindow-case"))
    work = os.path.join(root, "fb-work")
    out = os.path.join(root, "fb-out")
    os.makedirs(work)
    os.makedirs(out)
    proc = run_tracker(case_dir, work, out, run_at="2026-06-06T00:00:00Z")
    check("F01", "a case with no declared window still runs",
          proc.returncode == 0, proc.stderr[-400:])
    if proc.returncode != 0:
        return
    windows = load_json(os.path.join(out, "windows.json"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    only = windows["windows"][0]
    check("F02", "a single window is derived from the observed index instants",
          len(windows["windows"]) == 1
          and only["basis"] == "derived:record_index_timestamps",
          only.get("basis"))
    check("F03", "the derived window is reported, not presented as a cadence",
          substantive["status"] == "partial"
          and "window_derived_from_record_timestamps" in substantive["status_note"],
          substantive["status_note"])
    check("F04", "both supplied rows are tracked inside the derived window",
          len(events) == 2 and {e["event_type"] for e in events} == {"new_work"},
          [e["event_type"] for e in events])
    replay = run_command(["replay", "--out-dir", out])
    check("F05", "a derived window is replayable like a declared one",
          replay.returncode == 0, replay.stdout)


# ---------------------------------------------------------------------------
# 9. Embedded organizer snapshots
# ---------------------------------------------------------------------------

def test_embedded_sources(root):
    case_dir = os.path.join(root, "embedded-case")
    os.makedirs(case_dir)
    common = {
        "doi": "10.9997/embedded.1",
        "title": "A fictional embedded snapshot work",
        "authors": ["A. Tester"],
        "year": 2026,
        "published_at": "2026-07-02T00:00:00Z",
        "indexed_at": "2026-07-03T00:00:00Z",
        "type": "journal-article",
    }
    case = {
        "case_id": "synthetic-embedded-sources",
        "research_question": "Track a fictional embedded source snapshot",
        "subscription": {
            "requested_sources": ["crossref", "europe_pmc"],
            "windows": [{"start": "2026-07-01T00:00:00Z",
                         "end": "2026-07-08T00:00:00Z"}],
        },
        "sources": {
            "crossref": {"window_start": "2026-07-01T00:00:00Z",
                         "window_end": "2026-07-08T00:00:00Z",
                         "records": [common]},
            "europe_pmc": {"window_start": "2026-07-01T00:00:00Z",
                           "window_end": "2026-07-08T00:00:00Z",
                           "records": [{**common, "doi": "https://doi.org/10.9997/embedded.1"}]},
        },
        "output_contract": {"fields": {"case_id": "string", "status": "string",
                                        "changes": "array", "evidence": "array",
                                        "uncertainty": "object"},
                            "required": ["case_id", "status", "changes"],
                            "additionalProperties": False},
    }
    with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(case, handle)
    work, out = os.path.join(root, "work"), os.path.join(root, "out")
    proc = run_tracker(case_dir, work, out, run_at="2026-07-08T01:00:00Z")
    events = read_jsonl(os.path.join(out, "change_events.jsonl")) if proc.returncode == 0 else []
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl")) if proc.returncode == 0 else []
    check("E01", "embedded source maps retain their dictionary source names",
          proc.returncode == 0
          and {row.get("source_id") for row in rows if row.get("row_kind") == "record"}
          == {"crossref", "europe_pmc"},
          (proc.stderr[-300:], {row.get("source_id") for row in rows}))
    check("E02", "embedded duplicate source rows produce one corroborated change",
          len([event for event in events if event["event_type"] != "no_change"]) == 1
          and set(events[0].get("sources") or []) == {"crossref", "europe_pmc"},
          events)


# ---------------------------------------------------------------------------
# 10. No-network and no-write guarantees
# ---------------------------------------------------------------------------

def test_static_guarantees():
    forbidden = ("import socket", "urllib.request", "urlopen(", "import requests",
                 "http.client", "socket.socket", "HTTPSConnection")
    offenders = []
    for name in sorted(os.listdir(SCRIPTS)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
            text = handle.read()
        for token in forbidden:
            if token in text:
                offenders.append((name, token))
    check("S01", "no script imports a network client", not offenders, offenders)
    check("S02", "no __pycache__ is left inside the package",
          not os.path.exists(os.path.join(SCRIPTS, "__pycache__")), None)
    stale = []
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        if "__pycache__" in dirnames:
            stale.append(os.path.join(dirpath, "__pycache__"))
        stale.extend(os.path.join(dirpath, name) for name in filenames
                     if name.endswith((".pyc", ".pyo")))
    check("S03", "the package contains no bytecode artifacts", not stale, stale)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    if not os.path.isfile(TRACKER):
        print("FAIL: tracker.py not found at %s" % TRACKER)
        return 2
    root = tempfile.mkdtemp(prefix="lut-tests-")
    try:
        test_normalize_units()
        test_identity_units()
        test_contract_units()
        test_multiwindow(_mkdirs(root, "mw"))
        test_determinism(_mkdirs(root, "det"))
        test_cooldown(_mkdirs(root, "cd"))
        test_review_conflict(_mkdirs(root, "rc"))
        test_lookback_and_timezone(_mkdirs(root, "lb"))
        test_two_phase(_mkdirs(root, "tp"))
        test_fallback_window(_mkdirs(root, "fb"))
        test_embedded_sources(_mkdirs(root, "emb"))
        test_static_guarantees()
    finally:
        shutil.rmtree(root, ignore_errors=True)

    failed = [item for item in CHECKS if not item["ok"]]
    total = len(CHECKS)
    groups = {}
    for item in CHECKS:
        groups[item["id"][0]] = groups.get(item["id"][0], 0) + 1
    print("")
    print("checks: %d passed, %d failed, %d total" % (total - len(failed),
                                                      len(failed), total))
    print("groups: " + ", ".join("%s=%d" % (key, groups[key])
                                 for key in sorted(groups)))
    if failed:
        print("")
        for item in failed:
            print("FAILED %s: %s" % (item["id"], item["description"]))
            if item["detail"] is not None:
                print("  detail: %r" % (item["detail"],))
        print("")
        print("self_test: FAIL")
        return 1
    print("self_test: PASS (contract, windows, identity, chains, backfill, "
          "alerts, ledger, replay, idempotency, determinism)")
    return 0


def _mkdirs(root, name):
    path = os.path.join(root, name)
    os.makedirs(path, exist_ok=True)
    return path


if __name__ == "__main__":
    sys.exit(main())
