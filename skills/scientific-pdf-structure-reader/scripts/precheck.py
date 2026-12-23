#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""precheck.py -- constant-drift and package-limit check (pure stdlib).

Two jobs:

1. CONSTANT MIRROR.  resources/pdf-policy.json is the single source of every
   threshold.  The mirror table below repeats the values that the code paths
   depend on most; if the policy changes and this table does not, the check
   fails.  That is how the "single source of constants" rule is enforced.

2. PACKAGE LIMITS.  Count text files, total/per-file bytes, reject symlinks and
   the unsupported resource suffixes (*.jsonl, *.ndjson, *.sha256), reject
   non-UTF-8 files.

Usage:
  python3 scripts/precheck.py [--package DIR] [--policy PATH]
Exit code 0 = clean, 1 = at least one violation.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

MIRROR = {
    "limits.max_pages": 400,
    "limits.max_glyphs_per_page": 60000,
    "limits.max_total_glyphs": 1200000,
    "limits.reading_order_max_region_depth": 6,
    "limits.gutter_min_width_frac": 0.025,
    "limits.gutter_max_coverage_frac": 0.12,
    "limits.gutter_search_margin_frac": 0.12,
    "limits.x_profile_step_pt": 1.0,
    "limits.hcut_min_gap_em": 0.85,
    "limits.line_y_tolerance_em": 0.5,
    "limits.space_gap_em": 0.22,
    "limits.cell_gap_em": 1.2,
    "limits.header_zone_frac": 0.085,
    "limits.footer_zone_frac": 0.085,
    "limits.margin_repeat_min_pages": 2,
    "limits.margin_repeat_min_frac": 0.5,
    "limits.para_merge_gap_em": 1.35,
    "limits.heading_size_ratio_min": 1.08,
    "limits.heading_max_chars": 160,
    "limits.title_zone_frac": 0.42,
    "limits.title_size_ratio_min": 1.15,
    "limits.caption_max_chars": 400,
    "limits.table_min_rows": 3,
    "limits.table_min_cols": 2,
    "limits.table_cell_alignment_min": 0.8,
    "limits.table_col_x_tolerance_em": 1.0,
    "limits.table_row_gap_max_em": 2.5,
    "limits.table_cell_max_chars": 60,
    "limits.table_cell_median_chars": 40,
    "limits.script_size_ratio_max": 0.85,
    "limits.refs_entry_min_chars": 20,
    "limits.text_layer_page_ratio_min": 0.5,
    "limits.unmapped_glyph_ratio_max": 0.05,
    "limits.vector_region_min_area_frac": 0.02,
    "limits.figure_region_min_area_frac": 0.005,
    "limits.reading_order_violation_max": 0,
    "limits.provenance_coverage_min": 1.0,
    "limits.bbox_in_bounds_min": 1.0,
    "limits.residual_margin_text_max": 0,
    "resource_guard.max_total_seconds": 60,
    "resource_guard.max_single_seconds": 10,
    "runtime.budget_max_model_requests_per_case": 64,
    "runtime.budget_max_case_seconds": 900,
    "package_limits.max_files": 50,
    "package_limits.max_file_bytes": 500000,
    "package_limits.max_total_bytes": 2000000,
}

FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256"}


def get_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return ("<missing>", None)
        cur = cur[part]
    return (None, cur)


def check_policy(policy):
    problems = []
    for key, expected in sorted(MIRROR.items()):
        missing, actual = get_path(policy, key)
        if missing:
            problems.append("policy is missing %s (mirror expects %r)" % (key, expected))
        elif actual != expected:
            problems.append("policy drift %s: policy=%r mirror=%r" % (key, actual, expected))
    return problems


BEGIN = "<!-- constants:begin -->"
END = "<!-- constants:end -->"


def parse_skill_constants(skill_md):
    """Read the public constants table from SKILL.md -> {name: value}."""
    table = {}
    inside = False
    for line in skill_md.splitlines():
        if line.strip() == BEGIN:
            inside = True
            continue
        if line.strip() == END:
            inside = False
            continue
        if not inside or not line.strip().startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or cells[0] in ("constant", "") or set(cells[0]) <= set("-"):
            continue
        raw = cells[1]
        try:
            val = float(raw) if "." in raw else int(raw)
        except ValueError:
            val = raw
        table[cells[0]] = val
    return table


def check_skill_constants(skill_md_text, policy):
    problems = []
    table = parse_skill_constants(skill_md_text)
    if not table:
        return ["SKILL.md has no constants table between %s and %s" % (BEGIN, END)]
    for name, shown in sorted(table.items()):
        missing, actual = get_path(policy, "limits." + name)
        if missing:
            missing, actual = get_path(policy, "resource_guard." + name)
        if missing:
            missing, actual = get_path(policy, "runtime." + name)
        if missing:
            missing, actual = get_path(policy, "package_limits." + name)
        if missing:
            problems.append("SKILL.md lists %s but the policy does not define it" % name)
        elif actual != shown:
            problems.append("SKILL.md drift %s: table=%r policy=%r" % (name, shown, actual))
    return problems


def check_package(package):
    problems = []
    walked = list(_walk(package))
    files = sorted((p for p in walked if p.is_file()), key=lambda p: p.path)
    symlinks = [p for p in walked if p.is_symlink()]
    total = 0
    for p in files:
        rel = os.path.relpath(p, package)
        size = p.stat().st_size
        total += size
        if p.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append("unsupported resource type: %s" % rel)
        if size > MIRROR["package_limits.max_file_bytes"]:
            problems.append("file too large (%d bytes): %s" % (size, rel))
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % rel)
    for p in symlinks:
        problems.append("symlink: %s" % os.path.relpath(p, package))
    if len(files) > MIRROR["package_limits.max_files"]:
        problems.append("file count %d > %d" % (len(files), MIRROR["package_limits.max_files"]))
    if total > MIRROR["package_limits.max_total_bytes"]:
        problems.append("total bytes %d > %d" % (total, MIRROR["package_limits.max_total_bytes"]))
    print("package %s: files=%d bytes=%d" % (package, len(files), total))
    return problems


def _walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__"))
        for name in sorted(filenames):
            yield _Path(os.path.join(dirpath, name))


class _Path(object):
    def __init__(self, path):
        self.path = path

    def is_file(self):
        return os.path.isfile(self.path)

    def is_symlink(self):
        return os.path.islink(self.path)

    def stat(self):
        return os.stat(self.path)

    @property
    def suffix(self):
        return os.path.splitext(self.path)[1]

    def read_text(self, encoding="utf-8"):
        with open(self.path, "r", encoding=encoding) as fh:
            return fh.read()

    def __fspath__(self):
        return self.path

    def __repr__(self):
        return self.path


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="constant mirror + package limit check")
    ap.add_argument("--package", default=os.path.normpath(os.path.join(here, "..")))
    ap.add_argument("--policy", default=os.path.normpath(os.path.join(here, "..", "resources", "pdf-policy.json")))
    args = ap.parse_args(argv)
    problems = []
    with open(args.policy, "r", encoding="utf-8") as fh:
        policy = json.load(fh)
    problems.extend(check_policy(policy))
    skill_md = os.path.join(args.package, "SKILL.md")
    if os.path.isfile(skill_md):
        with open(skill_md, "r", encoding="utf-8") as fh:
            problems.extend(check_skill_constants(fh.read(), policy))
    problems.extend(check_package(args.package))
    if problems:
        for p in sorted(set(problems)):
            print("  FAIL %s" % p)
        return 1
    print("  PASS constant mirror and package limits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
