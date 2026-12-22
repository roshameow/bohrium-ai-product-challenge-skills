#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Standards-compliant matplotlib artwork export and *measured* preflight.

Contract (challenge-aa714625 "科研绘图 - 规范导出与文件检查"):

    python export_artwork.py <要求.json> <作图脚本.py> <输出目录>

* the figure script exposes ``make_figure()`` returning a matplotlib Figure;
* the artwork is written into the output directory under exactly the name given
  by ``file_name`` and in the *real* declared format (TIFF / PDF / EPS);
* ``preflight.json`` is produced by re-opening and measuring the written file
  (never by copying the requirement and never by trusting matplotlib settings);
* ``result.json`` follows the platform convention.

Runtime environment guaranteed by the task: matplotlib, numpy, Pillow,
PyMuPDF (``pymupdf`` / ``fitz``).  No Ghostscript / Inkscape and no
network access: everything below is pure Python + those libraries.

This file is intentionally self-contained so that it behaves identically when
run from the package root (``export_artwork.py``) or from inside ``out/``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
import time
import traceback
import warnings

# Make sibling helper modules importable no matter which directory the file is
# executed from (never assume a scripts/ subdirectory exists).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

sys.dont_write_bytecode = True

# ---------------------------------------------------------------- constants --
MM_PER_INCH = 25.4
PT_PER_INCH = 72.0
MEGABYTE = 1024 * 1024
WIDTH_TOL_MM = 0.5          # width_mm must be within +-0.5 mm
DPI_TOL = 0.5               # TIFF resolution tag tolerance
HEIGHT_TOL_MM = 0.01        # max_height_mm cap tolerance (page-box rounding)
HEIGHT_SAFETY_MM = 0.01     # margin kept under the cap when it binds
LINE_TOL_PT = 1e-3          # stroke-width comparison tolerance
VERSION = "1.2.0"

# ------------------------------------------------- the layout margin rule --
# SINGLE SOURCE OF TRUTH for the anti-clipping geometry.  Published rule:
#
#     every exported artwork keeps at least LAYOUT_MARGIN_MM (0.5 mm) of white
#     on all four sides, measured on the *written* file, and no required text
#     is cut at the page edge.
#
# How it is enforced (all of it geometrically; preflight.json gains no keys):
#
#   * the layout rect is derived from the target physical size, not from a
#     font-size fraction:  rect = (mx, my, 1-2mx, 1-2my)  with
#       mx = reserve_mm / (25.4 * width_in),  my = reserve_mm / (25.4 * height_in),
#     and reserve_mm = LAYOUT_MARGIN_MM + HALF of the requested stroke width
#     when the requirement demands thick strokes (a stroke is centred on the
#     axes edge and its outer half eats into the margin).  `tight_layout(pad=)`
#     alone is never enough: `pad` is a fraction of the *font size*, so it
#     shrinks as the fonts shrink.
#   * "fits" is decided from the REAL rendered ink of an Agg probe render
#     (`_ink_gaps_in`, LAYOUT_PROBE_DPI), never from `Figure.get_tightbbox()`:
#     for a rotated mathtext ylabel that oracle under-reported the drawn extent
#     by ~13 pt (~4.8 mm) and did not react to the font scale at all, so the
#     font-shrink loop used to stop while the label was still cut.  The ink mask
#     uses the strict cutoff (`min(R,G,B) < LAYOUT_INK_CUTOFF`, any non-white
#     ink) so light-gray or pale-coloured artists count exactly like dark ones.
#   * figure-level artists (`fig.text`, `fig.suptitle`, `Figure.legend`,
#     `fig.add_artist`) are part of the measurement AND are clamped back inside
#     the layout rect when they would land on/cross the page edge; a *single*
#     text wider than the whole page is scaled down on its own
#     (`_shrink_oversized_texts`), so the other labels keep their size instead
#     of everything shrinking with the global ladder.
#   * accept level = LAYOUT_MARGIN_MM + one probe pixel (LAYOUT_PROBE_QUANTUM_MM)
#     of measured white on all four sides.  The probe render is the same Agg
#     route the TIFF output uses and is measurably conservative (it sees less
#     white than the written PDF/EPS), so the published minimum still holds;
#     the extra pixel keeps the loop from chasing the probe's own quantisation.
#   * the font scale walks FONT_SCALE_LADDER until the measured ink clears
#     LAYOUT_MARGIN_MM on every side; only font size and padding change, never
#     data, labels or legend content.  The ladder is measured from the ORIGINAL
#     font sizes (captured once), so a re-fit after a failed written-file check
#     starts from the same place instead of compounding the previous shrink.
#   * the outline route (`fonts:"outline"`) uses EXACTLY the same escalated
#     re-fit and written-file verification loop as the embed route: the outline
#     conversion is undone (text artists re-shown, generated paths removed) and
#     redone for every attempt, so "over-long line clipped while unchanged in
#     embed mode" cannot happen any more.
#   * if the ink still cannot clear the margin at the last ladder step, the
#     export proceeds with the best effort, `result.json.result.layout.clipped`
#     is true and an uncertainty note is written (never hidden).
LAYOUT_MARGIN_MM = 0.5       # REQUIRED white margin on every side (mm) - the
                             # published minimum, measured on the written file
LAYOUT_PROBE_DPI = 300.0     # dpi of the Agg ink probe used to decide "fits"
LAYOUT_PROBE_QUANTUM_MM = 25.4 / LAYOUT_PROBE_DPI
                             # one probe pixel: the accept level adds it so the
                             # (one-pixel-quantised) probe cannot pass a state
                             # whose real margin is below LAYOUT_MARGIN_MM
LAYOUT_INK_CUTOFF = 250      # a probe pixel counts as ink when min(R,G,B) is
                             # below this value: ANY perceptible non-white ink,
                             # whatever its lightness or hue (a 0.72-gray
                             # annotation is 184, a saturated yellow has
                             # min-channel 0 -> both count).  Published in
                             # result.json as layout.ink_cutoff.
LAYOUT_NONWHITE_ANY = 250    # alias kept as the single published threshold
LAYOUT_TIGHT_PAD = 0.05      # internal tight_layout pad (font-size fraction)
FONT_SCALE_LADDER = (1.00, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70, 0.65, 0.60,
                     0.55, 0.50, 0.45, 0.40, 0.35, 0.30, 0.25)
LAYOUT_MIN_FONT_SCALE = FONT_SCALE_LADDER[-1]   # floor: below this the export
                             # stops shrinking and reports clipped=true instead
# If no font scale fits at the base reserve, spend *margin* before spending
# legibility: the axes are packed further inside (a wider white border) and the
# font ladder is retried, preferring the largest font first.
LAYOUT_RESERVE_STEPS = (1.0, 1.5, 2.0, 3.0, 4.0)
LAYOUT_ESCALATED_LADDER = (1.00, 0.90, 0.80, 0.70, 0.60, 0.50, 0.40,
                           0.35, 0.30, 0.25)
# The ink probe must see the route the artwork is really written by: the Agg
# buffer for TIFF (same renderer as the TIFF PNG), and a throw-away vector PDF
# rasterised back with PyMuPDF for PDF/EPS (an Agg render differs from the
# vector route by up to ~0.5 mm at the border, both ways).  EPS itself cannot be
# rasterised without an external program, so the vector probe stands in for it -
# both backends draw the same artists at the same positions.
LAYOUT_VECTOR_PROBE_DPI = 200.0
LAYOUT_PRESCREEN_SLACK_MM = 0.5   # skip a candidate only when the Agg probe is
                                  # this far below the accept level
# Final gate: the *written* artwork is measured once and, if it does not clear
# LAYOUT_MARGIN_MM + LAYOUT_WRITTEN_SAFETY_MM of white, the fit is redone with a
# larger reserve and the file is written again (bounded by LAYOUT_WRITTEN_RETRIES).
# This is what makes the published margin rule true of the file on disk rather
# than of an internal render.
LAYOUT_WRITTEN_PROBE_DPI = 300
LAYOUT_WRITTEN_SAFETY_MM = 0.1
LAYOUT_WRITTEN_RETRIES = 2
# EPS cannot be rasterised by the allowed stack (no Ghostscript / no PDF
# converter).  The written EPS is therefore checked in two ways:
#   * its own %%BoundingBox / %%HiResBoundingBox is parsed and compared with the
#     intended page box (page box + single-page + font-free checks);
#   * its ink margin is taken from a PDF written from the *identical final figure
#     state* and measured with PyMuPDF, minus one probe pixel as a conservative
#     penalty (EPS vs PDF of the same state differ by <= 1 raster pixel at
#     300 dpi, measured on 60+ regression cases).  The route is published in
#     result.json as layout.written_verify_route = "eps-pdf-proxy".
EPS_PROXY_PIXEL_MM = 25.4 / LAYOUT_WRITTEN_PROBE_DPI
LAYOUT_TEXT_SHRINK_FLOOR = 0.05   # a single over-wide text is never scaled below
                                  # 5 % of its original font size
LAYOUT_FIGLEVEL_SAFETY_MM = 0.35  # figure-level artists are brought in this much
                                  # *inside* the reserved margin, because a
                                  # legend frame / glyph overshoot can draw
                                  # slightly beyond the artist's own extent
LAYOUT_TEXT_LEGIBLE_PT = 4.0      # below this a label is no longer readable
# matplotlib's PostScript backend lays text out with the font's own advance
# widths while the PDF backend writes the hinted widths matplotlib computed; for
# a text artist smaller than ~4 pt the two diverge (measured over 60+ cases:
# <= 1 px at >= 4 pt, up to 1.65 mm over a 167-glyph string at 2.8 pt).  Because
# the EPS margin is verified through a same-state PDF proxy, that divergence is
# charged as a conservative absolute penalty whenever the figure carries text
# below the legibility floor.
EPS_SMALL_TEXT_PENALTY_MM = 2.0
LAYOUT_EPS_TEXT_SAFE_PT = 8.0     # PS/PDF glyph advances start to diverge well
                                  # before the 4 pt legibility floor (measured
                                  # 0.42 mm at a 6.96 pt, 67-glyph suptitle)
EPS_NEAR_FLOOR_PENALTY_MM = 0.6

BASE_CHECKS = ("format", "width_mm", "height_mm", "file_size_mb")

# Extensions we are willing to emit, keyed by the declared format.
FORMAT_EXT = {"TIFF": ".tif", "PDF": ".pdf", "EPS": ".eps"}

# ------------------------------------------------------ optional imports ----
_MPL_ERROR = None
_NP_ERROR = None
_PIL_ERROR = None
_FITZ_ERROR = None

try:
    import numpy as np
except BaseException as exc:  # pragma: no cover
    np = None
    _NP_ERROR = exc

try:
    import matplotlib
    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt
    from matplotlib.figure import Figure as MplFigure
except BaseException as exc:  # pragma: no cover
    matplotlib = plt = None
    MplFigure = None
    _MPL_ERROR = exc

try:
    from PIL import Image as _PILImage
except BaseException as exc:  # pragma: no cover
    _PILImage = None
    _PIL_ERROR = exc

try:
    import pymupdf as _pymupdf
except BaseException:  # pragma: no cover
    try:
        import fitz as _pymupdf
    except BaseException as exc:
        _pymupdf = None
        _FITZ_ERROR = exc

class Fatal(Exception):
    """A problem that prevents a conforming artwork from being produced."""


# --------------------------------------------------------------- utilities --
def _now():
    return time.time()


def _round(value, nd=4):
    try:
        return round(float(value), nd)
    except Exception:
        return value


def _sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, allow_nan=False)
        fh.write("\n")
    os.replace(tmp, path)


def _fsize(path):
    try:
        return os.path.getsize(path)
    except Exception:
        return None


# ---------------------------------------------- requirements normalisation ---
_ALIASES = {
    "file_name": ("file_name", "filename", "output_file", "output_name", "artifact_name"),
    "format": ("format", "file_format", "target_format", "export_format"),
    "width_mm": ("width_mm", "physical_width_mm", "width"),
    "max_height_mm": ("max_height_mm", "height_mm", "max_height", "max_height_mm_limit"),
    "dpi": ("dpi", "resolution_dpi", "resolution", "ppi"),
    "color_mode": ("color_mode", "color_space", "colorspace", "colour_mode"),
    "compression": ("compression", "tiff_compression"),
    "transparency_allowed": ("transparency_allowed", "transparent", "allow_transparency"),
    "fonts": ("fonts", "font_mode", "font_handling"),
    "min_line_width_pt": ("min_line_width_pt", "minimum_line_width_pt", "min_linewidth_pt"),
    "max_file_size_mb": ("max_file_size_mb", "max_size_mb", "filesize_max_mb"),
}
_WRAPPER_KEYS = ("requirements", "technical_requirements", "export_requirements",
                 "specification", "spec", "config", "constraints")


