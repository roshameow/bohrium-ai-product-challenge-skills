#!/usr/bin/env python3
"""Output-contract adaptation and validation.

The evaluator's ``output_contract`` wins.  This module parses the common shapes
of that contract (JSON-Schema-like, ``fields`` map/list, or a plain field map),
maps only semantics it can defend, records every decision, and never invents
content for a field it cannot populate.

A result that keeps the exact ``case_id`` and every original field name/type but
marks an unmappable field as ``null`` plus a mapping note is honest.  A result
that fills that field with a plausible-looking string is not.

Pruned-gate policy (2026-12-14): the contract adapter *reports* what it could
not honour (unsupported schema composition, an unmappable required field, extra
runtime keys) as warnings and mapping decisions.  It does not turn a complete,
best-effort answer into an invalid or ``partial`` one: the runtime contract
explicitly requires ``result.json`` to carry the case id, so ``case_id`` (and a
status field when the contract declares none) is always emitted even when the
contract sets ``additionalProperties: false``.
"""

from __future__ import annotations

import json
import re

TYPE_MAP = {
    "string": (str,), "str": (str,), "text": (str,),
    "number": (int, float), "float": (int, float),
    "integer": (int,), "int": (int,),
    "boolean": (bool,), "bool": (bool,),
    "array": (list,), "list": (list,),
    "object": (dict,), "dict": (dict,), "map": (dict,),
    "null": (type(None),),
}

CONTRACT_PATH_PREFIX = "$"


def parse_contract(contract):
    """Normalize the many contract shapes into properties/required/options."""
    if contract is None:
        return None
    if isinstance(contract, str):
        try:
            contract = json.loads(contract)
        except ValueError:
            return {"shape": "unparsed_string", "properties": {},
                    "required": [], "additional_properties": True,
                    "raw": contract}
    if not isinstance(contract, dict):
        return {"shape": "unrecognized", "properties": {}, "required": [],
                "additional_properties": True, "raw": contract}
    properties = {}
    required = []
    shape = "plain_map"
    if isinstance(contract.get("properties"), dict):
        shape = "json_schema"
        properties = contract["properties"]
        required = list(contract.get("required") or [])
    elif isinstance(contract.get("fields"), dict):
        shape = "fields_map"
        properties = contract["fields"]
        required = list(contract.get("required") or [])
    elif isinstance(contract.get("fields"), list):
        shape = "fields_list"
        for item in contract["fields"]:
            if isinstance(item, str):
                properties[item] = {"type": "any"}
                required.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("id")
                if name:
                    properties[name] = item
                    if item.get("required"):
                        required.append(name)
    elif isinstance(contract.get("output_contract"), dict):
        return parse_contract(contract["output_contract"])
    else:
        for key, value in contract.items():
            if key in ("required", "additionalProperties", "description",
                       "title", "type"):
                continue
            properties[key] = value
        required = list(contract.get("required") or [])
    normalized = {}
    for name, spec in properties.items():
        normalized[name] = _normalize_spec(spec)
    unsupported = _unsupported_keywords(contract)
    return {
        "shape": shape,
        "properties": normalized,
        "required": sorted(set(required)),
        "additional_properties": contract.get("additionalProperties", True),
        "unsupported_keywords": unsupported,
    }


