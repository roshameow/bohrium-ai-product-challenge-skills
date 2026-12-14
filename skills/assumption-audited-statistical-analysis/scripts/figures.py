#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""figures -- dependency-free SVG figures for the statistical report.

The engine never needs a plotting library: it emits plain SVG text, so a report
can be inspected, diffed and archived without a binary toolchain.  The renderer
covers the four layouts the case repertoire needs: a box-and-raw-point group
comparison, a scatter plot, a histogram, and a grouped count bar chart.

Only the standard library is used.  The output is deterministic.
"""

from __future__ import annotations

import html
import math
import os

import analysis_methods as am
import data_io as dio

PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9",
           "#000000", "#F0E442"]


def _esc(text):
    return html.escape(str(text), quote=True)


def _svg(width, height, body):
    return ("<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"%d\" height=\"%d\" "
            "viewBox=\"0 0 %d %d\" font-family=\"Helvetica, Arial, sans-serif\">\n"
            "%s</svg>\n" % (width, height, width, height, body))


def _axis(x0, y0, x1, y1, xlabel, ylabel):
    parts = ['<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333" stroke-width="1"/>'
             % (x0, y0, x1, y1)]
    parts.append('<text x="%d" y="%d" font-size="12" text-anchor="middle">%s</text>'
                 % ((x0 + x1) // 2, y1 + 32, _esc(xlabel)))
    parts.append('<text x="%d" y="%d" font-size="12" text-anchor="middle" '
                 'transform="rotate(-90 %d %d)">%s</text>'
                 % (x0 - 46, (y0 + y1) // 2, x0 - 46, (y0 + y1) // 2, _esc(ylabel)))
    return parts


def _scale(value, lo, hi, a, b):
    if hi == lo:
        return (a + b) / 2.0
    return a + (b - a) * (value - lo) / (hi - lo)


def box_strip_svg(values_by_label, xlabel, ylabel):
    labels = list(values_by_label)
    all_values = [v for vals in values_by_label.values() for v in vals]
    width, height = 720, 420
    x0, y0, x1, y1 = 70, 30, 680, 360
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    if not all_values:
        body.append("<text x='320' y='200' font-size='14' text-anchor='middle'>"
                    "no observations</text>")
        return _svg(width, height, "\n".join(body))
    lo, hi = min(all_values), max(all_values)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    body += _axis(x0, y0, x0, y1, xlabel, ylabel)
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (x0, y1, x1, y1))
    slot = (x1 - x0) / max(1, len(labels))
    for i, label in enumerate(labels):
        values = sorted(v for v in values_by_label[label] if v is not None)
        cx = x0 + slot * (i + 0.5)
        color = PALETTE[i % len(PALETTE)]
        if values:
            q1 = am.quantile(values, 0.25)
            med = am.quantile(values, 0.5)
            q3 = am.quantile(values, 0.75)
            low, high = values[0], values[-1]
            bw = slot * 0.42
            def y(v):
                return _scale(v, lo, hi, y1, y0)
            body.append("<line x1='%.1f' y1='%.1f' x2='%.1f' y2='%.1f' stroke='%s'/>"
                        % (cx, y(low), cx, y(high), color))
            body.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' "
                        "fill='none' stroke='%s'/>"
                        % (cx - bw / 2, y(q3), bw, max(1.0, y(q1) - y(q3)), color))
            body.append("<line x1='%.1f' y1='%.1f' x2='%.1f' y2='%.1f' stroke='%s' "
                        "stroke-width='2'/>"
                        % (cx - bw / 2, y(med), cx + bw / 2, y(med), color))
            step = max(1, len(values) // 40)
            for j in range(0, len(values), step):
                jitter = ((j * 37) % 21 - 10) / 10.0 * (bw * 0.28)
                body.append("<circle cx='%.1f' cy='%.1f' r='2.2' fill='%s' "
                            "fill-opacity='0.55'/>" % (cx + jitter, y(values[j]), color))
            body.append("<text x='%.1f' y='%d' font-size='12' text-anchor='middle'>"
                        "%s (n=%d)</text>" % (cx, y1 + 16, _esc(label), len(values)))
    return _svg(width, height, "\n".join(body))


def scatter_svg(xs, ys, xlabel, ylabel):
    width, height = 640, 420
    x0, y0, x1, y1 = 70, 30, 610, 360
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    if not xs or not ys:
        body.append("<text x='320' y='200' font-size='14' text-anchor='middle'>"
                    "no observations</text>")
        return _svg(width, height, "\n".join(body))
    xlo, xhi = min(xs), max(xs)
    ylo, yhi = min(ys), max(ys)
    xpad = (xhi - xlo) * 0.06 or 1.0
    ypad = (yhi - ylo) * 0.06 or 1.0
    xlo, xhi, ylo, yhi = xlo - xpad, xhi + xpad, ylo - ypad, yhi + ypad
    body += _axis(x0, y0, x0, y1, xlabel, ylabel)
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (x0, y1, x1, y1))
    for x, y in zip(xs, ys):
        px = _scale(x, xlo, xhi, x0, x1)
        py = _scale(y, ylo, yhi, y1, y0)
        body.append("<circle cx='%.1f' cy='%.1f' r='2.6' fill='#0072B2' "
                    "fill-opacity='0.6'/>" % (px, py))
    body.append("<text x='%d' y='%d' font-size='11' fill='#444'>n=%d</text>"
                % (x1 - 40, y0 + 14, len(xs)))
    return _svg(width, height, "\n".join(body))


def histogram_svg(values, xlabel, ylabel="count"):
    values = sorted(v for v in values if v is not None)
    n = len(values)
    width, height = 640, 400
    x0, y0, x1, y1 = 70, 30, 610, 340
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    if n == 0:
        body.append("<text x='320' y='200' font-size='14' text-anchor='middle'>"
                    "no observations</text>")
        return _svg(width, height, "\n".join(body))
    iqr = am.quantile(values, 0.75) - am.quantile(values, 0.25)
    fd_width = 2.0 * iqr / (n ** (1.0 / 3.0)) if iqr > 0 else 0.0
    span = values[-1] - values[0]
    bins = int(math.ceil(span / fd_width)) if fd_width > 0 and span > 0 else 0
    bins = min(40, max(5, bins))
    lo, hi = values[0], values[-1]
    if hi == lo:
        hi = lo + 1.0
    counts = [0] * bins
    for v in values:
        idx = min(bins - 1, int((v - lo) / (hi - lo) * bins))
        counts[idx] += 1
    cmax = max(counts)
    body += _axis(x0, y0, x0, y1, xlabel, ylabel)
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (x0, y1, x1, y1))
    bw = (x1 - x0) / bins
    for i, count in enumerate(counts):
        bar_h = _scale(count, 0, cmax, 0, y1 - y0) if cmax else 0
        body.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' "
                    "fill='#56B4E9' stroke='#0072B2'/>"
                    % (x0 + i * bw + 0.5, y1 - bar_h, max(1.0, bw - 1.0), bar_h))
    mean = am._mean(values)
    mx = _scale(mean, lo, hi, x0, x1)
    body.append("<line x1='%.1f' y1='%d' x2='%.1f' y2='%d' stroke='#D55E00' "
                "stroke-width='2' stroke-dasharray='4 3'/>" % (mx, y0, mx, y1))
    body.append("<text x='%.1f' y='%d' font-size='11' fill='#D55E00' "
                "text-anchor='middle'>mean=%s</text>"
                % (mx, y0 - 6 if y0 > 20 else y0 + 14, _fmt(mean)))
    return _svg(width, height, "\n".join(body))


def grouped_bar_svg(table, row_labels, col_labels, xlabel=""):
    width, height = 640, 400
    x0, y0, x1, y1 = 70, 30, 610, 340
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    body += _axis(x0, y0, x0, y1, xlabel, "count")
    max_count = max((max(row) for row in table), default=1) or 1
    slot = (x1 - x0) / max(1, len(table))
    bar_w = slot / max(1, len(col_labels) + 1)
    for i, row in enumerate(table):
        for j, count in enumerate(row):
            bar_h = _scale(count, 0, max_count, 0, y1 - y0)
            bx = x0 + slot * (i + 0.1) + j * bar_w
            body.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' "
                        "fill='%s' fill-opacity='0.8' stroke='#333'/>"
                        % (bx, y1 - bar_h, max(1.0, bar_w - 2), bar_h,
                           PALETTE[j % len(PALETTE)]))
        body.append("<text x='%.1f' y='%d' font-size='11' text-anchor='middle'>"
                    "%s</text>" % (x0 + slot * (i + 0.5), y1 + 16, _esc(row_labels[i])))
    legend_x = x1 - 120
    for j, label in enumerate(col_labels):
        body.append("<rect x='%d' y='%d' width='10' height='10' fill='%s'/>"
                    % (legend_x, y0 + j * 16, PALETTE[j % len(PALETTE)]))
        body.append("<text x='%d' y='%d' font-size='11'>%s</text>"
                    % (legend_x + 14, y0 + 9 + j * 16, _esc(label)))
    return _svg(width, height, "\n".join(body))


def paired_slope_svg(pairs, left_label, right_label, unit=None):
    """Paired before/after values: one line per subject, both points visible."""
    width, height = 560, 420
    x0, y0, x1, y1 = 130, 30, 430, 360
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    clean = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not clean:
        body.append("<text x='280' y='200' font-size='14' text-anchor='middle'>"
                    "no paired observations</text>")
        return _svg(width, height, "\n".join(body))
    values = [v for pair in clean for v in pair]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    xl, xr = x0 + 30, x1 - 30
    ylabel_left = left_label + ((" (%s)" % unit) if unit else "")
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (x0, y0, x0, y1))
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (x0, y0, x1, y0))
    body.append("<line x1='%d' y1='%d' x2='%d' y2='%d' stroke='#333'/>"
                % (xr, y0, xr, y1))
    for a, b in clean:
        ya = _scale(a, lo, hi, y1, y0)
        yb = _scale(b, lo, hi, y1, y0)
        direction = "#D55E00" if b > a else "#0072B2"
        body.append("<line x1='%d' y1='%.1f' x2='%d' y2='%.1f' stroke='%s' "
                    "stroke-opacity='0.45'/>" % (xl, ya, xr, yb, direction))
        body.append("<circle cx='%d' cy='%.1f' r='2.4' fill='%s' "
                    "fill-opacity='0.7'/>" % (xl, ya, direction))
        body.append("<circle cx='%d' cy='%.1f' r='2.4' fill='%s' "
                    "fill-opacity='0.7'/>" % (xr, yb, direction))
    body.append("<text x='%d' y='%d' font-size='12' text-anchor='middle'>%s</text>"
                % (xl, y1 + 26, _esc(left_label)))
    body.append("<text x='%d' y='%d' font-size='12' text-anchor='middle'>%s</text>"
                % (xr, y1 + 26, _esc(right_label)))
    body.append("<text x='%d' y='%d' font-size='11' fill='#444'>n=%d pairs"
                "</text>" % (x1 - 60, y0 + 14, len(clean)))
    return _svg(width, height, "\n".join(body))


def proportion_bar_svg(successes, failures, success_label, fail_label, unit=None):
    """Successes versus failures against the declared null proportion."""
    width, height = 520, 380
    x0, y0, x1, y1 = 90, 40, 470, 320
    body = ["<rect x='0' y='0' width='%d' height='%d' fill='white'/>" % (width, height)]
    total = (successes or 0) + (failures or 0)
    if total <= 0:
        body.append("<text x='260' y='180' font-size='14' text-anchor='middle'>"
                    "no observations</text>")
        return _svg(width, height, "\n".join(body))
    body += _axis(x0, y0, x0, y1, "outcome", "count")
    bars = [(success_label, successes, "#009E73"),
            (fail_label, failures, "#D55E00")]
    slot = (x1 - x0) / 2.0
    cmax = max(successes, failures) or 1
    for i, (label, value, color) in enumerate(bars):
        bar_h = _scale(value, 0, cmax, 0, y1 - y0)
        cx = x0 + slot * (i + 0.5)
        body.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='%s' "
                    "fill-opacity='0.8' stroke='#333'/>"
                    % (cx - slot * 0.3, y1 - bar_h, slot * 0.6, bar_h, color))
        body.append("<text x='%.1f' y='%d' font-size='11' text-anchor='middle'>"
                    "%s (%.4g)</text>" % (cx, y1 + 16, _esc(label), value))
    body.append("<text x='%d' y='%d' font-size='11' fill='#444'>n=%d observations"
                "</text>" % (x1 - 120, y0 + 14, total))
    return _svg(width, height, "\n".join(body))


def _fmt(value):
    if value is None:
        return "NA"
    if isinstance(value, float):
        return "%.4g" % value
    return str(value)


def _records_for_chart(chart, records):
    """Records the chart should show: the comparison's levels when declared."""
    levels = chart.get("levels")
    if not levels:
        return records
    wanted = {str(level) for level in levels}
    return [record for record in records
            if record.get(chart.get("x")) is not None
            and str(record.get(chart.get("x"))) in wanted]


