#!/usr/bin/env python3
"""Dependency-free SVG chart builders.

Every chart embeds an accessible <title>/<desc>, axis labels, sample sizes
when available, and a <metadata> JSON summary so a rendered graphic can be
checked against the numeric results. No external fonts or scripts are used.
"""
from __future__ import annotations

import html
import json
import math

from sda_utils import fmt_num

PALETTE = ["#2f6fb3", "#d17a22", "#3b8c55", "#9b4d9b", "#b23b3b",
           "#4c8c9c", "#8a7a2d", "#555555"]
WIDTH = 900
HEIGHT = 560
MARGIN_L = 78
MARGIN_R = 28
MARGIN_T = 62
MARGIN_B = 78


def _esc(text):
    return html.escape(str(text), quote=True)


def _finite(values):
    return [v for v in values if v is not None and isinstance(v, (int, float)) and math.isfinite(v)]


def _pretty_ticks(lo, hi, count=5):
    if lo is None or hi is None or not math.isfinite(lo) or not math.isfinite(hi):
        return [0.0, 1.0]
    if hi == lo:
        delta = abs(lo) * 0.1 if lo != 0 else 1.0
        lo, hi = lo - delta, hi + delta
    span = hi - lo
    raw = span / max(1, count)
    mag = 10 ** math.floor(math.log10(raw))
    norm = raw / mag
    if norm <= 1:
        step = 1 * mag
    elif norm <= 2:
        step = 2 * mag
    elif norm <= 5:
        step = 5 * mag
    else:
        step = 10 * mag
    start = math.ceil(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 1e-9 and len(ticks) < 30:
        ticks.append(round(v, 12))
        v += step
    if not ticks:
        ticks = [lo, hi]
    return ticks


def _text(x, y, text, anchor="middle", size=12, fill="#222222", weight="normal", rotate=None):
    tr = f' transform="rotate({rotate} {x:.1f} {y:.1f})"' if rotate is not None else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
            f'font-family="DejaVu Sans, Arial, Helvetica, sans-serif" '
            f'font-size="{size}" fill="{fill}" font-weight="{weight}"{tr}>{_esc(text)}</text>')


def _line(x1, y1, x2, y2, stroke="#333", width=1.0, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="{width}"{d}/>')


def _rect(x, y, w, h, fill="#2f6fb3", stroke="#333", opacity=1.0, rx=0):
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0.0, w):.1f}" '
            f'height="{max(0.0, h):.1f}" fill="{fill}" fill-opacity="{opacity}" '
            f'stroke="{stroke}" stroke-width="0.8" rx="{rx}"/>')


def _circle(x, y, r=2.5, fill="#2f6fb3", opacity=0.65):
    return f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}" fill-opacity="{opacity}"/>'


def _wrap_svg(title, desc, body, metadata, width=WIDTH, height=HEIGHT):
    meta = _esc(json.dumps(metadata, ensure_ascii=False, sort_keys=True))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img">\n'
        f'<title>{_esc(title)}</title>\n'
        f'<desc>{_esc(desc)}</desc>\n'
        f'<metadata>{meta}</metadata>\n'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>\n'
        f'{body}\n</svg>\n'
    )


def _axes(title, subtitle, x_label, y_label, x_ticks, y_ticks, x_scale, y_scale,
          x_range=None, y_range=None, width=WIDTH, height=HEIGHT):
    """Return (svg_parts, plot_box) where plot_box=(left, top, right, bottom)."""
    left, top, right, bottom = MARGIN_L, MARGIN_T, width - MARGIN_R, height - MARGIN_B
    parts = []
    parts.append(_text(left, 28, title, anchor="start", size=18, weight="bold", fill="#111111"))
    if subtitle:
        parts.append(_text(left, 48, subtitle, anchor="start", size=12, fill="#555555"))
    # Plot frame
    parts.append(_rect(left, top, right - left, bottom - top, fill="#fbfbfd", stroke="#cccccc"))
    for t in x_ticks:
        x = x_scale(t)
        parts.append(_line(x, bottom, x, bottom + 5, stroke="#333"))
        parts.append(_line(x, top, x, bottom, stroke="#e5e5ea", width=0.6))
        parts.append(_text(x, bottom + 20, fmt_num(t, 4), size=11, fill="#333333"))
    for t in y_ticks:
        y = y_scale(t)
        parts.append(_line(left - 5, y, left, y, stroke="#333"))
        parts.append(_line(left, y, right, y, stroke="#e5e5ea", width=0.6))
        parts.append(_text(left - 9, y + 4, fmt_num(t, 4), anchor="end", size=11, fill="#333333"))
    if x_label:
        parts.append(_text((left + right) / 2, height - 22, x_label, size=13, fill="#222222"))
    if y_label:
        parts.append(_text(20, (top + bottom) / 2, y_label, size=13, fill="#222222", rotate=-90))
    return parts, (left, top, right, bottom)


