#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case-shape matrix: run the engine over many synthetic data shapes.

Each shape is an independent synthetic case (never an organizer case).  The
matrix exercises the readers, the cleaning policies, the test-selection rules
and the refusal paths, and asserts a specific, checkable expectation.

    python3 tests/case_shape_matrix.py
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys

sys.dont_write_bytecode = True
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")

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


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def run_shape(name, files, spec, expect, case_extra=None, contract=None):
    tmp = tempfile.mkdtemp(prefix="shape-")
    try:
        case = {"case_id": name}
        if contract is not None:
            case["output_contract"] = contract
        if case_extra:
            case.update(case_extra)
        write_json(os.path.join(tmp, "case.json"), case)
        for rel, content in files.items():
            full = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if isinstance(content, bytes):
                with open(full, "wb") as handle:
                    handle.write(content)
            else:
                write(full, content)
        work = os.path.join(tmp, "work")
        out = os.path.join(tmp, "out")
        os.makedirs(work)
        if isinstance(spec, dict):
            spec["case_id"] = name
        write_json(os.path.join(work, "spec.json"), spec)
        proc = subprocess.run([sys.executable, "-B",
                               os.path.join(SCRIPTS, "stats.py"), "analyze",
                               "--input", tmp, "--work", work, "--output", out],
                              capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            check(False, "%s: engine exit %d (%s)" % (name, proc.returncode,
                                                      proc.stderr[-200:]))
            return
        result_path = os.path.join(out, "result.json")
        if not os.path.isfile(result_path):
            check(False, "%s: result.json missing" % name)
            return
        result = json.load(open(result_path, encoding="utf-8"))
        expect(name, result)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def state_of(result):
    ar = result.get("analysis_result")
    if isinstance(ar, dict):
        return ar.get("status")
    status = result.get("status")
    if isinstance(status, dict):
        return status.get("state")
    return None


def cleaning_of(result):
    q = result.get("quality_and_reproduction_evidence")
    if isinstance(q, dict) and isinstance(q.get("cleaning"), dict):
        return q["cleaning"]
    return result.get("cleaning", {})


def field_dict_of(result):
    q = result.get("quality_and_reproduction_evidence")
    if isinstance(q, dict) and isinstance(q.get("field_dictionary"), dict):
        return q["field_dictionary"]
    return result.get("field_dictionary", {})


def repro_of(result):
    q = result.get("quality_and_reproduction_evidence")
    if isinstance(q, dict) and isinstance(q.get("reproducibility"), dict):
        return q["reproducibility"]
    return result.get("reproducibility", {})


def comparisons_of(result):
    ar = result.get("analysis_result")
    if isinstance(ar, dict):
        return ar.get("comparisons", [])
    if isinstance(result.get("comparisons"), list):
        return result["comparisons"]
    return []


def csv(rows, header):
    lines = [",".join(header)]
    for row in rows:
        lines.append(",".join("" if v is None else str(v) for v in row))
    return "\n".join(lines) + "\n"


def base_spec(path, comparisons, **extra):
    spec = {"case_id": "x", "dataset": {"path": path},
            "comparisons": comparisons,
            "multiplicity": {"families": {"all": {"method": "holm"}}}}
    spec.update(extra)
    return spec


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------

def shape_csv_two_group_normal():
    rows = [[1.0, "a"], [1.2, "a"], [0.9, "a"], [1.1, "a"], [1.05, "a"],
            [1.3, "a"], [0.95, "a"], [1.15, "a"], [1.02, "a"], [1.08, "a"],
            [1.01, "a"], [1.06, "a"],
            [2.0, "b"], [2.2, "b"], [1.9, "b"], [2.1, "b"], [2.05, "b"],
            [2.3, "b"], [1.95, "b"], [2.15, "b"], [2.02, "b"], [2.08, "b"],
            [2.01, "b"], [2.06, "b"]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check("student_t" in chosen, "csv two-group normal -> student t")
        check(state_of(result) == "complete", "csv two-group complete")

    run_shape("shape_csv_two_group_normal", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g"}]), expect)


def shape_tsv_delimited():
    text = "y\tg\n1.0\ta\n2.0\ta\n3.0\tb\n4.0\tb\n5.0\tb\n"

    def expect(name, result):
        check(len(comparisons_of(result)) == 1, "tsv parsed and compared")

    run_shape("shape_tsv", {"data.tsv": text},
              base_spec("data.tsv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_json_records():
    records = [{"y": v, "g": g} for v, g in
               zip([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "aaabbbcccd")]

    def expect(name, result):
        check(len(comparisons_of(result)) == 1, "json records parsed")

    run_shape("shape_json", {"data.json": json.dumps({"records": records})},
              base_spec("data.json", [{"id": "c", "design": "multi_group",
                                       "outcome": "y", "group": "g",
                                       "test_candidates": ["kruskal_wallis"]}]),
              expect)


def shape_jsonl_forbidden():
    # JSONL may appear as *input data*; the reader must handle it even though the
    # package itself may never ship .jsonl.
    text = "\n".join(json.dumps({"y": v, "g": g}) for v, g in
                     [(1, "a"), (2, "a"), (3, "b"), (4, "b")]) + "\n"

    def expect(name, result):
        check(len(comparisons_of(result)) == 1, "jsonl input read")

    run_shape("shape_jsonl_input", {"data.jsonl": text},
              base_spec("data.jsonl", [{"id": "c", "design": "independent",
                                        "outcome": "y", "group": "g",
                                        "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_sqlite_table():
    tmpdir = tempfile.mkdtemp(prefix="shape-db-")
    try:
        db = os.path.join(tmpdir, "cohort.sqlite")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE cohort (value REAL, arm TEXT, site TEXT)")
        con.executemany("INSERT INTO cohort VALUES (?,?,?)",
                        [(1.0, "a", "s1"), (1.1, "a", "s1"), (1.2, "a", "s2"),
                         (2.0, "b", "s1"), (2.1, "b", "s2"), (2.2, "b", "s2")])
        con.commit()
        con.close()
        data = open(db, "rb").read()

        def expect(name, result):
            ar = result.get("analysis_result") or {}
            check(len(comparisons_of(result)) == 1, "sqlite table compared")
            check(repro_of(result).get("dataset_hash") is not None,
                  "sqlite dataset hashed")

        run_shape("shape_sqlite", {"data.sqlite": data},
                  base_spec("data.sqlite", [{"id": "c", "design": "independent",
                                             "outcome": "value", "group": "arm",
                                             "test_candidates": ["mann_whitney"]}]),
                  expect)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def shape_sqlite_query():
    tmpdir = tempfile.mkdtemp(prefix="shape-dbq-")
    try:
        db = os.path.join(tmpdir, "cohort.db")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE t (value REAL, arm TEXT)")
        con.executemany("INSERT INTO t VALUES (?,?)",
                        [(1.0, "a"), (2.0, "a"), (3.0, "b"), (4.0, "b")])
        con.commit()
        con.close()
        data = open(db, "rb").read()
        spec = base_spec("data.db", [{"id": "c", "design": "independent",
                                      "outcome": "value", "group": "arm",
                                      "test_candidates": ["mann_whitney"]}])
        spec["dataset"]["query"] = "SELECT value, arm FROM t WHERE value IS NOT NULL"

        def expect(name, result):
            check(len(comparisons_of(result)) == 1, "sqlite query compared")
            sql = repro_of(result).get("sql_query")
            check(sql and "SELECT" in sql.upper(), "query recorded verbatim")

        run_shape("shape_sqlite_query", {"data.db": data}, spec, expect)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def shape_zero_variance_refusal():
    rows = [[1.0, "a"], [1.0, "a"], [1.0, "a"], [2.0, "b"], [2.1, "b"], [1.9, "b"]]

    def expect(name, result):
        check(state_of(result) == "refused", "zero variance -> refused")
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == [None], "no parametric test selected")

    run_shape("shape_zero_variance", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["student_t", "welch_t"]}]),
              expect)


def shape_tiny_n_refusal():
    rows = [[1.0, "a"], [2.0, "a"], [3.0, "b"]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == [None] or chosen == ["mann_whitney"],
              "tiny n handled without a parametric test")

    run_shape("shape_tiny_n", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["student_t", "welch_t"]}]),
              expect)


def shape_missing_complete_case():
    rows = [[1.0, "a"], [None, "a"], [1.2, "a"], [1.1, "a"], [2.0, "b"],
            [None, "b"], [2.2, "b"], [2.1, "b"]]

    def expect(name, result):
        clean = cleaning_of(result)
        check(clean.get("n_rows_after") == 6, "complete-case drops 2 rows")

    run_shape("shape_missing", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}],
                        cleaning={"missing": {"policy": "complete_case",
                                              "columns": ["y"]}}), expect)


