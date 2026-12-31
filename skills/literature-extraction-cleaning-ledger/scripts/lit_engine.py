#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The cleaning/standardisation ledger engine.

Pipeline (rules R01–R27, priorities in ``resources/cleaning-policy.json``):

    discover -> map fields -> parse cells -> normalise units -> normalise
    substances -> build context keys and decision keys -> deduplicate ->
    adjudicate conflicts -> derive severity -> adapt to the case contract

Design guarantees:

* every cleaned value is **re-derived from the raw token**, never read from a
  self-reported "cleaned" column (R01);
* every operation carries ``{rule_id, op, field, raw, result, formula, basis,
  locator}`` (R22) so a second reviewer can replay it;
* a row no rule touched gets an ``unchanged_copy_proof`` whose sha256 is
  recomputable (R23);
* defect severity comes from the published matrix (R24);
* nothing is imputed, nothing is averaged, an unclear token is never guessed.
"""

from __future__ import annotations

import hashlib
import json
import os

import lit_discover
import lit_norm
import lit_policy
import lit_units
import lit_value

MAX_DECIMALS = 12

LOCATOR_ALIASES = ["page", "page_number", "paragraph", "para", "section",
                   "table", "table_id", "figure", "fig", "line",
                   "line_number", "doi", "ref", "reference", "citation",
                   "paper", "paper_id", "study", "location",
                   "\u9875\u7801", "\u6bb5\u843d", "\u56fe\u8868",
                   "\u884c\u53f7", "\u51fa\u5904", "\u6587\u732e"]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _sha256(obj):
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _round(x):
    if x is None or isinstance(x, bool):
        return x
    if isinstance(x, int):
        return x
    v = round(float(x), MAX_DECIMALS)
    if v == 0:
        return 0.0
    if v == int(v) and abs(v) < 1e15:
        return int(v)
    return v


def _blob(value):
    if value is None:
        return "null"
    if isinstance(value, float):
        return repr(_round(value))
    if isinstance(value, list):
        return "[" + ",".join(_blob(v) for v in value) + "]"
    return str(value)


def _num_of(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _locator_of(row, columns):
    loc = {}
    for i, col in enumerate(columns):
        mk = lit_norm.match_key(col)
        for alias in LOCATOR_ALIASES:
            if lit_norm.match_key(alias) == mk:
                ci = min(i, len(row) - 1)
                loc[col] = row[ci]
                break
    return loc


_ISSUE_SEQ = {"n": 0}


def _issue(pol, defect_id, criticality, basis, locator, message, rule_id=None):
    _ISSUE_SEQ["n"] += 1
    sev, defaulted = lit_policy.severity_for(defect_id, criticality, pol)
    return {
        "issue_id": "IS-%04d" % _ISSUE_SEQ["n"],
        "defect_class": defect_id,
        "criticality": criticality,
        "severity": sev,
        "severity_defaulted": defaulted,
        "decision": {
            "scientific_conflict": "manual_review",
            "duplicate_conflict": "manual_review",
            "unit_unsupported": "unit_conversion_unsupported",
            "field_unmapped": "field_unmapped",
            "mapping_ambiguous": "field_mapping_ambiguous",
            "value_unparseable": "unclear",
            "missing_not_marked": "missing_marked",
            "out_of_range": "out_of_range_flagged",
            "encoding_repair_failed": "unclear",
            "contract_gap": "manual_review",
        }.get(defect_id, "manual_review"),
        "basis": basis,
        "locator": locator,
        "message_zh": message,
        "rule_id": rule_id,
        "severity_definition": pol.get("severity_defs", {}).get(sev, ""),
    }


def _op(rule_id, op, rid, field, raw, result, note=None, locator=None, basis=None):
    return {"rule_id": rule_id, "op": op, "row_id": rid, "field": field,
            "raw_value": raw, "result": result, "note": note,
            "basis": basis or {"field": field, "offending_value": raw,
                               "limit": "storage-layer repair, round-trip checked"},
            "locator": locator}


# ---------------------------------------------------------------------------
# long format: one canonical field per metric (规得齐)
# ---------------------------------------------------------------------------

VALUE_ROLES = ("value", "measure", "measurement", "result", "reading", "value_raw")
UNIT_ROLES = ("unit", "units", "unit_raw", "unit_string", "unit_text")


def _column_role(col, case_dict, aliases):
    entry = case_dict.get(col) if isinstance(case_dict, dict) else None
    if isinstance(entry, dict) and str(entry.get("role", "")).lower() in aliases:
        return True
    mk = lit_norm.match_key(col)
    return any(lit_norm.match_key(a) == mk for a in aliases)


def _metric_field_name(metric, unit):
    base = lit_norm.slug(metric) or "unattributed"
    tok = lit_norm._unit_token(unit)
    return "%s_%s" % (base, tok) if tok else base


def is_metric_column(col, case_dict, policy, sub_cols):
    """A column whose values are measurements (eligible for conflict adjudication)."""
    entry = case_dict.get(col) if isinstance(case_dict, dict) else None
    role = str(entry.get("role", "")).lower() if isinstance(entry, dict) else ""
    if role in ("value", "metric", "measure"):
        return True
    if role in ("row_identity", "primary_key", "key", "context", "unit", "substance"):
        return False
    if col in sub_cols:
        return False
    mk = lit_norm.match_key(col)
    for alias in LOCATOR_ALIASES:
        if lit_norm.match_key(alias) == mk:
            return False
    for name in policy.get("non_metric_field_names", []):
        if lit_norm.match_key(name) == mk:
            return False
    return True


def detect_long_format(columns, case_dict, sub_cols, policy):
    """A long table = one analyte column + one value column (+ optional unit)."""
    value_cols = [c for c in columns if _column_role(c, case_dict, VALUE_ROLES)]
    unit_cols = [c for c in columns if _column_role(c, case_dict, UNIT_ROLES)]
    if not sub_cols or not value_cols:
        return None
    return {"value_cols": value_cols, "unit_cols": unit_cols,
            "substance_cols": sub_cols}


def resolve_metric_units(case, case_dict, policy, metric_units):
    """Canonical unit per metric: case map > case dictionary > policy synonyms."""
    out = dict(metric_units or {})
    if isinstance(case_dict, dict):
        for spec in case_dict.values():
            if isinstance(spec, dict) and spec.get("metric") and spec.get("canonical_unit"):
                out.setdefault(str(spec["metric"]), spec["canonical_unit"])
    for sy in policy.get("field_synonyms", []):
        if sy.get("canonical_unit"):
            out.setdefault(sy["canonical"], sy["canonical_unit"])
            if sy.get("metric"):
                out.setdefault(sy["metric"], sy["canonical_unit"])
    return out


def split_long_format(tables, case_dict, policy, metric_units, disclosures):
    """Return (expanded_tables, augmented_case_dict, long_format_flag)."""
    augmented = dict(case_dict) if isinstance(case_dict, dict) else {}
    expanded = []
    used = False
    for t in tables:
        columns = t["columns"]
        sub_cols = [c for c in columns
                    if lit_norm.role_of(c, policy, case_dict) == "substance"]
        layout = detect_long_format(columns, case_dict, sub_cols, policy)
        if not layout:
            expanded.append(t)
            continue
        used = True
        value_col = layout["value_cols"][0]
        unit_col = layout["unit_cols"][0] if layout["unit_cols"] else None
        sub_col = layout["substance_cols"][0]
        # the analyte column stays so the analyte stays traceable per row
        meta_cols = [c for c in columns if c not in (value_col, unit_col)]
        buckets = {}
        for row in t["rows"]:
            ci = {c: i for i, c in enumerate(columns)}
            raw_sub = str(row[ci[sub_col]]) if sub_col in ci else ""
            info = lit_norm.canonical_substance(raw_sub, policy)
            metric = info["canonical"] or "unattributed"
            raw_unit = str(row[ci[unit_col]]) if unit_col else ""
            declared_unit = metric_units.get(metric)
            eff_unit = declared_unit or raw_unit or None
            if eff_unit is None:
                disclosures.append({
                    "kind": "canonical_unit_unavailable", "decision": "not_reported",
                    "subject": {"table": t["name"], "metric": metric},
                    "reason": "该指标没有声明 canonical unit，列名不带单位，原单位保留在行上",
                    "rule_id": "R11"})
            field = _metric_field_name(metric, eff_unit)
            key = field
            bucket = buckets.setdefault(key, {
                "source": t["source"], "name": "%s::%s" % (t["name"], field),
                "format": (t.get("format") or "") + "+long",
                "columns": meta_cols + [field],
                "rows": [], "faults": list(t.get("faults", [])),
                "notes": list(t.get("notes", [])) + [
                    "long-format: metric=%s metric_field=%s source_columns=%s"
                    % (metric, field, [value_col, sub_col, unit_col])],
            })
            unit_text = str(row[ci[unit_col]]).strip() if unit_col else ""
            cell_text = (str(row[ci[value_col]]) if value_col in ci else "").strip()
            if unit_text:
                cell_text = (cell_text + " " + unit_text).strip()
            bucket["rows"].append([str(row[ci[c]]) if c in ci else ""
                                   for c in meta_cols] + [cell_text])
            if eff_unit and field not in augmented:
                augmented[field] = {"type": "number", "unit": eff_unit,
                                    "canonical_unit": eff_unit, "metric": metric}
        for key in sorted(buckets):
            expanded.append(buckets[key])
    return expanded, augmented, used


def _context_key(fields, required):
    # Labels may use aliases, but values identify experiments. In particular
    # punctuation and minus signs are not slug separators in scientific data.
    if not fields or any(key not in fields for key in required):
        return ''
    def encode(value):
        return value.replace('%', '%25').replace('|', '%7C').replace('=', '%3D')
    if any(value.strip().casefold() in ('', 'na', 'n/a', 'null', 'unknown', '未报告', '-', '—')
           for value in fields.values()):
        return ''
    return '|'.join(encode(key)+'='+encode(value) for key, value in sorted(fields.items()))


def pivot_wide(all_rows, long_format, metrics=None):
    """Combine complementary metrics, never select a winner of a conflict."""
    if not long_format or not all_rows:
        return None
    groups = {}
    for index, row in enumerate(all_rows):
        context = row.get('_context_key')
        key = (0, context) if context else (1, index)
        groups.setdefault(key, []).append(row)
    partitions = []
    for key, rows in sorted(groups.items()):
        seen = {}
        ambiguous = False
        for row in rows:
            for name in (metrics or set()).intersection(row):
                fingerprint = _blob([row[name], row['_units'].get(name), row['_kinds'].get(name)])
                if name in seen and (seen[name] != fingerprint or row[name] is None or row['_flags'].get(name)):
                    ambiguous = True
                seen[name] = fingerprint
        if ambiguous:
            partitions.extend([row] for row in rows)
        else:
            partitions.append(rows)
    wide = []
    for members in partitions:
        members = sorted(members, key=lambda r: (r["_table"], r["_source_row"]))
        keeper = members[0]
        row = {k: v for k, v in keeper.items() if not k.startswith("_")}
        row["_row_id"] = keeper["_row_id"]
        row["_table"] = keeper["_table"]
        row["_source"] = keeper["_source"]
        row["_source_row"] = keeper["_source_row"]
        row["_context_key"] = keeper["_context_key"] or None
        row["_locator"] = keeper["_locator"]
        row["_merged_from"] = [m["_row_id"] for m in members]
        row["_merged_tables"] = sorted({m["_table"] for m in members})
        merged_units, merged_kinds, merged_flags = {}, {}, {}
        merged_prov, unchanged = {}, []
        for m in members:
            for k in m.get("_units", {}):
                merged_units.setdefault(k, m["_units"][k])
            for k in m.get("_kinds", {}):
                merged_kinds.setdefault(k, m["_kinds"][k])
            for k in m.get("_flags", {}):
                merged_flags.setdefault(k, m["_flags"][k])
            for k, v in (m.get("_provenance") or {}).items():
                merged_prov.setdefault(k, v)
            if "_unchanged_copy_proof" in m:
                unchanged.append({"row_id": m["_row_id"], "field": "*",
                                  "sha256": m["_unchanged_copy_proof"]
                                  ["sha256_of_canonical_raw_row"],
                                  "changed": False})
        # row-level (non-metric) values come from the keeper
        for m in members:
            for canon, val in m.items():
                if canon.startswith("_"):
                    continue
                if canon in row and _blob(row[canon]) != _blob(val) and \
                        m is not keeper:
                    continue
                if canon not in row:
                    row[canon] = val
        row["_units"] = merged_units
        row["_kinds"] = merged_kinds
        row["_flags"] = merged_flags
        if merged_prov:
            row["_provenance"] = merged_prov
        row["_changed"] = any(m.get("_changed") for m in members)
        if not row["_changed"]:
            row["_unchanged_copy_proof"] = {
                "row_id": keeper["_row_id"], "changed": False, "rule_id": "R23",
                "merged_proofs": unchanged,
            }
        else:
            row.pop("_unchanged_copy_proof", None)
        wide.append(row)
    # a fixed schema: every wide row carries the union of metric/non-metric
    # columns, with None where the row has no value (blank, never fabricated)
    union = set()
    for row in wide:
        union.update(k for k in row if not k.startswith("_"))
    for row in wide:
        for key in sorted(union):
            row.setdefault(key, None)
    return wide


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------

def run(input_dir, decisions=None, policy_path=None):
    _ISSUE_SEQ["n"] = 0
    decisions = decisions or {}
    pol = lit_policy.load_policy(policy_path)
    info = lit_discover.load_inputs(input_dir)
    case = info["case"]
    notes = list(info["notes"])
    contract, contract_form, contract_ptr = lit_discover.discover_contract(
        case, info["task_md"])
    case_dict, dict_ptr = lit_discover.discover_dictionary(case)
    unit_rules, numeric_regions, ur_ptr = lit_discover.discover_unit_rules(case, pol)
    pol = lit_policy.with_case_rules(pol, unit_rules)
    qc_rules, qc_ptr = lit_discover.discover_qc_rules(case)
    workorder, wo_ptr = lit_discover.discover_workorder(case)
    identity_fields, id_ptr = lit_discover.discover_identity(case, pol)
    context_declared, cx_ptr = lit_discover.discover_context_fields(case, pol)
    tables, tnotes = lit_discover.discover_tables(case, info["input_dir"], info["files"])
    notes.extend(tnotes)
    metric_units_raw, mu_ptr = lit_discover.discover_metric_units(case)
    metric_units = resolve_metric_units(case, case_dict, pol, metric_units_raw)
    unit_disclosures = []
    orig_tables = tables
    tables, case_dict, long_format = split_long_format(
        tables, case_dict, pol, metric_units, unit_disclosures)
    if long_format:
        notes.append("long_format: one canonical field per metric")
    for key in ("row_identity", "context_fields"):
        if key in decisions and decisions[key]:
            if key == "row_identity":
                pol["_declared_row_identity"] = decisions[key]
            else:
                pol["_declared_context_fields"] = list(decisions[key])
    if decisions.get("unit_targets"):
        override_units = dict(decisions["unit_targets"])
    else:
        override_units = {}
    thresholds = pol.get("thresholds", {})
    cid = lit_discover.case_id(case)

    # ------------------------------------------------------------ field map
    field_map, unmapped, issues = {}, [], []
    metric_canonical = set()
    noncontent_canonical = set()
    for t in tables:
        used = {}
        substance_probe = [c for c in t["columns"]
                           if lit_norm.role_of(c, pol, case_dict) == "substance"]
        for col in t["columns"]:
            fm = lit_norm.canonical_field(col, pol, case_dict)
            entry = case_dict.get(col) if isinstance(case_dict, dict) else None
            spec = entry if isinstance(entry, dict) else {}
            if fm["type"] is None:
                fm["type"] = spec.get("type")
            if not fm["unit"]:
                fm["unit"] = spec.get("unit")
            if fm["decision"] == "field_unmapped":
                unmapped.append({"table": t["name"], "column": col,
                                 "kept_name": fm["canonical"], "basis": fm["basis"]})
                issues.append(_issue(
                    pol, "field_unmapped", "standard",
                    {"field": col,
                     "offending_value": fm["basis"].get("matched_synonym_key"),
                     "limit": "policy field-synonym table"},
                    {"table": t["name"], "column": col},
                    "列名 %r 未命中字段同义词表；保留原始名的忠实改写 %r，不猜字段含义。"
                    % (col, fm["canonical"]), rule_id="R05"))
            elif fm["decision"] == "mapping_ambiguous":
                issues.append(_issue(
                    pol, "mapping_ambiguous", "standard",
                    {"field": col, "offending_value": fm["candidates"],
                     "limit": "one canonical field per raw column"},
                    {"table": t["name"], "column": col},
                    "列名 %r 同时命中多个 canonical 字段 %s；未自动选择。"
                    % (col, fm["candidates"]), rule_id="R04"))
            if fm["canonical"] in used:
                fm["decision"] = "mapping_ambiguous"
                fm["candidates"] = [used[fm["canonical"]], col]
                issues.append(_issue(
                    pol, "mapping_ambiguous", "standard",
                    {"field": col, "offending_value": [used[fm["canonical"]], col],
                     "limit": "one column per canonical field"},
                    {"table": t["name"], "column": col},
                    "列 %r 与列 %r 都映射到 %r；两列都保留并交人工确认。"
                    % (col, used[fm["canonical"]], fm["canonical"]), rule_id="R04"))
            else:
                used[fm["canonical"]] = col
            fm["is_metric"] = is_metric_column(col, case_dict, pol, substance_probe)
            role = lit_norm.role_of(col, pol, case_dict)
            mk = lit_norm.match_key(col)
            is_locator = any(lit_norm.match_key(a) == mk for a in LOCATOR_ALIASES)
            if role == "row_identity" or is_locator:
                fm["is_identity_or_locator"] = True
                noncontent_canonical.add(fm["canonical"])
            else:
                fm["is_identity_or_locator"] = False
            field_map[(t["name"], col)] = fm

    # ---------------------------------------------------------------- rows
    all_rows, keyed_rows, ops, unit_conversions = [], [], [], []
    made_manual, unchanged_proofs, raw_snapshot = [], [], []
    field_counts, out_of_range_hits = {}, []
    _analyte_basis = {}

    for t in tables:
        columns = t["columns"]
        ctx_cols = lit_norm.context_columns(columns, pol, case_dict)
        sub_cols = lit_norm.substance_columns(columns, pol, case_dict)
        id_cols = lit_norm.row_id_candidates(columns, pol, case_dict)
        if "::" not in t["name"]:
            raw_snapshot.append({
                "table": t["name"], "source": t["source"],
                "format": t.get("format"), "columns": t["columns"],
                "row_count": len(t["rows"]),
                "storage_faults": t.get("faults", []),
                "notes": t.get("notes", []),
                "rows": t["rows"],
            })
        for ridx, row in enumerate(t["rows"]):
            row_id, id_source = None, "generated"
            for col in id_cols:
                if col in columns:
                    ci = columns.index(col)
                    if ci < len(row) and str(row[ci]).strip():
                        row_id, id_source = str(row[ci]).strip(), "declared"
                        break
            if row_id is None:
                row_id = "%s:R%04d" % (t["name"], ridx + 1)
            rid = "%s#%s" % (t["name"], row_id)
            locator = _locator_of(row, columns)
            locator.update({"table": t["name"], "source": t["source"],
                            "source_row": ridx + 1})
            ctx = {}
            for col in ctx_cols:
                if col in columns:
                    ci = columns.index(col)
                    ctx[col] = str(row[ci]).strip() if ci < len(row) else ""
            ctx_display = _context_key(ctx, pol.get('_declared_context_fields') or [])
            sub_raw = None
            for col in sub_cols:
                if col in columns:
                    ci = columns.index(col)
                    if ci < len(row) and str(row[ci]).strip():
                        sub_raw = str(row[ci]).strip()
                        break
            if sub_raw:
                sub_info = lit_norm.canonical_substance(sub_raw, pol)
            else:
                sub_info = {"canonical": None, "decision": "not_reported",
                            "basis": {"field": "substance",
                                      "note": "case carries no analyte column"}}
            substance = sub_info["canonical"] or ""
            values, raws, units, kinds, flags, prov, cens = {}, {}, {}, {}, {}, {}, {}
            norm_units = {}
            changed = False
            raw_map = {}
            for col in columns:
                ci = columns.index(col)
                raw_cell = row[ci] if ci < len(row) else ""
                fm = field_map[(t["name"], col)]
                canon = fm["canonical"]
                spec = dict(case_dict.get(col) or {}) if isinstance(case_dict, dict) else {}
                spec.setdefault("type", fm["type"])
                spec.setdefault("unit", fm["unit"])
                if fm.get("unit"):
                    spec.setdefault("canonical_unit", fm["unit"])
                target_unit = override_units.get(canon) or spec.get("canonical_unit") \
                    or fm.get("unit")
                raw_map[canon] = raw_cell
                cell = lit_value.parse_cell(raw_cell, spec, pol)
                value, conf, kind, fl = _normalise_cell(
                    cell, canon, spec, target_unit, pol, thresholds, rid, locator)
                if cell.get("notes"):
                    conf.insert(0, _op("R02", "storage_repair", rid, canon,
                                       raw_cell, cell.get("value"),
                                       note=" ".join(cell["notes"]),
                                       locator=locator))
                if kind == "unclear_number":
                    issues.append(_issue(
                        pol, "value_unparseable", "standard",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": "declared decimal separator"},
                        locator,
                        "数值 %r 的小数分隔符有歧义，候选读法 %s；未猜测，交人工确认。"
                        % (raw_cell, cell.get("candidates")), rule_id="R10"))
                elif kind == "unparseable":
                    issues.append(_issue(
                        pol, "value_unparseable", "standard",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": spec.get("type")},
                        locator,
                        "字段 %r 声明为 %r，但 %r 无法解析；原值保留、值留空。"
                        % (canon, spec.get("type"), raw_cell), rule_id="R06"))
                elif kind == "invalid_sentinel":
                    issues.append(_issue(
                        pol, "missing_not_marked", "standard",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": "declared invalid_sentinels or default sentinel set"},
                        locator,
                        "%r 是缺失哨兵值，标记为 invalid_sentinel 而非真 0。" % raw_cell,
                        rule_id="R07"))
                if "below_declared_min" in fl or "above_declared_max" in fl:
                    issues.append(_issue(
                        pol, "out_of_range", "standard",
                        {"field": canon, "offending_value": value,
                         "limit": {"min": spec.get("min_allowed"),
                                   "max": spec.get("max_allowed")}},
                        locator,
                        "%r 超出字典声明范围；仅标记并保留原值。" % canon, rule_id="R21"))
                    out_of_range_hits.append({"row_id": rid, "field": canon,
                                              "value": value,
                                              "flags": [f for f in fl
                                                        if "declared" in f]})
                if "unit_conversion_unsupported" in fl:
                    issues.append(_issue(
                        pol, "unit_unsupported", "critical",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": "canonical_unit %r" % target_unit},
                        locator,
                        "%r 的单位无法换算到目标单位；原值与单位保留，未猜换算。" % canon,
                        rule_id="R14"))
                if "unknown_category" in fl:
                    issues.append(_issue(
                        pol, "mapping_ambiguous", "standard",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": "allowed value set"},
                        locator,
                        "%r 的取值 %r 不在声明的允许值集合内；未硬塞。" % (canon, raw_cell),
                        rule_id="R15"))
                if any(f.endswith("_ambiguous") and f.startswith("day_month")
                       for f in fl):
                    issues.append(_issue(
                        pol, "mapping_ambiguous", "standard",
                        {"field": canon, "offending_value": raw_cell,
                         "limit": "ISO-8601 day/month order"},
                        locator,
                        "日期 %r 的日月顺序有歧义；按 ISO 读法记录并交人工确认。"
                        % raw_cell, rule_id="R10"))
                if fm.get("is_metric"):
                    metric_canonical.add(canon)
                values[canon] = value
                raws[canon] = raw_cell
                units[canon] = cell.get("unit") or target_unit
                nu = units[canon]
                if target_unit and any(op.get('rule_id') == 'R13' for op in conf):
                    # Values have already been converted. Report their target,
                    # not the raw unit preserved in the source and operation log.
                    units[canon] = nu = target_unit
                norm_units[canon] = nu
                kinds[canon] = kind
                flags[canon] = fl
                prov[canon] = conf
                ops.extend(conf)
                for c in conf:
                    if c.get("rule_id") == "R13":
                        unit_conversions.append({
                            "row_id": rid, "field": canon, "raw_value": raw_cell,
                            "from_unit": c.get("from_unit"), "to_unit": c.get("to_unit"),
                            "factor": c.get("factor"), "offset": c.get("offset"),
                            "formula": c.get("formula"), "exact": c.get("exact"),
                            "result": c.get("result"), "component": c.get("component"),
                            "rule_id": "R13", "locator": locator,
                        })
                if conf:
                    changed = True
                fc = field_counts.setdefault("%s:%s" % (t["name"], canon), {
                    "field": canon, "table": t["name"], "n_rows": 0,
                    "n_present": 0, "n_missing": 0, "n_not_detected": 0,
                    "n_invalid_sentinel": 0, "n_censored": 0, "n_range": 0,
                    "n_unparseable": 0, "n_out_of_range": 0,
                    "n_unit_converted": 0, "n_unchanged": 0, "n_unclear": 0})
                fc["n_rows"] += 1
                if kind in ("number", "text", "boolean", "datetime"):
                    fc["n_present"] += 1
                elif kind in ("range", "pm"):
                    fc["n_present"] += 1
                    if kind == "range":
                        fc["n_range"] += 1
                    else:
                        fc["n_censored"] += 1
                elif kind == "missing":
                    fc["n_missing"] += 1
                elif kind == "not_detected":
                    fc["n_not_detected"] += 1
                elif kind == "invalid_sentinel":
                    fc["n_invalid_sentinel"] += 1
                elif kind in ("below_lod", "over_range"):
                    fc["n_censored"] += 1
                elif kind in ("unparseable", "unclear_number"):
                    fc["n_unparseable"] += 1
                    if kind == "unclear_number":
                        fc["n_unclear"] += 1
                if "below_declared_min" in fl or "above_declared_max" in fl:
                    fc["n_out_of_range"] += 1
                if any(c.get("rule_id") == "R13" for c in conf):
                    fc["n_unit_converted"] += 1
                if not conf:
                    fc["n_unchanged"] += 1
                if kind in ("unclear_number", "unparseable"):
                    made_manual.append({
                        "kind": "unclear_value", "row_id": rid, "field": canon,
                        "raw": raw_cell,
                        "reason": "数值无法确定唯一读法；原值保留、值留空",
                        "rule_id": "R10" if kind == "unclear_number" else "R06",
                        "decision": "unclear",
                    })
                if "unit_conversion_unsupported" in fl:
                    made_manual.append({
                        "kind": "unit_conversion_unsupported", "row_id": rid,
                        "field": canon, "raw": raw_cell,
                        "reason": "单位未知或维度不匹配；保留原值，未猜换算",
                        "rule_id": "R14", "decision": "unit_conversion_unsupported",
                    })
                if "unknown_category" in fl:
                    made_manual.append({
                        "kind": "unknown_category", "row_id": rid, "field": canon,
                        "raw": raw_cell, "reason": "取值不在声明的允许值集合内",
                        "rule_id": "R15", "decision": "manual_review",
                    })
            if sub_info.get("not_merged_with"):
                key = substance or sub_raw or "?"
                item = _analyte_basis.setdefault(key, {
                    "kind": "analyte_basis_not_merged", "row_id": rid,
                    "field": "substance", "value": sub_raw,
                    "canonical_substance": substance,
                    "not_merged_with": [], "rows": [],
                    "not_merged_reason": [],
                    "rule_id": "R16", "decision": "manual_review",
                    "note": "分析基准不同（如 nitrate 与 nitrate-N）不得合并；只标注不合并",
                })
                for other, reason in zip(sub_info["not_merged_with"],
                                         sub_info.get("not_merged_reason") or
                                         [""] * len(sub_info["not_merged_with"])):
                    if other not in item["not_merged_with"]:
                        item["not_merged_with"].append(other)
                    if reason and reason not in item["not_merged_reason"]:
                        item["not_merged_reason"].append(reason)
                item["rows"].append(rid)
                item["reason"] = "; ".join(item["not_merged_reason"])
            row_obj = {
                "_row_id": row_id, "_table": t["name"], "_source": t["source"],
                "_source_row": ridx + 1, "_row_identity_source": id_source,
                "_context_key": ctx_display or None,
                "_substance": substance or None,
                "_changed": changed, "_locator": locator,
                "_kinds": kinds, "_units": units, "_flags": flags,
                "_raw": raws,
            }
            if changed:
                row_obj["_provenance"] = {k: v for k, v in prov.items() if v}
            for canon, k in kinds.items():
                if k in ("range", "pm", "below_lod", "over_range"):
                    b = values.get(canon)
                    cens.setdefault(canon, {"kind": k, "raw": raws.get(canon),
                                            "bounds": (b if k in ("range", "pm") else None),
                                            "unit": units.get(canon)})
            if cens:
                row_obj["_bounds_or_interval"] = cens
            row_obj.update(values)
            if not changed:
                proof = _unchanged_proof(t, row_id, ridx + 1, raw_map)
                row_obj["_unchanged_copy_proof"] = proof
                unchanged_proofs.append(proof)
            all_rows.append(row_obj)
            content = {k: v for k, v in values.items()
                       if k not in noncontent_canonical}
            content_units = {k: norm_units.get(k, v)
                             for k, v in units.items()
                             if k not in noncontent_canonical}
            keyed_rows.append({"rid": rid, "row": row_obj, "table": t["name"],
                               "context_key": ctx_display, "substance": substance,
                               "sub_info": sub_info, "values": values,
                               "raw": raws, "locator": locator,
                               "units": units, "content": content,
                               "content_units": content_units})

    wide_rows = pivot_wide(all_rows, long_format, metric_canonical)

    # ----------------------------------------------- duplicates and conflicts
    duplicates, dup_issues, dup_manual = _detect_duplicates(
        keyed_rows, pol, thresholds, decisions.get("duplicate_keep",
                                                   "first_occurrence"),
        metric_canonical)
    issues.extend(dup_issues)
    made_manual.extend(_filter_covered_candidates(
        list(dup_manual) + list(duplicates.get("manual_review") or []), duplicates))
    for g in duplicates.get("record_groups", []):
        ops.append({"rule_id": "R19", "op": "deduplicate_group",
                    "row_id": g["rows"][0], "field": "*", "raw_value": None,
                    "result": g["group_id"],
                    "note": "keeper=%s rows=%d" % (g["keeper"], len(g["rows"])),
                    "basis": g["basis"], "locator": None})

    made_manual = _dedupe_manual(list(made_manual) +
                                 [dict(v, rows_count=len(v["rows"]))
                                  for v in _analyte_basis.values()])

    # -------------------------------------------------- unmapped / not reported
    table_columns = {c for t in tables for c in t["columns"]}
    not_reported = []
    if isinstance(case_dict, dict):
        for declared in case_dict:
            if declared not in table_columns:
                not_reported.append({"declared_field": declared,
                                     "reason": "字典声明但表中没有该列",
                                     "decision": "not_reported", "rule_id": "R05"})
    for u in unmapped:
        made_manual.append({"kind": "unmapped_field", "row_id": None,
                            "field": u["column"], "table": u["table"],
                            "kept_name": u["kept_name"],
                            "reason": "字段未命中同义词表；保留原始名，未猜语义",
                            "rule_id": "R05", "decision": "field_unmapped"})
    unmapped_ratio = len(unmapped) / max(1, sum(len(t["columns"]) for t in tables))
    if unmapped and unmapped_ratio >= thresholds.get("unmapped_field_ratio_warn", 0.5):
        notes.append("unmapped_field_ratio=%.2f" % unmapped_ratio)

    # ------------------------------------------------------------- severity
    for it in issues:
        if not it.get("severity"):
            sev, defaulted = lit_policy.severity_for(
                it["defect_class"], it.get("criticality", "standard"), pol)
            it.update(severity=sev, severity_defaulted=defaulted)
    severity_counts = {}
    for it in issues:
        severity_counts[it["severity"]] = severity_counts.get(it["severity"], 0) + 1
    finding_index = sum(lit_policy.severity_weight(it["severity"], pol)
                        for it in issues)

    # ------------------------------------------------------------- aggregates
    coverage = {
        "fields_total": len(field_map),
        "fields_mapped": sum(1 for fm in field_map.values() if fm["decision"] == "ok"),
        "unmapped_fields": len(unmapped),
        "not_reported_fields": len(not_reported),
        "rows_total": len(all_rows),
        "rows_changed": sum(1 for r in all_rows if r["_changed"]),
        "rows_unchanged": len(unchanged_proofs),
        "unit_conversions": len(unit_conversions),
        "duplicate_record_groups": len(duplicates["record_groups"]),
        "scientific_conflicts": sum(1 for m in made_manual
                                    if m["kind"] == "scientific_conflict"),
        "manual_review_items": len(made_manual),
    }
    unmapped_ratio_val = coverage["unmapped_fields"] / max(1, coverage["fields_total"])
    coverage["unmapped_field_ratio"] = round(unmapped_ratio_val, 6)

    uncertainties = _uncertainties(made_manual, unmapped, not_reported, issues,
                                  duplicates, numeric_regions)
    for d in unit_disclosures:
        uncertainties.append({"kind": d["kind"], "decision": d["decision"],
                              "subject": d["subject"], "reason": d["reason"],
                              "rule_id": d["rule_id"]})

    blocks = {
        "case_id": cid,
        "cleaned_table": wide_rows if wide_rows else all_rows,
        "standardized_records": all_rows,
        "cleaned_records_long": all_rows,
        "simplified_records": _simplified(wide_rows if wide_rows else all_rows),
        "cleaned_table_wide": wide_rows or all_rows,
        "field_report": sorted(field_counts.values(),
                               key=lambda d: (d["table"], d["field"])),
        "cleaning_log": ops,
        "unit_conversions": unit_conversions,
        "duplicates": duplicates,
        "duplicate_record_groups": duplicates["record_groups"],
        "duplicate_experiments": duplicates["experiment_candidates"],
        "scientific_conflicts": [m for m in made_manual
                                 if m["kind"] == "scientific_conflict"],
        "issues": issues,
        "manual_review": made_manual,
        "review_queue": made_manual,
        "provenance": [o for o in ops if o.get("op") != "deduplicate_group"],
        "unchanged_copy_proofs": unchanged_proofs,
        "unmapped_fields": unmapped,
        "not_reported": not_reported,
        "field_map": [{"table": k[0], "column": k[1], "canonical": v["canonical"],
                       "unit": v["unit"], "type": v["type"], "source": v["source"],
                       "decision": v["decision"], "basis": v["basis"]}
                      for k, v in sorted(field_map.items())],
        "storage_faults": [{"table": t["name"], "source": t["source"],
                            "faults": t.get("faults", [])} for t in tables
                           if t.get("faults")],
        "coverage": coverage,
        "severity_counts": severity_counts,
        "severity_weights": pol.get("severity_weights", {}),
        "finding_index": finding_index,
    }
    evidence = {
        "inventory": {
            "input_dir": _public_path(info["input_dir"]),
            "case_path": os.path.basename(info["case_path"] or "") or None,
            "tables": [{"name": t["name"], "source": t["source"],
                        "format": t.get("format"), "columns": t["columns"],
                        "rows": len(t["rows"]),
                        "storage_faults": t.get("faults", []),
                        "notes": t.get("notes", [])} for t in tables],
            "pointers": {"dictionary": dict_ptr, "unit_rules": ur_ptr,
                         "qc_rules": qc_ptr, "workorder": wo_ptr,
                         "output_contract": contract_ptr, "row_identity": id_ptr,
                         "context_fields": cx_ptr},
            "numeric_regions": numeric_regions,
            "qc_rules": qc_rules,
            "workorder": workorder,
            "case_id_source": "case.json" if cid else "generated",
            "notes": notes,
        },
        "locators": [r["_locator"] for r in all_rows],
        "formulas": [{"row_id": c["row_id"], "field": c["field"],
                      "formula": c["formula"], "from_unit": c["from_unit"],
                      "to_unit": c["to_unit"], "factor": c["factor"],
                      "exact": c["exact"]} for c in unit_conversions],
        "source_locator_fields": sorted({k for r in all_rows
                                         for k in (r["_locator"] or {})
                                         if k not in ("table", "source", "source_row")}),
        "uncertainties": uncertainties,
        "not_reported": not_reported,
        "unmapped_fields": unmapped,
        "severity_counts": severity_counts,
        "severity_weights": pol.get("severity_weights", {}),
        "finding_index": finding_index,
        "issue_counts_by_defect": {d: sum(1 for i in issues
                                          if i["defect_class"] == d)
                                  for d in sorted({i["defect_class"]
                                                   for i in issues})},
        "issues_summary": [{"issue_id": i["issue_id"],
                            "defect_class": i["defect_class"],
                            "severity": i["severity"],
                            "decision": i["decision"],
                            "field": (i.get("basis") or {}).get("field"),
                            "rule_id": i["rule_id"]} for i in issues],
        "contract_conformance": None,
    }
    blocks["evidence"] = evidence
    blocks["uncertainties"] = uncertainties

    narrative = _narrative(coverage, duplicates, made_manual, unmapped)
    blocks["notes"] = narrative
    blocks["summary"] = narrative

    # ------------------------------------------------------------ adaptation
    declared_fields = list(contract.keys()) if isinstance(contract, dict) else []
    result, missing, best_effort, extras = _adapt(
        pol, cid, contract, declared_fields, blocks, narrative, coverage)

    if not tables:
        # an unreadable but present case.json is a disclosure, not a failure
        status = "partial" if info.get("case_path") else "failed"
        status_reason = ("NO_TABLES：未定位到任何数据表；"
                         + ("case.json 存在但不可解析。" if info.get("case_path")
                            else "输入目录中没有 case.json。"))
    elif missing:
        status = "partial"
        status_reason = "UNMAPPED_REQUIRED_FIELD:" + ",".join(missing)
    else:
        status = "complete"
        status_reason = "全部契约字段均可由本次运行推导。"
    run_status = {"complete": "success", "partial": "partial",
                  "unable_to_determine": "partial", "failed": "failed"}[status]
    result["status"] = status
    if "run_status" in result:
        result["run_status"] = run_status
    result["contract_conformance"] = {
        "form": contract_form, "pointer": contract_ptr,
        "declared_fields": declared_fields, "extended_fields": extras,
        "missing": missing, "best_effort": best_effort, "status_reason": status_reason,
    }
    if contract_form == "fallback":
        result["status_reason"] = status_reason

    artefacts = {
        "result.json": result,
        "cleaned_table.json": wide_rows if wide_rows else all_rows,
        "cleaned_records_long.json": all_rows,
        "cleaned_table_simplified.json": blocks["simplified_records"],
        "field_report.json": blocks["field_report"],
        "cleaning_log.json": ops,
        "unit_conversions.json": unit_conversions,
        "duplicates.json": duplicates,
        "manual_review.json": made_manual,
        "issues.json": issues,
        "unmapped_fields.json": unmapped,
        "contract_mapping.json": result["contract_conformance"],
        "evidence/inventory.json": evidence["inventory"],
        "evidence/raw_snapshot.json": raw_snapshot,
        "evidence/field_map.json": blocks["field_map"],
        "evidence/provenance.json": blocks["provenance"],
        "evidence/unchanged_copy_proofs.json": unchanged_proofs,
        "evidence/uncertainties.json": uncertainties,
        "REPORT.md": _report_md(cid, status, status_reason, coverage,
                                severity_counts, field_counts, duplicates,
                                made_manual, unit_conversions),
        "EVIDENCE_BRIEF.md": _brief_md(info, tables, unmapped, not_reported,
                                       made_manual, issues, contract, status_reason),
    }
    artefacts["MANIFEST.json"] = {
        "policy_version": pol.get("policy_version"),
        "files": {k: {"sha256": _sha256(v),
                      "bytes": len(json.dumps(v, ensure_ascii=False).encode("utf-8"))}
                  for k, v in sorted(artefacts.items())},
        "determinism": "same input + same decisions => byte-identical result.json",
    }
    return {"result": result, "artefacts": artefacts, "policy": pol,
            "field_map": field_map, "tables": tables, "rows": all_rows,
            "duplicates": duplicates, "issues": issues, "manual_review": made_manual,
            "unmapped": unmapped, "not_reported": not_reported,
            "unit_conversions": unit_conversions, "ops": ops,
            "coverage": coverage, "severity_counts": severity_counts,
            "finding_index": finding_index, "notes": notes,
            "status": status, "status_reason": status_reason,
            "contract": contract, "contract_form": contract_form,
            "contract_conformance": result["contract_conformance"],
            "case_id": cid,
            "kpis": {"rows": len(all_rows), "fields": len(field_counts),
                     "ops": len(ops), "conversions": len(unit_conversions),
                     "issues": len(issues), "manual_review": len(made_manual),
                     "unchanged_proofs": len(unchanged_proofs),
                     "severity_counts": severity_counts,
                     "finding_index": finding_index}}


# ---------------------------------------------------------------------------
# cell normalisation
# ---------------------------------------------------------------------------

def _normalise_cell(cell, canon, spec, target_unit, pol, thresholds, rid, locator):
    """Return ``(value, ops, kind, flags)``; value is None when undecidable."""
    conf = []
    kind = cell["kind"]
    flags = list(cell.get("flags") or [])
    target = target_unit
    value = None

    def unit_op(op_name, rule_id, extra):
        base = {"rule_id": rule_id, "op": op_name, "field": canon,
                "raw_value": cell["raw"], "raw_unit": cell.get("unit"),
                "from_unit": cell.get("unit"), "to_unit": target,
                "result": extra.get("result"), "factor": extra.get("factor"),
                "offset": extra.get("offset"), "formula": extra.get("formula"),
                "exact": extra.get("exact"), "decimals": cell.get("precision"),
                "basis": extra.get("basis"), "note": extra.get("note"),
                "locator": locator}
        if extra.get("prefixes"):
            base["prefixes_folded"] = extra["prefixes"]
        return base

    if kind == "number":
        raw_unit = cell.get("unit")
        if target and raw_unit:
            conv = lit_units.convert(cell["value"], raw_unit, target, pol)
            if conv["ok"]:
                value = _round(conv["value"])
                if lit_units.normalize_unit_text(raw_unit) != \
                        lit_units.normalize_unit_text(target):
                    conf.append(unit_op("unit_convert", "R13", {
                        "result": value, "factor": conv["factor"],
                        "offset": conv["offset"], "formula": conv["formula"],
                        "exact": conv["exact"], "note": conv["note"],
                        "prefixes": conv["from"]["prefixes_folded"],
                        "basis": {"field": "unit_rule", "offending_value": raw_unit,
                                  "limit": "canonical_unit=%s" % target}}))
                    for pfx in conv["from"]["prefixes_folded"]:
                        conf.append({"rule_id": "R12", "op": "prefix_fold",
                                     "field": canon, "raw_value": pfx["symbol"],
                                     "prefix": pfx["prefix"],
                                     "factor": pfx["factor"],
                                     "exponent": pfx["exponent"],
                                     "result": value, "locator": locator,
                                     "basis": {"field": "si_prefix",
                                               "offending_value": pfx["symbol"],
                                               "limit": "published si_prefixes"}})
            else:
                value = _round(cell["value"])
                flags.append("unit_conversion_unsupported")
                conf.append(unit_op("unit_conversion_refused", "R14", {
                    "result": value, "note": conv["note"],
                    "basis": {"field": "unit_dimension",
                              "offending_value": raw_unit,
                              "limit": "canonical_unit=%s (%s)"
                                       % (target, conv["to"]["signature"])}}))
        else:
            value = _round(cell["value"])
    elif kind in ("range", "pm"):
        bounds = cell.get("bounds") or [None, None]
        converted = []
        for which, bv in (("lo", bounds[0]), ("hi", bounds[1])):
            if bv is None:
                converted.append(None)
                continue
            raw_unit = cell.get("unit")
            if target and raw_unit:
                conv = lit_units.convert(bv, raw_unit, target, pol)
                if conv["ok"]:
                    converted.append(_round(conv["value"]))
                    if lit_units.normalize_unit_text(raw_unit) != \
                            lit_units.normalize_unit_text(target):
                        conf.append(unit_op("unit_convert", "R13", {
                            "result": _round(conv["value"]),
                            "factor": conv["factor"], "offset": conv["offset"],
                            "formula": conv["formula"], "exact": conv["exact"],
                            "note": conv["note"] + " (component %s)" % which,
                            "prefixes": conv["from"]["prefixes_folded"],
                            "basis": {"field": "unit_rule",
                                      "offending_value": raw_unit,
                                      "limit": "canonical_unit=%s" % target}}))
                else:
                    converted.append(_round(bv))
                    flags.append("unit_conversion_unsupported")
            else:
                converted.append(_round(bv))
        if kind == "pm":
            value = _round(cell["value"])
        else:
            value = [converted[0], converted[1]]
        conf.append({
            "rule_id": "R09", "op": "range_preserved", "field": canon,
            "raw_value": cell["raw"], "components": cell.get("components"),
            "result": value, "separator": cell.get("separator"),
            "locator": locator,
            "basis": {"field": "interval_value", "offending_value": cell["raw"],
                      "limit": "an interval is never collapsed to a point value"},
        })
    elif kind in ("below_lod", "over_range"):
        b = cell.get("bounds") or {}
        bv, raw_unit = b.get("value"), cell.get("unit")
        bound_value = None
        if bv is not None and target and raw_unit:
            conv = lit_units.convert(bv, raw_unit, target, pol)
            if conv["ok"]:
                bound_value = _round(conv["value"])
                if lit_units.normalize_unit_text(raw_unit) != \
                        lit_units.normalize_unit_text(target):
                    conf.append(unit_op("unit_convert", "R13", {
                        "result": bound_value, "factor": conv["factor"],
                        "offset": conv["offset"], "formula": conv["formula"],
                        "exact": conv["exact"],
                        "note": conv["note"] + " (censoring bound)",
                        "prefixes": conv["from"]["prefixes_folded"],
                        "basis": {"field": "unit_rule", "offending_value": raw_unit,
                                  "limit": "canonical_unit=%s" % target}}))
            else:
                bound_value = _round(bv)
                flags.append("unit_conversion_unsupported")
        elif bv is not None:
            bound_value = _round(bv)
        conf.append({
            "rule_id": "R08", "op": "censored_marked", "field": canon,
            "raw_value": cell["raw"], "operator": b.get("operator"),
            "bound": bound_value, "bound_raw": bv,
            "unit": target or raw_unit, "result": None, "locator": locator,
            "basis": {"field": "censoring_operator", "offending_value": cell["raw"],
                      "limit": "a censored value is never a point value"},
        })
        value = None
    elif kind in ("missing", "not_detected", "invalid_sentinel"):
        conf.append({"rule_id": "R07", "op": "mark_" + kind, "field": canon,
                     "raw_value": cell["raw"], "result": None, "locator": locator,
                     "basis": {"field": "missing_marker",
                               "offending_value": cell["raw"],
                               "limit": "never impute; a true 0 is a distinct kind"}})
        value = None
    elif kind == "unclear_number":
        conf.append({"rule_id": "R10", "op": "note_decimal_ambiguity",
                     "field": canon, "raw_value": cell["raw"],
                     "candidates": cell.get("candidates"), "result": None,
                     "locator": locator,
                     "basis": {"field": "decimal_separator",
                               "offending_value": cell["raw"],
                               "limit": "an ambiguous decimal separator is never guessed"}})
        value = None
    elif kind in ("text", "boolean", "datetime"):
        value = cell["value"]
        set_id = spec.get("allowed_values")
        if isinstance(set_id, str):
            norm = lit_norm.canonical_category(cell["value"], set_id, pol)
            if norm["decision"] == "ok" and norm["value"] != value:
                conf.append({"rule_id": "R15", "op": "canonicalise_category",
                             "field": canon, "raw_value": cell["raw"],
                             "result": norm["value"], "locator": locator,
                             "basis": norm["basis"]})
                value = norm["value"]
            elif norm["decision"] == "unknown_category":
                flags.append("unknown_category")
                conf.append({"rule_id": "R15", "op": "unknown_category",
                             "field": canon, "raw_value": cell["raw"],
                             "result": cell["value"], "locator": locator,
                             "basis": norm["basis"]})
        if "day_month_order_ambiguous" in flags:
            conf.append({"rule_id": "R10", "op": "note_date_ambiguity",
                         "field": canon, "raw_value": cell["raw"],
                         "result": value, "locator": locator,
                         "basis": {"field": "date_order",
                                   "offending_value": cell["raw"],
                                   "limit": "day/month order is never guessed"}})
        if "decimal_separator_ambiguous" in flags:
            conf.append({"rule_id": "R10", "op": "note_decimal_ambiguity",
                         "field": canon, "raw_value": cell["raw"],
                         "result": value, "locator": locator,
                         "basis": {"field": "decimal_separator",
                                   "offending_value": cell["raw"],
                                   "limit": "comma read as thousands for a 3-digit group"}})
    elif kind == "unparseable":
        conf.append({"rule_id": "R06", "op": "flag_unparseable", "field": canon,
                     "raw_value": cell["raw"], "result": None, "locator": locator,
                     "basis": {"field": "declared_type", "offending_value": cell["raw"],
                               "limit": spec.get("type")}})
        value = None
    else:
        value = cell.get("value")
    return value, conf, kind, flags


def _public_path(path):
    """A path token safe to publish: never an author home directory.

    The evaluator hands ``/input``; an absolute path outside the package is
    reported by its last component only, so no private path can leak into a
    shipped artefact.
    """
    if not path:
        return None
    norm = os.path.normpath(str(path))
    try:
        rel = os.path.relpath(norm, os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
    except ValueError:
        rel = None
    if rel and not rel.startswith("..") and not os.path.isabs(rel):
        return rel
    return os.path.basename(norm) or "input"


def _simplified(rows):
    """Directly analysable view: canonical field names and values, no metadata.

    Null (missing) cells stay in the row so the table keeps a fixed schema and
    a downstream statistic can see that the cell is blank — it is never filled.
    """
    out = []
    for r in rows:
        out.append({k: v for k, v in r.items() if not k.startswith("_")})
    return out


def _unchanged_proof(table, row_id, source_row, raw_map):
    canon = {c: raw_map.get(c) for c in sorted(raw_map)}
    return {
        "row_id": row_id, "table": table["name"], "source": table["source"],
        "source_row": source_row,
        "sha256_of_canonical_raw_row": _sha256({"columns": sorted(raw_map),
                                               "values": canon}),
        "field_count": len(raw_map), "changed": False, "rule_id": "R23",
        "basis": {"field": "row", "offending_value": None,
                  "limit": "no rule fired on this row"},
    }


# ---------------------------------------------------------------------------
# duplicates + conflicts (R17-R20)
# ---------------------------------------------------------------------------

def _cell_shape(kr, canon):
    """Non-numeric identity of a cell for the decision key.

    Null is not one value: ``missing``, ``not_detected``, ``below_lod`` and
    ``over_range`` are four distinct states, and two censoring bounds such as
    ``<0.01`` and ``<0.5`` are different records.  Regular numbers keep the
    same shape so a converted duplicate (1500 µg/L vs 1.5 mg/L) still shares
    one key."""
    row = kr.get("row") or {}
    kind = (row.get("_kinds") or {}).get(canon) or ""
    if kind in ('unclear_number','pm','invalid_sentinel'):
        # Different ambiguity sets and uncertainties cannot share a duplicate
        # signature just because the point value (or null) happens to agree.
        for op in (row.get('_provenance') or {}).get(canon,[]):
            if op.get('rule_id') in ('R10','R09','R07'):
                return [kind,_blob(op.get('components') or op.get('candidates') or op.get('raw_value'))]
    if kind in ("below_lod", "over_range"):
        for op in (row.get("_provenance") or {}).get(canon, []):
            if op.get("rule_id") == "R08":
                value = op.get('bound')
                return [kind,op.get('operator'),_blob(value if value is not None else op.get('raw_value'))]
        bound = (row.get("_bounds_or_interval") or {}).get(canon) or {}
        return [kind, bound.get("raw")]
    return [kind]


def _row_signature(kr, metric_fields=None):
    """Decision-key signature: substance + context + canonical metric values,
    their target-normalised units, and the cell kind/censoring bound.

    Identity/locator/annotation columns (replicates, remark, raw analyte
    spelling) are excluded so a re-extracted copy with a new id or different
    metadata is still recognised, and two rows of the same measurement reported
    in different scales share the key.  Missing, not-detected and censored
    cells never collapse to one null-value key."""
    content = kr.get("content") or kr["values"]
    units = kr.get("content_units") or kr["units"]
    keys = sorted(content)
    if metric_fields:
        filtered = [k for k in keys if k in metric_fields]
        if filtered:
            keys = filtered
    vals = []
    for canon in keys:
        vals.append([canon, _blob(content[canon]), _blob(units.get(canon)),
                     _cell_shape(kr, canon)])
    return _blob([kr["context_key"], kr["substance"], vals])


def _dedupe_manual(manual):
    out, seen = [], set()
    for m in manual:
        key = json.dumps({k: v for k, v in m.items() if k != "pairs"},
                         ensure_ascii=False, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out


def _filter_covered_candidates(manual, duplicates):
    """Drop experiment-candidate notes whose rows are already a record group."""
    covered = [set(g["rows"]) for g in duplicates.get("record_groups", [])]
    out = []
    for m in manual:
        if m.get("kind") == "duplicate_experiment_candidate" and m.get("rows"):
            if any(set(m["rows"]) <= c for c in covered):
                continue
        out.append(m)
    return out


def _detect_duplicates(keyed_rows, pol, thresholds, keep_rule,
                       metric_canonical=None):
    duplicates = {"record_groups": [], "suggestions": [], "manual_review": [],
                  "experiment_candidates": [],
                  "tolerance": {
                      "scientific_conflict_rel_tol":
                          thresholds.get("scientific_conflict_rel_tol"),
                      "scientific_conflict_abs_tol":
                          thresholds.get("scientific_conflict_abs_tol"),
                      "interval_overlap_is_compatible":
                          thresholds.get("interval_overlap_is_compatible"),
                  }}
    issues, manual = [], []
    by_sig = {}
    for kr in keyed_rows:
        if not kr["context_key"]:
            continue  # R17: no context -> no cross-row duplicate verdict
        by_sig.setdefault(_row_signature(kr, metric_canonical), []).append(kr)
    for sig, group in sorted(by_sig.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(group) < 2:
            continue
        keeper, differing = group[0], []
        for other in group[1:]:
            keys = sorted(set(keeper.get("content") or keeper["values"]) |
                          set(other.get("content") or other["values"]))
            if metric_canonical:
                filtered = [k for k in keys if k in metric_canonical]
                if filtered:
                    keys = filtered
            for canon in keys:
                a = (keeper.get("content") or keeper["values"]).get(canon)
                b = (other.get("content") or other["values"]).get(canon)
                if _blob(a) != _blob(b):
                    differing.append({"field": canon, "keeper": a,
                                      "dropped": b, "row_id": other["rid"]})
        gid = "DUP-" + hashlib.sha256(
            (sig + "|" + "|".join(g["rid"] for g in group)).encode("utf-8")
        ).hexdigest()[:10]
        group_obj = {
            "group_id": gid, "kind": "duplicate_record",
            "context_key": keeper["context_key"], "substance": keeper["substance"],
            "rows": [g["rid"] for g in group], "keeper": keeper["rid"],
            "keep_rule": keep_rule,
            "conflicting_fields": differing,
            "basis": {"decision_key": sig[:160],
                      "segments": ["canonical_substance", "canonical_field values",
                                   "context_key", "unit-normalised values",
                                   "cell_kind_and_censoring_bound"]},
            "rule_id": "R19",
        }
        duplicates["record_groups"].append(group_obj)
        duplicates["suggestions"].append({
            "group_id": gid, "action": "merge",
            "keep": keeper["rid"], "drop": [g["rid"] for g in group[1:]],
            "reason": "判定键（物质 + 各字段规范化值 + 上下文键 + 单位）完全相同",
            "rule_id": "R19",
        })
        if differing:
            first = differing[0]
            issues.append(_issue(
                pol, "duplicate_conflict", "critical",
                {"field": first["field"], "offending_value": first["dropped"],
                 "limit": "keeper value %r" % (first["keeper"],)},
                keeper["locator"],
                "同一判定键的记录在 %d 个字段上取值不同；未静默覆盖。" % len(differing),
                rule_id="R19"))
            manual.append({"kind": "duplicate_conflict", "group_id": gid,
                           "rows": [g["rid"] for g in group],
                           "field": first["field"],
                           "conflicting_fields": differing,
                           "reason": "合并建议存在冲突字段；需人工确认后合并",
                           "rule_id": "R19", "decision": "manual_review"})
    by_declared = {}
    for kr in keyed_rows:
        if kr["row"]["_row_identity_source"] != "declared":
            continue
        by_declared.setdefault(kr["row"]["_row_id"], []).append(kr)
    for rid_value, group in sorted(by_declared.items()):
        sigs = {_row_signature(g, metric_canonical) for g in group}
        if len(group) > 1 and len(sigs) > 1:
            issues.append(_issue(
                pol, "duplicate_conflict", "critical",
                {"field": "row_identity", "offending_value": rid_value,
                 "limit": "one content signature per declared row identity"},
                group[0]["locator"],
                "声明的行身份 %r 出现在 %d 行且内容不一致；保留全部并交人工确认。"
                % (rid_value, len(group)), rule_id="R19"))
            manual.append({"kind": "row_identity_reused", "row_id": rid_value,
                           "rows": [g["rid"] for g in group],
                           "reason": "同一行身份对应不同内容，未自动合并",
                           "rule_id": "R19", "decision": "manual_review"})

    cells = {}
    context_absent_rows = []
    for kr in keyed_rows:
        if not kr["context_key"]:
            # R17: with no context key there is nothing that establishes "same
            # condition"; cross-row comparisons would fabricate conflicts.
            context_absent_rows.append(kr["rid"])
            continue
        for canon, val in kr["values"].items():
            if metric_canonical is not None and canon not in metric_canonical:
                continue
            num = _num_of(val)
            rng = val if isinstance(val, list) else None
            if num is None and rng is None:
                continue
            cells.setdefault((kr["substance"], kr["context_key"], canon),
                             []).append({"kr": kr, "value": val, "num": num,
                                         "range": rng})
    rel_tol = thresholds.get("scientific_conflict_rel_tol", 0.05)
    abs_tol = thresholds.get("scientific_conflict_abs_tol", 0.0)
    overlap_ok = thresholds.get("interval_overlap_is_compatible", True)
    for key, items in sorted(cells.items(), key=lambda kv: str(kv[0])):
        if len(items) < 2:
            continue
        substance, ctx, canon = key
        pairs = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a["num"] is not None and b["num"] is not None:
                    diff = abs(a["num"] - b["num"])
                    rel = diff / max(abs(a["num"]), abs(b["num"]), 1e-300)
                    within = (diff <= abs_tol) or (rel <= rel_tol)
                    pairs.append({"a": a["kr"]["rid"], "b": b["kr"]["rid"],
                                  "a_value": a["num"], "b_value": b["num"],
                                  "abs_diff": _round(diff), "rel_diff": _round(rel),
                                  "within_tolerance": within,
                                  "ranges_overlap": None})
                elif a["range"] and b["range"]:
                    lo = max(a["range"][0] if a["range"][0] is not None else -1e300,
                             b["range"][0] if b["range"][0] is not None else -1e300)
                    hi = min(a["range"][1] if a["range"][1] is not None else 1e300,
                             b["range"][1] if b["range"][1] is not None else 1e300)
                    overlap = lo <= hi
                    pairs.append({"a": a["kr"]["rid"], "b": b["kr"]["rid"],
                                  "a_value": a["range"], "b_value": b["range"],
                                  "abs_diff": None, "rel_diff": None,
                                  "ranges_overlap": overlap,
                                  "within_tolerance": bool(overlap and overlap_ok)})
        if not pairs:
            continue
        conflict = [p for p in pairs if not p["within_tolerance"]]
        consistent = [p for p in pairs if p["within_tolerance"]]
        if conflict:
            worst = max(conflict, key=lambda p: (p["rel_diff"] or 0,
                                                  p["abs_diff"] or 0))
            issues.append(_issue(
                pol, "scientific_conflict", "critical",
                {"field": canon, "offending_value": [worst["a_value"],
                                                     worst["b_value"]],
                 "limit": {"rel_tol": rel_tol, "abs_tol": abs_tol}},
                items[0]["kr"]["locator"],
                "同一物质 %r 在同一上下文 %r 内对 %r 给出互不相容的值（相对差 %s > 容差 %s）；"
                "字面单位换算不裁决该冲突，两值都保留。"
                % (substance or "(未标注物质)", ctx or "(无上下文)", canon,
                   worst["rel_diff"], rel_tol), rule_id="R20"))
            manual.append({"kind": "scientific_conflict",
                           "row_ids": sorted({p["a"] for p in conflict} |
                                             {p["b"] for p in conflict}),
                           "field": canon, "substance": substance,
                           "context_key": ctx, "pairs": conflict,
                           "reason": "换算到同一单位后仍不相容；未取均值、未覆盖，"
                                     "交人工科学裁决",
                           "rule_id": "R20", "decision": "manual_review"})
        if consistent and not conflict:
            duplicates["experiment_candidates"].append({
                "kind": "duplicate_experiment_candidate",
                "substance": substance, "context_key": ctx, "field": canon,
                "rows": [i["kr"]["rid"] for i in items], "pairs": consistent,
                "decision": "compatible_within_tolerance",
                "basis": {"rel_tol": rel_tol, "abs_tol": abs_tol,
                          "interval_overlap_is_compatible": overlap_ok},
                "rule_id": "R19",
            })
            if len(consistent) and all(p["abs_diff"] == 0 for p in consistent
                                       if p["abs_diff"] is not None):
                manual.append({"kind": "duplicate_experiment_candidate",
                               "rows": [i["kr"]["rid"] for i in items],
                               "field": canon, "substance": substance,
                               "context_key": ctx,
                               "reason": "同上下文同指标值一致；可能是重复实验（而非重复记录），"
                                         "未自动合并",
                               "rule_id": "R19", "decision": "duplicate_experiment"})
    if context_absent_rows:
        duplicates["manual_review"].append({
            "kind": "context_absent", "rows": sorted(context_absent_rows),
            "reason": "该表没有可用的条件/来源上下文列；跨行比较会伪造冲突，"
                      "因此不做重复/冲突裁决，只逐行清洗",
            "rule_id": "R17", "decision": "unclear",
        })
    return duplicates, issues, manual


# ---------------------------------------------------------------------------
# uncertainties
# ---------------------------------------------------------------------------

def _uncertainties(made_manual, unmapped, not_reported, issues, duplicates,
                   numeric_regions):
    out = []
    for m in made_manual:
        out.append({
            "kind": m["kind"],
            "decision": m.get("decision", "manual_review"),
            "subject": {"row_id": m.get("row_id"), "field": m.get("field"),
                        "table": m.get("table")},
            "reason": m.get("reason"), "rule_id": m.get("rule_id"),
        })
    for n in not_reported:
        out.append({"kind": "not_reported", "decision": "not_reported",
                    "subject": {"field": n["declared_field"]},
                    "reason": n["reason"], "rule_id": "R05"})
    return out


# ---------------------------------------------------------------------------
# narrative / reports
# ---------------------------------------------------------------------------

def _narrative(coverage, duplicates, made_manual, unmapped):
    return ("本次运行把 %d/%d 个列映射到 canonical 字段（未映射 %d 个），"
            "%d 行记录中 %d 行发生过规则改写、%d 行未变并附 unchanged_copy_proof；"
            "单位换算 %d 次；判定键完全相同、给出合并建议的重复记录 %d 组；"
            "自动合并 0 组（任何合并都待人工确认），待确认清单 %d 项。"
            "缺失一律留空不插补，冲突一律不取均值。"
            % (coverage["fields_mapped"], coverage["fields_total"],
               coverage["unmapped_fields"], coverage["rows_total"],
               coverage["rows_changed"], coverage["rows_unchanged"],
               coverage["unit_conversions"], len(duplicates["record_groups"]),
               len(made_manual)))


def _report_md(cid, status, status_reason, coverage, severity_counts,
               field_counts, duplicates, made_manual, unit_conversions):
    lines = ["# 清洗与规范化运行报告", "",
             "- case_id: `%s`" % cid,
             "- status: **%s**（%s）" % (status, status_reason),
             "- 覆盖：字段 %d/%d 映射，未映射 %d；行 %d（改写 %d / 未变 %d）"
             % (coverage["fields_mapped"], coverage["fields_total"],
                coverage["unmapped_fields"], coverage["rows_total"],
                coverage["rows_changed"], coverage["rows_unchanged"]),
             "- 单位换算：%d 次；重复记录组：%d 组；待人工确认：%d 项"
             % (coverage["unit_conversions"], coverage["duplicate_record_groups"],
                coverage["manual_review_items"]),
             "- 严重度计数：%s" % json.dumps(severity_counts, ensure_ascii=False),
             "", "## 字段质量报告", "",
             "| table | field | rows | present | missing | censored | range |"
             " unparseable | out_of_range | converted | unchanged |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for fc in sorted(field_counts.values(), key=lambda d: (d["table"], d["field"])):
        lines.append("| {table} | {field} | {n_rows} | {n_present} | {n_missing} | "
                     "{n_censored} | {n_range} | {n_unparseable} | {n_out_of_range} | "
                     "{n_unit_converted} | {n_unchanged} |".format(**fc))
    lines += ["", "## 重复记录组（合并建议）", ""]
    if duplicates["record_groups"]:
        for g in duplicates["record_groups"]:
            lines.append("- `%s` %s keeper=%s rows=%d 冲突字段=%d"
                         % (g["group_id"], g["kind"], g["keeper"], len(g["rows"]),
                            len(g["conflicting_fields"])))
    else:
        lines.append("- 无")
    lines += ["", "## 待人工确认（不自动合并）", ""]
    if made_manual:
        for m in made_manual:
            lines.append("- `%s` %s" % (m.get("kind"), m.get("reason")))
    else:
        lines.append("- 无")
    lines += ["", "## 换算公式（示例）", ""]
    for c in unit_conversions[:5]:
        lines.append("- %s %s: %s" % (c["row_id"], c["field"], c["formula"]))
    return "\n".join(lines) + "\n"


def _brief_md(info, tables, unmapped, not_reported, made_manual, issues,
              contract, status_reason):
    lines = ["# EVIDENCE BRIEF（给复核人）", "",
             "## 输入清点", ""]
    for t in tables:
        lines.append("- table `%s` ← `%s`（%s）columns=%d rows=%d faults=%d"
                     % (t["name"], t["source"], t.get("format"), len(t["columns"]),
                        len(t["rows"]), len(t.get("faults", []))))
    if not tables:
        lines.append("- 未定位到任何数据表。")
    lines += ["", "## 未映射字段（保留原名，未猜语义）", ""]
    for u in unmapped or []:
        lines.append("- `%s`（表 `%s`）→ 保留 `%s`" % (u["column"], u["table"],
                                                     u["kept_name"]))
    if not unmapped:
        lines.append("- 无")
    lines += ["", "## 字典声明但输入未提供（not_reported）", ""]
    for n in not_reported or []:
        lines.append("- `%s`：%s" % (n["declared_field"], n["reason"]))
    if not not_reported:
        lines.append("- 无")
    lines += ["", "## 待人工确认队列", ""]
    for m in made_manual or []:
        lines.append("- `%s`（rule %s）：%s" % (m.get("kind"), m.get("rule_id"),
                                               m.get("reason")))
    if not made_manual:
        lines.append("- 无")
    lines += ["", "## 严重度分布", ""]
    for it in sorted({i["defect_class"] for i in issues}):
        n = sum(1 for i in issues if i["defect_class"] == it)
        sev = min((i["severity"] for i in issues if i["defect_class"] == it),
                  key=lambda s: ["S1", "S2", "S3", "S4"].index(s))
        lines.append("- `%s` ×%d（最高 %s）" % (it, n, sev))
    lines += ["", "## 状态原因", "", status_reason,
              "", "契约形态：%s；声明字段 %d 个。"
              % (("declared" if contract else "fallback"), len(contract or {}))]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# contract adaptation (R26)
# ---------------------------------------------------------------------------

_ROUTE_ALIASES = {
    "case_id": ["case_id", "id", "caseid", "\u6848\u4f8b"],
    "cleaned_table": ["cleaned_table", "standardized_records", "standardised_table",
                      "clean_table", "result_records", "data_table", "table",
                      "records", "rows", "\u6e05\u6d01\u8868",
                      "\u89c4\u8303\u5316\u8868", "\u6570\u636e\u8868"],
    "simplified_records": ["simplified_records", "simplified_table",
                           "simple_records", "records_simplified",
                           "analysis_table"],
    "field_report": ["field_report", "field_quality", "quality_report",
                     "field_summary", "\u5b57\u6bb5\u62a5\u544a"],
    "cleaning_log": ["cleaning_log", "change_log", "changes",
                     "row_level_changes", "\u53d8\u66f4\u8bb0\u5f55",
                     "\u6e05\u6d17\u8bb0\u5f55"],
    "unit_conversions": ["unit_conversions", "conversion_log", "unit_changes",
                         "\u5355\u4f4d\u6362\u7b97"],
    "duplicates": ["duplicates", "duplicate_report", "dedup",
                   "merge_suggestions", "\u91cd\u590d"],
    "issues": ["issues", "anomalies", "problems", "flags", "exceptions",
               "\u5f02\u5e38", "\u95ee\u9898"],
    "manual_review": ["manual_review", "review_queue", "pending_confirmation",
                      "\u5f85\u786e\u8ba4", "\u4eba\u5de5\u786e\u8ba4\u6e05\u5355"],
    "provenance": ["provenance", "trace", "source_trace", "provenance_log",
                   "\u6eaf\u6e90"],
    "evidence": ["evidence", "sources", "evidence_and_boundaries", "boundaries",
                 "evidence_locators", "\u8bc1\u636e", "\u4f9d\u636e"],
    "uncertainties": ["uncertainties", "uncertainty", "unknowns", "not_reported",
                      "\u4e0d\u786e\u5b9a"],
    "status": ["status", "run_status", "result_status", "\u72b6\u6001"],
    "notes": ["notes", "summary", "narrative", "report", "\u8bf4\u660e"],
    "unmapped_fields": ["unmapped_fields", "unmapped", "unmapped_columns",
                        "\u672a\u6620\u5c04\u5b57\u6bb5\u6e05\u5355"],
    "unchanged_copy_proofs": ["unchanged_copy_proofs", "unchanged_proofs",
                              "unchanged_rows", "\u672a\u53d8\u8bc1\u660e"],
    "field_map": ["field_map", "field_mapping", "mapping_report",
                  "\u5b57\u6bb5\u6620\u5c04"],
    "coverage": ["coverage", "completeness", "\u8986\u76d6"],
    "severity_counts": ["severity_counts", "severity_summary", "\u4e25\u91cd\u5ea6"],
    "scientific_conflicts": ["scientific_conflicts", "conflicts",
                             "\u79d1\u5b66\u51b2\u7a81"],
    "duplicate_experiments": ["duplicate_experiments", "experiment_candidates",
                              "\u91cd\u590d\u5b9e\u9a8c"],
    "storage_faults": ["storage_faults", "format_faults", "\u5b58\u50a8\u8bef\u5dee"],
    "duplicate_record_groups": ["duplicate_record_groups",
                                "\u91cd\u590d\u8bb0\u5f55\u7ec4"],
    "not_reported": ["not_reported", "absence_report", "\u672a\u62a5\u62a5"],
    "finding_index": ["finding_index", "\u95ee\u9898\u6307\u6570"],
    "policy_version": ["policy_version"],
}

# Mirrors the policy constant ``statement_minimum_fields``; precheck detects
# drift.  These keys are always present even when the case contract omits them,
# because the statement's own output table requires every one of them.
STATEMENT_MINIMUM = ["cleaned_table", "field_report", "cleaning_log",
                     "unit_conversions", "duplicates", "unmapped_fields",
                     "issues", "manual_review", "evidence", "uncertainties",
                     "status", "provenance", "field_map"]


def _route_for(name):
    mk = lit_norm.match_key(name)
    for route, aliases in _ROUTE_ALIASES.items():
        for alias in aliases:
            if lit_norm.match_key(alias) == mk:
                return route
    return None


def _adapt(pol, cid, contract, declared_fields, blocks, narrative, coverage):
    if not declared_fields:
        out = {"case_id": cid, "status": None}
        for route in ["cleaned_table", "field_report", "cleaning_log",
                      "unit_conversions", "duplicates", "issues", "manual_review",
                      "provenance", "unchanged_copy_proofs", "unmapped_fields",
                      "field_map", "storage_faults", "coverage", "severity_counts",
                      "duplicate_record_groups", "duplicate_experiments",
                      "scientific_conflicts", "not_reported", "evidence",
                      "uncertainties", "notes", "finding_index",
                      "policy_version"]:
            if route in blocks:
                out[route] = blocks[route]
        out["notes"] = narrative
        out["finding_index"] = blocks["finding_index"]
        out["policy_version"] = pol.get("policy_version")
        out["status"] = None
        return out, [], [], [
            "契约缺失：按标准字段集输出（cleaned_table/field_report/cleaning_log/"
            "duplicates/issues/manual_review/evidence/uncertainties/status 等）。"]
    out, missing, best_effort, made = {}, [], [], {}
    for name in declared_fields:
        route = _route_for(name)
        if route is None:
            dtype = str((contract or {}).get(name, "")).lower()
            if any(t in dtype for t in ("string", "text", "str")):
                out[name] = narrative
                best_effort.append({"field": name, "route": "narrative",
                                    "reason": "unrouted string field"})
            elif "array" in dtype or "list" in dtype:
                out[name] = []
                best_effort.append({"field": name, "route": "empty_array",
                                    "reason": "unrouted array field"})
            elif any(t in dtype for t in ("object", "dict", "map")):
                out[name] = {}
                best_effort.append({"field": name, "route": "empty_object",
                                    "reason": "unrouted object field"})
            else:
                out[name] = None
                missing.append(name)
            continue
        if route == "case_id":
            out[name] = cid
        elif route == "status":
            out[name] = None
        elif route == "notes":
            out[name] = narrative
        else:
            out[name] = blocks.get(route)
        made[name] = route
    extras = []
    for route in STATEMENT_MINIMUM:
        if route in made.values():
            continue
        out[route] = blocks.get(route)
        extras.append(route)
    return out, missing, best_effort, extras