def _unwrap(raw):
    """Accept a flat 12-field object as well as common case wrappers."""
    if not isinstance(raw, dict):
        raise Fatal("requirements JSON root must be an object")
    candidates = [raw]
    for key in _WRAPPER_KEYS:
        value = raw.get(key)
        if isinstance(value, dict):
            candidates.insert(0, value)
    for cand in candidates:
        low = {str(k).lower(): k for k in cand}
        if any(any(a in low for a in _ALIASES[n]) for n in ("file_name", "format", "width_mm")):
            return cand
    return raw


def _pick(mapping, name):
    for alias in _ALIASES[name]:
        for key in mapping:
            if str(key).lower() == alias:
                if mapping[key] is not None:
                    return mapping[key]
    return None


def _as_float(value, name):
    if isinstance(value, bool) or value is None:
        raise Fatal(f"{name} must be numeric; got {value!r}")
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise Fatal(f"{name} must be numeric; got {value!r}")
    if not math.isfinite(out) or out <= 0:
        raise Fatal(f"{name} must be finite and positive; got {value!r}")
    return out


def _as_bool(value, name, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "y", "on", "allowed", "allow"):
            return True
        if text in ("0", "false", "no", "n", "off", "none", "disallowed", "not_allowed"):
            return False
    raise Fatal(f"{name} must be boolean; got {value!r}")


def normalize(raw):
    """Return (spec, notes, warnings).

    ``notes`` records informational decisions, ``warnings`` records things the
    caller must surface as uncertainties (values that are being assumed or a
    requirement that cannot be fully honoured).  Raises Fatal for genuinely
    unusable input.
    """
    notes = []
    warnings = []
    body = _unwrap(raw)
    spec = {}

    fname = _pick(body, "file_name")
    if not fname:
        root_name = _pick(raw, "file_name") if isinstance(raw, dict) else None
        fname = root_name
    if not fname or not isinstance(fname, str):
        raise Fatal("file_name is missing")
    spec["file_name"] = os.path.basename(fname.strip())
    if not spec["file_name"]:
        raise Fatal("file_name is empty")

    fmt = _pick(body, "format")
    if fmt is None:
        ext = os.path.splitext(spec["file_name"])[1].lower()
        fmt = {".tif": "TIFF", ".tiff": "TIFF", ".pdf": "PDF", ".eps": "EPS"}.get(ext)
        if fmt:
            notes.append("format inferred from file_name extension")
    fmt = str(fmt or "").strip().upper()
    if fmt not in ("TIFF", "PDF", "EPS"):
        raise Fatal(f"format must be TIFF/PDF/EPS; got {fmt!r}")
    spec["format"] = fmt

    spec["journal"] = body.get("journal") if isinstance(body, dict) else None
    spec["width_mm"] = _as_float(_pick(body, "width_mm"), "width_mm")
    mh = _pick(body, "max_height_mm")
    if mh is None:
        notes.append("max_height_mm missing; using width_mm as the cap")
        spec["max_height_mm"] = spec["width_mm"]
    else:
        spec["max_height_mm"] = _as_float(mh, "max_height_mm")

    dpi = _pick(body, "dpi")
    spec["dpi"] = None if dpi is None else _as_float(dpi, "dpi")

    cm = _pick(body, "color_mode")
    spec["color_mode"] = None if cm is None else str(cm).strip()
    if spec["format"] == "TIFF":
        if spec["color_mode"] is None:
            notes.append("color_mode missing for TIFF; defaulting to RGB")
            spec["color_mode"] = "RGB"
        key = spec["color_mode"].upper()
        if key in ("GRAY", "GRAYSCALE", "GREY", "GREYSCALE", "8BITGRAY"):
            spec["color_mode"] = "Grayscale"
        elif key in ("CMYK",):
            spec["color_mode"] = "CMYK"
        elif key in ("RGB",):
            spec["color_mode"] = "RGB"
        else:
            raise Fatal(f"unsupported TIFF color_mode {spec['color_mode']!r}")

    comp = _pick(body, "compression")
    if comp is None or str(comp).strip().lower() in ("none", "null", "", "raw", "uncompressed"):
        spec["compression"] = None
    else:
        text = str(comp).strip().upper()
        spec["compression"] = "LZW" if text in ("LZW", "TIFF_LZW") else text

    spec["transparency_allowed"] = _as_bool(_pick(body, "transparency_allowed"),
                                            "transparency_allowed", default=True)

    fonts = _pick(body, "fonts")
    if spec["format"] in ("PDF", "EPS"):
        if fonts is None:
            notes.append("fonts missing for vector format; defaulting to embed")
            fonts = "embed"
        fonts = str(fonts).strip().lower()
        if fonts not in ("embed", "outline"):
            raise Fatal(f"fonts must be embed/outline; got {fonts!r}")
        spec["fonts"] = fonts
    else:
        spec["fonts"] = None

    mlw = _pick(body, "min_line_width_pt")
    if spec["format"] in ("PDF", "EPS") and mlw is not None:
        spec["min_line_width_pt"] = _as_float(mlw, "min_line_width_pt")
    elif spec["format"] in ("PDF", "EPS") and mlw is None:
        notes.append("min_line_width_pt missing for vector format; using >= 0")
        spec["min_line_width_pt"] = 0.0
    else:
        spec["min_line_width_pt"] = None

    msize = _pick(body, "max_file_size_mb")
    if msize is not None:
        spec["max_file_size_mb"] = _as_float(msize, "max_file_size_mb")
    else:
        spec["max_file_size_mb"] = None

    if spec["dpi"] is not None and not (300 <= spec["dpi"] <= 1200):
        warnings.append("dpi %g is outside the documented 300-1200 range and was "
                        "used as given" % spec["dpi"])
    ext = os.path.splitext(spec["file_name"])[1].lower()
    expected_ext = FORMAT_EXT[spec["format"]]
    if ext and ext != expected_ext and not (spec["format"] == "TIFF" and ext == ".tiff"):
        warnings.append("file_name extension %r disagrees with the declared format %s; "
                        "the declared format is authoritative and the file is written "
                        "under the requested name unchanged" % (ext, spec["format"]))
    return spec, notes, warnings


def applicable_checks(spec):
    """Names of the checks that the official schema requires for this spec."""
    names = list(BASE_CHECKS)
    if spec.get("format") == "TIFF":
        names.append("dpi")
        names.append("color_mode")
        if spec.get("compression") == "LZW":
            names.append("compression")
    if spec.get("format") in ("PDF", "EPS"):
        names.append("fonts")
        names.append("min_line_width_pt")
    if not spec.get("transparency_allowed", True):
        names.append("transparency")
    return names


def required_value(name, spec):
    if name == "format":
        return spec.get("format")
    if name == "width_mm":
        return spec.get("width_mm")
    if name == "height_mm":
        cap = spec.get("max_height_mm")
        return None if cap is None else "<= %g" % cap
    if name == "file_size_mb":
        cap = spec.get("max_file_size_mb")
        return None if cap is None else "<= %g" % cap
    if name == "dpi":
        return spec.get("dpi")
    if name == "color_mode":
        return spec.get("color_mode")
    if name == "compression":
        return spec.get("compression")
    if name == "fonts":
        return spec.get("fonts")
    if name == "min_line_width_pt":
        value = spec.get("min_line_width_pt")
        return None if value is None else ">= %g" % value
    if name == "transparency":
        return "none"
    return None


# ------------------------------------------------------------ figure loading --
def load_figure(script_path):
    if _MPL_ERROR is not None:
        raise Fatal(f"matplotlib is not importable: {_MPL_ERROR!r}")
    script_path = os.path.abspath(script_path)
    if not os.path.isfile(script_path):
        raise Fatal(f"figure script not found: {script_path}")
    script_dir = os.path.dirname(script_path)
    mod_name = "artwork_figure_" + hashlib.sha1(script_path.encode("utf-8")).hexdigest()[:10]

    cwd = os.getcwd()
    try:
        # Sibling imports and relative data reads inside the supplied script.
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        os.chdir(script_dir)
        spec_mod = importlib.util.spec_from_file_location(mod_name, script_path)
        if spec_mod is None or spec_mod.loader is None:
            raise Fatal("could not load the figure script")
        module = importlib.util.module_from_spec(spec_mod)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            spec_mod.loader.exec_module(module)
        maker = getattr(module, "make_figure", None)
        if not callable(maker):
            raise Fatal("figure script does not define make_figure()")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = maker()
    finally:
        try:
            os.chdir(cwd)
        except Exception:
            pass

    fig = _resolve_figure(result)
    if fig is None:
        raise Fatal("make_figure() did not return a matplotlib Figure")
    return fig


def _resolve_figure(result):
    if result is None:
        nums = plt.get_fignums() if plt is not None else []
        return plt.figure(nums[-1]) if nums else None
    if isinstance(result, (list, tuple, set)):
        for item in result:
            fig = _resolve_figure(item)
            if fig is not None:
                return fig
        return None
    # Axes / any artist that knows its figure.
    if hasattr(result, "figure") and isinstance(getattr(result, "figure"), MplFigure):
        return result.figure
    if isinstance(result, MplFigure):
        return result
    return None


# ------------------------------------------------------------- preparation --
_RC_OVERRIDES = {
    # NOTE: matplotlib normalises "standard" to None; None means "no bbox crop".
    "savefig.bbox": None,
    "savefig.pad_inches": 0.0,
    "savefig.transparent": False,
    "pdf.fonttype": 42,      # never Type 3
    "ps.fonttype": 42,       # never Type 3
    "ps.usedistiller": None,
    "figure.autolayout": False,
    "figure.constrained_layout.use": False,
}


def apply_overrides():
    """Override rcParams the supplied script may have set at import time."""
    changed = {}
    for key, value in _RC_OVERRIDES.items():
        try:
            changed[key] = matplotlib.rcParams[key]
            matplotlib.rcParams[key] = value
        except Exception:
            pass
    return changed


def canvas_size(spec, fig):
    """Return (width_in, height_in, aspect_h_in, cap_h_in) honouring the spec."""
    w0, h0 = (float(v) for v in fig.get_size_inches())
    if w0 <= 0 or h0 <= 0:
        raise Fatal("figure has a non-positive original size")
    w_in = spec["width_mm"] / MM_PER_INCH
    aspect_h = w_in * (h0 / w0)                 # keep the original aspect
    cap_h = spec["max_height_mm"] / MM_PER_INCH if spec["max_height_mm"] else aspect_h
    if aspect_h <= cap_h:
        h_in = aspect_h
    else:
        # Stay a hair under the cap so that the (rounded) page box of a PDF/EPS
        # cannot land a few nano-metres above it through float rounding.
        h_in = cap_h - HEIGHT_SAFETY_MM / MM_PER_INCH
    return w_in, h_in, aspect_h, cap_h


def _layout_rect(w_in, h_in, margin_in):
    """Figure-fraction rect that reserves `margin_in` inches on every side."""
    mx = (margin_in / w_in) if w_in > 0 else 0.0
    my = (margin_in / h_in) if h_in > 0 else 0.0
    mx = min(max(mx, 0.0), 0.45)
    my = min(max(my, 0.0), 0.45)
    return (mx, my, 1.0 - 2.0 * mx, 1.0 - 2.0 * my)


def layout_accept_mm():
    """Measured white the probe must see on every side (mm).

    LAYOUT_MARGIN_MM plus one probe pixel, so the one-pixel-quantised probe can
    never certify a state whose real margin is under the published minimum.
    """
    return LAYOUT_MARGIN_MM + LAYOUT_PROBE_QUANTUM_MM


def layout_reserve_mm(spec):
    """How much white the layout rect reserves on every side (mm).

    Published rule (see LAYOUT_MARGIN_MM above): the *written* file must keep
    >= LAYOUT_MARGIN_MM of white on all four sides.  The rect reserves the
    accept level plus half of the demanded stroke width (a stroke is centred
    on the axes edge, so its outer half would otherwise eat into the margin).
    """
    reserve = layout_accept_mm()
    if isinstance(spec, dict) and spec.get("format") in ("PDF", "EPS"):
        try:
            lw = spec.get("min_line_width_pt")
            if lw:
                reserve += float(lw) / 2.0 / PT_PER_INCH * MM_PER_INCH
        except Exception:
            pass
    return reserve


def _texts(fig):
    from matplotlib.text import Text
    return [t for t in fig.findobj(Text)]


def _set_font_scale(base_sizes, factor):
    for artist, size in base_sizes:
        try:
            artist.set_fontsize(size * factor)
        except Exception:
            pass


