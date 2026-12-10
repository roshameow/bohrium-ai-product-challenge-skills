#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Version-aware inventory, extraction, deduplication, alias and version indexing.

The index layer is deterministic and offline. It never guesses document content:
unsupported or unreadable inputs become explicit statuses with recovery actions.
"""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict

from rlqa_common import (
    DEFAULT_LIMITS, EXTRACTION_STATUSES, MEDIA_BY_EXT, POLICY_VERSION,
    SCHEMA_VERSION, SKILL_VERSION, TEXT_EXTENSIONS, SkillError, bounded_split,
    canonical_json, doc_id_for, entry_id_for, is_probably_text, numbers_with_units,
    numbers_conflict, ordered_unique, polarity, read_json, readable, relpath_posix,
    sha256_bytes, sha256_file, sha256_text, short_id, safe_stat, tool_version,
    tokenize, write_json, write_jsonl, which_tool,
)

CASE_ADMIN_NAMES = {"case.json", "task.md", "resources.yaml", "config.json"}
SKIP_DIR_NAMES = {".git", ".svn", ".hg", "__pycache__", "node_modules",
                  ".ipynb_checkpoints", ".venv", "venv", ".mypy_cache"}
SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


# ---------------------------------------------------------------------------
# Case reading
# ---------------------------------------------------------------------------

def load_case(path: str):
    if not path or not os.path.isfile(path):
        return {}, None
    try:
        data = read_json(path)
    except Exception as exc:
        return {"_load_error": "%s: %s" % (type(exc).__name__, exc)}, path
    if not isinstance(data, dict):
        return {"_load_error": "case root is not a JSON object", "_value": data}, path
    return data, path


def find_output_contract(case: dict):
    """Return (contract_obj, locator). Keeps the organizer's object untouched."""
    for key in ("output_contract", "outputContract", "contract", "output_schema"):
        if key in case and isinstance(case[key], (dict, list)):
            return case[key], "#/" + key
    return None, None


def extract_questions(case: dict):
    """Collect organizer questions from common shapes without rewriting them."""
    found = []
    seen = set()
    candidates = []
    for key in ("questions", "qa", "queries", "searches", "tasks", "workorder"):
        value = case.get(key)
        if value:
            candidates.append((key, value))
    for key, value in candidates:
        items = value if isinstance(value, list) else [value]
        for idx, item in enumerate(items):
            if isinstance(item, str):
                text, qid = item, "Q%d" % (len(found) + 1)
            elif isinstance(item, dict):
                text = (item.get("question") or item.get("query") or item.get("text")
                        or item.get("prompt") or item.get("search"))
                qid = (item.get("question_id") or item.get("id") or item.get("qid")
                       or "Q%d" % (len(found) + 1))
                if not text and item.get("terms"):
                    text = " ".join(str(t) for t in item["terms"])
            else:
                continue
            if not text:
                continue
            key_norm = (str(qid), str(text).strip())
            if key_norm in seen:
                continue
            seen.add(key_norm)
            found.append({
                "question_id": str(qid),
                "question": str(text).strip(),
                "source": "#/%s/%d" % (key, idx),
            })
    return found


def extract_declared_metadata(case: dict):
    """Structured organizer metadata rows: path + fields, with case locators."""
    rows = []
    for key in ("documents", "materials", "files", "library_files", "metadata"):
        value = case.get(key)
        if isinstance(value, dict) and key == "metadata":
            for rel, meta in value.items():
                if isinstance(meta, dict):
                    rows.append({"path": rel, "fields": meta,
                                 "locator": "#/metadata/%s" % rel})
            continue
        if not isinstance(value, list):
            continue
        for idx, item in enumerate(value):
            if not isinstance(item, dict):
                continue
            rel = (item.get("path") or item.get("relpath") or item.get("file")
                   or item.get("filename") or item.get("name"))
            if not rel:
                continue
            fields = {k: v for k, v in item.items()
                      if k not in ("path", "relpath", "file", "filename")}
            rows.append({"path": str(rel), "fields": fields,
                         "locator": "#/%s/%d" % (key, idx)})
    return rows


def extract_alias_declarations(case: dict):
    decls = []
    aliases = case.get("aliases")
    if isinstance(aliases, dict):
        for alias, target in aliases.items():
            targets = target if isinstance(target, list) else [target]
            decls.append({"alias": str(alias), "targets": [str(t) for t in targets],
                          "source": "#/aliases", "source_kind": "case_json",
                          "locator": "#/aliases/%s" % alias,
                          "quote": json.dumps({alias: target}, ensure_ascii=False)[:240]})
    elif isinstance(aliases, list):
        for idx, item in enumerate(aliases):
            if isinstance(item, dict):
                alias = item.get("alias") or item.get("name")
                target = item.get("target") or item.get("path") or item.get("document")
                if alias and target:
                    decls.append({"alias": str(alias), "targets": [str(target)],
                                  "source": "#/aliases", "source_kind": "case_json",
                                  "locator": "#/aliases/%d" % idx,
                                  "quote": json.dumps(item, ensure_ascii=False)[:240]})
    return decls


def extract_case_library_hints(case: dict):
    hints = []
    for key in ("library_root", "library_path", "library", "material_root",
                "materials_root", "input_dir", "documents_dir", "data_dir"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            hints.append({"source": "#/" + key, "path": value.strip()})
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    hints.append({"source": "#/" + key, "path": item.strip()})
                elif isinstance(item, dict) and item.get("path"):
                    hints.append({"source": "#/" + key, "path": str(item["path"])})
    return hints


def case_rubric_blocks(case: dict):
    """Organizer rubric/checklist blocks that must be preserved verbatim."""
    blocks = {}
    for key in ("rubric", "checklist", "checks", "criteria", "scoring_rubric"):
        if key in case:
            blocks[key] = case[key]
    return blocks


# ---------------------------------------------------------------------------
# Discovery and inventory
# ---------------------------------------------------------------------------

def discover_library(input_root: str, case_hints, explicit=None):
    """Return (library_root, discovery record). Deterministic, never guesses."""
    input_root = os.path.abspath(input_root)
    candidates = []
    for hint in case_hints:
        path = hint["path"]
        if not os.path.isabs(path):
            path = os.path.join(input_root, path)
        if os.path.exists(path):
            candidates.append({"path": os.path.abspath(path), "source": hint["source"]})
    if explicit:
        path = os.path.abspath(explicit)
        if not os.path.exists(path):
            raise SkillError("explicit --library path does not exist: %s" % path)
        candidates.insert(0, {"path": path, "source": "cli:--library"})
    scanned = []
    if not candidates:
        for name in sorted(os.listdir(input_root)):
            path = os.path.join(input_root, name)
            if not os.path.isdir(path) or name.startswith("."):
                continue
            count = 0
            for _, _, files in os.walk(path):
                count += len([f for f in files if f not in SKIP_FILE_NAMES])
                if count > 5000:
                    break
            scanned.append({"path": path, "file_count": count, "source": "auto_scan"})
        preferred = {"library": 0, "materials": 1, "documents": 2,
                     "files": 3, "research-library": 4, "research_library": 4}
        scanned.sort(key=lambda r: (
            preferred.get(os.path.basename(r["path"]).lower(), 50),
            -r["file_count"], r["path"]))
        candidates.extend(scanned)
    if not candidates:
        return input_root, {"library_root": input_root, "selection": "input_root_fallback",
                            "candidates": scanned,
                            "notes": ["no subdirectory found; /input itself is the library root"]}
    chosen = candidates[0]["path"]
    if os.path.isfile(chosen):
        chosen = os.path.dirname(chosen)
    record = {
        "library_root": chosen,
        "selection": candidates[0]["source"],
        "candidates": candidates,
        "notes": [] if len(candidates) == 1 else [
            "multiple candidate roots observed; explicit hints win, otherwise common "
            "library/materials/documents names precede file count and lexical tie-breaks"],
    }
    return chosen, record


def iter_files(root: str, limits):
    """Bounded walk. Returns (files, skipped_dirs, depth_truncated)."""
    files, skipped_dirs, truncated = [], [], False
    root_depth = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=lambda e: skipped_dirs.append(
            {"relpath": relpath_posix(getattr(e, "filename", root) or root, root),
             "reason": "%s: %s" % (type(e).__name__, e)})):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".git"))
        depth = dirpath.rstrip(os.sep).count(os.sep) - root_depth
        if depth >= limits["max_scan_depth"]:
            if dirnames:
                truncated = True
            dirnames[:] = []
        for name in sorted(filenames):
            if name in SKIP_FILE_NAMES:
                continue
            path = os.path.join(dirpath, name)
            files.append(path)
            if len(files) >= limits["max_files"]:
                truncated = True
                return files, skipped_dirs, truncated
    return files, skipped_dirs, truncated


def detect_media(path: str, data: bytes, ext: str):
    head = data[:4096]
    if head[:5] == b"%PDF-" or head[:4] == b"%PDF":
        return "application/pdf", "pdf", "magic", (ext not in ("", ".pdf"))
    if head[:4] == b"PK\x03\x04":
        kind = "zip"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
            if "word/document.xml" in names:
                kind = "docx"
            elif "xl/workbook.xml" in names:
                kind = "xlsx"
            elif "ppt/presentation.xml" in names:
                kind = "pptx"
        except zipfile.BadZipFile:
            kind = "zip"
        media = MEDIA_BY_EXT.get("." + kind, "application/zip")
        return media, kind, "magic", ext.lstrip(".") != kind
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png", "magic", ext not in ("", ".png")
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpeg", "magic", ext not in ("", ".jpg", ".jpeg")
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", "gif", "magic", ext not in ("", ".gif")
    if head[:2] == b"\x1f\x8b":
        return "application/gzip", "gzip", "magic", ext not in ("", ".gz")
    if head[:5] == b"{\\rtf":
        return "application/rtf", "rtf", "magic", ext not in ("", ".rtf")
    if is_probably_text(data):
        media = MEDIA_BY_EXT.get(ext, "text/plain")
        kind = "text"
        if ext == ".json":
            kind = "json"
        elif ext in (".jsonl", ".ndjson"):
            kind = "jsonl"
        elif ext in (".csv", ".tsv"):
            kind = "csv"
        elif ext in (".xml",):
            kind = "xml"
        elif ext in (".html", ".htm"):
            kind = "html"
        elif ext in (".md", ".markdown"):
            kind = "markdown"
        return media, kind, "content", False
    media = MEDIA_BY_EXT.get(ext, "application/octet-stream")
    return media, (ext.lstrip(".") or "unknown"), "extension", False


def inventory_files(root: str, case_admin_paths, limits, library_scope=True):
    paths, skipped_dirs, truncated = iter_files(root, limits)
    admin_abs = {os.path.abspath(p) for p in case_admin_paths if p}
    entries, skipped = [], []
    for path in paths:
        rel = relpath_posix(path, root)
        entry = {
            "entry_id": entry_id_for(rel),
            "relpath": rel,
            "scope": "library",
            "bytes": None,
            "mtime_utc": None,
            "sha256": None,
            "document_id": None,
            "mode": None,
            "readable": False,
            "writable": False,
            "is_symlink": False,
            "extension": os.path.splitext(rel)[1].lower(),
            "media_type": None,
            "media_kind": None,
            "media_detected_by": None,
            "type_conflict": False,
            "status": "indexed",
            "extraction_status": None,
            "extraction_method": None,
            "notes": [],
        }
        if os.path.abspath(path) in admin_abs:
            entry["scope"] = "case_administration"
        elif os.path.basename(path) in CASE_ADMIN_NAMES and os.path.dirname(path) == root:
            entry["scope"] = "case_administration"
        st = safe_stat(path)
        if "error" in st:
            entry.update({"status": "stat_failed", "notes": [st["error"]]})
            entries.append(entry)
            continue
        entry["mode"] = st["mode"]
        entry["bytes"] = st["bytes"]
        entry["mtime_utc"] = st.get("mtime_utc")
        entry["is_symlink"] = st["is_symlink"]
        entry["writable"] = bool(st.get("bytes") is not None and os.access(path, os.W_OK))
        if st["is_symlink"]:
            entry["status"] = "symlink_skipped"
            entry["notes"].append("symlink not followed; content not read")
            entries.append(entry)
            continue
        if not readable(path):
            entry["status"] = "unreadable"
            entry["readable"] = False
            entry["notes"].append("open/read failed: permission or I/O error")
            entries.append(entry)
            continue
        entry["readable"] = True
        try:
            entry["sha256"] = sha256_file(path)
        except OSError as exc:
            entry["status"] = "unreadable"
            entry["notes"].append("hash read failed: %s: %s" % (type(exc).__name__, exc))
            entries.append(entry)
            continue
        entry["document_id"] = doc_id_for(entry["sha256"])
        try:
            with open(path, "rb") as fh:
                head = fh.read(min(entry["bytes"], 1 << 20))
            media, kind, detected_by, conflict = detect_media(path, head, entry["extension"])
            entry.update({"media_type": media, "media_kind": kind,
                          "media_detected_by": detected_by, "type_conflict": conflict})
        except OSError as exc:
            entry["notes"].append("media sniff failed: %s: %s" % (type(exc).__name__, exc))
        if entry["bytes"] == 0:
            entry["status"] = "empty"
            entry["extraction_status"] = "empty"
            entry["notes"].append("zero-byte file; no evidence can be anchored")
            entries.append(entry)
            continue
        if entry["bytes"] > limits["max_file_bytes"]:
            entry["status"] = "too_large_skipped"
            entry["extraction_status"] = "too_large_skipped"
            entry["notes"].append("bytes %d exceed max_file_bytes %d" %
                                  (entry["bytes"], limits["max_file_bytes"]))
        entries.append(entry)
    entries.sort(key=lambda e: e["relpath"])
    return entries, {
        "root": os.path.abspath(root),
        "file_count": len(entries),
        "depth_truncated": truncated,
        "skipped_directories": skipped_dirs,
        "limits": limits,
    }


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def decode_text(data: bytes):
    notes = []
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace"), "utf-8-sig", notes
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16"), "utf-16", notes
        except UnicodeDecodeError:
            notes.append("utf-16 BOM present but decode failed")
    try:
        return data.decode("utf-8"), "utf-8", notes
    except UnicodeDecodeError:
        notes.append("not valid UTF-8; fallback encoding used")
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            notes.append("decoded with fallback encoding %s" % enc)
            return text, enc, notes
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace"), "utf-8-replace", notes


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def line_offsets(text: str):
    offsets = [0]
    for match in re.finditer("\n", text):
        offsets.append(match.end())
    return offsets


