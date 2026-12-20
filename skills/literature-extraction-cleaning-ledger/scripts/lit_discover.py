#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Input discovery with recorded JSON pointers.

The case palette differs between challenges, so every input block is located by
a synonym search and the exact JSON pointer where it was found is reported.  A
missing block is reported, never invented (rule R01/R05).
"""

from __future__ import annotations

import json
import os
import re

import lit_codec

DICTIONARY_KEYS = ["data_dictionary", "field_dictionary", "field_dict",
                   "dictionary", "fields", "schema", "columns", "variables",
                   "字段字典", "字段定义"]
UNIT_RULE_KEYS = ["unit_rules", "numeric_region_rules", "number_rules",
                  "unit_conversions", "conversion_rules", "unit_table",
                  "units", "metric_units", "单位规则", "数字区域规则"]
QC_KEYS = ["qc_rules", "quality_rules", "physical_limits", "bounds",
           "metric_rules", "qc", "limits", "允许范围"]
WORKORDER_KEYS = ["cleaning_workorder", "workorder", "cleaning_steps",
                  "work_order", "instructions", "steps", "tasks", "要求",
                  "清洗要求"]
TABLE_KEYS = ["tables", "records", "rows", "observations", "data", "table",
              "dataset", "extractions", "抽取记录", "数据行"]
FILE_KEYS = ["files", "materials", "sources", "data_files", "paths", "附件",
             "文件"]
CONTRACT_KEYS = ["output_contract", "output_spec", "result_contract",
                 "expected_output", "output_schema", "contract", "输出契约"]
ROW_IDENTITY_KEYS = ["row_identity", "row_id_field", "identity", "primary_key",
                     "id_field", "行身份"]
CONTEXT_KEYS = ["context_fields", "context", "condition_fields", "group_fields",
                "上下文字段", "条件字段"]
SUBSTANCE_KEYS = ["substance_fields", "analyte_fields", "analyte", "substance",
                  "物质字段"]
SOURCES_KEYS = ["source_locators", "locators", "provenance_fields", "citation_fields",
                "来源字段"]
CASE_KEYS = ["case_id", "caseId", "id"]


def _find(obj, keys):
    """Return ``(value, pointer)`` for the first matching key, depth-first."""
    if not isinstance(obj, dict):
        return None, None
    for key in keys:
        if key in obj and obj[key] not in (None, "", [], {}):
            return obj[key], f"/{key}"
    for key, val in obj.items():
        if isinstance(val, dict):
            found, ptr = _find(val, keys)
            if found is not None:
                return found, f"/{key}{ptr}"
        elif isinstance(val, list) and val and isinstance(val[0], dict):
            for i, item in enumerate(val):
                found, ptr = _find(item, keys)
                if found is not None:
                    return found, f"/{key}/{i}{ptr}"
    return None, None


def case_id(case):
    for key in CASE_KEYS:
        v = case.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def load_inputs(input_dir):
    """Read ``case.json``/``input.json`` + ``task.md`` + referenced files."""
    notes = []
    base = str(input_dir)
    case = {}
    case_path = None
    for name in ("case.json", "input.json", "task.json"):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            case_path = p
            text, rnotes = lit_codec.read_text_file(p)
            notes.extend([f"{name}:{n}" for n in rnotes])
            try:
                case = json.loads(text)
                if not isinstance(case, dict):
                    notes.append("case_json_not_an_object")
                    case = {"records": case} if isinstance(case, list) else {}
            except ValueError as exc:
                notes.append(f"case_json_invalid:{exc.__class__.__name__}")
                case = {}
            break
    if case_path is None:
        notes.append("case_json_absent")

    task_md = None
    for name in ("task.md", "TASK.md", "README.md", "instructions.md"):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            task_md, rnotes = lit_codec.read_text_file(p)
            notes.extend([f"{name}:{n}" for n in rnotes])
            break
    if task_md is None:
        notes.append("task_md_absent")

    env_dir = os.path.join(base, "environment")
    resources_yaml = None
    if os.path.isdir(env_dir):
        p = os.path.join(env_dir, "resources.yaml")
        if os.path.isfile(p):
            resources_yaml, _ = lit_codec.read_text_file(p)

    # referenced files (explicit list, then any tabular file in the tree)
    files = []
    for key in FILE_KEYS:
        val = case.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    files.append(item)
                elif isinstance(item, dict) and item.get("path"):
                    files.append(item["path"])
    root = base
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames
                       if d not in ("environment", "figures", "__pycache__")]
        for fn in sorted(filenames):
            if fn.lower().endswith((".csv", ".tsv", ".txt", ".tab")):
                rel = os.path.relpath(os.path.join(dirpath, fn), root)
                if rel not in files:
                    files.append(rel)
    return {"case": case, "case_path": case_path, "task_md": task_md,
            "resources_yaml": resources_yaml, "files": files, "notes": notes,
            "input_dir": base}


def discover_contract(case, task_md=None):
    """Return ``(contract_dict, form, pointer)``.

    ``form`` is ``declared`` (a mapping of field -> declared type),
    ``list`` (an array of field names) or ``fallback`` (none found).
    """
    val, ptr = _find(case, CONTRACT_KEYS)
    if isinstance(val, dict) and val:
        return val, "declared", ptr
    if isinstance(val, list) and val:
        return {str(k): "any" for k in val}, "list", ptr
    if task_md:
        for m in re.finditer(r"```(?:json)?\s*\n(\{.*?\})\s*\n```", task_md, re.DOTALL):
            try:
                obj = json.loads(m.group(1))
            except ValueError:
                continue
            inner, p2 = _find(obj, CONTRACT_KEYS)
            if isinstance(inner, dict) and inner:
                return inner, "declared", "task.md" + (p2 or "")
    return {}, "fallback", None


def discover_dictionary(case):
    val, ptr = _find(case, DICTIONARY_KEYS)
    if isinstance(val, list) and val and isinstance(val[0], dict):
        out = {}
        for item in val:
            name = item.get("name") or item.get("field") or item.get("column")
            if name:
                out[str(name)] = item
        return out, ptr
    if isinstance(val, dict):
        return val, ptr
    return {}, ptr


def discover_unit_rules(case, policy):
    """Unit/numeric-region rules; case rules are injected for lit_units."""
    val, ptr = _find(case, UNIT_RULE_KEYS)
    rules = []
    if isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and item.get("from") and item.get("to"):
                rules.append({
                    "from": item["from"], "to": item["to"],
                    "factor": item.get("factor", 1.0),
                    "exact": item.get("exact", True),
                    "assumes": item.get("assumes"),
                    "metric": item.get("metric"),
                })
    numeric_regions = {}
    if isinstance(val, dict):
        for key in ("decimal_separator", "thousands_separator",
                    "magnitude_prefix_style", "scientific_notation"):
            if key in val:
                numeric_regions[key] = val[key]
    extra, _ = _find(case, ["numeric_regions", "number_regions", "数字区域"])
    if isinstance(extra, dict):
        numeric_regions.update(extra)
    return rules, numeric_regions, ptr


METRIC_UNIT_KEYS = ["metric_units", "canonical_units", "units_by_metric",
                    "unit_map", "指标单位", "单位声明"]


def discover_metric_units(case):
    """A metric -> canonical unit map declared by the case."""
    val, ptr = _find(case, METRIC_UNIT_KEYS)
    out = {}
    if isinstance(val, dict):
        for k, v in val.items():
            if isinstance(v, str):
                out[k] = v
            elif isinstance(v, dict) and (v.get("canonical_unit") or v.get("unit")):
                out[k] = v.get("canonical_unit") or v.get("unit")
    elif isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and item.get("metric") and (
                    item.get("canonical_unit") or item.get("to")):
                out[item["metric"]] = item.get("canonical_unit") or item.get("to")
    # unit_rules entries may carry a metric + target unit
    rules, _reg, _p = discover_unit_rules(case, {})
    for r in rules:
        if r.get("metric") and r.get("to"):
            out.setdefault(r["metric"], r["to"])
    return out, ptr


def discover_qc_rules(case):
    val, ptr = _find(case, QC_KEYS)
    out = {}
    if isinstance(val, dict):
        for metric, spec in val.items():
            if isinstance(spec, dict):
                out[metric] = {"min": spec.get("min"), "max": spec.get("max"),
                               "unit": spec.get("unit")}
    elif isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and (item.get("metric") or item.get("field")):
                name = item.get("metric") or item.get("field")
                out[name] = {"min": item.get("min"), "max": item.get("max"),
                             "unit": item.get("unit")}
    return out, ptr


def discover_workorder(case):
    val, ptr = _find(case, WORKORDER_KEYS)
    if isinstance(val, list):
        return [str(x) for x in val], ptr
    if isinstance(val, str):
        return [val], ptr
    return [], ptr


def discover_identity(case, policy):
    val, ptr = _find(case, ROW_IDENTITY_KEYS)
    fields = []
    if isinstance(val, list):
        fields = [str(x) for x in val]
    elif isinstance(val, str):
        fields = [val]
    elif isinstance(val, dict):
        fields = [str(v) for v in val.values() if isinstance(v, str)]
    policy["_declared_row_identity"] = fields[0] if fields else None
    return fields, ptr


def discover_context_fields(case, policy):
    val, ptr = _find(case, CONTEXT_KEYS)
    fields = []
    if isinstance(val, list):
        fields = [str(x) for x in val]
    elif isinstance(val, dict):
        fields = [str(v) for v in val.values() if isinstance(v, str)]
    policy["_declared_context_fields"] = fields
    return fields, ptr


def discover_tables(case, input_dir, files):
    """Locate row arrays: embedded lists plus referenced tabular files."""
    tables = []
    notes = []
    for key in TABLE_KEYS:
        val = case.get(key)
        if isinstance(val, list) and val and all(isinstance(r, dict) for r in val):
            cols = []
            for r in val:
                for k in r:
                    if k not in cols:
                        cols.append(k)
            tables.append({"source": f"/{key}", "name": key,
                           "format": "json_records", "columns": cols,
                           "rows": [[r.get(c, "") for c in cols] for r in val],
                           "faults": [], "notes": []})
    for rel in files:
        p = os.path.join(input_dir, rel)
        if not os.path.isfile(p) or p == os.path.join(input_dir, "task.md"):
            continue
        if not rel.lower().endswith((".csv", ".tsv", ".txt", ".tab")):
            continue
        text, rnotes = lit_codec.read_text_file(p)
        if text is None:
            notes.append(f"file_unreadable:{rel}")
            continue
        tables.append(lit_codec.read_table_text(text, rel, rnotes))
    return tables, notes
