#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case discovery: dictionary, per-metric unit/QC rules, cleaning workorder,
data tables and the output contract.

The evaluator's ``/input/case.json`` shapes vary between cases, so every access
is by *key synonym search* with a recorded pointer (the JSON path where the
value was found). Nothing is assumed from a label; when a required input is not
present the discovery layer returns ``None`` and emits an explicit gap so the
pipeline can refuse instead of guessing.
"""

from __future__ import annotations

import json
import os
import re

from sc_codec import decode_bytes, normalize_text, sniff_delimiter, split_records

# Key synonyms, most specific first.
DICT_KEYS = ("data_dictionary", "dictionary", "field_dictionary", "fields",
             "schema", "columns", "variables", "field_definitions",
             "field_specs", "data_schema")
UNIT_RULE_KEYS = ("unit_rules", "units", "unit_conversions", "conversion_rules",
                  "metric_units", "unit_definitions")
QC_RULE_KEYS = ("qc_rules", "quality_rules", "qc", "metric_rules", "bounds",
                "physical_limits", "validation_rules", "per_metric_rules")
WORKORDER_KEYS = ("cleaning_workorder", "workorder", "cleaning_steps", "steps",
                  "instructions", "cleaning_plan", "tasks", "actions",
                  "cleaning_tasks", "work_order")
TABLE_KEYS = ("tables", "data", "records", "rows", "table", "dataset",
              "datasets", "observations", "measurements", "aggregate_table",
              "aggregate_tables")
FILE_KEYS = ("files", "materials", "sources", "data_files", "paths",
             "inputs", "artifacts", "documents")
CONTRACT_KEYS = ("output_contract", "output_spec", "result_contract",
                 "expected_output", "output_schema", "deliverable_contract",
                 "output_format", "response_contract")
SOURCE_KEYS = ("source", "provenance", "origin", "citation", "reference",
               "publication", "doi")
CASE_ID_KEYS = ("case_id", "caseId", "id", "task_id", "sample_id")

FALLBACK_CONTRACT = {
    "case_id": "string",
    "cleaned_table": "array",
    "field_report": "object",
    "cleaning_log": "array",
    "duplicates": "object",
    "unit_conversions": "array",
    "issues": "array",
    "status": "string",
}

TEXT_SUFFIXES = (".csv", ".tsv", ".txt", ".json", ".md", ".yaml", ".yml")


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def _walk(obj, path="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + "." + str(k), k, v
            for item in _walk(v, path + "." + str(k)):
                yield item
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield "%s[%d]" % (path, i), i, v
            for item in _walk(v, "%s[%d]" % (path, i)):
                yield item


def _find_key(obj, names, min_depth=0):
    """Return ``(value, pointer)`` for the first key matching ``names``."""
    lowered = {n.lower() for n in names}
    best = None
    for pointer, key, value in _walk(obj):
        depth = pointer.count(".") + pointer.count("[")
        if isinstance(key, str) and key.lower() in lowered:
            rank = (list(names).index(key.lower())
                    if key.lower() in [n.lower() for n in names] else 99)
            cand = (rank, depth, value, pointer)
            if best is None or cand[:2] < best[:2]:
                best = cand
    if best is None:
        return None, None
    return best[2], best[3]


def find_all_keys(obj, names):
    lowered = {n.lower() for n in names}
    out = []
    for pointer, key, value in _walk(obj):
        if isinstance(key, str) and key.lower() in lowered:
            out.append((value, pointer))
    return out


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


# ---------------------------------------------------------------------------
# Case loading
# ---------------------------------------------------------------------------

def load_inputs(input_dir):
    """Load ``case.json``, ``task.md`` and enumerate material files."""
    info = {"case": {}, "case_path": None, "task_md": "", "task_path": None,
            "files": [], "notes": []}
    case_path = os.path.join(input_dir, "case.json")
    if os.path.isfile(case_path):
        raw = open(case_path, "rb").read()
        text, notes = decode_bytes(raw, None)
        info["notes"].extend(notes)
        try:
            info["case"] = json.loads(text)
            info["case_path"] = case_path
        except ValueError as exc:
            info["notes"].append({"fault": "case_json_invalid",
                                  "detail": str(exc),
                                  "repair": "fallback_empty_case"})
            info["case"] = {}
    else:
        info["notes"].append({"fault": "case_json_missing",
                              "repair": "using_material_files_only"})

    task_path = os.path.join(input_dir, "task.md")
    if os.path.isfile(task_path):
        text, notes = decode_bytes(open(task_path, "rb").read(), None)
        info["task_md"] = text
        info["task_path"] = task_path
        info["notes"].extend(notes)

    for root, dirs, names in os.walk(input_dir):
        dirs[:] = [d for d in sorted(dirs) if d not in (".git", "__pycache__")]
        for name in sorted(names):
            fp = os.path.join(root, name)
            if os.path.islink(fp) or not os.path.isfile(fp):
                continue
            rel = os.path.relpath(fp, input_dir)
            if rel in ("case.json", "task.md"):
                continue
            info["files"].append(rel)
    return info


def case_id(case):
    for key in CASE_ID_KEYS:
        v = case.get(key) if isinstance(case, dict) else None
        if isinstance(v, (str, int)):
            return str(v)
    value, _ = _find_key(case, ("case_id",), min_depth=1)
    if isinstance(value, (str, int)):
        return str(value)
    return None


# ---------------------------------------------------------------------------
# Dictionary
# ---------------------------------------------------------------------------

def discover_dictionary(case):
    """Return ``(fields, pointer)`` with a normalised field-spec mapping.

    ``fields`` maps field name -> spec dict with at least ``type``.
    """
    value, pointer = _find_key(case, DICT_KEYS)
    fields = {}
    if value is None:
        return fields, None
    if isinstance(value, dict):
        for name, spec in value.items():
            fields[name] = _normalise_field(name, spec)
    elif isinstance(value, list):
        for spec in value:
            if isinstance(spec, dict):
                name = (spec.get("name") or spec.get("field") or spec.get("column")
                        or spec.get("variable") or spec.get("id"))
                if name:
                    fields[name] = _normalise_field(name, spec)
            elif isinstance(spec, str):
                fields[spec] = {"name": spec, "type": "text"}
    return fields, pointer


def _normalise_field(name, spec):
    out = {"name": name}
    if isinstance(spec, str):
        out["type"] = "text"
        out["description"] = spec
        return out
    if not isinstance(spec, dict):
        out["type"] = "text"
        return out
    out.update({k: v for k, v in spec.items() if k != "name"})
    if "type" not in out:
        for key in ("dtype", "data_type", "value_type", "kind"):
            if spec.get(key):
                out["type"] = spec[key]
                break
    out.setdefault("type", "text")
    if not out.get("unit"):
        for key in ("units", "measurement_unit", "uom"):
            if spec.get(key):
                out["unit"] = spec[key]
                break
    # primary key / identifier role
    role = str(spec.get("role", "")).lower()
    if role in ("primary_key", "key", "id", "identifier", "index") or \
            spec.get("is_key") or spec.get("primary_key") or spec.get("is_primary_key"):
        out["is_key"] = True
    # Only an explicitly declared key is a primary key. Guessing from a name
    # such as site_id silently merges distinct time-series observations; a key
    # named by the workorder is still inferred in run_pipeline.
    return out


def metric_key(field_name, spec):
    """The metric a field's unit/QC rules are keyed on."""
    for key in ("metric", "measure", "analyte", "canonical_name", "code"):
        if spec.get(key):
            return str(spec[key])
    return str(field_name)


