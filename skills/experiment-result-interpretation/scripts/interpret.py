#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interpret.py -- interpret supplied experiment outputs: trend, anomalies, causes,
re-check steps, next experiments, and the honest cannot-determine list.

Subcommands
    inspect   which files/tables were found, their profiles, and the inferred roles
    prepare   inspect + a full analysis written immediately (no authoring required)
    analyze   the same pipeline using work/spec.json when the Agent has edited it
    validate  contract/section completeness, threshold doc-vs-config agreement,
              and (optionally) byte-level determinism
    report    print the compact receipt of an existing result.json
    precheck  fast (<1 s) package self-check used before submitting
    selftest  run the shipped test suite

Everything is standard-library only, offline, and deterministic: identical input
and spec.json produce a byte-identical result.json.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import subprocess
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import anomalies as A          # noqa: E402
import causes as C             # noqa: E402
import contract as CT          # noqa: E402
import curves as CV            # noqa: E402
import expio as IO             # noqa: E402
import metrics as M            # noqa: E402
import render as R             # noqa: E402
import shapes as S             # noqa: E402
import steps as ST             # noqa: E402

CFG_PATH = os.path.join(PKG, "config", "thresholds.json")
VERSION = "1.0.0"

CASE_KEYS = ["case_id", "caseId", "id", "task_id", "challenge_id"]
QUESTION_KEYS = ["question", "research_question", "objective", "task", "goal", "prompt",
                 "description", "problem", "题目", "任务", "研究目标"]
CONTRACT_TEXT_KEYS = ["task.md", "task", "readme.md"]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def load_json(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return json.load(fh)


def load_cfg(path=None):
    return load_json(path or CFG_PATH)


def _inline_tables(case, max_depth=3):
    """Tables embedded in case.json (list of records or dict of columns)."""
    found = []

    def walk(node, depth, path):
        if depth > max_depth:
            return
        if isinstance(node, dict):
            for key in ("data", "rows", "records", "measurements", "observations",
                        "table", "tables", "dataset", "points", "readings", "results"):
                if key in node:
                    found.extend(_tables_from(node[key], path + "/" + key))
            for k, v in node.items():
                if k not in ("data", "rows", "records", "measurements", "observations",
                             "table", "tables", "dataset", "points", "readings", "results"):
                    walk(v, depth + 1, path + "/" + str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node[:5]):
                walk(v, depth + 1, path + "/%d" % i)

    def _tables_from(node, path):
        out = []
        if isinstance(node, list) and node and isinstance(node[0], dict):
            cols = []
            for rec in node[:2000]:
                for k in rec:
                    if k not in cols:
                        cols.append(k)
            if len(cols) >= 2:
                rows = [[str(rec.get(c, "")) for c in cols] for rec in node[:2000]
                        if isinstance(rec, dict)]
                out.append(IO.Table(name="case.json%s" % path.replace("/", "!"),
                                    file="case.json", sheet=path.strip("/"),
                                    columns=cols, rows=rows, header_row=0))
        elif isinstance(node, dict):
            series = {k: v for k, v in node.items()
                      if isinstance(v, list) and v and not isinstance(v[0], (dict, list))}
            if len(series) >= 2:
                n = max(len(v) for v in series.values())
                cols = ["index"] + sorted(series)
                rows = [[str(i + 1)] + [str(series[c][i]) if i < len(series[c]) else ""
                                        for c in sorted(series)]
                        for i in range(min(n, 20000))]
                out.append(IO.Table(name="case.json%s" % path.replace("/", "!"),
                                    file="case.json", sheet=path.strip("/"),
                                    columns=cols, rows=rows, header_row=0))
        return out

    if isinstance(case, dict):
        walk(case, 0, "")
    return found


def _append_series_detail(store, flist, resp, units, tbl, cap=30):
    """Per-sweep numbers, capped; always recorded even when the cohort statistic is
    not emitted (one file per trace deliveries)."""
    room = max(0, cap - len(store))
    for f in sorted(flist, key=lambda x: (str(x["group_keys"]), x["response"]))[:room]:
        store.append({
            "response": resp, "group_keys": f["group_keys"],
            "n_points": f["n_points"], "baseline": f["baseline"],
            "endpoint": f["endpoint"], "delta": f["delta"],
            "relative_change": f["relative_change"], "slope": f["slope"],
            "r2": f["r2"], "shape": f["shape"],
            "knee_x": (f.get("knee") or {}).get("x"),
            "plateau": (f.get("plateau") or {}).get("is_plateau"),
            "saturated": (f.get("saturation") or {}).get("is_saturated"),
            "unit": units.get(resp),
            "pointer": tbl.pointer(row_span=(f["rows"][0], f["rows"][-1])),
        })


PEER_KEYS_BATCH = ("batch", "lot", "supplier", "vendor", "charge", "grade")
PEER_KEYS_CHANNEL = ("channel", "ch", "site", "lab", "instrument", "device", "sensor")


def _peer_contradictions(anomaly_list, curve_pool):
    """Exclusion evidence: a key cannot explain a flag whose peers are normal.

    If the flagged sweep shares its batch with two or more sweeps that sit inside
    the cohort band, a batch property would have moved them too; the same logic
    excludes a channel/instrument effect. This is the cheapest real exclusion
    available from the delivered data, and it is reported as contradicting
    evidence instead of being left implicit.
    """
    out = {"H07": [], "H03": []}
    flagged = set()
    for a in anomaly_list:
        if a["rule_id"] != "R09" or (a.get("object") or {}).get("type") != "sweep":
            continue
        gk = (a["object"] or {}).get("group_keys") or {}
        ptr = (a["object"] or {}).get("pointer") or {}
        flagged.add((ptr.get("file"), tuple(sorted(gk.items()))))
    for a in anomaly_list:
        if a["rule_id"] != "R09" or (a.get("object") or {}).get("type") != "sweep":
            continue
        gk = dict(((a["object"] or {}).get("group_keys") or {}))
        ptr = (a["object"] or {}).get("pointer") or {}
        fname = ptr.get("file")
        for key in sorted(gk):
            low = key.lower()
            peers = []
            for f in curve_pool.get(a.get("object", {}).get("response") or "", []):
                ftbl = f.get("table")
                if ftbl is None or ftbl.file != fname:
                    continue
                if f["group_keys"].get(key) != gk[key]:
                    continue
                sig = (ftbl.file, tuple(sorted(f["group_keys"].items())))
                if sig in flagged:
                    continue
                peers.append(f)
            if len(peers) < 2:
                continue
            if any(k in low for k in PEER_KEYS_BATCH):
                out["H07"].append({
                    "anomaly_id": a["id"], "severity": "major",
                    "why": "%d peer object(s) share %s=%s and stay inside the cohort band, "
                           "so the flag is not a property of that group"
                           % (len(peers), key, gk[key])})
            elif any(k in low for k in PEER_KEYS_CHANNEL):
                out["H03"].append({
                    "anomaly_id": a["id"], "severity": "major",
                    "why": "%d peer object(s) were measured on %s=%s and stay inside the "
                           "cohort band, so a channel/instrument offset cannot explain the flag"
                           % (len(peers), key, gk[key])})
    return {k: v for k, v in out.items() if v}


def _deep_get(case, keys, max_depth=4, allow_mapping=False):
    """Depth-first search for the first of `keys` (case-insensitive)."""
    lowered = [k.lower() for k in keys]

    def walk(node, depth):
        if depth > max_depth:
            return None
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k).lower() in lowered and (isinstance(v, (str, int, float, list, tuple))
                                                 or (allow_mapping and isinstance(v, dict))):
                    if isinstance(v, str) and len(v) > 4000:
                        continue
                    return v
            for v in node.values():
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        elif isinstance(node, list):
            for v in node[:30]:
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        return None

    return walk(case, 0)


