#!/usr/bin/env python3
"""Carrier layer: read annotation evidence from every supported file type.

Supported carriers (standard library only):

* PDF embedded annotations (``/Highlight``, ``/Underline``, ``/StrikeOut``,
  ``/Squiggly``, ``/Text``, ``/FreeText``, ``/Ink``, shapes, stamps, ...)
  with page, rectangle, quad-points, colour, author, timestamps and source id;
* sidecar JSON/JSONL exports (Zotero-style ``annotations.json``,
  ``highlights.json``, ``notes.json``, generic indexed lists);
* HTML web clippings (``<mark>``, ``<blockquote>``, ``data-page``, element ids);
* DOCX/PPTX/XLSX comments and highlight runs from their OOXML package;
* plain text / Markdown reading notes that quote a passage with an explicit
  page label or a line locator.

Every candidate keeps the raw value it came from and an explicit uncertainty
list.  Nothing is inferred from a filename or a domain label.
"""
from __future__ import annotations

import hashlib
import html.parser
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pdfkit

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".tex", ".csv", ".tsv",
                 ".log", ".json", ".jsonl", ".yaml", ".yml", ".html", ".htm",
                 ".xml", ".unknownext"}
OFFICE_SUFFIXES = {".docx", ".pptx", ".xlsx"}

_PAGE_KEYS = ("page", "page_number", "pageno", "pageNo", "page_index", "pageNum")
_RECT_KEYS = ("rect", "bounds", "bbox", "position", "coords", "coordinates",
              "boxes", "rects")
_TEXT_KEYS = ("text", "selected_text", "passage", "quote", "excerpt", "snippet",
              "highlight", "highlighted_text")
_NOTE_KEYS = ("comment", "note", "annotation", "memo", "contents", "body")
_TYPE_KEYS = ("type", "subtype", "kind", "annotation_type", "category")
_COLOR_KEYS = ("color", "colour", "colorCode", "highlight_color", "color_code",
               "colourName")
_AUTHOR_KEYS = ("author", "creator", "user", "by", "addedBy")
_TIME_KEYS = ("created", "createdAt", "date", "timestamp", "time", "modified",
              "modifiedAt")
_ID_KEYS = ("id", "uuid", "guid", "annotation_id", "annotationID", "key")
_TAG_KEYS = ("tags", "tag", "labels", "keywords")
_URL_KEYS = ("url", "source_url", "href")
_ALL_KEYS = (_PAGE_KEYS + _RECT_KEYS + _TEXT_KEYS + _NOTE_KEYS + _TYPE_KEYS +
             _COLOR_KEYS + _AUTHOR_KEYS + _TIME_KEYS + _ID_KEYS + _TAG_KEYS)

_NAMED_COLOURS = {
    "yellow": "#ffff00", "red": "#ff0000", "green": "#00ff00",
    "blue": "#0000ff", "cyan": "#00ffff", "magenta": "#ff00ff",
    "orange": "#ffa500", "purple": "#800080", "grey": "#808080",
    "gray": "#808080", "pink": "#ffc0cb", "black": "#000000",
    "white": "#ffffff", "bright green": "#00ff00",
}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def decode_text(data: bytes) -> tuple:
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "gb18030", "cp1252", "latin-1"):
        try:
            return data.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace"), "utf-8-replace"


def _first(record: dict, keys):
    for key in keys:
        if key in record and record[key] not in (None, "", []):
            return key, record[key]
    return None, None


def colour_from_value(value) -> tuple:
    """Return ``(hex, raw)`` for a colour value without inventing a label."""
    if value is None:
        return None, None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _NAMED_COLOURS:
            return _NAMED_COLOURS[text], value
        if re.fullmatch(r"#[0-9a-f]{3}", text):
            return "#%s%s%s" % (text[1] * 2, text[2] * 2, text[3] * 2), value
        if re.fullmatch(r"#[0-9a-f]{6}", text):
            return text, value
        if re.fullmatch(r"[0-9a-f]{6}", text):
            return "#" + text, value
        return None, value
    if isinstance(value, (list, tuple)):
        numbers = [float(v) for v in value if isinstance(v, (int, float))]
        if len(numbers) >= 3:
            if all(0 <= n <= 1 for n in numbers):
                rgb = [int(round(n * 255)) for n in numbers[:3]]
            else:
                rgb = [int(round(max(0, min(255, n)))) for n in numbers[:3]]
            return "#%02x%02x%02x" % tuple(rgb), list(value)
        if len(numbers) == 1:
            grey = int(round(numbers[0] * 255)) if numbers[0] <= 1 else int(round(numbers[0]))
            grey = max(0, min(255, grey))
            return "#%02x%02x%02x" % (grey, grey, grey), list(value)
        return None, list(value)
    if isinstance(value, dict):
        for key in ("hex", "hexValue", "value"):
            if key in value:
                return colour_from_value(value[key])
        rgb = None
        for key in ("r", "red"):
            if key in value:
                rgb = [value.get("r", value.get("red")),
                       value.get("g", value.get("green")),
                       value.get("b", value.get("blue"))]
                break
        if rgb and all(isinstance(v, (int, float)) for v in rgb):
            return colour_from_value(rgb)
    return None, value


