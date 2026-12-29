#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anomalies.py -- the published detection rules, evaluated against real rows.

Every rule has a stable id (R01..R16), a formula, a threshold that is read from
``config/thresholds.json`` and a documented rationale in
``references/anomaly-rules.md``.  Each finding carries

* the rule id and the threshold object it was compared against (value, comparator,
  config path, doc anchor) -- so nobody has to guess what "abnormal" meant;
* the deviation in the units of the data, in robust sigma and in percent;
* an object pointer (file, sheet, spreadsheet rows, column, group keys);
* a verdict (``anomalous`` / ``mild`` / ``informational``) and what evidence
  would overturn it.

Absolute deviation is what a reviewer argues about; robust z is what the rule
thresholds; both are reported for every finding.
"""

from __future__ import annotations

import math
import os
import re

import metrics as M
from expio import parse_number, split_unit, effective_decimals

RULES = {
    "R01": {"name": "column missingness", "doc": "R01"},
    "R02": {"name": "exact duplicate rows", "doc": "R02"},
    "R03": {"name": "zero-variance response", "doc": "R03"},
    "R04": {"name": "unit / scale conflict", "doc": "R04"},
    "R05": {"name": "non-monotone independent axis", "doc": "R05"},
    "R06": {"name": "saturation / clipping at the top of the record", "doc": "R06"},
    "R07": {"name": "value outside declared physical bounds", "doc": "R07"},
    "R08": {"name": "negative value where the quantity cannot be negative", "doc": "R08"},
    "R09": {"name": "cohort outlier (trace vs cohort, robust z)", "doc": "R09"},
    "R10": {"name": "shape deviation from cohort", "doc": "R10"},
    "R11": {"name": "single-point residual outlier inside a sweep", "doc": "R11"},
    "R12": {"name": "level-to-level gap beyond replicate noise", "doc": "R12"},
    "R13": {"name": "insufficient replication", "doc": "R13"},
    "R14": {"name": "cross-source value conflict", "doc": "R14"},
    "R15": {"name": "time/order inconsistency", "doc": "R15"},
    "R16": {"name": "response column absent or unparsed", "doc": "R16"},
}

COMPARATOR = {">": "greater than", ">=": "at least", "<": "less than", "<=": "at most"}

# anomalies are grouped into interpretable clusters so a candidate cause can be
# ranked against the findings it actually speaks to, not against the whole run
CLUSTER_OF_RULE = {
    "R05": "shape", "R06": "shape", "R10": "shape", "R11": "shape",
    "R09": "cohort",
    "R12": "level", "R13": "level",
    "R01": "integrity", "R02": "integrity", "R04": "integrity", "R14": "integrity",
    "R15": "integrity",
    "R07": "bounds", "R08": "bounds",
    "R03": "dispersion", "R16": "missing_response",
}


def _fingerprint(tbl, rows, columns):
    return (tbl.file, tbl.sheet or "", tuple(sorted(rows)), tuple(columns))


class RuleLog(object):
    def __init__(self):
        self.evaluated = []

    def record(self, rule_id, checked, flagged, scope, note=None):
        self.evaluated.append({"rule_id": rule_id, "rule": RULES[rule_id]["name"],
                               "checked": checked, "flagged": flagged,
                               "scope": scope, "note": note})

    def to_list(self):
        return sorted(self.evaluated, key=lambda r: r["rule_id"])


class Detector(object):
    def __init__(self, cfg, digits=4):
        self.cfg = cfg
        self.acfg = cfg["anomaly"]
        self.digits = digits
        self.findings = []
        self.log = RuleLog()

    # -- helpers ---------------------------------------------------------- #
    def _threshold(self, path, value, comparator, doc_anchor):
        return {"value": value, "comparator": comparator,
                "comparator_text": COMPARATOR.get(comparator, comparator),
                "config_path": "config/thresholds.json#" + path,
                "rule_doc": "references/anomaly-rules.md#" + doc_anchor}

    def _severity(self, z=None, ratio=None, base="major"):
        if z is not None and not math.isfinite(z):
            return "critical"
        if z is not None:
            if abs(z) >= self.acfg["severity_critical_z"]:
                return "critical"
            if abs(z) >= self.acfg["severity_major_z"]:
                return "major"
            return "minor"
        if ratio is not None:
            if ratio >= self.acfg["severity_group_gap_ratio_major"] * 2:
                return "critical"
            if ratio >= self.acfg["severity_group_gap_ratio_major"]:
                return "major"
        return base

    def add(self, rule_id, title, severity, threshold, observed, deviation, obj,
            evidence, verdict, what_would_change, extra=None):
        rec = {"rule_id": rule_id, "rule": RULES[rule_id]["name"], "title": title,
               "severity": severity, "threshold": threshold, "observed": observed,
               "deviation": deviation, "object": obj, "evidence": evidence,
               "verdict": verdict, "what_would_change_verdict": what_would_change}
        if extra:
            rec.update(extra)
        self.findings.append(rec)

    # -- R01 -------------------------------------------------------------- #
    def r01_missing(self, tbl, roles):
        flagged = 0
        for i, col in enumerate(tbl.columns):
            raw = tbl.raw(i)
            if not raw:
                continue
            missing_rows = [r for r, v in enumerate(raw) if str(v).strip() == ""]
            rate = len(missing_rows) / float(len(raw))
            if rate <= self.acfg["missing_rate_max"] or not missing_rows:
                continue
            flagged += 1
            shown = missing_rows[:10]
            self.add(
                "R01", "column %r is %.0f%% empty" % (col, 100 * rate),
                "major" if rate > 0.5 else "minor",
                self._threshold("anomaly.missing_rate_max", self.acfg["missing_rate_max"], ">", "R01"),
                {"missing_rows": len(missing_rows), "total_rows": len(raw), "missing_rate": rate},
                {"missing_rate": rate, "first_missing_rows": [tbl.row_number(r) for r in shown]},
                {"type": "column", "column": col,
                 "pointer": tbl.pointer(row_span=(shown[0], shown[-1]), column=col)},
                [tbl.pointer(r, col) for r in shown[:3]],
                "informational",
                "Recover the raw export for the empty rows, or confirm they were "
                "never measured (then the column is not a measurement column).",
                extra={"missing_row_numbers": [tbl.row_number(r) for r in shown]})
        self.log.record("R01", len(tbl.columns), flagged, tbl.name)

    # -- R02 -------------------------------------------------------------- #
    def r02_duplicates(self, tbl):
        seen, dup_rows = {}, []
        for r in range(tbl.n_rows):
            key = tuple(str(v).strip() for v in tbl.rows[r])
            if not any(key):
                continue
            if key in seen:
                dup_rows.append((seen[key], r))
            else:
                seen[key] = r
        if not dup_rows or len(dup_rows) <= self.acfg["duplicate_rows_max"]:
            self.log.record("R02", tbl.n_rows, 0, tbl.name)
            return
        rows = sorted({r for pair in dup_rows for r in pair})
        self.add(
            "R02", "%d exact duplicate row(s) in %s" % (len(dup_rows), tbl.name),
            "major" if len(dup_rows) > 0.05 * max(1, tbl.n_rows) else "minor",
            self._threshold("anomaly.duplicate_rows_max", self.acfg["duplicate_rows_max"], ">", "R02"),
            {"duplicate_rows": len(dup_rows), "total_rows": tbl.n_rows,
             "pairs": [[tbl.row_number(a), tbl.row_number(b)] for a, b in dup_rows[:10]]},
            {"duplicate_fraction": len(dup_rows) / float(max(1, tbl.n_rows))},
            {"type": "rows", "pointer": tbl.pointer(row_span=(rows[0], rows[-1]))},
            [tbl.pointer(a) for a, _b in dup_rows[:3]],
            "anomalous",
            "Check whether the duplicate rows are genuine technical repeats "
            "(concatenated exports) or one record written twice; compare against "
            "the acquisition log for the same timestamps.",
            extra={"duplicate_row_numbers": [tbl.row_number(r) for r in rows[:20]]})
        self.log.record("R02", tbl.n_rows, len(dup_rows), tbl.name)

    # -- R03 -------------------------------------------------------------- #
    def r03_zero_variance(self, tbl, roles):
        flagged = 0
        for i in roles["responses"]:
            vals = [v for v in tbl.numeric(i) if v is not None]
            if len(vals) < 3:
                continue
            var = M.sd(vals)
            if var is None:
                continue
            if var <= self.acfg["zero_variance_tol"]:
                flagged += 1
                self.add(
                    "R03", "response %r has no dispersion (sd = 0)" % tbl.columns[i],
                    "major",
                    self._threshold("anomaly.zero_variance_tol", self.acfg["zero_variance_tol"], "<=", "R03"),
                    {"sd": var, "n": len(vals), "first_value": vals[0]},
                    {"sd": var},
                    {"type": "column", "column": tbl.columns[i],
                     "pointer": tbl.pointer(column=i)},
                    [tbl.pointer(0, i)],
                    "anomalous",
                    "A constant response usually means a stuck reading, a rounded "
                    "export or a repeated value; re-read the raw instrument file "
                    "for this column and confirm the sensor moved.",
                    extra={"note": "a constant column cannot support any dispersion "
                                   "or precision statement"})
        self.log.record("R03", len(roles["responses"]), flagged, tbl.name)

    # -- R05 -------------------------------------------------------------- #
    def r05_axis_reversals(self, tbl, roles, feats):
        if roles["x"] is None:
            self.log.record("R05", 0, 0, tbl.name, "no independent axis identified")
            return
        if roles.get("level_axis"):
            self.log.record("R05", 0, 0, tbl.name,
                            "axis is a level dimension (split/seed/run), not a sweep")
            return
        for f in feats:
            n = f["n_points"]
            rev = f["x_reversals"]
            frac = rev / float(max(1, n - 1))
            if frac <= self.acfg["axis_reversal_frac_max"]:
                continue
            distinct = len({p[0] for p in (f.get("_points") or [])})
            if distinct and distinct < max(4, int(0.5 * n)):
                self.log.record("R05", 1, 0, tbl.name,
                                "axis has %d distinct values for %d points: repeated levels, "
                                "not a reversed sweep" % (distinct, n))
                continue
            rows = f["rows"]
            self.add(
                "R05", "independent axis %r reverses direction %d times in one sweep"
                       % (tbl.columns[roles["x"]], rev),
                "major",
                self._threshold("anomaly.axis_reversal_frac_max",
                                self.acfg["axis_reversal_frac_max"], ">", "R05"),
                {"reversals": rev, "pairs": n - 1, "reversal_fraction": frac,
                 "monotone_fraction": f["monotone_fraction"]},
                {"reversal_fraction": frac},
                {"type": "sweep", "group_keys": f["group_keys"],
                 "pointer": tbl.pointer(row_span=(rows[0], rows[-1]), column=roles["x"])},
                [tbl.pointer(rows[0], roles["x"]), tbl.pointer(rows[-1], roles["x"])],
                "anomalous",
                "Decide whether the sweep was acquired in both directions (a "
                "hysteresis loop, which is legitimate) or the x column was "
                "re-sorted/broken by the export; check the acquisition log order.")
            break
        self.log.record("R05", len(feats), 0 if not self.findings else 1, tbl.name)

    # -- R06 -------------------------------------------------------------- #
    def r06_saturation(self, tbl, roles, feats):
        flagged = 0
        for f in feats:
            sat = f["saturation"]
            if not sat["is_saturated"]:
                continue
            flagged += 1
            rows = f["rows"]
            confirmed = bool(sat.get("clipping_confirmed"))
            self.add(
                "R06", "%r repeats its maximum value %d times (%.1f%% of points)%s"
                        % (f["response"], sat["repeat_count"],
                           100 * sat["fraction_of_points"],
                           " at the declared full scale" if confirmed
                           else "; no declared full scale matches, so clipping vs a physical "
                                "plateau is not decided by the data"),
                ("major" if confirmed else "minor"),
                self._threshold("anomaly.saturation_repeat_min",
                                self.cfg["anomaly"]["saturation_repeat_min"], ">=", "R06"),
                {"repeat_count": sat["repeat_count"],
                 "fraction_of_points": sat["fraction_of_points"],
                 "tolerance_rel": sat["thresholds"]["tolerance_rel"],
                 "maximum": f["max"], "declared_max": sat.get("declared_max"),
                 "clipping_confirmed": confirmed},
                {"repeat_count": sat["repeat_count"],
                 "fraction_of_points": sat["fraction_of_points"]},
                {"type": "sweep", "group_keys": f["group_keys"],
                 "pointer": tbl.pointer(row_span=(rows[0], rows[-1]))},
                [tbl.pointer(rows[0]), tbl.pointer(rows[-1])],
                "anomalous",
                "A repeated ceiling is either instrument clipping or a genuine "
                "physical arrest. Read the declared range of the instrument "
                "(or the load cell rating) for this channel: if the ceiling equals "
                "the declared full scale, the points above the knee are censored, "
                "not measured.")
        self.log.record("R06", len(feats), flagged, tbl.name)

    # -- R07/R08 ---------------------------------------------------------- #
    def r07_bounds(self, tbl, roles, bounds):
        """bounds: {column_or_base: (low, high)} supplied by the case/spec."""
        flagged = 0
        for i in roles["responses"]:
            base, _u = split_unit(tbl.columns[i])
            b = None
            for key in (tbl.columns[i].strip(), base.strip()):
                if key in bounds:
                    b = bounds[key]
                    break
            if not b:
                continue
            lo, hi = b
            vals = tbl.numeric(i)
            bad = [(r, v) for r, v in enumerate(vals)
                   if v is not None and ((lo is not None and v < lo) or (hi is not None and v > hi))]
            if not bad:
                continue
            flagged += 1
            self.add(
                "R07", "%d value(s) of %r fall outside the declared bounds [%s, %s]"
                       % (len(bad), tbl.columns[i], lo, hi),
                "critical",
                self._threshold("anomaly.out_of_range", [lo, hi], "outside", "R07"),
                {"violations": len(bad), "declared_bounds": [lo, hi],
                 "worst": max(bad, key=lambda p: abs(p[1]))[1] if bad else None},
                {"violations": len(bad)},
                {"type": "column", "column": tbl.columns[i],
                 "pointer": tbl.pointer(row_span=(bad[0][0], bad[-1][0]), column=i)},
                [tbl.pointer(r, i) for r, _v in bad[:3]],
                "anomalous",
                "Confirm the declared bound belongs to this channel and unit; a "
                "bound taken from a different instrument is a documentation fault, "
                "not a measurement fault.")
        self.log.record("R07", len(roles["responses"]), flagged, tbl.name)

    def r08_negative(self, tbl, roles, non_negative):
        flagged = 0
        for i in roles["responses"]:
            base, _u = split_unit(tbl.columns[i])
            if base.strip() not in non_negative and tbl.columns[i].strip() not in non_negative:
                continue
            vals = tbl.numeric(i)
            bad = [(r, v) for r, v in enumerate(vals) if v is not None and v < 0]
            if not bad:
                continue
            flagged += 1
            self.add(
                "R08", "%d negative value(s) in %r, which cannot be negative"
                       % (len(bad), tbl.columns[i]),
                "minor",
                self._threshold("anomaly.non_negative", 0.0, "<", "R08"),
                {"violations": len(bad), "most_negative": min(v for _r, v in bad)},
                {"most_negative": min(v for _r, v in bad)},
                {"type": "column", "column": tbl.columns[i],
                 "pointer": tbl.pointer(row_span=(bad[0][0], bad[-1][0]), column=i)},
                [tbl.pointer(r, i) for r, _v in bad[:3]],
                "mild",
                "Small negatives are usually baseline offset or tare drift; check "
                "the zero/tare record at the start of the run before treating it "
                "as a data fault.")
        self.log.record("R08", len(non_negative), flagged, tbl.name)

    # -- R09/R10 ---------------------------------------------------------- #
    def r09_cohort(self, tbl, role, feats, feature_names, exclude=None, scope="table"):
        """Flag sweeps whose extracted features sit far from the cohort.

        One finding per sweep, not one per feature: the strongest |z| names the
        sweep, the other deviating features are listed as corroboration so the
        anomaly cannot be double-counted.
        """
        exclude = exclude or set()
        if len(feats) < 4:
            self.log.record("R09", len(feats), 0, (tbl.name if tbl else scope),
                            "fewer than 4 sweeps: cohort test not informative")
            return []
        flagged_ids = []
        per_sweep = {}
        cohort_stats = {}
        for fname in feature_names:
            vals = [(f, f.get(fname)) for f in feats]
            ref = [v for _f, v in vals if isinstance(v, (int, float)) and math.isfinite(v)]
            if len(ref) < 4:
                continue
            sigma = M.robust_sigma(ref)
            med = M.median(ref)
            if sigma in (None, 0):
                continue
            cohort_stats[fname] = {"n": len(ref), "median": med, "robust_sigma": sigma,
                                   "iqr": M.iqr(ref)}
            for f, v in vals:
                if not isinstance(v, (int, float)) or not math.isfinite(v):
                    continue
                z = (v - med) / sigma
                if abs(z) <= self.acfg["cohort_z_threshold"]:
                    continue
                key = (tuple(sorted(f["group_keys"].items())), f["response"])
                rec = per_sweep.setdefault(key, {"f": f, "hits": []})
                rec["hits"].append({"feature": fname, "value": v, "z": z,
                                    "cohort_median": med, "cohort_robust_sigma": sigma})
        for key in sorted(per_sweep, key=lambda k: str(k)):
            rec = per_sweep[key]
            fexc = key
            if fexc in exclude:
                continue
            rec["hits"].sort(key=lambda h: (-abs(h["z"]), h["feature"]))
            top = rec["hits"][0]
            f = rec["f"]
            ftbl = f.get("table") or tbl
            rows = f["rows"]
            unit = f.get("unit")
            if ftbl is None:
                continue
            flagged_ids.append(id(f))
            label = (" / ".join("%s=%s" % kv for kv in sorted(f["group_keys"].items()))
                     if f["group_keys"] else "sweep in %s" % os.path.basename(ftbl.file))
            self.add(
                "R09", "%s: %r is %.1f sigma from the cohort median on %r"
                       % (label, f["response"], top["z"], top["feature"]),
                self._severity(z=top["z"]),
                self._threshold("anomaly.cohort_z_threshold",
                                self.acfg["cohort_z_threshold"], ">", "R09"),
                {"feature": top["feature"], "value": top["value"],
                 "cohort_median": top["cohort_median"],
                 "cohort_robust_sigma": top["cohort_robust_sigma"], "unit": unit,
                 "cohort_n": cohort_stats.get(top["feature"], {}).get("n")},
                {"robust_z": top["z"], "absolute_delta": top["value"] - top["cohort_median"],
                 "percent_of_median": (100.0 * (top["value"] - top["cohort_median"])
                                       / top["cohort_median"])
                                       if top["cohort_median"] else None,
                 "unit": unit},
                {"type": "sweep", "table": ftbl.name, "group_keys": f["group_keys"],
                 "response": f["response"], "feature": top["feature"],
                 "pointer": ftbl.pointer(row_span=(rows[0], rows[-1]))},
                [ftbl.pointer(rows[0]), ftbl.pointer(rows[-1])],
                "anomalous",
                "Re-extract %s from the raw file for this sweep; if it reproduces, "
                "re-measure this object on a second channel to separate a real specimen "
                "difference from a fixture/channel effect." % top["feature"],
                extra={"ceiling_limited": bool((f.get("saturation") or {}).get("is_saturated")),
                       "cohort_scope": scope,
                       "cohort": cohort_stats.get(top["feature"], {}),
                       "also_deviating_features": [
                           {"feature": h["feature"], "robust_z": h["z"]}
                           for h in rec["hits"][1:6]]})
        self.log.record("R09", len(feats) * len(feature_names), len(flagged_ids),
                        (tbl.name if tbl else scope),
                        "features: %s%s" % (", ".join(feature_names),
                                            "" if scope == "table" else " (%s)" % scope))
        return flagged_ids

    def r10_shape(self, tbl, feats, exclude=None):
        exclude = exclude or set()
        if len(feats) < 4:
            self.log.record("R10", len(feats), 0, tbl.name, "too few sweeps")
            return
        counts = {}
        for f in feats:
            counts[f["shape"]] = counts.get(f["shape"], 0) + 1
        majority, n_major = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        if n_major < max(3, int(0.6 * len(feats))):
            self.log.record("R10", len(feats), 0, tbl.name, "no majority shape")
            return
        flagged = 0
        for f in feats:
            if f["shape"] == majority:
                continue
            if tuple(sorted(f["group_keys"].items())) in exclude:
                self.log.record("R10", 1, 0, tbl.name,
                                "shape deviation already reported by R06 for the same sweep")
                continue
            rows = f["rows"]
            flagged += 1
            self.add(
                "R10", "%s: shape %r differs from the cohort majority %r (%d/%d)"
                         % (f["group_keys"] or "sweep", f["shape"], majority, n_major, len(feats)),
                "minor",
                self._threshold("anomaly.shape_majority_fraction", 0.6, ">=", "R10"),
                {"shape": f["shape"], "majority_shape": majority,
                 "majority_count": n_major, "cohort_size": len(feats),
                 "r2": f["r2"], "monotone_fraction": f["monotone_fraction"]},
                {"monotone_fraction": f["monotone_fraction"], "r2": f["r2"]},
                {"type": "sweep", "group_keys": f["group_keys"],
                 "pointer": tbl.pointer(row_span=(rows[0], rows[-1]))},
                [tbl.pointer(rows[0]), tbl.pointer(rows[-1])],
                "mild",
                "Overlay this sweep on a cohort member after aligning the x "
                "origin: a shifted or extra segment points to acquisition, a "
                "genuinely different shape points to the specimen.")
        self.log.record("R10", len(feats), flagged, tbl.name)

    # -- R11 -------------------------------------------------------------- #
    def r11_point_outliers(self, tbl, role, feats, max_per_sweep=5):
        flagged = 0
        for f in feats:
            rows = f["rows"]
            pts = f.get("_points")
            if not pts or len(pts) < 5:
                continue
            ys = [p[1] for p in pts]
            # residuals against a 3-point local median: trend-insensitive, so a
            # monotone ramp does not create false positives
            res = []
            for i in range(len(ys)):
                lo = max(0, i - 1)
                hi = min(len(ys), i + 2)
                local = M.median(ys[lo:hi])
                res.append(ys[i] - local if local is not None else None)
            sigma = M.robust_sigma(res)
            if not sigma:
                continue
            hits = []
            for i, r in enumerate(res):
                if r is None:
                    continue
                z = r / sigma
                if abs(z) > self.cfg["anomaly"]["robust_z_threshold"]:
                    hits.append((i, ys[i], z))
            hits.sort(key=lambda h: -abs(h[2]))
            resp_col = tbl.col_index(f["response"])
            if resp_col is None:
                self.log.record('R11',0,0,tbl.name,'unknown response column; do not borrow a different channel')
                continue
            for i, y, z in hits[:max_per_sweep]:
                flagged += 1
                self.add(
                    "R11", "single-point excursion in %r at x=%s (%s)"
                           % (f["response"], M.fmt_num(pts[i][0], 4), "%.1f sigma" % z),
                    "minor" if abs(z) < self.acfg["severity_major_z"] else "major",
                    self._threshold("anomaly.robust_z_threshold",
                                    self.acfg["robust_z_threshold"], ">", "R11"),
                    {"x": pts[i][0], "y": y, "local_median": y - (res[i] or 0.0),
                     "residual_sigma": sigma, "unit": f.get("unit")},
                    {"robust_z": z, "absolute_delta": res[i], "unit": f.get("unit")},
                    {"type": "point", "group_keys": f["group_keys"],
                     "pointer": tbl.pointer(rows[i], role["x"])},
                    [tbl.pointer(rows[i], resp_col)],
                    "mild",
                    "Re-read the raw row and adjacent frames. If the spike is absent from the raw file, "
                    "first check export and processing before assuming "
                    "a material event.")
        self.log.record("R11", sum(len(f.get("_points") or []) for f in feats), flagged, tbl.name)

    # -- R12/R13 ---------------------------------------------------------- #
    def r12_level_gap(self, tbl, trends):
        flagged = 0
        for t in trends:
            if t.get("level_dimension_kind") == "identity":
                self.log.record("R12", 1, 0, tbl.name,
                                "level dimension %r names different objects, so a gap between "
                                "levels is expected variation, not an anomaly"
                                % t.get("level_dimension"))
                continue
            ratio = t["spread_over_within_sd"]
            if ratio is None:
                self.log.record("R12", 1, 0, t["response"],
                                "no within-level dispersion (n=1 per level)")
                continue
            if ratio <= self.acfg["group_gap_sigma"]:
                continue
            flagged += 1
            base_name = t["base_name"]
            worst = t["worst"]
            self.add(
                "R12", "%r differs by %.1fx the replicate noise across %r (worst %r)"
                       % (t["response"], ratio, t["level_dimension"], worst["level"]),
                self._severity(ratio=ratio),
                self._threshold("anomaly.group_gap_sigma", self.acfg["group_gap_sigma"], ">", "R12"),
                {"best": t["best"], "worst": worst, "spread": t["spread"],
                 "mean_within_level_sd": t["mean_within_level_sd"],
                 "n_levels": t["n_levels"], "rows_per_level": t["min_replicates"],
                 "replicates_per_cell": t.get("min_cell_n", t["min_replicates"])},
                {"spread_over_within_sd": ratio, "relative_spread":
                    (t["spread"] / abs(t["best"]["mean"])) if t["best"]["mean"] else None,
                 "unit": t["unit"]},
                {"type": "level", "level_dimension": t["level_dimension"],
                 "level": worst["level"],
                 "pointer": tbl.pointer(row_span=(t["rows"][0], t["rows"][-1]),
                                        column=t["response"])},
                [tbl.pointer(r, t["response"]) for r in t["points"][0]["rows"][:2]],
                "anomalous",
                "Re-run the failing level with the same settings and a second "
                "seed/operator: a gap that persists is a property of that level, "
                "a gap that vanishes was a run-level accident.")
        self.log.record("R12", len(trends), flagged, tbl.name)

    def r13_replication(self, tbl, trends):
        flagged = 0
        for t in trends:
            basis = t.get("min_cell_n", t["min_replicates"])
            if basis >= self.acfg["min_replicates"]:
                continue
            flagged += 1
            self.add(
                "R13", "%r has %d replicate(s) per measured cell (%s) -- minimum %d"
                       % (t["response"], basis, t.get("cell_composition", t["level_dimension"]),
                          self.acfg["min_replicates"]),
                "minor",
                self._threshold("anomaly.min_replicates", self.acfg["min_replicates"], "<", "R13"),
                {"response": t["response"], "replicates_per_cell": basis,
                 "levels": t["levels"], "cells": t.get("n_cells"),
                 "cell_composition": t.get("cell_composition")},
                {"replicates_per_cell": basis},
                {"type": "table", "table": tbl.name,
                 "pointer": tbl.pointer(row_span=(t["rows"][0], t["rows"][-1]))},
                [tbl.pointer(t["rows"][0])],
                "informational",
                "With n<3 per cell no dispersion can be estimated, so a level or cell "
                "difference cannot be separated from run noise; add replicates before ranking "
                "levels. A second estimator/setting on the same split is not a replicate.")
        self.log.record("R13", len(trends), flagged, tbl.name)

    # -- R04 -------------------------------------------------------------- #
    def r04_scale_jump(self, tbl, roles):
        """Adjacent rows *within the same object*: a jump across a sweep boundary is
        a new trace starting, not a unit switch."""
        flagged = 0
        gidx = roles["groups"]
        for i in roles["responses"]:
            vals = [(r, v) for r, v in enumerate(tbl.numeric(i)) if v is not None]
            for (r0, v0), (r1, v1) in zip(vals[:-1], vals[1:]):
                if v0 == 0 or v1 == 0:
                    continue
                if gidx:
                    k0 = tuple(str(tbl.raw(g)[r0]).strip() for g in gidx)
                    k1 = tuple(str(tbl.raw(g)[r1]).strip() for g in gidx)
                    if k0 != k1:
                        continue
                ratio = max(abs(v0), abs(v1)) / min(abs(v0), abs(v1))
                if ratio >= self.acfg["unit_scale_jump"]:
                    flagged += 1
                    self.add(
                        "R04", "%r changes by a factor %.0f between adjacent rows"
                               % (tbl.columns[i], ratio),
                        "critical",
                        self._threshold("anomaly.unit_scale_jump",
                                        self.acfg["unit_scale_jump"], ">=", "R04"),
                        {"row_before": tbl.row_number(r0), "value_before": v0,
                         "row_after": tbl.row_number(r1), "value_after": v1, "ratio": ratio},
                        {"ratio": ratio},
                        {"type": "column", "column": tbl.columns[i],
                         "pointer": tbl.pointer(row_span=(r0, r1), column=i)},
                        [tbl.pointer(r0, i), tbl.pointer(r1, i)],
                        "anomalous",
                        "Check the unit of the two rows in the raw export: a clean "
                        "factor of 1000 is a unit switch (mg vs ug, mm vs m), not a "
                        "measurement event.")
                    break
        self.log.record("R04", len(roles["responses"]), flagged, tbl.name)

    # -- R15 -------------------------------------------------------------- #
    def r15_order(self, tbl, roles):
        if roles["x"] is None:
            self.log.record("R15", 0, 0, tbl.name, "no axis")
            return
        name = tbl.columns[roles["x"]].lower()
        if not re.search(r"(^|[\s_\-])(time|timestamp|date|datetime|clock|elapsed|duration|"
                         r"seconds?|minutes?|hours?|t)([\s_\-]|$)", name):
            self.log.record("R15", 0, 0, tbl.name, "axis is not a time axis")
            return
        # Compare successive known times within the same acquisition key,
        # in the original file order (which may interleave channels).
        groups = roles.get('groups') or []
        labels = [tbl.labels(i) for i in groups]
        last, back, compared, skipped = {}, [], 0, 0
        for r, v in enumerate(tbl.numeric(roles['x'])):
            key = tuple(col[r] for col in labels)
            if any(not x for x in key) or v is None or not math.isfinite(v):
                skipped += 1
                continue
            if key in last:
                prev_row, prev_value = last[key]
                compared += 1
                if v < prev_value:
                    back.append((prev_row, r, key, prev_value, v))
            last[key] = r, v
        if back:
            a, b, key, start, end = back[0]
            self.add(
                'R15', '%d within-series timestamp reversal(s) in %s' % (len(back), tbl.name),
                'major', self._threshold('anomaly.time_order', 0, '>', 'R15'),
                {'backward_steps':len(back), 'first_offence':[tbl.row_number(a),tbl.row_number(b)],
                 'previous_time':start, 'current_time':end, 'compared_pairs':compared},
                {'backward_steps':len(back), 'first_delta':end-start},
                {'type':'rows', 'group_keys':{tbl.columns[g]:v for g,v in zip(groups,key)},
                 'pointer':tbl.pointer(row_span=(a,b),column=roles['x'])},
                [tbl.pointer(row,roles['x']) for pair in back[:3] for row in pair[:2]],
                'anomalous',
                'Compare both timestamps with the original acquisition log for this channel. '
                'A clock reset, an export reorder or an unlabelled restart are alternatives, not established causes.')
        self.log.record('R15', compared, len(back), tbl.name,
                        'within-series timestamp pairs; %d missing time or group rows skipped' % skipped)

    # -- R14 -------------------------------------------------------------- #
    def r14_cross_source(self, pairs):
        flagged = 0
        for pair in pairs:
            flagged += 1
            self.add(
                "R14", "%s and %s disagree on %r for %r"
                       % (pair["table_a"], pair["table_b"], pair["metric"], pair["entity"]),
                "major" if abs(pair["rel_diff"]) > 0.1 else "minor",
                self._threshold("anomaly.cross_source_rel_tol",
                                self.acfg["cross_source_rel_tol"], ">", "R14"),
                {"value_a": pair["value_a"], "value_b": pair["value_b"],
                 "unit_a": pair.get("unit_a"), "unit_b": pair.get("unit_b"),
                 "factor": pair.get("factor"),
                 "factor_is_round_decimal_power": pair.get("round_factor")},
                {"relative_difference": pair["rel_diff"],
                 "absolute_difference": pair["value_a"] - pair["value_b"],
                 "factor": pair.get("factor")},
                {"type": "entity", "entity": pair["entity"], "metric": pair["metric"],
                 "pointer": pair["pointer_a"], "pointer_a": pair["pointer_a"],
                 "pointer_b": pair["pointer_b"]},
                [pair["pointer_a"], pair["pointer_b"]],
                "anomalous",
                "Decide which sheet is upstream: if the summary sheet was typed "
                "from the primary sheet, the primary wins and the summary is the "
                "anomaly; compare both against the instrument export.")
        return flagged

    # -- finalise --------------------------------------------------------- #
    def to_list(self):
        order = {"critical": 0, "major": 1, "minor": 2, "info": 3, "informational": 3, "mild": 2}
        # severity first: a reviewer reads top-down, and a critical finding must not
        # sit below a minor one because of its rule number
        findings = sorted(self.findings, key=lambda f: (
            order.get(f["severity"], 9), f["rule_id"],
            (f["object"].get("pointer") or {}).get("file") or "",
            ((f["object"].get("pointer") or {}).get("rows") or [0])[0],
            str(f["object"].get("group_keys") or ""),
            f["title"]))
        out = []
        for i, f in enumerate(findings):
            rec = {"id": "A%02d" % (i + 1)}
            rec.update(f)
            ptr = (f.get("object") or {}).get("pointer") or {}
            rec["cluster"] = "%s:%s" % (ptr.get("file") or f.get("object", {}).get("table") or "run",
                                         CLUSTER_OF_RULE.get(f["rule_id"], "other"))
            out.append(rec)
        return out


# --------------------------------------------------------------------------- #
# cross-source comparison helper
# --------------------------------------------------------------------------- #

def cross_source_pairs(tables, roles_by_name, cfg, max_pairs=40):
    """Find the same (entity, metric) reported twice with a different value."""
    import shapes
    prepared = []
    for t in tables:
        roles = roles_by_name.get(t.name)
        if not roles:
            continue
        ent = shapes.entity_column(t, roles)
        if ent is None:
            continue
        prepared.append((t, roles, ent))
    pairs = []
    tol = cfg["anomaly"]["cross_source_rel_tol"]
    for a in range(len(prepared)):
        for b in range(a + 1, len(prepared)):
            ta, ra, ea = prepared[a]
            tb, rb, eb = prepared[b]
            ents_a = set(ta.distinct(ea))
            ents_b = set(tb.distinct(eb))
            shared_ents = ents_a & ents_b
            if len(shared_ents) < 2:
                continue
            sig_a = shapes.value_signature(ta, ra)
            sig_b = shapes.value_signature(tb, rb)
            for key in sorted(set(sig_a) & set(sig_b)):
                col_a = [i for i, u, k in sig_a[key] if k == "numeric"]
                col_b = [i for i, u, k in sig_b[key] if k == "numeric"]
                if not col_a or not col_b:
                    continue
                ia, ib = col_a[0], col_b[0]
                unit_a = sig_a[key][0][1]
                unit_b = sig_b[key][0][1]
                map_a = {}
                for r in range(ta.n_rows):
                    v = parse_number(ta.raw(ia)[r])[0]
                    if v is not None:
                        map_a.setdefault(str(ta.raw(ea)[r]).strip(), (v, r))
                count = 0
                for r in range(tb.n_rows):
                    ent = str(tb.raw(eb)[r]).strip()
                    if ent not in map_a:
                        continue
                    vb = parse_number(tb.raw(ib)[r])[0]
                    if vb is None:
                        continue
                    va, ra_row = map_a[ent]
                    if va == 0 and vb == 0:
                        continue
                    denom = max(abs(va), abs(vb), 1e-12)
                    rel = (va - vb) / denom
                    if abs(rel) <= tol:
                        continue
                    a_abs, b_abs = abs(va), abs(vb)
                    factor = (max(a_abs, b_abs) / min(a_abs, b_abs)) \
                        if min(a_abs, b_abs) > 0 else None
                    round_factor = None
                    if factor:
                        for k in range(1, 7):
                            if abs(factor - 10 ** k) <= 0.02 * 10 ** k:
                                round_factor = 10 ** k
                                break
                    pairs.append({
                        "table_a": ta.name, "table_b": tb.name,
                        "factor": factor, "round_factor": round_factor,
                        "metric": key, "entity": ent,
                        "value_a": va, "value_b": vb,
                        "unit_a": unit_a, "unit_b": unit_b,
                        "rel_diff": rel,
                        "pointer_a": ta.pointer(ra_row, ia),
                        "pointer_b": tb.pointer(r, ib),
                    })
                    count += 1
                    if len(pairs) >= max_pairs:
                        return pairs
                if count:
                    continue
    return pairs


def attach_cell_rule(det):
    """R09 applied to measured cells (level x grouping keys), not to sweeps.

    Kept as a module-level function so the publication order of rules stays
    R01..R16 in the docs and the class stays readable.
    """
    def r09_cells(tbl, cells, response, comparable=True):
        vals = [c for c in cells if c["response"] == response and c["mean"] is not None]
        if len(vals) < 4:
            det.log.record("R09", len(vals), 0, tbl.name,
                           "fewer than 4 measured cells: cohort test not informative")
            return 0
        if not comparable:
            det.log.record("R09", len(vals), 0, tbl.name,
                           "cells are distinct objects (no condition key varies): between-object "
                           "dispersion is reported descriptively, not as an anomaly")
            return 0
        ref = [c["mean"] for c in vals]
        med = M.median(ref)
        sigma = M.robust_sigma(ref)
        flagged = 0
        if sigma in (None, 0):
            det.log.record("R09", len(vals), 0, tbl.name,
                           "no dispersion across cells (rho=0): nothing to compare")
            return 0
        for c in vals:
            z = (c["mean"] - med) / sigma
            if abs(z) <= det.acfg["cohort_z_threshold"]:
                continue
            flagged += 1
            rows = c["rows"]
            det.add(
                "R09", "%r cell %s sits %s from the cohort cell median (%s)"
                       % (response, c["cell_label"] or "unnamed", "far", "%.1f sigma" % z),
                det._severity(z=z),
                det._threshold("anomaly.cohort_z_threshold",
                               det.acfg["cohort_z_threshold"], ">", "R09"),
                {"feature": "cell_mean", "value": c["mean"], "cohort_median": med,
                 "cohort_robust_sigma": sigma, "n_cells": len(vals),
                 "cell_n": c["n"], "unit": c["unit"]},
                {"robust_z": z, "absolute_delta": c["mean"] - med,
                 "percent_of_median": (100.0 * (c["mean"] - med) / med) if med else None,
                 "unit": c["unit"]},
                {"type": "cell", "table": tbl.name, "group_keys": c["group_keys"],
                 "pointer": tbl.pointer(row_span=(rows[0], rows[-1]),
                                        column=response)},
                [tbl.pointer(r, response) for r in rows[:3]],
                "anomalous",
                "Re-measure this cell with the same settings and a second seed/operator: "
                "a cell that stays outside the cohort band is a property of that condition, "
                "a cell that returns to the band was a run-level accident.",
                extra={"cohort": {"n_cells": len(vals), "median": med,
                                  "robust_sigma": sigma, "iqr": M.iqr(ref)},
                       "cell": {"label": c["cell_label"], "n": c["n"],
                                "sd": c["sd"], "values": c["values"][:8]}})
        det.log.record("R09", len(vals), flagged, tbl.name,
                       "cells of %r (%d columns)" % (response, len(cells)))
        return flagged

    det.r09_cells = r09_cells
    return det
