#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adaptive mapping of the case's own ``output_contract`` onto our result.

The hidden cases each declare their own contract shape.  This module finds that
contract anywhere in ``case.json``, normalises five different declaration
shapes into ``(name, type, required)`` triples, and fills every field from the
substantive assessment by

1. exact name, 2. normalised name, 3. a bilingual synonym table,
4. token-overlap with the canonical result keys.

A required field that no evidence can populate stays ``null`` and forces an
honest ``partial`` status; nothing is invented to satisfy a schema.
"""

from __future__ import annotations

import json
import re

CONTRACT_KEYS = ("output_contract", "output_schema", "result_contract",
                 "result_schema", "contract", "output_format",
                 "expected_output", "expected_outputs", "outputs",
                 "deliverable_contract", "deliverables", "required_output")

TYPE_NAMES = ("string", "str", "text", "number", "float", "integer", "int",
              "boolean", "bool", "array", "list", "object", "dict", "null",
              "any", "enum")


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def find_contract(case):
    """Return (contract, path) for the most contract-like object in the case."""
    found = []

    def walk(node, path, depth=0):
        if depth > 14:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                low = str(key).lower()
                if low in CONTRACT_KEYS and isinstance(value, (dict, list)):
                    found.append((path + "/" + str(key), value))
                walk(value, path + "/" + str(key), depth + 1)
        elif isinstance(node, list):
            for i, value in enumerate(node[:30]):
                walk(value, path + "/%d" % i, depth + 1)

    walk(case, "$")
    if not found:
        return None, None
    # prefer the largest declaration that actually names fields
    scored = []
    for path, obj in found:
        fields = normalize_contract(obj)["fields"]
        score = len(fields) * 10 - len(path)
        if path.count("/") <= 3:
            score += 5
        scored.append((score, path, obj))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored[0][2], scored[0][1]


# ---------------------------------------------------------------------------
# Normalisation of declaration shapes
# ---------------------------------------------------------------------------

def _is_type_word(text):
    return isinstance(text, str) and text.strip().lower() in TYPE_NAMES


def _field_from_pair(name, value):
    spec = {"name": str(name), "type": None, "required": True,
            "description": None, "enum": None}
    if isinstance(value, str):
        if _is_type_word(value):
            spec["type"] = value.strip().lower()
        else:
            spec["description"] = value.strip()
    elif isinstance(value, dict):
        spec["type"] = (value.get("type") or value.get("datatype") or
                        value.get("value_type") or value.get("format"))
        if isinstance(spec["type"], str):
            spec["type"] = spec["type"].strip().lower()
        if "required" in value:
            spec["required"] = bool(value["required"])
        if "optional" in value:
            spec["required"] = not bool(value["optional"])
        spec["description"] = value.get("description") or value.get(
            "desc") or value.get("notes") or value.get("doc")
        spec["enum"] = value.get("enum") or value.get("allowed_values")
        if value.get("items") is not None:
            spec["items"] = value.get("items")
        if value.get("items") and not spec["type"]:
            spec["type"] = "array"
    elif isinstance(value, list):
        spec["type"] = "array"
        spec["description"] = "list"
    if isinstance(spec["type"], str):
        raw_type = spec["type"].strip().lower()
        aliases = {"str": "string", "text": "string", "string": "string",
                   "int": "integer", "integer": "integer",
                   "float": "number", "double": "number", "number": "number",
                   "bool": "boolean", "boolean": "boolean",
                   "list": "array", "array": "array", "tuple": "array",
                   "dict": "object", "object": "object", "map": "object"}
        if raw_type in aliases:
            spec["type"] = aliases[raw_type]
        elif any(word in raw_type for word in ("list", "array", "tuple")):
            spec["type"] = "array"
        elif any(word in raw_type for word in ("dict", "object", "map")):
            spec["type"] = "object"
        elif "int" in raw_type:
            spec["type"] = "integer"
        elif any(word in raw_type for word in ("float", "double", "number")):
            spec["type"] = "number"
        elif any(word in raw_type for word in ("bool",)):
            spec["type"] = "boolean"
        elif any(word in raw_type for word in ("str", "text")):
            spec["type"] = "string"
        else:
            spec["type"] = None
    if spec.get("items") is not None:
        item = spec["items"]
        if isinstance(item, dict):
            spec["item_type"] = item.get("type")
        elif isinstance(item, str):
            spec["item_type"] = item
    if spec["type"] and spec["type"] in ("str", "text"):
        spec["type"] = "string"
    if spec["type"] in ("int",):
        spec["type"] = "integer"
    if spec["type"] in ("float", "double"):
        spec["type"] = "number"
    if spec["type"] in ("bool",):
        spec["type"] = "boolean"
    if spec["type"] in ("list",):
        spec["type"] = "array"
    if spec["type"] in ("dict",):
        spec["type"] = "object"
    return spec


def _field_from_any(item):
    if isinstance(item, str):
        return {"name": item, "type": None, "required": True,
                "description": None, "enum": None}
    if not isinstance(item, dict):
        return None
    name = (item.get("name") or item.get("key") or item.get("field") or
            item.get("id") or item.get("title") or item.get("property"))
    if not name:
        return None
    spec = _field_from_pair(name, item)
    return spec


def normalize_contract(contract):
    """Return {'fields': [...], 'shape': str, 'raw': contract}."""
    fields = []
    shape = "unknown"
    if isinstance(contract, list):
        shape = "list_of_specs"
        for item in contract:
            spec = _field_from_any(item)
            if spec:
                fields.append(spec)
    elif isinstance(contract, dict):
        keys_lower = {str(k).lower(): k for k in contract}
        if "properties" in keys_lower and isinstance(
                contract[keys_lower["properties"]], dict):
            shape = "json_schema_properties"
            required = contract.get("required") or []
            required = set(required) if isinstance(required, list) else set()
            for name, value in contract[keys_lower["properties"]].items():
                spec = _field_from_pair(name, value)
                if required:
                    spec["required"] = name in required
                fields.append(spec)
        elif "fields" in keys_lower and isinstance(
                contract[keys_lower["fields"]], list):
            shape = "fields_list"
            for item in contract[keys_lower["fields"]]:
                spec = _field_from_any(item)
                if spec:
                    fields.append(spec)
        elif "fields" in keys_lower and isinstance(
                contract[keys_lower["fields"]], dict):
            shape = "fields_map"
            required = contract.get("required") or []
            required = set(required) if isinstance(required, list) else set()
            for name, value in contract[keys_lower["fields"]].items():
                spec = _field_from_pair(name, value)
                if required:
                    spec["required"] = name in required
                fields.append(spec)
        elif isinstance(contract.get("required"), list) and all(
                isinstance(x, str) for x in contract["required"]):
            shape = "required_list"
            optional = contract.get("optional") or []
            types = {}
            for key in ("types", "field_types", "type_map"):
                if isinstance(contract.get(key), dict):
                    types = contract[key]
                    break
            optional = set(optional) if isinstance(optional, list) else set()
            for name in contract["required"]:
                spec = _field_from_pair(name, types.get(name))
                spec["required"] = True
                fields.append(spec)
            for name, value in types.items():
                if name in contract["required"]:
                    continue
                spec = _field_from_pair(name, value)
                spec["required"] = name not in optional
                fields.append(spec)
        elif "schema" in keys_lower and isinstance(
                contract[keys_lower["schema"]], dict):
            inner = normalize_contract(contract[keys_lower["schema"]])
            if inner["fields"]:
                return {"fields": inner["fields"], "shape": "schema_" + inner["shape"],
                        "raw": contract}
            shape = "schema_object"
        elif all(isinstance(v, (str, dict, list)) for v in contract.values()) \
                and contract and not ({"type", "fields", "properties",
                                       "required"} & set(keys_lower)):
            shape = "name_type_map"
            for name, value in contract.items():
                if str(name).lower() in ("required", "optional", "notes",
                                         "description", "version"):
                    continue
                fields.append(_field_from_pair(name, value))
        else:
            shape = "object_with_meta"
            for name, value in contract.items():
                if str(name).lower() in ("required", "optional", "notes",
                                         "description", "version", "type",
                                         "fields", "properties", "schema"):
                    continue
                fields.append(_field_from_pair(name, value))
    elif isinstance(contract, str):
        shape = "free_text"
        for name in re.findall(r"[\"`']?([A-Za-z_][A-Za-z0-9_]{1,40})[\"`']?\s*[:：]",
                               contract):
            fields.append({"name": name, "type": None, "required": True,
                           "description": None, "enum": None})
    seen = set()
    unique = []
    for spec in fields:
        if spec["name"] in seen:
            continue
        seen.add(spec["name"])
        unique.append(spec)
    return {"fields": unique, "shape": shape, "raw": contract}


# ---------------------------------------------------------------------------
# Canonical surface and synonyms
# ---------------------------------------------------------------------------

CANONICAL = [
    "case_id", "status", "summary", "research_question", "prior_art",
    "comparison_matrix", "novelty", "feasibility", "evidence_matrix",
    "conflicts", "research_gaps", "uncertainty", "sources", "method",
    "reproducibility", "exceptions", "interpretation", "confidence",
    "recommendation", "declared_records", "completeness", "epistemic_status",
    "change_records",
]

SYNONYMS = {
    # identity / status
    "caseid": "case_id", "id": "case_id", "casename": "case_id",
    "status": "status", "runstatus": "status", "state": "status",
    "executionstatus": "status", "resultstatus": "status",
    # summary / interpretation
    "summary": "summary", "overview": "summary", "abstract": "summary",
    "conclusion": "summary", "conclusions": "summary", "overall": "summary",
    "verdict": "summary", "assessment": "summary", "mainresult": "summary",
    "answer": "summary", "executivesummary": "summary", "result": "summary",
    "findings": "summary", "keyfindings": "summary",
    "interpretation": "interpretation", "discussion": "interpretation",
    "narrative": "interpretation", "report": "interpretation",
    "recommendation": "recommendation", "recommendations": "recommendation",
    "nextsteps": "recommendation", "decision": "recommendation",
    "advice": "recommendation", "action": "recommendation",
    # question
    "researchquestion": "research_question", "question": "research_question",
    "questiondefinition": "research_question", "problemstatement": "research_question",
    "problem": "research_question", "hypothesis": "research_question",
    "researchidea": "research_question", "idea": "research_question",
    "decomposition": "research_question", "testablequestion": "research_question",
    "objective": "research_question", "aim": "research_question",
    "scope": "research_question", "operationalisation": "research_question",
    "operationalization": "research_question", "variables": "research_question",
    "falsification": "research_question", "falsifiability": "research_question",
    # prior art
    "priorart": "prior_art", "priorwork": "prior_art",
    "existingwork": "prior_art", "relatedwork": "prior_art",
    "literaturereview": "prior_art", "literature": "prior_art",
    "comparison": "comparison_matrix", "comparisonmatrix": "comparison_matrix",
    "evidencematrix": "evidence_matrix", "evidencetable": "evidence_matrix",
    "evidence": "evidence_matrix", "sources": "sources",
    "sourcelist": "sources", "references": "sources", "bibliography": "sources",
    "citations": "sources", "documents": "sources",
    # novelty
    "novelty": "novelty", "noveltyassessment": "novelty",
    "innovation": "novelty", "innovationassessment": "novelty",
    "contribution": "novelty", "contributions": "novelty",
    "noveltyjudgement": "novelty", "noveltyjudgment": "novelty",
    "originality": "novelty", "increment": "novelty",
    "incrementalvssubstantive": "novelty", "claimassessment": "novelty",
    # feasibility
    "feasibility": "feasibility", "feasibilityassessment": "feasibility",
    "feasibilityjudgement": "feasibility", "risks": "feasibility",
    "riskassessment": "feasibility", "constraints": "feasibility",
    "preconditions": "feasibility", "resources": "feasibility",
    "conditions": "feasibility", "viability": "feasibility",
    # evidence / gaps / conflicts
    "gaps": "research_gaps", "researchgaps": "research_gaps",
    "gapanalysis": "research_gaps", "openquestions": "research_gaps",
    "conflicts": "conflicts", "conflictingevidence": "conflicts",
    "counterevidence": "conflicts", "disagreements": "conflicts",
    "contradictions": "conflicts",
    # uncertainty
    "uncertainty": "uncertainty", "uncertainties": "uncertainty",
    "limitations": "uncertainty", "caveats": "uncertainty",
    "unknowns": "uncertainty", "confidence": "confidence",
    "confidencelevel": "confidence",
    # method / reproducibility
    "method": "method", "methods": "method", "methodology": "method",
    "searchplan": "method", "searchprotocol": "method",
    "retrievalprotocol": "method", "inclusioncriteria": "method",
    "screeningcriteria": "method", "procedure": "method",
    "reproducibility": "reproducibility", "provenance": "reproducibility",
    "runmetadata": "reproducibility", "environment": "reproducibility",
    "exceptions": "exceptions", "warnings": "exceptions",
    "anomalies": "exceptions", "errors": "exceptions",
    # case-declared records, self-report and change records
    "declaredrecords": "declared_records", "records": "declared_records",
    "evidencerecords": "declared_records",
    "completeness": "completeness", "contentcoverage": "completeness",
    "epistemicstatus": "epistemic_status", "factinferenceuncertainty":
        "epistemic_status",
    "changerecords": "change_records", "changelog": "change_records",
    "changes": "change_records", "modificationlog": "change_records",
    # review blocks added by the content iteration
    "noveltythreats": "novelty_threats", "threatranking": "novelty_threats",
    "priorartthreats": "novelty_threats",
    "searchtrace": "search_trace", "retrievaltrace": "search_trace",
    "queryprovenance": "search_trace",
    "decisionthresholds": "decision_thresholds", "thresholds":
        "decision_thresholds", "criteria": "decision_thresholds",
    "counterfactuals": "counterfactuals", "counterfactual": "counterfactuals",
    "negativeresults": "counterfactuals",
    "coverageaccounting": "coverage_accounting", "recall": "coverage_accounting",
    "coverage": "coverage_accounting",
    "proposalevaluation": "proposal_evaluation", "evaluation":
        "proposal_evaluation", "scoringevidence": "proposal_evaluation",
    # Chinese field names
    "研究问题": "research_question", "问题定义": "research_question",
    "可检验问题": "research_question", "研究设想": "research_question",
    "研究现状": "prior_art", "已有工作": "prior_art", "文献综述": "prior_art",
    "相关工作": "prior_art", "比较矩阵": "comparison_matrix",
    "证据矩阵": "evidence_matrix", "证据": "evidence_matrix",
    "来源": "sources", "文献": "sources",
    "创新性": "novelty", "创新点": "novelty", "新颖性": "novelty",
    "贡献": "novelty", "增量": "novelty",
    "可行性": "feasibility", "风险": "feasibility", "前提": "feasibility",
    "研究空白": "research_gaps", "空白": "research_gaps",
    "冲突证据": "conflicts", "矛盾": "conflicts",
    "不确定性": "uncertainty", "局限": "uncertainty", "置信度": "confidence",
    "结论": "summary", "摘要": "summary", "总体判断": "summary",
    "建议": "recommendation", "方法": "method", "检索方案": "method",
    "可复现性": "reproducibility", "状态": "status", "异常": "exceptions",
    "证据记录": "declared_records", "完整性": "completeness",
    "认识状态": "epistemic_status", "变更记录": "change_records",
    "修改记录": "change_records",
    "创新威胁": "novelty_threats", "检索轨迹": "search_trace",
    "决策阈值": "decision_thresholds", "反事实": "counterfactuals",
    "覆盖核算": "coverage_accounting", "方案评估": "proposal_evaluation",
}


def _norm(name):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(name).lower())


def _tokens(name):
    parts = re.findall(r"[A-Z]?[a-z]+|[0-9]+|[\u4e00-\u9fff]{1,4}",
                       str(name))
    return [p.lower() for p in parts if p]


def canonical_for(name):
    norm = _norm(name)
    if norm in SYNONYMS:
        return SYNONYMS[norm], "synonym"
    for key, value in SYNONYMS.items():
        if key and (key in norm or norm in key) and len(norm) >= 4:
            return value, "synonym_substring"
    if norm in {_norm(c) for c in CANONICAL}:
        return next(c for c in CANONICAL if _norm(c) == norm), "canonical"
    return None, None


# ---------------------------------------------------------------------------
# Type coercion
# ---------------------------------------------------------------------------

def coerce(value, declared_type):
    if value is None:
        return None
    dtype = (declared_type or "").lower()
    if not dtype or dtype in ("any", "null"):
        return value
    try:
        if dtype == "string":
            if isinstance(value, str):
                return value
            if isinstance(value, (dict, list)):
                return json.dumps(value, ensure_ascii=False, indent=2,
                                  sort_keys=False)
            return str(value)
        if dtype == "number":
            if isinstance(value, bool):
                return float(value)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                return float(value.strip())
            return None
        if dtype == "integer":
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, int):
                return value
            if isinstance(value, float):
                return int(round(value))
            if isinstance(value, str):
                return int(round(float(value.strip())))
            return None
        if dtype == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                low = value.strip().lower()
                if low in ("true", "yes", "1"):
                    return True
                if low in ("false", "no", "0"):
                    return False
            return None
        if dtype == "array":
            if isinstance(value, list):
                return value
            if isinstance(value, tuple):
                return list(value)
            if isinstance(value, str):
                return [value]
            if isinstance(value, dict):
                return [value]
            return None
        if dtype == "object":
            if isinstance(value, dict):
                return value
            if isinstance(value, list):
                return {"items": value}
            if isinstance(value, str):
                return {"text": value}
            return None
        if dtype == "enum":
            return value
    except (TypeError, ValueError):
        return None
    return value


# ---------------------------------------------------------------------------
# Mapping
# ---------------------------------------------------------------------------

def _leaf_paths(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = prefix + "." + key if prefix else key
            out[path.lower()] = value
            out.update(_leaf_paths(value, path))
    return out


def _overlap(name, candidate):
    a = set(_tokens(name))
    b = set(_tokens(candidate))
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a))


def resolve_field(spec, result):
    name = spec["name"]
    if name in result:
        return result[name], name, "exact"
    norm = _norm(name)
    for key, value in result.items():
        if _norm(key) == norm:
            return value, key, "normalised"
    target, how = canonical_for(name)
    if target and target in result:
        return result[target], target, how
    leaves = _leaf_paths(result)
    if norm in leaves:
        return leaves[norm], norm, "nested_exact"
    best = None
    for key, value in result.items():
        score = _overlap(name, key)
        if score >= 0.5 and (best is None or score > best[1]):
            best = (key, score, value)
    if best and (target is None or _norm(best[0]) != _norm(target)):
        return best[2], best[0], "token_overlap"
    if best:
        return best[2], best[0], "token_overlap"
    return None, None, "unmapped"


def apply_contract(contract_info, result):
    """Return (filled_fields, mapping_rows, unmapped_required)."""
    fields = contract_info.get("fields", []) if contract_info else []
    filled = {}
    rows = []
    unmapped_required = []
    for spec in fields:
        value, source, how = resolve_field(spec, result)
        norm_name = _norm(spec["name"])
        if isinstance(value, dict) and norm_name in (
                "status", "state", "runstatus", "executionstatus",
                "resultstatus") and (spec.get("type") or "string") in (
                "string", "text", "str"):
            value = value.get("state")
            how = (how or "mapped") + "_state_field"
        if (spec.get("type") == "array" and isinstance(value, list) and
                (spec.get("item_type") or "").lower() in ("string", "str",
                                                          "text")):
            value = [_compact_item(item) for item in value]
        coerced = coerce(value, spec.get("type"))
        if coerced is None and value is not None:
            how = how + "_type_mismatch"
        filled[spec["name"]] = coerced
        rows.append({
            "field": spec["name"],
            "declared_type": spec.get("type"),
            "required": spec.get("required", True),
            "mapped_from": source,
            "method": how,
            "filled": coerced is not None,
        })
        if coerced is None and spec.get("required", True):
            unmapped_required.append(spec["name"])
    return filled, rows, unmapped_required


def _compact_item(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("title", "source_title", "text", "value", "statement",
                    "summary", "quote", "claim"):
            if isinstance(item.get(key), str) and item[key].strip():
                return item[key]
        return json.dumps(item, ensure_ascii=False, sort_keys=True)
    if isinstance(item, list):
        return " | ".join(str(x) for x in item)
    return str(item)


DEFAULT_FIELDS = [
    {"name": "case_id", "type": "string", "required": True},
    {"name": "status", "type": "object", "required": True},
    {"name": "summary", "type": "object", "required": True},
    {"name": "research_question", "type": "object", "required": True},
    {"name": "prior_art", "type": "object", "required": True},
    {"name": "comparison_matrix", "type": "array", "required": True},
    {"name": "novelty", "type": "object", "required": True},
    {"name": "feasibility", "type": "object", "required": True},
    {"name": "evidence_matrix", "type": "array", "required": True},
    {"name": "conflicts", "type": "array", "required": True},
    {"name": "research_gaps", "type": "array", "required": True},
    {"name": "uncertainty", "type": "object", "required": True},
    {"name": "sources", "type": "array", "required": True},
    {"name": "method", "type": "object", "required": True},
    {"name": "reproducibility", "type": "object", "required": True},
    {"name": "exceptions", "type": "array", "required": True},
    {"name": "interpretation", "type": "string", "required": True},
    {"name": "confidence", "type": "string", "required": True},
    {"name": "recommendation", "type": "object", "required": True},
]
