#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this BEFORE the case loop, so a convention
mismatch is caught immediately instead of after burning case budget.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL is an **install diagnostic and never a refusal**: an engineer still runs
the ledger and the read-back by the SKILL.md rules. The check never writes inside
the package and never touches case material. The exit code is always 0.

Every number below mirrors a value published in `resources/review-policy.json`,
`SKILL.md §严重度矩阵` and `resources/review-protocol.md §9`; a mismatch is
"constant drift" — the failure mode this check exists to catch.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

POLICY_SCHEMA = "methods-statistics-review-policy/v1"
LEDGER_SCHEMA = "methods-statistics-review-ledger/v1"
REQUIRED_RESOURCES = ["resources/review-policy.json", "resources/review-protocol.md",
                      "resources/defect-library.md", "resources/reporting-standards.md"]
REQUIRED_SCRIPTS = ["scripts/review_ledger.py", "scripts/evidence_check.py",
                    "scripts/numeric_audit.py", "scripts/severity_grade.py",
                    "scripts/result_check.py", "scripts/review_workbench.py",
                    "scripts/self_test.py", "scripts/resource_guard.py",
                    "scripts/ab_harness.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASES = ["examples/example-case/EX01/input.json",
                 "examples/example-case/EX02/input.json",
                 "examples/example-case/EX03/input.json"]

# ---- mirrors of the published constants (drift detection) --------------------
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "quote_min_chars": 24,
    "quote_max_chars": 300,
    "quote_context_chars": 120,
    "met_tier_max": 2,
    "abstract_only_tier": 3,
    "metadata_only_tier": 4,
    "core_item_count": 27,
    "dimension_count": 5,
    "audit_surface_count": 6,
    "min_design_checkpoints": 2,
    "active_judgement_levels": 8,
    "active_statuses": 5,
    "active_finding_types": 6,
    "active_severity_levels": 4,
    "active_evidence_tiers": 5,
    "active_rules": 16,
    "active_design_profiles": 13,
    "active_design_checkpoints": 36,
    "active_numeric_checks": 9,
    "pct_tolerance_pp": 0.55,
    "p_tolerance": 0.0015,
    "ci_log_center_tolerance": 0.02,
    "unit_pair_rel_tolerance": 0.10,
    "alpha_default": 0.05,
    "z_two_sided_95": 1.959964,
    "z_power_80": 0.841621,
    "sample_size_ratio_floor": 0.80,
    "sample_size_ratio_ceil": 1.25,
    "multiplicity_inflation_flag": 0.10,
    "multiplicity_min_family": 2,
    "n_flow_abs_tolerance": 0.0,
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
}
PUBLISHED_SEVERITY_MATRIX = {
    "error": {"critical": "S1", "standard": "S2"},
    "insufficient_evidence": {"critical": "S2", "standard": "S3"},
    "norm_violation": {"critical": "S2", "standard": "S3"},
    "advisory": {"critical": "S4", "standard": "S4"},
    "pending_recheck": {"critical": "S2", "standard": "S3"},
    "checked_pass": {"critical": "none", "standard": "none"},
    "not_applicable": {"critical": "none", "standard": "none"},
    "not_checked": {"critical": "none", "standard": "none"},
}
PUBLISHED_SEVERITY_WEIGHTS = {"S1": 8, "S2": 4, "S3": 2, "S4": 1, "none": 0}
PUBLISHED_GRADES = {"dimension_coverage_floor": 0.50, "overall_coverage_min": 0.50,
                    "verdicts": ["no_findings", "minor_revision", "major_revision",
                                 "unsound", "insufficient_evidence"]}
PUBLISHED_AB_WEIGHTS = {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                        "reliability": 10, "ecosystem": 10}
PUBLISHED_SUBWEIGHTS = {
    "effectiveness": {"task_completion": 15, "correctness": 15, "completeness": 5,
                      "verifiability": 5},
    "usage_gain": {"quality_gain": 15, "efficiency_gain": 5, "gain_verifiability": 5},
    "innovation": {"new_capability": 5, "method_improvement": 5, "innovation_evidence": 5},
    "reliability": {"call_usability": 3, "stability": 4, "exception_handling": 3},
    "ecosystem": {"docs": 3, "reusability": 4, "sharing": 3},
}
PUBLISHED_CRITICAL_ITEMS = ["D1.1", "D1.2", "D1.4", "D1.5", "D2.1", "D2.2", "D2.5", "D3.1",
                            "D3.3", "D4.1", "D4.2", "D5.1", "D5.3", "D5.6"]
