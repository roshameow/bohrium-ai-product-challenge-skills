#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""layout_engine.py -- deterministic layout analysis for scientific PDF text layers.

Pipeline (all rules published in resources/layout-rules.md, constants in
resources/pdf-policy.json):

  glyphs -> lines -> segments (cells)          [line clustering + gap splitting]
  margin zones -> headers / footers / page numbers
  tabular rows -> tables (geometric, x-alignment)
  image / vector paths -> figure regions
  recursive XY profiling -> column gutters -> reading order
  reading order -> paragraphs (indent / gap / punctuation rules) -> hyphenation

Every unit produced here carries `prov` = {page, bbox, seg_ids} so any later claim
can be traced back to a page and a rectangle. Nothing is guessed: when a rule does
not apply the structure is simply absent (and the caller records an abstention).
"""
from __future__ import annotations

import math
import re

try:
    from . import pdftext
except ImportError:  # direct script import
    import pdftext

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "st", "\ufb06": "st",
}
MATH_CHARS = set("=+-<>\u00d7\u00f7\u00b1\u2212\u2211\u222b\u221a\u221e\u2264\u2265\u2260\u2248\u2202\u2207"
                 "\u03b1\u03b2\u03b3\u03b4\u03b5\u03b6\u03b7\u03b8\u03b9\u03ba\u03bb\u03bc\u03bd\u03be\u03bf"
                 "\u03c0\u03c1\u03c3\u03c4\u03c5\u03c6\u03c7\u03c8\u03c9\u0391\u0392\u0393\u0394\u0395\u0396"
                 "\u0397\u0398\u0399\u039a\u039b\u039c\u039d\u039e\u039f\u03a0\u03a1\u03a3\u03a4\u03a5\u03a6"
                 "\u03a7\u03a8\u03a9\u2192\u2190\u2194\u2208\u2282\u2283\u2229\u222a\u22c5\u00b0^_[]{}/|~")
TERMINAL_PUNCT = ".!?:\u3002\uff1f\uff01\uff1a;\uff1b"


# --------------------------------------------------------------------------- small helpers
def median(values):
    vals = sorted(values)
    if not vals:
        return 0.0
    k = len(vals)
    if k % 2:
        return float(vals[k // 2])
    return (vals[k // 2 - 1] + vals[k // 2]) / 2.0


def mode_rounded(values, step=0.5):
    best, best_n = 0.0, -1
    counts = {}
    for v in values:
        key = round(round(v / step) * step, 2)
        counts[key] = counts.get(key, 0) + 1
    for key in sorted(counts):
        if counts[key] > best_n:
            best, best_n = key, counts[key]
    return best


def union_len(intervals):
    """Total length of the union of [a,b] intervals."""
    if not intervals:
        return 0.0
    ivs = sorted(intervals)
    total = 0.0
    cur_a, cur_b = ivs[0]
    for a, b in ivs[1:]:
        if a <= cur_b:
            cur_b = max(cur_b, b)
        else:
            total += cur_b - cur_a
            cur_a, cur_b = a, b
    total += cur_b - cur_a
    return total


def merge_intervals(intervals, gap=0.0):
    if not intervals:
        return []
    ivs = sorted(intervals)
    out = [list(ivs[0])]
    for a, b in ivs[1:]:
        if a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def r2(v):
    return round(float(v), 2)


def bbox_union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return [0.0, 0.0, 0.0, 0.0]
    return [r2(min(b[0] for b in boxes)), r2(min(b[1] for b in boxes)),
            r2(max(b[2] for b in boxes)), r2(max(b[3] for b in boxes))]


def x_overlap(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0]))


# --------------------------------------------------------------------------- glyph -> lines -> segments
def build_lines(page, limits):
    """Cluster glyphs into lines by baseline. Returns list of line dicts."""
    glyphs = [g for g in page["glyphs"] if g.t and g.t.strip() != ""]
    if not glyphs:
        return []
    glyphs.sort(key=lambda g: (g.base, g.x0))
    lines = []
    cur = None
    for g in glyphs:
        tol = float(limits.get("line_y_tolerance_em", 0.5)) * max(g.size, 1.0)
        if cur is not None:
            tol_cur = float(limits.get("line_y_tolerance_em", 0.5)) * max(cur["size_max"], g.size, 1.0)
            if abs(g.base - cur["base_ref"]) <= max(tol, tol_cur):
                cur["glyphs"].append(g)
                cur["size_max"] = max(cur["size_max"], g.size)
                continue
        cur = {"page": page["page"], "base_ref": g.base, "size_max": g.size, "glyphs": [g]}
        lines.append(cur)
    out = []
    for ln in lines:
        gl = ln["glyphs"]
        sizes = [g.size for g in gl]
        dom = mode_rounded(sizes, 0.5)
        if dom <= 0:
            dom = median(sizes)
        ln["size"] = float(dom)
        ln["size_median"] = float(median(sizes))
        ln["base"] = float(median([g.base for g in gl]))
        ln["x0"] = min(g.x0 for g in gl)
        ln["x1"] = max(g.x1 for g in gl)
        ln["y0"] = min(g.y0 for g in gl)
        ln["y1"] = max(g.y1 for g in gl)
        ln["font"] = _dominant_font(gl)
        out.append(ln)
    return out


def _dominant_font(glyphs):
    counts = {}
    for g in glyphs:
        counts[g.font] = counts.get(g.font, 0) + 1
    best, best_n = "", -1
    for name in sorted(counts):
        if counts[name] > best_n:
            best, best_n = name, counts[name]
    return best


def _script_info(glyph, line):
    """Return 'sup' / 'sub' / None for a glyph relative to its line's dominant baseline."""
    dom_size = line["size"]
    if dom_size <= 0 or glyph.size <= 0:
        return None
    ratio = glyph.size / dom_size
    if ratio > 0.85:
        return None
    off = line["base"] - glyph.base  # positive => glyph baseline is higher on the page
    em = dom_size
    if abs(off) < 0.05 * em or abs(off) > 0.75 * em:
        return None
    return "sup" if off > 0 else "sub"


