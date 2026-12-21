#!/usr/bin/env python3
"""Self-tests for the offline multi-step scientific data analysis skill.

All fixtures are synthetic and generated deterministically in temporary
directories. Run with:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_DIR / "scripts"
ENTRY = SCRIPTS / "run_analysis.py"
sys.path.insert(0, str(SCRIPTS))

import sda_stats as st  # noqa: E402
import sda_io as sio  # noqa: E402


def run_cli(args, timeout=180):
    cmd = [sys.executable, str(ENTRY)] + [str(a) for a in args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return proc


def write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for r in rows:
            w.writerow(r)


def make_synthetic(seed=42, n=120):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        g = "A" if i % 2 == 0 else "B"
        x = rng.gauss(10, 2) + (2.0 if g == "B" else 0.0)
        y = 2.5 * x + rng.gauss(0, 3)
        z = rng.gauss(50, 5)
        rows.append([i + 1, g, round(x, 4), round(y, 4), round(z, 4)])
    rows[3][2] = ""
    rows[7][3] = "NA"
    rows[9][4] = "bad"
    rows.append(list(rows[0]))
    rows[11][4] = 999.0
    return rows


class StatisticsReferenceTests(unittest.TestCase):
    def test_distribution_reference_values(self):
        self.assertAlmostEqual(st.norm_sf(1.959963984540054), 0.025, places=8)
        self.assertAlmostEqual(st.t_sf_two(2.228138852, 10), 0.05, places=6)
        self.assertAlmostEqual(st.t_ppf(0.975, 10), 2.228138852, places=5)
        self.assertAlmostEqual(st.f_sf(3.354131, 2, 27), 0.05, places=5)
        self.assertAlmostEqual(st.chi2_sf(3.8414588, 1), 0.05, places=6)
        self.assertAlmostEqual(st.chi2_sf(5.9914645, 2), 0.05, places=6)

    def test_descriptive_and_tests(self):
        d = st.describe([1, 2, 3, 4, 5])
        self.assertEqual(d["n"], 5)
        self.assertAlmostEqual(d["mean"], 3.0)
        self.assertAlmostEqual(d["median"], 3.0)
        self.assertAlmostEqual(d["q1"], 2.0)
        self.assertAlmostEqual(d["q3"], 4.0)
        self.assertAlmostEqual(d["sd"], math.sqrt(2.5), places=8)
        anova = st.one_way_anova([[1, 2, 3], [4, 5, 6], [7, 8, 9]])
        self.assertAlmostEqual(anova["statistic"], 27.0, places=8)
        self.assertAlmostEqual(anova["ss_between"], 54.0, places=8)
        self.assertAlmostEqual(anova["ss_within"], 6.0, places=8)
        self.assertAlmostEqual(anova["eta_squared"], 0.9, places=8)
        mw = st.mann_whitney_u([1, 2, 3], [4, 5, 6])
        self.assertAlmostEqual(mw["p_value"], 0.1, places=8)
        self.assertEqual(mw["statistic"], 0.0)
        kw = st.kruskal_wallis([[1, 2, 3], [4, 5, 6], [7, 8, 9]])
        self.assertAlmostEqual(kw["statistic"], 7.2, places=8)
        self.assertAlmostEqual(kw["p_value"], math.exp(-7.2 / 2), places=6)

    def test_chi_square_hand_calculation(self):
        res = st.chi_square_independence([[10, 20], [30, 40]])
        expected_chi2 = (10 - 12) ** 2 / 12 + (20 - 18) ** 2 / 18 + (30 - 28) ** 2 / 28 + (40 - 42) ** 2 / 42
        self.assertAlmostEqual(res["statistic"], expected_chi2, places=8)
        self.assertEqual(res["df"], 1)
        self.assertAlmostEqual(res["n"], 100)

    def test_pearson_spearman_and_holm(self):
        x = [1, 2, 3, 4, 5]
        y = [2, 4, 6, 8, 10]
        p = st.pearson(x, y)
        self.assertAlmostEqual(p["r"], 1.0, places=8)
        s = st.spearman(x, y)
        self.assertAlmostEqual(s["rho"], 1.0, places=8)
        adj = st.holm_bonferroni([0.01, 0.04, 0.03])
        self.assertEqual(adj, [0.03, 0.06, 0.06])
        adj2 = st.holm_bonferroni([None, 0.02])
        self.assertEqual(adj2, [None, 0.02])

    def test_ols_closed_form_single_and_two_predictors(self):
        xs = [1, 2, 3, 4, 5]
        ys = [3.0, 5.1, 6.9, 9.2, 10.8]
        res = st.ols_regression(["x"], [[v] for v in xs], ys)
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        slope = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sum((a - mx) ** 2 for a in xs)
        intercept = my - slope * mx
        self.assertAlmostEqual(res["coefficients"][0]["coefficient"], slope, places=8)
        self.assertAlmostEqual(res["intercept"]["coefficient"], intercept, places=8)
        self.assertGreater(res["coefficients"][0]["std_error"], 0)
        self.assertAlmostEqual(res["intercept"]["std_error"],
                               math.sqrt(res["sse"] / (len(xs) - 2) * (
                                   1 / len(xs) + mx * mx / sum((a - mx) ** 2 for a in xs))), places=8)
        # Orthogonal predictors with known coefficients and nonzero residual noise
        rng = random.Random(3)
        X1 = [-1, -1, 1, 1, -1, -1, 1, 1, -1, 1]
        X2 = [-1, 1, -1, 1, 1, -1, 1, -1, -1, 1]
        y2 = [3 + 2 * a - 1 * b + rng.gauss(0, 0.4) for a, b in zip(X1, X2)]
        res2 = st.ols_regression(["x1", "x2"], [[a, b] for a, b in zip(X1, X2)], y2)
        coef = {c["predictor"]: c["coefficient"] for c in res2["coefficients"]}
        self.assertAlmostEqual(coef["x1"], 2.0, delta=0.3)
        self.assertAlmostEqual(coef["x2"], -1.0, delta=0.3)
        self.assertAlmostEqual(res2["intercept"]["coefficient"], 3.0, delta=0.3)
        self.assertEqual(res2["n_predictors"], 2)
        self.assertEqual(len(res2["predictions"]), len(y2))
        self.assertTrue(all(v is not None for v in res2["vif"].values()))

    def test_jarque_bera_and_welch(self):
        jb = st.jarque_bera(list(range(1, 21)))
        self.assertIsNotNone(jb["statistic"])
        self.assertTrue(0 <= jb["p_value"] <= 1)
        self.assertIsNone(st.jarque_bera([1, 2, 3])["p_value"])
        w = st.welch_t([1, 2, 3, 4], [5, 6, 7, 8])
        self.assertLess(w["p_value"], 0.05)
        # mean(x)-mean(y) = -4, so both CI bounds are negative
        self.assertLess(w["ci95_high"], 0)
        self.assertLess(w["ci95_low"], w["ci95_high"])
        const = st.welch_t([1, 1, 1], [1, 1, 1])
        self.assertIsNone(const["statistic"])

    def test_knn_deterministic(self):
        rng = random.Random(11)
        X, y = [], []
        for _ in range(60):
            c = rng.choice(["c1", "c2", "c3"])
            center = {"c1": 0.0, "c2": 5.0, "c3": 10.0}[c]
            X.append([rng.gauss(center, 0.4), rng.gauss(center * 0.5, 0.3)])
            y.append(c)
        a = st.knn_classify(["f1", "f2"], X, y, k=5)
        b = st.knn_classify(["f1", "f2"], X, y, k=5)
        self.assertEqual(a, b)
        self.assertEqual(a["status"], "ok")
        self.assertGreater(a["accuracy"], 0.6)
        self.assertEqual(sum(sum(row) for row in a["confusion_matrix"]["matrix"]), a["n_test"])


class PipelineIntegrationTests(unittest.TestCase):
    def test_end_to_end_cleaning_stats_figures_report_and_reproduce(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inp = base / "input"
            inp.mkdir()
            rows = make_synthetic()
            write_csv(inp / "data.csv", ["id", "group", "x", "y", "z"], rows)
            (inp / "task.md").write_text(
                "Compare x and y between group A and B, inspect correlations, and predict y from x and z. "
                "Handle missing values and duplicate records and plot distributions.\n", encoding="utf-8")
            (inp / "dictionary.json").write_text(json.dumps({
                "columns": {
                    "x": {"description": "measurement x", "unit": "mg", "role": "numeric"},
                    "y": {"description": "response y", "role": "numeric"},
                    "group": {"role": "categorical", "description": "experimental arm"},
                }
            }), encoding="utf-8")
            out1 = base / "out1"
            proc = run_cli(["--input", inp, "--task", inp / "task.md", "--out", out1,
                            "--timestamp", "2026-01-01T00:00:00Z"])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            result = json.loads((out1 / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["schema_version"], "1.0")
            self.assertIn("main_results", result)
            self.assertTrue(result["case_id"])
            self.assertTrue(result["input_id"])
            # Cleaning audit trail
            rules = {r["id"]: r for r in result["rules"]}
            self.assertEqual(rules["R2"]["changed_rows"], 1)
            self.assertEqual(rules["R3"]["changed_cells"], 1)
            self.assertEqual(result["main_results"]["shape"]["raw_rows"], 121)
            self.assertEqual(result["main_results"]["shape"]["cleaned_rows"], 120)
            self.assertEqual(result["main_results"]["selected_columns"]["group_column"], "group")
            self.assertIn("y", result["main_results"]["selected_columns"]["target_column"])
            # Descriptives recompute from cleaned CSV
            with open(out1 / "cleaned_data.csv", encoding="utf-8") as _fh:
                cleaned_rows = list(csv.DictReader(_fh))
            self.assertEqual(len(cleaned_rows), 120)
            xvals = [float(r["x"]) for r in cleaned_rows if r["x"] != ""]
            self.assertAlmostEqual(result["main_results"]["descriptive"]["x"]["mean"],
                                   sum(xvals) / len(xvals), places=6)
            # Group inference and regression
            gc = result["main_results"]["group_comparisons"]
            self.assertEqual(gc["group_column"], "group")
            self.assertIn("x", gc["by_numeric"])
            self.assertTrue(gc["by_numeric"]["x"]["selected_p_value"] < 0.05)
            reg = result["main_results"]["regression"]
            self.assertEqual(reg["status"], "ok")
            self.assertEqual(reg["target"], "y")
            self.assertGreater(reg["r_squared"], 0.65)
            coef = {c["predictor"]: c["coefficient"] for c in reg["coefficients"]}
            self.assertAlmostEqual(coef["x"], 2.5, delta=0.4)
            corr = result["main_results"]["correlations"]
            self.assertEqual(corr["status"], "ok")
            top = corr["pairs_ranked"][0]
            self.assertEqual({top["x"], top["y"]}, {"x", "y"})
            self.assertGreater(top["pearson_r"], 0.8)
            # Figures: valid SVG with metadata, no empty placeholders
            self.assertGreaterEqual(len(result["figures"]), 5)
            for fig in result["figures"]:
                p = out1 / fig["path"]
                self.assertTrue(p.exists(), fig["path"])
                ET.parse(p)
                text = p.read_text(encoding="utf-8")
                self.assertIn("<metadata>", text)
                self.assertIn("<desc>", text)
            # Report contains key numbers from result
            report = (out1 / "report.md").read_text(encoding="utf-8")
            self.assertIn("**ok**", report)
            self.assertIn(str(result["main_results"]["descriptive"]["x"]["mean"])[:6], report)
            self.assertIn("清洗规则", report)
            self.assertIn("异常", report)
            self.assertIn("复现", report)
            # Self-checks stored in result
            self.assertTrue(all(c["status"] == "pass" for c in result["checks"]),
                            [(c["name"], c["status"], c["detail"]) for c in result["checks"]])
            # Artifact hashes match files
            for art in result["evidence"]["artifacts"]:
                p = out1 / art["path"]
                self.assertTrue(p.exists())
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), art["sha256"])
            # Reproduce script: independent check and rerun comparison
            chk = subprocess.run([sys.executable, str(out1 / "reproduce.py"), "--check"],
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            rerun = subprocess.run([sys.executable, str(out1 / "reproduce.py"), "--rerun"],
                                   capture_output=True, text=True, timeout=180)
            self.assertEqual(rerun.returncode, 0, rerun.stdout + rerun.stderr)
            # Determinism: second direct run produces identical canonical result
            out2 = base / "out2"
            proc2 = run_cli(["--input", inp, "--task", inp / "task.md", "--out", out2,
                             "--timestamp", "2026-01-01T00:00:00Z"])
            self.assertEqual(proc2.returncode, 0)
            r2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result, r2)
            for fig in result["figures"]:
                self.assertEqual((out1 / fig["path"]).read_bytes(), (out2 / fig["path"]).read_bytes())
            # Tamper detection in reproduce --check
            original = (out1 / "cleaned_data.csv").read_text(encoding="utf-8")
            tampered = original.replace("\n1,A,", "\n1,A,", 1)
            lines = original.splitlines()
            # Change first x value in data row 1 by +50
            parts = lines[1].split(",")
            parts[2] = str(float(parts[2]) + 50.0)
            lines[1] = ",".join(parts)
            (out1 / "cleaned_data.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            bad = subprocess.run([sys.executable, str(out1 / "reproduce.py"), "--check"],
                                 capture_output=True, text=True, timeout=60)
            self.assertNotEqual(bad.returncode, 0)
            (out1 / "cleaned_data.csv").write_text(original, encoding="utf-8")

    def test_cleaning_policies_and_role_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rows = make_synthetic(n=60)
            write_csv(base / "data.csv", ["id", "group", "x", "y", "z"], rows)
            # median imputation + outlier removal config
            out = base / "out_impute"
            proc = run_cli(["--input", base / "data.csv", "--out", out,
                            "--missing-policy", "median", "--outlier-policy", "remove",
                            "--group", "group", "--target", "y"])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["main_results"]["cleaning"]["missing_policy"], "median")
            self.assertEqual(res["main_results"]["cleaning"]["outlier_policy"], "remove")
            rules = {r["id"]: r for r in res["rules"]}
            self.assertGreater(rules["R4"].get("changed_rows", 0), 0)
            self.assertLess(res["main_results"]["shape"]["cleaned_rows"],
                            res["main_results"]["shape"]["raw_rows"])
            # No missing cells remain after median/mode imputation
            with open(out / "cleaned_data.csv", encoding="utf-8") as _fh:
                cleaned = list(csv.DictReader(_fh))
            self.assertTrue(all(all(v != "" for v in r.values()) for r in cleaned))
            # drop rows policy
            out2 = base / "out_drop"
            proc2 = run_cli(["--input", base / "data.csv", "--out", out2,
                             "--missing-policy", "drop_rows", "--group", "group"])
            self.assertEqual(proc2.returncode, 0)
            res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
            self.assertLess(res2["main_results"]["shape"]["cleaned_rows"], 60)
            # role override: group forced numeric should not crash
            out3 = base / "out_roles"
            proc3 = run_cli(["--input", base / "data.csv", "--out", out3,
                             "--roles", "group=numeric", "--no-dedupe"])
            self.assertEqual(proc3.returncode, 0)
            res3 = json.loads((out3 / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res3["main_results"]["cleaning"]["duplicates_removed"], 0)
            self.assertEqual(res3["main_results"]["selected_columns"]["group_column"], None)

    def test_output_contract_and_inline_case_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            case = {
                "case_id": "synthetic-contract-001",
                "description": "Analyze this inline table and report missing values.",
                "output_contract": {
                    "fields": ["case_id", "status", "analysis_result", "quality_evidence",
                               "anomaly_notes", "unmapped_custom_field"]
                },
                "data": [
                    {"id": i, "kind": "a" if i % 2 else "b", "val": i * 1.5 + (i % 3),
                     "extra": "NA" if i == 4 else None}
                    for i in range(1, 25)
                ],
            }
            (base / "case.json").write_text(json.dumps(case), encoding="utf-8")
            out = base / "out"
            proc = run_cli(["--input", base / "case.json", "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["case_id"], "synthetic-contract-001")
            self.assertIn("analysis_result", res)
            self.assertIsNotNone(res["analysis_result"])
            self.assertIn("quality_evidence", res)
            self.assertIn("unmapped_custom_field", res)
            self.assertIsNotNone(res["anomaly_notes"])
            self.assertIsNone(res["unmapped_custom_field"])
            self.assertTrue(any(a["type"] == "contract_field_not_mapped" for a in res["anomalies"]))
            self.assertEqual(res["output_contract"]["fields"][0], "case_id")
            self.assertGreater(res["main_results"]["shape"]["raw_rows"], 20)

    def test_task_variants_without_intent_keywords(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Simple descriptive-only request should still clean and describe, not fabricate tests
            rows = [[1, "low", 10.0, 2.1], [2, "low", 11.0, 2.3], [3, "high", 20.0, 5.0],
                    [4, "high", 21.0, 5.2], [5, "mid", 15.0, 3.2]]
            write_csv(base / "d.csv", ["id", "level", "score", "rate"], rows)
            out = base / "out"
            proc = run_cli(["--input", base / "d.csv", "--out", out, "--group", "level"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "ok")
            gc = res["main_results"]["group_comparisons"]
            self.assertEqual(gc["group_column"], "level")
            # 3 groups with n=1/2/2 -> some tests skipped for insufficient n? deterministic no crash
            self.assertIn("score", gc["by_numeric"])
            self.assertIsNone(res["main_results"]["regression"])


class InputRobustnessTests(unittest.TestCase):
    def test_mixed_good_and_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inp = base / "input"
            inp.mkdir()
            write_csv(inp / "good.csv", ["x", "y", "cat"],
                      [[i, i * 2 + (i % 2), "a" if i % 2 else "b"] for i in range(1, 16)])
            (inp / "empty.csv").write_bytes(b"")
            (inp / "header_only.csv").write_text("a,b\n", encoding="utf-8")
            (inp / "broken.json").write_text("{bad json", encoding="utf-8")
            (inp / "latin.csv").write_bytes("name,val\ncafé,1\n".encode("latin-1"))
            (inp / "messy.csv").write_text(
                "a,a,const,cat\n1,2,5,x\n3,4,5,y\n5,,5,x\nbad,7,5,z,EXTRA\n", encoding="utf-8")
            out = base / "out"
            proc = run_cli(["--input", inp, "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "partial")
            anomaly_types = {a["type"] for a in res["anomalies"]}
            self.assertIn("load_error", anomaly_types)
            self.assertIn("empty_input", anomaly_types)
            self.assertIn("empty_table", anomaly_types)
            self.assertIn("encoding_fallback", anomaly_types)
            self.assertIn("duplicate_header", anomaly_types)
            self.assertIn("ragged_rows", anomaly_types)
            # A usable dataset is still analysed and output written
            self.assertTrue(res["main_results"])
            self.assertTrue((out / "report.md").exists())
            # No fabricated stats for failed inputs
            self.assertTrue(any(s.get("status") == "load_error" for s in res["evidence"]["sources"]))

    def test_missing_input_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            proc = run_cli(["--input", Path(tmp) / "does_not_exist.csv", "--out", out])
            self.assertEqual(proc.returncode, 2)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "failed")
            self.assertTrue(any(a["type"] == "input_missing" for a in res["anomalies"]))
            self.assertFalse((out / "figures").exists())
            self.assertIn("failed", (out / "report.md").read_text(encoding="utf-8"))

    def test_all_missing_and_single_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            write_csv(base / "all_missing.csv", ["a", "b"], [["", "NA"], ["", "na"], ["", "none"]])
            out = base / "out1"
            proc = run_cli(["--input", base / "all_missing.csv", "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            # Columns remain text (all missing); no crash, no fabricated numeric stats
            self.assertIn(res["status"], {"ok", "partial"})
            self.assertEqual(res["main_results"]["shape"]["raw_rows"], 3)
            write_csv(base / "one.csv", ["x", "y"], [["1", "2"]])
            out2 = base / "out2"
            proc2 = run_cli(["--input", base / "one.csv", "--out", out2])
            self.assertEqual(proc2.returncode, 0)
            res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res2["main_results"]["shape"]["raw_rows"], 1)
            self.assertEqual(res2["main_results"]["descriptive"]["x"]["n"], 1)

    def test_dictionary_and_case_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inp = base / "in"
            inp.mkdir()
            write_csv(inp / "d.csv", ["Arm", "Outcome"], [
                ["ctl", 1.0], ["ctl", 2.0], ["ctl", 3.0], ["trt", 4.0], ["trt", 5.0], ["trt", 6.0]])
            (inp / "codebook.csv").write_text(
                "name,description,unit,role\nArm,treatment arm,,categorical\nOutcome,measured outcome,kg,numeric\n",
                encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({
                "case_id": "dict-case",
                "data_dictionary": "codebook.csv",
                "hints": {"target": "Outcome", "group": "Arm"}
            }), encoding="utf-8")
            out = base / "out"
            proc = run_cli(["--input", inp / "case.json", "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["case_id"], "dict-case")
            self.assertEqual(res["main_results"]["selected_columns"]["group_column"], "Arm")
            self.assertEqual(res["main_results"]["selected_columns"]["target_column"], "Outcome")
            desc = res["main_results"]["descriptive"]
            self.assertEqual(desc["Outcome"]["unit"], "kg")
            self.assertEqual(desc["Outcome"]["dictionary_description"], "measured outcome")
            mapping = res["datasets"][0]["dictionary_mapping"]
            self.assertTrue(all(m["matched"] for m in mapping if m["column"]))


class SqliteTests(unittest.TestCase):
    def _make_db(self, path):
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE obs (id INTEGER PRIMARY KEY, grp_id INTEGER, x REAL, y REAL, note TEXT)")
        conn.execute("CREATE TABLE grp (grp_id INTEGER PRIMARY KEY, grp_name TEXT, site TEXT)")
        conn.execute("INSERT INTO grp VALUES (1,'alpha','north'),(2,'beta','south')")
        rng = random.Random(5)
        for i in range(1, 41):
            gid = 1 if i % 2 else 2
            x = rng.gauss(10 + gid, 1.5)
            y = 2 * x + rng.gauss(0, 1.0)
            conn.execute("INSERT INTO obs VALUES (?,?,?,?,?)",
                         (i, gid, None if i == 6 else x, y, "n" + str(i)))
        conn.commit()
        conn.close()

    def test_readonly_join_and_case_sql(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db = base / "demo.sqlite"
            self._make_db(db)
            before = hashlib.sha256(db.read_bytes()).hexdigest()
            (base / "task.md").write_text(
                "Analyze measurements by group and report correlations.\n"
                "```sql\nSELECT o.id, g.grp_name, o.x, o.y FROM obs o LEFT JOIN grp g ON o.grp_id=g.grp_id ORDER BY o.id\n```\n",
                encoding="utf-8")
            out = base / "out"
            proc = run_cli(["--input", db, "--task", base / "task.md", "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "ok")
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(), before)
            self.assertEqual(res["main_results"]["shape"]["raw_rows"], 40)
            self.assertEqual(res["main_results"]["selected_columns"]["group_column"], "grp_name")
            self.assertTrue(res["evidence"]["sources"][0]["sha256"] == before)
            src = res["datasets"][0]["source"]
            self.assertEqual(src.get("sql", {}).get("error"), None)
            self.assertIn("SELECT", src.get("sql", {}).get("query", ""))

    def test_sql_write_blocked_and_fallback_to_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db = base / "demo.sqlite"
            self._make_db(db)
            before = hashlib.sha256(db.read_bytes()).hexdigest()
            (base / "task.md").write_text(
                "Analyze by group.\n```sql\nDELETE FROM obs\n```\n", encoding="utf-8")
            out = base / "out"
            proc = run_cli(["--input", db, "--task", base / "task.md", "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(), before)
            self.assertEqual(res["status"], "partial")
            self.assertTrue(any(a["type"] == "sql_query_failed" for a in res["anomalies"]))
            # Fallback automatic table profiling + lookup join still produced data
            src = res["datasets"][0]["source"]
            self.assertEqual(src.get("format"), "sqlite")
            self.assertIn("grp_name", res["main_results"]["shape"]["analysis_columns"])
            self.assertTrue(src.get("joins"))
            self.assertEqual(src["joins"][0]["rows_before"], 40)
            self.assertEqual(src["joins"][0]["rows_after"], 40)

    def test_direct_readonly_sql_rejects_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "d.sqlite"
            self._make_db(db)
            before = hashlib.sha256(db.read_bytes()).hexdigest()
            cols, rows, err = sio.run_readonly_sql(db, "SELECT COUNT(*) AS n FROM obs")
            self.assertIsNone(err)
            self.assertEqual(rows[0]["n"], 40)
            for sql in ["DELETE FROM obs", "DROP TABLE obs", "UPDATE obs SET x=0", "INSERT INTO grp VALUES (3,'x','y')"]:
                cols, rows, err = sio.run_readonly_sql(db, sql)
                self.assertIsNotNone(err, sql)
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(), before)


class MultiDatasetTests(unittest.TestCase):
    def test_same_schema_parts_concatenated_with_source_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inp = base / "in"
            inp.mkdir()
            write_csv(inp / "part1.csv", ["id", "v"], [[1, 1.0], [2, 2.0]])
            write_csv(inp / "part2.csv", ["id", "v"], [[3, 3.0], [4, 4.0]])
            out = base / "out"
            proc = run_cli(["--input", inp, "--out", out])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(res["main_results"]["shape"]["raw_rows"], 4)
            self.assertTrue(any(a["type"] == "same_schema_concatenated" for a in res["anomalies"]))
            self.assertIn("__source_dataset__", res["main_results"]["shape"]["analysis_columns"])


if __name__ == "__main__":
    unittest.main()