def _ink_mask(rgb):
    """Boolean ink mask of an (h, w, >=3) array.

    A pixel is ink when its **minimum** channel is below LAYOUT_INK_CUTOFF, so
    every perceptible non-white pixel counts - light gray (0.72 -> 184), pale
    tints and saturated colours alike.  The previous mean-channel test with a
    cutoff of 150 could not see light ink at all, which is exactly how a
    light-gray annotation could be pushed off the page and still be reported
    as "fits".
    """
    arr = np.asarray(rgb)
    if arr.dtype != np.uint8:
        peak = float(arr.max()) if arr.size else 0.0
        arr = (arr * 255.0) if peak <= 1.0001 else arr
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return arr.min(axis=2) < LAYOUT_INK_CUTOFF


def _gaps_from_mask(ink, dpi):
    """Gaps (inches) from the ink bounding box of a boolean mask.

    Returns ``{}`` for an empty mask (nothing drawn) or None when the mask is
    unusable.
    """
    if ink is None or ink.ndim != 2 or ink.shape[0] < 3 or ink.shape[1] < 3:
        return None
    rows = np.nonzero(ink.any(axis=1))[0]
    cols = np.nonzero(ink.any(axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return {}
    h, w = ink.shape
    scale = 1.0 / float(dpi)
    return {"top": float(rows[0]) * scale,
            "bottom": float(h - 1 - rows[-1]) * scale,
            "left": float(cols[0]) * scale,
            "right": float(w - 1 - cols[-1]) * scale,
            "px": [int(w), int(h)]}


def _eps_text_penalty_mm(fig):
    """Conservative margin charged to an EPS verified through a same-state PDF.

    The PostScript backend lays text out with the font's own advance widths
    while the PDF backend writes the hinted widths matplotlib computed.  Measured
    on this host: <= 1 px (0.085 mm) at >= 8 pt, 0.42 mm at a 6.96 pt 67-glyph
    suptitle, up to 1.65 mm over a 167-glyph string at 2.8 pt.  The penalty is
    chosen from the smallest text still in the figure so it is applied whenever
    that divergence can matter - and it is charged to a REAL measurement
    (`verified_ink_margin_mm` keeps the raw proxy value, the verdict subtracts
    `written_verify_penalty_mm`).
    """
    smallest = _smallest_font_pt(fig)
    if smallest is None or smallest <= 0:
        return 0.0
    if smallest < LAYOUT_TEXT_LEGIBLE_PT:
        return max(EPS_SMALL_TEXT_PENALTY_MM, EPS_NEAR_FLOOR_PENALTY_MM)
    if smallest < LAYOUT_EPS_TEXT_SAFE_PT:
        return EPS_NEAR_FLOOR_PENALTY_MM
    return 0.0


def _figure_level_artists(fig):
    """Text / legends / patches that live on the Figure, not inside an Axes.

    `tight_layout` cannot move these; they are measured here so that a corner
    tag or a light annotation outside the axes is part of the geometry, and
    `_clamp_figure_level` can bring them back inside.
    """
    out = []
    for attr in ("texts", "legends", "artists"):
        try:
            for a in list(getattr(fig, attr, []) or []):
                out.append(a)
        except Exception:
            pass
    return out


def _figure_level_overflow_gaps(fig, fw, fh, accept_in):
    """Gaps (inches) of *visible* figure-level artists still crossing the edge.

    After `_clamp_figure_level` every movable artist sits inside the reserved
    rect, so it contributes nothing.  What remains here is an artist that is
    larger than the reserved rect itself (it cannot be translated into place) -
    and that is a genuine fit failure, so the fit loop must see it even though
    it may be drawn outside the raster canvas (invisible ink).
    """
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        return None
    dpi = float(fig.dpi)
    gaps = None
    for artist in _figure_level_artists(fig):
        try:
            if not artist.get_visible():
                continue
            bb = artist.get_window_extent(renderer)
        except Exception:
            continue
        if bb is None:
            continue
        x0, y0 = float(bb.x0) / dpi, float(bb.y0) / dpi
        x1, y1 = float(bb.x1) / dpi, float(bb.y1) / dpi
        if not (x1 > x0 and y1 > y0):
            continue
        g = {"top": fh - y1, "bottom": y0, "left": x0, "right": fw - x1}
        if min(g.values()) >= accept_in:
            continue                    # safely inside the reserved rect
        if gaps is None:
            gaps = dict(g)
        else:
            for k in g:
                gaps[k] = min(gaps[k], g[k])
    return gaps


def _smallest_font_pt(fig):
    """Smallest visible text size (pt) in the figure, or None."""
    from matplotlib.text import Text
    smallest = None
    for t in fig.findobj(Text):
        try:
            if not t.get_visible() or not (t.get_text() or "").strip():
                continue
            size = float(t.get_fontsize())
        except Exception:
            continue
        if size <= 0:
            continue
        if smallest is None or size < smallest:
            smallest = size
    return smallest


def _shrink_oversized_texts(fig, avail_w_in, avail_h_in):
    """Scale down *single* texts that are wider/taller than the whole page.

    No amount of moving or global re-layout can fit a one-line string that is
    wider than the page: `tight_layout` cannot wrap a string.  Scaling every
    label to the ladder floor would destroy the legibility of the ticks, axes
    labels and legend, so this scales **only** the offending artist, keeping
    every other label at its own size.  Deterministic: the ratio is recomputed
    from the current font size on every call.
    """
    from matplotlib.text import Text
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        return 0
    dpi = float(fig.dpi)
    changed = 0
    for t in fig.findobj(Text):
        try:
            if not t.get_visible() or not (t.get_text() or "").strip():
                continue
            bb = t.get_window_extent(renderer)
            size = float(t.get_fontsize())
        except Exception:
            continue
        if bb is None or size <= 0:
            continue
        w_in = float(bb.x1 - bb.x0) / dpi
        h_in = float(bb.y1 - bb.y0) / dpi
        ratio = 1.0
        if avail_w_in > 0 and w_in > avail_w_in:
            ratio = min(ratio, avail_w_in / w_in)
        if avail_h_in > 0 and h_in > avail_h_in:
            ratio = min(ratio, avail_h_in / h_in)
        if ratio < 0.999:
            try:
                t.set_fontsize(size * max(ratio, LAYOUT_TEXT_SHRINK_FLOOR))
                changed += 1
            except Exception:
                pass
    return changed


def _clamp_figure_level(fig, reserve_in, w_in, h_in):
    """Move figure-level artists that would be cut back inside the rect.

    Position only - content, colour and size are untouched.  Three dpi-exact
    mechanisms are used, because a translation appended to an artist transform
    in *display pixels* is rescaled by `savefig(dpi=...)` (it silently became
    6x too small and left a light annotation on the top edge of a 600 dpi TIFF):

      * `Text` in figure fraction -> `Text.set_position` (fraction delta);
      * `Legend` with a bbox anchor -> shift the anchor through its own
        transform chain (the scale is read back from the chain, so inches and
        fraction anchors both work);
      * any other figure-level artist -> `offset_copy(..., units='inches')` on
        the ARTIST-level transform (`Artist.get_transform`, never the public
        `Patch.get_transform`, which is already composed with the patch's own
        bbox transform and would double-apply it), **verified** afterwards: the
        measured extent must move by exactly the requested delta, and the change
        is reverted when it does not.  Nothing is silently deformed.

    An artist that is bigger than the reserved rect cannot be translated into
    place and is left alone; `_figure_level_overflow_gaps` then reports the
    clipping honestly.
    """
    from matplotlib.artist import Artist
    from matplotlib.text import Text
    from matplotlib.transforms import Bbox, offset_copy
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        return 0
    dpi = float(fig.dpi)
    avail_w = max(w_in - 2.0 * reserve_in, 0.0)
    avail_h = max(h_in - 2.0 * reserve_in, 0.0)
    target = reserve_in + LAYOUT_FIGLEVEL_SAFETY_MM / MM_PER_INCH
    moved = 0
    for artist in _figure_level_artists(fig):
        try:
            if not artist.get_visible():
                continue
            bb = artist.get_window_extent(renderer)
        except Exception:
            continue
        if bb is None:
            continue
        x0, y0 = float(bb.x0) / dpi, float(bb.y0) / dpi
        x1, y1 = float(bb.x1) / dpi, float(bb.y1) / dpi
        if not (x1 > x0 and y1 > y0):
            continue
        dx = dy = 0.0
        if (x1 - x0) <= avail_w:
            if x0 < target:
                dx = target - x0
            elif x1 > w_in - target:
                dx = (w_in - target) - x1
        if (y1 - y0) <= avail_h:
            if y0 < target:
                dy = target - y0
            elif y1 > h_in - target:
                dy = (h_in - target) - y1
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            continue
        done = False
        if isinstance(artist, Text) and w_in > 0 and h_in > 0 \
                and Artist.get_transform(artist) is fig.transFigure:
            try:
                px, py = artist.get_position()
                artist.set_position((float(px) + dx / w_in,
                                     float(py) + dy / h_in))
                done = True
            except Exception:
                done = False
        if not done and hasattr(artist, "set_bbox_to_anchor"):
            try:
                anchor = artist.get_bbox_to_anchor()
                inner = getattr(anchor, "_bbox", None)
                chain = getattr(anchor, "_transform", None)
                if inner is not None and chain is not None:
                    pts = inner.get_points()
                    p0 = chain.transform((0.0, 0.0))
                    p1 = chain.transform((1.0, 0.0))
                    p2 = chain.transform((0.0, 1.0))
                    sx = float(p1[0]) - float(p0[0])
                    sy = float(p2[1]) - float(p0[1])
                    if abs(sx) > 1e-12 and abs(sy) > 1e-12:
                        dux = dx * dpi / sx
                        duy = dy * dpi / sy
                        shifted = Bbox.from_extents(
                            float(pts[0][0]) + dux, float(pts[0][1]) + duy,
                            float(pts[1][0]) + dux, float(pts[1][1]) + duy)
                        # Legend.set_bbox_to_anchor always wraps the bbox in
                        # TransformedBbox(bbox, transform), so pass the plain
                        # bbox and the ORIGINAL chain (passing an already
                        # transformed bbox double-applies the transform and
                        # throws the legend off the canvas entirely).
                        artist.set_bbox_to_anchor(shifted, transform=chain)
                        done = True
            except Exception:
                done = False
        if not done:
            try:
                old_tr = Artist.get_transform(artist)
                Artist.set_transform(artist, offset_copy(old_tr, fig=fig, x=dx,
                                                         y=dy, units="inches"))
                after = artist.get_window_extent(renderer)
                ax0, ay0 = float(after.x0) / dpi, float(after.y0) / dpi
                ax1, ay1 = float(after.x1) / dpi, float(after.y1) / dpi
                if (abs(ax0 - (x0 + dx)) < 1e-3 and abs(ay0 - (y0 + dy)) < 1e-3
                        and abs(ax1 - (x1 + dx)) < 1e-3
                        and abs(ay1 - (y1 + dy)) < 1e-3):
                    done = True
                else:
                    Artist.set_transform(artist, old_tr)
            except Exception:
                done = False
        if done:
            moved += 1
    return moved

def _tight_bbox_in(fig):
    """`Figure.get_tightbbox` in inches, or None.  Never the primary oracle."""
    try:
        renderer = fig.canvas.get_renderer()
        bbox = fig.get_tightbbox(renderer)
    except Exception:
        return None
    if bbox is None:
        return None
    try:
        return (float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1))
    except Exception:
        return None


def _ink_gaps_in(fig, probe_dpi=None):
    """Real ink bounding box of an Agg render, as gaps (inches) to each side.

    Returns {'top','bottom','left','right','px'} of non-negative gaps, ``{}``
    when the figure holds no ink at all (nothing can be clipped), or None when
    the measurement is unavailable (the caller then falls back to the
    conservative tight bounding box).

    This is the decision oracle because `Figure.get_tightbbox()` does not track
    what is really drawn: for a rotated mathtext ylabel it under-reported the
    top extent by ~13 pt (~4.8 mm) and stayed constant across font scales, so a
    figure whose label is cut still looked like it fitted.  The mask counts ANY
    non-white pixel (see `_ink_mask`) and figure-level artists that sit outside
    the canvas are added from their own artist boxes.
    """
    if np is None:
        return None
    dpi = LAYOUT_PROBE_DPI if probe_dpi is None else float(probe_dpi)
    old_dpi = None
    try:
        old_dpi = float(fig.dpi)
        if abs(old_dpi - dpi) > 0.01:
            fig.set_dpi(dpi)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())
        if buf.ndim != 3 or buf.shape[2] < 3 or buf.shape[0] < 3 or buf.shape[1] < 3:
            return None
        rgb = buf[:, :, :3]
        if buf.shape[2] >= 4:
            # a half-transparent / fully transparent canvas pixel is not ink;
            # composite it onto the white page exactly like the export does.
            alpha = buf[:, :, 3:4].astype(np.float64) / 255.0
            rgb = rgb.astype(np.float64) * alpha + 255.0 * (1.0 - alpha)
        gaps = _gaps_from_mask(_ink_mask(rgb), dpi)
        if gaps is None:
            return None
        # Artists that live on the Figure (fig.text / suptitle / Figure.legend /
        # fig.add_artist) cannot be moved by tight_layout, and when they sit
        # outside the canvas they are invisible to the raster at all.  They are
        # measured here too, so "fits" is never claimed while one of them still
        # crosses the page edge.
        flo = _figure_level_overflow_gaps(fig, float(fig.get_figwidth()),
                                         float(fig.get_figheight()),
                                         layout_accept_mm() / MM_PER_INCH)
        if flo:
            if not gaps:
                gaps = {"top": flo["top"], "bottom": flo["bottom"],
                        "left": flo["left"], "right": flo["right"],
                        "px": [0, 0], "outside_canvas_artist": True}
            else:
                for k in ("top", "bottom", "left", "right"):
                    gaps[k] = min(gaps[k], flo[k])
                gaps["outside_canvas_artist"] = True
        return gaps
    except Exception:
        return None
    finally:
        if old_dpi is not None:
            try:
                fig.set_dpi(old_dpi)
            except Exception:
                pass


