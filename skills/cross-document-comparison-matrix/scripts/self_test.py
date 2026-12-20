#!/usr/bin/env python3
"""Full behavioural self-test suite for the comparison Skill (deterministic).

Runs the shipped pipeline on the author-authored synthetic examples and on purpose-built
boundary fixtures, asserting the *published* behaviour of each part:

* common-field matrix: 24 fields x N documents, every value with a paragraph anchor;
* two-level comparability on the six declared axes and the published pooling rule
  (``must_not_pool`` / ``subset_only`` / ``poolable`` - including the "do not pool unlike
  datasets or dyes" case);
* agreement/attribution and the deterministic recomputation checks M01-M12;
* derived severity, coverage and the run-status vocabulary;
* determinism: the same input produces byte-identical ledger + result files;
* boundary behaviour: one document, a missing material, an empty corpus, a misplaced
  quote and a *misattributed* quote (a slice that belongs to another paper), and an
  unknown output-contract field;
* every shipped script is advisory (exit code 0) and defines no refusal switch.

Advisory: prints PASS/FAIL diagnostics and **always exits 0**.

Usage:
  python3 scripts/self_test.py            # human summary
  python3 scripts/self_test.py --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable
POLICY = json.loads((ROOT / "resources" / "comparison-policy.json").read_text(encoding="utf-8"))
EXAMPLES = ROOT / "examples" / "example-case"


class Suite:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.notes: list[str] = []

    def expect(self, condition: bool, label: str, detail: str = "") -> None:
        if condition:
            self.passed += 1
        else:
            self.failed += 1
            self.notes.append(f"FAIL {label}" + (f" :: {detail}" if detail else ""))

    def eq(self, left, right, label: str) -> None:
        self.expect(left == right, label, f"{left!r} != {right!r}")

    def in_(self, needle, haystack, label: str) -> None:
        self.expect(needle in haystack, label, f"{needle!r} not in {haystack!r}")


def run_ledger(workorder: pathlib.Path, base: pathlib.Path, out: pathlib.Path,
               spec: pathlib.Path | None = None) -> tuple[dict, dict, int]:
    result = out / "result.json"
    ledger = out / "comparison.json"
    cmd = [PY, "-B", str(HERE / "comparison_ledger.py"),
           "--workorder", str(workorder), "--base-dir", str(base),
           "--out", str(ledger), "--markdown", str(out / "comparison.md"),
           "--result", str(result)]
    if spec:
        cmd += ["--spec", str(spec)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    payload = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
    ledger_payload = json.loads(ledger.read_text(encoding="utf-8")) if ledger.is_file() else {}
    return payload, ledger_payload, proc.returncode


def write_case(tmp: pathlib.Path, name: str, documents: dict[str, str],
               extra: dict | None = None,
               dimensions: list[str] | None = None) -> pathlib.Path:
    case = tmp / name
    (case / "materials").mkdir(parents=True, exist_ok=True)
    specs = []
    for index, (doc_id, body) in enumerate(documents.items()):
        if body is None:
            specs.append({"source_document_id": doc_id, "path": f"materials/{doc_id}.md",
                          "role": "primary_paper"})
            continue
        (case / "materials" / f"{doc_id}.md").write_text(body, encoding="utf-8")
        specs.append({"source_document_id": doc_id, "path": f"materials/{doc_id}.md",
                      "role": "primary_paper"})
    workorder = {
        "schema": "comparison-workorder/v1",
        "case_id": name,
        "title": "self-test fixture",
        "task": "self-test fixture for the comparison ledger",
        "research_question": "can these be pooled?",
        "documents": specs,
        "comparison_dimensions": dimensions or ["object", "data", "method", "condition",
                                                "metric", "conclusion"],
        "comparison_questions": [{
            "question_id": "Q1",
            "question": "do the documents agree on the reported efficiency?",
            "subject_field_ids": ["metric_value", "metric_unit"],
            "direction_reference": "higher_removal_is_better",
        }],
        "synthesis_targets": [{
            "target_id": "T1",
            "question": "may the reported efficiencies be pooled?",
            "quantity": "removal efficiency",
            "member_field_id": "metric_value",
            "member_document_ids": [s["source_document_id"] for s in specs],
        }],
        "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                         "uncertainties", "changes"]},
        "synthetic_notice": "AUTHOR-AUTHORED SYNTHETIC FIXTURE for the self-test.",
    }
    workorder.update(extra or {})
    (case / "input.json").write_text(json.dumps(workorder, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    return case / "input.json"


DOC_A = """# SelfA

