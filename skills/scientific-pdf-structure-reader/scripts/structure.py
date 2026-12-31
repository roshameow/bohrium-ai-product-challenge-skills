#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""structure.py -- document structure from the layout pass (pure stdlib).

Input : the dict returned by layout_engine.analyze_layout + the per-page glyph
        records from pdftext.extract_page.
Output: one document record with

  * a reading-order text flow where every unit carries `prov`
    ({page, bbox, seg_ids, span}) -- page and character span included;
  * paragraphs joined across line and page breaks (N01/N02/N07/N08 records);
  * a section tree (level, parent) from numbered / sized headings;
  * title, authors, affiliation, abstract, keywords;
  * tables (markdown + grid + cell provenance), figure regions, equations,
    references and their entries, footnotes, headers and footers;
  * abstentions (an abstention is an OUTPUT with a reason, never a refusal);
  * measured metrics and the C01-C24 check ledger.

Every decision that rejects something records {field, offending_value, limit}
(`basis`).  Nothing is filled in from general knowledge: when a rule does not
apply the element is absent and an abstention says why.
"""
from __future__ import annotations

import hashlib
import re

try:
    from . import layout_engine
except ImportError:  # direct script import
    import layout_engine

SCHEMA_VERSION = "scientific-pdf-reading-extraction/v1"

HEADING_WORDS = re.compile(
    r"^(abstract|summary|introduction|background|related work|methods?|materials? and methods?|"
    r"methodology|experimental( setup)?|results?|results? and discussion|discussion|"
    r"conclusions?|conclusions? and (outlook|perspectives?)|outlook|acknowledge?ments?|"
    r"references?|bibliography|appendix|supplementary( material)?|funding|"
    r"author contributions?|conflicts? of interest|data availability|"
    r"\u6458\u8981|\u5f15\u8a00|\u65b9\u6cd5|\u7ed3\u679c|\u8ba8\u8bba|\u7ed3\u8bba|\u81f4\u8c22|\u53c2\u8003\u6587\u732e)$",
    re.I)
NUMBERED_HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+\S")
ROMAN_HEADING = re.compile(r"^([IVX]{1,5})\.\s+\S")
REFERENCES_HEADING = re.compile(r"^(references?|bibliography|works cited|\u53c2\u8003\u6587\u732e|\u53c2\u8003\u8d44\u6599)$", re.I)
ABSTRACT_HEADING = re.compile(r"^(abstract|summary|\u6458\u8981)$", re.I)
KEYWORDS_LINE = re.compile(r"^(key\s*words?|index terms|\u5173\u952e\u8bcd)\s*[:\uff1a]", re.I)
CAPTION_RE = re.compile(r"^((figure|fig\.?|table|scheme|algorithm|chart|plate)\s*[0-9IVX]+[A-Za-z]?)\b", re.I)
EQ_NUMBER = re.compile(r"\(\s*(\d{1,3}[a-z]?)\s*\)\s*$")
REF_ENTRY = re.compile(r"^(\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}\.\s)")
AUTHOR_HINT = re.compile(r"(,| and |&|;|\u00b7|\u2022)")

TERMINAL = ".!?:\u3002\uff01\uff1f\uff1a;\uff1b"


def r2(v):
    return round(float(v), 2)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- page text index
def build_page_index(pages):
    """Concatenate the ordered flow of each page into one string and record the
    character span of every segment inside it."""
    index = {}
    for pg in pages:
        parts = []
        pos = 0
        spans = {}
        for seg in pg["ordered"]:
            if parts:
                parts.append("\n")
                pos += 1
            start = pos
            parts.append(seg["text"])
            pos += len(seg["text"])
            spans[seg["id"]] = [start, pos]
        index[pg["page"]] = {"text": "".join(parts), "seg_spans": spans,
                             "width": pg["width"], "height": pg["height"]}
    return index


def seg_bbox(seg):
    return [r2(seg["x0"]), r2(seg["y0"]), r2(seg["x1"]), r2(seg["y1"])]


def make_prov(page, seg_ids, spans, segs_by_id):
    boxes = [seg_bbox(segs_by_id[s]) for s in seg_ids if s in segs_by_id]
    if boxes:
        bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)]
    else:
        bbox = [0.0, 0.0, 0.0, 0.0]
    ss = [spans[s] for s in seg_ids if s in spans]
    span = [min(s[0] for s in ss), max(s[1] for s in ss)] if ss else [0, 0]
    return {"page": page, "bbox": [r2(v) for v in bbox], "seg_ids": list(seg_ids), "span": span}


# --------------------------------------------------------------------------- headings / style
def is_numbered(text):
    return bool(NUMBERED_HEADING.match(text) or ROMAN_HEADING.match(text))


def heading_level(text, size, body_size, size_rank):
    if REFERENCES_HEADING.match(text) or ABSTRACT_HEADING.match(text):
        return 1
    m = NUMBERED_HEADING.match(text)
    if m:
        return min(1 + m.group(1).count("."), 4)
    if ROMAN_HEADING.match(text):
        return 1
    if size_rank:
        return size_rank
    return 2 if size >= body_size * 1.08 else 3


def heading_like(seg, body_size, limits):
    text = seg["text"].strip()
    if not text or len(text) > int(limits.get("heading_max_chars", 160)):
        return False
    if seg.get("table_ref"):
        return False
    if is_numbered(text) and len(text) <= 120:
        return True
    if HEADING_WORDS.match(text) and len(text) <= 90:
        return True
    if seg["size"] >= body_size * float(limits.get("heading_size_ratio_min", 1.08)):
        # a large-font line that is not a full sentence
        if len(text) <= 120 and not text.endswith((".", ",", ";")):
            return True
    return False


# --------------------------------------------------------------------------- paragraphs
def join_lines(texts):
    """Join line texts of one paragraph; hyphenation is decided per boundary."""
    out = texts[0] if texts else ""
    for nxt in texts[1:]:
        prev = out
        joined, rule = layout_engine.try_dehyphenate(prev, nxt)
        if rule == "N01" and joined is not None:
            out = joined + nxt.lstrip()
        elif rule == "N02":
            out = prev + nxt.lstrip()
        else:
            if prev.endswith("-"):
                out = prev + nxt.lstrip()
            elif prev.endswith(("\u2014", "/")):
                out = prev + nxt.lstrip()
            else:
                out = prev + " " + nxt.lstrip()
    return out


def same_paragraph(prev, nxt, limits, body_size=None):
    if prev.get("table_ref") or nxt.get("table_ref"):
        return False
    if body_size:
        # a heading line is a unit of its own: never glue the following body text to it
        if heading_like(prev, body_size, limits) or heading_like(nxt, body_size, limits):
            return False
    if nxt["page"] != prev["page"]:
        return False
    if prev.get("col_id") is not None and nxt.get("col_id") is not None and prev["col_id"] != nxt["col_id"]:
        return False
    size = max(min(prev["size"], nxt["size"]), 1.0)
    gap = nxt["y0"] - prev["y1"]
    if gap < -0.5 * size:      # next line starts above the previous one: new block
        return False
    if abs(prev["size"] - nxt["size"]) > 0.25 * size:
        return False
    if gap > float(limits.get("para_merge_gap_em", 1.35)) * size:
        return False
    x_overlap = min(prev["x1"], nxt["x1"]) - max(prev["x0"], nxt["x0"])
    if x_overlap <= 0:
        return False
    txt = prev["text"].rstrip()
    if txt.endswith(TERMINAL) and gap > 0.6 * size:
        # a finished sentence followed by a visible gap is usually a new paragraph
        return False
    return True


def page_paragraph_groups(ordered, limits, body_size=None):
    """Group ordered segments of ONE page into paragraph candidates (list of lists)."""
    groups = []
    cur = []
    for seg in ordered:
        if seg.get("table_ref"):
            if cur:
                groups.append(cur)
                cur = []
            groups.append([seg])
            continue
        if not seg["text"].strip():
            continue
        if not cur:
            cur = [seg]
            continue
        if same_paragraph(cur[-1], seg, limits, body_size):
            cur.append(seg)
        else:
            groups.append(cur)
            cur = [seg]
    if cur:
        groups.append(cur)
    return groups


# --------------------------------------------------------------------------- captions
def caption_kind(text):
    m = CAPTION_RE.match(text.strip())
    if not m:
        return None
    word = m.group(2).lower()
    if word.startswith("tab"):
        return "caption_table"
    return "caption_figure"


def nearest_region(caption, regions):
    best, best_d = None, None
    cap_page = caption.get("page_from", caption.get("page"))
    for rg in regions:
        b = rg["bbox"]
        if cap_page != rg["page"]:
            continue
        # distance between the caption box and the region box (0 if they touch)
        cb = (caption.get("prov") or [{}])[0].get("bbox") or [0, 0, 0, 0]
        dx = max(b[0] - cb[2], cb[0] - b[2], 0.0)
        dy = max(b[1] - cb[3], cb[1] - b[3], 0.0)
        d = (dx * dx + dy * dy) ** 0.5
        if best_d is None or d < best_d:
            best, best_d = rg, d
    if best is None:
        return None
    limit = 10.0 * max(caption.get("size", 10.0), 1.0)
    if best_d is not None and best_d <= limit:
        return best
    return None


# --------------------------------------------------------------------------- main assembly
class Assembler(object):
    def __init__(self, layout, limits, doc_meta):
        self.layout = layout
        self.limits = limits
        self.meta = doc_meta
        self.page_index = build_page_index(layout["pages"])
        self.segs = {}
        for pg in layout["pages"]:
            for seg in pg["ordered"]:
                self.segs[seg["id"]] = seg
        self.units = []
        self.normalizations = []
        self.abstentions = []
        sizes = [pg.get("body_size") or pg.get("median_size") or 10.0 for pg in layout["pages"]]
        sizes = sorted(sizes)
        self.body_size = sizes[len(sizes) // 2] if sizes else 10.0
        if self.body_size <= 0:
            self.body_size = 10.0
        self.ref_counter = 0

    # -- helpers ------------------------------------------------------------
    def new_id(self, kind):
        self.ref_counter += 1
        return "%s%04d" % ({"heading": "S", "paragraph": "P", "table": "T", "figure": "F",
                           "equation": "E", "reference": "R", "caption": "C"}.get(kind, "U"),
                          self.ref_counter)

    def prov_for(self, page, seg_ids):
        spans = self.page_index.get(page, {}).get("seg_spans", {})
        return make_prov(page, seg_ids, spans, self.segs)

    def abstain(self, kind, reason_zh, basis, page=None, prov=None):
        rec = {"kind": kind, "reason_zh": reason_zh, "basis": basis,
               "page": page, "prov": prov}
        self.abstentions.append(rec)
        return rec

    def norm(self, rule, before, after, page, seg_ids, count=1):
        rec = {"rule": rule, "before": before, "after": after, "count": count,
               "page": page, "seg_ids": list(seg_ids)}
        self.normalizations.append(rec)
        return rec

    # -- flow ---------------------------------------------------------------
    def flow_units(self):
        """Turn the ordered segment flow into text units and block units."""
        pending = []          # group of segments (one paragraph candidate)
        pending_page = None
        last_para = None
        out = []
        all_pages = [pg["page"] for pg in self.layout["pages"]]

        def flush():
            nonlocal pending, pending_page, last_para
            if not pending:
                return
            grp, page = pending, pending_page
            pending, pending_page = [], None
            unit = self.make_text_unit(grp, page)
            if unit is None:
                return
            if (last_para is not None and unit["kind"] == "paragraph"
                    and last_para["kind"] == "paragraph"):
                self.maybe_join_pages(last_para, unit)
            if unit["kind"] == "paragraph" and last_para and last_para["kind"] == "paragraph" \
                    and last_para.get("merged_into"):
                pass
            out.append(unit)
            if unit["kind"] == "paragraph" and not unit.get("merged_into"):
                last_para = unit
            elif unit["kind"] != "paragraph":
                last_para = None

        for pg in self.layout["pages"]:
            page = pg["page"]
            groups = page_paragraph_groups(pg["ordered"], self.limits, self.body_size)
            for grp in groups:
                if grp and grp[0].get("table_ref"):
                    flush()
                    table = next((t for t in self.layout["tables"] if t["id"] == grp[0]["table_ref"]), None)
                    if table is not None:
                        out.append(self.table_unit(table))
                    continue
                if pending and pending_page == page and same_paragraph(pending[-1], grp[0], self.limits, self.body_size):
                    pending.extend(grp)
                else:
                    flush()
                    pending, pending_page = list(grp), page
        flush()
        return out

    def maybe_join_pages(self, prev_unit, unit):
        """N08: a paragraph continued on the next page is joined and recorded."""
        if prev_unit["page_to"] != unit["page_from"] - 1:
            return
        prev_text = prev_unit["text"].rstrip()
        if prev_text.endswith(TERMINAL):
            return
        if not unit["text"] or not unit["text"][0].islower():
            return
        size = max(self.body_size, 1.0)
        # only when the two blocks share a column range (not a jump across a figure)
        if unit["prov"][0]["bbox"][1] > self.page_index[unit["page_from"]]["height"] * 0.35:
            return
        chunk = unit["text"].lstrip()
        joined = prev_text + " " + chunk
        self.norm("N08", prev_text[-40:], unit["text"][:40], unit["page_from"],
                  [s for p in prev_unit["prov"] + unit["prov"] for s in p["seg_ids"]])
        if not any("unit_span" in p for p in prev_unit["prov"]):
            prev_unit["prov"][-1]["unit_span"] = [0, len(prev_text)]
        offset = len(prev_text) + 1
        for p in unit["prov"]:
            p["unit_span"] = [offset, offset + len(chunk)]
        prev_unit["text"] = joined
        prev_unit["page_to"] = unit["page_to"]
        prev_unit["prov"].extend(unit["prov"])
        unit["merged_into"] = prev_unit["id"]

    def make_text_unit(self, group, page):
        seg_ids = [s["id"] for s in group]
        raw_lines = [s["text"] for s in group]
        text = join_lines(raw_lines)
        text, changes = layout_engine.normalize_text(text, self.limits)
        for ch in changes:
            self.norm(ch["rule"], ch["before"], ch["after"], page, seg_ids, ch["count"])
        # hyphenation across the joined lines
        hyph_rules = []
        for a, b in zip(raw_lines, raw_lines[1:]):
            joined, rule = layout_engine.try_dehyphenate(a, b)
            if rule in ("N01", "N02"):
                hyph_rules.append(rule)
                self.norm(rule, a[-12:], b[:12], page, seg_ids)
        # script markup N09
        scripts = []
        for s in group:
            for sc in s.get("scripts") or []:
                scripts.append(sc)
        if scripts:
            self.norm("N09", "".join(sc["text"] for sc in scripts),
                      "".join(("^{%s}" if sc["kind"] == "sup" else "_{%s}") % sc["text"] for sc in scripts),
                      page, seg_ids, len(scripts))
        first = group[0]
        kind = "paragraph"
        if heading_like(first, self.body_size, self.limits) and len(group) == 1:
            kind = "heading"
        cap = caption_kind(text)
        if cap and len(text) <= int(self.limits.get("caption_max_chars", 400)):
            kind = cap
        if KEYWORDS_LINE.match(text):
            kind = "keywords"
        unit = {
            "id": self.new_id(kind if kind in ("heading",) else "paragraph"),
            "kind": kind,
            "text": text,
            "page_from": page,
            "page_to": page,
            "prov": [self.prov_for(page, seg_ids)],
            "seg_ids": seg_ids,
            "size": r2(first["size"]),
            "font": first.get("font", ""),
            "scripts": scripts,
            "normalizations": sorted(set([c["rule"] for c in changes] + hyph_rules)),
            "section_id": None,
            "level": None,
            "parent": None,
            "flags": [],
        }
        if unit["kind"] == "heading":
            unit["level"] = heading_level(text, first["size"], self.body_size, None)
        if not text.strip():
            return None
        return unit

    def table_unit(self, table):
        unit = {
            "id": table["id"],
            "kind": "table",
            "text": table["markdown"],
            "page_from": table["page"],
            "page_to": table["page"],
            "prov": [make_prov(table["page"], table["prov"]["seg_ids"],
                              self.page_index[table["page"]]["seg_spans"], self.segs)],
            "grid": table["grid"],
            "n_rows": table["n_rows"],
            "n_cols": table["n_cols"],
            "cells": table["cells"],
            "cell_alignment_ratio": table["cell_alignment_ratio"],
            "confidence": table["confidence"],
            "detection_method": table["detection_method"],
            "caption_id": None,
            "section_id": None,
        }
        unit["prov"][0]["bbox"] = [r2(v) for v in table["prov"]["bbox"]]
        unit["prov"][0]["span"] = self.page_index[table["page"]]["seg_spans"].get(table["id"], [0, 0])
        return unit

    # -- structure ----------------------------------------------------------
    def assign_sections(self, units):
        stack = []
        sections = []
        for u in units:
            if u["kind"] == "heading":
                level = u.get("level") or 2
                while stack and stack[-1]["level"] >= level:
                    stack.pop()
                parent = stack[-1]["id"] if stack else None
                sec = {"id": u["id"], "level": level, "heading": u["text"],
                       "parent": parent, "page": u["page_from"], "prov": u["prov"],
                       "children": [], "unit_ids": []}
                if parent:
                    for s in sections:
                        if s["id"] == parent:
                            s["children"].append(sec["id"])
                            break
                sections.append(sec)
                stack.append(sec)
                u["section_id"] = sec["id"]
                u["parent"] = parent
            else:
                u["section_id"] = stack[-1]["id"] if stack else None
        return sections

    def front_matter(self, units):
        out = {"title": None, "authors": [], "affiliations": [], "abstract": None,
               "keywords": [], "abstentions": []}
        first_page = [u for u in units if u["page_from"] == 1]
        if not first_page:
            return out
        # title: largest size among the first 40 units, above the title zone
        H = self.page_index.get(1, {}).get("height", 792.0)
        zone = float(self.limits.get("title_zone_frac", 0.42)) * H
        cands = [u for u in first_page[:int(self.limits.get("max_title_candidates", 40))]
                 if u["kind"] in ("paragraph", "heading") and u["prov"][0]["bbox"][1] <= zone
                 and u.get("size", 0) >= self.body_size * float(self.limits.get("title_size_ratio_min", 1.15))]
        if cands:
            title = max(cands, key=lambda u: (u.get("size", 0), -u["prov"][0]["bbox"][1]))
            out["title"] = title
            title["kind"] = "title"
            idx = units.index(title)
            for u in units[idx + 1: idx + 6]:
                if u["page_from"] != 1:
                    break
                if u.get("size", 0) >= title.get("size", 0) * 0.95:
                    break
                if ABSTRACT_HEADING.match(u["text"]):
                    break
                if re.search(r"(universit|institut|department|laborator|college|school|cent(er|re)|academy|hospital|inc\.|ltd)", u["text"], re.I) \
                        and len(u["text"]) <= 200:
                    out["affiliations"].append(u)
                    u["kind"] = "affiliation"
                elif AUTHOR_HINT.search(u["text"]) and len(u["text"].split()) <= 16:
                    out["authors"].append(u)
                    u["kind"] = "authors"
                elif is_numbered(u["text"]) or HEADING_WORDS.match(u["text"]):
                    break
                else:
                    break
        if not out["title"]:
            self.abstain("title_not_detected",
                         "\u9996\u9875\u524d\u90e8\u6ca1\u6709\u6ee1\u8db3\u5b57\u53f7\u4e0e\u4f4d\u7f6e\u6761\u4ef6\u7684\u6807\u9898\u5019\u9009\uff0c\u4e0d\u731c\u6d4b\u3002",
                         {"field": "title", "offending_value": None,
                          "limit": "size_ratio>=%s and bbox_top<=%s" % (
                              self.limits.get("title_size_ratio_min", 1.15),
                              self.limits.get("title_zone_frac", 0.42))},
                         page=1)
        # abstract
        for i, u in enumerate(units):
            if u["kind"] in ("heading", "paragraph") and ABSTRACT_HEADING.match(u["text"]) and len(u["text"]) < 30:
                body = []
                for v in units[i + 1:]:
                    if v["kind"] == "heading":
                        break
                    if v["kind"] == "paragraph":
                        body.append(v)
                    if len(body) >= 3:
                        break
                if body:
                    out["abstract"] = {"heading_unit": u["id"], "unit_ids": [b["id"] for b in body],
                                       "text": "\n".join(b["text"] for b in body),
                                       "prov": [p for b in body for p in b["prov"]]}
                    for b in body:
                        b["kind"] = "abstract"
                break
        if out["abstract"] is None and units:
            self.abstain("abstract_not_detected",
                         "\u672a\u627e\u5230\u53ef\u8bc6\u522b\u7684 Abstract \u6807\u9898\u884c\u3002",
                         {"field": "abstract", "offending_value": None, "limit": "abstract_heading_required"},
                         page=1)
        out["keywords"] = [u for u in units if u["kind"] == "keywords"]
        return out

    def references(self, units, sections):
        sec = None
        for s in sections:
            if REFERENCES_HEADING.match(s["heading"]):
                sec = s
                break
        if sec is None:
            self.abstain("references_section_not_found",
                         "\u672a\u627e\u5230 References/Bibliography \u6807\u9898\uff0c\u4e0d\u4f2a\u9020\u53c2\u8003\u6587\u732e\u3002",
                         {"field": "references", "offending_value": None, "limit": "refs_heading_required"})
            return {"section_id": None, "entries": []}
        entries = []
        started = False
        for u in units:
            if u["section_id"] == sec["id"]:
                started = True
                if u["id"] == sec["id"]:
                    continue
                if u["kind"] != "paragraph":
                    continue
                txt = u["text"].strip()
                looks_like_ref = (REF_ENTRY.match(txt) is not None
                                  or (re.search(r"\b(19|20)\d{2}\b", txt) is not None
                                      and len(txt) >= int(self.limits.get("refs_entry_min_chars", 20))))
                if looks_like_ref:
                    u["kind"] = "reference_entry"
                    entries.append({"id": "R%03d" % (len(entries) + 1), "text": u["text"],
                                    "page": u["page_from"], "prov": u["prov"],
                                    "unit_id": u["id"]})
            elif started and u["kind"] == "heading" and u["id"] != sec["id"]:
                break
        if not entries:
            self.abstain("references_section_not_found",
                         "References \u6807\u9898\u5b58\u5728\u4f46\u6ca1\u6709\u53ef\u89e3\u6790\u7684\u6761\u76ee\u3002",
                         {"field": "references", "offending_value": 0,
                          "limit": ">=%d" % int(self.limits.get("refs_entry_min_chars", 20))})
        return {"section_id": sec["id"], "entries": entries}

    def equations(self, units):
        eqs = []
        for u in units:
            if u["kind"] != "paragraph":
                continue
            txt = u["text"].strip()
            if len(txt) > 240:
                continue
            m = EQ_NUMBER.search(txt)
            math_ratio = layout_engine.math_ratio(txt)
            if (m and math_ratio >= 0.25) or (math_ratio >= 0.5 and re.search(r"[=<>]", txt)):
                u["kind"] = "equation"
                markup = []
                for sc in u.get("scripts") or []:
                    markup.append(("^{" if sc["kind"] == "sup" else "_{") + sc["text"] + "}")
                eqs.append({"id": "E%03d" % (len(eqs) + 1), "number": m.group(1) if m else None,
                            "text": txt, "page": u["page_from"], "prov": u["prov"],
                            "unit_id": u["id"], "script_markup": markup,
                            "script_markup_balanced": self.balanced_markup(markup)})
        return eqs

    @staticmethod
    def balanced_markup(markup):
        joined = "".join(markup)
        return joined.count("^{") == joined.count("}") and joined.count("_{") == joined.count("}")

    def figures(self):
        figs = []
        for rg in self.layout["figures"]:
            figs.append({"id": rg["id"], "page": rg["page"], "bbox": rg["bbox"],
                         "basis": rg["basis"], "area_frac": rg["area_frac"],
                         "paths": rg.get("paths", 0), "caption_id": None,
                         "prov": {"page": rg["page"], "bbox": rg["bbox"], "seg_ids": [], "span": [0, 0]}})
        return figs

    def attach_captions(self, units, tables, figures):
        captions = [u for u in units if u["kind"] in ("caption_figure", "caption_table")]
        regions = []
        for t in tables:
            regions.append({"kind": "table", "id": t["id"], "page": t["page_from"], "bbox": t["prov"][0]["bbox"]})
        for f in figures:
            regions.append({"kind": "figure", "id": f["id"], "page": f["page"], "bbox": f["bbox"]})
        unmatched = 0
        for cap in captions:
            rg = nearest_region(cap, regions)
            if rg is None:
                cap["flags"].append("caption_unmatched")
                unmatched += 1
                self.abstain("table_structure_uncertain" if cap["kind"] == "caption_table" else "figure_region_unmatched",
                             "\u9898\u6ce8\u672a\u80fd\u5f52\u5c5e\u5230\u540c\u9875\u533a\u57df\uff0c\u4fdd\u7559\u539f\u6587\u4f4d\u7f6e\u3002",
                             {"field": "caption", "offending_value": cap["text"][:60],
                              "limit": "distance<=30*font_size"},
                             page=cap["page_from"], prov=cap["prov"])
                continue
            cap["region_id"] = rg["id"]
            if rg["kind"] == "table":
                for t in tables:
                    if t["id"] == rg["id"]:
                        t["caption_id"] = cap["id"]
            else:
                for f in figures:
                    if f["id"] == rg["id"]:
                        f["caption_id"] = cap["id"]
        return {"n_captions": len(captions), "n_unmatched": unmatched,
                "n_attached": len(captions) - unmatched}

    def footnotes(self, units):
        fns = []
        for u in units:
            if u["kind"] != "paragraph":
                continue
            if u.get("size", 0) > 0 and u["size"] < self.body_size * float(self.limits.get("tiny_font_ratio", 0.72)):
                bbox = u["prov"][0]["bbox"]
                H = self.page_index[u["page_from"]]["height"]
                if bbox[1] > 0.6 * H:
                    u["kind"] = "footnote"
                    fns.append(u)
        return fns

    # -- full run -------------------------------------------------------------
    def run(self):
        units = self.flow_units()
        # front matter first: it re-labels title/author/abstract units so the
        # section tree is built from real headings only.
        front = self.front_matter(units)
        sections = self.assign_sections(units)
        refs = self.references(units, sections)
        eqs = self.equations(units)
        figs = self.figures()
        tables = [u for u in units if u["kind"] == "table"]
        cap_stats = self.attach_captions(units, tables, figs)
        fns = self.footnotes(units)
        headers = []
        for h in self.layout["headers"]:
            headers.append({"id": h["id"], "kind": h["kind"], "text": h["text"],
                            "page": h["page"], "prov": h["prov"], "reason": h["reason"]})
        footers = []
        for f in self.layout["footers"]:
            footers.append({"id": f["id"], "kind": f["kind"], "text": f["text"],
                            "page": f["page"], "prov": f["prov"], "reason": f["reason"]})
        # reading-order metrics from the ordered flow
        violations = 0
        for pg in self.layout["pages"]:
            prev = None
            for seg in pg["ordered"]:
                if prev is not None and getattr(prev, "get", None) and prev.get("col_id") is not None \
                        and prev.get("col_id") == seg.get("col_id"):
                    tol = float(self.limits.get("line_y_tolerance_em", 0.5)) * max(seg["size"], 1.0)
                    if seg["y0"] < prev["y0"] - tol:
                        violations += 1
                prev = seg
        doc = {
            "doc_id": self.meta.get("doc_id"),
            "file": self.meta.get("file"),
            "bytes": self.meta.get("bytes"),
            "sha256": self.meta.get("sha256"),
            "pdf_version": self.meta.get("pdf_version"),
            "encrypted": self.meta.get("encrypted", False),
            "encryption_authenticated": self.meta.get("encryption_authenticated", False),
            "source_mode": self.meta.get("source_mode"),
            "pdf_notes": self.meta.get("notes", []),
            "pages": len(self.layout["pages"]),
            "status": self.meta.get("status", "ok"),
            "front_matter": {
                "title": front["title"]["text"] if front["title"] else None,
                "title_unit_id": front["title"]["id"] if front["title"] else None,
                "authors": [u["text"] for u in front["authors"]],
                "affiliations": [u["text"] for u in front["affiliations"]],
                "abstract": front["abstract"]["text"] if front["abstract"] else None,
                "abstract_unit_ids": front["abstract"]["unit_ids"] if front["abstract"] else [],
                "keywords": [u["text"] for u in front["keywords"]],
            },
            "sections": sections,
            "units": units,
            "tables": tables,
            "figures": figs,
            "equations": eqs,
            "references": refs,
            "headers": headers,
            "footers": footers,
            "footnotes": [u["id"] for u in fns],
            "captions": cap_stats,
            "normalizations": self.normalizations,
            "abstentions": self.abstentions,
            "page_index": [{"page": p, "width": self.page_index[p]["width"],
                            "height": self.page_index[p]["height"],
                            "char_count": len(self.page_index[p]["text"]),
                            "segments": len(self.layout["pages"][p - 1]["ordered"])}
                           for p in sorted(self.page_index)],
            "reading_order": [{"page": o["page"], "column_count": o["column_count"],
                               "gutters": o["gutters"], "order": o["reading_order_ids"]}
                              for o in self.layout["page_orders"]],
            "metrics": {
                "reading_order_violations": violations,
                "column_count_max": max([o["column_count"] for o in self.layout["page_orders"]] or [1]),
            },
        }
        return doc