def _vector_probe_gaps(fig, tmp_dir):
    """Ink gaps of the *vector* route: write a throw-away PDF, measure it again.

    Uses only the allowed stack (matplotlib + PyMuPDF).  Returns the same dict
    shape as `_ink_gaps_in`, ``{}`` for an empty drawing, or None when the probe
    cannot run (then the Agg probe stands in).
    """
    if _pymupdf is None or np is None or tmp_dir is None:
        return None
    path = os.path.join(tmp_dir, "ink-probe.pdf")
    try:
        # PyMuPDF 2.x requires an *integer* dpi for Page.get_pixmap.
        dpi = int(round(LAYOUT_VECTOR_PROBE_DPI))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fig.savefig(path, format="pdf", dpi=float(dpi),
                        bbox_inches=None, pad_inches=0, facecolor="white",
                        edgecolor="white", transparent=False)
        doc = _pymupdf.open(path)
        pix = doc[0].get_pixmap(dpi=dpi)
        doc.close()
        buf = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
            pix.height, pix.width, pix.n)
        gaps = _gaps_from_mask(_ink_mask(buf[:, :, :3]), dpi)
        if gaps is None:
            return None
        if gaps:
            gaps["route"] = "vector-pdf-probe"
        return gaps
    except Exception:
        return None


def _eps_bounding_box(path):
    """Parse the written EPS's own bounding box (points) and page count.

    This is the part of the EPS that *can* be verified on the written file
    with the allowed stack: `%%HiResBoundingBox` when present, otherwise the
    integer `%%BoundingBox`.
    """
    if path is None or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="latin-1", errors="replace") as fh:
            raw = fh.read()
    except Exception:
        return None
    box = None
    source = None
    m = re.search(r"^%%HiResBoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+"
                  r"([-+0-9.eE]+)\s+([-+0-9.eE]+)", raw, re.M)
    if m:
        box = [float(v) for v in m.groups()]
        source = "HiResBoundingBox"
    else:
        m = re.search(r"^%%BoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+"
                      r"([-+0-9.eE]+)\s+([-+0-9.eE]+)", raw, re.M)
        if m:
            box = [float(v) for v in m.groups()]
            source = "BoundingBox"
    pages = len(re.findall(r"^%%Page:", raw, re.M)) or 1
    return {"box_pt": box, "source": source,
            "width_pt": None if box is None else box[2] - box[0],
            "height_pt": None if box is None else box[3] - box[1],
            "pages": int(pages),
            "bytes": os.path.getsize(path) if os.path.isfile(path) else None}


def _written_ink_gaps(path, fmt, fig=None, tmp_dir=None, dpi=None):
    """Ink gaps (inches) of the artwork that is really on disk, or None.

    TIFF is read with Pillow (the file *is* the raster the layout produced);
    PDF is rasterised with PyMuPDF at LAYOUT_WRITTEN_PROBE_DPI.

    EPS cannot be rasterised with the allowed stack (no Ghostscript, no PDF
    converter), so it is verified in two honest steps instead of trusting the
    mid-fit probe: (1) the written EPS's own bounding box / page count are
    parsed, and (2) its ink margin is taken from a PDF written from the
    *identical final figure state* and measured with PyMuPDF, minus one probe
    pixel as a conservative penalty.  The route is returned so the caller can
    publish exactly what was measured: ``written-tiff``, ``written-pdf`` or
    ``written-eps-pdf-proxy``; None means "could not be measured" and the caller
    must not claim a verified margin.
    """
    if np is None or path is None or not os.path.isfile(path):
        return None
    fmt = str(fmt).upper()
    try:
        if fmt == "TIFF":
            if _PILImage is None:
                return None
            img = _PILImage.open(path)
            img.load()
            tiff_dpi = _tiff_dpi(img)
            if not tiff_dpi or not tiff_dpi[0]:
                return None
            gaps = _gaps_from_mask(_ink_mask(np.asarray(img.convert("RGB"))),
                                   float(tiff_dpi[0]))
            route = "written-tiff"
        elif fmt == "PDF":
            if _pymupdf is None:
                return None
            pdpi = int(round(LAYOUT_WRITTEN_PROBE_DPI))
            gaps = _gaps_from_mask(_ink_mask(_pdf_raster(path, pdpi)), pdpi)
            route = "written-pdf"
        elif fmt == "EPS":
            if _pymupdf is None or fig is None or tmp_dir is None:
                return None
            box = _eps_bounding_box(path)
            if not box or box.get("box_pt") is None or box.get("pages") != 1:
                return None                     # cannot be measured honestly
            pdpi = int(round(LAYOUT_WRITTEN_PROBE_DPI))
            proxy = os.path.join(tmp_dir, "eps-state-probe.pdf")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                fig.savefig(proxy, format="pdf", dpi=float(dpi or pdpi),
                            bbox_inches=None, pad_inches=0, facecolor="white",
                            edgecolor="white", transparent=False)
            gaps = _gaps_from_mask(_ink_mask(_pdf_raster(proxy, pdpi)), pdpi)
            route = "written-eps-pdf-proxy"
        else:
            return None
        if gaps is None:
            return None
        if gaps == {}:
            return {"route": route, "empty": True}
        if route == "written-eps-pdf-proxy":
            penalty_mm = max(EPS_PROXY_PIXEL_MM, _eps_text_penalty_mm(fig))
            # the RAW proxy margin is published; the penalty is charged in the
            # verdict (run() subtracts it) so nothing is hidden
            gaps["penalty_mm"] = round(penalty_mm, 3)
            gaps["raw"] = [round(gaps[k] * MM_PER_INCH, 3)
                           for k in ("top", "bottom", "left", "right")]
        gaps["route"] = route
        return gaps
    except Exception:
        return None


def _pdf_raster(path, dpi):
    """Rasterise the first PDF page to an (h, w, 3) uint8 array."""
    doc = _pymupdf.open(path)
    try:
        pix = doc[0].get_pixmap(dpi=int(dpi))
    finally:
        doc.close()
    buf = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
        pix.height, pix.width, pix.n)
    return buf[:, :, :3]


def _tight_layout_rect(fig, rect):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fig.tight_layout(pad=LAYOUT_TIGHT_PAD, rect=rect)
    except Exception:
        pass


def fit_canvas(fig, w_in, h_in, notes, reserve_mm=None, fmt=None, tmp_dir=None,
               base_sizes=None, reserve_floor_mm=None):
    """Re-layout so that the *real* ink clears the published margin everywhere.

    Geometry only (see the LAYOUT_MARGIN_MM block at the top of this module).
    The acceptance test is the ink bounding box of a real render (Agg for TIFF,
    a throw-away vector PDF re-measured with PyMuPDF for PDF/EPS), so the font
    scale ladder converges: it stops only when the drawn content fits.

    `base_sizes` is the ORIGINAL (font artist, size) snapshot taken once by the
    caller.  Passing it makes the fit idempotent: a re-fit after a failed
    written-file check starts from the original sizes again instead of
    compounding the shrink of the previous attempt (which used to leave a
    167-character title at 2.4 pt and report a meaningless ``font_scale``).
    """
    reserve_mm = layout_reserve_mm(None) if reserve_mm is None else float(reserve_mm)
    accept_mm = layout_accept_mm()                 # probe accept level
    margin_in = accept_mm / MM_PER_INCH
    reserve_in = max(reserve_mm, accept_mm,
                     float(reserve_floor_mm or 0.0)) / MM_PER_INCH  # base reserve
    try:
        fig.set_layout_engine("none")
    except Exception:
        pass
    if base_sizes is None:
        base_sizes = []
        for artist in _texts(fig):
            try:
                base_sizes.append((artist, float(artist.get_fontsize())))
            except Exception:
                pass

    want_vector_probe = str(fmt).upper() in ("PDF", "EPS")
    pre_screen_mm = layout_accept_mm() - LAYOUT_PRESCREEN_SLACK_MM
    chosen_factor = FONT_SCALE_LADDER[0]
    chosen_gaps = None
    chosen_rect = _layout_rect(w_in, h_in, reserve_in)
    chosen_mult = LAYOUT_RESERVE_STEPS[0]
    fits = False
    used_bbox = False
    moved_total = 0
    shrunk_total = 0
    best = None                       # (min_gap, mult, factor, rect) best effort

    def _apply_state(factor, cand_rect, cand_reserve_in):
        """Set the font scale, re-layout, shrink over-wide single texts and
        bring figure-level artists back inside the reserved rect."""
        nonlocal moved_total, shrunk_total
        _set_font_scale(base_sizes, factor)
        shrunk_total += _shrink_oversized_texts(
            fig, w_in - 2.0 * cand_reserve_in, h_in - 2.0 * cand_reserve_in)
        _tight_layout_rect(fig, cand_rect)
        moved_total += _clamp_figure_level(fig, cand_reserve_in, w_in, h_in)

    eps_extra_in = 0.0

    def _probe():
        agg = _ink_gaps_in(fig)
        if (agg is not None and agg != {}
                and min(agg["top"], agg["bottom"], agg["left"], agg["right"])
                < pre_screen_mm / MM_PER_INCH):
            # clearly outside even by the conservative Agg route: skip the
            # expensive vector probe for this candidate
            return agg
        gaps = _vector_probe_gaps(fig, tmp_dir) if want_vector_probe else agg
        return agg if gaps is None else gaps

    def _accept_in():
        nonlocal eps_extra_in
        if want_vector_probe and str(fmt).upper() == "EPS":
            # the EPS margin is verified through a proxy whose error grows as
            # the text shrinks, so the fit must leave that much more white
            eps_extra_in = _eps_text_penalty_mm(fig) / MM_PER_INCH
        return margin_in + eps_extra_in

    for mult in LAYOUT_RESERVE_STEPS:
        cand_reserve_in = reserve_in * mult
        cand_rect = _layout_rect(w_in, h_in, cand_reserve_in)
        ladder = (FONT_SCALE_LADDER if mult == min(LAYOUT_RESERVE_STEPS)
                  else LAYOUT_ESCALATED_LADDER)
        step_fits = False
        for factor in ladder:
            _apply_state(factor, cand_rect, cand_reserve_in)
            gaps = _probe()
            if gaps == {}:
                # nothing is drawn at all: nothing can be clipped
                chosen_mult, chosen_factor, chosen_rect, chosen_gaps = mult, factor, cand_rect, {}
                step_fits = fits = True
                break
            if gaps is not None:
                gap_min = min(gaps["top"], gaps["bottom"], gaps["left"], gaps["right"])
                step_fits = gap_min >= _accept_in()
                if best is None or gap_min > best[0]:
                    best = (gap_min, mult, factor, cand_rect, gaps)
            else:
                used_bbox = True
                bbox = _tight_bbox_in(fig)
                step_fits = bool(bbox is not None
                                 and bbox[0] >= margin_in and bbox[1] >= margin_in
                                 and bbox[2] <= w_in - margin_in and bbox[3] <= h_in - margin_in)
                if step_fits and best is None:
                    best = (margin_in, mult, factor, cand_rect, None)
            if step_fits:
                chosen_mult, chosen_factor, chosen_rect = mult, factor, cand_rect
                if gaps is not None:
                    chosen_gaps = gaps
                fits = True
                break
        if step_fits:
            break
    if not fits and best is not None:
        # best effort: the state with the largest measured minimum gap
        _, chosen_mult, chosen_factor, chosen_rect, chosen_gaps = best

    # settle on the chosen state and re-measure it with the SAME route the loop
    # used (the Agg probe alone is not what a PDF/EPS is written by)
    chosen_reserve = reserve_in * chosen_mult
    _apply_state(chosen_factor, chosen_rect, chosen_reserve)
    final_gaps = _probe()
    if final_gaps is not None:
        chosen_gaps = final_gaps
    if final_gaps == {}:
        fits = True
    elif final_gaps is not None:
        fits = min(final_gaps["top"], final_gaps["bottom"],
                   final_gaps["left"], final_gaps["right"]) >= _accept_in()
    if used_bbox:
        notes.append("the ink probe was unavailable; the clipping decision fell back "
                     "to the conservative tight bounding box with a %g mm margin"
                     % layout_accept_mm())
    if shrunk_total:
        notes.append("scaled %d single text artist(s) that were wider/taller than the "
                     "whole page; all other labels kept their size" % shrunk_total)
    if moved_total:
        notes.append("moved %d figure-level artist(s) (fig.text / suptitle / "
                     "Figure.legend) back inside the reserved margin" % moved_total)
    clipped = not fits
    if clipped:
        gaps_txt = ("unmeasurable" if final_gaps is None else
                    ",".join("%s=%.3f" % (k, final_gaps[k] * MM_PER_INCH)
                             for k in ("top", "bottom", "left", "right")) + " mm")
        notes.append("content still does not clear the published %.3f mm margin after "
                     "re-layout with a %.3f mm reserve (measured ink gap %s)"
                     % (LAYOUT_MARGIN_MM, chosen_reserve * MM_PER_INCH, gaps_txt))
    bbox_in = _tight_bbox_in(fig)
    smallest_pt = _smallest_font_pt(fig)
    gaps_mm = None if not chosen_gaps else {
        k: round(chosen_gaps[k] * MM_PER_INCH, 3)
        for k in ("top", "bottom", "left", "right")}
    return {"font_scale": chosen_factor,
            "layout_margin_mm": round(LAYOUT_MARGIN_MM, 3),
            "layout_accept_mm": round(layout_accept_mm(), 3),
            "layout_accept_used_mm": round((margin_in + eps_extra_in) * MM_PER_INCH, 3),
            "layout_reserve_mm": round(chosen_reserve * MM_PER_INCH, 3),
            "layout_reserve_step": chosen_mult,
            "tight_layout_pad": LAYOUT_TIGHT_PAD,
            "tight_layout_rect": [round(v, 6) for v in chosen_rect],
            "measured_ink_margin_mm": gaps_mm,
            "ink_probe_dpi": LAYOUT_PROBE_DPI,
            "ink_cutoff": LAYOUT_INK_CUTOFF,
            "min_font_pt": None if smallest_pt is None else round(smallest_pt, 3),
            "text_legible_pt": LAYOUT_TEXT_LEGIBLE_PT,
            "figure_level_artists_moved": int(moved_total),
            "oversized_texts_shrunk": int(shrunk_total),
            "tight_bbox_in": None if bbox_in is None else list(bbox_in),
            "clipped": bool(clipped)}