> SYNTHETIC FIXTURE for the self-test.

## Abstract

We report the photocatalytic degradation of methylene blue over titanium dioxide.

The removal efficiency of methylene blue was 91.0% after 60 min.

## Methods

The initial concentration of methylene blue was 10 mg/L and the catalyst dosage of
titanium dioxide was 0.50 g/L. The solution pH was 7.0 and the temperature was 25 degC.

Experiments used laboratory synthetic wastewater, dataset version DS-LAB-v1. The reaction
time budget was 60 min.

## Results

The removal efficiency of methylene blue was 91.0% after 60 min.

## Conclusion

Titanium dioxide removes methylene blue efficiently under the stated reference condition.
"""

DOC_B = """# SelfB

> SYNTHETIC FIXTURE for the self-test.

## Abstract

We report the photocatalytic degradation of methylene blue over zinc oxide.

The removal efficiency of methylene blue was 58.0% after 60 min.

## Methods

The initial concentration of methylene blue was 10 mg/L and the catalyst dosage of zinc
oxide was 0.50 g/L. The solution pH was 7.0 and the temperature was 25 degC.

Experiments used laboratory synthetic wastewater, dataset version DS-LAB-v1. The reaction
time budget was 60 min.

## Results

The removal efficiency of methylene blue was 58.0% after 60 min.

## Conclusion

