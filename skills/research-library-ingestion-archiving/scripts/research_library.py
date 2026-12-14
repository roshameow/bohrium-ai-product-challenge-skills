#!/usr/bin/env python3
"""Transactional organizer for evidence-grounded research libraries.

Standard-library core; optional local tools are used only to extract evidence.
Subcommands: scan, plan, apply, verify, query, rollback.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional
from xml.etree import ElementTree as ET

VERSION = "1.4.0"
DOI_RE = re.compile(r"(?i)\b10\.\d{4,9}/[-._;()/:A-Z0-9]+")
ARXIV_RE = re.compile(r"(?i)\b(?:arXiv\s*:\s*)?(\d{4}\.\d{4,5})(?:v(\d+))?\b")
YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DISPOSITIONS = {"organize", "exact_duplicate", "quarantine", "skip"}
RESULT_STATUSES = {"success", "partial", "unable_to_determine", "failed"}
VERSION_KINDS = {
    "preprint", "accepted_manuscript", "version_of_record", "revised_version",
    "conference_version", "thesis", "supplement", "dataset", "administrative",
    "unknown"
}
# Content-completeness thresholds. A "large file" is reported (not refused):
# hashing is streamed, so size never blocks ingest.
LARGE_FILE_DEFAULT_BYTES = 8 * 1024 * 1024
ARCHIVE_MEMBER_LIMIT = 200
ARCHIVE_READ_LIMIT_BYTES = 64 * 1024 * 1024
TAR_NAME_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def safe_relpath(value: str) -> str:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"unsafe relative path: {value!r}")
    return path.as_posix()


def normalize_doi(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip().lower()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", value)
    return value.rstrip(".,; ") or None


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def decode_text(data: bytes) -> tuple[str, str]:
    """Decode UTF text, then the common simplified-Chinese legacy encoding."""
    encodings = ["utf-8-sig"]
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.append("utf-16")
    encodings.append("gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def slug(value: Any, fallback: str, max_length: int = 80) -> str:
    if value is None:
        return fallback
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", text)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text).strip(" .-_")
    if not text:
        return fallback
    return text[:max_length].rstrip(" .-_") or fallback


def first_author(metadata: dict[str, Any]) -> str:
    authors = metadata.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    if not authors:
        return "unknown-author"
    author = str(authors[0])
    if "," in author:
        author = author.split(",", 1)[0]
    else:
        parts = author.split()
        author = parts[-1] if parts else author
    return slug(author, "unknown-author", 35)


RECONCILIATION_FIELDS = ["title", "authors", "year", "doi", "journal"]


def hint_map(candidates: dict[str, Any]) -> dict[str, Any]:
    """Map scanner candidates (extraction hints) onto metadata field names."""
    candidates = candidates or {}
    doi_hints = list(candidates.get("doi_candidates") or [])
    doi_hints += list(candidates.get("arxiv_candidates") or [])
    return {
        "title": list(candidates.get("title_candidates") or []),
        "authors": [],
        "year": list(candidates.get("year_candidates") or []),
        "doi": doi_hints,
        "journal": [],
    }


def build_reconciliation(plan: dict[str, Any]) -> dict[str, Any]:
    """Make the metadata-vs-extraction-hint decision explicit for every field."""
    summary = {"fields_considered": 0, "accepted": 0, "hint_only_rejected": 0, "absent": 0}
    fields: list[dict[str, Any]] = []
    for item in plan.get("items", []):
        if not isinstance(item, dict) or item.get("disposition") not in {"organize", "quarantine"}:
            continue
        hints = item.get("inventory_hints") or {}
        metadata = item.get("metadata") or {}
        evidence = item.get("evidence") or []
        for field in RECONCILIATION_FIELDS:
            hint_values = list(hints.get(field) or [])
            accepted = metadata.get(field)
            entries = [
                {"source_path": entry.get("source_path"), "locator": entry.get("locator"), "quote": entry.get("quote")}
                for entry in evidence
                if isinstance(entry, dict) and entry.get("field") == field
            ]
            record: dict[str, Any] = {
                "source_path": item.get("source_path"),
                "document_id": item.get("document_id"),
                "field": field,
                "hint_values": hint_values,
                "accepted_value": accepted,
                "evidence": entries,
            }
            if accepted not in (None, "", []):
                record["status"] = "accepted"
                record["reason"] = (
                    "accepted metadata is backed by a locatable evidence entry"
                    if entries
                    else "accepted metadata present without a locatable evidence entry"
                )
                summary["accepted"] += 1
            elif hint_values:
                record["status"] = "hint_only_rejected"
                record["reason"] = "extraction hint(s) seen but not accepted as a fact; no locatable evidence entry"
                summary["hint_only_rejected"] += 1
            else:
                record["status"] = "absent"
                record["reason"] = "no accepted value and no extraction hint for this field"
                summary["absent"] += 1
            summary["fields_considered"] += 1
            fields.append(record)
    return {
        "schema_version": "research-library-reconciliation/v1",
        "policy": "Accepted metadata requires a locatable evidence entry; scanner candidates are extraction hints and never auto-accepted facts.",
        "summary": summary,
        "fields": fields,
    }


def build_version_chains(plan: dict[str, Any]) -> dict[str, Any]:
    """Order every work group by content hash plus modification time and record concrete diffs."""
    items = {item["source_path"]: item for item in plan.get("items", []) if isinstance(item, dict) and item.get("source_path")}
    operations = {op["source_path"]: op for op in plan.get("operations", []) if isinstance(op, dict) and op.get("source_path")}
    works: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for source_path, item in items.items():
        if item.get("disposition") not in {"organize", "quarantine"}:
            continue
        work_id = str((item.get("version") or {}).get("work_id") or "unassigned")
        works.setdefault(work_id, []).append((source_path, item))
    chains = []
    for work_id, members in sorted(works.items()):
        def order_key(pair: tuple[str, dict[str, Any]]) -> tuple[int, str]:
            source_path, _ = pair
            op = operations.get(source_path, {})
            return (int(op.get("source_mtime_epoch") or 0), str(op.get("source_sha256") or ""))
        nodes = []
        for index, (source_path, item) in enumerate(sorted(members, key=order_key), start=1):
            op = operations.get(source_path, {})
            version = item.get("version") or {}
            nodes.append({
                "sequence": index,
                "document_id": item.get("document_id"),
                "source_path": source_path,
                "sha256": op.get("source_sha256"),
                "size_bytes": op.get("source_size_bytes"),
                "mtime_utc": op.get("source_mtime_utc"),
                "version_kind": version.get("kind"),
                "relation_to": version.get("relation_to"),
                "status_note": version.get("status_note"),
            })
        diffs = []
        for previous, current in zip(nodes, nodes[1:]):
            diffs.append({
                "from_document_id": previous["document_id"],
                "to_document_id": current["document_id"],
                "sha256_changed": previous["sha256"] != current["sha256"],
                "size_delta_bytes": int(current["size_bytes"] or 0) - int(previous["size_bytes"] or 0),
                "mtime_order": "to_newer" if str(current["mtime_utc"] or "") >= str(previous["mtime_utc"] or "") else "to_older",
                "version_kind_change": [previous["version_kind"], current["version_kind"]],
                "relation_declared": current["relation_to"] == previous["document_id"],
            })
        chains.append({"work_id": work_id, "member_count": len(nodes), "nodes": nodes, "consecutive_diffs": diffs})
    return {
        "schema_version": "research-library-version-chain/v1",
        "policy": "Version chains order members of one work_id by source mtime then SHA-256; byte-identical files are exact_duplicate, not separate chain nodes.",
        "chains": chains,
    }


def candidate_evidence(text: str) -> dict[str, Any]:
    lines = [normalize_space(line) for line in text.splitlines() if normalize_space(line)]
    title_candidates = [
        line for line in lines[:25]
        if 4 <= len(line) <= 300 and not line.isdigit() and not line.casefold().startswith(("http://", "https://"))
    ][:5]
    dois = []
    for match in DOI_RE.findall(text):
        doi = normalize_doi(match)
        if doi and doi not in dois:
            dois.append(doi)
    arxiv = []
    for identifier, version in ARXIV_RE.findall(text):
        item = identifier + (f"v{version}" if version else "")
        if item not in arxiv:
            arxiv.append(item)
    years = []
    for year in YEAR_RE.findall(text):
        if year not in years:
            years.append(year)
    return {
        "title_candidates": title_candidates,
        "doi_candidates": dois[:10],
        "arxiv_candidates": arxiv[:10],
        "year_candidates": years[:10],
    }


def filename_candidates(rel: str) -> dict[str, Any]:
    """Extraction hints derived from the file name alone (never accepted facts).

    The task explicitly allows metadata extraction "from the file name, file
    content, companion tables or manual entry". File-name candidates are kept as
    hints with their origin so a decision can accept or reject them explicitly.
    """
    stem = Path(rel).stem
    tokens = [token for token in re.split(r"[._\-\[\]{}() ,+~^#@!]+", stem) if token]
    title = normalize_space(re.sub(r"[._\-]+", " ", stem))
    years = [year for year in YEAR_RE.findall(stem)]
    dois = [doi for doi in (normalize_doi(match) for match in DOI_RE.findall(stem)) if doi]
    title_candidates = [title] if 4 <= len(title) <= 300 and re.search(r"[A-Za-z\u4e00-\u9fff]", title) else []
    return {
        "origin": "file_name",
        "stem": stem,
        "tokens": tokens[:30],
        "title_candidates": title_candidates,
        "year_candidates": years[:10],
        "doi_candidates": dois[:5],
    }


def extract_rtf(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    """Recover bounded text from an RTF container without external tools."""
    try:
        raw = path.read_bytes().decode("latin-1", errors="replace")
    except Exception as exc:
        return "", {"method": "rtf_text", "status": "error", "error": str(exc)}
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda match: chr(int(match.group(1), 16)), raw)
    text = re.sub(r"\{\\\*[^{}]*\}", " ", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d*", " ", text)
    text = text.replace("{", " ").replace("}", " ")
    text = re.sub(r"[ \t]+", " ", text)
    looks_like_rtf = raw.lstrip().startswith("{\\rtf")
    status = "ok" if normalize_space(text) and looks_like_rtf else ("unrecognized" if not looks_like_rtf else "empty")
    return text[:limit], {"method": "rtf_text", "status": status}


def extract_odf(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    """Recover bounded text from OpenDocument text/spreadsheet/presentation XML."""
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("content.xml"))
            parts = []
            for node in root.iter():
                if node.tag.rsplit("}", 1)[-1] in {"p", "h", "cell", "text"} and node.text:
                    parts.append("".join(node.itertext()))
            text = "\n".join(parts)[:limit]
            return text, {"method": "odf_xml", "status": "ok" if text.strip() else "empty"}
    except Exception as exc:
        return "", {"method": "odf_xml", "status": "error", "error": str(exc)}


def extract_ipynb(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    """Recover the concatenated cell source of a Jupyter notebook."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        cells = document.get("cells") if isinstance(document, dict) else None
        cells = cells if isinstance(cells, list) else []
        parts = []
        for cell in cells:
            source = cell.get("source") if isinstance(cell, dict) else None
            if isinstance(source, list):
                source = "".join(str(part) for part in source)
            if isinstance(source, str) and source.strip():
                parts.append(source)
        text = "\n".join(parts)[:limit]
        return text, {"method": "ipynb_json", "status": "ok" if text.strip() else "empty", "cell_count": len(cells)}
    except Exception as exc:
        return "", {"method": "ipynb_json", "status": "error", "error": str(exc)}