def normalize_rect(value, page_size=None):
    """Return ``(rect, normalized, space_note)`` for a rectangle-like value."""
    if isinstance(value, dict):
        for key in ("x1", "left", "x"):
            if key in value:
                value = [value.get("x1", value.get("left", value.get("x", 0))),
                         value.get("y1", value.get("top", value.get("y", 0))),
                         value.get("x2", value.get("right", 0)),
                         value.get("y2", value.get("bottom", 0))]
                break
    if not isinstance(value, (list, tuple)):
        return None, None, "unsupported_rect_value"
    numbers = [float(v) for v in value if isinstance(v, (int, float))]
    if len(numbers) == 4:
        rect = numbers
    elif len(numbers) >= 8:
        xs = numbers[0::2]
        ys = numbers[1::2]
        rect = [min(xs), min(ys), max(xs), max(ys)]
    else:
        return None, None, "rect_needs_4_or_8_numbers"
    if all(0.0 <= v <= 1.0 for v in rect):
        return rect, {"left": rect[0], "bottom": rect[1],
                      "right": rect[2], "top": rect[3]}, "normalized_0_1"
    if page_size and len(page_size) == 2 and page_size[0] and page_size[1]:
        width, height = float(page_size[0]), float(page_size[1])
        return rect, {"left": round(rect[0] / width, 6),
                      "bottom": round(rect[1] / height, 6),
                      "right": round(rect[2] / width, 6),
                      "top": round(rect[3] / height, 6)}, "page_units"
    return rect, None, "raw_units_unknown_space"


# --------------------------------------------------------------------------
# JSON / JSONL sidecars
# --------------------------------------------------------------------------
def _looks_like_annotation(record: dict) -> bool:
    if not isinstance(record, dict):
        return False
    hits = sum(1 for key in record if key in _ALL_KEYS)
    return hits >= 2


def _annotation_lists(document) -> list:
    found = []

    def walk(node, path):
        if isinstance(node, list):
            dicts = [item for item in node if isinstance(item, dict)]
            if dicts and any(_looks_like_annotation(item) for item in dicts[:8]):
                found.append((path, node))
            for index, item in enumerate(node):
                walk(item, path + [index])
        elif isinstance(node, dict):
            for key, value in node.items():
                walk(value, path + [key])

    walk(document, [])
    return found


def _json_annotation_candidates(document, source_path, base_pointer="", limit=None,
                                keep_raw=False):
    """Return sidecar candidates, bounded by ``limit`` when supplied.

    ``keep_raw`` defaults to False for the bulk sidecar path: the full source
    record is not needed downstream (the JSON pointer locator keeps provenance)
    and retaining it doubles the resident size of a large export.  The count of
    all matching records is returned to the caller via ``candidate_total`` in
    :func:`extract_carrier`; here we only materialise up to ``limit``.
    """
    candidates = []
    for path, rows in _annotation_lists(document):
        for index, record in enumerate(rows):
            if not isinstance(record, dict):
                continue
            if limit is not None and len(candidates) >= limit:
                return candidates
            pointer = "/".join([base_pointer.lstrip("/")] + [str(p) for p in path] +
                               [str(index)]).strip("/")
            candidates.append(_candidate_from_record(record, source_path, pointer,
                                                     keep_raw=keep_raw))
    return candidates


def _count_json_annotation_records(document) -> int:
    total = 0
    for _path, rows in _annotation_lists(document):
        total += sum(1 for item in rows if isinstance(item, dict))
    return total


