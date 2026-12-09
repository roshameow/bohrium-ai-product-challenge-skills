#!/usr/bin/env python3
"""Validate Harbor text-package limits and basic hygiene."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg", ""}
SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|access[_-]?token|secret|password)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bgh[opsu]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
]


def main() -> int:
    errors = []
    files = [p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    if len(files) > 50:
        errors.append(f"file count {len(files)} exceeds 50")
    total = 0
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if path.is_symlink():
            errors.append(f"symlink not allowed: {rel}")
            continue
        size = path.stat().st_size
        total += size
        if size > 500 * 1024:
            errors.append(f"file exceeds 500KB: {rel}")
        if path.suffix.lower() not in ALLOWED and path.name != "LICENSE":
            errors.append(f"unsupported extension: {rel}")
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as exc:
            errors.append(f"not UTF-8 text: {rel}: {exc}")
            continue
        if path.suffix.lower() == ".json":
            try:
                json.loads(text)
            except Exception as exc:
                errors.append(f"invalid JSON: {rel}: {exc}")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append(f"possible credential in {rel}")
    if total > 2 * 1024 * 1024:
        errors.append(f"total size {total} exceeds 2MB")
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8") if (ROOT / "SKILL.md").exists() else ""
    if not re.match(r"^---\nname: [a-z0-9-]+\ndescription: .+\n---\n", skill):
        errors.append("SKILL.md frontmatter is missing or invalid")
    required = ["SKILL.md", "SUBMISSION.md", "README.md", "GITHUB_URL.txt"]
    for name in required:
        if not (ROOT / name).is_file():
            errors.append(f"missing required package file: {name}")
    report = {"valid": not errors, "file_count": len(files), "total_bytes": total, "errors": errors}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
