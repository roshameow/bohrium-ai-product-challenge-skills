#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Corpus loader: turn /input into numbered sources, sections and passages.

Reads the real materials instead of trusting labels:

* ``case.json`` is parsed and every inline document-like object is kept as a
  source; every record-like object is kept in ``records``;
* referenced files are discovered by extension and by the directories the case
  names (``sources/``, ``docs/``, ``papers/``, ``literature/``, ``materials/``,
  ``data/``), and read with a real parser for their type;
* PDF text is extracted from the content streams (FlateDecode) with a bounded
  ``pdftotext`` fallback only if a text layer is present; DOCX is read from the
  OOXML package; HTML is tag-stripped; CSV/TSV/JSON become structured sections.

Everything is deterministic: files are processed in sorted path order and the
canonical source order is (inline sources, then files).
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import zipfile
import zlib

from textutil import normalize, one_line, split_sentences, sha1

ENGINE_FILES = {"spec.json", "inspection.json", "result.json",
                "assessment_log.json", "evidence_matrix.json"}

TEXT_EXTS = {
    ".md": "markdown", ".markdown": "markdown", ".txt": "text",
    ".rst": "text", ".tex": "tex", ".bib": "bib", ".yaml": "text",
    ".yml": "text", ".html": "html", ".htm": "html", ".xml": "xml",
    ".json": "json", ".csv": "csv", ".tsv": "tsv", ".pdf": "pdf",
    ".docx": "docx", ".log": "text",
}
SOURCE_DIRS = ("sources", "docs", "papers", "literature", "materials", "corpus",
               "data", "references", "refs", "files", "inputs")
MAX_FILE_BYTES = 8_000_000
MAX_PASSAGES = 40_000
MAX_SOURCES = 400

DOC_KEYS = ("sources", "documents", "papers", "literature", "references",
            "articles", "studies", "corpus", "materials", "evidence",
            "items", "entries")
RECORD_KEYS = ("records", "extracted_records", "evidence_records",
               "annotations", "notes", "rows", "observations")
PROPOSAL_KEYS = ("claim", "idea", "novelty", "hypothes", "proposal",
                 "contribution", "innovation", "question", "objective",
                 "创新点", "创新性", "研究设想", "研究问题")

TEXT_FIELDS = ("text", "content", "body", "abstract", "full_text", "fulltext",
               "passage", "quote", "summary", "sections", "paragraphs",
               "snippet", "excerpt")
TITLE_FIELDS = ("title", "name", "heading", "label", "id", "identifier")
META_FIELDS = ("authors", "author", "year", "venue", "journal", "doi", "url",
               "source", "source_id", "kind", "type", "file", "path", "pages")


# ---------------------------------------------------------------------------
# File readers
# ---------------------------------------------------------------------------

def _decode_bytes(data):
    for enc in ("utf-8", "utf-8-sig", "utf-16", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def _pdf_unescape(raw):
    out = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
                       "(": "(", ")": ")", "\\": "\\"}
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
                continue
            if nxt.isdigit():
                j = i + 1
                oct_digits = ""
                while j < len(raw) and len(oct_digits) < 3 and raw[j].isdigit() and raw[j] < "8":
                    oct_digits += raw[j]
                    j += 1
                if oct_digits:
                    out.append(chr(int(oct_digits, 8)))
                    i = j
                    continue
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_TEXT_TOKEN_RE = re.compile(r"\((?:[^()\\]|\\.)*\)|<[0-9A-Fa-f\s]+>")
_TJ_ARRAY_RE = re.compile(r"\[(.*?)\]\s*TJ", re.S)
_TJ_TOKEN_RE = re.compile(r"\((?:[^()\\]|\\.)*\)|<[0-9A-Fa-f\s]+>")
_LINE_BREAK_RE = re.compile(r"(?:T\*|Td|TD|Tm|ET)\b")


