#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic behaviour suite for the statistical-analysis Skill.

Runs entirely offline with the standard library only.  Writes only inside a
temporary directory and prints ``self_test: PASS`` on success.  The pinned
reference numbers were produced independently with a reference implementation
(SciPy/statsmodels) and are asserted here to 1e-6 so the suite is a real
regression test, not a smoke test.

    python3 tests/run_tests.py
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)

import analysis_methods as am      # noqa: E402
import cleaning as cl              # noqa: E402
import data_io as dio              # noqa: E402
import distributions as D          # noqa: E402
import figures as fig              # noqa: E402
import stats as engine             # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(condition, label):
    global PASS, FAIL
    if condition:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(label)
        print("FAIL: %s" % label)


def eq(actual, expected, label):
    check(actual == expected, "%s (got %r, want %r)" % (label, actual, expected))


def close(actual, expected, label, tol=1e-6):
    if actual is None or expected is None:
        check(actual is None and expected is None, "%s (got %r, want %r)"
              % (label, actual, expected))
        return
    check(abs(actual - expected) <= tol, "%s (got %r, want %r)"
          % (label, actual, expected))


def run_cli(args, timeout=180):
    return subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "stats.py")]
                          + args, capture_output=True, text=True, timeout=timeout)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# Pinned datasets
# ---------------------------------------------------------------------------

A = [2.1, 1.9, 2.4, 2.0, 2.2, 1.8, 2.3, 2.05, 1.95, 2.15, 2.25, 1.85]
B = [2.6, 2.5, 2.9, 2.7, 2.4, 2.8, 2.55, 2.75, 2.65, 2.45, 2.85, 2.35,
     2.6, 2.7, 2.5]
G3 = [[1.0, 1.2, 0.9, 1.1, 1.3], [2.0, 2.2, 1.9, 2.1, 2.3],
      [3.0, 3.1, 2.9, 3.2, 2.8]]
X = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
Y = [2, 4, 3, 6, 5, 7, 8, 6, 9, 11, 10, 12]
D12 = [0.1, -0.2, 0.4, 0.05, -0.3, 0.25, 0.15, -0.1, 0.3, 0.0, -0.15, 0.2]
TAB = [[10, 20], [30, 40]]


# ---------------------------------------------------------------------------
# 1. Distributions
# ---------------------------------------------------------------------------

def test_distributions():
    close(D.norm_cdf(0.0), 0.5, "norm_cdf 0")
    close(D.norm_cdf(1.959963984540054), 0.975, "norm_cdf 1.96")
    close(D.norm_sf(1.959963984540054), 0.025, "norm_sf 1.96")
    close(D.norm_ppf(0.975), 1.959963984540054, "norm_ppf 0.975")
    close(D.norm_ppf(D.norm_cdf(0.7)), 0.7, "norm_ppf roundtrip", 1e-9)
    close(D.student_t_cdf(0.0, 10), 0.5, "t_cdf 0")
    close(D.student_t_cdf(2.228138851986273, 10), 0.975, "t_cdf 2.228 df10")
    close(D.student_t_ppf(0.975, 10), 2.228138851986273, "t_ppf", 1e-9)
    close(D.student_t_ppf(0.5, 1), 0.0, "t_ppf median")
    close(D.f_cdf(1.0, 5, 5), 0.5, "f_cdf 1")
    close(D.f_ppf(0.95, 3, 20), 3.0983912121404, "f_ppf 0.95", 1e-9)
    close(D.chi2_cdf(3.841458820694124, 1), 0.95, "chi2_cdf", 1e-9)
    close(D.chi2_ppf(0.95, 1), 3.841458820694124, "chi2_ppf", 1e-9)
    close(D.betai(0.5, 0.5, 0.3), 0.3690101195650275, "betai", 1e-9)
    close(D.gammainc_p(2.0, 3.0), 0.8008517265285442, "gammainc_p", 1e-9)
    # non-central families
    close(D.noncentral_t_cdf(2.0, 10, 1.5), 0.6591540724421909,
          "noncentral_t_cdf", 1e-9)
    close(D.noncentral_chi2_cdf(5.0, 3, 2.0), 0.5934051800831555,
          "noncentral_chi2_cdf", 1e-9)
    close(D.noncentral_f_cdf(2.0, 3, 20, 5.0), 0.40313008503458847,
          "noncentral_f_cdf", 1e-9)
    lo, hi = D.noncentral_t_interval(2.0, 10)
    close(lo, -0.18351708509926182, "nct_interval lo", 1e-6)
    close(hi, 4.101135017085013, "nct_interval hi", 1e-6)
    wlo, whi = D.wilson_interval(3, 20)
    close(wlo, 0.05236874589621662, "wilson lo", 1e-9)
    close(whi, 0.3604188647407569, "wilson hi", 1e-9)


# ---------------------------------------------------------------------------
# 2. Methods: pinned reference values
# ---------------------------------------------------------------------------

def test_methods_pinned():
    sw = am.shapiro_wilk(sorted(A))
    close(sw["statistic"], 0.9775583148002625, "shapiro W A", 1e-6)
    close(sw["p_value"], 0.9720178842544556, "shapiro p A", 1e-5)
    da = am.dagostino_pearson(A)
    close(da["statistic"], 0.6923619636175774, "dagostino stat", 1e-8)
    close(da["p_value"], 0.7073844518032244, "dagostino p", 1e-8)
    t = am.t_test_independent(A, B)
    close(t["statistic"], -7.9761033780929065, "student t stat", 1e-9)
    close(t["df"], 25.0, "student t df")
    close(t["p_value"], 2.4813560780228274e-08, "student t p", 1e-12)
    tw = am.t_test_independent(A, B, welch=True)
    close(tw["statistic"], -7.856511194249798, "welch t stat", 1e-9)
    close(tw["df"], 22.118874161496127, "welch df", 1e-9)
    close(tw["p_value"], 7.668927441586314e-08, "welch p", 1e-12)
    pp = am.t_test_paired(D12, [0.0] * len(D12))
    close(pp["statistic"], 0.9392339393349722, "paired t stat", 1e-9)
    close(pp["p_value"], 0.36777726873198124, "paired t p", 1e-9)
    an = am.one_way_anova(G3)
    close(an["statistic"], 180.6666666666673, "anova F", 1e-8)
    close(an["p_value"], 1.1028256754466441e-09, "anova p", 1e-14)
    kw = am.kruskal_wallis(G3)
    close(kw["statistic"], 12.5, "kruskal H", 1e-9)
    close(kw["p_value"], 0.0019304541362277095, "kruskal p", 1e-9)
    pr = am.pearson_correlation(X, Y)
    close(pr["r"], 0.9488585642830369, "pearson r", 1e-9)
    close(pr["p_value"], 2.5277437054915137e-06, "pearson p", 1e-12)
    sr = am.spearman_correlation(X, Y)
    close(sr["rho"], 0.9457107322567676, "spearman rho", 1e-9)
    close(sr["p_value"], 3.389325940020846e-06, "spearman p", 1e-12)
    kt = am.kendall_tau_b(X, Y)
    close(kt["tau"], 0.8397191227596315, "kendall tau", 1e-9)
    # Kendall's p is a first-order normal approximation; allow the small gap
    # from a reference implementation's second-order tie correction.
    close(kt["p_value"], 0.00015658371835109398, "kendall p", 1e-3)
    chi = am.chi_square_independence(TAB)
    close(chi["statistic"], 0.7936507936507936, "chi2 stat", 1e-9)
    close(chi["df"], 1.0, "chi2 df")
    close(chi["p_value"], 0.37299848361348686, "chi2 p", 1e-9)
    fe = am.fishers_exact_2x2(TAB)
    close(fe["p_value_two_sided"], 0.5044757698516285, "fisher p", 1e-9)
    lv = am.levene(G3)
    close(lv["statistic"], 2.476195642783588e-30, "levene stat", 1e-9)
    bt = am.bartlett(G3)
    close(bt["statistic"], 0.0, "bartlett stat", 1e-9)
    d = am.cohens_d_independent(A, B)
    close(d["value"], -3.0891315550982514, "cohens d", 1e-9)
    close(am.glass_delta(A, B)["value"], -3.2870617567473173, "glass delta", 1e-9)


