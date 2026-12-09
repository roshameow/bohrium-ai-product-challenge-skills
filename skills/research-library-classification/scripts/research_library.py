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

VERSION = "1.0.0"
DOI_RE = re.compile(r"(?i)\b10\.\d{4,9}/[-._;()/:A-Z0-9]+")
ARXIV_RE = re.compile(r"(?i)\b(?:arXiv\s*:\s*)?(\d{4}\.\d{4,5})(?:v(\d+))?\b")
YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DISPOSITIONS = {"organize", "exact_duplicate", "quarantine", "skip"}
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
    title_candidates = [line for line in lines[:25] if 20 <= len(line) <= 300][:3]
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
    if enable_ocr and shutil.which("pdftoppm") and shutil.which("tesseract"):
        details["method"] = "pdftotext_then_ocr"
        with tempfile.TemporaryDirectory(prefix="library-ocr-") as tmp:
            prefix = str(Path(tmp) / "page")
            code, _, stderr = run_tool(["pdftoppm", "-f", "1", "-l", "3", "-r", "180", "-png", str(path), prefix], 120)
            details["render_exit_code"] = code
            if code == 0:
                pages = []
                for image in sorted(Path(tmp).glob("page-*.png")):
                    code2, stdout2, stderr2 = run_tool(["tesseract", str(image), "stdout", "-l", "eng"], 120)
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
    details["status"] = "no_text_layer" if details.get("status") != "error" else details["status"]
    return "", details


def extract_text(path: Path, limit: int, enable_ocr: bool) -> tuple[str, dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path, limit, enable_ocr)
    if suffix == ".docx":
        return extract_docx(path, limit)
    if suffix in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".bib", ".ris", ".xml", ".html", ".htm", ".tex", ".yaml", ".yml"}:
        try:
            return path.read_text(encoding="utf-8", errors="replace")[:limit], {"method": "text_read", "status": "ok"}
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
        "files": rows,
        "exact_duplicate_groups": exact,
        "notes": [
            "Metadata candidates are extraction hints, not accepted facts.",
            "A DOI/title/year becomes canonical only through a decision record with evidence.",
        ],
    }
    payload["inventory_fingerprint"] = hash_bytes(canonical_json({"files": rows, "exact_duplicate_groups": exact}))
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
    title = slug(metadata.get("title"), f"untitled-{source['sha256'][:8]}", 90)
    author = first_author(metadata)
    version_kind = slug(version.get("kind"), "unknown", 35)
    suffix = source.get("extension") or Path(source["source_path"]).suffix.lower() or ".bin"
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
            metadata = item.get("metadata") or {}
            fields = evidence_fields(item)
            for field in ("title", "authors", "year", "doi", "journal"):
                value = metadata.get(field)
                if value not in (None, "", []):
                    if field not in fields:
                        errors.append(f"{source_path}: metadata.{field} lacks evidence entry")
            doi = normalize_doi(metadata.get("doi"))
            if metadata.get("doi") and not doi:
                errors.append(f"{source_path}: invalid DOI")
            if doi:
                metadata["doi"] = doi
            version = item.get("version") or {}
            if version.get("kind", "unknown") not in VERSION_KINDS:
                errors.append(f"{source_path}: unsupported version.kind {version.get('kind')!r}")
            if not version.get("work_id"):
                errors.append(f"{source_path}: version.work_id is required")
            classification = item.get("classification") or {}
            if not classification.get("project") or not classification.get("document_type"):
                errors.append(f"{source_path}: classification.project and document_type are required")
            if not isinstance(classification.get("topics", []), list):
                errors.append(f"{source_path}: classification.topics must be an array")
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
    for source_path, item in item_by_source.items():
        if item.get("disposition") == "exact_duplicate" and source_path in inventory_files:
            canonical = item.get("canonical_source_path")
            if canonical not in inventory_files:
                errors.append(f"{source_path}: canonical source absent: {canonical}")
            elif inventory_files[source_path].get("sha256") != inventory_files[canonical].get("sha256"):
                errors.append(f"{source_path}: exact_duplicate hash differs from canonical {canonical}")
            elif item_by_source.get(canonical, {}).get("disposition") not in {"organize", "quarantine"}:
                errors.append(f"{source_path}: canonical source must be organized or quarantined")
        relation = (item.get("version") or {}).get("relation_to")
        if relation and relation not in document_ids:
            errors.append(f"{source_path}: version.relation_to unknown document_id {relation}")
        if relation:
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
    terms = [term.casefold() for term in re.findall(r"\S+", args.query)]
    matches = []
    for row in rows:
        fields = flatten_search(row)
        haystack = fields.get(args.field, fields["all"]).casefold()
        if all(term in haystack for term in terms):
            score = sum(haystack.count(term) for term in terms)
            matches.append({"score": score, "document": row})
    matches.sort(key=lambda item: (-item["score"], str(item["document"].get("document_id"))))
    payload = {"query": args.query, "field": args.field, "match_count": len(matches), "matches": matches}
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

    verify = commands.add_parser("verify", help="Verify hashes, coverage, catalog and version links")
    verify.add_argument("--plan", type=Path, required=True)
    verify.add_argument("--output", type=Path, required=True)
    verify.add_argument("--report", type=Path, required=True)
    verify.set_defaults(func=verify_command)

    query = commands.add_parser("query", help="Search the generated catalog")
    query.add_argument("--catalog", type=Path, required=True)
    query.add_argument("--query", required=True)
    query.add_argument("--field", default="all", choices=["all", "document_id", "title", "authors", "year", "doi", "journal", "project", "document_type", "topics", "work_id", "version_kind", "aliases", "source_paths"])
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
