#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first so a convention mismatch is
caught before the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Exit code 0 = PASS, 1 = FAIL. FAIL is an install diagnostic, never a refusal:
the agent still drafts the discussion by the SKILL.md rules. The check never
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

POLICY_SCHEMA = "discussion-drafting-hedge-policy/v1"
LEDGER_SCHEMA = "discussion-drafting-ledger/v1"
REQUIRED_RESOURCES = ["hedge-policy.json", "drafting-protocol.md"]
REQUIRED_SCRIPTS = ["materials_ledger.py", "draft_check.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt", "MANIFEST.txt"]
EXAMPLE_CASE = "examples/example-case/EX01/input.json"
# Published in resources/drafting-protocol.md §6; scripts must read the same values.
PUBLISHED_THRESHOLDS = {
    "word_range_default": [350, 500],
    "word_ranges_by_case": {"C01": [350, 500], "C02": [350, 500], "C03": [500, 700]},
    "min_cue_chars": 2,
    "hedge_stacking_threshold": 2,
    "token_overlap_min": 2,
    "distinctive_bigram_max_df": 0.4,
    "unlicensed_number_tolerance": 0,
    "required_role_coverage_min": 1.0,
    "negative_result_parity_min": 0.6,
    "precheck_time_budget_ms": 1000,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "ab_dimension_weights": {"R1_defensive_hedge_prevention": 40,
                             "R2_necessary_information_boundaries": 30,
                             "R3_fact_evidence_strength": 20,
                             "R4_usability_delivery": 10},
    "budget_max_model_requests_per_case": 6,
    "budget_max_case_seconds": 300,
    "active_statuses": 7,
}
PUBLISHED_PROTOCOL_TABLE_VALUES = [
    "350–500", "500–700", "2", "0", "1.0", "0.6", "1000", "3", "60", "10", "512", "0.4",
    "40/30/20/10", "6", "300", "7",
]


def run(argv: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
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
    checks.append({"check": "SKILL.md frontmatter", "ok": not any("frontmatter" in p or "name" in p for p in problems)})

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
    policy_path = root / "resources" / "hedge-policy.json"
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
    statuses = policy.get("statuses", {})
    if len(statuses) != PUBLISHED_THRESHOLDS["active_statuses"]:
        problems.append(f"policy statuses: {len(statuses)} != active_statuses {PUBLISHED_THRESHOLDS['active_statuses']}")
    protocol = (root / "resources" / "drafting-protocol.md")
    missing_in_table = [v for v in PUBLISHED_PROTOCOL_TABLE_VALUES
                        if protocol.is_file() and v not in protocol.read_text(encoding="utf-8")]
    if missing_in_table:
        problems.append(f"published threshold table missing values: {missing_in_table}")
    checks.append({"check": "policy schema, statuses and published thresholds",
                    "ok": not any("policy" in p or "published" in p or "statuses" in p for p in problems)})

    ledger_json = None
    example = root / EXAMPLE_CASE
    if example.is_file():
        with tempfile.TemporaryDirectory() as td:
            ledger_out = pathlib.Path(td) / "ledger.json"
            proc = run([sys.executable, str(root / "scripts" / "materials_ledger.py"),
                        "--case-json", str(example), "--out", str(ledger_out), "--json-only"])
            if proc.returncode != 0:
                problems.append(f"ledger probe exited {proc.returncode}")
            if not ledger_out.is_file():
                problems.append("ledger probe wrote no ledger")
            else:
                ledger_json = json.loads(ledger_out.read_text(encoding="utf-8"))
                if ledger_json.get("schema") != LEDGER_SCHEMA:
                    problems.append(f"ledger schema: {ledger_json.get('schema')!r}")
                if ledger_json.get("items", 0) == 0:
                    problems.append("ledger probe produced 0 items")
    else:
        problems.append(f"example case missing: {EXAMPLE_CASE}")
    checks.append({"check": "ledger probe on shipped example",
                    "ok": not any("ledger" in p for p in problems)})

    # draft_check round trip: a clean illustrative draft and a regressed mutation,
    # plus advisory probes that must never block (empty and garbage drafts).
    dc_fail: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        ledger_path = pathlib.Path(td) / "ledger.json"
        if example.is_file():
            run([sys.executable, str(root / "scripts" / "materials_ledger.py"),
                 "--case-json", str(example), "--out", str(ledger_path), "--json-only"])
        clean = root / "examples" / "example-case" / "EX01" / "illustrative" / "draft-skill.zh.txt"
        bad = pathlib.Path(td) / "bad.txt"
        bad.write_text("或许可能存在一定的其他影响因素，本研究存在设计缺陷。此外共有 999 个样本。",
                       encoding="utf-8")
        empty = pathlib.Path(td) / "empty.txt"
        empty.write_text("", encoding="utf-8")
        garbage = pathlib.Path(td) / "garbage.txt"
        garbage.write_text("{}", encoding="utf-8")
        for label, path, want in (("clean", clean, "clean"), ("regressed", bad, "review"),
                                  ("empty", empty, "review"), ("garbage", garbage, "review")):
            proc = run([sys.executable, str(root / "scripts" / "draft_check.py"),
                        "--draft", str(path), "--ledger", str(ledger_path), "--case-id", "EX01", "--json-only"])
            if proc.returncode != 0:
                dc_fail.append(f"{label}: exit {proc.returncode} (scripts must stay advisory)")
                continue
            try:
                out = json.loads(proc.stdout)
            except json.JSONDecodeError:
                dc_fail.append(f"{label}: no JSON on stdout")
                continue
            if want == "clean" and out.get("verdict") != "clean":
                dc_fail.append(f"{label}: verdict={out.get('verdict')} expected clean; counts={out.get('counts')}")
            if want == "review" and out.get("verdict") != "review":
                dc_fail.append(f"{label}: verdict={out.get('verdict')} expected review")
        proc = run([sys.executable, str(root / "scripts" / "draft_check.py"),
                    "--draft", str(bad), "--ledger", str(ledger_path), "--case-id", "EX01", "--json-only"])
        regressed = json.loads(proc.stdout)
        for rule in ("question_as_defect", "unlicensed_number", "redundant_defensive_hedge"):
            if regressed.get("counts", {}).get(rule, 0) < 1:
                dc_fail.append(f"regressed probe did not report {rule}")
    problems.extend(dc_fail)
    checks.append({"check": "draft_check round trip and advisory probes", "ok": not dc_fail})

    elapsed_ms = round((time.time() - started) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    if elapsed_ms > budget:
        problems.append(f"precheck over time budget: {elapsed_ms} ms > {budget} ms")

    verdict = "PASS" if not problems else "FAIL"
    payload = {"verdict": verdict, "elapsed_ms": elapsed_ms, "budget_ms": budget,
               "checks": checks, "problems": problems,
               "non_blocking": "FAIL 是安装诊断，不是拒答：仍按 SKILL.md 规则起草正文。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{verdict}  ({elapsed_ms} ms / {budget} ms budget, {len(checks)} checks)")
        for check in checks:
            print(("  ok   " if check["ok"] else "  FAIL ") + check["check"])
        for problem in problems:
            print("  ! " + problem)
        print("下一步：python3 scripts/materials_ledger.py --case-json <案例 input.json> --out /app/work/ledger.json")
        print("提示：本自检失败也不阻断交付；按 SKILL.md 规则照常起草。")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
