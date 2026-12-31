#!/usr/bin/env python3
"""Fast installation self-check (< 1 s): a diagnostic, never a gate.

Checks the package structure, that every enforced constant is published in SKILL.md,
that no script can exit nonzero, and that package hygiene holds. Prints PASS/FAIL per
check; exit code is always 0 (a FAIL is an installation diagnosis, not a refusal).

Usage:
  python3 scripts/precheck.py [--root /skills/weekly-skill] [--json]
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_FILES = [
    "SKILL.md", "README.md", "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt",
    "resources/deck-policy.json", "resources/deck-protocol.md",
    "resources/slide-type-taxonomy.md", "resources/figure-migration-guide.md",
    "resources/generated-template.json",
    "scripts/_common.py", "scripts/_contract.py", "scripts/_ooxml.py",
    "scripts/ingest.py", "scripts/plan.py", "scripts/figures.py", "scripts/check.py",
    "scripts/build.py", "scripts/render.py", "scripts/result.py",
    "scripts/precheck.py", "scripts/self_test.py", "scripts/resource_guard.py",
    "scripts/ab_harness.py",
    "tests/run_tests.py", "tests/gap_matrix.py", "tests/validate_package.py",
    "examples/README.md",
]
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".pyc"}
FORBIDDEN_DIRS = {"__pycache__", ".git", "node_modules", ".venv", "venv"}
EXIT_SCRIPTS = ["ingest.py", "plan.py", "figures.py", "check.py", "build.py",
                "render.py", "result.py", "precheck.py", "self_test.py",
                "resource_guard.py", "ab_harness.py"]
HOME_HINT = re.compile(r"/(?:Users|home)/[^/\s]+/")


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    block = text[3:end]
    out: dict[str, str] = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", lines[i])
        if not m:
            i += 1
            continue
        key, value = m.group(1), m.group(2).strip()
        if value in (">-", ">", "|", "|-", "") and i + 1 < len(lines) and lines[i + 1].startswith((" ", "\t")):
            buf = []
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                buf.append(lines[j].strip())
                j += 1
            out[key] = " ".join(x for x in buf if x)
            i = j
            continue
        out[key] = value.strip("\"'")
        i += 1
    return out


def audit_exit_codes(path: Path) -> list[str]:
    """AST audit: no function may return a nonzero constant; no sys.exit(nonzero); no --strict."""
    problems: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"syntax error: {exc}"]
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for child in ast.walk(node):
                if isinstance(child, ast.Return) and isinstance(child.value, ast.Constant):
                    if isinstance(child.value.value, int) and child.value.value != 0:
                        problems.append(f"{path.name}:{child.lineno} returns {child.value.value}")
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name in ("exit", "exit_with") and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, int) and arg.value != 0:
                    problems.append(f"{path.name}:{node.lineno} exits {arg.value}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value == "--strict":
                    problems.append(f"{path.name}:{node.lineno} declares --strict")
    return problems


def published_constants(policy: dict[str, Any], skill_text: str) -> list[str]:
    missing: list[str] = []
    th = policy["thresholds"]
    for key, value in th.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            token = str(value)
            if token not in skill_text:
                missing.append(f"threshold {key}={token}")
        elif isinstance(value, list):
            if not all(str(v) in skill_text for v in value):
                missing.append(f"threshold list {key}={value}")
    st = policy["slide_types"]
    for token in st["taxonomy"] + st["required_for_mainline"]:
        if token not in skill_text:
            missing.append(f"slide type {token}")
    for key in policy["six_elements"]["keys"]:
        if key not in skill_text:
            missing.append(f"six element {key}")
    for grade in policy["abstention"]["grades"]:
        if grade not in skill_text:
            missing.append(f"abstention grade {grade}")
    for kind in policy["evidence_rules"]["kind_vocabulary"]:
        if kind not in skill_text:
            missing.append(f"evidence kind {kind}")
    for state in policy["evidence_rules"]["verification_states"]:
        if state not in skill_text:
            missing.append(f"verification state {state}")
    for obj in policy["figure_rules"]["object_kinds"]:
        if obj not in skill_text:
            missing.append(f"figure kind {obj}")
    for row in policy["rules"]:
        if row["id"] not in skill_text:
            missing.append(f"rule {row['id']}")
    for key in policy["coverage"]["deck_grade_vocabulary"]:
        if key not in skill_text:
            missing.append(f"deck grade {key}")
    return missing


def hygiene(root: Path) -> tuple[list[str], dict[str, Any]]:
    problems: list[str] = []
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    total = 0
    largest = ("", 0)
    for p in files:
        rel = p.relative_to(root).as_posix()
        if p.suffix.lower() in FORBIDDEN_SUFFIXES and rel != "MANIFEST.txt":
            problems.append(f"forbidden resource type: {rel}")
        if any(part in FORBIDDEN_DIRS for part in p.parts):
            problems.append(f"forbidden directory: {rel}")
        if HOME_HINT.search(rel) or rel.startswith("/Users"):
            problems.append(f"home path in name: {rel}")
        size = p.stat().st_size
        total += size
        if size > largest[1]:
            largest = (rel, size)
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {rel}")
            continue
        if HOME_HINT.search(text) and not rel.startswith("resources/generated-template.json"):
            problems.append(f"home path inside: {rel}")
    if len(files) > 50:
        problems.append(f"file count {len(files)} > 50")
    if total > 2_000_000:
        problems.append(f"total bytes {total} > 2000000")
    if largest[1] > 500_000:
        problems.append(f"file too large: {largest[0]} {largest[1]}")
    for p in symlinks:
        problems.append(f"symlink: {p.relative_to(root).as_posix()}")
    return problems, {"files": len(files), "bytes": total, "largest": largest,
                      "symlinks": len(symlinks)}


def run(root: Path) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    problems: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        if not ok:
            problems.append(f"{name}: {detail}")

    skill = root / "SKILL.md"
    check("SKILL.md present", skill.is_file(), str(skill))
    fm = frontmatter(skill) if skill.is_file() else {}
    check("frontmatter name", bool(fm.get("name")), fm.get("name", ""))
    check("frontmatter description", len(fm.get("description", "")) >= 40, f"{len(fm.get('description', ''))} chars")

    missing_files = [f for f in REQUIRED_FILES if not (root / f).is_file()]
    check("required files present", not missing_files, str(missing_files[:6]))

    policy_path = root / "resources" / "deck-policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8")) if policy_path.is_file() else {}
    check("policy loads", bool(policy), policy.get("schema", ""))
    check("policy single constant source", policy.get("single_source_of_constants") is True, "")
    if policy:
        check("frontmatter name matches policy", fm.get("name") == policy.get("skill_name"),
              f"{fm.get('name')} vs {policy.get('skill_name')}")
        missing_constants = published_constants(policy, skill.read_text(encoding="utf-8") if skill.is_file() else "")
        check("all enforced constants published in SKILL.md", not missing_constants, str(missing_constants[:6]))

    exit_problems: list[str] = []
    for name in EXIT_SCRIPTS:
        p = root / "scripts" / name
        if p.is_file():
            exit_problems += audit_exit_codes(p)
    check("no script can exit nonzero / no --strict", not exit_problems, str(exit_problems[:4]))

    tag_problems = []
    for name in EXIT_SCRIPTS:
        text = (root / "scripts" / name).read_text(encoding="utf-8") if (root / "scripts" / name).is_file() else ""
        if "if __name__ == \"__main__\":" not in text:
            tag_problems.append(f"{name} has no __main__ guard")
        if name != "precheck.py" and "return 0" not in text and "return {\"status\"" not in text:
            tag_problems.append(f"{name} does not document a zero exit")
    check("every CLI documents a zero exit path", not tag_problems, str(tag_problems[:4]))

    hyg_problems, hyg = hygiene(root)
    check("package hygiene (types/limits/symlinks)", not hyg_problems, str(hyg_problems[:4]))

    manifest = root / "MANIFEST.txt"
    if manifest.is_file():
        rows = [ln.split(None, 1) for ln in manifest.read_text(encoding="utf-8").splitlines() if ln.strip()]
        bad = []
        for digest, rel in rows:
            p = root / rel
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != digest:
                bad.append(rel)
        check("MANIFEST hashes all hit", not bad, str(bad[:4]))
    else:
        check("MANIFEST present", False, "missing")

    ex_dir = root / "examples" / "example-case"
    if ex_dir.is_dir():
        notices = []
        for p in sorted(ex_dir.rglob("*.json")):
            text = p.read_text(encoding="utf-8")
            if "_illustrative_notice" not in text and "synthetic_notice" not in text and "golden" not in p.name:
                notices.append(p.relative_to(root).as_posix())
        check("example outputs labelled illustrative/synthetic", not notices, str(notices[:4]))
    else:
        check("examples present", False, "missing")

    return {"status": "PASS" if not problems else "FAIL", "checks": checks,
            "check_count": len(checks), "problems": problems, "hygiene": hyg,
            "policy_thresholds": len(policy.get("thresholds", {})) if policy else 0}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    t0 = time.perf_counter()
    try:
        report = run(Path(args.root))
    except Exception as exc:
        report = {"status": "FAIL", "checks": [], "check_count": 0,
                  "problems": [f"precheck error: {type(exc).__name__}: {exc}"]}
    report["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    budget = 1000
    report["time_budget_ms"] = budget
    report["within_budget"] = report["elapsed_ms"] <= budget
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for c in report["checks"]:
            print(f"[{c['status']}] {c['check']}" + (f" — {c['detail']}" if c["status"] == "FAIL" else ""))
        print(f"precheck: {report['status']} {report['check_count']} checks, {report['elapsed_ms']} ms "
              f"(budget {budget} ms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
