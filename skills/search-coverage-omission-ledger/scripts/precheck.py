#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first so a convention mismatch is
caught before the case loop.

    python3 /skills/weekly-skill/scripts/precheck.py
    python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Exit code 0 = PASS, 1 = FAIL.  FAIL is an install diagnostic (a missing file or a
constant that drifted from the published policy), **never a refusal**: an engineer
still runs the ledger and the read-back by the SKILL.md rules.  The check never
touches case material and never writes outside a temporary directory.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

POLICY_SCHEMA = "search-coverage-policy/v1"
LEDGER_SCHEMA = "search-coverage-ledger/v1"
RESULT_SCHEMA = "search-coverage-result/v1"
CHECK_SCHEMA = "search-coverage-result-check/v1"
PLAN_SCHEMA = "search-coverage-query-plan/v1"
AB_SCHEMA = "search-coverage-ab/v1"

REQUIRED_RESOURCES = ["resources/coverage-policy.json", "resources/coverage-protocol.md",
                      "resources/omission-taxonomy.md", "resources/coverage-report-template.json"]
REQUIRED_SCRIPTS = ["scripts/coverage_ledger.py", "scripts/result_check.py", "scripts/query_plan.py",
                    "scripts/evidence_check.py", "scripts/ab_harness.py", "scripts/self_test.py",
                    "scripts/resource_guard.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
                 "MANIFEST.txt"]
EXAMPLE = "examples/example-case"
CASES = ["EX01", "EX02", "EX03"]

# Mirrors of policy thresholds; the values below are also published in SKILL.md §7
# and resources/coverage-protocol.md §7.  A drift means the shipped script and the
# published constants disagree.
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "title_similarity_threshold": 0.92,
    "title_exact_required_chars": 12,
    "ta_year_window": 1,
    "token_min_chars": 4,
    "max_tokens_per_record": 12,
    "bounded_snippet_max_chars": 240,
    "denominator_rounding_digits": 4,
    "min_denominator_records": 3,
    "per_source_coverage_floor": 0.5,
    "max_unclassified_share": 0.25,
    "sufficient_min_coverage": 0.6,
    "min_supplementary_iterations": 1,
    "marginal_yield_min": 0.05,
    "max_iterations_reported": 8,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "budget_max_model_requests": 64,
    "budget_max_seconds": 900,
    "budget_max_response_tokens": 16384,
    "active_omission_classes": 9,
    "active_match_levels": 4,
    "active_exclusion_reasons": 6,
    "active_identifier_keys": 5,
    "active_coverage_grades": 3,
    "active_hit_statuses": 5,
    "effectiveness_subweights": {"task_completion": 15, "correctness": 15,
                                 "completeness": 5, "verifiability": 5},
    "ab_dimension_weights": {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                             "reliability": 10, "ecosystem": 10},
}
PROTOCOL_LITERALS = ["0.92", "12", "240", "0.6", "0.25", "0.5", "64", "900", "16384", "9", "4",
                     "6", "5", "3", "15/15/5/5", "40/25/15/10/10"]


def run(argv, timeout=20):
    import os
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def check_frontmatter(path: pathlib.Path, problems: list) -> None:
    if not path.is_file():
        problems.append(f"SKILL.md missing: {path}")
        return
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        problems.append("SKILL.md frontmatter: file does not start with ---")
        return
    end = text.find("\n---", 3)
    if end < 0:
        problems.append("SKILL.md frontmatter: no closing ---")
        return
    block = text[3:end]
    for key in ("name", "description"):
        match = re.search(rf"(?m)^{key}\s*:\s*(.+)$", block)
        if not match or not match.group(1).strip():
            problems.append(f"SKILL.md frontmatter: missing or empty {key}")
    name = re.search(r"(?m)^name\s*:\s*(\S+)", block)
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", name.group(1)):
        problems.append(f"SKILL.md frontmatter: invalid name {name.group(1)!r}")


