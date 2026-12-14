#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case-shape matrix for the numerics Skill.

More than a dozen synthetic case shapes, each exercising a branch the real
fixed cases may contain. Every case is built in a temporary directory, so the
matrix runs offline and writes nothing inside the package.

    python3 tests/case_shape_matrix.py
    python3 tests/case_shape_matrix.py --json

Exit code 0 means every shape behaved as declared. This complements
``tests/run_tests.py``: the behaviour suite checks the logic, this matrix checks
the *shape* coverage (missing data, contradictions, units, tolerance edges,
non-convergent candidates, multi-method agreement, no runnable code, ...).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)

import numerics  # noqa: E402

ROWS = []
FAILURES = []


def record(name, ok, detail):
    ROWS.append({"case": name, "ok": bool(ok), "detail": detail})
    if not ok:
        FAILURES.append("%s: %s" % (name, detail))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def build(root, case, spec, files=None):
    write_json(os.path.join(root, "case.json"), case)
    if spec is not None:
        write_json(os.path.join(root, "spec.json"), spec)
    for rel, text in (files or {}).items():
        write(os.path.join(root, rel), text)
    return root


def run_and_build(root, case, spec):
    runs = numerics.run_methods(spec, root, os.path.join(root, "work"),
                                os.path.join(root, "out"))
    substantive, failures, attr_failures = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    return runs, substantive, failures, attr_failures


def cli(args, timeout=120):
    return subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "numerics.py")]
                          + args, capture_output=True, text=True, timeout=timeout)


def method(mid, module="m.py", callable_="solve", outputs=None, params=None,
           sweeps=None, justification=None):
    row = {"method_id": mid, "name": mid,
           "invoke": {"mode": "direct", "module": module, "callable": callable_,
                      "inputs": [], "seed": 0, "timeout_seconds": 30},
           "params": params or [], "outputs": outputs or [], "evidence": []}
    if sweeps:
        row["sweeps"] = sweeps
    if justification:
        row["justification"] = justification
    return row


def metric(mid, claimed, tolerance=None, name=None, claimed_evidence=None, unit=None):
    return {"metric_id": mid, "name": name or mid, "claimed_value": claimed,
            "unit": unit,
            "claimed_evidence": claimed_evidence or [],
            "tolerance": tolerance}


# ---------------------------------------------------------------------------
# The matrix
# ---------------------------------------------------------------------------

