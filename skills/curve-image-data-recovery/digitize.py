#!/usr/bin/env python3
"""Recover readable curve/bar data from a PNG/JPEG chart and redraw editable SVG.

Contract (exactly three positional arguments):
    python3 digitize.py <image> <meta.json> <output_dir>

Outputs: data.csv (series,x,y), figure.svg (editable text + vector data), result.json.
Only numpy and Pillow are required.  No network access, no embedded source bitmap.
"""
from __future__ import annotations

import csv
import html
import json
import math
import os
import re
import sys
from collections import deque
from pathlib import Path

import numpy as np

try:
    from PIL import Image
except Exception:  # pragma: no cover - Pillow is the declared dependency
    Image = None


# ---------------------------------------------------------------------------
# metadata helpers
# ---------------------------------------------------------------------------

def first(mapping, names, default=None):
    if not isinstance(mapping, dict):
        return default
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return default


def iter_dicts(obj, max_depth=8):
    """Breadth-first dictionaries, so nearer/outer declarations win ties."""
    queue = deque([(obj, 0)])
    seen = set()
    while queue:
        cur, depth = queue.popleft()
        if isinstance(cur, dict):
            if id(cur) in seen:
                continue
            seen.add(id(cur))
            yield cur
            if depth < max_depth:
                for value in cur.values():
                    if isinstance(value, (dict, list)):
                        queue.append((value, depth + 1))
        elif isinstance(cur, list) and depth < max_depth:
            for value in cur:
                if isinstance(value, (dict, list)):
                    queue.append((value, depth + 1))


def deep_find(obj, names):
    for d in iter_dicts(obj):
        for name in names:
            if name in d and d[name] not in (None, ""):
                return d[name]
    return None


def deep_find_in(obj, names, pred):
    for d in iter_dicts(obj):
        for name in names:
            if name in d and pred(d[name]):
                return d[name]
    return None


def parse_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        text = text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
        text = text.replace("\u00d7", "x").replace("\u22c5", "*")
        # superscript digits (10⁻² -> 10^-2)
        sup = {"\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
               "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
               "\u207b": "-", "\u207a": "+"}
        text = re.sub(r"10([\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b\u207a]+)",
                      lambda m: "10^" + "".join(sup.get(ch, ch) for ch in m.group(1)), text)
        text = "".join(sup.get(ch, ch) for ch in text)
        # 1,000 -> 1000
        text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
        # 10^2, 10^-2, 10**2
        m = re.search(r"10\s*(?:\^|\*\*)\s*([-+]?\d+(?:\.\d+)?)", text)
        if m:
            try:
                return 10.0 ** float(m.group(1))
            except Exception:
                pass
        # 1.2 x 10^3
        m = re.search(r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*[x*]\s*10\s*(?:\^|\*\*)\s*([-+]?\d+)", text)
        if m:
            try:
                return float(m.group(1)) * (10.0 ** int(m.group(2)))
            except Exception:
                pass
        # remove percent sign only for numeric extraction
        m = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text)
        if m:
            try:
                return float(m.group(0))
            except Exception:
                return None
    return None


NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
    "lime": "#00ff00", "blue": "#0000ff", "yellow": "#ffff00", "orange": "#ffa500",
    "purple": "#800080", "violet": "#ee82ee", "pink": "#ffc0cb", "brown": "#a52a2a",
    "gray": "#808080", "grey": "#808080", "cyan": "#00ffff", "magenta": "#ff00ff",
    "navy": "#000080", "teal": "#008080", "olive": "#808000", "maroon": "#800000",
    "silver": "#c0c0c0", "gold": "#ffd700", "darkred": "#8b0000", "darkgreen": "#006400",
    "darkblue": "#00008b", "darkgray": "#a9a9a9", "darkgrey": "#a9a9a9",
    "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3", "coral": "#ff7f50",
    "tomato": "#ff6347", "crimson": "#dc143c", "indigo": "#4b0082", "turquoise": "#40e0d0",
    "tab:blue": "#1f77b4", "tab:orange": "#ff7f0e", "tab:green": "#2ca02c",
    "tab:red": "#d62728", "tab:purple": "#9467bd", "tab:brown": "#8c564b",
    "tab:pink": "#e377c2", "tab:gray": "#7f7f7f", "tab:grey": "#7f7f7f",
    "tab:olive": "#bcbd22", "tab:cyan": "#17becf",
    "r": "#ff0000", "g": "#008000", "b": "#0000ff", "k": "#000000", "w": "#ffffff",
    "c": "#00ffff", "m": "#ff00ff", "y": "#ffff00",
    "c0": "#1f77b4", "c1": "#ff7f0e", "c2": "#2ca02c", "c3": "#d62728", "c4": "#9467bd",
    "c5": "#8c564b", "c6": "#e377c2", "c7": "#7f7f7f", "c8": "#bcbd22", "c9": "#17becf",
}
PALETTE = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b",
           "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"]


def parse_color(value):
    if isinstance(value, str):
        text = value.strip().lower().replace(" ", "")
        text = NAMED_COLORS.get(text, text)
        if text.startswith("#") and len(text) in (4, 7):
            if len(text) == 4:
                text = "#" + "".join(c * 2 for c in text[1:])
            try:
                rgb = tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
                return rgb, "#%02x%02x%02x" % rgb
            except ValueError:
                pass
        if text.startswith("#") and len(text) == 9:
            try:
                rgb = tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
                return rgb, "#%02x%02x%02x" % rgb
            except ValueError:
                pass
        if text.startswith("rgba") or text.startswith("rgb"):
            m = re.search(r"\(([^)]+)\)", text)
            if m:
                parts = [p.strip() for p in m.group(1).split(",")][:3]
                if len(parts) == 3:
                    try:
                        rgb = tuple(max(0, min(255, int(round(float(p.rstrip('%')) * (2.55 if '%' in p else 1))))) for p in parts)
                        return rgb, "#%02x%02x%02x" % rgb
                    except Exception:
                        pass
        if text.startswith("0x") and len(text) >= 8:
            try:
                rgb = tuple(int(text[i:i + 2], 16) for i in (2, 4, 6))
                return rgb, "#%02x%02x%02x" % rgb
            except Exception:
                pass
    elif isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            rgb = tuple(max(0, min(255, int(round(float(x))))) for x in value[:3])
            return rgb, "#%02x%02x%02x" % rgb
        except Exception:
            pass
    elif isinstance(value, dict):
        for key in ("hex", "value", "rgb", "rgba", "color", "colour", "stroke", "fill"):
            if key in value:
                try:
                    return parse_color(value[key])
                except Exception:
                    pass
    raise ValueError(f"unsupported color {value!r}")


def find_series_list(raw):
    keys = ("series", "datasets", "curves", "lines", "data_series", "dataSeries",
            "data_sets", "plotted_series", "items")
    for d in iter_dicts(raw):
        for key in keys:
            val = d.get(key)
            if isinstance(val, list) and val:
                if key == "items":
                    if not any(isinstance(x, dict) and any(k in x for k in
                               ("color", "colour", "hex", "type", "chart_type", "kind", "name")) for x in val):
                        continue
                return val
    return []


def find_axis_dict(raw, name):
    aliases = {"x": ("x", "x_axis", "xAxis", "x_axis_config", "horizontal_axis", "xaxis"),
               "y": ("y", "y_axis", "yAxis", "y_axis_config", "vertical_axis", "yaxis")}[name]
    best, best_score = None, -1
    score_keys = ("min", "max", "minimum", "maximum", "domain", "range", "limits", "lim",
                  "ticks", "tick_values", "tick_labels", "tick_pixels", "scale", "type",
                  "label", "title", "unit", "start", "end", "low", "high")
    for d in iter_dicts(raw):
        for key in aliases:
            val = d.get(key)
            if isinstance(val, dict):
                score = sum(1 for k in score_keys if k in val)
                # explicit axis key names score slightly higher than bare x/y
                if key.lower() in ("x_axis", "y_axis", "xaxis", "yaxis"):
                    score += 0.5
                if score > best_score:
                    best, best_score = val, score
        # also support axes: [{"axis": "x", "min": 0, ...}, {...}]
        ax_name = first(d, ("axis", "axis_name", "axis_id", "orientation"))
        if isinstance(ax_name, str) and ax_name.strip().lower() == name:
            score = sum(1 for k in score_keys if k in d)
            if score > best_score:
                best, best_score = d, score
    return best if isinstance(best, dict) and best_score > 0 else {}


def get_flat_axis_fields(raw, name):
    keys_list = [f"{name}_axis", f"{name}axis"]
    prefix = name
    result = {}
    for d in iter_dicts(raw):
        for key, val in d.items():
            lk = str(key).lower()
            for suffix, dest in (
                ("_min", "min"), ("min", "min"), ("_min_value", "min"),
                ("_max", "max"), ("max", "max"), ("_max_value", "max"),
                ("_scale", "scale"), ("_axis_type", "scale"), ("_type", "scale"),
                ("_label", "label"), ("_title", "label"), ("_unit", "unit"),
                ("_ticks", "ticks"), ("_tick_labels", "tick_labels"),
                ("_tick_values", "tick_values"), ("_tick_pixels", "tick_pixels"),
                ("_tick_positions", "tick_positions"), ("_lim", "lim"),
                ("_range", "range"), ("_domain", "domain"),
            ):
                if lk in (f"{prefix}{suffix}", f"{prefix}_{suffix.lstrip('_')}"):
                    if dest not in result and val is not None:
                        result[dest] = val
    # common aliases xticks/yticks/xlim/ylim/xlabel/ylabel
    for d in iter_dicts(raw):
        for key, dest in ((f"{name}ticks", "ticks"), (f"{name}lim", "lim"),
                          (f"{name}label", "label"), (f"{name}title", "label"),
                          (f"{name}unit", "unit"), (f"{name}scale", "scale"),
                          (f"{name}min", "min"), (f"{name}max", "max"),
                          (f"{name}_limit", "lim")):
            if key in d and dest not in result and d[key] is not None:
                result[dest] = d[key]
    return result


def normalize_scale(value, default="linear"):
    if value is None:
        return default
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if ("log" in text) or text in ("ln", "semilog", "natural_log"):
        return "log"
    if ("percent" in text) or ("pct" in text) or ("%" in text):
        return "percent"
    if any(tok in text for tok in ("normal", "fraction", "relative", "ratio", "proportional",
                                   "height", "proportion", "norm", "frame")):
        return "normalized"
    return "linear"


