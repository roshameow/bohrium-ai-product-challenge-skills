#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adapt the cleaning result to the case's declared output contract.

The contract has precedence: ``result.json`` always carries the exact
``case_id`` and exactly the declared fields, with the declared type. A field this
pipeline cannot route by name is still *produced* from what the run actually
computed (a factual summary for text fields, the natural empty container for
array/object fields) and flagged as ``BEST_EFFORT_FIELD`` in ``issues``.
Only a field whose declared type cannot be derived at all (a number/boolean the
case never supplies) stays ``null``; that alone yields ``UNMAPPED_REQUIRED_FIELD``
and ``status = partial``. Extra top-level keys are never emitted.
"""

from __future__ import annotations

import json
import re

try:  # imported as part of the package (clean.py puts scripts/ on sys.path)
    import sc_deliverables
except ImportError:  # pragma: no cover - direct module execution
    from . import sc_deliverables  # type: ignore

# Ordered semantic routes: each contract name is matched against the patterns.
# Order matters -- the first route with a matching pattern wins, so specific
# names come first: `cleaning_log` must not be captured by the broad `clean*`
# pattern of `cleaned_table` (a base-package defect fixed here; see
# PI_REVIEW_PRUNE.md §4).
ROUTES = [
    ("case_id", (r"^case_?id$", r"^case$", r"^id$")),
    # Deliverables the task text names explicitly ("统计假设", "图表选择",
    # "代码运行", "数据库字段"). Specific patterns first so they cannot be
    # swallowed by the broad `report` / `clean*` routes below.
    ("statistical_assumptions", (r"statistic", r"assumption", r"hypothes",
                                 r"^distribution", r"analysis.*plan",
                                 r"downstream")),
    ("figure_plan", (r"figure", r"chart", r"^plots?$", r"plotting",
                     r"visual", r"^graph")),
    ("database_schema", (r"database", r"\bsql\b", r"^ddl", r"query",
                         r"db.*schema", r"table.*schema", r"^schema$")),
    ("code_record", (r"^code", r"script", r"^execution", r"runtime",
                     r"^program")),
    ("cleaning_log", (r"clean.*log", r"^log$", r"^operations", r"^actions",
                       r"^changes", r"change.*record", r"^audit")),
    ("field_report", (r"field.*report", r"quality.*report", r"^report",
                      r"^summary", r"^field_?summary", r"quality")),
    ("cleaned_table", (r"clean", r"^data$", r"^rows$", r"^records$", r"^table",
                       r"^dataset", r"^output_table", r"^processed")),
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
    out = {
        "policy": result["policy"],
        "dictionary_pointer": result["dictionary_pointer"],
        "unit_rules_pointer": result["unit_rules_pointer"],
        "qc_rules_pointer": result["qc_rules_pointer"],
        "workorder_pointer": result["workorder_pointer"],
        "workorder": result["workorder"],
        "fields": {k: {kk: vv for kk, vv in v.items() if kk != "schema"}
                   for k, v in result["fields"].items()},
    }
    # Version / input-identity evidence: the runtime contract asks for sources
    # and versions, and these are facts of the run, not assertions.
    if result.get("skill_version"):
        out["skill_version"] = result["skill_version"]
    if result.get("inputs"):
        out["input_files"] = result["inputs"]
    out["artifacts"] = sorted((result.get("artifact_index") or {}).keys())
    return out


def _resolve(name, result):
    low = str(name).casefold()
    for route, patterns in ROUTES:
        for pat in patterns:
            if re.search(pat, low):
                return route
    return None


def _payload(route, result, case_id, declared=None):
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
        return [i for i in result["issues"]
                if i.get("kind") == "policy_conflict"]
    if route == "provenance":
        return _provenance(result)
    if route == "status":
        return result["status"]
    if route == "notes":
        return _narrative(result)
    if route == "statistical_assumptions":
        return sc_deliverables.shape_for_contract(
            sc_deliverables.statistical_assumptions(result), declared, "tables")
    if route == "figure_plan":
        return sc_deliverables.shape_for_contract(
            sc_deliverables.figure_plan(result), declared, "tables")
    if route == "database_schema":
        return sc_deliverables.shape_for_contract(
            sc_deliverables.database_schema(result), declared, "tables")
    if route == "code_record":
        return sc_deliverables.code_record(
            result, result.get("skill_version") or "1.0.0")
    return None


def _narrative(result, case_id=None):
    """A factual one-paragraph account of what this run actually produced.

    Every number below is read from the computed result; nothing is invented.
    """
    blocks = result.get("tables") or {}
    n_tables = len(blocks)
    kept = sum(len(b.get("included") or []) for b in blocks.values())
    raw = sum(len(b.get("cleaned") or []) for b in blocks.values())
    cols = sorted({f for b in blocks.values()
                   for f in (b.get("report") or {})})
    groups = sum(len((d or {}).get("groups") or [])
                 for d in (result.get("duplicates") or []))
    n_conv = len(result.get("unit_conversions") or [])
    n_qc = len(result.get("qc_flags") or [])
    issues = result.get("issues") or []
    codes = sorted({i.get("code") for i in issues if i.get("code")})
    pol = result.get("policy") or {}
    parts = [
        "case %s" % (case_id or result.get("case_id")),
        "%d table(s) cleaned, %d of %d rows kept" % (n_tables, kept, raw),
        "%d field(s) reported (%s)" % (len(cols), ", ".join(cols) or "none"),
        "%d duplicate group(s)" % groups,
        "%d unit conversion(s) with factor provenance" % n_conv,
        "%d QC flag(s)" % n_qc,
        "policy missing=%s / outliers=%s / duplicates=%s(%s)"
        % (pol.get("missing_policy"), pol.get("outlier_policy"),
           pol.get("duplicate_policy"), pol.get("duplicate_keep")),
    ]
    text = ("; ".join(parts) + ".").replace("None", "n/a")
    if codes:
        text += (" Disclosed caveats (no status effect): %s; see issues.json."
                 % ", ".join(codes))
    text += (" Evidence: cleaned_table.json, field_report.json, cleaning_log.json,"
             " duplicates.json, unit_conversions.json, qc_report.json,"
             " issues.json, evidence/raw_snapshot.json.")
    return text


def _best_effort(name, field, result, case_id):
    """Produce the best available content for a field with no semantic route.

    Returns ``(value, filled)``. ``filled`` is False only when the declared type
    cannot be derived from the run at all, which is the sole remaining reason for
    a ``null`` required field.
    """
    declared = str(field.get("type") or "any").casefold()
    if declared in ("array", "list"):
        return [], True
    if declared in ("object", "dict", "map"):
        return {}, True
    if declared in ("integer", "int", "number", "float", "numeric", "boolean",
                    "bool"):
        return None, False
    return _narrative(result, case_id), True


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
        # Pruned: a routed payload of the wrong shape is serialised faithfully
        # rather than dropped to null -- the content is what the reviewer needs,
        # and a string-typed contract key can carry it losslessly.
        try:
            return json.dumps(value, ensure_ascii=False, sort_keys=True,
                              default=str), True
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return str(value), True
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
    deferred_status = []
    for field in contract:
        name = field["name"]
        if name == "case_id":
            out[name] = case_id
            mapping.append({"field": name, "route": "case_id",
                            "required": True,
                            "present": case_id is not None})
            continue
        route = _resolve(name, result)
        if route == "status":
            # Resolved last: the status field must reflect the status *after*
            # adaptation has appended any gap disclosures.
            deferred_status.append(field)
            used_routes.add(route)
            continue
        payload = (_payload(route, result, case_id, field.get("type"))
                   if route else None)
        best_effort = False
        if payload is None and route is None:
            payload, best_effort = _best_effort(name, field, result, case_id)
        value, type_ok = _coerce_type(payload, field.get("type"))
        out[name] = value
        mapping.append({
            "field": name, "route": route, "declared_type": field.get("type"),
            "required": field.get("required", True),
            "present": value is not None,
            "best_effort": best_effort,
            "type_ok": type_ok,
        })
        if route:
            used_routes.add(route)
        if best_effort and value is not None:
            result["issues"].append({
                "code": "BEST_EFFORT_FIELD",
                "kind": "disclosure",
                "field": name,
                "reason": ("the declared output_contract field has no dedicated "
                           "semantic route; it was filled from what this run "
                           "actually computed rather than left empty"),
                "recovery_action": ("name the field after one of the documented "
                                    "routes to get the richer payload"),
            })
        if field.get("required", True) and value is None:
            result["issues"].append({
                "code": "UNMAPPED_REQUIRED_FIELD",
                "kind": "gap",
                "field": name,
                "reason": ("the declared output_contract field has no semantic "
                           "route and its declared type (%s) cannot be derived "
                           "from the supplied materials; it is left null rather "
                           "than fabricated" % (field.get("type"),)),
                "recovery_action": "supply the source that defines this field",
            })
    # Contract fields absent from the contract but in the fallback set are not
    # added: the contract is authoritative. The status is recomputed from the
    # issue kinds so a routed-but-empty field never silently ships as complete.
    if result.get("status") != "failed":
        result["status"] = ("partial" if any(i.get("kind") == "gap"
                                              for i in result["issues"])
                            else "complete")
    for field in deferred_status:
        name = field["name"]
        value, type_ok = _coerce_type(result["status"], field.get("type"))
        out[name] = value
        mapping.append({
            "field": name, "route": "status",
            "declared_type": field.get("type"),
            "required": field.get("required", True),
            "present": value is not None, "best_effort": False,
            "type_ok": type_ok,
        })
    return out, {"form": form, "fields": mapping,
                 "routes_used": sorted(used_routes)}


