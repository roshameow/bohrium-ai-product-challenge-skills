#!/usr/bin/env python3
"""Validate submission-package limits and basic text hygiene."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ALLOWED = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg", ""}
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(?:sk|ghp|github_pat|hht)_[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"(?i)\b(?:api[_ -]?key|password|access[_ -]?token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = []
    files = sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    if symlinks:
        problems.append(f"symlinks are not allowed: {symlinks}")
    if len(files) > 50:
        problems.append(f"too many files: {len(files)}")
    total = sum(p.stat().st_size for p in files)
    if total > 2 * 1024 * 1024:
        problems.append(f"package exceeds 2 MiB: {total}")
    for p in files:
        rel = p.relative_to(root)
        if p.suffix.lower() not in ALLOWED:
            problems.append(f"disallowed extension: {rel}")
        if p.stat().st_size > 500 * 1024:
            problems.append(f"file exceeds 500 KiB: {rel}")
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {rel}")
            continue
        for rx in SECRET_PATTERNS:
            if rx.search(text):
                problems.append(f"possible credential in {rel}: {rx.pattern}")
        if p.suffix.lower() == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                problems.append(f"invalid JSON {rel}: {exc}")
    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", skill, re.S)
    if not m:
        problems.append("SKILL.md lacks YAML frontmatter")
    else:
        front = m.group(1)
        if not re.search(r"^name:\s*[a-z0-9-]+\s*$", front, re.M):
            problems.append("frontmatter name is missing or invalid")
        if not re.search(r"^description:\s*\S.+$", front, re.M):
            problems.append("frontmatter description is missing")
    for required in ("SKILL.md", "SUBMISSION.md", "README.md"):
        if not (root / required).is_file():
            problems.append(f"missing required file: {required}")
    report = {"files": len(files), "bytes": total, "valid": not problems, "problems": problems}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
