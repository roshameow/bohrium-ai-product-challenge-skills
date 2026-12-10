#!/usr/bin/env python3
"""Validate the three runtime artifacts produced by digitize.py.

Usage:
    python3 validate_outputs.py <output_dir> [--meta <meta.json>]

Exit code 0 means no errors.  Warnings are reported but do not fail validation.
Only the Python standard library is used.
"""

import argparse
import csv
import json
import math
import os
import sys
import xml.etree.ElementTree as ET

REQUIRED_FILES = ("data.csv", "figure.svg", "result.json")
STATUSES = {"success", "partial", "failed"}
FORBIDDEN_SVG_TAGS = {"image", "foreignobject", "script", "iframe", "object", "embed"}
FORBIDDEN_SUBSTRINGS = ("data:image", "data:application", "base64,", "foreignobject", "<image")
VECTOR_TAGS = {"polyline", "path", "circle", "rect", "line", "polygon"}


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def flatten_contract(meta):
    if not isinstance(meta, dict):
        return {}
    raw = meta.get("output_contract", meta.get("outputContract", meta.get("contract")))
    result = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                result[item] = meta.get(item)
            elif isinstance(item, dict) and "name" in item:
                result[str(item["name"])] = item.get("value", item.get("default"))
        return result
    if not isinstance(raw, dict):
        return result
    defaults = raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {}
    properties = raw.get("properties") if isinstance(raw.get("properties"), dict) else {}
    required = raw.get("required") if isinstance(raw.get("required"), list) else []
    for key in required:
        name = str(key)
        prop = properties.get(name) if isinstance(properties.get(name), dict) else {}
        result[name] = defaults.get(name, prop.get("default", meta.get(name)))
    for name, prop in properties.items():
        spec = prop if isinstance(prop, dict) else {}
        result.setdefault(name, defaults.get(name, spec.get("default", meta.get(name))))
    for container in ("fields", "result_fields"):
        value = raw.get(container)
        if isinstance(value, dict):
            for name, supplied in value.items():
                result[str(name)] = defaults.get(str(name)) if supplied in (None, "", [], {}) else supplied
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    result.setdefault(item, defaults.get(item, meta.get(item)))
                elif isinstance(item, dict) and "name" in item:
                    name = str(item["name"])
                    result[name] = item.get("value", item.get("default", defaults.get(name)))
    schema_keys = {"type", "description", "schema", "$schema", "title", "required",
                   "properties", "fields", "defaults", "result_fields", "additionalProperties"}
    if not properties and not required and not any(key in raw for key in ("fields", "result_fields")):
        for key, value in raw.items():
            if key not in schema_keys:
                result[str(key)] = value
    return result


def validate_csv(path, result, errors, warnings):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        first = handle.readline()
        if first.rstrip("\r\n") != "series,x,y":
            errors.append("data.csv header must be exactly 'series,x,y'")
            return
        handle.seek(0)
        reader = csv.DictReader(handle)
        rows = 0
        names = set()
        for line_no, row in enumerate(reader, start=2):
            rows += 1
            if set(row.keys()) != {"series", "x", "y"}:
                errors.append("data.csv line %d has an unexpected column set" % line_no)
                continue
            name = (row.get("series") or "").strip()
            if not name:
                errors.append("data.csv line %d has an empty series name" % line_no)
            names.add(name)
            for column in ("x", "y"):
                try:
                    value = float(row.get(column, ""))
                except (TypeError, ValueError):
                    errors.append("data.csv line %d has a non-numeric %s" % (line_no, column))
                    continue
                if not math.isfinite(value):
                    errors.append("data.csv line %d has a non-finite %s" % (line_no, column))
    if result.get("status") == "failed" and rows != 0:
        warnings.append("failed result contains data rows; confirm this was intentional")
    if result.get("status") in ("success", "partial") and rows == 0:
        errors.append("status %r requires at least one data row" % result.get("status"))
    declared = {entry.get("name") for entry in result.get("series", []) if isinstance(entry, dict)}
    unknown = names - declared
    if unknown:
        warnings.append("data.csv contains undeclared series names: %s" % ", ".join(sorted(unknown)))
    reported = sum(entry.get("csv_rows", 0) for entry in result.get("series", []) if isinstance(entry, dict))
    if reported != rows:
        warnings.append("result.json csv_rows total (%s) differs from CSV rows (%d)" % (reported, rows))