PUBLISHED_NUMERIC_LIMIT_KEYS = {
    "N01": "pct_tolerance_pp", "N02": "ci_symmetry_tolerance", "N03": "p_tolerance",
    "N04": "p_tolerance", "N05": "p_tolerance", "N06": "p_tolerance",
    "N07": "ci_log_center_tolerance", "N08": "sample_size_ratio_floor",
    "N09": "multiplicity_inflation_flag", "N10": "n_flow_abs_tolerance",
    "N11": "pct_tolerance_pp", "N12": "unit_pair_rel_tolerance",
}
FORBIDDEN_LEXICON = ["--strict", "fail-closed", "sys." + "exit(1)", "System" + "Exit(1)"]


def check(root: pathlib.Path) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    checks: list[str] = []

    def ok(name: str) -> None:
        checks.append(name)

    for rel in REQUIRED_RESOURCES + REQUIRED_SCRIPTS + REQUIRED_DOCS:
        if (root / rel).is_file():
            ok(f"present:{rel}")
        else:
            problems.append(f"missing required file: {rel}")

    try:
        policy = json.loads((root / "resources" / "review-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:                          # noqa: BLE001
        problems.append(f"policy unreadable: {type(exc).__name__}: {exc}")
        return problems, checks
    if policy.get("schema") != POLICY_SCHEMA:
        problems.append(f"policy schema {policy.get('schema')!r} != {POLICY_SCHEMA!r}")
    else:
        ok("policy schema")
    if policy.get("single_source_of_constants") is not True:
        problems.append("policy does not declare single_source_of_constants: true")
    else:
        ok("single constant source declared")

    thresholds = policy.get("thresholds", {})
    for key, value in PUBLISHED_THRESHOLDS.items():
        actual = thresholds.get(key)
        if isinstance(value, float):
            if actual is None or abs(float(actual) - value) > 1e-9:
                problems.append(f"constant drift: thresholds.{key} = {actual!r}, published {value!r}")
        elif actual != value:
            problems.append(f"constant drift: thresholds.{key} = {actual!r}, published {value!r}")
    ok(f"thresholds checked ({len(PUBLISHED_THRESHOLDS)})")

    matrix = {k: v for k, v in policy.get("severity_matrix", {}).items() if isinstance(v, dict)}
    for ft, mapping in PUBLISHED_SEVERITY_MATRIX.items():
        if matrix.get(ft) != mapping:
            problems.append(f"severity_matrix[{ft}] = {matrix.get(ft)!r}, published {mapping!r}")
    ok("severity matrix")
    for sev, weight in PUBLISHED_SEVERITY_WEIGHTS.items():
        got = policy.get("severity_levels", {}).get(sev, {}).get("weight")
        if got != weight:
            problems.append(f"severity weight {sev} = {got!r}, published {weight!r}")
    ok("severity weights")

    grades = policy.get("grades", {})
    comp = grades.get("review_completeness", {})
    if comp.get("dimension_coverage_floor") != PUBLISHED_GRADES["dimension_coverage_floor"]:
        problems.append("grade drift: dimension_coverage_floor")
    if comp.get("overall_coverage_min") != PUBLISHED_GRADES["overall_coverage_min"]:
        problems.append("grade drift: overall_coverage_min")
    levels = grades.get("manuscript_verdict", {}).get("levels")
    if levels != PUBLISHED_GRADES["verdicts"]:
        problems.append(f"manuscript verdict levels {levels!r} != {PUBLISHED_GRADES['verdicts']!r}")
    ok("grade thresholds")

    core = policy.get("core_items", [])
    if len(core) != PUBLISHED_THRESHOLDS["core_item_count"]:
        problems.append(f"core item count {len(core)} != {PUBLISHED_THRESHOLDS['core_item_count']}")
    dims = policy.get("dimensions", [])
    if len(dims) != PUBLISHED_THRESHOLDS["dimension_count"]:
        problems.append(f"dimension count {len(dims)} != {PUBLISHED_THRESHOLDS['dimension_count']}")
    surfaces = policy.get("audit_surfaces", [])
    if len(surfaces) != PUBLISHED_THRESHOLDS["audit_surface_count"]:
        problems.append(f"audit surface count {len(surfaces)} != "
                        f"{PUBLISHED_THRESHOLDS['audit_surface_count']}")
    profiles = policy.get("design_profiles", [])
    if len(profiles) != PUBLISHED_THRESHOLDS["active_design_profiles"]:
        problems.append(f"design profile count {len(profiles)} != "
                        f"{PUBLISHED_THRESHOLDS['active_design_profiles']}")
    n_cp = sum(len(p.get("checkpoints", [])) for p in profiles)
    if n_cp != PUBLISHED_THRESHOLDS["active_design_checkpoints"]:
        problems.append(f"design checkpoint count {n_cp} != "
                        f"{PUBLISHED_THRESHOLDS['active_design_checkpoints']}")
    if len(policy.get("rules", [])) < PUBLISHED_THRESHOLDS["active_rules"]:
        problems.append(f"rule count {len(policy.get('rules', []))} < "
                        f"{PUBLISHED_THRESHOLDS['active_rules']}")
    if len(policy.get("judgement_levels", {})) != PUBLISHED_THRESHOLDS["active_judgement_levels"]:
        problems.append(f"judgement level count != {PUBLISHED_THRESHOLDS['active_judgement_levels']}")
    if len(policy.get("status_vocabulary", {})) != PUBLISHED_THRESHOLDS["active_statuses"]:
        problems.append(f"status vocabulary count != {PUBLISHED_THRESHOLDS['active_statuses']}")
    if len(policy.get("evidence_tiers", {})) != PUBLISHED_THRESHOLDS["active_evidence_tiers"]:
        problems.append("evidence tier count drift")
    ok("structure counts")

    # every judgement level must name an existing status in the status vocabulary
    for level, spec in policy.get("judgement_levels", {}).items():
        status = spec.get("status")
        if status not in policy.get("status_vocabulary", {}):
            problems.append(f"judgement {level} names unknown status {status!r}")
    ok("judgement -> status mapping")

    # criticality: published count and the published critical item list
    crit = sorted(i["item_id"] for i in core if i.get("criticality") == "critical")
    if crit != sorted(PUBLISHED_CRITICAL_ITEMS):
        problems.append(f"critical item list drift: {crit!r} != {sorted(PUBLISHED_CRITICAL_ITEMS)!r}")
    ok("criticality assignment")

    # every audit surface must be claimed by at least one core item (coverage of the 6 surfaces)
    claimed = {i.get("audit_surface") for i in core}
    for surface in surfaces:
        if surface.get("surface_id") not in claimed:
            problems.append(f"audit surface {surface.get('surface_id')!r} has no core checkpoint")
    ok("audit surface coverage by core checkpoints")

    # every dimension must own at least one core item
    dims_declared = {d.get("dimension_id") for d in dims}
    for dim_id in dims_declared:
        if not any(i.get("dimension") == dim_id for i in core):
            problems.append(f"dimension {dim_id!r} has no core checkpoint")
    ok("dimension coverage by core checkpoints")

    # applicability map must reference real item ids and real profiles
    profile_ids = {p["profile_id"] for p in profiles}
    item_ids = {i["item_id"] for i in core}
    for pid, spec in policy.get("domain_applicability", {}).get("profiles", {}).items():
        if pid not in profile_ids:
            problems.append(f"domain_applicability profile {pid!r} is not a design profile")
        for item_id in spec.get("not_applicable", []):
            if item_id not in item_ids:
                problems.append(f"domain_applicability {pid} references unknown item {item_id!r}")
    ok("domain applicability map")

    # numeric checks: ids, limit keys and bindings
    numeric = policy.get("numeric_audit", {})
    declared = list(numeric.get("checks", [])) + list(numeric.get("extra_arithmetic", []))
    if len(declared) != PUBLISHED_THRESHOLDS["active_numeric_checks"] + 3:
        problems.append(f"numeric check count {len(declared)} != "
                        f"{PUBLISHED_THRESHOLDS['active_numeric_checks'] + 3}")
    for spec in declared:
        key = spec.get("limit_key")
        if key != PUBLISHED_NUMERIC_LIMIT_KEYS.get(spec.get("check_id")):
            problems.append(f"numeric {spec.get('check_id')} limit_key {key!r} != "
                            f"{PUBLISHED_NUMERIC_LIMIT_KEYS.get(spec.get('check_id'))!r}")
        if spec.get("binds_to") not in item_ids:
            problems.append(f"numeric {spec.get('check_id')} binds to unknown item "
                            f"{spec.get('binds_to')!r}")
    ok("numeric check bindings")

    # every probe regex must compile
    bad = 0
    for item in core:
        for probe in item.get("positive_probes", []) + item.get("defect_probes", []):
            try:
                re.compile(probe["regex"])
            except re.error as exc:
                bad += 1
                problems.append(f"probe {probe.get('probe_id')} does not compile: {exc}")
    for profile in profiles:
        try:
            re.compile(profile["detect_regex"])
        except re.error as exc:
            bad += 1
            problems.append(f"detect_regex {profile['profile_id']} does not compile: {exc}")
        for cp in profile.get("checkpoints", []):
            for probe in cp.get("positive_probes", []) + cp.get("defect_probes", []):
                try:
                    re.compile(probe["regex"])
                except re.error as exc:
                    bad += 1
                    problems.append(f"probe {probe.get('probe_id')} does not compile: {exc}")
    if bad == 0:
        ok("all probe regexes compile")

    # SKILL.md frontmatter + published constants present as text
    try:
        skill_text = (root / "SKILL.md").read_text(encoding="utf-8")
    except Exception as exc:                          # noqa: BLE001
        problems.append(f"SKILL.md unreadable: {type(exc).__name__}")
        skill_text = ""
    if not skill_text.startswith("---"):
        problems.append("SKILL.md does not start with YAML frontmatter")
    fm = re.match(r"^---\n(.*?)\n---\n", skill_text, re.S)
    if not fm:
        problems.append("SKILL.md frontmatter block not found")
    else:
        for field in ("name:", "description:"):
            if field not in fm.group(1):
                problems.append(f"SKILL.md frontmatter missing {field}")
        if "methods-statistics-review-ledger" not in fm.group(1):
            problems.append("SKILL.md frontmatter name is not the skill name")
        ok("SKILL.md frontmatter")
    for token in ("severity_matrix[finding_type][criticality]", "met_tier_max", "pct_tolerance_pp",
                  "sample_size_ratio_floor", "unit_pair_rel_tolerance", "n_flow_abs_tolerance",
                  "single_source_of_constants", "not_checked", "pending_recheck"):
        if token not in skill_text:
            problems.append(f"SKILL.md does not publish the constant {token!r}")
    ok("SKILL.md publishes the constants")

    # scripts must not carry a refusal switch
    for rel in REQUIRED_SCRIPTS:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN_LEXICON:
            if token in text:
                problems.append(f"forbidden refusal token {token!r} in {rel}")
        if "return 0" not in text and "def main" in text:
            problems.append(f"{rel}: main() does not return 0 on the advisory path")
        if re.search(r"add_argument\([^)]*(strict|block|refuse)", text):
            problems.append(f"{rel}: defines a refusal-style switch")
    ok("scripts are advisory (no refusal switch)")

    # examples exist and are runnable inputs with a synthetic notice
    for rel in EXAMPLE_CASES:
        path = root / rel
        if not path.is_file():
            problems.append(f"missing example case: {rel}")
            continue
        try:
            case = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:                      # noqa: BLE001
            problems.append(f"{rel} is not valid JSON: {type(exc).__name__}")
            continue
        if case.get("case_id") != pathlib.Path(rel).parent.name:
            problems.append(f"{rel}: case_id {case.get('case_id')!r} != directory name")
        if "synthetic" not in json.dumps(case, ensure_ascii=False).lower() \
                and "自编" not in json.dumps(case, ensure_ascii=False):
            problems.append(f"{rel}: no synthetic-notice marker")
    ok("example cases")

    # illustrative outputs must be explicitly labelled
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in {".json", ".md", ".txt"} or not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except Exception:                             # noqa: BLE001
            continue
        if ('/Use' + 'rs/') in body or ('"abs' + '_path"') in body:
            problems.append(f"absolute home path or an absolute-path key leaked into "
                            f"{path.relative_to(root)}")
    ok("no home paths / abs_path keys")
    for path in sorted((root / "examples").rglob("*.json")):
        if "illustrative" in path.as_posix():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:                  # noqa: BLE001
                problems.append(f"illustrative {path.name} invalid JSON: {type(exc).__name__}")
                continue
            if "_illustrative_notice" not in json.dumps(payload, ensure_ascii=False):
                problems.append(f"illustrative output not labelled: {path.relative_to(root)}")
    ok("illustrative outputs labelled")

    # package hygiene: never a forbidden resource type in the shipped tree
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".jsonl", ".ndjson", ".sha256"}:
            problems.append(f"unsupported resource type: {path.relative_to(root)}")
        if path.is_file() and ("__pycache__" in path.parts or path.suffix.lower() == ".pyc"):
            problems.append(f"bytecode cache inside the package: {path.relative_to(root)}")
        if path.is_symlink():
            problems.append(f"symlink: {path.relative_to(root)}")
    ok("no forbidden resource types / symlinks")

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
                   "problems": [f"skill root not a directory: {root}"],
                   "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else
              f"FAIL skill root not a directory: {root}")
        return 0
    problems, checks = check(root)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    payload = {
        "verdict": "PASS" if not problems else "FAIL",
        "skill_root": str(root),
        "checks": len(checks),
        "problems": sorted(set(problems)),
        "elapsed_ms": elapsed_ms,
        "time_budget_ms": budget,
        "within_budget": elapsed_ms <= budget,
        "note_zh": ("PASS/FAIL 是安装诊断，绝不是拒答；FAIL 时仍按 SKILL.md 的规则跑账本与回读。"),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['verdict']} precheck: {len(checks)} checks, {len(payload['problems'])} problems, "
              f"{elapsed_ms} ms (budget {budget} ms)")
        for problem in payload["problems"]:
            print(f"  - {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
