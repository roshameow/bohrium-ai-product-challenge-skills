#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Battery charge/discharge and cycling performance plotter.

Usage:
    python -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>

Outputs:
    <output_dir>/figure.svg
    <output_dir>/result.json
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import sys
import warnings
from collections import OrderedDict

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------

def _to_float(value):
    """Parse a numeric cell; return nan for blank / non-numeric cells."""
    if value is None:
        return float("nan")
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            return float(value)
        except Exception:
            return float("nan")
    s = str(value).strip()
    if not s:
        return float("nan")
    s = s.replace("\u00a0", " ").replace("−", "-")
    # Common thousands separators (not decimal commas).
    if "," in s and "." in s:
        s = s.replace(",", "")
    try:
        return float(s)
    except Exception:
        return float("nan")


def _norm_header(h):
    return str(h or "").strip().lstrip("\ufeff").lower()


def _compact(h):
    return re.sub(r"[\s_\-\(\)\[\]/\\.]+", "", _norm_header(h))


def _header_unit_capacity(header):
    """Detect capacity unit from column header.

    Returns one of 'mAh', 'Ah', 'mAh/g'.
    """
    h = _norm_header(header)
    if re.search(r"mah\s*/\s*g|mah\s*[·.]?\s*g\s*(?:-1|\^-1|⁻¹)|mah\s*g\s*[-^]?\s*1", h):
        return "mAh/g"
    if re.search(r"mah|ma\.?h|ma\s+h", h):
        return "mAh"
    if re.search(r"(?<!m)a[·. ]?h", h):
        return "Ah"
    return "mAh"


def _header_unit_voltage(header):
    h = _norm_header(header)
    if re.search(r"mv|毫伏", h):
        return "mV"
    return "V"


def _header_unit_current(header):
    h = _norm_header(header)
    if re.search(r"ma|毫安", h):
        return "mA"
    return "A"


def _mass_to_g(mass, unit):
    u = str(unit or "").strip().lower()
    m = float(mass)
    if not math.isfinite(m) or m <= 0:
        raise ValueError("active_mass must be a positive finite number")
    if u in ("g", "gram", "grams", "克"):
        return m
    if u in ("mg", "milligram", "milligrams", "毫克"):
        return m / 1000.0
    # Tolerant matching for e.g. "mg (active material)".
    if "mg" in u:
        return m / 1000.0
    if "g" in u:
        return m
    raise ValueError("unsupported active_mass_unit: %r" % (unit,))


# ---------------------------------------------------------------------------
# Header / schema detection
# ---------------------------------------------------------------------------

