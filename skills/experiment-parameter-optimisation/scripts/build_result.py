#!/usr/bin/env python3
"""Assemble the case result.json from the optimiser trace and the model context.

The engine computes; this assembler only rearranges computed facts into the
result contract the case declares (plus the seven review areas the task names).
It never invents a value: anything the model or the trace does not supply is
written as an explicit uncertainty, and anything the case's own
`output_contract` requires but no source supports is written as `null` with a
recorded gap rather than a plausible guess.

Usage:
    python3 build_result.py --model model.json --trace trace.json \
        --output result.json [--case case.json] [--status success|partial]

Exit code 0 means a result.json was written. A missing optional input lowers
the reported status; it never refuses to write the file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ENGINE = "bounded-parameter-optimisation-engine"
REQUIRED_AREAS = [
    "problem_formulation",
    "search_strategy",
    "candidate_evaluations",
    "sensitivity",
    "recommended_setting",
    "risks_and_exceptions",
    "confirmation_items",
]


def load(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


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


def contract_required(contract: Any) -> list[str]:
    if not isinstance(contract, dict):
        return []
    required = contract.get("required")
    if isinstance(required, list) and all(isinstance(item, str) for item in required):
        return list(required)
    for key in ("schema", "json_schema", "result_schema", "properties"):
        found = contract_required(contract.get(key) if key != "properties" else None)
        if found:
            return found
    if isinstance(contract.get("properties"), dict):
        return [key for key in contract["properties"]]
    return []


def source_register(model: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for source in model.get("sources", []) or []:
        if not isinstance(source, dict):
            continue
        records.append(
            {
                "evidence_id": source.get("evidence_id") or source.get("id"),
                "source_type": source.get("source_type", "declared_source"),
                "title": source.get("title", ""),
                "locator": source.get("locator", ""),
                "version": source.get("version", ""),
                "quote_or_value": source.get("quote_or_value", ""),
            }
        )
    return records


def iter_evidence_refs(value: Any):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "evidence_id" and isinstance(child, str):
                yield child
            elif key.endswith("evidence_ids") and isinstance(child, list):
                for item in child:
                    if isinstance(item, str):
                        yield item
            else:
                yield from iter_evidence_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_evidence_refs(child)


def evidence_records(
    model: dict[str, Any],
    trace: dict[str, Any],
    unregistered: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Every cited id becomes a record; an id no source register entry explains is
    written with `locator: null` and named in the uncertainties rather than dropped."""
    groups = {}
    for row in source_register(model):
        key = row['evidence_id']
        if isinstance(key,str) and key:
            groups.setdefault(key,[]).append(row)
    register = {}
    for key,rows in groups.items():
        row = rows[0]
        conflict = any(other != row for other in rows[1:])
        locator = row['locator']
        if conflict:
            row = dict(evidence_id=key, source_type='conflicting_records',
                       title='',version='',quote_or_value='',locator=None)
        located = not conflict and isinstance(locator,str) and bool(locator.strip())
        register[key] = dict(row,located=located)
    # Retain the original order for traced entries, then any unused sources.
    referenced = set(iter_evidence_refs(trace))
    out = sorted(register.values(),key=lambda r:r['evidence_id'] not in referenced)
    for evidence_id in unregistered if unregistered is not None else unregistered_ids(model, trace):
        if evidence_id in register:
            continue
        out.append(
            {
                "evidence_id": evidence_id,
                "source_type": "unregistered",
                "title": "",
                "locator": None,
                "version": "",
                "quote_or_value": "",
                "located": False,
            }
        )
    return out


def unregistered_ids(model: dict[str, Any], trace: dict[str, Any]) -> list[str]:
    known = {
        record.get("evidence_id")
        for record in source_register(model)
        if isinstance(record.get("evidence_id"), str)
    }
    cited = list(iter_evidence_refs(model)) + list(iter_evidence_refs(trace))
    return sorted({evidence_id for evidence_id in cited if evidence_id not in known})