def line_segments(line, limits, page_no, seg_start):
    """Split one line into segments (cells) at gaps >= cell_gap_em; build text."""
    gl = sorted(line["glyphs"], key=lambda g: g.x0)
    size_ref = max(line["size"], 1.0)
    cell_gap = float(limits.get("cell_gap_em", 1.2)) * size_ref
    space_gap = float(limits.get("space_gap_em", 0.22)) * size_ref
    groups = []
    cur = [gl[0]]
    for g in gl[1:]:
        gap = g.x0 - cur[-1].x1
        if gap >= cell_gap:
            groups.append(cur)
            cur = [g]
        else:
            cur.append(g)
    groups.append(cur)
    segs = []
    for grp in groups:
        parts = []
        scripts = []
        run_kind = None
        run_buf = []
        raw_parts = []
        prev = None
        for g in grp:
            kind = _script_info(g, line)
            txt = g.t
            if kind != run_kind:
                if run_kind is not None:
                    scripts.append({"kind": run_kind, "text": "".join(run_buf)})
                run_buf = []
                run_kind = kind
            raw_parts.append(txt)
            if prev is not None and txt.strip() != "" and parts and parts[-1] not in (" ", "\u00a0"):
                gap = g.x0 - prev.x1
                if gap >= space_gap:
                    parts.append(" ")
                    if run_kind is not None and run_buf:
                        run_buf.append(" ")
            parts.append(txt)
            if kind is not None:
                run_buf.append(txt)
            prev = g
        if run_kind is not None and run_buf:
            scripts.append({"kind": run_kind, "text": "".join(run_buf)})
        text = "".join(parts).strip()
        raw = "".join(raw_parts)
        if not text:
            continue
        seg = {
            "id": "s%05d" % (seg_start + len(segs)),
            "page": page_no,
            "text": text,
            "raw_text": raw,
            "x0": r2(min(g.x0 for g in grp)), "y0": r2(min(g.y0 for g in grp)),
            "x1": r2(max(g.x1 for g in grp)), "y1": r2(max(g.y1 for g in grp)),
            "base": r2(median([g.base for g in grp])),
            "size": r2(line["size"]), "font": line["font"],
            "scripts": scripts,
            "n_glyphs": len(grp),
            "cell": False,
        }
        seg["math_ratio"] = math_ratio(seg["text"])
        segs.append(seg)
    return segs


def math_ratio(text):
    s = text.strip()
    if not s:
        return 0.0
    hits = sum(1 for ch in s if ch in MATH_CHARS or ch.isdigit())
    return round(hits / float(len(s)), 4)


# --------------------------------------------------------------------------- margin zones
PAGE_NUMBER_PATTERNS = [
    r"^\s*[-\u2013\u2014]?\s*\d{1,4}\s*[-\u2013\u2014]?\s*$",
    r"^\s*\u7b2c\s*\d+\s*\u9875\s*$",
    r"^\s*\d{1,4}\s*/\s*\d{1,4}\s*$",
    r"^\s*[Pp](age)?\.?\s*\d{1,4}(\s*(of|/)\s*\d{1,4})?\s*$",
    r"^\s*[ivxlcdm]{1,7}\s*$",
    r"^\s*[IVXLCDM]{1,7}\s*$",
]
_PN_RE = [re.compile(p) for p in PAGE_NUMBER_PATTERNS]


def normalize_for_repeat(text):
    t = re.sub(r"\d+", "#", text)
    return re.sub(r"\s+", " ", t).strip().lower()