def histogram_panel(series, title="Numeric distributions", max_panels=6, subtitle=None):
    """series: list of (name, values list, unit or None). Small-multiple histograms."""
    series = [s for s in series if _finite(s[1])][:max_panels]
    if not series:
        return None
    cols = min(2, len(series))
    rows = int(math.ceil(len(series) / cols))
    panel_w, panel_h = 400, 220
    width = max(620, cols * panel_w + 80)
    height = 80 + rows * panel_h + 30
    parts = [_text(30, 28, title, anchor="start", size=18, weight="bold", fill="#111111")]
    if subtitle:
        parts.append(_text(30, 48, subtitle, anchor="start", size=12, fill="#555555"))
    meta_panels = []
    for idx, (name, values, unit) in enumerate(series):
        vals = _finite(values)
        r, c = divmod(idx, cols)
        ox = 30 + c * panel_w + 50
        oy = 80 + r * panel_h + 12
        pw, ph = panel_w - 90, panel_h - 62
        lo, hi = min(vals), max(vals)
        if lo == hi:
            lo -= 0.5
            hi += 0.5
        nbins = min(16, max(5, int(math.sqrt(len(vals)))))
        bins = [0] * nbins
        for v in vals:
            bi = int((v - lo) / (hi - lo) * nbins)
            if bi == nbins:
                bi -= 1
            bins[bi] += 1
        max_count = max(bins) or 1
        x_scale = lambda v, ox=ox, pw=pw, lo=lo, hi=hi: ox + (v - lo) / (hi - lo) * pw
        y_scale = lambda v, oy=oy, ph=ph, mc=max_count: oy + ph - (v / mc) * ph
        parts.append(_rect(ox, oy, pw, ph, fill="#ffffff", stroke="#cccccc"))
        for bi, count in enumerate(bins):
            if count == 0:
                continue
            x1 = ox + bi / nbins * pw
            x2 = ox + (bi + 1) / nbins * pw
            y1 = y_scale(count)
            parts.append(_rect(x1 + 0.5, y1, x2 - x1 - 1.0, oy + ph - y1,
                               fill=PALETTE[idx % len(PALETTE)], stroke="#ffffff", opacity=0.82))
        xt = _pretty_ticks(lo, hi, 4)
        for t in xt:
            x = x_scale(t)
            parts.append(_line(x, oy + ph, x, oy + ph + 4, stroke="#333"))
            parts.append(_text(x, oy + ph + 17, fmt_num(t, 4), size=10, fill="#333333"))
        yt = _pretty_ticks(0, max_count, 3)
        for t in yt:
            y = y_scale(t)
            parts.append(_line(ox - 4, y, ox, y, stroke="#333"))
            parts.append(_text(ox - 7, y + 3, fmt_num(t, 0), anchor="end", size=10, fill="#333333"))
        label = f"{name}" + (f" [{unit}]" if unit else "")
        parts.append(_text(ox, oy - 8, label[:56], anchor="start", size=12, weight="bold", fill="#222222"))
        parts.append(_text(ox + pw - 2, oy + 14, f"n={len(vals)}", anchor="end", size=10, fill="#555555"))
        srt = sorted(vals)
        med = _quantile(srt, 0.5)
        mean_v = sum(vals) / len(vals)
        parts.append(_text(ox + 4, oy + 14, f"mean={fmt_num(mean_v, 3)} med={fmt_num(med, 3)}",
                           anchor="start", size=10, fill="#555555"))
        meta_panels.append({"name": name, "unit": unit, "n": len(vals),
                            "min": lo, "max": hi, "bins": bins, "bin_range": [lo, hi],
                            "mean": mean_v, "median": med})
    metadata = {"chart": "histogram_panel", "panels": meta_panels}
    return _wrap_svg(title, f"Small-multiple histograms for {len(meta_panels)} variables.",
                     "\n".join(parts), metadata, width=width, height=height)


