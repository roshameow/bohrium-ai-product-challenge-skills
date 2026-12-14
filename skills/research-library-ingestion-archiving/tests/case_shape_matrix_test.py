#!/usr/bin/env python3
"""Case-shape matrix for research_library.py (synthetic, not official cases).

The official fixed cases are hidden, so this matrix exercises the input shapes
most likely to break the runtime pipeline: flat/nested/array/rubric
output_contracts, case_id in different places, mixed and hostile file libraries,
duplicate/version/alias edges, metadata edges, and question/no-question cases.

Every case runs the full pipeline:
  scan -> propose -> [decision review] -> plan -> apply -> archive
       -> questions -> verify -> result -> verify --result
and asserts that the pipeline never crashes, never invents data, keeps the
contract satisfied, and reports unfinished work honestly.

Standard library only. No network. Temporary libraries are deleted on exit.
"""
from __future__ import annotations

import json
import os
import shutil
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


def make_docx_bytes(text: str) -> bytes:
    import io
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buffer.getvalue()


def make_xlsx_bytes(text: str) -> bytes:
    import io
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            "<sst xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            f"<si><t>{text}</t></si></sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            "<sheetData><row r=\"1\"><c r=\"A1\" t=\"s\"><v>0</v></c></row></sheetData></worksheet>",
        )
    return buffer.getvalue()