# ---------------------------------------------------------------------------
# Unit rules and QC rules
# ---------------------------------------------------------------------------

def discover_unit_rules(case):
    value, pointer = _find_key(case, UNIT_RULE_KEYS)
    rules = []
    for item in _as_list(value):
        if isinstance(item, dict):
            rules.append(item)
    return rules, pointer


def discover_qc_rules(case):
    """Return ``(rules_by_metric, rules_list, pointer)``.

    Accepts a mapping metric->spec, a list of ``{metric, ...}`` specs, or a
    nested ``qc`` object with ``per_metric`` / ``metrics`` children.
    """
    value, pointer = _find_key(case, QC_RULE_KEYS)
    by_metric = {}
    flat = []

    def ingest(v):
        if isinstance(v, dict):
            # metric->spec mapping, or a nested container
            nested = None
            for k in ("per_metric", "metrics", "fields", "rules"):
                if isinstance(v.get(k), (dict, list)):
                    nested = v[k]
                    break
            if nested is not None and not any(
                    isinstance(x, (int, float, str)) for x in v.values()):
                ingest(nested)
                return
            # Decide whether this dict is itself a rule or a mapping.
            if any(k in v for k in ("metric", "field", "name", "min", "max",
                                    "minimum", "maximum", "lod", "loq",
                                    "min_allowed", "max_allowed", "qc_min",
                                    "qc_max", "lower_bound", "upper_bound")):
                metric = v.get("metric") or v.get("field") or v.get("name")
                if metric is not None:
                    by_metric[str(metric)] = v
                    flat.append(v)
                return
            for m, spec in v.items():
                if isinstance(spec, dict):
                    spec = dict(spec)
                    spec.setdefault("metric", m)
                    by_metric[str(m)] = spec
                    flat.append(spec)
        elif isinstance(v, list):
            for item in v:
                ingest(item)

    ingest(value)
    return by_metric, flat, pointer


