#!/usr/bin/env python3
"""Fast install self-check (< 1 s).  Run this BEFORE the case loop so a convention
mismatch is found immediately instead of after burning case budget.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

PASS/FAIL is an **install diagnostic and never a refusal**: an engineer still runs the
ledger and the read-back by the SKILL.md rules.  The check never writes inside the
package and never touches case material.  The exit code is always 0.

Every number below mirrors a value published in `resources/comparison-policy.json` and
in `SKILL.md`; a mismatch is "constant drift" - the failure mode this check exists to
catch.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time

POLICY_SCHEMA = "cross-document-comparison-policy/v1"
LEDGER_SCHEMA = "cross-document-comparison-ledger/v1"
REQUIRED_RESOURCES = ["resources/comparison-policy.json", "resources/comparison-protocol.md",
                      "resources/field-dictionary.md", "resources/conflict-library.md"]
REQUIRED_SCRIPTS = ["scripts/comparison_ledger.py", "scripts/evidence_check.py",
                    "scripts/numeric_compare.py", "scripts/comparability_audit.py",
                    "scripts/conflict_audit.py", "scripts/severity_grade.py",
                    "scripts/result_check.py", "scripts/comparison_workbench.py",
                    "scripts/self_test.py", "scripts/resource_guard.py",
                    "scripts/ab_harness.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md",
                 "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASES = ["examples/example-case/EX01/input.json",
                 "examples/example-case/EX02/input.json",
                 "examples/example-case/EX03/input.json"]

PUBLISHED_THRESHOLDS = {
    "precheck_time_budget_ms": 1000,
    "quote_min_chars": 24,
    "quote_max_chars": 300,
    "quote_context_chars": 120,
    "met_tier_max": 2,
    "abstract_only_tier": 3,
    "metadata_only_tier": 4,
    "full_text_min_chars": 1200,
    "paragraph_max_chars": 4000,
    "unit_pair_rel_tolerance": 0.10,
    "budget_ratio_tolerance": 0.25,
    "numeric_rel_tolerance": 0.02,
    "pct_tolerance_pp": 0.55,
    "rate_rel_tolerance": 0.05,
    "direction_sign_tolerance": 0.000000001,
    "pooled_range_tolerance": 0.0,
    "ln2": 0.6931471805599453,
    "min_members_for_agreement": 2,
    "consistent_rel_spread": 0.25,
    "partially_consistent_rel_spread": 0.60,
    "min_members_for_pooling": 2,
    "dimension_coverage_floor": 0.50,
    "overall_coverage_min": 0.50,
    "sample_recheck_cells": 3,
    "append_new_document_probe": 1,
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
    "field_group_count": 7,
    "field_count": 24,
    "axis_count": 6,
    "dimension_count": 4,
    "focus_question_count": 4,
    "core_checkpoint_count": 24,
    "critical_checkpoint_count": 17,
    "numeric_check_count": 12,
    "attribution_count": 6,
    "rule_count": 18,
    "severity_level_count": 4,
    "evidence_tier_count": 5,
    "value_status_count": 5,
    "anchor_status_count": 5,
    "comparability_verdict_count": 4,
    "pooling_verdict_count": 4,
    "agreement_verdict_count": 4,
    "result_status_count": 5,
    "run_status_count": 4,
    "finding_type_count": 15,
    "judgement_count": 15,
    "descriptive_field_count": 17,
    "doc_scope_field_count": 13,
    "derived_field_count": 1,
}
PUBLISHED_SEVERITY_MATRIX = {
    "wrong_cell_value": {"critical": "S1", "standard": "S2"},
    "misattribution": {"critical": "S1", "standard": "S2"},
    "unit_mismatch": {"critical": "S1", "standard": "S2"},
    "metric_mismatch": {"critical": "S1", "standard": "S2"},
    "unsupported_pooling": {"critical": "S1", "standard": "S2"},
    "direction_error": {"critical": "S2", "standard": "S3"},
    "unattributed_conflict": {"critical": "S2", "standard": "S3"},
    "unsupported_synthesis": {"critical": "S2", "standard": "S3"},
    "missing_field": {"critical": "S3", "standard": "S3"},
    "insufficient_evidence": {"critical": "S2", "standard": "S3"},
    "advisory": {"critical": "S4", "standard": "S4"},
    "pending_recheck": {"critical": "S2", "standard": "S3"},
    "checked_pass": {"critical": "none", "standard": "none"},
    "not_applicable": {"critical": "none", "standard": "none"},
    "not_checked": {"critical": "none", "standard": "none"},
}
PUBLISHED_SEVERITY_WEIGHTS = {"S1": 8, "S2": 4, "S3": 2, "S4": 1}
PUBLISHED_JUDGEMENTS = {
    "checked_pass": "passed",
    "wrong_cell_value": "problems",
    "misattribution": "problems",
    "unit_mismatch": "problems",
    "metric_mismatch": "problems",
    "unsupported_pooling": "problems",
    "direction_error": "problems",
    "unattributed_conflict": "problems",
    "unsupported_synthesis": "problems",
    "missing_field": "problems",
    "insufficient_evidence": "problems",
    "advisory": "problems",
    "pending_recheck": "pending_recheck",
    "not_checked": "not_checked",
    "not_applicable": "not_applicable",
}
PUBLISHED_CRITICAL_CHECKPOINTS = [
    "C1.1", "C1.3", "C1.4", "C1.5", "C1.6", "C2.1", "C2.2", "C2.3", "C2.5", "C3.1",
    "C3.2", "C3.3", "C3.6", "C4.1", "C4.2", "C4.3", "C4.6",
]
PUBLISHED_NUMERIC_LIMIT_KEYS = {
    "M01": "unit_pair_rel_tolerance", "M02": "numeric_rel_tolerance",
    "M03": "pct_tolerance_pp", "M04": "rate_rel_tolerance",
    "M05": "direction_sign_tolerance", "M06": "pooled_range_tolerance",
    "M07": "numeric_rel_tolerance", "M08": "numeric_rel_tolerance",
    "M09": "numeric_rel_tolerance", "M10": "budget_ratio_tolerance",
    "M11": "min_members_for_pooling", "M12": "min_members_for_agreement",
}
PUBLISHED_AB_WEIGHTS = {"effectiveness": 40, "usage_gain": 25, "innovation": 15,
                        "reliability": 10, "ecosystem": 10}
PUBLISHED_SUBWEIGHTS = {
    "effectiveness_subweights": {"task_completion": 15, "correctness": 15,
                                 "completeness": 5, "verifiability": 5},
    "usage_gain_subweights": {"quality_gain": 15, "efficiency_gain": 5,
                              "gain_verifiability": 5},
    "innovation_subweights": {"new_capability": 5, "method_improvement": 5,
                              "innovation_evidence": 5},
    "reliability_subweights": {"call_usability": 3, "stability": 4,
                               "exception_handling": 3},
    "ecosystem_subweights": {"docs": 3, "reusability": 4, "sharing": 3},
}
AXIS_IDS = ["task", "metric", "units", "material", "pollutant", "budget"]
FOCUS_IDS = ["F1", "F2", "F3", "F4"]
VALUE_STATUS = ["reported", "derived", "not_reported", "unreadable", "not_applicable"]
ANCHOR_STATUS = ["verified", "misplaced", "misattributed", "not_found", "unverifiable"]
COMPARABILITY_VERDICTS = ["comparable", "comparable_subset", "not_comparable", "undetermined"]
POOLING_VERDICTS = ["poolable", "subset_only", "must_not_pool", "not_attempted"]
AGREEMENT_VERDICTS = ["consistent", "partially_consistent", "conflicting", "insufficient_evidence"]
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
        policy = json.loads((root / "resources" / "comparison-policy.json").read_text(encoding="utf-8"))
    except Exception as exc:                                   # noqa: BLE001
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
        if isinstance(value, float) and not isinstance(value, bool):
            if actual is None or abs(float(actual) - value) > 1e-9:
                problems.append(f"constant drift: thresholds.{key} = {actual!r}, published {value!r}")
        elif actual != value:
            problems.append(f"constant drift: thresholds.{key} = {actual!r}, published {value!r}")
    ok(f"thresholds checked ({len(PUBLISHED_THRESHOLDS)})")

    matrix = {k: v for k, v in policy.get("severity_matrix", {}).items() if isinstance(v, dict)}
    for finding_type, mapping in PUBLISHED_SEVERITY_MATRIX.items():
        if matrix.get(finding_type) != mapping:
            problems.append(f"severity_matrix[{finding_type}] = {matrix.get(finding_type)!r}, "
                            f"published {mapping!r}")
    ok("severity matrix")
    for level, weight in PUBLISHED_SEVERITY_WEIGHTS.items():
        got = policy.get("severity_levels", {}).get(level, {}).get("weight")
        if got != weight:
            problems.append(f"severity weight {level} = {got!r}, published {weight!r}")
    ok("severity weights")
    if policy.get("judgement_status") != PUBLISHED_JUDGEMENTS:
        problems.append("judgement -> status map drift")
    else:
        ok("judgement -> status map")

    fields = policy.get("fields", [])
    groups = policy.get("field_groups", [])
    axes = policy.get("comparability_axes", [])
    checkpoints = policy.get("core_checkpoints", [])
    numeric = policy.get("numeric_checks", [])
    if len(fields) != PUBLISHED_THRESHOLDS["field_count"]:
        problems.append(f"field count {len(fields)} != {PUBLISHED_THRESHOLDS['field_count']}")
    if len(groups) != PUBLISHED_THRESHOLDS["field_group_count"]:
        problems.append(f"field group count {len(groups)} != "
                        f"{PUBLISHED_THRESHOLDS['field_group_count']}")
    if [a.get("axis_id") for a in axes] != AXIS_IDS:
        problems.append(f"comparability axes {[a.get('axis_id') for a in axes]} != {AXIS_IDS}")
    if [q.get("focus_id") for q in policy.get("focus_questions", [])] != FOCUS_IDS:
        problems.append("focus question ids drift")
    if len(checkpoints) != PUBLISHED_THRESHOLDS["core_checkpoint_count"]:
        problems.append(f"core checkpoint count {len(checkpoints)} != "
                        f"{PUBLISHED_THRESHOLDS['core_checkpoint_count']}")
    if len(numeric) != PUBLISHED_THRESHOLDS["numeric_check_count"]:
        problems.append(f"numeric check count {len(numeric)} != "
                        f"{PUBLISHED_THRESHOLDS['numeric_check_count']}")
    if len(policy.get("rules", [])) != PUBLISHED_THRESHOLDS["rule_count"]:
        problems.append("rule count drift")
    if len(policy.get("run_status", {})) != PUBLISHED_THRESHOLDS["run_status_count"]:
        problems.append("run status vocabulary drift")
    for key, published_len in (("evidence_tiers", "evidence_tier_count"),
                               ("value_status", "value_status_count"),
                               ("anchor_status", "anchor_status_count"),
                               ("comparability_verdict", "comparability_verdict_count"),
                               ("pooling_verdict", "pooling_verdict_count"),
                               ("agreement_verdict", "agreement_verdict_count"),
                               ("result_status", "result_status_count"),
                               ("finding_types", "finding_type_count")):
        if len(policy.get(key, {})) != PUBLISHED_THRESHOLDS[published_len]:
            problems.append(f"{key} count {len(policy.get(key, {}))} != "
                            f"{PUBLISHED_THRESHOLDS[published_len]}")
    ok("structure counts")
    if sorted(policy.get("value_status", {})) != sorted(VALUE_STATUS):
        problems.append(f"value status vocabulary drift: {sorted(policy.get('value_status', {}))}")
    if sorted(policy.get("anchor_status", {})) != sorted(ANCHOR_STATUS):
        problems.append("anchor status vocabulary drift")
    if sorted(policy.get("comparability_verdict", {})) != sorted(COMPARABILITY_VERDICTS):
        problems.append("comparability verdict vocabulary drift")
    if sorted(policy.get("pooling_verdict", {})) != sorted(POOLING_VERDICTS):
        problems.append("pooling verdict vocabulary drift")
    if sorted(policy.get("agreement_verdict", {})) != sorted(AGREEMENT_VERDICTS):
        problems.append("agreement verdict vocabulary drift")
    ok("verdict vocabularies")

    critical = sorted(c["checkpoint_id"] for c in checkpoints if c.get("criticality") == "critical")
    if critical != PUBLISHED_CRITICAL_CHECKPOINTS:
        problems.append(f"critical checkpoint list drift: {critical!r}")
    else:
        ok("criticality assignment")
    for group in groups:
        if not any(f["group"] == group["group_id"] for f in fields):
            problems.append(f"field group {group['group_id']!r} owns no field")
    for checkpoint in checkpoints:
        if checkpoint.get("dimension") not in {d["dimension_id"] for d in policy["dimensions"]}:
            problems.append(f"checkpoint {checkpoint['checkpoint_id']} names an unknown dimension")
        if checkpoint.get("focus") not in FOCUS_IDS:
            problems.append(f"checkpoint {checkpoint['checkpoint_id']} names an unknown focus")
    ok("group and checkpoint bindings")

    field_ids = {f["field_id"] for f in fields}
    for axis in axes:
        for field_id in axis.get("fields", []):
            if field_id not in field_ids:
                problems.append(f"axis {axis['axis_id']} references unknown field {field_id!r}")
    for spec in numeric:
        key = spec.get("limit_key")
        if key != PUBLISHED_NUMERIC_LIMIT_KEYS.get(spec.get("check_id")):
            problems.append(f"numeric {spec.get('check_id')} limit_key {key!r} != "
                            f"{PUBLISHED_NUMERIC_LIMIT_KEYS.get(spec.get('check_id'))!r}")
        if spec.get("binds_to") not in {c["checkpoint_id"] for c in checkpoints}:
            problems.append(f"numeric {spec.get('check_id')} binds to unknown checkpoint")
        if key not in thresholds:
            problems.append(f"numeric {spec.get('check_id')} limit_key {key!r} is not a published threshold")
    ok("numeric check bindings")

    bad = 0
    for field in fields:
        probe = field.get("probe", "")
        if probe.startswith("<") and probe.endswith(">"):
            continue
        try:
            re.compile(probe)
        except re.error as exc:
            bad += 1
            problems.append(f"field probe {field['field_id']} does not compile: {exc}")
    for metric in policy.get("identity_tables", {}).get("metric", []):
        for token in (metric.get("value_probe", ""), *metric.get("patterns", [])):
            try:
                re.compile(token)
            except re.error as exc:
                bad += 1
                problems.append(f"metric probe {metric.get('metric_id')} does not compile: {exc}")
    if bad == 0:
        ok("all probe regexes compile")

    descriptive = [f for f in fields if f.get("met_tier_max") == 3]
    if len(descriptive) != PUBLISHED_THRESHOLDS["descriptive_field_count"]:
        problems.append(f"descriptive tier field count {len(descriptive)} != "
                        f"{PUBLISHED_THRESHOLDS['descriptive_field_count']}")
    doc_scope = [f for f in fields if f.get("scope") == "document"]
    if len(doc_scope) != PUBLISHED_THRESHOLDS["doc_scope_field_count"]:
        problems.append(f"document-scope field count {len(doc_scope)} != "
                        f"{PUBLISHED_THRESHOLDS['doc_scope_field_count']}")
    if len(policy.get("derived_fields", {})) != PUBLISHED_THRESHOLDS["derived_field_count"]:
        problems.append("derived field count drift")
    ok("tier caps and derived fields")

    try:
        skill_text = (root / "SKILL.md").read_text(encoding="utf-8")
    except Exception as exc:                                   # noqa: BLE001
        problems.append(f"SKILL.md unreadable: {type(exc).__name__}")
        skill_text = ""
    if not skill_text.startswith("---"):
        problems.append("SKILL.md does not start with YAML frontmatter")
    frontmatter = re.match(r"^---\n(.*?)\n---\n", skill_text, re.S)
    if not frontmatter:
        problems.append("SKILL.md frontmatter block not found")
    else:
        for token in ("name:", "description:"):
            if token not in frontmatter.group(1):
                problems.append(f"SKILL.md frontmatter missing {token}")
        if "cross-document-comparison-matrix" not in frontmatter.group(1):
            problems.append("SKILL.md frontmatter name is not the skill name")
        ok("SKILL.md frontmatter")
    for token in ("severity_matrix[finding_type][criticality]", "met_tier_max", "quote_min_chars",
                  "unit_pair_rel_tolerance", "pct_tolerance_pp", "consistent_rel_spread",
                  "must_not_pool", "subset_only", "paragraph_id", "source_document_id",
                  "single_source_of_constants", "not_checked", "pending_recheck",
                  "budget_ratio_tolerance", "min_members_for_pooling"):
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
    ok("scripts are advisory (no refusal switch)")

    for rel in EXAMPLE_CASES:
        path = root / rel
        if not path.is_file():
            problems.append(f"missing example case: {rel}")
            continue
        try:
            case = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:                               # noqa: BLE001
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
        if path.suffix.lower() in {".jsonl", ".ndjson", ".sha256"}:
            problems.append(f"unsupported resource type: {path.relative_to(root)}")
        if "__pycache__" in path.parts or path.suffix.lower() == ".pyc":
            problems.append(f"bytecode cache inside the package: {path.relative_to(root)}")
        if path.is_symlink():
            problems.append(f"symlink: {path.relative_to(root)}")
        if path.suffix.lower() in {".json", ".md", ".txt", ".py"}:
            try:
                body = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                problems.append(f"not UTF-8 text: {path.relative_to(root)}")
                continue
            if ("/Use" + "rs/") in body or ('"abs' + '_path"') in body:
                problems.append(f"absolute home path or an absolute-path key leaked into "
                                f"{path.relative_to(root)}")
    ok("package hygiene")
    for path in sorted((root / "examples").rglob("*.json")):
        if "illustrative" in path.as_posix():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:                           # noqa: BLE001
                problems.append(f"illustrative {path.name} invalid JSON: {type(exc).__name__}")
                continue
            if "_illustrative_notice" not in json.dumps(payload, ensure_ascii=False):
                problems.append(f"illustrative output not labelled: {path.relative_to(root)}")
    ok("illustrative outputs labelled")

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
        "note_zh": "PASS/FAIL 是安装诊断，绝不是拒答；FAIL 时仍按 SKILL.md 的规则跑账本与回读。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['verdict']} precheck: {len(checks)} checks, "
              f"{len(payload['problems'])} problems, {elapsed_ms} ms (budget {budget} ms)")
        for problem in payload["problems"]:
            print(f"  - {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
