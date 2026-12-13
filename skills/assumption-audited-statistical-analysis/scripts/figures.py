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


def _fmt(value):
    if value is None:
        return "NA"
    if isinstance(value, float):
        return "%.4g" % value
    return str(value)


def write_all(substantive, records, spec, output_dir):
    figures_dir = os.path.join(output_dir, "figures")
    os.makedirs(figures_dir, exist_ok=True)
    written = []
    plan = substantive.get("figure_plan", {}).get("charts", [])
    for chart in plan:
        try:
            if chart["chart"] == "box_strip":
                grouped = {}
                for record in records:
                    label = record.get(chart["x"])
                    value = dio.to_float(record.get(chart["y"]))
                    if label is None or value is None:
                        continue
                    grouped.setdefault(str(label), []).append(value)
                svg = box_strip_svg(grouped, chart["x"], chart["y"])
            elif chart["chart"] == "scatter":
                xs, ys = [], []
                for record in records:
                    x = dio.to_float(record.get(chart["x"]))
                    y = dio.to_float(record.get(chart["y"]))
                    if x is not None and y is not None:
                        xs.append(x)
                        ys.append(y)
                if not xs:
                    continue
                svg = scatter_svg(xs, ys, chart["x"], chart["y"])
            elif chart["chart"] == "histogram":
                values = [dio.to_float(r.get(chart["x"])) for r in records]
                values = [v for v in values if v is not None]
                svg = histogram_svg(values, chart["x"])
            elif chart["chart"] == "grouped_bar":
                comp = next((c for c in substantive["comparisons"]
                             if c.get("id") == chart.get("comparison_id",
                                                         chart["id"])), None)
                if not comp or "contingency_table" not in comp:
                    continue
                table = comp["contingency_table"]
                rows = sorted({str(r.get(comp.get("rows"))) for r in records
                               if r.get(comp.get("rows")) is not None})
                cols = sorted({str(r.get(comp.get("cols"))) for r in records
                               if r.get(comp.get("cols")) is not None})
                svg = grouped_bar_svg(table, rows, cols)
            else:
                continue
            path = os.path.join(figures_dir, chart["id"] + ".svg")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(svg)
            written.append(chart["id"] + ".svg")
        except Exception:  # noqa: BLE001 - a figure must never break the report
            continue
    return written