def _candidate_from_record(record: dict, source_path: str, pointer: str,
                           keep_raw: bool = False) -> dict:
    uncertainty = []
    page_key, page_value = _first(record, _PAGE_KEYS)
    page = None
    page_basis = None
    if isinstance(page_value, str) and re.fullmatch(r"\s*\d{1,7}\s*", page_value):
        # A delimited export gives every field as text; a digits-only page
        # column is still a real page number.  Anything else stays unparsed.
        page_value = int(page_value.strip())
    if isinstance(page_value, (int, float)) and not isinstance(page_value, bool):
        page = int(page_value)
        page_basis = "supplied_%s" % page_key
        uncertainty.append("page_numbering_basis_unverified: the sidecar does not "
                           "state whether '%s' is 0- or 1-based" % page_key)
    rect_key, rect_value = _first(record, _RECT_KEYS)
    rect, normalized, space_note = normalize_rect(rect_value)
    if rect_key and rect is None:
        uncertainty.append("rectangle_not_interpreted: %s" % space_note)
    colour_hex, colour_raw = colour_from_value(_first(record, _COLOR_KEYS)[1])
    _text_key, text_value = _first(record, _TEXT_KEYS)
    _note_key, note_value = _first(record, _NOTE_KEYS)
    _type_key, type_value = _first(record, _TYPE_KEYS)
    _author_key, author_value = _first(record, _AUTHOR_KEYS)
    _time_key, time_value = _first(record, _TIME_KEYS)
    _id_key, id_value = _first(record, _ID_KEYS)
    _url_key, url_value = _first(record, _URL_KEYS)
    tags = record.get("tags") or record.get("labels") or record.get("keywords") or []
    if not isinstance(tags, list):
        tags = [tags]
    return {
        "carrier": "sidecar_json",
        "locator": {"type": "json_pointer", "pointer": "/" + pointer,
                    "source_path": source_path},
        "raw_subtype": str(type_value) if type_value is not None else None,
        "type": _canonical_type(type_value),
        "page": page,
        "page_basis": page_basis,
        "rect": rect,
        "normalized": normalized,
        "coordinate_space": space_note if rect is not None else None,
        "colour_hex": colour_hex,
        "colour_raw": colour_raw,
        "contents": (str(note_value) if note_value is not None else None),
        "quote": (str(text_value) if text_value is not None else None),
        "author": (str(author_value) if author_value is not None else None),
        "created": (str(time_value) if time_value is not None else None),
        "modified": None,
        "source_id": (str(id_value) if id_value is not None else None),
        "url": (str(url_value) if url_value is not None else None),
        "tags": [str(tag) for tag in tags if tag not in (None, "")],
        "text_span": (str(text_value) if text_value is not None else None),
        "span_method": "sidecar_field" if text_value is not None else "none",
        "span_confidence": "high" if text_value is not None else "none",
        "raw": record if keep_raw else None,
        "uncertainty": uncertainty,
    }


def _canonical_type(value) -> str:
    if value is None:
        return "other"
    text = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    mapping = {
        "highlight": "highlight", "highlighting": "highlight",
        "underline": "underline", "strikeout": "strikeout",
        "strikethrough": "strikeout", "squiggly": "squiggly",
        "note": "sticky_note", "annotation": "sticky_note",
        "text": "sticky_note", "freetext": "free_text",
        "ink": "ink", "handwriting": "ink", "drawing": "ink",
        "square": "square", "rect": "square", "rectangle": "square",
        "circle": "circle", "ellipse": "circle", "line": "line",
        "polygon": "polygon", "polyline": "polyline", "stamp": "stamp",
        "caret": "caret", "comment": "sticky_note",
    }
    return mapping.get(text, text or "other")


# --------------------------------------------------------------------------
# Markdown / plain-text reading notes
# --------------------------------------------------------------------------
_PAGE_INLINE = re.compile(r"(?:^|[\s(\[])(?:p|pp|page|pages)\.?\s*(\d{1,4})",
                          re.IGNORECASE)
_MD_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_MD_BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")
_ATTR = re.compile(r"([a-zA-Z_:][\w:.-]*)\s*=\s*\"([^\"]*)\"")


def extract_markdown_anchors(text: str, source_path: str, limit=None) -> list:
    lines = text.splitlines()
    candidates = []

    # '>' block quotes with an optional page label on the block or next line.
    index = 0
    while index < len(lines):
        match = _MD_QUOTE.match(lines[index])
        if not match:
            index += 1
            continue
        block = []
        start = index
        while index < len(lines):
            inner = _MD_QUOTE.match(lines[index])
            if not inner:
                break
            block.append(inner.group(1))
            index += 1
        quote = "\n".join(part for part in block if part.strip())
        following = lines[index] if index < len(lines) else ""
        page = None
        label = None
        page_match = _PAGE_INLINE.search(following) or _PAGE_INLINE.search(quote)
        if page_match:
            page = int(page_match.group(1))
            label = page_match.group(0).strip()
        candidates.append(_text_candidate("markdown_quote", source_path,
                                          start + 1, quote, page, label))
        if limit is not None and len(candidates) >= limit:
            return candidates

    # inline quote::comment bullets
    for number, line in enumerate(lines, 1):
        bullet = _MD_BULLET.match(line)
        if not bullet:
            continue
        body = bullet.group(1)
        if "::" not in body:
            continue
        quote, _, comment = body.partition("::")
        page_match = _PAGE_INLINE.search(body)
        page = int(page_match.group(1)) if page_match else None
        candidate = _text_candidate("markdown_inline", source_path, number,
                                    quote.strip(), page,
                                    page_match.group(0).strip() if page_match else None)
        candidate["contents"] = comment.strip() or None
        candidates.append(candidate)
        if limit is not None and len(candidates) >= limit:
            return candidates
    return candidates


