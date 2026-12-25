#!/usr/bin/env python3
"""Fast install self-check (< 2 s). Run this first so a convention mismatch is
caught before the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Exit code 0 = PASS, 1 = FAIL.  FAIL is an install diagnostic, **never a refusal**:
an engineer still runs the ledger and the read-back by the SKILL.md rules.  The
check never touches case material and never writes outside a temporary directory.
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

POLICY_SCHEMA = "patent-literature-search-policy/v1"
LEDGER_SCHEMA = "patent-literature-ledger/v1"
RESULT_CHECK_SCHEMA = "patent-literature-result-check/v1"
QUERY_PLAN_SCHEMA = "patent-search-query-plan/v1"
REQUIRED_RESOURCES = ["resources/patent-search-policy.json", "resources/search-protocol.md"]
REQUIRED_SCRIPTS = ["scripts/patent_ledger.py", "scripts/query_plan.py", "scripts/result_check.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASE = "examples/example-case/EX01/input.json"

# Published in resources/search-protocol.md §6 and SKILL.md §7.  A shipped
# script must read every policy key by name; these values are compared here.
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 2000,
    "min_query_synonyms": 1,
    "max_keywords_per_concept": 8,
    "citation_depth_default": 1,
    "bounded_raw_snippet_max_chars": 400,
    "claim_snippet_max_chars": 300,
    "max_claims_per_document": 60,
    "max_text_numbers_per_material": 200,
    "max_text_papers_per_material": 80,
    "required_facet_coverage_min": 1.0,
    "staleness_warn_days": 90,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "budget_max_model_requests": 64,
    "budget_max_seconds": 900,
    "active_legal_statuses": 8,
    "active_authorization_grades": 4,
    "active_family_link_types": 6,
    "active_required_facets": 5,
    "effectiveness_subweights": {"task_completion": 15, "correctness": 15,
                                 "completeness": 5, "verifiability": 5},
    "ab_dimension_weights": {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                             "reliability": 10, "ecosystem": 10},
}
PUBLISHED_PROTOCOL_LITERALS = ["1000", "8", "1", "400", "300", "1.0", "90", "3", "60", "10",
                               "512", "64", "900", "8", "4", "6", "5", "15/15/5/5", "40/25/15/10/10"]


def run(argv, timeout=20, env=None):
    import os
    base = os.environ.copy()
    base["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        base.update(env)
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=base)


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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.skill_root).resolve()
    started = time.perf_counter()
    checks, problems = [], []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            problems.append(f"{name}: {detail}")

    # 1. frontmatter
    check_frontmatter(root / "SKILL.md", problems)
    check("SKILL.md frontmatter", not any("frontmatter" in p for p in problems), "; ".join(problems))

    # 2. required files
    for rel in REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS:
        check(f"present: {rel}", (root / rel).is_file())
    check("example case present", (root / EXAMPLE_CASE).is_file())

    # 3. policy schema, statuses and published thresholds
    policy = {}
    try:
        policy = json.loads((root / "resources" / "patent-search-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:
        problems.append(f"policy unreadable: {exc}")
    check("policy schema", policy.get("schema") == POLICY_SCHEMA, str(policy.get("schema")))
    thresholds = policy.get("thresholds", {})
    for key, expected in PUBLISHED_THRESHOLDS.items():
        got = thresholds.get(key)
        check(f"policy threshold {key}", got == expected, f"{got!r} != published {expected!r}")
    check("legal status count", len(policy.get("legal_statuses", {})) ==
          thresholds.get("active_legal_statuses"))
    check("authorization grade count", len(policy.get("authorization_grades", {})) ==
          thresholds.get("active_authorization_grades"))
    check("family link type count", len(policy.get("family_link_types", [])) ==
          thresholds.get("active_family_link_types"))
    check("required facet count", len(policy.get("required_facets", [])) ==
          thresholds.get("active_required_facets"))

    # 4. ledger probe on the shipped example
    with tempfile.TemporaryDirectory() as td:
        probe = pathlib.Path(td)
        ledger_proc = run([sys.executable, str(root / "scripts" / "patent_ledger.py"),
                           "--case", str(root / EXAMPLE_CASE), "--out", str(probe / "ledger.json"),
                           "--result", str(probe / "result.json")])
        check("ledger probe exit 0", ledger_proc.returncode == 0, ledger_proc.stderr.strip()[-200:])
        check("ledger probe wrote a ledger", (probe / "ledger.json").is_file())
        summary = {}
        if (probe / "ledger.json").is_file():
            try:
                summary = json.loads((probe / "ledger.json").read_text(encoding="utf-8"))
            except Exception as exc:
                problems.append(f"ledger probe not JSON: {exc}")
        check("ledger schema", summary.get("schema") == LEDGER_SCHEMA, str(summary.get("schema")))
        check("ledger has records", (summary.get("summary", {}).get("records") or 0) > 0)
        claims = summary.get("claim_version_ledger") or []
        check("ledger extracts source-located claim versions",
              bool(claims) and all(str(row.get("source_locator") or "").strip() for row in claims),
              str(len(claims)))
        ocr_rows = summary.get("ocr_boundary_ledger") or []
        check("ledger retains OCR / merged-OCR boundaries",
              bool(ocr_rows) and any(row.get("merged_ocr_boundary") is True
                                     and row.get("boundary_retained") is True for row in ocr_rows)
              and all(row.get("boundary_retained") is True for row in ocr_rows), str(len(ocr_rows)))
        check("ledger answers the five questions",
              len(summary.get("five_questions") or []) == 5
              and all(str(q.get("answer") or "").strip() for q in summary.get("five_questions") or []))
        check("result adapter exit 0", (probe / "result.json").is_file())
        probe_result = {}
        if (probe / "result.json").is_file():
            try:
                probe_result = json.loads((probe / "result.json").read_text(encoding="utf-8"))
            except Exception as exc:
                problems.append(f"result probe not JSON: {exc}")
        probe_body = probe_result.get("result", {}) if isinstance(probe_result, dict) else {}
        check("result carries claim versions / OCR boundaries / five questions",
              bool(probe_body.get("claim_versions")) and bool(probe_body.get("ocr_boundaries"))
              and len(probe_body.get("five_questions") or []) == 5
              and isinstance(probe_body.get("corpus"), dict))

        # 5. read-back round trip: the skill arm is clean, the naive arm is flagged
        counter = run([sys.executable, str(root / "scripts" / "result_check.py"),
                       "--result", str(probe / "result.json"), "--ledger", str(probe / "ledger.json"),
                       "--case", str(root / EXAMPLE_CASE), "--report", str(probe / "report.json"),
                       "--json-only"])
        check("result_check exit 0", counter.returncode == 0)
        report = {}
        if (probe / "report.json").is_file():
            report = json.loads((probe / "report.json").read_text(encoding="utf-8"))
        check("read-back verdict is clean/review", report.get("verdict") in ("clean", "review"),
              str(report.get("verdict")))
        naive = run([sys.executable, str(root / "scripts" / "result_check.py"),
                     "--result", str(root / "examples/example-case/EX01/illustrative/result-baseline.json"),
                     "--case", str(root / EXAMPLE_CASE), "--report", str(probe / "naive.json"),
                     "--json-only"])
        check("naive arm still exits 0 (advisory)", naive.returncode == 0)
        naive_report = {}
        if (probe / "naive.json").is_file():
            naive_report = json.loads((probe / "naive.json").read_text(encoding="utf-8"))
        counts = naive_report.get("counts", {})
        for rule, minimum in (("status_repost_as_registry", 1), ("status_without_query_date", 1),
                              ("queries_missing_section", 1), ("family_without_member_rule", 1),
                              ("authorization_missing_section", 1)):
            check(f"naive arm reports {rule}", counts.get(rule, 0) >= minimum, str(counts.get(rule, 0)))

        # 6. query plan probe
        plan = run([sys.executable, str(root / "scripts" / "query_plan.py"),
                    "--brief", str(root / EXAMPLE_CASE), "--out", str(probe / "plan.json"),
                    "--json-only"])
        check("query plan exit 0", plan.returncode == 0)
        if (probe / "plan.json").is_file():
            plan_data = json.loads((probe / "plan.json").read_text(encoding="utf-8"))
            check("query plan schema", plan_data.get("schema") == QUERY_PLAN_SCHEMA)
            check("query plan split patent/technical",
                  {r["literature_type"] for r in plan_data.get("query_records", [])} == {"patent", "technical"})
            check("query plan never claims execution",
                  all(r.get("executed") is False for r in plan_data.get("query_records", [])))

        # 7. advisory probes: unusable input must never block
        for label, content in (("empty", ""), ("garbage", "not json at all"),
                               ("json-stub", '{"case_id": "X"}')):
            bad = probe / f"{label}.json"
            bad.write_text(content, encoding="utf-8")
            proc = run([sys.executable, str(root / "scripts" / "patent_ledger.py"),
                        "--case", str(bad), "--out", str(probe / f"{label}-ledger.json")])
            check(f"ledger never blocks on {label} input", proc.returncode == 0,
                  f"exit {proc.returncode}")

    # 8. no refusal switch in shipped scripts
    gate_hits = []
    # assembled at runtime so this scanner does not match its own source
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
    passed = sum(1 for c in checks if c["ok"])
    payload = {"schema": "patent-literature-precheck/v1", "skill_root": str(root),
               "passed": passed, "total": len(checks), "elapsed_ms": elapsed_ms,
               "budget_ms": budget, "pass": not problems,
               "problems": sorted(set(problems)), "checks": checks}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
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
