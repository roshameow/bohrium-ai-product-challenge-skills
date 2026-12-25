#!/usr/bin/env python3
"""run_tests.py — run the package's own test suite and summarise (exit 0/1).

Runs:
  1. scripts/self_test.py            (end-to-end behaviour on generated PNG/table fixtures)
  2. scripts/precheck.py             (install diagnostic)
  3. tests/validate_package.py       (hygiene + MANIFEST)
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
STEPS = [
    ("self_test", [sys.executable, str(ROOT / "scripts" / "self_test.py")]),
    ("precheck", [sys.executable, str(ROOT / "scripts" / "precheck.py")]),
    ("validate_package", [sys.executable, str(ROOT / "tests" / "validate_package.py")]),
]


def main() -> int:
    ok = True
    for name, cmd in STEPS:
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT), timeout=300)
        out = (proc.stdout or "")
        tail = [ln for ln in out.splitlines() if ln.startswith(("SELF_TEST", "PRECHECK", "validate_package"))]
        summary = tail[-1] if tail else f"no summary (rc={proc.returncode})"
        good = proc.returncode == 0 and any(summary.startswith(p) for p in
                                            ("SELF_TEST PASS", "PRECHECK PASS", "validate_package: PASS"))
        print(f"[run_tests] {name}: {summary} -> {'OK' if good else 'FAIL'}")
        if not good:
            ok = False
            print((proc.stdout or "")[-2000:])
            print((proc.stderr or "")[-1000:])
    print(f"[run_tests] overall: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
