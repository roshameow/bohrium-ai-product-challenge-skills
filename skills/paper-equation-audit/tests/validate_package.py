#!/usr/bin/env python3
"""validate_package.py - package hygiene audit and MANIFEST writer.

Advisory only (always exit 0).  Use `--write-manifest` as the LAST step after
all package edits.  Limits are read from the single constant source
resources/equation-policy.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

TESTS_DIR = Path(__file__).resolve().parent
PKG_ROOT = TESTS_DIR.parent
SCRIPTS = PKG_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile("/" + "Users/[A-Za-z0-9_.\\-]+"),
]


def manifest_lines(root):
    root = Path(root)
    lines = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == "MANIFEST.txt":
            continue
        data = p.read_bytes()
        lines.append("%d %s %s" % (len(data), hashlib.sha256(data).hexdigest()[:16], rel))
    return lines


def write_manifest(root):
    root = Path(root)
    lines = manifest_lines(root)
    (root / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def audit(root, policy):
    root = Path(root)
    issues = []
    checks = 0

    def ok(cond, msg):
        nonlocal checks
        checks += 1
        if not cond:
            issues.append(msg)
        return cond

    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    max_files = int(policy["precheck"]["max_package_files"])
    max_total = int(policy["precheck"]["max_package_bytes"])
    max_file = int(policy["precheck"]["max_file_bytes"])
    forbidden_suffixes = set(policy["precheck"]["forbidden_suffixes"])
    forbidden_dirs = set(policy["precheck"]["forbidden_dirs"])
    ok(len(symlinks) == 0, "symlinks present: %s" % [str(s) for s in symlinks[:3]])
    ok(len(files) <= max_files, "file count %d > %d" % (len(files), max_files))
    total = sum(p.stat().st_size for p in files)
    ok(total <= max_total, "total bytes %d > %d" % (total, max_total))
    largest = 0
    for p in files:
        rel = p.relative_to(root).as_posix()
        size = p.stat().st_size
        largest = max(largest, size)
        ok(size <= max_file, "file too large: %s (%d > %d)" % (rel, size, max_file))
        parts = set(p.relative_to(root).parts)
        ok(not (parts & forbidden_dirs), "forbidden dir in package: %s" % rel)
        ok(p.suffix.lower() not in forbidden_suffixes, "forbidden suffix: %s" % rel)
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            ok(False, "not UTF-8: %s" % rel)
            continue
        ok(("/" + "Users/") not in text, "home-directory path leaked in %s" % rel)
        if rel not in ("resources/equation-policy.json", "GITHUB_URL.txt"):
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    ok(False, "possible private data %s in %s" % (pat.pattern[:24], rel))
                    break
        if p.suffix == ".py":
            try:
                compile(text, rel, "exec")
                ok(True, "")
            except SyntaxError as exc:
                ok(False, "syntax error %s: %s" % (rel, exc))
    # required files & metadata
    try:
        import precheck as PC
        required = PC.REQUIRED_FILES
    except Exception:
        required = ["SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt", "MANIFEST.txt",
                    "resources/equation-policy.json", "scripts/eq_pipeline.py"]
    for rel in required:
        ok((root / rel).is_file(), "required file missing: %s" % rel)
    try:
        skill_md = (root / "SKILL.md").read_text(encoding="utf-8")
        fm_lines = skill_md.splitlines()
        ok(fm_lines and fm_lines[0].strip() == "---", "SKILL.md frontmatter missing")
        has_name = any(l.strip().startswith("name:") for l in fm_lines[:20])
        has_desc = any(l.strip().startswith("description:") for l in fm_lines[:20])
        ok(has_name and has_desc, "SKILL.md frontmatter needs name and description")
    except Exception as exc:
        ok(False, "SKILL.md unreadable: %s" % exc)
    try:
        first = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
        expected = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/" + policy["skill_name"]
        ok(first == expected, "GITHUB_URL.txt first line mismatch")
    except Exception as exc:
        ok(False, "GITHUB_URL.txt unreadable: %s" % exc)
    # manifest
    manifest = {}
    try:
        for line in (root / "MANIFEST.txt").read_text(encoding="utf-8").splitlines():
            parts = line.strip().split(None, 2)
            if len(parts) == 3 and parts[0].isdigit():
                manifest[parts[2]] = (int(parts[0]), parts[1])
    except Exception as exc:
        ok(False, "MANIFEST.txt unreadable: %s" % exc)
    expected_files = {p.relative_to(root).as_posix(): p for p in files if p.name != "MANIFEST.txt"}
    for rel, p in expected_files.items():
        if not ok(rel in manifest, "MANIFEST missing entry: %s" % rel):
            continue
        size, digest = manifest[rel]
        data = p.read_bytes()
        ok(size == len(data), "MANIFEST size stale: %s" % rel)
        ok(digest == hashlib.sha256(data).hexdigest()[:16], "MANIFEST digest stale: %s" % rel)
    for rel in manifest:
        ok(rel in expected_files, "MANIFEST lists unknown file: %s" % rel)
    return {
        "status": "PASS" if not issues else "FAIL",
        "checks": checks,
        "passed": checks - len(issues),
        "failed": len(issues),
        "files": len(files),
        "bytes": total,
        "largest_file_bytes": largest,
        "manifest_entries": len(manifest),
        "limits": {"max_files": max_files, "max_total_bytes": max_total, "max_file_bytes": max_file},
        "issues": issues[:40],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(PKG_ROOT))
    ap.add_argument("--write-manifest", action="store_true")
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
        root = Path(args.root)
        policy = json.loads((root / "resources" / "equation-policy.json").read_text(encoding="utf-8"))
        wrote = None
        if args.write_manifest:
            wrote = write_manifest(root)
        rep = audit(root, policy)
        rep["manifest_written_entries"] = wrote
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    except SystemExit:
        return 0
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "exception": str(exc), "advisory": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
