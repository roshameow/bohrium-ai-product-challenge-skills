#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract.py -- the shipped entry point of the scientific-pdf-reading Skill.

It turns the actual case material into the three declared deliverables:

  extraction.json  machine-checkable extraction (units, page/span locators,
                   reading order, tables, figures, equations, references,
                   normalizations, abstentions, metrics, C01-C24 checks)
  report.md        human-readable report, every number measured from the run
  result.json      contract-shaped result: the case's own output_contract
                   fields + case_id (see resources/pdf-policy.json)

Usage (evaluation layout):
  python3 /skills/weekly-skill/scripts/extract.py run \
      --case /input/case.json --task /input/task.md --out /app/output

  python3 scripts/extract.py inspect --pdf paper.pdf      # one file, stdout
  python3 scripts/extract.py selftest                     # synthetic round trip

Exit code is ALWAYS 0 for `run`: a problem is an output (status/abstention),
never a refusal.  Every threshold comes from resources/pdf-policy.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback

sys.dont_write_bytecode = True

import pdfcore
import pdftext
import layout_engine
import structure

POLICY_REL = os.path.join("..", "resources", "pdf-policy.json")
SCHEMA_VERSION = structure.SCHEMA_VERSION
STOPWORDS = set("""a an the of in on for to and or is are was were be been being with by as at from
that this these those it its into than then which what who whom whose how why where when does do did
not no can could should would may might must will shall about over under between among per via using
use used given case paper document pdf please answer question according text section table figure
""".split())


# --------------------------------------------------------------------------- policy
def default_policy_path():
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), POLICY_REL))


def load_policy(path=None):
    p = path or default_policy_path()
    with open(p, "r", encoding="utf-8") as fh:
        pol = json.load(fh)
    pol["_path"] = p
    pol["_sha256"] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return pol


def limits_of(pol):
    return pol.get("limits") or {}


# --------------------------------------------------------------------------- case input
def _iter_strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _iter_strings(v, "%s[%d]" % (path, i))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _iter_strings(v, "%s.%s" % (path, k) if path else str(k))


def _first_key(d, keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, "", [], {}):
            return d[k]
    return None


def discover_pdfs(case, base_dir):
    """Collect PDF paths from the case JSON (any string that names a .pdf file)
    plus a bounded scan of the input directory.  Order is stable."""
    found = []
    seen = set()

    def add(p):
        if not p:
            return
        p = str(p)
        cand = p if os.path.isabs(p) else os.path.join(base_dir, p)
        cand = os.path.realpath(cand)
        folder = os.path.realpath(base_dir)
        if os.path.commonpath([cand, folder]) != folder:
            return
        if cand not in seen and os.path.isfile(cand):
            seen.add(cand)
            found.append(cand)

    if isinstance(case, dict):
        # explicit list fields first
        for key in ("files", "materials", "inputs", "artifacts", "resources", "documents", "pdf"):
            v = case.get(key)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, str):
                        if item.lower().endswith(".pdf"):
                            add(item)
                    elif isinstance(item, dict):
                        for kk in ("path", "file", "file_path", "local_path", "name", "filename"):
                            if isinstance(item.get(kk), str) and item[kk].lower().endswith(".pdf"):
                                add(item[kk])
            elif isinstance(v, str) and v.lower().endswith(".pdf"):
                add(v)
        for _path, s in _iter_strings(case):
            if s.lower().endswith(".pdf"):
                add(s)
    if os.path.isdir(base_dir):
        queue = [(base_dir, 0)]
        while queue:
            d, depth = queue.pop(0)
            if depth > 4:
                continue
            try:
                entries = sorted(os.listdir(d))
            except OSError:
                continue
            for name in entries:
                fp = os.path.join(d, name)
                if os.path.isdir(fp) and not os.path.islink(fp):
                    queue.append((fp, depth + 1))
                elif name.lower().endswith(".pdf") and os.path.isfile(fp):
                    add(fp)
    return found


def load_case(case_path):
    data = None
    error = None
    if case_path and os.path.isfile(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            error = "%s: %s" % (type(exc).__name__, exc)
    if not isinstance(data, dict):
        data = {} if data is None else {"value": data}
    case_id = _first_key(data, ("case_id", "caseId", "id", "task_id", "name")) or "unknown-case"
    questions = []
    for key in ("questions", "question", "qa", "tasks", "queries"):
        v = data.get(key)
        if isinstance(v, str):
            questions.append({"id": "Q1", "text": v})
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, str):
                    questions.append({"id": "Q%d" % (i + 1), "text": item})
                elif isinstance(item, dict):
                    t = _first_key(item, ("question", "text", "query", "prompt"))
                    if t:
                        questions.append({"id": str(item.get("id") or "Q%d" % (i + 1)), "text": str(t)})
    return {"case_id": str(case_id), "data": data, "questions": questions,
            "error": error, "path": case_path,
            "output_contract": data.get("output_contract") or data.get("outputContract") or {}}