def discover_workorder(case):
    value, pointer = _find_key(case, WORKORDER_KEYS)
    steps = []
    for item in _as_list(value):
        if isinstance(item, str):
            steps.append({"text": item})
        elif isinstance(item, dict):
            steps.append(item)
        elif isinstance(item, list):
            for sub in item:
                if isinstance(sub, str):
                    steps.append({"text": sub})
                elif isinstance(sub, dict):
                    steps.append(sub)
    return steps, pointer


def discover_sources(case):
    value, pointer = _find_key(case, SOURCE_KEYS)
    return _as_list(value), pointer


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def _table_from_embedded(value, name="embedded"):
    if isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
        cols = []
        for row in value:
            for k in row:
                if k not in cols:
                    cols.append(k)
        return {"name": name, "columns": cols, "rows": [dict(r) for r in value],
                "source": "case.json", "format": "records"}
    if isinstance(value, dict) and value and all(isinstance(v, list) for v in value.values()):
        # column-oriented
        cols = list(value.keys())
        n = max(len(v) for v in value.values())
        rows = []
        for i in range(n):
            rows.append({c: (value[c][i] if i < len(value[c]) else None) for c in cols})
        return {"name": name, "columns": cols, "rows": rows,
                "source": "case.json", "format": "columns"}
    if isinstance(value, str) and ("\n" in value or "," in value):
        return _table_from_csv_text(value, name, "case.json")
    return None


def _table_from_csv_text(text, name, source, declared_encoding=None,
                         declared_delimiter=None):
    text, notes = decode_bytes(text, declared_encoding)
    text, n2 = normalize_text(text)
    notes.extend(n2)
    delim = declared_delimiter
    if not delim:
        delim, dnotes = sniff_delimiter(text)
        notes.extend(dnotes)
    rows, unbalanced = split_records(text, delim)
    if unbalanced:
        notes.append({"fault": "unbalanced_quotes", "repair": "fail_closed_tail"})
    if not rows:
        return None
    header = [h.strip() for h in rows[0]]
    records = []
    for raw_row in rows[1:]:
        if all(c.strip() == "" for c in raw_row):
            continue
        rec = {}
        for i, col in enumerate(header):
            rec[col] = raw_row[i] if i < len(raw_row) else None
        records.append(rec)
    return {"name": name, "columns": header, "rows": records,
            "source": source, "format": "delimited", "delimiter": delim,
            "faults": notes}


