#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Core utilities for the systematic-literature-review Skill engine.

Standard library only, offline, deterministic. This module never invents
scientific data: it only reads, normalises and locates what the organizer
supplied in `/input/case.json`, `task.md` and the material files they name.

It is shared by ``slr.py`` and the test-suite.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import zlib

# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

_WS = re.compile(r"\s+")
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")

# Conservative English stop-words. Used only for concept-block extraction and
# term matching; never for rewriting supplied text.
STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "than", "that", "this",
    "these", "those", "is", "are", "was", "were", "be", "been", "being", "to",
    "of", "in", "on", "at", "by", "for", "with", "without", "from", "into",
    "as", "it", "its", "we", "our", "you", "your", "they", "their", "he",
    "she", "his", "her", "can", "could", "may", "might", "must", "shall",
    "should", "will", "would", "do", "does", "did", "done", "have", "has",
    "had", "not", "no", "nor", "so", "such", "which", "who", "whom", "whose",
    "what", "when", "where", "why", "how", "all", "any", "both", "each",
    "few", "more", "most", "other", "some", "only", "own", "same", "too",
    "very", "just", "also", "among", "between", "during", "after", "before",
    "up", "down", "out", "off", "over", "under", "again", "further", "once",
    "here", "there", "about", "against", "because", "until", "while", "does",
    "study", "studies", "research", "paper", "papers", "article", "articles",
    "review", "reviews", "results", "result", "findings", "evidence", "effect",
    "effects", "role", "analysis", "systematic", "literature", "question",
    "aim", "objective", "objectives", "purpose", "background", "methods",
    "method", "conclusion", "conclusions", "discussion", "introduction",
}

# Tokens that signal a design instead of a topical concept.
DESIGN_CUES = [
    ("systematic_review", r"systematic review|meta-analys|meta analys|umbrella review|scoping review|narrative review"),
    ("randomized_controlled_trial", r"randomi[sz]ed controlled|randomi[sz]ed clinical|randomised trial|randomized trial|\brct\b"),
    ("clinical_trial", r"clinical trial|phase\s*(i{1,3}|1|2|3|iv)\b"),
    ("cohort", r"cohort|prospective study|longitudinal study|follow-up study"),
    ("case_control", r"case[- ]control"),
    ("cross_sectional", r"cross[- ]sectional|survey|questionnaire"),
    ("case_report", r"case report|case series"),
    ("benchmark", r"benchmark|leaderboard|baseline comparison|held-out test|state[- ]of[- ]the[- ]art"),
    ("modeling", r"simulation|model(?:ing|ling)?|in silico|density functional|\bdft\b|molecular dynamics|machine learning|deep learning|neural network"),
    ("qualitative", r"qualitative|interview|focus group|grounded theory|thematic analysis"),
    ("protocol", r"study protocol|protocol for a|registered protocol"),
    ("dataset", r"dataset|data descriptor|benchmark dataset"),
]

LANGUAGE_CUES = {
    "en": r"[A-Za-z]{4,}",
    "zh": r"[\u4e00-\u9fff]",
    "ja": r"[\u3040-\u30ff]",
    "ko": r"[\uac00-\ud7af]",
    "ru": r"[\u0400-\u04ff]",
}

# JSON-pointer keys under which cases commonly place their bibliographic array.
RECORD_KEYS = {
    "records", "papers", "studies", "corpus", "citations", "candidates",
    "articles", "items", "documents", "literature", "sources", "references",
    "searchresults", "searchresult", "hits", "entries", "dataset", "bibliography",
    "publications", "retrievedrecords", "titleabstracts", "abstracts",
}


def normalize_ws(value):
    if value is None:
        return ""
    return _WS.sub(" ", str(value)).strip()


def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def norm_title(value):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(value or "").lower()).strip()


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: str) -> str:
    with open(path, "rb") as handle:
        return sha256_bytes(handle.read())


def read_bytes(path: str):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def read_text_lenient(path: str):
    """Return (text, encoding, readable). Never raises."""
    raw = read_bytes(path)
    if raw is None:
        return None, None, False
    if b"\x00" in raw[:4096] and not raw[:5].startswith(b"%PDF-"):
        return None, None, False
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return raw.decode(enc), enc, True
        except UnicodeDecodeError:
            continue
    return None, None, False