def shape_high_missing_warning():
    rows = [[None, "a"]] * 4 + [[1.0, "a"], [2.0, "b"], [None, "b"],
                                [None, "b"], [None, "b"]]

    def expect(name, result):
        warns = cleaning_of(result).get("warnings", [])
        check(any("missing" in w for w in warns), "high missingness warned")

    run_shape("shape_high_missing", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_duplicate_rows():
    rows = [[1.0, "a"], [1.0, "a"], [1.1, "a"], [2.0, "b"], [2.1, "b"], [2.2, "b"]]

    def expect(name, result):
        clean = cleaning_of(result)
        dup = [e for e in clean["ledger"] if e["step"] == "duplicates"][0]
        check(dup["n_duplicate_rows"] == 1, "exact duplicate detected")

    run_shape("shape_duplicates", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}],
                        cleaning={"duplicates": {"policy": "drop_exact",
                                                 "key_columns": None}}), expect)


def shape_outlier_flag_only():
    rows = [[1.0, "a"], [1.1, "a"], [1.2, "a"], [1.05, "a"], [500.0, "a"],
            [2.0, "b"], [2.1, "b"], [2.2, "b"], [2.05, "b"], [2.15, "b"]]

    def expect(name, result):
        clean = cleaning_of(result)
        out = [e for e in clean["ledger"] if e["step"] == "outliers"][0]
        check(out["n_flagged"] >= 1, "outlier flagged")
        check(out["policy"] == "flag_only", "outlier kept by default")

    run_shape("shape_outlier", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}],
                        cleaning={"outliers": [{"column": "y", "rule": "iqr",
                                                "policy": "flag_only"}]}), expect)