def c01_missing_parameter(tmp):
    name = "missing_parameter"
    root = build(os.path.join(tmp, name), {"case_id": "c01"}, {
        "case_id": "c01",
        "methods": [method("M1", params=[{"name": "N", "value": None,
                                          "source_kind": "missing",
                                          "evidence": []}],
                           outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}, {"m.py": "def solve(N=None):\n    return {'a': 1.0}\n"})
    runs, sub, failures, _ = run_and_build(root, {"case_id": "c01"},
                                           json.load(open(os.path.join(root, "spec.json"))))
    param = sub["parameters"][0]
    ok = (not param["resolved"] and param["value"] is None
          and any(r["kind"] == "parameter_unresolved" for r in sub["refusals"])
          and sub["status"]["state"] == "complete"
          and any("unresolved" in g for g in
                  sub["uncertainty"]["completeness"]["gaps"]))
    record(name, ok, "unresolved parameter is a recorded gap, never a guessed value")


def c02_contradictory_values(tmp):
    name = "contradictory_paper_code"
    spec = {
        "case_id": "c02",
        "methods": [method("M1", params=[{"name": "N", "value": 1000,
                                          "source_kind": "paper",
                                          "conflict_with": "code_default",
                                          "evidence": []}],
                           outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c02"}, spec,
                 {"m.py": "def solve(N=1000):\n    return {'a': 1.0}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c02"}, spec)
    ok = (sub["parameters"][0]["conflict_with"] == "code_default"
          and not sub["parameters"][0]["resolved"]
          and any(r["kind"] == "parameter_unresolved" for r in sub["refusals"]))
    record(name, ok, "paper-vs-code conflict is kept and counted, not resolved silently")


def c03_unit_conversion(tmp):
    name = "unit_conversion"
    spec = {
        "case_id": "c03",
        "methods": [method("M1", params=[{"name": "h", "value": 0.005, "unit": "s",
                                          "reported_value": 5.0, "reported_unit": "ms",
                                          "conversion": "5.0 ms = 0.005 s",
                                          "source_kind": "paper",
                                          "evidence": [{"path": "paper.md",
                                                        "excerpt": "h = 5 ms"}]}],
                           outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c03"}, spec,
                 {"paper.md": "The step size is h = 5 ms.\n",
                  "m.py": "def solve(h=None):\n    return {'a': 1.0}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c03"}, spec)
    param = sub["parameters"][0]
    _e, warnings = numerics.validate_spec(spec, root, {"case_id": "c03"})
    ok = (param["conversion"] == "5.0 ms = 0.005 s"
          and param["reported_unit"] == "ms" and param["value"] == 0.005
          and not any("conversion note" in w for w in warnings))
    record(name, ok, "reported unit and conversion are shown next to the run value")


def c04_unit_mismatch_no_conversion(tmp):
    name = "unit_mismatch_unexplained"
    spec = {"case_id": "c04", "methods": [method("M1", params=[
        {"name": "h", "value": 0.005, "unit": "s", "reported_value": 5.0,
         "reported_unit": "ms", "source_kind": "paper", "evidence": []}],
        outputs=[])],
        "metrics": [], "materials_checklist": [], "environment_claims": [],
        "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c04"}, spec, {})
    _e, warnings = numerics.validate_spec(spec, root, {"case_id": "c04"})
    ok = any("conversion note" in w for w in warnings)
    record(name, ok, "unit change without a conversion note is warned about")


def c05_tolerance_zero_claim(tmp):
    name = "tolerance_zero_claim"
    spec = {
        "case_id": "c05",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [metric("m", 0.0, {"kind": "relative", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c05"}, spec,
                 {"m.py": "def solve():\n    return {'a': 0.05}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c05"}, spec)
    c = sub["comparisons"][0]
    ok = c["verdict"] == "within_tolerance" and c["tolerance_margin"] is not None
    record(name, ok, "claimed==0 falls back to the absolute deviation")


def c06_tolerance_absolute_or_relative(tmp):
    name = "tolerance_absolute_or_relative"
    spec = {
        "case_id": "c06",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [metric("m", 100.0, {"kind": "absolute_or_relative",
                                        "value": 0.001})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c06"}, spec,
                 {"m.py": "def solve():\n    return {'a': 100.0001}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c06"}, spec)
    c = sub["comparisons"][0]
    ok = c["verdict"] == "within_tolerance"
    record(name, ok, "absolute_or_relative passes when either deviation is inside")


def c07_candidate_raises(tmp):
    name = "candidate_raises"
    spec = {
        "case_id": "c07",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c07"}, spec,
                 {"m.py": "def solve():\n    raise ValueError('boom')\n"})
    runs, sub, _f, _a = run_and_build(root, {"case_id": "c07"}, spec)
    ok = (runs["M1"]["status"] in ("error", "exception")
          and sub["comparisons"][0]["verdict"] == "not_run"
          and any(r["kind"] == "not_run" for r in sub["refusals"]))
    record(name, ok, "a raising candidate is data, never a crash")


def c08_missing_module(tmp):
    name = "missing_module"
    spec = {"case_id": "c08", "methods": [method("M1", module="gone.py")],
            "metrics": [], "materials_checklist": [], "environment_claims": [],
            "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c08"}, spec, {})
    runs, sub, _f, _a = run_and_build(root, {"case_id": "c08"}, spec)
    ok = runs["M1"]["status"] == "missing_module" and sub["status"]["state"] == "refused"
    record(name, ok, "a missing candidate module is recorded, not raised")


def c09_timeout(tmp):
    name = "timeout"
    spec = {"case_id": "c09", "methods": [method(
        "M1", outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    spec["methods"][0]["invoke"]["timeout_seconds"] = 1
    root = build(os.path.join(tmp, name), {"case_id": "c09"}, spec,
                 {"m.py": "import time\n\ndef solve():\n    time.sleep(4)\n    return {'a': 1.0}\n"})
    runs, sub, _f, _a = run_and_build(root, {"case_id": "c09"}, spec)
    ok = runs["M1"]["status"] == "timeout" and sub["comparisons"][0]["verdict"] == "not_run"
    record(name, ok, "an over-budget candidate is a recorded timeout")


def c10_multiple_methods_agree(tmp):
    name = "multiple_methods_agree"
    spec = {
        "case_id": "c10",
        "methods": [
            method("M1", outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}],
                   justification="primary candidate stated by the paper"),
            method("M2", outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}],
                   justification="second plausible implementation"),
        ],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "cross_checks": [{"check_id": "X", "metric_id": "m", "method_id_a": "M1",
                          "method_id_b": "M2",
                          "tolerance": {"kind": "relative", "value": 0.01}}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c10"}, spec,
                 {"m.py": "def solve():\n    return {'a': 1.0}\n",
                  "m2.py": "def solve():\n    return {'a': 1.0000001}\n"})
    spec["methods"][1]["invoke"]["module"] = "m2.py"
    root = build(root, {"case_id": "c10"}, spec)
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c10"}, spec)
    ok = (len(sub["cross_checks"]) == 1
          and sub["cross_checks"][0]["verdict"] == "within_tolerance"
          and all(m.get("justification") for m in sub["methods"]))
    record(name, ok, "two implementations are run and cross-checked, not merged")


def c11_cross_disagreement(tmp):
    name = "cross_disagreement"
    spec = {
        "case_id": "c11",
        "methods": [method("M1", module="m.py",
                           outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}]),
                    method("M2", module="m2.py",
                           outputs=[{"metric_id": "m", "path": "/a", "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 1.0})],
        "cross_checks": [{"check_id": "X", "metric_id": "m", "method_id_a": "M1",
                          "method_id_b": "M2",
                          "tolerance": {"kind": "relative", "value": 1e-6}}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c11"}, spec,
                 {"m.py": "def solve():\n    return {'a': 1.0}\n",
                  "m2.py": "def solve():\n    return {'a': 1.5}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c11"}, spec)
    ok = (sub["cross_checks"][0]["verdict"] == "method_deviation"
          and any(r["kind"] == "cross_method_disagreement" for r in sub["refusals"]))
    record(name, ok, "a cross-method disagreement is an explicit open item")


def c12_no_runnable_code(tmp):
    name = "no_runnable_code"
    spec = {"case_id": "c12", "methods": [], "metrics": [],
            "materials_checklist": [{"item": "paper.md", "kind": "document",
                                     "status": "located", "evidence": []}],
            "environment_claims": [], "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c12"}, spec,
                 {"paper.md": "# A paper with no code.\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c12"}, spec)
    ok = sub["status"]["state"] == "refused" and sub["comparisons"] == []
    record(name, ok, "materials with no runnable code refuse honestly")


def c13_convergence_order_mismatch(tmp):
    name = "convergence_order_mismatch"
    spec = {
        "case_id": "c13",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/e",
                                           "reduce": "identity"}],
                           sweeps=[{"sweep_id": "SW", "param": "N",
                                    "values": [100, 200, 400], "metric_id": "m",
                                    "reference": 0.0, "expected_order": 4}])],
        "metrics": [metric("m", None)], "materials_checklist": [],
        "environment_claims": [], "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c13"}, spec,
                 {"m.py": "def solve(N=100):\n    return {'e': (1.0/N)**2}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c13"}, spec)
    conv = sub["convergence"][0]
    ok = (conv["order_match"] is False and conv["matched_convention"] is None
          and any(r["kind"] == "convergence_order_mismatch" for r in sub["refusals"]))
    record(name, ok, "an observed order that contradicts the paper is refused")


def c14_sweep_short(tmp):
    name = "sweep_short"
    spec = {
        "case_id": "c14",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/e",
                                           "reduce": "identity"}],
                           sweeps=[{"sweep_id": "SW", "param": "N", "values": [100],
                                    "metric_id": "m", "reference": 0.0}])],
        "metrics": [metric("m", None)], "materials_checklist": [],
        "environment_claims": [], "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c14"}, spec,
                 {"m.py": "def solve(N=100):\n    return {'e': 1.0/N}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c14"}, spec)
    conv = sub["convergence"][0]
    ok = (conv["n_points"] == 1 and conv["observed_order_vs_param"] is None
          and any("fewer than two usable points" in r for r in sub["status"]["reasons"]))
    record(name, ok, "a one-point sweep cannot report an order")


