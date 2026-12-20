#!/usr/bin/env python3
"""Read the delivered result.json back against the published rules.

A second reviewer runs this to confirm the deliverable is internally coherent:

  * the case contract's fields are all present, with the right `status` value;
  * every claim carries kind/evidence/source_id/location with a legal kind;
  * a `readable` claim is never backed by an anchor that failed re-verification;
  * every finding severity equals severity_matrix[finding_type][criticality];
  * uncertainties are explained, not silently dropped.

This is a *diagnostic*: it prints `clean` or `review` plus a list of problems and
always exits 0. It never edits the deliverable and never refuses it.

  python3 /skills/weekly-skill/scripts/result_check.py \
      --result /app/output/result.json --case /input/case.json \
      --report /app/work/readback.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import time

POLICY_REL = "resources/figure-policy.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read back result.json (advisory, exit 0).")
    ap.add_argument("--result", required=True)
    ap.add_argument("--case", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    contract_policy = policy["output_contract"]
    SEV = policy["severity_matrix"]

    problems = []
    warnings = []
    try:
        payload = json.loads(pathlib.Path(args.result).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        payload = {}
        problems.append(f"result.json 无法解析：{type(exc).__name__}: {exc}")

    case = {}
    if args.case and pathlib.Path(args.case).exists():
        try:
            case = json.loads(pathlib.Path(args.case).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            warnings.append("case.json 无法解析（不阻塞回读）")

    required_fields = list((case.get("output_contract") or {}).keys()) or \
        contract_policy["fallback_required_fields"]
    for field in required_fields:
        if field not in payload:
            problems.append(f"缺少契约字段：{field}")

    if case.get("case_id") and payload.get("case_id") != case.get("case_id"):
        problems.append(f"case_id 不一致：result={payload.get('case_id')} case={case.get('case_id')}")
    if payload.get("status") not in contract_policy["status_values"]:
        problems.append(f"status 非法：{payload.get('status')}")

    claims = payload.get("claims")
    if not isinstance(claims, list):
        problems.append("claims 不是数组")
        claims = []
    for idx, claim in enumerate(claims):
        cid = claim.get("claim_id") or f"claims[{idx}]"
        for key in contract_policy["claim_required_keys"]:
            if not str(claim.get(key) or "").strip():
                problems.append(f"{cid} 缺少必填键 {key}")
        if claim.get("kind") not in contract_policy["claim_kinds"]:
            problems.append(f"{cid} kind 非法：{claim.get('kind')}")
        if claim.get("kind") == "readable" and claim.get("anchor_status") not in \
                ("verified", "visual_anchored"):
            problems.append(f"{cid} 声明 readable，但锚点状态为 {claim.get('anchor_status')}")
    # nested claim_chain (same rule on the ledger view)
    chain = ((payload.get("result") or {}).get("claim_chain")) or []
    for entry in chain:
        if entry.get("kind") == "readable" and entry.get("anchor_status") not in \
                ("verified", "visual_anchored"):
            problems.append(f"{entry.get('claim_id')} 在 claim_chain 中声明 readable 但锚点未通过")

    findings = ((payload.get("result") or {}).get("consistency_findings")) or []
    for row in findings:
        ftype, crit = row.get("finding_type"), row.get("criticality")
        if ftype not in SEV or crit not in ("critical", "standard"):
            problems.append(f"{row.get('check_id')} 的 finding_type/criticality 非法：{ftype}/{crit}")
            continue
        expected = SEV[ftype][crit]
        if row.get("severity") != expected:
            problems.append(f"{row.get('check_id')} 严重度漂移：{row.get('severity')} != {expected}")
        basis = row.get("basis") or {}
        if not all(k in basis for k in ("field", "offending_value", "limit")):
            problems.append(f"{row.get('check_id')} 缺少归因依据 {{field, offending_value, limit}}")

    coverage = ((payload.get("result") or {}).get("coverage")) or {}
    for key in ("checks_coverage", "required_object_coverage"):
        value = coverage.get(key)
        if not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
            problems.append(f"coverage.{key} 非法：{value}")

    if not isinstance(payload.get("uncertainties"), list):
        problems.append("uncertainties 不是数组")
    else:
        for item in payload["uncertainties"]:
            if isinstance(item, dict) and not item.get("reason_zh"):
                warnings.append(f"uncertainty 缺少 reason_zh：{item}")

    if payload.get("status") == "answered" and coverage.get("missing_images"):
        problems.append("status=answered 但仍有未解析的必做图片")
    if payload.get("status") == "answered" and coverage.get("missing_tables"):
        problems.append("status=answered 但仍有未解析的必做表格")

    verdict = "clean" if not problems else "review"
    report = {
        "schema": "figure-interpretation-readback/v1",
        "result_path": str(args.result),
        "verdict": verdict,
        "problems": problems,
        "warnings": warnings,
        "counts": {"claims": len(claims), "findings": len(findings),
                   "uncertainties": len(payload.get("uncertainties") or [])},
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0; `review` is a re-check prompt, never a refusal",
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "verdict": verdict, "problems": len(problems),
                          "warnings": len(warnings), "elapsed_ms": report["elapsed_ms"]},
                         ensure_ascii=False))
    else:
        print(f"result_check: {verdict} problems={len(problems)} warnings={len(warnings)} "
              f"({report['elapsed_ms']} ms)")
        for p in problems[:20]:
            print("  - " + p)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
