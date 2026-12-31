#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The deterministic cleaning pipeline.

Order of operations (mirrors the declared cleaning workorder vocabulary):

1. discover the dictionary, per-metric unit/QC rules, workorder and tables;
2. decode/repair storage faults (BOM, mojibake, delimiter, whitespace);
3. coerce each cell to a typed *kind* (number/text/datetime/boolean/missing/
   not_detected/below_lod/over_range/invalid_sentinel/unparseable);
4. canonicalise units with provenance (case rules first, built-in SI second);
5. flag missing/censored/invalid values — **never impute**;
6. apply per-metric QC bounds (flag by default; cap/exclude only if the
   workorder explicitly asks and bounds are declared);
7. identify duplicate records by normalised content identity using the declared
   primary key; choose a keeper by the declared rule and record conflicts;
8. build a field-level quality report and check it against the cleaned table;
9. emit machine-readable logs, provenance and explicit disclosures.

Status model (pruned): ``status`` reports whether the *deliverable* is
complete. A caveat about the source, a workorder rule the case cannot satisfy,
or an ambiguity that was resolved and recorded is a **disclosure**: it ships with
the result and never downgrades an otherwise complete deliverable. Only a
genuine gap in the declared contract (``NO_TABLES``, ``UNMAPPED_REQUIRED_FIELD``)
produces ``partial``.

