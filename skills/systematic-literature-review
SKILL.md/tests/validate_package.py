#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package-level checks for the Skill submission.

Verifies the platform's text-resource rules and this package's own promises:

  python3 tests/validate_package.py <package-dir>

Exit code 0 = clean.
"""

from __future__ import annotations

import os
import re
import sys

FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
MAX_FILES = 50
MAX_TOTAL_BYTES = 2_000_000
MAX_FILE_BYTES = 500_000
SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
]
REQUIRED_FILES = [
    "SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "SUBMISSION.md",
    "GITHUB_URL.txt", "scripts/slr.py", "scripts/slr_core.py",
    "references/protocol-and-criteria.md", "references/quality-appraisal.md",
    "references/failure-policy.md", "references/case-shape-matrix.md",
    "examples/minimal-example.md", "examples/synthetic-review/case.json",
    "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/_fixtures.py",
]
SKILL_SECTIONS = ["When to use", "Runtime and entry points", "What the engine derives",
                  "Output contract adaptation", "Artifacts", "Failure handling", "Limits"]


def check(package):
    problems = []
    files = [p for p in sorted(os.path.join(root, name)
                               for root, _dirs, names in os.walk(package)
                               for name in names)]
    text_files = [p for p in files]
    if len(text_files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(text_files), MAX_FILES))
    total = sum(os.path.getsize(p) for p in text_files)
    if total > MAX_TOTAL_BYTES:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL_BYTES))
    for path in files:
        rel = os.path.relpath(path, package)
        if os.path.islink(path):
            problems.append("symlink: %s" % rel)
        if os.path.getsize(path) > MAX_FILE_BYTES:
            problems.append("file too large: %s (%d bytes)" % (rel, os.path.getsize(path)))
        suffix = os.path.splitext(path)[1].lower()
        if suffix in FORBIDDEN_SUFFIXES:
            problems.append("unsupported resource type: %s" % rel)
        try:
            text = open(path, "r", encoding="utf-8").read()
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append("possible private data (%s) in %s"
                                % (pattern.pattern[:20], rel))
                break
    for rel in REQUIRED_FILES:
        if not os.path.isfile(os.path.join(package, rel)):
            problems.append("missing required file: %s" % rel)
    skill = os.path.join(package, "SKILL.md")
    if os.path.isfile(skill):
        content = open(skill, encoding="utf-8").read()
        if not content.startswith("---\n"):
            problems.append("SKILL.md has no YAML frontmatter")
        else:
            front = content.split("---", 2)[1]
            for key in ("name:", "description:"):
                if key not in front:
                    problems.append("SKILL.md frontmatter missing %r" % key)
        for section in SKILL_SECTIONS:
            if section not in content:
                problems.append("SKILL.md missing section %r" % section)
    github = os.path.join(package, "GITHUB_URL.txt")
    if os.path.isfile(github):
        first = open(github, encoding="utf-8").readline().strip()
        if not first.startswith("https://github.com/"):
            problems.append("GITHUB_URL.txt first line is not a GitHub URL")
    for path in files:
        if path.endswith(".py"):
            rel = os.path.relpath(path, package)
            try:
                compile(open(path, encoding="utf-8").read(), rel, "exec")
            except SyntaxError as exc:
                problems.append("python syntax error in %s: %s" % (rel, exc))
    # the engine must not import anything outside the standard library
    allowed = {"argparse", "csv", "datetime", "hashlib", "io", "json", "math",
               "os", "re", "sys", "time", "zlib", "resource", "shutil",
               "subprocess", "tempfile", "unittest", "traceback", "py_compile",
               "slr", "slr_core", "_fixtures", "case_shape_matrix",
               "__future__"}
    for name in ("slr.py", "slr_core.py"):
        path = os.path.join(package, "scripts", name)
        if not os.path.isfile(path):
            continue
        for line in open(path, encoding="utf-8"):
            match = re.match(r"\s*(?:import|from)\s+([A-Za-z_][\w.]*)", line)
            if match and match.group(1).split(".")[0] not in allowed:
                problems.append("non-stdlib import %r in %s" % (match.group(1), name))
    print("files=%d bytes=%d" % (len(files), total))
    return problems


def main(argv):
    package = argv[1] if len(argv) > 1 else "."
    problems = check(package)
    for problem in problems:
        print("FAIL %s" % problem)
    if problems:
        return 1
    print("PASS package validation")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
