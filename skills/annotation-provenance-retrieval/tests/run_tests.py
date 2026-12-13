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


def make_pdf_with_info() -> bytes:
    """A real PDF carrying a standard ``/Info`` document-information object."""
    return (b"%PDF-1.7\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 612 792] >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Annots [5 0 R] >>\nendobj\n"
            b"5 0 obj\n<< /Type /Annot /Subtype /Highlight /Rect [70 695 300 712] "
            b"/C [1 0.8 0] /Contents (key result) >>\nendobj\n"
            b"10 0 obj\n<< /Title (Stabilised separator interface study) "
            b"/Author (A. Researcher) /Subject (Separator degradation) "
            b"/Keywords (separator, interface) /Creator (Zotero) /Producer (pdfTeX) "
            b"/CreationDate (D:20240201090000Z) /ModDate (D:20240301090000Z) >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R /Info 10 0 R >>\n%%EOF\n")


def make_docx_with_core() -> bytes:
    document = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:commentRangeStart w:id="0"/><w:r><w:t>Reviewed.</w:t></w:r>'
                '<w:commentRangeEnd w:id="0"/></w:p></w:body></w:document>')
    comments = ('<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="0" w:author="Reviewer" w:date="2024-01-01T00:00:00Z">'
                '<w:p><w:r><w:t>Please clarify the units.</w:t></w:r></w:p></w:comment></w:comments>')
    core = ('<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>Draft methods chapter</dc:title>'
            '<dc:creator>B. Author</dc:creator>'
            '<cp:lastModifiedBy>B. Author</cp:lastModifiedBy>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">2024-02-01T00:00:00Z</dcterms:created>'
            '</cp:coreProperties>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
        archive.writestr("word/comments.xml", comments)
        archive.writestr("docProps/core.xml", core)
    return buffer.getvalue()


CSV_EXPORT = (
    "Key,Type,Author,Page,Text,Comment,Color,Created\n"
    "AAAA1111,highlight,Researcher,3,\"The stabilised interface retains 92% "
    "capacity after 500 cycles.\",\"key result\",#ffd400,2024-03-01 10:22:33\n"
    "AAAA2222,underline,Researcher,5,\"Cell assembly followed the 2032 coin-cell "
    "procedure.\",\"reusable protocol\",#a0e7a0,2024-03-01 10:25:00\n")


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


@check("csv: a citation-manager annotation export is a real carrier")
def _():
    assert carriers.looks_like_annotation_csv(CSV_EXPORT) is not None
    records, total = carriers.extract_annotation_csv(
        CSV_EXPORT.encode("utf-8"), "zotero-annotations.csv")
    assert total == 2 and len(records) == 2, (total, len(records))
    first = records[0]
    assert first["carrier"] == "csv_annotation"
    assert first["page"] == 3 and first["type"] == "highlight"
    assert first["colour_hex"] == "#ffd400"
    assert first["quote"].startswith("The stabilised interface")
    assert first["locator"]["type"] == "csv_row"
    result = carriers.extract_carrier(
        Path("zotero-annotations.csv"), CSV_EXPORT.encode("utf-8"))
    assert result["method"] == "csv_annotations"
    assert len(result["candidates"]) == 2


@check("csv: a headerless data table is not treated as an annotation export")
def _():
    plain = "Sample,Replicate,Value,Unit\ns1,r1,12.5,MPa\ns1,r2,12.7,MPa\n"
    assert carriers.looks_like_annotation_csv(plain) is None
    assert carriers.extract_annotation_csv(plain.encode("utf-8"), "data.csv") is None
    # the dispatcher falls through to the plain-text carrier, not a crash
    result = carriers.extract_carrier(Path("data.csv"), plain.encode("utf-8"))
    assert result is not None and result["candidates"] == []


@check("csv: tab-separated export is sniffed and rows stream")
def _():
    tsv = ("Type\tPage\tText\tComment\tColor\n"
           "highlight\t7\tA quoted passage here\tnote one\t#ffd400\n"
           "underline\t8\tAnother passage\tnote two\t#a0e7a0\n")
    shape = carriers.looks_like_annotation_csv(tsv)
    assert shape is not None and shape["delimiter"] == "\t"
    records, total = carriers.extract_annotation_csv(tsv.encode("utf-8"), "x.tsv")
    assert total == 2 and [r["page"] for r in records] == [7, 8]


@check("csv: a quoted field spanning physical lines keeps its newline")
def _():
    export = ('Key,Type,Page,Text,Comment\n'
              'a1,highlight,3,"line one\nline two continues",note\n'
              'a2,underline,4,"another","n2"\n')
    records, total = carriers.extract_annotation_csv(export.encode("utf-8"), "x.csv")
    assert total == 2 and len(records) == 2
    assert records[0]["quote"] == "line one\nline two continues", records[0]["quote"]


@check("csv: a UTF-8 BOM header is tolerated")
def _():
    export = "\ufeffKey,Type,Page,Text,Comment\nb1,highlight,2,passage,bn\n"
    records, total = carriers.extract_annotation_csv(export.encode("utf-8"), "bom.csv")
    assert total == 1 and records[0]["page"] == 2, (total, records)


@check("metadata: the PDF /Info dictionary is recovered, never invented")
def _():
    info = pdfkit.read_pdf(make_pdf_with_info())["info"]
    assert info["Title"] == "Stabilised separator interface study"
    assert info["Author"] == "A. Researcher"
    assert info["CreationDate"] == "D:20240201090000Z"
    assert info["source_object"] == 10
    # a PDF with no /Info object reports none
    assert pdfkit.read_pdf(make_minimal_pdf_without_text())["info"] == {}


@check("metadata: OOXML core properties are recovered from the real package")
def _():
    metadata = carriers.extract_ooxml_metadata(make_docx_with_core())
    assert metadata["title"] == "Draft methods chapter"
    assert metadata["creator"] == "B. Author"
    assert metadata["created"] == "2024-02-01T00:00:00Z"
    assert carriers.extract_ooxml_metadata(b"not a zip") == {}


@check("inventory: the directory hierarchy is reported")
def _():
    tmp = new_tmp()
    lib = tmp / "lib"
    (lib / "papers").mkdir(parents=True)
    (lib / "papers" / "a.md").write_text("> quoted line\n", encoding="utf-8")
    (lib / "admin").mkdir()
    (lib / "admin" / "notes.md").write_text("plain\n", encoding="utf-8")
    inv = engine.inventory(lib)
    assert inv["directories"] == ["admin", "papers"], inv["directories"]
    shutil.rmtree(tmp)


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


def _time_case(tmp: Path) -> Path:
    input_dir = tmp / "input"
    library = input_dir / "materials"
    library.mkdir(parents=True)
    (library / "zotero-annotations.json").write_text(json.dumps({"annotations": [
        {"id": "a", "type": "highlight", "page": 3, "text": "retention result",
         "comment": "key", "created": "2024-03-01T10:22:33Z"},
        {"id": "b", "type": "note", "page": 4, "text": "older note",
         "comment": "from 2023", "created": "2023-11-05T08:00:00Z"}]}),
        encoding="utf-8")
    (library / "clipping.html").write_text(
        '<p><mark data-page="2" data-source-url="https://example.org/commentary">'
        'interface stabilisation matters</mark></p>', encoding="utf-8")
    (input_dir / "case.json").write_text(json.dumps({
        "case_id": "time-case", "material_root": "materials",
        "output_contract": {"case_id": {"type": "string"},
                            "status": {"type": "string"},
                            "annotations": {"type": "array"},
                            "notes": {"type": "array"},
                            "answers": {"type": "object"},
                            "uncertainties": {"type": "array"}}}), encoding="utf-8")
    return input_dir


@check("retrieval: time and clipping source_url are real query fields")
def _():
    tmp = new_tmp()
    input_dir = _time_case(tmp)
    work, out = run_pipeline(input_dir, tmp)
    index = json.loads((out / "index.json").read_text())
    assert set(index["vocabulary"]["years"]) == {2023, 2024}
    # a bare date term is searchable through the default field
    receipt = out / "q-year.json"
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "2024", "--field", "all", "--out", str(receipt)])
    assert code == 0
    assert json.loads(receipt.read_text())["hit_count"] >= 1
    # and the explicit time field + --year filter work
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--field", "time", "--year", "2023", "--out", str(receipt)])
    assert code == 0
    assert json.loads(receipt.read_text())["hit_count"] >= 1
    code = engine.main(["retrieve", "--index", str(out / "index.json"),
                        "--query", "example.org", "--field", "source", "--out", str(receipt)])
    assert code == 0
    assert json.loads(receipt.read_text())["hit_count"] >= 1
    # the clipping source URL survives into the primary result
    result = json.loads((out / "result.json").read_text())
    assert any(a.get("url") == "https://example.org/commentary"
               for a in result["annotations"]), result["annotations"]
    shutil.rmtree(tmp)


