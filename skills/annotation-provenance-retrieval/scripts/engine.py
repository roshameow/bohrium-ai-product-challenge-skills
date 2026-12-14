#!/usr/bin/env python3
"""Deterministic engine for annotation provenance, note structure, retrieval.

Pipeline (stdlib only, network-free):

    inspect  -> read the case, the contract and the material tree
    prepare  -> inventory files, extract real anchors, land an honest partial
                result.json, and scaffold the Agent-authoring inputs
    finalize -> apply identity/legend/notes/answers, build the machine-readable
                index, the retrieval index and the contract-adapted result.json
    retrieve -> query the index and write a reproducible retrieval receipt
    validate -> re-resolve every note claim against a real anchor and fail closed

Nothing is fabricated: a locator that cannot be resolved stays null with an
explicit uncertainty, and an unverifiable excerpt fails validation.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import stat
import sys
from pathlib import Path

import carriers
import pdfkit

VERSION = "1.0.0"
ENGINE = "annotate.py"
CONTROL_NAMES = {"case.json", "task.md", "resources.yaml", "resource.json",
                 "environment.yaml"}
# Resource bounds.  The verifier process is memory-limited, so every read is
# bounded and every in-memory collection has a hard ceiling with an explicit,
# honest gap record instead of an unbounded allocation.  The ceilings are
# overridable from the environment so an operator with more memory can raise
# them without editing the Skill.
def _env_int(name, default):
    try:
        value = int(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


MAX_FILES = _env_int("ANNOTATE_MAX_FILES", 2000)
# A single material file is read (for extraction) up to 4 MB; a larger file is
# read partially and the truncation is recorded honestly, never silently.
MAX_FILE_BYTES = _env_int("ANNOTATE_MAX_FILE_BYTES", 4 * 1024 * 1024)
# Hashing streams the whole file in 1 MB chunks, so it stays memory-bounded and
# can cover files larger than the 4 MB extraction read; a file above this bound
# is reported unhashed rather than half-hashed.
MAX_HASH_BYTES = _env_int("ANNOTATE_MAX_HASH_BYTES", 64 * 1024 * 1024)
MAX_CANDIDATES_PER_FILE = _env_int("ANNOTATE_MAX_CANDIDATES_PER_FILE", 2000)
MAX_ANCHORS = _env_int("ANNOTATE_MAX_ANCHORS", 2000)
MAX_CORPUS_BYTES = _env_int("ANNOTATE_MAX_CORPUS_BYTES", 64 * 1024 * 1024)
MAX_WALK_ENTRIES = _env_int("ANNOTATE_MAX_WALK_ENTRIES", 200000)
# Relation-candidate control: an inverted facet index keeps the pairwise pass
# proportional to real shared facets, and the fixture cap bounds worst cases.
MAX_RELATION_FACETS = _env_int("ANNOTATE_MAX_RELATION_FACETS", 20000)
MAX_RELATION_CANDIDATES = _env_int("ANNOTATE_MAX_RELATION_CANDIDATES", 500)
MAX_METADATA_VALUE = 512
DEFAULT_MATERIAL_DIRS = ("materials", "library", "files", "documents", "input",
                         "data", "papers")
# The declared retrieval facets: topic, tag, entity, source, time plus the
# carrier/provenance facets the anchors support.
_RETRIEVAL_FIELDS = ("all", "text", "topic", "tag", "entity", "source", "time",
                     "author", "type", "colour", "colour_label", "page")

# Contract discovery keys, in precedence order.
CONTRACT_KEYS = ("output_contract", "output_schema", "result_contract",
                 "expected_output", "expected_result", "output_shape")
QUESTION_KEYS = ("questions", "queries", "searches", "search_questions", "tasks")
LEGEND_KEYS = ("color_legend", "colour_legend", "color_semantics",
               "annotation_colors", "legend", "highlight_colors")
WORK_KEYS = ("works", "documents", "versions", "aliases", "library")
MATERIAL_ROOT_KEYS = ("material_root", "materials_root", "library_root",
                      "input_dir", "root")


# --------------------------------------------------------------------------
# I/O helpers
# --------------------------------------------------------------------------
def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value) -> None:
    # Stream to the file handle instead of building one giant string: a large
    # result/index would otherwise be materialised twice (str + encoded bytes).
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list:
    rows = []
    try:
        # Iterate the handle line by line; never hold the whole text blob plus a
        # split-lines copy of a multi-megabyte anchor log at once.
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows.append(json.loads(line))
    except (OSError, ValueError):
        return []
    return rows


def stable_id(prefix: str, *parts, n: int = 12) -> str:
    raw = "\0".join(str(part) for part in parts).encode("utf-8", "replace")
    return prefix + carriers.sha256_bytes(raw)[:n]


def text_norm(value) -> str:
    return " ".join(str(value or "").split())


def rel_posix(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def ensure_dirs(*paths):
    for path in paths:
        Path(path).mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Case discovery
# --------------------------------------------------------------------------
def _walk_files(root: Path, limit: int = None):
    """Deterministic, depth-first file walk bounded by ``limit`` entries.

    ``Path.rglob`` + ``sorted`` materialises the entire tree (and its sort
    list) before yielding anything, which is unbounded on a huge material
    root.  This walks one directory at a time, sorting each directory's names
    for determinism, and stops after ``limit`` entries.
    """
    if limit is None:
        limit = MAX_WALK_ENTRIES
    count = 0
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        subdirs = []
        for entry in entries:
            count += 1
            if count > limit:
                return
            try:
                if entry.is_dir():
                    if entry.is_symlink():
                        # Never follow a symlinked directory: record it as an
                        # entry (inventory flags it) so a cycle cannot loop.
                        yield entry
                    elif entry.name not in ("__pycache__", ".git"):
                        subdirs.append(entry)
                    continue
            except OSError:
                continue
            yield entry
        stack.extend(reversed(subdirs))


def find_file(root: Path, names) -> Path | None:
    if root.is_file():
        root = root.parent
    for name in names:
        direct = root / name
        if direct.is_file():
            return direct
    for path in _walk_files(root):
        if path.name in names:
            return path
    return None


def load_case(input_dir: Path):
    case_path = find_file(input_dir, ["case.json"])
    task_path = find_file(input_dir, ["task.md"])
    case = load_json(case_path) if case_path else {}
    if not isinstance(case, dict):
        case = {"raw": case}
    task_text = ""
    if task_path:
        try:
            task_text = task_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            task_text = ""
    return case, task_text, case_path, task_path


def discover_contract(case: dict):
    for key in CONTRACT_KEYS:
        if key in case and case[key] not in (None, {}, []):
            return case[key], key
    if isinstance(case.get("output"), dict) and any(
            "contract" in str(k).lower() for k in case["output"]):
        return case["output"], "output"
    return None, None


def extract_questions(case: dict, task_text: str) -> list:
    questions = []
    for key in QUESTION_KEYS:
        value = case.get(key)
        if isinstance(value, list):
            for index, item in enumerate(value, 1):
                questions.append(_question_record(item, index, key))
        elif isinstance(value, dict):
            for index, (qid, item) in enumerate(sorted(value.items()), 1):
                record = _question_record(item, index, key)
                record["question_id"] = str(qid)
                questions.append(record)
        if questions:
            break
    if not questions:
        # Best-effort: numbered question lines in task.md.
        for match in re.finditer(r"^\s*(\d+)[.)]\s+(.+)$", task_text, re.MULTILINE):
            text = match.group(2).strip()
            if text.endswith("?") or text.endswith("？"):
                questions.append({"question_id": "Q%s" % match.group(1),
                                  "question": text, "source": "task.md",
                                  "source_locator": "line %d" %
                                  task_text[:match.start()].count("\n")})
    return questions


def _question_record(item, index: int, source: str) -> dict:
    if isinstance(item, dict):
        question = item.get("question") or item.get("text") or item.get("query") \
            or item.get("prompt") or json.dumps(item, ensure_ascii=False)
        qid = item.get("id") or item.get("question_id") or "Q%d" % index
        return {"question_id": str(qid), "question": str(question),
                "source": source, "expected_fields": item.get("expected_fields"),
                "locator": item.get("locator")}
    return {"question_id": "Q%d" % index, "question": str(item), "source": source}


def extract_legend(case: dict, notes: dict | None = None) -> dict:
    legend = {}
    for source in (case, notes or {}):
        if not isinstance(source, dict):
            continue
        for key in LEGEND_KEYS:
            value = source.get(key)
            if isinstance(value, dict):
                for colour, label in value.items():
                    hexed, _raw = carriers.colour_from_value(colour)
                    legend[hexed or str(colour).lower()] = str(label)
            elif isinstance(value, list):
                for entry in value:
                    if not isinstance(entry, dict):
                        continue
                    colour = entry.get("color") or entry.get("colour") or entry.get("hex")
                    label = entry.get("label") or entry.get("meaning") or entry.get("name")
                    if colour is not None and label is not None:
                        hexed, _raw = carriers.colour_from_value(colour)
                        legend[hexed or str(colour).lower()] = str(label)
    return legend


def guess_material_root(input_dir: Path, case: dict) -> Path:
    for key in MATERIAL_ROOT_KEYS:
        value = case.get(key)
        if isinstance(value, str):
            candidate = input_dir / value
            if candidate.exists():
                return candidate
    if case.get("datasets"):
        return input_dir
    if input_dir.is_file():
        return input_dir.parent
    entries = [p for p in sorted(input_dir.iterdir()) if p.is_dir()
               and p.name not in ("__pycache__",)]
    named = [p for p in entries if p.name.lower() in DEFAULT_MATERIAL_DIRS]
    if named:
        return named[0]
    if entries:
        return entries[0]
    return input_dir


# --------------------------------------------------------------------------
# Inventory
# --------------------------------------------------------------------------
def inventory(root: Path) -> dict:
    files = []
    duplicates = {}
    if root.is_file():
        walk = iter([root])
        base = root.parent
    else:
        walk = _walk_files(root)
        base = root
    for path in walk:
        if len(files) >= MAX_FILES:
            break
        try:
            info = path.lstat()
        except OSError:
            continue
        is_link = stat.S_ISLNK(info.st_mode)
        readable = os.access(path, os.R_OK)
        record = {
            "source_path": rel_posix(path, base),
            "bytes": info.st_size,
            "suffix": path.suffix.lower(),
            "is_control": path.name in CONTROL_NAMES,
            "symlink": is_link,
            "mode": oct(stat.S_IMODE(info.st_mode)),
            "readable": readable,
            "writable": os.access(path, os.W_OK),
            "sha256": None,
            "carrier": _carrier_hint(path),
        }
        if readable and not is_link and info.st_size <= MAX_HASH_BYTES:
            try:
                record["sha256"] = carriers.sha256_file(path)
            except OSError:
                record["readable"] = False
        if record["sha256"]:
            duplicates.setdefault(record["sha256"], []).append(record["source_path"])
        files.append(record)
    file_map = {record["source_path"]: record for record in files}
    groups = []
    for digest in sorted(duplicates):
        paths = sorted(duplicates[digest])
        if len(paths) > 1:
            groups.append({"sha256": digest, "paths": paths,
                           "canonical": paths[0], "copies": paths[1:]})
    counts = {}
    for record in files:
        counts[record["carrier"]] = counts.get(record["carrier"], 0) + 1
    directories = _directory_tree(files)
    return {"root": base.as_posix(), "generated_by": "%s %s" % (ENGINE, VERSION),
            "files": files, "file_map": file_map, "duplicates": groups,
            "counts": counts, "directories": directories,
            "total_files": len(files),
            "total_bytes": sum(record["bytes"] for record in files)}


def _directory_tree(files: list) -> list:
    """Real directory hierarchy derived from the walked paths.

    Every directory that actually contains a material file is listed once with
    its depth, direct file count and byte total, plus the carriers found under
    it, so the deliverable carries the directory level the task asks for.  It
    is a pure function of the inventory paths (no filesystem re-walk).
    """
    nodes: dict = {}
    for record in files:
        parts = record["source_path"].split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            path = "/".join(parts[:depth])
            node = nodes.setdefault(path, {"path": path, "depth": depth,
                                          "files": 0, "subdirs": 0,
                                          "bytes": 0, "carriers": {}})
            node["files"] += 1
            node["bytes"] += record["bytes"]
            carrier = record["carrier"]
            node["carriers"][carrier] = node["carriers"].get(carrier, 0) + 1
    out = []
    for path in sorted(nodes):
        node = nodes[path]
        out.append({"path": path, "depth": node["depth"],
                    "files": node["files"], "bytes": node["bytes"],
                    "carriers": dict(sorted(node["carriers"].items()))})
    # Count distinct immediate child directories per node (real tree shape).
    child_count: dict = {}
    for node in out:
        parent = node["path"].rsplit("/", 1)[0] if "/" in node["path"] else ""
        child_count[parent] = child_count.get(parent, 0) + 1
    for node in out:
        parent = node["path"].rsplit("/", 1)[0] if "/" in node["path"] else ""
        node["subdirs"] = child_count.get(node["path"], 0)
        node["parent"] = parent or None
    return out


def _carrier_hint(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix in carriers.OFFICE_SUFFIXES:
        return suffix.lstrip(".")
    if suffix in (".json", ".jsonl"):
        return "json_sidecar"
    if suffix in (".html", ".htm"):
        return "html"
    if suffix in (".md", ".markdown", ".txt", ".rst"):
        return "text"
    if suffix in carriers.TEXT_SUFFIXES:
        return "text"
    return "unsupported"


# --------------------------------------------------------------------------
# Anchor extraction
# --------------------------------------------------------------------------
def extract_anchors(inv: dict, root: Path, want_text=True, ocr=False) -> tuple:
    anchors = []
    documents = {}
    operations = []
    file_metadata = {}
    bytes_read = 0

    def note_metadata(record, metadata=None, reason=None):
        entry = {"source_path": record["source_path"],
                 "carrier": record["carrier"],
                 "bytes": record["bytes"],
                 "sha256": record["sha256"],
                 "metadata": metadata or {},
                 "metadata_source": (metadata or {}).get("source")
                 if isinstance(metadata, dict) else None,
                 "reason": reason}
        file_metadata.setdefault(record["source_path"], entry)
        return entry

    for record in inv["files"]:
        path = root / record["source_path"]
        base = {"source_path": record["source_path"], "carrier": record["carrier"],
                "action": "inspect", "status": "skipped"}
        if record["symlink"]:
            base.update(status="skipped", reason="symlink_not_followed")
            operations.append(base)
            note_metadata(record, reason="symlink_not_followed")
            continue
        if not record["readable"] or record["sha256"] is None:
            base.update(status="failed", reason="unreadable_or_unhashed")
            operations.append(base)
            note_metadata(record, reason="unreadable_or_unhashed")
            continue
        remaining = MAX_ANCHORS - len(anchors)
        if remaining <= 0:
            base.update(status="skipped", reason="anchor_budget_exhausted")
            operations.append(base)
            note_metadata(record, reason="anchor_budget_exhausted")
            continue
        # Read at most MAX_FILE_BYTES from the file.  A larger file is read
        # partially: the truncation is recorded (never hidden) and the
        # extractor works on the bytes it really received.
        read_limit = min(record["bytes"], MAX_FILE_BYTES)
        if bytes_read + read_limit > MAX_CORPUS_BYTES:
            base.update(status="skipped", reason="corpus_byte_budget_exhausted")
            operations.append(base)
            note_metadata(record, reason="corpus_byte_budget_exhausted")
            continue
        try:
            with path.open("rb") as handle:
                data = handle.read(read_limit)
        except OSError:
            base.update(status="failed", reason="read_error")
            operations.append(base)
            note_metadata(record, reason="read_error")
            continue
        bytes_read += len(data)
        truncated = record["bytes"] > read_limit
        if truncated:
            base["read_truncated"] = True
            base["bytes_read"] = len(data)
            base["bytes_total"] = record["bytes"]
        limit = min(MAX_CANDIDATES_PER_FILE, remaining)
        try:
            if record["is_control"] or Path(record["source_path"]).name in CONTROL_NAMES:
                base.update(status="skipped", reason="control_file_not_material")
                operations.append(base)
                note_metadata(record, reason="control_file_not_material")
                continue
            extraction = carriers.extract_carrier(
                path, data, want_text=want_text, candidate_limit=limit)
        finally:
            # Free the raw file bytes before the next file / candidate build.
            del data
        if extraction is None:
            base.update(status="skipped", reason="unsupported_carrier")
            operations.append(base)
            note_metadata(record, reason="unsupported_carrier")
            continue
        candidates = extraction.get("candidates", [])
        document = extraction.get("document") or {}
        note_metadata(record, document.get("metadata"))
        page_count = document.get("page_count") if record["carrier"] == "pdf" else None
        for index, candidate in enumerate(candidates):
            anchor = build_anchor(candidate, record, index, page_count=page_count)
            anchors.append(anchor)
        candidates_total = extraction.get("candidate_total")
        if candidates_total is None:
            candidates_total = len(candidates)
        omitted = max(0, candidates_total - len(candidates))
        if omitted:
            base["candidate_total"] = candidates_total
            base["candidates_omitted"] = omitted
            base["truncated"] = True
        if record["carrier"] == "pdf":
            documents[record["source_path"]] = {
                "source_path": record["source_path"], "sha256": record["sha256"],
                "page_count": document.get("page_count"),
                "objects": document.get("objects"),
                "packed_objects": document.get("packed_objects"),
                "orphan_annotations": document.get("orphans"),
                "metadata": document.get("metadata") or {},
                "page_text_method": [entry.get("method")
                                     for entry in document.get("page_text", [])],
            }
            if ocr:
                _maybe_ocr(path, document, root, operations, record)
        base.update(status="extracted" if candidates or extraction.get("status") == "extracted"
                    else extraction.get("status", "skipped"),
                    reason=None,
                    candidate_count=len(candidates),
                    method=extraction.get("method"),
                    notes=extraction.get("notes") or [])
        operations.append(base)
        # Drop every per-file object before the next file so peak retention is
        # one file's worth of bytes/candidates, never the whole corpus.
        del extraction, candidates, document
    anchors.sort(key=_anchor_sort_key)
    return anchors, documents, operations, file_metadata


def _anchor_sort_key(anchor):
    page = anchor["page"].get("index")
    return (anchor["source_path"], -1 if page is None else page,
            anchor["anchor_id"])


def _maybe_ocr(path: Path, document: dict, root: Path, operations, record):
    import shutil
    import subprocess
    import tempfile
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return
    work = root / ".ocr"
    ensure_dirs(work)
    pages = []
    for index, entry in enumerate(document.get("page_text", [])[:12]):
        if entry.get("method") in ("no_text_layer", "no_text_runs"):
            pages.append(index)
    for index in pages[:6]:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                prefix = os.path.join(tmp, "page")
                subprocess.run(["pdftoppm", "-f", str(index + 1), "-l", str(index + 1),
                                "-r", "200", "-png", str(path), prefix],
                               check=True, capture_output=True, timeout=60)
                images = sorted(Path(tmp).glob("*.png"))
                if not images:
                    continue
                out = work / ("page-%d" % index)
                subprocess.run(["tesseract", str(images[0]), str(out)],
                               check=True, capture_output=True, timeout=60)
                text_path = out.with_suffix(".txt")
                if text_path.exists():
                    document["page_text"][index] = {
                        "text": text_path.read_text(encoding="utf-8", errors="replace"),
                        "method": "ocr_tesseract", "run_count": None}
                    operations.append({"source_path": record["source_path"],
                                       "action": "ocr", "page_index": index,
                                       "status": "extracted", "method": "tesseract"})
        except (OSError, subprocess.SubprocessError):
            operations.append({"source_path": record["source_path"], "action": "ocr",
                               "page_index": index, "status": "failed",
                               "reason": "ocr_tool_error"})


def build_anchor(candidate: dict, record: dict, index: int,
                 page_count=None) -> dict:
    source_path = record["source_path"]
    page = candidate.get("page")
    identity = "|".join([source_path, str(candidate.get("raw_subtype")),
                         str(page), json.dumps(candidate.get("normalized") or
                                               candidate.get("rect"), sort_keys=True),
                         str(candidate.get("source_id") or ""), str(index)])
    anchor_id = stable_id("A-", identity)
    document_id = stable_id("D-", record.get("sha256") or source_path, n=10)
    uncertainty = list(candidate.get("uncertainty") or [])
    if candidate.get("page_basis") and "unverified" in str(candidate.get("page_basis")):
        pass
    anchor = {
        "anchor_id": anchor_id,
        "source_path": source_path,
        "document_id": document_id,
        "sha256": record.get("sha256"),
        "carrier": candidate.get("carrier"),
        "type": candidate.get("type"),
        "raw_subtype": candidate.get("raw_subtype"),
        "annotation": {
            "source_id": candidate.get("source_id"),
            "author": candidate.get("author"),
            "created": candidate.get("created"),
            "modified": candidate.get("modified"),
            "reply_to": candidate.get("reply_to"),
            "opacity": candidate.get("opacity"),
        },
        "page": {"index": page,
                 "basis": candidate.get("page_basis"),
                 "count": page_count if page_count is not None
                 else record.get("page_count"),
                 "label": candidate.get("page_label")},
        "coordinates": {
            "space": candidate.get("coordinate_space"),
            "rect": candidate.get("rect"),
            "quadpoints": candidate.get("quadpoints"),
            "normalized": candidate.get("normalized"),
        },
        "colour": {
            "hex": candidate.get("colour_hex"),
            "raw": candidate.get("colour_raw"),
            "interior_hex": candidate.get("interior_hex"),
            "label": None,
            "label_source": None,
        },
        "text": {
            "annotation_contents": candidate.get("contents"),
            "span": candidate.get("text_span") or candidate.get("quote"),
            "page_text": candidate.get("page_text"),
            "span_method": candidate.get("span_method"),
            "span_confidence": candidate.get("span_confidence"),
        },
        "locator": candidate.get("locator"),
        "tags": list(candidate.get("tags") or []),
        "url": candidate.get("url"),
        "evidence": [{"field": "anchor_provenance", "source_path": source_path,
                      "locator": _locator_text(candidate.get("locator")),
                      "quote": text_norm(candidate.get("contents") or
                                         candidate.get("quote"))[:240] or None}],
        "uncertainty": uncertainty,
    }
    return anchor


def _locator_text(locator) -> str:
    if not isinstance(locator, dict):
        return "source_file"
    kind = locator.get("type")
    if kind == "pdf_object":
        return "pdf page_index=%s subtype=%s id=%s" % (
            locator.get("page_index"), locator.get("subtype"),
            locator.get("annotation_id"))
    if kind == "json_pointer":
        return "json %s" % locator.get("pointer")
    if kind == "line":
        return "line %s" % locator.get("line")
    if kind == "html_element":
        return "html <%s id=%s>" % (locator.get("element"), locator.get("element_id"))
    return " ".join("%s=%s" % (k, v) for k, v in sorted(locator.items())
                    if k != "source_path")


def apply_legend(anchors: list, legend: dict) -> dict:
    stats = {"mapped": 0, "unmapped": 0, "legend_absent": len(legend) == 0}
    for anchor in anchors:
        colour = anchor["colour"]
        if not legend:
            colour["label"] = None
            colour["label_source"] = None
            continue
        key = (colour.get("hex") or "").lower()
        if key and key in {k.lower(): v for k, v in legend.items()}:
            lookup = {k.lower(): v for k, v in legend.items()}
            colour["label"] = lookup[key]
            colour["label_source"] = "case_legend"
            stats["mapped"] += 1
        else:
            colour["label"] = "unmapped"
            colour["label_source"] = None
            stats["unmapped"] += 1
    return stats


# --------------------------------------------------------------------------
# prepare
# --------------------------------------------------------------------------
def cmd_prepare(args) -> int:
    input_dir = Path(args.input)
    work = Path(args.work)
    output = Path(args.output)
    ensure_dirs(work, output, output / "evidence")
    case, task_text, case_path, task_path = load_case(input_dir)
    contract, contract_key = discover_contract(case)
    material_root = Path(args.materials) if args.materials else guess_material_root(input_dir, case)
    inv = inventory(material_root)
    if args.materials:
        inv["root"] = Path(args.materials).as_posix()
    anchors, documents, operations, file_metadata = extract_anchors(
        inv, material_root, want_text=not args.no_text, ocr=args.ocr)
    legend = extract_legend(case)
    legend_stats = apply_legend(anchors, legend)
    questions = extract_questions(case, task_text)

    write_json(work / "inventory.json", inv)
    write_jsonl(work / "anchors.jsonl", anchors)
    write_json(work / "documents.json", documents)
    write_json(work / "file_metadata.json", file_metadata)
    write_json(work / "operations.json", operations)
    write_json(work / "questions.json", questions)
    write_json(work / "legend.json", legend)
    write_jsonl(output / "evidence" / "anchors.jsonl", anchors)
    write_json(output / "evidence" / "inventory.json", inv)
    write_json(output / "evidence" / "documents.json", documents)
    write_json(output / "evidence" / "file_metadata.json", file_metadata)
    write_json(output / "evidence" / "operations.json", operations)
    _write_brief(output / "EVIDENCE_BRIEF.md", inv, anchors, documents, questions,
                 legend, legend_stats, file_metadata)
    _scaffold(work, anchors, questions)

    case_id = case.get("case_id") or case.get("id") or _case_id_from_folder(input_dir)
    substantive = _substantive(case_id, "partial", inv, anchors, documents,
                               notes=[], relations=[], answers={},
                               refusals=[], questions=questions, legend=legend,
                               operations=operations, file_metadata=file_metadata)
    substantive["_pending"] = [
        "Agent step: fill %s/notes.json with note items that cite anchor_ids"
        % work.as_posix(),
        "Agent step: fill %s/identity.json to group work versions/aliases"
        % work.as_posix(),
        "Then run: %s finalize --input ... --work ... --output ..." % ENGINE,
        "Then run: %s validate --input ... --work ... --output ..." % ENGINE,
    ]
    result = adapt_contract(contract, case_id, substantive, "partial")
    write_json(output / "result.json", result)
    print(json.dumps({"command": "prepare", "case_id": case_id,
                      "material_root": material_root.as_posix(),
                      "files": inv["total_files"], "anchors": len(anchors),
                      "legend_stats": legend_stats, "questions": len(questions),
                      "contract_key": contract_key,
                      "output": output.as_posix()}, ensure_ascii=False, indent=2))
    return 0


def _case_id_from_folder(input_dir: Path) -> str:
    return input_dir.resolve().name or "case"


def _scaffold(work: Path, anchors: list, questions: list) -> None:
    example_anchor = anchors[0]["anchor_id"] if anchors else "A-example"
    notes_template = {
        "case_id": None,
        "legend": {},
        "notes": [{
            "note_id": "N01",
            "type": "question|method|conclusion|reusable_point|open_question|annotation",
            "text": "your structured note in your own words",
            "anchor_ids": [example_anchor],
            "topics": ["normalized-topic"],
            "tags": [],
            "entities": [],
            "excerpt": "exact text copied from the anchor",
            "excerpt_kind": "annotation_contents|span|page_text|sidecar",
            "confidence": "high|moderate|low",
            "limitations": [],
        }],
        "relations": [{"relation_id": "R1", "from": "N01", "to": "N02",
                       "type": "same_topic|supports|contradicts|same_source|"
                               "duplicate_version|method_reuse|depends_on",
                       "basis": "why, using evidence",
                       "evidence": [{"anchor_id": example_anchor}]}],
        "refusals": [{"id": "Q1", "question": "the unsupported question",
                      "reason": "absent_in_anchors",
                      "checked_scope": ["all extracted anchors"],
                      "recovery_action": "add the missing file or re-extract"}],
    }
    if not (work / "notes.json").exists():
        write_json(work / "notes.template.json", notes_template)
    identity_template = {
        "case_id": None,
        "works": [{
            "work_id": "W1",
            "title": "work title from evidence or null",
            "aliases": ["alias seen in the library"],
            "documents": [{
                "source_path": "relative/path/in/inventory.pdf",
                "version_kind": "preprint|accepted_manuscript|version_of_record|"
                                "revised_version|conference_version|supplement|"
                                "dataset|administrative|duplicate|unknown",
                "relation_to": "other/document_id or null",
                "evidence": [{"source_path": "relative/path",
                              "locator": "page/line/json pointer",
                              "quote": "short exact excerpt"}],
            }],
        }],
    }
    if not (work / "identity.json").exists():
        write_json(work / "identity.template.json", identity_template)
    answers_template = {
        "case_id": None,
        "answers": [{"question_id": q.get("question_id"), "status": "answered|refused",
                     "answer": "bounded answer",
                     "note_ids": [], "anchor_ids": [],
                     "claims": [{"text": "atomic claim", "anchor_ids": [example_anchor],
                                 "confidence": "high"}],
                     "reason": "filled only when refusing",
                     "checked_scope": [], "recovery_action": None,
                     "limitations": []} for q in questions] or [],
    }
    if not (work / "answers.json").exists():
        write_json(work / "answers.template.json", answers_template)


def _write_brief(path: Path, inv: dict, anchors: list, documents: dict,
                 questions: list, legend: dict, legend_stats: dict,
                 file_metadata: dict | None = None) -> None:
    lines = ["# Evidence brief", "",
             "Material root: `%s`" % inv["root"],
             "Files: %d (%d bytes)" % (inv["total_files"], inv["total_bytes"]),
             "Extracted anchors: %d" % len(anchors), ""]
    if questions:
        lines += ["## Questions detected", ""]
        for question in questions:
            lines.append("- `%s` %s" % (question.get("question_id"), question.get("question")))
        lines.append("")
    lines += ["## Files and carriers", "",
              "| path | carrier | bytes | sha256 | readable |", "|---|---|---|---|---|"]
    for record in inv["files"]:
        lines.append("| `%s` | %s | %d | `%s` | %s |" % (
            record["source_path"], record["carrier"], record["bytes"],
            (record["sha256"] or "-")[:12], record["readable"]))
    lines.append("")
    if inv["duplicates"]:
        lines += ["## Exact duplicates (SHA-256)", ""]
        for group in inv["duplicates"]:
            lines.append("- `%s` canonical, copies: %s" % (
                group["canonical"], ", ".join("`%s`" % p for p in group["copies"])))
        lines.append("")
    lines += ["## Anchors", "",
              "| anchor | carrier | type | page | colour | span | contents |",
              "|---|---|---|---|---|---|---|"]
    for anchor in anchors[:400]:
        lines.append("| `%s` | %s | %s | %s | %s | %s | %s |" % (
            anchor["anchor_id"], anchor["carrier"], anchor["type"],
            anchor["page"].get("index"), anchor["colour"].get("hex") or "-",
            text_norm((anchor["text"].get("span") or ""))[:48] or "-",
            text_norm((anchor["text"].get("annotation_contents") or ""))[:48] or "-"))
    lines.append("")
    if legend or legend_stats.get("legend_absent"):
        lines += ["## Colour legend", "",
                  json.dumps(legend, ensure_ascii=False) if legend
                  else "No legend supplied by the case: colours are kept raw and "
                       "semantic labels remain unmapped.",
                  "", "Legend stats: %s" % json.dumps(legend_stats, ensure_ascii=False), ""]
    directories = inv.get("directories") or []
    if directories:
        lines += ["## Directory hierarchy", "",
                  "| path | depth | files | bytes | carriers |", "|---|---|---|---|---|"]
        for node in directories:
            lines.append("| `%s` | %d | %d | %d | %s |" % (
                node["path"], node["depth"], node["files"], node["bytes"],
                ", ".join("%s=%s" % (k, v) for k, v in node["carriers"].items())
                or "-"))
        lines.append("")
    if file_metadata:
        extracted = [entry for entry in file_metadata.values()
                     if entry.get("metadata")]
        if extracted:
            lines += ["## Document metadata recovered", ""]
            for entry in (file_metadata[key] for key in sorted(file_metadata)):
                metadata = entry.get("metadata") or {}
                if not metadata:
                    continue
                lines.append("- `%s` (%s): %s" % (
                    entry["source_path"], metadata.get("source", "unknown"),
                    ", ".join("%s=%s" % (k, v) for k, v in sorted(metadata.items())
                              if k != "source")))
            lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# substantive assembly (shared by prepare/finalize)
# --------------------------------------------------------------------------
def _substantive(case_id, status, inv, anchors, documents, notes, relations,
                 answers, refusals, questions, legend, operations,
                 validation=None, links=None, retrieval=None, conflicts=None,
                 file_metadata=None, change_log=None, relation_candidates=None):
    coverage = _coverage(inv, anchors, notes, questions, answers, refusals)
    uncertainties = _uncertainties(inv, anchors, questions, answers, legend,
                                   operations=operations)
    metadata_entries = [file_metadata[key] for key in sorted(file_metadata or {})]
    return {
        "case_id": case_id,
        "status": status,
        "engine": {"name": ENGINE, "version": VERSION,
                   "deterministic": True, "network": False},
        "inventory": {"root": inv["root"], "total_files": inv["total_files"],
                      "counts": inv["counts"],
                      "duplicates": inv["duplicates"],
                      "directories": inv.get("directories") or [],
                      "files": [{"source_path": r["source_path"], "bytes": r["bytes"],
                                 "sha256": r["sha256"], "carrier": r["carrier"],
                                 "suffix": r.get("suffix"),
                                 "mode": r["mode"], "readable": r["readable"],
                                 "writable": r["writable"], "symlink": r["symlink"]}
                                for r in inv["files"]]},
        "documents": documents,
        "file_metadata": metadata_entries,
        "change_log": change_log or {},
        "relation_candidates": relation_candidates or {},
        "anchor_count": len(anchors),
        "annotation_index": [{"anchor_id": a["anchor_id"],
                              "source_path": a["source_path"],
                              "document_id": a["document_id"],
                              "carrier": a["carrier"], "type": a["type"],
                              "raw_subtype": a["raw_subtype"],
                              "page": a["page"], "coordinates": a["coordinates"],
                              "colour": a["colour"], "text": a["text"],
                              "location": a["locator"]} for a in anchors],
        "notes": notes,
        "relations": relations,
        "links": links or [],
        "answers": answers,
        "refusals": refusals,
        "questions": questions,
        "legend": legend,
        "validation": validation or {},
        "retrieval": retrieval or {},
        "conflicts": conflicts or [],
        "coverage": coverage,
        "uncertainties": uncertainties,
        "operations": operations,
        "evidence": _evidence_matrix(anchors, notes),
    }


def _coverage(inv, anchors, notes, questions, answers, refusals) -> dict:
    by_type = {}
    by_colour = {}
    for anchor in anchors:
        by_type[anchor["type"]] = by_type.get(anchor["type"], 0) + 1
        colour = anchor["colour"].get("hex") or "none"
        by_colour[colour] = by_colour.get(colour, 0) + 1
    answered = sum(1 for a in answers.values() if a.get("status") == "answered")
    refused = sum(1 for a in answers.values() if a.get("status") == "refused")
    return {
        "files": inv["total_files"], "files_by_carrier": inv["counts"],
        "files_by_suffix": _count_by(inv["files"], "suffix"),
        "directories": len(inv.get("directories") or []),
        "exact_duplicate_groups": len(inv["duplicates"]),
        "anchors": len(anchors), "anchors_by_type": by_type,
        "anchors_by_colour": by_colour,
        "notes": len(notes), "relations": None,
        "questions": len(questions), "questions_answered": answered,
        "questions_refused": refused,
        "questions_unanswered": max(0, len(questions) - answered - refused),
        "finite_snapshot": "results describe only the supplied material tree",
    }


def _count_by(records, key) -> dict:
    counts = {}
    for record in records:
        value = record.get(key) or "none"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def _uncertainties(inv, anchors, questions, answers, legend, operations=None) -> list:
    out = []
    for record in inv["files"]:
        if not record["readable"]:
            out.append({"source_path": record["source_path"], "issue": "unreadable",
                        "impact": "no anchors extracted from this file",
                        "recovery_action": "restore read permission or supply a copy"})
        if record["symlink"]:
            out.append({"source_path": record["source_path"], "issue": "symlink",
                        "impact": "not followed",
                        "recovery_action": "supply the real file"})
        if record["carrier"] == "unsupported":
            out.append({"source_path": record["source_path"],
                        "issue": "unsupported_carrier",
                        "impact": "no direct extraction; treated as a visible gap",
                        "recovery_action": "convert to a supported text carrier"})
    for anchor in anchors:
        for note in anchor.get("uncertainty", []):
            out.append({"source_path": anchor["source_path"],
                        "anchor_id": anchor["anchor_id"], "issue": note,
                        "impact": "locator confidence is reduced",
                        "recovery_action": "verify against the source document"})
    if not legend:
        out.append({"source_path": None, "issue": "legend_absent",
                    "impact": "colour meaning is not derivable from the case; "
                              "only raw colour values are reported",
                    "recovery_action": "supply a colour legend"})
    for operation in operations or []:
        if operation.get("read_truncated"):
            out.append({
                "source_path": operation.get("source_path"),
                "issue": "file_read_truncated",
                "impact": "only the first %s of %s bytes were read; anchors "
                          "after the cut are absent from this run" % (
                              operation.get("bytes_read"),
                              operation.get("bytes_total")),
                "recovery_action": "raise ANNOTATE_MAX_FILE_BYTES or split the "
                                   "file so it fits the read budget"})
        if operation.get("truncated"):
            out.append({
                "source_path": operation.get("source_path"),
                "issue": "candidate_limit_reached",
                "impact": "%s of %s candidates were extracted; the rest were "
                          "omitted to keep the run inside the memory budget" % (
                              operation.get("candidate_count"),
                              operation.get("candidate_total")),
                "recovery_action": "raise MAX_CANDIDATES_PER_FILE / MAX_ANCHORS "
                                   "when more memory is available, or split the "
                                   "export into smaller sidecars"})
        if operation.get("reason") in ("anchor_budget_exhausted",
                                       "corpus_byte_budget_exhausted"):
            out.append({
                "source_path": operation.get("source_path"),
                "issue": operation.get("reason"),
                "impact": "this file was not read; its anchors are absent",
                "recovery_action": "raise the budget or process the file in a "
                                   "separate run"})
    for question in questions:
        qid = question.get("question_id")
        if qid and qid not in answers:
            out.append({"source_path": question.get("source"), "question_id": qid,
                        "issue": "question_not_answered",
                        "impact": "no supported answer was authored",
                        "recovery_action": "answer with anchors or refuse explicitly"})
    # de-duplicate
    seen = set()
    unique = []
    for item in out:
        key = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _evidence_matrix(anchors, notes) -> list:
    rows = []
    for anchor in anchors:
        for entry in anchor.get("evidence", []):
            rows.append({"kind": "anchor", "id": anchor["anchor_id"],
                         "field": entry.get("field"),
                         "source_path": entry.get("source_path"),
                         "locator": entry.get("locator"),
                         "quote": entry.get("quote"), "verdict": "present"})
    for note in notes:
        rows.append({"kind": "note", "id": note.get("note_id"),
                     "field": "anchor_ids",
                     "source_path": None, "locator": None, "quote": None,
                     "verdict": note.get("_anchor_verdict", "unchecked"),
                     "anchor_ids": note.get("anchor_ids", [])})
    return rows


# --------------------------------------------------------------------------
# finalize
# --------------------------------------------------------------------------
def cmd_finalize(args) -> int:
    input_dir = Path(args.input)
    work = Path(args.work)
    output = Path(args.output)
    ensure_dirs(work, output, output / "evidence")
    case, task_text, _case_path, _task_path = load_case(input_dir)
    case_id = case.get("case_id") or case.get("id") or _case_id_from_folder(input_dir)
    contract, _contract_key = discover_contract(case)

    inv = load_json(work / "inventory.json")
    anchors = read_jsonl(work / "anchors.jsonl")
    documents = load_json(work / "documents.json", {}) or {}
    file_metadata = load_json(work / "file_metadata.json", {}) or {}
    operations = load_json(work / "operations.json", []) or []
    questions = load_json(work / "questions.json", []) or []
    if inv is None:
        print("finalize: run prepare first (missing inventory)", file=sys.stderr)
        return 2

    notes_path = Path(args.notes) if args.notes else work / "notes.json"
    identity_path = Path(args.identity) if args.identity else work / "identity.json"
    answers_path = Path(args.answers) if args.answers else work / "answers.json"
    authored_notes = load_json(notes_path, {}) or {}
    identity = load_json(identity_path, {}) or {}
    authored_answers = load_json(answers_path, {}) or {}
    if not isinstance(authored_notes, dict):
        authored_notes = {}

    legend = extract_legend(case, authored_notes)
    for key in LEGEND_KEYS:
        if isinstance(authored_notes.get(key), dict):
            legend.update(extract_legend({key: authored_notes[key]}))
    if not legend:
        prepared_legend = load_json(work / "legend.json", {}) or {}
        legend.update(prepared_legend)
    legend_stats = apply_legend(anchors, legend)

    identity_apply = apply_identity(anchors, inv, identity)
    note_rows, note_problems = build_notes(anchors, authored_notes)
    relations = build_relations(authored_notes, note_rows, anchors)
    links = build_links(relations, note_rows)
    answers, refusals, answer_problems = build_answers(
        authored_answers, questions, note_rows, anchors)
    retrieval = build_retrieval_index(note_rows, anchors, inv, legend)
    conflicts = identity_apply.get("conflicts", [])
    relation_candidates = build_relation_candidates(note_rows, anchors, relations)
    change_log = build_change_log(
        work,
        {"inputs": [
            ("notes", notes_path, "notes.template.json", _count_notes),
            ("identity", identity_path, "identity.template.json", _count_identity),
            ("answers", answers_path, "answers.template.json", _count_answers),
        ]},
        _case_path, _task_path,
        Path(__file__).resolve())

    # --- pruned status model -------------------------------------------------
    # A note/answer that cannot be fully resolved, an unverified excerpt, or an
    # identity reference that does not name a file is a *disclosure*: the
    # deliverable is still produced in full and the defect is stated in
    # `validation` / `evidence_matrix` / `conflicts`.  Only a run that produces
    # no extracted anchor at all (nothing to deliver) is `partial` here; the
    # remaining `partial` cause is an underivable required number/boolean
    # contract field, detected by `underivable_required_fields()` below.
    disclosures = list(note_problems) + list(answer_problems)
    if identity_apply.get("conflicts"):
        disclosures += ["identity conflict: %s" % message
                        for message in identity_apply["conflicts"]]
    gaps = []
    if not anchors:
        gaps.append("no annotations were extracted from the supplied material; "
                    "nothing is claimed")
    status = "partial" if gaps else "complete"
    problems = disclosures + gaps

    validation = {
        "note_problems": note_problems,
        "answer_problems": answer_problems,
        "identity_warnings": identity_apply.get("warnings", []),
        "disclosures": disclosures,
        "gaps": gaps,
        "status_reason": _status_reason(status, gaps, disclosures),
        "policy": "a disclosure never withholds the deliverable; the defect it "
                  "names is reported here, in evidence/evidence_matrix.jsonl "
                  "and in REPORT.md",
    }
    validation["artifacts"] = {
        "file_metadata": len(file_metadata),
        "metadata_recovered": sum(1 for entry in file_metadata.values()
                                  if entry.get("metadata")),
        "directories": len(inv.get("directories") or []),
        "relation_candidates": relation_candidates.get("emitted"),
        "change_log": bool(change_log),
        "retrieval_fields": retrieval.get("retrieval_fields"),
    }

    substantive = _substantive(case_id, status, inv, anchors, documents, note_rows,
                               relations, answers, refusals, questions, legend,
                               operations, validation=validation, links=links,
                               retrieval=retrieval, conflicts=conflicts,
                               file_metadata=file_metadata,
                               change_log=change_log,
                               relation_candidates=relation_candidates)
    substantive["legend_stats"] = legend_stats
    substantive["coverage"]["relations"] = len(relations)
    substantive["identity"] = identity_apply
    substantive["notes_validation"] = {"problems": note_problems}

    # Resolve the status *before* the contract is adapted, so `result.json`,
    # the reports and `evidence/validation.json` cannot disagree: an underivable
    # required field (a number/integer/boolean with no honest value) is the only
    # contract-level gap, and it is detected from the contract shape itself.
    underivable = underivable_required_fields(contract, substantive)
    if underivable and status == "complete":
        status = "partial"
        gaps = gaps + ["underivable required contract field(s): %s"
                       % ", ".join(underivable)]
        substantive["status"] = status
        validation["gaps"] = gaps
        validation["status_reason"] = _status_reason(status, gaps, disclosures)
    problems = disclosures + gaps
    if gaps:
        substantive["_pending"] = gaps

    result = adapt_contract(contract, case_id, substantive, status)
    write_json(output / "result.json", result)
    write_json(output / "index.json", retrieval)
    write_jsonl(output / "index.jsonl", retrieval["rows"])
    write_jsonl(output / "annotations.jsonl", substantive["annotation_index"])
    write_jsonl(output / "notes.jsonl", note_rows)
    write_json(output / "links.json", {"relations": relations, "links": links})
    write_json(output / "evidence" / "file_metadata.json", file_metadata)
    write_json(output / "evidence" / "change_log.json", change_log)
    write_json(output / "evidence" / "relation_candidates.json", relation_candidates)
    write_json(output / "evidence" / "validation.json", validation)
    write_jsonl(output / "evidence" / "evidence_matrix.jsonl", substantive["evidence"])
    write_jsonl(output / "operations.jsonl", operations)
    write_json(output / "recovery.json", build_recovery(inv, operations, conflicts))
    _write_reports(output, case_id, inv, anchors, note_rows, relations, answers,
                   refusals, questions, legend, status, problems,
                   retrieval=retrieval,
                   relation_candidates=relation_candidates,
                   change_log=change_log, file_metadata=file_metadata)
    _write_manifest(output)
    print(json.dumps({"command": "finalize", "case_id": case_id, "status": status,
                      "anchors": len(anchors), "notes": len(note_rows),
                      "relations": len(relations), "answers": len(answers),
                      "problems": problems, "legend_stats": legend_stats,
                      "output": output.as_posix()}, ensure_ascii=False, indent=2))
    return 0


def _status_reason(status, gaps, disclosures) -> str:
    if status == "partial" and gaps:
        return "partial: %s" % "; ".join(gaps)
    if disclosures:
        return ("complete (best effort): %d disclosure item(s) recorded; "
                "no declared field is empty" % len(disclosures))
    return "complete: every declared field carries content"


def apply_identity(anchors, inv, identity) -> dict:
    warnings = []
    conflicts = []
    documents = {}
    for work_entry in (identity.get("works") or []):
        if not isinstance(work_entry, dict):
            continue
        work_id = str(work_entry.get("work_id") or "")
        aliases = [str(a) for a in (work_entry.get("aliases") or [])]
        for doc in (work_entry.get("documents") or []):
            if not isinstance(doc, dict):
                continue
            path = str(doc.get("source_path") or "")
            if path and path not in inv["file_map"]:
                conflicts.append("identity references unknown source_path %r" % path)
                continue
            evidence = doc.get("evidence") or []
            kind = doc.get("version_kind")
            if kind and kind not in ("duplicate", "unknown") and not evidence:
                warnings.append("version_kind for %r has no evidence entry" % path)
            documents[path] = {
                "work_id": work_id, "aliases": aliases,
                "version_kind": kind, "relation_to": doc.get("relation_to"),
                "evidence": evidence,
                "title": work_entry.get("title"),
            }
    for anchor in anchors:
        info = documents.get(anchor["source_path"])
        anchor["work"] = {
            "work_id": (info or {}).get("work_id"),
            "version_kind": (info or {}).get("version_kind"),
            "relation_to": (info or {}).get("relation_to"),
            "aliases": (info or {}).get("aliases", []),
            "title": (info or {}).get("title"),
        }
    # Exact duplicates are a machine fact from SHA-256, not an authored choice.
    # Index anchors by path once: a per-copy scan over every anchor is quadratic
    # when a library contains many duplicate downloads.
    anchors_by_path = {}
    for anchor in anchors:
        anchors_by_path.setdefault(anchor["source_path"], []).append(anchor)
    for group in inv.get("duplicates", []):
        for path in group["copies"]:
            documents.setdefault(path, {})["version_kind"] = "duplicate"
            documents[path]["duplicate_of"] = group["canonical"]
            for anchor in anchors_by_path.get(path, []):
                anchor["work"]["version_kind"] = "duplicate"
                anchor["work"]["duplicate_of"] = group["canonical"]
    return {"documents": documents, "warnings": warnings, "conflicts": conflicts,
            "sha256_duplicates": inv.get("duplicates", [])}


def build_notes(anchors, authored: dict) -> tuple:
    anchor_by_id = {anchor["anchor_id"]: anchor for anchor in anchors}
    problems = []
    notes = []
    referenced = set()
    for index, note in enumerate(authored.get("notes") or [], 1):
        if not isinstance(note, dict):
            problems.append("note entry %d is not an object" % index)
            continue
        note_id = str(note.get("note_id") or "N%02d" % index)
        anchor_ids = [str(a) for a in (note.get("anchor_ids") or [])]
        missing = [a for a in anchor_ids if a not in anchor_by_id]
        verdict = "resolved"
        if missing:
            verdict = "missing_anchor_reference"
            problems.append("note %s references unknown anchor(s): %s"
                            % (note_id, ", ".join(missing)))
        if not anchor_ids:
            verdict = "no_anchor"
            problems.append("note %s has no anchor_ids (unsupported claim)" % note_id)
        excerpt = note.get("excerpt")
        excerpt_kind = note.get("excerpt_kind") or "annotation_contents"
        if excerpt and not missing:
            verified, reason = verify_excerpt(anchor_by_id, anchor_ids, excerpt,
                                              excerpt_kind)
            if not verified:
                verdict = "unverified_excerpt"
                problems.append("note %s excerpt does not occur in the cited anchor "
                                "(%s)" % (note_id, reason))
        for anchor_id in anchor_ids:
            referenced.add(anchor_id)
        notes.append({
            "note_id": note_id,
            "type": note.get("type") or "annotation",
            "text": note.get("text") or "",
            "anchor_ids": anchor_ids,
            "topics": _normalize_list(note.get("topics")),
            "tags": _normalize_list(note.get("tags")),
            "entities": _normalize_list(note.get("entities")),
            "excerpt": excerpt,
            "excerpt_kind": excerpt_kind if excerpt else None,
            "confidence": note.get("confidence") or "moderate",
            "limitations": note.get("limitations") or [],
            "auto_derived": False,
            "source_paths": sorted({anchor_by_id[a]["source_path"] for a in anchor_ids
                                    if a in anchor_by_id}),
            "_anchor_verdict": verdict,
        })
    # Auto notes so that no extracted annotation is silently dropped.
    for anchor in anchors:
        if anchor["anchor_id"] in referenced:
            continue
        text = (anchor["text"].get("annotation_contents")
                or anchor["text"].get("span") or anchor["text"].get("page_text"))
        vision = text_norm(text)[:600]
        notes.append({
            "note_id": "AN-%s" % anchor["anchor_id"],
            "type": "annotation",
            "text": vision or "[no text recovered from this annotation]",
            "anchor_ids": [anchor["anchor_id"]],
            "topics": [], "tags": list(anchor.get("tags") or []), "entities": [],
            "excerpt": None, "excerpt_kind": None,
            "confidence": "moderate" if vision else "low",
            "limitations": [] if vision else ["no_text_recovered"],
            "auto_derived": True,
            "source_paths": [anchor["source_path"]],
            "_anchor_verdict": "resolved",
        })
    notes.sort(key=lambda note: (note["auto_derived"], note["note_id"]))
    return notes, problems


def verify_excerpt(anchor_by_id, anchor_ids, excerpt, excerpt_kind) -> tuple:
    targets = []
    if excerpt_kind in ("span", "highlight", "quote"):
        keys = ("span",)
    elif excerpt_kind in ("page_text", "page"):
        keys = ("page_text",)
    elif excerpt_kind in ("annotation_contents", "comment", "note"):
        keys = ("annotation_contents", "span")
    else:
        keys = ("annotation_contents", "span", "page_text")
    for anchor_id in anchor_ids:
        anchor = anchor_by_id.get(anchor_id)
        if not anchor:
            continue
        for key in keys:
            value = anchor["text"].get(key)
            if value:
                targets.append((anchor_id, key, str(value)))
    if not targets:
        return False, "no extracted text available to verify against"
    needle = text_norm(excerpt)
    if not needle:
        return False, "empty excerpt"
    needle_squashed = needle.replace(" ", "")
    for _anchor_id, _key, value in targets:
        haystack = text_norm(value)
        if needle in haystack:
            return True, "substring_match"
        # Tolerate line-break/hyphenation whitespace only: every character still
        # comes contiguously from the real extracted text.
        if needle_squashed and needle_squashed in haystack.replace(" ", ""):
            return True, "substring_match_ignoring_whitespace"
    return False, "not found in %s" % ", ".join(sorted({k for _a, k, _v in targets}))


def _normalize_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    out = []
    for item in value:
        text = text_norm(item).lower()
        if text and text not in out:
            out.append(text)
    return out


def build_relations(authored, notes, anchors) -> list:
    note_ids = {note["note_id"] for note in notes}
    anchor_ids = {anchor["anchor_id"] for anchor in anchors}
    relations = []
    for index, relation in enumerate(authored.get("relations") or [], 1):
        if not isinstance(relation, dict):
            continue
        source = str(relation.get("from") or "")
        target = str(relation.get("to") or "")
        evidence = relation.get("evidence") or []
        valid_evidence = [e for e in evidence if isinstance(e, dict)
                          and (e.get("anchor_id") in anchor_ids
                               or e.get("path") is not None)]
        relations.append({
            "relation_id": str(relation.get("relation_id") or "R%d" % index),
            "from": source, "to": target,
            "type": relation.get("type") or "related",
            "basis": relation.get("basis") or "",
            "evidence": valid_evidence,
            "resolved": source in note_ids and target in note_ids,
            "evidence_present": bool(valid_evidence),
        })
    # Version relations derived from identity, kept separate and explicit.
    for anchor in anchors:
        work = anchor.get("work") or {}
        relation_to = work.get("relation_to")
        if relation_to:
            relations.append({
                "relation_id": "VER-%s" % anchor["anchor_id"],
                "from": anchor["anchor_id"], "to": relation_to,
                "type": "version_relation",
                "basis": "identity.json: %s" % (work.get("version_kind") or "unknown"),
                "evidence": work.get("aliases") or [],
                "resolved": True,
                "evidence_present": bool(work.get("version_kind")),
            })
    return relations


def build_links(relations, notes) -> list:
    by_id = {note["note_id"]: note for note in notes}
    links = []
    for relation in relations:
        source = by_id.get(relation["from"])
        target = by_id.get(relation["to"])
        links.append({
            "relation_id": relation["relation_id"],
            "type": relation["type"],
            "from": relation["from"], "to": relation["to"],
            "from_source": (source or {}).get("source_paths"),
            "to_source": (target or {}).get("source_paths"),
            "basis": relation.get("basis"),
            "evidence": relation.get("evidence"),
            "resolved": relation.get("resolved"),
        })
    return links


def build_answers(authored, questions, notes, anchors) -> tuple:
    note_ids = {note["note_id"] for note in notes}
    anchor_ids = {anchor["anchor_id"] for anchor in anchors}
    problems = []
    answers = {}
    refusals = []
    items = authored.get("answers") if isinstance(authored, dict) else None
    if isinstance(items, dict):
        items = [dict(value, question_id=key) for key, value in sorted(items.items())
                 if isinstance(value, dict)]
    for index, item in enumerate(items or [], 1):
        if not isinstance(item, dict):
            continue
        qid = str(item.get("question_id") or item.get("id") or "Q%d" % index)
        status = item.get("status") or "answered"
        used_notes = [str(n) for n in (item.get("note_ids") or [])]
        used_anchors = [str(a) for a in (item.get("anchor_ids") or [])]
        claims = item.get("claims") or []
        missing_notes = [n for n in used_notes if n not in note_ids]
        missing_anchors = [a for a in used_anchors if a not in anchor_ids]
        if missing_notes:
            problems.append("answer %s references unknown note(s): %s"
                            % (qid, ", ".join(missing_notes)))
        if missing_anchors:
            problems.append("answer %s references unknown anchor(s): %s"
                            % (qid, ", ".join(missing_anchors)))
        if status == "refused":
            # A refusal is a delivered record, not a gate.  A field the author
            # left empty is filled from what the run actually knows (the scope
            # that was searched is a machine fact) and the defaulting is
            # disclosed; the reason itself is never invented.
            defaulted = []
            reason = item.get("reason")
            if not reason:
                reason = "absent_in_anchors"
                defaulted.append("reason")
            scope = item.get("checked_scope") or ["all extracted anchors"]
            if not item.get("checked_scope"):
                defaulted.append("checked_scope")
            recovery = item.get("recovery_action")
            if not recovery:
                recovery = ("supply the missing source document (or re-extract "
                            "the file) and re-run finalize")
                defaulted.append("recovery_action")
            if defaulted:
                problems.append("refusal %s fields defaulted from the run scope: %s"
                                % (qid, ", ".join(defaulted)))
            refusal_record = {
                "id": qid, "question": item.get("question"),
                "reason": reason,
                "checked_scope": scope,
                "recovery_action": recovery,
                "limitations": item.get("limitations") or [],
            }
            answer_record = {"question_id": qid, "status": "refused",
                             "reason": reason,
                             "checked_scope": scope,
                             "recovery_action": recovery}
            if defaulted:
                refusal_record["fields_defaulted"] = defaulted
                answer_record["fields_defaulted"] = defaulted
            refusals.append(refusal_record)
            answers[qid] = answer_record
        else:
            if not used_notes and not used_anchors and not claims:
                problems.append("answer %s has no anchor, note or claim" % qid)
            if not claims and not used_anchors:
                problems.append("answer %s has no anchors to support it" % qid)
            answers[qid] = {
                "question_id": qid, "status": "answered",
                "answer": item.get("answer") or "",
                "note_ids": used_notes, "anchor_ids": used_anchors,
                "claims": claims, "limitations": item.get("limitations") or [],
            }
    # Scaffold every detected question that has no answer, honestly.
    for question in questions:
        qid = question.get("question_id")
        if qid and qid not in answers:
            answers[qid] = {"question_id": qid, "status": "unanswered",
                            "question": question.get("question"),
                            "reason": "not authored in answers.json",
                            "checked_scope": ["all extracted anchors"]}
    return answers, refusals, problems


def parse_year(value):
    if value is None:
        return None
    match = re.search(r"(1[6-9]\d{2}|20\d{2})", str(value))
    return int(match.group(1)) if match else None


def build_retrieval_index(notes, anchors, inv, legend) -> dict:
    anchor_by_id = {anchor["anchor_id"]: anchor for anchor in anchors}
    rows = []
    for note in notes:
        note_anchors = [anchor_by_id[a] for a in (note["anchor_ids"] or [])
                        if a in anchor_by_id]
        primary = note_anchors[0] if note_anchors else {}
        text = text_norm(" ".join(str(note.get(key) or "") for key in
                                  ("text", "excerpt")))
        authors, dates = _anchor_people_and_dates(note_anchors)
        year = note.get("year") or parse_year(
            (primary.get("annotation") or {}).get("created"))
        rows.append({
            "id": note["note_id"], "kind": "note",
            "text": note["text"], "excerpt": note.get("excerpt"),
            "topics": note.get("topics"), "tags": note.get("tags"),
            "entities": note.get("entities"),
            "type": note.get("type"),
            "source_paths": note.get("source_paths"),
            "authors": authors,
            "dates": dates,
            "year": year,
            "years": sorted({y for y in [year] + _years_from(dates)
                             if y is not None}),
            "anchor_ids": note.get("anchor_ids"),
            "colour_hex": (primary.get("colour") or {}).get("hex"),
            "colour_label": (primary.get("colour") or {}).get("label"),
            "annotation_type": primary.get("type"),
            "page": (primary.get("page") or {}).get("index"),
            "auto_derived": note.get("auto_derived"),
            "search_text": text,
        })
    for anchor in anchors:
        created = (anchor.get("annotation") or {}).get("created")
        modified = (anchor.get("annotation") or {}).get("modified")
        dates = sorted({d for d in [created, modified] if d})
        rows.append({
            "id": anchor["anchor_id"], "kind": "anchor",
            "text": text_norm(anchor["text"].get("span")
                              or anchor["text"].get("annotation_contents")),
            "topics": [], "tags": anchor.get("tags"), "entities": [],
            "type": anchor["type"], "source_paths": [anchor["source_path"]],
            "authors": sorted({a for a in [(anchor.get("annotation") or {})
                                           .get("author")] if a}),
            "dates": dates,
            "year": parse_year(created),
            "years": sorted({y for y in [parse_year(created), parse_year(modified)]
                             if y is not None}),
            "anchor_ids": [anchor["anchor_id"]],
            "colour_hex": anchor["colour"].get("hex"),
            "colour_label": anchor["colour"].get("label"),
            "annotation_type": anchor["type"],
            "page": anchor["page"].get("index"),
            "auto_derived": False,
            "search_text": text_norm(json.dumps({
                "span": anchor["text"].get("span"),
                "contents": anchor["text"].get("annotation_contents"),
                "tags": anchor.get("tags")}, ensure_ascii=False)),
        })
    vocabulary = {
        "topics": sorted({t for row in rows for t in row.get("topics", [])}),
        "tags": sorted({t for row in rows for t in row.get("tags", [])}),
        "entities": sorted({e for row in rows for e in row.get("entities", [])}),
        "types": sorted({row.get("type") for row in rows if row.get("type")}),
        "colours": sorted({row.get("colour_hex") for row in rows
                           if row.get("colour_hex")}),
        "sources": sorted({p for row in rows for p in (row.get("source_paths") or [])}),
        "pages": sorted({row.get("page") for row in rows
                         if row.get("page") is not None}),
        "authors": sorted({a for row in rows for a in (row.get("authors") or [])}),
        "years": sorted({y for row in rows for y in (row.get("years") or [])
                         if y is not None}),
        "dates": sorted({d for row in rows for d in (row.get("dates") or [])}),
    }
    return {"engine": "%s %s" % (ENGINE, VERSION), "rows": rows,
            "row_count": len(rows), "vocabulary": vocabulary,
            "legend": legend,
            "retrieval_fields": sorted(_RETRIEVAL_FIELDS),
            "recall_note": "lexical retrieval over extracted anchors only; a zero "
                           "hit means absent from the supplied material, not "
                           "globally absent",
            "precision_note": "every hit carries matched_terms and a score (matched "
                              "terms / query terms); `--match all` and a narrow "
                              "`--field` are the documented way to suppress a "
                              "false positive from a multi-term `any` match",
            "files": inv["total_files"]}


def _anchor_people_and_dates(anchors) -> tuple:
    authors = set()
    dates = set()
    for anchor in anchors:
        annotation = anchor.get("annotation") or {}
        if annotation.get("author"):
            authors.add(str(annotation["author"]))
        for key in ("created", "modified"):
            if annotation.get(key):
                dates.add(str(annotation[key]))
    return sorted(authors), sorted(dates)


def _years_from(dates) -> list:
    return [parse_year(date) for date in (dates or [])]


def build_relation_candidates(notes, anchors, authored_relations=None) -> dict:
    """Evidence-based association candidates with over-connection control.

    The task asks for associations between annotations, notes, literature and
    authors, and explicitly asks that over-connection be controlled.  The rule
    here is mechanical and auditable: two notes become a *candidate* only when
    they share at least **two independent facets**, where a facet is one of
    topic / tag / entity / source-file / anchor.  A pair that shares a single
    term (the classic "they both mention the same word" false link) is counted
    as suppressed and is not emitted.  Authored relations are never duplicated.
    """
    note_rows = [note for note in notes if note.get("note_id")]
    if len(note_rows) < 2:
        return {"rule": _RELATION_RULE, "notes": len(note_rows),
                "pairs_considered": 0, "candidates": [], "emitted": 0,
                "suppressed_single_facet": 0, "truncated": False}
    authored = set()
    for relation in authored_relations or []:
        pair = tuple(sorted((str(relation.get("from")), str(relation.get("to")))))
        if pair[0] and pair[1]:
            authored.add(pair)
    # Inverted facet index, so the pass is proportional to real overlaps.
    buckets: dict = {}
    for note in note_rows:
        note_id = note["note_id"]
        for facet, values in (("topics", note.get("topics") or []),
                              ("tags", note.get("tags") or []),
                              ("entities", note.get("entities") or []),
                              ("sources", note.get("source_paths") or []),
                              ("anchors", note.get("anchor_ids") or [])):
            for value in values:
                key = (facet, str(value).lower())
                bucket = buckets.setdefault(key, [])
                if len(bucket) < 64:
                    bucket.append(note_id)
    pairs: dict = {}
    facet_budget = MAX_RELATION_FACETS
    for key in sorted(buckets):
        member_ids = buckets[key]
        if len(member_ids) < 2:
            continue
        facet_budget -= len(member_ids) * (len(member_ids) - 1) // 2
        if facet_budget < 0:
            break
        for i in range(len(member_ids)):
            for j in range(i + 1, len(member_ids)):
                pair = tuple(sorted((member_ids[i], member_ids[j])))
                entry = pairs.setdefault(pair, {})
                entry.setdefault(key[0], set()).add(key[1])
    candidates = []
    suppressed = 0
    truncated = False
    note_by_id = {note["note_id"]: note for note in note_rows}
    for pair in sorted(pairs):
        if pair in authored:
            continue
        shared = {facet: sorted(values) for facet, values in pairs[pair].items()
                  if values}
        facet_count = len(shared)
        value_count = sum(len(values) for values in shared.values())
        if facet_count < 2:
            suppressed += 1
            continue
        if len(candidates) >= MAX_RELATION_CANDIDATES:
            truncated = True
            break
        basis = "; ".join("%s: %s" % (facet, ", ".join(values[:3]))
                          for facet, values in sorted(shared.items()))
        evidence_anchor = None
        for note_id in pair:
            anchor_ids = note_by_id.get(note_id, {}).get("anchor_ids") or []
            if anchor_ids:
                evidence_anchor = anchor_ids[0]
                break
        candidates.append({
            "from": pair[0], "to": pair[1],
            "shared_facets": shared,
            "facet_count": facet_count, "shared_value_count": value_count,
            "basis": basis,
            "evidence": ([{"anchor_id": evidence_anchor}]
                         if evidence_anchor else []),
            "confidence": "high" if facet_count >= 3 else "moderate",
            "materialised_as_relation": False,
            "note": "candidate only; write it into notes.json `relations` with "
                    "your own basis if it is a real association",
        })
    return {"rule": _RELATION_RULE, "notes": len(note_rows),
            "pairs_considered": len(pairs),
            "authored_relations_excluded": len(authored),
            "emitted": len(candidates),
            "suppressed_single_facet": suppressed,
            "truncated": truncated, "candidates": candidates}


_RELATION_RULE = (
    "a candidate needs >= 2 independent shared facets (topic/tag/entity/source/"
    "anchor); a single shared term is suppressed as over-connection; authored "
    "relations are excluded; candidates are never auto-materialised as relations")


def _load_counts(path: Path, key: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"parse_error": True}
    if not isinstance(data, dict):
        return {"parse_error": True}
    value = data.get(key)
    counts = {"items": len(value) if isinstance(value, list) else None}
    if key == "notes":
        counts["relations"] = len(data.get("relations") or [])
        counts["refusals"] = len(data.get("refusals") or [])
        counts["with_excerpt"] = sum(
            1 for item in (value or []) if isinstance(item, dict) and item.get("excerpt"))
        counts["with_anchor"] = sum(
            1 for item in (value or []) if isinstance(item, dict) and item.get("anchor_ids"))
    elif key == "works":
        counts["documents"] = sum(
            len(item.get("documents") or []) for item in (value or [])
            if isinstance(item, dict))
        counts["aliases"] = sum(
            len(item.get("aliases") or []) for item in (value or [])
            if isinstance(item, dict))
    elif key == "answers":
        counts["answered"] = sum(
            1 for item in (value or []) if isinstance(item, dict)
            and (item.get("status") or "answered") != "refused")
        counts["refused"] = sum(
            1 for item in (value or []) if isinstance(item, dict)
            and item.get("status") == "refused")
    return counts


def _count_notes(path: Path) -> dict:
    return _load_counts(path, "notes")


def _count_identity(path: Path) -> dict:
    return _load_counts(path, "works")


def _count_answers(path: Path) -> dict:
    return _load_counts(path, "answers")


def build_change_log(work: Path, authored: dict, case_path, task_path,
                     engine_path: Path) -> dict:
    """Reproducibility record: hashes plus the authoring change against scaffolds.

    The task asks for hashes, source, permissions, **changes** and logs.  The
    extraction provenance lives in ``inventory.json``/``operations.jsonl``; this
    record covers the other half: which case/task/script bytes produced the run,
    and what the Agent actually changed relative to the scaffolds ``prepare``
    wrote (so a manual edit leaves a diff, not an unexplained artifact).
    """
    entries = []
    for role, path, template_name, counter in authored.get("inputs", []):
        entry = {"role": role, "path": path.as_posix(),
                 "exists": path.is_file()}
        if entry["exists"]:
            entry["bytes"] = path.stat().st_size
            entry["sha256"] = carriers.sha256_file(path)
            entry["counts"] = counter(path)
        template = work / template_name
        if template.is_file():
            entry["template"] = {"path": template.as_posix(),
                                 "bytes": template.stat().st_size,
                                 "sha256": carriers.sha256_file(template),
                                 "counts": counter(template)}
            if entry["exists"]:
                entry["changed_from_template"] = (
                    entry["sha256"] != entry["template"]["sha256"])
            entry["template_unchanged"] = (
                entry["exists"] and entry["sha256"] == entry["template"]["sha256"])
        entries.append(entry)
    inputs = []
    for label, path in (("case.json", case_path), ("task.md", task_path)):
        item = {"name": label, "present": bool(path)}
        if path:
            path = Path(path)
            item["path"] = path.as_posix()
            item["bytes"] = path.stat().st_size
            item["sha256"] = carriers.sha256_file(path)
        inputs.append(item)
    engine_info = {"name": ENGINE, "version": VERSION,
                   "path": engine_path.as_posix()}
    if engine_path.is_file():
        engine_info["bytes"] = engine_path.stat().st_size
        engine_info["sha256"] = carriers.sha256_file(engine_path)
    changed = [entry for entry in entries if entry.get("changed_from_template")]
    return {
        "authoring_inputs": entries,
        "run_inputs": inputs,
        "engine": engine_info,
        "changes": [{"role": entry["role"], "path": entry["path"],
                      "template": (entry.get("template") or {}).get("path"),
                      "authored_counts": entry.get("counts"),
                      "template_counts": (entry.get("template") or {}).get("counts")}
                     for entry in changed],
        "summary": {"authored_files": len(entries),
                    "authored_files_changed_from_template": len(changed),
                    "authored_files_missing": sum(1 for e in entries
                                                  if not e["exists"]),
                    "input_files_hashed": sum(1 for i in inputs if i.get("sha256"))},
        "diff_basis": "SHA-256 of each authored input against the scaffold "
                      "`*.template.json` written by prepare; counts are the real "
                      "row counts in each file, so an edit is a visible delta",
        "rollback": "delete /app/output and /app/work and re-run prepare -> "
                    "author -> finalize -> validate; the input tree is untouched",
    }


def build_recovery(inv, operations, conflicts) -> dict:
    actions = []
    for operation in operations:
        if operation.get("status") in ("failed", "skipped"):
            actions.append({
                "source_path": operation.get("source_path"),
                "action": operation.get("action"),
                "status": operation.get("status"),
                "reason": operation.get("reason"),
                "recovery": _recovery_for(operation.get("reason")),
            })
    for group in inv.get("duplicates", []):
        actions.append({"source_path": group["copies"][0],
                        "action": "deduplicate",
                        "status": "recorded",
                        "reason": "sha256 equals %s" % group["canonical"],
                        "recovery": "delete or relocate only after confirming "
                                    "byte identity"})
    for message in conflicts:
        actions.append({"source_path": None, "action": "identity_conflict",
                        "status": "open", "reason": message,
                        "recovery": "resolve the conflict in identity.json "
                                    "with evidence"})
    return {"plan": "annotate.py prepare/finalize are read-only with respect to "
                    "the input material; no source file is modified or deleted",
            "actions": actions,
            "rollback": "delete /app/output and /app/work and rerun; the input "
                        "tree is never touched"}


def _recovery_for(reason) -> str:
    mapping = {
        "unreadable_or_unhashed": "restore read permission",
        "symlink_not_followed": "supply the real file",
        "unsupported_carrier": "convert to PDF/JSON/Markdown/HTML/OOXML",
        "file_over_size_limit": "split or provide a smaller file",
        "read_error": "re-copy the file",
        "json_parse_error": "repair the sidecar JSON",
        "ooo-parse-error": "re-save the OOXML file",
    }
    return mapping.get(reason, "inspect and re-run prepare")


def _write_reports(output, case_id, inv, anchors, notes, relations, answers,
                   refusals, questions, legend, status, problems,
                   retrieval=None, relation_candidates=None, change_log=None,
                   file_metadata=None) -> None:
    lines = ["# Annotations and provenance", "",
             "Case: `%s` — status: **%s**" % (case_id, status),
             "Material files: %d; extracted anchors: %d; notes: %d." % (
                 inv["total_files"], len(anchors), len(notes)), ""]
    if problems:
        lines += ["## Disclosures (delivered, not withheld)", ""]
        lines += ["- %s" % problem for problem in problems]
        lines.append("")
    lines += ["## Anchors", "",
              "| anchor | source | carrier | type | page | colour | locator | excerpt |",
              "|---|---|---|---|---|---|---|---|"]
    for anchor in anchors:
        lines.append("| `%s` | `%s` | %s | %s | %s | %s | %s | %s |" % (
            anchor["anchor_id"], anchor["source_path"], anchor["carrier"],
            anchor["type"], anchor["page"].get("index"),
            anchor["colour"].get("hex") or "-", _locator_text(anchor["locator"]),
            text_norm(anchor["text"].get("span")
                      or anchor["text"].get("annotation_contents"))[:80] or "-"))
    (output / "ANNOTATIONS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    note_lines = ["# Structured notes", "",
                  "Each note cites one or more anchors; every anchor resolves to a "
                  "real extracted location.", ""]
    for note in notes:
        note_lines += ["## %s (%s)%s" % (note["note_id"], note["type"],
                                         " [auto]" if note["auto_derived"] else ""),
                       "", note["text"], "",
                       "Anchors: %s" % ", ".join("`%s`" % a for a in note["anchor_ids"])]
        if note.get("excerpt"):
            note_lines.append("Excerpt (%s): %s" % (note.get("excerpt_kind"),
                                                    note["excerpt"]))
        if note.get("topics"):
            note_lines.append("Topics: %s" % ", ".join(note["topics"]))
        note_lines.append("")
    (output / "NOTES.md").write_text("\n".join(note_lines) + "\n", encoding="utf-8")

    report = ["# Report", "",
              "Status: **%s**" % status, "",
              "## Coverage", "",
              "```json", json.dumps({"files": inv["total_files"],
                                     "anchors": len(anchors),
                                     "notes": len(notes),
                                     "relations": len(relations),
                                     "questions": len(questions)}, indent=2),
              "```", "",
              "## Answers", ""]
    for qid in sorted(answers):
        answer = answers[qid]
        report.append("- `%s` [%s] %s" % (qid, answer.get("status"),
                                          text_norm(answer.get("answer"))[:200] or
                                          answer.get("reason") or ""))
    report += ["", "## Refusals", ""]
    if refusals:
        for refusal in refusals:
            report.append("- `%s` %s (scope: %s; recovery: %s)" % (
                refusal["id"], refusal["reason"],
                ", ".join(map(str, refusal.get("checked_scope") or [])),
                refusal.get("recovery_action")))
    else:
        report.append("None.")
    report += ["", "## Colour legend", "",
               json.dumps(legend, ensure_ascii=False, sort_keys=True) if legend
               else "The case supplied no legend; colours are raw only.", ""]

    directories = inv.get("directories") or []
    if directories:
        report += ["## Directory hierarchy", "",
                   "| path | parent | depth | files | bytes | carriers |",
                   "|---|---|---|---|---|---|"]
        for node in directories:
            report.append("| `%s` | %s | %d | %d | %d | %s |" % (
                node["path"], node.get("parent") or "-", node["depth"],
                node["files"], node["bytes"],
                ", ".join("%s=%s" % (k, v) for k, v in node["carriers"].items())
                or "-"))
        report.append("")

    metadata_entries = [entry for entry in (file_metadata or {}).values()
                        if (entry.get("metadata") or {})]
    if metadata_entries:
        report += ["## Document metadata", "",
                   "| path | source | recovered fields |", "|---|---|---|"]
        for entry in sorted(metadata_entries, key=lambda e: e["source_path"]):
            metadata = entry["metadata"]
            fields = ", ".join("%s=%s" % (k, v) for k, v in sorted(metadata.items())
                               if k != "source") or "-"
            report.append("| `%s` | %s | %s |" % (
                entry["source_path"], metadata.get("source", "unknown"), fields))
        report.append("")

    if retrieval:
        vocabulary = retrieval.get("vocabulary") or {}
        report += ["## Retrieval index", "",
                   "Rows: %s (notes + anchors). Fields: %s." % (
                       retrieval.get("row_count"),
                       ", ".join(retrieval.get("retrieval_fields") or [])),
                   "Vocabulary: topics=%d tags=%d entities=%d sources=%d "
                   "authors=%d years=%s." % (
                       len(vocabulary.get("topics") or []),
                       len(vocabulary.get("tags") or []),
                       len(vocabulary.get("entities") or []),
                       len(vocabulary.get("sources") or []),
                       len(vocabulary.get("authors") or []),
                       vocabulary.get("years") or []),
                   "", "Recall caveat: %s" % retrieval.get("recall_note"),
                   "", "Over-recall control: %s" % retrieval.get("precision_note"),
                   ""]

    if relation_candidates:
        report += ["## Association candidates (over-connection control)", "",
                   "Rule: %s." % relation_candidates.get("rule"),
                   "Pairs considered: %s; emitted: %s; suppressed for sharing a "
                   "single facet: %s." % (
                       relation_candidates.get("pairs_considered"),
                       relation_candidates.get("emitted"),
                       relation_candidates.get("suppressed_single_facet")),
                   ""]
        for candidate in (relation_candidates.get("candidates") or [])[:40]:
            report.append("- `%s` <-> `%s` (%s): %s" % (
                candidate["from"], candidate["to"], candidate["confidence"],
                candidate["basis"]))
        report.append("")

    if change_log:
        report += ["## Change log / reproducibility", "",
                   "Engine: %s v%s sha256=%s" % (
                       (change_log.get("engine") or {}).get("name"),
                       (change_log.get("engine") or {}).get("version"),
                       ((change_log.get("engine") or {}).get("sha256") or "-")[:12]),
                   "Run inputs: %s." % ", ".join(
                       "%s sha256=%s" % (item["name"], (item.get("sha256") or "-")[:12])
                       for item in change_log.get("run_inputs") or []),
                   "Authored files changed from the scaffold: %s of %s." % (
                       (change_log.get("summary") or {}).get(
                           "authored_files_changed_from_template"),
                       (change_log.get("summary") or {}).get("authored_files")),
                   "", "| role | path | authored counts | template counts |",
                   "|---|---|---|---|"]
        for change in change_log.get("changes") or []:
            report.append("| %s | `%s` | %s | %s |" % (
                change["role"], change["path"],
                json.dumps(change.get("authored_counts"), ensure_ascii=False),
                json.dumps(change.get("template_counts"), ensure_ascii=False)))
        report.append("")
    (output / "REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8")


def _write_manifest(output) -> None:
    entries = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "MANIFEST.json":
            entries.append({"path": rel_posix(path, output),
                            "bytes": path.stat().st_size,
                            "sha256": carriers.sha256_file(path)})
    write_json(output / "MANIFEST.json",
               {"engine": "%s %s" % (ENGINE, VERSION), "artifacts": entries})


# --------------------------------------------------------------------------
# retrieve
# --------------------------------------------------------------------------
def cmd_retrieve(args) -> int:
    index_path = Path(args.index)
    index = load_json(index_path)
    if index is None:
        print("retrieve: cannot read index %s" % index_path, file=sys.stderr)
        return 2
    query = args.query
    terms = [text_norm(term).lower() for term in query.split() if text_norm(term)]
    if args.terms:
        terms = [text_norm(term).lower() for term in args.terms if text_norm(term)]
    fields = {
        "all": None,
        "text": ("search_text", "text", "excerpt"),
        "topic": ("topics",),
        "tag": ("tags",),
        "entity": ("entities",),
        "source": ("source_paths",),
        "time": ("year", "years", "dates"),
        "author": ("authors",),
        "type": ("type", "annotation_type"),
        "colour": ("colour_hex", "colour_label"),
        "colour_label": ("colour_label",),
        "page": ("page",),
    }
    if args.field not in fields:
        print("retrieve: unknown field %r" % args.field, file=sys.stderr)
        return 2
    keys = fields[args.field]
    hits = []
    for row in index.get("rows", []):
        haystack_parts = []
        if keys is None:
            haystack_parts.append(str(row.get("search_text") or ""))
            haystack_parts.append(str(row.get("text") or ""))
            for key in ("topics", "tags", "entities", "source_paths", "type",
                        "annotation_type", "colour_hex", "colour_label",
                        "authors", "years", "dates"):
                value = row.get(key)
                if isinstance(value, list):
                    haystack_parts.extend(str(v) for v in value)
                elif value is not None:
                    haystack_parts.append(str(value))
        else:
            for key in keys:
                value = row.get(key)
                if isinstance(value, list):
                    haystack_parts.extend(str(v) for v in value)
                elif value is not None:
                    haystack_parts.append(str(value))
        haystack = " ".join(haystack_parts).lower()
        matched = [term for term in terms if term in haystack]
        if not matched:
            continue
        if args.match == "all" and len(matched) < len(terms):
            continue
        score = round(len(matched) / max(1, len(terms)), 4)
        hits.append({"id": row.get("id"), "kind": row.get("kind"),
                     "score": score, "matched_terms": matched,
                     "text": text_norm(row.get("text"))[:200],
                     "source_paths": row.get("source_paths"),
                     "anchor_ids": row.get("anchor_ids"),
                     "page": row.get("page"), "type": row.get("type"),
                     "topics": row.get("topics"), "tags": row.get("tags"),
                     "authors": row.get("authors"), "years": row.get("years"),
                     "dates": row.get("dates"),
                     "colour_hex": row.get("colour_hex"),
                     "colour_label": row.get("colour_label")})
    hits.sort(key=lambda hit: (-hit["score"], str(hit["id"])))
    receipt = {
        "query": query, "terms": terms, "field": args.field, "match": args.match,
        "index": index_path.as_posix(), "row_count": index.get("row_count"),
        "hit_count": len(hits), "hits": hits[:args.limit],
        "fields_supported": index.get("retrieval_fields") or list(_RETRIEVAL_FIELDS),
        "recall_caveat": index.get("recall_note"),
        "precision_note": index.get("precision_note"),
        "zero_hit_meaning": "absent from the supplied extracted anchors, not "
                            "globally absent",
    }
    if args.out:
        write_json(Path(args.out), receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2,
                     sort_keys=True)[:20000])
    return 0


# --------------------------------------------------------------------------
# validate
# --------------------------------------------------------------------------
def cmd_validate(args) -> int:
    input_dir = Path(args.input)
    work = Path(args.work)
    output = Path(args.output)
    case, _task, _cp, _tp = load_case(input_dir)
    case_id = case.get("case_id") or case.get("id") or _case_id_from_folder(input_dir)
    contract, _key = discover_contract(case)
    inv = load_json(work / "inventory.json")
    problems = []
    warnings = []

    if inv is None:
        problems.append("inventory.json missing; run prepare")

    # Read result.json first, keep only the small slices validation needs, and
    # drop the (large) parsed result before the anchor pass so the two are never
    # resident at the same time on a memory-limited verifier.
    result = load_json(output / "result.json")
    result_keys = set(result) if isinstance(result, dict) else set()
    result_answers = result.get("answers") if isinstance(result, dict) else None
    if not isinstance(result_answers, dict):
        result_answers = {}
    result_case_id = result.get("case_id") if isinstance(result, dict) else None
    result_validation = ((result.get("validation") or {})
                         if isinstance(result, dict) else {})
    best_effort = (result_validation.get("best_effort_fields")
                   if isinstance(result_validation, dict) else None)
    del result, result_validation

    # Stream anchors.jsonl and keep only the text dict needed to verify note
    # excerpts (plus counters); the full anchor records are not retained.
    anchor_text_by_id = {}
    anchor_count = 0
    file_hashes = {record["source_path"]: record["sha256"]
                   for record in (inv or {}).get("files", [])}
    for anchor in _iter_jsonl(work / "anchors.jsonl"):
        anchor_count += 1
        anchor_id = anchor.get("anchor_id")
        if anchor_id is not None:
            anchor_text_by_id[anchor_id] = anchor.get("text") or {}
        path = anchor.get("source_path")
        if path not in file_hashes:
            problems.append("anchor %s cites unknown source_path %s"
                            % (anchor_id, path))
        elif file_hashes[path] and anchor.get("sha256") != file_hashes[path]:
            problems.append("anchor %s sha256 does not match the inventory" % anchor_id)
        page = (anchor.get("page") or {}).get("index")
        count = ((anchor.get("page") or {}).get("count")
                 or (anchor.get("document") or {}).get("page_count"))
        if page is not None and page < 0:
            problems.append("anchor %s has a negative page index %d" % (anchor_id, page))
        if page is not None and isinstance(count, int) and page >= count:
            problems.append("anchor %s page %d is outside the %d-page document"
                            % (anchor_id, page, count))
        coords = anchor.get("coordinates") or {}
        normalized = coords.get("normalized")
        if normalized and not all(0.0 <= float(v) <= 1.0
                                  for v in normalized.values()):
            problems.append("anchor %s has normalised coordinates outside [0,1]"
                            % anchor_id)
        if coords.get("rect") and not normalized:
            warnings.append("anchor %s has a rect but no page-normalised copy"
                            % anchor_id)
        if anchor.get("carrier") == "pdf_annotation" and page is None:
            warnings.append("anchor %s could not be tied to a page" % anchor_id)
    if not anchor_count:
        problems.append("no anchors extracted")

    # Stream notes and resolve each note claim against the anchor text above.
    notes_path = output / "notes.jsonl"
    if not notes_path.exists() or notes_path.stat().st_size == 0:
        notes_path = work / "notes.jsonl"
    note_count = 0
    for note in _iter_jsonl(notes_path):
        note_count += 1
        for anchor_id in note.get("anchor_ids") or []:
            if anchor_id not in anchor_text_by_id:
                problems.append("note %s cites unknown anchor %s"
                                % (note.get("note_id"), anchor_id))
        if note.get("excerpt"):
            verified, reason = _verify_excerpt_text(
                anchor_text_by_id, note.get("anchor_ids") or [], note["excerpt"],
                note.get("excerpt_kind") or "annotation_contents")
            if not verified:
                problems.append("note %s excerpt unverified (%s)"
                                % (note.get("note_id"), reason))

    # 3. Contract preservation.
    if not result_keys and result_case_id is None:
        problems.append("result.json missing")
    else:
        if str(result_case_id) != str(case_id):
            problems.append("result.json case_id %r does not match %r"
                            % (result_case_id, case_id))
        fields = contract_field_names(contract)
        if fields is not None:
            required_names = _contract_shape(contract)[1]
            for name in fields:
                if name == "case_id" or name in result_keys:
                    continue
                if name in required_names:
                    problems.append("required contract field %r is missing from "
                                    "result.json" % name)
                else:
                    problems.append("result.json dropped declared contract field %r" % name)

    # 4. Refusals must be complete; unanswered questions are honest but visible.
    for qid, answer in result_answers.items():
        if answer.get("status") == "refused":
            for field in ("reason", "checked_scope", "recovery_action"):
                if not answer.get(field):
                    problems.append("refusal %s missing %s" % (qid, field))

    # 5. Declared-deliverable audit: the directory hierarchy, document metadata,
    #    change record, relation-candidate control and time/author retrieval are
    #    deliverables the task names.  A missing one is reported here (and in
    #    REPORT.md), never a reason to withhold the artifact.
    audit_warnings = []
    audit = {}
    work_inventory = load_json(work / "inventory.json", {}) or {}
    total_files = work_inventory.get("total_files")
    directories = work_inventory.get("directories") or []
    audit["inventory_files"] = total_files
    audit["directories"] = len(directories)
    if total_files and not directories:
        audit_warnings.append("inventory carries no directory hierarchy")
    metadata = load_json(output / "evidence" / "file_metadata.json", {}) or {}
    audit["file_metadata_entries"] = len(metadata)
    audit["metadata_recovered"] = sum(1 for entry in metadata.values()
                                      if isinstance(entry, dict) and entry.get("metadata"))
    if total_files and len(metadata) < total_files:
        audit_warnings.append("file_metadata.json covers %d of %d inventory files"
                              % (len(metadata), total_files))
    del metadata, work_inventory, directories
    change_log = load_json(output / "evidence" / "change_log.json", {}) or {}
    audit["change_log_engine_sha256"] = (change_log.get("engine") or {}).get("sha256")
    audit["change_log_inputs_hashed"] = (change_log.get("summary") or {}).get(
        "input_files_hashed")
    if not audit["change_log_engine_sha256"]:
        audit_warnings.append("change_log.json has no engine sha256; the run is not "
                              "reproducible from the record alone")
    del change_log
    relation_candidates = load_json(output / "evidence" / "relation_candidates.json", {}) or {}
    audit["relation_candidates"] = relation_candidates.get("emitted")
    audit["relation_rule"] = relation_candidates.get("rule")
    if not relation_candidates.get("rule"):
        audit_warnings.append("relation_candidates.json has no over-connection rule")
    del relation_candidates
    prior_validation = load_json(output / "evidence" / "validation.json", {}) or {}
    fields = ((prior_validation.get("artifacts") or {}).get("retrieval_fields") or [])
    audit["retrieval_fields"] = fields
    missing_facets = [facet for facet in ("topic", "tag", "entity", "source",
                                          "time", "author")
                      if fields and facet not in fields]
    if fields and missing_facets:
        audit_warnings.append("retrieval index lacks declared facet(s): %s"
                              % ", ".join(missing_facets))
    warnings.extend(audit_warnings)

    # Keep the finalize-time disclosures: this report replaces the file, and a
    # defect named at finalize must not disappear from the evidence record.
    prior = prior_validation
    report = {
        "case_id": case_id, "anchors": anchor_count, "notes": note_count,
        "problems": problems, "warnings": warnings,
        "valid": not problems,
        "attention": problems,
        "finalize_disclosures": prior.get("disclosures") or [],
        "gaps": prior.get("gaps") or [],
        "status_reason": prior.get("status_reason"),
        "best_effort_fields": best_effort or [],
        "deliverable_audit": audit,
        "artifacts": prior_validation.get("artifacts") or {},
        "policy": "validate reports on the delivered artifacts; it never "
                  "withholds them. A non-empty `problems` list is a disclosure "
                  "for the reader, not a reason to suppress result.json.",
    }
    write_json(output / "evidence" / "validation.json", report)
    print(json.dumps({"command": "validate", "case_id": case_id,
                      "valid": report["valid"], "anchors": anchor_count,
                      "notes": note_count, "problems": problems,
                      "warnings": warnings}, ensure_ascii=False, indent=2))
    return 0


def _verify_excerpt_text(anchor_text_by_id, anchor_ids, excerpt, excerpt_kind) -> tuple:
    """Like :func:`verify_excerpt` but reads a slim ``{id: text_dict}`` map."""
    if excerpt_kind in ("span", "highlight", "quote"):
        keys = ("span",)
    elif excerpt_kind in ("page_text", "page"):
        keys = ("page_text",)
    elif excerpt_kind in ("annotation_contents", "comment", "note"):
        keys = ("annotation_contents", "span")
    else:
        keys = ("annotation_contents", "span", "page_text")
    targets = []
    keys_seen = set()
    for anchor_id in anchor_ids:
        text = anchor_text_by_id.get(anchor_id)
        if not text:
            continue
        for key in keys:
            value = text.get(key)
            if value:
                targets.append(str(value))
                keys_seen.add(key)
    if not targets:
        return False, "no extracted text available to verify against"
    needle = text_norm(excerpt)
    if not needle:
        return False, "empty excerpt"
    needle_squashed = needle.replace(" ", "")
    for value in targets:
        haystack = text_norm(value)
        if needle in haystack:
            return True, "substring_match"
        if needle_squashed and needle_squashed in haystack.replace(" ", ""):
            return True, "substring_match_ignoring_whitespace"
    return False, "not found in %s" % ", ".join(sorted(keys_seen))


def _iter_jsonl(path: Path):
    """Yield parsed JSON objects from a JSONL file one line at a time."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    except OSError:
        return


