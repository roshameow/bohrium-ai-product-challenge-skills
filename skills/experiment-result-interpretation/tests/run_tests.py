#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_tests.py -- behaviour suite for the experimental-result interpretation Skill.

    python3 -B tests/run_tests.py            # full suite
    python3 -B tests/run_tests.py -k cause   # subset by name

Every fixture is generated in a temporary directory; no binary test data is
shipped with the Skill.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
sys.path.insert(0, os.path.join(PKG, "scripts"))
sys.path.insert(0, HERE)

import anomalies as A        # noqa: E402
import causes as C           # noqa: E402
import contract as CT        # noqa: E402
import curves as CV          # noqa: E402
import expio as IO           # noqa: E402
import fixtures as FX        # noqa: E402
import interpret as I        # noqa: E402
import metrics as M          # noqa: E402
import shapes as S           # noqa: E402
import steps as ST           # noqa: E402

CFG = I.load_cfg()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


class Ctx(object):
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="eri-test-")

    def sub(self, name):
        p = os.path.join(self.dir, name)
        os.makedirs(p, exist_ok=True)
        return p

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def eq(a, b, msg=""):
    if a != b:
        raise AssertionError("%s: %r != %r" % (msg or "not equal", a, b))


def ne(a, b, msg=""):
    if a == b:
        raise AssertionError("%s: %r == %r" % (msg or "should differ", a, b))


def true(v, msg=""):
    if not v:
        raise AssertionError(msg or "expected truthy")


def close(a, b, tol=1e-9, msg=""):
    if a is None or abs(a - b) > tol:
        raise AssertionError("%s: %r not within %g of %r" % (msg or "not close", a, tol, b))


def raises(fn, exc=Exception, msg=""):
    try:
        fn()
    except exc:
        return
    raise AssertionError(msg or "expected an exception")


# --------------------------------------------------------------------------- #
# expio
# --------------------------------------------------------------------------- #

@test
def test_number_parsing():
    eq(IO.parse_number("1,234.5"), (1234.5, True), "thousands separator")
    eq(IO.parse_number("3,1"), (None, False), "ambiguous comma must not become 31")
    eq(IO.parse_number("\u22121.5"), (-1.5, True), "unicode minus")
    eq(IO.parse_number("1e-3"), (0.001, True), "exponent")
    eq(IO.parse_number("ND"), (None, False), "declared missing")
    eq(IO.parse_number(""), (None, False), "blank")
    eq(IO.parse_number("nan"), (None, False), "nan")
    eq(IO.parse_number(True), (None, False), "bool is not a number")
    eq(IO.parse_number("1 234"), (None, False), "space group is not accepted")


@test
def test_unit_splitting():
    eq(IO.split_unit("Load (N)"), ("Load", "N"), "parentheses")
    eq(IO.split_unit("stress [MPa]"), ("stress", "MPa"), "brackets")
    eq(IO.split_unit("位移/mm"), ("位移", "mm"), "slash")
    eq(IO.split_unit("load_N"), ("load", "N"), "underscore suffix")
    eq(IO.split_unit("displacement_mm"), ("displacement", "mm"), "underscore suffix 2")
    eq(IO.split_unit("f1_macro"), ("f1_macro", None), "unknown suffix is not a unit")
    eq(IO.split_unit("acc"), ("acc", None), "no unit")


@test
def test_effective_decimals_and_kind():
    eq(IO.effective_decimals(["1.20", "3.4", "10"]), 2, "two decimals")
    eq(IO.column_kind(["1", "2", "3"]), "numeric")
    eq(IO.column_kind(["a", "b"]), "categorical")
    eq(IO.column_kind(["", "", ""]), "empty")
    eq(IO.column_kind(["1", "2", "3", "x"]), "numeric", "80% rule")
    # a consistent European-decimal column is numeric once its euro flag is set,
    # and stays unparsed/categorical when it is not (the documented rule)
    eq(IO.effective_decimals(["1.234,5", "2.000,0", "3.100,5"], euro=True), 1,
       "euro decimals come from the comma")
    eq(IO.column_kind(["1,5", "2,5", "3,5"], euro=True), "numeric",
       "euro column is numeric")
    eq(IO.column_kind(["1,5", "2,5", "3,5"], euro=False), "categorical",
       "euro column stays unparsed without the euro flag")


@test
def test_euro_decimal_columns_are_not_dropped(ctx):
    """DEFECT D2: a comma-decimal column was parsed by the Table but never used.

    Before the fix, role inference classified the column as categorical (it only
    asked ``parse_number``), so the whole table produced no quantitative summary,
    no trend and no anomaly.  The failing input is a semicolon CSV whose only
    measurement column is written in the European convention.
    """
    rows = ["sample;x;value_N"]
    for i in range(13):
        x = "%.1f" % (0.5 * i)
        y = "%.1f" % (2.0 * i + 0.1)
        if i == 6:
            y = "%.1f" % 50.1
        rows.append("A;%s;%s" % (x.replace(".", ","), y.replace(".", ",")))
    root = ctx.sub("d2-euro")
    FX.write_text(os.path.join(root, "data", "t.csv"), "\n".join(rows) + "\n")
    FX.write_text(os.path.join(root, "case.json"), '{"case_id": "d2-euro"}\n')
    result, _log = I.analyze(root, os.path.join(ctx.dir, "d2-w"),
                             os.path.join(ctx.dir, "d2-o"), cfg=CFG)
    items = result["quantitative_summary"]["items"]
    true(len(items) == 1, "the euro response is summarised")
    eq(items[0]["response"], "value_N", "response is the euro column")
    close(items[0]["baseline"], 3.35, 1e-6, "baseline from euro-parsed values")
    close(items[0]["endpoint"], 20.85, 1e-6, "endpoint from euro-parsed values")
    true(any(a["rule_id"] == "R11" for a in result["anomalies"]["items"]),
         "the spike in the euro column is found")


