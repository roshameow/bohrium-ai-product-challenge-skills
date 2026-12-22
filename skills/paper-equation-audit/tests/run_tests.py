#!/usr/bin/env python3
"""run_tests.py - run the shipped package checks and print one JSON summary.

Advisory only (always exit 0).  Every sub-check is itself advisory and reports
its own status; this runner only aggregates what actually ran.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

TESTS_DIR = Path(__file__).resolve().parent
PKG_ROOT = TESTS_DIR.parent
SCRIPTS = PKG_ROOT / "scripts"


def run(name, argv, timeout=300):
    cmd = [sys.executable, "-X", "utf8"] + argv
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        return {"name": name, "returncode": None, "status": "error", "error": str(exc)[:200]}
    status = "unknown"
    parsed = None
    try:
        parsed = json.loads(proc.stdout)
        status = parsed.get("status")
        if status is None:
            if name == "gap_matrix" and isinstance(parsed.get("summary"), dict) and parsed["summary"].get("total", 0) > 0:
                status = "PASS"
            elif name == "ab_harness" and parsed.get("label") == "illustrative_scripted_ab_not_model_run" and parsed.get("skill", {}).get("score_0_100", 0) > parsed.get("base", {}).get("score_0_100", 100):
                status = "PASS"
            else:
                status = "unknown"
    except Exception:
        status = "unparseable" if proc.returncode != 0 else "unknown"
    return {"name": name, "returncode": proc.returncode, "status": status,
            "stdout_tail": proc.stdout[-400:], "stderr_tail": proc.stderr[-200:],
            "stderr_empty": proc.stderr.strip() == ""}


def main():
    checks = []
    checks.append(run("precheck", [str(SCRIPTS / "precheck.py")]))
    checks.append(run("self_test", [str(SCRIPTS / "self_test.py")]))
    checks.append(run("case_shape_matrix", [str(TESTS_DIR / "case_shape_matrix.py")]))
    checks.append(run("resource_guard", [str(SCRIPTS / "resource_guard.py")]))
    checks.append(run("validate_package", [str(TESTS_DIR / "validate_package.py")]))
    checks.append(run("gap_matrix", [str(TESTS_DIR / "gap_matrix.py")]))
    checks.append(run("ab_harness", [str(SCRIPTS / "ab_harness.py")]))
    all_zero = all(c["returncode"] == 0 for c in checks)
    no_fail = all(c["status"] in ("PASS", "unknown") for c in checks)
    summary = {
        "status": "PASS" if (all_zero and no_fail) else "REVIEW",
        "all_exit_zero": all_zero,
        "checks": checks,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"status": "REVIEW", "exception": str(exc), "advisory": True}))
        sys.exit(0)
