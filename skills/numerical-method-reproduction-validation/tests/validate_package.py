#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package validator: limits, hygiene, frontmatter, compile, tests, secrets.

    python3 tests/validate_package.py           # human-readable report
    python3 tests/validate_package.py --json    # machine-readable only

Checks enforced here (not in prose):

* at most 50 UTF-8 text files, 500 KB each and 2 MB in total;
* every file decodes as UTF-8 and uses an allowed text suffix;
* no symbolic links and no bytecode/`__pycache__` artifacts;
* required package files exist and JSON/JSONL files parse;
* `SKILL.md` has valid YAML frontmatter with a usable name and description;
* every Python source compiles in memory;
* the behaviour suite passes without writing inside the package;
* no credential-shaped string and no personal absolute path is present.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".jsonl", ".py", ".yaml", ".yml",
                    ".csv", ".tsv", ".sha256"}
REQUIRED_FILES = [
    "SKILL.md",
    "README.md",
    "METHOD.md",
    "OUTPUT_CONTRACT.md",
    "VALIDATION.md",
    "SUBMISSION.md",
    "GITHUB_URL.txt",
    "scripts/numerics.py",
    "scripts/run_probe.py",
    "references/parameter-provenance-rules.md",
    "references/tolerance-and-attribution-rules.md",
    "references/contract-adaptation.md",
    "references/failure-policy.md",
    "references/environment-snapshot.md",
    "references/reducer-reference.md",
    "references/multiple-methods-and-convergence.md",
    "references/tolerance-sensitivity.md",
    "references/reproducibility-and-replay.md",
    "references/case-shape-matrix.md",
    "examples/minimal-example.md",
    "examples/synthetic-numerics/case.json",
    "examples/synthetic-numerics/spec.json",
    "tests/run_tests.py",
    "tests/case_shape_matrix.py",
    "tests/validate_package.py",
]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache"}