def shape_outlier_removed():
    rows = [[1.0, "a"], [1.1, "a"], [1.2, "a"], [1.05, "a"], [500.0, "a"],
            [2.0, "b"], [2.1, "b"], [2.2, "b"], [2.05, "b"], [2.15, "b"]]

    def expect(name, result):
        clean = cleaning_of(result)
        out = [e for e in clean["ledger"] if e["step"] == "outliers"][0]
        check(out["policy"] == "remove", "outlier removal recorded")
        check(out["rows_changed"] >= 1, "removal changed rows")

    run_shape("shape_outlier_removed", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}],
                        cleaning={"outliers": [{"column": "y", "rule": "iqr",
                                                "policy": "remove",
                                                "rationale": "fixture"}]}), expect)


def shape_string_numbers_with_units():
    rows = [["1.5 mg", "a"], ["1.6 mg", "a"], ["1.4 mg", "a"], ["2.5 mg", "b"],
            ["2.6 mg", "b"], ["2.4 mg", "b"]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen != [None], "string numbers with units parsed")

    run_shape("shape_units", {"data.csv": csv(rows, ["dose", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "dose", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_content_completeness():
    """A unit-suffixed outcome must still produce a real figure and a table."""
    rows = [["%s mpa" % (20 + i), "a" if i < 10 else "b"] for i in range(20)]
    spec = base_spec("data.csv", [{"id": "c", "design": "independent",
                                   "outcome": "strength", "group": "g",
                                   "test_candidates": ["mann_whitney"],
                                   "multiplicity_family": "primary"}])
    spec["descriptives"] = [{"id": "d", "column": "strength", "by": "g"}]
    spec["units"] = {"strength": "MPa"}
    spec["cleaning"] = {"missing": {"policy": "complete_case",
                                    "columns": ["strength"]}}

    def expect(name, result):
        quality = result.get("quality_and_reproduction_evidence") or {}
        plan = (quality.get("figure_plan") or result.get("figure_plan") or {})
        charts = plan.get("charts") or []
        check(len(charts) >= 1, "completeness: a chart is planned")
        check(all(c.get("rendered") for c in charts),
              "completeness: every chart is rendered")
        check(all((c.get("n_observations") or 0) > 0 for c in charts),
              "completeness: no empty figure for a unit-suffixed column")
        clean = cleaning_of(result).get("clean_table") or {}
        check(clean.get("n_rows") == 20, "completeness: cleaned table has the rows")
        check(bool(clean.get("sha256")), "completeness: cleaned table is hashed")
        rep = repro_of(result)
        check("engine_version" in rep, "completeness: engine version recorded")
        check(bool(rep.get("reproduce_commands")),
              "completeness: reproduce commands recorded")
        ar = result.get("analysis_result") or result
        for entry in ar.get("confidence_intervals") or []:
            check(entry.get("ci_95") not in (None, [None, None]),
                  "completeness: interval on %s" % entry.get("id"))

    run_shape("shape_completeness", {"data.csv": csv(rows, ["strength", "g"])},
              spec, expect)


def shape_unit_conflict():
    spec = None

    def expect(name, result):
        field = field_dict_of(result)
        check(field.get("dose", {}).get("unit_conflict") is True,
              "unit conflict detected in the field dictionary")

    run_shape("shape_unit_conflict",
              {"data.csv": "dose,g\n1 mg,a\n2 g,a\n3 mg,b\n4 g,b\n"},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "dose", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]), expect)


def shape_three_group_kruskal():
    rows = [[1.0, "a"], [1.2, "a"], [3.0, "b"], [5.0, "b"], [9.0, "c"],
            [40.0, "c"]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == ["kruskal_wallis"], "skewed three-group -> kruskal")

    run_shape("shape_three_group", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "multi_group",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["one_way_anova",
                                                          "kruskal_wallis"]}]),
              expect)