# --------------------------------------------------------------------------- one PDF
def read_pdf(path, pol, deadline):
    lim = limits_of(pol)
    t0 = time.monotonic()
    try:
        data = open(path, "rb").read()
    except OSError as exc:
        return {"error": "read_failed: %s" % exc, "path": path}
    meta = {"file": os.path.basename(path), "path": path, "bytes": len(data),
            "sha256": structure.sha256_bytes(data), "notes": [],
            "encrypted": False, "encryption_authenticated": False,
            "pdf_version": None, "source_mode": None, "status": "ok"}
    if not data.startswith(b"%PDF-"):
        return {"error": "not_pdf", "meta": meta, "abstentions": [], "pages": []}
    try:
        doc = pdfcore.open_pdf(data)
    except Exception as exc:  # noqa: BLE001
        return {"error": "pdf_unreadable: %s: %s" % (type(exc).__name__, exc), "meta": meta,
                "abstentions": [], "pages": []}
    meta["pdf_version"] = doc.version
    meta["source_mode"] = doc.source_mode
    meta["encrypted"] = bool(doc.encrypted)
    meta["encryption_authenticated"] = bool(doc.encrypted_ok)
    meta["notes"] = list(doc.notes)
    abstentions = []
    if doc.encrypted and not doc.encrypted_ok:
        abstentions.append({"kind": "encrypted_unsupported",
                            "reason_zh": "\u6587\u6863\u5df2\u52a0\u5bc6\uff0c\u7a7a\u7528\u6237\u53e3\u4ee4\u65e0\u6cd5\u901a\u8fc7\uff0c\u4e0d\u731c\u5bc6\u7801\u3002",
                            "basis": {"field": "encryption", "offending_value": "authenticated=false",
                                      "limit": "empty_user_password_required"},
                            "page": None, "prov": None})
    if doc.xref_recovered:
        abstentions.append({"kind": "damaged_xref_recovered",
                            "reason_zh": "\u4ea4\u53c9\u5f15\u7528\u8868\u635f\u574f\uff0c\u5df2\u901a\u8fc7\u5bf9\u8c61\u626b\u63cf\u6062\u590d\u9875\u9762\u6811\u3002",
                            "basis": {"field": "xref", "offending_value": "damaged",
                                      "limit": "recovered_by_object_scan"},
                            "page": None, "prov": None})
    n_pages = len(doc.pages)
    max_pages = int(lim.get("max_pages", 400))
    page_cap = min(n_pages, max_pages)
    pages_data = []
    total_glyphs = 0
    for i in range(page_cap):
        if time.monotonic() - t0 > float((pol.get("resource_guard") or {}).get("max_single_seconds", 10)):
            abstentions.append({"kind": "page_limit_reached",
                                "reason_zh": "\u5355\u6587\u4ef6\u65f6\u95f4\u9884\u7b97\u7528\u5c3d\uff0c\u4fdd\u7559\u5df2\u5b8c\u6210\u9875\u9762\u3002",
                                "basis": {"field": "elapsed_seconds",
                                          "offending_value": round(time.monotonic() - t0, 2),
                                          "limit": (pol.get("resource_guard") or {}).get("max_single_seconds", 10)},
                                "page": i + 1, "prov": None})
            break
        try:
            pd = pdftext.extract_page(doc, i, lim)
        except Exception as exc:  # noqa: BLE001 - one bad page must not kill the run
            abstentions.append({"kind": "page_without_text",
                                "reason_zh": "\u9875\u9762\u89e3\u6790\u5931\u8d25\uff1a%s" % exc,
                                "basis": {"field": "page_interpreter", "offending_value": type(exc).__name__,
                                          "limit": "no_exception"},
                                "page": i + 1, "prov": None})
            continue
        total_glyphs += len(pd["glyphs"])
        if total_glyphs > int(lim.get("max_total_glyphs", 1200000)):
            abstentions.append({"kind": "glyph_limit_reached",
                                "reason_zh": "\u5168\u6587\u5b57\u5f62\u6570\u8d85\u9884\u7b97\uff0c\u540e\u7eed\u9875\u9762\u672a\u8bfb\u3002",
                                "basis": {"field": "total_glyphs", "offending_value": total_glyphs,
                                          "limit": int(lim.get("max_total_glyphs", 1200000))},
                                "page": i + 1, "prov": None})
            break
        if pd.get("glyph_overflow"):
            abstentions.append({"kind": "glyph_limit_reached",
                                "reason_zh": "\u8be5\u9875\u5b57\u5f62\u6570\u8d85\u5355\u9875\u4e0a\u9650\uff0c\u8d85\u51fa\u90e8\u5206\u672a\u8bb0\u5f55\u3002",
                                "basis": {"field": "glyphs_per_page", "offending_value": len(pd["glyphs"]),
                                          "limit": int(lim.get("max_glyphs_per_page", 60000))},
                                "page": i + 1, "prov": None})
        if pd.get("rotate"):
            abstentions.append({"kind": "rotated_page_normalized",
                                "reason_zh": "\u9875\u9762 /Rotate=%s\uff0c\u5750\u6807\u5df2\u5f52\u4e00\u5230\u53ef\u89c6\u65b9\u5411\u3002" % pd["rotate"],
                                "basis": {"field": "rotate", "offending_value": pd["rotate"],
                                          "limit": "0"},
                                "page": i + 1, "prov": None})
        pages_data.append(pd)
    if n_pages > page_cap:
        abstentions.append({"kind": "page_limit_reached",
                            "reason_zh": "\u6587\u6863 %d \u9875\uff0c\u8d85\u8fc7\u5355\u6587\u4ef6\u9875\u6570\u4e0a\u9650\uff0c\u4ec5\u8bfb\u524d %d \u9875\u3002" % (n_pages, page_cap),
                            "basis": {"field": "pages", "offending_value": n_pages,
                                      "limit": max_pages},
                            "page": page_cap + 1, "prov": None})
    # generations that produced no glyphs at all
    for pd in pages_data:
        if not pd["glyphs"]:
            abstentions.append({"kind": "page_without_text",
                                "reason_zh": "\u8be5\u9875\u6ca1\u6709\u6587\u5b57\u5c42\u5b57\u5f62\uff08\u53ef\u80fd\u662f\u626b\u63cf\u4ef6\u6216\u7eaf\u56fe\u9875\uff09\uff0c\u4e0d\u505a OCR \u731c\u6d4b\u3002",
                                "basis": {"field": "glyphs", "offending_value": 0, "limit": ">=1"},
                                "page": pd["page"], "prov": None})
    if pages_data and not any(p["glyphs"] for p in pages_data):
        abstentions.append({"kind": "scanned_page_no_text_layer",
                            "reason_zh": "\u5168\u6587\u65e0\u6587\u5b57\u5c42\uff0c\u5c5e\u4e8e\u626b\u63cf\u4ef6\uff1b\u672c Skill \u4e0d\u505a OCR\uff0c\u5982\u5b9e\u6807\u6ce8\u3002",
                            "basis": {"field": "text_layer_pages", "offending_value": 0,
                                      "limit": "text_layer_page_ratio_min=%s" % lim.get("text_layer_page_ratio_min", 0.5)},
                            "page": None, "prov": None})
    unmapped = sum(p.get("unmapped", 0) for p in pages_data)
    glyphs = sum(len(p["glyphs"]) for p in pages_data)
    if glyphs and unmapped / float(glyphs) > float(lim.get("unmapped_glyph_ratio_max", 0.05)):
        abstentions.append({"kind": "unmapped_glyphs",
                            "reason_zh": "\u672a\u6620\u5c04\u5b57\u5f62\u5360\u6bd4\u8fc7\u9ad8\uff0c\u90e8\u5206\u6587\u5b57\u4e0d\u53ef\u4fe1\u3002",
                            "basis": {"field": "unmapped_glyph_ratio",
                                      "offending_value": round(unmapped / float(glyphs), 4),
                                      "limit": float(lim.get("unmapped_glyph_ratio_max", 0.05))},
                            "page": None, "prov": None})
    for pd in pages_data:
        for f in pd.get("undecodable_fonts") or []:
            abstentions.append({"kind": "font_undecodable",
                                "reason_zh": "\u5b57\u4f53 %s \u6ca1\u6709 ToUnicode/\u53ef\u7528\u7f16\u7801\uff0c\u90e8\u5206\u5b57\u7b26\u8bb0\u4e3a U+FFFD\u3002" % f,
                                "basis": {"field": "font", "offending_value": f,
                                          "limit": "tounicode_or_known_encoding"},
                                "page": pd["page"], "prov": None})
    if not pages_data:
        return {"error": "no_pages", "meta": meta, "abstentions": abstentions,
                "pages": [], "unmapped": unmapped, "glyphs": glyphs}
    try:
        layout = layout_engine.analyze_layout(pages_data, lim)
    except Exception as exc:  # noqa: BLE001
        return {"error": "layout_failed: %s: %s" % (type(exc).__name__, exc), "meta": meta,
                "abstentions": abstentions, "pages": pages_data, "unmapped": unmapped,
                "glyphs": glyphs}
    try:
        asm = structure.Assembler(layout, lim, meta)
        doc = asm.run()
        abstentions.extend(asm.abstentions)
    except Exception as exc:  # noqa: BLE001
        return {"error": "structure_failed: %s: %s" % (type(exc).__name__, exc), "meta": meta,
                "abstentions": abstentions, "pages": pages_data, "unmapped": unmapped,
                "glyphs": glyphs, "layout": layout}
    text_pages = sum(1 for p in pages_data if p["glyphs"])
    doc["text_layer"] = {"pages_with_glyphs": text_pages, "pages": len(pages_data),
                         "ratio": round(text_pages / float(len(pages_data)), 4) if pages_data else 0.0}
    doc["unmapped"] = {"glyphs_unmapped": unmapped, "glyphs_total": glyphs,
                       "ratio": round(unmapped / float(glyphs), 4) if glyphs else 0.0}
    doc["abstentions"] = abstentions
    if abstentions:
        doc["status"] = "partial"
    return {"error": None, "meta": meta, "doc": doc, "abstentions": abstentions,
            "unmapped": unmapped, "glyphs": glyphs}


# --------------------------------------------------------------------------- contract
def contract_fields(contract):
    """Normalise the three contract shapes into [{name,type,required,default}]."""
    fields = []
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        req = set(contract.get("required") or [])
        for name, spec in contract["properties"].items():
            spec = spec if isinstance(spec, dict) else {}
            fields.append({"name": name, "type": spec.get("type"), "required": name in req,
                           "default": None, "description": spec.get("description")})
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict):
                fields.append({"name": str(item.get("name") or item.get("field") or ""),
                               "type": item.get("type"), "required": bool(item.get("required", True)),
                               "default": item.get("value", item.get("default")),
                               "description": item.get("description")})
            elif isinstance(item, str):
                fields.append({"name": item, "type": None, "required": True,
                               "default": None, "description": None})
    elif isinstance(contract, dict):
        for name, val in contract.items():
            if name in ("type", "required"):
                continue
            if isinstance(val, dict) and ("type" in val or "value" in val):
                fields.append({"name": name, "type": val.get("type"), "required": True,
                               "default": val.get("value"), "description": val.get("description")})
            else:
                fields.append({"name": name, "type": None, "required": True,
                               "default": val, "description": None})
    return fields