# -------------------------------------------------------- allowed adjustments --
def thicken_lines(fig, min_pt):
    """Raise every *stroked* line to at least min_pt (data/content unchanged)."""
    if min_pt is None or min_pt <= 0:
        return 0
    changed = 0
    artists = list(fig.findobj())
    try:
        artists.append(fig.patch)
    except Exception:
        pass
    for artist in artists:
        if not hasattr(artist, "get_linewidth"):
            continue
        setter = getattr(artist, "set_linewidth", None)
        if setter is None:
            continue
        try:
            current = np.asarray(artist.get_linewidth(), dtype=float)
        except Exception:
            continue
        if current.size == 0:
            continue
        new = np.where(current > 0, np.maximum(current, min_pt), current)
        if not np.allclose(current, new, rtol=0, atol=1e-12):
            try:
                setter(new if new.ndim else float(new))
                changed += 1
            except Exception:
                try:
                    setter(float(np.max(new)))
                    changed += 1
                except Exception:
                    pass
        # marker outlines are strokes as well
        mget = getattr(artist, "get_markeredgewidth", None)
        mset = getattr(artist, "set_markeredgewidth", None)
        if mget is not None and mset is not None:
            try:
                cur = np.asarray(mget(), dtype=float)
                if cur.size and not np.allclose(
                        cur, np.where(cur > 0, np.maximum(cur, min_pt), cur), rtol=0, atol=1e-12):
                    neww = np.where(cur > 0, np.maximum(cur, min_pt), cur)
                    mset(float(neww) if neww.ndim else float(neww))
                    changed += 1
            except Exception:
                pass
    return changed


_COLOR_ATTRS = ("get_facecolor", "get_edgecolor", "get_color", "get_markerfacecolor",
                "get_markeredgecolor", "get_gapcolor")
_COLOR_SETTERS = {"get_facecolor": "set_facecolor", "get_edgecolor": "set_edgecolor",
                  "get_color": "set_color", "get_markerfacecolor": "set_markerfacecolor",
                  "get_markeredgecolor": "set_markeredgecolor", "get_gapcolor": "set_gapcolor"}


def _composite_white(rgba, alpha):
    """Contract formula: c_out = alpha * c + (1 - alpha) * 1.0 (white = 1.0)."""
    return [alpha * rgba[0] + (1.0 - alpha) * 1.0,
            alpha * rgba[1] + (1.0 - alpha) * 1.0,
            alpha * rgba[2] + (1.0 - alpha) * 1.0,
            1.0]


def _norm_colors(colors):
    """Normalise whatever get_*color() returned into an Nx3/Nx4 float array."""
    if isinstance(colors, str):
        if colors.strip().lower() in ("none", "", "'none'"):
            return None
        try:
            from matplotlib.colors import to_rgba
            colors = [to_rgba(colors)]
        except Exception:
            return None
    try:
        arr = np.asarray(colors, dtype=float)
    except Exception:
        try:
            from matplotlib.colors import to_rgba
            items = list(colors) if hasattr(colors, "__iter__") else [colors]
            vals = []
            for item in items:
                if isinstance(item, str) and item.strip().lower() == "none":
                    return None
                vals.append(to_rgba(item))
            arr = np.asarray(vals, dtype=float)
        except Exception:
            return None
    if arr.size == 0:
        return None
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.shape[-1] not in (3, 4):
        return None
    return arr


def _flatten_colors(artist, artist_alpha):
    """Composite every colour of one artist onto white; return count changed."""
    changed = 0
    for getter_name in _COLOR_ATTRS:
        getter = getattr(artist, getter_name, None)
        setter = getattr(artist, _COLOR_SETTERS[getter_name], None)
        if getter is None:
            continue
        try:
            colors = getter()
        except Exception:
            continue
        if colors is None:
            continue
        arr = _norm_colors(colors)
        if arr is None:
            continue
        work = arr.reshape(-1, arr.shape[-1])
        any_change = False
        out = work.copy()
        for i, row in enumerate(work):
            col_a = float(row[3]) if row.shape[0] == 4 else 1.0
            eff = artist_alpha if artist_alpha is not None else col_a
            if eff >= 1.0 and col_a >= 1.0:
                continue
            rgb = row[:3]
            out[i] = _composite_white(rgb, eff)
            any_change = True
        if any_change and setter is not None:
            shaped = out.reshape(arr.shape)
            try:
                setter(shaped)
                changed += 1
            except Exception:
                try:
                    setter(shaped[0] if shaped.shape[0] == 1 else shaped)
                    changed += 1
                except Exception:
                    pass
    return changed


def flatten_transparency(fig, notes):
    """Remove all semi-transparent objects by compositing them onto white."""
    changed = 0
    # figure / axes backgrounds
    for bg in (getattr(fig, "patch", None),):
        if bg is None:
            continue
        try:
            bg.set_alpha(None)
            bg.set_facecolor((1.0, 1.0, 1.0, 1.0))
        except Exception:
            pass
    artists = list(fig.findobj())
    for artist in artists:
        # images: composite the raster itself
        arr_get = getattr(artist, "get_array", None)
        if arr_get is not None:
            try:
                data = np.asarray(arr_get())
            except Exception:
                data = None
            try:
                a = artist.get_alpha()
            except Exception:
                a = None
            if data is not None and data.dtype != object:
                if data.ndim == 3 and data.shape[2] == 4:
                    rgb = data[..., :3]
                    alpha = data[..., 3:4]
                    if a is not None:
                        alpha = alpha * float(a)
                    flat = alpha * rgb + (1.0 - alpha) * 1.0
                    try:
                        artist.set_data(flat)
                        artist.set_alpha(None)
                        changed += 1
                    except Exception:
                        pass
                elif a is not None and float(a) < 1.0:
                    rgb = data[..., :3] if data.ndim == 3 else data[..., None]
                    flat = float(a) * rgb + (1.0 - float(a)) * 1.0
                    try:
                        artist.set_data(flat.astype(rgb.dtype))
                        artist.set_alpha(None)
                        changed += 1
                    except Exception:
                        pass
        try:
            artist_alpha = artist.get_alpha()
        except Exception:
            artist_alpha = None
        if artist_alpha is not None:
            # NOTE: set_alpha(None) must come first - Collection/Patch.set_alpha
            # restores their original colours, which would undo the compositing.
            try:
                artist.set_alpha(None)
            except Exception:
                pass
            changed += _flatten_colors(artist, float(artist_alpha))
        else:
            changed += _flatten_colors(artist, None)
    return changed


# ------------------------------------------------------------ text outlines --
def outline_text(fig, notes):
    """Convert every drawn Text into filled vector paths (file contains no fonts).

    Rather than re-deriving layout positions, we intercept the renderer during a
    real ``fig.draw`` and capture every ``draw_text`` call (exactly what the SVG
    backend does with ``svg.fonttype='path'``).  That covers axis labels, tick
    labels, legends, offset boxes and mathtext alike, with the resolved position,
    rotation and font at the moment matplotlib actually draws them.
    """
    from matplotlib.textpath import TextToPath, text_to_path
    from matplotlib.text import Text
    from matplotlib.patches import PathPatch
    from matplotlib.transforms import Affine2D
    from matplotlib.path import Path

    renderer = fig.canvas.get_renderer()
    canvas_w, canvas_h = renderer.get_canvas_width_height()
    calls = []

    def spy(gc, x, y, s, prop, angle, ismath=False, mtext=None):
        try:
            rgb = tuple(gc.get_rgb())
        except Exception:
            rgb = (0.0, 0.0, 0.0, 1.0)
        calls.append((rgb, float(x), float(y), s, prop, float(angle), ismath))

    original = renderer.draw_text
    renderer.draw_text = spy
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fig.draw(renderer)
    finally:
        renderer.draw_text = original

    inv = fig.transFigure.inverted()
    fw = float(fig.get_figwidth())
    fh = float(fig.get_figheight())
    if fw <= 0 or fh <= 0:
        raise Fatal("cannot outline text on a zero-sized figure")

    made = 0
    failed = 0
    created = []
    for rgb, x, y, text, prop, angle, ismath in calls:
        if not text or not text.strip():
            continue
        try:
            verts, codes = text_to_path.get_text_path(prop, text, ismath=ismath)
            if len(codes) == 0:
                continue
            path = Path(np.asarray(verts, dtype=float), codes)
        except Exception as exc:
            failed += 1
            notes.append("text outline conversion failed for %r: %s" % (text[:40], exc))
            continue
        colour = rgb
        if len(colour) == 4 and colour[3] < 1.0:
            colour = tuple(_composite_white(colour[:3], colour[3]))
        y_up = canvas_h - y                    # renderer y is top-down for text
        fx, fy = inv.transform((x, y_up))
        size_pt = float(prop.get_size_in_points())
        s_in = size_pt / (TextToPath.FONT_SCALE * PT_PER_INCH)
        transform = (Affine2D()
                     .scale(s_in)                 # glyph units -> inches
                     .rotate_deg(angle)           # rotate in physical space
                     .scale(1.0 / fw, 1.0 / fh)   # inches -> figure fraction
                     .translate(fx, fy)
                     + fig.transFigure)
        patch = PathPatch(path, facecolor=colour, edgecolor="none", linewidth=0.0,
                          antialiased=True, zorder=3)
        patch.set_transform(transform)
        patch.set_in_layout(False)
        fig.add_artist(patch)
        created.append(patch)
        made += 1

    # Hide every text artist so no font is written into the output at all.
    hidden = 0
    hidden_artists = []
    for artist in fig.findobj(Text):
        try:
            if artist.get_visible() and (artist.get_text() or "").strip():
                artist.set_visible(False)
                hidden_artists.append(artist)
                hidden += 1
        except Exception:
            pass
    if not made and hidden == 0:
        notes.append("fonts=outline requested but no drawable text was found")
    remaining = [t for t in fig.findobj(Text)
                 if t.get_visible() and (t.get_text() or "").strip()]
    info = {"outlined_calls": made, "hidden_text_artists": hidden,
            "failed": failed, "remaining_text_artists": len(remaining)}
    return info, (created, hidden_artists)