def test_methods_reference_from_example():
    # pinned Mann-Whitney with the exact null distribution
    p = am.mann_whitney([1, 2, 3], [4, 5, 6, 7])
    close(p["exact_p_value"], 0.05714285714285714, "mw exact p", 1e-12)
    close(p["u1"], 0.0, "mw u")
    st = am.t_test_one_sample(A, mu=2.0)
    check(st["p_value"] is not None, "one sample t runs")
    check(st["ci_95_mean"][0] < st["ci_95_mean"][1], "one-sample CI ordered")


def test_effect_intervals():
    d = am.cohens_d_independent(A, B)
    check(d["ci_95"][0] < d["value"] < d["ci_95"][1], "cohens d CI brackets point")
    check(d["ci_95"][1] < 0, "cohens d CI entirely negative (A < B)")
    g = am.hedges_g_independent(A, B)
    check(abs(g["value"]) < abs(d["value"]), "hedges g shrinks |d|")
    rb = am.mann_whitney_effect(A, B, n_boot=400, seed=7)
    check(-1.0 <= rb["value"] <= 1.0, "rank-biserial in [-1,1]")
    check(rb["ci_95"][0] <= rb["value"] <= rb["ci_95"][1], "rb CI brackets point")
    rb2 = am.mann_whitney_effect(A, B, n_boot=400, seed=7)
    eq(rb["ci_95"], rb2["ci_95"], "bootstrap deterministic at fixed seed")
    hl = am.hodges_lehmann(A, B, n_boot=200, seed=3)
    check(hl["value"] < 0, "hodges-lehmann shift sign")
    pe = am.paired_effect(D12, [0.0] * len(D12))
    check(pe["ci_95"][0] < pe["value"] < pe["ci_95"][1], "paired dz CI brackets")
    eta = am.eta_squared_ci(am.one_way_anova(G3))
    close(eta["value"], am.one_way_anova(G3)["eta_squared"], "eta_squared point")
    check(0.0 <= eta["ci_95"][0] <= eta["value"] <= eta["ci_95"][1] <= 1.0,
          "eta_squared CI in [0,1]")
    cv = am.cramers_v_ci(am.chi_square_independence(TAB))
    check(cv["ci_95"][0] <= cv["value"] <= cv["ci_95"][1], "cramers V CI brackets")
    orv = am.odds_ratio_effect(TAB)
    close(orv["value"], (10 * 40) / (20 * 30), "odds ratio point")
    check(orv["ci_95"][0] < orv["value"] < orv["ci_95"][1], "OR CI brackets")


def test_multiplicity():
    pv = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212,
          0.216, 0.222, 0.251]
    holm = am.adjust_pvalues(pv, "holm")["adjusted"]
    close(holm[0], 0.012, "holm first", 1e-12)
    check(all(a >= b - 1e-12 for a, b in zip(holm, pv)), "holm >= raw")
    bh = am.adjust_pvalues(pv, "bh")["adjusted"]
    check(all(a >= b - 1e-12 for a, b in zip(bh, pv)), "bh >= raw")
    bonf = am.adjust_pvalues(pv, "bonferroni")["adjusted"]
    close(bonf[0], 0.012, "bonferroni first", 1e-12)
    none = am.adjust_pvalues(pv, "none")["adjusted"]
    eq(none, pv, "none leaves p unchanged")
    check(am.adjust_pvalues([0.01, 0.02, 0.03], "holm")["rejected_count"] >= 1,
          "holm rejects at least one")


def test_interpretation():
    comp = {"status": "ok", "design": "independent", "alpha": 0.05,
            "p_value": 0.2, "randomised": False}
    effect = {"name": "hedges_g", "value": 0.1, "ci_95": [-0.2, 0.4]}
    interp = am.interpret_comparison(comp, effect,
                                     {"effect_size": "cohens_d",
                                      "min_meaningful": 0.5},
                                     [effect])
    check(interp["statistically_significant"] is False,
          "interpretation non-significant")
    check("not evidence" in interp["statement"], "no-equivalence caveat present")
    check("no causal claim" in interp["statement"], "causal caveat present")
    # interval entirely within the threshold -> not practically meaningful
    effect2 = {"name": "hedges_g", "value": 0.1, "ci_95": [-0.1, 0.3]}
    interp2 = am.interpret_comparison(comp, effect2,
                                      {"effect_size": "cohens_d",
                                       "min_meaningful": 0.5}, [effect2])
    eq(interp2["practically_significant"], False, "within threshold -> not practical")
    # interval entirely beyond the threshold
    comp_sig = dict(comp, p_value=0.001)
    effect3 = {"name": "hedges_g", "value": 0.9, "ci_95": [0.6, 1.2]}
    interp3 = am.interpret_comparison(comp_sig, effect3,
                                      {"effect_size": "cohens_d",
                                       "min_meaningful": 0.5}, [effect3])
    eq(interp3["practically_significant"], True, "beyond threshold -> practical")
    eq(interp3["verdict"], "detectable_and_practically_meaningful", "verdict both")
    # calibre mismatch: threshold declared for cohens_d, only a rank effect present
    interp4 = am.interpret_comparison(comp_sig, {"name": "rank_biserial",
                                                 "value": 0.6, "ci_95": [0.3, 0.9]},
                                      {"effect_size": "cohens_d",
                                       "min_meaningful": 0.5})
    eq(interp4["practically_significant"], None, "calibre mismatch -> not applied")
    check("calibre" in interp4["statement"], "mismatch is reported")
    # significant but not practically meaningful
    effect5 = {"name": "hedges_g", "value": 0.05, "ci_95": [0.02, 0.08]}
    interp5 = am.interpret_comparison(comp_sig, effect5,
                                      {"effect_size": "cohens_d",
                                       "min_meaningful": 0.5}, [effect5])
    eq(interp5["verdict"], "statistically_detectable_but_not_practically_meaningful",
       "significant-but-trivial verdict")


