#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stats -- an assumption-audited statistical analysis engine (stdlib only).

Subcommands::

    inspect   describe the case, its output contract and every data file
    prepare   write an inspection report and a spec.json scaffold
    analyze   clean the data, select tests from measured properties, run them,
              and write result.json + analysis_log.json + REPORT.md
    validate  re-check contract compliance, determinism and refusals
    render    rebuild REPORT.md from the written artifacts

The engine never treats a missing value as zero, never runs a parametric test
whose assumptions it has not measured, never reports a p value without an effect
size and interval, and never writes a "significant" verdict that ignores the
declared practical threshold.  When the data cannot support an inference it says
so and records the reason.
"""

from __future__ import annotations

import argparse
import csv
import io
import hashlib
import platform
import json
import math
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import analysis_methods as am          # noqa: E402
import cleaning as cl                  # noqa: E402
import data_io as dio                  # noqa: E402
import figures as fig                  # noqa: E402
from distributions import norm_sf      # noqa: E402

VERSION = "1.0.0"
ENGINE = "stats.py"

CONTRACT_NAMES = {
    "outputcontract", "outputschema", "resultcontract", "resultsschema",
    "resultcontractspointer", "contract", "expectedoutput", "outputformat",
    "responseschema", "resultformat", "output", "requiredoutput",
}

DEFAULT_ALPHA = 0.05
DEFAULT_SEED = 20261213
DEFAULT_BOOTSTRAP = 2000

# Post hoc work bounds.  A multi-group case can declare dozens of pairs, so the
# per-pair resample budget and the pairwise-shift grid are bounded while the
# point estimates and the analytic intervals stay exact.
PAIRWISE_BOOTSTRAP_MAX = 400
PAIRWISE_SHIFT_MAX_PAIRS = 2500
DEFAULT_MAX_MISSING = 0.5
DEFAULT_MIN_GROUP_N = 2
PARAMETRIC_MIN_N = 30  # for the CLT route when normality is not detected


# ---------------------------------------------------------------------------
# JSON / text utilities
# ---------------------------------------------------------------------------


def json_safe(value, depth=0):
    if depth > 40:
        return None
    if isinstance(value, dict):
        return {str(k): json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v, depth + 1) for v in value]
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return value
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return str(value)


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(json_safe(obj), ensure_ascii=False, indent=2,
                                sort_keys=True) + "\n")


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------
# Case + contract
# ---------------------------------------------------------------------------


def load_case(input_dir):
    path = os.path.join(input_dir, "case.json")
    state = {"path": path, "present": os.path.isfile(path), "error": None}
    if not state["present"]:
        return {}, state
    try:
        with open(path, "r", encoding="utf-8") as handle:
            case = json.load(handle)
    except (OSError, ValueError) as exc:
        state["error"] = "case.json unreadable: %s" % exc
        return {}, state
    if not isinstance(case, dict):
        state["error"] = "case.json is not an object"
        return {}, state
    return case, state


def find_contract(case):
    """Locate the case's declared output contract.

    Both schema objects and plain lists of declared fields are accepted: a case
    may state its deliverables as ``{"required": [...], "properties": {...}}``
    or simply as ``["analysis_result", "exceptions"]`` (a rubric-style list of
    field names).
    """
    if not isinstance(case, dict):
        return None, None
    for key, value in case.items():
        if norm_key(key) in CONTRACT_NAMES and isinstance(value, (dict, list)):
            return value, "/" + str(key)
    found = {"value": None, "path": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for k, v in value.items():
                if norm_key(k) in CONTRACT_NAMES and isinstance(v, (dict, list)):
                    found["value"], found["path"] = v, pointer + "/" + str(k)
                    return
            for k, v in value.items():
                walk(v, pointer + "/" + str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, pointer + "/" + str(i))

    walk(case, "")
    return found["value"], found["path"]


def _declared_from_list(contract):
    """Turn a list-shaped contract into ``{field: declared}``.

    Items may be names or objects carrying the field name under ``field`` /
    ``name`` / ``key`` / ``id`` / ``title`` / ``path``.
    """
    out = {}
    for item in contract:
        name = None
        declared = None
        if isinstance(item, str):
            name = item.strip()
        elif isinstance(item, dict):
            for key in ("field", "name", "key", "id", "title", "path"):
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    name = candidate.strip()
                    break
            declared = item
        if name:
            out[name] = declared
    return out


def contract_fields(contract):
    if not contract:
        return {}
    if isinstance(contract, list):
        return _declared_from_list(contract)
    if isinstance(contract, dict) and isinstance(contract.get("fields"), dict):
        return dict(contract["fields"])
    props = contract.get("properties") if isinstance(contract, dict) else None
    if isinstance(props, dict):
        return dict(props)
    out = {}
    for key, value in contract.items():
        if key in {"required", "additionalProperties", "type", "description",
                   "title", "examples"}:
            continue
        out[key] = value
    return out


def contract_required(contract):
    if not contract:
        return []
    if isinstance(contract, list):
        # A bare list of declared deliverables: every item is a required field
        # unless the item itself opts out with ``required: false``.
        required = []
        for item in contract:
            name = None
            if isinstance(item, str):
                name = item.strip()
            elif isinstance(item, dict) and item.get("required") is not False:
                for key in ("field", "name", "key", "id", "title", "path"):
                    candidate = item.get(key)
                    if isinstance(candidate, str) and candidate.strip():
                        name = candidate.strip()
                        break
            if name:
                required.append(name)
        return required
    required = contract.get("required") if isinstance(contract, dict) else None
    if isinstance(required, list):
        return [str(x) for x in required]
    return []


def case_id_of(case):
    for key, value in (case or {}).items():
        if norm_key(key) == "caseid" and isinstance(value, (str, int)):
            return str(value)
    return None


# ---------------------------------------------------------------------------
# Dataset loading
# ---------------------------------------------------------------------------


def resolve_path(input_dir, relative):
    candidate = os.path.join(input_dir, relative)
    if os.path.isfile(candidate):
        return candidate
    # tolerate a path given from the case root
    base = os.path.basename(relative)
    for dirpath, _dirs, files in os.walk(input_dir):
        if base in files:
            return os.path.join(dirpath, base)
    return None


def load_dataset(spec, input_dir):
    dataset = spec.get("dataset") or {}
    rel = dataset.get("path")
    meta = {"requested_path": rel, "resolved_path": None, "table": None,
            "query": None, "sha256": None, "bytes": None, "n_rows": None,
            "n_columns": None, "status": "not_loaded", "error": None}
    if not rel:
        meta["status"] = "no_dataset_declared"
        return None, meta
    path = resolve_path(input_dir, rel)
    if not path:
        meta["status"] = "data_missing"
        meta["error"] = "dataset path %r not found under the input directory" % rel
        return None, meta
    meta["resolved_path"] = os.path.relpath(path, input_dir)
    try:
        meta["sha256"] = dio.sha256_file(path)
        meta["bytes"] = os.path.getsize(path)
        table = dio.load_table(path, dataset.get("table"), dataset.get("query"),
                               dataset.get("delimiter"))
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed
        meta["status"] = "load_failed"
        meta["error"] = "%s: %s" % (type(exc).__name__, exc)
        return None, meta
    meta["status"] = "loaded"
    meta["table"] = table.table_name
    meta["query"] = table.query
    meta["n_rows"] = table.n_rows
    meta["n_columns"] = len(table.headers)
    meta["columns"] = list(table.headers)
    comments = getattr(table, "comments", None)
    if comments:
        # Recorded, never silent: these lines were not tabular data.
        meta["comment_lines"] = len(comments)
        meta["comments"] = list(comments[:5])
    if table.query:
        meta["read_only"] = True
    return table, meta


# ---------------------------------------------------------------------------
# Units / roles
# ---------------------------------------------------------------------------


def unit_for(spec, column, profiles):
    units = spec.get("units") or {}
    if column in units and units[column]:
        return {"unit": units[column], "source": "spec.units"}
    profile = profiles.get(column) or {}
    if profile.get("units_seen"):
        return {"unit": profile["units_seen"][0],
                "source": "parsed from values",
                "conflict": profile.get("unit_conflict", False),
                "units_seen": profile["units_seen"]}
    if profile.get("unit_from_header"):
        return {"unit": profile["unit_from_header"], "source": "parsed from header"}
    return {"unit": None, "source": "unknown",
            "note": "the case does not state a unit for this field"}


def values_of(records, column, numeric=True):
    out = []
    for record in records:
        value = record.get(column)
        if numeric:
            number = dio.to_float(value)
            if number is None and not dio.is_missing(value):
                number = dio.split_number_unit(value)[0]
            out.append(number)
        else:
            out.append(None if dio.is_missing(value) else value)
    return out


def paired_values(records, left, right):
    xs, ys = [], []
    for record in records:
        a = dio.to_float(record.get(left))
        b = dio.to_float(record.get(right))
        if a is None or b is None:
            a2 = dio.split_number_unit(record.get(left))[0]
            b2 = dio.split_number_unit(record.get(right))[0]
            a = a if a is not None else a2
            b = b if b is not None else b2
        if a is not None and b is not None:
            xs.append(a)
            ys.append(b)
    return xs, ys


def grouped_values(records, outcome, group, levels=None):
    groups = {}
    for record in records:
        label = record.get(group)
        if dio.is_missing(label):
            continue
        label = str(label).strip()
        if levels is not None and label not in levels:
            continue
        value = dio.to_float(record.get(outcome))
        if value is None:
            value = dio.split_number_unit(record.get(outcome))[0]
        groups.setdefault(label, []).append(value)
    return {label: [v for v in vals if v is not None] for label, vals in groups.items()}


# ---------------------------------------------------------------------------
# Test selection
# ---------------------------------------------------------------------------


def _normality_summary(normality, group_name):
    return {"group": group_name, "n": normality.get("n"),
            "test": normality.get("primary_test"),
            "p_value": normality.get("p_value"),
            "verdict": normality.get("verdict"),
            "assumption_met": normality.get("assumption_met")}


def _independent_properties(groups, alpha):
    props = {"counts": {k: len(v) for k, v in groups.items()},
             "zero_variance": {k: (am._variance(v, 1) == 0 if len(v) > 1 else None)
                               for k, v in groups.items()},
             "normality": {k: am.normality_check(v, alpha) for k, v in groups.items()},
             "levene": am.levene(list(groups.values())),
             "variance_ratio": am.variance_ratio(list(groups.values()))}
    return props


def select_independent(groups, candidates, alpha):
    labels = list(groups)
    x, y = groups[labels[0]], groups[labels[1]]
    props = _independent_properties(groups, alpha)
    n1, n2 = len(x), len(y)
    norm_ok = all(p.get("assumption_met") for p in props["normality"].values())
    norm_known = all(p.get("assumption_met") is not None
                     for p in props["normality"].values())
    levene_p = (props["levene"] or {}).get("p_value")
    homo = (levene_p is None) or (levene_p >= alpha)
    large_n = min(n1, n2) >= PARAMETRIC_MIN_N
    zero_var = any(props["zero_variance"][k] for k in labels)

    decisions = []
    chosen = None
    for name in candidates:
        ok, reasons = False, []
        if name == "student_t":
            if zero_var:
                reasons.append("a group has zero variance")
            if n1 < 2 or n2 < 2:
                reasons.append("fewer than two observations in a group")
            if not norm_known:
                reasons.append("normality could not be tested")
            elif not norm_ok and not large_n:
                reasons.append("normality not supported and n < %d" % PARAMETRIC_MIN_N)
            if levene_p is not None and levene_p < alpha:
                reasons.append("Levene p=%.4g < %.3g: variances are not homogeneous"
                               % (levene_p, alpha))
            ok = not reasons
        elif name == "welch_t":
            if zero_var:
                reasons.append("a group has zero variance")
            if n1 < 2 or n2 < 2:
                reasons.append("fewer than two observations in a group")
            if not norm_known:
                reasons.append("normality could not be tested")
            elif not norm_ok and not large_n:
                reasons.append("normality not supported and n < %d" % PARAMETRIC_MIN_N)
            ok = not reasons
        elif name == "mann_whitney":
            if n1 < 1 or n2 < 1:
                reasons.append("an empty group")
            distinct = len(set(x + y))
            if distinct < 2:
                reasons.append("all observations are identical")
            ok = not reasons
        else:
            reasons.append("unknown candidate test %r" % name)
        decisions.append({"test": name, "applicable": ok,
                          "rejected_because": reasons})
        if ok and chosen is None:
            chosen = name
    return chosen, decisions, props


def select_paired(differences, candidates, alpha):
    n = len(differences)
    normality = am.normality_check(differences, alpha)
    nonzero = [d for d in differences if d != 0]
    decisions = []
    chosen = None
    large_n = n >= PARAMETRIC_MIN_N
    zero_var = am._variance(differences, 1) == 0 if n > 1 else True
    for name in candidates:
        ok, reasons = False, []
        if name in ("paired_t", "one_sample_t"):
            if n < 2:
                reasons.append("fewer than two pairs")
            if zero_var:
                reasons.append("all paired differences are identical")
            if normality.get("assumption_met") is None:
                reasons.append("normality of the differences could not be tested")
            elif not normality.get("assumption_met") and not large_n:
                reasons.append("difference normality not supported and n < %d"
                               % PARAMETRIC_MIN_N)
            ok = not reasons
        elif name in ("wilcoxon_signed_rank", "wilcoxon_one_sample"):
            if len(nonzero) < 1:
                reasons.append("all paired differences are zero")
            ok = not reasons
        else:
            reasons.append("unknown candidate test %r" % name)
        decisions.append({"test": name, "applicable": ok, "rejected_because": reasons})
        if ok and chosen is None:
            chosen = name
    props = {"normality": normality, "n_pairs": n, "n_nonzero": len(nonzero),
             "zero_variance": zero_var}
    return chosen, decisions, props


def select_multi(groups, candidates, alpha):
    labels = list(groups)
    props = _independent_properties(groups, alpha)
    n_total = sum(len(v) for v in groups.values())
    norm_ok = all(p.get("assumption_met") for p in props["normality"].values())
    norm_known = all(p.get("assumption_met") is not None
                     for p in props["normality"].values())
    levene_p = (props["levene"] or {}).get("p_value")
    homo = (levene_p is None) or (levene_p >= alpha)
    large_n = all(len(v) >= PARAMETRIC_MIN_N for v in groups.values())
    zero_var = any(am._variance(v, 1) == 0 for v in groups.values() if len(v) > 1)
    decisions = []
    chosen = None
    for name in candidates:
        ok, reasons = False, []
        if name == "one_way_anova":
            if len(labels) < 2:
                reasons.append("fewer than two groups")
            if any(len(v) < 2 for v in groups.values()):
                reasons.append("a group has fewer than two observations")
            if zero_var:
                reasons.append("a group has zero variance")
            if not norm_known:
                reasons.append("normality could not be tested for every group")
            elif not norm_ok and not large_n:
                reasons.append("normality not supported for every group and not "
                               "all groups reach n=%d" % PARAMETRIC_MIN_N)
            if not homo:
                reasons.append("Levene p=%.4g < %.3g: variances are not homogeneous"
                               % (levene_p, alpha))
            ok = not reasons
        elif name == "kruskal_wallis":
            if len(labels) < 2:
                reasons.append("fewer than two groups")
            if n_total < 3:
                reasons.append("fewer than three observations")
            ok = not reasons
        else:
            reasons.append("unknown candidate test %r" % name)
        decisions.append({"test": name, "applicable": ok, "rejected_because": reasons})
        if ok and chosen is None:
            chosen = name
    return chosen, decisions, props


def select_association(x, y, candidates, alpha):
    n = len(x)
    nx = am.normality_check(x, alpha)
    ny = am.normality_check(y, alpha)
    decisions = []
    chosen = None
    norm_ok = nx.get("assumption_met") and ny.get("assumption_met")
    norm_known = nx.get("assumption_met") is not None and ny.get("assumption_met") is not None
    for name in candidates:
        ok, reasons = False, []
        if name == "pearson_r":
            if n < 3:
                reasons.append("fewer than three pairs")
            if am._variance(x, 1) == 0 or am._variance(y, 1) == 0:
                reasons.append("a variable has zero variance")
            if not norm_known:
                reasons.append("normality could not be tested")
            elif not norm_ok:
                reasons.append("normality not supported for at least one variable")
            ok = not reasons
        elif name in ("spearman_rho", "kendall_tau_b"):
            if n < 3:
                reasons.append("fewer than three pairs")
            ok = not reasons
        else:
            reasons.append("unknown candidate test %r" % name)
        decisions.append({"test": name, "applicable": ok, "rejected_because": reasons})
        if ok and chosen is None:
            chosen = name
    return chosen, decisions, {"normality_x": nx, "normality_y": ny}


def select_categorical(table, candidates, alpha):
    rows = len(table)
    cols = len(table[0]) if rows else 0
    chi2 = am.chi_square_independence(table)
    decisions = []
    chosen = None
    tiny = chi2.get("min_expected") is not None and chi2["min_expected"] < 5
    for name in candidates:
        ok, reasons = False, []
        if name == "chi_square":
            if rows < 2 or cols < 2:
                reasons.append("a contingency table needs at least 2x2 cells")
            if tiny and rows == 2 and cols == 2:
                reasons.append("a 2x2 cell has expected count %.3g < 5; Fisher's "
                               "exact test is the declared fallback"
                               % chi2["min_expected"])
            elif tiny:
                reasons.append("a cell has expected count %.3g < 5; the "
                               "chi-square approximation is unreliable"
                               % chi2["min_expected"])
            ok = not reasons
        elif name == "fishers_exact":
            if not (rows == 2 and cols == 2):
                reasons.append("Fisher's exact test is implemented for 2x2 only")
            ok = not reasons
        else:
            reasons.append("unknown candidate test %r" % name)
        decisions.append({"test": name, "applicable": ok, "rejected_because": reasons})
        if ok and chosen is None:
            chosen = name
    return chosen, decisions, {"chi_square": chi2,
                               "min_expected_below_5": bool(tiny)}


# ---------------------------------------------------------------------------
# Comparison execution
# ---------------------------------------------------------------------------


def run_comparison(records, spec, comp, log):
    alpha = comp.get("alpha", spec.get("alpha", DEFAULT_ALPHA))
    design = comp.get("design", "independent")
    seed = comp.get("seed", spec.get("seed", DEFAULT_SEED))
    n_boot = comp.get("bootstrap", spec.get("bootstrap", DEFAULT_BOOTSTRAP))
    result = {
        "id": comp.get("id"),
        "design": design,
        "claim": comp.get("claim"),
        "alpha": alpha,
        "randomised": bool(comp.get("randomised", False)),
        "unit": comp.get("unit"),
        "multiplicity_family": comp.get("multiplicity_family"),
        "practical_threshold": comp.get("practical_threshold"),
        "status": "ok",
    }
    assumptions = {}
    effect = None
    raw = {}
    warnings = []

    if design == "independent":
        outcome, group = comp.get("outcome"), comp.get("group")
        levels = comp.get("levels")
        groups = grouped_values(records, outcome, group, levels)
        if len(groups) != 2:
            result["status"] = "refused"
            result["refusal_reason"] = ("expected exactly two groups for an "
                                        "independent comparison; found %d"
                                        % len(groups))
            result["groups_found"] = {k: len(v) for k, v in groups.items()}
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        labels = list(groups)
        result["group_labels"] = labels
        candidates = comp.get("test_candidates") or \
            ["student_t", "welch_t", "mann_whitney"]
        chosen, decisions, props = select_independent(groups, candidates, alpha)
        assumptions = {"normality": {k: _normality_summary(v, k)
                                     for k, v in props["normality"].items()},
                       "levene": props["levene"],
                       "variance_ratio": props["variance_ratio"],
                       "group_sizes": props["counts"],
                       "zero_variance": props["zero_variance"]}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate in the "
                                            "declared order"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = ("no declared test is applicable to these "
                                        "data: %s" % decisions)
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        x, y = groups[labels[0]], groups[labels[1]]
        if chosen == "student_t":
            raw = am.t_test_independent(x, y, welch=False,
                                        alternative=comp.get("alternative", "two-sided"))
            parametric = am.hedges_g_independent(x, y, welch=False)
            rank_effect = am.mann_whitney_effect(x, y, n_boot=n_boot, seed=seed)
            shift = am.hodges_lehmann(x, y, n_boot=n_boot, seed=seed)
            effect = parametric
            effect_alt = rank_effect
        elif chosen == "welch_t":
            raw = am.t_test_independent(x, y, welch=True,
                                        alternative=comp.get("alternative", "two-sided"))
            parametric = am.hedges_g_independent(x, y, welch=True)
            rank_effect = am.mann_whitney_effect(x, y, n_boot=n_boot, seed=seed)
            shift = am.hodges_lehmann(x, y, n_boot=n_boot, seed=seed)
            effect = parametric
            effect_alt = rank_effect
        else:
            raw = am.mann_whitney(x, y,
                                  alternative=comp.get("alternative", "two-sided"))
            parametric = am.hedges_g_independent(x, y, welch=True)
            rank_effect = am.mann_whitney_effect(x, y, n_boot=n_boot, seed=seed)
            shift = am.hodges_lehmann(x, y, n_boot=n_boot, seed=seed)
            effect = rank_effect
            effect_alt = shift
        result["descriptives"] = {label: am.describe(groups[label]) for label in labels}
        result["primary_effect"] = effect
        result["secondary_effect"] = effect_alt
        result["effect_sizes_all"] = [e for e in (parametric, rank_effect, shift) if e]

    elif design == "paired":
        left, right = comp.get("left"), comp.get("right")
        x, y = paired_values(records, left, right)
        if len(x) < 2:
            result["status"] = "refused"
            result["refusal_reason"] = "fewer than two complete pairs"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        differences = [a - b for a, b in zip(x, y)]
        candidates = comp.get("test_candidates") or \
            ["paired_t", "wilcoxon_signed_rank"]
        chosen, decisions, props = select_paired(differences, candidates, alpha)
        assumptions = {"difference_normality": props["normality"],
                       "n_pairs": props["n_pairs"],
                       "n_nonzero_differences": props["n_nonzero"]}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate in the "
                                            "declared order"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = "no declared paired test is applicable"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        if chosen == "paired_t":
            raw = am.t_test_paired(x, y, alternative=comp.get("alternative", "two-sided"))
        else:
            raw = am.wilcoxon_signed_rank(differences,
                                          alternative=comp.get("alternative", "two-sided"))
        effect = am.paired_effect(x, y)
        result["descriptives"] = {"left": am.describe(x), "right": am.describe(y),
                                  "differences": am.describe(differences)}

    elif design == "one_sample":
        column = comp.get("outcome")
        values = [v for v in values_of(records, column) if v is not None]
        mu = comp.get("null_value", 0.0)
        if len(values) < 2:
            result["status"] = "refused"
            result["refusal_reason"] = "fewer than two observations"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        differences = [v - mu for v in values]
        candidates = comp.get("test_candidates") or \
            ["one_sample_t", "wilcoxon_one_sample"]
        chosen, decisions, props = select_paired(differences, candidates, alpha)
        assumptions = {"normality": props["normality"], "n": len(values)}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = "no declared one-sample test is applicable"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        if chosen == "one_sample_t":
            raw = am.t_test_one_sample(values, mu,
                                       alternative=comp.get("alternative", "two-sided"))
        else:
            raw = am.wilcoxon_one_sample(values, mu,
                                         alternative=comp.get("alternative", "two-sided"))
        effect = am.cohens_d_one_sample(values, mu)
        result["descriptives"] = {"values": am.describe(values)}

    elif design == "multi_group":
        outcome, group = comp.get("outcome"), comp.get("group")
        levels = comp.get("levels")
        groups = grouped_values(records, outcome, group, levels)
        if len(groups) < 2:
            result["status"] = "refused"
            result["refusal_reason"] = "fewer than two groups"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        labels = list(groups)
        result["group_labels"] = labels
        candidates = comp.get("test_candidates") or \
            ["one_way_anova", "kruskal_wallis"]
        chosen, decisions, props = select_multi(groups, candidates, alpha)
        assumptions = {"normality": {k: _normality_summary(v, k)
                                     for k, v in props["normality"].items()},
                       "levene": props["levene"],
                       "variance_ratio": props["variance_ratio"],
                       "group_sizes": props["counts"]}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = "no declared multi-group test is applicable"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        if chosen == "one_way_anova":
            raw = am.one_way_anova(list(groups.values()))
            if "statistic" in raw:
                effect = am.eta_squared_ci(raw)
                effect = {"name": "eta_squared", **(effect or {}),
                          "omega_squared": raw.get("omega_squared")}
        else:
            raw = am.kruskal_wallis(list(groups.values()))
            if "statistic" in raw:
                effect = am.rank_epsilon_squared_ci(list(groups.values()),
                                                    n_boot=n_boot, seed=seed)
        if comp.get("posthoc", True) and "statistic" in raw:
            result["posthoc"] = posthoc_pairs(groups, alpha, chosen,
                                              seed=seed, n_boot=n_boot)
        result["descriptives"] = {label: am.describe(groups[label]) for label in labels}

    elif design == "association":
        xcol, ycol = comp.get("x"), comp.get("y")
        xs = values_of(records, xcol)
        ys = values_of(records, ycol)
        pairs = [(a, b) for a, b in zip(xs, ys) if a is not None and b is not None]
        if len(pairs) < 3:
            result["status"] = "refused"
            result["refusal_reason"] = "fewer than three complete pairs"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        x = [p[0] for p in pairs]
        y = [p[1] for p in pairs]
        candidates = comp.get("test_candidates") or ["pearson_r", "spearman_rho"]
        chosen, decisions, props = select_association(x, y, candidates, alpha)
        assumptions = {"normality_x": props["normality_x"],
                       "normality_y": props["normality_y"]}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = "no declared association test is applicable"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        if chosen == "pearson_r":
            raw = am.pearson_correlation(x, y)
            if "r" in raw:
                effect = {"name": "pearson_r", "value": raw["r"],
                          "ci_95": raw.get("ci_95_r"), "r_squared": raw.get("r_squared"),
                          "calibre": "Pearson r; interval via Fisher z"}
        elif chosen == "spearman_rho":
            raw = am.spearman_correlation(x, y)
            if "rho" in raw:
                effect = {"name": "spearman_rho", "value": raw["rho"],
                          "ci_95": raw.get("ci_95_r"),
                          "calibre": "Spearman rho; interval via Fisher z on rho"}
        else:
            raw = am.kendall_tau_b(x, y)
            if "tau" in raw:
                effect = {"name": "kendall_tau_b", "value": raw["tau"],
                          "calibre": "Kendall tau-b"}
        result["n_pairs"] = len(pairs)
        result["x"], result["y"] = xcol, ycol

    elif design == "categorical":
        rows, cols = comp.get("rows"), comp.get("cols")
        table = contingency(records, rows, cols)
        if len(table) < 2 or any(len(r) < 2 for r in table):
            result["status"] = "refused"
            result["refusal_reason"] = "contingency table is smaller than 2x2"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        candidates = comp.get("test_candidates") or ["chi_square", "fishers_exact"]
        chosen, decisions, props = select_categorical(table, candidates, alpha)
        assumptions = {"min_expected_count": props["chi_square"].get("min_expected"),
                       "n_expected_below_5": props["chi_square"].get("n_expected_below_5")}
        result["test_selection"] = {"chosen": chosen, "candidates": decisions,
                                    "rule": "first applicable candidate"}
        if chosen is None:
            result["status"] = "refused"
            result["refusal_reason"] = "no declared categorical test is applicable"
            log.append({"step": "comparison", "id": result["id"],
                        "action": "refused", "reason": result["refusal_reason"]})
            return result, effect, assumptions, warnings
        if chosen == "chi_square":
            raw = props["chi_square"]
            effect = am.cramers_v_ci(raw) or {}
            effect = {"name": "cramers_v", **effect,
                      "cramers_v_corrected": raw.get("cramers_v_corrected")}
        else:
            raw = am.fishers_exact_2x2(table)
            raw["p_value"] = raw.get("p_value_two_sided")
            effect = am.odds_ratio_effect(table)
        result["contingency_table"] = table
        result["rows"], result["cols"] = rows, cols

    elif design == "proportion":
        successes = comp.get("successes")
        trials = comp.get("trials")
        if successes is None or trials is None:
            column = comp.get("outcome")
            success_value = comp.get("success_value")
            vals = values_of(records, column, numeric=False)
            trials = len([v for v in vals if v is not None])
            successes = len([v for v in vals if v is not None
                             and str(v).strip() == str(success_value).strip()])
        raw = am.binomial_test(successes, trials, comp.get("null_p", 0.5))
        effect = am.wilson_effect(successes, trials)
        result["n_successes"] = successes
        result["n_trials"] = trials
        result["success_value"] = success_value
        result["test_selection"] = {
            "chosen": "binomial_exact",
            "candidates": [{"test": "binomial_exact", "applicable": True,
                            "rejected_because": []}],
            "rule": "exact binomial test on the declared success definition"}

    else:
        result["status"] = "refused"
        result["refusal_reason"] = "unknown design %r" % design
        log.append({"step": "comparison", "id": result["id"],
                    "action": "refused", "reason": result["refusal_reason"]})
        return result, effect, assumptions, warnings

    # ---- attach the measured test output ----
    result["effect_sizes_all"] = result.get("effect_sizes_all") or [
        e for e in (effect, result.get("secondary_effect")) if e]
    result["test"] = {k: v for k, v in raw.items() if k != "expected"}
    result["p_value"] = raw.get("p_value")
    result["test_statistic"] = raw.get("statistic", raw.get("u1"))
    result["df"] = raw.get("df", raw.get("df1"))
    result["assumptions"] = assumptions
    result["effect_size"] = effect
    return result, effect, assumptions, warnings


def contingency(records, rows, cols):
    row_levels, col_levels = [], []
    for record in records:
        r = record.get(rows)
        c = record.get(cols)
        if dio.is_missing(r) or dio.is_missing(c):
            continue
        r, c = str(r).strip(), str(c).strip()
        if r not in row_levels:
            row_levels.append(r)
        if c not in col_levels:
            col_levels.append(c)
    table = []
    for r in row_levels:
        row = []
        for c in col_levels:
            row.append(sum(1 for record in records
                           if not dio.is_missing(record.get(rows))
                           and not dio.is_missing(record.get(cols))
                           and str(record.get(rows)).strip() == r
                           and str(record.get(cols)).strip() == c))
        table.append(row)
    return table


def posthoc_pairs(groups, alpha, chosen, seed=DEFAULT_SEED, n_boot=DEFAULT_BOOTSTRAP):
    """Corrected pairwise post hoc with an effect size and interval per pair.

    The omnibus test answers "does any group differ"; a reader still needs the
    per-pair difference, its size and its precision.  Each pair therefore gets
    the pair-appropriate test, an effect size with a 95% interval and the raw
    difference, and all pair p values are Holm-corrected together.

    The bootstrap budget per pair is bounded (``PAIRWISE_BOOTSTRAP_MAX``) so a
    case with many groups still finishes; the interval always states its
    calibre, and a pair whose interval could not be computed says so.
    """
    labels = list(groups)
    pairs = []
    pvals = []
    pair_boot = max(50, min(PAIRWISE_BOOTSTRAP_MAX, int(n_boot)))
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = groups[labels[i]], groups[labels[j]]
            n_a, n_b = len(a), len(b)
            if n_a < 2 or n_b < 2:
                pairs.append({"pair": [labels[i], labels[j]],
                              "status": "insufficient_observations",
                              "n_1": n_a, "n_2": n_b})
                pvals.append(None)
                continue
            pair_seed = int(seed) + 101 * i + j
            if chosen == "one_way_anova":
                raw = am.t_test_independent(a, b, welch=True)
                test = "welch_t"
                effect = am.hedges_g_independent(a, b, welch=True)
            else:
                raw = am.mann_whitney(a, b)
                test = "mann_whitney_u"
                effect = am.mann_whitney_effect(a, b, n_boot=pair_boot,
                                                seed=pair_seed)
            if n_a * n_b <= PAIRWISE_SHIFT_MAX_PAIRS:
                shift = am.hodges_lehmann(a, b, n_boot=pair_boot, seed=pair_seed)
            else:
                shift = {"name": "hodges_lehmann_shift", "status":
                         "skipped_quadratic",
                         "median_difference": (am.quantile(sorted(a), 0.5)
                                               - am.quantile(sorted(b), 0.5)),
                         "value": (am.quantile(sorted(a), 0.5)
                                   - am.quantile(sorted(b), 0.5)),
                         "ci_95": None,
                         "note": "the pairwise shift interval needs n1*n2 = %d "
                                 "differences; the median difference is reported "
                                 "instead" % (n_a * n_b)}
            entry = {"pair": [labels[i], labels[j]], "test": test,
                     "n_1": n_a, "n_2": n_b,
                     "p_value": raw.get("p_value"),
                     "mean_difference": raw.get("mean_difference"),
                     "mean_difference_ci_95": raw.get("ci_95_mean_difference"),
                     "median_difference": shift.get("median_difference",
                                                    shift.get("value")),
                     "median_difference_ci_95": shift.get("ci_95"),
                     "effect_size": {k: v for k, v in (effect or {}).items()
                                     if k not in ("status",)} if effect else None}
            if not entry["effect_size"] or entry["effect_size"].get("value") is None:
                entry["effect_note"] = ("the pairwise effect size is not "
                                        "computable for this pair")
            pairs.append(entry)
            pvals.append(raw.get("p_value"))
    valid = [p for p in pvals if p is not None]
    adjusted = am.adjust_pvalues(valid, "holm", alpha)["adjusted"] if valid else []
    it = iter(adjusted)
    for entry in pairs:
        if entry.get("p_value") is not None:
            entry["holm_adjusted_p"] = next(it)
    return {"method": "Holm correction over all pairwise comparisons",
            "note": "pairwise post hoc is not Tukey HSD; it is a declared, "
                    "corrected pairwise procedure, and every pair carries its "
                    "own effect size with a 95% interval",
            "n_pairs": len(pairs),
            "n_pairs_tested": len(valid),
            "bootstrap_per_pair": pair_boot,
            "comparisons": pairs}


# ---------------------------------------------------------------------------
# Descriptives pass
# ---------------------------------------------------------------------------


def run_descriptives(records, spec, profiles, log):
    out = []
    for item in (spec.get("descriptives") or []):
        column = item.get("column")
        if column not in profiles:
            out.append({"id": item.get("id"), "column": column,
                        "status": "column_not_found"})
            continue
        unit = unit_for(spec, column, profiles)
        values = [v for v in values_of(records, column) if v is not None]
        entry = {"id": item.get("id"), "column": column,
                 "label": item.get("label"), "unit": unit,
                 "calibre": "complete-case over the analysis rows",
                 "overall": am.describe(values, unit.get("unit"))}
        by = item.get("by")
        if by:
            groups = grouped_values(records, column, by, item.get("levels"))
            entry["by"] = by
            entry["groups"] = {label: am.describe(vals, unit.get("unit"))
                               for label, vals in groups.items()}
        out.append(entry)
    log.append({"step": "descriptives", "action": "computed",
                "n_entries": len(out)})
    return out


# ---------------------------------------------------------------------------
# Contract mapping
# ---------------------------------------------------------------------------

_FIELD_SYNONYMS = [
    (("analysisresult", "analysisresults", "results", "findings", "analyses",
      "analysis", "mainresult", "conclusions", "result", "statisticalresults"),
     ("analysis_result",)),
    (("descriptivestatistics", "descriptives", "summarystatistics",
      "descriptive", "summary"), ("descriptive_statistics",)),
    (("inferentialstatistics", "inference", "comparisons", "hypothesistests",
      "tests", "statisticaltests", "groups"), ("comparisons",)),
    (("effectsize", "effectsizes", "effects", "effect"), ("effect_sizes",)),
    (("confidenceintervals", "ci", "intervals", "confidenceinterval"),
     ("confidence_intervals",)),
    (("assumptions", "assumptionchecks", "assumption", "diagnostics"),
     ("assumption_checks",)),
    (("multiplicity", "multiplicitycontrol", "multiplecomparisons",
      "adjustment", "correction"), ("multiplicity",)),
    (("cleaning", "cleaningsummary", "dataquality", "qualitychecks",
      "cleaninglog", "dataqualitychecks"), ("cleaning",)),
    (("missingvalues", "missing"), ("missing_values",)),
    (("outliers", "outlier"), ("outliers",)),
    (("duplicates", "duplicaterecords"), ("duplicates",)),
    (("datasource", "dataset", "data", "input", "source"), ("dataset",)),
    (("fieldunderstanding", "fielddictionary", "units", "datadictionary",
      "fieldsemantics"), ("field_dictionary",)),
    (("figureplan", "figures", "visualization", "visualizations", "charts",
      "chart", "plottingspec"), ("figure_plan",)),
    (("reproducibility", "reproduce", "evidence", "provenance", "reproduction",
      "codereproduction", "runlog", "commands", "logs"), ("reproducibility",)),
    (("uncertainty", "limitations", "caveats", "residualuncertainty"),
     ("uncertainty",)),
    (("exceptions", "warnings", "anomalies", "issues", "problems",
      "refusals", "errors"), ("exceptions",)),
    (("interpretation", "interpretations", "plain-language",
      "plainlanguage", "report", "narrative"), ("interpretation",)),
    (("qualityandreproductionevidence", "qualityevidence", "reproductionevidence",
      "qualityandreproduction", "qualityandreporting", "qualityandreproductionrecords"),
     ("_quality",)),
    (("status", "state"), ("status",)),
    (("summarytext", "_summary"), ("_summary",)),
    (("code", "commands_run", "analysiscode"), ("code",)),
    (("environment", "software", "versions", "runtime"), ("environment",)),
    (("caseid", "casename"), ("case_id",)),
]


def map_field(field, substantive, declared):
    key = norm_key(field)
    for names, target in _FIELD_SYNONYMS:
        if key not in names:
            continue
        if target == ("status",):
            dtype = ""
            if isinstance(declared, str):
                dtype = declared.lower()
            elif isinstance(declared, dict):
                dtype = str(declared.get("type", "")).lower()
            if dtype in ("object", "dict", "map"):
                return substantive["status"], "status object"
            return substantive["status"]["state"], "status state string"
        if target == ("_summary",):
            return substantive["summary"], "synthesized bounded summary"
        if target == ("_quality",):
            return {
                "cleaning": substantive.get("cleaning"),
                "assumption_checks": substantive.get("assumption_checks"),
                "multiplicity": substantive.get("multiplicity"),
                "reproducibility": substantive.get("reproducibility"),
                "field_dictionary": substantive.get("field_dictionary"),
                "figure_plan": substantive.get("figure_plan"),
                "dataset": substantive.get("dataset"),
                "code": substantive.get("code"),
                "environment": substantive.get("environment"),
            }, "synthesized quality + reproduction evidence block"
        value = substantive.get(target[0])
        if value is None and target[0] == "case_id":
            value = substantive.get("case_id")
        if value is None:
            return None, "unmapped: no substantive field for %r" % field
        return _coerce(value, declared), "mapped to %s" % target[0]
    if key in substantive:
        return _coerce(substantive[key], declared), "exact substantive key"
    return None, "unmapped: no substantive field for %r" % field


def _coerce(value, declared):
    dtype = None
    if isinstance(declared, str):
        dtype = declared.lower()
    elif isinstance(declared, dict):
        dtype = str(declared.get("type", "")).lower()
    if value is None or not dtype:
        return value
    if dtype in ("string", "str", "text"):
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if dtype in ("array", "list"):
        if isinstance(value, list):
            return value
        return [] if value is None else [value]
    if dtype in ("object", "dict", "map"):
        if isinstance(value, dict):
            return value
        return {"value": value}
    if dtype in ("number", "integer", "float", "int"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if dtype == "boolean":
        return bool(value)
    return value


def default_result_shape(substantive):
    """The documented default result shape (used when no field can be mapped)."""
    return {
        "case_id": substantive.get("case_id"),
        "status": substantive["status"],
        "summary": substantive["summary"],
        "descriptive_statistics": substantive["descriptive_statistics"],
        "comparisons": substantive["comparisons"],
        "effect_sizes": substantive["effect_sizes"],
        "confidence_intervals": substantive["confidence_intervals"],
        "assumption_checks": substantive["assumption_checks"],
        "multiplicity": substantive["multiplicity"],
        "cleaning": substantive["cleaning"],
        "field_dictionary": substantive["field_dictionary"],
        "dataset": substantive["dataset"],
        "figure_plan": substantive["figure_plan"],
        "reproducibility": substantive["reproducibility"],
        "interpretation": substantive["interpretation"],
        "uncertainty": substantive["uncertainty"],
        "exceptions": substantive["exceptions"],
        "needs_human_confirmation": substantive.get("needs_human_confirmation"),
        "input": substantive.get("input"),
        "sources": substantive.get("sources"),
        "code": substantive["code"],
        "environment": substantive["environment"],
    }


def build_result(substantive, contract, contract_ptr):
    fields = contract_fields(contract)
    required = contract_required(contract)
    mapping = {}
    case_id = substantive.get("case_id")
    declared_values, declared_notes = {}, {}
    for field, declared in fields.items():
        value, note = map_field(field, substantive, declared)
        declared_values[field] = value
        declared_notes[field] = note
    mapped_any = any(not str(note).startswith("unmapped")
                     for note in declared_notes.values())
    if fields and mapped_any:
        result = dict(declared_values)
        mapping.update(declared_notes)
        if "case_id" not in result and case_id is not None:
            result["case_id"] = case_id
            mapping["case_id"] = "runtime-required case_id"
    else:
        result = default_result_shape(substantive)
        mapping["_default"] = ("no explicit output_contract; used the documented "
                               "default" if not fields else
                               "no declared contract field maps to computed "
                               "evidence; the documented default shape was "
                               "emitted so the real analysis is never replaced "
                               "by null placeholders")
        if fields:
            # Keep every declared field present (as null when unmapped) without
            # dropping the analysis.  This is a report, not a silent fix.
            for field in fields:
                if field not in result:
                    result[field] = declared_values[field]
                mapping[field] = declared_notes[field]
            mapping["_declared_unmapped"] = sorted(
                field for field in fields
                if str(declared_notes[field]).startswith("unmapped"))
            substantive["status"]["reasons"].append(
                "output_contract declared %d field(s) [%s] that map to no "
                "computed evidence; the documented default result shape was "
                "emitted alongside them instead of a null-only result"
                % (len(fields), ", ".join(sorted(fields))))
            substantive["status"]["state"] = "partial"
            result["status"] = substantive["status"]
    missing = []
    for field in required:
        if field not in result or result.get(field) in (None, "", [], {}):
            missing.append("/" + field)
    if missing:
        mapping["_unmapped_required"] = missing
        substantive["status"]["reasons"].append(
            "required contract fields could not be mapped: %s" % missing)
        substantive["status"]["state"] = "partial"
        for key in ("status",):
            if isinstance(result.get(key), dict):
                result[key]["state"] = "partial"
        if isinstance(result.get("analysis_result"), dict) \
                and "status" in result["analysis_result"]:
            result["analysis_result"]["status"] = "partial"
    if isinstance(result, dict) and result.get("case_id") in (None, ""):
        result["case_id"] = case_id
    mapping["_contract_pointer"] = contract_ptr
    mapping["_contract_fields"] = list(fields)
    mapping["_required"] = required
    return json_safe(result), mapping


# ---------------------------------------------------------------------------
# Figure plan
# ---------------------------------------------------------------------------


def build_figure_plan(records, spec, profiles, comparisons):
    plan = []
    for item in (spec.get("descriptives") or []):
        column = item.get("column")
        by = item.get("by")
        if column not in profiles:
            continue
        profile = profiles[column]
        if profile["kind"] in ("number", "integer", "number_with_unit"):
            if by:
                plan.append({
                    "id": "fig_%s_by_%s" % (column, by),
                    "chart": "box_strip",
                    "rationale": "a continuous outcome across unordered groups is "
                                 "shown as a box with the raw observations, not a "
                                 "mean-only bar; this keeps the spread and n visible",
                    "x": by, "y": column,
                    "encoding": {"box": "median and quartiles",
                                 "points": "one point per observation",
                                 "error_bar": "not used on a box plot"},
                    "units": (unit_for(spec, column, profiles) or {}).get("unit"),
                })
            else:
                plan.append({
                    "id": "fig_%s_distribution" % column,
                    "chart": "histogram",
                    "rationale": "a single continuous distribution is shown with a "
                                 "data-driven bin count; the mean is marked but "
                                 "never alone",
                    "x": column,
                    "encoding": {"bins": "Freedman-Diaconis rule, at least 5"},
                })
    covered = {(item.get("column"), item.get("by"))
               for item in (spec.get("descriptives") or [])}
    # The chart geometry comes from the *declared* comparison (the spec object);
    # the measured result is only consulted for its status, because a refused
    # comparison has no chart-worthy data.
    status_by_id = {c.get("id"): c.get("status") for c in comparisons}
    declared = list(spec.get("comparisons") or [])
    # Pass 1 keeps the original plan order (descriptive blocks, then association,
    # then categorical).  Pass 2 appends the designs that previously had no chart.
    ordered = ([c for c in declared if c.get("design") in ("association",
                                                           "categorical")]
               + [c for c in declared if c.get("design") not in ("association",
                                                                 "categorical")])
    for comp in ordered:
        design = comp.get("design")
        if status_by_id.get(comp.get("id")) == "refused":
            continue
        if design == "association":
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "scatter",
                         "comparison_id": comp.get("id"),
                         "rationale": "two continuous variables are shown as a "
                                      "scatter; no regression line is drawn unless "
                                      "the task asks for one",
                         "x": comp.get("x"), "y": comp.get("y")})
        elif design == "categorical":
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "grouped_bar",
                         "comparison_id": comp.get("id"),
                         "rationale": "categorical association is shown as grouped "
                                      "counts with the table printed alongside",
                         "rows": comp.get("rows"), "cols": comp.get("cols")})
        elif design in ("independent", "multi_group"):
            key = (comp.get("outcome"), comp.get("group"))
            if key in covered:
                continue
            covered.add(key)
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "box_strip",
                         "comparison_id": comp.get("id"),
                         "rationale": "the outcome of the declared group "
                                      "comparison is shown as a box with the raw "
                                      "observations so the spread and n stay visible",
                         "x": comp.get("group"), "y": comp.get("outcome"),
                         "levels": comp.get("levels"),
                         "units": comp.get("unit")})
        elif design == "paired":
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "paired_slope",
                         "comparison_id": comp.get("id"),
                         "rationale": "a paired design is shown with one line per "
                                      "subject across the two conditions; a "
                                      "between-group box would hide the pairing",
                         "left": comp.get("left"), "right": comp.get("right"),
                         "units": comp.get("unit")})
        elif design == "one_sample":
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "histogram",
                         "comparison_id": comp.get("id"),
                         "rationale": "a one-sample comparison is shown as the "
                                      "distribution of the outcome against the "
                                      "declared null value",
                         "x": comp.get("outcome"), "units": comp.get("unit")})
        elif design == "proportion":
            plan.append({"id": "fig_%s" % comp.get("id"), "chart": "proportion_bar",
                         "comparison_id": comp.get("id"),
                         "rationale": "a proportion is shown as the observed "
                                      "success and failure counts, with the exact "
                                      "interval reported in the tables",
                         "x": comp.get("outcome")})
    return {"charts": plan,
            "rules": [
                "never a pie chart for an unordered comparison",
                "never a truncated bar baseline for a group difference",
                "raw observations stay visible for small samples",
                "units stay in the axis labels",
                "no dual axes",
            ]}


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def _interval_entry(comp):
    """One interval record per comparison: effect, raw difference and scale."""
    effect = comp.get("effect_size") or {}
    test = comp.get("test") or {}
    entry = {
        "id": comp.get("id"),
        "effect": effect.get("name"),
        "ci_95": effect.get("ci_95"),
        "mean_difference_ci_95": test.get("ci_95_mean_difference")
        or test.get("ci_95_mean"),
        "unit": comp.get("unit"),
        "alpha": comp.get("alpha"),
        "calibre": effect.get("calibre"),
    }
    mean_difference = effect.get("mean_difference")
    if mean_difference is None:
        mean_difference = test.get("mean_difference")
    entry["mean_difference"] = mean_difference
    scale_effect = None
    for candidate in (comp.get("effect_sizes_all") or []):
        if not isinstance(candidate, dict) or candidate is effect:
            continue
        if candidate.get("ci_95") and candidate.get("value") is not None:
            scale_effect = candidate
            break
    if scale_effect:
        entry["secondary_effect"] = scale_effect.get("name")
        entry["secondary_value"] = scale_effect.get("value")
        entry["secondary_ci_95"] = scale_effect.get("ci_95")
        entry["secondary_calibre"] = scale_effect.get("calibre")
    if entry["ci_95"] in (None, [None, None]):
        entry["note"] = ("the declared effect size has no interval for this "
                         "comparison; the raw-scale interval above is the "
                         "available precision statement"
                         if entry["mean_difference_ci_95"] else
                         "no interval could be computed for this comparison")
    return entry


def build_substantive(spec, case, table, profiles, records, cleaning_ledger,
                      warnings, descriptives, comparisons, effects,
                      assumptions_all, multiplicity, dataset_meta, log,
                      figure_plan, refusals, clean_table=None,
                      input_dir=None, figure_render=None):
    # Status classification is kept exactly as this base build defined it (a
    # refused comparison, a cleaning warning, a spec/case_id disagreement or a
    # missing comparison set makes the run ``partial``; a comparison set that is
    # entirely refused, no comparison at all, or an unloaded dataset makes it
    # ``refused``).  The delivered content added in this build never touches it.
    reasons = []
    case_cid = case_id_of(case)
    spec_cid = spec.get("case_id")
    if spec_cid and case_cid and str(spec_cid) != str(case_cid):
        reasons.append("spec case_id %r disagrees with the case.json case_id %r"
                       % (spec_cid, case_cid))
    refused = [c for c in comparisons if c.get("status") == "refused"]
    all_refusal_reasons = [c.get("refusal_reason") for c in refused]
    all_refusal_reasons.extend(refusals)
    if refusals:
        reasons.extend(refusals)
    if refused:
        reasons.append("%d comparison(s) were refused" % len(refused))
    if warnings:
        reasons.append("%d warning(s) were recorded" % len(warnings))
    if not comparisons:
        reasons.append("no comparisons were declared")
    if dataset_meta.get("status") != "loaded":
        reasons.append("dataset not loaded: %s" % dataset_meta.get("status"))
    if reasons:
        if (not comparisons or dataset_meta.get("status") != "loaded"
                or (refused and len(refused) == len(comparisons))):
            state = "refused"
        else:
            state = "partial"
    else:
        state = "complete"
    status = {"state": state, "reasons": reasons,
              "engine": ENGINE, "engine_version": VERSION}
    interpretations = []
    for comp in comparisons:
        if comp.get("status") == "refused":
            interpretations.append({"id": comp.get("id"),
                                    "verdict": "no_inference_possible",
                                    "statement": comp.get("refusal_reason")})
            continue
        effect = comp.get("effect_size")
        interp = am.interpret_comparison(comp, effect,
                                         comp.get("practical_threshold"),
                                         comp.get("effect_sizes_all"))
        interpretations.append({"id": comp.get("id"), **interp})
        comp["interpretation"] = interp
    summary = _summary_text(comparisons, descriptives, dataset_meta)
    exceptions = _exceptions_block(warnings, refused, all_refusal_reasons,
                                    dataset_meta, profiles, ledger=cleaning_ledger,
                                    comparisons=comparisons, spec=spec,
                                    status=status)
    substantive = {
        "case_id": case_id_of(case) or spec.get("case_id"),
        "status": status,
        "summary": summary,
        "field_dictionary": {name: profiles[name] for name in profiles},
        "cleaning": {"ledger": cleaning_ledger, "warnings": warnings,
                     "n_rows_before": dataset_meta.get("n_rows"),
                     "n_rows_after": len(records),
                     "columns_after": list(table.headers) if table is not None else [],
                     "clean_table": clean_table},
        "descriptive_statistics": descriptives,
        "comparisons": comparisons,
        "effect_sizes": [c.get("effect_size") for c in comparisons
                         if c.get("effect_size")],
        "confidence_intervals": [_interval_entry(c) for c in comparisons],
        "assumption_checks": assumptions_all,
        "multiplicity": multiplicity,
        "figure_plan": figure_plan,
        "interpretation": interpretations,
        "uncertainty": _uncertainty(comparisons),
        "exceptions": exceptions,
        "input": _input_record(dataset_meta),
        "sources": _comparison_sources(spec, comparisons, dataset_meta, records,
                                        profiles),
        "reproducibility": _reproducibility(spec, dataset_meta, records, log,
                                            clean_table=clean_table,
                                            input_dir=input_dir,
                                            figure_render=figure_render),
        "code": {"entrypoint": ENGINE + " analyze",
                 "call": "python3 scripts/stats.py analyze --input /input "
                         "--work /app/work --output /app/output",
                 "validate": "python3 scripts/stats.py validate --input /input "
                             "--work /app/work --output /app/output "
                             "--check-determinism",
                 "source_files": ["scripts/stats.py", "scripts/analysis_methods.py",
                                  "scripts/data_io.py", "scripts/cleaning.py",
                                  "scripts/distributions.py", "scripts/figures.py"],
                 "version": VERSION},
        "environment": {"python": sys.version.split()[0],
                        "implementation": platform.python_implementation(),
                        "platform": platform.platform(),
                        "dependencies": "standard library only",
                        "seed": spec.get("seed", DEFAULT_SEED),
                        "bootstrap": spec.get("bootstrap", DEFAULT_BOOTSTRAP)},
    }
    substantive["dataset"] = dataset_meta
    substantive["needs_human_confirmation"] = exceptions["needs_human_confirmation"]
    substantive["analysis_result"] = {
        "summary": summary,
        "status": status["state"],
        "descriptive_statistics": descriptives,
        "comparisons": comparisons,
        "effect_sizes": substantive["effect_sizes"],
        "confidence_intervals": substantive["confidence_intervals"],
        "assumption_checks": assumptions_all,
        "multiplicity": multiplicity,
        "interpretation": interpretations,
        "uncertainty": substantive["uncertainty"],
        "exceptions": substantive["exceptions"],
        "needs_human_confirmation": substantive["needs_human_confirmation"],
        "input": substantive["input"],
        "sources": substantive["sources"],
        "units": {name: (profiles[name].get("unit_from_header")
                         or (unit_for(spec, name, profiles) or {}).get("unit"))
                  for name in profiles},
    }
    return substantive


# ---------------------------------------------------------------------------
# Declared deliverables: input identity, evidence location, anomaly ledger and
# the human-confirmation list.  Everything here is additive content; nothing in
# this block can change a status, a statistic or a p value.
# ---------------------------------------------------------------------------

_DESIGN_COLUMNS = {
    "independent": ("outcome", "group"),
    "multi_group": ("outcome", "group"),
    "association": ("x", "y"),
    "categorical": ("rows", "cols"),
    "paired": ("left", "right"),
    "one_sample": ("outcome",),
    "proportion": ("outcome",),
}

_CONTINUOUS_KINDS = ("number", "integer", "number_with_unit")


def _declared_columns(comp):
    """The data columns a declared comparison reads, in declaration order."""
    columns = []
    for key in _DESIGN_COLUMNS.get(comp.get("design") or "", ()):
        value = comp.get(key)
        if isinstance(value, str) and value not in columns:
            columns.append(value)
    return columns


def _unit_of(spec, name, profiles):
    profile = profiles.get(name) or {}
    if profile.get("unit_from_header"):
        return profile["unit_from_header"]
    return (unit_for(spec, name, profiles) or {}).get("unit")


def _input_record(dataset_meta):
    """输入标识: which file/source and which bytes the numbers come from."""
    return {
        "dataset_path": dataset_meta.get("requested_path"),
        "resolved_path": dataset_meta.get("resolved_path"),
        "table": dataset_meta.get("table"),
        "query": dataset_meta.get("query"),
        "sha256": dataset_meta.get("sha256"),
        "bytes": dataset_meta.get("bytes"),
        "n_rows": dataset_meta.get("n_rows"),
        "n_columns": dataset_meta.get("n_columns"),
        "columns": list(dataset_meta.get("columns") or []),
        "status": dataset_meta.get("status"),
        "error": dataset_meta.get("error"),
    }


def _comparison_sources(spec, comparisons, dataset_meta, records, profiles):
    """证据/来源定位: the pointer and the columns behind every comparison."""
    declared = list(spec.get("comparisons") or [])
    position = {entry.get("id"): index for index, entry in enumerate(declared)}
    sources = []
    for comp in comparisons:
        cid = comp.get("id")
        spec_entry = declared[position[cid]] if cid in position else {}
        columns = _declared_columns(spec_entry)
        unit = comp.get("unit")
        if not unit and columns:
            unit = _unit_of(spec, columns[0], profiles)
        entry = {
            "id": cid,
            "design": comp.get("design"),
            "spec_pointer": ("/comparisons/%d" % position[cid]
                             if cid in position else None),
            "dataset_path": dataset_meta.get("resolved_path"),
            "dataset_sha256": dataset_meta.get("sha256"),
            "columns": columns,
            "unit": unit,
            "n_analysis_rows": len(records),
            "clean_table": "cleaned_data.csv",
            "p_value_from": "p_value",
            "effect_from": "effect_size",
            "evidence": ["result.json#/analysis_result/comparisons",
                         "REPORT.md#Comparisons", "analysis_log.json"],
        }
        if comp.get("status") == "refused":
            entry["status"] = "refused"
            entry["note"] = comp.get("refusal_reason")
        sources.append(entry)
    return sources


def _ledger_steps(ledger, step):
    return [entry for entry in (ledger or []) if entry.get("step") == step]


def _anomaly_summary(ledger, profiles, dataset_meta):
    """缺失 / 异常值 / 重复记录 / 失败查询 as machine-readable counts.

    The task requires the anomaly note to cover missing values, outliers, failed
    queries and records that could not be explained.  The cleaning ledger already
    holds them for the human report; this block puts the same facts where a
    checker can read them, including the explicit zero counts.
    """
    duplicates = _ledger_steps(ledger, "duplicates")
    outliers = _ledger_steps(ledger, "outliers")
    missing = _ledger_steps(ledger, "missing")
    missing_columns = []
    for name in sorted(profiles or {}):
        profile = profiles[name]
        if not profile.get("n_missing"):
            continue
        missing_columns.append({"column": name,
                                "n_missing": profile.get("n_missing"),
                                "n_total": profile.get("n_total"),
                                "missing_fraction": profile.get("missing_fraction")})
    summary = {
        "missing_values": {
            "policy": (missing[0].get("policy") if missing else None),
            "n_rows_before": (missing[0].get("n_rows_before") if missing else None),
            "n_rows_after": (missing[0].get("n_rows_after") if missing else None),
            "rows_removed": sum(entry.get("rows_removed") or 0
                                for entry in missing),
            "n_missing_cells": sum(entry.get("n_missing") or 0
                                   for entry in missing_columns),
            "columns": missing_columns,
            "note": "missing values are never replaced by zero and nothing is "
                    "imputed unless the case declares it",
        },
        "outliers": {
            "policy": sorted({entry.get("policy") for entry in outliers
                              if entry.get("policy")}),
            "rule": sorted({entry.get("rule") for entry in outliers
                            if entry.get("rule")}),
            "columns": sorted({entry.get("column") for entry in outliers
                               if entry.get("column")}),
            "n_flagged": sum(entry.get("n_flagged") or 0 for entry in outliers),
            "rows_changed": sum(entry.get("rows_changed") or 0
                                for entry in outliers),
            "detail": [{"column": entry.get("column"),
                        "rule": entry.get("rule"),
                        "policy": entry.get("policy"),
                        "bounds": entry.get("bounds"),
                        "n_values": entry.get("n_values"),
                        "n_flagged": entry.get("n_flagged"),
                        "rows_changed": entry.get("rows_changed")}
                       for entry in outliers],
            "note": "a flagged extreme is reported before any decision; no "
                    "flagged value is deleted silently",
        },
        "duplicates": {
            "policy": sorted({entry.get("policy") for entry in duplicates
                              if entry.get("policy")}),
            "key_columns": sorted({tuple(entry.get("key_columns") or ())
                                  for entry in duplicates}),
            "n_duplicate_rows": sum(entry.get("n_duplicate_rows") or 0
                                    for entry in duplicates),
            "n_unique_rows": sum(entry.get("n_unique_rows") or 0
                                 for entry in duplicates),
            "rows_removed": sum(entry.get("rows_removed") or 0
                                for entry in duplicates),
        },
    }
    summary["duplicates"]["key_columns"] = [list(keys) for keys in
                                             summary["duplicates"]["key_columns"]]
    if dataset_meta.get("status") != "loaded":
        summary["failed_query"] = {
            "status": dataset_meta.get("status"),
            "path": dataset_meta.get("requested_path"),
            "table": dataset_meta.get("table"),
            "query": dataset_meta.get("query"),
            "error": dataset_meta.get("error"),
            "note": "the source could not be read; no statistic was invented "
                    "for it",
        }
    return summary


def _unexplained(profiles, comparisons, dataset_meta):
    """Facts the engine cannot resolve from the supplied material."""
    items = []
    for name in sorted(profiles or {}):
        profile = profiles[name]
        if profile.get("unit_conflict"):
            items.append({"what": "unit of column %r" % name,
                          "why": "the column carries more than one unit label "
                                 "(%s); the engine will not pick one"
                                 % ", ".join(str(u) for u in
                                              (profile.get("units_seen") or [])),
                          "where": "field_dictionary/%s" % name})
    for comp in comparisons:
        if comp.get("status") != "refused":
            continue
        candidates = (comp.get("test_selection") or {}).get("candidates") or []
        rejected = [entry for entry in candidates
                    if entry.get("applicable") is False]
        if candidates and len(rejected) == len(candidates):
            items.append({"what": "comparison %r produced no inference"
                                  % comp.get("id"),
                          "why": "every declared candidate test was rejected by "
                                 "a recorded condition; the engine cannot say "
                                 "which condition reflects the study itself",
                          "where": "comparisons/%s/test_selection"
                                   % comp.get("id")})
    if dataset_meta.get("status") != "loaded":
        items.append({"what": "the data source could not be read",
                      "why": str(dataset_meta.get("error") or
                                 dataset_meta.get("status")),
                      "where": "dataset"})
    return items


def _needs_human_confirmation(spec, profiles, comparisons, dataset_meta,
                              ledger, status):
    """需要人工确认的环节: what a statistician must settle before publication."""
    items = []
    declared = list(spec.get("comparisons") or [])
    used = []
    for entry in declared:
        for column in _declared_columns(entry):
            if column not in used:
                used.append(column)
    substituted, undetermined, flagged_kept, heavily_missing = [], [], [], []
    for comp in comparisons:
        selection = comp.get("test_selection") or {}
        chosen = selection.get("chosen")
        candidates = selection.get("candidates") or []
        if chosen and candidates and candidates[0].get("test") != chosen:
            substituted.append(str(comp.get("id")))
        interp = comp.get("interpretation") or {}
        if (comp.get("practical_threshold")
                and interp.get("practically_significant") is None
                and comp.get("status") != "refused"):
            undetermined.append(str(comp.get("id")))
    for entry in _ledger_steps(ledger, "outliers"):
        if entry.get("n_flagged") and (entry.get("policy") or "flag_only") \
                == "flag_only":
            flagged_kept.append(str(entry.get("column")))
    for name in used:
        profile = profiles.get(name) or {}
        if profile.get("kind") not in _CONTINUOUS_KINDS:
            continue
        if profile.get("missing_fraction") and \
                profile["missing_fraction"] > spec.get("max_missing",
                                                       DEFAULT_MAX_MISSING):
            heavily_missing.append(name)
        if not _unit_of(spec, name, profiles):
            items.append({
                "what": "the measurement unit of column %r" % name,
                "why": "the column is continuous but neither the header nor the "
                       "spec declares a unit, so the report cannot state whether "
                       "a number is %, mg or ug",
                "where": "field_dictionary/%s" % name,
                "action": "confirm the unit with the data owner and declare it "
                          "under spec.units; the numbers are unchanged",
            })
    # A unit conflict is an input ambiguity rather than an analyst decision, so it
    # is reported once in ``exceptions.unexplained`` and not repeated here.
    if heavily_missing:
        items.append({
            "what": "columns above the declared missing ceiling: %s"
                    % ", ".join(sorted(set(heavily_missing))),
            "why": "the analysis column is more than %.0f%% missing; complete-case "
                   "would answer a different question"
                   % (100 * spec.get("max_missing", DEFAULT_MAX_MISSING)),
            "where": "exceptions/missing_values",
            "action": "decide whether to collect more data or to declare a "
                      "missing-data model; the engine will not impute silently",
        })
    if substituted:
        items.append({
            "what": "the test substitution recorded for %s"
                    % ", ".join(sorted(set(substituted))),
            "why": "the declared parametric candidate was rejected by a measured "
                   "assumption check and the first applicable alternative was "
                   "used; the rejection reasons are kept per candidate",
            "where": "comparisons/*/test_selection",
            "action": "confirm that the substituted test is the one the study "
                      "protocol names",
        })
    if flagged_kept:
        items.append({
            "what": "the kept extreme values in %s"
                    % ", ".join(sorted(set(flagged_kept))),
            "why": "the outlier policy was flag_only, so the flagged values are "
                   "still in the analysed rows",
            "where": "exceptions/outliers",
            "action": "confirm whether they are measurement errors to exclude "
                      "or genuine extremes to keep; a sensitivity analysis is "
                      "the reviewer's call, not a silent edit",
        })
    if undetermined:
        items.append({
            "what": "the practical importance of %s"
                    % ", ".join(sorted(set(undetermined))),
            "why": "the 95% interval spans the declared practical threshold, so "
                   "statistical detectability and practical importance disagree",
            "where": "interpretation/*/practically_significant",
            "action": "a domain expert must decide whether the estimated effect "
                      "is large enough to matter",
        })
    if dataset_meta.get("status") != "loaded":
        items.append({
            "what": "the data source %r" % dataset_meta.get("requested_path"),
            "why": "it could not be read (%s); no statistic was invented for it"
                   % (dataset_meta.get("error") or dataset_meta.get("status")),
            "where": "dataset",
            "action": "supply the missing file or fix the table/query, then re-run; "
                      "the analysis of the remaining material is unaffected",
        })
    for reason in (status.get("reasons") or []):
        if "case_id" in reason:
            items.append({
                "what": "the case identity",
                "why": reason,
                "where": "status/reasons",
                "action": "confirm which case_id the response must carry; "
                          "case.json is used",
            })
    for warning in (dataset_meta.get("warnings") or []):
        items.append({"what": "a reader warning", "why": str(warning),
                      "where": "dataset",
                      "action": "confirm the affected input before publication"})
    return items


def _exceptions_block(warnings, refused, all_refusal_reasons, dataset_meta,
                      profiles, ledger=None, comparisons=None, spec=None,
                      status=None):
    """Anomaly ledger: warnings, refusals and source-level notes.

    Source notes record what the reader had to skip or could not parse; they are
    facts about the input, not data-driven gates, so they never change the status
    by themselves.
    """
    block = {"warnings": warnings, "refusals": refused,
             "refusal_reasons": all_refusal_reasons}
    block.update(_anomaly_summary(ledger, profiles, dataset_meta))
    block["unexplained"] = _unexplained(profiles, comparisons or [], dataset_meta)
    block["needs_human_confirmation"] = _needs_human_confirmation(
        spec or {}, profiles, comparisons or [], dataset_meta, ledger,
        status or {})
    block["manual_review_required"] = bool(block["needs_human_confirmation"])
    notes = []
    if dataset_meta.get("comment_lines"):
        examples = dataset_meta.get("comments") or []
        notes.append(
            "%d non-tabular comment line(s) beginning with '#' were skipped "
            "before parsing%s"
            % (dataset_meta["comment_lines"],
               (" (e.g. %s)" % "; ".join(examples[:3])) if examples else ""))
    ambiguous = {}
    for name, profile in (profiles or {}).items():
        if profile.get("n_ambiguous_numeric"):
            ambiguous[name] = {"n_values": profile["n_ambiguous_numeric"],
                               "examples": profile.get(
                                   "ambiguous_numeric_examples", [])}
    if ambiguous:
        notes.append(
            "%d column(s) hold comma values that are not valid thousands groups "
            "(a likely decimal-comma export); they were left unparsed instead of "
            "being coerced: %s"
            % (len(ambiguous), ", ".join(sorted(ambiguous))))
        block["ambiguous_numeric"] = ambiguous
    if notes:
        block["source_notes"] = notes
    return block


def _summary_text(comparisons, descriptives, dataset_meta):
    parts = []
    if dataset_meta.get("status") == "loaded":
        parts.append("Analysed %s rows x %s columns from %s."
                     % (dataset_meta.get("n_rows"), dataset_meta.get("n_columns"),
                        dataset_meta.get("resolved_path")))
    ok = [c for c in comparisons if c.get("status") != "refused"]
    parts.append("%d descriptive block(s) and %d comparison(s); %d comparison(s) "
                 "produced an inference."
                 % (len(descriptives), len(comparisons), len(ok)))
    for comp in ok:
        interp = comp.get("interpretation") or {}
        if interp.get("statement"):
            parts.append("[%s] %s" % (comp.get("id"), interp["statement"]))
    return " ".join(parts)


def _uncertainty(comparisons):
    out = []
    for comp in comparisons:
        effect = comp.get("effect_size") or {}
        out.append({"id": comp.get("id"),
                    "effect": effect.get("name"),
                    "point": effect.get("value"),
                    "ci_95": effect.get("ci_95"),
                    "calibre": effect.get("calibre"),
                    "assumption_checks": list((comp.get("assumptions") or {}).keys())})
    return out


def _input_inventory(input_dir, dataset_meta):
    """sha256 of every supplied data file, so the run is reproducible from them."""
    inventory = []
    if not input_dir:
        return inventory
    try:
        paths = dio.discover_data_files(input_dir)
    except Exception:  # noqa: BLE001 - the inventory is evidence, never a gate
        return inventory
    for path in paths:
        try:
            inventory.append({"path": os.path.relpath(path, input_dir),
                              "bytes": os.path.getsize(path),
                              "sha256": dio.sha256_file(path)})
        except OSError:
            continue
    return inventory


def _reproducibility(spec, dataset_meta, records, log, clean_table=None,
                     input_dir=None, figure_render=None):
    return {
        "engine": ENGINE,
        "engine_version": VERSION,
        "dataset_hash": dataset_meta.get("sha256"),
        "dataset_path": dataset_meta.get("resolved_path"),
        "dataset_status": dataset_meta.get("status"),
        "dataset_table": dataset_meta.get("table"),
        "sql_query": dataset_meta.get("query"),
        "input_files": _input_inventory(input_dir, dataset_meta),
        "n_analysis_rows": len(records),
        "clean_table_sha256": (clean_table or {}).get("sha256"),
        "spec_sha256": sha256_text(json.dumps(json_safe(spec), sort_keys=True,
                                              ensure_ascii=False)),
        "seed": spec.get("seed", DEFAULT_SEED),
        "bootstrap": spec.get("bootstrap", DEFAULT_BOOTSTRAP),
        "analysis_log_path": "analysis_log.json",
        "reproduce_commands": [
            "python3 scripts/stats.py inspect --input /input --out /app/work/inspection.json",
            "python3 scripts/stats.py prepare --input /input --work /app/work --output /app/output",
            "python3 scripts/stats.py analyze --input /input --work /app/work --output /app/output",
            "python3 scripts/stats.py validate --input /input --work /app/work "
            "--output /app/output --check-determinism",
        ],
        "figures": {"written": [entry.get("path") for entry in (figure_render or [])
                                if entry.get("rendered")],
                    "not_rendered": [{"id": entry.get("id"),
                                      "reason": entry.get("note") or entry.get("error")}
                                     for entry in (figure_render or [])
                                     if not entry.get("rendered")]},
        "steps": [entry.get("step") for entry in log],
        "determinism": "identical input + spec yields byte-identical result.json",
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def render_report(substantive):
    lines = []
    status = substantive["status"]
    lines.append("# Statistical analysis report")
    lines.append("")
    lines.append("**Status:** `%s`  " % status["state"])
    lines.append("**Case:** `%s`" % substantive.get("case_id"))
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(substantive["summary"] or "(no summary)")
    lines.append("")
    if status["reasons"]:
        lines.append("### Status reasons")
        for reason in status["reasons"]:
            lines.append("- %s" % reason)
        lines.append("")
    ds = substantive["dataset"]
    lines.append("## Data")
    lines.append("")
    lines.append("- path: `%s`" % ds.get("resolved_path"))
    lines.append("- rows x columns: %s x %s" % (ds.get("n_rows"), ds.get("n_columns")))
    lines.append("- sha256: `%s`" % ds.get("sha256"))
    if ds.get("query"):
        lines.append("- read-only query: `%s`" % ds["query"])
    lines.append("- rows used after cleaning: %s" % substantive["cleaning"]["n_rows_after"])
    lines.append("")
    lines.append("## Cleaning ledger")
    lines.append("")
    for entry in substantive["cleaning"]["ledger"]:
        lines.append("- **%s** policy=`%s` %s" % (
            entry.get("step"), entry.get("policy"),
            ", ".join("%s=%s" % (k, entry[k]) for k in
                      ("n_rows_before", "n_rows_after", "rows_removed",
                       "n_duplicate_rows", "n_flagged")
                      if k in entry)))
    for warning in substantive["cleaning"]["warnings"]:
        lines.append("- WARNING: %s" % warning)
    clean_table = substantive["cleaning"].get("clean_table")
    if clean_table:
        lines.append("- **cleaned table:** `%s` (%s rows x %s columns, sha256 "
                     "`%s`)" % (clean_table.get("path"), clean_table.get("n_rows"),
                                clean_table.get("n_columns"),
                                clean_table.get("sha256")))
    lines.append("")
    exceptions = substantive.get("exceptions") or {}
    human = exceptions.get("needs_human_confirmation") or []
    unexplained = exceptions.get("unexplained") or []
    if human or unexplained or exceptions.get("source_notes"):
        lines.append("## Exceptions and human confirmation")
        lines.append("")
        for note in (exceptions.get("source_notes") or []):
            lines.append("- source note: %s" % note)
        for item in unexplained:
            lines.append("- unexplained: %s (%s) [%s]"
                         % (item.get("what"), item.get("why"), item.get("where")))
        for item in human:
            lines.append("- **confirm:** %s — %s [%s]; %s"
                         % (item.get("what"), item.get("why"), item.get("where"),
                            item.get("action")))
        lines.append("")
    lines.append("## Descriptive statistics")
    lines.append("")
    for entry in substantive["descriptive_statistics"]:
        unit = (entry.get("unit") or {}).get("unit")
        lines.append("### `%s`%s" % (entry.get("column"),
                                     " [unit: %s]" % unit if unit else ""))
        overall = entry.get("overall") or {}
        if "n" in overall:
            lines.append("- n=%s, mean=%s, sd=%s, median=%s, IQR=%s"
                         % (overall.get("n"), _num(overall.get("mean")),
                            _num(overall.get("sd")), _num(overall.get("median")),
                            _num(overall.get("iqr"))))
            lines.append("- skewness G1=%s, excess kurtosis G2=%s"
                         % (_num(overall.get("skewness_g1")),
                            _num(overall.get("kurtosis_g2_excess"))))
        for label, stats in (entry.get("groups") or {}).items():
            lines.append("  - `%s`: n=%s, mean=%s, sd=%s, median=%s"
                         % (label, stats.get("n"), _num(stats.get("mean")),
                            _num(stats.get("sd")), _num(stats.get("median"))))
        lines.append("")
    lines.append("## Comparisons")
    lines.append("")
    for comp in substantive["comparisons"]:
        lines.append("### `%s` (%s)" % (comp.get("id"), comp.get("design")))
        lines.append("")
        if comp.get("status") == "refused":
            lines.append("- **refused:** %s" % comp.get("refusal_reason"))
            lines.append("")
            continue
        sel = comp.get("test_selection") or {}
        lines.append("- selected test: **%s**" % sel.get("chosen"))
        for cand in sel.get("candidates", []):
            mark = "applicable" if cand["applicable"] else \
                "rejected: " + "; ".join(cand["rejected_because"])
            lines.append("  - `%s` -> %s" % (cand["test"], mark))
        lines.append("- statistic=%s, df=%s, p=%s (alpha=%s)"
                     % (_num(comp.get("test_statistic")), _num(comp.get("df")),
                        _num(comp.get("p_value")), comp.get("alpha")))
        if comp.get("adjusted_p_value") is not None:
            lines.append("- family-adjusted p=%s (%s)"
                         % (_num(comp.get("adjusted_p_value")),
                            comp.get("multiplicity_method")))
        effect = comp.get("effect_size") or {}
        if effect:
            lines.append("- effect %s = %s, 95%% CI %s (%s)"
                         % (effect.get("name"), _num(effect.get("value")),
                            effect.get("ci_95"), effect.get("calibre")))
        interp = comp.get("interpretation") or {}
        if interp.get("statement"):
            lines.append("- **interpretation:** %s" % interp["statement"])
        posthoc = comp.get("posthoc")
        if posthoc:
            lines.append("- **%s** over %s pair(s)" % (posthoc.get("method"),
                                                       posthoc.get("n_pairs")))
            for pair in posthoc.get("comparisons", []):
                if pair.get("status"):
                    lines.append("  - %s vs %s: %s"
                                 % tuple(pair["pair"] + [pair["status"]]))
                    continue
                effect = pair.get("effect_size") or {}
                lines.append("  - %s vs %s: p=%s (adjusted %s), %s=%s, 95%% CI %s"
                             % (pair["pair"][0], pair["pair"][1],
                                _num(pair.get("p_value")),
                                _num(pair.get("holm_adjusted_p")),
                                effect.get("name"), _num(effect.get("value")),
                                effect.get("ci_95")))
        lines.append("")
    lines.append("## Multiplicity control")
    lines.append("")
    for family, info in (substantive["multiplicity"].get("families") or {}).items():
        lines.append("- family `%s`: method=%s, %s test(s), %s rejected"
                     % (family, info.get("method"), info.get("n_tests"),
                        info.get("rejected_count")))
    lines.append("")
    lines.append("## Figure plan")
    lines.append("")
    for chart in substantive["figure_plan"]["charts"]:
        if chart.get("rendered"):
            lines.append("- `%s` for %s -> `%s` (%s observation(s))"
                         % (chart["chart"], chart["id"], chart.get("path"),
                            chart.get("n_observations")))
        else:
            lines.append("- `%s` for %s -> not rendered (%s)"
                         % (chart["chart"], chart["id"],
                            chart.get("note") or chart.get("error")
                            or "not requested"))
    for rule in substantive["figure_plan"].get("rules", []):
        lines.append("- rule: %s" % rule)
    lines.append("")
    lines.append("## Reproducibility")
    lines.append("")
    rep = substantive["reproducibility"]
    lines.append("- engine `%s` %s on Python %s"
                 % (rep.get("engine"), rep.get("engine_version"),
                    (substantive.get("environment") or {}).get("python")))
    lines.append("- dataset sha256 `%s`" % rep.get("dataset_hash"))
    lines.append("- seed %s, bootstrap %s" % (rep.get("seed"), rep.get("bootstrap")))
    lines.append("- %s" % rep.get("determinism"))
    for command in rep.get("reproduce_commands", []):
        lines.append("- run: `%s`" % command)
    if rep.get("input_files"):
        for entry in rep["input_files"]:
            lines.append("- input `%s` sha256 `%s`"
                         % (entry.get("path"), entry.get("sha256")))
    lines.append("")
    if substantive["exceptions"]["refusals"]:
        lines.append("## Refusals")
        lines.append("")
        for reason in substantive["exceptions"]["refusal_reasons"]:
            lines.append("- %s" % reason)
        lines.append("")
    return "\n".join(lines)


def _num(value, digits=6):
    if value is None:
        return "NA"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NA"
        if value != 0 and abs(value) < 1e-4:
            return "%.4g" % value
        text = ("%%.%dg" % digits) % value
        return text
    return str(value)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def inspect_input(input_dir):
    files = dio.discover_data_files(input_dir)
    inspection = {"input_dir": input_dir, "data_files": [], "case": None}
    for path in files:
        entry = {"path": os.path.relpath(path, input_dir),
                 "bytes": os.path.getsize(path),
                 "sha256": dio.sha256_file(path)}
        try:
            table = dio.load_table(path)
            entry["n_rows"] = table.n_rows
            entry["columns"] = list(table.headers)
            if getattr(table, "comments", None):
                entry["n_comment_lines"] = len(table.comments)
                entry["comment_lines"] = list(table.comments[:5])
            entry["profiles"] = {p["name"]: p for p in dio.profile_table(table)}
            entry["duplicates"] = dio.detect_exact_duplicates(table)
            if path.lower().endswith((".db", ".sqlite", ".sqlite3")):
                entry["sqlite_tables"] = dio.sqlite_tables(path)
        except Exception as exc:  # noqa: BLE001
            entry["error"] = "%s: %s" % (type(exc).__name__, exc)
        inspection["data_files"].append(entry)
    case, state = load_case(input_dir)
    contract, pointer = find_contract(case)
    inspection["case"] = {"state": state, "contract_pointer": pointer,
                          "contract_fields": list(contract_fields(contract)),
                          "contract_required": contract_required(contract),
                          "case_id": case_id_of(case)}
    task_path = os.path.join(input_dir, "task.md")
    if os.path.isfile(task_path):
        with open(task_path, "r", encoding="utf-8", errors="replace") as handle:
            inspection["task_excerpt"] = handle.read()[:4000]
    return inspection


def scaffold_spec(input_dir, inspection):
    case, _state = load_case(input_dir)
    contract, pointer = find_contract(case)
    spec = {
        "spec_version": "1.0",
        "case_id": case_id_of(case),
        "dataset": {},
        "field_roles": {},
        "units": {},
        "cleaning": {"missing": {"policy": "complete_case", "columns": [],
                                 "rationale": "to be declared from the case task"},
                     "duplicates": {"policy": "keep", "key_columns": None,
                                    "rationale": "to be declared from the case task"},
                     "outliers": []},
        "descriptives": [],
        "comparisons": [],
        "multiplicity": {"families": {}},
        "alpha": DEFAULT_ALPHA,
        "seed": DEFAULT_SEED,
        "bootstrap": DEFAULT_BOOTSTRAP,
        "figure_plan": True,
        "output_contract_pointer": None,
    }
    if inspection["data_files"]:
        first = inspection["data_files"][0]
        spec["dataset"] = {"path": first["path"],
                           "table": first.get("sqlite_tables") and
                           first["sqlite_tables"][0]["table"] or None,
                           "query": None, "delimiter": None}
        for column, profile in (first.get("profiles") or {}).items():
            if profile["kind"] in ("number", "integer", "number_with_unit"):
                spec["field_roles"][column] = "candidate_outcome"
            elif profile["binary"]:
                spec["field_roles"][column] = "candidate_group"
    if contract:
        spec["output_contract_pointer"] = pointer
    return spec


def cmd_inspect(args):
    inspection = inspect_input(args.input)
    write_json(args.out, inspection)
    print(json.dumps({"data_files": len(inspection["data_files"]),
                      "out": args.out}, ensure_ascii=False))
    return 0


def cmd_prepare(args):
    inspection = inspect_input(args.input)
    write_json(os.path.join(args.work, "inspection.json"), inspection)
    spec_path = os.path.join(args.work, "spec.json")
    if not os.path.isfile(spec_path):
        write_json(spec_path, scaffold_spec(args.input, inspection))
    print(json.dumps({"inspection": os.path.join(args.work, "inspection.json"),
                      "spec": spec_path}, ensure_ascii=False))
    return 0


def write_cleaned_table(output, table, records):
    """Write the analysis-ready table the statistics were computed on.

    The task asks for a *cleaned table* next to the numbers, not only a ledger
    of how many rows moved.  The file is deterministic (declared column order,
    ``\n`` line endings, no index column) and the hash is recorded in
    ``result.json`` so a reader can confirm it is the same table.
    """
    if table is None or not records:
        return None
    headers = list(table.headers)
    path = os.path.join(output, "cleaned_data.csv")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for record in records:
        writer.writerow(["" if record.get(h) is None else record.get(h)
                         for h in headers])
    data = buffer.getvalue().encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(data)
    preview = []
    for record in records[:3]:
        preview.append({h: record.get(h) for h in headers})
    return {
        "path": "cleaned_data.csv",
        "n_rows": len(records),
        "n_columns": len(headers),
        "columns": headers,
        "bytes": len(data),
        "sha256": dio.sha256_bytes(data),
        "preview_rows": preview,
        "note": "the analysis-ready rows after the declared cleaning rules; "
                "one row is one record, no index column is added",
    }


def merge_figure_render(figure_plan, render_records):
    """Attach each figure's real render result to its plan entry."""
    by_id = {entry.get("id"): entry for entry in (render_records or [])}
    for chart in figure_plan.get("charts", []):
        record = by_id.get(chart.get("id"))
        if record:
            for key in ("rendered", "path", "bytes", "sha256", "n_observations",
                        "note", "error"):
                if key in record:
                    chart[key] = record[key]
    figure_plan["rendered_count"] = sum(1 for chart in figure_plan.get("charts", [])
                                        if chart.get("rendered"))
    figure_plan["renderer"] = "dependency-free SVG (scripts/figures.py)"
    return figure_plan


