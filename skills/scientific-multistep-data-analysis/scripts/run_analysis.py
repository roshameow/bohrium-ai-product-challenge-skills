#!/usr/bin/env python3
"""CLI entry point for the offline multi-step scientific data analysis skill.

Examples
--------
python3 scripts/run_analysis.py --input /input --task /input/task.md --out /app/output
python3 scripts/run_analysis.py --input data.csv --target strength --group class --out result_dir
python3 scripts/run_analysis.py --input database.sqlite --sql "SELECT * FROM t" --out out
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Keep the installed Skill directory free of bytecode cache files.
sys.dont_write_bytecode = True

# Allow direct execution from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sda_orchestrate import run_pipeline  # noqa: E402
from sda_utils import SKILL_VERSION  # noqa: E402


def build_parser():
    p = argparse.ArgumentParser(
        prog="run_analysis.py",
        description="Deterministic, offline multi-step scientific data analysis "
                    "(CSV/TSV/JSON/JSONL/XLSX/SQLite -> cleaning -> statistics -> SVG -> report).",
    )
    p.add_argument("--input", action="append", default=None,
                   help="Input file, directory, or case.json. Repeatable. Defaults to /input if present.")
    p.add_argument("--task", default=None, help="Task markdown/json text for intent hints. Defaults to /input/task.md.")
    p.add_argument("--out", default=None, help="Output directory. Defaults to /app/output when /app exists, else ./output.")
    p.add_argument("--config", default=None, help="JSON config with optional keys: group, target, missing_policy, outlier_policy, roles, dedupe, knn_k, regression, classify.")
    p.add_argument("--dictionary", default=None, help="Data dictionary JSON/CSV path or inline JSON object in config.")
    p.add_argument("--group", default=None, help="Grouping column override.")
    p.add_argument("--target", default=None, help="Target/response column override.")
    p.add_argument("--roles", action="append", default=None,
                   help="Column role override as column=role (repeatable), e.g. --roles class=categorical.")
    p.add_argument("--missing-policy", dest="missing_policy", default=None,
                   choices=["preserve_flag", "drop_rows", "median", "mean", "mode",
                            "impute_median", "impute_mean", "impute_mode"],
                   help="Missing-value rule (default preserve_flag: no silent imputation).")
    p.add_argument("--outlier-policy", dest="outlier_policy", default=None,
                   choices=["flag", "remove"], help="Outlier rule (default flag: keep rows, report sensitivity).")
    p.add_argument("--dedupe", dest="dedupe", action="store_true", default=None,
                   help="Enable exact duplicate removal (default enabled).")
    p.add_argument("--no-dedupe", dest="dedupe", action="store_false",
                   help="Disable duplicate removal.")
    p.add_argument("--regression", action="store_true", help="Force OLS regression when a numeric target is available.")
    p.add_argument("--classify", action="store_true", help="Force k-NN baseline when a categorical target is available.")
    p.add_argument("--knn-k", dest="knn_k", type=int, default=None, help="k for k-NN (default 5).")
    p.add_argument("--seed", type=int, default=None, help="Reserved deterministic seed override (splits use fixed seed in v1.0.0).")
    p.add_argument("--sql", dest="sql_queries", action="append", default=None,
                   help="Read-only SQL query to run against SQLite inputs (repeatable; first is attempted).")
    p.add_argument("--case-id", dest="case_id", default=None, help="Case identifier override.")
    p.add_argument("--case-file", dest="case_file", default=None,
                   help="Optional case.json path (same as passing it via --input).")
    p.add_argument("--timestamp", default=None,
                   help="Fixed UTC timestamp for reproducible outputs; SOURCE_DATE_EPOCH is also honoured.")
    p.add_argument("--wall-clock", action="store_true", help="Use current UTC wall-clock time instead of the reproducible default.")
    p.add_argument("--strict", action="store_true", help="Return exit code 2 when status is partial.")
    p.add_argument("--version", action="version", version=f"%(prog)s {SKILL_VERSION}")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "case_file", None):
        args.input = (args.input or []) + [args.case_file]
    args.input = args.input or None
    code, result = run_pipeline(args)
    try:
        print(f"status={result.get('status')} case_id={result.get('case_id')} "
              f"out={Path(args.out).resolve() if args.out else 'default'}")
        for a in result.get("anomalies", []):
            if a.get("severity") in {"error", "warning"}:
                print(f"  [{a.get('severity')}] {a.get('type')}: {a.get('message')}")
    except Exception:
        pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())