def boxplot_comparison(groups, metric, unit=None, title=None, subtitle=None):
    """groups: dict label -> values. Shows box (Q1/Q3/median), whiskers and points."""
    groups = {k: _finite(v) for k, v in groups.items() if _finite(v)}
    if not groups:
        return None
    labels = list(groups.keys())
    all_vals = [v for vals in groups.values() for v in vals]
    lo, hi = min(all_vals), max(all_vals)
    if lo == hi:
        lo -= 0.5
        hi += 0.5
    pad = (hi - lo) * 0.06
    ylo, yhi = lo - pad, hi + pad
    height = 560
    width = max(720, 120 * len(labels) + 220)
    left, top, right, bottom = 86, 78, width - 30, height - 88
    y_ticks = _pretty_ticks(ylo, yhi, 6)
    y_scale = lambda v: bottom - (v - ylo) / (yhi - ylo) * (bottom - top)
    x_positions = []
    for i, lab in enumerate(labels):
        cx = left + (i + 0.5) * (right - left) / len(labels)
        x_positions.append(cx)
    parts, _ = _axes(
        title or f"{metric} by group",
        subtitle or f"Box = Q1..Q3 with median line; whiskers = 1.5*IQR; every observation shown (n total={len(all_vals)})",
        "group", f"{metric}" + (f" [{unit}]" if unit else ""),
        [], y_ticks, lambda v: v, y_scale,
        width=width, height=height,
    )
    meta_groups = {}
    for i, (lab, cx) in enumerate(zip(labels, x_positions)):
        vals = sorted(groups[lab])
        n = len(vals)
        q1 = _quantile(vals, 0.25)
        q2 = _quantile(vals, 0.50)
        q3 = _quantile(vals, 0.75)
        iqr = q3 - q1
        wlo = min(v for v in vals if v >= q1 - 1.5 * iqr) if vals else q1
        whi = max(v for v in vals if v <= q3 + 1.5 * iqr) if vals else q3
        bw = min(46.0, (right - left) / len(labels) * 0.42)
        color = PALETTE[i % len(PALETTE)]
        parts.append(_rect(cx - bw / 2, y_scale(q3), bw, max(1.0, y_scale(q1) - y_scale(q3)),
                           fill=color, stroke="#222222", opacity=0.55, rx=2))
        parts.append(_line(cx, y_scale(q2), cx + bw / 2, y_scale(q2), stroke="#111111", width=1.8))
        parts.append(_line(cx, y_scale(q2), cx - bw / 2, y_scale(q2), stroke="#111111", width=1.8))
        parts.append(_line(cx, y_scale(q3), cx, y_scale(whi), stroke="#333333", width=1.1))
        parts.append(_line(cx, y_scale(q1), cx, y_scale(wlo), stroke="#333333", width=1.1))
        parts.append(_line(cx - bw / 4, y_scale(whi), cx + bw / 4, y_scale(whi), stroke="#333333"))
        parts.append(_line(cx - bw / 4, y_scale(wlo), cx + bw / 4, y_scale(wlo), stroke="#333333"))
        # Deterministic horizontal spread for visibility (golden-ratio stepping)
        span = max(6.0, bw * 0.42)
        for j, v in enumerate(vals):
            frac = ((j * 0.61803398875) % 1.0) - 0.5
            jx = cx + frac * 2 * span
            parts.append(_circle(jx, y_scale(v), r=2.2, fill=color, opacity=0.45))
        parts.append(_text(cx, bottom + 18, str(lab)[:20], size=11, fill="#222222"))
        parts.append(_text(cx, bottom + 34, f"n={n}", size=10, fill="#555555"))
        meta_groups[str(lab)] = {
            "n": n, "min": vals[0], "q1": q1, "median": q2, "q3": q3,
            "max": vals[-1], "whisker_low": wlo, "whisker_high": whi,
            "outliers_1.5iqr": sum(1 for v in vals if v < wlo or v > whi),
        }
    metadata = {"chart": "boxplot_comparison", "metric": metric, "unit": unit,
                "groups": meta_groups, "y_range": [ylo, yhi],
                "point_layout": "deterministic golden-ratio horizontal spread"}
    return _wrap_svg(title or f"{metric} by group",
                     f"Grouped box-and-point plot for {metric}; all observations shown.",
                     "\n".join(parts), metadata, width=width, height=height)