def parse_domain_from(axis, flat, meta):
    candidates = []
    for source in (axis, flat):
        if not isinstance(source, dict):
            continue
        for key in ("domain", "range", "limits", "lim", "extent", "bounds", "span", "minmax"):
            val = source.get(key)
            if val is not None:
                candidates.append(val)
    # min/max keys
    lo = hi = None
    for source in (axis, flat):
        if not isinstance(source, dict):
            continue
        for key in ("min", "minimum", "low", "start", "from", "xmin", "ymin", "vmin"):
            if lo is None and key in source:
                lo = parse_number(source[key])
        for key in ("max", "maximum", "high", "end", "to", "xmax", "ymax", "vmax"):
            if hi is None and key in source:
                hi = parse_number(source[key])
    if lo is not None and hi is not None:
        return float(lo), float(hi)
    for cand in candidates:
        if isinstance(cand, (list, tuple)) and len(cand) >= 2:
            a, b = parse_number(cand[0]), parse_number(cand[1])
            if a is not None and b is not None:
                return float(a), float(b)
        elif isinstance(cand, dict):
            a = parse_number(first(cand, ("min", "minimum", "low", "start", "from", "lowest")))
            b = parse_number(first(cand, ("max", "maximum", "high", "end", "to", "highest")))
            if a is not None and b is not None:
                return float(a), float(b)
    return None, None


def parse_ticks_from_axis(axis, flat, name, meta):
    """Return list of {value, label, pixel} keeping whatever info metadata gives."""
    raw_lists = []
    raw_labels = []
    raw_values = []
    raw_pixels = []
    if isinstance(axis, dict):
        t = first(axis, ("ticks", "tick_marks", "tick_list"))
        if t is not None:
            if isinstance(t, dict):
                raw_values.append(first(t, ("values", "value", "labels", "ticks")))
                raw_labels.append(first(t, ("labels", "text", "names")))
                raw_pixels.append(first(t, ("pixels", "positions", "pos", "pixel", "coords")))
            elif isinstance(t, list):
                raw_lists.append(t)
        tv = first(axis, ("tick_values", "tickValues", "values"))
        tl = first(axis, ("tick_labels", "tickLabels", "labels"))
        tp = first(axis, ("tick_pixels", "tick_positions", "tickPixelPositions", "positions",
                          "pixels", "tick_positions_px", "tick_positions_pixels", "tick_positions_pixel",
                          "tick_px", "tick_xy"))
        if tv is not None:
            raw_values.append(tv)
        if tl is not None:
            raw_labels.append(tl)
        if tp is not None:
            raw_pixels.append(tp)
    if isinstance(flat, dict):
        for key in ("ticks",):
            if flat.get(key) is not None:
                val = flat[key]
                if isinstance(val, dict):
                    raw_values.append(first(val, ("values", "value", "labels", "ticks")))
                    raw_labels.append(first(val, ("labels", "text", "names")))
                    raw_pixels.append(first(val, ("pixels", "positions", "pos", "pixel", "coords")))
                elif isinstance(val, list):
                    raw_lists.append(val)
        for key, bucket in (("tick_values", raw_values), ("tick_labels", raw_labels),
                            ("tick_pixels", raw_pixels), ("tick_positions", raw_pixels),
                            ("tick_positions_px", raw_pixels), ("tick_positions_pixels", raw_pixels),
                            ("tick_px", raw_pixels)):
            if flat.get(key) is not None:
                bucket.append(flat[key])

    # a list of tick dictionaries or numbers in any raw list
    result = []
    for lst in raw_lists:
        if not isinstance(lst, list):
            continue
        parsed = []
        for item in lst:
            if isinstance(item, dict):
                label = first(item, ("label", "text", "tick_label", "name", "display", "format"))
                val = first(item, ("value", "val", "number", "tick", "tick_value", "numeric"))
                if val is None and label is not None:
                    val = label
                val = parse_number(val)
                pixel = first(item, ("pixel", "px", "position", "pos", "coordinate", "offset",
                                     "pixel_position", "pixel_pos", "coord"))
                if pixel is None:
                    # axis-specific coordinate x/y when value also exists
                    axkey = name
                    if axkey in item and val is not None:
                        p = parse_number(item[axkey])
                        if p is not None and not (abs(p - val) < 1e-12):
                            pixel = p
                    # if dict is {"x": 20} or {"y": 100}
                    for k in ("x", "y"):
                        if pixel is None and k in item and val is None:
                            pixel = item[k]
                pixel = parse_number(pixel)
                lbl = str(label) if label is not None else (fmt_plain(val) if val is not None else "")
                parsed.append({"value": val, "label": lbl, "pixel": pixel})
            else:
                val = parse_number(item)
                lbl = str(item).strip() if isinstance(item, str) else (fmt_plain(val) if val is not None else "")
                parsed.append({"value": val, "label": lbl, "pixel": None})
        if parsed:
            result = parsed
            break

    if not result:
        # separate value/label/pixel arrays
        def as_list(v):
            if isinstance(v, list):
                return v
            return None
        vals = next((as_list(x) for x in raw_values if as_list(x) is not None), None)
        labels = next((as_list(x) for x in raw_labels if as_list(x) is not None), None)
        pixels = next((as_list(x) for x in raw_pixels if as_list(x) is not None), None)
        if vals is None and labels is not None:
            vals = labels
        if vals is not None:
            n = max(len(vals), len(labels or []), len(pixels or []))
            parsed = []
            for i in range(n):
                raw_v = vals[i] if i < len(vals) else None
                raw_l = labels[i] if labels and i < len(labels) else None
                raw_p = pixels[i] if pixels and i < len(pixels) else None
                if isinstance(raw_v, dict):
                    parsed.append({"value": parse_number(first(raw_v, ("value", "v", "label"))),
                                   "label": str(first(raw_v, ("label", "text"), "")),
                                   "pixel": parse_number(first(raw_v, ("pixel", "px", "position")))})
                    continue
                val = parse_number(raw_v if raw_v is not None else raw_l)
                lbl = str(raw_l) if raw_l is not None else (str(raw_v) if raw_v is not None else "")
                parsed.append({"value": val, "label": lbl, "pixel": parse_number(raw_p)})
            result = parsed
    # drop empty entries
    result = [t for t in result if t["value"] is not None or t["pixel"] is not None]
    return result


def parse_axis(raw, name):
    axis = find_axis_dict(raw, name)
    flat = get_flat_axis_fields(raw, name)
    lo, hi = parse_domain_from(axis, flat, raw)
    scale_raw = first(axis, ("scale", "axis_type", "type", "transform", "scale_type"))
    if scale_raw is None:
        scale_raw = first(flat, ("scale",))
    scale = normalize_scale(scale_raw)
    if scale == "normalized" and lo is None and hi is None:
        lo, hi = 0.0, 1.0
        default_domain = True
    elif scale == "percent" and lo is None and hi is None:
        lo, hi = 0.0, 100.0
        default_domain = True
    else:
        default_domain = False
    label = first(axis, ("label", "title", "name", "axis_label"))
    if label is None:
        label = first(flat, ("label",))
    unit = first(axis, ("unit", "units"))
    if unit is None:
        unit = first(flat, ("unit",))
    ticks = parse_ticks_from_axis(axis, flat, name, raw)
    return {
        "min": lo, "max": hi, "scale": scale,
        "label": str(label) if label is not None else name,
        "unit": str(unit) if unit is not None else "",
        "ticks": ticks, "default_domain": default_domain,
    }


def parse_pixel_bounds(raw):
    keys = ("pixel_bounds", "pixel_plot_bounds", "plot_bounds", "plot_pixel_bounds",
            "pixel_plot_area", "plot_area", "plot_rect", "axes_bounds", "axis_bounds",
            "plot_region", "frame_bounds", "pixel_bbox", "plot_bbox", "axes_pixel",
            "axes_pixel_bounds", "axis_pixel_bounds", "plot_box", "axis_box",
            "chart_bounds", "chart_plot_bounds")
    def parse_obj(val):
        if isinstance(val, (list, tuple)) and len(val) >= 4:
            nums = [parse_number(x) for x in val[:4]]
            if any(x is None for x in nums):
                return None
            a, b, c, d = nums
            # default [left, top, right, bottom]; try [left, right, top, bottom] if invalid
            if a < c and b < d:
                return (a, b, c, d)
            if a < b and c < d:
                return (a, c, b, d)
            return None
        if isinstance(val, dict):
            if "x" in val and "y" in val and isinstance(val["x"], (list, tuple)) and isinstance(val["y"], (list, tuple)):
                xr, yr = val["x"], val["y"]
                if len(xr) >= 2 and len(yr) >= 2:
                    a, c = parse_number(xr[0]), parse_number(xr[1])
                    b, d = parse_number(yr[0]), parse_number(yr[1])
                    if None not in (a, b, c, d):
                        return (a, b, c, d)
            left = parse_number(first(val, ("left", "x0", "l", "xmin", "x_min", "start_x", "x_start", "px_left")))
            right = parse_number(first(val, ("right", "x1", "r", "xmax", "x_max", "end_x", "x_end", "px_right")))
            top = parse_number(first(val, ("top", "y0", "t", "ymin", "y_min", "start_y", "y_start", "px_top")))
            bottom = parse_number(first(val, ("bottom", "y1", "b", "ymax", "y_max", "end_y", "y_end", "px_bottom")))
            if None not in (left, right, top, bottom):
                return (left, top, right, bottom)
            # x/right etc split ranges
            for lk, rk, tk, bk in (("left_px", "right_px", "top_px", "bottom_px"),):
                vals = [parse_number(val.get(k)) for k in (lk, rk, tk, bk)]
                if None not in vals:
                    return tuple(vals)
        return None
    for d in iter_dicts(raw):
        for key in keys:
            if key in d:
                b = parse_obj(d[key])
                if b:
                    return b, f"metadata:{key}"
    # root/near-root "bounds" only if plausible pixel values (checked later)
    for d in iter_dicts(raw):
        if "bounds" in d:
            b = parse_obj(d["bounds"])
            if b:
                return b, "metadata:bounds"
    return None, None


