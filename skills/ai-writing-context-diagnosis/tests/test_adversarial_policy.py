#!/usr/bin/env python3
"""Static policy regression checks for the attempt-2 semantic controls."""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    protocol = (ROOT / "resources" / "protocol.md").read_text(encoding="utf-8")
    cases = json.loads((ROOT / "resources" / "adversarial-cases.json").read_text(encoding="utf-8"))["cases"]
    problems = []

    required_skill = [
        "positive-defect gate",
        "It need not be indispensable or add a new factual proposition",
        "objective input failure",
        "Partial highlight coverage is an extraction observation, not a partial task result",
        "Never change a semantically complete case to `partial`",
        "If any condition is not met, choose `应保留`",
    ]
    for phrase in required_skill:
        if phrase not in skill:
            problems.append(f"missing SKILL policy: {phrase}")

    required_protocol = [
        "The burden of proof is on `应修改`",
        "A citation or limitation inside a candidate does not immunize",
        "a recommendation is not automatically AI-like",
        "partial yellow coverage do not make the case partial",
        "If the defect cannot be isolated within the candidate, KEEP",
    ]
    for phrase in required_protocol:
        if phrase not in protocol:
            problems.append(f"missing protocol policy: {phrase}")

    ids = [c["id"] for c in cases]
    if len(cases) != 16 or len(ids) != len(set(ids)):
        problems.append("expected 16 uniquely identified adversarial cases")

    expected_counts = {"keep": 7, "revise": 7, "needs_review": 1, "unable_to_determine": 1}
    actual = {}
    for case in cases:
        actual[case["expected"]] = actual.get(case["expected"], 0) + 1
        for key in ("id", "theme", "expected", "text", "reason"):
            if not case.get(key):
                problems.append(f"{case.get('id', '?')} missing {key}")
    if actual != expected_counts:
        problems.append(f"unexpected outcome mix: {actual}")

    by_id = {case["id"]: case for case in cases}
    pairs = [("A1", "A2"), ("A3", "A4"), ("A5", "A6"), ("A7", "A8"),
             ("A9", "A10"), ("A11", "A12"), ("A13", "A14")]
    for left, right in pairs:
        if by_id[left]["expected"] == by_id[right]["expected"]:
            problems.append(f"near-minimal pair {left}/{right} lacks outcome contrast")

    print(json.dumps({"valid": not problems, "cases": len(cases), "outcomes": actual, "problems": problems},
                     ensure_ascii=False, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