def compare_expectations(ledger: dict, expected: dict) -> list:
    problems = []
    supp = ledger.get("supplementary") or {}
    effective = ledger["coverage_after_supplementary"] if supp.get("iteration_count") else ledger["coverage"]
    if not effective:
        effective = ledger["coverage"]
    got = {
        "denominator": effective.get("denominator"),
        "matched": effective.get("matched"),
        "pending_recheck": effective.get("pending_recheck"),
        "omitted": effective.get("omitted"),
        "coverage": effective.get("coverage"),
        "omission_rate": effective.get("omission_rate"),
        "coverage_before_supplementary": (ledger.get("coverage") or {}).get("coverage"),
        "omitted_before_supplementary": (ledger.get("coverage") or {}).get("omitted"),
        "duplicates_collapsed": ((ledger.get("reference_set") or {}).get("freeze") or {}).get("duplicates_collapsed"),
        "excluded": ((ledger.get("reference_set") or {}).get("freeze") or {}).get("excluded"),
        "grade": (ledger.get("grade") or {}).get("grade"),
        "residual_omissions": supp.get("residual_omissions"),
        "improved_iterations": supp.get("improved_iterations"),
        "null_yield_iterations": (ledger.get("supplementary") or {}).get("null_yield_iterations"),
        "unverified_reductions": (ledger.get("supplementary") or {}).get("unverified_reductions"),
    }
    final_classes = sorted((ledger.get("omission_ledger") or {}).get("classes_exercised", []))
    flags = sorted((ledger.get("run_status") or {}).get("flags", []))
    for key, value in got.items():
        if key in expected and expected[key] != value:
            problems.append(f"expectation {key}: expected {expected[key]!r} got {value!r}")
    if "classes_exercised_final" in expected and sorted(expected["classes_exercised_final"]) != final_classes:
        problems.append(f"expectation classes_exercised_final: expected "
                        f"{sorted(expected['classes_exercised_final'])} got {final_classes}")
    if "expected_flags" in expected and sorted(expected["expected_flags"]) != flags:
        problems.append(f"expectation expected_flags: expected {sorted(expected['expected_flags'])} got {flags}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.skill_root).resolve()
    started = time.perf_counter()
    checks, problems = [], []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            problems.append(f"{name}: {detail}")

    fm_problems: list = []
    check_frontmatter(root / "SKILL.md", fm_problems)
    check("SKILL.md frontmatter (name/description)", not fm_problems, "; ".join(fm_problems))

    for rel in REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS:
        check(f"present: {rel}", (root / rel).is_file())
    for case in CASES:
        check(f"example present: {case}", (root / EXAMPLE / case / "input.json").is_file())

    policy = {}
    try:
        policy = json.loads((root / "resources" / "coverage-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:                             # noqa: BLE001
        problems.append(f"policy unreadable: {exc}")
    check("policy schema", policy.get("schema") == POLICY_SCHEMA, str(policy.get("schema")))
    thresholds = policy.get("thresholds", {})
    for key, expected in PUBLISHED_THRESHOLDS.items():
        got = thresholds.get(key)
        check(f"policy threshold {key}", got == expected, f"{got!r} != published {expected!r}")
    check("omission class count",
          len([k for k in policy.get("omission_classes", {})]) == thresholds.get("active_omission_classes"),
          str(len(policy.get("omission_classes", {})))
          + f" != {thresholds.get('active_omission_classes')}")
    check("match level count", len(policy.get("match_levels", {})) == thresholds.get("active_match_levels"),
          str(len(policy.get("match_levels", {})))
          + f" != {thresholds.get('active_match_levels')}")
    check("exclusion reason count",
          len(policy.get("exclusion_reasons", {})) == thresholds.get("active_exclusion_reasons"),
          str(len(policy.get("exclusion_reasons", {})))
          + f" != {thresholds.get('active_exclusion_reasons')}")
    check("hit status count", len(policy.get("hit_statuses", {})) == thresholds.get("active_hit_statuses"),
          str(len(policy.get("hit_statuses", {})))
          + f" != {thresholds.get('active_hit_statuses')}")
    grades = policy.get("coverage", {}).get("grades", {})
    check("coverage grade count",
          len([k for k in grades if k != "active_coverage_grades"]) == thresholds.get("active_coverage_grades"),
          str(len([k for k in grades if k != "active_coverage_grades"]))
          + f" != {thresholds.get('active_coverage_grades')}")
    check("identifier key count",
          len(policy.get("identity", {}).get("identifier_keys", [])) == thresholds.get("active_identifier_keys"),
          str(len(policy.get("identity", {}).get("identifier_keys", [])))
          + f" != {thresholds.get('active_identifier_keys')}")
    check("rules C01–C16 present", len(policy.get("rules", [])) == 16, str(len(policy.get("rules", [])))
          + " != 16")
    check("single_source_of_constants", policy.get("single_source_of_constants") is True)
    protocol = (root / "resources" / "coverage-protocol.md")
    if protocol.is_file():
        text = protocol.read_text(encoding="utf-8")
        missing_literals = [lit for lit in PROTOCOL_LITERALS if lit not in text]
        check("protocol publishes the same thresholds", not missing_literals, str(missing_literals))
    else:
        check("protocol publishes the same thresholds", False, "coverage-protocol.md missing")

    with tempfile.TemporaryDirectory() as td:
        probe = pathlib.Path(td)
        ex01 = root / EXAMPLE / "EX01" / "input.json"
        ledger_proc = run([sys.executable, "-B", str(root / "scripts" / "coverage_ledger.py"),
                           "--case", str(ex01), "--out", str(probe / "ledger.json"),
                           "--result", str(probe / "result.json")])
        check("ledger probe exit 0", ledger_proc.returncode == 0, ledger_proc.stderr.strip()[-200:])
        ledger = {}
        if (probe / "ledger.json").is_file():
            try:
                ledger = json.loads((probe / "ledger.json").read_text(encoding="utf-8"))
            except Exception as exc:                     # noqa: BLE001
                problems.append(f"ledger probe not JSON: {exc}")
        check("ledger schema", ledger.get("schema") == LEDGER_SCHEMA, str(ledger.get("schema")))
        result = {}
        if (probe / "result.json").is_file():
            try:
                result = json.loads((probe / "result.json").read_text(encoding="utf-8"))
            except Exception as exc:                     # noqa: BLE001
                problems.append(f"result probe not JSON: {exc}")
        check("ledger records the policy hash", bool(ledger.get("policy_sha256")))
        for case in CASES:
            expected_path = root / EXAMPLE / case / "expected" / "expectations.json"
            run_proc = run([sys.executable, "-B", str(root / "scripts" / "coverage_ledger.py"),
                            "--case", str(root / EXAMPLE / case / "input.json"),
                            "--out", str(probe / f"{case}.json"), "--result", str(probe / f"{case}-r.json")])
            check(f"{case} ledger probe exit 0", run_proc.returncode == 0, run_proc.stderr.strip()[-200:])
            if not (probe / f"{case}.json").is_file():
                continue
            produced = json.loads((probe / f"{case}.json").read_text(encoding="utf-8"))
            if expected_path.is_file():
                expected = json.loads(expected_path.read_text(encoding="utf-8"))
                diffs = compare_expectations(produced, expected)
                check(f"{case} matches author expectations", not diffs, "; ".join(diffs[:3]))
            expected_status = ""
            if expected_path.is_file():
                expected_status = json.loads(expected_path.read_text(encoding="utf-8")).get("expected_status", "")
            if expected_status:
                produced_result = json.loads((probe / f"{case}-r.json").read_text(encoding="utf-8"))
                check(f"{case} status = {expected_status}", produced_result.get("status") == expected_status,
                      str(produced_result.get("status")))

        check_proc = run([sys.executable, "-B", str(root / "scripts" / "result_check.py"),
                          "--result", str(probe / "result.json"), "--ledger", str(probe / "ledger.json"),
                          "--case", str(ex01), "--report", str(probe / "readback.json"), "--json-only"])
        check("result_check exit 0", check_proc.returncode == 0)
        readback = {}
        if (probe / "readback.json").is_file():
            readback = json.loads((probe / "readback.json").read_text(encoding="utf-8"))
        check("read-back schema", readback.get("schema") == CHECK_SCHEMA, str(readback.get("schema")))
        check("read-back verdict clean/review", readback.get("verdict") in ("clean", "review"),
              str(readback.get("verdict")))
        naive = run([sys.executable, "-B", str(root / "scripts" / "result_check.py"),
                     "--result", str(root / EXAMPLE / "EX01" / "illustrative" / "result-baseline.json"),
                     "--case", str(ex01), "--report", str(probe / "naive.json"), "--json-only"])
        check("baseline arm still exits 0 (advisory)", naive.returncode == 0)
        naive_payload = {}
        if (probe / "naive.json").is_file():
            naive_payload = json.loads((probe / "naive.json").read_text(encoding="utf-8"))
        check("baseline arm is flagged for review", (naive_payload.get("total_violations") or 0) >= 5,
              str(naive_payload.get("total_violations")))
        for rule in ("denominator_from_hits", "reference_set_absent", "per_record_status_absent",
                     "supplementary_yield_absent", "stopping_rule_absent"):
            check(f"baseline arm reports {rule}",
                  (naive_payload.get("counts") or {}).get(rule, 0) >= 1,
                  str((naive_payload.get("counts") or {}).get(rule, 0)))

        plan_proc = run([sys.executable, "-B", str(root / "scripts" / "query_plan.py"),
                         "--case", str(ex01), "--out", str(probe / "plan.json"), "--json-only"])
        check("query plan exit 0", plan_proc.returncode == 0)
        plan = {}
        if (probe / "plan.json").is_file():
            plan = json.loads((probe / "plan.json").read_text(encoding="utf-8"))
        check("query plan schema", plan.get("schema") == PLAN_SCHEMA, str(plan.get("schema")))
        check("query plan never claims execution",
              all(row.get("executed") is False and row.get("hits_pointer") is None
                  for row in plan.get("query_records", [])))

        ev_proc = run([sys.executable, "-B", str(root / "scripts" / "evidence_check.py"),
                       "--case", str(ex01), "--ledger", str(probe / "ledger.json"),
                       "--report", str(probe / "evidence.json"), "--json-only"])
        check("evidence check exit 0", ev_proc.returncode == 0)
        evidence = {}
        if (probe / "evidence.json").is_file():
            evidence = json.loads((probe / "evidence.json").read_text(encoding="utf-8"))
        check("evidence check schema verified/attention",
              evidence.get("verdict") in ("verified", "attention"), str(evidence.get("verdict")))

        ab_proc = run([sys.executable, "-B", str(root / "scripts" / "ab_harness.py"),
                       "--case", str(ex01),
                       "--skill-result", str(root / EXAMPLE / "EX01" / "illustrative" / "result-skill.json"),
                       "--baseline-result", str(root / EXAMPLE / "EX01" / "illustrative" / "result-baseline.json"),
                       "--out", str(probe / "ab.json"), "--json-only"])
        check("A/B harness exit 0", ab_proc.returncode == 0)
        if (probe / "ab.json").is_file():
            ab = json.loads((probe / "ab.json").read_text(encoding="utf-8"))
            check("A/B schema", ab.get("schema") == AB_SCHEMA, str(ab.get("schema")))
            check("A/B skill arm ≥ baseline arm",
                  ab["scores"]["skill"]["total"] >= ab["scores"]["baseline"]["total"],
                  f"{ab['scores']['skill']['total']} vs {ab['scores']['baseline']['total']}")

        for label, content in (("empty", ""), ("garbage", "not json at all"),
                               ("json-stub", '{"case_id": "X"}')):
            bad = probe / f"{label}.json"
            bad.write_text(content, encoding="utf-8")
            for script, extra in ((("coverage_ledger.py"), ["--case", str(bad), "--out", str(probe / f"{label}-l.json")]),
                                  (("result_check.py"), ["--result", str(bad), "--report", str(probe / f"{label}-c.json")]),
                                  (("query_plan.py"), ["--case", str(bad), "--out", str(probe / f"{label}-p.json")])):
                proc = run([sys.executable, "-B", str(root / "scripts" / script)] + extra)
                check(f"{script} never blocks on {label} input", proc.returncode == 0,
                      f"exit {proc.returncode}")

    gate_hits = []
    refusal_patterns = tuple("".join(parts) for parts in (
        ("--", "strict"), ("fail", "-closed"), ("fail", "_closed"),
        ("reject", "_input"), ("sys.exit", "(1)")))
    for script in sorted((root / "scripts").glob("*.py")):
        text = script.read_text(encoding="utf-8")
        for pattern in refusal_patterns:
            if pattern in text:
                gate_hits.append(f"{script.name}: {pattern}")
    check("no refusal gate in shipped scripts", not gate_hits, "; ".join(gate_hits[:5]))

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    budget = thresholds.get("precheck_time_budget_ms", 1000)
    check(f"within time budget ({budget} ms)", elapsed_ms <= budget, f"{elapsed_ms} ms")
    passed = sum(1 for item in checks if item["ok"])
    payload = {"schema": "search-coverage-precheck/v1", "skill_root": str(root),
               "passed": passed, "total": len(checks), "elapsed_ms": elapsed_ms, "budget_ms": budget,
               "pass": not problems, "problems": sorted(set(problems)), "checks": checks}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"{'PASS' if payload['pass'] else 'FAIL'}  ({elapsed_ms} ms / {budget} ms budget, "
              f"{passed}/{len(checks)} checks)")
        for item in checks:
            print(("  ok   " if item["ok"] else "  FAIL ") + item["check"]
                  + (f" — {item['detail']}" if not item["ok"] and item["detail"] else ""))
        print("  note: FAIL is an install diagnostic, never a refusal; run the ledger and the "
              "read-back by SKILL.md regardless")
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
