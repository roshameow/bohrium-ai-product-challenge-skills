#!/usr/bin/env python3
"""Local case-material discovery for the federated evidence ledger Skill.

The runtime input is ``/input/case.json`` plus task/material files.  This
module reads those files directly (JSON, JSONL, CSV/TSV, structured text) so
an Agent does not have to hand-rewrite every retained response into one
custom JSON object.  It performs no network I/O and never invents records:
a file that cannot be parsed is registered with its checksum and an explicit
``unparsed``/``failed`` state.

Everything produced here is deterministic for identical bytes on disk:
materials are sorted by relative path, records keep file order, and every
record carries a ``relpath#locator`` pointer plus the file SHA-256.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re

import fedlib

FORMAT_BY_SUFFIX = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
    ".tsv": "csv",
    ".txt": "text",
    ".md": "text",
}

# Relevant scientific formats that this standard-library helper cannot parse.
# They are still checksummed and reported as unparsed instead of disappearing
# from the evidence inventory. The runtime Agent can use the provided PDF/OCR
# tools, then add only verified extracted fields to assembled-case.json.
INVENTORY_ONLY_SUFFIXES = {
    ".pdf", ".xml", ".ris", ".bib", ".nbib", ".enw", ".html", ".htm",
}

# Root files that describe the case/runtime rather than a source response.
CASE_FILE_NAMES = {"case.json", "input.json", "task.md", "readme.md",
                   "resources.yaml"}

MAX_MATERIAL_BYTES = 4 * 1024 * 1024
MAX_RECORDS_PER_MATERIAL = 5000
MAX_TEXT_BLOCKS = 500

# Filename/header aliases -> canonical source id.  Order matters: the first
# canonical group whose alias appears in the *normalized* filename wins.
NAME_ALIASES = (
    ("europe_pmc", ("europepmc", "europe_pmc", "epmc",
                    "europepubmedcentral", "europe-pmc")),
    ("crossref", ("crossref", "cross_ref", "crrest", "crossrefrest")),
    ("pubmed", ("pubmed", "medline", "entrez", "nlm")),
    ("reference_graph", ("referencegraph", "citationgraph", "referencesgraph",
                         "reference", "references", "citation", "citedby")),
    ("publisher", ("publisher", "elsevier", "springer", "wiley", "ieee",
                   "tandf", "taylor", "sage", "acs", "rsc", "nature",
                   "science", "jstage", "portal", "platform")),
)

# Payload wrapper keys that hold the actual record list.
WRAPPER_PATHS = (
    ("message", "items"),
    ("message", "results"),
    ("resultList", "result"),
    ("resultlist", "result"),
    ("esearchresult", "idlist"),
    ("hits", "hits"),
    ("response", "docs"),
    ("response", "results"),
    ("data", "items"),
    ("data", "records"),
    ("data", "results"),
    ("data", "nodes"),
    ("graph", "nodes"),
    ("graph", "records"),
    ("payload", "records"),
    ("payload", "items"),
    ("result", "records"),
    ("result", "items"),
    ("results", "items"),
    ("results", "records"),
)

STATUS_TEXT = {
    "ok": "ok", "success": "ok", "complete": "ok", "completed": "ok",
    "available": "ok", "empty": "ok", "zero": "ok", "no_results": "ok",
    "partial": "partial", "incomplete": "partial", "degraded": "partial",
    "truncated": "partial",
    "failed": "failed", "failure": "failed", "error": "failed",
    "timeout": "failed", "rate_limited": "failed", "ratelimited": "failed",
    "unauthorized": "failed", "forbidden": "failed", "denied": "failed",
    "unavailable": "failed", "blocked": "failed",
}

PAGINATION_KEYS = ("next-cursor", "nextCursorMark", "next_page", "nextPage",
                   "cursor", "cursorMark", "page", "page_index", "offset",
                   "total-results", "totalResults", "hitCount", "hit_count",
                   "count", "total")
QUERY_KEYS = ("query", "queryString", "query_string", "searchTerms",
              "search_terms", "q", "filter", "term", "request")

KEY_VALUE_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _.\-/]{0,40}?)\s*[:\-]\s*(.*)$")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_json(obj):
    try:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(obj)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")


def decode_bytes(raw):
    """Decode with an explicit encoding trail; never silently mangle bytes."""
    warnings = []
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig", warnings
        except UnicodeDecodeError:
            warnings.append("bom_present_but_invalid_utf8")
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            if encoding != "utf-8":
                warnings.append("decoded_as_%s_fallback" % encoding)
            return text, encoding, warnings
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace"), "latin-1-replace", \
        warnings + ["lossy_decoding"]


def _norm_map(mapping):
    return {fedlib.norm_key(k): k for k in mapping}


def source_id_from_name(name):
    """Infer a canonical source id from a filename, else a stable slug."""
    stem = slug(os.path.splitext(os.path.basename(name))[0])
    compact = stem.replace("_", "")
    for canonical, aliases in NAME_ALIASES:
        for alias in aliases:
            alias_key = slug(alias).replace("_", "")
            if alias_key and (alias_key in compact or alias_key in stem):
                return canonical
    return stem or "local_material"


def _payload_status(payload):
    """Read a declared status/HTTP code from a retained response payload."""
    http_status = None
    if not isinstance(payload, dict):
        return None, http_status
    for key in ("http_status", "status_code", "statusCode", "httpStatus"):
        val = payload.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            http_status = val
        elif isinstance(val, str) and val.isdigit():
            http_status = int(val)
    if http_status is not None and http_status >= 400:
        return "failed", http_status
    for key in ("status", "state"):
        val = payload.get(key)
        if isinstance(val, str):
            mapped = STATUS_TEXT.get(val.strip().lower().replace("-", "_")
                                     .replace(" ", "_"))
            if mapped:
                return mapped, http_status
    for key in ("error", "errors", "exception", "fault", "errorMessage"):
        val = payload.get(key)
        if val:
            return "failed", http_status
    return None, http_status


def _payload_metadata(payload):
    pagination = {}
    query = {}
    if not isinstance(payload, dict):
        return pagination, query
    for key in PAGINATION_KEYS:
        if key in payload and payload[key] is not None:
            pagination[key] = payload[key]
    for key in QUERY_KEYS:
        val = payload.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            query[key] = str(val)[:400]
        elif isinstance(val, dict):
            for k2, v2 in val.items():
                if isinstance(v2, (str, int)) and str(v2).strip():
                    query["%s.%s" % (key, k2)] = str(v2)[:400]
    return pagination, query


def _error_text(payload):
    if not isinstance(payload, dict):
        return None
    for key in ("error", "errors", "exception", "fault", "errorMessage",
                "message", "detail"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:400]
        if isinstance(val, dict):
            for k2 in ("message", "reason", "detail"):
                if isinstance(val.get(k2), str) and val[k2].strip():
                    return val[k2].strip()[:400]
    return None


def _looks_like_id_list(values):
    return bool(values) and all(
        isinstance(v, (str, int)) and not isinstance(v, bool) and
        re.fullmatch(r"\d{1,9}", str(v).strip() or "x")
        for v in values)


# ---------------------------------------------------------------------------
# JSON / JSONL
# ---------------------------------------------------------------------------

def extract_json_records(obj):
    """Return (records, wrapper_pointer, notes) for a retained JSON payload."""
    notes = []
    if isinstance(obj, list):
        return obj, "", notes
    if not isinstance(obj, dict):
        return [], "", ["payload_is_not_object_or_list"]
    for outer, inner in WRAPPER_PATHS:
        cur = obj.get(outer)
        if isinstance(cur, dict) and isinstance(cur.get(inner), list):
            values = cur[inner]
            pointer = "/" + fedlib.json_pointer_escape(outer) + "/" + \
                fedlib.json_pointer_escape(inner)
            if inner == "idlist" and _looks_like_id_list(values):
                notes.append("id_only_list_converted_to_pmid_rows")
                return ([{"pmid": str(v).strip()} for v in values], pointer, notes)
            return values, pointer, notes
    for key in fedlib.RECORDS_KEYS:
        if isinstance(obj.get(key), list):
            pointer = "/" + fedlib.json_pointer_escape(key)
            if key == "idlist" and _looks_like_id_list(obj[key]):
                notes.append("id_only_list_converted_to_pmid_rows")
                return ([{"pmid": str(v).strip()} for v in obj[key]], pointer, notes)
            return obj[key], pointer, notes
    # A single bibliographic object is a one-record response.
    if fedlib.record_likeness(obj) >= 3:
        notes.append("single_record_payload")
        return [obj], "", notes
    return [], "", ["no_record_list_found"]


def parse_json_material(text, relpath, warnings):
    try:
        payload = json.loads(text)
    except ValueError as exc:
        warnings.append("json_parse_error: %s" % exc)
        return {"status": "failed", "records": [], "pointers": [],
                "payload": None, "http_status": None, "wrapper": ""}
    status, http_status = _payload_status(payload)
    records, wrapper, notes = extract_json_records(payload)
    warnings.extend(notes)
    if status is None and "no_record_list_found" in notes:
        status = "unparsed"
    pointers = ["%s#%s/%d" % (relpath, wrapper.rstrip("/"), i)
                for i in range(len(records))]
    return {"status": status or "ok", "records": records,
            "pointers": pointers, "payload": payload,
            "http_status": http_status, "wrapper": wrapper}


def parse_jsonl_material(text, relpath, warnings):
    records = []
    pointers = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        pointer = "%s#L%d" % (relpath, lineno)
        try:
            value = json.loads(line)
        except ValueError:
            warnings.append("jsonl_parse_error_at_line_%d" % lineno)
            value = line.strip()
        records.append(value)
        pointers.append(pointer)
    return records, pointers


# ---------------------------------------------------------------------------
# CSV / TSV
# ---------------------------------------------------------------------------

def detect_delimiter(header_line, suffix):
    if suffix == ".tsv":
        return "\t"
    counts = {",": header_line.count(","), ";": header_line.count(";"),
              "\t": header_line.count("\t"), "|": header_line.count("|")}
    best = max(counts, key=lambda k: (counts[k], k == ","))
    if counts[best] == 0:
        try:
            return csv.Sniffer().sniff(header_line, delimiters=",;\t|").delimiter
        except csv.Error:
            return ","
    return best


def canonical_header_map(headers):
    """Map CSV headers to canonical field names without dropping originals."""
    alias_norm = {}
    for field, aliases in fedlib.FIELD_ALIASES.items():
        for alias in aliases:
            alias_norm.setdefault(fedlib.norm_key(alias), field)
    out = {}
    for header in headers:
        if header is None:
            continue
        key = fedlib.norm_key(header)
        if key in alias_norm:
            out[header] = alias_norm[key]
    return out


def parse_csv_material(text, relpath, suffix, warnings):
    if not text.strip():
        warnings.append("empty_csv_material")
        return [], [], [], {}
    header_line = text.splitlines()[0]
    delimiter = detect_delimiter(header_line, suffix)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        return [], [], [], {}
    headers = [h.strip().lstrip("\ufeff") for h in rows[0]]
    header_map = canonical_header_map(headers)
    records = []
    pointers = []
    unmapped = [h for h in headers if h and h not in header_map]
    for offset, row in enumerate(rows[1:], start=2):
        pointer = "%s#row%d" % (relpath, offset)
        if not any(str(cell).strip() for cell in row):
            warnings.append("blank_csv_row_at_row_%d" % offset)
            records.append({"__blank_row__": True, "__row__": offset})
            pointers.append(pointer)
            continue
        record = {}
        for idx, header in enumerate(headers):
            if not header:
                continue
            value = row[idx].strip() if idx < len(row) else ""
            if value == "":
                continue
            canonical = header_map.get(header)
            if canonical and canonical not in record:
                record[canonical] = value
            else:
                record.setdefault(header, value)
        if len(row) > len(headers):
            record.setdefault("__extra_cells__", row[len(headers):])
            warnings.append("extra_cells_at_row_%d" % offset)
        if len(row) < len(headers):
            warnings.append("short_row_at_row_%d" % offset)
        records.append(record)
        pointers.append(pointer)
    if unmapped:
        warnings.append("unmapped_csv_columns_preserved: %s" %
                        ", ".join(sorted(unmapped))[:200])
    return records, pointers, unmapped, header_map


# ---------------------------------------------------------------------------
# Structured text
# ---------------------------------------------------------------------------

def parse_text_material(text, relpath, warnings):
    """Parse blank-line separated ``Key: value`` bibliographic blocks.

    Only blocks with a recognized title or persistent identifier become
    records.  Anything else is left unparsed instead of being guessed.
    """
    alias_norm = {}
    for field, aliases in fedlib.FIELD_ALIASES.items():
        for alias in aliases:
            alias_norm.setdefault(fedlib.norm_key(alias), field)
    blocks = []
    current = []
    for line in text.splitlines():
        if not line.strip():
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(line)
    if current:
        blocks.append(current)
    if len(blocks) > MAX_TEXT_BLOCKS:
        warnings.append("text_blocks_truncated_at_%d" % MAX_TEXT_BLOCKS)
        blocks = blocks[:MAX_TEXT_BLOCKS]

    records = []
    pointers = []
    unparsed_blocks = 0
    for index, block in enumerate(blocks, start=1):
        record = {}
        for line in block:
            match = KEY_VALUE_LINE.match(line)
            if not match:
                continue
            key, value = match.group(1).strip(), match.group(2).strip()
            if not value:
                continue
            canonical = alias_norm.get(fedlib.norm_key(key))
            if canonical and canonical not in record:
                record[canonical] = value
            else:
                record.setdefault(key, value)
        if fedlib.record_likeness(record) >= 3:
            records.append(record)
            pointers.append("%s#block%d" % (relpath, index))
        elif record:
            unparsed_blocks += 1
    if unparsed_blocks:
        warnings.append("text_blocks_without_bibliographic_fields: %d" %
                        unparsed_blocks)
    return records, pointers, unparsed_blocks


# ---------------------------------------------------------------------------
# Material registry
# ---------------------------------------------------------------------------

def _material_entry(material_id, relpath, raw, fmt, encoding, enc_warnings,
                    source_id, kind, status, records, pointers, warnings,
                    http_status=None, payload=None, extra=None):
    pagination, query = _payload_metadata(payload)
    entry = {
        "material_id": material_id,
        "path": relpath,
        "format": fmt,
        "encoding": encoding,
        "bytes": len(raw),
        "sha256": sha256_bytes(raw),
        "source_id": source_id,
        "kind": kind,
        "status": status,
        "records": len(records),
        "http_status": http_status,
        "pagination": pagination,
        "query_metadata": query,
        "error": _error_text(payload),
        "warnings": sorted(set(enc_warnings + warnings)),
        "record_pointers": pointers[:25],
        "record_pointers_truncated": len(pointers) > 25,
    }
    if extra:
        entry.update(extra)
    entry["_records"] = records
    entry["_pointers"] = pointers
    return entry


def inspect_material(path, relpath, material_id):
    """Read one material file and return a registry entry (never raises)."""
    suffix = os.path.splitext(path)[1].lower()
    fmt = FORMAT_BY_SUFFIX.get(suffix)
    warnings = []
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            raw = handle.read(MAX_MATERIAL_BYTES + 1)
    except OSError as exc:
        return _material_entry(
            material_id, relpath, b"", fmt or "text", "binary", [],
            source_id_from_name(path), "local", "failed", [], [], 
            ["unreadable_file: %s" % exc])
    if len(raw) > MAX_MATERIAL_BYTES:
        raw = raw[:MAX_MATERIAL_BYTES]
        warnings.append("material_truncated_at_%d_bytes" % MAX_MATERIAL_BYTES)
    sid_guess = source_id_from_name(path)

    if fmt is None:
        suffix_name = suffix.lstrip(".") or "binary"
        return _material_entry(
            material_id, relpath, raw, suffix_name, "binary", [],
            sid_guess, fedlib.infer_kind(sid_guess), "unparsed", [], [],
            warnings + ["unsupported_material_format; use the runtime parser "
                        "and retain this checksum/locator"])

    text, encoding, enc_warnings = decode_bytes(raw)
    payload = None
    http_status = None
    if fmt == "json":
        parsed = parse_json_material(text, relpath, warnings)
        records = parsed["records"]
        pointers = parsed["pointers"]
        payload = parsed["payload"]
        status = parsed["status"]
        http_status = parsed["http_status"]
    elif fmt == "jsonl":
        records, pointers = parse_jsonl_material(text, relpath, warnings)
        status = "partial" if any("parse_error" in w for w in warnings) else "ok"
    elif fmt == "csv":
        records, pointers, unmapped, header_map = parse_csv_material(
            text, relpath, suffix, warnings)
        status = "partial" if any(
            "short_row" in w or "extra_cells" in w or "blank_csv_row" in w
            for w in warnings) else "ok"
        payload = {"headers": header_map}
    else:
        records, pointers, unparsed_blocks = parse_text_material(
            text, relpath, warnings)
        if not records:
            return _material_entry(
                material_id, relpath, raw, fmt, encoding, enc_warnings,
                sid_guess, "local", "unparsed", [], [],
                warnings + ["no_structured_bibliographic_blocks"])
        status = "partial" if unparsed_blocks else "ok"
        payload = None

    if len(records) > MAX_RECORDS_PER_MATERIAL:
        warnings.append("records_truncated_at_%d" % MAX_RECORDS_PER_MATERIAL)
        records = records[:MAX_RECORDS_PER_MATERIAL]
        pointers = pointers[:MAX_RECORDS_PER_MATERIAL]
        status = "partial"

    kind = fedlib.infer_kind(sid_guess, payload if isinstance(payload, dict) else None)
    if kind == "local" and sid_guess in {canonical for canonical, _ in NAME_ALIASES}:
        kind = sid_guess if sid_guess != "local_import" else "local"
    if not records and status == "ok":
        status = "ok"
    return _material_entry(
        material_id, relpath, raw, fmt, encoding, enc_warnings,
        sid_guess, kind, status, records, pointers, warnings,
        http_status=http_status, payload=payload)


def discover_material_files(input_dir, skip_paths=(), extra_exclude=()):
    """List candidate material files deterministically, skipping case/task."""
    skip = {os.path.realpath(p) for p in skip_paths if p}
    skip |= {os.path.realpath(p) for p in extra_exclude if p}
    found = []
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in {".git", "__pycache__", "output"})
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            if os.path.realpath(path) in skip:
                continue
            suffix = os.path.splitext(name)[1].lower()
            if suffix not in FORMAT_BY_SUFFIX and \
                    suffix not in INVENTORY_ONLY_SUFFIXES:
                continue
            relpath = os.path.relpath(path, input_dir).replace(os.sep, "/")
            if "/" not in relpath and relpath.lower() in CASE_FILE_NAMES:
                continue
            found.append((relpath, path))
    found.sort(key=lambda item: item[0])
    return found


def load_materials(input_dir, skip_paths=(), source_override=None):
    """Read every material file and build case-compatible source bundles."""
    materials = []
    sources = {}
    order = []
    for index, (relpath, path) in enumerate(
            discover_material_files(input_dir, skip_paths=skip_paths), start=1):
        material_id = "m%03d" % index
        entry = inspect_material(path, relpath, material_id)
        records = entry.pop("_records")
        pointers = entry.pop("_pointers")
        materials.append(entry)
        if entry["status"] == "unparsed":
            # Unparsed files are reported as material gaps, not as phantom
            # database responses; they contribute no records.
            continue
        sid = entry["source_id"]
        if source_override:
            sid = fedlib.safe_source_id(source_override)
        if sid not in sources:
            sources[sid] = {
                "source_id": sid,
                "kind": entry["kind"],
                "status": entry["status"],
                "records": [],
                "record_pointers": [],
                "materials": [],
                "material_paths": [],
                "sha256": [],
                "capabilities": None,
                "error": entry["error"],
                "http_status": entry["http_status"],
                "status_raw": (entry["http_status"] if entry["http_status"]
                               is not None else entry["status"]),
                "query_metadata": entry["query_metadata"],
                "pagination": entry["pagination"],
            }
            order.append(sid)
        bundle = sources[sid]
        bundle["records"].extend(records)
        bundle["record_pointers"].extend(pointers)
        bundle["materials"].append(entry["material_id"])
        bundle["material_paths"].append(entry["path"])
        bundle["sha256"].append(entry["sha256"])
        if entry["status"] == "failed":
            bundle["status"] = "failed"
            bundle["error"] = bundle.get("error") or entry["error"]
        elif entry["status"] == "partial" and bundle["status"] == "ok":
            bundle["status"] = "partial"
        if entry["kind"] != "local" and bundle["kind"] == "local":
            bundle["kind"] = entry["kind"]
        if not bundle.get("query_metadata") and entry["query_metadata"]:
            bundle["query_metadata"] = entry["query_metadata"]

    for sid in order:
        bundle = sources[sid]
        bundle["material_ids"] = bundle.pop("materials")
        bundle["material_sha256"] = bundle.pop("sha256")
    return {
        "input_dir": os.path.basename(os.path.normpath(input_dir)) or "input",
        "materials": materials,
        "sources": {sid: sources[sid] for sid in order},
        "counts": {
            "materials": len(materials),
            "parsed_materials": sum(1 for m in materials
                                    if m["status"] in {"ok", "partial"}),
            "unparsed_materials": sum(1 for m in materials
                                      if m["status"] == "unparsed"),
            "failed_materials": sum(1 for m in materials
                                    if m["status"] == "failed"),
            "records": sum(m["records"] for m in materials
                           if m["status"] in {"ok", "partial"}),
            "sources": len(sources),
        },
        "note": ("Materials were read from the case input directory. Checksums "
                 "and relpath#locator pointers identify the exact bytes used; "
                 "no network request was made and unparsed files are reported "
                 "rather than guessed."),
    }


def _ensure_pointers(entry, base):
    """Give an embedded source entry explicit, accurate record pointers."""
    if not isinstance(entry, dict):
        return
    records = entry.get("records")
    if not isinstance(records, list):
        return
    pointers = entry.get("record_pointers")
    if isinstance(pointers, list) and len(pointers) == len(records):
        return
    entry["record_pointers"] = ["%s/records/%d" % (base, i)
                                for i in range(len(records))]


def _append_bundle(target, bundle):
    """Append material records to an existing source entry, keeping alignment."""
    if not isinstance(target.get("records"), list):
        target["records"] = []
    target["records"].extend(bundle.get("records") or [])
    target.setdefault("record_pointers", [])
    target["record_pointers"].extend(bundle.get("record_pointers") or [])
    for key in ("material_ids", "material_paths", "material_sha256"):
        target.setdefault(key, [])
        target[key].extend(bundle.get(key) or [])
    if bundle.get("status") == "failed":
        target["status"] = "failed"
    elif bundle.get("status") == "partial" and target.get("status") in (None, "ok"):
        target["status"] = "partial"
    if not target.get("error") and bundle.get("error"):
        target["error"] = bundle["error"]
    if not target.get("http_status") and bundle.get("http_status"):
        target["http_status"] = bundle["http_status"]


def merge_into_case(case, assembly):
    """Attach discovered source bundles/materials to a case dict copy."""
    merged = json.loads(json.dumps(case))
    existing = merged.get("sources")
    if isinstance(existing, list):
        for index, entry in enumerate(existing):
            _ensure_pointers(entry, "/sources/%d" % index)
        by_id = {}
        for entry in existing:
            if not isinstance(entry, dict):
                continue
            sid = fedlib.safe_source_id(
                entry.get("source_id") or entry.get("id") or entry.get("name")
                or "source")
            by_id[sid] = entry
        for sid, bundle in assembly["sources"].items():
            if sid in by_id:
                _append_bundle(by_id[sid], bundle)
            else:
                by_id[sid] = bundle
        merged["sources"] = [by_id[k] for k in sorted(by_id)]
    else:
        sources = existing if isinstance(existing, dict) else {}
        sources = json.loads(json.dumps(sources))
        for sid, entry in list(sources.items()):
            _ensure_pointers(entry, "/sources/" + fedlib.json_pointer_escape(sid))
        for sid, bundle in assembly["sources"].items():
            if sid in sources and isinstance(sources[sid], dict):
                _append_bundle(sources[sid], bundle)
            else:
                sources[sid] = bundle
        merged["sources"] = sources
    merged["materials"] = assembly["materials"]
    merged["material_assembly"] = {
        "input_dir": assembly["input_dir"],
        "counts": assembly["counts"],
        "note": assembly["note"],
    }
    return merged


def load_case_with_materials(case_path, input_dir=None, case=None):
    """Load a case file plus every material file beside it.

    Returns (merged_case, assembly).  ``case`` may be supplied when the caller
    already parsed ``case_path``.
    """
    if case is None:
        with open(case_path, "r", encoding="utf-8") as handle:
            case = json.load(handle)
    root = input_dir or os.path.dirname(os.path.abspath(case_path))
    assembly = load_materials(root, skip_paths=[case_path])
    return merge_into_case(case, assembly), assembly
