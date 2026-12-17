#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_package.py -- audit the Skill package itself.

    python3 -B tests/validate_package.py            # audit
    python3 -B tests/validate_package.py --write-manifest   # regenerate MANIFEST.txt

Checks the platform's Skill-resource limits and the package's own promises:
file count / size / total, no symlinks, UTF-8 text only, no forbidden suffixes,
no private paths or secrets, valid SKILL.md frontmatter, every required file
present, and MANIFEST.txt matching the actual bytes on disk.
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
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".pyc", ".zip", ".png", ".pdf"}
REQUIRED = [
    "SKILL.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "VALIDATION.md",
    "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt",
    "config/thresholds.json",
    "references/thresholds.md", "references/anomaly-rules.md",
    "references/cause-hypotheses.md", "references/recheck-playbook.md",
    "references/data-shapes.md", "references/failure-policy.md",
    "references/output-schema.md",
    "scripts/interpret.py", "scripts/expio.py", "scripts/shapes.py", "scripts/curves.py",
    "scripts/anomalies.py", "scripts/causes.py", "scripts/steps.py", "scripts/contract.py",
    "scripts/metrics.py", "scripts/render.py",
    "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/validate_package.py",
    "examples/minimal-example/case.json", "examples/minimal-example/task.md",
    "examples/minimal-example/data/bending_traces.csv",
    "examples/minimal-example/data/split_scores.csv",
]
PRIVATE_PATTERNS = [
    (re.compile(r"/Users/[A-Za-z]"), "absolute home path"),
    (re.compile(r"(?i)(api[_-]?key|secret|passwd|password)\s*[:=]\s*['\"][^'\"]{8,}"),
     "possible secret"),
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}"), "possible API key"),
    (re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"), "possible API key"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "possible phone number"),
]


def walk(package):
    for root, dirs, files in os.walk(package):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for f in sorted(files):
            yield os.path.join(root, f)


def frontmatter(path):
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    if not text.startswith("---"):
        return None, "SKILL.md does not start with YAML frontmatter"
    end = text.find("\n---", 3)
    if end < 0:
        return None, "frontmatter is not closed"
    block = text[3:end]
    fields = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            key, value = m.group(1), m.group(2).strip()
            if value in (">", ">-", "|", "|-", ">+", "|+"):
                collected = []
                i += 1
                while i < len(lines) and (not lines[i].strip() or lines[i].startswith((" ", "\t"))):
                    collected.append(lines[i].strip())
                    i += 1
                fields[key] = " ".join(c for c in collected if c).strip()
                continue
            fields[key] = value
        i += 1
    return fields, None


def manifest_lines(package):
    out = []
    for path in sorted(walk(package)):
        rel = os.path.relpath(path, package).replace(os.sep, "/")
        if rel in ("MANIFEST.txt",):
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        out.append("%s  %s  %d" % (hashlib.sha256(data).hexdigest()[:16], rel, len(data)))
    return out


def write_manifest(package):
    lines = ["# MANIFEST -- experimental-result-interpretation Skill",
             "# format: <sha256[:16]>  <path>  <bytes>",
             "# regenerate with: python3 -B tests/validate_package.py --write-manifest",
             ""]
    lines.extend(manifest_lines(package))
    with open(os.path.join(package, "MANIFEST.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def check_package(package):
    problems = []
    files = sorted(walk(package))
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    total = sum(os.path.getsize(p) for p in files)
    if total > MAX_TOTAL:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL))
    for path in files:
        rel = os.path.relpath(path, package).replace(os.sep, "/")
        base = os.path.basename(path)
        if base.endswith(".pyc") or "__pycache__" in rel:
            problems.append("compiled bytecode shipped: %s" % rel)
        if os.path.islink(path):
            problems.append("symlink: %s" % rel)
        ext = os.path.splitext(path)[1].lower()
        if ext in FORBIDDEN_SUFFIXES:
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
            problems.append("NUL byte in %s (binary content)" % rel)
        for pattern, label in PRIVATE_PATTERNS:
            if pattern.search(text):
                problems.append("%s in %s" % (label, rel))
                break
    for rel in REQUIRED:
        if not os.path.isfile(os.path.join(package, rel)):
            problems.append("required file missing: %s" % rel)
    fields, err = frontmatter(os.path.join(package, "SKILL.md"))
    if err:
        problems.append(err)
    else:
        for key in ("name", "description"):
            if key not in fields or not fields[key]:
                problems.append("SKILL.md frontmatter missing %s" % key)
        if fields.get("name") and not re.match(r"^[a-z0-9][a-z0-9-]{2,63}$", fields["name"]):
            problems.append("SKILL.md name %r is not a valid skill name" % fields["name"])
        if fields.get("description", "").strip() in ("", ">", "|", ">-", "|-"):
            problems.append("SKILL.md description is empty")
    # manifest freshness
    manifest_path = os.path.join(package, "MANIFEST.txt")
    if os.path.isfile(manifest_path):
        recorded = {}
        for line in open(manifest_path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 3:
                recorded[parts[1]] = (parts[0], int(parts[2]))
        actual = {}
        for line in manifest_lines(package):
            digest, rel, size = line.split()
            actual[rel] = (digest, int(size))
        missing = sorted(set(actual) - set(recorded))
        extra = sorted(set(recorded) - set(actual))
        changed = sorted(k for k in set(actual) & set(recorded) if actual[k] != recorded[k])
        if missing or extra or changed:
            problems.append("MANIFEST.txt is stale: %d added, %d removed, %d changed "
                            "(regenerate with --write-manifest)"
                            % (len(missing), len(extra), len(changed)))
    # published example must be labelled synthetic
    ex = os.path.join(package, "examples", "minimal-example")
    if os.path.isdir(ex):
        blob = ""
        for path in walk(ex):
            blob += open(path, encoding="utf-8", errors="replace").read()
        if "synthetic" not in blob.lower():
            problems.append("the shipped example is not labelled synthetic")
    # threshold doc/config agreement is enforced by interpret.validate too; here we
    # only require that the doc exists and mentions every config key
    sys.path.insert(0, os.path.join(package, "scripts"))
    import interpret as I
    cfg = I.load_cfg(os.path.join(package, "config", "thresholds.json"))
    doc = I.parse_thresholds_doc(os.path.join(package, "references", "thresholds.md"))
    values = dict(I._walk_cfg_values(cfg))
    unpublished = [k for k in values
                   if k.startswith(("anomaly.", "trend.", "causes.", "digits.", "recheck.",
                                    "resources.")) and k not in doc]
    if unpublished:
        problems.append("thresholds not published: %s" % ", ".join(sorted(unpublished)[:8]))
    return {"package_valid": not problems, "files": len(files), "bytes": total,
            "problems": problems}


def main(argv):
    if "--write-manifest" in argv:
        write_manifest(PKG)
        print("MANIFEST.txt written")
    report = check_package(PKG)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["package_valid"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
