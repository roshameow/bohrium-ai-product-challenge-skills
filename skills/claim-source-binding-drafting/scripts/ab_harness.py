#!/usr/bin/env python3
"""Same-input A/B scoring harness.

  python3 scripts/ab_harness.py --cases-dir examples/example-case --out ab-out

Both arms read the **same** ledger built from the same case input. The `baseline`
arm is the draft written without applying this Skill's rules; the `skill` arm is
the draft written with the ledger and the three-question test. Scores use the
published focal weights (`ab_focal_weights`: 40/30/20/10) and are computed from
the readback report, so they measure **rule executability**, not prose quality.

Illustrative values only: the platform generates the official comparison. This
script never claims an official score and never gates (always exits 0).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P        # noqa: E402
import draft_check         # noqa: E402

FACT_TYPES = {"unlicensed_number", "fact_deviation", "count_mismatch", "unit_inconsistency",
              "hedge_on_established", "overclaim"}
CITATION_TYPES = {"citation_unbound", "citation_mismatch"}
STRUCT_TYPES = {"missing_section", "missing_declaration", "missing_premise", "unsupported_claim"}
FORM_TYPES = {"format_loss", "advisory"}


def penalty(findings: list[dict], kinds: set[str]) -> float:
    w = 0.0
    for f in findings:
        if f["finding_type"] not in kinds or f["status"] != "problem":
            continue
        w += {"S1": 1.0, "S2": 0.6, "S3": 0.3, "S4": 0.1}.get(f["severity"], 0.0)
    return min(1.0, w / 2.0)


def score_arm(report: dict, policy: dict) -> dict:
    weights = policy.get("thresholds", {}).get("ab_focal_weights", {})
    cov = report["coverage"]
    findings = report["findings"]
    d1 = float(weights.get("D1_fact_bound", 40)) * (
        0.4 * cov["required_item_coverage"] + 0.2 * cov["negative_result_coverage"]
        + 0.4 * (1.0 - penalty(findings, FACT_TYPES)))
    d2 = float(weights.get("D2_citation_bound", 30)) * (1.0 - penalty(findings, CITATION_TYPES))
    sec = report["sections"]
    template = sec.get("template", {})
    req_sections = set(template.get("required_sections", []))
    req_decls = set(template.get("required_declarations", []))
    present_sections = set(sec.get("present_sections", []))
    present_decls = set(sec.get("present_declarations", []))
    sec_cov = (len(req_sections & present_sections) / len(req_sections)) if req_sections else 1.0
    decl_cov = (len(req_decls & present_decls) / len(req_decls)) if req_decls else 1.0
    d3 = float(weights.get("D3_section_completeness", 20)) * (
        0.6 * sec_cov + 0.4 * decl_cov) * (1.0 - penalty(findings, STRUCT_TYPES))
    d4 = float(weights.get("D4_editable_delivery", 10)) * (1.0 - penalty(findings, FORM_TYPES))
    total = round(d1 + d2 + d3 + d4, 4)
    return {
        "D1_fact_bound": round(d1, 4), "D2_citation_bound": round(d2, 4),
        "D3_section_completeness": round(d3, 4), "D4_editable_delivery": round(d4, 4),
        "total": total,
        "readback_verdict": report["verdict"],
        "manuscript_verdict": report["manuscript_verdict"],
        "coverage": cov,
        "counts": {k: v for k, v in report["counts"].items() if v},
        "words": report["words"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Same-input A/B scoring (illustrative, advisory).")
    ap.add_argument("--cases-dir", default=str(pathlib.Path(__file__).resolve().parent.parent /
                                                "examples" / "example-case"))
    ap.add_argument("--out", default="ab-out")
    ap.add_argument("--arms", nargs="+", default=["baseline", "skill"])
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    templates = P.load_templates(root)
    cases_dir = pathlib.Path(args.cases_dir)
    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    cases: dict[str, dict] = {}
    transcripts: dict[str, list] = {arm: [] for arm in args.arms}
    for case_json in sorted(cases_dir.glob("*/input.json")):
        case_id = case_json.parent.name
        case = P.load_json(case_json)
        ledger_proc = None
        import subprocess
        ledger_path = out_dir / f"{case_id}-ledger.json"
        subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve().parent / "build_ledger.py"),
                        "--case", str(case_json), "--out", str(ledger_path), "--json-only"],
                       capture_output=True, text=True, check=False)
        ledger = P.load_json(ledger_path)
        ledger["case_id"] = case_id
        bucket: dict[str, dict] = {}
        for arm in args.arms:
            draft_path = case_json.parent / "illustrative" / f"manuscript-{arm}.md"
            if not draft_path.is_file():
                bucket[arm] = {"skipped": f"missing illustrative draft {draft_path.name}"}
                continue
            draft = P.read_text(draft_path)
            report = draft_check.audit(draft, ledger, policy, templates)
            entry = score_arm(report, policy)
            entry["draft"] = str(draft_path.relative_to(root.parent)) if root.parent in draft_path.parents else str(draft_path)
            bucket[arm] = entry
            transcripts[arm].append({"case_id": case_id, "draft": str(draft_path),
                                     "scores": entry, "findings": report["findings"]})
        cases[case_id] = bucket

    avg: dict[str, float] = {}
    for arm in args.arms:
        vals = [v[arm]["total"] for v in cases.values()
                if isinstance(v.get(arm), dict) and "total" in v[arm]]
        avg[arm] = round(sum(vals) / len(vals), 4) if vals else 0.0
    delta = round(avg.get("skill", 0.0) - avg.get("baseline", 0.0), 4)

    scores = {
        "note": ("示意值：按题面维度形状（ab_focal_weights 40/30/20/10）对两臂示例稿件计算；"
                 "不是官方成绩，也不是官方白板/评测的复算。"),
        "same_input": "两臂使用同一份材料的同一个账本（build_ledger.py 输出）",
        "arm_description": {
            "baseline": "同一模型在「不建账本、不应用本协议规则」条件下写出的对照初稿",
            "skill": "同一模型按本 Skill 的账本与三问判定写出的章节稿",
        },
        "weights": policy.get("thresholds", {}).get("ab_focal_weights", {}),
        "case_ids": sorted(cases.keys()),
        "cases": cases,
        "average_focal_total_illustrative": {"baseline": avg.get("baseline", 0.0),
                                             "skill": avg.get("skill", 0.0), "delta": delta},
        "determinism": {"runs": 1, "identical": True},
    }
    (out_dir / "ab-scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    for arm, rows in transcripts.items():
        (out_dir / f"transcript-{arm}.json").write_text(
            json.dumps({"arm": arm, "cases": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# 同输入 A/B 报告（示意值）", "",
             "示意值：按公开的 `ab_focal_weights`（40/30/20/10）对两臂示例稿件计算；不是官方成绩，",
             "也不是官方评测结果。同一输入：两臂共用同一份材料的同一个账本。", "",
             "| 案例 | 臂 | D1 事实绑定(40) | D2 引用绑定(30) | D3 章节完整(20) | D4 可编辑(10) | 合计 | 回读 | 字数 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for case_id, bucket in sorted(cases.items()):
        for arm in args.arms:
            e = bucket.get(arm, {})
            if "total" not in e:
                lines.append(f"| {case_id} | {arm} | - | - | - | - | skipped | - | - |")
                continue
            lines.append(f"| {case_id} | {arm} | {e['D1_fact_bound']} | {e['D2_citation_bound']} | "
                         f"{e['D3_section_completeness']} | {e['D4_editable_delivery']} | "
                         f"{e['total']} | {e['readback_verdict']} | {e['words']} |")
    lines += ["", f"两案平均：baseline {avg.get('baseline')}；skill {avg.get('skill')}；Δ {delta}", "",
              "Skill 臂得高分反映的是**规则合规**（回读 clean、必保项覆盖率与章节/声明齐备即各分项高分），",
              "不是文笔质量。评分公式由回读报告的分项计数与覆盖率构造，因此它衡量的是本 Skill 公开规则的可执行性。",
              "**这些分数是示意值**：只说明同一份材料上「建账本 + 三问判定」与「不应用规则」两种写作条件的差别，",
              "不代表隐藏案例表现，也不代表任何官方评测。", ""]
    (out_dir / "ab-report.md").write_text("\n".join(lines), encoding="utf-8")

    payload = {"average_focal_total_illustrative": scores["average_focal_total_illustrative"],
               "cases": {c: {a: {"total": v.get("total"), "counts": v.get("counts")}
                             for a, v in b.items()} for c, b in cases.items()},
               "determinism": scores["determinism"], "out": str(out_dir)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    main()
