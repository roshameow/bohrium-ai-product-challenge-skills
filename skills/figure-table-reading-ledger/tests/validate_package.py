#!/usr/bin/env python3
"""Package audit: MANIFEST verification + platform hygiene (advisory, exit 0).

Checks:
  * every shipped file is UTF-8 text, has no forbidden suffix, is not a symlink,
    and is within the per-file / total / file-count limits;
  * no __pycache__ / *.pyc / absolute home path leaked into a shipped file;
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
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".xml", ".eps", ".ps", ".pdf",
                      ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff",
                      ".zip", ".gz", ".tar", ".npy", ".npz", ".bin", ".so", ".dylib",
                      ".exe", ".docx", ".pptx", ".xlsx", ".odt", ".mp3", ".mp4", ".wav",
                      ".mov", ".ttf", ".otf", ".woff", ".woff2", ".ico"}
MAX_FILES = 50
MAX_FILE_BYTES = 500_000
MAX_TOTAL_BYTES = 2_000_000
HOME_PATH_RE = re.compile(r"/Users/[A-Za-z]|/home/[A-Za-z]")


def manifest_lines(root: pathlib.Path) -> list:
    lines = ["# MANIFEST — sha256  bytes  path",
             f"# files={sum(1 for p in root.rglob('*') if p.is_file() and p.name != 'MANIFEST.txt')}"]
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "MANIFEST.txt":
            continue
        rel = path.relative_to(root).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.stat().st_size:>7d}  {rel}")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Package audit (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(ROOT))
    ap.add_argument("--write-manifest", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    problems, files = [], [p for p in sorted(root.rglob("*")) if p.is_file()]

    if args.write_manifest:
        (root / "MANIFEST.txt").write_text("\n".join(manifest_lines(root)) + "\n", encoding="utf-8")
        files = [p for p in sorted(root.rglob("*")) if p.is_file()]

    if len(files) > MAX_FILES:
        problems.append(f"file count {len(files)} > {MAX_FILES}")
    total = sum(p.stat().st_size for p in files)
    if total > MAX_TOTAL_BYTES:
        problems.append(f"total bytes {total} > {MAX_TOTAL_BYTES}")
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(f"forbidden suffix: {rel}")
        if path.is_symlink():
            problems.append(f"symlink: {rel}")
        if "__pycache__" in rel or rel.endswith(".pyc"):
            problems.append(f"cache artefact: {rel}")
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"file too large: {rel} ({path.stat().st_size})")
        if path.name == "MANIFEST.txt":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8: {rel}")
            continue
        if HOME_PATH_RE.search(text):
            problems.append(f"absolute home path leaked: {rel}")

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
                   if p.name != "MANIFEST.txt" and p.relative_to(root).as_posix() not in listed]
        if missing:
            problems.append(f"MANIFEST missing {len(missing)} file(s): {missing[:5]}")
        stale = []
        for rel, (digest, size) in listed.items():
            path = root / rel
            if not path.exists():
                stale.append(rel)
                continue
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest or path.stat().st_size != size:
                stale.append(rel)
        if stale:
            problems.append(f"MANIFEST stale for {len(stale)} file(s): {stale[:5]}")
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
        print(f"validate_package: {payload['package_valid']} files={len(files)} bytes={total} "
              f"largest={payload['largest_file_bytes']}")
        for p in problems[:20]:
            print("  " + p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