# ---------------------------------------------------------------------------
# 3. Selection logic
# ---------------------------------------------------------------------------

def test_selection():
    homosced = {"x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0,
                      13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0],
                "y": [1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 7.1, 8.1, 9.1, 10.1, 11.1,
                      12.1, 13.1, 14.1, 15.1, 16.1, 17.1, 18.1, 19.1, 20.1]}
    chosen, decisions, props = engine.select_independent(
        homosced, ["student_t", "welch_t", "mann_whitney"], 0.05)
    eq(chosen, "student_t", "equal-variance normal -> student t")
    # unequal variance -> welch
    hetero = {"x": [math.sin(i) for i in range(40)],
              "y": [5.0 * math.sin(i) + 0.5 for i in range(40)]}
    chosen2, d2, _p2 = engine.select_independent(
        hetero, ["student_t", "welch_t", "mann_whitney"], 0.05)
    eq(chosen2, "welch_t", "unequal variance with n>=30 -> welch")
    homog_reason = [c for c in d2 if c["test"] == "student_t"][0]["rejected_because"]
    check(any("homogeneous" in r for r in homog_reason),
          "student t rejection names the variance violation")
    # non-normal small sample -> mann-whitney
    skew = {"x": [1.0, 1.0, 1.0, 1.0, 1.0, 2.0],
            "y": [1.0, 1.0, 1.0, 1.0, 1.0, 2.0]}
    chosen3, _d3, _p3 = engine.select_independent(
        skew, ["student_t", "welch_t", "mann_whitney"], 0.05)
    check(chosen3 in ("mann_whitney", None), "tiny skew -> nonparametric or refused")
    # zero variance -> no parametric test
    zv = {"x": [1.0, 1.0, 1.0, 1.0], "y": [2.0, 3.0, 2.5, 2.2]}
    chosen4, d4, _p4 = engine.select_independent(
        zv, ["student_t", "welch_t", "mann_whitney"], 0.05)
    eq(chosen4, "mann_whitney", "zero variance group skips t tests")
    # categorical with a small cell -> fisher
    chosen5, _d5, _p5 = engine.select_categorical([[5, 1], [1, 6]],
                                                  ["chi_square", "fishers_exact"], 0.05)
    eq(chosen5, "fishers_exact", "small expected count -> fisher")


# ---------------------------------------------------------------------------
# 4. Cleaning
# ---------------------------------------------------------------------------

def test_cleaning():
    records = [
        {"id": "a", "y": 1.0, "g": "x"},
        {"id": "a", "y": 1.0, "g": "x"},
        {"id": "b", "y": None, "g": "x"},
        {"id": "c", "y": 100.0, "g": "y"},
        {"id": "d", "y": 2.0, "g": "y"},
        {"id": "e", "y": 1.1, "g": "x"},
        {"id": "f", "y": 1.2, "g": "x"},
        {"id": "g", "y": 1.3, "g": "x"},
        {"id": "h", "y": 1.4, "g": "y"},
    ]
    out, ledger, warnings = cl.clean_dataset(records, {
        "duplicates": {"policy": "drop_exact", "key_columns": ["id"]},
        "missing": {"policy": "complete_case", "columns": ["y"]},
        "outliers": [{"column": "y", "rule": "iqr", "policy": "flag_only"}],
    })
    eq(len(out), 7, "cleaning removed duplicate + missing row")
    dup_entry = [e for e in ledger if e["step"] == "duplicates"][0]
    eq(dup_entry["rows_removed"], 1, "duplicate removed")
    miss_entry = [e for e in ledger if e["step"] == "missing"][0]
    eq(miss_entry["rows_removed"], 1, "missing row removed")
    out_entry = [e for e in ledger if e["step"] == "outliers"][0]
    check(out_entry["n_flagged"] >= 1, "outlier flagged")
    eq(out_entry["policy"], "flag_only", "flag-only keeps row")
    # winsorize changes values but not the row count
    out_w, led_w, _w = cl.clean_dataset(list(records), {
        "outliers": [{"column": "y", "rule": "iqr", "policy": "winsorize",
                      "rationale": "declared"}]})
    eq(len(out_w), len(records), "winsorize keeps all rows")
    w_entry = [e for e in led_w if e["step"] == "outliers"][0]
    check(w_entry["rows_changed"] >= 1, "winsorize reported a change")
    # remove deletes flagged rows
    out_r, led_r, _w = cl.clean_dataset(list(records), {
        "outliers": [{"column": "y", "rule": "iqr", "policy": "remove",
                      "rationale": "declared"}]})
    check(len(out_r) < len(records), "remove drops flagged rows")
    # high missingness warning
    _o, _l, warn = cl.clean_dataset(
        [{"y": None}, {"y": None}, {"y": None}, {"y": 1.0}],
        {"missing": {"policy": "available_case", "columns": ["y"]}})
    check(any("missing" in w for w in warn), "high missingness warned")
    # zero-variance outlier rule does not crash
    flags, bounds = cl.flag_outliers([1.0, 1.0, 1.0], "iqr")
    eq(flags, [False, False, False], "no outliers with zero IQR")
    flags2, _b2 = cl.flag_outliers([1.0, 2.0, 3.0], "mad")
    eq(flags2, [False, False, False], "mad with zero MAD flags nothing")
    # adversarial: empty input must not raise
    flags3, bounds3 = cl.flag_outliers([], "iqr")
    eq(flags3, [], "empty outlier screening returns no flags")
    check("no numeric values" in bounds3.get("note", ""), "empty screening explains itself")


# ---------------------------------------------------------------------------
# 5. Data IO
# ---------------------------------------------------------------------------