@test
def test_unit_step_axis_is_not_demoted(ctx):
    """DEFECT D1: a column named like an axis, running 0,1,2,...,N, was demoted to
    an id, so the response was used as its own axis (R05 fired on the wrong axis and
    the excursion was reported at a y-value).

    The fix keeps a bare counter (index/point/step/...) demoted but lets a column
    whose name IS an axis (x, time_s, dose, ...) stay the independent axis.
    """
    rows = [[str(i), "A", 2.0 * i + 0.1] for i in range(13)]
    rows[6][2] = 50.1
    t = _table(rows, ["x", "sample", "y"])
    r = S.infer_roles(t)
    eq(t.columns[r["x"]], "x", "the named unit-step axis stays the axis")
    eq([t.columns[i] for i in r["responses"]], ["y"], "only y is the response")

    # a bare counter keeps its original treatment
    rows2 = [[i + 1, "A", 2.0 * i] for i in range(13)]
    t2 = _table(rows2, ["index", "sample", "y"])
    r2 = S.infer_roles(t2)
    true(r2["x"] is None or t2.columns[r2["x"]] != "index",
         "an index column is not taken as the sweep axis")
    eq([t2.columns[i] for i in r2["responses"]], ["y"],
       "the index column is not a response")

    root = ctx.sub("d1-unitstep")
    csv = ["sample,x,y"] + ["%s,%d,%.1f" % ("A", i, 50.1 if i == 6 else 2.0 * i + 0.1)
                            for i in range(13)]
    FX.write_text(os.path.join(root, "data", "t.csv"), "\n".join(csv) + "\n")
    FX.write_text(os.path.join(root, "case.json"), '{"case_id": "d1-unitstep"}\n')
    result, _log = I.analyze(root, os.path.join(ctx.dir, "d1-w"),
                             os.path.join(ctx.dir, "d1-o"), cfg=CFG)
    titles = [a["title"] for a in result["anomalies"]["items"]]
    true(any("at x=6" in t for t in titles), "excursion located at x=6, not a y value")
    true(not any("axis 'y' reverses" in t for t in titles),
         "no spurious axis-reversal finding on the response")


@test
def test_delimited_reader_edge_cases(ctx):
    p = os.path.join(ctx.sub("d"), "x.csv")
    FX.write_text(p, "\ufeff# provenance banner\n# rows 3-8 re-measured\n"
                     "sample,x,y\nA,0,1.5\nA,1,2.5\n")
    t = IO.read_delimited(p)[0]
    eq(t.columns, ["sample", "x", "y"], "bom + header after comments")
    eq(t.comment_lines, 2, "comment lines counted")
    eq(t.n_rows, 2, "rows")
    eq(t.header_row, 3, "1-based header row")
    eq(t.row_number(0), 4, "first data row number")

    p2 = os.path.join(ctx.sub("d"), "s.csv")
    FX.write_text(p2, "sample;time_s;value\nA;0;1.234,5\nA;1;2.000,0\n")
    t2 = IO.read_delimited(p2)[0]
    eq(t2.delimiter, ";", "semicolon detected")
    eq(t2.numeric(2), [1234.5, 2000.0], "European decimal column (1.234,5)")

    p2b = os.path.join(ctx.sub("d"), "us.csv")
    FX.write_text(p2b, 'sample,value\nA,"1,234.5"\nA,"2,000.0"\n')
    t2b = IO.read_delimited(p2b)[0]
    eq(t2b.numeric(1), [1234.5, 2000.0], "US thousands inside quoted field")

    p3 = os.path.join(ctx.sub("d"), "q.csv")
    FX.write_text(p3, 'sample,note,x\nA,"a, b",1\nB,"say ""hi""",2\n')
    t3 = IO.read_delimited(p3)[0]
    eq(t3.rows[0][1], "a, b", "quoted comma")
    eq(t3.rows[1][1], 'say "hi"', "escaped quote")


@test
def test_xlsx_reader(ctx):
    d = ctx.sub("x")
    for inline in (False, True):
        p = FX.build_xlsx(os.path.join(d, "w%d.xlsx" % inline),
                          [("primary", [["# note"], ["sample", "batch", "conc"],
                                        ["X01", "B1", 12.4], ["X02", "B2", 30.1]]),
                           ("second", [["sample", "conc"], ["X01", 12.5]])],
                          inline=inline)
        tables = IO.read_xlsx(p)
        eq([t.sheet for t in tables], ["primary", "second"], "sheet order")
        eq(tables[0].columns, ["sample", "batch", "conc"], "header row")
        eq(tables[0].n_rows, 2, "rows")
        eq(tables[0].comment_lines, 1, "comment row")
        eq(tables[0].rows[0], ["X01", "B1", "12.4"], "values")


