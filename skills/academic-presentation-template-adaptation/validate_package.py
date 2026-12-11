#!/usr/bin/env python3
"""Audit this Harbor text-only Skill package against organizer limits."""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_FILES = 50
MAX_FILE = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024


def main() -> int:
    issues = []; rows = []
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    links = sorted(p for p in ROOT.rglob("*") if p.is_symlink())
    if links: issues.append({"type": "symlinks", "paths": [str(p.relative_to(ROOT)) for p in links]})
    if len(files) > MAX_FILES: issues.append({"type": "too_many_files", "count": len(files)})
    total = 0
    for p in files:
        rel = p.relative_to(ROOT).as_posix(); data = p.read_bytes(); total += len(data)
        if len(data) > MAX_FILE: issues.append({"type": "file_too_large", "path": rel, "bytes": len(data)})
        try: text = data.decode("utf-8")
        except UnicodeDecodeError:
            issues.append({"type": "non_utf8_or_binary", "path": rel}); text = ""
        if p.suffix == ".py":
            try: ast.parse(text, filename=rel)
            except SyntaxError as exc: issues.append({"type": "python_syntax", "path": rel, "line": exc.lineno, "message": exc.msg})
        rows.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    if total > MAX_TOTAL: issues.append({"type": "package_too_large", "bytes": total})
    skill = ROOT / "SKILL.md"
    if not skill.is_file(): issues.append({"type": "missing_skill"})
    else:
        text = skill.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m: issues.append({"type": "invalid_frontmatter"})
        else:
            fm = m.group(1)
            if not re.search(r"^name:\s*\S+", fm, re.M): issues.append({"type": "missing_frontmatter_name"})
            if not re.search(r"^description:\s*\S+", fm, re.M): issues.append({"type": "missing_frontmatter_description"})
    for required in ("SUBMISSION.md", "README.md", "minimal-example.json"):
        if not (ROOT/required).is_file(): issues.append({"type": "missing_required", "path": required})
    report = {"valid": not issues, "file_count": len(files), "total_bytes": total, "limits": {
        "files": MAX_FILES, "per_file_bytes": MAX_FILE, "total_bytes": MAX_TOTAL}, "issues": issues, "files": rows}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if not issues else 2


if __name__ == "__main__":
    raise SystemExit(main())
