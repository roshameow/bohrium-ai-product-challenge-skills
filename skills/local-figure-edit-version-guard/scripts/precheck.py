#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this BEFORE the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL here is an **install diagnostic and never a refusal**: an engineer still
runs the guard and the read-back by the SKILL.md rules. This check never writes
inside the package, never touches case material, and always exits 0.

Every number below mirrors a value published in `resources/edit-policy.json`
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

POLICY_SCHEMA = "local-figure-edit-policy/v1"
LEDGER_SCHEMA = "local-figure-edit-ledger/v1"
REQUIRED_RESOURCES = ["resources/edit-policy.json", "resources/edit-protocol.md",
                      "resources/version-ledger-rules.md",
                      "resources/image-model-prompt-library.md",
                      "resources/failure-policy.md"]
REQUIRED_SCRIPTS = ["scripts/pngkit.py", "scripts/edit_guard.py", "scripts/edit_verify.py",
                    "scripts/edit_render.py", "scripts/result_check.py", "scripts/ab_harness.py",
                    "scripts/self_test.py", "scripts/resource_guard.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt", "METHOD.md", "OUTPUT_CONTRACT.md",
                 "examples/README.md", "examples/minimal-example.md"]
REQUIRED_TESTS = ["tests/fixtures.py", "tests/run_tests.py", "tests/case_shape_matrix.py",
                  "tests/validate_package.py", "tests/gap_matrix.py"]
EXAMPLE_FILES = ["examples/example-case/EX01/input/case.json",
                 "examples/example-case/EX01/input/versions.json",
                 "examples/example-case/EX01/input/figure-spec.json",
                 "examples/example-case/EX01/expected/metrics.json",
                 "examples/example-case/EX02/illustrative/ab.json"]
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}

# ---- mirrors of the published constants (drift detection) --------------------
PUBLISHED = {
    "consistency_check_count": 16,
    "active_edit_kinds": 5,
    "active_region_kinds": 3,
    "active_object_classes": 3,
    "active_statuses": 4,
    "active_verdicts": 2,
    "active_finding_types": 5,
    "active_severity_levels": 4,
    "active_rules": 18,
    "channel_abs_tolerance": 8,
    "changed_frac_min": 0.005,
    "protect_identity_min_ratio": 0.99,
    "untouched_identity_min_ratio": 0.995,
    "bbox_growth_max_frac": 0.02,
    "object_count_tolerance": 0,
    "dimension_mismatch_tolerance_px": 0,
    "version_ledger_min_entries": 1,
    "compare_gap_px": 6,
    "changed_components_per_target_max": 2,
    "inherited_region_min_ratio": 0.90,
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
}
BANNED_SWITCH_WORDS = ["--strict", "--fail-closed", "--refuse", "fail_closed",
                       "abort_on_invalid"]


