#!/usr/bin/env python3
"""Reproducible package validation on a synthetic, non-organizer fixture."""
from __future__ import annotations
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "scripts" / "viz_pipeline.py"
FIXTURE = ROOT / "tests" / "fixture"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    checks = []
    def add(name, passed, detail): checks.append({"check": name, "pass": bool(passed), "detail": detail})
    try:
        compile(PIPELINE.read_text(encoding="utf-8"), str(PIPELINE), "exec")
        add("python_compile", True, str(PIPELINE.relative_to(ROOT)))
    except Exception as e:
        add("python_compile", False, str(e))
    with tempfile.TemporaryDirectory(prefix="viz-skill-validation-") as td:
        out = Path(td) / "output"
        cmd = [sys.executable, str(PIPELINE), "run", "--input-dir", str(FIXTURE), "--case", str(FIXTURE / "case.json"), "--task", str(FIXTURE / "task.md"), "--spec", str(FIXTURE / "spec.json"), "--output", str(out)]
        proc = subprocess.run(cmd, text=True, capture_output=True)
        try:
            observed = json.loads(proc.stdout.strip().splitlines()[-1])
            observed.pop("output", None)
        except Exception:
            observed = {"stdout_tail": proc.stdout[-1000:]}
        add("pipeline_exit", proc.returncode == 0, {"returncode": proc.returncode, "observed": observed, "stderr": proc.stderr[-1000:]})
        expected = ["figure.png", "figure.pdf", "figure.svg", "cleaned_data.csv", "data_profile.json", "figure_data.csv", "figure_caption.txt", "statistics.json", "visual_mapping.json", "source_manifest.json", "quality_report.json", "result.json", "reproduce.py", "plot_spec.json"]
        missing = [x for x in expected if not (out / x).exists()]
        add("artifact_set", not missing, {"missing": missing})
        if (out / "result.json").exists():
            result = json.loads((out / "result.json").read_text(encoding="utf-8"))
            add("case_id_preserved", result.get("case_id") == "self-test-synthetic-001", result.get("case_id"))
            add("contract_fields_preserved", all(k in result for k in ("analysis_result", "quality_and_reproduction_evidence", "exceptions")), sorted(result))
            add("honest_quality_status", result.get("status") == "success" and json.loads((out / "quality_report.json").read_text())["all_pass"], result.get("status"))
        if (out / "data_profile.json").exists():
            p = json.loads((out / "data_profile.json").read_text())
            add("missing_detected", p["raw_profile"]["columns"]["response_percent"]["missing"] == 1, p["raw_profile"]["columns"]["response_percent"]["missing"])
            add("duplicate_detected_and_retained", p["raw_profile"]["exact_duplicate_rows"] == 1 and p["change_record"]["duplicates_dropped"] == 0, p["change_record"])
        if (out / "figure_data.csv").exists():
            lines = (out / "figure_data.csv").read_text(encoding="utf-8").splitlines()
            add("plotted_value_ledger_nonempty", len(lines) > 10, {"rows_including_header": len(lines)})
        # Determinism of text evidence: rerun and compare stable scientific outputs, excluding timestamps and binary metadata.
        out2 = Path(td) / "output2"
        cmd[-1] = str(out2)
        proc2 = subprocess.run(cmd, text=True, capture_output=True)
        stable = ["cleaned_data.csv", "figure_data.csv", "statistics.json", "visual_mapping.json", "figure_caption.txt", "plot_spec.json"]
        diffs = [x for x in stable if not (out / x).exists() or not (out2 / x).exists() or sha(out / x) != sha(out2 / x)]
        add("deterministic_scientific_evidence", proc2.returncode == 0 and not diffs, {"different": diffs, "second_returncode": proc2.returncode})

        # Exercise the database path used by organizer cases. The database is generated
        # only in the temporary validation directory and is not part of the text package.
        sql_in = Path(td) / "sqlite-input"
        sql_in.mkdir()
        db = sql_in / "fixture.sqlite"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE measurements (sample_id TEXT, treatment TEXT, dose_mg REAL, response_percent REAL, measurement_day TEXT)")
        with (FIXTURE / "data.csv").open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                response = None if row["response_percent"].lower() == "na" else float(row["response_percent"])
                con.execute("INSERT INTO measurements VALUES (?, ?, ?, ?, ?)", (row["sample_id"], row["treatment"], float(row["dose_mg"]), response, row["measurement_day"]))
        con.commit(); con.close()
        (sql_in / "case.json").write_text((FIXTURE / "case.json").read_text(encoding="utf-8"), encoding="utf-8")
        (sql_in / "task.md").write_text("Query the SQLite database and render the supplied scientific comparison.\n", encoding="utf-8")
        sql_spec = json.loads((FIXTURE / "spec.json").read_text(encoding="utf-8"))
        sql_spec["source"] = {"path": "fixture.sqlite", "query": "SELECT sample_id, treatment, dose_mg, response_percent, measurement_day FROM measurements ORDER BY rowid"}
        sql_spec["panels"][1]["error_bar"] = "mean_sd"
        sql_spec["panels"][1]["significance"] = {"pairs": [["Control", "High"]], "show_ns": True}
        sql_spec_path = sql_in / "spec.json"
        sql_spec_path.write_text(json.dumps(sql_spec), encoding="utf-8")
        sql_out = Path(td) / "sqlite-output"
        sql_cmd = [sys.executable, str(PIPELINE), "run", "--input-dir", str(sql_in), "--case", str(sql_in / "case.json"), "--task", str(sql_in / "task.md"), "--spec", str(sql_spec_path), "--output", str(sql_out)]
        sql_proc = subprocess.run(sql_cmd, text=True, capture_output=True)
        manifest = json.loads((sql_out / "source_manifest.json").read_text()) if (sql_out / "source_manifest.json").exists() else {}
        add("sqlite_read_only_query", sql_proc.returncode == 0 and str(manifest.get("query", "")).upper().startswith("SELECT") and (sql_out / "figure.png").exists(), {"returncode": sql_proc.returncode, "query": manifest.get("query"), "stderr": sql_proc.stderr[-1000:]})
        sql_stats = json.loads((sql_out / "statistics.json").read_text()) if (sql_out / "statistics.json").exists() else {}
        pairwise = sql_stats.get("B", {}).get("pairwise_significance", {}).get("comparisons", [])
        displayed = sql_stats.get("B", {}).get("group_summaries", {}).get("Control", {}).get("displayed_error_bar", {}).get("type")
        add("declared_error_and_significance", displayed == "mean_sd" and len(pairwise) == 1 and "p_holm" in pairwise[0] and pairwise[0].get("n_a", 0) >= 2 and pairwise[0].get("n_b", 0) >= 2, {"error_bar": displayed, "comparisons": pairwise})
        add("no_automatic_omnibus_test", not any(isinstance(v, dict) and "omnibus_one_way_anova" in v for v in sql_stats.values()), sorted(sql_stats))

        # Numeric low-cardinality class labels must be treated as groups rather than PCA
        # measurements, without recognizing a particular benchmark dataset by name.
        multi_in = Path(td) / "multivariable-input"
        multi_in.mkdir()
        with (multi_in / "measurements.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["sample_id", "class"] + [f"feature_{i}" for i in range(1, 9)])
            for i in range(178):
                cls = i % 3 + 1
                values = [round((i + 1) * (j + 2) % 37 + cls * 0.7 + j * 0.13, 5) for j in range(8)]
                w.writerow([f"S{i+1:03d}", cls] + values)
        (multi_in / "case.json").write_text(json.dumps({"case_id": "synthetic-multivariable-178", "output_contract": {"required": ["analysis_result", "custom_contract_field"]}}), encoding="utf-8")
        (multi_in / "task.md").write_text("Explore the multivariable structure by class and preserve an auditable mark ledger.\n", encoding="utf-8")
        multi_out = Path(td) / "multivariable-output"
        multi_cmd = [sys.executable, str(PIPELINE), "run", "--input-dir", str(multi_in), "--case", str(multi_in / "case.json"), "--task", str(multi_in / "task.md"), "--output", str(multi_out)]
        multi_proc = subprocess.run(multi_cmd, text=True, capture_output=True)
        multi_spec = json.loads((multi_out / "plot_spec.json").read_text()) if (multi_out / "plot_spec.json").exists() else {}
        multi_result = json.loads((multi_out / "result.json").read_text()) if (multi_out / "result.json").exists() else {}
        multi_panels = multi_spec.get("panels", [])
        add("fallback_multivariable_plot_choice", multi_proc.returncode == 0 and [p.get("type") for p in multi_panels] == ["pca", "correlation"] and multi_panels[0].get("group") == "class" and "class" not in multi_panels[0].get("columns", []), {"returncode": multi_proc.returncode, "panels": multi_panels, "stderr": multi_proc.stderr[-1000:]})
        add("arbitrary_contract_field_preserved", "custom_contract_field" in multi_result and multi_result.get("case_id") == "synthetic-multivariable-178", sorted(multi_result))

        # Exercise Unicode column resolution, datetime ordering, and >8 categorical groups.
        unicode_in = Path(td) / "unicode-input"
        unicode_in.mkdir()
        with (unicode_in / "时间序列.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["日期", "组别", "响应值"])
            for g in range(12):
                for day in range(4):
                    w.writerow([f"2026-01-{day+1:02d}", f"组{g+1:02d}", 10 + g * 0.5 + day])
        (unicode_in / "case.json").write_text(json.dumps({"case_id": "synthetic-unicode-datetime"}, ensure_ascii=False), encoding="utf-8")
        (unicode_in / "task.md").write_text("按日期展示各组别的响应值趋势，并比较十二个组别。\n", encoding="utf-8")
        unicode_spec = {"missing_policy": "complete_cases_per_panel", "duplicate_policy": "keep", "outlier_policy": "keep", "export": {"width_mm": 180, "height_mm": 90, "dpi": 300, "formats": ["png", "pdf", "svg"]}, "panels": [{"type": "line", "label": "A", "x": "日期", "y": "响应值", "group": "组别", "x_label": "日期", "y_label": "响应值"}, {"type": "grouped_distribution", "label": "B", "y": "响应值", "group": "组别", "x_label": "组别", "y_label": "响应值", "error_bar": "mean_se"}]}
        (unicode_in / "spec.json").write_text(json.dumps(unicode_spec, ensure_ascii=False), encoding="utf-8")
        unicode_out = Path(td) / "unicode-output"
        unicode_cmd = [sys.executable, str(PIPELINE), "run", "--input-dir", str(unicode_in), "--case", str(unicode_in / "case.json"), "--task", str(unicode_in / "task.md"), "--spec", str(unicode_in / "spec.json"), "--output", str(unicode_out)]
        unicode_proc = subprocess.run(unicode_cmd, text=True, capture_output=True)
        unicode_mapping = json.loads((unicode_out / "visual_mapping.json").read_text()) if (unicode_out / "visual_mapping.json").exists() else {}
        enc = unicode_mapping.get("group_encoding", {}).get("A", [])
        add("unicode_datetime_and_many_groups", unicode_proc.returncode == 0 and len(enc) == 12 and len({(x.get("color"), x.get("marker")) for x in enc}) == 12, {"returncode": unicode_proc.returncode, "encodings": enc, "stderr": unicode_proc.stderr[-1000:]})

        # A read-only SQLite URI plus SQL validation must reject a mutating CTE and leave
        # the database unchanged.
        bad_spec = dict(sql_spec)
        bad_spec["source"] = {"path": "fixture.sqlite", "query": "WITH doomed AS (SELECT * FROM measurements) DELETE FROM measurements"}
        bad_spec_path = sql_in / "bad-spec.json"
        bad_spec_path.write_text(json.dumps(bad_spec), encoding="utf-8")
        bad_out = Path(td) / "sqlite-bad-output"
        bad_cmd = [sys.executable, str(PIPELINE), "run", "--input-dir", str(sql_in), "--case", str(sql_in / "case.json"), "--task", str(sql_in / "task.md"), "--spec", str(bad_spec_path), "--output", str(bad_out)]
        con = sqlite3.connect(db); rows_before_bad = con.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]; con.close()
        bad_proc = subprocess.run(bad_cmd, text=True, capture_output=True)
        con = sqlite3.connect(db); rows_after = con.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]; con.close()
        bad_result = json.loads((bad_out / "result.json").read_text()) if (bad_out / "result.json").exists() else {}
        error_tail = bad_proc.stderr.strip().splitlines()[-1] if bad_proc.stderr.strip() else ""
        add("sqlite_mutation_rejected", bad_proc.returncode != 0 and rows_after == rows_before_bad and bad_result.get("status") == "failed", {"returncode": bad_proc.returncode, "rows_before": rows_before_bad, "rows_after": rows_after, "result": bad_result, "error_tail": error_tail})
    package_files = [p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    non_text = []
    utf8_errors = []
    for p in package_files:
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            non_text.append(str(p.relative_to(ROOT)))
        except Exception as e:
            utf8_errors.append({"path": str(p.relative_to(ROOT)), "error": str(e)})
    add("package_limits", len(package_files) <= 50 and sum(p.stat().st_size for p in package_files) <= 2_000_000 and max([p.stat().st_size for p in package_files] or [0]) <= 500_000, {"files": len(package_files), "bytes": sum(p.stat().st_size for p in package_files), "max_file_bytes": max([p.stat().st_size for p in package_files] or [0])})
    add("text_only_utf8", not non_text and not utf8_errors, {"non_text": non_text, "errors": utf8_errors})
    add("no_symlinks", not any(p.is_symlink() for p in ROOT.rglob("*")), True)
    report = {"validation_scope": "synthetic fixture only; no organizer cases or benchmark scores", "all_pass": all(c["pass"] for c in checks), "checks": checks}
    dest = ROOT / "validation" / "validation_report.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_pass"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
