#!/usr/bin/env python3
"""Locate figure/table regions in the source PDF and rasterise them into the deck.

Technique (deterministic, no third-party PDF library):
  1. `pdftotext -bbox-layout` gives the word bounding boxes of every page.
  2. The object id (Figure 1 / Table 3 / 图 2) is located on the page; the caption
     line's box is derived from the words on that line.
  3. The figure region is the contiguous band above the caption (most scientific
     captions sit below their figure); if the caption is near the top margin the
     band below it is used instead.
  4. `pdftoppm -png -r 150 -f P -l P -x X -y Y -W W -H H -singlefile` crops that band.
  5. Every produced PNG is inspected (bytes, pixel size, pixel variance) before it is
     attached; a blank or tiny crop is recorded as `not_extractable` and never used.

When the host has no poppler tools, the region is still computed and recorded, the
image stays unattached, and the run records an abstention instead of a fake figure.

Writes /app/work/figure-assets.json (+ output copy) and updates figure_path in
work/slide-plan.json. Advisory: exit 0.

Usage:
  python3 scripts/figures.py --work /app/work --output /app/output
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402
from ingest import normalize_object_id  # noqa: E402

BBOX_PAGE_RE = re.compile(r"<page\s+width=\"([0-9.]+)\"\s+height=\"([0-9.]+)\"")
BBOX_WORD_RE = re.compile(
    r"<word xMin=\"([0-9.]+)\" yMin=\"([0-9.]+)\" xMax=\"([0-9.]+)\" yMax=\"([0-9.]+)\">(.*?)</word>",
    re.DOTALL)


def parse_bbox(xhtml: str) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    for pm in re.finditer(r"<page\b(.*?)</page>", xhtml, re.DOTALL):
        body = pm.group(1)
        size = BBOX_PAGE_RE.search("<page " + body)
        w = float(size.group(1)) if size else 612.0
        h = float(size.group(2)) if size else 792.0
        words = []
        for m in BBOX_WORD_RE.finditer(body):
            words.append({"x0": float(m.group(1)), "y0": float(m.group(2)),
                          "x1": float(m.group(3)), "y1": float(m.group(4)),
                          "text": m.group(5)})
        pages.append({"width": w, "height": h, "words": words})
    return pages


def _lines(words: list[dict[str, Any]], tol: float = 2.0) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for w in sorted(words, key=lambda x: (round(x["y0"]), x["x0"])):
        for row in rows:
            if abs(row["y0"] - w["y0"]) <= tol:
                row["words"].append(w)
                row["x0"] = min(row["x0"], w["x0"])
                row["x1"] = max(row["x1"], w["x1"])
                row["y1"] = max(row["y1"], w["y1"])
                row["text"] += " " + w["text"]
                break
        else:
            rows.append({"x0": w["x0"], "x1": w["x1"], "y0": w["y0"], "y1": w["y1"],
                         "text": w["text"], "words": [w]})
    return rows


def region_for_object(page: dict[str, Any], object_id: str, radius_pt: float = 8.0) -> dict[str, Any]:
    """Compute the figure band (PDF points) for one object on one page."""
    rows = _lines(page["words"])
    obj_parts = normalize_object_id(object_id).split()
    if not obj_parts:
        return {"ok": False, "reason": "empty object id"}
    num_m = re.search(r"(\d+)\s*([A-Za-z]?)", normalize_object_id(object_id))
    num, suffix = (num_m.group(1), num_m.group(2)) if num_m else (re.sub(r"\D", "", object_id), "")
    num_re = re.compile(r"(?i)(?<![A-Za-z0-9])0*" + re.escape(num) + re.escape(suffix) + r"(?![A-Za-z0-9])")
    family = normalize_object_id(object_id).lower()
    prefix = (r'(?:table|tab\.?|表)' if family.startswith(('tab','表')) else
              r'(?:figure|fig\.?|图)' if family.startswith(('fig','图')) else
              re.escape(obj_parts[0]))
    caption = re.compile(r'^\s*' + prefix + r'\s*0*' + re.escape(num) + re.escape(suffix)
                         + r'(?![A-Za-z0-9])',re.I)
    candidates = [row for row in rows if num and caption.search(row['text'])]
    cap_row = next((row for row in candidates if re.match(r'^[.:：、—-]',caption.sub('',row['text']).strip())),
                   candidates[0] if candidates else None)
    if cap_row is None:
        return {"ok": False, "reason": "caption line not found for this object on this page"}

    margin = max(24.0, min(page["width"], page["height"]) * 0.04)
    rows_above = [r for r in rows if r["y1"] < cap_row["y0"] - 2]
    rows_below = [r for r in rows if r["y0"] > cap_row["y1"] + 2]
    top_zone = cap_row["y0"] < page["height"] * 0.35
    if rows_above and not top_zone:
        band_top = max(r["y1"] for r in rows_above) + radius_pt
        band_bottom = cap_row["y0"] - radius_pt
    elif rows_below:
        band_top = cap_row["y1"] + radius_pt
        band_bottom = min(r["y0"] for r in rows_below) - radius_pt
    else:
        band_top = margin
        band_bottom = page["height"] - margin
    x0 = margin
    x1 = page["width"] - margin
    if band_bottom - band_top < 40:
        return {"ok": False, "reason": "computed figure band is too small to be a figure region"}
    return {"ok": True, "x0": x0, "y0": band_top, "x1": x1, "y1": band_bottom,
            "caption_line": cap_row["text"][:160], "width_pt": x1 - x0, "height_pt": band_bottom - band_top}


def crop_png(pdf: Path, page: int, region: dict[str, Any], out_png: Path, resolution: int = 150) -> dict[str, Any]:
    exe = shutil.which("pdftoppm")
    if not exe:
        return {"ok": False, "reason": "pdftoppm (poppler) not available"}
    scale = resolution / 72.0
    x = max(0, int(region["x0"] * scale))
    y = max(0, int(region["y0"] * scale))
    w = max(8, int(region["width_pt"] * scale))
    h = max(8, int(region["height_pt"] * scale))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    prefix = out_png.with_suffix("")
    cmd = [exe, "-png", "-r", str(resolution), "-f", str(page), "-l", str(page),
           "-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h), "-singlefile",
           str(pdf), str(prefix)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {exc}", "command": cmd}
    produced = prefix.with_suffix(".png")
    if proc.returncode != 0 or not produced.is_file() or produced.stat().st_size < 1500:
        return {"ok": False, "reason": f"crop produced no usable PNG (rc={proc.returncode})",
                "command": cmd, "stderr_tail": (proc.stderr or "")[-300:]}
    verdict = inspect_png(produced)
    if not verdict["ok"]:
        produced.unlink(missing_ok=True)
        return {"ok": False, "reason": verdict["reason"], "command": cmd}
    return {"ok": True, "path": produced, "command": cmd, "pixels": verdict["pixels"],
            "unique_colors": verdict.get("unique_colors")}


def inspect_png(path: Path) -> dict[str, Any]:
    try:
        from PIL import Image
        import statistics
    except Exception:
        return {"ok": path.stat().st_size > 1500, "pixels": None, "reason": "pillow unavailable; size check only"}
    try:
        im = Image.open(path).convert("L")
        hist = im.histogram()
        nonwhite = sum(hist[:245])
        total = im.width * im.height
        if total == 0 or nonwhite / total < 0.004:
            return {"ok": False, "reason": "crop is blank (almost uniform)", "pixels": [im.width, im.height]}
        return {"ok": True, "pixels": [im.width, im.height], "unique_colors": sum(1 for x in hist if x)}
    except Exception as exc:
        return {"ok": path.stat().st_size > 1500, "pixels": None, "reason": f"{type(exc).__name__}: {exc}"}


def run(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    work = Path(args.work)
    output = Path(args.output)
    source_index = C.read_json(work / "source-index.json", {}) or {}
    plan = C.read_json(work / "slide-plan.json", {}) or {}
    pdf_rows = [f for f in source_index.get("files", []) if f.get("kind") == "pdf"]
    figure_dir = work / "figures"
    figure_dir.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []
    warnings: list[str] = []
    tools = {"pdftotext": bool(shutil.which("pdftotext")), "pdftoppm": bool(shutil.which("pdftoppm")),
             "mutool": bool(shutil.which("mutool"))}

    bbox_pages: list[dict[str, Any]] = []
    pdf_path: Path | None = None
    if pdf_rows and tools["pdftotext"]:
        pdf_path = Path(pdf_rows[0]["path"])
        with tempfile.TemporaryDirectory() as td:
            xml_path = Path(td) / "bbox.xml"
            try:
                proc = subprocess.run([shutil.which("pdftotext"), "-bbox-layout", str(pdf_path), str(xml_path)],
                                      capture_output=True, text=True, timeout=120)
                if xml_path.is_file():
                    bbox_pages = parse_bbox(xml_path.read_text(encoding="utf-8", errors="replace"))
                else:
                    warnings.append(f"pdftotext -bbox-layout produced no file (rc={proc.returncode})")
            except Exception as exc:
                warnings.append(f"bbox extraction failed: {type(exc).__name__}: {exc}")
    elif pdf_rows:
        warnings.append("pdftotext (poppler) not available; figure regions cannot be located")
    else:
        warnings.append("no PDF source; figure regions cannot be located")

    wanted: list[dict[str, Any]] = []
    for slide in plan.get("slides", []):
        for ref in slide.get("figure_refs") or []:
            wanted.append({"slide": slide.get("index"), "object_id": ref.get("object_id"),
                           "kind": ref.get("kind"), "page": ref.get("locator"),
                           "existing_path": slide.get("figure_path")})

    index_pages: dict[str, int] = {}
    paper = C.read_json(work / "paper-index.json", {}) or {}
    for row in paper.get("figures", []) + paper.get("tables", []):
        index_pages[str(row.get("object_id"))] = int(row.get("page", 1) or 1)

    for item in wanted:
        oid = item["object_id"]
        if item.get("existing_path"):
            assets.append({**item, "state": "already_present", "image_path": item["existing_path"]})
            continue
        page_no = index_pages.get(str(oid), 1)
        page = bbox_pages[page_no - 1] if 0 < page_no <= len(bbox_pages) else None
        if page is None:
            assets.append({**item, "state": "not_extractable",
                           "reason": "no bounding-box data for this page"})
            continue
        region = region_for_object(page, str(oid))
        if not region.get("ok"):
            assets.append({**item, "state": "not_extractable", "reason": region.get("reason")})
            continue
        out_png = figure_dir / (C.safe_filename(str(oid).replace(" ", "_").lower()) + ".png")
        crop = crop_png(pdf_path, page_no, region, out_png) if pdf_path else {"ok": False, "reason": "no PDF"}
        if crop.get("ok"):
            assets.append({**item, "state": "extracted", "image_path": str(crop["path"]),
                           "region_pt": {k: round(v, 1) for k, v in region.items()
                                         if k in ("x0", "y0", "x1", "y1")},
                           "pixels": crop.get("pixels"), "command": crop.get("command")})
        else:
            assets.append({**item, "state": "not_extractable", "reason": crop.get("reason"),
                           "region_pt": region if region.get("ok") else None})

    # attach extracted assets to the plan
    by_slide: dict[Any, str] = {a["slide"]: a["image_path"] for a in assets
                                if a.get("state") == "extracted" and a.get("image_path")}
    attached = 0
    for slide in plan.get("slides", []):
        if slide.get("figure_path"):
            continue
        path = by_slide.get(slide.get("index"))
        if path:
            slide["figure_path"] = path
            slide["figure_state"] = "extracted_from_source_region"
            for ref in slide.get("figure_refs") or []:
                ref["migration_state"] = "raster_figure_labelled"
                ref["note"] = ("annotated crop of the source page above the caption; the original caption, "
                               "units and conditions are preserved in the evidence map")
            attached += 1
    if attached:
        C.write_json(work / "slide-plan.json", plan)
        C.write_json(output / "slide-plan.json", plan)

    report = {"schema": "figure-assets/v1", "tools": tools, "pdf": str(pdf_path) if pdf_path else None,
              "bbox_pages": len(bbox_pages), "wanted": len(wanted), "attached": attached,
              "assets": assets, "warnings": warnings,
              "note_zh": "只使用来源页面上图注所在的区域裁切，不做任何绘图或美化；裁切失败或空白一律记 not_extractable 并弃权。"}
    C.write_json(work / "figure-assets.json", report)
    C.write_json(output / "figure-assets.json", report)
    return {"status": "figures", "wanted": len(wanted), "attached": attached,
            "extracted": sum(1 for a in assets if a.get("state") == "extracted"),
            "not_extractable": sum(1 for a in assets if a.get("state") == "not_extractable"),
            "tools": tools, "warnings": warnings}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "figures-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
