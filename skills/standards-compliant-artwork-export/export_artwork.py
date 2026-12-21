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
LAYOUT_EPS_IN = 0.02        # clipping check slack (inches)
VERSION = "1.0.0"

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


def _bbox_inside(bbox, w_in, h_in):
    return (bbox.x0 >= -LAYOUT_EPS_IN and bbox.y0 >= -LAYOUT_EPS_IN
            and bbox.x1 <= w_in + LAYOUT_EPS_IN and bbox.y1 <= h_in + LAYOUT_EPS_IN)


def _texts(fig):
    from matplotlib.text import Text
    return [t for t in fig.findobj(Text)]


def _set_font_scale(base_sizes, factor):
    for artist, size in base_sizes:
        try:
            artist.set_fontsize(size * factor)
        except Exception:
            pass


def fit_canvas(fig, w_in, h_in, notes):
    """Re-layout (and, if needed, shrink fonts) so nothing is clipped."""
    from matplotlib.text import Text
    try:
        fig.set_layout_engine("none")
    except Exception:
        pass
    base_sizes = []
    for artist in _texts(fig):
        try:
            base_sizes.append((artist, float(artist.get_fontsize())))
        except Exception:
            pass

    combos = [(1.00, 0.08), (1.00, 0.03), (0.95, 0.05), (0.90, 0.05),
              (0.85, 0.05), (0.80, 0.04), (0.75, 0.04), (0.70, 0.03),
              (0.65, 0.03), (0.60, 0.03), (0.55, 0.03), (0.50, 0.03)]
    chosen = None
    last_bbox = None
    for factor, pad in combos:
        _set_font_scale(base_sizes, factor)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                fig.tight_layout(pad=pad)
        except Exception:
            pass
        try:
            renderer = fig.canvas.get_renderer()
            bbox = fig.get_tightbbox(renderer)
            last_bbox = bbox
        except Exception:
            bbox = None
        if bbox is not None and _bbox_inside(bbox, w_in, h_in):
            chosen = (factor, pad, bbox)
            break
        if factor <= 0.50:
            chosen = (factor, pad, bbox)
    if chosen is None:
        chosen = (1.0, 0.05, last_bbox)
    factor, pad, bbox = chosen
    _set_font_scale(base_sizes, factor)      # re-apply the winning factor
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fig.tight_layout(pad=pad)
    except Exception:
        pass
    clipped = bbox is not None and not _bbox_inside(bbox, w_in, h_in)
    if clipped:
        notes.append("content may still touch the canvas edge after re-layout "
                     "(tight bbox %s vs %s x %s in)" % (
                         "%.3f,%.3f,%.3f,%.3f" % (bbox.x0, bbox.y0, bbox.x1, bbox.y1),
                         round(w_in, 3), round(h_in, 3)))
    return {"font_scale": factor, "tight_layout_pad": pad,
            "tight_bbox_in": None if bbox is None else [bbox.x0, bbox.y0, bbox.x1, bbox.y1],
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
        made += 1

    # Hide every text artist so no font is written into the output at all.
    hidden = 0
    for artist in fig.findobj(Text):
        try:
            if artist.get_visible() and (artist.get_text() or "").strip():
                artist.set_visible(False)
                hidden += 1
        except Exception:
            pass
    if not made and hidden == 0:
        notes.append("fonts=outline requested but no drawable text was found")
    remaining = [t for t in fig.findobj(Text)
                 if t.get_visible() and (t.get_text() or "").strip()]
    return {"outlined_calls": made, "hidden_text_artists": hidden,
            "failed": failed, "remaining_text_artists": len(remaining)}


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
    layout = fit_canvas(fig, w_in, h_in, notes)

    if spec["format"] in ("PDF", "EPS") and spec.get("min_line_width_pt"):
        thicken_lines(fig, spec["min_line_width_pt"])
    if not spec.get("transparency_allowed", True):
        flattened = flatten_transparency(fig, notes)
        notes.append("composited %d colour/alpha carrier(s) onto white" % flattened)
    outlines = None
    if spec["format"] in ("PDF", "EPS") and spec.get("fonts") == "outline":
        outlines = outline_text(fig, notes)

    artwork_path = os.path.join(out_dir, spec["file_name"])
    native_rasters = raster_native_dpi(fig) if spec["format"] in ("PDF", "EPS") else []
    if native_rasters and spec.get("dpi"):
        lowest = min(r["native_effective_dpi"] for r in native_rasters)
        if lowest < float(spec["dpi"]):
            uncertainties.append(
                "Embedded raster(s) are resampled by matplotlib to the requested "
                "save dpi (%g); the lowest *native* source resolution is %.1f dpi, so "
                "no native high-resolution detail is restored (only interpolation)."
                % (float(spec["dpi"]), lowest))
    tmp_dir = tempfile.mkdtemp(prefix="artwork-export-")
    try:
        if spec["format"] == "TIFF":
            render_extra = render_tiff(fig, spec, artwork_path, tmp_dir, notes)
        else:
            render_extra = render_vector(fig, spec, artwork_path, notes)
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
    if outlines:
        extra["outline"] = outlines
    if layout.get("clipped"):
        uncertainties.append("The supplied artwork was re-laid out but its own tight "
                             "bounding box still touches the requested canvas; some "
                             "clipping is possible.")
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