def problem_formulation(model: dict[str, Any], trace: dict[str, Any]) -> dict[str, Any]:
    context = model.get("context", {}) or {}
    parameters = trace.get("parameters", [])
    domain_rows = []
    for parameter in parameters:
        domain_rows.append(
            {
                "name": parameter["name"],
                "unit": parameter.get("unit", ""),
                "declared_values": parameter["domain"],
                "size": parameter["domain_size"],
                "domain_source": parameter.get("domain_source", ""),
                "equipment_range": parameter.get("equipment_range"),
                "material_limit": parameter.get("material_limit"),
                "safety_limit": parameter.get("safety_limit"),
                "evidence_ids": parameter.get("evidence_ids", []),
            }
        )
    return {
        "hypothesis": context.get("hypothesis", ""),
        "estimand": context.get("estimand", ""),
        "objective": trace.get("objective", []),
        "variables": context.get("variables", []),
        "controls": context.get("controls", []),
        "readouts": context.get("readouts", []),
        "parameters_and_domains": domain_rows,
        "hard_constraints": trace.get("constraints", []),
        "soft_constraints": trace.get("soft_constraints", []),
        "budget_items": trace.get("budget", []),
        "required_validation_charge": trace.get("validation_charge", {}),
        "completeness": {
            "has_hypothesis": bool(context.get("hypothesis")),
            "has_estimand": bool(context.get("estimand")),
            "variable_count": len(context.get("variables", []) or []),
            "control_count": len(context.get("controls", []) or []),
            "readout_count": len(context.get("readouts", []) or []),
            "protocol_step_count": len(context.get("protocol_steps", []) or []),
        },
    }


def search_strategy(trace: dict[str, Any]) -> dict[str, Any]:
    config = trace.get("search_config", {})
    grid = trace.get("grid_phase", {})
    cd = trace.get("coordinate_descent_phase", {})
    bo = trace.get("bayes_lite_phase", {})
    return {
        "chosen": config.get("strategy"),
        "why_this_strategy": (
            "The declared parameter domains are finite, so an exhaustive grid is the only phase "
            "that can certify coverage of the declared space. Coordinate descent then improves the "
            "best grid point without spending a full factorial, and the sequential phase uses a "
            "fitted response surface to choose the next point when the grid is capped or coarse. "
            "The three phases are kept separate so a reader can see which phase produced the "
            "recommendation."
        ),
        "initial_points": {
            "phase": "grid",
            "rule": grid.get("rule"),
            "note": grid.get("note"),
            "declared_space": grid.get("cartesian_size"),
            "grid_cap": grid.get("grid_cap"),
            "evaluated": grid.get("evaluated"),
        },
        "rounds": {
            "grid": {
                "rule": grid.get("rule"),
                "note": grid.get("note"),
                "declared_space": grid.get("cartesian_size"),
                "evaluated": grid.get("evaluated"),
                "feasible": grid.get("feasible"),
                "best_candidate": grid.get("best_candidate"),
                "best_setting": grid.get("best_setting"),
                "top_feasible": grid.get("top_feasible", []),
            },
            "coordinate_descent": {
                "passes_run": cd.get("passes_run"),
                "parameter_order": cd.get("parameter_order"),
                "accept_rule": cd.get("accept_rule"),
                "rounds": cd.get("rounds", []),
                "final_candidate": cd.get("final_candidate"),
            },
            "bayes_lite": {
                "seed": bo.get("seed"),
                "surrogate": bo.get("surrogate"),
                "acquisition": bo.get("acquisition"),
                "exploration": bo.get("exploration"),
                "riding_pool": bo.get("ranking_pool"),
                "rounds": bo.get("rounds", []),
            },
        },
        "stop_criteria": config.get("stop", {}),
        "stop_decision": trace.get("stop_decision", {}),
        "normalisation": trace.get("normalisation", {}),
        "evaluations_used": trace.get("stop_decision", {}).get("evaluations_used"),
    }


def recommended_setting(trace: dict[str, Any]) -> dict[str, Any]:
    recommendation = trace.get("recommendation")
    if not recommendation:
        return {
            "status": "none",
            "candidate_id": None,
            "setting": {},
            "explanation": (
                "No combination inside the declared finite domains satisfies every hard constraint "
                "and budget limit at once. The relaxation analysis names which single limit would "
                "have to move, and the rejection ledger names every failing check."
            ),
            "relaxation_analysis": trace.get("relaxation_analysis", {}),
            "failing_check_histogram": trace.get("feasibility_summary", {}).get(
                "failing_check_histogram", {}
            ),
        }
    setting = dict(recommendation)
    setting["status"] = "recommended"
    setting["feasible_intervals"] = recommendation.get("feasible_intervals", [])
    setting["measurement_plan"] = {
        "objective": trace.get("objective", [{}])[0].get("id") if trace.get("objective") else None,
        "method": (
            trace.get("objective", [{}])[0].get("measurement", {}).get("method")
            if trace.get("objective")
            else ""
        ),
        "acceptance": (
            trace.get("objective", [{}])[0].get("acceptance", {}) if trace.get("objective") else {}
        ),
    }
    return setting