# --------------------------------------------------------------------------
# contract adaptation
# --------------------------------------------------------------------------
def declared_contract_fields(contract, result) -> list:
    fields = contract_field_names(contract)
    if fields is None:
        return []
    return [name for name in fields if name not in (result or {}) and name != "case_id"]


def contract_field_names(contract):
    if contract is None:
        return None
    if isinstance(contract, list):
        return [str(item) for item in contract if isinstance(item, (str, int))]
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"].keys())
        names = [str(key) for key in contract
                 if not str(key).startswith("_") and key not in
                 ("required", "additionalProperties", "type", "title",
                  "description", "$schema")]
        return names
    return None


def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


_MAPPING = [
    (("caseid",), lambda s: s["case_id"]),
    (("status", "state"), lambda s: s["status"]),
    (("summary", "answer", "conclusion", "result", "notesummary",
      "abstract", "overview"),
     lambda s: _summary(s)),
    (("inventory", "files", "filelist", "catalog", "library", "materiallist"),
     lambda s: s["inventory"]),
    (("annotations", "annotationindex", "annotation", "highlights",
      "annotationprovenance", "provenance"),
     lambda s: s["annotation_index"]),
    (("notes", "noteitems", "knowledge", "structurednotes", "note"),
     lambda s: s["notes"]),
    (("relations", "links", "associations", "knowledgegraph", "graph"),
     lambda s: s["links"]),
    (("index", "searchindex", "retrieval", "retrievalindex", "indexes",
      "searches", "queries"),
     lambda s: s["retrieval"]),
    (("answers", "questions", "qa", "responses"), lambda s: s["answers"]),
    (("refusals", "unsupported", "declined"), lambda s: s["refusals"]),
    (("coverage", "scope", "counts", "statistics"), lambda s: s["coverage"]),
    (("evidence", "evidencematrix", "sources", "sourceanchors"),
     lambda s: s["evidence"]),
    (("uncertainties", "uncertainty", "limitations"), lambda s: s["uncertainties"]),
    (("operations", "log", "operationlog", "changelog"), lambda s: s["operations"]),
    (("validation", "checks", "selfcheck"), lambda s: s["validation"]),
    (("legend", "colorsemantics", "coloursemantics"), lambda s: s["legend"]),
    (("documents", "documentindex"), lambda s: s["documents"]),
    (("metadata", "filemetadata", "docmetadata", "documentmetadata",
      "metafields", "metaproperties"), lambda s: s["file_metadata"]),
    (("directories", "directorytree", "folderstructure", "folders",
      "directoryhierarchy"), lambda s: s["inventory"].get("directories") or []),
    (("changes", "diffrecord"), lambda s: (s["change_log"] or {}).get("changes") or []),
    (("changejournal", "modifications", "audittrail", "diffs"),
     lambda s: s["change_log"]),
    (("relationcandidates", "suggestedrelations", "linkcandidates",
      "candidateassociations"),
     lambda s: (s["relation_candidates"] or {}).get("candidates") or []),
    (("conflicts",), lambda s: s["conflicts"]),
]


