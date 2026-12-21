#!/usr/bin/env python3
"""run_tests.py -- one-command test entry: package audit + behaviour suite + resource guard.

  python3 tests/run_tests.py
  python3 tests/run_tests.py --json

It runs the three shipped checks in order, prints a compact summary, writes
`evidence/suite-results.json` next to the challenge directory when --evidence is given,
and always exits 0 (rule A06). A FAIL is a diagnostic, not a refusal.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT_DIR = ROOT / "scripts"


def run(script: str, args: list[str], timeout: int = 600) -> dict:
    started = time.perf_counter()
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT_DIR / script), *args],
                          capture_output=True, text=True, timeout=timeout,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return {"script": script, "args": args, "rc": proc.returncode,
            "seconds": round(time.perf_counter() - started, 3),
            "stdout_tail": (proc.stdout or "").strip()[-1200:],
            "full_stdout": proc.stdout or "",
            "stderr_tail": (proc.stderr or "").strip()[-400:]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the shipped checks (advisory, exit 0).")
    ap.add_argument("--evidence", default=str(ROOT.parent / "evidence"))
    ap.add_argument("--skip-guard", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    steps = [("precheck.py", ["--json"]),
             ("validate_package.py", ["--json"]),
             ("self_test.py", ["--json"])]
    if not args.skip_guard:
        steps.append(("resource_guard.py", ["--json"]))
    results = []
    for script, step_args in steps:
        try:
            results.append(run(script, step_args))
        except Exception as exc:                              # noqa: BLE001
            results.append({"script": script, "rc": None,
                            "error": "%s: %s" % (type(exc).__name__, exc)})
    summary = {}
    for result in results:
        name = result["script"]
        try:
            payload = json.loads(result.get("full_stdout") or result.get("stdout_tail") or "{}")
        except Exception:                                     # noqa: BLE001
            payload = {}
        summary[name] = {"rc": result["rc"], "seconds": result.get("seconds"),
                         "verdict": payload.get("verdict"),
                         "detail": (payload.get("group_counts") or payload.get("counts")
                                    or payload.get("problems") or payload.get("problems") or
                                    payload.get("by_check"))}
    payload = {"schema": "editable-academic-deck-suite-results/v1",
               "runs": results, "summary": summary,
               "note_zh": "示范流程：先安装自检与包体审计，再跑行为套件与资源守卫；全部为诊断层。"}
    out = pathlib.Path(args.evidence)
    out.mkdir(parents=True, exist_ok=True)
    (out / "suite-results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for script, _ in steps:
        (out / ("suite-%s.stdout.txt" % script.replace(".py", ""))).write_text(
            next((r.get("full_stdout") or r.get("stdout_tail") or ""
                  for r in results if r["script"] == script), ""), encoding="utf-8")
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for name, row in summary.items():
            print("%-24s rc=%s %s  %s" % (name, row["rc"], row["verdict"], row["detail"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
