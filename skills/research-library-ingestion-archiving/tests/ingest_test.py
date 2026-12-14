#!/usr/bin/env python3
"""Tests for the ingestion/versioning/archiving extensions (not an official case).

Covers: scan mtime fields, propose bootstrap coverage, metadata-vs-extraction-hint
reconciliation, version chains, provenance, unfinished reporting, deterministic
archive package, and result.json integration.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "research_library.py"


def run(*args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    if completed.returncode != expect:
        raise AssertionError(f"command failed ({completed.returncode} != {expect}): {args}\nSTDOUT={completed.stdout}\nSTDERR={completed.stderr}")
    return completed


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="research-library-ingest-") as tmp:
        root = Path(tmp)
        source = root / "input"
        work = root / "work"
        output = root / "output"
        source.mkdir()
        work.mkdir()
        files = {
            "study_preprint.txt": "Study of X preprint 2021 arXiv:2101.00001 DOI 10.5555/a.1 Alice Smith",
            "study_preprint_copy.txt": "Study of X preprint 2021 arXiv:2101.00001 DOI 10.5555/a.1 Alice Smith",
            "study_vor.txt": "Study of X version of record 2022 DOI 10.5555/a.2 Alice Smith Journal Y",
            "raw_data.csv": "id,value\n1,10\n2,20\n",
        }
        for name, content in files.items():
            (source / name).write_text(content, encoding="utf-8")

        inventory = work / "inventory.json"
        run("scan", "--input", str(source), "--out", str(inventory))
        inv = json.loads(inventory.read_text())
        assert inv["file_count"] == 4
        assert all("mtime_utc" in row for row in inv["files"] if row["kind"] == "file")

        draft = work / "evidence-draft.json"
        run("enrich", "--inventory", str(inventory), "--out", str(draft))
        draft_doc = json.loads(draft.read_text())
        assert draft_doc["documents"] and any("doi" in doc["fields"] for doc in draft_doc["documents"])

        # 1. propose -> coverage-complete bootstrap with all metadata null.
        bootstrap = work / "decisions.json"
        run("propose", "--inventory", str(inventory), "--out", str(bootstrap), "--case-id", "INGEST-TEST", "--report", str(work / "proposal.json"))
        proposal = json.loads(bootstrap.read_text())
        assert len(proposal["items"]) == 4
        dispositions = sorted(item["disposition"] for item in proposal["items"])
        assert dispositions == ["exact_duplicate", "organize", "organize", "organize"]
        assert all(not (item.get("metadata") or {}).get("title") for item in proposal["items"] if item["disposition"] == "organize")

        plan = work / "plan.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(bootstrap), "--out", str(plan), "--report", str(work / "plan-report.json"))
        plan_doc = json.loads(plan.read_text())
        assert len(plan_doc["reconciliation"]["fields"]) == 3 * 5
        assert plan_doc["reconciliation"]["summary"]["accepted"] == 0
        assert plan_doc["reconciliation"]["summary"]["hint_only_rejected"] >= 3
        assert plan_doc["version_chains"]["chains"]

        run("apply", "--plan", str(plan), "--output", str(output))
        unfinished = json.loads((output / "unfinished.json").read_text())
        assert unfinished["status"] == "clear", unfinished
        assert unfinished["unapplied_operations"] == []
        run("archive", "--output", str(output), "--plan", str(plan), "--retention", "10y", "--permission", "team-read")
        archive_summary = json.loads((output / "archive_summary.json").read_text())
        assert archive_summary["status"] == "success", archive_summary
        assert archive_summary["members"] == 3
        assert archive_summary["verified_members"] == 3
        manifest = json.loads((output / "archive_manifest.json").read_text())
        assert manifest["retention"] == "10y" and manifest["permission_scope"] == "team-read"
        with tarfile.open(output / "archive.tar") as tar:
            for member in manifest["members"]:
                assert member["archive_name"] in tar.getnames()
        # deterministic archive: rebuild produces the same bytes
        run("archive", "--output", str(output), "--plan", str(plan), "--retention", "10y", "--permission", "team-read")
        archive_summary_again = json.loads((output / "archive_summary.json").read_text())
        assert archive_summary_again["archive_sha256"] == archive_summary["archive_sha256"]
        # rollback refuses a file whose content changed
        recovery = json.loads((output / "recovery.json").read_text())
        victim = sorted(recovery["created_files"], key=lambda entry: entry["path"])[0]["path"]
        (output / victim).write_text("tampered after apply", encoding="utf-8")
        run("rollback", "--output", str(output), "--recovery", str(output / "recovery.json"), "--report", str(work / "rollback-refusal.json"))
        refusal = json.loads((work / "rollback-refusal.json").read_text())
        assert refusal["status"] == "partial" and any(item["path"] == victim for item in refusal["refused"]), refusal
        assert refusal["removed"], "the untouched files must still be removed"

        # 2. evidence-backed decisions -> accepted reconciliation, version relation.
        evidence = lambda field, quote: {"field": field, "source_path": "study_vor.txt", "locator": "text:line1", "quote": quote}
        doc_by_source = {item["source_path"]: item.get("document_id") for item in proposal["items"]}
        preprint_id = doc_by_source.get("study_preprint.txt")
        items = []
        for item in proposal["items"]:
            source_path = item["source_path"]
            if item["disposition"] == "exact_duplicate":
                items.append(item)
                continue
            entry = dict(item)
            entry["classification"] = {"project": "proj-x", "document_type": "article", "topics": []}
            entry["version"] = {"work_id": "work-study-x" if source_path.startswith("study_") else "work-" + str(entry["document_id"]), "kind": "unknown", "relation_to": None, "status_note": "reviewed"}
            if source_path == "study_vor.txt":
                entry["metadata"] = {"title": "Study of X", "authors": ["Alice Smith"], "year": 2022, "doi": "10.5555/a.2", "journal": "Journal Y"}
                entry["evidence"] = [evidence("title", "Study of X"), evidence("authors", "Alice Smith"), evidence("year", "2022"), evidence("doi", "10.5555/a.2"), evidence("journal", "Journal Y")]
                entry["version"] = {"work_id": "work-study-x", "kind": "version_of_record", "relation_to": preprint_id, "status_note": "reviewed"}
            items.append(entry)
        reviewed = {"case_id": "INGEST-TEST", "settings": {"retention": "permanent", "permission_scope": "public"}, "items": items}
        reviewed_path = work / "decisions-reviewed.json"
        reviewed_path.write_text(json.dumps(reviewed, ensure_ascii=False), encoding="utf-8")
        plan2 = work / "plan2.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(reviewed_path), "--out", str(plan2), "--report", str(work / "plan2-report.json"))
        plan2_doc = json.loads(plan2.read_text())
        assert plan2_doc["reconciliation"]["summary"]["accepted"] == 5
        chains = plan2_doc["version_chains"]["chains"]
        study_chains = [chain for chain in chains if chain["work_id"] == "work-study-x"]
        assert len(study_chains) == 1 and study_chains[0]["member_count"] >= 2

        # 3. result.json integration with the new artifacts.
        output2 = root / "output2"
        run("apply", "--plan", str(plan2), "--output", str(output2))
        run("archive", "--output", str(output2), "--plan", str(plan2))
        run("verify", "--plan", str(plan2), "--output", str(output2), "--report", str(output2 / "verification.json"))
        case_file = work / "case.json"
        case_file.write_text(json.dumps({"case_id": "INGEST-TEST", "searches": ["Study of X", "raw data samples"]}), encoding="utf-8")
        answers = work / "answers.json"
        run("questions", "--case", str(case_file), "--catalog", str(output2 / "catalog.jsonl"), "--out", str(answers))
        auto_answers = json.loads(answers.read_text())
        assert auto_answers["q1"]["matches"], auto_answers
        run("result", "--case", str(case_file), "--plan", str(plan2), "--inventory", str(inventory), "--output", str(output2),
            "--verification", str(output2 / "verification.json"), "--answers", str(answers), "--out", str(output2 / "result.json"))
        run("verify", "--plan", str(plan2), "--output", str(output2), "--report", str(output2 / "verification.json"), "--result", str(output2 / "result.json"))
        result = json.loads((output2 / "result.json").read_text())
        assert result["case_id"] == "INGEST-TEST"
        assert result["status"] == "success", result["status"]
        for key in ("version_chains", "reconciliation", "unfinished", "provenance", "archive_manifest"):
            assert key in result["result"]
        assert result["result"]["reconciliation_summary"]["accepted"] == 5
        provenance = json.loads((output2 / "provenance.json").read_text())
        assert provenance["inventory_fingerprint"] and provenance["plan_fingerprint"]
        assert sorted(entry["source_path"] for entry in provenance["entries"]) == sorted(row["source_path"] for row in inv["files"])

        print(json.dumps({
            "ingest_test": "pass",
            "propose_coverage": 4,
            "reconciliation_records": len(plan_doc["reconciliation"]["fields"]),
            "accepted_after_evidence": 5,
            "version_chains": len(chains),
            "archive_verified_members": archive_summary["verified_members"],
            "archive_tar_sha256": hashlib.sha256((output / "archive.tar").read_bytes()).hexdigest()[:16],
            "unfinished_status": unfinished["status"],
            "result_status": result["status"],
            "auto_answered": sum(1 for answer in auto_answers.values() if answer["matches"]),
        }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
