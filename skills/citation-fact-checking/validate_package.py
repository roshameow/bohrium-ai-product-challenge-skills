#!/usr/bin/env python3
"""Validate this text-only Skill package against the challenge size/shape limits."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED = {
    "SKILL.md",
    "SUBMISSION.md",
    "MANIFEST.txt",
    "README.md",
    "audit-rules.md",
    "output-contract.md",
    "check_result.py",
    "examples/synthetic_case.json",
    "examples/synthetic_result.json",
    "evidence/design-basis.md",
}
ALLOWED = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg", ""
}
MAX_FILES = 50
MAX_FILE = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    rels = {p.relative_to(ROOT).as_posix() for p in files}

    for rel in sorted(REQUIRED - rels):
        errors.append(f"missing required file: {rel}")
    if len(files) > MAX_FILES:
        errors.append(f"file count {len(files)} exceeds {MAX_FILES}")

    total = 0
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        size = path.stat().st_size
        total += size
        if size > MAX_FILE:
            errors.append(f"{rel}: {size} bytes exceeds {MAX_FILE}")
        if path.suffix.lower() not in ALLOWED:
            errors.append(f"{rel}: disallowed extension {path.suffix!r}")
        if path.is_symlink():
            errors.append(f"{rel}: symlinks are not allowed")
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"{rel}: not valid UTF-8")
    if total > MAX_TOTAL:
        errors.append(f"total size {total} exceeds {MAX_TOTAL}")

    skill = ROOT / "SKILL.md"
    if skill.exists():
        lines = skill.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0] != "---":
            errors.append("SKILL.md: missing opening YAML delimiter")
        else:
            try:
                end = lines.index("---", 1)
            except ValueError:
                errors.append("SKILL.md: missing closing YAML delimiter")
            else:
                fm = lines[1:end]
                names = [x for x in fm if x.startswith("name:")]
                descriptions = [x for x in fm if x.startswith("description:")]
                if len(names) != 1 or not names[0].split(":", 1)[1].strip():
                    errors.append("SKILL.md: requires one nonempty name")
                if len(descriptions) != 1 or not descriptions[0].split(":", 1)[1].strip():
                    errors.append("SKILL.md: requires one nonempty description")

    for rel in ("examples/synthetic_case.json", "examples/synthetic_result.json"):
        path = ROOT / rel
        if path.exists():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON: {exc}")

    manifest = ROOT / "MANIFEST.txt"
    if manifest.exists():
        declared: dict[str, str] = {}
        for lineno, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            parts = line.split(None, 1)
            if len(parts) != 2 or not parts[1].startswith("./"):
                errors.append(f"MANIFEST.txt:{lineno}: expected '<sha256>  ./relative/path'")
                continue
            digest, rel = parts[0], parts[1][2:]
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                errors.append(f"MANIFEST.txt:{lineno}: invalid SHA-256")
                continue
            if rel in declared:
                errors.append(f"MANIFEST.txt:{lineno}: duplicate path {rel}")
            declared[rel] = digest
        expected = sorted(rel for rel in rels if rel != "MANIFEST.txt")
        if sorted(declared) != expected:
            errors.append("MANIFEST.txt: path set does not exactly match package files excluding MANIFEST.txt")
        for rel, digest in declared.items():
            path = ROOT / rel
            if path.is_file():
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if actual != digest:
                    errors.append(f"MANIFEST.txt: digest mismatch for {rel}")

    checker = ROOT / "check_result.py"
    example = ROOT / "examples/synthetic_result.json"
    checker_output = None
    if checker.exists() and example.exists():
        cp = subprocess.run(
            [sys.executable, str(checker), str(example), "--no-artifact-check"],
            text=True,
            capture_output=True,
        )
        checker_output = cp.stdout.strip() or cp.stderr.strip()
        if cp.returncode != 0:
            errors.append(f"synthetic result validator failed: {checker_output}")

    report = {
        "valid": not errors,
        "root": str(ROOT),
        "file_count": len(files),
        "total_bytes": total,
        "max_files": MAX_FILES,
        "max_file_bytes": MAX_FILE,
        "max_total_bytes": MAX_TOTAL,
        "errors": errors,
        "warnings": warnings,
        "synthetic_validator": json.loads(checker_output) if checker_output and checker_output.startswith("{") else checker_output,
        "files": [{"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size} for p in files],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