def detect_columns(headers, warnings_list):
    """Identify cycle, step, voltage, current and capacity columns."""
    norm = [(_norm_header(h), h) for h in headers]
    used = set()

    # --- cycle column ---
    cycle_candidates = [
        "cycleid", "cycleindex", "cyclenumber", "cycleno", "cycle",
        "循环号", "循环编号", "圈号", "周次",
    ]
    cycle_col = None
    # prioritize exact semantic matches, then substring matches
    for target in cycle_candidates:
        for nh, orig in norm:
            if orig in used:
                continue
            if _compact(nh) == _compact(target) or _compact(target) in _compact(nh):
                if any(k in _compact(nh) for k in ("capacity", "容量", "voltage", "电压")):
                    continue
                cycle_col = orig
                used.add(orig)
                break
        if cycle_col is not None:
            break

    # --- step column ---
    step_col = None
    step_keys = ["steptype", "stepname", "工步状态", "工步类型", "状态", "mode", "阶段", "step", "工步"]
    for key in step_keys:
        for nh, orig in norm:
            if orig in used or orig == cycle_col:
                continue
            if _compact(nh) in ("stepid", "stepindex", "stepno", "工步号", "工步编号"):
                continue
            if key in _compact(nh) or key in nh:
                if any(k in _compact(nh) for k in ("capacity", "容量", "voltage", "电压", "current", "电流")):
                    continue
                step_col = orig
                used.add(orig)
                break
        if step_col is not None:
            break

    # --- voltage column ---
    voltage_col = None
    for nh, orig in norm:
        if orig in used or orig == cycle_col:
            continue
        c = _compact(nh)
        if any(k in c for k in ("capacity", "容量")):
            continue
        if any(k in nh for k in ("voltage", "volt", "电压", "potential", "电位")) or re.fullmatch(r"(?:ewe|e|u|v|ecell)m?v", c):
            voltage_col = orig
            used.add(orig)
            break

    # --- current column ---
    current_col = None
    for nh, orig in norm:
        if orig in used or orig == cycle_col:
            continue
        c = _compact(nh)
        if any(k in c for k in ("capacity", "容量")):
            continue
        if any(k in nh for k in ("current", "电流")) or c.startswith("curr") or re.fullmatch(r"im?a", c):
            current_col = orig
            used.add(orig)
            break

    # --- capacity columns ---
    charge_cap_col = None
    discharge_cap_col = None
    generic_cap_col = None
    for nh, orig in norm:
        if orig in used or orig in (cycle_col, step_col, voltage_col, current_col):
            continue
        is_cap = ("capacity" in nh) or ("容量" in nh) or ("cap" in nh) or bool(re.fullmatch(r"q(?:discharge|charge|chg|dchg|dischg)?m?ah",_compact(nh)))
        is_specific = ("比容量" in nh)
        if not (is_cap or is_specific):
            continue
        is_dchg = any(k in nh for k in ("discharge", "dchg", "dischg", "放电"))
        is_chg = (not is_dchg) and (any(k in nh for k in ("charge", "chg", "充电")))
        if is_dchg:
            if discharge_cap_col is None:
                discharge_cap_col = orig
                used.add(orig)
        elif is_chg:
            if charge_cap_col is None:
                charge_cap_col = orig
                used.add(orig)
        else:
            if generic_cap_col is None:
                generic_cap_col = orig
                used.add(orig)

    if cycle_col is None:
        warnings_list.append("未找到循环号列，无法按圈组织数据")
    if voltage_col is None:
        warnings_list.append("未找到电压列")
    if charge_cap_col is None and discharge_cap_col is None and generic_cap_col is None:
        warnings_list.append("未找到容量列")

    return {
        "cycle": cycle_col,
        "step": step_col,
        "voltage": voltage_col,
        "current": current_col,
        "charge_cap": charge_cap_col,
        "discharge_cap": discharge_cap_col,
        "generic_cap": generic_cap_col,
    }


# ---------------------------------------------------------------------------
# Step / half-cycle classification
# ---------------------------------------------------------------------------

def classify_step(step_value, current_value):
    """Return 'charge', 'discharge' or 'rest'."""
    if step_value is not None:
        s = str(step_value).strip().lower()
        if s and s != "nan":
            sc = re.sub(r"[\s_\-]+", "", s)
            rest_keys = ("rest", "静置", "搁置", "休息", "等待", "闲置", "pause", "ocv")
            if any(k in s or k in sc for k in rest_keys):
                return "rest"
            dchg_keys = ("dchg", "dischg", "discharge", "放电")
            if any(k in s or k in sc for k in dchg_keys):
                return "discharge"
            chg_keys = ("chg", "charge", "充电")
            if any(k in s or k in sc for k in chg_keys):
                return "charge"
    # Fallback: current sign convention (discharge negative, rest 0).
    cur = current_value
    if cur is not None and math.isfinite(cur):
        if cur > 1e-12:
            return "charge"
        if cur < -1e-12:
            return "discharge"
        return "rest"
    return "rest"


# ---------------------------------------------------------------------------
# Curve construction
# ---------------------------------------------------------------------------