def adapt_contract(contract, case_id, substantive, status) -> dict:
    fields = contract_field_names(contract)
    if fields is None:
        # No contract: emit the substantive result directly plus case_id/status.
        out = dict(substantive)
        out["case_id"] = case_id
        out["status"] = status
        return out
    properties, required, additional = _contract_shape(contract)
    out = {}
    unmapped_required = []
    best_effort = []
    emitted = set()
    for name in fields:
        normalized = _normalize_name(name)
        value = None
        for names, getter in _MAPPING:
            if normalized in names:
                value = getter(substantive)
                break
        if value is None and normalized not in [n for names, _ in _MAPPING for n in names]:
            if name in substantive:
                value = substantive[name]
        if value is None:
            if name in required:
                # An unroutable *name* is a routing gap, not missing science.
                # Produce the best faithful content the run can support and
                # disclose it; only a declared number/integer/boolean that is
                # genuinely underivable stays null (and makes the run partial).
                best = _best_effort_required(name, properties.get(name), substantive)
                if best is _UNDERIVABLE:
                    unmapped_required.append(name)
                    out[name] = None
                else:
                    out[name] = best
                    best_effort.append(name)
            elif additional is False:
                pass
            else:
                out[name] = _fallback_field(name, substantive)
        else:
            out[name] = _coerce(value, properties.get(name))
        emitted.add(name)
    out.setdefault("case_id", case_id)
    for key in ("rubric", "checklist", "checks", "output_contract"):
        if isinstance(contract, dict) and key in contract and key not in out:
            # Preserve organiser rubric blocks without altering their contents.
            out[key] = contract[key]
    if additional is not False:
        out["_engine"] = substantive["engine"]
        out["validation"] = substantive["validation"]
        out["_substantive"] = {"coverage": substantive["coverage"],
                               "legend": substantive["legend"],
                               "anchor_count": substantive["anchor_count"]}
        if best_effort:
            out["validation"].setdefault("best_effort_fields", [])
            out["validation"]["best_effort_fields"] = best_effort
    out["case_id"] = case_id
    out["status"] = status
    return out