def c15_sweep_truncated(tmp):
    name = "sweep_truncated"
    spec = {
        "case_id": "c15",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/e",
                                           "reduce": "identity"}],
                           sweeps=[{"sweep_id": "SW", "param": "N",
                                    "values": [10, 20, 40, 80, 160, 320],
                                    "metric_id": "m", "reference": 0.0}])],
        "metrics": [metric("m", None)], "materials_checklist": [],
        "environment_claims": [], "attributions": [],
        "policy": {"max_sweep_points": 3}}
    root = build(os.path.join(tmp, name), {"case_id": "c15"}, spec,
                 {"m.py": "def solve(N=10):\n    return {'e': 1.0/N}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c15"}, spec)
    conv = sub["convergence"][0]
    ok = conv["truncated"] is True and conv["n_points"] == 3
    record(name, ok, "an over-long sweep is truncated and flagged, never silent")


def c16_default_shape_without_contract(tmp):
    name = "no_output_contract"
    spec = {
        "case_id": "c16",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c16"}, spec,
                 {"m.py": "def solve():\n    return {'a': 1.0}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c16"}, spec)
    result, mapping = numerics.build_result(sub, None, None)
    ok = ("_default" in mapping
          and all(k in result for k in ("cross_checks", "convergence",
                                        "tolerance_sensitivity", "replay")))
    record(name, ok, "the documented default shape carries every new section")