def build_half_curve(raw_cap, volt):
    """Build one continuous specific-capacity curve from a half-cycle.

    raw_cap: capacity values in consistent units (mAh or already mAh/g).
    Handles both cumulative-per-step (single column resetting each step) and
    cumulative-per-cycle (dual column) records. Rest segments are not present
    here (filtered earlier). Returns (x, y, capacity) or None.
    """
    pts = []
    for c, v in zip(raw_cap, volt):
        if c is None or v is None:
            continue
        if not (math.isfinite(c) and math.isfinite(v)):
            continue
        pts.append((float(c), float(v)))
    if len(pts) == 0:
        return None
    raws = [p[0] for p in pts]
    volts = [p[1] for p in pts]

    cum = []
    offset = 0.0
    prev_raw = None
    prev_cum = None
    for raw in raws:
        if prev_raw is None:
            val = raw
        else:
            # A reset to (near) zero between CC and CV steps in a single
            # capacity column: detect a large backward drop and continue from
            # the previous cumulative endpoint instead of fabricating data.
            reset = False
            if prev_raw > 1e-9:
                if raw < 0.5 * prev_raw - 1e-9:
                    reset = True
                elif raw < prev_raw and raw < 0.2 * max(prev_cum if prev_cum is not None else prev_raw, 1e-9):
                    reset = True
            if reset:
                offset = prev_cum if prev_cum is not None else 0.0
                val = offset + raw
            else:
                val = offset + raw
        cum.append(val)
        prev_raw = raw
        prev_cum = val

    x = np.asarray(cum, dtype=float)
    y = np.asarray(volts, dtype=float)
    # Curves must start at 0 specific capacity (handles small initial offsets
    # without inventing measurement points).
    x = x - x[0]
    # Avoid tiny negative values caused by floating-point noise only.
    if np.nanmin(x) < 0 and np.nanmax(x) > 0 and np.nanmin(x) > -1e-9:
        x = np.where(x < 0, 0.0, x)
    cap = float(np.nanmax(x)) if x.size else float("nan")
    return x, y, cap