def is_page_number(text):
    t = text.strip()
    if len(t) > 24:
        return False
    return any(rx.match(t) for rx in _PN_RE)


def classify_margins(pages_layout, limits):
    """Split segments into body / header / footer. Returns (body_pages, headers, footers)."""
    n_pages = len(pages_layout)
    hz = float(limits.get("header_zone_frac", 0.085))
    fz = float(limits.get("footer_zone_frac", 0.085))
    repeat_min = max(int(limits.get("margin_repeat_min_pages", 2)),
                     int(math.ceil(float(limits.get("margin_repeat_min_frac", 0.5)) * n_pages)))
    # first pass: collect zone candidates and count repeats
    zone_hits = {}
    for pg in pages_layout:
        H = pg["height"] or 1.0
        for seg in pg["segments"]:
            if seg["y1"] <= hz * H:
                key = ("header", normalize_for_repeat(seg["text"]))
            elif seg["y0"] >= (1.0 - fz) * H:
                key = ("footer", normalize_for_repeat(seg["text"]))
            else:
                continue
            zone_hits.setdefault(key, set()).add(pg["page"])
    headers, footers = [], []
    body_pages = {}
    single_page = n_pages < 2
    for pg in pages_layout:
        H = pg["height"] or 1.0
        body = []
        for seg in pg["segments"]:
            kind = None
            if seg["y1"] <= hz * H:
                kind = "header"
            elif seg["y0"] >= (1.0 - fz) * H:
                kind = "footer"
            if kind is not None:
                key = (kind, normalize_for_repeat(seg["text"]))
                pages_seen = zone_hits.get(key, set())
                repeated = len(pages_seen) >= repeat_min and n_pages >= 2
                page_no = is_page_number(seg["text"])
                if repeated or page_no:
                    rec = {
                        "id": ("H%02d" % (len(headers) + 1)) if kind == "header" else ("FT%02d" % (len(footers) + 1)),
                        "kind": kind if not page_no else ("page_number_" + kind),
                        "page": pg["page"], "text": seg["text"],
                        "prov": {"page": pg["page"], "bbox": [seg["x0"], seg["y0"], seg["x1"], seg["y1"]],
                                 "seg_ids": [seg["id"]]},
                        "basis": {"field": "margin_zone", "offending_value": seg["y0"],
                                  "limit": "zone_frac=%s" % (hz if kind == "header" else fz)},
                        "reason": "repeated across %d pages" % len(pages_seen) if repeated else "page-number pattern",
                    }
                    (headers if kind == "header" else footers).append(rec)
                    seg["margin"] = kind
                    continue
            body.append(seg)
        body_pages[pg["page"]] = body
    return body_pages, headers, footers


# --------------------------------------------------------------------------- tables
def find_tables(segments, page_no, limits, table_start=0):
    """Geometric table detection: consecutive multi-cell rows sharing an x skeleton."""
    if not segments:
        return [], set()
    min_rows = int(limits.get("table_min_rows", 3))
    min_cols = int(limits.get("table_min_cols", 2))
    cell_gap_em = float(limits.get("cell_gap_em", 1.2))
    x_tol_em = float(limits.get("table_col_x_tolerance_em", 1.0))
    max_row_gap_em = float(limits.get("table_row_gap_max_em", 2.5))
    cell_max_chars = int(limits.get("table_cell_max_chars", 60))
    cell_median_chars = int(limits.get("table_cell_median_chars", 40))
    # group into rows by baseline
    order = sorted(segments, key=lambda s: (s["base"], s["x0"]))
    rows = []
    for seg in order:
        tol = float(limits.get("line_y_tolerance_em", 0.5)) * max(seg["size"], 1.0)
        if rows and abs(seg["base"] - rows[-1]["base"]) <= tol:
            rows[-1]["cells"].append(seg)
            rows[-1]["base"] = median([c["base"] for c in rows[-1]["cells"]])
        else:
            rows.append({"base": seg["base"], "cells": [seg]})
    for row in rows:
        row["cells"].sort(key=lambda c: c["x0"])
        gaps = [row["cells"][i + 1]["x0"] - row["cells"][i]["x1"] for i in range(len(row["cells"]) - 1)]
        row["multi"] = len(row["cells"]) >= 2 and any(
            g >= cell_gap_em * max(c["size"] for c in row["cells"]) for g in gaps)
    tables = []
    used = set()
    i = 0
    while i < len(rows):
        if not rows[i]["multi"]:
            i += 1
            continue
        group = [rows[i]]
        j = i + 1
        while j < len(rows) and rows[j]["multi"]:
            size = max(rows[j]["cells"][0]["size"], 1.0)
            vgap = rows[j]["base"] - group[-1]["base"]
            if vgap > max_row_gap_em * size:
                break
            if _skeleton_compatible(group[-1], rows[j], x_tol_em):
                group.append(rows[j])
                j += 1
            else:
                break
        # A run of multi-cell rows is also what two-column prose looks like once the
        # gutter is mistaken for a cell gap.  Prose rows are long and few-celled, so a
        # candidate is kept only when it is wide enough OR its cells are short.
        texts = [c["text"] for row in group for c in row["cells"]]
        med_len = median([len(t) for t in texts]) if texts else 0
        max_len = max([len(t) for t in texts]) if texts else 0
        if len(group) >= min_rows:
            table = _build_table(group, page_no, limits, table_start + len(tables))
            prose_like = (table["n_cols"] < 3
                          and (med_len > cell_median_chars or max_len > cell_max_chars))
            if table["n_cols"] >= min_cols and not prose_like:
                tables.append(table)
                for row in group:
                    for c in row["cells"]:
                        used.add(c["id"])
        i = max(j, i + 1)
    return tables, used


