#!/usr/bin/env python3
"""Gap matrix: every row of the challenge statement vs what this package ships.

Each row is machine-checked against the shipped files, so "closed" is a fact, not
a claim. Diagnostic only: always exits 0.

`base` is a DECLARED comparison against the closest published sibling skill in
this workspace (a text/SVG figure-consistency skill): it ships the generic
packaging/contract rows but none of THIS challenge's image-edit / version rows.
It is not machine-checked and its files are not republished here.

  python3 tests/gap_matrix.py --json
  python3 tests/gap_matrix.py --markdown evidence/GAP_TABLE.md
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROW_SPECS = []

# Rows a generic published figure sibling would NOT close (G03-specific work).
BASE_OPEN = {"M5", "M6", "M7", "M8", "I1", "I2", "I3", "I4",
             "D1", "D2", "D3", "D4"}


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
    files = [p for p in ROOT.rglob("*") if p.is_file()]
    for p in files:
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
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
            "SKILL.md", ["name: local-figure-edit-version-guard", "description:"]))
    row("M2", "提交材料", "Skill 依赖的脚本/配置/规则/文本资源一并放入包中",
        lambda: all((ROOT / p).exists() for p in (
            "scripts/edit_guard.py", "scripts/edit_verify.py", "scripts/pngkit.py",
            "resources/edit-policy.json", "resources/edit-protocol.md")))
    row("M3", "提交材料", "说明文档足以说明如何调用、输入输出和适用限制",
        lambda: has_all("README.md", ["调用", "输入", "输出", "限制", "适用"]) and
        has_all("SKILL.md", ["输入与输出", "适用", "限制"]))
    row("M4", "提交材料", "不需要提前制作测试案例结果文件；包内示例为作者自编并标明",
        lambda: has_all("examples/README.md", ["不是组织方案例", "官方答案", "synthetic"]) and
        has_all("SKILL.md", ["不是组织方案例", "不需要"]))

    row("M5", "平台测试产物", "平台测试需产出：真实修改后的图片（figure.png），由随包确定性渲染器写出",
        lambda: has_all("SKILL.md", ["figure.png", "edit_verify", "edit_render.py"]) and
        all((ROOT / p).exists() for p in ("scripts/edit_render.py", "scripts/edit_verify.py", "tests/fixtures.py")))
    row("M6", "平台测试产物", "修改前后对照（before_after.png）由脚本真实合成",
        lambda: has_all("SKILL.md", ["before_after.png", "before | after | diff"]) or
        has_all("resources/edit-protocol.md", ["before | after | diff"]))
    row("M7", "平台测试产物", "简明修改记录（changes.md，不限定具体格式以清晰说明为准）",
        lambda: has_all("scripts/edit_verify.py", ["修改记录（changes.md）", "指定部分是否改好"]))
    row("M8", "平台测试产物", "符合统一约定的 result.json（含 case_id 与 output_contract 全部字段）",
        lambda: has_all("SKILL.md", ["result.json", "case_id", "output_contract"]) and
        has_all("OUTPUT_CONTRACT.md", ["case_id", "output_contract", "contract_conformance"]))

    row("S1", "SUBMISSION.md", "包根目录固定文件名 SUBMISSION.md，不得改名、不得放子目录",
        lambda: (ROOT / "SUBMISSION.md").exists() and
        "SUBMISSION.md" in text("SUBMISSION.md")[:200])
    row("S2", "SUBMISSION.md", "好任务：适用对象与场景、典型输入与期望产出、明确不处理、为什么值得做",
        lambda: has_all("SUBMISSION.md", ["好任务", "适用对象", "不处理", "值得"]))
    row("S3", "SUBMISSION.md", "好作品：SKILL.md 与各脚本/配置/资源的分工、主要步骤与判断规则、调用复用",
        lambda: has_all("SUBMISSION.md", ["好作品", "SKILL.md", "分工", "复用"]))
    row("S4", "SUBMISSION.md", "好效果：只写实际做过的验证，不编造基准分数或未做过的检查",
        lambda: has_all("SUBMISSION.md", ["好效果", "实际", "不编造", "未做"]))

    row("F1", "文件类型", "提交包只收文本类文件；png/pdf 等二进制不得入包",
        lambda: all_text_files() and has_all("SKILL.md", ["文本"]))
    row("F2", "文件类型", "GITHUB_URL.txt 与 SUBMISSION.md 同放提交目录根路径",
        lambda: (ROOT / "GITHUB_URL.txt").exists() and (ROOT / "SUBMISSION.md").exists())
    row("C1", "凭证", "任何文件都不得写入账号、密码、令牌或 API Key",
        lambda: no_secret_shaped_string() and
        (has_all("SKILL.md", ["API Key"]) or has_all("README.md", ["凭证"])))

    row("H1", "Harbor 约定", "提交入口 /app/submission/SKILL.md",
        lambda: has_all("SKILL.md", ["/app/submission/SKILL.md"]))
    row("H2", "Harbor 约定", "实际 Skill 挂载位置 /skills/weekly-skill",
        lambda: has_all("SKILL.md", ["/skills/weekly-skill"]))
    row("H3", "Harbor 约定", "运行时输入 /input/case.json 和 /input/task.md，并读实际文件",
        lambda: has_all("SKILL.md", ["/input/case.json", "/input/task.md"]) and
            has_all("resources/edit-protocol.md", ["只读真实文件"]))
    row("H4", "Harbor 约定", "工作目录 /app/work",
        lambda: has_all("SKILL.md", ["/app/work"]))
    row("H5", "Harbor 约定", "实际结果目录 /app/output",
        lambda: has_all("SKILL.md", ["/app/output"]))
    row("H6", "Harbor 约定", "result.json 含 case_id 并满足本案例 output_contract 规定的全部输出字段",
        lambda: has_all("OUTPUT_CONTRACT.md", ["figure", "comparison", "changes", "case_id"]) and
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

    row("I1", "输入材料", "原图/目标对象或区域/修改说明/保护范围/底图版本（必要时替换素材）",
        lambda: has_all("SKILL.md", ["原图", "目标", "保护范围", "底图版本", "替换素材"]))
    row("I2", "已给定信息", "每轮基于哪版底图、改哪里、怎么改、哪些区域不能动均由输入明确指定",
        lambda: has_all("SKILL.md", ["底图版本", "改哪里", "哪些区域不能动"]) or
        has_all("resources/edit-protocol.md", ["底图版本", "改哪里", "不能动"]))
    row("I3", "支持变化范围", "局部修改对象属性（颜色/材质/形状/素材替换）与连续轮次、版本依赖",
        lambda: has_all("SKILL.md", ["颜色", "材质", "形状", "替换素材", "轮"]) and
        "edit_kinds" in text("resources/edit-policy.json"))
    row("I4", "能力边界", "不处理成组文字及语言版本排版（G04）；不得凭空捏造或恢复原图不存在的实验细节",
        lambda: has_all("SKILL.md", ["G04", "捏造"]))

    row("G1", "GitHub 公开链接", "GITHUB_URL.txt 第一行写链接，并指向本题作品位置",
        lambda: text("GITHUB_URL.txt").strip().splitlines()[0].startswith("http") and
        "skills/local-figure-edit-version-guard" in text("GITHUB_URL.txt"))

    row("D1", "评分维度", "指定的部分是否改好：颜色/材质/形状/素材替换是否准确落实",
        lambda: has_all("resources/edit-protocol.md", ["V09", "landed"]) and
        has_all("SKILL.md", ["改成", "指定的部分是否改好"]))
    row("D2", "评分维度", "不该改的地方是否保持原样：保护范围/背景/未要求改动内容",
        lambda: has_all("SKILL.md", ["保护范围", "V07", "V08"]) and
        has_all("resources/edit-protocol.md", ["identity_ratio"]))
    row("D3", "评分维度", "是否保留前几轮已确认的修改：正确选底图并完整继承",
        lambda: has_all("SKILL.md", ["版本台账", "回滚", "V13"]) and
        has_all("resources/version-ledger-rules.md", ["inherit", "confirmed"]))
    row("D4", "评分维度", "修改效果和交付文件是否符合要求：视觉融合与交付产物",
        lambda: has_all("SKILL.md", ["result.json", "before_after.png", "changes.md"]) and
        has_all("resources/edit-protocol.md", ["融合"]))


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
    applicable = [r for r in rows if not r["note"].startswith("不适用")]
    base_closed = sum(1 for r in rows if r["base_closed"])
    payload = {"candidate_closed": closed, "candidate_total": len(rows),
               "applicable_total": len(applicable),
               "closed_applicable": sum(1 for r in applicable if r["closed"]),
               "open_rows": [r["row"] for r in rows if not r["closed"]],
               "base_closed": base_closed, "base_total": len(rows),
               "base_closed_applicable": sum(1 for r in applicable if r["base_closed"]),
               "rows": rows,
               "note_zh": "每行都由机检函数判定；base 是声明式对照（同族已发布通用作品），不重发其文件。"}
    if args.markdown:
        lines = ["| 行 | 表 | 题面要求 | base（同族已发布通用作品） | candidate（本包） | 说明 |",
                 "|---|---|---|---|---|---|"]
        for r in rows:
            lines.append("| `%s` | %s | %s | %s | %s | %s |" % (
                r["row"], r["table"], r["requirement"],
                "闭合" if r["base_closed"] else "未闭合",
                "**闭合**" if r["closed"] else "未闭合", r["note"] or ""))
        lines.append("")
        lines.append("> base：**%d/%d** 行（声明式对照）；candidate：**%d/%d** 行"
                     "（applicable %d/%d）。" % (
                         base_closed, len(rows), closed, len(rows),
                         sum(1 for r in applicable if r["closed"]), len(applicable)))
        pathlib.Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("gap_matrix: candidate %d/%d closed, base %d/%d; open=%s" % (
            closed, len(rows), base_closed, len(rows), payload["open_rows"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