@test
def test_mat_reader(ctx):
    d = ctx.sub("m")
    for compress in (False, True):
        p = FX.build_mat(os.path.join(d, "m%d.mat" % compress), "sweep",
                         [0.0, 1.0, 2.0, 0.5, 1.5, 2.5], [3, 2], compress=compress)
        t = IO.read_mat(p)[0]
        eq(t.columns, ["column_1", "column_2"], "two-column array")
        eq([float(r[0]) for r in t.rows], [0.0, 1.0, 2.0], "column-major x")
        eq([float(r[1]) for r in t.rows], [0.5, 1.5, 2.5], "column-major y")
    p = os.path.join(d, "bad.mat")
    with open(p, "wb") as fh:
        fh.write(b"\x89HDF\r\n\x1a\n" + b"\x00" * 32)
    raises(lambda: IO.read_mat(p), ValueError, "HDF5 must be refused, not guessed")


@test
def test_json_and_binary(ctx):
    d = ctx.sub("j")
    p = FX.write_json(os.path.join(d, "r.json"),
                      [{"sample": "A", "x": 0, "y": 1.0}, {"sample": "B", "x": 1, "y": 2.0}])
    t = IO.read_json_tables(p)[0]
    eq(t.columns, ["sample", "x", "y"], "record keys")
    tables, err = IO.read_any(os.path.join(d, "legacy.xls"))
    eq(tables, [], "binary yields no table")
    true("unsupported_binary" in (err or ""), "binary reason recorded")


# --------------------------------------------------------------------------- #
# metrics
# --------------------------------------------------------------------------- #

@test
def test_robust_statistics():
    vals = [1, 2, 3, 4, 100]
    eq(M.median(vals), 3.0, "median")
    close(M.quantile([1, 2, 3, 4], 0.25), 1.75, msg="q1")
    close(M.mad(vals), 1.0, msg="mad")
    close(M.robust_sigma(vals), 1.4826, msg="1.4826*MAD")
    sig = M.robust_sigma([5, 5, 5])
    eq(sig, 0.0, "zero dispersion stays zero")
    fit = M.ols([0, 1, 2, 3], [1, 3, 5, 7])
    close(fit["slope"], 2.0, msg="slope")
    close(fit["r2"], 1.0, msg="r2")


@test
def test_number_formatting():
    eq(M.fmt_num(1234.5678, 4), "1235", "4 significant figures")
    eq(M.fmt_num(0.000123456, 4), "1.235e-4", "small magnitude uses scientific notation")
    eq(M.fmt_num(3.0, 4), "3", "no padding")
    eq(M.sig(0.0, 4), 0.0, "zero")
    eq(M.fmt_num(None), "n/a", "missing")


# --------------------------------------------------------------------------- #
# shapes
# --------------------------------------------------------------------------- #

def _table(rows, columns, name="t", file="t.csv"):
    t = IO.Table(name=name, file=file, columns=columns, rows=rows, header_row=1)
    return t


@test
def test_role_inference_curve_and_levels():
    rows = [[i + 1, "S1", "B1", 0.2 * i, 2.0 * i] for i in range(10)]
    t = _table(rows, ["sub", "sample", "batch", "displacement_mm", "load_N"])
    r = S.infer_roles(t)
    eq(t.columns[r["x"]], "displacement_mm", "axis by name")
    eq([t.columns[i] for i in r["responses"]], ["load_N"], "response")
    true("sample" in [t.columns[i] for i in r["groups"]], "sample is a group")
    eq(S.classify(t, r), "curve", "curve kind")

    rows2 = [["1", "svm", 0, 0.9], ["2", "svm", 0, 0.8], ["1", "rf", 0, 0.7], ["2", "rf", 0, 0.6]]
    t2 = _table(rows2, ["split", "estimator", "seed", "accuracy"])
    r2 = S.infer_roles(t2)
    eq(S.classify(t2, r2), "metrics", "a level table is a comparison, not a sweep")
    eq(r2["x"], None, "no sweep axis is invented for a level table")
    good = [i for i in r2["groups"]]
    true(all(i in good for i in (0, 1, 2)), "level keys become groups")


@test
def test_comparability_guard():
    rows = [[1, "X01", "B1", 12.4], [2, "X02", "B2", 30.1], [3, "X03", "B3", 8.2]]
    t = _table(rows, ["sub", "sample", "batch", "conc_mg_per_L"])
    r = S.infer_roles(t)
    eq(S.cells_comparable(t, r), False, "distinct specimens are not comparable cells")

    rows2 = [[1, "CH1", 1.0], [2, "CH2", 1.1], [3, "CH1", 1.02], [4, "CH2", 1.08]]
    t2 = _table(rows2, ["sub", "channel", "value_N"])
    r2 = S.infer_roles(t2)
    eq(S.cells_comparable(t2, r2), True, "channel is a condition key")


@test
def test_entity_and_series():
    rows = [["A", 0, 1.0], ["A", 1, 2.0], ["B", 0, 5.0], ["B", 1, 6.0]]
    t = _table(rows, ["sample", "x", "y"])
    r = S.infer_roles(t)
    eq(t.columns[S.entity_column(t, r)], "sample", "entity column")
    series = S.build_series(t, r)
    eq(len(series), 2, "two sweeps")
    eq([p["x"] for p in series[0]["points"]], [0.0, 1.0], "points kept in order")


# --------------------------------------------------------------------------- #
# curves
# --------------------------------------------------------------------------- #

def _series(xs, ys, keys=None):
    return {"keys": keys or {}, "table": _table([], ["x", "y"]),
            "points": [{"row": i, "x": x, "y": {"y": y}} for i, (x, y) in enumerate(zip(xs, ys))],
            "responders": ["y"]}


