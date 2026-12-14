#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cleaning -- auditable missing / duplicate / outlier handling.

Every rule is explicit and every rule reports what it changed.  Nothing is
deleted, imputed or winsorised by default, and nothing is ever treated as a
zero.  The returned ledger is machine readable so the report can show the
before/after sample size of each decision.

Standard library only.
"""

from __future__ import annotations

import math

from data_io import is_missing, split_number_unit, to_float

DEFAULT_IQR_K = 1.5
DEFAULT_MAD_Z = 3.5
DEFAULT_Z = 3.0
MAX_MISSING_FRACTION = 0.5

MISSING_POLICIES = ("complete_case", "available_case", "drop_rows", "keep")
DUPLICATE_POLICIES = ("keep", "drop_exact", "collapse")
OUTLIER_RULES = ("iqr", "mad", "zscore")
OUTLIER_POLICIES = ("flag_only", "winsorize", "remove")


def quantile(sorted_values, q):
    """Linear-interpolation quantile (type 7), matching common software."""
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return sorted_values[0]
    pos = (n - 1) * q
    low = int(math.floor(pos))
    high = int(math.ceil(pos))
    if low == high:
        return sorted_values[low]
    frac = pos - low
    return sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac


def numeric_values(records, column):
    """The numeric values of a column, including "25.27 MPa"-style entries.

    The strict parse is tried first (so a value the cleaning ledger already
    accepted is used unchanged); a value that only parses as "number + unit"
    text is read through the same split the statistics use, so an outlier rule
    declared on a unit-suffixed measurement is not silently a no-op.
    """
    out = []
    for record in records:
        value = to_float(record.get(column))
        if value is None and not is_missing(record.get(column)):
            value = split_number_unit(record.get(column))[0]
        if value is not None:
            out.append(value)
    return out


def flag_outliers(values, rule="iqr", k=None, threshold=None):
    """Return a boolean list aligned with ``values`` using the named rule."""
    flags = [False] * len(values)
    if not values:
        return flags, {"note": "no numeric values were available to screen"}
    if rule == "iqr":
        kk = DEFAULT_IQR_K if k is None else k
        values_sorted = sorted(values)
        q1 = quantile(values_sorted, 0.25)
        q3 = quantile(values_sorted, 0.75)
        iqr = q3 - q1
        low, high = q1 - kk * iqr, q3 + kk * iqr
        for i, v in enumerate(values):
            flags[i] = v < low or v > high
        bounds = {"q1": q1, "q3": q3, "iqr": iqr, "lower": low, "upper": high, "k": kk}
    elif rule == "mad":
        thresh = DEFAULT_MAD_Z if threshold is None else threshold
        med = quantile(sorted(values), 0.5)
        deviations = sorted(abs(v - med) for v in values)
        mad = quantile(deviations, 0.5)
        if mad == 0:
            bounds = {"median": med, "mad": 0.0, "threshold": thresh,
                      "note": "MAD is zero; no value can be flagged"}
            return flags, bounds
        for i, v in enumerate(values):
            flags[i] = abs(0.6745 * (v - med) / mad) > thresh
        bounds = {"median": med, "mad": mad, "threshold": thresh}
    elif rule == "zscore":
        thresh = DEFAULT_Z if threshold is None else threshold
        mean = sum(values) / len(values)
        var = sum((v - mean) ** 2 for v in values) / (len(values) - 1) if len(values) > 1 else 0.0
        sd = math.sqrt(var)
        if sd == 0:
            bounds = {"mean": mean, "sd": 0.0, "threshold": thresh,
                      "note": "standard deviation is zero; no value can be flagged"}
            return flags, bounds
        for i, v in enumerate(values):
            flags[i] = abs((v - mean) / sd) > thresh
        bounds = {"mean": mean, "sd": sd, "threshold": thresh}
    else:
        raise ValueError("unknown outlier rule: %s" % rule)
    return flags, bounds


def winsorize(values, flags):
    """Clamp flagged values to the nearest unflagged value on each side."""
    out = list(values)
    kept = [v for v, f in zip(values, flags) if not f]
    if not kept:
        return out
    low, high = min(kept), max(kept)
    for i, (v, f) in enumerate(zip(values, flags)):
        if f:
            out[i] = low if v < low else high if v > high else v
    return out


def detect_duplicates(records, key_columns=None):
    """Count duplicate rows under a full-row or declared-key definition."""
    columns = key_columns or (list(records[0].keys()) if records else [])
    seen = set()
    duplicate_indices = []
    for i, record in enumerate(records):
        key = tuple("" if is_missing(record.get(c)) else str(record.get(c)).strip()
                    for c in columns)
        if key in seen:
            duplicate_indices.append(i)
        else:
            seen.add(key)
    return {
        "key_columns": list(columns),
        "n_rows": len(records),
        "n_duplicate_rows": len(duplicate_indices),
        "n_unique_rows": len(records) - len(duplicate_indices),
        "duplicate_indices": duplicate_indices,
    }


def clean_dataset(records, cleaning, outcome_columns=None):
    """Apply a cleaning spec, returning records, a ledger and warnings.

    ``cleaning`` keys: ``missing`` (dict), ``duplicates`` (dict), ``outliers``
    (list of dicts).  An absent key means the neutral policy: report only.
    """
    cleaning = cleaning or {}
    ledger = []
    warnings = []
    outcome_columns = outcome_columns or []

    # Raw missingness is measured before any policy runs, so a column that is
    # mostly absent is flagged even when complete-case silently drops it.
    miss_cfg = cleaning.get("missing") or {}
    scan_columns = list(miss_cfg.get("columns") or [])
    for column in outcome_columns:
        if column not in scan_columns:
            scan_columns.append(column)
    for column in scan_columns:
        total = len(records)
        missing = sum(1 for r in records if is_missing(r.get(column)))
        if total and missing / total > MAX_MISSING_FRACTION:
            warnings.append(
                "column %r is %.0f%% missing before cleaning; inference on it "
                "is not supported without an explicit imputation policy"
                % (column, 100.0 * missing / total))

    # ---- duplicates first (they change the effective sample size most) ----
    dup_spec = cleaning.get("duplicates") or {}
    dup_key = dup_spec.get("key_columns")
    duplicates = detect_duplicates(records, dup_key)
    dup_policy = dup_spec.get("policy", "keep")
    if dup_policy not in DUPLICATE_POLICIES:
        warnings.append("unknown duplicate policy %r; treated as keep" % dup_policy)
        dup_policy = "keep"
    dup_entry = {
        "step": "duplicates",
        "policy": dup_policy,
        "key_columns": duplicates["key_columns"],
        "n_rows_before": duplicates["n_rows"],
        "n_duplicate_rows": duplicates["n_duplicate_rows"],
        "n_unique_rows": duplicates["n_unique_rows"],
        "rationale": dup_spec.get("rationale"),
        "rows_removed": 0,
    }
    if dup_policy == "drop_exact" and duplicates["duplicate_indices"]:
        drop = set(duplicates["duplicate_indices"])
        records = [r for i, r in enumerate(records) if i not in drop]
        dup_entry["rows_removed"] = len(drop)
    elif dup_policy == "collapse" and duplicates["duplicate_indices"]:
        # collapse keeps the first occurrence and records that identical rows
        # were folded, without averaging anything.
        drop = set(duplicates["duplicate_indices"])
        records = [r for i, r in enumerate(records) if i not in drop]
        dup_entry["rows_removed"] = len(drop)
        dup_entry["note"] = "collapse keeps the first occurrence of each key"
    ledger.append(dup_entry)

    # ---- outliers (flag, optionally winsorise/remove) ----
    outlier_entries = []
    for spec in (cleaning.get("outliers") or []):
        column = spec.get("column")
        if column is None:
            warnings.append("outlier rule without a column was ignored")
            continue
        values = numeric_values(records, column)
        if not values:
            outlier_entries.append({"step": "outliers", "column": column,
                                    "status": "no_numeric_values"})
            continue
        rule = spec.get("rule", "iqr")
        flags, bounds = flag_outliers(values, rule, spec.get("k"),
                                      spec.get("threshold"))
        policy = spec.get("policy", "flag_only")
        if policy not in OUTLIER_POLICIES:
            warnings.append("unknown outlier policy %r for %s; treated as flag_only"
                            % (policy, column))
            policy = "flag_only"
        entry = {
            "step": "outliers",
            "column": column,
            "rule": rule,
            "policy": policy,
            "bounds": bounds,
            "n_values": len(values),
            "n_flagged": sum(1 for f in flags if f),
            "flagged_examples": [v for v, f in zip(values, flags) if f][:10],
            "rationale": spec.get("rationale"),
            "rows_changed": 0,
            "sensitivity_required": policy in ("remove", "winsorize"),
        }
        if policy in ("remove", "winsorize") and column in outcome_columns \
                and not spec.get("rationale"):
            warnings.append("outlier policy %r for outcome column %r has no "
                            "declared rationale" % (policy, column))
        if policy == "winsorize" and entry["n_flagged"]:
            positions = [i for i, r in enumerate(records)
                         if to_float(r.get(column)) is not None]
            replaced = winsorize(values, flags)
            for pos, value in zip(positions, replaced):
                if to_float(records[pos].get(column)) != value:
                    records[pos] = dict(records[pos])
                    records[pos][column] = value
                    entry["rows_changed"] += 1
        elif policy == "remove" and entry["n_flagged"]:
            flagged_values = set()
            for v, f in zip(values, flags):
                if f:
                    flagged_values.add(v)
            kept = []
            removed = 0
            for record in records:
                value = to_float(record.get(column))
                if value is not None and value in flagged_values:
                    removed += 1
                    continue
                kept.append(record)
            records = kept
            entry["rows_changed"] = removed
            entry["note"] = ("removal matches flagged numeric values exactly; "
                             "non-numeric rows are retained")
        outlier_entries.append(entry)
    ledger.extend(outlier_entries)

    # ---- missing values (last, after the sample size changed) ----
    miss_spec = cleaning.get("missing") or {}
    miss_policy = miss_spec.get("policy", "complete_case")
    if miss_policy not in MISSING_POLICIES:
        warnings.append("unknown missing policy %r; treated as complete_case" % miss_policy)
        miss_policy = "complete_case"
    columns = miss_spec.get("columns") or []
    if miss_policy in ("complete_case", "drop_rows") and columns:
        before = len(records)
        kept = [r for r in records
                if all(not is_missing(r.get(c)) for c in columns)]
        miss_entry = {
            "step": "missing",
            "policy": miss_policy,
            "columns": list(columns),
            "n_rows_before": before,
            "n_rows_after": len(kept),
            "rows_removed": before - len(kept),
            "rationale": miss_spec.get("rationale"),
            "note": "missing values are never replaced by zero",
        }
        records = kept
    else:
        per_column = {}
        for column in columns:
            total = len(records)
            missing = sum(1 for r in records if is_missing(r.get(column)))
            per_column[column] = {"n_total": total, "n_missing": missing,
                                  "missing_fraction": missing / total if total else None}
        miss_entry = {
            "step": "missing",
            "policy": miss_policy,
            "columns": list(columns),
            "per_column": per_column,
            "rationale": miss_spec.get("rationale"),
            "note": "values were left untouched; any analysis that needs a "
                    "complete column must declare a policy",
        }
    ledger.append(miss_entry)

    # ---- high-missingness guard (post-policy) ----
    for column, stats in (miss_entry.get("per_column") or {}).items():
        frac = stats.get("missing_fraction")
        if frac is not None and frac > MAX_MISSING_FRACTION:
            message = ("column %r is %.0f%% missing; inference on it is "
                       "not supported without an explicit imputation policy"
                       % (column, 100.0 * frac))
            if not any("missing" in w and column in w for w in warnings):
                warnings.append(message)

    return records, ledger, warnings
