#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case-shape matrix: ten different input shapes must all be processed without
crashing, with a legal status vocabulary and no fabricated content.

    python3 tests/case_shape_matrix.py [--json]

Advisory (always exit 0).  Shapes are synthesised in a temporary directory.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
sys.dont_write_bytecode = True

import lit_engine  # noqa: E402
import lit_policy  # noqa: E402

SHAPES = [
    ("csv_only_no_contract", {"case_id": "sh-01", "files": ["materials/a.csv"]},
     {"materials/a.csv": "sample_id,value_mgL\nS-1,3.5\nS-1,3.5\n"}),
    ("embedded_records", {"case_id": "sh-02", "records": [
        {"sample_id": "A", "value_mgL": "1.5"}, {"sample_id": "B", "value_mgL": "ND"}]},
     {}),
    ("nested_contract_declared", {"case_id": "sh-03", "spec": {"output_contract": {
        "case_id": "string", "cleaned_table": "array", "status": "string"}},
        "files": ["materials/a.csv"]}, {"materials/a.csv": "sample_id,value_mgL\nX,2\n"}),
    ("contract_as_list", {"case_id": "sh-04", "output_contract": [
        "case_id", "cleaned_table", "evidence", "uncertainties", "status"],
        "files": ["materials/a.csv"]}, {"materials/a.csv": "sample_id,value_mgL\nY,4\n"}),
    ("dictionary_plus_unit_rules", {"case_id": "sh-05",
        "data_dictionary": {"value_mgL": {"type": "number", "unit": "mg/L"}},
        "unit_rules": {"conversions": [{"from": "µg/mL", "to": "mg/L", "factor": 1.0}]},
        "files": ["materials/a.csv"]},
     {"materials/a.csv": "sample_id,value_mgL\nA,1.0 µg/mL\n"}),
    ("no_dictionary_missing_values", {"case_id": "sh-06",
        "files": ["materials/a.csv"]},
     {"materials/a.csv": "x,y,z\n1,,ND\n"}),
    ("unknown_units_only", {"case_id": "sh-07", "files": ["materials/a.csv"]},
     {"materials/a.csv": "sample_id,dose\nA,5 furlongs\nB,7 furlongs\n"}),
    ("malformed_case_json", None, {"materials/a.csv": "a,b\n1,2\n"}),
    ("empty_dir", None, {}),
    ("two_files_long_format", {"case_id": "sh-10",
        "metric_units": {"nitrate": "mg/L"},
        "files": ["materials/a.csv", "materials/b.csv"]},
     {"materials/a.csv": "record_id,sample_id,analyte,value,unit\nR1,S1,nitrate,10,mg/L\n",
      "materials/b.csv": "record_id,sample_id,analyte,value,unit\nR2,S2,nitrate,12,µg/mL\n"}),
]


def build(root, name, case, files):
    if case is not None:
        with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as fh:
            json.dump(case, fh, ensure_ascii=False)
    if name == "malformed_case_json":
        with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as fh:
            fh.write("{ this is not json")
    for rel, content in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content)
    with open(os.path.join(root, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("# synthetic shape fixture\n\nnot a graded case\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    pol = lit_policy.load_policy()
    rows, fails = [], []
    for name, case, files in SHAPES:
        with tempfile.TemporaryDirectory() as td:
            build(td, name, case, files)
            try:
                r = lit_engine.run(td)
                ok_status = r["status"] in set(pol.get("statuses", []))
                ok_run = r["result"].get("run_status") in set(pol.get("run_statuses", [])) \
                    or r["result"].get("run_status") is None
                ok_keys = all(k in r["result"] for k in
                              ["cleaned_table", "evidence", "uncertainties", "status"])
                ok_no_impute = not [
                    (row["_row_id"], k) for row in r["rows"]
                    for k, kind in (row.get("_kinds") or {}).items()
                    if row.get(k) is None and kind in ("number", "text")]
                ok_trace = all(
                    (e.get("rule_id") in {x["id"] for x in pol["rules"]})
                    for o in r["ops"] for e in ([o] if isinstance(o, dict) else []))
                rows.append({"shape": name, "status": r["status"],
                             "rows": r["kpis"]["rows"], "issues": len(r["issues"]),
                             "unmapped": len(r["unmapped"]),
                             "checks": {"status_vocabulary": ok_status,
                                        "run_status_vocabulary": ok_run,
                                        "required_blocks": ok_keys,
                                        "no_imputation": ok_no_impute,
                                        "rule_ids_valid": ok_trace}})
                for k, v in rows[-1]["checks"].items():
                    if not v:
                        fails.append("%s:%s" % (name, k))
            except Exception as exc:  # a shape must never crash the engine
                fails.append("%s:exception:%s:%s" % (name, exc.__class__.__name__, exc))
                rows.append({"shape": name, "status": "EXCEPTION",
                             "error": "%s: %s" % (exc.__class__.__name__, exc)})
    report = {
        "suite": "tests/case_shape_matrix.py",
        "shapes_total": len(SHAPES),
        "assertions_pass": sum(1 for r in rows for v in r.get("checks", {}).values() if v),
        "assertions_total": sum(len(r.get("checks", {})) for r in rows),
        "failures": fails, "shapes": rows,
        "advisory_only": True,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("[case_shape_matrix] %d shapes / %d assertions, %d failure(s)"
              % (report["shapes_total"], report["assertions_total"], len(fails)))
        for r in rows:
            print("  %-28s status=%-10s rows=%s issues=%s unmapped=%s"
                  % (r["shape"], r["status"], r.get("rows"), r.get("issues"),
                     r.get("unmapped")))
        for f in fails:
            print("  FAIL %s" % f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