def make_docx(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "word/document.xml",
            "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )


def make_xlsx(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            "<sst xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            f"<si><t>{text}</t></si></sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            "<sheetData><row r=\"1\"><c r=\"A1\" t=\"s\"><v>0</v></c></row></sheetData></worksheet>",
        )


def materialize(root: Path, files: dict[str, object], symlinks: dict[str, str] | None = None, modes: dict[str, int] | None = None) -> None:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(str(content), encoding="utf-8")
    for rel, target in (symlinks or {}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            path.unlink()
        os.symlink(target, path)
    for rel, mode in (modes or {}).items():
        os.chmod(root / rel, mode)


def pipeline(root: Path, name: str, files: dict[str, object], case_obj: dict, *, symlinks=None, modes=None, mutate=None,
             run_archive=True, extra_queries=None) -> dict:
    source = root / "input"
    work = root / "work"
    output = root / "output"
    source.mkdir()
    work.mkdir()
    materialize(source, files, symlinks, modes)

    case_path = work / "case.json"
    case_path.write_text(json.dumps(case_obj, ensure_ascii=False), encoding="utf-8")

    inventory = work / "inventory.json"
    run("scan", "--input", str(source), "--out", str(inventory))
    inv = json.loads(inventory.read_text(encoding="utf-8"))

    decisions = work / "decisions.json"
    run("propose", "--inventory", str(inventory), "--out", str(decisions), "--report", str(work / "proposal.json"))
    if mutate:
        payload = json.loads(decisions.read_text(encoding="utf-8"))
        mutate(payload, inv)
        decisions.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    plan = work / "plan.json"
    plan_report = work / "plan-report.json"
    run("plan", "--inventory", str(inventory), "--decisions", str(decisions), "--out", str(plan), "--report", str(plan_report))
    plan_doc = json.loads(plan.read_text(encoding="utf-8"))

    run("apply", "--plan", str(plan), "--output", str(output))
    if run_archive:
        run("archive", "--output", str(output), "--plan", str(plan), "--retention", "10y", "--permission", "team-read")
    answers = work / "answers.json"
    run("questions", "--case", str(case_path), "--catalog", str(output / "catalog.jsonl"), "--out", str(answers))
    verification = output / "verification.json"
    run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification))
    result_path = output / "result.json"
    run(
        "result", "--case", str(case_path), "--plan", str(plan), "--output", str(output),
        "--verification", str(verification), "--inventory", str(inventory), "--answers", str(answers),
        "--out", str(result_path),
    )
    run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification), "--result", str(result_path))

    result = json.loads(result_path.read_text(encoding="utf-8"))
    catalog = [json.loads(line) for line in (output / "catalog.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    observations = {
        "case": name,
        "input_files": inv["file_count"],
        "documents": len(catalog),
        "status": result["status"],
        "case_id": result["case_id"],
        "coverage": result["result"]["coverage"],
        "questions_required": bool(result["result"].get("questions_required")),
    }
    observations["_result"] = result
    observations["_plan"] = plan_doc
    observations["_answers"] = json.loads(answers.read_text(encoding="utf-8"))
    observations["_output"] = output
    observations["_inv"] = inv
    observations["_catalog"] = catalog
    observations["_query"] = None
    if extra_queries:
        query_receipts = []
        for terms in extra_queries:
            receipt = run("query", "--catalog", str(output / "catalog.jsonl"), "--query", terms, "--match", "any")
            query_receipts.append(json.loads(receipt.stdout))
        observations["_query"] = query_receipts
    return observations


# ---------------------------------------------------------------------------
# Contract-shape cases
# ---------------------------------------------------------------------------

def case_flat_contract(root: Path) -> dict:
    files = {
        "alpha.txt": "Alpha study 2021 DOI 10.1000/alpha.1\n",
        "beta.txt": "Beta dataset 2022\n",
    }
    case = {
        "case_id": "FLAT-001",
        "output_contract": {
            "case_id": "",
            "directory_tree": {},
            "file_inventory": [],
            "metadata_catalog": [],
            "version_relations": [],
            "operations_log": [],
            "skipped_failures": [],
            "status": "",
        },
    }
    obs = pipeline(root, "flat_contract", files, case)
    result = obs["_result"]
    assert obs["case_id"] == "FLAT-001"
    for key in ("directory_tree", "file_inventory", "metadata_catalog", "version_relations", "operations_log", "skipped_failures"):
        assert key in result, f"flat contract field {key} missing"
    for key in ("directory_tree", "file_inventory", "metadata_catalog", "operations_log"):
        assert result[key], f"flat contract field {key} was not filled from real data"
    assert result["skipped_failures"] == []
    assert isinstance(result["directory_tree"], dict) and result["directory_tree"]
    assert result["status"] in {"success", "partial"}
    return obs


def case_nested_contract(root: Path) -> dict:
    files = {"note.md": "Nested contract note\n", "data.csv": "a,b\n1,2\n"}
    case = {
        "task": {"spec": {"output_contract": {"required_fields": ["case_id", "files", "versions", "operations", "status"]}}},
        "meta": {"case_id": "NESTED-002"},
    }
    obs = pipeline(root, "nested_contract", files, case)
    result = obs["_result"]
    assert obs["case_id"] == "NESTED-002", obs["case_id"]
    for key in ("files", "versions", "operations"):
        assert key in result and result[key], f"declared field {key} missing/empty"
    assert result["case_id"] == "NESTED-002"
    return obs


def case_nested_object_contract(root: Path) -> dict:
    files = {"study.txt": "Study of graphs 2020 DOI 10.1000/g.1\n"}
    case = {
        "id": "OBJ-003",
        "output_contract": {
            "deliverables": {
                "directory_tree": {"root": ""},
                "metadata": [],
                "archive": {},
            },
            "versions": {"chains": []},
            "unknown_nested": {"keep": "me", "deeper": {"a": 1}},
        },
    }
    obs = pipeline(root, "nested_object_contract", files, case)
    result = obs["_result"]
    assert result["unknown_nested"] == {"keep": "me", "deeper": {"a": 1}}, result.get("unknown_nested")
    assert result["deliverables"]["directory_tree"] and isinstance(result["deliverables"]["directory_tree"], dict)
    assert result["deliverables"]["metadata"]
    assert result["versions"]["chains"] is not None
    return obs


def case_list_contract(root: Path) -> dict:
    files = {"m.txt": "List contract material\n"}
    case = {
        "case_id": "LIST-004",
        "output_contract": ["case_id", "directory_tree", "file_inventory", "metadata_catalog", "evidence", "status", "bespoke_kpi"],
    }
    obs = pipeline(root, "list_contract", files, case)
    result = obs["_result"]
    for key in ("directory_tree", "file_inventory", "metadata_catalog"):
        assert key in result and result[key], f"list-declared field {key} missing/empty"
    assert result["case_id"] == "LIST-004"
    # Unknown declared fields are emitted as null and recorded, never guessed.
    assert "bespoke_kpi" in result and result["bespoke_kpi"] is None
    assert "bespoke_kpi" in result["result"]["contract_mapping"]["unmapped_fields"]
    return obs


def case_rubric_contract(root: Path) -> dict:
    files = {"r.txt": "Rubric contract material\n"}
    case = {
        "id": "RUB-005",
        "output_contract": [
            {"id": "R01", "criterion": "All files accounted for", "weight": 10},
            {"id": "R02", "criterion": "Version relations preserved", "weight": 5},
        ],
        "rubric": [
            {"id": "R01", "text": "All files accounted for"},
            {"id": "R02", "text": "Version relations preserved"},
        ],
        "checklist": ["Keep wording", "Do not drop fields"],
    }
    obs = pipeline(root, "rubric_contract", files, case)
    result = obs["_result"]
    assert result["rubric"][0]["id"] == "R01"
    assert result["checklist"][0] == "Keep wording"
    assert isinstance(result["output_contract"], list) and len(result["output_contract"]) == 2
    return obs


def case_meta_only_id(root: Path) -> dict:
    files = {"x.txt": "Meta id only\n"}
    case = {"meta": {"challenge_id": "META-006"}, "output_contract": {"files": []}}
    obs = pipeline(root, "meta_only_id", files, case)
    assert obs["case_id"] == "META-006", obs["case_id"]
    return obs


def case_nested_id_over_weak_top_id(root: Path) -> dict:
    files = {"y.txt": "Nested strong id\n"}
    case = {"id": 42, "meta": {"case_id": "STRONG-017"}, "output_contract": {"files": []}}
    obs = pipeline(root, "nested_id_over_weak_top_id", files, case)
    assert obs["case_id"] == "STRONG-017", obs["case_id"]
    return obs


def case_contract_only_id(root: Path) -> dict:
    files = {"z.txt": "Contract-only id\n"}
    case = {"output_contract": {"case_id": "CONTRACT-018", "files": []}}
    obs = pipeline(root, "contract_only_id", files, case)
    assert obs["case_id"] == "CONTRACT-018", obs["case_id"]
    return obs


# ---------------------------------------------------------------------------
# Library-content cases
# ---------------------------------------------------------------------------

def case_mixed_formats(root: Path) -> dict:
    files = {
        "pdfs/report.pdf": b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n",
        "pdfs/scan_only.pdf": b"%PDF-1.4\nstream\nBT (rendered page only) ET\nendstream\n%%EOF\n",
        "docs/notes.docx": make_docx_bytes("DOCX note 2022 DOI 10.1000/docx.1"),
        "sheets/data.xlsx": make_xlsx_bytes("XLSX sheet value"),
        "tables/table.csv": "id,value\n1,10\n2,20\n",
        "data/config.json": '{"project": "cjk", "ok": true}\n',
        "texts/plain.txt": "Plain text evidence DOI 10.1000/plain.1\n",
        "empty/zero.txt": b"",
        "科研 资料/分析 报告 v2.txt": "中文科研资料 数据分析 2023\n",
        "weird/my file (1) & [draft].txt": "Special characters in filename\n",
    }
    case = {"case_id": "MIX-007", "output_contract": {"files": [], "metadata": [], "skipped": []}}
    obs = pipeline(root, "mixed_formats", files, case)
    result = obs["_result"]
    assert obs["input_files"] == 10
    # zero-byte and unreadable-by-parser files must still be accounted for.
    assert result["result"]["coverage"]["input_files"] == 10
    assert result["result"]["coverage"]["accounted_files"] == 10
    statuses = {row["extraction"].get("status") for row in obs["_inv"]["files"] if row.get("kind") == "file"}
    assert "permission_denied" not in statuses
    return obs


def case_deep_nested_many(root: Path) -> dict:
    files: dict[str, object] = {}
    for index in range(12):
        files[f"level1/level2/level3/level4/level5/level6/level7/doc_{index:02d}.txt"] = f"deep document {index} DOI 10.1000/deep.{index}\n"
    files["level1/level2/level3/level4/level5/level6/level7/image_only.pdf"] = b"%PDF-1.4\nstream\nBT ET\nendstream\n%%EOF\n"
    symlinks = {"broken_link.txt": "/nonexistent/target/does/not/exist.txt"}
    case = {"case_id": "DEEP-008", "output_contract": {"files": [], "tree": {}, "skipped": []}}
    obs = pipeline(root, "deep_nested_many", files, case, symlinks=symlinks)
    result = obs["_result"]
    assert obs["input_files"] == 14  # 13 files + 1 symlink row
    assert result["result"]["coverage"]["input_files"] == 14
    assert result["result"]["coverage"]["accounted_files"] == 14
    skipped = [row["source_path"] for row in obs["_inv"]["files"] if row["kind"] == "symlink"]
    assert skipped == ["broken_link.txt"]
    assert obs["case_id"] == "DEEP-008"
    return obs


def case_duplicates(root: Path) -> dict:
    body = "Duplicate content DOI 10.1000/dup.1\n"
    files = {
        "original.txt": body,
        "copy_a/renamed_backup.txt": body,
        "copy_b/another name.txt": body,
        "distinct.txt": "Distinct content\n",
    }
    case = {"case_id": "DUP-009", "output_contract": {"duplicates": [], "files": []}}
    obs = pipeline(root, "duplicates", files, case)
    result = obs["_result"]
    assert result["result"]["coverage"]["exact_duplicates"] == 2, result["result"]["coverage"]
    assert len(result["duplicates"]) == 2
    return obs


def case_same_name_diff_content(root: Path) -> dict:
    files = {
        "a/report.txt": "Version A of the report 2021\n",
        "b/report.txt": "Version B of the report 2022 completely different\n",
    }
    case = {"case_id": "SAME-010", "output_contract": {"files": [], "operations": []}}

    def mutate(payload, inv):
        for item in payload["items"]:
            if item["disposition"] != "organize":
                continue
            item["metadata"] = {"title": "Shared Report", "authors": [], "year": None, "doi": None, "journal": None}
            item["classification"] = {"project": "proj", "document_type": "article", "topics": []}
            item["version"] = {"work_id": "work-shared", "kind": "unknown", "relation_to": None, "status_note": "reviewed"}
            item["evidence"] = [{"field": "title", "source_path": item["source_path"], "locator": "filename", "quote": "Shared Report"}]

    obs = pipeline(root, "same_name_diff_content", files, case, mutate=mutate)
    result = obs["_result"]
    destinations = [row["destination_path"] for row in obs["_catalog"]]
    assert len(destinations) == 2, destinations
    assert len(set(destinations)) == 2, f"same-name conflict overwrote a file: {destinations}"
    assert result["result"]["coverage"]["organized"] == 2
    return obs


def case_version_edges(root: Path) -> dict:
    files = {
        "admin/version_notes.txt": "The preprint supersedes the earlier draft; keep both. Alias: GC-methods\n",
        "graph_draft.txt": "Graph methods draft 2019\n",
        "graph_preprint.txt": "Graph methods preprint 2021 DOI 10.1000/gc.1\n",
        "quarantined/scan_note.txt": "Scanned reference; metadata unavailable\n",
        "shared/report.txt": "Shared copy content\n",
        "mirror/report.txt": "Shared copy content\n",
    }
    case = {"case_id": "VER-011", "output_contract": {"versions": [], "operations": [], "skipped": []}}

    def mutate(payload, inv):
        ids = {item["source_path"]: item.get("document_id") for item in payload["items"]}
        for item in payload["items"]:
            source = item["source_path"]
            if item["disposition"] != "organize":
                continue
            if source == "graph_preprint.txt":
                item["metadata"] = {"title": "Graph Methods", "authors": ["Alice"], "year": 2021, "doi": "10.1000/gc.1", "journal": None}
                item["classification"] = {"project": "graphs", "document_type": "preprint", "topics": ["graphs"]}
                item["version"] = {"work_id": "work-graph", "kind": "preprint", "relation_to": None, "status_note": "preprint"}
                item["aliases"] = ["GC-methods", "GraphMethods"]
                item["evidence"] = [
                    {"field": "title", "source_path": source, "locator": "text:line1", "quote": "Graph Methods"},
                    {"field": "authors", "source_path": source, "locator": "text:line1", "quote": "Alice"},
                    {"field": "year", "source_path": source, "locator": "text:line1", "quote": "2021"},
                    {"field": "doi", "source_path": source, "locator": "text:line1", "quote": "10.1000/gc.1"},
                ]
            elif source == "graph_draft.txt":
                item["metadata"] = {"title": "Graph Methods Draft", "authors": [], "year": 2019, "doi": None, "journal": None}
                item["classification"] = {"project": "graphs", "document_type": "preprint", "topics": ["graphs"]}
                # Admin note says the preprint supersedes the draft, contradicting mtime order.
                item["version"] = {"work_id": "work-graph", "kind": "preprint", "relation_to": ids.get("graph_preprint.txt"), "status_note": "superseded by preprint per admin note"}
                item["evidence"] = [
                    {"field": "title", "source_path": source, "locator": "text:line1", "quote": "Graph Methods Draft"},
                    {"field": "year", "source_path": source, "locator": "text:line1", "quote": "2019"},
                ]
            elif source == "quarantined/scan_note.txt":
                item["disposition"] = "quarantine"
                item["reason"] = "Metadata unavailable; referenced by the administrative note but not answerable."
                item["metadata"] = {"title": None, "authors": [], "year": None, "doi": None, "journal": None}
                item["classification"] = {"project": "unassigned", "document_type": "unknown", "topics": []}
                item["version"] = {"work_id": "work-scan", "kind": "unknown", "relation_to": None, "status_note": "pending review"}
                item["evidence"] = []

    obs = pipeline(root, "version_edges", files, case, mutate=mutate, extra_queries=["GC-methods"])
    result = obs["_result"]
    chains = obs["_plan"]["version_chains"]["chains"]
    graph_chains = [chain for chain in chains if chain["work_id"] == "work-graph"]
    assert graph_chains and graph_chains[0]["member_count"] >= 2, chains
    assert any(node.get("relation_to") for chain in graph_chains for node in chain["nodes"])
    assert result["result"]["coverage"]["quarantined"] == 1
    assert result["status"] == "success", result["status"]
    assert "quarantined" in result["result"]["delivery_note"]
    assert any("Quarantined" in item.get("issue", "") for item in result["uncertainties"])
    assert obs["_query"][0]["match_count"] >= 1  # alias resolves
    return obs


def case_metadata_edges(root: Path) -> dict:
    files = {
        "conflict.txt": "Conflicting evidence: real DOI 10.1000/real.1, fake DOI 10.1000/fake.9\n",
        "corrupt.pdf": b"%PDF-1.4\nthis is not a valid pdf body at all\n",
        "locked.txt": "permission denied content\n",
        "nometa.txt": "No metadata anywhere in this file\n",
    }
    case = {"case_id": "META-012", "output_contract": {"files": [], "skipped": [], "uncertainties": []}}
    modes = {"locked.txt": 0o000}

    def mutate(payload, inv):
        for item in payload["items"]:
            if item["source_path"] == "conflict.txt" and item["disposition"] == "organize":
                item["metadata"] = {"title": "Conflicting Evidence", "authors": [], "year": None, "doi": "10.1000/real.1", "journal": None}
                item["classification"] = {"project": "meta", "document_type": "article", "topics": []}
                item["version"] = {"work_id": "work-conflict", "kind": "unknown", "relation_to": None, "status_note": "reviewed"}
                item["evidence"] = [
                    {"field": "title", "source_path": "conflict.txt", "locator": "text:line1", "quote": "Conflicting Evidence"},
                    {"field": "doi", "source_path": "conflict.txt", "locator": "text:line1", "quote": "10.1000/real.1"},
                ]

    try:
        obs = pipeline(root, "metadata_edges", files, case, modes=modes, mutate=mutate)
    finally:
        try:
            os.chmod(root / "input" / "locked.txt", 0o600)
        except OSError:
            pass
    result = obs["_result"]
    skipped = [row["source_path"] for row in obs["_inv"]["files"] if row.get("sha256") is None]
    assert "locked.txt" in skipped, skipped
    recon = obs["_plan"]["reconciliation"]["fields"]
    conflict = [record for record in recon if record.get("source_path") == "conflict.txt" and record.get("field") == "doi"]
    assert conflict and conflict[0]["accepted_value"] == "10.1000/real.1", conflict
    if conflict[0].get("hint_values"):
        assert "10.1000/fake.9" in conflict[0]["hint_values"] or "10.1000/fake.9" in json.dumps(conflict[0]["hint_values"])
    assert obs["case_id"] == "META-012"
    return obs


# ---------------------------------------------------------------------------
# Question cases
# ---------------------------------------------------------------------------

def case_no_questions(root: Path) -> dict:
    files = {"plain.txt": "No question case\n", "other.txt": "Another file\n"}
    case = {"case_id": "QNONE-013", "output_contract": {"files": [], "answers": []}}
    obs = pipeline(root, "no_questions", files, case)
    result = obs["_result"]
    assert result["result"]["questions_required"] is False
    assert result["status"] == "success", result["status"]
    assert not any(item.get("source_path") == "answers.json" for item in result["uncertainties"])
    return obs


def case_several_questions(root: Path) -> dict:
    files = {
        "study_x.txt": "Study X methods and results 2021\n",
        "data_y.csv": "sample,value\nA,1\n",
    }
    case = {
        "case_id": "QMANY-014",
        "searches": ["Study X methods", "data Y samples"],
        "output_contract": {"answers": []},
    }
    obs = pipeline(root, "several_questions", files, case)
    answers = obs["_answers"]
    assert answers["q1"]["matches"] and answers["q2"]["matches"], answers
    obs["_result"]["status"]
    return obs


def case_unanswerable_question(root: Path) -> dict:
    files = {"alpha.txt": "Alpha only\n"}
    case = {
        "case_id": "QREF-015",
        "questions": ["What is the quantum yield of the absent chromophore?"],
        "output_contract": {"answers": []},
    }
    obs = pipeline(root, "unanswerable_question", files, case)
    answers = obs["_answers"]
    assert answers["q1"]["status"] == "no_catalog_match", answers
    assert answers["q1"]["match_count"] == 0
    assert answers["q1"]["query_terms"], answers
    uncertainties = " ".join(item.get("issue", "") for item in obs["_result"]["uncertainties"])
    assert "refused honestly" in uncertainties or "no catalog match" in uncertainties
    return obs


def case_apply_isolation(root: Path) -> dict:
    """One source removed and one changed after planning must not abort the batch."""
    source = root / "input"
    work = root / "work"
    output = root / "output"
    source.mkdir()
    work.mkdir()
    (source / "keep.txt").write_text("keep me\n", encoding="utf-8")
    (source / "vanish.txt").write_text("this file disappears\n", encoding="utf-8")
    (source / "change.txt").write_text("original bytes\n", encoding="utf-8")
    case_path = work / "case.json"
    case_path.write_text(json.dumps({
        "case_id": "ISO-016",
        "output_contract": {"files": [], "operations": [], "skipped_failures": []},
    }, ensure_ascii=False), encoding="utf-8")
    inventory = work / "inventory.json"
    run("scan", "--input", str(source), "--out", str(inventory))
    decisions = work / "decisions.json"
    run("propose", "--inventory", str(inventory), "--out", str(decisions))
    plan = work / "plan.json"
    run("plan", "--inventory", str(inventory), "--decisions", str(decisions), "--out", str(plan), "--report", str(work / "plan-report.json"))
    # Mutate the source after planning.
    (source / "vanish.txt").unlink()
    (source / "change.txt").write_text("changed after planning\n", encoding="utf-8")
    run("apply", "--plan", str(plan), "--output", str(output))  # must still exit 0
    unfinished = json.loads((output / "unfinished.json").read_text(encoding="utf-8"))
    assert unfinished["status"] == "open"
    failed = sorted(item["source_path"] for item in unfinished["failed_operations"])
    assert failed == ["change.txt", "vanish.txt"], failed
    assert unfinished["unapplied_operations"] == failed
    catalog = [json.loads(line) for line in (output / "catalog.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(catalog) == 1 and catalog[0]["source_paths"] and catalog[0]["source_paths"][0] == "keep.txt"
    answers = work / "answers.json"
    run("questions", "--case", str(case_path), "--catalog", str(output / "catalog.jsonl"), "--out", str(answers))
    verification = output / "verification.json"
    receipt = run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification))
    report = json.loads(receipt.stdout)
    assert report["valid"] is True, report["errors"]
    assert report["warnings"], report["warnings"]
    result_path = output / "result.json"
    run(
        "result", "--case", str(case_path), "--plan", str(plan), "--output", str(output),
        "--verification", str(verification), "--inventory", str(inventory), "--answers", str(answers),
        "--out", str(result_path),
    )
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["status"] == "success", result["status"]
    assert result["result"]["coverage"]["accounted_files"] == 3
    assert result["result"]["coverage"]["organized"] == 1
    assert len(result["skipped_failures"]) == 2
    assert "failed copy operation(s)" in result["result"]["delivery_note"]
    return {
        "case": "apply_isolation",
        "input_files": 3,
        "documents": len(catalog),
        "status": result["status"],
        "case_id": result["case_id"],
        "coverage": result["result"]["coverage"],
        "questions_required": bool(result["result"].get("questions_required")),
        "_result": result,
        "_plan": json.loads(plan.read_text(encoding="utf-8")),
        "_answers": json.loads(answers.read_text(encoding="utf-8")),
        "_output": output,
        "_inv": json.loads(inventory.read_text(encoding="utf-8")),
        "_catalog": catalog,
        "_query": None,
    }


def case_unreadable_directory(root: Path) -> dict:
    """A mode-000 directory must be recorded, not crash the walk."""
    source = root / "input"
    work = root / "work"
    output = root / "output"
    source.mkdir()
    work.mkdir()
    (source / "readable.txt").write_text("readable material\n", encoding="utf-8")
    locked = source / "locked_dir"
    locked.mkdir()
    (locked / "hidden.txt").write_text("this must be unreachable\n", encoding="utf-8")
    case_path = work / "case.json"
    case_path.write_text(json.dumps({"case_id": "DIR-019", "output_contract": {"files": [], "uncertainties": []}}), encoding="utf-8")
    os.chmod(locked, 0o000)
    try:
        inventory = work / "inventory.json"
        run("scan", "--input", str(source), "--out", str(inventory))
        inv = json.loads(inventory.read_text(encoding="utf-8"))
        assert inv["unreadable_directories"], inv.get("unreadable_directories")
        assert any(item["source_path"] == "locked_dir" for item in inv["unreadable_directories"])
        assert inv["file_count"] == 1
        decisions = work / "decisions.json"
        run("propose", "--inventory", str(inventory), "--out", str(decisions))
        plan = work / "plan.json"
        run("plan", "--inventory", str(inventory), "--decisions", str(decisions), "--out", str(plan), "--report", str(work / "plan-report.json"))
        run("apply", "--plan", str(plan), "--output", str(output))
        answers = work / "answers.json"
        run("questions", "--case", str(case_path), "--catalog", str(output / "catalog.jsonl"), "--out", str(answers))
        verification = output / "verification.json"
        run("verify", "--plan", str(plan), "--output", str(output), "--report", str(verification))
        result_path = output / "result.json"
        run("result", "--case", str(case_path), "--plan", str(plan), "--output", str(output),
            "--verification", str(verification), "--inventory", str(inventory), "--answers", str(answers), "--out", str(result_path))
        result = json.loads(result_path.read_text(encoding="utf-8"))
        assert any("could not be listed" in item.get("issue", "") for item in result["uncertainties"]), result["uncertainties"]
        assert result["result"]["coverage"]["input_files"] == 1
        catalog = [json.loads(line) for line in (output / "catalog.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    finally:
        os.chmod(locked, 0o755)
    return {
        "case": "unreadable_directory",
        "input_files": inv["file_count"],
        "documents": len(catalog),
        "status": result["status"],
        "case_id": result["case_id"],
        "coverage": result["result"]["coverage"],
        "questions_required": bool(result["result"].get("questions_required")),
        "_result": result,
        "_plan": json.loads(plan.read_text(encoding="utf-8")),
        "_answers": json.loads(answers.read_text(encoding="utf-8")),
        "_output": output,
        "_inv": inv,
        "_catalog": catalog,
        "_query": None,
    }


CASES = [
    case_flat_contract,
    case_nested_contract,
    case_nested_object_contract,
    case_list_contract,
    case_rubric_contract,
    case_meta_only_id,
    case_nested_id_over_weak_top_id,
    case_contract_only_id,
    case_mixed_formats,
    case_deep_nested_many,
    case_duplicates,
    case_same_name_diff_content,
    case_version_edges,
    case_metadata_edges,
    case_no_questions,
    case_several_questions,
    case_unanswerable_question,
    case_apply_isolation,
    case_unreadable_directory,
]


def main() -> int:
    summaries = []
    with tempfile.TemporaryDirectory(prefix="research-library-matrix-") as tmp:
        base = Path(tmp)
        for index, case in enumerate(CASES):
            root = base / f"case-{index:02d}-{case.__name__}"
            root.mkdir(parents=True)
            observations = case(root)
            summaries.append({
                "case": observations["case"],
                "input_files": observations["input_files"],
                "documents": observations["documents"],
                "status": observations["status"],
                "case_id": observations["case_id"],
                "coverage": observations["coverage"],
                "questions_required": observations["questions_required"],
            })
    print(json.dumps({
        "case_shape_matrix": "pass",
        "cases": len(summaries),
        "summaries": summaries,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
