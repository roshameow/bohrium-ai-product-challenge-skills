#!/usr/bin/env python3
"""Resource guard: run the shipped pipeline on a synthetic input about **3x** the size of
the shipped example and report wall time / peak child RSS / exit codes against the
published budgets.

Published limits (`resources/comparison-policy.json` thresholds):

  resource_guard_input_multiple      3     (x the shipped example's material)
  resource_guard_max_total_seconds   60    (whole guard)
  resource_guard_max_single_seconds  10    (one script invocation)
  resource_guard_max_child_rss_mib   512   (peak RSS of a child process)

The oversized input is generated in a temporary directory from the shipped example
materials, so it is not part of the package.  Advisory: prints PASS/FAIL diagnostics and
**always exits 0**.  A FAIL is a resource diagnostic, not a refusal of any input.

Usage:
  python3 scripts/resource_guard.py
  python3 scripts/resource_guard.py --json --multiple 3
"""
from __future__ import annotations

import argparse
import json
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
POLICY_PATH = ROOT / "resources" / "comparison-policy.json"
EXAMPLE_CASE = ROOT / "examples" / "example-case" / "EX01"


def load_limits() -> dict:
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        return {"resource_guard_input_multiple": 3, "resource_guard_max_total_seconds": 60,
                "resource_guard_max_single_seconds": 10, "resource_guard_max_child_rss_mib": 512}
    return policy["thresholds"]


def peak_child_rss_mib() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    if platform.system() == "Darwin":                        # macOS reports bytes
        return usage / (1024.0 * 1024.0)
    return usage / 1024.0                                    # Linux reports KiB