def extract_cycles(rows, cols, warnings_list):
    """Return per-cycle dict with charge/discharge curves and capacities.

    Result: {cycle_int: {'charge': (x,y,cap)|None, 'discharge': (...)|None}}
    """
    cycle_col = cols["cycle"]
    step_col = cols["step"]
    voltage_col = cols["voltage"]
    current_col = cols["current"]
    charge_cap_col = cols["charge_cap"]
    discharge_cap_col = cols["discharge_cap"]
    generic_cap_col = cols["generic_cap"]

    if cycle_col is None or voltage_col is None:
        return {}

    single_cap_col = generic_cap_col

    def cap_col_for(half):
        if half == "charge" and charge_cap_col is not None:
            return charge_cap_col
        if half == "discharge" and discharge_cap_col is not None:
            return discharge_cap_col
        return single_cap_col

    cap_unit_cache = {}
    for c in {charge_cap_col, discharge_cap_col, single_cap_col}:
        if c is not None:
            cap_unit_cache[c] = _header_unit_capacity(c)
    volt_unit = _header_unit_voltage(voltage_col)

    # Organize rows by cycle while preserving file order.
    cycle_rows = OrderedDict()
    for row in rows:
        cyc_val = _to_float(row.get(cycle_col))
        if not math.isfinite(cyc_val):
            continue
        cyc = int(round(cyc_val))
        if abs(cyc_val - cyc) > 1e-6:
            continue
        cycle_rows.setdefault(cyc, []).append(row)

    out = OrderedDict()
    for cyc in sorted(cycle_rows.keys()):
        grouped = {"charge": [], "discharge": []}
        for row in cycle_rows[cyc]:
            cur = _to_float(row.get(current_col)) if current_col is not None else float("nan")
            step_val = row.get(step_col) if step_col is not None else None
            half = classify_step(step_val, cur)
            if half not in ("charge", "discharge"):
                continue
            v_raw = _to_float(row.get(voltage_col))
            if not math.isfinite(v_raw):
                # still record row? missing voltage -> cannot plot; skip
                continue
            v = v_raw / 1000.0 if volt_unit == "mV" else v_raw
            ccol = cap_col_for(half)
            if ccol is None:
                continue
            c_raw = _to_float(row.get(ccol))
            if not math.isfinite(c_raw):
                continue
            grouped[half].append((c_raw, v, ccol))
        res = {"charge": None, "discharge": None}
        for half in ("charge", "discharge"):
            entries = grouped[half]
            if not entries:
                continue
            # Group application for dual columns: all entries of a half use
            # that half's own capacity column. For single column, all use the
            # single column. build_half_curve stitches step resets.
            cols_used = {e[2] for e in entries}
            if len(cols_used) > 1:
                # Mixed columns (e.g. partial dual schema): keep rows from the
                # preferred half column if available.
                pref = charge_cap_col if half == "charge" else discharge_cap_col
                if pref is not None:
                    entries = [e for e in entries if e[2] == pref]
            raw_cap = [e[0] for e in entries]
            volts = [e[1] for e in entries]
            ccol = entries[0][2]
            unit = cap_unit_cache.get(ccol, "mAh")
            # Convert raw capacity column values to mAh (or already mAh/g).
            # Mass conversion happens later so build_half_curve works in mAh.
            if unit == "Ah":
                raw_cap = [x * 1000.0 for x in raw_cap]
            # 'mAh' and 'mAh/g' both pass through here; mAh/g is flagged and
            # converted by the caller via columns metadata.
            curve = build_half_curve(raw_cap, volts)
            if curve is not None:
                res[half] = {
                    "x": curve[0],
                    "y": curve[1],
                    "cap_raw": curve[2],
                    "cap_unit": unit,
                    "cap_col": ccol,
                }
        out[cyc] = res
    return out


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def compute_metrics(cycles_data, req, mass_g, warnings_list):
    """Compute specific capacities, retention (%) and CE (%) points."""
    retention_of = req.get("retention_of", "discharge")
    if retention_of not in ("charge", "discharge"):
        warnings_list.append("retention_of 非标准取值 %r，按 discharge 处理" % (retention_of,))
        retention_of = "discharge"
    ce_def = req.get("coulombic_efficiency", "discharge/charge")
    if ce_def not in ("discharge/charge", "charge/discharge"):
        warnings_list.append("coulombic_efficiency 非标准取值 %r，按 discharge/charge 处理" % (ce_def,))
        ce_def = "discharge/charge"
    base_cycle = req.get("retention_base_cycle", 1)
    try:
        base_cycle = int(round(float(base_cycle)))
    except Exception:
        warnings_list.append("retention_base_cycle 无效，按 1 处理")
        base_cycle = 1

    # Capacity store in mAh/g.
    cycle_summary = OrderedDict()
    for cyc in sorted(cycles_data.keys()):
        entry = {}
        for half in ("charge", "discharge"):
            curve = cycles_data[cyc][half]
            if curve is None:
                entry[half] = None
                continue
            unit = curve["cap_unit"]
            if unit == "mAh/g":
                sp = curve["cap_raw"]
                if not math.isfinite(sp) or sp < 0:
                    sp = None
            else:
                # cap_raw is mAh (Ah already scaled to mAh)
                sp = curve["cap_raw"] / mass_g if mass_g > 0 else float("nan")
                if not math.isfinite(sp) or sp < 0:
                    sp = None
            entry[half + "_cap"] = sp
            entry[half + "_present"] = True
            # specific-curve x values for plotting
            if unit == "mAh/g":
                curve["x_sp"] = curve["x"]
            else:
                curve["x_sp"] = curve["x"] / mass_g if mass_g > 0 else curve["x"] * float("nan")
            entry[half + "_curve"] = curve
        # Ensure keys exist
        for half in ("charge", "discharge"):
            entry.setdefault(half + "_cap", None)
            entry.setdefault(half + "_present", False)
            entry.setdefault(half + "_curve", None)
        cycle_summary[cyc] = entry

    # Retention points over all cycles with required half.
    base_cap = None
    if base_cycle in cycle_summary:
        base_cap = cycle_summary[base_cycle].get(retention_of + "_cap")
    if base_cap is None or not math.isfinite(base_cap) or base_cap <= 0:
        warnings_list.append("基准圈 %s 缺少有效 %s 容量，无法计算保持率" % (base_cycle, retention_of))
        base_cap = None

    retention = OrderedDict()
    ce = OrderedDict()
    for cyc in sorted(cycle_summary.keys()):
        s = cycle_summary[cyc]
        if base_cap is not None:
            cap = s.get(retention_of + "_cap")
            if cap is not None and math.isfinite(cap):
                retention[cyc] = float(cap / base_cap * 100.0)
        c_chg = s.get("charge_cap")
        c_dchg = s.get("discharge_cap")
        if c_chg is not None and c_dchg is not None and math.isfinite(c_chg) and math.isfinite(c_dchg):
            if ce_def == "discharge/charge":
                denom, num = c_chg, c_dchg
            else:
                denom, num = c_dchg, c_chg
            if denom is not None and math.isfinite(denom) and denom > 0 and num is not None and math.isfinite(num):
                ce[cyc] = float(num / denom * 100.0)

    return cycle_summary, retention, ce


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def _cycle_color(idx):
    palette = [
        "#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd",
        "#8c564b", "#e377c2", "#17becf", "#bcbd22", "#7f7f7f",
        "#393b79", "#637939", "#8c6d31", "#843c39", "#7b4173",
        "#3182bd", "#e6550d", "#31a354", "#756bb1", "#636363",
    ]
    return palette[idx % len(palette)]


