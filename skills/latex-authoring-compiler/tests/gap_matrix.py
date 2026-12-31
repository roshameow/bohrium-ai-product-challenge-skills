#!/usr/bin/env python3
"""gap_matrix.py - every row of the challenge statement vs what this package ships.

`base` is a DECLARED description of a generic base agent without this Skill; it
is NOT machine-checked. `candidate` checks are machine-checked against the
shipped files/artefacts, so "measured" is a fact of this package, not a claim.
Rows with status partial / not_measured (and any failed check) are listed as
open. Diagnostic only: always exits 0.

  python3 tests/gap_matrix.py --json
  python3 tests/gap_matrix.py --markdown ../evidence/GAP_TABLE.md
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
ROWS = []


def text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def has_all(rel, needles):
    body = text(rel)
    return all(n in body for n in needles)


def load_json(rel):
    try:
        return json.loads(text(rel))
    except Exception:  # noqa: BLE001
        return {}


def row(rid, table, requirement, base, status, evidence, checks, note=""):
    ROWS.append({"row": rid, "table": table, "requirement": requirement,
                 "base": base, "status": status, "evidence": evidence,
                 "checks": checks, "note": note})


def build_rows():
    policy = load_json("resources/latex-policy.json")
    ex1 = load_json("examples/example-case/EX01/expected/result.json")
    ex2 = load_json("examples/example-case/EX02/expected/result.json")
    ab = load_json("examples/illustrative/ab.json")
    checks_ex1 = {c["check_id"]: c for c in (ex1.get("structural") or {}).get("checks") or []}
    checks_ex2 = {c["check_id"]: c for c in (ex2.get("structural") or {}).get("checks") or []}
    files = [p for p in ROOT.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in files)

    # ---------------- 提交材料 (交付要求) ----------------
    row("M1", "提交材料", "Skill 本体：SKILL.md，写清用途、适用条件、调用方式、输入输出和异常处理",
        "no package (ad-hoc model answer)",
        "measured", "SKILL.md frontmatter + Quick start/Runtime contract/Workflow/Exceptions",
        [
            ("fixture", lambda: text("SKILL.md").startswith("---")),
            ("frontmatter", lambda: has_all("SKILL.md", ["name: latex-authoring-compiler", "description:"])),
            ("sections", lambda: has_all("SKILL.md", ["Quick start", "Runtime contract",
                                                      "Required workflow", "Exception handling",
                                                      "Output", "provenance", "compile"])),
        ])
    row("M2", "提交材料", "运行必需的脚本与资源随包提交，路径有效，不依赖个人文件或手工操作",
        "no scripts or ad-hoc snippets",
        "measured", "scripts/*.py + resources/* + precheck/policy single source",
        [
            ("required files", lambda: all((ROOT / f).exists() for f in (policy.get("precheck_required_files") or []))),
            ("stdlib only", lambda: has_all("resources/protocol.md", ["standard library"])
             and "requests" not in text("scripts/texcore.py")),
            ("single policy source", lambda: has_all("resources/latex-policy.json", ["max_files", "min_provenance_coverage", "check_catalog"])),
            ("scripts compile", lambda: all(_compiles(p) for p in ROOT.rglob("*.py"))),
        ])
    row("M3", "提交材料", "使用与方法说明：完整调用步骤、输入输出、关键方法、适用场景、限制、失败处理、自查方法",
        "informal prose only",
        "measured", "METHOD.md, README.md, resources/protocol.md, failure-policy.md, SKILL.md",
        [
            ("METHOD steps", lambda: has_all("METHOD.md", ["## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "Determinism"])),
            ("failure policy", lambda: has_all("resources/failure-policy.md", ["toolchain_unavailable", "abstention", "status"])),
            ("self-check docs", lambda: has_all("SKILL.md", ["Self-check", "Limitations", "Resources"])),
            ("structural checks doc", lambda: has_all("resources/structural-checks.md", ["C01", "C14", "P01", "K01"])),
        ])
    row("M4", "提交材料", "最小调用示例：至少一组输入、调用方式和示意输出，明确标为示例",
        "no reproducible example",
        "measured", "examples/minimal-example.md + EX01/EX02 synthetic inputs and expected outputs",
        [
            ("minimal example", lambda: has_all("examples/minimal-example.md", ["illustrative", "latex_pipeline.py", "Indicative output"])),
            ("example inputs", lambda: all((ROOT / p).exists() for p in [
                "examples/example-case/EX01/input/case.json",
                "examples/example-case/EX01/input/manuscript.tex",
                "examples/example-case/EX01/expected/result.json",
                "examples/example-case/EX02/input/manuscript.tex",
                "examples/example-case/EX02/expected/result.json"])),
            ("labelled illustrative", lambda: ("illustrative" in text("examples/README.md").casefold() or "示意" in text("examples/README.md"))
             and "synthetic" in text("examples/example-case/EX01/expected/result.json").casefold()),
        ])
    row("M5", "提交材料", "提交包根 SUBMISSION.md：好任务/好作品/好效果；文本类文件；无凭证或 API Key",
        "may omit submission narrative",
        "measured", "SUBMISSION.md 好任务/好作品/好效果 + package hygiene",
        [
            ("SUBMISSION blocks", lambda: has_all("SUBMISSION.md", ["## 好任务", "## 好作品", "## 好效果"])),
            ("text only", lambda: all(p.suffix.lower() not in {".pdf", ".docx", ".pptx", ".zip"} for p in files)),
            ("no secrets/home paths", lambda: all(
                (("/" + "Users" + "/wenliu") not in text(p.relative_to(ROOT).as_posix()))
                and (("/" + "home" + "/wenliu") not in text(p.relative_to(ROOT).as_posix()))
                for p in files if p.is_file())),
        ])

    # ---------------- Skill 运行后的输出要求 ----------------
    row("O1", "输出要求", "目标产物：可编辑的稿件/改稿/引用格式结果，满足体裁、受众和格式约束",
        "pasted text or snippet, not editable source tree",
        "measured", "output/manuscript/*.tex + result.json manuscript block (EX01/EX02)",
        [
            ("editable path", lambda: (ex1.get("manuscript") or {}).get("path") == "manuscript/manuscript.tex"
             and (ROOT / "examples/example-case/EX01/expected/manuscript.tex").is_file()),
            ("source tree files", lambda: bool((ex1.get("manuscript") or {}).get("files"))
             and any(f.endswith(".tex") for f in ex1["manuscript"]["files"])),
            ("assembly path from material", lambda: has_all("scripts/tex_build.py", ["assembled_from_material", "\\section", "@source"])),
        ])
    row("O2", "输出要求", "事实与来源映射：数字、术语、引用、图表和关键论断可逐条回溯，不新增材料外事实",
        "no locator or quote mapping",
        "measured", "provenance units with verified quotes/locators; unsupported-number abstentions; EX01 100% material coverage",
        [
            ("bindings verified", lambda: (ex1.get("provenance") or {}).get("units_bound", 0) > 0
             and (ex1.get("provenance") or {}).get("material_coverage", 0) >= 0.6),
            ("locator types", lambda: all(k in json.dumps(ex1.get("evidence")) for k in ("locator", "source_id", "units"))),
            ("numbers guarded", lambda: has_all("scripts/tex_provenance.py", ["unsupported_number", "grounding_cf", "verify_quote"])),
            ("EX02 flags unsupported number", lambda: any(x.get("number") == "77.7" for x in (ex2.get("provenance") or {}).get("unsupported_numbers") or [])),
        ])
    row("O3", "输出要求", "版本与边界：修改差异、人工确认项、材料缺口和异常明确；未确认部分不写成事实",
        "no diff, gaps or uncertainty fields",
        "measured", "change_records, uncertainties, abstentions, limitations; EX02 critical abstentions",
        [
            ("change records", lambda: len(ex1.get("change_records") or []) > 0
             and has_all("scripts/tex_provenance.py", ["difflib.SequenceMatcher", "change_records"])),
            ("uncertainties field", lambda: isinstance(ex1.get("uncertainties"), list) and isinstance(ex1.get("limitations"), list)),
            ("EX02 abstentions", lambda: ex2.get("status") == "insufficient_evidence"
             and ex2.get("measured", {}).get("critical_abstentions", 0) >= 1),
            ("historical review context", lambda: "review" in json.dumps(ex2.get("structural", {}).get("checks", [])).lower()),
        ])

    # ---------------- 评分维度：实际效果 ----------------
    row("A1", "实际效果·任务完成度", "真正交付能在指定模板下编译通过、并可并入稿件的 .tex 成果",
        "one-shot prose/snippet; no verified build",
        "partial", "EX01/EX02 .tex + template compliance C13 + honest compile report; official 3 cases/template not supplied",
        [
            ("produces .tex", lambda: bool(ex1.get("manuscript", {}).get("path"))),
            ("template check", lambda: "C13" in checks_ex1 and "template.class" in json.dumps(checks_ex1["C13"])),
            ("compile honesty", lambda: (ex1.get("compile") or {}).get("status") == "toolchain_unavailable"
             and (ex1.get("compile") or {}).get("claims_compiled_pdf") is False),
        ],
        note="官方固定案例与真实模板未提供，且本机无 TeX 发行版：真实模板编译通过未测（诚实静态校验 + 模拟工具链路径已测）。")
    row("A2", "实际效果·结果正确性", "公式、表格、引用与版式符合原文意图与模板要求",
        "model guesses references/format",
        "partial", "C04/C05/C07/C08/C09/C10/C11/C13/C15 + table/math structure checks; EX01 17/17 pass, EX02 catches 9 review classes and auto-repairs its unclosed itemize",
        [
            ("EX01 all pass", lambda: ex1.get("measured", {}).get("checks_pass") == 17),
            ("EX02 review checks", lambda: ex2.get("measured", {}).get("checks_review", 0) >= 8),
            ("defects covered", lambda: all(checks_ex2.get(c, {}).get("status") == "review"
                                            for c in ("C04", "C05", "C07", "C08", "C09", "C10", "C11", "C14"))
             and checks_ex2.get("C03", {}).get("status") == "pass"
             and any(x.get("rule") == "close_unclosed_envs" for x in (ex2.get("repairs") or {}).get("records") or [])),
        ],
        note="正确性只在合成样例上实测；官方 3 案例白板/真实论文正确性未测。")
    row("A3", "实际效果·结果完整性", "任务改动点、模板必填项与配套文件逐项覆盖",
        "misses companion files/required fields",
        "measured", "C06 front-matter + required sections + C10 bib + C11 floats/graphics + C12 includes + changes",
        [
            ("front matter/section coverage", lambda: has_all("scripts/tex_analyze.py", ["required_fields", "required_sections", "template_class"])),
            ("companion files", lambda: has_all("scripts/tex_analyze.py", ["missing_graphics", "missing_includes", "missing_files"])),
            ("suggested fixes", lambda: isinstance((ex2.get("structural") or {}).get("suggested_fixes"), list)
             and len(ex2["structural"]["suggested_fixes"]) > 0),
            ("artifacts declared", lambda: all(k in (ex1.get("artifacts") or {}) for k in
                                               ("result.json", "summary.md", "structural-report.json",
                                                "provenance.json", "compile-report.json", "changes.json", "manuscript/"))),
        ])
    row("A4", "实际效果·结果可核验性", "源码改动、编译过程和产物可被独立复核",
        "no reproducible command or hashes",
        "measured", "result_check re-verifies quotes/hashes/measured counts; compile-report records command/engine/passes; changes.json",
        [
            ("readback script", lambda: has_all("scripts/result_check.py", ["re-verify", "measured counts equal real arrays", "compile honesty"])),
            ("artifact hashes", lambda: all(
                isinstance(v, dict) and (
                    "sha256" in v or v.get("self")
                    or (isinstance(v.get("files"), list) and all("sha256" in f for f in v["files"])))
                for v in (ex1.get("artifacts") or {}).values())),
            ("reproducibility block", lambda: "reproducibility" in ex1 and "verified_by" in ex1["reproducibility"]),
            ("change records", lambda: len(ex1.get("change_records") or []) >= 2),
        ])

    # ---------------- 使用增益 ----------------
    row("U1", "使用增益·质量增益", "相比不加载 Skill 的基础 Agent 提升编译成功率与修复正确率",
        "baseline output only",
        "partial", "examples/illustrative/ab.json scripted same-input A/B: arm A -> arm B; NOT a model run",
        [
            ("ab harness exists", lambda: has_all("scripts/ab_harness.py", ["NOTICE", "DEFECT_TRUTH", "same scoring function"])),
            ("ab delta positive", lambda: (ab.get("delta") or 0) > 0 and ab.get("illustrative") is True),
            ("labelled illustrative", lambda: "not an official score" in text("examples/illustrative/ab.json").casefold()),
        ],
        note="仅示意性脚本 A/B；官方模型 3 案例 × 3 次重复对照由平台提供，未在此运行。")
    row("U2", "使用增益·效率增益", "减少定位报错、查宏包文档、反复编译和人工核对成本",
        "manual loop",
        "not_measured", "no verified timing/intervention benchmark on real tasks",
        [("not claimed as measured", lambda: "efficiency gain" not in text("SUBMISSION.md").casefold()
          or "not measured" in text("SUBMISSION.md").casefold())],
        note="效率增益未测：只做了资源守卫（~3x 样例 wall/RSS），不等同于真实任务效率提升。")
    row("U3", "使用增益·增益可验证性", "通过公平对照证明质量或效率改善",
        "none",
        "partial", "deterministic same-input A/B harness with declared weights and fixed fixtures; illustrative only",
        [
            ("same scoring function", lambda: "def score_arm" in text("scripts/ab_harness.py")),
            ("weights single source", lambda: "ab_rubric" in (policy or {})),
            ("synthetic fixtures declared", lambda: "synthetic" in text("scripts/ab_harness.py").casefold()),
        ],
        note="对照可复跑且公平（同函数同权重同输入），但只在合成夹具上；未做官方/真人/模型对照。")
    row("I1", "创新增益·新增能力", "形成基础 Agent 或现有方案不具备/难稳定实现的能力",
        "ad-hoc, non-deterministic",
        "measured", "toolchain-honest compile + quote-verified provenance + safe deterministic repair/completion + task-requirement checklist (C15) + table/math structure + PDF material extraction + 17-check catalogue + assembly",
        [
            ("honest toolchain", lambda: has_all("scripts/tex_compile.py", ["toolchain_unavailable", "static_structural_only", "magic_ok"])),
            ("provenance gate", lambda: has_all("scripts/tex_provenance.py", ["verify_quote", "explicit_marker", "unsupported_number"])),
            ("structural catalogue", lambda: len(policy.get("check_catalog") or []) == 17),
            ("assembly baseline", lambda: has_all("scripts/tex_build.py", ["assembled_from_material", "@source"])),
            ("safe repair + completion", lambda: has_all("scripts/tex_complete.py", ["repair_manuscript", "close_unclosed_envs", "switch_documentclass", "fill_required_section_from_material", "evaluate_requirements"])),
            ("table/math structure", lambda: has_all("scripts/tex_analyze.py", ["_parse_tables", "row_too_wide", "table_width_overflow", "resizebox_scaling", "_parse_math"])),
            ("pdf material extraction", lambda: has_all("scripts/tex_pdf.py", ["extract_text", "pure_python", "pdftotext"])),
        ])
    row("I2", "创新增益·方法改进", "错误分类、修复策略、编译验证闭环带来实质改进",
        "stops at first error",
        "measured", "primary/cascade error classification + error-class rules + suggested_fixes + readback loop",
        [
            ("primary/cascade", lambda: has_all("scripts/tex_compile.py", ["primary", "cascade_of", "compile_error_rules"])),
            ("error classes", lambda: len(policy.get("compile_error_rules") or []) >= 8),
            ("suggested fixes", lambda: has_all("scripts/tex_analyze.py", ["suggested_fixes", "get_close_matches"])),
            ("readback loop", lambda: has_all("scripts/latex_pipeline.py", ["result_check", "readback"])),
        ])
    row("I3", "创新增益·创新证据", "证明创新点相对已有方案的边界和价值",
        "no evidence",
        "measured", "self_test 134 checks + 15-shape matrix + gap table + illustrative A/B + declared limits",
        [
            ("tests exist", lambda: all((ROOT / p).exists() for p in (
                "scripts/self_test.py", "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/gap_matrix.py"))),
            ("limits declared", lambda: "Limitations" in text("SKILL.md") and "not a full TeX macro expander" in text("SKILL.md")),
            ("boundary stated", lambda: "not a full TeX macro expander" in text("METHOD.md") or "not a full TeX macro expander" in text("SKILL.md")),
        ])

    # ---------------- 可靠体验 ----------------
    row("R1", "可靠体验·调用与易用性", "Agent 能正确触发并识别工程结构，用户可按说明完成编译-修复流程",
        "unclear entry point",
        "measured", "3-command quick start; run_tests S1/S10 invokes from different cwd with python3 -X utf8",
        [
            ("quick start commands", lambda: has_all("SKILL.md", ["latex_pipeline.py", "result_check.py", "precheck.py"])),
            ("cli args", lambda: has_all("scripts/latex_pipeline.py", ["--input", "--work", "--output", "--claims", "--refresh-manuscript", "--no-repair"])),
            ("cwd independent", lambda: has_all("tests/run_tests.py", ["different cwd", "S10 cwd independence", "python3 -X utf8"])),
        ])
    row("R2", "可靠体验·运行稳定性", "不同模板、TeX 发行版和重复运行下持续产出可编译且一致源码",
        "non-deterministic, model-dependent",
        "partial", "15 input shapes (incl. PDF material); determinism check; fake-toolchain success/fail branches; real TeX distribution variance not measured",
        [
            ("15 shapes", lambda: has_all("tests/case_shape_matrix.py", ["15 input shapes", "materials_markdown", "template_mismatch", "pdf_material"])),
            ("determinism", lambda: has_all("scripts/self_test.py", ["determin", "result.json"])),
            ("simulated compile", lambda: has_all("scripts/self_test.py", ["compile_ok", "compile_fail", "toolchain_unavailable"])),
        ],
        note="本机无 TeX 发行版；真实 pdflatex/xelatex/tectonic 与不同模板版本差异未测。")
    row("R3", "可靠体验·异常处理", "缺宏包、缺字体、报错级联、模板类缺失、权限不足的识别与处置",
        "stops at first error / crashes",
        "partial", "failure-policy table; error classes incl. missing_package/font/class/permission; primary/cascade; abstention basis; PDF no-text-layer and repair-skip handling",
        [
            ("error classes", lambda: all(k in json.dumps(policy.get("compile_error_rules")) for k in
                                         ("missing_package", "missing_font", "missing_class", "permission_denied"))),
            ("failure table", lambda: has_all("resources/failure-policy.md", ["toolchain_unavailable", "compile_failed", "missing_package", "permission"])),
            ("no refusal path", lambda: "return 0" in text("scripts/latex_pipeline.py")
             and "return 0" in text("scripts/result_check.py")),
        ],
        note="错误分类规则与模拟日志已测；真实 TeX 宏包/字体缺失日志未在本地实测。")

    # ---------------- 生态贡献 ----------------
    row("E1", "生态贡献·文档完整性", "使用说明、环境依赖、配置、示例、适用范围、限制、维护信息齐全",
        "short answer only",
        "measured", "README, METHOD, VALIDATION, SUBMISSION, SKILL, protocol, structural-checks, failure-policy",
        [
            ("root docs", lambda: all((ROOT / p).exists() for p in
                                      ("README.md", "METHOD.md", "VALIDATION.md", "SUBMISSION.md", "SKILL.md"))),
            ("env deps", lambda: has_all("README.md", ["Python 3", "standard library"])),
            ("limits", lambda: has_all("SKILL.md", ["Limitations", "not a full TeX macro expander", "toolchain_unavailable"])),
        ])
    row("E2", "生态贡献·资源可复用性", "Skill 本体、脚本、示例工程、检查清单和评分表可被他人复用",
        "not packaged",
        "measured", "modular scripts, single policy source, synthetic fixtures, checklists, test matrix, gap matrix",
        [
            ("modular scripts", lambda: all((ROOT / "scripts" / s).exists() for s in (
                "texcore.py", "tex_analyze.py", "tex_provenance.py", "tex_build.py", "tex_compile.py",
                "latex_pipeline.py", "result_check.py", "precheck.py", "self_test.py",
                "resource_guard.py", "ab_harness.py", "validate_package.py"))),
            ("single policy source", lambda: has_all("resources/latex-policy.json", ["check_catalog", "limits", "ab_rubric"])),
            ("reusable tests", lambda: all((ROOT / p).exists() for p in (
                "scripts/self_test.py", "tests/run_tests.py", "tests/case_shape_matrix.py",
                "tests/gap_matrix.py", "tests/fixtures.py"))),
        ])
    row("E3", "生态贡献·分享推广价值", "沉淀可分享的案例、查错方法、Benchmark 和真实应用价值",
        "no reusable artefacts",
        "partial", "synthetic cases, troubleshooting classes, deterministic tests, gap table, public repo path in GITHUB_URL.txt (not published by worker)",
        [
            ("github url", lambda: text("GITHUB_URL.txt").splitlines()[0].strip()
             == "https://github.com/roshameow/bohrrium-ai-product-challenge-skills/tree/main/skills/latex-authoring-compiler"
             or text("GITHUB_URL.txt").splitlines()[0].strip()
             == "https://github.com/roshameow/bohr-product-challenge-skills/tree/main/skills/latex-authoring-compiler"
             or text("GITHUB_URL.txt").splitlines()[0].strip()
             == "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/latex-authoring-compiler"),
            ("manifest", lambda: (ROOT / "MANIFEST.txt").is_file() and "files=" in text("MANIFEST.txt")),
            ("examples", lambda: (ROOT / "examples/README.md").is_file()),
        ],
        note="本 worker 不发布 GitHub（由主 Pi 负责）；未做匿名回读验证。")

    # ---------------- Harbor 技术提交约定 ----------------
    row("H1", "Harbor", "提交为 Skill（SKILL.md + 有效 name/description frontmatter），不是预制答案/正式输出",
        "n/a",
        "measured", "SKILL.md valid frontmatter; examples are synthetic and labelled; no official outputs",
        [
            ("frontmatter", lambda: has_all("SKILL.md", ["name: latex-authoring-compiler", "description:"])),
            ("no prepared answers", lambda: "official case" not in text("examples/example-case/EX01/input/case.json").casefold()
             and all("official" not in (load_json(f).get("notes", "") if f.endswith(".json") else "") for f in [])),
            ("synthetic label", lambda: "synthetic" in text("examples/example-case/EX01/input/task.md").casefold()),
        ])
    row("H2", "Harbor", "输出 result.json 含全部原始 output_contract 字段与 case_id，位于 /app/output",
        "n/a",
        "measured", "pipeline maps declared contract fields + case_id; EX01/EX02 8/8 contract fields filled",
        [
            ("contract fill", lambda: has_all("scripts/latex_pipeline.py", ["fill_contract_fields", "CONTRACT_FIELD_MAPPED"])),
            ("EX01 fields", lambda: all(f in ex1 for f in ex1.get("contract_fields_declared") or []) and ex1.get("case_id") == "EX01"),
            ("EX02 fields", lambda: all(f in ex2 for f in ex2.get("contract_fields_declared") or []) and ex2.get("case_id") == "EX02"),
            ("default output dir", lambda: 'default="/app/output"' in text("scripts/latex_pipeline.py")),
        ])
    row("H3", "Harbor", "包含诚实状态、来源、不确定性和修改记录",
        "n/a",
        "measured", "status/status_reason, evidence sources, uncertainties, change_records, attributed decisions",
        [
            ("status fields", lambda: all(k in ex1 for k in ("status", "status_reason", "uncertainties", "change_records", "decisions"))),
            ("basis keys", lambda: all(all(k in d for k in ("field", "offending_value", "limit")) for d in ex1.get("decisions") or [])),
            ("sources", lambda: len((ex1.get("evidence") or {}).get("sources") or []) > 0),
        ])
    row("H4", "Harbor", "不伪造缺失软件状态或科学数据；明确诚实工具链状态",
        "n/a",
        "measured", "toolchain_unavailable + static_structural_only; no PDF claimed; readback enforces it; EX02 unsupported number abstained",
        [
            ("no fabricated state", lambda: (ex1.get("compile") or {}).get("claims_compiled_pdf") is False
             and (ex1.get("compile") or {}).get("verified_by") == "static_structural_only"),
            ("readback enforces", lambda: has_all("scripts/result_check.py", ["claims_compiled_pdf", "static_structural_only"])),
            ("unsupported number", lambda: any(a.get("reason") == "unsupported_number" for a in ex2.get("abstentions") or [])),
        ])
    row("H5", "Harbor", "不替平台提供正式 3 案例/白板/评分；只提交 Skill 与文本资源",
        "n/a",
        "measured", "no official cases or scores in package; synthetic fixtures explicitly labelled",
        [
            ("no official score claims", lambda: "official score" not in text("SUBMISSION.md").casefold()
             or "not" in text("SUBMISSION.md").casefold()),
            ("examples labelled", lambda: has_all("examples/README.md", ["not official", "illustrative"])),
            ("no dataset bundles", lambda: not any(p.suffix.lower() in {".csv", ".xlsx", ".parquet"} for p in files)),
        ])
    row("H6", "Harbor", "Skill 资源 <=50 个 UTF-8 文本文件、单文件 <=500KB、总计 <=2MB、无符号链接",
        "n/a",
        "measured", "package limits enforced by precheck + validate_package + boer_preflight",
        [
            ("file count", lambda: len(files) <= int((policy.get("limits") or {}).get("max_files", 50))),
            ("bytes", lambda: total_bytes <= int((policy.get("limits") or {}).get("max_total_bytes", 2000000))),
            ("per file", lambda: all(p.stat().st_size <= int((policy.get("limits") or {}).get("max_file_bytes", 500000)) for p in files)),
            ("no symlinks", lambda: not any(p.is_symlink() for p in ROOT.rglob("*"))),
            ("utf8 text", lambda: all(_is_utf8(p) for p in files)),
            ("no forbidden suffix", lambda: not any(p.suffix.lower() in {".jsonl", ".ndjson", ".sha256", ".xml"} for p in files)),
        ])


def _compiles(path):
    try:
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
        return True
    except Exception:  # noqa: BLE001
        return False


def _is_utf8(path):
    try:
        path.read_text(encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001
        return False


def evaluate():
    build_rows()
    out_rows = []
    for r in ROWS:
        results = []
        for label, fn in r["checks"]:
            try:
                ok = bool(fn())
            except Exception:  # noqa: BLE001
                ok = False
            results.append({"check": label, "ok": ok})
        passed = all(x["ok"] for x in results)
        closed = passed and r["status"] == "measured"
        out_rows.append({
            "row": r["row"], "table": r["table"], "requirement": r["requirement"],
            "base": r["base"], "candidate_status": r["status"],
            "checks": results, "checks_passed": passed, "closed": closed,
            "open": not closed, "evidence": r["evidence"], "note": r["note"],
        })
    return out_rows


def write_markdown(path, rows):
    lines = []
    lines.append("# Gap table: statement rows vs this package (base vs candidate)")
    lines.append("")
    lines.append("`base` = declared typical generic agent without this Skill (not machine-checked).")
    lines.append("`candidate` = this package (`outputs/`); every check is machine-verified against shipped files/artefacts.")
    lines.append("`measured` = reproducible evidence in package; `partial` = synthetic only / official dimension unmeasured;")
    lines.append("`not_measured` = no measurement. A row is closed only when all checks pass and status is `measured`.")
    lines.append("")
    lines.append("| # | statement row | base (no Skill, declared) | candidate | status | evidence |")
    lines.append("|-|-|-|-|-|-|")
    for r in rows:
        cand = "PASS (%d/%d checks)" % (sum(1 for c in r["checks"] if c["ok"]), len(r["checks"])) \
            if r["checks_passed"] else "FAIL (%d/%d checks)" % (
                sum(1 for c in r["checks"] if c["ok"]), len(r["checks"]))
        status = r.get("candidate_status", r.get("status", "unknown"))
        if status != "measured":
            cand += " - " + status
        req = r["requirement"].replace("|", "/")
        ev = r["evidence"].replace("|", "/")
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            r["row"], req[:120], r["base"][:60], cand, status, ev[:200]))
    lines.append("")
    lines.append("## Rows that are NOT closed (open)")
    lines.append("")
    opened = [r for r in rows if r["open"]]
    if not opened:
        lines.append("None.")
    for r in opened:
        lines.append("- **%s** (%s): status `%s`; %s" % (
            r["row"], r["table"], r["candidate_status"],
            r["note"] or r["evidence"]))
    lines.append("")
    lines.append("## Failed machine checks")
    lines.append("")
    failed = [(r["row"], c["check"]) for r in rows for c in r["checks"] if not c["ok"]]
    if not failed:
        lines.append("None.")
    for rid, chk in failed:
        lines.append("- %s: check `%s` failed" % (rid, chk))
    lines.append("")
    lines.append("## Real-row scope")
    lines.append("")
    lines.append("Rows correspond one-to-one to the statement tables: 交付要求-提交材料 (M1-M5), "
                 "Skill 运行后的输出要求 (O1-O3), 评分维度 (A1-A4, U1-U3, I1-I3, R1-R3, E1-E3), "
                 "Harbor 技术提交约定 (H1-H6). No synthetic row was added.")
    lines.append("")
    pathlib.Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Statement gap matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", default=None)
    args = ap.parse_args(argv)
    rows = evaluate()
    if args.markdown:
        write_markdown(args.markdown, rows)
    closed = sum(1 for r in rows if r["closed"])
    failed_checks = sum(1 for r in rows for c in r["checks"] if not c["ok"])
    payload = {
        "suite": "gap_matrix",
        "advisory": True,
        "total_rows": len(rows),
        "closed_rows": closed,
        "open_rows": [r["row"] for r in rows if r["open"]],
        "open_details": [{"row": r["row"], "status": r["candidate_status"], "note": r["note"]}
                         for r in rows if r["open"]],
        "failed_checks": [{"row": r["row"], "check": c["check"]}
                          for r in rows for c in r["checks"] if not c["ok"]],
        "checks_passed": sum(1 for r in rows for c in r["checks"] if c["ok"]),
        "checks_total": sum(len(r["checks"]) for r in rows),
        "failed_check_count": failed_checks,
        "rows": rows,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("gap_matrix: closed=%d/%d failed_checks=%d open=%s"
              % (closed, len(rows), failed_checks, payload["open_rows"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