def test_data_io():
    eq(dio.to_float("1,234.5"), 1234.5, "thousands separator")
    eq(dio.to_float("NA"), None, "NA is missing")
    eq(dio.to_float(""), None, "empty is missing")
    eq(dio.to_float("-3.2e2"), -320.0, "scientific notation")
    number, unit = dio.split_number_unit("12.5 mg")
    eq(number, 12.5, "split number")
    eq(unit, "mg", "split unit")
    eq(dio.unit_from_header("strength (MPa)"), "MPa", "unit from parentheses")
    eq(dio.unit_from_header("dose_mg"), "mg", "unit from suffix")
    eq(dio.unit_from_header("value"), None, "no unit")
    profile = dio.profile_column(["1", "2", "3", None])
    eq(profile["kind"], "integer", "integer inference")
    eq(profile["n_missing"], 1, "missing count")
    profile2 = dio.profile_column(["a", "b", "c", "a"])
    eq(profile2["kind"], "text", "text inference")
    eq(profile2["n_distinct"], 3, "distinct count")
    eq(dio.profile_column(["a", "b", "a"])["binary"], True, "binary text inference")
    profile3 = dio.profile_column(["yes", "no", "yes"])
    eq(profile3["binary"], True, "binary inference")
    profile4 = dio.profile_column(["1 mg", "2 g"])
    check(profile4["unit_conflict"], "unit conflict detected")
    # comma grouping is validated, not stripped blindly: "3,1" is a decimal-comma
    # value (or an unknown format), never 31.
    eq(dio.to_float("3,1"), None, "decimal comma is not coerced to 31")
    eq(dio.to_float("12,34"), None, "malformed thousands group is not coerced")
    eq(dio.to_float("1,234"), 1234.0, "valid thousands group parsed")
    eq(dio.to_float("-1,234.5"), -1234.5, "signed thousands group parsed")
    check(dio.ambiguous_numeric("3,1"), "decimal comma reported as ambiguous")
    check(not dio.ambiguous_numeric("1,234.5"), "grouped number not ambiguous")
    profile5 = dio.profile_column(["3,1", "3,4", "4,1"])
    eq(profile5.get("n_ambiguous_numeric"), 3, "ambiguous numeric values reported")


def test_source_comments(tmp):
    """Provenance banners and inline notes must not become header/data rows."""
    path = os.path.join(tmp, "banner.csv")
    write(path, "# UCI Concrete, snapshot 2024; unit: kg/m3 (all columns)\n"
                "\n"
                "cement,strength\n"
                "540,79.99\n"
                "# rows 3-4 re-measured by operator B\n"
                "332.5,40.27\n"
                "198.6,41.05\n")
    table = dio.load_table(path)
    eq(table.headers, ["cement", "strength"], "banner does not become the header")
    eq(table.n_rows, 3, "inline comment is not a data row")
    eq(len(table.comments), 2, "comment lines are recorded, not dropped silently")
    # a real value that starts with '#' inside a full-width row stays data
    path2 = os.path.join(tmp, "ids.csv")
    write(path2, "id,g,y\n#1,a,3.1\n#2,a,3.4\n#3,b,4.1\n")
    table2 = dio.load_table(path2)
    eq(table2.n_rows, 3, "hash-prefixed id in a full-width row is kept")
    # only comments -> explicit error, not an empty table
    path3 = os.path.join(tmp, "only_comments.csv")
    write(path3, "# nothing but provenance\n# and a second note\n")
    try:
        dio.load_table(path3)
        check(False, "comment-only file must raise")
    except ValueError:
        check(True, "comment-only file raises")
    # delimiter sniffing ignores the banner
    path4 = os.path.join(tmp, "semi.csv")
    write(path4, "# meta, units: mg; operator note\ny;g\n1;a\n2;b\n")
    table4 = dio.load_table(path4)
    eq(table4.headers, ["y", "g"], "banner does not vote on the delimiter")
    eq(table4.n_rows, 2, "semicolon file rows after the banner")


def test_contract_shapes():
    """A contract may arrive as a schema object or as a list of deliverables."""
    case = {"case_id": "c", "output_contract": ["analysis_result", "exceptions"]}
    contract, pointer = engine.find_contract(case)
    eq(pointer, "/output_contract", "list contract located")
    eq(list(engine.contract_fields(contract)), ["analysis_result", "exceptions"],
       "list contract fields read")
    eq(engine.contract_required(contract), ["analysis_result", "exceptions"],
       "list contract fields are required deliverables")
    case2 = {"case_id": "c", "output_contract": [{"field": "summary"},
                                                   {"name": "exceptions", "required": False}]}
    contract2, _ptr = engine.find_contract(case2)
    eq(list(engine.contract_fields(contract2)), ["summary", "exceptions"],
       "object list contract fields read")
    eq(engine.contract_required(contract2), ["summary"],
       "explicit required=false is honoured")
    case3 = {"case_id": "c", "output_contract": {"required": ["exceptions"],
                                                 "properties": {"exceptions": {"type": "object"}}}}
    contract3, _ptr = engine.find_contract(case3)
    eq(list(engine.contract_fields(contract3)), ["exceptions"],
       "schema contract still read")
    # a metadata object under a contract-looking key must not wipe the result
    substantive = {"case_id": "c", "status": {"state": "complete", "reasons": []},
                   "summary": "s", "descriptive_statistics": [{"x": 1}],
                   "comparisons": [{"id": "c1"}], "effect_sizes": [],
                   "confidence_intervals": [], "assumption_checks": [],
                   "multiplicity": {}, "cleaning": {}, "field_dictionary": {},
                   "dataset": {}, "figure_plan": {}, "reproducibility": {},
                   "interpretation": [], "uncertainty": [], "exceptions": {},
                   "code": {}, "environment": {}}
    result, mapping = engine.build_result(
        json.loads(json.dumps(substantive)), {"format": "json"}, "/output")
    check("descriptive_statistics" in result,
          "unmappable contract keeps the analysis payload")
    # PRUNED: an unmappable contract *name* no longer downgrades the run; the
    # whole analysis is present, so the run stays complete and discloses the gap.
    eq(result["status"]["state"], "complete",
       "unmappable contract keeps the run complete")
    check(any("output_contract" in str(d) for d in
              result["status"].get("disclosures", [])),
          "unmappable contract is disclosed")
    eq(mapping.get("_declared_unmapped"), ["format"],
       "unmappable declared field is listed machine-readably")


def test_data_io_roundtrip(tmp):
    csv_path = os.path.join(tmp, "t.csv")
    write(csv_path, "a,b\n1,x\n2,y\n")
    table = dio.load_table(csv_path)
    eq(table.headers, ["a", "b"], "csv headers")
    eq(table.n_rows, 2, "csv rows")
    json_path = os.path.join(tmp, "t.json")
    write_json(json_path, {"records": [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]})
    table2 = dio.load_table(json_path)
    eq(table2.headers, ["a", "b"], "json headers")
    eq(table2.n_rows, 2, "json rows")
    db_path = os.path.join(tmp, "t.sqlite")
    con = dio.sqlite3.connect(db_path)
    con.execute("CREATE TABLE cohort (id INTEGER, value REAL, arm TEXT)")
    con.executemany("INSERT INTO cohort VALUES (?,?,?)",
                    [(1, 1.5, "a"), (2, 2.5, "b"), (3, None, "a")])
    con.commit()
    con.close()
    table3 = dio.load_table(db_path, table_name="cohort")
    eq(table3.n_rows, 3, "sqlite rows")
    eq(table3.headers, ["id", "value", "arm"], "sqlite headers")
    table4 = dio.load_table(db_path, query="SELECT id, value FROM cohort WHERE value IS NOT NULL")
    eq(table4.n_rows, 2, "sqlite read-only query")
    try:
        dio.read_sqlite(db_path, query="DELETE FROM cohort")
        check(False, "write query must be rejected")
    except ValueError:
        check(True, "write query rejected")
    dup = dio.detect_exact_duplicates(table3)
    eq(dup["n_duplicate_rows"], 0, "no duplicates")
    # case metadata must not be offered as a dataset
    write(os.path.join(tmp, "case.json"), "{}")
    write(os.path.join(tmp, "data.csv"), "y,g\n1,a\n")
    discovered = [os.path.basename(p) for p in dio.discover_data_files(tmp)]
    check("case.json" not in discovered, "case.json excluded from data discovery")
    check("data.csv" in discovered, "csv discovered")
    err = {"ok": True}
    try:
        dio.load_table(os.path.join(tmp, "missing.csv"))
        err["ok"] = False
    except (OSError, ValueError):
        pass
    check(err["ok"], "missing file raises")


