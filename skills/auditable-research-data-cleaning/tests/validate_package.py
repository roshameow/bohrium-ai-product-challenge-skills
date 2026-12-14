#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package validator: limits, hygiene, frontmatter, compile, tests, secrets.

    python3 tests/validate_package.py           # human-readable report
    python3 tests/validate_package.py --json    # machine-readable only

Enforced here (not in prose):

* at most 50 UTF-8 text files, 500 KB each and 2 MB in total;
* every file decodes as UTF-8, uses an allowed suffix, and is not a symlink;
* no ``*.jsonl`` / ``*.ndjson`` / ``*.sha256`` resource (platform precheck);
* required package files exist and every JSON file parses;
* ``SKILL.md`` has valid YAML frontmatter with a usable name/description;
* every Python source compiles in memory;
* the behaviour suite and resource guard pass;
* no credential-shaped string and no personal absolute path is present.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)

MAX_FILES = 50
MAX_FILE_BYTES = 500000
MAX_TOTAL_BYTES = 2000000
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".py", ".yaml", ".yml", ".csv", ".tsv"}
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
REQUIRED_FILES = [
    "SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "VALIDATION.md",
    "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt",
    "scripts/clean.py", "scripts/sc_codec.py", "scripts/sc_valueparse.py",
    "scripts/sc_units.py", "scripts/sc_discover.py", "scripts/sc_engine.py",
    "scripts/sc_contract.py", "scripts/sc_deliverables.py",
    "references/cleaning-rules.md", "references/fault-catalog.md",
    "references/unit-and-qc.md", "references/contract-adaptation.md",
    "references/failure-policy.md",
    "examples/minimal-example.md",
    "examples/synthetic-cleaning/case.json",
    "examples/synthetic-cleaning/task.md",
    "tests/run_tests.py", "tests/resource_guard.py", "tests/validate_package.py",
    "tests/case_shape_matrix.py",
]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache"}

_HOME_PREFIX = "/" + "Users/"
SECRET_PATTERNS = [
    (re.compile(r"(?<![\w.])" + re.escape(_HOME_PREFIX) + r"[A-Za-z0-9._-]+"),
     "personal_absolute_path"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "aws_access_key_id"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "github_token"),
    (re.compile(r"sk-[A-Za-z0-9]{24,}"), "openai_style_key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private_key_block"),
    (re.compile(r"(?i)(api[_-]?key|secret|password|passwd|auth[_-]?token)"
                r"\s*[:=]\s*[\"'][^\"'\s]{16,}[\"']"), "credential_assignment"),
]


def walk_package():
    files = []
    problems = []
    for dirpath, dirnames, filenames in os.walk(PKG):
        for d in list(dirnames):
            if d == "__pycache__":
                problems.append("bytecode dir present: %s"
                                % os.path.relpath(os.path.join(dirpath, d), PKG))
        dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS]
        for name in sorted(filenames):
            fp = os.path.join(dirpath, name)
            rel = os.path.relpath(fp, PKG)
            if os.path.islink(fp):
                problems.append("symlink: %s" % rel)
                continue
            if name.endswith((".pyc", ".pyo")):
                problems.append("bytecode file present: %s" % rel)
                continue
            files.append(rel)
    return files, problems


def check_file(rel):
    problems = []
    fp = os.path.join(PKG, rel)
    suffix = os.path.splitext(rel)[1].lower()
    if suffix in FORBIDDEN_SUFFIXES:
        problems.append("forbidden resource type: %s" % rel)
    if suffix not in ALLOWED_SUFFIXES:
        problems.append("disallowed suffix: %s" % rel)
    size = os.path.getsize(fp)
    if size > MAX_FILE_BYTES:
        problems.append("file too large: %s (%d bytes)" % (rel, size))
    try:
        text = open(fp, "r", encoding="utf-8").read()
    except UnicodeDecodeError:
        problems.append("not UTF-8 text: %s" % rel)
        return problems, 0
    for pat, label in SECRET_PATTERNS:
        if pat.search(text):
            problems.append("%s in %s" % (label, rel))
            break
    if suffix == ".json":
        try:
            json.loads(text)
        except ValueError as exc:
            problems.append("invalid JSON: %s (%s)" % (rel, exc))
    return problems, size


def check_frontmatter():
    problems = []
    path = os.path.join(PKG, "SKILL.md")
    text = open(path, encoding="utf-8").read()
    if not text.startswith("---\n"):
        return ["SKILL.md missing YAML frontmatter"]
    end = text.find("\n---\n", 4)
    if end < 0:
        return ["SKILL.md frontmatter not closed"]
    fm = text[4:end]
    if not re.search(r"(?m)^name:\s*\S", fm):
        problems.append("SKILL.md frontmatter missing name")
    if not re.search(r"(?m)^description:\s*\S", fm):
        problems.append("SKILL.md frontmatter missing description")
    return problems


def check_manifest(files):
    import hashlib
    problems = []
    path = os.path.join(PKG, "MANIFEST.txt")
    if not os.path.isfile(path):
        return ["MANIFEST.txt missing"]
    listed = {}
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            problems.append("MANIFEST.txt malformed line")
            continue
        listed[parts[1]] = parts[0]
    for rel in files:
        if rel == "MANIFEST.txt":
            continue
        digest = hashlib.sha256(open(os.path.join(PKG, rel), "rb").read()).hexdigest()
        if listed.get(rel) != digest:
            problems.append("MANIFEST.txt mismatch: %s" % rel)
    extra = set(listed) - set(files)
    if extra:
        problems.append("MANIFEST.txt lists unknown files: %s" % sorted(extra)[:5])
    return problems


def check_compiles(files):
    problems = []
    for rel in files:
        if not rel.endswith(".py"):
            continue
        src = open(os.path.join(PKG, rel), encoding="utf-8").read()
        try:
            compile(src, rel, "exec")
        except SyntaxError as exc:
            problems.append("syntax error in %s: %s" % (rel, exc))
    return problems


def run_suite():
    problems = []
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, os.path.join(HERE, "run_tests.py")],
                          capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        problems.append("behaviour suite failed")
    guard = subprocess.run([sys.executable,
                            os.path.join(HERE, "resource_guard.py")],
                           capture_output=True, text=True, env=env)
    if guard.returncode != 0:
        problems.append("resource guard failed")
    matrix = subprocess.run([sys.executable,
                             os.path.join(HERE, "case_shape_matrix.py")],
                            capture_output=True, text=True, env=env)
    if matrix.returncode != 0:
        problems.append("case-shape matrix failed")
    return problems


def main():
    as_json = "--json" in sys.argv
    files, problems = walk_package()
    total = 0
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    for rel in files:
        fp, size = check_file(rel)
        problems.extend(fp)
        total += size
    if total > MAX_TOTAL_BYTES:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL_BYTES))
    for req in REQUIRED_FILES:
        if req not in files:
            problems.append("missing required file: %s" % req)
    problems.extend(check_frontmatter())
    problems.extend(check_compiles(files))
    problems.extend(check_manifest(files))
    problems.extend(run_suite())

    report = {"valid": not problems, "n_files": len(files),
              "total_bytes": total, "max_file_bytes": MAX_FILE_BYTES,
              "max_total_bytes": MAX_TOTAL_BYTES, "max_files": MAX_FILES,
              "problems": sorted(set(problems))}
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print("files: %d  bytes: %d" % (report["n_files"], report["total_bytes"]))
        if report["valid"]:
            print("PACKAGE VALID")
        else:
            for p in report["problems"]:
                print("  FAIL", p)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