def _pdf_text_from_stream(stream_bytes):
    """Extract visible text strings from one decompressed PDF content stream."""
    text = stream_bytes.decode("latin-1", "replace")
    out = []
    pos = 0
    for match in re.finditer(
            r"(\[(?:[^\[\]\\]|\\.)*\]\s*TJ)|((?:\((?:[^()\\]|\\.)*\)|<[0-9A-Fa-f\s]+>)\s*(?:Tj|'|\"))|"
            r"([A-Za-z*]+)|(\S)", text, re.S):
        array, single, op, other = match.groups()
        if array:
            inner = array[:array.rfind("]")]
            for tok in _TJ_TOKEN_RE.findall(inner):
                out.append(_pdf_token_text(tok))
        elif single:
            tok = single[:single.rfind(")") + 1] if single.lstrip().startswith("(") else \
                single[:single.rfind(">") + 1]
            out.append(_pdf_token_text(tok))
        elif op in ("T*", "Td", "TD", "ET"):
            out.append("\n")
    joined = "".join(out)
    joined = re.sub(r"[ \t]*\n[ \t]*", "\n", joined)
    return joined


def _pdf_token_text(tok):
    tok = tok.strip()
    if tok.startswith("("):
        return _pdf_unescape(tok[1:-1])
    if tok.startswith("<"):
        hexs = re.sub(r"\s+", "", tok[1:-1])
        if len(hexs) % 2:
            hexs = hexs[:-1]
        try:
            raw = bytes.fromhex(hexs)
        except ValueError:
            return ""
        if len(raw) % 2 == 0 and raw[:2] in (b"\xfe\xff",):
            try:
                return raw.decode("utf-16-be", "replace")
            except Exception:
                return ""
        return raw.decode("latin-1", "replace")
    return ""