def _skeleton_compatible(row_a, row_b, x_tol_em):
    """Do two rows share the same column skeleton (>=60% of cells anchored)?"""
    a = row_a["cells"]
    b = row_b["cells"]
    if not a or not b:
        return False
    size = max(max(c["size"] for c in a), max(c["size"] for c in b), 1.0)
    tol = x_tol_em * size
    hits = 0
    for cb in b:
        for ca in a:
            ov = max(0.0, min(ca["x1"], cb["x1"]) - max(ca["x0"], cb["x0"]))
            if ov > 0.3 * min(ca["x1"] - ca["x0"] or 1, cb["x1"] - cb["x0"] or 1):
                hits += 1
                break
            if abs((ca["x0"] + ca["x1"]) / 2 - (cb["x0"] + cb["x1"]) / 2) <= tol:
                hits += 1
                break
    return hits >= max(1, int(math.ceil(0.6 * len(b))))


def _build_table(rows, page_no, limits, index):
    # Column bands come from the finest row skeleton (most cells, least overlap).
    # Unioning every cell interval lets a merged/colspan header bridge adjacent
    # columns and collapse them into a single band.
    max_cells = max(len(row["cells"]) for row in rows)
    ref_rows = [row for row in rows if len(row["cells"]) == max_cells]

    def _overlap(row):
        cells = row["cells"]
        total = 0.0
        for i in range(len(cells)):
            for j in range(i + 1, len(cells)):
                total += max(0.0, min(cells[i]["x1"], cells[j]["x1"])
                             - max(cells[i]["x0"], cells[j]["x0"]))
        return total

    # Use the ordered cells of complete rows to recover the full extent of
    # each column. A single narrow first row can otherwise drop right-aligned
    # cells or leave no intersection with later left-aligned values.
    skeleton = [sorted(row['cells'],key=lambda c:c['x0']) for row in ref_rows if not _overlap(row)]
    if not skeleton:skeleton=[sorted(min(ref_rows,key=_overlap)['cells'],key=lambda c:c['x0'])]
    bands = [(min(c['x0'] for c in col),max(c['x1'] for c in col)) for col in zip(*skeleton)]
    if any(l[1]>=r[0] for l,r in zip(bands,bands[1:])):
        bands = [(c['x0'],c['x1']) for c in skeleton[0]]
    # merge bands that are separated by a tiny gap (< 0.4 em) to avoid col split noise
    size = max((c["size"] for row in rows for c in row["cells"]), default=10.0)
    tol = float(limits.get("table_col_x_tolerance_em", 1.0)) * size
    merged = []
    for a, b in bands:
        if merged and a - merged[-1][1] <= 0.35 * size:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    bands = merged
    n_cols = len(bands)
    grid = []
    aligned = 0
    total = 0
    all_cells = []
    for row in rows:
        cells = row["cells"]
        out = [""] * n_cols
        spans = {}
        for c in cells:
            total += 1
            best_idx, best_ov = -1, 0.0
            for k, (a, b) in enumerate(bands):
                ov = max(0.0, min(c["x1"], b) - max(c["x0"], a))
                if ov > best_ov:
                    best_idx, best_ov = k, ov
            width = max(c["x1"] - c["x0"], 1e-6)
            if best_idx < 0:
                continue
            if best_ov / width >= 0.5:
                aligned += 1
            covered = [k for k, (a, b) in enumerate(bands)
                       if max(0.0, min(c["x1"], b) - max(c["x0"], a)) > 0.25 * min(width,b-a)]
            if len(covered) > 1:
                best_idx = min(covered)
                spans[best_idx] = len(covered)
            if out[best_idx]:
                out[best_idx] += " " + c["text"]
            else:
                out[best_idx] = c["text"]
            all_cells.append({"row": len(grid), "col": best_idx, "colspan": len(covered) if len(covered) > 1 else 1,
                              "text": c["text"], "bbox": [c["x0"], c["y0"], c["x1"], c["y1"]]})
        grid.append(out)
    n_rows = len(grid)
    align_ratio = round(aligned / float(total), 4) if total else 0.0
    # markdown
    def esc(s):
        return str(s).replace("|", "\\|").strip()
    lines = []
    if grid:
        lines.append("| " + " | ".join(esc(c) for c in grid[0]) + " |")
        lines.append("|" + "|".join(["---"] * n_cols) + "|")
        for r in grid[1:]:
            lines.append("| " + " | ".join(esc(c) for c in r) + " |")
    bbox = [r2(min(c["x0"] for row in rows for c in row["cells"])),
            r2(min(c["y0"] for row in rows for c in row["cells"])),
            r2(max(c["x1"] for row in rows for c in row["cells"])),
            r2(max(c["y1"] for row in rows for c in row["cells"]))]
    seg_ids = [c["id"] for row in rows for c in row["cells"]]
    return {
        "id": "T%d" % (index + 1),
        "page": page_no,
        "n_rows": n_rows,
        "n_cols": n_cols,
        "grid": grid,
        "markdown": "\n".join(lines),
        "cells": all_cells,
        "cell_alignment_ratio": align_ratio,
        "confidence": "high" if align_ratio >= float(limits.get("table_cell_alignment_min", 0.8)) else "low",
        "detection_method": "x_alignment",
        "prov": {"page": page_no, "bbox": bbox, "seg_ids": seg_ids},
        "x0": bbox[0], "y0": bbox[1], "x1": bbox[2], "y1": bbox[3],
        "base": rows[0]["base"], "size": r2(size),
        "columns": [[r2(a), r2(b)] for a, b in bands],
        "caption": None,
    }


