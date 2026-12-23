#!/usr/bin/env python3
"""eq_explain.py - attributed derivation steps and structural explanations.

Nothing is invented: structural explanations quote the parsed equation and its
source locator; derivation steps come from an Agent-authored
work/derivation-plan.json and every step is validated for operation, attributed
basis, quote verification and numeric equivalence of from/to expressions.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E
import eq_algebra as A
import eq_symbols as S


def _parse_side(text, policy, flags):
    if text is None:
        return None, None
    s = str(text).strip()
    if not s:
        return None, None
    if s.startswith("$") and s.endswith("$"):
        s = s.strip("$").strip()
    if s.startswith("\\(") and s.endswith("\\)"):
        s = s[2:-2].strip()
    ast = E.parse_latex(s, policy=policy, flags=flags)
    if E.has_unknown(ast):
        g = []
        ast2 = E.parse_plain_text(s, policy=policy, flags=g)
        if not E.has_unknown(ast2):
            flags.extend(g)
            return ast2, s
    return ast, s


def _expr_symbols(ast):
    return set(o.get("name") for o in E.collect_symbols(ast))


def structural_explanations(parse_result, corpus, input_dir, work_dir, policy):
    """Explain each parsed equation's structure with an attributed original locator."""
    out = []
    for rec in parse_result.get("equations", []):
        eq_id = rec.get("equation_id")
        ast = rec.get("ast")
        loc = rec.get("locator") or {}
        verified, matched, note = S.verify_quote(loc.get("file"), loc.get("quote"), corpus,
                                                 input_dir, work_dir, policy)
        basis = {
            "kind": "original_definition",
            "locator": {**loc, "verified": verified, "verify_note": note, "matched_file": matched},
            "verified": bool(verified),
        }
        if not verified and loc.get("file"):
            basis["kind"] = "context_inference"
        units = []
        units.append({
            "order": 1,
            "unit": "source_locator",
            "text": "equation %s from %s%s" % (eq_id, loc.get("file"), (" source_id=%s" % loc.get("source_id")) if loc.get("source_id") else ""),
            "basis": basis,
        })
        rel = E.split_relation(ast, policy) if isinstance(ast, dict) else None
        if rel is not None:
            lhs, op, rhs = rel
            units.append({"order": 2, "unit": "relation", "text": "left side %s %s right side %s" % (E.to_latex(lhs, policy), op, E.to_latex(rhs, policy)), "basis": basis})
        elif isinstance(ast, dict):
            if ast.get("type") == "table":
                units.append({"order": 2, "unit": "table", "text": "aligned table with %d row(s)" % len(ast.get("rows", [])), "basis": basis})
            else:
                units.append({"order": 2, "unit": "expression", "text": "expression %s" % E.to_latex(ast, policy), "basis": basis})
        m = E.ast_metrics(ast) if isinstance(ast, dict) else {}
        units.append({
            "order": 3, "unit": "structure_summary",
            "text": "canonical LaTeX: %s" % rec.get("canonical_latex"),
            "metrics": {k: m.get(k) for k in ("nodes", "depth", "fractions", "superscripts", "subscripts", "subsups", "sqrts", "fenced", "tables", "functions")},
            "basis": basis,
        })
        out.append({
            "equation_id": eq_id,
            "source_id": rec.get("source_id"),
            "canonical_latex": rec.get("canonical_latex"),
            "explanation_units": units,
            "attributed_basis": basis,
        })
    return out


def load_plan(work_dir, case, policy):
    plan = None
    origin = None
    if work_dir:
        p = Path(work_dir) / "derivation-plan.json"
        if p.exists():
            try:
                plan = json.loads(p.read_text(encoding="utf-8"))
                origin = "work/derivation-plan.json"
            except Exception as exc:
                return None, origin, "derivation_plan_json_error:%s" % exc
    if plan is None and isinstance(case, dict):
        for key in ("derivation_plan", "derivation_steps", "derivation"):
            if key in case and case[key]:
                plan = case[key]
                origin = "case.json#" + key
                break
    if plan is None:
        return None, origin, None
    steps = plan.get("steps") if isinstance(plan, dict) else plan
    if not isinstance(steps, list):
        return None, origin, "derivation_plan_not_a_list"
    return steps, origin, None


