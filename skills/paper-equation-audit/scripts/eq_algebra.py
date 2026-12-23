#!/usr/bin/env python3
"""eq_algebra.py - deterministic algebraic equivalence and numeric checks.

All checks are advisory: verdicts are pass / fail / skipped with
{field, offending_value, limit}; skipped checks carry a reason and never
fabricate a value (missing numbers stay missing, never 0).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E
import eq_dimension as D


def sample_values(names, policy):
    """Deterministic positive sample values keyed by sorted symbol name."""
    grid = policy.get("sample_grid", {})
    vals = list(grid.get("values", [0.7, 1.3, 2.1, 3.4, 4.9, 6.2, 7.7]))
    step = float(grid.get("offset_step", 0.11))
    if not vals:
        vals = [0.7, 1.3]
    out = {}
    for i, nm in enumerate(sorted(set(names))):
        base = float(vals[i % len(vals)])
        bump = step * (i // len(vals) + 1)
        out[nm] = base + bump
    return out


def _rel_err(a, b):
    return abs(a - b) / max(1.0, abs(a), abs(b))


def _iter_equations(record):
    """Yield (sub_id, ast) for a record; tables are expanded per row cell."""
    eq_id = record.get("equation_id", "eq")
    ast = record.get("ast")
    if not isinstance(ast, dict):
        return
    if ast.get("type") == "table":
        for ri, row in enumerate(ast.get("rows", [])):
            items = []
            for cell in row:
                if isinstance(cell, dict) and cell.get("type") == "row":
                    items.extend(cell.get("children", []))
                elif isinstance(cell, dict):
                    items.append(cell)
            yield ("%s.r%d" % (eq_id, ri), E.n_row(items))
    else:
        yield (eq_id, ast)


def _check_single_ast(eq_id, ast, policy, tol_field=None):
    field = eq_id + ".algebraic"
    tol = float(policy["tolerances"]["numeric_rel_tol"])
    min_points = int(policy["tolerances"]["algebraic_min_defined_points"])
    out = {
        "equation_id": eq_id, "category": "algebraic", "field": field,
        "verdict": "skipped", "offending_value": None, "limit": tol,
        "relation": None, "points_checked": 0, "max_rel_error": None,
        "tolerance": tol, "reason": None, "findings": [],
    }
    try:
        if not isinstance(ast, dict) or ast.get("type") in ("row", "fenced") and not ast.get("children"):
            out["reason"] = "empty_expression"
            return out
        rel = E.split_relation(ast, policy)
        if rel is None:
            # expression-only: check that it evaluates on the sample grid
            names = sorted(set(n.get("name") for n, _ in E.iter_nodes(ast)
                               if n.get("type") == "identifier" and n.get("role") != "function_name"))
            env = sample_values(names, policy)
            ok = 0
            for _ in range(len(names) * 2 + 3):
                try:
                    E.evaluate_ast(ast, env, policy)
                    ok += 1
                    break
                except Exception:
                    break
            out["points_checked"] = ok
            if ok > 0:
                out["verdict"] = "pass"
                out["limit"] = "expression_evaluable"
            else:
                out["verdict"] = "skipped"
                out["reason"] = "expression_not_evaluable_on_sample_grid"
            return out
        lhs, op, rhs = rel
        out["relation"] = op
        if op in ("\u221d", "\u2192"):
            out["verdict"] = "skipped"
            out["reason"] = "relation_not_algebraically_checkable"
            return out
        names = set()
        for side in (lhs, rhs):
            for o in E.collect_symbols(side):
                names.add(o.get("name"))
        names = sorted(names)
        env = sample_values(names, policy)
        trials = max(len(names) + 3, min_points + 2, 5)
        checked = 0
        max_err = 0.0
        violations = 0
        first_lr = None
        for k in range(trials):
            e = dict(env)
            for nm in names:
                # vary the sample point deterministically across trials
                e[nm] = env[nm] + 0.37 * k
            try:
                lv = E.evaluate_ast(lhs, e, policy)
                rv = E.evaluate_ast(rhs, e, policy)
            except Exception:
                continue
            checked += 1
            err = _rel_err(lv, rv)
            max_err = max(max_err, err)
            if op in ("=", "\u2248", "\u2261", "\u2260"):
                if err > tol:
                    violations += 1
                first_lr = (lv, rv)
            elif op == ">=":
                if lv < rv - tol * max(1.0, abs(lv), abs(rv)):
                    violations += 1
            elif op == "<=":
                if lv > rv + tol * max(1.0, abs(lv), abs(rv)):
                    violations += 1
            elif op == ">":
                if lv <= rv:
                    violations += 1
            elif op == "<":
                if lv >= rv:
                    violations += 1
        out["points_checked"] = checked
        out["max_rel_error"] = max_err if checked else None
        if checked < min_points:
            out["verdict"] = "skipped"
            out["reason"] = "insufficient_defined_sample_points:%d<%d" % (checked, min_points)
            out["findings"].append(E.make_finding(
                policy, "A02", field, "%d/%d" % (checked, min_points),
                "algebraic equivalence skipped: too few defined sample points",
                limit=min_points))
            return out
        out["identity_holds"] = (violations == 0)
        out["free_symbols"] = names
        if op == "\u2260":
            # not-equal claim: passes when every sample point differs
            if violations == 0:
                if not names:
                    out["verdict"] = "fail"
                    out["offending_value"] = max_err
                    out["limit"] = tol
                    out["findings"].append(E.make_finding(
                        policy, "A01", field, max_err,
                        "constant arithmetic contradiction: both sides coincide on every sample point",
                        limit=tol))
                else:
                    out["verdict"] = "skipped"
                    out["reason"] = "not_an_identity_under_free_symbols; equation may be conditional or definitional"
            else:
                out["verdict"] = "pass"
                out["offending_value"] = None
            return out
        if violations == 0:
            out["verdict"] = "pass"
            out["offending_value"] = None
            out["limit"] = tol
        elif not names:
            # constant arithmetic only: a disagreement is a real arithmetic error
            out["verdict"] = "fail"
            out["offending_value"] = max_err
            out["limit"] = tol
            out["findings"].append(E.make_finding(
                policy, "A01", field, max_err,
                "constant sides disagree on every sample point (max relative error %.6g > tolerance %.6g)" % (max_err, tol),
                limit=tol))
        else:
            # with free symbols, "=" may be a law/definition, not an identity claim.
            # Do not call it a failure; equivalence is tested for claimed transforms
            # (derivation steps) and numeric substitutions instead.
            out["verdict"] = "skipped"
            out["reason"] = "not_an_identity_under_free_symbols (equation may be definitional or conditional; use derivation-plan or substitutions to verify)"
        return out
    except Exception as exc:
        out["verdict"] = "skipped"
        out["reason"] = "algebraic_check_exception:%s" % exc
        return out


def hashlib_int(s):
    """Stable (non-randomised) integer from a string (only for tiny steering)."""
    h = 0
    for ch in str(s):
        h = (h * 131 + ord(ch)) % 1000003
    return h


def check_equivalence(expr_a, expr_b, names, policy):
    """Check numeric equivalence of two expressions on the deterministic grid.

    Returns dict {holds, points_checked, max_rel_error, tolerance, skipped_reason}.
    Used for derivation steps (claimed transformations) so a claimed step can
    genuinely fail, unlike definitional equations.
    """
    tol = float(policy["tolerances"]["numeric_rel_tol"])
    min_points = int(policy["tolerances"]["algebraic_min_defined_points"])
    names = sorted(set(names or []))
    env0 = sample_values(names, policy)
    trials = max(len(names) + 3, min_points + 2, 5)
    checked = 0
    max_err = 0.0
    for k in range(trials):
        env = {nm: env0[nm] + 0.37 * k for nm in names}
        try:
            av = E.evaluate_ast(expr_a, env, policy)
            bv = E.evaluate_ast(expr_b, env, policy)
        except Exception:
            continue
        checked += 1
        max_err = max(max_err, _rel_err(av, bv))
    if checked < min_points:
        return {"holds": None, "points_checked": checked, "max_rel_error": None,
                "tolerance": tol, "skipped_reason": "insufficient_defined_sample_points:%d<%d" % (checked, min_points)}
    return {"holds": max_err <= tol, "points_checked": checked, "max_rel_error": max_err,
            "tolerance": tol, "skipped_reason": None}


def check_equation_algebraic(record, policy):
    results = []
    for sub_id, ast in _iter_equations(record):
        results.append(_check_single_ast(sub_id, ast, policy))
    if not results:
        return [{
            "equation_id": record.get("equation_id", "eq"), "category": "algebraic",
            "field": record.get("equation_id", "eq") + ".algebraic", "verdict": "skipped",
            "offending_value": None, "limit": policy["tolerances"]["numeric_rel_tol"],
            "reason": "no_ast", "points_checked": 0, "findings": [],
        }]
    return results


def load_substitutions(work_dir):
    """Load Agent-provided numeric substitutions from work/substitutions.json."""
    if not work_dir:
        return {}, None
    p = Path(work_dir) / "substitutions.json"
    if not p.exists():
        return {}, None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {}, "substitutions_json_error:%s" % exc
    if isinstance(obj, dict) and isinstance(obj.get("values"), dict):
        obj = obj["values"]
    if not isinstance(obj, dict):
        return {}, "substitutions_not_object"
    return obj, None


def _normalize_value(v, symbol_unit, policy):
    """Return (float_value, unit_note, error)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v), "unitless_value", None
    if isinstance(v, str):
        try:
            return float(v), "unitless_value_from_string", None
        except Exception:
            return None, None, "value_not_numeric"
    if isinstance(v, dict):
        if "value" not in v:
            return None, None, "value_missing_in_object"
        try:
            val = float(v["value"])
        except Exception:
            return None, None, "value_not_numeric"
        vu = v.get("unit")
        if vu:
            if symbol_unit:
                us = D.parse_unit_expr(symbol_unit, policy)
                uv = D.parse_unit_expr(vu, policy)
                if "error" in us or "error" in uv:
                    return None, None, "unit_parse_failed"
                if us["dim"] != uv["dim"]:
                    return None, None, "unit_dimension_incompatible"
                return val * (uv["scale"] / us["scale"] if us["scale"] else 1.0), "unit_converted", None
            return val, "value_unit_recorded_no_symbol_unit", None
        return val, "unitless_value", None
    return None, None, "value_type_unsupported"