def sanitize(obj, digits=4):
    """JSON-safe, rounded, deterministic container."""
    if isinstance(obj, dict):
        out = {}
        for k in obj:
            v = sanitize(obj[k], digits)
            if v is None and isinstance(obj[k], str):
                v = obj[k]
            out[str(k)] = v
        return out
    if isinstance(obj, (list, tuple)):
        return [sanitize(v, digits) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        return M.sig(obj, digits)
    if isinstance(obj, int):
        return obj
    return obj


def _swap_points(features):
    """Replace the (x, y) pairs used by the point-outlier rule with nothing."""
    for f in features:
        f.pop("_points", None)
    return features


DIMENSIONLESS_NAME_RE = re.compile(r"acc|f1|auc|score|precision|recall|rate|ratio|index|"
                                   r"corr|r2|pval|p_value|fraction|frac|fdr|rmse_pct|"
                                   r"准确|召回|精确|得分|率|相关系数", re.I)


def resolve_unit(tbl, idx, spec_units=None):
    """Declared unit > spec override > explicit dimensionless > 'not declared'.

    A score that is reported as a fraction is *given* that unit instead of being
    left blank, so a quantitative summary always states what its numbers mean.
    """
    name = tbl.columns[idx].strip()
    unit = tbl.columns_units.get(idx)
    if unit:
        return unit, "header"
    if spec_units and spec_units.get(name):
        return spec_units[name], "spec"
    vals = [v for v in tbl.numeric(idx) if v is not None]
    if vals and DIMENSIONLESS_NAME_RE.search(name) and min(vals) >= 0 and max(vals) <= 1.0:
        return "fraction (0-1)", "dimensionless_rule"
    if vals and min(vals) >= 0 and max(vals) <= 1.0 and DIMENSIONLESS_NAME_RE.search(name):
        return "fraction (0-1)", "dimensionless_rule"
    return "not declared", "undeclared"


def _unit_map(tbl, roles, spec_units=None):
    out = {}
    for i in roles["responses"]:
        out[tbl.columns[i].strip()] = resolve_unit(tbl, i, spec_units)[0]
    for i in roles["groups"] + ([roles["x"]] if roles["x"] is not None else []):
        if i is None:
            continue
        out[tbl.columns[i].strip()] = tbl.columns_units.get(i)
    return out


def _sig_figures(tbl, idx):
    best = 0
    for tok in tbl.raw(idx)[:500]:
        s = M.significant_figures_of(tok)
        if s:
            best = max(best, s)
    return best


# --------------------------------------------------------------------------- #
# inventory
# --------------------------------------------------------------------------- #

COLUMN_EVIDENCE_PATTERNS = {
    "device_log": [r"instrument", r"device", r"session", r"tare", r"zero_?offset", r"calib",
                   r"acquisition_?log", r"log_id", r"run_?log"],
    "batch_labels": [r"batch", r"lot", r"charge", r"prep"],
    "operator_or_protocol_log": [r"operator", r"analyst", r"protocol", r"revision", r"version"],
    "environmental_log": [r"temp", r"humid", r"rh\b", r"ambient", r"pressure", r"climate"],
}


def _column_has_values(tbl, idx):
    """A header alone is not evidence: blank/missing cells do not supply a label."""
    missing = set(S.MISSING_TOKENS) | {"n/d", "<loq", ">loq", "<dl"}
    for raw in tbl.raw(idx):
        v = str(raw).strip().lower()
        if v and v not in missing and not v.startswith(("<", ">", "≤", "≥")) and v not in {"n.a.","not reported","未记录","缺失","未提供","n.d","未检出"}:
            return True
    return False


def evidence_inventory(tables, roles_by_name, case, spec, kinds):
    evidence = {k: False for k in COLUMN_EVIDENCE_PATTERNS}
    evidence.update({"declared_range": False, "declared_bounds": False, "units_declared": True,
                     "axes": False, "time_order": False, "replicates_ge_3": False,
                     "raw_instrument_export": False, "independent_channel": False,
                     "computational_table": False, "physical_table": False})
    COMPUTATIONAL_KEYS = re.compile(r"estimator|model|method|algorithm|seed|split|fold|"
                                    r"classifier|regressor|pipeline|feature", re.I)
    COMPUTATIONAL_RESP = re.compile(r"acc|f1|auc|rmse|mae|loss|score|precision|recall|"
                                    r"corr|r2|silhouette|logloss", re.I)
    PHYSICAL_UNITS = {"n", "kn", "mpa", "kpa", "pa", "mm", "cm", "m", "s", "ms", "min",
                      "h", "c", "k", "degc", "mg/l", "mg_per_l", "g/l", "ug/ml", "%", "hz",
                      "v", "a", "mm/min", "n/mm"}
    facts = []
    group_keys, response_names, responses_without_unit = [], [], []

    for t in tables:
        roles = roles_by_name[t.name]
        for i, col in enumerate(t.columns):
            low = str(col).lower()
            has_values = _column_has_values(t, i)
            for key, pats in COLUMN_EVIDENCE_PATTERNS.items():
                if has_values and any(re.search(p, low) for p in pats):
                    evidence[key] = True
            if has_values and re.search(r"raw|acquisition|instrument export", low):
                evidence["raw_instrument_export"] = True
        if kinds.get(t.name) == "curve":
            evidence["physical_table"] = True
            if sum(_column_has_values(t,j) for j in roles["responses"]) >= 2:
                # two different measurands on the same object can corroborate an event;
                # two scores of the same model cannot
                evidence["independent_channel"] = True
        for i in roles["groups"]:
            if COMPUTATIONAL_KEYS.search(str(t.columns[i])):
                evidence["computational_table"] = True
        for i in roles["responses"]:
            name = str(t.columns[i])
            unit = (t.columns_units.get(i) or "").strip().lower()
            if COMPUTATIONAL_RESP.search(name):
                evidence["computational_table"] = True
            if unit in PHYSICAL_UNITS:
                evidence["physical_table"] = True
        for i in roles["groups"]:
            group_keys.append(t.columns[i].strip())
        for i in roles["responses"]:
            nm = t.columns[i].strip()
            response_names.append(nm)
            unit, how = resolve_unit(t, i, spec.get("units"))
            if how == "undeclared":
                responses_without_unit.append(nm)
        if roles["x"] is not None and _column_has_values(t, roles["x"]):
            evidence["axes"] = True
            if re.search(r"time|date|stamp|clock|t_s|second", t.columns[roles["x"]].lower()):
                evidence["time_order"] = True

    evidence["units_declared"] = not responses_without_unit
    declared_range = (spec.get("declared_range")
                      or _deep_get(case, ["declared_range", "full_scale", "instrument_range",
                                          "range_full_scale", "load_cell_rating", "量程", "满量程"]))
    declared_bounds = spec.get("bounds") or _deep_get(case, ["bounds", "physical_bounds",
                                                            "physical_limits", "limits",
                                                            "有效范围", "物理边界"],
                                                     allow_mapping=True)
    evidence["declared_range"] = bool(declared_range)
    evidence["declared_bounds"] = bool(declared_bounds)
    if declared_range:
        facts.append("declared_range=%s" % str(declared_range)[:80])

    unreadable = []
    for fr in (spec.get("_file_reports") or []):
        if not fr["read"]:
            unreadable.append({"file": fr["file"], "reason": fr["reason"]})

    question = _deep_get(case, QUESTION_KEYS)
    inventory = {
        "evidence": evidence,
        "facts": facts,
        "group_keys": sorted(set(group_keys)),
        "response_names": sorted(set(response_names)),
        "responses_without_unit": sorted(set(responses_without_unit)),
        "unreadable_files": unreadable,
        "declared_range": declared_range,
        "declared_bounds": declared_bounds,
        "question": question,
        "kinds": kinds,
    }
    return inventory


# --------------------------------------------------------------------------- #
# the analysis
# --------------------------------------------------------------------------- #

def analyze(input_dir, work_dir, output_dir, spec=None, cfg=None, write=True):
    cfg = cfg or load_cfg()
    spec = dict(spec or {})
    digits = cfg["digits"]["significant_figures"]

    case, case_path = {}, None
    for cand in ("case.json", "input.json", "case.yaml"):
        p = os.path.join(input_dir, cand)
        if os.path.isfile(p) and cand.endswith(".json"):
            try:
                case = load_json(p)
                case_path = p
                break
            except Exception:
                case, case_path = {}, None
    task_text = ""
    for cand in ("task.md", "TASK.md", "README.md"):
        p = os.path.join(input_dir, cand)
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                task_text = fh.read()
            break

    case_id = None
    if isinstance(case, dict):
        for k in CASE_KEYS:
            if isinstance(case.get(k), str):
                case_id = case[k]
                break
    case_id = spec.get("case_id") or case_id or _deep_get(case, CASE_KEYS) or \
        (os.path.basename(os.path.abspath(input_dir)) or "case")

    tables, file_reports, skipped_files = IO.load_tables(
        input_dir, max_rows=cfg["resources"]["max_rows_per_table"],
        max_files=cfg["resources"]["max_files"])
    spec["_file_reports"] = file_reports

    decisions = []
    # a case may embed its table inline instead of naming a file
    for extra in _inline_tables(case):
        extra.file = "case.json"
        tables.append(extra)
        decisions.append({"step": "inline_table", "table": extra.name,
                          "decision": {"rows": extra.n_rows, "columns": extra.columns},
                          "reason": "tabular array embedded in case.json"})

    roles_by_name, kinds = {}, {}
    for t in tables:
        roles = S.infer_roles(t, task_text)
        roles_by_name[t.name] = roles
        kinds[t.name] = S.classify(t, roles)
        decisions.append({"step": "infer_roles", "table": t.name,
                          "decision": {"kind": kinds[t.name], "x": t.columns[roles["x"]]
                                       if roles["x"] is not None else None,
                                       "responses": [t.columns[i] for i in roles["responses"]],
                                       "groups": [t.columns[i] for i in roles["groups"]]},
                          "reason": "; ".join(roles["reasons"][:4]) or "no role pattern matched"})
    # spec overrides
    for tname, override in (spec.get("tables") or {}).items():
        if tname in roles_by_name:
            roles = roles_by_name[tname]
            for k in ("x", "responses", "groups", "ids"):
                if k in override and isinstance(override[k], list) is (k != "x"):
                    roles[k] = override[k]
                elif k == "x" and "x" in override:
                    roles[k] = override[k]
            decisions.append({"step": "spec_override", "table": tname,
                              "decision": override, "reason": "author override in spec.json"})

    curve_tables = [t for t in tables if kinds[t.name] == "curve"]
    inventory = evidence_inventory(tables, roles_by_name, case, spec, kinds)
    # case-level physical declarations are input metadata, not only spec overrides
    effective_bounds = {}
    for mapping in (inventory.get('declared_bounds'), spec.get('bounds')):
        if not isinstance(mapping,dict):continue
        for channel, pair in mapping.items():
            if isinstance(pair,dict):pair=[pair.get('min'),pair.get('max')]
            if not isinstance(pair,(list,tuple)) or len(pair)!=2:continue
            if any(v is not None and (type(v) not in (int,float) or not __import__('math').isfinite(v)) for v in pair):continue
            if pair==[None,None] or (None not in pair and pair[0]>pair[1]):continue
            effective_bounds[channel]=pair
    effective_non_negative=set()
    for declared in (_deep_get(case, ['non_negative','nonnegative','non_negative_columns','must_be_non_negative']),spec.get('non_negative')):
        if isinstance(declared,str):declared=[declared]
        if isinstance(declared,(list,tuple)):
            effective_non_negative.update(k for k in declared if isinstance(k,str))

    det = A.attach_cell_rule(A.Detector(cfg, digits))
    table_records, trend_records, quant_items = [], [], []
    curve_pool = {}          # response -> per-sweep features, across every curve table
    curve_pool_units = {}
    COHORT_FEATURES = ["baseline", "endpoint", "amplitude", "slope", "head_slope", "tail_slope"]
    series_detail = []
    resolution = {}
    unit_conflicts = []

    # cross-table unit conflicts on the same base name
    base_units = {}
    for t in tables:
        for i, c in enumerate(t.columns):
            base, unit = IO.split_unit(c)
            key = re.sub(r"[^a-z0-9]+", "_", str(base).lower()).strip("_")
            if unit:
                base_units.setdefault(key, set()).add(unit)
    for key, units in sorted(base_units.items()):
        if len(units) > 1:
            unit_conflicts.append({"metric": key, "units": sorted(units),
                                   "effect": "values from different sources cannot be compared "
                                             "before a declared conversion"})

    for t in tables:
        roles = roles_by_name[t.name]
        kind = kinds[t.name]
        units = _unit_map(t, roles, spec.get("units"))
        rec = {"name": t.name, "file": t.file, "sheet": t.sheet, "rows": t.n_rows,
               "columns": t.n_cols, "kind": kind, "header_row": t.header_row,
               "units": {k: v for k, v in units.items() if v},
               "decimals": {t.columns[i]: t.columns_decimals.get(i)
                            for i in range(t.n_cols) if t.columns_decimals.get(i)},
               "comment_lines": t.comment_lines, "truncated": t.truncated,
               "role_confidence": roles["confidence"],
               "unit_conflicts": [u["metric"] for u in unit_conflicts
                                  if u["metric"] in " ".join(t.columns).lower()]}
        table_records.append(rec)

        det.r01_missing(t, roles)
        det.r02_duplicates(t)
        det.r03_zero_variance(t, roles)
        det.r04_scale_jump(t, roles)
        det.r15_order(t, roles)
        det.r07_bounds(t, roles, effective_bounds)
        det.r08_negative(t, roles, effective_non_negative)

        if kind in ("curve", "matrix") and roles["responses"] and roles["x"] is not None:
            series = S.build_series(t, roles)
            features = []
            for s in series:
                for resp in s["responders"]:
                    try:
                        _declared = inventory.get("declared_range")
                        if isinstance(_declared, (list, tuple)) and len(_declared) == 2:
                            _declared_max = _declared[1]
                        else:
                            try:
                                _declared_max = float(_declared)
                            except (TypeError, ValueError):
                                _declared_max = None
                        f = CV.curve_features(s, resp, cfg, units, declared_max=_declared_max)
                    except Exception as exc:  # a pathological sweep must not kill the run
                        decisions.append({"step": "curve_features", "table": t.name,
                                          "decision": "skipped",
                                          "reason": "%s: %s" % (type(exc).__name__, str(exc)[:120])})
                        continue
                    if f is None:
                        continue
                    f["_points"] = [(p["x"], p["y"][resp]) for p in s["points"]
                                    if p["y"].get(resp) is not None]
                    features.append(f)
            if features:
                feats_by_resp = {}
                for f in features:
                    feats_by_resp.setdefault(f["response"], []).append(f)
                    f["table"] = t
                for resp, flist in sorted(feats_by_resp.items()):
                    curve_pool.setdefault(resp, []).extend(flist)
                    curve_pool_units[resp] = curve_pool_units.get(resp) or units.get(resp)
                    det.r05_axis_reversals(t, roles, flist)
                    det.r06_saturation(t, roles, flist)
                    det.r09_cohort(t, roles, flist, COHORT_FEATURES)
                    saturated = {tuple(sorted(f["group_keys"].items())) for f in flist
                                 if (f["saturation"] or {}).get("is_saturated")}
                    det.r10_shape(t, flist, exclude=saturated)
                    det.r11_point_outliers(t, roles, flist)
                    # one sweep per file: the per-file cohort statistic is not
                    # informative and would flood the summary, so only the
                    # cross-file pass (below) reports it
                    emit_table_level = (len(flist) >= 4) or (len(curve_tables) <= 1)
                    if not emit_table_level:
                        _append_series_detail(series_detail, flist, resp, units, t)
                        continue
                    idx = t.col_index(resp)
                    dec = t.columns_decimals.get(idx)
                    resolution[resp] = dec
                    sigfigs = _sig_figures(t, idx) if idx is not None else None
                    cohort_med_base = M.median([f["baseline"] for f in flist])
                    cohort_med_end = M.median([f["endpoint"] for f in flist])
                    cohort_sig = M.robust_sigma([f["endpoint"] for f in flist])
                    quant_items.append({
                        "response": resp, "unit": units.get(resp), "n": len(flist),
                        "n_points_total": sum(f["n_points"] for f in flist),
                        "baseline": cohort_med_base, "endpoint": cohort_med_end,
                        "delta": (cohort_med_end - cohort_med_base)
                                 if None not in (cohort_med_base, cohort_med_end) else None,
                        "relative_change": M.rel_change(cohort_med_base, cohort_med_end),
                        "spread_robust_sigma": cohort_sig,
                        "measured_decimals": dec, "max_significant_figures_in_data": sigfigs,
                        "aggregation": "median over %d sweep(s)" % len(flist),
                        "fit_label": "cohort median of per-sweep OLS slope",
                        "pointer": t.pointer(row_span=(0, max(0, t.n_rows - 1)), column=resp),
                    })
                    dirs = {}
                    plateau_n = knee_n = sat_n = 0
                    for f in flist:
                        dirs[f["direction"]] = dirs.get(f["direction"], 0) + 1
                        plateau_n += 1 if (f["plateau"] or {}).get("is_plateau") else 0
                        knee_n += 1 if f.get("knee") else 0
                        sat_n += 1 if (f["saturation"] or {}).get("is_saturated") else 0
                    dominant = max(dirs.items(), key=lambda kv: (kv[1], kv[0]))[0]
                    trend_records.append({
                        "response": resp, "scope": "cohort of %d sweep(s) in %s"
                                                   % (len(flist), t.name),
                        "direction": dominant,
                        "direction_counts": dirs,
                        "change_text": "%s -> %s (%s)"
                                       % (M.fmt_value(cohort_med_base, digits, units.get(resp)),
                                          M.fmt_value(cohort_med_end, digits, units.get(resp)),
                                          ("%+.1f%%" % (100 * M.rel_change(cohort_med_base,
                                                                           cohort_med_end))
                                           if M.rel_change(cohort_med_base, cohort_med_end)
                                           is not None else "n/a")),
                        "interval_text": "cohort band = median ± robust sigma",
                        "interval": {"median": cohort_med_end, "robust_sigma": cohort_sig,
                                     "lower": (cohort_med_end - cohort_sig)
                                              if None not in (cohort_med_end, cohort_sig) else None,
                                     "upper": (cohort_med_end + cohort_sig)
                                              if None not in (cohort_med_end, cohort_sig) else None},
                        "shape_text": "%d/%d plateau, %d/%d show a knee, %d/%d at ceiling"
                                      % (plateau_n, len(flist), knee_n, len(flist), sat_n, len(flist)),
                        "fit_method": flist[0]["fit_method"],
                        "unit": units.get(resp),
                        "notes": ["knee = max distance from the first-last chord on the raw "
                                  "points, cross-checked with the second difference",
                                  "plateau rule: %s" % (flist[0]["plateau"] or {}).get("rule", "-")],
                        "pointer": t.pointer(row_span=(0, max(0, t.n_rows - 1)), column=resp),
                    })
                    _append_series_detail(series_detail, flist, resp, units, t)
        elif kind in ("metrics", "matrix") and roles["responses"]:
            cells = CV.group_cells(t, roles, cfg)
            det_resp = sorted({c["response"] for c in cells})
            condition, _ = S.key_roles(t, roles)
            comparable = any(len({s.strip() for s in t.labels(i)
                                  if s.strip().lower() not in S.MISSING_TOKENS}) > 1
                             for i in condition)
            for resp in det_resp:
                det.r09_cells(t, cells, resp, comparable=comparable)
            if cells and len({(c["response"], c["cell_label"]) for c in cells}) <= 30:
                cell_median = {}
                for resp in sorted({c["response"] for c in cells}):
                    cell_median[resp] = M.median([c["mean"] for c in cells
                                                 if c["response"] == resp])
                for c in sorted(cells, key=lambda c: (c["response"], c["cell_label"])):
                    quant_items.append({
                        "response": c["response"],
                        "unit": c["unit"] or units.get(c["response"]), "n": c["n"],
                        "cell": c["cell_label"], "mean": c["mean"], "sd": c["sd"],
                        "cell_median": cell_median.get(c["response"]),
                        "relative_change": M.rel_change(cell_median.get(c["response"]),
                                                        c["mean"]),
                        "measured_decimals": c["decimals"],
                        "aggregation": "mean of %d row(s) in this cell; cells never count as "
                                       "replicates of each other" % c["n"],
                        "fit_label": "measured cell mean",
                        "pointer": t.pointer(row_span=(c["rows"][0], c["rows"][-1]),
                                             column=c["response"]),
                    })
            trends = CV.metric_trends(t, roles, cfg)
            det.r12_level_gap(t, trends)
            det.r13_replication(t, trends)
            for tr in trends:
                idx = t.col_index(tr["response"])
                dec = t.columns_decimals.get(idx)
                resolution[tr["response"]] = dec
                inventory["evidence"]["replicates_ge_3"] = (
                    inventory["evidence"]["replicates_ge_3"]
                    or tr.get("min_cell_n", tr["min_replicates"]) >= cfg["anomaly"]["min_replicates"])
                for pt in tr["points"]:
                    quant_items.append({
                        "response": tr["response"],
                        "unit": tr["unit"] or units.get(tr["response"]), "n": pt["n"],
                        "level": pt["level"], "level_dimension": tr["level_dimension"],
                        "mean": pt["mean"], "sd": pt["sd"],
                        "delta": (pt["mean"] - tr["points"][0]["mean"])
                                 if None not in (pt["mean"], tr["points"][0]["mean"]) else None,
                        "relative_change": M.rel_change(tr["points"][0]["mean"], pt["mean"]),
                        "measured_decimals": dec,
                        "max_significant_figures_in_data": _sig_figures(t, idx)
                        if idx is not None else None,
                        "aggregation": "mean of %d row(s) grouped by %s (cells: %s)"
                                       % (pt["n"], tr["level_dimension"],
                                          tr.get("cell_composition")),
                        "fit_label": "per-level mean",
                        "pointer": t.pointer(row_span=(pt["rows"][0], pt["rows"][-1]),
                                             column=tr["response"]) if pt["rows"] else None,
                    })
                present = tr["points"]
                ordered = bool(tr.get("levels_ordered", True)) and \
                    tr.get("level_dimension_kind") == "condition"
                trend_records.append({
                    "response": tr["response"], "scope": "%s across %s (%s dimension)"
                                                         % (t.name, tr["level_dimension"],
                                                            tr.get("level_dimension_kind", "?")),
                    "direction": (("rising" if (tr["level_slope"] or 0) > 0
                                   else ("falling" if (tr["level_slope"] or 0) < 0 else "flat"))
                                  if ordered else "descriptive (levels not ordered)"),
                    "change_text": (("%s (worst %s) -> %s (best %s)"
                                     % (M.fmt_value(tr["worst"]["mean"], digits, tr["unit"]),
                                        tr["worst"]["level"],
                                        M.fmt_value(tr["best"]["mean"], digits, tr["unit"]),
                                        tr["best"]["level"])) if ordered else
                                    ("range %s .. %s over %d distinct objects; median %s"
                                     % (M.fmt_value(tr["worst"]["mean"], digits, tr["unit"]),
                                        M.fmt_value(tr["best"]["mean"], digits, tr["unit"]),
                                        tr["n_levels"],
                                        M.fmt_value(M.median([p["mean"] for p in present]),
                                                    digits, tr["unit"])))),
                    "interval_text": "within-level sd = %s; gap/sd = %s"
                                     % (M.fmt_value(tr["mean_within_level_sd"], digits, tr["unit"]),
                                        M.fmt_num(tr["spread_over_within_sd"], 3)),
                    "interval": {"within_level_sd": tr["mean_within_level_sd"],
                                 "spread": tr["spread"],
                                 "levels": [p["level"] for p in present],
                                 "means": [p["mean"] for p in present]},
                    "shape_text": ("level slope %s per %s step across %d levels; %d row(s) per "
                                   "level, %s replicate(s) per measured cell"
                                   % (M.fmt_num(tr["level_slope"], 4), tr["level_dimension"],
                                      tr["n_levels"], tr["min_replicates"],
                                      tr.get("min_cell_n", tr["min_replicates"]))
                                   if ordered else
                                   ("levels are distinct objects (%d levels), so no ordering or "
                                    "slope is claimed; between-object spread %s vs mean "
                                    "within-cell sd %s"
                                    % (tr["n_levels"],
                                       M.fmt_value(tr["spread"], digits, tr["unit"]),
                                       M.fmt_value(tr["mean_within_level_sd"], digits,
                                                   tr["unit"])))),
                    "fit_method": ("OLS of level mean against level order (0..n-1)" if ordered
                                   else "none: the level dimension has no natural order"),
                    "unit": tr["unit"] or units.get(tr["response"]),
                    "notes": ["a gap below 3x the within-level sd is not separated from run noise",
                              "levels are ordered numerically only when every level parses as a "
                              "number and the dimension names a condition (split/seed/run)"],
                    "pointer": t.pointer(row_span=(tr["rows"][0], tr["rows"][-1]),
                                         column=tr["response"]),
                })
        else:
            decisions.append({"step": "extraction", "table": t.name,
                              "decision": "profile only",
                              "reason": "no numeric response with an axis or grouping dimension"})

    # cross-file cohort pass: a case may deliver one file per trace (197 raw
    # sweeps), so the cohort has to be built across files, not only inside one
    cross_file_flags = {}
    for resp in sorted(curve_pool):
        flist = curve_pool[resp]
        contributing = {}
        for f in flist:
            contributing.setdefault(id(f["table"]), f["table"].file)
        if len(flist) < 4 or len(contributing) < 2:
            continue
        before = len(det.findings)
        det.r09_cohort(None, None, flist, COHORT_FEATURES,
                       scope="cross-file cohort of %d sweeps from %d files"
                             % (len(flist), len(contributing)))
        for finding in det.findings[before:]:
            ptr = (finding.get("object") or {}).get("pointer") or {}
            cross_file_flags[finding["title"]] = ptr.get("file")
        cohort_med_base = M.median([f["baseline"] for f in flist])
        cohort_med_end = M.median([f["endpoint"] for f in flist])
        cohort_sig = M.robust_sigma([f["endpoint"] for f in flist])
        dirs = {}
        plateau_n = knee_n = sat_n = 0
        for f in flist:
            dirs[f["direction"]] = dirs.get(f["direction"], 0) + 1
            plateau_n += 1 if (f["plateau"] or {}).get("is_plateau") else 0
            knee_n += 1 if f.get("knee") else 0
            sat_n += 1 if (f["saturation"] or {}).get("is_saturated") else 0
        dominant = max(dirs.items(), key=lambda kv: (kv[1], kv[0]))[0]
        unit = curve_pool_units.get(resp)
        trend_records.append({
            "response": resp,
            "scope": "cross-file cohort of %d sweep(s) from %d file(s)"
                     % (len(flist), len(contributing)),
            "direction": dominant, "direction_counts": dirs,
            "change_text": "%s -> %s (%s)"
                           % (M.fmt_value(cohort_med_base, digits, unit),
                              M.fmt_value(cohort_med_end, digits, unit),
                              ("%+.1f%%" % (100 * M.rel_change(cohort_med_base, cohort_med_end))
                               if M.rel_change(cohort_med_base, cohort_med_end) is not None
                               else "n/a")),
            "interval_text": "cohort band = median ± robust sigma across files",
            "interval": {"median": cohort_med_end, "robust_sigma": cohort_sig,
                         "lower": (cohort_med_end - cohort_sig)
                                  if None not in (cohort_med_end, cohort_sig) else None,
                         "upper": (cohort_med_end + cohort_sig)
                                  if None not in (cohort_med_end, cohort_sig) else None,
                         "files": len(contributing)},
            "shape_text": "%d/%d plateau, %d/%d show a knee, %d/%d at a repeated maximum"
                          % (plateau_n, len(flist), knee_n, len(flist), sat_n, len(flist)),
            "fit_method": flist[0]["fit_method"],
            "unit": unit,
            "notes": ["the cohort is pooled across files because the sweeps arrive one file "
                      "per trace",
                      "a sweep is compared with its own table's cohort first; this pass adds "
                      "the cross-file comparison"],
            "pointer": {"file": sorted(contributing.values())[0], "rows": [1, 1],
                        "column": resp, "files_in_cohort": len(contributing)},
        })
        quant_items.append({
            "response": resp, "unit": unit, "n": len(flist),
            "n_points_total": sum(f["n_points"] for f in flist),
            "baseline": cohort_med_base, "endpoint": cohort_med_end,
            "delta": (cohort_med_end - cohort_med_base)
                     if None not in (cohort_med_base, cohort_med_end) else None,
            "relative_change": M.rel_change(cohort_med_base, cohort_med_end),
            "spread_robust_sigma": cohort_sig,
            "aggregation": "median over %d sweeps pooled from %d files"
                           % (len(flist), len(contributing)),
            "fit_label": "cohort median of per-sweep OLS slope",
            "pointer": {"file": sorted(contributing.values())[0], "rows": [1, 1],
                        "column": resp, "files_in_cohort": len(contributing)},
        })

    pairs = A.cross_source_pairs(tables, roles_by_name, cfg)
    if pairs:
        det.r14_cross_source(pairs)

    anomaly_list = _swap_points_keep(det.to_list())

    # per-object context so a requirement like "computational table" is judged on
    # the object the finding belongs to, not on whatever else the run contains
    def _context_of(a):
        obj = a.get("object") or {}
        name = obj.get("table")
        if not name:
            fname = (obj.get("pointer") or {}).get("file")
            for tname in kinds:
                tr = [r for r in table_records if r["name"] == tname]
                if tr and (tr[0]["file"] == fname or tname == fname):
                    name = tname
                    break
        kind = kinds.get(name)
        if kind == "curve":
            return "physical"
        if kind in ("metrics", "matrix"):
            return "computational"
        return "unknown"

    for a in anomaly_list:
        a["context"] = _context_of(a)

    # saturation vs declared range fact
    if inventory["declared_range"]:
        rng = inventory["declared_range"]
        sat_values = [a["observed"].get("maximum") for a in anomaly_list
                      if a["rule_id"] == "R06" and isinstance(a.get("observed"), dict)]
        try:
            hi = rng[1] if isinstance(rng, (list, tuple)) and len(rng) == 2 else float(rng)
            inventory["saturation_equals_full_scale"] = bool(
                sat_values and any(abs(v - hi) <= 1e-6 * max(1.0, abs(hi)) for v in sat_values
                                   if isinstance(v, (int, float))))
        except (TypeError, ValueError):
            inventory["saturation_equals_full_scale"] = None
    else:
        inventory["saturation_equals_full_scale"] = None

    inventory["peer_contradictions"] = _peer_contradictions(anomaly_list, curve_pool)
    hypotheses = C.rank_hypotheses(anomaly_list, inventory, cfg)
    recheck_steps, skipped_templates = ST.build_recheck_steps(
        anomaly_list, hypotheses, inventory, cfg, {t.name: t for t in tables})
    experiments = ST.build_next_experiments(anomaly_list, hypotheses, inventory, cfg)
    cannot = ST.build_cannot_determine(anomaly_list, hypotheses, inventory, tables,
                                       roles_by_name, cfg)
    inventory["experiments"] = experiments
    plan = ST.build_plan(inventory, trend_records, anomaly_list, hypotheses, cfg)
    risks, confirmations = ST.build_risks_and_confirmations(inventory, anomaly_list, cfg)

    # ---- five blocks ------------------------------------------------------ #
    quant_ok = [q for q in quant_items if q.get("unit")]
    five = {
        "summary": {
            "state": "present" if quant_items else "thin",
            "items": quant_items,
            "unit_stated": "%d/%d summary rows carry a unit from the source header"
                           % (len(quant_ok), len(quant_items)),
            "significant_figures": digits,
            "measured_resolution": {k: v for k, v in sorted(resolution.items()) if v is not None},
            "reasons": [] if quant_items else ["no numeric response column was identified"],
        },
        "trend": {
            "state": "present" if trend_records else "thin",
            "items": trend_records,
            "series_detail": series_detail,
            "series_detail_truncated": len(series_detail) >= 30,
            "reasons": [] if trend_records else
                       ["no response column with an axis or a grouping dimension was found"],
        },
        "anomalies": {
            "state": "present",
            "items": anomaly_list,
            "counts": {"findings": len(anomaly_list),
                       "by_severity": _counts([a["severity"] for a in anomaly_list]),
                       "by_rule": _counts([a["rule_id"] for a in anomaly_list]),
                       "rules_evaluated": [r["rule_id"] for r in det.log.to_list()]},
            "no_anomaly_statement": ("No published rule fired. This is not a statement that the "
                                     "experiment was correct: it means no deviation exceeded the "
                                     "declared thresholds on the supplied data."
                                     if not anomaly_list else None),
            "reasons": [],
        },
        "causes": {
            "state": "present" if hypotheses else "thin",
            "items": hypotheses,
            "by_cluster": C.cluster_rankings(hypotheses, anomaly_list),
            "ranking_rule": "plausibility = (w_support*support - w_contradiction*contradiction "
                            "- w_missing_requirement*missing + w_specificity*specificity) "
                            "normalised to the top candidate",
            "reasons": [] if hypotheses else ["no cause template matched the detected anomalies"],
        },
        "recheck": {
            "state": "present" if recheck_steps else "thin",
            "items": recheck_steps,
            "skipped_templates": skipped_templates,
            "executability_rule": "a step must name file/sheet/rows/column (or a group key), a "
                                  "command or manual lookup, and an accept criterion",
            "reasons": [] if recheck_steps else
                       ["no finding had a citable target, so no executable step could be built"],
        },
        "next_experiments": {
            "state": "present" if experiments else "thin",
            "items": experiments,
            "reasons": [] if experiments else ["no evidence gap required a new experiment"],
        },
    }

    # ---- status ---------------------------------------------------------- #
    subscores = {
        "quantitative_summary": {"items": len(quant_items), "with_unit": len(quant_ok),
                                 "with_pointer": sum(1 for q in quant_items if q.get("pointer"))},
        "trend": {"items": len(trend_records), "with_interval":
                  sum(1 for t in trend_records if t.get("interval")),
                  "series_detail": len(series_detail)},
        "anomalies": {"findings": len(anomaly_list),
                      "with_pointer": sum(1 for a in anomaly_list
                                          if (a.get("object") or {}).get("pointer")),
                      "with_threshold": sum(1 for a in anomaly_list if a.get("threshold")),
                      "rules_evaluated": len(det.log.to_list())},
        "causes": {"items": len(hypotheses),
                   "with_discriminator": sum(1 for h in hypotheses
                                             if (h.get("discriminating_measurement") or {}).get("action")),
                   "with_support": sum(1 for h in hypotheses if h.get("supporting_anomalies"))},
        "recheck": {"items": len(recheck_steps),
                    "with_target": sum(1 for s in recheck_steps if s["target"]["pointers"]),
                    "with_criterion": sum(1 for s in recheck_steps if s.get("accept_criterion"))},
        "next_experiments": {"items": len(experiments),
                             "with_controls": sum(1 for e in experiments if e.get("controls"))},
        "cannot_determine": {"items": len(cannot)},
        "rules": len(det.log.to_list()),
    }

    sources = []
    for i, fr in enumerate(file_reports):
        sources.append({"id": "S%02d" % (i + 1), "file": fr["file"], "bytes": fr["bytes"],
                        "sha256": fr["sha256"], "tables": fr["tables"], "readable": fr["read"]})
    if case_path:
        sources.append({"id": "S%02d" % (len(sources) + 1),
                        "file": os.path.basename(case_path), "kind": "case descriptor",
                        "sha256": IO.sha256_file(case_path)})
    evidence_index = []
    for a in anomaly_list:
        ptr = (a.get("object") or {}).get("pointer")
        if ptr:
            evidence_index.append({"id": "E%02d" % (len(evidence_index) + 1),
                                   "kind": "anomaly:%s" % a["id"], "pointer": ptr,
                                   "why": a["title"]})
    for s in recheck_steps:
        for ptr in s["target"]["pointers"]:
            evidence_index.append({"id": "E%02d" % (len(evidence_index) + 1),
                                   "kind": "recheck:%s" % s["id"], "pointer": ptr,
                                   "why": s["action"][:180]})
    for h in hypotheses:
        for ptr in (h.get("discriminating_measurement") or {}).get("target_pointers") or []:
            evidence_index.append({"id": "E%02d" % (len(evidence_index) + 1),
                                   "kind": "cause:%s" % h["id"], "pointer": ptr,
                                   "why": h["statement"][:180]})

    result_blocks = {
        "case_id": case_id,
        "input_identity": {
            "input_dir_files": len(file_reports) + len(skipped_files),
            "files": [{"file": f["file"], "sha256": f["sha256"], "tables": f["tables"],
                       "readable": f["read"], "reason": f["reason"]} for f in file_reports],
            "tables": table_records,
            "skipped": skipped_files[:20],
            "unit_conflicts_across_sources": unit_conflicts,
        },
        "five": five,
        "experimental_plan": plan,
        "evidence_and_risks": {
            "sources": sources,
            "assumptions": [
                "row order in the delivered table is the acquisition order unless a timestamp "
                "column proves otherwise",
                "each row is one reading; repeated readings of one object are not independent "
                "replicates unless the table says so",
                "a unit is taken from the header or the case text only; magnitudes are never "
                "silently rescaled",
                "the published thresholds are the definition of 'anomalous' for this run",
            ],
            "risks": risks,
            "anomaly_handling": [
                "flagged, never deleted: no value is removed or winsorised to make a trend cleaner",
                "a flagged point is reported with its distance (robust z, absolute delta, percent)",
                "when a rule cannot be evaluated the reason is recorded in the rule evaluation log",
            ],
        },
        "confirmations": confirmations,
        "cannot_determine": cannot,
        "sources": sources,
        "evidence_index": evidence_index,
        "uncertainty": {
            "dispersion_estimated": bool(inventory["evidence"]["replicates_ge_3"]),
            "measured_resolution_per_response": {k: v for k, v in sorted(resolution.items())
                                                 if v is not None},
            "significant_figures_reported": digits,
            "unreadable_inputs": inventory["unreadable_files"],
            "could_not_measure": [c["question"] for c in cannot],
            "level": ("bounded" if not inventory["unreadable_files"] else "partly unbounded"),
        },
        "change_records": [
            {"step": "reader", "decision": "standard-library readers only",
             "reason": "no network and no third-party packages at evaluation time"},
            {"step": "roles", "decision": "roles inferred from the delivered headers",
             "reason": "recorded per table in source_decision_log"},
            {"step": "spec", "decision": "author overrides applied: %s"
                                         % (", ".join(sorted((spec.get("tables") or {}).keys())) or "none"),
             "reason": "spec.json is optional; the pipeline runs without it"},
            {"step": "thresholds", "decision": "config/thresholds.json schema %s"
                                               % cfg["schema_version"],
             "reason": "published constant set; validate checks doc vs config agreement"},
        ],
        "subscores": subscores,
    }

    contract_obj, contract_path = CT.find_contract(case if isinstance(case, dict) else {})
    contract_values, contract_report = CT.apply_contract(result_blocks, contract_obj)
    contract_report["contract_path"] = contract_path
    status = CT.build_status(result_blocks, contract_report)
    result_blocks["status"] = status
    # re-apply until the contract's own `status` field carries the final report
    for _round in range(2):
        contract_values, contract_report = CT.apply_contract(result_blocks, contract_obj)
        contract_report["contract_path"] = contract_path
        status = CT.build_status(result_blocks, contract_report)
        result_blocks["status"] = status
    contract_values, contract_report = CT.apply_contract(result_blocks, contract_obj)
    contract_report["contract_path"] = contract_path

    result = {"case_id": case_id, "status": status}
    for k, v in contract_values.items():
        if k not in ("case_id", "status"):
            result[k] = v
    # always-present deliverable blocks
    result.update({
        "quantitative_summary": five["summary"],
        "trend_analysis": five["trend"],
        "anomalies": five["anomalies"],
        "possible_causes": five["causes"],
        "recheck_steps": five["recheck"],
        "next_experiments": five["next_experiments"],
        "experimental_plan": plan,
        "evidence_and_risks": result_blocks["evidence_and_risks"],
        "confirmations": confirmations,
        "cannot_determine": cannot,
        "input_identity": result_blocks["input_identity"],
        "sources": sources,
        "evidence_index": evidence_index,
        "uncertainty": result_blocks["uncertainty"],
        "subscores": subscores,
        "rule_evaluation_log": det.log.to_list(),
        "contract_mapping": contract_report,
        "source_decision_log": decisions,
        "change_records": result_blocks["change_records"],
        "environment": _environment(case_id, input_dir, len(file_reports)),
    })
    result["_five"] = five
    result = sanitize(result, digits)

    log = {
        "engine": "interpret.py", "version": VERSION,
        "config_schema": cfg["schema_version"],
        "case_id": case_id,
        "steps": [
            {"step": "load_case", "status": "ok" if case else "no case.json", "path": case_path},
            {"step": "load_tables", "status": "ok", "tables": len(tables),
             "files": len(file_reports)},
            {"step": "infer_roles", "status": "ok", "tables": len(roles_by_name)},
            {"step": "trends", "status": "ok", "items": len(trend_records)},
            {"step": "anomalies", "status": "ok", "findings": len(anomaly_list),
             "rules_evaluated": len(det.log.to_list())},
            {"step": "causes", "status": "ok", "candidates": len(hypotheses)},
            {"step": "recheck", "status": "ok", "steps": len(recheck_steps)},
            {"step": "next_experiments", "status": "ok", "items": len(experiments)},
            {"step": "cannot_determine", "status": "ok", "items": len(cannot)},
        ],
        "rule_log": det.log.to_list(),
        "status": status["state"],
    }

    if write:
        os.makedirs(work_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
        inspection = {
            "case_id": case_id,
            "input_files": file_reports,
            "skipped_files": skipped_files[:40],
            "tables": [t.describe() for t in tables],
            "roles": {name: {k: v for k, v in roles.items() if k != "kinds"}
                      for name, roles in roles_by_name.items()},
            "kinds": kinds,
            "evidence_inventory": {k: v for k, v in inventory.items()
                                   if k not in ("experiments",)},
            "config": cfg,
            "thresholds_doc": "references/thresholds.md",
        }
        _write(os.path.join(work_dir, "inspection.json"), inspection)
        spec_out = {k: v for k, v in spec.items() if not k.startswith("_")}
        spec_out.setdefault("spec_version", "1.0")
        spec_out.setdefault("case_id", case_id)
        spec_out.setdefault("notes", "Optional: override table roles, units, bounds, "
                                     "non_negative columns or declared_range. The pipeline runs "
                                     "with none of these.")
        _write(os.path.join(work_dir, "spec.json"), spec_out)
        out_result = {k: v for k, v in result.items() if k != "_five"}
        _write(os.path.join(output_dir, "result.json"), out_result)
        _write(os.path.join(output_dir, "interpretation_log.json"), log)
        with open(os.path.join(output_dir, "REPORT.md"), "w", encoding="utf-8") as fh:
            fh.write(R.render_report(result, cfg))
    return result, log


def _swap_points_keep(items):
    for it in items:
        it.pop("_points", None)
    return items


def _counts(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def _environment(case_id, input_dir, n_files):
    return {
        "runtime": "Python %s (%s)" % (platform.python_version(), platform.system()),
        "entry": "python3 scripts/interpret.py analyze --input <input> --work /app/work "
                 "--output /app/output",
        "engine_version": VERSION,
        "offline": True,
        "third_party_dependencies": [],
        "case_id": case_id,
        "input_files_seen": n_files,
    }


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #

def parse_thresholds_doc(path):
    """Read the published threshold table in references/thresholds.md."""
    out = {}
    if not os.path.isfile(path):
        return out
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    for m in re.finditer(r"^\|\s*`(?P<key>[A-Za-z0-9_\.]+)`\s*\|\s*(?P<val>[^|]+?)\s*\|", text,
                         re.MULTILINE):
        key, val = m.group("key"), m.group("val").strip()
        try:
            out[key] = float(val)
        except ValueError:
            out[key] = val
    return out


def _walk_cfg_values(cfg, prefix=""):
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            yield from _walk_cfg_values(v, prefix + ("." if prefix else "") + str(k))
    else:
        yield prefix, cfg


def validate(input_dir, work_dir, output_dir, check_determinism=False, output_second=None):
    problems, grader_faults = [], []
    cfg = load_cfg()
    result_path = os.path.join(output_dir, "result.json")
    if not os.path.isfile(result_path):
        problems.append({"failing_check": "result_present", "field": "result.json",
                         "offending_value": None, "reason": "result.json was never written",
                         "status": "reject"})
        return {"valid": False, "problems": problems, "grader_faults": grader_faults}
    result = load_json(result_path)

    for field in ("case_id", "status", "quantitative_summary", "trend_analysis", "anomalies",
                  "possible_causes", "recheck_steps", "next_experiments", "experimental_plan",
                  "evidence_and_risks", "confirmations", "cannot_determine", "sources",
                  "evidence_index", "uncertainty"):
        if field not in result:
            problems.append({"failing_check": "declared_section_present", "field": field,
                             "offending_value": None,
                             "reason": "the task declares this section for every case",
                             "status": "reject"})
    for it in result.get("anomalies", {}).get("items", []):
        if not it.get("threshold"):
            problems.append({"failing_check": "anomaly_threshold_stated",
                             "field": "anomalies.items[%s].threshold" % it.get("id"),
                             "offending_value": None, "reason": "finding without a threshold",
                             "status": "reject"})
        if not (it.get("object") or {}).get("pointer"):
            problems.append({"failing_check": "anomaly_pointer_present",
                             "field": "anomalies.items[%s].object.pointer" % it.get("id"),
                             "offending_value": None, "reason": "finding without a data pointer",
                             "status": "reject"})
    for it in result.get("possible_causes", {}).get("items", []):
        dm = it.get("discriminating_measurement") or {}
        if not dm.get("action") or not dm.get("expected_if_refuted"):
            problems.append({"failing_check": "cause_discriminating_measurement",
                             "field": "possible_causes.items[%s]" % it.get("id"),
                             "offending_value": dm.get("action"),
                             "reason": "a cause must name the measurement that would refute it",
                             "status": "reject"})
    for it in result.get("recheck_steps", {}).get("items", []):
        if not it.get("target", {}).get("pointers") or not it.get("accept_criterion"):
            problems.append({"failing_check": "recheck_step_executable",
                             "field": "recheck_steps.items[%s]" % it.get("id"),
                             "offending_value": it.get("action"),
                             "reason": "a step must cite a target and an accept criterion; "
                                       "vague steps ('check data quality') are not executable",
                             "status": "reject"})
    if not result.get("cannot_determine"):
        problems.append({"failing_check": "cannot_determine_present", "field": "cannot_determine",
                         "offending_value": None,
                         "reason": "an empty unknown list is treated as an unverified claim",
                         "status": "reject"})

    # published thresholds must agree with the code's config, else it is our fault
    doc = parse_thresholds_doc(os.path.join(PKG, "references", "thresholds.md"))
    if not doc:
        grader_faults.append({"failing_check": "thresholds_doc_readable",
                              "field": "references/thresholds.md", "offending_value": "missing",
                              "reason": "the published threshold table could not be read, so no "
                                        "doc-vs-config agreement can be shown",
                              "status": "grader_fault"})
    mismatches = []
    cfg_values = dict(_walk_cfg_values(cfg))
    for key, doc_val in sorted(doc.items()):
        if key not in cfg_values:
            mismatches.append({"key": key, "doc": doc_val, "config": None,
                               "why": "documented threshold not present in config"})
            continue
        cfg_val = cfg_values[key]
        if isinstance(doc_val, float) and isinstance(cfg_val, (int, float)):
            if abs(doc_val - float(cfg_val)) > 1e-12:
                mismatches.append({"key": key, "doc": doc_val, "config": cfg_val,
                                   "why": "documented value differs from the enforced value"})
        elif str(doc_val) != str(cfg_val):
            mismatches.append({"key": key, "doc": doc_val, "config": cfg_val,
                               "why": "documented value differs from the enforced value"})
    if mismatches:
        grader_faults.append({"failing_check": "published_threshold_matches_config",
                              "field": "references/thresholds.md vs config/thresholds.json",
                              "offending_value": mismatches[:6],
                              "reason": "the enforced constant and the published constant differ; "
                                        "this is a fault of the Skill package, not of the input",
                              "status": "grader_fault"})

    determinism = {"checked": False}
    if check_determinism:
        second = output_second or os.path.join(work_dir, "rerun")
        analyze(input_dir, os.path.join(work_dir, "rerun_work"), second, spec=load_spec(work_dir),
                cfg=cfg, write=True)
        same = {}
        for name in ("result.json", "interpretation_log.json", "REPORT.md"):
            a = os.path.join(output_dir, name)
            b = os.path.join(second, name)
            if os.path.isfile(a) and os.path.isfile(b):
                same[name] = (IO.sha256_file(a) == IO.sha256_file(b))
        determinism = {"checked": True, "same": same,
                       "all_identical": all(same.values()) and bool(same)}
        if not determinism["all_identical"]:
            problems.append({"failing_check": "determinism", "field": "result.json",
                             "offending_value": same,
                             "reason": "two runs on identical input produced different bytes",
                             "status": "reject"})

    return {"valid": not problems, "problems": problems, "grader_faults": grader_faults,
            "determinism": determinism,
            "status_state": (result.get("status") or {}).get("state"),
            "sha256": IO.sha256_file(result_path)}


def load_spec(work_dir):
    p = os.path.join(work_dir, "spec.json")
    if os.path.isfile(p):
        try:
            spec = load_json(p)
            spec.pop("notes", None)
            return spec
        except Exception:
            return {}
    return {}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def cmd_inspect(args):
    cfg = load_cfg(args.config)
    tables, file_reports, skipped = IO.load_tables(args.input)
    roles = {}
    for t in tables:
        r = S.infer_roles(t)
        roles[t.name] = {"kind": S.classify(t, r),
                         "x": t.columns[r["x"]] if r["x"] is not None else None,
                         "responses": [t.columns[i] for i in r["responses"]],
                         "groups": [t.columns[i] for i in r["groups"]],
                         "confidence": r["confidence"],
                         "reasons": r["reasons"]}
    out = {"files": file_reports, "skipped": skipped,
           "tables": [t.describe() for t in tables], "roles": roles}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_analyze(args, prepare=False):
    spec = load_spec(args.work)
    if args.spec:
        spec.update(load_json(args.spec))
    result, log = analyze(args.input, args.work, args.output, spec=spec,
                          cfg=load_cfg(args.config))
    print(json.dumps({"status": result["status"]["state"],
                      "case_id": result["case_id"],
                      "sections": {k: v["state"] for k, v in result["status"]["sections"].items()},
                      "reasons": result["status"]["reasons"],
                      "subscores": result["subscores"],
                      "output": os.path.abspath(args.output)}, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args):
    out = validate(args.input, args.work, args.output,
                   check_determinism=args.check_determinism,
                   output_second=args.output_second)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["valid"] else 1


def cmd_report(args):
    p = os.path.join(args.output, "result.json")
    r = load_json(p)
    five = {k: r.get(k, {}) for k in ("quantitative_summary", "trend_analysis", "anomalies",
                                      "possible_causes", "recheck_steps", "next_experiments")}
    print(json.dumps({
        "case_id": r.get("case_id"), "status": r.get("status", {}).get("state"),
        "reasons": r.get("status", {}).get("reasons", []),
        "counts": {"summary_items": len(five["quantitative_summary"].get("items", [])),
                   "trend_items": len(five["trend_analysis"].get("items", [])),
                   "anomalies": len(five["anomalies"].get("items", [])),
                   "causes": len(five["possible_causes"].get("items", [])),
                   "recheck_steps": len(five["recheck_steps"].get("items", [])),
                   "next_experiments": len(five["next_experiments"].get("items", [])),
                   "cannot_determine": len(r.get("cannot_determine", []))},
        "subscores": r.get("subscores"),
        "sha256": IO.sha256_file(p),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_precheck(args):
    """Fast (< 1 s) package self-check: files, config, docs and a tiny live run."""
    problems = []
    required = ["SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "VALIDATION.md",
                "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt", "config/thresholds.json",
                "references/thresholds.md", "references/anomaly-rules.md",
                "references/cause-hypotheses.md", "references/recheck-playbook.md",
                "references/data-shapes.md", "references/failure-policy.md",
                "references/output-schema.md", "scripts/interpret.py",
                "examples/minimal-example/case.json"]
    for rel in required:
        if not os.path.isfile(os.path.join(PKG, rel)):
            problems.append("missing %s" % rel)
    try:
        cfg = load_cfg()
    except Exception as exc:
        problems.append("config/thresholds.json unreadable: %s" % exc)
        cfg = None
    if cfg:
        doc = parse_thresholds_doc(os.path.join(PKG, "references", "thresholds.md"))
        cfg_values = dict(_walk_cfg_values(cfg))
        missing_doc = [k for k in cfg_values
                       if k.startswith(("anomaly.", "trend.", "causes.", "digits.", "recheck."))
                       and k not in doc]
        if missing_doc:
            problems.append("threshold(s) not published in references/thresholds.md: %s"
                            % ", ".join(sorted(missing_doc)[:8]))
    example = os.path.join(PKG, "examples", "minimal-example")
    if os.path.isdir(example) and cfg:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            try:
                analyze(example, os.path.join(tmp, "work"), os.path.join(tmp, "out"), cfg=cfg)
            except Exception as exc:
                problems.append("live run on the shipped example failed: %s: %s"
                                % (type(exc).__name__, str(exc)[:160]))
    print(json.dumps({"precheck": "PASS" if not problems else "FAIL",
                      "problems": problems,
                      "checked": len(required)}, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


def cmd_selftest(args):
    runner = os.path.join(PKG, "tests", "run_tests.py")
    return subprocess.call([sys.executable, "-B", runner])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    for name in ("inspect", "prepare", "analyze", "finalize"):
        p = sub.add_parser(name)
        p.add_argument("--input", default="/input")
        p.add_argument("--work", default="/app/work")
        p.add_argument("--output", default="/app/output")
        p.add_argument("--spec", default=None)
        p.add_argument("--config", default=None)
    pv = sub.add_parser("validate")
    pv.add_argument("--input", default="/input")
    pv.add_argument("--work", default="/app/work")
    pv.add_argument("--output", default="/app/output")
    pv.add_argument("--check-determinism", action="store_true")
    pv.add_argument("--output-second", default=None)
    pr = sub.add_parser("report")
    pr.add_argument("--output", default="/app/output")
    sub.add_parser("precheck")
    sub.add_parser("selftest")
    args = ap.parse_args(argv)
    if args.cmd in (None,):
        ap.print_help()
        return 0
    if args.cmd == "inspect":
        return cmd_inspect(args)
    if args.cmd in ("prepare", "analyze", "finalize"):
        return cmd_analyze(args, prepare=(args.cmd == "prepare"))
    if args.cmd == "validate":
        return cmd_validate(args)
    if args.cmd == "report":
        return cmd_report(args)
    if args.cmd == "precheck":
        return cmd_precheck(args)
    if args.cmd == "selftest":
        return cmd_selftest(args)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