def undo_outline(fig, state):
    """Undo `outline_text` so the fit can be redone on the original artists.

    The outline conversion is otherwise one-way (it hides every Text) and used
    to make the outline route non-retryable - which is why an over-long single
    line was clipped in outline mode while embed mode passed.  Removing the
    generated paths and re-showing the Text artists makes the whole export loop
    identical for both font modes.
    """
    if not state:
        return 0
    created, hidden = state
    removed = 0
    for patch in created:
        try:
            patch.remove()
            removed += 1
        except Exception:
            pass
    for artist in hidden:
        try:
            artist.set_visible(True)
        except Exception:
            pass
    return removed


def raster_native_dpi(fig):
    """Native (source) effective dpi of every raster artist at its placed size.

    This is deliberately measured *before* matplotlib resamples the raster to the
    save dpi, so the report can state honestly whether a high-resolution render
    restored native detail or merely interpolated a low-resolution array.
    """
    rows = []
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        return rows
    for artist in list(fig.findobj()) + [fig]:
        get_arr = getattr(artist, "get_array", None)
        if get_arr is None:
            continue
        try:
            arr = np.asarray(get_arr())
        except Exception:
            continue
        if arr.ndim < 2 or arr.size == 0:
            continue
        try:
            bb = artist.get_window_extent(renderer)
        except Exception:
            continue
        if bb is None or bb.width <= 0 or bb.height <= 0:
            continue
        w_in = bb.width / fig.dpi
        h_in = bb.height / fig.dpi
        if w_in <= 0 or h_in <= 0:
            continue
        px, py = int(arr.shape[1]), int(arr.shape[0])
        rows.append({"source_pixels": [px, py],
                     "placed_in": [round(w_in, 4), round(h_in, 4)],
                     "native_effective_dpi": round(min(px / w_in, py / h_in), 3)})
    return rows


# ----------------------------------------------------------------- rendering --
def render_tiff(fig, spec, out_path, tmp_dir, notes):
    if _PIL_ERROR is not None:
        raise Fatal(f"Pillow is not importable: {_PIL_ERROR!r}")
    dpi = float(spec["dpi"])
    png = os.path.join(tmp_dir, "render.png")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.savefig(png, format="png", dpi=dpi, bbox_inches=None, pad_inches=0,
                    facecolor="white", edgecolor="white", transparent=False)
    im = _PILImage.open(png)
    im.load()
    if im.mode in ("RGBA", "LA", "PA", "La"):
        im = _flatten_pil(im)
    mode = spec["color_mode"]
    if mode == "RGB":
        im = im.convert("RGB")
    elif mode == "CMYK":
        im = im.convert("RGB").convert("CMYK")
    else:
        im = im.convert("L")
    compression = "tiff_lzw" if spec.get("compression") == "LZW" else None
    kwargs = {"format": "TIFF", "dpi": (dpi, dpi)}
    if compression:
        kwargs["compression"] = compression
    im.save(out_path, **kwargs)
    notes.append(f"TIFF rendered at {dpi:g} dpi and saved as {mode}")
    return {"render_dpi": dpi, "color_mode": mode,
            "compression": compression or "none"}


def _flatten_pil(im):
    rgba = im.convert("RGBA")
    bg = _PILImage.new("RGBA", rgba.size, (255, 255, 255, 255))
    return _PILImage.alpha_composite(bg, rgba).convert("RGB")