@test
def test_curve_knee_and_plateau():
    xs = [i * 0.2 for i in range(15)]
    ys = [min(2.0 * x, 4.0) for x in xs]                     # bilinear: knee at x=2
    f = CV.curve_features(_series(xs, ys), "y", CFG, {"y": "N"})
    true(f["shape"] in ("rising_then_plateau", "monotone_then_plateau",
                       "plateau_at_maximum"),
         "plateau shape %r" % f["shape"])
    true(f["knee"] is not None, "knee found")
    close(f["knee"]["x"], 2.0, tol=0.5, msg="knee position")
    eq(f["plateau"]["is_plateau"], True, "plateau detected")
    eq(f["saturation"]["clipping_confirmed"], False,
       "a plateau is not confirmed clipping")
    eq(f["shape"], "plateau_at_maximum", "plateau at the recorded maximum")

    ys2 = [2.0 * x for x in xs]                              # straight line, no knee
    f2 = CV.curve_features(_series(xs, ys2), "y", CFG, {"y": "N"})
    eq(f2["shape"], "monotone_linear", "linear sweep")
    eq(f2["plateau"]["is_plateau"], False, "no plateau")
    true(f2["r2"] > 0.99, "linear r2 high (%.4f; edge-shrinking smoothing)" % f2["r2"])


@test
def test_curve_saturation_and_peak():
    xs = [i * 0.2 for i in range(15)]
    ys = [min(3.0 * x, 6.0) for x in xs]
    f = CV.curve_features(_series(xs, ys), "y", CFG, {"y": "N"})
    eq(f["shape"], "plateau_at_maximum",
       "without a declared full scale a repeated maximum is a plateau, not proven clipping")
    f_declared = CV.curve_features(_series(xs, ys), "y", CFG, {"y": "N"}, declared_max=6.0)
    eq(f_declared["shape"], "ceiling_limited", "declared full scale confirms clipping")
    eq(f["saturation"]["is_saturated"], True, "saturation flagged")
    true(f["saturation"]["repeat_count"] >= 3, "repeated ceiling")

    xs2 = [i * 0.5 for i in range(20)]
    ys2 = [10 * x * (1 - x / 10.0) for x in xs2]              # peak at x=5, then decline
    f2 = CV.curve_features(_series(xs2, ys2), "y", CFG, {"y": "N"})
    eq(f2["shape"], "peak_then_decline", "peak shape %r" % f2["shape"])
    true(f2["peak"]["post_peak_drop_fraction_of_amplitude"] > 0.05, "post-peak drop")


@test
def test_axis_reversals_are_about_the_axis():
    xs = [0, 1, 2, 3, 2, 1, 0]                                # a hysteresis sweep
    ys = [0, 1, 2, 3, 4, 5, 6]
    f = CV.curve_features(_series(xs, ys), "y", CFG, {"y": "N"})
    true(f["x_reversals"] >= 3, "reversals counted on x: %r" % f["x_reversals"])
    xs2 = [0, 1, 2, 3, 4, 5]
    ys2 = [0, 1, 2, 3, 2, 1]
    f2 = CV.curve_features(_series(xs2, ys2), "y", CFG, {"y": "N"})
    eq(f2["x_reversals"], 0, "a falling tail is not an axis reversal")


@test
def test_metric_trends_and_ordering():
    rows = [["1", "svm", 0.9], ["2", "svm", 0.8], ["3", "svm", 0.7],
            ["1", "rf", 0.5], ["2", "rf", 0.6], ["3", "rf", 0.55]]
    t = _table(rows, ["split", "estimator", "accuracy"])
    r = S.infer_roles(t)
    trends = CV.metric_trends(t, r, CFG)
    eq(len(trends), 1, "one primary level dimension")
    tr = trends[0]
    eq(tr["level_dimension_kind"], "condition", "split is a condition")
    eq(tr["levels_ordered"], True, "numeric levels are ordered")
    eq(tr["min_cell_n"], 1, "one row per cell")


# --------------------------------------------------------------------------- #
# anomalies
# --------------------------------------------------------------------------- #

def _det():
    return A.attach_cell_rule(A.Detector(CFG, 4))


@test
def test_rule_missing_and_duplicates():
    rows = [["A", 1.0, ""], ["A", 1.0, ""], ["B", "", ""], ["B", "", ""], ["C", "", ""]]
    t = _table(rows, ["sample", "y", "z"])
    r = S.infer_roles(t)
    det = _det()
    det.r01_missing(t, r)
    det.r02_duplicates(t)
    ids = [f["rule_id"] for f in det.to_list()]
    true("R01" in ids, "missing column flagged: %r" % ids)
    true("R02" in ids, "duplicate rows flagged")
    f = [x for x in det.to_list() if x["rule_id"] == "R02"][0]
    eq(f["threshold"]["config_path"], "config/thresholds.json#anomaly.duplicate_rows_max",
       "threshold cited")
    true(f["object"]["pointer"]["rows"][0] >= 2, "row pointer is 1-based")


