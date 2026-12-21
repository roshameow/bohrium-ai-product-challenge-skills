#!/usr/bin/env python3
"""Standards-compliant artwork export with a measured, contract-shaped preflight.

Runtime contract (task.md section 5):

    python3 export_artwork.py REQUIREMENTS.json FIGURE_SCRIPT.py OUTPUT_DIR

The supplied figure script must expose ``make_figure()`` returning a
``matplotlib.figure.Figure``.  The run writes exactly the artwork named by the
requirements ``file_name`` plus ``preflight.json`` and ``result.json``.

Design guarantees required by this task:

* every reported number is measured from the actually written file (reopen,
  decode, parse, or render it) or from the real source figure object, and each
  metric carries the ``method`` and the attributed ``basis`` that produced it;
* ``bbox_inches`` is always ``None`` and layout never resizes the canvas, so the
  requested physical size cannot drift silently (metric ``canvas_exact``);
* the requirements may be flat or nested inside common case wrappers, and the
  supplied script is executed from its own directory so sibling imports and
  relative data reads work;
* every input path exits 0 (``--exit-code-on-failure`` opts a CI caller into a
  non-zero code) and a fatal input still writes contract-shaped failure JSON
  with all metrics false;
* no blocking gate exists: recoverable oddities are sanitised and recorded in the
  decision log instead of stopping the run.

All thresholds and mode lists live in ``resources/export-policy.json`` (single
constant source).  ``POLICY_MIRROR`` below mirrors the decision-relevant subset
so that the exporter can still emit a contract-shaped report if that file is
unreadable; ``scripts/precheck.py`` recomputes the mirror and fails on drift.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import warnings
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
POLICY_PATH = HERE.parent / "resources" / "export-policy.json"
VERSION = "2.0.0"
PT_PER_INCH = 72.0
MM_PER_INCH = 25.4

# --------------------------------------------------------------------------
# Embedded mirror of the decision-relevant policy constants.
# Dotted paths are compared against resources/export-policy.json by precheck.py.
# --------------------------------------------------------------------------
POLICY_MIRROR: Dict[str, Any] = {
    "runtime_contract.argv_order": ["requirements", "figure_script", "output_dir"],
    "runtime_contract.default_output_dir": "artwork-output",
    "wrappers.container_keys": [
        "requirements", "technical_requirements", "export_requirements", "specification",
        "spec", "specs", "technical", "figure_spec", "output", "case", "params",
        "parameters", "config",
    ],
    "wrappers.max_depth": 4,
    "tolerances.physical_size_in_absolute": 0.002,
    "tolerances.physical_size_in_max": 0.01,
    "tolerances.dpi_absolute": 1.0,
    "tolerances.vector_page_in_absolute": 0.01,
    "tolerances.line_width_pt_epsilon": 1.0e-6,
    "tolerances.raster_pixel_rounding_max_px": 1,
    "tolerances.text_edge_crossing_px": 1.5,
    "tolerances.content_bbox_near_transparent_alpha_max": 32,
    "tolerances.content_bbox_min_transparent_fraction": 0.01,
    "canvas.bbox_inches": None,
    "canvas.tight_bbox_allowed": False,
    "canvas.savefig_pad_inches": 0,
    "canvas.layout_pad_default": 0.6,
    "canvas.layout_pad_minimum": 1.08,
    "formats.supported": ["tiff", "pdf", "eps"],
    "formats.eps_preserves_live_alpha": False,
    "colors.supported": ["RGB", "RGBA", "CMYK", "GRAY"],
    "compressions.supported": ["lzw", "deflate", "jpeg", "packbits", "none", "compressed"],
    "compressions.tiff_encoder": {
        "lzw": "tiff_lzw", "deflate": "tiff_adobe_deflate", "jpeg": "jpeg",
        "packbits": "packbits", "none": "raw", "compressed": "tiff_lzw",
    },
    "status.values": ["success", "partial", "failed", "unable_to_determine"],
    "determinism.source_date_epoch_default": 1577836800,
    "determinism.source_date_epoch_env": "SOURCE_DATE_EPOCH",
    "budgets.precheck_milliseconds": 1000,
    "budgets.exporter_wall_seconds_per_case": 60,
    "budgets.resource_guard_multiple_of_shipped_example": 3,
    "budgets.resource_guard_max_total_seconds": 120,
    "budgets.resource_guard_max_child_rss_mib": 512,
    "margins.default_minimum_content_margin_px": 0,
    "dependencies.ghostscript_allowed": True,
    "dependencies.pure_python_color_conversion": True,
    "vector_color_conversion.targets": ["CMYK", "GRAY"],
    "vector_color_conversion.never_for": ["RGB", "RGBA"],
    "vector_color_conversion.formulae.rgb_to_gray_coefficients": [0.299, 0.587, 0.114],
    "vector_color_conversion.formulae.rounding_digits": 6,
    "vector_color_conversion.formulae.output_clamp": [0.0, 1.0],
    "vector_color_conversion.selection.order": ["ghostscript_verified", "python_operator_rewrite"],
    "vector_color_conversion.selection.ghostscript_disable_env": "ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT",
    "preflight_contract.schema_version": "scientific-artwork-preflight/v1",
    "preflight_contract.metric_fields": ["required", "measured", "pass", "method", "basis"],
    "preflight_contract.aggregate": "all_pass",
    "result_contract.outer_fields": ["case_id", "result", "evidence", "status", "uncertainties"],
    "metric_ids": [
        "format", "readable", "physical_size", "resolution", "color_mode", "compression",
        "fonts", "transparency", "line_width", "file_size", "vector_integrity",
        "content_complete", "canvas_exact",
    ],
}
# decision-relevant alias/wrapper spellings mirrored for precheck drift detection
MIRRORED_ALIAS_KEYS = ("file_name", "format", "dimensions", "unit", "dpi", "color", "compression",
                       "font_family", "embed_fonts", "transparency", "line_width", "vector",
                       "content_margin", "case_id", "size_caps")
MIRRORED_METRIC_FIELDS = ("id", "title", "required_from", "measured_from", "method", "basis")

# Static human-readable requirement labels used only when export fails before a
# requirement can be parsed.  They are labels, not thresholds.
FAILURE_REQUIRED_LABELS: Dict[str, Any] = {
    "format": "configured target format",
    "readable": True,
    "physical_size": "configured physical size",
    "resolution": "configured DPI",
    "color_mode": "configured color mode",
    "compression": "configured compression",
    "fonts": "configured font requirements",
    "transparency": "configured transparency behaviour",
    "line_width": "configured minimum line width",
    "file_size": "configured maximum file size",
    "vector_integrity": "configured vector/font retention",
    "content_complete": "readable, non-empty, inside-canvas content",
    "canvas_exact": "exact requested canvas",
}


def _mirror(dotted: str) -> Any:
    node: Any = POLICY_MIRROR
    for part in dotted.split("."):
        node = node[part]
    return node


# --------------------------------------------------------------------------
# Optional runtime imports stay guarded so a missing dependency still produces
# the required JSON reports instead of crashing before the output dir exists.
# --------------------------------------------------------------------------
MATPLOTLIB_IMPORT_ERROR: Optional[BaseException] = None
PILLOW_IMPORT_ERROR: Optional[BaseException] = None
try:
    import matplotlib
    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.collections import Collection
    from matplotlib.colors import to_rgba
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.text import Text
except BaseException as exc:  # pragma: no cover - dependency-isolation path
    MATPLOTLIB_IMPORT_ERROR = exc
    matplotlib = plt = font_manager = Collection = to_rgba = Figure = Line2D = Patch = Text = None

try:
    from PIL import Image, ImageChops, ImageStat
except BaseException as exc:  # pragma: no cover - dependency-isolation path
    PILLOW_IMPORT_ERROR = exc
    Image = ImageChops = ImageStat = None


# --------------------------------------------------------------------------
# policy loading
# --------------------------------------------------------------------------
class Settings:
    """Reads the single constant source, falling back to the embedded mirror."""

    def __init__(self, policy: Optional[Dict[str, Any]], meta: Dict[str, Any]):
        self.policy = policy
        self.meta = meta

    def get(self, dotted: str, default: Any = None) -> Any:
        if self.policy is not None:
            node: Any = self.policy
            try:
                for part in dotted.split("."):
                    if not isinstance(node, dict) or part not in node:
                        raise KeyError(part)
                    node = node[part]
                return node
            except KeyError:
                pass
        try:
            return _mirror(dotted)
        except (KeyError, TypeError, IndexError):
            return default

    def section(self, name: str) -> Dict[str, Any]:
        if self.policy is not None and isinstance(self.policy.get(name), dict):
            return self.policy[name]
        return {}


def load_policy() -> Settings:
    meta: Dict[str, Any] = {"path": str(POLICY_PATH.name), "location": "resources/export-policy.json",
                            "source": "resources/export-policy.json", "sha256": None,
                            "loaded": False, "error": None}
    try:
        raw = POLICY_PATH.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("policy root must be an object")
        meta.update({"loaded": True, "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                     "schema": data.get("policy_schema")})
        return Settings(data, meta)
    except Exception as exc:
        meta.update({"loaded": False, "source": "embedded POLICY_MIRROR (policy file unreadable)",
                     "error": f"{type(exc).__name__}: {exc}"})
        return Settings(None, meta)


# --------------------------------------------------------------------------
# requirement parsing
# --------------------------------------------------------------------------
def _first(mapping: Dict[str, Any], names: Iterable[str], default: Any = None) -> Any:
    for name in names:
        if isinstance(mapping, dict) and name in mapping and mapping[name] is not None:
            return mapping[name]
    return default


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric, not boolean")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric; got {value!r}") from exc
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be finite and positive; got {value!r}")
    return result


def _boolean(value: Any, name: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "y", "on", "required", "require", "preserve",
                    "preserved", "keep", "allowed", "allow", "embed", "embedded"}:
            return True
        if text in {"0", "false", "no", "n", "off", "none", "not_required", "optional",
                    "flatten", "flattened", "opaque", "drop", "discard"}:
            return False
    raise ValueError(f"{name} must be boolean; got {value!r}")


def _looks_like_technical(node: Dict[str, Any], aliases: Dict[str, List[str]]) -> bool:
    flat: List[str] = []
    for key in ("file_name", "format", "dimensions", "dpi", "color"):
        flat.extend(aliases.get(key, []))
    return any(key in node for key in flat)


def _unwrap_requirements(raw: Any, settings: Settings, case_id_keys: List[str]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Find the technical object inside a flat file or a nested case wrapper.

    Never raises for shape reasons: an unrecognisable payload returns an empty
    technical object and the caller reports the honest failure shape instead of
    refusing.
    """
    container_keys = list(settings.get("wrappers.container_keys", []))
    max_depth = int(settings.get("wrappers.max_depth", 4))
    allowed_case_id = list(settings.get("aliases.case_id", case_id_keys)) if settings.policy else case_id_keys
    tech_aliases = settings.section("aliases") or {
        "file_name": ["file_name", "filename", "output_file"],
        "format": ["format", "file_format"],
        "dimensions": ["physical_size", "dimensions", "size"],
        "dpi": ["dpi", "resolution"],
        "color": ["color_mode", "color_space", "colorspace"],
    }
    info: Dict[str, Any] = {"wrapper_path": [], "depth": 0, "payload_type": type(raw).__name__,
                            "case_id_from_wrapper": None, "search_paths": []}

    if isinstance(raw, list):
        payload = next((item for item in raw if isinstance(item, dict)), {})
        info["payload_type"] = "list"
        info["wrapper_path"] = ["[0]"]
        raw = payload

    if not isinstance(raw, dict):
        return {}, info

    queue: List[Tuple[Dict[str, Any], List[str], int]] = [(raw, [], 0)]
    visited = 0
    while queue:
        node, path, depth = queue.pop(0)
        visited += 1
        info["search_paths"].append(".".join(path) or ".")
        inherited = _first(node, allowed_case_id)
        if inherited is not None and info["case_id_from_wrapper"] is None and depth > 0:
            info["case_id_from_wrapper"] = str(inherited)
        if _looks_like_technical(node, tech_aliases):
            info.update({"wrapper_path": path, "depth": depth})
            return node, info
        if depth >= max_depth:
            continue
        for key, value in node.items():
            if isinstance(value, dict) and (key in container_keys or isinstance(value, dict)):
                queue.append((value, path + [str(key)], depth + 1))
            elif isinstance(value, list) and key in container_keys:
                child = next((item for item in value if isinstance(item, dict)), None)
                if child is not None:
                    queue.append((child, path + [str(key), "[0]"], depth + 1))
        if visited > 64:
            break
    return {}, info


def _unit_to_inches(value: float, unit: str) -> float:
    text = unit.strip().lower().replace("inches", "in").replace("inch", "in")
    if text in {"in", ""}:
        return value
    if text in {"mm", "millimeter", "millimeters", "millimetre", "millimetres"}:
        return value / MM_PER_INCH
    if text in {"cm", "centimeter", "centimeters", "centimetre", "centimetres"}:
        return value / 2.54
    if text in {"pt", "point", "points"}:
        return value / PT_PER_INCH
    if text in {"px", "pixel", "pixels"}:
        raise ValueError("physical size unit 'px' cannot define a physical size without a DPI; use mm/cm/in/pt")
    raise ValueError(f"unsupported physical-size unit: {unit!r}")


def _normalize_color(value: Any, settings: Settings) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip().upper().replace(" ", "").replace("-", "")
    aliases = settings.get("colors.aliases", {})
    return aliases.get(text, text)


def _normalize_compression(value: Any, settings: Settings) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "compressed" if value else "none"
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = settings.get("compressions.aliases", {})
    return aliases.get(text, text)


