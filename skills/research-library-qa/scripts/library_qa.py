#!/usr/bin/env python3
"""Lean, offline research-library QA helper.

One prepare command inventories and extracts the actual library, detects exact
copies and explicit version/alias evidence, retrieves across files, writes an
Agent-readable evidence brief, and lands an honest partial result early.
One finalize command validates Agent-authored atomic claims against stable
anchors and writes the final contract-preserving result.

Standard library only. Optional local commands: pdftotext, pdftoppm, tesseract.
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

VERSION = "2.1.0"
TEXT_EXT = {".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".html", ".htm", ".xml", ".tex", ".log", ".unknownext"}
OFFICE_EXT = {".docx", ".pptx", ".xlsx"}
CONTROL_NAMES = {"case.json", "task.md", "resources.yaml"}
MAX_FILES = 500
MAX_BYTES = 30 * 1024 * 1024
MAX_ANCHOR_CHARS = 1600
MAX_PDF_PAGES_OCR = 6


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stable_id(prefix: str, *parts: object, n: int = 12) -> str:
    raw = "\0".join(str(x) for x in parts).encode("utf-8", "replace")
    return prefix + hashlib.sha256(raw).hexdigest()[:n]


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def decode_text(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace"), "utf-8-replace"


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def run_command(args: list[str], timeout: int = 45) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, check=False)


def xml_text(blob: bytes) -> str:
    try:
        root = ET.fromstring(blob)
    except ET.ParseError:
        return ""
    pieces = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"t", "v"} and node.text:
            pieces.append(node.text)
        elif tag in {"p", "tr", "row"}:
            pieces.append("\n")
    return clean_text(" ".join(pieces).replace(" \n ", "\n"))


def paragraph_texts(text: str) -> list[str]:
    """Return stable paragraph-sized units without inventing page structure."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = [clean_text(x) for x in re.split(r"\n\s*\n", text) if clean_text(x)]
    if len(blocks) <= 1:
        blocks = [clean_text(x) for x in text.splitlines() if clean_text(x)]
    return blocks


def extract_office(path: Path) -> tuple[list[dict], str | None]:
    units = []
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if path.suffix.lower() == ".docx":
                name = "word/document.xml"
                if name not in names:
                    return [], "missing word/document.xml"
                root = ET.fromstring(zf.read(name))
                pno = 0
                for p in root.iter():
                    if p.tag.rsplit("}", 1)[-1] != "p":
                        continue
                    txt = clean_text(" ".join((n.text or "") for n in p.iter() if n.tag.rsplit("}", 1)[-1] == "t"))
                    if txt:
                        pno += 1
                        units.append({"locator": f"paragraph {pno}", "text": txt, "page": None})
            elif path.suffix.lower() == ".pptx":
                slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda x: int(re.search(r"(\d+)", x).group(1)))
                for i, name in enumerate(slides, 1):
                    root = ET.fromstring(zf.read(name))
                    pno = 0
                    for p in root.iter():
                        if p.tag.rsplit("}", 1)[-1] != "p":
                            continue
                        txt = clean_text(" ".join((n.text or "") for n in p.iter() if n.tag.rsplit("}", 1)[-1] == "t"))
                        if txt:
                            pno += 1
                            units.append({"locator": f"slide {i}, paragraph {pno}", "text": txt, "page": i})
            else:
                shared = []
                if "xl/sharedStrings.xml" in names:
                    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    for si in root.iter():
                        if si.tag.rsplit("}", 1)[-1] == "si":
                            shared.append(clean_text(" ".join((n.text or "") for n in si.iter() if n.tag.rsplit("}", 1)[-1] == "t")))
                sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
                for sidx, name in enumerate(sheets, 1):
                    root = ET.fromstring(zf.read(name))
                    for row in root.iter():
                        if row.tag.rsplit("}", 1)[-1] != "row":
                            continue
                        vals = []
                        for cell in row:
                            if cell.tag.rsplit("}", 1)[-1] != "c":
                                continue
                            typ = cell.attrib.get("t")
                            v = next((n.text for n in cell if n.tag.rsplit("}", 1)[-1] == "v"), "")
                            if typ == "s" and str(v).isdigit() and int(v) < len(shared):
                                v = shared[int(v)]
                            if v:
                                vals.append(str(v))
                        if vals:
                            rno = row.attrib.get("r", "?")
                            units.append({"locator": f"sheet {sidx}, row {rno}", "text": " | ".join(vals), "page": None})
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
        return [], str(exc)
    return units, None


def extract_pdf(path: Path, work: Path, ocr: bool) -> tuple[list[dict], str | None, str]:
    if shutil.which("pdftotext"):
        try:
            proc = run_command(["pdftotext", "-layout", str(path), "-"], 60)
            if proc.returncode == 0:
                text, _ = decode_text(proc.stdout)
                pages = text.split("\f")
                units = []
                for i, page in enumerate(pages, 1):
                    for pno, paragraph in enumerate(paragraph_texts(page), 1):
                        units.append({"locator": f"PDF page {i}, paragraph {pno}", "text": paragraph, "page": i})
                if units:
                    return units, None, "pdf_text"
        except (subprocess.TimeoutExpired, OSError):
            pass
    if not ocr:
        return [], "no extractable PDF text; rerun prepare --ocr if this file is relevant", "scan_or_ocr_required"
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return [], "OCR tools unavailable", "scan_or_ocr_required"
    units = []
    scratch = Path(tempfile.mkdtemp(prefix="rlqa-ocr-", dir=str(work)))
    try:
        prefix = scratch / "page"
        proc = run_command(["pdftoppm", "-f", "1", "-l", str(MAX_PDF_PAGES_OCR), "-png", "-r", "160", str(path), str(prefix)], 120)
        if proc.returncode != 0:
            return [], "PDF render failed", "scan_or_ocr_required"
        images = sorted(scratch.glob("page-*.png"))
        for i, image in enumerate(images, 1):
            proc = run_command(["tesseract", str(image), "stdout", "--psm", "6"], 60)
            if proc.returncode == 0:
                text, _ = decode_text(proc.stdout)
                for pno, paragraph in enumerate(paragraph_texts(text), 1):
                    units.append({"locator": f"PDF page {i} (OCR), paragraph {pno}", "text": paragraph, "page": i})
        if units:
            return units, None, "ocr"
        return [], "OCR produced no text", "scan_or_ocr_required"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def text_units(path: Path, text: str) -> list[dict]:
    ext = path.suffix.lower()
    if ext in {".csv", ".tsv"}:
        delim = "\t" if ext == ".tsv" else ","
        rows = []
        for i, row in enumerate(csv.reader(text.splitlines(), delimiter=delim), 1):
            if any(x.strip() for x in row):
                rows.append({"locator": f"row {i}", "text": " | ".join(x.strip() for x in row), "page": None})
        return rows
    if ext in {".json", ".jsonl"}:
        lines = []
        if ext == ".json":
            try:
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                pass
        for i, line in enumerate(text.splitlines(), 1):
            line = clean_text(line)
            if line:
                lines.append({"locator": f"line {i}", "text": line, "page": None})
        return lines
    if ext in {".html", ".htm", ".xml"}:
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return [{"locator": f"paragraph {i}", "text": block, "page": None} for i, block in enumerate(paragraph_texts(text), 1)]


