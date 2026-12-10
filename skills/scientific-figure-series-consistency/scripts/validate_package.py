#!/usr/bin/env python3
"""Validate the submitted Skill package as a text-only, self-contained bundle.

Checks: text-only extensions, UTF-8, file count/size limits, no symlinks, no
credentials, SKILL.md YAML frontmatter, required submission files, JSON/Python
syntax, and the exact public GitHub directory URL.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
TEXT_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".tex",
    ".py", ".sh", ".js", ".html", ".css", ".svg", ".xml", ".ini",
}
OPTIONAL_BINARY_LIKE = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif",
                        ".tiff", ".docx", ".pptx", ".xlsx", ".zip", ".gz", ".ipynb"}
GITHUB_LINE_1 = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/scientific-figure-series-consistency"
GITHUB_LINE_2 = "SKILL.md"
REQUIRED_FILES = ["SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt", "README.md"]

SECRET_PATTERNS = [
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("openai_style_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}")),
    ("assigned_secret", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
    ("slack_webhook", re.compile(r"https://hooks\.slack\.com/services/")),
]
PRIVATE_PATH_PATTERNS = [
    ("mac_user_path", re.compile(r"/Users/[A-Za-z0-9._-]+/")),
    ("windows_user_path", re.compile(r"C:\\\\Users\\\\[A-Za-z0-9._-]+\\\\")),
]


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    return data.decode("utf-8", errors="strict")


def parse_frontmatter(text: str) -> Dict[str, Any]:
    if not text.startswith("---"):
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}
    out: Dict[str, Any] = {}
    for line in lines[1:end]:
        if not line.strip() or line.strip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip().strip("'\"")
    return out


def validate(root: Path) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    errors: List[str] = []
    warnings: List[str] = []

    def add(name: str, passed: bool, detail: Any) -> None:
        checks.append({"check": name, "pass": bool(passed), "detail": detail})
        if not passed:
            errors.append(name)

    if not root.exists() or not root.is_dir():
        return {"all_pass": False, "checks": [{"check": "root_exists", "pass": False,
                                              "detail": str(root)}], "errors": ["root missing"]}

    files = sorted(path for path in root.rglob("*") if path.is_file() or path.is_symlink())
    symlinks = [path.relative_to(root).as_posix() for path in files if path.is_symlink()]
    add("no_symlinks", not symlinks, symlinks)

    file_count = len(files)
    add("file_count", file_count <= MAX_FILES, {"count": file_count, "max": MAX_FILES})

    offending = []
    total = 0
    text_files = []
    for path in files:
        if path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        size = path.stat().st_size
        total += size
        if suffix in OPTIONAL_BINARY_LIKE or (suffix and suffix not in TEXT_EXTENSIONS):
            offending.append({"path": rel, "suffix": suffix, "reason": "not a text submission type"})
            continue
        if suffix not in TEXT_EXTENSIONS and path.name != "LICENSE":
            offending.append({"path": rel, "reason": "extensionless file is only allowed for LICENSE"})
            continue
        if size > MAX_FILE_BYTES:
            offending.append({"path": rel, "bytes": size, "reason": "file exceeds 500 KB"})
            continue
        try:
            text = _read_text(path)
        except UnicodeDecodeError as exc:
            offending.append({"path": rel, "reason": f"not valid UTF-8: {exc}"})
            continue
        if "\x00" in text:
            offending.append({"path": rel, "reason": "NUL byte in text file"})
            continue
        text_files.append((path, rel, text))
    add("text_only", not offending, offending)
    add("total_size", total <= MAX_TOTAL_BYTES, {"bytes": total, "max": MAX_TOTAL_BYTES})

    missing = [name for name in REQUIRED_FILES if not (root / name).is_file()]
    add("required_files", not missing, missing)

    skill_text = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").exists() else ""
    front = parse_frontmatter(skill_text)
    name_ok = bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(front.get("name", ""))))
    desc = str(front.get("description", "")).strip()
    add("skill_frontmatter", bool(front) and name_ok and len(desc) >= 40,
        {"name": front.get("name"), "description_length": len(desc),
         "name_pattern": "lowercase-hyphenated"})

    submission = (root / "SUBMISSION.md").read_text(encoding="utf-8") if (root / "SUBMISSION.md").exists() else ""
    headings = [h for h in ("好任务", "好作品", "好效果") if h in submission]
    add("submission_headings", len(headings) == 3, headings)

    github = (root / "GITHUB_URL.txt").read_text(encoding="utf-8") if (root / "GITHUB_URL.txt").exists() else ""
    github_lines = [line.rstrip("\r") for line in github.splitlines()]
    add("github_url_exact", len(github_lines) >= 2 and github_lines[0].strip() == GITHUB_LINE_1
        and github_lines[1].strip() == GITHUB_LINE_2,
        {"first": github_lines[0] if github_lines else None,
         "second": github_lines[1] if len(github_lines) > 1 else None})

    secret_hits = []
    private_path_hits = []
    json_errors = []
    python_errors = []
    for path, rel, text in text_files:
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                secret_hits.append({"path": rel, "pattern": label})
        for label, pattern in PRIVATE_PATH_PATTERNS:
            if pattern.search(text):
                private_path_hits.append({"path": rel, "pattern": label})
        if path.suffix.lower() == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                json_errors.append({"path": rel, "error": str(exc)})
        if path.suffix.lower() == ".py":
            try:
                compile(text, str(path), "exec")
            except SyntaxError as exc:
                python_errors.append({"path": rel, "error": str(exc)})
    add("no_secrets", not secret_hits, secret_hits)
    add("no_private_paths", not private_path_hits, private_path_hits)
    add("json_parses", not json_errors, json_errors)
    add("python_compiles", not python_errors, python_errors)

    pycache = [p.relative_to(root).as_posix() for p in root.rglob("__pycache__")]
    add("no_pycache", not pycache, pycache)

    # The two audited reference concept files must not be copied wholesale.
    reference_copies = [rel for _, rel, text in text_files
                        if "auditable-scientific-visualization" in text and len(text) > 20000]
    add("no_wholesale_reference_copy", not reference_copies, reference_copies)

    all_pass = all(check["pass"] for check in checks)
    return {
        "schema_version": "figure-series-package-validation/v1",
        "root": str(root),
        "all_pass": all_pass,
        "checks": checks,
        "errors": [c["check"] for c in checks if not c["pass"]],
        "warnings": warnings,
        "stats": {"files": file_count, "text_files": len(text_files), "total_bytes": total},
    }


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv[1:])
    report = validate(Path(args.root).resolve())
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