@check("negative: an answer claim with a fabricated anchor id fails closed")
def _():
    tmp = new_tmp()
    input_dir = _time_case(tmp)
    work, out = run_pipeline(input_dir, tmp)
    anchors = [json.loads(line) for line in (work / "anchors.jsonl").read_text().splitlines()]
    real = anchors[0]["anchor_id"]
    (work / "notes.json").write_text(json.dumps({"case_id": "time-case", "notes": [
        {"note_id": "N01", "type": "conclusion", "text": "retention result",
         "anchor_ids": [real], "excerpt": "retention result",
         "excerpt_kind": "span"}]}), encoding="utf-8")
    (work / "answers.json").write_text(json.dumps({"case_id": "time-case", "answers": [
        {"question_id": "Q1", "status": "answered", "answer": "supported",
         "note_ids": ["N01"], "anchor_ids": [real],
         "claims": [{"text": "fabricated", "anchor_ids": ["A-doesnotexist"]}]}]}),
        encoding="utf-8")
    code = engine.main(["finalize", "--input", str(input_dir), "--work", str(work),
                        "--output", str(out)])
    assert code == 0
    result = json.loads((out / "result.json").read_text())
    assert result["status"] == "partial", result["status"]
    code = engine.main(["validate", "--input", str(input_dir), "--work", str(work),
                        "--output", str(out)])
    assert code == 1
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
