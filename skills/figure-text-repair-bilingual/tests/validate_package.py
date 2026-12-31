#!/usr/bin/env python3
"""Package audit: MANIFEST integrity, frontmatter, statement files and hygiene.

Reads only the package. Every number it prints is measured from the files on disk.

Usage::

    python3 tests/validate_package.py [<package-root>] [--json]

Exit code 0 always; ``clear`` in the JSON says whether every group passed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
EXPECTED_GITHUB = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/figure-text-repair-bilingual"
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
MAX_FILES, MAX_TOTAL, MAX_FILE = 50, 2_000_000, 500_000
CREDENTIAL_PATTERNS = [
    r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}",
    r"\bsk-[A-Za-z0-9]{16,}",
    r"\bcpk_[A-Za-z0-9_\-]{16,}",
    r"(?<!\d)1[3-9]\d{9}(?!\d)",
]
PERSONAL_PATTERNS = [r"/Users/[A-Za-z0-9._-]+", r"/home/[A-Za-z0-9._-]+"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Package audit.")
    parser.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    groups: dict = {}

    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731

    # 1. MANIFEST integrity
    manifest = root / "MANIFEST.txt"
    listed: dict = {}
    manifest_problems: list = []
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split(None, 2)
            if len(parts) != 3:
                manifest_problems.append(f"unparsable line: {line[:60]}")
                continue
            digest, size, path = parts[0], parts[1], parts[2].strip()
            listed[path] = {"sha256": digest, "bytes": int(size)}
            target = root / path
            if not target.is_file():
                manifest_problems.append(f"listed file missing: {path}")
                continue
            data = target.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                manifest_problems.append(f"sha256 mismatch: {path}")
            if len(data) != int(size):
                manifest_problems.append(f"size mismatch: {path}")
    else:
        manifest_problems.append("MANIFEST.txt is missing")
    unlisted = [rel(p) for p in files if rel(p) != "MANIFEST.txt" and rel(p) not in listed]
    groups["manifest_integrity"] = {"ok": not manifest_problems and not unlisted,
                                    "listed": len(listed), "unlisted": unlisted,
                                    "problems": manifest_problems}

    # 2. statement files
    skill = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").is_file() else ""
    front = re.match(r"^---\n(.*?)\n---\n", skill, re.S)
    submission = (root / "SUBMISSION.md").read_text(encoding="utf-8") if (root / "SUBMISSION.md").is_file() else ""
    headings = [h for h in ("好任务", "好作品", "好效果") if re.search(r"^#{1,3}\s*" + h, submission, re.M)]
    github_lines = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if (root / "GITHUB_URL.txt").is_file() else []
    groups["statement_files"] = {
        "ok": bool(front) and len(headings) == 3 and github_lines[:1] == [EXPECTED_GITHUB]
        and (root / "SUBMISSION.md").is_file() and not any(root.glob("*/SUBMISSION.md")),
        "frontmatter": bool(front), "submission_headings": headings,
        "github_line1": github_lines[0] if github_lines else None,
        "submission_at_root_only": not any(root.glob("*/SUBMISSION.md")),
    }

    # 3. hygiene
    symlinks = [rel(p) for p in root.rglob("*") if p.is_symlink()]
    forbidden = [rel(p) for p in files if p.suffix.lower() in FORBIDDEN_SUFFIXES]
    caches = [rel(p) for p in files if "__pycache__" in p.parts or p.suffix == ".pyc"]
    oversized = [rel(p) for p in files if p.stat().st_size > MAX_FILE]
    total = sum(p.stat().st_size for p in files)
    non_utf8 = []
    for path in files:
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            non_utf8.append(rel(path))
    groups["hygiene"] = {"ok": (len(files) <= MAX_FILES and total <= MAX_TOTAL and not oversized and not forbidden
                                and not caches and not symlinks and not non_utf8),
                         "files": len(files), "total_bytes": total,
                         "largest_file_bytes": max((p.stat().st_size for p in files), default=0),
                         "forbidden_suffixes": forbidden, "caches": caches, "symlinks": symlinks,
                         "non_utf8": non_utf8, "oversized": oversized,
                         "bounds": {"max_files": MAX_FILES, "max_total_bytes": MAX_TOTAL, "max_file_bytes": MAX_FILE}}

    # 4. credential and personal-path scan (MANIFEST exempt: it carries byte sizes and hashes)
    cred_hits, personal_hits = [], []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        if not path.name.startswith("MANIFEST"):
            for pattern in CREDENTIAL_PATTERNS:
                if re.search(pattern, text):
                    cred_hits.append({"file": rel(path), "pattern": pattern[:24]})
                    break
        for pattern in PERSONAL_PATTERNS:
            if re.search(pattern, text):
                personal_hits.append({"file": rel(path), "pattern": pattern[:16]})
                break
    groups["no_credentials_no_personal_paths"] = {"ok": not cred_hits and not personal_hits,
                                                  "credential_hits": cred_hits, "personal_path_hits": personal_hits,
                                                  "manifest_exempted": any(p.name.startswith("MANIFEST") for p in files)}

    # 5. every JSON parses and every Python file compiles
    bad_json, bad_python = [], []
    for path in files:
        if path.suffix == ".json":
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                bad_json.append({"file": rel(path), "error": f"{type(exc).__name__}: {exc}"})
        if path.suffix == ".py":
            try:
                compile(path.read_text(encoding="utf-8"), rel(path), "exec")
            except SyntaxError as exc:
                bad_python.append({"file": rel(path), "error": f"{exc.msg} (line {exc.lineno})"})
    groups["sources_parse"] = {"ok": not bad_json and not bad_python, "bad_json": bad_json, "bad_python": bad_python,
                               "json_files": sum(1 for p in files if p.suffix == ".json"),
                               "python_files": sum(1 for p in files if p.suffix == ".py")}

    # 6. illustrative labelling of the shipped examples
    cases_path = root / "examples" / "cases.json"
    notice = ""
    case_count = 0
    if cases_path.is_file():
        payload = json.loads(cases_path.read_text(encoding="utf-8"))
        notice = str(payload.get("notice", ""))
        case_count = len(payload.get("cases", []))
    groups["examples_labelled"] = {"ok": "NOT the hidden official cases" in notice and "no platform score" in notice,
                                   "cases": case_count, "notice_chars": len(notice)}

    problems = [name for name, item in groups.items() if not item["ok"]]
    report = {"clear": not problems, "problems": problems, "groups": groups, "root": str(root)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[validate-package] groups={len(groups)} problems={problems} files={len(files)} "
                     f"bytes={total} clear={not problems}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
