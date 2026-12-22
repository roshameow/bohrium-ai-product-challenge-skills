#!/usr/bin/env python3
"""Single entry point that runs the whole verification suite and lands evidence.

Steps, in order:

1. fast install pre-check            scripts/precheck.py
2. shipped examples vs expectations  examples/run_examples.py
3. deterministic self-test           scripts/self_test.py
4. case-shape matrix                 tests/case_shape_matrix.py
5. independent re-measurement        scripts/verify_labels.py  (on one example case)
6. resource guard (about 3x)         scripts/resource_guard.py
7. illustrative same-input A/B       scripts/ab_harness.py
8. statement-row gap table           tests/gap_matrix.py
9. package audit                     tests/validate_package.py

Usage::

    python3 tests/run_tests.py [<package-root>] [--evidence-dir <dir>]

Every step's stdout is stored as JSON under the evidence directory (JSON files
only; never ``.jsonl``).  Exit code 0 always; the summary says which steps were
clear.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the whole verification suite.")
    parser.add_argument("root", nargs="?", default=str(HERE.parent))
    parser.add_argument("--evidence-dir", default=None)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    evidence = Path(args.evidence_dir) if args.evidence_dir else (root.parent.parent / "evidence")
    evidence.mkdir(parents=True, exist_ok=True)
    examples_work = root.parent / "work" / "run_tests-examples"
    steps = [
        ("precheck", [sys.executable, "-X", "utf8", str(root / "scripts" / "precheck.py"), str(root)], "precheck.json"),
        ("examples", [sys.executable, "-X", "utf8", str(root / "examples" / "run_examples.py"), "--pkg", str(root),
                      "--work-dir", str(examples_work)], "examples.json"),
        ("self_test", [sys.executable, "-X", "utf8", str(root / "scripts" / "self_test.py"), str(root)], "self_test.json"),
        ("case_shape_matrix", [sys.executable, "-X", "utf8", str(root / "tests" / "case_shape_matrix.py"), str(root)],
         "case_shape_matrix.json"),
        ("gap_matrix", [sys.executable, "-X", "utf8", str(root / "tests" / "gap_matrix.py"), str(root),
                        "--out-dir", str(evidence)], "gap_matrix.json"),
        ("validate_package", [sys.executable, "-X", "utf8", str(root / "tests" / "validate_package.py"), str(root)],
         "validate_package.json"),
        ("resource_guard", [sys.executable, "-X", "utf8", str(root / "scripts" / "resource_guard.py"), str(root)],
         "resource_guard.json"),
        ("ab_harness", [sys.executable, "-X", "utf8", str(root / "scripts" / "ab_harness.py"), str(root), "--case", "EX02"],
         "ab-EX02.json"),
        ("verify_labels", [sys.executable, "-X", "utf8", str(root / "scripts" / "verify_labels.py"),
                           "--outputs", str(examples_work / "EX01" / "output"),
                           "--original", str(examples_work / "EX01" / "input" / "original.png")],
         "verify_labels-EX01.json"),
    ]
    results: list = []
    for name, command, target in steps:
        started = time.time()
        proc = subprocess.run(command, capture_output=True, text=True)
        elapsed = round(time.time() - started, 2)
        payload = None
        try:
            payload = json.loads(proc.stdout[proc.stdout.index("{"):])
        except Exception:
            payload = None
        if payload is not None:
            (evidence / target).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (evidence / (target.replace(".json", ".stdout.txt"))).write_text(proc.stdout, encoding="utf-8")
        (evidence / (target.replace(".json", ".stderr.txt"))).write_text(proc.stderr, encoding="utf-8")
        clear = payload.get("clear") if isinstance(payload, dict) and "clear" in payload else (
            payload.get("failed") in (0, None) if isinstance(payload, dict) else None)
        if name in ("examples",) and isinstance(payload, dict):
            clear = payload["summary"]["mismatches"] == 0 and payload["summary"]["pass"] == payload["summary"]["examples"]
        if name == "ab_harness" and isinstance(payload, dict):
            clear = payload["skill_arm"]["score"] >= payload["naive_arm"]["score"]
        if name == "verify_labels" and isinstance(payload, dict):
            clear = all(item["exists"] for item in payload["required_paths"].values())
        results.append({"step": name, "exit_code": proc.returncode, "seconds": elapsed,
                        "clear": clear, "evidence": target, "stdout_json": payload is not None})
    summary = {"steps": len(results), "clear_steps": sum(1 for r in results if r["clear"]),
               "unclear_steps": [r["step"] for r in results if not r["clear"]],
               "total_seconds": round(sum(r["seconds"] for r in results), 2),
               "results": results, "advisory_exit_code": 0,
               "note": "every step exits 0 by design; the clear flags are the measured verdicts"}
    (evidence / "run_tests.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[run-tests] {summary['clear_steps']}/{summary['steps']} steps clear "
                     f"unclear={summary['unclear_steps']} total={summary['total_seconds']}s\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