def cmd_analyze(args):
    input_dir, work, output = args.input, args.work, args.output
    os.makedirs(work, exist_ok=True)
    os.makedirs(output, exist_ok=True)
    log = []
    spec_path = args.spec or os.path.join(work, "spec.json")
    case, case_state = load_case(input_dir)
    log.append({"step": "load_case", "present": case_state["present"],
                "error": case_state["error"]})
    if not os.path.isfile(spec_path):
        raise SystemExit("spec.json not found at %s; run prepare first" % spec_path)
    spec = read_json(spec_path)
    if spec.get("case_id") is None:
        spec["case_id"] = case_id_of(case)
    contract, contract_ptr = find_contract(case)
    table, dataset_meta = load_dataset(spec, input_dir)
    load_step = {"step": "load_dataset", "status": dataset_meta["status"],
                 "path": dataset_meta.get("resolved_path"),
                 "error": dataset_meta.get("error")}
    if dataset_meta.get("comment_lines"):
        load_step["comment_lines"] = dataset_meta["comment_lines"]
    log.append(load_step)
    refusals = []
    records = []
    profiles = {}
    ledger = []
    warnings = []
    descriptives = []
    comparisons = []
    figure_plan = {"charts": [], "rules": []}
    if table is not None:
        profiles = {p["name"]: p for p in dio.profile_table(table)}
        raw_records = list(table.records())
        declared_columns = set()
        for comp in (spec.get("comparisons") or []):
            for key in ("outcome", "group", "x", "y", "left", "right", "rows",
                        "cols"):
                if comp.get(key):
                    declared_columns.add(comp[key])
        for item in (spec.get("descriptives") or []):
            if item.get("column"):
                declared_columns.add(item["column"])
        cleaning = spec.get("cleaning") or {}
        if not cleaning.get("missing"):
            cleaning["missing"] = {
                "policy": "complete_case",
                "columns": sorted(declared_columns),
                "rationale": "engine default: missing values are never imputed; "
                             "complete-case over the declared analysis columns",
            }
        miss = cleaning.get("missing") or {}
        if miss.get("columns"):
            declared_columns |= set(miss["columns"])
        if "policy" in miss and miss.get("policy") in ("complete_case", "drop_rows") \
                and not miss.get("columns"):
            miss["columns"] = sorted(declared_columns)
        spec["cleaning"] = cleaning
        records, ledger, warnings = cl.clean_dataset(
            raw_records, cleaning, outcome_columns=list(declared_columns))
        log.append({"step": "clean", "n_before": len(raw_records),
                    "n_after": len(records), "warnings": len(warnings)})
        for column in declared_columns:
            if column not in profiles:
                refusals.append("declared column %r is not present in the dataset"
                                % column)
        descriptives = run_descriptives(records, spec, profiles, log)
    # ---- comparisons ----
    assumptions_all = []
    raw_effects = []
    for comp in (spec.get("comparisons") or []):
        comp_result, effect, assumptions, comp_warnings = run_comparison(
            records, spec, comp, log)
        if comp_result.get("status") == "refused":
            refusals.append(comp_result.get("refusal_reason"))
        comparisons.append(comp_result)
        raw_effects.append((comp, comp_result, effect))
        warnings.extend(comp_warnings)
        assumptions_all.append({"id": comp.get("id"), **assumptions})
    # ---- multiplicity ----
    multiplicity = apply_multiplicity(spec, comparisons)
    log.append({"step": "multiplicity", "method": multiplicity.get("method")})
    # ---- figure plan ----
    if spec.get("figure_plan", True) and table is not None:
        figure_plan = build_figure_plan(records, spec, profiles, comparisons)
    render_records = []
    if figure_plan.get("charts") and not args.no_figures:
        render_records = fig.write_all(figure_plan["charts"], records,
                                       comparisons, output)
        merge_figure_render(figure_plan, render_records)
        log.append({"step": "figures",
                    "written": [entry.get("path") for entry in render_records
                                if entry.get("rendered")],
                    "not_rendered": [entry.get("id") for entry in render_records
                                     if not entry.get("rendered")]})
    clean_table = write_cleaned_table(output, table, records)
    substantive = build_substantive(
        spec, case, table, profiles, records, ledger, warnings, descriptives,
        comparisons, [e for _c, _r, e in raw_effects if e], assumptions_all,
        multiplicity, dataset_meta, log, figure_plan, refusals,
        clean_table=clean_table, input_dir=input_dir,
        figure_render=render_records)
    result, mapping = build_result(substantive, contract, contract_ptr)
    write_json(os.path.join(output, "result.json"), result)
    write_json(os.path.join(output, "analysis_log.json"),
               {"engine": ENGINE, "version": VERSION, "steps": log,
                "spec_sha256": substantive["reproducibility"]["spec_sha256"]})
    write_json(os.path.join(work, "analysis_log.json"),
               {"engine": ENGINE, "version": VERSION, "steps": log})
    write_json(os.path.join(work, "contract_mapping.json"), mapping)
    with open(os.path.join(output, "REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write(render_report(substantive))
    print(json.dumps({"status": substantive["status"]["state"],
                      "comparisons": len(comparisons),
                      "refusals": len(refusals),
                      "result": os.path.join(output, "result.json")},
                     ensure_ascii=False))
    return 0


def apply_multiplicity(spec, comparisons):
    families = (spec.get("multiplicity") or {}).get("families") or {}
    if not families:
        families = {"all": {"method": "holm", "alpha": spec.get("alpha", DEFAULT_ALPHA)}}
    # assign each comparison to a family (explicit or "all")
    assignment = {}
    for comp in comparisons:
        if comp.get("status") == "refused":
            continue
        family = comp.get("multiplicity_family") or "all"
        if family not in families:
            family = "all"
        assignment.setdefault(family, []).append(comp)
    out = {"families": {}, "assignment": {}}
    for family, comps in assignment.items():
        method = families.get(family, {}).get("method", "holm")
        alpha = families.get(family, {}).get("alpha", spec.get("alpha", DEFAULT_ALPHA))
        pvals = [c.get("p_value") for c in comps]
        valid_idx = [i for i, p in enumerate(pvals) if p is not None]
        valid = [pvals[i] for i in valid_idx]
        adjusted = am.adjust_pvalues(valid, method, alpha) if valid else None
        if adjusted:
            for i, idx in enumerate(valid_idx):
                comps[idx]["adjusted_p_value"] = adjusted["adjusted"][i]
                comps[idx]["multiplicity_method"] = method
        out["families"][family] = {"method": method, "alpha": alpha,
                                   "n_tests": len(comps),
                                   "n_adjusted": len(valid),
                                   "rejected_count": adjusted["rejected_count"]
                                   if adjusted else 0,
                                   "adjusted_p_values": adjusted["adjusted"]
                                   if adjusted else []}
        out["assignment"][family] = [c.get("id") for c in comps]
    return out


def cmd_validate(args):
    output = args.output
    result_path = os.path.join(output, "result.json")
    if not os.path.isfile(result_path):
        raise SystemExit("result.json not found under %s" % output)
    result = read_json(result_path)
    case, _state = load_case(args.input)
    contract, _ptr = find_contract(case)
    fields = contract_fields(contract)
    required = contract_required(contract)
    problems = []
    if not isinstance(result, dict):
        problems.append("result.json is not an object")
    if result.get("case_id") in (None, ""):
        problems.append("case_id is missing from result.json")
    for field in required:
        if field not in result or result.get(field) in (None, "", [], {}):
            problems.append("required contract field %r is absent or empty" % field)
    for field in fields:
        if field not in result:
            problems.append("contract field %r is not present" % field)
    # determinism
    if args.check_determinism:
        first_raw = open(result_path, encoding="utf-8").read()
        import subprocess
        second_output = args.output_second or output
        proc = subprocess.run([sys.executable, "-B",
                               os.path.join(_HERE, "stats.py"), "analyze",
                               "--input", args.input, "--work", args.work,
                               "--output", second_output],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            problems.append("determinism re-run failed: %s" % proc.stderr[-400:])
        else:
            second_path = os.path.join(second_output, "result.json")
            if os.path.isfile(second_path):
                second_raw = open(second_path, encoding="utf-8").read()
                if first_raw != second_raw:
                    problems.append("result.json is not byte-identical on re-run")
    report = {"result": result_path, "contract_fields": list(fields),
              "required": required, "problems": problems,
              "valid": not problems}
    write_json(os.path.join(output, "validation.json"), report)
    print(json.dumps({"valid": report["valid"], "problems": problems},
                     ensure_ascii=False))
    return 0 if not problems else 1


def cmd_render(args):
    result = read_json(os.path.join(args.output, "result.json"))
    print(json.dumps({"case_id": result.get("case_id"),
                      "status": result.get("status")}, ensure_ascii=False))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="stats.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("prepare")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("analyze")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--spec")
    p.add_argument("--write-figures", dest="write_figures", action="store_true",
                   help="deprecated alias: figures are rendered by default")
    p.add_argument("--no-figures", dest="no_figures", action="store_true",
                   help="skip SVG figure rendering")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("validate")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--check-determinism", action="store_true")
    p.add_argument("--output-second")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("render")
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_render)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