_HOME_PREFIX = "/" + "Users/"
SECRET_PATTERNS = [
    (re.compile(r"(?<![\w.])" + re.escape(_HOME_PREFIX) + r"[A-Za-z0-9._-]+"),
     "personal_absolute_path"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "aws_access_key_id"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "github_token"),
    (re.compile(r"sk-[A-Za-z0-9]{24,}"), "openai_style_key"),
    (re.compile(r"xox[aboprs]-[A-Za-z0-9-]{10,}"), "slack_token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private_key_block"),
    (re.compile(r"(?i)(api[_-]?key|secret|password|passwd|auth[_-]?token)"
                r"\s*[:=]\s*[\"'][^\"'\s]{16,}[\"']"), "credential_assignment"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{24,}"), "bearer_token"),
]


def walk_package():
    files, problems = [], []
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = sorted(dirnames)
        for name in sorted(dirnames):
            if name in SKIP_DIRS:
                problems.append("forbidden directory present: %s"
                                % os.path.relpath(os.path.join(dirpath, name), PKG))
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            files.append((os.path.relpath(full, PKG).replace(os.sep, "/"), full))
    return sorted(files), problems


def check_limits(files):
    errors, warnings = [], []
    total = sum(os.path.getsize(full) for _rel, full in files)
    if len(files) > MAX_FILES:
        errors.append("file count %d exceeds %d" % (len(files), MAX_FILES))
    if total > MAX_TOTAL_BYTES:
        errors.append("total bytes %d exceed %d" % (total, MAX_TOTAL_BYTES))
    largest = []
    for rel, full in files:
        size = os.path.getsize(full)
        largest.append((size, rel))
        if size > MAX_FILE_BYTES:
            errors.append("%s is %d bytes (> %d)" % (rel, size, MAX_FILE_BYTES))
    largest.sort(reverse=True)
    return {"files": len(files), "bytes": total,
            "limits": {"max_files": MAX_FILES,
                       "max_file_bytes": MAX_FILE_BYTES,
                       "max_total_bytes": MAX_TOTAL_BYTES},
            "largest": largest[:5]}, errors, warnings


def check_files(files):
    errors, warnings, texts = [], [], {}
    for rel, full in files:
        if os.path.islink(full):
            errors.append("symlink not allowed: %s" % rel)
            continue
        suffix = os.path.splitext(rel)[1].lower()
        if suffix not in ALLOWED_SUFFIXES:
            errors.append("%s has a non-text suffix %r" % (rel, suffix))
            continue
        try:
            with open(full, "rb") as handle:
                raw = handle.read()
        except OSError as exc:
            errors.append("cannot read %s: %s" % (rel, exc.__class__.__name__))
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append("%s is not valid UTF-8: %s" % (rel, exc))
            continue
        if "\x00" in text:
            errors.append("%s contains a NUL byte" % rel)
        texts[rel] = text
        if suffix == ".json":
            try:
                json.loads(text)
            except ValueError as exc:
                errors.append("%s is not valid JSON: %s" % (rel, exc))
        elif suffix == ".jsonl":
            for number, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    json.loads(line)
                except ValueError as exc:
                    errors.append("%s line %d is not valid JSON: %s"
                                  % (rel, number, exc))
    return texts, errors, warnings


def check_required(files):
    rels = {rel for rel, _full in files}
    return ["required file missing: %s" % rel for rel in REQUIRED_FILES
            if rel not in rels]


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None, "SKILL.md does not start with a YAML frontmatter fence"
    lines = text.splitlines()
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return None, "SKILL.md frontmatter is not closed"
    data, key = {}, None
    for line in lines[1:end]:
        if not line.strip():
            continue
        if re.match(r"^[A-Za-z_][\w-]*\s*:", line):
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            data[key] = "" if value in (">", ">-", "|", "|-", "") else value.strip("\"'")
        elif key and line.startswith((" ", "\t")):
            data[key] = (data.get(key, "") + " " + line.strip()).strip()
    return data, None


def check_skill(texts):
    errors, warnings = [], []
    text = texts.get("SKILL.md")
    if text is None:
        return ["SKILL.md is missing"], []
    data, problem = parse_frontmatter(text)
    if problem:
        return [problem], []
    name = data.get("name", "")
    description = data.get("description", "")
    if not re.match(r"^[a-z0-9][a-z0-9-]{1,62}$", name):
        errors.append("frontmatter name %r is not a lowercase slug" % name)
    if len(description) < 60:
        errors.append("frontmatter description is too short to be useful (%d chars)"
                      % len(description))
    if "numerical" not in (name + " " + description).lower():
        warnings.append("frontmatter does not mention numerical methods")
    body = text.split("---", 2)[-1]
    for needle in ("scripts/numerics.py", "output_contract", "/app/output",
                   "/app/work", "prepare", "run", "finalize", "validate",
                   "run_probe.py"):
        if needle not in body:
            errors.append("SKILL.md body does not document %r" % needle)
    return errors, warnings


def check_python(files):
    errors = []
    for rel, full in files:
        if not rel.endswith(".py"):
            continue
        with open(full, encoding="utf-8") as handle:
            source = handle.read()
        try:
            compile(source, rel, "exec")
        except SyntaxError as exc:
            errors.append("%s does not compile: %s" % (rel, exc))
    return errors


def check_secrets(texts):
    errors = []
    for rel, text in sorted(texts.items()):
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append("%s contains a %s-shaped string" % (rel, label))
    return errors


def _snapshot():
    snapshot = set()
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        for name in filenames:
            snapshot.add(os.path.relpath(os.path.join(dirpath, name),
                                         PKG).replace(os.sep, "/"))
    return snapshot


def run_suite():
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    before = _snapshot()
    try:
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(HERE, "run_tests.py")],
            capture_output=True, text=True, timeout=900, cwd=PKG, env=env)
    except subprocess.TimeoutExpired:
        return ["behaviour suite timed out after 900s"], ""
    after = _snapshot()
    errors = []
    if proc.returncode != 0:
        errors.append("behaviour suite failed with exit %d" % proc.returncode)
        tail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-1500:]
        errors.append("suite output tail: " + " ".join(tail.split()))
    elif "self_test: PASS" not in proc.stdout:
        errors.append("behaviour suite did not report self_test: PASS")
    if before != after:
        errors.append("test run modified the package file set (added=%s removed=%s)"
                      % (sorted(after - before)[:5], sorted(before - after)[:5]))
    return errors, (proc.stdout or "").strip()


