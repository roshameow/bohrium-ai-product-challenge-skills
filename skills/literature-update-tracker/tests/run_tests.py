#!/usr/bin/env python3
"""Deterministic, bounded behaviour tests for the literature update tracker.

Run from anywhere::

    python3 tests/run_tests.py            # full suite
    python3 tests/run_tests.py -v         # per-check output

The suite never touches the network, never writes inside the package and always
works in a throwaway temporary directory. It exits 0 only when every check
passes. All case material is generated in-process and is explicitly synthetic:
passing proves the mechanics, not real-world tracking quality.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
TRACKER = os.path.join(SCRIPTS, "tracker.py")
EXAMPLE = os.path.join(PKG, "examples", "synthetic-two-windows")

sys.path.insert(0, SCRIPTS)

import contract  # noqa: E402
import engine  # noqa: E402
import identity  # noqa: E402
import normalize  # noqa: E402

UTC = _dt.timezone.utc
CHECKS = []
VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

def check(check_id, description, condition, detail=None):
    ok = bool(condition)
    CHECKS.append({"id": check_id, "description": description, "ok": ok})
    if VERBOSE or not ok:
        print("%s %-6s %s" % ("PASS" if ok else "FAIL", check_id, description))
        if not ok and detail is not None:
            print("        %r" % (detail,))
    return ok


def run_tracker(input_dir, work_dir, out_dir, extra=(),
                run_at="2026-02-10T00:00:00Z", timeout=300):
    args = [sys.executable, "-B", TRACKER, "run",
            "--input-dir", input_dir,
            "--work-dir", work_dir,
            "--out-dir", out_dir,
            "--run-at", run_at] + list(extra)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(args, capture_output=True, text=True, env=env,
                          timeout=timeout, cwd=PKG)


def run_command(args, timeout=300):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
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


def workspace(root, name):
    """A fresh, isolated work/out pair under the shared suite root."""
    base = os.path.join(root, name)
    work = os.path.join(base, "work")
    out = os.path.join(base, "out")
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    return work, out


def write_case(root, case, materials):
    """Materialise a case.json plus material files under one directory."""
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(case, handle, ensure_ascii=False, indent=2)
    for relpath, content in materials.items():
        full = os.path.join(root, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            if isinstance(content, (dict, list)):
                json.dump(content, handle, ensure_ascii=False, indent=2)
            else:
                handle.write(content if content.endswith("\n") else content + "\n")


def events_by_type(events):
    grouped = {}
    for event in events:
        grouped.setdefault(event["event_type"], []).append(event)
    return grouped


def work_uid_for(events, needle):
    for event in events:
        blob = json.dumps(event, ensure_ascii=False)
        if needle in blob:
            return event["work_uid"]
    return None


# ---------------------------------------------------------------------------
# Scenario builders (all synthetic, generated in-process)
# ---------------------------------------------------------------------------

WINDOWS = [
    {"start": "2026-03-02T00:00:00Z", "end": "2026-03-09T00:00:00Z"},
    {"start": "2026-03-09T00:00:00Z", "end": "2026-03-16T00:00:00Z"},
    {"start": "2026-03-16T00:00:00Z", "end": "2026-03-23T00:00:00Z"},
    {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"},
]


def rich_case():
    case = {
        "_synthetic": True,
        "case_id": "synthetic-rich-tracker-001",
        "research_question": "Which synthetic studies report markers for preterm birth?",
        "subscription": {
            "subscription_id": "sub_synth_rich",
            "topic": "Synthetic tracking of preterm birth markers",
            "display_timezone": "UTC",
            "requested_sources": ["arxiv", "crossref"],
            "policy": {"min_severity": "normal", "cooldown_hours": 24,
                       "late_index_threshold_days": 90},
            "windows": WINDOWS,
        },
        "output_contract": {
            "fields": {"case_id": "string", "status": "string",
                       "changes": "array", "evidence": "array",
                       "uncertainty": "object"},
            "required": ["case_id", "status", "changes"],
            "additionalProperties": False,
        },
    }
    preprint = {
        "_key": "P-preprint", "arxiv": "arXiv:2601.70001v1",
        "title": "Synthetic placental MRI radiomics for preterm birth",
        "authors": [{"family": "Gallo", "given": "S."}, {"family": "Huang", "given": "Y."}],
        "published_at": "2026-03-04T00:00:00Z", "indexed_at": "2026-03-04T05:00:00Z",
        "type": "preprint", "venue": "Synthetic Preprint Archive",
    }
    w1_crossref = {
        "source": "crossref", "status": "ok",
        "window_start": WINDOWS[0]["start"], "window_end": WINDOWS[0]["end"],
        "imported_at": "2026-03-09T00:20:00Z",
        "message": {"items": [
            {"DOI": "10.9901/synth.2026.0001",
             "title": ["Synthetic umbilical Doppler indices for preterm birth"],
             "author": [{"family": "Adler", "given": "M."}, {"family": "Boone", "given": "K."}],
             "published-online": {"date-parts": [[2026, 3, 3]]},
             "container-title": ["Synthetic Ultrasound Practice"],
             "type": "journal-article", "indexed_at": "2026-03-03T08:00:00Z"},
            {"DOI": "10.9901/synth.2026.0099",
             "title": ["Synthetic maternal serum proteomics for preterm birth"],
             "author": [{"family": "Castellanos", "given": "R."}],
             "published-print": {"date-parts": [[2025, 6, 1]]},
             "container-title": ["Synthetic Obstetrics Reports"],
             "type": "journal-article", "indexed_at": "2026-03-05T09:00:00Z"},
            {"DOI": "10.9901/synth.2026.0002",
             "title": ["Synthetic amniotic fluid metabolomics in preterm labour"],
             "author": [{"family": "Fontaine", "given": "C."}],
             "published-online": {"date-parts": [[2026, 3, 9]]},
             "container-title": ["Synthetic Metabolomics Letters"],
             "type": "journal-article", "indexed_at": "2026-03-09T00:00:00Z"},
        ]},
    }
    w2_crossref = {
        "source": "crossref", "status": "ok",
        "window_start": WINDOWS[1]["start"], "window_end": WINDOWS[1]["end"],
        "imported_at": "2026-03-16T00:20:00Z",
        "message": {"items": [
            {"DOI": "10.9901/synth.2026.0003",
             "title": ["Synthetic placental MRI radiomics for preterm birth"],
             "author": [{"family": "Gallo", "given": "S."}, {"family": "Huang", "given": "Y."}],
             "published-online": {"date-parts": [[2026, 3, 11]]},
             "container-title": ["Synthetic Journal of Perinatal Imaging"],
             "type": "journal-article", "indexed_at": "2026-03-11T07:30:00Z"},
            {"DOI": "10.9901/synth.2026.0001.c1",
             "title": ["Correction to: Synthetic umbilical Doppler indices for preterm birth"],
             "author": [{"family": "Adler", "given": "M."}],
             "published-online": {"date-parts": [[2026, 3, 12]]},
             "container-title": ["Synthetic Ultrasound Practice"],
             "type": "correction",
             "update-to": [{"DOI": "10.9901/synth.2026.0001", "type": "correction"}],
             "indexed_at": "2026-03-12T10:00:00Z"},
            {"DOI": "10.9901/synth.2026.0002",
             "title": ["Synthetic amniotic fluid metabolomics in preterm labour"],
             "author": [{"family": "Fontaine", "given": "C."}],
             "published-online": {"date-parts": [[2026, 3, 9]]},
             "container-title": ["Synthetic Metabolomics Letters"],
             "type": "journal-article", "indexed_at": "2026-03-09T00:00:00Z"},
        ]},
    }
    w3_failed = {
        "source": "crossref", "status": "failed",
        "error": "rate_limited: HTTP 429 retained response, no rows returned",
        "window_start": WINDOWS[2]["start"], "window_end": WINDOWS[2]["end"],
        "imported_at": "2026-03-23T00:20:00Z", "records": [],
    }
    w4_retry = {
        "source": "crossref", "status": "ok",
        "window_start": WINDOWS[3]["start"], "window_end": WINDOWS[3]["end"],
        "imported_at": "2026-03-30T00:20:00Z",
        "retry_of": {"start": WINDOWS[2]["start"], "end": WINDOWS[2]["end"]},
        "message": {"items": [
            {"DOI": "10.9901/synth.2026.0004",
             "title": ["Synthetic placental perfusion mapping with spin labelling"],
             "author": [{"family": "Jansen", "given": "A."}],
             "published-online": {"date-parts": [[2026, 3, 18]]},
             "container-title": ["Synthetic Journal of Perinatal Imaging"],
             "type": "journal-article", "indexed_at": "2026-03-18T03:00:00Z"},
            {"DOI": "10.9901/synth.2026.0001.r1",
             "title": ["Retraction Note: Synthetic umbilical Doppler indices for preterm birth"],
             "author": [{"family": "Adler", "given": "M."}],
             "published-online": {"date-parts": [[2026, 3, 25]]},
             "container-title": ["Synthetic Ultrasound Practice"],
             "type": "retraction",
             "update-to": [{"DOI": "10.9901/synth.2026.0001", "type": "retraction"}],
             "indexed_at": "2026-03-25T10:00:00Z"},
        ]},
    }
    materials = {
        "materials/w1/arxiv.json": [preprint],
        "materials/w1/crossref.json": w1_crossref,
        "materials/w2/crossref.json": w2_crossref,
        "materials/w3/crossref_failed.json": w3_failed,
        "materials/w4/crossref.json": w4_retry,
    }
    return case, materials


# ---------------------------------------------------------------------------
# 1. Shipped synthetic example (no generated material)
# ---------------------------------------------------------------------------

def test_example(root):
    work, out = workspace(root, "example")
    proc = run_tracker(EXAMPLE, work, out, run_at="2026-05-18T01:00:00Z")
    check("E01", "packaged example exits 0", proc.returncode == 0,
          proc.stderr[-600:] or proc.stdout[-600:])
    if proc.returncode != 0:
        return
    result = load_json(os.path.join(out, "result.json"))
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    check("E02", "packaged example yields three real changes",
          len(result["changes"]) == 3
          and len([e for e in events if e["event_type"] != "no_change"]) == 3,
          [e["event_type"] for e in events])
    check("E03", "preprint then its journal version is one work family",
          len({e["work_uid"] for e in events if e["event_type"] != "no_change"}) == 2
          and any(e["event_type"] == "preprint_to_published" for e in events),
          [(e["event_type"], e["work_uid"]) for e in events])
    published = [e for e in events if e["event_type"] == "preprint_to_published"]
    check("E04", "the chain shows preprint then published",
          published
          and [n["stage"] for n in published[0]["version_chain"]["nodes"]]
          == ["preprint", "published"], published)
    check("E05", "case_id is echoed exactly and the strict contract holds",
          result["case_id"] == "synthetic-two-window-example-001"
          and set(result) == {"case_id", "status", "changes", "evidence",
                              "uncertainty"}, sorted(result))
    # validate + replay through the real CLI
    val = run_command(["validate", "--result", os.path.join(out, "result.json"),
                       "--input-dir", EXAMPLE])
    validation = json.loads(val.stdout)
    check("E06", "validate reports the strict contract valid",
          validation["valid"] is True and not validation["errors"], validation)
    rep = run_command(["replay", "--out-dir", out])
    replay = json.loads(rep.stdout)
    check("E07", "frozen-window replay reproduces every id",
          replay["ok"] is True and replay["replayable"] is True
          and not replay["differences"], replay)
    # a second run is a no-op and delivers nothing again
    before = load_json(os.path.join(out, "subscription_state.json"))
    again = run_tracker(EXAMPLE, work, out, run_at="2026-05-18T01:00:00Z")
    after = load_json(os.path.join(out, "subscription_state.json"))
    check("E08", "re-running the same windows is an idempotent no-op",
          again.returncode == 0
          and before["deliveries"] == after["deliveries"], after.get("deliveries"))


# ---------------------------------------------------------------------------
# 2. Rich multi-window scenario (generated inline)
# ---------------------------------------------------------------------------

def test_rich(root):
    case, materials = rich_case()
    case_dir = os.path.join(root, "rich", "case")
    write_case(case_dir, case, materials)
    work, out = workspace(root, "rich")
    proc = run_tracker(case_dir, work, out)
    check("M01", "rich multi-window run exits 0", proc.returncode == 0,
          proc.stderr[-800:] or proc.stdout[-800:])
    if proc.returncode != 0:
        return
    events = read_jsonl(os.path.join(out, "change_events.jsonl"))
    kinds = events_by_type(events)
    result = load_json(os.path.join(out, "result.json"))
    checkpoints = load_json(os.path.join(out, "source_checkpoints.json"))
    state = load_json(os.path.join(out, "subscription_state.json"))
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl"))

    check("M02", "new works are detected in the first window",
          len(kinds.get("new_work", [])) >= 2, sorted(kinds))
    check("M03", "a preprint and its journal version stay one work",
          any(e["event_type"] == "preprint_to_published" for e in events)
          and work_uid_for(events, "2601.70001")
          == work_uid_for(events, "10.9901/synth.2026.0003"),
          [(e["event_type"], e["work_uid"]) for e in events])
    check("M04", "a correction joins its article as a related node",
          kinds.get("correction")
          and any(n["stage"] == "correction"
                  for n in kinds["correction"][0]["version_chain"]["nodes"]), None)
    check("M05", "a retraction is reported as a retraction change",
          kinds.get("retraction")
          and kinds["retraction"][0]["work_status"] == "retracted", None)
    check("M06", "an old paper indexed today is a backfill, not new publication",
          kinds.get("late_index_backfill")
          and kinds["late_index_backfill"][0]["newly_published_claim"] is False,
          kinds.get("late_index_backfill"))
    checkpoint_rows = [cp for rows in (checkpoints.get("sources") or {}).values()
                       for cp in rows]
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    completeness = (substantive.get("uncertainty") or {}).get("completeness") or {}
    check("M07", "the failed source is explicit in the gap list, and the run "
                 "status stays complete",
          result["status"] == "complete"
          and any(cp.get("status") in ("failed", "partial")
                  for cp in checkpoint_rows)
          and completeness.get("level") == "complete_with_gaps"
          and any("failed" in gap for gap in completeness.get("gaps") or []),
          {"status": result["status"], "completeness": completeness})
    check("M08", "the explicit retry is labelled and clears the matching debt",
          kinds.get("retry_backfill")
          and not state.get("pending_backfill"), state.get("pending_backfill"))
    check("M09", "a record indexed exactly at a window end belongs to the later window",
          any(e["event_type"] == "new_work"
              and e["identity"].get("doi") == "10.9901/synth.2026.0002"
              and e["window_id"] == "w_20260309T000000Z_20260316T000000Z"
              for e in events)
          and not any(e["identity"].get("doi") == "10.9901/synth.2026.0002"
                      and e["window_id"] == "w_20260302T000000Z_20260309T000000Z"
                      for e in events),
          [(e["event_type"], e["window_id"]) for e in events])
    check("M10", "every emitted event resolves to at least one ledger row",
          all(e.get("ledger_row_ids") for e in events
              if e["event_type"] != "no_change")
          and len(rows) > 0, None)
    check("M11", "the strict contract still validates after the rich run",
          run_command(["validate", "--result", os.path.join(out, "result.json"),
                       "--input-dir", case_dir]).returncode == 0, None)

    # -- content-completeness additions (attempt 3) -------------------------
    plans = load_json(os.path.join(out, "query_plans.json"))
    plan_ids = {plan["plan_id"] for plan in plans.get("plans") or []}
    record_rows = [r for r in rows if r.get("material")]
    check("M12", "every record evidence row points at a resolvable query plan",
          record_rows and all(r.get("query_plan_id") in plan_ids
                              for r in record_rows),
          [(r.get("query_plan_id"), r.get("ledger_row_id"))
           for r in record_rows if r.get("query_plan_id") not in plan_ids])
    check("M13", "every record evidence row carries a declared relevance basis",
          record_rows and all(isinstance(r.get("relevance"), dict)
                              and "matched_terms" in r["relevance"]
                              and r["relevance"].get("basis")
                              for r in record_rows), None)
    authored = [e for e in events
                if e["event_type"] != "no_change"
                and e.get("identity", {}).get("authors")]
    families = {a.get("family") for e in authored
                for a in e["identity"]["authors"]}
    check("M14", "emitted changes carry the supplied author metadata",
          {"Gallo", "Huang"} <= families, sorted(families))
    candidates_path = os.path.join(out, "candidates.json")
    candidates = load_json(candidates_path) if os.path.exists(candidates_path) else {}
    cand_rows = candidates.get("candidates") or []
    check("M15", "candidates.json lists every supplied record with a disposition "
                 "and a per-window rank",
          len(cand_rows) == len(record_rows)
          and all(c.get("disposition") and c.get("rank") for c in cand_rows),
          {"candidates": len(cand_rows), "record_rows": len(record_rows)})
    omissions = (substantive.get("uncertainty") or {}).get("omissions") or {}
    totals = omissions.get("totals") or {}
    not_reported = [item for window in omissions.get("windows") or []
                    for item in window.get("not_reported_items") or []]
    check("M16", "omission notes account for every supplied row and name the "
                 "re-supplied out-of-window record",
          totals.get("supplied_records") == len(record_rows)
          and totals.get("reported_changes") == len(
              [e for e in events if e["event_type"] != "no_change"])
          and any("amniotic fluid" in (item.get("title") or "")
                  and item.get("disposition") == "not_delivered"
                  for item in not_reported),
          {"totals": totals, "not_reported": len(not_reported)})
    digest_text = open(os.path.join(out, "alert_digest.md"), encoding="utf-8").read()
    check("M17", "the human digest renders the author line",
          "- authors: Gallo S., Huang Y." in digest_text, None)
    check("M18", "the additions do not change the run status (still complete)",
          result["status"] == "complete", result["status"])


# ---------------------------------------------------------------------------
# 3. Determinism and two-phase rerun
# ---------------------------------------------------------------------------

def test_determinism(root):
    case, materials = rich_case()
    case_dir = os.path.join(root, "determinism", "case")
    write_case(case_dir, case, materials)
    outs = []
    for index in (1, 2):
        work, out = workspace(root, "determinism/run%d" % index)
        proc = run_tracker(case_dir, work, out)
        if not check("D0%d" % index, "determinism run %d exits 0" % index,
                     proc.returncode == 0, proc.stderr[-400:]):
            return
        outs.append(out)
    for name in ("result.json", "change_events.jsonl", "windows.json",
                 "evidence_ledger.jsonl", "candidates.json", "diffs.json",
                 "dedup_report.json", "normalization_report.json",
                 "coverage_matrix.json", "notices.json"):
        left = hashlib.sha256(open(os.path.join(outs[0], name), "rb").read()).hexdigest()
        right = hashlib.sha256(open(os.path.join(outs[1], name), "rb").read()).hexdigest()
        check("D10-" + name, "%s is byte-identical across runs" % name,
              left == right, (left, right))


# ---------------------------------------------------------------------------
# 4. Fallback window and pause/resume lifecycle
# ---------------------------------------------------------------------------

def test_fallback_and_lifecycle(root):
    case = {
        "case_id": "synthetic-fallback-001",
        "subscription": {"topic": "synthetic fallback", "requested_sources": ["crossref"]},
        "output_contract": {"fields": {"case_id": "string", "status": "string"},
                            "required": ["case_id", "status"]},
    }
    materials = {"materials/crossref.json": {
        "source": "crossref", "status": "ok",
        "message": {"items": [
            {"DOI": "10.9901/synth.2026.1001", "title": ["Synthetic fallback paper"],
             "published-online": {"date-parts": [[2026, 4, 1]]},
             "indexed_at": "2026-04-01T00:00:00Z"}]}}}
    case_dir = os.path.join(root, "fallback", "case")
    write_case(case_dir, case, materials)
    work, out = workspace(root, "fallback")
    proc = run_tracker(case_dir, work, out)
    check("F01", "run without declared windows exits 0", proc.returncode == 0,
          proc.stderr[-500:] or proc.stdout[-500:])
    windows = load_json(os.path.join(out, "windows.json"))
    check("F02", "a derived window is labelled, not presented as a cadence",
          windows.get("windows", [{}])[0].get("basis", "").find("derived") >= 0
          or "derived" in json.dumps(windows), windows.get("windows"))
    status = run_command(["status", "--work-dir", work])
    check("F03", "status reports the committed watermark",
          status.returncode == 0 and "watermark" in status.stdout.lower(),
          status.stdout[:200])
    pause = run_command(["pause", "--work-dir", work, "--reason", "test pause"])
    resume = run_command(["resume", "--work-dir", work])
    check("F04", "pause and resume are audited lifecycle actions",
          pause.returncode == 0 and resume.returncode == 0, None)


# ---------------------------------------------------------------------------
# 5. Normalization units
# ---------------------------------------------------------------------------

def test_normalize_units():
    variants = ["10.1000/ABC.123", "https://doi.org/10.1000/abc.123",
                "http://dx.doi.org/10.1000/abc.123", "doi:10.1000/abc.123",
                "  <10.1000/abc.123.>  "]
    normalized = {normalize.normalize_doi(v)["value"] for v in variants}
    check("N01", "DOI variants normalize to one value",
          normalized == {"10.1000/abc.123"}, normalized)
    check("N02", "a malformed DOI is rejected, not truncated",
          normalize.normalize_doi("10.1000")["rule"] == "doi:shape_rejected", None)
    check("N03", "an unknown marker is not an identifier",
          normalize.normalize_doi("N/A")["rule"] == "doi:unknown_marker_rejected", None)
    check("N04", "an arXiv data DOI is not a journal DOI",
          normalize.normalize_doi("10.48550/arXiv.2601.99001")["rule"]
          == "doi:arxiv_data_doi_not_a_journal_doi", None)
    check("N05", "arXiv version is kept separate from the base id",
          normalize.normalize_arxiv("arXiv:2601.99001v3")["value"]
          == {"id": "2601.99001", "base": "2601.99001", "version": 3}, None)
    check("N06", "old-style arXiv ids are supported",
          normalize.normalize_arxiv("hep-th/9901001v2")["value"]["base"]
          == "hep-th/9901001", None)
    check("N07", "arXiv URLs normalize",
          normalize.normalize_arxiv("https://arxiv.org/pdf/2601.99001v1.pdf")
          ["value"]["base"] == "2601.99001", None)
    check("N08", "PMID and PMCID normalize",
          normalize.normalize_pmid("PMID: 12345678")["value"] == "12345678"
          and normalize.normalize_pmcid(
              "https://ncbi.nlm.nih.gov/pmc/articles/PMC7654321/")["value"]
          == "PMC7654321", None)
    check("N09", "a non-numeric PMID is rejected",
          normalize.normalize_pmid("abc")["ok"] is False, None)
    offset = normalize.parse_instant("2026-01-12T08:30:00+08:00")
    check("N10", "an offset instant converts to UTC",
          offset[0] == _dt.datetime(2026, 1, 12, 0, 30, tzinfo=UTC)
          and offset[1] == "second", offset)
    check("N11", "a month-only date is anchored and marked coarse",
          normalize.parse_instant("2025-10")[0]
          == _dt.datetime(2025, 10, 1, tzinfo=UTC)
          and normalize.parse_instant("2025-10")[1] == "month", None)
    parts = normalize.parse_instant({"date-parts": [[2026, 1, 6]]})
    check("N12", "Crossref date-parts parse with day precision",
          parts[0] == _dt.datetime(2026, 1, 6, tzinfo=UTC) and parts[1] == "day", parts)
    check("N13", "an unknown marker never becomes a date",
          normalize.parse_instant("N/A")[0] is None, None)
    start = _dt.datetime(2026, 1, 5, tzinfo=UTC)
    end = _dt.datetime(2026, 1, 12, tzinfo=UTC)
    check("N14", "window membership is half-open at both ends",
          normalize.in_window(start, start, end) is True
          and normalize.in_window(end, start, end) is False, None)
    check("N15", "title keys ignore punctuation, case and version suffixes",
          normalize.title_key("Deep Learning: A Study (v2)")
          == normalize.title_key("deep   learning — a study"), None)
    check("N16", "version ranking orders preprint < published < correction < retraction",
          normalize.version_rank("preprint_v1")
          < normalize.version_rank("published")
          < normalize.version_rank("correction")
          < normalize.version_rank("retraction"), None)
    check("N17", "a retraction title prefix is recognised",
          normalize.classify_publication([], "Retraction Note: T", "J", "10.1/x",
                                         None)[0] == "retraction", None)


# ---------------------------------------------------------------------------
# 6. Identity units
# ---------------------------------------------------------------------------

def fake_record(record_id, doi=None, title="A synthetic work", authors=("lee",),
                year=2026, venue="Synthetic Journal", ptype="published",
                label="published"):
    return {
        "record_id": record_id, "malformed": False, "source_id": "crossref",
        "window_id": "w_test", "doi": doi, "arxiv": None, "arxiv_base": None,
        "arxiv_version": None, "pmid": None, "pmcid": None, "title": title,
        "title_key": normalize.title_key(title),
        "title_tokens": sorted(normalize.token_set(title)),
        "authors": list(authors), "author_keys": list(authors), "year": year,
        "venue": venue, "publication_type": ptype, "version_label": label,
        "relations": [],
        "published_at": _dt.datetime(year, 1, 1, tzinfo=UTC),
        "published_precision": "day",
        "indexed_at": _dt.datetime(year, 1, 2, tzinfo=UTC),
        "indexed_basis": "record:indexed_at",
        "raw_content_sha256": "hash-" + record_id,
        "material": {"relpath": "m.json", "locator": "m.json#L1", "sha256": "abc"},
    }


def test_identity_units():
    clusters, pairs = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x"), fake_record("r0002", doi="10.1000/x")],
        {}, {"fuzzy_title_threshold": 0.92})
    check("I01", "a shared DOI merges automatically",
          len(clusters) == 1 and pairs and pairs[0]["decision"] == "auto_merge", pairs)
    clusters, pairs = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x"), fake_record("r0002", doi="10.1000/y")],
        {}, {"fuzzy_title_threshold": 0.92})
    check("I02", "conflicting DOIs on an identical title never auto-merge",
          len(clusters) == 2 and all(p["decision"] == "manual_review" for p in pairs)
          and all(c["requires_review"] for c in clusters), pairs)
    clusters, pairs = identity.cluster_window(
        [fake_record("r0001", title="Shared synthetic title", authors=("lee",)),
         fake_record("r0002", title="Shared synthetic title", authors=("park",))],
        {}, {"fuzzy_title_threshold": 0.92})
    check("I03", "an identical title without author support is review, not a merge",
          len(clusters) == 2 and pairs[0]["decision"] == "manual_review", pairs)
    long_left = " ".join("token%02d" % i for i in range(13))
    long_right = " ".join("token%02d" % i for i in range(12)) + " token99"
    clusters, pairs = identity.cluster_window(
        [fake_record("r0001", title=long_left, authors=("lee",)),
         fake_record("r0002", title=long_right, authors=("park",))],
        {}, {"fuzzy_title_threshold": 0.92})
    check("I04", "near-title similarity alone never auto-merges",
          len(clusters) == 2
          and not any(p["decision"] == "auto_merge" for p in pairs), pairs)
    article = fake_record("r0001", doi="10.1000/x")
    notice = fake_record("r0002", doi="10.1000/x.c1",
                         title="Correction to: A synthetic work",
                         ptype="correction", label="correction")
    notice["relations"] = [{"target_doi": "10.1000/x", "kind": "declared_relation"}]
    clusters, pairs = identity.cluster_window([article, notice], {},
                                              {"fuzzy_title_threshold": 0.92})
    check("I05", "a correction joins its article as a related node",
          len(clusters) == 1
          and any(p["rule"] == "declared_relation_target" for p in pairs), pairs)
    chain = identity.build_chain(clusters[0])
    check("I06", "the chain places correction after the article",
          [n["stage"] for n in chain["nodes"]] == ["published", "correction"]
          and identity.work_status(chain) == "corrected",
          ([n["stage"] for n in chain["nodes"]], identity.work_status(chain)))
    prior_work = {"w_existing": {"strong_keys": ["doi:10.1000/x"], "title_keys": [],
                                 "author_keys": [], "first_window": "w_1",
                                 "node_fingerprints": [], "nodes": [],
                                 "status": "preprint_only"}}
    clusters, _ = identity.cluster_window(
        [fake_record("r0001", doi="10.1000/x")], prior_work,
        {"fuzzy_title_threshold": 0.92})
    check("I07", "a later DOI keeps the existing work uid",
          clusters[0]["work_uid"] == "w_existing"
          and clusters[0]["identity_origin"] == "matched_existing_work", clusters[0])
    preprint = fake_record("r0001", doi="10.1101/2026.01.01.123456",
                           ptype="preprint", label="preprint_v1")
    journal = fake_record("r0002", doi="10.1000/journal.1",
                          ptype="published", label="published")
    clusters, pairs = identity.cluster_window(
        [preprint, journal], {}, {"fuzzy_title_threshold": 0.92})
    check("I08", "distinct preprint and journal DOI can form one version family",
          len(clusters) == 1 and not clusters[0]["conflicts"]
          and any(p["decision"] == "auto_merge" for p in pairs), pairs)
    fresh = fake_record("r0001", doi="10.1000/future.normal")
    clusters, _ = identity.cluster_window([fresh], {}, {"fuzzy_title_threshold": 0.92})
    window = {"window_id": "w_test", "start": _dt.datetime(2026, 1, 1, tzinfo=UTC),
              "end": _dt.datetime(2026, 1, 8, tzinfo=UTC),
              "start_iso": "2026-01-01T00:00:00Z",
              "end_iso": "2026-01-08T00:00:00Z"}
    events, _ = engine.derive_events(
        clusters, {"works": {}, "pending_backfill": [{"source_id": "crossref"}]},
        window, engine.normalize_policy({}), [], ["crossref"],
        {"sources": ["crossref"], "records": 1})
    check("I09", "a future normal row is not mislabeled as retry backfill",
          events[0]["event_type"] == "new_work" and events[0]["retry_sources"] == [],
          events[0]["event_type"])


# ---------------------------------------------------------------------------
# 7. Contract adaptation units
# ---------------------------------------------------------------------------

def test_contract_units():
    schema = {"type": "object", "additionalProperties": False,
              "properties": {"case_id": {"type": "string"},
                             "status": {"type": "string",
                                        "enum": ["complete", "partial"]},
                             "changes": {"type": "array"},
                             "notes": {"type": ["array", "null"],
                                       "items": {"type": "string"}}},
              "required": ["case_id", "status", "changes"]}
    substantive = {"case_id": "c-1", "status": "complete", "changes": [{"a": 1}],
                   "uncertainty": {"x": 1}}
    report, result = contract.build_mapping(schema, substantive, {})
    check("K01", "a JSON-Schema contract maps the known semantics",
          result["case_id"] == "c-1" and result["status"] == "complete"
          and isinstance(result["changes"], list) and set(result) == {
              "case_id", "status", "changes", "notes"}, sorted(result))
    check("K02", "an unmappable nullable field is null, not invented",
          result["notes"] is None, result)
    validation = contract.validate_result(result, schema, "c-1")
    check("K03", "validation accepts the mapped result",
          validation["valid"] is True, validation)
    strict = dict(schema)
    strict["required"] = ["case_id", "status", "changes", "notes"]
    strict["properties"] = dict(schema["properties"])
    strict["properties"]["notes"] = {"type": "array"}
    strict["additionalProperties"] = False
    report2, result2 = contract.build_mapping(strict, substantive, {})
    check("K04", "an unmappable required field is reported, not fabricated, "
                 "and does not downgrade the mapping",
          report2["status"] == "mapped_with_notes"
          and report2.get("downgrades_status") is False
          and any(p["kind"] == "unmapped_required_field"
                  for p in report2["problems"]), report2["problems"])
    check("K05", "strict additionalProperties drops undeclared keys",
          "result" not in result2 or "result" in strict["properties"],
          sorted(result2))
    chosen, note = contract.choose_status("complete",
                                          {"fields": {"status": {"enum": ["ok"]}}})
    check("K06", "a status outside the enum is mapped to a legal synonym",
          chosen == "ok" and note is not None, (chosen, note))
    extra = contract.validate_result({"case_id": "c-1", "status": "complete",
                                      "changes": [], "extra": 1}, schema, "c-1")
    check("K07", "extra keys are a validation warning, not a hard failure",
          extra["valid"] is True and bool(extra["warnings"]), extra)
    unsupported = contract.parse_contract({"properties": {"a": {"$ref": "#/x"}}})
    check("K08", "unsupported schema composition is detected and reported",
          any("$ref" in p for p in unsupported["unsupported_keywords"]), unsupported)
    aliased = {"fields": {"caseId": "string", "run_status": "string"},
               "required": ["caseId"]}
    _rep, res = contract.build_mapping(
        aliased, {"case_id": "c-9", "status": "complete"}, {})
    check("K09", "exact alias names such as caseId are preserved",
          res.get("caseId") == "c-9", res)


# ---------------------------------------------------------------------------
# 8. Static guarantees
# ---------------------------------------------------------------------------

def test_static_guarantees():
    forbidden = ("import requests", "import urllib", "import socket",
                 "urllib.request", "http.client", "import boto3")
    offenders = []
    for name in sorted(os.listdir(SCRIPTS)):
        if not name.endswith(".py"):
            continue
        text = open(os.path.join(SCRIPTS, name), encoding="utf-8").read()
        for token in forbidden:
            if token in text:
                offenders.append((name, token))
    check("S01", "no network client is imported anywhere in scripts/",
          not offenders, offenders)
    cache = []
    for dirpath, dirnames, filenames in os.walk(PKG):
        for d in dirnames:
            if d == "__pycache__":
                cache.append(os.path.join(dirpath, d))
        for f in filenames:
            if f.endswith((".pyc", ".pyo")):
                cache.append(os.path.join(dirpath, f))
    check("S02", "the package tree contains no bytecode or cache artifacts",
          not cache, cache)
    frontmatter = open(os.path.join(PKG, "SKILL.md"), encoding="utf-8").read()
    check("S03", "SKILL.md starts with valid name/description frontmatter",
          frontmatter.startswith("---\nname: literature-update-tracker\n")
          and "\ndescription:" in frontmatter.split("---")[1], None)
    check("S04", "no disallowed archive/hash manifest ships in outputs",
          not any(f.lower().endswith(".sha256")
                  for dirpath, _d, files in os.walk(PKG) for f in files), None)


# ---------------------------------------------------------------------------
# 9. Pruned-gate policy (a note is not a downgrade)
# ---------------------------------------------------------------------------

def test_pruned_gates(root):
    """The pruned variant must never trade a produced answer for a status."""
    base = {
        "case_id": "synthetic-pruned-001",
        "subscription": {
            "subscription_id": "sub_pruned",
            "topic": "synthetic pruned gate case",
            "requested_sources": ["crossref"],
            "windows": [{"start": "2026-03-02T00:00:00Z",
                         "end": "2026-03-09T00:00:00Z"}],
        },
    }
    material = {"materials/w1.json": {
        "source": "crossref", "status": "ok",
        "window_start": "2026-03-02T00:00:00Z",
        "window_end": "2026-03-09T00:00:00Z",
        "message": {"items": [
            {"DOI": "10.9901/pruned.0001",
             "title": ["Synthetic pruned-gate paper on preterm birth"],
             "author": [{"family": "Pruned", "given": "P."}],
             "published-online": {"date-parts": [[2026, 3, 3]]},
             "indexed_at": "2026-03-03T08:00:00Z"}]}}}

    # G01/G02: a strict contract that never declares case_id must not suppress it
    strict = json.loads(json.dumps(base))
    strict["output_contract"] = {
        "type": "object", "additionalProperties": False,
        "properties": {"findings": {"type": "array"},
                       "run_status": {"type": "string"}},
        "required": ["findings"]}
    case_dir = os.path.join(root, "pruned", "strict", "case")
    write_case(case_dir, strict, material)
    work, out = workspace(root, "pruned/strict")
    proc = run_tracker(case_dir, work, out)
    result = load_json(os.path.join(out, "result.json"))
    validation = load_json(os.path.join(out, "validation_report.json"))
    mapping = load_json(os.path.join(out, "contract_mapping.json"))
    check("G01", "the runtime-required case_id is emitted even under a strict "
                 "contract that does not declare it",
          result.get("case_id") == "synthetic-pruned-001"
          and "case_id" in (mapping.get("runtime_required_keys") or []), result)
    check("G02", "that result exits 0 and validates",
          proc.returncode == 0 and validation["valid"] is True, validation)

    # G03: a contract with unsupported schema composition is a note, not a
    # partial status and not an invalid result.
    ref_case = json.loads(json.dumps(base))
    ref_case["case_id"] = "synthetic-pruned-ref"
    ref_case["output_contract"] = {
        "type": "object",
        "properties": {"case_id": {"type": "string"},
                       "status": {"$ref": "#/definitions/s"},
                       "changes": {"type": "array"}},
        "definitions": {"s": {"oneOf": [{"type": "string"}, {"type": "null"}]}}}
    case_dir = os.path.join(root, "pruned", "ref", "case")
    write_case(case_dir, ref_case, material)
    work, out = workspace(root, "pruned/ref")
    proc = run_tracker(case_dir, work, out)
    result = load_json(os.path.join(out, "result.json"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    validation = load_json(os.path.join(out, "validation_report.json"))
    check("G03", "an unsupported schema keyword is reported, not downgraded",
          proc.returncode == 0 and result["status"] == "complete"
          and validation["valid"] is True
          and any("$ref" in w for w in validation["warnings"]),
          {"status": result.get("status"), "validation": validation})
    check("G04", "the mapping note is visible in uncertainty while the status "
                 "stays complete",
          substantive["status"] == "complete"
          and substantive["uncertainty"].get("contract_problems")
          and substantive["uncertainty"]["completeness"]["level"]
          == "complete_with_gaps", substantive["uncertainty"].get("completeness"))

    # G05: an unmappable required field stays null and the run still completes.
    unmapped = json.loads(json.dumps(base))
    unmapped["case_id"] = "synthetic-pruned-unmapped"
    unmapped["output_contract"] = {
        "fields": {"case_id": "string", "status": "string",
                   "changes": "array", "method_justification": "string"},
        "required": ["case_id", "status", "changes", "method_justification"],
        "additionalProperties": False}
    case_dir = os.path.join(root, "pruned", "unmapped", "case")
    write_case(case_dir, unmapped, material)
    work, out = workspace(root, "pruned/unmapped")
    proc = run_tracker(case_dir, work, out)
    result = load_json(os.path.join(out, "result.json"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    check("G05", "an unmappable required field is left null, reported, and does "
                 "not fail the run",
          proc.returncode == 0 and result.get("method_justification") is None
          and result["status"] == "complete"
          and substantive["uncertainty"].get("contract_problems"), result)

    # G06: with no contract at all, exactly the five declared fields are emitted.
    plain = json.loads(json.dumps(base))
    plain["case_id"] = "synthetic-pruned-plain"
    case_dir = os.path.join(root, "pruned", "plain", "case")
    write_case(case_dir, plain, material)
    work, out = workspace(root, "pruned/plain")
    run_tracker(case_dir, work, out)
    result = load_json(os.path.join(out, "result.json"))
    check("G06", "a case without a contract emits only case_id, status, result, "
                 "evidence and uncertainty",
          set(result) == {"case_id", "status", "result", "evidence",
                          "uncertainty"}, sorted(result))

    # G07: the honest gap list is always present in the substantive result.
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    completeness = substantive["uncertainty"].get("completeness") or {}
    check("G07", "uncertainty always carries a completeness statement",
          completeness.get("level") in ("complete", "complete_with_gaps")
          and isinstance(completeness.get("gaps"), list), completeness)

    # G08: the pause path still reports skipped (a real lifecycle state, not a
    # downgraded answer).
    run_command(["pause", "--work-dir", work, "--reason", "pruned gate check"])
    paused = run_tracker(case_dir, work, out)
    paused_result = load_json(os.path.join(out, "result.json"))
    check("G08", "a paused subscription is still skipped, not complete",
          paused.returncode == 0 and paused_result["status"] == "skipped",
          paused_result.get("status"))


# ---------------------------------------------------------------------------
# 5. Content accounting: dedup, normalization, coverage, diffs, notices, CLI
# ---------------------------------------------------------------------------

ACCOUNTING_WINDOWS = [
    {"start": "2026-06-01T00:00:00Z", "end": "2026-06-08T00:00:00Z"},
    {"start": "2026-06-08T00:00:00Z", "end": "2026-06-15T00:00:00Z"},
    # a deliberate two-day gap before the third window
    {"start": "2026-06-17T00:00:00Z", "end": "2026-06-24T00:00:00Z"},
]


def accounting_case():
    case = {
        "_synthetic": True,
        "case_id": "synthetic-accounting-001",
        "research_question": "Which synthetic studies track placental MRI markers?",
        "subscription": {
            "subscription_id": "sub_synth_accounting",
            "topic": "Synthetic placental MRI tracking",
            "terms": ["placental MRI", "preterm birth"],
            "requested_sources": ["arxiv", "crossref", "europe_pmc"],
            "policy": {"min_severity": "normal", "lookback_hours": 24,
                       "late_index_threshold_days": 90},
            "display_timezone": "UTC",
            "windows": ACCOUNTING_WINDOWS,
        },
        "output_contract": {
            "fields": {"case_id": "string", "status": "string",
                       "changes": "array", "evidence": "array",
                       "uncertainty": "object"},
            "required": ["case_id", "status", "changes"],
            "additionalProperties": False,
        },
    }
    materials = {
        "materials/w1/crossref.json": {
            "source": "crossref", "status": "ok",
            "window_start": ACCOUNTING_WINDOWS[0]["start"],
            "window_end": ACCOUNTING_WINDOWS[0]["end"],
            "imported_at": "2026-06-08T00:20:00Z",
            "message": {"items": [
                {"DOI": "10.9910/acct.2026.0001",
                 "title": ["Placental MRI perfusion in preterm birth cohorts"],
                 "author": [{"family": "Ito", "given": "K."}],
                 "published-online": {"date-parts": [[2026, 6, 3]]},
                 "container-title": ["Synthetic Perinatal Imaging"],
                 "type": "journal-article", "indexed_at": "2026-06-04T01:00:00Z"},
                {"DOI": "10.9910/acct.2026.0002",
                 "title": ["Umbilical artery Doppler in preterm labour"],
                 "published-online": {"date-parts": [[2026, 6, 4]]},
                 "container-title": ["Synthetic Ultrasound"],
                 "type": "journal-article", "indexed_at": "2026-06-04T02:00:00Z"},
            ]},
        },
        "materials/w1/europe_pmc.json": {
            "source": "europe_pmc", "status": "ok",
            "window_start": ACCOUNTING_WINDOWS[0]["start"],
            "window_end": ACCOUNTING_WINDOWS[0]["end"],
            "imported_at": "2026-06-08T00:25:00Z",
            "resultList": {"result": [
                {"doi": "10.9910/ACCT.2026.0001",
                 "title": "Placental MRI perfusion in preterm birth cohorts",
                 "authorString": "Ito K.",
                 "journalTitle": "Synthetic Perinatal Imaging",
                 "firstPublicationDate": "2026-06-03",
                 "pmid": "99100001",
                 "pubType": "journal article",
                 "indexed_at": "2026-06-04T01:00:00Z"},
            ]},
        },
        "materials/w2/crossref.json": {
            "source": "crossref", "status": "ok",
            "window_start": ACCOUNTING_WINDOWS[1]["start"],
            "window_end": ACCOUNTING_WINDOWS[1]["end"],
            "imported_at": "2026-06-15T00:20:00Z",
            "message": {"items": [
                {"DOI": "10.9910/acct.2026.0001.ret",
                 "title": ["Retraction Note: Placental MRI perfusion in preterm birth cohorts"],
                 "update-to": [{"type": "retraction",
                                "DOI": "10.9910/acct.2026.0001"}],
                 "published-online": {"date-parts": [[2026, 6, 10]]},
                 "container-title": ["Synthetic Perinatal Imaging"],
                 "type": "journal-article", "indexed_at": "2026-06-11T01:00:00Z"},
                {"DOI": "10.9910/acct.2026.0002.err",
                 "title": ["Erratum: Umbilical artery Doppler in preterm labour"],
                 "update-to": [{"type": "correction",
                                "DOI": "10.9910/acct.2026.0002"}],
                 "published-online": {"date-parts": [[2026, 6, 11]]},
                 "container-title": ["Synthetic Ultrasound"],
                 "type": "journal-article", "indexed_at": "2026-06-12T01:00:00Z"},
            ]},
        },
        "materials/w3/crossref.json": {
            "source": "crossref", "status": "ok",
            "window_start": ACCOUNTING_WINDOWS[2]["start"],
            "window_end": ACCOUNTING_WINDOWS[2]["end"],
            "imported_at": "2026-06-24T00:20:00Z",
            "message": {"items": [
                {"DOI": "10.9910/acct.2020.0900",
                 "title": ["Placental MRI markers: a 2020 retrospective"],
                 "author": [{"family": "Sato", "given": "M."}],
                 "published-online": {"date-parts": [[2020, 3, 1]]},
                 "container-title": ["Synthetic Perinatal Imaging"],
                 "type": "journal-article", "indexed_at": "2026-06-18T01:00:00Z"},
            ]},
        },
        "materials/w3/arxiv_failed.json": {
            "source": "arxiv", "status": "failed",
            "error": "timeout: no response within 30 s",
            "window_start": ACCOUNTING_WINDOWS[2]["start"],
            "window_end": ACCOUNTING_WINDOWS[2]["end"],
            "imported_at": "2026-06-24T00:20:00Z", "records": [],
        },
    }
    return case, materials


def test_accounting(root):
    case, materials = accounting_case()
    case_dir = os.path.join(root, "accounting", "case")
    write_case(case_dir, case, materials)
    work, out = workspace(root, "accounting")
    proc = run_tracker(case_dir, work, out)
    check("M19", "accounting scenario exits 0", proc.returncode == 0,
          proc.stderr[-600:] or proc.stdout[-600:])
    if proc.returncode != 0:
        return
    result = load_json(os.path.join(out, "result.json"))
    substantive = load_json(os.path.join(out, "substantive_result.json"))
    rows = read_jsonl(os.path.join(out, "evidence_ledger.jsonl"))
    record_rows = [r for r in rows if r.get("material")]
    accounting = (result.get("uncertainty") or {}).get(
        "deliverable_accounting") or {}

    # -- dedup -------------------------------------------------------------
    dedup = load_json(os.path.join(out, "dedup_report.json"))
    duplicates = [r for r in record_rows
                  if (r.get("dedup") or {}).get("role") == "duplicate_source"]
    check("M20", "every supplied row carries a stable dedup key and role, and "
                 "the cross-source duplicate is named with a primary pointer",
          record_rows and all((r.get("dedup") or {}).get("key")
                              and (r.get("dedup") or {}).get("role")
                              for r in record_rows)
          and len(duplicates) == 1
          and duplicates[0]["dedup"].get("duplicate_of")
          and dedup["totals"]["cross_source_duplicate_groups"] == 1
          and dedup["totals"]["duplicate_rows"] == 1,
          {"duplicates": len(duplicates), "totals": dedup["totals"]})

    # -- normalization -----------------------------------------------------
    normalization = load_json(os.path.join(out, "normalization_report.json"))
    norm_windows = {w["window_id"]: w for w in normalization["windows"]}
    check("M21", "the normalization report records per-window identifier, "
                 "missing-field and precision accounting",
          set(norm_windows) == {w["window_id"] for w in
                                load_json(os.path.join(out, "windows.json"))["windows"]}
          and all(w["record_rows"] >= 1
                  and isinstance(w["missing_field_counts"], dict)
                  and w["publication_precision"] for w in norm_windows.values())
          and any(w["identifier_coercions"] >= 1 for w in norm_windows.values()),
          {k: (v["record_rows"], v["identifier_coercions"])
           for k, v in norm_windows.items()})

    # -- diffs -------------------------------------------------------------
    diffs = load_json(os.path.join(out, "diffs.json"))
    first = diffs["windows"][0]
    by_id = {d["window_id"]: d for d in diffs["windows"]}
    retraction_window = [d for d in diffs["windows"]
                         if any(t["to"] == "retracted"
                                for t in d["status_transitions"])]
    check("M22", "the machine-readable diff names works added, works updated "
                 "with status transitions and the new dedup keys",
          len(diffs["windows"]) == 3
          and len(first["works_added"]) >= 2
          and first["snapshot"]["new_dedup_keys"]
          and retraction_window
          and retraction_window[0]["works_updated"]
          and by_id[first["window_id"]]["watermark_before"] is None,
          {"windows": len(diffs["windows"]),
           "added_first": len(first["works_added"])})

    # -- coverage ----------------------------------------------------------
    coverage = load_json(os.path.join(out, "coverage_matrix.json"))
    last = coverage["windows"][-1]
    last_sources = {s["source_id"]: s for s in last["sources"]}
    check("M23", "the coverage matrix records window x source status and an "
                 "explicit continuity gap",
          len(coverage["windows"]) == 3
          and last_sources["arxiv"]["status"] == "failed"
          and coverage["continuity"]["gaps"]
          and coverage["continuity"]["contiguous"] is False
          and coverage["totals"]["failed_source_windows"] == 1,
          {"continuity": coverage["continuity"],
           "failed": coverage["totals"]["failed_source_windows"]})

    # -- notices -----------------------------------------------------------
    notices = load_json(os.path.join(out, "notices.json"))
    by_type = {n["notice_type"]: n for n in notices["notices"]}
    check("M24", "the retraction/erratum register attaches each notice to its "
                 "declared target and the affected work status",
          notices["totals"]["retractions"] == 1
          and notices["totals"]["corrections"] == 1
          and by_type["retraction"]["target_dois"] == ["10.9910/acct.2026.0001"]
          and by_type["retraction"]["work_status"] == "retracted"
          and by_type["correction"]["target_dois"] == ["10.9910/acct.2026.0002"]
          and by_type["correction"]["work_status"] == "corrected"
          and notices["totals"]["notices_without_declared_target"] == 0,
          notices["totals"])

    check("M25", "evidence rows carry the dedup key, version label and the "
                 "declared relation target",
          all((r.get("dedup") or {}).get("key") for r in record_rows)
          and any((r.get("normalized") or {}).get("version_label") == "retraction"
                  for r in record_rows)
          and any(r.get("relation_targets") for r in record_rows),
          None)

    # -- contract-visible accounting --------------------------------------
    check("M26", "the compact accounting summary is present in the "
                 "contract-mapped uncertainty and agrees with the artifacts",
          accounting.get("dedup", {}).get("totals") == dedup["totals"]
          and accounting.get("normalization", {}).get("totals")
          == normalization["totals"]
          and accounting.get("notices") == notices["totals"]
          and len(accounting.get("window_diffs") or []) == len(diffs["windows"]),
          None)

    # -- retrieval and replay CLI coverage --------------------------------
    diff_all = run_command(["diff", "--out-dir", out])
    diff_one = run_command(["diff", "--out-dir", out,
                            "--window-id", first["window_id"]])
    replay_all = run_command(["replay", "--out-dir", out])
    replay_one = run_command(["replay", "--out-dir", out,
                              "--window-id", first["window_id"]])
    diff_all_json = json.loads(diff_all.stdout) if diff_all.returncode == 0 else {}
    diff_one_json = json.loads(diff_one.stdout) if diff_one.returncode == 0 else {}
    replay_all_json = (json.loads(replay_all.stdout)
                       if replay_all.returncode == 0 else {})
    replay_one_json = (json.loads(replay_one.stdout)
                       if replay_one.returncode == 0 else {})
    check("M27", "the retrieval CLI returns every window or exactly one window",
          diff_all.returncode == 0 and diff_one.returncode == 0
          and len(diff_all_json.get("windows") or []) == 3
          and len(diff_one_json.get("windows") or []) == 1
          and diff_one_json["windows"][0]["window_id"] == first["window_id"]
          and diff_one_json["windows"][0]["candidates"]["count"] >= 1,
          {"all": diff_all.returncode, "one": diff_one.returncode})
    check("M28", "replay covers all windows and a single frozen window",
          replay_all.returncode == 0 and replay_one.returncode == 0
          and replay_all_json.get("ok") is True
          and replay_one_json.get("ok") is True
          and replay_one_json.get("replayable") is True,
          {"all": replay_all_json, "one": replay_one_json})

    check("M29", "the content accounting does not change the run status",
          result["status"] == "complete"
          and substantive["status"] == "complete", result["status"])


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def main():
    root = tempfile.mkdtemp(prefix="lut-suite-")
    tests = [
        ("example", test_example), ("rich", test_rich),
        ("determinism", test_determinism),
        ("fallback_and_lifecycle", test_fallback_and_lifecycle),
        ("normalize_units", lambda _r: test_normalize_units()),
        ("identity_units", lambda _r: test_identity_units()),
        ("contract_units", lambda _r: test_contract_units()),
        ("pruned_gates", test_pruned_gates),
        ("accounting", test_accounting),
        ("static_guarantees", lambda _r: test_static_guarantees()),
    ]
    for name, func in tests:
        try:
            func(root)
        except Exception as exc:  # noqa: BLE001 - report, do not abort the suite
            check(name, "test %s raised" % name, False, repr(exc))
        if VERBOSE:
            print("-- %s done" % name)
    passed = sum(1 for c in CHECKS if c["ok"])
    failed = [c for c in CHECKS if not c["ok"]]
    print("\nchecks: %d passed, %d failed, %d total"
          % (passed, len(failed), len(CHECKS)))
    if failed:
        print("FAILED:")
        for c in failed:
            print("  %s: %s" % (c["id"], c["description"]))
        return 1
    print("self_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