def extract_file(path: Path, work: Path, ocr: bool) -> tuple[list[dict], str | None, str]:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf(path, work, ocr)
    if ext in OFFICE_EXT:
        units, err = extract_office(path)
        return units, err, "office_xml" if units else "unparsed_format"
    if ext in TEXT_EXT or not ext:
        try:
            data = path.read_bytes()
        except OSError as exc:
            return [], str(exc), "unreadable"
        text, enc = decode_text(data)
        units = text_units(path, text)
        return units, None if units else "empty text", f"text:{enc}"
    return [], "unsupported format", "unparsed_format"


def tokenize(text: str) -> set[str]:
    norm = unicodedata.normalize("NFKC", text).lower()
    out = set(re.findall(r"[a-z][a-z0-9_.+-]{1,}|\d+(?:\.\d+)?%?", norm))
    for seq in re.findall(r"[\u4e00-\u9fff]{2,}", norm):
        out.add(seq)
        out.update(seq[i:i+2] for i in range(len(seq) - 1))
    return {x for x in out if len(x) > 1}


def flatten_strings(value, pointer="#"):
    rows = []
    if isinstance(value, dict):
        for k, v in value.items():
            rows.extend(flatten_strings(v, f"{pointer}/{k}"))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            rows.extend(flatten_strings(v, f"{pointer}/{i}"))
    elif isinstance(value, (str, int, float)):
        rows.append((pointer, str(value)))
    return rows


def discover_questions(case: dict, task_text: str) -> list[dict]:
    found = []
    keys = {"questions", "question", "queries", "query", "searches", "search", "qa", "prompts", "researchquestions", "questionstoanswer", "requestedquestions", "informationneeds"}
    skip_branches = {"outputcontract", "outputschema", "resultschema", "resultcontract", "rubric", "checklist", "evaluation", "criteria"}

    def norm_key(key: object) -> str:
        return re.sub(r"[^a-z0-9]", "", str(key).lower())

    def add_item(item, source: str):
        if isinstance(item, str):
            found.append((None, item, source))
        elif isinstance(item, dict):
            q = next((item.get(k) for k in ("question", "query", "question_text", "query_text", "text", "prompt", "request") if item.get(k)), None)
            if q:
                found.append((item.get("id") or item.get("question_id") or item.get("query_id"), str(q), source))

    def walk(value, pointer="#"):
        if isinstance(value, dict):
            for k, v in value.items():
                nk = norm_key(k)
                child = f"{pointer}/{k}"
                if nk in skip_branches:
                    continue
                if nk in keys:
                    if isinstance(v, list):
                        for item in v:
                            add_item(item, f"case:{child}")
                    else:
                        add_item(v, f"case:{child}")
                walk(v, child)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{pointer}/{i}")

    walk(case)
    in_question_section = False
    for raw in task_text.splitlines():
        stripped = raw.strip()
        heading = re.sub(r"^[#\s]+", "", stripped).strip().rstrip(":：")
        if stripped.startswith("#") or (stripped.endswith((":", "：")) and len(heading) <= 80):
            in_question_section = bool(re.search(r"question|query|search|问题|检索|问答", heading, re.I))
            if stripped.startswith("#") or in_question_section:
                continue
        if not stripped:
            in_question_section = False
            continue
        listed = bool(re.match(r"^(?:[-*+]\s+|(?:\d+|[A-Za-z])[.、)）]\s*)", stripped))
        s = re.sub(r"^[\s>*\-]+", "", stripped)
        s = re.sub(r"^(?:\d+|[A-Za-z])[.、)）]\s*", "", s).strip()
        if 6 <= len(s) <= 500 and ((s.endswith("?") or s.endswith("？")) or (in_question_section and listed)):
            found.append((None, s, "task.md"))

    rows, seen_text, used_ids = [], set(), set()
    for qid, text, source in found:
        text = clean_text(text)
        key = text.lower()
        if not text or key in seen_text:
            continue
        seen_text.add(key)
        base = str(qid or f"Q{len(rows)+1}")
        final_id = base
        suffix = 2
        while final_id in used_ids:
            final_id = f"{base}-{suffix}"
            suffix += 1
        used_ids.add(final_id)
        rows.append({"question_id": final_id, "question": text, "source": source})
    return rows


def version_label(path: str) -> str | None:
    name = Path(path).stem.lower()
    patterns = [r"\bv\d+(?:\.\d+)*\b", r"\bversion[-_ ]?\d+\b", r"\bpreprint\b", r"\bdraft\b", r"\brevised\b", r"\bfinal\b", r"\bpublished\b"]
    for pat in patterns:
        m = re.search(pat, name)
        if m:
            return m.group(0)
    return None


def mentioned_paths(text: str, paths: list[str]) -> list[str]:
    lower = text.lower()
    positioned = []
    for path in paths:
        candidates = [path.lower(), Path(path).name.lower(), Path(path).stem.lower()]
        positions = [lower.find(x) for x in candidates if len(x) >= 5 and lower.find(x) >= 0]
        if positions:
            positioned.append((min(positions), path))
    return [path for _, path in sorted(positioned)]