def discover_tables(case, input_dir, files):
    """Return ``(tables, notes)`` from embedded arrays and material files."""
    tables = []
    notes = []
    seen = set()

    def add(t, pointer=None):
        if not t:
            return
        sig = (t.get("source"), t.get("name"), json.dumps(t.get("columns"),
                                                          sort_keys=True),
               len(t.get("rows") or []),
               json.dumps(t.get("rows")[:3], sort_keys=True, default=str))
        if sig in seen:
            return
        seen.add(sig)
        if pointer:
            t["pointer"] = pointer
        tables.append(t)

    # 1. Embedded record arrays under table-ish keys. Only accept containers
    #    whose members look like records (all dicts) so we do not mistake a
    #    nested rule list for data.
    for value, pointer in find_all_keys(case, TABLE_KEYS):
        t = _table_from_embedded(value, name=re.sub(r"\W+", "_", pointer))
        add(t, pointer)

    # 2. Explicit file references.
    referenced = set()
    for value, pointer in find_all_keys(case, FILE_KEYS):
        for item in _as_list(value):
            if isinstance(item, str):
                referenced.add(item)
            elif isinstance(item, dict):
                p = item.get("path") or item.get("file") or item.get("name")
                if p:
                    referenced.add(p)

    # 3. Delimited files in the material tree are always data candidates;
    #    other text files are only read when the case references them.
    for rel in files:
        if rel.lower().endswith((".csv", ".tsv")):
            referenced.add(rel)

    for rel in sorted(referenced):
        candidates = [rel]
        base = os.path.basename(rel)
        for f in files:
            if os.path.basename(f) == base:
                candidates.append(f)
        path = None
        for cand in candidates:
            fp = cand if os.path.isabs(cand) else os.path.join(input_dir, cand)
            if os.path.isfile(fp):
                path = fp
                break
        if not path:
            notes.append({"fault": "referenced_file_missing", "detail": rel})
            continue
        try:
            raw = open(path, "rb").read()
        except OSError as exc:
            notes.append({"fault": "file_unreadable", "detail": "%s: %s" % (rel, exc)})
            continue
        text, dec_notes = decode_bytes(raw, None)
        text, norm_notes = normalize_text(text)
        from sc_codec import repair_mojibake
        text, moji_ok = repair_mojibake(text)
        moji_notes = ([{"fault": "mojibake", "repair": "whole_file_roundtrip"}]
                      if moji_ok else [])
        low = path.lower()
        if low.endswith(".json"):
            try:
                obj = json.loads(text)
            except ValueError as exc:
                notes.append({"fault": "material_json_invalid", "detail": "%s: %s" % (rel, exc)})
                continue
            t = _table_from_embedded(obj, name=os.path.splitext(base)[0])
            if t:
                t["source"] = rel
                t["faults"] = dec_notes + norm_notes + moji_notes
                add(t)
                continue
            # A JSON object may itself name a file; skip silently otherwise.
            continue
        t = _table_from_csv_text(text, os.path.splitext(base)[0], rel)
        if t:
            t["faults"] = (t.get("faults") or []) + dec_notes + norm_notes + moji_notes
            add(t)
    return tables, notes


# ---------------------------------------------------------------------------
# Output contract
# ---------------------------------------------------------------------------

