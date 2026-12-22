#!/usr/bin/env python3
"""Fast install pre-check for the figure-text-repair-bilingual Skill package.

Runs in well under a second and is read-only. It proves the things that can be
checked mechanically before a run:

1. ``scripts/label_relayout.py`` embeds exactly the same policy dictionary as
   ``resources/typography-policy.json`` (single constant source, no drift);
2. every published check carries a title, a required rule, a method and an
   attributed basis;
3. ``SKILL.md`` carries a ``name`` / ``description`` YAML frontmatter pair and
   ``SUBMISSION.md`` sits at the package root with the three required headings;
4. ``GITHUB_URL.txt`` first line is the exact public directory of this Skill;
5. package hygiene: text-only file types, no symlinks, no cache directories,
   UTF-8 only, within 50 files / 2,000,000 bytes / 500,000 bytes per file;
6. no credential-shaped value and no absolute personal path anywhere;
7. the runtime paths keep the advisory exit-code contract (exit 0 by default);
8. the shipped examples are labelled as author examples.

Usage::

    python3 scripts/precheck.py [<package-root>] [--json]

Exit code 0 always; ``clear`` in the JSON says whether every group passed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import label_relayout as engine  # noqa: E402

EXPECTED_GITHUB = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/figure-text-repair-bilingual"
CREDENTIAL_PATTERNS = [
    r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}",
    r"\bsk-[A-Za-z0-9]{16,}",
    r"\bcpk_[A-Za-z0-9_\-]{16,}",
    r"(?<!\d)1[3-9]\d{9}(?!\d)",
]
PERSONAL_PATH_PATTERNS = [r"/Users/[A-Za-z0-9._-]+", r"/home/[A-Za-z0-9._-]+", r"[A-Za-z]:\\\\Users\\\\"]
RUNTIME_PATHS = ["SKILL.md", "relayout.py", "scripts/label_relayout.py", "scripts/locate_text.py",
                 "scripts/verify_labels.py", "scripts/precheck.py", "scripts/self_test.py",
                 "scripts/resource_guard.py", "scripts/ab_harness.py"]


def main(argv=None) -> int:
    started = time.time()
    parser = argparse.ArgumentParser(description="Fast install pre-check.")
    parser.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    policy_path = root / "resources" / "typography-policy.json"
    groups: dict = {}
    problems: list = []

    def group(name: str, ok: bool, detail: dict):
        groups[name] = {"ok": bool(ok), **detail}
        if not ok:
            problems.append(name)

    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    mirror = json.loads(engine.POLICY_MIRROR_JSON)
    group("policy_mirror_equals_policy_file", mirror == policy,
          {"policy_bytes": policy_path.stat().st_size, "mirror_keys": len(mirror)})

    catalog = policy.get("checks", [])
    ids = [row.get("id") for row in catalog]
    complete = all(row.get("id") and row.get("title") and row.get("required") and row.get("method")
                   and row.get("basis") for row in catalog)
    group("check_catalog_complete", complete and len(set(ids)) == len(ids),
          {"checks": len(catalog), "unique_ids": len(set(ids)),
           "label_level": sum(1 for i in ids if str(i).startswith("L")),
           "case_level": sum(1 for i in ids if str(i).startswith("C"))})

    skill = (root / "SKILL.md").read_text(encoding="utf-8") if (root / "SKILL.md").is_file() else ""
    front = re.match(r"^---\n(.*?)\n---\n", skill, re.S)
    name_match = re.search(r"^name:\s*(\S+)\s*$", front.group(1), re.M) if front else None
    desc_match = re.search(r"^description:\s*(.+)$", front.group(1), re.M) if front else None
    description = desc_match.group(1).strip() if desc_match else ""
    if front and description in ("|", ">", "|-", ">-"):
        block = front.group(1).split("\n")
        index = next(i for i, line in enumerate(block) if line.startswith("description:"))
        description = " ".join(line.strip() for line in block[index + 1:] if line.strip().startswith((" ", "\t")))
    group("skill_frontmatter", bool(name_match) and len(description) >= 60,
          {"name": name_match.group(1) if name_match else None, "description_chars": len(description)})

    submission = (root / "SUBMISSION.md").read_text(encoding="utf-8") if (root / "SUBMISSION.md").is_file() else ""
    headings = [h for h in ("好任务", "好作品", "好效果") if re.search(r"^#{1,3}\s*" + h, submission, re.M)]
    group("submission_three_headings", len(headings) == 3 and (root / "SUBMISSION.md").is_file(),
          {"headings_found": headings, "bytes": len(submission.encode("utf-8"))})

    github = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if (root / "GITHUB_URL.txt").is_file() else []
    group("github_url_line1", bool(github) and github[0].strip() == EXPECTED_GITHUB,
          {"line1": github[0].strip() if github else None, "lines": len(github)})

    limits = policy["platform_limits"]
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    total = sum(p.stat().st_size for p in files)
    oversized = [str(p.relative_to(root)) for p in files if p.stat().st_size > limits["max_file_bytes"]]
    forbidden = [str(p.relative_to(root)) for p in files
                 if p.suffix.lower() in limits["forbidden_suffixes"]]
    caches = [str(p.relative_to(root)) for p in files if "__pycache__" in p.parts or p.suffix == ".pyc"]
    bad_utf8 = []
    for path in files:
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            bad_utf8.append(str(path.relative_to(root)))
    group("package_hygiene",
          len(files) <= limits["max_text_files"] and total <= limits["max_total_bytes"] and not symlinks
          and not oversized and not forbidden and not caches and not bad_utf8,
          {"files": len(files), "total_bytes": total, "symlinks": len(symlinks), "oversized": oversized,
           "forbidden_suffixes": forbidden, "caches": caches, "non_utf8": bad_utf8,
           "limits": {"files": limits["max_text_files"], "total_bytes": limits["max_total_bytes"],
                      "file_bytes": limits["max_file_bytes"]}})

    cred_hits, path_hits = [], []
    for path in files:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if not path.name.startswith("MANIFEST"):
            for pattern in CREDENTIAL_PATTERNS:
                if re.search(pattern, text):
                    cred_hits.append({"file": rel, "pattern": pattern[:24]})
                    break
        for pattern in PERSONAL_PATH_PATTERNS:
            if re.search(pattern, text):
                path_hits.append({"file": rel, "pattern": pattern[:16]})
                break
    group("no_credentials_no_personal_paths", not cred_hits and not path_hits,
          {"credential_hits": cred_hits, "personal_path_hits": path_hits,
           "manifest_exempted": any(p.name.startswith("MANIFEST") for p in files)})

    advisory_ok = True
    details = {}
    for rel in RUNTIME_PATHS:
        path = root / rel
        if not path.is_file():
            details[rel] = "missing"
            advisory_ok = False
            continue
        text = path.read_text(encoding="utf-8")
        hard_exit = re.search(r"sys\.exit\(\s*[1-9]", text) or re.search(r"raise SystemExit\(\s*[1-9]\s*\)", text)
        opt_in_only = "--exit-code-on-diagnostics" in text or "exit-code-on-diff" in text or rel in (
            "scripts/precheck.py", "scripts/self_test.py", "scripts/resource_guard.py", "scripts/ab_harness.py")
        details[rel] = {"hard_exit": bool(hard_exit), "opt_in_flag_documented": bool(opt_in_only)}
        if hard_exit and not opt_in_only:
            advisory_ok = False
    group("advisory_exit_code_contract", advisory_ok, details)

    cases_path = root / "examples" / "cases.json"
    examples = json.loads(cases_path.read_text(encoding="utf-8")) if cases_path.is_file() else {}
    notice = str(examples.get("notice", ""))
    labelled = "NOT the hidden official cases" in notice and "no platform score" in notice
    group("examples_labelled_illustrative", labelled,
          {"cases": len(examples.get("cases", [])), "notice_chars": len(notice)})

    elapsed_ms = round((time.time() - started) * 1000, 1)
    group("precheck_under_budget", elapsed_ms <= policy["budgets"]["precheck_max_ms"],
          {"elapsed_ms": elapsed_ms, "budget_ms": policy["budgets"]["precheck_max_ms"]})

    report = {"clear": not problems, "groups": groups, "problems": problems,
              "root": str(root), "elapsed_ms": elapsed_ms,
              "advisory_exit_code": policy.get("advisory_exit_code", 0)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[precheck] groups={len(groups)} problems={len(problems)} elapsed={elapsed_ms} ms "
                     f"clear={not problems}\n")
    return int(policy.get("advisory_exit_code", 0))


if __name__ == "__main__":
    raise SystemExit(main())
