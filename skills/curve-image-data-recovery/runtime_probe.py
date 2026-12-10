#!/usr/bin/env python3
"""Harbor runtime discovery, bootstrap, and end-to-end launcher.

Commands (all paths optional):
  python3 runtime_probe.py probe  /input /app/work /app/output
  python3 runtime_probe.py run    /input /app/work /app/output
  python3 runtime_probe.py self-test

`run` discovers case.json, the chart image, and chart metadata; writes a merged
metadata file; bootstraps data.csv/figure.svg/result.json; and invokes exactly:
  python3 /skills/weekly-skill/digitize.py IMAGE META OUTPUT_DIR
No network access or third-party Python package is required by this launcher.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zlib
import struct

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
WRAPPER_KEYS = {
    "input", "inputs", "payload", "material", "materials", "files", "assets",
    "metadata", "meta", "chart_metadata", "chart_meta", "spec", "configuration",
    "config", "annotations", "request", "case", "data",
}
ROOT_META_KEYS = {
    "title", "chart_title", "caption", "plot", "chart", "figure", "canvas",
    "plot_area", "pixel_bounds", "plot_bounds", "bounds", "axes", "x", "y",
    "x_axis", "y_axis", "xaxis", "yaxis", "series", "data_series", "datasets",
    "curves", "lines", "items", "chart_type", "kind", "type", "legend",
    "legend_bounds", "legend_pixel_bounds",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def deep_merge(target, source):
    if not isinstance(source, dict):
        return target
    for key, value in source.items():
        if key in target and isinstance(target[key], dict) and isinstance(value, dict):
            deep_merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)
    return target


def direct_meta_score(obj):
    if not isinstance(obj, dict):
        return -1
    score = 0
    if any(isinstance(obj.get(k), list) for k in ("series", "data_series", "datasets", "curves", "lines", "items")):
        score += 12
    if any(isinstance(obj.get(k), dict) for k in ("plot", "chart", "figure", "canvas", "plot_area")):
        score += 8
    if any(k in obj for k in ("x_axis", "y_axis", "x", "y", "axes")):
        score += 5
    if any(k in obj for k in ("pixel_bounds", "plot_bounds", "bounds")):
        score += 4
    if any(k in obj for k in ("title", "chart_title", "caption")):
        score += 1
    return score


def iter_objects(value, trail=()):
    if isinstance(value, dict):
        yield trail, value
        for key, child in value.items():
            yield from iter_objects(child, trail + (str(key),))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_objects(child, trail + (str(index),))


def iter_metadata_objects(value, trail=()):
    """Traverse only known wrappers or children that already look chart-like."""
    if isinstance(value, dict):
        yield trail, value
        for key, child in value.items():
            key_lower = str(key).lower()
            if isinstance(child, dict) and (key_lower in WRAPPER_KEYS or direct_meta_score(child) > 0):
                yield from iter_metadata_objects(child, trail + (str(key),))
            elif isinstance(child, list) and key_lower in WRAPPER_KEYS:
                yield from iter_metadata_objects(child, trail + (str(key),))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                yield from iter_metadata_objects(child, trail + (str(index),))


def recursive_value(doc, keys):
    """Find a case field at the shallowest path, preserving nested wrappers."""
    if not isinstance(doc, (dict, list)):
        return None
    key_order = {name: index for index, name in enumerate(keys)}
    found = []
    for trail, obj in iter_objects(doc):
        for key in keys:
            if key in obj and obj[key] is not None:
                found.append((len(trail), key_order[key], trail, obj[key]))
    if not found:
        return None
    found.sort(key=lambda item: (item[1], item[0], item[2]))
    return copy.deepcopy(found[0][3])


def collect_metadata(doc):
    """Merge chart-looking fragments while retaining canonical nesting."""
    if not isinstance(doc, dict):
        return {}, []
    ranked = sorted(iter_metadata_objects(doc), key=lambda pair: direct_meta_score(pair[1]), reverse=True)
    effective = {}
    used = []
    for trail, obj in ranked:
        score = direct_meta_score(obj)
        if score <= 0:
            continue
        fragment = {k: copy.deepcopy(v) for k, v in obj.items() if k in ROOT_META_KEYS}
        if fragment:
            deep_merge(effective, fragment)
            used.append({"path": "/" + "/".join(trail), "score": score, "keys": sorted(fragment)})
    return effective, used


def find_case(input_dir: Path):
    exact = input_dir / "case.json"
    if exact.is_file():
        return exact
    candidates = sorted(input_dir.rglob("case.json"))
    if candidates:
        return candidates[0]
    jsons = sorted(input_dir.rglob("*.json"))
    for path in jsons:
        try:
            doc = read_json(path)
        except Exception:
            continue
        if isinstance(doc, dict) and (recursive_value(doc, ("case_id", "caseId")) is not None or recursive_value(doc, ("output_contract", "outputContract")) is not None):
            return path
    return None


def path_inside(path, root):
    try:
        resolved = path.resolve()
        allowed = root.resolve()
        return resolved == allowed or allowed in resolved.parents
    except Exception:
        return False


def resolve_reference(text, bases, allowed_root):
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.startswith("file://"):
        raw = raw[7:]
    candidate = Path(raw)
    tests = [candidate] if candidate.is_absolute() else [base / candidate for base in bases]
    for path in tests:
        try:
            resolved = path.resolve()
        except Exception:
            continue
        if path_inside(resolved, allowed_root) and resolved.is_file():
            return resolved
    return None


def explicit_references(doc, bases, allowed_root):
    image_refs = []
    json_refs = []
    if not isinstance(doc, (dict, list)):
        return image_refs, json_refs
    for trail, obj in iter_objects(doc):
        for key, value in obj.items():
            if not isinstance(value, str):
                continue
            path = resolve_reference(value, bases, allowed_root)
            if path is None:
                continue
            sibling_context = " ".join(str(obj.get(k, "")) for k in ("role", "type", "kind", "name", "label"))
            key_text = (" ".join(trail + (str(key),)) + " " + sibling_context).lower()
            ext = path.suffix.lower()
            if ext in IMAGE_EXTS:
                if any(t in key_text for t in ("logo", "icon", "avatar", "thumbnail")):
                    priority = 50
                elif any(t in key_text for t in ("chart", "curve", "plot", "raster", "data", "figure")):
                    priority = 0
                elif "image" in key_text:
                    priority = 5
                else:
                    priority = 10
                image_refs.append((priority, path))
            elif ext == ".json":
                priority = 0 if any(t in key_text for t in ("meta", "config", "spec", "annotation", "calibration")) else 1
                json_refs.append((priority, path))
    return image_refs, json_refs


def image_score(path: Path):
    name = path.name.lower()
    score = 0
    for token, value in (("chart", 8), ("curve", 8), ("plot", 7), ("figure", 6), ("graph", 5), ("image", 3)):
        if token in name:
            score += value
    if any(token in name for token in ("logo", "icon", "avatar", "thumbnail")):
        score -= 20
    score -= len(path.parts) * 0.01
    return score


def choose_inputs(input_dir: Path):
    case_path = find_case(input_dir)
    case_doc = {}
    case_error = None
    if case_path:
        try:
            case_doc = read_json(case_path)
        except Exception as exc:
            case_error = "case JSON could not be read: %s" % exc
    bases = [case_path.parent if case_path else input_dir, input_dir]
    image_refs, json_refs = explicit_references(case_doc, bases, input_dir)
    all_images = sorted((p.resolve() for p in input_dir.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_EXTS and path_inside(p, input_dir)), key=lambda p: (-image_score(p), str(p)))
    explicit_ranked = sorted(set(image_refs), key=lambda pair: (pair[0], str(pair[1])))
    explicit_images = [p for priority, p in explicit_ranked if priority < 50]
    image_path = explicit_images[0] if explicit_images else (all_images[0] if all_images else None)

    json_paths = sorted(p.resolve() for p in input_dir.rglob("*.json") if p.is_file() and not p.is_symlink() and path_inside(p, input_dir))
    explicit_json = [p for _priority, p in sorted(set(json_refs), key=lambda pair: (pair[0], str(pair[1])))]
    ranked_meta = []
    seen = set()
    for path in explicit_json + json_paths:
        if path in seen or path == case_path:
            continue
        seen.add(path)
        try:
            doc = read_json(path)
        except Exception:
            continue
        effective, fragments = collect_metadata(doc)
        ranked_meta.append((direct_meta_score(effective), 1 if path in explicit_json else 0, path, effective, fragments))
    ranked_meta.sort(key=lambda item: (-item[1], -item[0], str(item[2])))

    case_meta, case_fragments = collect_metadata(case_doc)
    selected_source = "case.json"
    source_path = case_path
    effective_meta = case_meta
    fragments = case_fragments
    if ranked_meta and (ranked_meta[0][0] > direct_meta_score(case_meta) or ranked_meta[0][1]):
        _score, _explicit, source_path, effective_meta, fragments = ranked_meta[0]
        selected_source = "referenced JSON" if _explicit else "discovered JSON"

    if not isinstance(effective_meta, dict):
        effective_meta = {}
    case_id = recursive_value(case_doc, ("case_id", "caseId", "task_id", "taskId", "id"))
    contract = recursive_value(case_doc, ("output_contract", "outputContract", "result_contract", "resultContract", "contract"))
    if case_id is None:
        for key in ("case_id", "caseId", "task_id", "taskId", "id"):
            if effective_meta.get(key) is not None:
                case_id = effective_meta[key]
                break
    if contract is None:
        for key in ("output_contract", "outputContract", "result_contract", "resultContract", "contract"):
            if key in effective_meta:
                contract = copy.deepcopy(effective_meta[key])
                break
    if case_id is not None:
        effective_meta["case_id"] = case_id
    if contract is not None:
        effective_meta["output_contract"] = contract
    effective_meta["_runtime_discovery"] = {
        "case_path": str(case_path) if case_path else None,
        "metadata_source": str(source_path) if source_path else None,
        "metadata_source_kind": selected_source,
        "image_path": str(image_path) if image_path else None,
        "fragments": fragments,
    }
    return {
        "case_path": case_path,
        "case": case_doc,
        "case_error": case_error,
        "case_id": case_id,
        "output_contract": contract,
        "image_path": image_path,
        "metadata_source": source_path,
        "effective_meta": effective_meta,
        "image_candidates": [str(p) for p in all_images],
        "json_candidates": [str(p) for p in json_paths],
    }


def neutral_for_schema(schema, key, result):
    if key == "case_id":
        return result.get("case_id")
    if key in ("status", "run_status"):
        return result.get("status")
    if key in ("result", "analysis_result", "primary_result"):
        return {"data_csv": "data.csv", "figure_svg": "figure.svg"}
    if key in ("data_csv", "csv", "data"):
        return "data.csv"
    if key in ("figure_svg", "svg", "figure"):
        return "figure.svg"
    if key in ("evidence", "sources", "changes", "change_log", "uncertainties"):
        return []
    if key == "uncertainty":
        return {"notes": ["Runtime failed before data recovery completed."]}
    kind = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(kind, list):
        kind = next((x for x in kind if x != "null"), "null")
    return {"object": {}, "array": [], "string": "", "integer": 0, "number": 0, "boolean": False}.get(kind)


def _set_contract_field(result, key, supplied=None, schema=None):
    if key in result:
        if supplied not in (None, "", [], {}) and result.get(key) != supplied:
            result.setdefault("contract_echo", {})[key] = copy.deepcopy(supplied)
        return
    if supplied not in (None, "", [], {}):
        result[key] = copy.deepcopy(supplied)
    else:
        result[key] = neutral_for_schema(schema or {}, key, result)


def apply_contract(result, contract):
    """Materialize list, direct, fields/result_fields, and schema contracts."""
    if isinstance(contract, list):
        for item in contract:
            key = item if isinstance(item, str) else item.get("name") if isinstance(item, dict) else None
            if key:
                supplied = item.get("value", item.get("default")) if isinstance(item, dict) else None
                _set_contract_field(result, str(key), supplied, item if isinstance(item, dict) else {})
        return
    if not isinstance(contract, dict):
        return
    defaults = contract.get("defaults") if isinstance(contract.get("defaults"), dict) else {}
    properties = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
    required = contract.get("required") if isinstance(contract.get("required"), list) else []
    for key in list(properties) + [str(x) for x in required]:
        schema = properties.get(key) if isinstance(properties.get(key), dict) else {}
        _set_contract_field(result, key, defaults.get(key, schema.get("default")), schema)
    for container in ("fields", "result_fields"):
        value = contract.get(container)
        if isinstance(value, dict):
            for key, supplied in value.items():
                supplied = defaults.get(str(key)) if supplied in (None, "", [], {}) else supplied
                _set_contract_field(result, str(key), supplied, {})
        elif isinstance(value, list):
            for item in value:
                key = item if isinstance(item, str) else item.get("name") if isinstance(item, dict) else None
                if key:
                    supplied = item.get("value", item.get("default", defaults.get(str(key)))) if isinstance(item, dict) else defaults.get(str(key))
                    _set_contract_field(result, str(key), supplied, item if isinstance(item, dict) else {})
    schema_keys = {"type", "$schema", "schema", "description", "title", "additionalProperties", "required", "properties", "fields", "result_fields", "defaults"}
    if not properties and not required and not any(k in contract for k in ("fields", "result_fields")):
        for key, value in contract.items():
            if key not in schema_keys:
                _set_contract_field(result, str(key), value, {})


def bootstrap_outputs(output_dir: Path, discovery, reason):
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "data.csv").write_text("series,x,y\n", encoding="utf-8")
    escaped = str(reason).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    svg = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="900" height="560" viewBox="0 0 900 560">
 <rect x="1" y="1" width="898" height="558" fill="white" stroke="#555"/>
 <line x1="90" y1="470" x2="830" y2="470" stroke="#222"/>
 <line x1="90" y1="80" x2="90" y2="470" stroke="#222"/>
 <text x="450" y="245" text-anchor="middle" font-size="20">Curve digitization did not complete</text>
 <text x="450" y="280" text-anchor="middle" font-size="13">%s</text>
 <text x="450" y="315" text-anchor="middle" font-size="12">data.csv is intentionally header-only; no values were fabricated.</text>
</svg>
""" % escaped[:500]
    (output_dir / "figure.svg").write_text(svg, encoding="utf-8")
    result = {
        "schema_version": "1.0",
        "status": "failed",
        "summary": str(reason),
        "case_id": discovery.get("case_id"),
        "input": {
            "image_name": Path(discovery["image_path"]).name if discovery.get("image_path") else None,
            "meta_valid": bool(discovery.get("effective_meta")),
            "width": 0,
            "height": 0,
        },
        "calibration": {"source": "unavailable", "confidence": 0.0, "pixel_bounds": None, "x": None, "y": None},
        "series": [],
        "warnings": [str(reason)],
        "uncertainty": {"notes": ["No scientific values were emitted because runtime preparation or decoding failed."]},
        "evidence": {"runtime_probe": "runtime_probe.json"},
        "artifacts": [
            {"path": "data.csv", "role": "data"},
            {"path": "figure.svg", "role": "vector_figure"},
            {"path": "result.json", "role": "report"},
        ],
        "changes": ["Created safe failure artifacts before invoking the digitizer."],
        "contract_preserved": True,
    }
    apply_contract(result, discovery.get("output_contract"))
    if discovery.get("case_id") is not None:
        result["case_id"] = discovery["case_id"]
    write_json(output_dir / "result.json", result)


