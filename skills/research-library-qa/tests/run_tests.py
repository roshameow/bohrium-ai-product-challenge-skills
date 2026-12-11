#!/usr/bin/env python3
from __future__ import annotations
import json
import os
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
    stale = {"answers": [
        {"question_id": "Q1", "status": "answered", "answer": "Use 72% for current planning.", "claims": [{"text": "The preprint reports 72%.", "anchor_ids": [anchor(index, "preliminary yield of 72%", "papers/preprint-v1.md")]}]},
        {"question_id": "Q2", "status": "answered", "answer": "The reaction used 2-propanol at 60 C.", "claims": [{"text": "The reaction used 2-propanol at 60 C.", "anchor_ids": [asolvent]}]}
    ]}
    write(work / "stale.json", json.dumps(stale))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "stale.json", expect=2)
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
    bad_blocker = {"answers": [
        {"question_id": "Q1", "status": "answered", "answer": "The assay used pH 7.4.", "claims": [{"text": "The assay buffer was pH 7.4.", "anchor_ids": [aph]}]},
        {"question_id": "Q2", "status": "refused", "reason": "scan_or_ocr_required", "missing": "The endpoint is blocked.", "checked_scope": ["supplement.bin"], "blocked_paths": ["supplement.bin"], "recovery_action": "OCR the source."}
    ]}
    write(work / "bad-blocker.json", json.dumps(bad_blocker))
    run("finalize", "--input", inp, "--work", work, "--output", out, "--answers", work / "bad-blocker.json", expect=2)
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


def test_case_4_question_contract_anchor_and_diversity(tmp: Path):
    case = {
        "case_id": "sim-contract-paths",
        "workorder": {
            "information_needs": [{"id": "QX", "question_text": "Which biomarker is supported across files?"}],
            "result_contract": {"main_result": None, "source_records": [], "questions": ["contract placeholder, not a real question"]}
        }
    }
    task = "Questions:\n1. Which catalyst is used\n2. What temperature applies\n"
    inp, work, out = setup(tmp, case, task)
    for i in range(1, 7):
        paragraphs = "\n\n".join([f"File {i} paragraph {j}: biomarker AX supports the assay." for j in range(1, 5 if i == 1 else 2)])
        write(inp / "papers" / f"source-{i}.md", paragraphs)
    fakebin = tmp / "fakebin"
    fakebin.mkdir()
    fake = fakebin / "pdftotext"
    fake.write_text("#!/bin/sh\nprintf 'Alpha first paragraph.\\n\\nBeta second paragraph.\\f'\n", encoding="utf-8")
    fake.chmod(0o755)
    (inp / "papers" / "paper.pdf").write_bytes(b"%PDF synthetic")
    slide_xml = '<?xml version="1.0"?><p:sld xmlns:p="p" xmlns:a="a"><p:cSld><a:p><a:r><a:t>Gamma first paragraph.</a:t></a:r></a:p><a:p><a:r><a:t>Delta second paragraph.</a:t></a:r></a:p></p:cSld></p:sld>'
    with zipfile.ZipFile(inp / "papers" / "slides.pptx", "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide_xml)
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(fakebin) + os.pathsep + old_path
    try:
        run("prepare", "--input", inp, "--work", work, "--output", out)
    finally:
        os.environ["PATH"] = old_path
    index = json.loads((work / "index.json").read_text())
    questions = {q["question"] for q in index["questions"]}
    assert "contract placeholder, not a real question" not in questions
    assert {"Which biomarker is supported across files?", "Which catalyst is used", "What temperature applies"}.issubset(questions)
    assert index["questions"][0]["question_id"] == "QX"
    packet = next(x for x in index["retrieval"] if x["question_id"] == "QX")
    assert len({h["path"] for h in packet["hits"][:6]}) == 6
    pdf_locators = [a["locator"] for a in index["anchors"] if a["path"].endswith("paper.pdf")]
    ppt_locators = [a["locator"] for a in index["anchors"] if a["path"].endswith("slides.pptx")]
    assert pdf_locators == ["PDF page 1, paragraph 1", "PDF page 1, paragraph 2"]
    assert ppt_locators == ["slide 1, paragraph 1", "slide 1, paragraph 2"]
    early = json.loads((out / "result.json").read_text())
    assert early["contract_mapping"]["source_key"] == "#/workorder/result_contract"
    assert set(case["workorder"]["result_contract"]).issubset(early["result"])


def main():
    with tempfile.TemporaryDirectory(prefix="lean-rlqa-test-") as td:
        base = Path(td)
        test_case_1_version_duplicate_multifile(base / "case1")
        test_case_2_absence_and_blocked_gap(base / "case2")
        test_case_3_contract_and_adversarial_validation(base / "case3")
        test_case_4_question_contract_anchor_and_diversity(base / "case4")
    print("PASS: 4 realistic cases + targeted adversarial checks")


if __name__ == "__main__":
    main()
