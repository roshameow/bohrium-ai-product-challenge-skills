#!/usr/bin/env python3
"""Deterministic bounded-parameter optimisation engine for experimental settings.

The engine performs real optimisation over an explicitly declared finite search
space, in four auditable phases:

1. exhaustive grid over the declared finite domains (deterministic, Decimal
   arithmetic), with per-candidate hard-constraint feasibility and budget slack;
2. coordinate descent from the best grid point (declared parameter order,
   declared acceptance rule, declared maximum passes);
3. Bayesian-lite sequential design: a quadratic-ridge surrogate fitted on every
   evaluated point, an EI-lite acquisition function with an explicit
   exploration weight, and a fixed integer seed for every sampled decision;
4. one-at-a-time sensitivity, feasible intervals, binding-constraint margins,
   measurement-resolution comparison, per-candidate rejection ledger and a
   hypothetical single-constraint relaxation analysis.

Nothing is random without a recorded seed, nothing is rounded before a
threshold test, and every reported number traces back to a model expression, a
declared domain value, or another reported number.

Usage:
    python3 param_optimizer.py --model model.json --output trace.json
    python3 param_optimizer.py --print-constants
    python3 param_optimizer.py --print-schema
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import random
import sys
from decimal import (
    Decimal,
    DivisionByZero,
    InvalidOperation,
    ROUND_CEILING,
    ROUND_FLOOR,
)
from pathlib import Path
from typing import Any, Iterable

# --------------------------------------------------------------------------
# Published engine constants. Keep in sync with resources/engine-constants.md;
# `--print-constants` and the package self-test compare the two.
# --------------------------------------------------------------------------
ENGINE = "bounded-parameter-optimisation-engine"
ENGINE_VERSION = "1.0.0"
ENGINE_CONSTANTS = {
    "max_cartesian_combinations": 200000,
    "max_evaluations_default": 5000,
    "max_stored_candidates": 2000,
    "bayes_lite_ridge_lambda": "0.001",
    "bayes_lite_default_exploration": "0.15",
    "coordinate_descent_default_passes": 3,
    "max_coordinate_descent_passes": 10,
    "default_min_improvement_pct": "0.5",
    "default_patience_rounds": 2,
    "decimal_precision_digits": 28,
    "power_exponent_safe_bound": 32,
    "objective_power_policy": "integer_exponents_only_use_sqrt",
    "evaluation_error_policy": "candidate_status_unknown_never_fail",
    "tie_break_order": [
        "higher_composite_score",
        "lower_cost",
        "lower_time",
        "lower_candidate_index",
    ],
    "normalisation_rule": "min_max_fixed_by_grid_phase_scale",
    "grid_reduction_rules": [
        "exhaustive",
        "deterministic_stride",
        "seeded_random_sample",
    ],
    "relaxation_enumeration_cap": 5000,
}

MAX_CART = int(ENGINE_CONSTANTS["max_cartesian_combinations"])
MAX_STORE = int(ENGINE_CONSTANTS["max_stored_candidates"])
RIDGE_LAMBDA = Decimal(ENGINE_CONSTANTS["bayes_lite_ridge_lambda"])
RELAX_CAP = int(ENGINE_CONSTANTS["relaxation_enumeration_cap"])
POWER_BOUND = int(ENGINE_CONSTANTS["power_exponent_safe_bound"])


class ModelError(Exception):
    """A model transcription problem. Never used to reject a scientific input."""


# --------------------------------------------------------------------------
# Numeric helpers
# --------------------------------------------------------------------------


def to_decimal(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ModelError("booleans are not numeric values")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float, str)):
        try:
            return Decimal(str(value))
        except InvalidOperation as exc:
            raise ModelError("not a decimal: %r" % (value,)) from exc
    raise ModelError("unsupported numeric value: %r" % (value,))


REPORT_QUANTUM = Decimal("1e-10")


def json_value(value: Any) -> Any:
    """Serialise Decimals exactly where they fit, at 10 decimal places otherwise.

    Threshold tests always ran on the unrounded Decimal, so this shortening is a
    reporting decision only; it never changes a pass/fail outcome.
    """
    if isinstance(value, Decimal):
        try:
            if value.as_tuple().exponent < -10:
                return format(value.quantize(REPORT_QUANTUM), "f")
        except (InvalidOperation, ValueError):
            pass
        return format(value, "f")
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


def dec_or_none(value: Any) -> Decimal | None:
    try:
        return to_decimal(value)
    except ModelError:
        return None


# --------------------------------------------------------------------------
# Safe expression evaluation (no eval, no imports, no attribute access)
# --------------------------------------------------------------------------


class SafeEvaluator:
    def __init__(self, names: dict[str, Any]):
        self.names = names

    def evaluate(self, expression: str) -> Any:
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ModelError("invalid expression %r: %s" % (expression, exc)) from exc
        return self.visit(tree.body)

    def visit(self, node: ast.AST) -> Any:
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is None:
            raise ModelError("unsupported expression element: %s" % type(node).__name__)
        return method(node)

    def visit_Name(self, node: ast.Name) -> Any:
        if node.id not in self.names:
            raise ModelError("unknown name: %s" % node.id)
        return self.names[node.id]

    def visit_Constant(self, node: ast.Constant) -> Any:
        if isinstance(node.value, bool):
            return node.value
        if isinstance(node.value, (int, float)):
            return to_decimal(node.value)
        raise ModelError("unsupported literal: %r" % (node.value,))

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Any:
        value = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            return -to_decimal(value)
        if isinstance(node.op, ast.UAdd):
            return +to_decimal(value)
        if isinstance(node.op, ast.Not):
            return not bool(value)
        raise ModelError("unsupported unary operator")

    def visit_BinOp(self, node: ast.BinOp) -> Any:
        left = self.visit(node.left)
        right = self.visit(node.right)
        if isinstance(left, bool) or isinstance(right, bool):
            raise ModelError("arithmetic on a Boolean value")
        left = to_decimal(left)
        right = to_decimal(right)
        try:
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Mod):
                return left % right
            if isinstance(node.op, ast.Pow):
                if right != right.to_integral_value():
                    raise ModelError(
                        "power exponent must be an integer; use sqrt(x) for a square root"
                    )
                exponent = int(right)
                if abs(exponent) > POWER_BOUND:
                    raise ModelError("power exponent outside the safe bound of %d" % POWER_BOUND)
                return left**exponent
        except (DivisionByZero, InvalidOperation, ZeroDivisionError) as exc:
            raise ModelError("arithmetic error: %s" % (exc,)) from exc
        raise ModelError("unsupported binary operator")

    def visit_BoolOp(self, node: ast.BoolOp) -> bool:
        values = [bool(self.visit(v)) for v in node.values]
        if isinstance(node.op, ast.And):
            return all(values)
        if isinstance(node.op, ast.Or):
            return any(values)
        raise ModelError("unsupported Boolean operator")

    def visit_Compare(self, node: ast.Compare) -> bool:
        left = self.visit(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            right = self.visit(comparator)
            if isinstance(left, bool) or isinstance(right, bool):
                raise ModelError("comparison on a Boolean value")
            if isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            elif isinstance(op, ast.GtE):
                ok = left >= right
            elif isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            else:
                raise ModelError("unsupported comparison operator")
            if not ok:
                return False
            left = right
        return True

    def visit_Call(self, node: ast.Call) -> Any:
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise ModelError("only simple positional function calls are allowed")
        name = node.func.id
        args = [self.visit(arg) for arg in node.args]
        if name in {"min", "max"}:
            if not args:
                raise ModelError("%s requires at least one argument" % name)
            values = [to_decimal(v) for v in args]
            return min(values) if name == "min" else max(values)
        if name == "abs" and len(args) == 1:
            return abs(to_decimal(args[0]))
        if name == "sqrt" and len(args) == 1:
            value = to_decimal(args[0])
            if value < 0:
                raise ModelError("sqrt of a negative value")
            return value.sqrt()
        if name == "ceil" and len(args) == 1:
            return to_decimal(args[0]).to_integral_value(rounding=ROUND_CEILING)
        if name == "floor" and len(args) == 1:
            return to_decimal(args[0]).to_integral_value(rounding=ROUND_FLOOR)
        raise ModelError("unsupported function or arity: %s" % name)


def evaluate_boolean(expression: str, env: dict[str, Any]) -> bool:
    value = SafeEvaluator(env).evaluate(expression)
    if not isinstance(value, bool):
        raise ModelError("constraint %r did not return a Boolean" % expression)
    return value


def evaluate_number(expression: str, env: dict[str, Any]) -> Decimal:
    value = SafeEvaluator(env).evaluate(expression)
    if isinstance(value, bool):
        raise ModelError("expression %r returned a Boolean where a number was required" % expression)
    return to_decimal(value)


def evaluate_constraint(expression: str, env: dict[str, Any]) -> tuple[bool, Decimal | None]:
    """Return (passed, slack). Slack is positive when the constraint holds.

    Slack is only defined for a single numeric comparison (<, <=, >, >=, ==);
    a compound Boolean constraint reports `None` and is judged by truth value.
    """
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ModelError("invalid constraint %r: %s" % (expression, exc)) from exc
    body = tree.body
    passed = evaluate_boolean(expression, env)
    if isinstance(body, ast.Compare) and len(body.ops) == 1:
        left = SafeEvaluator(env).visit(body.left)
        right = SafeEvaluator(env).visit(body.comparators[0])
        if isinstance(left, bool) or isinstance(right, bool):
            return passed, None
        left = to_decimal(left)
        right = to_decimal(right)
        op = body.ops[0]
        if isinstance(op, (ast.Lt, ast.LtE)):
            return passed, right - left
        if isinstance(op, (ast.Gt, ast.GtE)):
            return passed, left - right
        if isinstance(op, ast.Eq):
            return passed, -abs(left - right)
    return passed, None


# --------------------------------------------------------------------------
# Model loading and normalisation
# --------------------------------------------------------------------------


def load_json_file(path: Path) -> tuple[Any, str]:
    raw = path.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelError("cannot parse %s: %s" % (path, exc)) from exc
    return payload, hashlib.sha256(raw).hexdigest()


def require_identifier(value: Any, context: str) -> str:
    if not isinstance(value, str) or not value:
        raise ModelError("%s must be a non-empty string" % context)
    return value


def evidence_ids_of(item: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("evidence_ids", "evidence", "sources"):
        value = item.get(key)
        if isinstance(value, list):
            out.extend(str(v) for v in value if isinstance(v, str))
        elif isinstance(value, str):
            out.append(value)
    single = item.get("evidence_id")
    if isinstance(single, str):
        out.append(single)
    ordered: list[str] = []
    for item_id in out:
        if item_id not in ordered:
            ordered.append(item_id)
    return ordered


def expand_domain(parameter: dict[str, Any]) -> list[Decimal]:
    values = parameter.get("values")
    if isinstance(values, list) and values:
        return [to_decimal(v) for v in values]
    window = parameter.get("range")
    if isinstance(window, dict):
        low = to_decimal(window.get("min"))
        high = to_decimal(window.get("max"))
        step = to_decimal(window.get("step"))
        if step <= 0:
            raise ModelError("range step must be positive for %s" % parameter.get("name"))
        out: list[Decimal] = []
        current = low
        while current <= high + step / 1000:
            out.append(current)
            current = current + step
        if out:
            return out
    raise ModelError(
        "parameter %r needs a non-empty values array or a range block" % parameter.get("name")
    )


class Model:
    def __init__(self, payload: dict[str, Any], sha256: str):
        if not isinstance(payload, dict):
            raise ModelError("model root must be an object")
        self.raw = payload
        self.sha256 = sha256
        self.model_id = payload.get("model_id") or payload.get("case_id") or "unnamed-model"
        self.case_id = payload.get("case_id")

        objective_block = payload.get("objective")
        objectives = payload.get("objectives")
        if isinstance(objective_block, dict):
            self.objectives = [objective_block]
        elif isinstance(objectives, list) and objectives:
            self.objectives = objectives
        else:
            raise ModelError("model needs an `objective` object or a non-empty `objectives` array")
        self._check_objectives()

        params = payload.get("parameters")
        if not isinstance(params, list) or not params:
            raise ModelError("model needs a non-empty `parameters` array")
        self.parameters: list[dict[str, Any]] = []
        self.domains: list[list[Decimal]] = []
        seen: set[str] = set()
        for index, parameter in enumerate(params):
            if not isinstance(parameter, dict):
                raise ModelError("parameters[%d] must be an object" % index)
            name = require_identifier(parameter.get("name"), "parameters[%d].name" % index)
            if name in seen:
                raise ModelError("duplicate parameter name: %s" % name)
            seen.add(name)
            domain = expand_domain(parameter)
            if len(set(domain)) != len(domain):
                raise ModelError("parameter %s has duplicate domain values" % name)
            if len(domain) > 1 and [d for d in domain] != sorted(domain):
                raise ModelError(
                    "parameter %s domain must be declared in ascending order "
                    "(needed for contiguous feasible intervals)" % name
                )
            self.parameters.append(parameter)
            self.domains.append(domain)

        self.constants: dict[str, Decimal] = {}
        raw_constants = payload.get("constants", {})
        if not isinstance(raw_constants, dict):
            raise ModelError("constants must be an object")
        for name, value in raw_constants.items():
            if name in seen:
                raise ModelError("duplicate name: %s" % name)
            self.constants[name] = to_decimal(value)
            seen.add(name)

        self.derived = payload.get("derived", [])
        if not isinstance(self.derived, list):
            raise ModelError("derived must be an array")
        for index, definition in enumerate(self.derived):
            if not isinstance(definition, dict):
                raise ModelError("derived[%d] must be an object" % index)
            name = require_identifier(definition.get("name"), "derived[%d].name" % index)
            if name in seen:
                raise ModelError("duplicate name: %s" % name)
            seen.add(name)
            if not isinstance(definition.get("expression"), str):
                raise ModelError("derived %s lacks an expression" % name)

        self.hard_constraints = self._normalise_constraints(
            payload.get("hard_constraints", payload.get("constraints", [])), "hard_constraints"
        )
        self.soft_constraints = self._normalise_constraints(
            payload.get("soft_constraints", payload.get("soft_preferences", [])), "soft_constraints"
        )
        self.budget_items = self._normalise_budget(payload.get("budget"))
        self.validation = payload.get("required_validation")
        if self.validation is not None and not isinstance(self.validation, dict):
            raise ModelError("required_validation must be an object")
        self.search = payload.get("search") if isinstance(payload.get("search"), dict) else {}
        self.plans = payload.get("plans") if isinstance(payload.get("plans"), list) else []
        self.context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
        self.sources = payload.get("sources") if isinstance(payload.get("sources"), list) else []

    def _check_objectives(self) -> None:
        for index, objective in enumerate(self.objectives):
            if not isinstance(objective, dict):
                raise ModelError("objectives[%d] must be an object" % index)
            if not isinstance(objective.get("expression"), str):
                raise ModelError("objectives[%d] lacks an expression" % index)
            direction = objective.get("direction", "maximize")
            if direction not in {"maximize", "minimize", "max", "min"}:
                raise ModelError(
                    "objective direction must be maximize or minimize, got %r" % (direction,)
                )
            objective["direction"] = "maximize" if direction in {"maximize", "max"} else "minimize"
            objective.setdefault("id", objective.get("name") or "O%d" % (index + 1))
            objective.setdefault("weight", 1)
            objective.setdefault("unit", "")
            to_decimal(objective["weight"])

    def _normalise_constraints(self, items: Any, label: str) -> list[dict[str, Any]]:
        if items is None:
            return []
        if not isinstance(items, list):
            raise ModelError("%s must be an array" % label)
        out: list[dict[str, Any]] = []
        for index, constraint in enumerate(items):
            if not isinstance(constraint, dict):
                raise ModelError("%s[%d] must be an object" % (label, index))
            cid = require_identifier(constraint.get("id"), "%s[%d].id" % (label, index))
            if not isinstance(constraint.get("expression"), str):
                raise ModelError("constraint %s lacks an expression" % cid)
            row = dict(constraint)
            row["id"] = cid
            row.setdefault("kind", "declared")
            row.setdefault("meaning", "")
            row["evidence_ids"] = evidence_ids_of(constraint)
            out.append(row)
        return out

    def _normalise_budget(self, block: Any) -> list[dict[str, Any]]:
        if block is None:
            return []
        if not isinstance(block, dict):
            raise ModelError("budget must be an object")
        items = block.get("items")
        out: list[dict[str, Any]] = []
        if isinstance(items, list):
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    raise ModelError("budget.items[%d] must be an object" % index)
                out.append(self._budget_row(item, "budget.items[%d]" % index))
            return out
        for key, value in block.items():
            if not isinstance(value, dict):
                continue
            item = dict(value)
            item.setdefault("id", "B-" + str(key).upper())
            item.setdefault("quantity", key)
            out.append(self._budget_row(item, "budget." + str(key)))
        return out

    def _budget_row(self, item: dict[str, Any], context: str) -> dict[str, Any]:
        row = dict(item)
        row["id"] = require_identifier(item.get("id"), context + ".id")
        if not isinstance(item.get("quantity"), str):
            raise ModelError("%s.quantity must be a name or expression" % context)
        if dec_or_none(item.get("limit")) is None:
            raise ModelError("%s.limit must be numeric" % context)
        row.setdefault("unit", "")
        row.setdefault("kind", "cost")
        row["evidence_ids"] = evidence_ids_of(item)
        return row

    # -- search configuration -------------------------------------------
    def search_config(self) -> dict[str, Any]:
        search = self.search
        objective_acceptance: dict[str, Any] = {}
        if self.objectives:
            objective_acceptance = self.objectives[0].get("acceptance") or {}
        stop = search.get("stop") if isinstance(search.get("stop"), dict) else {}
        cd = search.get("coordinate_descent") if isinstance(search.get("coordinate_descent"), dict) else {}
        bo = search.get("bayes_lite") if isinstance(search.get("bayes_lite"), dict) else {}
        grid = search.get("grid") if isinstance(search.get("grid"), dict) else {}
        seed = search.get("seed", 7)
        try:
            seed = int(seed)
        except (TypeError, ValueError) as exc:
            raise ModelError("search.seed must be an integer") from exc
        max_evaluations = search.get("max_evaluations", ENGINE_CONSTANTS["max_evaluations_default"])
        try:
            max_evaluations = int(max_evaluations)
        except (TypeError, ValueError) as exc:
            raise ModelError("search.max_evaluations must be an integer") from exc
        if max_evaluations < 1:
            raise ModelError("search.max_evaluations must be positive")
        grid_points = grid.get("max_points", max_evaluations)
        try:
            grid_points = int(grid_points)
        except (TypeError, ValueError) as exc:
            raise ModelError("search.grid.max_points must be an integer") from exc
        grid_points = max(1, min(grid_points, max_evaluations, MAX_CART))
        passes = cd.get("passes", ENGINE_CONSTANTS["coordinate_descent_default_passes"])
        try:
            passes = int(passes)
        except (TypeError, ValueError) as exc:
            raise ModelError("coordinate_descent.passes must be an integer") from exc
        passes = max(1, min(passes, int(ENGINE_CONSTANTS["max_coordinate_descent_passes"])))
        iterations = bo.get("iterations", 6)
        try:
            iterations = int(iterations)
        except (TypeError, ValueError) as exc:
            raise ModelError("bayes_lite.iterations must be an integer") from exc
        init_points = bo.get("init_points", 6)
        try:
            init_points = int(init_points)
        except (TypeError, ValueError) as exc:
            raise ModelError("bayes_lite.init_points must be an integer") from exc
        exploration = bo.get("exploration", ENGINE_CONSTANTS["bayes_lite_default_exploration"])
        stop_min_improvement = stop.get(
            "min_improvement_pct",
            objective_acceptance.get(
                "min_improvement_pct", ENGINE_CONSTANTS["default_min_improvement_pct"]
            ),
        )
        patience = stop.get("patience_rounds", ENGINE_CONSTANTS["default_patience_rounds"])
        try:
            patience = int(patience)
        except (TypeError, ValueError) as exc:
            raise ModelError("search.stop.patience_rounds must be an integer") from exc
        return {
            "strategy": search.get("strategy", "grid_then_coordinate_descent_then_bayes_lite"),
            "seed": seed,
            "max_evaluations": max_evaluations,
            "grid": {"max_points": grid_points, "declared_rule": grid.get("rule", "auto")},
            "coordinate_descent": {
                "passes": passes,
                "accept_min_improvement": str(cd.get("accept_min_improvement", "0")),
                "order": cd.get("order") or [p["name"] for p in self.parameters],
                "enabled": bool(cd.get("enabled", True)),
            },
            "bayes_lite": {
                "iterations": max(0, iterations),
                "init_points": max(0, init_points),
                "exploration": str(exploration),
                "surrogate": "quadratic-response-surface-ridge-v1",
                "acquisition": "upper-confidence-bound-lite-v1",
                "enabled": bool(bo.get("enabled", True)),
            },
            "stop": {
                "min_improvement_pct": str(stop_min_improvement),
                "patience_rounds": max(0, patience),
                "max_evaluations": max_evaluations,
                "budget_limited": bool(stop.get("budget_limited", True)),
                "declared_rationale": stop.get("rationale", ""),
            },
        }

    def validation_charge(self) -> dict[str, Any]:
        block = self.validation or {}
        return {
            "present": bool(self.validation),
            "id": block.get("id", "VAL"),
            "description": block.get("description", ""),
            "extra_runs": str(block.get("extra_runs", 0)),
            "extra_cost": str(block.get("extra_cost", 0)),
            "extra_hours": str(block.get("extra_hours", 0)),
            "extra_consumables": str(block.get("extra_consumables", 0)),
            "charged": False,
            "evidence_ids": evidence_ids_of(block) if block else [],
        }


# --------------------------------------------------------------------------
# Search space
# --------------------------------------------------------------------------


def cartesian_size(model: Model) -> int:
    total = 1
    for domain in model.domains:
        total *= len(domain)
    return total


def iterate_product(domains: list[list[Decimal]]) -> Iterable[tuple[Decimal, ...]]:
    if not domains:
        yield ()
        return
    head, rest = domains[0], domains[1:]
    for value in head:
        for tail in iterate_product(rest):
            yield (value,) + tail


def grid_settings(
    model: Model, config: dict[str, Any], cap_override: int | None = None
) -> tuple[list[tuple[Decimal, ...]], dict[str, Any]]:
    """Return the settings evaluated in the grid phase.

    The reduction is declared, never silent: whenever the declared finite domain
    is larger than the grid cap, the exact rule used is recorded in the trace.
    """
    total = cartesian_size(model)
    cap = cap_override or int(config["grid"]["max_points"])
    cap = max(1, min(MAX_CART, cap))
    meta: dict[str, Any] = {"cartesian_size": total, "grid_cap": cap}
    if total <= cap:
        meta["rule"] = "exhaustive"
        meta["note"] = "every declared combination is evaluated in declaration order"
        return list(iterate_product(model.domains)), meta

    stride = int(math.ceil(total / float(cap)))
    if stride * cap > 5_000_000:
        # A stride would have to walk millions of combinations; draw instead, with a seed.
        rng = random.Random(config["seed"])
        sampled_fast: list[tuple[Decimal, ...]] = []
        seen_fast: set[tuple[Decimal, ...]] = set()
        guard = 0
        while len(sampled_fast) < cap and guard < cap * 30:
            candidate = tuple(rng.choice(domain) for domain in model.domains)
            guard += 1
            if candidate in seen_fast:
                continue
            seen_fast.add(candidate)
            sampled_fast.append(candidate)
        meta["rule"] = "seeded_random_sample"
        meta["seed"] = config["seed"]
        meta["note"] = (
            "the declared space (%d combinations) is too large to stride inside the runtime "
            "budget; combinations were drawn with random.Random(%d), whose seed is recorded, and "
            "later phases add the points the draw missed" % (total, config["seed"])
        )
        return sampled_fast, meta
    sampled: list[tuple[Decimal, ...]] = []
    counter = 0
    for settings in iterate_product(model.domains):
        if counter % stride == 0:
            sampled.append(settings)
        counter += 1
        if len(sampled) >= cap:
            break
    if sampled:
        meta["rule"] = "deterministic_stride"
        meta["stride"] = stride
        meta["note"] = (
            "declared finite domain exceeds the grid cap; every %d-th declared combination is "
            "evaluated in declaration order (reproducible, no randomness). Later phases add "
            "promising points that the stride skipped." % stride
        )
        return sampled, meta

    rng = random.Random(config["seed"])
    sampled = []
    seen: set[tuple[Decimal, ...]] = set()
    guard = 0
    while len(sampled) < cap and guard < cap * 30:
        candidate = tuple(rng.choice(domain) for domain in model.domains)
        guard += 1
        if candidate in seen:
            continue
        seen.add(candidate)
        sampled.append(candidate)
    meta["rule"] = "seeded_random_sample"
    meta["seed"] = config["seed"]
    meta["note"] = (
        "the declared finite domain is too large for a stride inside the runtime budget; "
        "combinations are drawn with random.Random(%d) and the seed is recorded" % config["seed"]
    )
    return sampled, meta


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


def normalisation_ranges(model: Model, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    feasible = [r for r in rows if r["status"] == "feasible" and r["objectives"]]
    pool = feasible or [r for r in rows if r["objectives"]]
    out: dict[str, dict[str, Any]] = {}
    for objective in model.objectives:
        oid = objective["id"]
        values = [r["objectives"][oid] for r in pool if oid in r["objectives"]]
        if values:
            out[oid] = {"min": min(values), "max": max(values), "pool": "feasible" if feasible else "evaluated"}
    return out


def score_row(model: Model, row: dict[str, Any], ranges: dict[str, dict[str, Any]]) -> None:
    if not row["objectives"]:
        row["composite_score"] = None
        return
    if len(model.objectives) == 1:
        objective = model.objectives[0]
        value = row["objectives"].get(objective["id"])
        if value is None:
            row["composite_score"] = None
            return
        row["composite_score"] = (
            value if objective["direction"] == "maximize" else -value
        )
        return
    if not ranges:
        row["composite_score"] = None
        return
    weights = {o["id"]: to_decimal(o["weight"]) for o in model.objectives}
    total_weight = sum(weights.values()) or Decimal(1)
    score = Decimal(0)
    for objective in model.objectives:
        oid = objective["id"]
        if oid not in row["objectives"] or oid not in ranges:
            continue
        low = ranges[oid]["min"]
        high = ranges[oid]["max"]
        value = row["objectives"][oid]
        if high == low:
            normalised = Decimal(1)
        else:
            normalised = (value - low) / (high - low)
            if objective["direction"] == "minimize":
                normalised = Decimal(1) - normalised
        score += weights[oid] * normalised
    row["composite_score"] = score / total_weight


def score_rows(model: Model, rows: list[dict[str, Any]], ranges: dict[str, dict[str, Any]]) -> None:
    for row in rows:
        score_row(model, row, ranges)


def rank_key(row: dict[str, Any]) -> tuple[Any, ...]:
    score = row.get("composite_score")
    score_value = score if isinstance(score, Decimal) else Decimal(-(10**9))
    cost = None
    time_hours = None
    for item in row["budget"]:
        kind = str(item.get("kind")).lower()
        if kind in {"cost", "currency", "budget"} and item.get("used") is not None:
            cost = item["used"]
        if kind in {"time", "hours", "time_hours"} and item.get("used") is not None:
            time_hours = item["used"]
    index = int(row["candidate_id"].split("-")[1])
    return (
        -score_value,
        cost if cost is not None else Decimal(0),
        time_hours if time_hours is not None else Decimal(0),
        index,
    )


def best_feasible(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    feasible = [
        r for r in rows if r["status"] == "feasible" and r.get("composite_score") is not None
    ]
    if not feasible:
        return None
    return sorted(feasible, key=rank_key)[0]


# --------------------------------------------------------------------------
# Candidate evaluation
# --------------------------------------------------------------------------


class Evaluator:
    def __init__(self, model: Model):
        self.model = model
        self.param_names = [p["name"] for p in model.parameters]
        self.validation = model.validation_charge()
        self.validation_env = {
            "validation_runs": to_decimal(self.validation["extra_runs"]),
            "validation_cost": to_decimal(self.validation["extra_cost"]),
            "validation_hours": to_decimal(self.validation["extra_hours"]),
            "validation_consumables": to_decimal(self.validation["extra_consumables"]),
        }
        self.candidates: list[dict[str, Any]] = []
        self.by_key: dict[tuple[Decimal, ...], dict[str, Any]] = {}
        self.evaluations = 0
        self.ranges: dict[str, dict[str, Any]] = {}

    def setting_key(self, setting: dict[str, Any]) -> tuple[Decimal, ...] | None:
        key: list[Decimal] = []
        for name, domain in zip(self.param_names, self.model.domains):
            if name not in setting:
                return None
            value = dec_or_none(setting[name])
            if value is None:
                return None
            if value not in domain:
                return None
            key.append(value)
        return tuple(key)

    def evaluate(
        self,
        settings: tuple[Decimal, ...],
        phase: str,
        reason: str,
        allow_new: bool = True,
    ) -> dict[str, Any] | None:
        key = tuple(settings)
        if key in self.by_key:
            row = self.by_key[key]
            row["phases"].append(phase)
            return row
        if not allow_new:
            return None
        self.evaluations += 1
        candidate_id = "C-%04d" % self.evaluations
        env: dict[str, Any] = dict(self.model.constants)
        env.update(zip(self.param_names, key))
        env.update(self.validation_env)
        row: dict[str, Any] = {
            "candidate_id": candidate_id,
            "setting": {name: value for name, value in zip(self.param_names, key)},
            "first_phase": phase,
            "phases": [phase],
            "reason": reason,
            "derived": {},
            "hard_constraints": [],
            "soft_constraints": [],
            "objectives": {},
            "objective_values": {},
            "budget": [],
            "status": "unknown",
            "failing_checks": [],
            "attribution": [],
            "slack": {},
            "composite_score": None,
        }
        try:
            for definition in self.model.derived:
                value = evaluate_number(definition["expression"], env)
                env[definition["name"]] = value
                row["derived"][definition["name"]] = {
                    "value": value,
                    "unit": definition.get("unit", ""),
                    "expression": definition["expression"],
                    "evidence_ids": evidence_ids_of(definition),
                }
            unknown_reasons: list[str] = []
            for constraint in self.model.hard_constraints:
                try:
                    passed, slack = evaluate_constraint(constraint["expression"], env)
                except ModelError as exc:
                    unknown_reasons.append("%s: %s" % (constraint["id"], exc))
                    row["hard_constraints"].append(
                        {
                            "id": constraint["id"],
                            "kind": constraint.get("kind"),
                            "expression": constraint["expression"],
                            "meaning": constraint.get("meaning", ""),
                            "status": "unknown",
                            "slack": None,
                            "evidence_ids": constraint["evidence_ids"],
                            "error": str(exc),
                        }
                    )
                    continue
                row["hard_constraints"].append(
                    {
                        "id": constraint["id"],
                        "kind": constraint.get("kind"),
                        "expression": constraint["expression"],
                        "meaning": constraint.get("meaning", ""),
                        "status": "pass" if passed else "fail",
                        "slack": slack,
                        "evidence_ids": constraint["evidence_ids"],
                    }
                )
                if slack is not None:
                    row["slack"][constraint["id"]] = slack
                if not passed:
                    offending = self._offending(constraint["expression"], env)
                    row["failing_checks"].append(constraint["id"])
                    row["attribution"].append(
                        {
                            "status": "rejected",
                            "failing_check": constraint["id"],
                            "check_kind": constraint.get("kind"),
                            "field": offending.get("field"),
                            "offending_value": offending.get("value"),
                            "limit": offending.get("limit"),
                            "slack": slack,
                            "reason": constraint.get("meaning")
                            or "hard constraint failed: %s" % constraint["expression"],
                            "expression": constraint["expression"],
                            "evidence_ids": constraint["evidence_ids"],
                        }
                    )
            for item in self.model.budget_items:
                try:
                    quantity = item["quantity"]
                    if any(ch in quantity for ch in "+-*/() "):
                        used = evaluate_number(quantity, env)
                    else:
                        used = to_decimal(env[quantity])
                except (ModelError, KeyError) as exc:
                    unknown_reasons.append("%s: %s" % (item["id"], exc))
                    row["budget"].append(
                        {
                            "id": item["id"],
                            "kind": item.get("kind"),
                            "quantity": item["quantity"],
                            "limit": to_decimal(item["limit"]),
                            "unit": item.get("unit", ""),
                            "used": None,
                            "status": "unknown",
                            "slack": None,
                            "evidence_ids": item["evidence_ids"],
                            "error": str(exc),
                        }
                    )
                    continue
                limit = to_decimal(item["limit"])
                slack = limit - used
                status = "pass" if used <= limit else "fail"
                row["budget"].append(
                    {
                        "id": item["id"],
                        "kind": item.get("kind"),
                        "quantity": item["quantity"],
                        "limit": limit,
                        "unit": item.get("unit", ""),
                        "used": used,
                        "status": status,
                        "slack": slack,
                        "evidence_ids": item["evidence_ids"],
                    }
                )
                row["slack"][item["id"]] = slack
                if status == "fail":
                    row["failing_checks"].append(item["id"])
                    row["attribution"].append(
                        {
                            "status": "rejected",
                            "failing_check": item["id"],
                            "check_kind": item.get("kind"),
                            "field": item["quantity"],
                            "offending_value": used,
                            "limit": limit,
                            "slack": slack,
                            "reason": "%s = %s %s exceeds the declared limit %s %s"
                            % (
                                item["quantity"],
                                used,
                                item.get("unit", ""),
                                limit,
                                item.get("unit", ""),
                            ),
                            "expression": "%s <= %s" % (item["quantity"], limit),
                            "evidence_ids": item["evidence_ids"],
                        }
                    )
            for constraint in self.model.soft_constraints:
                try:
                    passed, slack = evaluate_constraint(constraint["expression"], env)
                except ModelError as exc:
                    row["soft_constraints"].append(
                        {"id": constraint["id"], "status": "unknown", "error": str(exc)}
                    )
                    continue
                row["soft_constraints"].append(
                    {
                        "id": constraint["id"],
                        "kind": constraint.get("kind"),
                        "meaning": constraint.get("meaning", ""),
                        "status": "pass" if passed else "fail",
                        "slack": slack,
                        "evidence_ids": constraint["evidence_ids"],
                    }
                )
            for objective in self.model.objectives:
                try:
                    value = evaluate_number(objective["expression"], env)
                except ModelError as exc:
                    unknown_reasons.append("%s: %s" % (objective["id"], exc))
                    continue
                row["objectives"][objective["id"]] = value
                row["objective_values"][objective["id"]] = {
                    "value": value,
                    "unit": objective.get("unit", ""),
                    "direction": objective["direction"],
                    "expression": objective["expression"],
                }
            if row["failing_checks"]:
                row["status"] = "infeasible"
            elif unknown_reasons:
                row["status"] = "unknown"
                row["unknown_reasons"] = unknown_reasons
            else:
                row["status"] = "feasible"
        except ModelError as exc:
            row["status"] = "unknown"
            row["unknown_reasons"] = [str(exc)]
            row["attribution"].append(
                {
                    "status": "indeterminate",
                    "failing_check": "model_evaluation",
                    "check_kind": "engine",
                    "field": None,
                    "offending_value": None,
                    "limit": None,
                    "slack": None,
                    "reason": str(exc),
                    "expression": None,
                    "evidence_ids": [],
                }
            )
        row["subscores"] = self._subscores(row)
        score_row(self.model, row, self.ranges)
        self.candidates.append(row)
        self.by_key[key] = row
        return row

    def _offending(self, expression: str, env: dict[str, Any]) -> dict[str, Any]:
        """Best-effort attribution for a failed constraint: which parameter and value."""
        try:
            tree = ast.parse(expression, mode="eval")
            body = tree.body
            names: list[str] = []
            if isinstance(body, ast.Compare):
                for node in [body.left] + list(body.comparators):
                    for child in ast.walk(node):
                        if isinstance(child, ast.Name) and child.id in env:
                            names.append(child.id)
            else:
                for child in ast.walk(body):
                    if isinstance(child, ast.Name) and child.id in env:
                        names.append(child.id)
            param_names = [n for n in names if n in self.param_names]
            field = param_names[0] if param_names else (names[0] if names else None)
            value = env.get(field) if field else None
            limit = None
            if isinstance(body, ast.Compare) and len(body.comparators) == 1:
                try:
                    limit = SafeEvaluator(env).visit(body.comparators[0])
                except ModelError:
                    limit = None
            return {
                "field": field,
                "value": value,
                "limit": limit if not isinstance(limit, bool) else None,
            }
        except SyntaxError:
            return {"field": None, "value": None, "limit": None}

    def _subscores(self, row: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"status": row["status"]}
        for objective_id, block in row["objective_values"].items():
            out[objective_id] = block["value"]
        margins = [v for v in row["slack"].values() if v is not None]
        out["min_constraint_slack"] = min(margins) if margins else None
        out["failing_check_count"] = len(row["failing_checks"])
        return out


# --------------------------------------------------------------------------
# Surrogate helpers
# --------------------------------------------------------------------------


def features(model: Model, key: tuple[Decimal, ...]) -> list[float]:
    """Quadratic response-surface features: intercept, linear, square, pairwise.

    Pairwise terms matter: a compensated ridge (for example temperature x time at
    constant thermal dose) is invisible to a purely additive model, which is
    exactly where coordinate descent stalls.
    """
    scaled: list[float] = []
    for value, domain in zip(key, model.domains):
        low, high = domain[0], domain[-1]
        if high == low:
            scaled.append(0.0)
        else:
            scaled.append(float((value - low) / (high - low)) * 2.0 - 1.0)
    out: list[float] = [1.0]
    out.extend(scaled)
    out.extend(x * x for x in scaled)
    for i in range(len(scaled)):
        for j in range(i + 1, len(scaled)):
            out.append(scaled[i] * scaled[j])
    return out


def solve_ridge(design: list[list[float]], targets: list[float], lam: float) -> list[float]:
    """Normal-equation ridge regression with partial pivoting (stdlib only)."""
    n = len(design[0]) if design else 0
    if n == 0:
        return []
    ata = [[0.0] * n for _ in range(n)]
    atb = [0.0] * n
    for row, target in zip(design, targets):
        for i in range(n):
            atb[i] += row[i] * target
            for j in range(n):
                ata[i][j] += row[i] * row[j]
    for i in range(n):
        ata[i][i] += lam
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(ata[r][col]))
        if abs(ata[pivot][col]) < 1e-12:
            continue
        ata[col], ata[pivot] = ata[pivot], ata[col]
        atb[col], atb[pivot] = atb[pivot], atb[col]
        pivot_value = ata[col][col]
        for j in range(col, n):
            ata[col][j] /= pivot_value
        atb[col] /= pivot_value
        for r in range(n):
            if r == col:
                continue
            factor = ata[r][col]
            if factor == 0.0:
                continue
            for j in range(col, n):
                ata[r][j] -= factor * ata[col][j]
            atb[r] -= factor * atb[col]
    return atb


def predict(weights: list[float], row_features: list[float]) -> float:
    return float(sum(w * x for w, x in zip(weights, row_features)))


# --------------------------------------------------------------------------
# Sensitivity
# --------------------------------------------------------------------------


def _budget_used(row: dict[str, Any], kinds: set[str]) -> Decimal | None:
    for item in row["budget"]:
        if str(item.get("kind")).lower() in kinds and item.get("used") is not None:
            return item["used"]
    return None


def _constraint_kind(model: Model, cid: str) -> str:
    for constraint in model.hard_constraints:
        if constraint["id"] == cid:
            return str(constraint.get("kind") or "declared")
    for item in model.budget_items:
        if item["id"] == cid:
            return str(item.get("kind") or "cost")
    return "declared"


def contiguous_interval(
    domain: list[Decimal], feasible: list[Decimal], base: Decimal
) -> dict[str, Any]:
    feasible_set = set(feasible)
    indices = [index for index, value in enumerate(domain) if value in feasible_set]
    if not indices:
        return {"status": "none_feasible", "values": [], "min": None, "max": None}
    if base not in feasible_set:
        return {
            "status": "baseline_infeasible",
            "values": [domain[i] for i in indices],
            "min": domain[indices[0]],
            "max": domain[indices[-1]],
        }
    position = domain.index(base)
    low = position
    while (low - 1) in indices:
        low -= 1
    high = position
    while (high + 1) in indices:
        high += 1
    window = [domain[i] for i in range(low, high + 1)]
    return {
        "status": "contiguous",
        "values": window,
        "min": window[0],
        "max": window[-1],
        "domain_index_range": [low, high],
    }


def sensitivity(
    model: Model,
    evaluator: Evaluator,
    recommended: dict[str, Any] | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "method": "one-at-a-time-at-recommendation",
        "parameters": [],
        "tornado": [],
        "binding_constraints": [],
        "cost_sensitivity": [],
        "measurement_resolution": [],
    }
    if recommended is None:
        out["note"] = (
            "no feasible recommendation exists, so one-at-a-time sensitivity has no baseline "
            "point; see relaxation_analysis and the failing_check histogram instead"
        )
        return out
    base_key = tuple(recommended["setting"][p["name"]] for p in model.parameters)
    base_score = recommended.get("composite_score") or Decimal(0)
    differences: list[dict[str, Any]] = []
    cost_sensitivity: list[dict[str, Any]] = []
    for position, parameter in enumerate(model.parameters):
        name = parameter["name"]
        rows: list[dict[str, Any]] = []
        feasible_values: list[Decimal] = []
        for value in model.domains[position]:
            key = list(base_key)
            key[position] = value
            row = evaluator.evaluate(
                tuple(key), "sensitivity", "one-at-a-time sweep of %s at the recommended point" % name
            )
            if row is None:
                continue
            rows.append(
                {
                    "value": value,
                    "status": row["status"],
                    "failing_checks": row["failing_checks"],
                    "objective": next(iter(row["objectives"].values()), None),
                    "composite_score": row.get("composite_score"),
                    "cost": _budget_used(row, {"cost", "currency", "budget"}),
                    "time_hours": _budget_used(row, {"time", "hours", "time_hours"}),
                    "candidate_id": row["candidate_id"],
                }
            )
            if row["status"] == "feasible":
                feasible_values.append(value)
        interval = contiguous_interval(model.domains[position], feasible_values, base_key[position])
        deltas = [
            r["composite_score"] - base_score
            for r in rows
            if r["status"] == "feasible" and r["composite_score"] is not None
        ]
        spread = (max(deltas) - min(deltas)) if deltas else None
        out["parameters"].append(
            {
                "name": name,
                "unit": parameter.get("unit", ""),
                "declared_domain": model.domains[position],
                "recommended_value": base_key[position],
                "feasible_interval": interval,
                "feasible_value_count": len(feasible_values),
                "sweep": rows,
                "composite_spread": spread,
                "evidence_ids": evidence_ids_of(parameter),
            }
        )
        if spread is not None:
            differences.append(
                {
                    "parameter": name,
                    "composite_spread": spread,
                    "feasible_value_count": len(feasible_values),
                    "domain_size": len(model.domains[position]),
                    "sweep_cost": "one evaluation per declared domain value",
                }
            )
        costs = [r["cost"] for r in rows if r["cost"] is not None]
        objectives = [r["objective"] for r in rows if r["objective"] is not None]
        cost_sensitivity.append(
            {
                "parameter": name,
                "cost_range_over_domain": (max(costs) - min(costs)) if len(costs) >= 2 else None,
                "objective_range_over_domain": (
                    max(objectives) - min(objectives) if len(objectives) >= 2 else None
                ),
            }
        )
    differences.sort(key=lambda item: item["composite_spread"], reverse=True)
    out["tornado"] = differences
    margins = [(cid, slack) for cid, slack in recommended["slack"].items() if slack is not None]
    margins.sort(key=lambda item: item[1])
    out["binding_constraints"] = [
        {
            "id": cid,
            "slack": slack,
            "kind": _constraint_kind(model, cid),
            "note": "the smallest positive slack at the recommended point bounds further movement",
        }
        for cid, slack in margins[:5]
    ]
    out["cost_sensitivity"] = cost_sensitivity
    acceptance = model.objectives[0].get("acceptance") if model.objectives else None
    base_objective = next(iter(recommended["objectives"].values()), None)
    if isinstance(acceptance, dict) and base_objective is not None:
        cv = dec_or_none(acceptance.get("cv_pct"))
        replicates = dec_or_none(acceptance.get("replicates"))
        if cv is not None and replicates is not None and replicates > 0:
            noise = abs(to_decimal(base_objective)) * cv / Decimal(100) / replicates.sqrt()
            for item in cost_sensitivity:
                if item["objective_range_over_domain"] is None:
                    continue
                out["measurement_resolution"].append(
                    {
                        "parameter": item["parameter"],
                        "measurement_noise_estimate": noise,
                        "objective_range_over_domain": item["objective_range_over_domain"],
                        "distinguishable": item["objective_range_over_domain"] > noise,
                        "cv_pct": cv,
                        "replicates": replicates,
                        "basis": "standard error of the mean implied by the declared CV and replicate count",
                        "note": (
                            "domain effect exceeds the stated resolution, so the parameter is "
                            "worth moving"
                            if item["objective_range_over_domain"] > noise
                            else "domain effect is below the stated resolution; do not "
                            "over-interpret a small move of this parameter"
                        ),
                    }
                )
    out["note"] = (
        "One-at-a-time sweeps hold every other parameter at the recommended value. They expose "
        "local robustness and per-parameter feasible intervals, not the global interaction "
        "surface; interactions are covered by the coordinate-descent and bayes-lite phases."
    )
    return out


# --------------------------------------------------------------------------
# Optimisation driver
# --------------------------------------------------------------------------


def optimise(model: Model) -> dict[str, Any]:
    config = model.search_config()
    evaluator = Evaluator(model)
    settings, grid_meta = grid_settings(model, config)
    validation = model.validation_charge()
    trace: dict[str, Any] = {
        "engine": ENGINE,
        "engine_version": ENGINE_VERSION,
        "engine_constants": ENGINE_CONSTANTS,
        "model_id": model.model_id,
        "case_id": model.case_id,
        "model_sha256": model.sha256,
        "model_notice": model.raw.get("notice", ""),
        "search_config": config,
        "validation_charge": validation,
        "interpretation_limit": (
            "Arithmetic and predicted feasibility under the declared prospective constraints. "
            "Not experimental validation, not a vendor booking, not a safety approval, and not a "
            "measured future response."
        ),
    }
    trace["objective"] = [
        {
            "id": objective["id"],
            "expression": objective["expression"],
            "direction": objective["direction"],
            "unit": objective.get("unit", ""),
            "weight": str(objective["weight"]),
            "measurement": objective.get("measurement", {}),
            "acceptance": objective.get("acceptance", {}),
            "evidence_ids": evidence_ids_of(objective),
        }
        for objective in model.objectives
    ]
    trace["parameters"] = [
        {
            "name": parameter["name"],
            "unit": parameter.get("unit", ""),
            "domain": domain,
            "domain_size": len(domain),
            "domain_source": parameter.get("domain_source", ""),
            "equipment_range": parameter.get("equipment_range"),
            "material_limit": parameter.get("material_limit"),
            "safety_limit": parameter.get("safety_limit"),
            "evidence_ids": evidence_ids_of(parameter),
        }
        for parameter, domain in zip(model.parameters, model.domains)
    ]
    trace["constraints"] = [
        {
            "id": constraint["id"],
            "kind": constraint.get("kind"),
            "expression": constraint["expression"],
            "meaning": constraint.get("meaning", ""),
            "evidence_ids": constraint["evidence_ids"],
        }
        for constraint in model.hard_constraints
    ]
    trace["soft_constraints"] = [
        {
            "id": constraint["id"],
            "kind": constraint.get("kind"),
            "expression": constraint["expression"],
            "meaning": constraint.get("meaning", ""),
            "evidence_ids": constraint["evidence_ids"],
        }
        for constraint in model.soft_constraints
    ]
    trace["budget"] = [
        {
            "id": item["id"],
            "kind": item.get("kind"),
            "quantity": item["quantity"],
            "limit": to_decimal(item["limit"]),
            "unit": item.get("unit", ""),
            "evidence_ids": item["evidence_ids"],
        }
        for item in model.budget_items
    ]

    # -- phase 1: grid ------------------------------------------------
    grid_rows: list[dict[str, Any]] = []
    for sequence, key in enumerate(settings, start=1):
        row = evaluator.evaluate(
            key, "grid", "grid point %d of %d planned grid points" % (sequence, len(settings))
        )
        if row is not None:
            grid_rows.append(row)
    evaluator.ranges = normalisation_ranges(model, grid_rows)
    score_rows(model, evaluator.candidates, evaluator.ranges)
    trace["normalisation"] = {
        "rule": ENGINE_CONSTANTS["normalisation_rule"],
        "basis": "the grid phase",
        "ranges": evaluator.ranges,
        "note": (
            "Composite scores are fixed on one scale for the whole search, so a point added by a "
            "later phase is comparable with the grid. A single objective with weight 1 gives "
            "score = (value - min) / (max - min) for maximise, reversed for minimise."
        ),
    }
    best_grid = best_feasible(grid_rows)
    trace["grid_phase"] = {
        "rule": grid_meta["rule"],
        "note": grid_meta["note"],
        "cartesian_size": grid_meta["cartesian_size"],
        "grid_cap": grid_meta["grid_cap"],
        "evaluated": len(grid_rows),
        "feasible": len([r for r in grid_rows if r["status"] == "feasible"]),
        "infeasible": len([r for r in grid_rows if r["status"] == "infeasible"]),
        "unknown": len([r for r in grid_rows if r["status"] == "unknown"]),
        "best_candidate": best_grid["candidate_id"] if best_grid else None,
        "best_setting": best_grid["setting"] if best_grid else None,
        "top_feasible": [
            {
                "candidate_id": row["candidate_id"],
                "setting": row["setting"],
                "composite_score": row.get("composite_score"),
                "objectives": row["objective_values"],
                "min_constraint_slack": row["subscores"].get("min_constraint_slack"),
            }
            for row in sorted(
                [r for r in grid_rows if r["status"] == "feasible"], key=rank_key
            )[:5]
        ],
    }

    # -- phase 2: coordinate descent -----------------------------------
    cd_rounds: list[dict[str, Any]] = []
    current = best_grid
    param_names = [p["name"] for p in model.parameters]
    if current is not None and config["coordinate_descent"]["enabled"]:
        accept_threshold = to_decimal(config["coordinate_descent"]["accept_min_improvement"])
        order = [name for name in config["coordinate_descent"]["order"] if name in param_names]
        order = order or param_names
        passes_run = 0
        for pass_index in range(config["coordinate_descent"]["passes"]):
            passes_run = pass_index + 1
            improved_in_pass = False
            for name in order:
                position = param_names.index(name)
                base_value = current["setting"][name]
                base_score = current["composite_score"]
                trials: list[dict[str, Any]] = []
                best_local = current
                for value in model.domains[position]:
                    if value == base_value:
                        continue
                    if evaluator.evaluations >= config["max_evaluations"]:
                        break
                    key = [current["setting"][p["name"]] for p in model.parameters]
                    key[position] = value
                    row = evaluator.evaluate(
                        tuple(key),
                        "coordinate_descent",
                        "coordinate descent pass %d: move %s from %s to %s"
                        % (pass_index + 1, name, base_value, value),
                    )
                    if row is None:
                        continue
                    trials.append(
                        {
                            "value": value,
                            "status": row["status"],
                            "candidate_id": row["candidate_id"],
                            "failing_checks": row["failing_checks"],
                            "composite_score": row.get("composite_score"),
                            "delta_vs_base": (
                                row["composite_score"] - base_score
                                if row.get("composite_score") is not None and base_score is not None
                                else None
                            ),
                        }
                    )
                    if row["status"] == "feasible" and row.get("composite_score") is not None:
                        trial_score = row["composite_score"]
                        qualifies = (
                            base_score is None
                            or trial_score > base_score + accept_threshold
                        )
                        if qualifies and (
                            best_local is current
                            or best_local.get("composite_score") is None
                            or trial_score > best_local["composite_score"]
                        ):
                            best_local = row
                accepted = best_local is not current
                if accepted:
                    current = best_local
                    improved_in_pass = True
                cd_rounds.append(
                    {
                        "pass": pass_index + 1,
                        "parameter": name,
                        "from": base_value,
                        "to": current["setting"][name] if accepted else base_value,
                        "accepted": accepted,
                        "accept_rule": (
                            "accept only a feasible point whose composite score improves by more "
                            "than the declared accept_min_improvement (%s)" % accept_threshold
                        ),
                        "trials": trials,
                    }
                )
                if evaluator.evaluations >= config["max_evaluations"]:
                    break
            if not improved_in_pass:
                break
            if evaluator.evaluations >= config["max_evaluations"]:
                break
    trace["coordinate_descent_phase"] = {
        "enabled": config["coordinate_descent"]["enabled"],
        "passes_run": len({round_["pass"] for round_ in cd_rounds}),
        "parameter_order": config["coordinate_descent"]["order"],
        "rounds": cd_rounds,
        "final_candidate": current["candidate_id"] if current else None,
        "final_setting": current["setting"] if current else None,
        "accept_rule": (
            "a move is accepted only when the new point is feasible and its composite score "
            "improves by more than the declared accept_min_improvement"
        ),
    }

    # -- phase 3: Bayesian-lite sequential design ----------------------
    bo_config = config["bayes_lite"]
    bo_rounds: list[dict[str, Any]] = []
    stop_reason = ""
    space_basis = "not used"
    if bo_config["enabled"] and bo_config["iterations"] > 0 and evaluator.candidates:
        total_space = grid_meta["cartesian_size"]
        if total_space <= 20000:
            space = list(iterate_product(model.domains))
            space_basis = "every declared combination (Cartesian space small enough to rank)"
        else:
            draw_rng = random.Random(config["seed"] + 1)
            seen_space = set(settings)
            extra: list[tuple[Decimal, ...]] = []
            target_extra = min(2000, max(200, int(config["grid"]["max_points"])))
            guard = 0
            while len(extra) < target_extra and guard < target_extra * 40:
                candidate = tuple(draw_rng.choice(domain) for domain in model.domains)
                guard += 1
                if candidate in seen_space:
                    continue
                seen_space.add(candidate)
                extra.append(candidate)
            space = settings + extra
            space_basis = (
                "the grid-phase settings plus %d seeded candidates drawn with "
                "random.Random(seed + 1), because the declared Cartesian space (%d combinations) "
                "exceeds the ranking cap of 20000" % (len(extra), total_space)
            )
        untried = [key for key in space if key not in evaluator.by_key]
        rng = random.Random(config["seed"])
        init_rows: list[dict[str, Any]] = []
        if untried and bo_config["init_points"] > 0:
            pick_count = min(bo_config["init_points"], len(untried))
            picks = rng.sample(untried, pick_count)
            for key in picks:
                if evaluator.evaluations >= config["max_evaluations"]:
                    break
                row = evaluator.evaluate(
                    key,
                    "bayes_lite_init",
                    "seeded initial design point, random.Random(%d)" % config["seed"],
                )
                if row is not None:
                    init_rows.append(
                        {
                            "candidate_id": row["candidate_id"],
                            "setting": row["setting"],
                            "status": row["status"],
                            "composite_score": row.get("composite_score"),
                        }
                    )
            bo_rounds.append(
                {
                    "phase": "initial_design",
                    "seed": config["seed"],
                    "picked": init_rows,
                    "note": "deterministic given the seed; the seed is recorded in this trace",
                }
            )
        patience_left = config["stop"]["patience_rounds"]
        min_improvement_pct = to_decimal(config["stop"]["min_improvement_pct"])
        exploration = to_decimal(bo_config["exploration"])
        for iteration in range(bo_config["iterations"]):
            if evaluator.evaluations >= config["max_evaluations"]:
                stop_reason = "max_evaluations_reached"
                break
            evaluated = [r for r in evaluator.candidates if r.get("composite_score") is not None]
            if len(evaluated) < 2:
                stop_reason = "surrogate_undefined"
                break
            design = [
                features(model, tuple(r["setting"][p["name"]] for p in model.parameters))
                for r in evaluated
            ]
            targets = [float(r["composite_score"]) for r in evaluated]
            target_mean = sum(targets) / len(targets)
            variance = sum((t - target_mean) ** 2 for t in targets) / len(targets)
            target_std = math.sqrt(variance) if variance > 0 else 1.0
            z_targets = [(t - target_mean) / target_std for t in targets]
            weights = solve_ridge(design, z_targets, float(RIDGE_LAMBDA))
            predictions = [predict(weights, row) for row in design]
            residuals = [t - p for t, p in zip(z_targets, predictions)]
            mse = sum(r * r for r in residuals) / max(1, len(residuals))
            feasible_flags = [1.0 if r["status"] == "feasible" else 0.0 for r in evaluated]
            feasibility_weights = solve_ridge(design, feasible_flags, float(RIDGE_LAMBDA))
            feasible_z = [z for z, flag in zip(z_targets, feasible_flags) if flag > 0]
            feasible_scores = [
                float(r["composite_score"]) for r in evaluated if r["status"] == "feasible"
            ]
            best_score = max(feasible_scores) if feasible_scores else max(targets)
            best_z = max(feasible_z) if feasible_z else max(z_targets)
            pool = [key for key in space if key not in evaluator.by_key]
            if not pool:
                stop_reason = "search_space_exhausted"
                break
            stride = max(1, int(math.ceil(len(design) / 80.0)))
            design_sample = design[::stride]
            ranked: list[tuple[float, int, tuple[Decimal, ...], float, float, float]] = []
            for index, key in enumerate(pool):
                row_features = features(model, key)
                mean = predict(weights, row_features)
                feasible_logit = predict(feasibility_weights, row_features)
                p_feasible = 1.0 / (1.0 + math.exp(-2.0 * max(-30.0, min(30.0, feasible_logit))))
                nearest = min(
                    (
                        math.sqrt(
                            sum((a - b) ** 2 for a, b in zip(row_features[1:], other[1:]))
                        )
                        for other in design_sample
                    ),
                    default=1.0,
                )
                distance_factor = 0.5 + 0.5 * min(1.0, nearest / 2.0)
                z_uncertainty = math.sqrt(max(mse, 0.0) + float(RIDGE_LAMBDA)) * distance_factor
                gain = mean - best_z
                acquisition = p_feasible * (
                    mean + float(exploration) * z_uncertainty
                ) - (1.0 - p_feasible)
                ranked.append((acquisition, -index, key, mean, z_uncertainty, p_feasible))
            ranked.sort(reverse=True)
            acquisition_value, _, chosen, mean_z, z_uncertainty, p_feasible = ranked[0]
            mean = mean_z * target_std + target_mean
            uncertainty = z_uncertainty * target_std
            row = evaluator.evaluate(
                chosen,
                "bayes_lite",
                "surrogate-ranked sequential point, acquisition %.6f" % acquisition_value,
            )
            if row is None:
                stop_reason = "candidate_cached"
                break
            improvement = (
                float(row["composite_score"]) - best_score
                if row["status"] == "feasible" and row.get("composite_score") is not None
                else 0.0
            )
            relative_pct = (improvement / max(abs(best_score), 1e-9)) * 100.0
            bo_rounds.append(
                {
                    "phase": "sequential",
                    "iteration": iteration + 1,
                    "predicted_gain_z": mean_z - best_z,
                    "predicted_p_feasible": p_feasible,
                    "surrogate": bo_config["surrogate"],
                    "acquisition": bo_config["acquisition"],
                    "seed": config["seed"],
                    "acquisition_value": acquisition_value,
                    "predicted_composite": mean,
                    "predicted_gain_vs_incumbent": None,
                    "uncertainty": uncertainty,
                    "uncertainty_rule": (
                        "residual scale x a distance factor in [0.5, 1.0]; the factor is bounded "
                        "so an unsampled corner cannot dominate the acquisition by distance alone"
                    ),
                    "chosen": row["candidate_id"],
                    "setting": row["setting"],
                    "status": row["status"],
                    "observed_composite": row.get("composite_score"),
                    "observed_improvement": improvement
                    if row.get("composite_score") is not None
                    else None,
                    "relative_change_pct": relative_pct,
                    "acquisition_rule": (
                        "p_feasible * (mean_predicted_z + exploration_weight * uncertainty_z) "
                        "- (1 - p_feasible); p_feasible comes from a second ridge fit on the "
                        "feasibility indicator, so the constrained phase does not spend picks on "
                        "regions the constraint model has already shown to be infeasible, while "
                        "no candidate is hard-filtered and an unexpected feasible region can "
                        "still be discovered"
                    ),
                    "residual_mse": mse,
                    "target_standardisation": {
                        "mean": target_mean,
                        "std": target_std,
                        "note": "the surrogate is fitted on standardised composite scores, so the "
                        "exploration weight is comparable across response scales",
                    },
                }
            )
            if improvement > 0 and relative_pct >= float(min_improvement_pct):
                patience_left = config["stop"]["patience_rounds"]
            else:
                patience_left -= 1
                if patience_left <= 0:
                    stop_reason = "patience_exhausted"
                    break
    else:
        stop_reason = "bayes_lite_disabled"

    # -- plans, then the recommendation ---------------------------------
    # Plan settings are evaluated before the recommendation so that every
    # comparison uses one scored candidate set.
    plan_block = assess_plans(model, evaluator)
    best = best_feasible(evaluator.candidates)
    if best is None:
        if stop_reason and stop_reason != "no_feasible_point":
            trace["search_ended_by"] = stop_reason
        stop_reason = "no_feasible_point"
    elif not stop_reason:
        stop_reason = "converged_and_stop_rules_satisfied"

    sensitivity_block = sensitivity(model, evaluator, best)
    recommendation = (
        build_recommendation(model, best, sensitivity_block, evaluator) if best else None
    )
    finalize_plans(plan_block, best)

    trace["bayes_lite_phase"] = {
        "enabled": bo_config["enabled"],
        "ranking_pool": space_basis,
        "distance_reference_points": "at most 80 evenly spaced evaluated points",
        "seed": config["seed"],
        "exploration": bo_config["exploration"],
        "surrogate": bo_config["surrogate"],
        "acquisition": bo_config["acquisition"],
        "ridge_lambda": str(RIDGE_LAMBDA),
        "rounds": bo_rounds,
    }
    trace["stop_decision"] = {
        "criterion": stop_reason,
        "evaluations_used": evaluator.evaluations,
        "max_evaluations": config["max_evaluations"],
        "patience_rounds": config["stop"]["patience_rounds"],
        "min_improvement_pct": config["stop"]["min_improvement_pct"],
        "declared_rationale": config["stop"]["declared_rationale"],
        "candidates_still_untried": max(
            0,
            (grid_meta["cartesian_size"]
             if grid_meta["cartesian_size"] <= 20000
             else len(settings))
            - len(evaluator.by_key),
        ),
        "explanation": (
            "The recommendation is the best feasible point among every candidate evaluated in "
            "every phase. The stop criterion explains why the search ended; it is not a claim "
            "that the declared domain contains nothing better."
        ),
    }

    trace["search_trace"] = [
        {
            "candidate_id": row["candidate_id"],
            "phase": row["first_phase"],
            "phases": row["phases"],
            "reason": row["reason"],
            "setting": row["setting"],
            "status": row["status"],
            "failing_checks": row["failing_checks"],
            "composite_score": row.get("composite_score"),
        }
        for row in evaluator.candidates
    ]

    histogram: dict[str, int] = {}
    for row in evaluator.candidates:
        for cid in row["failing_checks"]:
            histogram[cid] = histogram.get(cid, 0) + 1
    feasible_count = len([r for r in evaluator.candidates if r["status"] == "feasible"])
    trace["feasibility_summary"] = {
        "evaluated": len(evaluator.candidates),
        "feasible": feasible_count,
        "infeasible": len([r for r in evaluator.candidates if r["status"] == "infeasible"]),
        "unknown": len([r for r in evaluator.candidates if r["status"] == "unknown"]),
        "failing_check_histogram": dict(sorted(histogram.items(), key=lambda kv: (-kv[1], kv[0]))),
        "feasible_fraction": (
            (Decimal(feasible_count) / Decimal(len(evaluator.candidates))).quantize(
                Decimal("0.0001")
            )
            if evaluator.candidates
            else Decimal(0)
        ),
    }
    rejected = sorted(
        [r for r in evaluator.candidates if r["status"] == "infeasible"],
        key=lambda row: (
            min([abs(v) for v in row["slack"].values() if v is not None] or [Decimal(10**9)]),
            int(row["candidate_id"].split("-")[1]),
        ),
    )
    trace["rejection_ledger"] = [
        {
            "candidate_id": row["candidate_id"],
            "setting": row["setting"],
            "status": row["status"],
            "attribution": row["attribution"],
            "subscores": row["subscores"],
        }
        for row in rejected[:20]
    ]
    trace["unknown_ledger"] = [
        {
            "candidate_id": row["candidate_id"],
            "setting": row["setting"],
            "status": row["status"],
            "reason": row.get("unknown_reasons", []),
            "attribution": row["attribution"],
        }
        for row in [r for r in evaluator.candidates if r["status"] == "unknown"][:20]
    ]
    trace["relaxation_analysis"] = relaxation_analysis(
        model, evaluator, best is not None, feasible_count
    )
    trace["candidates"] = [
        {
            "candidate_id": row["candidate_id"],
            "setting": row["setting"],
            "status": row["status"],
            "composite_score": row.get("composite_score"),
            "objectives": {oid: block["value"] for oid, block in row["objective_values"].items()},
            "failing_checks": row["failing_checks"],
            "attribution": row["attribution"],
            "soft_constraints": [
                {"id": item["id"], "status": item.get("status")} for item in row["soft_constraints"]
            ],
            "reason": "; ".join(row.get("unknown_reasons", [])),
            "slacks": row["slack"],
            "first_phase": row["first_phase"],
            "phases": row["phases"],
        }
        for row in evaluator.candidates[:MAX_STORE]
    ]
    detailed = []
    if best is not None:
        detailed.append(best)
    detailed.extend(sorted([r for r in evaluator.candidates if r["status"] == "feasible"], key=rank_key)[:5])
    detailed.extend(rejected[:10])
    seen_ids: set[str] = set()
    trace["candidate_detail"] = []
    for row in detailed:
        if row["candidate_id"] in seen_ids:
            continue
        seen_ids.add(row["candidate_id"])
        trace["candidate_detail"].append(
            {
                "candidate_id": row["candidate_id"],
                "setting": row["setting"],
                "status": row["status"],
                "composite_score": row.get("composite_score"),
                "objective_values": row["objective_values"],
                "derived": row["derived"],
                "hard_constraints": row["hard_constraints"],
                "soft_constraints": row["soft_constraints"],
                "budget": row["budget"],
                "failing_checks": row["failing_checks"],
                "attribution": row["attribution"],
                "subscores": row["subscores"],
            }
        )
    if len(evaluator.candidates) > MAX_STORE:
        trace["candidates_truncated"] = {
            "stored": MAX_STORE,
            "total": len(evaluator.candidates),
            "policy": "first %d candidates in evaluation order; the summary covers all"
            % MAX_STORE,
        }
    trace["recommendation"] = recommendation
    trace["sensitivity"] = sensitivity_block
    trace["plans"] = plan_block
    validation["charged"] = validation_charge_applied(model)
    trace["candidates_evaluated"] = len(evaluator.candidates)
    return trace


def validation_charge_applied(model: Model) -> bool:
    if not model.validation:
        return False
    # An unused helper expression is not a charge against a declared budget.
    derived = {d['name']: d.get('expression','') for d in model.derived}
    pending = [item['quantity'] for item in model.budget_items]
    seen = set()
    tokens = {'validation_runs','validation_cost','validation_hours','validation_consumables'}
    while pending:
        expression = pending.pop()
        try:
            tree = ast.parse(str(expression).strip(), mode='eval')
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Name):
                continue
            if node.id in tokens:
                return True
            if node.id in derived and node.id not in seen:
                seen.add(node.id)
                pending.append(derived[node.id])
    return False


def build_recommendation(
    model: Model,
    best: dict[str, Any],
    sensitivity_block: dict[str, Any],
    evaluator: Evaluator,
) -> dict[str, Any]:
    intervals: list[dict[str, Any]] = []
    for sweep in sensitivity_block["parameters"]:
        intervals.append(
            {
                "parameter": sweep["name"],
                "unit": sweep["unit"],
                "recommended_value": sweep["recommended_value"],
                "feasible_interval": sweep["feasible_interval"],
                "basis": (
                    "contiguous run of declared domain values that stay feasible with every other "
                    "parameter held at the recommended value"
                ),
                "evidence_ids": sweep["evidence_ids"],
            }
        )
    acceptance = model.objectives[0].get("acceptance") if model.objectives else {}
    predicted_interval = None
    if isinstance(acceptance, dict):
        cv = dec_or_none(acceptance.get("cv_pct"))
        replicates = dec_or_none(acceptance.get("replicates"))
        primary_id = model.objectives[0]["id"]
        value = best["objectives"].get(primary_id)
        if cv is not None and replicates is not None and replicates > 0 and value is not None:
            half = abs(value) * cv / Decimal(100) / replicates.sqrt()
            predicted_interval = {
                "objective": primary_id,
                "estimate": value,
                "lower": value - half,
                "upper": value + half,
                "basis": "declared CV and replicate count, standard error of the mean",
                "cv_pct": cv,
                "replicates": replicates,
            }
    binding = min(
        ((cid, slack) for cid, slack in best["slack"].items() if slack is not None),
        key=lambda item: item[1],
        default=(None, None),
    )
    evidence: list[str] = []
    for block in best["hard_constraints"] + best["budget"]:
        for item in block.get("evidence_ids", []):
            if item not in evidence:
                evidence.append(item)
    return {
        "status": "recommended",
        "candidate_id": best["candidate_id"],
        "setting": best["setting"],
        "composite_score": best.get("composite_score"),
        "objectives": best["objective_values"],
        "predicted_objective_interval": predicted_interval,
        "feasible_intervals": intervals,
        "min_constraint_slack": best["subscores"].get("min_constraint_slack"),
        "binding_check": binding[0],
        "binding_check_slack": binding[1],
        "binding_check_kind": _constraint_kind(model, binding[0]) if binding[0] else None,
        "budget_usage": best["budget"],
        "derived": best["derived"],
        "evidence_ids": evidence,
        "search_cost": {
            "candidates_evaluated": len(evaluator.candidates),
            "evaluations_of_declared_space": evaluator.evaluations,
            "note": (
                "evaluations are model calls, not bench runs; the bench cost of the recommended "
                "setting is reported under budget_usage and includes the required validation charge"
            ),
        },
        "decision_rule": (
            "best composite score among feasible candidates, tie-broken by %s"
            % ", ".join(ENGINE_CONSTANTS["tie_break_order"])
        ),
    }


def assess_plans(model: Model, evaluator: Evaluator) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    param_names = [p["name"] for p in model.parameters]
    for plan in model.plans:
        if not isinstance(plan, dict):
            continue
        plan_id = plan.get("plan_id") or plan.get("id") or "P?"
        version = plan.get("version", "")
        setting = plan.get("setting") if isinstance(plan.get("setting"), dict) else {}
        key = evaluator.setting_key(setting)
        base = {
            "plan_id": plan_id,
            "version": version,
            "label": plan.get("label", ""),
            "declared_setting": setting,
            "evidence_ids": evidence_ids_of(plan),
        }
        if key is None:
            missing = [name for name in param_names if name not in setting]
            outside = [
                name
                for name in param_names
                if name in setting
                and dec_or_none(setting[name]) is not None
                and dec_or_none(setting[name]) not in model.domains[param_names.index(name)]
            ]
            non_numeric = [
                name
                for name in param_names
                if name in setting and dec_or_none(setting[name]) is None
            ]
            if missing:
                field = missing[0]
            elif outside:
                field = outside[0]
            elif non_numeric:
                field = non_numeric[0]
            else:
                extra = [name for name in setting if name not in param_names]
                field = extra[0] if extra else (param_names[0] if param_names else None)
            if field in param_names:
                limit = model.domains[param_names.index(field)]
                offending = setting.get(field)
            else:
                limit = None
                offending = setting
            rows.append(
                dict(
                    base,
                    setting=setting,
                    status="indeterminate",
                    composite_score=None,
                    objectives={},
                    failing_checks=[],
                    attribution=[
                        {
                            "status": "indeterminate",
                            "failing_check": "declared_domain",
                            "check_kind": "engine",
                            "field": field,
                            "offending_value": offending,
                            "limit": limit,
                            "slack": None,
                            "reason": (
                                "the plan setting is missing a declared parameter or uses a value "
                                "outside the declared finite domain; it cannot be charged against "
                                "the same constraint model, so it stays indeterminate"
                            ),
                            "evidence_ids": evidence_ids_of(plan),
                        }
                    ],
                    min_constraint_slack=None,
                    budget_usage=[],
                    gap_to_recommendation=None,
                )
            )
            continue
        row = evaluator.evaluate(
            key, "plan_assessment", "declared candidate plan %s %s" % (plan_id, version)
        )
        rows.append(
            dict(
                base,
                setting=row["setting"] if row else setting,
                status=row["status"] if row else "unknown",
                composite_score=row.get("composite_score") if row else None,
                objectives=row["objective_values"] if row else {},
                failing_checks=row["failing_checks"] if row else [],
                attribution=row["attribution"] if row else [],
                min_constraint_slack=row["subscores"].get("min_constraint_slack") if row else None,
                budget_usage=row["budget"] if row else [],
                gap_to_recommendation=None,
            )
        )
    return {
        "plans": rows,
        "comparison_rule": (
            "Each plan is charged against exactly the same declared domain, hard constraints and "
            "budget items as the optimiser's own candidates; no constraint, resource or allowance "
            "is borrowed from another version, and no plan is silently repaired."
        ),
    }


def finalize_plans(block: dict[str, Any], best: dict[str, Any] | None) -> None:
    for row in block["plans"]:
        score = row.get("composite_score")
        if row.get("status") != "feasible":
            row["gap_to_recommendation"] = None
            row["score_note"] = (
                "the objective value is shown for magnitude only; it is not a feasible "
                "recommendation and it does not outrank a feasible point"
            )
            row["verdict"] = (
                "infeasible_hard_failure"
                if row.get("status") == "infeasible"
                else "indeterminate"
            )
            continue
        if best is not None and score is not None and best.get("composite_score") is not None:
            row["gap_to_recommendation"] = best["composite_score"] - score
        else:
            row["gap_to_recommendation"] = None
        if row["status"] == "feasible" and best is not None:
            row["verdict"] = (
                "equal_to_recommendation"
                if abs((row["gap_to_recommendation"] or Decimal(0))) == 0
                else "feasible_but_lower_scoring"
            )
        elif row["status"] == "infeasible":
            row["verdict"] = "infeasible_hard_failure"
        else:
            row["verdict"] = "indeterminate"


def relaxation_analysis(
    model: Model, evaluator: Evaluator, have_recommendation: bool, feasible_count: int
) -> dict[str, Any]:
    """If nothing is feasible, show which single constraint would have to move.

    Every entry is hypothetical: it is arithmetic about a limit the sources
    currently impose, never a feasible recommendation.
    """
    out: dict[str, Any] = {
        "applicability": "hypothetical_relaxation_only",
        "note": (
            "Hypothetical arithmetic answers 'how far would this single declared limit have to "
            "move before declared combinations become feasible'. It is not a recommendation, not "
            "a permitted modification, and not a safety judgement; any real change needs the "
            "owner named in the confirmation items."
        ),
        "recommendation_exists": have_recommendation,
        "scenarios": [],
    }
    total = cartesian_size(model)
    if total > RELAX_CAP:
        out["scenarios_note"] = (
            "the declared Cartesian space (%d) exceeds the relaxation enumeration cap (%d); only "
            "the candidates actually evaluated are re-scored, so counts are lower bounds"
            % (total, RELAX_CAP)
        )
        keys = [tuple(r["setting"][p["name"]] for p in model.parameters) for r in evaluator.candidates]
    else:
        keys = list(iterate_product(model.domains))
    param_names = [p["name"] for p in model.parameters]
    baseline = 0
    for key in keys:
        env = dict(model.constants)
        env.update(zip(param_names, key))
        env.update(evaluator.validation_env)
        try:
            for definition in model.derived:
                env[definition["name"]] = evaluate_number(definition["expression"], env)
            ok = all(evaluate_boolean(c["expression"], env) for c in model.hard_constraints)
            if ok:
                for item in model.budget_items:
                    quantity = item["quantity"]
                    if any(ch in quantity for ch in "+-*/() "):
                        used = evaluate_number(quantity, env)
                    else:
                        used = to_decimal(env[quantity])
                    if used > to_decimal(item["limit"]):
                        ok = False
                        break
            baseline += 1 if ok else 0
        except (ModelError, KeyError):
            continue
    out["baseline_feasible_count_in_enumeration"] = baseline
    out["feasible_count_in_trace"] = feasible_count
    for constraint in model.hard_constraints:
        best_row = None
        count = 0
        for key in keys:
            env: dict[str, Any] = dict(model.constants)
            env.update(zip(param_names, key))
            env.update(evaluator.validation_env)
            try:
                for definition in model.derived:
                    env[definition["name"]] = evaluate_number(definition["expression"], env)
                ok = True
                for other in model.hard_constraints:
                    if other["id"] == constraint["id"]:
                        continue
                    if not evaluate_boolean(other["expression"], env):
                        ok = False
                        break
                if ok:
                    for item in model.budget_items:
                        quantity = item["quantity"]
                        if any(ch in quantity for ch in "+-*/() "):
                            used = evaluate_number(quantity, env)
                        else:
                            used = to_decimal(env[quantity])
                        if used > to_decimal(item["limit"]):
                            ok = False
                            break
                if not ok:
                    continue
                count += 1
                if best_row is None:
                    best_row = key
            except (ModelError, KeyError):
                continue
        if count:
            out["scenarios"].append(
                {
                    "dropped_constraint": constraint["id"],
                    "kind": constraint.get("kind"),
                    "meaning": constraint.get("meaning", ""),
                    "hypothetical_feasible_count": count,
                    "new_points_opened": count - baseline,
                    "example_setting": (
                        {name: value for name, value in zip(param_names, best_row)} if best_row else None
                    ),
                    "evidence_ids": constraint["evidence_ids"],
                }
            )
    for item in model.budget_items:
        best_row = None
        count = 0
        for key in keys:
            env = dict(model.constants)
            env.update(zip(param_names, key))
            env.update(evaluator.validation_env)
            try:
                for definition in model.derived:
                    env[definition["name"]] = evaluate_number(definition["expression"], env)
                ok = True
                for other in model.hard_constraints:
                    if not evaluate_boolean(other["expression"], env):
                        ok = False
                        break
                if ok:
                    for other in model.budget_items:
                        if other["id"] == item["id"]:
                            continue
                        quantity = other["quantity"]
                        if any(ch in quantity for ch in "+-*/() "):
                            used = evaluate_number(quantity, env)
                        else:
                            used = to_decimal(env[quantity])
                        if used > to_decimal(other["limit"]):
                            ok = False
                            break
                if not ok:
                    continue
                count += 1
                if best_row is None:
                    best_row = key
            except (ModelError, KeyError):
                continue
        if count:
            out["scenarios"].append(
                {
                    "dropped_constraint": item["id"],
                    "kind": item.get("kind"),
                    "meaning": "%s limit %s %s" % (item["quantity"], item["limit"], item.get("unit", "")),
                    "hypothetical_feasible_count": count,
                    "new_points_opened": count - baseline,
                    "example_setting": (
                        {name: value for name, value in zip(param_names, best_row)} if best_row else None
                    ),
                    "evidence_ids": item["evidence_ids"],
                }
            )
    out["scenarios"] = [
        scenario for scenario in out["scenarios"] if scenario["new_points_opened"] > 0
    ]
    out["scenarios"].sort(key=lambda scenario: -scenario["new_points_opened"])
    if not out["scenarios"]:
        out["scenarios_note"] = (
            "no single declared limit is the sole blocker: dropping any one of them opens no new "
            "feasible point, so the infeasibility is joint"
        )
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


SCHEMA_HINT = {
    "model_id": "string",
    "case_id": "string",
    "objective": {
        "id": "string",
        "expression": "string",
        "direction": "maximize|minimize",
        "unit": "string",
        "measurement": {"method": "string", "replicates": "number", "cv_pct": "number"},
        "acceptance": {"cv_pct": "number", "replicates": "number", "min_improvement_pct": "number"},
    },
    "parameters": [
        {
            "name": "identifier",
            "unit": "string",
            "values": ["number"],
            "range": {"min": "number", "max": "number", "step": "number"},
            "domain_source": "string",
            "evidence_ids": ["string"],
        }
    ],
    "constants": {"name": "number"},
    "derived": [{"name": "identifier", "expression": "string", "unit": "string"}],
    "hard_constraints": [
        {"id": "string", "expression": "string", "kind": "equipment|material|safety|resource", "meaning": "string"}
    ],
    "soft_constraints": [{"id": "string", "expression": "string", "kind": "string", "meaning": "string"}],
    "budget": {
        "items": [
            {"id": "string", "quantity": "derived name", "limit": "number", "unit": "string", "kind": "cost|time|runs"}
        ]
    },
    "required_validation": {
        "id": "string",
        "extra_runs": 0,
        "extra_cost": 0,
        "extra_hours": 0,
        "extra_consumables": 0,
    },
    "search": {
        "seed": 7,
        "max_evaluations": 5000,
        "grid": {"max_points": 500},
        "coordinate_descent": {"passes": 3},
        "bayes_lite": {"iterations": 6, "init_points": 6, "exploration": "0.15"},
        "stop": {"min_improvement_pct": "0.5", "patience_rounds": 2},
    },
    "plans": [{"plan_id": "string", "version": "string", "setting": {"parameter": "value"}}],
    "context": {
        "hypothesis": "string",
        "estimand": "string",
        "variables": [],
        "controls": [],
        "readouts": [],
        "protocol_steps": [],
        "risks": [],
        "confirmation_items": [],
    },
    "sources": [{"evidence_id": "string", "source_type": "string", "title": "string", "locator": "string"}],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--print-constants", action="store_true")
    parser.add_argument("--print-schema", action="store_true")
    args = parser.parse_args(argv)
    if args.print_constants:
        print(
            json.dumps(
                {"engine": ENGINE, "engine_version": ENGINE_VERSION, "constants": ENGINE_CONSTANTS},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.print_schema:
        print(json.dumps(SCHEMA_HINT, ensure_ascii=False, indent=2))
        return 0
    if not args.model or not args.output:
        parser.error(
            "--model and --output are required unless --print-constants/--print-schema is used"
        )
    try:
        payload, sha = load_json_file(args.model)
        model = Model(payload, sha)
        trace = optimise(model)
    except (OSError, ModelError) as exc:
        print("ENGINE-ERROR: %s" % exc, file=sys.stderr)
        print(
            "The engine never rejects a scientific input: repair the model transcription "
            "(domain values, expressions, names) and re-run. See resources/optimisation-model.md.",
            file=sys.stderr,
        )
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(json_value(trace), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    recommendation = trace["recommendation"]
    if recommendation:
        print(
            "wrote %s: %d evaluated, %d feasible, recommended %s"
            % (
                args.output,
                trace["feasibility_summary"]["evaluated"],
                trace["feasibility_summary"]["feasible"],
                recommendation["candidate_id"],
            )
        )
    else:
        print(
            "wrote %s: %d evaluated, 0 feasible, no recommendation (see relaxation_analysis)"
            % (args.output, trace["feasibility_summary"]["evaluated"])
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