def c17_contract_strict_unmapped(tmp):
    name = "contract_strict_unmapped"
    case = {"case_id": "c17", "output_contract": {
        "type": "object", "additionalProperties": False,
        "required": ["case_id", "status", "mystery"],
        "properties": {"case_id": {"type": "string"}, "status": {"type": "string"},
                       "mystery": {"type": "object", "required": ["inner"],
                                   "properties": {"inner": {"type": "string"}}}}}}
    spec = {"case_id": "c17", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), case, spec, {})
    sub, _f, _a = numerics.build_substantive(spec, {}, root, case,
                                             numerics.inventory_input(root))
    result, mapping = numerics.build_result(sub, case["output_contract"], "/output_contract")
    ok = (result["status"] == "refused" and "_unmapped_required" in mapping
          and set(result) <= {"case_id", "status", "mystery"}
          and any("could not be mapped" in g for g in
                  sub["uncertainty"]["completeness"]["gaps"]))
    record(name, ok, "an unmappable required field is a recorded gap, not a downgrade")


def c18_malformed_case(tmp):
    name = "malformed_case"
    root = os.path.join(tmp, name)
    write(os.path.join(root, "case.json"), "{not valid json")
    p = cli(["inspect", "--input", root, "--out", os.path.join(root, "i.json")])
    partial = cli(["finalize", "--input", root, "--work", root + "/work",
                   "--output", root + "/out"])
    result_path = os.path.join(root, "out", "result.json")
    ok = (p.returncode == 2 and partial.returncode == 2
          and os.path.isfile(result_path)
          and json.load(open(result_path)).get("status") == "partial")
    record(name, ok, "malformed case.json fails closed but keeps a partial artefact")


def c19_binary_material(tmp):
    name = "binary_material"
    root = os.path.join(tmp, name)
    write(os.path.join(root, "case.json"), "{\"case_id\": \"c19\"}\n")
    os.makedirs(os.path.join(root, "materials"), exist_ok=True)
    with open(os.path.join(root, "materials", "p.pdf"), "wb") as handle:
        handle.write(b"%PDF-1.4\n" + b"\x00\x01\x02" * 80)
    verdict = numerics.resolve_evidence(root, {}, {
        "path": "materials/p.pdf", "locator": "p3", "excerpt": "anything"})
    ok = verdict["level"] == "locator_only" and verdict["verified"]
    record(name, ok, "a binary material is retained as locator_only, never 'verified'")