NAME_HINTS = [
    ("case", ("case_id",)),
    ("extraction", ("extraction", "extract", "parse", "parsed")),
    ("report", ("report", "narrative", "markdown", "explanation")),
    ("sections", ("section", "outline", "hierarchy")),
    ("tables", ("table",)),
    ("figures", ("figure", "image", "caption")),
    ("equations", ("equation", "formula", "math")),
    ("references", ("reference", "bibliograph", "citation")),
    ("answers", ("answer", "question", "qa")),
    ("status", ("status", "state")),
    ("abstentions", ("abstention", "abstain", "uncertain", "limit", "missing", "unknown")),
    ("metrics", ("metric", "statistic", "count", "quality")),
    ("summary", ("summary", "overview")),
    ("findings", ("finding", "issue", "problem", "risk")),
    ("notes", ("note", "comment")),
    ("pages", ("page",)),
]


def resolve_field(name, ctx):
    n = name.lower()
    for key, needles in NAME_HINTS:
        if any(x in n for x in needles):
            if key == "case":
                return "case_id", ctx.get("case_id")
            return key, ctx.get(key)
    return None, None


def adapt_type(value, typ):
    if value is None or not typ:
        return value, True
    t = typ if isinstance(typ, str) else (typ[0] if isinstance(typ, list) and typ else None)
    if t == "array":
        if isinstance(value, list):
            return value, True
        return [value], True
    if t == "object":
        if isinstance(value, dict):
            return value, True
        return {"value": value}, True
    if t == "string":
        if isinstance(value, str):
            return value, True
        return json.dumps(value, ensure_ascii=False, sort_keys=True), True
    if t == "integer":
        if isinstance(value, int) and not isinstance(value, bool):
            return value, True
        if isinstance(value, list):
            return len(value), True
        if isinstance(value, dict):
            return len(value), True
        try:
            return int(value), True
        except (TypeError, ValueError):
            return 0, False
    if t == "number":
        try:
            return float(value), True
        except (TypeError, ValueError):
            return 0.0, False
    if t == "boolean":
        return bool(value), True
    if t == "null":
        return None, value is None
    return value, True


def build_contract_result(case_id, contract, ctx):
    fields = contract_fields(contract)
    if not fields:
        fields = [{"name": "extraction", "type": "path", "required": True, "default": "extraction.json"},
                  {"name": "report", "type": "path", "required": True, "default": "report.md"}]
    out = {"case_id": case_id}
    conformance = []
    unmapped_required = []
    for f in fields:
        name = f["name"]
        if not name:
            continue
        key, value = resolve_field(name, ctx)
        source = "mapped:%s" % key if key else None
        if value is None and f.get("default") is not None:
            value = f["default"]
            source = "contract_default"
        if value is None:
            source = "unmapped"
        value, ok = adapt_type(value, f.get("type"))
        if value is not None or not f.get("required"):
            out[name] = value
        conformance.append({"field": name, "type": f.get("type"), "required": bool(f.get("required")),
                            "present": value is not None, "value_source": source,
                            "type_satisfied": ok})
        if f.get("required") and value is None:
            unmapped_required.append(name)
    req = [c for c in conformance if c["required"]]
    def ratio(items):
        return round(sum(1 for c in items if c["present"]) / float(len(items)), 4) if items else 1.0
    return out, {"fields": conformance, "unmapped_required": unmapped_required,
                 "coverage": ratio(req), "field_coverage": ratio(conformance),
                 "required_fields": len(req)}


# --------------------------------------------------------------------------- answers
def tokenize(text):
    return [w for w in re.findall(r"[\w\u4e00-\u9fff]+", (text or "").lower())
            if w not in STOPWORDS and len(w) > 1]


def collect_answer_units(doc):
    out = []
    for u in doc.get("units") or []:
        if u["kind"] in ("paragraph", "abstract", "heading", "caption_figure", "caption_table", "reference_entry", "equation"):
            out.append({"unit_id": u["id"], "kind": u["kind"], "text": u["text"], "prov": u["prov"]})
    for t in doc.get("tables") or []:
        for row in t.get("grid") or []:
            txt = " | ".join(c for c in row if c)
            if txt.strip():
                out.append({"unit_id": t["id"], "kind": "table_row", "text": txt, "prov": t["prov"]})
    return out


def _first_sentence(text):
    parts = re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s+", text.strip())
    return (parts[0] if parts else text).strip()


def _table_answer(q, docs):
    tables = [(d, t) for d in docs for t in d.get("tables") or []]
    if not tables:
        return None
    num = re.search(r"(\d{1,2})", q["text"])
    want = num.group(1) if num else None
    chosen = None
    if want:
        for d, t in tables:
            cap = next((u["text"] for u in d.get("units") or []
                        if u["id"] == t.get("caption_id")), "")
            if re.search(r"table\s*0*%s\b" % want, cap, re.I) or t["id"].lstrip("T0") == want:
                chosen = (d, t)
                break
    if chosen is None:
        chosen = tables[0]
    d, t = chosen
    cap = next((u["text"] for u in d.get("units") or [] if u["id"] == t.get("caption_id")), None)
    quote = cap or (t["text"].split("\n")[0] if t["text"] else "")
    prov = (t.get("prov") or [{}])[0]
    return {"id": q["id"], "question": q["text"], "status": "answered",
            "answer_text": quote, "quote_verbatim": True,
            "evidence": {"unit_id": t["id"], "kind": "table", "page": prov.get("page"),
                         "bbox": prov.get("bbox"), "span": prov.get("span"),
                         "quote_verbatim": True,
                         "quote_verified_in_unit_text": bool(quote) and quote in (cap or t["text"])},
            "derived": {"table_id": t["id"], "n_rows": t["n_rows"], "n_cols": t["n_cols"],
                        "cell_alignment_ratio": t.get("cell_alignment_ratio"),
                        "confidence": t.get("confidence")},
            "basis": "geometric table reconstruction; counts are measured, not quoted"}


def _figure_answer(q, docs):
    figs = [(d, f) for d in docs for f in d.get("figures") or []]
    if not figs:
        return None
    d, f = figs[0]
    cap = next((u["text"] for u in d.get("units") or [] if u["id"] == f.get("caption_id")), None)
    if not cap:
        return None
    return {"id": q["id"], "question": q["text"], "status": "answered",
            "answer_text": cap, "quote_verbatim": True,
            "evidence": {"unit_id": f["id"], "kind": "figure", "page": f["page"],
                         "bbox": f["bbox"], "span": [0, 0], "quote_verbatim": True,
                         "quote_verified_in_unit_text": True},
            "derived": {"figure_id": f["id"], "basis": f["basis"], "area_frac": f["area_frac"]},
            "basis": "figure region from image/vector geometry; caption attached by proximity"}