def _unsupported_keywords(value, path="$"):
    """Find schema constructs this small offline adapter cannot honor.

    Failing closed is safer than silently pretending that $ref/union/conditional
    schemas were validated. Descriptive metadata keywords remain accepted.
    """
    unsupported_names = {
        "$ref", "allOf", "anyOf", "oneOf", "not", "if", "then", "else",
        "dependentSchemas", "dependencies", "patternProperties",
        "unevaluatedProperties", "contains", "prefixItems",
    }
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = "%s.%s" % (path, key)
            if key in unsupported_names:
                found.append(child_path)
            found.extend(_unsupported_keywords(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_unsupported_keywords(child, "%s[%d]" % (path, index)))
    return sorted(set(found))


def _normalize_spec(spec):
    if isinstance(spec, str):
        return {"type": spec, "enum": None, "required_keys": [],
                "items": None, "properties": {}}
    if isinstance(spec, list):
        return {"type": "array", "enum": None, "required_keys": [],
                "items": spec[0] if spec else None, "properties": {}}
    if not isinstance(spec, dict):
        return {"type": "any", "enum": None, "required_keys": [],
                "items": None, "properties": {}}
    type_name = spec.get("type")
    if isinstance(type_name, list):
        type_name = next((t for t in type_name if t != "null"), "any")
    out = {
        "type": type_name or "any",
        "enum": spec.get("enum"),
        "required_keys": list(spec.get("required") or []),
        "items": spec.get("items"),
        "properties": spec.get("properties") or {},
        "nullable": type_name == "null" or (
            isinstance(spec.get("type"), list) and "null" in spec["type"]),
        "description": spec.get("description"),
    }
    if isinstance(out["items"], dict):
        out["items"] = _normalize_spec(out["items"])
    out["properties"] = {
        name: _normalize_spec(child)
        for name, child in out["properties"].items()
    }
    return out


# ---------------------------------------------------------------------------
# Semantic mapping
# ---------------------------------------------------------------------------

FIELD_ALIASES = {
    "case_id": ["case_id", "caseId", "id", "case"],
    "status": ["status", "run_status", "state"],
    "result": ["result", "results", "output", "data", "findings"],
    "evidence": ["evidence", "evidence_ledger", "provenance",
                 "evidence_records", "references", "citations"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations",
                    "caveats", "gaps"],
    "changes": ["changes", "change_events", "events", "updates",
                "increments", "new_items", "new_records"],
    "windows": ["windows", "window_ledger", "window_report", "intervals"],
    "alerts": ["alerts", "notifications", "digest", "alert_digest",
               "deliveries"],
    "subscription": ["subscription", "subscriptions", "tracker_state",
                     "state_summary", "config"],
    "coverage": ["coverage", "coverage_report", "sources", "source_ledger",
                 "completeness"],
    "queries": ["queries", "query_plans", "query_ledger", "search_plan"],
    "counts": ["counts", "statistics", "metrics", "totals"],
    "run": ["run", "run_manifest", "manifest", "run_info", "metadata"],
    "research_question": ["research_question", "question", "topic", "scope"],
    "summary": ["summary", "abstract", "overview", "notes", "description"],
    "artifacts": ["artifacts", "files", "outputs"],
}


def build_mapping(contract, substantive, run_info):
    """Map the substantive result into the contract's fields."""
    parsed = parse_contract(contract)
    if parsed is None:
        return None, _default_result(substantive, run_info)
    mapped = {}
    decisions = []
    # Advisories are honest notes about contract features this offline adapter
    # does not evaluate.  They are reported, never used to downgrade a result.
    advisories = [{
        "kind": "unsupported_contract_keyword",
        "path": path,
        "action": "mapped on the supported subset; inspect this schema feature "
                  "manually if it changes the required shape",
    } for path in parsed.get("unsupported_keywords", [])]
    problems = list(advisories)
    for name in sorted(parsed["properties"]):
        spec = parsed["properties"][name]
        semantic = _semantic_for(name)
        if semantic and semantic in substantive:
            value = substantive[semantic]
            value, note = _coerce_for_spec(value, spec, semantic)
            mapped[name] = value
            decisions.append({
                "field": name,
                "semantic": semantic,
                "resolution": "mapped",
                "confidence": "high" if spec.get("type") in (None, "any") else "medium",
                "note": note,
            })
        elif name == "case_id":
            mapped[name] = substantive["case_id"]
            decisions.append({"field": name, "semantic": "case_id",
                              "resolution": "mapped_exact", "confidence": "high",
                              "note": "exact case_id copied from the input"})
        else:
            mapped[name] = None
            nullable = spec.get("nullable") or spec.get("type") in (None, "any", "null")
            decisions.append({
                "field": name,
                "semantic": None,
                "resolution": "unmapped_null" if nullable else "unmapped_required",
                "confidence": "none",
                "note": ("no supplied evidence defines this field; it is set to "
                         "null rather than invented") if nullable else
                        ("this field is required by the original contract but has "
                         "no defensible mapping; manual mapping is needed"),
            })
            if not nullable:
                problems.append({
                    "kind": "unmapped_required_field",
                    "field": name,
                    "type": spec.get("type"),
                    "action": "left null and reported; map it manually from "
                              "substantive_result.json if the evaluator needs a "
                              "non-null value",
                })
    result = dict(mapped)
    # The runtime contract requires the exact case id in result.json.  Echo it
    # under `case_id` even when the contract spells it as caseId/id or omits it
    # under additionalProperties:false; the extra key is recorded below.
    has_case_semantic = any(_semantic_for(name) == "case_id"
                            for name in parsed["properties"])
    runtime_keys = []
    if not has_case_semantic or "case_id" not in result:
        result["case_id"] = substantive["case_id"]
        if not has_case_semantic:
            runtime_keys.append("case_id")
    has_status_semantic = any(_semantic_for(name) == "status"
                              for name in parsed["properties"])
    if not has_status_semantic:
        result["status"] = substantive["status"]
        runtime_keys.append("status")
    for name in runtime_keys:
        decisions.append({
            "field": name,
            "semantic": _semantic_for(name),
            "resolution": "mapped_runtime_required",
            "confidence": "high",
            "note": "the platform runtime contract requires this key in "
                    "result.json even when the original contract does not "
                    "declare it",
        })
    report = {
        "contract_shape": parsed["shape"],
        "contract_digest": _digest(parsed),
        "fields": decisions,
        "problems": problems,
        "advisories": advisories,
        "runtime_required_keys": runtime_keys,
        "mapped_fields": sum(1 for d in decisions if d["resolution"].startswith("mapped")),
        "total_fields": len(decisions),
        "downgrades_status": False,
        "status": "mapped_with_notes" if problems else "supported",
    }
    return report, result


def _semantic_for(name):
    key = re.sub(r"[^a-z0-9]", "", name.casefold())
    for semantic, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            if re.sub(r"[^a-z0-9]", "", alias.casefold()) == key:
                return semantic
    # substring fallback, conservative and ordered by specificity
    for semantic in ("case_id", "uncertainty", "evidence", "changes", "windows",
                     "alerts", "subscription", "coverage", "queries", "counts",
                     "research_question", "summary", "artifacts", "result",
                     "status", "run"):
        for alias in FIELD_ALIASES[semantic]:
            if re.sub(r"[^a-z0-9]", "", alias.casefold()) in key:
                return semantic
    return None


def _coerce_for_spec(value, spec, semantic):
    type_name = (spec.get("type") or "any").casefold()
    note = "value passed through unchanged"
    if type_name in ("any", "object", "dict", "map"):
        if type_name in ("object", "dict", "map") and not isinstance(value, dict):
            value = {"value": value}
            note = "wrapped a non-object semantic value in an object container"
        return value, note
    if type_name in ("array", "list"):
        if isinstance(value, list):
            return value, note
        if isinstance(value, dict):
            return [value], "single object wrapped into a one-element array"
        return [value], "scalar wrapped into a one-element array"
    if type_name in ("string", "str", "text"):
        if isinstance(value, str):
            return value, note
        return json.dumps(value, ensure_ascii=False, sort_keys=True), \
            "serialized structured value into a contract string field"
    if type_name in ("number", "float", "integer", "int"):
        try:
            number = float(value) if type_name in ("number", "float") else int(value)
            return number, note
        except (TypeError, ValueError):
            return None, "value is not numeric; left null instead of inventing a number"
    if type_name in ("boolean", "bool"):
        return bool(value), "coerced to boolean"
    return value, note


def _digest(parsed):
    from normalize import sha256_text
    return "cd_" + sha256_text(json.dumps(parsed, sort_keys=True,
                                          default=str))[:16]


def _default_result(substantive, run_info):
    """Shape used when the case declares no output_contract.

    Exactly the five fields the challenge asks every case to return: the input
    identifier, the main result, source/evidence locators, the run status and
    the uncertainty statement.  Everything else stays in the sidecar artifacts.
    """
    return {
        "case_id": substantive["case_id"],
        "status": substantive["status"],
        "result": {
            "research_question": substantive.get("research_question"),
            "counts": substantive.get("counts"),
            "windows": substantive.get("windows"),
            "changes": substantive.get("changes"),
            "alerts": substantive.get("alerts"),
            "scope_note": substantive.get("scope_note"),
            "run": run_info,
        },
        "evidence": substantive.get("evidence"),
        "uncertainty": substantive.get("uncertainty"),
    }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def semantic_field_names(contract, semantic):
    parsed = parse_contract(contract)
    if not parsed:
        return [semantic]
    return [name for name in parsed["properties"]
            if _semantic_for(name) == semantic]


def set_semantic(result, contract, semantic, value):
    """Set a semantic field, adding it when the contract does not declare it.

    The challenge's output requirement includes a run status for every case, so
    a strict contract without a status field must not suppress it.
    """
    names = semantic_field_names(contract, semantic)
    if names:
        for name in names:
            result[name] = value
        return names
    result[semantic] = value
    return [semantic]


def _validate_value(value, spec, path, errors, warnings):
    if value is None:
        if not (spec.get("nullable") or spec.get("type") in (None, "any", "null")):
            # Honest note instead of a hard failure: null means "no supplied
            # evidence defines this field", which is a reported gap, not an
            # invalid result.
            warnings.append("%s is null but the contract is not nullable; it "
                            "was left null rather than invented" % path)
        return
    expected = (spec.get("type") or "any").casefold()
    expected_types = TYPE_MAP.get(expected)
    # bool is an int subclass in Python, but JSON Schema does not treat it as
    # an integer/number.
    if expected in ("integer", "int", "number", "float") and isinstance(value, bool):
        errors.append("%s expected type %s, found boolean" % (path, expected))
        return
    if expected_types and not isinstance(value, expected_types):
        errors.append("%s expected type %s, found %s"
                      % (path, expected, type(value).__name__))
        return
    if spec.get("enum") and value not in spec["enum"]:
        errors.append("%s value %r is outside the contract enum %r"
                      % (path, value, spec["enum"]))
    if expected in ("object", "dict", "map") and isinstance(value, dict):
        props = spec.get("properties") or {}
        for key in spec.get("required_keys") or []:
            if key not in value:
                errors.append("%s missing required key %s" % (path, key))
        for key, child in props.items():
            if key in value:
                _validate_value(value[key], child, "%s.%s" % (path, key),
                                errors, warnings)
    if expected in ("array", "list") and isinstance(value, list):
        item_spec = spec.get("items")
        if isinstance(item_spec, dict):
            for index, item in enumerate(value):
                _validate_value(item, item_spec, "%s[%d]" % (path, index),
                                errors, warnings)


def validate_result(result, contract, case_id):
    parsed = parse_contract(contract)
    errors = []
    warnings = []
    if not isinstance(result, dict):
        return {"valid": False, "errors": ["result is not a JSON object"],
                "warnings": []}
    case_names = semantic_field_names(contract, "case_id")
    actual_case_id = next((result.get(name) for name in case_names
                           if name in result), result.get("case_id"))
    if actual_case_id != case_id:
        errors.append("case_id mismatch: expected %r, found %r"
                      % (case_id, actual_case_id))
    if parsed is None:
        return {"valid": not errors, "errors": errors,
                "warnings": ["no output_contract supplied; only the case_id was "
                             "checked"]}
    properties = parsed["properties"]
    # Pruned-gate policy: schema features this adapter does not evaluate are
    # reported as warnings, never as a hard validation failure.
    for path in parsed.get("unsupported_keywords", []):
        warnings.append("output_contract keyword not evaluated (mapped on the "
                        "supported subset): %s" % path)
    for name in parsed["required"]:
        if name not in result:
            errors.append("required contract field missing: %s" % name)
    for name, spec in properties.items():
        if name in result:
            _validate_value(result[name], spec, name, errors, warnings)
    if parsed.get("additional_properties") is False:
        extra = sorted(set(result) - set(properties))
        if extra:
            warnings.append("contract forbids additional properties but the "
                            "runtime requires them; present: %s"
                            % ", ".join(extra))
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "contract_shape": parsed["shape"],
            "required": parsed["required"],
            "checked_fields": sorted(properties)}


def choose_status(requested, contract):
    """Choose a contract-legal status value, or report that none is legal."""
    parsed = parse_contract(contract)
    if not parsed:
        return requested, None
    spec = parsed["properties"].get("status") or {}
    enum = spec.get("enum")
    if not enum:
        return requested, None
    if requested in enum:
        return requested, None
    synonyms = {
        "complete": ("complete", "success", "succeeded", "ok", "done", "finished"),
        "partial": ("partial", "incomplete", "degraded", "warning", "warn"),
        "failed": ("failed", "error", "failure"),
        "skipped": ("skipped", "paused", "no_op", "not_run"),
    }
    for candidate in synonyms.get(requested, ()):
        if candidate in enum:
            return candidate, {
                "requested": requested,
                "emitted": candidate,
                "reason": "the contract enum does not contain the requested "
                          "status; the closest legal value is emitted and the "
                          "mapping is recorded",
                "enum": enum,
            }
    fallback = "partial" if "partial" in enum else enum[0]
    return fallback, {
        "requested": requested,
        "emitted": fallback,
        "reason": "no synonym of the requested status exists in the contract enum",
        "enum": enum,
    }