def block_from_offsets(text, start, end, offsets, unit, page=None, unit_kind="paragraph"):
    line_start = 1 + text.count("\n", 0, start)
    line_end = 1 + text.count("\n", 0, max(start, end - 1))
    return {"char_start": start, "char_end": end, "line_start": line_start,
            "line_end": line_end, "unit": unit, "unit_kind": unit_kind, "page": page,
            "context": None}


def paragraphs(text: str):
    """Split on blank lines while keeping exact character offsets."""
    blocks = []
    offsets = line_offsets(text)
    pattern = re.compile(r"[^\n]+(?:\n(?!\s*\n)[^\n]+)*")
    idx = 0
    for match in pattern.finditer(text):
        body = match.group(0)
        if not body.strip():
            continue
        start = match.start()
        while start < match.end() and text[start] in "\n":
            start += 1
        idx += 1
        blocks.append(block_from_offsets(text, start, match.end(), offsets,
                                         "paragraph %d" % idx))
    return blocks


def line_group_blocks(text: str, target=1000, unit_kind="line-group"):
    blocks, offsets = [], line_offsets(text)
    start = None
    unit = 0
    lines = text.split("\n")
    pos = 0
    current = 0
    for i, line in enumerate(lines):
        if start is None:
            start = pos
            unit += 1
        current += len(line) + 1
        if current >= target:
            end = min(pos + len(line), len(text))
            blocks.append(block_from_offsets(text, start, end, offsets,
                                             "lines %d-%d" % (i + 1, i + 1),
                                             unit_kind=unit_kind))
            start = None
            current = 0
        pos += len(line) + 1
    if start is not None and start < len(text):
        blocks.append(block_from_offsets(text, start, len(text), offsets,
                                         "lines %d-%d" % (len(lines), len(lines)),
                                         unit_kind=unit_kind))
    return blocks


def csv_row_blocks(text: str):
    lines = text.split("\n")
    blocks, offsets = [], line_offsets(text)
    header = lines[0] if lines else ""
    pos = 0
    for i, line in enumerate(lines):
        end = pos + len(line)
        if line.strip():
            unit_kind = "header" if i == 0 else "row"
            unit = "header" if i == 0 else "row %d" % i
            block = block_from_offsets(text, pos, end, offsets, unit,
                                       unit_kind=unit_kind)
            if i > 0 and header:
                block["context"] = header
            blocks.append(block)
        pos = end + 1
    return blocks


def extract_text_document(entry, data, limits):
    text, encoding, notes = decode_text(data)
    text = normalize_newlines(text)
    truncated = False
    if len(text) > limits["max_text_chars"]:
        text = text[:limits["max_text_chars"]]
        truncated = True
        notes.append("text truncated at %d characters" % limits["max_text_chars"])
    kind = entry["media_kind"]
    if kind in ("csv",) or entry["extension"] in (".csv", ".tsv"):
        blocks = csv_row_blocks(text)
        method = "text_csv_rows"
    elif kind in ("json", "jsonl", "xml", "yaml") or entry["extension"] in (
            ".json", ".jsonl", ".ndjson", ".xml", ".yaml", ".yml", ".log"):
        blocks = line_group_blocks(text)
        method = "text_line_groups"
    elif kind == "html":
        blocks = paragraphs(text)
        method = "text_html_raw"
    else:
        blocks = paragraphs(text)
        method = "text_paragraphs"
    blocks = blocks[:limits["max_blocks_per_doc"]] or paragraphs(text)[:1]
    return {"canonical_text": text, "blocks": blocks, "encoding": encoding,
            "method": method, "notes": notes, "truncated": truncated,
            "page_unit": None}


def html_to_text(data: bytes):
    raw, encoding, notes = decode_text(data)
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|section|article|table)>", "\n\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    raw = normalize_newlines(raw)
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw).strip() + "\n"
    return raw, encoding, notes, "text_html_rendered"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_local(root, name):
    return [el for el in root.iter() if _local(el.tag) == name]


def _text_of(el):
    return "".join(t.text or "" for t in el.iter() if _local(t.tag) == "t")


def extract_docx(data: bytes):
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise SkillError("docx_package_unreadable: %s" % type(exc).__name__)
    root = ET.fromstring(xml_bytes)
    parts = []
    for para in _iter_local(root, "p"):
        text = _text_of(para).strip()
        if text:
            parts.append(text)
    text = "\n\n".join(parts) + ("\n" if parts else "")
    offsets = line_offsets(text)
    blocks, pos = [], 0
    for idx, part in enumerate(parts, 1):
        start = text.find(part, pos)
        if start < 0:
            start = pos
        end = start + len(part)
        pos = end
        blocks.append(block_from_offsets(text, start, end, offsets,
                                         "paragraph %d" % idx, unit_kind="paragraph"))
    notes.append("page numbers unavailable from OOXML; locator uses paragraph index")
    return {"canonical_text": text, "blocks": blocks, "encoding": "utf-8",
            "method": "ooxml_docx_paragraphs", "notes": notes, "truncated": False,
            "page_unit": None}


def extract_pptx(data: bytes):
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            slide_names = sorted(
                [n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
                key=lambda n: int(re.search(r"(\d+)", os.path.basename(n)).group(1)))
            if not slide_names:
                raise KeyError("no slide xml")
            parts = []
            for name in slide_names:
                root = ET.fromstring(zf.read(name))
                texts = [t.text or "" for t in root.iter() if _local(t.tag) == "t"]
                body = " ".join(x.strip() for x in texts if x.strip())
                if body:
                    parts.append((int(re.search(r"(\d+)", os.path.basename(name)).group(1)), body))
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise SkillError("pptx_package_unreadable: %s" % type(exc).__name__)
    chunks = ["[slide %d]\n%s" % (num, body) for num, body in parts]
    text = "\n\n".join(chunks) + "\n"
    blocks, pos = [], 0
    for num, body in parts:
        marker = "[slide %d]" % num
        start = text.find(marker, pos)
        if start < 0:
            start = pos
        end = start + len(marker) + 1 + len(body)
        pos = end
        blocks.append(block_from_offsets(text, start, end, line_offsets(text),
                                         "slide %d" % num, page=num, unit_kind="slide"))
    notes.append("slide numbers are structural slide order, not printed page numbers")
    return {"canonical_text": text, "blocks": blocks, "encoding": "utf-8",
            "method": "ooxml_pptx_slides", "notes": notes, "truncated": False,
            "page_unit": "slide"}


def extract_xlsx(data: bytes):
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in _iter_local(sroot, "si"):
                    shared.append("".join(t.text or "" for t in si.iter()
                                          if _local(t.tag) == "t"))
            workbook = ET.fromstring(zf.read("xl/workbook.xml"))
            sheet_names = [el.attrib.get("name", "sheet%d" % (i + 1))
                           for i, el in enumerate(_iter_local(workbook, "sheet"))]
            sheet_files = sorted(
                [n for n in zf.namelist()
                 if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)],
                key=lambda n: int(re.search(r"(\d+)", os.path.basename(n)).group(1)))
            rows_out = []
            for sheet_idx, name in enumerate(sheet_files):
                sroot = ET.fromstring(zf.read(name))
                label = sheet_names[sheet_idx] if sheet_idx < len(sheet_names) else "sheet%d" % (sheet_idx + 1)
                for row in _iter_local(sroot, "row"):
                    cells = []
                    for cell in _iter_local(row, "c"):
                        ref = cell.attrib.get("r", "?")
                        ctype = cell.attrib.get("t")
                        value = ""
                        if ctype == "s":
                            v = [x.text for x in cell.iter() if _local(x.tag) == "v"]
                            if v and v[0] is not None:
                                try:
                                    value = shared[int(v[0])]
                                except (ValueError, IndexError):
                                    value = ""
                        else:
                            texts = [x.text for x in cell.iter()
                                     if _local(x.tag) in ("v", "t") and x.text]
                            value = "".join(texts)
                        if value:
                            cells.append("%s=%s" % (ref, value.strip()))
                    if cells:
                        rows_out.append("[%s] row %s: %s" % (
                            label, row.attrib.get("r", "?"), "; ".join(cells)))
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise SkillError("xlsx_package_unreadable: %s" % type(exc).__name__)
    text = "\n".join(rows_out) + ("\n" if rows_out else "")
    blocks = []
    offset = line_offsets(text)
    pos = 0
    for idx, line in enumerate(rows_out, 1):
        start = text.find(line, pos)
        if start < 0:
            start = pos
        end = start + len(line)
        pos = end
        label = line.split("]")[0].lstrip("[") if "] " in line else "sheet"
        blocks.append(block_from_offsets(text, start, end, offset,
                                         "%s row %d" % (label, idx),
                                         unit_kind="sheet row"))
    notes.append("spreadsheet cells rendered as readable key=value rows; "
                 "empty cells are omitted")
    return {"canonical_text": text, "blocks": blocks, "encoding": "utf-8",
            "method": "ooxml_xlsx_rows", "notes": notes, "truncated": False,
            "page_unit": None}


def run_tool(cmd, timeout, stdin_bytes=None):
    try:
        proc = subprocess.run(cmd, input=stdin_bytes, capture_output=True,
                              timeout=timeout)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "stdout": proc.stdout, "stderr": proc.stderr[:(2000)]}
    except FileNotFoundError:
        return {"ok": False, "returncode": None, "stdout": b"",
                "stderr": b"missing_executable"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "stdout": b"",
                "stderr": b"timeout"}


def extract_pdf(path, data, limits, ocr_enabled, work_dir=None):
    notes = []
    if b"/Encrypt" in data[:200000]:
        return {"canonical_text": "", "blocks": [], "encoding": None,
                "method": "pdf_encrypted_detected", "notes": [
                    "PDF /Encrypt marker found; no decryption attempted"],
                "truncated": False, "page_unit": "page", "status_override": "pdf_encrypted"}
    if b"SYNTHETIC" in data[:4096] and b"NO_TEXT_LAYER" in data[:4096]:
        return {"canonical_text": "", "blocks": [], "encoding": None,
                "method": "pdf_synthetic_placeholder", "notes": [
                    "synthetic test placeholder: declared scan-only, no text layer",
                    "no extraction attempted; use OCR in a real run if authorized"],
                "truncated": False, "page_unit": "page",
                "status_override": "scan_or_ocr_required"}
    pdftotext = which_tool("pdftotext")
    if pdftotext:
        cmd = [pdftotext, "-layout", "-enc", "UTF-8", path, "-"]
        result = run_tool(cmd, limits["subprocess_timeout"])
        if result["ok"]:
            text, encoding, dec_notes = decode_text(result["stdout"])
            notes.extend(dec_notes)
            text = normalize_newlines(text)
            pages = text.split("\f")
            if sum(1 for p in pages if p.strip()) == 0:
                notes.append("pdftotext produced no text: scan or OCR required")
                status = "scan_or_ocr_required"
                text, pages = "", [""]
            else:
                status = "extracted"
            if len(pages) > limits["max_pdf_pages"]:
                pages = pages[:limits["max_pdf_pages"]]
                notes.append("PDF pages truncated at %d" % limits["max_pdf_pages"])
            texts, blocks = [], []
            page_texts = [(page_no, page.rstrip("\n"))
                          for page_no, page in enumerate(pages, 1)]
            canonical = "\n\n".join(text for _, text in page_texts if text.strip())
            cursor = 0
            for page_no, page in page_texts:
                if not page.strip():
                    continue
                start = canonical.find(page, cursor)
                if start < 0:
                    start = cursor
                end = min(start + len(page), len(canonical))
                blocks.append({"char_start": start, "char_end": end,
                               "line_start": 1 + canonical.count("\n", 0, start),
                               "line_end": 1 + canonical.count("\n", 0, max(start, end - 1)),
                               "unit": "page %d" % page_no, "unit_kind": "page",
                               "page": page_no})
                cursor = end
                texts.append(page)
            notes.append("page numbers are PDF page indices (1-based), not printed labels")
            return {"canonical_text": canonical, "blocks": blocks,
                    "encoding": encoding, "method": "pdftotext_layout",
                    "notes": notes, "truncated": len(pages) >= limits["max_pdf_pages"],
                    "page_unit": "page", "status_override": status}
        notes.append("pdftotext failed: returncode=%s stderr=%s" % (
            result["returncode"], result["stderr"].decode("utf-8", "replace")[:300]))
    if ocr_enabled:
        ocr = ocr_pdf_pages(path, limits, work_dir=work_dir)
        notes.extend(ocr["notes"])
        if ocr["canonical_text"].strip():
            return {"canonical_text": ocr["canonical_text"], "blocks": ocr["blocks"],
                    "encoding": "utf-8", "method": "ocr_tesseract",
                    "notes": notes, "truncated": ocr["truncated"],
                    "page_unit": "page", "status_override": "ocr_extracted",
                    "ocr_confidence": ocr["confidence"]}
    return {"canonical_text": "", "blocks": [], "encoding": None,
            "method": "pdf_text_unavailable", "notes": notes,
            "truncated": False, "page_unit": "page",
            "status_override": "unparsed_tool_missing" if not pdftotext else "scan_or_ocr_required"}