def load_json_file(path: str):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def load_json_lenient(raw: bytes):
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return json.loads(raw.decode(enc)), None
        except (UnicodeDecodeError, ValueError) as exc:
            last = exc
    return None, "%s: %s" % (last.__class__.__name__, last)


def detect_language(text: str) -> str:
    if not text:
        return "unknown"
    sample = text[:4000]
    counts = {code: len(re.findall(pat, sample)) for code, pat in LANGUAGE_CUES.items()}
    latin, cjk = counts["en"], counts["zh"] + counts["ja"] + counts["ko"]
    if counts["zh"] > 0 and cjk >= latin:
        if counts["ja"] > counts["zh"]:
            return "ja"
        if counts["ko"] > counts["zh"]:
            return "ko"
        return "zh"
    if latin >= 20:
        return "en"
    if cjk > 0:
        return "zh"
    return "unknown"


def detect_design(text: str) -> str:
    low = (text or "").lower()
    if not low.strip():
        return "unknown"
    for name, pat in DESIGN_CUES:
        if re.search(pat, low):
            return name
    return "other"


# ---------------------------------------------------------------------------
# PDF text extraction (stdlib only)
# ---------------------------------------------------------------------------

_PDF_ESCAPES = {
    "n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
    "(": "(", ")": ")", "\\": "\\",
}


def _pdf_unescape(chunk: str) -> str:
    out = []
    i = 0
    while i < len(chunk):
        char = chunk[i]
        if char != "\\":
            out.append(char)
            i += 1
            continue
        i += 1
        if i >= len(chunk):
            break
        nxt = chunk[i]
        if nxt in _PDF_ESCAPES:
            out.append(_PDF_ESCAPES[nxt])
            i += 1
        elif nxt.isdigit():
            j = i
            digits = ""
            while j < len(chunk) and chunk[j].isdigit() and len(digits) < 3:
                digits += chunk[j]
                j += 1
            try:
                out.append(chr(int(digits, 8)))
            except ValueError:
                out.append(digits)
            i = j
        elif nxt == "\n":
            i += 1
        else:
            out.append(nxt)
            i += 1
    return "".join(out)


def _pdf_strings_from_content(content: bytes) -> str:
    """Extract visible text from a decoded PDF content stream.

    Handles the common ``Tj`` / ``TJ`` / ``'`` / ``"`` operators. This is a
    deliberately small parser for reading supplied PDF material, not a full
    PDF renderer.
    """
    try:
        text = content.decode("latin-1")
    except (UnicodeDecodeError, AttributeError):
        return ""
    pieces = []
    # parenthesised literal strings
    for match in re.finditer(r"\((?:\\.|[^\\()])*\)", text):
        pieces.append(_pdf_unescape(match.group(0)[1:-1]))
    # hex strings
    for match in re.finditer(r"<([0-9A-Fa-f\s]{2,})>", text):
        raw = re.sub(r"\s+", "", match.group(1))
        if len(raw) % 2:
            raw = raw[:-1]
        try:
            decoded = bytes.fromhex(raw).decode("utf-16-be", errors="ignore")
        except ValueError:
            continue
        if decoded.strip():
            pieces.append(decoded)
    return normalize_ws(" ".join(pieces))


def pdf_text(path: str):
    """Return extracted PDF text or (None, error)."""
    raw = read_bytes(path)
    if raw is None or not raw[:5].startswith(b"%PDF-"):
        return None, "not a PDF or unreadable"
    collected = []
    # Inflate every stream we can; skip binary image streams cheaply.
    for match in re.finditer(rb"stream\r?\n", raw):
        start = match.end()
        end = raw.find(b"endstream", start)
        if end < 0:
            continue
        blob = raw[start:end]
        try:
            decoded = zlib.decompress(blob)
        except zlib.error:
            decoded = blob
        if b"BT" not in decoded and b"Tj" not in decoded and b"TJ" not in decoded:
            continue
        text = _pdf_strings_from_content(decoded)
        if text:
            collected.append(text)
    if not collected:
        return None, "no extractable text layer (scanned or encrypted PDF)"
    return normalize_ws(" ".join(collected)), None


