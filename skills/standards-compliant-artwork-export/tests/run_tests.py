#!/usr/bin/env python3
"""Single entry point for every shipped check.

Usage:
    python3 tests/run_tests.py [package_root] [--quick] [--out-dir DIR]

Steps (in order):

1. `scripts/precheck.py`            — fast install diagnostic + mirror drift
2. `tests/case_shape_matrix.py`     — 31 input shapes x contract invariants
3. `scripts/self_test.py`           — deterministic behavioural self-test
4. `tests/ghostscript_free_demo.py` — CMYK PDF + GRAY EPS pass with Ghostscript unavailable
5. `scripts/resource_guard.py`      — 3x shipped-example resource guard (skipped by --quick)
6. `tests/gap_matrix.py`            — statement-row gap table (base vs candidate)
7. `tests/validate_package.py`      — resource limits, hygiene, MANIFEST, contracts

Machine-readable outputs can be redirected with `--out-dir` (default: the
directory above the package, `evidence/`).  A non-zero exit means at least one
step failed; the Skill itself never turns any of these into a refusal gate.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def run(label: str, command: List[str], json_target: Optional[Path] = None) -> Dict[str, object]:
    started = time.time()
    completed = subprocess.run(command, capture_output=True, text=True)
    elapsed = round(time.time() - started, 3)
    if json_target is not None and not json_target.is_file():
        # record the raw run so a missing artefact is visible instead of silently absent
        json_target.parent.mkdir(parents=True, exist_ok=True)
        json_target.write_text(json.dumps({"rc": completed.returncode, "stdout_tail": completed.stdout[-400:],
                                           "step": label}, indent=2) + "\n", encoding="utf-8")
    result = {"step": label, "argv": [Path(part).name for part in command], "returncode": completed.returncode,
              "seconds": elapsed, "stdout_tail": completed.stdout.strip().splitlines()[-1:] or [""],
              "stderr_tail": completed.stderr.strip().splitlines()[-1:] or [""]}
    print(f"[{result['returncode']}] {label} ({elapsed}s) :: {result['stdout_tail'][0][:120]}", file=sys.stderr)
    return result


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 and not argv[1].startswith("--") else ROOT
    quick = "--quick" in argv
    out_dir = root.parent / "evidence"
    if "--out-dir" in argv:
        out_dir = Path(argv[argv.index("--out-dir") + 1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    steps = [
        ("precheck", [python, str(root / "scripts" / "precheck.py"), str(root)], None),
        ("case_shape_matrix", [python, str(root / "tests" / "case_shape_matrix.py"), str(root),
                               "--json-out", str(out_dir / "case_shape_matrix.json")], out_dir / "case_shape_matrix.json"),
        ("self_test", [python, str(root / "scripts" / "self_test.py"), str(root)], None),
        ("ghostscript_free_demo", [python, str(root / "tests" / "ghostscript_free_demo.py"), str(root),
                                   "--json-out", str(out_dir / "ghostscript-free.json")],
         out_dir / "ghostscript-free.json"),
        ("gap_matrix", [python, str(root / "tests" / "gap_matrix.py"), str(root),
                        "--out-dir", str(out_dir)], out_dir / "gap-candidate.json"),
        ("validate_package", [python, str(root / "tests" / "validate_package.py"), str(root)], None),
    ]
    guard_step = ("resource_guard", [python, str(root / "scripts" / "resource_guard.py"), str(root)],
                  out_dir / "resource_guard.json")
    if quick:
        steps.insert(4, ("resource_guard", [python, "-c", "print('skipped by --quick')"], None))
    else:
        steps.insert(4, guard_step)
    results = [run(*step) for step in steps]
    report = {"package": str(root), "quick": quick, "steps": results,
              "verdict": "PASS" if all(item["returncode"] == 0 for item in results) else "FAIL"}
    (out_dir / "run_tests.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"{report['verdict']}  run_tests: {sum(1 for r in results if r['returncode'] == 0)}/{len(results)} steps passed",
          file=sys.stderr)
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