def _discover_contract(case):
    """Return ``(contract, form, pointer)``.

    A contract block that parses to *no fields* (empty mapping, empty list, or a
    prose block with no recognisable field names) is treated as an absent
    contract: falling back to the standard field set delivers a reviewable result
    instead of a ``result.json`` carrying only ``case_id``.

    ``contract`` is an ordered list of ``{"name", "type", "required",
    "description"}``. ``form`` is one of ``json-schema``, ``array-schema``,
    ``fields-dict``, ``field-list``, ``flat``, ``prose`` or ``fallback``.
    """
    value, pointer = _find_key(case, CONTRACT_KEYS)
    if value is None:
        return _contract_from_mapping(FALLBACK_CONTRACT), "fallback", None
    if isinstance(value, str):
        return _contract_from_prose(value), "prose", pointer
    if isinstance(value, dict):
        if value.get("type") == "array" and isinstance(value.get("items"), dict):
            inner = value["items"]
            if inner.get("type") == "object" or "properties" in inner:
                return _contract_from_schema(inner), "array-schema", pointer
            return _contract_from_schema(inner), "array-schema", pointer
        if "properties" in value and isinstance(value["properties"], dict):
            return _contract_from_schema(value), "json-schema", pointer
        for key in ("fields", "properties", "required_fields", "outputs"):
            if isinstance(value.get(key), (list, dict)):
                child = value[key]
                contract = (_contract_from_mapping(child)
                            if isinstance(child, dict)
                            else _contract_from_field_list(child, value.get("required")))
                form = "fields-dict" if isinstance(child, dict) else "field-list"
                return contract, form, pointer + "." + key
        return _contract_from_mapping(value), "flat", pointer
    if isinstance(value, list):
        return _contract_from_field_list(value), "field-list", pointer
    return _contract_from_mapping(FALLBACK_CONTRACT), "fallback", None


def discover_contract(case):
    """Public entry point: never return an empty contract (see above)."""
    contract, form, pointer = _discover_contract(case)
    if not contract:
        return _contract_from_mapping(FALLBACK_CONTRACT), "fallback", pointer
    return contract, form, pointer


def _contract_from_mapping(mapping):
    out = []
    for name, spec in mapping.items():
        entry = {"name": name, "required": True, "description": ""}
        if isinstance(spec, str):
            entry["type"] = spec
        elif isinstance(spec, dict):
            entry["type"] = spec.get("type", "string")
            entry["required"] = bool(spec.get("required", True))
            entry["description"] = spec.get("description", "") or ""
            if spec.get("optional"):
                entry["required"] = False
        elif isinstance(spec, list):
            entry["type"] = "array"
        else:
            entry["type"] = "any"
        out.append(entry)
    return out


def _contract_from_schema(schema):
    props = schema.get("properties") or {}
    required = set(schema.get("required") or props.keys())
    out = []
    for name, spec in props.items():
        spec = spec if isinstance(spec, dict) else {}
        out.append({"name": name, "type": spec.get("type", "any"),
                    "required": name in required,
                    "description": spec.get("description", "") or "",
                    "schema": spec})
    if not out:
        return _contract_from_mapping(FALLBACK_CONTRACT)
    return out


def _contract_from_field_list(fields, required=None):
    req = set(required or [])
    out = []
    for item in fields:
        if isinstance(item, str):
            out.append({"name": item, "type": "any",
                        "required": (item in req) or not req, "description": ""})
        elif isinstance(item, dict):
            name = (item.get("name") or item.get("field") or item.get("key")
                    or item.get("id"))
            if not name:
                continue
            out.append({"name": name, "type": item.get("type", "any"),
                        "required": bool(item.get("required", True)),
                        "description": item.get("description", "") or ""})
    return out


def _contract_from_prose(text):
    """Extract ``field: type`` or ``- field (type)`` pairs from prose."""
    out = []
    seen = set()
    patterns = [
        r"`?([A-Za-z_][A-Za-z0-9_]*)`?\s*[:：]\s*`?([A-Za-z\[\]{}|]+)`?",
        r"[-*]\s*`?([A-Za-z_][A-Za-z0-9_]*)`?\s*[\(\（]([A-Za-z\[\]{}|]+)[\)\）]",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            name, typ = m.group(1), m.group(2)
            if name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "type": typ, "required": True,
                        "description": ""})
    if not out:
        return _contract_from_mapping(FALLBACK_CONTRACT)
    return out