def c20_deterministic_refinalize(tmp):
    name = "deterministic_refinalize"
    example = os.path.join(PKG, "examples", "synthetic-numerics")
    work = os.path.join(tmp, name, "work")
    out = os.path.join(tmp, name, "out")
    os.makedirs(work, exist_ok=True)
    cli(["prepare", "--input", example, "--work", work, "--output", out])
    shutil.copy(os.path.join(example, "spec.json"), os.path.join(work, "spec.json"))
    cli(["run", "--input", example, "--work", work, "--output", out])
    cli(["finalize", "--input", example, "--work", work, "--output", out])
    first = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    cli(["finalize", "--input", example, "--work", work, "--output", out])
    second = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    # run the full validate command too
    v = cli(["validate", "--input", example, "--work", work, "--output", out])
    ok = (first == second and v.returncode == 0
          and '"cross_checks"' in first and '"convergence"' in first)
    record(name, ok, "sweeps included, re-finalize is byte-identical and validate passes")


def c21_non_convergent_sweep(tmp):
    name = "non_convergent_sweep"
    spec = {
        "case_id": "c21",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/e",
                                           "reduce": "identity"}],
                           sweeps=[{"sweep_id": "SW", "param": "N",
                                    "values": [10, 20, 40], "metric_id": "m",
                                    "reference": 0.0, "expected_order": 4}])],
        "metrics": [metric("m", None)], "materials_checklist": [],
        "environment_claims": [], "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c21"}, spec,
                 {"m.py": "def solve(N=10):\n    return {'e': (N / 10.0) ** 3}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c21"}, spec)
    conv = sub["convergence"][0]
    ok = (conv["order_match"] is False
          and any(r["kind"] == "convergence_order_mismatch" for r in sub["refusals"]))
    record(name, ok, "an error that grows with the parameter is divergence, not an order match")


def c22_exact_zero_sweep(tmp):
    name = "exact_zero_sweep"
    spec = {
        "case_id": "c22",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/e",
                                           "reduce": "identity"}],
                           sweeps=[{"sweep_id": "SW", "param": "N",
                                    "values": [10, 20, 40], "metric_id": "m",
                                    "reference": 0.0, "expected_order": 4}])],
        "metrics": [metric("m", None)], "materials_checklist": [],
        "environment_claims": [], "attributions": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c22"}, spec,
                 {"m.py": "def solve(N=10):\n    return {'e': 0.0}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c22"}, spec)
    conv = sub["convergence"][0]
    ok = (conv["order_match"] is None
          and not any(r["kind"] == "convergence_order_mismatch" for r in sub["refusals"]))
    record(name, ok, "an exact match to the reference has no observable order and is not a mismatch")


def _contract_result(root, case, spec):
    sub, _f, _a = numerics.build_substantive(spec, {}, root, case,
                                             numerics.inventory_input(root))
    return numerics.build_result(sub, case.get("output_contract"), "/output_contract")


def c23_contract_fields_list(tmp):
    name = "contract_fields_list"
    case = {"case_id": "c23", "output_contract": {
        "fields": ["case_id", "status", "summary"],
        "additionalProperties": False}}
    spec = {"case_id": "c23", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), case, spec, {})
    result, mapping = _contract_result(root, case, spec)
    ok = (set(result) == {"case_id", "status", "summary"}
          and not mapping.get("_unmapped_required"))
    record(name, ok, "a {fields:[names]} contract emits its declared fields, not a null placeholder")


def c24_contract_required_only(tmp):
    name = "contract_required_only"
    case = {"case_id": "c24", "output_contract": {
        "type": "object", "additionalProperties": False,
        "required": ["case_id", "status", "summary"]}}
    spec = {"case_id": "c24", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), case, spec, {})
    result, mapping = _contract_result(root, case, spec)
    ok = (set(result) == {"case_id", "status", "summary"}
          and not mapping.get("_unmapped_required"))
    record(name, ok, "a required-only JSON Schema is respected instead of falling back")


