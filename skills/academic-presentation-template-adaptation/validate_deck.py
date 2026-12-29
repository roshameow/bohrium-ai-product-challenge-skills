#!/usr/bin/env python3
"""Validate presentation structure, inheritance, preservation, geometry, fonts, and renders."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import posixpath
from xml.etree import ElementTree as ET
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat
from pptx import Presentation

EMU = 914400


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def installed_fonts() -> set[str]:
    names: set[str] = set()
    try:
        p = subprocess.run(["fc-list", ":", "family"], text=True, capture_output=True, timeout=8)
        if p.returncode == 0:
            for line in p.stdout.splitlines(): names.update(x.strip().casefold() for x in line.split(",") if x.strip())
    except Exception:
        pass
    for root in (Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home()/"Library/Fonts"):
        if root.is_dir():
            for p in root.rglob("*"):
                if p.suffix.lower() in {".ttf", ".otf", ".ttc"}: names.add(p.stem.casefold())
    return names


def shape_text(shape) -> str:
    if getattr(shape, "has_text_frame", False):
        return "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
    return ""


def visible(shape) -> bool:
    return bool(shape_text(shape) or getattr(shape, "has_table", False) or getattr(shape, "has_chart", False) or str(shape.shape_type).startswith("PICTURE"))


def bbox(shape) -> tuple[int, int, int, int]:
    return int(shape.left), int(shape.top), int(shape.left + shape.width), int(shape.top + shape.height)


def intersection(a, b) -> int:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1]); x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return max(0, x2-x1) * max(0, y2-y1)


def area(a) -> int:
    return max(0, a[2]-a[0]) * max(0, a[3]-a[1])


def font_info(shape) -> tuple[list[float], list[str]]:
    sizes: list[float] = []; names: list[str] = []
    if not getattr(shape, "has_text_frame", False): return sizes, names
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            if r.font.size is not None: sizes.append(round(r.font.size.pt, 2))
            if r.font.name: names.append(r.font.name)
    return sizes, names


def estimate_overflow(shape) -> dict[str, Any] | None:
    text = shape_text(shape)
    if not text or not getattr(shape, "has_text_frame", False): return None
    sizes, _ = font_info(shape); size = min(sizes) if sizes else 18.0
    width, height = shape.width/EMU, shape.height/EMU
    weight = sum(1.0 if "\u3400" <= c <= "\u9fff" else (0.55 if not c.isspace() else 0.28) for c in text)
    paragraphs = max(1, text.count("\n") + 1)
    per_line = max(5.0, width * 72 / (size * .58))
    lines = paragraphs + max(0, math.ceil(weight/per_line)-1)
    capacity = max(1.0, height * 72/(size*1.25))
    return {"estimated_lines": lines, "capacity": round(capacity, 2), "overflow": lines > capacity,
            "font_pt": size, "box_inches": [round(width, 3), round(height, 3)]}


def part_hashes(path: Path, prefix: str) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {n: hashlib.sha256(zf.read(n)).hexdigest() for n in zf.namelist() if n.startswith(prefix) and n.endswith(".xml")}


def notes_theme_extras(path, extra):
    """Only an added, actually referenced notes-master theme is expected."""
    if not extra:return True
    refs={n:set() for n in extra};active=set()
    with zipfile.ZipFile(path) as z:
        names=set(z.namelist())
        for rel in names:
            if not rel.endswith('.rels') or '/_rels/' not in rel:continue
            base,leaf=rel.rsplit('/_rels/',1);owner=base+'/'+leaf[:-5]
            for entry in ET.fromstring(z.read(rel)):
                if entry.get('TargetMode')=='External':continue
                target=posixpath.normpath(posixpath.join(base,entry.get('Target',''))).lstrip('/')
                if owner=='ppt/presentation.xml' and entry.get('Type','').endswith('/notesMaster') and target in names and target.startswith('ppt/notesMasters/'):
                    active.add(target)
                if target in refs:
                    if not entry.get('Type','').endswith('/theme'):return False
                    refs[target].add(owner)
    return all(owners and owners<=active for owners in refs.values())


def page_count(pdf: Path) -> int | None:
    try:
        import fitz
        return len(fitz.open(pdf))
    except Exception:
        pass
    try:
        p = subprocess.run(["pdfinfo", str(pdf)], text=True, capture_output=True, timeout=10)
        m = re.search(r"^Pages:\s+(\d+)", p.stdout, re.M)
        if m: return int(m.group(1))
    except Exception:
        pass
    # Simple fallback for ordinary PDFs; conservative and not a parser.
    try:
        data = pdf.read_bytes()
        return len(re.findall(rb"/Type\s*/Page\b", data)) or None
    except OSError:
        return None


def validate(args) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    prs = Presentation(str(args.pptx)); sw, sh = prs.slide_width, prs.slide_height
    blocking: list[dict[str, Any]] = []; warnings: list[dict[str, Any]] = []
    fonts = installed_fonts(); slide_rows = []; roles: dict[str, set[str]] = {}
    evidence = json.loads(args.evidence_map.read_text(encoding="utf-8")) if args.evidence_map and args.evidence_map.is_file() else None
    evidence_rows = evidence.get("slides", []) if isinstance(evidence, dict) else []
    for si, slide in enumerate(prs.slides, 1):
        out = []; tiny = []; overflow = []; collisions = []; vis = []
        for shape in slide.shapes:
            bb = bbox(shape)
            if bb[0] < -1000 or bb[1] < -1000 or bb[2] > sw+1000 or bb[3] > sh+1000:
                out.append(shape.name)
            sizes, names = font_info(shape)
            if sizes and min(sizes) < 10 and "caption" not in shape.name.lower() and "evidence" not in shape.name.lower():
                tiny.append({"shape": shape.name, "min_pt": min(sizes)})
            est = estimate_overflow(shape)
            if est and est["overflow"]: overflow.append({"shape": shape.name, **est})
            for name in names:
                if fonts and name.casefold() not in fonts:
                    warnings.append({"slide": si, "type": "font_not_discovered", "shape": shape.name, "font": name})
            if visible(shape): vis.append(shape)
        for i in range(len(vis)):
            for j in range(i+1, len(vis)):
                a, b = bbox(vis[i]), bbox(vis[j]); inter = intersection(a, b)
                if not inter: continue
                ratio = inter / max(1, min(area(a), area(b)))
                # Small title/body edge contacts and text layered on a picture caption are tolerable; substantial overlap is not.
                if ratio >= .12:
                    collisions.append({"a": vis[i].name, "b": vis[j].name, "overlap_of_smaller": round(ratio, 3)})
        if out: blocking.append({"slide": si, "type": "out_of_bounds", "shapes": out})
        if overflow: blocking.append({"slide": si, "type": "estimated_text_overflow", "shapes": overflow})
        if collisions: blocking.append({"slide": si, "type": "shape_collision", "pairs": collisions})
        if tiny: warnings.append({"slide": si, "type": "tiny_text", "shapes": tiny})
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        role = evidence_rows[si-1].get("role") if si <= len(evidence_rows) else None
        if role: roles.setdefault(role, set()).add(slide.slide_layout.name)
        slide_rows.append({"slide": si, "title": title, "layout": slide.slide_layout.name,
                           "master": slide.slide_layout.slide_master.name, "visible_shapes": len(vis),
                           "out_of_bounds": out, "overflow": overflow, "collisions": collisions})
    inconsistent = {k: sorted(v) for k, v in roles.items() if len(v) > 1}
    if inconsistent: warnings.append({"type": "role_layout_inconsistency", "roles": inconsistent})
    if evidence is None:
        blocking.append({"type": "missing_evidence_map"})
    elif len(evidence_rows) != len(prs.slides):
        blocking.append({"type": "evidence_slide_count_mismatch", "evidence": len(evidence_rows), "slides": len(prs.slides)})
    else:
        for i, row in enumerate(evidence_rows, 1):
            refs=row.get('sources')
            if not isinstance(refs,list) or not refs or not all(isinstance(src,dict) and str(src.get('locator') or '').strip() for src in refs):
                blocking.append({'slide':i,'type':'no_source_locator'})
            if row.get('slide')!=i or not str(row.get('claim') or '').strip():
                blocking.append({'slide':i,'type':'missing_claim_or_wrong_slide'})
            if not row.get("speaker_notes_present"):
                blocking.append({"slide": i, "type": "missing_speaker_notes"})
    inheritance: dict[str, Any] = {}
    if args.template and args.template.is_file():
        t_themes = part_hashes(args.template, "ppt/theme/"); o_themes = part_hashes(args.pptx, "ppt/theme/")
        t_masters = part_hashes(args.template, "ppt/slideMasters/"); o_masters = part_hashes(args.pptx, "ppt/slideMasters/")
        # Notes masters legitimately add an extra theme part; every template theme/master must remain byte-identical.
        theme_preserved = all(o_themes.get(k) == v for k, v in t_themes.items())
        theme_preserved = theme_preserved and notes_theme_extras(args.pptx,set(o_themes)-set(t_themes))
        master_preserved = t_masters==o_masters
        inheritance = {"theme_parts_identical": t_themes==o_themes, "template_themes_preserved": theme_preserved, "master_parts_identical": master_preserved,
                       "template_theme_hashes": t_themes, "output_theme_hashes": o_themes,
                       "extra_output_theme_parts": sorted(set(o_themes) - set(t_themes))}
        if not theme_preserved: blocking.append({"type": "template_theme_changed"})
        if not master_preserved: blocking.append({"type": "template_master_changed"})
    preservation = None
    if args.preservation_ledger and args.preservation_ledger.is_file():
        preservation = json.loads(args.preservation_ledger.read_text(encoding="utf-8"))
        unmapped = [x for x in preservation.get("units", []) if x.get("status") == "unmapped"]
        bad_omits = [x for x in preservation.get("units", []) if x.get("status") == "omitted" and not str(x.get("reason", "")).strip()]
        if unmapped: blocking.append({"type": "unmapped_source_content", "count": len(unmapped), "units": [x.get("unit_id") for x in unmapped]})
        if bad_omits: blocking.append({"type": "unreasoned_omission", "units": [x.get("unit_id") for x in bad_omits]})
    elif args.source_deck:
        blocking.append({"type": "missing_preservation_ledger"})
    notes = None
    if args.speaker_notes and args.speaker_notes.is_file():
        notes = json.loads(args.speaker_notes.read_text(encoding="utf-8"))
        nr = notes.get("slides", []) if isinstance(notes, dict) else []
        covered = sum(bool(str(x.get("speaker_notes", "")).strip()) for x in nr if isinstance(x, dict))
        if len(nr) != len(prs.slides) or covered != len(prs.slides):
            blocking.append({"type": "speaker_notes_sidecar_mismatch", "entries": len(nr), "covered": covered})
    png_rows = []
    if args.png_dir and args.png_dir.is_dir():
        for p in sorted(args.png_dir.glob("*.png")):
            with Image.open(p) as im:
                stat = ImageStat.Stat(im.convert("L")); stddev = stat.stddev[0]
                png_rows.append({"path": str(p), "sha256": sha256(p), "size": [im.width, im.height], "luma_stddev": round(stddev, 3)})
                if stddev < 1.0: blocking.append({"type": "near_blank_render", "path": str(p), "luma_stddev": stddev})
        if len(png_rows) != len(prs.slides): blocking.append({"type": "png_count_mismatch", "pngs": len(png_rows), "slides": len(prs.slides)})
    else:
        blocking.append({"type": "missing_png_previews"})
    pdf_row = None
    if args.pdf and args.pdf.is_file():
        pages = page_count(args.pdf); pdf_row = {"path": str(args.pdf), "sha256": sha256(args.pdf), "page_count": pages}
        if pages is not None and pages != len(prs.slides): blocking.append({"type": "pdf_page_mismatch", "pages": pages, "slides": len(prs.slides)})
        if pages is None: warnings.append({"type": "pdf_page_count_unavailable"})
    else:
        blocking.append({"type": "missing_pdf"})
    report = {
        "schema": "academic-deck-validation/v2", "pptx": {"path": str(args.pptx), "sha256": sha256(args.pptx),
        "slide_count": len(prs.slides), "slide_size_inches": [round(sw/EMU, 4), round(sh/EMU, 4)], "slides": slide_rows},
        "inheritance": inheritance, "preservation_summary": preservation.get("summary") if isinstance(preservation, dict) else None,
        "pdf": pdf_row, "png_previews": png_rows, "warnings": warnings,
    }
    return report, blocking, warnings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pptx", required=True, type=Path); ap.add_argument("--template", type=Path)
    ap.add_argument("--source-deck", type=Path); ap.add_argument("--pdf", type=Path); ap.add_argument("--png-dir", type=Path)
    ap.add_argument("--speaker-notes", type=Path); ap.add_argument("--evidence-map", type=Path)
    ap.add_argument("--preservation-ledger", type=Path); ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    report, blocking, _ = validate(args); report["blocking_issues"] = blocking; report["status"] = "pass" if not blocking else "fail"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "blocking_issues": len(blocking)}, ensure_ascii=False))
    return 0 if not blocking else 2


if __name__ == "__main__":
    raise SystemExit(main())