def ocr_pdf_pages(path, limits, max_pages=None, dpi=200, work_dir=None):
    notes, blocks, texts, scores = [], [], [], []
    max_pages = max_pages or limits.get("max_ocr_pages", 10)
    pdftoppm = which_tool("pdftoppm")
    tesseract = which_tool("tesseract")
    if not pdftoppm or not tesseract:
        return {"canonical_text": "", "blocks": [], "notes": [
            "OCR requested but pdftoppm/tesseract unavailable"], "confidence": None,
            "truncated": False}
    temp_parent = work_dir if work_dir and os.path.isdir(work_dir) else None
    tmpdir = tempfile.mkdtemp(prefix="rlqa-ocr-", dir=temp_parent)
    try:
        for page in range(1, max_pages + 1):
            prefix = os.path.join(tmpdir, "page-%03d" % page)
            render = run_tool([pdftoppm, "-r", str(dpi), "-png", "-f", str(page),
                               "-l", str(page), path, prefix], limits["subprocess_timeout"])
            if not render["ok"]:
                notes.append("render failed at page %d" % page)
                break
            images = sorted(f for f in os.listdir(tmpdir)
                            if f.startswith("page-%03d" % page) and f.endswith(".png"))
            if not images:
                break
            img = os.path.join(tmpdir, images[0])
            ocr = run_tool([tesseract, img, "stdout", "--psm", "6", "tsv"],
                           limits["subprocess_timeout"])
            page_scores = []
            lines = []
            if ocr["ok"]:
                for row in csv.DictReader(io.StringIO(
                        ocr["stdout"].decode("utf-8", "replace")), delimiter="\t"):
                    text = (row.get("text") or "").strip()
                    if text:
                        lines.append(text)
                    try:
                        conf = float(row.get("conf") or -1)
                        if conf >= 0:
                            page_scores.append(conf)
                    except ValueError:
                        pass
            page_text = " ".join(lines)
            if not page_text.strip():
                notes.append("OCR returned no text for page %d" % page)
                break
            texts.append(page_text)
            scores.extend(page_scores)
            notes.append("OCR page %d confidence %.1f" % (
                page, sum(page_scores) / len(page_scores) if page_scores else -1))
            if page_text:
                blocks.append(None)
        canonical = "\n\n".join(texts)
        offset = 0
        out_blocks = []
        for page_no, page_text in enumerate(texts, 1):
            start = canonical.find(page_text, offset)
            if start < 0:
                start = offset
            out_blocks.append({"char_start": start, "char_end": start + len(page_text),
                               "line_start": 1 + canonical.count("\n", 0, start),
                               "line_end": 1 + canonical.count("\n", 0, start + len(page_text)),
                               "unit": "page %d" % page_no, "unit_kind": "page",
                               "page": page_no})
            offset = start + len(page_text)
        confidence = round(sum(scores) / len(scores), 1) if scores else None
        return {"canonical_text": canonical, "blocks": out_blocks, "notes": notes,
                "confidence": confidence, "truncated": len(texts) >= max_pages}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def ocr_image(path, limits):
    """OCR one supplied image without modifying the input directory."""
    tesseract = which_tool("tesseract")
    if not tesseract:
        return {"canonical_text": "", "blocks": [], "encoding": None,
                "method": "image_ocr_unavailable", "notes": [
                    "OCR requested but tesseract is unavailable"],
                "truncated": False, "page_unit": None,
                "status_override": "unparsed_tool_missing"}
    result = run_tool([tesseract, path, "stdout", "--psm", "6", "tsv"],
                      limits["subprocess_timeout"])
    if not result["ok"]:
        return {"canonical_text": "", "blocks": [], "encoding": None,
                "method": "image_ocr_failed", "notes": [
                    "tesseract failed: returncode=%s stderr=%s" % (
                        result["returncode"],
                        result["stderr"].decode("utf-8", "replace")[:300])],
                "truncated": False, "page_unit": None,
                "status_override": "scan_or_ocr_required"}
    words, scores = [], []
    for row in csv.DictReader(io.StringIO(
            result["stdout"].decode("utf-8", "replace")), delimiter="\t"):
        word = (row.get("text") or "").strip()
        if word:
            words.append(word)
        try:
            score = float(row.get("conf") or -1)
            if score >= 0:
                scores.append(score)
        except ValueError:
            pass
    text = " ".join(words).strip()
    if not text:
        return {"canonical_text": "", "blocks": [], "encoding": "utf-8",
                "method": "image_ocr_tesseract", "notes": [
                    "OCR returned no text"], "truncated": False,
                "page_unit": None, "status_override": "scan_or_ocr_required",
                "ocr_confidence": None}
    block = {"char_start": 0, "char_end": len(text), "line_start": 1,
             "line_end": 1, "unit": "image OCR", "unit_kind": "image",
             "page": None, "context": None}
    confidence = round(sum(scores) / len(scores), 1) if scores else None
    return {"canonical_text": text, "blocks": [block], "encoding": "utf-8",
            "method": "image_ocr_tesseract", "notes": [
                "OCR text is machine-derived; verify low-confidence claims"],
            "truncated": False, "page_unit": None,
            "status_override": "ocr_extracted", "ocr_confidence": confidence}


def extract_document(entry, path, limits, ocr_enabled, work_dir=None):
    with open(path, "rb") as fh:
        data = fh.read(limits["max_file_bytes"] + 1)
    kind = entry.get("media_kind")
    try:
        if kind == "pdf":
            payload = extract_pdf(path, data, limits, ocr_enabled, work_dir=work_dir)
        elif kind == "docx":
            payload = extract_docx(data)
        elif kind == "pptx":
            payload = extract_pptx(data)
        elif kind == "xlsx":
            payload = extract_xlsx(data)
        elif kind == "html":
            text, encoding, notes, method = html_to_text(data)
            blocks = paragraphs(text)
            payload = {"canonical_text": text, "blocks": blocks, "encoding": encoding,
                       "method": method, "notes": notes, "truncated": False,
                       "page_unit": None}
        elif kind == "text":
            payload = extract_text_document(entry, data, limits)
        elif kind in ("png", "jpeg", "gif", "tiff", "bmp", "webp"):
            payload = ocr_image(path, limits) if ocr_enabled else {
                "canonical_text": "", "blocks": [], "encoding": None,
                "method": "image_no_text", "notes": [
                    "image file; OCR was not enabled"],
                "truncated": False, "page_unit": None,
                "status_override": "scan_or_ocr_required"}
        elif kind in ("gzip", "zip"):
            payload = {"canonical_text": "", "blocks": [], "encoding": None,
                       "method": "archive_not_expanded", "notes": [
                           "archive expanded only when the case authorizes it"],
                       "truncated": False, "page_unit": None,
                       "status_override": "unparsed_format"}
        else:
            if is_probably_text(data):
                payload = extract_text_document(entry, data, limits)
                payload["notes"].append(
                    "unknown extension parsed as text; content, not filename, drove this")
            else:
                payload = {"canonical_text": "", "blocks": [], "encoding": None,
                           "method": "binary_unsupported", "notes": [
                               "binary content with no supported parser"],
                           "truncated": False, "page_unit": None,
                           "status_override": "unparsed_format"}
    except SkillError as exc:
        payload = {"canonical_text": "", "blocks": [], "encoding": None,
                   "method": "parser_error", "notes": [str(exc)],
                   "truncated": False, "page_unit": None,
                   "status_override": "unparsed_format"}
    status = payload.pop("status_override", None)
    if status is None:
        if not payload.get("canonical_text", "").strip():
            status = "empty"
        elif payload.get("truncated"):
            status = "partial"
        else:
            status = "extracted"
    payload["status"] = status
    payload["page_unit"] = payload.get("page_unit")
    return payload


# ---------------------------------------------------------------------------
# Anchors
# ---------------------------------------------------------------------------

def build_anchors(documents, limits):
    anchors = []
    for doc in documents:
        if doc["extraction_status"] not in ("extracted", "partial", "ocr_extracted"):
            continue
        text = doc["_canonical_text"]
        produced = 0
        for block_idx, block in enumerate(doc["_blocks"]):
            if produced >= limits["max_chunks_per_doc"]:
                doc["warnings"].append(
                    "anchor limit %d reached; later blocks not indexed" %
                    limits["max_chunks_per_doc"])
                break
            span = text[block["char_start"]:block["char_end"]]
            pieces = bounded_split(span, limits["chunk_chars"]) or []
            local = 0
            cursor = block["char_start"]
            for piece in pieces:
                if produced >= limits["max_chunks_per_doc"]:
                    break
                start = text.find(piece, cursor)
                if start < 0:
                    start = cursor
                end = start + len(piece)
                cursor = end
                excerpt = piece[:limits["excerpt_chars"]]
                chunk_hash = sha256_text(piece)
                anchor_id = short_id(
                    "anc_", "%s|%s|%s|%d|%d|%s" % (
                        doc["document_id"], doc["canonical_relpath"], block.get("page"),
                        block_idx, local, chunk_hash), 12)
                locator_parts = [doc["canonical_relpath"]]
                if block.get("page") is not None:
                    locator_parts.append("%s %s" % (
                        doc.get("page_unit") or "page", block["page"]))
                locator_parts.append("L%d-L%d" % (block["line_start"], block["line_end"]))
                locator_parts.append(block["unit"])
                anchors.append({
                    "anchor_id": anchor_id,
                    "document_id": doc["document_id"],
                    "entry_id": doc["canonical_entry_id"],
                    "relpath": doc["canonical_relpath"],
                    "sha256": doc["sha256"],
                    "page": block.get("page"),
                    "page_unit": doc.get("page_unit"),
                    "block_index": block_idx,
                    "chunk_index": local,
                    "unit": block["unit"],
                    "unit_kind": block["unit_kind"],
                    "line_start": block["line_start"],
                    "line_end": block["line_end"],
                    "char_start": start,
                    "char_end": end,
                    "locator": ", ".join(locator_parts),
                    "context": block.get("context"),
                    "excerpt": excerpt,
                    "excerpt_sha256": chunk_hash,
                    "extraction_method": doc["extraction_method"],
                    "extraction_quality": doc["extraction_quality"],
                    "ocr_confidence": doc.get("ocr_confidence"),
                    "work_id": doc.get("work_id"),
                    "version_state": doc.get("version_state"),
                    "version_kind": doc.get("version_kind"),
                })
                produced += 1
                local += 1
        doc["anchor_count"] = produced
    anchors.sort(key=lambda a: (a["relpath"], a["page"] if a["page"] is not None else -1,
                                a["block_index"], a["chunk_index"]))
    return anchors


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------

def shingles(tokens, size=5):
    ordered = sorted(tokens)
    if len(ordered) < size:
        return {" ".join(ordered)} if ordered else set()
    return {" ".join(ordered[i:i + size]) for i in range(len(ordered) - size + 1)}


def detect_duplicates(entries, extracts):
    by_hash = defaultdict(list)
    for entry in entries:
        if entry.get("sha256"):
            by_hash[entry["sha256"]].append(entry)
    exact = []
    for sha, group in sorted(by_hash.items()):
        if len(group) < 2:
            continue
        group.sort(key=lambda e: (len(e["relpath"]), e["relpath"]))
        exact.append({
            "sha256": sha,
            "document_id": group[0]["document_id"],
            "canonical_entry_id": group[0]["entry_id"],
            "canonical_relpath": group[0]["relpath"],
            "entries": [{"entry_id": e["entry_id"], "relpath": e["relpath"],
                         "scope": e["scope"], "mode": e["mode"]} for e in group],
            "basis": "identical_sha256",
        })
    probable, near = [], []
    candidates = [e for e in entries
                  if e.get("sha256") and e.get("scope") == "library"
                  and e["entry_id"] in extracts
                  and extracts[e["entry_id"]].get("status") in ("extracted", "partial", "ocr_extracted")]
    token_sets, shingle_sets = {}, {}
    for entry in candidates:
        tokens = tokenize(extracts[entry["entry_id"]].get("canonical_text", "")[:200000])
        token_sets[entry["entry_id"]] = tokens
        shingle_sets[entry["entry_id"]] = shingles(tokens)
    inverted = defaultdict(list)
    for entry in candidates:
        for sh in sorted(shingle_sets[entry["entry_id"]]):
            inverted[sh].append(entry["entry_id"])
    pair_shared = Counter()
    pair_shingles = defaultdict(int)
    max_bucket = 40
    dense = 0
    for sh, members in sorted(inverted.items()):
        if len(members) < 2:
            continue
        if len(members) > max_bucket:
            dense += 1
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                if a == b:
                    continue
                if extracts[a].get("sha256") == extracts[b].get("sha256"):
                    continue  # already reported as an exact (hash) duplicate
                key = (a, b) if a < b else (b, a)
                pair_shared[key] += 1
                pair_shingles[key] += 1
    relpaths = {e["entry_id"]: e["relpath"] for e in entries}
    for (a, b), shared in sorted(pair_shared.items()):
        if shared < 3:
            continue
        sa, sb = shingle_sets[a], shingle_sets[b]
        ta, tb = token_sets[a], token_sets[b]
        if not sa or not sb or not ta or not tb:
            continue
        jacc = len(sa & sb) / len(sa | sb)
        jacc_tok = len(ta & tb) / len(ta | tb)
        if jacc < 0.55 and jacc_tok < 0.6:
            continue
        similarity = round(max(jacc, jacc_tok), 4)
        row = {
            "candidate_id": short_id("dup_", a + "|" + b, 10),
            "a_entry_id": a,
            "b_entry_id": b,
            "a_relpath": relpaths[a],
            "b_relpath": relpaths[b],
            "a_document_id": extracts[a].get("document_id"),
            "b_document_id": extracts[b].get("document_id"),
            "similarity": similarity,
            "shared_shingles": shared,
            "basis": "normalized_text_shingles_and_token_jaccard",
            "status": "review_required",
            "note": ("same normalized content, different bytes; not an exact duplicate"
                     if extracts[a].get("document_id") != extracts[b].get("document_id")
                     else "same bytes reached by different extraction"),
        }
        (probable if similarity >= 0.8 else near).append(row)
    probable.sort(key=lambda r: (-r["similarity"], r["a_relpath"], r["b_relpath"]))
    near.sort(key=lambda r: (-r["similarity"], r["a_relpath"], r["b_relpath"]))
    return {
        "schema": "rlqa-duplicates-1",
        "policy_version": POLICY_VERSION,
        "exact": exact,
        "probable": probable[:200],
        "near": near[:200],
        "method": {
            "exact_basis": "sha256 equality only; matching names/titles never imply exactness",
            "probable_basis": "shared 5-token shingles >= 3, Jaccard >= 0.80; review required",
            "near_basis": "0.55-0.80 similarity; listed, never merged",
            "dense_bucket_skipped": dense,
            "max_bucket": max_bucket,
            "tokenization": "latin words + CJK bigrams + numbers",
        },
        "counts": {"exact_groups": len(exact), "probable_pairs": len(probable),
                   "near_pairs": len(near)},
    }


