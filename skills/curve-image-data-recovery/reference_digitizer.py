#!/usr/bin/env python3
"""Compact reference digitizer.

Contract: digitize.py <image> <meta.json> <output_dir>

It is intentionally readable and adaptable in /app/work. It handles declared-color
line and filled vertical-bar charts with explicit plot bounds and linear/log/
normalized y calibration. Pillow is preferred; common non-interlaced 8-bit PNGs
also work with the standard library.
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import os
import struct
import sys
import zlib
from pathlib import Path


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def load_png(path: Path):
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, width, height, depth, ctype, interlace = 8, None, None, None, None, None
    payload, palette = bytearray(), None
    while pos + 12 <= len(raw):
        length = struct.unpack(">I", raw[pos:pos + 4])[0]
        kind = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype, _comp, _filter, interlace = struct.unpack(">IIBBBBB", data)
        elif kind == b"PLTE":
            palette = [tuple(data[i:i + 3]) for i in range(0, len(data), 3)]
        elif kind == b"IDAT":
            payload.extend(data)
        elif kind == b"IEND":
            break
    if not width or not height or depth != 8 or interlace != 0 or ctype not in (0, 2, 3, 4, 6):
        raise ValueError("reference decoder supports only 8-bit non-interlaced PNG")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    decoded = zlib.decompress(bytes(payload))
    stride = width * channels
    expected = height * (stride + 1)
    if len(decoded) != expected or width * height > 40_000_000:
        raise ValueError("invalid or oversized PNG")
    rows, prev, offset = [], bytearray(stride), 0
    for _ in range(height):
        method = decoded[offset]
        scan = bytearray(decoded[offset + 1:offset + 1 + stride])
        offset += stride + 1
        for i in range(stride):
            left = scan[i - channels] if i >= channels else 0
            up = prev[i]
            up_left = prev[i - channels] if i >= channels else 0
            if method == 1:
                scan[i] = (scan[i] + left) & 255
            elif method == 2:
                scan[i] = (scan[i] + up) & 255
            elif method == 3:
                scan[i] = (scan[i] + ((left + up) // 2)) & 255
            elif method == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                scan[i] = (scan[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else up_left)) & 255
            elif method != 0:
                raise ValueError(f"unsupported PNG filter {method}")
        row = []
        for x in range(width):
            px = scan[x * channels:(x + 1) * channels]
            if ctype == 0:
                rgb = (px[0], px[0], px[0])
            elif ctype == 2:
                rgb = tuple(px[:3])
            elif ctype == 3:
                if palette is None or px[0] >= len(palette):
                    raise ValueError("invalid PNG palette")
                rgb = palette[px[0]]
            elif ctype == 4:
                a = px[1] / 255.0
                rgb = tuple(round(px[0] * a + 255 * (1 - a)) for _ in range(3))
            else:
                a = px[3] / 255.0
                rgb = tuple(round(px[i] * a + 255 * (1 - a)) for i in range(3))
            row.append(rgb)
        rows.append(row)
        prev = scan
    return width, height, rows, "stdlib-png"


def load_image(path: Path):
    try:
        if os.environ.get("CURVE_DIGITIZER_NO_PIL") == "1":
            raise ImportError("Pillow disabled for decoder test")
        from PIL import Image
        with Image.open(path) as image:
            image = image.convert("RGB")
            width, height = image.size
            if width * height > 40_000_000:
                raise ValueError("image is too large")
            getter = getattr(image, "get_flattened_data", image.getdata)
            flat = list(getter())
        rows = [flat[y * width:(y + 1) * width] for y in range(height)]
        return width, height, rows, "Pillow"
    except ImportError:
        if path.suffix.lower() == ".png":
            return load_png(path)
        raise RuntimeError("Pillow is unavailable and the input is not a supported PNG")


def first(mapping, names, default=None):
    if not isinstance(mapping, dict):
        return default
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return default


def unwrap_meta(value):
    current = value
    for _ in range(6):
        if not isinstance(current, dict):
            break
        if isinstance(first(current, ("series", "datasets", "curves", "lines")), list):
            break
        moved = None
        for key in ("metadata", "meta", "chart_metadata", "configuration", "config", "payload", "input"):
            if isinstance(current.get(key), dict):
                moved = current[key]
                break
        if moved is None:
            break
        current = moved
    return current if isinstance(current, dict) else {}


def parse_bounds(meta, width, height):
    plot = first(meta, ("plot", "chart", "figure"), {})
    raw = first(plot, ("pixel_bounds", "pixel_plot_bounds", "plot_bounds", "bounds", "plot_area"),
                first(meta, ("pixel_bounds", "plot_bounds", "bounds")))
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        left, top, right, bottom = map(float, raw)
    elif isinstance(raw, dict):
        left = float(first(raw, ("left", "x0", "xmin")))
        top = float(first(raw, ("top", "y0", "ymin")))
        right = float(first(raw, ("right", "x1", "xmax")))
        bottom = float(first(raw, ("bottom", "y1", "ymax")))
    else:
        raise ValueError("explicit pixel plot bounds are required by the compact reference")
    left, top = max(0, round(left)), max(0, round(top))
    right, bottom = min(width - 1, round(right)), min(height - 1, round(bottom))
    if right - left < 10 or bottom - top < 10:
        raise ValueError("invalid pixel plot bounds")
    return {"left": left, "top": top, "right": right, "bottom": bottom}


def parse_axis(meta, name):
    plot = first(meta, ("plot", "chart", "figure"), {})
    axis = first(plot, (name, name + "_axis"), first(meta, (name, name + "_axis"), {}))
    if not isinstance(axis, dict):
        axis = {}
    domain = axis.get("domain")
    if isinstance(domain, (list, tuple)) and len(domain) >= 2:
        lo, hi = domain[0], domain[1]
    elif isinstance(domain, dict):
        lo, hi = first(domain, ("min", "start", "low")), first(domain, ("max", "end", "high"))
    else:
        lo, hi = first(axis, ("min", "minimum", "start")), first(axis, ("max", "maximum", "end"))
    if lo is None or hi is None:
        raise ValueError(f"{name} axis numeric min/max are required")
    lo, hi = float(lo), float(hi)
    if not math.isfinite(lo) or not math.isfinite(hi) or lo == hi:
        raise ValueError(f"invalid {name} axis domain")
    scale = str(first(axis, ("scale", "type"), "linear")).lower()
    if scale in ("log10", "logarithmic"):
        scale = "log"
    if scale in ("proportional", "fraction"):
        scale = "normalized"
    if scale == "log" and (lo <= 0 or hi <= 0):
        raise ValueError("log axis endpoints must be positive")
    return {"min": lo, "max": hi, "scale": scale, "label": str(axis.get("label", name)), "unit": str(axis.get("unit", ""))}


def parse_color(value):
    if isinstance(value, str):
        text = value.strip().lower()
        names = {"red": "#ff0000", "green": "#008000", "blue": "#0000ff", "orange": "#ff7f0e", "purple": "#9467bd", "black": "#000000"}
        text = names.get(text, text)
        if text.startswith("#") and len(text) in (4, 7):
            if len(text) == 4:
                text = "#" + "".join(c * 2 for c in text[1:])
            return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5)), text
        if text.startswith("rgb"):
            nums = [int(float(x)) for x in text[text.find("(") + 1:text.find(")")].split(",")[:3]]
            return tuple(nums), "#%02x%02x%02x" % tuple(nums)
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        rgb = tuple(max(0, min(255, round(float(x)))) for x in value[:3])
        return rgb, "#%02x%02x%02x" % rgb
    if isinstance(value, dict):
        return parse_color(first(value, ("hex", "value", "rgb", "color", "colour")))
    raise ValueError(f"unsupported color {value!r}")


def parse_series(meta):
    raw = first(meta, ("series", "datasets", "curves", "lines"), [])
    if not isinstance(raw, list) or not raw:
        raise ValueError("metadata must declare at least one series")
    result = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        name = str(first(item, ("name", "label", "id"), f"Series {index + 1}"))
        kind = str(first(item, ("type", "chart_type", "kind"), "line")).lower()
        kind = "bar" if kind in ("bar", "column", "vertical-bar", "vertical_bar") else "line"
        rgb, color = parse_color(first(item, ("color", "colour", "hex")))
        result.append({"name": name, "type": kind, "rgb": rgb, "color": color,
                       "baseline": float(item.get("baseline", 0.0)),
                       "tolerance": float(item.get("color_tolerance", 85.0))})
    if not result:
        raise ValueError("no usable series declarations")
    return result


def pixel_to_x(px, bounds, axis):
    t = (px - bounds["left"]) / (bounds["right"] - bounds["left"])
    return axis["min"] + t * (axis["max"] - axis["min"])


def pixel_to_y(py, bounds, axis):
    t = (bounds["bottom"] - py) / (bounds["bottom"] - bounds["top"])
    if axis["scale"] == "log":
        return 10 ** (math.log10(axis["min"]) + t * (math.log10(axis["max"]) - math.log10(axis["min"])))
    return axis["min"] + t * (axis["max"] - axis["min"])


def value_to_y(value, axis, top, bottom):
    if axis["scale"] == "log":
        t = (math.log10(value) - math.log10(axis["min"])) / (math.log10(axis["max"]) - math.log10(axis["min"]))
    else:
        t = (value - axis["min"]) / (axis["max"] - axis["min"])
    return bottom - t * (bottom - top)


def distance(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def matching_ys(rows, x, top, bottom, rgb, tolerance):
    return [y for y in range(top, bottom + 1) if distance(rows[y][x], rgb) <= tolerance]


def extract_line(rows, bounds, series):
    points = []
    step = max(1, (bounds["right"] - bounds["left"] + 1) // 350)
    for x in range(bounds["left"], bounds["right"] + 1, step):
        ys = matching_ys(rows, x, bounds["top"], bounds["bottom"], series["rgb"], series["tolerance"])
        if ys:
            points.append((x, float(ys[len(ys) // 2])))
    return points


def extract_bars(rows, bounds, series, y_axis):
    active = []
    for x in range(bounds["left"], bounds["right"] + 1):
        ys = matching_ys(rows, x, bounds["top"], bounds["bottom"], series["rgb"], series["tolerance"])
        if len(ys) >= 2:
            active.append((x, min(ys), max(ys)))
    groups = []
    for item in active:
        if not groups or item[0] > groups[-1][-1][0] + 1:
            groups.append([item])
        else:
            groups[-1].append(item)
    bars = []
    baseline_y = value_to_y(series["baseline"], y_axis, bounds["top"], bounds["bottom"])
    for group in groups:
        if len(group) < 2:
            continue
        x0, x1 = group[0][0], group[-1][0]
        top = min(item[1] for item in group)
        bottom = max(item[2] for item in group)
        endpoint = top if abs(top - baseline_y) >= abs(bottom - baseline_y) else bottom
        bars.append(((x0 + x1) / 2.0, float(endpoint), x0, x1))
    return bars


def fmt(value):
    return format(float(value), ".10g")


def ticks(axis, count=5):
    if axis["scale"] == "log":
        lo, hi = math.log10(axis["min"]), math.log10(axis["max"])
        return [10 ** (lo + i * (hi - lo) / count) for i in range(count + 1)]
    return [axis["min"] + i * (axis["max"] - axis["min"]) / count for i in range(count + 1)]


def contract_echo(meta):
    contract = first(meta, ("output_contract", "outputContract", "result_contract"), {})
    result, defaults = {}, contract.get("defaults", {}) if isinstance(contract, dict) else {}
    items = contract if isinstance(contract, list) else first(contract, ("result_fields", "fields"), [])
    if isinstance(items, list):
        for item in items:
            if isinstance(item, str):
                result[item] = defaults.get(item)
            elif isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                result[name] = item.get("value", item.get("default", defaults.get(name)))
    if isinstance(contract, dict):
        schema = contract.get("schema", contract)
        properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
        required = schema.get("required", []) if isinstance(schema, dict) else []
        if isinstance(properties, dict):
            for name, spec in properties.items():
                if name in required or name in defaults or (isinstance(spec, dict) and "default" in spec):
                    result.setdefault(name, defaults.get(name, spec.get("default") if isinstance(spec, dict) else None))
        if not any(k in contract for k in ("properties", "schema", "fields", "result_fields")):
            for key, value in contract.items():
                result.setdefault(key, value)
    reserved = {"case_id", "status", "summary", "artifacts", "warnings", "uncertainty", "evidence", "type", "properties", "required", "additionalProperties", "$schema", "schema", "fields", "result_fields", "defaults"}
    return {key: value for key, value in result.items() if key not in reserved}


def write_svg(path, title, x_axis, y_axis, series_rows):
    width, height = 900, 600
    left, top, right, bottom = 105, 60, 850, 510
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="{width/2}" y="30" text-anchor="middle" font-family="sans-serif" font-size="18">{html.escape(title)}</text>']
    for value in ticks(x_axis):
        x = left + (value - x_axis["min"]) / (x_axis["max"] - x_axis["min"]) * (right - left)
        parts += [f'<line x1="{x:.2f}" y1="{bottom}" x2="{x:.2f}" y2="{bottom+6}" stroke="black"/>',
                  f'<text x="{x:.2f}" y="{bottom+23}" text-anchor="middle" font-family="sans-serif" font-size="11">{html.escape(fmt(value))}</text>']
    for value in ticks(y_axis):
        y = value_to_y(value, y_axis, top, bottom)
        parts += [f'<line x1="{left-6}" y1="{y:.2f}" x2="{right}" y2="{y:.2f}" stroke="#dddddd"/>',
                  f'<text x="{left-10}" y="{y+4:.2f}" text-anchor="end" font-family="sans-serif" font-size="11">{html.escape(fmt(value))}</text>']
    parts += [f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="black" stroke-width="1.5"/>',
              f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="black" stroke-width="1.5"/>',
              f'<text x="{(left+right)/2}" y="{height-18}" text-anchor="middle" font-family="sans-serif" font-size="14">{html.escape(x_axis["label"] + (" ("+x_axis["unit"]+")" if x_axis["unit"] else ""))}</text>',
              f'<text x="20" y="{(top+bottom)/2}" transform="rotate(-90 20 {(top+bottom)/2})" text-anchor="middle" font-family="sans-serif" font-size="14">{html.escape(y_axis["label"] + (" ("+y_axis["unit"]+")" if y_axis["unit"] else ""))}</text>']
    legend_y = top + 8
    for index, item in enumerate(series_rows):
        color, name, kind, data = item["color"], item["name"], item["type"], item["data"]
        ly = legend_y + index * 21
        parts += [f'<line x1="{right-140}" y1="{ly}" x2="{right-115}" y2="{ly}" stroke="{color}" stroke-width="4"/>',
                  f'<text x="{right-108}" y="{ly+4}" font-family="sans-serif" font-size="12">{html.escape(name)}</text>']
        if kind == "line":
            coords = []
            for x_value, y_value in data:
                sx = left + (x_value - x_axis["min"]) / (x_axis["max"] - x_axis["min"]) * (right - left)
                sy = value_to_y(y_value, y_axis, top, bottom)
                coords.append(f"{sx:.2f},{sy:.2f}")
            if coords:
                parts.append(f'<polyline points="{" ".join(coords)}" fill="none" stroke="{color}" stroke-width="2"/>')
        else:
            baseline = item["baseline"]
            by = value_to_y(baseline, y_axis, top, bottom)
            count = max(1, len(data))
            bar_width = min(45, (right-left) / max(3, count*2))
            for x_value, y_value in data:
                sx = left + (x_value - x_axis["min"]) / (x_axis["max"] - x_axis["min"]) * (right - left)
                sy = value_to_y(y_value, y_axis, top, bottom)
                parts.append(f'<rect x="{sx-bar_width/2:.2f}" y="{min(sy,by):.2f}" width="{bar_width:.2f}" height="{max(1,abs(by-sy)):.2f}" fill="{color}"/>')
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        return fail("usage: digitize.py <image> <meta.json> <output_dir>")
    image_path, meta_path, output_path = Path(argv[0]), Path(argv[1]), Path(argv[2])
    output_path.mkdir(parents=True, exist_ok=True)
    try:
        raw_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta = unwrap_meta(raw_meta)
        width, height, rows, decoder = load_image(image_path)
        bounds = parse_bounds(meta, width, height)
        x_axis, y_axis = parse_axis(meta, "x"), parse_axis(meta, "y")
        declared = parse_series(meta)
        recovered, csv_rows, summaries, warnings = [], [], [], []
        for item in declared:
            if item["type"] == "line":
                pixels = extract_line(rows, bounds, item)
                data = [(pixel_to_x(x, bounds, x_axis), pixel_to_y(y, bounds, y_axis)) for x, y in pixels]
            else:
                pixels = extract_bars(rows, bounds, item, y_axis)
                data = [(pixel_to_x(x, bounds, x_axis), pixel_to_y(y, bounds, y_axis)) for x, y, _x0, _x1 in pixels]
            if not data:
                warnings.append(f"No pixels recovered for {item['name']}")
            for x_value, y_value in data:
                if math.isfinite(x_value) and math.isfinite(y_value):
                    csv_rows.append((item["name"], x_value, y_value))
            recovered.append({"name": item["name"], "type": item["type"], "color": item["color"], "baseline": item["baseline"], "data": data})
            summaries.append({"name": item["name"], "type": item["type"], "declared_color": item["color"], "csv_rows": len(data), "confidence": 0.8 if data else 0.0})
        with (output_path / "data.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["series", "x", "y"])
            for name, x_value, y_value in csv_rows:
                writer.writerow([name, fmt(x_value), fmt(y_value)])
        title = str(first(meta, ("title", "chart_title"), "Recovered chart"))
        write_svg(output_path / "figure.svg", title, x_axis, y_axis, recovered)
        status = "success" if csv_rows and all(item["csv_rows"] for item in summaries) else "partial" if csv_rows else "failed"
        case_id = first(raw_meta, ("case_id", "caseId"), first(meta, ("case_id", "caseId")))
        result = {
            "case_id": case_id,
            "status": status,
            "summary": f"Recovered {len(csv_rows)} visible data estimates from {len(declared)} declared series.",
            "input": {"image_name": image_path.name, "width": width, "height": height, "meta_name": meta_path.name},
            "calibration": {"source": "explicit metadata bounds and axis domains", "pixel_bounds": bounds, "x": x_axis, "y": y_axis},
            "series": summaries,
            "warnings": warnings,
            "uncertainty": {"notes": ["Values are pixel estimates, not original measurements.", "Color thresholding and antialiasing introduce uncertainty."]},
            "evidence": {"decoder": decoder, "script": str(Path(__file__).resolve()), "argv": argv},
            "artifacts": [
                {"path": "data.csv", "role": "recovered data"},
                {"path": "figure.svg", "role": "editable vector redraw"},
                {"path": "result.json", "role": "case result"},
            ],
        }
        result.update(contract_echo(raw_meta))
        (output_path / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0 if status != "failed" else 1
    except Exception as exc:
        # Preserve an earlier artifact_guard checkpoint if it exists; otherwise make a minimal honest failure.
        data = output_path / "data.csv"
        if not data.exists():
            data.write_text("series,x,y\n", encoding="utf-8")
        svg = output_path / "figure.svg"
        if not svg.exists():
            svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="100%" height="100%" fill="white"/><text x="400" y="250" text-anchor="middle">{html.escape(str(exc))}</text></svg>\n', encoding="utf-8")
        result_path = output_path / "result.json"
        existing = {}
        if result_path.exists():
            try:
                existing = json.loads(result_path.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        existing.update({"status": "failed", "summary": f"Digitization failed: {exc}", "warnings": [str(exc)],
                         "uncertainty": {"notes": ["No recovered values were verified."]},
                         "evidence": {"argv": argv, "error_type": type(exc).__name__},
                         "artifacts": [{"path": "data.csv", "role": "recovered data"}, {"path": "figure.svg", "role": "editable vector redraw"}, {"path": "result.json", "role": "case result"}]})
        result_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"digitization failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