def read_pdf(path, data=None):
    """Return (text, pages, notes) for a PDF, using its text layer only."""
    notes = []
    if data is None:
        with open(path, "rb") as handle:
            data = handle.read()
    streams = []
    for match in re.finditer(rb"stream\r?\n", data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end == -1:
            break
        streams.append(data[start:end].rstrip(b"\r\n"))
    parts = []
    for chunk in streams:
        raw = chunk
        if raw[:2] == b"PK":
            continue
        for candidate in (raw,):
            try:
                dec = zlib.decompress(candidate)
            except zlib.error:
                dec = None
            if dec and (b"Tj" in dec or b"TJ" in dec or b"BT" in dec):
                parts.append(_pdf_text_from_stream(dec))
    text = normalize("\n".join(p for p in parts if p.strip()))
    if len(text) < 60 and path:
        external = _pdf_external(path, notes)
        if len(external) > len(text):
            text = external
    if not text.strip():
        notes.append("pdf_no_text_layer: PDF has no extractable text layer; "
                     "OCR is out of scope")
    pages = _split_pages(text)
    return text, pages, notes


def _pdf_external(path, notes):
    for tool in (["pdftotext", "-layout", path, "-"], ["pdftotext", path, "-"]):
        try:
            proc = subprocess.run(tool, capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and proc.stdout:
            notes.append("pdf_text_via:" + tool[0])
            return normalize(_decode_bytes(proc.stdout))
    return ""


def _split_pages(text):
    if "\f" in text:
        parts = text.split("\f")
    else:
        parts = text.split("\n\n")
    pages = []
    for idx, part in enumerate(parts):
        if part.strip():
            pages.append((idx + 1, part))
    return pages


def _strip_html(text):
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?is)<h([1-6])[^>]*>(.*?)</h\1>", r"\n\n## \2\n\n", text)
    text = re.sub(r"(?is)<(br|/p|/div|/li|/tr)[^>]*>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    import html as _html
    return _html.unescape(text)


def read_docx(path):
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        target = "word/document.xml" if "word/document.xml" in names else None
        if not target:
            return "", [], ["docx_missing_document_xml"]
        xml = zf.read(target).decode("utf-8", "replace")
    paras = []
    for m in re.finditer(r"(?is)<w:p\b[^>]*>.*?</w:p>", xml):
        block = m.group(0)
        style = ""
        sm = re.search(r'w:pStyle\s+w:val="([^"]+)"', block)
        if sm:
            style = sm.group(1)
        runs = re.findall(r"(?is)<w:t\b[^>]*>(.*?)</w:t>", block)
        text = "".join(_strip_html(r) for r in runs).strip()
        if not text:
            continue
        if "heading" in style.lower() or "title" in style.lower():
            paras.append("## " + text)
        else:
            paras.append(text)
    return normalize("\n\n".join(paras)), [], []


# ---------------------------------------------------------------------------
# Section segmentation
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(
    r"^(#{1,6})\s+(.+)$|^(\d+(?:\.\d+)*)([.)]?\s+)([A-Z\u4e00-\u9fff].{2,80})$")


def segment_sections(text, kind="text"):
    """Split text into sections with char offsets into ``text``.

    Returns a list of dicts: ``heading``, ``text``, ``char_start``,
    ``char_end``, ``line_start``, ``line_end``.
    """
    text = normalize(text)
    if not text:
        return []
    headings = []  # (line_start_char, heading)
    offset = 0
    for line in text.split("\n"):
        m = _HEADING_RE.match(line.strip())
        if m:
            heading = (m.group(2) or (m.group(3) + m.group(4) + m.group(5))).strip()
            headings.append((offset, heading))
        offset += len(line) + 1
    if kind == "markdown" and not headings:
        headings = []
    if not headings:
        # paragraph blocks as sections, keeping exact offsets
        sections = []
        pos = 0
        for m in re.finditer(r"\n\s*\n", text):
            block = text[pos:m.start()]
            trimmed = block.strip()
            if trimmed:
                lead = len(block) - len(block.lstrip())
                sections.append({
                    "heading": "paragraph block",
                    "text": trimmed,
                    "char_start": pos + lead,
                    "char_end": pos + lead + len(trimmed),
                })
            pos = m.end()
        block = text[pos:]
        trimmed = block.strip()
        if trimmed:
            lead = len(block) - len(block.lstrip())
            sections.append({
                "heading": "paragraph block",
                "text": trimmed,
                "char_start": pos + lead,
                "char_end": pos + lead + len(trimmed),
            })
        sections = sections or [{
            "heading": "body", "text": text,
            "char_start": 0, "char_end": len(text)}]
        return [_finish_section(s, text) for s in sections]
    sections = []
    if headings[0][0] > 0:
        prefix = text[:headings[0][0]].strip()
        if prefix:
            sections.append({"heading": "preamble", "text": prefix,
                             "char_start": 0,
                             "char_end": len(text[:headings[0][0]].rstrip())})
    for idx, (start, heading) in enumerate(headings):
        end = headings[idx + 1][0] if idx + 1 < len(headings) else len(text)
        first_line_end = text.find("\n", start)
        body_start = end if first_line_end == -1 else first_line_end + 1
        if body_start > end:
            body_start = start
        chunk = text[body_start:end]
        body = chunk.strip()
        if not body:
            continue
        lead = len(chunk) - len(chunk.lstrip())
        sections.append({"heading": heading, "text": body,
                         "char_start": body_start + lead,
                         "char_end": body_start + lead + len(body)})
    return [_finish_section(s, text) for s in sections]


def _finish_section(section, full_text):
    start = section["char_start"]
    end = section.get("char_end", start + len(section["text"]))
    line_start = full_text.count("\n", 0, start) + 1
    line_end = full_text.count("\n", 0, end) + 1
    section["char_start"] = start
    section["char_end"] = end
    section["line_start"] = line_start
    section["line_end"] = line_end
    return section


def _csv_text(text, delimiter):
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        return text
    header = rows[0]
    out = []
    for ridx, row in enumerate(rows[1:], start=2):
        cells = []
        for cidx, cell in enumerate(row):
            name = header[cidx] if cidx < len(header) else "col%d" % (cidx + 1)
            if str(cell).strip() == "":
                continue
            cells.append("%s: %s" % (name, str(cell).strip()))
        if cells:
            out.append("row %d | " % ridx + "; ".join(cells))
    return "\n".join(out) if out else text


def _json_sources(text, path):
    """Expand a JSON file into zero or more source dicts."""
    try:
        obj = json.loads(text)
    except ValueError:
        return [], [{"file": path, "note": "json_parse_failed",
                     "kind": "note"}]
    out = []
    notes = []

    def _from_record(rec, index, origin):
        if isinstance(rec, str):
            return {"title": "%s [%d]" % (origin, index), "text": rec}
        if not isinstance(rec, dict):
            return {"title": "%s [%d]" % (origin, index),
                    "text": json.dumps(rec, ensure_ascii=False)[:20000]}
        src = {}
        for key in META_FIELDS:
            if key in rec and key not in ("sections", "paragraphs"):
                src[key] = rec[key]
        body_parts = []
        for key in TEXT_FIELDS:
            if key in rec:
                val = rec[key]
                if isinstance(val, str):
                    body_parts.append(val)
                elif isinstance(val, list):
                    body_parts.append("\n\n".join(
                        _stringify(v) for v in val))
                elif isinstance(val, dict):
                    body_parts.append(json.dumps(val, ensure_ascii=False,
                                                 indent=2))
        if not body_parts:
            body_parts.append(json.dumps(rec, ensure_ascii=False, indent=2))
        src.setdefault("title", _pick_title(rec) or "%s [%d]" % (origin, index))
        src["text"] = "\n\n".join(body_parts)
        src["_origin"] = origin
        return src

    if isinstance(obj, list):
        for i, rec in enumerate(obj):
            out.append(_from_record(rec, i, os.path.basename(path)))
    elif isinstance(obj, dict):
        doc_lists = [k for k in DOC_KEYS if isinstance(obj.get(k), list)]
        if doc_lists and not any(k in obj for k in TEXT_FIELDS):
            for key in doc_lists:
                for i, rec in enumerate(obj[key]):
                    out.append(_from_record(rec, i, "%s.%s" % (os.path.basename(path), key)))
        else:
            out.append(_from_record(obj, 0, os.path.basename(path)))
    if not out:
        out = [{"title": os.path.basename(path), "text": text}]
    return out, notes


def _stringify(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _pick_title(rec):
    for key in ("title", "name", "heading", "label", "id", "key"):
        if isinstance(rec.get(key), str) and rec[key].strip():
            return rec[key].strip()[:200]
    for key in ("citation", "reference", "ref"):
        if isinstance(rec.get(key), str) and rec[key].strip():
            return rec[key].strip()[:200]
    return None


# ---------------------------------------------------------------------------
# Source assembly
# ---------------------------------------------------------------------------

def _make_source(source_id, title, text, kind, path=None, meta=None,
                 file_type=None):
    text = normalize(text)
    sections = segment_sections(text, kind=kind)
    for idx, sec in enumerate(sections):
        sec["section_id"] = "%s-sec%02d" % (source_id, idx + 1)
    src = {
        "source_id": source_id,
        "title": one_line(title)[:300] or source_id,
        "kind": kind,
        "path": path,
        "file_type": file_type or kind,
        "chars": len(text),
        "sha1": sha1(text)[:16],
        "sections": sections,
        "text": text,
    }
    if meta:
        for key in ("authors", "year", "venue", "journal", "doi", "url",
                    "source", "type", "pages"):
            if key in meta and meta[key] not in (None, "", []):
                src[key] = meta[key]
    return src, text


def _flatten_case_docs(case):
    """Yield document-like dicts found anywhere in case.json."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, list) and key.lower() in DOC_KEYS:
                    for i, item in enumerate(value):
                        if isinstance(item, (dict, str)):
                            found.append((path + "/" + key, i, item))
                else:
                    walk(value, path + "/" + key)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, path + "/%d" % i)

    walk(case, "$")
    return found


def _flatten_case_records(case):
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, list) and key.lower() in RECORD_KEYS:
                    for i, item in enumerate(value):
                        found.append((path + "/" + key, i, item))
                else:
                    walk(value, path + "/" + key)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, path + "/%d" % i)

    walk(case, "$")
    return found


def _declared_source_ids(case):
    """Map a case-declared material path to the source id the case gives it.

    A case that ships ``sources: [{"id": "S03", "path": "sources/paper.md"}]``
    (or records that carry both ``source_id`` and ``source_path``) states the
    identity of its own material.  Re-numbering those files in traversal order
    would make every evidence locator disagree with the case's own ids.
    """
    pairs = []

    def walk(node, depth=0):
        if depth > 8:
            return
        if isinstance(node, dict):
            if "record_id" in node:
                return
            sid = None
            for key in ("source_id", "sourceId", "doc_id", "id", "ref_id"):
                value = node.get(key)
                if isinstance(value, (str, int)) and str(value).strip():
                    sid = str(value).strip()
                    break
            path = None
            for key in ("path", "file", "source_path", "file_path",
                        "filename", "relpath"):
                value = node.get(key)
                if isinstance(value, str) and value.lower().endswith(
                        tuple(TEXT_EXTS)):
                    path = value
                    break
            if sid and path and len(sid) <= 40:
                pairs.append((os.path.normpath(path.replace("\\", "/")), sid))
            for key, value in node.items():
                if key.lower() in RECORD_KEYS:
                    continue
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)

    walk(case)
    votes = {}
    for path, sid in pairs:
        bucket = votes.setdefault(path, {})
        bucket[sid] = bucket.get(sid, 0) + 1
    mapping = {}
    for path, bucket in votes.items():
        ranked = sorted(bucket.items(), key=lambda kv: -kv[1])
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            continue  # conflicting declarations: keep the traversal id
        mapping[path] = ranked[0][0]
    return mapping


def _record_quote(fields):
    """The verbatim quote a record carries, if any."""
    if not isinstance(fields, dict):
        return None
    for key in ("quote", "exact_quote", "verbatim", "snippet", "excerpt",
                "passage", "span", "evidence_quote"):
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _resolve_record_source(rec, by_id, by_path):
    """The loaded source a record points at, or None."""
    ref = rec.get("source_ref")
    if isinstance(ref, dict):
        ref = ref.get("source_id") or ref.get("id")
    if ref not in (None, "") and str(ref) in by_id:
        return by_id[str(ref)]
    fields = rec.get("fields") or {}
    if isinstance(fields, dict):
        for key in ("source_path", "path", "file", "file_path", "doc_path",
                    "source_file"):
            value = fields.get(key)
            if isinstance(value, str):
                rel = os.path.normpath(value.replace("\\", "/"))
                if rel in by_path:
                    return by_path[rel]
                base = os.path.basename(rel)
                hits = [src for path, src in by_path.items()
                        if os.path.basename(path) == base]
                if len(hits) == 1:
                    return hits[0]
    return None


def _looks_like_source(item):
    if isinstance(item, str):
        return len(item.strip()) > 40
    if not isinstance(item, dict):
        return False
    if any(k in item for k in TEXT_FIELDS):
        return True
    return False


def discover_case_files(input_dir, case):
    """Paths referenced by the case or living in known material directories."""
    files = []
    seen = set()
    base = os.path.abspath(input_dir)

    def add(path):
        full = os.path.abspath(os.path.join(base, path))
        if not full.startswith(base):
            return
        if os.path.isfile(full) and full not in seen:
            seen.add(full)
            files.append(full)

    def walk_strings(node):
        if isinstance(node, str):
            if node.lower().endswith(tuple(TEXT_EXTS)):
                add(node)
        elif isinstance(node, dict):
            for value in node.values():
                walk_strings(value)
        elif isinstance(node, list):
            for value in node:
                walk_strings(value)

    walk_strings(case)
    for name in SOURCE_DIRS:
        d = os.path.join(base, name)
        if os.path.isdir(d):
            for root, dirs, names in os.walk(d):
                dirs.sort()
                for fn in sorted(names):
                    ext = os.path.splitext(fn)[1].lower()
                    if ext in TEXT_EXTS and fn not in ENGINE_FILES:
                        add(os.path.relpath(os.path.join(root, fn), base))
    for root, dirs, names in os.walk(base):
        dirs.sort()
        for fn in sorted(names):
            ext = os.path.splitext(fn)[1].lower()
            if ext in TEXT_EXTS and fn not in ("case.json", "task.md",
                                               "config.json") and                     fn not in ENGINE_FILES:
                add(os.path.relpath(os.path.join(root, fn), base))
    return files


def _proposal_strings(case):
    """Text the case declares as its own proposal/claims/idea.

    A record that merely restates the proposal is not prior art.  The rule
    "the proposal's own claims/idea are never a source" is enforced here for
    claim-keyed *record* blocks as well as for inline documents, so a
    self-referential record cannot be read as coverage of the very claim under
    assessment.
    """
    out = []

    def leaves(node, depth=0):
        if depth > 8:
            return
        if isinstance(node, str):
            yield node
        elif isinstance(node, dict):
            for value in node.values():
                yield from leaves(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                yield from leaves(value, depth + 1)

    def walk(node, depth=0):
        if depth > 10:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                low = str(key).lower()
                if low in RECORD_KEYS:
                    continue
                if any(k in low for k in PROPOSAL_KEYS):
                    for text in leaves(value):
                        out.append(normalize(one_line(text)))
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)

    walk(case)
    return [text for text in out if len(text) >= 40]


def load_corpus(input_dir, case=None):
    """Build the canonical corpus: sources, passages, records and notes."""
    notes = []
    if case is None:
        case_path = os.path.join(input_dir, "case.json")
        if os.path.isfile(case_path):
            try:
                with open(case_path, "r", encoding="utf-8") as handle:
                    case = json.load(handle)
            except ValueError as exc:
                notes.append("case_json_parse_failed: %s" % exc)
                case = {}
        else:
            case = {}
    if isinstance(case, list):
        case = {"documents": case}
    elif not isinstance(case, dict):
        case = {"value": case}

    sources = []
    counter = [0]
    used_ids = set()

    def next_id():
        while True:
            counter[0] += 1
            sid = "S%02d" % counter[0]
            if sid not in used_ids:
                used_ids.add(sid)
                return sid

    declared_ids = _declared_source_ids(case)

    for path, index, item in _flatten_case_docs(case):
        if not _looks_like_source(item):
            continue
        meta = item if isinstance(item, dict) else {}
        title = _pick_title(meta) or "%s [%d]" % (path.split("/")[-1], index)
        text = _inline_text(item)
        if len(one_line(text)) < 20:
            continue
        src, _ = _make_source(next_id(), title, text, "inline",
                              path=path, meta=meta,
                              file_type=meta.get("type") or "inline")
        src["case_pointer"] = path
        sources.append(src)

    records = []
    for path, index, item in _flatten_case_records(case):
        rec = {
            "record_id": "R%02d" % (len(records) + 1),
            "case_pointer": path + "/%d" % index,
            "fields": item if isinstance(item, dict) else {"value": item},
        }
        if isinstance(item, dict):
            for key in ("source_id", "source", "sourceId", "doc_id", "doc",
                        "citation", "ref"):
                if item.get(key) not in (None, ""):
                    rec["source_ref"] = item[key]
                    break
        records.append(rec)

    files = discover_case_files(input_dir, case)
    for full in files:
        ext = os.path.splitext(full)[1].lower()
        kind = TEXT_EXTS.get(ext, "text")
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        if size > MAX_FILE_BYTES:
            notes.append("file_skipped_too_large: %s (%d bytes)" %
                         (full, size))
            continue
        rel = os.path.relpath(full, os.path.abspath(input_dir))
        declared_id = declared_ids.get(os.path.normpath(rel.replace("\\", "/")))

        def take_id(declared_id=declared_id):
            if declared_id and declared_id not in used_ids:
                used_ids.add(declared_id)
                return declared_id
            return next_id()

        try:
            if kind == "pdf":
                text, pages, subnotes = read_pdf(full)
                notes.extend("%s: %s" % (rel, n) for n in subnotes)
                if text.strip():
                    src, _ = _make_source(take_id(), os.path.basename(full),
                                          text, "file", path=rel,
                                          meta={"pages": len(pages)} if pages else None,
                                          file_type="pdf")
                    sources.append(src)
                continue
            if kind == "docx":
                text, _, subnotes = read_docx(full)
                notes.extend("%s: %s" % (rel, n) for n in subnotes)
                if text.strip():
                    src, _ = _make_source(take_id(), os.path.basename(full),
                                          text, "file", path=rel,
                                          file_type="docx")
                    sources.append(src)
                continue
            with open(full, "rb") as handle:
                data = handle.read()
            text = _decode_bytes(data)
            if kind == "html":
                text = _strip_html(text)
                kind2 = "markdown"
            elif kind == "csv":
                text = _csv_text(text, ",")
                kind2 = "text"
            elif kind == "tsv":
                text = _csv_text(text, "\t")
                kind2 = "text"
            elif kind == "json":
                items, subnotes = _json_sources(text, rel)
                notes.extend("%s: %s" % (rel, n.get("note")) for n in subnotes
                             if isinstance(n, dict) and n.get("note"))
                for idx, item in enumerate(items):
                    body = item.get("text", "")
                    if not body.strip():
                        continue
                    title = item.get("title") or os.path.basename(full)
                    src, _ = _make_source(take_id(), title, body, "file",
                                          path=rel, meta=item,
                                          file_type="json")
                    src["file_index"] = idx
                    sources.append(src)
                continue
            elif kind == "bib":
                kind2 = "bib"
            elif kind == "tex":
                kind2 = "tex"
            else:
                kind2 = "markdown" if kind == "markdown" else "text"
            if not text.strip():
                notes.append("file_empty: %s" % rel)
                continue
            src, _ = _make_source(take_id(), os.path.basename(full), text,
                                  "file", path=rel, file_type=kind)
            sources.append(src)
        except Exception as exc:  # noqa: BLE001 - honest, bounded failure
            notes.append("file_read_failed: %s: %s" % (rel, exc))

    # textual records become low-priority sources so their evidence is useable;
    # the proposal's own claims/idea are never a source (that would fabricate
    # coverage of the very claim being assessed)
    by_id = {src["source_id"]: src for src in sources}
    proposal_text = _proposal_strings(case)
    by_path = {}
    for src in sources:
        path = src.get("path")
        if isinstance(path, str) and not path.startswith("$"):
            by_path.setdefault(os.path.normpath(path.replace("\\", "/")), src)

    for rec in records:
        if any(k in rec.get("case_pointer", "").lower() for k in
               ("claim", "idea", "novelty", "hypothes", "question", "proposal")):
            continue
        fields = rec.get("fields", {})
        text = _inline_text(fields)
        norm_text = normalize(one_line(text))
        if norm_text and any(norm_text in proposal or proposal in norm_text
                             for proposal in proposal_text):
            notes.append("record_is_proposal_text: %s not counted as a source"
                         % rec["record_id"])
            continue
        # a record that quotes material already loaded from the named source is
        # an evidence pointer, not a second document: resolving it keeps the
        # source count and every locator consistent with the case's own ids.
        quote = _record_quote(fields)
        target = _resolve_record_source(rec, by_id, by_path)
        if target is not None and quote:
            needle = normalize(quote)
            offset = target["text"].find(needle) if needle else -1
            if offset < 0 and needle:
                # a record may quote the sentence with different casing; the
                # stored quote is still the source's own slice
                offset = target["text"].lower().find(needle.lower())
            if needle and offset >= 0:
                exact = target["text"][offset:offset + len(needle)]
                rec["source_id"] = target["source_id"]
                rec["evidence_quote"] = exact
                rec["locator"] = {
                    "source_id": target["source_id"],
                    "path": target.get("path"),
                    "char_start": offset,
                    "char_end": offset + len(needle),
                }
                continue
        if len(one_line(text)) < 60:
            continue
        src, _ = _make_source(next_id(), "record %s" % rec["record_id"], text,
                              "record", path=rec["case_pointer"],
                              meta={"source_ref": rec.get("source_ref")},
                              file_type="record")
        rec["source_id"] = src["source_id"]
        sources.append(src)

    if len(sources) > MAX_SOURCES:
        notes.append("sources_truncated: %d > %d" % (len(sources), MAX_SOURCES))
        sources = sources[:MAX_SOURCES]

    passages = build_passages(sources, notes)
    return {
        "case": case,
        "case_id": _case_id(case),
        "sources": sources,
        "passages": passages,
        "records": records,
        "notes": notes,
    }


def _inline_text(item):
    if isinstance(item, str):
        return item
    parts = []
    for key in ("title", "authors", "year", "venue", "url", "doi"):
        if item.get(key):
            parts.append("%s: %s" % (key, _stringify(item[key])))
    for key in ("abstract", "summary", "text", "content", "body", "full_text",
                "fulltext", "excerpt", "snippet", "quote"):
        if item.get(key):
            parts.append(_stringify(item[key]))
    for key in ("sections", "paragraphs", "passages"):
        if isinstance(item.get(key), list):
            for sub in item[key]:
                parts.append(_inline_text(sub) if isinstance(sub, dict)
                             else _stringify(sub))
    if not parts:
        parts.append(json.dumps(item, ensure_ascii=False, indent=2))
    return "\n\n".join(parts)


def _case_id(case):
    found = []

    def walk(node, depth=0):
        if depth > 8 or found:
            return
        if isinstance(node, dict):
            for key in ("case_id", "caseId", "caseID"):
                value = node.get(key)
                if isinstance(value, (str, int)) and str(value).strip():
                    found.append(str(value).strip())
                    return
            if isinstance(node.get("id"), (str, int)) and str(node["id"]).strip():
                found.append(str(node["id"]).strip())
                return
            for value in node.values():
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node[:10]:
                walk(value, depth + 1)

    walk(case)
    return found[0] if found else "case-unknown"


def build_passages(sources, notes=None):
    """Sentence-level passages with exact offsets inside the source text."""
    notes = notes if notes is not None else []
    passages = []
    for src in sources:
        for sec in src.get("sections", []):
            sents = split_sentences(sec["text"])
            for sidx, (start, end, piece) in enumerate(sents, start=1):
                text = piece.strip()
                if len(text) < 15:
                    continue
                lead = piece.index(text) if text in piece else 0
                char_start = sec["char_start"] + start + lead
                char_end = char_start + len(text)
                full = src.get("text") or ""
                line_start = full.count("\n", 0, char_start) + 1 if full else sec.get("line_start")
                line_end = full.count("\n", 0, char_end) + 1 if full else sec.get("line_end")
                passages.append({
                    "pid": "%s-p%04d" % (sec["section_id"], sidx),
                    "source_id": src["source_id"],
                    "source_title": src["title"],
                    "section_id": sec["section_id"],
                    "heading": sec.get("heading") or "",
                    "path": src.get("path"),
                    "text": text,
                    "char_start": char_start,
                    "char_end": char_end,
                    "line_start": line_start,
                    "line_end": line_end,
                    "kind": src.get("kind"),
                })
                if len(passages) >= MAX_PASSAGES:
                    notes.append("passages_truncated_at_%d" % MAX_PASSAGES)
                    return passages
    return passages


def source_text(sources, source_id):
    for src in sources:
        if src["source_id"] == source_id:
            if "text" in src:
                return src["text"]
            return "\n\n".join(sec["text"] for sec in src.get("sections", []))
    return ""


def locate_quote(sources, source_id, quote):
    """Return the exact offset of ``quote`` inside a source, or None."""
    text = source_text(sources, source_id)
    if not text or not quote:
        return None
    idx = text.find(quote)
    if idx < 0:
        return None
    return {
        "source_id": source_id,
        "char_start": idx,
        "char_end": idx + len(quote),
        "line_start": text.count("\n", 0, idx) + 1,
        "line_end": text.count("\n", 0, idx + len(quote)) + 1,
    }
