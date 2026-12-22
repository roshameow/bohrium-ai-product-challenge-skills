#!/usr/bin/env python3
"""result_check.py - re-read and structurally validate result.json.

Advisory only: prints/writes a readback JSON with status ok|issues and always
exits 0.  Verifies required keys, {field, offending_value, limit} on findings
and checks, {id, field, reason, basis} on uncertainty, contract fields, and
that unresolved/missing values were left null rather than fabricated.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E

REQUIRED_TOP = [
    "schema", "skill", "case_id", "status", "status_reason", "summary", "contract",
    "equations", "variables", "derivation", "checks", "findings", "uncertainty",
    "sources", "change_records", "limitations",
]
REQUIRED_CHECK_CATS = ["structure", "dimension", "algebraic", "numeric_substitution", "explicit_metrics"]


def readback(case_path, result_path, output_dir, work_dir, policy):
    issues = []
    checks_run = 0
    result = None

    def check(cond, msg):
        nonlocal checks_run
        checks_run += 1
        if not cond:
            issues.append(msg)

    try:
        p = Path(result_path)
        result = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"status": "issues", "checks_run": 1, "issues": ["result.json unreadable: %s" % exc],
                "result_path": str(result_path)}
    check(isinstance(result, dict), "result.json is not an object")
    if not isinstance(result, dict):
        return {"status": "issues", "checks_run": checks_run, "issues": issues}
    for k in REQUIRED_TOP:
        check(k in result, "missing top-level key: %s" % k)
    check(result.get("status") in policy.get("statuses", []), "status not in declared statuses: %s" % result.get("status"))
    # case_id match
    try:
        if case_path and Path(case_path).exists():
            case = json.loads(Path(case_path).read_text(encoding="utf-8"))
            if isinstance(case, dict):
                for k in ("case_id", "caseId", "id", "case"):
                    if k in case and isinstance(case[k], (str, int, float)):
                        check(str(result.get("case_id")) == str(case[k]),
                              "case_id mismatch: result=%s case=%s" % (result.get("case_id"), case[k]))
                        break
    except Exception:
        pass
    # findings
    findings = result.get("findings")
    check(isinstance(findings, list), "findings is not a list")
    for i, f in enumerate(findings or []):
        check(isinstance(f, dict), "finding %d not an object" % i)
        if isinstance(f, dict):
            for key in ("rule_id", "severity", "field", "offending_value", "limit"):
                check(key in f, "finding %d missing key %s" % (i, key))
    # uncertainty
    unc = result.get("uncertainty")
    check(isinstance(unc, list), "uncertainty is not a list")
    for i, u in enumerate(unc or []):
        check(isinstance(u, dict), "uncertainty %d not an object" % i)
        if isinstance(u, dict):
            for key in ("id", "field", "reason", "basis"):
                check(key in u, "uncertainty %d missing key %s" % (i, key))
    # checks
    checks = result.get("checks") or {}
    for cat in REQUIRED_CHECK_CATS:
        rows = checks.get(cat)
        check(isinstance(rows, list), "checks.%s missing or not a list" % cat)
        for j, c in enumerate(rows or []):
            check(isinstance(c, dict), "checks.%s[%d] not an object" % (cat, j))
            if isinstance(c, dict):
                for key in ("field", "verdict", "offending_value", "limit"):
                    check(key in c, "checks.%s[%d] missing key %s" % (cat, j, key))
                check(c.get("verdict") in policy.get("verdicts", []),
                      "checks.%s[%d] verdict not declared: %s" % (cat, j, c.get("verdict")))
    # summary count consistency
    s = result.get("summary") or {}
    check(s.get("equations_parsed") == len(result.get("equations") or []),
          "summary.equations_parsed != len(equations)")
    check(s.get("symbols_total") == len(result.get("variables") or []),
          "summary.symbols_total != len(variables)")
    check(s.get("findings_total") == len(findings or []), "summary.findings_total != len(findings)")
    check(s.get("uncertainty_total") == len(unc or []), "summary.uncertainty_total != len(uncertainty)")
    # representation consistency
    for e in result.get("equations") or []:
        check(bool(e.get("equation_id")), "equation without equation_id")
        check(bool(e.get("canonical_latex")) or bool((e.get("ast") or {}).get("children") == []),
              "equation %s has empty canonical_latex" % e.get("equation_id"))
    # unresolved variables must not fabricate values
    for v in result.get("variables") or []:
        if v.get("basis") == "unresolved":
            check(v.get("definition") is None, "unresolved variable %s has a fabricated definition" % v.get("name"))
            check(v.get("unit") is None, "unresolved variable %s has a fabricated unit" % v.get("name"))
            check(v.get("value_range") is None, "unresolved variable %s has a fabricated range" % v.get("name"))
    # missing-substitution checks must not contain a zero-filled result
    for c in checks.get("numeric_substitution", []) or []:
        if c.get("verdict") == "skipped" and "missing_values" in str(c.get("reason", "")):
            check(c.get("lhs_value") is None and c.get("rhs_value") is None,
                  "skipped numeric check %s fabricated lhs/rhs values" % c.get("field"))
    # contract fields
    contract = result.get("contract")
    check(isinstance(contract, dict), "contract is not an object")
    if isinstance(contract, dict):
        check("case_id" in contract, "contract missing case_id")
    # files exist
    outdir = Path(output_dir) if output_dir else None
    if outdir:
        check((outdir / "result.json").exists(), "output result.json missing")
        check((outdir / "result.md").exists(), "output result.md missing")
    # change records
    check(isinstance(result.get("change_records"), list) and len(result.get("change_records") or []) > 0,
          "change_records missing or empty")
    return {
        "status": "ok" if not issues else "issues",
        "checks_run": checks_run,
        "passed": checks_run - len(issues),
        "issues": issues,
        "result_path": str(result_path),
        "case_id": result.get("case_id"),
        "result_status": result.get("status"),
        "counts": {
            "equations": len(result.get("equations") or []),
            "variables": len(result.get("variables") or []),
            "findings": len(findings or []),
            "uncertainty": len(unc or []),
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None)
    ap.add_argument("--skill-root", default=None)
    try:
        args = ap.parse_args(argv)
        policy = E.load_policy(args.skill_root or str(Path(__file__).resolve().parent.parent))
        rb = readback(args.case, args.result, args.output_dir, args.work, policy)
        if args.out:
            p = Path(args.out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(rb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(rb, ensure_ascii=False))
    except SystemExit:
        return 0
    except Exception as exc:
        print(json.dumps({"status": "issues", "issues": ["result_check_exception: %s" % exc], "advisory": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
