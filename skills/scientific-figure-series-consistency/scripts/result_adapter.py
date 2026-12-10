#!/usr/bin/env python3
"""Explicit, recursive adapter from runtime evidence to an organizer output_contract."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class FieldSpec:
    name: str
    type: Optional[str] = None
    required: bool = False
    item_type: Optional[str] = None
    enum: Optional[List[Any]] = None
    description: Optional[str] = None


CORE_ALIASES: Dict[str, Tuple[str, ...]] = {
    "case_id": ("case_id", "caseId", "id"),
    "status": ("status", "run_status", "result_status"),
    "summary": ("summary", "result", "description", "main_result"),
    "figures": ("figures", "figure_files", "normalized_figures", "output_figures",
                "svg_figures", "normalized_svgs", "figure_paths", "editable_figures"),
    "previews": ("previews", "preview_files", "pngs", "images", "renders", "png_previews"),
    "style_spec": ("style_spec", "style_config", "style", "style_spec_path",
                   "style_config_path", "style_configuration", "styleSettings"),
    "asset_map": ("asset_map", "assets_map", "asset_mapping", "asset_mappings",
                  "asset_map_path", "assets_map_path", "asset_to_stage", "asset_correspondence"),
    "artifacts": ("artifacts", "outputs", "files", "deliverables"),
    "evidence": ("evidence", "evidence_logs", "evidence_files", "audit"),
    "change_log": ("change_log", "changes", "change_record", "change_logs"),
    "validation": ("validation", "validation_report", "quality_report", "checks"),
    "limitations": ("limitations", "uncertainties", "uncertainty", "limitation", "caveats"),
    "warnings": ("warnings", "exceptions", "issues"),
    "manual_review": ("manual_review", "review_items", "ambiguities"),
    "run_id": ("run_id", "runId", "fingerprint"),
    "tool_version": ("tool_version", "version"),
    "render_report": ("render_report", "rendering", "render_evidence"),
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _alias_index() -> Dict[str, str]:
    index: Dict[str, str] = {}
    for core, aliases in CORE_ALIASES.items():
        for alias in aliases:
            index[_norm(alias)] = core
    return index


ALIAS_INDEX = _alias_index()


def _type_of(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return None


def _field_schema(item: Any) -> Optional[Tuple[str, Dict[str, Any], bool]]:
    if isinstance(item, str):
        return item, {}, False
    if not isinstance(item, dict):
        return None
    name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
    if not name:
        return None
    detail = dict(item)
    for key in ("name", "field", "key", "id", "required"):
        detail.pop(key, None)
    return str(name), detail, bool(item.get("required"))


def contract_schema(contract: Any) -> Dict[str, Any]:
    """Normalize JSON-Schema, field lists, and simple name->type maps."""
    if contract is None:
        return {"type": "object", "properties": {}}
    if isinstance(contract, dict) and isinstance(contract.get("output_contract"), (dict, list)):
        return contract_schema(contract["output_contract"])
    if isinstance(contract, dict):
        for list_key in ("fields", "result_fields", "outputs"):
            if isinstance(contract.get(list_key), list):
                return contract_schema(contract[list_key])
        if isinstance(contract.get("properties"), dict):
            return contract
    if isinstance(contract, list):
        properties: Dict[str, Any] = {}
        required: List[str] = []
        for item in contract:
            parsed = _field_schema(item)
            if not parsed:
                continue
            name, detail, is_required = parsed
            properties[name] = detail
            if is_required:
                required.append(name)
        return {"type": "object", "properties": properties, "required": required}
    if not isinstance(contract, dict):
        return {"type": "object", "properties": {}}

    meta = {"type", "required", "description", "schema", "title", "$schema", "properties"}
    properties: Dict[str, Any] = {}
    required = list(contract.get("required") or []) if isinstance(contract.get("required"), list) else []
    for name, detail in contract.items():
        if name in meta:
            continue
        if isinstance(detail, str):
            properties[str(name)] = {"type": detail} if detail in {
                "string", "array", "object", "integer", "number", "boolean", "null"
            } else {}
        elif isinstance(detail, dict):
            copied = dict(detail)
            if copied.pop("required", False) and str(name) not in required:
                required.append(str(name))
            properties[str(name)] = copied
        else:
            properties[str(name)] = {}
    return {"type": "object", "properties": properties, "required": required}


def parse_contract(contract: Any) -> List[FieldSpec]:
    """Return top-level field specs for inventory and validation summaries."""
    schema = contract_schema(contract)
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
    fields: List[FieldSpec] = []
    for name, detail in properties.items():
        detail = detail if isinstance(detail, dict) else {}
        fields.append(FieldSpec(
            name=str(name), type=detail.get("type") if isinstance(detail.get("type"), str) else None,
            required=str(name) in required,
            item_type=(detail.get("items") or {}).get("type") if isinstance(detail.get("items"), dict) else None,
            enum=detail.get("enum") if isinstance(detail.get("enum"), list) else None,
            description=detail.get("description"),
        ))
    return fields


def _flatten_paths(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def coerce(value: Any, spec: FieldSpec) -> Any:
    """Coerce representation only; unknown scalars remain null rather than fabricated."""
    if value is None:
        if spec.type == "array":
            return []
        if spec.type == "object":
            return {}
        return None
    target = spec.type
    if target == "array":
        return value if isinstance(value, list) else [value]
    if target == "object":
        return value if isinstance(value, dict) else {"value": value}
    if target == "string":
        if isinstance(value, str):
            return value
        if isinstance(value, (list, dict)):
            return _flatten_paths(value) if isinstance(value, list) else json.dumps(value, ensure_ascii=False, sort_keys=True)
        return str(value)
    if target == "integer":
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if target == "number":
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if target == "boolean":
        if isinstance(value, str):
            return value.strip().lower() in {"true", "yes", "1", "success"}
        return bool(value)
    return value


def _core_lookup(name: str, local_core: Dict[str, Any], root_core: Dict[str, Any]) -> Tuple[Optional[str], Any]:
    key = _norm(name)
    # Contract aliases must always read the canonical runtime field. Otherwise a
    # stale pre-validation alias (for example run_status="success") can override
    # the updated canonical status="partial" during re-adaptation.
    canonical = ALIAS_INDEX.get(key)
    if canonical is not None:
        # The root core is the authoritative runtime state. Nested contract
        # objects may contain stale aliases/canonical-looking copies from an
        # earlier adaptation and must not override the final root status.
        if canonical in root_core:
            return canonical, root_core.get(canonical)
        if canonical in local_core:
            return canonical, local_core.get(canonical)
        return None, None
    if key in local_core:
        return key, local_core.get(key)
    if key in root_core:
        return key, root_core.get(key)
    return None, None


def _adapt_object(schema: Dict[str, Any], local_core: Dict[str, Any], root_core: Dict[str, Any],
                  path: str, mapped: Dict[str, Any], unmapped: List[Dict[str, Any]],
                  type_notes: List[Dict[str, Any]], declared: List[str]) -> Dict[str, Any]:
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
    out: Dict[str, Any] = {}
    for name, detail in properties.items():
        detail = detail if isinstance(detail, dict) else {}
        full = f"{path}.{name}" if path else str(name)
        declared.append(full)
        typ = detail.get("type") if isinstance(detail.get("type"), str) else None
        core_key, value = _core_lookup(str(name), local_core, root_core)
        nested_props = detail.get("properties") if isinstance(detail.get("properties"), dict) else None
        if typ == "object" and nested_props is not None:
            child_core = value if isinstance(value, dict) else local_core
            out[str(name)] = _adapt_object(detail, child_core, root_core, full,
                                            mapped, unmapped, type_notes, declared)
            if core_key is not None:
                mapped[full] = core_key
            continue
        spec = FieldSpec(
            name=str(name), type=typ, required=str(name) in required,
            item_type=(detail.get("items") or {}).get("type") if isinstance(detail.get("items"), dict) else None,
            enum=detail.get("enum") if isinstance(detail.get("enum"), list) else None,
            description=detail.get("description"),
        )
        if core_key is None:
            unmapped.append({"field": full, "required": spec.required,
                             "reason": "no explicit alias mapping"})
        else:
            mapped[full] = core_key
        coerced = coerce(value, spec)
        if value is not None and typ and _type_of(coerced) != typ and not (
            typ == "number" and _type_of(coerced) == "integer"
        ):
            type_notes.append({"field": full, "declared": typ, "actual": _type_of(coerced)})
        if spec.enum and coerced not in spec.enum:
            unmapped.append({"field": full, "required": spec.required,
                             "reason": "value outside declared enum", "value": coerced})
        out[str(name)] = coerced
    return out


def validate_contract_value(value: Any, contract: Any) -> List[Dict[str, Any]]:
    """Validate the practical JSON-Schema subset used by challenge contracts."""
    schema = contract_schema(contract)
    issues: List[Dict[str, Any]] = []

    def walk(current: Any, detail: Dict[str, Any], path: str) -> None:
        declared_type = detail.get("type")
        actual = _type_of(current)
        if declared_type and actual != declared_type and not (declared_type == "number" and actual == "integer"):
            issues.append({"path": path or "$", "constraint": "type",
                           "expected": declared_type, "actual": actual})
            return
        if "enum" in detail and isinstance(detail["enum"], list) and current not in detail["enum"]:
            issues.append({"path": path or "$", "constraint": "enum", "value": current})
        if isinstance(current, dict):
            properties = detail.get("properties") if isinstance(detail.get("properties"), dict) else {}
            required = detail.get("required") if isinstance(detail.get("required"), list) else []
            for name in required:
                if name not in current or current[name] is None:
                    issues.append({"path": f"{path}.{name}" if path else str(name),
                                   "constraint": "required"})
            for name, child in properties.items():
                if name in current:
                    walk(current[name], child if isinstance(child, dict) else {},
                         f"{path}.{name}" if path else str(name))
        elif isinstance(current, list):
            if isinstance(detail.get("minItems"), int) and len(current) < detail["minItems"]:
                issues.append({"path": path or "$", "constraint": "minItems",
                               "expected": detail["minItems"], "actual": len(current)})
            if isinstance(detail.get("maxItems"), int) and len(current) > detail["maxItems"]:
                issues.append({"path": path or "$", "constraint": "maxItems",
                               "expected": detail["maxItems"], "actual": len(current)})
            item_schema = detail.get("items") if isinstance(detail.get("items"), dict) else {}
            for index, item in enumerate(current):
                walk(item, item_schema, f"{path}[{index}]")
        elif isinstance(current, str):
            if isinstance(detail.get("minLength"), int) and len(current) < detail["minLength"]:
                issues.append({"path": path or "$", "constraint": "minLength"})
            if isinstance(detail.get("pattern"), str):
                try:
                    if re.search(detail["pattern"], current) is None:
                        issues.append({"path": path or "$", "constraint": "pattern",
                                       "pattern": detail["pattern"], "value": current})
                except re.error:
                    issues.append({"path": path or "$", "constraint": "invalid_contract_pattern"})

    walk(value, schema, "")
    return issues


def adapt_result(core: Dict[str, Any], contract: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return a core-rich result with recursively populated contract fields."""
    schema = contract_schema(contract)
    result: Dict[str, Any] = dict(core)
    mapped: Dict[str, Any] = {}
    unmapped: List[Dict[str, Any]] = []
    type_notes: List[Dict[str, Any]] = []
    declared: List[str] = []
    adapted = _adapt_object(schema, core, core, "", mapped, unmapped, type_notes, declared)
    result.update(adapted)
    report = {
        "adapter_version": "1.2.0",
        "declared_fields": declared,
        "mapped_fields": mapped,
        "unmapped_fields": unmapped,
        "type_notes": type_notes,
        "required_unmapped": [u["field"] for u in unmapped if u["required"]],
    }
    result["contract_adapter"] = report
    return result, report