# ---------------------------------------------------------------------------
# Material parsing
# ---------------------------------------------------------------------------

def parse_csv_records(text: str):
    """Return a list of dict rows from CSV/TSV text when it looks tabular."""
    first = text.splitlines()[0] if text.splitlines() else ""
    delimiter = "\t" if first.count("\t") >= first.count(",") else ","
    try:
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        rows = [dict(row) for row in reader]
    except (csv.Error, ValueError):
        return []
    return rows


def extract_material_text(path: str, rel: str):
    """Return (text, level, error). ``level`` is full_text or structured."""
    low = rel.lower()
    if low.endswith(".pdf"):
        text, error = pdf_text(path)
        return text, "full_text", error
    text, enc, readable = read_text_lenient(path)
    if not readable:
        return None, "unreadable", "not UTF-8/PDF text or unreadable"
    if low.endswith((".json", ".jsonl", ".ndjson")):
        return text, "structured", None
    if low.endswith((".csv", ".tsv")):
        return text, "structured", None
    if low.endswith((".md", ".txt", ".rst", ".tex", ".html", ".htm", ".xml")):
        return text, "full_text", None
    return text, "full_text", None


# ---------------------------------------------------------------------------
# Case + contract discovery (adapted from the sibling trend-analysis Skill)
# ---------------------------------------------------------------------------

_CONTRACT_NAMES = {
    "outputcontract", "outputschema", "resultschema", "resultcontract",
    "expectedoutput", "expectedoutputs", "outputrequirements", "contract",
    "outputspec", "resultformat", "outputformat", "responseformat",
    "resultshape", "outputshape", "answerformat", "expectedfields",
    "outputfields", "requiredfields", "rubric", "checklist", "checks",
    "deliverables", "answercontract", "outputtemplate",
    "expectedresult", "expectedresultformat", "requiredoutput",
    "requiredoutputs", "outputstructure", "outputspecification",
    "responsecontract", "resultrequirements", "deliverablefields",
    "resultfields", "requireddeliverables",
}
_CONTRACT_PRIORITY = {"outputcontract", "outputschema", "resultschema",
                      "resultcontract", "contract", "outputspec",
                      "expectedoutput", "outputrequirements"}
_CONTRACT_WRAPPER_KEYS = {"required", "additionalproperties", "type", "description",
                          "title", "examples", "items", "schema", "requiredfields",
                          "$schema", "enums", "enum", "format", "default", "nullable"}


def load_case(input_dir: str):
    path = os.path.join(input_dir, "case.json")
    if not os.path.isfile(path):
        return {}, {"present": False, "error": "case.json not found"}
    try:
        return load_json_file(path), {"present": True, "error": None}
    except (OSError, ValueError) as exc:
        return {}, {"present": True, "error": "%s: %s" % (exc.__class__.__name__, exc)}


def find_contract(case):
    if not isinstance(case, dict):
        return None, None
    for wanted in (True, False):
        for key, value in case.items():
            nk = norm_key(key)
            if nk not in _CONTRACT_NAMES or not isinstance(value, (dict, list)):
                continue
            if (nk in _CONTRACT_PRIORITY) != wanted:
                continue
            return value, "/" + str(key)
    found = {"path": None, "value": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for preferred in (True, False):
                for key, sub in value.items():
                    nk = norm_key(key)
                    if nk not in _CONTRACT_NAMES or not isinstance(sub, (dict, list)):
                        continue
                    if (nk in _CONTRACT_PRIORITY) != preferred:
                        continue
                    found["value"], found["path"] = sub, pointer + "/" + str(key)
                    return
            for key, sub in value.items():
                if norm_key(key) in _CONTRACT_NAMES:
                    continue
                walk(sub, pointer + "/" + str(key))
        elif isinstance(value, list):
            for i, sub in enumerate(value):
                walk(sub, pointer + "/" + str(i))

    walk(case, "")
    return found["value"], found["path"]


def contract_form(contract):
    if contract is None:
        return "absent"
    if isinstance(contract, list):
        if any(isinstance(e, str) and len(e.strip()) > 60 for e in contract):
            return "checklist_prose"
        return "checklist_fields"
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), list):
            return "field_list"
        if isinstance(contract.get("fields"), dict):
            return "fields_dict"
        if isinstance(contract.get("properties"), dict):
            return "json_schema"
        if str(contract.get("type", "")).lower() in ("array", "list"):
            return "array_schema"
        return "flat_mapping"
    return "unknown"


