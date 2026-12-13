#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adapt the cleaning result to the case's declared output contract.

The contract has precedence: ``result.json`` always carries the exact
``case_id`` and every declared field with the declared type. A field this
pipeline cannot populate stays ``null`` and forces ``status = partial`` with an
``UNMAPPED_REQUIRED_FIELD`` issue; the pipeline never substitutes its own schema
or invents content.
"""

from __future__ import annotations

import re

# Ordered semantic routes: each contract name is matched against the patterns.
ROUTES = [
    ("case_id", (r"^case_?id$", r"^case$", r"^id$")),
    ("cleaned_table", (r"clean", r"^data$", r"^rows$", r"^records$", r"^table",
                       r"^dataset", r"^output_table", r"^processed")),
    ("field_report", (r"field.*report", r"quality.*report", r"^report",
                      r"^summary", r"^field_?summary", r"quality")),
    ("cleaning_log", (r"clean.*log", r"^log$", r"^operations", r"^actions",
                      r"^changes", r"change.*record", r"^audit")),
    ("duplicates", (r"duplic", r"dedup")),
    ("unit_conversions", (r"unit.*convert", r"convert", r"conversion",
                          r"^conversions", r"^units?$", r"unit.*map")),
    ("qc_report", (r"^qc", r"quality.*control", r"outlier", r"anomal.*value")),
    ("issues", (r"issue", r"anomal", r"uncertain", r"refus", r"problem",
                r"warning", r"flag")),
    ("provenance", (r"proven", r"evidence", r"sources?", r"^lineage",
                    r"^orig")),
    ("status", (r"^status$", r"^state$", r"^outcome$", r"^result_?status$")),
    ("notes", (r"^notes?$", r"^narrative", r"^comment", r"^description",
               r"^explanation", r"^answer", r"^conclusion")),
    ("refusals", (r"refus", r"^unresolved", r"^gaps?")),
]


def _flatten_cleaned(result, keep_internal=True):
    """Flatten the per-table *analysis-ready* rows into one array."""
    out = []
    for tname, block in result["tables"].items():
        rows = block.get("included", block.get("cleaned", []))
        for rec in rows:
            row = {"_table": tname}
            for k, v in rec.items():
                if not keep_internal and k.startswith("_"):
                    continue
                row[k] = v
            out.append(row)
    return out


def _flatten_all(result):
    """All cleaned rows including dropped duplicates / excluded rows."""
    out = []
    for tname, block in result["tables"].items():
        for rec in block.get("cleaned", []):
            row = {"_table": tname}
            row.update(rec)
            out.append(row)
    return out


def _merged_report(result):
    merged = {}
    for tname, block in result["tables"].items():
        for field, rep in block["report"].items():
            merged["%s.%s" % (tname, field)] = rep
    return merged


def _merged_duplicates(result):
    return {"tables": result["duplicates"],
            "total_groups": sum(len(d.get("groups", []))
                                for d in result["duplicates"])}


def _provenance(result):
    return {
        "policy": result["policy"],
        "dictionary_pointer": result["dictionary_pointer"],
        "unit_rules_pointer": result["unit_rules_pointer"],
        "qc_rules_pointer": result["qc_rules_pointer"],
        "workorder_pointer": result["workorder_pointer"],
        "workorder": result["workorder"],
        "fields": {k: {kk: vv for kk, vv in v.items() if kk != "schema"}
                   for k, v in result["fields"].items()},
    }


def _resolve(name, result):
    low = str(name).casefold()
    for route, patterns in ROUTES:
        for pat in patterns:
            if re.search(pat, low):
                return route
    return None


def _payload(route, result, case_id):
    if route == "case_id":
        return case_id
    if route == "cleaned_table":
        return _flatten_cleaned(result)
    if route == "field_report":
        return _merged_report(result)
    if route == "cleaning_log":
        return result["cleaning_log"]
    if route == "duplicates":
        return _merged_duplicates(result)
    if route == "unit_conversions":
        return result["unit_conversions"]
    if route == "qc_report":
        return {"flags": result["qc_flags"],
                "n_flags": len(result["qc_flags"])}
    if route == "issues":
        return result["issues"]
    if route == "refusals":
        return [i for i in result["issues"] if "refus" in str(i).casefold()
                or i.get("code", "").endswith("REFUSED")]
    if route == "provenance":
        return _provenance(result)
    if route == "status":
        return result["status"]
    return None


def _coerce_type(value, declared):
    declared = str(declared or "any").casefold()
    if value is None:
        return None, True
    if declared in ("array", "list"):
        return (value if isinstance(value, list) else [value]), isinstance(value, list)
    if declared in ("object", "dict", "map"):
        if isinstance(value, dict):
            return value, True
        if isinstance(value, list):
            # A contract may declare the cleaned data as an object; wrap rather
            # than violating the declared type.
            return {"rows": value}, True
        return value, False
    if declared in ("string", "str"):
        if isinstance(value, str):
            return value, True
        return None, False
    if declared in ("integer", "int"):
        if isinstance(value, bool):
            return None, False
        return value, isinstance(value, int)
    if declared in ("number", "float", "numeric"):
        return value, isinstance(value, (int, float)) and not isinstance(value, bool)
    if declared in ("boolean", "bool"):
        return value, isinstance(value, bool)
    return value, True


def adapt(result, contract, form, case_id):
    """Return ``(result_json, mapping_report)``."""
    out = {}
    mapping = []
    if case_id is not None:
        out["case_id"] = case_id
    used_routes = set()
    for field in contract:
        name = field["name"]
        if name == "case_id":
            out[name] = case_id
            mapping.append({"field": name, "route": "case_id",
                            "required": True,
                            "present": case_id is not None})
            continue
        route = _resolve(name, result)
        payload = _payload(route, result, case_id) if route else None
        value, type_ok = _coerce_type(payload, field.get("type"))
        out[name] = value
        mapping.append({
            "field": name, "route": route, "declared_type": field.get("type"),
            "required": field.get("required", True),
            "present": value is not None,
            "type_ok": type_ok,
        })
        if route:
            used_routes.add(route)
        if field.get("required", True) and value is None:
            result["issues"].append({
                "code": "UNMAPPED_REQUIRED_FIELD",
                "field": name,
                "reason": ("the declared output_contract field could not be "
                           "populated from the supplied data/rules and was left "
                           "null rather than fabricated"),
                "recovery_action": "supply the source that defines this field",
            })
    # Contract fields absent from the contract but in the fallback set are not
    # added: the contract is authoritative.
    if any(m["required"] and not m["present"] for m in mapping):
        if result["status"] == "complete":
            result["status"] = "partial"
    return out, {"form": form, "fields": mapping,
                 "routes_used": sorted(used_routes)}


def augment_with_unmapped_std(out, result, contract_names):
    """Attach the standard machine-readable artifacts under a namespaced key.

    Used only when the contract does not forbid extra keys; the platform's
    contract is authoritative, so this is opt-in via ``--augment``.
    """
    out.setdefault("cleaning", {
        "version": None,
        "status": result["status"],
        "issue_count": len(result["issues"]),
    })
    return out
