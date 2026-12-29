#!/usr/bin/env python3
"""Aggregate biological-sample long tables and draw a publication-style stat plot.

Usage:
    python make_plot.py <raw.csv> <design.json> <output_dir>

Writes figure.svg, figure.png (600 dpi) and caption.txt into <output_dir>.
Only numpy, pandas, scipy and matplotlib are required.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import textwrap

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import (  # noqa: E402
    FuncFormatter,
    LogLocator,
    MaxNLocator,
    NullFormatter,
)
from scipy import stats  # noqa: E402

MISSING_TOKENS = {"", "na", "nan", "n/a", "null", "none", "#n/a", "-"}

# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------


def _strip_name(x):
    return str(x).strip() if x is not None else ""


def load_design(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        design = json.load(fh)
    cols = design.get("columns") or {}
    for key in ("group", "unit", "value"):
        if not cols.get(key):
            raise ValueError(f"design.json: columns.{key} is required")
    groups = [_strip_name(g) for g in design.get("groups", [])]
    # Drop empty names but preserve declared order (duplicates would be ambiguous).
    groups = [g for g in groups if g != ""]
    if not groups:
        raise ValueError("design.json: groups must contain at least one group")
    design["groups"] = groups
    design["columns"] = {k: _strip_name(v) for k, v in cols.items()}
    if design["columns"].get("technical") == "":
        design["columns"]["technical"] = None
    paired = bool(design.get("paired", False))
    error_bar = str(design.get("error_bar", "SEM")).strip().upper()
    if error_bar not in {"SD", "SEM", "CI95"}:
        raise ValueError(f"design.json: unsupported error_bar {error_bar!r}")
    scale = str(design.get("scale", "linear")).strip().lower()
    if scale not in {"linear", "log"}:
        raise ValueError(f"design.json: unsupported scale {scale!r}")
    width_cm = float(design.get("width_cm", 8.3))
    if not np.isfinite(width_cm) or width_cm <= 0:
        raise ValueError("design.json: width_cm must be a positive number")
    design.update(
        {
            "paired": paired,
            "error_bar": error_bar,
            "scale": scale,
            "width_cm": width_cm,
            "y_label": str(design.get("y_label", "Value")),
            "unit_name": str(design.get("unit_name", "samples")).strip() or "samples",
        }
    )
    return design


def load_raw(path, design):
    """Read raw.csv, return a tidy dataframe with _group/_unit/_tech/_value/_stat."""
    df = pd.read_csv(path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    df.columns = [_strip_name(c) for c in df.columns]
    cols = design["columns"]
    group_col, unit_col, value_col = cols["group"], cols["unit"], cols["value"]
    tech_col = cols.get("technical")
    for label, name in (("group", group_col), ("unit", unit_col), ("value", value_col)):
        if name not in df.columns:
            raise ValueError(
                f"raw.csv: column {name!r} (design columns.{label}) not found; "
                f"available={list(df.columns)}"
            )
    if tech_col is not None and tech_col not in df.columns:
        raise ValueError("Declared technical replicate column is missing")

    out = pd.DataFrame()
    out["_group"] = df[group_col].astype(str).str.strip()
    out["_unit"] = df[unit_col].astype(str).str.strip()

    raw_value = df[value_col].astype(str).str.strip()
    raw_value = raw_value.mask(raw_value.str.lower().isin(MISSING_TOKENS), np.nan)
    numeric = pd.to_numeric(raw_value, errors="coerce")
    numeric = numeric.replace([np.inf, -np.inf], np.nan)
    out["_value"] = numeric.astype(float)

    # Rows without a group, unit or valid value carry no usable measurement.
    bad_group = ~out["_group"].isin(design["groups"])  # explicit labels such as NA are not missing values
    bad_unit = out["_unit"].str.lower().isin(MISSING_TOKENS)
    out = out[~bad_group & ~bad_unit].copy()
    out = out[out["_value"].notna()].copy()

    # Keep only requested groups; strip() was already applied to both sides.
    out = out[out["_group"].isin(design["groups"])].copy()

    if design["scale"] == "log":
        # log10 is undefined for non-positive measurements; such wells are missing.
        out = out[out["_value"] > 0].copy()
        out["_stat"] = np.log10(out["_value"].to_numpy(dtype=float))
    else:
        out["_stat"] = out["_value"].to_numpy(dtype=float)

    return out


def aggregate_to_units(tidy, design):
    """Average technical replicates within each (group, biological unit)."""
    if tidy.empty:
        return pd.DataFrame(columns=["_group", "_unit", "_stat", "_value"])
    unit = (
        tidy.groupby(["_group", "_unit"], as_index=False, sort=False)["_stat"]
        .mean()
        .rename(columns={"_stat": "_unit_stat"})
    )
    if design["scale"] == "log":
        unit["_value"] = np.power(10.0, unit["_unit_stat"])
    else:
        unit["_value"] = unit["_unit_stat"]
    return unit


def apply_pairing(unit_df, groups, paired):
    """For paired designs keep only units observed in every requested group."""
    if not paired:
        return unit_df
    if unit_df.empty:
        return unit_df
    sets = []
    for g in groups:
        sets.append(set(unit_df.loc[unit_df["_group"] == g, "_unit"].tolist()))
    common = set.intersection(*sets) if sets else set()
    if not common:
        return unit_df.iloc[0:0].copy()
    return unit_df[unit_df["_unit"].isin(common)].copy()


def summarise(unit_df, design):
    """Compute per-group individuals, centre and error-bar bounds."""
    summary = []
    for gi, g in enumerate(design["groups"]):
        sub = unit_df[unit_df["_group"] == g]
        units = sorted(sub["_unit"].astype(str).tolist())
        sub = sub.set_index(sub["_unit"].astype(str)).reindex(units)
        z = sub["_unit_stat"].to_numpy(dtype=float) if len(sub) else np.array([])
        z = z[np.isfinite(z)]
        n = int(z.size)
        if n == 0:
            summary.append(
                {"group": g, "index": gi, "units": [], "z": z, "n": 0,
                 "center": np.nan, "low": np.nan, "high": np.nan, "error": 0.0}
            )
            continue
        mean_z = float(np.mean(z))
        sd_z = float(np.std(z, ddof=1)) if n > 1 else 0.0
        sem_z = sd_z / math.sqrt(n) if n > 0 else 0.0
        if design["error_bar"] == "SD":
            err_z = sd_z
        elif design["error_bar"] == "SEM":
            err_z = sem_z
        else:  # CI95, t distribution with n-1 degrees of freedom
            if n > 1:
                tcrit = float(stats.t.ppf(0.975, n - 1))
                err_z = tcrit * sem_z
            else:
                err_z = 0.0
        if design["scale"] == "log":
            center = 10.0 ** mean_z
            low = 10.0 ** (mean_z - err_z)
            high = 10.0 ** (mean_z + err_z)
            values = 10.0 ** z
        else:
            center = mean_z
            low = mean_z - err_z
            high = mean_z + err_z
            values = z.copy()
        summary.append(
            {
                "group": g,
                "index": gi,
                "units": units,
                "z": z,
                "values": values,
                "n": n,
                "center": float(center),
                "low": float(low),
                "high": float(high),
                "error": float(err_z),
            }
        )
    return summary


# ---------------------------------------------------------------------------
# Plotting helpers
# ---------------------------------------------------------------------------


def _safe_gid(text):
    """Make an arbitrary unit id safe for use inside an SVG id attribute."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_")
    return cleaned or "unit"