@test
def test_rule_scale_jump_and_time_order():
    rows = [["A", "%d" % i, "%.1f" % (i + 1)] for i in range(6)]
    rows.append(["A", "9", "9000.0"])
    t = _table(rows, ["sample", "time_s", "value"])
    r = S.infer_roles(t)
    det = _det()
    det.r04_scale_jump(t, r)
    ids = [f["rule_id"] for f in det.to_list()]
    true("R04" in ids, "scale jump found")

    rows2 = [["A", "%d" % i, "1.0"] for i in range(5)] + [["A", "2", "1.0"]]
    t2 = _table(rows2, ["sample", "time_s", "value"])
    r2 = S.infer_roles(t2)
    det2 = _det()
    det2.r15_order(t2, r2)
    true("R15" in [f["rule_id"] for f in det2.to_list()], "backwards timestamp found")

    t3 = _table([["A", 0.0, 1.0], ["A", 0.1, 2.0], ["A", 0.2, 3.0]],
                ["sample", "displacement_mm", "value"])
    r3 = S.infer_roles(t3)
    det3 = _det()
    det3.r15_order(t3, r3)
    eq([f["rule_id"] for f in det3.to_list()], [], "displacement is not a time axis")


@test
def test_rule_cohort_one_finding_per_object():
    feats = []
    for i in range(20):
        f = CV.curve_features(_series([j * 0.2 for j in range(12)],
                                      [2.0 * j for j in range(12)]),
                              "y", CFG, {"y": "N"})
        f["group_keys"] = {"sample": "S%02d" % i}
        f["rows"] = list(range(12 * i, 12 * i + 12))
        if i == 7:
            f["baseline"] = 100.0
            f["endpoint"] = 400.0
            f["slope"] = 90.0
        feats.append(f)
    t = _table([[0] * 240], ["x"], name="cohort")
    det = _det()
    det.r09_cohort(t, S.infer_roles(t), feats,
                   ["baseline", "endpoint", "amplitude", "slope", "head_slope", "tail_slope"])
    findings = [f for f in det.to_list() if f["rule_id"] == "R09"]
    eq(len(findings), 1, "one finding per object, not per feature")
    true(findings[0]["object"]["group_keys"] == {"sample": "S07"}, "right object")
    true(len(findings[0].get("also_deviating_features", [])) >= 1, "corroborating features listed")


@test
def test_rule_saturation_threshold():
    det = _det()
    xs = [i * 0.2 for i in range(20)]
    near = [min(1.0 * i, 19.0) for i in range(20)]        # one point at max -> not saturation
    f = CV.curve_features(_series(xs, near), "y", CFG, {"y": "N"})
    t = _table([[0] * 20], ["x"])
    det.r06_saturation(t, S.infer_roles(t), [f])
    eq([x["rule_id"] for x in det.to_list()], [], "a single maximum is not saturation")

    clipped = [min(1.0 * i, 8.0) for i in range(20)]
    f2 = CV.curve_features(_series(xs, clipped), "y", CFG, {"y": "N"})
    det2 = _det()
    det2.r06_saturation(t, S.infer_roles(t), [f2])
    eq(len([x for x in det2.to_list() if x["rule_id"] == "R06"]), 1, "clipped sweep flagged")


@test
def test_rule_level_gap_guards():
    rows = ([["1", "r1", "1.00"], ["1", "r2", "1.01"], ["2", "r1", "1.02"], ["2", "r2", "1.00"],
             ["3", "r1", "1.01"], ["3", "r2", "1.03"], ["4", "r1", "9.00"], ["4", "r2", "9.02"]])
    t = _table(rows, ["split", "replicate", "score"])
    r = S.infer_roles(t)
    trends = CV.metric_trends(t, r, CFG)
    det = _det()
    det.r12_level_gap(t, trends)
    true("R12" in [f["rule_id"] for f in det.to_list()], "level gap flagged")

    rows2 = [["X01", "B1", "1.0"], ["X02", "B2", "30.0"], ["X03", "B3", "8.0"], ["X04", "B1", "12.0"]]
    t2 = _table(rows2, ["sample", "batch", "conc"])
    r2 = S.infer_roles(t2)
    trends2 = CV.metric_trends(t2, r2, CFG)
    det2 = _det()
    det2.r12_level_gap(t2, trends2)
    true(all(f["rule_id"] != "R12" for f in det2.to_list()),
         "distinct specimens are not a level-gap anomaly")


@test
def test_rule_replication_counts_cells():
    rows = [["s1", "svm", "0.9"], ["s1", "rf", "0.8"], ["s2", "svm", "0.7"], ["s2", "rf", "0.6"]]
    t = _table(rows, ["split", "estimator", "accuracy"])
    r = S.infer_roles(t)
    trends = CV.metric_trends(t, r, CFG)
    det = _det()
    det.r13_replication(t, trends)
    findings = [f for f in det.to_list() if f["rule_id"] == "R13"]
    eq(len(findings), 1, "R13 fired once")
    eq(findings[0]["observed"]["replicates_per_cell"], 1,
       "two estimators are not two replicates")


# --------------------------------------------------------------------------- #
# causes / steps / contract
# --------------------------------------------------------------------------- #

def _anomaly(aid, rule, sev="major", pointer=None, cluster="f.csv:cohort"):
    return {"id": aid, "rule_id": rule, "title": "%s finding" % rule, "severity": sev,
            "threshold": {"value": 3.5}, "observed": {}, "deviation": {"robust_z": 6.0},
            "object": {"pointer": pointer or {"file": "f.csv", "rows": [2, 5]},
                       "group_keys": {"sample": "S1"}},
            "evidence": [], "verdict": "anomalous",
            "what_would_change_verdict": "x", "cluster": cluster}


