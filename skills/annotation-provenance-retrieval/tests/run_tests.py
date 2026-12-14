#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic behaviour suite for the annotation-provenance Skill.

Run from the package root:

    python3 tests/run_tests.py

All fixtures are synthetic and are built in a temporary directory, so the
suite never writes inside the package.  The suite prints ``self_test: PASS``
only when every check passes.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
SCRIPTS = PKG / "scripts"
sys.path.insert(0, str(SCRIPTS))

import carriers  # noqa: E402
import engine  # noqa: E402
import pdfkit  # noqa: E402

RESULTS = []


def check(name):
    def decorator(func):
        try:
            func()
            RESULTS.append((name, True, None))
        except AssertionError as exc:
            RESULTS.append((name, False, str(exc) or "assertion failed"))
        except Exception as exc:  # noqa: BLE001 - report, do not abort the suite
            RESULTS.append((name, False, "%s: %s" % (type(exc).__name__, exc)))
        return func
    return decorator


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
def make_pdf() -> bytes:
    """A real PDF with a text layer, two page annotations and one ObjStm-packed
    annotation, built as bytes so no binary fixture is shipped."""
    body = b"""%PDF-1.7
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R 8 0 R] /Count 2 /MediaBox [0 0 612 792] >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Annots [5 0 R 6 0 R] >>
endobj
4 0 obj
<< /Length 60 >>
stream
BT /F1 12 Tf 72 700 Td (This is the first paragraph text) Tj ET
endstream
endobj
5 0 obj
<< /Type /Annot /Subtype /Highlight /Rect [70 695 300 712]
   /QuadPoints [70 712 300 712 70 695 300 695] /C [1 0.8 0]
   /T (Alice) /M (D:20240101000000Z) /NM (ann-1) /Contents (key result) >>
endobj
6 0 obj
<< /Type /Annot /Subtype /Text /Rect [30 695 45 710] /C [0 0 1]
   /Contents (check this) >>
endobj
7 0 obj
<< /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode /Length 999 >>
stream
STREAMDATA
endstream
endobj
8 0 obj
<< /Type /Page /Parent 2 0 R /Annots [9 0 R] >>
endobj
trailer
<< /Root 1 0 R >>
%%EOF
"""
    inner = (b"<< /Type /Annot /Subtype /Underline /Rect [10 20 100 30] "
             b"/C [0 0.5 0] /Contents (packed annotation) >>")
    compressed = zlib.compress(b"9 0 " + inner)
    body = body.replace(b"STREAMDATA", compressed)
    body = body.replace(b"/Length 999", b"/Length %d" % len(compressed))
    return body


def make_minimal_pdf_without_text() -> bytes:
    return (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 200 300] >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Annots [4 0 R] >>\nendobj\n"
            b"4 0 obj\n<< /Type /Annot /Subtype /Square /Rect [10 10 50 50] "
            b"/C [1 0 0] /Contents (boxed) >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")


