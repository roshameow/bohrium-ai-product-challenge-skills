#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package audit for the research-topic / novelty Skill.

Checks the platform's Skill-resource rules, the stdlib-only and offline claims,
SKILL.md frontmatter, forbidden resource types, private data and the manifest.

    python3 tests/validate_package.py [package-dir]

Exit 0 prints ``package_valid: PASS``; exit 1 lists every violation.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import py_compile
import re
import sys
import tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
MAX_FILES = 50
MAX_TOTAL = 2_000_000
MAX_FILE = 500_000
FORBIDDEN_SUFFIX = (".jsonl", ".ndjson", ".sha256")
STDLIB_OK = {
    "__future__", "argparse", "ast", "csv", "hashlib", "html", "io", "json", "math", "os",
    "re", "subprocess", "sys", "tempfile", "textwrap", "unicodedata",
    "zipfile", "zlib", "collections", "dataclasses", "itertools", "shutil",
    "pathlib", "typing", "time", "random", "string", "difflib", "statistics",
    "functools", "operator", "copy", "enum", "traceback", "warnings",
}
SECRET_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}"), "api key"),
    (re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"), "policy key"),
    (re.compile(r"(?i)(api[_-]?key|secret|password)\s*[:=]\s*['\"][^'\"]{8,}"),
     "credential assignment"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "phone number"),
    (re.compile(r"/Users/[A-Za-z0-9._-]+"), "private absolute path"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{20,}"), "bearer token"),
]
REQUIRED = ["SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md",
            "VALIDATION.md", "SUBMISSION.md", "MANIFEST.txt", "GITHUB_URL.txt",
            "scripts/assess.py", "scripts/textutil.py", "scripts/sources.py",
            "scripts/decompose.py", "scripts/novelty.py",
            "scripts/feasibility.py", "scripts/contract.py",
            "tests/run_tests.py", "tests/case_shape_matrix.py",
            "examples/synthetic-topic/case.json"]


def audit(root):
    problems = []
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            files.append(os.path.join(dirpath, name))
    rel = [os.path.relpath(path, root) for path in files]
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    total = sum(os.path.getsize(path) for path in files)
    if total > MAX_TOTAL:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL))
    for path in files:
        name = os.path.relpath(path, root)
        size = os.path.getsize(path)
        if size > MAX_FILE:
            problems.append("file too large (%d > %d): %s"
                            % (size, MAX_FILE, name))
        if os.path.islink(path):
            problems.append("symlink: %s" % name)
        if path.lower().endswith(FORBIDDEN_SUFFIX):
            problems.append("forbidden resource type: %s" % name)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % name)
            continue
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append("%s found in %s" % (label, name))
        if name.startswith("scripts/") and name.endswith(".py"):
            try:
                tree = ast.parse(text)
            except SyntaxError as exc:
                problems.append("syntax error in %s: %s" % (name, exc))
                continue
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module.split(".")[0]]
                for module in modules:
                    if module in ("socket", "urllib", "http", "requests",
                                  "ssl", "ftplib", "telnetlib", "asyncio"):
                        problems.append("network-capable import %r in %s"
                                        % (module, name))
                    elif module not in STDLIB_OK and module not in (
                            "textutil", "lexicon", "sources", "decompose",
                            "novelty", "feasibility", "contract", "review"):
                        problems.append("non-stdlib import %r in %s"
                                        % (module, name))
            try:
                py_compile.compile(path, cfile=tempfile.mktemp(),
                                   doraise=True)
            except py_compile.PyCompileError as exc:
                problems.append("does not compile: %s: %s" % (name, exc))
    for required in REQUIRED:
        if required not in rel:
            problems.append("required file missing: %s" % required)
    skill = os.path.join(root, "SKILL.md")
    if os.path.exists(skill):
        text = open(skill, encoding="utf-8").read()
        if not text.startswith("---"):
            problems.append("SKILL.md has no YAML frontmatter")
        else:
            end = text.find("\n---", 3)
            front = text[3:end] if end > 0 else ""
            if not re.search(r"(?m)^name:\s*\S+", front):
                problems.append("SKILL.md frontmatter has no name")
            if not re.search(r"(?m)^description:", front):
                problems.append("SKILL.md frontmatter has no description")
            name_match = re.search(r"(?m)^name:\s*([A-Za-z0-9._-]+)", front)
            if name_match and not re.match(r"^[a-z0-9][a-z0-9-]{1,63}$",
                                           name_match.group(1)):
                problems.append("SKILL.md name is not a lowercase slug: %s"
                                % name_match.group(1))
    manifest = os.path.join(root, "MANIFEST.txt")
    if os.path.exists(manifest):
        listed = {}
        for line in open(manifest, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                listed[parts[-1]] = parts[0]
        actual = {name: hashlib.sha256(open(os.path.join(root, name), "rb")
                                       .read()).hexdigest()
                  for name in rel if name != "MANIFEST.txt"}
        for name, digest in actual.items():
            if name not in listed:
                problems.append("manifest missing: %s" % name)
            elif listed[name] != digest:
                problems.append("manifest hash mismatch: %s" % name)
        for name in listed:
            if name not in actual:
                problems.append("manifest lists absent file: %s" % name)
    github = os.path.join(root, "GITHUB_URL.txt")
    if os.path.exists(github):
        first = open(github, encoding="utf-8").read().strip().splitlines()
        if not first or not first[0].startswith("https://github.com/"):
            problems.append("GITHUB_URL.txt first line is not a GitHub URL")
    return problems, {"files": len(files), "bytes": total,
                      "largest": max((os.path.getsize(p) for p in files),
                                     default=0)}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else PKG
    problems, stats = audit(root)
    print(json.dumps({"package": os.path.abspath(root), **stats},
                     ensure_ascii=False))
    if problems:
        for problem in sorted(set(problems)):
            print("FAIL:", problem)
        print("package_valid: FAIL (%d problems)" % len(set(problems)))
        return 1
    print("package_valid: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
