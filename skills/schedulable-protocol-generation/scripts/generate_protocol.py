#!/usr/bin/env python3
"""Source-grounded protocol generation and revision engine.

Reads ONE transcription artifact (the protocol model) and produces a deterministic
trace that:

1. evaluates every parameter combination in the declared finite domain with exact
   Decimal arithmetic (reusing `finite_domain_solver.SafeEvaluator`);
2. attributes every rejected combination to a named hard check with the offending
   value, the limit and the unrounded slack;
3. assesses each supplied candidate plan version on exactly the same model;
4. generates new schedulable plan versions from the research goal by pruning the
   declared domain to the values that satisfy the sourced scientific / equipment /
   control / budget / deadline checks;
5. applies each declared term change (price, capacity, booking, availability) to a
   labelled derived state, recomputes every affected check, and records the reason
   and the effect on the conclusion scope.

The engine is advisory. It never rejects an input, never raises on a valid model,
always writes a trace and always exits 0. A transcription error is reported inside
the trace with `status: "engine_error"` and a repair hint.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from finite_domain_solver import ModelError, SafeEvaluator, to_decimal  # noqa: E402

# ---------------------------------------------------------------------------
# SINGLE CONSTANT SOURCE. SKILL.md embeds an identical JSON block and
# resources/engine-constants.md explains every entry. `precheck.py
# --check-constants` fails the package self-test if the three ever differ.
# ---------------------------------------------------------------------------
ENGINE_CONSTANTS: dict[str, Any] = {
    "engine": "source-grounded-protocol-engine",
    "engine_version": "1.0.0",
    "max_cartesian_combinations": 200000,
    "max_stored_candidates": 2000,
    "max_generated_versions_default": 3,
    "max_generated_versions_cap": 10,
    "max_revision_states": 10,
    "decimal_precision_digits": 28,
    "power_exponent_safe_bound": 32,
    "objective_power_policy": "integer_exponents_only_use_sqrt",
    "evaluation_error_policy": "candidate_status_unknown_never_fail",
    "unknown_is_not_satisfied": True,
    "hard_gate_dominates_preference": True,
    "candidate_statuses": ["feasible", "infeasible", "unknown", "indeterminate"],
    "plan_decisions": ["feasible", "conditionally_feasible", "infeasible", "indeterminate"],
    "case_statuses": ["success", "partial", "cannot_determine", "failed"],
    "check_states": ["pass", "fail", "unknown", "not_applicable"],
    "resource_states": [
        "available", "bookable", "procurement_required",
        "outsourcable", "unavailable", "unknown",
    ],
    "selection_order": [
        "higher_objective", "lower_cost", "lower_runs", "lower_candidate_index",
    ],
    "normalisation_rule": "min_max_fixed_by_first_pass_scale",
    "schedule_rule": "topological_order_earliest_slot_forward",
    "revision_rule": "append_new_label_never_mutate_assessed_version",
    "decision_mapping_rule": "infeasible_then_indeterminate_then_conditionally_feasible_then_feasible",
    "open_confirmation_is_pre_start_condition": True,
    "budget_item_constraint_prefix": "BUD-",
    "deadline_constraint_id_default": "C-DEADLINE",
    "report_decimal_places": 10,
    "resource_guard_trials": 3,
    "resource_guard_wall_bound_seconds": 20.0,
    "resource_guard_rss_bound_bytes": 268435456,
    "precheck_wall_bound_seconds": 1.0,
}

ENGINE = ENGINE_CONSTANTS["engine"]
ENGINE_VERSION = ENGINE_CONSTANTS["engine_version"]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def short(value: Decimal) -> str:
    """Readability only: thresholds were already tested on the unrounded value."""
    places = ENGINE_CONSTANTS["report_decimal_places"]
    quant = Decimal(1).scaleb(-places)
    text = format(value.quantize(quant) if value == value else value, "f")
    text = text.rstrip("0").rstrip(".") or "0"
    return text


def dump(value: Any) -> Any:
    if isinstance(value, Decimal):
        return short(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M")
    if isinstance(value, dict):
        return {k: dump(v) for k, v in value.items()}
    if isinstance(value, list):
        return [dump(v) for v in value]
    return value


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def parse_dt(text: str) -> datetime:
    cleaned = str(text).strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    raise ModelError(f"unparseable datetime: {text!r}")


def eval_expr(expr: str, env: dict[str, Any]) -> Any:
    return SafeEvaluator(env).evaluate(expr)


# ---------------------------------------------------------------------------
# model normalisation
# ---------------------------------------------------------------------------
def normalise_model(model: dict[str, Any]) -> dict[str, Any]:
    """Fill the documented defaults so the engine never invents anything."""
    out = json.loads(json.dumps(model))
    out.setdefault("model_id", "unnamed-protocol-model")
    out.setdefault("case_id", out.get("case_id"))
    out.setdefault("variables", [])
    out.setdefault("constants", {})
    out.setdefault("derived", [])
    out.setdefault("hard_constraints", [])
    out.setdefault("objectives", [])
    out.setdefault("budget", {"items": []})
    out.setdefault("controls", [])
    out.setdefault("readouts", [])
    out.setdefault("equipment", [])
    out.setdefault("risks", [])
    out.setdefault("confirmation_items", [])
    out.setdefault("sources", [])
    out.setdefault("supplied_versions", [])
    out.setdefault("revision", [])
    out.setdefault("goal", {})
    out.setdefault("required_validation", {})
    out.setdefault("generation", {})
    out.setdefault("schedule", {})
    out.setdefault("steps", {"template": []})
    return out


def variable_names(model: dict[str, Any]) -> list[str]:
    return [v["name"] for v in model["variables"]]


def declared_domains(model: dict[str, Any]) -> dict[str, list[Decimal]]:
    return {v["name"]: [to_decimal(x) for x in v["values"]] for v in model["variables"]}


def budget_constraints(model: dict[str, Any]) -> list[dict[str, Any]]:
    prefix = ENGINE_CONSTANTS["budget_item_constraint_prefix"]
    out = []
    for item in model["budget"].get("items", []):
        quantity = item.get("quantity")
        limit = item.get("limit")
        if quantity is None or limit is None:
            continue
        expr = f"{quantity} <= {limit}"
        out.append({
            "id": item.get("id") or f"{prefix}{quantity}",
            "expression": expr,
            "kind": item.get("kind", "budget"),
            "field": quantity,
            "limit_expression": str(limit),
            "slack_expression": f"({limit}) - ({quantity})",
            "requirement": item.get("requirement", f"{quantity} <= {limit}"),
            "unit": item.get("unit"),
            "evidence_ids": item.get("evidence_ids", []),
            "synthetic": True,
        })
    return out


def all_constraints(model: dict[str, Any]) -> list[dict[str, Any]]:
    return list(model["hard_constraints"]) + budget_constraints(model)


# ---------------------------------------------------------------------------
# schedule
# ---------------------------------------------------------------------------
def compute_schedule(model: dict[str, Any], env: dict[str, Any]) -> dict[str, Any]:
    """Dependency-aware forward schedule from the earliest released slot.

    Published rule (schedule_rule): the steps in `steps.template` are ordered by
    their declared `depends_on` chain, then runs are placed on allowed weekdays
    at `runs_per_day` slots per day starting at `earliest_slot`.
    """
    schedule = model.get("schedule") or {}
    template = (model.get("steps") or {}).get("template", [])
    result: dict[str, Any] = {
        "rule": ENGINE_CONSTANTS["schedule_rule"],
        "steps": [],
        "total_hours": "0",
        "instrument_hours": "0",
        "slots_needed": None,
        "completion": None,
        "deadline": schedule.get("deadline"),
        "slack_days": None,
        "verdict": "unknown",
        "reason": None,
    }

    hours = Decimal(0)
    instrument = Decimal(0)
    order: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for step in template:
        sid = step.get("step_id")
        if sid:
            by_id[sid] = step
    seen: set[str] = set()

    def visit(step: dict[str, Any], trail: set[str]) -> None:
        sid = step.get("step_id", "?")
        if sid in seen or sid in trail:
            return
        pred = step.get("depends_on")
        if pred and pred in by_id:
            visit(by_id[pred], trail | {sid})
        if sid not in seen:
            seen.add(sid)
            order.append(step)

    for step in template:
        visit(step, set())

    for index, step in enumerate(order, start=1):
        dur = step.get("hours", "0")
        try:
            dur_dec = to_decimal(dur)
        except ModelError:
            dur_dec = Decimal(0)
        hours += dur_dec
        if step.get("occupies_instrument"):
            instrument += dur_dec
        result["steps"].append({
            "step_id": step.get("step_id", f"S{index}"),
            "order": index,
            "action": step.get("action", ""),
            "predecessor": step.get("depends_on"),
            "resource": step.get("resource", ""),
            "duration_hours": short(dur_dec),
            "owner": step.get("owner", ""),
            "gate": step.get("gate", ""),
            "occupies_instrument": bool(step.get("occupies_instrument")),
            "evidence_ids": step.get("evidence_ids", []),
        })
    result["total_hours"] = short(hours)
    result["instrument_hours"] = short(instrument)

    runs_expr = schedule.get("runs_expression") or "total_runs"
    deadline = schedule.get("deadline")
    if not deadline or runs_expr not in env:
        result["reason"] = (
            "schedule.deadline or the declared runs expression is missing from the model; "
            "completion cannot be computed and stays unknown"
        )
        return result

    try:
        runs = to_decimal(env[runs_expr])
        earliest = parse_dt(schedule["earliest_slot"])
    except (KeyError, ModelError) as exc:
        result["reason"] = f"schedule.earliest_slot unusable: {exc}"
        return result
    allowed = [str(d) for d in schedule.get("days", [])] or [
        "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun",
    ]
    try:
        per_day = to_decimal(schedule.get("runs_per_day", "1"))
        run_hours = (
            to_decimal(schedule.get("run_hours", "0"))
            if schedule.get("run_hours") else Decimal(0)
        )
    except ModelError as exc:
        result["reason"] = f"schedule parameters unusable: {exc}"
        return result
    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    valid_weekdays = {d for d in allowed if d in weekday_names}
    if not all(v.is_finite() for v in (runs,per_day,run_hours)) or runs>1000000 or run_hours>876000:
        result['reason']='Nonfinite or excessive scheduling request; verify run count and duration.'
        return result
    if len(valid_weekdays) and any(day not in weekday_names for day in allowed):
        result['reason']='Mixed valid and unrecognized weekday names; correct the calendar before booking.'
        return result
    if runs < 0 or runs != runs.to_integral_value():
        result["reason"] = (
            f"schedule runs expression {runs_expr!r} produced {short(runs)}; "
            "run count must be a non-negative whole number, so no run was placed"
        )
        return result
    if per_day <= 0 or per_day != per_day.to_integral_value():
        result["reason"] = (
            f"schedule.runs_per_day={short(per_day)} must be a positive whole number; "
            "no executable slot capacity can be placed"
        )
        return result
    if run_hours < 0:
        result["reason"] = (
            f"schedule.run_hours={short(run_hours)} is negative; a run cannot finish "
            "before it starts"
        )
        return result
    if not valid_weekdays:
        result["verdict"] = "fail"
        result["reason"] = (
            f"schedule.days={allowed} contains no valid weekday name from "
            f"{weekday_names}; no run can be placed (no feasible schedule)"
        )
        return result

    total_runs = int(runs)
    max_starts = int(per_day)
    duration = timedelta(hours=float(run_hours))
    if run_hours and not duration:
        result['reason']='Run duration below clock resolution.'
        return result
    slot_time = earliest.time()
    cursor = earliest
    starts: dict[Any, int] = {}
    placed = 0
    guard = 0
    guard_limit = max(4000, min(total_runs * 8 + 8, 1_000_000))
    while placed < total_runs and guard < guard_limit:
        guard += 1
        day = cursor.date()
        if day.year >= 9999 or duration >= datetime.max - cursor:
            result['reason']='Insufficient calendar range for requested schedule.'
            return result
        if weekday_names[day.weekday()] in valid_weekdays:
            day_start = datetime.combine(day, slot_time)
            if cursor < day_start:
                cursor = day_start
            if starts.get(day, 0) < max_starts:
                placed += 1
                starts[day] = starts.get(day, 0) + 1
                cursor = cursor + duration
                continue
        cursor = datetime.combine(day + timedelta(days=1), slot_time)
    if placed < total_runs:
        result["reason"] = (
            f"only {placed} of {total_runs} run(s) could be placed within the search "
            "guard; feasibility beyond this search remains unknown"
        )
        return result

    completion = cursor
    try:
        deadline_dt = parse_dt(deadline)
    except ModelError as exc:
        result["reason"] = f"schedule.deadline unusable: {exc}"
        return result

    slack = Decimal(str((deadline_dt - completion).total_seconds())) / Decimal("86400")
    result.update({
        "slots_needed": str(placed),
        "completion": completion.strftime("%Y-%m-%dT%H:%M"),
        "deadline": deadline,
        "slack_days": short(slack),
        "verdict": "pass" if completion <= deadline_dt else "fail",
        "reason": (
            f"{placed} run(s) placed from {schedule['earliest_slot']} on {allowed} "
            f"at {short(per_day)} run(s)/day; completion {completion.strftime('%Y-%m-%dT%H:%M')} "
            f"vs deadline {deadline}"
        ),
        "_completion": completion.strftime("%Y-%m-%dT%H:%M"),
        "_deadline": deadline_dt.strftime("%Y-%m-%dT%H:%M"),
        "_slack": slack,
    })
    return result


# ---------------------------------------------------------------------------
# candidate evaluation
# ---------------------------------------------------------------------------
def attribute(
    model: dict[str, Any], constraint: dict[str, Any], env: dict[str, Any]
) -> dict[str, Any]:
    """Compute offending value, limit and unrounded slack from the model itself.

    The static wording (requirement, expression, unit, evidence ids) lives once in
    the trace's `constraint_catalog`; the ledger carries only the per-combination
    numbers, so a rejection is auditable without repeating the same text 100 times.
    """
    row: dict[str, Any] = {
        "check_id": constraint.get("id"),
        "kind": constraint.get("kind"),
        "offending_value": None,
        "limit": None,
        "slack": None,
    }
    try:
        field_expr = constraint.get("field")
        if isinstance(field_expr, str) and field_expr:
            row["offending_value"] = short(to_decimal(eval_expr(field_expr, env)))
        limit_expr = constraint.get("limit_expression")
        if isinstance(limit_expr, str) and limit_expr:
            row["limit"] = short(to_decimal(eval_expr(limit_expr, env)))
        slack_expr = constraint.get("slack_expression")
        if isinstance(slack_expr, str) and slack_expr:
            row["slack"] = short(to_decimal(eval_expr(slack_expr, env)))
    except (ModelError, ArithmeticError) as exc:
        row["slack"] = None
        row["attribution_note"] = (
            f"{constraint.get('expression')} is false and its attribution could not be "
            f"computed ({exc}); slack is reported as unknown rather than guessed"
        )
    return row


def evaluate_row(
    model: dict[str, Any], values: dict[str, Decimal]
) -> dict[str, Any]:
    constants = {k: to_decimal(v) for k, v in model["constants"].items()}
    env: dict[str, Any] = dict(constants)
    env.update(values)

    row: dict[str, Any] = {
        "values": {k: v for k, v in values.items()},
        "derived": {},
        "checks": [],
        "objective": None,
        "status": "unknown",
        "failing_checks": [],
        "attribution": [],
        "schedule": None,
        "error": None,
    }
    try:
        for definition in model["derived"]:
            raw = eval_expr(definition["expression"], env)
            numeric = to_decimal(raw)
            env[definition["name"]] = numeric
            row["derived"][definition["name"]] = {
                "value": numeric,
                "unit": definition.get("unit"),
                "expression": definition["expression"],
                "evidence_ids": definition.get("evidence_ids", []),
            }
    except (ModelError, ArithmeticError) as exc:
        row["error"] = f"derived evaluation failed: {exc}"
        return row

    schedule = compute_schedule(model, env)
    row["schedule"] = schedule

    for constraint in all_constraints(model):
        try:
            outcome = eval_expr(constraint["expression"], env)
            if not isinstance(outcome, bool):
                raise ModelError(
                    f"constraint {constraint.get('id')} did not return Boolean"
                )
        except (ModelError, ArithmeticError) as exc:
            row["checks"].append({
                "id": constraint.get("id"),
                "expression": constraint.get("expression"),
                "state": "unknown",
                "reason": str(exc),
                "evidence_ids": constraint.get("evidence_ids", []),
            })
            continue
        row["checks"].append({
            "id": constraint.get("id"),
            "expression": constraint["expression"],
            "kind": constraint.get("kind"),
            "state": "pass" if outcome else "fail",
            "evidence_ids": constraint.get("evidence_ids", []),
        })
        if not outcome:
            row["failing_checks"].append(constraint.get("id"))
            row["attribution"].append(attribute(model, constraint, env))

    deadline_id = model.get("schedule", {}).get(
        "deadline_constraint_id", ENGINE_CONSTANTS["deadline_constraint_id_default"]
    )
    if schedule.get("verdict") in {"pass", "fail"}:
        row["checks"].append({
            "id": deadline_id,
            "expression": (
                f"completion {schedule['completion']} <= deadline {schedule['deadline']}"
            ),
            "kind": "deadline",
            "state": schedule["verdict"],
            "evidence_ids": model.get("schedule", {}).get("evidence_ids", []),
        })
        if schedule["verdict"] == "fail":
            row["failing_checks"].append(deadline_id)
            row["attribution"].append({
                "check_id": deadline_id,
                "kind": "deadline",
                "offending_value": schedule["completion"],
                "limit": schedule["deadline"],
                "slack": schedule["slack_days"],
                "unit": "days",
                "reason": (
                    schedule.get("reason")
                    if schedule.get("completion") is None or schedule.get("slack_days") is None
                    else (
                        f"completion {schedule['completion']} is after the deadline "
                        f"{schedule['deadline']}; signed slack {schedule['slack_days']} day(s)"
                    )
                ),
            })
    elif schedule.get("verdict") == "unknown":
        row["checks"].append({
            "id": deadline_id,
            "expression": "completion <= deadline",
            "kind": "deadline",
            "state": "unknown",
            "reason": schedule.get("reason"),
            "evidence_ids": model.get("schedule", {}).get("evidence_ids", []),
        })

    for objective in model["objectives"]:
        try:
            value = to_decimal(eval_expr(objective["expression"], env))
        except (ModelError, ArithmeticError):
            continue
        row["objective"] = {
            "id": objective.get("id", objective["expression"]),
            "expression": objective["expression"],
            "direction": objective.get("direction", "min"),
            "value": value,
            "unit": objective.get("unit"),
        }
        break

    states = [c["state"] for c in row["checks"]]
    if "fail" in states:
        row["status"] = "infeasible"
    elif "unknown" in states:
        row["status"] = "unknown"
    else:
        row["status"] = "feasible"
    return row


# ---------------------------------------------------------------------------
# state evaluation (base + each revision state)
# ---------------------------------------------------------------------------
def enumerate_state(
    model: dict[str, Any], domains: dict[str, list[Decimal]]
) -> dict[str, Any]:
    names = variable_names(model)
    size = 1
    for name in names:
        size *= len(domains[name])
    if size > ENGINE_CONSTANTS["max_cartesian_combinations"]:
        raise ModelError(
            f"domain has {size} combinations; the published ceiling is "
            f"{ENGINE_CONSTANTS['max_cartesian_combinations']}"
        )

    rows = []
    for index, combo in enumerate(itertools.product(*[domains[n] for n in names])):
        row = evaluate_row(model, dict(zip(names, combo)))
        row["candidate_id"] = index + 1
        rows.append(row)

    feasible = [r for r in rows if r["status"] == "feasible"]
    return {
        "cartesian_size": size,
        "rows": rows,
        "feasible": feasible,
        "counts": {
            "feasible": len(feasible),
            "infeasible": sum(1 for r in rows if r["status"] == "infeasible"),
            "unknown": sum(1 for r in rows if r["status"] == "unknown"),
        },
    }


def rank_feasible(model: dict[str, Any], feasible: list[dict[str, Any]]) -> list[dict[str, Any]]:
    order = (model.get("generation") or {}).get("selection") or ENGINE_CONSTANTS["selection_order"]

    def key(row: dict[str, Any]) -> tuple:
        parts: list[Any] = []
        for rule in order:
            if rule == "higher_objective":
                obj = row.get("objective")
                if obj is None:
                    parts.append(Decimal(0))
                else:
                    parts.append(-obj["value"] if obj["direction"] == "max" else obj["value"])
            elif rule == "lower_cost":
                parts.append(_derived_or_zero(row, "total_cost"))
            elif rule == "lower_runs":
                parts.append(_derived_or_zero(row, "total_runs"))
            elif rule == "lower_candidate_index":
                parts.append(Decimal(row["candidate_id"]))
        parts.append(Decimal(row["candidate_id"]))
        return tuple(parts)

    return sorted(feasible, key=key)


def _derived_or_zero(row: dict[str, Any], name: str) -> Decimal:
    entry = row.get("derived", {}).get(name)
    return entry["value"] if entry else Decimal(0)


# ---------------------------------------------------------------------------
# revisions
# ---------------------------------------------------------------------------
def apply_revision(
    model: dict[str, Any], domains: dict[str, list[Decimal]], change: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, list[Decimal]], dict[str, Any]]:
    """Return (revised model, revised domains, applied-change record)."""
    revised = json.loads(json.dumps(model))
    new_domains = {k: list(v) for k, v in domains.items()}
    kind = change.get("kind", "override_constant")
    record = {
        "change_id": change.get("change_id"),
        "term": change.get("term"),
        "kind": kind,
        "reason": change.get("reason"),
        "evidence_ids": change.get("evidence_ids", []),
        "applied": False,
        "detail": None,
    }
    if kind == "override_constant":
        name = change.get("constant")
        if not name:
            record["detail"] = "no constant named; change not applied"
            return revised, new_domains, record
        revised.setdefault("constants", {})[name] = change.get("value")
        record.update({
            "applied": True,
            "detail": f"constants.{name}: {model.get('constants', {}).get(name)!r} -> {change.get('value')!r}",
            "from": model.get("constants", {}).get(name),
            "to": change.get("value"),
        })
    elif kind == "remove_domain_value":
        name = change.get("variable")
        value = to_decimal(change.get("value"))
        if name not in new_domains:
            record["detail"] = f"unknown variable {name!r}; change not applied"
            return revised, new_domains, record
        before = len(new_domains[name])
        new_domains[name] = [v for v in new_domains[name] if v != value]
        record.update({
            "applied": len(new_domains[name]) != before,
            "detail": (
                f"variables.{name} domain {short(value)} removed ({before} -> "
                f"{len(new_domains[name])} declared value(s))"
            ),
            "from": short(value),
            "to": None,
        })
    elif kind == "restrict_schedule":
        field = change.get("field") or "days"
        revised.setdefault("schedule", {})[field] = change.get("value")
        record.update({
            "applied": True,
            "detail": f"schedule.{field}: {model.get('schedule', {}).get(field)!r} -> {change.get('value')!r}",
            "from": model.get("schedule", {}).get(field),
            "to": change.get("value"),
        })
    elif kind == "override_limit":
        constraint_id = change.get("constraint_id")
        target = None
        for constraint in revised.get("hard_constraints", []):
            if constraint.get("id") == constraint_id:
                target = constraint
                break
        if target is None:
            for item in revised.get("budget", {}).get("items", []):
                if item.get("id") == constraint_id:
                    target = item
                    break
        if target is None:
            record["detail"] = f"no constraint {constraint_id!r}; change not applied"
            return revised, new_domains, record
        field = change.get("field", "expression")
        record.update({
            "applied": True,
            "detail": f"{constraint_id}.{field}: {target.get(field)!r} -> {change.get('value')!r}",
            "from": target.get(field),
            "to": change.get("value"),
        })
        target[field] = change.get("value")
    else:
        record["detail"] = f"unsupported change kind {kind!r}; change not applied"
    return revised, new_domains, record


# ---------------------------------------------------------------------------
# supplied versions
# ---------------------------------------------------------------------------
def assess_supplied(
    model: dict[str, Any], domains: dict[str, list[Decimal]], label_suffix: str = ""
) -> list[dict[str, Any]]:
    out = []
    for plan in model.get("supplied_versions", []):
        values_raw = plan.get("values") or {}
        row: dict[str, Any] = {
            "plan_id": plan.get("plan_id"),
            "version": f"{plan.get('version')}{label_suffix}" if label_suffix else plan.get("version"),
            "label": plan.get("label"),
            "claims": plan.get("claims", []),
            "values": values_raw,
            "status": "indeterminate",
            "offending_field": None,
            "offending_value": None,
            "attribution": [],
            "derived": {},
            "evidence_ids": plan.get("evidence_ids", []),
        }
        parsed: dict[str, Decimal] = {}
        for name, value in values_raw.items():
            if name not in domains:
                row["offending_field"] = name
                row["offending_value"] = value
                row["attribution"].append({
                    "check_id": "DOMAIN-MEMBERSHIP",
                    "kind": "parameter",
                    "requirement": "every plan value belongs to the declared finite domain",
                    "expression": f"{name} in declared_values",
                    "field": name,
                    "offending_value": value,
                    "limit": [short(v) for v in sorted(domains.get(name, []))],
                    "slack": None,
                    "reason": (
                        f"field {name!r} is not a declared parameter of this model; "
                        "the version is not silently snapped into range"
                    ),
                    "evidence_ids": plan.get("evidence_ids", []),
                })
                continue
            dec = to_decimal(value)
            parsed[name] = dec
            if dec not in domains[name]:
                row["offending_field"] = name
                row["offending_value"] = value
                row["attribution"].append({
                    "check_id": "DOMAIN-MEMBERSHIP",
                    "kind": "parameter",
                    "requirement": "every plan value belongs to the declared finite domain",
                    "expression": f"{name} in declared_values",
                    "field": name,
                    "offending_value": short(dec),
                    "limit": [short(v) for v in sorted(domains[name])],
                    "slack": None,
                    "reason": (
                        f"{name}={short(dec)} is outside the declared finite domain; "
                        "an out-of-domain value is indeterminate, never snapped"
                    ),
                    "evidence_ids": plan.get("evidence_ids", []),
                })
        if row["offending_field"]:
            out.append(row)
            continue
        missing = [n for n in variable_names(model) if n not in parsed]
        if missing:
            row["offending_field"] = missing[0]
            row["attribution"].append({
                "check_id": "DOMAIN-COMPLETENESS",
                "kind": "parameter",
                "requirement": "the version states every declared parameter",
                "expression": "all declared variables are present",
                "field": missing[0],
                "offending_value": None,
                "limit": variable_names(model),
                "slack": None,
                "reason": (
                    f"the version does not state {missing}; the missing value cannot be "
                    "borrowed from another version or assumed"
                ),
                "evidence_ids": plan.get("evidence_ids", []),
            })
            out.append(row)
            continue

        evaluated = evaluate_row(model, parsed)
        row["derived"] = {
            k: {"value": short(v["value"]), "unit": v.get("unit")}
            for k, v in evaluated["derived"].items()
        }
        row["checks"] = [
            {k: v for k, v in check.items() if k != "expression"}
            for check in evaluated["checks"]
        ]
        row["schedule"] = evaluated["schedule"]
        row["objective"] = evaluated["objective"]
        row["attribution"] = evaluated["attribution"]
        row["status"] = evaluated["status"]
        if evaluated["error"]:
            row["error"] = evaluated["error"]
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# validation charge
# ---------------------------------------------------------------------------
def validation_charge(model: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    rv = model.get("required_validation") or {}
    names = rv.get("charge_names") or []
    rows = []
    charged = True
    for name in names:
        present = False
        positive = False
        for row in state["rows"]:
            entry = row["derived"].get(name)
            if entry is not None:
                present = True
                if entry["value"] > 0:
                    positive = True
        rows.append({"name": name, "present": present, "strictly_positive": positive})
        if not (present and positive):
            charged = False
    return {
        "required": bool(rv.get("required", False)),
        "runs": rv.get("runs"),
        "charged_to": rv.get("charged_to", []),
        "charge_names": names,
        "checks": rows,
        "charged": charged if rv.get("required") else True,
        "note": (
            "A required validation run is only trustworthy when every declared charge "
            "quantity exists in the model and is strictly positive; the engine reports "
            "`charged: false` rather than assuming the charge was applied."
        ),
    }


# ---------------------------------------------------------------------------
# generation
# ---------------------------------------------------------------------------
def generate_versions(
    model: dict[str, Any], state: dict[str, Any], version_label: str
) -> list[dict[str, Any]]:
    generation = model.get("generation") or {}
    if generation.get("enabled") is False:
        return []
    limit = int(
        generation.get("max_generated_versions")
        or ENGINE_CONSTANTS["max_generated_versions_default"]
    )
    limit = min(limit, int(ENGINE_CONSTANTS["max_generated_versions_cap"]))
    ranked = rank_feasible(model, state["feasible"])[:limit]
    out = []
    for position, row in enumerate(ranked, start=1):
        out.append({
            "plan_id": f"GEN-{position}",
            "version": version_label,
            "status": row["status"],
            "values": {k: short(v) for k, v in row["values"].items()},
            "derived": {
                k: {"value": short(v["value"]), "unit": v.get("unit")}
                for k, v in row["derived"].items()
            },
            "objective": (
                {
                    "id": row["objective"]["id"],
                    "value": short(row["objective"]["value"]),
                    "unit": row["objective"].get("unit"),
                }
                if row["objective"]
                else None
            ),
            "schedule": {
                "completion": row["schedule"].get("completion"),
                "slack_days": row["schedule"].get("slack_days"),
                "verdict": row["schedule"].get("verdict"),
            },
            "source_candidate_id": row["candidate_id"],
            "checks": [
                {
                    "id": c.get("id"),
                    "kind": c.get("kind"),
                    "state": c.get("state"),
                    "evidence_ids": c.get("evidence_ids", []),
                }
                for c in row.get("checks", [])
            ],
            "selection_rules": (model.get("generation") or {}).get(
                "selection", ENGINE_CONSTANTS["selection_order"]
            ),
            "evidence_ids": generation.get("evidence_ids", []),
        })
    return out


# ---------------------------------------------------------------------------
# main trace builder
# ---------------------------------------------------------------------------
def rejection_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per failed check per combination. The combination's values live in the
    candidate table; the static wording lives in `constraint_catalog`; this row carries
    only the key and the numbers, so a rejection is auditable without repeating text."""
    rows = []
    for row in state["rows"]:
        for item in row["attribution"]:
            entry = {
                "candidate_id": row["candidate_id"],
                "check_id": item.get("check_id"),
                "offending_value": item.get("offending_value"),
                "limit": item.get("limit"),
                "slack": item.get("slack"),
            }
            for extra in ("unit", "reason", "attribution_note"):
                if item.get(extra):
                    entry[extra] = item[extra]
            rows.append(entry)
    return rows


