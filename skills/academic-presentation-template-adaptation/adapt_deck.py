#!/usr/bin/env python3
"""Template-native academic deck adaptation with content-preservation accounting.

The output deck is created from target layouts. Text, tables, charts, and images
remain editable/native where PowerPoint supports it. Every source unit is mapped,
explicitly omitted with a reason, or reported as unmapped.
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
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from copy import deepcopy
from math_transfer import equation_pair
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Pt


EMU = 914400
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MIN_BODY_PT = 14.0
ROLE_ALIASES = {
    "title": ("title slide", "cover", "title"),
    "agenda": ("agenda", "outline", "table of contents", "目录"),
    "section": ("section header", "section"),
    "methods": ("process", "method", "workflow", "content"),
    "results_figure": ("picture", "image", "content with caption", "content"),
    "results_chart": ("chart", "content", "title only"),
    "results_table": ("table", "content", "title only"),
    "comparison": ("comparison", "two content", "two column", "content"),
    "limitations": ("content", "title and content", "title only"),
    "conclusion": ("summary", "conclusion", "content", "title only"),
    "content": ("title and content", "content", "title only"),
}
ROLE_CAPS = {
    "title": {"title", "subtitle"}, "agenda": {"title", "body"}, "section": {"title", "section"},
    "methods": {"title", "body"}, "results_figure": {"title", "figure"},
    "results_chart": {"title", "chart"}, "results_table": {"title", "table"},
    "comparison": {"title", "comparison", "two_column"}, "limitations": {"title", "body"},
    "conclusion": {"title", "body"}, "content": {"title", "body"},
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def remove_all_slides(prs: Presentation) -> None:
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        prs.part.drop_rel(sid.rId)
        ids.remove(sid)


def ph_kind(ph) -> str:
    try:
        return str(ph.placeholder_format.type).split(" (")[0].lower().replace(" ", "_")
    except Exception:
        return "unknown"


def layout_caps(layout) -> set[str]:
    caps: set[str] = set()
    name = (layout.name or "").lower()
    for ph in layout.placeholders:
        k = ph_kind(ph)
        if "title" in k:
            caps.add("title")
        if "subtitle" in k:
            caps.add("subtitle")
        if any(x in k for x in ("body", "object", "text")):
            caps.add("body")
        if "picture" in k:
            caps.add("figure")
        if "chart" in k:
            caps.add("chart")
        if "table" in k:
            caps.add("table")
    for token, cap in (("section", "section"), ("comparison", "comparison"), ("two", "two_column"),
                       ("picture", "figure"), ("image", "figure"), ("chart", "chart"),
                       ("table", "table"), ("blank", "blank")):
        if token in name:
            caps.add(cap)
    return caps


def choose_layout(prs: Presentation, role: str, requested: str | None, cache: dict[str, int],
                  block_kinds: list[str] | None = None) -> tuple[Any, dict[str, Any]]:
    block_kinds = block_kinds or []
    # Reuse is safe only for the same semantic role and the same single/multi-block structure.
    structure = ",".join(sorted(set(block_kinds))) or "empty"
    cache_key = f"{role}:{'multi' if len(block_kinds) > 1 else 'single'}:{structure}"
    if not requested and cache_key in cache:
        idx = cache[cache_key]
        return prs.slide_layouts[idx], {"selected_index": idx, "selected": prs.slide_layouts[idx].name,
                                        "role": role, "consistent_role_reuse": True, "fallback": False}
    wanted = (requested or "").lower()
    aliases = ROLE_ALIASES.get(role, ROLE_ALIASES["content"])
    required = ROLE_CAPS.get(role, ROLE_CAPS["content"])
    ranked = []
    for i, layout in enumerate(prs.slide_layouts):
        name = (layout.name or "").lower()
        caps = layout_caps(layout)
        score = 0
        reasons = []
        if wanted:
            if name == wanted:
                score += 150; reasons.append("exact requested name")
            elif wanted in name:
                score += 90; reasons.append("requested token")
        for rank, token in enumerate(aliases):
            if name == token:
                score += 110 - rank * 5; reasons.append(f"role alias exact:{token}")
            elif token in name:
                score += 70 - rank * 3; reasons.append(f"role alias:{token}")
        overlap = required & caps
        score += 22 * len(overlap)
        kinds = set(block_kinds)
        if len(block_kinds) > 1:
            if caps & {"two_column", "comparison"}:
                score += 105; reasons.append("multi-block layout")
            elif "body" in caps:
                score += 45; reasons.append("multi-block body fallback")
            elif caps & {"figure", "chart", "table"}:
                score -= 35
        elif kinds:
            kind = next(iter(kinds))
            wanted_cap = {"figure": "figure", "chart": "chart", "table": "table"}.get(kind, "body")
            if wanted_cap in caps:
                score += 65; reasons.append(f"block capability:{wanted_cap}")
            elif "body" in caps:
                score += 25; reasons.append("generic body capability")
        if overlap:
            reasons.append("capabilities:" + ",".join(sorted(overlap)))
        missing = required - caps
        score -= 12 * len(missing)
        if "title" not in caps and role != "title":
            score -= 20
        ranked.append((score, -i, i, layout, reasons, sorted(caps), sorted(missing)))
    ranked.sort(reverse=True, key=lambda x: (x[0], x[1]))
    score, _, idx, layout, reasons, caps, missing = ranked[0]
    cache[cache_key] = idx
    return layout, {"selected_index": idx, "selected": layout.name, "role": role,
                    "requested": requested, "score": score, "reasons": reasons,
                    "capabilities": caps, "missing_capabilities": missing,
                    "consistent_role_reuse": False, "fallback": score < 35}


def parse_theme(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.startswith("ppt/theme/") and n.endswith(".xml")]
        if not names:
            return {"major": "Aptos Display", "minor": "Aptos", "east_asian": ""}
        root = ET.fromstring(zf.read(sorted(names)[0]))
    fs = root.find(f".//{{{A}}}fontScheme")
    out = {"major": "Aptos Display", "minor": "Aptos", "east_asian": ""}
    if fs is None:
        return out
    for key, tag in (("major", "majorFont"), ("minor", "minorFont")):
        group = fs.find(f"{{{A}}}{tag}")
        if group is None:
            continue
        latin = group.find(f"{{{A}}}latin")
        ea = group.find(f"{{{A}}}ea")
        if latin is not None and latin.attrib.get("typeface"):
            out[key] = latin.attrib["typeface"]
        if ea is not None and ea.attrib.get("typeface"):
            out["east_asian"] = ea.attrib["typeface"]
        if not out["east_asian"]:
            for f in group.findall(f"{{{A}}}font"):
                if f.attrib.get("script") in {"Hans", "Hant", "Jpan", "Hang"}:
                    out["east_asian"] = f.attrib.get("typeface", "")
                    break
    return out


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", text))


def set_east_asian_font(run, typeface: str) -> None:
    if not typeface:
        return
    rpr = run._r.get_or_add_rPr()
    for old in rpr.findall(f"{{{A}}}ea"):
        rpr.remove(old)
    ea = OxmlElement("a:ea")
    ea.set("typeface", typeface)
    rpr.append(ea)


def style_run(run, size: float, theme: dict[str, str], bold: bool = False, title: bool = False,
              color=MSO_THEME_COLOR.TEXT_1) -> None:
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = theme["major" if title else "minor"]
    set_east_asian_font(run, theme.get("east_asian") or theme["minor"])
    try:
        run.font.color.theme_color = color
    except Exception:
        run.font.color.rgb = RGBColor(31, 31, 31)


def text_weight(text: str) -> float:
    return sum(1.0 if has_cjk(ch) else (0.55 if not ch.isspace() else 0.28) for ch in text)


def fit_font(texts: list[str], box_w_in: float, box_h_in: float, preferred: float, minimum: float = MIN_BODY_PT) -> tuple[float, bool, dict[str, Any]]:
    text = "\n".join(texts)
    paragraphs = max(1, len(texts))
    for size in (preferred, 22, 20, 18, 16, 14):
        size = min(size, preferred)
        if size < minimum:
            continue
        chars_per_line = max(5.0, box_w_in * 72 / (size * 0.58))
        lines = paragraphs + sum(max(0, math.ceil(text_weight(t) / chars_per_line) - 1) for t in texts)
        capacity = max(1.0, box_h_in * 72 / (size * 1.25))
        if lines <= capacity:
            return size, False, {"estimated_lines": lines, "line_capacity": round(capacity, 2)}
    size = minimum
    chars_per_line = max(5.0, box_w_in * 72 / (size * 0.58))
    lines = paragraphs + sum(max(0, math.ceil(text_weight(t) / chars_per_line) - 1) for t in texts)
    capacity = max(1.0, box_h_in * 72 / (size * 1.25))
    return size, lines > capacity, {"estimated_lines": lines, "line_capacity": round(capacity, 2)}


def set_text_frame(shape, paragraphs: list[str], theme: dict[str, str], preferred: float = 20,
                   title: bool = False, bullets: bool = False) -> dict[str, Any]:
    tf = shape.text_frame
    tf.clear(); tf.word_wrap = True
    tf.margin_left = Emu(int(0.08 * EMU)); tf.margin_right = Emu(int(0.08 * EMU))
    tf.margin_top = Emu(int(0.05 * EMU)); tf.margin_bottom = Emu(int(0.05 * EMU))
    size, overflow, estimate = fit_font(paragraphs, shape.width / EMU, shape.height / EMU,
                                        preferred, 18 if title else MIN_BODY_PT)
    for i, text in enumerate(paragraphs or [""]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ""
        p.level = 0; p.space_after = Pt(5 if bullets else 2)
        if bullets:
            p.text = "• "
        run = p.add_run(); run.text = text
        style_run(run, size, theme, bold=title, title=title)
    return {"font_pt": size, "estimated_overflow": overflow, **estimate}


def add_title(slide, text: str, theme: dict[str, str], sw: int, sh: int) -> tuple[Any, dict[str, Any]]:
    shape = slide.shapes.title
    if shape is None:
        shape = slide.shapes.add_textbox(int(sw * .055), int(sh * .045), int(sw * .89), int(sh * .105))
        shape.name = "Generated title"
    return shape, set_text_frame(shape, [text], theme, preferred=28, title=True)


def content_rects(slide, sw: int, sh: int, count: int) -> list[tuple[int, int, int, int]]:
    placeholders = []
    for ph in slide.placeholders:
        k = ph_kind(ph)
        is_title = k in {"title", "center_title"}
        if not is_title and "date" not in k and "footer" not in k and "slide_number" not in k:
            placeholders.append((int(ph.left), int(ph.top), int(ph.width), int(ph.height)))
    if placeholders:
        placeholders.sort(key=lambda r: (r[1], r[0]))
        if len(placeholders) >= count:
            return placeholders[:count]
        base = max(placeholders, key=lambda r: r[2] * r[3])
    else:
        base = (int(sw * .06), int(sh * .19), int(sw * .88), int(sh * .70))
    x, y, w, h = base
    if count <= 1:
        return [base]
    if count == 2:
        gap = int(sw * .025); cw = (w - gap) // 2
        return [(x, y, cw, h), (x + cw + gap, y, cw, h)]
    rows = math.ceil(count / 2); gapx = int(sw * .02); gapy = int(sh * .025)
    cw = (w - gapx) // 2; ch = (h - gapy * (rows - 1)) // rows
    return [(x + (i % 2) * (cw + gapx), y + (i // 2) * (ch + gapy), cw, ch) for i in range(count)]


def shape_text_value(shape) -> str:
    if getattr(shape, "has_text_frame", False):
        return "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
    return ""


def math_containers(shape):
    """Keep inline order of text, breaks and native equations. Source objects only."""
    result=[];found=False
    for para in shape.text_frame.paragraphs:
        parts=[]
        for child in para._p:
            if child.tag in ('{%s}r'%A,'{%s}fld'%A):
                parts.append(('text',child.findtext('{%s}t'%A) or ''))
            elif child.tag=='{%s}br'%A:
                parts.append(('break',None))
            elif any(el.tag in ('{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath','{http://schemas.openxmlformats.org/officeDocument/2006/math}oMathPara') for el in child.iter()):
                found=True;parts.append(('formula',deepcopy(child)))
        result.append(parts)
    return result if found else []


def restore_equations(shape,parts,theme,preferred):
    # Reapply target typography on ordinary runs, without converting the
    # equations to images or moving them to the end of the text box.
    labels=[''.join((part if tag=='text' else ' '.join(part.itertext()) if tag=='formula' else chr(10)) for tag,part in line) for line in parts]
    fit=set_text_frame(shape,labels,theme,preferred=preferred)
    fit["math_alternatives"]=[]
    for para,line in zip(shape.text_frame.paragraphs,parts):
        para.clear()
        for tag,value in line:
            if tag=='text':
                run=para.add_run();run.text=value;style_run(run,fit['font_pt'],theme)
            elif tag=='break':para.add_line_break()
            else:
                try:
                    choice,label,warning=equation_pair(value,fit['font_pt'])
                    para._p.append(choice)
                    fit['math_alternatives'].append(label)
                except ValueError as exc:
                    warning=str(exc)
                if warning:fit.setdefault('math_review',[]).append(warning)
    return fit


def chart_title_text(chart) -> str:
    try:
        if chart.has_title:
            return str(chart.chart_title.text_frame.text).strip()
    except Exception:
        pass
    return ""


def axis_title_text(chart, axis_name: str) -> str:
    try:
        axis = getattr(chart, axis_name)
        if axis.has_title:
            return str(axis.axis_title.text_frame.text).strip()
    except Exception:
        pass
    return ""


def source_notes_text(slide) -> str:
    try:
        if getattr(slide, "has_notes_slide", False):
            return str(slide.notes_slide.notes_text_frame.text).strip()
    except Exception:
        pass
    return ""


def source_units(prs: Presentation | None) -> tuple[dict[str, dict[str, Any]], dict[int, list[str]]]:
    units: dict[str, dict[str, Any]] = {}; by_slide: dict[int, list[str]] = {}
    if prs is None:
        return units, by_slide
    for si, slide in enumerate(prs.slides, 1):
        by_slide[si] = []
        for ui, shape in enumerate(slide.shapes, 1):
            uid = f"S{si:03d}-U{ui:03d}"; by_slide[si].append(uid)
            kind = "other"; payload: dict[str, Any] = {}
            if getattr(shape, "has_table", False):
                kind = "table"; payload["rows"] = [[c.text for c in r.cells] for r in shape.table.rows]
                merges = []
                for ri, table_row in enumerate(shape.table.rows):
                    for ci, cell in enumerate(table_row.cells):
                        if getattr(cell, "is_merge_origin", False):
                            merges.append({"row": ri, "col": ci, "row_span": int(cell.span_height), "col_span": int(cell.span_width)})
                if merges: payload["merges"] = merges
            elif getattr(shape, "has_chart", False):
                kind = "chart"; chart = shape.chart
                try:
                    cats = [str(c.label) for c in chart.plots[0].categories]
                except Exception:
                    cats = []
                payload.update({"chart_type": chart.chart_type, "categories": cats,
                                "series": [{"name": str(s.name), "values": list(s.values)} for s in chart.series],
                                "chart_title": chart_title_text(chart),
                                "category_axis_title": axis_title_text(chart, "category_axis"),
                                "value_axis_title": axis_title_text(chart, "value_axis")})
            elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                kind = "figure"; payload.update({"blob": shape.image.blob, "ext": shape.image.ext,
                                                  "crop": [shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom]})
            elif getattr(shape, "has_text_frame", False):
                paras = [p.text for p in shape.text_frame.paragraphs if p.text.strip()]
                maths = math_containers(shape)
                if paras or maths:
                    kind = "text"; payload["paragraphs"] = paras
                    if maths: payload["_math_runs"] = maths
            if kind == "other" and getattr(shape, "is_placeholder", False) and not shape_text_value(shape):
                kind = "nonsemantic"
            elif kind == "other":
                kind = "unsupported"
            units[uid] = {"unit_id": uid, "source_slide": si, "source_shape": ui, "name": shape.name,
                          "kind": kind, "bbox": [int(shape.left), int(shape.top), int(shape.width), int(shape.height)], **payload}
        notes = source_notes_text(slide)
        if notes:
            nid = f"S{si:03d}-N001"; by_slide[si].append(nid)
            units[nid] = {"unit_id": nid, "source_slide": si, "source_shape": 0, "name": "Notes",
                          "kind": "notes", "bbox": [0, 0, 0, 0], "notes": notes}
    return units, by_slide


def auto_blocks(unit_ids: list[str], units: dict[str, dict[str, Any]], title_uid: str | None) -> list[dict[str, Any]]:
    blocks = []
    for uid in unit_ids:
        if uid == title_uid:
            continue
        u = units[uid]
        if u["kind"] in {"nonsemantic", "unsupported", "notes"}:
            continue
        block = {k: v for k, v in u.items() if k not in {"blob", "bbox", "source_shape", "source_slide", "name"}}
        block["source_unit_ids"] = [uid]
        if u["kind"] == "figure":
            block["_image_blob"] = u["blob"]; block["image_ext"] = u["ext"]
        blocks.append(block)
    return blocks


def add_block(slide, block: dict[str, Any], box: tuple[int, int, int, int], theme: dict[str, str], temp: Path) -> tuple[list[str], dict[str, Any]]:
    x, y, w, h = box; kind = block.get("kind", "text")
    mapped = [str(x) for x in block.get("source_unit_ids", [])]
    result: dict[str, Any] = {"kind": kind, "source_unit_ids": mapped, "bbox": [x, y, w, h]}
    if kind == "text":
        paras = block.get("paragraphs") or block.get("bullets") or [str(block.get("text", ""))]
        shape = slide.shapes.add_textbox(x, y, w, h); shape.name = "Adapted text"
        result["fit"] = set_text_frame(shape, [str(t) for t in paras], theme, preferred=float(block.get("preferred_font_pt", 20)), bullets=bool(block.get("bullets")))
        if block.get('_math_runs'):
            result['fit']=restore_equations(shape,block['_math_runs'],theme,float(block.get('preferred_font_pt',20)))
        if result['fit'].get('math_review'):
            result['error']='Manual formula check: '+'; '.join(result['fit']['math_review'])
        if block.get('_formula_review'):
            result['error']='Edited text with inline equations requires a manual position check.'
        result["target_shape"] = shape.name
    elif kind == "table":
        rows = block.get("rows", [])
        if not rows or not any(rows):
            result["error"] = "empty table"
        else:
            cols = max(len(r) for r in rows)
            shape = slide.shapes.add_table(len(rows), cols, x, y, w, h)
            shape.name = "Adapted editable table"
            for ri, row in enumerate(rows):
                for ci in range(cols):
                    text = str(row[ci]) if ci < len(row) else ""
                    cell = shape.table.cell(ri, ci); cell.text = ""
                    run = cell.text_frame.paragraphs[0].add_run(); run.text = text
                    style_run(run, max(MIN_BODY_PT, min(16, 28 - len(rows))), theme, bold=ri == 0)
                    if ri == 0:
                        try:
                            cell.fill.solid(); cell.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
                        except Exception: pass
            for merge in block.get("merges", []):
                try:
                    r0, c0 = int(merge["row"]), int(merge["col"])
                    r1 = r0 + int(merge["row_span"]) - 1; c1 = c0 + int(merge["col_span"]) - 1
                    shape.table.cell(r0, c0).merge(shape.table.cell(r1, c1))
                except Exception as exc:
                    result.setdefault("warnings", []).append(f"table merge not recreated: {exc}")
            result["target_shape"] = shape.name
    elif kind == "chart":
        cats = [str(v) for v in block.get("categories", [])]; series = block.get("series", [])
        if not cats or not series:
            result["error"] = "chart categories/series unavailable"
        else:
            data = ChartData(); data.categories = cats
            for s in series:
                try:
                    vals=[float(v) if v is not None else None for v in s.get('values',[])]
                    if len(vals)!=len(cats) or not all(v is None or math.isfinite(v) for v in vals):
                        raise ValueError('invalid category count or numeric value')
                except (TypeError,ValueError,OverflowError):
                    result['error']='Check category alignment and numeric chart data; use null for a gap.'
                    return [],result
                data.add_series(str(s.get('name','Series')), vals)
            from pptx.enum.chart import XL_CHART_TYPE
            chart_type = block.get("chart_type")
            if isinstance(chart_type, str):
                token = chart_type.strip().split()[0].split("(")[0] if chart_type.strip() else ""
                chart_type = getattr(XL_CHART_TYPE, token, None)
                if chart_type is None:
                    try: chart_type = XL_CHART_TYPE(int(token))
                    except Exception:
                        result['error']='Unresolved chart type; do not silently change it to a column chart.'
                        return [],result
            if chart_type is None:
                chart_type = XL_CHART_TYPE.COLUMN_CLUSTERED
            try:
                shape = slide.shapes.add_chart(chart_type, x, y, w, h, data)
            except (TypeError, ValueError, AttributeError, KeyError, NotImplementedError) as exc:
                result['error']=f'Unsupported editable chart: {exc}'
                return [],result
            shape.name = "Adapted editable chart"
            try:
                shape.chart.has_legend = len(series) > 1
                shape.chart.value_axis.has_major_gridlines = True
            except Exception:
                pass
            chart_title = str(block.get("chart_title") or "").strip()
            if chart_title:
                try:
                    shape.chart.has_title = True
                    shape.chart.chart_title.text_frame.text = chart_title
                except Exception as exc:
                    result.setdefault("warnings", []).append(f"chart title not recreated: {exc}")
            for axis_name, key in (("category_axis", "category_axis_title"), ("value_axis", "value_axis_title")):
                axis_title = str(block.get(key) or "").strip()
                if not axis_title:
                    continue
                try:
                    axis = getattr(shape.chart, axis_name)
                    axis.has_title = True
                    axis.axis_title.text_frame.text = axis_title
                except Exception as exc:
                    result.setdefault("warnings", []).append(f"{key} not recreated: {exc}")
            result["target_shape"] = shape.name
    elif kind == "figure":
        blob = block.get("_image_blob")
        path_value = block.get("path") or block.get("figure_path")
        if blob:
            ip = temp / (hashlib.sha256(blob).hexdigest()[:16] + "." + block.get("image_ext", "png")); ip.write_bytes(blob)
        elif path_value:
            ip = Path(path_value)
        else:
            ip = Path("missing")
        if not ip.is_file():
            result["error"] = f"missing image: {path_value or 'source blob'}"
        else:
            from PIL import Image
            with Image.open(ip) as im: iw, ih = im.size
            crop = block.get("crop")
            crop_vals = [0.0, 0.0, 0.0, 0.0]
            if crop is not None:
                try:
                    if not isinstance(crop,list) or len(crop)!=4:raise ValueError()
                    crop_vals=[float(v) for v in crop]
                    if not all(math.isfinite(v) and -1<=v<=1 for v in crop_vals):raise ValueError()
                    cl,ct,cr,cb=crop_vals
                    if cl+cr>=1 or ct+cb>=1:raise ValueError()
                except (TypeError,ValueError,OverflowError):
                    result['error']='Unusable image crop; inspect source before reuse.'
                    return [],result
            cl,ct,cr,cb=crop_vals
            vw = max(1.0, iw * (1.0 - cl - cr)); vh = max(1.0, ih * (1.0 - ct - cb))
            ratio = min(w / vw, h / vh); pw, ph = max(1, int(vw * ratio)), max(1, int(vh * ratio))
            pic = slide.shapes.add_picture(str(ip), x + (w - pw)//2, y + (h - ph)//2, pw, ph)
            if isinstance(crop, list) and len(crop) == 4:
                pic.crop_left, pic.crop_top, pic.crop_right, pic.crop_bottom = crop_vals
                result["source_crop_preserved"] = True
            pic.name = "Adapted figure (aspect preserved)"; result["target_shape"] = pic.name
            result["aspect_preserved"] = True
    else:
        result["error"] = f"unsupported block kind: {kind}"
    if result.get('warnings'):
        result['error']='; '.join(result['warnings'])
    return mapped, result


def add_notes(slide, row: dict[str, Any], speaker_notes: str | None = None) -> None:
    lines = [str(row.get("speaker_notes", "")).strip() if speaker_notes is None else str(speaker_notes).strip(), "", "PROVENANCE"]
    for src in row.get("sources", []):
        if isinstance(src, dict):
            lines.append(f"- {src.get('id', 'SRC')}: {src.get('locator', '')}")
        else:
            lines.append(f"- {src}")
    lines.append("UNCERTAINTY: " + str(row.get("uncertainty", "none stated")))
    slide.notes_slide.notes_text_frame.text = "\n".join(lines).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True, type=Path)
    ap.add_argument("--plan", required=True, type=Path)
    ap.add_argument("--source-deck", type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--evidence-map", type=Path)
    ap.add_argument("--change-log", type=Path)
    ap.add_argument("--speaker-notes", type=Path)
    ap.add_argument("--preservation-ledger", type=Path)
    ap.add_argument("--run-report", type=Path)
    ap.add_argument("--no-embed-notes", action="store_true",
                    help="Retain complete speaker-notes sidecar but omit PPTX notes parts for incompatible renderers.")
    args = ap.parse_args()

    plan = load_json(args.plan); rows = plan.get("slides", [])
    if not isinstance(rows, list) or not rows:
        raise SystemExit("plan.slides must be a nonempty array")
    target = Presentation(str(args.template)); source = Presentation(str(args.source_deck)) if args.source_deck else None
    units, by_slide = source_units(source)
    omissions = {str(x.get("unit_id")): str(x.get("reason", "")) for x in plan.get("omissions", []) if isinstance(x, dict)}
    omitted_slides = {int(x.get("slide")): str(x.get("reason", "")) for x in plan.get("omit_source_slides", []) if isinstance(x, dict) and x.get("slide")}
    theme = parse_theme(args.template)
    remove_all_slides(target)
    role_cache: dict[str, int] = {}; mapped_units: set[str] = set(); events = []
    evidence = {"schema": "academic-slide-evidence/v2", "deck_id": plan.get("deck_id"), "slides": []}
    notes_rows = []; fit_issues = []; asset_issues = []
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        for out_i, row in enumerate(rows, 1):
            role = str(row.get("role") or row.get("kind") or "content")
            source_slide = int(row["source_slide"]) if row.get("source_slide") else None
            title_uid = None
            if source_slide and source:
                src_slide = source.slides[source_slide - 1]
                if src_slide.shapes.title is not None:
                    for uid in by_slide.get(source_slide, []):
                        if units[uid].get("name") == src_slide.shapes.title.name:
                            title_uid = uid; break
            blocks = row.get("blocks")
            if blocks is None and source_slide:
                blocks = auto_blocks(by_slide.get(source_slide, []), units, title_uid)
            blocks = blocks or []
            block_kinds = [str(b.get("kind") or (units.get(str((b.get("source_unit_ids") or [""])[0]), {}).get("kind", "text"))) for b in blocks]
            layout, decision = choose_layout(target, role, row.get("layout"), role_cache, block_kinds)
            slide = target.slides.add_slide(layout)
            sw, sh = target.slide_width, target.slide_height
            title = str(row.get("title") or (source.slides[source_slide - 1].shapes.title.text if source_slide and source and source.slides[source_slide - 1].shapes.title else f"Slide {out_i}"))
            _, title_fit = add_title(slide, title, theme, sw, sh)
            if title_uid:
                if units[title_uid].get('_math_runs'):
                    asset_issues.append({'slide':out_i,'error':'Title equation requires manual alignment','unit':title_uid})
                else:mapped_units.add(title_uid)
            boxes = content_rects(slide, sw, sh, max(1, len(blocks)))
            block_results = []
            for bi, block in enumerate(blocks):
                block = dict(block)
                block.pop('_math_runs',None)
                # Rehydrate source image/chart/table payload when a block only references one unit.
                refs = [str(x) for x in block.get("source_unit_ids", [])]
                if len(refs) == 1 and refs[0] in units:
                    src = units[refs[0]]
                    if src.get('_math_runs'):
                        if block.get('bullets') or block.get('text') or block.get('paragraphs',src.get('paragraphs'))!=src.get('paragraphs'):
                            block['_formula_review']=True
                        else:block['_math_runs']=src['_math_runs']
                    if src.get('_math_runs') and block.get('kind','text')!='text':
                        asset_issues.append({'slide':out_i,'error':'Formula converted to another content type','unit':refs[0]})
                    for key in ("rows", "merges", "categories", "series", "chart_type", "paragraphs", "crop",
                                "chart_title", "category_axis_title", "value_axis_title"):
                        if key=='paragraphs' and ('text' in block or 'bullets' in block):continue
                        if key not in block and key in src: block[key] = src[key]
                    if src["kind"] == "figure" and "_image_blob" not in block:
                        block["_image_blob"] = src["blob"]; block["image_ext"] = src["ext"]
                    block.setdefault("kind", src["kind"])
                missing_refs=[uid for uid in refs if uid not in units]
                if missing_refs:asset_issues.append({'slide':out_i,'error':'Unknown source units','units':missing_refs})
                if len(refs)>1 and any(units.get(uid,{}).get('_math_runs') for uid in refs):
                    asset_issues.append({'slide':out_i,'error':'Review equations in merged text','units':refs})
                mapped, result = add_block(slide, block, boxes[min(bi, len(boxes)-1)], theme, temp)
                if not result.get('error'):mapped_units.update(uid for uid in mapped if uid in units)
                block_results.append(result)
                if result.get("error"): asset_issues.append({"slide": out_i, **result})
                if result.get("fit", {}).get("estimated_overflow"): fit_issues.append({"slide": out_i, **result})
            plan_notes = str(row.get("speaker_notes", "")).strip()
            notes_uid = f"S{source_slide:03d}-N001" if source_slide else None
            source_notes = ""
            if notes_uid and notes_uid in units and notes_uid not in omissions:
                source_notes = str(units[notes_uid].get("notes", "")).strip()
            combined_notes = plan_notes
            if source_notes:
                if not args.no_embed_notes or args.speaker_notes:mapped_units.add(notes_uid)
                if source_notes not in combined_notes:
                    combined_notes = (plan_notes + "\n\nSOURCE NOTES:\n" + source_notes).strip() if plan_notes else source_notes
            if not args.no_embed_notes:
                add_notes(slide, row, combined_notes)
            decision.update({"event": "slide_created", "output_slide": out_i, "source_slide": source_slide,
                             "notes_embedded": not args.no_embed_notes,
                             "source_notes_preserved": bool(source_notes and notes_uid in mapped_units)})
            events.append(decision)
            slide_ev = {"slide": out_i, "role": role, "title": title, "claim": row.get("claim"),
                        "sources": row.get("sources", []), "uncertainty": row.get("uncertainty", "none stated"),
                        "source_slide": source_slide, "layout": layout.name, "layout_decision": decision,
                        "title_fit": title_fit, "blocks": block_results,
                        "speaker_notes_present": bool(combined_notes.strip())}
            evidence["slides"].append(slide_ev)
            notes_rows.append({"slide": out_i, "title": title, "speaker_notes": combined_notes,
                               "sources": row.get("sources", []), "uncertainty": row.get("uncertainty", "none stated")})

    for s, reason in omitted_slides.items():
        for uid in by_slide.get(s, []): omissions.setdefault(uid, reason)
    ledger_rows = []
    for uid, unit in units.items():
        if uid in mapped_units:
            status, reason = "mapped", ""
        elif uid in omissions and omissions[uid].strip():
            status, reason = "omitted", omissions[uid]
        elif unit["kind"] == "nonsemantic":
            status, reason = "nonsemantic", "empty source placeholder with no content"
        else:
            status, reason = "unmapped", "no target mapping or explicit omission"
        ledger_rows.append({"unit_id": uid, "source_slide": unit["source_slide"], "kind": unit["kind"],
                            "name": unit["name"], "status": status, "reason": reason})
    unmapped = [x for x in ledger_rows if x["status"] == "unmapped"]
    target_masters = {slide.slide_layout.slide_master.name for slide in target.slides}
    target_layouts = {slide.slide_layout.name for slide in target.slides}
    status = "complete"
    if unmapped or fit_issues or asset_issues:
        status = "partial"
    if not target.slides:
        status = "failed"
    report = {
        "schema": "academic-deck-run/v2", "status": status,
        "template": {"path": str(args.template), "sha256": sha256(args.template), "theme_fonts": theme},
        "source_deck": {"path": str(args.source_deck), "sha256": sha256(args.source_deck)} if args.source_deck else None,
        "output": str(args.output), "slide_count": len(target.slides),
        "masters_used": sorted(target_masters), "layouts_used": sorted(target_layouts),
        "content_preservation": {"source_units": len(units), "mapped": len(mapped_units),
                                 "explicitly_omitted": sum(x["status"] == "omitted" for x in ledger_rows),
                                 "nonsemantic": sum(x["status"] == "nonsemantic" for x in ledger_rows),
                                 "unmapped": len(unmapped)},
        "overflow_risks": fit_issues, "asset_issues": asset_issues,
        "limitations": (["Unmapped source units remain; see preservation ledger."] if unmapped else []) +
                       (["Estimated text overflow remains; revise wording/layout."] if fit_issues else []) +
                       (["One or more assets could not be recreated."] if asset_issues else []),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True); target.save(str(args.output))
    report["pptx_sha256"]=sha256(args.output)
    events.insert(0, {"event": "template_loaded", "path": str(args.template), "master_count": len(target.slide_masters),
                      "layout_count": len(target.slide_layouts), "theme_fonts": theme})
    events.append({"event": "deck_saved", "path": str(args.output), "status": status, "slide_count": len(target.slides)})
    outputs = {
        args.evidence_map: evidence, args.change_log: events,
        args.speaker_notes: {"slides": notes_rows},
        args.preservation_ledger: {"schema": "content-preservation-ledger/v1", "units": ledger_rows,
                                   "summary": report["content_preservation"]},
        args.run_report: report,
    }
    for path, payload in outputs.items():
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"status": status, "slides": len(target.slides), "unmapped": len(unmapped),
                      "overflow_risks": len(fit_issues), "asset_issues": len(asset_issues)}, ensure_ascii=False))
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
