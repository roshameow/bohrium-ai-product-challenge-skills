#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first, before the case loop, so a
convention mismatch is caught immediately.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL is an install diagnostic and **never a refusal**: an engineer still runs
the ledger and the read-back by the SKILL.md rules. The check never writes inside
the package and never touches case material. Exit code is always 0.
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

POLICY_SCHEMA = "research-quality-appraisal-policy/v1"
LEDGER_SCHEMA = "research-quality-appraisal-ledger/v1"
REQUIRED_RESOURCES = ["resources/appraisal-policy.json", "resources/appraisal-protocol.md"]
REQUIRED_SCRIPTS = ["scripts/appraisal_ledger.py", "scripts/evidence_check.py",
                    "scripts/grade_aggregate.py", "scripts/result_check.py",
                    "scripts/review_workbench.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASES = ["examples/example-case/EX01/input.json", "examples/example-case/EX02/input.json"]

# Mirrors of the values published in resources/appraisal-policy.json (thresholds
# block), SKILL.md §'Published constants' and resources/appraisal-protocol.md §9.
# A shipped script reads every one of them by name; this table detects drift.
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "met_tier_max": 2,
    "abstract_only_tier": 3,
    "metadata_only_tier": 4,
    "quote_max_chars": 300,
    "abstract_doc_max_chars": 2500,
    "core_item_count": 16,
    "dimension_count": 4,
    "min_design_checkpoints": 1,
    "required_summary_rows_per_document": 16,
    "selection_coverage_min": 1.0,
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
    "active_judgement_levels": 6,
    "active_bias_levels": 4,
    "active_evidence_tiers": 5,
    "active_decisions": 3,
    "active_relevance_codes": 5,
    "active_source_tiers": 5,
    "active_rules": 12,
    "active_design_profiles": 13,
    "active_checkpoints": 41,
}
PUBLISHED_GRADES = {"A": 0.85, "B": 0.65, "C": 0.40,
                    "dimension_coverage_floor_for_A": 0.75,
                    "insufficient_evidence_coverage": 0.50,
                    "overall_coverage_min": 0.50}
PUBLISHED_AB_WEIGHTS = {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                        "reliability": 10, "ecosystem": 10}
PUBLISHED_SUBWEIGHTS = {
    "effectiveness": {"task_completion": 15, "correctness": 15, "completeness": 5, "verifiability": 5},
    "usage_gain": {"quality_gain": 15, "efficiency_gain": 5, "gain_verifiability": 5},
    "innovation": {"new_capability": 5, "method_improvement": 5, "innovation_evidence": 5},
    "reliability": {"call_usability": 3, "stability": 4, "exception_handling": 3},
    "ecosystem": {"docs": 3, "reusability": 4, "sharing": 3},
}
PROTOCOL_LITERALS = ["1000", "16", "4", "300", "2500", "0.85", "0.65", "0.40", "0.75", "0.50",
                     "60", "10", "512", "64", "900", "16384", "40/25/15/10/10", "15/15/5/5",
                     "15/5/5", "5/5/5", "3/4/3", "3/4/3", "41", "13"]
# The lexicon is published in resources/appraisal-policy.json
# (forbidden_switch_lexicon) and loaded at run time; this module hard-codes nothing.
FORBIDDEN_SWITCH_WORDS: tuple[str, ...] = ()