def constraint_catalog(model: dict[str, Any]) -> list[dict[str, Any]]:
    """The static wording of every enforced check, published once per state."""
    rows = []
    for constraint in all_constraints(model):
        rows.append({
            "check_id": constraint.get("id"),
            "kind": constraint.get("kind"),
            "requirement": constraint.get("requirement", constraint.get("expression")),
            "expression": constraint.get("expression"),
            "field": constraint.get("field"),
            "limit_expression": constraint.get("limit_expression"),
            "slack_expression": constraint.get("slack_expression"),
            "unit": constraint.get("unit"),
            "evidence_ids": constraint.get("evidence_ids", []),
            "synthetic_budget_item": bool(constraint.get("synthetic")),
        })
    schedule = model.get("schedule") or {}
    rows.append({
        "check_id": schedule.get(
            "deadline_constraint_id", ENGINE_CONSTANTS["deadline_constraint_id_default"]
        ),
        "kind": "deadline",
        "requirement": (
            "dependency-aware completion, including the required validation run, "
            "must fit the organizer deadline"
        ),
        "expression": "completion <= deadline",
        "field": "completion",
        "limit_expression": "deadline",
        "slack_expression": "deadline - completion (days)",
        "unit": "days",
        "evidence_ids": schedule.get("evidence_ids", []),
        "synthetic_budget_item": False,
    })
    return rows


