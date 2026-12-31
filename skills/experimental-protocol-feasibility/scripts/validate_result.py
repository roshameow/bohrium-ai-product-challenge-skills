#!/usr/bin/env python3
"""Validate the generic feasibility-review contract and evidence linkage."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

OUTER_FIELDS = {"case_id", "result", "evidence", "status", "uncertainties"}
STATUSES = {"success", "partial", "cannot_determine", "failed"}
DECISIONS = {"feasible", "conditionally_feasible", "infeasible", "indeterminate"}
SEVEN_KEYS = {
    "hypothesis_and_variables",
    "controls_and_readouts",
    "equipment_materials_and_samples",
    "time_booking_labor_and_cost",
    "parameter_ranges_and_domains",
    "risks_exceptions_and_fallbacks",
    "ethics_and_safety",
}


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc


def json_schema_required(contract: Any) -> set[str]:
    if not isinstance(contract, dict):
        return set()
    required = contract.get("required")
    if isinstance(required, list) and all(isinstance(x, str) for x in required):
        return set(required)
    for key in ("schema", "json_schema", "result_schema"):
        found = json_schema_required(contract.get(key))
        if found:
            return found
    return set()


def find_output_contract(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    for key in ("output_contract", "outputContract", "expected_output", "output_schema"):
        if key in case:
            return case[key]
    for key in ("task", "metadata", "contract"):
        if key in case:
            found = find_output_contract(case[key])
            if found is not None:
                return found
    return None


def rubric_labels(case: Any) -> dict[str, str]:
    labels: dict[str, str] = {}
    if not isinstance(case, dict):
        return labels
    for key in ("public_rubrics", "rubrics"):
        rows = case.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            rubric_id = row.get("rubric_id", row.get("id"))
            label = row.get("label", row.get("severity"))
            if isinstance(rubric_id, str) and isinstance(label, str):
                labels[rubric_id] = label.lower()
    return labels


def iter_plan_check_states(plan: dict[str, Any]) -> Iterable[tuple[str, Any]]:
    matrix = plan.get("rubric_matrix")
    if isinstance(matrix, list):
        for row in matrix:
            if isinstance(row, dict) and isinstance(row.get("rubric_id"), str):
                yield row["rubric_id"], row.get("state")
    areas = plan.get("seven_area_review")
    if isinstance(areas, dict):
        for rows in areas.values():
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get("check_id"), str):
                        yield row["check_id"], row.get("state")


def resolve_plan_ref(ref: Any, assessments: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any] | None:
    if isinstance(ref, dict):
        plan_id, version = ref.get("plan_id"), ref.get("version")
        if plan_id is not None and version is not None:
            return assessments.get((str(plan_id), str(version)))
        return None
    if isinstance(ref, str) and "/" in ref:
        plan_id, version = ref.strip().rsplit('/', 1)
        version = version.split(' with ',1)[0].strip()
        return assessments.get((plan_id, version))
    return None


def iter_evidence_references(value: Any, path: str = "$") -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key == "evidence_id" and isinstance(child, str):
                yield child_path, child
            elif key.endswith("evidence_ids") and isinstance(child, list):
                for index, item in enumerate(child):
                    if isinstance(item, str):
                        yield f"{child_path}[{index}]", item
            yield from iter_evidence_references(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_evidence_references(child, f"{path}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--case", type=Path)
    args = parser.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    try:
        data = load_json(args.result)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if not isinstance(data, dict):
        print("ERROR: result root must be an object", file=sys.stderr)
        return 2

    case = None
    if args.case:
        try:
            case = load_json(args.case)
        except ValueError as exc:
            warnings.append(str(exc))
    labels = rubric_labels(case)
    assessments_by_key: dict[tuple[str, str], dict[str, Any]] = {}

    missing_outer = OUTER_FIELDS - set(data)
    if missing_outer:
        errors.append(f"missing outer fields: {sorted(missing_outer)}")

    if not isinstance(data.get("case_id"), (str, int)) or data.get("case_id") == "":
        errors.append("case_id must be a non-empty string or integer")
    if not isinstance(data.get("result"), dict):
        errors.append("result must be an object")
    if data.get("status") not in STATUSES:
        errors.append(f"status must be one of {sorted(STATUSES)}")
    if not isinstance(data.get("uncertainties"), list):
        errors.append("uncertainties must be an array")

    evidence = data.get("evidence")
    evidence_ids: set[str] = set()
    if not isinstance(evidence, list):
        errors.append("evidence must be an array")
    else:
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                errors.append(f"evidence[{index}] must be an object")
                continue
            evidence_id = item.get("evidence_id")
            if not isinstance(evidence_id, str) or not evidence_id:
                errors.append(f"evidence[{index}] needs a non-empty evidence_id")
            elif evidence_id in evidence_ids:
                errors.append(f"duplicate evidence_id: {evidence_id}")
            else:
                evidence_ids.add(evidence_id)
            if not item.get("locator"):
                warnings.append(f"evidence[{index}] lacks an exact locator")
            if not item.get("quote_or_value"):
                warnings.append(f"evidence[{index}] lacks quote_or_value")

    result = data.get("result")
    if isinstance(result, dict):
        assessments = result.get("plan_assessments")
        if assessments is None:
            warnings.append("result.plan_assessments is absent")
        elif not isinstance(assessments, list) or not assessments:
            errors.append("result.plan_assessments must be a non-empty array when present")
        else:
            seen_plans: set[tuple[Any, Any]] = set()
            for index, plan in enumerate(assessments):
                prefix = f"result.plan_assessments[{index}]"
                if not isinstance(plan, dict):
                    errors.append(f"{prefix} must be an object")
                    continue
                key = (plan.get("plan_id"), plan.get("version"))
                if not key[0] or not key[1]:
                    errors.append(f"{prefix} needs plan_id and version")
                elif key in seen_plans:
                    errors.append(f"duplicate plan/version: {key}")
                else:
                    seen_plans.add(key)
                decision = plan.get("decision")
                if decision not in DECISIONS:
                    errors.append(f"{prefix}.decision must be one of {sorted(DECISIONS)}")
                failures = plan.get("hard_failures", [])
                unresolved = plan.get("unresolved_hard_checks", [])
                if not isinstance(failures, list) or not isinstance(unresolved, list):
                    errors.append(f"{prefix} hard failure/unknown fields must be arrays")
                else:
                    if failures and decision != "infeasible":
                        errors.append(f"{prefix} has hard failures but decision is {decision}")
                    if unresolved and decision == "feasible":
                        errors.append(f"{prefix} has unresolved hard checks but is feasible")
                areas = plan.get("seven_area_review")
                if not isinstance(areas, dict):
                    errors.append(f"{prefix}.seven_area_review must be an object")
                else:
                    missing = SEVEN_KEYS - set(areas)
                    if missing:
                        errors.append(f"{prefix} missing seven-area keys: {sorted(missing)}")
                states: dict[str, set[Any]] = {}
                for check_id, state in iter_plan_check_states(plan):
                    if not isinstance(state,str):
                        errors.append(f'{prefix} missing or malformed state for {check_id}')
                        continue
                    states.setdefault(check_id, set()).add(state.strip().lower())
                conflicts = sorted(cid for cid, vals in states.items() if len(vals) > 1)
                if conflicts:
                    errors.append(f"{prefix} has conflicting check states: {conflicts}")
                failed_hard = sorted(
                    cid for cid, vals in states.items()
                    if "fail" in vals and labels.get(cid, "hard") != "soft"
                )
                unknown_hard = sorted(
                    cid for cid, vals in states.items()
                    if "unknown" in vals and labels.get(cid, "hard") != "soft"
                )
                if decision in {"feasible", "conditionally_feasible"} and failed_hard:
                    errors.append(f"{prefix} decision {decision} contradicts failed hard checks: {failed_hard}")
                if decision == "feasible" and unknown_hard:
                    errors.append(f"{prefix} decision feasible contradicts unknown hard checks: {unknown_hard}")
                if key[0] and key[1]:
                    assessments_by_key.setdefault((str(key[0]), str(key[1])), {
                        "decision": decision,
                        "hard_failures": failures if isinstance(failures, list) else [],
                    })

    for reference_path, evidence_id in iter_evidence_references(data.get("result", {}), "$.result"):
        if evidence_id not in evidence_ids:
            errors.append(f"{reference_path} references missing evidence {evidence_id}")

    if isinstance(result, dict) and assessments_by_key:
        comparison = result.get("comparison")
        eligible = comparison.get("eligible_plans") if isinstance(comparison, dict) else None
        if isinstance(eligible, list):
            for index, ref in enumerate(eligible):
                info = resolve_plan_ref(ref, assessments_by_key)
                if info is None and (isinstance(ref,dict) or isinstance(ref,str) and '/' in ref):
                    errors.append(f'unknown eligible plan/version: {ref}')
                if info and (info["decision"] not in {"feasible", "conditionally_feasible"} or info["hard_failures"]):
                    errors.append(f"result.comparison.eligible_plans[{index}] includes infeasible plan: {ref}")
        recommended = result.get("recommended_plan")
        if recommended is not None:
            info = resolve_plan_ref(recommended, assessments_by_key)
            if info is None and (isinstance(recommended,dict) and 'plan_id' in recommended or isinstance(recommended,str) and '/' in recommended):
                errors.append(f'unknown recommended plan/version: {recommended}')
            if info and (info["decision"] not in {"feasible", "conditionally_feasible"} or info["hard_failures"]):
                errors.append(f"result.recommended_plan selects infeasible plan: {recommended}")

    if isinstance(case, dict):
        expected_case_id = case.get("case_id", case.get("id"))
        if expected_case_id is not None and str(data.get("case_id")) != str(expected_case_id):
            errors.append(f"case_id {data.get('case_id')!r} does not match input {expected_case_id!r}")
        contract = find_output_contract(case)
        required = json_schema_required(contract)
        missing = required - set(data)
        if missing:
            errors.append(f"missing fields required by input output_contract: {sorted(missing)}")
        if contract is not None and not required:
            warnings.append("found output_contract but could not infer JSON-Schema required fields; verify it manually")

    print(json.dumps({
        "valid": not errors,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
