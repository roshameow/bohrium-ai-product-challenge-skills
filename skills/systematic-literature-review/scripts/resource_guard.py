#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""resource_guard.py - run the engine on a ~3x-sized copy of the shipped example.

Advisory only: always exits 0 and prints one JSON report.  The baseline is the
shipped synthetic example (10 records); the scaled fixture deterministically
replicates it by the multiplier in `references/policy.json` (3.0 -> 30 records)
and is executed in a separate Python process with measured wall time and peak
RSS.  Budgets and the multiplier come from the one constant source.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EXAMPLE = os.path.join(ROOT, "examples", "synthetic-review")
POLICY = os.path.join(ROOT, "references", "policy.json")
RUN_AT = "2026-01-01"

CHILD = r'''
import json, os, resource, sys, time
sys.dont_write_bytecode = True
root, input_dir, out_dir, run_at = sys.argv[1:5]
sys.path.insert(0, os.path.join(root, "scripts"))
import slr
times = []
payload = None
for _ in range(3):
    t0 = time.perf_counter()
    payload = slr.run_pipeline(input_dir, out_dir, run_at=run_at)
    times.append(time.perf_counter() - t0)
times.sort()
wall = times[len(times) // 2]
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
peak = rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0
s = payload["substantive"]
print(json.dumps({
    "seconds": round(wall, 6),
    "seconds_runs": [round(t, 6) for t in times],
    "peak_mib": round(peak, 3),
    "records": s["prisma"]["identified"],
    "included": s["prisma"]["included"],
    "reconciles": s["prisma"]["reconciles"],
    "status": payload["result"].get("status"),
}, ensure_ascii=False))
'''


def _run_child(input_dir, out_dir):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", CHILD, ROOT, input_dir, out_dir, RUN_AT],
        capture_output=True, text=True, env=env, timeout=120,
        cwd=tempfile.gettempdir())
    if proc.returncode != 0:
        raise RuntimeError("child failed rc=%s: %s" % (proc.returncode, proc.stderr[-400:]))
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _build_scaled(dest, multiplier):
    case = json.load(open(os.path.join(EXAMPLE, "case.json"), encoding="utf-8"))
    original = case.get("records") or []
    copies = max(1, int(round(multiplier)))
    records = []
    for k in range(copies):
        for raw in original:
            rec = copy.deepcopy(raw)
            if k:
                rec["title"] = "%s (replicate %d)" % (rec.get("title", ""), k + 1)
                if rec.get("doi"):
                    rec["doi"] = "%s-r%d" % (rec["doi"], k + 1)
                if rec.get("id"):
                    rec["id"] = "%s-R%d" % (rec["id"], k + 1)
            records.append(rec)
    scaled = copy.deepcopy(case)
    scaled["case_id"] = "synthetic-slr-001-scale%dx" % copies
    scaled["records"] = records
    scaled["_synthetic"] = True
    scaled["_note"] = ("Deterministic %dx resource-guard fixture derived from the "
                       "shipped synthetic example; not an organizer case." % copies)
    materials_src = os.path.join(EXAMPLE, "materials")
    if os.path.isdir(materials_src):
        shutil.copytree(materials_src, os.path.join(dest, "materials"))
    with open(os.path.join(dest, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(scaled, handle, ensure_ascii=False, indent=2)
    return len(original), len(records)


def run_guard():
    source = json.load(open(POLICY, "r", encoding="utf-8"))
    guard = source.get("resource_guard") or {}
    multiplier = float(guard.get("example_multiplier", 3.0))
    checks = []
    tmp = tempfile.mkdtemp(prefix="slr-guard-")
    try:
        base_out = os.path.join(tmp, "base-out")
        base = _run_child(EXAMPLE, base_out)
        scaled_in = os.path.join(tmp, "scaled-in")
        os.makedirs(scaled_in)
        base_records, scaled_records = _build_scaled(scaled_in, multiplier)
        scaled_out = os.path.join(tmp, "scaled-out")
        scaled = _run_child(scaled_in, scaled_out)
        wall_ratio = (scaled["seconds"] / base["seconds"]
                      if base["seconds"] > 0 else None)
        peak_ratio = (scaled["peak_mib"] / base["peak_mib"]
                      if base["peak_mib"] > 0 else None)
        checks = [
            {"name": "fixture_record_multiplier",
             "ok": abs((scaled_records / max(1, base_records)) - multiplier) < 0.05,
             "observed": scaled_records / max(1, base_records),
             "limit": multiplier},
            {"name": "scaled_records", "ok": scaled["records"] == scaled_records,
             "observed": scaled["records"], "limit": scaled_records},
            {"name": "scaled_included_linear",
             "ok": scaled["included"] == base["included"] * int(round(multiplier)),
             "observed": scaled["included"],
             "limit": base["included"] * int(round(multiplier))},
            {"name": "scaled_prisma_reconciles",
             "ok": bool(scaled["reconciles"]), "observed": scaled["reconciles"]},
            {"name": "scaled_status_complete",
             "ok": scaled["status"] == "complete", "observed": scaled["status"]},
            {"name": "wall_within_budget",
             "ok": scaled["seconds"] <= float(guard.get("budget_seconds", 20.0)),
             "observed": scaled["seconds"],
             "limit": float(guard.get("budget_seconds", 20.0))},
            {"name": "peak_within_budget",
             "ok": scaled["peak_mib"] <= float(guard.get("budget_peak_mib", 200.0)),
             "observed": scaled["peak_mib"],
             "limit": float(guard.get("budget_peak_mib", 200.0))},
            {"name": "measured_ratio_in_expected_band",
             "ok": wall_ratio is not None and
                   float(guard.get("min_measured_multiplier", 0.0)) <= wall_ratio
                   <= float(guard.get("max_measured_multiplier", 1e9)),
             "observed": wall_ratio,
             "limit": [guard.get("min_measured_multiplier"),
                       guard.get("max_measured_multiplier")]},
        ]
        passed = all(c["ok"] for c in checks)
        return {
            "status": "PASS" if passed else "REVIEW",
            "advisory": True,
            "example": {"input": "examples/synthetic-review", **base},
            "scaled": {"input_records": scaled_records, **scaled},
            "multiplier_requested": multiplier,
            "wall_ratio": round(wall_ratio, 3) if wall_ratio is not None else None,
            "peak_ratio": round(peak_ratio, 3) if peak_ratio is not None else None,
            "checks": checks,
            "policy_source": "references/policy.json",
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        report = run_guard()
    except Exception as exc:
        report = {"status": "REVIEW", "advisory": True,
                  "error": "%s: %s" % (exc.__class__.__name__, exc)}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