def build_derivation(parse_result, input_dir, work_dir, policy=None):
    if policy is None:
        policy = E.load_policy()
    corpus = []
    from eq_parse import collect_corpus, load_case
    inv = parse_result.get("inventory") or {}
    corpus = collect_corpus(input_dir, work_dir, inv, policy)
    case = {}
    try:
        case = (load_case(input_dir, inv, policy) or {}).get("case") or {}
    except Exception:
        case = {}
    findings = []
    uncertainty = []
    steps_out = []
    steps, origin, plan_err = load_plan(work_dir, case, policy)
    bases = policy.get("derivation_bases", ["original_text", "verified_transform", "assumption", "unresolved"])
    if plan_err:
        findings.append(E.make_finding(policy, "R01", "derivation.plan", plan_err,
                                       "derivation plan could not be loaded: %s" % plan_err,
                                       limit="operation_and_basis_required"))
    if steps is None:
        findings.append(E.make_finding(policy, "R04", "derivation.plan", None,
                                       "no derivation plan was provided; structural explanation only",
                                       limit="derivation_plan_optional"))
    else:
        known_eq_ids = set()
        for rec in parse_result.get("equations", []):
            if rec.get("equation_id"):
                known_eq_ids.add(str(rec["equation_id"]))
            if rec.get("source_id"):
                known_eq_ids.add(str(rec["source_id"]))
        known_step_ids = set(str(s.get("step_id") or "s%03d" % (i + 1))
                             for i, s in enumerate(steps) if isinstance(s, dict))
        dependency_records = []
        max_steps = int(policy["limits"]["max_derivation_steps"])
        if len(steps) > max_steps:
            findings.append(E.make_finding(policy, "P09", "derivation.steps", len(steps),
                                           "derivation steps truncated to declared limit", limit=max_steps))
            steps = steps[:max_steps]
        for i, raw in enumerate(steps):
            step = raw if isinstance(raw, dict) else {"operation": str(raw)}
            sid = str(step.get("step_id") or "s%03d" % (i + 1))
            field = "derivation.steps." + sid
            claimed = step.get("basis")
            if claimed is not None and str(claimed) not in bases:
                findings.append(E.make_finding(policy, "R01", field + ".basis", str(claimed),
                                               "unknown derivation basis '%s' treated as unresolved" % claimed,
                                               limit="operation_and_basis_required"))
                claimed = None
            from_txt = step.get("from") or step.get("from_latex") or step.get("from_expr")
            to_txt = step.get("to") or step.get("to_latex") or step.get("to_expr")
            fl = []
            from_ast, from_s = _parse_side(from_txt, policy, fl) if from_txt else (None, None)
            to_ast, to_s = _parse_side(to_txt, policy, fl) if to_txt else (None, None)
            for f in fl:
                f = dict(f)
                f["field"] = field + "." + str(f.get("field"))
                findings.append(f)
            equiv = None
            if from_ast is not None and to_ast is not None and not E.has_unknown(from_ast) and not E.has_unknown(to_ast):
                names = _expr_symbols(from_ast) | _expr_symbols(to_ast)
                equiv = A.check_equivalence(from_ast, to_ast, sorted(names), policy)
            loc = step.get("source_locator") or step.get("locator")
            if isinstance(loc, str):
                loc = {"file": loc}
            loc_info = dict(loc) if isinstance(loc, dict) else None
            quote_verified = None
            if loc_info and loc_info.get("quote"):
                quote_verified, matched, note = S.verify_quote(loc_info.get("file"), loc_info.get("quote"),
                                                               corpus, input_dir, work_dir, policy)
                loc_info["verified"] = quote_verified
                loc_info["verify_note"] = note
                loc_info["matched_file"] = matched
            operation = step.get("operation")
            rule = step.get("rule")
            assumption = step.get("assumption")
            approximation = step.get("approximation")
            boundary = step.get("boundary_condition") or step.get("boundary")
            # resolve effective basis deterministically
            effective = None
            verified = False
            verdict = "skipped"
            if claimed == "original_text":
                if loc_info and loc_info.get("file") and loc_info.get("quote") and quote_verified:
                    effective = "original_text"
                    verified = True
                    verdict = "pass"
                else:
                    if loc_info and loc_info.get("quote") and quote_verified is False:
                        findings.append(E.make_finding(policy, "R03", field + ".source_locator", loc_info.get("quote"),
                                                       "derivation step source quote was not found verbatim",
                                                       limit="quote_must_appear_verbatim_in_source"))
                    else:
                        findings.append(E.make_finding(policy, "R01", field + ".source_locator", None,
                                                       "original_text basis requires file+quote locator verified in source",
                                                       limit="operation_and_basis_required"))
                    effective = "unresolved"
                    verdict = "fail"
            elif claimed == "verified_transform":
                if equiv is not None and equiv.get("holds") is True:
                    effective = "verified_transform"
                    verified = True
                    verdict = "pass"
                elif equiv is not None and equiv.get("holds") is False:
                    findings.append(E.make_finding(policy, "R02", field + ".equivalence", equiv.get("max_rel_error"),
                                                   "from/to expressions are not numerically equivalent (max_rel_error=%s)" % equiv.get("max_rel_error"),
                                                   limit=equiv.get("tolerance")))
                    effective = "unresolved"
                    verdict = "fail"
                else:
                    findings.append(E.make_finding(policy, "R01", field + ".equivalence", "not_checkable",
                                                   "verified_transform requires parseable from/to expressions that can be sampled",
                                                   limit="operation_and_basis_required"))
                    effective = "unresolved"
                    verdict = "skipped"
            elif claimed == "assumption":
                if assumption or approximation or boundary:
                    effective = "assumption"
                    verdict = "pass"
                else:
                    findings.append(E.make_finding(policy, "R01", field + ".assumption", None,
                                                   "assumption basis requires at least one assumption/approximation/boundary_condition",
                                                   limit="operation_and_basis_required"))
                    effective = "unresolved"
                    verdict = "fail"
            elif claimed is None or claimed == "unresolved":
                if equiv is not None and equiv.get("holds") is True and operation:
                    effective = "verified_transform"
                    verified = True
                    verdict = "pass"
                elif loc_info and loc_info.get("quote") and quote_verified and operation:
                    effective = "original_text"
                    verified = True
                    verdict = "pass"
                elif operation and (assumption or approximation or boundary):
                    effective = "assumption"
                    verdict = "pass"
                else:
                    effective = "unresolved"
                    verdict = "fail"
                    findings.append(E.make_finding(policy, "R01", field + ".basis", claimed,
                                                   "derivation step lacks an operation and an attributable basis",
                                                   limit="operation_and_basis_required"))
            else:
                effective = "unresolved"
                verdict = "fail"
            if not operation:
                findings.append(E.make_finding(policy, "R01", field + ".operation", None,
                                               "derivation step has no operation description; basis downgraded",
                                               limit="operation_and_basis_required"))
                effective = "unresolved"
                verdict = "fail"
                verified = False
            if effective == "unresolved" and verdict == "fail":
                uid = "U-DER-%03d" % (len(uncertainty) + 1)
                uncertainty.append({"id": uid, "field": field,
                                    "reason": "derivation step is not substantiated by a verified transform, quote or labelled assumption",
                                    "basis": "unresolved"})
            expl_parts = []
            if operation:
                expl_parts.append(str(operation))
            if rule:
                expl_parts.append("rule=" + str(rule))
            if assumption:
                expl_parts.append("assumption=" + str(assumption))
            if approximation:
                expl_parts.append("approximation=" + str(approximation))
            if boundary:
                expl_parts.append("boundary=" + str(boundary))
            declared_deps = step.get("depends_on") or step.get("depends") or step.get("references")
            if isinstance(declared_deps, str):
                declared_deps = [declared_deps]
            deps = [str(d) for d in declared_deps] if isinstance(declared_deps, list) else []
            steps_out.append({
                "step_id": sid,
                "equation_id": step.get("equation_id") or step.get("eq_id"),
                "from_latex": from_s,
                "to_latex": to_s,
                "operation": operation,
                "rule": rule,
                "assumption": assumption,
                "approximation": approximation,
                "boundary_condition": boundary,
                "basis": effective,
                "claimed_basis": step.get("basis"),
                "verified": bool(verified),
                "source_locator": loc_info,
                "equivalence": equiv,
                "verdict": verdict,
                "explanation": "; ".join(expl_parts) if expl_parts else "no operation description",
                "findings": [],
            })
            if deps:
                resolved = [d for d in deps if d in known_eq_ids or d in known_step_ids]
                unresolved = [d for d in deps if d not in resolved]
                steps_out[-1]["depends_on"] = deps
                steps_out[-1]["depends_on_resolved"] = resolved
                if unresolved:
                    findings.append(E.make_finding(
                        policy, "R05", field + ".depends_on", unresolved,
                        "declared cross-formula dependency does not resolve to a parsed equation or step",
                        limit="dependency_must_resolve_to_a_parsed_equation_or_step"))
                dependency_records.append({"step_id": sid, "depends_on": deps,
                                           "resolved": resolved, "unresolved": unresolved})
    struct = structural_explanations(parse_result, corpus, input_dir, work_dir, policy)
    if steps is None:
        status = "not_provided"
        reason = "no derivation plan was supplied; structural explanation is attributed but no derivation step is claimed"
    else:
        if not steps_out:
            status = "not_provided"
            reason = "derivation plan contained no steps"
        elif all(s["verdict"] == "pass" for s in steps_out):
            status = "steps_verified"
            reason = "all derivation steps carry an attributed verified basis"
        else:
            status = "partial"
            reason = "some derivation steps failed, were skipped or are unresolved"
    ded = {}
    for f in findings:
        key = (f.get("rule_id"), f.get("field"), str(f.get("offending_value"))[:80])
        if key not in ded:
            ded[key] = f
    findings = list(ded.values())[: int(policy["limits"]["max_findings"])]
    deriv_obj = {
        "status": status,
        "reason": reason,
        "steps": steps_out,
    }
    if steps is not None and dependency_records:
        deriv_obj["dependencies"] = dependency_records
    return {
        "schema": "paper-equation-audit/derivation-v1",
        "case_id": parse_result.get("case_id"),
        "plan_origin": origin,
        "derivation": deriv_obj,
        "equation_explanations": struct,
        "findings": findings,
        "uncertainty": uncertainty,
        "summary": {
            "steps": len(steps_out),
            "steps_verified": sum(1 for s in steps_out if s["verdict"] == "pass"),
            "steps_failed": sum(1 for s in steps_out if s["verdict"] == "fail"),
            "steps_skipped": sum(1 for s in steps_out if s["verdict"] == "skipped"),
            "has_plan": steps is not None,
            "equation_explanations": len(struct),
            "structural_units_verified": sum(1 for e in struct if e["attributed_basis"].get("verified")),
        },
    }