def text_has_always_exit0(root: pathlib.Path) -> bool:
    for name in ("edit_guard.py", "edit_verify.py", "result_check.py"):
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
    ok("skill:mounted_path", "/skills/weekly-skill" in skill_md, "mounted path documented")
    ok("skill:runtime_paths", "/input/case.json" in skill_md and "/app/output" in skill_md,
       "runtime paths documented")

    policy = {}
    try:
        policy = json.loads((root / "resources" / "edit-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        problems.append("policy unreadable: %s" % exc)
    ok("policy.schema", policy.get("schema_version") == POLICY_SCHEMA,
       str(policy.get("schema_version")))
    ok("policy.ledger_schema", policy.get("ledger_schema") == LEDGER_SCHEMA,
       str(policy.get("ledger_schema")))
    ok("policy.single_source", policy.get("single_source_of_constants") is True, "must be true")

    limits = policy.get("limits", {})
    extra = policy.get("limits_extra", {})
    runtime = policy.get("runtime", {})
    package = policy.get("package_limits", {})
    ab = policy.get("ab_rubric", {})
    guard = policy.get("resource_guard", {})
    oc = policy.get("output_contract", {})
    mirrored = {
        "consistency_check_count": policy.get("consistency_check_count"),
        "active_edit_kinds": len(policy.get("edit_kinds", [])),
        "active_region_kinds": len(policy.get("region_kinds", [])),
        "active_object_classes": len(policy.get("object_classes", [])),
        "active_statuses": len(oc.get("status_values", [])),
        "active_verdicts": len(oc.get("edit_verdict_values", [])),
        "active_finding_types": len(policy.get("finding_types", [])),
        "active_severity_levels": len(policy.get("severity_levels", [])),
        "active_rules": policy.get("rule_count"),
        "channel_abs_tolerance": limits.get("channel_abs_tolerance"),
        "changed_frac_min": limits.get("changed_frac_min"),
        "protect_identity_min_ratio": limits.get("protect_identity_min_ratio"),
        "untouched_identity_min_ratio": limits.get("untouched_identity_min_ratio"),
        "bbox_growth_max_frac": limits.get("bbox_growth_max_frac"),
        "object_count_tolerance": limits.get("object_count_tolerance"),
        "dimension_mismatch_tolerance_px": limits.get("dimension_mismatch_tolerance_px"),
        "version_ledger_min_entries": limits.get("version_ledger_min_entries"),
        "compare_gap_px": limits.get("compare_gap_px"),
        "changed_components_per_target_max": limits.get("changed_components_per_target_max"),
        "inherited_region_min_ratio": limits.get("inherited_region_min_ratio"),
        "budget_max_model_requests_per_case": runtime.get("budget_max_model_requests_per_case"),
        "budget_max_case_seconds": runtime.get("budget_max_case_seconds"),
        "budget_max_response_tokens": runtime.get("budget_max_response_tokens"),
        "max_files": package.get("max_files"),
        "max_file_bytes": package.get("max_file_bytes"),
        "max_total_bytes": package.get("max_total_bytes"),
        "ab_max_total": ab.get("max_total"),
        "resource_guard_input_multiple": guard.get("input_multiple"),
        "resource_guard_max_total_seconds": guard.get("max_total_seconds"),
        "resource_guard_max_single_seconds": guard.get("max_single_seconds"),
        "resource_guard_max_child_rss_mib": guard.get("max_child_rss_mib"),
    }
    for key, expected in PUBLISHED.items():
        ok("mirror:%s" % key, mirrored.get(key) == expected,
           "policy=%r published=%r" % (mirrored.get(key), expected))

    severity = policy.get("severity_matrix", {})
    for ftype in policy.get("finding_types", []):
        ok("severity_matrix:%s" % ftype,
           ftype in severity and set(severity[ftype]) == {"critical", "standard"},
           "matrix incomplete")
    valid_levels = {s["id"] for s in policy.get("severity_levels", [])}
    for ftype, row in severity.items():
        for crit, level in row.items():
            ok("severity_level:%s.%s" % (ftype, crit), level in valid_levels, str(level))
    known_limits = set(limits) | set(extra)
    for check in policy.get("consistency_checks", []):
        ok("check:%s.criticality" % check["id"], check.get("criticality") in ("critical", "standard"),
           str(check.get("criticality")))
        ok("check:%s.finding_type" % check["id"],
           check.get("finding_type") in policy.get("finding_types", []),
           str(check.get("finding_type")))
        ok("check:%s.limit_key" % check["id"], check.get("limit_key") in set(limits) | set(extra)
           or check.get("limit_key") in known_limits, "%s not in limits" % check.get("limit_key"))
    ok("checks:count", len(policy.get("consistency_checks", [])) == PUBLISHED["consistency_check_count"],
       str(len(policy.get("consistency_checks", []))))
    ok("rules:count", len(policy.get("rules", [])) == PUBLISHED["active_rules"],
       str(len(policy.get("rules", []))))
    ok("ab:weights_sum", sum(ab.get("weights", {}).values()) == ab.get("max_total"),
       str(ab.get("weights")))

    # package hygiene
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    ok("hygiene:file_count", len(files) <= PUBLISHED["max_files"], "%d files" % len(files))
    total = sum(p.stat().st_size for p in files)
    ok("hygiene:total_bytes", total <= PUBLISHED["max_total_bytes"], "%d bytes" % total)
    for path in files:
        rel = path.relative_to(root).as_posix()
        ok("hygiene:suffix:%s" % rel, path.suffix.lower() not in FORBIDDEN_SUFFIXES,
           "unsupported resource type")
        ok("hygiene:size:%s" % rel, path.stat().st_size <= PUBLISHED["max_file_bytes"],
           "%d bytes" % path.stat().st_size)
        ok("hygiene:pycache:%s" % rel, "__pycache__" not in rel and not rel.endswith(".pyc"), "cache")
        ok("hygiene:symlink:%s" % rel, not path.is_symlink(), "symlink")
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            ok("hygiene:utf8:%s" % rel, False, "not UTF-8")
    for path in (root / "scripts").glob("*.py"):
        if path.name in ("precheck.py", "self_test.py"):
            continue
        body = path.read_text(encoding="utf-8")
        for word in BANNED_SWITCH_WORDS:
            if word in body:
                ok("advisory:%s:%s" % (path.name, word), False, "found a refusal switch")
    ok("advisory:always_exit0", text_has_always_exit0(root),
       "scripts must not exit non-zero on data")

    verdict = "PASS" if not problems else "FAIL"
    elapsed = round((time.time() - t0) * 1000, 2)
    payload = {"verdict": verdict, "checks": len(checks), "problems": problems,
               "elapsed_ms": elapsed, "time_budget_ms": 1000, "files": len(files),
               "bytes": total,
               "note_zh": ("这是安装诊断，不是拒答：即使报 FAIL，仍按 SKILL.md 继续跑 guard 与回读；"
                           "本脚本恒 exit 0。")}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("precheck: %s (%d checks, %s ms)" % (verdict, len(checks), elapsed))
        for p in problems:
            print("  - " + p)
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