def c25_contract_ref_defs(tmp):
    name = "contract_ref_defs"
    case = {"case_id": "c25", "output_contract": {
        "$ref": "#/$defs/Out",
        "$defs": {"Out": {"additionalProperties": False,
                            "required": ["case_id", "status"],
                            "properties": {"case_id": {"type": "string"},
                                           "status": {"type": "string"}}}}}}
    spec = {"case_id": "c25", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), case, spec, {})
    result, _mapping = _contract_result(root, case, spec)
    ok = set(result) == {"case_id", "status"} and "$ref" not in result
    record(name, ok, "a $ref/$defs JSON Schema is unwrapped, not treated as field names")


def c26_contract_name_list(tmp):
    name = "contract_name_list"
    case = {"case_id": "c26", "output_contract": ["case_id", "status", "summary"]}
    spec = {"case_id": "c26", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), case, spec, {})
    result, _mapping = _contract_result(root, case, spec)
    ok = set(result) == {"case_id", "status", "summary"}
    record(name, ok, "a bare list of contract field names is honoured")


def c27_metric_wide_attribution(tmp):
    name = "metric_wide_attribution"
    spec = {
        "case_id": "c27",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [metric("m", 1.0, {"kind": "relative", "value": 0.001},
                           claimed_evidence=[{"path": "m.py", "excerpt": "0.5"}])],
        "attributions": [{"metric_id": "m", "cause": "implementation",
                          "explanation": "candidate returns the half value",
                          "evidence": [{"path": "m.py",
                                        "excerpt": "return {'a': 0.5"}]}],
        "materials_checklist": [], "environment_claims": [], "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c27"}, spec,
                 {"m.py": "def solve():\n    return {'a': 0.5}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c27"}, spec)
    ok = (sub["comparisons"][0]["verdict"] == "explained_deviation"
          and not any(r["kind"] == "attribution_orphan" for r in sub["refusals"]))
    record(name, ok, "a metric-wide attribution explains the deviation instead of being an orphan")


def c28_huge_material(tmp):
    name = "huge_material"
    root = os.path.join(tmp, name)
    write(os.path.join(root, "case.json"), "{\"case_id\": \"c28\"}\n")
    os.makedirs(os.path.join(root, "materials"), exist_ok=True)
    with open(os.path.join(root, "materials", "huge.md"), "w", encoding="utf-8") as handle:
        handle.write("A" * (9 * 1024 * 1024))
    verdict = numerics.resolve_evidence(root, {}, {"path": "materials/huge.md",
                                                   "excerpt": "A"})
    materials = numerics.inventory_input(root)
    entry = [m for m in materials if m["path"] == "materials/huge.md"]
    ok = (verdict["level"] == "locator_only" and verdict["verified"]
          and entry and entry[0]["readable"] is False
          and entry[0]["format"] == "binary")
    record(name, ok, "an over-size material is a retained locator, not a crash or a false match")


def c29_empty_material(tmp):
    name = "empty_material"
    root = os.path.join(tmp, name)
    write(os.path.join(root, "case.json"), "{\"case_id\": \"c29\"}\n")
    write(os.path.join(root, "materials", "empty.md"), "")
    write(os.path.join(root, "materials", "paper.md"), "The step count is N = 1000.\n")
    verdict = numerics.resolve_evidence(root, {}, {"path": "materials/empty.md",
                                                   "excerpt": "N = 1000"})
    good = numerics.resolve_evidence(root, {}, {"path": "materials/paper.md",
                                                "excerpt": "step count is N = 1000"})
    materials = numerics.inventory_input(root)
    empty = [m for m in materials if m["path"] == "materials/empty.md"]
    ok = (not verdict["verified"] and good["verified"] and verdict["level"] == "exact"
          and empty and empty[0]["bytes"] == 0 and empty[0]["line_count"] == 0)
    record(name, ok, "a zero-byte material is inventoried and cannot satisfy an excerpt")


