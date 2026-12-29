#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a publication-style multi-channel fluorescence figure.

Usage:
    python -X utf8 make_figure.py <input_dir> <output_dir>

Inputs (inside <input_dir>):
  - figure.json  (width_cm, samples)
  - one multi-page 16-bit grayscale TIFF per sample
  - metadata either embedded OME-XML (TIFF tag 270) or a same-stem JSON file

Outputs (inside <output_dir>):
  - figure.svg, figure.pdf, figure.png (300 dpi), figure_info.json

Only numpy, matplotlib and Pillow are required.
"""
from __future__ import annotations

import html
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.textpath import TextPath

MICRO = "\u00b5m"  # micro sign + m


# ---------------------------------------------------------------------------
# Metadata helpers
# ---------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _get_ci(mapping: dict, wanted: str, default=None):
    if not isinstance(mapping, dict):
        return default
    nw = _norm_key(wanted)
    for k, v in mapping.items():
        if _norm_key(k) == nw:
            return v
    return default


def _unit_to_um(value: float, unit) -> float:
    u = html.unescape("" if unit is None else str(unit)).strip().lower()
    u = u.replace("\u00b5", "u").replace("\u03bc", "u")
    u = re.sub(r"\s+", "", u)
    if u in ("nm", "nanometer", "nanometers", "nanometre", "nanometres"):
        return float(value) / 1000.0
    if u in ("", "um", "micrometer", "micrometers", "micrometre", "micrometres", "micron", "microns"):
        return float(value)
    if u in ("mm", "millimeter", "millimeters"):
        return float(value) * 1000.0
    # Be permissive if a longer unit string contains a known token.
    if "nm" in u or "nano" in u:
        return float(value) / 1000.0
    if "um" in u or "micro" in u:
        return float(value)
    if "mm" in u or "milli" in u:
        return float(value) * 1000.0
    return float(value)


def _as_float(value, default=None):
    try:
        return float(str(value).strip())
    except Exception:
        return default


def _as_int(value, default=None):
    try:
        return int(round(float(str(value).strip())))
    except Exception:
        return default


def _extract_xml_metadata(xml_text: str):
    try:
        if isinstance(xml_text, bytes):
            xml_text = xml_text.decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
    except Exception:
        return None

    pixels = None
    for el in root.iter():
        if _local(el.tag) == "pixels":
            pixels = el
            break
    if pixels is None:
        return None

    attrs = {}
    for k, v in pixels.attrib.items():
        attrs[_local(k)] = v

    px_size = _as_float(attrs.get("physicalsizex"))
    if px_size is None:
        return None
    px_unit = attrs.get("physicalsizexunit", "\u00b5m")
    px_um = _unit_to_um(px_size, px_unit)
    bits = _as_int(attrs.get("significantbits"), 16)

    channels = []
    tiff_map = {}
    for el in list(pixels):
        lname = _local(el.tag)
        if lname == "channel":
            ca = {_local(k): v for k, v in el.attrib.items()}
            name = ca.get("name")
            if name is None or str(name).strip() == "":
                name = "Channel %d" % (len(channels) + 1)
            emission = _as_float(ca.get("emissionwavelength"))
            if emission is None:
                emission = float(len(channels) + 1)
            channels.append({"name": str(name), "emission": float(emission)})
        elif lname == "tiffdata":
            ta = {_local(k): v for k, v in el.attrib.items()}
            ifd = _as_int(ta.get("ifd"))
            first_c = _as_int(ta.get("firstc"))
            if ifd is not None and first_c is not None:
                tiff_map[ifd] = first_c
    if not channels:
        return None
    return {
        "pixel_size_um": px_um,
        "bit_depth": int(bits),
        "channels": channels,
        "tiff_map": tiff_map,
        "source": "ome-xml",
    }


def _find_same_stem_json(tiff_path: str):
    folder = os.path.dirname(tiff_path)
    base = os.path.basename(tiff_path)
    low = base.lower()
    stems = []
    for suffix in (".ome.tiff", ".ome.tif", ".tiff", ".tif", ".ome"):
        if low.endswith(suffix):
            stems.append(base[: len(base) - len(suffix)])
    stems.append(os.path.splitext(base)[0])
    # Also handle e.g. sample.ome.tif -> sample
    if len(stems) >= 1 and stems[0].lower().endswith(".ome"):
        stems.append(stems[0][:-4])

    seen = set()
    for stem in stems:
        cand = os.path.join(folder, stem + ".json")
        key = os.path.abspath(cand).lower()
        if key in seen:
            continue
        seen.add(key)
        if os.path.isfile(cand):
            return cand

    # Case-insensitive fallback in the input directory.
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    wanted = {s.lower() + ".json" for s in stems}
    for entry in entries:
        if entry.lower() in wanted:
            cand = os.path.join(folder, entry)
            if os.path.isfile(cand):
                return cand
    return None


def _extract_json_metadata(json_path: str):
    with open(json_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return None
    # Support either a flat metadata object or a wrapper containing one.
    obj = data
    if _get_ci(obj, "PhysicalSizeX") is None:
        for v in obj.values():
            if isinstance(v, dict) and _get_ci(v, "PhysicalSizeX") is not None:
                obj = v
                break
    px_size = _as_float(_get_ci(obj, "PhysicalSizeX"))
    if px_size is None:
        return None
    px_unit = _get_ci(obj, "PhysicalSizeXUnit", "\u00b5m")
    px_um = _unit_to_um(px_size, px_unit)
    bits = _as_int(_get_ci(obj, "SignificantBits"), 16)
    chans_raw = _get_ci(obj, "Channels")
    if not isinstance(chans_raw, list) or not chans_raw:
        return None
    channels = []
    for idx, ch in enumerate(chans_raw):
        if not isinstance(ch, dict):
            return None
        name = _get_ci(ch, "Name")
        if name is None or str(name).strip() == "":
            name = "Channel %d" % (idx + 1)
        em = _as_float(_get_ci(ch, "EmissionWavelength"))
        if em is None:
            em = float(idx + 1)
        channels.append({"name": str(name), "emission": float(em)})
    return {
        "pixel_size_um": px_um,
        "bit_depth": int(bits),
        "channels": channels,
        "tiff_map": {},
        "source": "json",
    }


def _read_tag_270(im: Image.Image):
    try:
        tag = im.tag_v2.get(270)
    except Exception:
        tag = None
    if tag is None:
        try:
            tag = im.info.get("description") or im.info.get("Description")
        except Exception:
            tag = None
    return tag


def read_sample(tiff_path: str):
    """Read a multi-page sample TIFF and its metadata (page order preserved)."""
    im = Image.open(tiff_path)
    try:
        n_frames = int(getattr(im, "n_frames", 1))
        page_arrays = []
        for idx in range(n_frames):
            im.seek(idx)
            arr = np.asarray(im)
            if arr.ndim == 3:
                arr = arr[..., 0]
            if arr.dtype.kind not in ("u", "i"):
                arr = arr.astype(np.float64)
            elif arr.dtype.itemsize < 2:
                arr = arr.astype(np.uint16)
            page_arrays.append(arr)

        desc = _read_tag_270(im)
        meta = None
        if desc is not None:
            text = desc.decode("utf-8", errors="replace") if isinstance(desc, bytes) else str(desc)
            if "<OME" in text or "<Pixels" in text or "Pixels" in text:
                meta = _extract_xml_metadata(text)
        if meta is None:
            jpath = _find_same_stem_json(tiff_path)
            if jpath:
                meta = _extract_json_metadata(jpath)
        if meta is None:
            raise RuntimeError("No usable OME-XML or sidecar JSON metadata for %s" % tiff_path)
    finally:
        im.close()

    channels = meta["channels"]
    # Map each TIFF page to a channel metadata entry.
    page_channel_idx = list(range(len(page_arrays)))
    tmap = meta.get("tiff_map") or {}
    if tmap:
        use_map = True
        resolved = []
        for page_idx in range(len(page_arrays)):
            c_idx = tmap.get(page_idx)
            if c_idx is None or c_idx < 0 or c_idx >= len(channels):
                use_map = False
                break
            resolved.append(c_idx)
        if use_map and len(set(resolved)) == len(resolved):
            page_channel_idx = resolved
    # If metadata has a different ordering convention but same count, page i <- channel i.
    pages = []
    for page_idx, arr in enumerate(page_arrays):
        c_idx = page_channel_idx[page_idx]
        if c_idx >= len(channels):
            c_idx = page_idx % len(channels)
        cinfo = channels[c_idx]
        pages.append({
            "name": cinfo["name"],
            "emission": float(cinfo["emission"]),
            "array": arr,
            "page": page_idx,
        })
    return {
        "pixel_size_um": float(meta["pixel_size_um"]),
        "bit_depth": int(meta["bit_depth"]),
        "pages": pages,
    }


# ---------------------------------------------------------------------------
# Figure helpers
# ---------------------------------------------------------------------------
def _color_for_wavelength(wl: float):
    if wl < 490.0:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    if wl < 560.0:
        return np.array([0.0, 1.0, 0.0], dtype=np.float64)
    if wl < 640.0:
        return np.array([1.0, 0.0, 1.0], dtype=np.float64)
    return np.array([1.0, 1.0, 1.0], dtype=np.float64)


def _text_width_in(text: str, fontsize: float) -> float:
    try:
        w_pt = TextPath((0, 0), str(text), size=fontsize).get_extents().width
        return max(w_pt / 72.0, 0.02)
    except Exception:
        return max(len(str(text)) * fontsize * 0.60 / 72.0, 0.02)


def _nice_scale_length(image_width_px: int, pixel_size_um: float):
    phys_w = float(image_width_px) * float(pixel_size_um)
    candidates = []
    for exp in range(-3, 4):
        for coef in (1.0, 2.0, 5.0):
            length = coef * (10.0 ** exp)
            frac = length / phys_w
            if 0.085 <= frac <= 0.395:
                candidates.append((abs(frac - 0.22), length, frac))
    if not candidates:
        # Extremely defensive fallback (declared input range should not need it).
        for exp in range(-4, 5):
            for coef in (1.0, 2.0, 5.0):
                length = coef * (10.0 ** exp)
                frac = length / phys_w
                if 0.08 <= frac <= 0.40:
                    candidates.append((abs(frac - 0.22), length, frac))
    if not candidates:
        frac = 0.20
        length = frac * phys_w
        candidates.append((0.0, length, frac))
    _, length, frac = min(candidates, key=lambda x: x[0])

    if length < 1.0 - 1e-12:
        nm = length * 1000.0
        if abs(nm - round(nm)) < 1e-6:
            label = "%d nm" % int(round(nm))
        else:
            label = ("%.3g nm" % nm)
    else:
        if abs(length - round(length)) < 1e-6:
            label = "%d \u00b5m" % int(round(length))
        else:
            label = ("%.3g \u00b5m" % length)
    return length, frac, label


def _add_scale_bar(ax, bar_frac: float, label: str, sample_index: int,
                   axes_height_in: float):
    margin_x = 0.05
    x0 = max(0.02, 1.0 - margin_x - bar_frac)
    # Keep the bar strictly horizontal, with exact visual length = bar_frac axes width.
    height_frac = max(0.018, min(0.060, (1.6 / 72.0) / max(axes_height_in, 0.05)))
    y0 = 0.045
    # Contrast backing of identical horizontal extent (does not change visible length).
    ax.add_patch(Rectangle(
        (x0, y0 - height_frac * 0.45),
        bar_frac,
        height_frac * 1.9,
        transform=ax.transAxes,
        facecolor="black",
        edgecolor="none",
        linewidth=0.0,
        zorder=9,
        clip_on=True,
    ))
    bar = Rectangle(
        (x0, y0),
        bar_frac,
        height_frac,
        transform=ax.transAxes,
        facecolor="white",
        edgecolor="none",
        linewidth=0.0,
        zorder=10,
        clip_on=True,
        gid="scalebar-%d" % sample_index,
    )
    ax.add_patch(bar)
    # Place the label just above the bar, right-aligned near the bar's right edge.
    ax.text(
        1.0 - margin_x,
        y0 + height_frac * 1.9 + 0.012,
        label,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        color="white",
        fontsize=6.5,
        zorder=11,
        clip_on=True,
        bbox=dict(boxstyle="square,pad=0.04", facecolor="black", edgecolor="none", alpha=0.72),
        gid="scalelabel-%d" % sample_index,
    )


def build_figure(input_dir: str, output_dir: str):
    fig_cfg_path = os.path.join(input_dir, "figure.json")
    with open(fig_cfg_path, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)

    width_cm = float(cfg["width_cm"])
    sample_specs = cfg.get("samples") or []
    if not sample_specs:
        raise RuntimeError("figure.json contains no samples")

    # Read all samples and metadata.
    samples = []
    for spec in sample_specs:
        name = str(spec["name"])
        filename = str(spec["file"])
        tpath = os.path.realpath(os.path.join(input_dir, filename))
        parent = os.path.realpath(input_dir)
        if os.path.commonpath([parent, tpath]) != parent:
            raise ValueError("TIFF must be located inside the input folder")
        info = read_sample(tpath)
        samples.append({
            "name": name,
            "file": filename,
            "pixel_size_um": info["pixel_size_um"],
            "bit_depth": info["bit_depth"],
            "pages": info["pages"],
        })

    # Build the union channel list, sorted by emission wavelength ascending.
    # Channel identity is by metadata Name (with whitespace-normalized fallback).
    def name_key(s):
        return re.sub(r"\s+", " ", str(s)).strip().casefold()

    channel_lookup = {}
    for smp in samples:
        for page in smp["pages"]:
            key = name_key(page["name"])
            if key not in channel_lookup:
                channel_lookup[key] = {
                    "name": page["name"],
                    "emission": float(page["emission"]),
                    "key": key,
                }
    global_channels = sorted(channel_lookup.values(), key=lambda c: (c["emission"], c["name"]))
    n_channels = len(global_channels)

    # Map each sample's pages to global channels by channel Name.
    for smp in samples:
        by_key = {}
        for page in smp["pages"]:
            if name_key(page["name"]) in by_key:
                raise ValueError("Duplicate channel name within one sample")
            by_key[name_key(page["name"])] = page
        mapped = {}
        for gc in global_channels:
            page = by_key.get(gc["key"])
            if page is None:
                raise RuntimeError(
                    "Sample %r is missing channel %r" % (smp["name"], gc["name"])
                )
            mapped[gc["key"]] = page
        smp["channel_pages"] = mapped

    # Unified linear display range per channel, across all samples.
    display_ranges = {}
    info_channels = []
    for gc in global_channels:
        key = gc["key"]
        arrays = [smp["channel_pages"][key]["array"] for smp in samples]
        combined = np.concatenate([np.asarray(a).ravel() for a in arrays])
        combined = combined[np.isfinite(combined)] if combined.dtype.kind == "f" else combined
        if combined.size == 0:
            raise RuntimeError("Empty channel data for %r" % gc["name"])
        p_low = float(np.percentile(combined, 1.0))
        p_high = float(np.percentile(combined, 99.5))
        dmin = int(math.floor(p_low))
        dmax = int(math.ceil(p_high))
        if dmin < 0:
            dmin = 0
        if dmax <= dmin:
            dmax = dmin + 1
        # Explicitly enforce the contract inequalities against the combined data.
        med = float(np.median(combined))
        p99 = float(np.percentile(combined, 99.0))
        if dmin > med:
            dmin = int(math.floor(med))
        if dmax < p99:
            dmax = int(math.ceil(p99))
        if dmax <= dmin:
            dmax = dmin + 1
        display_ranges[key] = (dmin, dmax)
        info_channels.append({"name": gc["name"], "display_min": dmin, "display_max": dmax})

    # ------------------------------------------------------------------
    # Layout geometry (inches, converted to figure fractions)
    # ------------------------------------------------------------------
    n_samples = len(samples)
    has_merge = n_channels >= 2
    n_cols = n_channels + (1 if has_merge else 0)
    W = width_cm / 2.54

    base_font = 7.0 if W >= 4.5 else 6.5
    label_font = base_font
    scale_font = 6.5

    gap_x = 0.065 if W >= 4.5 else 0.050
    row_gap = 0.10
    right_margin = 0.035
    bottom_margin = 0.035
    top_pad = 0.045

    col_labels = [c["name"] for c in global_channels]
    if has_merge:
        col_labels.append("Merge")

    # Left margin based on measured sample names (font stays within 6-8 pt).
    max_name_w = max(_text_width_in(s["name"], label_font) for s in samples)
    left_margin = max(0.11, min(0.34 * W, max_name_w + 0.085))
    if left_margin < max_name_w + 0.045:
        label_font = 6.0
        max_name_w = max(_text_width_in(s["name"], label_font) for s in samples)
        left_margin = max(0.10, min(0.36 * W, max_name_w + 0.075))

    usable_w = W - left_margin - right_margin
    max_col_w = (usable_w - gap_x * (n_cols - 1)) / n_cols
    if max_col_w <= 0.05:
        raise RuntimeError("Figure width too small for requested columns")

    sample_shapes = []
    for smp in samples:
        first_page = smp["channel_pages"][global_channels[0]["key"]]
        h_px, w_px = first_page["array"].shape
        sample_shapes.append((h_px, w_px))

    def compute_layout(col_scale: float):
        cw = max_col_w * col_scale
        orient = []
        max_header_extent = 0.0
        for text in col_labels:
            need = _text_width_in(text, label_font)
            if need <= max(cw - 0.02, 0.05):
                orient.append(("h", 0.0))
                max_header_extent = max(max_header_extent, label_font / 72.0)
            else:
                orient.append(("v", 90.0))
                max_header_extent = max(max_header_extent, need)
        tm = top_pad + max_header_extent + 0.025
        rhs = [cw * float(h_px) / float(w_px) for h_px, w_px in sample_shapes]
        hh = tm + sum(rhs) + row_gap * (n_samples - 1) + bottom_margin
        return cw, orient, tm, rhs, hh

    # Prevent pathological portrait layouts from producing an impractically large raster.
    max_fig_height = 26.0
    col_scale = 1.0
    col_w, ch_orient, top_margin, row_heights, H = compute_layout(col_scale)
    for _ in range(6):
        if H <= max_fig_height:
            break
        allowed = max_fig_height - top_margin - row_gap * (n_samples - 1) - bottom_margin
        rows_total = sum(row_heights)
        if allowed <= 0.2 or rows_total <= 0:
            break
        new_scale = col_scale * min(0.98, max(0.02, allowed / rows_total))
        new_col_w, new_orient, new_top, new_rh, new_H = compute_layout(new_scale)
        if new_H >= H * 0.999:
            break
        col_scale = new_scale
        col_w, ch_orient, top_margin, row_heights, H = (
            new_col_w, new_orient, new_top, new_rh, new_H
        )

    total_cols_w = n_cols * col_w + (n_cols - 1) * gap_x
    x_offset = left_margin + max(0.0, (usable_w - total_cols_w) * 0.5)

    if H <= 0.2:
        H = 0.2

    fig = plt.figure(figsize=(W, H), dpi=300, facecolor="white")

    # Sample row label vertical center positions.
    row_tops = []
    cursor = top_margin
    for rh in row_heights:
        row_tops.append(cursor)
        cursor += rh + row_gap

    for i, smp in enumerate(samples, start=1):
        row_top = row_tops[i - 1]
        row_h = row_heights[i - 1]
        # Row label
        fig.text(
            (x_offset - 0.035) / W,
            1.0 - (row_top + row_h * 0.5) / H,
            smp["name"],
            ha="right",
            va="center",
            fontsize=label_font,
            color="black",
            gid="name-%d" % i,
        )

    # Column headers.
    for j, text in enumerate(col_labels, start=1):
        x_left = x_offset + (j - 1) * (col_w + gap_x)
        x_center = x_left + col_w * 0.5
        orient, rot = ch_orient[j - 1]
        gid = "chlabel-%d" % j if j <= n_channels else "chlabel-merge"
        if orient == "h":
            fig.text(
                x_center / W,
                1.0 - (top_pad * 0.45) / H,
                text,
                ha="center",
                va="top",
                rotation=0,
                fontsize=label_font,
                color="black",
                gid=gid,
            )
        else:
            # Extends upward from just above the image row, centered on the column.
            fig.text(
                x_center / W,
                1.0 - (top_margin - 0.015) / H,
                text,
                ha="center",
                va="bottom",
                rotation=90,
                rotation_mode="default",
                fontsize=label_font,
                color="black",
                gid=gid,
            )

    # Image axes and content.
    for i, smp in enumerate(samples, start=1):
        row_top = row_tops[i - 1]
        row_h = row_heights[i - 1]
        y_bottom = H - (row_top + row_h)
        sample_axes = []
        for j, gc in enumerate(global_channels, start=1):
            x_left = x_offset + (j - 1) * (col_w + gap_x)
            ax = fig.add_axes([
                x_left / W,
                y_bottom / H,
                col_w / W,
                row_h / H,
            ])
            ax.set_axis_off()
            page = smp["channel_pages"][gc["key"]]
            arr = page["array"]
            dmin, dmax = display_ranges[gc["key"]]
            ax.imshow(
                arr,
                cmap="gray",
                vmin=dmin,
                vmax=dmax,
                interpolation="none",
                aspect="auto",
                origin="upper",
                gid="img-%d-%d" % (i, j),
            )
            h_px, w_px = arr.shape
            ax.set_xlim(-0.5, w_px - 0.5)
            ax.set_ylim(h_px - 0.5, -0.5)
            sample_axes.append(ax)

        if has_merge:
            x_left = x_offset + n_channels * (col_w + gap_x)
            axm = fig.add_axes([
                x_left / W,
                y_bottom / H,
                col_w / W,
                row_h / H,
            ])
            axm.set_axis_off()
            first_arr = smp["channel_pages"][global_channels[0]["key"]]["array"]
            h_px, w_px = first_arr.shape
            rgb = np.zeros((h_px, w_px, 3), dtype=np.float64)
            for gc in global_channels:
                arr = smp["channel_pages"][gc["key"]]["array"]
                dmin, dmax = display_ranges[gc["key"]]
                norm = (np.asarray(arr, dtype=np.float64) - float(dmin)) / float(dmax - dmin)
                np.clip(norm, 0.0, 1.0, out=norm)
                color = _color_for_wavelength(gc["emission"])
                rgb += norm[:, :, None] * color[None, None, :]
            np.clip(rgb, 0.0, 1.0, out=rgb)
            axm.imshow(
                rgb,
                interpolation="none",
                aspect="auto",
                origin="upper",
                gid="merge-%d" % i,
            )
            axm.set_xlim(-0.5, w_px - 0.5)
            axm.set_ylim(h_px - 0.5, -0.5)

        # Scale bar on the sample's first channel image.
        first_gc = global_channels[0]
        first_arr = smp["channel_pages"][first_gc["key"]]["array"]
        h_px, w_px = first_arr.shape
        _, bar_frac, scale_label = _nice_scale_length(w_px, smp["pixel_size_um"])
        _add_scale_bar(
            sample_axes[0],
            bar_frac,
            scale_label,
            i,
            axes_height_in=row_h,
        )

    os.makedirs(output_dir, exist_ok=True)

    # Write figure_info.json matching samples/channels order and actual LUTs.
    info = {"samples": []}
    for smp in samples:
        info["samples"].append({
            "name": smp["name"],
            "pixel_size_um": float(round(smp["pixel_size_um"], 9)),
            "bit_depth": int(smp["bit_depth"]),
            "channels": [
                {
                    "name": ch["name"],
                    "display_min": int(ch["display_min"]),
                    "display_max": int(ch["display_max"]),
                }
                for ch in info_channels
            ],
        })
    info_path = os.path.join(output_dir, "figure_info.json")
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
        f.write("\n")

    rc = {
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "font.family": "DejaVu Sans",
        "text.usetex": False,
    }
    with plt.rc_context(rc):
        fig.savefig(os.path.join(output_dir, "figure.svg"), format="svg", dpi=300)
        fig.savefig(os.path.join(output_dir, "figure.pdf"), format="pdf", dpi=300)
        fig.savefig(os.path.join(output_dir, "figure.png"), format="png", dpi=300)
    plt.close(fig)
    receipt = dict(status="ok", artifacts=["figure.svg", "figure.png", "figure.pdf", "figure_info.json"],
                   samples=len(samples), channels=len(global_channels), width_cm=width_cm, dpi=300)
    if "case_id" in cfg:
        receipt["case_id"] = cfg["case_id"]
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2, ensure_ascii=False, allow_nan=False)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if len(argv) != 2:
        sys.stderr.write("Usage: python make_figure.py <input_dir> <output_dir>\n")
        return 2
    build_figure(argv[0], argv[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