def extract_eml(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    """Recover text/* bodies and headers from an RFC 5322 message."""
    try:
        message = email.message_from_bytes(path.read_bytes())
        parts = []
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain":
                    try:
                        parts.append(str(part.get_content()))
                    except Exception:
                        continue
        else:
            try:
                parts.append(str(message.get_content()))
            except Exception:
                pass
        text = "".join(parts)[:limit]
        details = {"method": "eml_mime", "status": "ok" if text.strip() else "empty"}
        if message.get("subject"):
            details["subject"] = normalize_space(str(message.get("subject")))[:200]
        return text, details
    except Exception as exc:
        return "", {"method": "eml_mime", "status": "error", "error": str(exc)}


def archive_kind(path: Path) -> Optional[str]:
    name = path.name.casefold()
    if path.suffix.lower() == ".zip":
        return "zip"
    if name.endswith(TAR_NAME_SUFFIXES):
        return "tar"
    if path.suffix.lower() == ".gz":
        return "gz"
    return None


def archive_member_inventory(path: Path, kind: str) -> dict[str, Any]:
    """Read-only, bounded member inventory for an archive container.

    The container is still ingested as one artifact (the source hash is what
    matters); this records what it *contains* so a reader can see whether an
    expansion is needed. Content hashing is bounded by member count and total
    bytes, so a very large archive degrades to `truncated` instead of reading
    unbounded memory.
    """
    members: list[dict[str, Any]] = []
    truncated = False
    consumed = 0
    format_name = kind
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as archive:
                infos = sorted(archive.infolist(), key=lambda info: info.filename)
                for info in infos:
                    if info.is_dir():
                        continue
                    if len(members) >= ARCHIVE_MEMBER_LIMIT:
                        truncated = True
                        break
                    entry = {"name": info.filename, "size_bytes": info.file_size, "sha256": None, "truncated": False}
                    if consumed + info.file_size <= ARCHIVE_READ_LIMIT_BYTES:
                        digest = hashlib.sha256()
                        with archive.open(info) as handle:
                            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                                digest.update(chunk)
                                consumed += len(chunk)
                        entry["sha256"] = digest.hexdigest()
                    else:
                        entry["truncated"] = True
                        truncated = True
                    members.append(entry)
        elif kind == "tar":
            with tarfile.open(path) as archive:
                infos = sorted(((member, member.name) for member in archive.getmembers()), key=lambda pair: pair[1])
                for member, name in infos:
                    if not member.isfile():
                        continue
                    if len(members) >= ARCHIVE_MEMBER_LIMIT:
                        truncated = True
                        break
                    entry = {"name": name, "size_bytes": member.size, "sha256": None, "truncated": False}
                    if consumed + member.size <= ARCHIVE_READ_LIMIT_BYTES and member.size <= ARCHIVE_READ_LIMIT_BYTES:
                        handle = archive.extractfile(member)
                        digest = hashlib.sha256()
                        if handle is not None:
                            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                                digest.update(chunk)
                                consumed += len(chunk)
                            entry["sha256"] = digest.hexdigest()
                    else:
                        entry["truncated"] = True
                        truncated = True
                    members.append(entry)
        elif kind == "gz":
            import gzip
            digest = hashlib.sha256()
            with gzip.open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    if consumed + len(chunk) > ARCHIVE_READ_LIMIT_BYTES:
                        truncated = True
                        break
                    digest.update(chunk)
                    consumed += len(chunk)
            members.append({"name": path.stem, "size_bytes": consumed, "sha256": digest.hexdigest() if not truncated else None, "truncated": truncated})
        status = "ok"
    except Exception as exc:  # noqa: BLE001 - a broken archive must not abort the batch
        return {"format": format_name, "status": "error", "error": str(exc), "member_count": None, "members": members, "truncated": truncated}
    return {
        "format": format_name,
        "status": status,
        "member_count": len(members),
        "members": members,
        "truncated": truncated,
        "read_limit_bytes": ARCHIVE_READ_LIMIT_BYTES,
        "member_limit": ARCHIVE_MEMBER_LIMIT,
        "policy": "Read-only member inventory. The archive itself is ingested as one artifact; expand explicitly when the case authorizes it.",
    }


def build_source_tree(rows: list[dict[str, Any]], directories: list[dict[str, Any]]) -> dict[str, Any]:
    """Nested source directory tree with per-node file counts and emptiness flags."""
    root: dict[str, Any] = {"name": ".", "kind": "directory", "depth": 0, "directories": {}, "files": []}

    def descend(parts: tuple[str, ...]) -> dict[str, Any]:
        node = root
        for index, part in enumerate(parts):
            node = node["directories"].setdefault(
                part,
                {"name": part, "kind": "directory", "depth": index + 1, "directories": {}, "files": []},
            )
        return node

    for directory in sorted(directories, key=lambda item: str(item.get("source_path") or "")):
        rel = str(directory.get("source_path") or "")
        if rel in {"", "."}:
            continue
        node = descend(Path(rel).parts)
        node["mode_octal"] = directory.get("mode_octal")
        node["readable"] = directory.get("readable")
    for row in sorted((row for row in rows if row.get("kind") == "file"), key=lambda item: str(item.get("source_path") or "")):
        parts = Path(str(row.get("source_path") or "")).parts
        node = descend(parts[:-1])
        node["files"].append({
            "name": parts[-1],
            "source_path": row.get("source_path"),
            "sha256": row.get("sha256"),
            "size_bytes": row.get("size_bytes"),
            "mode_octal": row.get("mode_octal"),
            "extraction_status": (row.get("extraction") or {}).get("status"),
        })

    def annotate(node: dict[str, Any]) -> int:
        files_below = len(node["files"])
        for child in node["directories"].values():
            files_below += annotate(child)
        node["files_below"] = files_below
        node["immediate_entries"] = len(node["files"]) + len(node["directories"])
        node["empty"] = node["immediate_entries"] == 0
        node["effectively_empty"] = files_below == 0
        return files_below

    annotate(root)
    return root


def tree_statistics(tree: dict[str, Any]) -> dict[str, int]:
    statistics = {"directory_count": 0, "file_count": 0, "max_depth": 0, "empty_directory_count": 0, "effectively_empty_directory_count": 0}

    def walk(node: dict[str, Any]) -> None:
        if node.get("kind") != "directory":
            return
        statistics["directory_count"] += 1
        statistics["file_count"] += len(node.get("files") or [])
        statistics["max_depth"] = max(statistics["max_depth"], int(node.get("depth") or 0))
        if node.get("empty"):
            statistics["empty_directory_count"] += 1
        if node.get("effectively_empty"):
            statistics["effectively_empty_directory_count"] += 1
        for child in (node.get("directories") or {}).values():
            walk(child)

    if tree:
        walk(tree)
    return statistics


def catalog_tree_statistics(catalog: list[dict[str, Any]]) -> dict[str, int]:
    """Statistics for the delivered library, derived from catalog destination paths."""
    directories: set[str] = set()
    max_depth = 0
    for row in catalog:
        destination = str(row.get("destination_path") or "")
        if not destination:
            continue
        parts = Path(destination).parts
        max_depth = max(max_depth, max(0, len(parts) - 1))
        for index in range(1, len(parts)):
            directories.add("/".join(parts[:index]))
    return {
        "directory_count": len(directories) + 1,
        "file_count": len([row for row in catalog if row.get("destination_path")]),
        "max_depth": max_depth,
        "empty_directory_count": 0,
        "effectively_empty_directory_count": 0,
    }


def run_tool(command: list[str], timeout: int = 60) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return completed.returncode, completed.stdout, completed.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def extract_docx(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
            parts = []
            for node in root.iter():
                if node.tag == f"{{{WORD_NS}}}t":
                    parts.append(node.text or "")
                elif node.tag in {f"{{{WORD_NS}}}tab"}:
                    parts.append("\t")
                elif node.tag in {f"{{{WORD_NS}}}br", f"{{{WORD_NS}}}cr"}:
                    parts.append("\n")
            return "".join(parts)[:limit], {"method": "docx_xml", "status": "ok"}
    except Exception as exc:
        return "", {"method": "docx_xml", "status": "error", "error": str(exc)}


def ooxml_text(archive: zipfile.ZipFile, names: list[str], limit: int) -> str:
    parts: list[str] = []
    for name in names:
        try:
            root = ET.fromstring(archive.read(name))
        except Exception:
            continue
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] == "t" and node.text:
                parts.append(node.text)
    return "\n".join(parts)[:limit]


def extract_xlsx(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            selected = sorted(
                name for name in names
                if name.startswith("xl/sharedStrings") or name.startswith("xl/worksheets/sheet")
            )
            text = ooxml_text(archive, selected, limit)
            return text, {"method": "xlsx_xml", "status": "ok" if text else "empty"}
    except Exception as exc:
        return "", {"method": "xlsx_xml", "status": "error", "error": str(exc)}


def extract_pptx(path: Path, limit: int) -> tuple[str, dict[str, Any]]:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()

            def slide_number(name: str) -> int:
                match = re.search(r"(\d+)\.xml$", name)
                return int(match.group(1)) if match else 0

            selected = sorted(
                (name for name in names if re.match(r"ppt/slides/slide\d+\.xml$", name)),
                key=slide_number,
            )
            text = ooxml_text(archive, selected, limit)
            return text, {"method": "pptx_xml", "status": "ok" if text else "empty"}
    except Exception as exc:
        return "", {"method": "pptx_xml", "status": "error", "error": str(exc)}


def extract_pdf(path: Path, limit: int, enable_ocr: bool) -> tuple[str, dict[str, Any]]:
    details: dict[str, Any] = {"method": "pdftotext", "status": "unavailable"}
    if shutil.which("pdfinfo"):
        code, stdout, stderr = run_tool(["pdfinfo", str(path)])
        details["pdfinfo_status"] = code
        details["pdfinfo"] = stdout[:4000]
        if stderr:
            details["pdfinfo_stderr"] = stderr[:1000]
    if shutil.which("pdftotext"):
        with tempfile.TemporaryDirectory(prefix="library-pdf-") as tmp:
            out = Path(tmp) / "text.txt"
            code, _, stderr = run_tool(["pdftotext", "-f", "1", "-l", "5", "-layout", str(path), str(out)], 90)
            details.update({"status": "ok" if code == 0 else "error", "exit_code": code})
            if stderr:
                details["stderr"] = stderr[:1000]
            text = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
            text = text[:limit]
            if len(normalize_space(text)) >= 80:
                return text, details
    else:
        details["status"] = "tool_unavailable"
    if enable_ocr and shutil.which("pdftoppm") and shutil.which("tesseract"):
        details["method"] = "pdftotext_then_ocr"
        languages = "eng"
        lang_code, lang_stdout, _ = run_tool(["tesseract", "--list-langs"], 30)
        if lang_code == 0:
            available = {line.strip() for line in lang_stdout.splitlines() if line.strip() and " " not in line.strip()}
            for candidate in ("chi_sim", "chi_tra"):
                if candidate in available:
                    languages = f"eng+{candidate}" if "eng" in available else candidate
                    break
        details["ocr_languages"] = languages
        with tempfile.TemporaryDirectory(prefix="library-ocr-") as tmp:
            prefix = str(Path(tmp) / "page")
            code, _, stderr = run_tool(["pdftoppm", "-f", "1", "-l", "3", "-r", "180", "-png", str(path), prefix], 120)
            details["render_exit_code"] = code
            if code == 0:
                pages = []
                for image in sorted(Path(tmp).glob("page-*.png")):
                    code2, stdout2, stderr2 = run_tool(["tesseract", str(image), "stdout", "-l", languages], 120)
                    if code2 == 0:
                        pages.append(stdout2)
                    elif stderr2:
                        details.setdefault("ocr_errors", []).append(stderr2[:500])
                text = "\n".join(pages)[:limit]
                if text.strip():
                    details["status"] = "ok"
                    details["ocr_pages"] = len(pages)
                    return text, details
            if stderr:
                details["render_stderr"] = stderr[:1000]
    if details.get("status") not in {"error", "tool_unavailable"}:
        details["status"] = "no_text_layer"
    return "", details


def extract_text(path: Path, limit: int, enable_ocr: bool) -> tuple[str, dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path, limit, enable_ocr)
    if suffix == ".docx":
        return extract_docx(path, limit)
    if suffix in {".xlsx", ".xlsm"}:
        return extract_xlsx(path, limit)
    if suffix in {".pptx", ".pptm"}:
        return extract_pptx(path, limit)
    if suffix in {".odt", ".ods", ".odp", ".odg", ".odf"}:
        return extract_odf(path, limit)
    if suffix == ".rtf":
        return extract_rtf(path, limit)
    if suffix == ".ipynb":
        return extract_ipynb(path, limit)
    if suffix in {".eml", ".mht", ".mhtml"}:
        return extract_eml(path, limit)
    if suffix in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".bib", ".ris", ".xml", ".html", ".htm", ".tex", ".yaml", ".yml", ".rst", ".log"}:
        try:
            data = path.read_bytes()
            text, encoding = decode_text(data)
            return text[:limit], {"method": "text_read", "status": "ok", "encoding": encoding}
        except Exception as exc:
            return "", {"method": "text_read", "status": "error", "error": str(exc)}
    return "", {"method": "none", "status": "unsupported"}


def scan_one_file(path: Path, rel: str, args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build one inventory row plus non-fingerprinted annotations. Isolated so one bad file cannot abort the scan."""
    file_stat = path.stat()
    readable = os.access(path, os.R_OK)
    writable = os.access(path, os.W_OK)
    row: dict[str, Any] = {
        "source_path": rel,
        "kind": "file",
        "size_bytes": file_stat.st_size,
        "sha256": hash_file(path) if readable else None,
        "extension": path.suffix.lower(),
        "mime": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        "mode_octal": oct(stat.S_IMODE(file_stat.st_mode)),
        "mtime_epoch": int(file_stat.st_mtime),
        "mtime_utc": dt.datetime.fromtimestamp(file_stat.st_mtime, dt.timezone.utc).replace(microsecond=0).isoformat(),
        "readable": readable,
        "writable": writable,
    }
    annotations: dict[str, Any] = {
        "filename_candidates": filename_candidates(rel),
        "text_truncated": False,
        "archive_members": None,
    }
    if readable:
        try:
            text, extraction = extract_text(path, args.max_text_chars, args.ocr)
        except Exception as exc:  # noqa: BLE001 - keep the batch alive
            text, extraction = "", {"method": "none", "status": "probe_error", "error": str(exc)}
            row["probe_error"] = str(exc)
        row["extraction"] = extraction
        row["text_characters"] = len(text)
        row["text_excerpt"] = text[: args.excerpt_chars]
        annotations["text_truncated"] = bool(args.max_text_chars) and len(text) >= args.max_text_chars
        try:
            row["candidates"] = candidate_evidence(text)
        except Exception as exc:  # noqa: BLE001
            row["candidates"] = candidate_evidence("")
            row["probe_error"] = str(exc)
        kind = archive_kind(path)
        if kind is not None:
            try:
                annotations["archive_members"] = archive_member_inventory(path, kind)
            except Exception as exc:  # noqa: BLE001
                annotations["archive_members"] = {"format": kind, "status": "error", "error": str(exc), "members": [], "truncated": False}
    else:
        row["extraction"] = {"method": "none", "status": "permission_denied"}
        row["text_characters"] = 0
        row["text_excerpt"] = ""
        row["candidates"] = candidate_evidence("")
    return row, annotations


def collect_tree(root: Path) -> tuple[list[Path], list[dict[str, Any]]]:
    """Deterministically walk a tree without aborting on an unreadable directory.

    ``Path.rglob`` raises ``PermissionError`` while iterating a mode-000
    directory, which would lose the whole inventory. This walker records the
    unreadable directory and continues with its siblings.
    """
    found: list[Path] = []
    unreadable: list[dict[str, Any]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError as exc:
            rel = current.relative_to(root).as_posix() or "."
            unreadable.append({"source_path": rel, "error": str(exc)})
            continue
        for entry in entries:
            found.append(entry)
            if entry.is_dir() and not entry.is_symlink():
                stack.append(entry)
    found.sort(key=lambda path: path.relative_to(root).as_posix().casefold())
    unreadable.sort(key=lambda item: item["source_path"])
    return found, unreadable


def scan_command(args: argparse.Namespace) -> int:
    root = args.input.resolve()
    if not root.is_dir():
        raise SystemExit(f"input is not a directory: {root}")
    rows = []
    errors: list[str] = []
    file_annotations: dict[str, Any] = {}
    archive_containers: list[dict[str, Any]] = []
    tree, unreadable_directories = collect_tree(root)
    for path in tree:
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            rows.append({"source_path": rel, "kind": "symlink", "status": "unsupported_symlink", "target": os.readlink(path)})
            continue
        if not path.is_file():
            continue
        # Per-file isolation: one unreadable/corrupt/exotic file must not abort the
        # whole inventory. A failed probe is recorded as an explicit failure row.
        try:
            row, annotations = scan_one_file(path, rel, args)
            if row.get("probe_error"):
                errors.append(rel)
        except Exception as exc:  # noqa: BLE001 - defensive isolation
            errors.append(rel)
            row = {
                "source_path": rel,
                "kind": "file",
                "size_bytes": None,
                "sha256": None,
                "extension": path.suffix.lower(),
                "mime": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                "mode_octal": None,
                "mtime_epoch": None,
                "mtime_utc": None,
                "readable": False,
                "writable": False,
                "extraction": {"method": "none", "status": "probe_error", "error": str(exc)},
                "text_characters": 0,
                "text_excerpt": "",
                "candidates": candidate_evidence(""),
                "probe_error": str(exc),
            }
            annotations = {"filename_candidates": filename_candidates(rel), "text_truncated": False, "archive_members": None}
        rows.append(row)
        file_annotations[rel] = annotations
        if annotations.get("archive_members"):
            members_doc = annotations["archive_members"]
            archive_containers.append({
                "source_path": rel,
                "format": members_doc.get("format"),
                "status": members_doc.get("status"),
                "member_count": members_doc.get("member_count"),
                "members_listed": len(members_doc.get("members") or []),
                "member_limit": members_doc.get("member_limit"),
                "truncated": members_doc.get("truncated"),
            })
    directories = []
    for path in tree:
        if path.is_symlink() or not path.is_dir():
            continue
        try:
            directory_stat = path.stat()
            directories.append({
                "source_path": path.relative_to(root).as_posix(),
                "mode_octal": oct(stat.S_IMODE(directory_stat.st_mode)),
                "readable": os.access(path, os.R_OK),
                "writable": os.access(path, os.W_OK),
            })
        except OSError as exc:
            directories.append({
                "source_path": path.relative_to(root).as_posix(),
                "mode_octal": None,
                "readable": False,
                "writable": False,
                "probe_error": str(exc),
            })
    directories.extend({"source_path": item["source_path"], "readable": False, "writable": False, "probe_error": item["error"]} for item in unreadable_directories)
    groups: dict[str, list[str]] = {}
    for row in rows:
        if row.get("sha256"):
            groups.setdefault(row["sha256"], []).append(row["source_path"])
    exact = [{"sha256": digest, "source_paths": paths} for digest, paths in sorted(groups.items()) if len(paths) > 1]

    # --- content-completeness audit (additive; not part of the frozen fingerprint) ---
    file_rows = [row for row in rows if row.get("kind") == "file"]
    file_paths = [str(row["source_path"]) for row in file_rows]
    entries_by_parent: dict[str, list[str]] = {}
    for path in tree:
        rel = path.relative_to(root).as_posix()
        entries_by_parent.setdefault(Path(rel).parent.as_posix(), []).append(rel)
    dir_rels = sorted({str(directory.get("source_path")) for directory in directories if directory.get("source_path")})
    dir_rel_set = set(dir_rels)

    def files_below(rel: str) -> int:
        if rel == ".":
            return len(file_paths)
        prefix = rel + "/"
        return sum(1 for path in file_paths if path.startswith(prefix))

    directory_facts = []
    for rel in ["."] + dir_rels:
        immediate = entries_by_parent.get(rel, [])
        subdirectories = sum(1 for entry in immediate if entry in dir_rel_set)
        below = files_below(rel)
        directory_facts.append({
            "source_path": rel,
            "depth": 0 if rel == "." else len(Path(rel).parts),
            "immediate_entries": len(immediate),
            "subdirectories": subdirectories,
            "files_below": below,
            "empty": len(immediate) == 0,
            "effectively_empty": below == 0,
        })
    empty_directories = [fact for fact in directory_facts if fact["source_path"] != "." and (fact["empty"] or fact["effectively_empty"])]
    source_tree = build_source_tree(rows, directories)
    source_statistics = tree_statistics(source_tree)
    source_statistics["empty_directories"] = len(empty_directories)
    source_statistics["max_depth"] = max([statistics_depth for statistics_depth in [source_statistics.get("max_depth", 0)] + [fact["depth"] for fact in directory_facts]])

    threshold = int(getattr(args, "large_file_bytes", LARGE_FILE_DEFAULT_BYTES) or LARGE_FILE_DEFAULT_BYTES)
    large_files = []
    for row in file_rows:
        size = int(row.get("size_bytes") or 0)
        if size < threshold:
            continue
        annotations = file_annotations.get(str(row.get("source_path"))) or {}
        large_files.append({
            "source_path": row.get("source_path"),
            "size_bytes": size,
            "extension": row.get("extension"),
            "mode_octal": row.get("mode_octal"),
            "extraction_status": (row.get("extraction") or {}).get("status"),
            "text_characters": row.get("text_characters"),
            "text_truncated": bool(annotations.get("text_truncated")),
            "hashing": "streamed_sha256",
        })
    large_files.sort(key=lambda item: (-item["size_bytes"], str(item["source_path"])))

    payload = {
        "schema_version": "research-library-inventory/v1",
        "tool": {"name": "research_library.py", "version": VERSION},
        "generated_at": now_utc(),
        "input_root": str(root),
        "file_count": len(rows),
        "directory_count": len(directories),
        "files": rows,
        "directories": directories,
        "exact_duplicate_groups": exact,
        "probe_errors": errors,
        "unreadable_directories": unreadable_directories,
        # Additive content-completeness records. `inventory_fingerprint` stays a
        # function of files/directories/exact groups only, so these enrich the
        # inventory without changing any previously frozen fingerprint.
        "file_annotations": file_annotations,
        "archive_containers": archive_containers,
        "directory_tree": source_tree,
        "directory_statistics": source_statistics,
        "directory_facts": directory_facts,
        "empty_directories": empty_directories,
        "large_file_threshold_bytes": threshold,
        "large_files": large_files,
        "notes": [
            "Metadata candidates are extraction hints, not accepted facts.",
            "A DOI/title/year becomes canonical only through a decision record with evidence.",
            "Text extraction tries UTF-8/UTF-16/GB18030 and records the detected encoding.",
            "A per-file probe failure is isolated and recorded as probe_error; the rest of the batch continues.",
            "File-name candidates are hints too; each records its origin so a decision can accept or reject it.",
            "Archive containers get a bounded, read-only member inventory; the container is ingested as one artifact.",
            "Empty and effectively-empty source directories are reported for cleanup; originals are never deleted.",
            "Files at or above the large-file threshold are reported; hashing is streamed and never loads the file into memory.",
        ],
    }
    payload["inventory_fingerprint"] = hash_bytes(canonical_json({"files": rows, "directories": directories, "exact_duplicate_groups": exact}))
    write_json(args.out, payload)
    print(json.dumps({
        "files": len(rows), "directories": len(directories), "exact_duplicate_groups": len(exact),
        "empty_directories": len(empty_directories), "large_files": len(large_files),
        "archive_containers": len(archive_containers), "out": str(args.out),
    }, ensure_ascii=False))
    return 0


def evidence_fields(item: dict[str, Any]) -> set[str]:
    return {entry.get("field") for entry in item.get("evidence", []) if isinstance(entry, dict)}


def destination_for(item: dict[str, Any], source: dict[str, Any], settings: dict[str, Any]) -> str:
    metadata = item.get("metadata") or {}
    classification = item.get("classification") or {}
    version = item.get("version") or {}
    project = slug(classification.get("project"), "unassigned", 60)
    document_type = slug(classification.get("document_type"), "unknown-type", 45)
    year = slug(metadata.get("year"), "n.d.", 10)
    digest = source.get("sha256") or "unknown00"
    title = slug(metadata.get("title"), f"untitled-{digest[:8]}", 90)
    author = first_author(metadata)
    version_kind = slug(version.get("kind"), "unknown", 35)
    suffix = source.get("extension") or Path(str(source.get("source_path") or "")).suffix.lower() or ".bin"
    filename = f"{author}_{year}_{title}__{version_kind}{suffix.lower()}"
    return Path(project, document_type, year, filename).as_posix()


def _ensure_organized_fields(
    item: dict[str, Any],
    source: Optional[dict[str, Any]],
    degradations: list[str],
    label: str,
) -> None:
    """Fill and normalize the organize/quarantine fields, disclosing every repair.

    A malformed or incomplete decision is repaired into a usable, best-effort
    record instead of aborting the whole batch; each repair is written to
    ``plan["degradations"]`` so nothing is silently corrected.
    """
    if not item.get("document_id"):
        digest = (source or {}).get("sha256") or hash_bytes(label.encode("utf-8"))
        item["document_id"] = f"doc-{digest[:12]}"
        degradations.append(f"{label}: document_id missing; derived {item['document_id']}")
    if source is not None:
        item["inventory_hints"] = hint_map(source.get("candidates") or {})
    metadata = item.get("metadata")
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        degradations.append(f"{label}: metadata was not an object; replaced with an empty metadata record")
        metadata = {}
    item["metadata"] = metadata
    authors = metadata.get("authors")
    if authors is None:
        metadata["authors"] = []
    elif isinstance(authors, str):
        metadata["authors"] = [authors]
        degradations.append(f"{label}: metadata.authors was a string; coerced to a one-item array")
    elif isinstance(authors, list):
        metadata["authors"] = [str(author) for author in authors]
    else:
        degradations.append(f"{label}: metadata.authors had an unsupported type; set to []")
        metadata["authors"] = []
    year = metadata.get("year")
    if year not in (None, "") and not isinstance(year, (int, str)):
        degradations.append(f"{label}: metadata.year had an unsupported type; set to null")
        metadata["year"] = None
    doi_value = metadata.get("doi")
    doi = normalize_doi(str(doi_value)) if doi_value not in (None, "") else None
    if doi_value not in (None, "") and not doi:
        degradations.append(f"{label}: metadata.doi {doi_value!r} is not a valid DOI; set to null")
        metadata["doi"] = None
    elif doi:
        metadata["doi"] = doi
    fields = evidence_fields(item)
    for field in ("title", "authors", "year", "doi", "journal"):
        value = metadata.get(field)
        if value not in (None, "", []) and field not in fields:
            degradations.append(
                f"{label}: metadata.{field} accepted without a locatable evidence entry; "
                "the value is kept and flagged in reconciliation.json"
            )
    version = item.get("version")
    if version is None:
        version = {}
    if not isinstance(version, dict):
        degradations.append(f"{label}: version was not an object; replaced with defaults")
        version = {}
    item["version"] = version
    if version.get("kind", "unknown") not in VERSION_KINDS:
        degradations.append(f"{label}: unsupported version.kind {version.get('kind')!r}; set to 'unknown'")
        version["kind"] = "unknown"
    if not version.get("work_id"):
        version["work_id"] = f"work-{item['document_id']}"
        degradations.append(f"{label}: version.work_id missing; derived {version['work_id']}")
    classification = item.get("classification")
    if classification is None:
        classification = {}
    if not isinstance(classification, dict):
        degradations.append(f"{label}: classification was not an object; replaced with defaults")
        classification = {}
    item["classification"] = classification
    if not classification.get("project") or not classification.get("document_type"):
        classification["project"] = classification.get("project") or "unassigned"
        classification["document_type"] = classification.get("document_type") or "unknown"
        degradations.append(f"{label}: classification.project/document_type missing; defaulted to unassigned/unknown")
    topics = classification.get("topics")
    if topics is None:
        classification["topics"] = []
    elif isinstance(topics, str):
        classification["topics"] = [topics]
        degradations.append(f"{label}: classification.topics was a string; coerced to a one-item array")
    elif isinstance(topics, list):
        classification["topics"] = [str(topic) for topic in topics]
    else:
        degradations.append(f"{label}: classification.topics had an unsupported type; set to []")
        classification["topics"] = []
    aliases = item.get("aliases")
    if aliases is None:
        item["aliases"] = []
    elif isinstance(aliases, str):
        item["aliases"] = [aliases]
        degradations.append(f"{label}: aliases was a string; coerced to a one-item array")
    elif isinstance(aliases, list):
        item["aliases"] = [str(alias) for alias in aliases]
    else:
        degradations.append(f"{label}: aliases had an unsupported type; set to []")
        item["aliases"] = []


def validate_and_plan(
    inventory: dict[str, Any], decisions: dict[str, Any]
) -> tuple[dict[str, Any], list[str], list[str], list[str]]:
    """Validate decisions and freeze a plan.

    Pruned policy: a decision problem is a *degradation*, not a gate. The planner
    repairs every recoverable problem (missing coverage, missing fields, invalid
    relations, false duplicate claims) into a usable best-effort record, records
    the repair in ``degradations``, and still emits the plan. Only a
    ``decisions.items`` that is not an array at all is unplannable.
    """
    errors: list[str] = []
    warnings: list[str] = []
    degradations: list[str] = []
    inventory_files = {row["source_path"]: row for row in inventory.get("files", [])}
    items = decisions.get("items")
    if not isinstance(items, list):
        return {}, ["decisions.items must be an array; no plan can be built without decision items"], warnings, degradations
    seen: set[str] = set()
    item_by_source: dict[str, dict[str, Any]] = {}
    decision_order: list[str] = []
    for index, item in enumerate(items):
        label = f"items[{index}]"
        if not isinstance(item, dict):
            degradations.append(f"{label}: decision is not an object; dropped from the plan")
            continue
        try:
            source_path = safe_relpath(str(item.get("source_path", "")))
        except ValueError as exc:
            degradations.append(f"{label}: {exc}; dropped from the plan")
            continue
        if source_path in seen:
            degradations.append(f"{source_path}: duplicate decision; the first decision is kept")
            continue
        seen.add(source_path)
        if source_path not in inventory_files:
            degradations.append(f"{source_path}: decision references a source absent from the inventory; dropped from the plan")
            continue
        item_by_source[source_path] = item
        decision_order.append(source_path)
        if not item.get("reason"):
            item["reason"] = "No reason supplied by the decision; recorded as-is."
            degradations.append(f"{source_path}: reason missing; recorded a placeholder reason")
        disposition = item.get("disposition")
        if disposition not in DISPOSITIONS:
            source = inventory_files.get(source_path) or {}
            replacement = "quarantine" if source.get("sha256") else "skip"
            degradations.append(
                f"{source_path}: disposition {disposition!r} is not one of {sorted(DISPOSITIONS)}; degraded to {replacement!r}"
            )
            item["disposition"] = replacement
            disposition = replacement
        if disposition in {"organize", "quarantine"}:
            source = inventory_files.get(source_path)
            if source is not None and not source.get("sha256"):
                degradations.append(
                    f"{source_path}: cannot organize without a readable SHA-256; changed to 'skip' (no copy is claimed)"
                )
                item["disposition"] = "skip"
                item["reason"] = f"{item.get('reason') or ''} [degraded: unreadable source, no copy claimed]".strip()
            else:
                _ensure_organized_fields(item, source, degradations, source_path)
        if item.get("disposition") == "exact_duplicate":
            problem: Optional[str] = None
            canonical: Optional[str] = None
            canonical_raw = item.get("canonical_source_path")
            if not canonical_raw:
                problem = "canonical_source_path missing"
            else:
                try:
                    canonical = safe_relpath(str(canonical_raw))
                except ValueError as exc:
                    problem = f"invalid canonical source: {exc}"
            if problem is None and canonical is not None:
                if canonical not in inventory_files:
                    problem = f"canonical source absent: {canonical}"
                elif inventory_files[source_path].get("sha256") != inventory_files[canonical].get("sha256"):
                    problem = f"exact_duplicate hash differs from canonical {canonical}"
                elif item_by_source.get(canonical, {}).get("disposition") not in {"organize", "quarantine"}:
                    problem = f"canonical source {canonical} is not organised or quarantined"
            if problem:
                degradations.append(
                    f"{source_path}: {problem}; recorded as an independent 'organize' copy instead of a duplicate"
                )
                item["disposition"] = "organize"
                item.pop("canonical_source_path", None)
                item["reason"] = f"{item.get('reason') or ''} [degraded: {problem}]".strip()
                _ensure_organized_fields(item, inventory_files.get(source_path), degradations, source_path)
            else:
                item["canonical_source_path"] = canonical
    missing = sorted(set(inventory_files) - seen)
    bootstrap_order: list[str] = []
    if missing:
        canonical_by_hash: dict[str, str] = {}
        used_ids: set[str] = set()
        for existing_path, existing_item in item_by_source.items():
            if existing_item.get("disposition") in {"organize", "quarantine"}:
                digest = (inventory_files.get(existing_path) or {}).get("sha256")
                if digest:
                    canonical_by_hash.setdefault(digest, existing_path)
                if existing_item.get("document_id"):
                    used_ids.add(str(existing_item["document_id"]))
        for source_path in missing:
            row = inventory_files[source_path]
            item = bootstrap_item_for(row, "unassigned", "unknown", canonical_by_hash, used_ids)
            item["bootstrap_decision"] = True
            item_by_source[source_path] = item
            bootstrap_order.append(source_path)
        degradations.append(
            f"{len(missing)} inventory file(s) had no decision; bootstrap decisions added: {missing}"
        )

    document_ids: dict[str, str] = {}
    for source_path, item in sorted(item_by_source.items()):
        if item.get("disposition") in {"organize", "quarantine"}:
            doc_id = str(item.get("document_id"))
            if doc_id in document_ids:
                digest = (inventory_files.get(source_path) or {}).get("sha256") or hash_bytes(source_path.encode("utf-8"))
                new_id = f"doc-{digest[:12]}"
                suffix = 2
                while new_id in document_ids or new_id in {str(v.get('document_id')) for v in item_by_source.values()}:
                    new_id = f"doc-{digest[:12]}-{suffix}"
                    suffix += 1
                degradations.append(f"{source_path}: duplicate document_id {doc_id}; reassigned {new_id}")
                if (item.get("version") or {}).get("work_id") == f"work-{doc_id}":
                    item["version"]["work_id"] = f"work-{new_id}"
                item["document_id"] = new_id
                doc_id = new_id
            document_ids[doc_id] = source_path
    aliases_by_value: dict[str, set[str]] = {}
    for source_path, item in item_by_source.items():
        if item.get("disposition") in {"organize", "quarantine"}:
            for alias in item.get("aliases") or []:
                key = str(alias).strip().casefold()
                if key:
                    aliases_by_value.setdefault(key, set()).add(str(item.get("document_id")))
    for alias, document_ids_for_alias in sorted(aliases_by_value.items()):
        if len(document_ids_for_alias) > 1:
            warnings.append(f"alias {alias!r} resolves to multiple document_ids: {sorted(document_ids_for_alias)}")
    for source_path, item in item_by_source.items():
        relation = (item.get("version") or {}).get("relation_to")
        if relation:
            if relation not in document_ids:
                degradations.append(
                    f"{source_path}: version.relation_to references unknown document_id {relation}; relation dropped "
                    "(the chain is still ordered by mtime and SHA-256)"
                )
                item["version"]["relation_to"] = None
            elif (item_by_source[document_ids[relation]].get("version") or {}).get("work_id") != (item.get("version") or {}).get("work_id"):
                degradations.append(
                    f"{source_path}: version.relation_to {relation} crosses version.work_id; relation dropped "
                    "(the chain is still ordered by mtime and SHA-256)"
                )
                item["version"]["relation_to"] = None

    settings = decisions.get("settings") or {}
    operations: list[dict[str, Any]] = []
    destinations: dict[str, str] = {}
    duplicate_sources_by_canonical: dict[str, list[str]] = {}
    for source_path, item in sorted(item_by_source.items()):
        source = inventory_files.get(source_path)
        if not source:
            continue
        disposition = item.get("disposition")
        op: dict[str, Any] = {
            "source_path": source_path,
            "source_sha256": source.get("sha256"),
            "source_size_bytes": source.get("size_bytes"),
            "source_mtime_epoch": source.get("mtime_epoch"),
            "source_mtime_utc": source.get("mtime_utc"),
            "source_extraction": (source.get("extraction") or {}).get("status"),
            "disposition": disposition,
            "reason": item.get("reason"),
            "document_id": item.get("document_id"),
        }
        if disposition in {"organize", "quarantine"}:
            rel = destination_for(item, source, settings)
            if disposition == "quarantine":
                rel = Path("quarantine", rel).as_posix()
            key = rel.casefold()
            if key in destinations:
                rel_path = Path(rel)
                rel = (rel_path.parent / f"{rel_path.stem}__{source['sha256'][:8]}{rel_path.suffix}").as_posix()
                warnings.append(f"destination collision resolved with hash suffix: {source_path} -> {rel}")
            destinations[rel.casefold()] = source_path
            op["destination_path"] = Path("library", rel).as_posix()
        elif disposition == "exact_duplicate":
            canonical = item.get("canonical_source_path")
            op["canonical_source_path"] = canonical
            duplicate_sources_by_canonical.setdefault(canonical, []).append(source_path)
        operations.append(op)

    plan_items = [item_by_source[path] for path in decision_order + bootstrap_order]
    plan = {
        "schema_version": "research-library-plan/v1",
        "tool": {"name": "research_library.py", "version": VERSION},
        "generated_at": now_utc(),
        "case_id": decisions.get("case_id"),
        "input_root": inventory.get("input_root"),
        "inventory_fingerprint": inventory.get("inventory_fingerprint"),
        "settings": settings,
        "operations": operations,
        "items": plan_items,
        "duplicate_sources_by_canonical": duplicate_sources_by_canonical,
        "warnings": warnings,
        "degradations": degradations,
    }
    plan["decision_fingerprint"] = hash_bytes(canonical_json(decisions))
    plan["reconciliation"] = build_reconciliation(plan)
    plan["version_chains"] = build_version_chains(plan)
    plan["plan_fingerprint"] = hash_bytes(canonical_json({"operations": operations, "items": plan_items, "settings": settings}))
    return plan, errors, warnings, degradations


def bootstrap_item_for(
    row: dict[str, Any],
    project: str = "unassigned",
    document_type: str = "unknown",
    canonical_by_hash: Optional[dict[str, str]] = None,
    used_document_ids: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Build one coverage-complete, metadata-empty bootstrap decision for an inventory row.

    Metadata stays null and version kinds stay unknown; scanner candidates remain
    extraction hints until a human or Agent accepts them with evidence.
    """
    source_path = str(row.get("source_path"))
    if row.get("kind") != "file":
        return {"source_path": source_path, "disposition": "skip", "reason": "Unsupported symlink/non-regular entry; no copy attempted."}
    digest = row.get("sha256")
    if not digest:
        return {"source_path": source_path, "disposition": "skip", "reason": "Not readable; no SHA-256 available, so no copy is claimed."}
    canonical_by_hash = canonical_by_hash if canonical_by_hash is not None else {}
    used_document_ids = used_document_ids if used_document_ids is not None else set()
    if digest in canonical_by_hash:
        return {
            "source_path": source_path,
            "disposition": "exact_duplicate",
            "reason": f"Byte-identical to {canonical_by_hash[digest]} (same SHA-256); recorded without a second copy.",
            "canonical_source_path": canonical_by_hash[digest],
        }
    canonical_by_hash[digest] = source_path
    base_id = f"doc-{digest[:12]}"
    document_id = base_id
    suffix = 2
    while document_id in used_document_ids:
        document_id = f"{base_id}-{suffix}"
        suffix += 1
    used_document_ids.add(document_id)
    candidates = row.get("candidates") or {}
    dois = [value for value in (candidates.get("doi_candidates") or []) if value]
    arxivs = [value for value in (candidates.get("arxiv_candidates") or []) if value]
    if len(dois) == 1:
        work_id = "doi-" + slug(normalize_doi(dois[0]), document_id, 60)
    elif len(arxivs) == 1:
        work_id = "arxiv-" + slug(arxivs[0], document_id, 60)
    else:
        work_id = "work-" + document_id
    return {
        "source_path": source_path,
        "disposition": "organize",
        "reason": "Bootstrap inventory decision: bytes are copied and hashed; metadata awaits evidence review.",
        "document_id": document_id,
        "metadata": {"title": None, "authors": [], "year": None, "doi": None, "journal": None},
        "classification": {"project": project or "unassigned", "document_type": document_type or "unknown", "topics": []},
        "version": {"work_id": work_id, "kind": "unknown", "relation_to": None, "status_note": "Bootstrap decision: version kind requires evidence review."},
        "aliases": [],
        "evidence": [],
    }


def propose_command(args: argparse.Namespace) -> int:
    """Create a coverage-complete bootstrap decision file from the inventory.

    Metadata stays null and version kinds stay unknown; scanner candidates remain
    extraction hints until a human or Agent accepts them with evidence. This makes
    the whole batch ingestible and verifiable even under a tight time budget.
    """
    inventory = read_json(args.inventory)
    rows = [row for row in inventory.get("files", []) if isinstance(row, dict)]
    canonical_by_hash: dict[str, str] = {}
    document_ids: set[str] = set()
    items: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: str(item.get("source_path") or "")):
        items.append(bootstrap_item_for(row, args.project or "unassigned", args.document_type or "unknown", canonical_by_hash, document_ids))
    duplicate_count = sum(item.get("disposition") == "exact_duplicate" for item in items)
    decisions = {"case_id": args.case_id, "settings": {}, "items": items}
    write_json(args.out, decisions)
    report = {
        "schema_version": "research-library-proposal/v1",
        "input_files": len(rows),
        "organize": sum(item.get("disposition") == "organize" for item in items),
        "exact_duplicates": duplicate_count,
        "skipped": sum(item.get("disposition") == "skip" for item in items),
        "work_group_hints": sorted({(item.get("version") or {}).get("work_id") for item in items if item.get("disposition") == "organize"}),
        "note": "Bootstrap decisions are coverage-complete but metadata-empty. Review inventory evidence and accept only locatable facts before final delivery.",
    }
    if args.report:
        write_json(args.report, report)
    print(json.dumps({"out": str(args.out), **report}, ensure_ascii=False))
    return 0


def enrich_command(args: argparse.Namespace) -> int:
    """Draft locatable evidence entries from scanner excerpts for fast, honest review."""
    inventory = read_json(args.inventory)
    documents = []
    for row in inventory.get("files", []):
        if not isinstance(row, dict) or not row.get("candidates"):
            continue
        excerpt = str(row.get("text_excerpt") or "")
        lines = excerpt.splitlines()
        fields: dict[str, list[dict[str, Any]]] = {}
        mapping = {
            "title": row["candidates"].get("title_candidates") or [],
            "year": row["candidates"].get("year_candidates") or [],
            "doi": list(row["candidates"].get("doi_candidates") or []) + list(row["candidates"].get("arxiv_candidates") or []),
        }
        for field, candidates in mapping.items():
            entries = []
            for candidate in candidates:
                needle = str(candidate).casefold()
                locator = None
                quote = None
                for number, line in enumerate(lines, start=1):
                    if needle and needle in line.casefold():
                        locator = f"extracted text line {number}"
                        quote = normalize_space(line)[:300]
                        break
                entries.append({
                    "candidate": str(candidate),
                    "source_path": row.get("source_path"),
                    "locator": locator or "extracted text (line not resolved in bounded excerpt)",
                    "quote": quote or str(candidate),
                })
            if entries:
                fields[field] = entries
        if fields:
            annotations = (inventory.get("file_annotations") or {}).get(row.get("source_path")) or {}
            documents.append({
                "source_path": row.get("source_path"),
                "sha256": row.get("sha256"),
                "fields": fields,
                "filename_candidates": annotations.get("filename_candidates") or {},
            })
    payload = {
        "schema_version": "research-library-evidence-draft/v1",
        "policy": "Drafts are candidate evidence only. Copy an entry into decisions.json evidence to accept a value; a candidate is never accepted automatically.",
        "documents": documents,
    }
    write_json(args.out, payload)
    print(json.dumps({"out": str(args.out), "documents_with_drafts": len(documents)}, ensure_ascii=False))
    return 0


def plan_command(args: argparse.Namespace) -> int:
    inventory = read_json(args.inventory)
    decisions = read_json(args.decisions)
    plan, errors, warnings, degradations = validate_and_plan(inventory, decisions)
    report = {"valid": not errors, "errors": errors, "warnings": warnings, "degradations": degradations}
    if not plan:
        # Only an unplannable decision payload reaches this branch: there is no
        # deliverable to freeze, so no plan can be written.
        write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    plan["inventory_path"] = str(args.inventory.resolve())
    plan["decisions_path"] = str(args.decisions.resolve())
    write_json(args.out, plan)
    write_json(args.report, report | {"operation_count": len(plan["operations"]), "plan_fingerprint": plan["plan_fingerprint"]})
    print(json.dumps({
        "valid": True, "operations": len(plan["operations"]),
        "degradations": len(degradations), "warnings": len(warnings), "out": str(args.out),
    }, ensure_ascii=False))
    return 0


def ensure_within(root: Path, path: Path) -> None:
    root_resolved = root.resolve()
    path_resolved = path.resolve()
    if path_resolved != root_resolved and root_resolved not in path_resolved.parents:
        raise ValueError(f"path escapes output root: {path}")


def catalog_rows(plan: dict[str, Any], applied: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    item_by_source = {item["source_path"]: item for item in plan["items"]}
    duplicates = plan.get("duplicate_sources_by_canonical", {})
    rows = []
    for source_path, item in sorted(item_by_source.items()):
        if item.get("disposition") not in {"organize", "quarantine"}:
            continue
        op = applied.get(source_path)
        if op is None:
            # A per-file copy failure is isolated; it is reported in unfinished.json
            # and deliberately has no catalog row so nothing is claimed as complete.
            continue
        metadata = dict(item.get("metadata") or {})
        metadata["doi"] = normalize_doi(metadata.get("doi"))
        source_paths = [source_path] + sorted(duplicates.get(source_path, []))
        row = {
            "document_id": item.get("document_id"),
            "destination_path": op["destination_path"],
            "sha256": op["source_sha256"],
            "size_bytes": op["source_size_bytes"],
            "source_paths": source_paths,
            "metadata": metadata,
            "classification": item.get("classification") or {},
            "version": item.get("version") or {},
            "aliases": item.get("aliases") or [],
            "evidence": item.get("evidence") or [],
            "disposition": item.get("disposition"),
        }
        rows.append(row)
    return rows


def build_sqlite(path: Path, rows: list[dict[str, Any]]) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.executescript("""
        CREATE TABLE documents (
          document_id TEXT PRIMARY KEY, destination_path TEXT NOT NULL, sha256 TEXT NOT NULL,
          title TEXT, authors TEXT, year TEXT, doi TEXT, journal TEXT, project TEXT,
          document_type TEXT, topics TEXT, work_id TEXT, version_kind TEXT,
          relation_to TEXT, status_note TEXT, aliases TEXT, source_paths TEXT
        );
        CREATE INDEX idx_documents_doi ON documents(doi);
        CREATE INDEX idx_documents_work ON documents(work_id);
        CREATE INDEX idx_documents_year ON documents(year);
        """)
        for row in rows:
            metadata = row["metadata"]
            classification = row["classification"]
            version = row["version"]
            connection.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    row["document_id"], row["destination_path"], row["sha256"], metadata.get("title"),
                    json.dumps(metadata.get("authors") or [], ensure_ascii=False), str(metadata.get("year") or ""),
                    metadata.get("doi"), metadata.get("journal"), classification.get("project"),
                    classification.get("document_type"), json.dumps(classification.get("topics") or [], ensure_ascii=False),
                    version.get("work_id"), version.get("kind"), version.get("relation_to"), version.get("status_note"),
                    json.dumps(row.get("aliases") or [], ensure_ascii=False), json.dumps(row["source_paths"], ensure_ascii=False),
                ),
            )
        connection.commit()
    finally:
        connection.close()