def make_figure(cycles_data, cycle_summary, retention, ce, req,
                requested_cycles, out_svg, warnings_list):
    width_cm = req.get("width_cm", 8.3)
    try:
        width_cm = float(width_cm)
    except Exception:
        width_cm = 8.3
    if width_cm <= 0:
        width_cm = 8.3
    if width_cm <= 10.0:
        height_cm = 11.5
    else:
        height_cm = 7.2

    plt.rcParams.update({
        "svg.fonttype": "none",
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial Unicode MS", "Arial", "Noto Sans CJK SC", "WenQuanYi Zen Hei", "PingFang SC", "Liberation Sans", "DejaVu Sans"],
        "font.size": 6.0,
        "axes.labelsize": 6.0,
        "axes.titlesize": 6.0,
        "xtick.labelsize": 5.5,
        "ytick.labelsize": 5.5,
        "legend.fontsize": 5.5,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.5,
        "ytick.major.width": 0.5,
        "xtick.minor.width": 0.4,
        "ytick.minor.width": 0.4,
        "xtick.major.size": 2.5,
        "ytick.major.size": 2.5,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "savefig.dpi": 300,
        "figure.dpi": 150,
        "axes.unicode_minus": False,
    })

    fig = plt.figure(figsize=(width_cm / 2.54, height_cm / 2.54))
    narrow = width_cm <= 10.0
    gs = fig.add_gridspec(2, 1) if narrow else fig.add_gridspec(1, 2)

    # Legend rows for cycle labels (kept outside data axes to avoid overlap)
    present_requested = [n for n in requested_cycles
                         if n in cycles_data and (cycles_data[n]["charge"] is not None or cycles_data[n]["discharge"] is not None)]
    n_leg = len(present_requested)
    if width_cm <= 10.0:
        ncol = min(max(n_leg, 1), 3)
    else:
        ncol = min(max(n_leg, 1), 6)
    rows = int(math.ceil(n_leg / float(ncol))) if n_leg > 0 else 0
    height_in = height_cm / 2.54
    legend_h_in = rows * 0.135 + 0.06
    bottom_frac = min(0.36, max(0.17, (0.34 + legend_h_in) / height_in))
    top_frac = 0.91
    if width_cm <= 10.0:
        left_frac, right_frac, wspace = 0.145, 0.965, 0.46
    else:
        left_frac, right_frac, wspace = 0.085, 0.985, 0.30
    fig.subplots_adjust(left=left_frac, right=right_frac, top=top_frac,
                        bottom=bottom_frac, wspace=wspace, hspace=0.56)

    ax_a = fig.add_subplot(gs[0, 0])
    ax_b = fig.add_subplot(gs[1, 0] if narrow else gs[0, 1])

    # --- Panel A: voltage vs specific capacity ---
    all_x = []
    all_y = []
    legend_handles = []
    legend_labels = []
    legend_colors = []

    for idx, cyc in enumerate(present_requested):
        color = _cycle_color(idx)
        entry = cycles_data[cyc]
        chg = entry["charge"]
        dchg = entry["discharge"]
        if chg is not None:
            x = np.asarray(chg.get("x_sp", chg["x"]), dtype=float)
            y = np.asarray(chg["y"], dtype=float)
            mask = np.isfinite(x) & np.isfinite(y)
            x, y = x[mask], y[mask]
            if x.size:
                # one Line2D per charge half-cycle (CC+CV already stitched)
                line, = ax_a.plot(x, y, color=color, linestyle="-", linewidth=0.85,
                                  solid_capstyle="round")
                line.set_gid("chg-%d" % cyc)
                all_x.append(x)
                all_y.append(y)
        if dchg is not None:
            x = np.asarray(dchg.get("x_sp", dchg["x"]), dtype=float)
            y = np.asarray(dchg["y"], dtype=float)
            mask = np.isfinite(x) & np.isfinite(y)
            x, y = x[mask], y[mask]
            if x.size:
                line, = ax_a.plot(x, y, color=color, linestyle=(0, (3.0, 2.0)),
                                  linewidth=0.85, dash_capstyle="butt")
                line.set_gid("dchg-%d" % cyc)
                all_x.append(x)
                all_y.append(y)
        # legend proxy per cycle (color-coded)
        handle = Line2D([0], [0], color=color, linewidth=1.0, linestyle="-")
        legend_handles.append(handle)
        legend_labels.append("Cycle %d" % cyc)
        legend_colors.append(color)

    if all_x:
        xcat = np.concatenate(all_x)
        ycat = np.concatenate(all_y)
        xmin, xmax = float(np.nanmin(xcat)), float(np.nanmax(xcat))
        ymin, ymax = float(np.nanmin(ycat)), float(np.nanmax(ycat))
        if not math.isfinite(xmax) or xmax <= xmin:
            xmax = xmin + 1.0
        padx = max(0.02 * (xmax - xmin), 1e-6)
        left_x = 0.0 if xmin >= -1e-9 else xmin - padx
        ax_a.set_xlim(left_x, max(0.0, xmax) + padx)
        if not math.isfinite(ymin) or not math.isfinite(ymax):
            ymin, ymax = 0.0, 5.0
        if ymax <= ymin:
            ymax = ymin + 0.1
        pady = max(0.05 * (ymax - ymin), 0.02)
        ax_a.set_ylim(ymin - pady, ymax + pady)
    else:
        ax_a.set_xlim(0.0, 1.0)
        ax_a.set_ylim(0.0, 5.0)

    ax_a.set_xlabel("Specific capacity (mAh g⁻¹)")
    ax_a.set_ylabel("Voltage (V)")
    ax_a.set_title("Charge (solid) / Discharge (dashed)", pad=2.5)
    ax_a.grid(True, color="#d9d9d9", linewidth=0.35, alpha=0.7)
    ax_a.set_axisbelow(True)

    # --- Panel B: retention and coulombic efficiency ---
    ret_cycles = sorted(retention.keys())
    ret_vals = [retention[c] for c in ret_cycles]
    ce_cycles = sorted(ce.keys())
    ce_vals = [ce[c] for c in ce_cycles]

    ret_line = ax_b.plot(ret_cycles, ret_vals, color="#1f77b4", marker="o",
                         markersize=2.4, markeredgewidth=0.45, linewidth=0.75,
                         linestyle="-", label="Capacity retention")[0]
    ret_line.set_gid("retention")
    ce_line = ax_b.plot(ce_cycles, ce_vals, color="#d62728", marker="s",
                        markersize=2.2, markeredgewidth=0.45, linewidth=0.75,
                        linestyle=(0, (2.5, 1.8)), label="Coulombic efficiency")[0]
    ce_line.set_gid("ce")

    all_metric_x = list(ret_cycles) + list(ce_cycles)
    all_metric_y = list(ret_vals) + list(ce_vals)
    if all_metric_x:
        xlo, xhi = float(min(all_metric_x)), float(max(all_metric_x))
        if xhi <= xlo:
            xlo, xhi = xlo - 0.5, xhi + 0.5
        else:
            xpad = max(0.5, 0.04 * (xhi - xlo))
            xlo, xhi = xlo - xpad, xhi + xpad
        ax_b.set_xlim(xlo, xhi)
    else:
        data_cycles = sorted(cycles_data.keys())
        if data_cycles:
            xlo, xhi = float(min(data_cycles)), float(max(data_cycles))
            if xhi <= xlo:
                xlo, xhi = xlo - 0.5, xhi + 0.5
            else:
                xpad = max(0.5, 0.04 * (xhi - xlo))
                xlo, xhi = xlo - xpad, xhi + xpad
            ax_b.set_xlim(xlo, xhi)
        else:
            ax_b.set_xlim(0.5, 1.5)

    finite_y = [v for v in all_metric_y if math.isfinite(v)]
    if finite_y:
        ymin = min(finite_y)
        ymax = max(finite_y)
        low = ymin - max(3.0, 0.08 * (ymax-ymin))
        high = ymax + max(3.0, 0.08 * (ymax-ymin))
        if high <= low:
            high = low + 10.0
        ax_b.set_ylim(low, high)
    else:
        ax_b.set_ylim(0.0, 105.0)

    ax_b.set_xlabel("Cycle number")
    ax_b.set_ylabel("Retention / efficiency (%)")
    ax_b.grid(True, color="#d9d9d9", linewidth=0.35, alpha=0.7)
    ax_b.set_axisbelow(True)
    leg_b = ax_b.legend(loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=2, fontsize=5.5, frameon=False,
                        handlelength=1.6, borderaxespad=0.3)
    for t in leg_b.get_texts():
        t.set_fontsize(5.5)

    # --- Cycle labels in bottom figure legend, with required gids ---
    if legend_handles:
        fig_leg = fig.legend(
            legend_handles, legend_labels,
            loc="lower center", bbox_to_anchor=(0.5, 0.012),
            ncol=ncol, frameon=False, fontsize=5.5,
            handlelength=1.4, handletextpad=0.4,
            columnspacing=0.8, borderaxespad=0.0,
        )
        texts = fig_leg.get_texts()
        for txt, cyc, color in zip(texts, present_requested, legend_colors):
            txt.set_fontsize(5.5)
            txt.set_color(color)
            txt.set_gid("cyclabel-%d" % cyc)

    os.makedirs(os.path.dirname(os.path.abspath(out_svg)), exist_ok=True)
    fig.savefig(out_svg, format="svg", bbox_inches=None, metadata={"Date": None})
    plt.close(fig)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _sanitize_json(obj):
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("Usage: python -X utf8 plot_cycles.py <data.csv> <request.json> <output_dir>\n")
        return 2
    csv_path, req_path, out_dir = argv[1], argv[2], argv[3]
    warnings_list = []

    with open(req_path, "r", encoding="utf-8-sig") as f:
        req = json.load(f)

    # Read CSV (preserve all cell strings; tolerate BOM)
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = list(reader.fieldnames or [])
        rows = []
        for row in reader:
            if row is None:
                continue
            # skip completely blank lines
            if all((v is None or str(v).strip() == "") for v in row.values()):
                continue
            rows.append(row)

    if not headers:
        warnings_list.append("CSV 没有表头或为空")

    cols = detect_columns(headers, warnings_list)
    active_mass = req.get("active_mass", float("nan"))
    active_mass_unit = req.get("active_mass_unit", "mg")
    try:
        mass_g = _mass_to_g(active_mass, active_mass_unit)
    except Exception as exc:
        warnings_list.append("活性物质量无效: %s" % (exc,))
        mass_g = float("nan")

    cycles_data = extract_cycles(rows, cols, warnings_list)
    if not any(v for entry in cycles_data.values() for v in entry.values()):
        raise ValueError("No usable half cycles: check cycle, voltage, capacity and step/current columns")
    if mass_g <= 0 or not math.isfinite(mass_g):
        raise ValueError("Invalid active mass; cannot calculate specific capacity")
    cycle_summary, retention, ce = compute_metrics(cycles_data, req, mass_g, warnings_list)

    # Requested cycles
    raw_cycles = req.get("cycles", None)
    if isinstance(raw_cycles, list):
        requested = []
        seen = set()
        for c in raw_cycles:
            try:
                ci = int(round(float(c)))
            except Exception:
                continue
            if ci not in seen:
                seen.add(ci)
                requested.append(ci)
    else:
        requested = sorted(cycles_data.keys())

    present_req = [c for c in requested if c in cycles_data and
                   (cycles_data[c]["charge"] is not None or cycles_data[c]["discharge"] is not None)]
    missing_req = [c for c in requested if c not in present_req]
    if missing_req:
        warnings_list.append("请求圈不存在或无有效数据，已跳过: %s" % (missing_req,))

    os.makedirs(out_dir, exist_ok=True)
    svg_path = os.path.join(out_dir, "figure.svg")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            make_figure(cycles_data, cycle_summary, retention, ce, req,
                        requested, svg_path, warnings_list)
    except Exception as exc:
        # Ensure a figure exists even on unexpected plotting errors is not
        # silently promised; re-raise after recording to avoid fake success.
        raise

    # Build result.json (kept explicit and JSON-safe)
    cycle_report = OrderedDict()
    for cyc in sorted(cycle_summary.keys()):
        s = cycle_summary[cyc]
        rec = OrderedDict()
        rec["charge_present"] = bool(s.get("charge_present", False))
        rec["discharge_present"] = bool(s.get("discharge_present", False))
        rec["charge_capacity_mAh_g"] = s.get("charge_cap")
        rec["discharge_capacity_mAh_g"] = s.get("discharge_cap")
        if cyc in retention:
            rec["retention_percent"] = retention[cyc]
        if cyc in ce:
            rec["coulombic_efficiency_percent"] = ce[cyc]
        cycle_report[str(cyc)] = rec

    result = OrderedDict()
    result["status"] = "ok" if not warnings_list else "partial"
    if "case_id" in req:
        result["case_id"] = req["case_id"]
    result["figure"] = "figure.svg"
    result["active_mass"] = active_mass
    result["active_mass_unit"] = active_mass_unit
    result["width_cm"] = req.get("width_cm", 8.3)
    result["retention_base_cycle"] = req.get("retention_base_cycle", 1)
    result["retention_of"] = req.get("retention_of", "discharge")
    result["coulombic_efficiency"] = req.get("coulombic_efficiency", "discharge/charge")
    result["cycles_requested"] = requested
    result["cycles_plotted"] = present_req
    result["cycles_missing"] = missing_req
    result["specific_capacity_unit"] = "mAh g^-1"
    result["cycles"] = cycle_report
    result["retention_percent"] = OrderedDict((str(k), v) for k, v in retention.items())
    result["coulombic_efficiency_percent"] = OrderedDict((str(k), v) for k, v in ce.items())
    result["warnings"] = warnings_list

    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(_sanitize_json(result), f, ensure_ascii=False, indent=2, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