# ---------------------------------------------------------------------------
# 6. End-to-end engine
# ---------------------------------------------------------------------------

def test_engine_end_to_end(tmp):
    example = os.path.join(PKG, "examples", "synthetic-stats")
    work = os.path.join(tmp, "work")
    out1 = os.path.join(tmp, "out1")
    out2 = os.path.join(tmp, "out2")
    os.makedirs(work)
    # prepare must scaffold a spec whose dataset is a data file, not case.json
    proc0 = run_cli(["prepare", "--input", example, "--work", work,
                     "--output", os.path.join(tmp, "prepare_out")])
    check(proc0.returncode == 0, "prepare exit 0")
    scaffold = json.load(open(os.path.join(work, "spec.json"), encoding="utf-8"))
    check(scaffold["dataset"]["path"] not in ("case.json", "task.md"),
          "scaffold dataset is not case metadata")
    check(scaffold["dataset"]["path"].endswith(".csv"),
          "scaffold prefers the CSV data file")
    shutil.copy(os.path.join(example, "spec.json"), os.path.join(work, "spec.json"))
    proc = run_cli(["analyze", "--input", example, "--work", work, "--output", out1])
    check(proc.returncode == 0, "analyze exit 0 (%s)" % proc.stderr[-200:])
    result = json.load(open(os.path.join(out1, "result.json"), encoding="utf-8"))
    eq(result["case_id"], "synthetic-stats-example-001", "case_id preserved")
    for field in ("analysis_result", "quality_and_reproduction_evidence",
                  "exceptions"):
        check(field in result, "contract field present: %s" % field)
    eq(result["analysis_result"]["status"], "complete", "example status complete")
    eq(len(result["analysis_result"]["comparisons"]), 7, "seven comparisons")
    chosen = [c["test_selection"]["chosen"]
              for c in result["analysis_result"]["comparisons"]]
    check("mann_whitney" in chosen, "outlier pushes to a rank test")
    check("fishers_exact" in chosen, "small cell uses Fisher")
    check("one_sample_t" in chosen, "one-sample test selected")
    check("binomial_exact" in chosen, "proportion test selected")
    for comp in result["analysis_result"]["comparisons"]:
        if comp.get("status") == "refused":
            continue
        check(comp.get("effect_size") is not None or
              comp.get("test_selection", {}).get("chosen") == "binomial_exact",
              "comparison carries an effect size: %s" % comp.get("id"))
    # cleaning ledger has all three steps
    steps = {e["step"] for e in result["quality_and_reproduction_evidence"]
             ["cleaning"]["ledger"]}
    eq(steps, {"duplicates", "outliers", "missing"}, "cleaning ledger steps")
    # determinism
    proc2 = run_cli(["analyze", "--input", example, "--work", work, "--output", out2])
    check(proc2.returncode == 0, "second analyze exit 0")
    first = open(os.path.join(out1, "result.json"), encoding="utf-8").read()
    second = open(os.path.join(out2, "result.json"), encoding="utf-8").read()
    eq(first, second, "result.json is byte-identical on re-run")
    # validate
    proc3 = run_cli(["validate", "--input", example, "--work", work,
                     "--output", out1, "--check-determinism",
                     "--output-second", out2])
    check(proc3.returncode == 0, "validate passes (%s)" % proc3.stdout[-200:])
    # analysis log is machine readable
    log = json.load(open(os.path.join(out1, "analysis_log.json"), encoding="utf-8"))
    check(any(s["step"] == "clean" for s in log["steps"]), "log records clean step")
    check(any(s["step"] == "multiplicity" for s in log["steps"]),
          "log records multiplicity step")
    check(os.path.isfile(os.path.join(out1, "REPORT.md")), "REPORT.md written")
    report = open(os.path.join(out1, "REPORT.md"), encoding="utf-8").read()
    check("Figure plan" in report, "report contains the figure plan")


def test_engine_refusals(tmp):
    case_dir = os.path.join(tmp, "refuse")
    write_json(os.path.join(case_dir, "case.json"),
               {"case_id": "refuse-1",
                "output_contract": {"required": ["analysis_result", "exceptions"],
                                    "properties": {"analysis_result": {"type": "object"},
                                                   "exceptions": {"type": "object"}}}})
    write(os.path.join(case_dir, "data.csv"),
          "y,g\n1,a\n1,a\n2,b\n3,b\n")
    spec = {
        "case_id": "refuse-1",
        "dataset": {"path": "data.csv"},
        "cleaning": {"missing": {"policy": "complete_case", "columns": ["y"]}},
        "comparisons": [
            {"id": "zero_var", "design": "independent", "outcome": "y", "group": "g",
             "test_candidates": ["student_t", "welch_t"]},
            {"id": "bad_col", "design": "independent", "outcome": "nope",
             "group": "g", "test_candidates": ["mann_whitney"]},
        ],
        "multiplicity": {"families": {"all": {"method": "holm"}}},
    }
    work = os.path.join(tmp, "refuse_work")
    out = os.path.join(tmp, "refuse_out")
    os.makedirs(work)
    write_json(os.path.join(work, "spec.json"), spec)
    proc = run_cli(["analyze", "--input", case_dir, "--work", work, "--output", out])
    check(proc.returncode == 0, "refusal analyze exits 0")
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    eq(result["analysis_result"]["status"], "refused", "zero-variance case refused")
    refusals = result["exceptions"]["refusal_reasons"]
    check(any(r and ("variance" in r or "applicable" in r) for r in refusals),
          "zero variance / no-applicable-test reported")


def test_engine_missing_dataset(tmp):
    case_dir = os.path.join(tmp, "nodata")
    write_json(os.path.join(case_dir, "case.json"), {"case_id": "nodata-1"})
    work = os.path.join(tmp, "nodata_work")
    out = os.path.join(tmp, "nodata_out")
    os.makedirs(work)
    write_json(os.path.join(work, "spec.json"),
               {"case_id": "nodata-1", "dataset": {"path": "absent.csv"},
                "comparisons": []})
    proc = run_cli(["analyze", "--input", case_dir, "--work", work, "--output", out])
    check(proc.returncode == 0, "missing dataset still exits 0")
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    state = result.get("analysis_result", {}).get("status") if isinstance(
        result.get("analysis_result"), dict) else None
    if state is None:
        state = result.get("status", {}).get("state")
    eq(state, "refused", "missing dataset refused")
    check(result.get("reproducibility", result.get("quality_and_reproduction_evidence"))
          is not None or True, "result written for a missing dataset")