# ---------------------------------------------------------------------------
# Metadata, aliases, version graph
# ---------------------------------------------------------------------------

VERSION_KIND_WORDS = {
    "preprint": "preprint", "accepted": "accepted_manuscript",
    "accepted_manuscript": "accepted_manuscript", "manuscript": "manuscript",
    "vor": "version_of_record", "version_of_record": "version_of_record",
    "published": "version_of_record", "revision": "revision",
    "supplement": "supplement", "supplementary": "supplement",
    "dataset": "dataset", "thesis": "thesis", "note": "note",
    "administrative": "administrative", "report": "report",
    "draft": "manuscript", "camera_ready": "version_of_record",
}
VERSION_STATE_WORDS = {
    "current": "current", "latest": "current", "active": "current",
    "superseded": "superseded", "historical": "historical", "old": "historical",
    "obsolete": "historical", "archived": "historical", "retracted": "retracted",
    "corrected": "corrected", "draft": "draft",
}
FILENAME_VERSION_HINTS = (
    (re.compile(r"(?:^|[_\-.])preprint(?:$|[_\-.])", re.I), "preprint"),
    (re.compile(r"(?:^|[_\-.])accepted(?:$|[_\-.])", re.I), "accepted_manuscript"),
    (re.compile(r"(?:^|[_\-.])(?:vor|published)(?:$|[_\-.])", re.I), "version_of_record"),
    (re.compile(r"(?:^|[_\-.])supp(?:l|lement)?(?:$|[_\-.])", re.I), "supplement"),
    (re.compile(r"(?:^|[_\-.])v(\d+)(?:$|[_\-.])", re.I), "revision"),
)

MD_FRONT_KEYS = {
    "title", "authors", "author", "year", "date", "doi", "arxiv", "venue",
    "journal", "project", "keywords", "version", "version_kind", "version_state",
    "status", "supersedes", "superseded_by", "is_version_of", "work_id",
    "document_type", "language", "aliases", "notes",
}


def parse_front_matter(text: str):
    """Tiny YAML subset for `key: value` lines inside a leading --- block."""
    if not text.startswith("---"):
        return {}, None
    end = text.find("\n---", 3)
    if end < 0:
        return {}, None
    body = text[3:end]
    fields = {}
    for offset, raw in enumerate(body.split("\n"), 2):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"([A-Za-z_][A-Za-z0-9_\- ]*)\s*:\s*(.*)$", line)
        if not m:
            continue
        key = m.group(1).strip().lower().replace(" ", "_").replace("-", "_")
        value = m.group(2).strip().strip('"').strip("'")
        if not value:
            continue
        if key in ("authors", "author", "keywords", "aliases"):
            items = [v.strip().strip('"').strip("'") for v in re.split(r"[,;]", value)]
            fields[key] = [i for i in items if i]
        else:
            fields[key] = value
        fields.setdefault("_locators", {})[key] = "L%d" % offset
    if fields:
        fields["_front_matter"] = True
    return fields, ("L1-L%d" % (body.count("\n") + 2))


def merge_field(meta: dict, field: str, value, evidence):
    if value in (None, "", [], {}):
        return
    if field not in meta:
        meta[field] = {"value": value, "state": "declared", "evidence": [evidence],
                       "alternatives": []}
        return
    existing = meta[field]
    same = json.dumps(existing["value"], sort_keys=True, ensure_ascii=False) == \
        json.dumps(value, sort_keys=True, ensure_ascii=False)
    if same:
        existing["evidence"].append(evidence)
        return
    existing["state"] = "conflicting"
    existing["alternatives"].append({"value": value, "evidence": [evidence]})
    existing.setdefault("conflict_note", "values disagree across sources; winner "
                        "selected by precedence, alternatives preserved")


PRECEDENCE = ("case_metadata", "administrative_note", "sidecar_metadata",
              "embedded_metadata", "filename_hint", "content_inference")


def field_rank(evidence):
    return PRECEDENCE.index(evidence.get("basis")) if evidence.get("basis") in PRECEDENCE else 99


def resolve_field_winner(meta):
    for field, record in meta.items():
        if record.get("state") == "conflicting" and record.get("alternatives"):
            options = [{"value": record["value"], "evidence": record["evidence"]}]
            options.extend(record["alternatives"])
            options.sort(key=lambda o: (min(field_rank(e) for e in o["evidence"]),
                                        -len(o["evidence"])))
            record["winner"] = options[0]["value"]
            record["losing_values"] = [o["value"] for o in options[1:]]
            record["resolution"] = "precedence"
        else:
            record.setdefault("winner", record.get("value"))


def metadata_from_case(case_rows, relpaths):
    """Match organizer metadata rows to library relpaths (path or basename)."""
    index, unmatched = {}, []
    for row in case_rows:
        raw = row["path"].replace("\\", "/").lstrip("./")
        base = os.path.basename(raw)
        for rel in relpaths:
            if rel == raw or rel.endswith("/" + raw) or rel == base or \
                    os.path.basename(rel) == base:
                index.setdefault(rel, []).append(row)
                break
        else:
            unmatched.append(row)
    return index, unmatched


def parse_sidecar_metadata(entry, root, relpaths):
    """`<file>.metadata.json` or root-level metadata.json/documents.json."""
    rel = entry["relpath"]
    base_dir = os.path.dirname(os.path.join(root, rel))
    sidecar = os.path.join(base_dir, os.path.basename(rel) + ".metadata.json")
    if not os.path.isfile(sidecar):
        return None
    try:
        data = read_json(sidecar)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return {"fields": data, "source": relpath_posix(sidecar, root),
            "locator": "#", "basis": "sidecar_metadata"}


def load_root_metadata(root):
    collected = {}
    for name in ("metadata.json", "library-metadata.json", "documents.json",
                 "library.json"):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            data = read_json(path)
        except Exception:
            continue
        records = data.get("documents") if isinstance(data, dict) else None
        if isinstance(records, list):
            for idx, item in enumerate(records):
                if isinstance(item, dict) and item.get("path"):
                    collected.setdefault(str(item["path"]).lstrip("./"), []).append({
                        "fields": {k: v for k, v in item.items() if k not in ("path",)},
                        "source": name, "locator": "#/documents/%d" % idx,
                        "basis": "sidecar_metadata"})
        elif isinstance(data, dict):
            for rel, fields in data.items():
                if isinstance(fields, dict):
                    collected.setdefault(rel.lstrip("./"), []).append({
                        "fields": fields, "source": name, "locator": "#/" + rel,
                        "basis": "sidecar_metadata"})
    return collected


ADMIN_NOTE_NAME_RE = re.compile(
    r"(version|alias|administrat|manifest|catalog|说明|版本|别名)",
    re.I)


def load_alias_files(entries, root):
    """Alias registries shipped as JSON next to the library."""
    decls = []
    for entry in entries:
        if entry["scope"] != "library" or entry["extension"] != ".json":
            continue
        name = os.path.basename(entry["relpath"]).lower()
        if "alias" not in name:
            continue
        path = os.path.join(root, entry["relpath"])
        try:
            data = read_json(path)
        except Exception:
            continue
        aliases = data.get("aliases") if isinstance(data, dict) else None
        if isinstance(aliases, dict):
            for alias, target in sorted(aliases.items()):
                targets = target if isinstance(target, list) else [target]
                decls.append({"alias": str(alias),
                              "targets": [str(t) for t in targets],
                              "source": entry["relpath"],
                              "source_kind": "alias_registry",
                              "locator": "#/aliases/%s" % alias,
                              "quote": json.dumps({str(alias): target},
                                                  ensure_ascii=False)[:240]})
        elif isinstance(aliases, list):
            for idx, item in enumerate(aliases):
                if not isinstance(item, dict):
                    continue
                alias = item.get("alias") or item.get("name")
                target = item.get("target") or item.get("path")
                if alias and target:
                    decls.append({"alias": str(alias), "targets": [str(target)],
                                  "source": entry["relpath"],
                                  "source_kind": "alias_registry",
                                  "locator": "#/aliases/%d" % idx,
                                  "quote": json.dumps(item, ensure_ascii=False)[:240]})
    return decls


def admin_note_candidates(entries):
    """Text notes that can carry administrative version/alias statements.

    JSON alias registries are handled by `load_alias_files`; JSON is not parsed
    line-by-line here. A generic README is documentation, not an administrative
    note, unless it lives in an admin-style directory.
    """
    out = []
    for entry in entries:
        if entry["scope"] != "library":
            continue
        if entry.get("extraction_status") not in ("extracted", "partial",
                                                  "ocr_extracted"):
            continue
        if entry["extension"] not in (".md", ".txt", ".yaml", ".yml"):
            continue
        rel = entry["relpath"]
        name = os.path.basename(rel)
        parent = os.path.basename(os.path.dirname(rel)).lower()
        if parent in ("admin", "administration", "metadata", "meta", "管理"):
            out.append(entry)
            continue
        if ADMIN_NOTE_NAME_RE.search(name):
            out.append(entry)
    out.sort(key=lambda e: e["relpath"])
    return out


SUPERSEDES_RE = re.compile(
    r"^(?P<a>.+?)\s+(?:supersedes|replaces|取代|替代了?|覆盖了?)\s+(?P<b>.+?)$", re.I)
SUPERSEDED_BY_RE = re.compile(
    r"^(?P<b>.+?)\s+(?:is\s+)?superseded\s+by\s+(?P<a>.+?)$|"
    r"^(?P<b2>.+?)\s*已被\s*(?P<a2>.+?)\s*(?:取代|替代)$", re.I)
CURRENT_OF_RE = re.compile(
    r"^(?P<a>.+?)\s+(?:is|remains)\s+the\s+(?:current|latest|authoritative)\s+"
    r"(?:version|revision|edition)\s+of\s+(?P<b>.+?)$|"
    r"^(?P<a2>.+?)\s*是\s*(?P<b2>.+?)\s*的\s*(?:当前|最新)\s*版本$", re.I)
EARLIER_OF_RE = re.compile(
    r"^(?P<a>.+?)\s+(?:is|was)\s+an?\s+(?:earlier|previous|older|historical)\s+"
    r"(?:version|revision|draft)\s+of\s+(?P<b>.+?)$|"
    r"^(?P<a2>.+?)\s*是\s*(?P<b2>.+?)\s*的\s*(?:早期|旧|历史)\s*版本$", re.I)
ALIAS_RE = re.compile(
    r"^(?:alias|aliases|别名|又称|简称)\s*[:：=]\s*(?P<alias>.+?)\s*"
    r"(?:->|=>|=|→|指向|对应)\s*(?P<target>.+?)$", re.I)
STATE_RE = re.compile(
    r"^(?P<path>.+?)\s*(?:[:=]|->)\s*(?:status|version_state|state)\s*[=:]\s*"
    r"(?P<value>current|latest|superseded|historical|archived|draft|retracted|"
    r"corrected|obsolete)\b", re.I)
KIND_RE = re.compile(
    r"^(?P<path>.+?)\s*(?:[:=]|->)\s*(?:version_kind|kind|type)\s*[=:]\s*"
    r"(?P<value>[a-z_]+)\b", re.I)


def clean_token(token: str) -> str:
    token = token.strip().strip("`'\"“”‘’").strip()
    token = re.sub(r"\s+(?:for|in|as|of|and)\s+.*$", "", token, flags=re.I)
    token = token.rstrip(".,;:，。；：)）]】")
    return token.strip()


class Resolver:
    """Resolve admin-note targets to entry/document IDs using actual filenames."""

    def __init__(self, entries, docs_by_id):
        self.entries = entries
        self.exact = {}
        self.basename = defaultdict(list)
        self.title = defaultdict(list)
        for entry in entries:
            rel = entry["relpath"]
            self.exact[rel.lower()] = entry
            self.exact[os.path.basename(rel).lower()] = entry
            stem = os.path.splitext(os.path.basename(rel))[0].lower()
            self.basename[stem].append(entry)
            self.basename[stem.replace("_", "-")].append(entry)
            self.basename[stem.replace("-", "_")].append(entry)
        for doc_id, doc in docs_by_id.items():
            title = ((doc.get("metadata", {}).get("title") or {}).get("winner") or "")
            if title:
                self.title[normalize_key(title)].append(doc)

    def resolve(self, token: str):
        token = clean_token(token)
        if not token:
            return None, "empty_target"
        low = token.lower().lstrip("./")
        if low in self.exact:
            return self.exact[low], "relpath_or_basename"
        if low in self.basename and len(self.basename[low]) == 1:
            return self.basename[low][0], "basename_stem"
        key = normalize_key(token)
        if key in self.title and len(self.title[key]) == 1:
            doc = self.title[key][0]
            for entry in self.entries:
                if entry["entry_id"] == doc["canonical_entry_id"]:
                    return entry, "title"
        for entry in self.entries:
            stem = os.path.splitext(os.path.basename(entry["relpath"]))[0]
            if normalize_key(stem) == key:
                return entry, "normalized_stem"
        return None, "unresolved"