def contract_fields(contract):
    if not contract:
        return {}
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), dict):
            return dict(contract["fields"])
        props = contract.get("properties")
        if isinstance(props, dict):
            return dict(props)
        if isinstance(contract.get("fields"), list):
            out = {}
            for entry in contract["fields"]:
                if isinstance(entry, dict):
                    name = entry.get("field") or entry.get("key") or entry.get("name")
                    if name:
                        out[str(name)] = entry.get("type") or entry.get("schema") or "string"
                elif isinstance(entry, str) and entry.strip():
                    out[entry.strip()] = "string"
            return out
        if str(contract.get("type", "")).lower() in ("array", "list"):
            items = contract.get("items")
            if isinstance(items, dict):
                if isinstance(items.get("properties"), dict):
                    return dict(items["properties"])
                if isinstance(items.get("fields"), dict):
                    return dict(items["fields"])
        out = {}
        for key, value in contract.items():
            if norm_key(key) in _CONTRACT_WRAPPER_KEYS:
                continue
            if isinstance(value, (dict, list, str)) and not isinstance(value, bool):
                out[key] = value
        return out
    if isinstance(contract, list):
        out = {}
        for entry in contract:
            if isinstance(entry, dict):
                name = entry.get("field") or entry.get("key")
                if not name and entry.get("name") and not any(
                        k in entry for k in ("format", "path", "file",
                                             "deliverable", "description")):
                    name = entry.get("name")
                if name:
                    out[str(name)] = entry.get("type") or entry.get("schema") or "string"
            elif isinstance(entry, str):
                token = entry.strip()
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$", token):
                    out[token] = "string"
        return out
    return {}


def contract_required(contract):
    if not contract:
        return []
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "requiredFields"):
            value = contract.get(key)
            if isinstance(value, list):
                return [str(x) for x in value]
        if isinstance(contract.get("fields"), list):
            names = []
            for x in contract["fields"]:
                if isinstance(x, dict):
                    name = x.get("field") or x.get("key") or x.get("name")
                    if name:
                        names.append(str(name))
                elif isinstance(x, str):
                    names.append(str(x))
            return names
        return []
    if isinstance(contract, list):
        names = []
        for entry in contract:
            if isinstance(entry, dict):
                name = entry.get("field") or entry.get("key")
                if not name and entry.get("name") and not any(
                        k in entry for k in ("format", "path", "file",
                                             "deliverable", "description")):
                    name = entry.get("name")
                if name:
                    names.append(str(name))
        return names
    return []


_CASE_ID_KEYS = {"caseid", "id", "taskid", "sampleid", "itemid", "casename",
                 "casekey", "problemid"}


def find_case_id(case, max_depth=3):
    if not isinstance(case, dict):
        return None, None
    for key in ("case_id", "caseId", "caseID", "CaseId"):
        if key in case and isinstance(case[key], (str, int)) and str(case[key]).strip():
            return case[key], "/" + key
    found = {"value": None, "path": None}

    def acceptable(value):
        return isinstance(value, (str, int)) and not isinstance(value, bool) \
            and 0 < len(str(value).strip()) <= 200

    def walk(node, pointer, depth):
        if found["value"] is not None or depth > max_depth:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                if norm_key(k) in _CASE_ID_KEYS and acceptable(v):
                    found["value"], found["path"] = v, pointer + "/" + str(k)
                    return
            for k, v in node.items():
                if norm_key(k) in _CONTRACT_NAMES or norm_key(k) in _CASE_ID_KEYS:
                    continue
                walk(v, pointer + "/" + str(k), depth + 1)
        elif isinstance(node, list):
            for i, v in enumerate(node[:2]):
                walk(v, pointer + "/" + str(i), depth + 1)

    walk(case, "", 0)
    return found["value"], found["path"]


def json_pointer_get(document, pointer: str):
    if pointer in ("", "/"):
        return document
    if not pointer.startswith("/"):
        raise ValueError("not a JSON pointer: %r" % pointer)
    node = document
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                raise KeyError(pointer)
            node = node[token]
        elif isinstance(node, list):
            node = node[int(token)]
        else:
            raise KeyError(pointer)
    return node