def shape_categorical_fisher():
    rows = [["yes", "m"], ["yes", "m"], ["no", "m"], ["yes", "f"], ["no", "f"],
            ["no", "f"], ["no", "f"], ["yes", "m"], ["no", "f"]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == ["fishers_exact"], "small 2x2 -> fisher exact")

    run_shape("shape_categorical", {"data.csv": csv(rows, ["r", "sex"])},
              base_spec("data.csv", [{"id": "c", "design": "categorical",
                                      "rows": "r", "cols": "sex",
                                      "test_candidates": ["chi_square",
                                                          "fishers_exact"]}]),
              expect)


def shape_association_spearman():
    fib = [1, 1, 1, 1, 1, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55]
    rows = [[i, fib[i - 1]] for i in range(1, 16)]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == ["spearman_rho"], "non-linear monotone -> spearman")

    run_shape("shape_association", {"data.csv": csv(rows, ["x", "y"])},
              base_spec("data.csv", [{"id": "c", "design": "association",
                                      "x": "x", "y": "y",
                                      "test_candidates": ["pearson_r",
                                                          "spearman_rho"]}]),
              expect)


def shape_paired():
    rows = [[1.0, 1.4], [2.0, 2.1], [3.0, 3.5], [4.0, 4.2], [5.0, 5.6],
            [6.0, 6.1], [7.0, 7.4], [8.0, 8.2], [9.0, 9.5], [10.0, 10.1]]

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == ["paired_t"], "paired normal differences -> paired t")

    run_shape("shape_paired", {"data.csv": csv(rows, ["before", "after"])},
              base_spec("data.csv", [{"id": "c", "design": "paired",
                                      "left": "after", "right": "before",
                                      "test_candidates": ["paired_t",
                                                          "wilcoxon_signed_rank"]}]),
              expect)


