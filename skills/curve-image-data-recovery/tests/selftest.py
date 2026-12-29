#!/usr/bin/env python3
"""Synthetic pixel-readback self-test for the bundled curve digitizer.

Generates temporary PNG/JPEG charts (not stored in the package), runs the real
three-argument digitize.py CLI from an unrelated working directory, parses the
CSV/SVG/result output, and checks pixel-to-value accuracy against known ground
truth.  Run: python3 -B tests/selftest.py
"""
from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DIGITIZE = ROOT / "digitize.py"


def draw_axes(draw, l, t, r, b, color=(0, 0, 0), width=2, box=False):
    draw.line([(l, b), (r, b)], fill=color, width=width)
    draw.line([(l, t), (l, b)], fill=color, width=width)
    if box:
        draw.line([(l, t), (r, t)], fill=color, width=width)
        draw.line([(r, t), (r, b)], fill=color, width=width)


def draw_grid(draw, l, t, r, b, nx, ny, color=(205, 205, 205), width=1):
    for i in range(1, nx):
        x = l + (r - l) * i / nx
        draw.line([(x, t), (x, b)], fill=color, width=width)
    for j in range(1, ny):
        y = t + (b - t) * j / ny
        draw.line([(l, y), (r, y)], fill=color, width=width)


def draw_ticks(draw, l, t, r, b, nx, ny, color=(0, 0, 0), length=5):
    for i in range(nx + 1):
        x = l + (r - l) * i / nx
        draw.line([(x, b), (x, b + length)], fill=color, width=1)
    for j in range(ny + 1):
        y = b - (b - t) * j / ny
        draw.line([(l - length, y), (l, y)], fill=color, width=1)


def sample_line_truth(fn, l, t, r, b, x_min, x_max, y_min, y_max, n=200):
    pts = []
    for i in range(n + 1):
        xv = x_min + (x_max - x_min) * i / n
        yv = fn(xv)
        px = l + (xv - x_min) / (x_max - x_min) * (r - l)
        py = b - (yv - y_min) / (y_max - y_min) * (b - t)
        pts.append((px, py))
    return pts


def run_case(tmp, name, image_path, meta, cwd):
    out = tmp / f"out_{name}"
    out.mkdir(parents=True, exist_ok=True)
    meta_path = tmp / f"meta_{name}.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    cmd = [sys.executable, "-B", str(DIGITIZE), str(image_path), str(meta_path), str(out)]
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(f"{name}: digitize failed rc={proc.returncode}: {proc.stderr}")
    rows = list(csv.DictReader((out / "data.csv").open(encoding="utf-8")))
    svg = (out / "figure.svg").read_text(encoding="utf-8")
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    # structural requirements
    assert (out / "data.csv").read_text().splitlines()[0] == "series,x,y"
    for row in rows:
        float(row["x"]); float(row["y"])
    low = svg.lower()
    assert "<svg" in low and "</svg>" in low
    assert "<text" in low
    assert any(tag in low for tag in ("<polyline", "<path", "<rect", "<circle", "<line"))
    assert not any(tok in low for tok in ("<image", "data:image", "base64", "foreignobject", "<script"))
    assert result["status"] in ("success", "partial", "failed")
    return rows, svg, result, out


def rows_by_series(rows):
    d = {}
    for row in rows:
        d.setdefault(row["series"], []).append((float(row["x"]), float(row["y"])))
    for k in d:
        d[k].sort()
    return d


def curve_error(pts, fn, max_points=120):
    """Mean/max y error at the recovered x locations (pixel-estimate comparison)."""
    errs = []
    for xv, yv in pts[:max_points]:
        errs.append(abs(yv - fn(xv)))
    return (sum(errs) / len(errs), max(errs), len(errs)) if errs else (1e9, 1e9, 0)