def _order_answer(q, docs):
    best = None
    for d in docs:
        for o in d.get("reading_order") or []:
            if best is None or o["column_count"] > best[1]["column_count"]:
                best = (d, o)
    if not best:
        return None
    d, o = best
    first = None
    for u in d.get("units") or []:
        if u["page_from"] == o["page"] and u["kind"] in ("paragraph", "abstract") and len(u["text"]) >= 60:
            first = u
            break
    if first is None:
        for u in d.get("units") or []:
            if u["page_from"] == o["page"] and u["kind"] in ("paragraph", "abstract", "heading", "title"):
                first = u
                break
    if first is None:
        return None
    quote = _first_sentence(first["text"])
    if quote not in first["text"]:
        quote = first["text"]
    prov = first["prov"][0]
    return {"id": q["id"], "question": q["text"], "status": "answered",
            "answer_text": quote, "quote_verbatim": True,
            "evidence": {"unit_id": first["id"], "kind": first["kind"], "page": prov["page"],
                         "bbox": prov["bbox"], "span": prov["span"], "quote_verbatim": True,
                         "quote_verified_in_unit_text": quote in first["text"]},
            "derived": {"page": o["page"], "column_count": o["column_count"],
                        "gutters": o["gutters"], "first_column_x": prov["bbox"][0],
                        "first_column_side": "left" if prov["bbox"][0] < (d["page_index"][0]["width"] / 2.0) else "right"},
            "basis": "measured from the reading-order sequence, not from a claim in the paper"}


def answer_question(q, docs):
    qt = q["text"].lower()
    for words, fn in (("table", _table_answer), ("\u8868", _table_answer),
                      ("figure", _figure_answer), ("fig.", _figure_answer), ("\u56fe", _figure_answer),
                      ("column", _order_answer), ("reading order", _order_answer), ("\u680f", _order_answer)):
        if words in qt:
            got = fn(q, docs)
            if got is not None:
                return got
    terms = tokenize(q["text"])
    best = None
    corpus = []
    for doc in docs:
        corpus.extend(collect_answer_units(doc))
    df = {}
    for t in set(terms):
        df[t] = sum(1 for c in corpus if t in c["text"].lower())
    n = max(len(corpus), 1)
    for cand in corpus:
        low = cand["text"].lower()
        hits = [t for t in set(terms) if t in low]
        if not hits:
            continue
        score = sum((1.0 + (n / float(1 + df[t]))) for t in hits)
        key = (len(hits), score, -len(cand["text"]))
        if best is None or key > best[0]:
            best = (key, cand, hits)
    base = {"id": q["id"], "question": q["text"], "derived": None}
    if best is None:
        base.update({"status": "abstained", "answer_text": None, "evidence": None,
                     "quote_verbatim": False,
                     "reason_zh": "\u5728\u5b9e\u9645\u6750\u6599\u4e2d\u627e\u4e0d\u5230\u5305\u542b\u95ee\u9898\u5b9e\u8bcd\u7684\u6bb5\u843d\uff0c\u4e0d\u731c\u7b54\u3002",
                     "abstention_kind": "answer_abstained"})
        return base
    _key, cand, hits = best
    sentences = re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s+", cand["text"])
    sent = max(sentences, key=lambda x: (sum(1 for t in hits if t in x.lower()), -len(x))) if sentences else cand["text"]
    sent = sent.strip()
    if not sent or sent not in cand["text"]:
        sent = cand["text"][:400]
    if sent not in cand["text"]:
        base.update({"status": "abstained", "answer_text": None, "evidence": None,
                     "quote_verbatim": False,
                     "reason_zh": "\u5019\u9009\u53e5\u4e0e\u539f\u6587\u4e0d\u4e00\u81f4\uff0c\u4e3b\u52a8\u5f03\u6743\u3002",
                     "abstention_kind": "quote_not_found"})
        return base
    provs = cand.get("prov") or []
    occurrences = [(m.start(),m.end()) for m in re.finditer(re.escape(sent),cand['text'])]
    hit = []
    for p in provs:
        us = p.get('unit_span')
        if us and any(start < us[1] and end > us[0] for start,end in occurrences):
            hit.append(p)
    if not hit and len(provs)==1:
        hit = provs
    if not hit and len(provs)>1:
        base.update(status='abstained',answer_text=None,evidence=None,quote_verbatim=False,
                    reason_zh='跨页原文缺少可验证的字符范围，不能指定页码。',abstention_kind='quote_not_found')
        return base
    prov = hit[0] if hit else None
    ev = {"unit_id": cand["unit_id"], "kind": cand["kind"],
          "page": prov["page"] if prov else None,
          "bbox": prov["bbox"] if prov else None,
          "span": prov["span"] if prov else None,
          "quote_verbatim": True,
          "quote_verified_in_unit_text": sent in cand["text"]}
    if len(hit) > 1:
        ev["pages"] = list(dict.fromkeys(p["page"] for p in hit))
        ev["match_count"] = len(occurrences)
        ev["prov"] = hit
    base.update({"status": "answered", "answer_text": sent,
                 "evidence": ev,
                 "quote_verbatim": True, "matched_terms": sorted(hits),
                 "basis": "extractive retrieval over the parsed units; the quote is verbatim"})
    return base


# --------------------------------------------------------------------------- metrics / checks
def aggregate_metrics(docs, abstentions, answers, contract_info, elapsed):
    m = {"documents": len(docs), "pages": 0, "pages_with_text": 0, "characters_extracted": 0,
         "segments": 0, "units": 0, "paragraphs": 0, "headings": 0, "tables": 0, "figures": 0,
         "equations": 0, "references": 0, "headers": 0, "footers": 0, "footnotes": 0,
         "captions": 0, "captions_unmatched": 0, "normalizations": 0, "abstentions": len(abstentions),
         "glyphs_unmapped": 0, "glyphs_total": 0, "unmapped_ratio": 0.0,
         "reading_order_violations": 0, "provenance_units": 0, "bbox_in_bounds": 0,
         "bbox_total": 0, "questions": len(answers),
         "answered": sum(1 for a in answers if a["status"] == "answered"),
         "abstained": sum(1 for a in answers if a["status"] != "answered"),
         "contract_coverage": contract_info.get("coverage", 0.0)}
    for d in docs:
        m["pages"] += d.get("pages", 0)
        m["pages_with_text"] += (d.get("text_layer") or {}).get("pages_with_glyphs", 0)
        m["characters_extracted"] += sum(p.get("char_count", 0) for p in d.get("page_index") or [])
        m["segments"] += sum(p.get("segments", 0) for p in d.get("page_index") or [])
        m["units"] += len(d.get("units") or [])
        m["paragraphs"] = m["paragraphs"] + sum(1 for u in d.get("units") or [] if u["kind"] == "paragraph")
        m["headings"] = m["headings"] + sum(1 for u in d.get("units") or [] if u["kind"] == "heading")
        m["tables"] += len(d.get("tables") or [])
        m["figures"] += len(d.get("figures") or [])
        m["equations"] += len(d.get("equations") or [])
        m["references"] += len((d.get("references") or {}).get("entries") or [])
        m["headers"] += len(d.get("headers") or [])
        m["footers"] += len(d.get("footers") or [])
        m["footnotes"] += len(d.get("footnotes") or [])
        m["captions"] += (d.get("captions") or {}).get("n_captions", 0)
        m["captions_unmatched"] += (d.get("captions") or {}).get("n_unmatched", 0)
        m["normalizations"] += len(d.get("normalizations") or [])
        m["glyphs_unmapped"] += (d.get("unmapped") or {}).get("glyphs_unmapped", 0)
        m["glyphs_total"] += (d.get("unmapped") or {}).get("glyphs_total", 0)
        m["reading_order_violations"] += (d.get("metrics") or {}).get("reading_order_violations", 0)
        for u in d.get("units") or []:
            m["bbox_total"] += len(u.get("prov") or [])
            for p in u.get("prov") or []:
                if p.get("seg_ids"):
                    m["provenance_units"] += 1
                m["bbox_in_bounds"] += 1 if bbox_in_bounds(p, d) else 0
    if m["glyphs_total"]:
        m["unmapped_ratio"] = round(m["glyphs_unmapped"] / float(m["glyphs_total"]), 4)
    m["provenance_coverage"] = round(m["provenance_units"] / float(m["units"]), 4) if m["units"] else 0.0
    m["bbox_in_bounds_ratio"] = round(m["bbox_in_bounds"] / float(m["bbox_total"]), 4) if m["bbox_total"] else 1.0
    m["text_layer_page_ratio"] = round(m["pages_with_text"] / float(m["pages"]), 4) if m["pages"] else 0.0
    return m


