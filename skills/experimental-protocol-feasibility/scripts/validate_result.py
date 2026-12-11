#!/usr/bin/env python3
"""Validate feasibility-review structure, evidence linkage, gates, and dependencies."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

OUTER_FIELDS = {"case_id", "result", "evidence", "status", "uncertainties"}
STATUSES = {"success", "partial", "cannot_determine", "failed"}
DECISIONS = {"feasible", "conditionally_feasible", "infeasible", "indeterminate"}
CHECK_STATES = {"pass", "fail", "unknown", "not_applicable"}
GATE_STATES = {"open", "closed", "unresolved"}
RECOVERY_CLASSES = {"ready", "conditional", "proposed_unverified", "forbidden"}
OPERATORS = {"<", "<=", ">", ">=", "==", "!="}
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


def iter_evidence_references(value: Any, path: str = "$") -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key == "evidence_id" and isinstance(child, str):
                yield child_path, child
            elif (key.endswith("evidence_ids") or key == "source_authorization_evidence_ids") and isinstance(child, list):
                for index, item in enumerate(child):
                    if isinstance(item, str):
                        yield f"{child_path}[{index}]", item
            yield from iter_evidence_references(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_evidence_references(child, f"{path}[{index}]")


def require_nonempty(obj: dict[str, Any], keys: Iterable[str], prefix: str, errors: list[str]) -> None:
    for key in keys:
        if obj.get(key) in (None, "", []):
            errors.append(f"{prefix}.{key} must be non-empty")


def check_dependency_graph(graph: Any, prefix: str, errors: list[str], warnings: list[str]) -> None:
    if not isinstance(graph, dict):
        errors.append(f"{prefix} must be an object")
        return
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        errors.append(f"{prefix}.nodes must be an array")
        return
    if not nodes:
        warnings.append(f"{prefix}.nodes is empty; no dependency/critical-path proof is available")
        return
    by_id: dict[str, dict[str, Any]] = {}
    for index, node in enumerate(nodes):
        np = f"{prefix}.nodes[{index}]"
        if not isinstance(node, dict):
            errors.append(f"{np} must be an object")
            continue
        node_id = node.get("node_id")
        if not isinstance(node_id, str) or not node_id:
            errors.append(f"{np}.node_id must be non-empty")
            continue
        if node_id in by_id:
            errors.append(f"{prefix} duplicate node_id: {node_id}")
        by_id[node_id] = node
        predecessors = node.get("predecessor_ids", [])
        if not isinstance(predecessors, list) or not all(isinstance(x, str) for x in predecessors):
            errors.append(f"{np}.predecessor_ids must be an array of strings")
        if not isinstance(node.get("evidence_ids", []), list):
            errors.append(f"{np}.evidence_ids must be an array")

    for node_id, node in by_id.items():
        for predecessor in node.get("predecessor_ids", []):
            if predecessor not in by_id:
                errors.append(f"{prefix} node {node_id} references missing predecessor {predecessor}")

    color: dict[str, int] = {node_id: 0 for node_id in by_id}

    def visit(node_id: str, stack: list[str]) -> None:
        if color[node_id] == 1:
            errors.append(f"{prefix} dependency cycle: {' -> '.join(stack + [node_id])}")
            return
        if color[node_id] == 2:
            return
        color[node_id] = 1
        for predecessor in by_id[node_id].get("predecessor_ids", []):
            if predecessor in by_id:
                visit(predecessor, stack + [node_id])
        color[node_id] = 2

    for node_id in by_id:
        visit(node_id, [])

    critical = graph.get("critical_path_node_ids", [])
    if not isinstance(critical, list) or not all(isinstance(x, str) for x in critical):
        errors.append(f"{prefix}.critical_path_node_ids must be an array of strings")
    else:
        for node_id in critical:
            if node_id not in by_id:
                errors.append(f"{prefix}.critical_path_node_ids references missing node {node_id}")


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
    plan_by_key: dict[tuple[Any, Any], dict[str, Any]] = {}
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
                    plan_by_key[key] = plan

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

                matrix = plan.get("requirement_matrix")
                if matrix is None:
                    warnings.append(f"{prefix}.requirement_matrix is absent; exact plan×rubric coverage cannot be checked")
                elif not isinstance(matrix, list) or not matrix:
                    errors.append(f"{prefix}.requirement_matrix must be a non-empty array")
                else:
                    seen_checks: set[str] = set()
                    for row_index, row in enumerate(matrix):
                        rp = f"{prefix}.requirement_matrix[{row_index}]"
                        if not isinstance(row, dict):
                            errors.append(f"{rp} must be an object")
                            continue
                        check_id = row.get("check_id")
                        if not isinstance(check_id, str) or not check_id:
                            errors.append(f"{rp}.check_id must be non-empty")
                        elif check_id in seen_checks:
                            errors.append(f"{prefix} duplicate requirement row for {check_id}")
                        else:
                            seen_checks.add(check_id)
                        if row.get("state") not in CHECK_STATES:
                            errors.append(f"{rp}.state must be one of {sorted(CHECK_STATES)}")
                        require_nonempty(row, ("area", "requirement", "consequence"), rp, errors)

                quantitative = plan.get("quantitative_gate_register")
                gate_ids: set[str] = set()
                unresolved_hard_gates = False
                if quantitative is None:
                    warnings.append(f"{prefix}.quantitative_gate_register is absent")
                elif not isinstance(quantitative, list):
                    errors.append(f"{prefix}.quantitative_gate_register must be an array")
                else:
                    for gate_index, gate in enumerate(quantitative):
                        gp = f"{prefix}.quantitative_gate_register[{gate_index}]"
                        if not isinstance(gate, dict):
                            errors.append(f"{gp} must be an object")
                            continue
                        gate_id = gate.get("gate_id")
                        if not isinstance(gate_id, str) or not gate_id:
                            errors.append(f"{gp}.gate_id must be non-empty")
                        elif gate_id in gate_ids:
                            errors.append(f"{prefix} duplicate gate_id {gate_id}")
                        else:
                            gate_ids.add(gate_id)
                        require_nonempty(gate, ("check_id", "expression", "left_value", "operator", "threshold", "unit", "margin", "state"), gp, errors)
                        if gate.get("operator") not in OPERATORS:
                            errors.append(f"{gp}.operator must be one of {sorted(OPERATORS)}")
                        if gate.get("state") not in GATE_STATES:
                            errors.append(f"{gp}.state must be one of {sorted(GATE_STATES)}")
                        if gate.get("class", "hard") == "hard" and gate.get("state") != "open":
                            unresolved_hard_gates = True
                    if decision == "feasible" and unresolved_hard_gates:
                        errors.append(f"{prefix} is feasible but has a closed/unresolved hard quantitative gate")

                confirmations = plan.get("confirmation_gates")
                unresolved_confirmations = False
                if confirmations is None:
                    warnings.append(f"{prefix}.confirmation_gates is absent")
                elif not isinstance(confirmations, list):
                    errors.append(f"{prefix}.confirmation_gates must be an array")
                else:
                    for gate_index, gate in enumerate(confirmations):
                        gp = f"{prefix}.confirmation_gates[{gate_index}]"
                        if not isinstance(gate, dict):
                            errors.append(f"{gp} must be an object")
                            continue
                        require_nonempty(gate, ("gate_id", "question", "why_unresolved", "confirming_role", "required_artifact", "due_before", "state", "if_negative", "if_unresolved"), gp, errors)
                        if gate.get("state") not in GATE_STATES:
                            errors.append(f"{gp}.state must be one of {sorted(GATE_STATES)}")
                        if gate.get("state") != "open":
                            unresolved_confirmations = True
                    if decision == "feasible" and unresolved_confirmations:
                        errors.append(f"{prefix} is feasible but has unresolved confirmation gates")

                graph = plan.get("dependency_graph")
                if graph is None:
                    warnings.append(f"{prefix}.dependency_graph is absent; ordering and critical path cannot be checked")
                else:
                    check_dependency_graph(graph, f"{prefix}.dependency_graph", errors, warnings)

                recoveries = plan.get("recovery_plans")
                if recoveries is None:
                    warnings.append(f"{prefix}.recovery_plans is absent")
                elif not isinstance(recoveries, list):
                    errors.append(f"{prefix}.recovery_plans must be an array")
                else:
                    for recovery_index, recovery in enumerate(recoveries):
                        rp = f"{prefix}.recovery_plans[{recovery_index}]"
                        if not isinstance(recovery, dict):
                            errors.append(f"{rp} must be an object")
                            continue
                        classification = recovery.get("classification")
                        if classification not in RECOVERY_CLASSES:
                            errors.append(f"{rp}.classification must be one of {sorted(RECOVERY_CLASSES)}")
                            continue
                        require_nonempty(recovery, ("recovery_id", "trigger", "detection", "immediate_action", "reentry_criterion"), rp, errors)
                        if classification in {"ready", "conditional"}:
                            require_nonempty(recovery, ("fallback", "source_authorization_evidence_ids", "changed_step_ids", "new_or_changed_gate_ids", "revalidation_threshold", "evidence_ids"), rp, errors)
                            if recovery.get("estimand_and_controls_preserved") is not True:
                                errors.append(f"{rp} is credited as {classification} but does not affirm estimand/control preservation")

        recommended = result.get("recommended_plan")
        if isinstance(recommended, dict):
            key = (recommended.get("plan_id"), recommended.get("version"))
            assessed = plan_by_key.get(key)
            if assessed is None:
                errors.append(f"result.recommended_plan {key} is not present in plan_assessments")
            elif assessed.get("decision") not in {"feasible", "conditionally_feasible"}:
                errors.append(f"result.recommended_plan {key} has decision {assessed.get('decision')}")

    for reference_path, evidence_id in iter_evidence_references(data.get("result", {}), "$.result"):
        if evidence_id not in evidence_ids:
            errors.append(f"{reference_path} references missing evidence {evidence_id}")

    if args.case:
        try:
            case = load_json(args.case)
        except ValueError as exc:
            warnings.append(str(exc))
        else:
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
