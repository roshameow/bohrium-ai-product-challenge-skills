#!/usr/bin/env python3
"""Independent validator for a completed export run.

Usage: python3 validate_outputs.py REQUIREMENTS.json OUTPUT_DIR

What it does, in this order:

1. checks that the artwork named by ``file_name``, ``preflight.json`` and
   ``result.json`` all exist;
2. **re-measures the written artwork from scratch** with the exported
   ``inspect_output`` and compares that measurement, key by key, with the
   ``measured_file`` block of the report (this is the fabrication check: reported
   numbers must be reproducible from the real file);
3. **recomputes every metric** from the re-measured values plus the
   source-side evidence recorded in the report, using the shipped policy, and
   compares each ``pass`` with the reported one;
4. checks the preflight metric contract (``required``/``measured``/``pass``/
   ``method``/``basis``), ``all_pass`` as the conjunction, and the
   ``result.json`` outer contract and status.

Exit 0 means consistent and all metrics pass; 1 means validation findings;
2 means the validator itself could not run.  The validator is a diagnostic:
per the Skill, a failure here never becomes a refusal gate in the export path.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import export_artwork as exporter  # noqa: E402  (local module, resolved above)

SETTINGS = exporter.load_policy()

# keys that a fresh measurement must reproduce exactly (or within tolerance)
EXACT_KEYS = ("format", "readable", "file_size_bytes", "pixel_width", "pixel_height", "mode",
              "compression", "color_mode", "transparency_detected", "parse_method",
              "render_pixel_size", "content_bbox_px", "content_margins_px", "image_xobjects",
              "all_fonts_embedded", "font_embedded_flags", "raster_native_pixels",
              "vector_operator_count", "color_operators")
NUMERIC_TOLERANCE = {"width_in": 0.002, "height_in": 0.002, "dpi_x": 0.1, "dpi_y": 0.1,
                     "width_pt": 1.0, "height_pt": 1.0}


def _close(a: Any, b: Any, tolerance: float) -> bool:
    try:
        return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(float(a) - float(b)) <= tolerance
    except (TypeError, ValueError):
        return False


def _report_lines(values: Dict[str, Any]) -> str:
    return json.dumps(values, ensure_ascii=False, sort_keys=True)[:600]


def _source_info_from_report(preflight: Dict[str, Any]) -> Dict[str, Any]:
    """Rebuild the source-side evidence that cannot be re-measured from the file.

    These fields describe the in-process figure object (canvas size after
    layout, clamped line widths, text extents).  The validator cannot observe the
    figure again, so it cross-checks the report's internal consistency instead of
    re-deriving them; that limitation is recorded in VALIDATION.md.
    """
    source = preflight.get("source_figure") or {}
    canvas = source.get("canvas") or {}
    content = (preflight.get("metrics") or {}).get("content_complete", {}).get("measured", {}) or {}
    line = (preflight.get("metrics") or {}).get("line_width", {}).get("measured", {}) or {}
    return {
        "requested_canvas_in": canvas.get("requested_canvas_in"),
        "canvas_before_layout_in": canvas.get("canvas_in_before_layout"),
        "canvas_after_layout_in": canvas.get("canvas_in_after_layout"),
        "canvas_unchanged_by_layout": canvas.get("canvas_unchanged_by_layout"),
        "layout_applied": canvas.get("layout_applied"),
        "layout_error": content.get("layout_error"),
        "line_widths_raised": source.get("line_widths_raised"),
        "minimum_line_width_pt": line.get("source_figure_minimum_pt"),
        "text_out_of_bounds": content.get("text_out_of_bounds") or [],
        "font_resolution": source.get("font_resolution") or [],
        "flattened_alpha_artists": source.get("flattened_alpha_artists"),
        "canvas_measurement_method": canvas.get("canvas_measurement_method"),
    }


def validate(requirements_path: Path, output_dir: Path) -> List[str]:
    errors: List[str] = []
    raw = json.loads(requirements_path.read_text(encoding="utf-8-sig"))
    req, _decisions, _wrapper = exporter.normalize_requirements(raw, SETTINGS,
                                                               fallback_case_id=requirements_path.stem)
    artwork = output_dir / req["file_name"]
    preflight_path = output_dir / "preflight.json"
    result_path = output_dir / "result.json"
    for path in (artwork, preflight_path, result_path):
        if not path.is_file():
            errors.append(f"missing required output: {path.name}")
    if errors:
        return errors

    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    result = json.loads(result_path.read_text(encoding="utf-8"))
    metric_fields = SETTINGS.get("preflight_contract.metric_fields", ["required", "measured", "pass", "method", "basis"])
    metric_ids = SETTINGS.get("metric_ids", [])
    schema = SETTINGS.get("preflight_contract.schema_version", "scientific-artwork-preflight/v1")
    if preflight.get("schema_version") != schema:
        errors.append(f"unexpected or missing preflight schema_version ({preflight.get('schema_version')!r})")

    metrics = preflight.get("metrics")
    if not isinstance(metrics, dict):
        return errors + ["preflight.metrics must be an object"]
    missing = [m for m in metric_ids if m not in metrics]
    if missing:
        errors.append(f"preflight missing metrics: {missing}")
    for name, item in metrics.items():
        if not isinstance(item, dict):
            errors.append(f"metric {name} is not an object")
            continue
        absent = [field for field in metric_fields if field not in item]
        if absent:
            errors.append(f"metric {name} missing field(s) {absent}")
        if not isinstance(item.get("pass"), bool):
            errors.append(f"metric {name}.pass must be boolean")
        if item.get("pass") is False:
            errors.append(f"metric {name} FAILED: required={_report_lines(item.get('required'))} "
                          f"measured={_report_lines(item.get('measured'))}")
    computed_all = bool(metrics) and all(item.get("pass") is True for item in metrics.values() if isinstance(item, dict))
    if preflight.get("all_pass") is not computed_all:
        errors.append("preflight.all_pass does not equal the conjunction of metric pass values")
    if result.get("status") == "failed" and preflight.get("all_pass") is not False:
        errors.append("a failed run must report all_pass=false")
    if len(metrics) != len(metric_ids) and result.get("status") == "failed":
        errors.append("contract-shaped failure report must carry every standard metric")
    for name, item in metrics.items():
        if isinstance(item, dict) and item.get("pass") is False and result.get("status") == "success":
            errors.append(f"metric {name} failed but the run is reported as success")
        if isinstance(item, dict) and item.get("pass") is False and not item.get("required"):
            # required may legitimately be False (e.g. no vector requirement); only flag None
            if item.get("required") is None:
                errors.append(f"metric {name} has no required value")

    # ---- 2. re-measure the real file and compare with the report ----------
    actual = exporter.inspect_output(artwork, req, None, SETTINGS)
    reported = preflight.get("measured_file") or {}
    if actual.get("file_size_bytes") != artwork.stat().st_size:
        errors.append("artwork changed size during validation")
    if reported.get("file_size_bytes") != artwork.stat().st_size:
        errors.append("reported file size does not match the artifact on disk")
    for key in EXACT_KEYS:
        if key not in reported:
            continue
        if actual.get(key) != reported.get(key):
            errors.append(f"reported {key} is not reproducible from the file: report={_report_lines(reported.get(key))} "
                          f"recheck={_report_lines(actual.get(key))}")
    for key, tolerance in NUMERIC_TOLERANCE.items():
        if key not in reported or reported.get(key) is None:
            continue
        if not _close(actual.get(key), reported.get(key), tolerance):
            errors.append(f"reported {key}={reported.get(key)!r} differs from the re-measured {actual.get(key)!r}")
    if actual.get("readable") is not True:
        errors.append("the artwork is not independently readable/renderable")

    # ---- 3. recompute every metric from the re-measured values -----------
    source_info = _source_info_from_report(preflight)
    dependencies = exporter._dependency_report(SETTINGS)
    recomputed = exporter.build_preflight(req, actual, source_info, preflight.get("export") or {},
                                          [], artwork, SETTINGS, dependencies)
    for name in metric_ids:
        reported_pass = (metrics.get(name) or {}).get("pass")
        recomputed_pass = (recomputed.get("metrics") or {}).get(name, {}).get("pass")
        if reported_pass is not recomputed_pass:
            errors.append(f"metric {name}: reported pass={reported_pass} but recomputation from the re-measured file gives "
                          f"pass={recomputed_pass} (reported measured={_report_lines((metrics.get(name) or {}).get('measured'))})")
    if result.get("status") != ("success" if computed_all else "partial") and result.get("status") != "failed":
        errors.append("result.json status is not consistent with all_pass")

    # ---- 4. result.json contract ----------------------------------------
    outer = SETTINGS.get("result_contract.outer_fields", ["case_id", "result", "evidence", "status", "uncertainties"])
    if not isinstance(result, dict):
        return errors + ["result.json must be an object"]
    absent_outer = [field for field in outer if field not in result]
    if absent_outer:
        errors.append(f"result.json missing outer fields: {absent_outer}")
    if not isinstance(result.get("case_id"), str) or not result.get("case_id"):
        errors.append("result.json case_id must be a nonempty string")
    elif result.get("case_id") != req["case_id"]:
        errors.append(f"result.json case_id {result.get('case_id')!r} disagrees with requirements {req['case_id']!r}")
    if not isinstance(result.get("result"), dict):
        errors.append("result.json result must be an object")
    if not isinstance(result.get("evidence"), list) or not result.get("evidence"):
        errors.append("result.json evidence must be a nonempty array")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("result.json uncertainties must be an array")
    statuses = SETTINGS.get("status.values", ["success", "partial", "failed", "unable_to_determine"])
    if result.get("status") not in statuses:
        errors.append(f"result.json status {result.get('status')!r} is not one of {statuses}")
    if result.get("status") == "failed":
        if artwork.exists():
            errors.append("a failed run must not claim an artwork file it did not write")
    else:
        if (result.get("result") or {}).get("artwork") != artwork.name:
            errors.append("result.json does not name the configured artwork")
        if (result.get("result") or {}).get("preflight") != "preflight.json":
            errors.append("result.json does not reference preflight.json")
        if (result.get("result") or {}).get("all_pass") is not preflight.get("all_pass"):
            errors.append("result.json all_pass disagrees with preflight.json")
    return errors


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        print("Usage: validate_outputs.py <requirements.json> <output_dir>", file=sys.stderr)
        return 2
    try:
        errors = validate(Path(argv[1]), Path(argv[2]))
    except Exception as exc:
        print(f"VALIDATION ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if errors:
        for item in errors:
            print(f"FAIL: {item}")
        return 1
    print("PASS: re-measured artwork matches the report, every metric recomputes to the same pass value, "
          "and result.json satisfies the unified contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
