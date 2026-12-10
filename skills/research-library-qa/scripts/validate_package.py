#!/usr/bin/env python3
"""Validate the exact submitted Skill package. Standard library only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
REQUIRED = {"SKILL.md", "README.md", "SUBMISSION.md", "GITHUB_URL.txt",
            "scripts/rlqa.py", "scripts/validate_package.py", "tests/run_tests.py"}
FORBIDDEN_SUFFIXES = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls",
                      ".xlsx", ".zip", ".gz", ".png", ".jpg", ".jpeg",
                      ".gif", ".webp", ".pyc"}
SENSITIVE = [
    ("personal_path", re.compile(r"/Users/[A-Za-z0-9._-]+|[A-Za-z]:\\\\Users\\\\")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("assigned_secret", re.compile(
        r"(?i)(?:api[_ -]?key|access[_ -]?token|secret|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}")),
]


def validate(root: Path):
    errors, warnings, rows = [], [], []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if any(part in {".git", "__pycache__", ".pytest_cache"} for part in path.parts):
            errors.append({"code": "E_CACHE_OR_VCS", "path": rel})
            continue
        if path.is_symlink():
            errors.append({"code": "E_SYMLINK", "path": rel})
            continue
        if not path.is_file():
            continue
        raw = path.read_bytes()
        row = {"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        rows.append(row)
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            errors.append({"code": "E_BINARY_SUFFIX", "path": rel})
        if len(raw) > MAX_FILE_BYTES:
            errors.append({"code": "E_FILE_TOO_LARGE", "path": rel, "bytes": len(raw)})
        if b"\x00" in raw:
            errors.append({"code": "E_NUL_BYTE", "path": rel})
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append({"code": "E_NOT_UTF8", "path": rel})
            continue
        for category, pattern in SENSITIVE:
            if pattern.search(text):
                errors.append({"code": "E_SENSITIVE_" + category.upper(), "path": rel})
        if rel in {"examples/case.example.json", "examples/answers.example.json",
                   "examples/conflicts.example.json", "examples/README.md"}:
            if "synthetic" not in text.lower():
                warnings.append({"code": "W_EXAMPLE_LABEL", "path": rel,
                                 "detail": "published example entry point must say synthetic"})
    found = {row["path"] for row in rows}
    for rel in sorted(REQUIRED - found):
        errors.append({"code": "E_REQUIRED_MISSING", "path": rel})
    if len(rows) > MAX_FILES:
        errors.append({"code": "E_TOO_MANY_FILES", "count": len(rows)})
    total = sum(row["bytes"] for row in rows)
    if total > MAX_TOTAL_BYTES:
        errors.append({"code": "E_PACKAGE_TOO_LARGE", "bytes": total})

    skill = root / "SKILL.md"
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---\n" not in text[4:]:
            errors.append({"code": "E_SKILL_FRONTMATTER", "path": "SKILL.md"})
        else:
            front = text.split("\n---\n", 1)[0]
            if not re.search(r"(?m)^name:\s*research-library-qa\s*$", front):
                errors.append({"code": "E_SKILL_NAME", "path": "SKILL.md"})
            if not re.search(r"(?m)^description:\s*\S.+$", front):
                errors.append({"code": "E_SKILL_DESCRIPTION", "path": "SKILL.md"})

    url = root / "GITHUB_URL.txt"
    expected = ("https://github.com/roshameow/bohrium-ai-product-challenge-skills/"
                "tree/main/skills/research-library-qa")
    if url.is_file() and url.read_text(encoding="utf-8").splitlines()[0].strip() != expected:
        errors.append({"code": "E_GITHUB_URL", "path": "GITHUB_URL.txt"})

    manifest_lines = ["%s  %s" % (row["sha256"], row["path"]) for row in rows
                      if row["path"] != "MANIFEST.txt"]
    manifest_path = root / "MANIFEST.txt"
    if manifest_path.is_file():
        actual = manifest_path.read_text(encoding="utf-8").splitlines()
        if actual != manifest_lines:
            errors.append({"code": "E_MANIFEST_MISMATCH", "path": "MANIFEST.txt"})
    return {"all_pass": not errors, "errors": errors, "warnings": warnings,
            "counts": {"files": len(rows), "bytes": total,
                       "max_file_bytes": max([r["bytes"] for r in rows] or [0])},
            "files": rows, "manifest_lines": manifest_lines}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--json-out")
    args = ap.parse_args()
    report = validate(Path(args.root).resolve())
    text = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.json_out:
        Path(args.json_out).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
