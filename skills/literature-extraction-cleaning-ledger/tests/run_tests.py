#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behaviour suite: run the engine on the shipped synthetic examples and check
the hand-authored expectations + invariants.  Deterministic, offline.

    python3 tests/run_tests.py [--json]

Exit 0 always (advisory); the printed summary is the result.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
EX = os.path.join(PKG, "examples", "example-case")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)


def _run(case_dir):
    sys.dont_write_bytecode = True
    import lit_engine
    return lit_engine.run(case_dir)


def _norm(v):
    if isinstance(v, list):
        return [round(float(x), 9) if isinstance(x, (int, float)) else x for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return round(float(v), 9)
    return v


def _find_rows(result, find):
    table = result.get("cleaned_table") or []
    out = []
    for row in table:
        ok = True
        for k, v in find.items():
            if str(row.get(k, "")) != str(v):
                ok = False
                break
        if ok:
            out.append(row)
    return out


EXPECTATIONS_PATH = os.path.join(EX, "expectations.json")


def _expectations():
    with open(EXPECTATIONS_PATH, encoding="utf-8") as fh:
        return json.load(fh).get("checks", {})


def check_example(ex, results, fails, checks, expectations):
    exp = expectations.get(ex, {})
    res = results[ex]
    result = res["result"]

    def record(name, ok, detail):
        checks.append({"check": "%s:%s" % (ex, name), "ok": bool(ok),
                       "detail": detail})
        if not ok:
            fails.append("%s:%s -> %s" % (ex, name, detail))

    record("status_not_failed", res["status"] in ("complete", "partial"),
           {"status": res["status"], "reason": res["status_reason"]})
    record("case_id_exact", res["case_id"] == exp["case_id"],
           {"case_id": res["case_id"], "expected": exp["case_id"]})
    record("no_missing_contract_fields", not res["contract_conformance"]["missing"],
           {"missing": res["contract_conformance"]["missing"]})

    for item in exp.get("cell_expectations", []):
        rows = _find_rows(result, item["find"])
        record("row_found:%s" % json.dumps(item["find"], ensure_ascii=False),
               bool(rows), {"rows": len(rows)})
        field = item["field"]
        got = None
        for row in rows:
            for k in row:
                if k == field:
                    got = row[k]
        record("cell:%s=%s" % (field, json.dumps(item["value"], ensure_ascii=False)),
               _norm(got) == _norm(item["value"]) if rows else False,
               {"got": got, "expected": item["value"], "why": item.get("why")})

    inv = exp.get("invariants", {})
    if "min_scientific_conflicts" in inv:
        n = res["coverage"]["scientific_conflicts"]
        record("min_scientific_conflicts>=%d" % inv["min_scientific_conflicts"],
               n >= inv["min_scientific_conflicts"], {"got": n})
    if "min_duplicate_record_groups" in inv:
        n = res["coverage"]["duplicate_record_groups"]
        record("min_duplicate_record_groups>=%d" % inv["min_duplicate_record_groups"],
               n >= inv["min_duplicate_record_groups"], {"got": n})
    if "min_unit_conversions" in inv:
        n = res["coverage"]["unit_conversions"]
        record("min_unit_conversions>=%d" % inv["min_unit_conversions"],
               n >= inv["min_unit_conversions"], {"got": n})
    if "min_unmapped_fields" in inv:
        n = res["coverage"]["unmapped_fields"]
        record("min_unmapped_fields>=%d" % inv["min_unmapped_fields"],
               n >= inv["min_unmapped_fields"], {"got": n})
    for field in inv.get("must_not_impute_fields", []):
        bad = []
        for row in result.get("cleaned_table") or []:
            for k in row.get("_kinds", {}):
                if k != field:
                    continue
                if row.get("_kinds", {}).get(k) in ("missing", "not_detected",
                                                    "below_lod", "over_range",
                                                    "invalid_sentinel") \
                        and row.get(k) is not None:
                    bad.append(row.get("_row_id"))
        record("no_imputation:%s" % field, not bad, {"rows": bad})
    for a, b in inv.get("must_not_merge_conditional_pairs", []):
        fields = [k for row in (result.get("cleaned_table") or [])
                  for k in row if k.startswith("_") is False]
        record("separate_fields:%s!=%s" % (a, b),
               a in fields or b in fields,
               {"a_present": a in fields, "b_present": b in fields})
    if inv.get("require_unchanged_proofs"):
        record("have_unchanged_proofs", res["kpis"]["unchanged_proofs"] > 0,
               {"n": res["kpis"]["unchanged_proofs"]})
    if inv.get("require_evidence_extension"):
        record("evidence_extension", "evidence" in result, {"keys": list(result.keys())})
    if inv.get("condition_never_merged"):
        ctx = {row.get("condition") for row in (result.get("cleaned_table") or [])}
        record("two_conditions_present", len(ctx) >= 2, {"conditions": sorted(
            c for c in ctx if c)})
    # determinism for every example
    again = _run(os.path.join(EX, ex))
    same = json.dumps(result, ensure_ascii=False, sort_keys=True) == \
        json.dumps(again["result"], ensure_ascii=False, sort_keys=True)
    record("deterministic", same, {"identical": same})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    checks, fails = [], []
    results = {}
    for ex in ("EX01", "EX02", "EX03"):
        d = os.path.join(EX, ex)
        if not os.path.isdir(d):
            fails.append("missing example %s" % ex)
            continue
        results[ex] = _run(d)
    expectations = _expectations() if os.path.isfile(EXPECTATIONS_PATH) else {}
    for ex in results:
        try:
            check_example(ex, results, fails, checks, expectations)
        except Exception as exc:  # keep the suite advisory
            fails.append("%s:exception:%s:%s" % (ex, exc.__class__.__name__, exc))
    report = {
        "suite": "tests/run_tests.py",
        "examples": sorted(results),
        "expectations": EXPECTATIONS_PATH if expectations else None,
        "checks_total": len(checks),
        "checks_pass": len(checks) - len([c for c in checks if not c["ok"]]),
        "failures": fails,
        "kpis": {ex: results[ex]["kpis"] for ex in results},
        "checks": checks,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("[run_tests] %d/%d PASS" % (report["checks_pass"], report["checks_total"]))
        for c in checks:
            if not c["ok"]:
                print("  FAIL %s %s" % (c["check"], c["detail"]))
        for ex in reports_sorted(report):
            print("  %s kpis=%s" % (ex, json.dumps(report["kpis"][ex], ensure_ascii=False)))
    return 0


def reports_sorted(report):
    return sorted(report["kpis"])


if __name__ == "__main__":
    raise SystemExit(main())