def _quantile(sorted_vals, q):
    n = len(sorted_vals)
    if n == 0:
        return None
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] * (1 - (pos - lo)) + sorted_vals[hi] * (pos - lo)


def bar_chart(labels, values, title, x_label="", y_label="count", subtitle=None, highlight_negative=False):
    labels = [str(x) for x in labels]
    vals = [float(v) if v is not None and math.isfinite(v) else 0.0 for v in values]
    if not labels:
        return None
    height = 520
    width = max(640, 80 + 55 * len(labels) + 60)
    left, top, right, bottom = 78, 74, width - 26, height - 130
    vmin = min(0.0, min(vals))
    vmax = max(0.0, max(vals))
    if vmax == vmin:
        vmax = vmin + 1.0
    y_ticks = _pretty_ticks(vmin, vmax, 5)
    y_scale = lambda v: bottom - (v - vmin) / (vmax - vmin) * (bottom - top)
    parts = []
    parts.append(_text(left, 28, title, anchor="start", size=18, weight="bold", fill="#111111"))
    if subtitle:
        parts.append(_text(left, 48, subtitle, anchor="start", size=12, fill="#555555"))
    parts.append(_rect(left, top, right - left, bottom - top, fill="#fbfbfd", stroke="#cccccc"))
    for t in y_ticks:
        y = y_scale(t)
        parts.append(_line(left - 5, y, left, y, stroke="#333"))
        parts.append(_line(left, y, right, y, stroke="#e5e5ea", width=0.6))
        parts.append(_text(left - 9, y + 4, fmt_num(t, 4), anchor="end", size=10, fill="#333333"))
    zero_y = y_scale(0.0)
    parts.append(_line(left, zero_y, right, zero_y, stroke="#555555", width=1.0))
    slot = (right - left) / len(labels)
    bw = min(52.0, slot * 0.68)
    for i, (lab, v) in enumerate(zip(labels, vals)):
        cx = left + (i + 0.5) * slot
        color = PALETTE[i % len(PALETTE)]
        if highlight_negative and v < 0:
            color = "#b23b3b"
        y0, y1 = y_scale(v), zero_y
        parts.append(_rect(cx - bw / 2, min(y0, y1), bw, abs(y1 - y0), fill=color,
                           stroke="#333333", opacity=0.85))
        parts.append(_text(cx, y_scale(v) - 4 if v >= 0 else y_scale(v) + 12,
                           fmt_num(v, 3), size=9, fill="#222222"))
        display = lab if len(lab) <= 12 else lab[:11] + "…"
        parts.append(_text(cx, bottom + 14, display, size=10, fill="#222222", rotate=-35))
    if x_label:
        parts.append(_text((left + right) / 2, height - 14, x_label, size=12, fill="#222222"))
    parts.append(_text(18, (top + bottom) / 2, y_label, size=12, fill="#222222", rotate=-90))
    metadata = {"chart": "bar_chart", "x_label": x_label, "y_label": y_label,
                "labels": labels, "values": vals}
    return _wrap_svg(title, f"Bar chart: {title}. Values are printed on each bar.",
                     "\n".join(parts), metadata, width=width, height=height)