def build_trace(raw_model: dict[str, Any]) -> dict[str, Any]:
    model = normalise_model(raw_model)
    model_hash = sha256_of(raw_model)
    trace: dict[str, Any] = {
        "engine": ENGINE,
        "engine_version": ENGINE_VERSION,
        "engine_constants": ENGINE_CONSTANTS,
        "model_id": model.get("model_id"),
        "case_id": model.get("case_id"),
        "model_sha256": model_hash,
        "status": "ok",
        "errors": [],
    }

    domains = declared_domains(model)
    trace["goal"] = model.get("goal", {})
    trace["domain"] = {
        "variables": [
            {
                "name": v["name"],
                "role": v.get("role"),
                "unit": v.get("unit"),
                "values": [short(to_decimal(x)) for x in v["values"]],
                "domain_source": v.get("domain_source"),
                "evidence_ids": v.get("evidence_ids", []),
                "notes": v.get("notes"),
            }
            for v in model["variables"]
        ],
    }

    base_state = enumerate_state(model, domains)
    trace["domain"]["cartesian_size"] = base_state["cartesian_size"]
    trace["base_state"] = {
        "label": "base",
        "counts": base_state["counts"],
    }
    trace["validation_charge"] = validation_charge(model, base_state)
    trace["feasibility_summary"] = {
        "cartesian_size": base_state["cartesian_size"],
        "counts": base_state["counts"],
        "failing_check_histogram": histogram(base_state["rows"]),
    }
    trace["candidate_evaluations"] = {
        "stored": [
            {
                "candidate_id": r["candidate_id"],
                "values": {k: short(v) for k, v in r["values"].items()},
                "status": r["status"],
                "failing_checks": r["failing_checks"],
                "derived_values": {k: short(v["value"]) for k, v in r["derived"].items()},
                "derived_units": {
                    k: v.get("unit") for k, v in r["derived"].items() if v.get("unit")
                },
            }
            for r in base_state["rows"][: ENGINE_CONSTANTS["max_stored_candidates"]]
        ],
        "stored_count": min(len(base_state["rows"]), ENGINE_CONSTANTS["max_stored_candidates"]),
    }
    trace["constraint_catalog"] = constraint_catalog(model)
    trace["rejection_ledger"] = rejection_rows(base_state)
    trace["unknown_ledger"] = [
        {
            "candidate_id": r["candidate_id"],
            "values": {k: short(v) for k, v in r["values"].items()},
            "error": r["error"] or "one or more hard checks returned unknown",
        }
        for r in base_state["rows"]
        if r["status"] == "unknown"
    ]

    trace["parameter_intervals"] = parameter_intervals(model, base_state)
    trace["generated_versions"] = generate_versions(model, base_state, "g1")
    trace["supplied_version_assessments"] = assess_supplied(model, domains)
    trace["steps"] = compute_schedule(model, {
        **{k: to_decimal(v) for k, v in model["constants"].items()},
        **(
            {k: to_decimal(v) for k, v in base_state["feasible"][0]["values"].items()}
            if base_state["feasible"] else {}
        ),
        **(
            {k: v["value"] for k, v in base_state["feasible"][0]["derived"].items()}
            if base_state["feasible"] else {}
        ),
    })["steps"] if model.get("steps", {}).get("template") else []

    trace["best_schedule"] = (
        {
            "completion": base_state["feasible"][0]["schedule"].get("completion"),
            "slack_days": base_state["feasible"][0]["schedule"].get("slack_days"),
            "verdict": base_state["feasible"][0]["schedule"].get("verdict"),
            "reason": base_state["feasible"][0]["schedule"].get("reason"),
        }
        if base_state["feasible"] else None
    )

    # ---- revisions -----------------------------------------------------
    trace["revisions"] = []
    trace["change_record"] = []
    revision_states = []
    current = model
    current_domains = domains
    if model.get("revision"):
        states = [("rev1", model["revision"])]
        if isinstance(model["revision"][0], dict) and "changes" in model["revision"][0]:
            states = [
                (str(state.get("state_id", f"rev{i}")), state.get("changes", []))
                for i, state in enumerate(model["revision"], start=1)
            ]
        cap = int(ENGINE_CONSTANTS["max_revision_states"])
        for state_id, changes in states[:cap]:
            applied = []
            for change in changes:
                current, current_domains, record = apply_revision(current, current_domains, change)
                applied.append(record)
            rev_state = enumerate_state(current, current_domains)
            gen = generate_versions(current, rev_state, f"g{len(trace['revisions']) + 2}")
            supplied = assess_supplied(current, current_domains, label_suffix=f"-{state_id}")
            entry = {
                "state_id": state_id,
                "applied_changes": applied,
                "constraint_catalog": constraint_catalog(current),
                "counts": rev_state["counts"],
                "cartesian_size": rev_state["cartesian_size"],
                "failing_check_histogram": histogram(rev_state["rows"]),
                "generated_versions": gen,
                "supplied_version_assessments": supplied,
                "rejection_ledger": rejection_rows(rev_state),
                "effect_on_conclusion_scope": conclusion_scope_effect(
                    model, base_state, current, rev_state, applied
                ),
            }
            trace["revisions"].append(entry)
            revision_states.append((state_id, rev_state))
            for record in applied:
                trace["change_record"].append({
                    "change_id": record.get("change_id"),
                    "state_id": state_id,
                    "term": record.get("term"),
                    "kind": record.get("kind"),
                    "from": record.get("from"),
                    "to": record.get("to"),
                    "detail": record.get("detail"),
                    "reason": record.get("reason"),
                    "evidence_ids": record.get("evidence_ids", []),
                    "effect_on_conclusion_scope": entry["effect_on_conclusion_scope"]["summary"],
                    "derived_option": True,
                })

    trace["cost_and_time"] = cost_and_time(model, base_state)
    trace["risks"] = model.get("risks", [])
    trace["confirmation_items"] = model.get("confirmation_items", [])
    trace["controls"] = model.get("controls", [])
    trace["readouts"] = model.get("readouts", [])
    trace["equipment"] = model.get("equipment", [])
    trace["sources"] = model.get("sources", [])
    trace["stop_decision"] = {
        "criterion": (
            "exhaustive enumeration of the declared finite domain completed; every "
            "feasible combination was ranked by the published selection order and the "
            "top max_generated_versions were emitted"
        ),
        "exhaustive": base_state["cartesian_size"]
        <= ENGINE_CONSTANTS["max_cartesian_combinations"],
        "optimality_certified": base_state["cartesian_size"]
        <= ENGINE_CONSTANTS["max_cartesian_combinations"],
        "candidates_evaluated": base_state["cartesian_size"],
    }
    return dump(trace)