# --------------------------------------------------------------------------- figure regions
def find_figure_regions(page, limits):
    """Image XObject placements + big vector path clusters -> figure regions."""
    W = page["width"] or 1.0
    H = page["height"] or 1.0
    page_area = W * H
    min_area_img = float(limits.get("figure_region_min_area_frac", 0.005)) * page_area
    min_area_vec = float(limits.get("vector_region_min_area_frac", 0.02)) * page_area
    regions = []
    for im in page.get("images") or []:
        bb = im.get("bbox")
        if not bb:
            continue
        area = max(0.0, bb[2] - bb[0]) * max(0.0, bb[3] - bb[1])
        if area < min_area_img:
            continue
        regions.append({"id": "FR%d" % (len(regions) + 1), "page": page["page"], "bbox": [r2(v) for v in bb],
                        "basis": "image_xobject", "px": im.get("px", [0, 0]), "area_frac": r2(area / page_area),
                        "paths": 0})
    # vector clusters
    paths = [p for p in page.get("paths") or []
             if (p[2] - p[0]) * (p[3] - p[1]) > 0 or (p[2] - p[0]) + (p[3] - p[1]) > 0]
    clusters = []
    for p in sorted(paths, key=lambda b: (b[1], b[0])):
        placed = False
        for cl in clusters:
            if not (p[2] < cl[0] - 2 or p[0] > cl[2] + 2 or p[3] < cl[1] - 2 or p[1] > cl[3] + 2):
                cl[0] = min(cl[0], p[0]); cl[1] = min(cl[1], p[1])
                cl[2] = max(cl[2], p[2]); cl[3] = max(cl[3], p[3])
                cl[4] += 1
                placed = True
                break
        if not placed:
            clusters.append([p[0], p[1], p[2], p[3], 1])
    for cl in clusters:
        area = (cl[2] - cl[0]) * (cl[3] - cl[1])
        if area < min_area_vec:
            continue
        if cl[4] < 3:
            continue
        # skip clusters that duplicate an image region (rounded box around an image)
        dup = False
        for rg in regions:
            b = rg["bbox"]
            ov = x_overlap([cl[0], 0, cl[2], 0], b) * max(0.0, min(cl[3], b[3]) - max(cl[1], b[1]))
            if ov > 0.6 * area:
                dup = True
                rg["basis"] = "image_xobject+vector_path"
                break
        if dup:
            continue
        regions.append({"id": "FR%d" % (len(regions) + 1), "page": page["page"],
                        "bbox": [r2(cl[0]), r2(cl[1]), r2(cl[2]), r2(cl[3])],
                        "basis": "vector_path", "px": [0, 0], "area_frac": r2(area / page_area),
                        "paths": cl[4]})
    return regions