def test_linear_explicit(tmp, cwd):
    W, H = 560, 380
    l, t, r, b = 70, 40, 520, 320
    xmin, xmax, ymin, ymax = 0.0, 10.0, 0.0, 100.0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_axes(d, l, t, r, b, box=True)
    draw_ticks(d, l, t, r, b, 5, 5)
    f1 = lambda x: 20 + 6.0 * x
    f2 = lambda x: 85 - 5.5 * x
    for fn, col in ((f1, (220, 30, 40)), (f2, (30, 90, 210))):
        pts = sample_line_truth(fn, l, t, r, b, xmin, xmax, ymin, ymax)
        d.line(pts, fill=col, width=3)
    img = tmp / "linear.png"
    im.save(img)
    meta = {
        "case_id": "linear-1",
        "title": "Linear synthetic",
        "plot": {
            "pixel_bounds": {"left": l, "top": t, "right": r, "bottom": b},
            "x": {"scale": "linear", "min": xmin, "max": xmax, "label": "Time"},
            "y": {"scale": "linear", "min": ymin, "max": ymax, "label": "Value"},
        },
        "series": [
            {"name": "R", "type": "line", "color": "#dc1e28", "color_tolerance": 55},
            {"name": "B", "type": "line", "color": "#1e5ad2", "color_tolerance": 55},
        ],
        "output_contract": {"ticket": "synthetic-linear"},
    }
    rows, svg, result, out = run_case(tmp, "linear", img, meta, cwd)
    by = rows_by_series(rows)
    assert set(by) == {"R", "B"}, by.keys()
    for name, fn in (("R", f1), ("B", f2)):
        pts = by[name]
        assert len(pts) > 100, (name, len(pts))
        mean_e, max_e, _ = curve_error(pts, fn)
        assert mean_e < 0.8 and max_e < 2.5, (name, mean_e, max_e)
    assert result["case_id"] == "linear-1" and result["ticket"] == "synthetic-linear"
    return {"case": "linear_explicit", "rows": len(rows), "mean_max_R": curve_error(by["R"], f1)[:2],
            "mean_max_B": curve_error(by["B"], f2)[:2]}


def test_auto_frame_grid_legend(tmp, cwd):
    W, H = 660, 460
    l, t, r, b = 90, 45, 610, 390
    xmin, xmax, ymin, ymax = -2.0, 8.0, 0.0, 50.0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_grid(d, l, t, r, b, 5, 5)
    draw_axes(d, l, t, r, b, box=False)
    draw_ticks(d, l, t, r, b, 5, 5)
    f1 = lambda x: 10 + 3.6 * x
    f2 = lambda x: 42 - 2.8 * x
    for fn, col in ((f1, (214, 39, 40)), (f2, (31, 119, 180))):
        pts = sample_line_truth(fn, l, t, r, b, xmin, xmax, ymin, ymax)
        d.line(pts, fill=col, width=3)
    # legend box inside top-right: swatches + text lines
    lx0, ly0, lx1, ly1 = r - 150, t + 15, r - 15, t + 85
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(80, 80, 80))
    d.line([(lx0 + 10, ly0 + 22), (lx0 + 40, ly0 + 22)], fill=(214, 39, 40), width=3)
    d.text((lx0 + 48, ly0 + 14), "A", fill=(0, 0, 0))
    d.line([(lx0 + 10, ly0 + 50), (lx0 + 40, ly0 + 50)], fill=(31, 119, 180), width=3)
    d.text((lx0 + 48, ly0 + 42), "B", fill=(0, 0, 0))
    img = tmp / "auto.png"
    im.save(img)
    meta = {
        "case_id": "auto-1",
        "x": {"scale": "linear", "min": xmin, "max": xmax, "label": "X"},
        "y": {"scale": "linear", "min": ymin, "max": ymax, "label": "Y"},
        "series": [
            {"name": "A", "chart_type": "line", "color": "red"},
            {"name": "B", "chart_type": "line", "color": "tab:blue"},
        ],
    }
    rows, svg, result, out = run_case(tmp, "auto", img, meta, cwd)
    by = rows_by_series(rows)
    assert set(by) == {"A", "B"}
    for name, fn in (("A", f1), ("B", f2)):
        mean_e, max_e, n = curve_error(by[name], fn)
        assert n > 100, (name, n)
        assert mean_e < 0.8 and max_e < 2.5, (name, mean_e, max_e)
    assert "metadata" not in result["calibration"]["bounds_source"]["source"].lower()
    return {"case": "auto_frame_grid_legend", "rows": len(rows),
            "bounds_source": result["calibration"]["bounds_source"]["source"],
            "detected_bounds": result["calibration"]["pixel_bounds"],
            "mean_max_A": curve_error(by["A"], f1)[:2],
            "mean_max_B": curve_error(by["B"], f2)[:2]}