def histogram(rows: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        for check in row["failing_checks"]:
            out[check] = out.get(check, 0) + 1
    return dict(sorted(out.items()))


def parameter_intervals(model: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    feasible = state["feasible"]
    for variable in model["variables"]:
        name = variable["name"]
        declared = sorted(to_decimal(x) for x in variable["values"])
        seen = sorted({r["values"][name] for r in feasible})
        out[name] = {
            "role": variable.get("role"),
            "unit": variable.get("unit"),
            "declared_values": [short(v) for v in declared],
            "feasible_values": [short(v) for v in seen],
            "feasible_interval": (
                [short(seen[0]), short(seen[-1])] if seen else None
            ),
            "note": (
                "interval endpoints are the extreme feasible declared values; the "
                "declared domain stays the only admissible set (no interpolation)"
            ),
        }
    return out


def cost_and_time(model: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    if not state["feasible"]:
        return {
            "available": False,
            "note": "no feasible combination, so no cost/time total is reported as real",
        }
    best = rank_feasible(model, state["feasible"])[0]
    totals = {}
    for name, entry in best["derived"].items():
        totals[name] = {"value": short(entry["value"]), "unit": entry.get("unit")}
    return {
        "available": True,
        "candidate_id": best["candidate_id"],
        "values": {k: short(v) for k, v in best["values"].items()},
        "derived_totals": totals,
        "schedule": {
            "completion": best["schedule"].get("completion"),
            "slack_days": best["schedule"].get("slack_days"),
            "verdict": best["schedule"].get("verdict"),
            "reason": best["schedule"].get("reason"),
            "total_hours": best["schedule"].get("total_hours"),
            "instrument_hours": best["schedule"].get("instrument_hours"),
        },
    }


def conclusion_scope_effect(
    base_model: dict[str, Any],
    base_state: dict[str, Any],
    rev_model: dict[str, Any],
    rev_state: dict[str, Any],
    applied: list[dict[str, Any]],
) -> dict[str, Any]:
    base_feasible = len(base_state["feasible"])
    rev_feasible = len(rev_state["feasible"])
    changed = [r["change_id"] for r in applied if r.get("applied")]
    if base_feasible == 0 and rev_feasible == 0:
        state = "unchanged_no_feasible_set"
        summary = (
            "no feasible plan existed before or after the change; the change did not "
            "widen the conclusion scope"
        )
    elif rev_feasible == 0:
        state = "scope_closed"
        summary = (
            f"the change closes the feasible set ({base_feasible} -> 0): no plan in the "
            "declared domain can be scheduled under the revised terms, so no claim "
            "about the research goal is supported until the binding check is relaxed"
        )
    elif rev_feasible < base_feasible:
        state = "scope_narrowed"
        summary = (
            f"the feasible set narrows ({base_feasible} -> {rev_feasible}); claims that "
            "rest on the removed combinations are no longer supported"
        )
    elif rev_feasible == base_feasible:
        state = "scope_preserved"
        summary = (
            f"the feasible set is unchanged in size ({rev_feasible}); re-check whether "
            "the surviving plans are the same combination set"
        )
    else:
        state = "scope_widened"
        summary = (
            f"the feasible set widens ({base_feasible} -> {rev_feasible}); a previously "
            "blocked design becomes admissible"
        )
    return {
        "state": state,
        "summary": summary,
        "applied_change_ids": changed,
        "applied_count": len(changed),
        "feasible_before": base_feasible,
        "feasible_after": rev_feasible,
        "note": (
            "This is the effect of a labelled derived option. The assessed versions are "
            "never mutated; the revised combinations carry a new version label."
        ),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--print-constants", action="store_true")
    args = parser.parse_args(argv)

    if args.print_constants:
        print(json.dumps(ENGINE_CONSTANTS, ensure_ascii=False, indent=2))
        return 0
    if not args.model or not args.output:
        parser.error("--model and --output are required")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    try:
        raw = json.loads(args.model.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        trace = {
            "engine": ENGINE,
            "engine_version": ENGINE_VERSION,
            "engine_constants": ENGINE_CONSTANTS,
            "status": "engine_error",
            "errors": [{"stage": "load", "message": f"cannot read model: {exc}"}],
            "repair_hint": "write the model file as UTF-8 JSON; nothing was guessed",
        }
        args.output.write_text(
            json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"ENGINE-ERROR: {exc}", file=sys.stderr)
        return 0

    try:
        trace = build_trace(raw)
    except ModelError as exc:
        trace = {
            "engine": ENGINE,
            "engine_version": ENGINE_VERSION,
            "engine_constants": ENGINE_CONSTANTS,
            "model_id": raw.get("model_id") if isinstance(raw, dict) else None,
            "case_id": raw.get("case_id") if isinstance(raw, dict) else None,
            "status": "engine_error",
            "errors": [{"stage": "analyse", "message": str(exc)}],
            "repair_hint": (
                "fix the transcription in the model file (variables, expressions, "
                "limits); do not relax a real constraint to make the engine pass"
            ),
        }
        args.output.write_text(
            json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"ENGINE-ERROR: {exc}", file=sys.stderr)
        return 0

    args.output.write_text(
        json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    counts = trace["feasibility_summary"]["counts"]
    print(
        f"wrote {args.output}: feasible={counts['feasible']} "
        f"infeasible={counts['infeasible']} unknown={counts['unknown']} "
        f"generated={len(trace['generated_versions'])} "
        f"revision_states={len(trace['revisions'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
