#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this BEFORE the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL here is an **install diagnostic and never a refusal**: an engineer still
runs the guard and the read-back by the SKILL.md rules. This check never writes
inside the package, never touches case material, and always exits 0.

Every constant below mirrors a value published in `resources/relation-policy.json`
and `SKILL.md §公开常量总表`; a mismatch is "constant drift" — the exact failure
this check exists to catch.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import time

POLICY_SCHEMA = "relation-arrow-reflow-policy/v1"
REQUIRED_RESOURCES = [
    "resources/relation-policy.json", "resources/relation-protocol.md",
    "resources/arrow-observation-rules.md", "resources/layout-reflow-rules.md",
    "resources/image-model-prompt-library.md", "resources/failure-policy.md",
]
REQUIRED_SCRIPTS = [
    "scripts/pngkit.py", "scripts/layout_engine.py", "scripts/relation_guard.py",
    "scripts/reflow_verify.py", "scripts/result_check.py", "scripts/ab_harness.py",
    "scripts/self_test.py", "scripts/resource_guard.py", "scripts/precheck.py",
]
REQUIRED_DOCS = [
    "SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
    "MANIFEST.txt", "METHOD.md", "OUTPUT_CONTRACT.md",
    "examples/README.md", "examples/minimal-example.md",
]
REQUIRED_TESTS = [
    "tests/fixtures.py", "tests/run_tests.py", "tests/case_shape_matrix.py",
    "tests/validate_package.py", "tests/gap_matrix.py",
]
EXAMPLE_FILES = [
    "examples/example-case/EX01/input/case.json",
    "examples/example-case/EX01/input/relations.json",
    "examples/example-case/EX01/input/capability_scope.json",
    "examples/example-case/EX01/input/task.md",
    "examples/example-case/EX01/input/figure-spec.json",
    "examples/example-case/EX01/input/observed.json",
    "examples/example-case/EX01/input/readback.json",
    "examples/example-case/EX01/expected/metrics.json",
    "examples/example-case/EX01/expected/changes.md",
    "examples/example-case/EX02/input/case.json",
    "examples/example-case/EX02/input/relations.json",
    "examples/example-case/EX02/input/capability_scope.json",
    "examples/example-case/EX02/input/task.md",
    "examples/example-case/EX02/input/figure-spec.json",
    "examples/example-case/EX02/input/observed.json",
    "examples/example-case/EX02/input/readback.json",
    "examples/example-case/EX02/expected/metrics.json",
    "examples/example-case/EX02/illustrative/ab.json",
]
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}

# ---- mirrors of the published constants (drift detection) --------------------
PUBLISHED = {
    "consistency_check_count": 18,
    "active_edge_directions": 3,
    "active_arrowhead_positions": 5,
    "active_direction_outcomes": 8,
    "active_orientations": 2,
    "active_layout_axes": 2,
    "active_statuses": 3,
    "active_verdicts": 2,
    "active_finding_types": 5,
    "active_severity_levels": 4,
    "active_rules": 18,
    "channel_abs_tolerance": 8,
    "changed_frac_min": 0.002,
    "ink_threshold": 245,
    "ink_coverage_min": 0.002,
    "ink_coverage_max": 0.95,
    "min_orientation_aspect": 1.05,
    "orientation_tolerance_px": 0,
    "node_coverage_min": 1.0,
    "label_coverage_min": 1.0,
    "edge_direction_match_min": 1.0,
    "endpoint_match_min": 1.0,
    "prompt_coverage_min": 1.0,
    "edge_observation_coverage_min": 1.0,
    "coverage_min": 1.0,
    "extra_edge_max": 0,
    "overlap_max": 0,
    "layout_margin": 0.06,
    "layout_node_min_w": 0.16,
    "layout_node_min_h": 0.075,
    "layout_node_max_w": 0.36,
    "layout_char_w_cjk": 0.017,
    "layout_char_w_ascii": 0.0095,
    "layout_label_pad_w": 0.035,
    "layout_node_fill_max": 0.86,
    "layout_max_passes": 6,
    "layout_min_box_scale": 0.55,
    "layout_overlap_tolerance_frac": 0.0,
    "region_coord_min": 0.0,
    "region_coord_max": 1.0,
    "compare_gap_px": 6,
    "render_canvas_portrait_w": 600,
    "render_canvas_portrait_h": 900,
    "render_canvas_landscape_w": 900,
    "render_canvas_landscape_h": 600,
    "render_line_thickness": 3,
    "render_arrowhead_size": 14,
    "render_box_outline": 2,
    "render_gutter_frac": 0.035,
    "render_gutter_lane": 0.022,
    "render_font_scale": 3,
    "budget_max_model_requests_per_case": 64,
    "budget_max_case_seconds": 900,
    "budget_max_response_tokens": 16384,
    "max_files": 50,
    "max_file_bytes": 500000,
    "max_total_bytes": 2000000,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "ab_max_total": 100,
    "ab_arrow_direction": 30,
    "ab_clarity_layout": 25,
    "ab_content_completeness": 30,
    "ab_delivery": 15,
}
BANNED_SWITCH_WORDS = ["--" + "strict", "--" + "fail-closed",
                       "--" + "refuse", "fail_" + "closed",
                       "abort_" + "on_invalid"]


