#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package-level checks for the systematic-literature-review Skill package.

Every limit, required file and secret pattern is read from the single constant
source `references/policy.json`.  Exit code 0 = clean, 1 = violations.

    python3 -X utf8 tests/validate_package.py <package-dir>
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PACKAGE = os.path.dirname(HERE)


def load_policy(package):
    with open(os.path.join(package, "references", "policy.json"),
              "r", encoding="utf-8") as handle:
        return json.load(handle)


def check(package):
    problems = []
    source = load_policy(package)
    limits = source.get("package") or {}
    files = []
    for root, dirs, names in os.walk(package):
        dirs.sort()
        for name in sorted(names):
            files.append(os.path.join(root, name))
    if len(files) > limits.get("max_files", 0):
        problems.append("file count %d > %d" % (len(files), limits.get("max_files")))
    total = 0
    for path in files:
        rel = os.path.relpath(path, package).replace(os.sep, "/")
        size = os.path.getsize(path)
        total += size
        if os.path.islink(path):
            problems.append("symlink: %s" % rel)
        if size > limits.get("max_file_bytes", 0):
            problems.append("file too large: %s (%d bytes)" % (rel, size))
        suffix = os.path.splitext(path)[1].lower()
        if suffix in set(limits.get("forbidden_suffixes") or []):
            problems.append("unsupported resource type: %s" % rel)
        if "__pycache__" in rel.split("/") or suffix == ".pyc":
            problems.append("cache artifact in package: %s" % rel)
        try:
            text = open(path, "r", encoding="utf-8").read()
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
            continue
        if rel != "MANIFEST.txt":
            for pattern in limits.get("secret_patterns") or []:
                if re.search(pattern, text):
                    problems.append("possible private data (%s) in %s"
                                    % (pattern[:22], rel))
                    break
    if total > limits.get("max_total_bytes", 0):
        problems.append("total bytes %d > %d" % (total, limits.get("max_total_bytes")))
    for rel in limits.get("required_files") or []:
        if not os.path.isfile(os.path.join(package, rel)):
            problems.append("missing required file: %s" % rel)
    skill = os.path.join(package, "SKILL.md")
    if os.path.isfile(skill):
        content = open(skill, "r", encoding="utf-8").read()
        if not content.startswith("---\n"):
            problems.append("SKILL.md has no YAML frontmatter")
        else:
            front = content.split("---", 2)[1]
            for key in ("name:", "description:"):
                if key not in front:
                    problems.append("SKILL.md frontmatter missing %r" % key)
            expected_name = limits.get("expected_skill_name")
            if expected_name and ("name: %s" % expected_name) not in front:
                problems.append("SKILL.md frontmatter name != %s" % expected_name)
        for section in limits.get("skill_sections") or []:
            if section not in content:
                problems.append("SKILL.md missing section %r" % section)
    github = os.path.join(package, "GITHUB_URL.txt")
    if os.path.isfile(github):
        first = open(github, "r", encoding="utf-8").readline().strip()
        expected = limits.get("github_url")
        if expected and first != expected:
            problems.append("GITHUB_URL.txt first line != %s" % expected)
        if not first.startswith("https://github.com/"):
            problems.append("GITHUB_URL.txt first line is not a GitHub URL")
    for path in files:
        if path.endswith(".py"):
            rel = os.path.relpath(path, package)
            try:
                compile(open(path, "r", encoding="utf-8").read(), rel, "exec")
            except SyntaxError as exc:
                problems.append("python syntax error in %s: %s" % (rel, exc))
    allowed = {"argparse", "copy", "csv", "datetime", "hashlib", "io", "json",
               "math", "os", "re", "resource", "shutil", "subprocess", "sys",
               "tempfile", "time", "traceback", "unittest", "zlib", "slr",
               "slr_core", "_fixtures", "case_shape_matrix", "evaluate_result",
               "__future__"}
    for name in ("slr.py", "slr_core.py", "precheck.py", "self_test.py",
                 "resource_guard.py", "ab_harness.py", "evaluate_result.py"):
        path = os.path.join(package, "scripts", name)
        if not os.path.isfile(path):
            continue
        for line in open(path, "r", encoding="utf-8"):
            match = re.match(r"\s*(?:import|from)\s+([A-Za-z_][\w.]*)", line)
            if match and match.group(1).split(".")[0] not in allowed:
                problems.append("non-stdlib import %r in %s" % (match.group(1), name))
    print("files=%d bytes=%d" % (len(files), total))
    return problems


def main(argv):
    package = argv[1] if len(argv) > 1 else DEFAULT_PACKAGE
    problems = check(package)
    for problem in problems:
        print("FAIL %s" % problem)
    if problems:
        return 1
    print("PASS package validation")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
