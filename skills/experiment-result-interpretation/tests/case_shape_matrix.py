#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""case_shape_matrix.py -- run the engine over every input shape the cases can take.

    python3 -B tests/case_shape_matrix.py            # matrix + invariants
    python3 -B tests/case_shape_matrix.py --resource # also measure time and peak RSS

The matrix is deliberately adversarial: an empty file, a header-only file, a
column that is entirely empty, a workbook whose summary disagrees with its primary
sheet, a MATLAB array, a 3x-scale curve set (600 sweeps) and so on. For each shape
the invariant is the same: a `result.json` exists, every declared section is
present, no exception escaped, and the honest limits are stated.
"""

from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
sys.path.insert(0, os.path.join(PKG, "scripts"))
sys.path.insert(0, HERE)

import fixtures as FX     # noqa: E402
import interpret as I     # noqa: E402

CFG = I.load_cfg()
SECTIONS = ["quantitative_summary", "trend_analysis", "anomalies", "possible_causes",
            "recheck_steps", "next_experiments", "experimental_plan", "evidence_and_risks",
            "confirmations", "cannot_determine", "sources", "uncertainty", "status"]

SHAPES = [
    ("curve-197", lambda r: FX.curve_case(r, n_sweeps=197),
     {"anomaly_rule": "R09", "min_anomalies": 2}),
    ("curve-600", lambda r: FX.curve_case(r, n_sweeps=600),
     {"min_anomalies": 2}),
    ("curve-no-contract", lambda r: FX.curve_case(r, n_sweeps=40, with_contract=False),
     {"contract_shape": "none"}),
    ("metrics-list-contract", lambda r: FX.metrics_case(r, with_contract="list"),
     {"top_cause": "H10"}),
    ("metrics-schema-contract", lambda r: FX.metrics_case(r, with_contract="schema"),
     {"contract_shape": "json_schema_like"}),
    ("metrics-text-contract", lambda r: FX.metrics_case(r, with_contract="text"),
     {"contract_shape": "text_list"}),
    ("metrics-no-contract", lambda r: FX.metrics_case(r, with_contract="none"),
     {"contract_shape": "none"}),
    ("workbook-12-sheets", FX.workbook_case, {"anomaly_rule": "R14"}),
    ("matlab-level5", FX.mat_case, {"anomaly_rule": "R11"}),
    ("edge-empty-file", lambda r: FX.edge_case(r, "empty_file"), {"partial_ok": True}),
    ("edge-header-only", lambda r: FX.edge_case(r, "header_only"), {"partial_ok": True}),
    ("edge-all-missing-column", lambda r: FX.edge_case(r, "all_missing_column"),
     {"anomaly_rule": "R01"}),
    ("edge-bom-semicolon-thousands", lambda r: FX.edge_case(r, "bom_semicolon_thousands"), {}),
    ("edge-unicode-minus", lambda r: FX.edge_case(r, "unicode_minus_ambiguous_comma"), {}),
    ("edge-binary", lambda r: FX.edge_case(r, "unsupported_binary"),
     {"cannot_mention": "legacy.xls"}),
    ("edge-single-replicate", lambda r: FX.edge_case(r, "single_replicate_levels"),
     {"anomaly_rule": "R13"}),
    ("edge-no-numeric", lambda r: FX.edge_case(r, "no_numeric"), {"partial_ok": True}),
    ("edge-duplicates", lambda r: FX.edge_case(r, "duplicate_block"), {"anomaly_rule": "R02"}),
    ("edge-time-reversal", lambda r: FX.edge_case(r, "time_reversal"), {"anomaly_rule": "R15"}),
    ("edge-unit-conflict", lambda r: FX.edge_case(r, "unit_conflict"), {}),
    ("edge-json-records", lambda r: FX.edge_case(r, "json_records"), {}),
    ("edge-contract-text-cn", lambda r: FX.edge_case(r, "contract_text"), {}),
    ("edge-contract-unknown", lambda r: FX.edge_case(r, "contract_unknown_fields"),
     {"must_be_partial": True}),
    ("edge-near-saturation", lambda r: FX.edge_case(r, "saturation_below_threshold"), {}),
    ("edge-inline-data", lambda r: FX.edge_case(r, "inline_data"), {}),
    ("edge-clean-control", lambda r: FX.edge_case(r, "clean_control"),
     {"no_anomaly": True}),
]


def run_shape(tmp, name, build, expect):
    root = os.path.join(tmp, name)
    os.makedirs(root, exist_ok=True)
    build(root)
    out = os.path.join(tmp, name + "-out")
    work = os.path.join(tmp, name + "-work")
    started = time.time()
    result, log = I.analyze(root, work, out, cfg=CFG)
    elapsed = time.time() - started
    problems = []
    for field in SECTIONS:
        if field not in result:
            problems.append("missing section %s" % field)
    if not os.path.isfile(os.path.join(out, "result.json")):
        problems.append("result.json not written")
    if not os.path.isfile(os.path.join(out, "REPORT.md")):
        problems.append("REPORT.md not written")
    if not result.get("cannot_determine"):
        problems.append("cannot_determine empty")
    for a in result.get("anomalies", {}).get("items", []):
        if not a.get("threshold") or not (a.get("object") or {}).get("pointer"):
            problems.append("%s missing threshold/pointer" % a.get("id"))
    for s in result.get("recheck_steps", {}).get("items", []):
        if not s["target"]["pointers"] or not s.get("accept_criterion"):
            problems.append("%s not executable" % s.get("id"))

    if "anomaly_rule" in expect:
        if not any(a["rule_id"] == expect["anomaly_rule"]
                   for a in result["anomalies"]["items"]):
            problems.append("expected %s, got %r"
                            % (expect["anomaly_rule"],
                               [a["rule_id"] for a in result["anomalies"]["items"]]))
    if expect.get("min_anomalies") and len(result["anomalies"]["items"]) < expect["min_anomalies"]:
        problems.append("expected >=%d anomalies, got %d"
                        % (expect["min_anomalies"], len(result["anomalies"]["items"])))
    if "top_cause" in expect:
        items = result["possible_causes"]["items"]
        if not items or items[0]["id"] != expect["top_cause"]:
            problems.append("expected top cause %s, got %r"
                            % (expect["top_cause"], [c["id"] for c in items[:3]]))
    if "contract_shape" in expect:
        got = result.get("contract_mapping", {}).get("contract_shape")
        if got != expect["contract_shape"]:
            problems.append("contract shape %r != %r" % (got, expect["contract_shape"]))
    if expect.get("must_be_partial") and result["status"]["state"] != "partial":
        problems.append("expected partial, got %s" % result["status"]["state"])
    if expect.get("no_anomaly") and result["anomalies"]["items"]:
        problems.append("clean control produced findings: %r"
                        % [a["rule_id"] for a in result["anomalies"]["items"]])
    if "cannot_mention" in expect:
        blob = json.dumps(result["cannot_determine"])
        if expect["cannot_mention"] not in blob:
            problems.append("cannot_determine does not name %s" % expect["cannot_mention"])
    return {"shape": name, "status": result["status"]["state"],
            "tables": len(result["input_identity"]["tables"]),
            "anomalies": len(result["anomalies"]["items"]),
            "causes": len(result["possible_causes"]["items"]),
            "steps": len(result["recheck_steps"]["items"]),
            "cannot": len(result["cannot_determine"]),
            "seconds": round(elapsed, 3), "problems": problems}


def main(argv):
    resource_mode = "--resource" in argv
    tmp = tempfile.mkdtemp(prefix="eri-matrix-")
    rows, failures = [], []
    for name, build, expect in SHAPES:
        try:
            row = run_shape(tmp, name, build, expect)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            row = {"shape": name, "problems": ["EXCEPTION %s: %s" % (type(exc).__name__, exc)],
                   "status": "-", "tables": 0, "anomalies": 0, "causes": 0, "steps": 0,
                   "cannot": 0, "seconds": 0}
        rows.append(row)
        if row["problems"]:
            failures.append(row)
        print("%-28s status=%-8s tables=%-3d anomalies=%-3d causes=%-2d steps=%-3d "
              "cannot=%-2d %5.2fs %s"
              % (row["shape"], row["status"], row["tables"], row["anomalies"], row["causes"],
                 row["steps"], row["cannot"], row["seconds"],
                 "OK" if not row["problems"] else "PROBLEM: " + "; ".join(row["problems"])))
    print("")
    print("%d/%d shapes passed all invariants" % (len(rows) - len(failures), len(rows)))

    if resource_mode:
        heavy = os.path.join(tmp, "heavy")
        os.makedirs(heavy, exist_ok=True)
        FX.curve_case(heavy, n_sweeps=600)
        out = os.path.join(tmp, "heavy-out")
        work = os.path.join(tmp, "heavy-work")
        start = time.time()
        code = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r);"
                "import interpret; interpret.analyze(%r, %r, %r)"
                % (os.path.join(PKG, "scripts"), HERE, heavy, work, out))
        proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        elapsed = time.time() - start
        rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        # macOS reports bytes, Linux reports kilobytes
        rss_mb = rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0
        size = sum(os.path.getsize(os.path.join(out, f)) for f in os.listdir(out))
        print("")
        print("resource guard (600 sweeps, ~3x the shipped example):")
        print("  exit code      %d" % proc.returncode)
        print("  wall clock     %.2f s" % elapsed)
        print("  peak RSS       %.1f MB" % rss_mb)
        print("  output bytes   %d" % size)
        if proc.returncode != 0:
            print(proc.stderr[-2000:])
            failures.append({"shape": "resource-guard", "problems": ["non-zero exit"]})
    print("case_shape_matrix: %s" % ("PASS" if not failures else "FAIL"))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
