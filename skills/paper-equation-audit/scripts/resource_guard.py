#!/usr/bin/env python3
"""resource_guard.py - run the pipeline on a ~3x-sized fixture and measure.

Baseline is measured from the shipped example input at runtime; the scaled
fixture is generated deterministically from the policy multiplier.  Compares
equation/symbol/byte multipliers and checks wall time and peak RSS against the
declared budgets.  Advisory only: always exits 0.
"""
from __future__ import annotations

import json
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import eqcore as E
import eq_parse as P
import eq_symbols as SY
import eq_explain as EX
import eq_algebra as AL
import eq_dimension as D


def _peak_mib():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return rss / (1024.0 * 1024.0)
    return rss / 1024.0


def _run_pipeline_inproc(input_dir, work_dir, out_dir, policy):
    """Run the same steps as eq_pipeline run, in-process, measuring wall time."""
    t0 = time.perf_counter()
    pr = P.build_parse_result(input_dir, work_dir, policy)
    vr = SY.build_variables(pr, input_dir, work_dir, policy)
    dr = EX.build_derivation(pr, input_dir, work_dir, policy)
    alg = AL.build_algebra_result(pr, vr, work_dir, policy)
    dim_checks = []
    sym_dims = {}
    for v in vr.get("variables", []):
        if v.get("basis") == "unresolved":
            continue
        d = D.parse_dimension_str(v.get("dimension"), policy) if v.get("dimension") else None
        if d is None and v.get("unit"):
            u = D.parse_unit_expr(v.get("unit"), policy)
            if "error" not in u:
                d = u["dim"]
        if d is not None:
            sym_dims[v["name"]] = d
    for rec in pr.get("equations", []):
        dim_checks.append(D.check_equation_dimension(rec, sym_dims, policy))
    wall = time.perf_counter() - t0
    return {
        "equations": len(pr.get("equations", [])),
        "symbols": len(vr.get("variables", [])),
        "findings": len(pr.get("findings", [])) + len(vr.get("findings", [])) + len(dr.get("findings", [])) + len(alg.get("findings", [])),
        "dimension_checks": len(dim_checks),
        "algebraic_checks": len(alg["checks"]["algebraic"]),
        "wall_s": wall,
        "capabilities": pr.get("capabilities", {}),
    }


def _dir_bytes(p):
    return sum(f.stat().st_size for f in Path(p).rglob("*") if f.is_file())


def _build_scaled_fixture(root, n_equations, n_symbols, policy):
    inp = Path(root) / "input"
    work = Path(root) / "work"
    out = Path(root) / "output"
    (inp / "artifacts").mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<article xmlns="http://www.w3.org/1998/Math/MathML">']
    notes = []
    for i in range(1, n_equations + 1):
        e = "E_%d" % i
        m = "m_%d" % i
        v = "v_%d" % i
        parts.append(
            '<disp-formula id="eq-%d"><math><msub><mi>E</mi><mn>%d</mn></msub><mo>=</mo>'
            '<mfrac><mn>1</mn><mn>2</mn></mfrac><msub><mi>m</mi><mn>%d</mn></msub>'
            '<msup><msub><mi>v</mi><mn>%d</mn></msub><mn>2</mn></msup><mo>+</mo>'
            '<msqrt><mi>y</mi></msqrt></math></disp-formula>' % (i, i, i, i))
    parts.append("</article>")
    (inp / "artifacts" / "source-formulas.xml").write_text("\n".join(parts), encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({
        "case_id": "RESOURCE-GUARD", "formula_representation": "mathml",
        "output_contract": {"status": "string", "parsed_equations": "array", "variable_table": "array",
                             "derivation": "object", "verification": "object", "uncertainty": "array"},
    }), encoding="utf-8")
    (inp / "task.md").write_text("Resource guard fixture with %d equations.\n" % n_equations, encoding="utf-8")
    for i in range(1, n_equations + 1):
        notes.append({"name": "E_%d" % i, "definition": "energy %d" % i, "unit": "J", "dimension": "M L^2 T^-2",
                      "basis": "common_sense_supplement", "note": "generated resource-guard fixture"})
        notes.append({"name": "m_%d" % i, "definition": "mass %d" % i, "unit": "kg", "dimension": "M",
                      "basis": "common_sense_supplement", "note": "generated resource-guard fixture"})
        notes.append({"name": "v_%d" % i, "definition": "speed %d" % i, "unit": "m/s", "dimension": "L T^-1",
                      "basis": "common_sense_supplement", "note": "generated resource-guard fixture"})
    notes.append({"name": "y", "definition": "length y", "unit": "m", "dimension": "L",
                  "basis": "common_sense_supplement", "note": "generated resource-guard fixture"})
    (work / "symbol-notes.json").write_text(json.dumps({"symbols": notes}), encoding="utf-8")
    steps = []
    for i in range(1, n_equations + 1):
        steps.append({
            "step_id": "s%d" % i, "from": "E_%d" % i, "to": "E_%d" % i,
            "operation": "identity step (resource guard)", "basis": "verified_transform",
        })
    (work / "derivation-plan.json").write_text(json.dumps({"steps": steps}), encoding="utf-8")
    return inp, work, out


