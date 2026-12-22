#!/usr/bin/env python3
"""Package audit: MANIFEST verification + platform hygiene for relation-arrow-reflow-guard (advisory, exit 0).

Checks:
  * every shipped file is valid UTF-8 text (the submission package takes text
    files only), has no forbidden suffix (.jsonl/.ndjson/.sha256), is not a
    symlink, and is within the per-file and total byte limits;
  * no __pycache__ / *.pyc / absolute home path leaked into a shipped file;
  * every Python source compiles;
  * SKILL.md has YAML frontmatter with a name and a description;
  * MANIFEST.txt lists every file (except itself) with the right SHA-256 and size.

  python3 tests/validate_package.py --json
  python3 tests/validate_package.py --write-manifest   # regenerate MANIFEST.txt
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import py_compile
import re
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
MAX_FILES = 50
MAX_FILE_BYTES = 500_000
MAX_TOTAL_BYTES = 2_000_000
HOME_PATH_RE = re.compile(r"/Users/[A-Za-z]|/home/[A-Za-z]")


def manifest_lines(root: pathlib.Path) -> list:
    lines = ["# MANIFEST — sha256  bytes  path",
             "# files=%d" % sum(1 for p in root.rglob("*")
                                if p.is_file() and p.name != "MANIFEST.txt")]
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "MANIFEST.txt":
            continue
        rel = path.relative_to(root).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append("%s  %7d  %s" % (digest, path.stat().st_size, rel))
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Package audit (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(ROOT))
    ap.add_argument("--write-manifest", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    problems = []

    if args.write_manifest:
        (root / "MANIFEST.txt").write_text("\n".join(manifest_lines(root)) + "\n",
                                           encoding="utf-8")

    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    if len(files) > MAX_FILES:
        problems.append("file count %d > %d" % (len(files), MAX_FILES))
    total = sum(p.stat().st_size for p in files)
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
        if path.suffix == ".py":
            try:
                py_compile.compile(str(path), cfile=str(pathlib.Path(tempfile.gettempdir())
                                                        / (path.name + "c")),
                                   doraise=True)
            except Exception as exc:  # noqa: BLE001
                problems.append("python does not compile: %s (%s)" % (rel, type(exc).__name__))

    skill_md = (root / "SKILL.md")
    if skill_md.exists():
        body = skill_md.read_text(encoding="utf-8")
        if not body.startswith("---"):
            problems.append("SKILL.md has no frontmatter")
        head = body.split("---")[1] if body.count("---") >= 2 else ""
        if "name:" not in head or "description:" not in head:
            problems.append("SKILL.md frontmatter lacks name/description")
    else:
        problems.append("SKILL.md missing")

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
            if (hashlib.sha256(path.read_bytes()).hexdigest() != digest
                    or path.stat().st_size != size):
                stale.append(rel)
        if stale:
            problems.append("MANIFEST stale for %d file(s): %s" % (len(stale), stale[:5]))
    else:
        problems.append("MANIFEST.txt missing")

    payload = {"package_valid": "PASS" if not problems else "FAIL",
               "files": len(files), "bytes": total,
               "largest_file_bytes": max((p.stat().st_size for p in files), default=0),
               "manifest_entries": len(listed),
               "problems": problems,
               "note_zh": "包审计是诊断，恒 exit 0；FAIL 表示包体规则或 MANIFEST 需要修。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("validate_package: %s files=%d bytes=%d largest=%d" % (
            payload["package_valid"], len(files), total, payload["largest_file_bytes"]))
        for p in problems[:20]:
            print("  - " + p)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