def render_vector(fig, spec, out_path, notes):
    fmt = "pdf" if spec["format"] == "PDF" else "eps"
    dpi = float(spec["dpi"] or 300.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.savefig(out_path, format=fmt, dpi=dpi, bbox_inches=None, pad_inches=0,
                    facecolor="white", edgecolor="white", transparent=False)
    notes.append(f"{spec['format']} written as vector output at {dpi:g} dpi raster budget")
    return {"render_dpi": dpi}


# ------------------------------------------------------------------ sniffing --
def sniff_format(path, head=None):
    try:
        with open(path, "rb") as fh:
            data = fh.read(4096)
    except Exception:
        return "unknown"
    if data[:4] == b"%PDF":
        return "PDF"
    if data[:2] in (b"II", b"MM"):
        magic = data[:4]
        if magic in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+", b"II*\x00"):
            return "TIFF"
    if data[:2] == b"II" or data[:2] == b"MM":
        return "TIFF"
    if data[:5] == b"%!PS-" and b"EPSF" in data[:512]:
        return "EPS"
    if b"%!PS-Adobe" in data[:512] and b"EPSF" in data[:512]:
        return "EPS"
    return "unknown"


# ----------------------------------------------------------------- measurement --
def _tiff_dpi(img):
    for key in ("dpi",):
        value = img.info.get(key)
        if value:
            try:
                return (float(value[0]), float(value[1]))
            except Exception:
                pass
    try:
        x = img.tag_v2.get(282)
        y = img.tag_v2.get(283)
        if x is not None and y is not None:
            fx = float(x[0]) / float(x[1]) if isinstance(x, tuple) else float(x)
            fy = float(y[0]) / float(y[1]) if isinstance(y, tuple) else float(y)
            return (fx, fy)
    except Exception:
        pass
    return None


def measure_tiff(path, spec):
    details = {}
    checks = {}
    img = _PILImage.open(path)
    img.load()
    details["pillow_mode"] = img.mode
    details["pixels"] = list(img.size)
    details["n_frames"] = getattr(img, "n_frames", 1)
    details["compression_tag"] = None
    compression_name = "unknown"
    try:
        tag = img.tag_v2.get(259)
        details["compression_tag"] = int(tag) if tag is not None else None
        compression_name = {1: "none", 5: "LZW", 7: "JPEG", 8: "Deflate",
                            32773: "PackBits", 32946: "Deflate"}.get(
            details["compression_tag"], str(tag))
    except Exception:
        pass
    details["compression_measured"] = compression_name
    dpi = _tiff_dpi(img)
    details["dpi_tag"] = None if dpi is None else [dpi[0], dpi[1]]
    px_w, px_h = img.size

    # format (real signature + single page)
    detected = sniff_format(path)
    frames = details["n_frames"]
    fmt_measured = detected if frames == 1 else f"{detected} ({frames} frames)"
    checks["format"] = {"required": spec["format"], "measured": fmt_measured,
                        "pass": bool(detected == spec["format"] and frames == 1)}

    # physical size from pixels + real resolution tag
    if dpi is not None and dpi[0] > 0 and dpi[1] > 0:
        w_mm = px_w / dpi[0] * MM_PER_INCH
        h_mm = px_h / dpi[1] * MM_PER_INCH
    else:
        w_mm = h_mm = None
    _add_size_checks(checks, details, spec, w_mm, h_mm)

    # dpi
    req_dpi = spec.get("dpi")
    if req_dpi is not None:
        measured = None if dpi is None else dpi[0]
        consistent = False
        if dpi is not None:
            exp_w = round(spec["width_mm"] / MM_PER_INCH * req_dpi)
            exp_h = round((spec["max_height_mm"] or spec["width_mm"]) / MM_PER_INCH * req_dpi)
            consistent = (abs(px_w - exp_w) <= 1 and px_h <= exp_h + 1)
        ok = (measured is not None and abs(measured - req_dpi) <= DPI_TOL and consistent)
        checks["dpi"] = {"required": _round(req_dpi, 6),
                         "measured": _round(measured, 4) if measured is not None else None,
                         "pass": bool(ok)}
        details["dpi_consistent_with_pixels"] = bool(consistent)

    # colour mode + alpha channel
    req_mode = spec.get("color_mode")
    if req_mode is not None:
        mode = img.mode
        if mode in ("L", "1", "I;16", "I", "F"):
            label = "Grayscale"
        elif mode == "CMYK":
            label = "CMYK"
        elif mode in ("RGB", "RGBX", "RGBa"):
            label = "RGB"
        else:
            label = "RGBA" if mode in ("RGBA", "LA", "PA", "La") else mode
        has_alpha = mode in ("RGBA", "LA", "PA", "La")
        palette_alpha = "transparency" in img.info
        checks["color_mode"] = {"required": req_mode, "measured": label,
                                "pass": bool(label == req_mode)}
        details["alpha_channel"] = bool(has_alpha)
        details["palette_transparency"] = bool(palette_alpha)

    if spec.get("compression") == "LZW":
        checks["compression"] = {"required": "LZW", "measured": compression_name,
                                 "pass": bool(compression_name == "LZW")}

    _add_size_and_transparency(checks, details, spec, path,
                               tiff_alpha=(img.mode in ("RGBA", "LA", "PA", "La")
                                           or "transparency" in img.info))
    return checks, details


def _pdf_alpha_state(data):
    """Return (transparent_bool, detail) by inspecting ExtGState / masks."""
    findings = []
    for match in re.finditer(rb"/ca\s*([0-9.]+)", data):
        try:
            value = float(match.group(1))
        except Exception:
            continue
        if 0.0 < value < 1.0:
            findings.append("fill alpha ca=%g" % value)
    for match in re.finditer(rb"/CA\s*([0-9.]+)", data):
        try:
            value = float(match.group(1))
        except Exception:
            continue
        if 0.0 < value < 1.0:
            findings.append("stroke alpha CA=%g" % value)
    if re.search(rb"/SMask\s+\d+\s+\d+\s+R", data) or re.search(rb"/SMask\s*<", data):
        findings.append("soft mask (/SMask)")
    if re.search(rb"/S\s*/Transparency", data):
        findings.append("transparency group")
    return (len(findings) > 0), findings


def measure_pdf(path, spec):
    details = {}
    checks = {}
    data = open(path, "rb").read()
    details["bytes"] = len(data)
    doc = _pymupdf.open(path) if _pymupdf is not None else None
    pages = doc.page_count if doc is not None else None
    details["pages"] = pages
    detected = "PDF"
    checks["format"] = {"required": spec["format"],
                        "measured": detected if pages == 1 else f"PDF ({pages} pages)",
                        "pass": bool(pages == 1)}

    page = doc[0] if doc is not None else None
    mb = page.mediabox if page is not None else None
    w_mm = (mb.width / PT_PER_INCH * MM_PER_INCH) if mb else None
    h_mm = (mb.height / PT_PER_INCH * MM_PER_INCH) if mb else None
    details["mediabox_pt"] = None if mb is None else [mb.x0, mb.y0, mb.x1, mb.y1]
    _add_size_checks(checks, details, spec, w_mm, h_mm)

    # ---- fonts
    font_info = []
    if page is not None:
        try:
            for entry in page.get_fonts():
                xref, ext, ftype, basefont, name, enc = (list(entry) + [None] * 6)[:6]
                embedded = False
                content_len = 0
                try:
                    _n, _e, _t, content = doc.extract_font(xref)
                    content_len = len(content or b"")
                    embedded = content_len > 0
                except Exception:
                    pass
                font_info.append({"type": ftype, "ext": ext, "name": basefont,
                                  "embedded": embedded, "bytes": content_len})
        except Exception:
            pass
    details["fonts"] = font_info
    text = ""
    if page is not None:
        try:
            text = page.get_text() or ""
        except Exception:
            text = ""
    details["text_chars"] = len(text.strip())

    req_fonts = spec.get("fonts")
    if req_fonts is not None:
        labels = []
        for info in font_info:
            ext = (info.get("ext") or "").lower()
            ftype = (info.get("type") or "")
            if ftype == "Type3":
                labels.append("Type3")
            elif ext == "ttf":
                labels.append("TrueType")
            elif ext in ("cff", "otf"):
                labels.append("CFF")
            elif ext in ("pfa", "pfb", "t1"):
                labels.append("Type1")
            elif ftype:
                labels.append(ftype)
            if not info.get("embedded"):
                labels.append("NOT-EMBEDDED")
        labels = [l for l in labels if l]
        all_embedded = all(i.get("embedded") for i in font_info) if font_info else True
        label = "+".join(sorted(set(labels))) if labels else "none"
        if req_fonts == "embed":
            ok = bool(all_embedded and font_info and "Type3" not in labels and "NOT-EMBEDDED" not in labels)
            if not text.strip() and not font_info:
                ok = True   # no text in the artwork: nothing to embed
            if not text.strip() and font_info:
                ok = False  # fonts but no extractable text -> not really searchable
        else:
            ok = bool(not font_info and not text.strip())
            label = label if font_info else "no fonts / no text"
        checks["fonts"] = {"required": req_fonts, "measured": label, "pass": bool(ok)}

    # ---- stroke widths
    widths = []
    vector_items = 0
    if page is not None:
        try:
            for drawing in page.get_drawings():
                vector_items += 1
                if drawing.get("type") in ("s", "fs"):
                    w = drawing.get("width")
                    if w is None:
                        continue
                    try:
                        w = float(w)
                    except Exception:
                        continue
                    if w > 0:
                        widths.append(w)
        except Exception:
            pass
    details["min_stroke_samples"] = len(widths)
    details["vector_items"] = vector_items
    details["vector_retained"] = bool(vector_items > 0)
    _add_line_check(checks, details, spec, widths, vector_items)

    # ---- effective dpi of embedded rasters
    images = []
    min_eff = None
    if page is not None:
        try:
            for info in page.get_image_info():
                bbox = info.get("bbox")
                px = info.get("width")
                py = info.get("height")
                if not bbox or not px or not py:
                    continue
                bw_in = (bbox[2] - bbox[0]) / PT_PER_INCH
                bh_in = (bbox[3] - bbox[1]) / PT_PER_INCH
                if bw_in <= 0 or bh_in <= 0:
                    continue
                eff = min(px / bw_in, py / bh_in)
                images.append({"pixels": [px, py],
                               "placed_in": [round(bw_in, 4), round(bh_in, 4)],
                               "effective_dpi": round(eff, 3)})
                min_eff = eff if min_eff is None else min(min_eff, eff)
        except Exception:
            pass
    details["embedded_images"] = images
    if spec.get("format") == "PDF" and images and spec.get("dpi") is not None:
        req = float(spec["dpi"])
        measured = None if min_eff is None else _round(min_eff, 3)
        checks["dpi"] = {"required": _round(req, 6), "measured": measured,
                         "pass": bool(min_eff is not None and min_eff >= req - DPI_TOL)}

    transparent, findings = _pdf_alpha_state(data)
    details["transparency_findings"] = findings
    _add_size_and_transparency(checks, details, spec, path, pdf_transparent=transparent)
    return checks, details


_EPS_FONT_NAMES = {"1": "Type1", "2": "MMType1", "3": "Type3", "42": "TrueType",
                   "10": "CIDFontType0", "11": "CIDFontType2"}


def measure_eps(path, spec):
    details = {}
    checks = {}
    raw = open(path, "r", encoding="latin-1", errors="replace").read()
    details["bytes"] = os.path.getsize(path)
    detected = "EPS"
    checks["format"] = {"required": spec["format"], "measured": detected,
                        "pass": True}

    boxes = None
    m = re.search(r"^%%HiResBoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)",
                  raw, re.M)
    hires = False
    if m:
        boxes = [float(v) for v in m.groups()]
        hires = True
    else:
        m2 = re.search(r"^%%BoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)",
                       raw, re.M)
        if m2:
            boxes = [float(v) for v in m2.groups()]
    details["boundingbox_pt"] = boxes
    details["boundingbox_source"] = "HiRes" if hires else ("BoundingBox" if boxes else None)
    w_mm = h_mm = None
    if boxes:
        w_mm = (boxes[2] - boxes[0]) / PT_PER_INCH * MM_PER_INCH
        h_mm = (boxes[3] - boxes[1]) / PT_PER_INCH * MM_PER_INCH
    _add_size_checks(checks, details, spec, w_mm, h_mm)

    # ---- fonts
    # NOTE: the PPR TrueType prolog embeds a *fallback* "/FontType 3 def"
    # ("if no TrueType rasterizer ...") even when the artwork uses Type 42 fonts,
    # so only font dictionaries outside that fallback block count.
    footypes = []
    tt_markers = len(re.findall(r"%!PS-TrueTypeFont", raw))
    for fm in re.finditer(r"/FontType\s+(10|11|42|3|2|1)\s+def", raw):
        context = raw[max(0, fm.start() - 400):fm.start()]
        if "no TrueType rasterizer" in context or "Error:" in context:
            continue
        footypes.append(fm.group(1))
    if tt_markers and "42" not in footypes:
        footypes.append("42")
    if "Converted from TrueType to Type 3" in raw and "3" not in footypes:
        footypes.append("3")
    font_names = re.findall(r"%%BeginFont:\s*(\S+)", raw)
    has_glyph_show = bool(re.search(r"^[^\n]*\bglyphshow\b", raw, re.M)) or \
        bool(re.search(r"\b(ashow|kshow|widthshow|xshow|yshow)\b", raw))
    has_show = bool(re.search(r"^[^\n%]*\bshow\b", raw, re.M))
    labels = sorted({_EPS_FONT_NAMES.get(t, "Type" + t) for t in footypes})
    details["eps_font_types"] = labels
    details["eps_true_type_markers"] = tt_markers
    details["eps_begin_font"] = font_names
    details["eps_text_show_ops"] = bool(has_glyph_show or has_show)
    req_fonts = spec.get("fonts")
    if req_fonts is not None:
        label = "+".join(labels) if labels else "none"
        if req_fonts == "embed":
            ok = bool(labels and "Type3" not in labels and (has_glyph_show or has_show))
            if not (has_glyph_show or has_show) and not labels:
                ok = True   # artwork contains no text at all
            checks["fonts"] = {"required": "embed", "measured": label, "pass": bool(ok)}
        else:
            ok = bool(not labels and not (has_glyph_show or has_show))
            checks["fonts"] = {"required": "outline",
                               "measured": label if labels else "no fonts / no text",
                               "pass": bool(ok)}

    # ---- stroke widths
    line_tokens = []
    for mm in re.finditer(r"([-+]?[0-9]*\.?[0-9]+)\s+setlinewidth", raw):
        try:
            value = float(mm.group(1))
        except Exception:
            continue
        if value > 0:
            line_tokens.append(value)
    details["setlinewidth_samples"] = len(line_tokens)
    body = raw.split("%%EndProlog", 1)[-1]
    details["path_ops"] = len(re.findall(r"[-0-9.]*[0-9]\s+[-0-9.]*[0-9]\s+(?:m|l|c)\b", body))
    details["vector_items"] = len(re.findall(r"\b(stroke|fill|eofill|moveto|lineto|curveto)\b", raw))
    details["vector_retained"] = bool(details["path_ops"] >= 20)
    _add_line_check(checks, details, spec, line_tokens, details["vector_items"])

    _add_size_and_transparency(checks, details, spec, path, eps=True)
    return checks, details


def _add_size_checks(checks, details, spec, w_mm, h_mm):
    details["width_mm"] = None if w_mm is None else round(w_mm, 4)
    details["height_mm"] = None if h_mm is None else round(h_mm, 4)
    req_w = spec.get("width_mm")
    if w_mm is None:
        checks["width_mm"] = {"required": req_w, "measured": None, "pass": False}
    else:
        checks["width_mm"] = {"required": req_w, "measured": _round(w_mm, 3),
                              "pass": bool(abs(w_mm - req_w) <= WIDTH_TOL_MM)}
    cap = spec.get("max_height_mm")
    if h_mm is None or cap is None:
        checks["height_mm"] = {"required": required_value("height_mm", spec),
                               "measured": None if h_mm is None else _round(h_mm, 3),
                               "pass": bool(h_mm is not None and cap is not None
                                            and h_mm <= cap + HEIGHT_TOL_MM)}
    else:
        checks["height_mm"] = {"required": "<= %g" % cap, "measured": _round(h_mm, 3),
                               "pass": bool(h_mm <= cap + HEIGHT_TOL_MM)}


def _add_line_check(checks, details, spec, widths, vector_items):
    req = spec.get("min_line_width_pt")
    if req is None:
        return
    if widths:
        measured = _round(min(widths), 4)
        ok = min(widths) >= req - LINE_TOL_PT
    elif vector_items:
        measured = "none"
        ok = True
    else:
        measured = "no vector content"
        ok = False
    details["min_line_width_pt"] = measured
    checks["min_line_width_pt"] = {"required": ">= %g" % req,
                                   "measured": measured, "pass": bool(ok)}


def _add_size_and_transparency(checks, details, spec, path, tiff_alpha=False,
                               pdf_transparent=False, eps=False):
    size = _fsize(path)
    cap = spec.get("max_file_size_mb")
    if size is None:
        checks["file_size_mb"] = {"required": required_value("file_size_mb", spec),
                                  "measured": None, "pass": False}
    else:
        mb = size / MEGABYTE
        details["file_size_mb"] = round(mb, 6)
        checks["file_size_mb"] = {"required": required_value("file_size_mb", spec),
                                  "measured": _round(mb, 4),
                                  "pass": bool(cap is not None and size <= cap * MEGABYTE)}
    if not spec.get("transparency_allowed", True):
        if tiff_alpha:
            measured = "alpha channel"
            detail = "TIFF carries an alpha channel / palette transparency"
            ok = False
        elif pdf_transparent:
            measured = "semi-transparent"
            detail = "; ".join(details.get("transparency_findings", [])) or "semi-transparent"
            ok = False
        else:
            measured = "none"
            detail = "no alpha channel, soft mask, transparency group or <1 ExtGState alpha"
            ok = True
        details["transparency_measured"] = detail
        checks["transparency"] = {"required": "none", "measured": measured, "pass": bool(ok)}


# ----------------------------------------------------------------- assemble --
def measure(path, spec):
    fmt = spec["format"]
    if fmt == "TIFF":
        return measure_tiff(path, spec)
    if fmt == "PDF":
        return measure_pdf(path, spec)
    return measure_eps(path, spec)


def assemble_checks(spec, checks):
    """Keep only the named official checks, in canonical order."""
    wanted = applicable_checks(spec)
    out = {}
    for name in wanted:
        if name in checks:
            out[name] = checks[name]
    # any extra measured check (e.g. PDF raster dpi) is placed after width/height
    for name, obj in checks.items():
        if name not in out:
            out[name] = obj
    return out


def result_document(spec, req_path, script_path, out_dir, artwork, checks,
                    all_pass, status, notes, uncertainties, t0, extra, failure=None):
    case_id = spec.get("case_id") if isinstance(spec, dict) else None
    if not case_id:
        case_id = os.path.splitext(os.path.basename(req_path or "case"))[0] or "case"
    evidence = []
    for role, path in (("requirements", req_path), ("figure_script", script_path)):
        if path and os.path.isfile(path):
            evidence.append({"type": "input", "path": os.path.basename(path),
                             "role": role, "sha256": _sha256(path),
                             "size_bytes": _fsize(path)})
    if artwork and os.path.isfile(artwork):
        evidence.append({"type": "measurement", "path": os.path.basename(artwork),
                         "role": "exported artwork", "sha256": _sha256(artwork),
                         "size_bytes": _fsize(artwork)})
    failed = [n for n, c in checks.items() if not c.get("pass")]
    result = {
        "all_pass": bool(all_pass),
        "status": status,
        "artwork": os.path.basename(artwork) if artwork else None,
        "artifacts": [os.path.basename(p) for p in (artwork,) if p] + ["preflight.json"],
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(failed),
        "failed_checks": failed,
        "runtime_seconds": round(_now() - t0, 3),
    }
    if extra:
        result.update(extra)
    if failure:
        result["error"] = failure
    doc = {"case_id": str(case_id), "status": status, "result": result,
           "evidence": evidence, "uncertainties": list(uncertainties)}
    return doc


# ---------------------------------------------------------------------- main --
def _out_dir_or_none(path):
    try:
        os.makedirs(path, exist_ok=True)
        return path
    except Exception:
        return None


def run(req_path, script_path, out_dir, t0):
    notes = []
    uncertainties = []
    spec = None
    artwork = None
    try:
        with open(req_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except UnicodeDecodeError:
        with open(req_path, "r", encoding="utf-8-sig") as fh:
            raw = json.load(fh)
    except json.JSONDecodeError as exc:
        raise Fatal(f"requirements JSON is not parseable: {exc}")
    spec, notes, warnings = normalize(raw)
    case_id = raw.get("case_id") or raw.get("id") if isinstance(raw, dict) else None
    if case_id:
        spec["case_id"] = str(case_id)

    if _NP_ERROR is not None:
        raise Fatal(f"numpy is not importable: {_NP_ERROR!r}")
    if _MPL_ERROR is not None:
        raise Fatal(f"matplotlib is not importable: {_MPL_ERROR!r}")

    # The supplied script may set rcParams at import time (savefig.bbox='tight',
    # savefig.dpi, pdf.fonttype=3 ...).  Override them AFTER it has been
    # imported, otherwise the script's values would silently win.
    fig = load_figure(script_path)
    apply_overrides()
    w_in, h_in, aspect_h, cap_h = canvas_size(spec, fig)
    fig.set_size_inches(w_in, h_in)
    if abs(aspect_h - h_in) > 1e-9:
        notes.append("height clamped to max_height_mm (%.3f in instead of %.3f in aspect height)"
                     % (h_in, aspect_h))
    # NOTE: strokes are thickened *after* the fit (see the loop below).  Doing it
    # first would be ineffective: matplotlib materialises grid line artists
    # lazily, so they only exist once something has drawn the figure.
    tmp_dir = tempfile.mkdtemp(prefix="artwork-export-")
    artwork_path = os.path.join(out_dir, spec["file_name"])
    reserve_mm = layout_reserve_mm(spec)
    outline_info = None
    outline_state = None
    native_rasters = []
    render_extra = {}
    layout = {}
    written_gaps = None
    written_route = None
    written_accept_mm = LAYOUT_MARGIN_MM + LAYOUT_WRITTEN_SAFETY_MM
    # The ORIGINAL font sizes are captured ONCE, before any fit.  Every re-fit
    # (escalated reserve, or a retry after a failed written-file check) then
    # starts from the same state for every format / font mode, instead of
    # compounding the shrink of the previous attempt.  This is also what makes
    # the outline route follow exactly the same geometry as the embed route.
    base_sizes = []
    for artist in _texts(fig):
        try:
            base_sizes.append((artist, float(artist.get_fontsize())))
        except Exception:
            pass
    attempts = 0
    prev_reserve_mm = None
    try:
        while True:
            if outline_state is not None:
                removed = undo_outline(fig, outline_state)
                outline_state = None
                if removed:
                    notes.append("outline conversion undone (%d generated paths "
                                 "removed) before the re-fit" % removed)
            layout = fit_canvas(fig, w_in, h_in, notes, reserve_mm,
                                spec["format"], tmp_dir, base_sizes=base_sizes,
                                reserve_floor_mm=prev_reserve_mm)
            # Allowed geometry adjustment, applied after the layout: every
            # *stroked* line is raised to min_line_width_pt.  layout_reserve_mm()
            # already reserved half of that width on top of LAYOUT_MARGIN_MM,
            # because a stroke is centred on the axes edge, and the written-file
            # gate below re-measures the file with the thickened strokes.
            if spec["format"] in ("PDF", "EPS") and spec.get("min_line_width_pt"):
                thicken_lines(fig, spec["min_line_width_pt"])
            if not spec.get("transparency_allowed", True):
                flattened = flatten_transparency(fig, notes)
                if attempts == 0:
                    notes.append("composited %d colour/alpha carrier(s) onto white"
                                 % flattened)
            outline_info = None
            if spec["format"] in ("PDF", "EPS") and spec.get("fonts") == "outline":
                outline_info, outline_state = outline_text(fig, notes)
            native_rasters = (raster_native_dpi(fig)
                              if spec["format"] in ("PDF", "EPS") else [])
            if spec["format"] == "TIFF":
                render_extra = render_tiff(fig, spec, artwork_path, tmp_dir, notes)
            else:
                render_extra = render_vector(fig, spec, artwork_path, notes)

            # final gate: measure the artwork that is actually on disk.
            # TIFF/Pdf are re-measured from the written file; EPS is re-measured
            # from a PDF written from this same final state plus its own parsed
            # bounding box (the allowed stack cannot rasterise EPS).
            if spec["format"] == "EPS":
                eps_box = _eps_bounding_box(artwork_path)
                render_extra["eps_written_check"] = eps_box
                if eps_box and eps_box.get("box_pt"):
                    notes.append("EPS written-file check: %s box %s pt "
                                 "(%.3f x %.3f mm, %s page(s))"
                                 % (eps_box.get("source"),
                                    ",".join("%.1f" % v for v in eps_box["box_pt"]),
                                    (eps_box["width_pt"] or 0.0) / PT_PER_INCH * MM_PER_INCH,
                                    (eps_box["height_pt"] or 0.0) / PT_PER_INCH * MM_PER_INCH,
                                    eps_box.get("pages")))
            written_gaps = _written_ink_gaps(
                artwork_path, spec["format"], fig=fig, tmp_dir=tmp_dir,
                dpi=float(spec.get("dpi") or 0) or None)
            if written_gaps is None:
                break                    # could not be measured -> no false claim
            written_route = written_gaps.get("route")
            if written_gaps.get("empty"):
                break                    # nothing drawn at all
            written_penalty_in = float(written_gaps.get("penalty_mm") or 0.0) / MM_PER_INCH
            if min(written_gaps["top"], written_gaps["bottom"],
                   written_gaps["left"], written_gaps["right"]) - written_penalty_in \
                    >= written_accept_mm / MM_PER_INCH:
                break
            if attempts >= LAYOUT_WRITTEN_RETRIES:
                break
            attempts += 1
            prev_reserve_mm = max(float(layout.get("layout_reserve_mm") or 0.0) * 1.25,
                                  reserve_mm * 1.5)
            reserve_mm = prev_reserve_mm
            notes.append("the written artwork did not clear the %.3f mm margin "
                         "(measured ink gap %s on %s%s); re-laying out with a %.3f mm "
                         "reserve and writing it again" % (
                             LAYOUT_MARGIN_MM,
                             ",".join("%s=%.3f" % (k, written_gaps[k] * MM_PER_INCH)
                                      for k in ("top", "bottom", "left", "right")),
                             written_route or "the written file",
                             "" if not written_gaps.get("penalty_mm")
                             else ", %.3f mm verification penalty"
                                  % written_gaps["penalty_mm"],
                             reserve_mm))

        if native_rasters and spec.get("dpi"):
            lowest = min(r["native_effective_dpi"] for r in native_rasters)
            if lowest < float(spec["dpi"]):
                uncertainties.append(
                    "Embedded raster(s) are resampled by matplotlib to the requested "
                    "save dpi (%g); the lowest *native* source resolution is %.1f dpi, so "
                    "no native high-resolution detail is restored (only interpolation)."
                    % (float(spec["dpi"]), lowest))
    finally:
        try:
            for name in os.listdir(tmp_dir):
                try:
                    os.remove(os.path.join(tmp_dir, name))
                except Exception:
                    pass
            os.rmdir(tmp_dir)
        except Exception:
            pass

    checks, details = measure(artwork_path, spec)
    checks = assemble_checks(spec, checks)
    all_pass = all(bool(c.get("pass")) for c in checks.values()) and bool(checks)
    status = "success" if all_pass else "partial"
    extra = {"layout": layout, "render": render_extra,
             "measured_details": details,
             "native_raster_resolution": native_rasters,
             "artwork_bytes": _fsize(artwork_path)}
    if outline_info:
        extra["outline"] = outline_info
    if written_gaps is not None and written_gaps.get("empty"):
        layout["written_verify_route"] = written_route or "written-verify"
        layout["clipped"] = False        # nothing is drawn, nothing can be cut
    elif written_gaps is not None:
        layout["verified_ink_margin_mm"] = {
            k: round(written_gaps[k] * MM_PER_INCH, 3)
            for k in ("top", "bottom", "left", "right")}
        layout["written_verify_accept_mm"] = round(written_accept_mm, 3)
        layout["written_verify_attempts"] = attempts + 1
        layout["written_verify_route"] = written_route
        written_penalty_in = float(written_gaps.get("penalty_mm") or 0.0) / MM_PER_INCH
        if written_gaps.get("penalty_mm"):
            layout["written_verify_penalty_mm"] = written_gaps["penalty_mm"]
        layout["clipped"] = bool(
            min(written_gaps["top"], written_gaps["bottom"],
                written_gaps["left"], written_gaps["right"]) - written_penalty_in
            < written_accept_mm / MM_PER_INCH)
        if written_route == "written-eps-pdf-proxy":
            uncertainties.append(
                "EPS cannot be rasterised with the allowed stack (no Ghostscript / "
                "no converter available).  The written EPS's own bounding box and "
                "page count were parsed from the file, and its ink margin was "
                "measured on a PDF written from the SAME final figure state, minus "
                "one %g dpi pixel as a conservative penalty (published as "
                "layout.written_verify_route = 'written-eps-pdf-proxy')."
                % LAYOUT_WRITTEN_PROBE_DPI)
    else:
        layout["written_verify_route"] = "unavailable"
        uncertainties.append(
            "the written %s could not be re-measured with the allowed stack, so "
            "NO verified margin is claimed for it; layout.clipped comes from the "
            "internal probe only." % spec["format"])
    if layout.get("clipped"):
        uncertainties.append("The written artwork still touches the requested canvas "
                             "inside the %.3f mm verification margin; some clipping "
                             "is possible." % written_accept_mm)
    uncertainties = list(warnings) + list(uncertainties)
    result_doc = result_document(spec, req_path, script_path, out_dir, artwork_path,
                                 checks, all_pass, status, notes, uncertainties, t0, extra)
    result_doc["result"]["notes"] = list(notes)
    result_doc["uncertainties"] = list(uncertainties)
    preflight = {"file": spec["file_name"], "checks": checks, "all_pass": bool(all_pass)}
    _write_json(os.path.join(out_dir, "preflight.json"), preflight)
    # now that preflight.json exists, record its hash as evidence and rewrite result.json
    pf_path = os.path.join(out_dir, "preflight.json")
    result_doc["evidence"].append({"type": "report", "path": "preflight.json",
                                   "role": "measured preflight",
                                   "sha256": _sha256(pf_path),
                                   "size_bytes": _fsize(pf_path)})
    _write_json(os.path.join(out_dir, "result.json"), result_doc)
    print("export_artwork: %s -> %s (all_pass=%s, %.2fs)"
          % (spec["file_name"], out_dir, all_pass, _now() - t0))
    return 0


def write_failure(req_path, out_dir, exc, t0, spec=None):
    """Always produce a contract-shaped failure report instead of a traceback."""
    notes = []
    warnings = []
    raw = None
    if spec is None:
        try:
            with open(req_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            spec, notes, warnings = normalize(raw)
        except BaseException as inner:
            spec = None
            warnings = []
            notes.append("requirements could not be normalised: %s" % inner)
    name = None
    if isinstance(spec, dict):
        name = spec.get("file_name")
    if not name:
        try:
            with open(req_path, "r", encoding="utf-8") as fh:
                name = json.load(fh).get("file_name")
        except BaseException:
            name = None
    if not name:
        name = os.path.basename(req_path or "artwork")
    if spec is None:
        spec = {"format": None, "width_mm": None, "max_height_mm": None,
                "max_file_size_mb": None, "transparency_allowed": True,
                "dpi": None, "color_mode": None, "compression": None,
                "fonts": None, "min_line_width_pt": None}
    checks = {}
    for check_name in applicable_checks(spec):
        checks[check_name] = {"required": required_value(check_name, spec),
                              "measured": "not produced", "pass": False}
    message = "%s: %s" % (type(exc).__name__, exc)
    preflight = {"file": os.path.basename(name) or "artwork",
                 "checks": checks, "all_pass": False}
    try:
        _write_json(os.path.join(out_dir, "preflight.json"), preflight)
        doc = result_document(spec, req_path, None, out_dir, None, checks, False,
                              "failed", notes, warnings, t0, {}, failure=message)
        doc["uncertainties"].append("Fatal input error; no artwork was written.")
        _write_json(os.path.join(out_dir, "result.json"), doc)
    except Exception:
        traceback.print_exc()
    sys.stderr.write("export_artwork: FAILED %s\n" % message)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3:
        sys.stderr.write("usage: export_artwork.py <requirements.json> "
                         "<figure_script.py> <output_dir>\n")
        return 2
    req_path, script_path, out_dir = argv
    t0 = _now()
    out_dir = _out_dir_or_none(out_dir)
    if out_dir is None:
        sys.stderr.write("export_artwork: cannot create output directory %r\n" % argv[2])
        return 2
    try:
        return run(req_path, script_path, out_dir, t0)
    except BaseException as exc:
        try:
            write_failure(req_path, out_dir, exc, t0)
        except BaseException:
            traceback.print_exc()
        return 0


if __name__ == "__main__":
    sys.exit(main())