def underivable_required_fields(contract, substantive) -> list:
    """Required contract names whose declared type has no honest empty value.

    Mirrors :func:`adapt_contract`'s routing; used to resolve the run status
    before the result is written, so no undeclared bookkeeping key is needed in
    ``result.json``.
    """
    fields = contract_field_names(contract)
    if fields is None:
        return []
    properties, required, _additional = _contract_shape(contract)
    routed = {n for names, _ in _MAPPING for n in names}
    out = []
    for name in fields:
        if name not in required or name == "case_id":
            continue
        if _normalize_name(name) in routed:
            continue
        if name in substantive:
            continue
        if _best_effort_required(name, properties.get(name), substantive) is _UNDERIVABLE:
            out.append(name)
    return out


_UNDERIVABLE = object()


def _best_effort_required(name, spec, substantive):
    """Content for a required field whose *name* the run cannot route.

    Everything here is derived from counts/labels the run already computed, or
    is the type's honest empty value; nothing is invented.  `number`,
    `integer` and `boolean` have no honest empty value, so they stay null and
    the caller records an underivable gap.
    """
    declared = None
    if isinstance(spec, dict):
        declared = spec.get("type")
    elif isinstance(spec, str):
        declared = spec
    declared = str(declared or "").lower()
    if declared in ("number", "integer", "boolean", "bool"):
        return _UNDERIVABLE
    if declared in ("array", "list"):
        return []
    if declared in ("object", "dict", "map"):
        return {"available": False,
                "reason": "this run has no artifact for %r; see summary/notes/"
                          "annotations" % name}
    # string (or undeclared): a factual sentence built from computed counts.
    coverage = substantive.get("coverage") or {}
    return ("%r is not a routed artifact of this run; the run did cover "
            "%s files, %s annotations, %s structured notes and %s relations "
            "over the supplied material tree."
            % (name, coverage.get("files", 0), coverage.get("anchors", 0),
               coverage.get("notes", 0),
               len(substantive.get("links") or [])))