@test
def test_cause_ranking_and_penalties():
    anomalies = [_anomaly("A01", "R09"), _anomaly("A02", "R09", "critical")]
    inv = {"evidence": {"physical_table": True, "device_log": False,
                        "computational_table": False, "declared_range": False},
           "facts": []}
    ranked = C.rank_hypotheses(anomalies, inv, CFG)
    true(ranked, "candidates produced")
    h02 = [c for c in ranked if c["id"] == "H02"]
    eq(len(h02), 1, "fixture candidate present")
    h10 = [c for c in ranked if c["id"] == "H10"]
    if h10:
        true("computational_table" in h10[0]["missing_requirements"],
             "computational cause is penalised for a physical table")
        true(h10[0]["plausibility"] < ranked[0]["plausibility"],
             "penalised cause does not lead the ranking")
    for c in ranked:
        dm = c["discriminating_measurement"]
        true(dm["action"] and dm["expected_if_refuted"], "%s has a falsifiable measurement" % c["id"])
    # deterministic ranking
    again = C.rank_hypotheses(anomalies, inv, CFG)
    eq([c["id"] for c in ranked], [c["id"] for c in again], "ranking is deterministic")


@test
def test_cause_saturation_contradiction():
    anomalies = [_anomaly("A01", "R06")]
    inv = {"evidence": {"declared_range": True, "physical_table": True},
           "facts": [], "saturation_equals_full_scale": True}
    ranked = C.rank_hypotheses(anomalies, inv, CFG)
    h12 = [c for c in ranked if c["id"] == "H12"]
    if h12:
        true(any("full scale" in c["why"] for c in h12[0]["contradicting_evidence"]),
             "H12 weakened by a full-scale ceiling")
    h05 = [c for c in ranked if c["id"] == "H05"]
    eq(len(h05), 1, "clipping candidate present")


@test
def test_steps_are_executable():
    anomalies = [_anomaly("A01", "R09"), _anomaly("A02", "R13", "minor")]
    inv = {"evidence": {"device_log": False, "declared_range": False},
           "unreadable_files": [], "experiments": []}
    hyps = C.rank_hypotheses(anomalies, inv, CFG)
    steps, skipped = ST.build_recheck_steps(anomalies, hyps, inv, CFG, {})
    true(steps, "steps produced")
    for s in steps:
        true(s["target"]["pointers"], "%s has a target" % s["id"])
        true(s["accept_criterion"], "%s has an accept criterion" % s["id"])
        true(s["est_minutes"] > 0, "%s has a time estimate" % s["id"])
    exps = ST.build_next_experiments(anomalies, hyps, inv, CFG)
    true(exps, "next experiments produced")
    for e in exps:
        true(e["controls"], "%s names a control" % e["id"])
        true(e["expected_outcome_discriminates"], "states what it discriminates")


@test
def test_contract_shapes():
    blocks = {"five": {"summary": {"a": 1}, "trend": {"t": 1}, "anomalies": {"x": 1},
                       "causes": {"c": 1}, "recheck": {"r": 1},
                       "next_experiments": {"n": 1}},
              "experimental_plan": {"p": 1}, "evidence_and_risks": {"e": 1},
              "confirmations": [{"c": 1}], "cannot_determine": [{"q": 1}],
              "sources": [], "evidence_index": [], "status": {"state": "complete"},
              "case_id": "c", "input_identity": {"tables": [{}]},
              "uncertainty": {"u": 1}, "change_records": [], "subscores": {}}
    shapes = [
        {"required": ["anomalies"], "properties": {"anomalies": {"type": "array"}}},
        ["quantitative_summary", "anomalies", "status"],
        [{"field": "causes", "type": "array"}, {"name": "recheck", "type": "object"}],
        "趋势, 异常点, 可能原因",
        None,
    ]
    for contract in shapes:
        values, report = CT.apply_contract(blocks, contract)
        if contract is None:
            eq(report["contract_shape"], "none", "no contract")
            continue
        true(report["declared_fields"], "fields declared: %r" % (contract,))
        eq(report["unmapped_required"], [], "every declared field mapped")
    values, report = CT.apply_contract(blocks, ["anomalies", "quantum_flux"])
    eq(report["unmapped_required"], ["quantum_flux"], "unknown field reported")
    eq(values["quantum_flux"], None, "unknown field written as null")


@test
def test_status_logic():
    five = {k: {"state": "present", "items": [1], "reasons": []}
            for k in ("summary", "trend", "anomalies", "causes", "recheck", "next_experiments")}
    blocks = {"five": five, "cannot_determine": [{"q": 1}],
              "input_identity": {"tables": [{"name": "t"}]}, "subscores": {"a": 1}}
    report = {"unmapped_required": []}
    eq(CT.build_status(blocks, report)["state"], "complete", "complete state")
    thin = dict(five)
    thin["trend"] = {"state": "thin", "items": [], "reasons": ["no response"]}
    eq(CT.build_status({"five": thin, "cannot_determine": [{"q": 1}],
                        "input_identity": {"tables": [{"name": "t"}]}, "subscores": {}},
                       report)["state"], "partial", "thin section -> partial")
    eq(CT.build_status({"five": five, "cannot_determine": [{"q": 1}],
                        "input_identity": {"tables": []}, "subscores": {}},
                       report)["state"], "partial", "no readable table -> partial")
    eq(CT.build_status(blocks, {"unmapped_required": ["x"]})["state"], "partial",
       "unmapped contract field -> partial")


# --------------------------------------------------------------------------- #
# end-to-end
# --------------------------------------------------------------------------- #