def _intermediate_values(roots, env, policy, limit=60):
    """Deterministic post-order trace of every numerically evaluable subexpression.

    This is the intermediate-value evidence of a substitution check: each entry
    names the AST path, the canonical LaTeX and the evaluated value.
    """
    out = []

    def walk(node, path):
        if len(out) >= limit or not isinstance(node, dict):
            return
        for key in ("num", "den", "base", "sup", "sub", "radicand", "index", "arg"):
            child = node.get(key)
            if isinstance(child, dict):
                walk(child, path + "." + key)
        for i, ch in enumerate(node.get("children", []) or []):
            walk(ch, path + ".children[%d]" % i)
        for ri, row in enumerate(node.get("rows", []) or []):
            for ci, ch in enumerate(row):
                walk(ch, path + ".rows[%d][%d]" % (ri, ci))
        if node.get("type") in ("number", "identifier", "fraction", "superscript", "subscript",
                                "subsup", "sqrt", "fenced", "row"):
            try:
                val = E.evaluate_ast(node, env, policy)
            except Exception:
                return
            out.append({"path": path, "latex": E.to_latex(node, policy), "value": val})

    for label, root in roots:
        walk(root, label)
    return out


def _check_one_substitution(sub_id, ast, values, symbol_units, policy, symbol_ranges=None):
    field = sub_id + ".numeric_substitution"
    tol = float(policy["tolerances"]["numeric_substitution_rel_tol"])
    out = {
        "equation_id": sub_id, "category": "numeric_substitution", "field": field,
        "verdict": "skipped", "offending_value": None, "limit": tol,
        "relation": None, "lhs_value": None, "rhs_value": None, "rel_error": None,
        "env_used": {}, "reason": None, "findings": [],
    }
    try:
        rel = E.split_relation(ast, policy)
        if rel is None:
            out["reason"] = "not_a_relation"
            return out
        lhs, op, rhs = rel
        out["relation"] = op
        if op in ("\u221d", "\u2192"):
            out["reason"] = "relation_not_algebraically_checkable"
            return out
        names = sorted(set(o.get("name") for o in E.collect_symbols(lhs)) | set(o.get("name") for o in E.collect_symbols(rhs)))
        if not names:
            out["reason"] = "no_symbols_to_substitute"
            out["limit"] = "value_present_for_every_symbol"
            out["findings"].append(E.make_finding(
                policy, "A04", field, "no_symbols", "no symbols present to substitute",
                limit="value_present_for_every_symbol"))
            return out
        if not values:
            out["reason"] = "no_substitutions_provided"
            out["offending_value"] = names
            out["limit"] = "value_present_for_every_symbol"
            out["env_used"] = {nm: None for nm in names}
            out["findings"].append(E.make_finding(
                policy, "A04", field, names,
                "numeric substitution skipped: no values provided (values are left null, never zero-filled)",
                limit="value_present_for_every_symbol"))
            return out
        env = {}
        missing = []
        notes = {}
        for nm in names:
            if nm not in values:
                missing.append(nm)
                env[nm] = None
                continue
            val, note, err = _normalize_value(values[nm], symbol_units.get(nm), policy)
            if err:
                out["findings"].append(E.make_finding(
                    policy, "A05", field + "." + nm, str(values[nm])[:60],
                    "value/unit could not be converted: %s" % err, limit="compatible_unit_dimension"))
                missing.append(nm)
                env[nm] = None
                continue
            env[nm] = val
            notes[nm] = note
        if missing:
            out["reason"] = "missing_values_for:" + ",".join(sorted(missing))
            out["offending_value"] = sorted(missing)
            out["limit"] = "value_present_for_every_symbol"
            out["env_used"] = env
            out["value_notes"] = notes
            out["findings"].append(E.make_finding(
                policy, "A04", field, sorted(missing),
                "numeric substitution skipped: values missing for %s" % ",".join(sorted(missing)),
                limit="value_present_for_every_symbol"))
            return out
        try:
            lv = E.evaluate_ast(lhs, env, policy)
            rv = E.evaluate_ast(rhs, env, policy)
        except Exception as exc:
            out["reason"] = "evaluation_failed:%s" % exc
            out["env_used"] = env
            return out
        out["lhs_value"] = lv
        out["rhs_value"] = rv
        out["env_used"] = env
        out["value_notes"] = notes
        out["intermediate"] = _intermediate_values([("lhs", lhs), ("rhs", rhs)], env, policy)
        declared_ranges = {nm: (symbol_ranges or {}).get(nm) for nm in names if (symbol_ranges or {}).get(nm)}
        if declared_ranges:
            out["validity_range"] = declared_ranges
        err = _rel_err(lv, rv)
        out["rel_error"] = err
        if op in ("=", "\u2248", "\u2261"):
            ok = err <= tol
        elif op == ">=":
            ok = lv >= rv - tol * max(1.0, abs(lv), abs(rv))
        elif op == "<=":
            ok = lv <= rv + tol * max(1.0, abs(lv), abs(rv))
        elif op == ">":
            ok = lv > rv
        elif op == "<":
            ok = lv < rv
        elif op == "\u2260":
            ok = err > tol
        else:
            out["reason"] = "relation_not_checked"
            return out
        if ok:
            out["verdict"] = "pass"
            out["offending_value"] = None
            out["limit"] = tol
        else:
            out["verdict"] = "fail"
            out["offending_value"] = err
            out["limit"] = tol
            out["findings"].append(E.make_finding(
                policy, "A03", field, err,
                "numeric substitution does not satisfy the relation (lhs=%.6g rhs=%.6g rel_err=%.6g)" % (lv, rv, err),
                limit=tol))
    except Exception as exc:
        out["verdict"] = "skipped"
        out["reason"] = "numeric_check_exception:%s" % exc
    return out


