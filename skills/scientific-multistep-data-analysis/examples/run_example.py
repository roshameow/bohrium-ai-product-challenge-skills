#!/usr/bin/env python3
"""Run the bundled synthetic example into a temporary or given directory.

This is an interface demonstration only; values come from synthetic data and
are not results for any official case.
"""
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
ENTRY = SKILL / "scripts" / "run_analysis.py"


def main(out=None):
    if out is None:
        tmp = tempfile.TemporaryDirectory(prefix="sdal_example_")
        out_dir = Path(tmp.name)
    else:
        out_dir = Path(out)
    cmd = [
        sys.executable, str(ENTRY),
        "--input", str(HERE / "input.csv"),
        "--task", str(HERE / "task.md"),
        "--dictionary", str(HERE / "dictionary.json"),
        "--out", str(out_dir),
        "--timestamp", "2026-01-01T00:00:00Z",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    m = result["main_results"]
    print(json.dumps({
        "status": result["status"],
        "case_id": result["case_id"],
        "shape": m["shape"],
        "selected_columns": {
            "group": m["selected_columns"]["group_column"],
            "target": m["selected_columns"]["target_column"],
        },
        "cleaning_rules": [
            {"id": r["id"], "rows_before": r.get("rows_before"),
             "rows_after": r.get("rows_after"), "changed_rows": r.get("changed_rows")}
            for r in result["rules"]
        ],
        "figures": [f["path"] for f in result["figures"]],
        "checks_all_pass": all(c["status"] == "pass" for c in result["checks"]),
        "out_dir": str(out_dir),
    }, ensure_ascii=False, indent=2))
    if out is None:
        tmp.cleanup()
    return 0


if __name__ == "__main__":
    out_arg = sys.argv[1] if len(sys.argv) > 1 else None
    raise SystemExit(main(out_arg))
