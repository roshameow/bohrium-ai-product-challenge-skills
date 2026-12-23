#!/usr/bin/env python3
"""precheck.py - fast install self-check (< 1 s). Run this BEFORE the case loop.

  python3 /skills/weekly-skill/scripts/precheck.py
  python3 scripts/precheck.py --skill-root /skills/weekly-skill --json

Checks (all diagnostic; PASS/FAIL is never a refusal and the exit code is 0):
  * required package files exist;
  * resources/kg-policy.json parses and its declared constants match the table
    published in SKILL.md between the CONSTANTS-TABLE markers (drift detection);
  * every Python source compiles;
  * SKILL.md has YAML frontmatter with `name` and `description`;
  * package hygiene: <= 50 UTF-8 text files, <= 500 KB per file, <= 2 MB total,
    no symlinks, no forbidden suffixes (.jsonl/.ndjson/.sha256), no __pycache__ /
    *.pyc, no absolute home path, no secret-shaped strings;
  * no fail-closed / refusal switch words in shipped scripts.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re
import time

FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}
MAX_FILES = 50
MAX_FILE_BYTES = 500_000
MAX_TOTAL_BYTES = 2_000_000
BANNED_SWITCH_WORDS = ["--strict", "--fail-closed", "--refuse", "fail_closed", "abort_on_invalid"]
HOME_PATH_RE = re.compile(r"/Users/[A-Za-z]|/home/[A-Za-z]")
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}"),
    re.compile(r"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}"),
]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fast install self-check (diagnostic, exit 0).")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    root = pathlib.Path(args.skill_root)
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:240]})

    # ---- policy ----
    policy = None
    try:
        policy = json.loads((root / "resources" / "kg-policy.json").read_text(encoding="utf-8"))
        check("resources/kg-policy.json parses", True, "bytes=%d" % (root / "resources" / "kg-policy.json").stat().st_size)
    except Exception as exc:  # noqa: BLE001
        check("resources/kg-policy.json parses", False, "%s: %s" % (type(exc).__name__, exc))
        policy = {}

    # ---- required files ----
    req = (policy.get("precheck") or {}).get("required_files") or []
    missing = [f for f in req if not (root / f).exists()]
    check("all required files exist", not missing, "missing=%s" % missing[:8])

    # ---- published constants table in SKILL.md vs policy ----
    skill_md = root / "SKILL.md"
    skill_text = skill_md.read_text(encoding="utf-8") if skill_md.exists() else ""
    check("SKILL.md exists", skill_md.exists())
    check("SKILL.md starts with YAML frontmatter", skill_text.startswith("---"))
    fm = skill_text.split("---")[1] if skill_text.count("---") >= 2 else ""
    check("SKILL.md frontmatter has name", bool(re.search(r"^name:\s*\S+", fm, re.M)))
    check("SKILL.md frontmatter has description", bool(re.search(r"^description:\s*\S+", fm, re.M)))
    table = {}
    m = re.search(r"<!-- CONSTANTS-TABLE -->(.*?)<!-- /CONSTANTS-TABLE -->", skill_text, re.S)
    if m:
        for line in m.group(1).splitlines():
            row = re.match(r"\|\s*`([A-Za-z0-9_]+)`\s*\|\s*([^|]+?)\s*\|", line)
            if row:
                table[row.group(1)] = row.group(2).strip()
    check("SKILL.md publishes the CONSTANTS-TABLE", bool(table), "rows=%d" % len(table))
    limits = policy.get("limits") or {}
    drift = []
    expected = {}
    for k, v in limits.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            expected[k] = v
    qd = policy.get("query_defaults") or {}
    if "min_executed_queries" in qd:
        expected["min_executed_queries"] = qd["min_executed_queries"]
    expected["entity_type_count"] = len(policy.get("entity_types") or [])
    expected["relation_type_count"] = len(policy.get("relation_types") or {})
    expected["status_count"] = len(policy.get("statuses") or [])
    expected["alignment_decision_count"] = len(policy.get("alignment_decisions") or [])
    expected["max_files"] = MAX_FILES
    expected["max_file_bytes"] = MAX_FILE_BYTES
    expected["max_total_bytes"] = MAX_TOTAL_BYTES
    for k, v in expected.items():
        if k not in table:
            drift.append("missing:%s" % k)
        elif str(table[k]).strip("` ") != str(v):
            drift.append("%s=%s!=%s" % (k, table[k], v))
    check("SKILL.md constants table matches kg-policy.json (no drift)", not drift, drift[:8])

    # ---- scripts compile ----
    bad_py = []
    for pyf in sorted(root.rglob("*.py")):
        try:
            compile(pyf.read_text(encoding="utf-8"), str(pyf), "exec")
        except Exception as exc:  # noqa: BLE001
            bad_py.append("%s: %s" % (pyf.name, type(exc).__name__))
    check("every Python source compiles", not bad_py, bad_py[:5])

    # ---- advisory entry points: no refusal switch words ----
    banned_hits = []
    for pyf in sorted(root.rglob("*.py")):
        if pyf.name == "precheck.py":
            continue  # this file defines the banned-word list; it is the scanner, not a caller
        body = pyf.read_text(encoding="utf-8")
        for word in BANNED_SWITCH_WORDS:
            if word in body:
                banned_hits.append("%s:%s" % (pyf.name, word))
    check("no fail-closed / refusal switch words in shipped scripts", not banned_hits, banned_hits[:5])
    entry_ok = True
    for name in ("kg_pipeline.py", "kg_query.py", "result_check.py", "precheck.py",
                 "self_test.py", "resource_guard.py", "ab_harness.py"):
        p = root / "scripts" / name
        if not p.exists():
            entry_ok = False
            continue
        body = p.read_text(encoding="utf-8")
        if "return 0" not in body:
            entry_ok = False
    check("advisory entry points return exit code 0", entry_ok)

    # ---- examples ----
    ex_ok = (root / "examples" / "README.md").exists() and (root / "examples" / "minimal-example.md").exists()
    check("examples ship README and minimal-example", ex_ok)
    ex_result = root / "examples" / "example-case" / "EX01" / "expected" / "result.json"
    if ex_result.exists():
        try:
            ex = json.loads(ex_result.read_text(encoding="utf-8"))
            note = json.dumps(ex, ensure_ascii=False) + (root / "examples" / "README.md").read_text(encoding="utf-8")
            check("shipped example is explicitly labelled illustrative",
                  "illustrative" in note.casefold() or "示意" in note or "示例" in note)
        except Exception:  # noqa: BLE001
            check("shipped example result.json parses", False)

    # ---- package hygiene ----
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    skill_files = [p for p in files if "__pycache__" not in p.as_posix()]
    check("file count <= %d" % MAX_FILES, len(files) <= MAX_FILES, len(files))
    total = sum(p.stat().st_size for p in files)
    check("total bytes <= %d" % MAX_TOTAL_BYTES, total <= MAX_TOTAL_BYTES, total)
    big = [p.relative_to(root).as_posix() for p in files if p.stat().st_size > MAX_FILE_BYTES]
    check("every file <= %d bytes" % MAX_FILE_BYTES, not big, big[:5])
    symlinks = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_symlink()]
    check("no symlinks", not symlinks, symlinks[:5])
    forbidden = [p.relative_to(root).as_posix() for p in files
                 if p.suffix.lower() in FORBIDDEN_SUFFIXES]
    check("no forbidden resource suffixes (.jsonl/.ndjson/.sha256)", not forbidden, forbidden[:5])
    cache = [p.relative_to(root).as_posix() for p in files
             if "__pycache__" in p.as_posix() or p.suffix == ".pyc"]
    check("no __pycache__ / .pyc", not cache, cache[:5])
    non_utf8 = []
    home_hits = []
    secret_hits = []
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
    check("all files are UTF-8 text", not non_utf8, non_utf8[:5])
    check("no absolute home path leaked", not home_hits, home_hits[:5])
    check("no secret-shaped strings", not secret_hits, secret_hits[:5])

    failed = [c for c in checks if not c["ok"]]
    payload = {
        "schema": "literature-knowledge-graph/precheck-v1",
        "advisory": True,
        "verdict": "PASS" if not failed else "FAIL",
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(failed),
        "failed": failed,
        "files": len(files),
        "bytes": total,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "budget_ms": int(limits.get("precheck_budget_ms", 1000)),
        "note": "fast install diagnostic; always exits 0",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("precheck", payload["verdict"], "%d/%d" % (payload["checks_passed"], payload["checks_total"]),
              "%.1f ms" % payload["elapsed_ms"])
        for f in failed:
            print("  FAIL", f["check"], "-", f["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
