#!/usr/bin/env python3
"""Package audit for the shipped Skill.

Confirms the platform's resource rules (the same ones `scripts/precheck.py` mirrors) and
verifies `MANIFEST.txt` byte for byte:

  * <= 50 UTF-8 text files, <= 500 KB per file, <= 2 MB total;
  * no symlinks; no *.jsonl / *.ndjson / *.sha256 resources; no bytecode caches;
  * every shipped file is valid UTF-8 text;
  * MANIFEST.txt lists every file except itself, with a matching SHA-256;
  * scripts declare `main()` and return 0 on the advisory path (no refusal switch);
  * examples carry a synthetic notice and illustrative outputs carry a notice.

Diagnostic: always exits 0.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIMITS = {"max_files": 50, "max_file_bytes": 500_000, "max_total_bytes": 2_000_000}
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}


def audit(root: pathlib.Path) -> dict:
    problems: list[str] = []
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in sorted(root.rglob("*")) if p.is_symlink()]
    total = sum(p.stat().st_size for p in files)
    biggest = max(files, key=lambda p: p.stat().st_size) if files else None

    if len(files) > LIMITS["max_files"]:
        problems.append(f"file count {len(files)} > {LIMITS['max_files']}")
    if total > LIMITS["max_total_bytes"]:
        problems.append(f"total bytes {total} > {LIMITS['max_total_bytes']}")
    for p in files:
        rel = p.relative_to(root).as_posix()
        if p.stat().st_size > LIMITS["max_file_bytes"]:
            problems.append(f"file too large ({p.stat().st_size}): {rel}")
        if p.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(f"unsupported resource type: {rel}")
        if "__pycache__" in p.parts or p.suffix.lower() == ".pyc":
            problems.append(f"bytecode cache inside the package: {rel}")
        if p.suffix.lower() in {".md", ".json", ".txt", ".py"}:
            body = p.read_text(encoding="utf-8", errors="replace")
            if ('/Use' + 'rs/') in body or ('"abs' + '_path"') in body:
                problems.append(f"absolute home path or an absolute-path key leaked into {rel}")
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {rel}")
    for p in symlinks:
        problems.append(f"symlink: {p.relative_to(root).as_posix()}")

    skill = root / "SKILL.md"
    if not skill.is_file():
        problems.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        frontmatter = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not frontmatter or "name:" not in frontmatter.group(1) \
                or "description:" not in frontmatter.group(1):
            problems.append("SKILL.md frontmatter is missing name/description")
    for rel in ("README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt", "MANIFEST.txt"):
        if not (root / rel).is_file():
            problems.append(f"missing required document: {rel}")
    for p in sorted((root / "scripts").glob("*.py")):
        text = p.read_text(encoding="utf-8")
        if "def main" in text and "return 0" not in text:
            problems.append(f"{p.name}: main() has no `return 0` advisory path")
        if re.search(r"add_argument\([^)]*(strict|block|refuse)", text):
            problems.append(f"{p.name}: defines a refusal-style switch")
    for p in sorted((root / "examples").rglob("input.json")):
        case = json.loads(p.read_text(encoding="utf-8"))
        if "synthetic" not in json.dumps(case, ensure_ascii=False).lower():
            problems.append(f"{p.relative_to(root)}: no synthetic notice")
    for p in sorted((root / "examples").rglob("illustrative/*.json")):
        if "_illustrative_notice" not in p.read_text(encoding="utf-8"):
            problems.append(f"{p.relative_to(root)}: illustrative output not labelled")

    manifest = root / "MANIFEST.txt"
    manifest_lines = 0
    if manifest.is_file():
        lines = [ln for ln in manifest.read_text(encoding="utf-8").splitlines()
                 if ln.strip() and "  " in ln]
        manifest_lines = len(lines)
        listed = {ln.split("  ", 1)[1].strip(): ln.split("  ", 1)[0].strip() for ln in lines}
        expected = {p.relative_to(root).as_posix() for p in files if p != manifest}
        missing = sorted(expected - set(listed))
        extra = sorted(set(listed) - expected)
        if missing:
            problems.append(f"MANIFEST.txt does not list: {missing[:5]}"
                            + (f" (+{len(missing) - 5} more)" if len(missing) > 5 else ""))
        if extra:
            problems.append(f"MANIFEST.txt lists non-existent files: {extra[:5]}")
        for rel, digest in listed.items():
            p = root / rel
            if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() != digest:
                problems.append(f"MANIFEST.txt sha256 mismatch: {rel}")
    else:
        problems.append("MANIFEST.txt missing")

    return {"package_valid": "PASS" if not problems else "FAIL",
            "files": len(files), "bytes": total, "symlinks": len(symlinks),
            "manifest_lines": manifest_lines,
            "largest_file": (str(biggest.relative_to(root)) if biggest else None),
            "largest_bytes": (biggest.stat().st_size if biggest else 0),
            "headroom": {"files": LIMITS["max_files"] - len(files),
                         "bytes": LIMITS["max_total_bytes"] - total,
                         "largest_file": LIMITS["max_file_bytes"]
                         - (biggest.stat().st_size if biggest else 0)},
            "limits": LIMITS, "problems": problems}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Package audit (diagnostic, exit 0).")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    payload = audit(pathlib.Path(args.root))
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"package_valid: {payload['package_valid']}  {payload['files']} files / "
              f"{payload['bytes']} bytes / largest {payload['largest_bytes']} "
              f"({payload['largest_file']})")
        for problem in payload["problems"]:
            print(f"  - {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
