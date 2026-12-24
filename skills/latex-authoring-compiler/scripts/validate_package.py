#!/usr/bin/env python3
"""validate_package.py - package audit: MANIFEST + platform hygiene (advisory, exit 0).

  python3 scripts/validate_package.py --json
  python3 scripts/validate_package.py --write-manifest   # regenerate MANIFEST.txt LAST

Checks:
  * every shipped file is valid UTF-8 text, no forbidden suffix
    (.jsonl/.ndjson/.sha256/.xml), not a symlink, no __pycache__/*.pyc,
    within per-file and total limits;
  * no absolute home path / secret-shaped string;
  * every Python source compiles;
  * SKILL.md YAML frontmatter + CONSTANTS-TABLE markers;
  * GITHUB_URL.txt first line points at this skill directory;
  * examples are labelled illustrative;
  * MANIFEST.txt lists every file (except itself) with matching sha256 + size.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_FILES = 50
MAX_FILE_BYTES = 500_000
MAX_TOTAL_BYTES = 2_000_000
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".xml"}
EXPECTED_GITHUB = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/latex-authoring-compiler"
HOME_PATH_RE = re.compile(r"/Users/[A-Za-z]|/home/[A-Za-z]")
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}"),
    re.compile(r"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}"),
]


def manifest_lines(root):
    files = [p for p in sorted(root.rglob("*")) if p.is_file() and p.name != "MANIFEST.txt"]
    lines = ["# MANIFEST - sha256  bytes  path", "# files=%d" % len(files)]
    for path in files:
        rel = path.relative_to(root).as_posix()
        lines.append("%s  %7d  %s" % (hashlib.sha256(path.read_bytes()).hexdigest(),
                                      path.stat().st_size, rel))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Package audit (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(ROOT))
    ap.add_argument("--write-manifest", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    problems = []
    if args.write_manifest:
        (root / "MANIFEST.txt").write_text("\n".join(manifest_lines(root)) + "\n", encoding="utf-8")
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    if total > MAX_TOTAL_BYTES:
        problems.append("total bytes %d > %d" % (total, MAX_TOTAL_BYTES))
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append("forbidden suffix: %s" % rel)
        if path.is_symlink():
            problems.append("symlink: %s" % rel)
        if "__pycache__" in rel or rel.endswith(".pyc"):
            problems.append("cache artefact: %s" % rel)
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append("file too large: %s (%d)" % (rel, path.stat().st_size))
        if path.name == "MANIFEST.txt":
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
            continue
        if HOME_PATH_RE.search(body):
            problems.append("absolute home path leaked: %s" % rel)
        if any(rx.search(body) for rx in SECRET_PATTERNS):
            problems.append("secret-shaped string: %s" % rel)
        if path.suffix == ".py":
            try:
                compile(body, str(path), "exec")
            except Exception as exc:  # noqa: BLE001
                problems.append("python does not compile: %s (%s)" % (rel, type(exc).__name__))

    skill_md = root / "SKILL.md"
    if skill_md.exists():
        body = skill_md.read_text(encoding="utf-8")
        if not body.startswith("---"):
            problems.append("SKILL.md has no frontmatter")
        head = body.split("---")[1] if body.count("---") >= 2 else ""
        if not re.search(r"^name:\s*\S+", head, re.M) or not re.search(r"^description:\s*\S+", head, re.M):
            problems.append("SKILL.md frontmatter lacks name/description")
        if "<!-- CONSTANTS-TABLE -->" not in body or "<!-- /CONSTANTS-TABLE -->" not in body:
            problems.append("SKILL.md lacks CONSTANTS-TABLE markers")
    else:
        problems.append("SKILL.md missing")

    github = root / "GITHUB_URL.txt"
    if not github.exists():
        problems.append("GITHUB_URL.txt missing")
    else:
        lines = [x.strip() for x in github.read_text(encoding="utf-8").splitlines() if x.strip()]
        first = lines[0] if lines else ""
        if first != EXPECTED_GITHUB:
            problems.append("GITHUB_URL.txt line 1 mismatch: %r" % first[:100])

    ex_readme = root / "examples" / "README.md"
    if not ex_readme.exists():
        problems.append("examples/README.md missing")
    else:
        ex_text = ex_readme.read_text(encoding="utf-8").casefold()
        if "illustrative" not in ex_text and "示意" not in ex_text and "示例" not in ex_text:
            problems.append("examples/README.md not labelled illustrative")

    manifest = root / "MANIFEST.txt"
    listed = {}
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                continue
            parts = line.split()
            if len(parts) == 3:
                listed[parts[2]] = (parts[0], int(parts[1]))
        missing = [p.relative_to(root).as_posix() for p in files
                   if p.name != "MANIFEST.txt"
                   and p.relative_to(root).as_posix() not in listed]
        if missing:
            problems.append("MANIFEST missing %d file(s): %s" % (len(missing), missing[:5]))
        stale = []
        for rel, (digest, size) in listed.items():
            path = root / rel
            if not path.exists():
                stale.append(rel)
                continue
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest or path.stat().st_size != size:
                stale.append(rel)
        if stale:
            problems.append("MANIFEST stale for %d file(s): %s" % (len(stale), stale[:5]))
    else:
        problems.append("MANIFEST.txt missing")

    payload = {
        "package_valid": "PASS" if not problems else "FAIL",
        "advisory": True,
        "files": len(files),
        "bytes": total,
        "largest_file_bytes": max((p.stat().st_size for p in files), default=0),
        "manifest_entries": len(listed),
        "problems": problems,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("package_valid=%s files=%d bytes=%d problems=%d"
              % (payload["package_valid"], len(files), total, len(problems)))
        for p in problems:
            print("  -", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
