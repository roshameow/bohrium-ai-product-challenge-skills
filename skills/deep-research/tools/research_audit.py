#!/usr/bin/env python3
"""Dependency-free scaffold and structural audit for traceable-deep-research.

This helper does not judge scientific truth. It preserves the case contract,
creates auditable working files, and catches common structural omissions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

CASE_ID_KEYS = ("case_id", "caseId", "caseID")
FALLBACK_ID_KEYS = ("task_id", "taskId", "id", "case")
CONTRACT_KEYS = ("output_contract", "outputContract", "output_schema", "outputSchema")
SCHEMA_STRUCTURAL_KEYS = {"$schema", "$id", "$comment", "$defs", "definitions", "required"}
SCHEMA_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
SCHEMA_DETECTION_KEYS = {
    "type", "properties", "items", "required", "description", "title", "$schema",
    "$id", "$comment", "$defs", "definitions", "default", "enum", "const",
    "additionalProperties", "allOf", "oneOf", "anyOf", "format", "pattern",
    "minItems", "maxItems", "uniqueItems", "minLength", "maxLength", "minimum",
    "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "patternProperties", "propertyNames", "dependencies", "dependentRequired",
    "dependentSchemas", "if", "then", "else", "not", "contains", "minContains",
    "maxContains", "prefixItems", "unevaluatedItems", "unevaluatedProperties",
    "examples", "example", "readOnly", "writeOnly", "deprecated",
    "contentEncoding", "contentMediaType",
}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path: Path) -> Optional[str]:
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def deep_find(obj: Any, keys: Iterable[str]) -> Any:
    ordered = list(keys)
    if isinstance(obj, dict):
        for key in ordered:
            if key in obj:
                return obj[key]
        for value in obj.values():
            found = deep_find(value, ordered)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = deep_find(value, ordered)
            if found is not None:
                return found
    return None


def case_id(case: Any, path: Path) -> str:
    def search(keys: Tuple[str, ...]) -> Optional[str]:
        def walk(obj: Any) -> Optional[str]:
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if key in CONTRACT_KEYS:
                        continue
                    if key in keys and isinstance(value, (str, int)) and str(value).strip():
                        return str(value)
                    found = walk(value)
                    if found is not None:
                        return found
            elif isinstance(obj, list):
                for value in obj:
                    found = walk(value)
                    if found is not None:
                        return found
            return None

        return walk(case)

    found = search(CASE_ID_KEYS)
    if found is None and isinstance(case, dict):
        for key in FALLBACK_ID_KEYS:
            value = case.get(key)
            if isinstance(value, (str, int)) and str(value).strip():
                found = str(value)
                break
    if found is None:
        found = search(FALLBACK_ID_KEYS)
    return found if found is not None else path.stem


def resolve_ref(schema: Dict[str, Any], root: Any) -> Dict[str, Any]:
    ref = schema.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return schema
    node = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return schema
    return node if isinstance(node, dict) else schema


def looks_like_schema_object(contract: Any) -> bool:
    if not isinstance(contract, dict):
        return False
    if any(key in contract for key in ("properties", "$ref", "allOf", "oneOf", "anyOf")):
        return True
    schema_type = contract.get("type")
    return (
        isinstance(schema_type, str)
        and schema_type in SCHEMA_TYPES
        and set(contract) <= SCHEMA_DETECTION_KEYS
    )


def empty_for_schema(schema: Any, root: Any = None) -> Any:
    if not isinstance(schema, dict):
        return None
    if root is None:
        root = schema
    resolved = resolve_ref(schema, root)
    if resolved is not schema:
        return empty_for_schema(resolved, root)
    if "allOf" in schema and isinstance(schema["allOf"], list):
        merged: Dict[str, Any] = {}
        for branch in schema["allOf"]:
            value = empty_for_schema(branch, root)
            if isinstance(value, dict):
                merged.update(value)
        if merged or schema.get("type") == "object":
            return merged
    if "default" in schema:
        return schema["default"]
    if "const" in schema:
        return schema["const"]
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        for candidate in schema_type:
            if candidate != "null":
                narrowed = dict(schema)
                narrowed["type"] = candidate
                return empty_for_schema(narrowed, root)
        return None
    properties = schema.get("properties")
    if schema_type == "object" or isinstance(properties, dict):
        result = {key: empty_for_schema(value, root) for key, value in (properties or {}).items()}
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in result:
                    result[key] = None
        return result
    if schema_type == "array":
        return []
    if schema_type == "string":
        return ""
    if schema_type in ("number", "integer"):
        return 0
    if schema_type == "boolean":
        return False
    for branch_key in ("oneOf", "anyOf"):
        branches = schema.get(branch_key)
        if isinstance(branches, list):
            for branch in branches:
                candidate = empty_for_schema(branch, root)
                if candidate is not None:
                    return candidate
    return None


def is_schema_dict(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if any(key in value for key in ("properties", "$ref", "allOf", "oneOf", "anyOf")):
        return True
    schema_type = value.get("type")
    if isinstance(schema_type, str):
        return schema_type in SCHEMA_TYPES
    if isinstance(schema_type, list):
        return all(item in SCHEMA_TYPES for item in schema_type)
    return False


def scaffold_value(value: Any, root: Any) -> Any:
    if isinstance(value, dict):
        if is_schema_dict(value):
            return empty_for_schema(value, root)
        return scaffold_from_contract(value)
    if isinstance(value, list):
        return []
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0
    return ""


def scaffold_from_contract(contract: Any) -> Dict[str, Any]:
    if not isinstance(contract, dict):
        return {}
    # A wrapper such as {"required": [...], "fields": {...}}.
    if isinstance(contract.get("fields"), dict):
        result = {key: scaffold_value(value, contract) for key, value in contract["fields"].items()}
        required = contract.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in result:
                    result[key] = ""
        return result
    # A JSON Schema object, including $ref/allOf-based definitions.
    if looks_like_schema_object(contract):
        value = empty_for_schema(contract, contract)
        return value if isinstance(value, dict) else {}
    # Some cases describe the contract as an example-shaped field map,
    # including maps whose values are themselves small schemas.
    result: Dict[str, Any] = {}
    for key, value in contract.items():
        if key in SCHEMA_STRUCTURAL_KEYS:
            continue
        result[key] = scaffold_value(value, contract)
    return result


def contract_paths(contract: Any, prefix: str = "", root: Any = None) -> List[str]:
    if not isinstance(contract, dict):
        return []
    if root is None:
        root = contract
    resolved = resolve_ref(contract, root)
    if resolved is not contract:
        return contract_paths(resolved, prefix, root)
    all_of = contract.get("allOf")
    if isinstance(all_of, list):
        out: List[str] = []
        for branch in all_of:
            for path in contract_paths(branch, prefix, root):
                if path not in out:
                    out.append(path)
        return out
    if isinstance(contract.get("fields"), dict):
        out = []
        for key, sub in contract["fields"].items():
            path = f"{prefix}.{key}" if prefix else key
            out.append(path)
            out.extend(contract_paths(sub, path, root))
        required = contract.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str):
                    path = f"{prefix}.{key}" if prefix else key
                    if path not in out:
                        out.append(path)
        return out
    properties = contract.get("properties")
    if isinstance(properties, dict):
        out = []
        for key, sub in properties.items():
            path = f"{prefix}.{key}" if prefix else key
            out.append(path)
            out.extend(contract_paths(sub, path, root))
        required = contract.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str):
                    path = f"{prefix}.{key}" if prefix else key
                    if path not in out:
                        out.append(path)
        return out
    # Example-shaped field map. Skip a schema that has no object fields to check.
    if looks_like_schema_object(contract):
        return []
    out = []
    for key, sub in contract.items():
        if key in SCHEMA_STRUCTURAL_KEYS:
            continue
        path = f"{prefix}.{key}" if prefix else key
        out.append(path)
        if isinstance(sub, dict):
            out.extend(contract_paths(sub, path, root))
    return out


def has_path(obj: Any, dotted: str) -> bool:
    current = obj
    for part in dotted.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def read_jsonl(path: Path) -> Tuple[List[Dict[str, Any]], List[str]]:
    rows: List[Dict[str, Any]] = []
    errors: List[str] = []
    if not path.exists():
        return rows, [f"missing file: {path}"]
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
            if not isinstance(value, dict):
                errors.append(f"{path}:{number}: row is not an object")
            else:
                rows.append(value)
        except json.JSONDecodeError as exc:
            errors.append(f"{path}:{number}: invalid JSON: {exc}")
    return rows, errors


def cmd_init(args: argparse.Namespace) -> int:
    case_path = Path(args.case)
    task_path = Path(args.task)
    work = Path(args.work)
    output = Path(args.output)
    case = read_json(case_path)
    cid = case_id(case, case_path)
    contract = deep_find(case, CONTRACT_KEYS)
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    state = {
        "case_id": cid,
        "status": "initialized",
        "created_at": now(),
        "input_identity": {
            "case_path": str(case_path),
            "case_sha256": sha256(case_path),
            "task_path": str(task_path),
            "task_sha256": sha256(task_path),
            "output_contract_found": contract is not None,
        },
        "scope": {"corpus_mode": "unknown", "constraints": [], "decision_use": ""},
        "question_frame": {},
        "subquestions": [],
        "eligibility": {"include": [], "exclude": []},
        "search_plan": [],
        "stop_conditions": [],
        "stop_reason": "",
        "source_inventory": [],
        "change_log": [],
    }
    write_json(work / "research_state.json", state)
    write_json(output / "research_state.json", state)

    result = scaffold_from_contract(contract)
    result["case_id"] = cid
    if "status" in result:
        result["status"] = "partial"
    write_json(output / "result.json", result)

    for path in (work / "evidence_matrix.jsonl", work / "screening_log.jsonl"):
        path.write_text("", encoding="utf-8")
    (work / "tool_log.jsonl").write_text(
        json.dumps({
            "timestamp": now(), "step": "init", "tool": "research_audit.py",
            "parameters": {"case": str(case_path), "task": str(task_path)},
            "status": "ok", "result": "scaffold created"
        }, ensure_ascii=False) + "\n", encoding="utf-8")
    (output / "report.md").write_text(
        f"# Deep research report — {cid}\n\n"
        "## Executive answer\n\nPending evidence synthesis.\n\n"
        "## Scope and protocol\n\n"
        "## Selection accounting\n\n"
        "## Findings by subquestion\n\n"
        "## Conflicts and uncertainty\n\n"
        "## Limitations and bounded gaps\n\n"
        "## Conclusion\n",
        encoding="utf-8",
    )
    print(f"initialized case {cid} in {work} and {output}")
    if contract is None:
        print("WARNING: no output_contract found; inspect case.json manually", file=sys.stderr)
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    errors: List[str] = []
    warnings: List[str] = []
    case_path = Path(args.case)
    result_path = Path(args.result)
    evidence_path = Path(args.evidence) if args.evidence else None
    report_path = Path(args.report) if args.report else None

    try:
        case = read_json(case_path)
    except Exception as exc:
        print(f"ERROR: cannot read case: {exc}", file=sys.stderr)
        return 2
    cid = case_id(case, case_path)
    contract = deep_find(case, CONTRACT_KEYS)
    try:
        result = read_json(result_path)
    except Exception as exc:
        print(f"ERROR: cannot read result: {exc}", file=sys.stderr)
        return 2
    if not isinstance(result, dict):
        errors.append("result.json root is not an object")
    else:
        if str(result.get("case_id", "")) != cid:
            errors.append(f"case_id mismatch: expected {cid!r}, got {result.get('case_id')!r}")
        for path in contract_paths(contract):
            if not has_path(result, path):
                errors.append(f"missing output_contract field: {path}")
        status = result.get("status")
        if status not in (None, "complete", "partial", "failed"):
            warnings.append(f"unusual status value: {status!r}")

    rows: List[Dict[str, Any]] = []
    seen = set()
    if evidence_path is not None:
        rows, row_errors = read_jsonl(evidence_path)
        errors.extend(row_errors)
        required = ("evidence_id", "source_id", "locator", "quote")
        for index, row in enumerate(rows, 1):
            eid = row.get("evidence_id")
            if not eid:
                errors.append(f"evidence row {index}: missing evidence_id")
            elif eid in seen:
                errors.append(f"evidence row {index}: duplicate evidence_id {eid}")
            else:
                seen.add(eid)
            for key in required[1:]:
                if not row.get(key):
                    warnings.append(f"evidence {eid or index}: empty {key}")
            if row.get("confidence") == "high" and not row.get("locator"):
                errors.append(f"evidence {eid or index}: high confidence without locator")
        if not rows:
            warnings.append("evidence matrix has no rows")

    if report_path is not None:
        if not report_path.exists():
            errors.append(f"missing report: {report_path}")
        else:
            report = report_path.read_text(encoding="utf-8")
            if len(report.strip()) < 200:
                warnings.append("report is very short")
            referenced = set(re.findall(r"\bE\d{1,5}\b", report))
            if evidence_path is not None:
                unknown = sorted(referenced - seen)
                if unknown:
                    errors.append("report references unknown evidence IDs: " + ", ".join(unknown))
                if rows and not referenced:
                    warnings.append("report contains no E## evidence references")
            risky = re.findall(r"\b(proves?|definitive(?:ly)?|no studies exist|first ever|globally complete)\b", report, re.I)
            if risky:
                warnings.append("review potentially overstrong wording: " + ", ".join(sorted(set(risky))))

    for msg in errors:
        print("ERROR:", msg)
    for msg in warnings:
        print("WARNING:", msg)
    print(json.dumps({
        "case_id": cid,
        "errors": len(errors),
        "warnings": len(warnings),
        "evidence_rows": len(rows),
    }, ensure_ascii=False))
    return 1 if errors else 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="create a contract-preserving scaffold")
    init.add_argument("--case", required=True)
    init.add_argument("--task", required=True)
    init.add_argument("--work", required=True)
    init.add_argument("--output", required=True)
    init.set_defaults(func=cmd_init)
    audit = sub.add_parser("audit", help="audit contract structure and optional evidence/report files")
    audit.add_argument("--case", required=True)
    audit.add_argument("--result", required=True)
    audit.add_argument("--evidence", help="optional evidence JSONL to validate")
    audit.add_argument("--report", help="optional report to check against evidence IDs")
    audit.set_defaults(func=cmd_audit)
    return p


def main() -> int:
    args = parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