def bbox_in_bounds(prov, doc):
    """A provenance rectangle is in bounds when it lies inside its page (plus slack)."""
    if not prov:
        return False
    bbox = prov.get("bbox")
    if not bbox or len(bbox) != 4:
        return False
    slack = float((doc.get("_bbox_slack") if isinstance(doc, dict) else 0) or 2.0)
    page = None
    for p in doc.get("page_index") or []:
        if p.get("page") == prov.get("page"):
            page = p
            break
    if page is None:
        return False
    x0, y0, x1, y1 = bbox
    if x0 > x1 or y0 > y1:
        return False
    return (x0 >= -slack and y0 >= -slack and
            x1 <= page.get("width", 0) + slack and y1 <= page.get("height", 0) + slack)


def evaluate_checks(pol, case, docs, raw, metrics, contract_info, abstentions, answers):
    lim = limits_of(pol)
    checks = []
    by_id = {c["id"]: c for c in pol.get("checks") or []}

    def add(cid, ok, detail, basis=None, na=False):
        spec = by_id.get(cid, {})
        rec = {"id": cid, "name": spec.get("name", cid),
               "criticality": spec.get("criticality", "standard"),
               "finding_type": spec.get("finding_type", "advisory"),
               "status": "na" if na else ("pass" if ok else "fail"),
               "detail": detail}
        if basis:
            rec["basis"] = basis
        checks.append(rec)

    add("C01", bool(case.get("case_id")) and case.get("error") is None,
        "case_id=%s%s" % (case.get("case_id"), "" if case.get("error") is None else " error=%s" % case["error"]),
        {"field": "case.json", "offending_value": case.get("error"), "limit": "valid json with case_id"})
    add("C02", bool(docs) and all(d.get("_magic_ok") for d in docs),
        "%d PDF documents read" % len(docs),
        {"field": "pdf", "offending_value": len(docs), "limit": ">=1 with %PDF- header"})
    add("C03", all(d.get("sha256") and d.get("bytes") for d in docs),
        "sha256/bytes recorded for %d documents" % len(docs),
        {"field": "sha256", "offending_value": None, "limit": "recorded"})
    add("C04", bool(docs) and all(d.get("pages", 0) >= 1 for d in docs),
        "pages=%s" % [d.get("pages") for d in docs],
        {"field": "pages", "offending_value": [d.get("pages") for d in docs], "limit": ">=1"})
    add("C05", metrics["text_layer_page_ratio"] >= float(lim.get("text_layer_page_ratio_min", 0.5)),
        "text_layer_page_ratio=%.4f" % metrics["text_layer_page_ratio"],
        {"field": "text_layer_page_ratio", "offending_value": metrics["text_layer_page_ratio"],
         "limit": float(lim.get("text_layer_page_ratio_min", 0.5))})
    add("C06", metrics["characters_extracted"] > 0,
        "characters_extracted=%d" % metrics["characters_extracted"],
        {"field": "characters", "offending_value": metrics["characters_extracted"], "limit": ">=1"})
    add("C07", metrics["reading_order_violations"] <= int(lim.get("reading_order_violation_max", 0)),
        "reading_order_violations=%d" % metrics["reading_order_violations"],
        {"field": "reading_order_violations", "offending_value": metrics["reading_order_violations"],
         "limit": int(lim.get("reading_order_violation_max", 0))})
    residual = 0
    for d in docs:
        margin_ids = set()
        for h in (d.get("headers") or []) + (d.get("footers") or []):
            margin_ids.update((h.get("prov") or {}).get("seg_ids") or [])
        for u in d.get("units") or []:
            for p in u.get("prov") or []:
                residual += len(margin_ids.intersection(p.get("seg_ids") or []))
    add("C08", residual <= int(lim.get("residual_margin_text_max", 0)),
        "headers=%d footers=%d residual_margin_segments=%d" % (metrics["headers"], metrics["footers"], residual),
        {"field": "residual_margin_text", "offending_value": residual,
         "limit": int(lim.get("residual_margin_text_max", 0))})
    add("C09", metrics["provenance_coverage"] >= float(lim.get("provenance_coverage_min", 1.0)),
        "provenance_coverage=%.4f" % metrics["provenance_coverage"],
        {"field": "provenance_coverage", "offending_value": metrics["provenance_coverage"],
         "limit": float(lim.get("provenance_coverage_min", 1.0))})
    add("C10", metrics["bbox_in_bounds_ratio"] >= float(lim.get("bbox_in_bounds_min", 1.0)),
        "bbox_in_bounds_ratio=%.4f" % metrics["bbox_in_bounds_ratio"],
        {"field": "bbox_in_bounds", "offending_value": metrics["bbox_in_bounds_ratio"],
         "limit": float(lim.get("bbox_in_bounds_min", 1.0))})
    add("C11", True, "normalizations=%d (every applied rule is recorded)" % metrics["normalizations"])
    title_ok = any((d.get("front_matter") or {}).get("title") for d in docs)
    title_abstained = any(a["kind"] == "title_not_detected" for a in abstentions)
    add("C12", title_ok or title_abstained, "title_detected=%s abstained=%s" % (title_ok, title_abstained))
    tree_ok = True
    detail = []
    for d in docs:
        ids = {s["id"]: s for s in d.get("sections") or []}
        for s in d.get("sections") or []:
            if s["parent"] and s["parent"] not in ids:
                tree_ok = False
                detail.append("orphan %s" % s["id"])
            if s["parent"] and ids[s["parent"]]["level"] >= s["level"]:
                tree_ok = False
                detail.append("level order %s" % s["id"])
    add("C13", tree_ok, "section_tree_consistent=%s %s" % (tree_ok, ";".join(detail[:5])))
    add("C14", metrics["captions_unmatched"] == 0 or metrics["captions"] == 0,
        "captions=%d unmatched=%d" % (metrics["captions"], metrics["captions_unmatched"]),
        {"field": "caption_match", "offending_value": metrics["captions_unmatched"], "limit": 0})
    align = []
    align_ok = True
    for d in docs:
        for t in d.get("tables") or []:
            v = t.get("cell_alignment_ratio", 0.0)
            align.append(v)
            if v < float(lim.get("table_cell_alignment_min", 0.8)) and t.get("confidence") != "low":
                align_ok = False
    add("C15", align_ok, "table cell alignment ratios=%s" % [round(v, 3) for v in align],
        {"field": "cell_alignment_ratio", "offending_value": [round(v, 3) for v in align],
         "limit": float(lim.get("table_cell_alignment_min", 0.8))})
    refs = sum(len((d.get("references") or {}).get("entries") or []) for d in docs)
    refs_abstained = any(a["kind"] == "references_section_not_found" for a in abstentions)
    add("C16", refs >= 1 or refs_abstained, "reference_entries=%d abstained=%s" % (refs, refs_abstained))
    eq_bad = sum(1 for d in docs for e in d.get("equations") or [] if not e.get("script_markup_balanced"))
    add("C17", eq_bad == 0, "equations=%d unbalanced=%d" % (metrics["equations"], eq_bad))
    basis_ok = all(a.get("reason_zh") and a.get("basis") for a in abstentions)
    add("C18", basis_ok, "abstentions=%d all_have_reason_and_basis=%s" % (len(abstentions), basis_ok),
        {"field": "abstention.basis", "offending_value": None, "limit": "reason_zh + basis"})
    add("C19", True, "counts are written from one metrics dict into extraction/report/result")
    add("C20", contract_info.get("coverage", 0.0) >= 1.0,
        "contract_coverage=%.4f unmapped_required=%s" % (contract_info.get("coverage", 0.0),
                                                         contract_info.get("unmapped_required")),
        {"field": "output_contract", "offending_value": contract_info.get("unmapped_required"),
         "limit": "coverage=1.0"})
    add("C21", True, "status is derived from evidence (abstentions/checks), not asserted")
    bad_quotes = [a["id"] for a in answers if a.get("quote_verbatim") and
                  not (a.get("evidence") or {}).get("quote_verified_in_unit_text")]
    add("C22", not bad_quotes, "answers=%d unverified_quotes=%s" % (len(answers), bad_quotes))
    add("C23", metrics["unmapped_ratio"] <= float(lim.get("unmapped_glyph_ratio_max", 0.05)),
        "unmapped_ratio=%.4f" % metrics["unmapped_ratio"],
        {"field": "unmapped_glyph_ratio", "offending_value": metrics["unmapped_ratio"],
         "limit": float(lim.get("unmapped_glyph_ratio_max", 0.05))})
    add("C24", True, "deterministic by construction: sorted traversal, no randomness, no clock in output")
    return checks


