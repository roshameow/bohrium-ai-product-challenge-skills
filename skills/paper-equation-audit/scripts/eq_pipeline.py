#!/usr/bin/env python3
"""eq_pipeline.py - one CLI for inventory / parse / symbols / explain / check / finalize.

Advisory only: every subcommand exits 0.  Problems are recorded as
{field, offending_value, limit} findings and uncertainty entries; missing
values stay null and status becomes partial / insufficient_evidence honestly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import eqcore as E
import eq_parse as P
import eq_symbols as SY
import eq_dimension as D
import eq_algebra as AL
import eq_explain as EX

SKILL_ROOT = Path(__file__).resolve().parent.parent


def _write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return str(p)


def _load_json(path, default=None):
    try:
        p = Path(path)
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def cmd_inventory(args, policy):
    from eq_parse import discover_inventory
    inv = discover_inventory(args.input, policy)
    out = {"schema": "paper-equation-audit/inventory-v1", "inventory": inv}
    _write_json(Path(args.work) / "inventory.json", out)
    print(json.dumps({"step": "inventory", "files": inv.get("file_count"), "bytes": inv.get("total_bytes"),
                      "case_file": inv.get("case_file"), "task_file": inv.get("task_file")}, ensure_ascii=False))
    return 0


def cmd_parse(args, policy):
    res = P.build_parse_result(args.input, args.work, policy)
    _write_json(Path(args.work) / "parse.json", res)
    print(json.dumps({"step": "parse", "equations": len(res.get("equations", [])),
                      "capabilities": res.get("capabilities", {}),
                      "findings": len(res.get("findings", []))}, ensure_ascii=False))
    return 0


def cmd_symbols(args, policy):
    pr = _load_json(Path(args.work) / "parse.json")
    if pr is None:
        pr = P.build_parse_result(args.input, args.work, policy)
        _write_json(Path(args.work) / "parse.json", pr)
    vr = SY.build_variables(pr, args.input, args.work, policy)
    _write_json(Path(args.work) / "variables.json", vr)
    print(json.dumps({"step": "symbols", "summary": vr.get("summary")}, ensure_ascii=False))
    return 0


def cmd_explain(args, policy):
    pr = _load_json(Path(args.work) / "parse.json")
    if pr is None:
        pr = P.build_parse_result(args.input, args.work, policy)
        _write_json(Path(args.work) / "parse.json", pr)
    dr = EX.build_derivation(pr, args.input, args.work, policy)
    _write_json(Path(args.work) / "derivation.json", dr)
    print(json.dumps({"step": "explain", "derivation_status": dr["derivation"]["status"],
                      "summary": dr.get("summary")}, ensure_ascii=False))
    return 0


def cmd_check(args, policy):
    pr = _load_json(Path(args.work) / "parse.json")
    if pr is None:
        pr = P.build_parse_result(args.input, args.work, policy)
        _write_json(Path(args.work) / "parse.json", pr)
    vr = _load_json(Path(args.work) / "variables.json")
    if vr is None:
        vr = SY.build_variables(pr, args.input, args.work, policy)
        _write_json(Path(args.work) / "variables.json", vr)
    # dimension checks
    sym_dims = {}
    for v in vr.get("variables", []):
        if v.get("basis") == "unresolved":
            continue
        d = None
        if v.get("dimension"):
            d = D.parse_dimension_str(v.get("dimension"), policy)
        if d is None and v.get("unit"):
            u = D.parse_unit_expr(v.get("unit"), policy)
            if "error" not in u:
                d = u["dim"]
        if d is not None:
            sym_dims[v["name"]] = d
        if v["name"] not in sym_dims and "." in v["name"]:
            pass
    dim_checks = []
    dim_findings = []
    for rec in pr.get("equations", []):
        c = D.check_equation_dimension(rec, sym_dims, policy)
        dim_checks.append(c)
        dim_findings.extend(c.get("findings", []))
    alg = AL.build_algebra_result(pr, vr, args.work, policy)
    checks = {
        "schema": "paper-equation-audit/checks-v1",
        "case_id": pr.get("case_id"),
        "checks": {
            "structure": [
                {"equation_id": r["equation_id"], "field": r["equation_id"] + ".canonical_latex_roundtrip",
                 **r["checks"]["roundtrip"]} for r in pr.get("equations", [])
            ],
            "dimension": dim_checks,
            "algebraic": alg["checks"]["algebraic"],
            "numeric_substitution": alg["checks"]["numeric_substitution"],
            "explicit_metrics": alg["checks"]["explicit_metrics"],
        },
        "findings": dim_findings + alg.get("findings", []),
        "uncertainty": alg.get("uncertainty", []),
        "summary": {
            "structure": _count_verdicts(pr.get("equations", []), "roundtrip"),
            "dimension": _count_list(dim_checks, policy),
            "algebraic": _count_list(alg["checks"]["algebraic"], policy),
            "numeric_substitution": _count_list(alg["checks"]["numeric_substitution"], policy),
            "explicit_metrics": _count_list(alg["checks"]["explicit_metrics"], policy),
        },
    }
    _write_json(Path(args.work) / "checks.json", checks)
    print(json.dumps({"step": "check", "summary": checks["summary"]}, ensure_ascii=False))
    return 0


def _count_verdicts(records, key):
    out = {"pass": 0, "fail": 0, "skipped": 0}
    for r in records:
        c = (r.get("checks") or {}).get(key) or {}
        v = c.get("verdict", "skipped")
        out[v] = out.get(v, 0) + 1
    return out


def _count_list(checks, policy):
    out = {v: 0 for v in policy.get("verdicts", ["pass", "fail", "skipped"])}
    for c in checks:
        v = c.get("verdict", "skipped")
        out[v] = out.get(v, 0) + 1
    return out


def _contract_fields(case):
    contract = case.get("output_contract") if isinstance(case, dict) else None
    fields = []
    if isinstance(contract, dict):
        for name, spec in contract.items():
            required = True
            if isinstance(spec, dict) and spec.get("required") is False:
                required = False
            fields.append((str(name), required, spec))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append((item, True, None))
            elif isinstance(item, dict):
                nm = item.get("name") or item.get("field") or item.get("key")
                if nm:
                    fields.append((str(nm), item.get("required", True) is not False, item))
    return contract is not None, fields


def _resolve_path(bundle, path):
    cur = bundle
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _map_contract(case, bundle, policy, uncertainty, findings):
    has_contract, fields = _contract_fields(case)
    contract_out = {}
    mapped = 0
    unmapped = []
    if not has_contract:
        findings.append(E.make_finding(policy, "H04", "contract", None,
                                       "no output_contract was declared in case.json", limit="explicit_output_contract"))
        contract_out["case_id"] = bundle.get("case_id")
        return contract_out, {"declared": False, "fields": 0, "mapped": 0, "unmapped": []}
    fmap = policy.get("contract_field_map", {})
    for name, required, spec in fields:
        key = name.strip().lower()
        target = fmap.get(key)
        if target is None:
            # try suffix / contains match on simple tokens
            last = key.split(".")[-1]
            target = fmap.get(last)
        ok = False
        val = None
        if target is not None:
            ok, val = _resolve_path(bundle, target)
        if ok:
            contract_out[name] = val
            mapped += 1
        else:
            contract_out[name] = None
            unmapped.append(name)
            if required:
                uid = "U-CONTRACT-%03d" % (len(uncertainty) + 1)
                uncertainty.append({"id": uid, "field": "contract." + name,
                                    "reason": "required output_contract field '%s' is not mappable by the declared contract_field_map; left null" % name,
                                    "basis": "unresolved"})
                findings.append(E.make_finding(policy, "H03", "contract." + name, name,
                                               "required output_contract field is not mappable; null + uncertainty recorded",
                                               limit="mappable_output_contract_field"))
    if "case_id" not in contract_out:
        contract_out["case_id"] = bundle.get("case_id")
    return contract_out, {"declared": True, "fields": len(fields), "mapped": mapped, "unmapped": unmapped}


def _dedupe(items, keys):
    seen = set()
    out = []
    for it in items:
        k = tuple(str(it.get(x))[:100] for x in keys)
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def _sources(pr, vr, dr, policy):
    out = []
    for rec in pr.get("equations", []):
        loc = rec.get("locator") or {}
        out.append({
            "source_id": rec.get("source_id"), "equation_id": rec.get("equation_id"),
            "kind": "equation_" + str(rec.get("origin_format")),
            "file": loc.get("file"), "line": loc.get("line"),
            "quote": loc.get("quote"), "xpath": loc.get("xpath"),
        })
    for v in vr.get("variables", []):
        loc = v.get("locator")
        if isinstance(loc, dict) and loc.get("file"):
            entry = {
                "source_id": "var:" + v["name"], "kind": "variable_definition",
                "file": loc.get("file"), "line": loc.get("line"), "quote": loc.get("quote"),
                "verified": loc.get("verified"),
            }
            for pos_key in ("page", "paragraph", "figure", "table"):
                if loc.get(pos_key) is not None:
                    entry[pos_key] = loc[pos_key]
            out.append(entry)
    for s in (dr.get("derivation") or {}).get("steps", []):
        loc = s.get("source_locator")
        if isinstance(loc, dict) and loc.get("file"):
            out.append({
                "source_id": "step:" + str(s.get("step_id")), "kind": "derivation_step",
                "file": loc.get("file"), "line": loc.get("line"), "quote": loc.get("quote"),
                "verified": loc.get("verified"),
            })
    for f in pr.get("corpus_files", []):
        out.append({"source_id": "corpus:" + str(f.get("file")), "kind": "input_corpus_file",
                    "file": f.get("file"), "chars": f.get("chars")})
    return _dedupe(out, ("source_id", "file", "quote"))


def cmd_finalize(args, policy):
    work = Path(args.work)
    outdir = Path(args.output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    pr = _load_json(work / "parse.json")
    if pr is None:
        pr = P.build_parse_result(args.input, args.work, policy)
        _write_json(work / "parse.json", pr)
    vr = _load_json(work / "variables.json")
    if vr is None:
        vr = SY.build_variables(pr, args.input, args.work, policy)
        _write_json(work / "variables.json", vr)
    dr = _load_json(work / "derivation.json")
    if dr is None:
        dr = EX.build_derivation(pr, args.input, args.work, policy)
        _write_json(work / "derivation.json", dr)
    ch = _load_json(work / "checks.json")
    if ch is None:
        ns = argparse.Namespace(**vars(args))
        cmd_check(ns, policy)
        ch = _load_json(work / "checks.json") or {"checks": {}, "summary": {}, "findings": [], "uncertainty": []}

    case = {}
    try:
        cinfo = P.load_case(args.input, pr.get("inventory") or {}, policy)
        case = cinfo.get("case") or {}
    except Exception:
        case = {}

    findings = []
    findings.extend(pr.get("findings", []))
    findings.extend(vr.get("findings", []))
    findings.extend(dr.get("findings", []))
    findings.extend(ch.get("findings", []))
    findings = _dedupe(findings, ("rule_id", "field", "offending_value"))

    uncertainty = []
    uncertainty.extend(vr.get("uncertainty", []))
    uncertainty.extend(dr.get("uncertainty", []))
    uncertainty.extend(ch.get("uncertainty", []))
    uncertainty = _dedupe(uncertainty, ("field", "reason"))

    caps = pr.get("capabilities", {})
    eqs = pr.get("equations", [])
    vars_ = vr.get("variables", [])
    der = dr.get("derivation", {})
    checks = ch.get("checks", {})

    # ---- status determination (honest, never a refusal) ----------------
    parse_failures = sum(1 for e in eqs if E.has_unknown(e.get("ast") or {}))
    unresolved = sum(1 for v in vars_ if v.get("basis") == "unresolved")
    plain_only = bool(eqs) and all(e.get("origin_format") == "plain" for e in eqs)
    dim_sum = ch.get("summary", {}).get("dimension", {})
    der_status = der.get("status")
    contract_unmapped = []
    status = "answered"
    reasons = []
    input_files = int((pr.get("inventory") or {}).get("file_count", 0) or 0)
    metrics_found = int(caps.get("explicit_metrics_found") or 0)
    explicit_flag = caps.get("explicit_formula_representation_flag")
    if input_files == 0:
        status = "unable_to_judge"
        reasons.append("no readable input files were found; nothing could be parsed or checked")
    elif not caps.get("formula_representation") and explicit_flag is False:
        status = "insufficient_evidence"
        reasons.append("the case explicitly declares that no formula representation is present; only explicit reported values/conditions could be checked")
    elif not caps.get("formula_representation") and metrics_found == 0:
        status = "unable_to_judge"
        reasons.append("no equation and no explicit metric could be read from the input")
    elif not caps.get("formula_representation") and not caps.get("recomputable_data"):
        status = "insufficient_evidence"
        reasons.append("no formula representation and no recomputable raw data were present in the material; only explicit reported values/conditions were recorded")
    else:
        if parse_failures > 0:
            reasons.append("%d equation(s) contain opaque/unparsed nodes" % parse_failures)
        if unresolved > 0:
            reasons.append("%d symbol(s) have no traceable definition" % unresolved)
        if der_status == "not_provided":
            reasons.append("no derivation plan provided; structural explanation only")
        elif der_status == "partial":
            reasons.append("some derivation steps failed or are unresolved")
        if plain_only:
            reasons.append("equations come from heuristic plain-text lines only (no MathML/LaTeX source)")
        attribution_downgrades = sum(1 for f in findings if f.get("rule_id") in ("Y04", "Y05", "Y06"))
        if attribution_downgrades > 0:
            reasons.append("%d symbol attribution claim(s) could not be verified and were downgraded" % attribution_downgrades)
        if caps.get("input_errors"):
            reasons.append("%d input read/parse error(s) recorded" % len(caps.get("input_errors") or []))
        if reasons:
            status = "partial"
        else:
            status = "answered"

    # ---- assemble result bundle ------------------------------------------
    summary = {
        "equations_parsed": len(eqs),
        "equations_by_format": {fmt: sum(1 for e in eqs if e.get("origin_format") == fmt)
                                for fmt in ("mathml", "latex", "plain")},
        "parse_failures": parse_failures,
        "symbols_total": len(vars_),
        "symbols_by_basis": vr.get("summary", {}).get("by_basis", {}),
        "unresolved_symbols": unresolved,
        "dimension_checks": dim_sum,
        "algebraic_checks": ch.get("summary", {}).get("algebraic", {}),
        "numeric_substitution_checks": ch.get("summary", {}).get("numeric_substitution", {}),
        "explicit_metric_checks": ch.get("summary", {}).get("explicit_metrics", {}),
        "derivation_steps": len(der.get("steps", [])),
        "derivation_status": der_status,
        "findings_total": len(findings),
        "uncertainty_total": len(uncertainty),
        "capabilities": {
            "formula_representation": caps.get("formula_representation"),
            "recomputable_data": caps.get("recomputable_data"),
            "mathml_formulas_found": caps.get("mathml_formulas_found"),
            "explicit_metrics_found": caps.get("explicit_metrics_found"),
        },
    }
    sources = _sources(pr, vr, dr, policy)
    limitations = [
        "Deterministic standard-library subset only: MathML subset (mrow/mi/mn/mo/mfrac/msup/msub/msubsup/msqrt/mroot/mfenced/mtable/mtext), LaTeX subset, and conservative plain-text lines.",
        "PDF/image text extraction is performed by the Agent with the platform tools; extracted text must be placed under /app/work so the pipeline can search it (scripts never OCR).",
        "Algebraic equivalence is checked numerically on a fixed sample grid; no symbolic CAS is bundled. Definitional/law equations are not forced to be identities.",
        "Missing values, missing definitions and missing formulas are reported as null/skipped/uncertainty; they are never fabricated or zero-filled.",
    ]
    if caps.get("input_errors"):
        limitations.append("%d input file(s) could not be read or parsed; see capabilities.input_errors in work/parse.json." % len(caps.get("input_errors") or []))
    bundle_view = {
        "case_id": pr.get("case_id"),
        "status": status,
        "status_reason": "; ".join(reasons) if reasons else "all declared deliverables were parsed, attributed and checked without unresolved items",
        "summary": summary,
        "equations": eqs,
        "variables": vars_,
        "derivation": {
            "status": der.get("status"),
            "reason": der.get("reason"),
            "steps": der.get("steps", []),
            "equation_explanations": dr.get("equation_explanations", []),
            "plan_origin": dr.get("plan_origin"),
            **({"dependencies": der["dependencies"]} if der.get("dependencies") else {}),
        },
        "checks": {
            "structure": checks.get("structure", []),
            "dimension": checks.get("dimension", []),
            "algebraic": checks.get("algebraic", []),
            "numeric_substitution": checks.get("numeric_substitution", []),
            "explicit_metrics": checks.get("explicit_metrics", []),
        },
        "findings": findings,
        "uncertainty": uncertainty,
        "sources": sources,
        "limitations": limitations,
    }
    contract_out, contract_meta = _map_contract(case, bundle_view, policy, uncertainty, findings)
    bundle_view["findings"] = findings
    bundle_view["uncertainty"] = uncertainty
    bundle_view["contract"] = contract_out
    bundle_view["contract_meta"] = contract_meta
    # if contract mapping produced unresolved required fields, mark partial and say so honestly
    if contract_meta.get("unmapped"):
        if status in ("answered", "partial"):
            status = "partial"
        reasons.append("output_contract field(s) unmappable: " + ",".join(contract_meta["unmapped"]))
    bundle_view["status_reason"] = "; ".join(reasons) if reasons else "all declared deliverables were parsed, attributed and checked without unresolved items"
    summary["findings_total"] = len(findings)
    summary["uncertainty_total"] = len(uncertainty)
    summary["sources_total"] = len(sources)
    summary["contract_fields_mapped"] = contract_meta.get("mapped", 0)
    summary["contract_fields_total"] = contract_meta.get("fields", 0)
    bundle_view["status"] = status

    change_records = [
        {"step": "inventory", "action": "scan_input", "artifacts": ["work/inventory.json"],
         "note": "files=%d bytes=%d" % (len((pr.get("inventory") or {}).get("files", [])), (pr.get("inventory") or {}).get("total_bytes", 0))},
        {"step": "parse", "action": "extract_and_canonicalise_equations", "artifacts": ["work/parse.json"],
         "note": "equations=%d mathml=%d parse_failures=%d" % (len(eqs), summary["equations_by_format"]["mathml"], parse_failures)},
        {"step": "symbols", "action": "attribute_symbol_definitions", "artifacts": ["work/variables.json"],
         "note": "variables=%d unresolved=%d" % (len(vars_), unresolved)},
        {"step": "explain", "action": "validate_derivation_and_structure", "artifacts": ["work/derivation.json"],
         "note": "derivation_status=%s steps=%d" % (der_status, len(der.get("steps", [])))},
        {"step": "check", "action": "dimension_and_algebraic_checks", "artifacts": ["work/checks.json"],
         "note": "dimension=%s algebraic=%s" % (dim_sum, summary["algebraic_checks"])},
        {"step": "finalize", "action": "assemble_result_and_contract", "artifacts": ["result.json", "result.md"],
         "note": "status=%s contract_mapped=%d/%d" % (status, contract_meta.get("mapped", 0), contract_meta.get("fields", 0))},
    ]
    bundle_view["change_records"] = change_records
    bundle_view["schema"] = policy.get("result_schema", "paper-equation-audit/result-v1")
    bundle_view["skill"] = {
        "name": policy.get("skill_name"),
        "version": policy.get("skill_version"),
        "policy_digest": E.policy_digest(policy),
    }

    # ordering of top-level keys for stable serialisation
    ordered = {
        "schema": bundle_view["schema"],
        "skill": bundle_view["skill"],
        "case_id": bundle_view["case_id"],
        "status": bundle_view["status"],
        "status_reason": bundle_view["status_reason"],
        "summary": bundle_view["summary"],
        "contract": bundle_view["contract"],
        "contract_meta": bundle_view["contract_meta"],
        "equations": bundle_view["equations"],
        "variables": bundle_view["variables"],
        "derivation": bundle_view["derivation"],
        "checks": bundle_view["checks"],
        "findings": bundle_view["findings"],
        "uncertainty": bundle_view["uncertainty"],
        "sources": bundle_view["sources"],
        "change_records": bundle_view["change_records"],
        "limitations": bundle_view["limitations"],
    }
    _write_json(outdir / "result.json", ordered)
    md = render_result_md(ordered)
    (outdir / "result.md").write_text(md, encoding="utf-8")
    print(json.dumps({"step": "finalize", "status": ordered["status"], "equations": len(eqs),
                      "variables": len(vars_), "findings": len(findings),
                      "uncertainty": len(uncertainty), "result": str(outdir / "result.json")}, ensure_ascii=False))
    return 0


def render_result_md(r):
    lines = []
    lines.append("# Equation audit result — %s" % r.get("case_id"))
    lines.append("")
    lines.append("- **status**: `%s`" % r.get("status"))
    lines.append("- **status_reason**: %s" % r.get("status_reason"))
    lines.append("- **schema**: `%s` (skill `%s` v%s)" % (r.get("schema"), r.get("skill", {}).get("name"), r.get("skill", {}).get("version")))
    lines.append("")
    s = r.get("summary", {})
    lines.append("## Summary")
    lines.append("")
    lines.append("| metric | value |")
    lines.append("|---|---|")
    for k in ("equations_parsed", "parse_failures", "symbols_total", "unresolved_symbols",
              "derivation_status", "derivation_steps", "findings_total", "uncertainty_total"):
        lines.append("| %s | %s |" % (k, s.get(k)))
    lines.append("| equations_by_format | `%s` |" % json.dumps(s.get("equations_by_format", {}), ensure_ascii=False))
    lines.append("| symbols_by_basis | `%s` |" % json.dumps(s.get("symbols_by_basis", {}), ensure_ascii=False))
    lines.append("| dimension_checks | `%s` |" % json.dumps(s.get("dimension_checks", {}), ensure_ascii=False))
    lines.append("| algebraic_checks | `%s` |" % json.dumps(s.get("algebraic_checks", {}), ensure_ascii=False))
    lines.append("| numeric_substitution_checks | `%s` |" % json.dumps(s.get("numeric_substitution_checks", {}), ensure_ascii=False))
    lines.append("| explicit_metric_checks | `%s` |" % json.dumps(s.get("explicit_metric_checks", {}), ensure_ascii=False))
    lines.append("")
    lines.append("## Equations")
    lines.append("")
    lines.append("| id | source_id | format | locator | canonical LaTeX |")
    lines.append("|---|---|---|---|---|")
    for e in r.get("equations", []):
        loc = e.get("locator") or {}
        loc_s = "%s:%s" % (loc.get("file"), loc.get("line"))
        if loc.get("xpath"):
            loc_s += " `%s`" % loc.get("xpath")
        lines.append("| %s | %s | %s | %s | `%s` |" % (
            e.get("equation_id"), e.get("source_id"), e.get("origin_format"), loc_s,
            str(e.get("canonical_latex", "")).replace("|", "\\|")))
    lines.append("")
    lines.append("## Variables")
    lines.append("")
    lines.append("| symbol | definition | unit | dimension | range | basis | verified | locator |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for v in r.get("variables", []):
        loc = v.get("locator") if isinstance(v.get("locator"), dict) else {}
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            v.get("name"), (v.get("definition") or "—"), (v.get("unit") or "—"),
            (v.get("dimension") or "—"), (v.get("value_range") or "—"), v.get("basis"),
            v.get("verified"), "%s:%s" % (loc.get("file"), loc.get("line")) if loc.get("file") else "—"))
    lines.append("")
    lines.append("## Derivation")
    lines.append("")
    d = r.get("derivation", {})
    lines.append("- status: `%s` — %s" % (d.get("status"), d.get("reason")))
    for st in d.get("steps", []):
        lines.append("- step `%s` [%s, verified=%s]: from `%s` to `%s` — %s" % (
            st.get("step_id"), st.get("basis"), st.get("verified"), st.get("from_latex"),
            st.get("to_latex"), st.get("explanation")))
    for ex in d.get("equation_explanations", []):
        lines.append("- explanation `%s`: %d attributed unit(s), basis `%s` verified=%s" % (
            ex.get("equation_id"), len(ex.get("explanation_units", [])),
            ex.get("attributed_basis", {}).get("kind"), ex.get("attributed_basis", {}).get("verified")))
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    for cat in ("structure", "dimension", "algebraic", "numeric_substitution", "explicit_metrics"):
        rows = r.get("checks", {}).get(cat, [])
        lines.append("### %s (%d)" % (cat, len(rows)))
        lines.append("")
        for c in rows:
            lines.append("- `%s` -> **%s** (offending_value=%s, limit=%s)%s" % (
                c.get("field"), c.get("verdict"), json.dumps(c.get("offending_value"), ensure_ascii=False),
                json.dumps(c.get("limit"), ensure_ascii=False),
                ("; reason: " + str(c.get("reason"))) if c.get("reason") else ""))
        lines.append("")
    lines.append("## Findings (%d)" % len(r.get("findings", [])))
    lines.append("")
    lines.append("| rule | severity | field | offending_value | limit | message |")
    lines.append("|---|---|---|---|---|---|")
    for f in r.get("findings", []):
        lines.append("| %s | %s | %s | `%s` | `%s` | %s |" % (
            f.get("rule_id"), f.get("severity"), f.get("field"),
            str(json.dumps(f.get("offending_value"), ensure_ascii=False)).replace("|", "\\|")[:80],
            str(f.get("limit")).replace("|", "\\|")[:80],
            str(f.get("message", "")).replace("|", "\\|")[:160]))
    lines.append("")
    lines.append("## Uncertainty (%d)" % len(r.get("uncertainty", [])))
    lines.append("")
    for u in r.get("uncertainty", []):
        lines.append("- `%s` [%s] %s — %s" % (u.get("id"), u.get("basis"), u.get("field"), u.get("reason")))
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for lim in r.get("limitations", []):
        lines.append("- " + str(lim))
    lines.append("")
    return "\n".join(lines)


def cmd_run(args, policy):
    cmd_inventory(args, policy)
    cmd_parse(args, policy)
    cmd_symbols(args, policy)
    cmd_explain(args, policy)
    cmd_check(args, policy)
    cmd_finalize(args, policy)
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="paper-equation-audit deterministic pipeline (advisory, exit 0)")
    sub = ap.add_subparsers(dest="command")
    common = dict(default=None)
    for name, fn in (("inventory", cmd_inventory), ("parse", cmd_parse), ("symbols", cmd_symbols),
                     ("explain", cmd_explain), ("check", cmd_check), ("finalize", cmd_finalize), ("run", cmd_run)):
        p = sub.add_parser(name)
        p.add_argument("--input", default="/input")
        p.add_argument("--work", default="/app/work")
        p.add_argument("--output-dir", default="/app/output")
        p.add_argument("--skill-root", default=None)
        p.set_defaults(func=fn)
    return ap


def main(argv=None):
    try:
        ap = build_parser()
        args = ap.parse_args(argv)
        if not getattr(args, "command", None):
            args.command = "run"
            args.input = "/input"
            args.work = "/app/work"
            args.output_dir = "/app/output"
            args.skill_root = None
            args.func = cmd_run
        skill_root = args.skill_root or str(SKILL_ROOT)
        policy = E.load_policy(skill_root)
        Path(args.work).mkdir(parents=True, exist_ok=True)
        Path(args.output_dir).mkdir(parents=True, exist_ok=True)
        args.func(args, policy)
    except SystemExit:
        return 0
    except Exception as exc:
        # Advisory: record the problem and still exit 0 so the Agent can inspect
        print(json.dumps({"step": "error", "advisory": True, "error": str(exc)[:400]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