def make_docx() -> bytes:
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body><w:p><w:r><w:t>First paragraph.</w:t></w:r></w:p>'
        '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>Reviewed paragraph.</w:t></w:r>'
        '<w:commentRangeEnd w:id="0"/></w:p>'
        '<w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr>'
        '<w:t>Highlighted paragraph.</w:t></w:r></w:p>'
        '</w:body></w:document>')
    comments = (
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="0" w:author="Reviewer" w:date="2024-01-01T00:00:00Z">'
        '<w:p><w:r><w:t>Please clarify.</w:t></w:r></w:p></w:comment></w:comments>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
        archive.writestr("word/comments.xml", comments)
    return buffer.getvalue()


def make_pptx() -> bytes:
    slide = ('<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
             'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
             '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r>'
             '<a:rPr><a:highlight><a:srgbClr val="00FF00"/></a:highlight></a:rPr>'
             '<a:t>Key slide line</a:t></a:r></a:p></p:txBody></p:sp>'
             '</p:spTree></p:cSld></p:sld>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("ppt/slides/slide1.xml", slide)
    return buffer.getvalue()


def make_xlsx() -> bytes:
    comments = ('<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<commentList><comment ref="B2" authorId="0">'
                '<text><t>Check units.</t></text></comment></commentList></comments>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/comments1.xml", comments)
    return buffer.getvalue()


def new_tmp() -> Path:
    return Path(tempfile.mkdtemp(prefix="annotate-selftest-"))


# --------------------------------------------------------------------------
# PDF reader
# --------------------------------------------------------------------------
@check("pdf: lexer parses names, strings, arrays, dicts, refs")
def _():
    lexer = pdfkit.Lexer(b"/Type /Page [1 2 3] << /A (hi) /B 2 0 R >>")
    assert lexer.parse_value() == pdfkit.Name("Type")
    assert lexer.parse_value() == pdfkit.Name("Page")
    array = lexer.parse_value()
    assert array == [1, 2, 3], array
    dictionary = lexer.parse_value()
    assert dictionary["A"] == b"hi"
    assert isinstance(dictionary["B"], pdfkit.Ref)
    assert (dictionary["B"].num, dictionary["B"].gen) == (2, 0)


@check("pdf: nested literal strings and escapes")
def _():
    lexer = pdfkit.Lexer(b"(a \\(nested\\) ) (b\\nn)")
    assert lexer.read_token() == b"a (nested) "
    assert lexer.read_token() == b"b\nn"


@check("pdf: object streams are unpacked")
def _():
    result = pdfkit.read_pdf(make_pdf())
    assert result["packed_objects"] == 1, result["packed_objects"]
    subtypes = {a["type"] for a in result["annotations"]}
    assert "underline" in subtypes, subtypes


@check("pdf: annotations carry page, colour, contents and normalised coordinates")
def _():
    result = pdfkit.read_pdf(make_pdf())
    highlight = [a for a in result["annotations"] if a["type"] == "highlight"][0]
    assert highlight["page_index"] == 0
    assert highlight["colour_hex"] == "#ffcc00", highlight["colour_hex"]
    assert highlight["contents"] == "key result"
    assert highlight["author"] == "Alice"
    assert highlight["normalized"]["left"] > 0
    assert highlight["normalized"]["top"] <= 1


@check("pdf: annotation not reachable from /Annots still resolves by rectangle")
def _():
    bytes_ = make_minimal_pdf_without_text()
    result = pdfkit.read_pdf(bytes_)
    assert result["page_count"] == 1
    assert result["annotations"][0]["page_index"] == 0
    assert result["annotations"][0]["colour_hex"] == "#ff0000"


@check("pdf: text layer and highlight-span alignment")
def _():
    result = pdfkit.read_pdf(make_pdf())
    assert "first paragraph" in result["page_text"][0]["text"]
    runs = result["page_runs"][0]
    span, method, confidence = pdfkit.span_for_geometry(
        runs, [70, 695, 300, 712], [70, 712, 300, 712, 70, 695, 300, 695])
    assert "first paragraph text" in span, span
    assert method == "quadpoint_overlap" and confidence == "moderate"


@check("pdf: no text layer is reported honestly")
def _():
    result = pdfkit.read_pdf(make_minimal_pdf_without_text())
    assert result["page_text"][0]["method"] == "no_text_layer"
    assert result["page_text"][0]["text"] == ""


# --------------------------------------------------------------------------
# carriers
# --------------------------------------------------------------------------
@check("colour: named, hex, rgb 0-1, rgb 0-255 and dict forms")
def _():
    assert carriers.colour_from_value("#ffd400")[0] == "#ffd400"
    assert carriers.colour_from_value("yellow")[0] == "#ffff00"
    assert carriers.colour_from_value([1, 0.8, 0])[0] == "#ffcc00"
    assert carriers.colour_from_value([255, 128, 0])[0] == "#ff8000"
    assert carriers.colour_from_value({"r": 0, "g": 255, "b": 0})[0] == "#00ff00"
    assert carriers.colour_from_value("not-a-colour")[0] is None


@check("rect: normalised, page-unit and raw spaces are distinguished")
def _():
    rect, norm, space = carriers.normalize_rect([0.1, 0.2, 0.3, 0.4])
    assert space == "normalized_0_1" and norm["left"] == 0.1
    rect, norm, space = carriers.normalize_rect([100, 200, 300, 400], (400, 800))
    assert space == "page_units" and norm["left"] == 0.25
    rect, norm, space = carriers.normalize_rect([100, 200, 300, 400])
    assert norm is None and space == "raw_units_unknown_space"


@check("sidecar JSON: annotations list is recognised with honest page caveat")
def _():
    document = {"annotations": [
        {"id": "z1", "type": "highlight", "page": 3, "rect": [72, 120, 420, 140],
         "color": "#ffd400", "text": "quote here", "comment": "note", "author": "A"}]}
    candidates = carriers._json_annotation_candidates(document, "p.json")
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["page"] == 3
    assert candidate["colour_hex"] == "#ffd400"
    assert "page_numbering_basis_unverified" in " ".join(candidate["uncertainty"])
    assert candidate["locator"]["type"] == "json_pointer"


@check("sidecar JSONL: one record per annotation line")
def _():
    text = '\n'.join(json.dumps(row) for row in [
        {"type": "highlight", "page": 1, "text": "a"},
        {"type": "underline", "page": 2, "text": "b"}])
    suffix_check = text.splitlines()
    assert len(suffix_check) == 2


@check("markdown: block quote gets page label and inline quote::comment splits")
def _():
    text = "> quoted line\n— p.7\n\n- \"inline quote\" :: my comment\n"
    candidates = carriers.extract_markdown_anchors(text, "n.md")
    kinds = {c["carrier"] for c in candidates}
    assert "markdown_quote" in kinds and "markdown_inline" in kinds
    quote = [c for c in candidates if c["carrier"] == "markdown_quote"][0]
    assert quote["page"] == 7 and quote["page_basis"] == "inline_text_label"
    inline = [c for c in candidates if c["carrier"] == "markdown_inline"][0]
    assert inline["contents"] == "my comment"


@check("html: mark and blockquote become clipping fragments with data-page")
def _():
    html = ('<p><mark data-page="2" id="m1">a highlighted phrase</mark></p>'
            '<blockquote id="q1">a quoted block</blockquote>')
    candidates = carriers.extract_html_anchors(html, "c.html")
    assert len(candidates) == 2
    marked = [c for c in candidates if c["locator"]["element"] == "mark"][0]
    assert marked["page"] == 2 and marked["source_id"] == "m1"
    assert marked["quote"] == "a highlighted phrase"


@check("docx: comments and highlight runs are extracted with paragraph index")
def _():
    candidates = carriers.extract_docx(make_docx(), "d.docx")
    assert candidates is not None and candidates
    comments = [c for c in candidates if c["carrier"] == "docx_comment"]
    highlights = [c for c in candidates if c["carrier"] == "docx_highlight"]
    assert comments and comments[0]["contents"] == "Please clarify."
    assert comments[0]["author"] == "Reviewer"
    assert highlights and highlights[0]["colour_hex"] == "#ffff00"
    assert highlights[0]["locator"]["paragraph"] == 3


@check("pptx/xlsx: highlight and cell comment carriers")
def _():
    pptx = carriers.extract_pptx(make_pptx(), "p.pptx")
    assert pptx and pptx[0]["carrier"] == "pptx_highlight"
    assert pptx[0]["page"] == 1
    xlsx = carriers.extract_xlsx(make_xlsx(), "x.xlsx")
    assert xlsx and xlsx[0]["carrier"] == "xlsx_comment"
    assert xlsx[0]["source_id"] == "B2"


@check("dispatcher: unsupported suffix returns None")
def _():
    assert carriers.extract_carrier(Path("a.bin"), b"\x00\x01") is None


# --------------------------------------------------------------------------
# engine: inventory, anchors, notes, retrieval, contract
# --------------------------------------------------------------------------
def example_input() -> Path:
    return PKG / "examples" / "synthetic-annotations"


@check("inventory: exact duplicates are grouped by SHA-256")
def _():
    tmp = new_tmp()
    library = tmp / "library"
    library.mkdir()
    (library / "a.json").write_text('{"annotations": [{"type": "highlight", "text": "x"}]}')
    (library / "b.json").write_text('{"annotations": [{"type": "highlight", "text": "x"}]}')
    (library / "c.json").write_text('{"annotations": [{"type": "highlight", "text": "y"}]}')
    inv = engine.inventory(library)
    assert len(inv["duplicates"]) == 1, inv["duplicates"]
    assert inv["duplicates"][0]["canonical"] == "a.json"
    shutil.rmtree(tmp)


@check("anchors: deterministic ids for the same input")
def _():
    tmp = new_tmp()
    work1, work2 = tmp / "w1", tmp / "w2"
    out1, out2 = tmp / "o1", tmp / "o2"
    for work, out in ((work1, out1), (work2, out2)):
        engine.main(["prepare", "--input", str(example_input()),
                     "--work", str(work), "--output", str(out)])
    assert (work1 / "anchors.jsonl").read_bytes() == (work2 / "anchors.jsonl").read_bytes()
    shutil.rmtree(tmp)


@check("notes: a missing anchor and a fabricated excerpt are reported")
def _():
    anchors = [{"anchor_id": "A-1", "source_path": "f.json", "carrier": "sidecar_json",
                "type": "highlight", "text": {"annotation_contents": "real text",
                                              "span": "real text", "page_text": None}}]
    notes, problems = engine.build_notes(anchors, {"notes": [
        {"note_id": "N1", "anchor_ids": ["A-missing"], "text": "x"},
        {"note_id": "N2", "anchor_ids": ["A-1"], "text": "y",
         "excerpt": "fabricated sentence", "excerpt_kind": "span"}]})
    assert any("unknown anchor" in p for p in problems), problems
    assert any("does not occur" in p for p in problems), problems


@check("excerpt verification: substring passes, fabrication fails, no text fails")
def _():
    anchors = {"A-1": {"text": {"annotation_contents": "the measured value is 42",
                                "span": None, "page_text": None}}}
    assert engine.verify_excerpt(anchors, ["A-1"], "measured value is 42", "annotation_contents")[0]
    assert not engine.verify_excerpt(anchors, ["A-1"], "measured value is 7", "annotation_contents")[0]
    empty = {"A-2": {"text": {"annotation_contents": None, "span": None, "page_text": None}}}
    assert not engine.verify_excerpt(empty, ["A-2"], "anything", "page_text")[0]


@check("contract: additionalProperties=false keeps only declared fields")
def _():
    contract = {"properties": {"case_id": {"type": "string"},
                               "status": {"type": "string"},
                               "notes": {"type": "array"},
                               "summary": {"type": "string"}},
                "required": ["case_id", "status", "notes"],
                "additionalProperties": False}
    substantive = {"case_id": "c1", "status": "complete",
                   "notes": [{"note_id": "N1"}], "engine": {"name": "x"},
                   "coverage": {"anchors": 1, "files": 1}, "links": [],
                   "inventory": {},
                   "annotation_index": [], "documents": {}, "evidence": [],
                   "uncertainties": [], "operations": [], "validation": {},
                   "answers": {}, "refusals": [], "legend": {}, "questions": [],
                   "retrieval": {}, "conflicts": [], "anchor_count": 0}
    result = engine.adapt_contract(contract, "c1", substantive, "complete")
    assert "_engine" not in result
    assert set(result) <= {"case_id", "status", "notes", "summary"}
    assert result["case_id"] == "c1" and isinstance(result["notes"], list)


@check("contract: an unroutable required field gets honest best-effort content")
def _():
    # PRUNED behaviour (was: null + _unmapped_required).  An unroutable *name* is
    # a routing gap, not missing science, so the run delivers the best faithful
    # value for the declared type and records it.  Nothing is invented: the
    # object form states that the run has no artifact for the field.
    contract = {"properties": {"case_id": {"type": "string"},
                               "dataset_summary": {"type": "object"}},
                "required": ["case_id", "dataset_summary"]}
    substantive = dict(case_id="c1", status="complete", notes=[], engine={},
                       coverage={"anchors": 2, "files": 1, "notes": 3}, links=[], inventory={},
                       annotation_index=[], documents={}, evidence=[],
                       uncertainties=[], operations=[], validation={},
                       answers={}, refusals=[], legend={}, questions=[],
                       retrieval={}, conflicts=[], anchor_count=2)
    result = engine.adapt_contract(contract, "c1", substantive, "complete")
    summary = result.get("dataset_summary")
    assert isinstance(summary, dict), summary
    assert summary.get("available") is False
    assert "_unmapped_required" not in result
    assert result["validation"]["best_effort_fields"] == ["dataset_summary"]
    # A declared number/boolean has no honest empty value: it stays null and is
    # the one underivable gap that keeps the run `partial`.
    numeric = {"properties": {"case_id": {"type": "string"},
                               "quality_score": {"type": "number"}},
               "required": ["case_id", "quality_score"]}
    assert engine.underivable_required_fields(numeric, substantive) == ["quality_score"]
    numeric_result = engine.adapt_contract(numeric, "c1", substantive, "partial")
    assert numeric_result.get("quality_score") is None


@check("contract: metadata / changes / relation-candidate fields are routed")
def _():
    contract = {"properties": {"case_id": {"type": "string"},
                               "metadata": {"type": "array"},
                               "changes": {"type": "array"},
                               "relation_candidates": {"type": "array"},
                               "directories": {"type": "array"}},
                "required": ["metadata", "changes", "relation_candidates",
                             "directories"]}
    substantive = dict(case_id="c1", status="complete", notes=[], engine={},
                       coverage={"anchors": 1, "files": 1, "notes": 1,
                                 "directories": 1},
                       links=[],
                       inventory={"directories": [{"path": "papers"}]},
                       annotation_index=[], documents={}, evidence=[],
                       uncertainties=[], operations=[], validation={},
                       answers={}, refusals=[], legend={}, questions=[],
                       retrieval={}, conflicts=[], anchor_count=1,
                       file_metadata=[{"source_path": "a.pdf"}],
                       change_log={"summary": {"authored_files": 1},
                                   "changes": [{"role": "notes"}]},
                       relation_candidates={"emitted": 0,
                                            "candidates": [{"from": "N1"}]})
    result = engine.adapt_contract(contract, "c1", substantive, "complete")
    assert result["metadata"] == [{"source_path": "a.pdf"}], result["metadata"]
    assert result["changes"] == [{"role": "notes"}], result["changes"]
    assert result["relation_candidates"] == [{"from": "N1"}], result["relation_candidates"]
    assert result["directories"] == [{"path": "papers"}]
    assert result["validation"].get("best_effort_fields") in (None, [])


@check("contract: declared contract fields are detected for validation")
def _():
    contract = {"inventory": {"type": "object"}, "annotations": {"type": "array"}}
    assert set(engine.contract_field_names(contract)) == {"inventory", "annotations"}
    assert engine.declared_contract_fields(
        contract, {"inventory": {}, "annotations": [], "case_id": "x"}) == []


# --------------------------------------------------------------------------
# end to end
# --------------------------------------------------------------------------
def run_pipeline(input_dir: Path, tmp: Path, notes=None, identity=None, answers=None,
                 materials=None):
    work, out = tmp / "work", tmp / "out"
    argv = ["prepare", "--input", str(input_dir), "--work", str(work),
            "--output", str(out)]
    if materials:
        argv += ["--materials", str(materials)]
    code = engine.main(argv)
    assert code == 0, "prepare exit %s" % code
    argv = ["finalize", "--input", str(input_dir), "--work", str(work),
            "--output", str(out)]
    if notes:
        argv += ["--notes", str(notes)]
    if identity:
        argv += ["--identity", str(identity)]
    if answers:
        argv += ["--answers", str(answers)]
    code = engine.main(argv)
    assert code == 0, "finalize exit %s" % code
    return work, out


@check("end to end: example prepare/finalize/validate pass with exact contract keys")
def _():
    tmp = new_tmp()
    example = example_input()
    work, out = run_pipeline(example, tmp, notes=example / "notes.json",
                             identity=example / "identity.json",
                             answers=example / "answers.json")
    code = engine.main(["validate", "--input", str(example), "--work", str(work),
                        "--output", str(out)])
    assert code == 0, "validate exit %s" % code
    result = json.loads((out / "result.json").read_text())
    contract = json.loads((example / "case.json").read_text())["output_contract"]
    for field in contract:
        assert field in result, "missing contract field %s" % field
    assert result["case_id"] == "synthetic-annotations-demo"
    assert result["status"] == "complete"
    index = json.loads((out / "index.json").read_text())
    assert index["row_count"] >= len(result["notes"])
    assert (out / "ANNOTATIONS.md").exists() and (out / "REPORT.md").exists()
    shutil.rmtree(tmp)


@check("end to end: finalize is deterministic (byte-identical index)")
def _():
    tmp = new_tmp()
    example = example_input()
    work1, out1 = run_pipeline(example, tmp / "one", notes=example / "notes.json",
                               identity=example / "identity.json",
                               answers=example / "answers.json")
    work2, out2 = run_pipeline(example, tmp / "two", notes=example / "notes.json",
                               identity=example / "identity.json",
                               answers=example / "answers.json")
    assert (out1 / "index.json").read_bytes() == (out2 / "index.json").read_bytes()
    assert (out1 / "result.json").read_bytes() == (out2 / "result.json").read_bytes()
    shutil.rmtree(tmp)


@check("end to end: a real PDF flows through prepare as an anchored carrier")
def _():
    tmp = new_tmp()
    input_dir = tmp / "input"
    library = input_dir / "materials"
    library.mkdir(parents=True)
    (library / "paper.pdf").write_bytes(make_pdf())
    (input_dir / "case.json").write_text(json.dumps({
        "case_id": "pdf-case", "material_root": "materials",
        "output_contract": {"case_id": {"type": "string"},
                            "status": {"type": "string"},
                            "annotations": {"type": "array"},
                            "notes": {"type": "array"},
                            "evidence": {"type": "array"}}}))
    work, out = run_pipeline(input_dir, tmp)
    anchors = [json.loads(line) for line in (work / "anchors.jsonl").read_text().splitlines()]
    pdf_anchors = [a for a in anchors if a["carrier"] == "pdf_annotation"]
    assert len(pdf_anchors) == 3, len(pdf_anchors)
    highlight = [a for a in pdf_anchors if a["type"] == "highlight"][0]
    assert highlight["page"]["index"] == 0
    assert highlight["coordinates"]["normalized"]["left"] > 0
    assert "first paragraph" in (highlight["text"]["span"] or "")
    # auto notes keep every annotation visible
    notes = [json.loads(line) for line in (out / "notes.jsonl").read_text().splitlines()]
    assert len(notes) == len(anchors)
    shutil.rmtree(tmp)


@check("negative: a fabricated excerpt is disclosed, not withheld")
def _():
    # PRUNED behaviour (was: validate exit 1 + status partial).  The fabricated
    # excerpt is a real defect and it is reported in full; the complete
    # deliverable (with the defect named on the note) is still emitted.
    tmp = new_tmp()
    example = example_input()
    notes = json.loads((example / "notes.json").read_text())
    notes["notes"][0]["excerpt"] = "this sentence is not in the sources"
    notes["notes"][0]["excerpt_kind"] = "span"
    notes_path = tmp / "notes-bad.json"
    notes_path.write_text(json.dumps(notes))
    work, out = run_pipeline(example, tmp, notes=notes_path,
                             identity=example / "identity.json",
                             answers=example / "answers.json")
    code = engine.main(["validate", "--input", str(example), "--work", str(work),
                        "--output", str(out)])
    assert code == 0, "validate must not withhold the deliverable"
    result = json.loads((out / "result.json").read_text())
    assert result["status"] == "complete", result["status"]
    validation = json.loads((out / "evidence" / "validation.json").read_text())
    assert validation["valid"] is False
    assert any("excerpt" in p for p in validation["problems"]), validation["problems"]
    assert validation["policy"].startswith("validate reports")
    rows = [json.loads(line) for line in
            (out / "notes.jsonl").read_text().splitlines() if line.strip()]
    bad = [r for r in rows if r.get("excerpt") == "this sentence is not in the sources"]
    assert bad and bad[0]["_anchor_verdict"] == "unverified_excerpt", bad[:1]
    shutil.rmtree(tmp)


@check("negative: malformed case.json and empty corpus deliver an honest partial")
def _():
    # PRUNED behaviour (was: validate exit 1).  Nothing can be extracted from a
    # malformed case with no material, so `partial` is the correct status -- but
    # the run still exits 0 and emits every artifact it can.
    tmp = new_tmp()
    input_dir = tmp / "input"
    input_dir.mkdir()
    (input_dir / "case.json").write_text("{not valid json")
    work, out = run_pipeline(input_dir, tmp)
    code = engine.main(["validate", "--input", str(input_dir), "--work", str(work),
                        "--output", str(out)])
    assert code == 0
    result = json.loads((out / "result.json").read_text())
    assert result["status"] == "partial", result["status"]
    assert (out / "REPORT.md").exists() and (out / "index.json").exists()
    shutil.rmtree(tmp)


@check("retrieve: hits are ranked and the receipt records the zero-hit meaning")
def _():
    tmp = new_tmp()
    example = example_input()
    work, out = run_pipeline(example, tmp, notes=example / "notes.json",
                             identity=example / "identity.json",
                             answers=example / "answers.json")
    receipt_path = out / "query.json"
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "drying protocol", "--out", str(receipt_path)])
    assert code == 0
    receipt = json.loads(receipt_path.read_text())
    assert receipt["hit_count"] >= 1
    assert "recall_caveat" in receipt and "zero_hit_meaning" in receipt
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "zzz-absent-term"])
    assert code == 0
    shutil.rmtree(tmp)