def correlation_heatmap(names, matrix, title="Pearson correlation matrix"):
    n = len(names)
    if n < 2:
        return None
    cell = min(62, max(34, 620 // n))
    width = 110 + n * cell
    height = 110 + n * cell + 40
    left, top = 110, 80
    parts = [_text(24, 28, title, anchor="start", size=18, weight="bold", fill="#111111"),
             _text(24, 48, "Cell value = Pearson r; number of complete pairs in tooltip metadata. Blue positive, red negative.",
                   anchor="start", size=11, fill="#555555")]
    for i, name in enumerate(names):
        y = top + (i + 0.5) * cell
        parts.append(_text(left - 6, y + 3, str(name)[:16], anchor="end", size=10, fill="#222222"))
        x = left + (i + 0.5) * cell
        parts.append(_text(x, top - 8, str(name)[:14], size=9, fill="#222222", rotate=-45))
    for i in range(n):
        for j in range(n):
            r = matrix[i][j]
            if r is None:
                fill = "#eeeeee"
                txt = "NA"
            else:
                r_clamped = max(-1.0, min(1.0, r))
                if r_clamped >= 0:
                    # white -> deep blue
                    intensity = r_clamped
                    fill = f"rgb({int(255 - 150 * intensity)},{int(255 - 105 * intensity)},{int(255 - 15 * intensity)})"
                else:
                    intensity = -r_clamped
                    fill = f"rgb({int(255 - 15 * intensity)},{int(255 - 120 * intensity)},{int(255 - 120 * intensity)})"
                txt = fmt_num(r, 2)
            x = left + j * cell
            y = top + i * cell
            parts.append(_rect(x, y, cell, cell, fill=fill, stroke="#ffffff", opacity=1.0))
            parts.append(_text(x + cell / 2, y + cell / 2 + 4, txt, size=9, fill="#111111"))
    metadata = {"chart": "correlation_heatmap", "variables": names, "matrix_r": matrix}
    return _wrap_svg(title, "Pairwise Pearson correlation heatmap.", "\n".join(parts),
                     metadata, width=width, height=height)


def scatter_with_fit(xs, ys, x_name, y_name, r=None, n=None, title=None):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None
             and math.isfinite(x) and math.isfinite(y)]
    if len(pairs) < 2:
        return None
    xv = [p[0] for p in pairs]
    yv = [p[1] for p in pairs]
    width, height = 820, 560
    xlo, xhi = min(xv), max(xv)
    ylo, yhi = min(yv), max(yv)
    if xlo == xhi:
        xlo -= 0.5
        xhi += 0.5
    if ylo == yhi:
        ylo -= 0.5
        yhi += 0.5
    xp, yp = (xhi - xlo) * 0.05, (yhi - ylo) * 0.05
    xlo, xhi, ylo, yhi = xlo - xp, xhi + xp, ylo - yp, yhi + yp
    left, top, right, bottom = MARGIN_L, MARGIN_T, width - MARGIN_R, height - MARGIN_B
    x_scale = lambda v: left + (v - xlo) / (xhi - xlo) * (right - left)
    y_scale = lambda v: bottom - (v - ylo) / (yhi - ylo) * (bottom - top)
    xt = _pretty_ticks(xlo, xhi, 5)
    yt = _pretty_ticks(ylo, yhi, 5)
    parts, _ = _axes(title or f"{y_name} vs {x_name}",
                     f"n={len(pairs)} complete pairs" + (f"; Pearson r={fmt_num(r, 3)}" if r is not None else ""),
                     x_name, y_name, xt, yt, x_scale, y_scale, width=width, height=height)
    for x, y in pairs:
        parts.append(_circle(x_scale(x), y_scale(y), r=3.0, fill="#2f6fb3", opacity=0.55))
    if len(pairs) >= 3:
        mx = sum(xv) / len(xv)
        my = sum(yv) / len(yv)
        sxx = sum((x - mx) ** 2 for x in xv)
        sxy = sum((x - mx) * (y - my) for x, y in pairs)
        if sxx > 0:
            slope = sxy / sxx
            intercept = my - slope * mx
            x1, x2 = min(xv), max(xv)
            parts.append(_line(x_scale(x1), y_scale(intercept + slope * x1),
                               x_scale(x2), y_scale(intercept + slope * x2),
                               stroke="#d17a22", width=2.0, dash="6,4"))
    metadata = {"chart": "scatter_with_fit", "x": x_name, "y": y_name,
                "n": len(pairs), "pearson_r": r, "x_range": [xlo, xhi], "y_range": [ylo, yhi]}
    return _wrap_svg(title or f"{y_name} vs {x_name}",
                     f"Scatter plot with dashed ordinary least-squares line.",
                     "\n".join(parts), metadata, width=width, height=height)


def regression_diagnostics(y_true, y_pred, residuals, response_name, title="Regression diagnostics"):
    if not y_true or len(y_true) != len(y_pred):
        return None
    width, height = 900, 430
    parts = [_text(30, 28, title, anchor="start", size=18, weight="bold", fill="#111111"),
             _text(30, 48, f"n={len(y_true)}; left: observed vs predicted (1:1 line); right: residuals vs predicted.",
                   anchor="start", size=11, fill="#555555")]
    # Left panel
    lo = min(min(y_true), min(y_pred))
    hi = max(max(y_true), max(y_pred))
    if lo == hi:
        lo -= 0.5
        hi += 0.5
    pad = (hi - lo) * 0.08
    lo, hi = lo - pad, hi + pad
    panels = [(30, 78, 420, 330, "predicted", "observed", "obs_vs_pred")]
    # Right panel
    rlo, rhi = min(residuals + [0]), max(residuals + [0])
    if rlo == rhi:
        rlo -= 0.5
        rhi += 0.5
    rpad = (rhi - rlo) * 0.1
    panels.append((480, 78, 390, 330, "predicted", "residual", "resid_vs_pred"))
    # Left drawing
    lx, ly, lw, lh = 30 + 60, 78, 420 - 80, 330 - 30
    xs = lambda v: lx + (v - lo) / (hi - lo) * lw
    ys = lambda v: ly + lh - (v - lo) / (hi - lo) * lh
    parts.append(_rect(lx, ly, lw, lh, fill="#fbfbfd", stroke="#cccccc"))
    parts.append(_line(xs(lo), ys(lo), xs(hi), ys(hi), stroke="#555555", dash="5,4"))
    for a, b in zip(y_pred, y_true):
        if a is None or b is None:
            continue
        parts.append(_circle(xs(a), ys(b), r=2.8, fill="#2f6fb3", opacity=0.55))
    for t in _pretty_ticks(lo, hi, 4):
        parts.append(_text(xs(t), ly + lh + 18, fmt_num(t, 3), size=10, fill="#333333"))
        parts.append(_text(lx - 8, ys(t) + 3, fmt_num(t, 3), anchor="end", size=10, fill="#333333"))
    parts.append(_text(lx + lw / 2, ly + lh + 38, f"predicted {response_name}", size=11, fill="#222222"))
    parts.append(_text(22, ly + lh / 2, f"observed {response_name}", size=11, fill="#222222", rotate=-90))
    # Right drawing
    rx, ry, rw, rh = 480 + 55, 78, 390 - 70, 330 - 30
    xmax_pred = max(y_pred) if y_pred else 1.0
    xmin_pred = min(y_pred) if y_pred else 0.0
    if xmax_pred == xmin_pred:
        xmax_pred += 0.5
        xmin_pred -= 0.5
    rpadx = (xmax_pred - xmin_pred) * 0.05
    xmin_pred -= rpadx
    xmax_pred += rpadx
    rxs = lambda v: rx + (v - xmin_pred) / (xmax_pred - xmin_pred) * rw
    rys = lambda v: ry + rh - (v - rlo) / (rhi - rlo) * rh
    parts.append(_rect(rx, ry, rw, rh, fill="#fbfbfd", stroke="#cccccc"))
    parts.append(_line(rx, rys(0), rx + rw, rys(0), stroke="#555555", dash="5,4"))
    for a, b in zip(y_pred, residuals):
        if a is None or b is None:
            continue
        parts.append(_circle(rxs(a), rys(b), r=2.8, fill="#d17a22", opacity=0.55))
    for t in _pretty_ticks(xmin_pred, xmax_pred, 4):
        parts.append(_text(rxs(t), ry + rh + 18, fmt_num(t, 3), size=10, fill="#333333"))
    for t in _pretty_ticks(rlo, rhi, 4):
        parts.append(_text(rx - 8, rys(t) + 3, fmt_num(t, 3), anchor="end", size=10, fill="#333333"))
    parts.append(_text(rx + rw / 2, ry + rh + 38, f"predicted {response_name}", size=11, fill="#222222"))
    parts.append(_text(462, ry + rh / 2, "residual", size=11, fill="#222222", rotate=-90))
    metadata = {"chart": "regression_diagnostics", "response": response_name,
                "n": len(y_true), "observed_vs_predicted_range": [lo, hi],
                "residual_range": [rlo, rhi]}
    return _wrap_svg(title, "Observed-vs-predicted and residual-vs-predicted diagnostic panels.",
                     "\n".join(parts), metadata, width=width, height=height)
