#!/usr/bin/env python3
"""Create early partial artifacts and perform structural final checks.

This helper deliberately does not discover inputs or run digitization. The agent must
read the real case, metadata, and image, choose the paths, and execute digitize.py.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path

RESERVED = {"case_id", "status", "summary", "artifacts", "warnings", "uncertainty", "evidence"}


def read_json(path: str | None) -> dict:
    if not path:
        return {}
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def find_value(obj, names):
    if isinstance(obj, dict):
        for name in names:
            if name in obj and obj[name] not in (None, ""):
                return obj[name]
        for value in obj.values():
            found = find_value(value, names)
            if found not in (None, ""):
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_value(value, names)
            if found not in (None, ""):
                return found
    return None


def contract_values(case: dict) -> dict:
    contract = find_value(case, ("output_contract", "outputContract", "result_contract"))
    defaults = contract.get("defaults", {}) if isinstance(contract, dict) else {}
    fields = {}
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields[item] = None
            elif isinstance(item, dict) and item.get("name"):
                fields[str(item["name"])] = item.get("value", item.get("default"))
    elif isinstance(contract, dict):
        candidates = contract.get("result_fields", contract.get("fields"))
        if isinstance(candidates, list):
            for item in candidates:
                if isinstance(item, str):
                    fields[item] = defaults.get(item)
                elif isinstance(item, dict) and item.get("name"):
                    name = str(item["name"])
                    fields[name] = item.get("value", item.get("default", defaults.get(name)))
        schema = contract.get("schema", contract)
        props = schema.get("properties", {}) if isinstance(schema, dict) else {}
        required = schema.get("required", []) if isinstance(schema, dict) else []
        if isinstance(props, dict):
            for name, spec in props.items():
                if name in required or name in defaults or (isinstance(spec, dict) and "default" in spec):
                    fields.setdefault(name, defaults.get(name, spec.get("default") if isinstance(spec, dict) else None))
        structural = {"type", "properties", "required", "additionalProperties", "$schema", "schema", "fields", "result_fields", "defaults"}
        if not any(k in contract for k in ("properties", "schema", "fields", "result_fields")):
            for name, value in contract.items():
                if name not in structural:
                    fields.setdefault(name, value)
    return {k: v for k, v in fields.items() if k not in RESERVED}


def base_result(case: dict, status="partial", summary="Digitization started; final artifacts not yet verified.") -> dict:
    case_id = find_value(case, ("case_id", "caseId"))
    result = {
        "case_id": case_id,
        "status": status,
        "summary": summary,
        "warnings": ["Early checkpoint only; inspect and replace with the actual digitization result."],
        "uncertainty": {"notes": ["No extracted values have been verified yet."]},
        "evidence": {"stage": "initialized"},
        "artifacts": [
            {"path": "data.csv", "role": "recovered data"},
            {"path": "figure.svg", "role": "editable vector redraw"},
            {"path": "result.json", "role": "case result"},
        ],
    }
    result.update(contract_values(case))
    return result


def init(case_path: str | None, output: str) -> None:
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    case = read_json(case_path)
    (out / "data.csv").write_text("series,x,y\n", encoding="utf-8")
    message = "Digitization started — partial checkpoint"
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500">
<rect width="800" height="500" fill="white"/>
<line x1="90" y1="420" x2="750" y2="420" stroke="black"/>
<line x1="90" y1="50" x2="90" y2="420" stroke="black"/>
<text x="400" y="240" text-anchor="middle" font-family="sans-serif" font-size="20">{html.escape(message)}</text>
</svg>\n'''
    (out / "figure.svg").write_text(svg, encoding="utf-8")
    (out / "result.json").write_text(json.dumps(base_result(case), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate(case_path: str | None, output: str) -> list[str]:
    out = Path(output)
    errors = []
    for name in ("data.csv", "figure.svg", "result.json"):
        if not (out / name).is_file() or (out / name).stat().st_size == 0:
            errors.append(f"missing or empty {name}")
    if errors:
        return errors
    try:
        with (out / "data.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        if not rows or rows[0] != ["series", "x", "y"]:
            errors.append("data.csv header must be exactly series,x,y")
        for index, row in enumerate(rows[1:], 2):
            if len(row) != 3:
                errors.append(f"data.csv row {index} does not have three columns")
                break
            float(row[1]); float(row[2])
    except Exception as exc:
        errors.append(f"invalid data.csv: {exc}")
    svg = (out / "figure.svg").read_text(encoding="utf-8", errors="replace")
    lower = svg.lower()
    if "<svg" not in lower or "</svg>" not in lower:
        errors.append("figure.svg is not an SVG document")
    if any(token in lower for token in ("<image", "data:image", "base64", "foreignobject", "<script")):
        errors.append("figure.svg contains forbidden raster/script content")
    if "<text" not in lower:
        errors.append("figure.svg has no editable text")
    if not any(token in lower for token in ("<path", "<polyline", "<circle", "<rect", "<line")):
        errors.append("figure.svg has no vector data objects")
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        if result.get("status") not in ("success", "partial", "failed"):
            errors.append("result.json status is invalid")
        case = read_json(case_path)
        expected_id = find_value(case, ("case_id", "caseId"))
        if expected_id is not None and result.get("case_id") != expected_id:
            errors.append("result.json case_id does not match case.json")
        for key in contract_values(case):
            if key not in result:
                errors.append(f"result.json missing contract field {key}")
    except Exception as exc:
        errors.append(f"invalid result.json: {exc}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p_init = sub.add_parser("init")
    p_init.add_argument("--case")
    p_init.add_argument("--output", required=True)
    p_validate = sub.add_parser("validate")
    p_validate.add_argument("--case")
    p_validate.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "init":
        init(args.case, args.output)
        print(json.dumps({"initialized": str(Path(args.output).resolve())}))
        return 0
    errors = validate(args.case, args.output)
    print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