def run_guard(examples_root=None, policy=None):
    policy = policy or E.load_policy(str(ROOT))
    examples_root = Path(examples_root) if examples_root else (ROOT / "examples")
    base_input = examples_root / "EX01" / "input"
    guard = policy["resource_guard"]
    mult = float(guard["example_multiplier"])
    budget_s = float(guard["budget_seconds"])
    budget_mib = float(guard["budget_peak_mib"])
    tmp = Path(tempfile.mkdtemp(prefix="eq_rg_"))
    try:
        # ---- baseline measured on the shipped example ----
        base_work = tmp / "base_work"
        base_out = tmp / "base_out"
        base_work.mkdir(parents=True, exist_ok=True)
        base_out.mkdir(parents=True, exist_ok=True)
        for extra in ("symbol-notes.json", "derivation-plan.json", "substitutions.json"):
            src = base_input / extra
            if src.is_file():
                shutil.copy2(src, base_work / extra)
        base_meas = _run_pipeline_inproc(base_input, base_work, base_out, policy)
        base_bytes = _dir_bytes(base_input)
        base_eq = max(1, base_meas["equations"])
        base_sym = max(1, base_meas["symbols"])
        # ---- ~3x fixture ----
        target_eq = max(1, int(round(base_eq * mult)))
        target_sym_per_eq = 3
        target_syms = max(base_sym, int(round(target_eq * target_sym_per_eq)) + 1)
        inp2, work2, out2 = _build_scaled_fixture(tmp / "scaled", target_eq, target_syms, policy)
        t0 = time.perf_counter()
        scaled_meas = _run_pipeline_inproc(inp2, work2, out2, policy)
        wall = time.perf_counter() - t0
        peak = _peak_mib()
        scaled_bytes = _dir_bytes(inp2)
        eq_ratio = scaled_meas["equations"] / float(base_eq)
        sym_ratio = scaled_meas["symbols"] / float(max(1, base_meas["symbols"]))
        byte_ratio = scaled_bytes / float(max(1, base_bytes))
        checks = {
            "equation_multiplier_in_range": guard["min_measured_multiplier"] <= eq_ratio <= guard["max_measured_multiplier"],
            "symbol_multiplier_in_range": guard["min_measured_multiplier"] <= sym_ratio <= guard["max_measured_multiplier"],
            "wall_within_budget": wall <= budget_s,
            "peak_within_budget": peak <= budget_mib,
        }
        status = "PASS" if all(checks.values()) else "FAIL"
        result = {
            "status": status,
            "advisory_exit_code": 0,
            "policy_multiplier": mult,
            "baseline": {
                "input_files_bytes": base_bytes, "equations": base_meas["equations"],
                "symbols": base_meas["symbols"], "wall_s": round(base_meas["wall_s"], 6),
                "dimension_checks": base_meas["dimension_checks"], "algebraic_checks": base_meas["algebraic_checks"],
            },
            "scaled": {
                "input_files_bytes": scaled_bytes, "equations": scaled_meas["equations"],
                "symbols": scaled_meas["symbols"], "wall_s": round(wall, 6),
                "dimension_checks": scaled_meas["dimension_checks"], "algebraic_checks": scaled_meas["algebraic_checks"],
            },
            "measured_multipliers": {
                "equations": round(eq_ratio, 4),
                "symbols": round(sym_ratio, 4),
                "bytes": round(byte_ratio, 4),
            },
            "budgets": {"wall_s": budget_s, "peak_mib": budget_mib,
                        "min_multiplier": guard["min_measured_multiplier"], "max_multiplier": guard["max_measured_multiplier"]},
            "peak_rss_mib": round(peak, 3),
            "checks": checks,
            "note": "baseline measured from the shipped example input at runtime; scaled fixture generated deterministically from policy.example_multiplier",
        }
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    out = None
    args = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(args):
        if args[i] == "--out" and i + 1 < len(args):
            out = args[i + 1]
            i += 2
        else:
            i += 1
    try:
        res = run_guard()
    except Exception as exc:
        res = {"status": "FAIL", "error": str(exc), "advisory_exit_code": 0}
    if out:
        try:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
