#!/usr/bin/env python3
"""Visual curve/bar digitizer for the S05 challenge.

Usage:
    python3 digitize.py <image> <meta.json> <output_dir>

The program writes exactly three runtime artifacts into <output_dir>:
data.csv, figure.svg, result.json. PNG decoding works with the Python standard
library alone. Pillow is used when available; ImageMagick/ffmpeg are optional
JPEG fallbacks. All recovered values are visual estimates of the supplied
pixels, not recovered original measurements.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from collections import Counter, defaultdict
from xml.sax.saxutils import escape as xml_escape

VERSION = "2.0.0-runtime-repair"
CSV_HEADER = "series,x,y"
STATUSES = ("success", "partial", "failed")
MAX_DIM = 5000
MIN_ALPHA = 0.20
MAX_RESIDUAL = 82.0
AMBIGUITY_MARGIN = 16.0
MAX_CSV_POINTS = 900
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = MAX_DIM * MAX_DIM * 4 + MAX_DIM

RESERVED_KEYS = {
    "schema_version", "status", "summary", "input", "calibration", "series",
    "case_id", "warnings", "uncertainty", "evidence", "artifacts", "digitization",
    "contract_preserved",
}

NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "green": (0, 128, 0), "blue": (0, 0, 255), "orange": (255, 165, 0),
    "purple": (128, 0, 128), "gray": (128, 128, 128), "grey": (128, 128, 128),
    "yellow": (255, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255),
    "brown": (165, 42, 42), "pink": (255, 192, 203), "navy": (0, 0, 128),
    "teal": (0, 128, 128), "lime": (0, 255, 0), "olive": (128, 128, 0),
    "maroon": (128, 0, 0), "silver": (192, 192, 192),
}


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------

def is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def as_float(value):
    if is_num(value):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace(",", ".")
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def first_key(mapping, keys, default=None):
    if not isinstance(mapping, dict):
        return default
    for key in keys:
        if key in mapping:
            return mapping[key]
    return default


def clamp(value, lo, hi):
    return max(lo, min(hi, value))


def finite_or(value, fallback=0.0):
    return float(value) if is_num(value) else float(fallback)


def round6(value):
    if not is_num(value):
        return "0"
    return ("%.6g" % float(value))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clean_text(value, limit=500):
    if not isinstance(value, str):
        value = str(value) if value is not None else ""
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
    return value[:limit]


def unique_name(name, used):
    base = clean_text(name, 120).strip() or "series"
    candidate = base
    index = 2
    while candidate in used:
        candidate = "%s [%d]" % (base, index)
        index += 1
    used.add(candidate)
    return candidate


# ---------------------------------------------------------------------------
# install-free image decoding
# ---------------------------------------------------------------------------

class RasterImage:
    """Minimal RGB image interface used by the extraction code."""

    def __init__(self, width, height, pixels, format_name="unknown", backend="stdlib"):
        self.size = (int(width), int(height))
        self.width = int(width)
        self.height = int(height)
        self._pixels = bytes(pixels)
        self.format = format_name
        self.backend = backend
        self.mode = "RGB"
        self.info = {}

    def getpixel(self, xy):
        x, y = int(xy[0]), int(xy[1])
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            raise IndexError("pixel outside image")
        index = (y * self.width + x) * 3
        return tuple(self._pixels[index:index + 3])

    def load(self):
        return self

    def __getitem__(self, xy):
        return self.getpixel(xy)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_stdlib(path):
    file_size = os.path.getsize(path)
    if file_size > MAX_INPUT_BYTES:
        raise ValueError("PNG file exceeds %d-byte runtime limit" % MAX_INPUT_BYTES)
    with open(path, "rb") as handle:
        header = handle.read(33)
    if not header.startswith(b"\x89PNG\r\n\x1a\n") or header[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    pre_width, pre_height = struct.unpack(">II", header[16:24])
    if pre_width <= 0 or pre_height <= 0 or pre_width > MAX_DIM or pre_height > MAX_DIM:
        raise ValueError("PNG dimensions %sx%s exceed the %s-pixel side limit" % (pre_width, pre_height, MAX_DIM))
    data = open(path, "rb").read()
    pos = 8
    width = height = bit_depth = color_type = interlace = None
    palette = None
    transparency = None
    compressed = bytearray()
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", payload)
            if compression != 0 or filtering != 0:
                raise ValueError("unsupported PNG compression/filter method")
        elif kind == b"PLTE":
            palette = [tuple(payload[i:i + 3]) for i in range(0, len(payload), 3)]
        elif kind == b"tRNS":
            transparency = bytes(payload)
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break
    if not width or not height:
        raise ValueError("PNG has no IHDR")
    if bit_depth != 8 or interlace != 0:
        raise ValueError("stdlib PNG decoder supports 8-bit non-interlaced PNG only")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ValueError("unsupported PNG color type %s" % color_type)
    stride = width * channels
    expected = height * (stride + 1)
    if expected > MAX_DECODED_BYTES:
        raise ValueError("decoded PNG exceeds runtime memory limit")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(bytes(compressed), expected + 1)
    if len(raw) > expected or decoder.unconsumed_tail:
        raise ValueError("PNG expands beyond its declared dimensions")
    raw += decoder.flush()
    if len(raw) != expected or not decoder.eof:
        raise ValueError("truncated or oversized PNG pixel data")
    previous = bytearray(stride)
    rows = []
    offset = 0
    for _y in range(height):
        filter_type = raw[offset]
        source = raw[offset + 1:offset + 1 + stride]
        offset += stride + 1
        row = bytearray(stride)
        for i, value in enumerate(source):
            left = row[i - channels] if i >= channels else 0
            up = previous[i]
            upper_left = previous[i - channels] if i >= channels else 0
            if filter_type == 0:
                decoded = value
            elif filter_type == 1:
                decoded = value + left
            elif filter_type == 2:
                decoded = value + up
            elif filter_type == 3:
                decoded = value + ((left + up) // 2)
            elif filter_type == 4:
                decoded = value + _paeth(left, up, upper_left)
            else:
                raise ValueError("unsupported PNG row filter %s" % filter_type)
            row[i] = decoded & 255
        rows.append(row)
        previous = row
    pixels = bytearray()
    for row in rows:
        for x in range(width):
            base = x * channels
            if color_type == 0:
                r = g = b = row[base]
                alpha = transparency[1] if transparency and len(transparency) >= 2 and row[base] == transparency[1] else 255
            elif color_type == 2:
                r, g, b = row[base:base + 3]
                alpha = 255
            elif color_type == 3:
                index = row[base]
                if not palette or index >= len(palette):
                    raise ValueError("PNG palette index is invalid")
                r, g, b = palette[index]
                alpha = transparency[index] if transparency and index < len(transparency) else 255
            elif color_type == 4:
                r = g = b = row[base]
                alpha = row[base + 1]
            else:
                r, g, b, alpha = row[base:base + 4]
            if alpha < 255:
                r = (r * alpha + 255 * (255 - alpha)) // 255
                g = (g * alpha + 255 * (255 - alpha)) // 255
                b = (b * alpha + 255 * (255 - alpha)) // 255
            pixels.extend((r, g, b))
    return RasterImage(width, height, pixels, "PNG", "stdlib-png")


def _ppm_token(data, position):
    length = len(data)
    while position < length:
        if data[position:position + 1] == b"#":
            while position < length and data[position:position + 1] not in (b"\n", b"\r"):
                position += 1
        elif data[position:position + 1].isspace():
            position += 1
        else:
            break
    start = position
    while position < length and not data[position:position + 1].isspace():
        position += 1
    return data[start:position], position


def decode_ppm(data, backend):
    token, pos = _ppm_token(data, 0)
    if token != b"P6":
        raise ValueError("external decoder did not emit PPM P6")
    width_token, pos = _ppm_token(data, pos)
    height_token, pos = _ppm_token(data, pos)
    max_token, pos = _ppm_token(data, pos)
    width, height, max_value = int(width_token), int(height_token), int(max_token)
    while pos < len(data) and data[pos:pos + 1].isspace():
        pos += 1
    if max_value != 255:
        raise ValueError("PPM max value must be 255")
    pixels = data[pos:pos + width * height * 3]
    if len(pixels) != width * height * 3:
        raise ValueError("truncated PPM data")
    return RasterImage(width, height, pixels, "PPM", backend)


def _decoder_file_limit():
    try:
        import resource
    except Exception:
        return
    limits = [("RLIMIT_FSIZE", MAX_DECODED_BYTES)]
    memory_limit = 256 * 1024 * 1024
    for name in ("RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_RSS"):
        if hasattr(resource, name):
            limits.append((name, memory_limit))
    for name, value in limits:
        try:
            resource_id = getattr(resource, name)
            _soft, hard = resource.getrlimit(resource_id)
            new_soft = min(value, hard) if hard != resource.RLIM_INFINITY else value
            resource.setrlimit(resource_id, (new_soft, hard))
        except Exception:
            pass


def decode_external(path):
    commands = []
    if shutil.which("magick"):
        commands.append(("ImageMagick-magick", ["magick", path, "ppm:-"]))
    if shutil.which("convert"):
        commands.append(("ImageMagick-convert", ["convert", path, "ppm:-"]))
    if shutil.which("ffmpeg"):
        commands.append(("ffmpeg", ["ffmpeg", "-v", "error", "-i", path, "-f", "image2pipe", "-vcodec", "ppm", "-"]))
    errors = []
    for backend, command in commands:
        try:
            with tempfile.NamedTemporaryFile(prefix="curve-decoder-", suffix=".ppm") as handle:
                proc = subprocess.run(command, stdout=handle, stderr=subprocess.PIPE, timeout=45,
                                      preexec_fn=_decoder_file_limit if os.name == "posix" else None)
                handle.flush()
                size = os.path.getsize(handle.name)
                if size > MAX_DECODED_BYTES:
                    raise ValueError("decoder output exceeds runtime limit")
                if proc.returncode == 0:
                    handle.seek(0)
                    return decode_ppm(handle.read(), backend)
                errors.append("%s rc=%s" % (backend, proc.returncode))
        except Exception as exc:
            errors.append("%s: %s" % (backend, clean_text(exc, 100)))
    raise ValueError("no usable external decoder (%s)" % "; ".join(errors or ["none installed"]))


def decode_image(path):
    errors = []
    file_size = os.path.getsize(path)
    if file_size > MAX_INPUT_BYTES:
        raise ValueError("input image exceeds %d-byte runtime limit" % MAX_INPUT_BYTES)
    force_stdlib = os.environ.get("CURVE_DIGITIZER_FORCE_STDLIB") == "1"
    if str(path).lower().endswith(".png"):
        with open(path, "rb") as handle:
            header = handle.read(24)
        if header.startswith(b"\x89PNG\r\n\x1a\n") and header[12:16] == b"IHDR":
            width, height = struct.unpack(">II", header[16:24])
            if width <= 0 or height <= 0 or width > MAX_DIM or height > MAX_DIM:
                raise ValueError("PNG dimensions %sx%s exceed the %s-pixel side limit" % (width, height, MAX_DIM))
    if not force_stdlib:
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as opened:
                format_name = opened.format
                if opened.width > MAX_DIM or opened.height > MAX_DIM:
                    raise ValueError("image dimensions exceed %d pixels per side" % MAX_DIM)
                image = ImageOps.exif_transpose(opened)
                image.load()
                if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                    rgba = image.convert("RGBA")
                    background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    image = Image.alpha_composite(background, rgba).convert("RGB")
                else:
                    image = image.convert("RGB")
                image.format = format_name
                image.backend = "Pillow"
                return image, format_name, "Pillow"
        except Exception as exc:
            errors.append("Pillow: %s" % clean_text(exc, 140))
    if str(path).lower().endswith(".png"):
        try:
            image = decode_png_stdlib(path)
            return image, "PNG", image.backend
        except Exception as exc:
            errors.append("stdlib PNG: %s" % clean_text(exc, 140))
    try:
        image = decode_external(path)
        return image, os.path.splitext(path)[1].lstrip(".").upper(), image.backend
    except Exception as exc:
        errors.append("external: %s" % clean_text(exc, 140))
    raise ValueError("; ".join(errors))


# ---------------------------------------------------------------------------
# metadata parsing
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle, parse_constant=_reject_constant)


def _reject_constant(value):
    raise ValueError("non-finite JSON number: %s" % value)


def parse_color(value):
    """Return an (r, g, b) tuple or None.  Accepts common metadata aliases."""
    if isinstance(value, dict):
        r = first_key(value, ("r", "red"))
        g = first_key(value, ("g", "green"))
        b = first_key(value, ("b", "blue"))
        if r is not None and g is not None and b is not None:
            return _color_tuple(r, g, b)
        value = first_key(value, ("hex", "color", "colour", "value"))
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        return _color_tuple(value[0], value[1], value[2])
    if isinstance(value, str):
        text = value.strip().lower()
        if text in NAMED_COLORS:
            return NAMED_COLORS[text]
        match = re.fullmatch(r"rgba?\(([^)]+)\)", text)
        if match:
            parts = [p.strip() for p in match.group(1).split(",")]
            if len(parts) >= 3:
                return _color_tuple(parts[0], parts[1], parts[2])
        text = text.lstrip("#")
        if re.fullmatch(r"[0-9a-f]{3}", text):
            return tuple(int(c * 2, 16) for c in text)
        if re.fullmatch(r"[0-9a-f]{4}", text):
            return tuple(int(c * 2, 16) for c in text[:3])
        if re.fullmatch(r"[0-9a-f]{6}", text):
            return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
        if re.fullmatch(r"[0-9a-f]{8}", text):
            return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
        if "," in text:
            parts = [p.strip().lstrip("#") for p in text.split(",")]
            if len(parts) >= 3 and all(re.fullmatch(r"[0-9a-f]{1,2}", p) for p in parts[:3]):
                return tuple(int(p, 16) for p in parts[:3])
    return None


def _color_tuple(r, g, b):
    values = []
    for item in (r, g, b):
        number = as_float(item)
        if number is None:
            return None
        values.append(int(round(clamp(number, 0, 255))))
    return tuple(values)


def color_hex(rgb):
    if not rgb:
        return None
    return "#%02x%02x%02x" % tuple(int(clamp(c, 0, 255)) for c in rgb)


def normalize_scale(value):
    text = clean_text(value, 40).lower().replace("-", "_").replace(" ", "_")
    if text in ("log", "log10", "logarithmic", "logarithm", "log_scale"):
        return "log"
    if text in ("normalized", "normalised", "proportional", "proportion",
                "fraction", "fraction_of_height", "height_fraction", "percent",
                "percentage", "relative", "normalized_height"):
        return "normalized"
    if text in ("linear", "lin", "line", "decimal", "plain", ""):
        return "linear"
    return text or "linear"


def normalize_type(value):
    text = clean_text(value, 40).lower().replace("-", "_").replace(" ", "_")
    if text in ("bar", "bars", "column", "columns", "vertical_bar", "verticalbar",
                "histogram", "bar_chart", "column_chart"):
        return "bar"
    if text in ("line", "lines", "curve", "curves", "polyline", "line_chart"):
        return "line"
    return text or ""


def find_plot(meta):
    for key in ("plot", "chart", "figure", "plot_area", "canvas"):
        value = meta.get(key)
        if isinstance(value, dict):
            return value
    return {}


def find_series_list(meta, plot):
    value = first_key(meta, ("series", "data_series", "datasets", "curves", "items", "lines"))
    if value is None:
        value = first_key(plot, ("series", "data_series", "datasets", "curves", "items", "lines"))
    if isinstance(value, dict):
        items = []
        for name, config in value.items():
            if isinstance(config, dict):
                item = dict(config)
                item.setdefault("name", name)
            else:
                item = {"name": name, "color": config}
            items.append(item)
        return items
    if isinstance(value, list):
        return value
    return []


def parse_series(meta, plot, warnings):
    raw = find_series_list(meta, plot)
    root_type = normalize_type(first_key(meta, ("chart_type", "type", "kind"),
                                         first_key(plot, ("chart_type", "type", "kind"), "")))
    used = set()
    series = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            warnings.append("series[%d] is not an object and was ignored" % index)
            continue
        name = unique_name(first_key(item, ("name", "label", "id", "title", "series")), used)
        color_value = first_key(item, ("color", "colour", "hex", "rgb", "stroke",
                                       "fill", "line_color", "bar_color", "color_hex"))
        color = parse_color(color_value)
        if color is None and color_value is not None:
            warnings.append("series %r has an unreadable color %r" % (name, color_value))
        stype = normalize_type(first_key(item, ("type", "chart_type", "kind", "geometry", "mode", "symbol"), ""))
        if not stype:
            stype = root_type or "line"
        width = as_float(first_key(item, ("width", "linewidth", "line_width", "stroke_width", "thickness"), 2.0))
        width = clamp(width if width is not None else 2.0, 0.5, 30.0)
        marker = first_key(item, ("marker", "markers", "points", "show_markers"), None)
        baseline = as_float(first_key(item, ("baseline", "base", "bottom", "zero", "bar_baseline"), None))
        series.append({
            "index": index,
            "name": name,
            "color": color,
            "color_value": color_value,
            "type": stype if stype in ("line", "bar") else "line",
            "width": width,
            "marker": bool(marker) if marker is not None else False,
            "baseline": baseline,
        })
    return series


def parse_axis(meta, plot, which, warnings):
    axis = first_key(plot, (which + "_axis", which + "axis", which), None)
    if not isinstance(axis, dict):
        for container in (plot, meta):
            if isinstance(container, dict) and isinstance(container.get("axes"), dict):
                candidate = container["axes"].get(which)
                if isinstance(candidate, dict):
                    axis = candidate
                    break
    if not isinstance(axis, dict):
        axis = {}
    prefix = which + "_"
    aliases = {
        "scale": (prefix + "scale", prefix + "type", "scale", "axis_scale", "scale_type"),
        "min": (prefix + "min", "min", "minimum", "lo", "low", "start", "from",
                prefix + "minimum"),
        "max": (prefix + "max", "max", "maximum", "hi", "high", "end", "to",
                prefix + "maximum"),
        "label": (prefix + "label", "label", "name", "title", "axis_label", "caption"),
        "unit": (prefix + "unit", "unit", "units"),
        "invert": (prefix + "invert", "invert", "inverted", "reverse", "flipped"),
    }
    axis_type = first_key(axis, ("type", "axis_type", "kind"))
    scale_value = first_key(axis, aliases["scale"], None)
    if scale_value is None and axis_type is not None:
        candidate_scale = normalize_scale(axis_type)
        if candidate_scale in ("linear", "log", "normalized"):
            scale_value = axis_type
    if scale_value is None:
        scale_value = first_key(meta, aliases["scale"], "linear")
    scale = normalize_scale(scale_value)
    if scale not in ("linear", "log", "normalized"):
        warnings.append("%s axis scale %r is unsupported; linear was used" % (which, scale_value))
        scale = "linear"
    lo = as_float(first_key(axis, aliases["min"]))
    hi = as_float(first_key(axis, aliases["max"]))
    if lo is None or hi is None:
        domain = first_key(axis, ("domain", "range", "limits", "values"), None)
        if isinstance(domain, (list, tuple)) and len(domain) >= 2:
            lo2, hi2 = as_float(domain[0]), as_float(domain[1])
            lo = lo if lo is not None else lo2
            hi = hi if hi is not None else hi2
        elif isinstance(domain, dict):
            lo = lo if lo is not None else as_float(first_key(domain, ("min", "lo", "start")))
            hi = hi if hi is not None else as_float(first_key(domain, ("max", "hi", "end")))
    if lo is None:
        lo = as_float(first_key(meta, aliases["min"]))
    if hi is None:
        hi = as_float(first_key(meta, aliases["max"]))
    if scale == "normalized" and lo is None and hi is None:
        lo, hi = 0.0, 1.0
    if lo is not None and hi is not None and lo > hi:
        warnings.append("%s axis min > max; values were swapped" % which)
        lo, hi = hi, lo
    label = first_key(axis, aliases["label"], first_key(meta, aliases["label"], which))
    unit = first_key(axis, aliases["unit"], first_key(meta, aliases["unit"], ""))
    invert_value = first_key(axis, aliases["invert"], False)
    invert = bool(invert_value) if not isinstance(invert_value, str) else invert_value.lower() in ("1", "true", "yes")
    anchors = parse_anchors(axis, plot, meta, which, warnings)
    return {
        "scale": scale, "min": lo, "max": hi,
        "label": clean_text(label or which, 120),
        "unit": clean_text(unit or "", 40),
        "invert": invert, "anchors": anchors,
    }


def parse_anchors(axis, plot, meta, which, warnings):
    raw = first_key(axis, ("anchors", "pixel_anchors", "calibration_points", "ticks",
                           "anchor_points", "pixel_value_pairs"), None)
    if raw is None:
        raw = first_key(plot, (which + "_anchors", which + "_pixel_anchors"), None)
    if raw is None:
        raw = first_key(meta, (which + "_anchors", which + "_pixel_anchors"), None)
    anchors = []
    if isinstance(raw, dict):
        # {pixel: value, ...}
        for key, value in raw.items():
            pixel, val = as_float(key), as_float(value)
            if pixel is not None and val is not None:
                anchors.append((pixel, val))
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                pixel = as_float(first_key(item, ("pixel", "px", "x", "p", "image", "screen")))
                value = as_float(first_key(item, ("value", "val", "v", "data", which, "y")))
                if pixel is not None and value is not None:
                    anchors.append((pixel, value))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                pixel, value = as_float(item[0]), as_float(item[1])
                if pixel is not None and value is not None:
                    anchors.append((pixel, value))
    anchors = sorted(set(anchors), key=lambda pair: pair[0])
    if len(anchors) == 1:
        warnings.append("%s axis has only one anchor; it was ignored" % which)
        anchors = []
    return anchors


def parse_bounds(meta, plot, width, height, warnings):
    candidates = []
    for container in (plot, meta):
        if not isinstance(container, dict):
            continue
        for key in ("pixel_bounds", "pixel_plot_bounds", "plot_pixel_bounds",
                    "bounds", "pixel_area", "plot_area", "plot_bounds",
                    "axes_bounds", "plot_rect", "frame", "calibration_bounds"):
            if key in container:
                candidates.append(container[key])
        calibration = container.get("calibration")
        if isinstance(calibration, dict):
            for key in ("pixel_bounds", "bounds", "plot_bounds", "plot_rect"):
                if key in calibration:
                    candidates.append(calibration[key])
    for candidate in candidates:
        parsed = _parse_bounds_value(candidate)
        if parsed is None:
            continue
        left, top, right, bottom = parsed
        if max(left, right) <= 1.0 and max(top, bottom) <= 1.0:
            # Normalized fractions are accepted.
            left, right = left * width, right * width
            top, bottom = top * height, bottom * height
        if left > right:
            left, right = right, left
        if top > bottom:
            top, bottom = bottom, top
        if left < -4 or top < -4 or right > width + 4 or bottom > height + 4:
            warnings.append("pixel bounds fall outside the image and were ignored")
            continue
        left = int(round(clamp(left, 0, width - 1)))
        right = int(round(clamp(right, 0, width - 1)))
        top = int(round(clamp(top, 0, height - 1)))
        bottom = int(round(clamp(bottom, 0, height - 1)))
        if right - left < 30 or bottom - top < 30:
            warnings.append("pixel bounds are too small and were ignored")
            continue
        return {"left": left, "top": top, "right": right, "bottom": bottom,
                "source": "explicit_bounds", "confidence": 0.92}
    return None


def _parse_bounds_value(value):
    if isinstance(value, dict):
        nested = {}
        for key, val in value.items():
            if isinstance(val, (list, tuple)) and len(val) >= 2:
                nested[key] = val
        if nested:
            xvals = first_key(nested, ("x", "horizontal", "xs"))
            yvals = first_key(nested, ("y", "vertical", "ys"))
            if xvals is not None and yvals is not None:
                l, r = as_float(xvals[0]), as_float(xvals[1])
                t, b = as_float(yvals[0]), as_float(yvals[1])
                if None not in (l, r, t, b):
                    return (l, t, r, b)
        keys = {
            "left": ("left", "l", "x0", "x_min", "xmin", "px_left", "plot_left", "start_x"),
            "right": ("right", "r", "x1", "x_max", "xmax", "px_right", "plot_right", "end_x"),
            "top": ("top", "t", "y0", "y_min", "ymin", "px_top", "plot_top", "start_y"),
            "bottom": ("bottom", "b", "y1", "y_max", "ymax", "px_bottom", "plot_bottom", "end_y"),
        }
        found = {}
        for name, aliases in keys.items():
            found[name] = as_float(first_key(value, aliases))
        if all(found[k] is not None for k in keys):
            return (found["left"], found["top"], found["right"], found["bottom"])
        left, top = found["left"], found["top"]
        bw = as_float(first_key(value, ("width", "w", "plot_width")))
        bh = as_float(first_key(value, ("height", "h", "plot_height")))
        if left is not None and top is not None and bw is not None and bh is not None:
            return (left, top, left + bw, top + bh)
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        nums = [as_float(v) for v in value[:4]]
        if all(v is not None for v in nums):
            a, b, c, d = nums
            if a < c and b < d:
                return (a, b, c, d)       # left, top, right, bottom
            if a < b and c < d:
                return (a, c, b, d)       # left, right, top, bottom
    return None


# ---------------------------------------------------------------------------
# frame inference
# ---------------------------------------------------------------------------

def _line_pixel(pixel):
    if not isinstance(pixel, tuple) or len(pixel) < 3:
        return False
    r, g, b = pixel[0], pixel[1], pixel[2]
    return (max(r, g, b) - min(r, g, b) <= 34) and ((r + g + b) / 3.0 <= 212)


def infer_frame(img, width, height, warnings):
    pixels = img.load()
    row_hits = []
    col_hits = []
    for y in range(height):
        best_start = -1
        best_len = 0
        run_start = -1
        for x in range(width):
            if _line_pixel(pixels[x, y]):
                if run_start < 0:
                    run_start = x
            elif run_start >= 0:
                if x - run_start > best_len:
                    best_len, best_start = x - run_start, run_start
                run_start = -1
        if run_start >= 0 and width - run_start > best_len:
            best_len, best_start = width - run_start, run_start
        if best_len >= 0.42 * width:
            row_hits.append({"pos": y, "start": best_start, "end": best_start + best_len - 1,
                             "len": best_len})
    for x in range(width):
        best_start = -1
        best_len = 0
        run_start = -1
        for y in range(height):
            if _line_pixel(pixels[x, y]):
                if run_start < 0:
                    run_start = y
            elif run_start >= 0:
                if y - run_start > best_len:
                    best_len, best_start = y - run_start, run_start
                run_start = -1
        if run_start >= 0 and height - run_start > best_len:
            best_len, best_start = height - run_start, run_start
        if best_len >= 0.42 * height:
            col_hits.append({"pos": x, "start": best_start, "end": best_start + best_len - 1,
                             "len": best_len})
    row_hits = _merge_line_hits(row_hits)
    col_hits = _merge_line_hits(col_hits)
    if not row_hits or not col_hits:
        return None
    top_hit = next((hit for hit in row_hits if hit["pos"] < height * 0.5), None)
    bottom_hit = next((hit for hit in reversed(row_hits) if hit["pos"] > height * 0.5), None)
    left_hit = next((hit for hit in col_hits if hit["pos"] < width * 0.5), None)
    right_hit = next((hit for hit in reversed(col_hits) if hit["pos"] > width * 0.5), None)
    if top_hit is None and bottom_hit is None:
        return None
    if left_hit is None and right_hit is None:
        return None
    left = left_hit["pos"] if left_hit else min(hit["start"] for hit in row_hits)
    right = right_hit["pos"] if right_hit else max(hit["end"] for hit in row_hits)
    top = top_hit["pos"] if top_hit else min(hit["start"] for hit in col_hits)
    bottom = bottom_hit["pos"] if bottom_hit else max(hit["end"] for hit in col_hits)
    if right - left < 30 or bottom - top < 30:
        return None
    if not (0 <= left < right < width and 0 <= top < bottom < height):
        return None
    sides = sum(hit is not None for hit in (top_hit, bottom_hit, left_hit, right_hit))
    length_score = 0.0
    count = 0
    for hit in (top_hit, bottom_hit):
        if hit:
            length_score += clamp(hit["len"] / max(1.0, right - left), 0, 1)
            count += 1
    for hit in (left_hit, right_hit):
        if hit:
            length_score += clamp(hit["len"] / max(1.0, bottom - top), 0, 1)
            count += 1
    length_score = length_score / max(1, count)
    confidence = clamp(0.42 + 0.11 * sides + 0.20 * length_score, 0, 0.88)
    if sides < 3:
        warnings.append("plot frame inferred from %d strong spine(s); bounds are approximate" % sides)
    return {"left": int(left), "top": int(top), "right": int(right),
            "bottom": int(bottom), "source": "inferred_frame",
            "confidence": round(confidence, 4),
            "sides": sides, "spines": {
                "top": bool(top_hit), "bottom": bool(bottom_hit),
                "left": bool(left_hit), "right": bool(right_hit)}}


def _merge_line_hits(hits):
    if not hits:
        return []
    hits = sorted(hits, key=lambda hit: hit["pos"])
    merged = []
    group = [hits[0]]
    for hit in hits[1:]:
        if hit["pos"] - group[-1]["pos"] <= 2:
            group.append(hit)
        else:
            merged.append(max(group, key=lambda item: item["len"]))
            group = [hit]
    merged.append(max(group, key=lambda item: item["len"]))
    return merged


# ---------------------------------------------------------------------------
# image analysis
# ---------------------------------------------------------------------------

def estimate_background(img, width, height):
    pixels = img.load()
    counts = Counter()
    step_x = max(1, width // 80)
    step_y = max(1, height // 80)
    for y in range(0, height, step_y):
        for x in range(0, width, step_x):
            counts[pixels[x, y]] += 1
    if not counts:
        return (255, 255, 255)
    return counts.most_common(1)[0][0]


def infer_single_color(img, bounds, bg, warnings):
    pixels = img.load()
    left, top, right, bottom = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
    counts = Counter()
    sx = max(1, (right - left) // 220)
    sy = max(1, (bottom - top) // 220)
    for y in range(top + 2, bottom - 1, sy):
        for x in range(left + 2, right - 1, sx):
            pixel = pixels[x, y]
            if _rgb_distance(pixel, bg) < 28:
                continue
            if max(pixel) - min(pixel) < 24:
                continue
            counts[(pixel[0] // 16 * 16, pixel[1] // 16 * 16, pixel[2] // 16 * 16)] += 1
    if not counts:
        return None
    rgb, count = counts.most_common(1)[0]
    if count < 8:
        return None
    rgb = tuple(int(clamp(c + 8, 0, 255)) for c in rgb)
    warnings.append("single-series color was inferred from the image as %s" % color_hex(rgb))
    return rgb


def _rgb_distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def classify_pixels(img, bounds, series, bg, warnings):
    pixels = img.load()
    left, top, right, bottom = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
    valid = []
    for item in series:
        color = item.get("color")
        if not color:
            continue
        vector = (color[0] - bg[0], color[1] - bg[1], color[2] - bg[2])
        norm2 = vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2
        if norm2 < 400:
            warnings.append("series %r color is too close to the background" % item["name"])
            continue
        if max(color) - min(color) <= 24:
            warnings.append("series %r uses a neutral color; axes or text may contaminate extraction"
                            % item["name"])
        valid.append((item, vector, norm2))
    points = {item["name"]: [] for item in series}
    ambiguous = {item["name"]: 0 for item in series}
    if not valid:
        return points, ambiguous
    for y in range(top + 1, bottom):
        for x in range(left + 1, right):
            pixel = pixels[x, y]
            if _rgb_distance(pixel, bg) <= 12:
                continue
            pixel_chroma = max(pixel) - min(pixel)
            best = None
            second_score = None
            best_alpha = 0.0
            for item, vector, norm2 in valid:
                color = item["color"]
                # A neutral axis, tick label, or frame must not be claimed by a
                # saturated series merely because its RGB projection is close.
                if pixel_chroma < 18 and (max(color) - min(color)) > 24:
                    continue
                dx, dy, dz = pixel[0] - bg[0], pixel[1] - bg[1], pixel[2] - bg[2]
                t = (dx * vector[0] + dy * vector[1] + dz * vector[2]) / norm2
                if t < MIN_ALPHA:
                    continue
                t = clamp(t, 0.0, 1.0)
                expected = (bg[0] + t * vector[0], bg[1] + t * vector[1], bg[2] + t * vector[2])
                residual = _rgb_distance(pixel, expected)
                if residual > MAX_RESIDUAL:
                    continue
                score = residual + (1.0 - t) * 26.0
                if best is None or score < best[0]:
                    if best is not None:
                        second_score = best[0] if second_score is None else min(second_score, best[0])
                    best = (score, residual, item, t)
                else:
                    second_score = score if second_score is None else min(second_score, score)
            if best is None:
                continue
            score, residual, item, alpha = best
            if score > 92:
                continue
            points[item["name"]].append((x, y, alpha, residual))
            if second_score is not None and second_score - score < AMBIGUITY_MARGIN:
                ambiguous[item["name"]] += 1
    return points, ambiguous


def find_components(point_list):
    pixel_set = set((x, y) for x, y, _a, _r in point_list)
    unseen = set(pixel_set)
    components = []
    while unseen:
        seed = unseen.pop()
        stack = [seed]
        comp = [seed]
        while stack:
            x, y = stack.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    neighbor = (x + dx, y + dy)
                    if neighbor in unseen:
                        unseen.remove(neighbor)
                        stack.append(neighbor)
                        comp.append(neighbor)
        components.append(comp)
    return components


def explicit_legend_bounds(meta, plot, width, height):
    region = first_key(meta, ("legend_bounds", "legend_pixel_bounds"), None)
    legend = first_key(plot, ("legend", "key"), None)
    if region is None and isinstance(legend, dict):
        region = first_key(legend, ("pixel_bounds", "bounds", "pixel_area", "rect"), None)
        if region is None and legend.get("exclude") is True:
            position = clean_text(first_key(legend, ("position", "location", "loc"), "upper right"), 40).lower()
            if "right" in position:
                region = {"left": width * 0.66, "top": 0, "right": width, "bottom": height * 0.30}
            elif "left" in position:
                region = {"left": 0, "top": 0, "right": width * 0.34, "bottom": height * 0.30}
    if region is None:
        return None
    parsed = _parse_bounds_value(region)
    if parsed is None:
        return None
    left, top, right, bottom = parsed
    if max(left, right) <= 1.0 and max(top, bottom) <= 1.0:
        left, right = left * width, right * width
        top, bottom = top * height, bottom * height
    return {"left": int(round(left)), "top": int(round(top)),
            "right": int(round(right)), "bottom": int(round(bottom))}


def remove_legend_points(points, bounds, explicit_region, stype, warnings):
    removed = 0
    if explicit_region:
        kept = []
        for point in points:
            x, y = point[0], point[1]
            if (explicit_region["left"] <= x <= explicit_region["right"] and
                    explicit_region["top"] <= y <= explicit_region["bottom"]):
                removed += 1
            else:
                kept.append(point)
        points = kept
    if not points:
        return points, removed
    components = find_components(points)
    if len(components) <= 1:
        return points, removed
    comp_info = []
    for comp in components:
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        comp_info.append({
            "pixels": comp, "area": len(comp),
            "minx": min(xs), "maxx": max(xs), "miny": min(ys), "maxy": max(ys),
        })
    largest = max(info["area"] for info in comp_info)
    plot_w = max(1, bounds["right"] - bounds["left"])
    plot_h = max(1, bounds["bottom"] - bounds["top"])
    plot_area = plot_w * plot_h
    drop = set()
    for info in comp_info:
        width = info["maxx"] - info["minx"] + 1
        height = info["maxy"] - info["miny"] + 1
        cx = (info["minx"] + info["maxx"]) / 2.0
        cy = (info["miny"] + info["maxy"]) / 2.0
        in_top_corner = cy < bounds["top"] + plot_h * 0.34 and (
            cx < bounds["left"] + plot_w * 0.38 or cx > bounds["right"] - plot_w * 0.38)
        small = info["area"] <= max(36, plot_area * 0.0045) and width <= max(28, plot_w * 0.10) \
            and height <= max(20, plot_h * 0.10)
        subordinate = largest >= max(info["area"] * 4, info["area"] + 80)
        if in_top_corner and small and subordinate:
            drop.add(id(info))
            removed += info["area"]
        elif stype == "line" and in_top_corner and small and width >= height * 1.4 and largest > info["area"]:
            drop.add(id(info))
            removed += info["area"]
    if drop:
        warnings.append("excluded %d series-colored pixel(s) in small corner components (probable legend)" % removed)
        keep = set()
        for info in comp_info:
            if id(info) not in drop:
                keep.update(info["pixels"])
        points = [p for p in points if (p[0], p[1]) in keep]
    return points, removed


def extract_line(points, bounds, ambig_count, max_gap=None):
    left, top, right, bottom = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
    plot_w = max(1, right - left)
    plot_h = max(1, bottom - top)
    if max_gap is None:
        max_gap = int(clamp(round(plot_w * 0.018), 2, 10))
    columns = defaultdict(list)
    for x, y, alpha, _residual in points:
        columns[x].append((y, max(0.05, alpha)))
    observed = {}
    for x in sorted(columns):
        entries = sorted(columns[x], key=lambda pair: pair[0])
        clusters = []
        current = [entries[0]]
        for entry in entries[1:]:
            if entry[0] - current[-1][0] > 2.5:
                clusters.append(current)
                current = [entry]
            else:
                current.append(entry)
        clusters.append(current)
        candidates = []
        for cluster in clusters:
            weight = sum(alpha for _y, alpha in cluster)
            center = sum(y * alpha for y, alpha in cluster) / weight
            candidates.append((center, weight, len(cluster)))
        if not candidates:
            continue
        if observed:
            previous = observed[sorted(observed)[-1]]
            candidates.sort(key=lambda item: (abs(item[0] - previous), -item[1]))
        else:
            candidates.sort(key=lambda item: (-item[1], item[0]))
        observed[x] = candidates[0][0]
    if not observed:
        return {"points": [], "segments": [], "observed": 0, "interpolated": 0,
                "gaps": [], "coverage": 0.0, "alpha_mean": 0.0, "confidence": 0.05}
    xs = sorted(observed)
    filled = []
    gaps = []
    previous = xs[0]
    filled.append((xs[0], observed[xs[0]], False))
    for x in xs[1:]:
        delta = x - previous
        if 1 < delta <= max_gap + 1:
            for xi in range(previous + 1, x):
                ratio = (xi - previous) / float(delta)
                filled.append((xi, observed[previous] + ratio * (observed[x] - observed[previous]), True))
        elif delta > max_gap + 1:
            gaps.append({"start": previous + 1, "end": x - 1, "width": delta - 1})
        filled.append((x, observed[x], False))
        previous = x
    segments = []
    current = [filled[0]]
    for point in filled[1:]:
        if point[0] - current[-1][0] <= 1:
            current.append(point)
        else:
            segments.append(current)
            current = [point]
    segments.append(current)
    span = max(xs) - min(xs) + 1
    coverage = len(observed) / float(max(1, span))
    alpha_mean = sum(p[2] for p in points) / max(1, len(points))
    ambig_ratio = ambig_count / float(max(1, len(points)))
    gap_penalty = min(0.30, sum(g["width"] for g in gaps) / float(max(1, span)) * 1.2)
    confidence = clamp(0.20 + 0.50 * coverage + 0.20 * alpha_mean +
                       0.10 * (1.0 - min(1.0, ambig_ratio * 3.0)) - gap_penalty,
                       0.05, 0.98)
    return {"points": filled, "segments": segments, "observed": len(observed),
            "interpolated": len(filled) - len(observed), "gaps": gaps,
            "coverage": round(coverage, 4), "alpha_mean": round(alpha_mean, 4),
            "confidence": round(confidence, 4), "max_gap": max_gap}


def extract_bars(points, bounds, ambig_count):
    left, top, right, bottom = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
    plot_w = max(1, right - left)
    plot_h = max(1, bottom - top)
    if not points:
        return {"bars": [], "confidence": 0.05, "alpha_mean": 0.0, "legend_excluded": 0}
    components = find_components(points)
    comp_info = []
    for comp in components:
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        info = {"pixels": comp, "area": len(comp), "minx": min(xs), "maxx": max(xs),
                "miny": min(ys), "maxy": max(ys)}
        info["width"] = info["maxx"] - info["minx"] + 1
        info["height"] = info["maxy"] - info["miny"] + 1
        info["fill"] = info["area"] / float(max(1, info["width"] * info["height"]))
        comp_info.append(info)
    largest = max(info["area"] for info in comp_info)
    plot_area = plot_w * plot_h
    kept = []
    legend_excluded = 0
    for info in comp_info:
        cx = (info["minx"] + info["maxx"]) / 2.0
        cy = (info["miny"] + info["maxy"]) / 2.0
        in_corner = cy < top + plot_h * 0.32 and (cx < left + plot_w * 0.36 or cx > right - plot_w * 0.36)
        small_legend = (info["area"] <= max(40, plot_area * 0.004) and info["width"] <= max(30, plot_w * 0.11)
                        and info["height"] <= max(18, plot_h * 0.08))
        if in_corner and small_legend and largest > info["area"]:
            legend_excluded += info["area"]
            continue
        if info["width"] < 2 or info["height"] < 2:
            continue
        if info["fill"] < 0.035:
            continue
        kept.append(info)
    kept.sort(key=lambda info: (info["minx"] + info["maxx"]) / 2.0)
    merged = []
    for info in kept:
        center = (info["minx"] + info["maxx"]) / 2.0
        if merged:
            previous = merged[-1]
            prev_center = (previous["minx"] + previous["maxx"]) / 2.0
            if abs(center - prev_center) <= 1.5 and not (
                    info["maxy"] < previous["miny"] - 2 or info["miny"] > previous["maxy"] + 2):
                previous["minx"] = min(previous["minx"], info["minx"])
                previous["maxx"] = max(previous["maxx"], info["maxx"])
                previous["miny"] = min(previous["miny"], info["miny"])
                previous["maxy"] = max(previous["maxy"], info["maxy"])
                previous["area"] += info["area"]
                previous["width"] = previous["maxx"] - previous["minx"] + 1
                previous["height"] = previous["maxy"] - previous["miny"] + 1
                previous["fill"] = previous["area"] / float(max(1, previous["width"] * previous["height"]))
                continue
        merged.append(dict(info))
    bars = []
    for info in merged:
        bars.append({
            "center_px": round((info["minx"] + info["maxx"]) / 2.0, 2),
            "top_px": info["miny"], "bottom_px": info["maxy"],
            "width_px": info["width"], "height_px": info["height"],
            "fill_ratio": round(info["fill"], 4),
        })
    alpha_mean = sum(p[2] for p in points) / len(points)
    ambig_ratio = ambig_count / float(max(1, len(points)))
    if bars:
        mean_fill = sum(bar["fill_ratio"] for bar in bars) / len(bars)
        confidence = clamp(0.28 + 0.42 * mean_fill + 0.20 * alpha_mean +
                           0.10 * (1 - min(1, ambig_ratio * 3)), 0.05, 0.97)
    else:
        confidence = 0.05
    return {"bars": bars, "confidence": round(confidence, 4),
            "alpha_mean": round(alpha_mean, 4), "legend_excluded": legend_excluded,
            "components": len(components)}


# ---------------------------------------------------------------------------
# calibration
# ---------------------------------------------------------------------------

def fit_anchor_line(anchors, logarithmic):
    if len(anchors) < 2:
        return None
    xs = []
    ys = []
    for pixel, value in anchors:
        if logarithmic and value <= 0:
            continue
        xs.append(pixel)
        ys.append(math.log10(value) if logarithmic else value)
    if len(xs) < 2 or max(xs) == min(xs):
        return None
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
    if abs(slope) < 1e-12:
        return None
    intercept = mean_y - slope * mean_x
    residuals = [abs(slope * x + intercept - y) for x, y in zip(xs, ys)]
    span = max(ys) - min(ys)
    rel = max(residuals) / span if span > 0 else 0.0
    return {"slope": slope, "intercept": intercept, "rel_residual": rel}


def build_calibration(meta, plot, width, height, warnings):
    x_axis = parse_axis(meta, plot, "x", warnings)
    y_axis = parse_axis(meta, plot, "y", warnings)
    errors = []
    if x_axis["min"] is None or x_axis["max"] is None:
        if len(x_axis["anchors"]) >= 2:
            pass
        else:
            errors.append("x axis min/max could not be determined")
    if y_axis["min"] is None or y_axis["max"] is None:
        if len(y_axis["anchors"]) >= 2:
            pass
        else:
            errors.append("y axis min/max could not be determined")
    bounds = parse_bounds(meta, plot, width, height, warnings)
    inferred = None
    if bounds is None:
        inferred = infer_frame(plot.get("_img"), width, height, warnings) if plot.get("_img") else None
        if inferred is not None:
            bounds = inferred
    if bounds is None:
        errors.append("no explicit or inferable plot frame")
        return None, errors, x_axis, y_axis
    x_axis["anchors"] = [a for a in x_axis["anchors"] if bounds["left"] - 20 <= a[0] <= bounds["right"] + 20]
    y_axis["anchors"] = [a for a in y_axis["anchors"] if bounds["top"] - 20 <= a[0] <= bounds["bottom"] + 20]
    for axis, name in ((x_axis, "x"), (y_axis, "y")):
        if axis["scale"] == "log":
            if axis["min"] is not None and axis["min"] <= 0:
                errors.append("%s log axis min must be positive" % name)
            if axis["max"] is not None and axis["max"] <= 0:
                errors.append("%s log axis max must be positive" % name)
            if axis["min"] is not None and axis["max"] is not None and axis["min"] == axis["max"]:
                errors.append("%s log axis range is degenerate" % name)
    for axis, name in ((x_axis, "x"), (y_axis, "y")):
        if axis["anchors"] and (axis["min"] is None or axis["max"] is None):
            values = [value for _pixel, value in axis["anchors"] if value > 0 or axis["scale"] != "log"]
            if values:
                axis["min"] = min(values) if axis["min"] is None else axis["min"]
                axis["max"] = max(values) if axis["max"] is None else axis["max"]
        if axis["anchors"]:
            fit = fit_anchor_line(axis["anchors"], axis["scale"] == "log")
            if fit is None:
                warnings.append("%s axis anchors are invalid; bounds were used" % name)
                axis["anchors"] = []
            elif fit["rel_residual"] > 0.04:
                warnings.append("%s axis anchors are inconsistent (residual %.3f)" % (name, fit["rel_residual"]))
            axis["_fit"] = fit
    source = "explicit_bounds"
    if x_axis.get("_fit") and y_axis.get("_fit"):
        source = "explicit_anchors"
    elif x_axis.get("_fit") or y_axis.get("_fit"):
        source = "explicit_mixed"
    if bounds["source"] == "inferred_frame":
        source = "inferred_frame" if source == "explicit_bounds" else source + "+inferred_frame"
    base_conf = bounds.get("confidence", 0.9)
    if source.startswith("explicit_anchors"):
        base_conf = max(base_conf, 0.94)
    elif source.startswith("explicit_mixed"):
        base_conf = max(base_conf, 0.91)
    if bounds.get("source") == "inferred_frame":
        # Anchors calibrate values, but the crop rectangle is still inferred.
        base_conf = min(base_conf, bounds.get("confidence", 0.6) + 0.08)
    anchor_penalty = 0.0
    for axis in (x_axis, y_axis):
        fit = axis.get("_fit")
        if fit and fit["rel_residual"] > 0.02:
            anchor_penalty = max(anchor_penalty, min(0.2, fit["rel_residual"]))
    confidence = clamp(base_conf - anchor_penalty, 0, 0.98)
    if confidence < 0.35:
        errors.append("calibration confidence is too low")
    calibration = {
        "bounds": bounds,
        "x": x_axis,
        "y": y_axis,
        "source": source,
        "confidence": round(confidence, 4),
    }
    return calibration, errors, x_axis, y_axis


def axis_fraction(pixel, axis, bounds, which):
    if which == "x":
        span = bounds["right"] - bounds["left"]
        frac = (pixel - bounds["left"]) / float(max(1, span))
    else:
        span = bounds["bottom"] - bounds["top"]
        frac = (bounds["bottom"] - pixel) / float(max(1, span))
    if axis["invert"]:
        frac = 1.0 - frac
    return clamp(frac, -0.25, 1.25)


def value_from_pixel(pixel, axis, bounds, which):
    fit = axis.get("_fit")
    if fit:
        transformed = fit["slope"] * pixel + fit["intercept"]
        if axis["scale"] == "log":
            return 10.0 ** transformed
        return transformed
    frac = axis_fraction(pixel, axis, bounds, which)
    lo, hi = axis["min"], axis["max"]
    if lo is None or hi is None:
        return None
    if axis["scale"] == "log":
        return 10.0 ** (math.log10(lo) + frac * (math.log10(hi) - math.log10(lo)))
    return lo + frac * (hi - lo)


def pixel_from_value(value, axis, bounds, which):
    fit = axis.get("_fit")
    if fit:
        transformed = math.log10(value) if axis["scale"] == "log" else value
        if abs(fit["slope"]) < 1e-12:
            return None
        return (transformed - fit["intercept"]) / fit["slope"]
    lo, hi = axis["min"], axis["max"]
    if lo is None or hi is None:
        return None
    if axis["scale"] == "log":
        if value <= 0:
            return None
        frac = (math.log10(value) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
    else:
        frac = (value - lo) / float(hi - lo) if hi != lo else 0.0
    if axis["invert"]:
        frac = 1.0 - frac
    if which == "x":
        return bounds["left"] + frac * (bounds["right"] - bounds["left"])
    return bounds["bottom"] - frac * (bounds["bottom"] - bounds["top"])


def infer_bar_baseline(cal, series_baseline, bars, warnings):
    y_axis = cal["y"]
    bounds = cal["bounds"]
    if series_baseline is not None:
        baseline = float(series_baseline)
        if y_axis["scale"] == "log" and baseline <= 0:
            warnings.append("bar baseline is not positive on a log axis; plot bottom was used")
            baseline = y_axis["min"]
        if y_axis["min"] is not None and y_axis["max"] is not None:
            if baseline < min(y_axis["min"], y_axis["max"]) or baseline > max(y_axis["min"], y_axis["max"]):
                warnings.append("declared bar baseline is outside the y axis; it was clamped")
                baseline = clamp(baseline, min(y_axis["min"], y_axis["max"]),
                                 max(y_axis["min"], y_axis["max"]))
        return baseline, "declared"
    if bars:
        bottoms = sorted(bar["bottom_px"] for bar in bars)
        median_bottom = bottoms[len(bottoms) // 2]
        spread = bottoms[-1] - bottoms[0]
        bottom_value = value_from_pixel(median_bottom, y_axis, bounds, "y")
        if bottom_value is not None and spread <= max(2.0, (bounds["bottom"] - bounds["top"]) * 0.02):
            if y_axis["min"] is not None and abs(bottom_value - y_axis["min"]) <= max(
                    1e-9, abs(y_axis["max"] - y_axis["min"]) * 0.01):
                return y_axis["min"], "axis_min"
            return bottom_value, "inferred_from_bar_bottoms"
    if y_axis["min"] is not None:
        return y_axis["min"], "axis_min"
    return 0.0, "fallback_zero"


# ---------------------------------------------------------------------------
# output construction
# ---------------------------------------------------------------------------

def load_meta(path):
    try:
        meta = load_json(path)
    except Exception as exc:  # noqa: BLE001 - report malformed metadata honestly
        return None, "metadata could not be read: %s" % clean_text(str(exc), 180)
    if not isinstance(meta, dict):
        return None, "metadata root must be a JSON object"
    return meta, None


def contract_fields(meta, warnings):
    """Return declared result fields and supplied/default values.

    The platform has used both direct mappings and JSON-Schema-like contracts.
    A value of None means that the field was declared without a supplied value;
    add_contract will populate a safe alias where possible and otherwise null.
    """
    if not isinstance(meta, dict):
        return {}
    raw = first_key(meta, ("output_contract", "outputContract", "contract"), None)
    fields = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                fields[item] = meta.get(item)
            elif isinstance(item, dict) and "name" in item:
                fields[str(item["name"])] = item.get("value", item.get("default"))
            else:
                warnings.append("an output_contract entry was not a field name or name/value object")
        return fields
    if not isinstance(raw, dict):
        if raw is not None:
            warnings.append("output_contract was not an object or list; it was ignored")
        return fields

    defaults = raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {}
    properties = raw.get("properties") if isinstance(raw.get("properties"), dict) else {}
    required = raw.get("required") if isinstance(raw.get("required"), list) else []
    for key in required:
        if isinstance(key, (str, int, float)):
            name = str(key)
            prop = properties.get(name) if isinstance(properties.get(name), dict) else {}
            fields[name] = defaults.get(name, prop.get("default", meta.get(name)))
    for name, prop in properties.items():
        if not isinstance(name, str):
            continue
        spec = prop if isinstance(prop, dict) else {}
        fields.setdefault(name, defaults.get(name, spec.get("default", meta.get(name))))
    for container in ("fields", "result_fields"):
        value = raw.get(container)
        if isinstance(value, dict):
            for name, supplied in value.items():
                fields[str(name)] = defaults.get(str(name)) if supplied in (None, "", [], {}) else supplied
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    fields.setdefault(item, defaults.get(item, meta.get(item)))
                elif isinstance(item, dict) and "name" in item:
                    name = str(item["name"])
                    fields[name] = item.get("value", item.get("default", defaults.get(name)))
    schema_keys = {"type", "description", "schema", "$schema", "title", "required",
                   "properties", "fields", "defaults", "result_fields", "additionalProperties"}
    if not properties and not required and not any(key in raw for key in ("fields", "result_fields")):
        for key, value in raw.items():
            if key not in schema_keys:
                fields[str(key)] = value
    return fields


def _contract_alias(key, result):
    norm = re.sub(r"[^a-z0-9]", "", str(key).lower())
    primary = {"data_csv": "data.csv", "figure_svg": "figure.svg", "result_json": "result.json"}
    aliases = {
        "caseid": result.get("case_id"),
        "data": "data.csv", "datacsv": "data.csv", "datatable": "data.csv",
        "svg": "figure.svg", "figuresvg": "figure.svg", "figure": "figure.svg",
        "resultjson": "result.json", "report": "result.json",
        "runstatus": result.get("status"), "resultstatus": result.get("status"),
        "uncertainties": result.get("uncertainty"), "exceptions": result.get("warnings"),
        "evidence": result.get("evidence"), "sources": result.get("evidence"),
        "changes": [{"action": "decoded chart and generated data.csv, figure.svg, and result.json"}],
        "changelog": [{"action": "decoded chart and generated data.csv, figure.svg, and result.json"}],
        "result": primary, "primaryresult": primary,
        "analysisresult": {"data": "data.csv", "figure": "figure.svg"},
    }
    return aliases.get(norm)


def _placeholder(value):
    return value is None or value == "" or value == [] or value == {}


def add_contract(result, fields, warnings):
    if not fields:
        return result, {}
    result = dict(result)
    preserved = {}
    conflicts = {}
    for key, supplied in fields.items():
        alias = _contract_alias(key, result)
        value = alias if _placeholder(supplied) and alias is not None else supplied
        if key in RESERVED_KEYS:
            # The actual case_id/status/evidence fields already satisfy schema-style
            # contracts. Only retain a genuinely conflicting supplied constant.
            if not _placeholder(supplied) and result.get(key) != supplied:
                conflicts[key] = supplied
            continue
        result[key] = value
        preserved[key] = value
    if conflicts:
        warnings.append("output_contract used reserved key(s) %s; those supplied values were kept under contract_echo"
                        % ", ".join(sorted(conflicts)))
        result["contract_echo"] = conflicts
    result["contract_preserved"] = True
    return result, preserved


def default_frame(width, height):
    return {"left": int(width * 0.10), "top": int(height * 0.10),
            "right": int(width * 0.94), "bottom": int(height * 0.88),
            "source": "fallback_layout", "confidence": 0.1}


def failed_series_entries(series):
    return [result_series_entry(item, {"confidence": 0.0, "csv_rows": 0})
            for item in series]


def result_series_entry(item, extraction, baseline_info=None):
    stype = item["type"]
    entry = {
        "name": item["name"],
        "type": stype,
        "declared_color": color_hex(item.get("color")),
        "confidence": finite_or(extraction.get("confidence"), 0.0),
        "warnings": [],
    }
    if stype == "line":
        entry.update({
            "csv_rows": extraction.get("csv_rows", 0),
            "observed_columns": extraction.get("observed", 0),
            "interpolated_points": extraction.get("interpolated", 0),
            "coverage": extraction.get("coverage", 0.0),
            "gaps": extraction.get("gaps", []),
            "legend_pixels_excluded": extraction.get("legend_excluded", 0),
        })
    else:
        entry.update({
            "csv_rows": extraction.get("csv_rows", 0),
            "bar_count": extraction.get("bar_count", 0),
            "legend_pixels_excluded": extraction.get("legend_excluded", 0),
        })
        if baseline_info:
            entry["baseline_value"] = baseline_info[0]
            entry["baseline_source"] = baseline_info[1]
    return entry


def build_result(meta, meta_error, image_info, cal, series, series_entries,
                 warnings, uncertainty, evidence, artifacts, status, summary):
    result = {
        "schema_version": "1.0",
        "digitizer_version": VERSION,
        "status": status,
        "summary": clean_text(summary, 500),
        "input": image_info,
        "calibration": {
            "source": cal.get("source") if cal else "none",
            "confidence": finite_or(cal.get("confidence"), 0.0) if cal else 0.0,
            "pixel_bounds": cal.get("bounds") if cal else None,
            "x": _public_axis(cal["x"]) if cal else None,
            "y": _public_axis(cal["y"]) if cal else None,
        },
        "series": series_entries,
        "warnings": [clean_text(w, 400) for w in warnings],
        "uncertainty": uncertainty,
        "evidence": evidence,
        "artifacts": artifacts,
    }
    if meta_error:
        result["warnings"].append(clean_text(meta_error, 400))
    if meta:
        case_id = first_key(meta, ("case_id", "caseId", "task_id", "taskId", "id"), None)
        if case_id is not None:
            result["case_id"] = case_id
        fields = contract_fields(meta, result["warnings"])
        result, _ = add_contract(result, fields, result["warnings"])
    result["digitization"] = {
        "status": status,
        "calibration_source": result["calibration"]["source"],
        "calibration_confidence": result["calibration"]["confidence"],
        "series_count": len([s for s in series_entries if s.get("csv_rows", 0) > 0]),
        "warnings": result["warnings"],
        "uncertainty": uncertainty,
    }
    return result


def _public_axis(axis):
    return {
        "scale": axis["scale"],
        "min": axis["min"],
        "max": axis["max"],
        "label": axis["label"],
        "unit": axis["unit"],
        "invert": axis["invert"],
        "anchor_count": len(axis.get("anchors", [])),
    }


def make_uncertainty(cal, series_entries, warnings):
    if cal:
        bounds = cal["bounds"]
        x_span = (cal["x"]["max"] - cal["x"]["min"]) if cal["x"]["min"] is not None else None
        y_span = (cal["y"]["max"] - cal["y"]["min"]) if cal["y"]["min"] is not None else None
        x_quant = abs(x_span) / max(1, bounds["right"] - bounds["left"]) if x_span is not None else None
        y_quant = abs(y_span) / max(1, bounds["bottom"] - bounds["top"]) if y_span is not None else None
        cal_conf = cal["confidence"]
    else:
        x_quant = y_quant = None
        cal_conf = 0.0
    color_scores = [entry.get("confidence", 0.0) for entry in series_entries]
    return {
        "pixel_quantization": {"x_per_pixel": _safe_round(x_quant), "y_per_pixel": _safe_round(y_quant)},
        "calibration_confidence": finite_or(cal_conf, 0.0),
        "color_assignment_confidence": _safe_round(sum(color_scores) / len(color_scores)) if color_scores else 0.0,
        "notes": [
            "Values are visual estimates read from pixels; they are not recovered original measurements.",
            "Antialiased, overlapping, or thin marks increase uncertainty.",
            "Gaps larger than the conservative bridge limit are left as gaps, not invented data.",
        ] + [clean_text(w, 300) for w in warnings if "ambiguous" in w.lower()][:5],
    }


def _safe_round(value):
    if value is None or not is_num(value):
        return None
    return round(float(value), 8)


def safe_json(value):
    if isinstance(value, dict):
        return {str(k): safe_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe_json(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if value is None or isinstance(value, (str, bool)):
        return value
    return clean_text(str(value), 1000)


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["series", "x", "y"])
        for name, x, y in rows:
            if is_num(x) and is_num(y):
                writer.writerow([name, "%.6g" % float(x), "%.6g" % float(y)])


# ---------------------------------------------------------------------------
# SVG rendering
# ---------------------------------------------------------------------------

def nice_ticks(lo, hi, target=6):
    if lo is None or hi is None or not math.isfinite(lo) or not math.isfinite(hi):
        return []
    if lo > hi:
        lo, hi = hi, lo
    if lo == hi:
        return [lo]
    raw = (hi - lo) / float(max(1, target))
    magnitude = 10.0 ** math.floor(math.log10(abs(raw))) if raw != 0 else 1.0
    residual = raw / magnitude
    if residual <= 1:
        step = 1 * magnitude
    elif residual <= 2:
        step = 2 * magnitude
    elif residual <= 5:
        step = 5 * magnitude
    else:
        step = 10 * magnitude
    start = math.ceil(lo / step - 1e-9) * step
    ticks = []
    value = start
    while value <= hi + step * 1e-9 and len(ticks) < 40:
        if value >= lo - step * 1e-9:
            ticks.append(value)
        value += step
    return ticks


def log_ticks(lo, hi):
    if lo is None or hi is None or lo <= 0 or hi <= 0:
        return []
    if lo > hi:
        lo, hi = hi, lo
    start = int(math.floor(math.log10(lo)))
    end = int(math.ceil(math.log10(hi)))
    ticks = []
    for exponent in range(start, end + 1):
        value = 10.0 ** exponent
        if lo * 0.999 <= value <= hi * 1.001:
            ticks.append(value)
    if len(ticks) < 3:
        ticks = []
        for exponent in range(start, end + 1):
            base = 10.0 ** exponent
            for multiplier in (1, 2, 5):
                value = base * multiplier
                if lo * 0.999 <= value <= hi * 1.001:
                    ticks.append(value)
    return ticks[:20]


def format_tick(value):
    if value == 0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 10000 or magnitude < 0.001:
        return "%.2g" % value
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return ("%.4g" % value)


def axis_tick_values(axis, target=6):
    if axis["scale"] == "log":
        ticks = log_ticks(axis["min"], axis["max"])
    else:
        ticks = nice_ticks(axis["min"], axis["max"], target)
    filtered = []
    for value in ticks:
        pixel = None
        filtered.append(value)
    return filtered


def render_svg(width, height, cal, series_items, extra, status, warnings, failure_reason=None):
    """Render editable SVG.  No raster, no data URLs, no foreignObject."""
    width = max(320, int(width))
    height = max(240, int(height))
    if cal:
        bounds = cal["bounds"]
    else:
        bounds = default_frame(width, height)
    left, top, right, bottom = bounds["left"], bounds["top"], bounds["right"], bounds["bottom"]
    parts = []
    parts.append('<?xml version="1.0" encoding="UTF-8"?>')
    parts.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img">'
                 % (width, height, width, height))
    title = clean_text(extra.get("title") or "Digitized curve figure", 180)
    parts.append("<title>%s</title>" % xml_escape(title))
    parts.append('<desc>Editable vector redraw recovered from a raster chart by visual estimation.</desc>')
    parts.append('<rect id="background" x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (width, height))
    parts.append('<text id="figure-title" x="%d" y="24" text-anchor="middle" font-family="sans-serif" '
                 'font-size="16" font-weight="bold" fill="#111827">%s</text>'
                 % (width // 2, xml_escape(title)))

    # Plot frame, grid, ticks, and labels are always vector primitives / text.
    parts.append('<g id="axes">')
    parts.append('<rect x="%d" y="%d" width="%d" height="%d" fill="none" stroke="#374151" stroke-width="1.2"/>'
                 % (left, top, max(1, right - left), max(1, bottom - top)))
    if cal:
        x_ticks = axis_tick_values(cal["x"], 6)
        y_ticks = axis_tick_values(cal["y"], 6)
        for value in x_ticks:
            px = pixel_from_value(value, cal["x"], bounds, "x")
            if px is None or not math.isfinite(px) or not (left - 1 <= px <= right + 1):
                continue
            parts.append('<line x1="%.2f" y1="%d" x2="%.2f" y2="%d" stroke="#9ca3af" stroke-width="1"/>'
                         % (px, bottom, px, bottom + 6))
            parts.append('<line x1="%.2f" y1="%d" x2="%.2f" y2="%d" stroke="#e5e7eb" stroke-width="0.8"/>'
                         % (px, top, px, bottom))
            parts.append('<text x="%.2f" y="%d" text-anchor="middle" font-family="sans-serif" font-size="11" '
                         'fill="#374151">%s</text>' % (px, bottom + 19, xml_escape(format_tick(value))))
        for value in y_ticks:
            py = pixel_from_value(value, cal["y"], bounds, "y")
            if py is None or not math.isfinite(py) or not (top - 1 <= py <= bottom + 1):
                continue
            parts.append('<line x1="%d" y1="%.2f" x2="%d" y2="%.2f" stroke="#9ca3af" stroke-width="1"/>'
                         % (left - 6, py, left, py))
            parts.append('<line x1="%d" y1="%.2f" x2="%d" y2="%.2f" stroke="#e5e7eb" stroke-width="0.8"/>'
                         % (left, py, right, py))
            parts.append('<text x="%d" y="%.2f" text-anchor="end" font-family="sans-serif" font-size="11" '
                         'fill="#374151">%s</text>' % (left - 9, py + 4, xml_escape(format_tick(value))))
        xlabel = cal["x"]["label"] + ((" (%s)" % cal["x"]["unit"]) if cal["x"]["unit"] else "")
        ylabel = cal["y"]["label"] + ((" (%s)" % cal["y"]["unit"]) if cal["y"]["unit"] else "")
        parts.append('<text x="%d" y="%d" text-anchor="middle" font-family="sans-serif" font-size="13" '
                     'fill="#111827">%s</text>' % ((left + right) // 2, height - 12, xml_escape(xlabel)))
        parts.append('<text x="%d" y="%d" text-anchor="middle" font-family="sans-serif" font-size="13" '
                     'fill="#111827" transform="rotate(-90 %d %d)">%s</text>'
                     % (16, (top + bottom) // 2, 16, (top + bottom) // 2, xml_escape(ylabel)))
    else:
        parts.append('<text x="%d" y="%d" text-anchor="middle" font-family="sans-serif" font-size="13" '
                     'fill="#111827">%s</text>' % ((left + right) // 2, height - 18, "x"))
        parts.append('<text x="%d" y="%d" text-anchor="middle" font-family="sans-serif" font-size="13" '
                     'fill="#111827" transform="rotate(-90 %d %d)">%s</text>'
                     % (20, (top + bottom) // 2, 20, (top + bottom) // 2, "y"))
    parts.append('</g>')

    data_count = 0
    parts.append('<g id="data-series">')
    for item, extraction in series_items:
        name = xml_escape(item["name"], {'"': "&quot;"})
        color = color_hex(item.get("color")) or "#111827"
        if item["type"] == "line":
            segments = extraction.get("segments", [])
            for seg_index, segment in enumerate(segments):
                if len(segment) < 2:
                    continue
                data_count += 1
                points_text = " ".join("%.2f,%.2f" % (p[0], p[1]) for p in segment)
                parts.append('<polyline data-series="%s" data-segment="%d" points="%s" fill="none" '
                             'stroke="%s" stroke-width="%.2f" stroke-linecap="round" stroke-linejoin="round"/>'
                             % (name, seg_index + 1, points_text, color, item["width"]))
                if item.get("marker"):
                    step = max(1, len(segment) // 12)
                    for point in segment[::step]:
                        parts.append('<circle data-series="%s" cx="%.2f" cy="%.2f" r="2.6" fill="%s"/>'
                                     % (name, point[0], point[1], color))
            if segments and len(segments[0]) == 1:
                point = segments[0][0]
                parts.append('<circle data-series="%s" cx="%.2f" cy="%.2f" r="2.6" fill="%s"/>'
                             % (name, point[0], point[1], color))
        else:
            baseline = extraction.get("baseline_px")
            for bar in extraction.get("bars", []):
                base_px = baseline if baseline is not None else bar["bottom_px"]
                value_px = bar.get("value_px", bar["top_px"])
                y = min(value_px, base_px)
                bar_h = max(1.0, abs(base_px - value_px))
                x = bar["center_px"] - bar["width_px"] / 2.0
                data_count += 1
                parts.append('<rect data-series="%s" x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                             'fill="%s" fill-opacity="0.82" stroke="%s" stroke-width="1"/>'
                             % (name, x, y, max(1.0, bar["width_px"]), bar_h, color, color))
    parts.append('</g>')

    # Legend and status notes are editable <text>, not raster labels.
    legend_x = max(left + 8, right - 190)
    legend_y = top + 14
    if series_items:
        parts.append('<g id="legend">')
        parts.append('<rect x="%d" y="%d" width="182" height="%d" fill="#ffffff" fill-opacity="0.88" '
                     'stroke="#d1d5db" stroke-width="1"/>' % (legend_x, legend_y, 18 + 17 * len(series_items)))
        for index, (item, _extraction) in enumerate(series_items):
            y = legend_y + 20 + 17 * index
            name = xml_escape(item["name"], {'"': "&quot;"})
            color = color_hex(item.get("color")) or "#111827"
            if item["type"] == "bar":
                parts.append('<rect x="%d" y="%d" width="18" height="9" fill="%s"/>' % (legend_x + 8, y - 8, color))
            else:
                parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="2.4"/>'
                             % (legend_x + 8, y - 4, legend_x + 28, y - 4, color))
            parts.append('<text x="%d" y="%d" font-family="sans-serif" font-size="11" fill="#111827">%s</text>'
                         % (legend_x + 34, y, name))
        parts.append('</g>')

    if status != "success" or failure_reason:
        message = failure_reason or ("Recovery status: %s. See result.json for warnings and uncertainty." % status)
        parts.append('<g id="status-note">')
        parts.append('<rect x="%d" y="%d" width="%d" height="42" fill="#fff7ed" stroke="#fb923c" stroke-width="1"/>'
                     % (left, height - 58, max(1, right - left)))
        parts.append('<text x="%d" y="%d" font-family="sans-serif" font-size="11" fill="#9a3412">%s</text>'
                     % (left + 8, height - 34, xml_escape(clean_text(message, 180))))
        parts.append('</g>')
    parts.append('<text id="provenance" x="%d" y="%d" text-anchor="end" font-family="sans-serif" font-size="9" '
                 'fill="#6b7280">Visual estimate from raster image; not original measurements.</text>'
                 % (width - 8, height - 4))
    parts.append('</svg>')
    return "\n".join(parts) + "\n", data_count


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------

def _image_info(path, format_name, backend, meta, meta_error, width, height):
    return {
        "image_name": os.path.basename(path),
        "format": format_name,
        "decoder_backend": backend,
        "width": width,
        "height": height,
        "meta_valid": meta is not None,
        "meta_error": clean_text(meta_error, 300) if meta_error else None,
        "meta_title": clean_text(first_key(meta or {}, ("title", "chart_title", "caption"), ""), 180),
    }


def _artifact_entries(outdir):
    entries = []
    for name, role in (("data.csv", "data"), ("figure.svg", "vector_figure")):
        path = os.path.join(outdir, name)
        entries.append({"path": name, "role": role,
                        "bytes": os.path.getsize(path) if os.path.exists(path) else 0,
                        "sha256": sha256_file(path) if os.path.exists(path) else None})
    return entries


def run_pipeline(image_path, meta_path, outdir):
    warnings = []
    meta, meta_error = load_meta(meta_path)
    image_info = None
    cal = None
    series = []
    series_entries = []
    csv_rows = []
    svg_width, svg_height = 900, 560
    failure_reason = None
    status = "failed"

    if not os.path.isfile(image_path):
        failure_reason = "input image does not exist or is not a regular file"
        warnings.append(failure_reason)
        return _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    try:
        pil_image, format_name, decoder_backend = decode_image(image_path)
        width, height = pil_image.size
        image_info = _image_info(image_path, format_name, decoder_backend, meta, meta_error, width, height)
        warnings.append("image decoder backend: %s" % decoder_backend)
    except Exception as exc:  # noqa: BLE001
        failure_reason = "image could not be decoded with installed or standard-library backends: %s" % clean_text(str(exc), 260)
        warnings.append(failure_reason)
        return _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    svg_width, svg_height = width, height
    if width > MAX_DIM or height > MAX_DIM:
        failure_reason = ("image is larger than %d px on a side; downscale it before digitizing"
                          % MAX_DIM)
        warnings.append(failure_reason)
        return _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    if meta is None:
        failure_reason = meta_error or "metadata is unavailable"
        warnings.append(failure_reason)
        return _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    plot = find_plot(meta)
    plot["_img"] = pil_image
    series = parse_series(meta, plot, warnings)
    if not series:
        failure_reason = "metadata declares no usable series"
        warnings.append(failure_reason)
        return _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    # Resolve missing colors only when there is exactly one series.
    missing_colors = [item for item in series if not item.get("color")]
    if missing_colors and len(series) == 1:
        # Bounds are needed to infer the color, so use a provisional frame first.
        provisional_bounds = parse_bounds(meta, plot, width, height, warnings)
        if provisional_bounds is None:
            provisional_bounds = infer_frame(pil_image, width, height, warnings) or default_frame(width, height)
        bg = estimate_background(pil_image, width, height)
        inferred = infer_single_color(pil_image, provisional_bounds, bg, warnings)
        if inferred:
            missing_colors[0]["color"] = inferred
            missing_colors[0]["color_value"] = color_hex(inferred)
    elif missing_colors:
        warnings.append("some series have no readable color; they cannot be separated reliably")
        failure_reason = "multiple series are missing declared colors"
        return _write_all(outdir, meta, None, None, series, failed_series_entries(series), warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    cal, errors, x_axis, y_axis = build_calibration(meta, plot, width, height, warnings)
    if cal is None or errors:
        failure_reason = "; ".join(errors) if errors else "calibration could not be established"
        warnings.extend([e for e in errors if e not in warnings])
        return _write_all(outdir, meta, None, None, series, failed_series_entries(series), warnings, None, "failed",
                          failure_reason, image_info, svg_width, svg_height)

    # Color ambiguity checks are explicit and affect status.
    valid_colors = [(item["name"], item["color"]) for item in series if item.get("color")]
    for index, (name_a, color_a) in enumerate(valid_colors):
        for name_b, color_b in valid_colors[index + 1:]:
            distance = _rgb_distance(color_a, color_b)
            if distance < 10:
                warnings.append("series %r and %r declare nearly identical colors; separation is ambiguous"
                                % (name_a, name_b))
            elif distance < 34:
                warnings.append("series %r and %r have similar colors (RGB distance %.0f); confidence is reduced"
                                % (name_a, name_b, distance))

    bounds = cal["bounds"]
    bg = estimate_background(pil_image, width, height)
    points_by_series, ambiguous = classify_pixels(pil_image, bounds, series, bg, warnings)
    legend_region = explicit_legend_bounds(meta, plot, width, height)
    uncertainty_notes = []
    total_points = 0
    extractions = {}
    for item in series:
        points = points_by_series.get(item["name"], [])
        points, legend_removed = remove_legend_points(points, bounds, legend_region, item["type"], warnings)
        points_by_series[item["name"]] = points
        total_points += len(points)
        if not points:
            warnings.append("no pixels matched series %r" % item["name"])
            continue
        if item["type"] == "bar":
            extraction = extract_bars(points, bounds, ambiguous.get(item["name"], 0))
            if not extraction["bars"]:
                warnings.append("bar series %r produced no usable bars" % item["name"])
                continue
            baseline, baseline_source = infer_bar_baseline(cal, item.get("baseline"), extraction["bars"], warnings)
            baseline_px = pixel_from_value(baseline, cal["y"], bounds, "y")
            if baseline_px is None or not math.isfinite(baseline_px):
                baseline_px = bounds["bottom"]
            extraction["baseline_px"] = baseline_px
            extraction["baseline_value"] = baseline
            extraction["baseline_source"] = baseline_source
            if baseline_source == "inferred_from_bar_bottoms":
                warnings.append("bar series %r baseline was inferred from bar bottoms, not declared" % item["name"])
            rows = []
            for bar in extraction["bars"]:
                # A vertical bar may extend upward or downward from its baseline.
                # The visible value endpoint is the component edge farther from the
                # calibrated baseline, not unconditionally the top edge.
                top_px = bar["top_px"]
                bottom_px = bar["bottom_px"]
                value_px = top_px if abs(top_px - baseline_px) >= abs(bottom_px - baseline_px) else bottom_px
                bar["value_px"] = value_px
                x_value = value_from_pixel(bar["center_px"], cal["x"], bounds, "x")
                y_value = value_from_pixel(value_px, cal["y"], bounds, "y")
                if x_value is not None and y_value is not None and math.isfinite(x_value) and math.isfinite(y_value):
                    rows.append((item["name"], x_value, y_value))
            extraction["csv_rows"] = len(rows)
            extraction["bar_count"] = len(extraction["bars"])
            extraction["legend_excluded"] = legend_removed + extraction.get("legend_excluded", 0)
            extractions[item["name"]] = extraction
            csv_rows.extend(rows)
        else:
            extraction = extract_line(points, bounds, ambiguous.get(item["name"], 0))
            extraction["legend_excluded"] = legend_removed
            if not extraction["points"] or extraction.get("observed", 0) < 2:
                warnings.append("line series %r produced no usable centerline" % item["name"])
                continue
            if extraction.get("gaps"):
                warnings.append("series %r has %d large gap(s); they were not bridged"
                                % (item["name"], len(extraction["gaps"])))
            sampled = sample_line_points(extraction["points"])
            rows = []
            for x_pixel, y_pixel, _interpolated in sampled:
                x_value = value_from_pixel(x_pixel, cal["x"], bounds, "x")
                y_value = value_from_pixel(y_pixel, cal["y"], bounds, "y")
                if x_value is not None and y_value is not None and math.isfinite(x_value) and math.isfinite(y_value):
                    rows.append((item["name"], x_value, y_value))
            extraction["csv_rows"] = len(rows)
            extractions[item["name"]] = extraction
            csv_rows.extend(rows)
        series_entries.append(result_series_entry(item, extraction,
                                                  (extraction.get("baseline_value"),
                                                   extraction.get("baseline_source")) if item["type"] == "bar" else None))

    if not csv_rows:
        failure_reason = "no visible data points could be extracted; see warnings"
        warnings.append(failure_reason)
        status = "failed"
    else:
        extracted = [entry for entry in series_entries if entry.get("csv_rows", 0) > 0]
        missing = len(series) - len(extracted)
        low_conf = [entry for entry in extracted if entry.get("confidence", 0) < 0.42]
        severe = [w for w in warnings if any(token in w.lower() for token in
                                             ("ambiguous", "nearly identical", "no pixels", "no usable",
                                              "inferred_from", "baseline was inferred", "outside the y axis",
                                              "large gap", "neutral color"))]
        if cal["confidence"] < 0.60 or missing or low_conf or severe:
            status = "partial"
        else:
            status = "success"
        if cal["confidence"] < 0.35:
            status = "failed"
        failure_reason = None if status == "success" else (
            "Recovered with limitations; review warnings and uncertainty in result.json."
            if status == "partial" else "Calibration or extraction confidence was insufficient.")

    # Keep all series entries, including those with no extracted rows, for honest reporting.
    by_name = {entry["name"]: entry for entry in series_entries}
    ordered_entries = []
    for item in series:
        if item["name"] in by_name:
            ordered_entries.append(by_name[item["name"]])
        else:
            ordered_entries.append(result_series_entry(item, {"confidence": 0.0, "csv_rows": 0}))
    series_entries = ordered_entries

    # Sort CSV rows by metadata series order, then x, and drop non-finite rows.
    order = {item["name"]: index for index, item in enumerate(series)}
    csv_rows = [row for row in csv_rows if is_num(row[1]) and is_num(row[2])]
    csv_rows.sort(key=lambda row: (order.get(row[0], 10 ** 6), float(row[1])))

    evidence = {
        "image_size": {"width": width, "height": height},
        "plot_bounds": bounds,
        "calibration_source": cal["source"],
        "calibration_confidence": cal["confidence"],
        "background_rgb": list(bg),
        "series_pixels_matched": {item["name"]: len(points_by_series.get(item["name"], [])) for item in series},
        "ambiguous_pixel_counts": ambiguous,
        "explicit_legend_region": legend_region,
        "total_csv_rows": len(csv_rows),
        "notes": [
            "Pixel classification is nearest declared color with antialias-aware RGB distance.",
            "Frame detection looks for long neutral horizontal/vertical spines.",
        ],
    }
    uncertainty = make_uncertainty(cal, series_entries, warnings)
    summary = ("Recovered %d data row(s) for %d of %d declared series; calibration source: %s."
               % (len(csv_rows), len([e for e in series_entries if e.get("csv_rows", 0)]),
                  len(series), cal["source"]))
    result = build_result(meta, meta_error, image_info, cal, series, series_entries,
                          warnings, uncertainty, evidence, [], status, summary)
    title = first_key(meta, ("title", "chart_title", "caption"), "Digitized curve figure")
    payload = [(item, extractions[item["name"]]) for item in series if item["name"] in extractions]
    return _write_all(outdir, meta, cal, image_info, series, series_entries, warnings,
                      result, status, failure_reason, image_info, width, height,
                      csv_rows=csv_rows, title=title, payload=payload)


def sample_line_points(filled):
    if len(filled) <= MAX_CSV_POINTS:
        return filled
    stride = int(math.ceil(len(filled) / float(MAX_CSV_POINTS)))
    sampled = [filled[index] for index in range(0, len(filled), stride)]
    if filled[-1] not in sampled:
        sampled.append(filled[-1])
    return sampled


def _write_all(outdir, meta, cal, image_info, series, series_entries, warnings,
               result, status, failure_reason, info, width, height,
               csv_rows=None, title=None, payload=None):
    os.makedirs(outdir, exist_ok=True)
    csv_path = os.path.join(outdir, "data.csv")
    svg_path = os.path.join(outdir, "figure.svg")
    result_path = os.path.join(outdir, "result.json")
    if info is None:
        info = {"image_name": None, "format": None, "width": width, "height": height,
                "meta_valid": meta is not None, "meta_error": failure_reason, "meta_title": ""}
    write_csv(csv_path, csv_rows or [])
    # Render an explanatory, fully editable SVG even on failure.
    svg_text, data_objects = render_svg(width, height, cal, payload or [],
                                        {"title": title or "Digitized curve figure"},
                                        status, warnings, failure_reason)
    with open(svg_path, "w", encoding="utf-8") as handle:
        handle.write(svg_text)
    if result is None:
        result = build_result(meta, None, info, cal, series, series_entries,
                              warnings, make_uncertainty(cal, series_entries, warnings),
                              {"image_size": {"width": width, "height": height}},
                              [], status, failure_reason or "No result could be produced.")
    result["artifacts"] = _artifact_entries(outdir)
    result["artifacts"].append({"path": "result.json", "role": "report",
                                "bytes": None, "sha256": None,
                                "note": "self-hash omitted to avoid a circular value"})
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump(safe_json(result), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Digitize a curve/bar chart image into editable SVG and CSV.")
    parser.add_argument("image", help="input PNG/JPG image")
    parser.add_argument("meta", help="metadata JSON")
    parser.add_argument("output_dir", help="directory for data.csv, figure.svg, result.json")
    args = parser.parse_args(argv)
    outdir = os.path.abspath(args.output_dir)
    try:
        os.makedirs(outdir, exist_ok=True)
        if not os.path.isdir(outdir):
            raise OSError("not a directory")
    except Exception as exc:  # noqa: BLE001
        print("cannot create output directory: %s" % exc, file=sys.stderr)
        return 2
    try:
        return run_pipeline(os.path.abspath(args.image), os.path.abspath(args.meta), outdir)
    except Exception as exc:  # noqa: BLE001 - always leave the three artifacts
        warnings = ["unexpected internal error: %s" % clean_text(str(exc), 240)]
        meta, _ = load_meta(args.meta)
        try:
            _write_all(outdir, meta, None, None, [], [], warnings, None, "failed",
                       "Internal error while digitizing; see result.json.", None, 900, 560)
        except Exception as inner:  # noqa: BLE001
            print("fatal: %s (%s)" % (exc, inner), file=sys.stderr)
            return 2
        return 0


if __name__ == "__main__":
    sys.exit(main())
