#!/usr/bin/env python3
"""Package validator for the federated evidence ledger Skill.

Checks text-only packaging, file/size limits, UTF-8, symlinks, required files,
YAML frontmatter, JSON syntax, Python syntax, obvious credentials/personal
paths, session artifacts, and (by default) the self-tests.

Usage:
    python3 scripts/validate_package.py
    python3 scripts/validate_package.py --root . --skip-tests
    python3 scripts/validate_package.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024

REQUIRED_FILES = [
    "SKILL.md",
    "README.md",
    "METHOD.md",
    "OUTPUT_CONTRACT.md",
    "SUBMISSION.md",
    "GITHUB_URL.txt",
    "scripts/fedlib.py",
    "scripts/federated_search.py",
    "scripts/contract_adapter.py",
    "scripts/relevance.py",
    "scripts/validate_package.py",
    "tests/run_tests.py",
    "tests/fixtures/duplicates.json",
    "examples/synthetic-case.json",
    "examples/README.md",
    "examples/materials/case.json",
    "references/record-schema.json",
    "references/source-profiles.json",
    "references/dedup-and-merge-policy.md",
    "references/screening-and-ranking.md",
    "references/failure-and-coverage.md",
]

FORBIDDEN_PATH_PARTS = {".git", "__pycache__", ".DS_Store", "artifacts",
                        "node_modules", ".venv", "venv"}
FORBIDDEN_SUFFIXES = (".pyc", ".pyo", ".log", ".pid", ".zip", ".pdf",
                      ".docx", ".pptx", ".png", ".jpg", ".jpeg", ".gif")

# Built from fragments so this file does not match its own scanner.
PERSONAL_PATTERNS = [
    "/" + r"Users/[A-Za-z0-9._-]+",
    "/" + r"home/[A-Za-z0-9._-]+",
    r"[A-Za-z]:\\" + r"Users\\",
    "wen" + "liu",
    "bo" + "er/work",
]
SECRET_PATTERNS = [
    "gh" + r"p_[A-Za-z0-9]{30,}",
    "sk" + r"-[A-Za-z0-9]{20,}",
    "AK" + r"IA[0-9A-Z]{16}",
    "xo" + r"x[baprs]-[A-Za-z0-9-]{10,}",
    "-----BEGIN [A-Z ]*" + "PRIVATE KEY-----",
    r"(?i)(api[_-]?key|secret|password|access[_-]?token)\s*[:=]\s*[\"'][^\"']{8,}[\"']",
]
SESSION_PATTERNS = [
    "opencode" + "-events",
    "runner" + r"\.pid",
    "opencode" + r"\.child\.pid",
]


def _iter_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git"})
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "missing opening ---"
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None, "missing closing ---"
    fields = {}
    current = None
    for line in lines[1:end]:
        if not line.strip():
            continue
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            current = m.group(1)
            fields[current] = m.group(2).strip()
        elif current and line.startswith((" ", "\t")):
            fields[current] = (fields[current] + " " + line.strip()).strip()
    # strip simple YAML block scalar markers
    for key in list(fields):
        fields[key] = re.sub(r"^[>|][+-]?\s*", "", fields[key]).strip()
    body = "\n".join(lines[end + 1:]).strip()
    return {"fields": fields, "body": body}, None


def validate(root, run_tests=True):
    errors = []
    warnings = []
    files = list(_iter_files(root))
    total_bytes = 0

    if len(files) > MAX_FILES:
        errors.append("file count %d exceeds %d" % (len(files), MAX_FILES))

    rels = []
    for path in files:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        rels.append(rel)
        parts = set(rel.split("/"))
        if os.path.islink(path):
            errors.append("symlink not allowed: %s" % rel)
            continue
        if parts & FORBIDDEN_PATH_PARTS:
            errors.append("forbidden path component in %s" % rel)
        if rel.lower().endswith(FORBIDDEN_SUFFIXES):
            errors.append("non-text file suffix not allowed: %s" % rel)
        size = os.path.getsize(path)
        total_bytes += size
        if size > MAX_FILE_BYTES:
            errors.append("%s is %d bytes (limit %d)" % (rel, size, MAX_FILE_BYTES))
        try:
            with open(path, "rb") as f:
                raw = f.read()
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append("%s is not valid UTF-8: %s" % (rel, exc))
            continue
        if b"\x00" in raw:
            errors.append("%s contains NUL bytes (not text-only)" % rel)
        for pattern in PERSONAL_PATTERNS:
            if re.search(pattern, text):
                errors.append("%s contains a personal/local path pattern" % rel)
                break
        for pattern in SECRET_PATTERNS:
            if re.search(pattern, text):
                errors.append("%s contains a credential-like string" % rel)
                break
        for pattern in SESSION_PATTERNS:
            if re.search(pattern, text):
                errors.append("%s contains a session-artifact pattern" % rel)
                break
        if rel.endswith(".json"):
            try:
                json.loads(text)
            except ValueError as exc:
                errors.append("%s is not valid JSON: %s" % (rel, exc))
        if rel.endswith(".py"):
            try:
                compile(text, rel, "exec")
            except SyntaxError as exc:
                errors.append("%s has a Python syntax error: %s" % (rel, exc))

    if total_bytes > MAX_TOTAL_BYTES:
        errors.append("total size %d bytes exceeds %d" % (total_bytes, MAX_TOTAL_BYTES))

    for required in REQUIRED_FILES:
        if required not in rels:
            errors.append("required file missing: %s" % required)

    skill_path = os.path.join(root, "SKILL.md")
    if os.path.exists(skill_path):
        with open(skill_path, encoding="utf-8") as f:
            text = f.read()
        parsed, err = _parse_frontmatter(text)
        if err:
            errors.append("SKILL.md frontmatter: %s" % err)
        else:
            name = parsed["fields"].get("name", "")
            desc = parsed["fields"].get("description", "")
            if not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", name):
                errors.append("SKILL.md name is not valid lower-kebab-case: %r" % name)
            elif len(name) > 64:
                errors.append("SKILL.md name exceeds 64 characters")
            if not desc:
                errors.append("SKILL.md description is empty")
            elif len(desc) > 1024:
                warnings.append("SKILL.md description is longer than 1024 characters")
            if not parsed["body"]:
                errors.append("SKILL.md body is empty")

    github_path = os.path.join(root, "GITHUB_URL.txt")
    if os.path.exists(github_path):
        with open(github_path, encoding="utf-8") as f:
            first = f.readline().strip()
        if not re.match(r"^https://github\.com/[^\s]+$", first):
            errors.append("GITHUB_URL.txt first line is not an https GitHub URL")

    if run_tests and not errors:
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        test_path = os.path.join(root, "tests", "run_tests.py")
        proc = subprocess.run([sys.executable, test_path], cwd=root,
                              capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            errors.append("self-tests failed:\n%s\n%s" %
                          (proc.stdout[-2000:], proc.stderr[-2000:]))
        else:
            tail = proc.stderr.strip().splitlines()
            summary = next((line for line in reversed(tail) if line.startswith("Ran ")),
                           "self-tests passed")
            warnings.append(summary)

    return {
        "ok": not errors,
        "root": os.path.abspath(root),
        "files": len(files),
        "total_bytes": total_bytes,
        "max_file_bytes": max((os.path.getsize(p) for p in files), default=0),
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = validate(args.root, run_tests=not args.skip_tests)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("package: %s" % report["root"])
        print("files: %d, total: %d bytes, largest: %d bytes" %
              (report["files"], report["total_bytes"], report["max_file_bytes"]))
        for warning in report["warnings"]:
            print("WARN: %s" % warning)
        for error in report["errors"]:
            print("FAIL: %s" % error)
        print("RESULT: %s" % ("PASS" if report["ok"] else "FAIL"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
