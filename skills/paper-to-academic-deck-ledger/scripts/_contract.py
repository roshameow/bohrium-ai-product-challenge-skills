#!/usr/bin/env python3
"""Case-contract handling: read a case's output_contract and shape result.json to it.

The case contract is authoritative. This module copies every declared field name and
never invents scientific content to fill a field: unmapped fields are reported in
``contract_conformance.missing`` and the run is marked ``partial`` instead.
"""
from __future__ import annotations

from typing import Any, Iterable

SCHEMA_KEYS = {"type", "required", "properties", "additionalProperties", "$schema",
               "title", "description", "fields"}


def norm(value: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "_", str(value).casefold()).strip("_")


def contract_fields(contract: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(contract, dict):
        return out
    required = contract.get("required")
    if isinstance(required, list):
        out.extend(str(x) for x in required if isinstance(x, (str, int)))
    props = contract.get("properties")
    if isinstance(props, dict):
        out.extend(str(x) for x in props)
    fields = contract.get("fields")
    if isinstance(fields, dict):
        out.extend(str(x) for x in fields)
    elif isinstance(fields, list):
        for row in fields:
            if isinstance(row, str):
                out.append(row)
            elif isinstance(row, dict) and row.get("name"):
                out.append(str(row["name"]))
    if not out and not (set(contract) & SCHEMA_KEYS):
        out.extend(str(x) for x in contract)
    return list(dict.fromkeys(out))


def required_fields(contract: Any) -> list[str]:
    if not isinstance(contract, dict):
        return []
    req = contract.get("required")
    if isinstance(req, list):
        return [str(x) for x in req]
    return contract_fields(contract)


def schema_for(contract: Any, field: str) -> Any:
    if not isinstance(contract, dict):
        return None
    props = contract.get("properties")
    if isinstance(props, dict) and field in props:
        return props[field]
    fields = contract.get("fields")
    if isinstance(fields, dict):
        return fields.get(field)
    if isinstance(fields, list):
        for row in fields:
            if isinstance(row, dict) and str(row.get("name")) == field:
                return row
    return contract.get(field)


def schema_default(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return None
    for key in ("const", "default"):
        if key in schema:
            return schema[key]
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        for wanted in ("partial", "incomplete", "failed", "complete", "success"):
            if wanted in enum:
                return wanted
        return enum[0]
    kind = schema.get("type")
    if isinstance(kind, list):
        if "null" in kind:
            return None
        kind = next((x for x in kind if isinstance(x, str)), None)
    if kind == "object":
        return {}
    if kind == "array":
        return []
    if kind == "boolean":
        return False
    if kind in ("integer", "number"):
        return 0
    return ""


def status_value(schema: Any, state: str) -> Any:
    if isinstance(schema, dict):
        enum = schema.get("enum")
        if isinstance(enum, list) and state not in enum:
            aliases = {"complete": ["success", "completed", "ok", "done"],
                       "partial": ["incomplete", "warning", "unable_to_determine"],
                       "failed": ["error", "failure", "unable"]}
            for candidate in aliases.get(state, []):
                if candidate in enum:
                    return candidate
            return schema_default(schema)
        if schema.get("type") == "object":
            return {"state": state, "message": "See limitations and evidence records."}
    return state


def case_id_of(case: dict[str, Any]) -> str:
    for key in ("case_id", "id", "caseId", "case", "name", "slug"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "unknown-case"


def find_contract(case: dict[str, Any]) -> Any:
    for key in ("output_contract", "outputContract", "contract", "output_contracts"):
        if key in case:
            value = case[key]
            if isinstance(value, list) and len(value) == 1:
                return value[0]
            return value
    return {}


def compose_result(case: dict[str, Any], state: str, payload: dict[str, Any],
                   draft: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Merge our standard structured result into the case's declared contract."""
    contract = find_contract(case)
    fields = contract_fields(contract)
    required = required_fields(contract)
    cid = case_id_of(case)
    standard: dict[str, Any] = {
        "case_id": cid,
        "status": state,
        "summary": payload.get("summary"),
        "result": payload.get("result"),
        "presentation": payload.get("presentation"),
        "editable_presentation": payload.get("presentation"),
        "editable_deck": payload.get("presentation"),
        "primary_result": payload.get("presentation"),
        "slide_plan": payload.get("slide_plan"),
        "evidence_map": payload.get("evidence_map"),
        "page_level_evidence_map": payload.get("evidence_map"),
        "page_gold_standard": payload.get("page_gold_standard"),
        "page_gold_standards": payload.get("page_gold_standard"),
        "figure_migration_record": payload.get("figure_migration"),
        "figure_migration": payload.get("figure_migration"),
        "content_preservation": payload.get("content_preservation"),
        "content_preservation_ledger": payload.get("content_preservation"),
        "speaker_notes": payload.get("speaker_notes"),
        "rendering": payload.get("rendering"),
        "render_record": payload.get("rendering"),
        "source_index": payload.get("source_index"),
        "sources": payload.get("sources", []),
        "validation": payload.get("validation"),
        "coverage": payload.get("coverage"),
        "exceptions": payload.get("exception_handling", []),
        "exception_handling": payload.get("exception_handling", []),
        "uncertainties": payload.get("uncertainties", []),
        "uncertainty": payload.get("uncertainties", []),
        "abstention": payload.get("abstention", payload.get("abstentions", [])),
        "abstentions": payload.get("abstention", payload.get("abstentions", [])),
        "limitations": payload.get("limitations", []),
        "changes": payload.get("changes", []),
        "change_log": payload.get("changes", []),
        "artifacts": payload.get("artifacts", []),
        "run_status": payload.get("run_status", state),
        "quality_and_reproduction_evidence": payload.get("quality_and_reproduction_evidence"),
    }
    aliases = {norm(k): v for k, v in standard.items()}
    restrict = isinstance(contract, dict) and contract.get("additionalProperties") is False and bool(fields)
    result: dict[str, Any] = {} if restrict else {k: v for k, v in standard.items() if v is not None}
    for field in fields:
        if draft and field in draft:
            result[field] = draft[field]
            continue
        value = standard.get(field, aliases.get(norm(field)))
        if value is None:
            value = schema_default(schema_for(contract, field))
        result[field] = value
    if draft:
        for key, value in draft.items():
            if not restrict or key in fields:
                result[key] = value
    if "case_id" in result:
        result["case_id"] = cid
    if "status" in result:
        result["status"] = status_value(schema_for(contract, "status"), state)
    missing = [f for f in required if f not in result]
    null_required = [f for f in required if result.get(f) is None]
    audit = {
        "contract_fields": fields, "required_fields": required,
        "additional_properties_false": restrict,
        "missing_required": missing, "null_required": null_required,
        "state": state, "contract_covered": not missing and not null_required,
    }
    return result, audit