# ---------------------------------------------------------------------------
# Input inventory + record discovery
# ---------------------------------------------------------------------------

_MATERIAL_KEYS = {"materials", "files", "resources", "inputs", "attachments",
                  "documents", "pdfs", "texts", "sources"}


def _is_material_descriptor(value):
    return isinstance(value, (str, dict))


def inventory_input(input_dir: str):
    files = []
    for root, _dirs, names in os.walk(input_dir):
        for name in sorted(names):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, input_dir)
            try:
                size = os.path.getsize(path)
                digest = sha256_file(path)
            except OSError:
                size, digest = None, None
            files.append({"path": rel, "size": size, "sha256": digest})
    files.sort(key=lambda item: item["path"])
    return files


def _looks_like_record(obj, min_fields=2):
    if not isinstance(obj, dict):
        return False
    keys = {norm_key(k) for k in obj}
    signals = {"title", "abstract", "doi", "year", "authors", "author", "id",
               "recordid", "paperid", "journal", "venue", "publicationyear",
               "summary", "keywords", "url", "language", "type", "design",
               "fulltext", "text", "sourcetext", "citationcount"}
    return len(keys & signals) >= min_fields


def _collect_record_arrays(case, found, pointer="", depth=0):
    if depth > 4:
        return
    if isinstance(case, dict):
        for key, value in case.items():
            nk = norm_key(key)
            child_ptr = pointer + "/" + str(key)
            if nk in RECORD_KEYS and isinstance(value, list) and value \
                    and any(isinstance(v, (dict, str)) for v in value[:10]):
                dicts = sum(1 for v in value if isinstance(v, dict))
                if dicts and sum(1 for v in value if _looks_like_record(v)) >= max(1, len(value) // 3):
                    found.append((child_ptr, value, key))
                    continue
                # a plain citation list (author, year, title strings) is a corpus too
                strings = [v for v in value if isinstance(v, str)]
                if strings and not dicts and any(re.search(r"(19|20)\d{2}", v) for v in strings):
                    found.append((child_ptr, value, key))
                    continue
            if isinstance(value, (dict, list)):
                _collect_record_arrays(value, found, child_ptr, depth + 1)
    elif isinstance(case, list):
        for i, value in enumerate(case):
            _collect_record_arrays(value, found, pointer + "/" + str(i), depth + 1)


def _pointer_escape(token: str) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def _material_names(case):
    """Collect declared material file names, including nested task blocks."""
    names = []

    def add_descriptor(entry):
        if isinstance(entry, str):
            if entry.strip():
                names.append(entry.strip())
        elif isinstance(entry, dict):
            for k in ("path", "file", "name", "filename", "material",
                      "source", "url", "location", "href"):
                if isinstance(entry.get(k), str) and entry[k].strip():
                    names.append(entry[k].strip())
                    break

    def walk(node, depth):
        if depth > 3:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if norm_key(key) in _MATERIAL_KEYS:
                    if isinstance(value, list):
                        for entry in value:
                            add_descriptor(entry)
                    elif isinstance(value, (str, dict)):
                        add_descriptor(value)
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node[:20]:
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)

    walk(case, 0)
    seen = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


def _string_field(record, names):
    if not isinstance(record, dict):
        return None
    wanted = {norm_key(n) for n in names}
    for key, value in record.items():
        if norm_key(key) in wanted and isinstance(value, (str, int, float)) \
                and not isinstance(value, bool):
            text = normalize_ws(value)
            if text:
                return text
    return None


def _first_list_field(record, names):
    if not isinstance(record, dict):
        return None
    wanted = {norm_key(n) for n in names}
    for key, value in record.items():
        if norm_key(key) in wanted:
            if isinstance(value, list):
                return [normalize_ws(v) for v in value if normalize_ws(v)]
            if isinstance(value, str) and value.strip():
                return [normalize_ws(value)]
    return None


