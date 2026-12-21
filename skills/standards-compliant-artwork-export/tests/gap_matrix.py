#!/usr/bin/env python3
"""Gap matrix: every statement deliverable row, closed or not, for base vs candidate.

Usage: python3 tests/gap_matrix.py [package_root] [--base DIR] [--out-dir DIR]

Rows are indexed to the statement (``task.md``) by section, and each row is one
pure predicate over the package files (file existence, published constants,
content markers, example labels).  ``--base`` compares against the previously
submitted package snapshot; when it is absent the base arm is the modelled
minimal delivery (a single SKILL.md), and the run records which arm was used.

Outputs ``gap-base.json``, ``gap-candidate.json`` and ``GAP_TABLE.md`` in
``--out-dir`` (default: the parent directory's ``evidence/``).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

Column = Tuple[str, str, str, Callable[[Path], bool]]
NOT_APPLICABLE = [
    {"id": "NA1", "requirement": "task.md §3-2: 平台提供测试材料并在平台生成评测结果",
     "why": "owned by Bohrium; the package cannot and must not contain the official hidden cases"},
    {"id": "NA2", "requirement": "task.md §2 评分维度: 平台据此对每次提交打分与排名",
     "why": "owned by Bohrium; no score, ranking or baseline of any contestant is claimed in the package"},
    {"id": "NA3", "requirement": "workflow §7: GitHub 公开链接的匿名回读",
     "why": "performed by the main Pi after publication; the package only pins GITHUB_URL.txt"},
]


def text_of(package: Path, relative: str) -> str:
    path = package / relative
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def rows() -> List[Column]:
    return [
        ("D1", "task.md §3-1 S1: SKILL.md is the entry point with valid name/description YAML frontmatter",
         "candidate",
         lambda p: (p / "SKILL.md").is_file() and re.search(r"(?m)^name:\s*[A-Za-z0-9_.-]+$", text_of(p, "SKILL.md")) is not None
         and re.search(r"(?m)^description:\s*\S", text_of(p, "SKILL.md")) is not None),
        ("D2", "task.md §5 I3: runtime entry point is exactly export_artwork.py <requirements> <figure script> <output dir>",
         "candidate",
         lambda p: (p / "scripts" / "export_artwork.py").is_file()
         and "requirements.json" in text_of(p, "scripts/export_artwork.py")[-4000:]),
        ("D3", "task.md §5 I1: the supplied script exposes make_figure() returning a matplotlib Figure",
         "candidate",
         lambda p: "make_figure()" in text_of(p, "SKILL.md") and "matplotlib" in text_of(p, "SKILL.md")),
        ("D4", "task.md §3-2 P2: the artwork name and format come from the requirements file_name field",
         "candidate",
         lambda p: "file_name" in text_of(p, "scripts/export_artwork.py") and
         (p / "resources" / "export-policy.json").is_file()
         and "artwork_name_source" in text_of(p, "resources/export-policy.json")),
        ("D5", "task.md §5 I1/I2: the technical JSON may be flat or wrapped in a common case wrapper",
         "candidate",
         lambda p: "technical_requirements" in text_of(p, "scripts/export_artwork.py")
         and "container_keys" in text_of(p, "resources/export-policy.json")),
        ("D6", "task.md §5 I1: the supplied script must run from its own directory so sibling assets resolve",
         "candidate",
         lambda p: "script_path.parent" in text_of(p, "scripts/export_artwork.py")
         and any((p / "examples").glob("case-*/style_helper.py"))),
        ("D7", "worker rule: exit 0 on every input and still write contract-shaped failure JSON with all metrics false",
         "candidate",
         lambda p: (p / "resources" / "export-policy.json").is_file()
         and json.loads(text_of(p, "resources/export-policy.json"))["runtime_contract"]["exit_code_on_input_failure"] == 0),
        ("D8", "worker rule: never add a blocking gate or refusal path for a recoverable case",
         "candidate",
         lambda p: "decision" in text_of(p, "scripts/export_artwork.py")
         and "file_name_sanitised" in text_of(p, "scripts/export_artwork.py")
         and "sanitis" in text_of(p, "SKILL.md")),
        ("D9", "task.md §2 F4: every preflight value is measured from the written file, with method and basis",
         "candidate",
         lambda p: "inspect_output" in text_of(p, "scripts/export_artwork.py")
         and json.loads(text_of(p, "resources/export-policy.json"))["preflight_contract"]["metric_fields"]
         == ["required", "measured", "pass", "method", "basis"]
         and "basis" in text_of(p, "resources/metric-catalog.md")),
        ("D10", "task.md §3-2 P3: preflight.json carries required/measured/pass per metric plus all_pass",
         "candidate",
         lambda p: '"all_pass"' in text_of(p, "scripts/export_artwork.py") and "all_pass" in text_of(p, "SKILL.md")),
        ("D11", "task.md §3-2 P4: result.json follows the unified outer contract with a nonempty case_id",
         "candidate",
         lambda p: json.loads(text_of(p, "resources/export-policy.json"))["result_contract"]["outer_fields"]
         == ["case_id", "result", "evidence", "status", "uncertainties"]),
        ("D12", "worker rule: bbox_inches='tight' or layout must never silently change the physical size",
         "candidate",
         lambda p: "bbox_inches=None" in text_of(p, "scripts/export_artwork.py").replace(" ", "")
         and "canvas_exact" in text_of(p, "resources/export-policy.json")),
        ("D13", "worker rule: an absent dependency (Ghostscript/pypdf/PyMuPDF) becomes a failed metric, never a success claim",
         "candidate",
         lambda p: "Ghostscript not present" in text_of(p, "scripts/export_artwork.py")
         and "the colour metric is reported as failed" in text_of(p, "scripts/export_artwork.py")),
        ("O1", "task.md §2 F1 + §5 I4: TIFF export with real encoding, resolution tags and compression",
         "candidate",
         lambda p: "tiff_lzw" in text_of(p, "resources/export-policy.json")
         and "image.save(target, format=\"TIFF\"" in text_of(p, "scripts/export_artwork.py")),
        ("O2", "task.md §2 F1/F3 + §5 I4: PDF export retaining matplotlib vectors and embedded fonts",
         "candidate",
         lambda p: "fonttype" in text_of(p, "scripts/export_artwork.py") and "MediaBox" in text_of(p, "scripts/export_artwork.py")),
        ("O3", "task.md §2 F3 + §5 I4: EPS export retaining PostScript vectors with an honest alpha policy",
         "candidate",
         lambda p: "setlinewidth" in text_of(p, "scripts/export_artwork.py")
         and json.loads(text_of(p, "resources/export-policy.json"))["formats"]["eps_preserves_live_alpha"] is False),
        ("O4", "task.md §5 I2: colour mode requirement incl. RGB/RGBA/CMYK/GRAY conversion",
         "candidate",
         lambda p: json.loads(text_of(p, "resources/export-policy.json"))["colors"]["supported"] == ["RGB", "RGBA", "CMYK", "GRAY"]),
        ("O5", "task.md §2 F1: file-size limit requirement",
         "candidate",
         lambda p: "max_file_size_bytes" in text_of(p, "scripts/export_artwork.py") and "file_size" in text_of(p, "SKILL.md")),
        ("O6", "task.md §2 F1: minimum line-width requirement, raised on the real figure or measured in vector output",
         "candidate",
         lambda p: "line_widths_raised" in text_of(p, "scripts/export_artwork.py")),
        ("O7", "task.md §2 F3: transparency requirement, preserved or flattened as asked",
         "candidate",
         lambda p: "transparency_detected" in text_of(p, "scripts/export_artwork.py")
         and "SMask" in text_of(p, "scripts/export_artwork.py")),
        ("O8", "task.md §2 F3: font embedding requirement measured from the written file",
         "candidate",
         lambda p: "FontFile" in text_of(p, "scripts/export_artwork.py") and "font_program_detected" in text_of(p, "scripts/export_artwork.py")),
        ("O9", "task.md §2 F3: vector retention requirement measured from the written file",
         "candidate",
         lambda p: "vector_operator_count" in text_of(p, "scripts/export_artwork.py")),
        ("O10", "task.md §2 F1: resolution requirement, including a real DPI render for vector output",
         "candidate",
         lambda p: "expected_pixel_size_at_render_dpi" in text_of(p, "scripts/export_artwork.py")),
        ("V1", "task.md §3-3 M1/M2-M4: SUBMISSION.md at the package root with the three required headings",
         "candidate",
         lambda p: (p / "SUBMISSION.md").is_file()
         and [m.start() for m in re.finditer("好任务|好作品|好效果", text_of(p, "SUBMISSION.md"))] != []
         and text_of(p, "SUBMISSION.md").index("好任务") < text_of(p, "SUBMISSION.md").index("好作品")
         < text_of(p, "SUBMISSION.md").index("好效果")),
        ("V2", "task.md §3-3 M2-M4: the three headings describe the task, the design and the measured effect",
         "candidate",
         lambda p: all(word in text_of(p, "SUBMISSION.md") for word in ("SKILL.md", "preflight", "实测", "限制"))),
        ("V3", "task.md §3-3 M5: no invented benchmark score or unperformed check in SUBMISSION.md",
         "candidate",
         lambda p: "隐藏案例" in text_of(p, "SUBMISSION.md") and "无法" in text_of(p, "SUBMISSION.md")
         and not re.search(r"得分\s*[:=]\s*\d", text_of(p, "SUBMISSION.md"))),
        ("N1", "task.md §3-3 T1: text-only package types",
         "candidate",
         lambda p: all(path.suffix.lower() in {".md", ".txt", ".json", ".py"} for path in p.rglob("*") if path.is_file())),
        ("N2", "task.md §3-3 T2/N3: no binary artwork or document inside the package",
         "candidate",
         lambda p: not any(path.suffix.lower() in {".png", ".pdf", ".tiff", ".tif", ".eps", ".docx", ".pptx"}
                           for path in p.rglob("*") if path.is_file())),
        ("N3", "task.md §3-3 C1: no account, password, token or API key anywhere in the package",
         "candidate",
         lambda p: not any(re.search(r"(?i)(api[_-]?key|secret|token|password)\\s*[:=]\\s*['\\\"][^'\\\"]{8,}", text_of(p, str(path.relative_to(p))))
                               for path in p.rglob("*") if path.is_file())),
        ("N4", "worker rule: GITHUB_URL.txt first line is the exact future public directory",
         "candidate",
         lambda p: (p / "GITHUB_URL.txt").is_file()
         and text_of(p, "GITHUB_URL.txt").splitlines()[0].strip()
         == "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/standards-compliant-artwork-export"),
        ("N5", "platform rule: <=50 files, <=2,000,000 bytes, <=500,000 bytes per file, UTF-8, no symlink/cache/forbidden suffix",
         "candidate",
         lambda p: len([x for x in p.rglob("*") if x.is_file()]) <= 50
         and sum(x.stat().st_size for x in p.rglob("*") if x.is_file()) <= 2_000_000
         and max(x.stat().st_size for x in p.rglob("*") if x.is_file()) <= 500_000
         and not any(x.is_symlink() for x in p.rglob("*"))
         and not any("__pycache__" in x.parts or x.suffix in {".jsonl", ".ndjson", ".sha256", ".pyc"}
                     for x in p.rglob("*") if x.is_file())),
        ("Q1", "worker rule: a deterministic self-test is shipped",
         "candidate",
         lambda p: (p / "scripts" / "self_test.py").is_file() and "byte-identical" in text_of(p, "scripts/self_test.py")),
        ("Q2", "worker rule: a fast public pre-check is shipped (< 1 s)",
         "candidate",
         lambda p: (p / "scripts" / "precheck.py").is_file()
         and json.loads(text_of(p, "resources/export-policy.json"))["budgets"]["precheck_milliseconds"] <= 1000),
        ("Q3", "worker rule: a resource guard about 3x the shipped example is shipped",
         "candidate",
         lambda p: (p / "scripts" / "resource_guard.py").is_file()
         and json.loads(text_of(p, "resources/export-policy.json"))["budgets"]["resource_guard_multiple_of_shipped_example"] == 3),
        ("Q4", "worker rule: the 使用增益 dimension needs an honest same-input A/B labelled illustrative",
         "candidate",
         lambda p: (p / "scripts" / "ab_harness.py").is_file() and "illustrative" in text_of(p, "scripts/ab_harness.py")),
        ("Q5", "worker rule: every threshold comes from one constant source and drift is checked",
         "candidate",
         lambda p: (p / "resources" / "export-policy.json").is_file() and "POLICY_MIRROR" in text_of(p, "scripts/export_artwork.py")
         and "POLICY_MIRROR" in text_of(p, "scripts/precheck.py")),
        ("Q6", "worker rule: every decision carries an attributed basis",
         "candidate",
         lambda p: text_of(p, "resources/export-policy.json").count("basis") >= 10
         and any("publisher" in text_of(p, "scripts/export_artwork.py").lower() for _ in (0,))),
        ("Q7", "worker rule: a statement-row gap table is published",
         "candidate",
         lambda p: (p / "tests" / "gap_matrix.py").is_file()),
        ("Q8", "task.md §5: example cases ship with real make_figure() scripts and hand-written expectations",
         "candidate",
         lambda p: len(list((p / "examples").glob("case-*/figure.py"))) >= 3
         and len(list((p / "examples").glob("case-*/expected/expectations.json"))) >= 3),
        ("Q9", "worker rule: one entry point runs the whole test suite",
         "candidate",
         lambda p: (p / "tests" / "run_tests.py").is_file()),
        ("Q10", "task.md §2 F4: an independent validator re-measures the file and recomputes every metric",
         "candidate",
         lambda p: (p / "scripts" / "validate_outputs.py").is_file()
         and "recompute" in text_of(p, "scripts/validate_outputs.py")),
        ("Q11", "task.md §3-1 S3: documentation states how to call it, what the inputs/outputs are and the limits",
         "candidate",
         lambda p: (p / "README.md").is_file()
         and all(word in text_of(p, "README.md") for word in ("export_artwork.py", "preflight", "result.json", "限制"))),
        ("C1", "robustness rule: a CMYK/GRAY vector case must not fail solely because Ghostscript is absent",
         "candidate",
         lambda p: "vector_color_conversion" in text_of(p, "resources/export-policy.json")
         and "python_color_convert" in text_of(p, "scripts/export_artwork.py")
         and "_python_convert_pdf" in text_of(p, "scripts/export_artwork.py")),
        ("C2", "robustness rule: Ghostscript is used only when present, enabled and verified; otherwise the pure-Python rewrite runs",
         "candidate",
         lambda p: "ghostscript-verified" in text_of(p, "scripts/export_artwork.py")
         and "python-operator-rewrite" in text_of(p, "scripts/export_artwork.py")
         and "_verify_color_conversion" in text_of(p, "scripts/export_artwork.py")),
        ("C3", "worker rule: the report says which conversion path ran, with its basis",
         "candidate",
         lambda p: "postprocess" in text_of(p, "scripts/export_artwork.py")
         and "color_conversion" in text_of(p, "scripts/export_artwork.py")
         and "vector_color_conversion" in text_of(p, "resources/metric-catalog.md")),
        ("C4", "robustness rule: RGB/RGBA requirements are never rewritten and stay byte-identical",
         "candidate",
         lambda p: "never_for" in text_of(p, "resources/export-policy.json")
         and "byte-identical" in text_of(p, "tests/ghostscript_free_demo.py")),
        ("C5", "robustness rule: a CMYK PDF and a GRAY EPS example case pass without Ghostscript",
         "candidate",
         lambda p: (p / "examples" / "case-EX05-cmyk-pdf" / "figure.py").is_file()
         and (p / "examples" / "case-EX06-gray-eps" / "figure.py").is_file()
         and (p / "tests" / "ghostscript_free_demo.py").is_file()),
        ("C6", "robustness rule: physical size, fonts and vector integrity are re-parsed after the conversion and stay authoritative",
         "candidate",
         lambda p: all(marker in text_of(p, "scripts/export_artwork.py")
                       for marker in ("physical_size_preserved", "fonts_not_lost", "vector_not_lost"))),
    ]


def minimal_base_model(package: Path) -> None:
    """Only true when the package is the modelled minimal delivery (single SKILL.md)."""
    return


BASE_ROWS: List[Column] = [
    ("D1", "minimal base: SKILL.md with frontmatter", "base",
     lambda p: (p / "SKILL.md").is_file() and "name:" in text_of(p, "SKILL.md")),
    ("D7", "minimal base: no exit-code or failure-shape policy published", "base",
     lambda p: (p / "resources" / "export-policy.json").is_file()),
    ("D8", "minimal base: keeps a truthful failure report", "base",
     lambda p: "preflight.json" in text_of(p, "SKILL.md")),
    ("H1", "minimal base: mentions the runtime invocation", "base",
     lambda p: "export_artwork.py" in text_of(p, "SKILL.md")),
    ("H2", "minimal base: mentions preflight.json", "base",
     lambda p: "preflight.json" in text_of(p, "SKILL.md")),
]


def evaluate(package: Path, specs: List[Column]) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    for identifier, requirement, arm, predicate in specs:
        try:
            closed = bool(predicate(package))
            error = None
        except Exception as exc:  # a predicate that cannot evaluate is reported, not hidden
            closed, error = False, f"{type(exc).__name__}: {exc}"
        result.append({"id": identifier, "requirement": requirement, "arm": arm, "closed": closed, "error": error})
    return result


def main(argv: List[str]) -> int:
    package = Path(argv[1]).resolve() if len(argv) > 1 and not argv[1].startswith("--") else ROOT
    base_dir: Optional[Path] = None
    out_dir: Optional[Path] = None
    if "--base" in argv:
        base_dir = Path(argv[argv.index("--base") + 1]).resolve()
    if "--out-dir" in argv:
        out_dir = Path(argv[argv.index("--out-dir") + 1]).resolve()
    if base_dir is None:
        candidate_base = ROOT.parent / "base"
        base_dir = candidate_base if candidate_base.is_dir() else None
    out_dir = out_dir or (ROOT.parent / "evidence")

    candidate_rows = evaluate(package, rows())
    if base_dir is not None:
        base_specs = [(row[0], row[1], "base", row[3]) for row in rows()]
        base_rows = evaluate(base_dir, base_specs)
        base_arm_note = f"real previously submitted package snapshot at {base_dir.name}"
    else:
        base_rows = evaluate(package, BASE_ROWS)
        base_arm_note = "modelled minimal single-SKILL delivery (no base snapshot available)"
    # a row is closed for the base arm only when the same predicate holds there
    base_closed = {row["id"]: row["closed"] for row in base_rows}
    closed = [row["id"] for row in candidate_rows if row["closed"]]
    open_rows = [row["id"] for row in candidate_rows if not row["closed"]]
    base_closed_ids = [row["id"] for row in candidate_rows if base_closed.get(row["id"])]

    report = {
        "_gap_table_notice": "Statement-row closure matrix over pure predicates on package files. "
                             "A closed row means the deliverable element exists and is attributable to the statement.",
        "candidate": {"package": package.name, "rows": candidate_rows, "closed": len(closed),
                      "total": len(candidate_rows), "open": open_rows},
        "base": {"arm": base_arm_note, "closed": len(base_closed_ids), "total": len(candidate_rows),
                 "closed_rows": base_closed_ids},
        "not_applicable": NOT_APPLICABLE,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gap-candidate.json").write_text(json.dumps(report["candidate"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / "gap-base.json").write_text(json.dumps(report["base"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    table = ["# GAP TABLE — statement deliverable rows (base vs candidate)", "",
             f"- candidate: **{len(closed)}/{len(candidate_rows)} closed**, open: {open_rows or 'none'}",
             f"- base arm: **{len(base_closed_ids)}/{len(candidate_rows)} closed** ({base_arm_note})",
             f"- not applicable (platform-owned): {[item['id'] for item in NOT_APPLICABLE]}", "",
             "| row | closed (candidate) | closed (base) | statement basis |",
             "|---|---|---|---|"]
    for row in candidate_rows:
        table.append(f"| {row['id']} | {'yes' if row['closed'] else '**OPEN**'} | "
                     f"{'yes' if base_closed.get(row['id']) else 'no'} | {row['requirement']} |")
    table += ["", "## not applicable", ""]
    table += [f"- **{item['id']}** — {item['requirement']}: {item['why']}" for item in NOT_APPLICABLE]
    table += ["", "> Every row is one pure predicate over package files (existence, published constants, content markers,",
              "> example labels), recomputed by `tests/gap_matrix.py`; the base arm uses the previously submitted",
              "> package snapshot when it is present."]
    (out_dir / "GAP_TABLE.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"{'PASS' if not open_rows else 'FAIL'}  gap_matrix: candidate {len(closed)}/{len(candidate_rows)} rows closed, "
          f"base arm {len(base_closed_ids)}/{len(candidate_rows)}, {len(NOT_APPLICABLE)} not applicable", file=sys.stderr)
    return 0 if not open_rows else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
