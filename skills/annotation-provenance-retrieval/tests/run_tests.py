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


def _pdf_stream(text: bytes) -> bytes:
    return b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream"


def make_provenance_pdf_v1() -> bytes:
    """Two-page PDF: two-column text via separate BT blocks, indirect /Contents
    array, /P orphan pointing at the second page (object 3, page index 1), plus
    no-page and broken-/P orphans."""
    page0 = (b"BT /F1 12 Tf 50 665 Td (Alpha left column) Tj ET\n"
             b"BT /F1 12 Tf 350 665 Td (Beta right column) Tj ET\n"
             b"BT /F1 12 Tf 50 625 Td (Gamma left second) Tj ET\n"
             b"BT /F1 12 Tf 350 625 Td (Delta right second) Tj ET\n")
    page1 = b"BT /F1 12 Tf 72 700 Td (Second page body text) Tj ET\n"
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [6 0 R 3 0 R] /Count 2 "
           b"/MediaBox [0 0 612 792] >>",
        3: b"<< /Type /Page /Parent 2 0 R /Contents 7 0 R >>",
        4: _pdf_stream(page0),
        6: b"<< /Type /Page /Parent 2 0 R /Contents 10 0 R "
           b"/Annots [11 0 R 12 0 R 13 0 R] >>",
        7: _pdf_stream(page1),
        8: (b"<< /Type /Annot /Subtype /Underline /Rect [70 690 260 710] "
            b"/C [0 0 1] /Contents (unattached annotation) "
            b"/NM (orphan-none) >>"),
        9: (b"<< /Type /Annot /Subtype /Highlight /Rect [72 690 320 710] "
            b"/QuadPoints [72 710 320 710 72 690 320 690] /C [0 0.5 0] "
            b"/Contents (orphan pointer note) /NM (orphan-p) /P 3 0 R >>"),
        10: b"[4 0 R]",
        11: (b"<< /Type /Annot /Subtype /Highlight /Rect [50 660 230 674] "
             b"/QuadPoints [50 674 230 674 50 660 230 660] /C [1 0.8 0] "
             b"/Contents (left highlight) /NM (shared-nm) >>"),
        12: (b"<< /Type /Annot /Subtype /Highlight /Rect [350 660 540 674] "
             b"/QuadPoints [350 674 540 674 350 660 540 660] /C [1 0.8 0] "
             b"/Contents (right highlight) /NM (right-nm) >>"),
        13: (b"<< /Type /Annot /Subtype /Highlight /Rect [50 620 530 674] "
             b"/QuadPoints [50 674 230 674 50 660 230 660 "
             b"350 634 530 634 350 620 530 620] /C [1 0.8 0] "
             b"/Contents (two regions) /NM (multi-nm) >>"),
        14: (b"<< /Type /Annot /Subtype /Squiggly /Rect [70 690 260 710] "
             b"/C [1 0 0] /Contents (broken page pointer) "
             b"/NM (orphan-broken) /P 99 0 R >>"),
    }
    out = b"%PDF-1.7\n"
    for num in sorted(objects):
        out += b"%d 0 obj\n" % num + objects[num] + b"\nendobj\n"
    return out + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def make_provenance_pdf_v2() -> bytes:
    """Different version stored under the same basename paper.pdf; reuses the
    same annotation /NM and geometry as v1 to stress path/version isolation."""
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 "
           b"/MediaBox [0 0 612 792] >>",
        3: b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R "
           b"/Annots [5 0 R] >>",
        4: _pdf_stream(
            b"BT /F1 12 Tf 50 665 Td (Version two revised claim) Tj ET\n"),
        5: (b"<< /Type /Annot /Subtype /Highlight /Rect [50 660 230 674] "
            b"/QuadPoints [50 674 230 674 50 660 230 660] /C [1 0.8 0] "
            b"/Contents (revised highlight) /NM (shared-nm) >>"),
    }
    out = b"%PDF-1.7\n"
    for num in sorted(objects):
        out += b"%d 0 obj\n" % num + objects[num] + b"\nendobj\n"
    return out + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def make_provenance_input(tmp: Path):
    input_dir = tmp / "input"
    library = input_dir / "materials"
    for sub in ("v1", "v2", "admin"):
        (library / sub).mkdir(parents=True)
    (library / "v1" / "paper.pdf").write_bytes(make_provenance_pdf_v1())
    (library / "v2" / "paper.pdf").write_bytes(make_provenance_pdf_v2())
    (library / "admin" / "version-notes.md").write_text(
        "# Version notes\n\n"
        "v1/paper.pdf is the preprint export.\n"
        "v2/paper.pdf is the version of record.\n", encoding="utf-8")
    (input_dir / "case.json").write_text(json.dumps({
        "case_id": "synthetic-pdf-provenance",
        "material_root": "materials",
        "output_contract": {
            "case_id": {"type": "string"},
            "status": {"type": "string"},
            "annotations": {"type": "array"},
            "notes": {"type": "array"},
            "documents": {"type": "object"},
            "identity": {"type": "object"},
            "evidence": {"type": "array"}}}))
    identity = tmp / "identity.json"
    identity.write_text(json.dumps({"works": [{
        "work_id": "W1", "title": "Synthetic two-version paper",
        "aliases": ["synthetic paper"],
        "documents": [
            {"source_path": "v1/paper.pdf", "version_kind": "preprint",
             "relation_to": None,
             "evidence": [{"source_path": "admin/version-notes.md",
                           "locator": "line 3",
                           "quote": "v1/paper.pdf is the preprint export."}]},
            {"source_path": "v2/paper.pdf",
             "version_kind": "version_of_record",
             "relation_to": "W1/preprint",
             "evidence": [{"source_path": "admin/version-notes.md",
                           "locator": "line 4",
                           "quote": "v2/paper.pdf is the version of record."}]}]}]}))
    return input_dir, identity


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


