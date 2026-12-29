#!/usr/bin/env python3
"""Statement-row gap table (base arm versus candidate arm).

Every row is one pure predicate over the package files (existence, published
constants, content markers, example labels).  Two arms are scored with the same
predicates:

* ``candidate`` — this package (default ``<package-root>``);
* ``base``      — a small snapshot of the "plain first submission" shape: a generic
  SKILL.md with advice only, no runtime engine, no measurement, no examples, no
  SUBMISSION.md, no GITHUB_URL.txt.  It is **constructed by the author** to make
  the comparison reproducible; this challenge had never been attempted before, so
  there is no real previous submission to score.

Usage::

    python3 tests/gap_matrix.py [<package-root>] [--base <base-dir>] [--out-dir <dir>] [--json]

Exit code 0 always; the JSON carries per-row closure for both arms.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True


def read(root: Path, relative: str) -> str:
    path = root / relative
    if path.is_file():
        return path.read_text(encoding="utf-8", errors="replace")
    return ""


def exists(root: Path, relative: str) -> bool:
    return (root / relative).is_file()


def has(root: Path, relative: str, *needles: str) -> bool:
    text = read(root, relative)
    return bool(text) and all(needle in text for needle in needles)


def any_file(root: Path, pattern: str) -> bool:
    return any(root.rglob(pattern))


def rows():
    """(id, statement basis, predicate)."""
    table = [
        ("D1", "task.md 3-1 S1 + 4 Harbor 提交入口 /app/submission/SKILL.md: the entry point is SKILL.md at the package root",
         lambda r: exists(r, "SKILL.md")),
        ("D2", "task.md 3-1 S1: SKILL.md carries a valid name/description YAML frontmatter",
         lambda r: bool(re.match(r"^---\n(.*?)\n---\n", read(r, "SKILL.md"), re.S))
         and "name:" in read(r, "SKILL.md").split("---")[1] and "description:" in read(r, "SKILL.md").split("---")[1]),
        ("D3", "task.md 3-1 S2: the scripts, config and text resources the Skill depends on are in the package",
         lambda r: exists(r, "scripts/label_relayout.py") and exists(r, "resources/typography-policy.json")),
        ("D4", "task.md 3-1 S3: documentation states how to call it, its inputs/outputs and its limits",
         lambda r: has(r, "README.md", "Usage", "inputs", "limits") or has(r, "SKILL.md", "Package map", "Limits")),
        ("D5", "task.md 3-3 M1: SUBMISSION.md sits at the package root under the fixed name",
         lambda r: exists(r, "SUBMISSION.md") and not any(r.glob("*/SUBMISSION.md"))),
        ("D6", "task.md 3-3 M2: the submission statement has a 好任务 heading",
         lambda r: bool(re.search(r"^#{1,3}\s*好任务", read(r, "SUBMISSION.md"), re.M))),
        ("D7", "task.md 3-3 M3: the submission statement has a 好作品 heading",
         lambda r: bool(re.search(r"^#{1,3}\s*好作品", read(r, "SUBMISSION.md"), re.M))),
        ("D8", "task.md 3-3 M4: the submission statement has a 好效果 heading",
         lambda r: bool(re.search(r"^#{1,3}\s*好效果", read(r, "SUBMISSION.md"), re.M))),
        ("D9", "task.md 3-3 M5: only verifications that were really run are described, with no invented benchmark score",
         lambda r: has(r, "SUBMISSION.md", "示例") and any(
             phrase in read(r, "SUBMISSION.md")
             for phrase in ("未实际运行过", "从未在平台", "不得声称", "不编造"))),
        ("D10", "task.md GitHub 5 分 row + 3-3 与既有约定的关系: GITHUB_URL.txt first line is the exact public directory",
         lambda r: read(r, "GITHUB_URL.txt").splitlines()[:1] == [
             "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/figure-text-repair-bilingual"]),
        ("D11", "task.md 3-3 文件类型: the package holds text files only",
         lambda r: not any_file(r, "*.png") and not any_file(r, "*.pdf") and not any_file(r, "*.ttf")),
        ("D12", "task.md 3-3 凭证: no account, password, token or API key anywhere in the package",
         lambda r: not re.search(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}",
                                 "".join(p.read_text(encoding="utf-8", errors="replace") for p in r.rglob("*") if p.is_file()
                                         and not p.name.startswith("MANIFEST")))),
        ("D13", "task.md 4 Harbor 运行时输入: /input/case.json and task.md are read at run time",
         lambda r: has(r, "scripts/label_relayout.py", "/input/case.json", "task.md")),
        ("D14", "task.md 4 Harbor 结果元数据文件: result.json carries case_id and every output_contract field",
         lambda r: has(r, "scripts/label_relayout.py", "case_id", "output_contract") and "result.json" in read(r, "SKILL.md")),
        ("D15", "task.md 4 Harbor 实际结果目录 /app/output: the output directory comes from the case contract, default /app/output",
         lambda r: "/app/output" in read(r, "scripts/label_relayout.py")),
        ("D16", "task.md 4 Harbor Skill 文本资源限制: <=50 UTF-8 text files, <=2 MB total, <=500 KB per file, no symlink",
         lambda r: len([p for p in r.rglob('*') if p.is_file()]) <= 50
         and sum(p.stat().st_size for p in r.rglob('*') if p.is_file()) <= 2_000_000
         and max((p.stat().st_size for p in r.rglob('*') if p.is_file()), default=0) <= 500_000
         and not any(p.is_symlink() for p in r.rglob('*'))),
        ("D17", "task.md 4 Harbor 参考执行预算: the runtime tool is offline, deterministic and below the budget",
         lambda r: has(r, "scripts/resource_guard.py", "max_seconds"),
         ),
        ("D18", "task.md 4 Harbor 真实性要求: unperformed checks are never claimed",
         lambda r: "no claim of a check that did not run" in read(r, "resources/typography-policy.json")),
        ("D19", "worker rule: a runnable entry also exists at the package root, beside SKILL.md",
         lambda r: exists(r, "relayout.py") and "label_relayout.py" in read(r, "relayout.py")),
        ("D20", "worker rule: the documented invocation works from any working directory and under python -X utf8",
         lambda r: "cwd" in read(r, "README.md").lower() or "working directory" in read(r, "README.md").lower()),

        ("O1", "task.md 2 文字、数字和符号是否准确: exact replacement text is planned and re-measured (L1)",
         lambda r: "L1" in read(r, "resources/typography-policy.json") and "text_exact" in read(r, "resources/typography-policy.json")),
        ("O2", "task.md 2 文字、数字和符号是否准确: scientific symbols/units get composite superscripts and a spacing rule",
         lambda r: "SUPERSCRIPTS" in read(r, "scripts/label_relayout.py") and "space_before_unit" in read(r, "resources/typography-policy.json")),
        ("O3", "task.md 2 语言版本是否符合要求: the language requirement is decided from case material (L3, C5, C8)",
         lambda r: has(r, "resources/typography-policy.json", "language_requirement_sourced", "only_requested_language_versions")),
        ("O4", "task.md 2 文字排版是否清楚易读: size search, wrapping and line-break legality are enforced (L6, L7, L8)",
         lambda r: has(r, "resources/typography-policy.json", "size_within_box", "font_size_not_degenerate", "line_break_legal")),
        ("O5", "task.md 2 遮挡关键图形: the box may only grow into ink-free space and text is clipped to the box",
         lambda r: "growth_requires_free_ink" in read(r, "resources/typography-policy.json")
         and "text_clipped_to_box" in read(r, "scripts/label_relayout.py")),
        ("O6", "task.md 2 不该改的图形和关系是否保持原样: zero changed pixels outside the target boxes (C1)",
         lambda r: has(r, "resources/typography-policy.json", "preserved_outside_targets", "preserved_outside_targets_max_changed_px")),
        ("O7", "task.md 3-2 P1: the corrected figure is really written for the requested language version",
         lambda r: has(r, "scripts/label_relayout.py", "figure.png") or "figure.png" in read(r, "SKILL.md")),
        ("O8", "task.md 3-2 P2: a label check result is written with measured evidence",
         lambda r: "labels_check.json" in read(r, "resources/typography-policy.json")),
        ("O9", "task.md 3-2 P3: result.json follows the unified outer contract",
         lambda r: "output_contract" in read(r, "resources/typography-policy.json")),
        ("O10", "task.md 5 输入材料: original image, targets, replacement text / term list and font requirements are all read",
         lambda r: has(r, "scripts/label_relayout.py", "original.png", "font_rules", "terms.json", "targets.json")),
        ("O11", "task.md 5 已给定信息 + 能力边界: term conversion comes from the provided glossary only (C10)",
         lambda r: "glossary_only_translation" in read(r, "resources/typography-policy.json")),
        ("O12", "task.md 5 支持的变化范围: typo, symbol, length and language variations are all exercised",
         lambda r: exists(r, "tests/case_shape_matrix.py") and "superscript_units" in read(r, "tests/case_shape_matrix.py")),
        ("O13", "task.md 5 能力边界: a scientific qualifier is never dropped to shorten the label (L2)",
         lambda r: "no_scientific_qualifier_dropped" in read(r, "resources/typography-policy.json")),
        ("O14", "task.md 5 能力边界: a Chinese prompt never flips an English figure to Chinese (prompt_language_is_no_evidence)",
         lambda r: "prompt_language_is_no_evidence" in read(r, "resources/typography-policy.json")),

        ("Q1", "worker rule: a deterministic self-test is shipped",
         lambda r: exists(r, "scripts/self_test.py") and "deterministic" in read(r, "scripts/label_relayout.py").lower()),
        ("Q2", "worker rule: a fast public pre-check under one second is shipped",
         lambda r: exists(r, "scripts/precheck.py") and "precheck_max_ms" in read(r, "scripts/precheck.py")),
        ("Q3", "worker rule: a resource guard about 3x the shipped example is shipped",
         lambda r: exists(r, "scripts/resource_guard.py") and "GUARD_WIDTH" in read(r, "scripts/resource_guard.py")),
        ("Q4", "worker rule: an honest same-input A/B labelled illustrative is shipped",
         lambda r: exists(r, "scripts/ab_harness.py") and "illustrative" in read(r, "scripts/ab_harness.py").lower()),
        ("Q5", "worker rule: every enforced threshold lives in one constant source and drift is checked",
         lambda r: "POLICY_MIRROR_JSON" in read(r, "scripts/label_relayout.py")
         and "policy_mirror_equals_policy_file" in read(r, "scripts/precheck.py")),
        ("Q6", "worker rule: every decision and check carries an attributed basis",
         lambda r: all("basis" in item for item in json.loads(read(r, "resources/typography-policy.json") or "{}").get("checks", []))
         and 'row["basis"]' not in read(r, "scripts/label_relayout.py")
         and '"basis": entry.get("basis", "")' in read(r, "scripts/label_relayout.py")),
        ("Q7", "worker rule: the statement-row gap table is published",
         lambda r: exists(r, "tests/gap_matrix.py")),
        ("Q8", "worker rule: no blocking gate or refusal path — the tool always exits 0 and still writes the deliverables",
         lambda r: "advisory_exit_code" in read(r, "resources/typography-policy.json")
         and "always exits 0" in read(r, "scripts/label_relayout.py")),
        ("Q9", "worker rule: examples ship with hand-written expectations",
         lambda r: exists(r, "examples/cases.json") and '"expect"' in read(r, "examples/cases.json")),
        ("Q10", "worker rule: one entry point runs the whole test suite",
         lambda r: exists(r, "tests/run_tests.py")),
        ("Q11", "worker rule: an independent re-measurement of the written figure is shipped",
         lambda r: exists(r, "scripts/verify_labels.py")),
        ("Q12", "worker rule: MANIFEST is generated last and its hashes are verified",
         lambda r: exists(r, "MANIFEST.txt") and "MANIFEST.txt" in read(r, "tests/validate_package.py")),
    ]
    return table


NOT_APPLICABLE = [
    ("NA1", "task.md 3-2: the platform supplies the hidden test material and grades the run",
     "owned by Bohrium; the package cannot and must not contain the hidden cases"),
    ("NA2", "task.md 2 评分维度: the platform scores and ranks each attempt",
     "owned by Bohrium; no contest score, ranking or baseline is claimed in the package"),
    ("NA3", "workflow section 7: anonymous read-back of the GitHub link",
     "performed by the main agent after publication; the package only pins GITHUB_URL.txt"),
]


def score(root: Path) -> dict:
    closed = {}
    detail = {}
    for row_id, basis, predicate in rows():
        try:
            ok = bool(predicate(root))
        except Exception as exc:  # a predicate must never hide an error
            ok = False
            detail[row_id] = f"predicate error: {type(exc).__name__}: {exc}"
        closed[row_id] = ok
    return {"closed": closed, "predicate_errors": detail,
            "count": sum(1 for value in closed.values() if value), "total": len(closed)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Statement-row gap table.")
    parser.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--base", default=None)
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    base = Path(args.base).resolve() if args.base else (root.parent.parent / "base")
    candidate = score(root)
    base_arm = score(base) if base.is_dir() else {"closed": {row_id: False for row_id, _, _ in rows()},
                                                 "count": 0, "total": len(rows()),
                                                 "note": f"base snapshot not found at {base}"}
    table = []
    for row_id, basis, _ in rows():
        table.append({"row": row_id, "candidate_closed": candidate["closed"][row_id],
                      "base_closed": base_arm["closed"].get(row_id, False), "basis": basis})
    report = {"candidate": {"closed": candidate["count"], "total": candidate["total"],
                            "open": [r for r, v in candidate["closed"].items() if not v]},
              "base": {"dir": str(base), "closed": base_arm["count"], "total": base_arm["total"],
                       "note": "constructed plain-first-submission snapshot; this challenge was never attempted before"},
              "not_applicable": [{"row": row, "basis": basis, "owner": owner} for row, basis, owner in NOT_APPLICABLE],
              "rows": table,
              "predicate_errors": candidate["predicate_errors"]}
    if args.out_dir:
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "gap-candidate.json").write_text(json.dumps(report["candidate"], ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "gap-base.json").write_text(json.dumps(report["base"], ensure_ascii=False, indent=2), encoding="utf-8")
        lines = ["# GAP TABLE — statement deliverable rows (base versus candidate)", "",
                 f"- candidate: **{report['candidate']['closed']}/{report['candidate']['total']} closed**, "
                 f"open: {report['candidate']['open'] or 'none'}",
                 f"- base arm: **{report['base']['closed']}/{report['base']['total']} closed** "
                 f"({report['base']['note']})", ""]
        lines.append("| row | closed (candidate) | closed (base) | statement basis |")
        lines.append("|---|---|---|---|")
        for item in table:
            lines.append(f"| {item['row']} | {'yes' if item['candidate_closed'] else '**no**'} | "
                         f"{'yes' if item['base_closed'] else 'no'} | {item['basis']} |")
        lines.append("")
        lines.append("## not applicable")
        for row, basis, owner in NOT_APPLICABLE:
            lines.append(f"- **{row}** — {basis}: {owner}")
        lines.append("")
        lines.append("> Every row is one pure predicate over package files (existence, published constants, content")
        lines.append("> markers, example labels), recomputed by `tests/gap_matrix.py`.")
        (out / "GAP_TABLE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[gap-matrix] candidate={report['candidate']['closed']}/{report['candidate']['total']} "
                     f"base={report['base']['closed']}/{report['base']['total']} "
                     f"open={report['candidate']['open']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