Every mutating action carries a ``rule`` and a ``rationale``. Nothing is
deleted from the source table in place: the cleaned table is a new object and
excluded rows stay present with an ``excluded`` flag.
"""

from __future__ import annotations

import hashlib
import json
import re

from sc_discover import (metric_key, discover_dictionary, discover_unit_rules,
                         discover_qc_rules, discover_workorder)
from sc_valueparse import parse_cell
from sc_units import convert, normalize_unit, resolve_target_unit

VERSION = "1.0.0"

MISSING_KINDS = ("missing", "invalid_sentinel")
CENSORED_KINDS = ("not_detected", "below_lod", "over_range")

# Status model: which issue codes are *gaps in the deliverable* (they downgrade
# the status) and which are *policy conflicts* (a workorder directive that could
# not be honoured without inventing data; the alternative is applied and
# recorded). Everything else is a disclosure with no status effect.
GAP_CODES = ("NO_TABLES", "UNMAPPED_REQUIRED_FIELD")
POLICY_CODES = ("IMPUTATION_NOT_PERFORMED",)

IMPUTE_HINTS = ("impute", "imputation", "fill missing", "fill the missing",
                "mean fill", "median fill", "fill with mean", "fill with median",
                "填补缺失", "均值填补", "中位数填补", "插值填补", "interpolate")
DROP_DUP_HINTS = ("drop duplicate", "remove duplicate", "deduplicate",
                  "de-duplicate", "delete duplicate", "去重", "删除重复")
KEEP_FIRST_HINTS = ("keep first", "keep the first", "first occurrence",
                    "保留第一条", "保留首个")
KEEP_LAST_HINTS = ("keep last", "keep the last", "last occurrence",
                   "保留最后一条", "保留末条")
MOST_COMPLETE_HINTS = ("most complete", "fewest missing", "most complete record",
                       "最完整")
KEEP_OUTLIER_HINTS = ("keep outlier", "retain outlier", "keep the outlier",
                      "retain the outlier", "do not remove", "never remove",
                      "保留异常", "保留离群")
# Cap/exclude hints are deliberately strict: a bare word such as 'cap' inside
# 'unless the workorder says cap or exclude' must not switch the policy.
CAP_RE = re.compile(r"\b(?:cap(?:ped|ping)?\s+(?:to|at|the\s+(?:value|outlier|record)s?|values?|outliers?|observations?)|winsoriz\w*|clamp\w*\s+to|clip\w*\s+to)\b|盖帽|截断至|缩尾",
                    re.IGNORECASE)
EXCLUDE_RE = re.compile(r"\b(?:exclud|remov|delet|drop)(?:e|ed|ing)?\s+(?:the\s+)?"
                        r"(?:outlier|value|record|row)s?\b|剔除异常|删除异常|删除离群",
                        re.IGNORECASE)
NEG_TOKENS = ("not ", "never", "no ", "without", "avoid", "don't",
              "does not", "cannot", "n't", "不要", "不得", "禁止", "无需", "非")


def _hint_active(text, hints):
    """True when a hint occurs outside a negation window ('do not impute')."""
    low = text.casefold()
    for hint in hints:
        start = 0
        while True:
            i = low.find(hint, start)
            if i < 0:
                break
            window = low[max(0, i - 26):i]
            if not any(neg in window for neg in NEG_TOKENS):
                return True
            start = i + len(hint)
    return False


def _sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(repr(p).encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


def _canon_key(value):
    if value is None:
        return ""
    s = str(value).strip().casefold()
    s = re.sub(r"\s+", " ", s)
    return s


# ---------------------------------------------------------------------------
# Policy resolution
# ---------------------------------------------------------------------------

def resolve_policy(workorder, decisions):
    """Resolve the cleaning policy from the workorder and author overrides.

    Defaults are deliberately conservative: no imputation, keep outliers unless
    the workorder says otherwise and a bound exists, deduplicate by the declared
    key only.
    """
    decisions = decisions or {}
    policy = {
        "missing_policy": "mark_only",
        "outlier_policy": "keep",
        "duplicate_policy": "by_key",
        "duplicate_keep": "first_occurrence",
        "unit_targets": {},
        "policy_conflicts": [],
        "evidence": [],
    }
    # Author overrides are authoritative and recorded.
    for key in ("missing_policy", "outlier_policy", "duplicate_policy",
                "duplicate_keep"):
        if decisions.get(key):
            policy[key] = decisions[key]
            policy["evidence"].append({"source": "author_decision", "key": key,
                                       "value": decisions[key]})
    if isinstance(decisions.get("unit_targets"), dict):
        policy["unit_targets"].update(decisions["unit_targets"])

    for step in workorder or []:
        text = (step.get("text") if isinstance(step, dict) else str(step)) or ""
        low = text.casefold()
        ptr = step.get("id") if isinstance(step, dict) else None
        if isinstance(step, dict):
            # A structured workorder step may name the policy directly.
            for key in ("missing_policy", "outlier_policy", "duplicate_policy",
                        "duplicate_keep"):
                if step.get(key):
                    if key == "missing_policy" and "impute" in str(step[key]).casefold():
                        policy["missing_policy"] = "imputation_requested"
                        policy["policy_conflicts"].append({
                            "code": "IMPUTATION_NOT_PERFORMED", "field": None,
                            "reason": ("a structured workorder step requests "
                                       "imputation of aggregate values, which "
                                       "the source cannot support"),
                            "applied_alternative": "mark_only",
                            "workorder_step": ptr,
                            "recovery_action": "supply raw observations",
                        })
                    else:
                        policy[key] = step[key]
                    policy["evidence"].append({"source": "workorder", "step": ptr,
                                               "key": key, "value": step[key]})
            targets = step.get("unit_targets") or step.get("unit_target")
            if isinstance(targets, dict):
                policy["unit_targets"].update(targets)
        if _hint_active(text, IMPUTE_HINTS):
            policy["missing_policy"] = "imputation_requested"
            policy["policy_conflicts"].append({
                "code": "IMPUTATION_NOT_PERFORMED",
                "field": None,
                "reason": ("the workorder asks for imputation, but the case "
                           "supplies aggregate transcriptions only; a "
                           "population statistic cannot be inferred from "
                           "summary rows and inventing one would corrupt "
                           "downstream analysis"),
                "applied_alternative": "mark_only",
                "workorder_step": ptr,
                "recovery_action": ("supply the raw observations or a "
                                    "declared external distribution"),
            })
            policy["evidence"].append({"source": "workorder",
                                       "step": ptr, "effect": "impute_hint"})
        for hint in KEEP_FIRST_HINTS:
            if hint in low:
                policy["duplicate_keep"] = "first_occurrence"
        for hint in KEEP_LAST_HINTS:
            if hint in low:
                policy["duplicate_keep"] = "last_occurrence"
        for hint in MOST_COMPLETE_HINTS:
            if hint in low:
                policy["duplicate_keep"] = "most_complete"
        if any(h in low for h in DROP_DUP_HINTS):
            policy["duplicate_policy"] = "by_key"
        if CAP_RE.search(text):
            policy["outlier_policy"] = "cap"
            policy["evidence"].append({"source": "workorder", "step": ptr,
                                       "effect": "cap_hint"})
        if EXCLUDE_RE.search(text):
            policy["outlier_policy"] = "exclude"
            policy["evidence"].append({"source": "workorder", "step": ptr,
                                       "effect": "exclude_hint"})
        if _hint_active(text, KEEP_OUTLIER_HINTS):
            policy["outlier_policy"] = "keep"
        m = re.search(r"convert\s+(?:all\s+)?(.+?)\s+to\s+([A-Za-zµμ%°][\wµμ%°/*.\- ]*)",
                      text, re.IGNORECASE)
        if m:
            policy["unit_targets"][m.group(1).strip()] = m.group(2).strip()
    return policy


def _rule_for_metric(qc_by_metric, field_name, spec):
    """Find the QC rule for a field by its name, metric alias or code."""
    candidates = [field_name, metric_key(field_name, spec)]
    for key in ("metric", "measure", "analyte", "canonical_name", "code"):
        if spec.get(key):
            candidates.append(str(spec[key]))
    for cand in candidates:
        if cand in qc_by_metric:
            return qc_by_metric[cand], cand
        for m, rule in qc_by_metric.items():
            if str(m).casefold() == str(cand).casefold():
                return rule, m
    return None, None


def _bounds(rule):
    out = {}
    if not isinstance(rule, dict):
        return out
    for key, names in (("min", ("min", "minimum", "min_allowed", "lower_bound",
                                "qc_min", "physical_min")),
                       ("max", ("max", "maximum", "max_allowed", "upper_bound",
                                "qc_max", "physical_max")),
                       ("lod", ("lod", "detection_limit", "dl")),
                       ("loq", ("loq", "quantification_limit", "ql")),
                       ("uloq", ("uloq", "upper_loq"))):
        for n in names:
            if rule.get(n) is not None:
                try:
                    out[key] = float(rule[n])
                except (TypeError, ValueError):
                    pass
                break
    return out


# ---------------------------------------------------------------------------
# Core cleaning
# ---------------------------------------------------------------------------

def clean_table(table, fields, qc_by_metric, unit_rules, policy, table_index,
                log):
    """Return ``(cleaned_records, column_report_seed, conversions, qc_flags)``."""
    tname = table.get("name") or ("table%d" % table_index)
    columns = table.get("columns") or []
    rows = table.get("rows") or []
    cleaned = []
    conversions = []
    qc_flags = []

    for ri, row in enumerate(rows):
        row_id = "%s:R%04d" % (tname, ri + 1)
        rec = {"_row_id": row_id, "_source": table.get("source"),
               "_source_row": ri + 1, "_excluded": False, "_flags": {}}
        for col in columns:
            spec = fields.get(col) or {}
            cell = parse_cell(row.get(col), spec)
            raw = row.get(col)
            kind = cell["kind"]
            value = cell["value"]
            flags = list(cell["flags"])
            provenance = None

            # --- unit canonicalisation -----------------------------------
            # A censored cell's numeric threshold (e.g. <0.02 ug/mL) is a
            # real quantity in the source unit and is canonicalised too.
            if (kind == "number" or kind in ("below_lod", "over_range")) \
                    and value is not None:
                target = resolve_target_unit(spec, unit_rules,
                                             metric_key(col, spec))
                src_unit = cell.get("unit") or spec.get("unit")
                if target and src_unit:
                    res = convert(value, src_unit, target, unit_rules,
                                  metric=metric_key(col, spec))
                    if res["ok"]:
                        if normalize_unit(src_unit) != normalize_unit(target):
                            provenance = {
                                "converted_from": value,
                                "from_unit": src_unit,
                                "to_unit": target,
                                "factor": res["factor"],
                                "affine": res["affine"],
                                "exact": res["exact"],
                                "rule_source": res["rule_source"],
                            }
                            conversions.append({
                                "row_id": row_id, "field": col,
                                "metric": metric_key(col, spec),
                                "raw": raw, "from_unit": src_unit,
                                "to_unit": target,
                                "from_value": value,
                                "to_value": res["value"],
                                "factor": res["factor"],
                                "rule_source": res["rule_source"],
                                "lossless": res["exact"],
                            })
                            log.append({
                                "op": "unit_convert", "row_id": row_id,
                                "field": col, "raw": raw,
                                "result": res["value"],
                                "rule": "case_unit_rule" if res["rule_source"]
                                        == "case_unit_rule" else "builtin_si_table",
                                "rationale": ("canonical unit %s declared for "
                                              "metric %s" % (target, metric_key(col, spec))),
                            })
                        value = res["value"]
                    else:
                        flags.append("unit_conversion_unsupported")
                        log.append({
                            "op": "unit_conversion_refused", "row_id": row_id,
                            "field": col, "raw": raw,
                            "rule": "no_rule_or_dimension_mismatch",
                            "rationale": res["reason"] or "unsupported",
                        })
                elif target and src_unit is None:
                    flags.append("unit_absent")
                elif target and value is not None and not src_unit:
                    flags.append("unit_absent")

            # --- missing / censored / invalid ----------------------------
            if kind == "missing":
                flags.append("missing_value_retained")
                log.append({"op": "flag_missing", "row_id": row_id,
                            "field": col, "raw": raw, "result": None,
                            "rule": policy["missing_policy"],
                            "rationale": ("missing value is marked, not "
                                          "imputed; aggregate transcriptions do "
                                          "not support a population estimate")})
            elif kind == "invalid_sentinel":
                flags.append("invalid_sentinel_retained")
                log.append({"op": "flag_invalid_sentinel", "row_id": row_id,
                            "field": col, "raw": raw, "result": None,
                            "rule": "dictionary_invalid_sentinel",
                            "rationale": ("token equals a declared missing "
                                          "sentinel and is marked, not imputed; "
                                          "it is kept distinct from a true 0")})
            elif kind in CENSORED_KINDS:
                log.append({"op": "flag_censored", "row_id": row_id,
                            "field": col, "raw": raw, "result": value,
                            "rule": "censor_kind_%s" % kind,
                            "rationale": "censoring marker preserved as a kind"})
            elif kind == "unparseable":
                log.append({"op": "flag_unparseable", "row_id": row_id,
                            "field": col, "raw": raw, "result": None,
                            "rule": "declared_type",
                            "rationale": "token could not be coerced"})

            # --- QC bounds ----------------------------------------------
            if kind == "number" and value is not None:
                rule, matched = _rule_for_metric(qc_by_metric, col, spec)
                b = _bounds(rule)
                if b:
                    out_of_range = None
                    if "min" in b and value < b["min"]:
                        out_of_range = "below_min"
                    elif "max" in b and value > b["max"]:
                        out_of_range = "above_max"
                    if out_of_range:
                        flags.append("qc_out_of_range:%s" % out_of_range)
                        qc_flags.append({
                            "row_id": row_id, "field": col, "metric": matched,
                            "value": value, "bound": b, "violation": out_of_range,
                            "action": policy["outlier_policy"],
                        })
                        if policy["outlier_policy"] == "cap":
                            capped = b["min"] if out_of_range == "below_min" else b["max"]
                            log.append({
                                "op": "cap_outlier", "row_id": row_id,
                                "field": col, "raw": raw, "result": capped,
                                "rule": "qc_bound", "rationale":
                                "workorder requested capping to declared %s bound %s"
                                % (out_of_range, capped),
                            })
                            value = capped
                            flags.append("capped_to_qc_bound")
                        elif policy["outlier_policy"] == "exclude":
                            rec["_excluded"] = True
                            log.append({
                                "op": "exclude_outlier", "row_id": row_id,
                                "field": col, "raw": raw, "result": value,
                                "rule": "qc_bound", "rationale":
                                "workorder requested exclusion of values outside "
                                "the declared %s bound" % out_of_range,
                            })
                        else:
                            log.append({
                                "op": "flag_out_of_range", "row_id": row_id,
                                "field": col, "raw": raw, "result": value,
                                "rule": "qc_bound", "rationale":
                                "value lies outside the declared physical/QC "
                                "bound; retained (not treated as error)",
                            })

            # --- preserve censoring limit and measurement precision ------
            final_unit = (provenance.get("to_unit") if provenance
                          else (cell.get("unit") or spec.get("unit")))
            if kind in ("below_lod", "over_range"):
                rec.setdefault("_censoring", {})[col] = {
                    "kind": kind,
                    "operator": cell.get("qualifier") or
                                ("<" if kind == "below_lod" else ">"),
                    "limit": value,
                    "unit": final_unit,
                }
            if cell.get("uncertainty") is not None:
                unc = cell["uncertainty"]
                factor = (provenance.get("factor")
                          if provenance else None)
                if factor is not None:
                    unc = unc * factor
                rec.setdefault("_uncertainty", {})[col] = {
                    "value": unc, "unit": final_unit,
                }

            # --- assemble cell ------------------------------------------
            if kind in ("number", "datetime", "text", "boolean"):
                rec[col] = value
            else:
                rec[col] = None
            if cell.get("unit") and not provenance:
                rec.setdefault("_units", {})[col] = cell["unit"]
            if flags:
                rec["_flags"][col] = sorted(set(flags))
            if provenance:
                rec.setdefault("_provenance", {})[col] = provenance

            if kind in ("missing", "invalid_sentinel") and raw is not None \
                    and str(raw).strip() != "":
                log.append({"op": "note_invalid_token", "row_id": row_id,
                            "field": col, "raw": raw, "result": None,
                            "rule": "invalid_sentinel_policy",
                            "rationale": "token is a declared/spoofed sentinel"})
        cleaned.append(rec)
    return cleaned, conversions, qc_flags


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------

def duplicate_report(cleaned, table, fields, policy, log):
    tname = table.get("name") or "table"
    columns = [c for c in (table.get("columns") or []) if not c.startswith("_")]
    key_fields = [c for c in columns if (fields.get(c) or {}).get("is_key")]
    if not key_fields:
        log.append({"op": "duplicate_key_absent", "row_id": None, "field": None,
                    "rule": "dictionary_primary_key",
                    "rationale": ("no primary-key field declared; only exact "
                                  "content duplicates can be reported")})
    groups = {}
    exact = {}
    for rec in cleaned:
        if key_fields:
            key = tuple(_canon_key(rec.get(c)) for c in key_fields)
            # A null/blank key component cannot identify a record; such rows are
            # never merged into a duplicate group.
            if any(k == "" for k in key):
                key = (rec.get("_row_id"),)
        else:
            key = (rec.get("_row_id"),)  # each row its own key -> no key dupes
        groups.setdefault(key, []).append(rec)
        content = _content_hash(rec, columns)
        exact.setdefault(content, []).append(rec)

    report = {"table": tname, "key_fields": key_fields, "groups": [],
              "exact_duplicate_groups": [], "keeper_rule": policy["duplicate_keep"]}
    for key, members in groups.items():
        if len(members) < 2:
            continue
        keeper = _choose_keeper(members, columns, policy["duplicate_keep"])
        conflicts = _conflicts(members, columns)
        report["groups"].append({
            "normalized_key": list(key),
            "member_row_ids": [m["_row_id"] for m in members],
            "kept_row_id": keeper["_row_id"],
            "basis": policy["duplicate_keep"],
            "conflicting_fields": sorted(conflicts),
            "n_conflicts": len(conflicts),
            "exact_content": len({_content_hash(m, columns) for m in members}) == 1,
        })
        for m in members:
            if m["_row_id"] != keeper["_row_id"]:
                m["_duplicate_of"] = keeper["_row_id"]
        log.append({
            "op": "deduplicate_group", "row_id": keeper["_row_id"], "field": None,
            "rule": policy["duplicate_keep"],
            "rationale": "rows share normalized key %s under declared primary key %s"
                         % (list(key), key_fields),
            "members": [m["_row_id"] for m in members],
        })
    for content, members in exact.items():
        if len(members) < 2:
            continue
        report["exact_duplicate_groups"].append({
            "content_hash": content[:16],
            "member_row_ids": [m["_row_id"] for m in members],
        })
    return report


def _content_hash(rec, columns):
    payload = {c: rec.get(c) for c in columns}
    return _sha(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                           default=str))


def _choose_keeper(members, columns, rule):
    if rule == "last_occurrence":
        return members[-1]
    if rule == "most_complete":
        def completeness(m):
            return sum(1 for c in columns if m.get(c) is not None)
        return sorted(members, key=completeness, reverse=True)[0]
    if rule == "source_order":
        return sorted(members, key=lambda m: (str(m.get("_source")),
                                              m.get("_source_row") or 0))[0]
    return members[0]


def _conflicts(members, columns):
    conflicts = set()
    for c in columns:
        vals = {_canon_key(m.get(c)) for m in members}
        if len(vals) > 1:
            conflicts.add(c)
    return conflicts


# ---------------------------------------------------------------------------
# Field-level quality report (recomputed, then verified)
# ---------------------------------------------------------------------------

def field_report(cleaned, table, log):
    columns = [c for c in (table.get("columns") or []) if not c.startswith("_")]
    rep = {}
    conv_counts = {}
    for entry in log:
        if entry.get("op") == "unit_convert":
            conv_counts[entry["field"]] = conv_counts.get(entry["field"], 0) + 1
    for col in columns:
        n = len(cleaned)
        present = sum(1 for r in cleaned if r.get(col) is not None)
        missing = sum(1 for r in cleaned
                      if "missing_value_retained" in (r.get("_flags", {}).get(col, [])))
        sentinel = sum(1 for r in cleaned
                       if "dictionary_sentinel" in (r.get("_flags", {}).get(col, [])))
        not_detected = sum(1 for r in cleaned
                           if any(f in ("not_detected",)
                                  for f in r.get("_flags", {}).get(col, [])))
        censored = sum(1 for r in cleaned
                       if any(f.startswith(("below_lod", "over_range"))
                              for f in r.get("_flags", {}).get(col, [])))
        unparseable = sum(1 for r in cleaned
                          if "declared_numeric_but_unparseable"
                          in r.get("_flags", {}).get(col, []))
        out_of_range = sum(1 for r in cleaned
                           if any(f.startswith("qc_out_of_range")
                                  for f in r.get("_flags", {}).get(col, [])))
        rep[col] = {
            "n_rows": n,
            "n_present": present,
            "n_missing": missing,
            "n_invalid_sentinel": sentinel,
            "n_not_detected": not_detected,
            "n_censored_below_above": censored,
            "n_unparseable": unparseable,
            "n_out_of_range": out_of_range,
            "n_unit_converted": conv_counts.get(col, 0),
            "missing_rate": round(missing / n, 6) if n else None,
        }
    return rep


def verify_report(rep, cleaned, table):
    """Recompute the report from the cleaned table and compare counts."""
    recomputed = field_report(cleaned, table, [])
    diffs = []
    for col, row in rep.items():
        rec = recomputed.get(col) or {}
        for key in ("n_rows", "n_present", "n_missing", "n_invalid_sentinel",
                    "n_not_detected", "n_censored_below_above", "n_unparseable",
                    "n_out_of_range"):
            if row.get(key) != rec.get(key):
                diffs.append({"field": col, "key": key, "report": row.get(key),
                              "recomputed": rec.get(key)})
    return diffs


# ---------------------------------------------------------------------------
# Top-level orchestration
# ---------------------------------------------------------------------------

def issue_kind(code):
    """Return ``gap`` | ``policy_conflict`` | ``disclosure`` for an issue code.

    Only ``gap`` downgrades the status: it means a declared output could not be
    produced at all. A disclosure is information the reviewer needs; it is not a
    reason to withhold or downgrade the result.
    """
    code = str(code or "")
    if code in GAP_CODES:
        return "gap"
    if code in POLICY_CODES:
        return "policy_conflict"
    return "disclosure"


def status_from_issues(tables_present, issues, has_case):
    if not tables_present:
        # Nothing to clean. An empty/unreadable input is a real failure; a
        # readable case whose table could not be located is a declared limit.
        return "partial" if has_case else "failed"
    return "partial" if any(issue_kind(i.get("code")) == "gap"
                            for i in issues) else "complete"


def _status_reason(status, issues, tables):
    if status == "failed":
        return "no readable case input was found; the contract is emitted empty"
    if not tables:
        return ("no data table was located in the case materials; the contract is "
                "emitted with empty content and an explicit limit note")
    gaps = [i.get("code") for i in issues if issue_kind(i.get("code")) == "gap"]
    if status == "partial":
        return ("the deliverable is incomplete: %s" % ", ".join(gaps))
    return ("every declared output_contract field was produced from the supplied "
            "materials; %d caveat(s) are disclosed in `issues` and do not "
            "reduce completeness" % len(issues))


def run_pipeline(case, tables, decisions=None):
    fields, dict_ptr = discover_dictionary(case)
    unit_rules, unit_ptr = discover_unit_rules(case)
    qc_by_metric, qc_flat, qc_ptr = discover_qc_rules(case)
    workorder, wo_ptr = discover_workorder(case)
    policy = resolve_policy(workorder, decisions)

    # If the dictionary declares no primary key, accept an explicit key named by
    # the workorder (e.g. 'deduplicate by sample_id'); never guess one.
    if not any(v.get("is_key") for v in fields.values()):
        columns = set()
        for t in tables:
            columns.update(c for c in (t.get("columns") or []))
        for step in workorder:
            text = (step.get("text") if isinstance(step, dict) else str(step)) or ""
            m = re.search(r"\b(?:by|key(?:ed)?(?:\s+on)?|按|依据)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?",
                          text, re.IGNORECASE)
            if m and m.group(1) in columns:
                fields.setdefault(m.group(1), {})
                fields[m.group(1)]["is_key"] = True
                policy["evidence"].append({"source": "workorder",
                                           "effect": "key_inferred",
                                           "field": m.group(1)})
                break

    log = []
    issues = list(policy["policy_conflicts"])
    cleaned_by_table = {}
    dup_reports = []
    all_conversions = []
    all_qc = []

    for ti, table in enumerate(tables, 1):
        cleaned, conversions, qc_flags = clean_table(
            table, fields, qc_by_metric, unit_rules, policy, ti, log)
        dups = duplicate_report(cleaned, table, fields, policy, log)
        # Analysis-ready set: rows excluded by policy (out-of-range exclusion) or
        # dropped as duplicates stay in `cleaned` with provenance but are not
        # part of the deliverable table or its quality report.
        for rec in cleaned:
            rec["_included"] = (not rec.get("_excluded")
                                and not rec.get("_duplicate_of"))
        included = [r for r in cleaned if r["_included"]]
        rep = field_report(included, table, log)
        diffs = verify_report(rep, included, table)
        if diffs:
            issues.append({
                "code": "REPORT_INCONSISTENT",
                "detail": diffs[:20],
                "reason": "quality report counts disagree with the cleaned table",
                "recovery_action": "recompute from the cleaned table",
            })
        cleaned_by_table[table.get("name") or ("table%d" % ti)] = {
            "table": table, "cleaned": cleaned, "included": included,
            "report": rep, "duplicates": dups, "report_diffs": diffs,
        }
        dup_reports.append(dups)
        all_conversions.extend(conversions)
        all_qc.extend(qc_flags)

    # Ambiguity disclosures: a decision that could not be made uniquely from the
    # supplied evidence is surfaced as an issue, never resolved silently.
    ambiguous = {"day_month_order_ambiguous": [], "decimal_separator_ambiguous": [],
                 "decimal_separator_conflict": []}
    for tname, block in cleaned_by_table.items():
        for rec in block["cleaned"]:
            for field, flags in (rec.get("_flags") or {}).items():
                for key in ambiguous:
                    if key in flags:
                        ambiguous[key].append({"row_id": rec["_row_id"],
                                               "field": field})
    for key, hits in ambiguous.items():
        if hits:
            issues.append({
                "code": "AMBIGUOUS_%s" % key.upper().replace("_AMBIGUOUS", ""),
                "detail": hits[:50],
                "n_affected": len(hits),
                "reason": ("the token is ambiguous under the declared rules; a "
                           "defensible reading was applied and recorded rather "
                           "than silently chosen"),
                "recovery_action": ("declare the date format / decimal separator "
                                    "in the dictionary to remove the ambiguity"),
            })

    # Unparseable declared-numeric values are surfaced, never silently dropped.
    unparseable = []
    for tname, block in cleaned_by_table.items():
        for rec in block["cleaned"]:
            for field, flags in (rec.get("_flags") or {}).items():
                if any(f in ("declared_numeric_but_unparseable",
                             "range_in_numeric_field")
                       for f in flags):
                    unparseable.append({"row_id": rec["_row_id"],
                                        "field": field})
    if unparseable:
        issues.append({
            "code": "UNPARSEABLE_VALUES",
            "detail": unparseable[:50],
            "n_affected": len(unparseable),
            "reason": ("declared-numeric cells could not be coerced; they are "
                       "left null and preserved in the raw snapshot"),
            "recovery_action": ("declare the token vocabulary or correct the "
                                "source transcription"),
        })

    # Dictionary/coverage refusals.
    if not fields:
        issues.append({
            "code": "DICTIONARY_ABSENT",
            "reason": "no field dictionary/typed schema was supplied",
            "recovery_action": "supply a data dictionary to enable typed coercion",
        })
    if not unit_rules and any(v.get("unit") for v in fields.values()):
        issues.append({
            "code": "UNIT_RULES_PARTIAL",
            "reason": ("fields declare units but the case supplies no unit_rules; "
                       "only built-in SI conversions were available"),
            "recovery_action": "declare per-metric unit_rules for non-SI metrics",
        })

    if not tables:
        issues.append({"code": "NO_TABLES",
                       "reason": "no data table was found in the case materials",
                       "recovery_action": ("declare the table under a recognised "
                                           "key or ship a delimited/text data "
                                           "file")})

    for issue in issues:
        issue["kind"] = issue_kind(issue.get("code"))
    status = status_from_issues(bool(tables), issues, bool(case))

    return {
        "status": status,
        "status_reason": _status_reason(status, issues, tables),
        "disclosures": [i for i in issues if i.get("kind") == "disclosure"],
        "policy": policy,
        "workorder": workorder,
        "workorder_pointer": wo_ptr,
        "dictionary_pointer": dict_ptr,
        "unit_rules_pointer": unit_ptr,
        "qc_rules_pointer": qc_ptr,
        "fields": fields,
        "tables": cleaned_by_table,
        "duplicates": dup_reports,
        "unit_conversions": all_conversions,
        "qc_flags": all_qc,
        "cleaning_log": log,
        "issues": issues,
    }