def detect_versions(paths: list[str], admin_rows: list[tuple[str, str, str]]) -> dict:
    state = {p: "unknown" for p in paths}
    evidence = {p: [] for p in paths}
    relations = []
    current_words = re.compile(r"\b(current|latest|version of record|authoritative|use this)\b|现行|当前|最新|最新版|正式版", re.I)
    superseded_words = re.compile(r"\b(superseded|replaced)\b|已替代|被取代", re.I)
    old_words = re.compile(r"\b(historical|obsolete|old version|archive)\b|历史|旧版|归档|作废", re.I)
    replace_words = re.compile(r"\b(supersedes|replaces|superseded by|replaced by)\b|替代|取代|被.+替代", re.I)
    for source, locator, text in admin_rows:
        hits = mentioned_paths(text, paths)
        if not hits:
            continue
        ev = {"source": source, "locator": locator, "quote": text[:800]}
        if current_words.search(text) and len(hits) == 1:
            state[hits[0]] = "current"
            evidence[hits[0]].append(ev)
        if superseded_words.search(text) and len(hits) == 1 and state[hits[0]] != "current":
            state[hits[0]] = "superseded"
            evidence[hits[0]].append(ev)
        elif old_words.search(text) and len(hits) == 1 and state[hits[0]] != "current":
            state[hits[0]] = "historical"
            evidence[hits[0]].append(ev)
        if replace_words.search(text) and len(hits) >= 2:
            # Prefer textual order: new before "supersedes/replaces", otherwise new after "by".
            low = text.lower()
            if "superseded by" in low or "replaced by" in low or "被" in text:
                old, new = hits[0], hits[1]
            else:
                new, old = hits[0], hits[1]
            state[new] = "current"
            state[old] = "superseded"
            evidence[new].append(ev)
            evidence[old].append(ev)
            relations.append({"newer": new, "older": old, "relation": "supersedes", "evidence": ev})
    items = [{"path": p, "label": version_label(p), "state": state[p], "evidence": evidence[p]} for p in paths]
    return {"items": items, "relations": relations}


def detect_aliases(case: dict, extracted_json: list[tuple[str, object]], paths: list[str], admin_rows: list[tuple[str, str, str]]) -> list[dict]:
    maps = []
    for key in ("aliases", "alias_map", "alias_registry"):
        if isinstance(case.get(key), dict):
            maps.append(("case.json", f"#/{key}", case[key]))
    for source, obj in extracted_json:
        if isinstance(obj, dict):
            for key in ("aliases", "alias_map", "alias_registry"):
                if isinstance(obj.get(key), dict):
                    maps.append((source, f"#/{key}", obj[key]))
    for source, locator, text in admin_rows:
        match = re.search(r"(?:alias|别名)\s*[:=]\s*(.*?)\s*(?:->|=>|=)\s*([^\s,;]+)", text, re.I)
        if match:
            maps.append((source, locator, {match.group(1).strip(): match.group(2).strip()}))
    rows = []
    seen = set()
    for source, locator, mapping in maps:
        for alias, target in mapping.items():
            target = str(target)
            key = (str(alias), target)
            if key in seen:
                continue
            seen.add(key)
            candidates = [p for p in paths if p == target or Path(p).name == Path(target).name]
            rows.append({"alias": str(alias), "target": target, "status": "resolved" if len(candidates) == 1 else ("ambiguous" if candidates else "broken"), "resolved_paths": candidates, "evidence": {"source": source, "locator": locator}})
    return rows


def find_contract(case: dict):
    explicit_names = {"outputcontract", "outputschema", "resultschema", "resultcontract", "expectedoutput", "expectedoutputs", "outputrequirements"}
    top_level_names = explicit_names | {"contract"}
    for key, value in case.items():
        if re.sub(r"[^a-z0-9]", "", str(key).lower()) in top_level_names:
            return value, str(key)

    def walk(value, pointer="#"):
        if isinstance(value, dict):
            for key, child in value.items():
                child_pointer = f"{pointer}/{key}"
                if re.sub(r"[^a-z0-9]", "", str(key).lower()) in explicit_names:
                    return child, child_pointer
                hit = walk(child, child_pointer)
                if hit:
                    return hit
        elif isinstance(value, list):
            for i, child in enumerate(value):
                hit = walk(child, f"{pointer}/{i}")
                if hit:
                    return hit
        return None

    return walk(case) or (None, None)


def rubric_blocks(case: dict) -> dict:
    return {k: copy.deepcopy(v) for k, v in case.items() if "rubric" in str(k).lower() or "checklist" in str(k).lower() or str(k).lower() in {"criteria", "evaluation"}}


def contract_category(key: str) -> str | None:
    n = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", key.lower())
    groups = {
        "case_id": ("caseid", "case_id", "inputid", "案例id", "案例编号"),
        "inventory": ("inventory", "files", "filelist", "documents", "materials", "catalog", "目录", "文件", "清单"),
        "metadata": ("metadata", "元数据", "documentinfo"),
        "versions": ("version", "versions", "relationships", "版本", "关系"),
        "duplicates": ("duplicate", "duplicates", "copies", "重复", "副本"),
        "aliases": ("alias", "aliases", "别名"),
        "answers": ("answer", "answers", "qa", "results", "mainresult", "回答", "答案", "结果"),
        "evidence": ("evidence", "sources", "citations", "provenance", "证据", "来源", "引用"),
        "status": ("status", "state", "运行状态", "状态"),
        "uncertainties": ("uncertainty", "uncertainties", "limitations", "不确定", "限制"),
        "failures": ("failure", "failures", "skipped", "conflicts", "errors", "失败", "跳过", "冲突"),
        "operations": ("operation", "operations", "changes", "changelog", "actions", "操作", "变更", "日志"),
        "coverage": ("coverage", "scope", "覆盖", "范围"),
        "permissions": ("permission", "permissions", "access", "权限"),
        "summary": ("summary", "overview", "摘要", "概览"),
        "questions": ("question", "questions", "queries", "问题", "检索"),
        "recovery": ("recovery", "recover", "恢复"),
    }
    for category, words in groups.items():
        if n in words:
            return category
    for category, words in groups.items():
        if any(len(w) >= 3 and w in n for w in words):
            return category
    return None


