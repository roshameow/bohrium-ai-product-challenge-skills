#!/usr/bin/env python3
"""Inventory target-template semantics, theme tokens, and optional source-deck content."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER

EMU = 914400
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def rect(shape) -> dict[str, float]:
    return {k: round(float(getattr(shape, k)) / EMU, 4) for k in ("left", "top", "width", "height")}


def placeholder_kind(ph) -> str:
    try:
        return str(ph.placeholder_format.type).split(" (")[0].lower().replace(" ", "_")
    except Exception:
        return "unknown"


def layout_capabilities(layout) -> list[str]:
    caps: set[str] = set()
    for ph in layout.placeholders:
        kind = placeholder_kind(ph)
        if "title" in kind:
            caps.add("title")
        if any(x in kind for x in ("body", "object", "text")):
            caps.add("body")
        if "picture" in kind:
            caps.add("figure")
        if "chart" in kind:
            caps.add("chart")
        if "table" in kind:
            caps.add("table")
        if "subtitle" in kind:
            caps.add("subtitle")
    name = (layout.name or "").lower()
    for token, cap in (("title", "title"), ("section", "section"), ("comparison", "comparison"),
                       ("two", "two_column"), ("picture", "figure"), ("chart", "chart"),
                       ("table", "table"), ("blank", "blank")):
        if token in name:
            caps.add(cap)
    return sorted(caps)


def parse_theme(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as zf:
        names = sorted(n for n in zf.namelist() if n.startswith("ppt/theme/") and n.endswith(".xml"))
        if not names:
            return {"parts": [], "colors": {}, "fonts": {}}
        root = ET.fromstring(zf.read(names[0]))
    colors: dict[str, str] = {}
    scheme = root.find(f".//{{{A}}}clrScheme")
    if scheme is not None:
        for child in list(scheme):
            if not list(child):
                continue
            value = list(child)[0].attrib.get("val") or list(child)[0].attrib.get("lastClr")
            if value:
                colors[child.tag.rsplit("}", 1)[-1]] = value
    fonts: dict[str, Any] = {}
    fs = root.find(f".//{{{A}}}fontScheme")
    if fs is not None:
        for group_name in ("majorFont", "minorFont"):
            group = fs.find(f"{{{A}}}{group_name}")
            if group is None:
                continue
            row: dict[str, Any] = {}
            for tag in ("latin", "ea", "cs"):
                node = group.find(f"{{{A}}}{tag}")
                row[tag] = node.attrib.get("typeface", "") if node is not None else ""
            row["script_fallbacks"] = {
                n.attrib.get("script", ""): n.attrib.get("typeface", "")
                for n in group.findall(f"{{{A}}}font")
            }
            fonts[group_name] = row
    return {"parts": names, "colors": colors, "fonts": fonts}


def installed_fonts() -> list[str]:
    names: set[str] = set()
    try:
        proc = subprocess.run(["fc-list", ":", "family"], text=True, capture_output=True, timeout=8)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                names.update(x.strip() for x in line.split(",") if x.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    for root in (Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"):
        if root.is_dir():
            for p in root.rglob("*"):
                if p.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                    names.add(p.stem)
    return sorted(names, key=str.casefold)


def shape_text(shape) -> str:
    if getattr(shape, "has_text_frame", False):
        return "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
    return ""


def shape_kind(shape) -> str:
    if getattr(shape, "is_placeholder", False):
        return "placeholder:" + placeholder_kind(shape)
    if getattr(shape, "has_table", False):
        return "table"
    if getattr(shape, "has_chart", False):
        return "chart"
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        return "picture"
    if getattr(shape, "has_text_frame", False):
        return "text"
    return str(shape.shape_type).split(" (")[0].lower().replace(" ", "_")


def infer_role(title: str, text: str, counts: dict[str, int], index: int, total: int) -> str:
    s = f"{title}\n{text}".lower()
    tests = [
        ("title", index == 1 or any(x in s for x in ("title", "报告题目", "汇报题目"))),
        ("agenda", any(x in s for x in ("agenda", "outline", "目录", "提纲"))),
        ("methods", any(x in s for x in ("method", "workflow", "方法", "流程", "materials"))),
        ("limitations", any(x in s for x in ("limitation", "caveat", "局限", "限制"))),
        ("conclusion", index == total or any(x in s for x in ("conclusion", "summary", "结论", "总结"))),
        ("comparison", any(x in s for x in ("versus", " vs ", "comparison", "对比", "比较"))),
        ("results_chart", counts.get("chart", 0) > 0),
        ("results_table", counts.get("table", 0) > 0),
        ("results_figure", counts.get("picture", 0) > 0),
    ]
    for role, matched in tests:
        if matched:
            return role
    return "content"


def source_inventory(path: Path) -> dict[str, Any]:
    prs = Presentation(str(path))
    slides = []
    for i, slide in enumerate(prs.slides, 1):
        rows = []
        counts: dict[str, int] = {}
        all_text: list[str] = []
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        for j, shape in enumerate(slide.shapes, 1):
            kind = shape_kind(shape)
            base = kind.split(":", 1)[0]
            counts[base] = counts.get(base, 0) + 1
            txt = shape_text(shape)
            if txt:
                all_text.append(txt)
            row: dict[str, Any] = {
                "unit_id": f"S{i:03d}-U{j:03d}", "name": shape.name, "kind": kind,
                "bbox_inches": rect(shape), "text": txt,
            }
            if getattr(shape, "has_table", False):
                row["table"] = [[cell.text for cell in r.cells] for r in shape.table.rows]
                row["table_merges"] = [
                    {"row": ri, "col": ci, "row_span": int(cell.span_height), "col_span": int(cell.span_width)}
                    for ri, tr in enumerate(shape.table.rows) for ci, cell in enumerate(tr.cells)
                    if getattr(cell, "is_merge_origin", False)
                ]
            if getattr(shape, "has_chart", False):
                chart = shape.chart
                row["chart"] = {
                    "chart_type": str(chart.chart_type),
                    "series": [{"name": str(s.name), "values": list(s.values)} for s in chart.series],
                    "categories": [str(c.label) for c in chart.plots[0].categories] if chart.plots else [],
                }
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                row["image_sha256"] = hashlib.sha256(shape.image.blob).hexdigest()
                row["image_ext"] = shape.image.ext
            rows.append(row)
        slides.append({
            "slide": i, "layout": slide.slide_layout.name,
            "master": slide.slide_layout.slide_master.name,
            "title": title, "role": infer_role(title, "\n".join(all_text), counts, i, len(prs.slides)),
            "shape_counts": counts, "units": rows,
            "notes": slide.notes_slide.notes_text_frame.text.strip(),
        })
    return {"path": str(path), "sha256": sha256(path), "slide_count": len(prs.slides), "slides": slides}


def template_inventory(path: Path) -> dict[str, Any]:
    prs = Presentation(str(path))
    layouts = []
    for i, layout in enumerate(prs.slide_layouts):
        phs = [{
            "idx": ph.placeholder_format.idx, "type": placeholder_kind(ph), "name": ph.name,
            "bbox_inches": rect(ph),
        } for ph in layout.placeholders]
        layouts.append({
            "index": i, "name": layout.name, "master": layout.slide_master.name,
            "capabilities": layout_capabilities(layout), "placeholders": phs,
        })
    return {
        "path": str(path), "sha256": sha256(path),
        "slide_size_inches": [round(prs.slide_width / EMU, 4), round(prs.slide_height / EMU, 4)],
        "starter_slide_count": len(prs.slides), "master_count": len(prs.slide_masters),
        "layout_count": len(prs.slide_layouts), "theme": parse_theme(path), "layouts": layouts,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("template", type=Path)
    ap.add_argument("--source-deck", type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--include-installed-fonts", action="store_true")
    args = ap.parse_args()
    report: dict[str, Any] = {"schema": "academic-deck-inventory/v2", "template": template_inventory(args.template)}
    if args.source_deck:
        report["source_deck"] = source_inventory(args.source_deck)
    if args.include_installed_fonts:
        report["installed_fonts"] = installed_fonts()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "layouts": report["template"]["layout_count"],
                      "source_slides": report.get("source_deck", {}).get("slide_count", 0)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