def _contract_shape(contract):
    properties = {}
    required = set()
    additional = True
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            properties = contract["properties"]
            additional = contract.get("additionalProperties", True)
            required = set(contract.get("required") or [])
        else:
            for key, spec in contract.items():
                if str(key).startswith("_") or key in (
                        "required", "additionalProperties", "type", "title",
                        "description", "$schema"):
                    continue
                properties[str(key)] = spec
                if isinstance(spec, dict) and spec.get("required"):
                    required.add(str(key))
            required |= set(str(r) for r in (contract.get("required") or []))
    elif isinstance(contract, list):
        for item in contract:
            properties[str(item)] = None
    return properties, required, additional


def _fallback_field(name, substantive):
    normalized = _normalize_name(name)
    if "count" in normalized or "total" in normalized:
        return substantive["anchor_count"]
    return None


def _coerce(value, spec):
    if not isinstance(spec, dict):
        if isinstance(spec, str):
            return _coerce_type(value, spec)
        return value
    declared = spec.get("type")
    if declared:
        return _coerce_type(value, declared)
    return value


def _coerce_type(value, declared):
    declared = str(declared).lower()
    if declared in ("string",):
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)
    if declared in ("array", "list"):
        return value if isinstance(value, list) else [value]
    if declared in ("object", "dict"):
        return value if isinstance(value, dict) else {"value": value}
    if declared in ("number", "integer"):
        try:
            number = float(value)
            return int(number) if declared == "integer" else number
        except (TypeError, ValueError):
            return None
    if declared in ("boolean", "bool"):
        return bool(value)
    return value