def _jitter_offsets(n):
    """Deterministic, symmetric horizontal offsets that avoid point pile-up."""
    if n <= 1:
        return np.zeros(max(n, 0), dtype=float)
    spread = min(0.28, max(0.13, (n - 1) * 0.033))
    raw = np.linspace(-spread, spread, n)
    # Interleave ends so offsets do not encode data order.
    order = []
    lo, hi = 0, n - 1
    while lo <= hi:
        order.append(lo)
        lo += 1
        if lo <= hi:
            order.append(hi)
            hi -= 1
    offsets = np.empty(n, dtype=float)
    for pos, idx in enumerate(order):
        offsets[idx] = raw[pos]
    return offsets


def _plain_number(v, _pos=None):
    """Plain-text tick labels for log axes (avoids mathtext superscripts)."""
    if v is None or not np.isfinite(v) or v <= 0:
        return ""
    s = f"{v:.6g}"
    # Keep small values compact on a narrow page; use plain scientific
    # notation, never a detached multiplier or an exponent in mathtext.
    if 1e-4 <= v < 1e5 and ("e" in s or "E" in s):
        s = np.format_float_positional(v, trim="-")
    return s


def make_figure(summary, design, svg_path, png_path):
    groups = design["groups"]
    k = len(groups)
    width_cm = design["width_cm"]
    paired = design["paired"]
    log_scale = design["scale"] == "log"

    # Preserve a full-height canvas for vertical labels and the independent
    # sample-size row. Width stays physical; never crop on export.
    height_cm = 7.94

    plt.rcParams.update(
        {
            "svg.fonttype": "none",       # keep text as text in SVG
            "font.family": "Arial",
            "font.sans-serif": ["Arial"],
            "font.size": 7,
            "axes.labelsize": 7,
            "axes.titlesize": 7,
            "xtick.labelsize": 7,
            "ytick.labelsize": 7,
            "axes.linewidth": 0.6,
            "xtick.major.width": 0.6,
            "ytick.major.width": 0.6,
            "xtick.minor.width": 0.4,
            "ytick.minor.width": 0.4,
            "xtick.major.size": 2.5,
            "ytick.major.size": 2.5,
            "xtick.minor.size": 1.4,
            "ytick.minor.size": 1.4,
            "xtick.direction": "out",
            "ytick.direction": "out",
            "axes.unicode_minus": False,
            "svg.hashsalt": "sample-unit-statplot",
        }
    )

    fig, ax = plt.subplots(
        figsize=(width_cm / 2.54, height_cm / 2.54),
        layout="constrained", dpi=180,
    )
    try:
        fig.get_layout_engine().set(w_pad=4 / 72, h_pad=4 / 72, wspace=0, hspace=0)
    except Exception:
        pass

    point_color = "#2b2b2b"
    mean_color = "#111111"
    error_color = "#222222"
    pair_color = "#8c8c8c"

    # Draw paired lines first (behind points), only when paired == True.
    if paired:
        value_lookup = {}
        for item in summary:
            lookup = {}
            if item["n"] > 0:
                lookup = {u: float(v) for u, v in zip(item["units"], item["values"])}
            value_lookup[item["index"]] = lookup
        for gi in range(k - 1):
            left = value_lookup.get(gi, {})
            right = value_lookup.get(gi + 1, {})
            common = sorted(set(left) & set(right))
            paired_offsets = _jitter_offsets(len(common))
            for seq, unit in enumerate(common, 1):
                ax.plot(
                    [float(gi) + paired_offsets[seq - 1], float(gi + 1) + paired_offsets[seq - 1]],
                    [left[unit], right[unit]],
                    color=pair_color,
                    linewidth=0.6,
                    solid_capstyle="round",
                    zorder=1,
                    gid=f"pair-{gi + 1}-{seq}",
                )

    # Points, error bars and mean markers.
    for item in summary:
        gi = item["index"]
        if item["n"] == 0:
            continue
        x_center = float(gi)
        if paired:
            rank = {u: j for j, u in enumerate(sorted(item["units"]))}
            jitter = _jitter_offsets(item["n"])
            offsets = [jitter[rank[u]] for u in item["units"]]
        else:
            offsets = _jitter_offsets(item["n"])

        # Error bar (vertical line) and mean marker (short horizontal line).
        ax.plot(
            [x_center, x_center],
            [item["low"], item["high"]],
            color=error_color,
            linewidth=0.9,
            solid_capstyle="butt",
            zorder=2,
            gid=f"err-{gi + 1}",
        )
        half = 0.20
        ax.plot(
            [x_center - half, x_center + half],
            [item["center"], item["center"]],
            color=mean_color,
            linewidth=1.3,
            solid_capstyle="butt",
            zorder=4,
            gid=f"mean-{gi + 1}",
        )

        # One marker per biological individual.
        for pi, (unit, val, off) in enumerate(
            zip(item["units"], item["values"], offsets)
        ):
            ax.plot(
                [x_center + float(off)],
                [float(val)],
                linestyle="none",
                marker="o",
                markersize=2.9,
                markerfacecolor=point_color,
                markeredgecolor="none",
                markeredgewidth=0.0,
                zorder=3,
                gid=f"pts-{gi + 1}-{pi + 1}",
            )

    # Axis limits: contain every point, mean and error-bar bound with padding.
    lows = []
    highs = []
    for item in summary:
        if item["n"] == 0:
            continue
        lows.extend([item["low"], item["center"]])
        highs.extend([item["high"], item["center"]])
        lows.extend(item["values"].tolist())
        highs.extend(item["values"].tolist())
    if lows and highs:
        lo = float(min(lows))
        hi = float(max(highs))
        if log_scale:
            lo = max(lo, np.finfo(float).tiny)
            llo = math.log10(lo)
            lhi = math.log10(hi)
            span = lhi - llo
            if span <= 0:
                span = max(0.2, abs(lhi) * 0.06)
            pad = max(0.08 * span, 0.045)
            ax.set_yscale("log")
            ax.set_ylim(10.0 ** (llo - pad), 10.0 ** (lhi + pad))
            # With a decade-only locator the final SVG can have zero or one
            # labelled values. Choose 1,2,5 where possible, otherwise choose
            # four well-separated actual values inside the displayed interval.
            from matplotlib.ticker import FixedLocator, NullLocator
            lower, upper = ax.get_ylim()
            ticks = [m * (10.0 ** exp) for exp in range(math.floor(math.log10(lower)), math.ceil(math.log10(upper))+1)
                     for m in (1, 2, 5) if lower <= m * 10.0 ** exp <= upper]
            if len(ticks) < 3 or len(ticks) > 6:
                vals = np.geomspace(lower, upper, 6)[1:-1]
                ticks = [float(f"{v:.5g}") for v in vals]
            ax.yaxis.set_major_locator(FixedLocator(ticks))
            ax.yaxis.set_major_formatter(FuncFormatter(_plain_number))
            ax.yaxis.set_minor_locator(NullLocator())
            ax.yaxis.set_minor_formatter(NullFormatter())
        else:
            span = hi - lo
            if span <= 0:
                pad = max(abs(hi) * 0.1, 1.0)
            else:
                pad = 0.10 * span
            lo2 = lo - pad
            hi2 = hi + pad
            # Keep at least a marker radius below near-zero observations.
            if lo >= pad * 0.5 and lo2 < 0:
                lo2 = 0.0
            ax.set_ylim(lo2, hi2)
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
            fmt = FuncFormatter(lambda v, pos: f"{v:.12g}")
            ax.yaxis.set_major_formatter(fmt)
    else:
        ax.set_ylim(0, 1)
        if log_scale:
            ax.set_yscale("log")

    ax.set_xlim(-0.6, k - 1 + 0.6)

    # Measure at the final axis width (after reserving space for y ticks).
    # Place sample sizes in their own row, not in a rotated multiline label:
    # otherwise the name and n move to opposite sides of the tick.
    from matplotlib.font_manager import FontProperties
    ax.set_xticks(list(range(k)))
    ax.set_xticklabels([])
    ax.tick_params(axis="x", pad=2.0)
    ax.tick_params(axis="y", pad=1.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_ylabel(design["y_label"], fontsize=7, labelpad=3.0, parse_math=False)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    def length(text, size):
        prop = FontProperties(family='Arial', size=size)
        return renderer.get_text_width_height_descent(text, prop, False)[0] * 72 / fig.dpi

    step = ax.bbox.width * 72 / fig.dpi / (k + .2)
    size = 6.2 if step < 22 else 7
    rotation = 0 if all(length(g, size)*1.08+3 < step for g in groups) else 90
    if rotation and max(length(g, size) for g in groups) > 109:
        size = 6.1
    labels = []
    for group in groups:
        if rotation and length(group, size) > 116:
            labels.append('\n'.join(textwrap.wrap(group, max(10, int(len(group)*108/length(group,size))))))
        else:
            labels.append(group)
    ax.set_xticklabels(labels, fontsize=size, rotation=rotation, ha='center', va='top',
                       rotation_mode='default', parse_math=False)
    counts = []
    rotate_counts = any(length(f"n = {item['n']}",size)+2 >= step for item in summary)
    for j, item in enumerate(summary):
        label = f"n = {item['n']}"
        counts.append(ax.text(j, 1.025, label, transform=ax.get_xaxis_transform(),
                              ha='center', va='bottom', fontsize=size, clip_on=False,
                              rotation=90 if rotate_counts else 0))
    fig.canvas.draw()
    # The axis centre moves up for long rotated labels, unlike the canvas
    # centre. Keep the entire literal y-axis title inside the canvas.
    title = ax.yaxis.label
    for fs in (7, 6.5, 6):
        title.set_fontsize(fs)
        if length(design['y_label'],fs) < height_cm * 72 / 2.54 - 16:
            break
    fig.canvas.draw()
    half = length(design['y_label'],fs)*fig.dpi/144 + fig.dpi*6/72
    cy = min(fig.bbox.height - half, max(half, ax.bbox.y0 + .5*ax.bbox.height))
    title.set_y((cy-ax.bbox.y0)/ax.bbox.height)
    fig.canvas.draw()
    # Avoid merging near-equal points on narrow canvases. Never change the
    # ordinate or the corresponding paired-line coordinates.
    for item in summary:
        n = item['n']
        if n < 2:
            continue
        distance = ax.bbox.width * 72 / fig.dpi / (k + .2)
        diameter = min(2.9, max(1.5, 0.86 * distance * .56 / (n - 1)))
        for line in ax.lines:
            if (line.get_gid() or '').startswith(f"pts-{item['index'] + 1}-"):
                line.set_markersize(diameter)
    # Freeze one measured layout so the SVG/PNG backends agree on tick centres.
    fig.set_layout_engine('none')

    # Save without bbox_inches='tight' so the canvas keeps the exact width_cm.
    fig.savefig(svg_path, format="svg")
    fig.savefig(png_path, format="png", dpi=600)
    plt.close(fig)

    return {
        "width_cm": width_cm,
        "height_cm": height_cm,
        "rotation": rotation,
        "tick_labels": labels,
    }


# ---------------------------------------------------------------------------
# Caption
# ---------------------------------------------------------------------------


def build_caption(summary, design):
    groups = design["groups"]
    unit = design["unit_name"]
    err = design["error_bar"]
    log_scale = design["scale"] == "log"
    tech = design["columns"].get("technical")
    paired = design["paired"]

    if log_scale:
        center_name = "geometric mean"
        center_desc = (
            "Data were log10-transformed before technical-replicate averaging "
            "and statistical calculation, and plotted values were back-transformed "
            "to the original units on a logarithmic y-axis."
            if tech
            else "Data were log10-transformed and plotted back-transformed to the "
            "original units on a logarithmic y-axis."
        )
    else:
        center_name = "arithmetic mean"
        center_desc = ""

    # Point / unit description.
    if tech:
        if log_scale:
            point_sentence = (
                f"Each point represents one biological individual ({unit}); for each "
                f"individual, technical replicates were averaged on the log10 scale, "
                f"so each point is the back-transformed mean of its technical replicates."
            )
        else:
            point_sentence = (
                f"Each point represents one biological individual ({unit}); for each "
                f"individual, the plotted value is the mean of its technical replicates."
            )
    else:
        point_sentence = (
            f"Each point represents one biological individual ({unit}); each individual "
            f"contributes one measurement per group."
        )

    # Sample size sentence.
    n_parts = [f"n = {item['n']} ({item['group']})" for item in summary]
    if len(n_parts) == 1:
        n_list = n_parts[0]
    elif len(n_parts) == 2:
        n_list = f"{n_parts[0]} and {n_parts[1]}"
    else:
        n_list = ", ".join(n_parts[:-1]) + f", and {n_parts[-1]}"
    n_sentence = (
        f"Sample sizes were {n_list}; n is the number of {unit} (biological "
        f"individuals, counted once per individual)."
    )

    # Error-bar sentence: exactly one of SD / SEM / 95% CI is named.
    if err == "SD":
        if log_scale:
            error_sentence = (
                f"Error bars show the {center_name} ± SD, calculated on the log10 scale "
                f"and back-transformed to the original units (asymmetric in linear units)."
            )
        else:
            error_sentence = (
                f"Horizontal bars and error bars show the {center_name} ± SD."
            )
    elif err == "SEM":
        if log_scale:
            error_sentence = (
                f"Error bars show the {center_name} ± SEM, calculated on the log10 scale "
                f"and back-transformed to the original units (asymmetric in linear units)."
            )
        else:
            error_sentence = (
                f"Horizontal bars and error bars show the {center_name} ± SEM."
            )
    else:  # CI95
        if log_scale:
            error_sentence = (
                f"Error bars show the 95% CI of the {center_name}, calculated on the "
                f"log10 scale using the t distribution with n - 1 degrees of freedom "
                f"and back-transformed to the original units (asymmetric in linear units)."
            )
        else:
            error_sentence = (
                f"Horizontal bars and error bars show the {center_name} with a 95% CI "
                f"computed from the t distribution with n - 1 degrees of freedom."
            )

    pairing_sentence = ""
    if paired:
        pairing_sentence = (
            "Because the design was paired, grey lines connect the same biological "
            "individual across adjacent groups, and any individual missing data in "
            "any group was excluded entirely before analysis and plotting."
        )

    parts = [point_sentence, n_sentence]
    if center_desc:
        parts.append(center_desc)
    parts.append(error_sentence)
    if pairing_sentence:
        parts.append(pairing_sentence)
    caption = " ".join(parts)
    caption = re.sub(r"\s+", " ", caption).strip()
    return caption


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(argv):
    if len(argv) != 4:
        print(
            "Usage: python make_plot.py <raw.csv> <design.json> <output_dir>",
            file=sys.stderr,
        )
        return 2
    raw_path, design_path, out_dir = argv[1], argv[2], argv[3]
    design = load_design(design_path)
    tidy = load_raw(raw_path, design)
    unit_df = aggregate_to_units(tidy, design)
    unit_df = apply_pairing(unit_df, design["groups"], design["paired"])
    summary = summarise(unit_df, design)

    os.makedirs(out_dir, exist_ok=True)
    svg_path = os.path.join(out_dir, "figure.svg")
    png_path = os.path.join(out_dir, "figure.png")
    caption_path = os.path.join(out_dir, "caption.txt")

    layout = make_figure(summary, design, svg_path, png_path)
    caption = build_caption(summary, design)
    with open(caption_path, "w", encoding="utf-8") as fh:
        fh.write(caption + "\n")

    report = {
        "status": "ok",
        "scale": design["scale"],
        "error_bar": design["error_bar"],
        "paired": design["paired"],
        "width_cm": layout["width_cm"],
        "height_cm": layout["height_cm"],
        "tick_rotation": layout["rotation"],
        "groups": [
            {
                "group": item["group"],
                "n": item["n"],
                "center": None if item["n"] == 0 else float(item["center"]),
                "low": None if item["n"] == 0 else float(item["low"]),
                "high": None if item["n"] == 0 else float(item["high"]),
            }
            for item in summary
        ],
    }
    report["artifacts"] = ["figure.svg", "figure.png", "caption.txt"]
    report["unit_name"] = design["unit_name"]
    report["warnings"] = []
    if "case_id" in design:
        report["case_id"] = design["case_id"]
    for rec in report["groups"]:
        if rec["n"] < 2:
            report["status"] = "partial"
            report["warnings"].append(f"{rec['group']}: insufficient units for error estimation")
            rec["low"] = rec["high"] = None
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