def _parse_size(raw: Dict[str, Any], settings: Settings) -> Tuple[float, float, str, Dict[str, Any]]:
    # Unit-suffixed keys may be mixed (width_mm + height_in); each value keeps its own unit.
    suffixed_units = {"mm": MM_PER_INCH, "cm": 2.54, "in": 1.0, "pt": PT_PER_INCH}
    found: Dict[str, Tuple[float, str]] = {}
    for axis in ("width", "height"):
        for unit in suffixed_units:
            key = f"{axis}_{unit}"
            if key in raw and raw[key] is not None:
                found[axis] = (_number(raw[key], key), unit)
                break
    if "width" in found and "height" in found:
        (w, wu), (h, hu) = found["width"], found["height"]
        unit_label = wu if wu == hu else f"{wu}+{hu}"
        return (w / suffixed_units[wu], h / suffixed_units[hu], unit_label,
                {"width": w, "height": h, "unit": unit_label,
                 "width_in": w / suffixed_units[wu], "height_in": h / suffixed_units[hu]})

    container = _first(raw, settings.get("aliases.dimensions", ["physical_size", "dimensions", "size"]), {})
    for unit, key in (("mm", "size_mm"), ("cm", "size_cm"), ("in", "size_in"), ("pt", "size_pt")):
        value = raw.get(key)
        if isinstance(value, (list, tuple)) and len(value) == 2:
            container = {"width": value[0], "height": value[1], "unit": unit}
            break
    if isinstance(container, str):
        match = re.fullmatch(r"\s*([-+0-9.eE]+)\s*[x×]\s*([-+0-9.eE]+)\s*([A-Za-z]+)\s*", container)
        if match:
            container = {"width": match.group(1), "height": match.group(2), "unit": match.group(3)}
    if isinstance(container, (list, tuple)) and len(container) == 2:
        container = {"width": container[0], "height": container[1]}
    if not isinstance(container, dict):
        container = {}
    width = _first(container, settings.get("aliases.width", ["width", "w"]), _first(raw, ["width", "physical_width"]))
    height = _first(container, settings.get("aliases.height", ["height", "h"]), _first(raw, ["height", "physical_height"]))
    unit = str(_first(container, settings.get("aliases.unit", ["unit", "units"]),
                      _first(raw, ["unit", "size_unit"], "in")))
    if width is None or height is None:
        raise ValueError("requirements must specify the physical width and height (no size found)")
    w, h = _number(width, "width"), _number(height, "height")
    return _unit_to_inches(w, unit), _unit_to_inches(h, unit), unit, {"width": w, "height": h, "unit": unit}


def _parse_limit_bytes(raw: Dict[str, Any], settings: Settings) -> Optional[int]:
    for key, factor in settings.get("aliases.size_caps", []):
        if key in raw and raw[key] is not None:
            return int(_number(raw[key], key) * factor)
    limit = _first(raw, ["file_size_limit", "max_file_size"])
    if isinstance(limit, str):
        match = re.fullmatch(r"\s*(?:<=?|max(?:imum)?)?\s*([-+0-9.eE]+)\s*(B|KB|KIB|MB|MIB)\s*", limit, re.I)
        if match:
            factors = {"B": 1, "KB": 1024, "KIB": 1024, "MB": 1048576, "MIB": 1048576}
            return int(_number(match.group(1), "file_size_limit") * factors[match.group(2).upper()])
    if isinstance(limit, dict):
        value = _first(limit, ["max", "value", "size"])
        unit = str(_first(limit, ["unit", "units"], "bytes")).lower()
        factors = {"b": 1, "byte": 1, "bytes": 1, "kb": 1024, "kib": 1024, "mb": 1048576, "mib": 1048576}
        if value is not None and unit in factors:
            return int(_number(value, "file_size_limit") * factors[unit])
    return None