def _run(ctx, name, build):
    root = ctx.sub(name)
    build(root)
    out = os.path.join(ctx.dir, name + "-out")
    work = os.path.join(ctx.dir, name + "-work")
    result, log = I.analyze(root, work, out, cfg=CFG)
    return result, out, work


@test
def test_end_to_end_curve(ctx):
    result, out, work = _run(ctx, "curve", lambda r: FX.curve_case(r, n_sweeps=60))
    eq(result["status"]["state"], "complete", "curve status")
    texts = json.dumps(result["anomalies"]["items"])
    true("S012" in texts, "gross outlier bound to the right specimen")
    true(any(a["rule_id"] == "R06" for a in result["anomalies"]["items"]), "clipping flagged")
    for a in result["anomalies"]["items"]:
        true(a["threshold"]["config_path"].startswith("config/thresholds.json#"), "threshold cited")
        true(a["object"]["pointer"]["file"].endswith(".csv"), "pointer to the file")
    true(result["recheck_steps"]["items"], "recheck steps present")
    for s in result["recheck_steps"]["items"]:
        true(s["target"]["pointers"] and s["accept_criterion"], "step executable")
    true(result["cannot_determine"], "cannot_determine present")
    true(os.path.isfile(os.path.join(out, "REPORT.md")), "report written")
    report = open(os.path.join(out, "REPORT.md"), encoding="utf-8").read()
    true("## 3. Anomalies" in report and "Cannot determine" in report, "report sections")


@test
def test_end_to_end_metrics(ctx):
    result, out, work = _run(ctx, "metrics", FX.metrics_case)
    items = result["anomalies"]["items"]
    cells = [a for a in items if a["rule_id"] == "R09" and a["object"]["type"] == "cell"]
    true(cells, "cell-level anomaly found")
    true(any(a["object"]["group_keys"].get("split") == "5" and
             a["object"]["group_keys"].get("estimator") == "svm" for a in cells),
         "anomaly bound to the right cell")
    top = result["possible_causes"]["items"][0]
    eq(top["id"], "H10", "computational configuration ranks first for a split table")
    true(any(a["rule_id"] == "R13" for a in items), "replication gap recorded")


@test
def test_end_to_end_workbook(ctx):
    result, out, work = _run(ctx, "wb", FX.workbook_case)
    items = result["anomalies"]["items"]
    true(any(a["rule_id"] == "R14" for a in items), "cross-sheet conflict found")
    conflict = [a for a in items if a["rule_id"] == "R14"][0]
    true("X03" in json.dumps(conflict["object"]), "conflict bound to the offending entity")
    true(any(a["rule_id"] == "R14"
             and (a["observed"] or {}).get("factor_is_round_decimal_power") for a in items),
         "cross-source factor of a round decimal power found")
    true(result["possible_causes"]["items"], "candidates ranked")
    eq(result["possible_causes"]["items"][0]["id"], "H04", "unit/gain cause ranks first")


@test
def test_end_to_end_mat(ctx):
    result, out, work = _run(ctx, "mat", FX.mat_case)
    eq(len(result["input_identity"]["tables"]), 1, "mat table read")
    items = result["anomalies"]["items"]
    true(any(a["rule_id"] == "R11" for a in items), "single-point spike found")
    true(any("not declared" in (a.get("deviation") or {}).get("unit", "")
             or "not declared" in json.dumps(result["quantitative_summary"]["items"])
             for a in items), "undeclared unit stated explicitly")


@test
def test_edge_shapes(ctx):
    for kind in ("empty_file", "header_only", "no_case", "all_missing_column",
                 "bom_semicolon_thousands", "unicode_minus_ambiguous_comma",
                 "unsupported_binary", "single_replicate_levels", "no_numeric",
                 "duplicate_block", "time_reversal", "unit_conflict", "json_records",
                 "contract_text", "contract_unknown_fields", "saturation_below_threshold",
                 "inline_data", "clean_control"):
        root = ctx.sub("edge-" + kind)
        FX.edge_case(root, kind)
        out = os.path.join(ctx.dir, "edge-%s-out" % kind)
        work = os.path.join(ctx.dir, "edge-%s-work" % kind)
        result, _log = I.analyze(root, work, out, cfg=CFG)
        true(result.get("case_id"), "%s: case_id present" % kind)
        true(result.get("status", {}).get("state") in ("complete", "partial"),
             "%s: status is complete/partial, not an error" % kind)
        for field in ("quantitative_summary", "trend_analysis", "anomalies",
                      "possible_causes", "recheck_steps", "next_experiments",
                      "experimental_plan", "evidence_and_risks", "confirmations",
                      "cannot_determine", "sources", "uncertainty"):
            true(field in result, "%s: %s present" % (kind, field))
        true(os.path.isfile(os.path.join(out, "result.json")), "%s: result written" % kind)