# --------------------------------------------------------------------------- reading order
class LayoutOrder(object):
    """Recursive XY profiling with spanning-element band splitting."""

    def __init__(self, limits):
        self.limits = limits
        self.max_depth = int(limits.get("reading_order_max_region_depth", 6))
        self.step = float(limits.get("x_profile_step_pt", 1.0))
        self.gutter_min_w_frac = float(limits.get("gutter_min_width_frac", 0.025))
        self.gutter_max_cover = float(limits.get("gutter_max_coverage_frac", 0.12))
        self.gutter_max_block_frac = float(limits.get("gutter_max_blocking_seg_frac", 0.25))
        self.gutter_relaxed_cover = float(limits.get("gutter_relaxed_coverage_frac", 0.45))
        self.gutter_margin = float(limits.get("gutter_search_margin_frac", 0.12))
        self.hcut_gap_em = float(limits.get("hcut_min_gap_em", 0.85))
        self.violations = 0

    # -- public ---------------------------------------------------------------
    def order(self, segments):
        if not segments:
            return [], {"column_count": 1, "gutters": [], "regions": 0}
        ordered, meta = self._order(list(segments), 0)
        return ordered, meta

    # -- internals ------------------------------------------------------------
    def _order(self, segs, depth):
        meta = {"column_count": 1, "gutters": [], "regions": 0}
        if len(segs) <= 1 or depth >= self.max_depth:
            return sorted(segs, key=lambda s: (s["y0"], s["x0"])), meta
        gutters = self._gutters(segs)
        if gutters:
            spanning = [s for s in segs if self._crosses(s, gutters)]
            if spanning:
                out = []
                bands = self._split_by_spanning(segs, spanning, gutters)
                for kind, group, gut in bands:
                    if kind == "span":
                        out.extend(sorted(group, key=lambda s: (s["y0"], s["x0"])))
                    else:
                        sub, submeta = self._order_columns(group, gut, depth + 1)
                        out.extend(sub)
                        meta["column_count"] = max(meta["column_count"], submeta["column_count"])
                        meta["regions"] += submeta["regions"] + 1
                meta["gutters"].extend([[r2(g[0]), r2(g[1])] for g in gutters])
                return out, meta
            out, submeta = self._order_columns(segs, gutters, depth + 1)
            submeta["gutters"] = [[r2(g[0]), r2(g[1])] for g in gutters] + submeta["gutters"]
            submeta["column_count"] = max(submeta["column_count"], len(gutters) + 1)
            return out, submeta
        bands = self._horizontal_bands(segs)
        if len(bands) > 1:
            out = []
            for band in bands:
                sub, submeta = self._order(band, depth + 1)
                out.extend(sub)
                meta["column_count"] = max(meta["column_count"], submeta["column_count"])
                meta["gutters"].extend(submeta["gutters"])
            return out, meta
        return sorted(segs, key=lambda s: (s["y0"], s["x0"])), meta

    def _order_columns(self, segs, gutters, depth):
        xs = sorted([s["x0"] for s in segs] + [s["x1"] for s in segs])
        x_lo, x_hi = min(s["x0"] for s in segs), max(s["x1"] for s in segs)
        bounds = [x_lo]
        for g in sorted(gutters):
            bounds.extend([g[0], g[1]])
        bounds.append(x_hi)
        cols = [(bounds[i], bounds[i + 1]) for i in range(0, len(bounds), 2)]
        buckets = [[] for _ in cols]
        for s in segs:
            best, best_ov = 0, -1.0
            for k, (a, b) in enumerate(cols):
                ov = max(0.0, min(s["x1"], b) - max(s["x0"], a))
                if ov > best_ov:
                    best, best_ov = k, ov
            buckets[best].append(s)
        out = []
        meta = {"column_count": len(cols), "gutters": [], "regions": 1}
        for k, bucket in enumerate(buckets):
            for s in bucket:
                s["col_id"] = k
            sub, submeta = self._order(bucket, depth + 1)
            out.extend(sub)
            meta["column_count"] = max(meta["column_count"], submeta["column_count"])
            meta["gutters"].extend(submeta["gutters"])
        return out, meta

    def _split_by_spanning(self, segs, spanning, gutters):
        """Split the region at the y-bands of the spanning segments."""
        spanning = sorted(spanning, key=lambda s: (s["y0"], s["x0"]))
        groups = []
        for s in spanning:
            if groups and s["y0"] <= groups[-1]["y1"] + 0.3 * max(s["size"], 1.0):
                groups[-1]["items"].append(s)
                groups[-1]["y1"] = max(groups[-1]["y1"], s["y1"])
                groups[-1]["y0"] = min(groups[-1]["y0"], s["y0"])
            else:
                groups.append({"y0": s["y0"], "y1": s["y1"], "items": [s]})
        span_ids = set(id(s) for s in spanning)
        rest = [s for s in segs if id(s) not in span_ids]
        bands = []
        cursor = -1e9
        for grp in groups:
            mid = (grp["y0"] + grp["y1"]) / 2.0
            above = [s for s in rest if (s["y0"] + s["y1"]) / 2.0 < grp["y0"] and (s["y0"] + s["y1"]) / 2.0 >= cursor]
            if above:
                bands.append(("cols", above, gutters))
            bands.append(("span", grp["items"], None))
            cursor = grp["y1"]
        tail = [s for s in rest if (s["y0"] + s["y1"]) / 2.0 >= cursor]
        if tail:
            bands.append(("cols", tail, gutters))
        return bands

    def _crosses(self, seg, gutters):
        """A segment spans a gutter only when it covers most of the gutter, not when it
        merely overhangs its edge by a point or two (ragged column lines do that)."""
        for g in gutters:
            width = g[1] - g[0]
            if width <= 0:
                continue
            ov = min(seg["x1"], g[1]) - max(seg["x0"], g[0])
            if ov >= 0.5 * width:
                return True
        return False

    def _gutters(self, segs):
        x_lo = min(s["x0"] for s in segs)
        x_hi = max(s["x1"] for s in segs)
        y_lo = min(s["y0"] for s in segs)
        y_hi = max(s["y1"] for s in segs)
        R = x_hi - x_lo
        H = max(y_hi - y_lo, 1e-6)
        if R <= 1 or H <= 1:
            return []
        n = int(R / self.step) + 2
        diff = [0.0] * (n + 2)
        for s in segs:
            i0 = int((s["x0"] - x_lo) / self.step)
            i1 = int((s["x1"] - x_lo) / self.step)
            i0 = max(0, min(n, i0))
            i1 = max(0, min(n, i1))
            h = max(s["y1"] - s["y0"], 0.0)
            if i1 <= i0:
                i1 = i0 + 1
            diff[i0] += h
            diff[i1] -= h
        cover = []
        acc = 0.0
        for i in range(n + 1):
            acc += diff[i]
            cover.append(acc / H)
        gutters = []
        i = 0
        while i <= n:
            if cover[i] <= self.gutter_max_cover:
                j = i
                while j <= n and cover[j] <= self.gutter_max_cover:
                    j += 1
                gx0 = x_lo + i * self.step
                gx1 = x_lo + j * self.step
                gutters.append((gx0, gx1, max(cover[i:j]) if j > i else 0.0))
                i = j
            else:
                i += 1
        if not gutters:
            # relaxed pass: a gutter is accepted when few segments cross it, even if
            # those segments are tall (e.g. one full-width table or figure).
            i = 0
            while i <= n:
                if cover[i] <= self.gutter_relaxed_cover:
                    j = i
                    while j <= n and cover[j] <= self.gutter_relaxed_cover:
                        j += 1
                    gx0 = x_lo + i * self.step
                    gx1 = x_lo + j * self.step
                    blockers = [s for s in segs if s["x0"] < gx1 - 0.5 and s["x1"] > gx0 + 0.5]
                    if blockers and len(blockers) <= self.gutter_max_block_frac * len(segs):
                        gutters.append((gx0, gx1, max(cover[i:j]) if j > i else 0.0))
                    i = j
                else:
                    i += 1
        out = []
        for (gx0, gx1, cv) in gutters:
            width = gx1 - gx0
            center = (gx0 + gx1) / 2.0
            if width < self.gutter_min_w_frac * R:
                continue
            if center < x_lo + self.gutter_margin * R or center > x_hi - self.gutter_margin * R:
                continue
            out.append((gx0, gx1, cv))
        return out

    def _horizontal_bands(self, segs):
        size = median([s["size"] for s in segs]) or 10.0
        min_gap = self.hcut_gap_em * size
        ivs = merge_intervals([(s["y0"], s["y1"]) for s in segs])
        bands = []
        start = None
        cursor = ivs[0][0]
        for k in range(len(ivs)):
            a, b = ivs[k]
            if k == 0:
                cursor = b
                start = a
                continue
            if a - cursor >= min_gap:
                bands.append((start, cursor))
                start = a
            cursor = max(cursor, b)
        bands.append((start, cursor))
        if len(bands) <= 1:
            return [segs]
        out = []
        for (a, b) in bands:
            group = [s for s in segs if a - 0.01 <= (s["y0"] + s["y1"]) / 2.0 <= b + 0.01]
            if group:
                out.append(group)
        return out if len(out) > 1 else [segs]