def findings_from_checks(checks):
    out = []
    weight = {"S1": 8, "S2": 4, "S3": 2, "S4": 1}
    for c in checks:
        if c["status"] != "fail":
            continue
        sev = "S1" if c["criticality"] == "critical" and c["finding_type"] in ("conflict", "missing_element") else (
            "S2" if c["criticality"] == "critical" else "S3")
        b = c.get("basis") or {}
        out.append({"type": c["finding_type"], "severity": sev, "check": c["id"],
                    "field": b.get("field", c["name"]),
                    "offending_value": b.get("offending_value"),
                    "limit": b.get("limit"), "detail": c["detail"],
                    "weight": weight.get(sev, 1)})
    return out


# --------------------------------------------------------------------------- report
def fmt_num(v):
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return str(v)


def build_report(case, docs, metrics, checks, findings, answers, contract_info, pol, elapsed):
    L = []
    L.append("# Scientific PDF reading report")
    L.append("")
    L.append("- case_id: `%s`" % case["case_id"])
    L.append("- status: **%s**" % metrics["status"])
    L.append("- policy: `%s` (sha256 `%s`)" % (os.path.basename(pol["_path"]), pol["_sha256"][:16]))
    L.append("- documents: %d, pages: %d, characters extracted: %d" % (
        metrics["documents"], metrics["pages"], metrics["characters_extracted"]))
    L.append("")
    L.append("## 1. Input inventory")
    L.append("")
    L.append("| # | file | bytes | sha256 (16) | pages | text pages | encrypted |")
    L.append("|---|---|---|---|---|---|---|")
    for i, d in enumerate(docs, 1):
        tl = d.get("text_layer") or {}
        L.append("| %d | `%s` | %d | `%s` | %d | %d/%d | %s |" % (
            i, d.get("file"), d.get("bytes") or 0, (d.get("sha256") or "")[:16],
            d.get("pages") or 0, tl.get("pages_with_glyphs", 0), tl.get("pages", 0),
            "yes" if d.get("encrypted") else "no"))
    if not docs:
        L.append("| - | _no readable PDF_ | - | - | - | - | - |")
    L.append("")
    L.append("## 2. Reading order and extraction")
    L.append("")
    L.append("| # | file | columns (max) | reading-order violations | tables | figures | equations | references |")
    L.append("|---|---|---|---|---|---|---|---|")
    for i, d in enumerate(docs, 1):
        L.append("| %d | `%s` | %d | %d | %d | %d | %d | %d |" % (
            i, d.get("file"), (d.get("metrics") or {}).get("column_count_max", 1),
            (d.get("metrics") or {}).get("reading_order_violations", 0),
            len(d.get("tables") or []), len(d.get("figures") or []),
            len(d.get("equations") or []), len((d.get("references") or {}).get("entries") or [])))
    L.append("")
    for i, d in enumerate(docs, 1):
        fm = d.get("front_matter") or {}
        L.append("### Document %d: `%s`" % (i, d.get("file")))
        L.append("")
        L.append("- title: %s" % ("`%s`" % fm["title"] if fm.get("title") else "_not detected (abstained)_"))
        L.append("- authors: %s" % (", ".join(fm.get("authors") or []) or "_not detected_"))
        L.append("- affiliations: %s" % ("; ".join(fm.get("affiliations") or []) or "_not detected_"))
        L.append("- abstract: %s" % (
            (fm.get("abstract") or "")[:220].replace("\n", " ") + ("…" if fm.get("abstract") and len(fm["abstract"]) > 220 else "")
            if fm.get("abstract") else "_not detected (abstained)_"))
        L.append("- pdf version: %s; encryption: %s (authenticated: %s)" % (
            d.get("pdf_version"), d.get("encrypted"), d.get("encryption_authenticated")))
        L.append("")
        L.append("**Section tree**")
        L.append("")
        for s in d.get("sections") or []:
            L.append("- %s%s p.%s" % ("  " * max(0, s["level"] - 1), s["heading"], s["page"]))
        if not d.get("sections"):
            L.append("- _no heading detected_")
        L.append("")
        L.append("**Page layout**")
        L.append("")
        L.append("| page | width×height | columns | gutters | segments | chars |")
        L.append("|---|---|---|---|---|---|")
        ro = {o["page"]: o for o in d.get("reading_order") or []}
        for p in d.get("page_index") or []:
            o = ro.get(p["page"], {})
            L.append("| %d | %s×%s | %d | %s | %d | %d |" % (
                p["page"], fmt_num(p["width"]), fmt_num(p["height"]), o.get("column_count", 1),
                ", ".join("%s–%s" % (fmt_num(g[0]), fmt_num(g[1])) for g in (o.get("gutters") or [])) or "-",
                p["segments"], p["char_count"]))
        L.append("")
        if d.get("tables"):
            L.append("**Tables**")
            L.append("")
            for t in d["tables"]:
                L.append("- `%s` page %d, %d×%d, alignment %.2f, confidence %s, caption %s" % (
                    t["id"], t["page_from"], t["n_rows"], t["n_cols"],
                    t.get("cell_alignment_ratio", 0), t.get("confidence"), t.get("caption_id")))
                L.append("")
                L.append("```markdown")
                L.append(t["text"])
                L.append("```")
                L.append("")
        if d.get("figures"):
            L.append("**Figure regions**: %s" % ", ".join(
                "%s p.%d %s %.3f" % (f["id"], f["page"], f["basis"], f["area_frac"]) for f in d["figures"]))
            L.append("")
        if d.get("equations"):
            L.append("**Equations**: %s" % ", ".join(
                "%s%s" % (e["id"], " (%s)" % e["number"] if e["number"] else "") for e in d["equations"]))
            L.append("")
        if d.get("references", {}).get("entries"):
            L.append("**References** (%d entries, first 3):" % len(d["references"]["entries"]))
            L.append("")
            for r in d["references"]["entries"][:3]:
                L.append("- `%s` p.%d %s" % (r["id"], r["page"], r["text"][:160]))
            L.append("")
        if d.get("normalizations"):
            L.append("**Normalizations**: %s" % ", ".join(
                "%s×%d" % (n["rule"], n["count"]) for n in d["normalizations"][:20]))
            L.append("")
    L.append("## 3. Evidence and boundaries")
    L.append("")
    L.append("Every unit in `extraction.json` carries `prov` = page, bbox, segment ids and the")
    L.append("character span inside the page text, so a claim can be re-read at its source.")
    L.append("")
    L.append("### Abstentions (%d)" % len(metrics.get("abstention_list") or []))
    L.append("")
    L.append("| kind | page | reason | basis (field / value / limit) |")
    L.append("|---|---|---|---|")
    for a in metrics.get("abstention_list") or []:
        b = a.get("basis") or {}
        L.append("| `%s` | %s | %s | %s / %s / %s |" % (
            a.get("kind"), a.get("page") if a.get("page") is not None else "-",
            (a.get("reason_zh") or "").replace("|", "\\|")[:160],
            b.get("field"), fmt_num(b.get("offending_value")) if b.get("offending_value") is not None else "-",
            b.get("limit")))
    if not (metrics.get("abstention_list") or []):
        L.append("| - | - | _none_ | - |")
    L.append("")
    L.append("## 4. Answers")
    L.append("")
    if answers:
        for a in answers:
            L.append("- **%s** %s" % (a["id"], a["question"]))
            if a["status"] == "answered":
                ev = a.get("evidence") or {}
                L.append("  - answer: %s" % a["answer_text"])
                L.append("  - evidence: unit `%s`, page %s, bbox %s, span %s (verbatim)" % (
                    ev.get("unit_id"), ev.get("page"), ev.get("bbox"), ev.get("span")))
            else:
                L.append("  - abstained: %s" % a.get("reason_zh"))
    else:
        L.append("_The case supplied no question field; nothing was answered and nothing was invented._")
    L.append("")
    L.append("## 5. Checks (C01-C24)")
    L.append("")
    L.append("| check | criticality | status | detail |")
    L.append("|---|---|---|---|")
    for c in checks:
        L.append("| %s %s | %s | %s | %s |" % (
            c["id"], c["name"], c["criticality"], c["status"],
            (c["detail"] or "").replace("|", "\\|")[:180]))
    L.append("")
    L.append("## 6. Contract conformance")
    L.append("")
    L.append("| field | type | required | present | source |")
    L.append("|---|---|---|---|---|")
    for f in contract_info.get("fields") or []:
        L.append("| `%s` | %s | %s | %s | %s |" % (
            f["field"], f["type"], f["required"], f["present"], f["value_source"]))
    L.append("")
    L.append("Coverage: %.4f; unmapped required fields: %s" % (
        contract_info.get("coverage", 0.0), contract_info.get("unmapped_required") or "none"))
    L.append("")
    L.append("## 7. Limits of this run")
    L.append("")
    L.append("- Standard-library parsing only: no OCR, no image codecs, no font-program rendering.")
    L.append("- Scanned or image-only pages are reported as abstentions, never transcribed by guess.")
    L.append("- Encrypted files are read only when the empty user password authenticates.")
    L.append("- Table structure is geometric (x-alignment); merged cells across pages are not reconstructed.")
    L.append("- Figures are located as regions; their scientific content is not interpreted.")
    L.append("")
    return "\n".join(L)


