#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""curves.py -- turn sweeps and per-group outcome tables into trend statements.

Two producers, one vocabulary:

``curve_features(series)``
    For an x-y sweep (bending trace, spectrum, release profile, learning curve):
    baseline window, endpoint window, amplitude, OLS slope with R^2, head/tail
    slopes, knee (maximum distance from the chord, i.e. Kneedle, cross-checked
    against maximum second difference), plateau test, saturation run length,
    axis reversals, monotonicity.

``metric_trends(table)``
    For a table of outcomes by group (5 splits x 2 estimators, 12 sheets of
    assay means): the ordered level series per response, level-to-level slope,
    best/worst gap, and per-level replicate dispersion.

Every number returned carries the interval it came from, so a reader can recompute
it from the cited rows.  Thresholds are read from config/thresholds.json.
"""

from __future__ import annotations

import math
import re

import metrics as M
from expio import parse_number, split_unit


def _window(n, frac, lo=2, hi=10):
    w = int(round(frac * n))
    return max(lo, min(hi, w)) if n >= lo else max(1, n)


def smooth(ys, window):
    """Centered moving average with a shrinking window at the edges."""
    n = len(ys)
    if window <= 1 or n < 3:
        return list(ys)
    half = window // 2
    out = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        chunk = [v for v in ys[lo:hi] if v is not None]
        out.append(sum(chunk) / len(chunk) if chunk else None)
    return out


def _diff(ys):
    return [None] + [ys[i] - ys[i - 1] if ys[i] is not None and ys[i - 1] is not None else None
                     for i in range(1, len(ys))]


def _argmax_abs(seq, mask=None):
    best, best_i = None, None
    for i, v in enumerate(seq):
        if v is None:
            continue
        if mask is not None and not mask(i):
            continue
        if best is None or abs(v) > abs(best):
            best, best_i = v, i
    return best_i, best


def _series_y(series, response):
    pts = series["points"]
    ys = [p["y"].get(response) for p in pts]
    xs = [p["x"] for p in pts]
    return xs, ys


def curve_features(series, response, cfg, units=None, declared_max=None):
    # Keep each point's original row so every later finding cites the row the
    # value actually came from.  A missing reading in one response column must
    # not shift the pointers of the remaining points in a multi-response sweep.
    keep = [(p["x"], p["y"][response], p["row"]) for p in series["points"]
            if p["y"].get(response) is not None and p["x"] is not None]
    if len(keep) < 2:
        return None
    xs = [k[0] for k in keep]
    ys = [k[1] for k in keep]
    rows = [k[2] for k in keep]
    n = len(ys)
    tcfg = cfg["trend"]
    unit = (units or {}).get(response)

    window = max(tcfg["smooth_window_min"],
                 min(tcfg["smooth_window_max"], max(1, n // tcfg["smooth_window_divisor"] * 2 + 1)))
    if window % 2 == 0:
        window += 1
    ys_s = smooth(ys, window)

    n_head = _window(n, tcfg["head_frac"])
    n_tail = _window(n, tcfg["tail_frac"])
    head = ys_s[:n_head]
    tail = ys_s[-n_tail:]
    baseline = M.mean(head)
    endpoint = M.mean(tail)
    delta = (endpoint - baseline) if (baseline is not None and endpoint is not None) else None
    y_min, y_max = min(ys), max(ys)
    amplitude = y_max - y_min
    rel = M.rel_change(baseline, endpoint)

    full_fit = M.ols(xs, ys_s)
    head_fit = M.ols(xs[:n_head], ys_s[:n_head]) if n_head >= 3 else None
    tail_fit = M.ols(xs[-n_tail:], ys_s[-n_tail:]) if n_tail >= 3 else None

    # monotonicity of the raw series (response) and of the axis itself
    raw = _diff(ys)
    diffs = [d for d in raw if d is not None]
    pos = sum(1 for d in diffs if d > 0)
    neg = sum(1 for d in diffs if d < 0)
    rev = min(pos, neg)
    mono = (max(pos, neg) / float(len(diffs))) if diffs else 0.0
    direction = "rising" if pos > neg else ("falling" if neg > pos else "flat")
    xdiffs = [b - a for a, b in zip(xs[:-1], xs[1:]) if b != a]
    x_rev = min(sum(1 for d in xdiffs if d > 0), sum(1 for d in xdiffs if d < 0)) \
        if xdiffs else 0

    # knee: maximal distance from the chord joining the first and last smoothed point
    knee = None
    if n >= tcfg["knee_min_points"] and amplitude > 0 and xs[-1] != xs[0]:
        x0, x1 = xs[0], xs[-1]
        y0, y1 = ys_s[0], ys_s[-1]
        best_d, best_i = None, None
        for i in range(1, n - 1):
            x, y = xs[i], ys_s[i]
            # perpendicular distance to the chord, in normalised coordinates
            tx = (x - x0) / (x1 - x0)
            chord_y = y0 + (y1 - y0) * tx
            d = abs(y - chord_y)
            if best_d is None or d > best_d:
                best_d, best_i = d, i
        if best_i is not None and best_d is not None and amplitude > 0:
            knee = {"index": best_i, "x": xs[best_i], "y": ys_s[best_i],
                    "distance": best_d, "fraction_of_amplitude": best_d / amplitude,
                    "method": "max distance from first-last chord (Kneedle), raw points",
                    "cross_check_second_difference_x": None}
            d2 = [None] * n
            for i in range(1, n - 1):
                if None not in (ys_s[i - 1], ys_s[i], ys_s[i + 1]):
                    d2[i] = ys_s[i + 1] - 2 * ys_s[i] + ys_s[i - 1]
            i2, _v2 = _argmax_abs(d2, mask=lambda i: 0 < i < n - 1)
            if i2 is not None:
                knee["cross_check_second_difference_x"] = xs[i2]
                knee["agrees_with_curvature"] = abs(xs[i2] - xs[best_i]) <= max(
                    1.0, 0.1 * abs(xs[-1] - xs[0]))

    # plateau
    plateau = None
    max_slope = 0.0
    for fit in (head_fit, tail_fit, full_fit):
        if fit and fit["slope"] is not None:
            max_slope = max(max_slope, abs(fit["slope"]))
    tail_range = (max(tail) - min(tail)) if len(tail) >= 2 else None
    tail_slope = tail_fit["slope"] if tail_fit else None
    if amplitude > 0 and tail_range is not None:
        slope_ratio = abs(tail_slope) / max_slope if (tail_slope is not None and max_slope > 0) else 0.0
        amp_frac = tail_range / amplitude
        plateau = {
            "tail_window_n": len(tail),
            "tail_range": tail_range,
            "tail_range_fraction_of_amplitude": amp_frac,
            "tail_slope": tail_slope,
            "tail_slope_over_max_slope": slope_ratio,
            "is_plateau": bool(slope_ratio <= tcfg["plateau_slope_ratio"]
                               and amp_frac <= tcfg["plateau_amplitude_frac"]),
            "rule": "tail slope <= %.2f * max|slope| AND tail range <= %.2f * amplitude"
                    % (tcfg["plateau_slope_ratio"], tcfg["plateau_amplitude_frac"]),
        }

    # saturation: repeated identical (or near-identical) maximum
    tol = cfg["anomaly"]["saturation_tolerance_rel"]
    at_max = [i for i, y in enumerate(ys) if amplitude > 0 and abs(y - y_max) <= tol * max(1.0, abs(y_max))]
    repeated = len(at_max)
    saturation = {
        "repeat_count": repeated,
        "fraction_of_points": repeated / float(n),
        "thresholds": {"repeat_min": cfg["anomaly"]["saturation_repeat_min"],
                       "repeat_frac": cfg["anomaly"]["saturation_repeat_frac"],
                       "tolerance_rel": tol},
        "is_saturated": bool(repeated >= cfg["anomaly"]["saturation_repeat_min"]
                             and repeated / float(n) >= cfg["anomaly"]["saturation_repeat_frac"]),
        "plateau_at_max": bool(repeated >= 3),
    }

    peak = None
    if y_max > y_min:
        ip = ys.index(y_max)
        after = ys[ip:]
        drop = (y_max - min(after)) / amplitude if len(after) > 1 else 0.0
        peak = {"x": xs[ip], "y": y_max, "index": ip,
                "post_peak_drop_fraction_of_amplitude": drop}

    # linearity verdict
    r2 = full_fit["r2"] if full_fit else None
    r2_min = tcfg["r2_linear_min"]
    clipping_confirmed = (declared_max is not None and y_max is not None
                          and abs(y_max - float(declared_max))
                          <= cfg["anomaly"]["saturation_tolerance_rel"] * max(1.0, abs(float(declared_max))))
    saturation["declared_max"] = declared_max
    saturation["clipping_confirmed"] = bool(clipping_confirmed)
    if saturation["is_saturated"]:
        shape = "ceiling_limited" if clipping_confirmed else "plateau_at_maximum"
    elif r2 is not None and r2 >= r2_min and mono >= tcfg["monotone_fraction_min"]:
        shape = "monotone_linear" if plateau["is_plateau"] is False else "monotone_then_plateau"
    elif plateau and plateau["is_plateau"]:
        shape = "rising_then_plateau" if direction != "falling" else "falling_then_plateau"
    elif peak and peak["post_peak_drop_fraction_of_amplitude"] > 0.05:
        shape = "peak_then_decline"
    elif mono < tcfg["monotone_fraction_min"]:
        shape = "non_monotone_or_oscillating"
    else:
        shape = "monotone_%s" % direction

    return {
        "response": response,
        "unit": unit,
        "group_keys": series["keys"],
        "n_points": n,
        "x_range": [xs[0], xs[-1]],
        "x_reversals": x_rev,
        "response_direction_changes": rev,
        "monotone_fraction": mono,
        "direction": direction,
        "baseline": baseline,
        "baseline_window_n": n_head,
        "endpoint": endpoint,
        "endpoint_window_n": n_tail,
        "delta": delta,
        "relative_change": rel,
        "amplitude": amplitude,
        "min": y_min,
        "max": y_max,
        "slope": full_fit["slope"] if full_fit else None,
        "slope_se": full_fit["slope_se"] if full_fit else None,
        "r2": r2,
        "head_slope": head_fit["slope"] if head_fit else None,
        "tail_slope": tail_slope,
        "knee": knee,
        "plateau": plateau,
        "saturation": saturation,
        "peak": peak,
        "shape": shape,
        "smoothing_window": window,
        "fit_method": "OLS on %d-point centered moving average; R^2 against the smoothed series" % window,
        "rows": rows,
        "table": series["table"],
    }


# --------------------------------------------------------------------------- #
# metric tables
# --------------------------------------------------------------------------- #

def level_order(levels):
    """Order levels numerically when every level parses as a number, else as given."""
    nums = []
    for lv in levels:
        v, ok = parse_number(lv)
        if not ok:
            return list(levels)
        nums.append(v)
    return [lv for _v, lv in sorted(zip(nums, levels), key=lambda p: p[0])]


def metric_trends(tbl, roles, cfg):
    """Per-response ordered level series with replicate dispersion."""
    out = []
    group_idx = roles["groups"]
    if not group_idx:
        return out
    # the level dimension is the categorical column with the most levels
    import shapes as _shapes
    condition_keys, identity_keys = _shapes.key_roles(tbl, roles)

    def _is_rep(i):
        return bool(re.search(r"replic|repeat|rep\d*$|trial", str(tbl.columns[i]).lower()))

    # a replicate counter is never the level dimension when a real condition or a
    # specimen identity is available, and it is never part of a cell key: it *is*
    # the replication
    cond_pref = [i for i in condition_keys if not _is_rep(i)]
    pool = cond_pref or (identity_keys or group_idx)
    level_idx = max(pool, key=lambda i: len(tbl.distinct(i)))
    levels = level_order(tbl.distinct(level_idx))
    if len(levels) < 2:
        return out
    other_keys = [i for i in group_idx if i != level_idx and not _is_rep(i)]
    level_name = tbl.columns[level_idx].strip()
    base_level = split_unit(level_name)[0]
    level_kind = ("condition" if (level_idx in cond_pref)
                  else "identity")
    parsed = [parse_number(lv)[1] for lv in levels]
    ordered = all(parsed)
    for y in roles["responses"]:
        rows_by_level = {lv: [] for lv in levels}
        for r in range(tbl.n_rows):
            lv = str(tbl.raw(level_idx)[r]).strip()
            val = parse_number(tbl.raw(y)[r])[0]
            if lv in rows_by_level and val is not None:
                rows_by_level[lv].append((r, val))
        series_vals = []
        for lv in levels:
            vals = [v for _r, v in rows_by_level[lv]]
            series_vals.append({
                "level": lv,
                "n": len(vals),
                "mean": M.mean(vals),
                "sd": M.sd(vals),
                "values": vals,
                "rows": [r for r, _v in rows_by_level[lv]],
            })
        # replication is counted per measured cell (level x other grouping keys),
        # never per row: two estimators on one split are not two replicates
        cell_counts = {}
        for r in range(tbl.n_rows):
            lv = str(tbl.raw(level_idx)[r]).strip()
            if lv not in rows_by_level:
                continue
            cell = (lv,) + tuple(str(tbl.raw(i)[r]).strip() for i in other_keys)
            cell_counts[cell] = cell_counts.get(cell, 0) + 1
        min_cell_n = min(cell_counts.values()) if cell_counts else 0
        present = [s for s in series_vals if s["mean"] is not None]
        if len(present) < 2:
            continue
        xs = list(range(len(present)))
        ys = [s["mean"] for s in present]
        fit = M.ols(xs, ys)
        base_name, unit = split_unit(tbl.columns[y])
        best = max(present, key=lambda s: s["mean"])
        worst = min(present, key=lambda s: s["mean"])
        within_sd = M.mean([s["sd"] for s in present if s["sd"] is not None])
        spread = best["mean"] - worst["mean"]
        out.append({
            "response": tbl.columns[y].strip(),
            "base_name": base_name,
            "unit": unit,
            "level_dimension": level_name,
            "levels": [s["level"] for s in present],
            "points": present,
            "n_levels": len(present),
            "level_slope": fit["slope"] if fit else None,
            "level_r2": fit["r2"] if fit else None,
            "best": {"level": best["level"], "mean": best["mean"]},
            "worst": {"level": worst["level"], "mean": worst["mean"]},
            "spread": spread,
            "mean_within_level_sd": within_sd,
            "spread_over_within_sd": (spread / within_sd) if (within_sd not in (None, 0)) else None,
            "other_group_keys": [tbl.columns[i].strip() for i in other_keys],
            "min_replicates": min(s["n"] for s in present),
            "min_cell_n": min_cell_n,
            "level_dimension_kind": level_kind,
            "levels_ordered": ordered,
            "cells_comparable": bool(cond_pref),
            "n_cells": len(cell_counts),
            "cell_composition": "%s x {%s}" % (level_name, ", ".join(
                tbl.columns[i].strip() for i in other_keys) or "none"),
            "rows": sorted({r for s in present for r in s["rows"]}),
            "table": tbl,
        })
    return out


def group_cells(tbl, roles, cfg, max_cells=400):
    """Every combination of the table's grouping keys -> one measured cell.

    This is what lets an anomaly point at the *cell* a reading belongs to (split 5
    x random forest) instead of only at the column, and it is the dimension the
    task asks to bind anomalies to (sample/batch/channel/well/time point).
    """
    gidx = roles["groups"]
    if not gidx or not roles["responses"]:
        return []
    buckets, order = {}, []
    for r in range(tbl.n_rows):
        key = tuple(str(tbl.raw(i)[r]).strip() for i in gidx)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(r)
    if len(order) > max_cells:
        order = order[:max_cells]
    out = []
    for key in order:
        rows = buckets[key]
        group_keys = {tbl.columns[i].strip(): key[j] for j, i in enumerate(gidx) if key[j] != ""}
        for y in roles["responses"]:
            idx = tbl.col_index(y)
            vals = [(r, parse_number(tbl.raw(y)[r])[0]) for r in rows]
            vals = [(r, v) for r, v in vals if v is not None]
            if not vals:
                continue
            base, unit = split_unit(tbl.columns[y])
            out.append({
                "response": tbl.columns[y].strip(),
                "base_name": base,
                "unit": unit or roles.get("units", {}).get(tbl.columns[y].strip()),
                "group_keys": group_keys,
                "cell_label": " / ".join("%s=%s" % kv for kv in sorted(group_keys.items())),
                "rows": [r for r, _v in vals],
                "n": len(vals),
                "mean": M.mean([v for _r, v in vals]),
                "sd": M.sd([v for _r, v in vals]),
                "values": [v for _r, v in vals],
                "decimals": tbl.columns_decimals.get(idx),
                "table": tbl,
            })
    return out