def protocols(model: dict[str, Any], trace: dict[str, Any]) -> dict[str, Any]:
    context = model.get("context", {}) or {}
    steps = context.get("protocol_steps", []) or []
    recommendation = trace.get("recommendation") or {}
    setting = recommendation.get("setting", {})
    rendered = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        rendered.append(
            {
                "step_id": step.get("step_id"),
                "order": step.get("order"),
                "action": step.get("action", ""),
                "resource": step.get("resource", ""),
                "duration": step.get("duration", ""),
                "owner": step.get("owner", ""),
                "gate": step.get("gate", ""),
                "recommended_setting_at_this_step": setting,
                "evidence_ids": step.get("evidence_ids", []),
            }
        )
    rendered.sort(key=lambda item: (item["order"] is None, item["order"]))
    blockers: list[str] = []
    if not rendered:
        blockers.append(
            "no protocol steps were transcribed into the model context; an operator cannot start "
            "from this result until they are added"
        )
    if not recommendation:
        blockers.append(
            "no feasible setting exists, so the protocol has no recommended operating point"
        )
    return {
        "steps": rendered,
        "blockers": blockers,
        "start_allowed": bool(rendered) and bool(recommendation),
        "note": (
            "start_allowed is arithmetic readiness only: the confirmation items below still have "
            "to close before any step runs"
        ),
    }


def risks(model: dict[str, Any], trace: dict[str, Any]) -> list[dict[str, Any]]:
    context = model.get("context", {}) or {}
    rows: list[dict[str, Any]] = []
    for risk in context.get("risks", []) or []:
        if not isinstance(risk, dict):
            continue
        rows.append(
            {
                "id": risk.get("id"),
                "origin": "declared",
                "risk": risk.get("risk", ""),
                "trigger": risk.get("trigger", ""),
                "detection": risk.get("detection", ""),
                "containment": risk.get("containment", ""),
                "fallback": risk.get("fallback", ""),
                "re_entry": risk.get("re_entry", ""),
                "owner": risk.get("owner", ""),
                "evidence_ids": risk.get("evidence_ids", []),
            }
        )
    summary = trace.get("feasibility_summary", {})
    if summary.get("evaluated") and not summary.get("feasible"):
        rows.append(
            {
                "id": "ENG-NO-FEASIBLE",
                "origin": "engine",
                "risk": "the declared constraints admit no feasible operating point",
                "trigger": "every evaluated candidate fails at least one hard check",
                "detection": "feasibility_summary.feasible == 0",
                "containment": "do not run; do not report the best infeasible point as a setting",
                "fallback": "escalate to the owner of the binding constraint named in relaxation_analysis",
                "re_entry": "a declared limit, domain value or resource is formally revised",
                "owner": "case owner plus the constraint owner",
                "evidence_ids": [],
            }
        )
    if summary.get("unknown"):
        rows.append(
            {
                "id": "ENG-INDETERMINATE",
                "origin": "engine",
                "risk": "some candidates could not be evaluated from the declared expression",
                "trigger": "candidate status unknown",
                "detection": "feasibility_summary.unknown > 0 or unknown_ledger non-empty",
                "containment": "treat those points as undetermined, never as feasible",
                "fallback": "repair the transcription of the failing expression, or obtain the missing input",
                "re_entry": "the expression evaluates and the candidate is re-scored",
                "owner": "modeller",
                "evidence_ids": [],
            }
        )
    validation = trace.get("validation_charge", {})
    if validation.get("present") and not validation.get("charged"):
        rows.append(
            {
                "id": "ENG-VALIDATION-NOT-CHARGED",
                "origin": "engine",
                "risk": "the required validation run is declared but no derived or budget expression consumes it",
                "trigger": "validation_charge.charged == false",
                "detection": "trace.validation_charge",
                "containment": "do not treat the budget arithmetic as complete",
                "fallback": "add validation_cost/validation_hours/validation_runs to the derived and budget expressions",
                "re_entry": "charged == true and the search is re-run",
                "owner": "modeller",
                "evidence_ids": validation.get("evidence_ids", []),
            }
        )
    if not rows:
        rows.append(
            {
                "id": "ENG-NO-RISK-DECLARED",
                "origin": "engine",
                "risk": "no risk register was transcribed into the model context",
                "trigger": "context.risks is empty",
                "detection": "this result",
                "containment": "the absence of a declared risk is not evidence that none exist",
                "fallback": "transcribe the failure modes from the case sources before starting",
                "re_entry": "context.risks is populated",
                "owner": "case analyst",
                "evidence_ids": [],
            }
        )
    return rows