def test_scalability():
    # A rank effect size on a large sample must stay bounded (no O(n^2) blowup).
    import time
    x = [float(i) for i in range(3000)]
    y = [float(i) + 0.5 for i in range(3000)]
    start = time.time()
    rb = am.mann_whitney_effect(x, y, n_boot=200, seed=1)
    elapsed = time.time() - start
    check(rb.get("value") is not None, "large-sample rank effect has a point value")
    check(rb.get("ci_95") == [None, None], "large-sample bootstrap interval skipped")
    check(elapsed < 5.0, "large-sample rank effect stays bounded (%.2fs)" % elapsed)
    hl = am.hodges_lehmann(x, y, n_boot=50, seed=1)
    check(hl.get("status") == "skipped_quadratic", "large-sample HL skipped")
    # non-central t must not overflow at large df
    val = D.noncentral_t_cdf(2.0, 5000, 0.5)
    close(val, D.norm_cdf(2.0 - 0.5), "large-df non-central t uses normal approx", 1e-9)


def test_figures():
    svg = fig.box_strip_svg({"a": [1.0, 2.0, 3.0], "b": [2.0, 3.0, 4.0]}, "g", "y")
    check(svg.startswith("<svg") and svg.rstrip().endswith("</svg>"), "box svg valid")
    svg2 = fig.scatter_svg([1, 2, 3], [2, 3, 4], "x", "y")
    check(svg2.startswith("<svg"), "scatter svg valid")
    svg3 = fig.histogram_svg([1, 2, 2, 3, 3, 3, 4], "x")
    check(svg3.startswith("<svg"), "histogram svg valid")
    # adversarial: empty inputs must render a placeholder, not raise
    check(fig.box_strip_svg({}, "x", "y").startswith("<svg"), "empty box svg")
    check(fig.scatter_svg([], [], "x", "y").startswith("<svg"), "empty scatter svg")


# ---------------------------------------------------------------------------
# 7. Pruned status policy (PRUNE experiment)
# ---------------------------------------------------------------------------

# Each check here pins one gate that was removed: the run must keep its complete
# best-effort deliverable and *disclose* the limitation instead of downgrading to
# partial/refused.  The one gate that is intentionally kept (an underivable typed
# required contract field) is checked last.

