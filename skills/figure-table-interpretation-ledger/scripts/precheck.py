#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this BEFORE the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL here is an **install diagnostic and never a refusal**: an engineer still
runs the ledger and the read-back by the SKILL.md rules. This check never writes
inside the package, never touches case material, and always exits 0.

Every number below mirrors a value published in `resources/figure-policy.json`
and `SKILL.md §公开常量`; a mismatch is "constant drift" — the exact failure this
check exists to catch.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re
import time

POLICY_SCHEMA = "figure-interpretation-policy/v1"
LEDGER_SCHEMA = "figure-interpretation-ledger/v1"
REQUIRED_RESOURCES = ["resources/figure-policy.json", "resources/figure-protocol.md",
                      "resources/element-taxonomy.md", "resources/defect-library.md"]
REQUIRED_SCRIPTS = ["scripts/material_probe.py", "scripts/evidence_check.py",
                    "scripts/consistency_audit.py", "scripts/severity_grade.py",
                    "scripts/figure_ledger.py", "scripts/result_check.py",
                    "scripts/self_test.py", "scripts/resource_guard.py",
                    "scripts/ab_harness.py", "scripts/review_workbench.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt", "examples/README.md"]
EXAMPLE_CASES = [f"examples/example-case/{c}/input.json" for c in ("EX01", "EX02", "EX03")]
EXAMPLE_ARMS = [f"examples/example-case/{c}/illustrative/{arm}.json"
                for c in ("EX01", "EX02", "EX03")
                for arm in ("result-baseline", "result-skill", "ab")]
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}

