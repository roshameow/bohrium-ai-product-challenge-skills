#!/usr/bin/env python3
"""resource_guard.py -- run the shipped pipeline on input about 3x the shipped example.

  python3 scripts/resource_guard.py
  python3 scripts/resource_guard.py --json --multiple 3

Published limits (resources/deck-policy.json thresholds):
  resource_guard_input_multiple      3
  resource_guard_max_total_seconds   60
  resource_guard_max_single_seconds  10
  resource_guard_max_child_rss_mib   512

Advisory: prints PASS/FAIL diagnostics and always exits 0 (rule A06). A FAIL is a
resource diagnostic, not a refusal of any input.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import deck_common as dc                              # noqa: E402
import make_synthetic_case                            # noqa: E402
EXAMPLE_MATERIAL = ROOT / "examples" / "example-case" / "EX01" / "material.md"


def peak_child_rss_mib() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    if platform.system() == "Darwin":
        return usage / (1024.0 * 1024.0)
    return usage / 1024.0


def build_oversized_case(tmp: pathlib.Path, multiple: float) -> dict:
    record = make_synthetic_case.write_case(tmp, "EX01")
    case_dir = pathlib.Path(record["dir"])
    base = EXAMPLE_MATERIAL.read_text(encoding="utf-8") if EXAMPLE_MATERIAL.is_file() \
        else make_synthetic_case.SHORT_MATERIAL
    reps = max(1, int(round(multiple)))
    body = "\n\n".join("%s\n\n<!-- section %d -->" % (base, index + 1) for index in range(reps))
    material = case_dir / "material.md"
    material.write_text(body, encoding="utf-8")
    return {"case_dir": case_dir, "material_bytes": material.stat().st_size,
            "material_chars": len(body), "example_repeats": reps,
            "example_bytes": len(base)}


def timed(cmd: list[str], timeout: int) -> dict:
    started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        rc, tail = proc.returncode, (proc.stderr or "").strip().splitlines()[-1:]
    except subprocess.TimeoutExpired:
        rc, tail = "timeout", []
    return {"rc": rc, "seconds": round(time.perf_counter() - started, 4), "stderr_tail": tail}


def main(argv: list[str] | None = None) -> int:
    policy = dc.load_policy()
    limits = policy.get("thresholds", {})
    ap = argparse.ArgumentParser(description="Resource guard (diagnostic, always exit 0).")
    ap.add_argument("--multiple", type=float,
                    default=limits.get("resource_guard_input_multiple", 3))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ea-deck-guard-"))
    problems: list[str] = []
    runs: list[dict] = []
    single_limit = float(limits.get("resource_guard_max_single_seconds", 10))
    total_limit = float(limits.get("resource_guard_max_total_seconds", 60))
    rss_limit = float(limits.get("resource_guard_max_child_rss_mib", 512))
    try:
        case = build_oversized_case(tmp, args.multiple)
        work = tmp / "work"
        output = tmp / "output"
        work.mkdir(parents=True, exist_ok=True)
        output.mkdir(parents=True, exist_ok=True)
        steps = [
            ("ingest", ["ingest.py", "--input", str(case["case_dir"]),
                        "--case", str(case["case_dir"] / "case.json"),
                        "--work", str(work), "--output", str(output)]),
            ("plan", ["plan.py", "--work", str(work), "--output", str(output)]),
            ("evidence_check", ["evidence_check.py", "--work", str(work), "--output", str(output)]),
            ("figures", ["figures.py", "--work", str(work), "--output", str(output)]),
            ("numeric_audit", ["numeric_audit.py", "--work", str(work)]),
            ("build", ["build.py", "--work", str(work), "--output", str(output)]),
            ("render", ["render.py", "--work", str(work), "--output", str(output)]),
            ("validate_deck", ["validate_deck.py", "--work", str(work), "--output", str(output)]),
            ("result", ["result.py", "finalize", "--work", str(work), "--output", str(output),
                        "--case", str(case["case_dir"] / "case.json")]),
        ]
        total_start = time.perf_counter()
        for name, cmd in steps:
            result = timed([sys.executable, "-B", str(HERE / cmd[0]), *cmd[1:]],
                           int(single_limit) + 5)
            result["step"] = name
            runs.append(result)
            if result["rc"] != 0:
                problems.append("%s exited %r (advisory scripts must exit 0)" % (name, result["rc"]))
            if isinstance(result["seconds"], float) and result["seconds"] > single_limit:
                problems.append("%s took %ss > resource_guard_max_single_seconds=%s"
                                % (name, result["seconds"], single_limit))
        total_seconds = round(time.perf_counter() - total_start, 4)
        peak_child = round(peak_child_rss_mib(), 3)
        if total_seconds > total_limit:
            problems.append("guard total %ss > resource_guard_max_total_seconds=%s"
                            % (total_seconds, total_limit))
        if peak_child > rss_limit:
            problems.append("peak child RSS %s MiB > resource_guard_max_child_rss_mib=%s"
                            % (peak_child, rss_limit))
        pptx = output / "presentation.pptx"
        material_line = {"case_material_bytes": case["material_bytes"],
                         "example_material_bytes": case["example_bytes"],
                         "example_repeats": case["example_repeats"],
                         "pptx_bytes": pptx.stat().st_size if pptx.exists() else 0}
        payload = {"schema": "editable-academic-deck-resource-guard/v1",
                   "verdict": "PASS" if not problems else "FAIL",
                   "limits": {"input_multiple": args.multiple,
                              "max_total_seconds": total_limit,
                              "max_single_seconds": single_limit,
                              "max_child_rss_mib": rss_limit},
                   "input": material_line, "runs": runs, "total_seconds": total_seconds,
                   "peak_child_rss_mib": peak_child,
                   "host": "%s %s python %s" % (platform.system(), platform.machine(),
                                                sys.version.split()[0]),
                   "problems": problems,
                   "note_zh": ("输入约为随包示例的 %s 倍。PASS/FAIL 是资源诊断，绝不是拒答；"
                               "精确值随机器负载小幅浮动。" % args.multiple)}
    except Exception as exc:                                  # noqa: BLE001
        payload = {"verdict": "FAIL", "problems": ["harness error: %s: %s"
                                                  % (type(exc).__name__, exc)],
                   "note_zh": "诊断信息，脚本恒 exit 0"}
    dc.write_json(pathlib.Path(work / "resource-guard.json") if
                  (work := tmp / "work").exists() else tmp / "resource-guard.json", payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("resource_guard: %s  input %s bytes (%sx the example)"
              % (payload.get("verdict"), (payload.get("input") or {}).get("case_material_bytes"),
                 (payload.get("input") or {}).get("example_repeats")))
        for run in payload.get("runs", []):
            print("  %-16s rc=%s %ss" % (run["step"], run["rc"], run["seconds"]))
        print("  total %ss (limit %ss) | peak child RSS %s MiB (limit %s MiB)"
              % (payload.get("total_seconds"), total_limit, payload.get("peak_child_rss_mib"),
                 rss_limit))
        for problem in payload.get("problems", []):
            print("  - %s" % problem)
    if args.keep:
        print("workdir kept at %s" % tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