def parse_series(raw, meta):
    raw_list = find_series_list(raw)
    # default chart type
    chart_type = None
    chart_ok = ("line", "bar", "column", "curve", "scatter", "vertical", "vbar", "stick")
    chart_bad = ("linear", "log", "normal", "relative", "percent", "fraction", "ratio")
    for d in iter_dicts(raw):
        for key in ("chart_type", "chartType", "plot_type", "plotType", "figure_type",
                    "diagram_type", "chart_kind", "plot_kind", "type"):
            val = d.get(key)
            if isinstance(val, str) and val.strip():
                low = val.strip().lower().replace("-", "_")
                if key == "type":
                    if any(b in low for b in chart_bad) or not any(k in low for k in chart_ok):
                        continue
                    if low not in ("line", "bar", "bars", "column", "columns", "curve", "scatter",
                                   "line_chart", "bar_chart", "column_chart", "vertical_bar",
                                   "vertical_bar_chart", "plot", "stick"):
                        continue
                chart_type = low
                break
        if chart_type:
            break
    def norm_kind(v):
        t = str(v).strip().lower().replace("-", "_").replace(" ", "_")
        if t in ("bar", "bars", "column", "columns", "vertical_bar", "vertical_bars",
                 "bar_chart", "vertical_bar_chart", "vbar", "stick"):
            return "bar"
        if t in ("line", "lines", "curve", "line_chart", "polyline", "plot"):
            return "line"
        if t in ("scatter", "points", "marker", "markers", "dot", "dots"):
            return "line"
        return "bar" if "bar" in t or "column" in t else "line"
    default_kind = norm_kind(chart_type) if chart_type and ("bar" in chart_type or "column" in chart_type or "line" in chart_type or "curve" in chart_type) else "line"
    # global baseline
    global_baseline = None
    for d in iter_dicts(raw):
        for key in ("bar_baseline", "baseline", "y_baseline", "zero_line", "base_value"):
            if key in d and not isinstance(d[key], (list, dict)):
                v = parse_number(d[key])
                if v is not None:
                    global_baseline = v
                    break
        if global_baseline is not None:
            break
    result = []
    for index, item in enumerate(raw_list):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            continue
        name = first(item, ("name", "label", "title", "id", "series_name", "key"))
        if name is None:
            name = f"Series {index + 1}"
        name = str(name)
        kind_raw = first(item, ("type", "chart_type", "chartType", "kind", "geometry", "mode", "render_type"))
        kind = norm_kind(kind_raw) if kind_raw is not None else default_kind
        color_raw = first(item, ("color", "colour", "hex", "line_color", "lineColor",
                                 "fill_color", "fillColor", "stroke", "stroke_color", "fill"))
        color_warning = False
        if color_raw is None:
            color_raw = PALETTE[index % len(PALETTE)]
            color_warning = True
        try:
            rgb, color = parse_color(color_raw)
        except Exception:
            rgb, color = parse_color(PALETTE[index % len(PALETTE)])
            color_warning = True
        tol = first(item, ("color_tolerance", "tolerance", "color_threshold", "threshold"))
        tol = parse_number(tol)
        baseline = first(item, ("baseline", "base", "y0", "baseline_value", "bar_baseline", "base_value"))
        baseline = parse_number(baseline)
        if baseline is None:
            baseline = global_baseline if global_baseline is not None else 0.0
        result.append({
            "name": name, "type": kind, "rgb": rgb, "color": color,
            "baseline": float(baseline), "tolerance": float(tol) if tol is not None else None,
            "color_assumed": color_warning,
        })
    if not result:
        # last-resort: keep going with one declared series is meaningless; raise handled by main
        raise ValueError("metadata declares no usable data series")
    return result


# ---------------------------------------------------------------------------
# image helpers
# ---------------------------------------------------------------------------

def load_image(path: Path):
    if Image is not None:
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w * h > 40_000_000 or w < 8 or h < 8:
                raise ValueError("image dimensions out of supported range")
            arr = np.asarray(im, dtype=np.uint8)
        return arr, "Pillow"
    raise RuntimeError("Pillow is required to decode PNG/JPEG images")


