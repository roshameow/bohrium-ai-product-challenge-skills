#!/usr/bin/env python3
"""End-to-end and negative tests for the screening workflow."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "screening_pipeline.py"
CASE_TOOL = ROOT / "scripts" / "case_tool.py"
EX = ROOT / "examples"


def run(*args: str, expected: int = 0) -> subprocess.CompletedProcess[str]:
    p = subprocess.run([sys.executable, *map(str, args)], text=True, capture_output=True, timeout=20)
    if p.returncode != expected:
        raise AssertionError(f"expected exit {expected}, got {p.returncode}\nstdout={p.stdout}\nstderr={p.stderr}")
    return p


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        out = tmp / "out"
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", EX / "synthetic-workbook.json", "--out-dir", out)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        substantive = json.loads((out / "substantive_result.json").read_text(encoding="utf-8"))
        report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
        assert report["valid"] is True
        assert result["case_id"] == "DEMO-01"
        assert result["status"] == "success"
        assert substantive["counts"] == {"input_total": 5, "include": 3, "pending": 1, "exclude": 1, "canonical_review_count": 3}
        assert len(substantive["duplicate_clusters"]) == 1
        assert substantive["duplicate_clusters"][0]["canonical"] == "/candidates/0"
        assert [r["source_pointer"] for r in substantive["ranked_canonical_records"]] == ["/candidates/0", "/candidates/4", "/candidates/2"]
        assert [r["review_rank"] for r in substantive["ranked_canonical_records"]] == [1, 2, 3]
        assert len(substantive["record_decisions"]) == 5

        run(CASE_TOOL, "validate", "--case", EX / "synthetic-case.json", "--result", out / "result.json")
        run(CASE_TOOL, "coverage", "--case", EX / "synthetic-case.json", "--records-pointer", "/candidates", "--table", out / "screening_table.json")

        init = tmp / "init"
        run(SCRIPT, "init", "--case", EX / "synthetic-case.json", "--records-pointer", "/candidates", "--out-dir", init)
        assert len(json.loads((init / "workbook.json").read_text(encoding="utf-8"))["records"]) == 5

        bad_missing = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        bad_missing["records"].pop()
        (tmp / "bad-missing.json").write_text(json.dumps(bad_missing), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "bad-missing.json", "--out-dir", tmp / "bad1", expected=2)
        bad_report = json.loads((tmp / "bad1" / "validation_report.json").read_text(encoding="utf-8"))
        assert any("missing workbook rows" in e for e in bad_report["errors"])

        bad_excerpt = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        bad_excerpt["records"][0]["criterion_matrix"]["population_y"]["evidence"][0]["excerpt"] = "fabricated excerpt"
        (tmp / "bad-excerpt.json").write_text(json.dumps(bad_excerpt), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "bad-excerpt.json", "--out-dir", tmp / "bad2", expected=2)
        bad_report = json.loads((tmp / "bad2" / "validation_report.json").read_text(encoding="utf-8"))
        assert any("literal substring" in e for e in bad_report["errors"])

        bad_unknown = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        del bad_unknown["records"][2]["uncertainty"]
        (tmp / "bad-unknown.json").write_text(json.dumps(bad_unknown), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "bad-unknown.json", "--out-dir", tmp / "bad3", expected=2)

        tie_case = json.loads((EX / "synthetic-case.json").read_text(encoding="utf-8"))
        tie_case["candidates"] = tie_case["candidates"][:1] * 2
        tie_case["candidates"][0] = dict(tie_case["candidates"][0], id="t0", doi="10.1000/t0")
        tie_case["candidates"][1] = dict(tie_case["candidates"][1], id="t1", doi="10.1000/t1")
        (tmp / "tie-case.json").write_text(json.dumps(tie_case), encoding="utf-8")
        wb = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        second = json.loads(json.dumps(wb["records"][0]).replace("/candidates/0", "/candidates/1"))
        wb["records"] = [wb["records"][0], second]
        wb["records_pointer"] = "/candidates"
        (tmp / "tie-wb.json").write_text(json.dumps(wb), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "tie-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "tie-wb.json", "--out-dir", tmp / "tie-out")
        tie = json.loads((tmp / "tie-out" / "substantive_result.json").read_text(encoding="utf-8"))
        assert [x["source_pointer"] for x in tie["ranked_canonical_records"]] == ["/candidates/0", "/candidates/1"]

        custom = json.loads((EX / "synthetic-case.json").read_text(encoding="utf-8"))
        custom["output_contract"]["required"].append("custom_summary")
        custom["output_contract"]["properties"]["custom_summary"] = {"type": "string"}
        (tmp / "custom-case.json").write_text(json.dumps(custom), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "custom-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", EX / "synthetic-workbook.json", "--out-dir", tmp / "custom-out", expected=2)
        assert (tmp / "custom-out" / "substantive_result.json").is_file()
        assert not (tmp / "custom-out" / "result.json").exists()
        custom_report = json.loads((tmp / "custom-out" / "validation_report.json").read_text(encoding="utf-8"))
        assert custom_report["valid"] is False and "custom_summary" in custom_report["errors"][0]

        issue_wb = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        issue_wb["run_issues"] = ["Named supplementary file was unavailable."]
        (tmp / "issue-wb.json").write_text(json.dumps(issue_wb), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "issue-wb.json", "--out-dir", tmp / "issue-out")
        issue_result = json.loads((tmp / "issue-out" / "result.json").read_text(encoding="utf-8"))
        assert issue_result["status"] == "partial"
        assert "Named supplementary file was unavailable." in issue_result["uncertainties"]

        badid_case = json.loads((tmp / "tie-case.json").read_text(encoding="utf-8"))
        badid_case["candidates"][0]["doi"] = "N/A"
        badid_case["candidates"][1]["doi"] = "N/A"
        (tmp / "badid-case.json").write_text(json.dumps(badid_case), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "badid-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "tie-wb.json", "--out-dir", tmp / "badid-out")
        badid = json.loads((tmp / "badid-out" / "substantive_result.json").read_text(encoding="utf-8"))
        assert badid["duplicate_clusters"] == []
        assert len(badid["invalid_identifiers_not_merged"]) == 2

        nested = json.loads((EX / "synthetic-case.json").read_text(encoding="utf-8"))
        nested["output_contract"]["properties"]["result"] = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}}
        (tmp / "nested-case.json").write_text(json.dumps(nested), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "nested-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", EX / "synthetic-workbook.json", "--out-dir", tmp / "nested-out", expected=2)
        nested_report = json.loads((tmp / "nested-out" / "validation_report.json").read_text(encoding="utf-8"))
        assert nested_report["valid"] is False and any("answer" in e for e in nested_report["errors"])
        assert (tmp / "nested-out" / "result.invalid.json").is_file()
        run(CASE_TOOL, "validate", "--case", tmp / "nested-case.json", "--result", tmp / "nested-out" / "result.invalid.json", expected=2)

        unsupported = json.loads((EX / "synthetic-case.json").read_text(encoding="utf-8"))
        unsupported["output_contract"]["$ref"] = "#/definitions/result"
        (tmp / "unsupported-case.json").write_text(json.dumps(unsupported), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "unsupported-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", EX / "synthetic-workbook.json", "--out-dir", tmp / "unsupported-out", expected=2)
        unsupported_report = json.loads((tmp / "unsupported-out" / "validation_report.json").read_text(encoding="utf-8"))
        assert any("unsupported schema keyword $ref" in e for e in unsupported_report["errors"])

        bad_version = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        bad_version["records"][0]["version_preference"] = 999999
        (tmp / "bad-version.json").write_text(json.dumps(bad_version), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "bad-version.json", "--out-dir", tmp / "bad-version-out", expected=2)

        strict_criteria = json.loads((EX / "synthetic-criteria.json").read_text(encoding="utf-8"))
        strict_criteria["criteria"][0]["acceptable_evidence"] = ["structured"]
        (tmp / "strict-criteria.json").write_text(json.dumps(strict_criteria), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", tmp / "strict-criteria.json", "--workbook", EX / "synthetic-workbook.json", "--out-dir", tmp / "strict-out", expected=2)

        na_criteria = json.loads((EX / "synthetic-criteria.json").read_text(encoding="utf-8"))
        na_criteria["criteria"][0]["allow_not_applicable"] = True
        na_workbook = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        na_workbook["records"][0]["criterion_matrix"]["population_y"] = {
            "value": "not_applicable",
            "reason": "The criterion is genuinely inapplicable to this supplied evidence role."
        }
        na_workbook["records"][0]["uncertainty"] = ["Population requirement remains unresolved for this evidence role."]
        (tmp / "na-criteria.json").write_text(json.dumps(na_criteria), encoding="utf-8")
        (tmp / "na-workbook.json").write_text(json.dumps(na_workbook), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", tmp / "na-criteria.json", "--workbook", tmp / "na-workbook.json", "--out-dir", tmp / "na-out")
        na_result = json.loads((tmp / "na-out" / "substantive_result.json").read_text(encoding="utf-8"))
        na_row = next(row for row in na_result["record_decisions"] if row["source_pointer"] == "/candidates/0")
        assert na_row["decision"] == "pending" and "population_y" in na_row["pending_criteria"]

        na_exclusion_criteria = json.loads((EX / "synthetic-criteria.json").read_text(encoding="utf-8"))
        na_exclusion_criteria["criteria"][1]["allow_not_applicable"] = True
        na_exclusion_criteria["criteria"][1]["unknown_action"] = "pending"
        na_exclusion_workbook = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        na_exclusion_workbook["records"][0]["criterion_matrix"]["animal_only"] = {
            "value": "not_applicable",
            "reason": "The exclusion criterion is genuinely inapplicable to this supplied evidence role."
        }
        na_exclusion_workbook["records"][0]["uncertainty"] = ["Animal-only exclusion remains unresolved for this evidence role."]
        (tmp / "na-exclusion-criteria.json").write_text(json.dumps(na_exclusion_criteria), encoding="utf-8")
        (tmp / "na-exclusion-workbook.json").write_text(json.dumps(na_exclusion_workbook), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", tmp / "na-exclusion-criteria.json", "--workbook", tmp / "na-exclusion-workbook.json", "--out-dir", tmp / "na-exclusion-out")
        na_exclusion_result = json.loads((tmp / "na-exclusion-out" / "substantive_result.json").read_text(encoding="utf-8"))
        na_exclusion_row = next(row for row in na_exclusion_result["record_decisions"] if row["source_pointer"] == "/candidates/0")
        assert na_exclusion_row["decision"] == "pending" and "animal_only" in na_exclusion_row["pending_criteria"]

        na_pass_criteria = json.loads((EX / "synthetic-criteria.json").read_text(encoding="utf-8"))
        na_pass_criteria["criteria"][1]["allow_not_applicable"] = True
        na_pass_workbook = json.loads((EX / "synthetic-workbook.json").read_text(encoding="utf-8"))
        na_pass_workbook["records"][0]["criterion_matrix"]["animal_only"] = {
            "value": "not_applicable",
            "reason": "The affirmative-only exclusion does not apply to this evidence role."
        }
        (tmp / "na-pass-criteria.json").write_text(json.dumps(na_pass_criteria), encoding="utf-8")
        (tmp / "na-pass-workbook.json").write_text(json.dumps(na_pass_workbook), encoding="utf-8")
        run(SCRIPT, "run", "--case", EX / "synthetic-case.json", "--criteria", tmp / "na-pass-criteria.json", "--workbook", tmp / "na-pass-workbook.json", "--out-dir", tmp / "na-pass-out")
        na_pass_result = json.loads((tmp / "na-pass-out" / "substantive_result.json").read_text(encoding="utf-8"))
        na_pass_row = next(row for row in na_pass_result["record_decisions"] if row["source_pointer"] == "/candidates/0")
        assert na_pass_row["decision"] == "include" and "animal_only" not in na_pass_row["pending_criteria"]

        malformed_case = {"case_id": "MALFORMED", "candidates": ["not-an-object"], "output_contract": json.loads((EX / "synthetic-case.json").read_text(encoding="utf-8"))["output_contract"]}
        malformed_case["output_contract"]["properties"]["case_id"] = {"type": "string"}
        malformed_criteria = {"research_question": "demo", "search_context": {}, "top_k": None, "role_order": ["core_direct", "core_partial", "supporting_method", "background_context", "unclear"], "criteria": [{"criterion_id": "exclude_flag", "kind": "exclusion", "description": "demo", "decisive": True, "unknown_action": "pass", "allow_not_applicable": False, "allow_external_evidence": False, "acceptable_evidence": ["structured"]}]}
        malformed_wb = {"records_pointer": "/candidates", "records": [{"source_pointer": "/candidates/0", "criterion_matrix": {"exclude_flag": {"value": "unknown", "reason": "Record is malformed.", "needed": "Object record"}}, "evidence_role": "unclear", "confidence": "low", "uncertainty": [], "opinion_conflicts": [], "version_preference": {"value": 0, "reason": "No supported version preference."}}], "duplicate_overrides": [], "run_issues": []}
        for name, value in (("malformed-case.json", malformed_case), ("malformed-criteria.json", malformed_criteria), ("malformed-wb.json", malformed_wb)):
            (tmp / name).write_text(json.dumps(value), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "malformed-case.json", "--criteria", tmp / "malformed-criteria.json", "--workbook", tmp / "malformed-wb.json", "--out-dir", tmp / "malformed-out")
        malformed_result = json.loads((tmp / "malformed-out" / "substantive_result.json").read_text(encoding="utf-8"))
        assert malformed_result["record_decisions"][0]["decision"] == "pending"

        arxiv_case = json.loads((tmp / "tie-case.json").read_text(encoding="utf-8"))
        for i, version in enumerate(("1234.56789v1", "1234.56789v2")):
            arxiv_case["candidates"][i].pop("doi", None)
            arxiv_case["candidates"][i]["arxiv_id"] = version
        (tmp / "arxiv-case.json").write_text(json.dumps(arxiv_case), encoding="utf-8")
        run(SCRIPT, "run", "--case", tmp / "arxiv-case.json", "--criteria", EX / "synthetic-criteria.json", "--workbook", tmp / "tie-wb.json", "--out-dir", tmp / "arxiv-out")
        arxiv = json.loads((tmp / "arxiv-out" / "substantive_result.json").read_text(encoding="utf-8"))
        assert len(arxiv["duplicate_clusters"]) == 1

    print("self_test: PASS (positive workflow + coverage + contract + 16 edge/negative checks)")


if __name__ == "__main__":
    main()