def c30_malformed_json_material(tmp):
    name = "malformed_json_material"
    root = os.path.join(tmp, name)
    write(os.path.join(root, "case.json"), "{\"case_id\": \"c30\"}\n")
    write(os.path.join(root, "materials", "broken.json"), "{not valid json")
    materials = numerics.inventory_input(root)
    entry = [m for m in materials if m["path"] == "materials/broken.json"]
    verdict = numerics.resolve_evidence(root, {}, {"path": "materials/broken.json",
                                                   "excerpt": "not valid json"})
    ok = (entry and entry[0]["format"] == "text" and entry[0]["readable"]
          and verdict["verified"])
    record(name, ok, "a malformed JSON material degrades to text and is not parsed as JSON")


def c31_metric_unit_mismatch(tmp):
    name = "metric_unit_mismatch"
    spec = {
        "case_id": "c31",
        "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                           "reduce": "identity"}])],
        "metrics": [{"metric_id": "m", "name": "m", "claimed_value": 1.0,
                     "claimed_unit": "s", "unit": "ms",
                     "claimed_evidence": [], "tolerance": None}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c31"}, spec, {})
    _e, warnings = numerics.validate_spec(spec, root, {"case_id": "c31"})
    ok = any("without a conversion note" in w for w in warnings)
    record(name, ok, "a metric unit change without a conversion note is warned about")


def c32_change_records_default_shape(tmp):
    name = "change_records_default_shape"
    spec = {"case_id": "c32",
            "methods": [method("M1", outputs=[{"metric_id": "m", "path": "/a",
                                               "reduce": "identity"}])],
            "metrics": [metric("m", 1.0, {"kind": "absolute", "value": 0.1})],
            "change_records": ["scaffold inspected"],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = build(os.path.join(tmp, name), {"case_id": "c32"}, spec,
                 {"m.py": "def solve():\n    return {'a': 1.0}\n"})
    _runs, sub, _f, _a = run_and_build(root, {"case_id": "c32"}, spec)
    result, mapping = numerics.build_result(sub, None, None)
    records = result.get("change_records") or []
    ok = ("_default" in mapping and records
          and records[0]["action"] == "declared"
          and any(r["action"] == "validated" for r in records))
    record(name, ok, "the default shape records an ordered change log, declared entries first")


CASES = [c01_missing_parameter, c02_contradictory_values, c03_unit_conversion,
         c04_unit_mismatch_no_conversion, c05_tolerance_zero_claim,
         c06_tolerance_absolute_or_relative, c07_candidate_raises,
         c08_missing_module, c09_timeout, c10_multiple_methods_agree,
         c11_cross_disagreement, c12_no_runnable_code,
         c13_convergence_order_mismatch, c14_sweep_short, c15_sweep_truncated,
         c16_default_shape_without_contract, c17_contract_strict_unmapped,
         c18_malformed_case, c19_binary_material, c20_deterministic_refinalize,
         c21_non_convergent_sweep, c22_exact_zero_sweep, c23_contract_fields_list,
         c24_contract_required_only, c25_contract_ref_defs, c26_contract_name_list,
         c27_metric_wide_attribution, c28_huge_material, c29_empty_material,
         c30_malformed_json_material, c31_metric_unit_mismatch,
         c32_change_records_default_shape]


def main():
    json_only = "--json" in sys.argv
    tmp = tempfile.mkdtemp(prefix="numerics_matrix_")
    try:
        for case in CASES:
            try:
                case(tmp)
            except Exception as exc:  # a shape must not crash the matrix
                record(case.__name__, False, "raised %s: %s"
                       % (exc.__class__.__name__, exc))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = sum(1 for r in ROWS if r["ok"])
    report = {"matrix_cases": len(ROWS), "passed": ok, "failed": len(FAILURES),
              "all_passed": not FAILURES, "rows": ROWS, "failures": FAILURES}
    if json_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for row in ROWS:
            print("%s %-34s %s" % ("PASS" if row["ok"] else "FAIL",
                                   row["case"], row["detail"]))
        print("case_shape_matrix: %d/%d passed" % (ok, len(ROWS)))
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    sys.exit(main())