def _count_obs(chart, records):
    """How many observations the chart actually plotted."""
    kind = chart.get("chart")
    n = 0
    for record in _records_for_chart(chart, records):
        if kind == "box_strip":
            ok = (record.get(chart["x"]) is not None
                  and dio.to_number(record.get(chart["y"])) is not None)
        elif kind == "scatter":
            ok = (dio.to_number(record.get(chart["x"])) is not None
                  and dio.to_number(record.get(chart["y"])) is not None)
        elif kind == "histogram":
            ok = dio.to_number(record.get(chart["x"])) is not None
        elif kind == "paired_slope":
            ok = (dio.to_number(record.get(chart["left"])) is not None
                  and dio.to_number(record.get(chart["right"])) is not None)
        elif kind == "grouped_bar":
            ok = (record.get(chart["rows"]) is not None
                  and record.get(chart["cols"]) is not None)
        elif kind == "proportion_bar":
            ok = record.get(chart["x"]) is not None
        else:
            return None
        n += 1 if ok else 0
    return n


def render_svg(chart, records, comparisons):
    """Return the SVG text for one chart, or ``None`` when it has no data."""
    kind = chart.get("chart")
    if kind == "box_strip":
        grouped = {}
        for record in _records_for_chart(chart, records):
            label = record.get(chart["x"])
            value = dio.to_number(record.get(chart["y"]))
            if label is None or value is None:
                continue
            grouped.setdefault(str(label), []).append(value)
        return box_strip_svg(grouped, chart["x"], chart["y"])
    if kind == "scatter":
        xs, ys = [], []
        for record in records:
            x = dio.to_number(record.get(chart["x"]))
            y = dio.to_number(record.get(chart["y"]))
            if x is not None and y is not None:
                xs.append(x)
                ys.append(y)
        if not xs:
            return None
        return scatter_svg(xs, ys, chart["x"], chart["y"])
    if kind == "histogram":
        values = [dio.to_number(r.get(chart["x"])) for r in records]
        values = [v for v in values if v is not None]
        if not values:
            return None
        return histogram_svg(values, chart["x"])
    if kind == "paired_slope":
        pairs = [(dio.to_number(r.get(chart["left"])),
                  dio.to_number(r.get(chart["right"]))) for r in records]
        if not any(a is not None and b is not None for a, b in pairs):
            return None
        return paired_slope_svg(pairs, chart["left"], chart["right"], chart.get("units"))
    if kind == "grouped_bar":
        comp = next((c for c in comparisons
                     if c.get("id") == chart.get("comparison_id", chart["id"])), None)
        if not comp or "contingency_table" not in comp:
            return None
        table = comp["contingency_table"]
        rows = sorted({str(r.get(comp.get("rows"))) for r in records
                       if r.get(comp.get("rows")) is not None})
        cols = sorted({str(r.get(comp.get("cols"))) for r in records
                       if r.get(comp.get("cols")) is not None})
        return grouped_bar_svg(table, rows, cols)
    if kind == "proportion_bar":
        comp = next((c for c in comparisons
                     if c.get("id") == chart.get("comparison_id", chart["id"])), None)
        if not comp:
            return None
        positive = comp.get("n_successes")
        negative = comp.get("n_trials") - positive if positive is not None and comp.get("n_trials") is not None else None
        if positive is None or negative is None:
            return None
        return proportion_bar_svg(positive, negative,
                                  str(comp.get("success_value") or "success"),
                                  "other")
    return None


