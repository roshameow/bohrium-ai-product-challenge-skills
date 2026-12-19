#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this BEFORE the case loop, so a convention
mismatch is caught immediately instead of after burning case budget.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL is an **install diagnostic and never a refusal**: an engineer still runs
the ledger and the read-back by the SKILL.md rules. The check never writes inside
the package and never touches case material. The exit code is always 0.

Every number below mirrors a value published in `resources/argument-review-policy.json`
and in `SKILL.md`; a mismatch is "constant drift" — the failure mode this check
exists to catch.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

POLICY_SCHEMA = "argument-logic-review-policy/v1"
LEDGER_SCHEMA = "argument-logic-review-ledger/v1"
REQUIRED_RESOURCES = ["resources/argument-review-policy.json", "resources/argument-protocol.md",
                      "resources/defect-library.md", "resources/review-checklist.md",
                      "resources/report-template.json"]
REQUIRED_SCRIPTS = ["scripts/argument_ledger.py", "scripts/argument_audit.py",
                    "scripts/chain_extract.py", "scripts/evidence_check.py",
                    "scripts/severity_grade.py", "scripts/result_check.py",
                    "scripts/review_workbench.py", "scripts/self_test.py",
                    "scripts/resource_guard.py", "scripts/ab_harness.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
                 "MANIFEST.txt"]
EXAMPLE_CASES = ["examples/example-case/EX01/input.json",
                 "examples/example-case/EX02/input.json",
                 "examples/example-case/EX03/input.json"]

# ---- mirrors of the published constants (drift detection) --------------------
PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "quote_min_chars": 12,
    "quote_max_chars": 300,
    "full_text_min_chars": 1200,
    "met_tier_max": 2,
    "abstract_only_tier": 3,
    "metadata_only_tier": 4,
    "core_item_count": 27,
    "dimension_count": 5,
    "audit_surface_count": 6,
    "min_genre_checkpoints": 2,
    "active_judgement_levels": 8,
    "active_statuses": 5,
    "active_finding_types": 6,
    "active_severity_levels": 4,
    "active_evidence_tiers": 5,
    "active_rules": 18,
    "active_fallacy_types": 10,
    "active_genre_profiles": 10,
    "active_argument_checks": 14,
    "active_chain_node_types": 6,
    "alpha_default": 0.05,
    "p_tolerance": 0.0015,
    "pct_tolerance_pp": 0.55,
    "unit_pair_rel_tolerance": 0.10,
    "n_flow_abs_tolerance": 0.0,
    "ci_log_center_tolerance": 0.02,
    "claim_token_overlap_min": 0.34,
    "circular_overlap_min": 0.55,
    "quantifier_hit_min": 1,
    "universal_citation_count_min": 2,
    "scope_narrow_sample_max": 120,
    "section_coverage_min": 0.60,
    "dimension_coverage_floor": 0.50,
    "overall_coverage_min": 0.50,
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
    "not_checked": {"critical": "none", "standard": "none"},
    "not_applicable": {"critical": "none", "standard": "none"},
    "none": {"critical": "none", "standard": "none"},
}
PUBLISHED_SEVERITY_WEIGHTS = {"S1": 8, "S2": 4, "S3": 2, "S4": 1, "none": 0}
PUBLISHED_GRADES = {"dimension_coverage_floor": 0.50, "overall_coverage_min": 0.50,
                    "verdicts": ["no_findings", "minor_revision", "major_revision",
                                 "unsound", "insufficient_evidence"]}
PUBLISHED_AB_WEIGHTS = {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                        "reliability": 10, "ecosystem": 10}
PUBLISHED_SUBWEIGHTS = {
    "effectiveness_subweights": {"task_completion": 15, "correctness": 15,
                                 "completeness": 5, "verifiability": 5},
    "usage_gain_subweights": {"quality_gain": 15, "efficiency_gain": 5,
                              "gain_verifiability": 5},
    "innovation_subweights": {"new_capability": 5, "method_improvement": 5,
                              "innovation_evidence": 5},
    "reliability_subweights": {"call_usability": 3, "stability": 4, "exception_handling": 3},
    "ecosystem_subweights": {"docs": 3, "reusability": 4, "sharing": 3},
}
PUBLISHED_CRITICAL_ITEMS = ["Z1.1", "Z1.2", "Z1.3", "Z1.5", "Z2.1", "Z2.2", "Z2.3", "Z2.5",
                            "Z3.1", "Z3.2", "Z3.3", "Z3.6", "Z4.1", "Z4.2", "Z4.3"]