def _text_candidate(carrier, source_path, line, quote, page, label) -> dict:
    uncertainty = []
    page_basis = None
    if page is not None:
        page_basis = "inline_text_label"
        uncertainty.append("page_taken_from_prose_label; the label was not "
                           "cross-checked against the document's own page")
    return {
        "carrier": carrier,
        "locator": {"type": "line", "line": line, "source_path": source_path,
                    "label": label},
        "raw_subtype": None,
        "type": "note" if carrier == "markdown_inline" else "quoted_passage",
        "page": page,
        "page_basis": page_basis,
        "rect": None,
        "normalized": None,
        "coordinate_space": None,
        "colour_hex": None,
        "colour_raw": None,
        "contents": None,
        "quote": quote or None,
        "author": None,
        "created": None,
        "modified": None,
        "source_id": None,
        "url": None,
        "tags": [],
        "text_span": quote or None,
        "span_method": "note_text",
        "span_confidence": "high" if quote else "none",
        "raw": {"line": line, "quote": quote, "label": label},
        "uncertainty": uncertainty,
    }


# --------------------------------------------------------------------------
# HTML clippings
# --------------------------------------------------------------------------
class _ClippingParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.candidates = []
        self.current = None
        self.heading = None
        self.sequence = 0
        self.anchor_id = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag in ("mark", "blockquote") or (
                tag == "span" and "highlight" in attr.get("class", "").lower()):
            self.sequence += 1
            self.current = {
                "tag": tag, "attrs": attr, "text": [],
                "page": attr.get("data-page") or attr.get("data-page-number"),
                "id": attr.get("id"), "source_url": attr.get("data-source-url"),
            }
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.current is not None and self.stack and self.stack[-1] == tag:
            self.stack.pop()
            self.candidates.append(self.current)
            self.current = None

    def handle_data(self, data):
        if self.current is not None:
            self.current["text"].append(data)


def extract_html_anchors(text: str, source_path: str, limit=None) -> list:
    parser = _ClippingParser()
    try:
        parser.feed(text)
    except Exception:
        return []
    candidates = []
    for item in parser.candidates:
        if limit is not None and len(candidates) >= limit:
            break
        quote = " ".join("".join(item["text"]).split())
        page = None
        page_basis = None
        uncertainty = []
        if item["page"] and str(item["page"]).strip().isdigit():
            page = int(str(item["page"]).strip())
            page_basis = "html_data_attribute"
            uncertainty.append("page_from_data_attribute_not_cross_checked")
        locator = {"type": "html_element", "element": item["tag"],
                   "element_id": item["id"], "source_path": source_path}
        candidates.append({
            "carrier": "html_clipping",
            "locator": locator,
            "raw_subtype": None,
            "type": "clipping_fragment",
            "page": page,
            "page_basis": page_basis,
            "rect": None,
            "normalized": None,
            "coordinate_space": None,
            "colour_hex": None,
            "colour_raw": None,
            "contents": None,
            "quote": quote or None,
            "author": None,
            "created": None,
            "modified": None,
            "source_id": item["id"],
            "url": item["source_url"],
            "tags": [],
            "text_span": quote or None,
            "span_method": "html_fragment",
            "span_confidence": "high" if quote else "none",
            "raw": {"tag": item["tag"], "attrs": item["attrs"]},
            "uncertainty": uncertainty,
        })
    return candidates


# --------------------------------------------------------------------------
# OOXML (DOCX / PPTX / XLSX)
# --------------------------------------------------------------------------
def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def attr(element, name):
    """Read an attribute by local name, ignoring any XML namespace prefix."""
    if name in element.attrib:
        return element.attrib[name]
    for key, value in element.attrib.items():
        if local(key) == name:
            return value
    return None


def _xml_text(element) -> str:
    parts = [node.text for node in element.iter() if local(node.tag) == "t" and node.text]
    return " ".join(" ".join("".join(parts).split()).split())