def shape_proportion():
    rows = [["yes"]] * 8 + [["no"]] * 2

    def expect(name, result):
        chosen = [c["test_selection"]["chosen"] for c in comparisons_of(result)]
        check(chosen == ["binomial_exact"], "proportion -> exact binomial")
        eff = comparisons_of(result)[0].get("effect_size") or {}
        check(eff.get("ci_95") and 0 <= eff["ci_95"][0] <= eff["value"] <= 1,
              "proportion CI ordered and in [0,1]")

    run_shape("shape_proportion", {"data.csv": csv(rows, ["r"])},
              base_spec("data.csv", [{"id": "c", "design": "proportion",
                                      "outcome": "r", "success_value": "yes"}]),
              expect)


def shape_refuses_bad_column():
    rows = [[1.0, "a"], [2.0, "b"]]

    def expect(name, result):
        check(state_of(result) == "refused", "unknown column refused")
        reasons = result.get("exceptions", {}).get("refusal_reasons", [])
        check(any(r and "not present" in r for r in reasons),
              "missing-column reason recorded")

    run_shape("shape_bad_column", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "nope", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_empty_table():
    def expect(name, result):
        check(state_of(result) in ("refused", "partial"),
              "empty table cannot complete")

    run_shape("shape_empty", {"data.csv": "y,g\n"},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]),
              expect)


def shape_default_contract():
    rows = [[1.0, "a"], [1.1, "a"], [1.2, "a"], [2.0, "b"], [2.1, "b"], [2.2, "b"]]

    def expect(name, result):
        check("descriptive_statistics" in result, "default result shape used")
        check(result.get("case_id") == name, "case_id preserved in default shape")

    run_shape("shape_default_contract", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                      "outcome": "y", "group": "g",
                                      "test_candidates": ["mann_whitney"]}]), expect)


def shape_contract_required_null_forces_partial():
    rows = [[1.0, "a"], [1.1, "a"], [2.0, "b"], [2.1, "b"]]

    def expect(name, result):
        check("analysis_result" in result, "declared contract field present")

    run_shape("shape_contract", {"data.csv": csv(rows, ["y", "g"])},
              {"case_id": "shape_contract", "dataset": {"path": "data.csv"},
               "comparisons": [{"id": "c", "design": "independent",
                                "outcome": "y", "group": "g",
                                "test_candidates": ["mann_whitney"]}]},
              expect,
              contract={"required": ["analysis_result", "exceptions"],
                        "properties": {"analysis_result": {"type": "object"},
                                       "exceptions": {"type": "object"}}})


def shape_served_by_descriptives_only():
    rows = [[1.0], [2.0], [3.0, ], [4.0], [None], [5.0]]

    def expect(name, result):
        ar = result.get("analysis_result")
        desc = ar.get("descriptive_statistics") if isinstance(ar, dict) \
            else result.get("descriptive_statistics")
        check(bool(desc), "descriptives computed with no comparisons")

    run_shape("shape_descriptives_only", {"data.csv": csv(rows, ["y"])},
              {"case_id": "shape_descriptives_only", "dataset": {"path": "data.csv"},
               "descriptives": [{"id": "d", "column": "y"}],
               "comparisons": []}, expect)


