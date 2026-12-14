#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extra review artefacts derived from the *already cleaned* result.

These functions never change a cleaned value, never add an imputation and never
downgrade a status. They turn the computed cleaning evidence into the three
deliverables the task text asks for but that a table-only result leaves implicit:

* ``statistical_assumptions`` -- what a downstream analysis may and may not
  assume, field by field, including the censoring / missing / outlier exposure;
* ``figure_plan`` -- which chart is defensible for each field and why, with the
  counts a plot depends on (the "图表选择所依赖的记录");
* ``database_schema`` -- a portable DDL view of the cleaned table, so the output
  can be loaded into a database without re-deriving field types or units;
* ``code_record`` -- the exact scripts, version and phase commands that produced
  the result (the "code execution / version" record).

Every number is read from ``result["tables"][..]["report"]`` or the cleaned rows,
so these artefacts agree with ``field_report.json`` and ``cleaned_table.json`` by
construction. Nothing here is a new quality gate: the values feed optional
contract fields and sidecar files only.
"""

from __future__ import annotations

import hashlib
import os

NUMERIC_TYPES = {"number", "float", "numeric", "integer", "int", "double",
                 "decimal"}
DATE_TYPES = {"datetime", "date", "time", "timestamp"}
BOOL_TYPES = {"boolean", "bool"}
TEXT_TYPES = {"text", "string", "str", "category", "categorical", "label",
              "enum"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _kind(spec, report, values=None):
    """Classify a field for statistics/figure purposes.

    ``declared`` type wins; a field with a metric/unit but no type is numeric;
    an identifier role wins over everything else. When the dictionary declares
    nothing, the observed non-null values decide.
    """
    spec = spec or {}
    role = str(spec.get("role") or "").casefold()
    if spec.get("is_key") or role in ("primary_key", "identifier", "id"):
        return "identifier"
    declared = str(spec.get("type") or "").casefold()
    if declared in NUMERIC_TYPES:
        return "numeric"
    if declared in DATE_TYPES:
        return "datetime"
    if declared in BOOL_TYPES:
        return "boolean"
    if declared in TEXT_TYPES:
        return "categorical"
    if spec.get("unit") or spec.get("metric") or spec.get("canonical_unit"):
        return "numeric"
    # Last resort: the report already knows how many cells were coerced.
    if report and (report.get("n_unit_converted") or report.get("n_censored_below_above")):
        return "numeric"
    if values:
        if all(isinstance(v, (int, float)) and not isinstance(v, bool)
               for v in values):
            return "numeric"
        if all(isinstance(v, bool) for v in values):
            return "boolean"
    return "categorical"


def _field_actions(result, table_name, field, is_key):
    """Per-field processing action + impact evidence.

    Read from ``cleaning_log`` (row_id carries the table prefix) and the
    duplicate report, so it is the same evidence the log ships, aggregated to the
    field the rubric asks about ("处理动作与影响范围").
    """
    counts = {}
    prefix = str(table_name) + ":"
    for entry in (result.get("cleaning_log") or []):
        if entry.get("field") != field:
            continue
        if not str(entry.get("row_id") or "").startswith(prefix):
            continue
        op = entry.get("op")
        counts[op] = counts.get(op, 0) + 1
    if is_key:
        n_groups = 0
        for d in (result.get("duplicates") or []):
            if d.get("table") == table_name:
                n_groups = len(d.get("groups") or [])
        if n_groups:
            counts["deduplicate_group"] = n_groups
    actions = [{"op": op, "n": counts[op]} for op in sorted(counts)]
    return actions, sum(counts.values())


def _values(result, table_name, field):
    """Non-null cell values of one field in the analysis-ready set."""
    block = (result.get("tables") or {}).get(table_name) or {}
    included = block.get("included", block.get("cleaned", [])) or []
    return [r.get(field) for r in included if r.get(field) is not None]


def _sql_type(kind, declared):
    if kind == "identifier":
        return "TEXT"
    declared = str(declared or "").casefold()
    if declared in ("integer", "int"):
        return "INTEGER"
    if kind == "numeric":
        return "REAL"
    if declared in BOOL_TYPES:
        return "INTEGER"
    if kind == "datetime":
        return "TEXT"
    if declared in NUMERIC_TYPES:
        return "REAL"
    if declared in BOOL_TYPES:
        return "INTEGER"
    if declared in DATE_TYPES:
        return "TEXT"
    return "TEXT"


def shape_for_contract(payload, declared, list_key=None):
    """Return a payload whose container matches the contract-declared type."""
    declared = str(declared or "any").casefold()
    if declared in ("array", "list"):
        if isinstance(payload, list):
            return payload
        if list_key and isinstance(payload.get(list_key), list):
            return payload[list_key]
        return [payload]
    return payload


# ---------------------------------------------------------------------------
# statistical assumptions
# ---------------------------------------------------------------------------

def statistical_assumptions(result):
    """Per-field statement of what downstream statistics may assume."""
    tables = []
    total = 0
    for tname, block in (result.get("tables") or {}).items():
        report = block.get("report") or {}
        fields = []
        for field in (block.get("table", {}).get("columns") or []):
            if str(field).startswith("_"):
                continue
            rep = report.get(field) or {}
            spec = (result.get("fields") or {}).get(field) or {}
            kind = _kind(spec, rep, _values(result, tname, field))
            n_rows = rep.get("n_rows", 0)
            n_present = rep.get("n_present", 0)
            n_censored = rep.get("n_censored_below_above", 0)
            n_point = max(0, n_present - n_censored)
            actions, n_actions = _field_actions(
                result, tname, field,
                bool(spec.get("is_key")) or kind == "identifier")
            rec = {
                "field": field,
                "table": tname,
                "kind": kind,
                "applied_actions": actions,
                "n_affected_actions": n_actions,
                "declared_type": spec.get("type"),
                "unit": spec.get("canonical_unit") or spec.get("unit"),
                "role": spec.get("role"),
                "n_rows": n_rows,
                "n_present": n_present,
                "n_point_observations": n_point,
                "n_missing": rep.get("n_missing", 0),
                "n_censored": n_censored,
                "n_invalid_sentinel": rep.get("n_invalid_sentinel", 0),
                "n_out_of_range_retained": rep.get("n_out_of_range", 0),
                "missing_rate": rep.get("missing_rate"),
                "assumptions": [
                    "no value in this field was imputed; every statistic uses "
                    "observed cells only",
                    "rows are the cleaned analysis-ready set after duplicate "
                    "resolution",
                ],
                "supported_statistics": [],
                "unsupported_statistics": [],
                "evidence": "field_report.json#%s.%s" % (tname, field),
            }
            if kind == "identifier":
                rec["assumptions"].append(
                    "identifier: unique after normalised-key deduplication; "
                    "it is a label, not a measurement")
                rec["supported_statistics"] = ["count", "count_distinct",
                                               "duplicate_audit"]
                rec["unsupported_statistics"] = ["mean", "correlation"]
            elif kind == "numeric":
                if rec["unit"]:
                    rec["assumptions"].append(
                        "values are in the canonical unit %s; every conversion "
                        "kept factor provenance" % rec["unit"])
                if n_censored:
                    rec["assumptions"].append(
                        "%d cell(s) are censoring limits (not-detected / "
                        "below-LOD / over-range), not point measurements"
                        % n_censored)
                if rec["n_out_of_range_retained"]:
                    rec["assumptions"].append(
                        "%d value(s) outside the declared QC bound were retained "
                        "and are part of any descriptive statistic"
                        % rec["n_out_of_range_retained"])
                if n_point >= 3:
                    rec["supported_statistics"] = ["count", "min", "max",
                                                   "median", "interquartile_range"]
                else:
                    rec["supported_statistics"] = ["count", "min", "max"]
                    rec["assumptions"].append(
                        "fewer than 3 point observations: report values "
                        "individually rather than a distribution summary")
                if n_censored:
                    rec["unsupported_statistics"].append({
                        "statistic": "mean",
                        "reason": ("censored cells are limits, not values; a "
                                   "mean needs a censoring model or the raw "
                                   "observations, which an aggregate "
                                   "transcription does not carry")})
                    rec["unsupported_statistics"].append({
                        "statistic": "standard_deviation",
                        "reason": "same censoring limitation as the mean"})
                elif n_point >= 3:
                    rec["supported_statistics"] += ["mean", "standard_deviation"]
                rec["assumptions"].append(
                    "observations are treated as independent for descriptive "
                    "summaries; sampling design is not present in an aggregate "
                    "transcription, so population inference is not supported")
                rec["unsupported_statistics"].append({
                    "statistic": "population_inference",
                    "reason": ("the input is a published aggregate-table "
                               "transcription with no sampling frame, weights or "
                               "raw observations")})
            elif kind == "datetime":
                vals = _values(result, tname, field)
                rec["assumptions"].append(
                    "dates are canonical ISO-8601 text; the source timezone is "
                    "not declared and is therefore not asserted")
                rec["supported_statistics"] = ["count", "min", "max",
                                               "distinct_dates", "time_order"]
                rec["unsupported_statistics"] = ["timezone_conversion"]
                rec["date_min"] = min(vals) if vals else None
                rec["date_max"] = max(vals) if vals else None
            elif kind == "boolean":
                rec["assumptions"].append("two-valued field; proportion is "
                                          "descriptive only")
                rec["supported_statistics"] = ["count", "proportion"]
                rec["unsupported_statistics"] = ["mean_of_encoded_value"]
            else:
                vals = _values(result, tname, field)
                distinct = sorted({str(v) for v in vals})
                rec["assumptions"].append(
                    "treated as a nominal label; no ordering is assumed")
                rec["n_distinct"] = len(distinct)
                rec["supported_statistics"] = ["count", "frequency",
                                               "count_distinct"]
                rec["unsupported_statistics"] = ["mean", "rank_correlation"]
                if len(distinct) <= 20:
                    rec["distinct_values"] = distinct
            fields.append(rec)
            total += 1
        tables.append({
            "table": tname,
            "source": (block.get("table") or {}).get("source"),
            "n_rows": len(block.get("included", block.get("cleaned", [])) or []),
            "fields": fields,
        })
    return {
        "method": ("per-field assumptions for using the cleaned table in "
                   "downstream statistics; derived from field_report.json and "
                   "the cleaned rows"),
        "no_imputation": True,
        "n_fields": total,
        "tables": tables,
    }


# ---------------------------------------------------------------------------
# figure plan
# ---------------------------------------------------------------------------

def figure_plan(result):
    """Per-field chart recommendation with the counts the plot depends on."""
    tables = []
    total = 0
    for tname, block in (result.get("tables") or {}).items():
        columns = [c for c in ((block.get("table") or {}).get("columns") or [])
                   if not str(c).startswith("_")]
        report = block.get("report") or {}
        kinds = {}
        items = []
        for field in columns:
            rep = report.get(field) or {}
            spec = (result.get("fields") or {}).get(field) or {}
            kind = _kind(spec, rep, _values(result, tname, field))
            kinds[field] = kind
            n_usable = rep.get("n_present", 0)
            n_censored = rep.get("n_censored_below_above", 0)
            deps = {"n_rows": rep.get("n_rows", 0),
                    "n_usable": n_usable,
                    "n_censored": n_censored,
                    "missing_rate": rep.get("missing_rate")}
            annotations = []
            if n_censored:
                annotations.append(
                    "mark the %d censoring limit(s) at the declared bound; a "
                    "plain histogram would hide them" % n_censored)
            if rep.get("n_out_of_range"):
                annotations.append(
                    "%d retained out-of-range value(s) are shown, not clipped "
                    "silently" % rep["n_out_of_range"])
            if kind == "identifier":
                rec = {"field": field, "kind": kind,
                       "recommended_chart": "none (identifier column)",
                       "alternatives": ["frequency table"],
                       "rationale": ("an identifier is a label; plotting it "
                                     "adds no distributional information"),
                       "data_dependencies": deps,
                       "annotations": annotations}
            elif kind == "numeric":
                charts = ["histogram", "box_plot"]
                alternatives = ["ecdf"]
                rationale = ("continuous numeric field: a histogram shows the "
                             "distribution shape and a box plot shows median / "
                             "spread with outliers visible")
                date_cols = [c for c in columns if kinds.get(c) == "datetime"]
                if date_cols:
                    charts.insert(0, "time_series")
                    rationale += ("; a time series against %s shows the sampling "
                                  "order" % date_cols[0])
                if n_usable < 3:
                    alternatives = ["dot_plot"]
                    rationale += "; with fewer than 3 values show the points"
                rec = {"field": field, "kind": kind,
                       "recommended_chart": charts[0],
                       "alternatives": charts[1:] + alternatives,
                       "rationale": rationale,
                       "data_dependencies": deps,
                       "annotations": annotations}
            elif kind == "datetime":
                rec = {"field": field, "kind": kind,
                       "recommended_chart": "time_series (sampling timeline)",
                       "alternatives": ["strip_plot"],
                       "rationale": ("temporal field: order matters, so the "
                                     "axis must be time, not category order"),
                       "data_dependencies": deps,
                       "annotations": annotations}
            elif kind == "boolean":
                rec = {"field": field, "kind": kind,
                       "recommended_chart": "bar_chart (counts by value)",
                       "alternatives": ["stacked_bar"],
                       "rationale": "two-valued field: a bar chart of counts is exact",
                       "data_dependencies": deps,
                       "annotations": annotations}
            else:
                distinct = rep.get("n_distinct")
                rec = {"field": field, "kind": kind,
                       "recommended_chart": "bar_chart (counts per category)",
                       "alternatives": ["frequency_table"],
                       "rationale": ("nominal labels have no order; a bar chart "
                                     "shows frequency without implying a scale"),
                       "data_dependencies": deps,
                       "annotations": annotations}
                if distinct:
                    deps["n_distinct"] = distinct
            items.append(rec)
            total += 1
        numeric = [c for c, k in kinds.items() if k == "numeric"]
        table_level = []
        if len(numeric) >= 2:
            table_level.append({
                "chart": "scatter_matrix",
                "fields": numeric,
                "rationale": ("pairwise relations between numeric fields can be "
                              "inspected before choosing any model"),
                "caveat": ("correlation is descriptive only; the aggregate "
                           "transcription carries no sampling design"),
            })
        tables.append({"table": tname, "source": (block.get("table") or {}).get("source"),
                       "n_rows": len(block.get("included", block.get("cleaned", [])) or []),
                       "fields": items, "table_level": table_level})
    return {
        "method": ("chart selection derived from field type, usable counts and "
                   "censoring exposure; no figure is rendered, this is the "
                   "selection record a downstream plotting step consumes"),
        "n_fields": total,
        "tables": tables,
        "caveat": ("chart choices are conditioned on the cleaned table; a field "
                   "with censored or retained out-of-range values must carry the "
                   "annotations above"),
    }


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------

_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"


def _sql_name(name):
    out = "".join(c if c in _SAFE else "_" for c in str(name))
    if not out or out[0].isdigit():
        out = "t_" + out
    return out


def database_schema(result):
    """Portable DDL for the cleaned table (types, units, declared bounds)."""
    tables = []
    for tname, block in (result.get("tables") or {}).items():
        columns = [c for c in ((block.get("table") or {}).get("columns") or [])
                   if not str(c).startswith("_")]
        report = block.get("report") or {}
        cols = []
        key_cols = []
        for field in columns:
            spec = (result.get("fields") or {}).get(field) or {}
            rep = report.get(field) or {}
            kind = _kind(spec, rep, _values(result, tname, field))
            sql_type = _sql_type(kind, spec.get("type"))
            is_key = bool(spec.get("is_key")) or kind == "identifier"
            checks = []
            if spec.get("min_allowed") is not None:
                checks.append("%s >= %s" % (_sql_name(field), spec["min_allowed"]))
            if spec.get("max_allowed") is not None:
                checks.append("%s <= %s" % (_sql_name(field), spec["max_allowed"]))
            if is_key:
                key_cols.append(_sql_name(field))
            cols.append({
                "name": field,
                "sql_name": _sql_name(field),
                "sql_type": sql_type,
                "declared_type": spec.get("type"),
                "kind": kind,
                "unit": spec.get("canonical_unit") or spec.get("unit"),
                "nullable": not is_key,
                "primary_key": is_key,
                "declared_bounds": {"min": spec.get("min_allowed"),
                                    "max": spec.get("max_allowed")},
                "check_constraints": checks,
                "description": spec.get("description"),
            })
        sql_table = _sql_name(tname)
        lines = ["CREATE TABLE \"%s\" (" % sql_table]
        defs = []
        for col in cols:
            parts = ["  \"%s\" %s" % (col["sql_name"], col["sql_type"])]
            if not col["nullable"]:
                parts.append("NOT NULL")
            for chk in col["check_constraints"]:
                parts.append("CHECK (%s)" % chk)
            defs.append(" ".join(parts))
        if key_cols:
            defs.append("  PRIMARY KEY (%s)"
                        % ", ".join('"%s"' % k for k in key_cols))
        lines.append(",\n".join(defs))
        lines.append(");")
        tables.append({
            "table": tname,
            "sql_name": sql_table,
            "n_rows": len(block.get("included", block.get("cleaned", [])) or []),
            "primary_key": key_cols,
            "columns": cols,
            "ddl": "\n".join(lines),
        })
    return {
        "dialect": "portable ANSI/SQLite subset (no vendor-specific types)",
        "method": ("types and constraints are derived from the case dictionary "
                   "and the cleaning policy; internal provenance keys (_row_id, "
                   "_flags, ...) are not columns"),
        "load_note": ("cleaned_table.json maps one row per record; keep the "
                      "sidecar files for provenance, load only declared columns"),
        "n_tables": len(tables),
        "tables": tables,
    }


# ---------------------------------------------------------------------------
# code / execution record
# ---------------------------------------------------------------------------

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def code_record(result, version="1.0.0"):
    """The scripts, version and phase commands that produced the result."""
    scripts = []
    for name in sorted(os.listdir(HERE)):
        if not name.endswith(".py"):
            continue
        path = os.path.join(HERE, name)
        scripts.append({"path": "scripts/%s" % name,
                        "bytes": os.path.getsize(path),
                        "sha256": _sha256(path)})
    return {
        "skill": {
            "name": "auditable-research-data-cleaning",
            "version": version,
            "entry_point": "scripts/clean.py",
            "language": "Python 3.9+",
            "dependencies": "standard library only",
            "network": False,
            "determinism": "identical input + decisions -> byte-identical result.json",
        },
        "scripts": scripts,
        "phases": [
            {"phase": "inspect", "writes": "stdout only",
             "command": "clean.py inspect --input <input>"},
            {"phase": "prepare", "writes": "work/ + output/ early result",
             "command": "clean.py prepare --input <input> --work <work> --output <output>"},
            {"phase": "finalize", "writes": "output/ with author decisions",
             "command": "clean.py finalize --input <input> --work <work> --output <output>"},
            {"phase": "validate", "writes": "evidence/validation.json (advisory)",
             "command": "clean.py validate --input <input> --work <work> --output <output>"},
            {"phase": "report", "writes": "stdout receipt",
             "command": "clean.py report --output <output>"},
        ],
        "self_checks": ["tests/run_tests.py", "tests/case_shape_matrix.py",
                        "tests/resource_guard.py", "tests/validate_package.py"],
        "change_policy": ("every cleaning action is appended to cleaning_log.json; "
                          "the input is never modified and a raw snapshot is kept"),
    }