Zinc oxide removes methylene blue efficiently under the stated reference condition.
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Behavioural self-test suite (diagnostic, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    suite = Suite()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cdcm-selftest-"))
    try:
        # ---------------- the three shipped examples -------------------------
        outcomes = {}
        for name in ("EX01", "EX02", "EX03"):
            base = EXAMPLES / name
            out = tmp / name
            out.mkdir()
            result, ledger, rc = run_ledger(base / "input.json", base, out)
            outcomes[name] = (result, ledger, rc)
            suite.eq(rc, 0, f"{name}: ledger exits 0")
            suite.eq(len(result.get("result", {}).get("comparison_matrix", {}).get("rows", [])),
                     len(POLICY["fields"]) * len(ledger.get("documents", [])),
                     f"{name}: one cell per field per document")
            suite.in_(result.get("status"), ("success", "partial"),
                      f"{name}: run status is honest")
            suite.eq(result.get("case_id"), name, f"{name}: case_id preserved")
            for field in ("case_id", "status", "result", "evidence", "uncertainties", "changes"):
                suite.expect(field in result, f"{name}: contract field {field}")
            suite.eq(result.get("contract_conformance", {}).get("missing"), [],
                     f"{name}: no unmapped contract field")
            cells = result["result"]["comparison_matrix"]["rows"]
            reported = [c for c in cells if c["value_status"] in ("reported", "derived")]
            suite.expect(all(c.get("paragraph_id") for c in reported),
                         f"{name}: every reported cell has a paragraph_id")
            suite.expect(all(c.get("quote") for c in reported),
                         f"{name}: every reported cell carries a verbatim slice")
            suite.expect(all((c.get("quote_check") or {}).get("status") == "verified"
                             for c in reported),
                         f"{name}: every reported slice re-verifies at the cited paragraph")
            suite.expect(all(c.get("value_rule") for c in cells),
                         f"{name}: every cell records its value rule")
            suite.expect(all(c.get("absence_check") for c in cells
                             if c["value_status"] == "not_reported"),
                         f"{name}: every not-reported cell records the absence check")
            for question in result["result"]["agreement"]:
                suite.in_(question["verdict"], POLICY["agreement_verdict"],
                          f"{name}: agreement verdict is in the published vocabulary")
            for decision in result["result"]["pooling"]:
                suite.in_(decision["decision"], POLICY["pooling_verdict"],
                          f"{name}: pooling decision is in the published vocabulary")
            # severity must equal the published matrix
            for row in result["result"]["checkpoints"]:
                expected = POLICY["severity_matrix"][row["judgement"]][row["criticality"]]
                suite.eq(row["severity"], expected,
                         f"{name}: severity of {row['row_id']} derived from the matrix")
            # synthesis derivability
            known = {c["cell_id"] for c in cells}
            known |= {f"diff:{q['question_id']}" for q in result["result"]["agreement"]}
            known |= {f"target:{d['target_id']}" for d in result["result"]["pooling"]}
            unresolved = [ref for statement in result["result"]["synthesis"]
                          for ref in statement.get("derived_from", []) if ref not in known]
            suite.eq(unresolved, [], f"{name}: every synthesis statement is derivable")

        # EX01: three documents, three estimands -> never pooled
        ex01 = outcomes["EX01"][0]
        suite.eq([d["decision"] for d in ex01["result"]["pooling"]], ["must_not_pool"],
                 "EX01: unlike metrics/time budgets are never pooled")
        suite.expect(all(q["verdict"] == "insufficient_evidence"
                         for q in ex01["result"]["agreement"]),
                     "EX01: agreement is insufficient_evidence when members are not comparable")
        rows01 = ex01["result"]["numeric_audit"]["rows"]
        suite.expect(_has(rows01, "M01", "conflict"),
                     "EX01: M01 catches the printed unit mismatch")
        suite.expect(_has(rows01, "M01", "consistent"),
                     "EX01: M01 accepts the correct dual-unit printings")
        suite.expect(_has(rows01, "M03", "conflict"),
                     "EX01: M03 catches the two printed efficiencies")
        suite.expect(_has(rows01, "M04", "consistent"),
                     "EX01: M04 reproduces k from the half-life")
        suite.expect(_has(rows01, "M02", "note"),
                     "EX01: M02 records the non-normalisable unit pair as a candidate only")
        suite.expect(ex01["result"]["comparison_verdict"]["severity_counts"]["S1"] > 0,
                     "EX01: a fatal finding is reported")
        suite.eq(ex01["result"]["comparison_verdict"]["verdict"], "not_reliable",
                 "EX01: an S1 finding makes the comparison not_reliable")

        # EX02: abstract-only material with two different estimands
        ex02 = outcomes["EX02"][0]
        suite.eq(ex02["result"]["evidence_and_boundaries"]["material_depth"], "abstract_only",
                 "EX02: material depth is recorded as abstract_only")
        suite.eq([d["decision"] for d in ex02["result"]["pooling"]], ["must_not_pool"],
                 "EX02: a quantum yield and a rate constant are never pooled")
        ex02_verdict = ex02["result"]["comparison_verdict"]["verdict"]
        ex02_judgements = {r["judgement"] for r in _rows(ex02)}
        suite.expect(ex02_verdict in ("minor_gaps", "needs_revision"),
                     "EX02: thin material yields gaps, not a fabricated verdict",
                     f"verdict={ex02_verdict}")
        suite.expect("insufficient_evidence" in ex02_judgements,
                     "EX02: the missing dataset version is recorded as insufficient_evidence")
        suite.expect(not ex02["result"]["comparison_verdict"]["severity_counts"]["S1"],
                     "EX02: thin material produces no fatal finding")
        suite.expect(any(q["verdict"] == "insufficient_evidence"
                         for q in ex02["result"]["agreement"]),
                     "EX02: the question is honestly undecidable")

        # EX03: unlike dye / unlike dataset version -> subset only
        ex03 = outcomes["EX03"][0]
        decisions = {d["target_id"]: d for d in ex03["result"]["pooling"]}
        suite.eq(decisions["T1"]["decision"], "subset_only",
                 "EX03: only a comparable subset may be pooled")
        suite.eq(decisions["T1"]["pooled_document_ids"], ["D1", "D2"],
                 "EX03: the comparable subset is named")
        suite.eq(decisions["T1"]["excluded_document_ids"], ["D3"],
                 "EX03: the unlike-dye document is retained and excluded")
        suite.eq(decisions["T2"]["decision"], "poolable", "EX03: identical conditions are poolable")
        suite.eq(decisions["T2"]["pooled_value"], 79.7, "EX03: the pooled mean is reported")
        suite.eq(ex03["result"]["agreement"][0]["verdict"], "consistent",
                 "EX03: comparable members agree")
        suite.expect(ex03["result"]["agreement"][0]["retained_noncomparable_document_ids"] == ["D3"],
                     "EX03: the non-comparable document is retained in the question row")
        attributions = {a["field_id"] for a in ex03["result"]["agreement"][0]["attributions"]}
        suite.expect(bool(attributions), "EX03: the agreement row attributes its differences",
                     f"attributions={attributions}")
        rows03 = ex03["result"]["numeric_audit"]["rows"]
        suite.expect(_has(rows03, "M05", "conflict"),
                     "EX03: M05 catches the reversed direction word")
        suite.expect(_has(rows03, "M06", "conflict"),
                     "EX03: M06 catches the out-of-range aggregate")
        blocked_axes = {b["axis"] for reason in decisions["T1"]["exclusion_reasons"]
                        for b in reason["blocking"]}
        suite.in_("pollutant", blocked_axes,
                  "EX03: the unlike dye is recorded as the blocking axis for T1")
        suite.expect(_has(rows03, "M08", "consistent"),
                     "EX03: M08 confirms the pooled subset shares one pollutant")
        d3_dataset = next(c["value"] for c in ex03["result"]["comparison_matrix"]["rows"]
                          if c["cell_id"] == "cell:dataset_version@D3")
        suite.eq(d3_dataset, "DS-REAL-v2",
                 "EX03: the dataset that travels with the value wins over the first mention")

        # ---------------- determinism ---------------------------------------
        for name in ("EX01", "EX03"):
            base = EXAMPLES / name
            first, second = tmp / f"det-a-{name}", tmp / f"det-b-{name}"
            first.mkdir()
            second.mkdir()
            run_ledger(base / "input.json", base, first)
            run_ledger(base / "input.json", base, second)
            suite.expect((first / "comparison.json").read_bytes()
                         == (second / "comparison.json").read_bytes(),
                         f"{name}: ledger is byte-identical on rerun")
            suite.expect((first / "result.json").read_bytes()
                         == (second / "result.json").read_bytes(),
                         f"{name}: result.json is byte-identical on rerun")

        # ---------------- boundary fixtures ---------------------------------
        # B1: a single document is not a multi-document comparison
        b1 = write_case(tmp, "B1", {"D1": DOC_A})
        result, ledger, rc = run_ledger(b1, b1.parent, _mk(tmp, "B1"))
        suite.eq(rc, 0, "B1: single-document input still exits 0 (no refusal gate)")
        suite.eq([d["decision"] for d in result["result"]["pooling"]], ["not_attempted"],
                 "B1: one member cannot be pooled")
        suite.expect(any(q["verdict"] == "insufficient_evidence"
                         for q in result["result"]["agreement"]),
                     "B1: a single-document comparison is honestly undecidable")
        suite.expect(all(r.get("severity") == "none" or r.get("judgement") != "checked_pass"
                         for r in _rows(result)), "B1: rows carry a consistent severity")

        # B2: two comparable documents -> poolable, agreement consistent
        b2 = write_case(tmp, "B2", {"D1": DOC_A, "D2": DOC_B})
        result, ledger, rc = run_ledger(b2, b2.parent, _mk(tmp, "B2"))
        suite.eq([d["decision"] for d in result["result"]["pooling"]], ["poolable"],
                 "B2: identical axes are poolable")
        suite.eq(result["result"]["agreement"][0]["verdict"], "partially_consistent",
                 "B2: a 91/74 spread is partially consistent, not consistent")

        # B3: a material declared but missing
        b3 = write_case(tmp, "B3", {"D1": DOC_A, "D9": None})
        result, ledger, rc = run_ledger(b3, b3.parent, _mk(tmp, "B3"))
        suite.eq(result["status"], "partial", "B3: a missing material makes the run partial")
        suite.expect(bool(result["result"]["evidence_and_boundaries"]["material_notes"]),
                     "B3: the missing material is recorded")
        suite.expect(any(r["judgement"] == "not_checked" for r in _rows(result)),
                     "B3: the missing material is a not_checked row, not a crash")

        # B4: an empty corpus
        b4 = write_case(tmp, "B4", {})
        result, ledger, rc = run_ledger(b4, b4.parent, _mk(tmp, "B4"))
        suite.eq(rc, 0, "B4: empty corpus still exits 0")
        for field in ("case_id", "status", "result", "evidence", "uncertainties", "changes"):
            suite.expect(field in result, f"B4: contract field {field} survives an empty corpus")

        # B5: a misplaced quote and a misattributed quote supplied by the agent
        spec_path = tmp / "spec-B5.json"
        spec_path.write_text(json.dumps({
            "cells": [
                {"field_id": "metric_value", "source_document_id": "D1",
                 "paragraph_id": "P001", "value": 91.0, "unit": "%",
                 "quote": "The removal efficiency of methylene blue was 91.0% after 60 min.",
                 "basis_zh": "self-test: cited the wrong paragraph on purpose"},
                {"field_id": "pollutant_identity", "source_document_id": "D2",
                 "paragraph_id": "P003", "value": "rhodamine_b",
                 "quote": "The removal efficiency of methylene blue was 91.0% after 60 min.",
                 "basis_zh": "self-test: quote belongs to D1 on purpose"},
            ],
            "synthesis": [{"statement_id": "S-agent", "kind": "agent", "subject_id": "target:T1",
                           "statement_zh": "自测用综合陈述", "derived_from": ["target:T1"]}],
        }, ensure_ascii=False), encoding="utf-8")
        result, ledger, rc = run_ledger(b2, b2.parent, _mk(tmp, "B5"), spec=spec_path)
        cells = {c["cell_id"]: c for c in result["result"]["comparison_matrix"]["rows"]}
        misplaced = cells["cell:metric_value@D1"]["quote_check"]["status"]
        suite.eq(misplaced, "misplaced", "B5: a slice outside the cited paragraph is misplaced")
        misattributed = cells["cell:pollutant_identity@D2"]["quote_check"]["status"]
        suite.eq(misattributed, "misattributed",
                 "B5: a slice that belongs to another document is misattributed")
        suite.expect(cells["cell:metric_value@D1"].get("probe_alternative") is not None,
                     "B5: an agent cell never silently overwrites the probe value")
        c23 = next(r for r in _rows(result) if r.get("row_id") == "C2.3")
        suite.eq(c23["judgement"], "misattribution",
                 "B5: a misattributed slice becomes a misattribution finding")
        suite.eq(c23["severity"], "S1", "B5: misattribution severity comes from the matrix")

        # B6: an unknown required contract field
        b6 = json.loads(b2.read_text(encoding="utf-8"))
        b6["case_id"] = "B6"
        b6["output_contract"]["required"] = ["case_id", "status", "result", "evidence",
                                             "uncertainties", "changes", "unheard_of_field"]
        (tmp / "B6").mkdir(exist_ok=True)
        (tmp / "B6" / "materials").mkdir(exist_ok=True)
        for doc in ("D1", "D2"):
            shutil.copy(b2.parent / "materials" / f"{doc}.md", tmp / "B6" / "materials" / f"{doc}.md")
        b6_path = tmp / "B6" / "input.json"
        b6_path.write_text(json.dumps(b6, ensure_ascii=False, indent=1), encoding="utf-8")
        result, ledger, rc = run_ledger(b6_path, b6_path.parent, _mk(tmp, "B6b"))
        suite.eq(result["status"], "partial",
                 "B6: an unmappable contract field downgrades the run to partial")
        suite.in_("unheard_of_field", result["contract_conformance"]["missing"],
                  "B6: the unmappable field is listed, not invented")

        # B7: the append rule - adding a document must not rewrite existing cells
        two = run_ledger(b2, b2.parent, _mk(tmp, "B7a"))[0]
        three = run_ledger(write_case(tmp, "B7", {"D1": DOC_A, "D2": DOC_B,
                                                  "D3": DOC_A.replace("91.0", "88.0")}),
                           tmp / "B7", _mk(tmp, "B7b"))[0]
        two_ids = {c["cell_id"]: (c.get("value"), c.get("paragraph_id"))
                   for c in two["result"]["comparison_matrix"]["rows"]
                   if c["source_document_id"] in ("D1", "D2")}
        three_ids = {c["cell_id"]: (c.get("value"), c.get("paragraph_id"))
                     for c in three["result"]["comparison_matrix"]["rows"]
                     if c["source_document_id"] in ("D1", "D2")}
        suite.eq(two_ids, three_ids,
                 "B7: adding a document leaves the existing cells unchanged (append rule)")

        # ---------------- severity matrix coherence --------------------------
        for finding_type, mapping in POLICY["severity_matrix"].items():
            for criticality, level in mapping.items():
                expected_weight = 0 if level == "none" else POLICY["severity_levels"][level]["weight"]
                suite.expect(expected_weight >= 0,
                             f"severity: {finding_type}/{criticality} -> {level}")
        for judgement, status in POLICY["judgement_status"].items():
            suite.in_(status, ("passed", "problems", "pending_recheck", "not_checked",
                               "not_applicable"), f"judgement status: {judgement}")
        for check in POLICY["numeric_checks"]:
            suite.in_(check["limit_key"], POLICY["thresholds"],
                      f"numeric {check['check_id']} limit_key is published")

        # ---------------- advisory behaviour --------------------------------
        for script in sorted((HERE).glob("*.py")):
            proc = subprocess.run([PY, "-B", str(script), "--help"], capture_output=True, text=True)
            suite.eq(proc.returncode, 0, f"{script.name}: --help exits 0")
            body = script.read_text(encoding="utf-8")
            suite.expect("return 0" in body or "sys.exit(main())" in body,
                         f"{script.name}: advisory exit path present")
        proc = subprocess.run([PY, "-B", str(HERE / "comparison_ledger.py"),
                               "--workorder", str(tmp / "does-not-exist.json")],
                              capture_output=True, text=True)
        suite.eq(proc.returncode, 0, "ledger: a missing workorder still exits 0")
        proc = subprocess.run([PY, "-B", str(HERE / "result_check.py")], capture_output=True, text=True)
        suite.eq(proc.returncode, 0, "result_check: no input still exits 0")

        # ---------------- readback -------------------------------------------
        for name in ("EX01", "EX02", "EX03"):
            out = tmp / name
            proc = subprocess.run([PY, "-B", str(HERE / "result_check.py"),
                                   "--result", str(out / "result.json"),
                                   "--ledger", str(out / "comparison.json"),
                                   "--workorder", str(EXAMPLES / name / "input.json"),
                                   "--base-dir", str(EXAMPLES / name), "--json"],
                                  capture_output=True, text=True)
            payload = json.loads(proc.stdout)
            suite.eq(payload["readback"], "clean", f"{name}: readback is clean")
            suite.eq(proc.returncode, 0, f"{name}: readback exits 0")

        # ---------------- A/B harness ----------------------------------------
        arm_a = ROOT.parent / "evidence" / "ab" / "arm-A"
        if arm_a.is_dir():
            for name in ("EX01", "EX02", "EX03"):
                a = arm_a / name / "result.json"
                b = tmp / name / "result.json"
                if not a.is_file():
                    continue
                proc = subprocess.run([PY, "-B", str(HERE / "ab_harness.py"),
                                       "--a", str(a), "--b", str(b), "--json"],
                                      capture_output=True, text=True)
                payload = json.loads(proc.stdout)
                suite.eq(proc.returncode, 0, f"{name}: A/B harness exits 0")
                suite.expect(payload["illustrative_only"] is True,
                             f"{name}: A/B is labelled illustrative")
                suite.expect(payload["total"]["skill"] >= payload["total"]["baseline"],
                             f"{name}: the skill arm is not worse on the published sub-weights")
                suite.expect(payload["manual_recheck_rows"]["skill"]
                             <= payload["manual_recheck_rows"]["baseline"],
                             f"{name}: fewer rows need manual re-checking with the Skill")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    payload = {
        "self_test": "PASS" if suite.failed == 0 else "FAIL",
        "passed": suite.passed,
        "failed": suite.failed,
        "assertions": suite.passed + suite.failed,
        "failures": suite.notes[:40],
        "note_zh": ("本套件是行为自检：即使有 FAIL 也 exit 0。FAIL 说明实现与 SKILL.md/协议里的"
                    "公开约定不一致，需要看一眼，不是拒答，也不拒绝任何输入。"),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"self_test: {payload['self_test']}  {payload['passed']} passed / "
              f"{payload['failed']} failed")
        for note in payload["failures"]:
            print(f"  - {note}")
    return 0


def _mk(tmp: pathlib.Path, name: str) -> pathlib.Path:
    out = tmp / f"out-{name}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _has(rows: list[dict], check_id: str, status: str) -> bool:
    return any(r.get("check_id") == check_id and r.get("status") == status for r in rows)


def _rows(result: dict) -> list[dict]:
    return result.get("result", {}).get("checkpoints", []) or []


if __name__ == "__main__":
    sys.exit(main())
