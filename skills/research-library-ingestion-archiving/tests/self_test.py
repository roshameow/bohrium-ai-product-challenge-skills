#!/usr/bin/env python3
"""End-to-end synthetic test for research_library.py (not an official case)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "research_library.py"


def run(*args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    if completed.returncode != expect:
        raise AssertionError(f"command failed ({completed.returncode} != {expect}): {args}\nSTDOUT={completed.stdout}\nSTDERR={completed.stderr}")
    return completed


def evidence(field: str, source: str, quote: str) -> dict:
    return {"field": field, "source_path": source, "locator": "text:line1", "quote": quote}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="research-library-test-") as tmp:
        root = Path(tmp)
        source = root / "input"
        work = root / "work"
        output = root / "output"
        source.mkdir(); work.mkdir()
        files = {
            "paper_preprint.txt": "Graph Catalysis Study preprint 2023 arXiv:2301.12345 DOI 10.1000/demo.1 Alice Smith",
            "paper_preprint_copy.txt": "Graph Catalysis Study preprint 2023 arXiv:2301.12345 DOI 10.1000/demo.1 Alice Smith",
            "paper_published.txt": "Graph Catalysis Study version of record 2024 DOI 10.1000/demo.2 Alice Smith Journal X",
            "paper_supplement.txt": "Supplementary material for Graph Catalysis Study 2024 DOI 10.1000/demo.2",
            "dataset.csv": "sample,value\nA,1\nB,2\n",
            "thesis.txt": "Catalysis Thesis 2022 Bob Li University Y",
            "methods_note.md": "Project Catalyst methods note alias: GC-methods",
            "version_note.txt": "Administrative note: preprint became version of record; retain both versions.",
            "scan_note.txt": "Scanned reference metadata unavailable; quarantine pending review.",
        }
        for name, content in files.items():
            (source / name).write_text(content, encoding="utf-8")

        inventory = work / "inventory.json"
        run("scan", "--input", str(source), "--out", str(inventory))
        inv = json.loads(inventory.read_text())
        assert inv["file_count"] == 9
        assert len(inv["exact_duplicate_groups"]) == 1

        common_class = {"project": "Catalyst", "document_type": "article", "topics": ["catalysis", "graphs"]}
        items = [
            {
                "source_path": "paper_preprint.txt", "disposition": "organize", "reason": "Distinct preprint version retained.",
                "document_id": "doc-preprint", "metadata": {"title": "Graph Catalysis Study", "authors": ["Alice Smith"], "year": 2023, "doi": "10.1000/demo.1", "journal": None},
                "classification": {**common_class, "document_type": "preprint"}, "version": {"work_id": "work-graph-catalysis", "kind": "preprint", "relation_to": None, "status_note": "Preprint."},
                "aliases": ["GC-preprint"], "evidence": [evidence("title", "paper_preprint.txt", "Graph Catalysis Study"), evidence("authors", "paper_preprint.txt", "Alice Smith"), evidence("year", "paper_preprint.txt", "2023"), evidence("doi", "paper_preprint.txt", "10.1000/demo.1")],
            },
            {"source_path": "paper_preprint_copy.txt", "disposition": "exact_duplicate", "reason": "Byte-identical duplicate.", "canonical_source_path": "paper_preprint.txt"},
            {
                "source_path": "paper_published.txt", "disposition": "organize", "reason": "Version of record retained separately.",
                "document_id": "doc-vor", "metadata": {"title": "Graph Catalysis Study", "authors": ["Alice Smith"], "year": 2024, "doi": "10.1000/demo.2", "journal": "Journal X"},
                "classification": common_class, "version": {"work_id": "work-graph-catalysis", "kind": "version_of_record", "relation_to": "doc-preprint", "status_note": "Published version."},
                "aliases": ["GC-published"], "evidence": [evidence("title", "paper_published.txt", "Graph Catalysis Study"), evidence("authors", "paper_published.txt", "Alice Smith"), evidence("year", "paper_published.txt", "2024"), evidence("doi", "paper_published.txt", "10.1000/demo.2"), evidence("journal", "paper_published.txt", "Journal X")],
            },
            {
                "source_path": "paper_supplement.txt", "disposition": "organize", "reason": "Supplement linked, not deduplicated with article.",
                "document_id": "doc-supp", "metadata": {"title": "Supplementary material for Graph Catalysis Study", "authors": [], "year": 2024, "doi": "10.1000/demo.2", "journal": None},
                "classification": {"project": "Catalyst", "document_type": "supplement", "topics": ["catalysis"]},
                "version": {"work_id": "work-graph-catalysis", "kind": "supplement", "relation_to": "doc-vor", "status_note": "Supplement."},
                "aliases": [], "evidence": [evidence("title", "paper_supplement.txt", "Supplementary material"), evidence("year", "paper_supplement.txt", "2024"), evidence("doi", "paper_supplement.txt", "10.1000/demo.2")],
            },
            {
                "source_path": "dataset.csv", "disposition": "organize", "reason": "Research dataset retained as a distinct artifact.",
                "document_id": "doc-data", "metadata": {"title": "Catalyst sample dataset", "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "Catalyst", "document_type": "dataset", "topics": ["samples"]},
                "version": {"work_id": "work-data", "kind": "dataset", "relation_to": None, "status_note": "Dataset."},
                "aliases": ["sample-values"], "evidence": [evidence("title", "dataset.csv", "sample,value")],
            },
            {
                "source_path": "thesis.txt", "disposition": "organize", "reason": "Thesis is a separate work.",
                "document_id": "doc-thesis", "metadata": {"title": "Catalysis Thesis", "authors": ["Bob Li"], "year": 2022, "doi": None, "journal": None},
                "classification": {"project": "Catalyst", "document_type": "thesis", "topics": ["catalysis"]},
                "version": {"work_id": "work-thesis", "kind": "thesis", "relation_to": None, "status_note": "Thesis."},
                "aliases": [], "evidence": [evidence("title", "thesis.txt", "Catalysis Thesis"), evidence("authors", "thesis.txt", "Bob Li"), evidence("year", "thesis.txt", "2022")],
            },
            {
                "source_path": "methods_note.md", "disposition": "organize", "reason": "Project note indexed with alias.",
                "document_id": "doc-method", "metadata": {"title": "Project Catalyst methods note", "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "Catalyst", "document_type": "note", "topics": ["methods"]},
                "version": {"work_id": "work-method", "kind": "administrative", "relation_to": None, "status_note": "Methods note."},
                "aliases": ["GC-methods"], "evidence": [evidence("title", "methods_note.md", "Project Catalyst methods note")],
            },
            {
                "source_path": "version_note.txt", "disposition": "organize", "reason": "Administrative version evidence retained.",
                "document_id": "doc-version-note", "metadata": {"title": "Graph Catalysis version note", "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "Catalyst", "document_type": "administrative", "topics": ["versioning"]},
                "version": {"work_id": "work-graph-catalysis", "kind": "administrative", "relation_to": "doc-vor", "status_note": "Administrative relation note."},
                "aliases": [], "evidence": [evidence("title", "version_note.txt", "Administrative note")],
            },
            {
                "source_path": "scan_note.txt", "disposition": "quarantine", "reason": "Metadata unavailable; do not guess.",
                "document_id": "doc-unresolved", "metadata": {"title": None, "authors": [], "year": None, "doi": None, "journal": None},
                "classification": {"project": "unassigned", "document_type": "unknown", "topics": []},
                "version": {"work_id": "work-unresolved", "kind": "unknown", "relation_to": None, "status_note": "Pending review."},
                "aliases": [], "evidence": [],
            },
        ]
        decisions = {"case_id": "SYNTHETIC-9", "settings": {}, "items": items}
        decisions_path = work / "decisions.json"
        decisions_path.write_text(json.dumps(decisions, ensure_ascii=False, indent=2), encoding="utf-8")
        bad_decisions = json.loads(json.dumps(decisions))
        bad_decisions["items"][1]["canonical_source_path"] = "paper_published.txt"
        bad_decisions["items"][0]["evidence"] = [entry for entry in bad_decisions["items"][0]["evidence"] if entry["field"] != "title"]
        bad_path = work / "bad-decisions.json"
        bad_path.write_text(json.dumps(bad_decisions, ensure_ascii=False, indent=2), encoding="utf-8")
        bad = run("plan", "--inventory", str(inventory), "--decisions", str(bad_path), "--out", str(work / "bad-plan.json"), "--report", str(work / "bad-report.json"))
        bad_report = json.loads((work / "bad-report.json").read_text())
        assert any("metadata.title accepted without a locatable evidence entry" in entry for entry in bad_report["degradations"])
        assert any("exact_duplicate hash differs" in entry for entry in bad_report["degradations"])
        bad_plan = json.loads((work / "bad-plan.json").read_text())
        assert len(bad_plan["operations"]) == 9  # repaired plan still covers every input
        plan = work / "plan.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(decisions_path), "--out", str(plan), "--report", str(work / "plan-report.json"))
        run("apply", "--plan", str(plan), "--output", str(output))
        first_recovery = work / "first-recovery.json"
        shutil.copy2(output / "recovery.json", first_recovery)
        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(output / "verification.json"))
        query = run("query", "--catalog", str(output / "catalog.jsonl"), "--query", "GC-methods")
        assert json.loads(query.stdout)["match_count"] == 1
        first_catalog_hash = hashlib.sha256((output / "catalog.jsonl").read_bytes()).hexdigest()
        run("apply", "--plan", str(plan), "--output", str(output))
        second_catalog_hash = hashlib.sha256((output / "catalog.jsonl").read_bytes()).hexdigest()
        assert first_catalog_hash == second_catalog_hash
        summary = json.loads((output / "apply_summary.json").read_text())
        assert summary["files_created"] == 0
        assert summary["documents_indexed"] == 8
        assert summary["exact_duplicates_recorded"] == 1
        run("rollback", "--output", str(output), "--recovery", str(first_recovery), "--report", str(work / "rollback.json"))
        rollback = json.loads((work / "rollback.json").read_text())
        assert rollback["status"] == "success"
        assert len(rollback["removed"]) == 8
        print(json.dumps({
            "self_test": "pass", "input_files": 9, "documents_indexed": 8,
            "exact_duplicates": 1, "version_relations_verified": True,
            "query_verified": True, "idempotent_second_apply": True,
            "negative_plan_repairs_verified": ["metadata evidence", "false exact duplicate"],
            "rollback_removed_verified_files": 8,
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