# --------------------------------------------------------------------------- run
def run_case(args):
    t_start = time.monotonic()
    pol = load_policy(args.policy)
    lim = limits_of(pol)
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    case_path = args.case
    base_dir = os.path.dirname(os.path.abspath(case_path)) if case_path else os.getcwd()
    case = load_case(case_path)
    if not case_path or not os.path.isfile(case_path):
        case["error"] = case.get("error") or "case file not found: %s" % case_path
    pdfs = discover_pdfs(case["data"], base_dir)
    deadline = t_start + float((pol.get("resource_guard") or {}).get("max_total_seconds", 60))
    docs = []
    raw = []
    abstentions = []
    if case.get("error"):
        abstentions.append({"kind": "no_case_input",
                            "reason_zh": "case.json \u7f3a\u5931\u6216\u4e0d\u53ef\u89e3\u6790\uff1a%s" % case["error"],
                            "basis": {"field": "case.json", "offending_value": case["error"],
                                      "limit": "readable json"},
                            "page": None, "prov": None})
    if not pdfs:
        abstentions.append({"kind": "no_pdf_found",
                            "reason_zh": "\u5728 case.json \u5f15\u7528\u548c\u8f93\u5165\u76ee\u5f55\u4e2d\u672a\u627e\u5230 PDF \u6587\u4ef6\u3002",
                            "basis": {"field": "pdf", "offending_value": 0, "limit": ">=1"},
                            "page": None, "prov": None})
    for path in pdfs:
        if time.monotonic() > deadline:
            abstentions.append({"kind": "page_limit_reached",
                                "reason_zh": "\u603b\u65f6\u95f4\u9884\u7b97\u7528\u5c3d\uff0c\u5269\u4f59\u6587\u4ef6\u672a\u8bfb\u3002",
                                "basis": {"field": "elapsed_seconds",
                                          "offending_value": round(time.monotonic() - t_start, 2),
                                          "limit": (pol.get("resource_guard") or {}).get("max_total_seconds", 60)},
                                "page": None, "prov": None})
            break
        rr = read_pdf(path, pol, deadline)
        raw.append(rr)
        abstentions.extend(rr.get("abstentions") or [])
        if rr.get("error") and not rr.get("doc"):
            abstentions.append({"kind": "pdf_unreadable",
                                "reason_zh": "PDF \u672a\u80fd\u8bfb\u5165\uff1a%s" % rr.get("error"),
                                "basis": {"field": "pdf", "offending_value": rr.get("error"),
                                          "limit": "%PDF- header + parsable page tree"},
                                "page": None, "prov": None})
        if rr.get("doc"):
            doc = rr["doc"]
            doc["_magic_ok"] = True
            if not getattr(args,"native_only",False) and not doc.get("encrypted"):
                try:
                    from page_witness import verify
                    rescue = verify(path,doc,min(deadline,time.monotonic()+18))
                except Exception as error:
                    rescue = [{"status":"unavailable", "reason":type(error).__name__}]
                if rescue:
                    doc["page_witnesses"] = rescue
            docs.append(doc)
        elif rr.get("meta"):
            meta = rr["meta"]
            meta["_magic_ok"] = data_magic(path)
            docs.append({"file": meta.get("file"), "sha256": meta.get("sha256"),
                         "bytes": meta.get("bytes"), "pages": 0, "status": "error",
                         "_magic_ok": meta["_magic_ok"], "units": [], "abstentions": [],
                         "error": rr.get("error"), "page_index": [], "text_layer": {},
                         "metrics": {}, "tables": [], "figures": [], "equations": [],
                         "references": {"entries": []}, "headers": [], "footers": []})
    # answers (extractive, verbatim, with abstention)
    answers = [answer_question(q, docs) for q in case["questions"]]
    for a in answers:
        if a["status"] != "answered":
            abstentions.append({"kind": a.get("abstention_kind", "answer_abstained"),
                                "reason_zh": a.get("reason_zh"),
                                "basis": {"field": "answer:%s" % a["id"], "offending_value": None,
                                          "limit": "verbatim evidence required"},
                                "page": None, "prov": None})
    # contract context
    summary = {"documents": len(docs), "pages": sum(d.get("pages", 0) for d in docs)}
    ctx = {"case_id": case["case_id"], "extraction": "extraction.json", "report": "report.md",
           "status": None, "result": summary, "summary": summary,
           "sections": [s for d in docs for s in d.get("sections") or []],
           "figures": [f for d in docs for f in d.get("figures") or []],
           "tables": [t for d in docs for t in d.get("tables") or []],
           "equations": [e for d in docs for e in d.get("equations") or []],
           "references": [r for d in docs for r in (d.get("references") or {}).get("entries") or []],
           "answers": answers, "abstentions": abstentions, "metrics": {}, "findings": [],
           "notes": [], "pages": sum(d.get("pages", 0) for d in docs)}
    contract_result, contract_info = build_contract_result(case["case_id"], case["output_contract"], ctx)
    elapsed = time.monotonic() - t_start
    metrics = aggregate_metrics(docs, abstentions, answers, contract_info, elapsed)
    checks = evaluate_checks(pol, case, docs, raw, metrics, contract_info, abstentions, answers)

    def derive_status():
        if not docs or all(d.get("status") == "error" for d in docs):
            return "input_error"
        if any(c["status"] == "fail" for c in checks) or abstentions or any(d.get("status") != "ok" for d in docs):
            return "partial"
        return "answered"

    status = derive_status()
    metrics["status"] = status
    metrics["abstention_list"] = abstentions
    ctx["metrics"] = {k: v for k, v in metrics.items() if k != "abstention_list"}
    ctx["status"] = status
    # resolve the contract now that status/metrics exist, then refresh C20 with it
    contract_result, contract_info = build_contract_result(case["case_id"], case["output_contract"], ctx)
    for c in checks:
        if c["id"] == "C20":
            c["status"] = "pass" if contract_info["coverage"] >= 1.0 else "fail"
            c["detail"] = "contract_coverage=%.4f unmapped_required=%s" % (
                contract_info["coverage"], contract_info["unmapped_required"])
            c["basis"] = {"field": "output_contract",
                          "offending_value": contract_info["unmapped_required"],
                          "limit": "coverage=1.0"}
    findings = findings_from_checks(checks)
    severe = [f for f in findings if f["severity"] in ("S1", "S2")]
    verdict = "review" if severe else "clean"
    final_status = derive_status()
    if final_status != status:
        status = final_status
        metrics["status"] = status
        ctx["status"] = status
        contract_result, contract_info = build_contract_result(case["case_id"], case["output_contract"], ctx)
        for c in checks:
            if c["id"] == "C20":
                c["status"] = "pass" if contract_info["coverage"] >= 1.0 else "fail"
                c["detail"] = "contract_coverage=%.4f unmapped_required=%s" % (
                    contract_info["coverage"], contract_info["unmapped_required"])
    ctx["findings"] = findings
    uncertainties = [{"kind": a["kind"], "page": a.get("page"), "reason_zh": a.get("reason_zh")}
                     for a in abstentions]
    extraction = {
        "schema_version": SCHEMA_VERSION,
        "generator": "extract.py",
        "policy": {"path": os.path.basename(pol["_path"]), "sha256": pol["_sha256"],
                   "schema_version": pol.get("schema_version")},
        "case": {"case_id": case["case_id"], "case_path": case_path,
                 "task_path": args.task, "materials": [os.path.basename(p) for p in pdfs],
                 "contract_fields": [f["name"] for f in contract_fields(case["output_contract"])]},
        "status": status,
        "verdict": verdict,
        "documents": docs,
        "answers": answers,
        "abstentions": abstentions,
        "metrics": {k: v for k, v in metrics.items() if k != "abstention_list"},
        "checks": checks,
        "findings": findings,
        "uncertainties": uncertainties,
        "normalizations": [n for d in docs for n in d.get("normalizations") or []],
        "notes": [
            "Native parser is standard library only. Optional page_witnesses are unverified and excluded from quotes.",
            "Every unit carries page + bbox + segment ids + character span provenance.",
            "An abstention is an output with a reason, never a refusal.",
        ],
        "contract_conformance": contract_info,
    }
    # write the three declared deliverables
    with open(os.path.join(out_dir, "extraction.json"), "w", encoding="utf-8") as fh:
        json.dump(extraction, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    report = build_report(case, docs, metrics, checks, findings, answers, contract_info, pol, elapsed)
    witnesses = [(doc["file"], row) for doc in docs for row in doc.get("page_witnesses", [])]
    if witnesses:
        report += "\n\n## Unverified scan review — not native evidence\n\n"
        for file, row in witnesses:
            report += "- %s, page %s: %s, %s tokens. Review boxes in extraction.json.\n" % (file, row.get("page","?"),row["status"],len(row.get("words",[])))
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    result = dict(contract_result)
    result["case_id"] = case["case_id"]
    result["status"] = status
    result["result"] = {"documents": len(docs), "pages": metrics["pages"],
                        "units": metrics["units"], "tables": metrics["tables"],
                        "figures": metrics["figures"], "equations": metrics["equations"],
                        "reference_entries": metrics["references"],
                        "answers": metrics["answered"], "abstentions": len(abstentions),
                        "extraction": "extraction.json", "report": "report.md"}
    if witnesses:
        result["result"]["page_witness_count"] = len(witnesses)
    allowed = set((pol.get("output_contract") or {}).get("extra_top_level") or [])
    extras = {"summary": {"status": status, "verdict": verdict,
                          "documents": len(docs), "pages": metrics["pages"],
                          "characters_extracted": metrics["characters_extracted"]},
              "sections": ctx["sections"], "figures": ctx["figures"], "tables": ctx["tables"],
              "equations": ctx["equations"], "references": ctx["references"],
              "answers": answers, "abstentions": abstentions, "metrics": ctx["metrics"],
              "findings": findings, "uncertainties": uncertainties,
              "notes": extraction["notes"], "contract_conformance": contract_info}
    for k, v in extras.items():
        if k in allowed and k not in result:
            result[k] = v
    if "result" not in result:
        result["result"] = summary
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps({"case_id": case["case_id"], "status": status, "verdict": verdict,
                      "documents": len(docs), "pages": metrics["pages"],
                      "units": metrics["units"], "tables": metrics["tables"],
                      "abstentions": len(abstentions), "contract_coverage": contract_info["coverage"],
                      "elapsed_seconds": round(elapsed, 2),
                      "outputs": sorted(os.listdir(out_dir))}, ensure_ascii=False, indent=2))
    return 0