@test
def test_edge_specific_expectations(ctx):
    root = ctx.sub("e-binary")
    FX.edge_case(root, "unsupported_binary")
    result, _l = I.analyze(root, os.path.join(ctx.dir, "eb-w"), os.path.join(ctx.dir, "eb-o"), cfg=CFG)
    true(any("legacy.xls" in c["question"] or "legacy.xls" in str(c["missing_evidence"])
             for c in result["cannot_determine"]), "unreadable file named in cannot_determine")
    true(any(s["template"] == "C-export" for s in result["recheck_steps"]["items"]),
         "re-export step built")

    root2 = ctx.sub("e-contract")
    FX.edge_case(root2, "contract_unknown_fields")
    res2, _l = I.analyze(root2, os.path.join(ctx.dir, "ec-w"), os.path.join(ctx.dir, "ec-o"), cfg=CFG)
    eq(res2["status"]["state"], "partial", "unmapped contract field forces partial")
    true(any("quantum_flux_estimate" in r for r in res2["status"]["reasons"]),
         "unmapped field named in the reason")

    root3 = ctx.sub("e-clean")
    FX.edge_case(root3, "clean_control")
    res3, _l = I.analyze(root3, os.path.join(ctx.dir, "ecl-w"), os.path.join(ctx.dir, "ecl-o"), cfg=CFG)
    eq([a["rule_id"] for a in res3["anomalies"]["items"]], [],
       "clean control produces no findings")
    true(res3["anomalies"]["no_anomaly_statement"], "no-anomaly statement present")
    true(any("free of anomalies" in c["question"] for c in res3["cannot_determine"]),
         "no-anomaly result is not presented as proof of normality")

    root4 = ctx.sub("e-norep")
    FX.edge_case(root4, "single_replicate_levels")
    res4, _l = I.analyze(root4, os.path.join(ctx.dir, "en-w"), os.path.join(ctx.dir, "en-o"), cfg=CFG)
    true(any(a["rule_id"] == "R13" for a in res4["anomalies"]["items"]), "n=1 replication flagged")
    true(any("real difference" in c["question"] for c in res4["cannot_determine"]),
         "unresolvable level difference in cannot_determine")


@test
def test_determinism(ctx):
    root = ctx.sub("det")
    FX.curve_case(root, n_sweeps=40)
    outs = []
    for i in range(2):
        out = os.path.join(ctx.dir, "det-out-%d" % i)
        I.analyze(root, os.path.join(ctx.dir, "det-work-%d" % i), out, cfg=CFG)
        outs.append(out)
    for name in ("result.json", "interpretation_log.json", "REPORT.md"):
        a = IO.sha256_file(os.path.join(outs[0], name))
        b = IO.sha256_file(os.path.join(outs[1], name))
        eq(a, b, "%s is byte-identical across runs" % name)


@test
def test_validate_passes_and_detects_faults(ctx):
    root = ctx.sub("val")
    FX.metrics_case(root)
    out = os.path.join(ctx.dir, "val-out")
    work = os.path.join(ctx.dir, "val-work")
    I.analyze(root, work, out, cfg=CFG)
    report = I.validate(root, work, out, check_determinism=True,
                        output_second=os.path.join(ctx.dir, "val-second"))
    eq(report["valid"], True, "validate accepts a real result")
    eq(report["problems"], [], "no problems")
    eq(report["determinism"]["all_identical"], True, "determinism verified")
    # a stripped result must be rejected with attribution
    stripped = json.loads(open(os.path.join(out, "result.json"), encoding="utf-8").read())
    stripped["anomalies"]["items"][0].pop("threshold")
    bad = os.path.join(ctx.dir, "bad-out")
    os.makedirs(bad, exist_ok=True)
    FX.write_json(os.path.join(bad, "result.json"), stripped)
    rep2 = I.validate(root, work, bad)
    eq(rep2["valid"], False, "missing threshold rejected")
    true(any(p["failing_check"] == "anomaly_threshold_stated" for p in rep2["problems"]),
         "rejection attributed to the failing check")


@test
def test_thresholds_doc_matches_config():
    doc = I.parse_thresholds_doc(os.path.join(PKG, "references", "thresholds.md"))
    true(doc, "threshold table parsed from the published doc")
    values = dict(I._walk_cfg_values(CFG))
    missing = [k for k in values if k.startswith(("anomaly.", "trend.", "causes.",
                                                  "digits.", "recheck.")) and k not in doc]
    eq(missing, [], "every enforced constant is published")
    for key, doc_val in doc.items():
        if key in values and isinstance(doc_val, float):
            close(float(values[key]), doc_val, tol=1e-12, msg="published value for %s" % key)


@test
def test_precheck_is_fast(ctx):
    import time
    start = time.time()
    ok = I.main(["precheck"])
    elapsed = time.time() - start
    eq(ok, 0, "precheck passes on the shipped package")
    true(elapsed < 1.0, "precheck under one second (%.3fs)" % elapsed)


# --------------------------------------------------------------------------- #
# runner
# --------------------------------------------------------------------------- #

def main(argv):
    pattern = None
    if "-k" in argv:
        pattern = argv[argv.index("-k") + 1]
    selected = [t for t in TESTS if not pattern or pattern in t.__name__]
    passed, failed = 0, []
    for fn in selected:
        ctx = Ctx()
        try:
            if fn.__code__.co_argcount:
                fn(ctx)
            else:
                fn()
            passed += 1
            print("  ok   %s" % fn.__name__)
        except AssertionError as exc:
            failed.append((fn.__name__, str(exc)))
            print("  FAIL %s: %s" % (fn.__name__, exc))
        except Exception as exc:  # a crash is a failure, not a skip
            import traceback
            failed.append((fn.__name__, "%s: %s" % (type(exc).__name__, exc)))
            print("  ERROR %s: %s" % (fn.__name__, exc))
            traceback.print_exc()
        finally:
            ctx.close()
    print("")
    print("%d/%d tests passed" % (passed, len(selected)))
    if failed:
        print("self_test: FAIL")
        for name, msg in failed:
            print("  - %s: %s" % (name, msg))
        return 1
    print("self_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