def _resolve_material(input_dir, candidate):
    if not candidate or not isinstance(candidate, str):
        return None
    cleaned = candidate.strip().lstrip("./")
    if "://" in cleaned:
        return None
    for base in (input_dir, os.path.join(input_dir, "materials"),
                 os.path.join(input_dir, "sources"), os.path.join(input_dir, "files")):
        path = os.path.join(base, cleaned)
        if os.path.isfile(path):
            return os.path.relpath(path, input_dir)
    # basename fallback
    base_name = os.path.basename(cleaned)
    for root, _dirs, names in os.walk(input_dir):
        if base_name in names:
            return os.path.relpath(os.path.join(root, base_name), input_dir)
    return None


def make_record(input_dir, index, pointer, raw, material_hint=None, source_file=None,
                case_doc=None):
    """Normalise one supplied record without altering its original values."""
    scalar = not isinstance(raw, dict)
    if scalar:
        raw = {"title": raw} if raw is not None else {}
    record = {
        "scalar_pointer": scalar,
        "index": index,
        "record_id": "R%03d" % (index + 1),
        "pointer": pointer,
        "original": raw,
        "id": _string_field(raw, ["id", "record_id", "recordid", "paper_id",
                                  "paperid", "study_id", "studyid", "ref_id",
                                  "refid", "key", "doi"]),
        "title": _string_field(raw, ["title", "name", "headline", "题名", "标题"]),
        "abstract": _string_field(raw, ["abstract", "summary", "abstract_text",
                                        "abstracttext", "摘要"]),
        "authors": _string_field(raw, ["authors", "author", "creator",
                                       "author_names", "作者"]),
        "year": _extract_year(raw),
        "venue": _string_field(raw, ["venue", "journal", "publication",
                                     "conference", "source_title", "sourcetitle",
                                     "期刊", "会议"]),
        "doi": _string_field(raw, ["doi", "digital_object_identifier"]),
        "pmid": _string_field(raw, ["pmid", "pubmed_id", "pubmedid"]),
        "arxiv": _string_field(raw, ["arxiv", "arxiv_id", "arxivid"]),
        "language": _string_field(raw, ["language", "lang", "语言"]),
        "pub_type": _string_field(raw, ["pub_type", "pubtype", "type",
                                        "publication_type", "publicationtype",
                                        "article_type", "document_type",
                                        "documenttype", "study_type", "design",
                                        "文献类型"]),
        "database": _string_field(raw, ["database", "db", "source", "source_db",
                                        "sourcedb", "provenance", "query_source",
                                        "数据库"]),
        "url": _string_field(raw, ["url", "link", "href"]),
        "keywords": _first_list_field(raw, ["keywords", "keyword", "mesh",
                                            "subject_terms", "subjectterms",
                                            "topics", "关键词"]),
        "citation_count": _extract_number(raw, ["citation_count", "citationcount",
                                                "cited_by_count", "citedbycount",
                                                "citations"]),
        "material_hint": material_hint or _string_field(
            raw, ["path", "file", "filename", "full_text_path", "fulltextpath",
                  "source_file", "sourcefile", "material", "local_path",
                  "localpath", "text_path", "textfile", "全文路径"]),
        "source_file": source_file,
        "full_text": _string_field(raw, ["full_text", "fulltext", "text",
                                         "body", "content", "source_text",
                                         "sourcetext", "全文"]),
        "structured": {},
    }
    material_rel = _resolve_material(input_dir, record["material_hint"]) \
        if record["material_hint"] else None
    record["material_path"] = material_rel
    record["material_text"] = None
    record["material_level"] = None
    record["material_error"] = None
    if material_rel:
        path = os.path.join(input_dir, material_rel)
        text, level, error = extract_material_text(path, material_rel)
        record["material_text"] = text
        record["material_level"] = level
        record["material_error"] = error
    elif record["material_hint"] and "://" not in record["material_hint"]:
        record["material_error"] = "referenced material not found under the case directory"
    if record["full_text"] is None:
        record["full_text"] = record["material_text"]
    record["text"] = normalize_ws(" ".join(
        part for part in [record["title"], record["abstract"],
                          record["keywords"] and " ".join(record["keywords"]),
                          record["full_text"]] if part))
    record["abstract_text"] = normalize_ws(" ".join(
        part for part in [record["title"], record["abstract"],
                          record["keywords"] and " ".join(record["keywords"])] if part))
    if source_file and not record["material_path"] and record["title"]:
        source_path = os.path.join(input_dir, source_file)
        source_text, _enc, readable = read_text_lenient(source_path)
        if readable:
            needle = record["title"][:80]
            line = _find_line(source_text, needle) or 1
            record["source_evidence"] = {
                "path": source_file, "line": line,
                "excerpt": record["title"][:200], "level": "structured"}
    record["language_detected"] = detect_language(record["text"])
    record["design_detected"] = detect_design(record["text"])
    return record