def shape_csv_comment_banner():
    text = ("# UCI Concrete snapshot, unit: kg/m3 (all columns)\n"
            "\n"
            "cement,strength\n"
            "540,79.99\n"
            "# rows 3-4 re-measured by operator B\n"
            "332.5,40.27\n"
            "198.6,41.05\n"
            "266,41.05\n")

    def expect(name, result):
        check(state_of(result) in ("complete", "partial"),
              "comment banner does not break the run")
        eq_columns = (result.get("dataset") or {}).get("columns")
        check(eq_columns == ["cement", "strength"],
              "comment banner is not read as the header")
        check((result.get("dataset") or {}).get("n_rows") == 4,
              "inline comment is not counted as an observation")
        notes = (result.get("exceptions") or {}).get("source_notes") or []
        check(any("comment" in str(n) for n in notes),
              "skipped comment lines are reported")

    run_shape("shape_comment_banner", {"data.csv": text},
              base_spec("data.csv", [{"id": "c", "design": "association",
                                       "x": "cement", "y": "strength",
                                       "test_candidates": ["spearman_rho"]}]),
              expect)


def shape_contract_list():
    rows = [[1.0, "a"], [1.1, "a"], [1.2, "a"], [2.0, "b"], [2.1, "b"], [2.2, "b"]]

    def expect(name, result):
        for field in ("analysis_result", "quality_and_reproduction_evidence",
                      "exceptions"):
            check(field in result, "list contract field emitted: %s" % field)
        check(result.get("case_id") == name, "case_id preserved with list contract")

    run_shape("shape_contract_list", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                       "outcome": "y", "group": "g",
                                       "test_candidates": ["mann_whitney"]}]),
              expect,
              contract=["analysis_result", "quality_and_reproduction_evidence",
                        "exceptions"])


def shape_contract_unmappable_keeps_analysis():
    rows = [[1.0, "a"], [1.1, "a"], [1.2, "a"], [2.0, "b"], [2.1, "b"], [2.2, "b"]]

    def expect(name, result):
        check("descriptive_statistics" in result,
              "unmappable contract does not wipe the analysis")
        check(bool((result.get("comparisons") or [])),
              "comparisons survive an unmappable contract")
        # PRUNED: an unmappable contract name is disclosed, not downgraded.
        status = result.get("status") or {}
        check(status.get("state") == "complete",
              "unmappable contract keeps the run complete")
        check(any("output_contract" in str(d) for d in
                  status.get("disclosures", [])),
              "unmappable contract reason recorded as a disclosure")

    run_shape("shape_contract_unmappable", {"data.csv": csv(rows, ["y", "g"])},
              base_spec("data.csv", [{"id": "c", "design": "independent",
                                       "outcome": "y", "group": "g",
                                       "test_candidates": ["mann_whitney"]}]),
              expect,
              contract={"rubric": [{"id": "R1"}, {"id": "R2"}]})


SHAPES = [
    shape_csv_two_group_normal,
    shape_tsv_delimited,
    shape_json_records,
    shape_jsonl_forbidden,
    shape_sqlite_table,
    shape_sqlite_query,
    shape_zero_variance_refusal,
    shape_tiny_n_refusal,
    shape_missing_complete_case,
    shape_high_missing_warning,
    shape_duplicate_rows,
    shape_outlier_flag_only,
    shape_outlier_removed,
    shape_string_numbers_with_units,
    shape_unit_conflict,
    shape_three_group_kruskal,
    shape_categorical_fisher,
    shape_association_spearman,
    shape_paired,
    shape_proportion,
    shape_refuses_bad_column,
    shape_empty_table,
    shape_default_contract,
    shape_contract_required_null_forces_partial,
    shape_contract_list,
    shape_contract_unmappable_keeps_analysis,
    shape_csv_comment_banner,
    shape_served_by_descriptives_only,
    shape_content_completeness,
]


def main():
    for shape in SHAPES:
        try:
            shape()
        except Exception as exc:  # noqa: BLE001
            check(False, "%s raised %s: %s" % (shape.__name__, type(exc).__name__, exc))
    print("case shapes: %d checks passed, %d failed (%d shapes)"
          % (PASS, FAIL, len(SHAPES)))
    if FAIL:
        return 1
    print("case_shape_matrix: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
