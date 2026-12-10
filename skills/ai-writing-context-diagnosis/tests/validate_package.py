#!/usr/bin/env python3
"""Validate Harbor limits, text-only/privacy rules, and package identity."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ALLOWED = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg", ""}
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(?:sk[-_](?:proj[-_])?|ghp_|github_pat_|hht_)[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"(?i)\b(?:api[_ -]?key|password|access[_ -]?token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
]
PRIVATE_PATHS = [
    re.compile("/" + "Users" + r"/[^/\s]+/"),
    re.compile(r"(?i)[A-Z]:\\" + "Users" + r"\\"),
    re.compile("/" + "home" + r"/[^/\s]+/"),
]
REQUIRED = {
    "SKILL.md", "SUBMISSION.md", "README.md", "M02_SYNTHETIC_RUN.md", "GITHUB_URL.txt",
    "CASE_MATERIAL_STATUS.md", "resources/protocol.md", "resources/result-schema.json",
    "resources/adversarial-cases.json", "scripts/extract_docx.py", "scripts/validate_result.py",
    "examples/synthetic_result.json", "tests/selftest.py", "tests/test_adversarial_policy.py",
    "tests/validate_package.py",
}


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = []
    paths = list(root.rglob("*"))
    symlinks = [p.relative_to(root) for p in paths if p.is_symlink()]
    files = sorted(p for p in paths if p.is_file())
    if symlinks:
        problems.append(f"symlinks are not allowed: {symlinks}")
    if len(files) > 50:
        problems.append(f"too many files: {len(files)}")
    total = sum(p.stat().st_size for p in files)
    if total > 2 * 1024 * 1024:
        problems.append(f"package exceeds 2 MiB: {total}")
    rels = {str(p.relative_to(root)) for p in files}
    for missing in sorted(REQUIRED - rels):
        problems.append(f"missing required file: {missing}")

    for p in files:
        rel = p.relative_to(root)
        if "__pycache__" in p.parts or p.suffix.lower() == ".pyc":
            problems.append(f"generated Python cache is not allowed: {rel}")
        if p.suffix.lower() not in ALLOWED:
            problems.append(f"disallowed extension: {rel}")
        if p.stat().st_size > 500 * 1024:
            problems.append(f"file exceeds 500 KiB: {rel}")
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {rel}")
            continue
        if "\x00" in text:
            problems.append(f"NUL byte in text file: {rel}")
        for rx in SECRET_PATTERNS:
            if rx.search(text):
                problems.append(f"possible credential in {rel}")
        for rx in PRIVATE_PATHS:
            if rx.search(text):
                problems.append(f"personal absolute path in {rel}")
        if p.suffix.lower() == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                problems.append(f"invalid JSON {rel}: {exc}")

    skill_path = root / "SKILL.md"
    skill = skill_path.read_text(encoding="utf-8") if skill_path.exists() else ""
    m = re.match(r"^---\n(.*?)\n---\n", skill, re.S)
    if not m:
        problems.append("SKILL.md lacks YAML frontmatter")
    else:
        front = m.group(1)
        if not re.search(r"^name:\s*[a-z0-9-]+\s*$", front, re.M):
            problems.append("frontmatter name is missing or invalid")
        if not re.search(r"^description:\s*\S.+$", front, re.M):
            problems.append("frontmatter description is missing")
    if "faithful-scientific-rewrite" in skill:
        problems.append("SKILL.md still identifies as the rewrite Skill")
    if "scientific_writing_context_judgment" not in skill:
        problems.append("SKILL.md does not state the runtime task identity")
    if "/skills/weekly-skill" not in skill:
        problems.append("SKILL.md does not use the official /skills/weekly-skill mount path")

    submission = (root / "SUBMISSION.md").read_text(encoding="utf-8") if (root / "SUBMISSION.md").exists() else ""
    for heading in ("# 好任务", "# 好作品", "# 好效果"):
        if heading not in submission:
            problems.append(f"SUBMISSION.md is missing required heading: {heading}")

    validator = root / "scripts" / "validate_result.py"
    example = root / "examples" / "synthetic_result.json"
    if validator.is_file() and example.is_file():
        completed = subprocess.run(
            [sys.executable, str(validator), str(example), "--structural-only"],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if completed.returncode != 0:
            problems.append("examples/synthetic_result.json fails validate_result.py")

    github = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if (root / "GITHUB_URL.txt").exists() else []
    if len(github) < 2 or not github[0].startswith("https://github.com/") or github[1] != "SKILL.md":
        problems.append("GITHUB_URL.txt must contain intended GitHub URL then SKILL.md")

    report = {"files": len(files), "bytes": total, "valid": not problems, "problems": problems}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