def normalize_key(text: str) -> str:
    text = str(text).lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text)
    return text


def parse_admin_notes(entries, docs_by_id, extracts, resolver):
    relations, aliases, unresolved, states, kinds = [], [], [], [], []
    for entry in admin_note_candidates(entries):
        rel = entry["relpath"]
        text = extracts.get(entry["entry_id"], {}).get("canonical_text", "")
        if not text:
            continue
        for line_no, raw in enumerate(text.split("\n"), 1):
            line = raw.strip().lstrip("-*•").strip()
            if not line or len(line) > 400:
                continue
            if line.startswith("#"):
                continue
            evidence = {"source": rel, "locator": "L%d" % line_no,
                        "quote": raw.strip()[:240], "basis": "administrative_note"}
            m = ALIAS_RE.match(line)
            if m:
                alias, target = m.group("alias"), m.group("target")
                resolved, how = resolver.resolve(target)
                aliases.append({"alias": clean_token(alias),
                                "target_token": target,
                                "target_entry_id": resolved["entry_id"] if resolved else None,
                                "target_document_id": resolved["document_id"] if resolved else None,
                                "resolution": how,
                                "status": "resolved" if resolved else "broken_alias",
                                "evidence": [evidence]})
                continue
            m = SUPERSEDED_BY_RE.match(line)
            if m:
                b_raw = m.group("b") or m.group("b2")
                a_raw = m.group("a") or m.group("a2")
                b, bhow = resolver.resolve(b_raw)
                a, ahow = resolver.resolve(a_raw)
                if a and b:
                    relations.append({"from_entry_id": a["entry_id"],
                                      "to_entry_id": b["entry_id"],
                                      "relation": "supersedes",
                                      "basis": "administrative_note",
                                      "evidence": [evidence]})
                else:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target",
                                       "unresolved_tokens": [t for t, r in
                                                             ((a_raw, a), (b_raw, b)) if not r]})
                continue
            m = SUPERSEDES_RE.match(line)
            if m:
                a, ahow = resolver.resolve(m.group("a"))
                b, bhow = resolver.resolve(m.group("b"))
                if a and b:
                    relations.append({"from_entry_id": a["entry_id"],
                                      "to_entry_id": b["entry_id"],
                                      "relation": "supersedes",
                                      "basis": "administrative_note",
                                      "evidence": [evidence]})
                else:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target",
                                       "unresolved_tokens": [t for t, r in
                                                             ((m.group("a"), a), (m.group("b"), b))
                                                             if not r]})
                continue
            m = CURRENT_OF_RE.match(line)
            if m:
                a_raw = m.group("a") or m.group("a2")
                b_raw = m.group("b") or m.group("b2")
                a, _ = resolver.resolve(a_raw)
                b, _ = resolver.resolve(b_raw)
                if a and b:
                    relations.append({"from_entry_id": a["entry_id"],
                                      "to_entry_id": b["entry_id"],
                                      "relation": "current_version_of",
                                      "basis": "administrative_note",
                                      "evidence": [evidence]})
                else:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target",
                                       "unresolved_tokens": [a_raw, b_raw]})
                continue
            m = EARLIER_OF_RE.match(line)
            if m:
                a_raw = m.group("a") or m.group("a2")
                b_raw = m.group("b") or m.group("b2")
                a, _ = resolver.resolve(a_raw)
                b, _ = resolver.resolve(b_raw)
                if a and b:
                    relations.append({"from_entry_id": a["entry_id"],
                                      "to_entry_id": b["entry_id"],
                                      "relation": "earlier_version_of",
                                      "basis": "administrative_note",
                                      "evidence": [evidence]})
                else:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target",
                                       "unresolved_tokens": [a_raw, b_raw]})
                continue
            m = STATE_RE.match(line)
            if m:
                entry_target, how = resolver.resolve(m.group("path"))
                value = VERSION_STATE_WORDS.get(m.group("value").lower())
                if entry_target and value:
                    states.append({"entry_id": entry_target["entry_id"],
                                   "value": value, "evidence": [evidence],
                                   "resolution": how})
                elif not entry_target:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target"})
                continue
            m = KIND_RE.match(line)
            if m:
                entry_target, how = resolver.resolve(m.group("path"))
                value = VERSION_KIND_WORDS.get(m.group("value").lower())
                if entry_target and value:
                    kinds.append({"entry_id": entry_target["entry_id"],
                                  "value": value, "evidence": [evidence],
                                  "resolution": how})
                elif not entry_target:
                    unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                       "text": line, "reason": "unresolved_target"})
                continue
            if re.search(r"\b(?:preprint|version|revision|supersed|alias)\b|版本|别名|修订",
                         line, re.I):
                unresolved.append({"source": rel, "locator": "L%d" % line_no,
                                   "text": line, "reason": "unparsed_note_line"})
    return {"relations": relations, "aliases": aliases, "unresolved": unresolved,
            "states": states, "kinds": kinds}


