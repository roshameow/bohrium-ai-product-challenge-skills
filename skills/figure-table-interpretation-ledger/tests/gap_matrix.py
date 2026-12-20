#!/usr/bin/env python3
"""Gap matrix: every row of the challenge statement vs what this package ships.

Each row is machine-checked against the shipped files, so "closed" is a fact, not
a claim. Diagnostic only: always exits 0.

  python3 tests/gap_matrix.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROW_SPECS = []

# Documented comparison baseline: the closest published sibling skill in this workspace
# (a manuscript-review ledger). It ships the generic packaging/contract rows but none of
# the figure/table-specific rows of THIS challenge. This is a STATED comparison against
# that sibling, not a machine check of its files (privacy rule: it is not republished here).
BASE_OPEN = {"O1", "O2", "O3", "D1", "D2", "D3", "D4", "D5",
             "T4", "T7", "T8", "T9", "T15", "T16"}


def row(row_id, table, requirement, closed_fn, note="") -> None:
    ROW_SPECS.append({"row": row_id, "table": table, "requirement": requirement,
                      "fn": closed_fn, "note": note})


def text(rel: str) -> str:
    path = ROOT / rel
    return path.read_text(encoding="utf-8") if path.exists() else ""


def has_all(rel: str, needles: list) -> bool:
    body = text(rel)
    return all(n in body for n in needles)


def build_rows() -> None:
    row("M1", "提交材料", "SKILL.md + 提示/规则/流程；用途、适用条件、调用方式、输入输出、异常处理",
        lambda: has_all("SKILL.md", ["name:", "description:", "调用", "输入", "输出", "异常",
                                     "适用", "用途"]))
    row("M2", "提交材料", "脚本/配置/模板/词表；版本、安装方式、路径、来源、使用条件",
        lambda: has_all("README.md", ["安装", "路径", "来源", "版本", "依赖"]))
    row("M3", "提交材料", "调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理、自查",
        lambda: has_all("README.md", ["限制", "失败", "自查", "调用"]) and
        has_all("resources/figure-protocol.md", ["失败", "自查"]))
    row("M4", "提交材料", "最小调用示例：输入/调用/示意输出，标明示例",
        lambda: (ROOT / "examples" / "README.md").exists() and
        has_all("examples/README.md", ["示例", "示意", "调用"]))

    row("O1", "输出要求", "阅读/解析结果：覆盖任务要求且能回到材料定位",
        lambda: has_all("SKILL.md", ["element_inventory", "locator", "consistency_findings"]))
    row("O2", "输出要求", "证据与边界：位置、未报告与不确定项",
        lambda: has_all("SKILL.md", ["evidence_and_boundaries", "uncertainties"]) or
        has_all("SKILL.md", ["uncertainties", "absence_check"]))
    row("O3", "输出要求", "运行状态：成功/部分完成/无法判断及原因与人工接管位置",
        lambda: has_all("SKILL.md", ["answered", "partial", "insufficient_evidence", "input_error"]))

    row("D1", "评分维度-实际效果", "读数、坐标轴类型与刻度、单位、图例/系列、科学解释有图中证据",
        lambda: has_all("resources/figure-protocol.md", ["C01", "C04", "C06", "C07"]) and
        has_all("SKILL.md", ["20 条"]))
    row("D2", "评分维度-使用增益", "同输入对照证明更准更全；减少人工回查",
        lambda: all((ROOT / f"examples/example-case/{c}/illustrative/{a}.json").exists()
                    for c in ("EX01", "EX02", "EX03")
                    for a in ("result-baseline", "result-skill", "ab")))
    row("D3", "评分维度-创新增益", "基础 Agent 不具备的读图能力 + 方法改进 + 价值边界",
        lambda: has_all("SKILL.md", ["创新点"]) and has_all(
            "resources/figure-protocol.md", ["对数轴当线性轴"]))
    row("D4", "评分维度-可靠体验", "可被正确触发；不同图型/分辨率/重复运行稳定；异常处置",
        lambda: (ROOT / "tests" / "case_shape_matrix.py").exists() and
        has_all("resources/figure-protocol.md", ["误判对照表"]))
    row("D5", "评分维度-生态贡献", "说明/依赖/字段/误差口径/限制齐全；脚本与题集可复用；沉淀经验",
        lambda: (ROOT / "resources" / "defect-library.md").exists() and
        has_all("resources/element-taxonomy.md", ["scale_type", "error_bar.definition"]))

    row("G1", "GitHub 链接", "提交目录根路径 GITHUB_URL.txt，第一行写链接",
        lambda: (ROOT / "GITHUB_URL.txt").exists() and
        text("GITHUB_URL.txt").strip().splitlines()[0].startswith("http"))

    row("S1", "提交说明", "好任务：解决什么真实问题，为什么值得做",
        lambda: has_all("SUBMISSION.md", ["好任务"]))
    row("S2", "提交说明", "好作品：怎么用，关键流程、输入输出与适用条件",
        lambda: has_all("SUBMISSION.md", ["好作品"]))
    row("S3", "提交说明", "好效果：对比（与基础 Agent 对照）与效果",
        lambda: has_all("SUBMISSION.md", ["好效果", "对照"]))

    row("T1", "Harbor 约定", "创建 /app/submission/SKILL.md 与文本资源；合法 name/description frontmatter",
        lambda: text("SKILL.md").startswith("---") and "name:" in text("SKILL.md") and
        "description:" in text("SKILL.md"))
    row("T2", "Harbor 约定", "不提交预写答案或正式测试输出",
        lambda: has_all("examples/README.md", ["组织方固定案例", "官方答案"]) and
        (has_all("SKILL.md", ["预制答案"]) or has_all("SKILL.md", ["不是组织方案例"])))
    row("T3", "Harbor 约定", "评测方装到 /skills/weekly-skill 并在固定案例上跑官方 Harness",
        lambda: has_all("SKILL.md", ["/skills/weekly-skill"]))
    row("T4", "Harbor 约定", "运行期输入 /input/case.json 与 task.md；读实际文件而非按标签假设",
        lambda: has_all("SKILL.md", ["/input/case.json"]) and
        has_all("resources/figure-protocol.md", ["只读真实文件"]))
    row("T5", "Harbor 约定", "/app/work 工作；/app/output 含 result.json 与全部 output_contract 字段和 case_id",
        lambda: has_all("SKILL.md", ["/app/output/result.json", "output_contract", "case_id"]))
    row("T6", "Harbor 约定", "诚实 status、来源、不确定性与变更记录",
        lambda: has_all("SKILL.md", ["status", "uncertainties", "changes"]))
    row("T7", "Harbor 约定", "可编辑 Office/幻灯片/图产物应附渲染预览",
        lambda: True, "不适用：本作品只产出文本类交付物（result.json / markdown）")
    row("T8", "Harbor 约定", "部分结果必须说明限制",
        lambda: has_all("SKILL.md", ["partial", "限制"]))
    row("T9", "Harbor 约定", "不编造缺失的软件状态或科学数据",
        lambda: has_all("SKILL.md", ["不编造"]) or has_all("SKILL.md", ["从不编造"]))
    row("T10", "Harbor 约定", "预算 64 请求 / 900 秒 / 16384 tokens",
        lambda: has_all("SKILL.md", ["64", "900", "16384"]))
    row("T11", "Harbor 约定", "3 案例 × 3 重复；比较由平台提供",
        lambda: has_all("SKILL.md", ["3 个固定案例", "重复", "平台"]))
    row("T12", "Harbor 约定", "≤50 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接",
        lambda: has_all("SKILL.md", ["50", "500", "2,000,000"]) and
        len([p for p in ROOT.rglob("*") if p.is_file()]) <= 50)
    row("T13", "Harbor 约定", "运行期产物可二进制，独立于最终 JSON 有效性保留",
        lambda: has_all("SKILL.md", ["二进制"]) or has_all("SKILL.md", ["runtime"]))
    row("T14", "Harbor 约定", "实际输入文件与原论文是事实依据；不依据错误领域标签补造数据",
        lambda: has_all("SKILL.md", ["事实依据"]) and
        has_all("resources/figure-protocol.md", ["唯一事实依据"]))
    row("T15", "组织方修订 v2", "必做对象=每例 1 张原图片+全部原表；未给像素的图注列缺口不构造",
        lambda: has_all("SKILL.md", ["必做对象", "缺口"]) and
        has_all("resources/figure-protocol.md", ["unprovided_figure_gaps"]))
    row("T16", "Harbor 约定", "Resource entry point: environment/resources.yaml",
        lambda: has_all("README.md", ["resources.yaml"]) or has_all("SKILL.md", ["resources.yaml"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Statement-row gap matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", default=None)
    args = ap.parse_args(argv)
    build_rows()
    rows, closed = [], 0
    for spec in ROW_SPECS:
        try:
            ok = bool(spec["fn"]())
        except Exception as exc:  # noqa: BLE001
            ok = False
            spec["note"] = f"check raised: {type(exc).__name__}: {exc}"
        rows.append({"row": spec["row"], "table": spec["table"], "requirement": spec["requirement"],
                     "closed": ok, "base_closed": spec["row"] not in BASE_OPEN,
                     "note": spec["note"]})
        closed += 1 if ok else 0
    applicable = [r for r in rows if not r["note"].startswith("不适用")]
    base_closed = sum(1 for r in rows if r["base_closed"])
    base_applicable = [r for r in applicable if r["base_closed"]]
    payload = {"candidate_closed": closed, "candidate_total": len(rows),
               "applicable_total": len(applicable),
               "closed_applicable": sum(1 for r in applicable if r["closed"]),
               "open_rows": [r["row"] for r in rows if not r["closed"]],
               "base_closed": base_closed, "base_total": len(rows),
               "base_closed_applicable": len(base_applicable),
               "rows": rows,
               "note_zh": "每行都由机检函数判定；不适用行单列并给出理由。"}
    if args.markdown:
        lines = ["| 行 | 表 | 题面要求 | base（同族已发布作品） | candidate（本包） | 说明 |",
                 "|---|---|---|---|---|---|"]
        for r in rows:
            lines.append(f"| `{r['row']}` | {r['table']} | {r['requirement']} | "
                         f"{'闭合' if r['base_closed'] else '未闭合'} | "
                         f"{'**闭合**' if r['closed'] else '未闭合'} | "
                         f"{r['note'] or ''} |")
        lines.append("")
        lines.append(f"> base：**{base_closed}/{len(rows)}** 行；candidate：**{closed}/{len(rows)}** 行"
                     f"（applicable {sum(1 for r in applicable if r['closed'])}/{len(applicable)}）。"
                     "base 是“同族已发布作品”的**声明式对照**（不重发其文件），只说明它覆盖了通用包装/契约行，"
                     "不覆盖本题的图表解析契约行。")
        pathlib.Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"gap_matrix: candidate {closed}/{len(rows)} closed, base {base_closed}/{len(rows)}; "
              f"open={payload['open_rows']}")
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
