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
        # Deterministic exported figure bytes: the PDF/SVG must not embed a wall-clock timestamp.
        figure_artifacts = ["figure.png", "figure.pdf", "figure.svg"]
        fig_diffs = [x for x in figure_artifacts if not (out / x).exists() or not (out2 / x).exists() or sha(out / x) != sha(out2 / x)]
        add("deterministic_exported_figure_bytes", proc2.returncode == 0 and not fig_diffs, {"different": fig_diffs, "second_returncode": proc2.returncode})
        # Exported-asset accessibility metadata and embedded fonts for publication review.
        svg_text = (out / "figure.svg").read_text(encoding="utf-8") if (out / "figure.svg").exists() else ""
        add("svg_accessibility_metadata", all(t in svg_text for t in ('role="img"', "<title>", "<desc>")), {"role": 'role="img"' in svg_text, "title": "<title>" in svg_text, "desc": "<desc>" in svg_text})
        pdf_bytes = (out / "figure.pdf").read_bytes() if (out / "figure.pdf").exists() else b""
        embedded = any(m in pdf_bytes for m in (b"/FontFile2", b"/FontFile3", b"/FontFile"))
        add("pdf_font_program_embedded", embedded, "FontFile stream present" if embedded else "missing")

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
        add("declared_error_and_significance", displayed == "mean_sd" and len(pairwise) == 1 and "p_holm" in pairwise[0], {"error_bar": displayed, "comparisons": pairwise})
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