def extract_docx(data: bytes, source_path: str) -> list:
    candidates = []
    try:
        with zipfile.ZipFile(_BytesReader(data)) as archive:
            names = set(archive.namelist())
            comment_text = {}
            if "word/comments.xml" in names:
                root = ET.fromstring(archive.read("word/comments.xml"))
                for comment in root.iter():
                    if local(comment.tag) != "comment":
                        continue
                    cid = attr(comment, "id")
                    comment_text[str(cid)] = {
                        "text": _xml_text(comment),
                        "author": attr(comment, "author"),
                        "date": attr(comment, "date"),
                        "initials": attr(comment, "initials"),
                    }
            comment_paragraph = {}
            highlights = []
            if "word/document.xml" in names:
                root = ET.fromstring(archive.read("word/document.xml"))
                paragraph = 0
                for element in root.iter():
                    if local(element.tag) != "p":
                        continue
                    paragraph += 1
                    paragraph_text = _xml_text(element)
                    seen_highlight = None
                    for child in element.iter():
                        name = local(child.tag)
                        if name == "commentRangeStart":
                            comment_paragraph[str(attr(child, "id"))] = paragraph
                        elif name == "highlight" and seen_highlight is None:
                            seen_highlight = attr(child, "val")
                    if seen_highlight is not None:
                        highlights.append((paragraph, seen_highlight, paragraph_text))
            for cid, info in sorted(comment_text.items(), key=lambda kv: kv[0]):
                candidates.append(_ooxml_candidate(
                    "docx_comment", source_path,
                    {"type": "comment", "comment_id": cid,
                     "paragraph": comment_paragraph.get(cid),
                     "part": "word/comments.xml"},
                    info["text"], None, info["author"], info["date"],
                    referenced_paragraph=comment_paragraph.get(cid)))
            for index, (paragraph, value, paragraph_text) in enumerate(
                    sorted(highlights, key=lambda item: (item[0], str(item[1]))), 1):
                colour_hex, _raw = colour_from_value(value)
                candidates.append(_ooxml_candidate(
                    "docx_highlight", source_path,
                    {"type": "paragraph_highlight", "paragraph": paragraph,
                     "part": "word/document.xml", "index": index},
                    None, paragraph_text, None, None, colour_hex=colour_hex,
                    page=None, referenced_paragraph=paragraph))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError):
        return None
    return candidates


def extract_pptx(data: bytes, source_path: str) -> list:
    candidates = []
    try:
        with zipfile.ZipFile(_BytesReader(data)) as archive:
            names = sorted(archive.namelist())
            for name in names:
                if re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name):
                    slide = int(re.search(r"(\d+)", name).group(1))
                    root = ET.fromstring(archive.read(name))
                    for element in root.iter():
                        if local(element.tag) == "highlight":
                            value = attr(element, "val")
                            colour_hex, _raw = colour_from_value(value)
                            candidates.append(_ooxml_candidate(
                                "pptx_highlight", source_path,
                                {"type": "text_highlight", "slide": slide, "part": name},
                                None, value, None, None, colour_hex=colour_hex,
                                page=slide))
                elif re.fullmatch(r"ppt/comments/comment(\d+)\.xml", name):
                    root = ET.fromstring(archive.read(name))
                    for comment in root.iter():
                        if local(comment.tag) != "cm":
                            continue
                        text = _xml_text(comment)
                        candidates.append(_ooxml_candidate(
                            "pptx_comment", source_path,
                            {"type": "comment", "part": name},
                            text, None, attr(comment, "authorId"),
                            attr(comment, "dt"), page=None))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError):
        return None
    return candidates


def extract_xlsx(data: bytes, source_path: str) -> list:
    candidates = []
    try:
        with zipfile.ZipFile(_BytesReader(data)) as archive:
            names = sorted(archive.namelist())
            for name in names:
                match = re.fullmatch(r"xl/comments(\d*)\.xml", name)
                if not match:
                    continue
                sheet_index = match.group(1) or "1"
                root = ET.fromstring(archive.read(name))
                for comment in root.iter():
                    if local(comment.tag) != "comment":
                        continue
                    ref = attr(comment, "ref")
                    candidates.append(_ooxml_candidate(
                        "xlsx_comment", source_path,
                        {"type": "cell_comment", "cell": ref, "part": name,
                         "sheet_index": sheet_index},
                        _xml_text(comment), None, None, None, page=None))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError):
        return None
    return candidates


def _ooxml_candidate(carrier, source_path, locator, contents, quote, author,
                     created, colour_hex=None, page=None,
                     referenced_paragraph=None) -> dict:
    uncertainty = []
    if referenced_paragraph is None and carrier in ("docx_comment", "docx_highlight"):
        uncertainty.append("paragraph_index_unavailable")
    return {
        "carrier": carrier,
        "locator": dict(locator, source_path=source_path),
        "raw_subtype": locator.get("type"),
        "type": _canonical_type(locator.get("type")),
        "page": page,
        "page_basis": "ooxml_locator" if page is not None else None,
        "rect": None,
        "normalized": None,
        "coordinate_space": None,
        "colour_hex": colour_hex,
        "colour_raw": None,
        "contents": contents,
        "quote": quote,
        "author": author,
        "created": created,
        "modified": None,
        "source_id": locator.get("comment_id") or locator.get("cell"),
        "url": None,
        "tags": [],
        "text_span": quote or contents,
        "span_method": "ooxml",
        "span_confidence": "high" if (quote or contents) else "none",
        "raw": locator,
        "uncertainty": uncertainty,
    }


class _BytesReader:
    """Minimal seekable bytes reader so ``zipfile`` works from an in-memory buffer."""

    def __init__(self, data: bytes):
        import io
        self._buffer = io.BytesIO(data)

    def __getattr__(self, name):
        return getattr(self._buffer, name)


