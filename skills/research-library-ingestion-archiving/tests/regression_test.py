#!/usr/bin/env python3
"""Targeted regressions for extraction, result assembly, and planner safety."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "research_library.py"


def run(*args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    if completed.returncode != expect:
        raise AssertionError(
            f"command failed ({completed.returncode} != {expect}): {args}\n"
            f"STDOUT={completed.stdout}\nSTDERR={completed.stderr}"
        )
    return completed


def evidence(field: str, source: str, quote: str) -> dict:
    return {"field": field, "source_path": source, "locator": "text:line1", "quote": quote}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="research-library-regression-") as tmp:
        root = Path(tmp)
        source = root / "input"
        work = root / "work"
        output = root / "output"
        source.mkdir()
        work.mkdir()
        (source / "nested").mkdir()

        # Windows/Chinese text must not be silently replaced with UTF-8 errors.
        (source / "chinese_note.txt").write_bytes("石墨烯催化研究 2024 张三".encode("gb18030"))
        with zipfile.ZipFile(source / "data.xlsx", "w") as archive:
            archive.writestr("xl/workbook.xml", "<workbook/>")
            archive.writestr(
                "xl/sharedStrings.xml",
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                "<si><t>Sample dataset</t></si></sst>",
            )
        with zipfile.ZipFile(source / "slides.pptx", "w") as archive:
            archive.writestr(
                "ppt/slides/slide1.xml",
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<a:t>Conference slides</a:t></p:sld>",
            )

        inventory = work / "inventory.json"
        run("scan", "--input", str(source), "--out", str(inventory))
        inventory_data = json.loads(inventory.read_text(encoding="utf-8"))
        assert inventory_data["file_count"] == 3
        assert inventory_data["directory_count"] == 1
        rows = {row["source_path"]: row for row in inventory_data["files"]}
        assert rows["chinese_note.txt"]["extraction"]["encoding"] == "gb18030"
        assert "石墨烯" in rows["chinese_note.txt"]["text_excerpt"]
        assert rows["data.xlsx"]["extraction"]["method"] == "xlsx_xml"
        assert "Sample dataset" in rows["data.xlsx"]["text_excerpt"]
        assert rows["slides.pptx"]["extraction"]["method"] == "pptx_xml"
        assert "Conference slides" in rows["slides.pptx"]["text_excerpt"]

        items = [
            {
                "source_path": "chinese_note.txt", "disposition": "organize",
                "reason": "Chinese note with readable GB18030 evidence.",
                "document_id": "doc-cn",
                "metadata": {"title": "石墨烯催化研究", "authors": "张三", "year": 2024, "doi": None, "journal": None},
                "classification": {"project": "Catalysis", "document_type": "note", "topics": "石墨烯"},
                "version": {"work_id": "work-cn", "kind": "unknown", "relation_to": None, "status_note": "Note."},
                "aliases": "中文笔记",
                "evidence": [
                    evidence("title", "chinese_note.txt", "石墨烯催化研究"),
                    evidence("authors", "chinese_note.txt", "张三"),
                    evidence("year", "chinese_note.txt", "2024"),
                ],
            },
            {
                "source_path": "data.xlsx", "disposition": "organize",
                "reason": "Spreadsheet text is available through standard-library OOXML parsing.",
                "document_id": "doc-data",
                "metadata": {"title": "Sample dataset", "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "Catalysis", "document_type": "dataset", "topics": ["samples"]},
                "version": {"work_id": "work-data", "kind": "dataset", "relation_to": None, "status_note": "Dataset."},
                "aliases": [],
                "evidence": [evidence("title", "data.xlsx", "Sample dataset")],
            },
            {
                "source_path": "slides.pptx", "disposition": "organize",
                "reason": "Slide text is available through standard-library OOXML parsing.",
                "document_id": "doc-slides",
                "metadata": {"title": "Conference slides", "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "Catalysis", "document_type": "presentation", "topics": ["conference"]},
                "version": {"work_id": "work-slides", "kind": "conference_version", "relation_to": None, "status_note": "Slides."},
                "aliases": [],
                "evidence": [evidence("title", "slides.pptx", "Conference slides")],
            },
        ]
        decisions = {"case_id": "REG-1", "settings": {}, "items": items}
        decisions_path = work / "decisions.json"
        decisions_path.write_text(json.dumps(decisions, ensure_ascii=False), encoding="utf-8")

        plan = work / "plan.json"
        report_path = work / "plan-report.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(decisions_path), "--out", str(plan), "--report", str(report_path))
        plan_data = json.loads(plan.read_text(encoding="utf-8"))
        assert plan_data["items"][0]["metadata"]["authors"] == ["张三"]
        assert plan_data["items"][0]["classification"]["topics"] == ["石墨烯"]
        assert plan_data["items"][0]["aliases"] == ["中文笔记"]

        bad = json.loads(json.dumps(decisions))
        bad["items"][0]["version"]["relation_to"] = "missing-document"
        bad_path = work / "bad-relation.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        bad_report = work / "bad-relation-report.json"
        run(
            "plan", "--inventory", str(inventory), "--decisions", str(bad_path),
            "--out", str(work / "bad-relation-plan.json"), "--report", str(bad_report),
        )
        bad_plan = json.loads((work / "bad-relation-plan.json").read_text(encoding="utf-8"))
        assert any("unknown document_id missing-document" in entry for entry in bad_plan["degradations"])
        bad_items = {item["source_path"]: item for item in bad_plan["items"] if isinstance(item, dict)}
        assert bad_items[bad["items"][0]["source_path"]]["version"]["relation_to"] is None

        run("apply", "--plan", str(plan), "--output", str(output))
        verification = output / "verification.json"
        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification))

        case_path = work / "case.json"
        case_path.write_text(json.dumps({
            "id": "REG-1",
            "searches": ["sample"],
            "output_contract": {
                "case_id": "contract-placeholder",
                "library_manifest_required": True,
                "rubric": [{"id": "R01", "text": "All files accounted"}, {"id": "R02", "text": "Versions preserved"}],
                "result": {"custom_note": "preserve me"},
            },
            "checklist": [{"id": "C01", "text": "Keep original wording"}],
        }, ensure_ascii=False), encoding="utf-8")
        answers_path = work / "answers.json"
        answers_path.write_text(json.dumps({"Q1": {"query": "sample", "document_ids": ["doc-data"]}}), encoding="utf-8")
        incomplete_result = output / "result-incomplete.json"
        run(
            "result", "--case", str(case_path), "--plan", str(plan), "--output", str(output),
            "--verification", str(verification), "--inventory", str(inventory),
            "--out", str(incomplete_result),
        )
        incomplete = json.loads(incomplete_result.read_text(encoding="utf-8"))
        assert incomplete["status"] == "success", incomplete["status"]
        assert any(item.get("source_path") == "answers.json" for item in incomplete["uncertainties"])
        assert "question answers were not supplied" in incomplete["result"]["delivery_note"]

        result_path = output / "result.json"
        run(
            "result", "--case", str(case_path), "--plan", str(plan), "--output", str(output),
            "--verification", str(verification), "--inventory", str(inventory),
            "--answers", str(answers_path), "--out", str(result_path),
        )
        result = json.loads(result_path.read_text(encoding="utf-8"))
        assert result["case_id"] == "REG-1"
        assert result["status"] == "success"
        assert result["result"]["coverage"] == {
            "input_files": 3, "accounted_files": 3, "organized": 3,
            "exact_duplicates": 0, "quarantined": 0, "skipped": 0,
        }
        assert len(result["evidence"]) == 3
        assert result["library_manifest_required"] is True
        assert result["rubric"][0]["id"] == "R01"
        assert result["checklist"][0]["id"] == "C01"
        assert result["result"]["custom_note"] == "preserve me"
        assert result["result"]["answers"]["Q1"]["document_ids"] == ["doc-data"]

        # A case with no question strings must not be penalized for empty answers.
        noq_path = work / "case-noq.json"
        noq_path.write_text(json.dumps({"id": "REG-NOQ", "output_contract": {"case_id": "x", "files": []}}, ensure_ascii=False), encoding="utf-8")
        noq_result = output / "result-noq.json"
        run(
            "result", "--case", str(noq_path), "--plan", str(plan), "--output", str(output),
            "--verification", str(verification), "--inventory", str(inventory), "--out", str(noq_result),
        )
        noq = json.loads(noq_result.read_text(encoding="utf-8"))
        assert noq["case_id"] == "REG-NOQ"
        assert noq["status"] == "success", noq["status"]
        assert noq["result"]["questions_required"] is False
        assert not any(item.get("source_path") == "answers.json" for item in noq["uncertainties"])

        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification), "--result", str(result_path))

        all_match = run("query", "--catalog", str(output / "catalog.jsonl"), "--query", "sample unrelated")
        any_match = run("query", "--catalog", str(output / "catalog.jsonl"), "--query", "sample unrelated", "--match", "any")
        assert json.loads(all_match.stdout)["match_count"] == 0
        assert json.loads(any_match.stdout)["match_count"] == 1

        print(json.dumps({
            "regression_test": "pass",
            "encoding": "gb18030 detected without replacement",
            "ooxml": ["xlsx", "pptx"],
            "planner": ["unknown relation reported without crash", "string fields normalized"],
            "result": "contract/rubric preserved; coverage and evidence verified",
            "query": "all/any modes",
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
