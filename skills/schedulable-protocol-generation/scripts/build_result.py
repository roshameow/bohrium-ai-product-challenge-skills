#!/usr/bin/env python3
"""Assemble the declared result.json from the case, the model and the engine trace.

Every emitted field is a computed fact, a declared case field, or an explicitly
named gap. Nothing is invented. The assembler is idempotent: re-running it on the
same inputs reproduces the file byte for byte.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_protocol import ENGINE_CONSTANTS  # noqa: E402

SEVEN_KEYS = [
    "hypothesis_and_variables",
    "controls_and_readouts",
    "equipment_materials_and_samples",
    "time_booking_labor_and_cost",
    "parameter_ranges_and_domains",
    "risks_exceptions_and_fallbacks",
    "ethics_and_safety",
]

AREA_KINDS = {
    "hypothesis_and_variables": set(),
    "controls_and_readouts": {"control", "readout"},
    "equipment_materials_and_samples": {"equipment", "resource", "material", "sample"},
    "time_booking_labor_and_cost": {"cost", "deadline", "booking", "time", "runs"},
    "parameter_ranges_and_domains": {"scientific", "parameter", "domain"},
    "risks_exceptions_and_fallbacks": {"risk"},
    "ethics_and_safety": {"ethics", "safety"},
}


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# assessment helpers
# ---------------------------------------------------------------------------
def open_confirmation_items(model: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item for item in model.get("confirmation_items", [])
        if str(item.get("state", "open")).lower() != "closed"
        and str(item.get("state", "open")).lower() != "not_applicable"
    ]


def decision_for(
    hard_failures: list[dict[str, Any]],
    unknowns: list[dict[str, Any]],
    conditionals: list[dict[str, Any]],
) -> str:
    if hard_failures:
        return "infeasible"
    if unknowns:
        return "indeterminate"
    if conditionals and ENGINE_CONSTANTS["open_confirmation_is_pre_start_condition"]:
        return "conditionally_feasible"
    return "feasible"


def area_artifacts(model: dict[str, Any]) -> dict[str, list[str]]:
    """Which declared artifact carries each of the seven review areas."""
    goal = model.get("goal", {})
    return {
        "hypothesis_and_variables": [
            name for name, value in (
                ("research_goal.goal_statement", goal.get("goal_statement")),
                ("research_goal.estimand", goal.get("estimand")),
                ("research_goal.primary_comparison", goal.get("primary_comparison")),
                ("research_goal.claim_scope", goal.get("claim_scope")),
                ("variables", model.get("variables", [])),
            ) if value
        ],
        "controls_and_readouts": [
            name for name, value in (
                ("controls", model.get("controls", [])),
                ("readouts", model.get("readouts", [])),
            ) if value
        ],
        "equipment_materials_and_samples": [
            name for name, value in (
                ("equipment", model.get("equipment", [])),
                ("budget_items", (model.get("budget") or {}).get("items", [])),
            ) if value
        ],
        "time_booking_labor_and_cost": [
            name for name, value in (
                ("schedule", model.get("schedule", {})),
                ("budget_items", (model.get("budget") or {}).get("items", [])),
                ("steps", (model.get("steps") or {}).get("template", [])),
            ) if value
        ],
        "parameter_ranges_and_domains": [
            name for name, value in (
                ("variables", model.get("variables", [])),
                ("derived", model.get("derived", [])),
            ) if value
        ],
        "risks_exceptions_and_fallbacks": (
            ["risks"] if model.get("risks") else []
        ),
        "ethics_and_safety": (
            ["confirmation_items"] if open_confirmation_items(model) else []
        ),
    }


def seven_area_review(
    model: dict[str, Any],
    checks: list[dict[str, Any]],
    artifacts: dict[str, list[str]],
    domain_attributions: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for area in SEVEN_KEYS:
        rows: list[dict[str, Any]] = []
        kinds = AREA_KINDS[area]
        for check in checks:
            if check.get("kind") in kinds:
                rows.append({
                    "check_id": check.get("id") or check.get("check_id"),
                    "kind": check.get("kind"),
                    "state": check.get("state"),
                    "reason": check.get("reason"),
                })
        if area == "parameter_ranges_and_domains":
            for item in (domain_attributions or []):
                rows.append({
                    "check_id": item.get("check_id") or item.get("failing_check"),
                    "kind": item.get("kind") or "parameter",
                    "state": "unknown",
                    "reason": item.get("reason") or item.get("attribution_note"),
                    "field": item.get("field"),
                    "offending_value": item.get("offending_value"),
                })
        for artifact in artifacts.get(area, []):
            rows.append({
                "artifact": artifact,
                "state": "pass",
                "reason": (
                    f"the model declares {artifact}; presence is checked, and the "
                    "scientific content of it is graded by the case's own rubric"
                ),
            })
        if not rows:
            rows.append({
                "state": "unknown",
                "reason": (
                    f"the model declares no numeric check and no artifact for the "
                    f"{area} area; silence is unknown, never pass"
                ),
            })
        out[area] = rows
    return out


def area_state(rows: list[dict[str, Any]]) -> str:
    states = [row.get("state") for row in rows]
    if "fail" in states:
        return "fail"
    if "unknown" in states:
        return "unknown"
    return "pass"


def build_assessment(
    model: dict[str, Any],
    catalog: dict[str, dict[str, Any]] | None = None,
    *,
    plan_id: str,
    version: str,
    label: str | None,
    status: str,
    values: dict[str, Any] | None,
    derived: dict[str, Any] | None,
    checks: list[dict[str, Any]] | None,
    attribution: list[dict[str, Any]] | None,
    offending_field: str | None = None,
    evaluation_error: str | None = None,
    evidence_ids: list[str] | None = None,
    claims: list[str] | None = None,
    schedule: dict[str, Any] | None = None,
    artifacts: dict[str, list[str]] | None = None,
    rubrics: list[dict[str, Any]] | None = None,
    state_id: str | None = None,
    selection_rules: list[str] | None = None,
    objective: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks = list(checks or [])
    unresolved = status in ('unknown','indeterminate','engine_error') or bool(evaluation_error)
    domain_already_explains = any((item.get('check_id') or item.get('failing_check')) in ('DOMAIN-MEMBERSHIP','DOMAIN-COMPLETENESS') for item in attribution or [])
    if unresolved and not domain_already_explains and not any(c.get('state') == 'unknown' for c in checks):
        checks.append({
            "id": "DERIVED-EVALUATION",
            "expression": "every declared derived quantity is evaluable",
            "kind": "parameter",
            "state": "unknown",
            "reason": evaluation_error or (
                "the engine reported this version as unknown without a failing check; "
                "unknown is never satisfied and is never relabelled feasible"
            ),
            "evidence_ids": evidence_ids or [],
        })
    attribution = attribution or []
    catalog = catalog or {}
    artifacts = artifacts or area_artifacts(model)
    conditionals = open_confirmation_items(model)
    domain_attributions = [
        item for item in attribution
        if (item.get("check_id") or item.get("failing_check"))
        in {"DOMAIN-MEMBERSHIP", "DOMAIN-COMPLETENESS"}
    ]

    def enrich(item: dict[str, Any]) -> dict[str, Any]:
        check_id = item.get("check_id") or item.get("failing_check")
        spec = (catalog or {}).get(check_id) or {}
        return {
            "check_id": check_id,
            "kind": item.get("kind") or spec.get("kind"),
            "requirement": spec.get("requirement") or item.get("requirement"),
            "expression": spec.get("expression") or item.get("expression"),
            "field": spec.get("field") or item.get("field"),
            "offending_value": item.get("offending_value"),
            "limit": item.get("limit"),
            "slack": item.get("slack"),
            "unit": spec.get("unit") or item.get("unit"),
            "reason": item.get("reason") or item.get("attribution_note") or (
                "the requirement this check encodes is violated under the cited evidence"
            ),
            "evidence_ids": spec.get("evidence_ids", []) or item.get("evidence_ids", []),
        }

    hard_failures = [
        enrich(item)
        for item in attribution
        if (item.get("check_id") or item.get("failing_check"))
        not in {"DOMAIN-MEMBERSHIP", "DOMAIN-COMPLETENESS"}
    ]
    unknowns = []
    for item in domain_attributions:
        enriched = enrich(item)
        unknowns.append({
            "check_id": enriched["check_id"],
            "kind": enriched["kind"] or "parameter",
            "requirement": enriched["requirement"] or (
                "every value used by a version must belong to the declared finite domain"
            ),
            "reason": enriched["reason"],
            "field": enriched["field"],
            "offending_value": enriched["offending_value"],
            "evidence_ids": enriched["evidence_ids"],
        })
    for check in checks:
        if check.get("state") == "unknown":
            unknowns.append({
                "check_id": check.get("id"),
                "kind": check.get("kind"),
                "requirement": check.get("expression"),
                "reason": check.get("reason"),
                "evidence_ids": check.get("evidence_ids", []),
            })
    if domain_attributions and not unknowns:
        unknowns.append({
            "check_id": "DOMAIN-MEMBERSHIP",
            "kind": "parameter",
            "reason": f"the version does not state {offending_field}",
        })

    # If a failed check was not copied to attribution, it still blocks release.
    seen_failures = {item.get('check_id') for item in hard_failures}
    for check in checks:
        if check.get('state') == 'fail' and check.get('id') not in seen_failures and check.get('kind') != 'soft':
            hard_failures.append(enrich(dict(check, check_id=check.get('id'))))
            seen_failures.add(check.get('id'))
    decision = decision_for(hard_failures, unknowns, conditionals)
    areas = seven_area_review(model, checks, artifacts, domain_attributions)
    area_states = {area: area_state(rows) for area, rows in areas.items()}

    rubric_matrix = [
        {
            "rubric_id": rubric.get("rubric_id"),
            "area": rubric.get("area") or "hypothesis_and_variables",
            "state": area_states.get(rubric.get("area") or "hypothesis_and_variables", "unknown"),
        }
        for rubric in (rubrics or [])
    ]

    return {
        "plan_id": plan_id,
        "version": version,
        "label": label,
        "origin": "supplied_candidate_plan" if plan_id.startswith("P-") else "generated_from_goal",
        "revision_state": state_id or "base",
        "case_candidate_status": status,
        "decision": decision,
        "hard_failures": hard_failures,
        "unresolved_hard_checks": unknowns,
        "selected_values": values or {},
        "declared_claims": claims or [],
        "objective": objective,
        "schedule_check": (
            {
                "completion": (schedule or {}).get("completion"),
                "slack_days": (schedule or {}).get("slack_days"),
                "verdict": (schedule or {}).get("verdict"),
                "reason": (schedule or {}).get("reason"),
            }
            if schedule else None
        ),
        "checks": checks,
        "selection_rules": selection_rules,
        "rubric_matrix": rubric_matrix,
        "seven_area_review": areas,
        "calculations": [
            {
                "name": name,
                "expression": entry.get("expression"),
                "value": entry.get("value"),
                "unit": entry.get("unit"),
                "evidence_ids": entry.get("evidence_ids", []),
            }
            for name, entry in (derived or {}).items()
        ],
        "risk_ids": [r.get("risk_id") for r in model.get("risks", [])],
        "confirmation_item_ids": [c.get("item_id") for c in model.get("confirmation_items", [])],
        "open_confirmation_item_ids": [c.get("item_id") for c in conditionals],
        "risks_and_exceptions": "see result.risks_and_exceptions (same records, not repeated per version)",
        "evidence_ids": evidence_ids or [],
    }


# ---------------------------------------------------------------------------
# main assembly
# ---------------------------------------------------------------------------
def assemble(
    case: dict[str, Any], model: dict[str, Any], trace: dict[str, Any]
) -> dict[str, Any]:
    case_id = (
        (case or {}).get("case_id")
        or (case or {}).get("id")
        or model.get("case_id")
        or trace.get("case_id")
    )
    rubrics = (case or {}).get("public_rubrics") or []
    artifacts = area_artifacts(model)
    conditionals = open_confirmation_items(model)
    catalog = {
        row.get("check_id"): row for row in (trace.get("constraint_catalog") or [])
    }
    domain_ids = {"DOMAIN-MEMBERSHIP", "DOMAIN-COMPLETENESS"}
    catalog.setdefault("DOMAIN-MEMBERSHIP", {
        "check_id": "DOMAIN-MEMBERSHIP",
        "kind": "parameter",
        "requirement": (
            "every value a version uses must belong to the declared finite domain; an "
            "out-of-domain value is indeterminate and is never snapped into range"
        ),
        "expression": "value in declared_values",
        "field": None,
        "unit": None,
        "evidence_ids": [],
    })
    catalog.setdefault("DOMAIN-COMPLETENESS", {
        "check_id": "DOMAIN-COMPLETENESS",
        "kind": "parameter",
        "requirement": (
            "every declared variable must be stated by the version; a missing value may "
            "not be borrowed from another version"
        ),
        "expression": "all declared variables are present",
        "field": None,
        "unit": None,
        "evidence_ids": [],
    })
    uncertainties: list[dict[str, Any]] = []
    contract_gaps: list[str] = []

    assessments: list[dict[str, Any]] = []
    for item in trace.get("supplied_version_assessments", []):
        assessments.append(build_assessment(
            model,
            catalog,
            plan_id=item.get("plan_id"),
            version=item.get("version"),
            label=item.get("label"),
            status=item.get("status"),
            values=item.get("values"),
            derived=item.get("derived"),
            checks=item.get("checks"),
            attribution=item.get("attribution"),
            offending_field=item.get("offending_field"),
            evaluation_error=item.get("error"),
            evidence_ids=item.get("evidence_ids"),
            claims=item.get("claims"),
            schedule=item.get("schedule"),
            artifacts=artifacts,
            rubrics=rubrics,
        ))

    def add_generated(items: list[dict[str, Any]], state_id: str) -> None:
        for item in items:
            assessments.append(build_assessment(
                model,
                catalog,
                plan_id=item.get("plan_id"),
                version=item.get("version"),
                label="generated from the research goal",
                status=item.get("status"),
                values=item.get("values"),
                derived=item.get("derived"),
                checks=item.get("checks"),
                attribution=[],
                evidence_ids=item.get("evidence_ids"),
                schedule=item.get("schedule"),
                artifacts=artifacts,
                rubrics=rubrics,
                state_id=state_id,
                selection_rules=item.get("selection_rules"),
                objective=item.get("objective"),
            ))

    add_generated(trace.get("generated_versions", []), "base")

    revision_summary = []
    for revision in trace.get("revisions", []):
        for item in revision.get("supplied_version_assessments", []):
            assessments.append(build_assessment(
                model,
                {**catalog, **{r.get("check_id"): r for r in (revision.get("constraint_catalog") or [])}},
                plan_id=item.get("plan_id"),
                version=item.get("version"),
                label=item.get("label"),
                status=item.get("status"),
                values=item.get("values"),
                derived=item.get("derived"),
                checks=item.get("checks"),
                attribution=item.get("attribution"),
                offending_field=item.get("offending_field"),
                evaluation_error=item.get("error"),
                evidence_ids=item.get("evidence_ids"),
                claims=item.get("claims"),
                schedule=item.get("schedule"),
                artifacts=artifacts,
                rubrics=rubrics,
                state_id=revision.get("state_id"),
            ))
        add_generated(revision.get("generated_versions", []), revision.get("state_id"))
        revision_summary.append({
            "state_id": revision.get("state_id"),
            "applied_changes": revision.get("applied_changes"),
            "feasible_before": revision.get("effect_on_conclusion_scope", {}).get("feasible_before"),
            "feasible_after": revision.get("effect_on_conclusion_scope", {}).get("feasible_after"),
            "scope_state": revision.get("effect_on_conclusion_scope", {}).get("state"),
            "effect_on_conclusion_scope": revision.get("effect_on_conclusion_scope", {}).get("summary"),
            "generated_versions": [
                {
                    "plan_id": g.get("plan_id"),
                    "version": g.get("version"),
                    "values": g.get("values"),
                    "schedule": g.get("schedule"),
                }
                for g in revision.get("generated_versions", [])
            ],
        })

    # ---- eligible plans and recommendation --------------------------------
    eligible = [
        a for a in assessments
        if a["revision_state"] == "base" and a["decision"] in {"feasible", "conditionally_feasible"}
    ]
    generated_eligible = [a for a in eligible if a["origin"] == "generated_from_goal"]
    recommended: dict[str, Any] | None = None
    if generated_eligible:
        best = generated_eligible[0]
        recommended = {
            "plan_id": best["plan_id"],
            "version": best["version"],
            "origin": best["origin"],
            "decision": best["decision"],
            "selected_parameters": best["selected_values"],
            "selection_basis": (
                "Highest-ranked feasible combination under the published selection order "
                f"{(model.get('generation') or {}).get('selection', ENGINE_CONSTANTS['selection_order'])}; "
                "the ranking is arithmetic over the declared finite domain, not a measurement"
            ),
            "derived_totals": {
                c["name"]: {"value": c["value"], "unit": c["unit"]} for c in best["calculations"]
            },
            "schedule_check": best["schedule_check"],
            "decision_scope": (
                "Arithmetic and source feasibility under a prospective organizer term; not a "
                "booking, an approval, a vendor quote, or an experimental result."
            ),
            "open_conditions": [c.get("item_id") for c in conditionals],
        }

    # ---- protocol steps ---------------------------------------------------
    steps = trace.get("steps", [])
    blocking_items = [c.get("item_id") for c in conditionals]
    # ---- early partial write contract -------------------------------------
    result: dict[str, Any] = {
        "review_scope": {
            "case_version": (case or {}).get("case_version"),
            "contract_id": (case or {}).get("contract_id"),
            "task": (case or {}).get("task"),
            "versions_assessed": [
                {"plan_id": a["plan_id"], "version": a["version"], "decision": a["decision"]}
                for a in assessments
            ],
            "generation_enabled": bool((model.get("generation") or {}).get("enabled", True)),
            "revision_states": [r.get("state_id") for r in trace.get("revisions", [])],
            "output_contract_interpretation": (
                (case or {}).get("output_contract", {}).get("note")
                or "preserve every case-required field; this result is additive only"
            ),
        },
        "coverage": {
            "case_public_rubrics_supplied": bool(rubrics),
            "rubric_ids": [r.get("rubric_id") for r in rubrics],
            "generic_checks": "resources/checklist.md F01-F16",
            "note": (
                "When the case supplies its own public rubrics, those ids, labels, "
                "requirements and thresholds are reproduced unchanged and mapped at the "
                "area granularity the case declares; the generic checklist is only a "
                "coverage map."
                if rubrics else
                "The case supplies no public rubric list, so the generic 16 checks in "
                "resources/checklist.md are applied and clearly labelled supplemental."
            ),
            "seven_areas_covered": SEVEN_KEYS,
            "rubric_definitions": [
                {
                    "rubric_id": r.get("rubric_id"),
                    "label": r.get("label"),
                    "requirement": r.get("requirement"),
                    "area": r.get("area"),
                }
                for r in rubrics
            ],
        },
        "source_register": [
            {
                "evidence_id": s.get("evidence_id"),
                "source_type": s.get("source_type"),
                "title": s.get("title"),
                "version": s.get("version"),
                "locator": s.get("locator"),
                "quote_or_value": s.get("quote_or_value"),
                "supports": s.get("supports", []),
                "interpretation": s.get("interpretation"),
            }
            for s in model.get("sources", [])
        ],
        "problem_formulation": {
            "goal": model.get("goal", {}),
            "variables": model.get("variables", []),
            "controls": model.get("controls", []),
            "readouts": model.get("readouts", []),
            "equipment": model.get("equipment", []),
            "objective": model.get("objectives", []),
            "required_validation": model.get("required_validation", {}),
            "validation_charge": trace.get("validation_charge", {}),
        },
        "domain": trace.get("domain", {}),
        "generation": {
            "rule": (model.get("generation") or {}).get("rule"),
            "selection_order": (model.get("generation") or {}).get(
                "selection", ENGINE_CONSTANTS["selection_order"]
            ),
            "max_generated_versions": (model.get("generation") or {}).get(
                "max_generated_versions", ENGINE_CONSTANTS["max_generated_versions_default"]
            ),
            "generated_versions": [
                {
                    "plan_id": g.get("plan_id"),
                    "version": g.get("version"),
                    "values": g.get("values"),
                    "objective": g.get("objective"),
                    "schedule": g.get("schedule"),
                    "source_candidate_id": g.get("source_candidate_id"),
                    "evidence_ids": g.get("evidence_ids", []),
                }
                for g in trace.get("generated_versions", [])
            ],
            "stop_decision": trace.get("stop_decision", {}),
        },
        "revision": {
            "rule": ENGINE_CONSTANTS["revision_rule"],
            "change_record": trace.get("change_record", []),
            "states": revision_summary,
            "recommendation_after_last_state": (
                "none"
                if not any(
                    a["revision_state"] == revision_summary[-1]["state_id"]
                    and a["decision"] in {"feasible", "conditionally_feasible"}
                    for a in assessments
                )
                else "available"
            ) if revision_summary else "not_applicable",
        },
        "constraint_catalog": trace.get("constraint_catalog", []),
        "feasibility": {
            "cartesian_size": trace.get("feasibility_summary", {}).get("cartesian_size"),
            "counts": trace.get("feasibility_summary", {}).get("counts"),
            "failing_check_histogram": trace.get("feasibility_summary", {}).get(
                "failing_check_histogram", {}
            ),
            "rejection_ledger_sample": trace.get("rejection_ledger", [])[:20],
            "unknown_ledger": trace.get("unknown_ledger", []),
            "interpretation_limit": (
                "Arithmetic feasibility under the encoded prospective constraints; not "
                "experimental validation, a held booking, a vendor quote, or an approval."
            ),
        },
        "cost_and_time": trace.get("cost_and_time", {}),
        "sensitivity": {
            "parameter_intervals": trace.get("parameter_intervals", {}),
            "measurement_resolution": {
                "declared": (model.get("readouts") or [{}])[0].get("acceptance_rule"),
                "note": (
                    "the engine reports admissible declared values and their extreme "
                    "endpoints; it never interpolates between declared values"
                ),
            },
        },
        "plan_assessments": assessments,
        "comparison": {
            "hard_gate_summary": [
                {
                    "plan_id": a["plan_id"],
                    "version": a["version"],
                    "decision": a["decision"],
                    "hard_failure_count": len(a["hard_failures"]),
                    "unresolved_count": len(a["unresolved_hard_checks"]),
                    "failing_checks": [f["check_id"] for f in a["hard_failures"]],
                }
                for a in assessments
            ],
            "eligible_plans": [
                {"plan_id": a["plan_id"], "version": a["version"], "decision": a["decision"]}
                for a in eligible
            ],
            "tie_break_application": (
                "Only plans without a hard failure are compared, using the published "
                f"selection order {ENGINE_CONSTANTS['selection_order']}; a hard failure is "
                "never averaged away and a near miss is never relabelled feasible."
            ),
        },
        "recommended_plan": recommended,
        "recommendation_after_revision": (
            revision_summary[-1] if revision_summary else None
        ),
        "conditions_to_start": [
            {
                "condition_id": c.get("item_id"),
                "category": c.get("category"),
                "question": c.get("question"),
                "role": c.get("role"),
                "required_artifact": c.get("required_artifact"),
                "due_before": c.get("due_before"),
                "consequence_if_unresolved": c.get("consequence_if_unresolved"),
                "state": c.get("state", "open"),
                "evidence_ids": c.get("evidence_ids", []),
            }
            for c in conditionals
        ],
        "execution_ready_protocol": {
            "state": "conditional" if recommended else "blocked",
            "blocking_items": blocking_items,
            "steps": steps,
            "note": (
                "Steps come from the transcribed step template, ordered by their declared "
                "dependency chain. A step is executable only when every confirmation item "
                "gated on it is closed; nothing unconfirmed is written as an approved fact."
            ),
        },
        "confirmation_items": [
            {
                "item_id": c.get("item_id"),
                "category": c.get("category"),
                "question": c.get("question"),
                "role": c.get("role"),
                "required_artifact": c.get("required_artifact"),
                "due_before": c.get("due_before"),
                "consequence_if_unresolved": c.get("consequence_if_unresolved"),
                "state": c.get("state", "open"),
                "evidence_ids": c.get("evidence_ids", []),
            }
            for c in model.get("confirmation_items", [])
        ],
        "risks_and_exceptions": model.get("risks", []),
        "change_record": trace.get("change_record", []),
    }

    # ---- evidence ---------------------------------------------------------
    evidence = []
    for s in model.get("sources", []):
        locator = s.get("locator") or ""
        evidence.append({
            "evidence_id": s.get("evidence_id"),
            "source_type": s.get("source_type"),
            "source_path": locator.split("#")[0] if locator else (case or {}).get("case_path"),
            "source_version": s.get("version"),
            "locator": locator,
            "quote_or_value": s.get("quote_or_value"),
            "supports": s.get("supports", []),
            "interpretation": s.get("interpretation"),
            "title": s.get("title"),
        })

    cost = trace.get("cost_and_time", {})
    if cost.get("available"):
        for name, entry in (cost.get("derived_totals") or {}).items():
            evidence.append({
                "evidence_id": f"EV-CALC-{name.upper().replace('_', '-')}",
                "source_type": "derived_calculation",
                "source_path": "eval/generate_protocol.py",
                "source_version": ENGINE_CONSTANTS["engine_version"],
                "locator": f"trace.cost_and_time.derived_totals.{name}",
                "quote_or_value": f"{entry.get('value')} {entry.get('unit') or ''}".strip(),
                "supports": ["comparison.tie_break_application", "recommended_plan.derived_totals"],
                "interpretation": (
                    "Transparent arithmetic over case-cited quantities; it proves only "
                    "arithmetic under the encoded prospective constraints."
                ),
            })

    # ---- uncertainties ----------------------------------------------------
    if not rubrics:
        uncertainties.append({
            "id": "U-RUBRIC",
            "description": "The case supplied no public rubric list.",
            "affected_plans": [],
            "affected_checks": [],
            "resolution_needed": (
                "if the case supplies its own rubric ids, reproduce them unchanged instead "
                "of the generic resources/checklist.md map"
            ),
        })
    if conditionals:
        uncertainties.append({
            "id": "U-CONFIRM",
            "description": (
                f"{len(conditionals)} confirmation item(s) remain open: "
                + ", ".join(c.get("item_id", "") for c in conditionals)
            ),
            "affected_plans": [f"{a['plan_id']}/{a['version']}" for a in eligible],
            "affected_checks": [c.get("item_id") for c in conditionals],
            "resolution_needed": (
                "each confirmation item names the qualified role and the artifact that closes it"
            ),
        })
    unknown_versions = [a for a in assessments if a["decision"] == "indeterminate"]
    if unknown_versions:
        uncertainties.append({
            "id": "U-UNKNOWN",
            "description": (
                f"{len(unknown_versions)} version(s) are indeterminate: "
                + ", ".join(f"{a['plan_id']}/{a['version']}" for a in unknown_versions)
            ),
            "affected_plans": [f"{a['plan_id']}/{a['version']}" for a in unknown_versions],
            "affected_checks": ["DOMAIN-MEMBERSHIP"],
            "resolution_needed": (
                "an in-domain alternative value from the case, or an explicit case statement "
                "that the domain may be expanded"
            ),
        })
    for revision in revision_summary:
        if revision.get("scope_state") == "scope_closed":
            uncertainties.append({
                "id": f"U-SCOPE-{revision.get('state_id')}",
                "description": (
                    f"revision state {revision.get('state_id')} closes the feasible set "
                    f"({revision.get('feasible_before')} -> {revision.get('feasible_after')}): "
                    f"{revision.get('effect_on_conclusion_scope')}"
                ),
                "affected_plans": [f"{a['plan_id']}/{a['version']}" for a in eligible],
                "affected_checks": [
                    c.get("change_id") for c in (revision.get("applied_changes") or [])
                ],
                "resolution_needed": (
                    "a revised organizer term (a released slot, a relaxed deadline, or a "
                    "re-justified binding check) before any conclusion is claimed"
                ),
            })
    uncertainties.append({
        "id": "U-PROSPECTIVE",
        "description": (
            "Every resource, price, booking, capacity and validation term used here is a "
            "prospective organizer planning term."
        ),
        "affected_plans": [f"{a['plan_id']}/{a['version']}" for a in assessments],
        "affected_checks": ["R05", "R10", "R11"],
        "resolution_needed": (
            "a released booking, a held lot, or a signed approval before any of it is "
            "written as an actual commitment"
        ),
    })

    if trace.get("status") == "engine_error":
        status = "failed"
        uncertainties.append({
            "id": "U-ENGINE",
            "description": "the engine reported a transcription error: "
            + json.dumps(trace.get("errors", []), ensure_ascii=False),
            "affected_plans": [],
            "affected_checks": [],
            "resolution_needed": "repair the model transcription; no constraint was relaxed",
        })
    elif recommended is None:
        status = "cannot_determine" if unknown_versions else "partial"
    elif unknown_versions:
        status = "partial"
    else:
        status = "success"

    contract_required = (case or {}).get("output_contract", {}).get("required") or []
    top_level = {
        "case_id": case_id,
        "contract_id": (case or {}).get("contract_id"),
        "notice": (case or {}).get("notice"),
        "result": result,
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
        "contract_conformance": {
            "required_fields_from_case": contract_required,
            "required_fields_present": [f for f in contract_required if f in {
                "case_id", "contract_id", "result", "evidence", "status", "uncertainties",
            }],
            "missing": [f for f in contract_required if f not in {
                "case_id", "contract_id", "result", "evidence", "status", "uncertainties",
            }],
            "additive_fields_note": (
                "the case contract allows additive fields; every additional field here is "
                "computed from the model and the engine trace and is named in the "
                "problem formulation or the seven-area review"
            ),
        },
    }
    for field in contract_required:
        if field not in top_level and field not in result:
            contract_gaps.append(field)
    if contract_gaps:
        top_level["contract_conformance"]["missing"] = contract_gaps
    return top_level


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", type=Path)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        model = load(args.model)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        payload = {
            "case_id": None,
            "result": {},
            "evidence": [],
            "status": "failed",
            "uncertainties": [{
                "id": "U-MODEL",
                "description": f"cannot read the model: {exc}",
                "affected_plans": [],
                "affected_checks": [],
                "resolution_needed": "write the model as UTF-8 JSON",
            }],
        }
        args.output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"cannot read model: {exc}", file=sys.stderr)
        return 0

    case: dict[str, Any] = {}
    if args.case and args.case.exists():
        try:
            case = load(args.case)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"note: case unreadable ({exc}); assembling from the model alone", file=sys.stderr)

    trace: dict[str, Any] = {}
    if args.trace and args.trace.exists():
        try:
            trace = load(args.trace)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"note: trace unreadable ({exc}); assembling from the model alone", file=sys.stderr)

    payload = assemble(case, model, trace)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {args.output}: status={payload['status']} "
        f"assessments={len(payload['result'].get('plan_assessments', []))} "
        f"evidence={len(payload['evidence'])} uncertainties={len(payload['uncertainties'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