# ---- mirrors of the published constants (drift detection) --------------------
PUBLISHED = {
    "consistency_check_count": 20,
    "active_element_kinds": 16,
    "active_scale_types": 8,
    "active_error_bar_definitions": 8,
    "active_claim_kinds": 4,
    "active_statuses": 4,
    "active_finding_types": 5,
    "active_severity_levels": 4,
    "active_evidence_tiers": 5,
    "active_rules": 20,
    "met_tier_max": 2,
    "tick_rel_tolerance": 0.02,
    "log_spacing_rel_tolerance": 0.05,
    "value_range_tolerance_frac": 0.02,
    "unit_pair_rel_tolerance": 0.10,
    "n_abs_tolerance": 0.0,
    "pct_tolerance_pp": 0.5,
    "scale_bar_rel_tolerance": 0.05,
    "tick_min_count": 3,
    "quote_min_chars": 2,
    "quote_max_chars": 400,
    "dimension_coverage_floor": 0.50,
    "overall_coverage_min": 0.50,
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
BANNED_SWITCH_WORDS = ["--strict", "--fail-closed", "--refuse", "fail_closed", "abort_on_invalid"]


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
            problems.append(f"{name}: {detail}")

    for rel in REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS + EXAMPLE_CASES + EXAMPLE_ARMS:
        ok(f"exists:{rel}", (root / rel).exists(), "missing")

    policy = {}
    try:
        policy = json.loads((root / "resources" / "figure-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        problems.append(f"policy unreadable: {exc}")
    ok("policy.schema", policy.get("schema_version") == POLICY_SCHEMA, str(policy.get("schema_version")))
    ok("policy.ledger_schema", policy.get("ledger_schema") == LEDGER_SCHEMA,
       str(policy.get("ledger_schema")))
    ok("policy.single_source", policy.get("single_source_of_constants") is True, "must be true")

    limits = policy.get("limits", {})
    runtime = policy.get("runtime", {})
    grading = policy.get("grading", {})
    package = policy.get("package_limits", {})
    ab = policy.get("ab_rubric", {})
    guard = policy.get("resource_guard", {})
    mirrored = {
        "consistency_check_count": policy.get("consistency_check_count"),
        "active_element_kinds": len(policy.get("element_kinds", {})),
        "active_scale_types": len(policy.get("scale_types", [])),
        "active_error_bar_definitions": len(policy.get("error_bar_definitions", [])),
        "active_claim_kinds": len(policy.get("output_contract", {}).get("claim_kinds", [])),
        "active_statuses": len(policy.get("output_contract", {}).get("status_values", [])),
        "active_finding_types": len(policy.get("finding_types", [])),
        "active_severity_levels": len(policy.get("severity_levels", [])),
        "active_evidence_tiers": len(policy.get("evidence_tiers", {})),
        "active_rules": policy.get("rule_count"),
        "met_tier_max": policy.get("met_tier_max"),
        "tick_rel_tolerance": limits.get("tick_rel_tolerance"),
        "log_spacing_rel_tolerance": limits.get("log_spacing_rel_tolerance"),
        "value_range_tolerance_frac": limits.get("value_range_tolerance_frac"),
        "unit_pair_rel_tolerance": limits.get("unit_pair_rel_tolerance"),
        "n_abs_tolerance": limits.get("n_abs_tolerance"),
        "pct_tolerance_pp": limits.get("pct_tolerance_pp"),
        "scale_bar_rel_tolerance": limits.get("scale_bar_rel_tolerance"),
        "tick_min_count": limits.get("tick_min_count"),
        "quote_min_chars": limits.get("quote_min_chars"),
        "quote_max_chars": limits.get("quote_max_chars"),
        "dimension_coverage_floor": grading.get("dimension_coverage_floor"),
        "overall_coverage_min": grading.get("overall_coverage_min"),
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
        ok(f"mirror:{key}", mirrored.get(key) == expected,
           f"policy={mirrored.get(key)!r} published={expected!r}")

    severity = policy.get("severity_matrix", {})
    for ftype in policy.get("finding_types", []):
        ok(f"severity_matrix:{ftype}", ftype in severity and
           set(severity[ftype]) == {"critical", "standard"}, "matrix incomplete")
    for check in policy.get("consistency_checks", []):
        ok(f"check:{check['id']}.criticality", check.get("criticality") in ("critical", "standard"),
           str(check.get("criticality")))
        ok(f"check:{check['id']}.finding_type", check.get("finding_type") in policy.get(
            "finding_types", []), str(check.get("finding_type")))
        ok(f"check:{check['id']}.limit_key", check.get("limit_key") in limits,
           f"{check.get('limit_key')} not in limits")

    # package hygiene
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    ok("hygiene:file_count", len(files) <= PUBLISHED["max_files"], f"{len(files)} files")
    total = sum(p.stat().st_size for p in files)
    ok("hygiene:total_bytes", total <= PUBLISHED["max_total_bytes"], f"{total} bytes")
    for path in files:
        rel = path.relative_to(root).as_posix()
        ok(f"hygiene:suffix:{rel}", path.suffix.lower() not in FORBIDDEN_SUFFIXES,
           "unsupported resource type")
        ok(f"hygiene:size:{rel}", path.stat().st_size <= PUBLISHED["max_file_bytes"],
           f"{path.stat().st_size} bytes")
        ok(f"hygiene:pycache:{rel}", "__pycache__" not in rel and not rel.endswith(".pyc"), "cache")
        ok(f"hygiene:symlink:{rel}", not path.is_symlink(), "symlink")
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            ok(f"hygiene:utf8:{rel}", False, "not UTF-8")
    # no fail-closed switch anywhere in the shipped scripts
    for path in (root / "scripts").glob("*.py"):
        if path.name in ("precheck.py", "self_test.py"):
            continue  # these two define the word list itself
        text = path.read_text(encoding="utf-8")
        for word in BANNED_SWITCH_WORDS:
            if word in text:
                ok(f"advisory:{path.name}:{word}", False, "found a refusal switch")
    ok("advisory:always_exit0", text_has_always_exit0(root), "scripts must not exit non-zero on data")

    verdict = "PASS" if not problems else "FAIL"
    elapsed = round((time.time() - t0) * 1000, 2)
    payload = {"verdict": verdict, "checks": len(checks), "problems": problems,
               "elapsed_ms": elapsed,
               "time_budget_ms": 1000,
               "note_zh": ("这是安装诊断，不是拒答：即使报 FAIL，仍按 SKILL.md 继续跑账本与回读；"
                           "本脚本恒 exit 0。")}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"precheck: {verdict} ({len(checks)} checks, {elapsed} ms)")
        for p in problems:
            print("  - " + p)
    return 0


def text_has_always_exit0(root: pathlib.Path) -> bool:
    for name in ("figure_ledger.py", "consistency_audit.py", "evidence_check.py",
                 "material_probe.py", "result_check.py"):
        text = (root / "scripts" / name).read_text(encoding="utf-8")
        if "return 0" not in text:
            return False
    return True


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
