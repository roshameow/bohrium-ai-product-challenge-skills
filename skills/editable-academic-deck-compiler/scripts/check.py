#!/usr/bin/env python3
"""check.py -- advisory whole-bundle check: merge every stage's findings into one record.

  python3 scripts/check.py --work /app/work --output /app/output --stage bundle
  python3 scripts/check.py --work /app/work --output /app/output --stage plan

Advisory only: it prints diagnostics and always exits 0 (rule A06). Findings get a
severity derived from severity_matrix[finding_type][criticality] -- never assigned
freely -- and graded abstentions (pending_recheck / not_checked) stay visible in the
record instead of being converted into a verdict.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402


def collect(work: pathlib.Path, stage: str) -> dict:
    policy = dc.load_policy()
    items = next((i["criticality"] for i in policy.get("compliance_items", [])), "standard")
    sources = {
        "plan": [("plan-issues.json", "plan_issues")],
        "build": [("build-issues.json", "build_issues")],
        "bundle": [("plan-issues.json", "plan_issues"), ("build-issues.json", "build_issues"),
                   ("numeric-audit.json", "numeric_conflicts"), ("validation-report.json", "validation"),
                   ("evidence-map.json", "evidence"), ("render-manifest.json", "render")],
    }
    findings: list[dict] = []
    skipped: list[dict] = []
    for name, kind in sources.get(stage, sources["bundle"]):
        payload = dc.read_json(work / name, None)
        if payload is None:
            skipped.append({"file": name, "reason": "not produced yet in this stage"})
            continue
        if kind == "plan_issues":
            for issue in payload.get("issues", []):
                findings.append(_finding(policy, issue.get("finding_type") or "advisory",
                                         "A4" if issue.get("page") else "A1",
                                         issue.get("field"), issue.get("value"),
                                         issue.get("limit"), locator="page %s" % issue.get("page"),
                                         source=name))
        elif kind == "build_issues":
            for issue in payload.get("issues", []):
                findings.append(_finding(policy, issue.get("finding_type") or "overflow_or_clip",
                                         "C17", issue.get("field"), issue.get("value"),
                                         issue.get("limit"), locator="box %s" % issue.get("box"),
                                         source=name))
        elif kind == "numeric_conflicts":
            for row in payload.get("conflicts", []):
                scope = row.get("scope") or ("page" if str(row.get("locator", ""))
                                             .startswith("page:") else "material_source")
                item = _finding(policy, row.get("derived_finding_type") or "value_mismatch",
                                row.get("binds_to", "C2"), row.get("check_id"),
                                row.get("observed"), row.get("limit"),
                                locator=row.get("locator"), source=name,
                                criticality_override="standard" if scope == "material_source"
                                else None)
                item["scope"] = scope
                item["counts_toward_deck_verdict"] = scope == "page"
                findings.append(item)
        elif kind == "validation":
            for row in payload.get("findings", []):
                findings.append(_finding(policy, row.get("finding_type") or "advisory",
                                         "C14" if row.get("check") == "flattened_page" else "C13",
                                         row.get("check"), row.get("value"), row.get("limit"),
                                         locator="page %s" % row.get("page"), source=name))
        elif kind == "evidence":
            for page in payload.get("pages", []):
                for ref in page.get("references", []):
                    if ref.get("state") in ("misplaced", "not_found", "unverifiable", "pending_recheck"):
                        findings.append(_finding(policy, "unsupported_claim", "C2",
                                                 "quote_check:" + ref.get("state"),
                                                 ref.get("quote", "")[:60], "verified",
                                                 locator=ref.get("locator"), source=name,
                                                 confirmed=ref.get("state") != "pending_recheck"))
        elif kind == "render":
            for row in payload.get("font_substitution_findings", []):
                findings.append(_finding(policy, "font_substitution", "C15",
                                         "pdf_ink_ratio/font_faithful_ratio",
                                         row.get("basis", {}).get("value"),
                                         row.get("basis", {}).get("limit"),
                                         locator="page %s" % row.get("page"), source=name))
    weights = {"S1": 0, "S2": 0, "S3": 0, "S4": 0}
    for finding in findings:
        if finding.get("counts_toward_deck_verdict") is False:
            continue
        if finding["severity"] in weights and finding["severity_confirmed"]:
            weights[finding["severity"]] += 1
    finding_index = sum(policy.get("severity_levels", {}).get(s, {}).get("weight", 0) * n
                        for s, n in weights.items())
    return {"schema": "editable-academic-deck-advisory/v1", "stage": stage,
            "policy_sha256": dc.policy_sha256(), "issue_count": len(findings),
            "findings": findings, "severity_counts": weights, "finding_index": finding_index,
            "skipped": skipped,
            "expectation_note_zh": ("所有脚本都是顾问层：本文件只记录可核对的判断，"
                                   "没有 --strict 门槛，也不因此拒答任何输入。"),
            "supported_finding_bases": sorted({f["basis"]["field"] for f in findings})}


def _finding(policy: dict, finding_type: str, item_id: str, field, value, limit,
             locator: str, source: str, confirmed: bool = True,
             criticality_override: str | None = None) -> dict:
    criticality = criticality_override or next(
        (i["criticality"] for i in policy.get("compliance_items", [])
         if i["item_id"] == item_id), "standard")
    severity = dc.derive_severity(policy, finding_type, criticality, confirmed)
    return {"item_id": item_id, "finding_type": finding_type,
            "severity": severity["severity"], "severity_weight": severity["severity_weight"],
            "severity_confirmed": severity["severity_confirmed"],
            "derivation": severity["derivation"],
            "basis": {"field": field, "value": value, "limit": limit},
            "locator": locator, "source_file": source}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Advisory bundle check (always exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--stage", default="bundle", choices=["plan", "build", "bundle"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        attached = collect(pathlib.Path(args.work), args.stage)
    except Exception as exc:                              # noqa: BLE001
        attached = {"stage": args.stage, "issue_count": None,
                    "error": "%s: %s" % (type(exc).__name__, exc)}
    dc.write_json(pathlib.Path(args.work) / "advisory.json", attached)
    summary = {"stage": attached.get("stage"), "issues": attached.get("issue_count"),
               "severity": attached.get("severity_counts"),
               "finding_index": attached.get("finding_index"),
               "skipped": len(attached.get("skipped") or [])}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "check: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
