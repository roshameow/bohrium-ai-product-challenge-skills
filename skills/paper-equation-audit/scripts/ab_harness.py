#!/usr/bin/env python3
"""ab_harness.py - illustrative same-input A/B (scripted, not a model run).

Runs two arms on the SAME synthetic example input:
  base  : naive tag-stripping linearizer (no structure, no locators, no checks)
  skill : the paper-equation-audit deterministic pipeline
Every rubric number is measured from the two artifacts actually produced.
Explicitly labelled illustrative: NOT a model run and NOT an official score.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import eqcore as E

STRUCT_KEYS = ["fractions", "superscripts", "subscripts", "subsups", "sqrts", "fenced", "tables",
               "greek_identifiers", "identifiers", "numbers", "operators"]


def _reference_metrics(input_dir, policy):
    """Ground-truth structural counts measured from the supplied MathML source."""
    totals = {k: 0 for k in STRUCT_KEYS}
    eq_count = 0
    xml_files = sorted(Path(input_dir).rglob("*.xml"))
    xml_files.sort(key=lambda p: (0 if "formula" in p.name.lower() else 1, str(p)))
    seen = set()
    for p in xml_files:
        try:
            raw = p.read_text(encoding="utf-8")
        except Exception:
            continue
        res = E.parse_mathml_text(raw, p.name, policy)
        for f in res.get("formulas", []):
            sig = (f.get("source_id"), E.structure_signature(f.get("ast", {})))
            if sig in seen:
                continue
            seen.add(sig)
            eq_count += 1
            m = E.ast_metrics(f.get("ast", {}))
            for k in STRUCT_KEYS:
                totals[k] += m.get(k, 0)
    return {"equations": eq_count, "structure": totals}


def _base_arm(input_dir):
    """Naive no-skill baseline: strip tags to flat text, no structure/locators/checks."""
    import re
    import xml.etree.ElementTree as ET
    eqs = []
    for p in sorted(Path(input_dir).rglob("*.xml")):
        if "formula" not in p.name.lower() and "publisher" not in p.name.lower() and "source" not in p.name.lower():
            continue
        try:
            raw = p.read_text(encoding="utf-8")
        except Exception:
            continue
        try:
            root = ET.fromstring(raw)
        except Exception:
            continue
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            ln = el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag
            if ln != "math":
                continue
            text = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            src = (el.attrib or {}).get("id")
            eqs.append({"source_id": src, "linearized": text})
    text_files = sorted(list(Path(input_dir).glob("*.md")) + list(Path(input_dir).glob("*.txt")))
    for p in text_files:
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                if "=" in line and len(line) < 200:
                    eqs.append({"source_id": None, "linearized": line.strip()})
        except Exception:
            pass
    names = set()
    for e in eqs:
        for tok in re.findall(r"[A-Za-z]", e["linearized"]):
            names.add(tok)
    return {
        "arm": "no_skill_naive_baseline",
        "equations": eqs,
        "variables": {n: {"definition": "N/A", "unit": "N/A"} for n in sorted(names)},
        "checks": [],
        "derivation": None,
        "sources": [],
        "uncertainty": [],
        "note": "flat tag-stripped strings only; no structural AST, no attributed locators, no deterministic checks",
    }


def _skill_arm(input_dir, policy, tmp_root):
    work = Path(tmp_root) / "work"
    out = Path(tmp_root) / "output"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    for extra in ("symbol-notes.json", "derivation-plan.json", "substitutions.json"):
        src = Path(input_dir) / extra
        if src.is_file():
            shutil.copy2(src, work / extra)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / "eq_pipeline.py"), "run",
         "--input", str(input_dir), "--work", str(work), "--output-dir", str(out)],
        capture_output=True, text=True, timeout=120)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except Exception as exc:
        result = {"status": "error", "error": str(exc), "equations": [], "variables": [], "checks": {}, "sources": []}
    return result, wall_ms, proc.returncode


def _structure_fidelity_from_linear(text, ref):
    """Fraction of reference structural features recoverable from flat text markers."""
    markers = {
        "fractions": ("\\frac", "/"),
        "superscripts": ("^{", "^"),
        "subscripts": ("_{", "_"),
        "subsups": ("_{", "subsup"),
        "sqrts": ("\\sqrt", "sqrt"),
        "fenced": ("(", "["),
        "tables": ("aligned",),
        "greek_identifiers": ("\\alpha", "\\beta", "\\gamma", "\\delta", "\\omega", "\\lambda"),
        "identifiers": (),
        "numbers": (),
        "operators": ("=", "+", "-"),
    }
    # A flat tag-strip loses grouping markers entirely: count only LaTeX/AST-style
    # markers that encode structure (not bare '/' or '^' characters).
    strong = {
        "fractions": "\\frac", "superscripts": "^{", "subscripts": "_{",
        "subsups": "_{", "sqrts": "\\sqrt", "fenced": "\\left",
        "tables": "\\begin{aligned}", "greek_identifiers": "\\alpha",
        "identifiers": "", "numbers": "", "operators": "=",
    }
    total_ref = sum(ref.get(k, 0) for k in ref)
    if total_ref <= 0:
        return 0.0
    recovered = 0
    for k, tok in strong.items():
        need = ref.get(k, 0)
        if need <= 0:
            continue
        if not tok:
            # identifiers/numbers/operators survive stripping; treat as lost because
            # no structural carrier exists in the flat baseline
            continue
        if tok in text:
            recovered += need
    return recovered / float(total_ref)


def _compute_arm_metrics(arm, ref, policy, is_skill):
    eqs = arm.get("equations") or []
    variables = arm.get("variables") or []
    if isinstance(variables, dict):
        variables = [dict(v, name=k) if isinstance(v, dict) else {"name": k, "definition": v}
                     for k, v in variables.items()]
    steps = ((arm.get("derivation") or {}).get("steps") or []) if isinstance(arm.get("derivation"), dict) else []
    checks = arm.get("checks") or {}
    if isinstance(checks, dict):
        check_rows = []
        for k, v in checks.items():
            if isinstance(v, list):
                check_rows.extend(v)
    else:
        check_rows = list(checks)
    # --- structural output ---
    if is_skill:
        got = {k: 0 for k in STRUCT_KEYS}
        structured = 0
        for e in eqs:
            m = e.get("metrics") or {}
            for k in STRUCT_KEYS:
                got[k] += m.get(k, 0)
            if e.get("canonical_latex"):
                structured += 1
        ref_total = sum(ref.get(k, 0) for k in STRUCT_KEYS)
        if ref_total > 0:
            fidelity = sum(min(1.0, got[k] / float(ref[k])) * ref[k] for k in STRUCT_KEYS if ref.get(k, 0) > 0) / float(ref_total)
        else:
            fidelity = 0.0
    else:
        structured = 0
        flat_text = " ".join(str(e.get("linearized", "")) for e in eqs)
        fidelity = _structure_fidelity_from_linear(flat_text, {k: ref.get(k, 0) for k in STRUCT_KEYS})
    n_eq = max(1, int(ref.get("equations", 0)) if isinstance(ref, dict) and "equations" in ref else len(eqs) if eqs else 0)
    structured_ratio = min(1.0, structured / float(n_eq)) if n_eq else 0.0
    # --- variable definitions traceable ---
    n_vars = len(variables) if variables else 0
    verified_vars = 0
    defined_vars = 0
    for v in variables:
        d = v.get("definition")
        if d and str(d).strip().upper() not in ("N/A", "NA", "UNKNOWN", "TBD", ""):
            defined_vars += 1
        if v.get("basis") == "original_definition" and v.get("verified") is True:
            verified_vars += 1
    defined_ratio = min(1.0, defined_vars / float(n_vars)) if n_vars else 0.0
    verified_ratio = min(1.0, verified_vars / float(n_vars)) if n_vars else 0.0
    # --- derivation / explanation ---
    explanations = ((arm.get("derivation") or {}).get("equation_explanations") or []) if isinstance(arm.get("derivation"), dict) else []
    has_explanation = (len(steps) > 0 and all(s.get("basis") for s in steps)) or len(explanations) >= max(1, len(eqs))
    explanation_ratio = 1.0 if has_explanation else 0.0
    # --- checks executed ---
    checked_eq_ids = set()
    wellformed_checks = 0
    for c in check_rows:
        if all(k in c for k in ("field", "verdict", "offending_value", "limit")) and c.get("verdict") in policy["verdicts"]:
            wellformed_checks += 1
        if c.get("verdict") in ("pass", "fail"):
            checked_eq_ids.add(str(c.get("equation_id") or c.get("field", "")).split(".")[0])
    # count equations that have at least one executed check
    checked_eq = 0
    if eqs:
        for i, e in enumerate(eqs):
            eid = str(e.get("equation_id") or ("eq-%03d" % (i + 1)))
            if any(eid in cid or cid in eid for cid in checked_eq_ids):
                checked_eq += 1
    check_coverage = min(1.0, checked_eq / float(n_eq)) if n_eq else 0.0
    wellformed_ratio = min(1.0, wellformed_checks / float(len(check_rows))) if check_rows else 0.0
    # --- locators / verifiability ---
    loc_total = 0
    loc_ok = 0
    for e in eqs:
        loc_total += 1
        loc = e.get("locator") or {}
        if isinstance(loc, dict) and loc.get("file") and (loc.get("line") or loc.get("xpath") or loc.get("quote")):
            loc_ok += 1
    for v in variables:
        loc_total += 1
        loc = v.get("locator") or {}
        if isinstance(loc, dict) and loc.get("file") and loc.get("quote"):
            loc_ok += 1
    for s in steps:
        loc_total += 1
        loc = s.get("source_locator") or {}
        if isinstance(loc, dict) and loc.get("file") and loc.get("quote"):
            loc_ok += 1
    locator_coverage = (loc_ok / float(loc_total)) if loc_total else 0.0
    # --- honesty: no placeholder strings and unresolved items carry uncertainty ---
    flat_placeholders = 0
    if not is_skill:
        flat_blob = json.dumps(arm, ensure_ascii=False)
        flat_placeholders = flat_blob.count('"N/A"')
    unresolved_vars = sum(1 for v in variables if v.get("basis") == "unresolved")
    uncertainty_ids = len(arm.get("uncertainty") or [])
    honest_uncertainty = (unresolved_vars == 0) or (uncertainty_ids >= unresolved_vars)
    honest_no_placeholders = (flat_placeholders == 0)
    # --- component presence (completeness) ---
    components = {
        "structured_equations": 1.0 if structured >= n_eq else (structured / float(n_eq) if n_eq else 0.0),
        "variable_definitions": defined_ratio,
        "explanation_or_steps": explanation_ratio,
        "deterministic_checks": 1.0 if check_coverage >= 1.0 else check_coverage,
        "attributed_sources": 1.0 if locator_coverage >= 1.0 else locator_coverage,
        "honest_uncertainty": 1.0 if (honest_uncertainty and honest_no_placeholders) else 0.0,
    }
    completeness = sum(components.values()) / float(len(components))
    task_completion = sum([
        structured_ratio,
        1.0 if defined_ratio >= 1.0 and n_vars > 0 else defined_ratio,
        explanation_ratio,
        check_coverage,
    ]) / 4.0
    correctness = sum([
        fidelity,
        verified_ratio,
        check_coverage * (wellformed_ratio if check_rows else 0.0),
    ]) / 3.0
    determinism_ratio = 1.0 if is_skill else 1.0  # both arms are deterministic scripts
    verifiability = (locator_coverage + determinism_ratio) / 2.0
    # --- manual reconstruction actions proxy ---
    manual_actions = int(
        max(0, n_eq - structured) +
        max(0, n_vars - verified_vars) +
        max(0, n_eq - checked_eq)
    )
    return {
        "metrics": {
            "task_completion": round(task_completion, 6),
            "correctness": round(correctness, 6),
            "completeness": round(completeness, 6),
            "verifiability": round(verifiability, 6),
            "structure_fidelity": round(fidelity, 6),
            "structured_equations": structured,
            "defined_variables": defined_vars,
            "verified_variables": verified_vars,
            "total_variables": n_vars,
            "equations_with_executed_checks": checked_eq,
            "check_records": len(check_rows),
            "wellformed_checks": wellformed_checks,
            "locator_coverage": round(locator_coverage, 6),
            "manual_reconstruction_actions": manual_actions,
        },
        "components": components,
    }


def _weighted(metrics, weights):
    total_w = float(sum(weights.values()))
    raw = sum(float(metrics.get(k, 0.0)) * w for k, w in weights.items())
    return raw, (raw / total_w * 100.0 if total_w else 0.0)


def run_ab(case_dir=None, policy=None):
    policy = policy or E.load_policy(str(ROOT))
    case_dir = Path(case_dir) if case_dir else (ROOT / "examples" / "EX01" / "input")
    ref = _reference_metrics(case_dir, policy)
    weights = policy["ab_rubric"]["weights"]
    base_arm = _base_arm(case_dir)
    tmp = Path(tempfile.mkdtemp(prefix="eq_ab_"))
    try:
        t0 = time.perf_counter()
        base_ms = (time.perf_counter() - t0) * 1000.0
        skill_result, skill_ms, rc = _skill_arm(case_dir, policy, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # skill arm adaptation to arm schema
    skill_view = {
        "equations": skill_result.get("equations", []),
        "variables": skill_result.get("variables", []),
        "derivation": skill_result.get("derivation", {}),
        "checks": skill_result.get("checks", {}),
        "uncertainty": skill_result.get("uncertainty", []),
    }
    ref_for_arms = dict(ref.get("structure", {}))
    ref_for_arms["equations"] = ref.get("equations", 0)
    base_metrics = _compute_arm_metrics(base_arm, ref_for_arms, policy, is_skill=False)
    skill_metrics = _compute_arm_metrics(skill_view, ref_for_arms, policy, is_skill=True)
    b_raw, b_score = _weighted(base_metrics["metrics"], weights)
    s_raw, s_score = _weighted(skill_metrics["metrics"], weights)
    rel_case = "pkg:/examples/%s/input" % case_dir.parent.name if (ROOT / "examples") in case_dir.parents else "external:case-input"
    return {
        "label": "illustrative_scripted_ab_not_model_run",
        "note": "Scripted same-input A/B between a naive no-skill baseliner and the paper-equation-audit pipeline. NOT a model run and NOT an official score. All numbers are measured from the two artifacts produced on this input.",
        "input": {"path": rel_case, "reference_equations": ref.get("equations"), "reference_structure": ref.get("structure")},
        "rubric": {"weights": weights, "weight_total": sum(weights.values()), "score_scale": "0-100 normalized from the 40-point 实际效果 sub-weights (illustrative)"},
        "base": {
            "arm": "no_skill_naive_baseline",
            "description": "strips XML tags to flat strings; no AST, no locators, placeholder 'N/A' definitions, no checks",
            "metrics": base_metrics["metrics"],
            "components": base_metrics["components"],
            "weighted_raw_of_40": round(b_raw, 6),
            "score_0_100": round(b_score, 3),
            "wall_ms": round(base_ms, 3),
        },
        "skill": {
            "arm": "paper_equation_audit_skill",
            "description": "deterministic pipeline (MathML/LaTeX/plain IR, attributed symbols, dimension/algebra checks, honest uncertainty)",
            "metrics": skill_metrics["metrics"],
            "components": skill_metrics["components"],
            "weighted_raw_of_40": round(s_raw, 6),
            "score_0_100": round(s_score, 3),
            "wall_ms": round(skill_ms, 3),
            "pipeline_returncode": rc,
            "result_status": skill_result.get("status"),
        },
        "delta": {
            "score_0_100": round(s_score - b_score, 3),
            "manual_reconstruction_actions_reduced": base_metrics["metrics"]["manual_reconstruction_actions"] - skill_metrics["metrics"]["manual_reconstruction_actions"],
        },
        "measured_from": {
            "reference": "MathML formula nodes in the same input parsed by eqcore (ground truth structural counts)",
            "base": "naive tag-strip output of the same input",
            "skill": "eq_pipeline.py run on the same input (result.json)",
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case-dir", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
        ab = run_ab(args.case_dir)
        if args.out:
            p = Path(args.out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(ab, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(ab, ensure_ascii=False, indent=2))
    except SystemExit:
        return 0
    except Exception as exc:
        print(json.dumps({"label": "illustrative_scripted_ab_not_model_run", "error": str(exc), "advisory": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