def _extract_year(raw):
    if not isinstance(raw, dict):
        return None
    wanted = {norm_key(k) for k in ("year", "publication_year", "publicationyear",
                                    "pub_year", "pubyear", "date", "published",
                                    "publication_date", "publicationdate", "年份")}
    for key, value in raw.items():
        if norm_key(key) not in wanted:
            continue
        if isinstance(value, int) and 1000 <= value <= 2999:
            return value
        match = re.search(r"(1[5-9]\d{2}|20\d{2}|21\d{2})", str(value))
        if match:
            return int(match.group(1))
    return None


def _extract_number(raw, names):
    if not isinstance(raw, dict):
        return None
    wanted = {norm_key(n) for n in names}
    for key, value in raw.items():
        if norm_key(key) not in wanted:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        match = re.search(r"-?\d+(?:\.\d+)?", str(value))
        if match:
            return float(match.group(0))
    return None


def discover_records(case, input_dir, materials=None):
    """Return every supplied record, plus how records were discovered.

    Records may live in a bibliographic array inside ``case.json``, in tabular
    material files, or (when the case supplies only a corpus of documents) one
    per material file. Nothing is dropped.
    """
    arrays = []
    _collect_record_arrays(case, arrays)
    # a mapping of id -> record text/document is also a record array
    if not arrays and isinstance(case, dict):
        for key, value in case.items():
            if norm_key(key) not in (RECORD_KEYS | {"documents", "fulltexts"}):
                continue
            if isinstance(value, dict) and value and not any(
                    k in value for k in ("type", "properties", "fields")):
                entries = []
                for entry_key, entry_val in value.items():
                    if isinstance(entry_val, str):
                        entries.append({"id": entry_key, "text": entry_val})
                    elif isinstance(entry_val, dict):
                        item = dict(entry_val)
                        item.setdefault("id", entry_key)
                        entries.append(item)
                if entries:
                    arrays.append(("/" + str(key), entries, key))
                    break
    material_rels = []
    for name in (materials or _material_names(case)):
        rel = _resolve_material(input_dir, name)
        if rel and rel not in material_rels:
            material_rels.append(rel)
    # also pull every non-case material file when the case has no explicit list
    if not material_rels:
        for root, _dirs, names in os.walk(input_dir):
            for name in sorted(names):
                if name in ("case.json", "task.md"):
                    continue
                rel = os.path.relpath(os.path.join(root, name), input_dir)
                if os.path.isfile(os.path.join(input_dir, rel)):
                    material_rels.append(rel)
        material_rels.sort()

    records = []
    provenance = {"record_arrays": [], "synthesized_from_files": []}
    if arrays:
        for pointer, values, key in arrays:
            provenance["record_arrays"].append(
                {"pointer": pointer, "key": key, "count": len(values)})
            for i, raw in enumerate(values):
                records.append(make_record(
                    input_dir, len(records), pointer + "/" + str(i), raw,
                    case_doc=case))
    # tabular / structured material files that carry their own rows
    if not arrays:
        for rel in material_rels:
            path = os.path.join(input_dir, rel)
            text, level, error = extract_material_text(path, rel)
            if text is None:
                continue
            rows = []
            if rel.lower().endswith((".csv", ".tsv")):
                rows = parse_csv_records(text)
            elif rel.lower().endswith((".jsonl", ".ndjson")):
                rows = []
                for line in text.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        rows.append(entry)
            elif rel.lower().endswith(".json"):
                parsed, _err = load_json_lenient(text.encode("utf-8", "ignore"))
                if isinstance(parsed, list):
                    rows = [r for r in parsed if isinstance(r, dict)]
                elif isinstance(parsed, dict):
                    for candidate in parsed.values():
                        if isinstance(candidate, list) and candidate \
                                and _looks_like_record(candidate[0]):
                            rows = [r for r in candidate if isinstance(r, dict)]
                            break
            if rows and sum(1 for r in rows if _looks_like_record(r)) >= max(1, len(rows) // 3):
                provenance["record_arrays"].append(
                    {"pointer": "file:" + rel, "key": rel, "count": len(rows)})
                for i, raw in enumerate(rows):
                    records.append(make_record(
                        input_dir, len(records), "file:%s#%d" % (rel, i), raw,
                        material_hint=None, source_file=rel, case_doc=case))
    # last resort: documents themselves are the records
    if not records:
        for rel in material_rels:
            path = os.path.join(input_dir, rel)
            text, level, error = extract_material_text(path, rel)
            title = None
            if text:
                for line in text.splitlines():
                    stripped = line.strip().lstrip("#").strip()
                    if stripped:
                        title = stripped[:300]
                        break
            records.append(make_record(
                input_dir, len(records), "file:" + rel,
                {"title": title, "text": text, "path": rel},
                material_hint=rel, source_file=rel, case_doc=case))
            provenance["synthesized_from_files"].append(rel)
    return records, provenance


def record_evidence_candidates(input_dir, record):
    """Evidence locators that can be used to support a statement about a record."""
    out = []
    if record.get("pointer", "").startswith("/"):
        for field in ("title", "abstract"):
            if record.get(field):
                out.append({
                    "pointer": record["pointer"] + "/" + field,
                    "excerpt": record[field][:200],
                    "level": "abstract" if field == "abstract" else "title_metadata",
                })
    material = record.get("material_path")
    if material:
        text = record.get("material_text") or ""
        first = ""
        for line in text.splitlines():
            if line.strip():
                first = line.strip()
                break
        out.append({"path": material, "line": _find_line(text, first) or 1,
                    "excerpt": first[:200] if first else text[:200],
                    "level": record.get("material_level") or "full_text"})
    return out


def _find_line(text, needle):
    if not needle:
        return None
    for i, line in enumerate(text.splitlines(), 1):
        if needle[:80] and needle[:80] in line:
            return i
    return None


def resolve_evidence(input_dir, case_doc, evidence):
    """Verify one evidence locator against the actual supplied files.

    Returns (ok, detail). Never resolves a pointer into ``result.json`` or any
    other runtime artifact -- only the case document and material files.
    """
    if not isinstance(evidence, dict):
        return False, "evidence is not an object"
    excerpt = normalize_ws(evidence.get("excerpt"))
    if evidence.get("pointer"):
        pointer = evidence["pointer"]
        try:
            value = json_pointer_get(case_doc, pointer)
        except (KeyError, ValueError, IndexError) as exc:
            return False, "pointer does not resolve: %s (%s)" % (pointer, exc)
        if isinstance(value, (dict, list)):
            return False, "pointer %s does not point at a scalar" % pointer
        haystack = normalize_ws(value)
        if not excerpt:
            return bool(haystack), "pointer resolves; excerpt empty"
        if excerpt not in haystack:
            return False, "excerpt not found at %s" % pointer
        return True, "pointer + excerpt resolve"
    if evidence.get("path"):
        rel = evidence["path"].lstrip("./")
        path = os.path.join(input_dir, rel)
        if not os.path.isfile(path):
            return False, "material not found: %s" % rel
        if rel.lower().endswith(".pdf"):
            text, _pdf_error = pdf_text(path)
            if not text:
                return False, "material unreadable: %s (%s)" % (rel, _pdf_error)
        else:
            text, _enc, readable = read_text_lenient(path)
            if not readable:
                return False, "material unreadable: %s" % rel
        if not excerpt:
            return bool(text), "material exists; excerpt empty"
        haystack = normalize_ws(text)
        if excerpt not in haystack:
            return False, "excerpt not found in %s" % rel
        line = evidence.get("line")
        if isinstance(line, int) and line > 0:
            lines = text.splitlines()
            if line > len(lines) + 1:
                return False, "line %d is past the end of %s" % (line, rel)
            window = normalize_ws(" ".join(lines[max(0, line - 3):line + 2]))
            if excerpt not in window:
                return False, "excerpt not near line %d of %s" % (line, rel)
        return True, "material + excerpt resolve"
    return False, "evidence has neither pointer nor path"