def write_all(plan, records, comparisons, output_dir):
    """Render every planned chart and return one record per written figure.

    Rendering never raises: a chart that cannot be drawn is reported with
    ``rendered: false`` and the reason, and the rest of the figures are still
    written.  The returned records are attached to the figure plan so the
    structured result states exactly which files exist.
    """
    figures_dir = os.path.join(output_dir, "figures")
    os.makedirs(figures_dir, exist_ok=True)
    written = []
    for chart in plan:
        entry = {"id": chart.get("id"), "chart": chart.get("chart"),
                 "n_observations": _count_obs(chart, records)}
        try:
            svg = render_svg(chart, records, comparisons)
        except Exception as exc:  # noqa: BLE001 - a figure must never break the report
            entry["rendered"] = False
            entry["error"] = "%s: %s" % (type(exc).__name__, exc)
            written.append(entry)
            continue
        if svg is None:
            entry["rendered"] = False
            entry["note"] = "no plottable observations for this chart"
            written.append(entry)
            continue
        path = os.path.join(figures_dir, chart["id"] + ".svg")
        data = svg.encode("utf-8")
        with open(path, "wb") as handle:
            handle.write(data)
        entry["rendered"] = True
        entry["path"] = "figures/" + chart["id"] + ".svg"
        entry["bytes"] = len(data)
        entry["sha256"] = dio.sha256_bytes(data)
        written.append(entry)
    return written