# --------------------------------------------------------------------------
# PDF carrier
# --------------------------------------------------------------------------
def extract_pdf(data: bytes, source_path: str, want_text: bool = True,
                candidate_limit=None) -> dict:
    result = pdfkit.read_pdf(data, want_text=want_text)
    candidates = []
    total_annotations = len(result["annotations"])
    limit = candidate_limit if candidate_limit is not None else total_annotations
    for record in result["annotations"][:limit]:
        page_index = record.get("page_index")
        page_text = ""
        if want_text and page_index is not None and page_index < len(result["page_text"]):
            page_text = result["page_text"][page_index]["text"]
        runs = []
        if want_text and page_index is not None and page_index < len(result.get("page_runs", [])):
            runs = result["page_runs"][page_index]
        span = ""
        span_method = "annotation_contents"
        span_confidence = "high" if record.get("contents") else "none"
        if runs:
            span, span_method, span_confidence = pdfkit.span_for_geometry(
                runs, record.get("rect"), record.get("quadpoints"))
        uncertainty = []
        if page_index is None:
            uncertainty.append("annotation_not_reachable_from_a_page_annot_array")
        if record.get("type") == "highlight" and not span:
            uncertainty.append("highlighted_span_text_not_recovered_from_text_layer")
        candidates.append({
            "carrier": "pdf_annotation",
            "locator": {"type": "pdf_object", "subtype": record.get("raw_subtype"),
                        "page_index": page_index,
                        "annotation_id": record.get("annotation_id"),
                        "source_path": source_path},
            "raw_subtype": record.get("raw_subtype"),
            "type": record.get("type"),
            "page": page_index,
            "page_basis": "pdf_page_tree_0_based" if page_index is not None else None,
            "page_label": None,
            "rect": record.get("rect"),
            "quadpoints": record.get("quadpoints"),
            "normalized": record.get("normalized"),
            "coordinate_space": "pdf_user_bottom_left",
            "colour_hex": record.get("colour_hex"),
            "colour_raw": record.get("colour_raw"),
            "interior_hex": record.get("interior_hex"),
            "contents": record.get("contents"),
            "quote": span or None,
            "author": record.get("author"),
            "created": record.get("created"),
            "modified": record.get("modified"),
            "source_id": record.get("annotation_id"),
            "url": None,
            "tags": [],
            "text_span": span or None,
            "page_text": page_text or None,
            "span_method": span_method,
            "span_confidence": span_confidence,
            "opacity": record.get("opacity"),
            "reply_to": record.get("reply_to"),
            "raw": {"page_index": page_index, "rect": record.get("rect"),
                    "quadpoints": record.get("quadpoints"),
                    "colour_raw": record.get("colour_raw")},
            "uncertainty": uncertainty,
        })
    return {
        "status": "extracted",
        "method": "stdlib_pdf_scanner",
        "candidates": candidates,
        "candidate_total": total_annotations,
        "document": {
            "page_count": result["page_count"],
            "page_text": result["page_text"],
            "objects": result["objects"],
            "packed_objects": result["packed_objects"],
            "orphans": result["orphans"],
            "metadata": result.get("info") or {},
        },
        "notes": [],
    }


_PAGE_RUN_CACHE: dict = {}


def _runs_for_page(result: dict, page: dict) -> list:  # pragma: no cover - compatibility shim
    return []


# --------------------------------------------------------------------------
# dispatcher
# --------------------------------------------------------------------------
def _iter_byte_lines(data: bytes):
    """Yield ``data`` line by line without materialising a list of lines.

    ``bytes.splitlines()`` (and ``io.BytesIO`` iteration) would build a copy of
    the whole export as a list of line objects.  A sidecar export can be large,
    so this walks the byte buffer once and yields one line at a time; each line
    is released after it is parsed.
    """
    start = 0
    n = len(data)
    while start < n:
        end = data.find(b"\n", start)
        if end < 0:
            end = n
        yield data[start:end]
        start = end + 1