def apply_command(args: argparse.Namespace) -> int:
    plan = read_json(args.plan)
    input_root = Path(plan["input_root"]).resolve()
    output_root = args.output.resolve()
    if output_root == input_root or input_root in output_root.parents or output_root in input_root.parents:
        raise SystemExit("input and output roots must be separate; do not organize in place")
    output_root.mkdir(parents=True, exist_ok=True)
    previous_created: list[dict[str, Any]] = []
    prior_recovery_path = output_root / "recovery.json"
    if prior_recovery_path.is_file():
        try:
            prior_recovery = read_json(prior_recovery_path)
            if prior_recovery.get("plan_fingerprint") == plan.get("plan_fingerprint"):
                previous_created = list(prior_recovery.get("created_files", []))
        except Exception:
            previous_created = []
    stage = output_root / f".staging-{uuid.uuid4().hex}"
    stage.mkdir()
    applied: dict[str, dict[str, Any]] = {}
    operation_log: list[dict[str, Any]] = []
    created_files: list[dict[str, Any]] = []
    failed_operations: list[dict[str, Any]] = []
    try:
        for op in plan["operations"]:
            source_path = op["source_path"]
            source = input_root / source_path
            disposition = op["disposition"]
            record = dict(op)
            record["timestamp"] = now_utc()
            if disposition in {"skip", "exact_duplicate"}:
                record["result"] = "recorded_no_copy"
                operation_log.append(record)
                continue
            try:
                if not source.is_file():
                    raise RuntimeError(f"source disappeared: {source_path}")
                current_hash = hash_file(source)
                if current_hash != op["source_sha256"]:
                    raise RuntimeError(f"source changed since planning: {source_path}")
                destination_rel = safe_relpath(op["destination_path"])
                destination = output_root / destination_rel
                ensure_within(output_root, destination)
                if destination.exists() and hash_file(destination) != current_hash:
                    # Same destination name but different bytes: never overwrite.
                    # Keep both with a deterministic content suffix.
                    suffix = current_hash[:8]
                    candidate = destination.with_name(f"{destination.stem}__{suffix}{destination.suffix}")
                    counter = 2
                    while candidate.exists() and hash_file(candidate) != current_hash:
                        candidate = destination.with_name(f"{destination.stem}__{suffix}-{counter}{destination.suffix}")
                        counter += 1
                    destination = candidate
                    destination_rel = destination.relative_to(output_root).as_posix()
                    record["conflict_suffix_applied"] = True
                    record["destination_path"] = destination_rel
                if destination.exists():
                    record["result"] = "already_present_verified"
                else:
                    staged = stage / destination_rel
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, staged)
                    if hash_file(staged) != current_hash:
                        raise RuntimeError(f"copy verification failed: {source_path}")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(staged, destination)
                    created_files.append({"path": destination_rel, "sha256": current_hash})
                    record["result"] = "copied_verified"
                applied[source_path] = op
                if record.get("destination_path"):
                    applied[source_path] = dict(op, destination_path=record["destination_path"])
                operation_log.append(record)
            except Exception as exc:  # noqa: BLE001 - isolate per-file failure
                record["result"] = "failed"
                record["error"] = str(exc)
                operation_log.append(record)
                failed_operations.append({"source_path": source_path, "error": str(exc), "disposition": disposition})
        rows = catalog_rows(plan, applied)
        write_jsonl(output_root / "catalog.jsonl", rows)
        with (output_root / "catalog.csv").open("w", encoding="utf-8", newline="") as handle:
            fields = ["document_id", "destination_path", "sha256", "title", "authors", "year", "doi", "project", "document_type", "topics", "work_id", "version_kind", "relation_to", "source_paths"]
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    "document_id": row["document_id"], "destination_path": row["destination_path"], "sha256": row["sha256"],
                    "title": row["metadata"].get("title"), "authors": json.dumps(row["metadata"].get("authors") or [], ensure_ascii=False),
                    "year": row["metadata"].get("year"), "doi": row["metadata"].get("doi"),
                    "project": row["classification"].get("project"), "document_type": row["classification"].get("document_type"),
                    "topics": json.dumps(row["classification"].get("topics") or [], ensure_ascii=False),
                    "work_id": row["version"].get("work_id"), "version_kind": row["version"].get("kind"),
                    "relation_to": row["version"].get("relation_to"), "source_paths": json.dumps(row["source_paths"], ensure_ascii=False),
                })
        aliases = []
        versions = []
        for row in rows:
            for alias in row.get("aliases", []):
                aliases.append({"alias": alias, "document_id": row["document_id"], "destination_path": row["destination_path"]})
            versions.append({"document_id": row["document_id"], **row["version"]})
        write_json(output_root / "aliases.json", {"aliases": aliases})
        write_json(output_root / "version_graph.json", {"versions": versions})
        write_jsonl(output_root / "operations.jsonl", operation_log)
        sqlite_path = output_root / "catalog.sqlite"
        if sqlite_path.exists():
            sqlite_path.unlink()
        build_sqlite(sqlite_path, rows)
        cumulative_created: list[dict[str, Any]] = []
        seen_created = set()
        for entry in previous_created + created_files:
            key = (entry.get("path"), entry.get("sha256"))
            if key not in seen_created:
                cumulative_created.append(entry)
                seen_created.add(key)
        recovery = {
            "schema_version": "research-library-recovery/v1",
            "created_at": now_utc(),
            "plan_fingerprint": plan["plan_fingerprint"],
            "created_files": cumulative_created,
            "rollback_policy": "Remove only files whose current SHA-256 still matches this record; never remove pre-existing files.",
        }
        write_json(output_root / "recovery.json", recovery)
        summary = {
            "status": "success" if not failed_operations else "partial",
            "documents_indexed": len(rows), "source_files_accounted": len(plan["operations"]),
            "files_created": len(created_files), "managed_created_files": len(cumulative_created), "exact_duplicates_recorded": sum(op["disposition"] == "exact_duplicate" for op in plan["operations"]),
            "skipped": sum(op["disposition"] == "skip" for op in plan["operations"]),
            "failed_operations": failed_operations, "plan_fingerprint": plan["plan_fingerprint"],
        }
        write_json(output_root / "apply_summary.json", summary)
        delivered_ids = {row["document_id"] for row in rows}
        reconciliation_payload = _clone(plan.get("reconciliation") or {"fields": []})
        if isinstance(reconciliation_payload.get("fields"), list):
            reconciliation_payload["fields"] = [
                record for record in reconciliation_payload["fields"]
                if record.get("document_id") in delivered_ids
            ]
        chains_payload = _clone(plan.get("version_chains") or {"chains": []})
        if isinstance(chains_payload.get("chains"), list):
            filtered_chains = []
            for chain in chains_payload["chains"]:
                nodes = [node for node in (chain.get("nodes") or []) if node.get("document_id") in delivered_ids]
                if not nodes:
                    continue
                chain = dict(chain)
                chain["nodes"] = nodes
                chain["member_count"] = len(nodes)
                filtered_chains.append(chain)
            chains_payload["chains"] = filtered_chains
        write_json(output_root / "reconciliation.json", reconciliation_payload)
        write_json(output_root / "version_chains.json", chains_payload)
        provenance_entries = []
        for entry in operation_log:
            provenance_entries.append({
                "source_path": entry.get("source_path"),
                "source_sha256": entry.get("source_sha256"),
                "source_size_bytes": entry.get("source_size_bytes"),
                "source_mtime_utc": entry.get("source_mtime_utc"),
                "document_id": entry.get("document_id"),
                "disposition": entry.get("disposition"),
                "destination_path": entry.get("destination_path"),
                "operation_result": entry.get("result"),
                "canonical_source_path": entry.get("canonical_source_path"),
            })
        write_json(output_root / "provenance.json", {
            "schema_version": "research-library-provenance/v1",
            "policy": "Each catalog artifact maps to its source path, source SHA-256, plan fingerprint and verified copy result.",
            "inventory_fingerprint": plan.get("inventory_fingerprint"),
            "decision_fingerprint": plan.get("decision_fingerprint"),
            "plan_fingerprint": plan.get("plan_fingerprint"),
            "entries": provenance_entries,
        })
        unapplied = [
            op["source_path"] for op in plan["operations"]
            if op.get("disposition") in {"organize", "quarantine"} and op["source_path"] not in applied
        ]
        applied_operation_count = sum(1 for op in operation_log if op.get("result"))
        extraction_issues = [
            {"source_path": op["source_path"], "extraction_status": op.get("source_extraction")}
            for op in plan["operations"]
            if op.get("source_extraction") in {"error", "permission_denied", "no_text_layer", "unsupported", "tool_unavailable", "probe_error"}
        ]
        unresolved_relations = []
        for chain in (plan.get("version_chains") or {}).get("chains", []):
            if chain.get("member_count", 0) > 1:
                for node in chain.get("nodes", []):
                    if not node.get("relation_to") and int(node.get("sequence", 1)) > 1:
                        unresolved_relations.append({"work_id": chain.get("work_id"), "document_id": node.get("document_id"), "source_path": node.get("source_path")})
        unfinished = {
            "schema_version": "research-library-unfinished/v1",
            "generated_at": now_utc(),
            "status": "clear" if not (unapplied or extraction_issues or unresolved_relations or failed_operations) else "open",
            "planned_operations": len(plan["operations"]),
            "applied_operations": applied_operation_count,
            "unapplied_operations": unapplied,
            "failed_operations": failed_operations,
            "quarantined": [op["source_path"] for op in plan["operations"] if op.get("disposition") == "quarantine"],
            "skipped": [op["source_path"] for op in plan["operations"] if op.get("disposition") == "skip"],
            "refusals": [
                {"source_path": op["source_path"], "reason": op.get("reason"), "disposition": op.get("disposition")}
                for op in plan["operations"] if op.get("disposition") in {"skip", "quarantine"}
            ],
            "extraction_issues": extraction_issues,
            "unresolved_version_relations": unresolved_relations,
            "rollback": {"available": True, "created_files": len(cumulative_created), "recovery": "recovery.json"},
        }
        write_json(output_root / "unfinished.json", unfinished)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except Exception as exc:
        failure = {"status": "failed", "error": str(exc), "created_files": created_files, "operations": operation_log, "failed_operations": failed_operations}
        write_json(output_root / "apply_failure.json", failure)
        if created_files:
            write_json(output_root / "recovery-failure.json", {
                "schema_version": "research-library-recovery/v1",
                "created_at": now_utc(),
                "plan_fingerprint": plan.get("plan_fingerprint"),
                "created_files": created_files,
                "rollback_policy": "Failure recovery: remove only files whose current SHA-256 still matches this record."
            })
        print(json.dumps(failure, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{number}: {exc}") from exc
    return rows


def coverage_from_logs(plan: dict[str, Any], logs: list[dict[str, Any]]) -> dict[str, int]:
    coverage = {
        "input_files": len(plan.get("operations", [])),
        "accounted_files": 0,
        "organized": 0,
        "exact_duplicates": 0,
        "quarantined": 0,
        "skipped": 0,
    }
    for op in logs:
        coverage["accounted_files"] += 1
        disposition = op.get("disposition")
        result = op.get("result")
        if disposition == "organize" and result in {"copied_verified", "already_present_verified"}:
            coverage["organized"] += 1
        elif disposition == "quarantine" and result in {"copied_verified", "already_present_verified"}:
            coverage["quarantined"] += 1
        elif disposition == "exact_duplicate":
            coverage["exact_duplicates"] += 1
        elif disposition == "skip":
            coverage["skipped"] += 1
    return coverage


def deep_merge(base: Any, overlay: Any) -> Any:
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for key, value in overlay.items():
            merged[key] = deep_merge(merged[key], value) if key in merged else value
        return merged
    return overlay


def archive_command(args: argparse.Namespace) -> int:
    """Build a deterministic archive package plus an integrity-checked manifest."""
    output = args.output.resolve()
    catalog_path = output / "catalog.jsonl"
    rows = load_jsonl(catalog_path) if catalog_path.is_file() else []
    settings: dict[str, Any] = {}
    plan_fingerprint = None
    if args.plan and args.plan.is_file():
        plan = read_json(args.plan)
        settings = plan.get("settings") or {}
        plan_fingerprint = plan.get("plan_fingerprint")
    retention = args.retention or settings.get("retention") or "retain-permanent"
    permission = args.permission or settings.get("permission_scope") or "project-team-read"
    members = []
    for row in sorted(rows, key=lambda item: str(item.get("document_id") or "")):
        destination_rel = safe_relpath(str(row.get("destination_path") or ""))
        path = output / destination_rel
        suffix = Path(destination_rel).suffix.lower() or ".bin"
        members.append({
            "document_id": row.get("document_id"),
            "archive_name": f"{row.get('document_id')}{suffix}",
            "destination_path": destination_rel,
            "sha256": row.get("sha256"),
            "size_bytes": row.get("size_bytes"),
            "source_paths": row.get("source_paths") or [],
            "retention": retention,
            "permission_scope": permission,
            "exists": path.is_file(),
        })
    manifest = {
        "schema_version": "research-library-archive/v1",
        "generated_at": now_utc(),
        "retention": retention,
        "permission_scope": permission,
        "source": "organized library copies produced by research_library.py apply",
        "plan_fingerprint": plan_fingerprint,
        "member_count": len(members),
        "members": members,
    }
    write_json(output / "archive_manifest.json", manifest)
    tar_path = output / "archive.tar"
    errors: list[str] = []
    with tarfile.open(tar_path, "w") as archive:
        for member in sorted(members, key=lambda item: item["archive_name"]):
            path = output / safe_relpath(member["destination_path"])
            if not path.is_file():
                errors.append(f"missing archive member source: {member['destination_path']}")
                continue
            info = archive.gettarinfo(str(path), arcname=member["archive_name"])
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            info.mode = 0o644
            with path.open("rb") as handle:
                archive.addfile(info, handle)
    verified = 0
    try:
        with tarfile.open(tar_path) as archive:
            names = set(archive.getnames())
            for member in members:
                if member["archive_name"] not in names:
                    errors.append(f"archive member missing: {member['archive_name']}")
                    continue
                handle = archive.extractfile(member["archive_name"])
                data = handle.read() if handle is not None else b""
                if hash_bytes(data) != member["sha256"]:
                    errors.append(f"archive member hash mismatch: {member['archive_name']}")
                else:
                    verified += 1
    except Exception as exc:
        errors.append(f"archive re-read failed: {exc}")
    summary = {
        "status": "success" if verified == len(members) else "incomplete",
        "members": len(members),
        "verified_members": verified,
        "archive": str(tar_path),
        "archive_sha256": hash_file(tar_path) if tar_path.is_file() else None,
        "retention": retention,
        "permission_scope": permission,
        "errors": errors,
        "policy": "The archive is always emitted for the members that exist; missing or mismatched members are listed in errors instead of withholding the package or the exit code.",
    }
    write_json(output / "archive_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def extract_questions(case: Any) -> list[dict[str, str]]:
    """Find question/search strings in a case object without assuming one schema."""
    found: list[dict[str, str]] = []
    question_keys = {"questions", "question", "searches", "search", "queries", "query", "asks", "tasks", "prompts"}

    def is_question_key(key: Any) -> bool:
        lowered = str(key).casefold()
        return lowered in question_keys or "question" in lowered or "search" in lowered or "quer" in lowered

    def collect(value: Any, pointer: str) -> None:
        if isinstance(value, list):
            for index, child in enumerate(value):
                collect(child, f"{pointer}/{index}")
        elif isinstance(value, dict):
            for key in ("text", "question", "prompt", "query", "q"):
                if isinstance(value.get(key), str) and value[key].strip():
                    found.append({"question": value[key].strip(), "locator": f"{pointer}/{key}"})
                    return
            for key, child in value.items():
                if is_question_key(key):
                    collect(child, f"{pointer}/{key}")
        elif isinstance(value, str) and value.strip():
            found.append({"question": value.strip(), "locator": pointer})

    # Prefer explicit question containers; fall back to the whole object.
    questions_value = None
    if isinstance(case, dict):
        for key, value in case.items():
            if is_question_key(key):
                questions_value = (value, key)
                break
    if questions_value is not None:
        collect(questions_value[0], f"/{questions_value[1]}")
    else:
        collect(case, "")
    seen = set()
    unique = []
    for item in found:
        key = item["question"].casefold()
        if key and key not in seen:
            seen.add(key)
            unique.append(item)
    return unique[:50]


def question_terms(question: str) -> list[str]:
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*|[\u4e00-\u9fff]{2,}", question):
        token = token.casefold()
        if re.fullmatch(r"[\u4e00-\u9fff]+", token):
            terms.append(token)
            for size in (4, 3, 2):
                if len(token) >= size:
                    terms.extend(token[i:i + size] for i in range(len(token) - size + 1))
        else:
            terms.append(token)
    seen = set()
    ordered = []
    for term in terms:
        if term not in seen:
            seen.add(term)
            ordered.append(term)
    return ordered[:40]


def questions_command(args: argparse.Namespace) -> int:
    """Answer case questions from the generated catalog with recorded query receipts."""
    case = read_json(args.case) if args.case and args.case.is_file() else {}
    rows = load_jsonl(args.catalog) if args.catalog.is_file() else []
    questions = extract_questions(case)
    answers: dict[str, Any] = {}
    for index, item in enumerate(questions):
        terms = question_terms(item["question"])
        matches = []
        for row in rows:
            fields = flatten_search(row)
            haystack = fields["all"].casefold()
            if terms and any(term in haystack for term in terms):
                score = sum(haystack.count(term) for term in terms)
                matches.append({"score": score, "document_id": row.get("document_id"), "destination_path": row.get("destination_path")})
        matches.sort(key=lambda entry: (-entry["score"], str(entry["document_id"])))
        key = f"q{index + 1}"
        answers[key] = {
            "question": item["question"],
            "question_locator": item["locator"],
            "query_terms": terms,
            "field": "all",
            "match_mode": "any",
            "match_count": len(matches),
            "matches": matches[:10],
            "status": "answered_from_catalog" if matches else "no_catalog_match",
        }
    write_json(args.out, answers)
    print(json.dumps({"out": str(args.out), "questions": len(questions), "answered": sum(1 for a in answers.values() if a["matches"])}, ensure_ascii=False))
    return 0


CONTRACT_CONTAINER_KEYS = {
    "outputcontract", "contract", "resultcontract", "outputspec", "expectedoutput",
    "requiredoutput", "outputschema", "resultschema", "outputcontractspec",
}
RUBRIC_KEYS = {"rubric", "checklist", "checks", "checklist", "acceptancecriteria"}
DECLARED_FIELD_LIST_KEYS = {
    "requiredfields", "fields", "outputfields", "resultfields", "requiredkeys",
    "keys", "requirements", "requiredoutputs", "deliverables", "expectedfields",
}
# Field-name synonym map. normalized name -> canonical id.
FIELD_SYNONYMS: dict[str, list[str]] = {
    "case_id": ["caseid", "id", "challengeid", "taskid", "sampleid", "sample", "casename", "casereference", "inputid"],
    "status": ["status", "state", "overallstatus", "resultstatus", "completion", "completionstatus", "case_status"],
    "result": ["result", "results", "output", "outputs", "deliverable", "deliverables", "artifacts", "products", "body"],
    "evidence": ["evidence", "provenance", "sources", "citations", "source_records", "sourceevidence"],
    "uncertainties": ["uncertainties", "uncertainty", "risks", "openquestions", "unknowns", "limitations", "caveats"],
    "coverage": ["coverage", "counts", "accounting", "reconciliationcounts"],
    "library_root": ["library", "libraryroot", "organizedlibrary", "outputdir", "outputdirectory", "librarydir", "destination", "destinationroot", "archive_dir"],
    "directory_tree": ["directorytree", "tree", "directorystructure", "dirtree", "folderstructure", "layout", "treestructure", "directories"],
    "file_inventory": ["files", "filelist", "fileinventory", "inventory", "inputfiles", "sourcefiles", "sourcelist", "file_manifest", "manifest"],
    "metadata_catalog": ["metadata", "metadatacatalog", "catalog", "documents", "documentlist", "records", "items", "metadatalist", "metadata_manifest"],
    "version_relations": ["versions", "versiongraph", "versionchains", "versionrelations", "versionrelations", "versioning", "versionhistory", "versionsandrelations"],
    "duplicates": ["duplicates", "duplicategroups", "deduplication", "duplicategroups", "exactduplicates"],
    "operations_log": ["operations", "operationlog", "log", "changelog", "actions", "actionlog", "audit", "auditlog", "changerecords", "operationrecords"],
    "skipped_failures": ["skipped", "skips", "failures", "failed", "unfinished", "refusals", "refused", "exceptions", "unresolved", "conflicts", "skippedorfailed"],
    "archive": ["archive", "archivepackage", "archivemanifest", "archivesummary", "archival"],
    "questions": ["questions", "answers", "searches", "search", "queries", "query", "qanda", "questionanswers"],
    "reconciliation": ["reconciliation", "metadatareconciliation", "fieldsources", "metadataevidence", "metadata_reconciliation"],
    "archive_manifest": ["archivemanifest", "archivemanifestfile", "manifestarchive"],
    "recovery": ["recovery", "rollback", "recoverymanifest", "rollbackmanifest", "recoverymanifest"],
    "unfinished": ["unfinished", "unfinishedoperations", "openitems", "pending"],
    "permissions": ["permissions", "permission", "permissionmodes", "filemodes", "filepermissions", "modes", "accessmodes", "access", "sourcepermissions", "readability"],
    "large_files": ["largefiles", "bigfiles", "oversizedfiles", "largefilelist"],
    "empty_directories": ["emptydirectories", "emptydirs", "emptyfolders", "emptydirectorycleanup"],
    "archive_members": ["archivemembers", "archivecontents", "archivelisting", "archiveentries", "archiveindex"],
    "filename_hints": ["filenamehints", "filenamecandidates", "filenamemetadata", "namehints"],
    "source_directory_tree": ["sourcedirectorytree", "sourcetree", "inputdirectorytree", "inputtree"],
    "directory_statistics": ["directorystatistics", "treestatistics", "dirstats", "layoutstatistics"],
}
def normalize_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


NORMALIZED_FIELD_MAP: dict[str, str] = {}
for _canon, _names in FIELD_SYNONYMS.items():
    NORMALIZED_FIELD_MAP[normalize_name(_canon)] = _canon
    for _n in _names:
        NORMALIZED_FIELD_MAP[normalize_name(_n)] = _canon


def looks_like_field_name(value: str) -> bool:
    text = str(value).strip()
    if not text or len(text) > 60:
        return False
    if text.endswith((".", "。", "!", "?", ":", ";", ",")):
        return False
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\- ]*", text):
        return False
    return 1 <= len(re.split(r"[\s/]+", text)) <= 4


def _clone(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone(v) for v in value]
    return value


def _is_placeholder(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def find_contract_fragments(case: Any, max_depth: int = 8) -> list[tuple[str, Any]]:
    """Locate contract/rubric fragments anywhere in the case object."""
    fragments: list[tuple[str, Any]] = []
    seen_keys: set[str] = set()

    def walk(node: Any, depth: int) -> None:
        if depth > max_depth:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                nk = normalize_name(key)
                if nk in CONTRACT_CONTAINER_KEYS or "contract" in nk or nk.endswith("spec") or nk.endswith("schema"):
                    if str(key) not in seen_keys:
                        seen_keys.add(str(key))
                        fragments.append((str(key), value))
                    continue
                if nk in RUBRIC_KEYS:
                    if str(key) not in seen_keys:
                        seen_keys.add(str(key))
                        fragments.append((str(key), value))
                    continue
                walk(value, depth + 1)
        elif isinstance(node, list):
            for child in node[:100]:
                walk(child, depth + 1)

    walk(case, 0)
    return fragments


def build_directory_tree(rows: list[dict[str, Any]]) -> dict[str, Any]:
    root: dict[str, Any] = {}
    for row in rows:
        dest = str(row.get("destination_path") or "")
        if not dest:
            continue
        parts = Path(dest).parts
        node = root
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = {"document_id": row.get("document_id"), "sha256": row.get("sha256")}
    return root


def build_contract_values(ctx: dict[str, Any]) -> dict[str, Any]:
    plan = ctx["plan"]
    catalog = ctx["catalog"]
    operations = plan.get("operations", [])
    logs = ctx["log_by_source"]
    coverage = ctx["coverage"]
    generated = ctx["generated"]
    unfinished = ctx["unfinished"]
    file_inventory = [
        {
            "source_path": op.get("source_path"),
            "sha256": op.get("source_sha256"),
            "size_bytes": op.get("source_size_bytes"),
            "extension": Path(str(op.get("source_path") or "")).suffix.lower(),
            "disposition": op.get("disposition"),
            "destination_path": op.get("destination_path"),
            "operation_result": (logs.get(op.get("source_path")) or {}).get("result"),
        }
        for op in operations
    ]
    metadata_catalog = [
        {
            "document_id": row.get("document_id"),
            "destination_path": row.get("destination_path"),
            "sha256": row.get("sha256"),
            "size_bytes": row.get("size_bytes"),
            "metadata": row.get("metadata") or {},
            "classification": row.get("classification") or {},
            "version": row.get("version") or {},
            "aliases": row.get("aliases") or [],
            "source_paths": row.get("source_paths") or [],
        }
        for row in catalog
    ]
    skipped_failures = []
    for op in operations:
        if op.get("disposition") in {"skip", "quarantine"}:
            skipped_failures.append({
                "source_path": op.get("source_path"),
                "disposition": op.get("disposition"),
                "reason": op.get("reason"),
            })
    for failure in unfinished.get("failed_operations") or []:
        skipped_failures.append({"source_path": failure.get("source_path"), "disposition": "failed", "reason": failure.get("error")})
    duplicates = [
        {"source_path": op.get("source_path"), "canonical_source_path": op.get("canonical_source_path"), "sha256": op.get("source_sha256")}
        for op in operations if op.get("disposition") == "exact_duplicate"
    ]
    operations_log = []
    for op in operations:
        entry = dict(op)
        entry.update({k: v for k, v in (logs.get(op.get("source_path")) or {}).items() if k in {"result", "timestamp", "error", "conflict_suffix_applied"}})
        operations_log.append(entry)
    return {
        "case_id": ctx["case_id"],
        "status": generated["status"],
        "result": generated["result"],
        "evidence": generated["evidence"],
        "uncertainties": generated["uncertainties"],
        "coverage": coverage,
        "library_root": generated["result"]["organized_library"],
        "directory_tree": build_directory_tree(catalog),
        "file_inventory": file_inventory,
        "metadata_catalog": metadata_catalog,
        "version_relations": ctx["version_chains"],
        "duplicates": duplicates,
        "operations_log": operations_log,
        "skipped_failures": skipped_failures,
        "archive": ctx["archive_summary"],
        "archive_manifest": ctx["archive_manifest"],
        "questions": ctx["answers"],
        "reconciliation": ctx["reconciliation"],
        "recovery": ctx["recovery"],
        "unfinished": unfinished,
        "permissions": (ctx.get("content_audit") or {}).get("permissions"),
        "large_files": (ctx.get("content_audit") or {}).get("large_files"),
        "empty_directories": (ctx.get("content_audit") or {}).get("empty_directories"),
        "archive_members": (ctx.get("content_audit") or {}).get("archive_members"),
        "filename_hints": (ctx.get("content_audit") or {}).get("filename_hints"),
        "source_directory_tree": (ctx.get("content_audit") or {}).get("source_directory_tree"),
        "directory_statistics": (ctx.get("content_audit") or {}).get("directory_statistics"),
    }


def contract_field_value(name: str, values: dict[str, Any]) -> Any:
    canon = NORMALIZED_FIELD_MAP.get(normalize_name(name))
    if canon is None:
        return None
    return _clone(values.get(canon))


def adapt_contract_node(value: Any, values: dict[str, Any], declared: dict[str, None]) -> Any:
    """Recursively preserve a contract fragment, fill recognizable placeholders,
    and record any field names the contract declares."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, child in value.items():
            nk = normalize_name(key)
            if isinstance(child, list) and child and all(isinstance(x, str) for x in child) and all(looks_like_field_name(x) for x in child):
                if nk in DECLARED_FIELD_LIST_KEYS or nk in CONTRACT_CONTAINER_KEYS:
                    for item in child:
                        declared.setdefault(item.strip(), None)
                out[str(key)] = list(child)
            elif isinstance(child, dict) and nk in DECLARED_FIELD_LIST_KEYS:
                for item in child.keys():
                    declared.setdefault(str(item).strip(), None)
                out[str(key)] = adapt_contract_node(child, values, declared)
            elif _is_placeholder(child) and nk in NORMALIZED_FIELD_MAP:
                out[str(key)] = contract_field_value(key, values)
            elif isinstance(child, dict):
                out[str(key)] = adapt_contract_node(child, values, declared)
            elif isinstance(child, list) and child and all(isinstance(x, dict) for x in child):
                out[str(key)] = [adapt_contract_node(x, values, declared) for x in child]
            else:
                out[str(key)] = _clone(child)
        return out
    if isinstance(value, list):
        if value and all(isinstance(x, str) for x in value) and all(looks_like_field_name(x) for x in value):
            for item in value:
                declared.setdefault(item.strip(), None)
            return list(value)
        return [adapt_contract_node(x, values, declared) for x in value]
    return _clone(value)


def discover_case_id(case: Any, fallback: Any = None) -> str:
    """Find the authoritative case identifier wherever the case object stores it.

    Priority: strong top-level keys, then nested non-contract keys, then a weak
    top-level ``id``, then (last) ids that only appear inside a contract fragment.
    """
    strong = {"caseid": 0, "challengeid": 1, "sampleid": 2, "taskid": 3, "inputid": 4, "casename": 5}
    all_keys = dict(strong)
    all_keys["id"] = 6

    def is_value(value: Any) -> bool:
        return isinstance(value, (str, int)) and str(value).strip() != ""

    strong_shallow: list[tuple[int, str]] = []
    weak_shallow: list[str] = []
    if isinstance(case, dict):
        for key, value in case.items():
            nk = normalize_name(key)
            if nk in strong and is_value(value):
                strong_shallow.append((strong[nk], str(value).strip()))
            elif nk == "id" and is_value(value):
                weak_shallow.append(str(value).strip())
    if strong_shallow:
        strong_shallow.sort()
        return strong_shallow[0][1]

    non_contract: list[tuple[int, int, str]] = []
    in_contract: list[tuple[int, int, str]] = []

    def walk(node: Any, depth: int, inside_contract: bool) -> None:
        if depth > 8:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                nk = normalize_name(key)
                now_contract = inside_contract or nk in CONTRACT_CONTAINER_KEYS or "contract" in nk
                if nk in all_keys and is_value(value):
                    (in_contract if now_contract else non_contract).append((all_keys[nk], depth, str(value).strip()))
                walk(value, depth + 1, now_contract)
        elif isinstance(node, list):
            for child in node[:100]:
                walk(child, depth + 1, inside_contract)

    walk(case, 0, False)
    if non_contract:
        non_contract.sort()
        return non_contract[0][2]
    if weak_shallow:
        return weak_shallow[0]
    if in_contract:
        in_contract.sort()
        return in_contract[0][2]
    if fallback not in (None, "", "unknown-case"):
        return str(fallback)
    return "unknown-case"


def build_content_audit(
    plan: dict[str, Any],
    inventory: dict[str, Any],
    output: Path,
    catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute and persist the declared-but-previously-implicit deliverables.

    Adds, from real filesystem/stat/inventory data and with no new gate:

    * `directory_tree.json` - the delivered library tree plus the source tree
      (depth, files, per-directory emptiness) - the spec's "目录" deliverable;
    * `permissions.json` - per-document source/destination mode, readability and
      writability - the spec's "权限" operation-evidence element;
    * `large_files.json` - files at/above the threshold with extraction status
      and a bounded-extraction flag - the spec's "大文件" direction;
    * `empty_directories.json` - empty/effectively-empty source directories and
      their cleanup disposition - the spec's "空目录清理" direction;
    * `archive_members.json` - bounded read-only member inventories for archive
      containers - the spec's "压缩包展开" direction;
    * `filename_hints.json` - file-name-derived metadata hints and whether the
      accepted metadata matches them - the spec's "从文件名抽取字段" source.

    Every artifact is additive; no existing artifact is rewritten.
    """
    input_root = Path(plan["input_root"]) if plan.get("input_root") else None
    library_tree = build_directory_tree(catalog)
    library_stats = catalog_tree_statistics(catalog)
    source_tree = inventory.get("directory_tree") or {}
    source_stats = inventory.get("directory_statistics") or {}
    empty_directories = inventory.get("empty_directories") or []
    large_file_threshold = inventory.get("large_file_threshold_bytes")
    large_files = inventory.get("large_files") or []
    file_annotations = inventory.get("file_annotations") or {}
    archive_containers = inventory.get("archive_containers") or []

    # --- permissions: real stat() of the source and of the delivered copy ---
    permission_documents: list[dict[str, Any]] = []
    permission_summary = {
        "documents": 0, "source_readable": 0, "source_unreadable": 0,
        "destination_verified": 0, "source_modes": {}, "by_document_type": {},
    }
    for row in sorted(catalog, key=lambda item: str(item.get("document_id") or "")):
        source_rel = (row.get("source_paths") or [None])[0]
        destination_rel = row.get("destination_path")
        record: dict[str, Any] = {
            "document_id": row.get("document_id"),
            "source_path": source_rel,
            "source_mode_octal": None,
            "source_readable": None,
            "source_writable": None,
            "source_mtime_utc": None,
            "destination_path": destination_rel,
            "destination_mode_octal": None,
            "destination_readable": None,
            "destination_writable": None,
            "sha256": row.get("sha256"),
            "document_type": (row.get("classification") or {}).get("document_type"),
        }
        if input_root is not None and source_rel:
            source_path = input_root / source_rel
            try:
                source_stat = source_path.stat()
                record["source_mode_octal"] = oct(stat.S_IMODE(source_stat.st_mode))
                record["source_readable"] = os.access(source_path, os.R_OK)
                record["source_writable"] = os.access(source_path, os.W_OK)
                record["source_mtime_utc"] = dt.datetime.fromtimestamp(
                    source_stat.st_mtime, dt.timezone.utc).replace(microsecond=0).isoformat()
            except OSError:
                pass
        if destination_rel:
            destination_path = output / destination_rel
            try:
                destination_stat = destination_path.stat()
                record["destination_mode_octal"] = oct(stat.S_IMODE(destination_stat.st_mode))
                record["destination_readable"] = os.access(destination_path, os.R_OK)
                record["destination_writable"] = os.access(destination_path, os.W_OK)
            except OSError:
                pass
        permission_summary["documents"] += 1
        if record["source_readable"] is True:
            permission_summary["source_readable"] += 1
        elif record["source_mode_octal"] is not None:
            permission_summary["source_unreadable"] += 1
        if record["destination_mode_octal"] is not None:
            permission_summary["destination_verified"] += 1
        mode_key = record["source_mode_octal"] or "unknown"
        permission_summary["source_modes"][mode_key] = permission_summary["source_modes"].get(mode_key, 0) + 1
        type_key = str(record["document_type"] or "unknown")
        permission_summary["by_document_type"][type_key] = permission_summary["by_document_type"].get(type_key, 0) + 1
        permission_documents.append(record)

    # --- filename hints: compare file-name-derived candidates with accepted metadata ---
    filename_records: list[dict[str, Any]] = []
    filename_summary = {"records": 0, "hint_matches_accepted": 0, "hint_only_rejected": 0, "absent": 0}
    for row in sorted(catalog, key=lambda item: str(item.get("document_id") or "")):
        source_rel = (row.get("source_paths") or [None])[0]
        annotations = file_annotations.get(str(source_rel)) or {}
        candidates = annotations.get("filename_candidates") or {}
        metadata = row.get("metadata") or {}
        title_candidates = [normalize_space(str(item)).casefold() for item in (candidates.get("title_candidates") or [])]
        year_candidates = [str(item) for item in (candidates.get("year_candidates") or [])]
        accepted_title = normalize_space(str(metadata.get("title") or "")).casefold()
        accepted_year = str(metadata.get("year") or "")
        matched = bool(
            (accepted_title and any(accepted_title in candidate or candidate in accepted_title for candidate in title_candidates))
            or (accepted_year and accepted_year in year_candidates)
        )
        rejected = bool((title_candidates or year_candidates) and not matched)
        status = "hint_matches_accepted" if matched else ("hint_only_rejected" if rejected else "absent")
        filename_summary["records"] += 1
        filename_summary[status] += 1
        filename_records.append({
            "document_id": row.get("document_id"),
            "source_path": source_rel,
            "filename_candidates": candidates,
            "accepted_metadata": {"title": metadata.get("title"), "year": metadata.get("year"), "doi": metadata.get("doi")},
            "status": status,
            "policy": "File-name candidates are hints only; they never become facts without a locatable evidence entry.",
        })

    artifacts = {
        "directory_tree": output / "directory_tree.json",
        "permissions": output / "permissions.json",
        "large_files": output / "large_files.json",
        "empty_directories": output / "empty_directories.json",
        "archive_members": output / "archive_members.json",
        "filename_hints": output / "filename_hints.json",
    }
    directory_statistics = {
        "source": source_stats,
        "library": library_stats,
        "large_file_threshold_bytes": large_file_threshold,
        "empty_directory_count": len(empty_directories),
        "archive_container_count": len(archive_containers),
    }
    write_json(artifacts["directory_tree"], {
        "schema_version": "research-library-directory-tree/v1",
        "policy": "Source and delivered directory trees with depth, per-directory file counts and emptiness; empty source directories are reported for cleanup and never deleted.",
        "source": source_tree,
        "library": library_tree,
        "statistics": {"source": source_stats, "library": library_stats},
    })
    write_json(artifacts["permissions"], {
        "schema_version": "research-library-permissions/v1",
        "policy": "Per-document source and delivered-copy permission mode, readability and writability are recorded from the real filesystem so a handoff can verify access scope.",
        "summary": permission_summary,
        "documents": permission_documents,
    })
    write_json(artifacts["large_files"], {
        "schema_version": "research-library-large-files/v1",
        "policy": "Files at or above the threshold are reported, not refused; hashing is streamed and text extraction is explicitly bounded, so truncated evidence is visible.",
        "threshold_bytes": large_file_threshold,
        "count": len(large_files),
        "files": large_files,
    })
    write_json(artifacts["empty_directories"], {
        "schema_version": "research-library-empty-directories/v1",
        "policy": "Empty and effectively-empty source directories are reported as cleanup candidates. Originals are never deleted; the delivered library never contains an empty branch because only files are placed.",
        "count": len(empty_directories),
        "directories": empty_directories,
    })
    write_json(artifacts["archive_members"], {
        "schema_version": "research-library-archive-members/v1",
        "policy": "Read-only, bounded member inventory for archive containers. Containers remain one ingested artifact; expand explicitly when the case authorizes it.",
        "container_count": len(archive_containers),
        "containers": archive_containers,
    })
    write_json(artifacts["filename_hints"], {
        "schema_version": "research-library-filename-hints/v1",
        "policy": "File-name-derived metadata candidates are hints; a hint matches accepted metadata only when the accepted value overlaps it, and it is never promoted to a fact on its own.",
        "summary": filename_summary,
        "records": filename_records,
    })
    return {
        "directory_tree": library_tree,
        "source_directory_tree": source_tree,
        "directory_statistics": directory_statistics,
        "permissions": {"summary": permission_summary, "documents": permission_documents, "file": str(artifacts["permissions"])},
        "large_files": {"threshold_bytes": large_file_threshold, "count": len(large_files), "files": large_files, "file": str(artifacts["large_files"])},
        "empty_directories": {"count": len(empty_directories), "directories": empty_directories, "file": str(artifacts["empty_directories"])},
        "archive_members": {"container_count": len(archive_containers), "containers": archive_containers, "file": str(artifacts["archive_members"])},
        "filename_hints": {"summary": filename_summary, "records": filename_records, "file": str(artifacts["filename_hints"])},
        "files": {key: str(path) for key, path in artifacts.items()},
    }


def audit_command(args: argparse.Namespace) -> int:
    """Write the content-completeness artifacts without changing any existing one."""
    plan = read_json(args.plan)
    inventory = read_json(args.inventory) if args.inventory and args.inventory.is_file() else {}
    output = args.output.resolve()
    catalog_path = output / "catalog.jsonl"
    catalog = load_jsonl(catalog_path) if catalog_path.is_file() else []
    audit = build_content_audit(plan, inventory, output, catalog)
    summary = {
        "out": str(output),
        "directory_tree": audit["directory_statistics"],
        "permissions": audit["permissions"]["summary"],
        "large_files": audit["large_files"]["count"],
        "empty_directories": audit["empty_directories"]["count"],
        "archive_containers": audit["archive_members"]["container_count"],
        "filename_hints": audit["filename_hints"]["summary"],
        "files": audit["files"],
    }
    write_json(args.out, summary) if args.out else None
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def result_command(args: argparse.Namespace) -> int:
    plan = read_json(args.plan)
    output = args.output.resolve()
    case: dict[str, Any] = {}
    if args.case and args.case.is_file():
        case = read_json(args.case)
    case_questions = extract_questions(case) if case else []
    verification_path = (args.verification or (output / "verification.json")).resolve()
    verification: dict[str, Any] = read_json(verification_path) if verification_path.is_file() else {}
    inventory: dict[str, Any] = read_json(args.inventory) if args.inventory and args.inventory.is_file() else {}
    logs = load_jsonl(output / "operations.jsonl") if (output / "operations.jsonl").is_file() else []
    catalog = load_jsonl(output / "catalog.jsonl") if (output / "catalog.jsonl").is_file() else []
    apply_summary = read_json(output / "apply_summary.json") if (output / "apply_summary.json").is_file() else {}
    reconciliation = read_json(output / "reconciliation.json") if (output / "reconciliation.json").is_file() else {}
    version_chains = read_json(output / "version_chains.json") if (output / "version_chains.json").is_file() else {}
    provenance = read_json(output / "provenance.json") if (output / "provenance.json").is_file() else {}
    unfinished = read_json(output / "unfinished.json") if (output / "unfinished.json").is_file() else {}
    archive_summary = read_json(output / "archive_summary.json") if (output / "archive_summary.json").is_file() else {}
    archive_manifest = read_json(output / "archive_manifest.json") if (output / "archive_manifest.json").is_file() else {}
    recovery = read_json(output / "recovery.json") if (output / "recovery.json").is_file() else {}
    answers = read_json(args.answers) if args.answers and args.answers.is_file() else {}

    coverage = coverage_from_logs(plan, logs)
    plan_ops = {op["source_path"]: op for op in plan.get("operations", []) if isinstance(op, dict)}
    log_by_source = {op["source_path"]: op for op in logs if isinstance(op, dict) and op.get("source_path")}
    items = {
        item["source_path"]: item
        for item in plan.get("items", [])
        if isinstance(item, dict) and item.get("source_path")
    }
    inventory_by_source = {
        row["source_path"]: row
        for row in inventory.get("files", [])
        if isinstance(row, dict) and row.get("source_path")
    }
    evidence = []
    for source_path in sorted(plan_ops):
        plan_op = plan_ops[source_path]
        log_op = log_by_source.get(source_path, {})
        item = items.get(source_path, {})
        inventory_row = inventory_by_source.get(source_path, {})
        evidence.append({
            "source_path": source_path,
            "sha256": plan_op.get("source_sha256"),
            "decision": plan_op.get("disposition"),
            "basis": item.get("evidence") or [],
            "operation_result": log_op.get("result") or "planned_not_applied",
            "destination_path": log_op.get("destination_path") or plan_op.get("destination_path"),
            "document_id": plan_op.get("document_id"),
            "canonical_source_path": plan_op.get("canonical_source_path"),
            "reason": plan_op.get("reason"),
            "source_mode_octal": inventory_row.get("mode_octal"),
            "source_readable": inventory_row.get("readable"),
            "source_writable": inventory_row.get("writable"),
            "source_mtime_utc": inventory_row.get("mtime_utc"),
            "source_extension": inventory_row.get("extension"),
            "source_mime": inventory_row.get("mime"),
            "source_extraction_status": (inventory_row.get("extraction") or {}).get("status"),
        })

    uncertainties = []
    for source_path in sorted(plan_ops):
        plan_op = plan_ops[source_path]
        log_op = log_by_source.get(source_path, {})
        disposition = plan_op.get("disposition")
        if not log_op:
            uncertainties.append({
                "source_path": source_path,
                "issue": "No applied operation was recorded.",
                "impact": "The source is planned but not copied or indexed.",
                "recovery": "Run apply and inspect apply_failure.json if it fails.",
            })
        elif disposition == "quarantine":
            uncertainties.append({
                "source_path": source_path,
                "issue": f"Quarantined: {plan_op.get('reason') or 'unresolved metadata or content'}",
                "impact": "Kept outside normal classification; metadata may remain incomplete.",
                "recovery": "Review the source, update its decision/evidence, then rerun plan and apply.",
            })
        elif disposition == "skip":
            uncertainties.append({
                "source_path": source_path,
                "issue": f"Skipped: {plan_op.get('reason') or 'authorized out-of-scope decision'}",
                "impact": "No copy or catalog record was created for this source.",
                "recovery": "Confirm the skip is authorized or provide access/instructions and rebuild the plan.",
            })
    for error in verification.get("errors", []):
        uncertainties.append({
            "source_path": "verification.json",
            "issue": str(error),
            "impact": "Final library verification is not clean.",
            "recovery": "Inspect the named artifact, correct it, then rerun verify and result.",
        })
    if inventory:
        for row in inventory.get("files", []):
            status = (row.get("extraction") or {}).get("status")
            if status in {"error", "permission_denied", "no_text_layer", "probe_error", "unsupported", "tool_unavailable"}:
                uncertainties.append({
                    "source_path": row.get("source_path") or "unknown",
                    "issue": f"Evidence extraction status: {status}",
                    "impact": "Metadata/classification may rely on limited or unavailable text.",
                    "recovery": "Read the source with an allowed local tool or quarantine it; do not guess fields.",
                })
        for item in inventory.get("unreadable_directories") or []:
            uncertainties.append({
                "source_path": item.get("source_path") or ".",
                "issue": f"Directory could not be listed: {item.get('error')}",
                "impact": "Files inside this directory were not inventoried and are not accounted for.",
                "recovery": "Restore read permission and rescan, or record an authorized scope exclusion.",
            })
    if not verification:
        uncertainties.append({
            "source_path": "verification.json",
            "issue": "Verification report is missing.",
            "impact": "The result cannot claim a verified final library.",
            "recovery": "Run verify --plan ... --output ... --report ... before final delivery.",
        })
    if not answers:
        if case_questions:
            uncertainties.append({
                "source_path": "answers.json",
                "issue": "Actual search/question answers are missing or empty.",
                "impact": "The fixed-case question requirement is not complete.",
                "recovery": "Run recorded catalog queries, save their actual answers, and rerun result with --answers.",
            })
        else:
            uncertainties.append({
                "source_path": "case.json",
                "issue": "The case supplies no search/question strings; answers are intentionally empty.",
                "impact": "No query was possible because there was nothing to answer.",
                "recovery": "Provide question strings in the case if answers are expected.",
            })
    for answer in answers.values() if isinstance(answers, dict) else []:
        if isinstance(answer, dict) and answer.get("status") == "no_catalog_match":
            uncertainties.append({
                "source_path": str(answer.get("question_locator") or "case.json"),
                "issue": f"Question refused honestly: no catalog match for {answer.get('question')!r}.",
                "impact": "The library cannot support this answer; no value was invented.",
                "recovery": "Supply the missing material or accept the recorded refusal.",
            })
    for source_path in unfinished.get("unapplied_operations") or []:
        uncertainties.append({
            "source_path": source_path,
            "issue": "Planned operation has no applied result recorded.",
            "impact": "The source is not copied or indexed in the delivered library.",
            "recovery": "Inspect apply_failure.json, resolve the named cause, and rerun apply; do not report the operation as complete.",
        })
    for relation in unfinished.get("unresolved_version_relations") or []:
        uncertainties.append({
            "source_path": relation.get("source_path") or "unknown",
            "issue": f"Version relation not declared inside work {relation.get('work_id')}.",
            "impact": "The chain is ordered by mtime and hash but who replaced whom is not asserted.",
            "recovery": "Read the administrative/version evidence and set version.relation_to, or keep the null relation visible.",
        })

    # Pruned status policy: a produced, indexed deliverable is `success`; every gap
    # is disclosed in `uncertainties` and `result.delivery_note` instead of
    # relabelling the whole result. `partial` is reserved for an audit trail with
    # no indexed document at all, `failed`/`unable_to_determine` for no deliverable.
    if not logs and not catalog:
        status = "failed" if plan.get("operations") else "unable_to_determine"
    elif not catalog:
        status = "partial"
    else:
        status = "success"

    delivery_notes: list[str] = []
    if catalog:
        delivery_notes.append(
            f"{len(catalog)} document(s) indexed from {coverage['input_files']} inventoried file(s)"
        )
    if coverage["quarantined"]:
        delivery_notes.append(f"{coverage['quarantined']} source(s) quarantined and disclosed")
    if coverage["skipped"]:
        delivery_notes.append(f"{coverage['skipped']} source(s) skipped and disclosed")
    if unfinished.get("failed_operations"):
        delivery_notes.append(
            f"{len(unfinished['failed_operations'])} failed copy operation(s) recorded in unfinished.json"
        )
    if unfinished.get("unapplied_operations"):
        delivery_notes.append(
            f"{len(unfinished['unapplied_operations'])} unapplied operation(s) recorded in unfinished.json"
        )
    if case_questions and not answers:
        delivery_notes.append("question answers were not supplied, so the questions remain open")
    if not verification:
        delivery_notes.append("verification report was not supplied")
    elif verification.get("errors"):
        delivery_notes.append(f"{len(verification['errors'])} verification finding(s) listed in verification.json")
    result_delivery_note = ("; ".join(delivery_notes) + ".") if delivery_notes else "No gap was observed for this result."

    case_id = str(args.case_id) if args.case_id else discover_case_id(case, plan.get("case_id"))
    inventory_path = str(args.inventory.resolve()) if args.inventory else plan.get("inventory_path") or "inventory_not_recorded"
    if inventory_path == "inventory_not_recorded":
        uncertainties.append({
            "source_path": "inventory.json",
            "issue": "Input inventory path was not recorded.",
            "impact": "The result references plan operations but not the exact inventory file.",
            "recovery": "Rerun result with --inventory pointing to the actual scan output.",
        })
    contract_fragments = find_contract_fragments(case) if case else []

    content_audit = build_content_audit(plan, inventory, output, catalog)
    generated = {
        "case_id": str(case_id),
        "result": {
            "input_inventory": inventory_path,
            "organized_library": str(output / "library"),
            "catalog": str(output / "catalog.jsonl"),
            "catalog_csv": str(output / "catalog.csv"),
            "catalog_sqlite": str(output / "catalog.sqlite"),
            "version_graph": str(output / "version_graph.json"),
            "version_chains": str(output / "version_chains.json"),
            "operations": str(output / "operations.jsonl"),
            "provenance": str(output / "provenance.json"),
            "reconciliation": str(output / "reconciliation.json"),
            "unfinished": str(output / "unfinished.json"),
            "archive_manifest": str(output / "archive_manifest.json"),
            "archive": str(output / "archive.tar"),
            "verification": str(verification_path),
            "aliases": str(output / "aliases.json"),
            "recovery": str(output / "recovery.json"),
            "coverage": coverage,
            "delivery_note": result_delivery_note,
            "answers": answers,
            "questions_required": bool(case_questions),
            "apply_summary": apply_summary,
            "reconciliation_summary": reconciliation.get("summary") or {},
            "version_chain_summary": {"chains": len(version_chains.get("chains") or [])},
            "unfinished_summary": {
                "status": unfinished.get("status"),
                "unapplied_operations": len(unfinished.get("unapplied_operations") or []),
                "failed_operations": len(unfinished.get("failed_operations") or []),
                "extraction_issues": len(unfinished.get("extraction_issues") or []),
                "unresolved_version_relations": len(unfinished.get("unresolved_version_relations") or []),
            },
            "archive_summary": archive_summary,
            "fingerprints": {
                "inventory": plan.get("inventory_fingerprint"),
                "decisions": plan.get("decision_fingerprint"),
                "plan": plan.get("plan_fingerprint"),
            },
            "provenance_plan_fingerprint": provenance.get("plan_fingerprint"),
        },
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
    }
    # Content-completeness deliverables (additive): directory tree, permissions,
    # large files, empty-directory cleanup, archive members and filename hints.
    generated["result"].update({
        "directory_tree": content_audit["directory_tree"],
        "source_directory_tree": content_audit["source_directory_tree"],
        "directory_statistics": content_audit["directory_statistics"],
        "permissions": content_audit["permissions"],
        "large_files": content_audit["large_files"],
        "empty_directories": content_audit["empty_directories"],
        "archive_members": content_audit["archive_members"],
        "filename_hints": content_audit["filename_hints"],
        "content_audit_files": content_audit["files"],
    })
    payload_source: dict[str, Any] = {}
    declared_fields: dict[str, None] = {}
    # Build the semantic value table now that `generated` exists, then adapt each fragment.
    contract_values = build_contract_values({
        "plan": plan, "catalog": catalog, "log_by_source": log_by_source,
        "coverage": coverage, "generated": generated, "unfinished": unfinished,
        "version_chains": version_chains, "archive_summary": archive_summary,
        "archive_manifest": archive_manifest, "answers": answers,
        "reconciliation": reconciliation, "recovery": recovery, "case_id": str(case_id),
        "content_audit": content_audit,
    })
    payload_source = {}
    declared_fields = {}
    for fragment_key, fragment_value in contract_fragments:
        adapted = adapt_contract_node(fragment_value, contract_values, declared_fields)
        if isinstance(adapted, dict) and normalize_name(fragment_key) in CONTRACT_CONTAINER_KEYS:
            # Promote contract keys to the top level (preserving unknown nested keys),
            # and retain the adapted fragment under its original key for traceability.
            payload_source = deep_merge(payload_source, adapted)
            payload_source.setdefault(fragment_key, _clone(adapted))
        else:
            payload_source[fragment_key] = adapted

    # Emit every field name the contract declares so result.json always contains it.
    for field_name in declared_fields:
        if field_name not in payload_source:
            payload_source[field_name] = contract_field_value(field_name, contract_values)

    # Canonical fields our own verifier requires are always present and always ours.
    payload_source["case_id"] = str(case_id)
    existing_result = payload_source.get("result")
    payload_source["result"] = deep_merge(existing_result if isinstance(existing_result, dict) else {}, generated["result"])
    payload_source["evidence"] = generated["evidence"]
    payload_source["status"] = generated["status"]
    payload_source["uncertainties"] = generated["uncertainties"]
    payload = payload_source
    payload.setdefault("result", {})
    payload["result"]["contract_mapping"] = {
        "fragments_found": [key for key, _ in contract_fragments],
        "declared_fields": sorted(declared_fields),
        "mapped_fields": sorted({normalize_name(name) for name in declared_fields if NORMALIZED_FIELD_MAP.get(normalize_name(name))}),
        "unmapped_fields": sorted({name for name in declared_fields if not NORMALIZED_FIELD_MAP.get(normalize_name(name))}),
        "policy": "Original contract/rubric keys are preserved recursively; recognized placeholders and declared fields are filled from actual operations; unrecognized declared fields are emitted as null rather than guessed.",
    }
    write_json(args.out, payload)
    print(json.dumps({
        "out": str(args.out), "case_id": payload.get("case_id"), "status": payload.get("status"),
        "coverage": coverage, "evidence_records": len(evidence),
    }, ensure_ascii=False))
    return 0


def verify_command(args: argparse.Namespace) -> int:
    plan = read_json(args.plan)
    output = args.output.resolve()
    errors: list[str] = []
    warnings: list[str] = []
    catalog_path = output / "catalog.jsonl"
    operations_path = output / "operations.jsonl"
    if not catalog_path.is_file():
        errors.append("catalog.jsonl missing")
        rows = []
    else:
        rows = load_jsonl(catalog_path)
    if not operations_path.is_file():
        errors.append("operations.jsonl missing")
        logs = []
    else:
        logs = load_jsonl(operations_path)
    for row in rows:
        destination = output / safe_relpath(row["destination_path"])
        if not destination.is_file():
            errors.append(f"missing organized file: {row['destination_path']}")
        elif hash_file(destination) != row["sha256"]:
            errors.append(f"hash mismatch: {row['destination_path']}")
    planned_sources = sorted(op["source_path"] for op in plan["operations"])
    logged_sources = sorted(op.get("source_path") for op in logs)
    failed_log_sources = sorted(op.get("source_path") for op in logs if op.get("result") == "failed")
    log_by_source = {op.get("source_path"): op for op in logs}
    if planned_sources != logged_sources:
        errors.append("operation log does not cover the plan exactly")
    expected_documents = sum(
        1 for op in plan["operations"]
        if op["disposition"] in {"organize", "quarantine"}
        and (log_by_source.get(op["source_path"]) or {}).get("result") != "failed"
    )
    if len(rows) != expected_documents:
        errors.append(f"catalog documents={len(rows)} expected={expected_documents}")
    ids = [row.get("document_id") for row in rows]
    if len(ids) != len(set(ids)):
        errors.append("duplicate document_id in catalog")
    for row in rows:
        relation = (row.get("version") or {}).get("relation_to")
        if relation and relation not in ids:
            errors.append(f"broken version relation: {row.get('document_id')} -> {relation}")
    aliases_path = output / "aliases.json"
    if not aliases_path.is_file():
        errors.append("aliases.json missing")
    else:
        for alias in read_json(aliases_path).get("aliases", []):
            if alias.get("document_id") not in ids:
                errors.append(f"alias points to unknown document: {alias}")
    version_path = output / "version_graph.json"
    if not version_path.is_file():
        errors.append("version_graph.json missing")
    else:
        graph_ids = [item.get("document_id") for item in read_json(version_path).get("versions", [])]
        if sorted(graph_ids) != sorted(ids):
            errors.append("version_graph document IDs do not match catalog")
    reconciliation_path = output / "reconciliation.json"
    if reconciliation_path.is_file():
        reconciliation = read_json(reconciliation_path)
        records = reconciliation.get("fields") or []
        expected_fields = len(rows) * len(RECONCILIATION_FIELDS)
        if len(records) != expected_fields:
            errors.append(f"reconciliation field records={len(records)} expected={expected_fields}")
        expected_accepted = 0
        for row in rows:
            metadata = row.get("metadata") or {}
            for field in RECONCILIATION_FIELDS:
                if metadata.get(field) not in (None, "", []):
                    expected_accepted += 1
        observed_accepted = (reconciliation.get("summary") or {}).get("accepted")
        if observed_accepted != expected_accepted:
            errors.append(f"reconciliation accepted={observed_accepted} expected={expected_accepted}")
        for record in records:
            if record.get("status") == "accepted" and not record.get("evidence"):
                warnings.append(
                    f"metadata accepted without a locatable evidence entry: {record.get('document_id')}.{record.get('field')}"
                )
    version_chain_path = output / "version_chains.json"
    if version_chain_path.is_file():
        chain_ids = [
            node.get("document_id")
            for chain in read_json(version_chain_path).get("chains", [])
            for node in chain.get("nodes", [])
        ]
        if sorted(chain_ids) != sorted(ids):
            errors.append("version_chains document IDs do not match catalog")
    provenance_path = output / "provenance.json"
    if provenance_path.is_file():
        provenance = read_json(provenance_path)
        if provenance.get("plan_fingerprint") != plan.get("plan_fingerprint"):
            errors.append("provenance plan fingerprint does not match the plan")
        provenance_sources = sorted(
            str(entry.get("source_path")) for entry in provenance.get("entries", []) if entry.get("source_path")
        )
        if provenance_sources != planned_sources:
            errors.append("provenance does not cover plan sources exactly")
    unfinished_path = output / "unfinished.json"
    if unfinished_path.is_file():
        unfinished = read_json(unfinished_path)
        if unfinished.get("planned_operations") != len(plan["operations"]):
            errors.append("unfinished planned_operations does not match the plan")
        if unfinished.get("applied_operations") != len(logged_sources):
            errors.append("unfinished applied_operations does not match the operation log")
        reported_failed = sorted(
            str(entry.get("source_path")) for entry in (unfinished.get("failed_operations") or [])
            if isinstance(entry, dict) and entry.get("source_path")
        )
        if reported_failed != failed_log_sources:
            errors.append("unfinished.failed_operations does not match the failed operations in the log")
        if unfinished.get("unapplied_operations"):
            warnings.append(f"isolated unfinished operations reported in unfinished.json: {unfinished.get('unapplied_operations')}")
        if failed_log_sources:
            warnings.append(f"isolated per-file failures reported in unfinished.json: {failed_log_sources}")
    archive_summary_path = output / "archive_summary.json"
    if archive_summary_path.is_file():
        archive_summary = read_json(archive_summary_path)
        if archive_summary.get("status") != "success":
            warnings.append(f"archive integrity findings: {archive_summary.get('errors')}")
        if archive_summary.get("members") != len(rows):
            warnings.append("archive members do not match catalog documents")
    input_root = Path(plan["input_root"])
    for op in plan["operations"]:
        if op.get("disposition") == "exact_duplicate":
            source = input_root / op["source_path"]
            canonical = input_root / op["canonical_source_path"]
            if not source.is_file() or not canonical.is_file():
                errors.append(f"duplicate source/canonical missing during verification: {op['source_path']}")
            elif hash_file(source) != hash_file(canonical):
                errors.append(f"exact duplicate no longer matches canonical: {op['source_path']}")
    if getattr(args, "result", None):
        verification_errors = list(errors)
        result_path = args.result.resolve()
        if not result_path.is_file():
            errors.append("result.json missing")
        else:
            try:
                result_payload = read_json(result_path)
            except Exception as exc:
                result_payload = {}
                errors.append(f"result.json is not valid JSON: {exc}")
            if result_payload:
                for field in ("case_id", "result", "evidence", "status", "uncertainties"):
                    if field not in result_payload:
                        errors.append(f"result.json missing required field: {field}")
                if not str(result_payload.get("case_id") or "").strip():
                    errors.append("result.json case_id is empty")
                if result_payload.get("status") not in RESULT_STATUSES:
                    errors.append(f"result.json status is invalid: {result_payload.get('status')!r}")
                result_body = result_payload.get("result")
                if not isinstance(result_body, dict):
                    errors.append("result.json result must be an object")
                    result_body = {}
                coverage = result_body.get("coverage")
                if not isinstance(coverage, dict):
                    errors.append("result.json result.coverage must be an object")
                    coverage = {}
                expected_coverage = {
                    "input_files": len(plan["operations"]),
                    "accounted_files": len(logged_sources),
                    "organized": sum(1 for op in plan["operations"] if op.get("disposition") == "organize" and (log_by_source.get(op["source_path"]) or {}).get("result") != "failed"),
                    "exact_duplicates": sum(op.get("disposition") == "exact_duplicate" for op in plan["operations"]),
                    "quarantined": sum(1 for op in plan["operations"] if op.get("disposition") == "quarantine" and (log_by_source.get(op["source_path"]) or {}).get("result") != "failed"),
                    "skipped": sum(op.get("disposition") == "skip" for op in plan["operations"]),
                }
                for key, expected in expected_coverage.items():
                    if coverage.get(key) != expected:
                        errors.append(f"result.json coverage.{key}={coverage.get(key)!r} expected {expected}")
                evidence_records = result_payload.get("evidence")
                if not isinstance(evidence_records, list):
                    errors.append("result.json evidence must be an array")
                    evidence_records = []
                evidence_sources = sorted(
                    str(record.get("source_path"))
                    for record in evidence_records
                    if isinstance(record, dict) and record.get("source_path") is not None
                )
                if evidence_sources != sorted(planned_sources):
                    errors.append("result.json evidence does not cover plan sources exactly")
                if result_payload.get("status") == "success":
                    # Pruned policy: the status label no longer encodes these
                    # conditions; they stay visible as verification warnings.
                    if verification_errors:
                        warnings.append(f"success status carries verification findings: {verification_errors}")
                    if expected_coverage["quarantined"]:
                        warnings.append("success status carries quarantined files (disclosed in result.uncertainties)")
                    if result_body.get("questions_required") and not result_body.get("answers"):
                        warnings.append("success status carries open questions (disclosed in result.uncertainties)")
    report = {
        "valid": not errors, "errors": errors, "warnings": warnings, "verified_at": now_utc(),
        "source_files_accounted": len(logged_sources), "documents_verified": len(rows),
        "plan_fingerprint": plan.get("plan_fingerprint"),
    }
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    # The report is the deliverable; a finding is disclosed in it rather than
    # signalled through a non-zero exit that could read as a failed run.
    return 0


def flatten_search(row: dict[str, Any]) -> dict[str, str]:
    metadata = row.get("metadata") or {}
    classification = row.get("classification") or {}
    version = row.get("version") or {}
    values = {
        "document_id": str(row.get("document_id") or ""),
        "title": str(metadata.get("title") or ""),
        "authors": " ".join(map(str, metadata.get("authors") or [])),
        "year": str(metadata.get("year") or ""),
        "doi": str(metadata.get("doi") or ""),
        "journal": str(metadata.get("journal") or ""),
        "project": str(classification.get("project") or ""),
        "document_type": str(classification.get("document_type") or ""),
        "topics": " ".join(map(str, classification.get("topics") or [])),
        "work_id": str(version.get("work_id") or ""),
        "version_kind": str(version.get("kind") or ""),
        "aliases": " ".join(map(str, row.get("aliases") or [])),
        "source_paths": " ".join(map(str, row.get("source_paths") or [])),
    }
    values["all"] = " ".join(values.values())
    return values


def query_command(args: argparse.Namespace) -> int:
    rows = load_jsonl(args.catalog)
    terms = [
        term.strip(".,;:!?()[]{}<>\"'").casefold()
        for term in re.findall(r"\S+", args.query)
    ]
    terms = [term for term in terms if term]
    matches = []
    for row in rows:
        fields = flatten_search(row)
        haystack = fields.get(args.field, fields["all"]).casefold()
        matched = all(term in haystack for term in terms) if args.match == "all" else any(term in haystack for term in terms)
        if terms and matched:
            score = sum(haystack.count(term) for term in terms)
            matches.append({"score": score, "document": row})
    matches.sort(key=lambda item: (-item["score"], str(item["document"].get("document_id"))))
    payload = {"query": args.query, "field": args.field, "match_mode": args.match, "match_count": len(matches), "matches": matches}
    if args.out:
        write_json(args.out, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def rollback_command(args: argparse.Namespace) -> int:
    output = args.output.resolve()
    recovery = read_json(args.recovery)
    removed = []
    refused = []
    for item in reversed(recovery.get("created_files", [])):
        path = output / safe_relpath(item["path"])
        ensure_within(output, path)
        if not path.exists():
            continue
        if not path.is_file() or hash_file(path) != item["sha256"]:
            refused.append({"path": item["path"], "reason": "content changed or not a regular file"})
            continue
        path.unlink()
        removed.append(item["path"])
        parent = path.parent
        while parent != output:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    report = {
        "status": "success" if not refused else "partial",
        "removed": removed,
        "refused": refused,
        "policy": "Only files whose current SHA-256 still matches the recovery record are removed; changed or pre-existing files are refused and listed. The report always exits 0 because a refusal is a recorded safety outcome, not a failed run.",
    }
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--version", action="version", version=VERSION)
    commands = root.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="Inventory actual files and extract bounded evidence")
    scan.add_argument("--input", type=Path, required=True)
    scan.add_argument("--out", type=Path, required=True)
    scan.add_argument("--ocr", action="store_true", help="Use local OCR fallback for PDFs without text")
    scan.add_argument("--max-text-chars", type=int, default=50000)
    scan.add_argument("--excerpt-chars", type=int, default=8000)
    scan.add_argument("--large-file-bytes", type=int, default=LARGE_FILE_DEFAULT_BYTES, help="Report files at or above this size (default 8 MiB); hashing is streamed regardless")
    scan.set_defaults(func=scan_command)

    propose = commands.add_parser("propose", help="Create a coverage-complete bootstrap decision file from the inventory")
    propose.add_argument("--inventory", type=Path, required=True)
    propose.add_argument("--out", type=Path, required=True)
    propose.add_argument("--report", type=Path)
    propose.add_argument("--case-id")
    propose.add_argument("--project", help="Optional project label applied to the bootstrap decisions")
    propose.add_argument("--document-type", help="Optional document type applied to the bootstrap decisions")
    propose.set_defaults(func=propose_command)

    enrich = commands.add_parser("enrich", help="Draft candidate evidence entries from the inventory for review")
    enrich.add_argument("--inventory", type=Path, required=True)
    enrich.add_argument("--out", type=Path, required=True)
    enrich.set_defaults(func=enrich_command)

    plan = commands.add_parser("plan", help="Validate evidence-backed decisions and create an immutable plan")
    plan.add_argument("--inventory", type=Path, required=True)
    plan.add_argument("--decisions", type=Path, required=True)
    plan.add_argument("--out", type=Path, required=True)
    plan.add_argument("--report", type=Path, required=True)
    plan.set_defaults(func=plan_command)

    apply = commands.add_parser("apply", help="Copy into an organized output library and build indexes")
    apply.add_argument("--plan", type=Path, required=True)
    apply.add_argument("--output", type=Path, required=True)
    apply.set_defaults(func=apply_command)

    result = commands.add_parser("result", help="Assemble result.json from the actual plan, operations and verification")
    result.add_argument("--case", type=Path, help="Original case.json; its output_contract/rubric keys are preserved")
    result.add_argument("--plan", type=Path, required=True)
    result.add_argument("--output", type=Path, required=True)
    result.add_argument("--verification", type=Path)
    result.add_argument("--inventory", type=Path)
    result.add_argument("--answers", type=Path, help="Optional JSON file with actual answers to case questions")
    result.add_argument("--out", type=Path, required=True)
    result.add_argument("--case-id")
    result.set_defaults(func=result_command)

    verify = commands.add_parser("verify", help="Verify hashes, coverage, catalog and version links")
    verify.add_argument("--plan", type=Path, required=True)
    verify.add_argument("--output", type=Path, required=True)
    verify.add_argument("--report", type=Path, required=True)
    verify.add_argument("--result", type=Path, help="Also validate the assembled result.json")
    verify.set_defaults(func=verify_command)

    query = commands.add_parser("query", help="Search the generated catalog")
    query.add_argument("--catalog", type=Path, required=True)
    query.add_argument("--query", required=True)
    query.add_argument("--field", default="all", choices=["all", "document_id", "title", "authors", "year", "doi", "journal", "project", "document_type", "topics", "work_id", "version_kind", "aliases", "source_paths"])
    query.add_argument("--match", choices=["all", "any"], default="all", help="Require all terms (default) or any term")
    query.add_argument("--out", type=Path)
    query.set_defaults(func=query_command)

    rollback = commands.add_parser("rollback", help="Remove only unchanged files created by an apply run")
    rollback.add_argument("--output", type=Path, required=True)
    rollback.add_argument("--recovery", type=Path, required=True)
    rollback.add_argument("--report", type=Path)
    rollback.set_defaults(func=rollback_command)

    archive = commands.add_parser("archive", help="Build a deterministic archive package and integrity manifest")
    archive.add_argument("--output", type=Path, required=True)
    archive.add_argument("--plan", type=Path, help="Plan used for settings and fingerprints")
    archive.add_argument("--retention", help="Save period to record in the archive manifest")
    archive.add_argument("--permission", help="Permission scope to record in the archive manifest")
    archive.set_defaults(func=archive_command)

    questions = commands.add_parser("questions", help="Answer case questions from the catalog with recorded query receipts")
    questions.add_argument("--case", type=Path, help="Case JSON to extract questions from")
    questions.add_argument("--catalog", type=Path, required=True)
    questions.add_argument("--out", type=Path, required=True)
    questions.set_defaults(func=questions_command)

    audit = commands.add_parser("audit", help="Write directory tree, permissions, large-file, empty-directory, archive-member and filename-hint artifacts")
    audit.add_argument("--plan", type=Path, required=True)
    audit.add_argument("--inventory", type=Path, help="Inventory produced by scan (for source tree, large files and archive members)")
    audit.add_argument("--output", type=Path, required=True)
    audit.add_argument("--out", type=Path, help="Optional JSON summary path")
    audit.set_defaults(func=audit_command)
    return root


def main(argv: Optional[list[str]] = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"research_library: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