def normalize_requirements(raw: Any, settings: Settings, fallback_case_id: Optional[str] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    aliases = settings.get("aliases", {}) if settings.policy else {}
    technical, wrapper = _unwrap_requirements(raw, settings, aliases.get("case_id", ["case_id", "id"]))
    decisions: List[Dict[str, Any]] = []
    if wrapper["wrapper_path"]:
        decisions.append({"decision": "wrapper_unwrapped",
                          "chosen": ".".join(wrapper["wrapper_path"]) or "<root>",
                          "basis": "task.md §5 I1/I2: the case supplies a technical requirement JSON that may be nested; policy wrappers.container_keys"})
    if not technical and isinstance(raw, dict):
        technical = dict(raw)
        decisions.append({"decision": "technical_object_fallback",
                          "chosen": "root object used as the technical requirements",
                          "basis": "no requirement key was recognised in the payload; the root is used and unverifiable fields are reported in uncertainties"})
    technical = dict(technical)
    if not _first(technical, aliases.get("case_id", ["case_id", "id"])):
        inherited = wrapper.get("case_id_from_wrapper") or _first(raw, aliases.get("case_id", ["case_id", "id"]))
        if inherited is not None:
            technical["case_id"] = inherited
            decisions.append({"decision": "case_id_inherited", "chosen": str(inherited),
                              "basis": "result_contract.case_id_nonempty_string; wrapper ancestor case id"})

    file_name = _first(technical, aliases.get("file_name", ["file_name", "filename", "output_file"]))
    if not file_name:
        raise ValueError("requirements must specify the artwork file_name")
    original_name = str(file_name)
    safe_name = Path(original_name).name
    if safe_name != original_name or safe_name in {"", ".", ".."}:
        safe_name = safe_name or "artwork"
        decisions.append({"decision": "file_name_sanitised", "chosen": safe_name, "original": original_name,
                          "basis": "runtime_contract.artwork_name_source: the artwork is named by file_name; directory parts are dropped so the run cannot write outside the output dir"})

    extensions = settings.get("formats.extensions", {"tiff": ["tif", "tiff"], "pdf": ["pdf"], "eps": ["eps", "ps"]})
    ext_map = {ext: fmt for fmt, exts in extensions.items() for ext in exts}
    suffix = Path(safe_name).suffix.lower().lstrip(".")
    fmt_field = _first(technical, aliases.get("format", ["format", "file_format"]))
    fmt_field = str(fmt_field).strip().lower().lstrip(".") if fmt_field else None
    if fmt_field == "tif":
        fmt_field = "tiff"
    if suffix in ext_map:
        fmt = ext_map[suffix]
        if fmt_field and fmt_field != fmt:
            decisions.append({"decision": "format_conflict", "chosen": fmt,
                              "basis": "task.md §3-2 P2: file_name specifies the name and format; formats.file_name_extension_authoritative"})
        suffix_used = suffix
    elif fmt_field:
        fmt = fmt_field
        suffix_used = suffix
        if suffix and suffix not in ext_map:
            decisions.append({"decision": "extension_not_a_supported_artwork_extension", "chosen": f"write {fmt} bytes under {safe_name}",
                              "basis": "formats.supported: only TIFF/PDF/EPS are supported; the requested name is kept and the container is reported in uncertainties"})
    else:
        raise ValueError(f"cannot determine the target format from file_name {safe_name!r}")
    if fmt not in settings.get("formats.supported", ["tiff", "pdf", "eps"]):
        raise ValueError(f"unsupported format {fmt!r}; expected TIFF, PDF, or EPS (task.md §5 I4)")

    width_in, height_in, source_unit, requested_size = _parse_size(technical, settings)
    dpi_value = _first(technical, aliases.get("dpi", ["dpi", "resolution_dpi", "resolution", "ppi"]))
    if isinstance(dpi_value, dict):
        dpi_value = _first(dpi_value, ["dpi", "value", "x", "horizontal"])
    dpi = _number(dpi_value if dpi_value is not None else 300, "dpi")

    color = _normalize_color(_first(technical, aliases.get("color", ["color_mode", "color_space", "colorspace"]), "RGB"), settings)
    if color not in settings.get("colors.supported", ["RGB", "RGBA", "CMYK", "GRAY"]):
        decisions.append({"decision": "color_mode_unrecognised", "chosen": str(color),
                          "basis": "colors.supported; the raw value is reported and the metric fails honestly instead of being coerced"})
    compression = _normalize_compression(_first(technical, aliases.get("compression", ["compression"]), None), settings)
    if compression is not None and compression not in settings.get("compressions.supported", []):
        decisions.append({"decision": "compression_unrecognised", "chosen": str(compression),
                          "basis": "compressions.supported; reported as measured against the request"})

    font_value = _first(technical, aliases.get("font_family", ["font_family", "font"]))
    if isinstance(font_value, list):
        font_family = [str(v) for v in font_value]
    elif font_value:
        font_family = [str(font_value)]
    else:
        font_family = []
    embed_fonts = _boolean(_first(technical, aliases.get("embed_fonts", ["embed_fonts"]), None), "embed_fonts", fmt in {"pdf", "eps"})
    vector_required = _boolean(_first(technical, aliases.get("vector", ["preserve_vector"]), None), "preserve_vector", fmt in {"pdf", "eps"})

    transparency_raw = _first(technical, aliases.get("transparency", ["transparency", "transparent"]), False)
    if isinstance(transparency_raw, str):
        text = transparency_raw.strip().lower()
        transparent = text in {"true", "yes", "allow", "allowed", "preserve", "preserved", "keep", "transparent"}
        flatten_transparency = text in {"flatten", "flattened", "opaque", "none", "false", "no", "drop", "discard"}
    else:
        transparent = _boolean(transparency_raw, "transparent", False)
        flatten_transparency = not transparent
    if color == "RGBA" and not transparent:
        # An alpha-bearing colour mode is an explicit transparency requirement.
        transparent, flatten_transparency = True, False
        decisions.append({"decision": "rgba_implies_preserve_transparency", "chosen": "preserve alpha",
                          "basis": "colors.supported: RGBA is the alpha-bearing mode, so requesting RGBA is a transparency requirement; the metric is then measured on the real alpha band"})
    if fmt == "eps" and not settings.get("formats.eps_preserves_live_alpha", False):
        if transparent and not flatten_transparency:
            decisions.append({"decision": "eps_alpha_flattened", "chosen": "flatten alpha before export",
                              "basis": "task.md §2 F3 + formats.eps_preserves_live_alpha=false: EPS cannot carry a live alpha channel, so the preserve request is reported as failed rather than claimed as success"})
        flatten_transparency = True

    min_line_width = _first(technical, aliases.get("line_width", ["min_line_width_pt"]))
    if min_line_width is None and isinstance(technical.get("line_width"), dict):
        min_line_width = _first(technical["line_width"], ["minimum", "min", "value"])
    min_line_width_pt = _number(min_line_width, "min_line_width_pt") if min_line_width is not None else None

    min_margin = _first(technical, aliases.get("content_margin", ["minimum_content_margin_px"]),
                        settings.get("margins.default_minimum_content_margin_px", 0))
    min_margin_px = float(min_margin or 0)
    if min_margin_px < 0:
        decisions.append({"decision": "negative_margin_clamped", "chosen": 0.0, "original": min_margin_px,
                          "basis": "margins.default_minimum_content_margin_px=0; a negative margin is treated as no margin"})
        min_margin_px = 0.0

    case_id = str(_first(technical, aliases.get("case_id", ["case_id", "id"]), fallback_case_id or "unknown-case")) or "unknown-case"

    normalized = {
        "raw": technical,
        "file_name": safe_name,
        "format": fmt,
        "width_in": width_in,
        "height_in": height_in,
        "requested_size": requested_size,
        "source_unit": source_unit,
        "dpi": dpi,
        "color_mode": color,
        "compression": compression,
        "font_family": font_family,
        "embed_fonts": embed_fonts,
        "vector_required": vector_required,
        "transparent": transparent,
        "flatten_transparency": flatten_transparency,
        "min_line_width_pt": min_line_width_pt,
        "max_file_size_bytes": _parse_limit_bytes(technical, settings),
        "auto_layout": _boolean(_first(technical, ["auto_layout", "prevent_clipping"]), "auto_layout", True),
        "layout_pad": float(_first(technical, ["layout_pad", "layout_padding"], settings.get("canvas.layout_pad_default", 0.6))),
        "background": str(_first(technical, ["background", "background_color"], "white")),
        "minimum_content_margin_px": min_margin_px,
        "case_id": case_id,
        "exceptional_fields": sorted(k for k in technical.keys() if k not in set(_known_requirement_keys(settings))),
        "wrapper": wrapper,
        "decisions": decisions,
    }
    return normalized, decisions, wrapper


def _known_requirement_keys(settings: Settings) -> List[str]:
    aliases = settings.get("aliases", {}) or {}
    keys: List[str] = []
    for value in aliases.values():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    keys.append(item)
                elif isinstance(item, (list, tuple)):
                    keys.extend(str(x) for x in item)
        elif isinstance(value, str):
            keys.append(value)
    keys.extend(["size_mm", "size_cm", "size_in", "size_pt", "compression_method",
                 "tiff_compression", "file_size_limit", "auto_layout", "prevent_clipping",
                 "layout_pad", "layout_padding", "background", "background_color", "output_contract",
                 "resources", "scoring", "notes", "description", "title", "instructions"])
    return keys


# --------------------------------------------------------------------------
# figure loading / preparation / export
# --------------------------------------------------------------------------
def load_figure(script_path: Path) -> Figure:
    script_path = script_path.resolve()
    if not script_path.is_file():
        raise FileNotFoundError(f"figure script not found: {script_path}")
    module_name = f"artwork_input_{abs(hash(str(script_path)))}"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load figure script: {script_path}")
    module = importlib.util.module_from_spec(spec)
    old_cwd = Path.cwd()
    added_path = False
    try:
        parent = str(script_path.parent)
        if parent not in sys.path:
            sys.path.insert(0, parent)
            added_path = True
        os.chdir(script_path.parent)
        spec.loader.exec_module(module)
        maker = getattr(module, "make_figure", None)
        if not callable(maker):
            raise ValueError("figure script must expose callable make_figure()")
        fig = maker()
    finally:
        os.chdir(old_cwd)
        if added_path:
            try:
                sys.path.remove(parent)
            except ValueError:
                pass
    if not isinstance(fig, Figure):
        raise TypeError(f"make_figure() returned {type(fig).__name__}, not matplotlib.figure.Figure")
    return fig


def configure_matplotlib(settings: Settings) -> Dict[str, Any]:
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    matplotlib.rcParams["pdf.compression"] = 9
    matplotlib.rcParams["savefig.bbox"] = "standard"
    matplotlib.rcParams["savefig.pad_inches"] = 0
    epoch = settings.get("determinism.source_date_epoch_default", 1577836800)
    env_name = settings.get("determinism.source_date_epoch_env", "SOURCE_DATE_EPOCH")
    if env_name:
        os.environ[env_name] = str(epoch)
    return {"determinism": {"source_date_epoch": int(epoch), "env": env_name,
                            "applied": os.environ.get(env_name) == str(epoch),
                            "basis": "determinism.vector_output_needs_source_date_epoch: matplotlib stamps PDF/EPS creation dates from the clock, which breaks byte-identical reports"},
            "rcparams": {"pdf.fonttype": 42, "ps.fonttype": 42, "savefig.bbox": "standard", "savefig.pad_inches": 0}}


def resolve_fonts(req: Dict[str, Any]) -> List[Dict[str, str]]:
    resolved: List[Dict[str, str]] = []
    if req["font_family"]:
        matplotlib.rcParams["font.family"] = req["font_family"]
        for family in req["font_family"]:
            try:
                path = font_manager.findfont(family, fallback_to_default=False)
                resolved.append({"requested": family, "path": Path(path).name,
                                 "resolved_family": font_manager.FontProperties(fname=path).get_name()})
            except Exception as exc:
                resolved.append({"requested": family, "error": f"{type(exc).__name__}: {exc}"})
    return resolved


def _positive_widths(fig: Figure) -> List[float]:
    widths: List[float] = []
    for artist in fig.findobj():
        try:
            if isinstance(artist, Line2D):
                values = [float(artist.get_linewidth())]
            elif isinstance(artist, Patch):
                values = [float(artist.get_linewidth())]
            elif isinstance(artist, Collection):
                values = [float(v) for v in artist.get_linewidths()]
            else:
                continue
            widths.extend(v for v in values if math.isfinite(v) and v > 0)
        except Exception:
            continue
    return widths


def _blend_rgba(color: Any, background: Any, alpha_multiplier: Optional[float] = None) -> Tuple[float, float, float, float]:
    foreground = to_rgba(color)
    bg = to_rgba(background)
    alpha = foreground[3] * (1.0 if alpha_multiplier is None else float(alpha_multiplier))
    return tuple(foreground[i] * alpha + bg[i] * (1.0 - alpha) for i in range(3)) + (1.0,)


def flatten_vector_alpha(fig: Figure, background: str) -> int:
    """Pre-composite common vector artist colours for formats without live alpha."""
    changed = 0
    for artist in fig.findobj():
        try:
            alpha = artist.get_alpha() if hasattr(artist, "get_alpha") else None
            if isinstance(artist, Line2D):
                rgba = to_rgba(artist.get_color())
                if rgba[3] < 1 or (alpha is not None and alpha < 1):
                    artist.set_color(_blend_rgba(rgba, background, alpha)); artist.set_alpha(1); changed += 1
            elif isinstance(artist, Patch):
                face, edge = artist.get_facecolor(), artist.get_edgecolor()
                if face is not None and len(face) == 4 and (face[3] < 1 or (alpha is not None and alpha < 1)):
                    artist.set_facecolor(_blend_rgba(face, background, alpha)); changed += 1
                if edge is not None and len(edge) == 4 and (edge[3] < 1 or (alpha is not None and alpha < 1)):
                    artist.set_edgecolor(_blend_rgba(edge, background, alpha)); changed += 1
                if alpha is not None and alpha < 1:
                    artist.set_alpha(1)
            elif isinstance(artist, Collection):
                faces, edges = artist.get_facecolors(), artist.get_edgecolors()
                if len(faces):
                    converted = [_blend_rgba(v, background, alpha) if v[3] < 1 or (alpha is not None and alpha < 1) else v for v in faces]
                    if any(tuple(a) != tuple(b) for a, b in zip(converted, faces)):
                        artist.set_facecolors(converted); changed += 1
                if len(edges):
                    converted = [_blend_rgba(v, background, alpha) if v[3] < 1 or (alpha is not None and alpha < 1) else v for v in edges]
                    if any(tuple(a) != tuple(b) for a, b in zip(converted, edges)):
                        artist.set_edgecolors(converted); changed += 1
                if alpha is not None and alpha < 1:
                    artist.set_alpha(1)
            elif isinstance(artist, Text):
                rgba = to_rgba(artist.get_color())
                if rgba[3] < 1 or (alpha is not None and alpha < 1):
                    artist.set_color(_blend_rgba(rgba, background, alpha)); artist.set_alpha(1); changed += 1
        except Exception:
            continue
    return changed


def prepare_figure(fig: Figure, req: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    requested = (req["width_in"], req["height_in"])
    fig.set_size_inches(req["width_in"], req["height_in"], forward=True)
    if req["font_family"]:
        family = req["font_family"]
        for text in fig.findobj(match=Text):
            text.set_fontfamily(family)

    flattened_alpha_artists = flatten_vector_alpha(fig, req["background"]) if req["flatten_transparency"] else 0

    changed_widths = 0
    minimum = req["min_line_width_pt"]
    if minimum is not None:
        for artist in fig.findobj():
            try:
                if isinstance(artist, Line2D) and 0 < artist.get_linewidth() < minimum:
                    artist.set_linewidth(minimum); changed_widths += 1
                elif isinstance(artist, Patch) and 0 < artist.get_linewidth() < minimum:
                    artist.set_linewidth(minimum); changed_widths += 1
                elif isinstance(artist, Collection):
                    old = list(artist.get_linewidths())
                    if old:
                        new = [max(float(v), minimum) if float(v) > 0 else float(v) for v in old]
                        if new != old:
                            artist.set_linewidths(new); changed_widths += sum(a != b for a, b in zip(old, new))
            except Exception:
                continue

    layout_error = None
    layout_applied = False
    if req["auto_layout"]:
        try:
            fig.tight_layout(pad=max(req["layout_pad"], settings.get("canvas.layout_pad_minimum", 1.08)))
            layout_applied = True
        except Exception as exc:
            layout_error = str(exc)

    canvas_before = list(fig.get_size_inches())
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    canvas_after = [float(v) for v in fig.get_size_inches()]
    figure_box = fig.bbox
    out_of_bounds: List[Dict[str, Any]] = []
    for text in fig.findobj(match=Text):
        if not text.get_visible() or not text.get_text().strip():
            continue
        try:
            box = text.get_window_extent(renderer=renderer)
            anchor = text.get_transform().transform(text.get_position())
            anchor_inside = (figure_box.x0 - 0.5 <= anchor[0] <= figure_box.x1 + 0.5 and
                             figure_box.y0 - 0.5 <= anchor[1] <= figure_box.y1 + 0.5)
            crossing_left = figure_box.x0 - box.x0
            crossing_right = box.x1 - figure_box.x1
            crossing_bottom = figure_box.y0 - box.y0
            crossing_top = box.y1 - figure_box.y1
            crossing = max(crossing_left, crossing_right, crossing_bottom, crossing_top)
            tolerance = settings.get("tolerances.text_edge_crossing_px", 1.5)
            # Matplotlib keeps Tick Text objects for ticks outside the view interval;
            # such labels are never painted even though their extents exist.  Text
            # extents can also differ from painted pixels by a fraction of a pixel.
            # The extent is therefore recorded as source-side evidence only; the
            # written file's own content margins decide whether it is real clipping.
            if anchor_inside and crossing > tolerance:
                edges = {name: round(float(value), 3) for name, value in
                         (("left", crossing_left), ("right", crossing_right),
                          ("bottom", crossing_bottom), ("top", crossing_top)) if value > tolerance}
                out_of_bounds.append({"text": text.get_text()[:120], "crossing_px": round(float(crossing), 3),
                                      "edges": edges, "bbox_px": [box.x0, box.y0, box.x1, box.y1]})
        except Exception:
            continue
    widths = _positive_widths(fig)
    return {
        "requested_canvas_in": list(requested),
        "canvas_before_layout_in": canvas_before,
        "canvas_after_layout_in": canvas_after,
        "canvas_unchanged_by_layout": all(abs(a - b) <= 1e-9 for a, b in zip(canvas_before, canvas_after)),
        "layout_applied": layout_applied,
        "layout_error": layout_error,
        "line_widths_pt": widths,
        "minimum_line_width_pt": min(widths) if widths else None,
        "line_widths_raised": changed_widths,
        "flattened_alpha_artists": flattened_alpha_artists,
        "text_out_of_bounds": out_of_bounds,
        "canvas_measurement_method": "matplotlib Figure.get_size_inches() read before and after layout on the real figure object",
    }


def _tiff_compression_name(value: Optional[str], settings: Settings) -> str:
    mapping = settings.get("compressions.tiff_encoder", {})
    return mapping.get(value, mapping.get(None, "tiff_lzw") if value is None else (value or "tiff_lzw"))


def _render_figure_to_pil(fig: Figure, req: Dict[str, Any], settings: Settings) -> Tuple[Image.Image, Dict[str, Any]]:
    buffer = io.BytesIO()
    transparent = req["transparent"] and not req["flatten_transparency"]
    fig.savefig(buffer, format="png", dpi=req["dpi"], bbox_inches=None, pad_inches=0,
                transparent=transparent, facecolor=("none" if transparent else req["background"]))
    buffer.seek(0)
    image = Image.open(buffer)
    image.load()
    info: Dict[str, Any] = {"rendered_pixel_size": list(image.size),
                            "expected_pixel_size": [max(1, int(round(req["width_in"] * req["dpi"]))),
                                                     max(1, int(round(req["height_in"] * req["dpi"])))]}
    expected = tuple(info["expected_pixel_size"])
    if image.size != expected:
        delta = max(abs(image.width - expected[0]), abs(image.height - expected[1]))
        if delta <= settings.get("tolerances.raster_pixel_rounding_max_px", 1):
            resampling = getattr(Image, "Resampling", Image)
            image = image.resize(expected, resampling.LANCZOS)
            info["corrected"] = True
            info["corrected_delta_px"] = [expected[0] - info["rendered_pixel_size"][0], expected[1] - info["rendered_pixel_size"][1]]
        else:
            raise RuntimeError(f"rendered pixel dimensions {image.size} differ from expected {expected} by more than "
                               f"one pixel; refusing to relabel or upscale a rasterised file (task.md §5 B3)")
    return image, info


def _gs_executable() -> Optional[str]:
    return shutil.which("gs")


def export_file(fig: Figure, req: Dict[str, Any], target: Path, settings: Settings) -> Dict[str, Any]:
    fmt = req["format"]
    target.parent.mkdir(parents=True, exist_ok=True)
    details: Dict[str, Any] = {"format": fmt, "postprocess": None, "savefig": {"bbox_inches": None,
                              "pad_inches": settings.get("canvas.savefig_pad_inches", 0)},
                              "raster": None, "page_transform": None}
    if fmt == "tiff":
        image, render_info = _render_figure_to_pil(fig, req, settings)
        details["raster"] = render_info
        desired = req["color_mode"]
        if desired == "CMYK":
            if image.mode == "RGBA":
                base = Image.new("RGB", image.size, req["background"])
                base.paste(image, mask=image.getchannel("A")); image = base
            image = image.convert("CMYK")
        elif desired == "GRAY":
            image = image.convert("L")
        elif desired == "RGBA" and (req["transparent"] or not req["flatten_transparency"]):
            image = image.convert("RGBA")
        else:
            if image.mode == "RGBA" and (req["flatten_transparency"] or desired == "RGB"):
                base = Image.new("RGB", image.size, req["background"])
                base.paste(image, mask=image.getchannel("A")); image = base
            else:
                image = image.convert("RGB")
        compression = _tiff_compression_name(req["compression"], settings)
        image.save(target, format="TIFF", dpi=(req["dpi"], req["dpi"]), compression=compression)
        details.update({"pil_mode": image.mode, "tiff_compression_written": compression,
                        "resolution_tags_written": [req["dpi"], req["dpi"]]})
        return details

    transparent = req["transparent"] and not req["flatten_transparency"]
    save_kwargs = dict(format=fmt, dpi=req["dpi"], bbox_inches=None, pad_inches=0, transparent=transparent,
                       facecolor=("none" if transparent else req["background"]))
    with tempfile.TemporaryDirectory(prefix="artwork-export-") as tmp:
        initial = Path(tmp) / f"initial.{fmt}"
        fig.savefig(initial, **save_kwargs)
        requested_color = req["color_mode"]
        if requested_color in settings.get("vector_color_conversion.targets", ["CMYK", "GRAY"]):
            before = _structure_summary(initial, fmt, settings)
            postprocess: Dict[str, Any] = {
                "attempted": True, "requested": requested_color, "method": None, "verified": False,
                "attempts": [], "formulae": "resources/export-policy.json vector_color_conversion.formulae",
                "selection_basis": settings.get("vector_color_conversion.selection.rule"),
                "selection_order": settings.get("vector_color_conversion.selection.order"),
            }
            converted: Optional[Path] = None
            method: Optional[str] = None
            gs = _vector_color_ghostscript(settings)
            if gs:
                gs_out = Path(tmp) / f"ghostscript.{fmt}"
                gs_info = _ghostscript_color_convert(initial, gs_out, fmt, req, settings, gs)
                if gs_info.get("produced_file"):
                    if fmt == "eps":
                        gs_info["page_dsc_restored"] = _restore_eps_page_dsc(initial, gs_out)
                    verification = _verify_color_conversion(gs_out, fmt, requested_color, before, settings)
                    gs_info["verification"] = verification
                    if verification["verified"]:
                        converted, method = gs_out, "ghostscript-verified"
                else:
                    gs_info["consequence"] = "Ghostscript did not produce a usable file; the next path is tried"
                postprocess["attempts"].append(gs_info)
            else:
                postprocess["attempts"].append({
                    "attempted": False,
                    "reason": ("Ghostscript is absent" if _gs_executable() is None
                               else "Ghostscript was disabled for colour conversion"),
                    "policy_key": "dependencies.ghostscript_allowed",
                    "env_switch": settings.get("vector_color_conversion.selection.ghostscript_disable_env"),
                })
            if converted is None:
                python_out = Path(tmp) / f"python.{fmt}"
                try:
                    python_stats = python_color_convert(initial, python_out, fmt, requested_color, settings)
                    verification = _verify_color_conversion(python_out, fmt, requested_color, before, settings)
                    postprocess["attempts"].append({"attempted": True, "tool": "pure-python operator rewrite",
                                                    "stats": python_stats, "verification": verification})
                    if verification["verified"]:
                        converted, method = python_out, "python-operator-rewrite"
                except Exception as exc:
                    postprocess["attempts"].append({"attempted": True, "tool": "pure-python operator rewrite",
                                                    "error": f"{type(exc).__name__}: {exc}"})
            if converted is not None:
                if fmt == "eps":
                    target.write_text(converted.read_text(encoding="latin-1"), encoding="latin-1")
                else:
                    shutil.copy2(converted, target)
                postprocess["method"] = method
                postprocess["verified"] = True
                postprocess["authoritative_after_conversion"] = (
                    "physical size, font embedding and vector integrity are re-parsed from the converted file before it is written")
            else:
                shutil.copy2(initial, target)
                postprocess["consequence"] = ("no conversion path verified: the unconverted matplotlib file was kept and the "
                                              "colour metric is reported as failed")
            details["postprocess"] = postprocess
        else:
            shutil.copy2(initial, target)
            details["postprocess"] = None
    return details


# --------------------------------------------------------------------------
# Dependency-free CMYK / GRAY conversion for PDF and EPS vector output
# --------------------------------------------------------------------------
# The naive device-space formulae are published in resources/export-policy.json
# (vector_color_conversion.formulae) and repeated in resources/metric-catalog.md.
# Ghostscript is only used when it is present, enabled and its conversion
# verifies by re-parsing the written file; otherwise the pure-Python operator
# rewrite runs.  Nothing is ever claimed that did not verify (H7), and an RGB/RGBA
# requirement never triggers this code at all (H8).
PS_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
PDF_DELIMITERS = "()<>[]{}/%"
_COLOUR_ARITY = {"rg": 3, "RG": 3, "g": 1, "G": 1, "k": 4, "K": 4}


def _is_number(token: str) -> bool:
    return bool(re.fullmatch(PS_NUMBER, token))


def _clamp01(value: float, settings: Settings) -> float:
    low, high = settings.get("vector_color_conversion.formulae.output_clamp", [0.0, 1.0])
    return max(float(low), min(float(high), float(value)))


def _fmt_number(value: float, settings: Settings) -> str:
    digits = int(settings.get("vector_color_conversion.formulae.rounding_digits", 6))
    text = f"{round(float(value), digits):.6f}".rstrip("0").rstrip(".")
    return "0" if text in {"", "-0", "-0.0"} else text


def rgb_to_cmyk(r: float, g: float, b: float, settings: Settings) -> Tuple[float, float, float, float]:
    """K = 1 - max(R,G,B); C/M/Y = (1 - channel - K)/(1 - K); K = 1 edge returns C=M=Y=0."""
    k = 1.0 - max(r, g, b)
    if k >= 1.0 - 1e-12:
        return 0.0, 0.0, 0.0, 1.0
    divisor = 1.0 - k
    c = _clamp01((1.0 - r - k) / divisor, settings)
    m = _clamp01((1.0 - g - k) / divisor, settings)
    y = _clamp01((1.0 - b - k) / divisor, settings)
    return c, m, y, _clamp01(k, settings)


def rgb_to_gray(r: float, g: float, b: float, settings: Settings) -> float:
    """Rec.601 luma: 0.299*R + 0.587*G + 0.114*B (coefficients published in the policy)."""
    kr, kg, kb = settings.get("vector_color_conversion.formulae.rgb_to_gray_coefficients", [0.299, 0.587, 0.114])
    return _clamp01(float(kr) * r + float(kg) * g + float(kb) * b, settings)


def gray_to_cmyk(value: float, settings: Settings) -> Tuple[float, float, float, float]:
    return 0.0, 0.0, 0.0, _clamp01(1.0 - value, settings)


def cmyk_to_gray(c: float, m: float, y: float, k: float, settings: Settings) -> float:
    return _clamp01(1.0 - min(1.0, c + k, m + k, y + k), settings)


def _pdf_tokenise(text: str) -> List[str]:
    """Split a PDF content stream into tokens; strings, hex strings, names and
    delimiters stay intact so text and vector operators are never reinterpreted."""
    tokens: List[str] = []
    buffer: List[str] = []
    index = 0
    length = len(text)

    def flush() -> None:
        if buffer:
            tokens.append("".join(buffer))
            buffer.clear()

    while index < length:
        char = text[index]
        if char.isspace():
            flush(); index += 1; continue
        if char == "%":
            flush()
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char == "(":
            flush(); depth = 1; cursor = index + 1
            while cursor < length and depth:
                if text[cursor] == "\\":
                    cursor += 2; continue
                if text[cursor] == "(":
                    depth += 1
                elif text[cursor] == ")":
                    depth -= 1
                cursor += 1
            tokens.append(text[index:cursor]); index = cursor; continue
        if char == "<":
            flush()
            if text[index:index + 2] == "<<":
                tokens.append("<<"); index += 2; continue
            cursor = text.find(">", index)
            cursor = length if cursor < 0 else cursor + 1
            tokens.append(text[index:cursor]); index = cursor; continue
        if char == ">":
            flush()
            if text[index:index + 2] == ">>":
                tokens.append(">>"); index += 2; continue
            tokens.append(">"); index += 1; continue
        if char in "[]{}":
            flush(); tokens.append(char); index += 1; continue
        if char == "/":
            flush(); cursor = index + 1
            while cursor < length and not text[cursor].isspace() and text[cursor] not in "()<>[]{}/%":
                cursor += 1
            tokens.append(text[index:cursor]); index = max(cursor, index + 1); continue
        cursor = index
        while cursor < length and not text[cursor].isspace() and text[cursor] not in PDF_DELIMITERS:
            cursor += 1
        if cursor == index:  # defensive: never stall on an unexpected delimiter
            cursor = index + 1
        tokens.append(text[index:cursor]); index = cursor
    flush()
    return tokens


def _rewrite_pdf_tokens(tokens: List[str], target: str, settings: Settings) -> Tuple[List[str], Dict[str, Any]]:
    stats: Dict[str, Any] = {"streams_touched": 0, "rgb_operators_converted": 0, "gray_operators_converted": 0,
                             "cmyk_operators_converted": 0, "colour_space_declarations_rewritten": 0,
                             "unsupported_colour_operators": [], "unchanged_colour_operators": 0}
    spaces = settings.get("vector_color_conversion.pdf.colour_space_names",
                          {"RGB": "/DeviceRGB", "GRAY": "/DeviceGray", "CMYK": "/DeviceCMYK"})
    target_space = spaces.get(target)
    other_spaces = {name for key, name in spaces.items() if key != target}
    unsupported = set(settings.get("vector_color_conversion.pdf.unsupported_operators", ["sc", "scn", "SC", "SCN"]))
    out: List[str] = []
    numbers: List[str] = []
    run_start: Optional[int] = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _is_number(token):
            if not numbers:
                run_start = len(out)
            numbers.append(token)
            out.append(token)
            index += 1
            continue
        operator = token
        drop_operator = False
        if operator in unsupported:
            if operator not in stats["unsupported_colour_operators"]:
                stats["unsupported_colour_operators"].append(operator)
        elif run_start is not None and operator in _COLOUR_ARITY and len(numbers) >= _COLOUR_ARITY[operator]:
            arity = _COLOUR_ARITY[operator]
            values = [float(v) for v in numbers[-arity:]]
            replacement: Optional[List[str]] = None
            if target == "CMYK":
                if operator in {"rg", "RG"}:
                    converted = rgb_to_cmyk(*values, settings)
                    replacement = [_fmt_number(v, settings) for v in converted] + ["k" if operator == "rg" else "K"]
                    stats["rgb_operators_converted"] += 1
                elif operator in {"g", "G"}:
                    converted = gray_to_cmyk(values[0], settings)
                    replacement = [_fmt_number(v, settings) for v in converted] + ["k" if operator == "g" else "K"]
                    stats["gray_operators_converted"] += 1
            elif target == "GRAY":
                if operator in {"rg", "RG"}:
                    replacement = [_fmt_number(rgb_to_gray(*values, settings), settings), "g" if operator == "rg" else "G"]
                    stats["rgb_operators_converted"] += 1
                elif operator in {"k", "K"}:
                    replacement = [_fmt_number(cmyk_to_gray(*values, settings), settings), "g" if operator == "k" else "G"]
                    stats["cmyk_operators_converted"] += 1
            if replacement is not None:
                del out[run_start:len(out)]
                out.extend(replacement)
                drop_operator = True
            else:
                stats["unchanged_colour_operators"] += 1
        elif operator in {"cs", "CS"} and out and out[-1].startswith("/") and out[-1] in other_spaces and target_space:
            out[-1] = target_space
            stats["colour_space_declarations_rewritten"] += 1
        numbers = []
        run_start = None
        if not drop_operator:
            out.append(token)
        index += 1
    return out, stats


def _rewrite_pdf_content(text: str, target: str, settings: Settings) -> Tuple[str, Dict[str, Any]]:
    tokens = _pdf_tokenise(text)
    converted, stats = _rewrite_pdf_tokens(tokens, target, settings)
    return " ".join(converted), stats


def _pdf_content_refs(data: bytes) -> List[int]:
    refs = [int(match.group(1)) for match in re.finditer(rb"/Contents\s+(\d+)\s+0\s+R", data)]
    for match in re.finditer(rb"/Contents\s*\[\s*((?:\d+\s+0\s+R\s*)+)\]", data):
        refs.extend(int(value) for value in re.findall(rb"(\d+)\s+0\s+R", match.group(1)))
    return sorted(set(refs))


def _shift_offsets(edits: List[Tuple[int, int, bytes]]) -> List[Tuple[int, int]]:
    return sorted((start, len(blob) - (stop - start)) for start, stop, blob in edits)


def _pdf_xref_edits(data: bytes, deltas: List[Tuple[int, int]]) -> List[Tuple[int, int, bytes]]:
    """Rewrite the classic xref table and startxref so the patched file stays
    strictly parseable (no stale-offset warnings in strict readers)."""
    def shifted(offset: int) -> int:
        return offset + sum(delta for position, delta in deltas if position < offset)

    entries = []
    table = re.search(rb"\nxref\r?\n(\d+)\s+(\d+)\r?\n", data)
    if table:
        entry_pattern = re.compile(rb"(\d{10})\s(\d{5})\s([nf])\s*")
        position = table.end()
        for _ in range(int(table.group(2))):
            match = entry_pattern.match(data, position)
            if match is None:
                break
            if match.group(3) == b"n":
                entries.append((match.start(1), match.end(1), b"%010d" % shifted(int(match.group(1)))))
            position = match.end()
    trailer_start = re.search(rb"startxref\r?\n(\d+)", data)
    if trailer_start:
        entries.append((trailer_start.start(1), trailer_start.end(1),
                        str(shifted(int(trailer_start.group(1)))).encode("latin-1")))
    return entries


def _apply_edits(data: bytes, edits: List[Tuple[int, int, bytes]]) -> bytes:
    ordered = sorted(edits, key=lambda item: item[0])
    for index in range(1, len(ordered)):
        if ordered[index][0] < ordered[index - 1][1]:
            raise ValueError("internal error: overlapping PDF edits")
    body = bytearray(data)
    for start, stop, blob in sorted(edits, key=lambda item: item[0], reverse=True):
        body[start:stop] = blob
    return bytes(body)


def _python_convert_pdf(initial: Path, out: Path, target: str, settings: Settings) -> Dict[str, Any]:
    """Rewrite only the /Contents streams referenced by the page objects."""
    import zlib

    data = initial.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise ValueError("not a PDF file")
    references = _pdf_content_refs(data)
    if not references:
        raise ValueError("no /Contents stream reference found to rewrite")
    edits: List[Tuple[int, int, bytes]] = []
    stats: Dict[str, Any] = {"format": "pdf", "content_streams_referenced": len(references), "streams_rewritten": 0,
                             "rgb_operators_converted": 0, "gray_operators_converted": 0, "cmyk_operators_converted": 0,
                             "colour_space_declarations_rewritten": 0, "unsupported_colour_operators": [],
                             "length_objects_patched": 0, "xref_entries_repaired": 0}
    for obj in references:
        header = re.search(rb"\b%d 0 obj" % obj, data)
        if header is None:
            continue
        stream_match = re.compile(rb"stream\r?\n").search(data, header.end())
        if stream_match is None:
            continue
        end = data.find(b"endstream", stream_match.end())
        if end < 0:
            continue
        dictionary = data[header.end():stream_match.start()]
        payload = data[stream_match.end():end]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        elif payload.endswith((b"\n", b"\r")):
            payload = payload[:-1]
        flate = b"/FlateDecode" in dictionary
        if flate:
            try:
                decoded = zlib.decompress(payload)
            except Exception as exc:
                raise ValueError(f"cannot inflate the content stream of object {obj}: {type(exc).__name__}: {exc}")
        else:
            decoded = payload
        text, stream_stats = _rewrite_pdf_content(decoded.decode("latin-1"), target, settings)
        for key in ("rgb_operators_converted", "gray_operators_converted", "cmyk_operators_converted",
                    "colour_space_declarations_rewritten"):
            stats[key] += stream_stats[key]
        for operator in stream_stats["unsupported_colour_operators"]:
            if operator not in stats["unsupported_colour_operators"]:
                stats["unsupported_colour_operators"].append(operator)
        new_bytes = text.encode("latin-1")
        new_payload = zlib.compress(new_bytes, 9) if flate else new_bytes
        edits.append((stream_match.end(), end + len(b"endstream"),
                      data[stream_match.end():stream_match.end()] + new_payload + b"\nendstream"))
        indirect = re.search(rb"/Length (\d+) 0 R", dictionary)
        direct = re.search(rb"/Length (\d+)(?!\d)", dictionary)
        if indirect:
            length_obj = int(indirect.group(1))
            length_match = re.search(rb"\b%d 0 obj(\s*)(\d+)(\s*)endobj" % length_obj, data)
            if length_match is None:
                raise ValueError(f"cannot patch the indirect /Length object {length_obj}")
            edits.append((length_match.start(), length_match.end(),
                          f"{length_obj} 0 obj {len(new_payload)} endobj".encode("latin-1")))
            stats["length_objects_patched"] += 1
        elif direct:
            start = header.end() + direct.start(1)
            stop = header.end() + direct.end(1)
            edits.append((start, stop, str(len(new_payload)).encode("latin-1")))
        stats["streams_rewritten"] += 1
    if not edits:
        raise ValueError("no rewritable content stream found")
    xref_edits = _pdf_xref_edits(data, _shift_offsets(edits))
    stats["xref_entries_repaired"] = len(xref_edits)
    body = _apply_edits(data, edits + xref_edits)
    out.write_bytes(body)
    return stats


def _rewrite_eps_text(text: str, target: str, settings: Settings) -> Tuple[str, Dict[str, Any]]:
    stats: Dict[str, Any] = {"format": "eps", "rgb_operators_converted": 0, "gray_operators_converted": 0,
                             "cmyk_operators_converted": 0, "protected_sections": 0,
                             "unsupported_colour_operators": []}
    protected: List[Tuple[int, int]] = []
    for pattern in (r"%%BeginFont:.*?%%EndFont", r"%%BeginData:.*?%%EndData", r"%%BeginBinary:.*?%%EndBinary"):
        protected.extend((match.start(), match.end()) for match in re.finditer(pattern, text, re.S))
    stats["protected_sections"] = len(protected)
    rgb_pattern = re.compile(rf"(?m)(^[ \t]*)({PS_NUMBER})[ \t]+({PS_NUMBER})[ \t]+({PS_NUMBER})[ \t]+setrgbcolor(?=[ \t\n]|$)")
    gray_pattern = re.compile(rf"(?m)(^[ \t]*)({PS_NUMBER})[ \t]+setgray(?=[ \t\n]|$)")
    cmyk_pattern = re.compile(rf"(?m)(^[ \t]*)({PS_NUMBER})[ \t]+({PS_NUMBER})[ \t]+({PS_NUMBER})[ \t]+({PS_NUMBER})[ \t]+setcmykcolor(?=[ \t\n]|$)")

    def convert_rgb(match: re.Match) -> str:
        values = [float(match.group(i)) for i in (2, 3, 4)]
        indent = match.group(1)
        if target == "CMYK":
            c, m, y, k = rgb_to_cmyk(*values, settings)
            stats["rgb_operators_converted"] += 1
            return f"{indent}{_fmt_number(c, settings)} {_fmt_number(m, settings)} {_fmt_number(y, settings)} {_fmt_number(k, settings)} setcmykcolor"
        gray = rgb_to_gray(*values, settings)
        stats["rgb_operators_converted"] += 1
        return f"{indent}{_fmt_number(gray, settings)} setgray"

    def convert_gray(match: re.Match) -> str:
        value = float(match.group(2))
        indent = match.group(1)
        if target == "CMYK":
            c, m, y, k = gray_to_cmyk(value, settings)
            stats["gray_operators_converted"] += 1
            return f"{indent}0 0 0 {_fmt_number(k, settings)} setcmykcolor"
        return match.group(0)  # a GRAY requirement keeps setgray untouched

    def convert_cmyk(match: re.Match) -> str:
        values = [float(match.group(i)) for i in (2, 3, 4, 5)]
        indent = match.group(1)
        if target == "GRAY":
            stats["cmyk_operators_converted"] += 1
            return f"{indent}{_fmt_number(cmyk_to_gray(*values, settings), settings)} setgray"
        return match.group(0)

    pieces: List[str] = []
    position = 0
    for start, stop in sorted(protected):
        if start > position:
            pieces.append(_apply_ps_substitutions(text[position:start], target, rgb_pattern, gray_pattern, cmyk_pattern,
                                                  convert_rgb, convert_gray, convert_cmyk))
        pieces.append(text[start:stop])
        position = max(position, stop)
    if position < len(text):
        pieces.append(_apply_ps_substitutions(text[position:], target, rgb_pattern, gray_pattern, cmyk_pattern,
                                             convert_rgb, convert_gray, convert_cmyk))
    return "".join(pieces), stats


def _apply_ps_substitutions(chunk: str, target: str, rgb_pattern, gray_pattern, cmyk_pattern,
                            convert_rgb, convert_gray, convert_cmyk) -> str:
    chunk = rgb_pattern.sub(convert_rgb, chunk)
    if target == "CMYK":
        chunk = gray_pattern.sub(convert_gray, chunk)
    elif target == "GRAY":
        chunk = cmyk_pattern.sub(convert_cmyk, chunk)
    return chunk


def _python_convert_eps(initial: Path, out: Path, target: str, settings: Settings) -> Dict[str, Any]:
    text, stats = _rewrite_eps_text(initial.read_text(encoding="latin-1"), target, settings)
    if not (stats["rgb_operators_converted"] + stats["gray_operators_converted"] + stats["cmyk_operators_converted"]):
        raise ValueError("no PostScript colour operator was rewritten")
    out.write_text(text, encoding="latin-1")
    return stats


def python_color_convert(initial: Path, out: Path, fmt: str, target: str, settings: Settings) -> Dict[str, Any]:
    """Dependency-free colour conversion for the two vector containers."""
    if target not in settings.get("vector_color_conversion.targets", ["CMYK", "GRAY"]):
        raise ValueError(f"pure-Python colour conversion does not target {target!r}")
    if target in settings.get("vector_color_conversion.never_for", ["RGB", "RGBA"]):
        raise ValueError("RGB/RGBA must never be rewritten")
    if fmt == "pdf":
        return _python_convert_pdf(initial, out, target, settings)
    if fmt == "eps":
        return _python_convert_eps(initial, out, target, settings)
    raise ValueError(f"pure-Python colour conversion supports PDF and EPS only, not {fmt!r}")


def _structure_summary(path: Path, fmt: str, settings: Settings) -> Dict[str, Any]:
    try:
        if fmt == "pdf":
            data = _pdf_data(path)
            return {"readable": data.get("pages", 0) > 0, "width_pt": data.get("width_pt"),
                    "height_pt": data.get("height_pt"), "color_operators": data.get("color_operators", {}),
                    "fonts_embedded": bool(data.get("all_fonts_embedded")), "content_bytes": data.get("content_bytes"),
                    "image_xobjects": data.get("image_xobjects")}
        data = _eps_data(path)
        return {"readable": bool(data.get("bbox_pt")), "width_pt": data.get("width_pt"), "height_pt": data.get("height_pt"),
                "color_operators": data.get("color_operators", {}), "fonts_embedded": bool(data.get("font_program_detected")),
                "vector_operator_count": data.get("vector_operator_count")}
    except Exception as exc:
        return {"readable": False, "error": f"{type(exc).__name__}: {exc}"}


def _verify_color_conversion(path: Path, fmt: str, target: str, before: Dict[str, Any],
                             settings: Settings) -> Dict[str, Any]:
    """Re-parse the converted file: physical size, fonts and vector content must
    survive, and the target space must be present with the competing space gone."""
    after = _structure_summary(path, fmt, settings)
    tolerance = float(settings.get("tolerances.vector_page_in_absolute", 0.01)) * PT_PER_INCH
    operators = after.get("color_operators") or {}
    checks = {
        "readable": after.get("readable") is True,
        "physical_size_preserved": (
            before.get("width_pt") is not None and after.get("width_pt") is not None and
            abs(float(before["width_pt"]) - float(after["width_pt"])) <= tolerance and
            abs(float(before["height_pt"]) - float(after["height_pt"])) <= tolerance),
        "target_space_present": operators.get(target, 0) > 0,
        "competing_space_absent": all(operators.get(space, 0) == 0
                                      for space in ("RGB",) if space != target) and
                                  (target == "CMYK" or operators.get("CMYK", 0) == 0),
        "fonts_not_lost": bool(after.get("fonts_embedded")) or not before.get("fonts_embedded"),
        "vector_not_lost": (after.get("content_bytes") or 0) > 0 if fmt == "pdf"
        else (after.get("vector_operator_count") or 0) >= max(1, (before.get("vector_operator_count") or 0) * 9 // 10),
    }
    return {"verified": all(checks.values()), "checks": checks, "before": before, "after": after}


def _vector_color_ghostscript(settings: Settings) -> Optional[str]:
    """Ghostscript is usable for colour conversion only when present and enabled."""
    if not settings.get("dependencies.ghostscript_allowed", True):
        return None
    disable_env = settings.get("vector_color_conversion.selection.ghostscript_disable_env",
                               "ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT")
    if disable_env and os.environ.get(disable_env):
        return None
    return _gs_executable()


def _ghostscript_color_convert(initial: Path, converted: Path, fmt: str, req: Dict[str, Any],
                               settings: Settings, gs: str) -> Dict[str, Any]:
    strategy = "CMYK" if req["color_mode"] == "CMYK" else "Gray"
    process_model = "/DeviceCMYK" if req["color_mode"] == "CMYK" else "/DeviceGray"
    device = "pdfwrite" if fmt == "pdf" else "eps2write"
    command = [gs, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", f"-sDEVICE={device}",
               "-dEmbedAllFonts=true", "-dSubsetFonts=true", f"-sColorConversionStrategy={strategy}",
               f"-dProcessColorModel={process_model}", f"-sOutputFile={converted}", str(initial)]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=120)
    return {"attempted": True, "tool": Path(gs).name, "returncode": completed.returncode,
            "argv_tail": [Path(a).name for a in command[:-2]] + ["<output>", "<input>"],
            "stderr_tail": completed.stderr[-1500:], "produced_file": converted.exists() and converted.stat().st_size > 0}


def _restore_eps_page_dsc(initial: Path, converted: Path) -> str:
    """Ghostscript recomputes an ink bounding box; restore matplotlib's exact page
    DSC so the requested physical size stays authoritative."""
    original_text = initial.read_text(encoding="latin-1")
    converted_text = converted.read_text(encoding="latin-1")
    restored = []
    for label in ("BoundingBox", "HiResBoundingBox"):
        source_match = re.search(rf"^%%{label}:.*$", original_text, re.M)
        if source_match:
            converted_text = re.sub(rf"^%%{label}:.*$", source_match.group(0), converted_text, count=1, flags=re.M)
            restored.append(label)
    converted.write_text(converted_text, encoding="latin-1")
    return ", ".join(restored)


def _content_bbox(image: Image.Image, alpha_max: int = 32, min_fraction: float = 0.01) -> Optional[List[int]]:
    """Bounding box of visible content in the real rendered/decoded pixels.

    A channel is used only when the render really has a transparent background:
    a meaningful share of pixels must be (near) fully transparent.  An opaque
    render (for example a PDF whose page background was painted white) falls back
    to a difference against the real corner pixel, so a filled background does not
    masquerade as content that reaches every edge.
    """
    if "A" in image.getbands():
        alpha = image.getchannel("A")
        histogram = alpha.histogram()
        transparent = sum(histogram[: alpha_max + 1])
        total = image.size[0] * image.size[1]
        if total and transparent / total >= min_fraction:
            box = alpha.getbbox()
            if box is not None:
                return list(box)
    rgba = image.convert("RGBA")
    background = rgba.getpixel((0, 0))
    flat = Image.new("RGBA", rgba.size, background)
    composed = Image.alpha_composite(flat, rgba)
    difference = ImageChops.difference(composed.convert("RGB"), Image.new("RGB", rgba.size, background[:3]))
    box = difference.getbbox()
    return list(box) if box else None


def _render_vector(path: Path, dpi: float) -> Tuple[Optional[Image.Image], Dict[str, Any]]:
    info: Dict[str, Any] = {"method": None, "error": None, "dpi": dpi}
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        doc = fitz.open(path)
        if len(doc) < 1:
            raise RuntimeError("document has no pages")
        page = doc[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=True)
        image = Image.open(io.BytesIO(pix.tobytes("png"))); image.load()
        info.update({"method": "PyMuPDF", "pages": len(doc), "renderer_version": getattr(fitz, "__version__", None)})
        doc.close()
        return image, info
    except Exception as first:
        gs = _gs_executable()
        if not gs:
            info["error"] = f"PyMuPDF: {type(first).__name__}: {first}; Ghostscript not present"
            return None, info
        try:
            with tempfile.TemporaryDirectory(prefix="artwork-render-") as tmp:
                png = Path(tmp) / "page.png"
                cmd = [gs, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dFirstPage=1", "-dLastPage=1"]
                if path.suffix.lower() in {".eps", ".ps"}:
                    cmd.append("-dEPSCrop")
                cmd.extend(["-sDEVICE=pngalpha", f"-r{dpi:g}", f"-sOutputFile={png}", str(path)])
                run = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if run.returncode != 0 or not png.exists():
                    raise RuntimeError(run.stderr[-2000:])
                image = Image.open(png); image.load()
                info.update({"method": "Ghostscript", "returncode": run.returncode})
                return image.copy(), info
        except Exception as second:
            info["error"] = f"PyMuPDF: {type(first).__name__}: {first}; Ghostscript: {type(second).__name__}: {second}"
            return None, info


def _pdf_raster_native_pixels(data: bytes) -> List[List[Optional[int]]]:
    """Native /Width×/Height of every embedded raster image XObject."""
    found: List[List[Optional[int]]] = []
    for match in re.finditer(rb"<<[^<]*?/Subtype\s*/Image[^>]*?>>", data, re.S):
        block = match.group(0)
        width = re.search(rb"/Width\s+(\d+)", block)
        height = re.search(rb"/Height\s+(\d+)", block)
        if width or height:
            found.append([int(width.group(1)) if width else None, int(height.group(1)) if height else None])
    return found


def _pdf_data_pypdf(path: Path) -> Dict[str, Any]:
    from pypdf import PdfReader
    reader = PdfReader(str(path), strict=False)
    if not reader.pages:
        raise ValueError("PDF has no pages")
    page = reader.pages[0]
    box = page.mediabox
    width_pt, height_pt = float(box.width), float(box.height)
    content = page.get_contents()
    content_bytes = content.get_data() if content is not None else b""
    resources = page.get("/Resources", {})
    try:
        resources = resources.get_object()
    except Exception:
        pass
    fonts = []
    embedded = []
    font_dict = resources.get("/Font", {}) if hasattr(resources, "get") else {}
    try:
        font_dict = font_dict.get_object()
    except Exception:
        pass
    for key, ref in getattr(font_dict, "items", lambda: [])():
        try:
            font = ref.get_object()
            base = str(font.get("/BaseFont", key))
            descriptor = font.get("/FontDescriptor")
            if descriptor is None:
                descendants = font.get("/DescendantFonts", [])
                if descendants:
                    descendant = descendants[0].get_object()
                    descriptor = descendant.get("/FontDescriptor")
            is_embedded = False
            if descriptor is not None:
                descriptor = descriptor.get_object()
                is_embedded = any(descriptor.get(k) is not None for k in ("/FontFile", "/FontFile2", "/FontFile3"))
            fonts.append(base)
            embedded.append(is_embedded)
        except Exception:
            fonts.append(str(key)); embedded.append(False)
    xobjects = resources.get("/XObject", {}) if hasattr(resources, "get") else {}
    try:
        xobjects = xobjects.get_object()
    except Exception:
        pass
    image_xobjects = 0
    for _, ref in getattr(xobjects, "items", lambda: [])():
        try:
            if ref.get_object().get("/Subtype") == "/Image":
                image_xobjects += 1
        except Exception:
            pass
    widths = [float(m.group(1)) for m in re.finditer(rb"(?<![\d.])([0-9]*\.?[0-9]+)\s+w(?:\s|$)", content_bytes)]
    color_ops = {
        "CMYK": len(re.findall(rb"\s[kK](?:\s|$)", b" " + content_bytes)),
        "RGB": len(re.findall(rb"\s(?:rg|RG)(?:\s|$)", b" " + content_bytes)),
        "GRAY": len(re.findall(rb"\s[gG](?:\s|$)", b" " + content_bytes)),
    }
    active = [k for k, v in color_ops.items() if v]
    color = active[0] if len(active) == 1 else ("MIXED" if active else "UNKNOWN")
    transparency = b"/SMask" in path.read_bytes() or b"/Transparency" in path.read_bytes()
    return {
        "pages": len(reader.pages), "width_pt": width_pt, "height_pt": height_pt,
        "fonts": fonts, "font_embedded_flags": embedded,
        "all_fonts_embedded": (not fonts) or all(embedded), "image_xobjects": image_xobjects,
        "line_widths_pt": widths, "color_operators": color_ops, "color_mode": color,
        "transparency_detected": transparency, "content_bytes": len(content_bytes),
        "parse_method": "pypdf",
    }


def _pdf_data_builtin(path: Path) -> Dict[str, Any]:
    """Dependency-free structural inspection for Matplotlib-style PDFs."""
    import zlib

    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
        raise ValueError("invalid PDF header or missing EOF marker")
    boxes = re.findall(rb"/(?:MediaBox|CropBox)\s*\[\s*([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)\s*\]", data)
    if not boxes:
        raise ValueError("PDF page box not found")
    x0, y0, x1, y1 = (float(v) for v in boxes[0])
    streams: List[bytes] = []
    for match in re.finditer(rb"stream\r?\n", data):
        end = data.find(b"endstream", match.end())
        if end < 0:
            continue
        payload = data[match.end():end].rstrip(b"\r\n")
        dictionary = data[max(0, match.start() - 512):match.start()]
        if b"/FlateDecode" in dictionary:
            try:
                payload = zlib.decompress(payload)
            except Exception:
                continue
        streams.append(payload)
    content_bytes = b"\n".join(streams)
    fonts = [v.decode("latin-1", errors="replace") for v in re.findall(rb"/BaseFont\s*/([^\s/<>()\[\]]+)", data)]
    embedded_marker = any(marker in data for marker in (b"/FontFile ", b"/FontFile2 ", b"/FontFile3 "))
    embedded = [embedded_marker for _ in fonts]
    widths = [float(m.group(1)) for m in re.finditer(rb"(?<![\d.])([0-9]*\.?[0-9]+)\s+w(?:\s|$)", content_bytes)]
    color_ops = {
        "CMYK": len(re.findall(rb"\s[kK](?:\s|$)", b" " + content_bytes)),
        "RGB": len(re.findall(rb"\s(?:rg|RG)(?:\s|$)", b" " + content_bytes)),
        "GRAY": len(re.findall(rb"\s[gG](?:\s|$)", b" " + content_bytes)),
    }
    active = [key for key, value in color_ops.items() if value]
    color = active[0] if len(active) == 1 else ("MIXED" if active else "UNKNOWN")
    return {
        "pages": max(1, len(re.findall(rb"/Type\s*/Page\b", data))),
        "width_pt": x1 - x0, "height_pt": y1 - y0,
        "fonts": fonts, "font_embedded_flags": embedded,
        "all_fonts_embedded": (not fonts) or all(embedded),
        "image_xobjects": len(re.findall(rb"/Subtype\s*/Image\b", data)),
        "line_widths_pt": widths, "color_operators": color_ops, "color_mode": color,
        "transparency_detected": b"/SMask" in data or b"/Transparency" in data,
        "content_bytes": len(content_bytes), "parse_method": "built-in PDF structural parser",
    }


def _pdf_data(path: Path) -> Dict[str, Any]:
    try:
        data = _pdf_data_pypdf(path)
    except ImportError:
        data = _pdf_data_builtin(path)
    except Exception as first:
        try:
            data = _pdf_data_builtin(path)
            data["parser_warning"] = f"pypdf failed: {type(first).__name__}: {first}"
        except Exception:
            raise first
    data["raster_native_pixels"] = _pdf_raster_native_pixels(path.read_bytes())
    return data


def _eps_data(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    text = data.decode("latin-1", errors="replace")
    hires = re.search(r"^%%HiResBoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", text, re.M)
    normal = re.search(r"^%%BoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", text, re.M)
    match = hires or normal
    bbox = [float(v) for v in match.groups()] if match else None
    widths = [float(v) for v in re.findall(r"(?<![\d.])([0-9]*\.?[0-9]+)\s+setlinewidth", text)]
    color_ops = {
        "CMYK": len(re.findall(r"\bsetcmykcolor\b", text)),
        "RGB": len(re.findall(r"\bsetrgbcolor\b", text)),
        "GRAY": len(re.findall(r"\bsetgray\b", text)),
    }
    active = [k for k, v in color_ops.items() if v]
    color = active[0] if len(active) == 1 else ("MIXED" if active else "UNKNOWN")
    # Ghostscript's prolog defines several colour operators even when output was converted.
    # Its recorded invocation and process model are stronger evidence than raw token counts.
    if "sColorConversionStrategy=CMYK" in text and "/DeviceCMYK" in text:
        color = "CMYK"
    elif "sColorConversionStrategy=Gray" in text and "/DeviceGray" in text:
        color = "GRAY"
    fonts = sorted(set(re.findall(r"/([A-Za-z0-9_+.-]+)\s+(?:findfont|/FontName)", text)))
    embedded_markers = ("%%BeginFont" in text or "/FontType 42" in text or "/sfnts" in text)
    vector_count = sum(len(re.findall(pattern, text)) for pattern in (
        r"\bmoveto\b", r"\blineto\b", r"\bcurveto\b", r"\bstroke\b", r"\bfill\b",
        r"(?m)^\s*[-+0-9.]+\s+[-+0-9.]+\s+[ml]\s*$", r"(?m)^\s*[sS]\s*$",
    ))
    return {
        "bbox_pt": bbox,
        "width_pt": (bbox[2] - bbox[0]) if bbox else None,
        "height_pt": (bbox[3] - bbox[1]) if bbox else None,
        "line_widths_pt": widths, "color_operators": color_ops, "color_mode": color,
        "fonts": fonts, "font_program_detected": embedded_markers,
        "transparency_detected": False,
        "vector_operator_count": vector_count,
        "parse_method": "DSC and PostScript operator parser",
        "eof_marker": "%%EOF" in text[-4096:],
    }


def inspect_output(path: Path, req: Dict[str, Any], source_info: Optional[Dict[str, Any]],
                   settings: Settings) -> Dict[str, Any]:
    fmt = req["format"]
    measured: Dict[str, Any] = {"file_size_bytes": path.stat().st_size, "format": None, "readable": False}
    render_image: Optional[Image.Image] = None
    render_dpi = min(float(req["dpi"]), 300.0)
    if fmt == "tiff":
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
            render_image = im.copy()
            dpi = im.info.get("dpi", (None, None))
            if not isinstance(dpi, (tuple, list)):
                dpi = (dpi, dpi)
            compression = getattr(im, "compression", None) or im.info.get("compression")
            color = {"1": "GRAY", "L": "GRAY", "I": "GRAY", "F": "GRAY", "RGB": "RGB",
                     "RGBA": "RGBA", "CMYK": "CMYK"}.get(im.mode, im.mode)
            alpha = "A" in im.getbands()
            measured.update({
                "format": "TIFF", "readable": True, "pixel_width": im.width, "pixel_height": im.height,
                "dpi_x": float(dpi[0]) if dpi[0] else None, "dpi_y": float(dpi[1]) if dpi[1] else None,
                "width_in": im.width / float(dpi[0]) if dpi[0] else None,
                "height_in": im.height / float(dpi[1]) if dpi[1] else None,
                "mode": im.mode, "color_mode": color, "compression": str(compression).lower() if compression else "unknown",
                "transparency_detected": alpha,
                "render_dpi_used": float(dpi[0]) if dpi[0] else None,
                "measurement": "Pillow decode of the written TIFF (tags, mode, bands)",
            })
    elif fmt == "pdf":
        vector = _pdf_data(path)
        render_image, render = _render_vector(path, render_dpi)
        measured.update(vector)
        measured["render_dpi_used"] = render_dpi
        structurally_readable = vector.get("pages", 0) > 0 and vector.get("content_bytes", 0) > 0
        measured.update({"format": "PDF", "readable": structurally_readable,
                         "render_verified": render_image is not None, "render": render,
                         "width_in": vector["width_pt"] / PT_PER_INCH, "height_in": vector["height_pt"] / PT_PER_INCH})
    else:
        vector = _eps_data(path)
        render_image, render = _render_vector(path, render_dpi)
        measured.update(vector)
        measured["render_dpi_used"] = render_dpi
        structurally_readable = bool(vector.get("bbox_pt")) and vector.get("vector_operator_count", 0) > 0
        measured.update({"format": "EPS", "readable": structurally_readable,
                         "render_verified": render_image is not None, "render": render,
                         "width_in": vector["width_pt"] / PT_PER_INCH if vector["width_pt"] else None,
                         "height_in": vector["height_pt"] / PT_PER_INCH if vector["height_pt"] else None})

    if render_image is not None:
        box = _content_bbox(render_image,
                            alpha_max=int(settings.get("tolerances.content_bbox_near_transparent_alpha_max", 32)),
                            min_fraction=float(settings.get("tolerances.content_bbox_min_transparent_fraction", 0.01)))
        measured["render_pixel_size"] = list(render_image.size)
        measured["content_bbox_px"] = box
        if box:
            measured["content_margins_px"] = {
                "left": box[0], "top": box[1],
                "right": render_image.width - box[2], "bottom": render_image.height - box[3],
            }
            stat = ImageStat.Stat(render_image.convert("RGB"))
            measured["render_channel_extrema"] = [list(v) for v in stat.extrema]
        else:
            measured["content_margins_px"] = None
    if source_info:
        measured["source_figure_checks"] = source_info
    return measured


def _metric(required: Any, measured: Any, passed: bool, method: str, basis: str,
            note: Optional[str] = None) -> Dict[str, Any]:
    value = {"required": required, "measured": measured, "pass": bool(passed), "method": method, "basis": basis}
    if note:
        value["note"] = note
    return value


def _dependency_report(settings: Settings) -> Dict[str, Any]:
    report = {
        "matplotlib": None if MATPLOTLIB_IMPORT_ERROR is None else f"{type(MATPLOTLIB_IMPORT_ERROR).__name__}: {MATPLOTLIB_IMPORT_ERROR}",
        "Pillow": None if PILLOW_IMPORT_ERROR is None else f"{type(PILLOW_IMPORT_ERROR).__name__}: {PILLOW_IMPORT_ERROR}",
        "pypdf": "absent", "pymupdf": "absent", "ghostscript": _gs_executable() or "absent",
        "python": sys.version.split()[0],
        "pure_python_color_conversion": bool(settings.get("dependencies.pure_python_color_conversion", True)),
        "ghostscript_allowed_by_policy": bool(settings.get("dependencies.ghostscript_allowed", True)),
        "report_basis": "import probes and shutil.which performed during this run",
    }
    report["ghostscript_for_color_conversion"] = (
        "enabled" if _vector_color_ghostscript(settings) else
        ("disabled" if _gs_executable() else "absent"))
    try:
        import pypdf
        report["pypdf"] = getattr(pypdf, "__version__", "present")
    except Exception as exc:
        report["pypdf"] = f"absent ({type(exc).__name__})"
    try:
        import pymupdf as fitz
        report["pymupdf"] = getattr(fitz, "__version__", "present")
    except Exception:
        try:
            import fitz
            report["pymupdf"] = getattr(fitz, "__version__", "present")
        except Exception as exc:
            report["pymupdf"] = f"absent ({type(exc).__name__})"
    report["color_conversion_basis"] = settings.get("vector_color_conversion.selection.rule")
    return report


def build_preflight(req: Dict[str, Any], measured: Dict[str, Any], source_info: Dict[str, Any],
                    export_info: Dict[str, Any], runtime_warnings: List[str], target: Path,
                    settings: Settings, dependencies: Dict[str, Any]) -> Dict[str, Any]:
    fmt = req["format"]
    tol = settings.get("tolerances.physical_size_in_absolute", 0.002)
    cap = settings.get("tolerances.physical_size_in_max", 0.01)
    tolerance_in = max(tol, min(cap, 1.0 / req["dpi"] if fmt == "tiff" else cap))
    size_pass = (measured.get("width_in") is not None and measured.get("height_in") is not None and
                 abs(measured["width_in"] - req["width_in"]) <= tolerance_in and
                 abs(measured["height_in"] - req["height_in"]) <= tolerance_in)

    # ---- resolution -----------------------------------------------------
    if fmt == "tiff":
        dpi_pass = all(v is not None and abs(v - req["dpi"]) <= settings.get("tolerances.dpi_absolute", 1.0)
                       for v in (measured.get("dpi_x"), measured.get("dpi_y")))
        dpi_measured = {"dpi_x": measured.get("dpi_x"), "dpi_y": measured.get("dpi_y"),
                        "pixel_width": measured.get("pixel_width"), "pixel_height": measured.get("pixel_height"),
                        "effective_width_in": measured.get("width_in"), "effective_height_in": measured.get("height_in")}
    else:
        render_px = measured.get("render_pixel_size")
        page_in = (measured.get("width_in"), measured.get("height_in"))
        expected = None
        pixel_match = None
        if render_px and page_in[0] and page_in[1]:
            render_dpi = float(measured.get("render_dpi_used") or req["dpi"])
            expected = [max(1, int(round(page_in[0] * render_dpi))), max(1, int(round(page_in[1] * render_dpi)))]
            pixel_match = all(abs(a - b) <= 1 for a, b in zip(render_px, expected))
        rasters = measured.get("raster_native_pixels") or []
        dpi_measured = {
            "vector_page_in": {"width": page_in[0], "height": page_in[1]},
            "render_dpi_used": measured.get("render_dpi_used"),
            "render_pixel_size": render_px,
            "expected_pixel_size_at_render_dpi": expected,
            "render_pixel_match": pixel_match,
            "render_method": (measured.get("render") or {}).get("method"),
            "raster_image_xobjects": measured.get("image_xobjects"),
            "raster_native_pixels": rasters,
            "note": "vector pages have no single intrinsic DPI: the requested DPI was applied to a real render of the written file and compared with the expected pixel count; dpi only constrains embedded/rasterised artists",
        }
        if pixel_match is not None:
            dpi_pass = pixel_match
        elif not rasters and measured.get("image_xobjects", 0) in (0, None):
            dpi_pass = True
            dpi_measured["reason"] = "the written vector page contains no raster artist, so no DPI requirement is physically testable"
        else:
            dpi_pass = False
            dpi_measured["reason"] = ("the written vector page embeds raster content and no independent renderer (PyMuPDF or "
                                      "Ghostscript) was available to measure it; the value is reported as unverified rather than asserted")

    actual_color = measured.get("color_mode", "UNKNOWN")
    wanted_color = req["color_mode"]
    color_ops = measured.get("color_operators", {})
    color_pass = (wanted_color is None or actual_color == wanted_color or
                  (wanted_color == "RGB" and actual_color == "MIXED" and color_ops.get("CMYK", 0) == 0) or
                  (wanted_color == "CMYK" and actual_color == "MIXED" and color_ops.get("CMYK", 0) > 0 and color_ops.get("RGB", 0) == 0) or
                  (wanted_color == "GRAY" and actual_color in {"GRAY", "MIXED"} and color_ops.get("RGB", 0) == 0 and color_ops.get("CMYK", 0) == 0))

    compression_actual = measured.get("compression")
    if fmt == "tiff" and req["compression"]:
        expected = req["compression"]
        compression_pass = ((expected == "lzw" and "lzw" in str(compression_actual)) or
                            (expected == "deflate" and ("deflate" in str(compression_actual) or "zip" in str(compression_actual))) or
                            (expected == "none" and str(compression_actual) in {"raw", "none", "1"}) or
                            (expected == "jpeg" and "jpeg" in str(compression_actual)) or
                            (expected == "packbits" and "packbits" in str(compression_actual)) or
                            (expected == "compressed" and str(compression_actual) not in {"raw", "none", "1", "unknown"}))
        compression_measured = {"tag": compression_actual}
    else:
        compression_pass = True
        compression_measured = {"tag": compression_actual, "application": "vector container compression is implementation-specific"}

    if fmt == "pdf":
        fonts_measure = {"fonts": measured.get("fonts", []), "embedded": measured.get("font_embedded_flags", []),
                         "all_fonts_embedded": measured.get("all_fonts_embedded", False)}
        font_pass = (not req["embed_fonts"]) or measured.get("all_fonts_embedded", False)
    elif fmt == "eps":
        fonts_measure = {"fonts": measured.get("fonts", []), "font_program_detected": measured.get("font_program_detected", False)}
        font_pass = (not req["embed_fonts"]) or measured.get("font_program_detected", False)
    else:
        fonts_measure = {"raster_fonts": "font programs are not retained by TIFF",
                         "font_resolution": source_info.get("font_resolution", [])}
        font_pass = not any("error" in item for item in source_info.get("font_resolution", []))

    actual_alpha = bool(measured.get("transparency_detected", False))
    transparency_pass = (actual_alpha if req["transparent"] and not req["flatten_transparency"] else not actual_alpha)
    if fmt == "eps" and req["transparent"]:
        transparency_pass = False

    output_widths = [v for v in measured.get("line_widths_pt", []) if v > 0]
    epsilon = settings.get("tolerances.line_width_pt_epsilon", 1e-6)
    if req["min_line_width_pt"] is None:
        line_pass = True
    elif output_widths and fmt in {"pdf", "eps"}:
        line_pass = min(output_widths) + epsilon >= req["min_line_width_pt"]
    else:
        line_pass = source_info.get("minimum_line_width_pt") is not None and source_info["minimum_line_width_pt"] + epsilon >= req["min_line_width_pt"]
    line_measure = {
        "parsed_output_minimum_pt": min(output_widths) if output_widths else None,
        "parsed_output_stroke_count": len(output_widths),
        "source_figure_minimum_pt": source_info.get("minimum_line_width_pt"),
        "source_line_widths_raised": source_info.get("line_widths_raised"),
        "raster_effective_minimum_px": (source_info.get("minimum_line_width_pt") or 0) * req["dpi"] / PT_PER_INCH if fmt == "tiff" else None,
    }

    max_bytes = req["max_file_size_bytes"]
    file_size_pass = max_bytes is None or measured["file_size_bytes"] <= max_bytes

    vector_measure = {
        "image_xobjects": measured.get("image_xobjects"),
        "content_bytes": measured.get("content_bytes"),
        "vector_operator_count": measured.get("vector_operator_count"),
    }
    if req["vector_required"]:
        if fmt == "pdf":
            vector_pass = measured.get("content_bytes", 0) > 0
        elif fmt == "eps":
            vector_pass = measured.get("vector_operator_count", 0) > 0
        else:
            vector_pass = False
            vector_measure["reason"] = "TIFF is a raster container and cannot retain vector graphics or font programs"
    else:
        vector_pass = True

    margins = measured.get("content_margins_px")
    render_dpi = float(measured.get("render_dpi_used") or req["dpi"])
    required_margin_px = req["minimum_content_margin_px"] * (render_dpi / float(req["dpi"])) if req["dpi"] else req["minimum_content_margin_px"]
    margin_pass = req["minimum_content_margin_px"] <= 0
    if margins is not None:
        margin_pass = min(margins.values()) >= required_margin_px
    if measured.get("render_verified") or fmt == "tiff":
        nonempty_content = measured.get("content_bbox_px") is not None
        completeness_method = "decoded/rendered output bounds plus source renderer text extents"
    elif fmt == "pdf":
        nonempty_content = measured.get("content_bytes", 0) > 0
        completeness_method = "PDF page/content structural parse plus source renderer extents; no raster renderer available"
    else:
        nonempty_content = measured.get("vector_operator_count", 0) > 0
        completeness_method = "EPS DSC/operator structural parse plus source renderer extents; no raster renderer available"
    missing_glyph_warnings = [m for m in runtime_warnings if "glyph" in m.lower() and "missing" in m.lower()]
    # Text anchored inside the canvas whose painted extent crosses the canvas edge
    # is real clipping evidence (matplotlib would cut those pixels).  Text that sits
    # wholly outside the canvas is a dormant Tick Text object matplotlib never
    # paints, and prepare_figure already filters those out by anchor position.
    clipped_text = [item for item in (source_info.get("text_out_of_bounds") or [])]
    # A source extent can only be called real clipping when the written file agrees:
    # the render of the real file must show painted pixels reaching that same edge.
    # Otherwise it is a dormant/unpainted label (matplotlib keeps Tick Text objects
    # for ticks outside the view interval) and is reported as a diagnostic only.
    confirmed_clipping: List[Dict[str, Any]] = []
    dormant_extents: List[Dict[str, Any]] = []
    for item in clipped_text:
        edges = item.get("edges") or {}
        if margins and any(edges.get(edge) is not None and margins.get(edge) is not None and margins[edge] <= 1
                           for edge in edges):
            confirmed_clipping.append(item)
        else:
            dormant_extents.append(item)
    content_pass = (measured.get("readable", False) and nonempty_content and
                    not source_info.get("layout_error") and margin_pass and not missing_glyph_warnings and
                    not confirmed_clipping)

    # ---- canvas_exact ---------------------------------------------------
    page_box_in = (measured.get("width_in"), measured.get("height_in"))
    canvas_measured = {
        "requested_in": [req["width_in"], req["height_in"]],
        "canvas_in_before_layout": source_info.get("canvas_before_layout_in"),
        "canvas_in_after_layout": source_info.get("canvas_after_layout_in"),
        "canvas_unchanged_by_layout": source_info.get("canvas_unchanged_by_layout"),
        "exported_page_in": {"width": page_box_in[0], "height": page_box_in[1]},
        "savefig_bbox_inches_argument": export_info.get("savefig", {}).get("bbox_inches"),
        "pad_inches": export_info.get("savefig", {}).get("pad_inches"),
        "canvas_measurement_method": source_info.get("canvas_measurement_method"),
    }
    canvas_pass = (size_pass and source_info.get("canvas_unchanged_by_layout") is True and
                   export_info.get("savefig", {}).get("bbox_inches") is None)

    post = export_info.get("postprocess") or {}
    if post.get("attempted"):
        conversion = {"requested": post.get("requested"), "method": post.get("method"),
                      "verified": bool(post.get("verified")),
                      "selection_basis": post.get("selection_basis"),
                      "attempts": [{"tool": item.get("tool") or "not attempted",
                                    "attempted": item.get("attempted"), "verified": (item.get("verification") or {}).get("verified"),
                                    "reason": item.get("reason") or item.get("error") or item.get("consequence")}
                                   for item in (post.get("attempts") or [])]}
        color_method = ("Pillow mode or parsed vector colour operators; conversion path: "
                        f"{post.get('method') or 'none verified'} (verified={bool(post.get('verified'))})")
        color_basis = "task.md §2 F1 + resources/export-policy.json vector_color_conversion.selection"
    else:
        conversion = {"requested": wanted_color, "method": "none (RGB/RGBA are never rewritten)", "verified": True,
                      "selection_basis": "task.md §5 I4 + policy vector_color_conversion.never_for"}
        color_method = "Pillow mode or parsed vector colour operators"
        color_basis = "task.md §2 F1"

    metrics = {
        "format": _metric(req["format"].upper(), {"format": measured.get("format"), "file_name_suffix": Path(target.name).suffix},
                          measured.get("format") == req["format"].upper(), "container parser of the written file",
                          "task.md §2 F1; task.md §3-2 P2"),
        "readable": _metric(True, {"readable": measured.get("readable"), "render_verified": measured.get("render_verified"),
                                   "parse_method": measured.get("parse_method"), "render": measured.get("render")},
                            measured.get("readable", False),
                            "Pillow decode or vector structural parser; optional independent renderer", "task.md §2 F2"),
        "physical_size": _metric({"width_in": req["width_in"], "height_in": req["height_in"], "tolerance_in": tolerance_in,
                                  "requested": req["requested_size"]},
                                 {"width_in": measured.get("width_in"), "height_in": measured.get("height_in")},
                                 size_pass, "TIFF resolution tags plus pixel count, PDF MediaBox, or EPS BoundingBox",
                                 "task.md §2 F1"),
        "resolution": _metric({"dpi": req["dpi"]}, dpi_measured, dpi_pass,
                              "TIFF resolution tags; real DPI render of the written vector file plus raster XObject native pixels",
                              "task.md §2 F1/F3"),
        "color_mode": _metric(wanted_color, {"mode": actual_color, "operators": measured.get("color_operators"),
                                             "conversion": conversion},
                              color_pass, color_method, color_basis),
        "compression": _metric(req["compression"], compression_measured, compression_pass,
                               "TIFF Compression tag; not asserted for vector formats",
                               "task.md §2 F1", "vector compression is implementation-specific" if fmt != "tiff" else None),
        "fonts": _metric({"families": req["font_family"], "embedded_required": req["embed_fonts"]}, fonts_measure, font_pass,
                         "font resolution against the real font manager plus PDF/EPS font resource inspection", "task.md §2 F3"),
        "transparency": _metric({"preserve": req["transparent"] and not req["flatten_transparency"], "flatten": req["flatten_transparency"]},
                                {"alpha_channel": actual_alpha, "smask_or_transparency_resource": measured.get("transparency_detected")},
                                transparency_pass, "decoded alpha band or vector transparency resources",
                                "task.md §2 F3", "EPS cannot preserve live alpha" if fmt == "eps" and req["transparent"] else None),
        "line_width": _metric({"minimum_pt": req["min_line_width_pt"]}, line_measure, line_pass,
                              "parsed vector stroke operators; measured source figure widths for raster output", "task.md §2 F1"),
        "file_size": _metric({"maximum_bytes": max_bytes}, {"bytes": measured["file_size_bytes"]}, file_size_pass,
                             "filesystem stat of the written file", "task.md §2 F1"),
        "vector_integrity": _metric({"required": req["vector_required"]}, vector_measure, vector_pass,
                                    "PDF content stream or EPS PostScript operator parsing", "task.md §2 F3"),
        "content_complete": _metric({"nonempty": True, "no_text_painted_past_the_canvas_edge": True,
                                     "minimum_margin_px": req["minimum_content_margin_px"],
                                     "required_margin_px_at_render_dpi": required_margin_px},
                                    {"content_bbox_px": measured.get("content_bbox_px"), "margins_px": margins,
                                     "confirmed_clipping_from_written_file": confirmed_clipping,
                                     "dormant_text_extents_not_painted": dormant_extents,
                                     "text_out_of_bounds": source_info.get("text_out_of_bounds", []),
                                     "layout_error": source_info.get("layout_error"),
                                     "missing_glyph_warnings": missing_glyph_warnings, "warnings": runtime_warnings},
                                    content_pass, completeness_method, "task.md §2 F2"),
        "canvas_exact": _metric({"width_in": req["width_in"], "height_in": req["height_in"], "bbox_inches": None,
                                 "tight_bbox_allowed": False},
                                canvas_measured, canvas_pass,
                                "figure canvas size read on the real figure object plus page box of the written file",
                                "task.md §2 F1 + §5 B3 (no silent physical-size drift)"),
    }
    all_pass = all(item["pass"] for item in metrics.values())

    limitations = [
        "H5/raster line width: a raster file cannot prove semantic vector line widths; the report gives the measured source width and its effective rendered pixels instead.",
        "H2/external software: no compatibility claim is made for any application that was not actually run; the report records which renderer ran (if any).",
        "H3/native resolution: the report states native pixel sizes and never rewrites DPI tags or interpolates pixels to fake restored resolution.",
        "Content-completeness checks prove renderability, non-empty bounds, in-canvas text extents, margins and missing-glyph warnings; they do not replace scientific visual review.",
        "Unrecognised publisher-specific fields are retained in the input evidence and listed in uncertainties; they are not silently treated as satisfied.",
    ]
    if not dependencies.get("ghostscript") or dependencies.get("ghostscript") == "absent":
        limitations.append("CMYK/GRAY vector conversion requires Ghostscript; without it the colour metric is reported as failed, never as success.")
    if MATPLOTLIB_IMPORT_ERROR is not None or PILLOW_IMPORT_ERROR is not None:
        limitations.append("A required runtime dependency (matplotlib or Pillow) could not be imported in this run; every unmeasurable metric is reported as failed.")

    return {
        "schema_version": settings.get("preflight_contract.schema_version", "scientific-artwork-preflight/v1"),
        "tool": {"name": "export_artwork.py", "version": VERSION, "policy": settings.meta},
        "case_id": req["case_id"],
        "file": target.name,
        "metrics": metrics,
        "all_pass": all_pass,
        "status": "success" if all_pass else "partial",
        "measured_file": measured,
        "source_figure": {"canvas": {k: source_info.get(k) for k in ("requested_canvas_in", "canvas_before_layout_in",
                                                                     "canvas_after_layout_in", "canvas_unchanged_by_layout",
                                                                     "layout_applied", "layout_error")},
                          "line_widths_raised": source_info.get("line_widths_raised"),
                          "flattened_alpha_artists": source_info.get("flattened_alpha_artists"),
                          "text_out_of_bounds": source_info.get("text_out_of_bounds"),
                          "font_resolution": source_info.get("font_resolution"),
                          "determinism": source_info.get("determinism")},
        "export": export_info,
        "dependencies": dependencies,
        "decisions": req.get("decisions", []),
        "unrecognised_fields": req.get("exceptional_fields", []),
        "limitations": limitations,
    }


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _failure_metrics(metric_ids: Iterable[str], message: str, settings: Settings) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for name in metric_ids:
        result[name] = _metric(FAILURE_REQUIRED_LABELS.get(name, "configured requirement"), None, False,
                               "not measured because no artwork could be written", "task.md §3-2 P3", message)
    return result


def run(requirements_path: Path, figure_script: Path, output_dir: Path, strict_exit: bool = False) -> int:
    settings = load_policy()
    dependencies = _dependency_report(settings)
    output_dir.mkdir(parents=True, exist_ok=True)
    preflight_path = output_dir / "preflight.json"
    result_path = output_dir / "result.json"
    raw: Any = {}
    req: Optional[Dict[str, Any]] = None
    target: Optional[Path] = None
    fallback_case_id = requirements_path.stem or "unknown-case"
    metric_ids = settings.get("metric_ids", [])
    try:
        if not requirements_path.is_file():
            raise FileNotFoundError(f"requirements file not found: {requirements_path}")
        raw_value = json.loads(requirements_path.read_text(encoding="utf-8-sig"))
        raw = raw_value
        req, decisions, wrapper = normalize_requirements(raw, settings, fallback_case_id=fallback_case_id)
        target = output_dir / req["file_name"]
        for stale in (preflight_path, result_path, target):
            if stale.is_file() or stale.is_symlink():
                stale.unlink()
        if MATPLOTLIB_IMPORT_ERROR is not None:
            raise RuntimeError(f"matplotlib is required by the supplied make_figure() contract but could not be imported: {MATPLOTLIB_IMPORT_ERROR}")
        if PILLOW_IMPORT_ERROR is not None:
            raise RuntimeError(f"Pillow is required for raster encoding and artifact inspection but could not be imported: {PILLOW_IMPORT_ERROR}")
        config_info = configure_matplotlib(settings)
        fig = None
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                fig = load_figure(figure_script)
                source_info = prepare_figure(fig, req, settings)
                source_info["font_resolution"] = resolve_fonts(req)
                source_info.update(config_info)
                export_info = export_file(fig, req, target, settings)
            finally:
                if fig is not None:
                    plt.close(fig)
        post = export_info.get("postprocess") or {}
        dependencies["color_conversion"] = {
            "requested": req["color_mode"],
            "triggered": bool(post.get("attempted")),
            "selected_method": post.get("method"),
            "verified": bool(post.get("verified")) if post.get("attempted") else True,
            "ghostscript_present": _gs_executable() is not None,
            "ghostscript_used_for_conversion": (post.get("method") or "").startswith("ghostscript"),
            "pure_python_rewrite_available": bool(settings.get("dependencies.pure_python_color_conversion", True)),
            "basis": settings.get("vector_color_conversion.selection.rule"),
        }
        runtime_warnings = [str(item.message) for item in caught]
        measured = inspect_output(target, req, source_info, settings)
        preflight = build_preflight(req, measured, source_info, export_info, runtime_warnings, target, settings, dependencies)
        _write_json(preflight_path, preflight)
        failed = sorted(name for name, item in preflight["metrics"].items() if not item["pass"])
        status = "success" if preflight["all_pass"] else "partial"
        result = {
            "case_id": req["case_id"],
            "result": {
                "artwork": target.name, "preflight": preflight_path.name,
                "all_pass": preflight["all_pass"], "failed_metrics": failed,
                "artifacts": [target.name, preflight_path.name],
                "status": status,
            },
            "evidence": [
                {"type": "input", "path": requirements_path.name, "role": "technical requirements",
                 "sha256": hashlib.sha256(requirements_path.read_bytes()).hexdigest()},
                {"type": "input", "path": figure_script.name, "role": "supplied make_figure() implementation",
                 "sha256": hashlib.sha256(figure_script.read_bytes()).hexdigest()},
                {"type": "measurement", "path": target.name, "size_bytes": target.stat().st_size,
                 "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                 "preflight": preflight_path.name, "schema": preflight["schema_version"],
                 "metrics_reported": len(preflight["metrics"])},
            ],
            "status": status,
            "uncertainties": (preflight["limitations"] + [
                f"unrecognised requirement field(s) retained without verification: {req['exceptional_fields']}"
            ]) if req["exceptional_fields"] else preflight["limitations"],
        }
        _write_json(result_path, result)
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        error = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
        case_id = req["case_id"] if req else str(_first(raw, ["case_id", "id", "caseId"], fallback_case_id) if isinstance(raw, dict) else fallback_case_id)
        expected_file = req["file_name"] if req else _first(raw, ["file_name", "filename", "output_file"]) if isinstance(raw, dict) else None
        failure_metrics = _failure_metrics(metric_ids, message, settings)
        failure_preflight = {
            "schema_version": settings.get("preflight_contract.schema_version", "scientific-artwork-preflight/v1"),
            "tool": {"name": "export_artwork.py", "version": VERSION, "policy": settings.meta},
            "case_id": case_id,
            "file": expected_file,
            "metrics": failure_metrics,
            "all_pass": False,
            "status": "failed",
            "error": error,
            "measured_file": None,
            "dependencies": dependencies,
            "decisions": (req or {}).get("decisions", []),
            "limitations": ["No technical property is claimed because no artwork could be written; every metric is reported false."],
        }
        try:
            _write_json(preflight_path, failure_preflight)
            _write_json(result_path, {
                "case_id": str(case_id) if case_id else "unknown-case",
                "result": {"artwork": expected_file, "preflight": preflight_path.name, "all_pass": False,
                           "failed_metrics": sorted(failure_metrics), "artifacts": [], "status": "failed"},
                "evidence": [
                    {"type": "input", "path": requirements_path.name, "role": "technical requirements"},
                    {"type": "input", "path": figure_script.name, "role": "supplied make_figure() implementation"},
                    {"type": "error", "error_type": type(exc).__name__, "message": str(exc)},
                ],
                "status": "failed",
                "uncertainties": [message],
            })
        except Exception as nested:
            print(f"export_artwork.py: could not write failure reports: {type(nested).__name__}: {nested}", file=sys.stderr)
        print(f"export_artwork.py: {message}", file=sys.stderr)
        print("export_artwork.py: no artwork was written; preflight.json and result.json record all 13 metrics as false "
              "(exit status stays 0 unless --exit-code-on-failure was requested)", file=sys.stderr)
        return 1 if strict_exit else 0


def main(argv: List[str]) -> int:
    args = [a for a in argv[1:] if a != "--exit-code-on-failure"]
    strict = "--exit-code-on-failure" in argv[1:]
    if len(args) >= 3:
        requirements, figure, output = Path(args[0]), Path(args[1]), Path(args[2])
    elif len(args) == 2:
        requirements, figure = Path(args[0]), Path(args[1])
        output = Path(POLICY_MIRROR["runtime_contract.default_output_dir"])
        print(f"export_artwork.py: output directory not supplied; using ./{output}", file=sys.stderr)
    else:
        print("Usage: export_artwork.py <requirements.json> <figure_script.py> <output_dir> [--exit-code-on-failure]",
              file=sys.stderr)
        return 2
    return run(requirements, figure, output, strict_exit=strict)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
