#!/usr/bin/env python3
"""Case-shape x behaviour matrix.

Runs the shipped pipeline over the three shipped examples plus purpose-built boundary
shapes and asserts the behaviour each shape is supposed to produce.  This is how the
"different topics / lengths / layouts / repeated runs" requirement of 可靠体验 is checked
mechanically instead of claimed.

Shapes:

  S1 full_text_3docs_unlike_metrics   (EX01)
  S2 abstract_only_two_estimands      (EX02)
  S3 unlike_dye_unlike_version        (EX03)
  S4 homogeneous_pair                 (two documents, all six axes equal)
  S5 single_document                  (not a multi-document comparison)
  S6 missing_material                 (one declared document absent)
  S7 empty_corpus                     (no documents at all)
  S8 misplaced_and_misattributed      (agent-supplied slices in the wrong place / paper)

Diagnostic: always exits 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
EXAMPLES = ROOT / "examples" / "example-case"

DOC_A = """# ShapeA

> SYNTHETIC FIXTURE for the case-shape matrix.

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

DOC_B = DOC_A.replace("titanium dioxide", "zinc oxide").replace("91.0", "58.0").replace("ShapeA", "ShapeB")


def run(workorder: pathlib.Path, base: pathlib.Path, out: pathlib.Path,
        spec: pathlib.Path | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    cmd = [PY, "-B", str(ROOT / "scripts" / "comparison_ledger.py"),
           "--workorder", str(workorder), "--base-dir", str(base),
           "--out", str(out / "comparison.json"), "--result", str(out / "result.json")]
    if spec:
        cmd += ["--spec", str(spec)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return {"_error": proc.stderr[-400:]}
    return json.loads((out / "result.json").read_text(encoding="utf-8"))


def write_case(tmp: pathlib.Path, name: str, docs: dict[str, str | None],
               targets: list[str] | None = None) -> pathlib.Path:
    case = tmp / name
    (case / "materials").mkdir(parents=True, exist_ok=True)
    specs = []
    for doc_id, body in docs.items():
        if body is not None:
            (case / "materials" / f"{doc_id}.md").write_text(body, encoding="utf-8")
        specs.append({"source_document_id": doc_id, "path": f"materials/{doc_id}.md",
                      "role": "primary_paper"})
    workorder = {
        "schema": "comparison-workorder/v1", "case_id": name, "title": name,
        "task": "case-shape fixture", "research_question": "may these be pooled?",
        "documents": specs,
        "comparison_dimensions": ["object", "data", "method", "condition", "metric",
                                  "conclusion"],
        "comparison_questions": [{
            "question_id": "Q1", "question": "do the documents agree on the efficiency?",
            "subject_field_ids": ["metric_value", "metric_unit"],
            "direction_reference": "higher_removal_is_better"}],
        "synthesis_targets": [{
            "target_id": "T1", "question": "may the efficiencies be pooled?",
            "quantity": "removal efficiency", "member_field_id": "metric_value",
            "member_document_ids": targets or list(docs)}],
        "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                         "uncertainties", "changes"]},
        "synthetic_notice": "AUTHOR-AUTHORED SYNTHETIC FIXTURE for the case-shape matrix.",
    }
    path = case / "input.json"
    path.write_text(json.dumps(workorder, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def decisions(result: dict) -> list[str]:
    return [d["decision"] for d in result.get("result", {}).get("pooling", [])]


def verdicts(result: dict) -> list[str]:
    return [q["verdict"] for q in result.get("result", {}).get("agreement", [])]


def judgements(result: dict) -> set:
    return {r["judgement"] for r in result.get("result", {}).get("checkpoints", [])}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape matrix (diagnostic, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cdcm-shapes-"))
    results: list[dict] = []
    shapes = []
    try:
        def record(shape: str, checks: list[tuple[str, bool, str]]) -> None:
            passed = sum(1 for _label, ok, _detail in checks if ok)
            shapes.append({"shape": shape, "checks": len(checks), "passed": passed,
                           "failures": [{"check": label, "detail": detail}
                                        for label, ok, detail in checks if not ok]})

        # S1 EX01
        result = run(EXAMPLES / "EX01" / "input.json", EXAMPLES / "EX01", tmp / "S1")
        record("S1 full_text_3docs_unlike_metrics", [
            ("exits 0 and maps the contract", result.get("status") == "success",
             str(result.get("status"))),
            ("never pools unlike metrics/time budgets", decisions(result) == ["must_not_pool"],
             str(decisions(result))),
            ("agreement abstains when members are not comparable",
             all(v == "insufficient_evidence" for v in verdicts(result)), str(verdicts(result))),
            ("a fatal recomputation finding is reported",
             result["result"]["comparison_verdict"]["severity_counts"]["S1"] > 0, "S1==0"),
            ("all reported slices re-verify",
             result["evidence"]["quote_verification"]["misplaced"] == 0
             and result["evidence"]["quote_verification"]["not_found"] == 0, "bad quotes"),
        ])

        # S2 EX02
        result = run(EXAMPLES / "EX02" / "input.json", EXAMPLES / "EX02", tmp / "S2")
        record("S2 abstract_only_two_estimands", [
            ("material depth is recorded", result["result"]["evidence_and_boundaries"]["material_depth"]
             == "abstract_only", result["result"]["evidence_and_boundaries"]["material_depth"]),
            ("a quantum yield and a rate constant are not pooled",
             decisions(result) == ["must_not_pool"], str(decisions(result))),
            ("the missing dataset version is insufficient_evidence, not an error",
             "insufficient_evidence" in judgements(result), str(judgements(result))),
            ("no fabricated fatal finding",
             result["result"]["comparison_verdict"]["severity_counts"]["S1"] == 0, "S1>0"),
        ])

        # S3 EX03
        result = run(EXAMPLES / "EX03" / "input.json", EXAMPLES / "EX03", tmp / "S3")
        by_target = {d["target_id"]: d for d in result["result"]["pooling"]}
        record("S3 unlike_dye_unlike_version", [
            ("only the comparable subset is pooled",
             by_target["T1"]["decision"] == "subset_only", str(by_target["T1"]["decision"])),
            ("the subset is named", by_target["T1"]["pooled_document_ids"] == ["D1", "D2"],
             str(by_target["T1"]["pooled_document_ids"])),
            ("the unlike-dye document is retained", by_target["T1"]["excluded_document_ids"] == ["D3"],
             str(by_target["T1"]["excluded_document_ids"])),
            ("identical conditions stay poolable", by_target["T2"]["decision"] == "poolable",
             str(by_target["T2"]["decision"])),
            ("the blocking axis is recorded as the pollutant",
             any(b["axis"] == "pollutant" for reason in by_target["T1"]["exclusion_reasons"]
                 for b in reason["blocking"]), "no pollutant blocker"),
        ])

        # S4 homogeneous pair
        case = write_case(tmp, "S4", {"D1": DOC_A, "D2": DOC_B})
        result = run(case, case.parent, tmp / "S4-out")
        record("S4 homogeneous_pair", [
            ("six equal axes are poolable", decisions(result) == ["poolable"],
             str(decisions(result))),
            ("a 91/58 spread is partially consistent", verdicts(result) == ["partially_consistent"],
             str(verdicts(result))),
            ("the pooled mean is reported",
             result["result"]["pooling"][0]["pooled_value"] is not None,
             str(result["result"]["pooling"][0]["pooled_value"])),
        ])

        # S5 single document
        case = write_case(tmp, "S5", {"D1": DOC_A})
        result = run(case, case.parent, tmp / "S5-out")
        record("S5 single_document", [
            ("still exits 0 with a full contract", bool(result.get("status")), str(result.get("status"))),
            ("cannot be pooled", decisions(result) == ["not_attempted"], str(decisions(result))),
            ("agreement is undecidable", verdicts(result) == ["insufficient_evidence"],
             str(verdicts(result))),
            ("the matrix still exists for the single document",
             len(result["result"]["comparison_matrix"]["rows"]) == 24,
             str(len(result["result"]["comparison_matrix"]["rows"]))),
        ])

        # S6 missing material
        case = write_case(tmp, "S6", {"D1": DOC_A, "D9": None})
        result = run(case, case.parent, tmp / "S6-out")
        record("S6 missing_material", [
            ("run is partial", result.get("status") == "partial", str(result.get("status"))),
            ("the missing material is recorded",
             bool(result["result"]["evidence_and_boundaries"]["material_notes"]), "not recorded"),
            ("a not_checked row is produced",
             "not_checked" in judgements(result), str(judgements(result))),
            ("the readable document is still processed and the missing one is empty",
             len(result["result"]["comparison_matrix"]["rows"]) == 48
             and not any(c["value_status"] == "reported"
                         for c in result["result"]["comparison_matrix"]["rows"]
                         if c["source_document_id"] == "D9"),
             str(len(result["result"]["comparison_matrix"]["rows"]))),
        ])

        # S7 empty corpus
        case = write_case(tmp, "S7", {})
        result = run(case, case.parent, tmp / "S7-out")
        record("S7 empty_corpus", [
            ("still exits 0 with contract fields",
             all(k in result for k in ("case_id", "status", "result", "evidence",
                                       "uncertainties", "changes")), str(list(result))[:120]),
            ("no cell is invented",
             len(result.get("result", {}).get("comparison_matrix", {}).get("rows", [])) == 0,
             "cells invented"),
        ])

        # S8 misplaced + misattributed slices
        spec_path = tmp / "S8-spec.json"
        spec_path.write_text(json.dumps({"cells": [
            {"field_id": "metric_value", "source_document_id": "D1", "paragraph_id": "P001",
             "value": 91.0, "unit": "%",
             "quote": "The removal efficiency of methylene blue was 91.0% after 60 min."},
            {"field_id": "pollutant_identity", "source_document_id": "D2", "paragraph_id": "P003",
             "value": "rhodamine_b",
             "quote": "The removal efficiency of methylene blue was 91.0% after 60 min."},
        ]}, ensure_ascii=False), encoding="utf-8")
        case = write_case(tmp, "S8", {"D1": DOC_A, "D2": DOC_B})
        result = run(case, case.parent, tmp / "S8-out", spec=spec_path)
        cells = {c["cell_id"]: c for c in result["result"]["comparison_matrix"]["rows"]}
        record("S8 misplaced_and_misattributed", [
            ("a slice outside the cited paragraph is misplaced",
             cells["cell:metric_value@D1"]["quote_check"]["status"] == "misplaced",
             cells["cell:metric_value@D1"]["quote_check"]["status"]),
            ("a slice from another document is misattributed",
             cells["cell:pollutant_identity@D2"]["quote_check"]["status"] == "misattributed",
             cells["cell:pollutant_identity@D2"]["quote_check"]["status"]),
            ("misattribution is a fatal finding derived from the matrix",
             any(r["row_id"] == "C2.3" and r["judgement"] == "misattribution"
                 and r["severity"] == "S1" for r in result["result"]["checkpoints"]),
             "C2.3 not misattribution/S1"),
            ("the probe value is preserved beside the agent read",
             cells["cell:metric_value@D1"].get("probe_alternative") is not None,
             "probe_alternative missing"),
        ])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = sum(s["checks"] for s in shapes)
    passed = sum(s["passed"] for s in shapes)
    payload = {"case_shape_matrix": "PASS" if passed == total else "FAIL",
               "shapes": len(shapes), "checks": total, "passed": passed,
               "detail": shapes,
               "note_zh": "形态矩阵是行为诊断：即使报 FAIL 也 exit 0。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"case_shape_matrix: {payload['case_shape_matrix']}  {passed}/{total} "
              f"checks over {len(shapes)} shapes")
        for shape in shapes:
            print(f"  {shape['shape']:38s} {shape['passed']}/{shape['checks']}")
            for failure in shape["failures"]:
                print(f"     - {failure['check']} :: {failure['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