def confirmations(
    model: dict[str, Any], trace: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    context = model.get("context", {}) or {}
    rows: list[dict[str, Any]] = []
    covered_kinds: set[str] = set()
    for item in context.get("confirmation_items", []) or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "id": item.get("id"),
                "origin": "declared",
                "question": item.get("question", ""),
                "role": item.get("role", ""),
                "artifact": item.get("artifact", ""),
                "due_before_step": item.get("due_before_step", ""),
                "consequence_if_unresolved": item.get("consequence", ""),
                "state": item.get("state", "unconfirmed"),
                "evidence_ids": item.get("evidence_ids", []),
                "blocks_execution": True,
            }
        )
        for kind in ("safety", "ethics", "equipment", "material"):
            if kind in str(item.get("question", "")).lower() or kind in str(item.get("role", "")).lower():
                covered_kinds.add(kind)
    for constraint in trace.get("constraints", []):
        kind = str(constraint.get("kind", "")).lower()
        if kind not in {"safety", "equipment", "material", "ethics", "resource"}:
            continue
        if kind in covered_kinds:
            continue
        rows.append(
            {
                "id": "CF-" + str(constraint.get("id")),
                "origin": "engine",
                "question": "is the %s limit in %s current for this run?"
                % (kind, constraint.get("id")),
                "role": "%s owner" % kind,
                "artifact": "current %s record or datasheet that states the limit" % kind,
                "due_before_step": "S1",
                "consequence_if_unresolved": (
                    "the %s constraint is arithmetic from a declared value, not a confirmation, so "
                    "an outdated limit would invalidate the recommendation" % kind
                ),
                "state": "unconfirmed",
                "evidence_ids": constraint.get("evidence_ids", []),
                "blocks_execution": True,
            }
        )
        covered_kinds.add(kind)
    if not rows:
        rows.append(
            {
                "id": "CF-NONE-TRANSCRIBED",
                "origin": "engine",
                "question": "which safety, ethics, equipment-availability and expert items apply?",
                "role": "case owner",
                "artifact": "a confirmation list transcribed from the case sources",
                "due_before_step": "S1",
                "consequence_if_unresolved": (
                    "without them the recommendation stays arithmetic and must not be presented as "
                    "approved or executable"
                ),
                "state": "unconfirmed",
                "evidence_ids": [],
                "blocks_execution": True,
            }
        )
    unresolved = [row for row in rows if row["state"] != "confirmed"]
    return rows, unresolved


