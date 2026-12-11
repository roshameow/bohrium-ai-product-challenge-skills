#!/usr/bin/env python3
"""Validate inheritance, preservation, geometry, notes, provenance, and renders."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

EMU = 914400


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()


def read_json(path: Path | None) -> Any:
    if path and path.is_file():
        try: return json.loads(path.read_text(encoding="utf-8"))
        except Exception: return None
    return None


def installed_fonts() -> set[str]:
    names: set[str] = set()
    try:
        proc = subprocess.run(["fc-list", ":", "family"], text=True, capture_output=True, timeout=8)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines(): names.update(x.strip().casefold() for x in line.split(",") if x.strip())
    except Exception: pass
    for root in (Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home()/"Library/Fonts"):
        if root.is_dir():
            for path in root.rglob("*"):
                if path.suffix.lower() in {".ttf", ".otf", ".ttc"}: names.add(path.stem.casefold())
    return names


def shape_text(shape) -> str:
    return "\n".join(p.text for p in shape.text_frame.paragraphs).strip() if getattr(shape, "has_text_frame", False) else ""


def visible(shape) -> bool:
    return bool(shape_text(shape) or getattr(shape, "has_table", False) or getattr(shape, "has_chart", False)
                or shape.shape_type in {MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.GROUP})


def bbox(shape) -> tuple[int, int, int, int]:
    return int(shape.left), int(shape.top), int(shape.left+shape.width), int(shape.top+shape.height)


def intersection(a, b) -> int:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1]); x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return max(0, x2-x1) * max(0, y2-y1)


def area(box) -> int:
    return max(0, box[2]-box[0]) * max(0, box[3]-box[1])


def font_info(shape) -> tuple[list[float], list[str]]:
    sizes: list[float] = []; names: list[str] = []
    if not getattr(shape, "has_text_frame", False): return sizes, names
    for paragraph in shape.text_frame.paragraphs:
        for run in paragraph.runs:
            if run.font.size is not None: sizes.append(round(run.font.size.pt, 2))
            if run.font.name: names.append(run.font.name)
    return sizes, names


def estimate_overflow(shape) -> dict[str, Any] | None:
    text = shape_text(shape)
    if not text or not getattr(shape, "has_text_frame", False): return None
    sizes, _ = font_info(shape); size = min(sizes) if sizes else 18.0; width, height = shape.width/EMU, shape.height/EMU
    weight = sum(1.0 if "\u3400" <= c <= "\u9fff" else (.55 if not c.isspace() else .28) for c in text)
    paragraphs = max(1, text.count("\n")+1); per_line = max(5.0, width*72/(size*.58))
    lines = paragraphs + max(0, math.ceil(weight/per_line)-1); capacity = max(1.0, height*72/(size*1.25))
    return {"estimated_lines": lines, "capacity": round(capacity, 2), "overflow": lines > capacity,
            "font_pt": size, "box_inches": [round(width,3), round(height,3)]}


def part_hashes(path: Path, prefix: str) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {name: hashlib.sha256(zf.read(name)).hexdigest() for name in zf.namelist() if name.startswith(prefix) and name.endswith(".xml")}


def page_count(pdf: Path) -> int | None:
    try:
        import fitz
        doc = fitz.open(pdf); count = len(doc); doc.close(); return count
    except Exception: pass
    try:
        proc = subprocess.run(["pdfinfo", str(pdf)], text=True, capture_output=True, timeout=10)
        match = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.M)
        if match: return int(match.group(1))
    except Exception: pass
    try: return len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())) or None
    except OSError: return None


def template_layout_pairs(path: Path) -> set[tuple[str, str]]:
    prs = Presentation(str(path)); return {(master.name, layout.name) for master in prs.slide_masters for layout in master.slide_layouts}


def validate(args) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    prs = Presentation(str(args.pptx)); sw, sh = prs.slide_width, prs.slide_height
    blocking: list[dict[str, Any]] = []; warnings: list[dict[str, Any]] = []; suggestions: list[dict[str, Any]] = []
    fonts = installed_fonts(); slide_rows = []; roles: dict[str, set[str]] = {}; evidence = read_json(args.evidence_map)
    evidence_rows = evidence.get("slides", []) if isinstance(evidence, dict) else []
    template_pairs = template_layout_pairs(args.template) if args.template and args.template.is_file() else set()
    for si, slide in enumerate(prs.slides, 1):
        out = []; tiny = []; overflow = []; collisions = []; vis = []
        pair = (slide.slide_layout.slide_master.name, slide.slide_layout.name)
        if template_pairs and pair not in template_pairs: blocking.append({"slide": si, "type": "layout_not_from_target_template", "master_layout": pair})
        for shape in slide.shapes:
            box = bbox(shape)
            if box[0] < -1000 or box[1] < -1000 or box[2] > sw+1000 or box[3] > sh+1000: out.append(shape.name)
            sizes, names = font_info(shape)
            if sizes and min(sizes) < 10 and "caption" not in shape.name.lower() and "evidence" not in shape.name.lower(): tiny.append({"shape": shape.name, "min_pt": min(sizes)})
            est = estimate_overflow(shape)
            if est and est["overflow"]: overflow.append({"shape": shape.name, **est})
            for name in names:
                if fonts and name.casefold() not in fonts: warnings.append({"slide": si, "type": "font_not_discovered", "shape": shape.name, "font": name})
            if visible(shape): vis.append(shape)
        for i in range(len(vis)):
            for j in range(i+1, len(vis)):
                a, b = bbox(vis[i]), bbox(vis[j]); inter = intersection(a, b)
                if not inter: continue
                ratio = inter/max(1, min(area(a), area(b)))
                if ratio >= .12: collisions.append({"a": vis[i].name, "b": vis[j].name, "overlap_of_smaller": round(ratio,3)})
        if out:
            blocking.append({"slide": si, "type": "out_of_bounds", "shapes": out}); suggestions.append({"slide": si, "action": "move_or_resize_within_content_placeholder"})
        if overflow:
            blocking.append({"slide": si, "type": "estimated_text_overflow", "shapes": overflow}); suggestions.append({"slide": si, "action": "shorten_or_reflow_at_14pt_minimum_then_rerender"})
        if collisions:
            blocking.append({"slide": si, "type": "shape_collision", "pairs": collisions}); suggestions.append({"slide": si, "action": "select_alternate_layout_or_nonoverlapping_grid"})
        if tiny: warnings.append({"slide": si, "type": "tiny_text", "shapes": tiny})
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        role = evidence_rows[si-1].get("role") if si <= len(evidence_rows) else None
        if role: roles.setdefault(role, set()).add("/".join(pair))
        slide_rows.append({"slide": si, "title": title, "layout": pair[1], "master": pair[0], "visible_shapes": len(vis),
                           "out_of_bounds": out, "overflow": overflow, "collisions": collisions})
    inconsistent = {key: sorted(value) for key, value in roles.items() if len(value)>1}
    if inconsistent: warnings.append({"type": "role_layout_inconsistency", "roles": inconsistent})
    if evidence is None: blocking.append({"type": "missing_evidence_map"})
    elif len(evidence_rows) != len(prs.slides): blocking.append({"type": "evidence_slide_count_mismatch", "evidence": len(evidence_rows), "slides": len(prs.slides)})
    else:
        for i, row in enumerate(evidence_rows, 1):
            if not row.get("sources"): warnings.append({"slide": i, "type": "no_source_locator"})
            if not row.get("speaker_notes_present"): blocking.append({"slide": i, "type": "missing_speaker_notes"})
            for block in row.get("blocks", []):
                if block.get("fallback_type") and not block.get("allow_raster_fallback"):
                    blocking.append({"slide": i, "type": "unapproved_editability_loss", "fallback_type": block.get("fallback_type"), "units": block.get("source_unit_ids")})
                if block.get("kind") == "figure" and block.get("target_shape") and not block.get("asset_provenance"):
                    blocking.append({"slide": i, "type": "missing_figure_asset_provenance", "shape": block.get("target_shape")})
    inheritance: dict[str, Any] = {}
    if args.template and args.template.is_file():
        template_themes = part_hashes(args.template, "ppt/theme/"); output_themes = part_hashes(args.pptx, "ppt/theme/")
        template_masters = part_hashes(args.template, "ppt/slideMasters/"); output_masters = part_hashes(args.pptx, "ppt/slideMasters/")
        inheritance = {"theme_parts_identical": template_themes == output_themes, "master_parts_identical": template_masters == output_masters,
                       "template_theme_hashes": template_themes, "output_theme_hashes": output_themes,
                       "template_master_count": len(template_masters), "output_master_count": len(output_masters)}
        if template_themes != output_themes: blocking.append({"type": "template_theme_changed"})
        if template_masters != output_masters: blocking.append({"type": "template_master_changed"})
    preservation = read_json(args.preservation_ledger)
    if isinstance(preservation, dict):
        units = preservation.get("units", []); unmapped = [x for x in units if x.get("status") == "unmapped"]
        bad_omits = [x for x in units if x.get("status") == "omitted" and not str(x.get("reason", "")).strip()]
        mapped_assets_without_provenance = [x for x in units if x.get("status") == "mapped" and x.get("kind") in {"figure", "chart"} and not x.get("provenance")]
        unmapped_notes = [x for x in units if x.get("kind") == "speaker_notes" and x.get("status") == "unmapped"]
        if unmapped: blocking.append({"type": "unmapped_source_content", "count": len(unmapped), "units": [x.get("unit_id") for x in unmapped]})
        if bad_omits: blocking.append({"type": "unreasoned_omission", "units": [x.get("unit_id") for x in bad_omits]})
        if mapped_assets_without_provenance: blocking.append({"type": "mapped_asset_missing_provenance", "units": [x.get("unit_id") for x in mapped_assets_without_provenance]})
        if unmapped_notes: blocking.append({"type": "source_notes_not_preserved", "units": [x.get("unit_id") for x in unmapped_notes]})
    elif args.source_deck: blocking.append({"type": "missing_preservation_ledger"})
    notes = read_json(args.speaker_notes)
    if isinstance(notes, dict):
        rows = notes.get("slides", []); covered = sum(bool(str(x.get("speaker_notes", "")).strip()) for x in rows if isinstance(x, dict))
        if len(rows) != len(prs.slides) or covered != len(prs.slides): blocking.append({"type": "speaker_notes_sidecar_mismatch", "entries": len(rows), "covered": covered})
    else: blocking.append({"type": "missing_speaker_notes_sidecar"})
    png_rows = []
    if args.png_dir and args.png_dir.is_dir():
        for path in sorted(args.png_dir.glob("*.png")):
            with Image.open(path) as image:
                stat = ImageStat.Stat(image.convert("L")); stddev = stat.stddev[0]
                png_rows.append({"path": str(path), "sha256": sha256(path), "size": [image.width, image.height], "luma_stddev": round(stddev,3)})
                if stddev < 1.0: blocking.append({"type": "near_blank_render", "path": str(path), "luma_stddev": stddev})
        if len(png_rows) != len(prs.slides): blocking.append({"type": "png_count_mismatch", "pngs": len(png_rows), "slides": len(prs.slides)})
    else: blocking.append({"type": "missing_png_previews"})
    pdf_row = None
    if args.pdf and args.pdf.is_file():
        pages = page_count(args.pdf); pdf_row = {"path": str(args.pdf), "sha256": sha256(args.pdf), "page_count": pages}
        if pages is not None and pages != len(prs.slides): blocking.append({"type": "pdf_page_mismatch", "pages": pages, "slides": len(prs.slides)})
        if pages is None: warnings.append({"type": "pdf_page_count_unavailable"})
    else: blocking.append({"type": "missing_pdf"})
    render_manifest = read_json(args.render_manifest)
    if isinstance(render_manifest, dict) and render_manifest.get("status") != "complete":
        blocking.append({"type": "render_manifest_partial", "missing_dependencies": render_manifest.get("missing_dependencies", []), "limitations": render_manifest.get("limitations", [])})
    report = {"schema": "academic-deck-validation/v3", "pptx": {"path": str(args.pptx), "sha256": sha256(args.pptx),
              "slide_count": len(prs.slides), "slide_size_inches": [round(sw/EMU,4), round(sh/EMU,4)], "slides": slide_rows},
              "inheritance": inheritance, "preservation_summary": preservation.get("summary") if isinstance(preservation, dict) else None,
              "pdf": pdf_row, "png_previews": png_rows, "warnings": warnings, "repair_suggestions": suggestions}
    return report, blocking, warnings


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--pptx", required=True, type=Path); ap.add_argument("--template", type=Path)
    ap.add_argument("--source-deck", type=Path); ap.add_argument("--pdf", type=Path); ap.add_argument("--png-dir", type=Path)
    ap.add_argument("--speaker-notes", type=Path); ap.add_argument("--evidence-map", type=Path); ap.add_argument("--preservation-ledger", type=Path)
    ap.add_argument("--render-manifest", type=Path); ap.add_argument("--output", required=True, type=Path); args = ap.parse_args()
    report, blocking, _ = validate(args); report["blocking_issues"] = blocking; report["status"] = "pass" if not blocking else "fail"
    args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "blocking_issues": len(blocking), "repair_suggestions": len(report["repair_suggestions"])}, ensure_ascii=False))
    return 0 if not blocking else 2


if __name__ == "__main__":
    raise SystemExit(main())