def test_log_y_ticks_only(tmp, cwd):
    W, H = 600, 420
    l, t, r, b = 85, 40, 550, 350
    xmin, xmax = 0.0, 10.0
    ymin, ymax = 0.1, 100.0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_axes(d, l, t, r, b, box=False)
    # log ticks at 0.1,1,10,100 on left; linear ticks 0,2,4,6,8,10 bottom
    for val in (0.1, 1.0, 10.0, 100.0):
        py = b - (math.log10(val) - math.log10(ymin)) / (math.log10(ymax) - math.log10(ymin)) * (b - t)
        d.line([(l - 5, py), (l, py)], fill=(0, 0, 0), width=1)
    for i in range(6):
        px = l + (r - l) * i / 5
        d.line([(px, b), (px, b + 5)], fill=(0, 0, 0), width=1)
    f1 = lambda x: 10 ** (0.1 + 0.08 * x)  # 0.1..~0.63? use below
    f1 = lambda x: 0.3 * (10 ** (0.28 * x))
    pts = sample_line_truth(f1, l, t, r, b, xmin, xmax, ymin, ymax, 220)
    # sample_line_truth expects linear y mapping; build log positions directly
    pts = []
    for i in range(221):
        xv = xmax * i / 220
        yv = f1(xv)
        px = l + (xv - xmin) / (xmax - xmin) * (r - l)
        py = b - (math.log10(yv) - math.log10(ymin)) / (math.log10(ymax) - math.log10(ymin)) * (b - t)
        pts.append((px, py))
    d.line(pts, fill=(46, 160, 67), width=3)
    img = tmp / "log.png"
    im.save(img)
    meta = {
        "case_id": "log-1",
        "axes": {"x": {"type": "linear", "ticks": [0, 2, 4, 6, 8, 10], "label": "t"},
                 "y": {"scale": "log10", "ticks": [0.1, 1, 10, 100], "label": "rate"}},
        "series": [{"name": "G", "kind": "line", "color": [46, 160, 67]}],
    }
    rows, svg, result, out = run_case(tmp, "log", img, meta, cwd)
    by = rows_by_series(rows)
    pts = by["G"]
    rel = [abs(y - f1(x)) / max(1e-9, f1(x)) for x, y in pts]
    assert len(pts) > 150
    assert max(rel) < 0.04, max(rel)
    return {"case": "log_y_ticks_only_auto", "rows": len(pts),
            "max_rel_err": max(rel), "mean_rel_err": sum(rel) / len(rel),
            "x_cal": result["calibration"]["x"]["source"],
            "y_cal": result["calibration"]["y"]["source"]}


def test_bars_normalized(tmp, cwd):
    W, H = 620, 400
    l, t, r, b = 80, 45, 580, 330
    # normalized 0..1 height bars, y starts at 0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_grid(d, l, t, r, b, 6, 4)
    draw_axes(d, l, t, r, b, box=False)
    draw_ticks(d, l, t, r, b, 5, 4)
    cats = [0, 1, 2, 3, 4, 5]
    vals = [0.25, 0.60, 0.85, 0.40, 0.72, 0.15]
    bar_w = 28
    centers = []
    for xv, val in zip(cats, vals):
        cx = l + (xv / 5.0) * (r - l)
        centers.append(cx)
        y_top = b - val * (b - t)
        d.rectangle([cx - bar_w / 2, y_top, cx + bar_w / 2, b - 1], fill=(230, 120, 25))
    # legend swatch
    d.rectangle([r - 110, t + 15, r - 20, t + 60], fill=(255, 255, 255), outline=(100, 100, 100))
    d.rectangle([r - 100, t + 25, r - 82, t + 35], fill=(230, 120, 25))
    d.text((r - 75, t + 20), "Bars", fill=(0, 0, 0))
    img = tmp / "bars.png"
    im.save(img)
    meta = {
        "case_id": "bars-1",
        "plot": {"chart_type": "bar",
                 "x": {"scale": "linear", "min": 0, "max": 5, "label": "Category"},
                 "y": {"scale": "proportional", "label": "Fraction"}},
        "series": [{"name": "Bars", "type": "vertical_bar", "color": "#e67819", "baseline": 0}],
    }
    rows, svg, result, out = run_case(tmp, "bars", img, meta, cwd)
    by = rows_by_series(rows)
    pts = by["Bars"]
    assert len(pts) == 6, pts
    got = {round(x): y for x, y in pts}
    errs = [abs(got[c] - v) for c, v in zip(cats, vals)]
    assert max(errs) < 0.03, (got, errs)
    assert result["status"] == "success"
    return {"case": "bars_normalized_auto_legend", "bars": len(pts),
            "max_abs_err": max(errs), "values": got}