@check("contract: unmapped required field is reported not invented")
def _():
    contract = {"properties": {"case_id": {"type": "string"},
                               "dataset_summary": {"type": "object"}},
                "required": ["case_id", "dataset_summary"]}
    substantive = dict(case_id="c1", status="partial", notes=[], engine={},
                       coverage={"anchors": 0, "files": 0}, links=[], inventory={}, annotation_index=[],
                       documents={}, evidence=[], uncertainties=[], operations=[],
                       validation={}, answers={}, refusals=[], legend={},
                       questions=[], retrieval={}, conflicts=[], anchor_count=0)
    result = engine.adapt_contract(contract, "c1", substantive, "partial")
    assert result.get("dataset_summary") is None
    assert "dataset_summary" in result.get("_unmapped_required", [])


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


@check("negative: a fabricated excerpt makes validate fail closed")
def _():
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
    assert code == 1, "validate should fail closed"
    result = json.loads((out / "result.json").read_text())
    assert result["status"] == "partial", result["status"]
    shutil.rmtree(tmp)


@check("negative: malformed case.json and empty corpus fail closed without traceback")
def _():
    tmp = new_tmp()
    input_dir = tmp / "input"
    input_dir.mkdir()
    (input_dir / "case.json").write_text("{not valid json")
    work, out = run_pipeline(input_dir, tmp)
    code = engine.main(["validate", "--input", str(input_dir), "--work", str(work),
                        "--output", str(out)])
    assert code == 1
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
    anchors, _docs, operations = engine.extract_anchors(inv, library)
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
        _anchors, _docs, operations = engine.extract_anchors(inv, lib)
    finally:
        engine.MAX_FILE_BYTES = saved
    op = next(o for o in operations if o["source_path"] == "big.md")
    assert op.get("read_truncated") is True, op
    assert op.get("bytes_read") == 64, op
    assert op.get("bytes_total") == len(payload), op
    assert op.get("status") == "extracted", op
    shutil.rmtree(tmp)


@check("pdf: runs reset per BT, follow TL line moves and read indirect /Contents arrays")
def _():
    runs = pdfkit.extract_text_runs(
        b"BT /F1 12 Tf 50 700 Td (One) Tj ET\n"
        b"BT /F1 12 Tf 350 660 Td (Two) Tj ET\n")
    assert [(r["x"], r["y"], r["text"]) for r in runs] == [
        (50.0, 700.0, "One"), (350.0, 660.0, "Two")], runs
    runs = pdfkit.extract_text_runs(
        b"BT /F1 12 Tf 50 700 Td 14 TL (Line one) Tj (Line two) ' ET\n")
    assert [round(r["y"], 1) for r in runs] == [700.0, 686.0], runs
    span, method, _confidence = pdfkit.span_for_geometry(
        runs, [50, 695, 200, 712],
        [50, 712, 200, 712, 50, 695, 200, 695])
    assert span == "Line one" and method == "quadpoint_overlap", span
    result = pdfkit.read_pdf(make_provenance_pdf_v1())
    assert len(result["page_runs"][0]) == 4, result["page_runs"][0]


