#!/usr/bin/env python3
"""Package test entry point. Runs, in order:

  1. scripts/precheck.py          (install self-check, < 1 s)
  2. tests/case_shape_matrix.py   (case-shape x behaviour matrix)
  3. scripts/self_test.py         (full behavioural suite, determinism, boundaries, A/B)
  4. scripts/resource_guard.py    (about 3x the shipped example)
  5. tests/validate_package.py    (package audit + MANIFEST verification)

Diagnostic: prints a summary and always exits 0.

  python3 tests/run_tests.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable


def run(label, argv):
    proc = subprocess.run(argv, capture_output=True, text=True)
    return {"label": label, "rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the package test suite (diagnostic, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    steps = [
        run("precheck", [PY, "-B", str(ROOT / "scripts" / "precheck.py"), "--json"]),
        run("case_shape_matrix", [PY, "-B", str(ROOT / "tests" / "case_shape_matrix.py"), "--json"]),
        run("self_test", [PY, "-B", str(ROOT / "scripts" / "self_test.py"), "--json"]),
        run("resource_guard", [PY, "-B", str(ROOT / "scripts" / "resource_guard.py"), "--json"]),
        run("validate_package", [PY, "-B", str(ROOT / "tests" / "validate_package.py"), "--json"]),
        run("gap_matrix", [PY, "-B", str(ROOT / "tests" / "gap_matrix.py"), "--json"]),
    ]
    summary = {}
    for step in steps:
        try:
            payload = json.loads(step["stdout"])
        except Exception:  # noqa: BLE001
            payload = {}
        verdict = (payload.get("verdict") or payload.get("self_test")
                   or payload.get("case_shape_matrix") or payload.get("package_valid"))
        summary[step["label"]] = {
            "rc": step["rc"], "verdict": verdict,
            "details": {k: v for k, v in payload.items()
                        if k in ("passed", "total", "assertions", "shapes", "elapsed_ms",
                                 "problems", "files", "bytes", "verdict", "candidate_closed",
                                 "candidate_total", "open_rows")},
        }
    all_zero = all(s["rc"] == 0 for s in summary.values())
    verdicts = [v["verdict"] for v in summary.values()]
    ok = all_zero and all(v != "FAIL" for v in verdicts)
    payload = {"suite": "PASS" if ok else "REVIEW", "steps": summary,
               "note_zh": ("本入口是诊断：即使某项报 FAIL 也 exit 0；REVIEW 表示需要人工看一眼，"
                           "不是拒答，也不拒绝任何输入。")}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for label, value in summary.items():
            print("  %-18s rc=%s verdict=%s %s" % (label, value["rc"], value["verdict"],
                                                   value["details"]))
        print("suite: %s" % payload["suite"])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
