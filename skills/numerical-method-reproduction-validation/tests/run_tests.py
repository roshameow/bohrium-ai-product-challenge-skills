#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic behaviour suite for the numerics Skill.

Runs entirely offline, writes only inside a temporary directory, and prints
``self_test: PASS`` on success. Exits non-zero on the first failed check.

    python3 tests/run_tests.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)

import numerics  # noqa: E402
import run_probe  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(condition, label):
    global PASS, FAIL
    if condition:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(label)
        print("FAIL: %s" % label)


def eq(actual, expected, label):
    check(actual == expected, "%s (got %r, want %r)" % (label, actual, expected))


def run_cli(args, timeout=120):
    proc = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "numerics.py")]
                          + args, capture_output=True, text=True, timeout=timeout)
    return proc


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def probe(job):
    proc = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "run_probe.py"),
                           "--job", "-"], input=json.dumps(job),
                          capture_output=True, text=True, timeout=60)
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# 1. Contract discovery and coercion
# ---------------------------------------------------------------------------

def test_contract():
    eq(numerics.norm_key("Output Contract"), "outputcontract", "norm_key")
    eq(numerics.norm_key("case_id"), "caseid", "norm_key underscore")
    case = {"case_id": "c1", "nested": {"output_contract": {"x": {"type": "string"}}}}
    contract, ptr = numerics.find_contract(case)
    eq(contract, {"x": {"type": "string"}}, "find_contract nested")
    eq(ptr, "/nested/output_contract", "find_contract pointer")
    contract2, ptr2 = numerics.find_contract({"output_schema": {"required": ["a"]}})
    eq(contract2, {"required": ["a"]}, "find_contract output_schema")
    eq(numerics.contract_fields({"properties": {"a": {"type": "string"}},
                                 "required": ["a"]}), {"a": {"type": "string"}},
       "contract_fields properties")
    eq(numerics.contract_required({"required": ["a", "b"]}), ["a", "b"],
       "contract_required")
    eq(numerics._coerce(5, "string"), "5", "coerce int to string")
    eq(numerics._coerce(None, "array"), None, "coerce none array")
    eq(numerics._coerce("x", "array"), ["x"], "coerce scalar to array")
    eq(numerics._coerce("1.5", "number"), 1.5, "coerce numeric string")
    eq(numerics._coerce("bad", "number"), None, "coerce bad number")
    adapted = numerics._adapt_object({"case_id": "c", "junk": 1},
                                     {"properties": {"caseId": {"type": "string"}}})
    eq(adapted, {"caseId": "c"}, "adapt_object by normalised name")


def test_evidence(tmp):
    write(os.path.join(tmp, "a.md"), "The step count is N = 1000.\n")
    verdict = numerics.resolve_evidence(tmp, {}, {
        "path": "a.md", "locator": "p1", "excerpt": "step count is N = 1000"})
    check(verdict["verified"] and verdict["exact"], "evidence exact match")
    verdict = numerics.resolve_evidence(tmp, {}, {"path": "a.md", "excerpt": "absent text"})
    check(not verdict["verified"], "evidence missing excerpt fails")
    verdict = numerics.resolve_evidence(tmp, {}, {"path": "../a.md", "excerpt": "x"})
    eq(verdict["level"], "invalid", "evidence path escape rejected")
    verdict = numerics.resolve_evidence(tmp, {}, {"path": "nope.md", "excerpt": "x"})
    eq(verdict["level"], "missing", "evidence missing file")
    verdict = numerics.resolve_evidence(tmp, {"tolerances": {"final": {"kind": "relative"}}},
                                        {"pointer": "/tolerances/final", "excerpt": "relative"})
    check(verdict["verified"], "evidence pointer resolves")
    verdict = numerics.resolve_evidence(tmp, {}, {"pointer": "/nope", "excerpt": "x"})
    eq(verdict["level"], "missing", "evidence bad pointer")


# ---------------------------------------------------------------------------
# 2. Probe reducers
# ---------------------------------------------------------------------------

def test_reducers(tmp):
    write(os.path.join(tmp, "m.py"),
          "def f():\n"
          "    return {'series': [1.0, 2.0, 4.0], 'errors': [0.5, -0.25, 0.1],\n"
          "            'ref': [0.0, 0.0, 0.0], 'scalars': [4.0, 8.0]}\n")
    job = {"method_id": "M", "module_path": os.path.join(tmp, "m.py"), "callable": "f",
           "params": {}, "inputs": [], "outputs": [
               {"metric_id": "id", "path": "/errors/0", "reduce": "identity"},
               {"metric_id": "maxabs", "path": "/errors", "reduce": "abs_max"},
               {"metric_id": "l2", "path": "/errors", "reduce": "l2"},
               {"metric_id": "cnt", "path": "/series", "reduce": "count"},
               {"metric_id": "last", "path": "/series", "reduce": "last"},
               {"metric_id": "slope", "path": "/scalars", "reduce": "loglog_slope"},
               {"metric_id": "diff", "path": "/series", "reduce": "diff_max_abs",
                "reference_path": "/ref"}]}
    out = probe(job)
    eq(out["status"], "ok", "probe ok")
    eq(out["metrics"]["id"], 0.5, "probe identity pointer")
    eq(out["metrics"]["maxabs"], 0.5, "probe abs_max")
    check(abs(out["metrics"]["l2"] - (0.25 + 0.0625 + 0.01) ** 0.5) < 1e-12, "probe l2")
    eq(out["metrics"]["cnt"], 3, "probe count")
    eq(out["metrics"]["last"], 4.0, "probe last")
    eq(out["metrics"]["diff"], 4.0, "probe diff_max_abs")
    check(out["metrics"]["slope"] is not None, "probe loglog_slope")
    # failure is data, not a crash
    write(os.path.join(tmp, "bad.py"), "def f():\n    raise ValueError('boom')\n")
    out = probe({"method_id": "M", "module_path": os.path.join(tmp, "bad.py"),
                 "callable": "f", "params": {}, "inputs": [],
                 "outputs": [{"metric_id": "x", "path": "/x", "reduce": "identity"}]})
    eq(out["status"], "error", "probe catches exception")
    check("boom" in out["error"], "probe reports the error text")
    eq(out["metrics"]["x"], None, "probe null metric on error")
    out = probe({"method_id": "M", "module_path": os.path.join(tmp, "missing.py"),
                 "callable": "f", "params": {}, "inputs": [], "outputs": []})
    eq(out["exit"], "missing_module", "probe missing module")


# ---------------------------------------------------------------------------
# 3. Comparison and attribution logic
# ---------------------------------------------------------------------------

def make_case(tmp, name, case_obj, spec_obj, methods):
    root = os.path.join(tmp, name)
    write_json(os.path.join(root, "case.json"), case_obj)
    write_json(os.path.join(root, "spec.json"), spec_obj)
    for rel, text in methods.items():
        write(os.path.join(root, rel), text)
    return root


HEALTHY = ("def solve(N=1000):\n    return {'final': 0.5, 'points': [1.0, 2.0, 4.0],\n"
           "            'steps': N}\n")