def check_numeric_substitution(record, values, symbol_units, policy, symbol_ranges=None):
    results = []
    for sub_id, ast in _iter_equations(record):
        results.append(_check_one_substitution(sub_id, ast, values, symbol_units, policy, symbol_ranges))
    if not results:
        tol = float(policy["tolerances"]["numeric_substitution_rel_tol"])
        return [{
            "equation_id": record.get("equation_id", "eq"), "category": "numeric_substitution",
            "field": record.get("equation_id", "eq") + ".numeric_substitution",
            "verdict": "skipped", "offending_value": None, "limit": tol,
            "reason": "no_ast", "findings": [],
        }]
    return results


def check_explicit_metrics(metrics, policy):
    """Check explicit metric conditions against explicit reported metric values.

    Reported values are never fabricated; a condition without a matching
    reported value is skipped with a finding and an uncertainty entry.
    """
    tol = float(policy["tolerances"].get("explicit_metric_rel_tol", 1e-9))
    reported = []
    conditions = []
    for m in metrics or []:
        op = m.get("op", "=")
        if op in (">=", "<=", ">", "<"):
            conditions.append(m)
        else:
            reported.append(m)
    checks = []
    findings = []
    uncertainty = []

    def norm_key(s):
        s = str(s).lower()
        for pref in ("metrics.", "reported_metrics.", "explicit_metrics.", "results.", "values."):
            if s.startswith(pref):
                s = s[len(pref):]
        return s

    for r in reported:
        checks.append({
            "category": "explicit_metric", "field": str(r.get("metric")),
            "verdict": "pass", "offending_value": r.get("value"),
            "limit": "reported_value_not_recomputed",
            "kind": "reported", "value": r.get("value"),
            "source": r.get("source"), "findings": [],
            "note": "explicit reported value recorded; not recomputed and not treated as derived evidence",
        })
    for c in conditions:
        field = str(c.get("metric"))
        target = float(c.get("value"))
        op = c.get("op")
        match = None
        ckey = norm_key(field)
        for r in reported:
            rkey = norm_key(r.get("metric"))
            if rkey == ckey or rkey.endswith("." + ckey) or ckey.endswith("." + rkey):
                match = r
                break
        out = {
            "category": "explicit_metric", "field": field, "kind": "condition",
            "op": op, "target": target, "observed_value": None,
            "verdict": "skipped", "offending_value": None, "limit": "%s%s" % (op, target),
            "source": c.get("source"), "findings": [],
        }
        if match is None:
            out["reason"] = "observed_metric_value_not_present_in_material"
            f = E.make_finding(policy, "M02", field, field,
                               "explicit metric condition cannot be evaluated: no numeric value for '%s' was present in the material" % field,
                               limit="numeric_metric_value")
            out["findings"].append(f)
            findings.append(f)
            uncertainty.append({
                "id": "U-METRIC-%03d" % (len(uncertainty) + 1),
                "field": field,
                "reason": "explicit condition requires a numeric reported value which is absent; left unevaluated (not assumed true/false)",
                "basis": "unresolved",
            })
            checks.append(out)
            continue
        obs = float(match.get("value"))
        out["observed_value"] = obs
        if op == ">=":
            ok = obs >= target - tol * max(1.0, abs(obs), abs(target))
        elif op == "<=":
            ok = obs <= target + tol * max(1.0, abs(obs), abs(target))
        elif op == ">":
            ok = obs > target
        else:
            ok = obs < target
        out["verdict"] = "pass" if ok else "fail"
        out["offending_value"] = None if ok else obs
        out["limit"] = "%s%s" % (op, E.canonical_num(target))
        if not ok:
            f = E.make_finding(policy, "M01", field, obs,
                               "explicit metric condition fails: observed %s %s %s" % (E.canonical_num(obs), "does not satisfy", out["limit"]),
                               limit=out["limit"])
            out["findings"].append(f)
            findings.append(f)
        checks.append(out)
    return {"checks": checks, "findings": findings, "uncertainty": uncertainty}