def estimate_background(arr):
    h, w = arr.shape[:2]
    sy = max(1, h // 120)
    sx = max(1, w // 120)
    sample = arr[::sy, ::sx].reshape(-1, 3).astype(np.int32)
    q = (sample // 8) * 8
    packed = (q[:, 0] << 16) | (q[:, 1] << 8) | q[:, 2]
    vals, counts = np.unique(packed, return_counts=True)
    best = vals[int(np.argmax(counts))]
    bq = np.array([(best >> 16) & 255, (best >> 8) & 255, best & 255])
    near = sample[np.abs(sample - bq).max(axis=1) <= 20]
    if len(near):
        bg = np.median(near, axis=0)
    else:
        bg = np.array([255.0, 255.0, 255.0])
    return bg.astype(np.float64)


def neutral_dark_mask(arr):
    a = arr.astype(np.int16)
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    mean = (a[:, :, 0] + a[:, :, 1] + a[:, :, 2]) / 3.0
    chroma = mx - mn
    # Neutral dark ink only: avoids mistaking saturated dark red/blue data for axes or ticks.
    mask = (chroma <= 65) & (mean <= 165)
    return mask


def nonbg_mask(arr, bg):
    diff = np.abs(arr.astype(np.float64) - bg.reshape(1, 1, 3)).max(axis=2)
    return diff > 32


def _longest_run(mask_row, max_gap=2):
    """Return (start, end, effective_len) of longest run allowing small gaps."""
    idx = np.flatnonzero(mask_row)
    if idx.size == 0:
        return None
    start = prev = int(idx[0])
    best = (start, prev, 1)
    for raw in idx[1:]:
        i = int(raw)
        if i - prev <= max_gap + 1:
            prev = i
        else:
            length = prev - start + 1
            if length > best[2]:
                best = (start, prev, length)
            start = prev = i
    length = prev - start + 1
    if length > best[2]:
        best = (start, prev, length)
    return best


def detect_lines(mask):
    """Find long straight vertical/horizontal lines in a boolean mask."""
    h, w = mask.shape
    h_candidates, v_candidates = [], []
    # horizontal
    row_counts = mask.sum(axis=1)
    gap_h = max(2, w // 120)
    ys = np.flatnonzero(row_counts >= max(8, int(0.12 * w)))
    used = np.zeros(h, dtype=bool)
    for y in ys:
        if used[int(y)]:
            continue
        # group adjacent rows
        grp = [int(y)]
        used[int(y)] = True
        y2 = int(y) + 1
        while y2 < h and row_counts[y2] >= max(6, int(0.10 * w)) and (y2 - grp[-1] <= 3):
            grp.append(y2)
            used[y2] = True
            y2 += 1
        band = mask[grp[0]:grp[-1] + 1, :].max(axis=0)
        run = _longest_run(band, max_gap=gap_h)
        if run:
            s, e, length = run
            if length >= max(16, int(0.12 * w)):
                thickness = grp[-1] - grp[0] + 1
                if thickness <= 10:
                    h_candidates.append({"pos": (grp[0] + grp[-1]) / 2.0,
                                         "start": s, "end": e, "length": length,
                                         "thickness": thickness, "rows": grp})
    # vertical
    col_counts = mask.sum(axis=0)
    gap_v = max(2, h // 120)
    xs = np.flatnonzero(col_counts >= max(8, int(0.12 * h)))
    used = np.zeros(w, dtype=bool)
    for x in xs:
        if used[int(x)]:
            continue
        grp = [int(x)]
        used[int(x)] = True
        x2 = int(x) + 1
        while x2 < w and col_counts[x2] >= max(6, int(0.10 * h)) and (x2 - grp[-1] <= 3):
            grp.append(x2)
            used[x2] = True
            x2 += 1
        band = mask[:, grp[0]:grp[-1] + 1].max(axis=1)
        run = _longest_run(band, max_gap=gap_v)
        if run:
            s, e, length = run
            if length >= max(16, int(0.12 * h)):
                thickness = grp[-1] - grp[0] + 1
                if thickness <= 10:
                    v_candidates.append({"pos": (grp[0] + grp[-1]) / 2.0,
                                         "start": s, "end": e, "length": length,
                                         "thickness": thickness, "cols": grp})
    return h_candidates, v_candidates


def _extent_band(mask_1d, min_cluster=2, gap_frac=0.12):
    """Extent of significant True clusters in 1D (merges moderate occlusions)."""
    idx = np.flatnonzero(mask_1d)
    if idx.size == 0:
        return None
    n = len(mask_1d)
    max_gap = max(2, int(gap_frac * n))
    clusters = []
    s = p = int(idx[0])
    for raw in idx[1:]:
        i = int(raw)
        if i - p <= max_gap + 1:
            p = i
        else:
            clusters.append((s, p))
            s = p = i
    clusters.append((s, p))
    clusters = [(a, b) for a, b in clusters if (b - a + 1) >= min_cluster]
    if not clusters:
        return None
    return clusters[0][0], clusters[-1][1]


def detect_plot_bounds(arr):
    """Auto-detect the plot frame (axes spines) from pixels.

    Returns bounds dict or None.  Uses the left/bottom spines and their extents,
    with refinement from full-height/full-width right/top spines if present.
    """
    h, w = arr.shape[:2]
    mask = neutral_dark_mask(arr)
    h_c, v_c = detect_lines(mask)
    source = "image:neutral-frame"
    if not h_c or not v_c:
        # looser fallback: any non-background straight line (colored axes)
        bg = estimate_background(arr)
        mask2 = nonbg_mask(arr, bg)
        h_c, v_c = detect_lines(mask2)
        source = "image:nonbackground-frame"
        mask = mask2
    if not h_c or not v_c:
        return None
    max_h = max(c["length"] for c in h_c)
    max_v = max(c["length"] for c in v_c)
    strong_h = [c for c in h_c if c["length"] >= max(12, 0.45 * max_h)]
    strong_v = [c for c in v_c if c["length"] >= max(12, 0.45 * max_v)]
    if not strong_h or not strong_v:
        return None
    bottom_c = max(strong_h, key=lambda c: c["pos"])
    left_c = min(strong_v, key=lambda c: c["pos"])
    left = float(left_c["pos"])
    bottom = float(bottom_c["pos"])

    # refine extents using column/row bands around chosen spine
    lx0 = max(0, int(math.floor(left)) - 2)
    lx1 = min(w - 1, int(math.ceil(left)) + 2)
    col_band = mask[:, lx0:lx1 + 1].any(axis=1)
    vext = _extent_band(col_band, min_cluster=3, gap_frac=0.15)
    by0 = max(0, int(math.floor(bottom)) - 2)
    by1 = min(h - 1, int(math.ceil(bottom)) + 2)
    row_band = mask[by0:by1 + 1, :].any(axis=0)
    hext = _extent_band(row_band, min_cluster=3, gap_frac=0.15)
    top = float(vext[0]) if vext else float(left_c["start"])
    bottom_ref = float(vext[1]) if vext else float(bottom)
    left_ref = float(hext[0]) if hext else float(bottom_c["start"])
    right = float(hext[1]) if hext else float(bottom_c["end"])

    # right spine if present and comparable in height
    for c in strong_v:
        if c["pos"] > left + 0.4 * (right - left) and c["length"] >= 0.65 * left_c["length"]:
            if c["start"] <= top + 0.1 * (bottom_ref - top) and c["end"] >= bottom_ref - 0.1 * (bottom_ref - top):
                right = max(right, float(c["pos"]))
    # top spine if present and comparable in width
    for c in strong_h:
        if c["pos"] < bottom - 0.4 * (bottom - top) and c["length"] >= 0.65 * bottom_c["length"]:
            if c["start"] <= left_ref + 0.1 * (right - left_ref) and c["end"] >= right - 0.1 * (right - left_ref):
                top = min(top, float(c["pos"]))

    left = max(0.0, min(left_ref, left - 1 if left_ref >= left else left))
    left = float(round(left))
    right = float(round(min(w - 1, right)))
    top = float(round(max(0.0, min(top, bottom_ref))))
    bottom = float(round(max(0.0, min(h - 1, bottom_ref))))
    # prefer actual spine center approximations
    left = float(round(left_c["pos"]))
    bottom = float(round(bottom_c["pos"]))
    if right - left < max(8, 0.1 * w) or bottom - top < max(8, 0.1 * h):
        return None
    return {"left": left, "top": top, "right": right, "bottom": bottom,
            "source": source, "confidence": "high" if source.endswith("neutral-frame") else "medium"}


def clamp_bounds(bounds, w, h):
    if not bounds:
        return None
    left, top, right, bottom = map(float, bounds)
    if not all(math.isfinite(v) for v in (left, top, right, bottom)):
        return None
    if right < left:
        left, right = right, left
    if bottom < top:
        top, bottom = bottom, top
    left = max(0.0, min(w - 1.0, left))
    right = max(0.0, min(w - 1.0, right))
    top = max(0.0, min(h - 1.0, top))
    bottom = max(0.0, min(h - 1.0, bottom))
    if right - left < 8 or bottom - top < 8:
        return None
    return {"left": left, "top": top, "right": right, "bottom": bottom}


def detect_tick_marks(arr, bounds, axis_name, bg):
    """Detect outward tick marks along bottom (x) or left (y) axis.

    Returns list of {pixel, length} sorted along the axis direction.
    """
    h, w = arr.shape[:2]
    mask = neutral_dark_mask(arr)
    # if frame itself very light, use non-bg contrast instead
    left, top = int(round(bounds["left"])), int(round(bounds["top"]))
    right, bottom = int(round(bounds["right"])), int(round(bounds["bottom"]))
    max_len = max(5, min(14, int(0.025 * max(h, w)) + 3))
    marks = []
    if axis_name == "x":
        scan = np.zeros(w, dtype=bool)
        lengths = np.zeros(w, dtype=int)
        y0 = bottom + 1
        y1 = min(h - 1, bottom + max_len)
        for x in range(max(0, left - 1), min(w, right + 2)):
            col = mask[y0:y1 + 1, x]
            if col.size == 0:
                continue
            offsets = np.flatnonzero(col)
            if offsets.size == 0:
                continue
            if offsets[0] > 2:
                continue
            # contiguous run from the spine outward
            run = 1
            for k in range(1, offsets.size):
                if offsets[k] == offsets[k - 1] + 1:
                    run += 1
                elif offsets[k] <= offsets[k - 1] + 2:
                    continue
                else:
                    break
            if run >= 2:
                scan[x] = True
                lengths[x] = run
        # inward ticks fallback
        if not scan.any():
            y0 = max(0, bottom - max_len)
            y1 = max(0, bottom - 1)
            for x in range(max(0, left - 1), min(w, right + 2)):
                col = mask[y0:y1 + 1, x]
                offsets = np.flatnonzero(col)
                if offsets.size >= 2 and offsets[-1] >= col.size - 3:
                    scan[x] = True
                    lengths[x] = int(offsets.size)
        xs = np.flatnonzero(scan)
        if xs.size:
            groups = []
            s = p = int(xs[0])
            for raw in xs[1:]:
                i = int(raw)
                if i <= p + 2:
                    p = i
                else:
                    groups.append((s, p))
                    s = p = i
            groups.append((s, p))
            for a, b in groups:
                sub = lengths[a:b + 1]
                length = int(sub.max()) if sub.size else 0
                if length >= 2:
                    marks.append({"pixel": (a + b) / 2.0, "length": length})
    else:
        scan = np.zeros(h, dtype=bool)
        lengths = np.zeros(h, dtype=int)
        x0 = max(0, left - max_len)
        x1 = max(0, left - 1)
        for y in range(max(0, top - 1), min(h, bottom + 2)):
            row = mask[y, x0:x1 + 1]
            offsets = np.flatnonzero(row)
            if offsets.size == 0:
                continue
            if offsets[-1] < row.size - 4:  # must be near spine
                continue
            run = 1
            for k in range(offsets.size - 2, -1, -1):
                if offsets[k] == offsets[k + 1] - 1:
                    run += 1
                elif offsets[k] >= offsets[k + 1] - 2:
                    continue
                else:
                    break
            if run >= 2:
                scan[y] = True
                lengths[y] = run
        if not scan.any():
            x0 = min(w - 1, left + 1)
            x1 = min(w - 1, left + max_len)
            for y in range(max(0, top - 1), min(h, bottom + 2)):
                row = mask[y, x0:x1 + 1]
                offsets = np.flatnonzero(row)
                if offsets.size >= 2 and offsets[0] <= 2:
                    scan[y] = True
                    lengths[y] = int(offsets.size)
        ys = np.flatnonzero(scan)
        if ys.size:
            groups = []
            s = p = int(ys[0])
            for raw in ys[1:]:
                i = int(raw)
                if i <= p + 2:
                    p = i
                else:
                    groups.append((s, p))
                    s = p = i
            groups.append((s, p))
            for a, b in groups:
                sub = lengths[a:b + 1]
                length = int(sub.max()) if sub.size else 0
                if length >= 2:
                    marks.append({"pixel": (a + b) / 2.0, "length": length})
    marks.sort(key=lambda m: m["pixel"])
    return marks


def fit_line(pixels, values, log_mode=False):
    x = np.asarray(pixels, dtype=np.float64)
    y = np.asarray(values, dtype=np.float64)
    if log_mode:
        if np.any(y <= 0):
            return None
        y = np.log10(y)
    if x.size < 2 or np.ptp(x) < 1e-6:
        return None
    # least squares value = a*p + b
    A = np.column_stack([x, np.ones_like(x)])
    try:
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    except Exception:
        return None
    a, b = float(coef[0]), float(coef[1])
    if not (math.isfinite(a) and math.isfinite(b)) or abs(a) < 1e-15:
        return None
    pred = a * x + b
    rms = float(np.sqrt(np.mean((pred - y) ** 2)))
    return {"a": a, "b": b, "rms": rms}


class Calibration:
    def __init__(self, name, scale, mode, min_v, max_v, pixel_min, pixel_max,
                 fit=None, source="", confidence="high", warnings=None):
        self.name = name
        self.scale = scale
        self.mode = mode  # "bounds" or "fit"
        self.min = min_v
        self.max = max_v
        self.pixel_min = float(pixel_min) if pixel_min is not None else None
        self.pixel_max = float(pixel_max) if pixel_max is not None else None
        self.fit = fit
        self.source = source
        self.confidence = confidence
        self.valid = True

    def px_to_val(self, p):
        p = float(p)
        if self.mode == "fit" and self.fit:
            a, b = self.fit["a"], self.fit["b"]
            raw = a * p + b
            if self.scale == "log":
                return 10.0 ** raw
            return raw
        if self.pixel_min is None or self.pixel_max is None or abs(self.pixel_max - self.pixel_min) < 1e-9:
            # degenerate fallback
            return p
        t = (p - self.pixel_min) / (self.pixel_max - self.pixel_min)
        if self.scale == "log":
            lo, hi = math.log10(self.min), math.log10(self.max)
            return 10.0 ** (lo + t * (hi - lo))
        return self.min + t * (self.max - self.min)

    def val_to_px(self, v):
        v = float(v)
        if self.mode == "fit" and self.fit:
            a, b = self.fit["a"], self.fit["b"]
            raw = math.log10(v) if self.scale == "log" else v
            return (raw - b) / a
        if abs(self.max - self.min) < 1e-15:
            return self.pixel_max
        if self.scale == "log":
            t = (math.log10(v) - math.log10(self.min)) / (math.log10(self.max) - math.log10(self.min))
        else:
            t = (v - self.min) / (self.max - self.min)
        return self.pixel_min + t * (self.pixel_max - self.pixel_min)

    def domain_at_frame(self, bounds):
        if self.name == "x":
            a = self.px_to_val(bounds["left"])
            b = self.px_to_val(bounds["right"])
        else:
            a = self.px_to_val(bounds["bottom"])
            b = self.px_to_val(bounds["top"])
        return a, b


def _match_tick_positions(marks, tick_values, scale, axis_name):
    """Try to associate detected tick pixels with declared tick values."""
    vals = [v for v in tick_values if v is not None]
    if len(vals) < 2 or len(marks) < 2:
        return None
    if scale == "log" and any(v <= 0 for v in vals):
        return None
    # order values ascending; order marks in the direction of increasing value
    vals_sorted = sorted(vals)
    # x: increasing value -> increasing pixel; y: increasing value -> decreasing pixel
    marks_increasing = sorted(marks, key=lambda m: m["pixel"], reverse=(axis_name == "y"))
    M, N = len(marks_increasing), len(vals_sorted)
    def attempt(pairs):
        if len(pairs) < 2:
            return None
        fit = fit_line([p for p, _ in pairs], [v for _, v in pairs], log_mode=(scale == "log"))
        if not fit:
            return None
        # residual in pixel units for all anchors
        pix = np.array([p for p, _ in pairs])
        raw = fit["a"] * pix + fit["b"]
        vals_arr = np.log10(np.array([v for _, v in pairs])) if scale == "log" else np.array([v for _, v in pairs])
        err = float(np.sqrt(np.mean((raw - vals_arr) ** 2)))
        scale_mag = max(1e-9, abs(fit["a"]) * max(1.0, np.ptp(pix)))
        return fit, err, scale_mag

    if M == N:
        pairs = [(marks_increasing[i]["pixel"], vals_sorted[i]) for i in range(N)]
        got = attempt(pairs)
        if got:
            return got[0], "metadata tick values + detected tick marks"
    # If more marks than values, filter by tick length first or search anchor pairs
    if M > N and N >= 2:
        # try longer ticks as major ticks
        max_len = max(m["length"] for m in marks_increasing)
        long_marks = [m for m in marks_increasing if m["length"] >= max(2, int(0.75 * max_len))]
        if len(long_marks) == N:
            pairs = [(long_marks[i]["pixel"], vals_sorted[i]) for i in range(N)]
            got = attempt(pairs)
            if got:
                return got[0], "metadata tick values + detected major tick marks"
        # choose first/last tick value anchors among detected positions
        best = None
        for i in range(M):
            for j in range(i + 1, M):
                if j - i < 1:
                    continue
                pairs = [(marks_increasing[i]["pixel"], vals_sorted[0]),
                         (marks_increasing[j]["pixel"], vals_sorted[-1])]
                fit = fit_line([p for p, _ in pairs], [v for _, v in pairs], log_mode=(scale == "log"))
                if not fit:
                    continue
                # score: every declared value should predict near some detected mark
                pred_pixels = []
                ok = True
                for v in vals_sorted:
                    raw = math.log10(v) if scale == "log" else v
                    p = (raw - fit["b"]) / fit["a"]
                    pred_pixels.append(p)
                if any(p < marks_increasing[0]["pixel"] - 3 or p > marks_increasing[-1]["pixel"] + 3 for p in pred_pixels):
                    continue
                pix_arr = np.array([m["pixel"] for m in marks_increasing])
                dists = [float(np.min(np.abs(pix_arr - p))) for p in pred_pixels]
                score = max(dists) + float(np.mean(dists))
                if max(dists) <= 2.5:
                    if best is None or score < best[0]:
                        best = (score, fit)
        if best:
            return best[1], "metadata tick values + matched detected tick marks"
    # try using nearest marks when counts differ slightly by endpoints
    if N >= 2 and M >= 2:
        # nearest mark to predicted positions using endpoints of frame if available later; skip guessing
        pass
    return None


def build_calibration(axis_name, axis_meta, bounds, arr, frame_source="metadata", warnings=None):
    warnings = warnings if warnings is not None else []
    scale = axis_meta["scale"]
    lo, hi = axis_meta["min"], axis_meta["max"]
    ticks = axis_meta["ticks"]
    # 1. explicit tick pixel anchors
    anchors = [(t["pixel"], t["value"]) for t in ticks
               if t.get("pixel") is not None and t.get("value") is not None]
    if len(anchors) >= 2:
        fit = fit_line([p for p, _ in anchors], [v for _, v in anchors], log_mode=(scale == "log"))
        if fit:
            return Calibration(axis_name, scale, "fit", lo, hi, bounds["left"] if axis_name == "x" else bounds["bottom"],
                               bounds["right"] if axis_name == "x" else bounds["top"], fit=fit,
                               source="metadata tick pixel anchors", confidence="high")
    # 2. frame bounds + declared domain
    if lo is not None and hi is not None and bounds is not None:
        pmin = bounds["left"] if axis_name == "x" else bounds["bottom"]
        pmax = bounds["right"] if axis_name == "x" else bounds["top"]
        if lo == hi:
            warnings.append(f"{axis_name} axis domain min==max; used small padding")
            lo, hi = lo - 1.0, hi + 1.0
        if scale == "log" and (lo <= 0 or hi <= 0) and not (lo <= 0 and hi <= 0):
            warnings.append(f"{axis_name} log axis has non-positive endpoint; cannot calibrate log")
        else:
            # Only replace the frame+domain mapping with tick-fit when the frame is a low-confidence
            # fallback or the domain itself was a default guess.  Explicit/auto spines + declared
            # axis limits are usually the most faithful pixel calibration.
            tick_values = [t["value"] for t in ticks if t.get("value") is not None]
            low_conf_frame = ("fallback" in str(frame_source).lower() or "inset" in str(frame_source).lower())
            if tick_values and bounds is not None and (axis_meta.get("default_domain") or low_conf_frame):
                marks = detect_tick_marks(arr, bounds, axis_name, None)
                got = _match_tick_positions(marks, tick_values, scale, axis_name)
                if got:
                    fit, src = got
                    return Calibration(axis_name, scale, "fit", lo, hi, pmin, pmax, fit=fit,
                                       source=src, confidence="high")
            return Calibration(axis_name, scale, "bounds", lo, hi, pmin, pmax,
                               source=f"{frame_source} + metadata axis domain", confidence="high")
    # 3. domain missing: try tick values + detected tick marks
    tick_values = [t["value"] for t in ticks if t.get("value") is not None]
    if len(tick_values) >= 2 and bounds is not None:
        marks = detect_tick_marks(arr, bounds, axis_name, None)
        got = _match_tick_positions(marks, tick_values, scale, axis_name)
        if got:
            fit, src = got
            # if no explicit domain, compute effective min/max from frame later
            return Calibration(axis_name, scale, "fit", lo, hi,
                               bounds["left"] if axis_name == "x" else bounds["bottom"],
                               bounds["right"] if axis_name == "x" else bounds["top"],
                               fit=fit, source=src, confidence="high")
    # 4. tick anchors single + frame domain maybe
    if len(anchors) == 1 and lo is not None and hi is not None and bounds is not None:
        # fit using anchor and frame edge for missing endpoint is ambiguous; use bounds mapping
        pmin = bounds["left"] if axis_name == "x" else bounds["bottom"]
        pmax = bounds["right"] if axis_name == "x" else bounds["top"]
        return Calibration(axis_name, scale, "bounds", lo, hi, pmin, pmax,
                           source=f"{frame_source} + metadata axis domain (ignored single tick anchor)",
                           confidence="medium")
    # 5. ticks values only, assume ticks span frame (with warning)
    if len(tick_values) >= 2 and bounds is not None:
        vals = sorted(v for v in tick_values if v is not None)
        if scale == "log" and any(v <= 0 for v in vals):
            vals = [v for v in vals if v > 0]
        if len(vals) >= 2:
            warnings.append(f"{axis_name} axis limits missing; assumed first/last declared ticks align with plot frame limits")
            return Calibration(axis_name, scale, "bounds", vals[0], vals[-1],
                               bounds["left"] if axis_name == "x" else bounds["bottom"],
                               bounds["right"] if axis_name == "x" else bounds["top"],
                               source="metadata tick values aligned to frame (assumption)",
                               confidence="low")
    # 6. normalized default -> pixel fraction; other scales need honest fallback
    if bounds is not None and scale in ("normalized", "percent"):
        lo2 = 0.0
        hi2 = 1.0 if scale == "normalized" else 100.0
        warnings.append(f"{axis_name} axis domain absent; returned pixel-height/width fraction (0..1)")
        return Calibration(axis_name, "linear", "bounds", lo2, hi2,
                           bounds["left"] if axis_name == "x" else bounds["bottom"],
                           bounds["right"] if axis_name == "x" else bounds["top"],
                           source="pixel fraction fallback", confidence="low")
    # last resort fraction 0..1 (transparent)
    warnings.append(f"{axis_name} axis calibration unavailable; fell back to raw pixel coordinates")
    return Calibration(axis_name, "linear", "bounds", 0.0, 1.0,
                       bounds["left"] if axis_name == "x" else bounds["bottom"],
                       bounds["right"] if axis_name == "x" else bounds["top"],
                       source="uncalibrated pixel fraction", confidence="very_low")


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------

def color_scores(crop, target_rgb, bg):
    """Per-pixel score to a declared color, including white-blend antialias model."""
    c = np.asarray(target_rgb, dtype=np.float64)
    p = crop.astype(np.float64)
    direct = np.sqrt(np.sum((p - c.reshape(1, 1, 3)) ** 2, axis=2))
    d = c - bg
    denom = float(np.dot(d, d))
    if denom > 100.0:
        v = p - bg.reshape(1, 1, 3)
        alpha = np.sum(v * d.reshape(1, 1, 3), axis=2) / denom
        pred = bg.reshape(1, 1, 3) + alpha[:, :, None] * d.reshape(1, 1, 3)
        resid = np.sqrt(np.sum((p - pred) ** 2, axis=2))
        valid = (alpha >= 0.28) & (alpha <= 1.35) & (direct <= 140.0)
        blend = np.where(valid, resid + 4.0, 1e9)
        return np.minimum(direct, blend), direct
    return direct, direct


def grid_mask_from_crop(crop, target_rgb):
    """Find light/medium neutral grid rows/cols to avoid contaminating neutral series."""
    p = crop.astype(np.int16)
    mx, mn = p.max(axis=2), p.min(axis=2)
    mean = (p[:, :, 0] + p[:, :, 1] + p[:, :, 2]) / 3.0
    chroma = mx - mn
    # neutral gray, clearly lighter than black target, not white
    neutral_gray = (chroma <= 28) & (mean >= 85) & (mean <= 238)
    h, w = neutral_gray.shape
    mask = np.zeros((h, w), dtype=bool)
    if h == 0 or w == 0:
        return mask
    row_frac = neutral_gray.mean(axis=1)
    col_frac = neutral_gray.mean(axis=0)
    rows = np.flatnonzero(row_frac >= 0.30)
    cols = np.flatnonzero(col_frac >= 0.30)
    for y in rows:
        mask[max(0, y - 1):min(h, y + 2), :] = True
    for x in cols:
        mask[:, max(0, x - 1):min(w, x + 2)] = True
    return mask


def label_components(mask):
    """Simple 4-connected component labeling; returns list of dicts with coords bbox."""
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    comps = []
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return comps
    # iterate only True pixels
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        q = deque([(sy, sx)])
        visited[sy, sx] = True
        pts = []
        while q:
            y, x = q.popleft()
            pts.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))
        arrp = np.array(pts)
        comps.append({
            "count": len(pts),
            "ymin": int(arrp[:, 0].min()), "ymax": int(arrp[:, 0].max()),
            "xmin": int(arrp[:, 1].min()), "xmax": int(arrp[:, 1].max()),
            "pts": arrp,
        })
    return comps


def remove_legend_components(mask, bounds, kind):
    h, w = mask.shape
    pw = max(1.0, bounds["right"] - bounds["left"])
    ph = max(1.0, bounds["bottom"] - bounds["top"])
    comps = label_components(mask)
    if len(comps) <= 1:
        return mask
    keep = np.zeros_like(mask)
    large_exists = any((c["xmax"] - c["xmin"] + 1) > 0.12 * pw or c["count"] > 80 for c in comps)
    removed = 0
    for c in comps:
        cw = c["xmax"] - c["xmin"] + 1
        ch = c["ymax"] - c["ymin"] + 1
        cx = (c["xmin"] + c["xmax"]) / 2.0
        cy = (c["ymin"] + c["ymax"]) / 2.0
        near_side = (cx < bounds["left"] + 0.25 * pw or cx > bounds["right"] - 0.25 * pw or
                     cy < bounds["top"] + 0.25 * ph or cy > bounds["bottom"] - 0.25 * ph)
        in_corner = ((cx - bounds["left"] < 0.38 * pw or bounds["right"] - cx < 0.38 * pw) and
                     (cy - bounds["top"] < 0.30 * ph or bounds["bottom"] - cy < 0.30 * ph))
        is_swatch = False
        if kind == "line":
            if in_corner and cw <= 0.18 * pw and ch <= max(6, 0.035 * ph) and c["count"] <= 0.12 * pw * ph:
                if large_exists:
                    is_swatch = True
        else:
            # legend sample for bars is usually a small square/line not anchored to baseline
            if in_corner and cw <= 0.10 * pw and ch <= max(14, 0.06 * ph) and c["count"] <= 400:
                if large_exists:
                    is_swatch = True
        if is_swatch:
            removed += 1
            continue
        for y, x in c["pts"]:
            keep[y, x] = True
    if removed == 0:
        return mask
    return keep


def remove_frame_ticks(mask, max_tick):
    """Strip leaked frame edges and short axis-aligned tick segments from a line mask."""
    h, w = mask.shape
    out = mask.copy()
    if min(w,h) < 24:
        return out
    # A sparse edge can be a real endpoint. Suppress only long frame strokes.
    for idx in (0,1,-1,-2):
        if mask[idx,:].mean() >= .92: out[idx,:]=False
        if mask[:,idx].mean() >= .92: out[:,idx]=False
    max_tick = max(4, min(max_tick, max(h, w) // 4))
    for c in label_components(out):
        x0, x1, y0, y1 = c["xmin"], c["xmax"], c["ymin"], c["ymax"]
        cw, ch = x1 - x0 + 1, y1 - y0 + 1
        near = ((x0 < 3 or x1 >= w-3) and cw >= 2*ch
                or (y0 < 3 or y1 >= h-3) and ch >= 2*cw)
        if not near or cw > max_tick or ch > max_tick or c["count"] > 2 * max_tick:
            continue
        if (ch <= 3 and cw >= 2 * ch) or (cw <= 3 and ch >= 2 * cw):
            for y, x in c["pts"]:
                out[y, x] = False
    return out


def extract_series_masks(arr, bounds, declared, bg, warnings):
    h, w = arr.shape[:2]
    left = max(0, int(math.floor(bounds["left"])) + 1)
    right = min(w - 1, int(math.ceil(bounds["right"])) - 1)
    top = max(0, int(math.floor(bounds["top"])) + 1)
    bottom = min(h - 1, int(math.ceil(bounds["bottom"])) - 1)
    if right <= left:
        left, right = max(0, int(bounds["left"])), min(w - 1, int(bounds["right"]))
    if bottom <= top:
        top, bottom = max(0, int(bounds["top"])), min(h - 1, int(bounds["bottom"]))
    crop = arr[top:bottom + 1, left:right + 1]
    crop_h, crop_w = crop.shape[:2]
    scores = np.empty((len(declared), crop_h, crop_w), dtype=np.float64)
    directs = np.empty_like(scores)
    for i, item in enumerate(declared):
        s, d = color_scores(crop, item["rgb"], bg)
        scores[i] = s
        directs[i] = d
    best_idx = np.argmin(scores, axis=0)
    best_score = np.min(scores, axis=0)
    not_bg = np.abs(crop.astype(np.float64) - bg.reshape(1, 1, 3)).max(axis=2) > 18
    masks = []
    sub_bounds = {"left": float(left), "top": float(top), "right": float(right), "bottom": float(bottom)}
    for i, item in enumerate(declared):
        tol = item["tolerance"]
        threshold = 72.0 if tol is None else max(34.0, min(140.0, tol * 1.15))
        m = (best_idx == i) & (best_score <= threshold) & not_bg
        # for neutral series, drop detected neutral grid lines
        r, g, b = item["rgb"]
        sat = (max(r, g, b) - min(r, g, b)) / max(1.0, max(r, g, b))
        if sat < 0.22 and item["type"] == "line":
            gm = grid_mask_from_crop(crop, item["rgb"])
            if gm.any():
                # only remove pixels that look like light/medium gray (not dark target ink)
                p = crop.astype(np.int16)
                mean = (p[:, :, 0] + p[:, :, 1] + p[:, :, 2]) / 3.0
                m &= ~(gm & (mean > 95))
            max_tick = max(6, min(14, int(0.025 * max(crop_h, crop_w)) + 3))
            original_count = int(m.sum())
            m = remove_frame_ticks(m, max_tick)
            if int(m.sum()) < original_count:
                warnings.append('Frame/tick filtering removed %d pixels. Verify black curves coinciding with a spine.' % (original_count-int(m.sum())))
        # remove legend swatches
        m = remove_legend_components(m, sub_bounds, item["type"])
        # embed back into full-size boolean mask
        full = np.zeros((h, w), dtype=bool)
        full[top:bottom + 1, left:right + 1] = m
        masks.append(full)
        count = int(m.sum())
        if count == 0:
            warnings.append(f"No pixels matched declared color for series '{item['name']}'")
    return masks


def clusters_of_y(ys):
    if ys.size == 0:
        return []
    clusters = []
    s = p = int(ys[0])
    vals = [int(ys[0])]
    for raw in ys[1:]:
        y = int(raw)
        if y <= p + 2:
            vals.append(y)
            p = y
        else:
            clusters.append(vals)
            vals = [y]
            s = p = y
    clusters.append(vals)
    out = []
    for vals in clusters:
        arr = np.array(vals, dtype=np.float64)
        out.append({"center": float(arr.mean()), "top": int(arr.min()),
                    "bottom": int(arr.max()), "count": len(vals)})
    return out


def extract_line_points(mask, bounds, max_points=900):
    left = int(math.ceil(bounds["left"])) + 1
    right = int(math.floor(bounds["right"])) - 1
    top = int(math.ceil(bounds["top"])) + 1
    bottom = int(math.floor(bounds["bottom"])) - 1
    width = max(1, right - left + 1)
    step = max(1, int(math.ceil(width / max_points)))
    points = []
    prev_y = None
    for x in range(left, right + 1, step):
        ys = np.flatnonzero(mask[top:bottom + 1, x]) + top
        if ys.size == 0:
            continue
        cl = clusters_of_y(ys)
        if not cl:
            continue
        if prev_y is None:
            # choose cluster with largest pixel count (thick main line)
            ch = max(cl, key=lambda c: (c["count"], -abs(c["center"] - (top + bottom) / 2)))
        else:
            # prefer nearest cluster to previous y; if none close still nearest
            ch = min(cl, key=lambda c: abs(c["center"] - prev_y))
        y = ch["center"]
        # a single antialiased speck should not dominate; require count>=1
        points.append((float(x), y))
        prev_y = y
    return points


def extract_bar_points(mask, bounds, baseline_px, warnings, name):
    left = int(math.ceil(bounds["left"])) + 1
    right = int(math.floor(bounds["right"])) - 1
    top = int(math.ceil(bounds["top"])) + 1
    bottom = int(math.floor(bounds["bottom"])) - 1
    pw = max(1, right - left + 1)
    ph = max(1, bottom - top + 1)
    cols = []
    for x in range(left, right + 1):
        ys = np.flatnonzero(mask[top:bottom + 1, x]) + top
        if ys.size == 0:
            continue
        if ys.size == 1 and x > left and x < right:
            # allow sparse top border for hollow bars only if connected to active neighbors
            pass
        cols.append((x, int(ys.min()), int(ys.max()), int(ys.size)))
    if not cols:
        return []
    groups = []
    cur = [cols[0]]
    for item in cols[1:]:
        if item[0] <= cur[-1][0] + 1:
            cur.append(item)
        else:
            groups.append(cur)
            cur = [item]
    groups.append(cur)
    bars = []
    for grp in groups:
        x0, x1 = grp[0][0], grp[-1][0]
        width = x1 - x0 + 1
        ymin = min(g[1] for g in grp)
        ymax = max(g[2] for g in grp)
        height = ymax - ymin + 1
        total_px = sum(g[3] for g in grp)
        # reject tiny noise / legend swatches
        if height < 2 and width < 2:
            continue
        if width <= 2 and height < 3:
            continue
        if width > 0 and total_px <= 1:
            continue
        # if group does not span enough columns to be a meaningful bar shape? keep thin bars
        # determine endpoint relative to baseline
        dist_top = abs(ymin - baseline_px)
        dist_bottom = abs(ymax - baseline_px)
        endpoint = ymin if dist_top >= dist_bottom else ymax
        # legend swatch filter: small isolated horizontal/dot rectangle in corner not near baseline
        cx = (x0 + x1) / 2.0
        cy = (ymin + ymax) / 2.0
        in_corner = ((cx - bounds["left"] < 0.38 * pw or bounds["right"] - cx < 0.38 * pw) and
                     (cy - bounds["top"] < 0.30 * ph or bounds["bottom"] - cy < 0.30 * ph))
        near_baseline = (abs(ymax - baseline_px) <= 3 or abs(ymin - baseline_px) <= 3)
        if in_corner and height <= max(14, 0.06 * ph) and not near_baseline and width <= 0.12 * pw:
            continue
        bars.append({"x_center": cx, "endpoint": float(endpoint),
                     "x0": float(x0), "x1": float(x1), "top": float(ymin),
                     "bottom": float(ymax), "height": float(height),
                     "width": float(width), "hollow": total_px < 0.35 * width * height})
    if bars:
        # if a dense vertical line has too many narrow 1px columns grouped already; fine
        pass
    return bars


# ---------------------------------------------------------------------------
# SVG / formatting helpers
# ---------------------------------------------------------------------------

def fmt_plain(value, digits=6):
    if value is None:
        return ""
    if not math.isfinite(float(value)):
        return ""
    v = float(value)
    s = format(v, f".{digits}g")
    if s == "-0":
        s = "0"
    return s


def fmt_csv(value):
    return format(float(value), ".10g")


def nice_ticks(lo, hi, count=5):
    lo, hi = float(lo), float(hi)
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo == hi:
        return [lo]
    if lo > hi:
        lo, hi = hi, lo
    span = hi - lo
    raw = span / max(1, count)
    mag = 10 ** math.floor(math.log10(abs(raw))) if raw > 0 else 1.0
    norm = raw / mag
    if norm <= 1.0:
        step = 1.0 * mag
    elif norm <= 2.0:
        step = 2.0 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.ceil(lo / step - 1e-9) * step
    vals = []
    v = start
    guard = 0
    while v <= hi + step * 1e-6 and guard < 100:
        vals.append(round(v, 12))
        v += step
        guard += 1
    if len(vals) < 2:
        vals = [lo, hi]
    return vals


def generate_ticks(axis_meta, cal, domain):
    """Return list of (value,label) preserving metadata labels when available."""
    ticks = axis_meta.get("ticks", [])
    out = []
    for t in ticks:
        if t.get("value") is not None:
            label = t.get("label")
            if not label:
                label = fmt_plain(t["value"])
            out.append((float(t["value"]), str(label)))
    if len(out) >= 2:
        # deduplicate by value while keeping order
        seen = set()
        uniq = []
        for v, lbl in out:
            key = round(v, 12)
            if key in seen:
                continue
            seen.add(key)
            uniq.append((v, lbl))
        try:
            uniq.sort(key=lambda p: p[0])
        except Exception:
            pass
        return uniq
    lo, hi = domain
    if axis_meta["scale"] == "log" and lo is not None and hi is not None and lo > 0 and hi > 0:
        l0, l1 = sorted([lo, hi])
        e0 = math.floor(math.log10(l0) + 1e-9)
        e1 = math.ceil(math.log10(l1) - 1e-9)
        vals = [10.0 ** e for e in range(e0, e1 + 1) if l0 * 0.999999 <= 10.0 ** e <= l1 * 1.000001]
        if len(vals) < 2:
            vals = [10 ** (math.log10(l0) + i * (math.log10(l1) - math.log10(l0)) / 3) for i in range(4)]
        return [(v, fmt_plain(v)) for v in vals]
    if lo is None or hi is None or not (math.isfinite(lo) and math.isfinite(hi)) or lo == hi:
        return []
    return [(v, fmt_plain(v)) for v in nice_ticks(lo, hi)]


def write_svg(path, meta, x_axis, y_axis, x_cal, y_cal, x_domain, y_domain, series_rows, warnings):
    # Reserve a margin independent of the calibration: never hide the high-x end.
    legend_width = max([180]+[48+sum(13 if ord(ch)>127 else 9 for ch in row['name']) for row in series_rows])
    width, height = 882 + legend_width, max(600, 110+len(series_rows)*20)
    left, top, right, bottom = 105.0, 62.0, 852.0, 506.0
    title = deep_find(meta, ("title", "chart_title", "figure_title", "heading", "caption"))
    # avoid picking series name for title: only use if scalar string at root/near root
    if isinstance(title, dict) or isinstance(title, list):
        title = None
    title = str(title) if title is not None else ""
    def map_x(v):
        if x_domain[1] == x_domain[0]:
            return left
        if x_axis["scale"] == "log" and x_domain[0] > 0 and x_domain[1] > 0 and v > 0:
            t = (math.log10(v) - math.log10(x_domain[0])) / (math.log10(x_domain[1]) - math.log10(x_domain[0]))
        else:
            t = (v - x_domain[0]) / (x_domain[1] - x_domain[0])
        return left + t * (right - left)
    def map_y(v):
        if y_domain[1] == y_domain[0]:
            return bottom
        if y_axis["scale"] == "log" and y_domain[0] > 0 and y_domain[1] > 0 and v > 0:
            t = (math.log10(v) - math.log10(y_domain[0])) / (math.log10(y_domain[1]) - math.log10(y_domain[0]))
        else:
            t = (v - y_domain[0]) / (y_domain[1] - y_domain[0])
        return bottom - t * (bottom - top)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="white"/>',
    ]
    if title:
        parts.append(f'<text x="{width/2:.1f}" y="32" text-anchor="middle" font-family="sans-serif" font-size="18" fill="#111111">{html.escape(title)}</text>')
    # grid (subtle, optional from metadata)
    grid_flag = deep_find(meta, ("grid", "show_grid", "gridlines", "grid_lines"))
    draw_grid = bool(grid_flag) if isinstance(grid_flag, (bool, dict, list, str)) else False
    if isinstance(grid_flag, str) and grid_flag.strip().lower() in ("false", "none", "off", "0"):
        draw_grid = False
    xticks = generate_ticks(x_axis, x_cal, x_domain)
    yticks = generate_ticks(y_axis, y_cal, y_domain)
    if draw_grid:
        for v, _lbl in xticks:
            x = map_x(v)
            if math.isfinite(x) and left - 1 <= x <= right + 1:
                parts.append(f'<line x1="{x:.2f}" y1="{top:.2f}" x2="{x:.2f}" y2="{bottom:.2f}" stroke="#dddddd" stroke-width="0.8"/>')
        for v, _lbl in yticks:
            y = map_y(v)
            if math.isfinite(y) and top - 1 <= y <= bottom + 1:
                parts.append(f'<line x1="{left:.2f}" y1="{y:.2f}" x2="{right:.2f}" y2="{y:.2f}" stroke="#dddddd" stroke-width="0.8"/>')
    # frame / axes
    parts.append(f'<line x1="{left:.2f}" y1="{bottom:.2f}" x2="{right:.2f}" y2="{bottom:.2f}" stroke="#111111" stroke-width="1.4"/>')
    parts.append(f'<line x1="{left:.2f}" y1="{top:.2f}" x2="{left:.2f}" y2="{bottom:.2f}" stroke="#111111" stroke-width="1.4"/>')
    # ticks + labels
    for v, lbl in xticks:
        x = map_x(v)
        if not math.isfinite(x) or x < left - 0.5 or x > right + 0.5:
            continue
        parts.append(f'<line x1="{x:.2f}" y1="{bottom:.2f}" x2="{x:.2f}" y2="{bottom + 6:.2f}" stroke="#111111" stroke-width="1"/>')
        parts.append(f'<text x="{x:.2f}" y="{bottom + 21:.2f}" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#111111">{html.escape(str(lbl))}</text>')
    for v, lbl in yticks:
        y = map_y(v)
        if not math.isfinite(y) or y < top - 0.5 or y > bottom + 0.5:
            continue
        parts.append(f'<line x1="{left - 6:.2f}" y1="{y:.2f}" x2="{left:.2f}" y2="{y:.2f}" stroke="#111111" stroke-width="1"/>')
        parts.append(f'<text x="{left - 10:.2f}" y="{y + 4:.2f}" text-anchor="end" font-family="sans-serif" font-size="11" fill="#111111">{html.escape(str(lbl))}</text>')
    xlabel = x_axis["label"] + (f" ({x_axis['unit']})" if x_axis.get("unit") else "")
    ylabel = y_axis["label"] + (f" ({y_axis['unit']})" if y_axis.get("unit") else "")
    parts.append(f'<text x="{(left + right) / 2:.2f}" y="{height - 22}" text-anchor="middle" font-family="sans-serif" font-size="14" fill="#111111">{html.escape(xlabel)}</text>')
    parts.append(f'<text x="24" y="{(top + bottom) / 2:.2f}" transform="rotate(-90 24 {(top + bottom) / 2:.2f})" text-anchor="middle" font-family="sans-serif" font-size="14" fill="#111111">{html.escape(ylabel)}</text>')
    # data
    for item in series_rows:
        data = item["data"]  # list of dicts or tuples already in data coords
        color = item["color"]
        if item["type"] == "line":
            segments = []
            cur = []
            for pt in data:
                if pt.get("gap_before") and cur:
                    segments.append(cur)
                    cur = []
                cur.append(pt)
            if cur:
                segments.append(cur)
            for seg in segments:
                coords = []
                for pt in seg:
                    sx = map_x(pt["x"])
                    sy = map_y(pt["y"])
                    if math.isfinite(sx) and math.isfinite(sy):
                        coords.append(f"{sx:.2f},{sy:.2f}")
                if len(coords) >= 2:
                    parts.append(f'<polyline points="{" ".join(coords)}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
                elif len(coords) == 1:
                    sx, sy = coords[0].split(",")
                    parts.append(f'<circle cx="{sx}" cy="{sy}" r="2.2" fill="{color}"/>')
            # if no data, no polyline
        else:
            baseline = float(item.get("baseline", 0.0))
            by = map_y(baseline)
            if not math.isfinite(by):
                by = bottom
            by = min(bottom, max(top, by))
            for pt in data:
                if pt.get("x0") is not None and pt.get("x1") is not None:
                    sx0 = map_x(pt["x0"])
                    sx1 = map_x(pt["x1"])
                    if not (math.isfinite(sx0) and math.isfinite(sx1)):
                        sx0 = sx1 = map_x(pt["x"])
                    x = min(sx0, sx1)
                    w = max(1.0, abs(sx1 - sx0))
                else:
                    x = map_x(pt["x"]) - 4.0
                    w = 8.0
                sy = map_y(pt["y"])
                if not math.isfinite(sy):
                    continue
                ry = min(sy, by)
                rh = max(1.0, abs(by - sy))
                parts.append(f'<rect x="{x:.2f}" y="{ry:.2f}" width="{w:.2f}" height="{rh:.2f}" fill="{color}" stroke="none"/>')
    # legend outside the data rectangle
    legend_y = top + 12
    for idx, item in enumerate(series_rows):
        ly = legend_y + idx * 20
        lx = right + 20
        if item["type"] == "line":
            parts.append(f'<line x1="{lx:.2f}" y1="{ly:.2f}" x2="{lx + 24:.2f}" y2="{ly:.2f}" stroke="{item["color"]}" stroke-width="3"/>')
        else:
            parts.append(f'<rect x="{lx:.2f}" y="{ly - 5:.2f}" width="16" height="10" fill="{item["color"]}"/>')
        parts.append(f'<text x="{lx + 31:.2f}" y="{ly + 4:.2f}" font-family="sans-serif" font-size="12" fill="#111111">{html.escape(item["name"])}</text>')
    parts.append("</svg>")
    Path(path).write_text("\n".join(parts) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# result contract
# ---------------------------------------------------------------------------

RESERVED_RESULT = {"case_id", "status", "summary", "artifacts", "warnings", "uncertainty", "evidence"}
CONTRACT_STRUCTURAL = {"type", "properties", "required", "additionalProperties", "$schema", "schema",
                       "fields", "result_fields", "defaults"}


def find_contract_any(obj):
    for key in ("output_contract", "outputContract", "result_contract", "resultContract"):
        val = deep_find(obj, (key,))
        if val is not None:
            return val
    return {}


def contract_values(raw):
    contract = find_contract_any(raw)
    if isinstance(contract, list):
        fields = {}
        for item in contract:
            if isinstance(item, str):
                fields[item] = None
            elif isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                fields[name] = item.get("value", item.get("default"))
        return {k: v for k, v in fields.items() if k not in RESERVED_RESULT}
    if not isinstance(contract, dict):
        return {}
    defaults = contract.get("defaults", {}) if isinstance(contract.get("defaults"), dict) else {}
    fields = {}
    candidates = contract.get("result_fields", contract.get("fields"))
    if isinstance(candidates, list):
        for item in candidates:
            if isinstance(item, str):
                fields[item] = defaults.get(item)
            elif isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                fields[name] = item.get("value", item.get("default", defaults.get(name)))
    schema = contract.get("schema", contract)
    if isinstance(schema, dict):
        props = schema.get("properties", {}) if isinstance(schema.get("properties"), dict) else {}
        required = schema.get("required", []) if isinstance(schema.get("required"), list) else []
        for name, spec in props.items():
            if name in required or name in defaults or (isinstance(spec, dict) and "default" in spec):
                fields.setdefault(name, defaults.get(name, spec.get("default") if isinstance(spec, dict) else None))
    if not any(k in contract for k in ("properties", "schema", "fields", "result_fields")):
        for key, value in contract.items():
            if key not in CONTRACT_STRUCTURAL:
                fields.setdefault(key, value)
    return {k: v for k, v in fields.items() if k not in RESERVED_RESULT}


def write_failure(output_dir, raw_meta, argv, exc):
    output_dir.mkdir(parents=True, exist_ok=True)
    data_path = output_dir / "data.csv"
    # A failed run must not inherit measurements from an older case.
    data_path.write_text("series,x,y\n", encoding="utf-8")
    msg = html.escape(type(exc).__name__)
    (output_dir / "figure.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500">'
        f'<text x="30" y="80">No data recovered: {msg}</text></svg>\n', encoding="utf-8")
    result_path = output_dir / "result.json"
    existing = {}
    case_id = deep_find(raw_meta, ("case_id", "caseId"))
    existing.update({
        "case_id": case_id,
        "status": "failed",
        "summary": f"Digitization failed: {exc}",
        "warnings": [str(exc)],
        "uncertainty": {"notes": ["No recovered values were verified; output files are honest placeholders."]},
        "evidence": {"stage": "digitize.py", "input_names": [Path(a).name for a in argv[:2]],
                     "error_type": type(exc).__name__},
        "artifacts": [
            {"path": "data.csv", "role": "recovered data"},
            {"path": "figure.svg", "role": "editable vector redraw"},
            {"path": "result.json", "role": "case result"},
        ],
    })
    for key, value in contract_values(raw_meta).items():
        existing.setdefault(key, value)
    result_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------

def run_digitize(image_path: Path, meta_path: Path, output_dir: Path, argv):
    raw_meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw_meta, dict):
        raw_meta = {"data": raw_meta}
    arr, decoder = load_image(image_path)
    h, w = arr.shape[:2]
    bg = estimate_background(arr)
    warnings = []

    # plot bounds: explicit metadata first, else auto-detect from pixels
    explicit, explicit_src = parse_pixel_bounds(raw_meta)
    bounds = None
    bounds_info = {}
    if explicit:
        cb = clamp_bounds(explicit, w, h)
        if cb is not None:
            # reject obvious data-domain values masquerading as bounds
            if (cb["right"] - cb["left"] >= 0.08 * w and cb["bottom"] - cb["top"] >= 0.08 * h):
                bounds = cb
                bounds_info = {"source": explicit_src, "confidence": "high"}
            else:
                warnings.append("metadata bounds look too small for the image; using pixel frame detection")
    if bounds is None:
        det = detect_plot_bounds(arr)
        if det:
            cb = clamp_bounds((det["left"], det["top"], det["right"], det["bottom"]), w, h)
            if cb:
                bounds = cb
                bounds_info = {"source": det["source"], "confidence": det.get("confidence", "medium")}
    if bounds is None:
        # fall back to an inset of the image (transparent limitation)
        bounds = {"left": round(0.08 * w), "top": round(0.08 * h),
                  "right": round(0.92 * w), "bottom": round(0.92 * h)}
        bounds_info = {"source": "fallback image inset 8% (frame not detected)", "confidence": "low"}
        warnings.append("Plot frame not detected from metadata or pixels; used an inset of the full image as plotting area.")

    x_axis = parse_axis(raw_meta, "x")
    y_axis = parse_axis(raw_meta, "y")
    series_decl = parse_series(raw_meta, raw_meta)
    for item in series_decl:
        if item.get("color_assumed"):
            warnings.append(f"Series '{item['name']}' had no declared color; assigned palette color {item['color']}")

    frame_source = bounds_info["source"]
    x_cal = build_calibration("x", x_axis, bounds, arr, frame_source=frame_source, warnings=warnings)
    y_cal = build_calibration("y", y_axis, bounds, arr, frame_source=frame_source, warnings=warnings)
    if not x_cal.valid or not y_cal.valid:
        raise ValueError("unable to calibrate axes")

    # effective domains in data space at the actual frame
    x_dom = x_cal.domain_at_frame(bounds)
    y_dom = y_cal.domain_at_frame(bounds)
    # for SVG range, keep metadata min/max order if available; else frame-derived
    if x_axis["min"] is not None and x_axis["max"] is not None and x_cal.mode == "bounds":
        x_dom_svg = (x_axis["min"], x_axis["max"])
    else:
        x_dom_svg = x_dom
    if y_axis["min"] is not None and y_axis["max"] is not None and y_cal.mode == "bounds":
        y_dom_svg = (y_axis["min"], y_axis["max"])
    else:
        y_dom_svg = y_dom

    masks = extract_series_masks(arr, bounds, series_decl, bg, warnings)
    recovered = []
    csv_rows = []
    summaries = []
    for item, mask in zip(series_decl, masks):
        data = []
        if item["type"] == "line":
            pixels = extract_line_points(mask, bounds)
            prev_x_px = None
            for px, py in pixels:
                xv, yv = x_cal.px_to_val(px), y_cal.px_to_val(py)
                if not (math.isfinite(xv) and math.isfinite(yv)):
                    continue
                gap_before = prev_x_px is not None and (px - prev_x_px) > 2.5 * max(1, (bounds["right"] - bounds["left"]) / 900.0 * 2)
                data.append({"x": xv, "y": yv, "px": px, "py": py, "gap_before": bool(gap_before)})
                prev_x_px = px
        else:
            baseline_px = y_cal.val_to_px(item["baseline"])
            bars = extract_bar_points(mask, bounds, baseline_px, warnings, item["name"])
            for b in bars:
                xv, yv = x_cal.px_to_val(b["x_center"]), y_cal.px_to_val(b["endpoint"])
                if not (math.isfinite(xv) and math.isfinite(yv)):
                    continue
                x0v = x_cal.px_to_val(b["x0"])
                x1v = x_cal.px_to_val(b["x1"])
                data.append({"x": xv, "y": yv, "px": b["x_center"], "py": b["endpoint"],
                             "x0": min(x0v, x1v), "x1": max(x0v, x1v),
                             "width_px": b["width"], "hollow": b.get("hollow", False)})
        if data:
            # sort by x for stable readable CSV
            data.sort(key=lambda d: d["x"])
        for d in data:
            csv_rows.append((item["name"], d["x"], d["y"]))
        if not data:
            warnings.append(f"No recoverable data points found for series '{item['name']}'")
        recovered.append({
            "name": item["name"], "type": item["type"], "color": item["color"],
            "baseline": item["baseline"], "data": data,
        })
        summaries.append({
            "name": item["name"], "type": item["type"], "declared_color": item["color"],
            "csv_rows": len(data),
            "x_range": [min(d["x"] for d in data), max(d["x"] for d in data)] if data else None,
            "y_range": [min(d["y"] for d in data), max(d["y"] for d in data)] if data else None,
            "confidence": "high" if data and item["tolerance"] is not None else ("medium" if data else "none"),
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "data.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["series", "x", "y"])
        for name, xv, yv in csv_rows:
            writer.writerow([name, fmt_csv(xv), fmt_csv(yv)])

    write_svg(output_dir / "figure.svg", raw_meta, x_axis, y_axis, x_cal, y_cal,
              x_dom_svg, y_dom_svg, recovered, warnings)

    case_id = deep_find(raw_meta, ("case_id", "caseId"))
    if csv_rows and all(s["csv_rows"] > 0 for s in summaries):
        status = "success"
    elif csv_rows:
        status = "partial"
    else:
        status = "failed"
    if status == "success" and (bounds_info.get("confidence") == "low" or any(c.confidence == "very_low" for c in (x_cal, y_cal))):
        status = "partial"
    cal_info = {
        "pixel_bounds": bounds,
        "bounds_source": bounds_info,
        "x": {"scale": x_cal.scale, "mode": x_cal.mode, "min": x_cal.min, "max": x_cal.max,
              "source": x_cal.source, "confidence": x_cal.confidence,
              "effective_domain": list(x_dom_svg)},
        "y": {"scale": y_cal.scale, "mode": y_cal.mode, "min": y_cal.min, "max": y_cal.max,
              "source": y_cal.source, "confidence": y_cal.confidence,
              "effective_domain": list(y_dom_svg)},
    }
    if x_cal.mode == "fit" and x_cal.fit:
        cal_info["x"]["fit_rmse_log_or_value"] = x_cal.fit.get("rms")
    if y_cal.mode == "fit" and y_cal.fit:
        cal_info["y"]["fit_rmse_log_or_value"] = y_cal.fit.get("rms")
    result = {
        "case_id": case_id,
        "status": status,
        "summary": f"Recovered {len(csv_rows)} pixel-estimated data rows across {len(series_decl)} declared series; data.csv and editable figure.svg written.",
        "input": {"image": image_path.name, "width": w, "height": h, "meta": meta_path.name},
        "calibration": cal_info,
        "series": summaries,
        "warnings": warnings,
        "uncertainty": {
            "notes": [
                "Recovered values are visual pixel estimates, not recovered original measurements.",
                "Anti-aliasing, JPEG compression, overlapping curves and occlusion introduce uncertainty.",
            ]
        },
        "evidence": {
            "decoder": decoder,
            "script": "digitize.py",
            "input_names": [image_path.name, meta_path.name],
            "axes_present": all(c.confidence != "very_low" for c in (x_cal, y_cal)),
            "raster_embedded": False,
        },
        "artifacts": [
            {"path": "data.csv", "role": "recovered data"},
            {"path": "figure.svg", "role": "editable vector redraw"},
            {"path": "result.json", "role": "case result"},
        ],
    }
    for key, value in contract_values(raw_meta).items():
        result.setdefault(key, value)
    (output_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return status


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) != 3:
        print("usage: digitize.py <image> <meta.json> <output_dir>", file=sys.stderr)
        return 2
    image_path, meta_path, output_dir = Path(argv[0]), Path(argv[1]), Path(argv[2])
    raw_meta = {}
    try:
        raw_meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    except Exception:
        raw_meta = {}
    try:
        status = run_digitize(image_path, meta_path, output_dir, argv)
        return 0 if status in ("success", "partial") else 1
    except Exception as exc:
        write_failure(output_dir, raw_meta if isinstance(raw_meta, dict) else {}, argv, exc)
        print(f"digitization failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
