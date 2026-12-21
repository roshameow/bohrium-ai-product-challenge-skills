#!/usr/bin/env python3
"""validate_package.py -- independent audit of the shipped text-only package.

  python3 scripts/validate_package.py --root . --json

Checks: UTF-8 only, <=50 files, <=500 KB per file, <=2 MB total, no symlinks, no
*.jsonl / *.ndjson / *.sha256, no __pycache__ / *.pyc, no binary artifacts, every JSON
parses, every script compiles, SKILL.md frontmatter, GITHUB_URL.txt canonical first line,
illustrative labels present. Advisory: exits 0 unless --fail-on-problem is asked for it
by the caller; the default exit code is 0 (rule A06).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402

FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
BINARY_SUFFIXES = {".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".zip", ".pyc"}
CANONICAL_PREFIX = ("https://github.com/roshameow/bohrium-ai-product-challenge-skills/"
                    "tree/main/skills/")


def audit(root: pathlib.Path) -> dict:
    root = root.resolve()
    policy = dc.load_policy()
    limits = policy.get("thresholds", {})
    limits = {"max_files": limits.get("max_files", 50),
              "max_file_bytes": limits.get("max_file_bytes", 500000),
              "max_total_bytes": limits.get("max_total_bytes", 2000000)}
    problems: list[str] = []
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    total = 0
    for path in files:
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
        total += size
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append("unsupported resource type: %s" % rel)
        if path.suffix.lower() in BINARY_SUFFIXES:
            problems.append("binary artifact in the text package: %s" % rel)
        if "__pycache__" in path.parts:
            problems.append("bytecode cache: %s" % rel)
        if size > limits["max_file_bytes"]:
            problems.append("file too large (%d > %d): %s" % (size, limits["max_file_bytes"], rel))
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
        if "/Use" + "rs/" in path.read_text(encoding="utf-8", errors="ignore"):
            problems.append("absolute home path leaked into %s" % rel)
    if len(files) > limits["max_files"]:
        problems.append("file count %d > %d" % (len(files), limits["max_files"]))
    if total > limits["max_total_bytes"]:
        problems.append("total bytes %d > %d" % (total, limits["max_total_bytes"]))
    for path in symlinks:
        problems.append("symlink: %s" % path.relative_to(root))
    for path in sorted(root.rglob("*.py")):
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError as exc:
            problems.append("does not compile: %s (%s)" % (path.relative_to(root), exc))
    for path in sorted(root.rglob("*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:                              # noqa: BLE001
            problems.append("invalid JSON: %s (%s)" % (path.relative_to(root), exc))
    skill = root / "SKILL.md"
    frontmatter_ok = False
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        frontmatter = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        frontmatter_ok = bool(frontmatter) and "name:" in frontmatter.group(1) \
            and "description:" in frontmatter.group(1)
        if not frontmatter_ok:
            problems.append("SKILL.md frontmatter is missing name/description")
    else:
        problems.append("SKILL.md missing")
    github = root / "GITHUB_URL.txt"
    github_first = ""
    if github.is_file():
        github_first = github.read_text(encoding="utf-8").splitlines()[0] if github.stat().st_size else ""
        if not github_first.startswith(CANONICAL_PREFIX) \
                or (github_first.rstrip("/").split("/")[-1] != root.name
                    and root.name not in ("outputs", "skill")):
            problems.append("GITHUB_URL.txt first line is not canonical for %s: %r"
                            % (root.name, github_first))
    else:
        problems.append("GITHUB_URL.txt missing")
    illustrative = []
    for path in sorted(root.rglob("*")):
        if "illustrative" in path.as_posix() and path.suffix == ".json" and path.is_file():
            if "_illustrative_notice" not in path.read_text(encoding="utf-8", errors="ignore"):
                problems.append("illustrative output is not labelled: %s"
                                % path.relative_to(root))
            illustrative.append(path.relative_to(root).as_posix())
    return {"schema": "editable-academic-deck-package-audit/v1",
            "root": root.name, "verdict": "PASS" if not problems else "FAIL",
            "files": len(files), "bytes": total, "limits": limits, "symlinks": len(symlinks),
            "problems": sorted(set(problems)), "frontmatter_ok": frontmatter_ok,
            "github_url_first_line": github_first,
            "illustrative_outputs": illustrative,
            "note_zh": ("PASS/FAIL 是包体诊断；它不影响任何输入的运行，脚本恒 exit 0"
                        "（除显式 --exit-nonzero 之外）。")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Package audit (advisory, exit 0 by default).")
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--exit-nonzero", action="store_true",
                    help="call this only from a test harness; never from the runtime path")
    args = ap.parse_args(argv)
    payload = audit(pathlib.Path(args.root))
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("validate_package: %s files=%d bytes=%d problems=%d"
              % (payload["verdict"], payload["files"], payload["bytes"],
                 len(payload["problems"])))
        for problem in payload["problems"]:
            print("  - %s" % problem)
    if args.exit_nonzero and payload["verdict"] != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
