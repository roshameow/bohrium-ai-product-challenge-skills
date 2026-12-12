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
FRONTMATTER_EXT = {".md", ".markdown", ".txt", ".rst", ".tex", ".yml", ".yaml"}
STATE_SYNONYMS = {
    "current": "current", "latest": "current", "versionofrecord": "current",
    "version_of_record": "current", "vor": "current", "authoritative": "current",
    "active": "current", "published": "current", "inuse": "current",
    "superseded": "superseded", "replaced": "superseded", "obsolete": "superseded",
    "historical": "historical", "archive": "historical", "archived": "historical",
    "deprecated": "historical", "old": "historical",
}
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


def norm_rel(value) -> str:
    text = str(value or "").replace("\\", "/").strip()
    return re.sub(r"^\.?/+", "", text)


def parse_frontmatter(text: str) -> list[tuple[int, str, str]]:
    """Return (line_number, key, value) rows for a leading YAML-ish `---` block."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return []
    rows = []
    for i in range(1, len(lines)):
        line = lines[i].strip()
        if line in {"---", "..."}:
            break
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.+?)\s*$", line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        value = match.group(2).strip().strip("'\"")
        if value:
            rows.append((i + 1, key, value))
    return rows


def resolve_meta_target(value, paths: list[str]) -> str | None:
    target = norm_rel(value)
    if not target:
        return None
    for path in paths:
        if norm_rel(path).lower() == target.lower():
            return path
    base = Path(target).name.lower()
    stem = Path(target).stem.lower()
    hits = [p for p in paths if Path(p).name.lower() == base or Path(p).stem.lower() == stem]
    if len(hits) == 1:
        return hits[0]
    suffix = [p for p in paths if norm_rel(p).lower().endswith(target.lower())]
    return suffix[0] if len(suffix) == 1 else None


def extract_case_metadata(case: dict) -> dict[str, dict]:
    """Explicit structured metadata supplied in case.json, keyed by declared path."""
    collected: dict[str, dict] = {}

    def record(raw_path, node, pointer):
        entry = collected.setdefault(norm_rel(raw_path), {"fields": {}, "evidence": []})
        for field, value in node.items():
            low = str(field).lower()
            if "path" in low or "file" in low or value in (None, "", [], {}):
                continue
            entry["fields"][str(field)] = value
            entry["evidence"].append({"field": str(field), "source": "case.json", "locator": f"{pointer}/{field}", "quote": json.dumps(value, ensure_ascii=False)[:300]})

    def walk(value, pointer="#"):
        if isinstance(value, dict):
            path_keys = [k for k in value if str(k).lower() in {"path", "source_path", "file_path", "relative_path", "document_path"}]
            if path_keys and isinstance(value.get(path_keys[0]), str) and value[path_keys[0]].strip():
                record(value[path_keys[0]], value, pointer)
            for k, v in value.items():
                walk(v, f"{pointer}/{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{pointer}/{i}")

    walk(case)
    return collected


def structured_version_evidence(meta_by_path: dict[str, dict], paths: list[str]) -> tuple[dict, list[dict]]:
    """Explicit path-scoped version state/relations from supplied metadata and frontmatter."""
    states: dict[str, list[dict]] = {}
    relations: list[dict] = []
    for path, entry in meta_by_path.items():
        fields = entry.get("fields", {})
        by_field = {}
        for ev in entry.get("evidence", []):
            by_field.setdefault(str(ev.get("field", "")).lower(), ev)

        def ev_for(key, fallback):
            ev = by_field.get(key, {})
            return {"source": ev.get("source", fallback), "locator": ev.get("locator", key), "quote": ev.get("quote", fallback)}

        for state_key in ("version_state", "status", "version_status", "document_status"):
            raw = fields.get(state_key)
            if raw is None:
                continue
            token = re.sub(r"[^a-z0-9]", "", str(raw).lower())
            mapped = STATE_SYNONYMS.get(token)
            if mapped:
                states.setdefault(path, []).append({"state": mapped, "evidence": ev_for(state_key, str(raw))})
                break
        if str(fields.get("current", fields.get("is_current", ""))).strip().lower() in {"true", "yes", "1"}:
            states.setdefault(path, []).append({"state": "current", "evidence": ev_for("current", "current: true")})
        for rel_key, forward in (("supersedes", True), ("replaces", True), ("superseded_by", False), ("replaced_by", False)):
            raw = fields.get(rel_key)
            if raw is None:
                continue
            for value in (raw if isinstance(raw, list) else [raw]):
                other = resolve_meta_target(value, paths) if isinstance(value, (str, int)) else None
                if not other or other == path:
                    continue
                newer, older = (path, other) if forward else (other, path)
                evidence = ev_for(rel_key, str(value))
                states.setdefault(newer, []).append({"state": "current", "evidence": evidence})
                states.setdefault(older, []).append({"state": "superseded", "evidence": evidence})
                relations.append({"newer": newer, "older": older, "relation": "supersedes", "evidence": evidence})
    return states, relations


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
                    txt = xml_text(zf.read(name))
                    if txt:
                        units.append({"locator": f"slide {i}", "text": txt, "page": i})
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
                    page = clean_text(page)
                    if page:
                        units.append({"locator": f"PDF page {i}", "text": page, "page": i})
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
                text = clean_text(text)
                if text:
                    units.append({"locator": f"PDF page {i} (OCR)", "text": text, "page": i})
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
    blocks = [clean_text(x) for x in re.split(r"\n\s*\n", text) if clean_text(x)]
    if len(blocks) <= 1:
        blocks = [clean_text(x) for x in text.splitlines() if clean_text(x)]
    return [{"locator": f"paragraph {i}", "text": block, "page": None} for i, block in enumerate(blocks, 1)]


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
    keys = {"questions", "question", "queries", "query", "searches", "search", "qa", "prompts"}
    def walk(value, parent=""):
        if isinstance(value, dict):
            for k, v in value.items():
                kl = str(k).lower()
                if kl in keys:
                    if isinstance(v, str):
                        found.append((None, v, f"case:{k}"))
                    elif isinstance(v, list):
                        for item in v:
                            if isinstance(item, str):
                                found.append((None, item, f"case:{k}"))
                            elif isinstance(item, dict):
                                q = item.get("question") or item.get("query") or item.get("text") or item.get("prompt")
                                if q:
                                    found.append((item.get("id") or item.get("question_id"), str(q), f"case:{k}"))
                walk(v, kl)
        elif isinstance(value, list):
            for item in value:
                walk(item, parent)
    walk(case)
    for line in task_text.splitlines():
        s = re.sub(r"^[\s#>*\-\d.()]+", "", line).strip()
        if 6 <= len(s) <= 500 and (s.endswith("?") or s.endswith("？")):
            found.append((None, s, "task.md"))
    rows, seen = [], set()
    for qid, text, source in found:
        text = clean_text(text)
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        rows.append({"question_id": str(qid or f"Q{len(rows)+1}"), "question": text, "source": source})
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
    for key in ("output_contract", "outputContract", "contract", "output_schema"):
        if key in case:
            return case[key], key
    return None, None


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
    meta_by_path = {row["path"]: row for row in index.get("metadata", [])}

    def meta_row(row):
        base = {"path": row["path"], "sha256": row["sha256"], "bytes": row["bytes"], "type": row["type"], "extraction": row["extraction"]}
        supplied = meta_by_path.get(row["path"])
        if supplied:
            base["fields"] = supplied["fields"]
            base["evidence"] = supplied["evidence"]
        return base

    return {
        "case_id": index["case_id"],
        "inventory": inventory,
        "metadata": [meta_row(x) for x in inventory],
        "versions": index["versions"],
        "duplicates": index["duplicates"],
        "aliases": index["aliases"],
        "answers": answers,
        "evidence": {"anchors": "evidence/anchors.jsonl", "inventory": "evidence/inventory.json", "retrieval": "evidence/retrieval.json", "metadata": "evidence/metadata.json", "brief": "EVIDENCE_BRIEF.md"},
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
    doc_frontmatter: dict[str, dict] = {}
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
        if row["status"] == "indexed" and data and path.suffix.lower() in FRONTMATTER_EXT:
            preview, _ = decode_text(data[:16384])
            fm_rows = parse_frontmatter(preview)
            if fm_rows:
                entry = doc_frontmatter.setdefault(rel, {"fields": {}, "evidence": []})
                for line_no, fm_key, fm_value in fm_rows:
                    entry["fields"][fm_key] = fm_value
                    entry["evidence"].append({"field": fm_key, "source": rel, "locator": f"frontmatter line {line_no}", "quote": fm_value[:300]})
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
    meta_by_path: dict[str, dict] = {}

    def merge_meta(path_key, entry):
        target = meta_by_path.setdefault(path_key, {"fields": {}, "evidence": []})
        target["fields"].update(entry.get("fields", {}))
        for ev in entry.get("evidence", []):
            if ev not in target["evidence"]:
                target["evidence"].append(ev)

    for rel, entry in doc_frontmatter.items():
        merge_meta(rel, entry)
    for raw_key, entry in extract_case_metadata(case).items():
        resolved = resolve_meta_target(raw_key, paths)
        if resolved:
            merge_meta(resolved, entry)
    structured_states, structured_relations = structured_version_evidence(meta_by_path, paths)
    by_path = {x["path"]: x for x in versions["items"]}
    for path_key, entries in structured_states.items():
        item = by_path.get(path_key)
        if item is None or not entries:
            continue
        for entry in entries:
            source = str(entry["evidence"].get("source", "")).lower()
            # Organizer case.json metadata is authoritative; document frontmatter
            # fills a state that no administrative note already established.
            if item["state"] == "unknown" or source.endswith("case.json"):
                item["state"] = entry["state"]
            if entry["evidence"] not in item["evidence"]:
                item["evidence"].append(entry["evidence"])
    for relation in structured_relations:
        relation["newer"] = canonical_by_path.get(relation["newer"], relation["newer"])
        relation["older"] = canonical_by_path.get(relation["older"], relation["older"])
        if relation["newer"] == relation["older"]:
            continue
        if any({r["newer"], r["older"]} == {relation["newer"], relation["older"]} for r in versions["relations"]):
            continue
        versions["relations"].append(relation)
    for group in duplicates:
        canonical = group["canonical_path"]
        canonical_state = by_path.get(canonical, {}).get("state", "unknown")
        group["canonical_state"] = canonical_state
        if canonical_state == "unknown":
            continue
        for path_key in group["paths"]:
            item = by_path.get(path_key)
            if item is not None and item["state"] == "unknown":
                item["state"] = canonical_state
                item["evidence"].append({"source": canonical, "locator": "exact duplicate", "quote": f"byte-identical to {canonical} (state {canonical_state})"})
    metadata_rows = [{"path": path_key, "fields": entry["fields"], "evidence": entry["evidence"]} for path_key, entry in sorted(meta_by_path.items()) if entry.get("fields")]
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
        diverse, per_path = [], {}
        for hit in hits:
            if per_path.get(hit["path"], 0) >= 3:
                continue
            diverse.append(hit)
            per_path[hit["path"]] = per_path.get(hit["path"], 0) + 1
            if len(diverse) >= 10:
                break
        retrieval.append({"question_id": q["question_id"], "question": q["question"], "query_terms": sorted(qterms), "hits": diverse, "zero_hit": not diverse})

    failures = [x for x in inventory if x["status"] != "indexed"]
    summary = {"files_seen": len(inventory), "files_indexed": len(inventory) - len(failures), "anchors": len(anchors), "questions": len(questions), "exact_duplicate_groups": len(duplicates), "version_relations": len(versions["relations"]), "failures_or_gaps": len(failures), "elapsed_seconds": round(time.time() - started, 3)}
    coverage = {"indexed_paths": [x["path"] for x in inventory if x["status"] == "indexed"], "gaps": failures, "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_BYTES, "ocr_pages": MAX_PDF_PAGES_OCR}}
    index = {"schema": "lean-library-qa-index-2", "tool_version": VERSION, "case_id": str(case.get("case_id") or case.get("id") or "unknown-case"), "summary": summary, "inventory": inventory, "anchors": anchors, "questions": questions, "retrieval": retrieval, "duplicates": duplicates, "versions": versions, "aliases": aliases, "metadata": metadata_rows, "coverage": coverage}
    write_json(work / "index.json", index)
    write_json(evidence / "inventory.json", inventory)
    write_jsonl(evidence / "anchors.jsonl", anchors)
    write_json(evidence / "retrieval.json", retrieval)
    write_json(evidence / "metadata.json", metadata_rows)

    brief = ["# Evidence brief", "", f"Case: `{index['case_id']}`", f"Indexed {summary['files_indexed']}/{summary['files_seen']} files into {summary['anchors']} anchors.", ""]
    if duplicates:
        brief += ["## Exact duplicates", ""] + [f"- `{d['canonical_path']}` also appears as " + ", ".join(f"`{p}`" for p in d["paths"] if p != d["canonical_path"]) for d in duplicates] + [""]
    if metadata_rows:
        brief += ["## Supplied and document metadata", ""]
        for entry in metadata_rows:
            summary_fields = ", ".join(f"{k}={v}" for k, v in sorted(entry["fields"].items()))
            brief.append(f"- `{entry['path']}` — {summary_fields}")
        brief.append("")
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
            if not missing or not recovery:
                errors.append(f"{qid}: refusal needs missing and recovery_action")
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
            final_answers.append({"question_id": qid, "question": question, "status": "refused", "answer": None, "claims": [], "refusal": {"reason": reason, "missing": missing, "checked_scope": refusal.get("checked_scope") or ["all indexed files"], "query_terms": packet.get("query_terms", []), "negative_evidence": negative_evidence, "recovery_action": recovery}})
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
        limitations = row.get("limitations") if isinstance(row.get("limitations"), list) else []
        final_answers.append({"question_id": qid, "question": question, "status": "answered", "answer": answer_text, "claims": checked_claims, "limitations": limitations})
    for qid in qmap:
        if qid not in seen:
            errors.append(f"missing answer or refusal for {qid}")
    if not qmap and not final_answers:
        errors.append("no questions and no Agent-authored answer rows")

    blocking_refusals = [a for a in final_answers if a["status"] == "refused" and a["refusal"]["reason"] in {"unreadable_or_permission_blocked", "scan_or_ocr_required", "unparsed_format", "conflicting_evidence"}]
    state = "partial" if errors or blocking_refusals else "success"
    message = (f"Completed {len(final_answers)} question(s) with per-claim source anchors." if state == "success" else f"Usable partial result: {len(errors)} validation error(s), {len(blocking_refusals)} evidence-blocked refusal(s).")
    status_obj = {"state": state, "message": message}
    uncertainties = [{"type": "validation_error", "detail": e, "recovery_action": "Correct answers.json and rerun finalize."} for e in errors]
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
                if not refusal.get("reason") or not refusal.get("missing") or not refusal.get("recovery_action"):
                    errors.append(f"incomplete refusal in {answer.get('question_id')}")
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
