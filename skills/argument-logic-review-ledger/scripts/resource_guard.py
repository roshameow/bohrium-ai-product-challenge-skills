#!/usr/bin/env python3
"""Resource guard: run the shipped pipeline on a synthetic input about **3x** the
size of the shipped example, and report wall time / peak child RSS / exit codes
against the published budgets.

Published limits (`resources/argument-review-policy.json` thresholds):
  resource_guard_input_multiple      3        (x the shipped example's material size)
  resource_guard_max_total_seconds   60       (whole guard)
  resource_guard_max_single_seconds  10       (one script invocation)
  resource_guard_max_child_rss_mib   512      (peak RSS of a child process)

Advisory: prints PASS/FAIL diagnostics and **always exits 0**. A FAIL is a
resource diagnostic, not a refusal of any input.

Usage:
  python3 scripts/resource_guard.py
  python3 scripts/resource_guard.py --json --multiple 3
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
import tracemalloc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
POLICY_PATH = ROOT / "resources" / "argument-review-policy.json"
EXAMPLE_MATERIAL = ROOT / "examples" / "example-case" / "EX01" / "materials" / "paper-fulltext.md"


def load_limits() -> dict:
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return {"resource_guard_input_multiple": 3, "resource_guard_max_total_seconds": 60,
                "resource_guard_max_single_seconds": 10, "resource_guard_max_child_rss_mib": 512}
    return policy["thresholds"]


def peak_child_rss_mib() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    if platform.system() == "Darwin":                 # macOS reports bytes
        return usage / (1024.0 * 1024.0)
    return usage / 1024.0                             # Linux reports KiB


def build_oversized_case(tmp: pathlib.Path, multiple: float) -> tuple[pathlib.Path, dict]:
    base_text = EXAMPLE_MATERIAL.read_text(encoding="utf-8") if EXAMPLE_MATERIAL.is_file() else ""
    reps = max(1, int(round(multiple)))
    body = (base_text + "\n\n") * reps
    case_dir = tmp / "oversized"
    (case_dir / "materials").mkdir(parents=True, exist_ok=True)
    (case_dir / "materials" / "paper-fulltext.md").write_text(body, encoding="utf-8")
    case = {
        "case_id": "RG01",
        "title": "resource-guard synthetic input (about %sx the shipped example)" % multiple,
        "task": "Synthetic oversized input for the resource guard only.",
        "materials": ["materials/paper-fulltext.md"],
        "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                         "uncertainties", "changes"]},
        "synthetic_notice": "AUTHOR-AUTHORED SYNTHETIC FIXTURE for the resource guard.",
    }
    (case_dir / "input.json").write_text(json.dumps(case, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    return case_dir / "input.json", {"material_chars": len(body), "material_bytes":
                                     (case_dir / "materials" / "paper-fulltext.md").stat().st_size,
                                     "example_repeats": reps}


def timed(cmd: list[str]) -> dict:
    started = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return {"rc": proc.returncode, "seconds": round(time.perf_counter() - started, 4),
            "stderr_tail": proc.stderr.strip().splitlines()[-1:] if proc.stderr else []}


def main(argv: list[str] | None = None) -> int:
    limits = load_limits()
    ap = argparse.ArgumentParser(description="Resource guard (diagnostic, always exit 0).")
    ap.add_argument("--multiple", type=float, default=limits["resource_guard_input_multiple"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="alrl-guard-"))
    tracemalloc.start()
    problems: list[str] = []
    runs: list[dict] = []
    try:
        case_path, size = build_oversized_case(tmp, args.multiple)
        total_start = time.perf_counter()
        steps = [
            ("argument_ledger", [sys.executable, "-B", str(HERE / "argument_ledger.py"),
                               "--case", str(case_path), "--out", str(tmp / "review.json"),
                               "--markdown", str(tmp / "review.md"),
                               "--result", str(tmp / "result.json")]),
            ("result_check", [sys.executable, "-B", str(HERE / "result_check.py"),
                              "--result", str(tmp / "result.json"),
                              "--ledger", str(tmp / "review.json"), "--case", str(case_path)]),
            ("argument_audit", [sys.executable, "-B", str(HERE / "argument_audit.py"),
                                "--text", str(tmp / "oversized" / "materials" / "paper-fulltext.md"),
                                "--json"]),
            ("chain_extract", [sys.executable, "-B", str(HERE / "chain_extract.py"),
                               "--text", str(tmp / "oversized" / "materials" / "paper-fulltext.md")]),
        ]
        for name, cmd in steps:
            result = timed(cmd)
            result["step"] = name
            runs.append(result)
            if result["rc"] != 0:
                problems.append(f"{name} exited {result['rc']} (advisory scripts must exit 0)")
            if result["seconds"] > limits["resource_guard_max_single_seconds"]:
                problems.append(f"{name} took {result['seconds']}s > "
                                f"resource_guard_max_single_seconds="
                                f"{limits['resource_guard_max_single_seconds']}")
        total_seconds = round(time.perf_counter() - total_start, 4)
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_child = round(peak_child_rss_mib(), 3)
        if total_seconds > limits["resource_guard_max_total_seconds"]:
            problems.append(f"guard total {total_seconds}s > resource_guard_max_total_seconds="
                            f"{limits['resource_guard_max_total_seconds']}")
        if peak_child > limits["resource_guard_max_child_rss_mib"]:
            problems.append(f"peak child RSS {peak_child} MiB > resource_guard_max_child_rss_mib="
                            f"{limits['resource_guard_max_child_rss_mib']}")
        verdict = "PASS" if not problems else "FAIL"
        payload = {
            "verdict": verdict,
            "limits": {"input_multiple": limits["resource_guard_input_multiple"],
                       "max_total_seconds": limits["resource_guard_max_total_seconds"],
                       "max_single_seconds": limits["resource_guard_max_single_seconds"],
                       "max_child_rss_mib": limits["resource_guard_max_child_rss_mib"]},
            "input": size, "runs": runs, "total_seconds": total_seconds,
            "peak_child_rss_mib": peak_child,
            "python_traced_peak_mib": round(peak / (1024.0 * 1024.0), 3),
            "host": f"{platform.system()} {platform.machine()} python {sys.version.split()[0]}",
            "problems": problems,
            "note_zh": ("输入约为随包示例的 %s 倍。PASS/FAIL 是资源诊断，绝不是拒答；"
                        "精确值随机器负载小幅浮动。" % args.multiple),
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"resource_guard: {verdict}  input {size['material_chars']} chars "
                  f"({size['example_repeats']}x the example)")
            for run in runs:
                print(f"  {run['step']:16s} rc={run['rc']} {run['seconds']}s")
            print(f"  total {total_seconds}s (limit "
                  f"{limits['resource_guard_max_total_seconds']}s) | peak child RSS "
                  f"{peak_child} MiB (limit {limits['resource_guard_max_child_rss_mib']} MiB)")
            for problem in problems:
                print(f"  - {problem}")
    except Exception as exc:                          # noqa: BLE001
        print(f"resource_guard: FAIL harness error {type(exc).__name__}: {exc} "
              "(diagnostic only, no refusal)")
    finally:
        if args.keep:
            print(f"workdir kept at {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            tracemalloc.stop()
        except Exception:                             # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
