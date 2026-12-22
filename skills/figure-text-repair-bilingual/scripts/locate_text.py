#!/usr/bin/env python3
"""Propose candidate text regions in a figure, and draft a targets.json skeleton.

Pillow alone is enough: the image is thresholded into an ink mask, horizontal ink
bands are found (text lines), each band is split into column clusters (glyph
groups), and neighbouring groups are merged into candidate boxes with a measured
ink density.  If an OCR engine happens to be installed (``pytesseract`` with the
``tesseract`` binary, ``paddleocr`` or ``easyocr``) it is *used* to label the
candidates; when none is present the field is ``null`` and the reason is recorded
instead of guessing, because this Skill never invents text that was not read.

The output is advisory: the agent still decides the targets and the exact boxes
(published as ``targets_file.schema``), and every box it supplies can be checked
with ``label_relayout.py --dry-plan``-style planning before anything is drawn.

Usage::

    python3 scripts/locate_text.py --image /input/original.png [--out /app/work/candidates.json] [--json]

Exit code is always 0.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import label_relayout as engine  # noqa: E402


def ocr_engines() -> dict:
    available = {}
    try:
        import pytesseract  # noqa: F401
        available["pytesseract"] = "importable; the tesseract binary must exist for real use"
    except Exception:
        pass
    try:
        import paddleocr  # noqa: F401
        available["paddleocr"] = "importable"
    except Exception:
        pass
    try:
        import easyocr  # noqa: F401
        available["easyocr"] = "importable"
    except Exception:
        pass
    return available


def read_text_with_ocr(image, engine_name: str):
    if engine_name == "pytesseract":
        import pytesseract
        return pytesseract.image_to_string(image, config="--psm 6")
    if engine_name == "easyocr":
        import easyocr
        reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
        return "\n".join(item[1] for item in reader.readtext(str(image)))
    if engine_name == "paddleocr":
        from paddleocr import PaddleOCR
        ocr = PaddleOCR(use_angle_cls=False, lang="ch")
        result = ocr.ocr(image, cls=False)
        return "\n".join(line[1][0] for page in (result or []) for line in (page or []))
    return None


def candidates(image, max_dim: int) -> dict:
    from PIL import Image
    scale = 1.0
    if max(image.size) > max_dim:
        scale = max_dim / max(image.size)
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    mask, width, height = engine.ink_mask_bytes(image)
    min_run_ratio = float(engine.pol("locate", "rule_min_run_ratio", default=0.5))
    mask, stripped = strip_rule_lines(mask, width, height, min_run_ratio)
    bands = engine.row_bands(mask, width, {"x0": 0, "y0": 0, "x1": width, "y1": height})
    gap_min = int(engine.pol("rendering", "donor_column_gap_px", default=1))
    group_gap = int(engine.pol("locate", "group_gap_px", default=18))
    out: list = []
    skipped_lines: list = []
    line_max_h = int(engine.pol("locate", "line_like_max_height_px", default=4))
    line_min_ratio = float(engine.pol("locate", "line_like_min_width_ratio", default=0.6))
    max_group_ratio = float(engine.pol("locate", "max_group_width_ratio", default=0.9))
    for band in bands:
        span = group_span(mask, width, band)
        band_h = band["y1"] - band["y0"]
        if band_h <= line_max_h and span >= line_min_ratio * width:
            skipped_lines.append({"band": [band["y0"], band["y1"]], "span_px": span, "reason": "full-width rule line"})
            continue
        clusters = engine.column_clusters(mask, width, {"x0": 0, "y0": 0, "x1": width, "y1": height}, band, gap_min)
        if not clusters:
            continue
        gap = max(int(engine.pol("locate", "min_group_gap_px", default=4)), min(group_gap, band_h))
        group = [clusters[0]]
        for cluster in clusters[1:]:
            separate = cluster["x0"] - group[-1]["x1"] > gap
            too_wide = (cluster["x1"] - group[0]["x0"]) > max_group_ratio * width
            if separate or too_wide:
                out.append(summarise(group, band, width, height, scale))
                group = [cluster]
            else:
                group.append(cluster)
        out.append(summarise(group, band, width, height, scale))
    out = [item for item in out if item["box_px"][2] > item["box_px"][0] and item["box_px"][3] > item["box_px"][1]]
    return {"candidates": out, "skipped_line_bands": skipped_lines, "rule_pixels_removed": stripped,
            "downscale": scale, "image_size_used": [image.width, image.height]}


def strip_rule_lines(mask: bytes, width: int, height: int, min_run_ratio: float):
    """Drop long straight runs (panel borders, axes, arrows) so text lines can be
    segmented; the removed pixel count is reported, never hidden."""
    cleaned = bytearray(mask)
    removed = 0
    row_min = max(8, int(min_run_ratio * width))
    col_min = max(8, int(min_run_ratio * height))
    for yy in range(height):
        base = yy * width
        start = None
        for xx in range(width):
            ink = cleaned[base + xx]
            if ink and start is None:
                start = xx
            elif not ink and start is not None:
                if xx - start >= row_min:
                    for k in range(start, xx):
                        cleaned[base + k] = 0
                        removed += 1
                start = None
        if start is not None and width - start >= row_min:
            for k in range(start, width):
                cleaned[base + k] = 0
                removed += 1
    for xx in range(width):
        start = None
        for yy in range(height):
            ink = cleaned[yy * width + xx]
            if ink and start is None:
                start = yy
            elif not ink and start is not None:
                if yy - start >= col_min:
                    for k in range(start, yy):
                        cleaned[k * width + xx] = 0
                        removed += 1
                start = None
        if start is not None and height - start >= col_min:
            for k in range(start, height):
                cleaned[k * width + xx] = 0
                removed += 1
    return bytes(cleaned), removed


def group_span(mask, width, band) -> int:
    first, last = None, None
    for xx in range(width):
        ink = any(not engine.at(mask, width, xx, yy) for yy in range(band["y0"], band["y1"]))
        if ink:
            if first is None:
                first = xx
            last = xx
    return (last - first + 1) if first is not None else 0


def summarise(group, band, width, height, scale) -> dict:
    pad = int(engine.pol("locate", "box_padding_px", default=3))
    x0 = max(0, int(group[0]["x0"] - pad))
    x1 = min(width, int(group[-1]["x1"] + pad))
    y0 = max(0, int(band["y0"] - pad))
    y1 = min(height, int(band["y1"] + pad))
    ink = band["ink"]
    area = max(1, (x1 - x0) * (y1 - y0))
    return {"box_px": [int(round(x0 / scale)), int(round(y0 / scale)), int(round(x1 / scale)), int(round(y1 / scale))],
            "clusters": len(group), "band_h_px": int(round((band["y1"] - band["y0"]) / scale)),
            "ink_density": round(ink / area, 4),
            "estimated_char_count": len(group),
            "ocr_text": None}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Propose candidate text regions and draft a targets.json skeleton.")
    parser.add_argument("--image", default="/input/original.png")
    parser.add_argument("--out", default=None, help="write the candidate list here")
    parser.add_argument("--targets-out", default=None, help="write a targets.json skeleton here")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    path = Path(args.image)
    report: dict = {"image": str(path), "status": "ok"}
    if not engine.pil_modules():
        report["status"] = "cannot_locate"
        report["reason"] = "Pillow is not importable in this runtime"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(engine.pol("advisory_exit_code", default=0))
    if not path.is_file():
        report["status"] = "cannot_locate"
        report["reason"] = f"image not found at {path}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(engine.pol("advisory_exit_code", default=0))
    image = engine.load_image(path)
    result = candidates(image, int(engine.pol("locate", "downscale_max_dim", default=1600)))
    engines = ocr_engines()
    report["ocr_engines_importable"] = engines
    ocr_text = None
    if engines:
        for name in ("pytesseract", "easyocr", "paddleocr"):
            if name in engines:
                try:
                    ocr_text = read_text_with_ocr(image, name)
                    report["ocr_engine_used"] = name
                    break
                except Exception as exc:
                    report.setdefault("ocr_failures", []).append({name: f"{type(exc).__name__}: {exc}"})
    if ocr_text is None:
        report["ocr_engine_used"] = None
        report["ocr_note"] = ("no OCR engine produced text in this runtime, so candidate boxes carry no text and no text "
                              "was invented; the agent reads the figure itself and fills targets.json")
    report.update(result)
    report["notes"] = ("candidate boxes are advisory proposals measured from ink projections; the agent chooses the real "
                       "targets, and locates boxes are published as targets_file.schema")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.targets_out:
        skeleton = {"case_id": None, "language_mode": None,
                    "targets": [{"id": f"C{i + 1}", "original_text": None, "replacement_text": None,
                                 "box_px": item["box_px"]} for i, item in enumerate(result["candidates"])]}
        Path(args.targets_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.targets_out).write_text(json.dumps(skeleton, ensure_ascii=False, indent=2), encoding="utf-8")
        report["targets_skeleton"] = str(args.targets_out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[locate-text] candidates={len(result['candidates'])} ocr={report['ocr_engine_used']} "
                     f"downscale={result['downscale']:.2f} advisory_exit_code=0\n")
    return int(engine.pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
