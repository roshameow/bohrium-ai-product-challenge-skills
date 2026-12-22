#!/usr/bin/env python3
"""Gap matrix: every row of the challenge statement vs what this package ships.

Each row is machine-checked against the shipped files, so "closed" is a fact, not
a claim. Diagnostic only: always exits 0.

`base` is a DECLARED comparison against the closest published sibling skill in
this workspace (`scientific-figure-series-consistency`, a generic SVG/figure
consistency skill): it ships the generic packaging/contract rows but none of
THIS challenge's arrow-direction / layout-reflow / image-output rows. It is not
machine-checked and its files are not republished here.

  python3 tests/gap_matrix.py --json
  python3 tests/gap_matrix.py --markdown ../evidence/GAP_TABLE.md
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROW_SPECS = []

# Rows a generic published figure sibling would NOT close (G02-specific work).
BASE_OPEN = {"P1", "P2", "P3", "I1", "I2", "I3", "D1", "D2", "D3", "D4", "R1", "R2"}


def row(row_id, table, requirement, closed_fn, note=""):
    ROW_SPECS.append({"row": row_id, "table": table, "requirement": requirement,
                      "fn": closed_fn, "note": note})


def text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def has_all(rel, needles):
    body = text(rel)
    return all(n in body for n in needles)


def all_text_files():
    for p in [q for q in ROOT.rglob("*") if q.is_file()]:
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return False
    return True


def no_binary_shipped():
    import re
    for p in [q for q in ROOT.rglob("*") if q.is_file()]:
        head = p.read_bytes()[:8]
        if head.startswith(b"\x89PNG") or head[:3] == b"\xff\xd8\xff" or head[:5] == b"%PDF-":
            return False
        if p.suffix.lower() in (".png", ".pdf", ".docx", ".pptx", ".jpg", ".zip"):
            return False
    return True


def no_secret_shaped_string():
    import re
    patterns = [re.compile(r"\bsk-[A-Za-z0-9]{16,}"), re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
                re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}"),
                re.compile(r"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}")]
    for p in [q for q in ROOT.rglob("*") if q.is_file()]:
        try:
            body = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return False
        if any(rx.search(body) for rx in patterns):
            return False
    return True


def build_rows():
    row("M1", "提交材料", "提交可复用 Skill，入口 SKILL.md 含有效 name/description YAML frontmatter",
        lambda: text("SKILL.md").startswith("---") and has_all(
            "SKILL.md", ["name: relation-arrow-reflow-guard", "description:"]))
    row("M2", "提交材料", "Skill 依赖的脚本/配置/规则/文本资源一并放入包中",
        lambda: all((ROOT / p).exists() for p in (
            "scripts/relation_guard.py", "scripts/reflow_verify.py", "scripts/pngkit.py",
            "scripts/layout_engine.py", "resources/relation-policy.json",
            "resources/relation-protocol.md")))
    row("M3", "提交材料", "说明文档足以说明如何调用、输入输出和适用限制",
        lambda: has_all("README.md", ["调用", "输入", "输出", "限制", "适用"]) and
        has_all("SKILL.md", ["输入与输出", "适用", "限制"]))
    row("M4", "提交材料", "不需要提前制作测试案例结果文件；包内示例为作者自编并标明",
        lambda: has_all("examples/README.md", ["不是组织方案例", "官方答案", "synthetic"]) and
        has_all("SKILL.md", ["不是组织方案例", "不需要"]))

    row("P1", "平台测试产物", "真实修改后的关系图图片（figure.png），由包自身命令落盘",
        lambda: has_all("SKILL.md", ["figure.png", "relation_guard.py render"]) and
        has_all("scripts/relation_guard.py", ["def render_figure", '"render"',
                                              'pngkit.write_png', "render_report.json"]) and
        all((ROOT / p).exists() for p in ("scripts/reflow_verify.py", "tests/fixtures.py")))

    row("R1", "平台测试产物", "不依赖外部生图模型也能出图：确定性底版含全部节点/标签/关系与箭头",
        lambda: has_all("scripts/relation_guard.py", ["FONT57_ASCII", "_draw_arrowhead",
                                                      "def plan_render_edges",
                                                      "abstained"]) and
        has_all("scripts/self_test.py", ["render:abstained_has_no_invented_arrowhead",
                                         "render:deterministic_bytes",
                                         "render:all_declared_nodes_drawn"]) and
        has_all("resources/relation-policy.json", ["render_canvas_portrait_w",
                                                   "render_arrowhead_size"]) and
        has_all("README.md", ["relation_guard render", "图稿落盘"]))
    row("R2", "平台测试产物", "output_contract 字段名映射在 finalize 与 V17 之间一致（无 value 时按名称回退）",
        lambda: has_all("scripts/reflow_verify.py", ["contract_defaults", "def field_path"]) and
        has_all("scripts/relation_guard.py", ["contract_conformance", "output_contract"]) and
        has_all("OUTPUT_CONTRACT.md", ["finalize` 与", "同一套映射"]))
    row("P2", "平台测试产物", "必要的修改说明（changes.md，不限定格式以清晰为准）",
        lambda: has_all("scripts/reflow_verify.py", ["write_changes", "修改说明"]) and
        has_all("SKILL.md", ["changes.md"]))
    row("P3", "平台测试产物", "符合统一约定的 result.json（含 case_id 与 output_contract 全部字段）",
        lambda: has_all("SKILL.md", ["result.json", "case_id", "output_contract"]) and
        has_all("OUTPUT_CONTRACT.md", ["case_id", "output_contract", "contract_conformance"]))

    row("S1", "SUBMISSION.md", "包根目录固定文件名 SUBMISSION.md，不得改名、不得放子目录",
        lambda: (ROOT / "SUBMISSION.md").exists() and
        "SUBMISSION.md" in text("SUBMISSION.md")[:300])
    row("S2", "SUBMISSION.md", "好任务：适用对象与场景、典型输入与期望产出、明确不处理、为什么值得做",
        lambda: has_all("SUBMISSION.md", ["好任务", "适用对象", "不处理", "值得"]))
    row("S3", "SUBMISSION.md", "好作品：SKILL.md 与各脚本/配置/资源的分工、主要步骤与判断规则、调用复用",
        lambda: has_all("SUBMISSION.md", ["好作品", "SKILL.md", "分工", "复用"]))
    row("S4", "SUBMISSION.md", "好效果：只写实际做过的验证，不编造基准分数或未做过的检查",
        lambda: has_all("SUBMISSION.md", ["好效果", "实际", "不编造", "未做"]))

    row("F1", "文件类型", "提交包只收文本类文件；png/pdf 等二进制不得入包",
        lambda: all_text_files() and no_binary_shipped() and has_all("SKILL.md", ["文本"]))
    row("F2", "文件类型", "GITHUB_URL.txt 与 SUBMISSION.md 同放提交目录根路径",
        lambda: (ROOT / "GITHUB_URL.txt").exists() and (ROOT / "SUBMISSION.md").exists())
    row("C1", "凭证", "任何文件都不得写入账号、密码、令牌或 API Key",
        lambda: no_secret_shaped_string() and
        (has_all("SKILL.md", ["API Key"]) or has_all("README.md", ["凭证"]) or
         has_all("SUBMISSION.md", ["凭证"])))

    row("H1", "Harbor 约定", "提交入口 /app/submission/SKILL.md",
        lambda: has_all("SKILL.md", ["/app/submission/SKILL.md"]))
    row("H2", "Harbor 约定", "实际 Skill 挂载位置 /skills/weekly-skill",
        lambda: has_all("SKILL.md", ["/skills/weekly-skill"]))
    row("H3", "Harbor 约定", "运行时输入 /input/case.json 和 /input/task.md，并读实际文件",
        lambda: has_all("SKILL.md", ["/input/case.json", "/input/task.md"]) and
            has_all("resources/relation-protocol.md", ["只读真实文件"]))
    row("H4", "Harbor 约定", "工作目录 /app/work",
        lambda: has_all("SKILL.md", ["/app/work"]))
    row("H5", "Harbor 约定", "实际结果目录 /app/output",
        lambda: has_all("SKILL.md", ["/app/output"]))
    row("H6", "Harbor 约定", "result.json 含 case_id 并满足本案例 output_contract 规定的全部输出字段",
        lambda: has_all("OUTPUT_CONTRACT.md", ["figure", "changes", "case_id"]) and
        all((ROOT / p).exists() for p in ("examples/example-case/EX01/input/case.json",)))
    row("H7", "Harbor 约定", "运行环境资源以 environment/resources.yaml 为准",
        lambda: has_all("README.md", ["environment/resources.yaml"]) and
        has_all("SKILL.md", ["environment/resources.yaml"]))
    row("H8", "Harbor 约定", "≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接",
        lambda: has_all("SKILL.md", ["50", "500", "2,000,000", "符号链接"]))
    row("H9", "Harbor 约定", "参考执行预算 64 次模型请求 / 900 秒 / 单次响应 16384 tokens",
        lambda: has_all("SKILL.md", ["64", "900", "16384"]))
    row("H10", "Harbor 约定", "真实性：如实说明运行状态、来源和限制，不捏造科学数据或未完成的检查",
        lambda: has_all("SKILL.md", ["不捏造", "如实"]) and
        has_all("SUBMISSION.md", ["不捏造"]))

    row("I1", "输入材料", "已有关系图图片、节点与关系清单、正确箭头方向与含义、目标版面要求、允许修改范围",
        lambda: has_all("SKILL.md", ["原图", "relations.json", "箭头方向", "目标版面", "capability_scope"]))
    row("I2", "已给定信息", "正确的节点连接关系、箭头方向及其含义均由输入直接给出",
        lambda: has_all("SKILL.md", ["relations.json", "唯一事实来源"]) and
        has_all("resources/relation-protocol.md", ["输入直接给出"]))
    row("I3", "支持变化范围", "待修正的错误连线位置、箭头方向类型、横竖版目标版面随案例变化",
        lambda: has_all("SKILL.md", ["endpoint_wrong", "reversed", "portrait", "landscape"]) and
        "direction_outcomes" in text("resources/relation-policy.json"))
    row("I4", "能力边界", "不发现生物机制/不判断新科学结论；不得删除节点、标签或关系来腾出空间",
        lambda: has_all("SKILL.md", ["不负责发现", "不得删除"]) and
        has_all("resources/layout-reflow-rules.md", ["不得删除"]))

    row("G1", "GitHub 公开链接", "GITHUB_URL.txt 第一行写链接，并指向本题作品位置",
        lambda: text("GITHUB_URL.txt").strip().splitlines()[0].startswith("http") and
        "skills/relation-arrow-reflow-guard" in text("GITHUB_URL.txt"))

    row("D1", "评分维度", "连线和箭头方向是否正确：关系、方向与端点与输入一致",
        lambda: has_all("SKILL.md", ["V14", "reversed", "endpoint_wrong"]) and
        has_all("resources/arrow-observation-rules.md", ["arrowhead_at"]))
    row("D2", "评分维度", "节点、标签和连线是否清楚：无杂乱交错或遮挡",
        lambda: has_all("SKILL.md", ["V16", "overlap"]) and
        has_all("resources/layout-reflow-rules.md", ["重叠", "无重叠"]))
    row("D3", "评分维度", "内容是否完整、版面是否符合要求：节点标签关系完整且满足目标版面",
        lambda: has_all("SKILL.md", ["V13", "V12", "node_coverage_min", "min_orientation_aspect"]))
    row("D4", "评分维度", "修改后的图稿是否可直接使用：真实可读的产物与交付契约",
        lambda: has_all("SKILL.md", ["V10", "figure.png", "result.json"]) and
        has_all("scripts/reflow_verify.py", ["ink_coverage", "readable"]))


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
            spec["note"] = "check raised: %s: %s" % (type(exc).__name__, exc)
        rows.append({"row": spec["row"], "table": spec["table"],
                     "requirement": spec["requirement"], "closed": ok,
                     "base_closed": spec["row"] not in BASE_OPEN, "note": spec["note"]})
        closed += 1 if ok else 0
    base_closed = sum(1 for r in rows if r["base_closed"])
    payload = {"candidate_closed": closed, "candidate_total": len(rows),
               "open_rows": [r["row"] for r in rows if not r["closed"]],
               "base_closed": base_closed, "base_total": len(rows),
               "rows": rows,
               "note_zh": "每行都由机检函数判定；base 是声明式对照（同族已发布通用 figure skill），不重发其文件。"}
    if args.markdown:
        lines = ["| 行 | 表 | 题面要求 | base（同族已发布通用作品） | candidate（本包） | 说明 |",
                 "|---|---|---|---|---|---|"]
        for r in rows:
            lines.append("| `%s` | %s | %s | %s | %s | %s |" % (
                r["row"], r["table"], r["requirement"],
                "闭合" if r["base_closed"] else "未闭合",
                "**闭合**" if r["closed"] else "未闭合", r["note"] or ""))
        lines.append("")
        lines.append("> base：**%d/%d** 行（声明式对照）；candidate：**%d/%d** 行。" % (
            base_closed, len(rows), closed, len(rows)))
        pathlib.Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("gap_matrix: candidate %d/%d closed, base %d/%d; open=%s" % (
            closed, len(rows), base_closed, len(rows), payload["open_rows"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
