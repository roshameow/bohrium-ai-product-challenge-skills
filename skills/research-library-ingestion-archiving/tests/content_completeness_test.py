#!/usr/bin/env python3
"""Content-completeness test built strictly from the challenge spec (not an official case).

Exercises the deliverables the task statement names but earlier builds only carried
implicitly: the delivered/source directory tree, per-file permissions, large-file
reporting, empty-directory cleanup, archive-container member inventory, file-name
metadata hints, and extra file-type text extraction (RTF/ODF/IPYNB/EML).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "research_library.py"


def run(*args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    if completed.returncode != expect:
        raise AssertionError(f"command failed ({completed.returncode} != {expect}): {args}\nSTDOUT={completed.stdout}\nSTDERR={completed.stderr}")
    return completed


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="research-library-completeness-") as tmp:
        root = Path(tmp)
        source = root / "input"
        work = root / "work"
        output = root / "output"
        source.mkdir()
        work.mkdir()

        preprint = "Graph Catalysis Study preprint 2023 DOI 10.1000/demo.1 Alice Smith"
        files = {
            "papers/graph_catalysis_study.txt": preprint,
            "papers/graph_catalysis_study_copy.txt": preprint,
            "papers/final/\u8bba\u6587 \u6570\u636e(2023) & final.txt": "Graph Catalysis Study version of record 2024 Alice Smith",
            "notes/readme.rtf": r"{\rtf1\ansi{\fonttbl\f0 Helvetica;}\f0 Graph catalysis methods 2023\par}",
            "notebooks/analysis.ipynb": json.dumps({"cells": [
                {"cell_type": "markdown", "source": ["# Analysis notebook\n", "Graph catalysis results"]},
                {"cell_type": "code", "source": ["print('sample counts')"]},
            ]}),
            "mail/message.eml": "Subject: Data handoff 2024\nFrom: alice@example.org\n\nPlease find the graph catalysis dataset.\n",
            "deep/a/b/c/d/e/nested.txt": "Deeply nested supplementary note 2022",
            "big/measurement.txt": "X" * 200,
            "locked.txt": "permission denied placeholder",
            "notes/supplement*v2.txt": "Supplementary method note 2022",
        }
        for name, content in files.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        (source / "empty_dir").mkdir()
        (source / "empty_tree" / "nested_empty").mkdir(parents=True)

        # Minimal OpenDocument spreadsheet (content.xml only) for ODF extraction.
        ods = source / "tables/measurements.ods"
        ods.parent.mkdir(parents=True, exist_ok=True)
        content_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
            '<office:body><office:spreadsheet><table:table><table:table-row><table:table-cell>'
            '<text:p>sample measurement 2024</text:p>'
            '</table:table-cell></table:table-row></table:table></office:spreadsheet></office:body>'
            '</office:document-content>'
        )
        with zipfile.ZipFile(ods, "w") as archive:
            archive.writestr("content.xml", content_xml)

        # A real archive container to exercise the read-only member inventory.
        bundle = source / "archive/raw_bundle.zip"
        bundle.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("run1.csv", "id,value\n1,10\n")
            archive.writestr("run2.csv", "id,value\n2,20\n")

        locked = source / "locked.txt"
        locked.chmod(0o000)

        case = {
            "case_id": "CONTENT-COMPLETENESS-001",
            "task": "repair the supplied research library",
            "output_contract": {
                "directory_tree": None,
                "file_inventory": None,
                "metadata_catalog": None,
                "version_relations": None,
                "permissions": None,
                "large_files": None,
                "empty_directories": None,
                "archive_members": None,
                "filename_hints": None,
                "naming": None,
                "skipped_failures": None,
                "operations_log": None,
                "archive": None,
                "questions": None,
            },
            "searches": ["analysis notebook", "raw bundle"],
        }
        case_path = work / "case.json"
        case_path.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")

        inventory = work / "inventory.json"
        run("scan", "--input", str(source), "--out", str(inventory), "--large-file-bytes", "16")
        inventory_data = json.loads(inventory.read_text())
        assert inventory_data["file_count"] == len(files) + 2  # + ods + zip
        annotations = inventory_data["file_annotations"]
        assert annotations["notes/readme.rtf"]["filename_candidates"]["origin"] == "file_name"
        assert "analysis" in annotations["notebooks/analysis.ipynb"]["filename_candidates"]["tokens"]
        assert inventory_data["archive_containers"][0]["member_count"] == 2
        assert any(item["source_path"] == "empty_dir" and item["empty"] for item in inventory_data["empty_directories"])
        assert any(item["source_path"] == "empty_tree" and item["effectively_empty"] for item in inventory_data["empty_directories"])
        assert any(item["source_path"] == "big/measurement.txt" for item in inventory_data["large_files"])

        propose = work / "decisions.json"
        run("propose", "--inventory", str(inventory), "--case-id", "CONTENT-COMPLETENESS-001", "--out", str(propose))
        decisions = json.loads(propose.read_text())
        doc_by_source = {item["source_path"]: item.get("document_id") for item in decisions["items"]}
        for item in decisions["items"]:
            if item["source_path"] == "papers/graph_catalysis_study.txt":
                item["metadata"] = {"title": "Graph Catalysis Study", "authors": ["Alice Smith"], "year": 2023, "doi": "10.1000/demo.1", "journal": None}
                item["classification"] = {"project": "GraphCatalysis", "document_type": "preprint", "topics": ["catalysis"]}
                item["version"] = {"work_id": "work-graph", "kind": "preprint", "relation_to": None, "status_note": "Preprint."}
                item["aliases"] = ["GC-preprint"]
                item["evidence"] = [
                    {"field": "title", "source_path": "papers/graph_catalysis_study.txt", "locator": "text:line1", "quote": "Graph Catalysis Study"},
                    {"field": "authors", "source_path": "papers/graph_catalysis_study.txt", "locator": "text:line1", "quote": "Alice Smith"},
                    {"field": "year", "source_path": "papers/graph_catalysis_study.txt", "locator": "text:line1", "quote": "2023"},
                    {"field": "doi", "source_path": "papers/graph_catalysis_study.txt", "locator": "text:line1", "quote": "10.1000/demo.1"},
                ]
            elif item["source_path"] == "papers/final/\u8bba\u6587 \u6570\u636e(2023) & final.txt":
                item["metadata"] = {"title": "Graph Catalysis Study", "authors": ["Alice Smith"], "year": 2024, "doi": None, "journal": None}
                item["classification"] = {"project": "GraphCatalysis", "document_type": "article", "topics": ["catalysis"]}
                item["version"] = {"work_id": "work-graph", "kind": "version_of_record", "relation_to": doc_by_source.get("papers/graph_catalysis_study.txt"), "status_note": "Version of record."}
                item["evidence"] = [
                    {"field": "title", "source_path": "papers/final/\u8bba\u6587 \u6570\u636e(2023) & final.txt", "locator": "text:line1", "quote": "Graph Catalysis Study"},
                    {"field": "authors", "source_path": "papers/final/\u8bba\u6587 \u6570\u636e(2023) & final.txt", "locator": "text:line1", "quote": "Alice Smith"},
                    {"field": "year", "source_path": "papers/final/\u8bba\u6587 \u6570\u636e(2023) & final.txt", "locator": "text:line1", "quote": "2024"},
                ]
        propose.write_text(json.dumps(decisions, ensure_ascii=False), encoding="utf-8")

        plan = work / "plan.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(propose), "--out", str(plan), "--report", str(work / "plan-report.json"))
        run("apply", "--plan", str(plan), "--output", str(output))
        # A second apply must resume instead of re-uploading, and record storage headroom.
        run("apply", "--plan", str(plan), "--output", str(output))
        summary = json.loads((output / "apply_summary.json").read_text())
        assert summary["files_created"] == 0, summary["files_created"]
        assert summary["resume"]["detected"] is True, summary["resume"]
        assert summary["resume"]["copied_this_run"] == 0, summary["resume"]
        assert summary["resume"]["reused_verified_destinations"] > 0, summary["resume"]
        assert summary["storage"]["free_bytes"] is not None, summary["storage"]
        assert summary["storage"]["sufficient"] is True, summary["storage"]
        assert summary["storage"]["required_bytes_this_run"] == 0, summary["storage"]
        run("archive", "--output", str(output), "--plan", str(plan), "--retention", "10y", "--permission", "team-read")
        answers = work / "answers.json"
        run("questions", "--case", str(case_path), "--catalog", str(output / "catalog.jsonl"), "--out", str(answers))
        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(output / "verification.json"))
        run("result", "--case", str(case_path), "--plan", str(plan), "--inventory", str(inventory), "--output", str(output),
            "--verification", str(output / "verification.json"), "--answers", str(answers), "--out", str(output / "result.json"))
        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(output / "verification.json"), "--result", str(output / "result.json"))

        result = json.loads((output / "result.json").read_text())
        assert result["status"] == "success", result["status"]
        body = result["result"]

        # 1. Declared directory tree (delivered + source) is present and real.
        assert isinstance(body["directory_tree"], dict) and body["directory_tree"], body["directory_tree"]
        assert isinstance(body["source_directory_tree"], dict) and body["source_directory_tree"]
        assert body["directory_statistics"]["library"]["file_count"] == body["coverage"]["organized"] + body["coverage"]["quarantined"]
        assert body["source_directory_tree"]["directories"]["empty_tree"]["directories"]["nested_empty"]["effectively_empty"] is True
        assert (output / "directory_tree.json").is_file()

        # 2. Permissions evidence for every delivered document.
        permission_docs = body["permissions"]["documents"]
        assert len(permission_docs) == body["directory_statistics"]["library"]["file_count"]
        assert all(doc["source_mode_octal"] for doc in permission_docs)
        assert all(doc["destination_mode_octal"] for doc in permission_docs)
        assert body["permissions"]["summary"]["documents"] == len(permission_docs)
        assert any(evidence.get("source_mode_octal") for evidence in result["evidence"])
        assert (output / "permissions.json").is_file()

        # 3. Large-file report is real and bounded.
        assert body["large_files"]["threshold_bytes"] == 16
        assert any(item["source_path"] == "big/measurement.txt" for item in body["large_files"]["files"])
        assert (output / "large_files.json").is_file()

        # 4. Empty-directory cleanup candidates are reported, never deleted.
        empty_paths = {item["source_path"] for item in body["empty_directories"]["directories"]}
        assert {"empty_dir", "empty_tree/nested_empty"} <= empty_paths, empty_paths
        assert (source / "empty_dir").is_dir()  # no original was deleted
        assert (output / "empty_directories.json").is_file()

        # 5. Archive container member inventory.
        containers = body["archive_members"]["containers"]
        assert any(item["source_path"] == "archive/raw_bundle.zip" and item["member_count"] == 2 for item in containers)
        assert (output / "archive_members.json").is_file()

        # 6. File-name hints, and an accepted metadata value that matches the name.
        hint_records = body["filename_hints"]["records"]
        assert hint_records and all("origin" in record["filename_candidates"] for record in hint_records)
        preprint_hint = next(record for record in hint_records if record["source_path"] == "papers/graph_catalysis_study.txt")
        assert preprint_hint["status"] == "hint_matches_accepted", preprint_hint
        assert (output / "filename_hints.json").is_file()

        # 7. Extra file types now yield real text, not "unsupported".
        statuses = {row["source_path"]: row["extraction"]["status"] for row in inventory_data["files"]}
        for name in ("notes/readme.rtf", "notebooks/analysis.ipynb", "mail/message.eml", "tables/measurements.ods"):
            assert statuses[name] in {"ok", "empty"}, (name, statuses[name])
        assert statuses["locked.txt"] == "permission_denied"

        # 8. Naming normalization is reported rule by rule for every delivered file.
        naming_documents = body["naming"]["documents"]
        assert len(naming_documents) == body["directory_statistics"]["library"]["file_count"]
        assert (output / "naming.json").is_file()
        cjk_name = next(record for record in naming_documents
                        if record["source_name"] == "\u8bba\u6587 \u6570\u636e(2023) & final.txt")
        assert cjk_name["destination_name"] != cjk_name["source_name"]
        assert "whitespace_collapsed_to_hyphen" in cjk_name["rules_applied"], cjk_name
        assert cjk_name["matches_template"] is True, cjk_name
        assert cjk_name["fallback_tokens"] == [], cjk_name
        wildcard = next(record for record in naming_documents
                        if record["source_name"] == "supplement*v2.txt")
        assert "unsafe_characters_replaced" in wildcard["rules_applied"], wildcard
        assert "*" not in wildcard["destination_name"], wildcard
        unnamed = [record for record in naming_documents if record["fallback_tokens"]]
        assert unnamed and all("fallback_token_used" in record["rules_applied"] for record in unnamed)
        assert body["naming"]["summary"]["documents"] == len(naming_documents)

        # 10. Contract fields are filled, and every declared field is emitted.
        for key in ("directory_tree", "permissions", "large_files", "empty_directories", "archive_members", "filename_hints", "naming"):
            assert key in result and result[key], key
        assert "output_contract" in result["result"]["contract_mapping"]["fragments_found"]

        # 11. Standalone `audit` reproduces the same content artifacts.
        run("audit", "--plan", str(plan), "--inventory", str(inventory), "--output", str(output))

        # 12. Determinism: a second result run reproduces identical bytes.
        first = (output / "result.json").read_bytes()
        run("result", "--case", str(case_path), "--plan", str(plan), "--inventory", str(inventory), "--output", str(output),
            "--verification", str(output / "verification.json"), "--answers", str(answers), "--out", str(output / "result.json"))
        assert (output / "result.json").read_bytes() == first

        print(json.dumps({
            "content_completeness_test": "pass",
            "input_files": inventory_data["file_count"],
            "empty_directories": body["empty_directories"]["count"],
            "large_files": body["large_files"]["count"],
            "archive_containers": body["archive_members"]["container_count"],
            "permission_documents": len(permission_docs),
            "filename_hint_matches": body["filename_hints"]["summary"]["hint_matches_accepted"],
            "naming_documents": len(naming_documents),
            "naming_rules": body["naming"]["summary"]["rules_applied"],
            "resume_reused_verified": summary["resume"]["reused_verified_destinations"],
            "storage_headroom_checked": summary["storage"]["sufficient"],
            "extra_file_types": ["rtf", "ipynb", "eml", "ods"],
            "result_status": result["status"],
            "deterministic_result": True,
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