def prepare(input_dir: Path, work_dir: Path, output_dir: Path):
    work_dir.mkdir(parents=True, exist_ok=True)
    discovery = choose_inputs(input_dir)
    meta_path = work_dir / "effective_meta.json"
    write_json(meta_path, discovery["effective_meta"])
    report = {
        "case_path": str(discovery["case_path"]) if discovery.get("case_path") else None,
        "case_error": discovery.get("case_error"),
        "case_id": discovery.get("case_id"),
        "image_path": str(discovery["image_path"]) if discovery.get("image_path") else None,
        "metadata_source": str(discovery["metadata_source"]) if discovery.get("metadata_source") else None,
        "effective_meta_path": str(meta_path),
        "image_candidates": discovery.get("image_candidates", []),
        "json_candidates": discovery.get("json_candidates", []),
        "decoder_probe": {
            "pillow": import_available("PIL"),
            "stdlib_png": True,
            "imagemagick": shutil.which("magick") or shutil.which("convert"),
            "ffmpeg": shutil.which("ffmpeg"),
        },
        "exact_digitize_argv": [sys.executable, str(Path(__file__).resolve().parent / "digitize.py"), str(discovery["image_path"]) if discovery.get("image_path") else "", str(meta_path), str(output_dir)],
    }
    write_json(work_dir / "runtime_probe.json", report)
    bootstrap_outputs(output_dir, discovery, "Runtime bootstrap: digitizer has not completed yet.")
    return discovery, report, meta_path