# --------------------------------------------------------------------------- hyphenation / text normalisation
HYPHEN_TAIL = re.compile(r"(\w)[-\u2010\u2212]$")


def normalize_text(text, limits):
    """Apply N03 ligature expansion, N04 soft hyphen drop, N05 whitespace collapse.

    Returns (normalized_text, changes) where each change is
    {"rule": "N03"|"N04"|"N05", "before":..., "after":..., "count": n}.
    """
    changes = []
    out = text
    lig_hits = 0
    for k, v in LIGATURES.items():
        if k in out:
            lig_hits += out.count(k)
            out = out.replace(k, v)
    if lig_hits:
        changes.append({"rule": "N03", "before": "\u2010".join(sorted(set(LIGATURES))), "after": "ff/fi/fl/ffi/ffl/st", "count": lig_hits})
    soft = out.count("\u00ad")
    if soft:
        out = out.replace("\u00ad", "")
        changes.append({"rule": "N04", "before": "\u00ad", "after": "", "count": soft})
    collapsed = re.sub(r"[ \t\u00a0]{2,}", " ", out).strip()
    if collapsed != out.strip():
        changes.append({"rule": "N05", "before": re.sub(r"\s+", " ", out)[:60], "after": collapsed[:60], "count": 1})
    return collapsed, changes