def build_oversized_case(tmp: pathlib.Path, multiple: int) -> tuple[pathlib.Path, dict]:
    base_workorder = json.loads((EXAMPLE_CASE / "input.json").read_text(encoding="utf-8"))
    case_dir = tmp / "oversized"
    (case_dir / "materials").mkdir(parents=True, exist_ok=True)
    documents = []
    total_chars = 0
    for copy_index in range(multiple):
        for spec in base_workorder["documents"]:
            source = EXAMPLE_CASE / spec["path"]
            body = source.read_text(encoding="utf-8") if source.is_file() else ""
            document_id = f"{spec['source_document_id']}x{copy_index + 1}"
            (case_dir / "materials" / f"{document_id}.md").write_text(body, encoding="utf-8")
            total_chars += len(body)
            documents.append({"source_document_id": document_id,
                              "path": f"materials/{document_id}.md",
                              "role": spec.get("role", "primary_paper")})
    workorder = dict(base_workorder)
    workorder["case_id"] = "RG01"
    workorder["title"] = f"resource-guard synthetic input ({multiple}x the shipped example)"
    workorder["synthetic_notice"] = "AUTHOR-AUTHORED SYNTHETIC FIXTURE for the resource guard."
    workorder["documents"] = documents
    workorder["synthesis_targets"] = [{
        "target_id": "T1",
        "question": "may the reported efficiencies be pooled?",
        "quantity": "removal efficiency",
        "member_field_id": "metric_value",
        "member_document_ids": [d["source_document_id"] for d in documents],
    }]
    (case_dir / "input.json").write_text(json.dumps(workorder, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    return case_dir / "input.json", {"documents": len(documents), "material_chars": total_chars}


def timed(cmd: list[str]) -> dict:
    started = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return {"rc": proc.returncode, "seconds": round(time.perf_counter() - started, 4),
            "stderr_tail": proc.stderr.strip().splitlines()[-1:] if proc.stderr else []}


def main(argv: list[str] | None = None) -> int:
    limits = load_limits()
    ap = argparse.ArgumentParser(description="Resource guard (diagnostic, always exit 0).")
    ap.add_argument("--multiple", type=int, default=int(limits["resource_guard_input_multiple"]))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cdcm-guard-"))
    tracemalloc.start()
    problems: list[str] = []
    runs: list[dict] = []
    try:
        case_path, size = build_oversized_case(tmp, args.multiple)
        total_start = time.perf_counter()
        steps = [
            ("comparison_ledger", [sys.executable, "-B", str(HERE / "comparison_ledger.py"),
                                   "--workorder", str(case_path),
                                   "--base-dir", str(case_path.parent),
                                   "--out", str(tmp / "comparison.json"),
                                   "--markdown", str(tmp / "comparison.md"),
                                   "--result", str(tmp / "result.json")]),
            ("result_check", [sys.executable, "-B", str(HERE / "result_check.py"),
                              "--result", str(tmp / "result.json"),
                              "--ledger", str(tmp / "comparison.json"),
                              "--workorder", str(case_path),
                              "--base-dir", str(case_path.parent),
                              "--report", str(tmp / "readback.json")]),
            ("comparability_audit", [sys.executable, "-B", str(HERE / "comparability_audit.py"),
                                     "--cells", str(tmp / "cells.json"),
                                     "--targets", str(tmp / "targets.json")]),
        ]
        cells = []
        ledger_path = tmp / "comparison.json"
        result_path = tmp / "result.json"
        for name, cmd in steps:
            if name != "comparison_ledger" and ledger_path.is_file():
                payload = json.loads(ledger_path.read_text(encoding="utf-8"))
                cells = payload.get("cells", [])
                (tmp / "cells.json").write_text(json.dumps(cells, ensure_ascii=False),
                                                encoding="utf-8")
                (tmp / "targets.json").write_text(json.dumps(
                    json.loads(case_path.read_text(encoding="utf-8")).get("synthesis_targets", []),
                    ensure_ascii=False), encoding="utf-8")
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
            problems.append(f"peak child RSS {peak_child} MiB > "
                            f"resource_guard_max_child_rss_mib="
                            f"{limits['resource_guard_max_child_rss_mib']}")
        verdict = "PASS" if not problems else "FAIL"
        payload = {
            "verdict": verdict,
            "limits": {"input_multiple": limits["resource_guard_input_multiple"],
                       "max_total_seconds": limits["resource_guard_max_total_seconds"],
                       "max_single_seconds": limits["resource_guard_max_single_seconds"],
                       "max_child_rss_mib": limits["resource_guard_max_child_rss_mib"]},
            "input": {**size, "matrix_cells": len(cells),
                      "cells_bytes": (tmp / "cells.json").stat().st_size
                      if (tmp / "cells.json").is_file() else 0,
                      "result_bytes": result_path.stat().st_size if result_path.is_file() else 0},
            "runs": runs,
            "total_seconds": total_seconds,
            "peak_child_rss_mib": peak_child,
            "python_traced_peak_mib": round(peak / (1024.0 * 1024.0), 3),
            "host": f"{platform.system()} {platform.machine()} python {sys.version.split()[0]}",
            "problems": problems,
            "note_zh": (f"输入约为随包示例的 {args.multiple} 倍材料量。PASS/FAIL 是资源诊断，"
                        f"绝不是拒答；精确值随机器负载小幅浮动。"),
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"resource_guard: {verdict}  {size['documents']} documents / "
                  f"{size['material_chars']} chars / {len(cells)} cells")
            for run in runs:
                print(f"  {run['step']:20s} rc={run['rc']} {run['seconds']}s")
            print(f"  total {total_seconds}s (limit "
                  f"{limits['resource_guard_max_total_seconds']}s) | peak child RSS "
                  f"{peak_child} MiB (limit {limits['resource_guard_max_child_rss_mib']} MiB)")
            for problem in problems:
                print(f"  - {problem}")
    except Exception as exc:                                  # noqa: BLE001
        print(f"resource_guard: FAIL harness error {type(exc).__name__}: {exc} "
              "(diagnostic only, no refusal)")
    finally:
        if args.keep:
            print(f"workdir kept at {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            tracemalloc.stop()
        except Exception:                                     # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