def uncertainties(
    model: dict[str, Any],
    trace: dict[str, Any],
    contract_missing: list[str],
    unregistered: list[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    summary = trace.get("feasibility_summary", {})
    if summary.get("unknown"):
        out.append(
            {
                "id": "U-INDETERMINATE",
                "kind": "evaluation",
                "statement": "%d evaluated combinations could not be scored." % summary["unknown"],
                "affected": "feasibility of those points",
                "next_action": "repair the transcription or obtain the missing input, then re-run",
            }
        )
    context = model.get("context", {}) or {}
    for block, label in (
        ("hypothesis", "hypothesis"),
        ("estimand", "estimand"),
        ("controls", "controls"),
        ("readouts", "readouts"),
        ("protocol_steps", "protocol steps"),
        ("risks", "risk register"),
        ("confirmation_items", "confirmation items"),
    ):
        if not context.get(block):
            out.append(
                {
                    "id": "U-CONTEXT-" + block.upper(),
                    "kind": "transcription_gap",
                    "statement": "the model context has no %s." % label,
                    "affected": "the corresponding result section is empty or engine-derived only",
                    "next_action": "transcribe it from the case sources; an empty section is not a clean one",
                }
            )
    if unregistered:
        out.append(
            {
                "id": "U-EVIDENCE-UNREGISTERED",
                "kind": "evidence",
                "statement": "these evidence ids are cited but have no source-register entry: %s"
                % ", ".join(unregistered),
                "affected": "traceability of the claims that cite them",
                "next_action": "add a locator for each id in model.sources",
            }
        )
    stop = trace.get("stop_decision", {})
    if stop.get("criterion") == "max_evaluations_reached":
        out.append(
            {
                "id": "U-EVAL-CAP",
                "kind": "search",
                "statement": (
                    "the search stopped because the declared evaluation cap was reached with %s "
                    "declared combinations still unevaluated; the recommendation is the best "
                    "feasible point seen, not a certified global optimum"
                    % stop.get("candidates_still_untried")
                ),
                "affected": "optimality, not feasibility",
                "next_action": "raise search.max_evaluations or grid.max_points and re-run",
            }
        )
    validation = trace.get("validation_charge", {})
    if validation.get("present") and not validation.get("charged"):
        out.append(
            {
                "id": "U-VALIDATION-CHARGE",
                "kind": "budget",
                "statement": "the required validation run is not consumed by any cost or time expression.",
                "affected": "budget arithmetic",
                "next_action": "wire validation_cost / validation_hours / validation_runs into derived and budget",
            }
        )
    for missing in contract_missing:
        out.append(
            {
                "id": "U-CONTRACT-" + missing.upper().replace(" ", "_"),
                "kind": "contract",
                "statement": "the case output_contract requires %r and no source supplies it." % missing,
                "affected": "contract conformance",
                "next_action": "fill the field from the case sources; do not fabricate it",
            }
        )
    if not out:
        out.append(
            {
                "id": "U-NONE-DECLARED",
                "kind": "none",
                "statement": "no transcription gap, unevaluated candidate or uncharged requirement was detected.",
                "affected": "none recorded",
                "next_action": "none; the standing limit is that feasibility is arithmetic, not a bench result",
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", type=Path)
    parser.add_argument("--status", choices=["success", "partial", "cannot_determine", "failed"])
    parser.add_argument("--case-id")
    args = parser.parse_args(argv)

    model = load(args.model)
    trace = load(args.trace)
    case = load(args.case)
    if not isinstance(model, dict):
        print("RESULT-ERROR: cannot read the model file; no result.json was written", file=sys.stderr)
        return 2
    if not isinstance(trace, dict):
        print(
            "RESULT-ERROR: cannot read the optimiser trace; run param_optimizer.py first",
            file=sys.stderr,
        )
        return 2

    contract = find_output_contract(case)
    required = contract_required(contract)
    case_id = (
        args.case_id
        or (case.get("case_id") or case.get("id") if isinstance(case, dict) else None)
        or trace.get("case_id")
        or model.get("case_id")
        or model.get("model_id")
    )

    plan_block = trace.get("plans", {}) or {}
    confirmation_rows, unresolved = confirmations(model, trace)
    recommendation = recommended_setting(trace)
    result: dict[str, Any] = {
        "optimisation_scope": {
            "case_id": case_id,
            "model_id": trace.get("model_id") or model.get("model_id"),
            "engine": trace.get("engine", ENGINE),
            "engine_version": trace.get("engine_version"),
            "engine_constants": trace.get("engine_constants", {}),
            "model_sha256": trace.get("model_sha256"),
            "search_seed": trace.get("search_config", {}).get("seed"),
            "interpretation_limit": trace.get("interpretation_limit", ""),
            "plan_versions_compared": [
                {"plan_id": row.get("plan_id"), "version": row.get("version")}
                for row in plan_block.get("plans", [])
            ],
        },
        "problem_formulation": problem_formulation(model, trace),
        "search_strategy": search_strategy(trace),
        "candidate_evaluations": trace.get("candidates", []),
        "candidate_detail": trace.get("candidate_detail", []),
        "feasibility_summary": trace.get("feasibility_summary", {}),
        "rejection_ledger": trace.get("rejection_ledger", []),
        "unknown_ledger": trace.get("unknown_ledger", []),
        "sensitivity": trace.get("sensitivity", {}),
        "relaxation_analysis": trace.get("relaxation_analysis", {}),
        "recommended_setting": recommendation,
        "plan_assessments": plan_block.get("plans", []),
        "plan_comparison_rule": plan_block.get("comparison_rule", ""),
        "cost_and_time": {
            "budget_at_recommendation": recommendation.get("budget_usage", []),
            "required_validation_charge": trace.get("validation_charge", {}),
            "derived_at_recommendation": recommendation.get("derived", {}),
            "search_cost": recommendation.get("search_cost", {}),
        },
        "execution_ready_protocol": protocols(model, trace),
        "acceptance_criteria": (
            trace.get("objective", [{}])[0].get("acceptance", {}) if trace.get("objective") else {}
        ),
        "risks_and_exceptions": risks(model, trace),
        "confirmation_items": confirmation_rows,
        "confirmation_summary": {
            "total": len(confirmation_rows),
            "unresolved": len(unresolved),
            "execution_blocked_by_confirmation": bool(unresolved),
            "rule": (
                "a recommendation is arithmetic until every confirmation item is closed by the "
                "named role with the named artifact; an unconfirmed item is never written as an "
                "executable or approved fact"
            ),
        },
        "change_record": [
            {
                "id": "CR-01",
                "change": "the required validation run is charged to cost, time and consumables",
                "reason": "a recommendation that ignores its own confirmation run understates the budget",
                "effect": "any candidate whose totals exceed a limit after the charge is rejected",
                "evidence_ids": trace.get("validation_charge", {}).get("evidence_ids", []),
            },
            {
                "id": "CR-02",
                "change": "the grid phase may stride the declared domain (%s)"
                % trace.get("grid_phase", {}).get("rule"),
                "reason": trace.get("grid_phase", {}).get("note", ""),
                "effect": "coverage is declared in the trace; later phases add points the stride skipped",
                "evidence_ids": [],
            },
            {
                "id": "CR-03",
                "change": "composite scores are fixed on the grid-phase scale",
                "reason": "a point added later must stay comparable with the grid",
                "effect": "score differences between phases are meaningful; the rule is published",
                "evidence_ids": [],
            },
        ],
        "method_limits": [
            "Feasibility here is arithmetic over declared prospective limits, not a bench result, a vendor commitment, a booking or an approval.",
            "The response surface is a fitted surrogate; predicted values are not measurements and the predicted interval only reflects the declared CV and replicate count.",
            "A parameter or limit that the sources do not state cannot be invented; it appears as an uncertainty or a confirmation item instead.",
        ],
    }

    for field in required:
        if field not in result:
            # Preserve the contract key rather than dropping it: a null with a recorded
            # gap is honest and structurally complete, an absent key is neither.
            result[field] = None
    present = [key for key in required if result.get(key) not in (None, {}, [], "")]
    missing = [key for key in required if result.get(key) in (None, {}, [], "")]
    result["contract_conformance"] = {
        "case_output_contract_required": required,
        "present": present,
        "missing": missing,
        "note": (
            "No required field is silently invented. A missing field is recorded here and in the "
            "uncertainties so the gap is visible to the reader."
        ),
    }

    cited = set(iter_evidence_refs(result)) | set(iter_evidence_refs(trace))
    known = {r['evidence_id'] for r in source_register(model) if isinstance(r['evidence_id'],str) and r['evidence_id']}
    unregistered = sorted(cited-known)
    records = evidence_records(model,trace,unregistered)
    invalid = sorted(r['evidence_id'] for r in records if not r['located'] and r['evidence_id'] in cited & known)
    has_recommendation = recommendation.get("status") == "recommended"
    summary = trace.get("feasibility_summary", {})
    honest_status = "success"
    if not has_recommendation:
        honest_status = "cannot_determine" if summary.get("unknown") else "partial"
    if summary.get("unknown") or missing or unregistered or invalid:
        honest_status = "partial" if has_recommendation else honest_status
    if not result["plan_assessments"]:
        honest_status = "partial" if has_recommendation else honest_status
    status = args.status or honest_status
    if status == 'success' and honest_status != 'success':
        status = honest_status
    result["status_reason"] = (
        "status is set by the assembler from what is actually present: %d feasible candidates, "
        "%d uncertain candidates, %d missing contract fields, %d unresolvable evidence ids, "
        "%d declared plans assessed"
        % (
            summary.get("feasible", 0),
            summary.get("unknown", 0),
            len(missing),
            len(unregistered)+len(invalid),
            len(result["plan_assessments"]),
        )
    )

    payload = {
        "case_id": case_id,
        "result": result,
        "evidence": records,
        "status": status,
        "uncertainties": uncertainties(model, trace, missing, unregistered),
    }
    if invalid:
        payload['uncertainties'].append(dict(id='U-EVIDENCE-LOCATOR',kind='evidence',
            statement='Missing locator or conflicting records: '+', '.join(invalid),
            affected='Claims citing these records cannot be verified uniquely.',
            next_action='Reconcile source versions and supply one precise locator per id.'))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "wrote %s: status=%s, recommendation=%s, plans=%d, evidence=%d, uncertainties=%d"
        % (
            args.output,
            status,
            recommendation.get("candidate_id"),
            len(result["plan_assessments"]),
            len(payload["evidence"]),
            len(payload["uncertainties"]),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