PUBLISHED_DETERMINISTIC_LIMITS = {
    "L01": "pct_tolerance_pp", "L02": "direction_conflict_flag", "L03": "n_flow_abs_tolerance",
    "L04": "quantifier_hit_min", "L05": "causal_from_observational_flag",
    "L06": "citation_unresolved_flag", "L07": "p_tolerance", "L08": "promise_delivery_gap_abs",
    "L09": "equivocation_pairs_min", "L10": "unit_pair_rel_tolerance", "L11": "pct_tolerance_pp",
    "L12": "n_flow_abs_tolerance", "L13": "table_reference_missing_cap",
    "L14": "claim_token_overlap_min",
}
FORBIDDEN_LEXICON = ["--str" + "ict", "fail" + "-closed", "sys." + "exit(1)",
                    "System" + "Exit(1)"]
SKILL_TOKENS = ["severity_matrix[finding_type][criticality]", "met_tier_max",
                "quote_min_chars", "quantifier_hit_min", "pct_tolerance_pp",
                "unit_pair_rel_tolerance", "n_flow_abs_tolerance", "claim_token_overlap_min",
                "single_source_of_constants", "not_checked", "pending_recheck",
                "argument_audit.py", "chain_extract.py"]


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
        policy = json.loads((root / "resources" / "argument-review-policy.json")
                            .read_text(encoding="utf-8"))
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
    for dim, weight in PUBLISHED_AB_WEIGHTS.items():
        got = thresholds.get("ab_dimension_weights", {}).get(dim)
        if got != weight:
            problems.append(f"ab weight {dim} = {got!r}, published {weight!r}")
    for key, sub in PUBLISHED_SUBWEIGHTS.items():
        if thresholds.get(key) != sub:
            problems.append(f"subweight drift: {key} = {thresholds.get(key)!r}, published {sub!r}")
    ok("published statement weights (A/B)")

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
    profiles = policy.get("genre_profiles", [])
    if len(profiles) != PUBLISHED_THRESHOLDS["active_genre_profiles"]:
        problems.append(f"genre profile count {len(profiles)} != "
                        f"{PUBLISHED_THRESHOLDS['active_genre_profiles']}")
    n_cp = sum(len(p.get("checkpoints", [])) for p in profiles)
    if min((len(p.get("checkpoints", [])) for p in profiles), default=0) < \
            PUBLISHED_THRESHOLDS["min_genre_checkpoints"]:
        problems.append("a genre profile has fewer than min_genre_checkpoints checkpoints")
    if n_cp < len(profiles) * PUBLISHED_THRESHOLDS["min_genre_checkpoints"]:
        problems.append(f"genre checkpoint count {n_cp} too low for {len(profiles)} profiles")
    if len(policy.get("rules", [])) < PUBLISHED_THRESHOLDS["active_rules"]:
        problems.append(f"rule count {len(policy.get('rules', []))} < "
                        f"{PUBLISHED_THRESHOLDS['active_rules']}")
    if len(policy.get("fallacy_types", [])) != PUBLISHED_THRESHOLDS["active_fallacy_types"]:
        problems.append("fallacy vocabulary size drift")
    if len(policy.get("judgement_levels", {})) != PUBLISHED_THRESHOLDS["active_judgement_levels"]:
        problems.append(f"judgement level count != {PUBLISHED_THRESHOLDS['active_judgement_levels']}")
    if len(policy.get("status_vocabulary", {})) != PUBLISHED_THRESHOLDS["active_statuses"]:
        problems.append(f"status vocabulary count != {PUBLISHED_THRESHOLDS['active_statuses']}")
    if len(policy.get("evidence_tiers", {})) != PUBLISHED_THRESHOLDS["active_evidence_tiers"]:
        problems.append("evidence tier count drift")
    if len(policy.get("chain", {}).get("node_types", [])) != \
            PUBLISHED_THRESHOLDS["active_chain_node_types"]:
        problems.append("chain node type count drift")
    ok("structure counts")

    for level, spec in policy.get("judgement_levels", {}).items():
        status = spec.get("status")
        if status not in policy.get("status_vocabulary", {}):
            problems.append(f"judgement {level} names unknown status {status!r}")
    ok("judgement -> status mapping")

    crit = sorted(i["item_id"] for i in core if i.get("criticality") == "critical")
    if crit != sorted(PUBLISHED_CRITICAL_ITEMS):
        problems.append(f"critical item list drift: {crit!r} != {sorted(PUBLISHED_CRITICAL_ITEMS)!r}")
    ok("criticality assignment")

    claimed = {i.get("audit_surface") for i in core}
    for surface in surfaces:
        if surface.get("surface_id") not in claimed:
            problems.append(f"audit surface {surface.get('surface_id')!r} has no core checkpoint")
    ok("audit surface coverage by core checkpoints")
    for dim in dims:
        if not any(i.get("dimension") == dim.get("dimension_id") for i in core):
            problems.append(f"dimension {dim.get('dimension_id')!r} has no core checkpoint")
    ok("dimension coverage by core checkpoints")

    profile_ids = {p["profile_id"] for p in profiles}
    item_ids = {i["item_id"] for i in core}
    cp_ids = {c["checkpoint_id"] for p in profiles for c in p.get("checkpoints", [])}
    for pid, spec in policy.get("genre_applicability", {}).get("profiles", {}).items():
        if pid not in profile_ids:
            problems.append(f"genre_applicability profile {pid!r} is not a genre profile")
        for item_id in spec.get("not_applicable", []):
            if item_id not in item_ids:
                problems.append(f"genre_applicability {pid} references unknown item {item_id!r}")
            cover = (policy.get("genre_applicability", {}).get("covered_by", {})
                     .get(pid, {}).get(item_id))
            if not cover:
                problems.append(f"genre_applicability {pid}.{item_id} does not say who covers it")
            for c in cover or []:
                if c not in cp_ids:
                    problems.append(f"genre_applicability {pid}.{item_id} covered by unknown {c!r}")
    ok("genre applicability map")

    declared = policy.get("argument_audit", {}).get("checks", [])
    if len(declared) != PUBLISHED_THRESHOLDS["active_argument_checks"]:
        problems.append(f"deterministic check count {len(declared)} != "
                        f"{PUBLISHED_THRESHOLDS['active_argument_checks']}")
    for spec in declared:
        key = spec.get("limit_key")
        if key != PUBLISHED_DETERMINISTIC_LIMITS.get(spec.get("check_id")):
            problems.append(f"deterministic {spec.get('check_id')} limit_key {key!r} != "
                            f"{PUBLISHED_DETERMINISTIC_LIMITS.get(spec.get('check_id'))!r}")
        if spec.get("binds_to") not in item_ids:
            problems.append(f"deterministic {spec.get('check_id')} binds to unknown item "
                            f"{spec.get('binds_to')!r}")
        if spec.get("finding_type") not in policy.get("finding_types", {}):
            problems.append(f"deterministic {spec.get('check_id')} has unknown finding_type")
    ok("deterministic check bindings")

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
    for node in policy.get("chain", {}).get("node_types", []):
        for cue in node.get("cues", []):
            try:
                re.compile(cue)
            except re.error as exc:
                bad += 1
                problems.append(f"chain cue {node.get('node_id')} does not compile: {exc}")
    for voice in policy.get("voice_guard", {}).get("voices", []):
        for cue in voice.get("cues", []):
            try:
                re.compile(cue)
            except re.error as exc:
                bad += 1
                problems.append(f"voice cue {voice.get('voice_id')} does not compile: {exc}")
    for lex in policy.get("argument_lexicons", {}).values():
        for key in ("regex_zh", "regex_en"):
            if key in lex:
                try:
                    re.compile(lex[key])
                except re.error as exc:
                    bad += 1
                    problems.append(f"lexicon regex does not compile: {exc}")
    if bad == 0:
        ok("all probe/lexicon regexes compile")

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
        if "argument-logic-review-ledger" not in fm.group(1):
            problems.append("SKILL.md frontmatter name is not the skill name")
        ok("SKILL.md frontmatter")
    for token in SKILL_TOKENS:
        if token not in skill_text:
            problems.append(f"SKILL.md does not publish the constant {token!r}")
    ok("SKILL.md publishes the constants")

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
    ok("runtime scripts are advisory (no refusal switch)")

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
        blob = json.dumps(case, ensure_ascii=False).lower()
        if "synthetic" not in blob and "自编" not in blob:
            problems.append(f"{rel}: no synthetic-notice marker")
    ok("example cases")

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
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
    here = pathlib.Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Fast install self-check (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(here))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    started = time.perf_counter()
    root = pathlib.Path(args.skill_root)
    if not root.is_dir():
        print(json.dumps({"verdict": "FAIL", "note_zh": f"skill root not found: {root}",
                          "problems": [f"skill root not found: {root}"]}, ensure_ascii=False))
        return 0
    try:
        problems, checks = check(root)
    except Exception as exc:                          # noqa: BLE001
        problems, checks = [f"harness error {type(exc).__name__}: {exc}"], []
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    if elapsed_ms > PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]:
        problems.append(f"precheck took {elapsed_ms} ms > precheck_time_budget_ms="
                        f"{PUBLISHED_THRESHOLDS['precheck_time_budget_ms']}")
    verdict = "PASS" if not problems else "FAIL"
    payload = {"verdict": verdict, "root": str(root), "checks": len(checks),
               "elapsed_ms": elapsed_ms, "schema": POLICY_SCHEMA, "ledger_schema": LEDGER_SCHEMA,
               "problems": sorted(set(problems)),
               "note_zh": ("PASS/FAIL 是安装诊断，绝不是拒答：无论结果如何都按 SKILL.md 继续运行；"
                           "本检查恒 exit 0，也不改动包内任何文件。")}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"precheck: {verdict}  checks={len(checks)}  {elapsed_ms} ms  ({root})")
        for p in payload["problems"]:
            print(f"  - {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