def adapt_contract(template, payloads: dict) -> tuple[object, list[str]]:
    unmapped = []
    def walk(value, path=""):
        if isinstance(value, dict):
            out = {}
            for key, child in value.items():
                cat = contract_category(str(key))
                p = f"{path}/{key}"
                if cat and cat in payloads:
                    out[key] = copy.deepcopy(payloads[cat])
                elif isinstance(child, (dict, list)):
                    out[key] = walk(child, p)
                else:
                    out[key] = child
                    unmapped.append(p)
            return out
        if isinstance(value, list):
            unmapped.append(path or "/")
            return copy.deepcopy(value)
        return copy.deepcopy(value)
    return walk(template), unmapped


def build_payload(index: dict, answers: list, status: dict, uncertainties: list, operations: list) -> dict:
    inventory = index["inventory"]
    failures = [x for x in inventory if x["status"] != "indexed"]
    return {
        "case_id": index["case_id"],
        "inventory": inventory,
        "metadata": [{"path": x["path"], "sha256": x["sha256"], "bytes": x["bytes"], "type": x["type"], "extraction": x["extraction"]} for x in inventory],
        "versions": index["versions"],
        "duplicates": index["duplicates"],
        "aliases": index["aliases"],
        "answers": answers,
        "evidence": {"anchors": "evidence/anchors.jsonl", "inventory": "evidence/inventory.json", "retrieval": "evidence/retrieval.json", "brief": "EVIDENCE_BRIEF.md"},
        "status": status,
        "uncertainties": uncertainties,
        "failures": failures,
        "operations": operations,
        "coverage": index["coverage"],
        "permissions": [{"path": x["path"], "readable": x["readable"], "mode": x["mode"]} for x in inventory],
        "summary": index["summary"],
        "questions": index["questions"],
        "recovery": [{"path": x["path"], "issue": x["status"], "action": x.get("recovery_action")} for x in failures],
    }


def compose_result(case: dict, index: dict, answers: list, status: dict, uncertainties: list, operations: list) -> dict:
    payloads = build_payload(index, answers, status, uncertainties, operations)
    contract, contract_key = find_contract(case)
    if contract is None:
        body, unmapped = {}, []
    else:
        body, unmapped = adapt_contract(contract, payloads)
        if not isinstance(body, dict):
            body = {"output_contract": body}
    body.setdefault("library_qa", payloads)
    result = {
        "case_id": str(case.get("case_id") or case.get("id") or "unknown-case"),
        "result": body,
        "status": status,
        "uncertainties": uncertainties,
        "contract_mapping": {"source_key": contract_key, "unmapped_paths": unmapped, "all_original_fields_preserved": True},
        "change_log": operations,
    }
    result.update(rubric_blocks(case))
    return result


