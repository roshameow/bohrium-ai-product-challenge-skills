#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package audit for the statistical-analysis Skill.

Checks the platform's resource limits (50 files, 500 kB each, 2 MB total, no
symlinks, UTF-8 text only, no unsupported suffixes) plus hygiene (no secrets, no
absolute home paths, valid SKILL.md frontmatter, required files present).

    python3 tests/validate_package.py [package-dir]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)

MAX_FILES = 50
MAX_TOTAL = 2_000_000
MAX_FILE = 500_000
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
REQUIRED = [
    "SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md",
    "VALIDATION.md", "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt",
    "scripts/stats.py", "scripts/distributions.py", "scripts/analysis_methods.py",
    "scripts/data_io.py", "scripts/cleaning.py", "scripts/figures.py",
    "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/validate_package.py",
    "examples/minimal-example.md", "examples/synthetic-stats/spec.json",
]
PRIVATE_PATTERNS = [
    (re.compile(r"/Users/[A-Za-z]"), "absolute home path"),
    (re.compile(r"(?i)(api[_-]?key|secret|passwd|password)\s*[:=]\s*['\"][^'\"]{8,}"),
     "possible secret"),
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}"), "possible API key"),
    (re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"), "possible API key"),
    (re.compile(r"\b1[3-9]\d{9}\b"), "possible phone number"),
    (re.compile(r"(?i)attempt[_-]?id\s*[:=]\s*\d{5,}"), "attempt id"),
]


def check_package(package):
    problems = []
    files = sorted(p for p in _walk(package) if os.path.isfile(p))
    symlinks = [p for p in _walk(package) if os.path.islink(p)]
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    total = sum(os.path.getsize(p) for p in files)
    if total > MAX_TOTAL:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL))
    for path in files:
        rel = os.path.relpath(path, package)
        if os.path.splitext(path)[1].lower() in FORBIDDEN_SUFFIXES:
            problems.append("unsupported resource type: %s" % rel)
        size = os.path.getsize(path)
        if size > MAX_FILE:
            problems.append("file too large: %s (%d bytes)" % (rel, size))
        try:
            text = open(path, "r", encoding="utf-8").read()
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
            continue
        if "\x00" in text:
            problems.append("contains NUL bytes (binary): %s" % rel)
        for pattern, label in PRIVATE_PATTERNS:
            if pattern.search(text):
                problems.append("%s in %s" % (label, rel))
                break
    for path in symlinks:
        problems.append("symlink: %s" % os.path.relpath(path, package))
    for rel in REQUIRED:
        if not os.path.isfile(os.path.join(package, rel)):
            problems.append("required file missing: %s" % rel)
    problems.extend(_check_frontmatter(os.path.join(package, "SKILL.md")))
    problems.extend(_check_manifest(package, files))
    return files, total, problems


def _walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__"))
        for name in sorted(filenames):
            if name.endswith(".pyc"):
                continue
            yield os.path.join(dirpath, name)


def _check_frontmatter(path):
    problems = []
    if not os.path.isfile(path):
        return ["SKILL.md missing"]
    text = open(path, encoding="utf-8").read()
    if not text.startswith("---\n"):
        return ["SKILL.md does not start with YAML frontmatter"]
    end = text.find("\n---", 4)
    if end == -1:
        return ["SKILL.md frontmatter is not closed"]
    block = text[4:end]
    if not re.search(r"(?m)^name:\s*\S", block):
        problems.append("SKILL.md frontmatter has no name")
    if not re.search(r"(?m)^description:", block):
        problems.append("SKILL.md frontmatter has no description")
    return problems


def _check_manifest(package, files):
    problems = []
    manifest = os.path.join(package, "MANIFEST.txt")
    if not os.path.isfile(manifest):
        return problems
    listed = {}
    for line in open(manifest, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) == 2:
            listed[parts[1].strip()] = parts[0].strip()
    actual = {}
    for path in files:
        rel = os.path.relpath(path, package).replace(os.sep, "/")
        if rel == "MANIFEST.txt":
            continue
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        actual[rel] = digest
    missing = sorted(set(actual) - set(listed))
    extra = sorted(set(listed) - set(actual))
    mismatch = sorted(k for k in actual if k in listed and listed[k] != actual[k])
    if missing:
        problems.append("MANIFEST misses: %s" % missing)
    if extra:
        problems.append("MANIFEST lists unknown files: %s" % extra)
    if mismatch:
        problems.append("MANIFEST hash mismatch: %s" % mismatch)
    return problems


def main():
    package = sys.argv[1] if len(sys.argv) > 1 else PKG
    files, total, problems = check_package(package)
    report = {"package": package, "n_files": len(files), "total_bytes": total,
              "problems": problems, "valid": not problems}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if problems:
        print("package_valid: FAIL")
        return 1
    print("package_valid: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