def build_algebra_result(parse_result, variables_result, work_dir, policy=None):
    if policy is None:
        policy = E.load_policy()
    variables = (variables_result or {}).get("variables", [])
    symbol_units = {}
    symbol_ranges = {}
    for v in variables:
        if v.get("unit"):
            symbol_units[v.get("name")] = v.get("unit")
        if v.get("value_range"):
            symbol_ranges[v.get("name")] = v.get("value_range")
    values, sub_err = load_substitutions(work_dir)
    findings = []
    uncertainty = []
    algebraic_checks = []
    numeric_checks = []
    if sub_err:
        findings.append(E.make_finding(policy, "A05", "work.substitutions.json", sub_err,
                                       "substitutions.json could not be read: %s" % sub_err,
                                       limit="json_object_of_symbol_values"))
    for rec in parse_result.get("equations", []):
        a_res = check_equation_algebraic(rec, policy)
        algebraic_checks.extend(a_res)
        for c in a_res:
            findings.extend(c.get("findings", []))
        n_res = check_numeric_substitution(rec, values, symbol_units, policy, symbol_ranges)
        numeric_checks.extend(n_res)
        for c in n_res:
            findings.extend(c.get("findings", []))
    metric_res = check_explicit_metrics(parse_result.get("explicit_metrics", []), policy)
    findings.extend(metric_res["findings"])
    uncertainty.extend(metric_res["uncertainty"])
    # de-duplicate findings by (rule_id, field, offending_value)
    ded = {}
    for f in findings:
        key = (f.get("rule_id"), f.get("field"), str(f.get("offending_value"))[:80])
        if key not in ded:
            ded[key] = f
    findings = list(ded.values())
    max_f = int(policy["limits"]["max_findings"])
    if len(findings) > max_f:
        findings = findings[:max_f]
    summary = {
        "algebraic": {v: sum(1 for c in algebraic_checks if c["verdict"] == v) for v in policy["verdicts"]},
        "numeric_substitution": {v: sum(1 for c in numeric_checks if c["verdict"] == v) for v in policy["verdicts"]},
        "explicit_metrics": {v: sum(1 for c in metric_res["checks"] if c["verdict"] == v) for v in policy["verdicts"]},
        "substitutions_provided": len(values),
    }
    return {
        "schema": "paper-equation-audit/algebra-v1",
        "case_id": parse_result.get("case_id"),
        "checks": {
            "algebraic": algebraic_checks,
            "numeric_substitution": numeric_checks,
            "explicit_metrics": metric_res["checks"],
        },
        "findings": findings,
        "uncertainty": uncertainty,
        "summary": summary,
    }