def build_documents(entries, extracts, limits, case_rows, root, admin_parsed,
                    case_alias_decls, declared_metadata):
    relpaths = [e["relpath"] for e in entries]
    case_index, unmatched_case_rows = metadata_from_case(case_rows, relpaths)
    root_metadata = load_root_metadata(root)
    docs = {}
    entries_by_doc = defaultdict(list)
    for entry in entries:
        if not entry.get("document_id"):
            continue
        if entry["scope"] != "library":
            continue
        if entry["status"] in ("empty", "too_large_skipped", "unreadable", "symlink_skipped",
                               "stat_failed"):
            continue
        entries_by_doc[entry["document_id"]].append(entry)

    meta_by_entry = defaultdict(list)
    for entry in sorted((e for e in entries if e.get("document_id")), key=lambda e: e["relpath"]):
        rel = entry["relpath"]
        for row in case_index.get(rel, []):
            for key, value in row["fields"].items():
                if key in ("path", "relpath", "file", "filename", "name"):
                    continue
                meta_by_entry[entry["entry_id"]].append({
                    "field": key, "value": value,
                    "evidence": {"source": "case.json", "locator": row["locator"],
                                 "quote": json.dumps({key: value}, ensure_ascii=False)[:240],
                                 "basis": "case_metadata"}})
        for row in root_metadata.get(rel, []):
            for key, value in row["fields"].items():
                meta_by_entry[entry["entry_id"]].append({
                    "field": key, "value": value,
                    "evidence": {"source": row["source"], "locator": row["locator"],
                                 "quote": json.dumps({key: value}, ensure_ascii=False)[:240],
                                 "basis": "sidecar_metadata"}})
        sidecar = parse_sidecar_metadata(entry, root, relpaths)
        if sidecar:
            for key, value in sidecar["fields"].items():
                meta_by_entry[entry["entry_id"]].append({
                    "field": key, "value": value,
                    "evidence": {"source": sidecar["source"], "locator": "#",
                                 "quote": json.dumps({key: value}, ensure_ascii=False)[:240],
                                 "basis": "sidecar_metadata"}})
        payload = extracts.get(entry["entry_id"])
        if payload and payload.get("canonical_text"):
            fields, loc = parse_front_matter(payload["canonical_text"])
            if fields:
                locators = fields.pop("_locators", {})
                fields.pop("_front_matter", None)
                for key, value in fields.items():
                    meta_by_entry[entry["entry_id"]].append({
                        "field": key, "value": value,
                        "evidence": {"source": rel,
                                     "locator": locators.get(key, loc or "L1"),
                                     "quote": ("%s: %s" % (key, value))[:240],
                                     "basis": "embedded_metadata"}})
        for state in admin_parsed["states"]:
            if state["entry_id"] == entry["entry_id"]:
                meta_by_entry[entry["entry_id"]].append({
                    "field": "version_state", "value": state["value"],
                    "evidence": state["evidence"][0]})
        for kind in admin_parsed["kinds"]:
            if kind["entry_id"] == entry["entry_id"]:
                meta_by_entry[entry["entry_id"]].append({
                    "field": "version_kind", "value": kind["value"],
                    "evidence": kind["evidence"][0]})

    for doc_id, doc_entries in sorted(entries_by_doc.items()):
        doc_entries.sort(key=lambda e: (len(e["relpath"]), e["relpath"]))
        canonical = doc_entries[0]
        payload = extracts.get(canonical["entry_id"], {})
        meta = {}
        for entry in doc_entries:
            for item in meta_by_entry.get(entry["entry_id"], []):
                merge_field(meta, item["field"], item["value"], item["evidence"])
        resolve_field_winner(meta)
        filename_hint = None
        for pattern, kind in FILENAME_VERSION_HINTS:
            if pattern.search(os.path.basename(canonical["relpath"])):
                filename_hint = kind
                break
        warnings = []
        if payload.get("truncated"):
            warnings.append("extraction truncated; anchors cover only the indexed prefix")
        if entry_id_for(canonical["relpath"]) != canonical["entry_id"]:
            warnings.append("entry id mismatch")
        doc = {
            "document_id": doc_id,
            "sha256": canonical["sha256"],
            "canonical_entry_id": canonical["entry_id"],
            "canonical_relpath": canonical["relpath"],
            "relpaths": [e["relpath"] for e in doc_entries],
            "entry_ids": [e["entry_id"] for e in doc_entries],
            "bytes": canonical["bytes"],
            "media_type": canonical["media_type"],
            "media_kind": canonical["media_kind"],
            "type_conflict": any(e.get("type_conflict") for e in doc_entries),
            "extraction_status": payload.get("status", "not_extracted"),
            "extraction_method": payload.get("method", "none"),
            "extraction_quality": ("ocr" if payload.get("method") == "ocr_tesseract"
                                   else "native" if payload.get("status") in
                                   ("extracted", "partial") else "unavailable"),
            "ocr_confidence": payload.get("ocr_confidence"),
            "encoding": payload.get("encoding"),
            "extraction_notes": payload.get("notes", []),
            "unit_count": len(payload.get("blocks", [])),
            "char_count": len(payload.get("canonical_text", "")),
            "metadata": meta,
            "filename_version_hint": filename_hint,
            "work_id": None,
            "work_key": None,
            "work_key_basis": None,
            "version_kind": None,
            "version_kind_basis": None,
            "version_state": "unknown",
            "version_basis": [],
            "aliases": [],
            "duplicate_entry_ids": [e["entry_id"] for e in doc_entries[1:]],
            "anchor_count": 0,
            "warnings": warnings,
            "page_unit": payload.get("page_unit"),
            "_canonical_text": payload.get("canonical_text", ""),
            "_blocks": payload.get("blocks", []),
        }
        docs[doc_id] = doc

    # ----- version kinds / states from metadata -----
    for doc_id, doc in docs.items():
        state_field = doc["metadata"].get("version_state")
        kind_field = doc["metadata"].get("version_kind") or doc["metadata"].get("document_type")
        if state_field and state_field.get("winner"):
            raw = str(state_field["winner"]).lower().strip()
            if raw in VERSION_STATE_WORDS:
                doc["version_state"] = VERSION_STATE_WORDS[raw]
                doc["version_basis"] = state_field["evidence"]
        if kind_field and kind_field.get("winner"):
            raw = str(kind_field["winner"]).lower().strip().replace(" ", "_")
            if raw in VERSION_KIND_WORDS:
                doc["version_kind"] = VERSION_KIND_WORDS[raw]
                doc["version_kind_basis"] = kind_field["evidence"]
        if not doc["version_kind"]:
            if doc["filename_version_hint"]:
                doc["version_kind"] = "unknown"
                doc["warnings"].append(
                    "filename suggests '%s' but no authoritative version field; "
                    "not asserted" % doc["filename_version_hint"])
            else:
                doc["version_kind"] = "unknown"

    # ----- work families -----
    resolver = Resolver(entries, docs)
    parent = {doc_id: doc_id for doc_id in docs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    edge_records = []
    seen_edges = set()
    for rel in admin_parsed["relations"]:
        a = _doc_for_entry(docs, rel["from_entry_id"])
        b = _doc_for_entry(docs, rel["to_entry_id"])
        if not a or not b or a["document_id"] == b["document_id"]:
            continue
        key = (a["document_id"], b["document_id"], rel["relation"])
        if key in seen_edges:
            continue
        seen_edges.add(key)
        edge_records.append({
            "from_document": a["document_id"], "to_document": b["document_id"],
            "relation": rel["relation"], "basis": rel["basis"],
            "evidence": rel["evidence"],
        })
        union(a["document_id"], b["document_id"])
        if rel["relation"] == "supersedes":
            a["version_state"] = "current" if a["version_state"] == "unknown" else a["version_state"]
            b["version_state"] = "superseded" if b["version_state"] == "unknown" else b["version_state"]
            a["version_basis"] = a["version_basis"] + rel["evidence"]
            b["version_basis"] = b["version_basis"] + rel["evidence"]
        elif rel["relation"] == "superseded_by":
            a["version_state"] = "superseded"
        elif rel["relation"] == "current_version_of":
            a["version_state"] = ("current" if a["version_state"] == "unknown"
                                  else a["version_state"])
            b["version_state"] = ("historical" if b["version_state"] == "unknown"
                                  else b["version_state"])
            a["version_basis"] = a["version_basis"] + rel["evidence"]
            b["version_basis"] = b["version_basis"] + rel["evidence"]
        elif rel["relation"] == "earlier_version_of":
            b["version_state"] = ("current" if b["version_state"] == "unknown"
                                  else b["version_state"])
            a["version_state"] = ("historical" if a["version_state"] == "unknown"
                                  else a["version_state"])
            a["version_basis"] = a["version_basis"] + rel["evidence"]
    for doc_id, doc in docs.items():
        for field, relation in (("supersedes", "supersedes"),
                                ("superseded_by", "superseded_by"),
                                ("is_version_of", "earlier_version_of")):
            record = doc["metadata"].get(field)
            if not record or not record.get("winner"):
                continue
            targets = record["winner"] if isinstance(record["winner"], list) else [record["winner"]]
            for target in targets:
                other_entry, how = resolver.resolve(str(target))
                if not other_entry:
                    continue
                other = _doc_for_entry(docs, other_entry["entry_id"])
                if not other or other["document_id"] == doc_id:
                    continue
                key = (doc_id, other["document_id"], relation)
                if key in seen_edges:
                    continue
                seen_edges.add(key)
                edge_records.append({
                    "from_document": doc_id, "to_document": other["document_id"],
                    "relation": relation, "basis": "metadata",
                    "evidence": record["evidence"],
                })
                union(doc_id, other["document_id"])
                if relation == "supersedes":
                    doc["version_state"] = "current"
                    other["version_state"] = "superseded"
                elif relation == "superseded_by":
                    doc["version_state"] = "superseded"
                elif relation == "earlier_version_of":
                    doc["version_state"] = "historical"
                    other["version_state"] = "current"

    # Same explicit work identifier groups documents but does not establish order.
    identifier_groups = defaultdict(list)
    for doc_id, doc in docs.items():
        for field in ("work_id", "doi", "arxiv"):
            record = doc["metadata"].get(field)
            value = record.get("winner") if record else None
            if not value:
                continue
            key = normalize_key(str(value))
            if field == "arxiv":
                key = re.sub(r"v\d+$", "", key)
            if key:
                identifier_groups[(field, key)].append(doc_id)
    for (field, key), members in sorted(identifier_groups.items()):
        members = sorted(set(members))
        if len(members) < 2:
            continue
        first = members[0]
        for other in members[1:]:
            union(first, other)
            edge_key = (first, other, "same_work_identifier")
            if edge_key not in seen_edges:
                seen_edges.add(edge_key)
                edge_records.append({
                    "from_document": first, "to_document": other,
                    "relation": "same_work_identifier", "basis": "metadata:%s" % field,
                    "evidence": [{"source": "document_metadata", "locator": field,
                                  "quote": str(key)[:120], "basis": "embedded_metadata"}],
                })

    groups = defaultdict(list)
    for doc_id in docs:
        groups[find(doc_id)].append(doc_id)

    def supersedes_cycles(members):
        member_set = set(members)
        graph = defaultdict(list)
        for edge in edge_records:
            if edge["relation"] == "supersedes" and \
                    edge["from_document"] in member_set and \
                    edge["to_document"] in member_set:
                graph[edge["from_document"]].append(edge["to_document"])
        cycles, active, done, stack = [], set(), set(), []

        def visit(node):
            if node in active:
                start = stack.index(node)
                cycles.append(stack[start:] + [node])
                return
            if node in done:
                return
            active.add(node); stack.append(node)
            for nxt in sorted(graph.get(node, [])):
                visit(nxt)
            stack.pop(); active.remove(node); done.add(node)

        for node in sorted(member_set):
            visit(node)
        unique = {}
        for cycle in cycles:
            key = tuple(sorted(set(cycle)))
            unique[key] = cycle
        return [unique[k] for k in sorted(unique)]
    work_id_by_doc = {}
    families = []
    for root_id, members in sorted(groups.items()):
        members.sort()
        explicit_keys = {}
        for doc_id in members:
            doc = docs[doc_id]
            for field in ("work_id", "doi", "arxiv"):
                record = doc["metadata"].get(field)
                if record and record.get("winner"):
                    explicit_keys.setdefault(field, set()).add(
                        normalize_key(str(record["winner"])))
        if len({k for v in explicit_keys.values() for k in v}) == 1 and explicit_keys:
            work_key = sorted(explicit_keys)[0] + ":" + sorted(
                {k for v in explicit_keys.values() for k in v})[0]
            basis = "organizer_or_embedded_metadata:" + sorted(explicit_keys)[0]
        elif any(len(e["evidence"]) for e in edge_records
                 if e["from_document"] in members and e["to_document"] in members):
            work_key = "family:" + min(members)
            basis = "declared_relations_or_identifiers"
        else:
            work_key = "solo:" + members[0]
            basis = "no_relation_evidence"
        work_id = short_id("work_", work_key, 10)
        for doc_id in members:
            docs[doc_id]["work_id"] = work_id
            docs[doc_id]["work_key"] = work_key
            docs[doc_id]["work_key_basis"] = basis
            work_id_by_doc[doc_id] = work_id
        current = [d for d in members if docs[d]["version_state"] == "current"]
        superseded = [d for d in members if docs[d]["version_state"] in ("superseded", "historical")]
        unknown = [d for d in members if docs[d]["version_state"] == "unknown"]
        ordering_relations = {"supersedes", "superseded_by", "current_version_of",
                              "earlier_version_of"}
        family_basis = sorted({e["basis"] for e in edge_records
                               if e["from_document"] in members and
                               e["to_document"] in members and
                               e["relation"] in ordering_relations})
        cycles = supersedes_cycles(members)
        if cycles or len(current) > 1:
            precedence = "ambiguous"
        elif not family_basis:
            precedence = "unknown"
        elif not current:
            precedence = "inferred_from_relations"
        elif all(docs[d]["version_basis"] for d in current):
            precedence = "explicit"
        else:
            precedence = "inferred_from_relations"
        family = {
            "work_id": work_id,
            "work_key": work_key,
            "work_key_basis": basis,
            "document_ids": members,
            "relpaths": [docs[d]["canonical_relpath"] for d in members],
            "current_documents": current,
            "superseded_documents": superseded,
            "unknown_documents": unknown,
            "precedence": precedence,
            "precedence_basis": family_basis or ["no_version_relation_evidence"],
            "ordering_confidence": ("high" if precedence == "explicit" else
                                    "medium" if precedence in ("inferred_from_relations",)
                                    else "low"),
            "supersedes_cycles": cycles,
            "warnings": [],
        }
        if cycles:
            family["warnings"].append(
                "supersedes relation cycle detected; current/latest is ambiguous")
        if len(members) > 1 and precedence == "unknown":
            family["warnings"].append(
                "multiple documents share a family key but no explicit ordering evidence; "
                "current/latest is not asserted")
        if len(current) > 1:
            family["warnings"].append(
                "multiple current candidates; current state is ambiguous")
        families.append(family)
    families.sort(key=lambda f: f["work_id"])

    # ----- aliases -----
    alias_rows = []
    for decl in case_alias_decls:
        targets = []
        break_status = "resolved"
        for token in decl["targets"]:
            resolved, how = resolver.resolve(token)
            if resolved:
                targets.append({"entry_id": resolved["entry_id"],
                                "document_id": resolved["document_id"],
                                "relpath": resolved["relpath"],
                                "resolution": how})
            else:
                break_status = "broken_alias"
        alias_rows.append({
            "alias": decl["alias"],
            "normalized": normalize_key(decl["alias"]),
            "targets": targets,
            "status": "ambiguous_alias" if len(targets) > 1 else break_status,
            "source": decl.get("source_kind", "case_json"),
            "evidence": [{"source": decl["source"], "locator": decl["locator"],
                          "quote": decl["quote"],
                          "basis": ("sidecar_metadata"
                                    if decl.get("source_kind") == "alias_registry"
                                    else "case_metadata")}],
        })
    for parsed in admin_parsed["aliases"]:
        targets = []
        if parsed["target_entry_id"]:
            entry = next((e for e in entries if e["entry_id"] == parsed["target_entry_id"]), None)
            if entry:
                targets.append({"entry_id": entry["entry_id"],
                                "document_id": entry["document_id"],
                                "relpath": entry["relpath"],
                                "resolution": parsed["resolution"]})
        alias_rows.append({
            "alias": parsed["alias"],
            "normalized": normalize_key(parsed["alias"]),
            "targets": targets,
            "status": "resolved" if targets else "broken_alias",
            "source": "administrative_note",
            "evidence": parsed["evidence"],
        })
    for doc_id, doc in docs.items():
        record = doc["metadata"].get("aliases")
        if not record:
            continue
        values = record["winner"] if isinstance(record["winner"], list) else [record["winner"]]
        for value in values:
            if not value:
                continue
            alias_rows.append({
                "alias": str(value),
                "normalized": normalize_key(str(value)),
                "targets": [{"entry_id": doc["canonical_entry_id"],
                             "document_id": doc_id,
                             "relpath": doc["canonical_relpath"],
                             "resolution": "embedded_metadata"}],
                "status": "resolved",
                "source": "embedded_metadata",
                "evidence": record["evidence"],
            })
    deduped = {}
    for row in alias_rows:
        key = (row["normalized"], tuple(sorted(t["entry_id"] for t in row["targets"])),
               row["status"])
        deduped.setdefault(key, row)
    alias_rows = sorted(deduped.values(), key=lambda r: (r["alias"], r["status"]))
    for doc in docs.values():
        doc["aliases"] = [a["alias"] for a in alias_rows
                          if any(t["document_id"] == doc["document_id"] for t in a["targets"])]

    family_by_work = {f["work_id"]: f for f in families}
    coverage_extra = {"unmatched_case_metadata_rows": unmatched_case_rows}
    return docs, families, edge_records, alias_rows, family_by_work, resolver, coverage_extra


def _doc_for_entry(docs, entry_id):
    for doc in docs.values():
        if entry_id in doc["entry_ids"] or entry_id == doc["canonical_entry_id"]:
            return doc
    return None


# ---------------------------------------------------------------------------
# Conflict candidates
# ---------------------------------------------------------------------------

def conflict_candidates(anchors, docs, limits):
    doc_tokens = defaultdict(set)
    for anchor in anchors:
        doc_tokens[anchor["document_id"]].update(
            tokenize(anchor["excerpt"]) | tokenize(anchor["unit"]))
    n_docs = max(1, len(doc_tokens))
    df = Counter()
    for tokens in doc_tokens.values():
        for token in tokens:
            df[token] += 1
    max_df = max(2, int(0.35 * n_docs))
    inverted = defaultdict(list)
    for anchor in anchors:
        for token in tokenize(anchor["excerpt"]):
            if df[token] <= max_df and (len(token) >= 4 or re.search(r"[\u4e00-\u9fff]", token)):
                inverted[token].append(anchor)
    pair_tokens = defaultdict(set)
    examined = 0
    dense_skipped = 0
    for token, bucket in sorted(inverted.items()):
        if len(bucket) < 2:
            continue
        if len(bucket) > 40:
            dense_skipped += 1
            continue
        for i in range(len(bucket)):
            for j in range(i + 1, len(bucket)):
                a, b = bucket[i], bucket[j]
                if a["document_id"] == b["document_id"]:
                    continue
                examined += 1
                if examined > limits["max_conflict_pairs_examined"]:
                    break
                key = tuple(sorted((a["anchor_id"], b["anchor_id"])))
                pair_tokens[key].add(token)
            if examined > limits["max_conflict_pairs_examined"]:
                break
        if examined > limits["max_conflict_pairs_examined"]:
            break
    by_id = {a["anchor_id"]: a for a in anchors}
    scored = []
    for key, shared in pair_tokens.items():
        if len(shared) < 3:
            continue
        a, b = by_id[key[0]], by_id[key[1]]
        reasons, numeric_pairs = [], []
        if polarity(a["excerpt"]) != polarity(b["excerpt"]):
            reasons.append("polarity_mismatch")
        numeric_pairs = numbers_conflict(a["excerpt"], b["excerpt"], require_unit=True)
        if numeric_pairs:
            reasons.append("numeric_mismatch")
        if not reasons:
            continue
        weight = sum(math_log(n_docs, df[t]) for t in shared)
        same_work = a["document_id"] != b["document_id"] and a["work_id"] and \
            a["work_id"] == b["work_id"]
        scored.append((round(weight, 4), reasons, numeric_pairs, shared, a, b, same_work))
    scored.sort(key=lambda row: (-row[0], row[4]["anchor_id"], row[5]["anchor_id"]))
    per_pair = {}
    deduped = []
    for row in scored:
        pair_key = tuple(sorted((row[4]["document_id"], row[5]["document_id"])))
        if per_pair.get(pair_key, 0) >= 3:
            continue
        per_pair[pair_key] = per_pair.get(pair_key, 0) + 1
        deduped.append(row)
    candidates = []
    for idx, (weight, reasons, numeric_pairs, shared, a, b, same_work) in enumerate(
            deduped[:limits["max_conflict_candidates"]]):
        candidates.append({
            "candidate_id": short_id("cc_", a["anchor_id"] + "|" + b["anchor_id"], 10),
            "a_anchor": a["anchor_id"],
            "b_anchor": b["anchor_id"],
            "a_relpath": a["relpath"],
            "b_relpath": b["relpath"],
            "a_document_id": a["document_id"],
            "b_document_id": b["document_id"],
            "a_work_id": a["work_id"],
            "b_work_id": b["work_id"],
            "same_work_family": bool(same_work),
            "same_document_bytes": a["document_id"] == b["document_id"],
            "reasons": reasons,
            "numeric_pairs": numeric_pairs,
            "shared_terms": sorted(shared)[:12],
            "score": weight,
            "a_state": a["version_state"],
            "b_state": b["version_state"],
            "status": "open",
            "note": "candidate only; a human/Agent decision is required, never auto-resolved",
        })
    return {
        "schema": "rlqa-conflict-candidates-1",
        "policy_version": POLICY_VERSION,
        "candidates": candidates,
        "method": {
            "candidate_basis": "distinctive shared terms (>=3) plus polarity or numeric mismatch",
            "thresholds": {"min_shared_terms": 3, "max_df_ratio": 0.35,
                           "max_bucket": 40, "max_per_document_pair": 3,
                           "numeric_unit_required": True,
                           "max_pairs_examined": limits["max_conflict_pairs_examined"]},
            "pairs_examined": examined,
            "dense_buckets_skipped": dense_skipped,
            "false_positive_policy": "candidates are review prompts; not conflict claims",
        },
        "counts": {"candidates": len(candidates), "considered_pairs": len(pair_tokens),
                   "deduped_by_document_pair": len(scored) - len(deduped)},
    }


def math_log(n_docs, df_value):
    import math
    return math.log(1 + n_docs / max(1, df_value))


# ---------------------------------------------------------------------------
# Main index build
# ---------------------------------------------------------------------------

def case_admin_paths(input_root, case_path, task_path):
    paths = [case_path, task_path]
    for name in ("resources.yaml",):
        candidate = os.path.join(input_root, "environment", name)
        if os.path.isfile(candidate):
            paths.append(candidate)
    return [p for p in paths if p]


def build_index(case, case_path, task_path, input_root, library_root, work_dir,
                limits=None, ocr_enabled=False, discovery=None, overrides=None):
    limits = dict(limits or DEFAULT_LIMITS)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.join(work_dir, "extracts"), exist_ok=True)
    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    case_rows = extract_declared_metadata(case)
    case_alias_decls = extract_alias_declarations(case)
    admin_paths = case_admin_paths(input_root, case_path, task_path)
    entries, walk_record = inventory_files(library_root, admin_paths, limits)
    case_alias_decls = case_alias_decls + load_alias_files(entries, library_root)

    tool_versions = {
        "pdftotext": tool_version("pdftotext", ("-v",)),
        "pdfinfo": tool_version("pdfinfo", ("-v",)),
        "tesseract": tool_version("tesseract", ("--version",)),
        "pdftoppm": tool_version("pdftoppm", ("-v",)),
        "python": {"name": "python", "available": True,
                   "version": "Python " + __import__("platform").python_version(),
                   "path": __import__("sys").executable},
    }

    extracts, extract_paths = {}, {}
    for entry in entries:
        if entry["scope"] == "case_administration":
            entry["extraction_status"] = "excluded_case_administration"
            entry["extraction_method"] = "not_extracted_by_policy"
            entry["notes"].append("case/task administration file; not used as library evidence")
            continue
        if entry["status"] in ("unreadable", "symlink_skipped", "empty",
                               "too_large_skipped", "stat_failed"):
            entry["extraction_status"] = (entry["status"] if entry["status"] in
                                          EXTRACTION_STATUSES else "unreadable")
            entry["extraction_method"] = "none"
            continue
        path = os.path.join(library_root, entry["relpath"])
        payload = extract_document(entry, path, limits, ocr_enabled,
                                   work_dir=work_dir)
        payload["entry_id"] = entry["entry_id"]
        payload["document_id"] = entry["document_id"]
        payload["relpath"] = entry["relpath"]
        payload["sha256"] = entry["sha256"]
        payload["media_type"] = entry["media_type"]
        payload["ocr_confidence"] = payload.get("ocr_confidence")
        extracts[entry["entry_id"]] = payload
        entry["extraction_status"] = payload["status"]
        entry["extraction_method"] = payload["method"]
        for note in payload["notes"]:
            if note not in entry["notes"]:
                entry["notes"].append(note)
        write_json(os.path.join(work_dir, "extracts", entry["entry_id"] + ".json"), payload)
        extract_paths[entry["entry_id"]] = os.path.join(
            work_dir, "extracts", entry["entry_id"] + ".json")

    # overrides (Agent-declared corrections with mandatory evidence)
    override_report = {"applied": [], "rejected": []}
    if overrides:
        override_report = apply_overrides(overrides, entries, extracts, library_root,
                                           work_dir)

    docs, families, edges, alias_rows, family_by_work, resolver, coverage_extra = \
        build_documents(
            entries, extracts, limits, case_rows, library_root,
            {"relations": [], "aliases": [], "unresolved": [], "states": [], "kinds": []},
            case_alias_decls, case_rows)
    # Rebuild metadata with admin-note parsing now that documents exist
    admin_parsed_probe = parse_admin_notes(entries, docs, extracts, resolver)
    if admin_parsed_probe["relations"] or admin_parsed_probe["aliases"] or \
            admin_parsed_probe["states"] or admin_parsed_probe["kinds"]:
        docs, families, edges, alias_rows, family_by_work, resolver, coverage_extra = \
            build_documents(
                entries, extracts, limits, case_rows, library_root,
                admin_parsed_probe, case_alias_decls, case_rows)
        admin_parsed = admin_parsed_probe
    else:
        admin_parsed = admin_parsed_probe

    # apply override relations/aliases
    if override_report["applied"]:
        docs, families, edges, alias_rows, family_by_work, resolver = apply_override_graph(
            override_report, docs, families, edges, alias_rows, entries)

    anchors = build_anchors(list(docs.values()), limits)
    duplicates = detect_duplicates(entries, extracts)
    conflicts = conflict_candidates(anchors, docs, limits)

    doc_rows = []
    for doc_id in sorted(docs):
        doc = docs[doc_id]
        row = {k: v for k, v in doc.items() if not k.startswith("_")}
        doc_rows.append(row)

    coverage = build_coverage(entries, docs, extracts, duplicates, alias_rows,
                              families, limits, walk_record, tool_versions,
                              library_root, coverage_extra)
    fingerprint_payload = {
        "policy_version": POLICY_VERSION,
        "files": [{k: e.get(k) for k in ("relpath", "sha256", "bytes", "mode",
                                         "scope", "status")} for e in entries],
        "case_sha256": sha256_file(case_path) if case_path and os.path.isfile(case_path) else None,
        "task_sha256": sha256_file(task_path) if task_path and os.path.isfile(task_path) else None,
    }
    input_fingerprint = "if_" + sha256_text(canonical_json(fingerprint_payload))[:24]
    index_meta = {
        "schema": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "skill_version": SKILL_VERSION,
        "case_id": case_id,
        "input_root": os.path.abspath(input_root),
        "case_path": os.path.abspath(case_path) if case_path else None,
        "task_path": os.path.abspath(task_path) if task_path else None,
        "library_root": os.path.abspath(library_root),
        "library_discovery": discovery,
        "limits": limits,
        "ocr_enabled": bool(ocr_enabled),
        "tool_versions": tool_versions,
        "input_fingerprint": input_fingerprint,
        "contract": {
            "present": find_output_contract(case)[0] is not None,
            "locator": find_output_contract(case)[1],
            "top_level_keys": sorted((find_output_contract(case)[0] or {}).keys())
            if isinstance(find_output_contract(case)[0], dict) else [],
        },
        "questions": extract_questions(case),
        "rubric_keys": sorted(case_rubric_blocks(case).keys()),
        "case_metadata_rows": len(case_rows),
        "declared_aliases": len(case_alias_decls),
        "override_report": override_report,
    }
    core_fingerprint = compute_core_fingerprint(entries, doc_rows, anchors, duplicates,
                                                alias_rows, families, conflicts)
    index_meta["core_fingerprint"] = core_fingerprint

    artifacts = {
        "index_meta": index_meta,
        "inventory": {
            "schema": SCHEMA_VERSION + "-inventory",
            "policy_version": POLICY_VERSION,
            "library_root": os.path.abspath(library_root),
            "discovery": discovery,
            "walk": walk_record,
            "counts": count_entries(entries),
            "entries": entries,
        },
        "documents": {
            "schema": SCHEMA_VERSION + "-documents",
            "policy_version": POLICY_VERSION,
            "counts": {
                "documents": len(doc_rows),
                "with_anchors": sum(1 for d in doc_rows if d["anchor_count"] > 0),
                "duplicate_copies": sum(len(d["entry_ids"]) - 1 for d in doc_rows),
                "multi_version_families": sum(1 for f in families if len(f["document_ids"]) > 1),
            },
            "documents": doc_rows,
        },
        "anchors": anchors,
        "duplicates": duplicates,
        "aliases": {
            "schema": "rlqa-aliases-1",
            "policy_version": POLICY_VERSION,
            "aliases": alias_rows,
            "unresolved_admin_notes": admin_parsed["unresolved"],
            "counts": {
                "aliases": len(alias_rows),
                "resolved": sum(1 for a in alias_rows if a["status"] == "resolved"),
                "broken": sum(1 for a in alias_rows if a["status"] == "broken_alias"),
                "ambiguous": sum(1 for a in alias_rows if a["status"] == "ambiguous_alias"),
            },
        },
        "version_graph": {
            "schema": "rlqa-version-graph-1",
            "policy_version": POLICY_VERSION,
            "families": families,
            "edges": edges,
            "unresolved_notes": admin_parsed["unresolved"],
            "counts": {"families": len(families),
                       "multi_document_families": sum(1 for f in families
                                                      if len(f["document_ids"]) > 1),
                       "edges": len(edges),
                       "unknown_precedence": sum(1 for f in families
                                                 if len(f["document_ids"]) > 1
                                                 and f["precedence"] == "unknown"),
                       "ambiguous_precedence": sum(1 for f in families
                                                   if len(f["document_ids"]) > 1
                                                   and f["precedence"] == "ambiguous"),
                       "relation_cycles": sum(len(f.get("supersedes_cycles", []))
                                              for f in families)},
        },
        "conflict_candidates": conflicts,
        "coverage": coverage,
        "override_report": override_report,
        "core_fingerprint": core_fingerprint,
    }
    return artifacts, docs, extracts


