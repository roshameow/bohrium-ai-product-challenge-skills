#!/usr/bin/env python3
"""Material discovery and snapshot normalization for the update tracker.

The tracker never issues a network request.  Everything it knows comes from the
case file and the local material files that sit beside it.  This module turns
those bytes into *snapshot records* that carry:

* the relative material path, SHA-256 and a ``relpath#locator`` pointer,
* a detected source id and the material's declared window (if any),
* normalized bibliographic fields plus the raw field names behind them,
* an explicit per-field state and an identifier rule ledger.

A file whose format cannot be parsed by the standard library is inventoried as
``unparsed`` with a reason.  It is never guessed from its filename.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re

from normalize import (
    author_keys,
    classify_publication,
    clean_text,
    collapse_ws,
    content_hash,
    identifier_ledger_entry,
    is_unknown,
    normalize_arxiv,
    normalize_doi,
    normalize_pmcid,
    normalize_pmid,
    parse_instant,
    sha256_bytes,
    title_key,
    token_set,
)

MAX_MATERIAL_BYTES = 8 * 1024 * 1024
MAX_RECORDS_PER_MATERIAL = 2000
RAW_SNIPPET_LIMIT = 400

TEXT_SUFFIXES = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".txt", ".md"}
CONTROL_FILES = {"case.json", "task.md", "resources.yaml", "environment.yaml",
                 "readme.md", "license", "submission.md", "skill.md"}
SCIENTIFIC_UNSUPPORTED = {".pdf", ".xml", ".ris", ".bib", ".nbib", ".enw",
                          ".html", ".htm", ".docx", ".xlsx", ".zip"}

# Field aliases used when a source row uses non-canonical names.
TITLE_FIELDS = ("title", "Title", "TITLE", "article_title", "articleTitle",
                "paper_title", "documentTitle", "name")
AUTHOR_FIELDS = ("authors", "author", "Authors", "AUTHOR", "authorList",
                 "author_list", "creator", "creators", "byline")
YEAR_FIELDS = ("year", "pubYear", "publicationYear", "publication_year",
               "issued_year", "YEAR")
VENUE_FIELDS = ("venue", "journal", "container_title", "container-title",
                "journalTitle", "journal_title", "source", "booktitle",
                "proceedings_title")
TYPE_FIELDS = ("type", "publication_type", "pubType", "pub_type",
               "publicationType", "article_type", "genre")
DOI_FIELDS = ("doi", "DOI", "Doi", "digital_object_identifier")
ARXIV_FIELDS = ("arxiv", "arxiv_id", "arxivid", "eprint", "eprintid",
                "arxivId", "ARXIV")
PMID_FIELDS = ("pmid", "PMID", "pubmed_id", "pubmedid")
PMCID_FIELDS = ("pmcid", "PMCID", "pmc_id", "pmcid_id")
ABSTRACT_FIELDS = ("abstract", "Abstract", "ABSTRACT", "summary")
INDEXED_FIELDS = ("indexed_at", "indexed", "indexedAt", "first_indexed",
                  "firstIndexed", "created_at", "created", "deposited",
                  "deposited_at", "imported_at", "imported", "date_added",
                  "added_at", "first_seen", "firstSeen", "index_date",
                  "update_date", "last_updated", "updated")
PUBLISHED_FIELDS = ("published_at", "published", "published_print",
                    "published-print", "published_online", "published-online",
                    "issued", "publication_date", "publicationDate",
                    "firstPublicationDate", "epub_date", "epubDate",
                    "print_date", "date", "pubDate", "pub_date")

RECORD_ARRAY_KEYS = ("records", "items", "results", "hits", "entries", "data",
                     "docs", "rows", "export", "snapshot", "articles",
                     "papers", "publications", "works")
WRAPPER_KEYS = ("message", "resultList", "result", "esearchresult", "response",
                "payload", "body")

META_PASSTHROUGH = ("status", "error", "message", "retry_of", "backfill_of",
                    "retry_range", "covers", "lookback_hours", "pages",
                    "pagination", "cursor", "total_pages", "quota",
                    "access_issue", "next_action")

SOURCE_HINTS = (
    ("crossref", ("crossref",)),
    ("europe_pmc", ("europepmc", "europe_pmc", "europe pmc", "epmc")),
    ("pubmed", ("pubmed", "medline")),
    ("arxiv", ("arxiv",)),
    ("openalex", ("openalex",)),
    ("publisher", ("publisher", "elsevier", "springer", "wiley", "acm",
                   "ieee", "nature", "science")),
    ("reference_graph", ("reference_graph", "citation_graph", "refgraph",
                         "reference")),
    ("local_import", ("import", "batch", "local", "snapshot")),
)


def discover_materials(input_dir, case_path=None):
    """Inventory every file under ``input_dir`` with checksum and status."""
    materials = []
    root = os.path.abspath(input_dir)
    if not os.path.isdir(root):
        return materials
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in {".git", "__pycache__", ".ipynb_checkpoints"})
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            entry = _inventory_one(full, rel, root)
            materials.append(entry)
    materials.sort(key=lambda m: m["relpath"])
    if case_path:
        case_abs = os.path.abspath(case_path)
        for entry in materials:
            entry["is_case_file"] = os.path.abspath(
                os.path.join(root, entry["relpath"])) == case_abs
    return materials


def _inventory_one(full, rel, root):
    entry = {
        "relpath": rel,
        "bytes": 0,
        "sha256": None,
        "suffix": os.path.splitext(rel)[1].lower(),
        "format": None,
        "encoding": None,
        "status": "unknown",
        "reason": None,
        "records": 0,
        "source_id": None,
        "window": None,
        "warnings": [],
        "locators": [],
    }
    try:
        size = os.path.getsize(full)
        entry["bytes"] = size
        if os.path.islink(full):
            entry["status"] = "skipped"
            entry["reason"] = "symlink_not_followed"
            return entry
        if size > MAX_MATERIAL_BYTES:
            entry["status"] = "skipped"
            entry["reason"] = "material_exceeds_%d_bytes" % MAX_MATERIAL_BYTES
            return entry
        with open(full, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        entry["status"] = "failed"
        entry["reason"] = "read_error: %s" % exc.__class__.__name__
        return entry
    entry["sha256"] = sha256_bytes(data)
    base = os.path.basename(rel).casefold()
    suffix = entry["suffix"]
    if base in CONTROL_FILES:
        entry["status"] = "control_file"
        entry["format"] = "control"
        return entry
    if suffix in SCIENTIFIC_UNSUPPORTED:
        entry["status"] = "unparsed"
        entry["format"] = suffix.lstrip(".")
        entry["reason"] = ("binary_or_markup_format_requires_runtime_tool; "
                           "checksummed only")
        return entry
    if suffix not in TEXT_SUFFIXES:
        entry["status"] = "ignored"
        entry["format"] = suffix.lstrip(".") or "none"
        entry["reason"] = "unsupported_suffix"
        return entry
    try:
        text = data.decode("utf-8-sig")
        entry["encoding"] = "utf-8"
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
            entry["encoding"] = "cp1252"
            entry["warnings"].append("decoded_with_cp1252_fallback")
        except UnicodeDecodeError:
            entry["status"] = "unparsed"
            entry["reason"] = "no_utf8_or_cp1252_decode"
            return entry
    entry["_text"] = text
    entry["status"] = "parsed"
    return entry


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_material(entry):
    """Return (payload, format_name, warnings).  Raises ValueError on failure."""
    text = entry.get("_text")
    if text is None:
        raise ValueError("material_text_unavailable")
    suffix = entry["suffix"]
    warnings = []
    if suffix == ".json":
        try:
            return json.loads(text), "json", warnings
        except json.JSONDecodeError as exc:
            recovered = _try_jsonl(text, warnings)
            if recovered:
                warnings.append("json_decode_failed_rows_recovered")
                return recovered, "jsonl_recovered", warnings
            raise ValueError("json_decode_error: %s" % exc)
    if suffix in (".jsonl", ".ndjson"):
        return _parse_jsonl(text, warnings), "jsonl", warnings
    if suffix in (".csv", ".tsv"):
        return _parse_delimited(text, suffix, warnings), "csv", warnings
    blocks = _parse_key_value_blocks(text)
    if blocks:
        return blocks, "key_value_text", warnings
    raise ValueError("text_format_not_recognized")


def _try_jsonl(text, warnings):
    rows = []
    for index, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            warnings.append("unparsed_line_%d" % index)
    return rows or None


def _parse_jsonl(text, warnings):
    rows = []
    for index, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as exc:
            rows.append({"_malformed": True, "_locator": "L%d" % index,
                         "_error": "json_decode: %s" % exc,
                         "_raw": stripped[:RAW_SNIPPET_LIMIT]})
            warnings.append("malformed_line_%d" % index)
            continue
        if isinstance(value, dict):
            value = dict(value)
            value.setdefault("__locator", "L%d" % index)
            rows.append(value)
        else:
            rows.append({"_malformed": True, "_locator": "L%d" % index,
                         "_error": "row_not_an_object",
                         "_raw": stripped[:RAW_SNIPPET_LIMIT]})
    return rows


def _parse_delimited(text, suffix, warnings):
    delimiter = "\t" if suffix == ".tsv" else ","
    sample = text[:4096]
    if delimiter == "," and sample.count(";") > sample.count(","):
        delimiter = ";"
        warnings.append("delimiter_inferred_semicolon")
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = []
    for index, row in enumerate(reader, 1):
        if row is None:
            continue
        if all((v or "").strip() == "" for v in row.values() if v is not None):
            continue
        record = {k: v for k, v in row.items() if k is not None}
        record["__locator"] = "row%d" % index
        extra = record.pop(None, None)
        if extra:
            record["__extra_cells"] = extra
            warnings.append("extra_cells_row_%d" % index)
        rows.append(record)
    return rows


def _parse_key_value_blocks(text):
    blocks = []
    current = {}
    for index, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            if current:
                blocks.append(current)
                current = {}
            continue
        m = re.match(r"^\s*([A-Za-z][A-Za-z0-9 _\-/]{1,40})\s*:\s*(.*)$", line)
        if m:
            current[m.group(1).strip()] = m.group(2).strip()
        elif current:
            last = list(current)[-1]
            current[last] = (current[last] + " " + line.strip()).strip()
    if current:
        blocks.append(current)
    for index, block in enumerate(blocks, 1):
        block["__locator"] = "block%d" % index
    return blocks


# ---------------------------------------------------------------------------
# Record extraction
# ---------------------------------------------------------------------------

def extract_records(payload, entry):
    """Return (rows, shape, container_meta)."""
    meta = {}
    rows = []
    shape = "unknown"
    if isinstance(payload, list):
        rows = payload
        shape = "list_root"
    elif isinstance(payload, dict):
        for key in ("source", "source_id", "sourceId", "provider", "database"):
            if isinstance(payload.get(key), str):
                meta["source_id"] = clean_text(payload[key]).casefold()
                break
        for key in ("query", "query_string", "search_query", "q"):
            if isinstance(payload.get(key), str):
                meta["query"] = payload[key]
                break
        for key in ("window", "window_start", "windowStart", "import_window"):
            if key in payload:
                meta["window"] = payload[key]
                break
        for key in ("window_start", "windowStart", "start", "start_at"):
            if isinstance(payload.get(key), str):
                meta["window_start"] = payload[key]
        for key in ("window_end", "windowEnd", "end", "end_at"):
            if isinstance(payload.get(key), str):
                meta["window_end"] = payload[key]
        for key in ("imported_at", "importedAt", "snapshot_at", "snapshot_id",
                    "batch_id", "import_batch", "import_id"):
            if key in payload:
                meta[key] = payload[key]
        for key in ("total", "total-results", "hitCount", "count",
                    "record_count"):
            if key in payload:
                meta["declared_total"] = payload[key]
                break
        if "query_plan" in payload and isinstance(payload["query_plan"], dict):
            meta["query_plan"] = payload["query_plan"]
        for key in META_PASSTHROUGH:
            if key in payload:
                meta.setdefault(key, payload[key])
        rows, shape = _find_array(payload, depth=0, seen=0)
    if not isinstance(rows, list):
        rows = []
    if len(rows) > MAX_RECORDS_PER_MATERIAL:
        rows = rows[:MAX_RECORDS_PER_MATERIAL]
        entry["warnings"].append("record_cap_%d_applied" % MAX_RECORDS_PER_MATERIAL)
    return rows, shape, meta


def _find_array(payload, depth=0, seen=0):
    if depth > 3 or seen > 20:
        return [], "unknown"
    # Crossref
    message = payload.get("message")
    if isinstance(message, dict) and isinstance(message.get("items"), list):
        return message["items"], "crossref_message_items"
    result_list = payload.get("resultList")
    if isinstance(result_list, dict) and isinstance(result_list.get("result"), list):
        return result_list["result"], "europepmc_result_list"
    esearch = payload.get("esearchresult")
    if isinstance(esearch, dict) and isinstance(esearch.get("idlist"), list):
        return [{"pmid": pid, "_idlist_only": True} for pid in esearch["idlist"]], "pubmed_id_list"
    for key in RECORD_ARRAY_KEYS:
        value = payload.get(key)
        if isinstance(value, list):
            return value, "array:" + key
        if isinstance(value, dict):
            nested, shape = _find_array(value, depth + 1, seen + 1)
            if nested:
                return nested, shape
    for key in WRAPPER_KEYS:
        if key in payload:
            value = payload[key]
            if isinstance(value, list):
                return value, "wrapper_list:" + key
            if isinstance(value, dict):
                nested, shape = _find_array(value, depth + 1, seen + 1)
                if nested:
                    return nested, shape
    return [], "no_record_array"


# ---------------------------------------------------------------------------
# Window inference
# ---------------------------------------------------------------------------

_WINDOW_PATH_RE = re.compile(
    r"(?:window|batch|snapshot|import)[-_]?(\d{4}-\d{2}-\d{2})"
    r"(?:[_-]to[_-]|_)(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_DATE_RANGE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:[_-](?:to|until)[_-]|_)(\d{4}-\d{2}-\d{2})",
    re.IGNORECASE)


def infer_window(entry, meta, relpath):
    """Infer a declared window for one material.

    Returns ``{"start": iso, "end": iso, "basis": ..., "closed": bool}`` or
    ``None``.  Only explicit declarations, import timestamps and date-encoded
    paths are used; record publication dates never define a window.
    """
    candidates = []
    window = meta.get("window")
    if isinstance(window, dict):
        candidates.append((window.get("start") or window.get("from"),
                           window.get("end") or window.get("to"),
                           "material:window_object"))
    elif isinstance(window, (list, tuple)) and len(window) == 2:
        candidates.append((window[0], window[1], "material:window_list"))
    elif isinstance(window, str) and window.strip():
        parsed = _parse_window_string(window)
        if parsed:
            candidates.append(parsed + ("material:window_string",))
    if meta.get("window_start") and meta.get("window_end"):
        candidates.append((meta["window_start"], meta["window_end"],
                           "material:window_fields"))
    for key, basis in (("imported_at", "material:imported_at"),
                       ("importedAt", "material:imported_at"),
                       ("snapshot_at", "material:snapshot_at")):
        if meta.get(key):
            candidates.append((None, meta[key], basis))
            break
    m = _WINDOW_PATH_RE.search(relpath) or _DATE_RANGE_RE.search(relpath)
    if m:
        candidates.append((m.group(1), m.group(2), "path:date_range"))
    for start, end, basis in candidates:
        start_instant, start_precision, _ = parse_instant(start) if start else (None, None, None)
        end_instant, end_precision, _ = parse_instant(end) if end else (None, None, None)
        if end_instant is None:
            continue
        if start_instant is not None and start_precision in ("year", "month"):
            start_instant = None
        if end_precision in ("year", "month"):
            end_instant = None
        if start_instant is None:
            # An import timestamp declares a closed window ending at that time.
            lookback_hours = meta.get("lookback_hours")
            try:
                hours = float(lookback_hours) if lookback_hours else 24.0
            except (TypeError, ValueError):
                hours = 24.0
            from normalize import add_hours
            start_instant = add_hours(end_instant, -hours)
            basis += ":lookback_%s_h" % int(hours)
        if end_instant is None or start_instant >= end_instant:
            continue
        return {"start": start_instant, "end": end_instant, "basis": basis,
                "closed": True}
    return None


def _parse_window_string(text):
    text = clean_text(text)
    m = re.match(r"^\[?(\d{4}-\d{2}-\d{2}(?:T[\d:]+Z?)?)\s*[,/]\s*"
                 r"(\d{4}-\d{2}-\d{2}(?:T[\d:]+Z?)?)\]?\)?$", text)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{4}-\d{2}-\d{2})$", text)
    if m:
        return m.group(1), m.group(2)
    return None


# ---------------------------------------------------------------------------
# Record normalization
# ---------------------------------------------------------------------------

def _first_present(row, fields):
    for field in fields:
        if field in row:
            value = row[field]
            if isinstance(value, (list, tuple)):
                if not value:
                    continue
                value = value[0] if len(value) == 1 else value
            if value is None:
                continue
            if isinstance(value, str) and is_unknown(value):
                continue
            return field, value
    return None, None


def _coerce_authors(value):
    if value is None:
        return []
    if isinstance(value, str):
        if ";" in value:
            return [part.strip() for part in value.split(";") if part.strip()]
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, dict):
                out.append(item)
            elif isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, (list, tuple)):
                out.append(" ".join(str(x) for x in item if x))
        return out
    return []


def _coerce_types(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in re.split(r"[;,|]", value) if part.strip()]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _types_from_europepmc(row):
    types = []
    for key in ("pubType", "pubTypeList", "publicationTypes"):
        value = row.get(key)
        if isinstance(value, dict):
            types.extend(_coerce_types(value.get("pubType")))
        else:
            types.extend(_coerce_types(value))
    return types


def normalize_record(row, entry, index, window, source_id, locator):
    """Build the canonical snapshot record used everywhere downstream."""
    warnings = []
    record = {
        "record_id": "r%04d" % index,
        "material": {
            "relpath": entry["relpath"],
            "sha256": entry["sha256"],
            "format": entry.get("format"),
            "locator": locator,
        },
        "source_id": source_id,
        "window_id": window["window_id"] if window else None,
        "window": [window["start_iso"], window["end_iso"]] if window else None,
        "raw_field_names": sorted(str(k) for k in row.keys() if not str(k).startswith("__")),
        "raw_content_sha256": content_hash({k: v for k, v in row.items()
                                            if not str(k).startswith("__")}),
        "raw_snippet": collapse_ws(json.dumps(
            {k: v for k, v in list(row.items())[:8] if not str(k).startswith("__")},
            ensure_ascii=False, default=str))[:RAW_SNIPPET_LIMIT],
        "warnings": warnings,
        "malformed": bool(row.get("_malformed")),
        "malformed_reason": row.get("_error"),
    }
    if record["malformed"]:
        record.update({
            "title": None, "title_key": None, "authors": [], "author_keys": [],
            "year": None, "venue": None, "publication_type": "unknown",
            "version_label": "unknown", "doi": None, "arxiv": None,
            "pmid": None, "pmcid": None, "published_at": None,
            "published_precision": None, "indexed_at": None,
            "indexed_basis": "malformed", "relations": [],
            "identifier_ledger": [], "field_states": {"record": "malformed"},
        })
        return record

    title_field, title_value = _first_present(row, TITLE_FIELDS)
    if isinstance(title_value, (list, tuple)):
        title_value = title_value[0] if title_value else ""
    title = clean_text(title_value) if title_value is not None else None
    if title is not None and title.casefold() in {"untitled", "no title"}:
        title = None

    author_field, author_value = _first_present(row, AUTHOR_FIELDS)
    authors = _coerce_authors(author_value)

    venue_field, venue_value = _first_present(row, VENUE_FIELDS)
    if isinstance(venue_value, (list, tuple)):
        venue_value = venue_value[0] if venue_value else None
    if isinstance(venue_value, dict):
        venue_value = venue_value.get("title") or venue_value.get("name")
    venue = clean_text(venue_value) if venue_value is not None else None

    year_field, year_value = _first_present(row, YEAR_FIELDS)
    year = None
    if year_value is not None:
        m = re.search(r"(\d{4})", str(year_value))
        if m:
            year = int(m.group(1))

    types = _coerce_types(_first_present(row, TYPE_FIELDS)[1])
    types.extend(_types_from_europepmc(row))

    doi_field, doi_raw = _first_present(row, DOI_FIELDS)
    doi_result = normalize_doi(doi_raw)
    arxiv_field, arxiv_raw = _first_present(row, ARXIV_FIELDS)
    arxiv_result = normalize_arxiv(arxiv_raw, row.get("arxiv_version") or row.get("version"))
    pmid_field, pmid_raw = _first_present(row, PMID_FIELDS)
    pmid_result = normalize_pmid(pmid_raw)
    pmcid_field, pmcid_raw = _first_present(row, PMCID_FIELDS)
    pmcid_result = normalize_pmcid(pmcid_raw)

    pub_field, pub_raw = _first_present(row, PUBLISHED_FIELDS)
    published_at, published_precision, published_rule = parse_instant(pub_raw)
    if published_at is None and year is not None:
        published_at, published_precision, published_rule = parse_instant(str(year))
    if published_at is None:
        published_rule = "published:absent"

    idx_field, idx_raw = _first_present(row, INDEXED_FIELDS)
    indexed_at, indexed_precision, indexed_rule = parse_instant(idx_raw)
    if indexed_at is not None:
        indexed_basis = "record:%s" % idx_field
    elif window:
        indexed_basis = "material_window:%s" % window["basis"]
    else:
        indexed_basis = "unknown"

    publication_type, version_label, type_rule, type_evidence = classify_publication(
        types, title, venue, doi_result["value"], arxiv_result["value"], source_id)

    relations = _extract_relations(row)

    record.update({
        "title": title,
        "title_key": title_key(title) if title else None,
        "title_tokens": sorted(token_set(title)) if title else [],
        "authors": [clean_text(a) if isinstance(a, str) else {
            "family": clean_text(a.get("family") or a.get("name") or ""),
            "given": clean_text(a.get("given") or ""),
        } for a in authors][:40],
        "author_keys": author_keys(authors),
        "year": year,
        "venue": venue,
        "publication_type": publication_type,
        "version_label": version_label,
        "type_rule": type_rule,
        "type_evidence": type_evidence,
        "doi": doi_result["value"],
        "arxiv": arxiv_result["value"],
        "arxiv_base": arxiv_result["value"]["base"] if arxiv_result["value"] else None,
        "arxiv_version": arxiv_result["value"]["version"] if arxiv_result["value"] else None,
        "pmid": pmid_result["value"],
        "pmcid": pmcid_result["value"],
        "published_at": published_at,
        "published_precision": published_precision,
        "published_rule": published_rule,
        "indexed_at": indexed_at,
        "indexed_precision": indexed_precision,
        "indexed_rule": indexed_rule,
        "indexed_basis": indexed_basis,
        "relations": relations,
        "identifier_ledger": [
            identifier_ledger_entry("doi", doi_raw, doi_result, doi_field or "absent"),
            identifier_ledger_entry("arxiv", arxiv_raw, arxiv_result, arxiv_field or "absent"),
            identifier_ledger_entry("pmid", pmid_raw, pmid_result, pmid_field or "absent"),
            identifier_ledger_entry("pmcid", pmcid_raw, pmcid_result, pmcid_field or "absent"),
        ],
        "field_states": {
            "title": "present" if title else "missing",
            "authors": "present" if authors else "missing",
            "year": "present" if year else "missing",
            "venue": "present" if venue else "missing",
            "doi": "present" if record_doi(doi_result) else _id_state(doi_result),
            "arxiv": "present" if arxiv_result["value"] else _id_state(arxiv_result),
            "pmid": "present" if pmid_result["value"] else _id_state(pmid_result),
            "pmcid": "present" if pmcid_result["value"] else _id_state(pmcid_result),
            "published_at": "present" if published_at else "missing",
            "indexed_at": "present" if indexed_at else "missing",
        },
    })
    return record


def record_doi(doi_result):
    return doi_result["value"]


def _id_state(result):
    if result["ok"]:
        return "missing"
    if result["rule"].endswith("unknown_marker_rejected"):
        return "unknown_marker"
    if result["rule"].endswith("absent"):
        return "missing"
    return "invalid"


def _extract_relations(row):
    """Collect source-declared correction/retraction/version relations."""
    relations = []
    for key in ("update-to", "update_to", "updates", "relation", "relations",
                "commentCorrectionList", "commentCorrection"):
        value = row.get(key)
        if value is None:
            continue
        relations.extend(_relations_from_value(key, value, depth=0))
    return relations


def _relations_from_value(key, value, depth):
    out = []
    if depth > 2:
        return out
    if isinstance(value, dict):
        rel_type = value.get("type") or value.get("relationType") or value.get("label")
        target = value.get("DOI") or value.get("doi") or value.get("id") or value.get("target")
        if target and isinstance(target, str):
            normalized = normalize_doi(target)
            out.append({
                "kind": "declared_relation",
                "field": key,
                "relation_type": clean_text(rel_type).casefold() if rel_type else None,
                "target_raw": target,
                "target_doi": normalized["value"],
                "rule": "relation:%s" % key,
            })
        for sub_key, sub_value in value.items():
            if sub_key in ("DOI", "doi", "id", "target", "type", "relationType", "label"):
                continue
            out.extend(_relations_from_value(key + "." + str(sub_key), sub_value, depth + 1))
        return out
    if isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_relations_from_value(key, item, depth + 1))
        return out
    if isinstance(value, str):
        normalized = normalize_doi(value)
        if normalized["value"]:
            out.append({
                "kind": "declared_relation",
                "field": key,
                "relation_type": None,
                "target_raw": value,
                "target_doi": normalized["value"],
                "rule": "relation:%s_string" % key,
            })
    return out


def detect_source(entry, meta, rows):
    explicit = meta.get("source_id") or entry.get("source_id")
    if explicit:
        return _canonical_source(explicit)
    haystack = (entry["relpath"] + " " + (meta.get("query") or "")).casefold()
    for source, hints in SOURCE_HINTS:
        for hint in hints:
            if hint in haystack:
                return source
    for row in rows[:5]:
        if not isinstance(row, dict):
            continue
        if "DOI" in row and "container-title" in row:
            return "crossref"
        if "pmid" in row and ("pubType" in row or "journalTitle" in row):
            return "europe_pmc"
        if "arxiv" in {k.casefold() for k in row}:
            return "arxiv"
    return "local_import"


def _canonical_source(value):
    text = clean_text(value).casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "crossref": "crossref", "cross_ref": "crossref",
        "europepmc": "europe_pmc", "europe_pmc": "europe_pmc", "epmc": "europe_pmc",
        "pubmed": "pubmed", "medline": "pubmed",
        "arxiv": "arxiv", "openalex": "openalex", "open_alex": "openalex",
        "publisher": "publisher", "reference_graph": "reference_graph",
        "local_import": "local_import", "import": "local_import",
        "snapshot": "local_import", "batch": "local_import",
    }
    return aliases.get(text, text or "local_import")


# ---------------------------------------------------------------------------
# Query plans (descriptive only)
# ---------------------------------------------------------------------------

SOURCE_PROFILES = {
    "crossref": {
        "syntax": "Crossref REST bibliographic query with date filters",
        "fields": ["query.bibliographic", "filter=from-index-date,until-index-date",
                   "rows", "cursor"],
        "date_field": "indexed",
        "notes": "Crossref supports from-index-date filters; publication dates "
                 "are separate from index dates.",
    },
    "europe_pmc": {
        "syntax": "Europe PMC field-tagged query with cursorMark paging",
        "fields": ["query=TITLE_ABS:{terms}", "AUTH:", "PUB_YEAR:",
                   "FIRST_PDATE:[..]", "cursorMark", "resultType=core"],
        "date_field": "firstPublicationDate",
        "notes": "FIRST_PDATE is a publication date; incremental monitoring "
                 "must reconcile it with the import time actually observed.",
    },
    "pubmed": {
        "syntax": "PubMed E-utilities esearch/efetch term query with retstart/retmax",
        "fields": ["term", "datetype=edat", "mindate", "maxdate", "retstart",
                   "retmax"],
        "date_field": "edat",
        "notes": "Entrez date (edat) is the indexing event, not the publication date.",
    },
    "arxiv": {
        "syntax": "arXiv API search_query with submittedDate range",
        "fields": ["search_query", "sortBy=submittedDate", "start", "max_results"],
        "date_field": "published/submitted",
        "notes": "arXiv versions share one id; the version suffix is a version "
                 "event, not a new work.",
    },
    "openalex": {
        "syntax": "OpenAlex works filter with from_created_date paging",
        "fields": ["filter=from_created_date,to_created_date", "per-page", "cursor"],
        "date_field": "created_date",
        "notes": "created_date is an OpenAlex record creation time.",
    },
    "publisher": {
        "syntax": "publisher API syntax only when the case declares it",
        "fields": ["declared_query"],
        "date_field": "declared",
        "notes": "No undeclared query syntax is executed or invented.",
    },
    "reference_graph": {
        "syntax": "reference/citation graph expansion from supplied seeds",
        "fields": ["seed", "direction", "depth", "iteration"],
        "date_field": "n/a",
        "notes": "Graph expansion is not a new-publication signal.",
    },
    "local_import": {
        "syntax": "organizer-supplied local import batch, no remote query",
        "fields": ["batch_id", "imported_at", "window_start", "window_end"],
        "date_field": "imported_at",
        "notes": "Batch membership is the only indexing evidence available.",
    },
}


def plan_id_for(source_id, window_id):
    """Deterministic id shared by the query plan and the evidence rows it covers."""
    return "qp_" + content_hash({"source": source_id,
                                 "window": window_id})[:12]


def build_query_plan(source_id, subscription, window, observed):
    profile = SOURCE_PROFILES.get(source_id, {
        "syntax": "undocumented source; descriptive only", "fields": [],
        "date_field": "unknown", "notes": "No query syntax is guessed.",
    })
    topic = subscription.get("topic") or subscription.get("research_question") or ""
    terms = subscription.get("terms") or []
    lookback = subscription.get("policy", {}).get("lookback_hours", 0)
    return {
        "plan_id": plan_id_for(source_id, window["window_id"]),
        "source_id": source_id,
        "window_id": window["window_id"],
        "window": [window["start_iso"], window["end_iso"]],
        "half_open": True,
        "lookback_hours": lookback,
        "effective_range": [window["effective_start_iso"], window["end_iso"]],
        "profile": profile,
        "declared_query": subscription.get("queries", {}).get(source_id),
        "topic": topic,
        "terms": terms,
        "variants": [
            {"variant_id": "broad", "executed": False,
             "description": "topic terms, no date filter"},
            {"variant_id": "windowed", "executed": False,
             "description": "topic terms restricted to the window's index range"},
            {"variant_id": "lookback", "executed": False,
             "description": "windowed query widened by lookback_hours to catch "
                            "late-indexed or clock-skewed rows"},
            {"variant_id": "paged", "executed": False,
             "description": "stable paging/cursor continuation, no resume guess"},
        ],
        "budget": {
            "planned_pages": None,
            "observed_pages": observed.get("pages"),
            "observed_records": observed.get("records", 0),
            "observed_batches": observed.get("batches"),
            "declared_quota": subscription.get("quota", {}).get(source_id),
            "executed_requests": 0,
        },
        "status_ledger": [{
            "stage": "supplied_snapshot",
            "source_status": observed.get("status"),
            "raw_status": observed.get("raw_status"),
            "access_issue": observed.get("access_issue"),
            "failure": observed.get("error"),
            "next_action": observed.get("next_action"),
        }],
        "honesty_note": "A query plan is a description, never evidence that a "
                        "request ran. Only supplied local snapshots are evidence.",
    }
