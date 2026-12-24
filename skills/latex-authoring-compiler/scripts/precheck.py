#!/usr/bin/env python3
"""precheck.py - fast install self-check (< 1 s by published budget).

  python3 scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Checks (diagnostic; PASS/FAIL is never a refusal and the exit code is always 0):
  * required package files exist;
  * resources/latex-policy.json parses and the published constants table in
    SKILL.md matches the policy (drift detection);
  * every Python source compiles;
  * advisory entry points return 0;
  * examples are explicitly labelled illustrative;
  * package hygiene: <= 50 UTF-8 text files, <= 500 KB per file, <= 2 MB total,
    no symlinks, no forbidden suffixes (.jsonl/.ndjson/.sha256/.xml),
    no __pycache__/*.pyc, no absolute home path, no secret-shaped strings;
  * wall time is measured against precheck_budget_ms.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re
import time

MAX_FILES = 50
MAX_FILE_BYTES = 500_000
MAX_TOTAL_BYTES = 2_000_000
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".xml"}
BANNED_SWITCH_WORDS = ["--strict", "--fail-closed", "--refuse", "fail_closed", "abort_on_invalid"]
HOME_PATH_RE = re.compile(r"/Users/[A-Za-z]|/home/[A-Za-z]")
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}"),
    re.compile(r"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}"),
]


def read_constants_table(skill_text):
    table = {}
    m = re.search(r"<!-- CONSTANTS-TABLE -->(.*?)<!-- /CONSTANTS-TABLE -->", skill_text, re.S)
    if m:
        for line in m.group(1).splitlines():
            row = re.match(r"\|\s*`([A-Za-z0-9_]+)`\s*\|\s*([^|]+?)\s*\|", line)
            if row:
                table[row.group(1)] = row.group(2).strip()
    return table


def run_check(root):
    root = pathlib.Path(root)
    checks = []
    t0 = time.perf_counter()

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})

    policy = None
    try:
        policy = json.loads((root / "resources" / "latex-policy.json").read_text(encoding="utf-8"))
        check("resources/latex-policy.json parses", True,
              "bytes=%d" % (root / "resources" / "latex-policy.json").stat().st_size)
    except Exception as exc:  # noqa: BLE001
        check("resources/latex-policy.json parses", False, "%s: %s" % (type(exc).__name__, exc))
        policy = {}

    req = policy.get("precheck_required_files") or []
    missing = [f for f in req if not (root / f).exists()]
    check("all required files exist", not missing, "missing=%s" % missing[:8])

    skill_md = root / "SKILL.md"
    skill_text = skill_md.read_text(encoding="utf-8") if skill_md.exists() else ""
    check("SKILL.md exists", skill_md.exists())
    check("SKILL.md starts with YAML frontmatter", skill_text.startswith("---"))
    fm = skill_text.split("---")[1] if skill_text.count("---") >= 2 else ""
    check("SKILL.md frontmatter has name", bool(re.search(r"^name:\s*\S+", fm, re.M)))
    check("SKILL.md frontmatter has description", bool(re.search(r"^description:\s*\S+", fm, re.M)))
    table = read_constants_table(skill_text)
    check("SKILL.md publishes the CONSTANTS-TABLE", bool(table), "rows=%d" % len(table))
    expected = {}
    for k, v in (policy.get("limits") or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            expected[k] = v
    expected["status_count"] = len(policy.get("statuses") or [])
    expected["compile_status_count"] = len(policy.get("compile_statuses") or [])
    expected["check_status_count"] = len(policy.get("check_statuses") or [])
    expected["severity_count"] = len(policy.get("severities") or [])
    expected["check_count"] = len(policy.get("check_catalog") or [])
    expected["section_level_count"] = len(policy.get("section_commands") or {})
    expected["citation_command_count"] = len(policy.get("citation_commands") or [])
    expected["ref_command_count"] = len(policy.get("ref_commands") or [])
    drift = []
    for k, v in expected.items():
        if k not in table:
            drift.append("missing:%s" % k)
        elif str(table[k]).strip("` ") != str(v):
            drift.append("%s=%s!=%s" % (k, table[k], v))
    check("SKILL.md constants table matches latex-policy.json (no drift)", not drift, drift[:8])

    bad_py = []
    for pyf in sorted(root.rglob("*.py")):
        try:
            compile(pyf.read_text(encoding="utf-8"), str(pyf), "exec")
        except Exception as exc:  # noqa: BLE001
            bad_py.append("%s: %s" % (pyf.relative_to(root).as_posix(), type(exc).__name__))
    check("every Python source compiles", not bad_py, bad_py[:5])

    banned_hits = []
    for pyf in sorted(root.rglob("*.py")):
        if pyf.name == "precheck.py":
            continue
        body = pyf.read_text(encoding="utf-8")
        for word in BANNED_SWITCH_WORDS:
            if word in body:
                banned_hits.append("%s:%s" % (pyf.name, word))
    check("no fail-closed / refusal switch words in shipped scripts", not banned_hits, banned_hits[:5])

    entry_ok = True
    entry_missing = []
    for name in ("latex_pipeline.py", "result_check.py", "precheck.py", "self_test.py",
                 "resource_guard.py", "ab_harness.py", "validate_package.py"):
        p = root / "scripts" / name
        if not p.exists() or "return 0" not in p.read_text(encoding="utf-8"):
            entry_ok = False
            entry_missing.append(name)
    check("advisory entry points return exit code 0", entry_ok, entry_missing)

    ex_ok = (root / "examples" / "README.md").exists() and (root / "examples" / "minimal-example.md").exists()
    check("examples ship README and minimal-example", ex_ok)
    try:
        ex_text = (root / "examples" / "README.md").read_text(encoding="utf-8")
        ex_res = (root / "examples" / "example-case" / "EX01" / "expected" / "result.json").read_text(encoding="utf-8")
        check("shipped examples are explicitly labelled illustrative",
              ("illustrative" in ex_text.casefold() or "示意" in ex_text or "示例" in ex_text)
              and ("illustrative" in ex_res.casefold() or "synthetic" in ex_res.casefold()
                   or "示意" in ex_res or "示例" in ex_res))
    except Exception:  # noqa: BLE001
        check("shipped examples are explicitly labelled illustrative", False, "missing example text")

    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    check("file count <= %d" % MAX_FILES, len(files) <= MAX_FILES, len(files))
    total = sum(p.stat().st_size for p in files)
    check("total bytes <= %d" % MAX_TOTAL_BYTES, total <= MAX_TOTAL_BYTES, total)
    big = [p.relative_to(root).as_posix() for p in files if p.stat().st_size > MAX_FILE_BYTES]
    check("every file <= %d bytes" % MAX_FILE_BYTES, not big, big[:5])
    symlinks = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_symlink()]
    check("no symlinks", not symlinks, symlinks[:5])
    forbidden = [p.relative_to(root).as_posix() for p in files if p.suffix.lower() in FORBIDDEN_SUFFIXES]
    check("no forbidden resource suffixes (.jsonl/.ndjson/.sha256/.xml)", not forbidden, forbidden[:5])
    cache = [p.relative_to(root).as_posix() for p in files
             if "__pycache__" in p.as_posix() or p.suffix == ".pyc"]
    check("no __pycache__ / .pyc", not cache, cache[:5])
    non_utf8, home_hits, secret_hits = [], [], []
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            body = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            non_utf8.append(rel)
            continue
        if HOME_PATH_RE.search(body):
            home_hits.append(rel)
        if any(rx.search(body) for rx in SECRET_PATTERNS):
            secret_hits.append(rel)
    check("all files UTF-8 text", not non_utf8, non_utf8[:5])
    check("no absolute home path", not home_hits, home_hits[:5])
    check("no secret-shaped strings", not secret_hits, secret_hits[:5])

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    budget = int((policy.get("limits") or {}).get("precheck_budget_ms", 1000))
    check("precheck wall time within %d ms" % budget, elapsed_ms <= budget, "elapsed_ms=%s" % elapsed_ms)
    passed = sum(1 for c in checks if c["ok"])
    return {
        "verdict": "PASS" if passed == len(checks) else "FAIL",
        "advisory": True,
        "passed": passed,
        "total": len(checks),
        "elapsed_ms": elapsed_ms,
        "files": len(files),
        "bytes": total,
        "checks": checks,
        "failed": [c for c in checks if not c["ok"]],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fast install self-check (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run_check(args.skill_root)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("precheck=%s passed=%d/%d files=%d bytes=%d elapsed_ms=%s"
              % (res["verdict"], res["passed"], res["total"], res["files"], res["bytes"],
                 res["elapsed_ms"]))
        for c in res["failed"]:
            print("  FAIL", c["check"], c["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