def test_jpeg_nested_tick_anchors(tmp, cwd):
    W, H = 580, 390
    l, t, r, b = 75, 40, 535, 330
    xmin, xmax, ymin, ymax = 0.0, 5.0, -10.0, 20.0
    im = Image.new("RGB", (W, H), (250, 250, 250))
    d = ImageDraw.Draw(im)
    draw_axes(d, l, t, r, b, box=True)
    f1 = lambda x: 5 + 1.7 * x
    pts = []
    for i in range(201):
        xv = xmax * i / 200
        yv = f1(xv)
        px = l + xv / xmax * (r - l)
        py = b - (yv - ymin) / (ymax - ymin) * (b - t)
        pts.append((px, py))
    d.line(pts, fill=(120, 40, 200), width=3)
    img = tmp / "jpeg.jpg"
    im.save(img, quality=82)
    # ticks provided as pixel anchors without axis min/max
    meta = {
        "metadata": {
            "case_id": "jpeg-nested",
            "axes": {
                "x": {"scale": "linear", "label": "X", "ticks": [
                    {"value": 0, "pixel": l}, {"value": 5, "pixel": r}]},
                "y": {"scale": "linear", "label": "Y", "ticks": [
                    {"value": -10, "pixel": b}, {"value": 20, "pixel": t}]},
            },
            "series": [{"name": "P", "type": "line", "color": "rgb(120,40,200)", "color_tolerance": 60}],
        },
        "output_contract": {"schema": {"properties": {"review_tag": {"default": "ok"}}}},
    }
    rows, svg, result, out = run_case(tmp, "jpeg", img, meta, cwd)
    by = rows_by_series(rows)
    pts = by["P"]
    mean_e, max_e, _ = curve_error(pts, f1)
    assert len(pts) > 100
    assert mean_e < 1.0 and max_e < 3.0, (mean_e, max_e)
    assert result["case_id"] == "jpeg-nested"
    assert result.get("review_tag") == "ok"
    return {"case": "jpeg_nested_tick_anchors", "rows": len(pts),
            "mean_max_err": (mean_e, max_e),
            "calibration": (result["calibration"]["x"]["source"], result["calibration"]["y"]["source"])}


def test_negative_bars_nonzero_baseline(tmp, cwd):
    W, H = 600, 400
    l, t, r, b = 80, 40, 560, 330
    ymin, ymax = -5.0, 15.0
    xmin, xmax = 0.0, 5.0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_axes(d, l, t, r, b, box=False)
    d.line([(l, b - (0 - ymin) / (ymax - ymin) * (b - t)), (r, b - (0 - ymin) / (ymax - ymin) * (b - t))], fill=(120, 120, 120), width=1)
    vals = [5.0, -3.0, 10.0, -2.0, 7.0]
    for i, val in enumerate(vals):
        cx = l + (i / 4.0) * (r - l)
        y0 = b - (0 - ymin) / (ymax - ymin) * (b - t)
        yv = b - (val - ymin) / (ymax - ymin) * (b - t)
        d.rectangle([cx - 14, min(y0, yv), cx + 14, max(y0, yv)], fill=(40, 130, 190))
    img = tmp / "negbar.png"
    im.save(img)
    meta = {
        "case_id": "negbar",
        "x": {"scale": "linear", "min": xmin, "max": xmax},
        "y": {"scale": "linear", "min": ymin, "max": ymax},
        "series": [{"name": "B", "type": "bar", "color": "#2882be", "baseline": 0}],
    }
    rows, svg, result, out = run_case(tmp, "negbar", img, meta, cwd)
    pts = rows_by_series(rows)["B"]
    assert len(pts) == 5, pts
    expected_x = [xmin + (xmax - xmin) * i / 4.0 for i in range(5)]
    errs = []
    x_errs = []
    for (x, y), ex, v in zip(pts, expected_x, vals):
        errs.append(abs(y - v))
        x_errs.append(abs(x - ex))
    assert max(errs) < 0.35, (pts, errs)
    assert max(x_errs) < 0.25, (pts, x_errs)
    return {"case": "bars_negative_nonzero_baseline", "bars": len(pts),
            "max_abs_err": max(errs), "max_x_err": max(x_errs),
            "values": [round(y, 4) for _, y in pts]}