def test_comparison_logic(tmp):
    case = {"case_id": "c", "tolerances": {"m1": {"kind": "relative", "value": 0.1}}}
    spec = {
        "case_id": "c",
        "methods": [
            {"method_id": "M1", "invoke": {"mode": "direct", "module": "m.py", "callable": "solve"},
             "params": [{"name": "N", "value": 1000, "source_kind": "paper",
                         "evidence": [{"path": "m.py", "excerpt": "def solve"}]}],
             "outputs": [{"metric_id": "m1", "path": "/final", "reduce": "identity"},
                         {"metric_id": "m2", "path": "/points", "reduce": "max"},
                         {"metric_id": "bad", "path": "/nope", "reduce": "identity"}]},
            {"method_id": "M2", "invoke": {"mode": "direct", "module": "gone.py", "callable": "solve"},
             "params": [], "outputs": [{"metric_id": "m1", "path": "/final", "reduce": "identity"}]},
        ],
        "metrics": [
            {"metric_id": "m1", "name": "m1", "claimed_value": 0.5,
             "claimed_evidence": [{"path": "m.py", "excerpt": "return {'final': 0.5"}],
             "tolerance": {"kind": "relative", "value": 0.1,
                           "evidence": [{"pointer": "/tolerances/m1", "excerpt": "relative"}]}},
            {"metric_id": "m2", "name": "m2", "claimed_value": 4.0,
             "claimed_evidence": [{"path": "m.py", "excerpt": "points"}]},
            {"metric_id": "m3", "name": "m3", "claimed_value": 1.0, "claimed_evidence": []},
        ],
        "attributions": [],
        "materials_checklist": [], "environment_claims": [],
        "policy": {"timeout_seconds": 30},
    }
    root = make_case(tmp, "cmp", case, spec, {"m.py": HEALTHY})
    proc = run_cli(["run", "--input", root, "--spec", root + "/spec.json",
                     "--work", root + "/work", "--output", root + "/out"])
    check(proc.returncode == 0, "run exits 0 when one method works")
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    substantive, failures, attr_failures = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    verdicts = {(c["method_id"], c["metric_id"]): c["verdict"]
                for c in substantive["comparisons"]}
    eq(verdicts[("M1", "m1")], "within_tolerance", "comparison within tolerance")
    eq(verdicts[("M1", "m2")], "no_tolerance_declared", "comparison missing tolerance")
    eq(verdicts[("M1", "bad")], "not_measured", "comparison metric unresolved")
    eq(verdicts[("M2", "m1")], "not_run", "comparison method missing module")
    eq(verdicts[(None, "m3")], "not_measured", "declared metric with no producer")
    check(any(r["kind"] == "not_run" for r in substantive["refusals"]),
          "missing method recorded as refusal")
    eq(substantive["status"]["state"], "complete",
       "a produced answer stays complete while gaps are recorded")
    check(substantive["uncertainty"]["completeness"]["gaps"]
          and substantive["uncertainty"]["completeness"]["level"] == "complete_with_gaps",
          "the failure conditions are kept as recorded gaps")


def test_explained_and_unexplained(tmp):
    case = {"case_id": "c", "tolerances": {"m1": {"kind": "relative", "value": 0.001},
                                           "m2": {"kind": "relative", "value": 0.001}}}
    code = "def solve():\n    return {'a': 0.5, 'b': 0.5}\n"
    base_methods = [
        {"method_id": "M1", "invoke": {"mode": "direct", "module": "m.py", "callable": "solve"},
         "params": [], "outputs": [{"metric_id": "m1", "path": "/a", "reduce": "identity"},
                                   {"metric_id": "m2", "path": "/b", "reduce": "identity"}]},
    ]
    metrics = [
        {"metric_id": "m1", "name": "m1", "claimed_value": 1.0,
         "claimed_evidence": [{"path": "m.py", "excerpt": "0.5"}],
         "tolerance": {"kind": "relative", "value": 0.001,
                       "evidence": [{"pointer": "/tolerances/m1", "excerpt": "relative"}]}},
        {"metric_id": "m2", "name": "m2", "claimed_value": 1.0,
         "claimed_evidence": [{"path": "m.py", "excerpt": "0.5"}],
         "tolerance": {"kind": "relative", "value": 0.001,
                       "evidence": [{"pointer": "/tolerances/m2", "excerpt": "relative"}]}},
    ]
    spec = {"case_id": "c", "methods": base_methods, "metrics": metrics,
            "attributions": [{"method_id": "M1", "metric_id": "m1",
                              "cause": "implementation",
                              "explanation": "candidate returns the half value",
                              "evidence": [{"path": "m.py", "excerpt": "return {'a': 0.5"}]}],
            "materials_checklist": [], "environment_claims": [],
            "policy": {"timeout_seconds": 30}}
    root = make_case(tmp, "attr", case, spec, {"m.py": code})
    run_cli(["run", "--input", root, "--spec", root + "/spec.json",
                     "--work", root + "/work", "--output", root + "/out"])
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    substantive, _f, _a = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    v = {c["metric_id"]: c["verdict"] for c in substantive["comparisons"]}
    eq(v["m1"], "explained_deviation", "sourced attribution explains deviation")
    eq(v["m2"], "unexplained_deviation", "deviation without attribution stays unexplained")
    # an attribution whose evidence does not resolve must NOT explain anything
    spec2 = json.loads(json.dumps(spec))
    spec2["attributions"][0]["evidence"] = [{"path": "m.py", "excerpt": "NOT PRESENT"}]
    substantive2, _f, attr_failures = numerics.build_substantive(
        spec2, runs, root, case, numerics.inventory_input(root))
    v2 = {c["metric_id"]: c["verdict"] for c in substantive2["comparisons"]}
    eq(v2["m1"], "unexplained_deviation", "unresolved attribution does not explain")
    check(len(attr_failures) >= 1, "unresolved attribution evidence recorded")
    # an attribution that matches no comparison is an orphan refusal
    spec3 = json.loads(json.dumps(spec))
    spec3["attributions"].append({"method_id": "M99", "metric_id": "MISSING",
                                  "cause": "data", "explanation": "x",
                                  "evidence": [{"path": "m.py", "excerpt": "0.5"}]})
    substantive3, _f, _a = numerics.build_substantive(
        spec3, runs, root, case, numerics.inventory_input(root))
    check(any(r["kind"] == "attribution_orphan" for r in substantive3["refusals"]),
          "orphan attribution is refused, not silently kept")


