#!/usr/bin/env python3
"""Resource guard: run the CLI pipeline on ~3x the shipped example and bound it.

Bounds come from resources/deck-policy.json budget (resource_guard_*). Measures wall
time per CLI call and peak child RSS with the stdlib `resource` module. Prints the
numbers and writes a JSON record. Advisory: exit 0.

Usage:
  python3 scripts/resource_guard.py --json
"""
from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _common as C  # noqa: E402

RSS_DIV = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0  # macOS reports bytes, Linux KB


def example_paper_bytes() -> int:
    p = HERE.parent / "examples" / "example-case" / "EX01" / "materials" / "paper-fulltext.md"
    return p.stat().st_size if p.is_file() else 1800


def make_input(base: Path, multiplier: int = 3) -> Path:
    paper = HERE.parent / "examples" / "example-case" / "EX01" / "materials" / "paper-fulltext.md"
    src = paper.read_text(encoding="utf-8") if paper.is_file() else ("# Synthetic\n\n## Abstract\nWe tested it.\n")
    inp = base / "input"
    inp.mkdir(parents=True, exist_ok=True)
    chunks = []
    for i in range(multiplier):
        chunks.append(f"## Section {i+1}\n" + src.replace("# ", "### "))
    (inp / "paper-fulltext.md").write_text("\n".join(chunks), encoding="utf-8")
    (inp / "case.json").write_text(json.dumps({
        "case_id": "RESOURCE-GUARD-SYNTH",
        "constraints": {"slide_count": 12, "language": "en"},
        "output_contract": {"required": ["case_id", "status"], "properties": {"case_id": {}, "status": {}}},
    }), encoding="utf-8")
    (inp / "task.md").write_text("12 slides, 15 minutes.\n", encoding="utf-8")
    return inp


def timed(cmd: list[str], timeout: int) -> dict:
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        rc, err = p.returncode, (p.stderr or "")[-200:]
    except Exception as exc:
        rc, err = None, f"{type(exc).__name__}: {exc}"
    dt = time.perf_counter() - t0
    after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return {"command": cmd[-4:], "exit_code": rc, "seconds": round(dt, 3),
            "peak_child_rss_mib": round(after / RSS_DIV, 1), "stderr_tail": err,
            "rss_growth_mib": round(max(0.0, (after - before) / RSS_DIV), 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="optional path for the JSON record")
    args = ap.parse_args()
    policy = C.load_policy()
    budget = policy["budget"]
    multiplier = int(budget["resource_guard_example_multiplier"])
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        inp = make_input(base, multiplier)
        work = base / "work"
        out = base / "out"
        work.mkdir(exist_ok=True)
        out.mkdir(exist_ok=True)
        calls = [
            [sys.executable, str(HERE / "ingest.py"), "--input", str(inp), "--work", str(work),
             "--output", str(out)],
            [sys.executable, str(HERE / "plan.py"), "--work", str(work), "--output", str(out)],
            [sys.executable, str(HERE / "check.py"), "--work", str(work), "--output", str(out),
             "--stage", "plan"],
        ]
        rows = [timed(c, budget["resource_guard_single_call_seconds"] * 3) for c in calls]
    example_bytes = example_paper_bytes()
    total_seconds = round(sum(r["seconds"] for r in rows), 3)
    max_seconds = max((r["seconds"] for r in rows), default=0.0)
    peak_rss = max((r["peak_child_rss_mib"] for r in rows), default=0.0)
    record = {
        "schema": "resource-guard/v1",
        "example_paper_bytes": example_bytes,
        "multiplier": multiplier,
        "calls": rows,
        "total_seconds": total_seconds,
        "max_single_seconds": max_seconds,
        "peak_child_rss_mib": peak_rss,
        "limits": {"wall_seconds": budget["resource_guard_wall_seconds"],
                   "single_call_seconds": budget["resource_guard_single_call_seconds"],
                   "memory_mib": budget["resource_guard_memory_mib"]},
        "within_limits": {"wall": total_seconds <= budget["resource_guard_wall_seconds"],
                          "single": max_seconds <= budget["resource_guard_single_call_seconds"],
                          "memory": peak_rss <= budget["resource_guard_memory_mib"],
                          "all_exit_zero": all(r["exit_code"] == 0 for r in rows)},
        "note_zh": "约 3× 随包示例输入；全部为顾问层调用，任何一步都不会因为内容问题而拒绝运行。",
    }
    if args.out:
        C.write_json(Path(args.out), record)
    if args.json:
        print(json.dumps(record, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['command'][:2]} ... {r['seconds']} s  rss {r['peak_child_rss_mib']} MiB  rc={r['exit_code']}")
        print(f"total {total_seconds} s (limit {budget['resource_guard_wall_seconds']}), "
              f"max single {max_seconds} s (limit {budget['resource_guard_single_call_seconds']}), "
              f"peak {peak_rss} MiB (limit {budget['resource_guard_memory_mib']})")
        print(f"within limits: {record['within_limits']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