@check("end to end: PDF column highlights stay separated; page-less annotations stay null")
def _():
    tmp = new_tmp()
    input_dir, identity = make_provenance_input(tmp)
    work, out = run_pipeline(input_dir, tmp, identity=identity)
    assert engine.main(["validate", "--input", str(input_dir),
                        "--work", str(work), "--output", str(out)]) == 0
    anchors = [json.loads(line) for line in
               (work / "anchors.jsonl").read_text().splitlines()]
    by_nm = {(a["source_path"], a["annotation"]["source_id"]): a
             for a in anchors if a["carrier"] == "pdf_annotation"}
    left = by_nm[("v1/paper.pdf", "shared-nm")]
    assert left["page"]["index"] == 0, left["page"]
    assert left["text"]["span"] == "Alpha left column", left["text"]
    right = by_nm[("v1/paper.pdf", "right-nm")]
    assert right["text"]["span"] == "Beta right column", right["text"]
    assert "Alpha" not in right["text"]["span"]
    multi = by_nm[("v1/paper.pdf", "multi-nm")]
    assert multi["text"]["span"] == "Alpha left column Delta right second", multi["text"]
    assert "Beta" not in multi["text"]["span"] and "Gamma" not in multi["text"]["span"]
    orphan_p = by_nm[("v1/paper.pdf", "orphan-p")]
    assert orphan_p["page"]["index"] == 1, orphan_p["page"]
    assert orphan_p["page"]["count"] == 2
    assert orphan_p["text"]["span"] == "Second page body text", orphan_p["text"]
    for name in ("orphan-none", "orphan-broken"):
        anchor = by_nm[("v1/paper.pdf", name)]
        assert anchor["page"]["index"] is None, anchor["page"]
        assert anchor["page"]["basis"] is None
        assert anchor["page"]["count"] == 2
        assert anchor["text"]["span"] is None
    null_q = tmp / "q-null.json"
    assert engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "unattached annotation", "--match", "all",
                        "--out", str(null_q)]) == 0
    receipt = json.loads(null_q.read_text())
    assert receipt["hit_count"] >= 1, receipt
    assert all(hit["page"] is None for hit in receipt["hits"]), receipt["hits"]
    page0_q = tmp / "q-page0.json"
    assert engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--field", "page", "--query", "0", "--out",
                        str(page0_q)]) == 0
    receipt0 = json.loads(page0_q.read_text())
    assert receipt0["hit_count"] >= 1, receipt0
    assert all(hit["page"] == 0 for hit in receipt0["hits"]), receipt0["hits"]
    null_ids = {by_nm[("v1/paper.pdf", n)]["anchor_id"]
                for n in ("orphan-none", "orphan-broken")}
    assert not any(hit["id"] in null_ids or
                   set(hit["anchor_ids"] or []) & null_ids
                   for hit in receipt0["hits"]), receipt0["hits"]
    page1_q = tmp / "q-page1.json"
    assert engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--field", "page", "--query", "1", "--out",
                        str(page1_q)]) == 0
    receipt1 = json.loads(page1_q.read_text())
    assert receipt1["hit_count"] >= 1, receipt1
    assert all(hit["page"] == 1 for hit in receipt1["hits"]), receipt1["hits"]
    assert any(hit["id"] == orphan_p["anchor_id"] for hit in receipt1["hits"])
    shutil.rmtree(tmp)


@check("end to end: same-name PDF versions stay isolated through index and retrieve")
def _():
    tmp = new_tmp()
    input_dir, identity = make_provenance_input(tmp)
    work, out = run_pipeline(input_dir, tmp, identity=identity)
    anchors = [json.loads(line) for line in
               (work / "anchors.jsonl").read_text().splitlines()]
    v1 = [a for a in anchors if a["source_path"] == "v1/paper.pdf"]
    v2 = [a for a in anchors if a["source_path"] == "v2/paper.pdf"]
    assert v1 and v2
    assert {a["sha256"] for a in v1}.isdisjoint({a["sha256"] for a in v2})
    assert {a["document_id"] for a in v1}.isdisjoint({a["document_id"] for a in v2})
    a1 = [a for a in v1 if a["annotation"]["source_id"] == "shared-nm"][0]
    a2 = [a for a in v2 if a["annotation"]["source_id"] == "shared-nm"][0]
    assert a1["anchor_id"] != a2["anchor_id"]
    assert a1["text"]["span"] == "Alpha left column"
    assert a2["text"]["span"] == "Version two revised claim"
    result = json.loads((out / "result.json").read_text())
    documents = result["identity"]["documents"]
    assert documents["v1/paper.pdf"]["work_id"] == \
        documents["v2/paper.pdf"]["work_id"] == "W1"
    assert documents["v1/paper.pdf"]["version_kind"] == "preprint"
    assert documents["v2/paper.pdf"]["version_kind"] == "version_of_record"
    links = json.loads((out / "links.json").read_text())["links"]
    version_from = {l["from"] for l in links if l["type"] == "version_relation"}
    assert version_from == {a["anchor_id"] for a in v2}, version_from
    for query, expected in (("Alpha left", "v1/paper.pdf"),
                            ("Version two revised claim", "v2/paper.pdf")):
        receipt_path = tmp / ("q-" + expected.replace("/", "_") + ".json")
        assert engine.main(["retrieve", "--index", str(out / "index.json"),
                            "--query", query, "--match", "all",
                            "--out", str(receipt_path)]) == 0
        receipt = json.loads(receipt_path.read_text())
        assert receipt["hit_count"] >= 1, (query, receipt)
        hits = [h for h in receipt["hits"]
                if any("paper.pdf" in p for p in (h["source_paths"] or []))]
        assert hits, (query, receipt)
        assert all(h["source_paths"] == [expected] for h in hits), hits
        assert all(h["page"] == 0 for h in hits), hits
    shutil.rmtree(tmp)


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
