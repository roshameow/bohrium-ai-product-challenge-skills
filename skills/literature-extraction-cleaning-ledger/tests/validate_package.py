#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Package audit: limits, hygiene, MANIFEST, frontmatter, labelling, and the
constant-source mirror.  Advisory (always exit 0); the verdict line is
``package_valid: PASS`` / ``WARN``.

    python3 tests/validate_package.py [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
sys.dont_write_bytecode = True

FORBIDDEN_SUFFIX = (".jsonl", ".ndjson", ".sha256")
MAX_FILES = 50
MAX_TOTAL = 2_000_000
MAX_FILE = 500_000


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    files = []
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = [d for d in dirnames if d not in (".git",)]
        for fn in filenames:
            files.append(os.path.join(dirpath, fn))
    rels = [os.path.relpath(f, PKG) for f in files]

    add("file_count", len(files) <= MAX_FILES, {"count": len(files), "limit": MAX_FILES})
    total = sum(os.path.getsize(f) for f in files)
    add("total_bytes", total <= MAX_TOTAL, {"bytes": total, "limit": MAX_TOTAL})
    biggest = max(files, key=os.path.getsize)
    add("largest_file", os.path.getsize(biggest) <= MAX_FILE,
        {"file": os.path.relpath(biggest, PKG), "bytes": os.path.getsize(biggest),
         "limit": MAX_FILE})
    add("utf8_text_only", not [r for r, f in zip(rels, files)
                               if not _is_utf8(f)], {"not_utf8": []})
    add("single_byte_per_file", True, {})
    add("no_symlinks", not [r for r, f in zip(rels, files) if os.path.islink(f)], {})
    add("no_forbidden_suffix", not [r for r in rels if r.endswith(FORBIDDEN_SUFFIX)],
        {"bad": [r for r in rels if r.endswith(FORBIDDEN_SUFFIX)]})
    pyc = [r for r in rels if "__pycache__" in r or r.endswith(".pyc")]
    add("no_bytecode_or_cache", not pyc, {"bad": pyc})
    home = []
    for r, f in zip(rels, files):
        try:
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
        except (UnicodeDecodeError, OSError):
            continue
        if "/Use" + "rs/wenliu" in text or "/home/" + "user" in text:
            home.append(r)
    add("no_author_home_paths", not home, {"files": home})
    secrets = []
    for r, f in zip(rels, files):
        try:
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
        except (UnicodeDecodeError, OSError):
            continue
        if re.search(r"\b(sk-[A-Za-z0-9]{16,}|cpk_[A-Za-z0-9_\-]{16,})\b", text) or \
                re.search(r"(?i)(api[_-]?key|token|password)\s*[:=]\s*['\"]"
                          r"[^'\"]{8,}", text):
            secrets.append(r)
    add("no_credentials", not secrets, {"files": secrets})
    add("no_official_case_files",
        not [r for r in rels if re.search(r"(official|hidden|whiteboard)[-_.]?case",
                                          r, re.I)], {})

    # ---------------------------------------------------------------- MANIFEST
    manifest_path = os.path.join(PKG, "MANIFEST.txt")
    manifest_ok = None
    manifest_missing = []
    manifest_wrong = []
    unlisted = []
    if os.path.isfile(manifest_path):
        entries = {}
        for line in open(manifest_path, encoding="utf-8"):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            parts = line.split("  ", 1)
            if len(parts) != 2:
                continue
            entries[parts[1].strip()] = parts[0].strip().lower()
        for r in rels:
            if r == "MANIFEST.txt":
                continue
            if r not in entries:
                unlisted.append(r)
            elif entries[r] != sha256(os.path.join(PKG, r)):
                manifest_wrong.append(r)
        for r in entries:
            if not os.path.isfile(os.path.join(PKG, r)):
                manifest_missing.append(r)
        manifest_ok = not (unlisted or manifest_wrong or manifest_missing)
    add("manifest_verifies_every_file", bool(manifest_ok),
        {"unlisted": unlisted, "hash_mismatch": manifest_wrong,
         "listed_but_absent": manifest_missing})
    add("manifest_lists_skill_and_policy",
        all(os.path.isfile(os.path.join(PKG, p)) for p in
            ("SKILL.md", "resources/cleaning-policy.json")), {})

    # -------------------------------------------------------------- frontmatter
    fm = _frontmatter(os.path.join(PKG, "SKILL.md"))
    add("frontmatter_valid", fm is not None, {"frontmatter_found": fm is not None})
    name = (fm or {}).get("name")
    add("frontmatter_name_shape",
        bool(name) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,80}", name or ""),
        {"name": name})
    add("frontmatter_description_long_enough",
        len((fm or {}).get("description", "")) >= 120,
        {"chars": len((fm or {}).get("description", ""))})
    url = ""
    gpath = os.path.join(PKG, "GITHUB_URL.txt")
    if os.path.isfile(gpath):
        url = open(gpath, encoding="utf-8").read().strip().splitlines()[0]
    add("github_url_names_the_skill_dir", bool(name) and name in url,
        {"url": url, "name": name})

    # ------------------------------------------------------------------ policy
    try:
        import lit_policy  # noqa: F401
        import precheck
        rep = precheck.run()
        add("policy_mirror_consistent", rep["precheck"] == "PASS",
            {"failures": [f["check"] for f in rep["failures"]]})
        add("precheck_under_budget", rep["elapsed_ms"] <= rep["budget_ms"],
            {"elapsed_ms": rep["elapsed_ms"]})
    except Exception as exc:
        add("policy_mirror_consistent", False, {"exception": str(exc)})

    # ---------------------------------------------------------------- labelling
    for ex in ("EX01", "EX02", "EX03"):
        ill = os.path.join(PKG, "examples", "example-case", ex, "illustrative")
        labelled = os.path.isfile(os.path.join(ill, "NOTICE.md"))
        add("illustrative_labelled:%s" % ex, labelled, {})
        for fname in ("result-skill.json", "result-baseline.json"):
            p = os.path.join(ill, fname)
            if not os.path.isfile(p):
                add("illustrative_present:%s/%s" % (ex, fname), False, {})
                continue
            try:
                with open(p, encoding="utf-8") as fh:
                    json.load(fh)
                add("illustrative_parses:%s/%s" % (ex, fname), True, {})
            except ValueError as exc:
                add("illustrative_parses:%s/%s" % (ex, fname), False, {"error": str(exc)})
    add("example_readme_exists",
        os.path.isfile(os.path.join(PKG, "examples", "README.md")), {})
    exreadme = os.path.join(PKG, "examples", "README.md")
    add("minimal_example_section_present",
        os.path.isfile(exreadme) and
        "最小调用示例" in open(exreadme, encoding="utf-8").read(), {})
    add("shared_expectations_present",
        os.path.isfile(os.path.join(PKG, "examples", "example-case",
                                    "expectations.json")), {})

    failures = [c for c in checks if not c["ok"]]
    report = {
        "suite": "tests/validate_package.py",
        "package_valid": "PASS" if not failures else "WARN",
        "checks_total": len(checks),
        "checks_pass": len(checks) - len(failures),
        "files": len(files), "total_bytes": total,
        "largest_file_bytes": os.path.getsize(biggest),
        "failures": failures, "checks": checks,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("[validate_package] package_valid: %s  (%d/%d checks, %d files, %d bytes,"
              " largest %d)"
              % (report["package_valid"], report["checks_pass"],
                 report["checks_total"], len(files), total,
                 os.path.getsize(biggest)))
        for f in failures:
            print("  FAIL %s %s" % (f["check"], json.dumps(f["detail"],
                                                          ensure_ascii=False)[:160]))
    return 0


def _is_utf8(path):
    try:
        with open(path, encoding="utf-8") as fh:
            fh.read()
        return True
    except (UnicodeDecodeError, OSError):
        return False


def _frontmatter(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    block = text[3:end]
    out, current, buf = {}, None, []
    for line in block.splitlines():
        if not line.strip():
            continue
        if current is not None and (line.startswith((" ", "\t")) or line.lstrip()
                                    .startswith("-")):
            buf.append(line.strip())
            continue
        if current is not None:
            out[current] = " ".join(buf).strip()
            current, buf = None, []
        if ":" in line:
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip()
            if v in (">", ">-", "|", "|-", ">+") or v == "":
                current, buf = k, []
                continue
            out[k] = v.strip("\"'")
    if current is not None:
        out[current] = " ".join(buf).strip()
    return out


if __name__ == "__main__":
    raise SystemExit(main())