def test_no_reference(tmp):
    case = {"case_id": "c"}
    spec = {"case_id": "c",
            "methods": [{"method_id": "M1",
                         "invoke": {"mode": "direct", "module": "m.py", "callable": "solve"},
                         "params": [], "outputs": [{"metric_id": "m1", "path": "/a",
                                                    "reduce": "identity"}]}],
            "metrics": [{"metric_id": "m1", "name": "m1", "claimed_value": None,
                         "claimed_evidence": []}],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = make_case(tmp, "noref", case, spec, {"m.py": "def solve():\n    return {'a': 1.0}\n"})
    run_cli(["run", "--input", root, "--spec", root + "/spec.json",
                     "--work", root + "/work", "--output", root + "/out"])
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    substantive, _f, _a = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    eq(substantive["comparisons"][0]["verdict"], "no_reference", "no claimed value")


def test_timeout(tmp):
    case = {"case_id": "c"}
    spec = {"case_id": "c",
            "methods": [{"method_id": "M1",
                         "invoke": {"mode": "direct", "module": "m.py", "callable": "solve",
                                    "timeout_seconds": 1},
                         "params": [], "outputs": [{"metric_id": "m1", "path": "/a",
                                                    "reduce": "identity"}]}],
            "metrics": [{"metric_id": "m1", "name": "m1", "claimed_value": 1.0,
                         "claimed_evidence": [{"path": "m.py", "excerpt": "a"}],
                         "tolerance": {"kind": "absolute", "value": 0.1,
                                       "evidence": [{"path": "m.py", "excerpt": "a"}]}}],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    code = ("import time\n"
            "def solve():\n    time.sleep(5)\n    return {'a': 1.0}\n")
    root = make_case(tmp, "timeout", case, spec, {"m.py": code})
    proc = run_cli(["run", "--input", root, "--spec", root + "/spec.json",
                     "--work", root + "/work", "--output", root + "/out"])
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    eq(runs["M1"]["status"], "timeout", "slow candidate times out as data")
    eq(proc.returncode, 0,
       "run exits 0 when no candidate succeeds; failure is reported as data")
    substantive, _f, _a = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    eq(substantive["comparisons"][0]["verdict"], "not_run", "timeout gives not_run")


# ---------------------------------------------------------------------------
# 4. End-to-end on the bundled synthetic example
# ---------------------------------------------------------------------------

def test_example_e2e(tmp):
    example = os.path.join(PKG, "examples", "synthetic-numerics")
    work = os.path.join(tmp, "ex_work")
    out = os.path.join(tmp, "ex_out")
    p = run_cli(["inspect", "--input", example, "--out", os.path.join(work, "inspect.json")])
    eq(p.returncode, 0, "example inspect exit 0")
    p = run_cli(["prepare", "--input", example, "--work", work, "--output", out])
    eq(p.returncode, 0, "example prepare exit 0")
    shutil.copy(os.path.join(example, "spec.json"), os.path.join(work, "spec.json"))
    p = run_cli(["run", "--input", example, "--work", work, "--output", out])
    eq(p.returncode, 0, "example run exit 0")
    p = run_cli(["finalize", "--input", example, "--work", work, "--output", out])
    eq(p.returncode, 0, "example finalize exit 0")
    p = run_cli(["validate", "--input", example, "--work", work, "--output", out])
    eq(p.returncode, 0, "example validate exit 0")
    result = json.load(open(os.path.join(out, "result.json")))
    eq(result["case_id"], "case-synthetic-numerics-001", "example case_id preserved")
    contract = json.load(open(os.path.join(example, "case.json")))["output_contract"]
    for field in contract["required"]:
        check(field in result and result[field] not in (None, "", [], {}),
              "example contract required field %r populated" % field)
    extra = set(result) - set(contract["properties"]) - {"case_id"}
    eq(extra, set(), "additionalProperties=false respected")
    verdicts = {(c["method_id"], c["metric_id"]): c["verdict"]
                for c in result["comparisons"]}
    eq(verdicts[("M01", "MET01")], "within_tolerance", "example RK4 within tolerance")
    eq(verdicts[("M02", "MET01")], "explained_deviation", "example Heun explained")
    eq(verdicts[("M01", "MET02")], "unexplained_deviation", "example runtime unexplained")
    eq(verdicts[("M01", "MET03")], "within_tolerance", "example step count within")
    eq(len(result["deviations"]["explained"]), 1, "example explained count")
    eq(len(result["deviations"]["unexplained"]), 2, "example unexplained count")
    check(any(r["kind"] == "material_missing" for r in result["refusals"]),
          "example missing material recorded")
    check(any(r["kind"] == "environment_mismatch" for r in result["refusals"]),
          "example environment mismatch recorded")
    text = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    check("NaN" not in text and "Infinity" not in text, "example result has no NaN/Infinity")
    # deterministic re-finalize
    p = run_cli(["finalize", "--input", example, "--work", work, "--output", out])
    again = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    eq(again, text, "example finalize is deterministic")


# ---------------------------------------------------------------------------
# 5. Contract adaptation edge cases
# ---------------------------------------------------------------------------

def test_contract_adaptation(tmp):
    case = {"case_id": "c9",
            "output_contract": {
                "type": "object", "additionalProperties": False,
                "required": ["case_id", "status", "nested"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string"},
                    "nested": {"type": "object", "required": ["left"],
                               "properties": {"left": {"type": "string"},
                                              "right": {"type": "number"}}},
                }}}
    spec = {"case_id": "c9", "methods": [], "metrics": [],
            "materials_checklist": [], "environment_claims": [], "attributions": [],
            "policy": {}}
    root = make_case(tmp, "con", case, spec, {})
    runs = {}
    substantive, _f, _a = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    eq(substantive["status"]["state"], "refused", "empty pipeline refuses")
    result, mapping = numerics.build_result(substantive, case["output_contract"], "/output_contract")
    eq(result["case_id"], "c9", "adaptation case_id")
    check(set(result) <= {"case_id", "status", "nested"},
          "adaptation emits only declared fields")
    eq(result["status"], "refused",
       "an unmapped required field no longer rewrites the produced status")
    check(any("could not be mapped" in g for g in
              substantive["uncertainty"]["completeness"]["gaps"]),
          "the unmapped contract field is kept as a recorded gap")
    check("_unmapped_required" in mapping, "unmapped nested required recorded")
    check(any("nested/left" in m for m in mapping["_unmapped_required"]),
          "nested required path reported")
    # default shape when no contract
    result2, mapping2 = numerics.build_result(substantive, None, None)
    check("_default" in mapping2, "default shape used without contract")
    check("comparisons" in result2, "default shape has comparisons")


# ---------------------------------------------------------------------------
# 6. Failure policy
# ---------------------------------------------------------------------------

def test_failures(tmp):
    # malformed case.json: inspect exits 2, finalize still writes a partial result
    root = os.path.join(tmp, "malformed")
    write(os.path.join(root, "case.json"), "{not valid json")
    p = run_cli(["inspect", "--input", root, "--out", os.path.join(root, "i.json")])
    eq(p.returncode, 2, "malformed case exits 2")
    p = run_cli(["finalize", "--input", root, "--work", root + "/work",
                 "--output", root + "/out"])
    eq(p.returncode, 2, "finalize without spec exits 2")
    result = json.load(open(os.path.join(root, "out", "result.json")))
    check(result.get("status") == "partial", "malformed case leaves partial result")
    # missing case.json entirely
    root2 = os.path.join(tmp, "nocase")
    os.makedirs(root2, exist_ok=True)
    p = run_cli(["inspect", "--input", root2, "--out", os.path.join(root2, "i.json")])
    eq(p.returncode, 0, "missing case.json is tolerated by inspect")
    # no methods -> refused
    root3 = make_case(tmp, "nomethods",
                      {"case_id": "z"},
                      {"case_id": "z", "methods": [], "metrics": [],
                       "materials_checklist": [], "environment_claims": [],
                       "attributions": [], "policy": {}}, {})
    p = run_cli(["run", "--input", root3, "--spec", root3 + "/spec.json",
                     "--work", root3 + "/work", "--output", root3 + "/out"])
    eq(p.returncode, 0, "run with no methods is a no-op")
    p = run_cli(["finalize", "--input", root3, "--spec", root3 + "/spec.json",
                 "--work", root3 + "/work", "--output", root3 + "/out"])
    result = json.load(open(os.path.join(root3, "out", "result.json")))
    eq(result["status"], "refused", "no comparable metric refuses")
    # validate reports an invalid artefact in-band and still exits 0
    root4 = make_case(tmp, "badevidence", {"case_id": "v", "tolerances": {}},
                      {"case_id": "v",
                       "methods": [{"method_id": "M1",
                                    "invoke": {"mode": "direct", "module": "m.py",
                                               "callable": "solve"},
                                    "params": [{"name": "N", "value": 1,
                                                "source_kind": "paper",
                                                "evidence": [{"path": "m.py",
                                                              "excerpt": "not in file"}]}],
                                    "outputs": [{"metric_id": "m", "path": "/a",
                                                 "reduce": "identity"}]}],
                       "metrics": [{"metric_id": "m", "name": "m", "claimed_value": 1.0,
                                    "claimed_evidence": [{"path": "m.py", "excerpt": "a"}],
                                    "tolerance": {"kind": "absolute", "value": 0.1,
                                                  "evidence": [{"path": "m.py", "excerpt": "a"}]}}],
                       "materials_checklist": [], "environment_claims": [],
                       "attributions": [], "policy": {}}, {"m.py": HEALTHY})
    run_cli(["run", "--input", root4, "--spec", root4 + "/spec.json",
             "--work", root4 + "/work", "--output", root4 + "/out"])
    run_cli(["finalize", "--input", root4, "--spec", root4 + "/spec.json",
             "--work", root4 + "/work", "--output", root4 + "/out"])
    p = run_cli(["validate", "--input", root4, "--spec", root4 + "/spec.json",
                 "--work", root4 + "/work", "--output", root4 + "/out",
                 "--out", root4 + "/work/validate.json"])
    eq(p.returncode, 0, "validate exits 0 and reports validity in-band")
    report = json.load(open(os.path.join(root4, "work", "validate.json")))
    check(report["valid"] is False and report["evidence_failures"],
          "an unresolved evidence pointer makes the report invalid, not a crash")


def test_spec_validation(tmp):
    spec = {"methods": [{"method_id": "M1", "invoke": {}, "params": [
        {"name": "x", "value": 1, "source_kind": "bogus"}]}],
        "metrics": [{"metric_id": "m1"}],
        "attributions": [{"cause": "made_up", "method_id": "M1", "metric_id": "m1"}]}
    errors, warnings = numerics.validate_spec(spec, tmp, {})
    check(any("invoke.module" in e for e in errors), "spec validation flags missing module")
    check(any("bogus" in w for w in warnings), "spec validation warns on bad source_kind")
    check(any("made_up" in w for w in warnings), "spec validation warns on bad cause")
    errors, warnings = numerics.validate_spec({"methods": []}, tmp, {})
    check(any("non-empty" in e for e in errors), "spec validation requires methods")


def test_material_discovery(tmp):
    root = os.path.join(tmp, "disc")
    write(os.path.join(root, "methods", "a.py"),
          '"""Doc."""\nimport math\n\ndef solve(N=1):\n    return N\n\nclass Helper:\n    pass\n')
    write(os.path.join(root, "paper.md"), "# Title\n")
    materials = numerics.inventory_input(root)
    modules = numerics.discover_python_modules(materials)
    eq(len(modules), 1, "one python module discovered")
    eq(modules[0]["functions"][0]["name"], "solve", "function discovered")
    eq(modules[0]["classes"], ["Helper"], "class discovered")
    check("math" in modules[0]["imports"], "import discovered")
    eq(modules[0]["docstring"], "Doc.", "docstring discovered")


def test_edge_cases(tmp):
    # adapter mode can import a supplied module from the input dir
    root = os.path.join(tmp, "adapter")
    write(os.path.join(root, "materials", "wrapped.py"),
          "def raw(x):\n    return {'errs': [abs(v - 1.0) for v in x]}\n")
    write_json(os.path.join(root, "materials", "x.json"), [3, 1, 1])
    write(os.path.join(root, "work", "adapter.py"),
          "from wrapped import raw\n\ndef run(params=None, data=None):\n    return raw(data)\n")
    write_json(os.path.join(root, "case.json"), {"case_id": "edge"})
    write_json(os.path.join(root, "work", "spec.json"), {
        "case_id": "edge",
        "methods": [{"method_id": "M1",
                     "invoke": {"mode": "adapter", "module": "adapter.py",
                                "callable": "run",
                                "inputs": [{"name": "data",
                                            "path": "materials/x.json",
                                            "loader": "json"}]},
                     "params": [],
                     "outputs": [{"metric_id": "ME1", "path": "/errs",
                                  "reduce": "max"}]}],
        "metrics": [{"metric_id": "ME1", "name": "maxerr", "claimed_value": 2.0,
                     "claimed_evidence": [{"path": "materials/x.json", "excerpt": "3"}],
                     "tolerance": {"kind": "absolute", "value": 0.0,
                                   "evidence": [{"path": "materials/x.json", "excerpt": "3"}]}}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}})
    proc = run_cli(["run", "--input", root, "--work", root + "/work",
                    "--output", root + "/out"])
    eq(proc.returncode, 0, "adapter mode runs when it can import supplied code")
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    eq(runs["M1"]["metrics"]["ME1"], 2.0, "adapter metric measured")

    # no runs.json -> every comparison is not_run, state refused
    root2 = os.path.join(tmp, "noruns")
    write_json(os.path.join(root2, "case.json"), {"case_id": "nr"})
    write_json(os.path.join(root2, "work", "spec.json"), {
        "case_id": "nr",
        "methods": [{"method_id": "M1",
                     "invoke": {"mode": "direct", "module": "m.py", "callable": "solve"},
                     "params": [],
                     "outputs": [{"metric_id": "ME1", "path": "/a", "reduce": "identity"}]}],
        "metrics": [{"metric_id": "ME1", "name": "a", "claimed_value": 1.0,
                     "claimed_evidence": [{"path": "m.py", "excerpt": "a"}],
                     "tolerance": {"kind": "absolute", "value": 0.1,
                                   "evidence": [{"path": "m.py", "excerpt": "a"}]}}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {}})
    write(os.path.join(root2, "m.py"), "def solve():\n    return {'a': 1.0}\n")
    run_cli(["finalize", "--input", root2, "--work", root2 + "/work",
             "--output", root2 + "/out"])
    result = json.load(open(os.path.join(root2, "out", "result.json")))
    eq(result["comparisons"][0]["verdict"], "not_run", "no runs.json yields not_run")
    eq(result["status"], "complete",
       "a declared but unrun comparison is still a produced answer")

    # binary material -> locator_only, never a false exact match
    root3 = os.path.join(tmp, "binary")
    os.makedirs(os.path.join(root3, "materials"), exist_ok=True)
    with open(os.path.join(root3, "materials", "p.pdf"), "wb") as handle:
        handle.write(b"%PDF-1.4\n" + b"\x00\x01\x02\x03" * 50)
    verdict = numerics.resolve_evidence(root3, {}, {
        "path": "materials/p.pdf", "locator": "p3", "excerpt": "anything"})
    eq(verdict["level"], "locator_only", "binary material is locator_only")
    check(verdict["verified"], "binary material is retained, not rejected")
    modules = numerics.discover_python_modules(numerics.inventory_input(root3))
    eq(modules, [], "binary material is not parsed as python")

    # module path escaping the input/work dirs is refused
    root4 = os.path.join(tmp, "escape")
    write(os.path.join(root4, "case.json"), "{\"case_id\": \"esc\"}\n")
    write(os.path.join(tmp, "outside.py"), "def solve():\n    return {'a': 1.0}\n")
    write_json(os.path.join(root4, "work", "spec.json"), {
        "case_id": "esc",
        "methods": [{"method_id": "M1",
                     "invoke": {"mode": "direct", "module": "../outside.py",
                                "callable": "solve"},
                     "params": [],
                     "outputs": [{"metric_id": "ME1", "path": "/a", "reduce": "identity"}]}],
        "metrics": [], "materials_checklist": [], "environment_claims": [],
        "attributions": [], "policy": {}})
    run_cli(["run", "--input", root4, "--work", root4 + "/work", "--output", root4 + "/out"])
    runs = json.load(open(os.path.join(root4, "work", "runs.json")))
    eq(runs["M1"]["status"], "missing_module", "module path escaping input is refused")

    # unknown tolerance kind is warned about, not silently mis-applied
    errors, warnings = numerics.validate_spec({
        "methods": [{"method_id": "M",
                     "invoke": {"mode": "direct", "module": "m.py", "callable": "f"},
                     "params": [], "outputs": []}],
        "metrics": [{"metric_id": "X",
                     "tolerance": {"kind": "percent", "value": 5}}]}, tmp, {})
    check(any("percent" in w for w in warnings), "unknown tolerance kind is warned")


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def test_rigor_extensions(tmp):
    # tolerance margin and the deterministic sensitivity study
    tol = {"kind": "relative", "value": 0.01}
    comp = {"method_id": "M1", "metric_id": "m", "verdict": "within_tolerance",
            "tolerance": tol, "measured_value": 1.005, "claimed_value": 1.0,
            "deviation_absolute": 0.005, "deviation_relative": 0.005,
            "tolerance_margin": 2.0}
    row = numerics.tolerance_sensitivity({"policy": {}}, comp)
    check(row["graded"], "sensitivity row is graded")
    check(abs(row["tolerance_margin"] - 2.0) < 1e-12, "tolerance margin is limit/dev")
    at_one = [x for x in row["verdict_by_factor"] if x["factor"] == 1.0]
    check(at_one and at_one[0]["within"] is True, "factor 1.0 reproduces the pass")
    check(row["first_passing_factor"] == 0.5, "first passing factor is 0.5")
    check(numerics.tolerance_margin(0.0, 0.0, {"kind": "absolute", "value": 0}) is None,
          "margin is undefined for a zero deviation with a zero limit")
    check(numerics.tolerance_margin(0.001, 0.001, tol) == 10.0,
          "margin is 10 when the deviation is a tenth of tolerance")
    # an out-of-tolerance comparison is not 'within' at factor 1.0
    comp2 = dict(comp, verdict="unexplained_deviation", measured_value=1.05,
                 deviation_absolute=0.05, deviation_relative=0.05,
                 tolerance_margin=0.2)
    row2 = numerics.tolerance_sensitivity({"policy": {}}, comp2)
    at_one2 = [x for x in row2["verdict_by_factor"] if x["factor"] == 1.0]
    check(at_one2 and at_one2[0]["within"] is False, "factor 1.0 reproduces a failure")
    check(row2["sensitivity"] == "out_of_tolerance", "out-of-tolerance label")

    # cross-method checks
    spec = {"metrics": [{"metric_id": "m", "tolerance": tol}],
            "cross_checks": [
                {"check_id": "X1", "metric_id": "m", "method_id_a": "M1",
                 "method_id_b": "M2", "tolerance": tol},
                {"check_id": "X2", "metric_id": "m", "method_id_a": "M1",
                 "method_id_b": "M3", "tolerance": tol}]}
    comps = [{"method_id": "M1", "metric_id": "m", "measured_value": 1.0},
             {"method_id": "M2", "metric_id": "m", "measured_value": 1.0001},
             {"method_id": "M3", "metric_id": "m", "measured_value": 2.0}]
    cross = numerics.cross_method_checks(spec, comps)
    eq(cross[0]["verdict"], "within_tolerance", "cross-check agrees")
    eq(cross[1]["verdict"], "method_deviation", "cross-check disagrees")
    cross2 = numerics.cross_method_checks(
        {"metrics": [], "cross_checks": [{"check_id": "X", "metric_id": "m",
                                            "method_id_a": "M1", "method_id_b": "M9"}]},
        comps)
    eq(cross2[0]["verdict"], "not_computable", "cross-check without both values")

    # log-log slope and convergence
    check(abs(numerics._loglog_slope([1, 2, 4, 8], [1, 0.25, 0.0625, 0.015625])
              + 2.0) < 1e-12, "log-log slope recovers an exact power law")
    check(numerics._loglog_slope([1], [1]) is None, "log-log slope needs two points")
    runs = {"M1": {"status": "ok", "sweeps": {"SW": {
        "sweep_id": "SW", "param": "N", "metric_id": "m", "reference": 0.0,
        "points": [{"value": 10, "measured": (0.1 ** 4), "error": 0.1 ** 4},
                   {"value": 20, "measured": (0.05 ** 4), "error": 0.05 ** 4},
                   {"value": 40, "measured": (0.025 ** 4), "error": 0.025 ** 4}],
        "truncated": False, "max_points": 12}}}}
    conv = numerics.convergence_studies(
        {"methods": [{"method_id": "M1", "sweeps": [
            {"sweep_id": "SW", "param": "N", "metric_id": "m", "expected_order": 4}]}]},
        runs)
    eq(conv[0]["order_match"], True, "convergence matches a fourth-order sweep")
    eq(conv[0]["matched_convention"], "inverse_param", "inverse-param convention used")
    conv_bad = numerics.convergence_studies(
        {"methods": [{"method_id": "M1", "sweeps": [
            {"sweep_id": "SW", "param": "N", "metric_id": "m", "expected_order": 2}]}]},
        runs)
    eq(conv_bad[0]["order_match"], False, "convergence rejects a wrong declared order")

    # replay record
    replay = numerics.build_replay(
        {"methods": [{"method_id": "M1", "invoke": {"module": "m.py", "callable": "solve",
                                                       "seed": 0}},
                      {"method_id": "M2", "invoke": {"module": "m2.py", "callable": "solve"}}],
         "policy": {"determinism_repeats": 2}},
        {"M1": {"module_sha256": "abc", "status": "ok", "repeats": 2,
                 "timeout_seconds": 30}},
        [{"path": "paper.md", "sha256": "def", "format": "text"}], tmp, None)
    eq(replay["engine_version"], numerics.VERSION, "replay records the engine version")
    check(len(replay["commands"]) >= 6, "replay records the exact commands")
    check(replay["methods"][0]["module_sha256"] == "abc", "replay ties modules to hashes")
    check(replay["determinism_repeats"] == 2, "replay records determinism repeats")

    # spec validation covers the new sections
    _e, warnings = numerics.validate_spec({
        "methods": [{"method_id": "M1", "invoke": {"module": "m.py"},
                     "params": [], "outputs": [],
                     "sweeps": [{"sweep_id": "SW", "param": "N", "values": []}]}],
        "metrics": [], "cross_checks": [
            {"check_id": "X", "metric_id": "nope", "method_id_a": "M9"}],
        "policy": {"tolerance_factors": ["bad"]}}, tmp, {})
    check(any("non-empty list" in w for w in warnings), "empty sweep grid warned")
    check(any("is not declared" in w for w in warnings), "unknown cross-check target warned")
    check(any("tolerance_factors" in w for w in warnings), "bad factor grid warned")

    # the sweep-run budget bounds total extra executions across all sweeps
    write(os.path.join(tmp, "sw.py"), "def solve(N=10):\n    return {'e': 1.0/N}\n")
    spec_budget = {
        "case_id": "b",
        "methods": [{"method_id": "M1",
                     "invoke": {"mode": "direct", "module": "sw.py",
                                "callable": "solve", "timeout_seconds": 20},
                     "params": [],
                     "outputs": [{"metric_id": "m", "path": "/e",
                                  "reduce": "identity"}],
                     "sweeps": [{"sweep_id": "A", "param": "N",
                                  "values": [10, 20], "metric_id": "m",
                                  "reference": 0.0},
                                 {"sweep_id": "B", "param": "N",
                                  "values": [40, 80], "metric_id": "m",
                                  "reference": 0.0}]}],
        "metrics": [{"metric_id": "m", "claimed_value": None}],
        "materials_checklist": [], "environment_claims": [], "attributions": [],
        "policy": {"max_sweep_runs": 2}}
    runs_b = numerics.run_methods(spec_budget, tmp, os.path.join(tmp, "bw"),
                                  os.path.join(tmp, "bo"))
    sweeps = runs_b["M1"]["sweeps"]
    check(sweeps["B"]["budget_exhausted"] is True,
          "the sweep-run budget stops further extra runs")
    check(sum(1 for s in sweeps.values() for p in s["points"]
              if p["run_status"] == "ok") == 2,
          "exactly the budgeted sweep runs executed")

    # a non-numeric tolerance must fail closed, never crash or grade
    spec_bad_tol = {"methods": [{"method_id": "M", "invoke": {"module": "m.py"},
                                "params": [], "outputs": []}],
                    "metrics": [{"metric_id": "x",
                                 "tolerance": {"kind": "relative", "value": "abc"}}]}
    _e, w = numerics.validate_spec(spec_bad_tol, tmp, {})
    check(any("not numeric" in x for x in w), "non-numeric tolerance value warned")
    check(numerics._within(0.1, 0.1, 1.0, {"kind": "relative", "value": "abc"})[0]
          is None, "non-numeric tolerance does not crash _within")
    metric_bad = {"metric_id": "x", "name": "x", "claimed_value": 1.0,
                  "tolerance": {"kind": "relative", "value": "abc"}}
    cmp_bad = numerics.compare_one("M", {"method_id": "M"}, metric_bad, 1.0,
                                   {"status": "ok", "metrics": {"x": 1.0}})
    out_bad = numerics.finalize_comparison({"metrics": [], "methods": [], "policy": {}},
                                           cmp_bad)
    eq(out_bad["verdict"], "no_tolerance_declared",
       "non-numeric tolerance is no_tolerance_declared")


def test_attempt3_extensions(tmp):
    import copy

    # --- contract-variant coverage ----------------------------------------
    sub = {"case_id": "c", "status": {"state": "partial", "reasons": []},
           "methods": [], "parameters": [], "comparisons": [], "deviations": {},
           "tolerance_sensitivity": [], "cross_checks": [], "convergence": [],
           "replay": {}, "change_records": [], "environment": {},
           "environment_findings": [], "materials_checklist": [], "refusals": [],
           "evidence_matrix": [], "uncertainty": {}, "sources": [], "warnings": []}

    result, _m = numerics.build_result(
        copy.deepcopy(sub),
        {"fields": ["case_id", "status", "summary"],
         "required": ["case_id", "status", "summary"]}, "/output_contract")
    eq(set(result), {"case_id", "status", "summary"},
       "fields-as-a-list contract emits its declared names")

    result, _m = numerics.build_result(
        copy.deepcopy(sub),
        {"type": "object", "additionalProperties": False,
         "required": ["case_id", "status", "summary"]}, "/output_contract")
    eq(set(result), {"case_id", "status", "summary"},
       "required-only schema synthesises its fields")

    contract = {"$ref": "#/$defs/Out",
                "$defs": {"Out": {"additionalProperties": False,
                                    "required": ["case_id", "status"],
                                    "properties": {"case_id": {"type": "string"},
                                                   "status": {"type": "string"}}}}}
    result, _m = numerics.build_result(copy.deepcopy(sub), contract, "/output_contract")
    eq(set(result), {"case_id", "status"}, "$ref/$defs contract is unwrapped")

    for contract in (["case_id", "status"],
                     [{"name": "case_id"}, {"name": "status"}]):
        result, _m = numerics.build_result(copy.deepcopy(sub), contract, "/output_contract")
        check(result.get("case_id") == "c" and "status" in result,
              "list contract emits its named fields: %r" % (contract,))

    found, _ptr = numerics.find_contract({"output_contract": ["case_id", "status"]})
    check(isinstance(found, dict)
          and numerics.contract_required(found) == ["case_id", "status"],
          "find_contract normalises a bare-list contract")
    try:
        numerics.build_result(copy.deepcopy(sub), "not-a-schema", "/x")
        raised = False
    except Exception:  # noqa: BLE001
        raised = True
    check(not raised, "build_result never raises on a non-schema contract")

    # --- attribution matching breadth --------------------------------------
    case = {"case_id": "att"}
    spec = {"case_id": "att",
            "methods": [{"method_id": "M1",
                         "invoke": {"mode": "direct", "module": "m.py",
                                    "callable": "solve"},
                         "params": [],
                         "outputs": [{"metric_id": "m1", "path": "/a",
                                      "reduce": "identity"}]}],
            "metrics": [{"metric_id": "m1", "name": "m1", "claimed_value": 1.0,
                         "claimed_evidence": [{"path": "m.py", "excerpt": "0.5"}],
                         "tolerance": {"kind": "relative", "value": 0.001,
                                       "evidence": [{"path": "m.py", "excerpt": "0.5"}]}}],
            "attributions": [{"metric_id": "m1", "cause": "implementation",
                              "explanation": "half",
                              "evidence": [{"path": "m.py",
                                            "excerpt": "return {'a': 0.5"}]}],
            "materials_checklist": [], "environment_claims": [], "policy": {}}
    root = make_case(tmp, "att_wide", case, spec,
                     {"m.py": "def solve():\n    return {'a': 0.5}\n"})
    run_cli(["run", "--input", root, "--spec", root + "/spec.json",
             "--work", root + "/work", "--output", root + "/out"])
    runs = json.load(open(os.path.join(root, "work", "runs.json")))
    substantive, _f, _a = numerics.build_substantive(
        spec, runs, root, case, numerics.inventory_input(root))
    eq(substantive["comparisons"][0]["verdict"], "explained_deviation",
       "a metric-wide attribution explains the deviation")
    check(not any(r["kind"] == "attribution_orphan" for r in substantive["refusals"]),
          "a metric-wide attribution is not misfiled as an orphan")
    spec2 = json.loads(json.dumps(spec))
    spec2["attributions"][0] = {"method_id": "M1", "cause": "implementation",
                                "explanation": "half",
                                "evidence": [{"path": "m.py",
                                              "excerpt": "return {'a': 0.5"}]}
    substantive2, _f, _a = numerics.build_substantive(
        spec2, runs, root, case, numerics.inventory_input(root))
    eq(substantive2["comparisons"][0]["verdict"], "explained_deviation",
       "a method-wide attribution explains its metrics")

    # --- convergence trend --------------------------------------------------
    runs_div = {"M1": {"status": "ok", "sweeps": {"SW": {
        "sweep_id": "SW", "param": "N", "metric_id": "m", "reference": 0.0,
        "points": [{"value": 10, "measured": 0.1, "error": 0.1},
                   {"value": 20, "measured": 1.0, "error": 1.0},
                   {"value": 40, "measured": 10.0, "error": 10.0}],
        "truncated": False, "max_points": 12}}}}
    conv = numerics.convergence_studies({"methods": [{"method_id": "M1", "sweeps": [
        {"sweep_id": "SW", "param": "N", "metric_id": "m", "expected_order": 4}]}]},
        runs_div)
    eq(conv[0]["order_match"], False, "a diverging sweep is not an order-p match")
    runs_zero = {"M1": {"status": "ok", "sweeps": {"SW": {
        "sweep_id": "SW", "param": "N", "metric_id": "m", "reference": 0.0,
        "points": [{"value": 10, "measured": 0.0, "error": 0.0},
                   {"value": 20, "measured": 0.0, "error": 0.0}],
        "truncated": False, "max_points": 12}}}}
    conv_zero = numerics.convergence_studies({"methods": [{"method_id": "M1", "sweeps": [
        {"sweep_id": "SW", "param": "N", "metric_id": "m", "expected_order": 4}]}]},
        runs_zero)
    check(conv_zero[0]["order_match"] is None,
          "an exact-zero sweep has no observable order and is not a mismatch")
    eq(numerics._convergence_trend([1, 2, 4], [1.0, 0.25, 0.0625]), "decaying",
       "decaying trend detected")
    eq(numerics._convergence_trend([1, 2, 4], [0.1, 1.0, 10.0]), "diverging",
       "diverging trend detected")
    eq(numerics._convergence_trend([1, 2], [0.0, 0.0]), "exact", "exact trend detected")

    # --- change records -----------------------------------------------------
    result2, _m = numerics.build_result(copy.deepcopy(sub), None, None)
    check("change_records" in result2, "the default shape carries change_records")
    spec_cr = {"methods": [], "metrics": [], "materials_checklist": [],
               "environment_claims": [], "attributions": [], "policy": {},
               "change_records": ["initial scaffold"]}
    substantive3, _f, _a = numerics.build_substantive(
        spec_cr, {}, tmp, {"case_id": "cr"}, [])
    records = substantive3["change_records"]
    check(records and records[0]["action"] == "declared"
          and records[0]["detail"] == "initial scaffold",
          "declared change records are preserved first")
    check(any(r["action"] == "validated" for r in records),
          "change records close with a validation step")
    value, _note = numerics.map_field("change_records", {"change_records": records},
                                      {"type": "array"})
    eq(value, records, "the change-records contract synonym maps")


# ---------------------------------------------------------------------------
# 16. Page-anchored material reading and declared material provenance
# ---------------------------------------------------------------------------

def _write_minimal_pdf(path, pages):
    """Write a small valid PDF (FlateDecode content streams) at test time."""
    import zlib

    def esc(text):
        out = []
        for ch in text:
            if ch in "()\\":
                out.append("\\" + ch)
            elif 32 <= ord(ch) < 127:
                out.append(ch)
            else:
                out.append(" ")
        return "".join(out)

    objects, streams = {}, {}
    n_pages = len(pages)
    page_ids = [3 + 2 * i for i in range(n_pages)]
    content_ids = [4 + 2 * i for i in range(n_pages)]
    font_id = 3 + 2 * n_pages
    kids = " ".join("%d 0 R" % i for i in page_ids)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = ("<< /Type /Pages /Kids [%s] /Count %d >>"
                  % (kids, n_pages)).encode("ascii")
    for i, pid in enumerate(page_ids):
        objects[pid] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                        % (font_id, content_ids[i])).encode("ascii")
    objects[font_id] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                        b"/Encoding /WinAnsiEncoding >>")
    for i, cid in enumerate(content_ids):
        body = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line in pages[i]:
            body.append("(%s) Tj" % esc(line))
            body.append("0 -14 Td")
        body.append("ET")
        raw = ("\n".join(body) + "\n").encode("ascii")
        packed = zlib.compress(raw, 9)
        streams[cid] = packed
        objects[cid] = ("<< /Length %d /Filter /FlateDecode >>\nstream\n"
                        % len(packed)).encode("ascii")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in sorted(objects):
        offsets[num] = len(out)
        out += ("%d 0 obj\n" % num).encode("ascii") + objects[num]
        if num in streams:
            out += streams[num] + b"\nendstream"
        out += b"\nendobj\n"
    xref_at = len(out)
    count = max(objects) + 1
    out += ("xref\n0 %d\n" % count).encode("ascii") + b"0000000000 65535 f \n"
    for num in range(1, count):
        if num in offsets:
            out += ("%010d 00000 n \n" % offsets[num]).encode("ascii")
        else:
            out += b"0000000000 65535 f \n"
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (count, xref_at)).encode("ascii")
    write(path, "")
    with open(path, "wb") as handle:
        handle.write(bytes(out))


