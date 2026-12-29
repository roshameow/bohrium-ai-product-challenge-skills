#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first so a convention mismatch is
caught before the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Exit code 0 = PASS, 1 = FAIL. FAIL is an INSTALL DIAGNOSTIC, never a refusal:
the agent still edits the manuscript by the SKILL.md rules. This script never
touches case material and never writes outside a temporary directory.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

POLICY_SCHEMA = "discussion-hedge-pruning-policy/v1"
LEDGER_SCHEMA = "discussion-hedge-span-ledger/v1"
REPORT_SCHEMA = "discussion-hedge-pruning-report/v1"
REQUIRED_RESOURCES = ["hedge-boundary-policy.json", "pruning-protocol.md"]
REQUIRED_SCRIPTS = ["span_ledger.py", "revision_check.py", "contrast.py", "replay_edits.py", "delivery.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASE = "examples/example-case/EX21/input.json"
EXAMPLE_SKILL_ARM = "examples/example-case/EX21/illustrative/revised-skill.zh.json"
EXAMPLE_BASELINE_ARM = "examples/example-case/EX21/illustrative/revised-baseline.zh.json"
EXAMPLE_GOLDEN = "examples/example-case/EX21/expected/span-ledger.json"
# Published in resources/pruning-protocol.md §6 and SKILL.md §7; scripts must read the same values.
PUBLISHED_THRESHOLDS = {
    "word_range_default": [350, 500],
    "word_ranges_by_case": {"C01": [350, 500], "C02": [350, 500], "C03": [500, 700]},
    "sentence_min_chars": 2,
    "cue_min_chars": 2,
    "retained_cue_min_chars": 4,
    "hedge_stack_threshold": 2,
    "token_overlap_min": 2,
    "distinctive_bigram_max_df": 0.4,
    "unlicensed_number_tolerance": 0,
    "deletion_justification_min": 1,
    "boundary_retention_min": 1.0,
    "marker_class_retention_min": 0.6,
    "revision_completeness_min": 0.6,
    "risk_cap_R_after_fact_reversal": 40,
    "precheck_time_budget_ms": 1000,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "ab_dimension_weights": {"R1_redundant_hedge_removal": 40, "R2_necessary_boundaries": 30,
                             "R3_fact_evidence_fidelity": 20, "R4_revision_usability_delivery": 10},
    "budget_max_model_requests_per_case": 6,
    "budget_max_case_seconds": 300,
    "active_redundant_functions": 8,
    "active_necessary_functions": 10,
    "active_locked_functions": 1,
    "linkage_score_min": 2,
    "source_item_confidence_min": 0.6,
    "json_text_field_min_chars": 8,
    "json_skip_field_max_chars": 120,
    "span_text_max_chars": 400,
    "item_text_max_chars": 600,
}
PUBLISHED_PROTOCOL_TABLE_VALUES = [
    "350–500", "500–700", "2", "4", "0.4", "1.0", "0.6", "1000", "3", "60", "10", "512",
    "40/30/20/10", "6", "300", "8", "10", "1", "40",
]


def run(argv: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def check_frontmatter(path: pathlib.Path, problems: list[str]) -> None:
    if not path.is_file():
        problems.append(f"SKILL.md missing: {path}")
        return
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        problems.append("SKILL.md frontmatter: file does not start with ---")
        return
    end = text.find("\n---", 3)
    if end < 0:
        problems.append("SKILL.md frontmatter: no closing ---")
        return
    block = text[3:end]
    for key in ("name", "description"):
        match = re.search(rf"(?m)^{key}\s*:\s*(.+)$", block)
        if not match or not match.group(1).strip():
            problems.append(f"SKILL.md frontmatter: missing or empty {key}")
    name = re.search(r"(?m)^name\s*:\s*(\S+)", block)
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", name.group(1)):
        problems.append(f"SKILL.md name must be lowercase-hyphen, got {name.group(1)!r}")


def main(argv: list[str] | None = None) -> int:
    started = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    problems: list[str] = []
    checks: list[dict] = []

    check_frontmatter(root / "SKILL.md", problems)
    checks.append({"check": "SKILL.md frontmatter", "ok": not any("frontmatter" in p for p in problems)})

    for rel in REQUIRED_RESOURCES:
        if not (root / "resources" / rel).is_file():
            problems.append(f"missing file: resources/{rel}")
    for rel in REQUIRED_SCRIPTS:
        if not (root / "scripts" / rel).is_file():
            problems.append(f"missing file: scripts/{rel}")
    for rel in REQUIRED_DOCS:
        if not (root / rel).is_file():
            problems.append(f"missing file: {rel}")
    checks.append({"check": "resources, scripts and required documents present",
                    "ok": not any(p.startswith("missing file") for p in problems)})

    policy = {}
    policy_path = root / "resources" / "hedge-boundary-policy.json"
    if policy_path.is_file():
        try:
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(f"policy not JSON: {exc}")
    if policy.get("schema") != POLICY_SCHEMA:
        problems.append(f"policy schema: {policy.get('schema')!r} != {POLICY_SCHEMA!r}")
    got = policy.get("thresholds", {})
    for key, want in PUBLISHED_THRESHOLDS.items():
        if key not in got:
            problems.append(f"policy threshold missing: {key}")
        elif got[key] != want:
            problems.append(f"policy threshold mismatch with published table: {key}: {got[key]!r} != {want!r}")
    functions = policy.get("functions", {})
    by_grade: dict[str, int] = {}
    for spec in functions.values():
        by_grade[spec.get("grade")] = by_grade.get(spec.get("grade"), 0) + 1
    for grade, key in (("redundant", "active_redundant_functions"), ("necessary", "active_necessary_functions"),
                       ("locked", "active_locked_functions")):
        if by_grade.get(grade, 0) != PUBLISHED_THRESHOLDS[key]:
            problems.append(f"policy {grade} functions: {by_grade.get(grade, 0)} != {key} "
                            f"{PUBLISHED_THRESHOLDS[key]}")
    for name in list(functions) + list(policy.get("declared_function_map", {}).values()):
        if name not in functions:
            problems.append(f"policy references unknown function: {name}")
    protocol = root / "resources" / "pruning-protocol.md"
    protocol_text = protocol.read_text(encoding="utf-8") if protocol.is_file() else ""
    skill_text = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").is_file() else ""
    missing_in_table = [v for v in PUBLISHED_PROTOCOL_TABLE_VALUES if v not in protocol_text]
    if missing_in_table:
        problems.append(f"published threshold table missing values: {missing_in_table}")
    missing_keys_protocol = [k for k in PUBLISHED_THRESHOLDS if f"`{k}`" not in protocol_text]
    if missing_keys_protocol:
        problems.append(f"protocol §6 table missing threshold keys: {missing_keys_protocol}")
    missing_keys_skill = [k for k in PUBLISHED_THRESHOLDS if f"`{k}`" not in skill_text]
    if missing_keys_skill:
        problems.append(f"SKILL.md §7 table missing threshold keys: {missing_keys_skill}")
    checks.append({"check": "policy schema, function counts and published thresholds",
                    "ok": not any("policy" in p or "published" in p or "SKILL.md §7" in p for p in problems)})

    ledger = None
    example = root / EXAMPLE_CASE
    golden = root / EXAMPLE_GOLDEN
    if example.is_file():
        with tempfile.TemporaryDirectory() as td:
            ledger_out = pathlib.Path(td) / "ledger.json"
            proc = run([sys.executable, str(root / "scripts" / "span_ledger.py"),
                        "--case-json", str(example), "--out", str(ledger_out), "--json-only"])
            if proc.returncode != 0:
                problems.append(f"span ledger probe exited {proc.returncode}")
            if not ledger_out.is_file():
                problems.append("span ledger probe wrote no ledger")
            else:
                ledger = json.loads(ledger_out.read_text(encoding="utf-8"))
                if ledger.get("schema") != LEDGER_SCHEMA:
                    problems.append(f"ledger schema: {ledger.get('schema')!r}")
                if ledger.get("summary", {}).get("spans", 0) == 0:
                    problems.append("ledger probe produced 0 spans")
                if ledger.get("summary", {}).get("source_items", 0) == 0:
                    problems.append("ledger probe produced 0 source items")
                if golden.is_file() and ledger_out.read_text(encoding="utf-8") != golden.read_text(encoding="utf-8"):
                    problems.append("golden ledger mismatch: regenerate with span_ledger.py --out "
                                    f"{EXAMPLE_GOLDEN}")
    else:
        problems.append(f"example case missing: {EXAMPLE_CASE}")
    checks.append({"check": "span ledger probe and golden regression on shipped example",
                    "ok": not any("ledger" in p or "golden" in p for p in problems)})

    # revision_check round trip: the clean arm must be clean, the baseline arm must
    # show retained redundancy plus a caught fact reversal, and every advisory probe
    # must stay non-blocking (exit 0).
    rc_fail: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        ledger_path = pathlib.Path(td) / "ledger.json"
        if example.is_file():
            run([sys.executable, str(root / "scripts" / "span_ledger.py"),
                 "--case-json", str(example), "--out", str(ledger_path)])
        probes = [
            ("skill-arm", root / EXAMPLE_SKILL_ARM, "clean", False),
            ("baseline-arm", root / EXAMPLE_BASELINE_ARM, "review", True),
        ]
        for label, path, want_verdict, want_risk in probes:
            proc = run([sys.executable, str(root / "scripts" / "revision_check.py"),
                        "--revision", str(path), "--ledger", str(ledger_path),
                        "--case-id", "EX21", "--json-only"])
            if proc.returncode != 0:
                rc_fail.append(f"{label}: exit {proc.returncode} (scripts must stay advisory)")
                continue
            try:
                out = json.loads(proc.stdout)
            except json.JSONDecodeError:
                rc_fail.append(f"{label}: no JSON on stdout")
                continue
            if out.get("verdict") != want_verdict:
                rc_fail.append(f"{label}: verdict={out.get('verdict')} expected {want_verdict}; "
                               f"counts={out.get('counts')}")
            if bool(out.get("guard", {}).get("fact_reversal_risk")) != want_risk:
                rc_fail.append(f"{label}: fact_reversal_risk={out.get('guard', {}).get('fact_reversal_risk')} "
                               f"expected {want_risk}")
            if want_risk and out.get("guard", {}).get("risk_cap_R") != PUBLISHED_THRESHOLDS["risk_cap_R_after_fact_reversal"]:
                rc_fail.append(f"{label}: risk_cap_R={out.get('guard', {}).get('risk_cap_R')} != "
                               f"{PUBLISHED_THRESHOLDS['risk_cap_R_after_fact_reversal']}")
        # non-blocking probes: empty, garbage, JSON-ish, missing ledger, plain text arm
        for label, content in (("empty", ""), ("garbage", "{}"), ("notext", "αβγ")):
            probe = pathlib.Path(td) / f"{label}.json"
            probe.write_text(content, encoding="utf-8")
            proc = run([sys.executable, str(root / "scripts" / "revision_check.py"),
                        "--revision", str(probe), "--ledger", str(ledger_path), "--json-only"])
            if proc.returncode != 0:
                rc_fail.append(f"{label}: exit {proc.returncode} (must stay advisory)")
        proc = run([sys.executable, str(root / "scripts" / "revision_check.py"),
                    "--revision", str(root / EXAMPLE_SKILL_ARM), "--json-only"])
        if proc.returncode != 0:
            rc_fail.append(f"no-ledger probe: exit {proc.returncode} (must stay advisory)")
    problems.extend(rc_fail)
    checks.append({"check": "revision_check round trip and advisory probes", "ok": not rc_fail})

    elapsed_ms = round((time.time() - started) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    if elapsed_ms > budget:
        problems.append(f"precheck over time budget: {elapsed_ms} ms > {budget} ms")

    verdict = "PASS" if not problems else "FAIL"
    payload = {"verdict": verdict, "elapsed_ms": elapsed_ms, "budget_ms": budget,
               "checks": checks, "problems": problems,
               "non_blocking": "FAIL 是安装诊断，不是拒答：仍按 SKILL.md 规则改稿并交付。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{verdict}  ({elapsed_ms} ms / {budget} ms budget, {len(checks)} checks)")
        for check in checks:
            print(("  ok   " if check["ok"] else "  FAIL ") + check["check"])
        for problem in problems:
            print("  ! " + problem)
        print("下一步：python3 scripts/span_ledger.py --case-json <案例 input.json> --out /app/work/span-ledger.json")
        print("提示：本自检失败也不阻断交付；按 SKILL.md 规则照常改稿。")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
