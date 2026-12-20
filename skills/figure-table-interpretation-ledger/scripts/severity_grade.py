#!/usr/bin/env python3
"""Derive severity and grade from the published policy, never freely assigned.

Two independent things are computed here and never mixed:

  A. `interpretation_verdict` - how well THIS interpretation is closed.
     clean | review. `review` is a re-check prompt, never a refusal.

  B. `run_status` - the case's own contract status
     (answered | partial | insufficient_evidence | input_error), decided by the
     required-object coverage and by the input contract, not by the findings.

The script re-derives every severity from `severity_matrix[finding_type]
[criticality]` and flags any row that drifted. Exit code is always 0.

  python3 /skills/weekly-skill/scripts/severity_grade.py \
      --findings /app/work/findings.json --probe /app/work/probe.json \
      --out /app/work/grade.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import time

POLICY_REL = "resources/figure-policy.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Derive severity and grade (advisory, exit 0).")
    ap.add_argument("--findings", required=True)
    ap.add_argument("--probe", default=None)
    ap.add_argument("--spec", default=None)
    ap.add_argument("--case-error", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    SEV = policy["severity_matrix"]
    WEIGHTS = policy["severity_weights"]
    grading = policy["grading"]

    findings = json.loads(pathlib.Path(args.findings).read_text(encoding="utf-8"))
    probe = json.loads(pathlib.Path(args.probe).read_text(encoding="utf-8")) if args.probe else {}
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8")) if args.spec and \
        pathlib.Path(args.spec).exists() else {}

    rows = findings.get("findings", [])
    drift = []
    for row in rows:
        expected = SEV[row["finding_type"]][row["criticality"]]
        if row.get("severity") != expected:
            drift.append({"check_id": row["check_id"], "declared": row.get("severity"),
                          "derived": expected})
        row["severity"] = expected
        row["severity_weight"] = WEIGHTS[expected]
        row["severity_confirmed"] = True

    counts = {level: sum(1 for r in rows if r["severity"] == level)
              for level in policy["severity_levels"]}
    finding_index = sum(r["severity_weight"] for r in rows)
    coverage = findings.get("coverage", 0.0)

    # ---- required-object coverage (scope contract, independent of findings) ----
    required_images = probe.get("required_images", [])
    required_tables = probe.get("required_tables", [])
    parsed_images, parsed_tables = set(), set()
    for obj in spec.get("objects", []) or []:
        if obj.get("file"):
            parsed_images.add(pathlib.PurePosixPath(str(obj["file"])).name.lower())
        if obj.get("table_id"):
            parsed_tables.add(str(obj["table_id"]))
    for table in spec.get("tables", []) or []:
        if table.get("table_id"):
            parsed_tables.add(str(table["table_id"]))
    for sig in spec.get("significance", []) or []:
        pass
    missing_images = [f for f in required_images
                      if pathlib.PurePosixPath(f).name.lower() not in parsed_images]
    missing_tables = [t for t in required_tables if str(t) not in parsed_tables]
    required_total = len(required_images) + len(required_tables)
    required_done = required_total - len(missing_images) - len(missing_tables)
    object_coverage = (required_done / required_total) if required_total else 1.0

    # ---- element-level coverage: judged elements vs declared ----
    element_total = 1
    for key in ("axes", "series", "points", "error_bars", "significance", "scale_bars",
                "panels", "tables", "claims", "legend_entries"):
        element_total += len(spec.get(key, []) or [])

    # ---------------------------------------------------------- A: verdict
    interpretation_verdict = "clean"
    reasons = []
    if findings.get("pending", 0) or missing_images or missing_tables or \
            probe.get("unprovided_figure_gaps"):
        interpretation_verdict = "review"
        if findings.get("pending", 0):
            reasons.append(f"{findings['pending']} 项检查待复核")
        if missing_images:
            reasons.append(f"图片未解析：{missing_images}")
        if missing_tables:
            reasons.append(f"表格未解析：{missing_tables}")
        if probe.get("unprovided_figure_gaps"):
            reasons.append(f"未提供像素的图注缺口 {len(probe['unprovided_figure_gaps'])} 项")
    if counts["S1"] or counts["S2"]:
        interpretation_verdict = "review"
        reasons.append(f"存在 S1×{counts['S1']} / S2×{counts['S2']}")

    # ---------------------------------------------------------- B: run status
    if args.case_error or (probe and probe.get("case_loaded") is False):
        run_status = "input_error"
        status_reason = f"输入契约不可解析：{args.case_error or probe.get('case_error')}"
    elif coverage < grading["overall_coverage_min"] or not probe.get("sources"):
        run_status = "insufficient_evidence"
        status_reason = (f"覆盖度 {coverage:.3f} < {grading['overall_coverage_min']}，"
                         f"或材料不可读")
    elif missing_images or missing_tables:
        run_status = "partial"
        status_reason = (f"必做对象未全部解析（图片缺 {len(missing_images)}、表格缺 "
                         f"{len(missing_tables)}），其余已解析并注明限制")
    else:
        run_status = "answered"
        status_reason = "必做对象均已解析，读数有证据"

    out = {
        "schema": "figure-interpretation-grade/v1",
        "policy_schema": policy["schema_version"],
        "policy_sha256": hashlib.sha256((skill_root / POLICY_REL).read_bytes()).hexdigest(),
        "severity_counts": counts,
        "finding_index": finding_index,
        "finding_index_formula": grading["element_index_formula"],
        "severity_drift": drift,
        "coverage": coverage,
        "coverage_formula": grading["coverage_formula"],
        "required_objects": {"images": required_images, "tables": required_tables,
                             "parsed_images": sorted(parsed_images),
                             "parsed_tables": sorted(parsed_tables),
                             "missing_images": missing_images, "missing_tables": missing_tables,
                             "object_coverage": round(object_coverage, 4)},
        "element_total": element_total - 1,
        "interpretation_verdict": interpretation_verdict,
        "interpretation_verdict_zh": grading["verdict_zh"][interpretation_verdict],
        "verdict_reasons": reasons,
        "run_status": run_status,
        "run_status_zh": policy["status_mapping_zh"][run_status],
        "status_reason": status_reason,
        "gaps": {
            "unprovided_figure_gaps": probe.get("unprovided_figure_gaps", []),
            "missing_required_images": missing_images,
            "missing_required_tables": missing_tables,
            "note_zh": "scope 内未解析的对象是缺口；只在文字里出现、未给像素的图是“未提供的缺口”，"
                       "两者都列出，都不构造内容。",
        },
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0; a status is an output, never a gate",
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "severity": counts, "coverage": coverage,
                          "object_coverage": out["required_objects"]["object_coverage"],
                          "verdict": interpretation_verdict, "status": run_status,
                          "drift": len(drift), "out": args.out,
                          "elapsed_ms": out["elapsed_ms"]}, ensure_ascii=False))
    else:
        print(f"severity_grade: {counts} index={finding_index} coverage={coverage:.3f} "
              f"verdict={interpretation_verdict} status={run_status} drift={len(drift)}")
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