def run(argv, timeout=30):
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
        m = re.search(rf"(?m)^{key}\s*:\s*(.+)$", block)
        if not m or not m.group(1).strip():
            problems.append(f"SKILL.md frontmatter: missing or empty {key}")
    name = re.search(r"(?m)^name\s*:\s*(\S+)", block)
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", name.group(1)):
        problems.append(f"SKILL.md frontmatter: invalid name {name.group(1)!r}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root).resolve()
    started = time.perf_counter()
    checks: list[dict] = []
    problems: list[str] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(passed), "detail": detail})
        if not passed:
            problems.append(f"{name}: {detail}")

    check_frontmatter(root / "SKILL.md", problems)
    check("SKILL.md frontmatter valid", not any("frontmatter" in p for p in problems),
          "; ".join(p for p in problems if "frontmatter" in p))
    for rel in REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS:
        check(f"present: {rel}", (root / rel).is_file())
    for rel in EXAMPLE_CASES:
        check(f"present: {rel}", (root / rel).is_file())

    policy, policy_error = {}, ""
    try:
        policy = json.loads((root / "resources" / "appraisal-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:                                # noqa: BLE001
        policy_error = f"{type(exc).__name__}: {exc}"
    check("policy parses", not policy_error, policy_error)
    check("policy schema", policy.get("schema") == POLICY_SCHEMA, str(policy.get("schema")))
    FORBIDDEN_SWITCH_WORDS = tuple((policy.get("forbidden_switch_lexicon") or {}).get("tokens") or [])
    check("policy marks single source", policy.get("single_source_of_constants") is True)

    thresholds = policy.get("thresholds", {})
    drift = {k: (v, thresholds.get(k)) for k, v in PUBLISHED_THRESHOLDS.items() if thresholds.get(k) != v}
    check("published thresholds match policy", not drift, json.dumps(drift, ensure_ascii=False))
    grades = policy.get("grades", {})
    flat = dict(grades.get("dimension_grade_thresholds", {}))
    flat.update({k: grades.get(k) for k in ("dimension_coverage_floor_for_A",
                                            "insufficient_evidence_coverage", "overall_coverage_min")})
    drift_g = {k: (v, flat.get(k)) for k, v in PUBLISHED_GRADES.items() if flat.get(k) != v}
    check("published grade thresholds match policy", not drift_g, json.dumps(drift_g, ensure_ascii=False))
    check("AB weights match policy", thresholds.get("ab_dimension_weights") == PUBLISHED_AB_WEIGHTS,
          json.dumps(thresholds.get("ab_dimension_weights"), ensure_ascii=False))
    sub = {k: thresholds.get(f"{k}_subweights") for k in PUBLISHED_SUBWEIGHTS}
    check("sub-weights match policy", sub == PUBLISHED_SUBWEIGHTS, json.dumps(sub, ensure_ascii=False))

    check("16 core items", len(policy.get("core_items", [])) == 16, str(len(policy.get("core_items", []))))
    dims = [d.get("dimension_id") for d in policy.get("dimensions", [])]
    check("4 dimensions D1-D4", dims == ["D1", "D2", "D3", "D4"], str(dims))
    check("design profiles >= 13", len(policy.get("design_profiles", {})) >= 13,
          str(len(policy.get("design_profiles", {}))))
    checkpoints = [cp["id"] for prof in policy.get("design_profiles", {}).values()
                   for cp in prof.get("checkpoints", [])]
    check("41 type-specific checkpoints", len(checkpoints) == 41, str(len(checkpoints)))
    check("every checkpoint has a dimension", all(cp in policy.get("checkpoint_dimension_map", {})
                                                 for cp in checkpoints),
          str(sorted(set(checkpoints) - set(policy.get("checkpoint_dimension_map", {})))))
    check("judgement vocabulary", set(policy.get("judgement_levels", {})) ==
          {"met", "partially_met", "not_met", "unclear", "not_reported", "not_applicable"},
          str(sorted(policy.get("judgement_levels", {}))))
    check("bias levels", len(policy.get("bias_levels", {})) == 4, str(sorted(policy.get("bias_levels", {}))))

    regex_errors = []
    for profile in policy.get("design_profiles", {}).values():
        for cp in profile.get("checkpoints", []):
            for key in ("positive_regex", "negative_regex"):
                try:
                    re.compile(cp[key])
                except Exception as exc:                    # noqa: BLE001
                    regex_errors.append(f"{cp['id']}.{key}: {exc}")
    for item in policy.get("core_items", []):
        for probe in item.get("positive_probes", []) + item.get("negative_probes", []):
            try:
                re.compile(probe["regex"])
            except Exception as exc:                        # noqa: BLE001
                regex_errors.append(f"{probe['probe_id']}: {exc}")
    check("all rubric regexes compile", not regex_errors, "; ".join(regex_errors[:3]))

    script_blob = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                            for p in sorted((root / "scripts").glob("*.py")))
    found = [w for w in FORBIDDEN_SWITCH_WORDS if w in script_blob]
    check("no refusal gate in shipped scripts", not found, str(found))

    # behaviour smoke test on the shipped example, inside a temp dir
    ex = root / "examples/example-case/EX01/input.json"
    ledger_rows, abstains, quote_states, deterministic = 0, 0, [], False
    ledger: dict = {}
    if ex.is_file():
        with tempfile.TemporaryDirectory() as td:
            r1 = run([sys.executable, str(root / "scripts/appraisal_ledger.py"), "--case", str(ex),
                      "--policy", str(root / "resources/appraisal-policy.json"),
                      "--out", str(pathlib.Path(td) / "a1.json"),
                      "--result", str(pathlib.Path(td) / "r1.json")])
            r2 = run([sys.executable, str(root / "scripts/appraisal_ledger.py"), "--case", str(ex),
                      "--policy", str(root / "resources/appraisal-policy.json"),
                      "--out", str(pathlib.Path(td) / "a2.json")])
            check("ledger runs on EX01", r1.returncode == 0, r1.stderr.strip()[-160:])
            try:
                ledger = json.loads((pathlib.Path(td) / "a1.json").read_text(encoding="utf-8"))
            except Exception:                               # noqa: BLE001
                ledger = {}
            rows = [row for doc in ledger.get("documents", []) for row in doc.get("rows", [])]
            ledger_rows = len(rows)
            abstains = sum(1 for row in rows if row.get("abstain"))
            quote_states = [e.get("quote_check", {}).get("status") for row in rows
                            for e in row.get("evidence", [])]
            deterministic = (pathlib.Path(td) / "a1.json").read_bytes() == \
                (pathlib.Path(td) / "a2.json").read_bytes()
    check("EX01 ledger >= 16 rows", ledger_rows >= 16, str(ledger_rows))
    check("EX01 ledger deterministic", deterministic)
    check("EX01 quotes all verified", set(quote_states) <= {"verified"}, str(sorted(set(quote_states))))
    check("ledger schema declared", ledger.get("schema") == LEDGER_SCHEMA, str(ledger.get("schema")))

    # evidence_check must reject a fabricated quote and a wrong locator
    fabricated = wrong_locator = False
    ex_doc = root / "examples/example-case/EX01/materials/paper-fulltext.md"
    if ex_doc.is_file():
        out = run([sys.executable, str(root / "scripts/evidence_check.py"), "--document", str(ex_doc),
                   "--quote", "本研究共纳入9999名受试者并采用双盲随机分组。", "--locator", "p.9 §Fabricated",
                   "--json"])
        try:
            res = json.loads(out.stdout)
            fabricated = res["results"][0]["status"] == "not_found"
        except Exception:                                   # noqa: BLE001
            fabricated = False
        out = run([sys.executable, str(root / "scripts/evidence_check.py"), "--document", str(ex_doc),
                   "--quote", "方便抽样", "--locator", "p.9 §NotThere", "--json"])
        try:
            res = json.loads(out.stdout)
            wrong_locator = res["results"][0]["status"] in {"not_found", "misplaced"}
        except Exception:                                   # noqa: BLE001
            wrong_locator = False
    check("evidence_check catches fabricated quote", fabricated)
    check("evidence_check catches wrong locator", wrong_locator)

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    budget_ok = elapsed_ms <= PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    payload = {
        "skill_root": str(root),
        "verdict": "PASS" if not problems else "FAIL",
        "problems": sorted(set(problems)),
        "checks": checks,
        "elapsed_ms": elapsed_ms,
        "precheck_time_budget_ms": PUBLISHED_THRESHOLDS["precheck_time_budget_ms"],
        "within_budget": budget_ok,
        "note_zh": "FAIL 只是安装自检提示（缺文件或常量漂移），不是拒答：仍应按 SKILL.md 跑账本与回读。",
        "ledger_rows_on_EX01": ledger_rows,
        "abstains_on_EX01": abstains,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['verdict']}  {elapsed_ms} ms / {payload['precheck_time_budget_ms']} ms  "
              f"checks={len(checks)} problems={len(payload['problems'])}")
        for problem in payload["problems"]:
            print(f"  - {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
