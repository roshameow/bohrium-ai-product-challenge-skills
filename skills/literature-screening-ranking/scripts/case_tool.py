#!/usr/bin/env python3
"""Small stdlib-only helpers for finite-snapshot literature-screening cases.

The tool never decides relevance. It exposes JSON structure, creates a
record inventory, checks common output-contract requirements, and verifies
record coverage when the solver supplies source JSON Pointers.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable


ID_KEYS = ("id", "record_id", "paper_id", "candidate_id", "doi", "pmid", "arxiv_id")
TITLE_KEYS = ("title", "paper_title", "name")
AUTHOR_KEYS = ("authors", "author", "creators")
YEAR_KEYS = ("year", "publication_year", "published_year", "date")
ABSTRACT_KEYS = ("abstract", "summary", "description")
VENUE_KEYS = ("venue", "journal", "conference", "publication_venue")
STATUS_KEYS = ("status", "publication_status", "version", "record_status")
PROVENANCE_KEYS = ("source", "database", "query_id", "search_id", "export_id", "source_url", "url")
RECORD_HINTS = set(ID_KEYS + TITLE_KEYS + AUTHOR_KEYS + YEAR_KEYS + ABSTRACT_KEYS + VENUE_KEYS + STATUS_KEYS)
ARRAY_NAME_HINTS = re.compile(r"(candidate|paper|record|result|article|publication|document|literature|文献|论文)", re.I)


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(value: Any, path: str | None) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def esc(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def unesc(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def join_ptr(base: str, token: str | int) -> str:
    return (base if base else "") + "/" + esc(str(token))


def walk(value: Any, pointer: str = "") -> Iterable[tuple[str, Any]]:
    yield pointer or "/", value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, join_ptr(pointer, key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, join_ptr(pointer, i))


def resolve_pointer(value: Any, pointer: str) -> Any:
    if pointer in ("", "/"):
        return value
    current = value
    for raw in pointer.lstrip("/").split("/"):
        token = unesc(raw)
        if isinstance(current, list):
            current = current[int(token)]
        elif isinstance(current, dict):
            current = current[token]
        else:
            raise KeyError(f"cannot descend through {type(current).__name__} at {token!r}")
    return current


def first_value(record: dict[str, Any], keys: tuple[str, ...]) -> Any:
    lower = {str(k).lower(): v for k, v in record.items()}
    for key in keys:
        if key in lower:
            return lower[key]
    return None


def norm_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split()) or None


def norm_doi(value: Any) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", str(value)).strip().casefold()
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text)
    text = re.sub(r"^doi\s*:\s*", "", text)
    return text.rstrip(" .;,") or None


def array_profile(pointer: str, array: list[Any]) -> dict[str, Any]:
    objects = [x for x in array if isinstance(x, dict)]
    sample_keys: set[str] = set()
    recordish = 0
    for item in objects[:20]:
        keys = {str(k).lower() for k in item}
        sample_keys.update(keys)
        if keys & RECORD_HINTS:
            recordish += 1
    name_score = 1 if ARRAY_NAME_HINTS.search(pointer) else 0
    density = (recordish / len(objects)) if objects else 0
    return {
        "pointer": pointer or "/",
        "length": len(array),
        "object_items": len(objects),
        "recordish_sample_count": recordish,
        "recordish_density": round(density, 3),
        "name_hint": bool(name_score),
        "sample_keys": sorted(sample_keys)[:80],
        "likely_record_array": bool(objects and (density >= 0.5 or (name_score and density > 0))),
    }


def command_inspect(args: argparse.Namespace) -> int:
    case = load_json(args.case)
    arrays = []
    objects = []
    for pointer, value in walk(case):
        if isinstance(value, list):
            arrays.append(array_profile(pointer, value))
        elif isinstance(value, dict) and len(objects) < 200:
            objects.append({"pointer": pointer, "keys": sorted(map(str, value.keys()))[:100]})
    arrays.sort(key=lambda x: (
        not x["likely_record_array"],
        -x["recordish_density"],
        -x["length"],
        x["pointer"],
    ))
    out = {
        "case_path": str(Path(args.case).resolve()),
        "root_type": type(case).__name__,
        "root_keys": sorted(map(str, case.keys())) if isinstance(case, dict) else None,
        "case_id": case.get("case_id") if isinstance(case, dict) else None,
        "output_contract": case.get("output_contract") if isinstance(case, dict) else None,
        "arrays": arrays,
        "objects": objects,
    }
    dump_json(out, args.out)
    return 0


def record_id(record: dict[str, Any], index: int) -> Any:
    value = first_value(record, ID_KEYS)
    return value if value not in (None, "") else f"input-{index}"


def command_inventory(args: argparse.Namespace) -> int:
    case = load_json(args.case)
    records = resolve_pointer(case, args.records_pointer)
    if not isinstance(records, list):
        raise TypeError(f"{args.records_pointer} is {type(records).__name__}, expected list")
    inventory = []
    for i, item in enumerate(records):
        pointer = join_ptr(args.records_pointer.rstrip("/"), i)
        if not isinstance(item, dict):
            inventory.append({
                "input_index": i,
                "source_pointer": pointer,
                "record_id": f"input-{i}",
                "record_type": type(item).__name__,
                "raw_value": item,
                "missing_core_fields": ["object_record"],
            })
            continue
        title = first_value(item, TITLE_KEYS)
        authors = first_value(item, AUTHOR_KEYS)
        year = first_value(item, YEAR_KEYS)
        abstract = first_value(item, ABSTRACT_KEYS)
        venue = first_value(item, VENUE_KEYS)
        status = first_value(item, STATUS_KEYS)
        doi = first_value(item, ("doi",))
        pmid = first_value(item, ("pmid",))
        arxiv = first_value(item, ("arxiv_id", "arxiv"))
        missing = [
            name for name, value in (
                ("title", title), ("authors", authors), ("year", year),
                ("abstract", abstract), ("persistent_identifier", doi or pmid or arxiv),
            ) if value in (None, "", [])
        ]
        inventory.append({
            "input_index": i,
            "source_pointer": pointer,
            "record_id": record_id(item, i),
            "title": title,
            "authors": authors,
            "year_or_date": year,
            "venue": venue,
            "publication_status": status,
            "provenance": {key: item[key] for key in item if str(key).lower() in PROVENANCE_KEYS},
            "doi": doi,
            "pmid": pmid,
            "arxiv_id": arxiv,
            "normalized_title_key": norm_text(title),
            "normalized_authors_key": norm_text(authors),
            "normalized_doi_key": norm_doi(doi),
            "missing_core_fields": missing,
            "available_keys": sorted(map(str, item.keys())),
        })
    out = {
        "records_pointer": args.records_pointer,
        "input_total": len(records),
        "records": inventory,
    }
    dump_json(out, args.out)
    return 0


def schema_required(contract: Any) -> tuple[list[str], dict[str, Any]]:
    if not isinstance(contract, dict):
        return [], {}
    if isinstance(contract.get("required"), list):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        return [str(x) for x in contract["required"]], props
    # Some cases use a field:type mapping as the contract.
    ignored = {"description", "notes", "example", "schema_version", "type", "title"}
    candidates = {k: v for k, v in contract.items() if k not in ignored}
    if candidates and all(isinstance(k, str) for k in candidates):
        known_types = {"object", "array", "string", "number", "integer", "boolean", "null"}
        normalized = {k: ({"type": v} if isinstance(v, str) and v in known_types else v) for k, v in candidates.items()}
        return list(candidates), normalized
    return [], {}


def type_ok(value: Any, spec: Any) -> bool:
    if not isinstance(spec, dict):
        return True
    expected = spec.get("type")
    if isinstance(expected, list):
        return any(type_ok(value, {"type": x}) for x in expected)
    mapping = {
        "object": dict, "array": list, "string": str, "number": (int, float),
        "integer": int, "boolean": bool, "null": type(None),
    }
    if expected not in mapping:
        return True
    if expected in ("number", "integer") and isinstance(value, bool):
        return False
    return isinstance(value, mapping[expected])


SUPPORTED_SCHEMA_KEYS = {
    "$schema", "title", "description", "examples", "default",
    "type", "enum", "const", "required", "properties", "additionalProperties",
    "items", "minItems", "maxItems", "uniqueItems", "minProperties", "maxProperties",
    "minLength", "maxLength", "pattern", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "allOf", "anyOf", "oneOf",
}


def unsupported_schema_keywords(spec: Any, path: str = "$") -> list[str]:
    if not isinstance(spec, dict):
        return []
    errors = [f"{path}: unsupported schema keyword {key}" for key in spec if key not in SUPPORTED_SCHEMA_KEYS]
    props = spec.get("properties")
    if isinstance(props, dict):
        for key, child in props.items():
            errors.extend(unsupported_schema_keywords(child, f"{path}.properties.{key}"))
    if isinstance(spec.get("items"), dict):
        errors.extend(unsupported_schema_keywords(spec["items"], f"{path}.items"))
    for keyword in ("allOf", "anyOf", "oneOf"):
        if isinstance(spec.get(keyword), list):
            for i, child in enumerate(spec[keyword]):
                errors.extend(unsupported_schema_keywords(child, f"{path}.{keyword}[{i}]"))
    additional = spec.get("additionalProperties")
    if isinstance(additional, dict):
        errors.extend(unsupported_schema_keywords(additional, f"{path}.additionalProperties"))
    return errors


def validate_schema(value: Any, spec: Any, path: str = "$") -> list[str]:
    """Validate the deliberately supported JSON-Schema subset; reject the rest separately."""
    if not isinstance(spec, dict):
        return []
    errors: list[str] = []
    if not type_ok(value, spec):
        errors.append(f"{path}: wrong type; expected {spec.get('type')}")
        return errors
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        errors.append(f"{path}: value is not in enum {spec['enum']!r}")
    if "const" in spec and value != spec["const"]:
        errors.append(f"{path}: value does not equal const {spec['const']!r}")
    for keyword in ("allOf", "anyOf", "oneOf"):
        branches = spec.get(keyword)
        if not isinstance(branches, list):
            continue
        branch_errors = [validate_schema(value, branch, path) for branch in branches]
        passed = sum(not item for item in branch_errors)
        if keyword == "allOf" and passed != len(branches):
            errors.append(f"{path}: failed allOf")
        elif keyword == "anyOf" and passed == 0:
            errors.append(f"{path}: failed anyOf")
        elif keyword == "oneOf" and passed != 1:
            errors.append(f"{path}: failed oneOf (matched {passed} branches)")
    if isinstance(value, str):
        if isinstance(spec.get("minLength"), int) and len(value) < spec["minLength"]:
            errors.append(f"{path}: shorter than minLength {spec['minLength']}")
        if isinstance(spec.get("maxLength"), int) and len(value) > spec["maxLength"]:
            errors.append(f"{path}: longer than maxLength {spec['maxLength']}")
        if isinstance(spec.get("pattern"), str):
            try:
                if re.search(spec["pattern"], value) is None:
                    errors.append(f"{path}: does not match pattern {spec['pattern']!r}")
            except re.error as exc:
                errors.append(f"{path}: invalid contract regex: {exc}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(spec.get("minimum"), (int, float)) and value < spec["minimum"]:
            errors.append(f"{path}: below minimum {spec['minimum']}")
        if isinstance(spec.get("maximum"), (int, float)) and value > spec["maximum"]:
            errors.append(f"{path}: above maximum {spec['maximum']}")
        if isinstance(spec.get("exclusiveMinimum"), (int, float)) and value <= spec["exclusiveMinimum"]:
            errors.append(f"{path}: not above exclusiveMinimum {spec['exclusiveMinimum']}")
        if isinstance(spec.get("exclusiveMaximum"), (int, float)) and value >= spec["exclusiveMaximum"]:
            errors.append(f"{path}: not below exclusiveMaximum {spec['exclusiveMaximum']}")
    if isinstance(value, dict):
        required = spec.get("required") if isinstance(spec.get("required"), list) else []
        props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
        for key in required:
            if key not in value:
                errors.append(f"{path}: missing required field {key}")
        if isinstance(spec.get("minProperties"), int) and len(value) < spec["minProperties"]:
            errors.append(f"{path}: fewer than minProperties {spec['minProperties']}")
        if isinstance(spec.get("maxProperties"), int) and len(value) > spec["maxProperties"]:
            errors.append(f"{path}: more than maxProperties {spec['maxProperties']}")
        additional = spec.get("additionalProperties", True)
        for key in value:
            if key in props:
                continue
            if additional is False:
                errors.append(f"{path}: unexpected field {key}")
            elif isinstance(additional, dict):
                errors.extend(validate_schema(value[key], additional, f"{path}.{key}"))
        for key, child_spec in props.items():
            if key in value:
                errors.extend(validate_schema(value[key], child_spec, f"{path}.{key}"))
    elif isinstance(value, list):
        if isinstance(spec.get("minItems"), int) and len(value) < spec["minItems"]:
            errors.append(f"{path}: fewer than minItems {spec['minItems']}")
        if isinstance(spec.get("maxItems"), int) and len(value) > spec["maxItems"]:
            errors.append(f"{path}: more than maxItems {spec['maxItems']}")
        if spec.get("uniqueItems") is True:
            encoded = [json.dumps(x, ensure_ascii=False, sort_keys=True) for x in value]
            if len(encoded) != len(set(encoded)):
                errors.append(f"{path}: items are not unique")
        if isinstance(spec.get("items"), dict):
            for i, item in enumerate(value):
                errors.extend(validate_schema(item, spec["items"], f"{path}[{i}]"))
    return errors


def command_validate(args: argparse.Namespace) -> int:
    case = load_json(args.case)
    result = load_json(args.result)
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(result, dict):
        errors.append("result root must be an object")
        result_obj: dict[str, Any] = {}
    else:
        result_obj = result
    if isinstance(case, dict) and "case_id" in case:
        if "case_id" not in result_obj:
            errors.append("missing case_id")
        elif result_obj["case_id"] != case["case_id"]:
            errors.append(f"case_id mismatch: expected {case['case_id']!r}")
    contract = case.get("output_contract") if isinstance(case, dict) else None
    required, props = schema_required(contract)
    if isinstance(contract, dict) and (contract.get("type") == "object" or "properties" in contract or any(k in contract for k in ("allOf", "anyOf", "oneOf"))):
        unsupported = unsupported_schema_keywords(contract)
        errors.extend(unsupported)
        if not unsupported:
            errors.extend(validate_schema(result_obj, contract))
    else:
        for key in required:
            if key not in result_obj:
                errors.append(f"missing contract field: {key}")
            elif key in props and not type_ok(result_obj[key], props[key]):
                errors.append(f"wrong type for contract field: {key}")
    if not required:
        warnings.append("output_contract was absent or not recognized as a required-field schema; inspect it manually")
    report = {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "result_path": str(Path(args.result).resolve()),
        "recognized_required_fields": required,
    }
    dump_json(report, args.out)
    return 0 if not errors else 2


def command_coverage(args: argparse.Namespace) -> int:
    case = load_json(args.case)
    records = resolve_pointer(case, args.records_pointer)
    table = load_json(args.table)
    if isinstance(table, dict):
        for key in ("records", "screening_results", "items", "decisions"):
            if isinstance(table.get(key), list):
                table = table[key]
                break
    if not isinstance(records, list) or not isinstance(table, list):
        raise TypeError("records and table must both resolve to arrays")
    expected = [join_ptr(args.records_pointer.rstrip("/"), i) for i in range(len(records))]
    observed = []
    invalid_rows = []
    for i, row in enumerate(table):
        if not isinstance(row, dict) or args.table_id_key not in row:
            invalid_rows.append(i)
        else:
            observed.append(str(row[args.table_id_key]))
    expected_set = set(expected)
    observed_set = set(observed)
    duplicates = sorted({x for x in observed if observed.count(x) > 1})
    report = {
        "valid": not invalid_rows and not duplicates and expected_set == observed_set and len(observed) == len(expected),
        "input_total": len(expected),
        "table_rows": len(table),
        "missing": sorted(expected_set - observed_set),
        "unexpected": sorted(observed_set - expected_set),
        "duplicate_source_pointers": duplicates,
        "rows_missing_id_key": invalid_rows,
    }
    dump_json(report, args.out)
    return 0 if report["valid"] else 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    q = sub.add_parser("inspect", help="summarize JSON structure and likely record arrays")
    q.add_argument("--case", required=True)
    q.add_argument("--out")
    q.set_defaults(func=command_inspect)

    q = sub.add_parser("inventory", help="create a source-preserving record inventory")
    q.add_argument("--case", required=True)
    q.add_argument("--records-pointer", required=True)
    q.add_argument("--out")
    q.set_defaults(func=command_inventory)

    q = sub.add_parser("validate", help="check JSON, case_id, and common contract requirements")
    q.add_argument("--case", required=True)
    q.add_argument("--result", required=True)
    q.add_argument("--out")
    q.set_defaults(func=command_validate)

    q = sub.add_parser("coverage", help="compare record JSON Pointers with a decision table")
    q.add_argument("--case", required=True)
    q.add_argument("--records-pointer", required=True)
    q.add_argument("--table", required=True)
    q.add_argument("--table-id-key", default="source_pointer")
    q.add_argument("--out")
    q.set_defaults(func=command_coverage)
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"case_tool: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