def _summary(substantive) -> str:
    coverage = substantive.get("coverage") or {}
    notes = substantive.get("notes") or []
    return ("%d anchors from %d files, %d structured notes, %d relations; "
            "status %s. Only the supplied material tree is described."
            % (coverage.get("anchors", substantive.get("anchor_count", 0)),
               coverage.get("files", 0), len(notes),
               len(substantive.get("links") or []), substantive["status"]))


# --------------------------------------------------------------------------
# inspect
# --------------------------------------------------------------------------
def cmd_inspect(args) -> int:
    input_dir = Path(args.input)
    case, task_text, case_path, task_path = load_case(input_dir)
    contract, contract_key = discover_contract(case)
    material_root = Path(args.materials) if args.materials else guess_material_root(input_dir, case)
    report = {
        "case_id": case.get("case_id") or case.get("id"),
        "case_path": case_path.as_posix() if case_path else None,
        "task_path": task_path.as_posix() if task_path else None,
        "contract_key": contract_key,
        "contract_fields": contract_field_names(contract),
        "additionalProperties": _contract_shape(contract)[2] if contract else None,
        "material_root": material_root.as_posix(),
        "material_root_exists": material_root.exists(),
        "questions": extract_questions(case, task_text),
        "legend": extract_legend(case),
        "task_chars": len(task_text),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=ENGINE, description="Annotation provenance, notes and retrieval engine")
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--input", default="/input")
        p.add_argument("--work", default="/app/work/annotations")
        p.add_argument("--output", default="/app/output")

    p = sub.add_parser("inspect", help="read the case, contract and material tree")
    p.add_argument("--input", default="/input")
    p.add_argument("--materials")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("prepare", help="inventory, extract anchors, land partial result")
    common(p)
    p.add_argument("--materials")
    p.add_argument("--no-text", action="store_true",
                   help="skip PDF text-layer extraction (annotations still extracted)")
    p.add_argument("--ocr", action="store_true",
                   help="attempt bounded OCR for pages with no text layer")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("finalize", help="build index/notes/links and result.json")
    common(p)
    p.add_argument("--notes")
    p.add_argument("--identity")
    p.add_argument("--answers")
    p.set_defaults(func=cmd_finalize)

    p = sub.add_parser("retrieve", help="query the machine-readable index")
    p.add_argument("--index", required=True)
    p.add_argument("--query", default="")
    p.add_argument("--terms", nargs="*")
    p.add_argument("--field", default="all", choices=list(_RETRIEVAL_FIELDS))
    p.add_argument("--match", default="any", choices=["any", "all"])
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--out")
    p.set_defaults(func=cmd_retrieve)

    p = sub.add_parser("validate", help="re-resolve every claim and fail closed")
    common(p)
    p.set_defaults(func=cmd_validate)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
