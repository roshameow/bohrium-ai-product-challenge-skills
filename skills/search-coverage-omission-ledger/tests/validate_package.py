#!/usr/bin/env python3
"""Package audit for the shipped Skill (diagnostic, exit 0).

Confirms the platform's resource rules, verifies `MANIFEST.txt` byte for byte,
checks that every shipped script is advisory, and that examples carry the
"author-authored synthetic / illustrative" notices.

    python3 tests/validate_package.py
    python3 tests/validate_package.py --json
    python3 tests/validate_package.py --write-manifest      # regenerate MANIFEST.txt
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIMITS = {"max_files": 50, "max_file_bytes": 500_000, "max_total_bytes": 2_000_000}
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
SCRIPT_SUFFIX = (".py",)


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_lines(root: pathlib.Path) -> list:
    rows = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(root).as_posix()
        if rel == "MANIFEST.txt":
            continue
        rows.append(f"{sha256(path)}  {path.stat().st_size}  {rel}")
    return rows


def audit(root: pathlib.Path) -> dict:
    problems: list = []
    files = sorted(p for p in root.rglob("*") if p.is_file()
                   and "__pycache__" not in p.parts and p.suffix != ".pyc")
    all_entries = sorted(p for p in root.rglob("*"))
    symlinks = [p for p in all_entries if p.is_symlink()]
    total = sum(p.stat().st_size for p in files)
    biggest = max(files, key=lambda p: p.stat().st_size) if files else None

    if len(files) > LIMITS["max_files"]:
        problems.append(f"file count {len(files)} > {LIMITS['max_files']}")
    if total > LIMITS["max_total_bytes"]:
        problems.append(f"total bytes {total} > {LIMITS['max_total_bytes']}")
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.stat().st_size > LIMITS["max_file_bytes"]:
            problems.append(f"file too large ({path.stat().st_size}): {rel}")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(f"unsupported resource type: {rel}")
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            problems.append(f"bytecode cache inside the package: {rel}")
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {rel}")
    for path in symlinks:
        problems.append(f"symlink: {path.relative_to(root).as_posix()}")

    # advisory-layer rule: shipped scripts must not contain refusal gates
    gate_hits = []
    refusal_patterns = tuple("".join(parts) for parts in (
        ("--", "strict"), ("fail", "-closed"), ("fail", "_closed"), ("reject", "_input"),
        ("sys.exit", "(1)")))
    for script in sorted((root / "scripts").glob("*.py")):
        text = script.read_text(encoding="utf-8")
        if "def main" not in text:
            problems.append(f"{script.name}: no main() entry point")
        if "raise SystemExit" not in text and "sys.exit(" not in text:
            problems.append(f"{script.name}: no advisory exit path")
        for pattern in refusal_patterns:
            if pattern in text:
                gate_hits.append(f"{script.name}: {pattern}")
    if gate_hits:
        problems.append("refusal gate found: " + "; ".join(gate_hits[:4]))

    # role checks: synthetic notices + illustrative notices
    for case in ("EX01", "EX02", "EX03"):
        case_dir = root / "examples" / "example-case" / case
        for rel in ("input.json", "expected/expectations.json"):
            path = case_dir / rel
            if not path.is_file():
                problems.append(f"missing example file: {case}/{rel}")
                continue
            body = path.read_text(encoding="utf-8")
            if "SYNTHETIC FIXTURE" not in body and "synthetic_notice" not in body:
                problems.append(f"{case}/{rel}: no synthetic notice")
        for arm in ("result-skill.json", "result-baseline.json"):
            path = case_dir / "illustrative" / arm
            if not path.is_file():
                problems.append(f"missing illustrative arm: {case}/{arm}")
                continue
            body = path.read_text(encoding="utf-8")
            if "illustrative" not in body.lower() and "_illustrative_notice" not in body:
                problems.append(f"{case}/{arm}: no illustrative notice")
    template = root / "resources" / "coverage-report-template.json"
    if template.is_file() and "TEMPLATE ONLY" not in template.read_text(encoding="utf-8"):
        problems.append("report template has no TEMPLATE ONLY notice")

    # frontmatter
    skill = root / "SKILL.md"
    if not skill.is_file():
        problems.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        if not re.match(r"(?s)^---\n.*?\n---\n", text):
            problems.append("SKILL.md frontmatter not well formed")
        name = re.search(r"(?m)^name\s*:\s*(\S+)", text)
        if not name or name.group(1) != "search-coverage-omission-ledger":
            problems.append(f"SKILL.md name unexpected: {name.group(1) if name else None}")

    # MANIFEST verification
    manifest = root / "MANIFEST.txt"
    manifest_ok = False
    if not manifest.is_file():
        problems.append("MANIFEST.txt missing")
    else:
        listed = {}
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                continue
            parts = line.split("  ")
            if len(parts) == 3:
                listed[parts[2]] = (parts[0], parts[1])
        expected = {rel: (sha, str(size)) for sha, size, rel in
                    (line.split("  ") for line in manifest_lines(root))}
        manifest_ok = listed == expected
        if not manifest_ok:
            missing = sorted(set(expected) - set(listed))
            extra = sorted(set(listed) - set(expected))
            changed = sorted(rel for rel in set(expected) & set(listed) if expected[rel] != listed[rel])
            problems.append(f"MANIFEST mismatch: missing={missing[:4]} extra={extra[:4]} changed={changed[:4]}")
    return {
        "package_valid": not problems,
        "files": len(files), "total_bytes": total, "biggest_file": biggest.relative_to(root).as_posix()
        if biggest else "",
        "biggest_bytes": biggest.stat().st_size if biggest else 0,
        "limits": LIMITS, "manifest_verified": manifest_ok,
        "problems": problems,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Package audit (diagnostic, exit 0).")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write-manifest", action="store_true")
    args = parser.parse_args(argv)
    if args.write_manifest:
        header = ["# MANIFEST — search-coverage-omission-ledger",
                  "# sha256  bytes  path（MANIFEST.txt 自身不列出）",
                  "# 由 tests/validate_package.py --write-manifest 生成；审计会逐行核对哈希。"]
        body = header + manifest_lines(ROOT)
        (ROOT / "MANIFEST.txt").write_text("\n".join(body) + "\n", encoding="utf-8")
    payload = audit(ROOT)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{'PASS' if payload['package_valid'] else 'FAIL'}  "
              f"{payload['files']} files / {payload['total_bytes']} bytes / "
              f"biggest {payload['biggest_bytes']} B ({payload['biggest_file']})；"
              f"MANIFEST {'verified' if payload['manifest_verified'] else 'NOT verified'}")
        for problem in payload["problems"]:
            print(f"  FAIL {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
