#!/usr/bin/env python3
"""Gap matrix: every row of the challenge statement's tables vs the candidate, and
vs a published same-family package as the base.

Run from the work directory:

  python3 tests/gap_matrix.py \
      --candidate outputs \
      --base "<optional path to a published same-family skill>" \
      --out-dir evidence

It writes:
  evidence/GAP_TABLE.md       human-readable base vs candidate table
  evidence/gap-candidate.json machine-readable candidate closure
  evidence/gap-base.json      machine-readable base closure

The predicates are deliberately mechanical (file existence, published tokens, and
a live run of the ledger) so a reviewer can re-run them.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

STATEMENT_ROWS: list[dict] = [
    # ---- 提交材料（4 行）
    {"id": "M1", "table": "提交材料", "row": "Skill 本体",
     "requirement": "SKILL.md + 实际使用的提示/规则/流程；写清用途、适用条件、调用方式、输入输出、异常处理",
     "tokens": {"SKILL.md": ["name:", "description:", "用途与适用对象", "runtime contract",
                             "异常与失败处理", "Output contract"]},
     "paths": ["SKILL.md"],
     "base_generic": True, "base_paths": ["SKILL.md"],
     "base_tokens": {"SKILL.md": ["name:", "description:"]}},
    {"id": "M2", "table": "提交材料", "row": "运行必需的脚本与资源",
     "requirement": "实际依赖的脚本/配置/模板/词表；写清版本、安装方式、路径、来源、使用条件",
     "tokens": {"README.md": ["依赖", "安装", "入口", "平台预算"],
                "SKILL.md": ["Resources"], "resources/argument-review-policy.json": ["version"]},
     "paths": ["scripts/argument_ledger.py", "scripts/argument_audit.py",
               "scripts/chain_extract.py", "resources/argument-review-policy.json",
               "resources/argument-protocol.md", "resources/defect-library.md",
               "resources/review-checklist.md", "resources/report-template.json"],
     "base_generic": True, "base_any_paths": ["scripts", "resources"],
     "base_tokens": {"README.md": ["依赖"]}},
    {"id": "M3", "table": "提交材料", "row": "使用与方法说明",
     "requirement": "完整调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理与自查方法",
     "tokens": {"README.md": ["最小调用流程", "输入 / 输出", "适用条件与不适用情况", "限制",
                              "失败与恢复", "自查"]},
     "paths": ["README.md", "VALIDATION.md"],
     "base_generic": True, "base_paths": ["README.md", "VALIDATION.md"]},
    {"id": "M4", "table": "提交材料", "row": "最小调用示例",
     "requirement": "至少一组输入、调用方式和示意输出；示意输出标明为示例",
     "paths": ["examples/example-case/EX01/input.json",
               "examples/example-case/EX01/illustrative/result-skill.json",
               "examples/example-case/EX01/illustrative/result-baseline.json"],
     "base_generic": True,
     "base_any_paths": ["examples/example-case/EX01/input.json"],
     "tokens": {"examples/README.md": ["不是组织方的固定案例", "示意"],
                "examples/example-case/EX01/illustrative/result-baseline.json": ["_illustrative_notice"]}},
    # ---- Skill 运行后的输出要求（3 行）
    {"id": "O1", "table": "Skill 运行后的输出要求", "row": "审查报告",
     "requirement": "逐条问题、位置、严重度和修改建议；完成标准：覆盖题目要求的检查项",
     "live_keys_nonempty": ["result.review_report.rows", "result.review_report.claims"],
     "live_row_keys": ["item_id", "locator", "severity", "revision_suggestion", "basis"],
     "tokens": {"SKILL.md": ["review_report", "严重度矩阵"]}},
    {"id": "O2", "table": "Skill 运行后的输出要求", "row": "依据与边界",
     "requirement": "稿件原文、引用/数据/方法证据及待复核项；完成标准：区分错误、证据不足和建议",
     "live_keys": ["result.evidence_and_boundaries.boundary_kinds",
                   "result.evidence_and_boundaries.pending_recheck",
                   "result.evidence_and_boundaries.not_checked",
                   "result.evidence_and_boundaries.quote_verification",
                   "result.evidence_and_boundaries.misjudgement_guards_applied"],
     "tokens": {"resources/argument-protocol.md": ["absence_check", "misplaced", "not_found"]}},
    {"id": "O3", "table": "Skill 运行后的输出要求", "row": "结果状态",
     "requirement": "通过、问题、待复核和未检查项；完成标准：不凭空补齐缺失信息",
     "live_keys": ["result.run_status.passed", "result.run_status.problems",
                   "result.run_status.pending_recheck", "result.run_status.not_checked"],
     "tokens": {"SKILL.md": ["结果状态", "通过", "问题", "待复核", "未检查"]}},
    # ---- 提交说明（3 项）
    {"id": "S1", "table": "提交说明", "row": "好任务",
     "requirement": "这道题解决什么真实问题，为什么值得做",
     "tokens": {"SUBMISSION.md": ["好任务"]}, "paths": ["SUBMISSION.md"]},
    {"id": "S2", "table": "提交说明", "row": "好作品",
     "requirement": "方案或 Skill 怎么用，关键流程、输入输出和适用条件",
     "tokens": {"SUBMISSION.md": ["好作品"]}},
    {"id": "S3", "table": "提交说明", "row": "好效果",
     "requirement": "有无对比（如与基础 Agent、原始方案对照），效果如何",
     "tokens": {"SUBMISSION.md": ["好效果", "A/B"]},
     "paths_any": ["scripts/ab_harness.py",
                   "examples/example-case/EX01/illustrative/result-baseline.json"]},
    # ---- GitHub 公开作品链接
    {"id": "G1", "table": "GitHub 公开作品链接", "row": "GITHUB_URL.txt",
     "requirement": "提交目录根路径放置 GITHUB_URL.txt，第一行写 GitHub 链接",
     "github_first_line": True, "base_generic": True, "base_github_first_line": True},
    # ---- 评分维度的考察内容（5 维）
    {"id": "D1", "table": "评分维度", "row": "实际效果 40（任务完成度/结果正确性/结果完整性/结果可核验性）",
     "requirement": "走完五个维度并交付可用审查单；结论与原文对得上；六类审查面覆盖；每条可第三方复核",
     "live_keys": ["result.review_report.dimensions", "result.review_report.audit_surfaces",
                   "result.review_completeness.per_audit_surface",
                   "result.evidence_and_boundaries.quote_verification"]},
    {"id": "D2", "table": "评分维度", "row": "使用增益 25（质量/效率/增益可验证性）",
     "requirement": "相同稿件与预算下加载后质量稳定提升；减少人工回查；有公平对照",
     "paths": ["scripts/ab_harness.py",
               "examples/example-case/EX01/illustrative/result-baseline.json",
               "examples/example-case/EX02/illustrative/result-baseline.json",
               "examples/example-case/EX03/illustrative/result-baseline.json"]},
    {"id": "D3", "table": "评分维度", "row": "创新增益 15（新增能力/方法改进/创新证据）",
     "requirement": "形成基础 Agent 不具备的判定与定位能力；有实质方法改进；证明相对已有方案的价值与边界",
     "live_keys": ["evidence.deterministic_audit.rows", "evidence.argument_chains.chains"],
     "tokens": {"SKILL.md": ["创新点"],
                "scripts/argument_audit.py": ["def check_quantifier", "def check_causal"],
                "scripts/chain_extract.py": ["def extract", "circular_pairs"]}},
    {"id": "D4", "table": "评分维度", "row": "可靠体验 10（调用与易用性/稳定性/异常处理）",
     "requirement": "能被正确触发；不同学科排版与重复运行下稳定产出；识别并处置材料不足等情况",
     "tokens": {"README.md": ["失败与恢复"], "SKILL.md": ["异常与失败处理"]},
     "live_keys": ["result.run_status.not_checked", "uncertainties"]},
    {"id": "D5", "table": "评分维度", "row": "生态贡献 10（文档完整性/资源可复用性/分享推广价值）",
     "requirement": "检查项清单、严重度定义、输出字段、依赖与限制说明齐全；清单/判定规则/题集/脚本可复用；沉淀案例与缺陷类型库",
     "paths": ["resources/argument-protocol.md", "resources/defect-library.md",
               "resources/review-checklist.md", "resources/report-template.json",
               "tests/run_tests.py", "tests/case_shape_matrix.py",
               "tests/validate_package.py", "tests/gap_matrix.py", "MANIFEST.txt"]},
    # ---- 技术提交约定
    {"id": "T1", "table": "技术提交约定", "row": "Skill authoring task",
     "requirement": "创建 /app/submission/SKILL.md 与所需文本资源；合法的 name/description YAML frontmatter",
     "frontmatter": True, "base_generic": True, "base_frontmatter": True},
    {"id": "T2", "table": "技术提交约定", "row": "No prepared answers",
     "requirement": "不提交预写答案或正式测试输出",
     "no_answer_files": True, "base_generic": True, "base_no_answer_files": True,
     "tokens": {"examples/README.md": ["不是官方答案"]}},
    {"id": "T3", "table": "技术提交约定", "row": "Install + official harness",
     "requirement": "评测方把 Skill 装到 /skills/weekly-skill，并在固定案例上运行官方 Harness",
     "tokens": {"SKILL.md": ["/skills/weekly-skill"], "README.md": ["/skills/weekly-skill"]}},
    {"id": "T4", "table": "技术提交约定", "row": "Read actual files",
     "requirement": "运行期输入是 /input/case.json 与 task.md；PDF 收到真实 PDF；读实际文件而非按标签假设",
     "tokens": {"SKILL.md": ["/input/case.json", "task.md", "不要按文件名"]}},
    {"id": "T5", "table": "技术提交约定", "row": "Work/output layout",
     "requirement": "在 /app/work 工作；最终结果与可编辑产物在 /app/output，含带全部 output_contract 字段与 case_id 的 result.json",
     "tokens": {"SKILL.md": ["/app/work", "/app/output", "output_contract", "case_id"]}},
    {"id": "T6", "table": "技术提交约定", "row": "Honest status/sources/uncertainty/changes",
     "requirement": "包含诚实的 status、来源、不确定性与变更记录",
     "live_keys": ["status", "evidence.source_register", "uncertainties", "changes"]},
    {"id": "T7", "table": "技术提交约定", "row": "Rendered previews for editable Office/slide/diagram outputs",
     "requirement": "可编辑 Office/幻灯片/图产物应附真实渲染 PDF/PNG 预览",
     "not_applicable_zh": "本作品交付物是文本类（SKILL.md / 脚本 / 资源 / JSON 结果），不产出可编辑 Office/幻灯片/图，因此该项不适用；已在 VALIDATION.md 声明。"},
    {"id": "T8", "table": "技术提交约定", "row": "Partial result identifies limits",
     "requirement": "部分结果必须说明其限制",
     "live_keys": ["result.evidence_and_boundaries.material_notes"],
     "tokens": {"SKILL.md": ["部分结果必须说明其限制"],
                "resources/argument-protocol.md": ["未检查", "待复核"]}},
    {"id": "T9", "table": "技术提交约定", "row": "Do not fabricate",
     "requirement": "不编造缺失的软件状态或科学数据",
     "tokens": {"SKILL.md": ["从不编造", "不补造"], "VALIDATION.md": ["未做", "诚实清单"]}},
    {"id": "T10", "table": "技术提交约定", "row": "Budget",
     "requirement": "64 次模型请求、900 秒、每次回复 16384 tokens",
     "policy_constants": {"budget_max_model_requests_per_case": 64,
                          "budget_max_case_seconds": 900, "budget_max_response_tokens": 16384},
     "tokens": {"SKILL.md": ["64 次模型请求", "900 秒", "16384"]}},
    {"id": "T11", "table": "技术提交约定", "row": "Three cases, three repetitions; platform provides comparison",
     "requirement": "平台固定 3 案例 × 3 重复；比较由平台提供/生成",
     "tokens": {"VALIDATION.md": ["官方 3 个固定案例", "平台"],
                "SUBMISSION.md": ["由平台提供"]}},
    {"id": "T12", "table": "技术提交约定", "row": "Skill resources limits",
     "requirement": "≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接",
     "package_limits": True, "base_generic": True, "base_package_limits": True},
    {"id": "T13", "table": "技术提交约定", "row": "Runtime artifacts may be binary",
     "requirement": "运行期产物可以是二进制，独立于最终 JSON 有效性保留",
     "tokens": {"README.md": ["文本类"], "VALIDATION.md": ["PDF", "OCR"]}},
    {"id": "T14", "table": "技术提交约定", "row": "Actual input files and the original paper are the facts",
     "requirement": "实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据",
     "base_generic": True,
     "base_tokens": {"SKILL.md": ["实际输入文件和原论文是事实依据"]},
     "tokens": {"SKILL.md": ["实际输入文件和原论文是事实依据"],
                "resources/argument-protocol.md": ["只读真实文件"]}},
]


def read_text(root: pathlib.Path, rel: str) -> str:
    p = root / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def live_ledger(candidate: pathlib.Path) -> dict:
    """Run the ledger on the shipped EX01 and return the mapped result."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="msrl-gap-"))
    ex = candidate / "examples" / "example-case" / "EX01"
    cmd = [sys.executable, "-B", str(candidate / "scripts" / "argument_ledger.py"),
           "--case", str(ex / "input.json"),
           "--out", str(tmp / "r.json"), "--result", str(tmp / "res.json")]
    subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads((tmp / "res.json").read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return {}


def dig(payload, pointer: str):
    node = payload
    for part in pointer.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


def evaluate(root: pathlib.Path, live: dict, is_candidate: bool) -> list[dict]:
    rows = []
    for spec in STATEMENT_ROWS:
        ok = True
        why: list[str] = []
        if not is_candidate and not spec.get("base_generic"):
            rows.append({**spec, "closed": None,
                         "reason_zh": "base 是另一道题的包，本行不可比（只评估通用 Skill 行）"})
            continue
        if spec.get("not_applicable_zh"):
            rows.append({**spec, "closed": None, "note_zh": spec["not_applicable_zh"],
                         "reason_zh": "不适用（已声明）"})
            continue
        paths_key = "paths" if is_candidate else "base_paths"
        tokens_key = "tokens" if is_candidate else "base_tokens"
        any_paths_key = "paths_any" if is_candidate else "base_any_paths"
        for rel in spec.get(paths_key, []):
            if not (root / rel).is_file():
                ok = False
                why.append(f"missing {rel}")
        for rel in [x for x in spec.get(any_paths_key, []) if "." in pathlib.Path(x).name]:
            if not (root / rel).is_file():
                ok = False
                why.append(f"missing {rel}")
        for rel, tokens in spec.get(tokens_key, {}).items():
            body = read_text(root, rel)
            for token in tokens:
                if token not in body:
                    ok = False
                    why.append(f"{rel} lacks {token!r}")
        for pointer in spec.get("live_keys", []):
            # the FIELD must resolve; an empty list is a legitimate outcome
            # (e.g. a clean case has no not_checked rows), not a gap.
            if dig(live, pointer) is None:
                ok = False
                why.append(f"live result lacks the field {pointer}")
        for pointer in spec.get("live_keys_nonempty", []):
            value = dig(live, pointer)
            if value in (None, [], {}):
                ok = False
                why.append(f"live result lacks content in {pointer}")
        row_keys = spec.get("live_row_keys", [])
        if row_keys:
            any_row = dig(live, "result.review_report.rows") or []
            if any(k not in (any_row[0] if any_row else {}) for k in row_keys):
                ok = False
                why.append("live rows lack " + ",".join(row_keys))
        if spec.get("frontmatter") or spec.get("base_frontmatter"):
            body = read_text(root, "SKILL.md")
            if not body.startswith("---") or "name:" not in body or "description:" not in body:
                ok = False
                why.append("SKILL.md frontmatter")
        if spec.get("github_first_line") or spec.get("base_github_first_line"):
            body = read_text(root, "GITHUB_URL.txt")
            first = body.splitlines()[0] if body else ""
            if not first.startswith("http"):
                ok = False
                why.append("GITHUB_URL.txt first line is not a URL")
        if spec.get("policy_constants"):
            try:
                policy = json.loads(read_text(root, "resources/argument-review-policy.json"))
            except Exception:                         # noqa: BLE001
                policy = {}
            for key, value in spec["policy_constants"].items():
                if policy.get("thresholds", {}).get(key) != value:
                    ok = False
                    why.append(f"policy {key} != {value}")
        if spec.get("package_limits") or spec.get("base_package_limits"):
            files = [p for p in root.rglob("*") if p.is_file()]
            total = sum(p.stat().st_size for p in files)
            if len(files) > 50 or total > 2_000_000 or max(
                    (p.stat().st_size for p in files), default=0) > 500_000:
                ok = False
                why.append(f"{len(files)} files / {total} bytes")
            if any(p.is_symlink() for p in root.rglob("*")):
                ok = False
                why.append("symlinks present")
        if spec.get("no_answer_files") or spec.get("base_no_answer_files"):
            bad = [p.name for p in root.rglob("*")
                   if p.is_file() and any(k in p.name.lower() for k in
                                          ("official-answer", "whiteboard", "golden-answer"))]
            if bad:
                ok = False
                why.append(f"answer-like files: {bad}")
        rows.append({**spec, "closed": ok, "reason_zh": "；".join(why[:4]) or "闭合"})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Statement-row gap matrix (diagnostic).")
    ap.add_argument("--candidate", default="outputs")
    ap.add_argument("--base", default="")
    ap.add_argument("--out-dir", default="evidence")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    candidate = pathlib.Path(args.candidate)
    live = live_ledger(candidate)
    cand_rows = evaluate(candidate, live, True)
    base_rows = evaluate(pathlib.Path(args.base), {}, False) if args.base else []
    out = pathlib.Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    closed = sum(1 for r in cand_rows if r["closed"] is True)
    open_rows = [r["id"] for r in cand_rows if r["closed"] is False]
    na_rows = [r["id"] for r in cand_rows if r["closed"] is None]
    base_closed = sum(1 for r in base_rows if r["closed"] is True) if base_rows else 0
    lines = ["# GAP TABLE — 题面每一行 vs base vs candidate", "",
             f"- candidate：**{closed}/{len(cand_rows)}** 行闭合"
             f"（{len(na_rows)} 行声明不适用：{', '.join(na_rows) or '—'}）",
             f"- base（已发布的同族作品 `methods-statistics-review-ledger`）："
             f"**{base_closed}/{len(base_rows)}** 行闭合（base 并非本题提交，仅作对照）",
             f"- candidate 未闭合行：{', '.join(open_rows) or '无'}",
             "", "| 行 | 表 | 题面要求 | base | candidate | 机检位置/说明 |", "|---|---|---|---|---|---|"]
    for cand, base in zip(cand_rows, base_rows or [None] * len(cand_rows)):
        b = "—" if base is None else ("**闭合**" if base["closed"] else "未闭合")
        c = ("**不适用**" if cand["closed"] is None else
             ("**闭合**" if cand["closed"] else "**未闭合**"))
        detail = cand["reason_zh"]
        if cand["closed"] is False:
            detail = "GAP: " + detail
        lines.append(f"| `{cand['id']}` | {cand['table']} | {cand['requirement'][:70]} | {b} | {c} | "
                     f"{detail[:110]} |")
    lines += ["", "> candidate 的每一行都给出可复跑的机检：`python3 tests/gap_matrix.py` 会重跑账本、"
                  "读取发布文本、核对 policy 常量与包体限制。",
              "> base 行未闭合**不是**历史失分，而是说明\"同族作品覆盖了账本侧的一般条目，"
              "但不覆盖本题要求的五检查面/六审查面/严重度矩阵/数值复算/四结果状态\"。", ""]
    (out / "GAP_TABLE.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "gap-candidate.json").write_text(json.dumps(
        {"candidate": str(candidate), "rows": len(cand_rows), "closed": closed,
         "not_applicable": na_rows, "open": open_rows,
         "rows_detail": [{k: v for k, v in r.items() if k not in ("tokens",)} for r in cand_rows]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    if base_rows:
        (out / "gap-base.json").write_text(json.dumps(
            {"base": args.base, "rows": len(base_rows), "closed": base_closed,
             "rows_detail": [{k: v for k, v in r.items() if k not in ("tokens",)} for r in base_rows]},
            ensure_ascii=False, indent=1), encoding="utf-8")
    payload = {"gap_matrix": "PASS" if not open_rows else "GAPS", "candidate_rows": len(cand_rows),
               "candidate_closed": closed, "candidate_not_applicable": na_rows,
               "candidate_open": open_rows, "base_closed": base_closed}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"gap_matrix: {payload['gap_matrix']}  candidate {closed}/{len(cand_rows)} closed; "
              f"open={open_rows}; n/a={na_rows}; base {base_closed}/{len(base_rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
