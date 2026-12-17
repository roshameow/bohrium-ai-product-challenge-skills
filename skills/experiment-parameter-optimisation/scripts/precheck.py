#!/usr/bin/env python3
"""Fast public pre-check (well under one second on the bundled example).

Two jobs, both read-only:

1. `--result result.json [--case case.json]` — say whether the result is
   structurally consumable: outer fields, case contract fields, a coherent
   recommendation, evidence locators, and the seven required review areas.
2. `--self-test` — run the whole declared pipeline (engine -> assembler -> lint)
   on the bundled fictional example in a temporary directory and report the
   outcome. This is the check a reader runs first.

The pre-check never edits a file and never rejects a valid scientific input: a
case with no feasible point passes, because that is a legitimate answer.

Usage:
    python3 precheck.py --result result.json --case case.json
    python3 precheck.py --self-test

Exit codes: 0 = consumable / self-test passed, 1 = a structural problem was
found, 2 = a file could not be read.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTER = ("case_id", "result", "evidence", "status", "uncertainties")
AREAS = (
    "problem_formulation",
    "search_strategy",
    "candidate_evaluations",
    "sensitivity",
    "recommended_setting",
    "risks_and_exceptions",
    "confirmation_items",
)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(result_path: Path, case_path: Path | None) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    notes: list[str] = []
    payload = load(result_path)
    for field in OUTER:
        if field not in payload:
            problems.append("outer field %r missing" % field)
    result = payload.get("result") or {}
    for area in AREAS:
        if area not in result:
            problems.append("result.%s missing" % area)

    evidence = payload.get("evidence") or []
    ids = {
        record.get("evidence_id")
        for record in evidence
        if isinstance(record, dict)
    }
    without_locator = [
        record.get("evidence_id")
        for record in evidence
        if isinstance(record, dict) and not record.get("locator")
    ]
    if without_locator:
        notes.append("%d evidence records without a locator" % len(without_locator))
    notes.append("%d evidence records, %d distinct ids" % (len(evidence), len(ids)))

    recommendation = result.get("recommended_setting") or {}
    if recommendation.get("status") == "recommended":
        if not recommendation.get("candidate_id"):
            problems.append("recommendation has no candidate_id")
        if not recommendation.get("feasible_intervals"):
            notes.append("recommendation has no per-parameter feasible interval")
    elif recommendation.get("status") == "none":
        notes.append("no feasible setting is reported (legitimate if the relaxation analysis explains it)")
    else:
        problems.append("recommended_setting.status is %r" % (recommendation.get("status"),))

    stop = ((result.get("search_strategy") or {}).get("stop_decision") or {})
    if not stop.get("criterion"):
        problems.append("no stop criterion recorded")
    if not (result.get("sensitivity") or {}).get("tornado") and recommendation.get("status") == "recommended":
        notes.append("no tornado ranking recorded")

    if case_path is not None:
        case = load(case_path)
        contract = case.get("output_contract") if isinstance(case, dict) else None
        required = (contract or {}).get("required") or []
        missing = [field for field in required if field not in result]
        if missing:
            problems.append("case contract fields missing from result: %s" % ", ".join(missing))
        nulls = [field for field in required if field in result and result.get(field) in (None, {}, [], "")]
        if nulls:
            notes.append("contract fields present but null: %s" % ", ".join(nulls))
        case_id = case.get("case_id") or case.get("id") if isinstance(case, dict) else None
        if case_id and payload.get("case_id") and case_id != payload["case_id"]:
            problems.append(
                "case_id mismatch: result %r vs case %r" % (payload["case_id"], case_id)
            )
    return problems, notes


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        trace = tmpdir / "trace.json"
        result = tmpdir / "result.json"
        steps = [
            [sys.executable, str(HERE / "param_optimizer.py"),
             "--model", str(HERE.parent / "examples" / "synthetic-model.json"),
             "--output", str(trace)],
            [sys.executable, str(HERE / "build_result.py"),
             "--model", str(HERE.parent / "examples" / "synthetic-model.json"),
             "--trace", str(trace),
             "--case", str(HERE.parent / "examples" / "synthetic-case.json"),
             "--output", str(result)],
            [sys.executable, str(HERE / "validate_result.py"),
             "--result", str(result),
             "--case", str(HERE.parent / "examples" / "synthetic-case.json"),
             "--json", str(tmpdir / "report.json")],
        ]
        for step in steps:
            completed = subprocess.run(step, capture_output=True, text=True)
            if completed.returncode != 0:
                print("SELF-TEST FAILED: %s" % " ".join(step[:2]))
                print(completed.stdout.strip())
                print(completed.stderr.strip())
                return 1
        report = load(tmpdir / "report.json")
        payload = load(result)
        recommendation = (payload.get("result") or {}).get("recommended_setting") or {}
        print(
            "SELF-TEST PASS: recommendation=%s status=%s lint_issues=%d"
            % (recommendation.get("candidate_id"), payload.get("status"), report["issue_count"])
        )
        return 0 if report["issue_count"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--result", type=Path)
    parser.add_argument("--case", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.result:
        parser.error("--result is required unless --self-test is used")
    try:
        problems, notes = check(args.result, args.case)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("UNREADABLE: %s" % exc, file=sys.stderr)
        return 2
    for note in notes:
        print("note: %s" % note)
    if problems:
        for problem in problems:
            print("PROBLEM: %s" % problem)
        return 1
    print("PASS: structure consumable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
