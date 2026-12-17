#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contract.py -- locate the case's own output contract and fill exactly its fields.

The case file is authoritative: whatever it declares under ``output_contract`` /
``output_schema`` / ``result_contract`` … is reproduced in ``result.json`` with
the type the contract asks for.  A declared field that no computed evidence can
populate is left ``null`` and named in ``contract_mapping.unmapped_required``,
which forces ``status.state = "partial"`` -- never a silent zero and never an
invented value.

The five interpretation sections, the plan/risk/confirmation blocks and the
cannot-determine list are always written as well, because the task declares them
as deliverables regardless of the contract's naming.
"""

from __future__ import annotations

import json
import re

CONTRACT_KEYS = ["output_contract", "output_schema", "result_contract", "result_schema",
                 "contract", "expected_output", "output_format", "output_contract_fields",
                 "required_outputs", "result_fields"]

# canonical block -> accepted spellings (normalised: lowercase, no space/_/-)
ALIASES = {
    "trend": ["trend", "trends", "trendanalysis", "trendsanalysis", "resulttrend",
              "curveanalysis", "走势", "趋势", "趋势分析", "结果趋势"],
    "anomalies": ["anomal", "anomalies", "anomaly", "anomalydetection", "outlier",
                  "outliers", "异常", "异常点", "异常分析", "离群点"],
    "causes": ["cause", "causes", "possiblecause", "possiblecauses", "causehypotheses",
               "hypotheses", "explanation", "可能原因", "原因", "原因分析", "归因"],
    "recheck": ["recheck", "rechecksteps", "verification", "verifysteps", "reviewsteps",
                "checklist", "复核", "复核步骤", "复查", "核查"],
    "next_experiments": ["nextexperiment", "nextexperiments", "followup", "followupexperiments",
                         "nextsteps", "suggestions", "recommendation", "后续实验",
                         "后续实验建议", "后续", "下一步"],
    "summary": ["summary", "quantitativesummary", "quantitative", "descriptives",
                "descriptivestatistics", "statistics", "quantitative_summary",
                "概述", "定量汇总", "定量总结", "数值摘要"],
    "plan": ["plan", "experimentalplan", "experimentplan", "protocol", "design", "method",
             "experimentalscheme", "实验方案", "方案", "实验设计"],
    "evidence_and_risks": ["evidenceandrisk", "evidenceandrisks", "basisandrisks", "risks",
                           "risk", "evidence", "basis", "依据与风险", "依据", "风险",
                           "证据与风险"],
    "confirmations": ["confirmation", "confirmations", "confirmitems", "confirmationitems",
                      "manualconfirmation", "确认项", "待确认", "确认事项"],
    "cannot_determine": ["cannotdetermine", "cannotdetermineitems", "undetermined",
                         "unknowns", "uncertainty", "uncertainties", "limitations",
                         "无法判断", "无法确定", "不确定", "未能判断"],
    "sources": ["sources", "source", "provenance", "referencedpointers", "来源", "数据来源"],
    "evidence_pointers": ["evidencepointers", "evidence", "pointer", "pointers",
                          "证据", "证据定位", "来源定位"],
    "status": ["status", "runstatus", "resultstatus", "状态", "运行状态"],
    "case_id": ["caseid", "case", "id", "任务标识", "案例标识"],
    "input_identity": ["inputidentity", "input", "dataset", "datasource", "输入标识", "输入"],
    "uncertainty_and_limits": ["uncertaintyandlimits", "uncertainty", "limits", "局限", "限制"],
    "change_records": ["changerecord", "changerecords", "revisionlog", "changelog",
                       "变更记录", "修改记录"],
}

CHINESE_HINTS = {
    "趋势": "trend", "走势": "trend",
    "异常": "anomalies", "离群": "anomalies",
    "原因": "causes", "归因": "causes",
    "复核": "recheck", "复查": "recheck", "核查": "recheck",
    "后续": "next_experiments", "下一步": "next_experiments",
    "方案": "plan", "设计": "plan",
    "确认": "confirmations",
    "无法": "cannot_determine", "不确定": "cannot_determine", "局限": "cannot_determine",
    "风险": "evidence_and_risks", "依据": "evidence_and_risks",
    "来源": "sources", "证据": "evidence_pointers",
    "状态": "status", "输入": "input_identity",
    "汇总": "summary", "摘要": "summary", "统计": "summary",
    "变更": "change_records",
}


def _norm(name):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(name).lower())


def canonical(name):
    """Map a contract field name onto a canonical block, or None."""
    n = _norm(name)
    if not n:
        return None
    for canonical_name, aliases in ALIASES.items():
        if n in aliases:
            return canonical_name
    # substring match, longest alias first (catches 'trend_analysis_summary' style names)
    best, best_len = None, 0
    for canonical_name, aliases in ALIASES.items():
        for alias in aliases:
            if alias and alias in n and len(alias) > best_len:
                best, best_len = canonical_name, len(alias)
    if best:
        return best
    for hint, canonical_name in CHINESE_HINTS.items():
        if hint in str(name):
            return canonical_name
    return None


def find_contract(case, path=""):
    """Depth-first search for a contract-looking key. Returns (obj, json_path)."""
    if isinstance(case, dict):
        for key in case:
            if _norm(key) in [_norm(k) for k in CONTRACT_KEYS]:
                return case[key], (path + "/" + key)
        for key in case:
            found = find_contract(case[key], path + "/" + str(key))
            if found[0] is not None:
                return found
    elif isinstance(case, list):
        for i, item in enumerate(case):
            found = find_contract(item, path + "/%d" % i)
            if found[0] is not None:
                return found
    return None, None


def normalize_contract(contract):
    """Return ([{field,type,required}], shape_name). Accepts schema, list, or text."""
    if contract is None:
        return [], "none"
    if isinstance(contract, dict):
        props = contract.get("properties") or contract.get("fields") or contract.get("items")
        if isinstance(props, dict):
            req = set(contract.get("required") or [])
            out = []
            for name, spec in props.items():
                t = (spec or {}).get("type") if isinstance(spec, dict) else None
                out.append({"field": name, "type": t or "object", "required": name in req or not req})
            return out, "json_schema_like"
        if isinstance(props, list):
            return normalize_contract(props)
        out = []
        for name, spec in contract.items():
            t = (spec or {}).get("type") if isinstance(spec, dict) else None
            out.append({"field": name, "type": t or "object", "required": True})
        return out, "mapping"
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append({"field": item, "type": "object", "required": True})
            elif isinstance(item, dict):
                name = (item.get("field") or item.get("name") or item.get("key")
                        or item.get("id") or item.get("title") or item.get("path"))
                if not name:
                    continue
                out.append({"field": name, "type": item.get("type") or "object",
                            "required": bool(item.get("required", True)),
                            "description": item.get("description") or item.get("requirement")})
        return out, "rubric_list"
    if isinstance(contract, str):
        names = [n.strip(" -*`") for n in re.split(r"[,\n;]+", contract) if n.strip(" -*`")]
        return [{"field": n, "type": "object", "required": True} for n in names], "text_list"
    return [], "unknown"


def _coerce(value, declared_type):
    t = (declared_type or "").lower()
    if value is None:
        return None
    if t in ("string", "str", "text"):
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) \
            else str(value)
    if t in ("number", "float"):
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return None
        return None
    if t in ("integer", "int"):
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value == int(value):
            return int(value)
        return None
    if t in ("boolean", "bool"):
        if isinstance(value, bool):
            return value
        return None
    if t in ("array", "list"):
        if isinstance(value, list):
            return value
        if value is None:
            return None
        return [value] if not isinstance(value, dict) else [value]
    if t in ("object", "dict"):
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            return {"items": value}
        return {"value": value}
    return value


def blocks_for(result_blocks):
    """canonical block -> value written into the contract fields."""
    five = result_blocks.get("five") or {}
    return {
        "trend": five.get("trend"),
        "anomalies": five.get("anomalies"),
        "causes": five.get("causes"),
        "recheck": five.get("recheck"),
        "next_experiments": five.get("next_experiments"),
        "summary": five.get("summary"),
        "plan": result_blocks.get("experimental_plan"),
        "evidence_and_risks": result_blocks.get("evidence_and_risks"),
        "confirmations": result_blocks.get("confirmations"),
        "cannot_determine": result_blocks.get("cannot_determine"),
        "sources": result_blocks.get("sources"),
        "evidence_pointers": result_blocks.get("evidence_index"),
        "status": result_blocks.get("status"),
        "case_id": result_blocks.get("case_id"),
        "input_identity": result_blocks.get("input_identity"),
        "uncertainty_and_limits": result_blocks.get("uncertainty"),
        "change_records": result_blocks.get("change_records"),
    }


def apply_contract(result_blocks, contract, force_partial=False):
    """Return (contract_values, mapping_report)."""
    fields, shape = normalize_contract(contract)
    available = blocks_for(result_blocks)
    values, unmapped, mapped = {}, [], []
    for f in fields:
        block = canonical(f["field"])
        if block is None:
            block = f["field"] if f["field"] in available else None
        if block is None or (block in available and available[block] is None
                             and f["required"]):
            if f["required"]:
                unmapped.append(f["field"])
                values[f["field"]] = None
            else:
                values[f["field"]] = None
            continue
        value = available.get(block)
        coerced = _coerce(value, f["type"])
        if value is not None and coerced is None and f["type"] not in (None, "object", "array"):
            if f["required"]:
                unmapped.append(f["field"])
        if coerced is None and f["required"] and value is not None and f["type"] in ("object", "array"):
            coerced = value
        values[f["field"]] = coerced
        mapped.append({"field": f["field"], "canonical_block": block, "type": f["type"]})
    report = {
        "contract_path": None,
        "contract_shape": shape,
        "declared_fields": [f["field"] for f in fields],
        "mapped_fields": mapped,
        "unmapped_required": unmapped,
        "policy": "a declared field with no computed evidence is written as null and named here; "
                  "the run is then reported partial, never zeroed and never invented",
        "force_partial": force_partial,
    }
    return values, report


def build_status(result_blocks, contract_report, extra_reasons=None):
    """Section-wise status plus one overall state. Never raises, never fails closed."""
    five = result_blocks.get("five") or {}
    sections = {}
    reasons = list(extra_reasons or [])
    for name in ("summary", "trend", "anomalies", "causes", "recheck", "next_experiments"):
        block = five.get(name) or {}
        state = block.get("state", "absent")
        sections[name] = {"state": state, "reasons": block.get("reasons", [])}
        if state in ("empty", "absent"):
            reasons.append("section %s has no content: %s" % (name, "; ".join(block.get("reasons", []))))
    if not result_blocks.get("cannot_determine"):
        reasons.append("statement missing from cannot_determine block: no unknown was recorded, "
                       "which is treated as an unverified claim rather than a clean result")
        sections["cannot_determine"] = {"state": "empty", "reasons": ["no unknown recorded"]}
    else:
        sections["cannot_determine"] = {"state": "present", "reasons": []}
    if contract_report.get("unmapped_required"):
        reasons.append("contract fields with no computed evidence: %s"
                       % ", ".join(contract_report["unmapped_required"]))
    hard = [s for s in sections.values() if s["state"] == "absent"]
    no_data = not result_blocks.get("input_identity", {}).get("tables", [])
    if no_data:
        reasons.append("no readable data file was found in the case input")
        state = "partial"
    elif hard or contract_report.get("unmapped_required"):
        state = "partial"
    elif any(s["state"] == "thin" for s in sections.values()):
        state = "partial"
    else:
        state = "complete"
    return {"state": state, "sections": sections, "reasons": reasons,
            "subscores": result_blocks.get("subscores", {}),
            "definition": "complete = every declared section filled from measured evidence; "
                          "partial = at least one section thin/absent, listed in reasons; "
                          "cannot_determine items are listed per question inside the "
                          "cannot_determine block rather than collapsing the whole result"}
