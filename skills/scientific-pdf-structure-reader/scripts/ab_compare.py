#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ab_compare.py -- scripted A/B comparison on a synthetic paper with declared truth.

Arm A is the naive baseline: every glyph in content-stream order, concatenated,
with no layout, no margins, no structure and no provenance.
Arm B is this Skill's full pipeline.

The four dimensions and their weights come from resources/pdf-policy.json
(`ab_weights`). The truth is declared by the synthetic spec (`logical` blocks or
the page elements), not by the parser, so the comparison is not circular.

This is an ILLUSTRATIVE self-comparison on synthetic material, not the platform's
official whiteboard and not an official score.

  python3 scripts/ab_compare.py --spec examples/example-case/EX01/input/paper_spec.json \
      --out ../evidence/ab-example.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

sys.dont_write_bytecode = True

import extract
import pdfcore
import pdftext
import synth_pdf


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def truth_of(spec):
    """Declared truth from the spec: paragraphs, headings, title, table rows, refs."""
    paras, headings, table_rows, title = [], [], [], None
    for page in spec.get("pages") or []:
        for el in page.get("elements") or []:
            kind = el.get("kind")
            if kind == "paragraph":
                paras.append(el.get("text", ""))
            elif kind == "text":
                txt = el.get("text", "")
                if el.get("font") == "title" and title is None:
                    title = txt
                elif (el.get("font") == "bold" or re.match(r"^\d+(\.\d+)*\.?\s", txt)) \
                        and not re.match(r"^(table|figure|fig\.)\s", txt, re.I):
                    headings.append(txt)
                elif txt.startswith("[1]"):
                    paras.append(txt)
            elif kind == "table" and len(el.get("rows") or []) > 1:
                for row in el["rows"][1:]:
                    table_rows.append(" ".join(str(c) for c in row))
    return {"title": title, "paragraphs": [p for p in paras if len(p) > 20],
            "headings": headings, "table_rows": table_rows}


def arm_a_text(pages):
    """Naive baseline: glyphs in content order, no layout at all."""
    out = []
    for p in pages:
        for g in sorted(p["glyphs"], key=lambda g: g.seq):
            out.append(g.t)
    return norm("".join(out))


def arm_b(doc):
    units = doc.get("units") or []
    text = norm(" ".join(u["text"] for u in units
                         if u["kind"] in ("paragraph", "abstract", "heading", "title",
                                          "reference_entry", "caption_figure", "caption_table")))
    for t in doc.get("tables") or []:
        text = norm(text + " " + " ".join(" ".join(r) for r in t.get("grid") or []))
    return text


def contains_all(haystack, needle):
    return norm(needle) in haystack


def score_text(arm_text, truth):
    items = truth["paragraphs"]
    if not items:
        return 0.0
    hit = sum(1 for p in items if contains_all(arm_text, p))
    return round(hit / float(len(items)), 4)


def score_order(arm_text, truth):
    """A block counts only when it is contiguous AND blocks appear in truth order."""
    items = truth["paragraphs"]
    if len(items) < 2:
        return 0.0
    pos = [arm_text.find(norm(p)) for p in items]
    ok = 0
    last = -1
    for i in pos:
        if i < 0 or i <= last:
            continue
        ok += 1
        last = i
    return round(ok / float(len(items)), 4)


def score_structure(doc, truth):
    total = 0
    got = 0
    if truth["title"]:
        total += 1
        got += 1 if (doc.get("front_matter") or {}).get("title") == truth["title"] else 0
    headings = [u["text"] for u in doc.get("units") or [] if u["kind"] == "heading"]
    for h in truth["headings"]:
        total += 1
        got += 1 if any(h == x or h in x for x in headings) else 0
    table_md = " ".join(t.get("markdown", "") for t in doc.get("tables") or [])
    for row in truth["table_rows"]:
        total += 1
        cells = [c for c in row.split(" ") if c]
        got += 1 if all(c in table_md for c in cells) else 0
    refs = (doc.get("references") or {}).get("entries") or []
    if any(u["kind"] == "reference_entry" for u in doc.get("units") or []):
        total += 1
        got += 1 if refs else 0
    return round(got / float(total), 4) if total else 0.0


def score_hygiene(doc):
    units = doc.get("units") or []
    if not units:
        return 0.0
    ok = 0
    margin = set()
    for h in (doc.get("headers") or []) + (doc.get("footers") or []):
        margin.update((h.get("prov") or {}).get("seg_ids") or [])
    for u in units:
        good = True
        for p in u.get("prov") or []:
            if not (p.get("page") and p.get("bbox") and isinstance(p.get("span"), list)):
                good = False
            if margin.intersection(p.get("seg_ids") or []):
                good = False
        ok += 1 if good else 0
    return round(ok / float(len(units)), 4)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--policy", default=None)
    args = ap.parse_args(argv)
    pol = extract.load_policy(args.policy)
    lim = extract.limits_of(pol)
    spec = json.load(open(args.spec, encoding="utf-8"))
    truth = truth_of(spec)
    tmp = os.path.join(os.path.dirname(os.path.abspath(args.out or __file__)), "_ab_tmp.pdf")
    with open(tmp, "wb") as fh:
        fh.write(synth_pdf.build_pdf(spec))
    try:
        t0 = time.monotonic()
        rr = extract.read_pdf(tmp, pol, time.monotonic() + 60)
        elapsed_b = time.monotonic() - t0
        t0 = time.monotonic()
        doc_obj = pdfcore.open_pdf(open(tmp, "rb").read())
        pages = [pdftext.extract_page(doc_obj, i, lim) for i in range(len(doc_obj.pages))]
        txt_a = arm_a_text(pages)
        elapsed_a = time.monotonic() - t0
        doc_b = rr.get("doc") or {}
        txt_b = arm_b(doc_b)
        dims = {
            "text_fidelity": (score_text(txt_a, truth), score_text(txt_b, truth)),
            "reading_order": (score_order(txt_a, truth), score_order(txt_b, truth)),
            "structure": (0.0, score_structure(doc_b, truth)),
            "hygiene_provenance": (0.0, score_hygiene(doc_b)),
        }
        weights = pol.get("ab_weights") or {}
        def total(ix):
            wsum = sum(weights.get(k, 1) for k in dims) or 1
            return round(sum(weights.get(k, 1) * dims[k][ix] for k in dims) / float(wsum), 4)
        out = {"note": pol.get("ab_note_zh"),
               "spec": os.path.basename(args.spec),
               "truth_paragraphs": len(truth["paragraphs"]),
               "truth_headings": len(truth["headings"]),
               "truth_table_rows": len(truth["table_rows"]),
               "dimensions": {k: {"arm_a": v[0], "arm_b": v[1], "weight": weights.get(k)}
                              for k, v in dims.items()},
               "weighted_total": {"arm_a": total(0), "arm_b": total(1)},
               "elapsed_seconds": {"arm_a_glyph_extraction": round(elapsed_a, 3),
                                   "arm_b_full_pipeline": round(elapsed_b, 3)},
               "official": False}
        text = json.dumps(out, ensure_ascii=False, indent=2)
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        print(text)
    finally:
        if os.path.isfile(tmp):
            os.remove(tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
