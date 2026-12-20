#!/usr/bin/env python3
"""Fast install self-check (< 1 s). Run this first so a convention mismatch is
caught before the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Reports `PASS` / `FAIL` and **always exits 0**: FAIL is an install diagnostic
(typo, missing file, constant drift), never a refusal. The agent still writes the
manuscript by the SKILL.md rules.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

POLICY_SCHEMA = "claim-source-binding-policy/v1"
TEMPLATES_SCHEMA = "section-templates/v1"
LEDGER_SCHEMA = "claim-source-binding-ledger/v1"
REQUIRED_RESOURCES = ["binding-policy.json", "writing-protocol.md", "section-templates.json",
                      "claim-failure-library.md"]
REQUIRED_SCRIPTS = ["_policy.py", "build_ledger.py", "numeric_units.py", "citation_check.py",
                    "section_matrix.py", "draft_check.py", "result_check.py", "self_test.py",
                    "resource_guard.py"]
REQUIRED_DOCS = ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
                 "MANIFEST.txt"]
EXAMPLE_CASE = "examples/example-case/EX01/input.json"
EXAMPLE_DRAFT = "examples/example-case/EX01/illustrative/manuscript-skill.md"
PUBLISHED_THRESHOLDS = {
    "active_statuses": 7,
    "active_binding_verdicts": 4,
    "active_citation_kinds": 4,
    "active_abstention_grades": 4,
    "unlicensed_number_tolerance": 0,
    "pct_tolerance_pp": 0.5,
    "p_tolerance": 0.05,
    "ci_rounding_tolerance": 0.0,
    "unit_pair_rel_tolerance": 0.10,
    "n_sum_abs_tolerance": 0,
    "verbatim_min_chars": 12,
    "locator_overlap_min": 2,
    "section_coverage_min": 1.0,
    "declaration_coverage_min": 1.0,
    "required_role_coverage_min": 1.0,
    "overcitation_marker_count": 3,
    "negative_result_parity_min": 0.6,
    "argument_order_min_cues": 1,
    "dimension_coverage_floor": 0.5,
    "overall_coverage_min": 0.5,
    "precheck_time_budget_ms": 1000,
    "resource_guard_input_multiple": 3,
    "resource_guard_max_total_seconds": 60,
    "resource_guard_max_single_seconds": 10,
    "resource_guard_max_child_rss_mib": 512,
    "budget_max_model_requests_per_case": 64,
    "budget_max_case_seconds": 900,
    "budget_max_response_tokens": 16384,
    "package_max_files": 50,
    "package_max_file_bytes": 500000,
    "package_max_total_bytes": 2000000,
    "ab_dimension_weights": {"实际效果": 40, "使用增益": 25, "创新增益": 15, "可靠体验": 10, "生态贡献": 10},
    "ab_focal_weights": {"D1_fact_bound": 40, "D2_citation_bound": 30,
                         "D3_section_completeness": 20, "D4_editable_delivery": 10},
    "github_bonus_max": 5,
}
PUBLISHED_PROTOCOL_TABLE_VALUES = [
    "7", "4", "0.5", "0.05", "0.10", "12", "2", "1.0", "0.6", "1", "1000", "3", "60",
    "10", "512", "64", "900", "16384", "50", "500000", "2000000",
    "40/25/15/10/10", "40/30/20/10", "5",
]


def run(argv: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([argv[0], "-B"] + list(argv[1:]), capture_output=True, text=True,
                          timeout=timeout, env=env)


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
        m = re.search(rf"(?m)^{key}\s*:\s*(.+)$", block)
        if not m or not m.group(1).strip():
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
    checks.append({"check": "SKILL.md frontmatter (name / description)",
                   "ok": not any("frontmatter" in p or "name" in p for p in problems)})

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
    policy_path = root / "resources" / "binding-policy.json"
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
    if len(policy.get("statuses", {})) != PUBLISHED_THRESHOLDS["active_statuses"]:
        problems.append(f"policy statuses != {PUBLISHED_THRESHOLDS['active_statuses']}")
    protocol = root / "resources" / "writing-protocol.md"
    if protocol.is_file():
        ptext = protocol.read_text(encoding="utf-8")
        missing = [v for v in PUBLISHED_PROTOCOL_TABLE_VALUES if v not in ptext]
        # 0.0 / 0 are equivalent spellings in the table
        missing = [v for v in missing if not (v == "0.0")]
        if missing:
            problems.append(f"published threshold table missing values: {missing}")
    else:
        problems.append("missing file: resources/writing-protocol.md")
    checks.append({"check": "policy schema, statuses and published threshold table",
                   "ok": not any(("policy" in p and "not JSON" not in p) or "published" in p
                                 or "statuses" in p for p in problems)})

    templates = root / "resources" / "section-templates.json"
    tpl = {}
    if templates.is_file():
        tpl = json.loads(templates.read_text(encoding="utf-8"))
        if tpl.get("schema") != TEMPLATES_SCHEMA:
            problems.append(f"templates schema: {tpl.get('schema')!r}")
        for tid in ("imrad", "imrad_clinical", "review_meta", "social_science", "other"):
            if tid not in tpl.get("templates", {}):
                problems.append(f"template missing: {tid}")
    else:
        problems.append("missing file: resources/section-templates.json")
    checks.append({"check": "section template registry", "ok": not any("template" in p for p in problems)})

    ledger_json = None
    example = root / EXAMPLE_CASE
    scripts = root / "scripts"
    if example.is_file():
        with tempfile.TemporaryDirectory() as td:
            ledger_out = pathlib.Path(td) / "ledger.json"
            proc = run([sys.executable, str(scripts / "build_ledger.py"),
                        "--case", str(example), "--out", str(ledger_out), "--json-only"])
            if proc.stdout.strip():
                try:
                    ledger_json = json.loads(proc.stdout)
                except json.JSONDecodeError:
                    ledger_json = None
            if not ledger_out.is_file():
                problems.append("ledger probe wrote no ledger")
            else:
                ledger = json.loads(ledger_out.read_text(encoding="utf-8"))
                if ledger.get("schema") != LEDGER_SCHEMA:
                    problems.append(f"ledger schema: {ledger.get('schema')!r}")
                if not ledger.get("items"):
                    problems.append("ledger probe produced 0 items")
                ledger_json = ledger
    else:
        problems.append(f"example case missing: {EXAMPLE_CASE}")
    checks.append({"check": "ledger probe on shipped example",
                   "ok": not any("ledger" in p for p in problems)})

    # draft_check round trip: a clean illustrative draft, a regressed mutation, and
    # advisory probes (empty / garbage) that must never block.
    dc_fail: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        ledger_path = pathlib.Path(td) / "ledger.json"
        if example.is_file():
            run([sys.executable, str(scripts / "build_ledger.py"),
                 "--case", str(example), "--out", str(ledger_path), "--json-only"])
        clean = root / EXAMPLE_DRAFT
        bad = pathlib.Path(td) / "bad.md"
        bad.write_text("# 结果\n\n覆盖作物可能或许使有机碳提高了 0.99 g/kg，见表 9。"
                       "该结果说明方案有效。因为地块由农户自愿加入决定，该设计难以排除混杂。"
                       "本研究未能排除其他因素，存在设计上的不足 [7]（Smith et al., 2019）"
                       "[8]（Jones et al., 2020）。\n", encoding="utf-8")
        empty = pathlib.Path(td) / "empty.md"
        empty.write_text("", encoding="utf-8")
        garbage = pathlib.Path(td) / "garbage.md"
        garbage.write_text("{}\n", encoding="utf-8")
        for label, path in (("clean", clean), ("regressed", bad), ("empty", empty), ("garbage", garbage)):
            proc = run([sys.executable, str(scripts / "draft_check.py"),
                        "--draft", str(path), "--ledger", str(ledger_path),
                        "--case", str(example), "--json-only"])
            if proc.returncode != 0:
                dc_fail.append(f"{label}: exit {proc.returncode} (scripts must stay advisory)")
                continue
            try:
                out = json.loads(proc.stdout)
            except json.JSONDecodeError:
                dc_fail.append(f"{label}: no JSON on stdout")
                continue
            if label == "clean" and clean.is_file() and out.get("verdict") != "clean":
                dc_fail.append(f"clean: verdict={out.get('verdict')} counts={out.get('counts')}")
        proc = run([sys.executable, str(scripts / "draft_check.py"),
                    "--draft", str(bad), "--ledger", str(ledger_path),
                    "--case", str(example), "--json-only"])
        try:
            regressed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            regressed = {}
        for rule in ("unlicensed_number", "overclaim", "missing_premise", "format_loss"):
            if regressed.get("counts", {}).get(rule, 0) < 1:
                dc_fail.append(f"regressed probe did not report {rule}")
        rp = run([sys.executable, str(scripts / "result_check.py"),
                  "--result", str(scripts.parent / "examples" / "example-case" / "EX01" /
                                  "illustrative" / "result-skill.json"),
                  "--case", str(example), "--json"])
        if rp.returncode != 0:
            dc_fail.append(f"result_check exit {rp.returncode} (advisory scripts must exit 0)")
    problems.extend(dc_fail)
    checks.append({"check": "draft_check round trip and advisory probes", "ok": not dc_fail})

    elapsed_ms = round((time.time() - started) * 1000, 1)
    budget = PUBLISHED_THRESHOLDS["precheck_time_budget_ms"]
    over_budget = elapsed_ms > budget
    if over_budget:
        problems.append(f"precheck over time budget: {elapsed_ms} ms > {budget} ms")

    verdict = "PASS" if not problems else "FAIL"
    payload = {"verdict": verdict, "elapsed_ms": elapsed_ms, "budget_ms": budget,
               "checks": checks, "problems": problems,
               "non_blocking": "FAIL 是安装诊断，不是拒答：仍按 SKILL.md 规则照常写稿。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{verdict}  ({elapsed_ms} ms / {budget} ms budget, {len(checks)} checks)")
        for check in checks:
            print(("  ok   " if check["ok"] else "  FAIL ") + check["check"])
        for problem in problems:
            print("  ! " + problem)
        print("下一步：python3 scripts/build_ledger.py --case /input/case.json --out /app/work/ledger.json")
        print("提示：本自检失败也不阻断交付；按 SKILL.md 规则照常写稿。")
    return 0


if __name__ == "__main__":
    main()
