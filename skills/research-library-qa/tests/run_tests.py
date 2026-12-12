#!/usr/bin/env python3
from __future__ import annotations
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "library_qa.py"


def run(*args, expect=0):
    p = subprocess.run(["python3", str(SCRIPT), *map(str, args)], text=True, capture_output=True, timeout=60)
    if p.returncode != expect:
        raise AssertionError(f"rc={p.returncode}, expected={expect}\nstdout={p.stdout}\nstderr={p.stderr}")
    return p


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def anchor(index, needle, path=None):
    hits = [a for a in index["anchors"] if needle.lower() in a["quote"].lower() and (path is None or a["path"] == path)]
    assert hits, (needle, path)
    return hits[0]["anchor_id"]


def setup(base: Path, case: dict, task: str):
    inp, work, out = base / "input", base / "work", base / "output"
    inp.mkdir(parents=True)
    write(inp / "case.json", json.dumps(case, ensure_ascii=False, indent=2))
    write(inp / "task.md", task)
    return inp, work, out


def test_case_1_version_duplicate_multifile(tmp: Path):
    case = {
        "case_id": "sim-version-duplicate",
        "questions": [
            {"id": "Q1", "question": "What yield should current planning use, and why?"},
            {"id": "Q2", "question": "Which solvent and temperature were used?"}
        ],
        "aliases": {"current-paper": "papers/article-v2.md"},
        "output_contract": {"inventory": None, "metadata": None, "versions": None, "duplicates": None, "aliases": None, "answers": None, "evidence": None, "status": None, "uncertainties": None, "failures": None, "operations": None, "coverage": None, "permissions": None, "summary": None, "questions": None},
        "rubric": {"items": ["per-claim anchors", "version handling"]}
    }
    inp, work, out = setup(tmp, case, "Answer all supplied questions from the files.")
    old = "Preprint v1 reports a preliminary yield of 72% in ethanol at 55 C."
    cur = "Article v2 reports the corrected yield as 68%. The reaction used 2-propanol at 60 C."
    write(inp / "papers" / "preprint-v1.md", old)
    write(inp / "papers" / "article-v2.md", cur)
    write(inp / "copies" / "article-v2-copy.md", cur)
    write(inp / "admin" / "version-notes.md", "papers/article-v2.md supersedes papers/preprint-v1.md and is the current version for planning.")
    write(inp / "notes" / "scaleup.md", "For the scale-up handoff, use the corrected 68% value from the current article.")
    run("prepare", "--input", inp, "--work", work, "--output", out)
    index = json.loads((work / "index.json").read_text())
    assert index["summary"]["files_seen"] == 5
    assert len(index["duplicates"]) == 1
    states = {x["path"]: x["state"] for x in index["versions"]["items"]}
    assert states["papers/article-v2.md"] == "current"
    assert states["papers/preprint-v1.md"] == "superseded"
    a68 = anchor(index, "corrected yield as 68%", "papers/article-v2.md")
    ahandoff = anchor(index, "use the corrected 68%", "notes/scaleup.md")
    asolvent = anchor(index, "2-propanol at 60 C", "papers/article-v2.md")
    answers = {"answers": [
        {"question_id": "Q1", "status": "answered", "answer": "Use 68% for current planning; the current article corrects the superseded 72% preprint value.", "claims": [
            {"text": "The current article reports a corrected yield of 68%.", "anchor_ids": [a68], "version_note": "Administrative note marks article-v2 current."},
            {"text": "The scale-up handoff also directs planners to use 68%.", "anchor_ids": [ahandoff]}
        ]},
        {"question_id": "Q2", "status": "answered", "answer": "The reaction used 2-propanol at 60 C.", "claims": [{"text": "The reaction used 2-propanol at 60 C.", "anchor_ids": [asolvent]}]}
    ]}
    write(work / "answers.json", json.dumps(answers))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "answers.json")
    run("validate", "--output", out)
    result = json.loads((out / "result.json").read_text())
    assert result["status"]["state"] == "success"
    assert result["rubric"] == case["rubric"]
    assert set(case["output_contract"]).issubset(result["result"])
    claims = result["result"]["library_qa"]["answers"][0]["claims"]
    assert all(c["citations"] for c in claims)
    assert claims[0]["citations"][0]["version"] == "current"


