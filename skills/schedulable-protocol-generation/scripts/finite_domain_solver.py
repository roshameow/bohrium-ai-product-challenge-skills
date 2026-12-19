#!/usr/bin/env python3
"""Safe exhaustive Decimal evaluator for finite experimental-plan domains."""

from __future__ import annotations

import argparse
import ast
import hashlib
import itertools
import json
import sys
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path
from typing import Any


class ModelError(Exception):
    pass


def to_decimal(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ModelError("booleans are not numeric values")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float, str)):
        try:
            return Decimal(str(value))
        except InvalidOperation as exc:
            raise ModelError(f"not a decimal: {value!r}") from exc
    raise ModelError(f"unsupported numeric value: {value!r}")


def json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_value(v) for v in value]
    return value


class SafeEvaluator(ast.NodeVisitor):
    def __init__(self, names: dict[str, Any]):
        self.names = names

    def evaluate(self, expression: str) -> Any:
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ModelError(f"invalid expression {expression!r}: {exc}") from exc
        return self.visit(tree.body)

    def visit_Name(self, node: ast.Name) -> Any:
        if node.id not in self.names:
            raise ModelError(f"unknown name: {node.id}")
        return self.names[node.id]

    def visit_Constant(self, node: ast.Constant) -> Any:
        if isinstance(node.value, bool):
            return node.value
        if isinstance(node.value, (int, float, str)):
            return to_decimal(node.value)
        raise ModelError(f"unsupported literal: {node.value!r}")

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Any:
        value = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            return -to_decimal(value)
        if isinstance(node.op, ast.UAdd):
            return +to_decimal(value)
        if isinstance(node.op, ast.Not):
            return not bool(value)
        raise ModelError("unsupported unary operator")

    def visit_BinOp(self, node: ast.BinOp) -> Decimal:
        left = to_decimal(self.visit(node.left))
        right = to_decimal(self.visit(node.right))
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
                    raise ModelError("power exponent must be an integer")
                exponent = int(right)
                if abs(exponent) > 1000:
                    raise ModelError("power exponent outside safe bound")
                return left ** exponent
        except (DivisionByZero, InvalidOperation, ZeroDivisionError) as exc:
            raise ModelError(f"arithmetic error: {exc}") from exc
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
                raise ModelError(f"{name} requires at least one argument")
            values = [to_decimal(v) for v in args]
            return min(values) if name == "min" else max(values)
        if name == "abs" and len(args) == 1:
            return abs(to_decimal(args[0]))
        if name == "ceil" and len(args) == 1:
            return to_decimal(args[0]).to_integral_value(rounding=ROUND_CEILING)
        if name == "floor" and len(args) == 1:
            return to_decimal(args[0]).to_integral_value(rounding=ROUND_FLOOR)
        raise ModelError(f"unsupported function or arity: {name}")

    def generic_visit(self, node: ast.AST) -> Any:
        raise ModelError(f"unsupported expression element: {type(node).__name__}")


def require_name(value: Any, context: str) -> str:
    if not isinstance(value, str) or not value.isidentifier():
        raise ModelError(f"{context} must be a valid identifier")
    return value


def load_model(path: Path) -> tuple[dict[str, Any], str]:
    raw = path.read_bytes()
    try:
        model = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelError(f"cannot parse model JSON: {exc}") from exc
    if not isinstance(model, dict):
        raise ModelError("model root must be an object")
    return model, hashlib.sha256(raw).hexdigest()