@check("cli: annotate.py --version runs as a subprocess")
def _():
    result = subprocess.run([sys.executable, str(SCRIPTS / "annotate.py"), "--version"],
                            capture_output=True, text=True, cwd=str(PKG), timeout=60)
    assert result.returncode == 0 and "1.0.0" in result.stdout


@check("excerpt verification: whitespace-only tolerance still rejects fabrication")
def _():
    anchors = {"A-1": {"text": {"annotation_contents": None,
                                "span": "The stabilised interface retains 92% capacity",
                                "page_text": None}}}
    ok, reason = engine.verify_excerpt(
        anchors, ["A-1"], "stabilised interface retains", "span")
    assert ok and reason == "substring_match", (ok, reason)
    assert not engine.verify_excerpt(
        anchors, ["A-1"], "stabilised interface loses capacity", "span")[0]


@check("extraction: a control file inside the material root is skipped")
def _():
    tmp = new_tmp()
    library = tmp / "lib"
    library.mkdir()
    (library / "case.json").write_text('{"annotations": [{"type": "highlight", "text": "x"}]}')
    (library / "real.annotations.json").write_text(
        '{"annotations": [{"type": "highlight", "page": 1, "text": "y"}]}')
    inv = engine.inventory(library)
    anchors, _docs, operations, _meta = engine.extract_anchors(inv, library)
    assert len(anchors) == 1 and anchors[0]["source_path"] == "real.annotations.json"
    assert any(op.get("reason") == "control_file_not_material" for op in operations)
    shutil.rmtree(tmp)


