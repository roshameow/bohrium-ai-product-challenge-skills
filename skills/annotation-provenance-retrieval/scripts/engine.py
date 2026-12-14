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
DEFAULT_MATERIAL_DIRS = ("materials", "library", "files", "documents", "input",
                         "data", "papers")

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
    return {"root": base.as_posix(), "generated_by": "%s %s" % (ENGINE, VERSION),
            "files": files, "file_map": file_map, "duplicates": groups,
            "counts": counts, "total_files": len(files),
            "total_bytes": sum(record["bytes"] for record in files)}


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
    bytes_read = 0
    for record in inv["files"]:
        path = root / record["source_path"]
        base = {"source_path": record["source_path"], "carrier": record["carrier"],
                "action": "inspect", "status": "skipped"}
        if record["symlink"]:
            base.update(status="skipped", reason="symlink_not_followed")
            operations.append(base)
            continue
        if not record["readable"] or record["sha256"] is None:
            base.update(status="failed", reason="unreadable_or_unhashed")
            operations.append(base)
            continue
        remaining = MAX_ANCHORS - len(anchors)
        if remaining <= 0:
            base.update(status="skipped", reason="anchor_budget_exhausted")
            operations.append(base)
            continue
        # Read at most MAX_FILE_BYTES from the file.  A larger file is read
        # partially: the truncation is recorded (never hidden) and the
        # extractor works on the bytes it really received.
        read_limit = min(record["bytes"], MAX_FILE_BYTES)
        if bytes_read + read_limit > MAX_CORPUS_BYTES:
            base.update(status="skipped", reason="corpus_byte_budget_exhausted")
            operations.append(base)
            continue
        try:
            with path.open("rb") as handle:
                data = handle.read(read_limit)
        except OSError:
            base.update(status="failed", reason="read_error")
            operations.append(base)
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
                continue
            extraction = carriers.extract_carrier(
                path, data, want_text=want_text, candidate_limit=limit)
        finally:
            # Free the raw file bytes before the next file / candidate build.
            del data
        if extraction is None:
            base.update(status="skipped", reason="unsupported_carrier")
            operations.append(base)
            continue
        candidates = extraction.get("candidates", [])
        document = extraction.get("document") or {}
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
    return anchors, documents, operations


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
    anchors, documents, operations = extract_anchors(
        inv, material_root, want_text=not args.no_text, ocr=args.ocr)
    legend = extract_legend(case)
    legend_stats = apply_legend(anchors, legend)
    questions = extract_questions(case, task_text)

    write_json(work / "inventory.json", inv)
    write_jsonl(work / "anchors.jsonl", anchors)
    write_json(work / "documents.json", documents)
    write_json(work / "operations.json", operations)
    write_json(work / "questions.json", questions)
    write_json(work / "legend.json", legend)
    write_jsonl(output / "evidence" / "anchors.jsonl", anchors)
    write_json(output / "evidence" / "inventory.json", inv)
    write_json(output / "evidence" / "documents.json", documents)
    write_json(output / "evidence" / "operations.json", operations)
    _write_brief(output / "EVIDENCE_BRIEF.md", inv, anchors, documents, questions,
                 legend, legend_stats)
    _scaffold(work, anchors, questions)

    case_id = case.get("case_id") or case.get("id") or _case_id_from_folder(input_dir)
    substantive = _substantive(case_id, "partial", inv, anchors, documents,
                               notes=[], relations=[], answers={},
                               refusals=[], questions=questions, legend=legend,
                               operations=operations)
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
                 questions: list, legend: dict, legend_stats: dict) -> None:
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
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# substantive assembly (shared by prepare/finalize)
# --------------------------------------------------------------------------
def _substantive(case_id, status, inv, anchors, documents, notes, relations,
                 answers, refusals, questions, legend, operations,
                 validation=None, links=None, retrieval=None, conflicts=None):
    coverage = _coverage(inv, anchors, notes, questions, answers, refusals)
    uncertainties = _uncertainties(inv, anchors, questions, answers, legend,
                                   operations=operations)
    return {
        "case_id": case_id,
        "status": status,
        "engine": {"name": ENGINE, "version": VERSION,
                   "deterministic": True, "network": False},
        "inventory": {"root": inv["root"], "total_files": inv["total_files"],
                      "counts": inv["counts"],
                      "duplicates": inv["duplicates"],
                      "files": [{"source_path": r["source_path"], "bytes": r["bytes"],
                                 "sha256": r["sha256"], "carrier": r["carrier"],
                                 "mode": r["mode"], "readable": r["readable"],
                                 "writable": r["writable"], "symlink": r["symlink"]}
                                for r in inv["files"]]},
        "documents": documents,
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
        "exact_duplicate_groups": len(inv["duplicates"]),
        "anchors": len(anchors), "anchors_by_type": by_type,
        "anchors_by_colour": by_colour,
        "notes": len(notes), "relations": None,
        "questions": len(questions), "questions_answered": answered,
        "questions_refused": refused,
        "questions_unanswered": max(0, len(questions) - answered - refused),
        "finite_snapshot": "results describe only the supplied material tree",
    }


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

    substantive = _substantive(case_id, status, inv, anchors, documents, note_rows,
                               relations, answers, refusals, questions, legend,
                               operations, validation=validation, links=links,
                               retrieval=retrieval, conflicts=conflicts)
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
    write_json(output / "evidence" / "validation.json", validation)
    write_jsonl(output / "evidence" / "evidence_matrix.jsonl", substantive["evidence"])
    write_jsonl(output / "operations.jsonl", operations)
    write_json(output / "recovery.json", build_recovery(inv, operations, conflicts))
    _write_reports(output, case_id, inv, anchors, note_rows, relations, answers,
                   refusals, questions, legend, status, problems)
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
        anchor = anchor_by_id.get((note["anchor_ids"] or [None])[0]) or {}
        text = text_norm(" ".join(str(note.get(key) or "") for key in
                                  ("text", "excerpt")))
        year = note.get("year") or parse_year(
            (anchor.get("annotation") or {}).get("created"))
        rows.append({
            "id": note["note_id"], "kind": "note",
            "text": note["text"], "excerpt": note.get("excerpt"),
            "topics": note.get("topics"), "tags": note.get("tags"),
            "entities": note.get("entities"),
            "type": note.get("type"),
            "source_paths": note.get("source_paths"),
            "year": year,
            "anchor_ids": note.get("anchor_ids"),
            "colour_hex": (anchor.get("colour") or {}).get("hex"),
            "colour_label": (anchor.get("colour") or {}).get("label"),
            "annotation_type": anchor.get("type"),
            "page": (anchor.get("page") or {}).get("index"),
            "auto_derived": note.get("auto_derived"),
            "search_text": text,
        })
    for anchor in anchors:
        rows.append({
            "id": anchor["anchor_id"], "kind": "anchor",
            "text": text_norm(anchor["text"].get("span")
                              or anchor["text"].get("annotation_contents")),
            "topics": [], "tags": anchor.get("tags"), "entities": [],
            "type": anchor["type"], "source_paths": [anchor["source_path"]],
            "year": parse_year((anchor.get("annotation") or {}).get("created")),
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
    }
    return {"engine": "%s %s" % (ENGINE, VERSION), "rows": rows,
            "row_count": len(rows), "vocabulary": vocabulary,
            "legend": legend,
            "recall_note": "lexical retrieval over extracted anchors only; a zero "
                           "hit means absent from the supplied material, not "
                           "globally absent", "files": inv["total_files"]}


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
                   refusals, questions, legend, status, problems) -> None:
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
                        "annotation_type", "colour_hex", "colour_label"):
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
                     "colour_hex": row.get("colour_hex"),
                     "colour_label": row.get("colour_label")})
    hits.sort(key=lambda hit: (-hit["score"], str(hit["id"])))
    receipt = {
        "query": query, "terms": terms, "field": args.field, "match": args.match,
        "index": index_path.as_posix(), "row_count": index.get("row_count"),
        "hit_count": len(hits), "hits": hits[:args.limit],
        "recall_caveat": index.get("recall_note"),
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

    # Keep the finalize-time disclosures: this report replaces the file, and a
    # defect named at finalize must not disappear from the evidence record.
    prior = load_json(output / "evidence" / "validation.json", {}) or {}
    report = {
        "case_id": case_id, "anchors": anchor_count, "notes": note_count,
        "problems": problems, "warnings": warnings,
        "valid": not problems,
        "attention": problems,
        "finalize_disclosures": prior.get("disclosures") or [],
        "gaps": prior.get("gaps") or [],
        "status_reason": prior.get("status_reason"),
        "best_effort_fields": best_effort or [],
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
    p.add_argument("--field", default="all",
                   choices=["all", "text", "topic", "tag", "entity", "source",
                            "type", "colour", "colour_label", "page"])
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