def validate_svg(path, errors, warnings):
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    lowered = text.lower()
    for token in FORBIDDEN_SUBSTRINGS:
        if token in lowered:
            errors.append("figure.svg contains forbidden raster/embed token: %s" % token)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        errors.append("figure.svg is not well-formed XML: %s" % exc)
        return
    tags = [local_name(element.tag) for element in root.iter()]
    forbidden = sorted(set(tags) & FORBIDDEN_SVG_TAGS)
    if forbidden:
        errors.append("figure.svg contains forbidden element(s): %s" % ", ".join(forbidden))
    vector_count = sum(1 for tag in tags if tag in VECTOR_TAGS)
    if vector_count == 0:
        errors.append("figure.svg contains no editable vector primitive")
    text_elements = [element for element in root.iter() if local_name(element.tag) == "text"]
    nonempty = [element for element in text_elements if (element.text or "").strip()]
    if not nonempty:
        errors.append("figure.svg contains no editable text content")
    if "viewbox" not in text.lower():
        warnings.append("figure.svg has no viewBox; scaling may be less portable")
    for attribute in ("href", "xlink:href", "src"):
        for element in root.iter():
            value = element.attrib.get(attribute) or element.attrib.get("{%s}%s" % (
                "http://www.w3.org/1999/xlink", attribute))
            if value and (value.strip().lower().startswith("data:") or "base64" in value.lower()):
                errors.append("figure.svg contains an embedded data reference")


def validate_result(path, meta, errors, warnings):
    try:
        result = load_json(path)
    except Exception as exc:  # noqa: BLE001
        errors.append("result.json is not valid JSON: %s" % exc)
        return {}
    if not isinstance(result, dict):
        errors.append("result.json root must be an object")
        return {}
    required = ("schema_version", "status", "calibration", "series", "warnings",
                "uncertainty", "evidence", "artifacts")
    for key in required:
        if key not in result:
            errors.append("result.json is missing required field %r" % key)
    status = result.get("status")
    if status not in STATUSES:
        errors.append("result.json status must be one of %s" % sorted(STATUSES))
    calibration = result.get("calibration")
    if not isinstance(calibration, dict):
        errors.append("result.json calibration must be an object")
    else:
        if not isinstance(calibration.get("source"), str):
            errors.append("result.json calibration.source must be a string")
        confidence = calibration.get("confidence")
        if not finite_number(confidence) or not (0 <= float(confidence) <= 1):
            errors.append("result.json calibration.confidence must be a finite number in [0, 1]")
    entries = result.get("series")
    if not isinstance(entries, list):
        errors.append("result.json series must be a list")
    else:
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict) or not entry.get("name"):
                errors.append("result.json series[%d] must have a name" % index)
                continue
            for key in ("csv_rows",):
                if key in entry and (not isinstance(entry[key], int) or entry[key] < 0):
                    errors.append("result.json series[%d].%s must be a non-negative integer" % (index, key))
            confidence = entry.get("confidence")
            if confidence is not None and (not finite_number(confidence) or not (0 <= float(confidence) <= 1)):
                errors.append("result.json series[%d].confidence must be in [0, 1]" % index)
    if not isinstance(result.get("warnings"), list):
        errors.append("result.json warnings must be a list")
    uncertainty = result.get("uncertainty")
    if not isinstance(uncertainty, dict):
        errors.append("result.json uncertainty must be an object")
    elif not isinstance(uncertainty.get("notes"), list):
        warnings.append("result.json uncertainty.notes is missing; uncertainty is still present")
    artifacts = result.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("result.json artifacts must be a list")
    else:
        artifact_paths = {item.get("path") for item in artifacts if isinstance(item, dict)}
        for name in REQUIRED_FILES:
            if name not in artifact_paths:
                errors.append("result.json artifacts does not list %s" % name)
    if meta is not None:
        contract = flatten_contract(meta)
        for key, expected in contract.items():
            echo = result.get("contract_echo")
            present = key in result or (isinstance(echo, dict) and key in echo)
            if expected in (None, "", [], {}) and present:
                continue
            if key in result and result[key] == expected:
                continue
            if isinstance(echo, dict) and key in echo and echo[key] == expected:
                continue
            errors.append("result.json did not preserve output_contract field %r" % key)
    if status == "failed" and result.get("calibration", {}).get("confidence", 0) > 0.8:
        warnings.append("failed result has high calibration confidence; inspect the failure reason")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate digitize.py runtime outputs.")
    parser.add_argument("output_dir")
    parser.add_argument("--meta", default=None)
    args = parser.parse_args(argv)
    errors = []
    warnings = []
    outdir = os.path.abspath(args.output_dir)
    for name in REQUIRED_FILES:
        path = os.path.join(outdir, name)
        if not os.path.isfile(path):
            errors.append("missing required file: %s" % name)
    if not errors:
        meta = None
        if args.meta:
            try:
                meta = load_json(args.meta)
            except Exception as exc:  # noqa: BLE001
                errors.append("metadata for contract checking is not valid JSON: %s" % exc)
        result = validate_result(os.path.join(outdir, "result.json"), meta, errors, warnings)
        validate_csv(os.path.join(outdir, "data.csv"), result, errors, warnings)
        validate_svg(os.path.join(outdir, "figure.svg"), errors, warnings)
    report = {"ok": not errors, "errors": errors, "warnings": warnings,
              "output_dir": os.path.basename(outdir)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