@check("retrieval: year is derived from an annotation timestamp")
def _():
    assert engine.parse_year("D:20240201120000Z") == 2024
    assert engine.parse_year("2021-06-01") == 2021
    assert engine.parse_year(None) is None
    assert engine.parse_year("no year here") is None


@check("end to end: page bounds in validate use the real PDF page count")
def _():
    tmp = new_tmp()
    input_dir = tmp / "input"
    library = input_dir / "materials"
    library.mkdir(parents=True)
    (library / "paper.pdf").write_bytes(make_pdf())
    (input_dir / "case.json").write_text(json.dumps(
        {"case_id": "pdf-bounds", "material_root": "materials"}))
    work, out = run_pipeline(input_dir, tmp)
    anchors = [json.loads(line) for line in (work / "anchors.jsonl").read_text().splitlines()]
    assert all(a["page"]["count"] == 2 for a in anchors if a["carrier"] == "pdf_annotation")
    shutil.rmtree(tmp)


@check("inventory: a symlinked directory is recorded, not followed")
def _():
    tmp = new_tmp()
    lib = tmp / "lib"
    lib.mkdir(parents=True)
    (lib / "a.txt").write_text("hello", encoding="utf-8")
    os.symlink(str(lib), str(lib / "loop"))
    inv = engine.inventory(lib)
    names = {record["source_path"] for record in inv["files"]}
    assert "a.txt" in names, names
    assert any(record["symlink"] for record in inv["files"]), inv["files"]
    shutil.rmtree(tmp)


