#!/usr/bin/env python3
"""resource_guard.py - run the real pipeline on ~3x the shipped example workload.

Measures wall time, step time and peak RSS of the real code path on a synthetic
input built from tests/fixtures.py at ~3x the paragraph count of the shipped
EX01 example.  PASS/REVIEW is a resource diagnostic, never a refusal; the CLI
always exits 0.

  python3 /skills/weekly-skill/scripts/resource_guard.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import resource
import shutil
import tempfile
import time

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import kgcore as C  # noqa: E402
import kg_extract as X  # noqa: E402
import kg_build as B  # noqa: E402
import kg_query as Q  # noqa: E402
import kg_pipeline as P  # noqa: E402
import fixtures  # noqa: E402


def peak_rss_mib():
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB
    if sys.platform == "darwin":
        return round(usage / (1024.0 * 1024.0), 2)
    return round(usage / 1024.0, 2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(PKG_ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    root = pathlib.Path(args.skill_root)
    policy = json.loads((root / "resources" / "kg-policy.json").read_text(encoding="utf-8"))
    guard = policy.get("resource_guard") or {}
    scale_target = float(guard.get("scale", policy.get("limits", {}).get("resource_scale", 3.0)))
    wall_limit = float(guard.get("wall_limit_s", 60.0))
    step_limit = float(guard.get("step_limit_s", 10.0))
    rss_limit = float(guard.get("rss_limit_mib", 512.0))

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="kg-guard-"))
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:240]})

    try:
        # ---- baseline: the shipped EX01 example ----
        ex01 = root / "examples" / "example-case" / "EX01" / "input"
        base_disc = C.discover_input(str(ex01), policy)
        base_paragraphs = len(base_disc["paragraphs"])
        base_result = P.run_pipeline(str(ex01), str(tmp / "ex-work"), str(tmp / "ex-out"))
        base_nodes = base_result["measured"]["nodes"]
        base_edges = base_result["measured"]["edges"]
        base_queries = base_result["measured"]["queries_total"]

        # ---- scaled synthetic workload ----
        target_paragraphs = max(1, int(round(base_paragraphs * scale_target)))
        big_in = fixtures.write_scaled_case(tmp / "big-input", total_paragraphs=target_paragraphs, per_source_split=2)
        big_disc = C.discover_input(str(big_in), policy)
        big_paragraphs = len(big_disc["paragraphs"])
        scale_factor = round(big_paragraphs / float(max(1, base_paragraphs)), 3)
        check("scaled workload is >= %.2fx the shipped example" % scale_target,
              scale_factor >= scale_target - 0.01,
              "%d vs %d paragraphs = %.3fx" % (big_paragraphs, base_paragraphs, scale_factor))

        # step timings on the same scaled input
        step_times = {}
        t = time.perf_counter()
        dec, abst = [], []
        auto = X.auto_extract(big_disc["paragraphs"], policy, dec, abst)
        step_times["extract"] = round(time.perf_counter() - t, 4)
        t = time.perf_counter()
        graph = B.build_graph("GUARD", big_disc["sources"], big_disc["paragraphs"],
                              {"entities": [], "relations": [], "alignments": []}, auto, policy, dec, abst)
        step_times["build"] = round(time.perf_counter() - t, 4)
        t = time.perf_counter()
        queries = Q.execute_queries(graph, Q.default_queries(graph, policy), policy)
        step_times["query"] = round(time.perf_counter() - t, 4)
        check("build produced nodes and edges on the scaled workload",
              len(graph["nodes"]) > 0 and len(graph["edges"]) > 0,
              "nodes=%d edges=%d" % (len(graph["nodes"]), len(graph["edges"])))

        # full pipeline timing on the scaled workload
        t = time.perf_counter()
        big_result = P.run_pipeline(str(big_in), str(tmp / "big-work"), str(tmp / "big-out"))
        total_seconds = round(time.perf_counter() - t, 3)
        check("full pipeline succeeds on the scaled workload",
              big_result.get("ok") is True and big_result.get("status") in policy["statuses"],
              big_result.get("status"))
        check("full pipeline readback passes on the scaled workload",
              big_result.get("readback_verdict") == "pass", big_result.get("readback_verdict"))
        max_step = max(step_times.values()) if step_times else 0.0
        check("total wall time < %.1f s" % wall_limit, total_seconds < wall_limit, total_seconds)
        check("max step time < %.1f s" % step_limit, max_step < step_limit, max_step)
        rss = peak_rss_mib()
        check("peak RSS < %.1f MiB" % rss_limit, rss < rss_limit, rss)
        elapsed = round(time.perf_counter() - t0, 3)
        check("guard wall time < %.1f s" % wall_limit, elapsed < wall_limit, elapsed)

        payload = {
            "schema": "literature-knowledge-graph/resource-guard-v1",
            "advisory": True,
            "verdict": "PASS" if all(c["ok"] for c in checks) else "REVIEW",
            "scale_target": scale_target,
            "scale_factor_measured": scale_factor,
            "example": {"paragraphs": base_paragraphs, "nodes": base_nodes, "edges": base_edges,
                        "queries": base_queries},
            "scaled": {"paragraphs": big_paragraphs,
                       "sources": len(big_disc["sources"]),
                       "auto_entities": len(auto.get("entities") or []),
                       "auto_relations": len(auto.get("relations") or []),
                       "nodes": len(graph["nodes"]), "edges": len(graph["edges"]),
                       "pipeline_nodes": big_result["measured"]["nodes"],
                       "pipeline_edges": big_result["measured"]["edges"],
                       "pipeline_queries": big_result["measured"]["queries_total"]},
            "seconds": {"total_pipeline": total_seconds, "guard_total": elapsed, **step_times},
            "limits": {"wall_limit_s": wall_limit, "step_limit_s": step_limit,
                       "rss_limit_mib": rss_limit},
            "peak_rss_mib": rss,
            "checks_total": len(checks),
            "checks_passed": sum(1 for c in checks if c["ok"]),
            "failed": [c for c in checks if not c["ok"]],
            "checks": checks,
            "note": "synthetic 3x workload from tests/fixtures.py; diagnostic only, always exits 0",
        }
    except Exception as exc:  # noqa: BLE001 - advisory layer
        payload = {"schema": "literature-knowledge-graph/resource-guard-v1", "advisory": True,
                   "verdict": "REVIEW", "error": "%s: %s" % (type(exc).__name__, exc),
                   "failed": [{"check": "guard completed", "ok": False, "detail": str(exc)}],
                   "peak_rss_mib": peak_rss_mib(),
                   "seconds": round(time.perf_counter() - t0, 3)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("resource_guard", payload.get("verdict"),
              "scale=%.2fx" % payload.get("scale_factor_measured", 0),
              "%s s" % payload.get("seconds"), "rss=%.1f MiB" % payload.get("peak_rss_mib", 0))
        for f in payload.get("failed") or []:
            print("  FAIL", f["check"], "-", f["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