def prepare(args) -> int:
    started = time.time()
    input_dir, work, output = Path(args.input), Path(args.work), Path(args.output)
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    evidence = output / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case) if args.case else input_dir / "case.json"
    task_path = Path(args.task) if args.task else input_dir / "task.md"
    case = load_json(case_path, {}) or {}
    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.is_file() else ""

    files = []
    for root, dirs, names in os.walk(input_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(root) / d).is_symlink())
        for name in sorted(names):
            path = Path(root) / name
            if len(files) >= MAX_FILES:
                break
            if path.is_symlink():
                continue
            rel = path.relative_to(input_dir).as_posix()
            if Path(rel).name in CONTROL_NAMES:
                continue
            files.append((rel, path))
    inventory, anchors, extracted_json = [], [], []
    admin_rows = [("case.json", ptr, txt) for ptr, txt in flatten_strings(case)]
    admin_rows += [("task.md", f"line {i}", clean_text(line)) for i, line in enumerate(task_text.splitlines(), 1) if clean_text(line)]

    for rel, path in files:
        try:
            st = path.stat()
            readable = os.access(path, os.R_OK)
            mode = oct(stat.S_IMODE(st.st_mode))
            size = st.st_size
            data = path.read_bytes() if readable and size <= MAX_BYTES else b""
            digest = sha256_bytes(data) if data or size == 0 else None
        except OSError as exc:
            inventory.append({"path": rel, "bytes": None, "sha256": None, "mode": None, "readable": False, "type": path.suffix.lower().lstrip(".") or "unknown", "status": "unreadable", "extraction": "none", "detail": str(exc), "recovery_action": "restore read permission or provide a readable copy"})
            continue
        row = {"path": rel, "bytes": size, "sha256": digest, "mode": mode, "readable": readable, "type": path.suffix.lower().lstrip(".") or "text", "status": "indexed", "extraction": None, "detail": None, "recovery_action": None}
        if not readable:
            row.update(status="unreadable", extraction="none", detail="permission denied", recovery_action="grant read access or provide a readable copy")
            inventory.append(row)
            continue
        if size > MAX_BYTES:
            row.update(status="skipped_too_large", extraction="none", detail=f"larger than {MAX_BYTES} bytes", recovery_action="provide a smaller extract or raise the documented limit")
            inventory.append(row)
            continue
        units, err, method = extract_file(path, work, args.ocr)
        row["extraction"] = method
        if not units:
            row.update(status=method if method in {"scan_or_ocr_required", "unparsed_format", "unreadable"} else "empty", detail=err, recovery_action=("rerun prepare --ocr or provide text" if method == "scan_or_ocr_required" else "convert to a supported text/PDF/Office format"))
        inventory.append(row)
        if path.suffix.lower() == ".json" and data:
            obj = load_json(path)
            if obj is not None:
                extracted_json.append((rel, obj))
        if any(x in rel.lower() for x in ("admin", "version", "alias", "metadata", "readme", "note")):
            for unit in units:
                lines = [clean_text(x) for x in unit["text"].splitlines() if clean_text(x)]
                if len(lines) > 1:
                    for line_no, line in enumerate(lines, 1):
                        admin_rows.append((rel, f"{unit['locator']}, line {line_no}", line))
                else:
                    admin_rows.append((rel, unit["locator"], unit["text"]))
        for unit in units:
            text = clean_text(unit["text"])
            if not text:
                continue
            if len(text) > MAX_ANCHOR_CHARS:
                pieces = [text[i:i+MAX_ANCHOR_CHARS] for i in range(0, len(text), MAX_ANCHOR_CHARS)]
            else:
                pieces = [text]
            for j, piece in enumerate(pieces, 1):
                locator = unit["locator"] + (f", chunk {j}" if len(pieces) > 1 else "")
                aid = stable_id("A-", rel, locator, sha256_bytes(piece.encode()))
                anchors.append({"anchor_id": aid, "path": rel, "locator": locator, "page": unit.get("page"), "quote": piece, "quote_sha256": sha256_bytes(piece.encode()), "extraction": method})

    paths = [x["path"] for x in inventory]
    duplicates = []
    by_hash = {}
    for row in inventory:
        if row.get("sha256"):
            by_hash.setdefault(row["sha256"], []).append(row["path"])
    for digest, group in sorted(by_hash.items()):
        if len(group) > 1:
            duplicates.append({"sha256": digest, "canonical_path": sorted(group, key=lambda x: (len(x), x))[0], "paths": sorted(group), "kind": "exact_copy"})
    canonical_by_path = {p: p for p in paths}
    for group in duplicates:
        for p in group["paths"]:
            canonical_by_path[p] = group["canonical_path"]
    versions = detect_versions(paths, admin_rows)
    vstate = {x["path"]: x["state"] for x in versions["items"]}
    for anchor in anchors:
        anchor["version_state"] = vstate.get(anchor["path"], "unknown")
        anchor["canonical_path"] = canonical_by_path.get(anchor["path"], anchor["path"])
    aliases = detect_aliases(case, extracted_json, paths, admin_rows)
    questions = discover_questions(case, task_text)

    retrieval = []
    for q in questions:
        qterms = tokenize(q["question"])
        hits = []
        for a in anchors:
            # Search only the canonical path of an exact-copy group so copies do
            # not crowd out genuinely independent files.
            if a["path"] != a.get("canonical_path", a["path"]):
                continue
            aterms = tokenize(a["quote"] + " " + a["path"])
            overlap = qterms & aterms
            if not overlap:
                continue
            score = sum(2.0 if re.fullmatch(r"\d+(?:\.\d+)?%?", t) else 1.0 for t in overlap)
            qlow = q["question"].lower()
            if any(term in a["quote"].lower() for term in qterms if len(term) >= 5):
                score += 1.0
            if a["version_state"] == "current":
                score *= 1.2
            elif a["version_state"] in {"historical", "superseded"}:
                score *= 0.85
            hits.append({"anchor_id": a["anchor_id"], "path": a["path"], "locator": a["locator"], "version_state": a["version_state"], "score": round(score, 3), "matched_terms": sorted(overlap), "quote": a["quote"]})
        hits.sort(key=lambda x: (-x["score"], x["path"], x["locator"]))
        # First expose the strongest hit from each independent path, then use
        # remaining slots for extra context. This prevents three paragraphs
        # from one file from hiding corroborating or conflicting sources.
        diverse, per_path, chosen = [], {}, set()
        for hit in hits:
            if hit["path"] in per_path:
                continue
            diverse.append(hit)
            chosen.add(hit["anchor_id"])
            per_path[hit["path"]] = 1
            if len(diverse) >= 10:
                break
        if len(diverse) < 10:
            for hit in hits:
                if hit["anchor_id"] in chosen or per_path.get(hit["path"], 0) >= 3:
                    continue
                diverse.append(hit)
                chosen.add(hit["anchor_id"])
                per_path[hit["path"]] = per_path.get(hit["path"], 0) + 1
                if len(diverse) >= 10:
                    break
        retrieval.append({"question_id": q["question_id"], "question": q["question"], "query_terms": sorted(qterms), "hits": diverse, "paths_represented": sorted(per_path), "zero_hit": not diverse})

    failures = [x for x in inventory if x["status"] != "indexed"]
    summary = {"files_seen": len(inventory), "files_indexed": len(inventory) - len(failures), "anchors": len(anchors), "questions": len(questions), "exact_duplicate_groups": len(duplicates), "version_relations": len(versions["relations"]), "failures_or_gaps": len(failures), "elapsed_seconds": round(time.time() - started, 3)}
    coverage = {"indexed_paths": [x["path"] for x in inventory if x["status"] == "indexed"], "gaps": failures, "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_BYTES, "ocr_pages": MAX_PDF_PAGES_OCR}}
    index = {"schema": "lean-library-qa-index-2", "tool_version": VERSION, "case_id": str(case.get("case_id") or case.get("id") or "unknown-case"), "summary": summary, "inventory": inventory, "anchors": anchors, "questions": questions, "retrieval": retrieval, "duplicates": duplicates, "versions": versions, "aliases": aliases, "coverage": coverage}
    write_json(work / "index.json", index)
    write_json(evidence / "inventory.json", inventory)
    write_jsonl(evidence / "anchors.jsonl", anchors)
    write_json(evidence / "retrieval.json", retrieval)

    brief = ["# Evidence brief", "", f"Case: `{index['case_id']}`", f"Indexed {summary['files_indexed']}/{summary['files_seen']} files into {summary['anchors']} anchors.", ""]
    if duplicates:
        brief += ["## Exact duplicates", ""] + [f"- `{d['canonical_path']}` also appears as " + ", ".join(f"`{p}`" for p in d["paths"] if p != d["canonical_path"]) for d in duplicates] + [""]
    brief += ["## Versions", ""]
    for item in versions["items"]:
        if item["label"] or item["state"] != "unknown":
            brief.append(f"- `{item['path']}` — label `{item['label'] or 'none'}`, state **{item['state']}**" + (f"; evidence: {item['evidence'][0]['source']} {item['evidence'][0]['locator']}" if item["evidence"] else "; filename label is not precedence evidence"))
    if aliases:
        brief += ["", "## Aliases", ""] + [f"- `{a['alias']}` → `{a['target']}` — **{a['status']}**" for a in aliases]
    if failures:
        brief += ["", "## Gaps and recovery", ""] + [f"- `{x['path']}` — **{x['status']}**: {x.get('detail') or ''}; recovery: {x.get('recovery_action') or 'inspect manually'}" for x in failures]
    for item in retrieval:
        brief += ["", f"## {item['question_id']}: {item['question']}", ""]
        if not item["hits"]:
            brief += ["No lexical evidence hit. Inspect the full inventory before refusing; if the checked library has no support, use an explicit `absent_in_library` refusal."]
        for hit in item["hits"][:8]:
            quote = hit["quote"].replace("\n", " ")
            brief += [f"- **{hit['anchor_id']}** — `{hit['path']}`, {hit['locator']}, version `{hit['version_state']}`, score {hit['score']}", f"  > {quote[:700]}"]
    (output / "EVIDENCE_BRIEF.md").write_text("\n".join(brief).strip() + "\n", encoding="utf-8")

    template = {"case_id": index["case_id"], "answers": [{"question_id": q["question_id"], "status": "answered", "answer": "Concise answer.", "claims": [{"text": "One atomic claim.", "anchor_ids": ["A-..."]}]} for q in questions], "refusal_example": {"question_id": "QX", "status": "refused", "reason": "absent_in_library", "missing": "Specific missing evidence", "checked_scope": ["all indexed files"], "recovery_action": "Provide the missing source or access."}}
    write_json(work / "answers.template.json", template)

    uncertainties = [{"type": "input_gap", "path": x["path"], "issue": x["status"], "recovery_action": x.get("recovery_action")} for x in failures]
    if not questions:
        uncertainties.append({"type": "question_detection", "issue": "No explicit questions detected", "recovery_action": "Transcribe only the actual requested searches/questions into answers.json."})
    status = {"state": "partial", "message": "Evidence index and early result saved; Agent answers still required."}
    operations = [{"action": "prepare", "tool_version": VERSION, "files_indexed": summary["files_indexed"], "anchors": summary["anchors"], "input_modified": False}]
    result = compose_result(case, index, [], status, uncertainties, operations)
    write_json(output / "result.json", result)
    print(json.dumps({"status": "prepared", "summary": summary, "brief": str(output / "EVIDENCE_BRIEF.md"), "answers_template": str(work / "answers.template.json"), "early_result": str(output / "result.json")}, ensure_ascii=False, indent=2))
    return 0


def finalize(args) -> int:
    work, output = Path(args.work), Path(args.output)
    input_dir = Path(args.input)
    case_path = Path(args.case) if args.case else input_dir / "case.json"
    case = load_json(case_path, {}) or {}
    index = load_json(work / "index.json")
    authored = load_json(Path(args.answers), {}) or {}
    if not index:
        raise SystemExit("index.json missing; run prepare first")
    anchor_map = {a["anchor_id"]: a for a in index["anchors"]}
    qmap = {q["question_id"]: q for q in index["questions"]}
    gap_by_path = {g["path"]: g for g in index.get("coverage", {}).get("gaps", [])}
    current_sensitive = re.compile(r"\b(current|latest|present|now|planning|authoritative|version of record)\b|当前|现行|最新|目前|正式版", re.I)
    rows = authored.get("answers") if isinstance(authored, dict) else authored
    if not isinstance(rows, list):
        raise SystemExit("answers file must contain an answers list")
    errors, warnings, final_answers = [], [], []
    seen = set()
    refusal_reasons = {"absent_in_library", "unreadable_or_permission_blocked", "scan_or_ocr_required", "unparsed_format", "conflicting_evidence", "out_of_scope"}
    for row in rows:
        if not isinstance(row, dict):
            errors.append("answer row is not an object")
            continue
        qid = str(row.get("question_id") or "")
        if not qid:
            errors.append("answer row missing question_id")
            continue
        if qid in seen:
            errors.append(f"duplicate answer for {qid}")
            continue
        seen.add(qid)
        question = qmap.get(qid, {}).get("question") or str(row.get("question") or "")
        status = row.get("status") or row.get("answer_status")
        if status == "refused":
            reason = str(row.get("reason") or (row.get("refusal") or {}).get("reason") or "")
            if reason not in refusal_reasons:
                errors.append(f"{qid}: invalid refusal reason {reason!r}")
            refusal = row.get("refusal") if isinstance(row.get("refusal"), dict) else row
            missing = str(refusal.get("missing") or "").strip()
            recovery = str(refusal.get("recovery_action") or "").strip()
            checked_scope = refusal.get("checked_scope") or []
            if isinstance(checked_scope, str):
                checked_scope = [checked_scope]
            checked_scope = [str(x) for x in checked_scope if str(x).strip()]
            if not missing or not recovery:
                errors.append(f"{qid}: refusal needs missing and recovery_action")
            if not checked_scope:
                errors.append(f"{qid}: refusal needs an explicit checked_scope")
            packet = next((x for x in index["retrieval"] if x["question_id"] == qid), {})
            negative_evidence = []
            refusal_anchor_ids = refusal.get("anchor_ids") or []
            if isinstance(refusal_anchor_ids, str):
                refusal_anchor_ids = [refusal_anchor_ids]
            for aid in refusal_anchor_ids:
                anchor = anchor_map.get(str(aid))
                if not anchor:
                    errors.append(f"{qid}: unknown refusal anchor {aid}")
                    continue
                negative_evidence.append({"anchor_id": anchor["anchor_id"], "file": anchor["path"], "version": anchor["version_state"], "locator": anchor["locator"], "quote": anchor["quote"], "quote_sha256": anchor["quote_sha256"]})
            blocked_paths = refusal.get("blocked_paths") or [p for p in checked_scope if p in gap_by_path]
            if isinstance(blocked_paths, str):
                blocked_paths = [blocked_paths]
            blocked_paths = [str(p) for p in blocked_paths]
            expected_gap = {
                "unreadable_or_permission_blocked": {"unreadable", "skipped_too_large"},
                "scan_or_ocr_required": {"scan_or_ocr_required"},
                "unparsed_format": {"unparsed_format"},
            }
            if reason in expected_gap:
                if not blocked_paths:
                    errors.append(f"{qid}: {reason} refusal needs blocked_paths naming relevant inventory gaps")
                for path in blocked_paths:
                    gap = gap_by_path.get(path)
                    if not gap:
                        errors.append(f"{qid}: blocked path {path!r} is not an inventory gap")
                    elif gap.get("status") not in expected_gap[reason]:
                        errors.append(f"{qid}: blocked path {path!r} has status {gap.get('status')!r}, not {reason}")
            if reason == "conflicting_evidence":
                if len({x["file"] for x in negative_evidence}) < 2:
                    errors.append(f"{qid}: conflicting_evidence needs anchors from at least two distinct files")
            if reason == "absent_in_library" and packet.get("hits") and not negative_evidence:
                warnings.append(f"{qid}: absent_in_library refusal has lexical hits; record explicit negative evidence or verify each hit before submission")
            final_answers.append({"question_id": qid, "question": question, "status": "refused", "answer": None, "claims": [], "refusal": {"reason": reason, "missing": missing, "checked_scope": checked_scope, "blocked_paths": blocked_paths, "query_terms": packet.get("query_terms", []), "negative_evidence": negative_evidence, "recovery_action": recovery}})
            continue
        if status != "answered":
            errors.append(f"{qid}: status must be answered or refused")
            continue
        claims = row.get("claims")
        if not isinstance(claims, list) or not claims:
            errors.append(f"{qid}: answered row needs claims")
            continue
        checked_claims = []
        for i, claim in enumerate(claims, 1):
            text = clean_text(str(claim.get("text") or "")) if isinstance(claim, dict) else ""
            ids = claim.get("anchor_ids") or claim.get("evidence") or [] if isinstance(claim, dict) else []
            if isinstance(ids, str):
                ids = [ids]
            if not text:
                errors.append(f"{qid} claim {i}: missing text")
            if not ids:
                errors.append(f"{qid} claim {i}: every claim needs at least one anchor")
            citations = []
            for aid in ids:
                anchor = anchor_map.get(str(aid))
                if not anchor:
                    errors.append(f"{qid} claim {i}: unknown anchor {aid}")
                    continue
                citations.append({"anchor_id": anchor["anchor_id"], "file": anchor["path"], "version": anchor["version_state"], "locator": anchor["locator"], "quote": anchor["quote"], "quote_sha256": anchor["quote_sha256"], "extraction": anchor["extraction"]})
            checked_claims.append({"claim_id": f"{qid}-C{i}", "text": text, "citations": citations, "confidence": claim.get("confidence", "high" if citations else "low"), "version_note": claim.get("version_note")})
        answer_text = clean_text(str(row.get("answer") or " ".join(c["text"] for c in checked_claims)))
        if not answer_text:
            errors.append(f"{qid}: answered row needs a concise answer")
        if len(answer_text) > 2000:
            warnings.append(f"{qid}: answer exceeds 2000 characters; keep the answer concise and leave detail in citations")
        packet = next((x for x in index["retrieval"] if x["question_id"] == qid), {})
        has_relevant_current = any(h.get("version_state") == "current" for h in packet.get("hits", []))
        cited_states = {c.get("version") for claim in checked_claims for c in claim.get("citations", [])}
        if current_sensitive.search(question) and has_relevant_current and "current" not in cited_states:
            errors.append(f"{qid}: current/latest question cites no current-version anchor despite a retrieved current source")
        limitations = row.get("limitations") if isinstance(row.get("limitations"), list) else []
        final_answers.append({"question_id": qid, "question": question, "status": "answered", "answer": answer_text, "claims": checked_claims, "limitations": limitations})
    for qid in qmap:
        if qid not in seen:
            errors.append(f"missing answer or refusal for {qid}")
    if not qmap and not final_answers:
        errors.append("no questions and no Agent-authored answer rows")

    blocking_refusals = [a for a in final_answers if a["status"] == "refused" and a["refusal"]["reason"] in {"unreadable_or_permission_blocked", "scan_or_ocr_required", "unparsed_format", "conflicting_evidence"}]
    state = "partial" if errors or blocking_refusals else "success"
    answered_count = sum(a["status"] == "answered" for a in final_answers)
    refused_count = sum(a["status"] == "refused" for a in final_answers)
    message = (f"Completed {len(final_answers)} question(s): {answered_count} answered and {refused_count} honestly refused." if state == "success" else f"Usable partial result: {len(errors)} validation error(s), {len(blocking_refusals)} evidence-blocked refusal(s).")
    status_obj = {"state": state, "message": message}
    uncertainties = [{"type": "validation_error", "detail": e, "recovery_action": "Correct answers.json and rerun finalize."} for e in errors]
    uncertainties += [{"type": "review_warning", "detail": w, "blocking": False} for w in warnings]
    uncertainties += [{"type": "evidence_blocked_refusal", "question_id": a["question_id"], "reason": a["refusal"]["reason"], "recovery_action": a["refusal"]["recovery_action"]} for a in blocking_refusals]
    # Non-blocking library gaps stay visible without automatically downgrading a completed case.
    for gap in index["coverage"]["gaps"]:
        uncertainties.append({"type": "library_gap", "path": gap["path"], "issue": gap["status"], "recovery_action": gap.get("recovery_action"), "blocking": False})
    operations = [{"action": "prepare", "tool_version": VERSION, "input_modified": False}, {"action": "finalize", "answers": len(final_answers), "claims": sum(len(a.get("claims", [])) for a in final_answers), "validation_errors": len(errors), "input_modified": False}]
    result = compose_result(case, index, final_answers, status_obj, uncertainties, operations)
    write_json(output / "result.json", result)
    write_json(output / "evidence" / "validation.json", {"state": state, "errors": errors, "warnings": warnings, "answer_count": len(final_answers), "claim_count": sum(len(a.get("claims", [])) for a in final_answers)})

    md = ["# Source-linked answers", "", f"Status: **{state}** — {message}", ""]
    for answer in final_answers:
        md += [f"## {answer['question_id']}. {answer['question']}", ""]
        if answer["status"] == "refused":
            r = answer["refusal"]
            md += [f"**No supported answer.** {r['missing']}", f"Reason: `{r['reason']}`. Recovery: {r['recovery_action']}"]
            for cit in r.get("negative_evidence", []):
                md.append(f"- Negative evidence [{cit['anchor_id']}] `{cit['file']}`, version `{cit['version']}`, {cit['locator']}: “{cit['quote'][:500].replace(chr(10), ' ')}”")
            md.append("")
        else:
            md += [answer["answer"], ""]
            for claim in answer["claims"]:
                md.append(f"- {claim['text']}")
                for cit in claim["citations"]:
                    md.append(f"  - [{cit['anchor_id']}] `{cit['file']}` — version `{cit['version']}`, {cit['locator']}: “{cit['quote'][:500].replace(chr(10), ' ')}”")
            for limitation in answer.get("limitations", []):
                md.append(f"- **Limit:** {limitation}")
            md.append("")
    (output / "ANSWER.md").write_text("\n".join(md).strip() + "\n", encoding="utf-8")
    manifest = []
    for path in sorted(p for p in output.rglob("*") if p.is_file() and p.name != "MANIFEST.json"):
        data = path.read_bytes()
        manifest.append({"path": path.relative_to(output).as_posix(), "bytes": len(data), "sha256": sha256_bytes(data)})
    write_json(output / "MANIFEST.json", {"schema": "lean-library-qa-manifest-1", "tool_version": VERSION, "case_id": index["case_id"], "input_modified": False, "files": manifest})
    print(json.dumps({"status": state, "errors": errors, "answers": len(final_answers), "result": str(output / "result.json"), "human_answer": str(output / "ANSWER.md")}, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


def validate(args) -> int:
    output = Path(args.output)
    result = load_json(output / "result.json")
    errors = []
    if not isinstance(result, dict):
        errors.append("result.json missing or invalid")
    else:
        if not result.get("case_id"):
            errors.append("case_id missing")
        if not isinstance(result.get("result"), dict):
            errors.append("result object missing")
        state = (result.get("status") or {}).get("state")
        if state not in {"success", "partial", "unable_to_determine", "failed"}:
            errors.append("invalid status state")
        library = (result.get("result") or {}).get("library_qa") or {}
        blocking_reasons = {"unreadable_or_permission_blocked", "scan_or_ocr_required", "unparsed_format", "conflicting_evidence"}
        validation_record = load_json(output / "evidence" / "validation.json", {}) or {}
        if state == "success" and validation_record.get("errors"):
            errors.append("success status conflicts with recorded validation errors")
        for answer in library.get("answers", []):
            if answer.get("status") == "answered":
                for claim in answer.get("claims", []):
                    if not claim.get("citations"):
                        errors.append(f"{answer.get('question_id')} claim lacks citations")
                    for cit in claim.get("citations", []):
                        if not all(cit.get(k) is not None for k in ("file", "version", "locator", "quote", "quote_sha256")):
                            errors.append(f"incomplete citation in {answer.get('question_id')}")
            elif answer.get("status") == "refused":
                refusal = answer.get("refusal") or {}
                if not refusal.get("reason") or not refusal.get("missing") or not refusal.get("recovery_action") or not refusal.get("checked_scope"):
                    errors.append(f"incomplete refusal in {answer.get('question_id')}")
                if state == "success" and refusal.get("reason") in blocking_reasons:
                    errors.append(f"success status conflicts with blocking refusal in {answer.get('question_id')}")
                for cit in refusal.get("negative_evidence", []):
                    if not all(cit.get(k) is not None for k in ("file", "version", "locator", "quote", "quote_sha256")):
                        errors.append(f"incomplete refusal citation in {answer.get('question_id')}")
    summary = {"valid": not errors, "errors": errors}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


def audit_package(args) -> int:
    root = Path(args.root)
    files = [p for p in root.rglob("*") if p.is_file()]
    errors = []
    if len(files) > 50:
        errors.append(f"too many files: {len(files)}")
    total = 0
    for path in files:
        if path.is_symlink():
            errors.append(f"symlink: {path}")
            continue
        data = path.read_bytes()
        total += len(data)
        if len(data) > 500_000:
            errors.append(f"file over 500KB: {path}")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"non-UTF-8 file: {path}")
    if total > 2_000_000:
        errors.append(f"package over 2MB: {total}")
    for required in ("SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt"):
        if not (root / required).is_file():
            errors.append(f"missing {required}")
    manifest_path = root / "MANIFEST.txt"
    if manifest_path.is_file():
        listed = {}
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            if not match:
                errors.append(f"invalid manifest line: {line[:80]}")
                continue
            listed[match.group(2)] = match.group(1)
        actual = {p.relative_to(root).as_posix(): sha256_bytes(p.read_bytes()) for p in files if p != manifest_path}
        if listed != actual:
            errors.append("MANIFEST.txt does not exactly match package files/hashes")
    print(json.dumps({"valid": not errors, "files": len(files), "bytes": total, "errors": errors}, indent=2))
    return 0 if not errors else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--input", default="/input")
    p.add_argument("--case")
    p.add_argument("--task")
    p.add_argument("--work", default="/app/work/library-qa")
    p.add_argument("--output", default="/app/output")
    p.add_argument("--ocr", action="store_true")
    p.set_defaults(func=prepare)
    f = sub.add_parser("finalize")
    f.add_argument("--input", default="/input")
    f.add_argument("--case")
    f.add_argument("--work", default="/app/work/library-qa")
    f.add_argument("--output", default="/app/output")
    f.add_argument("--answers", default="/app/work/library-qa/answers.json")
    f.set_defaults(func=finalize)
    v = sub.add_parser("validate")
    v.add_argument("--output", default="/app/output")
    v.set_defaults(func=validate)
    a = sub.add_parser("audit-package")
    a.add_argument("root", nargs="?", default=".")
    a.set_defaults(func=audit_package)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
