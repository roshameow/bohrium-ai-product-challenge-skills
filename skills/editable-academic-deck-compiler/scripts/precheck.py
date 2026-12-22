#!/usr/bin/env python3
"""precheck.py -- fast install self-check (< 1 s). Run it BEFORE the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL is an **install diagnostic and never a refusal**: every number below mirrors a
value published in resources/deck-policy.json or SKILL.md, so a mismatch means "constant
drift" -- the failure mode this check exists to catch. It never writes inside the package
and never touches case material. The exit code is always 0 (rule A06).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

POLICY_SCHEMA = "editable-academic-deck-policy/v1"
REQUIRED_RESOURCES = ["resources/deck-policy.json", "resources/deck-protocol.md",
                      "resources/slide-taxonomy.md", "resources/figure-table-migration.md"]
REQUIRED_SCRIPTS = ["ingest.py", "plan.py", "evidence_check.py", "numeric_audit.py",
                    "figures.py", "build.py", "render.py", "validate_deck.py", "result.py",
                    "check.py", "self_test.py", "resource_guard.py", "ab_harness.py",
                    "make_synthetic_case.py", "validate_package.py", "pptx_io.py", "raster.py",
                    "deck_common.py"]
REQUIRED_LIBS = ["pptx_io.py", "raster.py", "deck_common.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt"]
EXAMPLE_FILES = ["examples/example-case/EX01/input.json",
                 "examples/example-case/EX01/material.md",
                 "examples/example-case/EX01/artifacts/slide-workorder.json",
                 "examples/example-case/EX01/illustrative/illustrative-result.json",
                 "examples/example-case/EX01/illustrative/illustrative-plan.json",
                 "examples/example-case/EX01/illustrative/illustrative-numeric-audit.json",
                 "examples/example-case/EX01/illustrative/illustrative-render-manifest.json",
                 "examples/ab/ab-report.md"]

# ---- mirrors of the published constants (drift detection) ---------------------
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "title_max_chars": 64,
    "claim_max_chars": 180,
    "bullet_max_chars": 120,
    "notes_max_chars": 1200,
    "agenda_item_max_chars": 90,
    "bullets_per_page_max": 7,
    "hierarchy_levels_max": 2,
    "title_min_pt": 24,
    "body_min_pt": 14,
    "caption_min_pt": 11,
    "note_min_pt": 10,
    "latin_char_width_factor": 0.52,
    "cjk_char_width_factor": 1.04,
    "line_height_factor": 1.25,
    "overflow_ratio_warn": 0.95,
    "overflow_ratio_critical": 1.1,
    "overflow_ratio_tolerance": 0.02,
    "slide_geometry_tolerance_pt": 2.0,
    "collision_overlap_ratio": 0.15,
    "min_gap_pt": 4.0,
    "figure_min_edge_px": 64,
    "aspect_distortion_tolerance": 0.02,
    "quote_min_chars": 24,
    "quote_min_chars_structured": 8,
    "quote_max_chars": 320,
    "quote_context_chars": 120,
    "met_tier_max": 2,
    "abstract_only_tier": 3,
    "metadata_only_tier": 4,
    "time_min_page_s": 20,
    "time_per_content_page_s": 75,
    "time_total_tolerance_s": 30,
    "pct_tolerance_pp": 0.55,
    "sum_abs_tolerance": 0.51,
    "pp_vs_pct_tolerance": 0.5,
    "round_drift_tolerance": 0.5,
    "ci_symmetry_tolerance": 0.0,
    "ratio_rel_tolerance": 0.02,
    "unit_pair_rel_tolerance": 0.1,
    "scale_rel_tolerance": 0.02,
    "chart_claim_rel_tolerance": 0.05,
    "sigfig_extra_digits": 0,
    "stat_rel_tolerance": 0.02,
    "n_flow_abs_tolerance": 0.0,
    "min_migration_evidence_bytes": 1,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "budget_max_model_requests_per_case": 64,
    "budget_max_case_seconds": 900,
    "budget_max_response_tokens": 16384,
    "max_files": 50,
    "max_file_bytes": 500000,
    "max_total_bytes": 2000000,
    "render_timeout_seconds": 120,
    "dimension_coverage_floor": 0.5,
    "overall_coverage_min": 0.5,
}
PUBLISHED_COUNTS = {
    "slide_taxonomy": 11, "compliance_surfaces": 7, "compliance_items": 21,
    "numeric_checks": 12, "extra_arithmetic": 3, "rules": 17, "status_vocabulary": 5,
    "judgement_levels": 8, "severity_levels": 5, "claim_kinds": 4, "plan_modes": 3,
    "object_kinds": 7, "migration_states": 8, "misjudgement_table": 6,
    "finding_types": 13, "unit_pairs": 17,
}
PUBLISHED_SEVERITY_MATRIX = {
    "value_mismatch": {"critical": "S1", "standard": "S2"},
    "unsupported_claim": {"critical": "S1", "standard": "S2"},
    "caption_mismatch": {"critical": "S1", "standard": "S2"},
    "figure_fabricated": {"critical": "S1", "standard": "S2"},
    "template_deviation": {"critical": "S2", "standard": "S3"},
    "master_damage": {"critical": "S1", "standard": "S2"},
    "overflow_or_clip": {"critical": "S2", "standard": "S3"},
    "font_substitution": {"critical": "S2", "standard": "S3"},
    "version_loss": {"critical": "S2", "standard": "S3"},
    "taxonomy_violation": {"critical": "S2", "standard": "S3"},
    "structure_deviation": {"critical": "S2", "standard": "S3"},
    "advisory": {"critical": "S4", "standard": "S4"},
    "pending_recheck": {"critical": "S2", "standard": "S3"},
    "norm_violation": {"critical": "S2", "standard": "S3"},
    "checked_pass": {"critical": "none", "standard": "none"},
    "not_checked": {"critical": "none", "standard": "none"},
    "not_applicable": {"critical": "none", "standard": "none"},
}
PUBLISHED_SEVERITY_WEIGHTS = {"S1": 8, "S2": 4, "S3": 2, "S4": 1, "none": 0}
PUBLISHED_CRITICAL_ITEMS = ["C1", "C2", "C3", "C4", "C6", "C7", "C8", "C9", "C11", "C12",
                            "C13", "C14", "C15", "C16", "3", "C19"]
PUBLISHED_CRITICAL_ITEMS = ["C1", "C2", "C3", "C4", "C6", "C7", "C8", "C9", "C11", "C12",
                            "C13", "C14", "C15", "C16", "C18", "C19"]
PUBLISHED_AB_WEIGHTS = {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                        "reliability": 10, "ecosystem": 10, "github_public_link_extra": 5}
PUBLISHED_NUMERIC_LIMIT_KEYS = {
    "D01": "pct_tolerance_pp", "D02": "sum_abs_tolerance", "D03": "pp_vs_pct_tolerance",
    "D04": "round_drift_tolerance", "D05": "ci_symmetry_tolerance",
    "D06": "ratio_rel_tolerance", "D07": "unit_pair_rel_tolerance",
    "D08": "scale_rel_tolerance", "D09": "chart_claim_rel_tolerance",
    "D10": "sigfig_extra_digits", "D11": "stat_rel_tolerance", "D12": "n_flow_abs_tolerance",
    "D13": "ratio_rel_tolerance", "D14": "sum_abs_tolerance", "D15": "unit_pair_rel_tolerance",
}
PUBLISHED_JUDGEMENT_STATUS = {
    "checked_pass": "pass", "error": "problem", "insufficient_evidence": "problem",
    "norm_violation": "problem", "advisory": "problem", "pending_recheck": "pending_recheck",
    "not_checked": "not_checked", "not_applicable": "not_applicable",
}
FORBIDDEN_LEXICON = ["--strict", "--block", "--refuse", "--fail-on-warning", "fail-closed",
                     "sys." + "exit(1)", "System" + "Exit(1)"]


def check(root: pathlib.Path) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    checks: list[str] = []

    def ok(name: str) -> None:
        checks.append(name)

    for rel in REQUIRED_RESOURCES + REQUIRED_DOCS:
        if (root / rel).is_file():
            ok("present:%s" % rel)
        else:
            problems.append("missing required file: %s" % rel)
    for rel in REQUIRED_SCRIPTS:
        if (root / "scripts" / rel).is_file():
            ok("script:%s" % rel)
        else:
            problems.append("missing required script: scripts/%s" % rel)
    for rel in EXAMPLE_FILES:
        if (root / rel).is_file():
            ok("example:%s" % rel)
        else:
            problems.append("missing example file: %s" % rel)

    try:
        policy = json.loads((root / "resources" / "deck-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:                                  # noqa: BLE001
        problems.append("policy unreadable: %s: %s" % (type(exc).__name__, exc))
        return problems, checks
    if policy.get("schema") != POLICY_SCHEMA:
        problems.append("policy schema %r != %r" % (policy.get("schema"), POLICY_SCHEMA))
    else:
        ok("policy schema")
    if policy.get("single_source_of_constants") is not True:
        problems.append("policy does not declare single_source_of_constants: true")
    else:
        ok("single constant source declared")
    github_file = root / "GITHUB_URL.txt"
    declared_name = ""
    if github_file.is_file() and github_file.stat().st_size:
        declared_name = github_file.read_text(encoding="utf-8").splitlines()[0].rstrip("/") \
            .split("/")[-1]
    expected_name = declared_name or root.name
    if policy.get("skill_name") != expected_name:
        problems.append("skill name drift: policy/declared %r != %r"
                        % (policy.get("skill_name"), expected_name))
    else:
        ok("skill_name matches the published directory name")
    if root.name not in (expected_name, "outputs", "skill"):
        problems.append("staging directory %r does not match the published name %r"
                        % (root.name, expected_name))

    thresholds = policy.get("thresholds", {})
    for key, value in PUBLISHED_THRESHOLDS.items():
        actual = thresholds.get(key)
        if isinstance(value, float):
            if actual is None or abs(float(actual) - value) > 1e-9:
                problems.append("constant drift: thresholds.%s = %r, published %r"
                                % (key, actual, value))
        elif actual != value:
            problems.append("constant drift: thresholds.%s = %r, published %r"
                            % (key, actual, value))
    ok("thresholds checked (%d)" % len(PUBLISHED_THRESHOLDS))

    for key, count in PUBLISHED_COUNTS.items():
        if key == "numeric_checks":
            actual = len(policy.get("numeric_audit", {}).get("checks") or [])  # scan-ok
        elif key == "extra_arithmetic":
            actual = len(policy.get("numeric_audit", {}).get("extra_arithmetic") or [])
        else:
            actual = len(policy.get(key) or [])
        if actual != count:
            problems.append("count drift: %s has %d entries, published %d" % (key, actual, count))
    ok("structure counts")

    matrix = {k: v for k, v in policy.get("severity_matrix", {}).items() if isinstance(v, dict)}
    for finding_type, mapping in PUBLISHED_SEVERITY_MATRIX.items():
        if matrix.get(finding_type) != mapping:
            problems.append("severity_matrix[%s] = %r, published %r"
                            % (finding_type, matrix.get(finding_type), mapping))
    ok("severity matrix")

    for level, weight in PUBLISHED_SEVERITY_WEIGHTS.items():
        got = policy.get("severity_levels", {}).get(level, {}).get("weight")
        if got != weight:
            problems.append("severity weight %s = %r, published %r" % (level, got, weight))
    ok("severity weights")

    for judgement, spec in policy.get("judgement_levels", {}).items():
        expected = PUBLISHED_JUDGEMENT_STATUS.get(judgement)
        if expected and spec.get("status") != expected:
            problems.append("judgement %s maps to %r, published %r"
                            % (judgement, spec.get("status"), expected))
        if spec.get("status") not in policy.get("status_vocabulary", {}):
            problems.append("judgement %s names unknown status %r" % (judgement, spec.get("status")))
    ok("judgement -> status mapping")

    items = policy.get("compliance_items", [])
    critical = sorted(item["item_id"] for item in items if item.get("criticality") == "critical")
    if critical != sorted(PUBLISHED_CRITICAL_ITEMS):
        problems.append("critical item list drift: %r != %r"
                        % (critical, sorted(PUBLISHED_CRITICAL_ITEMS)))
    ok("criticality assignment")
    surfaces = {s.get("surface_id") for s in policy.get("compliance_surfaces", [])}
    claimed = {item.get("surface") for item in items}
    for surface in surfaces:
        if surface not in claimed:
            problems.append("compliance surface %r has no item" % surface)
    ok("surface coverage by items")
    taxonomy = {t["slide_type"] for t in policy.get("slide_taxonomy", [])}
    for slide_type, mandatory in (("title", "always"), ("background", "always")):
        if slide_type not in taxonomy:
            problems.append("slide taxonomy is missing %r" % slide_type)
    ok("slide taxonomy sanity")

    numeric = policy.get("numeric_audit", {})
    declared = list(numeric.get("checks", [])) + list(numeric.get("extra_arithmetic", []))
    for spec in declared:
        check_id = spec.get("check_id")
        if spec.get("limit_key") != PUBLISHED_NUMERIC_LIMIT_KEYS.get(check_id):
            problems.append("numeric %s limit_key %r != published %r"
                            % (check_id, spec.get("limit_key"),
                               PUBLISHED_NUMERIC_LIMIT_KEYS.get(check_id)))
        if spec.get("limit_key") not in thresholds:
            problems.append("numeric %s uses unknown threshold %r"
                            % (check_id, spec.get("limit_key")))
        if spec.get("binds_to") not in {item["item_id"] for item in items}:
            problems.append("numeric %s binds to unknown item %r" % (check_id, spec.get("binds_to")))
    ok("numeric check bindings")

    weights = policy.get("ab_weights", {})
    for key, value in PUBLISHED_AB_WEIGHTS.items():
        if weights.get(key) != value:
            problems.append("ab weight %s = %r, published %r" % (key, weights.get(key), value))
    ok("statement subsection weights")

    # every finding type used by the numeric checks must exist in the matrix
    for spec in declared:
        if spec.get("finding_type") not in matrix:
            problems.append("numeric %s finding_type %r is not in severity_matrix"
                            % (spec.get("check_id"), spec.get("finding_type")))
    ok("numeric finding types exist")

    # SKILL.md frontmatter + published constants as text
    try:
        skill_text = (root / "SKILL.md").read_text(encoding="utf-8")
    except Exception as exc:                                  # noqa: BLE001
        problems.append("SKILL.md unreadable: %s" % type(exc).__name__)
        skill_text = ""
    if not skill_text.startswith("---"):
        problems.append("SKILL.md does not start with YAML frontmatter")
    frontmatter = re.match(r"^---\n(.*?)\n---\n", skill_text, re.S)
    if not frontmatter:
        problems.append("SKILL.md frontmatter block not found")
    else:
        for field in ("name:", "description:"):
            if field not in frontmatter.group(1):
                problems.append("SKILL.md frontmatter missing %s" % field)
        if policy.get("skill_name") not in frontmatter.group(1):
            problems.append("SKILL.md frontmatter name is not the skill name")
        ok("SKILL.md frontmatter")
    for token in ("severity_matrix[finding_type][criticality]", "met_tier_max", "pct_tolerance_pp",
                  "quote_min_chars", "body_min_pt", "overflow_ratio_warn",
                  "chart_claim_rel_tolerance", "n_flow_abs_tolerance",
                  "single_source_of_constants", "not_checked", "pending_recheck",
                  "not_exercised", "overflow_ratio_critical", "title_max_chars"):
        if token not in skill_text:
            problems.append("SKILL.md does not publish the constant %r" % token)
    ok("SKILL.md publishes the constants")

    # scripts must be advisory (no refusal switch, main returns 0)
    for name in REQUIRED_SCRIPTS:
        path = root / "scripts" / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if any(marker in line for marker in ("FORBIDDEN", "forbidden", "没有", "无 ", "闸门",
                                                 "refusal", "documented", "documenting", "不存在",
                                                 "scan-ok")):
                continue
            for token in FORBIDDEN_LEXICON:
                if token in line:
                    problems.append("forbidden refusal token %r in scripts/%s" % (token, name))
        if "def main" in text and "return 0" not in text:
            problems.append("scripts/%s: main() does not return 0 on the advisory path" % name)
        if re.search(r"add_argument\([^)]*(strict|\bblock\b|refuse)", text):
            problems.append("scripts/%s: defines a refusal-style switch" % name)
    ok("scripts are advisory")

    # every script and resource must compile / parse
    for name in sorted((root / "scripts").glob("*.py")):
        try:
            compile(name.read_text(encoding="utf-8"), str(name), "exec")
        except SyntaxError as exc:
            problems.append("scripts/%s does not compile: %s" % (name.name, exc))
    ok("all scripts compile")
    for path in sorted(root.rglob("*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:                              # noqa: BLE001
            problems.append("%s is not valid JSON: %s" % (path.relative_to(root), exc))
    ok("all JSON parses")

    # illustrative outputs and synthetic cases must be labelled
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in {".json", ".md", ".txt"} or not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % path.relative_to(root))
            continue
        if "/Use" + "rs/" in body or ('"abs' + '_path"') in body:
            problems.append("absolute home path leaked into %s" % path.relative_to(root))
        if "illustrative" in path.as_posix() and body.count("_illustrative_notice") == 0 \
                and path.suffix == ".json":
            problems.append("illustrative output not labelled: %s" % path.relative_to(root))
    for rel in ("examples/example-case/EX01/input.json",
                "examples/example-case/EX01/artifacts/slide-workorder.json"):
        try:
            case = json.loads((root / rel).read_text(encoding="utf-8"))
        except Exception:                                     # noqa: BLE001
            continue
        blob = json.dumps(case, ensure_ascii=False).lower()
        if "synthetic" not in blob and "自编" not in blob:
            problems.append("%s: no synthetic-notice marker" % rel)
        if case.get("case_id") != "EX01":
            problems.append("%s: case_id %r != EX01" % (rel, case.get("case_id")))
    ok("example case + illustrative labels")

    # package hygiene
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    for path in files:
        if path.suffix.lower() in (".jsonl", ".ndjson", ".sha256"):
            problems.append("unsupported resource type: %s" % path.relative_to(root))
        if "__pycache__" in path.parts or path.suffix.lower() == ".pyc":
            problems.append("bytecode cache inside the package: %s" % path.relative_to(root))
        if path.suffix.lower() in (".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx"):
            problems.append("binary file inside the text-only package: %s" % path.relative_to(root))
        if path.stat().st_size > PUBLISHED_THRESHOLDS["max_file_bytes"]:
            problems.append("file too large: %s" % path.relative_to(root))
    if len(files) > PUBLISHED_THRESHOLDS["max_files"]:
        problems.append("file count %d > %d" % (len(files), PUBLISHED_THRESHOLDS["max_files"]))
    if total > PUBLISHED_THRESHOLDS["max_total_bytes"]:
        problems.append("total bytes %d > %d" % (total, PUBLISHED_THRESHOLDS["max_total_bytes"]))
    for path in root.rglob("*"):
        if path.is_symlink():
            problems.append("symlink: %s" % path.relative_to(root))
    ok("package hygiene")

    github = (root / "GITHUB_URL.txt")
    if github.is_file():
        first = github.read_text(encoding="utf-8").splitlines()[0] if github.stat().st_size else ""
        expected_prefix = ("https://github.com/roshameow/bohrium-ai-product-challenge-skills/"
                           "tree/main/skills/")
        if not first.startswith(expected_prefix):
            problems.append("GITHUB_URL.txt first line is not the canonical skills URL: %r" % first)
        elif first.rstrip("/").split("/")[-1] != root.name \
                and root.name not in ("outputs", "skill"):
            problems.append("GITHUB_URL.txt points at %r but the package is %r"
                            % (first.rstrip("/").split("/")[-1], root.name))
        ok("GITHUB_URL.txt")
    return problems, checks


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    ap = argparse.ArgumentParser(description="Fast install self-check (diagnostic, never a refusal).")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    if not root.is_dir():
        payload = {"verdict": "FAIL", "skill_root": str(root), "checks": 0,
                   "problems": ["skill root not a directory: %s" % root],
                   "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else
              "FAIL skill root not a directory: %s" % root)
        return 0
    problems, checks = check(root)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    payload = {"verdict": "PASS" if not problems else "FAIL", "skill_root": str(root),
               "checks": len(checks), "problems": sorted(set(problems)),
               "elapsed_ms": elapsed_ms, "time_budget_ms": budget,
               "within_budget": elapsed_ms <= budget,
               "note_zh": "PASS/FAIL 是安装诊断，绝不是拒答；FAIL 时仍按 SKILL.md 的规则继续跑。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("%s precheck: %d checks, %d problems, %s ms (budget %s ms)"
              % (payload["verdict"], len(checks), len(payload["problems"]), elapsed_ms, budget))
        for problem in payload["problems"]:
            print("  - %s" % problem)
    return 0


if __name__ == "__main__":
    sys.exit(main())