def test_material_reading_and_provenance(tmp):
    root = os.path.join(tmp, "reading")
    os.makedirs(os.path.join(root, "materials"), exist_ok=True)
    pdf = os.path.join(root, "materials", "paper.pdf")
    page1 = "The step count is N = 1000 and y0 = 0.5."
    page1b = "The final value is y(5) = 0.9428256."
    _write_minimal_pdf(pdf, [[page1, page1b],
                             ["Candidate code is released v1.2.0 under the MIT licence."]])
    write(os.path.join(root, "m.py"),
          "def solve(N=1000):\n    return {'final': 0.9428256186, 'steps': N}\n")
    write(os.path.join(root, "notes.txt"), "The step count is N = 1000.\n")
    case = {
        "case_id": "c-reading",
        "dependencies": [{"name": "python", "constraint": ">=3.9", "kind": "runtime"}],
        "materials": [
            {"name": "materials/paper.pdf", "status": "located", "version": "v1.2.0",
             "license": "MIT", "url": "https://example.org/repo"},
            {"name": "materials/reference_dataset.csv", "status": "missing",
             "requires_application": True},
        ],
    }
    write_json(os.path.join(root, "case.json"), case)
    spec = {
        "case_id": "c-reading",
        "methods": [{
            "method_id": "M01",
            "invoke": {"mode": "direct", "module": "m.py", "callable": "solve"},
            "params": [{"name": "N", "value": 1000, "source_kind": "paper",
                        "evidence": [{"path": "materials/paper.pdf", "locator": "page 1",
                                      "excerpt": page1}]}],
            "outputs": [{"metric_id": "MET01", "path": "/final", "reduce": "identity"},
                        {"metric_id": "MET02", "path": "/steps", "reduce": "identity"}],
        }],
        "metrics": [{
            "metric_id": "MET01", "name": "final_value", "claimed_value": 0.9428256,
            "claimed_evidence": [{"path": "materials/paper.pdf", "locator": "page 1",
                                  "excerpt": page1b}],
            "tolerance": {"kind": "relative", "value": 1e-6,
                          "evidence": [{"pointer": "/metrics/0", "excerpt": "final_value"}]},
        }],
        "materials_checklist": [
            {"item": "materials/paper.pdf", "kind": "document", "status": "located",
             "evidence": [{"path": "materials/paper.pdf", "locator": "page 1",
                           "excerpt": page1}]},
            {"item": "materials/reference_dataset.csv", "kind": "data",
             "status": "missing",
             "evidence": [{"path": "notes.txt", "excerpt": "The step count is N = 1000."}]},
        ],
        "environment_claims": [], "attributions": [],
        "policy": {"timeout_seconds": 30},
    }
    write_json(os.path.join(root, "spec.json"), spec)

    pages, meta = numerics.read_pdf_pages(pdf)
    eq(len(pages), 2, "pdf reader finds both pages")
    check(page1 in pages[0], "pdf reader extracts a literal string with parentheses")
    eq(meta.get("extractor"), "pdf_text", "pdf reader reports its extractor")

    exact = numerics.resolve_evidence(root, case, {
        "path": "materials/paper.pdf", "locator": "page 1", "excerpt": page1b})
    eq(exact["level"], "exact", "pdf evidence resolves on the real page")
    eq(exact["page"], 1, "pdf evidence records the page number")
    eq(exact["pages"], 2, "pdf evidence records the page count")
    second = numerics.resolve_evidence(root, case, {
        "path": "materials/paper.pdf", "locator": "page 2",
        "excerpt": "released v1.2.0 under the MIT licence"})
    eq(second["page"], 2, "pdf evidence finds the excerpt on the second page")
    missed = numerics.resolve_evidence(root, case, {
        "path": "materials/paper.pdf", "excerpt": "this sentence is not in the pdf"})
    eq(missed["verified"], True, "an unread pdf excerpt stays a retained locator")
    eq(missed["exact"], False, "an unread pdf excerpt is not called verified text")
    plain = numerics.resolve_evidence(root, case, {
        "path": "notes.txt", "excerpt": "The step count is N = 1000."})
    eq(plain["level"], "exact", "plain text material still verifies exactly")

    work = os.path.join(tmp, "reading_work")
    out = os.path.join(tmp, "reading_out")
    os.makedirs(work, exist_ok=True)
    shutil.copy(os.path.join(root, "spec.json"), os.path.join(work, "spec.json"))
    p = run_cli(["run", "--input", root, "--work", work, "--output", out])
    eq(p.returncode, 0, "reading fixture run exit 0")
    p = run_cli(["finalize", "--input", root, "--work", work, "--output", out])
    eq(p.returncode, 0, "reading fixture finalize exit 0")
    p = run_cli(["validate", "--input", root, "--work", work, "--output", out])
    eq(p.returncode, 0, "reading fixture validate exit 0")

    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    checklist = {row["item"]: row for row in result["materials_checklist"]}
    eq(checklist["materials/paper.pdf"].get("version"), "v1.2.0",
       "declared material version reaches the checklist")
    eq(checklist["materials/paper.pdf"].get("license"), "MIT",
       "declared material licence reaches the checklist")
    eq(checklist["materials/paper.pdf"].get("url"), "https://example.org/repo",
       "declared material url reaches the checklist")
    eq(checklist["materials/reference_dataset.csv"].get("requires_application"), True,
       "application requirement reaches the checklist")
    sources = {row["path"]: row for row in result["sources"]}
    eq(sources["materials/paper.pdf"].get("pages"), 2,
       "source inventory records the pdf page count")
    eq(sources["materials/paper.pdf"].get("license"), "MIT",
       "source inventory records the declared licence")
    check("pages" not in sources["m.py"], "a non-pdf source gains no page field")
    deps = result["dependencies"]
    eq(len(deps), 1, "only declared dependencies are listed")
    eq(deps[0]["name"], "python", "declared dependency name preserved")
    if sys.version_info[:2] >= (3, 9):
        eq(deps[0]["satisfied"], True, "declared >=3.9 constraint is satisfied")
    provenance = json.load(open(os.path.join(out, "material_provenance.json"),
                               encoding="utf-8"))
    paper = [row for row in provenance if row["path"] == "materials/paper.pdf"][0]
    eq(paper["pages"], 2, "provenance artifact records the page count")
    eq(paper["text_extractable"], True, "provenance artifact records extractability")
    eq(paper["page_heads"][0]["page"], 1, "provenance artifact heads pages in order")
    check(page1 in paper["page_heads"][0]["head"],
          "provenance artifact carries the extracted page head")


def main():
    tmp = tempfile.mkdtemp(prefix="numerics_tests_")
    started = time.time()
    try:
        test_contract()
        test_evidence(tmp)
        test_reducers(tmp)
        test_comparison_logic(tmp)
        test_explained_and_unexplained(tmp)
        test_no_reference(tmp)
        test_timeout(tmp)
        test_example_e2e(tmp)
        test_contract_adaptation(tmp)
        test_failures(tmp)
        test_spec_validation(tmp)
        test_material_discovery(tmp)
        test_edge_cases(tmp)
        test_rigor_extensions(tmp)
        test_attempt3_extensions(tmp)
        test_material_reading_and_provenance(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    elapsed = time.time() - started
    print("checks: %d passed, %d failed (%.1fs)" % (PASS, FAIL, elapsed))
    if FAIL:
        for failure in FAILURES:
            print("  - %s" % failure)
        print("self_test: FAIL")
        return 1
    print("self_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