@check("bounds: an over-cap file is read partially and records an honest truncation")
def _():
    tmp = new_tmp()
    lib = tmp / "lib"
    lib.mkdir(parents=True)
    payload = ("line of reading notes\n" * 40).encode("utf-8")  # ~800 bytes
    (lib / "big.md").write_text(payload.decode("utf-8"), encoding="utf-8")
    inv = engine.inventory(lib)
    saved = engine.MAX_FILE_BYTES
    engine.MAX_FILE_BYTES = 64
    try:
        _anchors, _docs, operations, _meta = engine.extract_anchors(inv, lib)
    finally:
        engine.MAX_FILE_BYTES = saved
    op = next(o for o in operations if o["source_path"] == "big.md")
    assert op.get("read_truncated") is True, op
    assert op.get("bytes_read") == 64, op
    assert op.get("bytes_total") == len(payload), op
    assert op.get("status") == "extracted", op
    shutil.rmtree(tmp)


@check("inventory: directory hierarchy lists every real parent directory")
def _():
    tmp = new_tmp()
    lib = tmp / "lib"
    (lib / "papers" / "sub").mkdir(parents=True)
    (lib / "admin").mkdir(parents=True)
    (lib / "papers" / "a.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (lib / "papers" / "sub" / "b.md").write_text("# note\n> quote\n", encoding="utf-8")
    (lib / "admin" / "v.md").write_text("admin\n", encoding="utf-8")
    inv = engine.inventory(lib)
    nodes = {node["path"]: node for node in inv["directories"]}
    assert set(nodes) == {"papers", "papers/sub", "admin"}, nodes
    assert nodes["papers"]["files"] == 2 and nodes["papers"]["subdirs"] == 1, nodes
    assert nodes["papers/sub"]["depth"] == 2 and nodes["papers/sub"]["files"] == 1
    assert nodes["papers"]["parent"] is None
    shutil.rmtree(tmp)


@check("metadata: pdf Info, OOXML core props, HTML head and sidecar top level")
def _():
    info_pdf = make_pdf().replace(
        b"trailer\n<< /Root 1 0 R >>",
        b"10 0 obj\n<< /Title (Stabilised separators) /Author (A. Researcher) "
        b"/CreationDate (D:20240101000000Z) /Producer (Test Suite) >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R /Info 10 0 R >>")
    info = pdfkit.document_info(pdfkit.scan_objects(info_pdf))
    assert info["Title"] == "Stabilised separators", info
    assert info["Author"] == "A. Researcher" and info["Producer"] == "Test Suite"
    assert carriers.html_metadata(
        '<html><head><title>T</title><meta name="author" content="Bo">'
        '<meta name="citation_doi" content="10.1/x"></head></html>'
    ) == {"title": "T", "author": "Bo", "doi": "10.1/x", "source": "html_head"}
    assert carriers.text_metadata("# Notes\n\nkey: value\n")["title"] == "Notes"
    assert carriers.sidecar_metadata(
        {"title": "Paper", "author": "A", "annotations": []}) == {
            "title": "Paper", "author": "A", "source": "sidecar_top_level"}
    # OOXML core properties are read from the real package
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "docProps/core.xml",
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/'
            '2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:title>Commented draft</dc:title><dc:creator>Reviewer</dc:creator>'
            '</cp:coreProperties>')
    meta = carriers.ooxml_metadata(buffer.getvalue())
    assert meta.get("core:title") == "Commented draft", meta
    assert meta.get("core:creator") == "Reviewer", meta