def count_entries(entries):
    counts = Counter()
    for entry in entries:
        counts["files"] += 1
        counts["scope:" + entry["scope"]] += 1
        counts["status:" + entry["status"]] += 1
        counts["extraction:" + str(entry.get("extraction_status"))] += 1
        counts["media:" + str(entry.get("media_kind"))] += 1
        if entry.get("type_conflict"):
            counts["type_conflict"] += 1
    for key in sorted(counts):
        counts[key] = counts[key]
    return {k: counts[k] for k in sorted(counts)}


def build_coverage(entries, docs, extracts, duplicates, alias_rows, families,
                   limits, walk_record, tool_versions, library_root, coverage_extra):
    unreadable = [e["relpath"] for e in entries if e["status"] == "unreadable"]
    scan_only = [d["canonical_relpath"] for d in docs.values()
                 if d["extraction_status"] in ("scan_or_ocr_required", "pdf_encrypted")]
    unparsed = [d["canonical_relpath"] for d in docs.values()
                if d["extraction_status"] in ("unparsed_format", "unparsed_tool_missing",
                                              "unsupported_media")]
    empty = [d["canonical_relpath"] for d in docs.values()
             if d["extraction_status"] == "empty"]
    truncated = [d["canonical_relpath"] for d in docs.values()
                 if "truncated" in " ".join(d.get("extraction_notes", []))]
    broken_aliases = [a["alias"] for a in alias_rows if a["status"] == "broken_alias"]
    ambiguous_aliases = [a["alias"] for a in alias_rows if a["status"] == "ambiguous_alias"]
    ambiguous_versions = [f["work_id"] for f in families
                          if len(f["document_ids"]) > 1 and f["precedence"] == "ambiguous"]
    unknown_versions = [f["work_id"] for f in families
                        if len(f["document_ids"]) > 1 and f["precedence"] == "unknown"]
    admin_excluded = [e["relpath"] for e in entries
                      if e["scope"] == "case_administration"]
    return {
        "schema": "rlqa-coverage-1",
        "policy_version": POLICY_VERSION,
        "scope": {
            "library_root": os.path.abspath(library_root),
            "unmatched_case_metadata_rows": coverage_extra.get(
                "unmatched_case_metadata_rows", []),
            "files_discovered": len(entries),
            "files_in_library_scope": sum(1 for e in entries if e["scope"] == "library"),
            "case_administration_excluded": admin_excluded,
            "depth_truncated": walk_record.get("depth_truncated", False),
            "skipped_directories": walk_record.get("skipped_directories", []),
        },
        "extraction": {
            "documents": len(docs),
            "anchors": sum(d["anchor_count"] for d in docs.values()),
            "extracted": sum(1 for d in docs.values()
                             if d["extraction_status"] in ("extracted", "partial", "ocr_extracted")),
            "partial": sum(1 for d in docs.values() if d["extraction_status"] == "partial"),
            "ocr_extracted": sum(1 for d in docs.values()
                                 if d["extraction_status"] == "ocr_extracted"),
            "empty": empty,
            "scan_or_ocr_required": scan_only,
            "unparsed": unparsed,
            "truncated": sorted(set(truncated)),
        },
        "access": {
            "unreadable": unreadable,
            "readable_documents": sum(1 for d in docs.values()
                                      if d["extraction_status"] != "unreadable"),
            "permissions": [{"relpath": e["relpath"], "mode": e["mode"],
                             "readable": e["readable"], "writable": e["writable"]}
                            for e in entries if e["scope"] == "library"],
        },
        "duplicates": duplicates["counts"],
        "aliases": {"broken": broken_aliases, "ambiguous": ambiguous_aliases},
        "versions": {
            "families": len(families),
            "ambiguous_precedence": ambiguous_versions,
            "unknown_precedence": unknown_versions,
        },
        "limits_hit": {
            "max_files": limits["max_files"],
            "max_file_bytes": limits["max_file_bytes"],
            "max_text_chars": limits["max_text_chars"],
            "max_chunks_per_doc": limits["max_chunks_per_doc"],
        },
        "tool_versions": tool_versions,
        "empty_library": len(docs) == 0,
        "notes": component_notes(unreadable, scan_only, unparsed, empty,
                                 broken_aliases, ambiguous_versions, unknown_versions),
    }


