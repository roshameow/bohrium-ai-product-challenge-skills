#!/usr/bin/env python3
"""resource_guard.py - ~3x shipped-example workload guard (advisory, exit 0).

Generates a synthetic materials-only input scaled to ~3x the shipped example
unit count (policy limits.resource_scale x limits.example_units_baseline), runs
the real pipeline with toolchain discovery forced unavailable, and measures wall
time and peak RSS against the published limits.

  python3 scripts/resource_guard.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import pathlib
import resource
import shutil
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tests"))

import texcore as C  # noqa: E402
import latex_pipeline as P  # noqa: E402
import result_check as RC  # noqa: E402
import fixtures  # noqa: E402


@contextlib.contextmanager
def no_toolchain():
    orig = shutil.which
    shutil.which = lambda name, path=None: None
    try:
        yield
    finally:
        shutil.which = orig


def peak_rss_mib():
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(raw / (1024.0 * 1024.0), 2)
    return round(raw / 1024.0, 2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = C.load_policy()
    limits = policy.get("limits") or {}
    scale = float(limits.get("resource_scale", 3.0))
    baseline = int(limits.get("example_units_baseline", 9))
    wall_limit = float(limits.get("resource_wall_limit_s", 60.0))
    rss_limit = float(limits.get("resource_rss_limit_mib", 512.0))
    target_units = int(round(scale * baseline))
    n_sections = 6
    paras = 5  # 6 headings + 30 paragraph blocks + 1 abstract = 37 units on the assembled example
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="latex-resource-guard-"))
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:240]})

    try:
        inp = fixtures.write_materials_case(tmp / "in", n_sections=n_sections,
                                            paragraphs_per_section=paras)
        out = tmp / "out"
        work = tmp / "work"
        t0 = time.perf_counter()
        with no_toolchain():
            res = P.run_pipeline(inp, work, out)
        wall_s = round(time.perf_counter() - t0, 4)
        rss = peak_rss_mib()
        result = C.read_json(out / "result.json", {})
        units = result.get("provenance", {}).get("units_total", 0)
        check("pipeline completes", res.get("ok") is True)
        check("status declared", result.get("status") in policy["statuses"], result.get("status"))
        check("units >= %.2fx baseline (%d -> target >= %d)" % (scale, baseline, target_units),
              units >= target_units, units)
        check("wall time %.4fs <= %.1fs" % (wall_s, wall_limit), wall_s <= wall_limit, wall_s)
        check("peak RSS %.1f MiB <= %.1f MiB" % (rss, rss_limit), rss <= rss_limit, rss)
        rb = RC.check_result(out, inp, work, policy)
        check("read-back pass", rb.get("verdict") == "pass", rb.get("failed"))
        check("all output artefacts written",
              all((out / f).is_file() for f in ("result.json", "summary.md",
                                                "structural-report.json", "provenance.json",
                                                "compile-report.json", "changes.json")))
        total_out = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
        check("output tree non-empty", total_out > 0, total_out)
        payload = {
            "suite": "resource_guard",
            "verdict": "PASS" if all(c["ok"] for c in checks) else "FAIL",
            "advisory": True,
            "baseline_units": baseline,
            "scale": scale,
            "target_units": target_units,
            "measured": {
                "units_total": units,
                "sections": result.get("measured", {}).get("sections"),
                "wall_s": wall_s,
                "peak_rss_mib": rss,
                "output_bytes": total_out,
                "checks": len(result.get("structural", {}).get("checks") or []),
            },
            "limits": {"wall_limit_s": wall_limit, "rss_limit_mib": rss_limit},
            "checks": checks,
            "failed": [c for c in checks if not c["ok"]],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("resource_guard=%s units=%s/%s wall=%ss rss=%sMiB"
              % (payload["verdict"], payload["measured"]["units_total"],
                 payload["target_units"], payload["measured"]["wall_s"],
                 payload["measured"]["peak_rss_mib"]))
        for c in payload["failed"]:
            print("  FAIL", c["check"], c["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
