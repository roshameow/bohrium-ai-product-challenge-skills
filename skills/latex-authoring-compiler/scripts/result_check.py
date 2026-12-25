#!/usr/bin/env python3
"""result_check.py - advisory read-back of the written result artefacts.

  python3 result_check.py --output /app/output --input /input --work /app/work --json

Re-verifies:
  * result.json parses, has every required field, declared status and case_id;
  * every decision/check/abstention/change record carries an attributed basis
    {field, offending_value, limit};
  * measured counts equal the real arrays written on disk;
  * every artifact hash/size matches the file on disk;
  * provenance quotes are re-verified as verbatim substrings of their declared
    source locator (freshly parsed from /input);
  * compile honesty: compiled requires real PDF magic; toolchain_unavailable
    forbids any claims_compiled_pdf=true; verified_static cannot claim compiled.
Advisory: always exits 0. verdict is pass or review (never a refusal).
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import texcore as C  # noqa: E402
import tex_provenance as PR  # noqa: E402


def _has_basis(rec):
    return (isinstance(rec, dict) and "field" in rec and "offending_value" in rec
            and "limit" in rec)


def check_result(output_dir, input_dir, work_dir, policy=None):
    policy = policy or C.load_policy()
    output_dir = pathlib.Path(output_dir)
    input_dir = pathlib.Path(input_dir)
    work_dir = pathlib.Path(work_dir)
    limits = policy.get("limits") or {}
    failures = []
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
        if not ok:
            failures.append("%s: %s" % (name, str(detail)[:300]))

    result_path = output_dir / "result.json"
    result = C.read_json(result_path, None)
    rec("result.json parses", isinstance(result, dict),
        "missing or invalid JSON" if not isinstance(result, dict) else "")
    if not isinstance(result, dict):
        return {"verdict": "review", "advisory": True, "checks": checks,
                "failed": failures, "passed": 0, "total": len(checks)}
    result = result

    missing_required = [k for k in policy.get("result_required_fields") or [] if k not in result]
    rec("required result fields present", not missing_required, missing_required[:10])
    rec("status is declared", result.get("status") in (policy.get("statuses") or []),
        result.get("status"))
    rec("status_reason present", bool(str(result.get("status_reason") or "").strip()))
    rec("case_id present", bool(str(result.get("case_id") or "").strip()), result.get("case_id"))

    # case_id against input case.json when present
    discover = C.discover_input(input_dir, policy)
    if discover.get("case_id") and result.get("case_id") and discover.get("case"):
        # only enforce when case.json supplied a real id
        case_declared = discover.get("case_id")
        if str(discover.get("case") or "").strip() not in ("", "{}") and discover.get("case"):
            rec("case_id matches input case.json", str(result.get("case_id")) == str(case_declared),
                "result=%s input=%s" % (result.get("case_id"), case_declared))

    # attributed decisions
    decisions = result.get("decisions") or []
    bad_dec = [i for i, d in enumerate(decisions) if not (_has_basis(d) and d.get("code"))]
    rec("every decision has code + {field, offending_value, limit}", not bad_dec, bad_dec[:10])

    # structural checks
    checks_list = (result.get("structural") or {}).get("checks") or []
    rec("at least one structural check present", len(checks_list) > 0, len(checks_list))
    bad_checks = []
    for i, c in enumerate(checks_list):
        if not (c.get("check_id") and c.get("name") and c.get("status") in (policy.get("check_statuses") or [])
                and _has_basis(c.get("basis"))):
            bad_checks.append(i)
    rec("every check has id/name/status and attributed basis", not bad_checks,
        [checks_list[i].get("check_id") for i in bad_checks[:10]])
    issues = [i for c in checks_list for i in (c.get("issues") or [])]
    bad_issues = [i for i, issue in enumerate(issues) if not _has_basis(issue.get("basis"))]
    rec("every check issue has attributed basis", not bad_issues, bad_issues[:10])

    # abstentions
    abstentions = result.get("abstentions") or []
    bad_abs = [i for i, a in enumerate(abstentions)
               if not (a.get("reason") and all(k in a for k in ("field", "offending_value", "limit")))]
    rec("every abstention has reason + attributed basis", not bad_abs, bad_abs[:10])

    # change records
    changes = result.get("change_records") or []
    bad_ch = [i for i, c in enumerate(changes)
              if not all(k in c for k in ("change_id", "kind", "target", "basis"))]
    rec("change records are well formed", not bad_ch, bad_ch[:10])

    # task requirements + repair records
    reqs = result.get("task_requirements") or []
    bad_req = [i for i, r in enumerate(reqs)
               if not (isinstance(r, dict) and r.get("requirement_id") and r.get("kind")
                       and r.get("status") in ("met", "unmet", "not_applicable", "unverifiable"))]
    rec("task_requirements are well formed", not bad_req, bad_req[:10])
    rep = result.get("repairs")
    rep_recs = (rep or {}).get("records") if isinstance(rep, dict) else None
    rec("repairs section has rule/target/summary records",
        isinstance(rep, dict) and isinstance(rep_recs, list)
        and all(all(k in r for k in ("rule", "target", "summary")) for r in rep_recs),
        rep_recs[:3] if isinstance(rep_recs, list) else rep)

    # measured equality
    measured = result.get("measured") or {}
    expected = {
        "checks": len(checks_list),
        "issues": len(issues),
        "abstentions": len(abstentions),
        "decisions": len(decisions),
        "uncertainties": len(result.get("uncertainties") or []),
        "change_records": len(changes),
        "units_total": (result.get("provenance") or {}).get("units_total", 0),
        "units_bound": (result.get("provenance") or {}).get("units_bound", 0),
        "major_findings": sum(1 for i in issues if i.get("severity") in ("critical", "major")),
        "critical_abstentions": sum(1 for a in abstentions if a.get("severity") == "critical"),
        "checks_pass": sum(1 for c in checks_list if c.get("status") == "pass"),
        "checks_review": sum(1 for c in checks_list if c.get("status") == "review"),
        "checks_abstain": sum(1 for c in checks_list if c.get("status") == "abstain"),
        "requirements": len(reqs),
        "requirements_met": sum(1 for r in reqs if r.get("status") == "met"),
        "requirements_unmet": sum(1 for r in reqs if r.get("status") == "unmet"),
        "repairs": len(rep_recs or []) if isinstance(rep_recs, list) else 0,
    }
    mismatches = []
    for k, v in expected.items():
        if k in measured and measured.get(k) != v:
            mismatches.append("%s: measured=%s actual=%s" % (k, measured.get(k), v))
    rec("measured counts equal real arrays", not mismatches, mismatches[:8])

    # artifacts on disk
    artifact_problems = []
    for rel, meta in (result.get("artifacts") or {}).items():
        if not isinstance(meta, dict):
            continue
        if rel == "manuscript/":
            mdir = output_dir / "manuscript"
            for f in meta.get("files") or []:
                fp = mdir / f.get("path", "")
                if not fp.is_file():
                    artifact_problems.append("missing manuscript file %s" % f.get("path"))
                elif fp.stat().st_size != f.get("bytes") or C.sha256_file(fp) != f.get("sha256"):
                    artifact_problems.append("manuscript hash mismatch %s" % f.get("path"))
            continue
        if rel == "result.json" or meta.get("self"):
            continue
        fp = output_dir / rel
        if not fp.is_file():
            artifact_problems.append("missing artifact %s" % rel)
        elif meta.get("bytes") is not None and (
                fp.stat().st_size != meta.get("bytes") or C.sha256_file(fp) != meta.get("sha256")):
            artifact_problems.append("hash mismatch %s" % rel)
    for required_file in ("result.json", "summary.md", "structural-report.json",
                          "provenance.json", "compile-report.json", "changes.json"):
        if not (output_dir / required_file).is_file():
            artifact_problems.append("missing output file %s" % required_file)
    rec("artifacts exist with matching bytes/sha256", not artifact_problems, artifact_problems[:10])

    # manuscript existence
    manuscript = result.get("manuscript") or {}
    mpath = manuscript.get("path")
    if result.get("status") != "unable_to_judge":
        rec("manuscript main file exists", bool(mpath) and (output_dir / str(mpath)).is_file(), mpath)
        rec("manuscript has at least one .tex", any(
            (output_dir / "manuscript").rglob("*.tex")) if (output_dir / "manuscript").is_dir() else False)

    # re-verify provenance quotes against freshly parsed input sources
    prov = C.read_json(output_dir / "provenance.json", {})
    src = PR.build_source_units(discover, policy)
    by_loc = {u["locator"]: u for u in src.get("units") or []}
    min_q = int(limits.get("min_quote_chars", 4))
    max_q = int(limits.get("max_quote_chars", 600))
    quote_problems = []
    quote_count = 0
    for u in prov.get("units") or []:
        for b in u.get("bindings") or []:
            quote_count += 1
            loc = b.get("locator")
            quote = C.norm_ws(b.get("quote") or "")
            if not b.get("quote_verified"):
                quote_problems.append("binding not marked verified: %s" % loc)
                continue
            if loc not in by_loc:
                quote_problems.append("locator not found: %s" % loc)
                continue
            if not (min_q <= len(quote) <= max_q):
                quote_problems.append("quote length %d out of [%d,%d] at %s"
                                      % (len(quote), min_q, max_q, loc))
                continue
            if quote not in by_loc[loc]["text"]:
                quote_problems.append("quote not verbatim in %s" % loc)
    rec("provenance quotes re-verify on fresh input", not quote_problems,
        quote_problems[:8] + (["bindings=%d" % quote_count] if quote_count else []))

    # compile honesty
    comp = result.get("compile") or {}
    cstatus = comp.get("status")
    ch_problems = []
    if cstatus not in (policy.get("compile_statuses") or []):
        ch_problems.append("compile.status not declared: %s" % cstatus)
    if cstatus == "compiled":
        pdf = comp.get("pdf") or {}
        if not pdf.get("magic_ok") or not comp.get("compiled") or not comp.get("claims_compiled_pdf"):
            ch_problems.append("compiled status without verified PDF magic/claims")
    else:
        if comp.get("claims_compiled_pdf"):
            ch_problems.append("claims_compiled_pdf true while compile.status=%s" % cstatus)
        if comp.get("compiled"):
            ch_problems.append("compiled true while compile.status=%s" % cstatus)
    if cstatus == "toolchain_unavailable":
        if comp.get("available") or comp.get("attempted"):
            ch_problems.append("toolchain_unavailable but available/attempted true")
        if comp.get("verified_by") != "static_structural_only":
            ch_problems.append("toolchain_unavailable verified_by=%s" % comp.get("verified_by"))
    status = result.get("status")
    if status == "verified_compiled" and cstatus != "compiled":
        ch_problems.append("status verified_compiled but compile.status=%s" % cstatus)
    if status == "verified_static":
        if cstatus not in ("toolchain_unavailable", "not_attempted"):
            ch_problems.append("status verified_static but compile.status=%s" % cstatus)
        if comp.get("claims_compiled_pdf") or comp.get("compiled"):
            ch_problems.append("verified_static claims a compiled PDF")
    if status in ("verified_compiled", "verified_static"):
        if expected["major_findings"] > 0 or expected["critical_abstentions"] > 0:
            ch_problems.append("verified status with %d major findings / %d critical abstentions"
                               % (expected["major_findings"], expected["critical_abstentions"]))
    rec("compile honesty rules hold", not ch_problems, ch_problems[:8])

    # structural-report.json mirror
    report = C.read_json(output_dir / "structural-report.json", {})
    rchecks = report.get("checks") or []
    rec("structural-report.json matches result checks",
        [c.get("check_id") for c in rchecks] == [c.get("check_id") for c in checks_list]
        and [c.get("status") for c in rchecks] == [c.get("status") for c in checks_list],
        "report=%d result=%d" % (len(rchecks), len(checks_list)))

    # contract fields filled
    declared = result.get("contract_fields_declared") or []
    unfilled = [f for f in declared if f not in result]
    rec("all declared output_contract fields present", not unfilled, unfilled[:10])

    # check catalog ids expected present
    catalog_ids = [c["check_id"] for c in policy.get("check_catalog") or []]
    present_ids = [c.get("check_id") for c in checks_list]
    if result.get("status") != "unable_to_judge":
        missing_ids = [cid for cid in catalog_ids if cid not in present_ids]
        rec("all declared checks present", not missing_ids, missing_ids)

    passed = sum(1 for c in checks if c["ok"])
    return {
        "verdict": "pass" if not failures else "review",
        "advisory": True,
        "checks": checks,
        "failed": failures,
        "passed": passed,
        "total": len(checks),
        "quote_bindings_reverified": quote_count,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Advisory read-back (always exit 0).")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = check_result(args.output, args.input, args.work)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("verdict=%s passed=%d/%d failed=%d"
              % (res["verdict"], res["passed"], res["total"], len(res["failed"])))
        for f in res["failed"]:
            print("  -", f)
        if args.work:
            try:
                C.write_json(pathlib.Path(args.work) / "readback.json", res)
            except Exception:  # noqa: BLE001
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
