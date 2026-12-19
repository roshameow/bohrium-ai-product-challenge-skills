#!/usr/bin/env python3
"""Package test entry point (diagnostic, exit 0). Runs, in order:

  1. scripts/precheck.py            (install self-check, < 1 s)
  2. tests/case_shape_matrix.py     (23 case shapes × invariants and expected outcomes)
  3. scripts/self_test.py           (behaviour suite: examples, determinism, boundaries, A/B)
  4. scripts/resource_guard.py      (about 3× the shipped example)
  5. tests/gap_matrix.py            (statement-row closure, base vs candidate)
  6. tests/validate_package.py      (package audit + MANIFEST verification)

Prints a summary and always exits 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable


def run(label: str, argv: list) -> dict:
    proc = subprocess.run(argv, capture_output=True, text=True)
    return {"label": label, "rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the package test suite (diagnostic, exit 0).")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    steps = [
        run("precheck", [PY, "-B", str(ROOT / "scripts" / "precheck.py"), "--json"]),
        run("case_shape_matrix", [PY, "-B", str(ROOT / "tests" / "case_shape_matrix.py"), "--json"]),
        run("self_test", [PY, "-B", str(ROOT / "scripts" / "self_test.py"), "--json"]),
        run("resource_guard", [PY, "-B", str(ROOT / "scripts" / "resource_guard.py"), "--json"]),
        run("gap_matrix", [PY, "-B", str(ROOT / "tests" / "gap_matrix.py"), "--json"]),
        run("validate_package", [PY, "-B", str(ROOT / "tests" / "validate_package.py"), "--json"]),
    ]
    summary, failures = {}, []
    for step in steps:
        try:
            payload = json.loads(step["stdout"])
        except Exception:                                # noqa: BLE001
            payload = {}
        verdict = (payload.get("verdict") or payload.get("self_test") or payload.get("gap_matrix")
                   or payload.get("case_shape_matrix")
                   or ("PASS" if payload.get("package_valid") else None)
                   or ("PASS" if payload.get("pass") else None))
        if step["rc"] != 0:
            failures.append(f"{step['label']}: exit {step['rc']}")
        if isinstance(verdict, str) and verdict not in ("PASS",):
            failures.append(f"{step['label']}: verdict {verdict}")
        summary[step["label"]] = {
            "rc": step["rc"], "verdict": verdict,
            "details": {key: payload.get(key) for key in
                        ("passed", "total", "pass", "package_valid", "files", "total_bytes",
                        "candidate_closed", "candidate_open", "candidate_rows",
                         "shapes", "checks", "failures", "problems", "problems_count")
                        if key in payload},
        }
    payload_out = {"run_tests": "PASS" if not failures else "FAIL", "steps": summary,
                   "failures": failures}
    if args.json:
        print(json.dumps(payload_out, ensure_ascii=False, indent=2))
    else:
        print(f"{payload_out['run_tests']}")
        for label, row in summary.items():
            print(f"  {label}: rc={row['rc']} verdict={row['verdict']} {row['details']}")
        for failure in failures:
            print(f"  FAIL {failure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