def import_available(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


def validate_or_repair(discovery, report, meta_path: Path, work_dir: Path, output_dir: Path):
    validator = Path(__file__).resolve().parent / "validate_outputs.py"
    command = [sys.executable, str(validator), str(output_dir), "--meta", str(meta_path)]
    try:
        initial = subprocess.run(command, text=True, capture_output=True, timeout=60)
        (work_dir / "validation.initial.stdout.json").write_text(initial.stdout, encoding="utf-8")
        (work_dir / "validation.initial.stderr.log").write_text(initial.stderr, encoding="utf-8")
        report["validation_initial_returncode"] = initial.returncode
    except Exception as exc:
        report["validation_initial_error"] = str(exc)
        bootstrap_outputs(output_dir, discovery, "Output validation could not run: %s" % exc)
        initial = None
    if initial is not None and initial.returncode != 0:
        bootstrap_outputs(output_dir, discovery, "Digitizer outputs failed validation; replaced with contract-complete failure artifacts.")
    try:
        final = subprocess.run(command, text=True, capture_output=True, timeout=60)
        (work_dir / "validation.stdout.json").write_text(final.stdout, encoding="utf-8")
        (work_dir / "validation.stderr.log").write_text(final.stderr, encoding="utf-8")
        report["validation_returncode"] = final.returncode
    except Exception as exc:
        report["validation_error"] = str(exc)
    write_json(work_dir / "runtime_probe.json", report)
    return report.get("validation_returncode") == 0


def run_case(input_dir: Path, work_dir: Path, output_dir: Path):
    discovery, report, meta_path = prepare(input_dir, work_dir, output_dir)
    if not discovery.get("image_path"):
        bootstrap_outputs(output_dir, discovery, "No PNG/JPG chart image was found under %s." % input_dir)
        return 0 if validate_or_repair(discovery, report, meta_path, work_dir, output_dir) else 2
    if direct_meta_score(discovery.get("effective_meta")) <= 0:
        bootstrap_outputs(output_dir, discovery, "No usable chart metadata was found in case.json or referenced JSON files.")
        return 0 if validate_or_repair(discovery, report, meta_path, work_dir, output_dir) else 2
    script = Path(__file__).resolve().parent / "digitize.py"
    command = [sys.executable, str(script), str(discovery["image_path"]), str(meta_path), str(output_dir)]
    try:
        proc = subprocess.run(command, text=True, capture_output=True, timeout=240)
        (work_dir / "digitize.stdout.log").write_text(proc.stdout, encoding="utf-8")
        (work_dir / "digitize.stderr.log").write_text(proc.stderr, encoding="utf-8")
        report["digitize_returncode"] = proc.returncode
        report["digitize_completed"] = True
    except Exception as exc:
        report["digitize_completed"] = False
        report["digitize_error"] = str(exc)
        bootstrap_outputs(output_dir, discovery, "Digitizer invocation failed: %s" % exc)
    missing = [name for name in ("data.csv", "figure.svg", "result.json") if not (output_dir / name).is_file()]
    if missing:
        bootstrap_outputs(output_dir, discovery, "Digitizer did not create required artifact(s): %s" % ", ".join(missing))
    return 0 if validate_or_repair(discovery, report, meta_path, work_dir, output_dir) else 2


def write_test_png(path: Path):
    width, height = 80, 60
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            color = (255, 255, 255)
            if x in (10, 70) and 8 <= y <= 50 or y in (8, 50) and 10 <= x <= 70:
                color = (30, 30, 30)
            line_y = int(45 - (x - 10) * 0.45)
            if 10 <= x <= 70 and abs(y - line_y) <= 1:
                color = (214, 39, 40)
            row.extend(color)
        rows.append(bytes(row))
    raw = b"".join(rows)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def self_test():
    with tempfile.TemporaryDirectory(prefix="curve-runtime-probe-") as td:
        root = Path(td)
        input_dir, work_dir, output_dir = root / "input", root / "work", root / "output"
        input_dir.mkdir()
        write_test_png(input_dir / "chart.png")
        write_json(input_dir / "chart-meta.json", {
            "metadata": {
                "title": "Runtime self-test",
                "plot": {
                    "pixel_bounds": {"left": 10, "top": 8, "right": 70, "bottom": 50},
                    "x_axis": {"scale": "linear", "min": 0, "max": 6, "label": "x"},
                    "y_axis": {"scale": "linear", "min": 0, "max": 10, "label": "y"},
                },
                "datasets": [{"label": "trace", "chart_type": "line", "colour": "#d62728"}],
            }
        })
        write_json(input_dir / "case.json", {
            "case_id": "runtime-self-test-001",
            "inputs": {"chart_image": "chart.png", "metadata_file": "chart-meta.json"},
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "result", "evidence", "uncertainty", "changes"],
                "properties": {"result": {"type": "object"}, "changes": {"type": "array"}},
            },
        })
        old = os.environ.get("CURVE_DIGITIZER_FORCE_STDLIB")
        os.environ["CURVE_DIGITIZER_FORCE_STDLIB"] = "1"
        try:
            rc = run_case(input_dir, work_dir, output_dir)
        finally:
            if old is None:
                os.environ.pop("CURVE_DIGITIZER_FORCE_STDLIB", None)
            else:
                os.environ["CURVE_DIGITIZER_FORCE_STDLIB"] = old
        result = read_json(output_dir / "result.json")
        ok = rc == 0 and all((output_dir / name).is_file() for name in ("data.csv", "figure.svg", "result.json")) and result.get("case_id") == "runtime-self-test-001" and result.get("status") in ("success", "partial")
        report = {"ok": ok, "status": result.get("status"), "case_id": result.get("case_id"), "output_files": sorted(p.name for p in output_dir.iterdir())}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if ok else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv.pop(0) if argv else "probe"
    if command == "self-test":
        return self_test()
    input_dir = Path(argv[0] if len(argv) > 0 else "/input").resolve()
    work_dir = Path(argv[1] if len(argv) > 1 else "/app/work").resolve()
    output_dir = Path(argv[2] if len(argv) > 2 else "/app/output").resolve()
    if command == "run":
        return run_case(input_dir, work_dir, output_dir)
    if command == "probe":
        _discovery, report, _meta = prepare(input_dir, work_dir, output_dir)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print("usage: runtime_probe.py [probe|run|self-test] [input_dir work_dir output_dir]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
