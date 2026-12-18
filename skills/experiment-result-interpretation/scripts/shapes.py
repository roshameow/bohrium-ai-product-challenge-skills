#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shapes.py -- decide what each supplied table *is*, and which column plays which role.

The mapping is heuristic and every decision is recorded with the reason that
produced it, so a reader can overrule one line of `spec.json` instead of the
whole run.  Published in references/data-shapes.md.

Roles
    x           the independent run of the experiment (time, displacement, dose,
                split index, wavelength, temperature, cycle ...)
    response    a measured outcome (numeric, not an identifier, not the axis)
    group       a categorical key that identifies sample / batch / channel / well
                / run / split / replicate -- the dimension an anomaly is bound to
    identifier  a row label that is not a measurement

Table kinds
    curve       one or more x-y sweeps, >= 8 points per sweep
    metrics     a small table of outcomes by group (per-run scores, per-batch means)
    matrix      wide numeric block with no clear axis (correlation/confusion style)
    log         only categorical columns (device log / sheet of notes)
    empty       header only, or no rows
"""

from __future__ import annotations

import math
import re

from expio import column_kind, parse_number, split_unit

X_PATTERNS = [
    r"^x$", r"time", r"t_?s$", r"timestamp", r"sec", r"second", r"minute", r"hour",
    r"displac", r"stroke", r"extension", r"deflect", r"strain", r"stretch",
    r"load_?point", r"point", r"index", r"step", r"cycle", r"epoch", r"iter",
    r"split", r"fold", r"k_?fold", r"seed", r"dose", r"conc", r"concentration",
    r"wavelength", r"wavenumber", r"wave", r"temp", r"temperature", r"pressure",
    r"frequency", r"freq", r"voltage", r"current", r"depth", r"distance",
    r"position", r"angle", r"theta", r"2theta", r"shift", r"ppm", r"mz",
]
GROUP_PATTERNS = [
    r"sample", r"specimen", r"coupon", r"subject", r"patient", r"animal",
    r"batch", r"lot", r"group", r"condition", r"treatment", r"arm", r"cohort",
    r"channel", r"^ch$", r"ch_?\d", r"well", r"plate", r"row_?col",
    r"run", r"session", r"trial", r"repeat", r"replicate", r"rep\d*$", r"triplicate",
    r"split", r"fold", r"seed", r"estimator", r"model", r"method", r"algorithm",
    r"operator", r"analyst", r"instrument", r"device", r"sensor", r"probe",
    r"site", r"lab", r"location", r"file", r"source", r"sheet", r"variant",
    r"dilution", r"grade", r"supplier", r"vendor", r"medium", r"strain_id",
]
ID_PATTERNS = [
    r"^id$", r"_id$", r"^no\.?$", r"^number$", r"^num$", r"^#", r"^key$",
    r"^record", r"^uid$", r"^uuid$", r"^name$", r"^label$", r"^comment", r"^note",
]

# a *condition* key makes cells comparable (same object measured under different
# settings); an *identity* key names different objects, whose differences are
# expected and must not be called anomalies
CONDITION_PATTERNS = [
    r"split", r"fold", r"seed", r"run", r"session", r"trial", r"epoch", r"iteration",
    r"cycle", r"channel", r"^ch$", r"ch_?\d", r"well", r"plate", r"replicate",
    r"rep\d*$", r"timepoint", r"time_point", r"treatment", r"dose", r"condition",
    r"group", r"arm", r"operator", r"analyst", r"instrument", r"device", r"site",
    r"lab", r"method", r"estimator", r"model", r"algorithm", r"setting", r"gain",
    r"temperature", r"rate", r"speed", r"pressure", r"level", r"phase", r"step",
]
IDENTITY_PATTERNS = [
    r"sample", r"specimen", r"coupon", r"subject", r"patient", r"animal", r"vial",
    r"batch", r"lot", r"charge", r"^id$", r"_id$", r"^name$", r"^label$", r"supplier",
    r"vendor", r"medium", r"solute", r"analyte", r"compound", r"variant", r"grade",
]

MISSING_TOKENS = {"", "na", "n/a", "nan", "-", "--", "none", "null", "nd", "bdl",
                  "<lod", ">ul", "?", "missing", "n.d."}

# a column named like one of these is a *level* of a designed comparison, not a
# continuous sweep axis (split 5 is a split, not a point on a curve)
LEVEL_PATTERNS = [
    r"split", r"fold", r"seed", r"run", r"session", r"trial", r"epoch", r"iteration",
    r"batch", r"lot", r"group", r"condition", r"treatment", r"arm", r"dose", r"conc",
    r"timepoint", r"time_point", r"cycle", r"replicate", r"rep\d*$", r"sample",
    r"subject", r"patient", r"estimator", r"model", r"method", r"algorithm",
    r"channel", r"well", r"plate", r"operator", r"day", r"week", r"month",
]

# names that denote a pure row/index counter even though they also read as axis
# names: a column called exactly this with 0/1,1,1,... is a counter, not an axis
COUNTER_PATTERNS = [
    r"^index$", r"^idx$", r"^i$", r"^point$", r"load_?point", r"^step$",
    r"^cycle$", r"^epoch$", r"^iter", r"^row$",
]

def _match(name, patterns):
    low = str(name).strip().lower()
    for p in patterns:
        if re.search(p, low):
            return p
    return None


def _numeric_share(tbl, idx):
    vals = tbl.numeric(idx)
    if not vals:
        return 0.0
    return sum(1 for v in vals if v is not None) / float(len(vals))


def _monotone(seq):
    """Fraction of consecutive pairs moving in the dominant direction."""
    clean = [v for v in seq if v is not None]
    if len(clean) < 3:
        return 0.0, 0
    diffs = [b - a for a, b in zip(clean[:-1], clean[1:])]
    pos = sum(1 for d in diffs if d > 0)
    neg = sum(1 for d in diffs if d < 0)
    rev = min(pos, neg)
    direction = 1 if pos >= neg else -1
    return (max(pos, neg) / float(len(diffs)), rev)


def infer_roles(tbl, case_text=""):
    """Return {"x": idx|None, "responses": [idx], "groups": [idx], "ids": [idx],
               "reasons": [...], "confidence": float, "kinds": {idx: kind}}"""
    kinds, reasons = {}, []
    for i, c in enumerate(tbl.columns):
        kinds[i] = column_kind(tbl.raw(i), euro=(i in getattr(tbl, "euro_columns", ())))

    groups, ids, responses = [], [], []
    for i, c in enumerate(tbl.columns):
        base, unit = split_unit(c)
        if kinds[i] == "empty":
            continue
        g = _match(base, GROUP_PATTERNS)
        d = _match(base, ID_PATTERNS)
        if kinds[i] == "categorical":
            if g and len(tbl.distinct(i)) <= max(200, tbl.n_rows // 2):
                groups.append(i)
                reasons.append("column %r is categorical and matches group pattern %r" % (base, g))
            elif d:
                ids.append(i)
                reasons.append("column %r matches identifier pattern %r" % (base, d))
            elif len(tbl.distinct(i)) <= max(12, int(0.2 * tbl.n_rows)) and tbl.n_rows >= 4:
                groups.append(i)
                reasons.append("column %r is categorical with %d levels (<=20%% of rows)"
                               % (base, len(tbl.distinct(i))))
            else:
                ids.append(i)
                reasons.append("column %r is high-cardinality text, treated as a label" % base)
        elif kinds[i] == "numeric":
            base, _unit = split_unit(c)
            levels = len(tbl.distinct(i))
            if _match(base, GROUP_PATTERNS) and levels <= max(10, int(0.2 * tbl.n_rows)):
                groups.append(i)
                reasons.append("column %r is numeric but names a run dimension (level axis) with %d "
                               "distinct values" % (base, levels))
                continue
            vals = tbl.numeric(i)
            clean = [v for v in vals if v is not None]
            # a plain 0/1-based unit-step counter is demoted to an id only when it
            # is not a measurement axis: a column literally called x/time/dose with
            # 0,1,2,... IS the independent axis, not a row counter.  Names that read
            # as an axis but are really counters (index, point, step, cycle, iter)
            # keep the original demotion.
            if (len(clean) >= 5 and clean[0] in (0.0, 1.0)
                    and all(abs(b - a - 1.0) < 1e-9 for a, b in zip(clean[:-1], clean[1:]))
                    and (_match(base, COUNTER_PATTERNS) is not None
                         or _match(base, X_PATTERNS) is None)):
                ids.append(i)
                reasons.append("column %r is a 1-based row counter, not a measurement" % base)
                continue
            responses.append(i)  # provisional; x resolved below

    # choose x: only a numeric column that *is* an axis -- either named like one,
    # or a genuinely monotone run of >= 5 points.  Otherwise leave x unset and let
    # the table be read as a comparison of levels (never invent a sweep axis).
    x_idx, best = None, -1.0
    for i in responses:
        base, _u = split_unit(tbl.columns[i])
        mono, rev = _monotone(tbl.numeric(i))
        if _match(base, LEVEL_PATTERNS):
            continue
        is_axis_name = _match(base, X_PATTERNS) is not None
        looks_like_run = mono >= 0.9 and tbl.n_rows >= 5
        if not (is_axis_name or looks_like_run):
            continue
        score = (2.0 if is_axis_name else 0.0) + mono - 0.5 * (rev / max(1, tbl.n_rows))
        if score > best and tbl.n_rows >= 3:
            best, x_idx = score, i
    if x_idx is not None and len(responses) > 1:
        responses = [i for i in responses if i != x_idx]
        reasons.append("x axis = %r (axis-name match and/or most monotone numeric column)"
                       % tbl.columns[x_idx])
    elif x_idx is not None and len(responses) == 1 and tbl.n_rows >= 15:
        x_idx = None
        reasons.append("single numeric column with no independent axis: treated as response only")

    confidence = 0.85 if responses else 0.0
    if x_idx is None:
        confidence *= 0.6    # a level axis (split/seed/fold/run/dose) means the table compares conditions
    level_axis = False
    if x_idx is not None:
        base_x = split_unit(tbl.columns[x_idx])[0]
        levels_x = len(tbl.distinct(x_idx))
        series = 1
        if groups:
            series = len({tuple(str(tbl.raw(g)[r]).strip() for g in groups)
                          for r in range(tbl.n_rows)}) or 1
        per_series = tbl.n_rows / float(series)
        if _match(base_x, GROUP_PATTERNS) or _match(base_x, LEVEL_PATTERNS) or \
                (levels_x <= 10 and levels_x * 3 <= tbl.n_rows
                 and levels_x <= 0.7 * per_series):
            level_axis = True
            if x_idx not in groups:
                groups.append(x_idx)
            reasons.append("x axis %r carries %d distinct values over %d rows: it is a level "
                           "dimension, so the table is a comparison, not a sweep"
                           % (tbl.columns[x_idx], levels_x, tbl.n_rows))
    return {"x": x_idx, "responses": responses, "groups": groups, "ids": ids,
            "kinds": kinds, "reasons": reasons, "confidence": round(confidence, 3),
            "level_axis": bool(level_axis)}


def classify(tbl, roles):
    if tbl.n_rows == 0 or tbl.n_cols == 0:
        return "empty"
    num_cols = [i for i, k in roles["kinds"].items() if k == "numeric"]
    if not num_cols:
        return "log"
    if roles.get("level_axis"):
        return "metrics"
    if len(num_cols) == 1 and tbl.n_rows >= 4:
        return "metrics"
    if roles["x"] is None:
        return "metrics" if roles["groups"] else "matrix"
    if roles["x"] is not None and tbl.n_rows >= 8:
        return "curve"
    if len(num_cols) >= 3 and tbl.n_rows <= 400:
        return "metrics"
    if len(num_cols) >= 2 and tbl.n_rows > 8:
        return "curve" if roles["x"] is not None else "matrix"
    return "metrics"


def group_key_names(tbl, roles):
    out = []
    for i in roles["groups"]:
        out.append(tbl.columns[i].strip())
    return out


def group_values(tbl, roles, row_idx):
    out = {}
    for i in roles["groups"]:
        val = tbl.raw(i)[row_idx]
        if val is None:
            val = ""
        val = str(val).strip()
        if val != "":
            out[tbl.columns[i].strip()] = val
    return out


def build_series(tbl, roles, max_points=200000):
    """Split a table into sweeps: one per combination of group keys.

    Rows stay in file order, so a series that interleaves traces (device logs with
    a channel column) is recovered without resorting.
    """
    x_idx = roles["x"]
    gidx = roles["groups"]
    if x_idx is None:
        return []
    rows_by_key = {}
    order = []
    for r in range(tbl.n_rows):
        key = tuple(str(tbl.raw(i)[r]).strip() for i in gidx)
        if key not in rows_by_key:
            rows_by_key[key] = []
            order.append(key)
        rows_by_key[key].append(r)
    series = []
    xnum = tbl.numeric(x_idx)
    for key in order:
        idxs = rows_by_key[key]
        xs = [xnum[r] for r in idxs]
        points = []
        for j, r in enumerate(idxs):
            if xs[j] is None:
                continue
            yvals = {}
            for y in roles["responses"]:
                v = tbl.numeric(y)[r]
                if v is not None:
                    yvals[tbl.columns[y].strip()] = v
            if yvals:
                points.append({"row": r, "x": xs[j], "y": yvals})
        if not points:
            continue
        keys = {tbl.columns[i].strip(): key[j] for j, i in enumerate(gidx) if key[j] != ""}
        series.append({"table": tbl, "keys": keys, "points": points,
                       "responders": [tbl.columns[y].strip() for y in roles["responses"]]})
    return series


def value_signature(tbl, roles):
    """Base-name → column indexes, for cross-table comparisons."""
    sig = {}
    for i, c in enumerate(tbl.columns):
        base, unit = split_unit(c)
        key = re.sub(r"[^a-z0-9]+", "_", str(base).lower()).strip("_")
        if not key:
            continue
        sig.setdefault(key, []).append((i, unit, roles["kinds"].get(i)))
    return sig


def entity_column(tbl, roles):
    """Pick the categorical column most likely to be a shared entity key."""
    best, best_score = None, 0.0
    for i in roles["groups"] + roles["ids"]:
        levels = tbl.distinct(i)
        if not levels or len(levels) < 2:
            continue
        unique = len(set(levels)) == len(levels)
        score = 1.0 if unique else 0.5
        base, _ = split_unit(tbl.columns[i])
        if _match(base, [r"sample", r"id", r"name", r"label", r"key"]):
            score += 1.0
        if score > best_score:
            best, best_score = i, score
    return best


def key_roles(tbl, roles):
    """Split the grouping keys into condition keys and identity keys."""
    condition, identity = [], []
    for i in roles["groups"]:
        base = split_unit(tbl.columns[i])[0]
        if _match(base, CONDITION_PATTERNS):
            condition.append(i)
        elif _match(base, IDENTITY_PATTERNS):
            identity.append(i)
        else:
            # an unlabelled categorical key: treat as identity (conservative)
            identity.append(i)
    return condition, identity


def cells_comparable(tbl, roles):
    """Cells may only be compared as anomalies when a condition key varies.

    Different specimens/lots are *expected* to differ; calling that an anomaly is
    the classic false positive this Skill has to avoid.
    """
    condition, _identity = key_roles(tbl, roles)
    return bool(condition)