def solve(model: dict[str, Any], model_hash: str) -> dict[str, Any]:
    variables = model.get("variables", [])
    constants_raw = model.get("constants", {})
    derived_defs = model.get("derived", [])
    constraints = model.get("constraints", [])
    objectives = model.get("objectives", [])

    if not isinstance(variables, list) or not variables:
        raise ModelError("variables must be a non-empty array")
    if not isinstance(constants_raw, dict):
        raise ModelError("constants must be an object")

    names_seen: set[str] = set()
    variable_names: list[str] = []
    domains: list[list[Decimal]] = []
    variable_metadata: list[dict[str, Any]] = []
    for index, variable in enumerate(variables):
        if not isinstance(variable, dict):
            raise ModelError(f"variables[{index}] must be an object")
        name = require_name(variable.get("name"), f"variables[{index}].name")
        if name in names_seen:
            raise ModelError(f"duplicate name: {name}")
        values = variable.get("values")
        if not isinstance(values, list) or not values:
            raise ModelError(f"variable {name} must have a non-empty values array")
        domain = [to_decimal(value) for value in values]
        names_seen.add(name)
        variable_names.append(name)
        domains.append(domain)
        variable_metadata.append({
            "name": name,
            "unit": variable.get("unit"),
            "evidence_ids": variable.get("evidence_ids", []),
            "values": domain,
        })

    constants: dict[str, Decimal] = {}
    for name_raw, value in constants_raw.items():
        name = require_name(name_raw, "constant name")
        if name in names_seen:
            raise ModelError(f"duplicate name: {name}")
        names_seen.add(name)
        constants[name] = to_decimal(value)

    for index, definition in enumerate(derived_defs):
        if not isinstance(definition, dict):
            raise ModelError(f"derived[{index}] must be an object")
        name = require_name(definition.get("name"), f"derived[{index}].name")
        if name in names_seen:
            raise ModelError(f"duplicate name: {name}")
        if not isinstance(definition.get("expression"), str):
            raise ModelError(f"derived {name} lacks an expression")
        names_seen.add(name)

    for index, constraint in enumerate(constraints):
        if not isinstance(constraint, dict):
            raise ModelError(f"constraints[{index}] must be an object")
        if not isinstance(constraint.get("id"), str) or not constraint.get("id"):
            raise ModelError(f"constraints[{index}] lacks id")
        if not isinstance(constraint.get("expression"), str):
            raise ModelError(f"constraint {constraint.get('id')} lacks expression")
        if constraint.get("severity", "hard") not in {"hard", "soft"}:
            raise ModelError(f"constraint {constraint.get('id')} severity must be hard or soft")

    combination_count = 1
    for domain in domains:
        combination_count *= len(domain)
    if combination_count > 1_000_000:
        raise ModelError(f"domain has {combination_count} combinations; limit is 1,000,000")

    results: list[dict[str, Any]] = []
    feasible: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for sequence, values in enumerate(itertools.product(*domains), start=1):
        env: dict[str, Any] = dict(constants)
        env.update(zip(variable_names, values))
        row: dict[str, Any] = {
            "combination_id": sequence,
            "variables": dict(zip(variable_names, values)),
            "derived": {},
            "constraints": [],
            "objectives": [],
            "hard_feasible": False,
        }
        try:
            for definition in derived_defs:
                evaluator = SafeEvaluator(env)
                value = evaluator.evaluate(definition["expression"])
                if isinstance(value, bool):
                    raise ModelError(f"derived value {definition['name']} is Boolean, expected numeric")
                numeric = to_decimal(value)
                env[definition["name"]] = numeric
                row["derived"][definition["name"]] = {
                    "value": numeric,
                    "unit": definition.get("unit"),
                    "expression": definition["expression"],
                    "evidence_ids": definition.get("evidence_ids", []),
                }

            hard_ok = True
            for constraint in constraints:
                outcome = SafeEvaluator(env).evaluate(constraint["expression"])
                if not isinstance(outcome, bool):
                    raise ModelError(f"constraint {constraint['id']} did not return Boolean")
                severity = constraint.get("severity", "hard")
                if severity == "hard" and not outcome:
                    hard_ok = False
                row["constraints"].append({
                    "id": constraint["id"],
                    "expression": constraint["expression"],
                    "severity": severity,
                    "passed": outcome,
                    "evidence_ids": constraint.get("evidence_ids", []),
                })

            for objective in objectives:
                if not isinstance(objective, dict) or not isinstance(objective.get("expression"), str):
                    raise ModelError("each objective requires an expression")
                direction = objective.get("direction", "min")
                if direction not in {"min", "max"}:
                    raise ModelError("objective direction must be min or max")
                value = to_decimal(SafeEvaluator(env).evaluate(objective["expression"]))
                row["objectives"].append({
                    "id": objective.get("id", objective["expression"]),
                    "expression": objective["expression"],
                    "direction": direction,
                    "value": value,
                })

            row["hard_feasible"] = hard_ok
            if hard_ok:
                feasible.append(row)
        except ModelError as exc:
            row["error"] = str(exc)
            errors.append({"combination_id": sequence, "error": str(exc)})
        results.append(row)

    return {
        "solver": "finite-domain-decimal-v1",
        "model_id": model.get("model_id"),
        "model_sha256": model_hash,
        "variable_metadata": variable_metadata,
        "constants": constants,
        "total_combinations": combination_count,
        "evaluated_combinations": len(results),
        "hard_feasible_count": len(feasible),
        "error_count": len(errors),
        "combinations": results,
        "hard_feasible_combination_ids": [row["combination_id"] for row in feasible],
        "errors": errors,
        "interpretation_limit": "Arithmetic feasibility under the encoded prospective constraints; not experimental validation or approval."
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    try:
        model, model_hash = load_model(args.model)
        result = solve(model, model_hash)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(json_value(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ModelError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"wrote {args.output}: {result['hard_feasible_count']}/{result['total_combinations']} hard-feasible")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