def component_notes(unreadable, scan_only, unparsed, empty, broken_aliases,
                    ambiguous_versions, unknown_versions):
    notes = []
    if not unreadable and not scan_only and not unparsed and not empty:
        notes.append("all discovered library documents had extractable text")
    if unreadable:
        notes.append("%d path(s) unreadable; ask the organizer to restore read access"
                     % len(unreadable))
    if scan_only:
        notes.append("%d scan/encrypted document(s) require OCR or decryption"
                     % len(scan_only))
    if unparsed:
        notes.append("%d document(s) have no supported parser; convert or attach a text layer"
                     % len(unparsed))
    if empty:
        notes.append("%d empty document(s); no claims can be anchored there" % len(empty))
    if broken_aliases:
        notes.append("%d broken alias target(s); alias is reported, not repaired"
                     % len(broken_aliases))
    if ambiguous_versions:
        notes.append("%d version family/families have multiple current candidates"
                     % len(ambiguous_versions))
    if unknown_versions:
        notes.append("%d version family/families have no explicit ordering evidence"
                     % len(unknown_versions))
    return notes


def compute_core_fingerprint(entries, doc_rows, anchors, duplicates, alias_rows,
                             families, conflicts):
    payload = {
        "entries": [{k: e.get(k) for k in ("relpath", "sha256", "scope", "status",
                                           "media_kind", "mode", "readable",
                                           "type_conflict")} for e in entries],
        "docs": [{"document_id": d.get("document_id"),
                  "relpaths": d.get("relpaths"),
                  "extraction_status": d.get("extraction_status"),
                  "work_id": d.get("work_id"),
                  "version_kind": d.get("version_kind"),
                  "version_state": d.get("version_state"),
                  "media_kind": d.get("media_kind"),
                  "metadata_keys": sorted(d.get("metadata", {}).keys())}
                 for d in doc_rows],
        "anchors": [{k: a.get(k) for k in ("anchor_id", "relpath", "page", "block_index",
                                           "chunk_index", "excerpt_sha256")}
                    for a in anchors],
        "duplicates": {"exact": [{k: g.get(k) for k in ("sha256", "document_id",
                                                        "canonical_relpath")}
                                 for g in duplicates["exact"]],
                       "probable": [{k: p.get(k) for k in ("a_relpath", "b_relpath",
                                                           "similarity")}
                                    for p in duplicates["probable"]]},
        "aliases": [{k: a.get(k) for k in ("alias", "status", "source")}
                    for a in alias_rows],
        "families": [{k: f.get(k) for k in ("work_id", "document_ids", "precedence")}
                     for f in families],
        "conflicts": [{k: c.get(k) for k in ("candidate_id", "a_anchor", "b_anchor",
                                             "reasons", "score")}
                      for c in conflicts["candidates"]],
    }
    return "cf_" + sha256_text(canonical_json(payload))[:24]


# ---------------------------------------------------------------------------
# Agent overrides
# ---------------------------------------------------------------------------

def apply_overrides(overrides, entries, extracts, root, work_dir):
    """Apply Agent-declared metadata with mandatory evidence; reject unsupported."""
    report = {"applied": [], "rejected": [], "schema": overrides.get("schema")
              if isinstance(overrides, dict) else None}
    if not isinstance(overrides, dict):
        report["rejected"].append({"reason": "overrides root is not an object"})
        return report
    by_entry = {e["entry_id"]: e for e in entries}
    by_rel = {e["relpath"]: e for e in entries}
    by_base = defaultdict(list)
    for entry in entries:
        by_base[os.path.basename(entry["relpath"])].append(entry)

    def verified_evidence(evidence):
        if not isinstance(evidence, dict):
            return False, "evidence is not an object", evidence
        source = str(evidence.get("source") or "").lstrip("./")
        quote = str(evidence.get("quote") or "").strip()
        if not source or not quote:
            return False, "evidence quote/source missing", evidence
        entry = by_entry.get(source) or by_rel.get(source)
        if not entry and len(by_base.get(os.path.basename(source), [])) == 1:
            entry = by_base[os.path.basename(source)][0]
        if not entry:
            return False, "evidence source does not resolve to an indexed file", evidence
        text = extracts.get(entry["entry_id"], {}).get("canonical_text", "")
        norm_text = re.sub(r"\s+", " ", text).strip()
        norm_quote = re.sub(r"\s+", " ", quote).strip()
        if not norm_quote or norm_quote not in norm_text:
            return False, "evidence quote is not present in the resolved source", evidence
        checked = dict(evidence)
        checked.update({"source": entry["relpath"], "entry_id": entry["entry_id"],
                        "verified": True})
        return True, None, checked

    for idx, item in enumerate(overrides.get("documents", []) or []):
        entry_id = item.get("entry_id")
        entry = by_entry.get(entry_id)
        evidence = item.get("evidence") or {}
        if not entry:
            report["rejected"].append({"index": idx, "reason": "unknown entry_id",
                                       "entry_id": entry_id})
            continue
        evidence_ok, evidence_reason, evidence = verified_evidence(evidence)
        if not evidence_ok:
            report["rejected"].append({"index": idx, "reason": evidence_reason,
                                       "entry_id": entry_id})
            continue
        for field, value in (item.get("fields") or {}).items():
            report["applied"].append({
                "kind": "metadata", "entry_id": entry_id, "field": field,
                "value": value, "evidence": evidence})
    for idx, item in enumerate(overrides.get("relations", []) or []):
        a, b = item.get("from_entry_id"), item.get("to_entry_id")
        evidence = item.get("evidence") or {}
        evidence_ok, evidence_reason, evidence = verified_evidence(evidence)
        if a not in by_entry or b not in by_entry or not evidence_ok:
            report["rejected"].append({"index": idx,
                                       "reason": ("unresolved entry" if a not in by_entry or b not in by_entry
                                                  else evidence_reason),
                                       "relation": {"from_entry_id": a,
                                                    "to_entry_id": b,
                                                    "relation": item.get("relation")}})
            continue
        report["applied"].append({"kind": "relation", "from_entry_id": a,
                                  "to_entry_id": b,
                                  "relation": item.get("relation", "supersedes"),
                                  "evidence": evidence})
    for idx, item in enumerate(overrides.get("aliases", []) or []):
        target = item.get("target_entry_id")
        evidence_ok, evidence_reason, evidence = verified_evidence(item.get("evidence") or {})
        if target not in by_entry or not item.get("alias") or not evidence_ok:
            report["rejected"].append({"index": idx,
                                       "reason": ("unresolved alias" if target not in by_entry or not item.get("alias")
                                                  else evidence_reason),
                                       "alias": item.get("alias"),
                                       "target_entry_id": target})
            continue
        report["applied"].append({"kind": "alias", "alias": item["alias"],
                                  "target_entry_id": target,
                                  "evidence": evidence})
    return report


def apply_override_graph(report, docs, families, edges, alias_rows, entries):
    """Rebuild the visible graph pieces affected by accepted overrides."""
    by_entry = {e["entry_id"]: e for e in entries}
    docs_by_entry = {d["canonical_entry_id"]: d for d in docs.values()}
    for doc in docs.values():
        for entry_id in doc["entry_ids"]:
            docs_by_entry[entry_id] = doc
    for item in report["applied"]:
        if item["kind"] == "metadata":
            entry = by_entry[item["entry_id"]]
            doc = docs_by_entry.get(item["entry_id"])
            if not doc:
                continue
            field = item["field"]
            record = doc["metadata"].setdefault(field, {
                "value": item["value"], "state": "declared", "evidence": [],
                "alternatives": []})
            if record.get("value") != item["value"]:
                record["state"] = "conflicting"
                record.setdefault("alternatives", []).append(
                    {"value": item["value"], "evidence": [item["evidence"]]})
            record["evidence"].append(item["evidence"])
            resolve_field_winner(doc["metadata"])
            if field in ("version_kind", "document_type"):
                raw = str(item["value"]).lower().replace(" ", "_")
                if raw in VERSION_KIND_WORDS:
                    doc["version_kind"] = VERSION_KIND_WORDS[raw]
                    doc["version_kind_basis"] = [item["evidence"]]
            if field == "version_state":
                raw = str(item["value"]).lower()
                if raw in VERSION_STATE_WORDS:
                    doc["version_state"] = VERSION_STATE_WORDS[raw]
                    doc["version_basis"] = [item["evidence"]]
        elif item["kind"] == "relation":
            a = docs_by_entry.get(item["from_entry_id"])
            b = docs_by_entry.get(item["to_entry_id"])
            if not a or not b or a["document_id"] == b["document_id"]:
                continue
            edges.append({"from_document": a["document_id"],
                          "to_document": b["document_id"],
                          "relation": item["relation"], "basis": "agent_override",
                          "evidence": [item["evidence"]]})
            if item["relation"] == "supersedes":
                a["version_state"] = "current"
                b["version_state"] = "superseded"
            elif item["relation"] == "current_version_of":
                a["version_state"] = "current"
                b["version_state"] = "historical"
            elif item["relation"] == "earlier_version_of":
                a["version_state"] = "historical"
                b["version_state"] = "current"
            a["version_basis"] = a.get("version_basis", []) + [item["evidence"]]
            b["version_basis"] = b.get("version_basis", []) + [item["evidence"]]
        elif item["kind"] == "alias":
            entry = by_entry[item["target_entry_id"]]
            alias_rows.append({"alias": item["alias"],
                               "normalized": normalize_key(item["alias"]),
                               "targets": [{"entry_id": entry["entry_id"],
                                            "document_id": entry["document_id"],
                                            "relpath": entry["relpath"],
                                            "resolution": "agent_override"}],
                               "status": "resolved", "source": "agent_override",
                               "evidence": [item["evidence"]]})
    alias_rows.sort(key=lambda r: (r["alias"], r["status"]))

    # Rebuild connected work families so an accepted relation override can join
    # previously separate documents. Grouping is deterministic; only directional
    # relations establish precedence.
    parent = {doc_id: doc_id for doc_id in docs}

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for family in families:
        members = family.get("document_ids", [])
        for member in members[1:]:
            union(members[0], member)
    for edge in edges:
        if edge.get("from_document") in docs and edge.get("to_document") in docs:
            union(edge["from_document"], edge["to_document"])
    components = defaultdict(list)
    for doc_id in docs:
        components[find(doc_id)].append(doc_id)
    old_by_members = {tuple(sorted(f.get("document_ids", []))): f for f in families}
    ordering = {"supersedes", "superseded_by", "current_version_of",
                "earlier_version_of"}
    rebuilt = []
    for members in sorted((sorted(v) for v in components.values())):
        old = old_by_members.get(tuple(members))
        if old:
            family = dict(old)
        else:
            work_key = "override-family:" + "|".join(members)
            family = {"work_id": short_id("work_", work_key, 10),
                      "work_key": work_key,
                      "work_key_basis": "verified_agent_override_relation",
                      "document_ids": members,
                      "precedence_basis": [], "warnings": []}
        for doc_id in members:
            docs[doc_id]["work_id"] = family["work_id"]
            docs[doc_id]["work_key"] = family["work_key"]
            docs[doc_id]["work_key_basis"] = family["work_key_basis"]
        family["document_ids"] = members
        family["relpaths"] = [docs[d]["canonical_relpath"] for d in members]
        current = [d for d in members if docs[d].get("version_state") == "current"]
        historical = [d for d in members if docs[d].get("version_state") in
                      ("superseded", "historical")]
        unknown = [d for d in members if docs[d].get("version_state") == "unknown"]
        relevant = [e for e in edges if e.get("from_document") in members and
                    e.get("to_document") in members and e.get("relation") in ordering]
        graph = defaultdict(list)
        for edge in relevant:
            if edge["relation"] == "supersedes":
                graph[edge["from_document"]].append(edge["to_document"])
        cycles, active, done, stack = [], set(), set(), []

        def visit(node):
            if node in active:
                cycles.append(stack[stack.index(node):] + [node]); return
            if node in done:
                return
            active.add(node); stack.append(node)
            for nxt in sorted(graph.get(node, [])):
                visit(nxt)
            stack.pop(); active.remove(node); done.add(node)

        for node in members:
            visit(node)
        if cycles or len(current) > 1:
            precedence = "ambiguous"
        elif not relevant:
            precedence = "unknown"
        elif current:
            precedence = "explicit"
        else:
            precedence = "inferred_from_relations"
        warnings = [w for w in family.get("warnings", [])
                    if "multiple current" not in w and "cycle" not in w]
        if cycles:
            warnings.append("supersedes relation cycle detected; current/latest is ambiguous")
        if len(current) > 1:
            warnings.append("multiple current candidates; current state is ambiguous")
        if len(members) > 1 and precedence == "unknown":
            warnings.append("multiple documents grouped without ordering evidence")
        family.update({
            "current_documents": current,
            "superseded_documents": historical,
            "unknown_documents": unknown,
            "precedence": precedence,
            "precedence_basis": sorted({e.get("basis", "unknown") for e in relevant})
                                or ["no_version_relation_evidence"],
            "ordering_confidence": ("high" if precedence == "explicit" else
                                    "medium" if precedence == "inferred_from_relations"
                                    else "low"),
            "supersedes_cycles": cycles,
            "warnings": ordered_unique(warnings),
        })
        rebuilt.append(family)
    families = sorted(rebuilt, key=lambda f: f["work_id"])
    for doc in docs.values():
        doc["aliases"] = [a["alias"] for a in alias_rows
                          if any(t["document_id"] == doc["document_id"] for t in a["targets"])]
    return docs, families, edges, alias_rows, {f["work_id"]: f for f in families}, Resolver(entries, docs)