def make_docx(path: Path, paragraphs: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join("<w:p><w:r><w:t>" + p + "</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def test_case_2_absence_and_blocked_gap(tmp: Path):
    case = {
        "case_id": "sim-absence",
        "questions": [
            {"id": "Q1", "question": "What pH was used in the assay?"},
            {"id": "Q2", "question": "What was the zebrafish acute toxicity endpoint?"}
        ],
        "output_contract": {"answers": [], "source_records": [], "file_status": [], "failure_and_recovery": [], "run_status": None}
    }
    inp, work, out = setup(tmp, case, "Use actual evidence and refuse unsupported questions.")
    make_docx(inp / "methods" / "assay.docx", ["The assay buffer was adjusted to pH 7.4 before incubation."])
    (inp / "supplement.bin").write_bytes(b"\x00\x01\x02not parseable")
    write(inp / "README.md", "The supplied library contains methods and results only; no animal toxicity study is included.")
    run("prepare", "--input", inp, "--work", work, "--output", out)
    index = json.loads((work / "index.json").read_text())
    aph = anchor(index, "pH 7.4", "methods/assay.docx")
    ano = anchor(index, "no animal toxicity study", "README.md")
    answers = {"answers": [
        {"question_id": "Q1", "status": "answered", "answer": "The assay used pH 7.4.", "claims": [{"text": "The assay buffer was pH 7.4.", "anchor_ids": [aph]}]},
        {"question_id": "Q2", "status": "refused", "reason": "absent_in_library", "missing": "No zebrafish acute-toxicity experiment or endpoint is present in the supplied library.", "checked_scope": ["all indexed files"], "anchor_ids": [ano], "recovery_action": "Provide the animal-toxicity study or supplement."}
    ]}
    write(work / "answers.json", json.dumps(answers))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "answers.json")
    result = json.loads((out / "result.json").read_text())
    # An unrelated unsupported binary remains visible, but a completed answer plus honest absence refusal is success.
    assert result["status"]["state"] == "success"
    gaps = result["result"]["library_qa"]["coverage"]["gaps"]
    assert any(g["path"] == "supplement.bin" for g in gaps)
    refusal = result["result"]["library_qa"]["answers"][1]["refusal"]
    assert refusal["reason"] == "absent_in_library"
    assert refusal["negative_evidence"][0]["file"] == "README.md"
    run("validate", "--output", out)


def test_case_3_contract_and_adversarial_validation(tmp: Path):
    case = {
        "case_id": "sim-contract",
        "questions": [{"id": "Q1", "question": "Which sample concentration is recorded in both files?"}],
        "output_contract": {
            "main_result": None,
            "source_records": [],
            "document_inventory": {},
            "version_relationships": {},
            "duplicate_files": [],
            "permission_records": [],
            "change_records": [],
            "failure_and_recovery": [],
            "nested": {"custom_required_field": "preserve-me"}
        },
        "evaluation_checklist": {"required": ["case_id", "sources", "recovery"]}
    }
    inp, work, out = setup(tmp, case, "Return the concentration with citations to both independent files.")
    write(inp / "results.csv", "sample,concentration\nS1,5 mM\n")
    write(inp / "lab-note.md", "Independent preparation note: sample S1 concentration was 5 mM.")
    run("prepare", "--input", inp, "--work", work, "--output", out)
    index = json.loads((work / "index.json").read_text())
    a1 = anchor(index, "S1 | 5 mM", "results.csv")
    a2 = anchor(index, "concentration was 5 mM", "lab-note.md")
    bad = {"answers": [{"question_id": "Q1", "status": "answered", "answer": "5 mM", "claims": [{"text": "S1 was 5 mM.", "anchor_ids": ["A-fabricated"]}]}]}
    write(work / "bad.json", json.dumps(bad))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "bad.json", expect=2)
    good = {"answers": [{"question_id": "Q1", "status": "answered", "answer": "Both independent files record 5 mM for S1.", "claims": [{"text": "The CSV records S1 at 5 mM.", "anchor_ids": [a1]}, {"text": "The independent lab note also records 5 mM.", "anchor_ids": [a2]}]}]}
    write(work / "answers.json", json.dumps(good))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "answers.json")
    result = json.loads((out / "result.json").read_text())
    assert result["evaluation_checklist"] == case["evaluation_checklist"]
    assert result["result"]["nested"]["custom_required_field"] == "preserve-me"
    assert set(case["output_contract"]).issubset(result["result"])
    assert len(result["result"]["library_qa"]["answers"][0]["claims"]) == 2
    run("validate", "--output", out)