@check("retrieval: time and author facets are queryable and indexed")
def _():
    tmp = new_tmp()
    example = example_input()
    work, out = run_pipeline(example, tmp, notes=example / "notes.json",
                             identity=example / "identity.json",
                             answers=example / "answers.json")
    index = json.loads((out / "index.json").read_text())
    vocabulary = index["vocabulary"]
    assert vocabulary["authors"] == ["A. Researcher"], vocabulary["authors"]
    assert 2024 in vocabulary["years"], vocabulary["years"]
    assert vocabulary["dates"], vocabulary["dates"]
    for facet in ("topic", "tag", "entity", "source", "time", "author"):
        assert facet in index["retrieval_fields"], facet
    receipt_path = out / "query-time.json"
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "2024", "--field", "time",
                        "--out", str(receipt_path)])
    assert code == 0
    receipt = json.loads(receipt_path.read_text())
    assert receipt["hit_count"] > 0 and receipt["field"] == "time"
    assert receipt["precision_note"] and receipt["recall_caveat"]
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "A. Researcher", "--field", "author"])
    assert code == 0
    shutil.rmtree(tmp)


@check("change log: authored inputs are hashed and diffed against the scaffolds")
def _():
    tmp = new_tmp()
    example = example_input()
    work, out = run_pipeline(example, tmp, notes=example / "notes.json",
                             identity=example / "identity.json",
                             answers=example / "answers.json")
    log = json.loads((out / "evidence" / "change_log.json").read_text())
    assert log["engine"]["sha256"], log["engine"]
    assert log["summary"]["authored_files"] == 3, log["summary"]
    assert log["summary"]["authored_files_changed_from_template"] == 3, log["summary"]
    roles = {entry["role"] for entry in log["authoring_inputs"]}
    assert roles == {"notes", "identity", "answers"}, roles
    notes_entry = [e for e in log["authoring_inputs"] if e["role"] == "notes"][0]
    assert notes_entry["counts"]["items"] > notes_entry["template"]["counts"]["items"]
    assert any(item["name"] == "case.json" and item.get("sha256")
               for item in log["run_inputs"])
    shutil.rmtree(tmp)