def text_has_always_exit0(root: pathlib.Path) -> bool:
    for name in ("relation_guard.py", "reflow_verify.py", "result_check.py",
                 "precheck.py", "ab_harness.py", "resource_guard.py", "self_test.py"):
        path = root / "scripts" / name
        if not path.exists():
            return False
        body = path.read_text(encoding="utf-8")
        if "return 0" not in body and "raise SystemExit(main())" not in body:
            return False
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Fast install self-check (diagnostic, exit 0).")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.time()
    root = pathlib.Path(args.skill_root)
    checks, problems = [], []

    def ok(name, condition, detail=""):
        checks.append({"name": name, "ok": bool(condition), "detail": detail})
        if not condition:
            problems.append("%s: %s" % (name, detail))

    for rel in (REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS + REQUIRED_TESTS
                + EXAMPLE_FILES):
        ok("exists:%s" % rel, (root / rel).exists(), "missing")

    skill_md = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").exists() else ""
    ok("skill:frontmatter", skill_md.startswith("---") and "name:" in skill_md
       and "description:" in skill_md, "SKILL.md needs YAML frontmatter name/description")
    ok("skill:name", "name: relation-arrow-reflow-guard" in skill_md, "skill name mismatch")
    ok("skill:mounted_path", "/skills/weekly-skill" in skill_md, "mounted path documented")
    ok("skill:runtime_paths", "/input/case.json" in skill_md and "/input/task.md" in skill_md
       and "/app/output" in skill_md and "/app/work" in skill_md and "/app/submission/SKILL.md" in skill_md,
       "runtime paths documented")

    policy = {}
    try:
        policy = json.loads((root / "resources" / "relation-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        problems.append("policy unreadable: %s" % exc)
    ok("policy:schema", policy.get("schema_version") == POLICY_SCHEMA, "schema mismatch")
    ok("policy:single_source", policy.get("single_source_of_constants") is True, "not single source")
    limits = policy.get("limits", {})
    extra = policy.get("limits_extra", {})
    for key, expected in sorted(PUBLISHED.items()):
        if key.startswith("active_"):
            continue
        if key in limits:
            actual = limits[key]
        elif key in extra:
            actual = extra[key]
        elif key == "consistency_check_count":
            actual = policy.get(key)
        elif key.startswith("budget_"):
            actual = policy.get("runtime", {}).get(key)
        elif key in ("max_files", "max_file_bytes", "max_total_bytes"):
            actual = policy.get("package_limits", {}).get(key)
        elif key.startswith("resource_guard_"):
            actual = policy.get("resource_guard", {}).get(key.replace("resource_guard_", ""))
        elif key == "ab_max_total":
            actual = policy.get("ab_rubric", {}).get("max_total")
        elif key.startswith("ab_"):
            actual = policy.get("ab_rubric", {}).get("weights", {}).get(key[3:])
        else:
            actual = None
        ok("mirror:%s" % key, actual == expected, "policy=%r expected=%r" % (actual, expected))
        if key in limits:
            ok("skill_md_table:%s" % key, key in skill_md and str(expected) in skill_md,
               "value %r not documented in SKILL.md" % (expected,))
    counts = {
        "consistency_check_count": (len(policy.get("consistency_checks", [])), 18),
        "active_edge_directions": (len(policy.get("edge_directions", [])), 3),
        "active_arrowhead_positions": (len(policy.get("arrowhead_positions", [])), 5),
        "active_direction_outcomes": (len(policy.get("direction_outcomes", [])), 8),
        "active_orientations": (len(policy.get("orientations", [])), 2),
        "active_layout_axes": (len(policy.get("layout_axes", [])), 2),
        "active_statuses": (len(policy.get("output_contract", {}).get("status_values", [])), 3),
        "active_verdicts": (len(policy.get("output_contract", {}).get("verdict_values", [])), 2),
        "active_finding_types": (len(policy.get("finding_types", [])), 5),
        "active_severity_levels": (len(policy.get("severity_levels", [])), 4),
        "active_rules": (len(policy.get("rules", [])), 18),
    }
    for key, (actual, expected) in sorted(counts.items()):
        ok("count:%s" % key, actual == expected, "actual=%r expected=%r" % (actual, expected))

    all_sources = ""
    pkg_facing = []
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append("forbidden suffix: %s" % rel)
        if path.is_symlink():
            problems.append("symlink: %s" % rel)
        if "__pycache__" in rel or rel.endswith(".pyc"):
            problems.append("cache artefact: %s" % rel)
        try:
            body = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
            continue
        if path.suffix in (".py", ".md", ".json", ".txt"):
            pkg_facing.append((rel, body))
            all_sources += body + "\n"
    ok("package:file_count", len(files) <= PUBLISHED["max_files"],
       "files=%d" % len(files))
    total_bytes = sum(p.stat().st_size for p in files)
    ok("package:total_bytes", total_bytes <= PUBLISHED["max_total_bytes"], "bytes=%d" % total_bytes)
    largest = max(files, key=lambda p: p.stat().st_size) if files else None
    ok("package:largest_file", largest is None or largest.stat().st_size <= PUBLISHED["max_file_bytes"],
       "largest=%s" % (largest.stat().st_size if largest else 0))
    for word in BANNED_SWITCH_WORDS:
        hits = [rel for rel, body in pkg_facing if word in body]
        ok("switch_word:%s" % word, not hits, "found in %s" % hits[:3])
    ok("scripts:always_exit0", text_has_always_exit0(root), "missing return 0 pattern")
    examples_readme = (root / "examples" / "README.md").read_text(encoding="utf-8") \
        if (root / "examples" / "README.md").exists() else ""
    ok("examples:labelled_illustrative",
       all(w in examples_readme for w in ("不是组织方案例", "官方答案", "synthetic")),
       "examples/README.md must label synthetic/illustrative")
    ab_path = root / "examples" / "example-case" / "EX02" / "illustrative" / "ab.json"
    if ab_path.exists():
        try:
            ab = json.loads(ab_path.read_text(encoding="utf-8"))
            ok("ab:illustrative", ab.get("illustrative") is True, "ab.json must be labelled illustrative")
        except Exception:  # noqa: BLE001
            ok("ab:illustrative", False, "ab.json unreadable")
    submission = root / "SUBMISSION.md"
    ok("submission:root", submission.exists(), "SUBMISSION.md at package root")
    if submission.exists():
        body = submission.read_text(encoding="utf-8")
        ok("submission:sections",
           all(k in body for k in ("好任务", "好作品", "好效果")),
           "SUBMISSION.md needs 好任务/好作品/好效果 headings")
    github = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines() \
        if (root / "GITHUB_URL.txt").exists() else []
    ok("github:first_line",
       bool(github) and github[0].strip() ==
       "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/relation-arrow-reflow-guard",
       "GITHUB_URL.txt first line mismatch")
    elapsed_ms = round((time.time() - t0) * 1000, 2)
    payload = {
        "schema": "relation-arrow-precheck/v1",
        "verdict": "PASS" if not problems else "FAIL",
        "checks": len(checks),
        "checks_passed": sum(1 for c in checks if c["ok"]),
        "problems": sorted(set(problems)),
        "elapsed_ms": elapsed_ms,
        "budget_ms": 1000,
        "note_zh": "安装自检是诊断，恒 exit 0；FAIL 只表示缺文件或常量漂移，不是拒答。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("precheck: %s (%d/%d checks, %.1f ms)" % (
            payload["verdict"], payload["checks_passed"], payload["checks"], elapsed_ms))
        for p in payload["problems"][:30]:
            print("  - " + p)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"advisory": True, "verdict": "FAIL", "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