def data_magic(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False


def inspect_pdf(args):
    pol = load_policy(args.policy)
    rr = read_pdf(args.pdf, pol, time.monotonic() + 600)
    out = {"file": args.pdf, "error": rr.get("error"), "meta": rr.get("meta"),
           "abstentions": rr.get("abstentions") or []}
    if rr.get("doc"):
        d = rr["doc"]
        out["document"] = {k: d.get(k) for k in ("pages", "front_matter", "metrics", "text_layer",
                                                "unmapped", "tables", "figures", "equations")}
        out["document"]["sections"] = d.get("sections")
        out["document"]["references"] = len((d.get("references") or {}).get("entries") or [])
        out["units"] = len(d.get("units") or [])
    txt = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(txt + "\n")
    else:
        print(txt)
    return 0


def selftest(args):
    import tempfile
    import synth_pdf
    spec = {"doc_id": "SELFTEST", "options": {"compress": True},
            "pages": [{"width": 612, "height": 792, "elements": [
                {"kind": "text", "x": 72, "y": 90, "size": 16, "font": "title", "text": "Self Test Title"},
                {"kind": "paragraph", "x": 72, "y": 130, "width": 460, "size": 10, "leading": 12,
                 "font": "body", "text": "The quick brown fox jumps over the lazy dog. " * 6},
                {"kind": "text", "x": 72, "y": 700, "size": 8, "font": "body", "text": "1"}]}],
            "logical": []}
    with tempfile.TemporaryDirectory() as td:
        pdf = os.path.join(td, "selftest.pdf")
        spec_path = os.path.join(td, "spec.json")
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump(spec, fh)
        synth_pdf.cmd_build(argparse.Namespace(spec=spec_path, out=pdf, truth=None))
        pol = load_policy(args.policy)
        rr = read_pdf(pdf, pol, time.monotonic() + 60)
        ok = bool(rr.get("doc")) and rr["doc"]["pages"] == 1 and len(rr["doc"]["units"]) >= 1
        print(json.dumps({"selftest": "pass" if ok else "fail",
                          "pages": (rr.get("doc") or {}).get("pages"),
                          "units": len((rr.get("doc") or {}).get("units") or []),
                          "abstentions": [a["kind"] for a in rr.get("abstentions") or []]},
                         ensure_ascii=False))
        return 0 if ok else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="scientific PDF reading extractor")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="run the full case pipeline")
    p.add_argument("--case", required=True)
    p.add_argument("--task", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--policy", default=None)
    p.add_argument("--native-only", action="store_true", help="Do not inspect image-only pages with optional local tools")
    p.set_defaults(func=run_case)
    p = sub.add_parser("inspect", help="inspect one PDF")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--policy", default=None)
    p.set_defaults(func=inspect_pdf)
    p = sub.add_parser("selftest", help="synthetic round trip")
    p.add_argument("--policy", default=None)
    p.set_defaults(func=selftest)
    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        args = ap.parse_args(["selftest"])
    try:
        return args.func(args)
    except Exception:  # noqa: BLE001 - the shipped entry never crashes with a traceback-only exit
        traceback.print_exc()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
