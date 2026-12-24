#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""precheck.py - fast public pre-check for the systematic-literature-review package.

Advisory only: always exits 0 and prints a JSON report.  It never runs the
pipeline and never writes inside the package.  Every limit, required file and
secret pattern is read from the one constant source `references/policy.json`.

    python3 -X utf8 scripts/precheck.py [--out report.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read())
    return digest.hexdigest()


def _list_files(root):
    out = []
    for base, dirs, names in os.walk(root):
        dirs.sort()
        for name in sorted(names):
            out.append(os.path.join(base, name))
    return out


def init_frontmatter(text):
    if not text.startswith("---\n"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    fields = {}
    for line in parts[1].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields


def run(root=ROOT):
    started = time.perf_counter()
    findings = []
    policy_path = os.path.join(root, "references", "policy.json")
    try:
        with open(policy_path, "r", encoding="utf-8") as handle:
            source = json.load(handle)
    except (OSError, ValueError) as exc:
        return {"status": "REVIEW", "findings": ["policy source unreadable: %s" % exc],
                "advisory": True, "elapsed_ms": 0.0, "within_budget": False}
    package = source.get("package") or {}
    precheck = source.get("precheck") or {}
    files = _list_files(root)
    total = 0
    for path in files:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        if os.path.islink(path):
            findings.append("symlink: %s" % rel)
        try:
            raw = open(path, "rb").read()
        except OSError as exc:
            findings.append("unreadable: %s (%s)" % (rel, exc))
            continue
        size = len(raw)
        total += size
        if size > package.get("max_file_bytes", 0):
            findings.append("file too large: %s (%d > %d)"
                            % (rel, size, package.get("max_file_bytes")))
        suffix = os.path.splitext(path)[1].lower()
        if suffix in set(package.get("forbidden_suffixes") or []):
            findings.append("unsupported resource type: %s" % rel)
        if "__pycache__" in rel.split("/") or suffix == ".pyc":
            findings.append("cache artifact in package: %s" % rel)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            findings.append("not UTF-8 text: %s" % rel)
            continue
        if rel != "MANIFEST.txt":
            for pattern in package.get("secret_patterns") or []:
                if re.search(pattern, text):
                    findings.append("possible private data (%s) in %s"
                                    % (pattern[:24], rel))
                    break
        if suffix == ".py":
            try:
                compile(text, rel, "exec")
            except SyntaxError as exc:
                findings.append("python syntax error in %s: %s" % (rel, exc))
    if len(files) > package.get("max_files", 0):
        findings.append("file count %d > %d" % (len(files), package.get("max_files")))
    if total > package.get("max_total_bytes", 0):
        findings.append("total bytes %d > %d" % (total, package.get("max_total_bytes")))
    for rel in package.get("required_files") or []:
        if not os.path.isfile(os.path.join(root, rel)):
            findings.append("missing required file: %s" % rel)
    # SKILL.md frontmatter and required sections
    skill_path = os.path.join(root, "SKILL.md")
    if os.path.isfile(skill_path):
        content = open(skill_path, "r", encoding="utf-8").read()
        front = init_frontmatter(content)
        if not front:
            findings.append("SKILL.md missing YAML frontmatter")
        else:
            if front.get("name") != package.get("expected_skill_name"):
                findings.append("SKILL.md frontmatter name %r != %r"
                                % (front.get("name"),
                                   package.get("expected_skill_name")))
            if not front.get("description"):
                findings.append("SKILL.md frontmatter missing description")
        for section in package.get("skill_sections") or []:
            if section not in content:
                findings.append("SKILL.md missing section %r" % section)
    # GITHUB_URL first line exact
    github_path = os.path.join(root, "GITHUB_URL.txt")
    if os.path.isfile(github_path):
        first = open(github_path, "r", encoding="utf-8").readline().strip()
        expected = package.get("github_url")
        if expected and first != expected:
            findings.append("GITHUB_URL.txt first line != %s" % expected)
    # single constant source agreement (engine module loads the same file)
    try:
        import slr
        if slr.DEFAULT_POLICY != (source.get("engine") or {}):
            findings.append("slr.DEFAULT_POLICY differs from references/policy.json engine block")
        quality = (source.get("engine") or {}).get("quality") or {}
        if sorted(slr.QUALITY_DOMAINS) != sorted(quality.get("domains") or {}):
            findings.append("slr.QUALITY_DOMAINS differs from references/policy.json")
        blocks = slr.derive_blocks("Does X improve Y in adults?", {})
        if not blocks:
            findings.append("in-memory smoke: concept-block derivation returned no blocks")
        sample = slr.derive_decision(
            {"record_id": "T1", "title": "x", "text": "unrelated text"},
            [{"criterion_id": "C1", "kind": "requirement", "label": "topic",
              "check": "terms", "params": {"terms": ["x"], "threshold": 1},
              "decisive": True, "unknown_action": "pending", "stage": "title_abstract",
              "source": "smoke", "operationalisation": "lexical"}],
            "title_abstract")
        basis = sample.get("basis") or {}
        if not all(k in basis for k in ("field", "offending_value", "limit")):
            findings.append("in-memory smoke: decision basis missing")
    except Exception as exc:  # advisory: report, never crash
        findings.append("engine smoke failed: %s: %s" % (exc.__class__.__name__, exc))
    # manifest freshness: every package file except MANIFEST.txt is listed once
    manifest_path = os.path.join(root, "MANIFEST.txt")
    expected_manifest = sorted(
        os.path.relpath(p, root).replace(os.sep, "/") for p in files
        if os.path.relpath(p, root).replace(os.sep, "/") != "MANIFEST.txt")
    if os.path.isfile(manifest_path):
        entries = {}
        duplicate = False
        for line in open(manifest_path, "r", encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            parts = line.split("  ", 1)
            if len(parts) != 2:
                findings.append("MANIFEST.txt malformed line: %r" % line[:60])
                continue
            digest, rel = parts
            if rel in entries:
                duplicate = True
            entries[rel] = digest
        if duplicate:
            findings.append("MANIFEST.txt has duplicate entries")
        missing = sorted(set(expected_manifest) - set(entries))
        extra = sorted(set(entries) - set(expected_manifest))
        if missing:
            findings.append("MANIFEST.txt missing files: %s" % ", ".join(missing[:8]))
        if extra:
            findings.append("MANIFEST.txt lists absent files: %s" % ", ".join(extra[:8]))
        for rel in sorted(set(expected_manifest) & set(entries)):
            actual = _sha256(os.path.join(root, rel))
            if actual != entries[rel]:
                findings.append("MANIFEST.txt digest mismatch: %s" % rel)
    else:
        findings.append("MANIFEST.txt missing")
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    budget = precheck.get("budget_ms")
    within = budget is not None and elapsed_ms < float(budget)
    if not within:
        findings.append("precheck elapsed %.1f ms >= budget %s ms" % (elapsed_ms, budget))
    return {
        "status": "PASS" if not findings else "REVIEW",
        "advisory": True,
        "findings": findings,
        "elapsed_ms": elapsed_ms,
        "budget_ms": budget,
        "within_budget": within,
        "files": len(files),
        "total_bytes": total,
        "policy_source": "references/policy.json",
        "manifest_sha256": _sha256(manifest_path) if os.path.isfile(manifest_path) else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    report = run(args.root)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"status": "REVIEW", "advisory": True,
                          "findings": ["precheck exception: %s" % exc]},
                         ensure_ascii=False))
        sys.exit(0)