def _jsonl_annotation_candidates(data: bytes, source_path: str, limit=None):
    """Stream a JSONL export line by line from its raw bytes.

    The bytes are already bounded by the caller (<= the per-file read cap), so
    the whole-file text is never decoded into a second resident copy and no
    list of all records is built: each line is parsed, counted, and discarded
    unless it is one of the first ``limit`` annotation records.  Returns
    ``(candidates, total_records)`` so the caller can report how many records
    were seen versus kept.
    """
    records = []
    total = 0
    for number, raw in enumerate(_iter_byte_lines(data), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and _looks_like_annotation(row):
            total += 1
            if limit is None or len(records) < limit:
                records.append(_candidate_from_record(row, source_path,
                                                      "line%d" % number,
                                                      keep_raw=False))
    return records, total


def extract_carrier(path: Path, data: bytes, want_text: bool = True,
                    candidate_limit=None):
    """Return an extraction dict, or ``None`` when the suffix is unsupported.

    ``candidate_limit`` bounds how many annotation candidates are materialised;
    the true record count is still reported as ``candidate_total`` so a capped
    extraction stays honest instead of silently losing evidence.
    """
    suffix = path.suffix.lower()
    name = path.name.lower()
    if suffix == ".pdf":
        result = extract_pdf(data, str(path), want_text=want_text,
                             candidate_limit=candidate_limit)
        return result
    if suffix in OFFICE_SUFFIXES:
        if suffix == ".docx":
            candidates = extract_docx(data, str(path))
        elif suffix == ".pptx":
            candidates = extract_pptx(data, str(path))
        else:
            candidates = extract_xlsx(data, str(path))
        if candidates is None:
            return {"status": "failed", "method": "ooxml",
                    "candidates": [], "document": {},
                    "notes": ["OOXML container could not be read"]}
        candidates, total = _cap_candidates(candidates, candidate_limit)
        return {"status": "extracted", "method": "ooxml",
                "candidates": candidates, "candidate_total": total,
                "document": {"metadata": extract_ooxml_metadata(data)},
                "notes": []}
    if suffix in (".csv", ".tsv"):
        csv_result = extract_annotation_csv(data, str(path), limit=candidate_limit)
        if csv_result is not None:
            records, total = csv_result
            return {"status": "extracted" if records else "skipped",
                    "method": "csv_annotations", "candidates": records,
                    "candidate_total": total, "document": {}, "notes": []}
        # Not an annotation export: fall through to the plain-text carrier.
    if suffix in (".json", ".jsonl"):
        if suffix == ".json":
            text, _encoding = decode_text(data)
            try:
                document = json.loads(text)
            except ValueError:
                return {"status": "failed", "method": "json",
                        "candidates": [], "document": {},
                        "notes": ["JSON parse error"]}
            records = _json_annotation_candidates(
                document, str(path), limit=candidate_limit, keep_raw=False)
            total = _count_json_annotation_records(document)
            del document, text
        else:
            records, total = _jsonl_annotation_candidates(
                data, str(path), limit=candidate_limit)
        return {"status": "extracted" if records else "skipped",
                "method": "json_sidecar", "candidates": records,
                "candidate_total": total, "document": {}, "notes": []}
    if suffix in (".html", ".htm"):
        text, _encoding = decode_text(data)
        candidates, total = _cap_candidates(
            extract_html_anchors(text, str(path), limit=candidate_limit), candidate_limit)
        return {"status": "extracted", "method": "html",
                "candidates": candidates, "candidate_total": total,
                "document": {}, "notes": []}
    if suffix in (".md", ".markdown"):
        text, _encoding = decode_text(data)
        candidates, total = _cap_candidates(
            extract_markdown_anchors(text, str(path), limit=candidate_limit), candidate_limit)
        return {"status": "extracted", "method": "markdown",
                "candidates": candidates, "candidate_total": total,
                "document": {}, "notes": []}
    if suffix in TEXT_SUFFIXES:
        text, encoding = decode_text(data)
        candidates, total = _cap_candidates(
            extract_markdown_anchors(text, str(path), limit=candidate_limit), candidate_limit)
        return {"status": "extracted", "method": "text_" + encoding,
                "candidates": candidates, "candidate_total": total,
                "document": {}, "notes": []}
    return None


def _cap_candidates(candidates, limit):
    if candidates is None:
        return [], 0
    total = len(candidates)
    if limit is not None and total > limit:
        return candidates[:limit], total
    return candidates, total


# --------------------------------------------------------------------------
# CSV / TSV annotation exports
# --------------------------------------------------------------------------
# A citation manager (Zotero, Mendeley, ...) exports annotations as a delimited
# table whose header names map onto the same roles as a JSON sidecar.  The
# header is the discriminator: a data table with unrelated columns is not
# treated as an annotation export and falls through to the text carrier.
_CSV_FAMILIES = (
    ("page", _PAGE_KEYS),
    ("rect", _RECT_KEYS),
    ("text", _TEXT_KEYS),
    ("comment", _NOTE_KEYS),
    ("type", _TYPE_KEYS),
    ("color", _COLOR_KEYS),
    ("author", _AUTHOR_KEYS),
    ("created", _TIME_KEYS),
    ("id", _ID_KEYS),
    ("tags", _TAG_KEYS),
    ("url", _URL_KEYS),
)
# Extra column names seen in real exports, keyed by the canonical role.
_CSV_EXTRA_ALIASES = {
    "page": ("pagenumber", "pageno", "pageindex", "pageid"),
    "text": ("annotationtext", "highlighttext", "markedtext", "selected"),
    "comment": ("annotationcomment", "usernote", "remark"),
    "created": ("dateadded", "datemodified", "added", "addeddate",
                "lastmodified"),
    "id": ("annotationkey", "itemkey"),
    "color": ("colorcode", "colourcode"),
    "type": ("annotationtype", "highlighttype"),
}


def _csv_header_role(header: str):
    key = re.sub(r"[^a-z0-9]", "", str(header).lower())
    if not key:
        return None
    for role, names in _CSV_FAMILIES:
        if key in {re.sub(r"[^a-z0-9]", "", n) for n in names}:
            return role
    for role, names in _CSV_EXTRA_ALIASES.items():
        if key in names:
            return role
    return None


def _csv_delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in (",", "\t", ";", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def _csv_shape(header) -> dict | None:
    """Return the column map when the header describes annotations."""
    if not header:
        return None
    mapping = {}
    for index, name in enumerate(header):
        role = _csv_header_role(name)
        if role and role not in mapping:
            mapping[role] = index
    # An annotation export must state the passage and/or a reader note, and at
    # least two recognisable roles; otherwise it is not this carrier.
    if len(mapping) < 2 or not ("text" in mapping or "comment" in mapping):
        return None
    return {"header": [str(h) for h in header], "columns": mapping}


def looks_like_annotation_csv(text: str):
    """Text-form probe used by tests: delimiter + column map, or ``None``."""
    import csv
    first_line = text.split("\n", 1)[0].rstrip("\r") if text else ""
    if not first_line:
        return None
    delimiter = _csv_delimiter(first_line)
    try:
        header = next(csv.reader([first_line], delimiter=delimiter), None)
    except ValueError:
        return None
    shape = _csv_shape(header)
    if shape is None:
        return None
    shape["delimiter"] = delimiter
    return shape


def extract_annotation_csv(data: bytes, source_path: str, limit=None):
    """Extract annotation rows from a CSV/TSV export, or ``None`` if not one.

    Returns ``(candidates, total_rows)`` so a capped extraction can report how
    many rows were seen versus kept.  Only the header line is decoded up front
    and the remaining rows are streamed one decoded line at a time, so the
    (possibly multi-megabyte) table is never materialised as a second full copy
    -- the same discipline the JSONL path uses.
    """
    import csv
    first_raw = b""
    for first_raw in _iter_byte_lines(data):
        if first_raw.strip():
            break
    first_line = first_raw.decode("utf-8", "replace").lstrip("\ufeff").rstrip("\r")
    if not first_line:
        return None
    delimiter = _csv_delimiter(first_line)
    try:
        header = next(csv.reader([first_line], delimiter=delimiter), None)
    except ValueError:
        return None
    shape = _csv_shape(header)
    if shape is None:
        return None
    columns = shape["columns"]
    header_names = shape["header"]
    rows = []
    total = 0

    def decoded_lines():
        # Keep the record terminator so ``csv`` can re-join a quoted field that
        # spans physical lines; dropping it silently concatenated the parts.
        for raw in _iter_byte_lines(data):
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            yield raw.decode("utf-8", "replace") + "\n"

    reader = csv.reader(decoded_lines(), delimiter=delimiter)
    next(reader, None)  # skip the header row
    for line_number, row in enumerate(reader, start=2):
        if not row or not any(str(cell).strip() for cell in row):
            continue
        record = {}
        for role, index in columns.items():
            if index < len(row):
                value = row[index]
                if value is not None and str(value).strip() != "":
                    record[role] = str(value)
        if not record:
            continue
        total += 1
        if limit is not None and len(rows) >= limit:
            continue
        candidate = _candidate_from_record(record, source_path,
                                           "row%d" % line_number, keep_raw=False)
        candidate["carrier"] = "csv_annotation"
        candidate["locator"] = {"type": "csv_row", "line": line_number,
                                "header": header_names, "source_path": source_path}
        rows.append(candidate)
    return rows, total


# --------------------------------------------------------------------------
# OOXML document properties
# --------------------------------------------------------------------------
def extract_ooxml_metadata(data: bytes) -> dict:
    """Read ``docProps/core.xml`` / ``docProps/app.xml`` when really present."""
    metadata = {}
    try:
        with zipfile.ZipFile(_BytesReader(data)) as archive:
            names = set(archive.namelist())
            if "docProps/core.xml" in names:
                root = ET.fromstring(archive.read("docProps/core.xml"))
                wanted = {"title": "title", "creator": "creator",
                          "subject": "subject", "description": "description",
                          "keywords": "keywords", "lastModifiedBy": "last_modified_by",
                          "revision": "revision", "created": "created",
                          "modified": "modified"}
                for element in root.iter():
                    name = local(element.tag)
                    if name in wanted and element.text and element.text.strip():
                        metadata[wanted[name]] = " ".join(element.text.split())
            if "docProps/app.xml" in names:
                root = ET.fromstring(archive.read("docProps/app.xml"))
                for element in root.iter():
                    name = local(element.tag)
                    if name in ("Application", "AppVersion", "Company") \
                            and element.text and element.text.strip():
                        metadata[name.lower()] = " ".join(element.text.split())
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError):
        return {}
    return metadata