def test_occluded_dark_grid_top_level_ticks(tmp, cwd):
    W, H = 640, 440
    l, t, r, b = 85, 45, 590, 375
    xmin, xmax, ymin, ymax = 0.0, 10.0, 0.0, 20.0
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    # fairly dark grey grid must not become the plot frame
    dg_col = (136, 136, 136)
    for i in range(1, 5):
        x = l + (r - l) * i / 5
        d.line([(x, t), (x, b)], fill=dg_col, width=1)
    for j in range(1, 4):
        y = t + (b - t) * j / 4
        d.line([(l, y), (r, y)], fill=dg_col, width=1)
    draw_axes(d, l, t, r, b, box=True, width=2)
    draw_ticks(d, l, t, r, b, 5, 4)
    # occlude a section of the left spine with a thick colored blob
    d.rectangle([l - 5, t + 90, l + 6, t + 125], fill=(180, 25, 25))
    f1 = lambda x: 2.0 + 1.5 * x
    pts = sample_line_truth(f1, l, t, r, b, xmin, xmax, ymin, ymax, 220)
    d.line(pts, fill=(40, 70, 180), width=3)
    # legend covers top-right corner / part of spines
    d.rectangle([r - 120, t - 2, r + 2, t + 52], fill=(255, 255, 255), outline=(90, 90, 90))
    d.line([(r - 110, t + 20), (r - 82, t + 20)], fill=(40, 70, 180), width=3)
    d.text((r - 75, t + 13), "series 1", fill=(0, 0, 0))
    img = tmp / "occ.png"
    im.save(img)
    meta = {
        "case_id": "occ-1",
        "x_axis": {"label": "Time", "unit": "s", "ticks": ["0", "2", "4", "6", "8", "10"]},
        "y_axis": {"label": "Amplitude", "ticks": ["0", "5", "10", "15", "20"]},
        "curves": [{"name": "S1", "kind": "curve", "color": {"hex": "#2846b4"}, "color_tolerance": 60}],
    }
    rows, svg, result, out = run_case(tmp, "occ", img, meta, cwd)
    pts = rows_by_series(rows)["S1"]
    mean_e, max_e, n = curve_error(pts, f1)
    bounds = result["calibration"]["pixel_bounds"]
    assert abs(bounds["left"] - l) <= 2 and abs(bounds["bottom"] - b) <= 2, bounds
    assert abs(bounds["top"] - t) <= 3 and abs(bounds["right"] - r) <= 1, bounds
    assert n > 100 and mean_e < 0.35 and max_e < 1.2, (n, mean_e, max_e)
    assert "Time (s)" in svg and "Amplitude" in svg
    assert ">0<" in svg and ">10<" in svg and ">20<" in svg and ">8<" in svg
    return {"case": "occluded_frame_dark_grid_flat_ticks", "rows": n,
            "mean_max_err": (mean_e, max_e), "bounds": bounds,
            "x_cal": result["calibration"]["x"]["source"],
            "y_cal": result["calibration"]["y"]["source"]}


def test_hollow_bars_relative_bounds_list(tmp, cwd):
    W, H = 560, 380
    l, t, r, b = 70, 40, 530, 320
    # relative y values 0..100 via bounds list [left, top, right, bottom]
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    draw_axes(d, l, t, r, b, box=False)
    vals = [25.0, 50.0, 75.0, 40.0]
    xs = [0.0, 1.0, 2.0, 3.0]
    for xv, val in zip(xs, vals):
        cx = l + (xv / 3.0) * (r - l)
        y_top = b - (val / 100.0) * (b - t)
        d.rectangle([cx - 20, y_top, cx + 20, b - 1], outline=(200, 40, 160), width=3)
    img = tmp / "hollow.png"
    im.save(img)
    meta = {
        "case_id": "hollow-1",
        "plot_bounds": [l, t, r, b],
        "x": {"min": 0, "max": 3, "scale": "linear"},
        "y": {"min": 0, "max": 100, "scale": "relative", "label": "Relative height"},
        "series": [{"name": "H", "type": "bar", "color": "rgb(200, 40, 160)", "baseline": 0, "color_tolerance": 50}],
        "output_contract": [{"name": "reviewer", "value": "hollow"}],
    }
    rows, svg, result, out = run_case(tmp, "hollow", img, meta, cwd)
    pts = rows_by_series(rows)["H"]
    assert len(pts) == 4, pts
    ex = [i / 3.0 * 3.0 for i in range(4)]
    errs = [abs(y - v) for (_, y), v in zip(pts, vals)]
    assert max(errs) < 2.0, (pts, errs)
    assert result.get("reviewer") == "hollow"
    return {"case": "hollow_bars_relative_list_bounds", "bars": len(pts),
            "max_abs_err": max(errs)}

def main():
    tmpdir = tempfile.TemporaryDirectory()
    tmp = Path(tmpdir.name)
    cwd = tmp / "unrelated_cwd"
    cwd.mkdir()
    tests = [test_linear_explicit, test_auto_frame_grid_legend, test_log_y_ticks_only,
             test_bars_normalized, test_jpeg_nested_tick_anchors, test_negative_bars_nonzero_baseline,
             test_occluded_dark_grid_top_level_ticks, test_hollow_bars_relative_bounds_list]
    results = []
    for fn in tests:
        res = fn(tmp, cwd)
        results.append(res)
        print(json.dumps(res, ensure_ascii=False))
    print(f"SELFTEST_OK {len(results)} cases passed")
    tmpdir.cleanup()


if __name__ == "__main__":
    main()
