#!/usr/bin/env python3
"""Compile a source deck or authored plan into real target-template layouts.

The adapter preserves target masters/themes, uses compatible placeholders across
all masters, accounts for every source unit (including notes), and can raster-
preserve unsupported groups/SmartArt/equations from rendered source previews.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Emu, Pt

EMU = 914400
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
MIN_BODY_PT = 14.0
ROLE_ALIASES = {
    "title": ("title slide", "cover", "title"), "agenda": ("agenda", "outline", "table of contents", "目录"),
    "section": ("section header", "section"), "methods": ("process", "method", "workflow", "content"),
    "results_figure": ("picture", "image", "content with caption", "content"),
    "results_chart": ("chart", "content", "title only"), "results_table": ("table", "content", "title only"),
    "comparison": ("comparison", "two content", "two column", "content"),
    "limitations": ("content", "title and content", "title only"),
    "conclusion": ("summary", "conclusion", "content", "title only"), "content": ("title and content", "content", "title only"),
}
ROLE_CAPS = {
    "title": {"title", "subtitle"}, "agenda": {"title", "body"}, "section": {"title", "section"},
    "methods": {"title", "body"}, "results_figure": {"title", "figure"}, "results_chart": {"title", "chart"},
    "results_table": {"title", "table"}, "comparison": {"title", "comparison", "two_column"},
    "limitations": {"title", "body"}, "conclusion": {"title", "body"}, "content": {"title", "body"},
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()


def remove_all_slides(prs: Presentation) -> None:
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        prs.part.drop_rel(sid.rId); ids.remove(sid)


def ph_kind(ph) -> str:
    try: return str(ph.placeholder_format.type).split(" (")[0].lower().replace(" ", "_")
    except Exception: return "unknown"


def all_layouts(prs: Presentation) -> list[dict[str, Any]]:
    rows = []
    for mi, master in enumerate(prs.slide_masters):
        for li, layout in enumerate(master.slide_layouts):
            rows.append({"global_index": len(rows), "master_index": mi, "layout_index": li,
                         "master": master, "layout": layout})
    return rows


def layout_caps(layout) -> set[str]:
    caps: set[str] = set(); name = (layout.name or "").lower()
    for ph in layout.placeholders:
        kind = ph_kind(ph)
        if kind in {"title", "center_title", "vertical_title"}: caps.add("title")
        if "subtitle" in kind: caps.add("subtitle")
        if any(x in kind for x in ("body", "object", "text")): caps.add("body")
        if "picture" in kind: caps.add("figure")
        if "chart" in kind: caps.add("chart")
        if "table" in kind: caps.add("table")
    for token, cap in (("section", "section"), ("comparison", "comparison"), ("two", "two_column"),
                       ("picture", "figure"), ("image", "figure"), ("chart", "chart"),
                       ("table", "table"), ("blank", "blank")):
        if token in name: caps.add(cap)
    return caps


def placeholder_capabilities(layout) -> list[dict[str, Any]]:
    return [{"idx": int(ph.placeholder_format.idx), "type": ph_kind(ph), "name": ph.name,
             "insert_picture": hasattr(ph, "insert_picture"), "insert_chart": hasattr(ph, "insert_chart"),
             "insert_table": hasattr(ph, "insert_table")} for ph in layout.placeholders]


def choose_layout(prs: Presentation, role: str, requested: str | None, cache: dict[str, int],
                  block_kinds: list[str] | None = None) -> tuple[Any, dict[str, Any]]:
    block_kinds = block_kinds or []; layouts = all_layouts(prs)
    structure = ",".join(sorted(set(block_kinds))) or "empty"
    cache_key = f"{role}:{'multi' if len(block_kinds) > 1 else 'single'}:{structure}"
    if not requested and cache_key in cache:
        row = layouts[cache[cache_key]]; layout = row["layout"]
        return layout, {"selected_index": row["global_index"], "selected": layout.name,
                        "selected_master": row["master"].name, "master_index": row["master_index"],
                        "layout_index": row["layout_index"], "role": role,
                        "consistent_role_reuse": True, "fallback": False,
                        "placeholder_compatibility": placeholder_capabilities(layout)}
    wanted = (requested or "").lower(); aliases = ROLE_ALIASES.get(role, ROLE_ALIASES["content"])
    required = ROLE_CAPS.get(role, ROLE_CAPS["content"]); ranked = []
    for row in layouts:
        layout = row["layout"]; name = (layout.name or "").lower(); caps = layout_caps(layout); score = 0; reasons = []
        if wanted:
            qualified = f"{row['master'].name}/{layout.name}".lower()
            if name == wanted or qualified == wanted: score += 180; reasons.append("exact requested layout")
            elif wanted in name or wanted in qualified: score += 100; reasons.append("requested token")
        for rank, token in enumerate(aliases):
            if name == token: score += 110 - rank * 5; reasons.append(f"role alias exact:{token}")
            elif token in name: score += 70 - rank * 3; reasons.append(f"role alias:{token}")
        overlap = required & caps; score += 22 * len(overlap)
        kinds = set(block_kinds)
        if len(block_kinds) > 1:
            if caps & {"two_column", "comparison"}: score += 105; reasons.append("multi-block layout")
            elif "body" in caps: score += 45; reasons.append("multi-block body fallback")
            elif caps & {"figure", "chart", "table"}: score -= 35
        elif kinds:
            kind = next(iter(kinds)); wanted_cap = {"figure": "figure", "chart": "chart", "table": "table"}.get(kind, "body")
            if wanted_cap in caps: score += 65; reasons.append(f"block capability:{wanted_cap}")
            elif "body" in caps: score += 25; reasons.append("generic body capability")
        if overlap: reasons.append("capabilities:" + ",".join(sorted(overlap)))
        missing = required - caps; score -= 12 * len(missing)
        if "title" not in caps and role != "title": score -= 20
        ranked.append((score, -row["global_index"], row, reasons, sorted(caps), sorted(missing)))
    if not ranked: raise RuntimeError("target template has no slide layouts")
    ranked.sort(reverse=True, key=lambda x: (x[0], x[1])); score, _, row, reasons, caps, missing = ranked[0]
    cache[cache_key] = row["global_index"]; layout = row["layout"]
    return layout, {"selected_index": row["global_index"], "selected": layout.name,
                    "selected_master": row["master"].name, "master_index": row["master_index"],
                    "layout_index": row["layout_index"], "role": role, "requested": requested,
                    "score": score, "reasons": reasons, "capabilities": caps,
                    "missing_capabilities": missing, "consistent_role_reuse": False,
                    "fallback": score < 35, "placeholder_compatibility": placeholder_capabilities(layout)}


def parse_theme_xml(data: bytes, part: str | None = None) -> dict[str, Any]:
    root = ET.fromstring(data); fs = root.find(f".//{{{A}}}fontScheme")
    out = {"major": "Aptos Display", "minor": "Aptos", "east_asian": "", "part": part}
    if fs is None: return out
    for key, tag in (("major", "majorFont"), ("minor", "minorFont")):
        group = fs.find(f"{{{A}}}{tag}")
        if group is None: continue
        latin = group.find(f"{{{A}}}latin"); ea = group.find(f"{{{A}}}ea")
        if latin is not None and latin.attrib.get("typeface"): out[key] = latin.attrib["typeface"]
        if ea is not None and ea.attrib.get("typeface"): out["east_asian"] = ea.attrib["typeface"]
        if not out["east_asian"]:
            for font in group.findall(f"{{{A}}}font"):
                if font.attrib.get("script") in {"Hans", "Hant", "Jpan", "Hang"}:
                    out["east_asian"] = font.attrib.get("typeface", ""); break
    return out


def parse_theme(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as zf:
        names = sorted(n for n in zf.namelist() if n.startswith("ppt/theme/") and n.endswith(".xml"))
        return parse_theme_xml(zf.read(names[0]), names[0]) if names else {"major": "Aptos Display", "minor": "Aptos", "east_asian": "", "part": None}


def theme_for_layout(layout, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        for rel in layout.slide_master.part.rels.values():
            if rel.reltype == RT.THEME:
                return parse_theme_xml(rel.target_part.blob, str(rel.target_part.partname))
    except Exception: pass
    return fallback


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", text))


def set_east_asian_font(run, typeface: str) -> None:
    if not typeface: return
    rpr = run._r.get_or_add_rPr()
    for old in rpr.findall(f"{{{A}}}ea"): rpr.remove(old)
    ea = OxmlElement("a:ea"); ea.set("typeface", typeface); rpr.append(ea)


def style_run(run, size: float, theme: dict[str, str], bold: bool = False, title: bool = False,
              color=MSO_THEME_COLOR.TEXT_1) -> None:
    run.font.size = Pt(size); run.font.bold = bold; run.font.name = theme["major" if title else "minor"]
    set_east_asian_font(run, theme.get("east_asian") or theme["minor"])
    try: run.font.color.theme_color = color
    except Exception: run.font.color.rgb = RGBColor(31, 31, 31)


def text_weight(text: str) -> float:
    return sum(1.0 if has_cjk(ch) else (0.55 if not ch.isspace() else 0.28) for ch in text)


def fit_font(texts: list[str], box_w_in: float, box_h_in: float, preferred: float,
             minimum: float = MIN_BODY_PT) -> tuple[float, bool, dict[str, Any]]:
    attempts = []
    for raw_size in (preferred, 28, 24, 22, 20, 18, 16, 14):
        size = min(float(raw_size), preferred)
        if size < minimum or any(abs(size - x["font_pt"]) < .01 for x in attempts): continue
        per_line = max(5.0, box_w_in * 72 / (size * .58))
        lines = max(1, len(texts)) + sum(max(0, math.ceil(text_weight(t) / per_line) - 1) for t in texts)
        capacity = max(1.0, box_h_in * 72 / (size * 1.25)); fits = lines <= capacity
        attempts.append({"font_pt": size, "estimated_lines": lines, "line_capacity": round(capacity, 2), "fits": fits})
        if fits: return size, False, {"estimated_lines": lines, "line_capacity": round(capacity, 2), "repair_attempts": attempts}
    final = attempts[-1] if attempts else {"font_pt": minimum, "estimated_lines": 999, "line_capacity": 0, "fits": False}
    return minimum, True, {"estimated_lines": final["estimated_lines"], "line_capacity": final["line_capacity"], "repair_attempts": attempts}


def set_text_frame(shape, paragraphs: list[str], theme: dict[str, str], preferred: float = 20,
                   title: bool = False, bullets: bool = False) -> dict[str, Any]:
    tf = shape.text_frame; tf.clear(); tf.word_wrap = True
    tf.margin_left = Emu(int(.08 * EMU)); tf.margin_right = Emu(int(.08 * EMU)); tf.margin_top = Emu(int(.05 * EMU)); tf.margin_bottom = Emu(int(.05 * EMU))
    size, overflow, estimate = fit_font(paragraphs, shape.width / EMU, shape.height / EMU, preferred, 18 if title else MIN_BODY_PT)
    for i, text in enumerate(paragraphs or [""]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph(); p.text = ""; p.level = 0; p.space_after = Pt(5 if bullets else 2)
        run = p.add_run(); run.text = ("• " if bullets else "") + text; style_run(run, size, theme, bold=title, title=title)
    return {"font_pt": size, "estimated_overflow": overflow, **estimate}


def add_title(slide, text: str, theme: dict[str, str], sw: int, sh: int) -> tuple[Any, dict[str, Any]]:
    shape = slide.shapes.title
    if shape is None:
        shape = slide.shapes.add_textbox(int(sw * .055), int(sh * .045), int(sw * .89), int(sh * .105)); shape.name = "Generated title"
    return shape, set_text_frame(shape, [text], theme, preferred=28, title=True)


def placeholder_compatible(ph, kind: str) -> bool:
    pk = ph_kind(ph)
    if pk in {"title", "center_title", "vertical_title", "date", "footer", "slide_number"}: return False
    if kind == "text": return any(x in pk for x in ("body", "object", "text", "subtitle"))
    if kind == "figure": return "picture" in pk or ("object" in pk and hasattr(ph, "insert_picture"))
    if kind == "chart": return "chart" in pk or ("object" in pk and hasattr(ph, "insert_chart"))
    if kind == "table": return "table" in pk or ("object" in pk and hasattr(ph, "insert_table"))
    return False


def block_demand(block: dict[str, Any]) -> float:
    kind = str(block.get("kind", "text"))
    if kind == "text":
        values = block.get("paragraphs") or block.get("bullets") or [block.get("text", "")]
        return max(1.0, sum(text_weight(str(x)) for x in values) / 80)
    if kind == "table": return max(2.0, len(block.get("rows", [])) / 2)
    return 3.0


def content_slots(slide, sw: int, sh: int, blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    count = max(1, len(blocks)); placeholders = [ph for ph in slide.placeholders if ph_kind(ph) not in {"title", "center_title", "vertical_title", "date", "footer", "slide_number"}]
    used: set[int] = set(); slots: list[dict[str, Any] | None] = [None] * count
    for i, block in enumerate(blocks):
        kind = str(block.get("kind", "text"))
        for pi, ph in enumerate(placeholders):
            if pi not in used and placeholder_compatible(ph, kind):
                slots[i] = {"box": (int(ph.left), int(ph.top), int(ph.width), int(ph.height)), "placeholder": ph,
                            "placeholder_type": ph_kind(ph), "strategy": "compatible_target_placeholder"}; used.add(pi); break
    if all(slot is not None for slot in slots):
        return [x for x in slots if x is not None], {"strategy": "compatible_target_placeholders", "repair_passes": 0}
    base_ph = max(placeholders, key=lambda p: int(p.width) * int(p.height), default=None)
    base = (int(base_ph.left), int(base_ph.top), int(base_ph.width), int(base_ph.height)) if base_ph is not None else (int(sw*.06), int(sh*.19), int(sw*.88), int(sh*.70))
    x, y, w, h = base; kinds = [str(b.get("kind", "text")) for b in blocks]; demands = [block_demand(b) for b in blocks]
    generated: list[tuple[int, int, int, int]]
    strategy = "single_full_content"
    if count == 1: generated = [base]
    elif count == 2 and kinds.count("text") == 2:
        gap = int(sh*.02); ratio = min(.65, max(.35, demands[0] / max(sum(demands), .1))); h1 = int((h-gap)*ratio)
        generated = [(x, y, w, h1), (x, y+h1+gap, w, h-gap-h1)]; strategy = "weighted_vertical_text_reflow"
    elif count == 2:
        gap = int(sw*.025); text_i = kinds.index("text") if "text" in kinds else -1
        text_ratio = min(.48, max(.35, demands[text_i] / max(sum(demands), .1))) if text_i >= 0 else .5
        first_ratio = text_ratio if text_i == 0 else (1-text_ratio if text_i == 1 else .5); w1 = int((w-gap)*first_ratio)
        generated = [(x, y, w1, h), (x+w1+gap, y, w-gap-w1, h)]; strategy = "weighted_text_visual_reflow"
    else:
        rows = math.ceil(count/2); gapx = int(sw*.02); gapy = int(sh*.025); cw = (w-gapx)//2; ch = (h-gapy*(rows-1))//rows
        generated = [(x+(i%2)*(cw+gapx), y+(i//2)*(ch+gapy), cw, ch) for i in range(count)]; strategy = "nonoverlapping_grid_reflow"
    # Partial placeholder assignment can overlap generated fallback geometry. Once
    # any block lacks a compatible placeholder, reflow all blocks together.
    final = [{"box": box, "placeholder": None, "placeholder_type": None, "strategy": strategy} for box in generated]
    return final, {"strategy": strategy, "repair_passes": 1, "demands": [round(x, 3) for x in demands]}


def shape_text_value(shape) -> str:
    return "\n".join(p.text for p in shape.text_frame.paragraphs).strip() if getattr(shape, "has_text_frame", False) else ""


def xml_features(shape) -> list[str]:
    tags = {node.tag for node in shape._element.iter()}; features = []
    if any(tag.startswith(f"{{{DGM}}}") for tag in tags): features.append("smartart")
    if any(tag.startswith(f"{{{MATH}}}") for tag in tags): features.append("equation")
    if f"{{{P}}}oleObj" in tags: features.append("ole_object")
    if f"{{{P}}}video" in tags or f"{{{P}}}audio" in tags: features.append("media")
    return features


def chart_workbook_hash(shape) -> str | None:
    try:
        part = shape.chart.part.chart_workbook.xlsx_part
        return hashlib.sha256(part.blob).hexdigest() if part is not None else None
    except Exception: return None


def source_units(prs: Presentation | None, source_path: Path | None) -> tuple[dict[str, dict[str, Any]], dict[int, list[str]], dict[int, str]]:
    units: dict[str, dict[str, Any]] = {}; by_slide: dict[int, list[str]] = {}; notes: dict[int, str] = {}
    if prs is None: return units, by_slide, notes
    source_hash = sha256(source_path) if source_path else None
    for si, slide in enumerate(prs.slides, 1):
        by_slide[si] = []
        for ui, shape in enumerate(slide.shapes, 1):
            uid = f"S{si:03d}-U{ui:03d}"; by_slide[si].append(uid); kind = "other"; payload: dict[str, Any] = {}
            features = xml_features(shape)
            if "smartart" in features: kind = "smartart"
            elif "equation" in features: kind = "equation"
            elif getattr(shape, "has_table", False):
                kind = "table"; payload["rows"] = [[c.text for c in r.cells] for r in shape.table.rows]; merges = []
                for ri, row in enumerate(shape.table.rows):
                    for ci, cell in enumerate(row.cells):
                        if getattr(cell, "is_merge_origin", False): merges.append({"row": ri, "col": ci, "row_span": int(cell.span_height), "col_span": int(cell.span_width)})
                if merges: payload["merges"] = merges
            elif getattr(shape, "has_chart", False):
                kind = "chart"; chart = shape.chart
                try: cats = [str(c.label) for c in chart.plots[0].categories]
                except Exception: cats = []
                payload.update({"chart_type": chart.chart_type, "categories": cats,
                                "series": [{"name": str(s.name), "values": list(s.values)} for s in chart.series],
                                "embedded_workbook_sha256": chart_workbook_hash(shape)})
            elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                kind = "figure"; payload.update({"blob": shape.image.blob, "ext": shape.image.ext,
                    "crop": [shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom],
                    "asset_sha256": hashlib.sha256(shape.image.blob).hexdigest(), "asset_filename": getattr(shape.image, "filename", None)})
            elif shape.shape_type == MSO_SHAPE_TYPE.GROUP: kind = "group"
            elif getattr(shape, "has_text_frame", False) and shape_text_value(shape):
                kind = "text"; payload["paragraphs"] = [p.text for p in shape.text_frame.paragraphs if p.text.strip()]
            if kind == "other" and getattr(shape, "is_placeholder", False) and not shape_text_value(shape): kind = "nonsemantic"
            elif kind == "other": kind = "unsupported"
            units[uid] = {"unit_id": uid, "source_slide": si, "source_shape": ui, "name": shape.name, "kind": kind,
                          "bbox": [int(shape.left), int(shape.top), int(shape.width), int(shape.height)],
                          "xml_features": features, "source_deck_sha256": source_hash, **payload}
        try: note_text = slide.notes_slide.notes_text_frame.text.strip()
        except Exception: note_text = ""
        if note_text:
            uid = f"S{si:03d}-N001"; by_slide[si].append(uid); notes[si] = note_text
            units[uid] = {"unit_id": uid, "source_slide": si, "source_shape": None, "name": "speaker notes",
                          "kind": "speaker_notes", "text": note_text, "asset_sha256": hashlib.sha256(note_text.encode()).hexdigest(),
                          "source_deck_sha256": source_hash}
    return units, by_slide, notes


def preview_path(previews: Path, slide_no: int) -> Path | None:
    candidates = [previews / f"slide-{slide_no:02d}.png", previews / f"slide-{slide_no}.png"]
    candidates += sorted(previews.glob(f"*{slide_no:02d}*.png"))
    return next((p for p in candidates if p.is_file()), None)


def fallback_crop(unit: dict[str, Any], preview_dir: Path | None, source_size: tuple[int, int] | None, temp: Path) -> Path | None:
    if not preview_dir or not source_size: return None
    page = preview_path(preview_dir, int(unit["source_slide"]))
    if page is None: return None
    from PIL import Image
    with Image.open(page) as image:
        sw, sh = source_size; x, y, w, h = unit["bbox"]
        left = max(0, int(image.width * x / sw) - 2); top = max(0, int(image.height * y / sh) - 2)
        right = min(image.width, int(image.width * (x+w) / sw) + 2); bottom = min(image.height, int(image.height * (y+h) / sh) + 2)
        if right <= left or bottom <= top: return None
        out = temp / f"fallback-{unit['unit_id']}.png"; image.crop((left, top, right, bottom)).save(out)
    return out


def auto_blocks(unit_ids: list[str], units: dict[str, dict[str, Any]], title_uid: str | None,
                preview_dir: Path | None, source_size: tuple[int, int] | None, temp: Path,
                allow_raster: bool) -> list[dict[str, Any]]:
    blocks = []
    for uid in unit_ids:
        if uid == title_uid: continue
        unit = units[uid]
        if unit["kind"] in {"nonsemantic", "speaker_notes"}: continue
        if unit["kind"] in {"unsupported", "group", "smartart", "equation"}:
            crop = fallback_crop(unit, preview_dir, source_size, temp)
            if crop:
                blocks.append({"kind": "figure", "path": str(crop), "source_unit_ids": [uid],
                               "fallback_type": f"rasterized_{unit['kind']}", "allow_raster_fallback": allow_raster,
                               "source_asset_sha256": sha256(crop)})
            continue
        block = {k: v for k, v in unit.items() if k not in {"blob", "bbox", "source_shape", "source_slide", "name"}}
        block["source_unit_ids"] = [uid]
        if unit["kind"] == "figure": block["_image_blob"] = unit["blob"]; block["image_ext"] = unit["ext"]
        blocks.append(block)
    return blocks


def add_block(slide, block: dict[str, Any], slot: dict[str, Any], theme: dict[str, str], temp: Path,
              plan_dir: Path) -> tuple[list[str], dict[str, Any]]:
    x, y, w, h = slot["box"]; ph = slot.get("placeholder"); kind = str(block.get("kind", "text")); mapped = [str(v) for v in block.get("source_unit_ids", [])]
    result: dict[str, Any] = {"kind": kind, "source_unit_ids": mapped, "bbox": [x, y, w, h],
                              "placement_strategy": slot.get("strategy"), "placeholder_type": slot.get("placeholder_type")}
    if block.get("fallback_type"):
        result.update({"fallback_type": block["fallback_type"], "editability": "raster_fallback",
                       "allow_raster_fallback": bool(block.get("allow_raster_fallback"))})
    if kind == "text":
        paras = block.get("paragraphs") or block.get("bullets") or [str(block.get("text", ""))]
        shape = ph if ph is not None and getattr(ph, "has_text_frame", False) else slide.shapes.add_textbox(x, y, w, h)
        if ph is None: shape.name = "Adapted text"
        result["fit"] = set_text_frame(shape, [str(t) for t in paras], theme,
                                       preferred=float(block.get("preferred_font_pt", 20)), bullets=bool(block.get("bullets")))
        result["target_shape"] = shape.name; result["used_target_placeholder"] = ph is not None
    elif kind == "table":
        rows = block.get("rows", [])
        if not rows or not any(rows): result["error"] = "empty table"
        else:
            cols = max(len(r) for r in rows)
            shape = ph.insert_table(len(rows), cols) if ph is not None and hasattr(ph, "insert_table") else slide.shapes.add_table(len(rows), cols, x, y, w, h)
            shape.name = "Adapted editable table"
            for ri, row in enumerate(rows):
                for ci in range(cols):
                    text = str(row[ci]) if ci < len(row) else ""; cell = shape.table.cell(ri, ci); cell.text = ""
                    run = cell.text_frame.paragraphs[0].add_run(); run.text = text; style_run(run, max(MIN_BODY_PT, min(16, 28-len(rows))), theme, bold=ri == 0)
                    if ri == 0:
                        try: cell.fill.solid(); cell.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
                        except Exception: pass
            for merge in block.get("merges", []):
                try:
                    r0, c0 = int(merge["row"]), int(merge["col"]); r1 = r0+int(merge["row_span"])-1; c1 = c0+int(merge["col_span"])-1
                    shape.table.cell(r0, c0).merge(shape.table.cell(r1, c1))
                except Exception as exc: result.setdefault("warnings", []).append(f"table merge not recreated: {exc}")
            result["target_shape"] = shape.name; result["used_target_placeholder"] = ph is not None and hasattr(ph, "insert_table")
    elif kind == "chart":
        cats = [str(v) for v in block.get("categories", [])]; series = block.get("series", [])
        if not cats or not series: result["error"] = "chart categories/series unavailable"
        else:
            data = ChartData(); data.categories = cats
            try:
                for s in series: data.add_series(str(s.get("name", "Series")), [float(v) for v in s.get("values", [])])
            except (TypeError, ValueError) as exc: result["error"] = f"non-numeric chart data: {exc}"; return mapped, result
            chart_type = block.get("chart_type")
            if isinstance(chart_type, str) or chart_type is None:
                from pptx.enum.chart import XL_CHART_TYPE
                chart_type = XL_CHART_TYPE.COLUMN_CLUSTERED
            shape = ph.insert_chart(chart_type, data) if ph is not None and hasattr(ph, "insert_chart") else slide.shapes.add_chart(chart_type, x, y, w, h, data)
            shape.name = "Adapted editable chart"
            try: shape.chart.has_legend = len(series)>1; shape.chart.value_axis.has_major_gridlines = True
            except Exception: pass
            result["target_shape"] = shape.name; result["used_target_placeholder"] = ph is not None and hasattr(ph, "insert_chart")
            result["source_embedded_workbook_sha256"] = block.get("embedded_workbook_sha256")
    elif kind == "figure":
        blob = block.get("_image_blob"); value = block.get("path") or block.get("figure_path")
        if blob:
            image_path = temp / (hashlib.sha256(blob).hexdigest()[:16] + "." + block.get("image_ext", "png")); image_path.write_bytes(blob)
        elif value:
            image_path = Path(value); image_path = image_path if image_path.is_absolute() else plan_dir / image_path
        else: image_path = Path("missing")
        if not image_path.is_file(): result["error"] = f"missing image: {value or 'source blob'}"
        else:
            result["asset_provenance"] = {"path": str(image_path), "sha256": sha256(image_path), "source_asset_sha256": block.get("asset_sha256") or block.get("source_asset_sha256")}
            if ph is not None and hasattr(ph, "insert_picture"):
                pic = ph.insert_picture(str(image_path)); result["used_target_placeholder"] = True
            else:
                from PIL import Image
                with Image.open(image_path) as image: iw, ih = image.size
                ratio = min(w/max(iw,1), h/max(ih,1)); pw, phh = int(iw*ratio), int(ih*ratio)
                pic = slide.shapes.add_picture(str(image_path), x+(w-pw)//2, y+(h-phh)//2, pw, phh); result["used_target_placeholder"] = False
            crop = block.get("crop")
            if isinstance(crop, list) and len(crop) == 4 and not block.get("fallback_type"):
                pic.crop_left, pic.crop_top, pic.crop_right, pic.crop_bottom = [float(v) for v in crop]; result["source_crop_preserved"] = True
            pic.name = "Adapted figure (aspect preserved)"; result["target_shape"] = pic.name; result["aspect_preserved"] = True
    else: result["error"] = f"unsupported block kind: {kind}"
    return mapped, result


def add_notes(slide, notes: str, sources: list[Any], uncertainty: Any) -> None:
    lines = [notes.strip(), "", "PROVENANCE"]
    for src in sources:
        lines.append(f"- {src.get('id', 'SRC')}: {src.get('locator', '')}" if isinstance(src, dict) else f"- {src}")
    lines.append("UNCERTAINTY: " + str(uncertainty if uncertainty is not None else "none stated"))
    slide.notes_slide.notes_text_frame.text = "\n".join(lines).strip()


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--template", required=True, type=Path); ap.add_argument("--plan", required=True, type=Path)
    ap.add_argument("--source-deck", type=Path); ap.add_argument("--source-preview-dir", type=Path,
        help="Rendered source-slide PNGs used to crop unsupported group/SmartArt/equation fallbacks.")
    ap.add_argument("--output", required=True, type=Path); ap.add_argument("--evidence-map", type=Path); ap.add_argument("--change-log", type=Path)
    ap.add_argument("--speaker-notes", type=Path); ap.add_argument("--preservation-ledger", type=Path); ap.add_argument("--run-report", type=Path)
    ap.add_argument("--no-embed-notes", action="store_true", help="Keep the notes sidecar but omit PPTX notes parts for incompatible renderers.")
    args = ap.parse_args()
    plan = load_json(args.plan); rows = plan.get("slides", [])
    if not isinstance(rows, list) or not rows: raise SystemExit("plan.slides must be a nonempty array")
    target = Presentation(str(args.template)); source = Presentation(str(args.source_deck)) if args.source_deck else None
    units, by_slide, source_notes = source_units(source, args.source_deck); source_size = (int(source.slide_width), int(source.slide_height)) if source else None
    omissions = {str(x.get("unit_id")): str(x.get("reason", "")) for x in plan.get("omissions", []) if isinstance(x, dict)}
    omitted_slides = {int(x.get("slide")): str(x.get("reason", "")) for x in plan.get("omit_source_slides", []) if isinstance(x, dict) and x.get("slide")}
    theme = parse_theme(args.template); remove_all_slides(target); role_cache: dict[str, int] = {}; mapped_units: set[str] = set(); events = []
    evidence = {"schema": "academic-slide-evidence/v3", "deck_id": plan.get("deck_id"), "slides": []}
    notes_rows = []; fit_issues = []; asset_issues = []; degradation_issues = []; plan_dir = args.plan.parent
    allow_plan_raster = bool(plan.get("allow_raster_fallback", False))
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        for out_i, raw_row in enumerate(rows, 1):
            row = dict(raw_row); role = str(row.get("role") or row.get("kind") or "content")
            source_slide = int(row["source_slide"]) if row.get("source_slide") else None; title_uid = None
            if source_slide and source:
                src_slide = source.slides[source_slide-1]
                if src_slide.shapes.title is not None:
                    for uid in by_slide.get(source_slide, []):
                        if units[uid].get("name") == src_slide.shapes.title.name: title_uid = uid; break
            blocks = row.get("blocks")
            if blocks is None and source_slide:
                blocks = auto_blocks(by_slide.get(source_slide, []), units, title_uid, args.source_preview_dir,
                                     source_size, temp, bool(row.get("allow_raster_fallback", allow_plan_raster)))
            blocks = [dict(x) for x in (blocks or [])]
            block_kinds = [str(b.get("kind") or units.get(str((b.get("source_unit_ids") or [""])[0]), {}).get("kind", "text")) for b in blocks]
            layout, decision = choose_layout(target, role, row.get("layout"), role_cache, block_kinds); slide = target.slides.add_slide(layout)
            slide_theme = theme_for_layout(layout, theme); decision["theme_fonts"] = slide_theme
            sw, sh = target.slide_width, target.slide_height
            title = str(row.get("title") or (source.slides[source_slide-1].shapes.title.text if source_slide and source and source.slides[source_slide-1].shapes.title else f"Slide {out_i}"))
            _, title_fit = add_title(slide, title, slide_theme, sw, sh)
            if title_uid: mapped_units.add(title_uid)
            if title_fit.get("estimated_overflow"): fit_issues.append({"slide": out_i, "kind": "title", "fit": title_fit})
            hydrated = []
            for block in blocks:
                refs = [str(x) for x in block.get("source_unit_ids", [])]
                if len(refs) == 1 and refs[0] in units:
                    src = units[refs[0]]
                    for key in ("rows", "merges", "categories", "series", "chart_type", "paragraphs", "crop", "asset_sha256", "embedded_workbook_sha256"):
                        if key not in block and key in src: block[key] = src[key]
                    if src["kind"] == "figure" and "_image_blob" not in block: block["_image_blob"] = src["blob"]; block["image_ext"] = src["ext"]
                    block.setdefault("kind", src["kind"])
                hydrated.append(block)
            slots, repair = content_slots(slide, sw, sh, hydrated); block_results = []
            for bi, block in enumerate(hydrated):
                mapped, result = add_block(slide, block, slots[min(bi, len(slots)-1)], slide_theme, temp, plan_dir)
                mapped_units.update(mapped); block_results.append(result)
                if result.get("error"): asset_issues.append({"slide": out_i, **result})
                if result.get("fit", {}).get("estimated_overflow"): fit_issues.append({"slide": out_i, **result})
                if result.get("fallback_type"):
                    degradation_issues.append({"slide": out_i, "source_unit_ids": result.get("source_unit_ids"),
                        "fallback_type": result["fallback_type"], "allowed": result.get("allow_raster_fallback", False),
                        "editability": result.get("editability")})
            explicit_notes = str(row.get("speaker_notes", "")).strip(); original_notes = source_notes.get(source_slide or -1, "").strip()
            if explicit_notes and original_notes and original_notes not in explicit_notes: notes_text = explicit_notes + "\n\nSOURCE-DECK NOTES\n" + original_notes
            else: notes_text = explicit_notes or original_notes
            note_uid = f"S{source_slide:03d}-N001" if source_slide and f"S{source_slide:03d}-N001" in units else None
            if note_uid and notes_text: mapped_units.add(note_uid)
            if not args.no_embed_notes: add_notes(slide, notes_text, row.get("sources", []), row.get("uncertainty", "none stated"))
            decision.update({"event": "slide_created", "output_slide": out_i, "source_slide": source_slide,
                             "notes_embedded": not args.no_embed_notes, "placement_repair": repair})
            events.append(decision)
            slide_ev = {"slide": out_i, "role": role, "title": title, "claim": row.get("claim"), "sources": row.get("sources", []),
                        "uncertainty": row.get("uncertainty", "none stated"), "source_slide": source_slide,
                        "layout": layout.name, "master": layout.slide_master.name, "layout_decision": decision,
                        "title_fit": title_fit, "blocks": block_results, "speaker_notes_present": bool(notes_text),
                        "notes_provenance": {"source_note_unit": note_uid, "source_notes_preserved": bool(original_notes and original_notes in notes_text)}}
            evidence["slides"].append(slide_ev)
            notes_rows.append({"slide": out_i, "title": title, "speaker_notes": notes_text, "sources": row.get("sources", []),
                               "uncertainty": row.get("uncertainty", "none stated"), "source_note_unit": note_uid})
    for slide_no, reason in omitted_slides.items():
        for uid in by_slide.get(slide_no, []): omissions.setdefault(uid, reason)
    ledger_rows = []
    for uid, unit in units.items():
        if uid in mapped_units: status, reason = "mapped", ""
        elif uid in omissions and omissions[uid].strip(): status, reason = "omitted", omissions[uid]
        elif unit["kind"] == "nonsemantic": status, reason = "nonsemantic", "empty source placeholder with no content"
        else: status, reason = "unmapped", "no target mapping, supported fallback, or explicit omission"
        provenance = {k: unit.get(k) for k in ("source_deck_sha256", "asset_sha256", "asset_filename", "embedded_workbook_sha256") if unit.get(k)}
        ledger_rows.append({"unit_id": uid, "source_slide": unit["source_slide"], "kind": unit["kind"], "name": unit["name"],
                            "status": status, "reason": reason, "provenance": provenance, "xml_features": unit.get("xml_features", [])})
    unmapped = [x for x in ledger_rows if x["status"] == "unmapped"]
    unallowed_degradation = [x for x in degradation_issues if not x.get("allowed")]
    target_masters = {slide.slide_layout.slide_master.name for slide in target.slides}; target_layouts = {slide.slide_layout.name for slide in target.slides}
    status = "failed" if not target.slides else ("partial" if unmapped or fit_issues or asset_issues or unallowed_degradation else "complete")
    limitations = (["Unmapped source units remain; see preservation ledger."] if unmapped else []) + \
                  (["Estimated text overflow remains after bounded font/geometry repair."] if fit_issues else []) + \
                  (["One or more assets could not be recreated."] if asset_issues else []) + \
                  (["Unsupported objects were raster-preserved; editability loss was not explicitly allowed by the case plan."] if unallowed_degradation else [])
    report = {"schema": "academic-deck-run/v3", "status": status,
              "template": {"path": str(args.template), "sha256": sha256(args.template), "theme_fonts": theme,
                           "master_count": len(target.slide_masters), "layout_count": len(all_layouts(target))},
              "source_deck": {"path": str(args.source_deck), "sha256": sha256(args.source_deck),
                              "source_preview_dir": str(args.source_preview_dir) if args.source_preview_dir else None} if args.source_deck else None,
              "output": str(args.output), "slide_count": len(target.slides), "masters_used": sorted(target_masters), "layouts_used": sorted(target_layouts),
              "content_preservation": {"source_units": len(units), "mapped": len(mapped_units),
                  "explicitly_omitted": sum(x["status"] == "omitted" for x in ledger_rows),
                  "nonsemantic": sum(x["status"] == "nonsemantic" for x in ledger_rows), "unmapped": len(unmapped)},
              "overflow_risks": fit_issues, "asset_issues": asset_issues, "degradation_issues": degradation_issues,
              "limitations": limitations, "uncertainties": ["Raster fallback preserves appearance, not native editability."] if degradation_issues else []}
    args.output.parent.mkdir(parents=True, exist_ok=True); target.save(str(args.output))
    events.insert(0, {"event": "template_loaded", "path": str(args.template), "master_count": len(target.slide_masters),
                      "layout_count": len(all_layouts(target)), "theme_fonts": theme})
    events.append({"event": "deck_saved", "path": str(args.output), "status": status, "slide_count": len(target.slides)})
    outputs = {args.evidence_map: evidence, args.change_log: events, args.speaker_notes: {"slides": notes_rows},
               args.preservation_ledger: {"schema": "content-preservation-ledger/v2", "units": ledger_rows, "summary": report["content_preservation"]},
               args.run_report: report}
    for path, payload in outputs.items():
        if path:
            path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str)+"\n", encoding="utf-8")
    print(json.dumps({"status": status, "slides": len(target.slides), "unmapped": len(unmapped),
                      "overflow_risks": len(fit_issues), "asset_issues": len(asset_issues),
                      "raster_fallbacks": len(degradation_issues)}, ensure_ascii=False))
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
