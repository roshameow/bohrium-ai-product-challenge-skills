#!/usr/bin/env python3
"""Ingest a paper-to-deck case: inventory, extract, and save an early partial result.

Step 1 of the workflow. Reads only; never modifies inputs. Writes:
  /app/work/source-index.json        every discovered file with sha256 + role
  /app/work/case-profile.json        constraints actually found (audience/time/slides/template/...)
  /app/work/paper-pages.json         per-page text + extraction quality
  /app/work/paper-index.json         sections / figures / tables / numbers / claims probes
  /app/work/deck-inventory.json      template + starting-deck inventory
  /app/output/result.json            EARLY honest partial result (contract-shaped)

Advisory only: exit code is 0 even when the material is unusable (that state is recorded,
not enforced).

Usage:
  python3 scripts/ingest.py --input /input --work /app/work --output /app/output
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402
import _contract as CC  # noqa: E402
import _ooxml as OO  # noqa: E402

PRESENTATION_EXTS = {".pptx", ".pptm", ".potx", ".potm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".webp", ".gif", ".bmp"}
SOURCE_EXTS = PRESENTATION_EXTS | {".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".json", ".md",
                                   ".txt", ".tex", ".bib"} | IMAGE_EXTS

CONSTRAINT_KEYS = {
    "audience": ["audience", "听众", "受众", "target_audience"],
    "duration": ["duration", "duration_minutes", "minutes", "time_limit", "演讲时长", "时长"],
    "slide_count": ["slide_count", "slides", "max_slides", "num_slides", "页数", "幻灯片数"],
    "language": ["language", "lang", "语言"],
    "required_sections": ["required_sections", "sections", "outline", "必需页", "必须包含"],
    "template": ["template", "template_path", "master", "target_template", "模板"],
    "starting_deck": ["starting_deck", "starting_deck_path", "source_deck", "draft_deck", "原始演示"],
    "paper": ["paper", "paper_path", "pdf", "manuscript", "article", "论文"],
    "full_source": ["full_source", "full_source_required", "full_source_rules", "全文规则"],
    "uncertainty": ["uncertainty_rules", "uncertainty", "不确定规则"],
    "venue": ["venue", "conference", "meeting", "会议", "场合"],
}

SLIDE_RE = re.compile(r"(?:不(?:得|超过|多于)|最多|至少|固定|限定|require(?:d)?|exactly|at most|up to|maximum|max|min(?:imum)?)[^。\n]{0,18}?(\d{1,2})\s*(?:页|张|slides?|pages?)",
                      re.IGNORECASE)
SLIDE_RE2 = re.compile(r"(\d{1,2})\s*(?:页|张|slides?|pages?)", re.IGNORECASE)
DURATION_RE = re.compile(r"(\d{1,3})\s*(?:分钟|min(?:ute)?s?|小时|hours?|\bh\b)", re.IGNORECASE)
HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s*)?(abstract|introduction|background|related work|methods?|materials and methods|"
                        r"results?|discussion|conclusions?|limitations?|future work|references|acknowledge?ments?|"
                        r"摘要|引言|背景|相关工作|方法|材料与方法|结果|讨论|结论|局限|限制|展望|参考文献)\b",
                        re.IGNORECASE)


def rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except Exception:
        return str(path)


def _normalise_inventory(data: dict[str, Any]) -> dict[str, Any]:
    """Accept a text capture of a starting deck: slides[] -> units[] or flat units[]."""
    slides_out: list[dict[str, Any]] = []
    for i, slide in enumerate(data.get("slides") or [], start=1):
        if not isinstance(slide, dict):
            continue
        units = []
        for j, unit in enumerate(slide.get("units") or [], start=1):
            if isinstance(unit, dict):
                units.append({"unit_id": str(unit.get("unit_id") or unit.get("id") or f"S{i:03d}-U{j:03d}"),
                              "text": C.normalize_ws(str(unit.get("text", "")))})
            else:
                units.append({"unit_id": f"S{i:03d}-U{j:03d}", "text": C.normalize_ws(str(unit))})
        slides_out.append({"part": str(slide.get("part") or f"starting-slide-{i}"),
                           "layout_part": slide.get("layout"), "units": units})
    if not slides_out and data.get("units"):
        units = []
        for j, unit in enumerate(data["units"], start=1):
            if isinstance(unit, dict):
                units.append({"unit_id": str(unit.get("unit_id") or unit.get("id") or f"U{j:03d}"),
                              "text": C.normalize_ws(str(unit.get("text", "")))})
        slides_out.append({"part": "starting-deck-inventory", "layout_part": None, "units": units})
    return {"readable": True, "format": "inventory-json", "existing_slides": slides_out,
            "slide_count": len([s for s in slides_out if s["units"]]),
            "units": sum(len(s["units"]) for s in slides_out)}


def resolve_reference(value: str, base: Path, root: Path) -> Path | None:
    raw = str(value).strip().replace("file://", "")
    if not raw or len(raw) > 1000:
        return None
    cands = [Path(raw)] if Path(raw).is_absolute() else [base / raw, root / raw]
    for p in cands:
        if p.is_file():
            return p.resolve()
    name = Path(raw).name
    if name and "." in name:
        hits = sorted(p for p in root.rglob(name) if p.is_file())
        if len(hits) == 1:
            return hits[0].resolve()
    return None


def walk_strings(value: Any, prefix: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            out += walk_strings(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out += walk_strings(v, f"{prefix}[{i}]")
    elif isinstance(value, str):
        out.append((prefix, value))
    return out


def find_by_keys(case: dict[str, Any], aliases: list[str]) -> Any:
    for key, value in case.items():
        folded = str(key).casefold()
        if any(a.casefold() == folded for a in aliases):
            return value
    return None


def constraint_from_keys(case: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for logical, aliases in CONSTRAINT_KEYS.items():
        value = find_by_keys(case, aliases)
        if value is not None and not isinstance(value, (dict, list)):
            out[logical] = value
        elif isinstance(value, (dict, list)):
            out[logical] = value
    return out


def constraints_from_task(task_text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"notes": []}
    m = SLIDE_RE.search(task_text)
    if not m:
        m = SLIDE_RE2.search(task_text)
    if m:
        try:
            out["slide_count"] = int(m.group(1))
            out["notes"].append(f"slide constraint read from task text: {m.group(0).strip()}")
        except Exception:
            pass
    m = DURATION_RE.search(task_text)
    if m:
        value = int(m.group(1))
        unit = m.group(0).casefold()
        out["duration_minutes"] = value * 60 if ("小时" in unit or unit.endswith("h") or "hour" in unit) else value
        out["notes"].append(f"duration read from task text: {m.group(0).strip()}")
    for line in task_text.splitlines():
        if re.search(r"听众|受众|audience|target audience", line) and len(line) < 300:
            out.setdefault("audience", line.strip())
    for line in task_text.splitlines():
        if re.search(r"模板|template|母版|版式", line) and re.search(r"给定|provided|指定|固定", line) and len(line) < 300:
            out["notes"].append(line.strip())
    return out


def slide_count_from_case(case: dict[str, Any]) -> int | None:
    candidates: list[int] = []
    for key, value in case.items():
        if re.search(r"(?i)(slide|page|pages|页数|幻灯片)", str(key)) and isinstance(value, (int, str)):
            try:
                candidates.append(int(value))
            except Exception:
                pass
    for key, value in case.items():
        if re.search(r"(?i)(constraint|limit|require)", str(key)) and isinstance(value, dict):
            for k2, v2 in value.items():
                if re.search(r"(?i)(slide|page|页数)", str(k2)):
                    try:
                        candidates.append(int(v2))
                    except Exception:
                        pass
    return max(candidates) if candidates else None


# ---------------------------------------------------------------- extraction

def extract_pdf_pages(path: Path, timeout: int = 60) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    tool = None
    error = None
    exe = shutil.which("pdftotext")
    if exe:
        try:
            proc = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                                  capture_output=True, text=True, timeout=timeout)
            if proc.returncode == 0 and proc.stdout.strip():
                raw = proc.stdout
                chunks = raw.split("\f")
                if chunks and not chunks[-1].strip():
                    chunks = chunks[:-1]
                for i, chunk in enumerate(chunks, start=1):
                    pages.append({"page": i, "text": chunk, "extraction": "native"})
                tool = "pdftotext"
            else:
                error = (proc.stderr or "pdftotext produced no text").strip()[:300]
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
    if not pages:
        for mod in ("pypdf", "PyPDF2", "fitz"):
            try:
                if mod in ("pypdf", "PyPDF2"):
                    import importlib
                    reader_mod = importlib.import_module(mod)
                    reader = reader_mod.PdfReader(str(path))
                    if getattr(reader, "is_encrypted", False):
                        try:
                            reader.decrypt("")
                        except Exception:
                            pass
                    for i, page in enumerate(reader.pages, start=1):
                        try:
                            text = page.extract_text() or ""
                        except Exception:
                            text = ""
                        pages.append({"page": i, "text": text, "extraction": "native"})
                    tool = mod
                else:
                    import importlib
                    fitz = importlib.import_module("fitz")
                    doc = fitz.open(str(path))
                    for i, page in enumerate(doc, start=1):
                        pages.append({"page": i, "text": page.get_text() or "", "extraction": "native"})
                    tool = "fitz"
                break
            except Exception as exc:
                error = f"{mod or 'tool'}: {type(exc).__name__}: {exc}"
                pages = []
    if not pages and shutil.which("mutool"):
        try:
            proc = subprocess.run([shutil.which("mutool"), "draw", "-F", "txt", str(path)],
                                  capture_output=True, text=True, timeout=timeout)
            if proc.returncode == 0 and proc.stdout.strip():
                for i, chunk in enumerate(proc.stdout.split("\f"), start=1):
                    pages.append({"page": i, "text": chunk, "extraction": "native"})
                tool = "mutool"
        except Exception as exc:
            error = f"mutool: {exc}"
    total_chars = sum(len(p["text"].strip()) for p in pages)
    status = "native"
    encrypted = bool(re.search(r"(?i)encrypt|password|decrypt", error or ""))
    if not pages:
        status = "pdf_encrypted" if encrypted else "requires_ocr"
    elif pages and total_chars < 0.0004 * max(path.stat().st_size, 1):
        status = "requires_ocr"
    return {"pages": pages, "tool": tool, "status": status, "error": error,
            "bytes": path.stat().st_size, "total_chars": total_chars}


def split_text_pages(text: str, approx_chars: int = 1400) -> list[dict[str, Any]]:
    lines = text.replace("\r\n", "\n").split("\n")
    blocks: list[str] = []
    cur: list[str] = []
    for line in lines:
        if re.match(r"^\s*#{1,6}\s+", line) and cur:
            blocks.append("\n".join(cur))
            cur = [line]
        elif line.strip():
            cur.append(line)
        else:
            if cur:
                blocks.append("\n".join(cur))
                cur = []
    if cur:
        blocks.append("\n".join(cur))
    pages: list[dict[str, Any]] = []
    page_buf = ""
    page_no = 1
    section = ""
    for b in blocks:
        first = b.splitlines()[0].strip() if b.splitlines() else ""
        if re.match(r"^\s*#{1,6}\s+", first) or HEADING_RE.match(first):
            section = re.sub(r"^\s*#{1,6}\s+", "", first)[:80]
        if len(page_buf) + len(b) > approx_chars and page_buf:
            pages.append({"page": page_no, "text": page_buf, "extraction": "native", "section": section})
            page_no += 1
            page_buf = ""
        page_buf += b + "\n"
    if page_buf.strip():
        pages.append({"page": page_no, "text": page_buf, "extraction": "native", "section": section})
    return pages


def read_text_file(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except Exception:
            continue
    return ""


# ---------------------------------------------------------------- paper index

SECTION_RE = re.compile(
    r"^\s*#{0,6}\s*(?:(?:\d+(?:\.\d+)*)[.)]?\s*)?(abstract|introduction|background|related work|methods?|"
    r"materials and methods|results?|discussion|conclusions?|limitations?|future work|references|"
    r"acknowledge?ments?|摘要|引言|背景|相关工作|方法|材料与方法|结果|讨论|结论|局限|限制|展望|参考文献)\b",
    re.IGNORECASE | re.MULTILINE)
OBJECT_RE = re.compile(
    r"(?i)(?:Supplementary\s+)?(?:Figure|Fig\.?|FIG\.?|Table|TAB\.?|图|表|公式)\s*0*\d+[a-zA-Z]?")


def normalize_object_id(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw).strip()
    s = re.sub(r"(?i)\bfig\b\.?\s*", "Figure ", s)
    s = re.sub(r"(?i)\btab\b\.?\s*", "Table ", s)
    s = re.sub(r"(?i)\btable\b\s*", "Table ", s)
    s = re.sub(r"(?i)^(supplementary )?figure\s*0*(\d+)", lambda m: (m.group(1) or "") + "Figure " + m.group(2), s)
    s = re.sub(r"(?i)^table\s*0*(\d+)", lambda m: "Table " + m.group(1), s)
    s = re.sub(r"^图\s*0*(\d+)", lambda m: "图 " + m.group(1), s)
    s = re.sub(r"^表\s*0*(\d+)", lambda m: "表 " + m.group(1), s)
    s = re.sub(r"^公式\s*0*(\d+)", lambda m: "公式 " + m.group(1), s)
    return re.sub(r"\s+", " ", s).strip()


def sentence_split(text: str, min_len: int = 20, max_len: int = 500) -> list[str]:
    flat = C.flatten_text(text)
    out: list[str] = []
    for cjk_part in re.split(r"(?<=[。！？])", flat):
        for unit in re.split(r"(?<=[.!?])\s+", cjk_part):
            s = unit.strip()
            if min_len <= len(s) <= max_len:
                out.append(s)
    return out


def build_paper_index(pages: list[dict[str, Any]], policy: dict[str, Any], language: str) -> dict[str, Any]:
    fr = policy["figure_rules"]
    title = ""
    for p in pages[:2]:
        for block in p.get("text", "").splitlines():
            s = block.strip().lstrip("#").strip()
            if 8 <= len(s) <= 200 and not s.endswith("."):
                title = s
                break
        if title:
            break

    sections: list[dict[str, Any]] = []
    for p in pages:
        for m in SECTION_RE.finditer(p.get("text", "")):
            line = p["text"][m.start():].splitlines()[0].strip().lstrip("#").strip()
            sname = re.sub(r"^\s*(\d+(\.\d+)*)[.)]?\s*", "", line).strip()[:80]
            if sname:
                sections.append({"name": sname, "page": p["page"],
                                 "locator": f"p.{p['page']} {sname}"})

    objects: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for p in pages:
        text = p.get("text", "")
        for m in OBJECT_RE.finditer(text):
            oid = normalize_object_id(m.group(0))
            fam = {"figure": "fig", "图": "fig", "table": "tbl", "表": "tbl", "公式": "eq"}.get(
                oid.split(" ")[0].casefold(), oid.split(" ")[0].casefold())
            desig = re.search(r"(\d+)\s*([a-zA-Z]?)", oid)
            key = (fam, (desig.group(1) + desig.group(2).casefold()) if desig else oid.casefold())
            if key in seen:
                continue
            seen.add(key)
            start = m.start()
            context = text[start:start + 320]
            context = re.split(r"(?<=[.!?。！？])\s+", context)[0].strip()
            caption = context[:300]
            kind = classify_figure_kind(caption)
            if re.search(r"(?i)\b(table|表)\b", oid):
                kind = "table_data"
            objects.append({"object_id": oid, "page": p["page"], "caption": caption,
                            "kind": kind, "locator": f"p.{p['page']} {oid}"})
    tables = [o for o in objects if o["kind"] == "table_data" or re.search(r"(?i)(table|表)", o["object_id"])]
    figures = [o for o in objects if o not in tables]

    numbers: list[dict[str, Any]] = []
    for p in pages:
        for row in C.extract_numbers(p.get("text", "")):
            if len(row["value"]) > 12:
                continue
            ctx = row["context"]
            if not row["unit"] and not re.search(r"(=\s*\d|%|\d\.\d)", ctx):
                continue
            numbers.append({"value": row["value"], "unit": row["unit"], "page": p["page"],
                            "context": ctx.strip()[:200]})
    claims: list[dict[str, Any]] = []
    limitations: list[dict[str, Any]] = []
    contributions: list[dict[str, Any]] = []
    conclusions: list[dict[str, Any]] = []
    all_sentences: list[dict[str, Any]] = []
    probes = policy["evidence_rules"]["probe_coverage"]
    for p in pages:
        sec_name = ""
        for sec in sections:
            if sec.get("page") == p["page"]:
                sec_name = sec.get("name", "")
        for s in sentence_split(p.get("text", "")):
            all_sentences.append({"page": p["page"], "section": sec_name, "text": s})
            low = s.casefold()
            if any(re.search(pat, low) for pat in probes["limitation"]):
                limitations.append({"page": p["page"], "text": s})
                continue
            if any(re.search(pat, low) for pat in probes["contribution"]):
                contributions.append({"page": p["page"], "text": s})
                continue
            if any(re.search(pat, low) for pat in probes["conclusion"]):
                conclusions.append({"page": p["page"], "text": s, "kind": "interpretation"})
                continue
            if any(re.search(pat, low) for pat in probes["number"]):
                claims.append({"page": p["page"], "text": s, "kind": "reported_fact"})
    profile = classify_design_profile(pages, policy)
    return {
        "schema": "paper-index/v1", "language": language, "title": title,
        "page_count": len(pages), "total_chars": sum(len(p.get("text", "")) for p in pages),
        "sections": sections, "figures": figures, "tables": tables, "numbers": numbers[:400],
        "claims": claims[:200], "limitations": limitations[:80],
        "contributions": contributions[:80], "conclusions": conclusions[:80],
        "sentences": all_sentences[:400],
        "design_profile": profile,
        "probes_searched": {k: len(v) for k, v in probes.items()},
    }


def classify_figure_kind(caption: str) -> str:
    low = caption.casefold()
    if re.match(r"(?i)\s*(table|表)", caption) or re.search(r"(?i)\b(table|表)\b", low[:24]):
        return "table_data"
    if re.search(r"(schematic|示意|原理|schematic diagram|paradigm|workflow|flow ?chart|流程图|framework|conceptual)", low):
        return "schematic"
    if re.search(r"(\bmodel\b|architecture|network structure|pipeline|模型|架构|系统结构|算法流程)", low):
        return "model_diagram"
    if re.search(r"(equation|公式)", low):
        return "equation"
    if re.search(r"(micrograph|microscopy|image of|fluorescence|photo|histolog|blot|gel|照片|显微|影像|染色)", low):
        return "qualitative_image"
    if re.search(r"(\bdata\b|measured|measurement|curve|spectrum|time series|box ?plot|bar ?chart|scatter|error bar|histogram|"
                r"数据|实测|测量|曲线|谱|误差棒|柱状|散点|\berror\b|drift|accuracy|precision|recall|latency|throughput|"
                r"\bloss\b|correlation|regression|\bmean\b|\bmedian\b|response|\brate\b|score|metric|survival|hazard)", low):
        return "experimental_data"
    if re.search(r"(\bvs\.?\b|comparison|reduction|improvement|对比|提升|下降|准确)", low):
        return "experimental_data"
    return "unknown"


def classify_design_profile(pages: list[dict[str, Any]], policy: dict[str, Any]) -> dict[str, Any]:
    text = C.flatten_text("\n".join(p.get("text", "") for p in pages)).casefold()
    scores: dict[str, int] = {}
    for name, probes in policy["design_profiles"]["probe"].items():
        scores[name] = sum(1 for pat in probes if re.search(pat.casefold(), text))
    best = max(scores, key=lambda k: (scores[k], -len(k))) if scores else "other"
    if scores.get(best, 0) == 0:
        best = "other"
    return {"profile": best, "scores": scores,
            "implication": policy["design_profiles"]["presentation_implications"].get(best, "")}


# ---------------------------------------------------------------- deck selection

def hint_scores(path: Path, keys: list[str], profile: dict[str, Any]) -> tuple[float, float, list[str]]:
    tokens = " ".join([path.name, *keys]).casefold()
    reasons: list[str] = []
    target = source = 0.0
    if re.search(r"template|master|theme|layout|target|模板|母版|版式", tokens):
        target += 45
        reasons.append("target-hint:name")
    if re.search(r"potx|potm", tokens):
        target += 25
    if re.search(r"starting|existing|original|source|input|deck|presentation|原始|源|已有|draft", tokens):
        source += 35
        reasons.append("source-hint:name")
    target += 4 * float(profile.get("layout_count", 0)) + 1.5 * float(profile.get("masters", 0))
    source += 2 * float(profile.get("slide_count", 0)) + 3 * float(profile.get("units", 0))
    if profile.get("slide_count", 0) <= 2 and profile.get("layout_count", 0) >= 5:
        target += 18
        reasons.append("template-like:few-slides-many-layouts")
    if profile.get("units", 0) >= 4:
        source += 10
        reasons.append("content-bearing")
    return round(target, 2), round(source, 2), reasons


def collect_materials(case: dict[str, Any], case_path: Path | None, input_dir: Path) -> list[dict[str, Any]]:
    refs: dict[Path, list[str]] = {}
    for key, value in walk_strings(case):
        resolved = resolve_reference(value, case_path.parent if case_path else input_dir, input_dir)
        if resolved:
            refs.setdefault(resolved, []).append(key)
    rows: list[dict[str, Any]] = []
    for p in sorted(x for x in input_dir.rglob("*") if x.is_file()):
        ext = p.suffix.casefold()
        if ext not in SOURCE_EXTS:
            continue
        row = {"path": str(p.resolve()), "relative_path": rel(p, input_dir),
               "bytes": p.stat().st_size, "sha256": C.sha256_file(p),
               "media_type": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
               "case_reference_keys": refs.get(p.resolve(), [])}
        if ext in PRESENTATION_EXTS:
            profile = OO.scan_pptx(p)
            profile["units"] = sum(len(s.get("units", [])) for s in profile.get("existing_slides", []))
            tscore, sscore, why = hint_scores(p, row["case_reference_keys"], profile)
            row.update({"kind": "presentation", "presentation": profile,
                        "target_score": tscore, "source_deck_score": sscore,
                        "classification_reasons": why})
        elif ext == ".pdf":
            row["kind"] = "pdf"
        elif ext in IMAGE_EXTS:
            row["kind"] = "image"
        elif ext == ".json":
            data = C.read_json(p, None)
            ref_hint = " ".join(row["case_reference_keys"]).casefold()
            if (isinstance(data, dict) and (data.get("slides") or data.get("units"))
                    and ("starting" in p.name.casefold() or "deck" in p.name.casefold()
                         or "starting_deck" in ref_hint or "source_deck" in ref_hint)):
                row["kind"] = "starting_deck_inventory"
                row["inventory"] = data
            else:
                row["kind"] = "text_source"
        else:
            row["kind"] = "text_source"
        rows.append(row)
    return rows


# ---------------------------------------------------------------- main

def run(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    input_dir = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    case_path = Path(args.case).resolve() if args.case else None
    if case_path is None:
        hits = sorted(input_dir.rglob("case.json"))
        case_path = hits[0] if hits else None
    task_path = Path(args.task).resolve() if args.task else None
    if task_path is None:
        hits = sorted(input_dir.rglob("task.md"))
        task_path = hits[0] if hits else None
    case = C.read_json(case_path, {}) if case_path else {}
    if not isinstance(case, dict):
        case = {"_case_parse_error": "root is not an object"}
    task_text = read_text_file(task_path) if task_path else ""

    rows = collect_materials(case, case_path, input_dir)
    decks = [r for r in rows if r.get("kind") == "presentation" and r["presentation"].get("readable")]
    target = max(decks, key=lambda r: (r.get("target_score", 0), r["presentation"].get("layout_count", 0),
                                       -r["presentation"].get("slide_count", 0)), default=None)
    source_pool = [r for r in decks if r is not target]
    source = max(source_pool, key=lambda r: (r.get("source_deck_score", 0),
                                             r["presentation"].get("units", 0)), default=None)
    inv_rows = [r for r in rows if r.get("kind") == "starting_deck_inventory"]

    # paper text sources
    paper_rows = [r for r in rows if r.get("kind") == "pdf"]
    text_rows = [r for r in rows if r.get("kind") == "text_source"
                 and not str(r["relative_path"]).endswith(("task.md", "case.json"))
                 and not str(r["relative_path"]).startswith(("environment/", "cases/"))]
    if not text_rows:
        text_rows = [r for r in rows if r.get("kind") == "text_source"
                     and not str(r["relative_path"]).endswith(("task.md", "case.json"))]
    pages: list[dict[str, Any]] = []
    extraction_meta: list[dict[str, Any]] = []
    for r in paper_rows:
        info = extract_pdf_pages(Path(r["path"]))
        r["extraction"] = {"tool": info["tool"], "status": info["status"], "pages": len(info["pages"]),
                           "total_chars": info["total_chars"], "error": info["error"]}
        for p in info["pages"]:
            pages.append({**p, "source": r["relative_path"]})
        extraction_meta.append({"path": r["relative_path"], **r["extraction"]})
    for r in text_rows:
        text = read_text_file(Path(r["path"]))
        if not text.strip():
            continue
        sp = split_text_pages(text)
        for p in sp:
            pages.append({**p, "source": r["relative_path"]})
        r["extraction"] = {"tool": "text-read", "status": "native", "pages": len(sp),
                           "total_chars": len(text)}
        extraction_meta.append({"path": r["relative_path"], **r["extraction"]})

    language = C.detect_language(task_text[:4000], *(p.get("text", "")[:2000] for p in pages[:6]))
    paper_index = build_paper_index(pages, policy, language)

    keys_constraints = constraint_from_keys(case)
    task_constraints = constraints_from_task(task_text)
    slide_declared = slide_count_from_case(case)
    slide_count = slide_declared or task_constraints.get("slide_count")
    if not slide_count:
        slide_count = policy["thresholds"]["default_slide_count"]
    max_slides = policy["thresholds"]["max_slides_absolute"]
    if slide_count > max_slides:
        slide_count = max_slides
    profile = {
        "schema": "case-profile/v1",
        "case_id": CC.case_id_of(case),
        "language": language,
        "task_text_chars": len(task_text),
        "slide_count": slide_count,
        "slide_count_source": ("case.json" if slide_declared else
                               ("task.md" if task_constraints.get("slide_count") else "policy.default_slide_count")),
        "duration_minutes": keys_constraints.get("duration") or task_constraints.get("duration_minutes"),
        "audience": keys_constraints.get("audience") or task_constraints.get("audience"),
        "venue": keys_constraints.get("venue"),
        "required_sections": keys_constraints.get("required_sections") or [],
        "full_source_rules": keys_constraints.get("full_source"),
        "uncertainty_rules": keys_constraints.get("uncertainty"),
        "constraints_from_case": keys_constraints,
        "constraints_from_task": task_constraints,
        "template_path": (target["path"] if target else
                          (str(resolve_reference(str(keys_constraints.get("template")), input_dir, input_dir))
                           if keys_constraints.get("template") else None)),
        "starting_deck_path": (source["path"] if source else
                               (str(resolve_reference(str(keys_constraints.get("starting_deck")), input_dir, input_dir))
                                if keys_constraints.get("starting_deck") else None)),
        "paper_paths": [r["relative_path"] for r in paper_rows] or [r["relative_path"] for r in text_rows],
        "output_contract": CC.find_contract(case),
    }

    template_inventory = {"target_inventory": (target["presentation"] if target else None),
                          "starting_deck_inventory": (source["presentation"] if source else
                                                      (_normalise_inventory(inv_rows[0]["inventory"])
                                                       if inv_rows else None)),
                          "warnings": []}
    if not target:
        template_inventory["warnings"].append("no readable template/deck found; a generated 16:9 template will be used")
    if target and source and source.get("source_deck_score", 0) < 20:
        template_inventory["warnings"].append("starting-deck classification is low-confidence; inspect before adaptation")

    staged: dict[str, str | None] = {"target": None, "starting_deck": None}
    stage_dir = work / "staged"
    stage_dir.mkdir(parents=True, exist_ok=True)
    if target:
        dest = stage_dir / "target.pptx"
        shutil.copy2(target["path"], dest)
        staged["target"] = str(dest)
    if source:
        dest = stage_dir / "starting.pptx"
        shutil.copy2(source["path"], dest)
        staged["starting_deck"] = str(dest)
    template_inventory["staged"] = staged

    source_index = {
        "schema": "source-index/v1", "case_id": profile["case_id"],
        "input_root": str(input_dir), "case_path": str(case_path) if case_path else None,
        "task_path": str(task_path) if task_path else None,
        "files": [{k: r[k] for k in ("relative_path", "path", "bytes", "sha256", "media_type",
                                     "case_reference_keys", "kind") if k in r}
                  | {"extraction": r.get("extraction"), "presentation_summary": _ps(r),
                     "inventory_summary": ({"slides": len((r.get("inventory") or {}).get("slides", [])),
                                            "units": sum(len(s.get("units", [])) for s in
                                                         (r.get("inventory") or {}).get("slides", [])
                                                         if isinstance(s, dict))}
                                           if r.get("kind") == "starting_deck_inventory" else None)}
                  | {"selected_role": ("target_template" if target and r is target
                                       else "starting_deck" if source and r is source
                                       else "supporting_source")}
                  for r in rows],
        "extraction": extraction_meta,
        "input_signature": C.input_signature(
            [(r["relative_path"], Path(r["path"]).read_bytes()) for r in rows
             if r["bytes"] <= 20_000_000] or [("empty", b"")]),
    }

    profile["template_path"] = staged["target"] or profile["template_path"]
    profile["starting_deck_path"] = staged["starting_deck"] or profile["starting_deck_path"]
    if not staged["starting_deck"] and inv_rows:
        profile["starting_deck_path"] = inv_rows[0]["path"]
        profile["starting_deck_format"] = "inventory-json"

    C.write_json(work / "source-index.json", source_index)
    C.write_json(work / "case-profile.json", profile)
    C.write_json(work / "paper-pages.json", {"schema": "paper-pages/v1", "language": language,
                                             "pages": pages, "extraction": extraction_meta})
    C.write_json(work / "paper-index.json", paper_index)
    C.write_json(work / "deck-inventory.json", template_inventory)

    limitations: list[str] = list(template_inventory["warnings"])
    if not pages:
        limitations.append("no paper text could be extracted; deck planning will be source-limited")
    if any(m["status"] == "requires_ocr" for m in extraction_meta):
        limitations.append("at least one PDF has no usable text layer; host OCR is required")
    if any(m["status"] == "pdf_encrypted" for m in extraction_meta):
        limitations.append("at least one PDF appears encrypted")
    uncertainties = []
    if paper_index["page_count"] == 0:
        uncertainties.append({"item": "paper text", "status": "not_checked",
                              "reason_zh": "材料未提供或不可解析；未据此编造内容"})

    payload = {
        "summary": ("Inputs were discovered, hashed and extracted; an early partial result was saved "
                    "before the deck plan exists."),
        "slide_plan": None,
        "presentation": None,
        "source_index": "source-index.json",
        "evidence_map": None,
        "sources": [{"path": r["relative_path"], "sha256": r["sha256"],
                     "role": (source_index["files"][i].get("selected_role"))}
                    for i, r in enumerate(rows)],
        "coverage": {"stage": "ingest", "page_count": paper_index["page_count"],
                     "figures": len(paper_index["figures"]), "tables": len(paper_index["tables"]),
                     "numbers": len(paper_index["numbers"]), "claims": len(paper_index["claims"]),
                     "limitations_sentences": len(paper_index["limitations"]),
                     "design_profile": paper_index["design_profile"]["profile"]},
        "uncertainties": uncertainties,
        "limitations": limitations,
        "exception_handling": [{"condition": m["path"], "status": m["status"], "handling": _handling(m["status"])}
                               for m in extraction_meta],
        "abstention": [],
        "changes": [{"seq": 1, "action": "discovered and hashed actual case files without modifying inputs"},
                    {"seq": 2, "action": "extracted paper text and recorded extraction quality"},
                    {"seq": 3, "action": "saved early partial result before deck planning"}],
        "run_status": "ingest",
        "artifacts": _artifacts(output),
        "quality_and_reproduction_evidence": {"extraction": extraction_meta,
                                              "input_signature": source_index["input_signature"]},
    }
    state = "partial"
    result, audit = CC.compose_result(case, state, payload)
    C.write_json(work / "contract-status.json", audit)
    C.write_json(output / "contract-status.json", audit)
    C.write_json(output / "source-index.json", source_index)
    C.write_json(output / "deck-inventory.json", template_inventory)
    C.write_json(output / "result.json", result)
    # copy the profile + paper index into output too for a self-describing bundle
    C.write_json(output / "case-profile.json", profile)
    C.write_json(output / "paper-index.json", paper_index)
    return {"status": state, "case": str(case_path) if case_path else None,
            "target_template": profile["template_path"], "starting_deck": profile["starting_deck_path"],
            "pages": paper_index["page_count"], "figures": len(paper_index["figures"]),
            "tables": len(paper_index["tables"]), "slide_count": slide_count,
            "contract_covered": audit["contract_covered"], "input_signature": source_index["input_signature"][:16],
            "result": str(output / "result.json")}


def _ps(row: dict[str, Any]) -> dict[str, Any] | None:
    p = row.get("presentation")
    if not p:
        return None
    return {k: p.get(k) for k in ("readable", "slide_count", "layout_count", "masters",
                                  "has_notes_master", "slide_size_emu", "bytes", "parts_count")} | {
        "units": sum(len(s.get("units", [])) for s in p.get("existing_slides", []))}


def _handling(status: str) -> str:
    return {
        "native": "text extracted with the page boundaries preserved; locators use p.N",
        "requires_ocr": "no text layer; marked requires_ocr and left for the host OCR tool",
        "pdf_encrypted": "PDF appears encrypted; content not inferred",
        "missing": "declared material not found",
    }.get(status, status)


def _artifacts(output: Path) -> list[dict[str, Any]]:
    rows = []
    for p in sorted(output.rglob("*")):
        if p.is_file() and p.name != "result.json":
            rows.append({"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
                         "sha256": C.sha256_file(p)})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--case")
    ap.add_argument("--task")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    try:
        report = run(args)
        print(json.dumps(report, ensure_ascii=False))
    except Exception as exc:
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        C.write_json(output / "result.json", {
            "case_id": None, "status": "failed",
            "summary": "Ingest failed before the case could be read.",
            "error": {"type": type(exc).__name__, "message": str(exc)},
            "limitations": ["no completion claim is made; inspect the error and the retained partial artifacts"],
            "changes": [{"seq": 1, "action": "failure recorded"}],
        })
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
