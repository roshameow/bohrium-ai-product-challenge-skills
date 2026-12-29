#!/usr/bin/env python3
"""figure_scan.py — deterministic, stdlib-only probe + raster reader for 科研图表解析.

It does four things and never raises out of `main`:

  1. `probe`   — index the case input directory: every file (bytes/sha256/kind/dims),
                 the organizer scope (required images + required literal table ids),
                 every paragraph/table object inside material.json (any nesting), the
                 parsed table matrices, unprovided-figure gaps, and a per-image
                 pixel analysis (photo vs diagram vs chart, long lines, colour clusters,
                 ASCII preview).  Writes <out>/probe.json and prints a short summary.
  2. `render`  — ASCII view of a raster image (or a normalised crop) for a text-only
                 reader: `--box x0,y0,x1,y1`, `--mode ink|lum|color`.
  3. `bars`    — pixel-to-data calibration: takes a horizontal baseline and two
                 calibration ticks `yp:value` (linear or log10), detects bar/column
                 runs, and returns each bar's top pixel, height and calibrated value
                 with its pixel quantisation error.
  4. `quote`   — locate a verbatim quote in the indexed material, returning the
                 paragraph_id / source_id / offset (used by assemble_result.py).

Supported raster input without any third-party library: PNG (bit depth 1/2/4/8/16,
colour types 0/2/3/4/6, non-interlaced).  SVG is read as text (tags + <text> values).
JPEG/GIF/BMP/TIFF/PDF are indexed by bytes/sha256 only and clearly marked
`raster_decode: "unsupported_stdlib"` — the skill never pretends to have read them.

Every subcommand is advisory: input errors are reported in the JSON / stdout and the
process exits 0.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import math
import pathlib
import re
import struct
import zlib

SCHEMA_PROBE = "figure-scan-probe/v2"
TOOL_VERSION = "2.0.0"
RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff"}
TEXT_SUFFIXES = {".json", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".svg"}
IGNORED_NAMES = {"probe.json", "tables.json", "material_index.json", "scan.txt",
                 "readings.json", "result.json", "reading-notes.md"}


# --------------------------------------------------------------------------- utils

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def r4(x) -> float:
    try:
        return round(float(x), 4)
    except Exception:
        return 0.0


def first_str(d: dict, keys) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v
    return ""


def id_candidates(d: dict):
    for k in ("paragraph_id", "table_id", "object_id", "source_id", "pid", "item_id",
              "id", "ref_id", "label_id"):
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            yield v.strip()


TEXT_KEYS = ("text", "content", "markdown", "md", "body", "paragraph", "caption",
             "value", "raw_text", "table_text", "sentence", "quote", "note")
TITLE_KEYS = ("title", "caption", "name", "label", "heading", "table_title")


# ---------------------------------------------------------------------- PNG decode

class ScanError(Exception):
    pass


def png_geometry(data: bytes) -> dict:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 33:
        raise ScanError("not a PNG file")
    w, h, bd, ct, comp, filt, interlace = struct.unpack(">IIBBBBB", data[16:29])
    return {"width": w, "height": h, "bit_depth": bd, "color_type": ct,
            "interlace": interlace}


def load_png(path: pathlib.Path, max_pixels: int = 16_000_000) -> dict:
    """Decode a non-interlaced PNG to a flat RGB bytearray. Stdlib only."""
    data = path.read_bytes()
    geo = png_geometry(data)
    w, h, bd, ct = geo["width"], geo["height"], geo["bit_depth"], geo["color_type"]
    if geo["interlace"] != 0:
        raise ScanError("interlaced PNG (Adam7) is not decoded by the stdlib reader")
    if w * h > max_pixels:
        raise ScanError(f"image too large to decode safely: {w}x{h} > {max_pixels} px")
    if ct not in (0, 2, 3, 4, 6):
        raise ScanError(f"unsupported PNG colour type {ct}")
    if bd not in (1, 2, 4, 8, 16):
        raise ScanError(f"unsupported PNG bit depth {bd}")
    pos, idat, palette = 8, bytearray(), []
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            continue
        if typ == b"PLTE":
            palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk) - 2, 3)]
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"IEND":
            break
    try:
        raw = zlib.decompress(bytes(idat))
    except Exception as exc:
        raise ScanError(f"zlib inflate failed: {exc}")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    bits_per_px = channels * bd
    stride = (w * bits_per_px + 7) // 8
    bpp = max(1, bits_per_px // 8)
    if len(raw) < h * (stride + 1):
        raise ScanError("truncated PNG image data")
    prev = bytearray(stride)
    rgb = bytearray(w * h * 3)
    p = 0
    for y in range(h):
        ft = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif ft != 0:
            raise ScanError(f"unsupported PNG filter {ft}")
        prev = line
        row_base = y * w * 3
        if bd == 8:
            if ct == 0:
                for x in range(w):
                    v = line[x]
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((v, v, v))
            elif ct == 2:
                rgb[row_base:row_base + 3 * w] = line[:3 * w]
            elif ct == 3:
                for x in range(w):
                    idx = line[x]
                    r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((r, g, b))
            elif ct == 4:
                for x in range(w):
                    v = line[2 * x]
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((v, v, v))
            else:  # 6
                for x in range(w):
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = line[4 * x:4 * x + 3]
        elif bd == 16:
            def sample(off):
                return line[off] if off < stride else 0
            if ct in (0, 4):
                step = 2 * channels
                for x in range(w):
                    v = sample(x * step)
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((v, v, v))
            elif ct == 2:
                for x in range(w):
                    o = 6 * x
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((sample(o), sample(o + 2), sample(o + 4)))
            elif ct == 3:
                for x in range(w):
                    idx = sample(x * 2)
                    r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((r, g, b))
            elif ct == 6:
                for x in range(w):
                    o = 8 * x
                    rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((sample(o), sample(o + 2), sample(o + 4)))
        else:  # 1/2/4 bit depths -> unpack samples
            per_byte = 8 // bd
            mask = (1 << bd) - 1
            for x in range(w):
                byte = line[x // per_byte]
                shift = 8 - bd * (x % per_byte) - bd
                v = (byte >> shift) & mask
                if ct == 3:
                    r, g, b = palette[v] if v < len(palette) else (0, 0, 0)
                else:
                    scale = 255 // mask
                    r = g = b = v * scale
                rgb[row_base + 3 * x:row_base + 3 * x + 3] = bytes((r, g, b))
    return {"width": w, "height": h, "rgb": rgb, **geo}


def luminance(rgb: bytearray, w: int, h: int) -> bytearray:
    lum = bytearray(w * h)
    for i in range(w * h):
        o = i * 3
        lum[i] = (rgb[o] * 77 + rgb[o + 1] * 150 + rgb[o + 2] * 29) >> 8
    return lum


def pixel_at(img: dict, x: int, y: int):
    o = (y * img["width"] + x) * 3
    return img["rgb"][o], img["rgb"][o + 1], img["rgb"][o + 2]


# ------------------------------------------------------------------ image analysis

def _cluster_indices(values, gap=1):
    """Cluster sorted ints into consecutive runs (gap tolerance)."""
    clusters = []
    for v in values:
        if clusters and v - clusters[-1][-1] <= gap:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return clusters


def _line_scan(ink, w, h, orientation: str, min_frac: float = 0.45):
    """Find long runs of ink rows/columns. Returns list of dicts in analysis coords."""
    lines = []
    if orientation == "horizontal":
        fracs = []
        for y in range(h):
            row = ink[y * w:(y + 1) * w]
            fracs.append(sum(1 for v in row if v) / max(1, w))
    else:
        fracs = []
        for x in range(w):
            c = 0
            for y in range(h):
                if ink[y * w + x]:
                    c += 1
            fracs.append(c / max(1, h))
    hits = [i for i, f in enumerate(fracs) if f >= min_frac]
    for cl in _cluster_indices(hits, gap=1):
        center = sum(cl) / len(cl)
        lines.append({"center_analysis_px": r4(center), "thickness_px": len(cl),
                      "span_frac": r4(max(fracs[i] for i in cl)),
                      "norm": r4(center / max(1, (h if orientation == "horizontal" else w)))})
    return lines


def analyze_raster(path: pathlib.Path, max_ascii_cols: int = 72) -> dict:
    out = {"decode": "ok"}
    try:
        img = load_png(path)
    except ScanError as exc:
        out.update({"decode": "unavailable", "raster_decode": "unsupported_stdlib",
                    "note_zh": f"标准库无法解码该栅格图（{exc}）；仅登记字节与 sha256，不推断像素内容。"})
        return out
    w, h = img["width"], img["height"]
    lum = luminance(img["rgb"], w, h)
    out.update({"width": w, "height": h, "bit_depth": img["bit_depth"],
                "color_type": img["color_type"]})

    # -------- quantised colour histogram on a stride sample
    step = max(1, int(math.sqrt(max(1, w * h) / 300_000)))
    hist = {}
    n_samp = 0
    lum_samples = []
    for y in range(0, h, step):
        base = y * w
        for x in range(0, w, step):
            i = base + x
            o = i * 3
            key = ((img["rgb"][o] >> 4) << 8) | ((img["rgb"][o + 1] >> 4) << 4) | (img["rgb"][o + 2] >> 4)
            hist[key] = hist.get(key, 0) + 1
            n_samp += 1
            lum_samples.append(lum[i])
    total = max(1, n_samp)
    top = sorted(hist.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
    top_colors = []
    for key, cnt in top:
        rr, gg, bb = ((key >> 8) & 15) * 17, ((key >> 4) & 15) * 17, (key & 15) * 17
        top_colors.append({"rgb": [rr, gg, bb], "share": r4(cnt / total)})
    bg_key = top[0][0]
    bg = (((bg_key >> 8) & 15) * 17, ((bg_key >> 4) & 15) * 17, (bg_key & 15) * 17)
    bg_lum = int(0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2])

    # -------- downsample for structure analysis (cap longest side at 1600)
    scale = max(1, int(math.ceil(max(w, h) / 1600.0)))
    w2, h2 = max(1, w // scale), max(1, h // scale)
    ink = bytearray(w2 * h2)
    lum2 = bytearray(w2 * h2)
    for y2 in range(h2):
        y = min(h - 1, y2 * scale)
        base = y * w
        for x2 in range(w2):
            x = min(w - 1, x2 * scale)
            i = base + x
            o = i * 3
            r, g, b = img["rgb"][o], img["rgb"][o + 1], img["rgb"][o + 2]
            l = lum[i]
            lum2[y2 * w2 + x2] = l
            d = abs(l - bg_lum)
            chroma = max(r, g, b) - min(r, g, b)
            if d > 32 or chroma > 60:
                ink[y2 * w2 + x2] = 1

    # -------- local variance and colourfulness on the sample
    local_diff = 0
    pairs = 0
    for y in range(0, h - 1, step * 2):
        for x in range(0, w - 1, step * 2):
            local_diff += abs(lum[y * w + x] - lum[y * w + x + 1])
            pairs += 1
    local_var = local_diff / max(1, pairs)
    sat_sum, sat_n = 0, 0
    for y in range(0, h, min(h, 64) or 1):
        for x in range(0, w, max(1, w // 64)):
            o = (y * w + x) * 3
            r, g, b = img["rgb"][o], img["rgb"][o + 1], img["rgb"][o + 2]
            sat_sum += max(r, g, b) - min(r, g, b)
            sat_n += 1
    colorfulness = sat_sum / max(1, sat_n)

    # -------- long lines
    h_lines = _line_scan(ink, w2, h2, "horizontal", 0.45)
    v_lines = _line_scan(ink, w2, h2, "vertical", 0.45)
    for ln in h_lines:
        ln["center_px"] = int(round(ln["center_analysis_px"] * scale))
    for ln in v_lines:
        ln["center_px"] = int(round(ln["center_analysis_px"] * scale))

    # -------- colour bounding boxes for top non-background colours
    for entry in top_colors[1:4]:
        rr, gg, bb = entry["rgb"]
        qr, qg, qb = rr >> 4, gg >> 4, bb >> 4
        x0 = y0 = 10 ** 9
        x1 = y1 = -1
        cnt = 0
        for y in range(0, h, step):
            for x in range(0, w, step):
                o = (y * w + x) * 3
                if (img["rgb"][o] >> 4) == qr and (img["rgb"][o + 1] >> 4) == qg and (img["rgb"][o + 2] >> 4) == qb:
                    cnt += 1
                    x0, x1 = min(x0, x), max(x1, x)
                    y0, y1 = min(y0, y), max(y1, y)
        if cnt:
            entry["bbox"] = [r4(x0 / w), r4(y0 / h), r4((x1 + 1) / w), r4((y1 + 1) / h)]
            entry["pixels_sampled"] = cnt

    # -------- heuristic image-type classification (always reported with its basis)
    distinct = len(hist)
    bg_share = r4(top[0][1] / total)
    if distinct >= 256 and local_var >= 10:
        guess = "photo_like"
    elif distinct <= 64 and (len(h_lines) + len(v_lines)) >= 2:
        guess = "chart_or_diagram"
    elif distinct <= 64:
        guess = "lineart_or_schematic"
    elif distinct < 256:
        guess = "limited_palette_graphic"
    else:
        guess = "photo_like"
    out.update({
        "distinct_colors_4bit": distinct,
        "background_rgb": list(bg),
        "background_share": bg_share,
        "local_variance": r4(local_var),
        "colorfulness": r4(colorfulness),
        "top_colors": top_colors,
        "long_lines": {"horizontal": h_lines, "vertical": v_lines},
        "analysis_downsample": scale,
        "image_type_guess": guess,
        "image_type_basis": {
            "rule": "distinct>=256 & local_variance>=10 -> photo_like; distinct<=64 & >=2 long lines -> chart_or_diagram; distinct<=64 -> lineart_or_schematic; <256 -> limited_palette_graphic; else photo_like",
            "distinct_colors_4bit": distinct, "local_variance": r4(local_var),
            "n_horizontal_lines": len(h_lines), "n_vertical_lines": len(v_lines),
            "background_share": bg_share,
            "note_zh": "启发式初判，只用于提示阅读方式；最终 object_type 必须由读图者结合图注/文字确认。",
        },
    })
    out["ascii"] = ascii_art(img, lum, None, 0.0, 0.0, 1.0, 1.0, max_ascii_cols, "ink", bg_lum)
    return out


def ascii_art(img: dict, lum: bytearray, box, x0=0.0, y0=0.0, x1=1.0, y1=1.0,
              cols: int = 72, mode: str = "ink", bg_lum: int = 255) -> dict:
    w, h = img["width"], img["height"]
    x0, y0 = max(0.0, min(1.0, x0)), max(0.0, min(1.0, y0))
    x1, y1 = max(x0 + 1e-6, min(1.0, x1)), max(y0 + 1e-6, min(1.0, y1))
    px0, py0 = int(x0 * w), int(y0 * h)
    px1, py1 = max(px0 + 1, int(x1 * w)), max(py0 + 1, int(y1 * h))
    cw, ch = px1 - px0, py1 - py0
    cols = max(8, min(100, cols))
    sx = max(1, int(math.ceil(cw / cols)))
    # terminal characters are ~2x taller than wide
    sy = max(1, int(round(sx * 2.0)))
    cols_eff = max(1, cw // sx)
    rows_eff = max(1, ch // sy)
    ramp = " .:-=+*#%@"
    lines_lum, lines_ink = [], []
    for ry in range(rows_eff):
        ya = py0 + ry * sy
        yb = min(py1, ya + sy)
        row_l, row_i = [], []
        for rx in range(cols_eff):
            xa = px0 + rx * sx
            xb = min(px1, xa + sx)
            vals = []
            inks = 0
            n = 0
            for y in range(ya, yb):
                base = y * w
                for x in range(xa, xb):
                    i = base + x
                    vals.append(lum[i])
                    n += 1
                    o = i * 3
                    r, g, b = img["rgb"][o], img["rgb"][o + 1], img["rgb"][o + 2]
                    if abs(lum[i] - bg_lum) > 32 or (max(r, g, b) - min(r, g, b)) > 60:
                        inks += 1
            mean = sum(vals) / max(1, n)
            if mode == "ink":
                row_i.append("#" if inks > 0.35 * max(1, n) else ("+" if inks > 0.08 * max(1, n) else " "))
            else:
                idx = int(round((mean / 255.0) * (len(ramp) - 1)))
                row_l.append(ramp[max(0, min(len(ramp) - 1, idx))])
        lines_ink.append("".join(row_i))
        lines_lum.append("".join(row_l))
    shown = lines_ink if mode == "ink" else lines_lum
    return {"mode": mode, "cols": cols_eff, "rows": rows_eff,
            "box": [r4(x0), r4(y0), r4(x1), r4(y1)],
            "step_px": [sx, sy],
            "text": "\n".join(shown)}


def svg_summary(path: pathlib.Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    texts = [re.sub(r"<[^>]+>", "", m).strip()
             for m in re.findall(r"<text[^>]*>(.*?)</text>", text, flags=re.S)]
    dims = {}
    m = re.search(r'\bwidth="([^"]+)"', text)
    if m:
        dims["width_attr"] = m.group(1)
    m = re.search(r'\bheight="([^"]+)"', text)
    if m:
        dims["height_attr"] = m.group(1)
    m = re.search(r'viewBox="([^"]+)"', text)
    if m:
        dims["viewBox"] = m.group(1)
    return {
        "decode": "ok", "raster_decode": "vector_text",
        "image_type_guess": "vector_svg",
        "svg": {
            "dims": dims,
            "counts": {tag: len(re.findall(r"<%s\b" % tag, text)) for tag in
                       ("rect", "line", "path", "circle", "text", "polygon", "polyline")},
            "texts": [t for t in texts if t][:200],
        },
    }


# ------------------------------------------------------------------- bars / calib

def calibrate_px(y_px: float, y1: float, v1: float, y2: float, v2: float, scale: str = "linear"):
    """Map a pixel y coordinate to a data value using two calibration points.

    y1 corresponds to v1, y2 corresponds to v2 (y pixels increase downwards).
    linear: linear interpolation in y.  log10: linear interpolation in log10(value).
    """
    if abs(y2 - y1) < 1e-9:
        raise ScanError("calibration points share the same y pixel")
    t = (y_px - y1) / (y2 - y1)
    if scale == "log10":
        if v1 <= 0 or v2 <= 0:
            raise ScanError("log10 calibration requires positive values")
        return 10 ** (math.log10(v1) + t * (math.log10(v2) - math.log10(v1)))
    if scale == "log2":
        if v1 <= 0 or v2 <= 0:
            raise ScanError("log2 calibration requires positive values")
        return 2 ** (math.log2(v1) + t * (math.log2(v2) - math.log2(v1)))
    return v1 + t * (v2 - v1)


def detect_bars(img: dict, roi, baseline_px: int, y1: int, v1: float, y2: int, v2: float,
                scale: str = "linear", ink_threshold: int = 30) -> dict:
    w, h = img["width"], img["height"]
    lum = luminance(img["rgb"], w, h)
    x0 = max(0, min(w - 1, int(roi[0])))
    y0 = max(0, min(h - 1, int(roi[1])))
    x1 = max(x0 + 1, min(w, int(roi[2])))
    y1r = max(y0 + 1, min(h, int(roi[3])))
    baseline_px = max(y0 + 1, min(y1r, int(baseline_px)))
    # background = modal luminance inside ROI (8-level quantisation)
    hist = {}
    for y in range(y0, y1r, max(1, (y1r - y0) // 120)):
        for x in range(x0, x1, max(1, (x1 - x0) // 120)):
            v = lum[y * w + x] >> 4
            hist[v] = hist.get(v, 0) + 1
    bg_l = (max(hist.items(), key=lambda kv: kv[1])[0] << 4) + 8 if hist else 255

    tops = {}
    for x in range(x0, x1):
        # the bar must touch the baseline (within 3 px above it)
        start = None
        for yy in range(baseline_px - 1, max(y0 - 1, baseline_px - 4), -1):
            if abs(lum[yy * w + x] - bg_l) > ink_threshold:
                start = yy
                break
        if start is None:
            continue
        top = start
        gap = 0
        y = start - 1
        while y >= y0:
            if abs(lum[y * w + x] - bg_l) > ink_threshold:
                top = y
                gap = 0
            else:
                gap += 1
                if gap > 2:
                    break
            y -= 1
        if (baseline_px - top) >= 2:
            cnt = sum(1 for yy in range(top, baseline_px)
                      if abs(lum[yy * w + x] - bg_l) > ink_threshold)
            if cnt >= 0.5 * (baseline_px - top):
                tops[x] = top
    # A continuous axis drawn a few pixels above the supplied baseline is
    # not a bar. Exclude only runs whose shallow top is shared by nearly
    # the entire ROI width, not isolated small bars on an otherwise blank axis.
    axis_rows = []
    for y in range(baseline_px-1, max(y0-1,baseline_px-7), -1):
        coverage = sum(abs(lum[y*w+x]-bg_l)>ink_threshold for x in range(x0,x1))/(x1-x0)
        if coverage < 0.95:
            break
        axis_rows.append(y)
    if axis_rows:
        tops = {x:y for x,y in tops.items() if y < min(axis_rows)-1}
    xs = sorted(tops)
    runs = []
    for x in xs:
        if runs and x - runs[-1][-1] <= 2:
            runs[-1].append(x)
        else:
            runs.append([x])
    bars = []
    for run in runs:
        if len(run) < 2:
            continue
        n = len(run)
        lo, hi = run[int(n * 0.2)], run[min(n - 1, int(n * 0.8))]
        mid_xs = [x for x in run if int(n * 0.2) <= x <= min(run[-1], run[0] + max(1, int(n * 0.8)) - max(1, int(n * 0.2)))]
        vals = sorted(tops[x] for x in run[max(0, int(n * 0.2)): max(1, int(n * 0.8))])
        top_px = vals[len(vals) // 2] if vals else tops[run[n // 2]]
        value = calibrate_px(top_px, y1, v1, y2, v2, scale)
        # derivative for quantisation error (+-0.5 px)
        try:
            dv = abs(calibrate_px(top_px + 0.5, y1, v1, y2, v2, scale) -
                     calibrate_px(top_px - 0.5, y1, v1, y2, v2, scale)) / 2.0
        except Exception:
            dv = 0.0
        bars.append({
            "x_start_px": int(run[0]), "x_end_px": int(run[-1]),
            "x_center_norm": r4(((run[0] + run[-1]) / 2.0) / w),
            "width_px": int(run[-1] - run[0] + 1),
            "top_px": int(top_px), "height_px": int(baseline_px - top_px),
            "top_norm": r4(top_px / h),
            "value": r4(value), "quantisation_error": r4(dv),
            "value_with_error_zh": f"{value:.3g} ± {dv:.2g}（±0.5 px 像素量化）",
        })
    return {"schema": "figure-scan-bars/v2", "image": None,
            "roi_px": [x0, y0, x1, y1r], "baseline_px": baseline_px,
            "calibration": {"y1_px": y1, "v1": v1, "y2_px": y2, "v2": v2, "scale": scale},
            "background_luminance": bg_l, "ink_threshold": ink_threshold,
            "baseline_ink_rows": axis_rows, "bar_count": len(bars), "bars": bars,
            "note_zh": "像素到数据坐标的标定读数；必须把 ±0.5 px 量化误差与所用标定点一起写进 uncertainties。"}


# ---------------------------------------------------------------- material walker

def _collect_strings(obj, acc):
    if isinstance(obj, str):
        acc.append(obj)
    elif isinstance(obj, dict):
        for k in sorted(obj):
            if k.startswith("_"):
                continue
            _collect_strings(obj[k], acc)
    elif isinstance(obj, list):
        for v in obj:
            _collect_strings(v, acc)


def looks_like_id(key: str) -> bool:
    if not isinstance(key, str) or not key or len(key) > 40:
        return False
    return bool(re.search(r"(?i)(^|[-_])p?\d+$", key)) or bool(re.match(r"^[A-Z]+\d+$", key))


def walk_material(obj, source: str, paragraphs: dict, objects: dict, tables_seen: dict,
                  path_hint: str = "$", depth: int = 0, key_hint: str = ""):
    """Recursively collect id-bearing objects and paragraph texts from any JSON shape."""
    if depth > 24:
        return
    if isinstance(obj, dict):
        idv = ""
        for cand in id_candidates(obj):
            idv = cand
            break
        if not idv and key_hint:
            idv = key_hint
        texts = []
        for k in TEXT_KEYS:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                texts.append(v)
        title = first_str(obj, TITLE_KEYS)
        table_like = False
        if "columns" in obj and "rows" in obj and isinstance(obj.get("rows"), list):
            table_like = True
        if isinstance(obj.get("headers"), list) and isinstance(obj.get("rows"), list):
            table_like = True
        joined = "\n".join(texts)
        if idv:
            if joined:
                paragraphs.setdefault(idv, {"paragraph_id": idv, "source": source,
                                            "text": joined, "path": path_hint})
            if table_like or ("table" in idv.lower()):
                tables_seen.setdefault(idv, {"table_id": idv, "source": source,
                                             "raw_object": obj, "path": path_hint,
                                             "raw_text": joined, "title": title})
            objects.setdefault(idv, {"source": source, "obj": obj, "path": path_hint})
            # paragraphs whose separate "cells"/"rows" exist but no text
            if not joined and not table_like:
                strings = []
                _collect_strings(obj, strings)
                join2 = " ".join(s for s in strings if s.strip())[:4000]
                if join2:
                    paragraphs.setdefault(idv, {"paragraph_id": idv, "source": source,
                                                "text": join2, "path": path_hint})
        for k in sorted(obj):
            ks = str(k)
            child_hint = ks if looks_like_id(ks) else ""
            child = obj[k]
            # a bare string / list-of-rows keyed directly by an id (e.g. {"C01-P003": "..."} )
            if looks_like_id(ks) and isinstance(child, str) and child.strip():
                paragraphs.setdefault(ks, {"paragraph_id": ks, "source": source,
                                           "text": child, "path": f"{path_hint}.{ks}"})
                if "|" in child or "table" in child.lower():
                    tables_seen.setdefault(ks, {"table_id": ks, "source": source,
                                                "raw_object": None, "raw_text": child,
                                                "title": "", "path": f"{path_hint}.{ks}"})
                objects.setdefault(ks, {"source": source, "obj": {"id": ks, "text": child},
                                        "path": f"{path_hint}.{ks}"})
                continue
            if looks_like_id(ks) and isinstance(child, list) and child and all(isinstance(r, list) for r in child):
                pipe = "\n".join("| " + " | ".join(str(c) for c in r) + " |" for r in child)
                tables_seen.setdefault(ks, {"table_id": ks, "source": source,
                                            "raw_object": None, "raw_text": pipe,
                                            "title": "", "path": f"{path_hint}.{ks}"})
                paragraphs.setdefault(ks, {"paragraph_id": ks, "source": source,
                                           "text": pipe, "path": f"{path_hint}.{ks}"})
                objects.setdefault(ks, {"source": source, "obj": {"id": ks, "text": pipe},
                                        "path": f"{path_hint}.{ks}"})
                continue
            walk_material(child, source, paragraphs, objects, tables_seen,
                          f"{path_hint}.{k}", depth + 1, child_hint)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            walk_material(v, source, paragraphs, objects, tables_seen,
                          f"{path_hint}[{i}]", depth + 1, "")


def parse_markdown_table(text: str):
    """Do not splice separate tables or silently discard ragged data rows."""
    fallback = {'headers': [], 'rows': [], 'parse_method':'verbatim_only', 'is_tabular':False}
    blocks, block = [], []
    for raw in text.splitlines()+['']:
        line = raw.strip()
        if '|' in line:
            cells = re.split(r'(?<!\\)\|', line)
            if not cells[0]:
                cells = cells[1:]
            if cells and not cells[-1]:
                cells.pop()
            block.append([c.strip().replace('\\|','|') for c in cells])
        elif block:
            blocks.append(block)
            block = []
    if blocks:
        if len(blocks) != 1:
            return fallback
        rows = blocks[0]
        width = len(rows[0])
        if width < 2 or any(len(row)!=width for row in rows):
            return fallback
        if len(rows)>1 and all(re.fullmatch(r':?-{2,}:?',v) for v in rows[1]):
            rows.pop(1)
        if len(rows)<2 or any(all(re.fullmatch(r':?-{2,}:?',v) for v in row) for row in rows[1:]):
            return fallback
        return dict(headers=rows[0],rows=rows[1:],parse_method='markdown_pipe',is_tabular=True)
    blocks, block = [], []
    for raw in text.splitlines()+['']:
        cells = raw.split('\t') if '\t' in raw else re.split(r'  +',raw.strip())
        if len(cells) >= 2:
            block.append([c.strip() for c in cells])
        elif block:
            blocks.append(block)
            block = []
    if len(blocks)==1 and len(blocks[0])>=2 and len(set(map(len,blocks[0])))==1:
        rows = blocks[0]
        return dict(headers=rows[0],rows=rows[1:],parse_method='whitespace_table',is_tabular=True,
                    numeric_cells=sum(bool(re.search(r'\d',v)) for row in rows[1:] for v in row[1:]))
    return fallback


def extract_table(table_id: str, index: dict) -> dict:
    """Build the table record for a required literal table id."""
    src = None
    raw_obj = None
    raw_text = ""
    title = ""
    source = ""
    if table_id in index["tables_seen"]:
        t = index["tables_seen"][table_id]
        raw_obj, raw_text, title, source = t.get("raw_object"), t.get("raw_text", ""), t.get("title", ""), t["source"]
    if table_id in index["objects"] and raw_obj is None:
        o = index["objects"][table_id]
        raw_obj, source = o["obj"], o["source"]
        strings = []
        _collect_strings(o["obj"], strings)
        raw_text = "\n".join(s for s in strings if s.strip())
        title = first_str(o["obj"], TITLE_KEYS) if isinstance(o["obj"], dict) else ""
    if raw_obj is None and table_id in index["paragraphs"]:
        p = index["paragraphs"][table_id]
        raw_text, source = p["text"], p["source"]
    # A mention of P10 cannot stand in for P1 or for a table body.
    if raw_obj is None and not raw_text:
        for item in index["searchable"]:
            if item.get('paragraph_id') == table_id and parse_markdown_table(item.get('text') or '')['is_tabular']:
                raw_text = item["text"]
                source = item.get("source") or item.get("source_id") or ""
                break
    record = {"table_id": table_id, "found": bool(raw_obj is not None or raw_text),
              "source": source, "paragraph_id": table_id if source else None,
              "title": title, "parse_method": "missing", "is_tabular": False,
              "headers": [], "rows": [], "raw_text": raw_text}
    if raw_obj is not None:
        try:
            raw_js = json.dumps(raw_obj, ensure_ascii=False, sort_keys=True)
        except Exception:
            raw_js = str(raw_obj)
        if len(raw_js) <= 40000:
            record["raw_object"] = raw_obj
        else:
            record["raw_object_truncated"] = {"bytes": len(raw_js), "preview": raw_js[:2000]}
        if isinstance(raw_obj, dict):
            cols = raw_obj.get("columns") or raw_obj.get("headers")
            rows = raw_obj.get("rows")
            if isinstance(cols, list) and isinstance(rows, list):
                # Object rows must follow the declared keys, never dict order.
                keys = [c.get('key', c.get('id',c.get('name'))) if isinstance(c,dict) else c for c in cols]
                headers = [c.get('label',c.get('name',key)) if isinstance(c,dict) else c for c,key in zip(cols,keys)]
                matrix = []
                for row in rows:
                    if isinstance(row,dict) and all(isinstance(k,str) for k in keys) and len(set(keys))==len(keys) and set(row)==set(keys):
                        row = [row[k] for k in keys]
                    if not isinstance(row,list) or len(row)!=len(cols):
                        record.update(parse_method='verbatim_only',note_zh='行宽或对象键与表头不一致；保留原表，逐行核对。')
                        return record
                    matrix.append(row)
                if not matrix or not cols or None in headers:
                    record.update(parse_method='verbatim_only',note_zh='表头或数据不完整；不能推断列对应。')
                    return record
                cols, rows = headers, matrix
                record.update({
                    "headers": [str(c) for c in cols],
                    "rows": [[c if isinstance(c, (int, float, bool)) or c is None else str(c) for c in r]
                             for r in rows if isinstance(r, list)],
                    "parse_method": "json_columns_rows", "is_tabular": True,
                })
                record["rows_text"] = [[("" if c is None else str(c)) for c in r]
                                       for r in record["rows"]]
                return record
            if isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows):
                record.update({
                    "headers": [],
                    "rows": [[c if isinstance(c, (int, float, bool)) or c is None else str(c) for c in r]
                             for r in rows],
                    "parse_method": "json_rows_only", "is_tabular": True,
                    "note_zh": "原表以 rows 给出但没有 columns/headers；表头需读图者从表题/原文确认。",
                })
                record["rows_text"] = [[("" if c is None else str(c)) for c in r]
                                       for r in record["rows"]]
                return record
    parsed = parse_markdown_table(raw_text or "")
    record.update(parsed)
    record["rows_text"] = [[str(c) for c in r] for r in record.get("rows", [])]
    if not record.get("is_tabular"):
        record["note_zh"] = "未解析出规整行列；原文逐字保留，由读图者按原文摘录表头/分组/数值。"
    return record


def find_required_images(case: dict, files: list) -> tuple[list, str]:
    scope = case.get("organizer_supplied_scope") or {}
    declared = scope.get("required_actual_image_files") or []
    out = []
    for item in declared:
        if isinstance(item, dict):
            f = item.get("file") or item.get("path") or ""
            sha = item.get("sha256") or ""
        elif isinstance(item, str):
            f, sha = item, ""
        else:
            continue
        out.append({"file": f, "sha256_declared": sha})
    if out:
        return out, "case.organizer_supplied_scope.required_actual_image_files"
    # fallback: every image file under an artifacts/ folder, else every image file
    arts = [f for f in files if f["kind"] == "raster" or f["kind"] == "svg"]
    arts = [f for f in arts if "artifact" in f["path"].lower()] or arts
    return [{"file": f["path"], "sha256_declared": ""} for f in arts], "discovered_files"


def find_required_tables(case: dict, tables_seen: dict) -> tuple[list, str]:
    scope = case.get("organizer_supplied_scope") or {}
    declared = scope.get("required_literal_source_table_ids")
    if isinstance(declared, list) and declared:
        return [str(x) for x in declared], "case.organizer_supplied_scope.required_literal_source_table_ids"
    return sorted(tables_seen), "discovered_table_objects"


def build_index(input_dir: pathlib.Path, case_path: pathlib.Path | None = None) -> dict:
    input_dir = pathlib.Path(input_dir)
    case_path = pathlib.Path(case_path) if case_path else input_dir / "case.json"
    case, case_error = {}, None
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
        if not isinstance(case, dict):
            case, case_error = {}, "case.json root is not an object"
    except Exception as exc:
        case_error = f"cannot read case.json: {exc}"

    files = []
    if input_dir.is_dir():
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file() or p.name in IGNORED_NAMES:
                continue
            if p.name.startswith("."):
                continue
            rel = p.relative_to(input_dir).as_posix()
            suffix = p.suffix.lower()
            if suffix in RASTER_SUFFIXES:
                kind = "raster"
            elif suffix == ".svg":
                kind = "svg"
            elif suffix in (".json",):
                kind = "json"
            elif suffix in (".md", ".txt"):
                kind = "text"
            elif suffix in (".csv", ".tsv"):
                kind = "table_text"
            elif suffix == ".pdf":
                kind = "pdf"
            elif suffix in (".yaml", ".yml"):
                kind = "yaml"
            else:
                kind = "other"
            rec = {"path": rel, "bytes": p.stat().st_size, "kind": kind,
                   "sha256": sha256_file(p)}
            if kind == "raster" and suffix == ".png":
                try:
                    g = png_geometry(p.read_bytes())
                    rec.update({"width": g["width"], "height": g["height"]})
                except Exception:
                    rec["width"] = None
                    rec["height"] = None
            files.append(rec)

    paragraphs, objects, tables_seen, searchable = {}, {}, {}, []
    for f in files:
        p = input_dir / f["path"]
        if f["path"] == "case.json":
            continue
        try:
            if f["kind"] == "json":
                data = json.loads(p.read_text(encoding="utf-8"))
                before = (len(paragraphs), len(objects), len(tables_seen))
                walk_material(data, f["path"], paragraphs, objects, tables_seen)
                if len(paragraphs) > before[0] or len(objects) > before[1] or len(tables_seen) > before[2]:
                    searchable.append({"source_id": f["path"], "paragraph_id": None,
                                       "text": p.read_text(encoding="utf-8", errors="replace")})
            elif f["kind"] in ("text", "table_text", "svg"):
                txt = p.read_text(encoding="utf-8", errors="replace")
                searchable.append({"source_id": f["path"], "paragraph_id": None, "text": txt})
                if f["kind"] == "table_text":
                    import csv, io
                    sep = '\t' if p.suffix.lower()=='.tsv' else ','
                    matrix = list(csv.reader(io.StringIO(txt.lstrip('\ufeff'), newline=''), delimiter=sep, strict=True))
                    if len(matrix)>1 and len(matrix[0])>1:
                        tid = pathlib.Path(f["path"]).stem
                        tables_seen.setdefault(tid, {"table_id": tid, "source": f["path"],
                                                     "raw_object": {"columns":matrix[0], "rows":matrix[1:]}, "raw_text": txt,
                                                     "title": tid})
                        objects.setdefault(tid, {"source": f["path"], "obj": {"id": tid, "text": txt}, "path": "$csv"})
        except Exception as exc:
            f["parse_error"] = str(exc)
    for pid, rec in paragraphs.items():
        searchable.append({"source_id": rec["source"], "paragraph_id": pid, "text": rec["text"]})
    for tid, trec in tables_seen.items():
        if isinstance(trec.get("raw_object"), (dict, list)):
            searchable.append({"source_id": trec["source"], "paragraph_id": tid,
                               "text": json.dumps(trec["raw_object"], ensure_ascii=False, sort_keys=True)})
        if trec.get("raw_text"):
            searchable.append({"source_id": trec["source"], "paragraph_id": tid,
                               "text": trec["raw_text"]})

    # required objects + scope check
    req_imgs, img_src = find_required_images(case, files)
    by_path = {f["path"]: f for f in files}
    by_name = {}
    for f in files:
        by_name.setdefault(pathlib.Path(f["path"]).name, f["path"])
    images_out = []
    for item in req_imgs:
        fpath = item["file"]
        resolved = fpath if fpath in by_path else by_name.get(pathlib.Path(fpath).name)
        rec = {"file": fpath, "resolved_path": resolved, "exists": bool(resolved),
               "sha256_declared": item.get("sha256_declared", ""),
               "actual_sha256": by_path[resolved]["sha256"] if resolved else None,
               "bytes": by_path[resolved]["bytes"] if resolved else None,
               "width": by_path[resolved].get("width") if resolved else None,
               "height": by_path[resolved].get("height") if resolved else None}
        rec["sha256_match"] = (bool(rec["sha256_declared"]) and
                               rec["actual_sha256"] == rec["sha256_declared"])
        images_out.append(rec)

    req_tables, tbl_src = find_required_tables(case, tables_seen)
    idx_min = {"tables_seen": tables_seen, "objects": objects, "paragraphs": paragraphs,
               "searchable": searchable}
    tables_out = []
    for tid in req_tables:
        tables_out.append(extract_table(tid, idx_min))
    # tables discovered but not required -> context only
    extra_tables = [{"table_id": tid, "title": tables_seen[tid].get("title", ""),
                     "source": tables_seen[tid].get("source", "")}
                    for tid in sorted(tables_seen) if tid not in req_tables]

    # image analysis
    images_analysis = []
    for rec in images_out:
        entry = {"file": rec["file"], "resolved_path": rec["resolved_path"],
                 "exists": rec["exists"], "sha256_match": rec["sha256_match"]}
        if rec["resolved_path"]:
            p = input_dir / rec["resolved_path"]
            suffix = p.suffix.lower()
            if suffix == ".png":
                try:
                    entry.update(analyze_raster(p))
                except Exception as exc:
                    entry.update({"decode": "failed", "note_zh": f"analyze_raster failed: {exc}"})
            elif suffix == ".svg":
                try:
                    entry.update(svg_summary(p))
                except Exception as exc:
                    entry.update({"decode": "failed", "note_zh": f"svg summary failed: {exc}"})
            else:
                entry.update({"decode": "unavailable", "raster_decode": "unsupported_stdlib",
                              "note_zh": "该栅格格式需外部解码；本包只登记字节与 sha256，不推断像素内容。"})
        images_analysis.append(entry)

    # unprovided figure gaps: scope statement + any object explicitly marked not provided
    unprovided = []
    scope = case.get("organizer_supplied_scope") or {}
    if scope.get("unprovided_objects"):
        unprovided.append({"kind": "scope_statement",
                           "text": str(scope["unprovided_objects"])})
    for pid, rec in sorted(paragraphs.items()):
        low = rec["text"].lower()
        if any(tok in low for tok in ("not provided", "not supplied", "未提供", "未给", "caption only", "no image")):
            unprovided.append({"kind": "material_mention", "paragraph_id": pid,
                               "source": rec["source"], "excerpt": rec["text"][:300]})

    case_overview = {
        "case_id": case.get("case_id"),
        "topic_id": case.get("topic_id"),
        "topic_title": case.get("topic_title"),
        "domain": case.get("domain"),
        "difficulty": case.get("difficulty"),
        "material_version": case.get("material_version"),
        "case_input_version": case.get("case_input_version"),
        "source": case.get("source"),
        "task_instruction": case.get("task_instruction"),
        "output_contract": case.get("output_contract"),
        "scope_id": scope.get("id"),
        "actual_scientific_domain": scope.get("actual_scientific_domain"),
        "scope_task": scope.get("task"),
        "scope_completion": scope.get("completion"),
        "scope_source_fidelity": scope.get("source_fidelity"),
    }

    index = {
        "schema": SCHEMA_PROBE,
        "tool": {"name": "figure_scan.py", "version": TOOL_VERSION},
        "input_dir": str(input_dir),
        "case_path": str(case_path),
        "case_sha256": sha256_file(case_path) if case_path.is_file() else None,
        "case_error": case_error,
        "case": case_overview,
        "output_contract_keys": list((case.get("output_contract") or {}).keys()),
        "files": files,
        "images": images_out,
        "image_analysis": images_analysis,
        "scope_source": {"required_images": img_src, "required_tables": tbl_src},
        "tables": tables_out,
        "extra_tables": extra_tables,
        "paragraphs": [{"paragraph_id": k, "source": v["source"], "chars": len(v["text"]),
                        "preview": v["text"][:160]} for k, v in sorted(paragraphs.items())],
        "paragraph_texts": {k: v["text"] for k, v in sorted(paragraphs.items())},
        "searchable": searchable,
        "unprovided_objects": unprovided,
        "assets": {"raster_decoder": "stdlib PNG (non-interlaced, bit depth 1/2/4/8/16, colour type 0/2/3/4/6)",
                   "svg": "text extraction (tags + <text>)"},
    }
    return index


def quote_search(index: dict, quote: str) -> list:
    """Find a verbatim quote across indexed material. Returns matches sorted deterministically."""
    out = []
    q = quote or ""
    if not q:
        return out
    for item in index.get("searchable", []):
        text = item.get("text") or ""
        pos = text.find(q)
        if pos >= 0:
            out.append({"source_id": item.get("source_id"),
                        "paragraph_id": item.get("paragraph_id"),
                        "offset": pos, "chars": len(q)})
    return out


def quote_witness(index, quote, source_id='', paragraph_id=''):
    """One material/paragraph pair, never the first global substring hit."""
    if not isinstance(quote,str) or not quote.strip():
        return []
    hits = quote_search(index,quote)
    pairs = {}
    for hit in hits:
        src, pid = hit.get('source_id'), hit.get('paragraph_id')
        if not src or not pid or (source_id and source_id!=src) or (paragraph_id and paragraph_id!=pid):
            continue
        pairs.setdefault((src,pid),hit)
    return list(pairs.values()) if len(pairs)==1 else []


def load_index(work_dir: pathlib.Path, input_dir: pathlib.Path, case_path: pathlib.Path):
    probe_path = pathlib.Path(work_dir) / "probe.json"
    try:
        idx = json.loads(probe_path.read_text(encoding="utf-8"))
        seen = {f['path']:f['sha256'] for f in idx['files']}
        actual = {p.relative_to(input_dir).as_posix():sha256_file(p) for p in input_dir.rglob('*')
                  if p.is_file() and p.name not in IGNORED_NAMES and not p.name.startswith('.')}
        if (idx.get('schema')==SCHEMA_PROBE and idx.get('input_dir')==str(input_dir)
                and idx.get('case_path')==str(case_path) and case_path.is_file()
                and idx.get('case_sha256')==sha256_file(case_path) and seen==actual):
            return idx, "loaded probe.json"
    except Exception:
        pass
    try:
        idx = build_index(input_dir, case_path)
        pathlib.Path(work_dir).mkdir(parents=True, exist_ok=True)
        probe_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                              encoding="utf-8")
        return idx, "rebuilt probe.json"
    except Exception as exc:
        return {"schema": SCHEMA_PROBE, "error": str(exc), "files": [], "images": [],
                "image_analysis": [], "tables": [], "paragraphs": [], "paragraph_texts": {},
                "searchable": [], "unprovided_objects": [], "case": {},
                "output_contract_keys": []}, f"probe failed: {exc}"


# ------------------------------------------------------------------- human summary

def render_probe_summary(index: dict, include_ascii: bool = True) -> str:
    lines = []
    lines.append(f"# figure_scan probe — {index.get('schema')} ({index.get('tool', {}).get('version')})")
    c = index.get("case") or {}
    lines.append(f"case_id={c.get('case_id')} topic={c.get('topic_title')} domain={c.get('domain')}")
    if index.get("case_error"):
        lines.append(f"case_error: {index['case_error']}")
    lines.append(f"files: {len(index.get('files', []))}")
    lines.append(f"paragraphs: {len(index.get('paragraphs', []))}  tables(required): {len(index.get('tables', []))}")
    lines.append("")
    lines.append("## required images (scope)")
    for rec in index.get("images", []):
        flag = "OK" if rec["exists"] and (rec["sha256_match"] or not rec["sha256_declared"]) else "CHECK"
        lines.append(f"- [{flag}] {rec['file']} exists={rec['exists']} size={rec.get('width')}x{rec.get('height')} "
                     f"sha256_match={rec['sha256_match']} actual={str(rec.get('actual_sha256'))[:12]}")
    lines.append("")
    lines.append("## image analysis")
    for a in index.get("image_analysis", []):
        lines.append(f"- {a.get('file')}: decode={a.get('decode')} type_guess={a.get('image_type_guess')} "
                     f"distinct={a.get('distinct_colors_4bit')} local_var={a.get('local_variance')} "
                     f"lines_h={len((a.get('long_lines') or {}).get('horizontal', []))} "
                     f"lines_v={len((a.get('long_lines') or {}).get('vertical', []))}")
        ll = a.get("long_lines") or {}
        if ll.get("horizontal"):
            lines.append("  horizontal lines (px/norm): " + ", ".join(
                f"{x.get('center_px')}px@{x.get('norm')}" for x in ll["horizontal"][:12]))
        if ll.get("vertical"):
            lines.append("  vertical lines (px/norm): " + ", ".join(
                f"{x.get('center_px')}px@{x.get('norm')}" for x in ll["vertical"][:12]))
        if a.get("top_colors"):
            lines.append("  top colors: " + ", ".join(
                f"{t['rgb']}x{t['share']}" for t in a["top_colors"][:4]))
        if a.get("note_zh"):
            lines.append(f"  note: {a['note_zh']}")
        if include_ascii and a.get("ascii"):
            asc = a["ascii"]
            lines.append(f"  ASCII ink map ({asc['cols']}x{asc['rows']}, box={asc['box']}):")
            for row in asc["text"].splitlines():
                lines.append("    " + row)
        if a.get("svg"):
            lines.append(f"  svg texts: {a['svg'].get('texts', [])[:12]}")
    lines.append("")
    lines.append("## required literal tables")
    for t in index.get("tables", []):
        lines.append(f"- {t['table_id']}: found={t['found']} source={t.get('source')} "
                     f"parse={t.get('parse_method')} tabular={t.get('is_tabular')} "
                     f"rows={len(t.get('rows', []))} title={t.get('title', '')[:80]}")
        if t.get("headers"):
            lines.append(f"  headers: {t['headers']}")
            for r in t.get("rows", [])[:6]:
                lines.append(f"  row: {r}")
        elif t.get("raw_text"):
            prev = t["raw_text"].strip().splitlines()[:4]
            for ln in prev:
                lines.append("  text: " + ln[:160])
    lines.append("")
    lines.append("## paragraphs (id / chars / preview)")
    for p in index.get("paragraphs", [])[:60]:
        lines.append(f"- {p['paragraph_id']} [{p['chars']}c] {p['preview'][:110]!r}")
    lines.append("")
    lines.append("## unprovided objects / gaps (do NOT fabricate)")
    for g in index.get("unprovided_objects", [])[:20]:
        lines.append(f"- {g.get('kind')}: {str(g.get('text') or g.get('excerpt'))[:240]}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------- CLI

def cmd_probe(args) -> int:
    input_dir = pathlib.Path(args.input)
    case_path = pathlib.Path(args.input_case) if args.input_case else input_dir / "case.json"
    out_dir = pathlib.Path(args.out or input_dir)
    try:
        index = build_index(input_dir, case_path)
    except Exception as exc:
        index = {"schema": SCHEMA_PROBE, "error": str(exc), "files": [], "images": [],
                 "image_analysis": [], "tables": [], "paragraphs": [], "paragraph_texts": {},
                 "searchable": [], "unprovided_objects": [], "case": {},
                 "output_contract_keys": []}
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "probe.json").write_text(
            json.dumps(index, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        summary = render_probe_summary(index)
        (out_dir / "scan.txt").write_text(summary + "\n", encoding="utf-8")
        print(summary)
        print(f"\n[figure_scan] wrote {out_dir / 'probe.json'} and {out_dir / 'scan.txt'}")
    except Exception as exc:
        print(f"[figure_scan] probe write failed: {exc}")
    return 0


def cmd_render(args) -> int:
    try:
        path = pathlib.Path(args.image)
        try:
            img = load_png(path)
            lum = luminance(img["rgb"], img["width"], img["height"])
        except Exception as exc:
            if path.suffix.lower() == ".svg":
                s = svg_summary(path)
                print(json.dumps(s, ensure_ascii=False, indent=1))
                return 0
            print(f"[figure_scan render] cannot decode {path}: {exc}")
            return 0
        box = [float(x) for x in args.box.split(",")] if args.box else [0.0, 0.0, 1.0, 1.0]
        if len(box) != 4:
            box = [0.0, 0.0, 1.0, 1.0]
        bg_lum = 255
        try:
            hist = {}
            for y in range(0, img["height"], max(1, img["height"] // 80)):
                for x in range(0, img["width"], max(1, img["width"] // 80)):
                    v = lum[y * img["width"] + x] >> 4
                    hist[v] = hist.get(v, 0) + 1
            bg_lum = (max(hist.items(), key=lambda kv: kv[1])[0] << 4) + 8
        except Exception:
            pass
        art = ascii_art(img, lum, None, box[0], box[1], box[2], box[3], args.cols, args.mode, bg_lum)
        print(f"# {path} {img['width']}x{img['height']} mode={args.mode} box={art['box']} "
              f"step_px={art['step_px']}")
        print(art["text"])
    except Exception as exc:
        print(f"[figure_scan render] error: {exc}")
    return 0


def cmd_bars(args) -> int:
    try:
        path = pathlib.Path(args.image)
        img = load_png(path)
        roi = [int(x) for x in args.roi.split(",")]
        cal = []
        for part in args.calib.split(","):
            yp, val = part.split(":")
            cal.append((int(float(yp)), float(val)))
        if len(cal) != 2:
            raise ScanError("--calib expects exactly two yp:value pairs")
        res = detect_bars(img, roi, int(args.baseline), cal[0][0], cal[0][1],
                          cal[1][0], cal[1][1], args.scale, args.threshold)
        res["image"] = str(path)
        text = json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True)
        if args.out:
            pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
    except Exception as exc:
        print(json.dumps({"error": str(exc),
                          "hint": "needs a PNG and --roi x0,y0,x1,y1 --baseline Y --calib 'yp1:v1,yp2:v2'"},
                         ensure_ascii=False))
    return 0


def cmd_quote(args) -> int:
    try:
        idx, how = load_index(pathlib.Path(args.work), pathlib.Path(args.input),
                              pathlib.Path(args.input_case) if args.input_case else pathlib.Path(args.input) / "case.json")
        matches = quote_search(idx, args.text)
        print(json.dumps({"quote": args.text, "matches": matches, "index": how},
                         ensure_ascii=False, indent=1))
    except Exception as exc:
        print(json.dumps({"error": str(exc), "matches": []}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="figure_scan — probe + raster reader (advisory, exit 0).")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("probe")
    p.add_argument("--input", default="/input")
    p.add_argument("--input-case", default=None)
    p.add_argument("--out", default="/app/work")
    p.set_defaults(func=cmd_probe)
    p = sub.add_parser("render")
    p.add_argument("--image", required=True)
    p.add_argument("--box", default="0,0,1,1")
    p.add_argument("--cols", type=int, default=72)
    p.add_argument("--mode", choices=["ink", "lum"], default="ink")
    p.set_defaults(func=cmd_render)
    p = sub.add_parser("bars")
    p.add_argument("--image", required=True)
    p.add_argument("--roi", required=True)
    p.add_argument("--baseline", required=True, type=int)
    p.add_argument("--calib", required=True)
    p.add_argument("--scale", choices=["linear", "log10", "log2"], default="linear")
    p.add_argument("--threshold", type=int, default=30)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_bars)
    p = sub.add_parser("quote")
    p.add_argument("--text", required=True)
    p.add_argument("--input", default="/input")
    p.add_argument("--input-case", default=None)
    p.add_argument("--work", default="/app/work")
    p.set_defaults(func=cmd_quote)
    return ap


def main(argv=None) -> int:
    try:
        args = build_parser().parse_args(argv)
        if not getattr(args, "func", None):
            print(__doc__)
            return 0
        return args.func(args) or 0
    except SystemExit:
        return 0
    except Exception as exc:  # advisory: never fail the run
        print(f"[figure_scan] advisory error: {exc}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
