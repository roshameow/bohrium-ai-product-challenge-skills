#!/usr/bin/env python3
"""Validate contest package limits, text-only policy, links, and executable example."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_FILES = 50
MAX_FILE = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024
ALLOWED = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg", ""}


def main() -> None:
    errors: list[str] = []
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() or p.is_symlink())
    if len(files) > MAX_FILES:
        errors.append(f"too many files: {len(files)}")
    total = 0
    for p in files:
        rel = p.relative_to(ROOT)
        if p.is_symlink():
            errors.append(f"symlink forbidden: {rel}")
            continue
        size = p.stat().st_size
        total += size
        if size > MAX_FILE:
            errors.append(f"file too large: {rel}: {size}")
        if p.suffix.lower() not in ALLOWED:
            errors.append(f"non-text extension: {rel}")
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"not UTF-8: {rel}")
            continue
        credential_patterns = [
            r"sk-[A-Za-z0-9_-]{20,}",
            r"AKIA[0-9A-Z]{16}",
            r"(?i)(?:api[_ -]?key|password|access[_ -]?token)\s*[:=]\s*['\"][A-Za-z0-9_./+-]{16,}['\"]",
        ]
        if any(re.search(pattern, text) for pattern in credential_patterns):
            errors.append(f"possible credential: {rel}")
    if total > MAX_TOTAL:
        errors.append(f"package too large: {total}")

    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    if not skill.startswith("---\n") or "name:" not in skill.split("---", 2)[1] or "description:" not in skill.split("---", 2)[1]:
        errors.append("SKILL.md frontmatter missing name/description")
    required_mentions = ["screening_pipeline.py", "/input/case.json", "/app/output/result.json", "criteria.json", "workbook.json"]
    for needle in required_mentions:
        if needle not in skill:
            errors.append(f"SKILL.md missing invocation detail: {needle}")
    for rel in ["README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt", "references/decision-rules.md", "references/result-checklist.md", "references/workbook-schema.md", "examples/synthetic-case.json", "examples/synthetic-criteria.json", "examples/synthetic-workbook.json", "scripts/case_tool.py", "scripts/screening_pipeline.py", "tests/self_test.py"]:
        if not (ROOT / rel).is_file():
            errors.append(f"missing required resource: {rel}")

    if not errors:
        for rel in ["scripts/case_tool.py", "scripts/screening_pipeline.py", "tests/self_test.py", "tests/validate_package.py"]:
            compile((ROOT / rel).read_text(encoding="utf-8"), rel, "exec")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        subprocess.run([sys.executable, str(ROOT / "tests" / "self_test.py")], check=True, timeout=30, env=env)

    report = {"valid": not errors, "errors": errors, "files": len(files), "bytes": total, "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_FILE, "max_total_bytes": MAX_TOTAL}}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
