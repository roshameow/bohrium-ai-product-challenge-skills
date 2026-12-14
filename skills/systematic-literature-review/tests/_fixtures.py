#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared fixture builders for the SLR engine test-suite.

Every fixture is explicitly synthetic and is created in a temporary directory
at runtime; nothing here is an organizer case or a benchmark answer.
"""

from __future__ import annotations

import json
import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SKILL, "scripts"))

import slr  # noqa: E402
import slr_core as core  # noqa: E402

BASE_QUESTION = ("Does intermittent fasting improve glycaemic control in adults "
                 "with type 2 diabetes?")
BASE_PICO = {
    "population": "adults with type 2 diabetes",
    "intervention": "intermittent fasting",
    "comparator": "standard diet",
    "outcome": "glycaemic control (HbA1c)",
}


def abstract(i, direction="decrease", year=2020, extra=""):
    verbs = {
        "decrease": "HbA1c decreased significantly in the intervention group",
        "increase": "HbA1c increased significantly in the intervention group",
        "null": "HbA1c did not significantly change in the intervention group",
    }
    return ("We studied 100 adults with type 2 diabetes receiving intermittent fasting "
            "versus standard diet for 12 weeks. %s (p = 0.03). Limitations: single centre. "
            "No competing interests.%s" % (verbs.get(direction, verbs["decrease"]), extra))


def record(i, direction="decrease", year=2020, doi=None, title=None,
           material=True, pub_type="journal_article", language="en", **extra):
    rec = {
        "id": "S%02d" % i,
        "title": title or ("Intermittent fasting and glycaemic control in type 2 "
                           "diabetes: trial %d" % i),
        "abstract": abstract(i, direction, year),
        "authors": "Author %d" % i,
        "year": year,
        "venue": "Synthetic Journal",
        "doi": doi if doi is not None else "10.1000/syn.%d" % i,
        "pub_type": pub_type,
        "language": language,
        "database": "PubMed",
    }
    if material:
        rec["file"] = "materials/src-%02d.md" % i
    rec.update(extra)
    return rec


def material_text(rec):
    return "# %s\n\n%s\n\n%s\n\nDOI: %s\n" % (
        rec.get("title", ""), rec.get("authors", ""), rec.get("abstract", ""),
        rec.get("doi", ""))


def write_case(tmp, case, materials=None, raw_case=None):
    os.makedirs(os.path.join(tmp, "materials"), exist_ok=True)
    if raw_case is not None:
        with open(os.path.join(tmp, "case.json"), "w", encoding="utf-8") as handle:
            handle.write(raw_case)
    else:
        with open(os.path.join(tmp, "case.json"), "w", encoding="utf-8") as handle:
            json.dump(case, handle, ensure_ascii=False, indent=2)
    for name, content in (materials or {}).items():
        path = os.path.join(tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(path, mode) as handle:
            handle.write(content)
    return tmp


def materials_for(records):
    out = {}
    for rec in records:
        rel = rec.get("file")
        if rel:
            out[rel] = material_text(rec)
    return out


def run(tmp, out=None, policy=None, overrides=None, extractions=None, run_at="2026-01-01"):
    out = out or os.path.join(tmp, "out")
    return slr.run_pipeline(tmp, out, policy=policy, run_at=run_at,
                            screening_overrides=overrides,
                            extraction_overrides=extractions)


def pdf_bytes(text):
    """Build a tiny valid PDF carrying one text string (stdlib only)."""
    content = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text.replace("(", r"\(")
               .replace(")", r"\)")).encode("latin-1")
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                   b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)
    return bytes(out)


def contract_fields(fields, required=None, additional=False):
    return {"fields": fields, "required": required or list(fields),
            "additionalProperties": additional}


DEFAULT_CONTRACT = contract_fields({
    "case_id": "string",
    "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
    "prisma": "object",
    "screening": "object",
    "evidence": "array",
    "synthesis": "object",
    "uncertainty": "object",
    "refusals": "array",
}, required=["case_id", "status", "prisma", "synthesis", "uncertainty"])


def base_case(records, contract=None, **extra):
    case = {
        "case_id": "synthetic-matrix-001",
        "research_question": BASE_QUESTION,
        "output_contract": contract or DEFAULT_CONTRACT,
        "records": records,
    }
    case.update(BASE_PICO)
    case.update(extra)
    return case


def load(out, name):
    with open(os.path.join(out, name), "r", encoding="utf-8") as handle:
        return json.load(handle)


def result_keys(out):
    return list(load(out, "result.json").keys())