def try_dehyphenate(prev_text, next_text):
    """N01/N02: decide how to join a hyphenated line break. Returns (joined_tail, rule) or (None, None)."""
    if not prev_text or not next_text:
        return None, None
    if not prev_text.endswith(("-", "\u2010", "\u2011")):
        return None, None
    head = prev_text[:-1]
    if not head:
        return None, None
    if len(prev_text) >= 2 and prev_text[-2].isalpha():
        nxt = next_text.lstrip()
        if not nxt:
            return None, None
        if nxt[0].islower():
            return head, "N01"          # soft line-break hyphen -> drop
        return prev_text, "N02"         # compound word hyphen -> keep
    return prev_text, "N02"


# --------------------------------------------------------------------------- page-level assembly
def analyze_layout(pages_data, limits):
    """Full layout pass. Returns a dict with segments, tables, figures, order, margins."""
    pages_layout = []
    for pg in pages_data:
        lines = build_lines(pg, limits)
        segs = []
        for ln in lines:
            segs.extend(line_segments(ln, limits, pg["page"], len(segs) + len(pages_layout) * 0))
        # renumber globally later
        H = pg["height"] or 1.0
        sizes = [g.size for g in pg["glyphs"] if g.t.strip()] or [10.0]
        pages_layout.append({
            "page": pg["page"], "width": pg["width"], "height": H,
            "rotate": pg.get("rotate", 0), "segments": segs,
            "body_size": mode_rounded(sizes) or median(sizes),
            "median_size": median(sizes),
            "images": pg.get("images") or [], "paths": pg.get("paths") or [],
        })
    # global segment ids
    counter = 0
    for pg in pages_layout:
        for s in pg["segments"]:
            counter += 1
            s["id"] = "s%05d" % counter
            s["page"] = pg["page"]
    body_segs, headers, footers = classify_margins(pages_layout, limits)
    tables = []
    figures = []
    page_orders = []
    orderer = LayoutOrder(limits)
    for pg in pages_layout:
        pno = pg["page"]
        body = body_segs.get(pno, [])
        p_tables, used_ids = find_tables(body, pno, limits, table_start=len(tables))
        tables.extend(p_tables)
        fig_regions = find_figure_regions(
            {"page": pno, "width": pg["width"], "height": pg["height"],
             "images": pg["images"], "paths": pg["paths"]}, limits)
        for fr in fig_regions:
            fr["id"] = "FR%d" % (len(figures) + 1)
            figures.append(fr)
        # table pseudo-segments participate in reading order as spanning blocks
        flow = [s for s in body if s["id"] not in used_ids]
        entry = None
        for t in p_tables:
            pseudo = {"id": t["id"], "page": pno, "text": t["markdown"], "x0": t["x0"], "y0": t["y0"],
                      "x1": t["x1"], "y1": t["y1"], "base": t["base"], "size": t["size"],
                      "font": "", "scripts": [], "n_glyphs": 0, "cell": True, "math_ratio": 0.0,
                      "table_ref": t["id"], "raw_text": t["markdown"]}
            flow.append(pseudo)
        ordered, meta = orderer.order(flow)
        for idx, s in enumerate(ordered):
            s["order"] = idx
        gutters = [list(g) for g in sorted(set(tuple(gg) for gg in meta["gutters"]))]
        page_orders.append({"page": pno, "column_count": meta["column_count"],
                            "gutters": gutters, "n_segments": len(ordered),
                            "reading_order_ids": [s["id"] for s in ordered]})
        entry = ordered
        pg["ordered"] = entry
    # figure-region ids for captions and blocks
    return {
        "pages": pages_layout, "body": body_segs, "headers": headers, "footers": footers,
        "tables": tables, "figures": figures, "page_orders": page_orders,
    }


def if_or(a, b):
    return a if a else b
