#!/usr/bin/env python3
"""Transactional organizer for evidence-grounded research libraries.

Standard-library core; optional local tools are used only to extract evidence.
Subcommands: scan, plan, apply, verify, query, rollback.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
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
import tempfile
import unicodedata
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional
from xml.etree import ElementTree as ET

VERSION = "1.1.0"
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
    if suffix in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".bib", ".ris", ".xml", ".html", ".htm", ".tex", ".yaml", ".yml"}:
        try:
            data = path.read_bytes()
            text, encoding = decode_text(data)
            return text[:limit], {"method": "text_read", "status": "ok", "encoding": encoding}
        except Exception as exc:
            return "", {"method": "text_read", "status": "error", "error": str(exc)}
    return "", {"method": "none", "status": "unsupported"}


def scan_command(args: argparse.Namespace) -> int:
    root = args.input.resolve()
    if not root.is_dir():
        raise SystemExit(f"input is not a directory: {root}")
    rows = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix().casefold()):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            rows.append({"source_path": rel, "kind": "symlink", "status": "unsupported_symlink", "target": os.readlink(path)})
            continue
        if not path.is_file():
            continue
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
            "readable": readable,
            "writable": writable,
        }
        if readable:
            text, extraction = extract_text(path, args.max_text_chars, args.ocr)
            row["extraction"] = extraction
            row["text_characters"] = len(text)
            row["text_excerpt"] = text[: args.excerpt_chars]
            row["candidates"] = candidate_evidence(text)
        else:
            row["extraction"] = {"method": "none", "status": "permission_denied"}
            row["text_characters"] = 0
            row["text_excerpt"] = ""
            row["candidates"] = candidate_evidence("")
        rows.append(row)
    directories = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix().casefold()):
        if path.is_symlink() or not path.is_dir():
            continue
        directory_stat = path.stat()
        directories.append({
            "source_path": path.relative_to(root).as_posix(),
            "mode_octal": oct(stat.S_IMODE(directory_stat.st_mode)),
            "readable": os.access(path, os.R_OK),
            "writable": os.access(path, os.W_OK),
        })
    groups: dict[str, list[str]] = {}
    for row in rows:
        if row.get("sha256"):
            groups.setdefault(row["sha256"], []).append(row["source_path"])
    exact = [{"sha256": digest, "source_paths": paths} for digest, paths in sorted(groups.items()) if len(paths) > 1]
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
        "notes": [
            "Metadata candidates are extraction hints, not accepted facts.",
            "A DOI/title/year becomes canonical only through a decision record with evidence.",
            "Text extraction tries UTF-8/UTF-16/GB18030 and records the detected encoding.",
        ],
    }
    payload["inventory_fingerprint"] = hash_bytes(canonical_json({"files": rows, "directories": directories, "exact_duplicate_groups": exact}))
    write_json(args.out, payload)
    print(json.dumps({"files": len(rows), "exact_duplicate_groups": len(exact), "out": str(args.out)}, ensure_ascii=False))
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


def validate_and_plan(inventory: dict[str, Any], decisions: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    inventory_files = {row["source_path"]: row for row in inventory.get("files", [])}
    items = decisions.get("items")
    if not isinstance(items, list):
        return {}, ["decisions.items must be an array"], warnings
    seen: set[str] = set()
    item_by_source: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(items):
        label = f"items[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{label} must be an object")
            continue
        try:
            source_path = safe_relpath(str(item.get("source_path", "")))
        except ValueError as exc:
            errors.append(f"{label}: {exc}")
            continue
        if source_path in seen:
            errors.append(f"duplicate decision for {source_path}")
        seen.add(source_path)
        item_by_source[source_path] = item
        if source_path not in inventory_files:
            errors.append(f"decision references absent source: {source_path}")
        disposition = item.get("disposition")
        if disposition not in DISPOSITIONS:
            errors.append(f"{source_path}: disposition must be one of {sorted(DISPOSITIONS)}")
        if not item.get("reason"):
            errors.append(f"{source_path}: reason is required")
        if disposition in {"organize", "quarantine"}:
            if not item.get("document_id"):
                errors.append(f"{source_path}: document_id is required")
            source = inventory_files.get(source_path)
            if source is not None and not source.get("sha256"):
                errors.append(f"{source_path}: cannot organize without a readable SHA-256; use skip or restore access")
            metadata = item.get("metadata")
            if metadata is None:
                metadata = {}
            if not isinstance(metadata, dict):
                errors.append(f"{source_path}: metadata must be an object")
                metadata = {}
            item["metadata"] = metadata
            authors = metadata.get("authors")
            if authors is None:
                metadata["authors"] = []
            elif isinstance(authors, str):
                metadata["authors"] = [authors]
            elif isinstance(authors, list):
                metadata["authors"] = [str(author) for author in authors]
            else:
                errors.append(f"{source_path}: metadata.authors must be an array")
                metadata["authors"] = []
            year = metadata.get("year")
            if year not in (None, "") and not isinstance(year, (int, str)):
                errors.append(f"{source_path}: metadata.year must be a string or integer")
            doi_value = metadata.get("doi")
            doi = normalize_doi(str(doi_value)) if doi_value not in (None, "") else None
            if doi_value not in (None, "") and not doi:
                errors.append(f"{source_path}: invalid DOI")
            if doi:
                metadata["doi"] = doi
            fields = evidence_fields(item)
            for field in ("title", "authors", "year", "doi", "journal"):
                value = metadata.get(field)
                if value not in (None, "", []):
                    if field not in fields:
                        errors.append(f"{source_path}: metadata.{field} lacks evidence entry")
            version = item.get("version")
            if version is None:
                version = {}
            if not isinstance(version, dict):
                errors.append(f"{source_path}: version must be an object")
                version = {}
            item["version"] = version
            if version.get("kind", "unknown") not in VERSION_KINDS:
                errors.append(f"{source_path}: unsupported version.kind {version.get('kind')!r}")
            if not version.get("work_id"):
                errors.append(f"{source_path}: version.work_id is required")
            classification = item.get("classification")
            if classification is None:
                classification = {}
            if not isinstance(classification, dict):
                errors.append(f"{source_path}: classification must be an object")
                classification = {}
            item["classification"] = classification
            if not classification.get("project") or not classification.get("document_type"):
                errors.append(f"{source_path}: classification.project and document_type are required")
            topics = classification.get("topics")
            if topics is None:
                classification["topics"] = []
            elif isinstance(topics, str):
                classification["topics"] = [topics]
            elif isinstance(topics, list):
                classification["topics"] = [str(topic) for topic in topics]
            else:
                errors.append(f"{source_path}: classification.topics must be an array")
                classification["topics"] = []
            aliases = item.get("aliases")
            if aliases is None:
                item["aliases"] = []
            elif isinstance(aliases, str):
                item["aliases"] = [aliases]
            elif isinstance(aliases, list):
                item["aliases"] = [str(alias) for alias in aliases]
            else:
                errors.append(f"{source_path}: aliases must be an array")
                item["aliases"] = []
        if disposition == "exact_duplicate" and not item.get("canonical_source_path"):
            errors.append(f"{source_path}: exact_duplicate requires canonical_source_path")
    missing = sorted(set(inventory_files) - seen)
    if missing:
        errors.append(f"unaccounted inventory files: {missing}")
    if len(seen) != len(inventory_files):
        warnings.append(f"coverage decisions={len(seen)} inventory={len(inventory_files)}")

    document_ids: dict[str, str] = {}
    for source_path, item in item_by_source.items():
        if item.get("disposition") in {"organize", "quarantine"}:
            doc_id = str(item.get("document_id"))
            if doc_id in document_ids:
                errors.append(f"duplicate document_id {doc_id}: {document_ids[doc_id]} and {source_path}")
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
        if item.get("disposition") == "exact_duplicate" and source_path in inventory_files:
            canonical_raw = item.get("canonical_source_path")
            try:
                canonical = safe_relpath(str(canonical_raw))
            except ValueError as exc:
                errors.append(f"{source_path}: invalid canonical source: {exc}")
                canonical = None
            if canonical is not None:
                item["canonical_source_path"] = canonical
                if canonical not in inventory_files:
                    errors.append(f"{source_path}: canonical source absent: {canonical}")
                elif inventory_files[source_path].get("sha256") != inventory_files[canonical].get("sha256"):
                    errors.append(f"{source_path}: exact_duplicate hash differs from canonical {canonical}")
                elif item_by_source.get(canonical, {}).get("disposition") not in {"organize", "quarantine"}:
                    errors.append(f"{source_path}: canonical source must be organized or quarantined")
        relation = (item.get("version") or {}).get("relation_to")
        if relation:
            if relation not in document_ids:
                errors.append(f"{source_path}: version.relation_to unknown document_id {relation}")
            else:
                target_item = item_by_source[document_ids[relation]]
                if (target_item.get("version") or {}).get("work_id") != (item.get("version") or {}).get("work_id"):
                    errors.append(f"{source_path}: related versions must share version.work_id")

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

    plan = {
        "schema_version": "research-library-plan/v1",
        "tool": {"name": "research_library.py", "version": VERSION},
        "generated_at": now_utc(),
        "case_id": decisions.get("case_id"),
        "input_root": inventory.get("input_root"),
        "inventory_fingerprint": inventory.get("inventory_fingerprint"),
        "settings": settings,
        "operations": operations,
        "items": items,
        "duplicate_sources_by_canonical": duplicate_sources_by_canonical,
        "warnings": warnings,
    }
    plan["decision_fingerprint"] = hash_bytes(canonical_json(decisions))
    plan["plan_fingerprint"] = hash_bytes(canonical_json({"operations": operations, "items": items, "settings": settings}))
    return plan, errors, warnings


def plan_command(args: argparse.Namespace) -> int:
    inventory = read_json(args.inventory)
    decisions = read_json(args.decisions)
    plan, errors, warnings = validate_and_plan(inventory, decisions)
    report = {"valid": not errors, "errors": errors, "warnings": warnings}
    if errors:
        write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    plan["inventory_path"] = str(args.inventory.resolve())
    plan["decisions_path"] = str(args.decisions.resolve())
    write_json(args.out, plan)
    write_json(args.report, report | {"operation_count": len(plan["operations"]), "plan_fingerprint": plan["plan_fingerprint"]})
    print(json.dumps({"valid": True, "operations": len(plan["operations"]), "out": str(args.out)}, ensure_ascii=False))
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
        op = applied[source_path]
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
            if not source.is_file():
                raise RuntimeError(f"source disappeared: {source_path}")
            current_hash = hash_file(source)
            if current_hash != op["source_sha256"]:
                raise RuntimeError(f"source changed since planning: {source_path}")
            destination_rel = safe_relpath(op["destination_path"])
            destination = output_root / destination_rel
            ensure_within(output_root, destination)
            if destination.exists():
                existing_hash = hash_file(destination)
                if existing_hash != current_hash:
                    raise RuntimeError(f"destination conflict with different content: {destination_rel}")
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
            operation_log.append(record)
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
            "status": "success", "documents_indexed": len(rows), "source_files_accounted": len(plan["operations"]),
            "files_created": len(created_files), "managed_created_files": len(cumulative_created), "exact_duplicates_recorded": sum(op["disposition"] == "exact_duplicate" for op in plan["operations"]),
            "skipped": sum(op["disposition"] == "skip" for op in plan["operations"]), "plan_fingerprint": plan["plan_fingerprint"],
        }
        write_json(output_root / "apply_summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except Exception as exc:
        failure = {"status": "failed", "error": str(exc), "created_files": created_files, "operations": operation_log}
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


def result_command(args: argparse.Namespace) -> int:
    plan = read_json(args.plan)
    output = args.output.resolve()
    case: dict[str, Any] = {}
    if args.case and args.case.is_file():
        case = read_json(args.case)
    verification_path = (args.verification or (output / "verification.json")).resolve()
    verification: dict[str, Any] = read_json(verification_path) if verification_path.is_file() else {}
    inventory: dict[str, Any] = read_json(args.inventory) if args.inventory and args.inventory.is_file() else {}
    logs = load_jsonl(output / "operations.jsonl") if (output / "operations.jsonl").is_file() else []
    catalog = load_jsonl(output / "catalog.jsonl") if (output / "catalog.jsonl").is_file() else []
    apply_summary = read_json(output / "apply_summary.json") if (output / "apply_summary.json").is_file() else {}
    answers = read_json(args.answers) if args.answers and args.answers.is_file() else {}

    coverage = coverage_from_logs(plan, logs)
    plan_ops = {op["source_path"]: op for op in plan.get("operations", []) if isinstance(op, dict)}
    log_by_source = {op["source_path"]: op for op in logs if isinstance(op, dict) and op.get("source_path")}
    items = {
        item["source_path"]: item
        for item in plan.get("items", [])
        if isinstance(item, dict) and item.get("source_path")
    }
    evidence = []
    for source_path in sorted(plan_ops):
        plan_op = plan_ops[source_path]
        log_op = log_by_source.get(source_path, {})
        item = items.get(source_path, {})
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
            if status in {"error", "permission_denied", "no_text_layer"}:
                uncertainties.append({
                    "source_path": row.get("source_path") or "unknown",
                    "issue": f"Evidence extraction status: {status}",
                    "impact": "Metadata/classification may rely on limited or unavailable text.",
                    "recovery": "Read the source with an allowed local tool or quarantine it; do not guess fields.",
                })
    if not verification:
        uncertainties.append({
            "source_path": "verification.json",
            "issue": "Verification report is missing.",
            "impact": "The result cannot claim a verified final library.",
            "recovery": "Run verify --plan ... --output ... --report ... before final delivery.",
        })
    if not answers:
        uncertainties.append({
            "source_path": "answers.json",
            "issue": "Actual search/question answers are missing or empty.",
            "impact": "The fixed-case question requirement is not complete.",
            "recovery": "Run recorded catalog queries, save their actual answers, and rerun result with --answers.",
        })

    if not logs:
        status = "failed" if plan.get("operations") else "unable_to_determine"
    elif not verification:
        status = "partial" if catalog else "failed"
    elif not verification.get("valid"):
        status = "partial" if catalog else "failed"
    elif coverage["quarantined"] or not answers:
        status = "partial"
    else:
        status = "success"

    case_id = (
        args.case_id
        or case.get("case_id")
        or case.get("id")
        or case.get("challenge_id")
        or plan.get("case_id")
        or "unknown-case"
    )
    inventory_path = str(args.inventory.resolve()) if args.inventory else plan.get("inventory_path") or "inventory_not_recorded"
    if inventory_path == "inventory_not_recorded":
        uncertainties.append({
            "source_path": "inventory.json",
            "issue": "Input inventory path was not recorded.",
            "impact": "The result references plan operations but not the exact inventory file.",
            "recovery": "Rerun result with --inventory pointing to the actual scan output.",
        })
    contract: dict[str, Any] = {}
    case_contract = case.get("output_contract")
    if isinstance(case_contract, dict):
        contract = deep_merge(contract, case_contract)
    elif case_contract is not None:
        contract["output_contract"] = case_contract
    for key, value in case.items():
        lowered = key.casefold()
        if "rubric" in lowered or "checklist" in lowered or lowered in {"checks", "check_list"}:
            contract.setdefault(key, value)

    generated = {
        "case_id": str(case_id),
        "result": {
            "input_inventory": inventory_path,
            "organized_library": str(output / "library"),
            "catalog": str(output / "catalog.jsonl"),
            "catalog_csv": str(output / "catalog.csv"),
            "catalog_sqlite": str(output / "catalog.sqlite"),
            "version_graph": str(output / "version_graph.json"),
            "operations": str(output / "operations.jsonl"),
            "verification": str(verification_path),
            "aliases": str(output / "aliases.json"),
            "recovery": str(output / "recovery.json"),
            "coverage": coverage,
            "answers": answers,
            "apply_summary": apply_summary,
        },
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
    }
    payload = deep_merge(contract, generated)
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
    if planned_sources != logged_sources:
        errors.append("operation log does not cover the plan exactly")
    expected_documents = sum(op["disposition"] in {"organize", "quarantine"} for op in plan["operations"])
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
                    "organized": sum(op.get("disposition") == "organize" for op in plan["operations"]),
                    "exact_duplicates": sum(op.get("disposition") == "exact_duplicate" for op in plan["operations"]),
                    "quarantined": sum(op.get("disposition") == "quarantine" for op in plan["operations"]),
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
                    if verification_errors:
                        errors.append("result.json status success contradicts verification errors")
                    if expected_coverage["quarantined"]:
                        errors.append("result.json status success contradicts quarantined files")
                    if not result_body.get("answers"):
                        errors.append("result.json status success contradicts missing answers")
    report = {
        "valid": not errors, "errors": errors, "warnings": warnings, "verified_at": now_utc(),
        "source_files_accounted": len(logged_sources), "documents_verified": len(rows),
        "plan_fingerprint": plan.get("plan_fingerprint"),
    }
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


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
    report = {"status": "partial" if refused else "success", "removed": removed, "refused": refused}
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if refused else 0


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
    scan.set_defaults(func=scan_command)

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