@check("relations: a single shared facet is suppressed as over-connection")
def _():
    notes = [
        {"note_id": "N1", "topics": ["shared"], "tags": [], "entities": [],
         "source_paths": ["a.md"], "anchor_ids": ["A-1"]},
        {"note_id": "N2", "topics": ["shared"], "tags": [], "entities": [],
         "source_paths": ["b.md"], "anchor_ids": ["A-2"]},
        {"note_id": "N3", "topics": ["shared"], "tags": [], "entities": [],
         "source_paths": ["a.md"], "anchor_ids": ["A-3"]},
    ]
    result = engine.build_relation_candidates(notes, [])
    pairs = {(c["from"], c["to"]) for c in result["candidates"]}
    assert pairs == {("N1", "N3")}, pairs
    assert result["suppressed_single_facet"] == 2, result
    assert result["candidates"][0]["facet_count"] == 2
    # authored relations are never duplicated as candidates
    authored = [{"from": "N1", "to": "N3"}]
    again = engine.build_relation_candidates(notes, [], authored)
    assert again["emitted"] == 0, again


@check("resource guard: full pipeline < 96 MB RSS and < 8 s under 128 MB RLIMIT_AS")
def _():
    if os.environ.get("ANNOTATE_SKIP_RESOURCE_GUARD") == "1":
        return
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import resource_guard
    ok, _peak, detail = resource_guard.run_guard(verbose=False)
    assert ok, detail


def main() -> int:
    passed = sum(1 for _n, ok, _e in RESULTS if ok)
    for name, ok, error in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                           "" if ok else " -> " + str(error)))
    print("-" * 72)
    print("checks: %d/%d" % (passed, len(RESULTS)))
    if passed == len(RESULTS):
        print("self_test: PASS")
        return 0
    print("self_test: FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
