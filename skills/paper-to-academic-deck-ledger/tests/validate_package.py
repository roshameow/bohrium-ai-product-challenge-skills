#!/usr/bin/env python3
"""Package audit: MANIFEST hashes, limits, hygiene and frontmatter (advisory, exit 0).

Usage:
  python3 tests/validate_package.py [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG / "scripts"))
sys.dont_write_bytecode = True

import _common as C  # noqa: E402
import precheck as PRE  # noqa: E402

FORBIDDEN = {".jsonl", ".ndjson", ".sha256", ".pyc"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    problems: list[str] = []
    files = sorted(p for p in PKG.rglob("*") if p.is_file())
    total = sum(p.stat().st_size for p in files)
    largest = max(((p.relative_to(PKG).as_posix(), p.stat().st_size) for p in files),
                  key=lambda t: t[1], default=("", 0))
    if len(files) > 50:
        problems.append(f"file count {len(files)} > 50")
    if total > 2_000_000:
        problems.append(f"total bytes {total} > 2000000")
    if largest[1] > 500_000:
        problems.append(f"largest file {largest[0]} = {largest[1]} > 500000")
    for p in files:
        rel = p.relative_to(PKG).as_posix()
        if p.suffix.lower() in FORBIDDEN:
            problems.append(f"forbidden resource type: {rel}")
        if "__pycache__" in rel:
            problems.append(f"forbidden directory: {rel}")
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8: {rel}")
    symlinks = [p.relative_to(PKG).as_posix() for p in PKG.rglob("*") if p.is_symlink()]
    if symlinks:
        problems.append(f"symlinks: {symlinks[:3]}")

    manifest = PKG / "MANIFEST.txt"
    manifest_rows, checked, mismatches = 0, 0, []
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            manifest_rows += 1
            digest, _, rel = line.partition("  ")
            p = PKG / rel.strip()
            if not p.is_file():
                mismatches.append(f"missing {rel}")
                continue
            checked += 1
            if hashlib.sha256(p.read_bytes()).hexdigest() != digest.strip():
                mismatches.append(f"hash mismatch {rel}")
        if mismatches:
            problems.append(f"manifest mismatches: {mismatches[:3]}")
    else:
        problems.append("MANIFEST.txt missing")

    fm = PRE.frontmatter(PKG / "SKILL.md")
    if not fm.get("name") or len(fm.get("description", "")) < 40:
        problems.append("SKILL.md frontmatter incomplete")
    policy = C.load_policy()
    if fm.get("name") != policy["skill_name"]:
        problems.append("frontmatter name != policy skill_name")
    missing_constants = PRE.published_constants(policy, (PKG / "SKILL.md").read_text(encoding="utf-8"))
    if missing_constants:
        problems.append(f"constants not published: {missing_constants[:4]}")

    ex_dir = PKG / "examples" / "example-case"
    unlabelled = []
    if ex_dir.is_dir():
        for p in sorted(ex_dir.rglob("*.json")):
            text = p.read_text(encoding="utf-8")
            if ("_illustrative_notice" not in text and "synthetic_notice" not in text
                    and "golden" not in p.name and "input.json" not in p.name):
                unlabelled.append(p.relative_to(PKG).as_posix())
    if unlabelled:
        problems.append(f"unlabelled example outputs: {unlabelled[:3]}")

    report = {"schema": "package-audit/v1", "package_valid": "PASS" if not problems else "FAIL",
              "files": len(files), "bytes": total, "largest": {"path": largest[0], "bytes": largest[1]},
              "symlinks": len(symlinks), "manifest_rows": manifest_rows, "manifest_hashes_hit": checked,
              "problems": problems}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"package_valid: {report['package_valid']}  files={len(files)} bytes={total} "
              f"largest={largest[0]} ({largest[1]} B) manifest_rows={manifest_rows} hit={checked}")
        for p in problems:
            print(f"  PROBLEM {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
