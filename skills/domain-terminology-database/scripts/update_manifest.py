#!/usr/bin/env python3
"""Write a deterministic SHA-256 manifest for every package file except itself."""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(root):
    entries = []
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file():
            continue
        if path.name == "MANIFEST.sha256" or path.name == ".DS_Store":
            continue
        if "__pycache__" in path.parts:
            continue
        entries.append(f"{digest(path)}  {path.relative_to(root).as_posix()}")
    return entries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true", help="verify instead of writing")
    args = parser.parse_args()
    root = args.root.resolve()
    entries = collect(root)
    manifest = root / "MANIFEST.sha256"
    text = "\n".join(entries) + "\n"
    if args.check:
        if not manifest.is_file():
            print("MANIFEST.sha256 is missing", file=sys.stderr)
            return 1
        current = manifest.read_text(encoding="utf-8")
        if current != text:
            print("MANIFEST.sha256 is stale", file=sys.stderr)
            return 1
        print(f"manifest current: {len(entries)} files")
        return 0
    manifest.write_text(text, encoding="utf-8")
    print(f"wrote MANIFEST.sha256 with {len(entries)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