def test_case_4_metadata_and_frontmatter_versions(tmp: Path):
    case = {
        "case_id": "sim-frontmatter-metadata",
        "documents": [
            {"path": "papers/article-v2.md", "title": "Catalytic transfer hydrogenation", "document_type": "article", "year": 2025},
            {"path": "papers/preprint-v1.md", "title": "Catalytic transfer hydrogenation (preprint)", "document_type": "preprint", "year": 2024}
        ],
        "questions": [{"id": "Q1", "question": "Which yield should current planning use?"}],
        "output_contract": {"inventory": None, "metadata": None, "versions": None, "duplicates": None, "answers": None, "status": None}
    }
    inp, work, out = setup(tmp, case, "Answer using the current version and keep metadata/version evidence.")
    article = '---\ntitle: "Catalytic transfer hydrogenation of levulinate esters"\nauthors: "A. Researcher"\nyear: 2025\nversion_state: current\nsupersedes: papers/preprint-v1.md\n---\n\nThe current article reports a 68% yield for planning.\n'
    preprint = '---\ntitle: "Catalytic transfer hydrogenation of levulinate esters (preprint)"\nyear: 2024\nversion_state: superseded\n---\n\nThe preliminary yield was 72%.\n'
    write(inp / "papers" / "article-v2.md", article)
    write(inp / "papers" / "preprint-v1.md", preprint)
    write(inp / "papers" / "article-v2-copy.md", article)
    run("prepare", "--input", inp, "--work", work, "--output", out)
    index = json.loads((work / "index.json").read_text())
    states = {x["path"]: x["state"] for x in index["versions"]["items"]}
    # Version precedence comes from explicit frontmatter rather than filename labels alone.
    assert states["papers/article-v2.md"] == "current"
    assert states["papers/preprint-v1.md"] == "superseded"
    assert any(r["newer"] == "papers/article-v2.md" and r["older"] == "papers/preprint-v1.md" for r in index["versions"]["relations"])
    # A byte-identical current copy must not remain an unexplained unknown version.
    assert states["papers/article-v2-copy.md"] == "current"
    meta = {m["path"]: m for m in index["metadata"]}
    assert meta["papers/article-v2.md"]["fields"]["version_state"] == "current"
    assert str(meta["papers/preprint-v1.md"]["fields"]["year"]) == "2024"
    pointers = [ev["locator"] for m in index["metadata"] for ev in m["evidence"] if ev["source"] == "case.json"]
    assert pointers and all(p.startswith("#/documents/") for p in pointers)
    a = anchor(index, "68% yield for planning", "papers/article-v2.md")
    answers = {"answers": [{"question_id": "Q1", "status": "answered", "answer": "Use 68% for current planning.", "claims": [{"text": "The current article reports 68%.", "anchor_ids": [a]}]}]}
    write(work / "answers.json", json.dumps(answers))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "answers.json")
    run("validate", "--output", out)
    result = json.loads((out / "result.json").read_text())
    assert result["status"]["state"] == "success"
    row = next(m for m in result["result"]["library_qa"]["metadata"] if m["path"] == "papers/article-v2.md")
    assert row["fields"]["version_state"] == "current"
    assert row["evidence"][0]["locator"].startswith("frontmatter line ")


def test_case_5_administrative_precedence_over_frontmatter(tmp: Path):
    case = {"case_id": "sim-admin-precedence", "questions": [{"id": "Q1", "question": "Which document is current?"}], "output_contract": {"versions": None, "answers": None}}
    inp, work, out = setup(tmp, case, "Answer using the authoritative administrative note.")
    write(inp / "papers" / "study.md", "---\ntitle: Study\nversion_state: historical\n---\n\nStudy body text.\n")
    write(inp / "admin" / "notes.md", "papers/study.md: status = current\n")
    run("prepare", "--input", inp, "--work", work, "--output", out)
    index = json.loads((work / "index.json").read_text())
    states = {x["path"]: x["state"] for x in index["versions"]["items"]}
    # An administrative note is authoritative and must win over a document's own frontmatter label.
    assert states["papers/study.md"] == "current"


def main():
    with tempfile.TemporaryDirectory(prefix="lean-rlqa-test-") as td:
        base = Path(td)
        test_case_1_version_duplicate_multifile(base / "case1")
        test_case_2_absence_and_blocked_gap(base / "case2")
        test_case_3_contract_and_adversarial_validation(base / "case3")
        test_case_4_metadata_and_frontmatter_versions(base / "case4")
        test_case_5_administrative_precedence_over_frontmatter(base / "case5")
    print("PASS: 5 realistic cases + fabricated-anchor adversarial check")


if __name__ == "__main__":
    main()