def run_matrix():
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    before = _snapshot()
    try:
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(HERE, "case_shape_matrix.py")],
            capture_output=True, text=True, timeout=900, cwd=PKG, env=env)
    except subprocess.TimeoutExpired:
        return ["case-shape matrix timed out after 900s"], ""
    after = _snapshot()
    errors = []
    if proc.returncode != 0:
        errors.append("case-shape matrix failed with exit %d" % proc.returncode)
        tail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-1500:]
        errors.append("matrix output tail: " + " ".join(tail.split()))
    elif "case_shape_matrix:" not in proc.stdout:
        errors.append("case-shape matrix did not report a summary")
    if before != after:
        errors.append("matrix modified the package file set")
    last = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else ""
    return errors, last


def main():
    json_only = "--json" in sys.argv
    files, dir_problems = walk_package()
    limits, limit_errors, warnings = check_limits(files)
    texts, file_errors, more_warnings = check_files(files)
    warnings.extend(more_warnings)
    errors = []
    errors.extend(dir_problems)
    errors.extend(limit_errors)
    errors.extend(file_errors)
    errors.extend(check_required(files))
    skill_errors, skill_warnings = check_skill(texts)
    errors.extend(skill_errors)
    warnings.extend(skill_warnings)
    errors.extend(check_python(files))
    errors.extend(check_secrets(texts))
    suite_errors, suite_output = run_suite()
    errors.extend(suite_errors)
    matrix_errors, matrix_output = run_matrix()
    errors.extend(matrix_errors)

    files_after, dir_after = walk_package()
    errors.extend(dir_after)
    stale = [rel for rel, _full in files_after
             if rel.endswith((".pyc", ".pyo")) or "__pycache__" in rel]
    if stale:
        errors.append("bytecode artifacts present after the suite: %s" % stale[:5])
    if len(files_after) != len(files):
        errors.append("file count changed during validation: %d -> %d"
                      % (len(files), len(files_after)))

    report = {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "files": len(files_after),
        "bytes": limits["bytes"],
        "limits": limits["limits"],
        "largest_files": [{"path": rel, "bytes": size}
                          for size, rel in limits["largest"]],
        "required_files": len(REQUIRED_FILES),
        "behaviour_suite": (suite_output.splitlines()[-1]
                            if suite_output else None),
        "case_shape_matrix": matrix_output or None,
        "skill_frontmatter": "parsed",
    }
    if json_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("package: %s" % PKG)
        print("files: %d / %d" % (report["files"], MAX_FILES))
        print("bytes: %d / %d (largest %s = %d bytes)"
              % (report["bytes"], MAX_TOTAL_BYTES,
                 limits["largest"][0][1] if limits["largest"] else "-",
                 limits["largest"][0][0] if limits["largest"] else 0))
        print("behaviour suite: %s" % (report["behaviour_suite"] or "not run"))
        print("case-shape matrix: %s" % (report["case_shape_matrix"] or "not run"))
        for warning in warnings:
            print("warning: %s" % warning)
        if errors:
            for error in errors:
                print("error: %s" % error)
            print("package_valid: FAIL")
        else:
            print("package_valid: PASS")
        print(json.dumps({"valid": report["valid"], "files": report["files"],
                          "bytes": report["bytes"],
                          "limits": report["limits"]}, ensure_ascii=False))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
