#!/usr/bin/env python3
"""Statement row → closure matrix (advisory, exit 0).

Every row of the statement's 提交材料 / 输出要求 / 提交说明 tables, the 评分维度 rows, the
"Concrete editable presentation task" paragraph and the Harbor runtime contract is checked
against machine-readable markers in the candidate package and in the already-published
same-family work used as the `base` comparison.

Usage:
  python3 tests/gap_matrix.py [--base-dir <published base package>] [--out <json>] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
sys.dont_write_bytecode = True

BASE_DEFAULT = Path("/Users/" + "wen" + "liu" + "/boer/public/bohrium-ai-product-challenge-skills/skills/"
                    "academic-presentation-template-adaptation")

ROWS: list[dict] = [
    # 提交材料 table
    {"row": "M1", "table": "提交材料", "text": "Skill 本体：SKILL.md 写清用途、适用条件、调用方式、输入输出和异常处理",
     "markers": [("SKILL.md", "Runtime contract"), ("SKILL.md", "Workflow"), ("SKILL.md", "Output contract"),
                 ("SKILL.md", "Failure handling")]},
    {"row": "M2", "table": "提交材料", "text": "运行必需的脚本与资源：写清版本、安装方式、路径、来源和使用条件",
     "markers": [("README.md", "dependencies"), ("README.md", "install"), ("README.md", "optional host tools"),
                 ("resources/deck-policy.json", "single_source_of_constants")]},
    {"row": "M3", "table": "提交材料", "text": "使用与方法说明：完整调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理、自查方法",
     "markers": [("README.md", "Minimal call flow"), ("README.md", "Key methods"), ("README.md", "Limits"),
                 ("README.md", "Self-check commands")]},
    {"row": "M4", "table": "提交材料", "text": "最小调用示例：至少一组输入、调用方式和示意输出，示意输出标明为示例",
     "markers": [("examples/README.md", "synthetic"), ("examples/README.md", "illustrative"),
                 ("examples/example-case/EX01/illustrative/result-skill.json", "_illustrative_notice")]},
    # 输出要求 table
    {"row": "O1", "table": "输出要求", "text": "可编辑演示文件：页级结构、主张、图表、讲稿/备注和模板结果",
     "markers": [("SKILL.md", "presentation.pptx"), ("SKILL.md", "slide-plan.json"), ("SKILL.md", "speaker-notes.json"),
                 ("SKILL.md", "figure-migration")]},
    {"row": "O2", "table": "输出要求", "text": "页级证据映射：每页内容对应论文图、表、章节或数据；引用准确",
     "markers": [("SKILL.md", "evidence-map.json"), ("SKILL.md", "page-gold-standard.json"),
                 ("SKILL.md", "verbatim"), ("SKILL.md", "locator")]},
    {"row": "O3", "table": "输出要求", "text": "渲染与版本记录：源文件、导出件、字体/模板和修改记录",
     "markers": [("SKILL.md", "render-manifest.json"), ("SKILL.md", "presentation.pdf"), ("SKILL.md", "previews"),
                 ("SKILL.md", "notes master")]},
    # 提交说明
    {"row": "S1", "table": "提交说明", "text": "好任务：这道题解决什么真实问题，为什么值得做",
     "markers": [("SUBMISSION.md", "好任务")]},
    {"row": "S2", "table": "提交说明", "text": "好作品：方案怎么用、关键流程、输入输出和适用条件",
     "markers": [("SUBMISSION.md", "好作品"), ("SUBMISSION.md", "关键机制")]},
    {"row": "S3", "table": "提交说明", "text": "好效果：有无对比，效果如何",
     "markers": [("SUBMISSION.md", "好效果"), ("SUBMISSION.md", "确定性 A/B")]},
    # GitHub link
    {"row": "G1", "table": "GitHub 公开链接", "text": "提交目录根路径放置 GITHUB_URL.txt，第一行写 GitHub 链接",
     "markers": [("GITHUB_URL.txt", "https://github.com/")]},
    # 评分维度
    {"row": "D1", "table": "评分维度", "text": "实际效果 40：主线成立、结果正确、完整、可核验（六类要素覆盖）",
     "markers": [("SKILL.md", "figure-explanation"), ("SKILL.md", "main_line"), ("SKILL.md", "export_render"),
                 ("SKILL.md", "abstention")]},
    {"row": "D2", "table": "评分维度", "text": "使用增益 25：同输入、同模板、同版本下质量与效率增益可验证",
     "markers": [("scripts/ab_harness.py", "input_signature"), ("scripts/ab_harness.py", "gain_verifiability"),
                 ("examples/README.md", "baseline")]},
    {"row": "D3", "table": "评分维度", "text": "创新增益 15：图表定位、模板占位符约束、备注分离生成等新能力与证据",
     "markers": [("SKILL.md", "verified_moved"), ("SKILL.md", "schematic"), ("SKILL.md", "bounding box"),
                 ("SKILL.md", "single source")]},
    {"row": "D4", "table": "评分维度", "text": "可靠体验 10：触发、稳定性、异常处置（图不可提取/公式图片/PDF 加密/占位符不足/字体缺失/页数超限）",
     "markers": [("SKILL.md", "requires_ocr"), ("SKILL.md", "pdf_encrypted"), ("SKILL.md", "Placeholder shortage"),
                 ("SKILL.md", "Fonts missing"), ("SKILL.md", "Slide count over limit")]},
    {"row": "D5", "table": "评分维度", "text": "生态贡献 10：文档完整、资源可复用、可分享的案例与方法",
     "markers": [("README.md", "Reuse"), ("resources/deck-protocol.md", "Second reviewer procedure"),
                 ("resources/figure-migration-guide.md", "Migration states")]},
    # Concrete editable presentation task
    {"row": "C1", "table": "具体交付任务", "text": "actual master/layout-based editable template must really be used",
     "markers": [("SKILL.md", "masters, layouts, themes"), ("SKILL.md", "byte-identical"),
                 ("resources/deck-protocol.md", "Preserved parts")]},
    {"row": "C2", "table": "具体交付任务", "text": "fixed audience/time/slide count constraints are read from the case",
     "markers": [("scripts/ingest.py", "duration_minutes"), ("scripts/ingest.py", "slide_count"),
                 ("SKILL.md", "slide count is obeyed")]},
    {"row": "C3", "table": "具体交付任务", "text": "full-source and uncertainty rules: graded abstention output",
     "markers": [("SKILL.md", "not_stated_in_source"), ("resources/deck-protocol.md", "not_stated_in_source"),
                 ("scripts/plan.py", "abstention")]},
]

T_ROWS = [
    ("T1", "创建 /app/submission/SKILL.md 与所需文本资源；合法 name/description frontmatter",
     [("SKILL.md", "name: paper-to-academic-deck-ledger"), ("SKILL.md", "description:")]),
    ("T2", "不提交预写答案或正式测试输出",
     [("examples/README.md", "not official"), ("examples/README.md", "synthetic")]),
    ("T3", "评测方把 Skill 装到 /skills/weekly-skill，并在固定案例上运行官方 Harness",
     [("SKILL.md", "/skills/weekly-skill/"), ("README.md", "/skills/weekly-skill/")]),
    ("T4", "运行期输入是 /input/case.json 与 task.md；读实际文件而非按标签假设",
     [("SKILL.md", "/input/case.json"), ("scripts/ingest.py", "case.json")]),
    ("T5", "在 /app/work 工作；最终结果与可编辑产物在 /app/output，含全部 output_contract 字段与 case_id",
     [("SKILL.md", "/app/work"), ("SKILL.md", "output_contract"), ("scripts/result.py", "compose_result")]),
    ("T6", "包含诚实的 status、来源、不确定性与变更记录",
     [("scripts/result.py", "uncertainties"), ("scripts/result.py", "changes"), ("SKILL.md", "complete, partial, failed")]),
    ("T7", "可编辑 Office/幻灯片产物应附真实渲染 PDF/PNG 预览",
     [("scripts/render.py", "presentation.pdf"), ("scripts/render.py", "png"), ("SKILL.md", "parity")]),
    ("T8", "部分结果必须说明其限制",
     [("scripts/result.py", "limitations"), ("SKILL.md", "partial")]),
    ("T9", "不编造缺失的软件状态或科学数据",
     [("SKILL.md", "never fabricated"), ("resources/deck-protocol.md", "never fabricated")]),
    ("T10", "64 次模型请求、900 秒、每次回复 16384 tokens",
     [("resources/deck-policy.json", "max_model_requests_per_case"), ("resources/deck-policy.json", "max_case_seconds"),
      ("resources/deck-policy.json", "max_response_tokens")]),
    ("T11", "平台固定 3 案例 × 3 重复；比较由平台提供/生成",
     [("resources/deck-policy.json", "cases_per_condition"), ("resources/deck-policy.json", "repetitions_per_condition")]),
    ("T12", "≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接",
     [("scripts/precheck.py", "file count"), ("scripts/precheck.py", "total bytes"), ("scripts/precheck.py", "symlink")]),
    ("T13", "运行期产物可以是二进制，独立于最终 JSON 有效性保留",
     [("SKILL.md", "Runtime artifacts"), ("README.md", "binary")]),
    ("T14", "实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据",
     [("SKILL.md", "only ground truth"), ("resources/deck-protocol.md", "only ground truth")]),
]

for rid, text, markers in T_ROWS:
    ROWS.append({"row": rid, "table": "Harbor 技术提交约定", "text": text, "markers": markers})


def evaluate(root: Path, row: dict) -> dict:
    hits, misses = [], []
    for rel, marker in row["markers"]:
        p = root / rel
        if not p.is_file():
            misses.append(f"{rel} missing")
            continue
        if marker in p.read_text(encoding="utf-8"):
            hits.append(f"{rel}:{marker[:24]}")
        else:
            misses.append(f"{rel} lacks {marker[:40]}")
    return {"closed": not misses, "hits": hits, "misses": misses}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-dir", default=str(BASE_DEFAULT))
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    base_dir = Path(args.base_dir)
    # candidate CRLF/space-tolerant marker for the example fixture
    rows_out = []
    cand_closed = 0
    base_closed = 0
    base_available = base_dir.is_dir()
    for row in ROWS:
        r = dict(row)
        cand = evaluate(PKG, r)
        r["candidate"] = "closed" if cand["closed"] else "open"
        r["candidate_detail"] = cand["misses"][:3]
        if base_available:
            b = evaluate(base_dir, r)
            r["base"] = "closed" if b["closed"] else "open"
            r["base_detail"] = b["misses"][:3]
            base_closed += 1 if b["closed"] else 0
        else:
            r["base"] = "unavailable"
            r["base_detail"] = [f"base package not found at {base_dir}"]
        cand_closed += 1 if cand["closed"] else 0
        rows_out.append(r)
    summary = {"rows": len(rows_out), "candidate_closed": cand_closed,
               "base_closed": base_closed if base_available else None,
               "base_available": base_available, "base_dir": str(base_dir),
               "open_rows": [r["row"] for r in rows_out if r["candidate"] == "open"]}
    report = {"schema": "gap-matrix/v1", "summary": summary, "rows": rows_out,
              "note_zh": "base 是已发布的同族作品（学术 PPT 模板适配，70.0），不是本题提交；base 未闭合只说明"
                         "同族作品覆盖了模板/编译侧的一般条目，不覆盖本题新增的页级金标准、弃权、图表迁移与数值审计。"}
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"gap_matrix: candidate {cand_closed}/{len(rows_out)} closed; "
              f"base {base_closed if base_available else 'n/a'}/{len(rows_out)} closed")
        for r in rows_out:
            if r["candidate"] != "closed":
                print(f"  OPEN {r['row']}: {r['candidate_detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