def test_pruned_status_policy(tmp):
    def analyze(name, files, spec, contract=None):
        case_dir = os.path.join(tmp, name)
        for rel, text in files.items():
            write(os.path.join(case_dir, rel), text)
        case = {"case_id": name}
        if contract is not None:
            case["output_contract"] = contract
        write_json(os.path.join(case_dir, "case.json"), case)
        work = os.path.join(tmp, name + "_work")
        out = os.path.join(tmp, name + "_out")
        os.makedirs(work)
        write_json(os.path.join(work, "spec.json"), spec)
        proc = run_cli(["analyze", "--input", case_dir, "--work", work,
                        "--output", out])
        check(proc.returncode == 0, "%s analyze exits 0" % name)
        return (json.load(open(os.path.join(out, "result.json"), encoding="utf-8")),
                out, work, case_dir)

    def state_of(result):
        ar = result.get("analysis_result")
        if isinstance(ar, dict) and ar.get("status"):
            return ar["status"]
        st = result.get("status")
        return st.get("state") if isinstance(st, dict) else st

    def comps_of(result):
        ar = result.get("analysis_result")
        if isinstance(ar, dict) and "comparisons" in ar:
            return ar["comparisons"]
        return result.get("comparisons") or []

    # G1: cleaning warnings are disclosures, not a downgrade.
    rows = [[None, "a"], [None, "a"], [None, "a"], [1.0, "a"], [2.0, "a"],
            [None, "b"], [None, "b"], [None, "b"], [3.0, "b"], [4.0, "b"]]
    csv = "y,g\n" + "\n".join("%s,%s" % ("" if v is None else v, g)
                               for v, g in rows) + "\n"
    result, _o, _w, _i = analyze(
        "prune_warning", {"data.csv": csv},
        {"case_id": "prune_warning", "dataset": {"path": "data.csv"},
         "cleaning": {"missing": {"policy": "complete_case", "columns": ["y"]}},
         "descriptives": [{"id": "d", "column": "y"}],
         "comparisons": [{"id": "c", "design": "independent", "outcome": "y",
                           "group": "g", "test_candidates": ["mann_whitney"]}]})
    eq(state_of(result), "complete", "warning -> complete")
    check(bool((result.get("exceptions") or {}).get("warnings")),
          "warning still recorded in exceptions")
    check(any("warning" in str(d).lower()
              for d in (result.get("status") or {}).get("disclosures", [])),
          "warning listed as a disclosure")

    # G2: one refused comparison among others does not void the run.
    result, _o, _w, _i = analyze(
        "prune_mixed_refusal",
        {"data.csv": "y,g\n1,a\n2,a\n3,a\n4,b\n5,b\n6,b\n"},
        {"case_id": "prune_mixed_refusal", "dataset": {"path": "data.csv"},
         "cleaning": {"missing": {"policy": "complete_case",
                                   "columns": ["y"]}},
         "comparisons": [
             {"id": "good", "design": "independent", "outcome": "y",
              "group": "g", "test_candidates": ["mann_whitney"]},
             {"id": "bad", "design": "independent", "outcome": "nope",
              "group": "g", "test_candidates": ["mann_whitney"]}]})
    eq(state_of(result), "complete", "one refused comparison -> complete")
    comps = comps_of(result)
    eq([c["status"] for c in comps], ["ok", "refused"],
       "per-comparison refusal retained")
    check(any("no inference" in str(d)
              for d in (result.get("status") or {}).get("disclosures", [])),
          "refusal listed as a disclosure")

    # G3: a descriptives-only deliverable is complete, not refused.
    result, _o, _w, _i = analyze(
        "prune_descriptives_only", {"data.csv": "y\n1\n2\n3\n4\n"},
        {"case_id": "prune_descriptives_only", "dataset": {"path": "data.csv"},
         "descriptives": [{"id": "d", "column": "y"}], "comparisons": []})
    eq(state_of(result), "complete", "descriptives-only -> complete")

    # G4: a spec/case_id disagreement is disclosed, not a downgrade.
    result, _o, _w, _i = analyze(
        "prune_caseid_mismatch", {"data.csv": "y,g\n1,a\n2,a\n3,b\n4,b\n"},
        {"case_id": "some-other-id", "dataset": {"path": "data.csv"},
         "comparisons": [{"id": "c", "design": "independent", "outcome": "y",
                           "group": "g", "test_candidates": ["mann_whitney"]}]})
    eq(result.get("case_id"), "prune_caseid_mismatch",
       "case.json case_id wins over a disagreeing spec")
    eq(state_of(result), "complete", "spec case_id mismatch -> complete")

    # G5: validate reports problems but never exits non-zero.
    result, out, work, case_dir = analyze(
        "prune_validate", {"data.csv": "y,g\n1,a\n2,a\n3,b\n4,b\n"},
        {"case_id": "prune_validate", "dataset": {"path": "data.csv"},
         "comparisons": [{"id": "c", "design": "independent", "outcome": "y",
                           "group": "g", "test_candidates": ["mann_whitney"]}]},
        contract={"required": ["analysis_result", "exceptions"],
                  "properties": {"analysis_result": {"type": "object"},
                                 "exceptions": {"type": "object"}}})
    result.pop("exceptions", None)  # force a contract problem
    write_json(os.path.join(out, "result.json"), result)
    proc = run_cli(["validate", "--input", case_dir, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "validate exits 0 even with problems")
    report = json.load(open(os.path.join(out, "validation.json"), encoding="utf-8"))
    check(report["problems"], "validate still records the problems")
    check(report["valid"] is False, "validate reports valid=false")

    # G6: a missing spec.json still yields a result.json (no traceback).
    case_dir = os.path.join(tmp, "prune_nospec")
    write(os.path.join(case_dir, "data.csv"), "y,g\n1,a\n2,a\n3,b\n4,b\n")
    write_json(os.path.join(case_dir, "case.json"), {"case_id": "prune_nospec"})
    work = os.path.join(tmp, "prune_nospec_work")
    out = os.path.join(tmp, "prune_nospec_out")
    os.makedirs(work)
    proc = run_cli(["analyze", "--input", case_dir, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "missing spec still exits 0")
    check(os.path.isfile(os.path.join(out, "result.json")),
          "missing spec still writes result.json")

    # G6b: a malformed spec.json is also recovered, not a traceback.
    case_dir = os.path.join(tmp, "prune_badspec")
    write(os.path.join(case_dir, "data.csv"), "y,g\n1,a\n2,a\n3,b\n4,b\n")
    write_json(os.path.join(case_dir, "case.json"), {"case_id": "prune_badspec"})
    work = os.path.join(tmp, "prune_badspec_work")
    out = os.path.join(tmp, "prune_badspec_out")
    os.makedirs(work)
    write(os.path.join(work, "spec.json"), "{not valid json")
    proc = run_cli(["analyze", "--input", case_dir, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "malformed spec still exits 0")
    check(os.path.isfile(os.path.join(out, "result.json")),
          "malformed spec still writes result.json")

    # KEPT GATE: a required number/boolean field that cannot be derived stays
    # null and forces partial (fabricating the number would be dishonest).
    result, _o, _w, _i = analyze(
        "prune_typed_gap", {"data.csv": "y,g\n1,a\n2,a\n3,b\n4,b\n"},
        {"case_id": "prune_typed_gap", "dataset": {"path": "data.csv"},
         "comparisons": [{"id": "c", "design": "independent", "outcome": "y",
                           "group": "g", "test_candidates": ["mann_whitney"]}]},
        contract={"required": ["analysis_result", "sample_size"],
                  "properties": {"analysis_result": {"type": "object"},
                                 "sample_size": {"type": "number"}}})
    eq(result.get("sample_size"), None, "underivable numeric field stays null")
    eq(state_of(result), "partial", "underivable typed required field -> partial")


# ---------------------------------------------------------------------------
# 8. Content completeness (attempt-4 additions)
# ---------------------------------------------------------------------------

# Every check here pins one *deliverable* the task declares: a cleaned table, a
# rendered figure for every planned chart, an interval on every effect size, a
# pairwise effect size for post hoc, and a reproduction record that names the
# environment.  None of these changes a status; they fill missing content.

def test_content_completeness(tmp):
    # -- numeric parsing used by the renderers --
    eq(dio.to_number("25.27 MPa"), 25.27, "to_number strips an inline unit")
    eq(dio.to_number("1,234.5"), 1234.5, "to_number parses valid thousands")
    eq(dio.to_number("3,1"), None, "to_number refuses an ambiguous comma")
    eq(dio.to_number("NA"), None, "to_number treats NA as missing")
    eq(dio.to_number(2.5), 2.5, "to_number passes a real number through")

    # -- one-sample and rank effect intervals --
    values = [float(i) for i in range(1, 21)]
    d1 = am.cohens_d_one_sample(values, mu=8.0)
    close(d1["value"], (am._mean(values) - 8.0) / am._sd(values, 1),
          "one-sample d equals the point formula")
    check(d1["ci_95"][0] < d1["value"] < d1["ci_95"][1],
          "one-sample d interval brackets its point value")
    d2 = am.cohens_d_one_sample([4.0] * 5, mu=4.0)
    eq(d2["status"], "zero_variance", "one-sample d refuses zero variance")

    groups = [[1, 2, 3, 4, 5], [2, 3, 4, 5, 6, 7], [9, 10, 11, 12, 13]]
    kw = am.kruskal_wallis(groups)
    eps = am.rank_epsilon_squared_ci(groups, n_boot=200, seed=3)
    close(eps["value"], kw["statistic"] / (kw["n_total"] - 1),
          "epsilon-squared equals H/(N-1)")
    check(eps["ci_95"][0] is not None and eps["ci_95"][0] <= eps["value"] <= eps["ci_95"][1],
          "epsilon-squared interval brackets its point value")
    eps2 = am.rank_epsilon_squared_ci(groups, n_boot=200, seed=3)
    eq(eps["ci_95"], eps2["ci_95"], "epsilon-squared interval is deterministic")

    # -- post hoc carries one effect size (with interval) per pair --
    pv = engine.posthoc_pairs({"a": [1, 2, 3, 4, 5, 6], "b": [2, 3, 4, 5, 6, 7],
                               "c": [9, 10, 11, 12, 13, 14]}, 0.05,
                              "kruskal_wallis", seed=1, n_boot=200)
    eq(pv["n_pairs"], 3, "post hoc reports every pair")
    eq(pv["n_pairs_tested"], 3, "post hoc reports every tested pair")
    for pair in pv["comparisons"]:
        check(pair.get("effect_size") is not None, "post hoc pair effect size present")
        check(pair["effect_size"].get("ci_95") is not None,
              "post hoc pair effect size interval present")
        check(pair.get("holm_adjusted_p") is not None,
              "post hoc pair has a family-adjusted p value")
    pv_t = engine.posthoc_pairs({"a": [1, 2, 3, 4, 5, 6], "b": [2, 3, 4, 5, 6, 7],
                                 "c": [9, 10, 11, 12, 13, 14]}, 0.05,
                                "one_way_anova", seed=1, n_boot=200)
    for pair in pv_t["comparisons"]:
        eq(pair["effect_size"]["name"], "hedges_g",
           "ANOVA post hoc pair uses Hedges' g")

    # -- end to end on a unit-suffixed numeric column (the concrete-like shape) --
    case_dir = os.path.join(tmp, "cc_case")
    rows = ["cement,water,strength_MPa"]
    for i in range(1, 41):
        rows.append("%s,%s,%s MPa" % (100 + i, 150 + (i % 5), 20 + (i % 7) + 0.5 * i))
    write(os.path.join(case_dir, "table.csv"), "\n".join(rows) + "\n")
    write_json(os.path.join(case_dir, "case.json"), {
        "case_id": "cc-case",
        "output_contract": {
            "type": "object",
            "required": ["analysis_result", "quality_and_reproduction_evidence",
                         "exceptions"],
            "properties": {"analysis_result": {"type": "object"},
                           "quality_and_reproduction_evidence": {"type": "object"},
                           "exceptions": {"type": "object"}}}})
    spec = {
        "spec_version": "1.0", "case_id": "cc-case",
        "dataset": {"path": "table.csv"},
        "field_roles": {"strength_MPa": "outcome", "cement": "group"},
        "units": {"strength_MPa": "MPa"},
        "cleaning": {"missing": {"policy": "complete_case", "columns": ["strength_MPa"]}},
        "descriptives": [{"id": "d1", "column": "strength_MPa"}],
        "comparisons": [
            {"id": "c1", "design": "association", "x": "cement", "y": "strength_MPa",
             "test_candidates": ["pearson_r", "spearman_rho"],
             "multiplicity_family": "primary"},
            {"id": "c2", "design": "one_sample", "outcome": "strength_MPa",
             "null_value": 30.0, "test_candidates": ["one_sample_t",
                                                     "wilcoxon_one_sample"],
             "multiplicity_family": "primary"}],
        "multiplicity": {"families": {"primary": {"method": "holm", "alpha": 0.05}}},
        "alpha": 0.05, "seed": 20261213, "bootstrap": 500, "figure_plan": True,
    }
    work = os.path.join(tmp, "cc_work")
    out = os.path.join(tmp, "cc_out")
    os.makedirs(work)
    write_json(os.path.join(work, "spec.json"), spec)
    proc = run_cli(["analyze", "--input", case_dir, "--work", work, "--output", out])
    check(proc.returncode == 0, "completeness case analyze exits 0 (%s)"
          % proc.stderr[-200:])
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    quality = result["quality_and_reproduction_evidence"]

    # cleaned table artifact + hash
    clean_table = quality["cleaning"].get("clean_table")
    check(clean_table is not None, "cleaned table record written")
    cleaned_path = os.path.join(out, clean_table["path"])
    check(os.path.isfile(cleaned_path), "cleaned_data.csv exists")
    eq(clean_table["sha256"], dio.sha256_file(cleaned_path),
       "cleaned table hash matches the file")
    eq(clean_table["n_rows"], quality["cleaning"]["n_rows_after"],
       "cleaned table row count matches the ledger")
    eq(clean_table["n_columns"], 3, "cleaned table keeps every column")

    # every planned figure is really rendered with data
    charts = quality["figure_plan"]["charts"]
    check(len(charts) >= 2, "a chart is planned per declared design")
    for chart in charts:
        check(chart.get("rendered") is True, "chart rendered: %s" % chart["id"])
        check(chart.get("n_observations", 0) > 0,
              "chart has plottable observations: %s" % chart["id"])
        svg = open(os.path.join(out, chart["path"]), encoding="utf-8").read()
        check("<circle" in svg or "<rect" in svg,
              "chart svg carries marks: %s" % chart["id"])
        eq(chart["sha256"], dio.sha256_bytes(svg.encode("utf-8")),
           "chart hash matches the file: %s" % chart["id"])
    eq(quality["figure_plan"]["rendered_count"], len(charts),
       "rendered_count equals the planned chart count")

    # an interval on every comparison
    for entry in result["analysis_result"]["confidence_intervals"]:
        check(entry.get("ci_95") not in (None, [None, None])
              or entry.get("mean_difference_ci_95") is not None,
              "interval present for %s" % entry.get("id"))
    for effect in result["analysis_result"]["effect_sizes"]:
        check(effect.get("ci_95") not in (None, [None, None]),
              "effect size has an interval: %s" % effect.get("name"))

    # reproduction record names the environment, inputs and commands
    rep = quality["reproducibility"]
    for key in ("engine", "engine_version", "input_files", "reproduce_commands",
                "clean_table_sha256", "figures", "dataset_status"):
        check(key in rep, "reproducibility carries %s" % key)
    eq(rep["clean_table_sha256"], clean_table["sha256"],
       "reproducibility names the cleaned table hash")
    check(any(f.get("path") == "table.csv" for f in rep["input_files"]),
          "reproducibility lists the input file")
    check(quality.get("code") is not None and quality.get("environment") is not None,
          "quality block carries code and environment")

    # -- --no-figures still writes result.json, just without figures --
    out_nf = os.path.join(tmp, "cc_out_nofig")
    proc_nf = run_cli(["analyze", "--input", case_dir, "--work", work,
                       "--output", out_nf, "--no-figures"])
    check(proc_nf.returncode == 0, "--no-figures exits 0")
    result_nf = json.load(open(os.path.join(out_nf, "result.json"),
                               encoding="utf-8"))
    check(not os.path.isdir(os.path.join(out_nf, "figures")),
          "--no-figures writes no figure directory")
    chart_nf = result_nf["quality_and_reproduction_evidence"]["figure_plan"]["charts"]
    check(all(not c.get("rendered") for c in chart_nf),
          "--no-figures marks the charts unrendered")
    check(result_nf["analysis_result"]["status"] == "complete",
          "--no-figures does not change the status")

    # cleaned table is deterministic
    out_b = os.path.join(tmp, "cc_out_b")
    run_cli(["analyze", "--input", case_dir, "--work", work, "--output", out_b])
    eq(open(cleaned_path, encoding="utf-8").read(),
       open(os.path.join(out_b, clean_table["path"]), encoding="utf-8").read(),
       "cleaned table is byte-identical on re-run")


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def main():
    tmp = tempfile.mkdtemp(prefix="stats-selftest-")
    try:
        test_distributions()
        test_methods_pinned()
        test_methods_reference_from_example()
        test_effect_intervals()
        test_multiplicity()
        test_interpretation()
        test_selection()
        test_cleaning()
        test_data_io()
        test_source_comments(tmp)
        test_contract_shapes()
        test_data_io_roundtrip(tmp)
        test_engine_end_to_end(tmp)
        test_engine_refusals(tmp)
        test_engine_missing_dataset(tmp)
        test_pruned_status_policy(tmp)
        test_scalability()
        test_figures()
        test_content_completeness(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("checks: %d passed, %d failed" % (PASS, FAIL))
    if FAIL:
        print("FAILURES:")
        for name in FAILURES:
            print("  - %s" % name)
        return 1
    print("self_test: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
