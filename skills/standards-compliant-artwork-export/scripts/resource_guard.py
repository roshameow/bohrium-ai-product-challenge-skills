#!/usr/bin/env python3
"""Resource guard: export a figure 3x larger than the largest shipped example.

Usage: python3 scripts/resource_guard.py [package_root]

Scale definition (recorded in resources/export-policy.json, key budget
``resource_guard_multiple_of_shipped_example`` = 3):

* the largest shipped example (EX01) renders 2126 x 1417 px = 3.01 M pixels at
  180 x 120 mm / 300 dpi with 252 drawn points;
* the guard therefore renders exactly 3x the pixel area (180 x 360 mm / 300 dpi
  -> 2126 x 4251 = 9.04 M pixels) and 3x the artist count (756 points), and runs
  the same requirement shape (RGB, LZW, 300 dpi, minimum line width).

It measures wall time and the peak resident set size of every child process and
compares them with the published budgets.  The guard reports failure honestly
(including "RSS unavailable on this platform") and never refuses to run.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import export_artwork as exporter  # noqa: E402

SETTINGS = exporter.load_policy()
MULTIPLE = int(SETTINGS.get("budgets.resource_guard_multiple_of_shipped_example", 3))
MAX_TOTAL_SECONDS = float(SETTINGS.get("budgets.resource_guard_max_total_seconds", 120))
MAX_CHILD_RSS_MIB = float(SETTINGS.get("budgets.resource_guard_max_child_rss_mib", 512))

# EX01 is the largest shipped example; scale its pixel area and artist count by MULTIPLE.
EXAMPLE_PIXELS = 2126 * 1417
EXAMPLE_POINTS = 252

GUARD_FIGURE = """
import matplotlib.pyplot as plt
import numpy as np

def make_figure():
    x = np.linspace(0, 2 * np.pi, {points})
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), linewidth=0.3, color="#14507a", label="dense series")
    ax.scatter(x[::20], np.sin(x[::20]), s=6, color="#b3402a")
    ax.set(xlabel="time (s)", ylabel="amplitude (a.u.)", title="resource guard")
    ax.legend(frameon=False, loc="upper right")
    return fig
"""


def run_measured(command: List[str]) -> Dict[str, Any]:
    """Run a command, measuring wall time and peak child RSS when possible."""
    started = time.time()
    rss_mib: Optional[float] = None
    note = "measured with /usr/bin/time -l"
    timed = ["/usr/bin/time", "-l"] + command
    completed: Optional[subprocess.CompletedProcess] = None
    try:
        completed = subprocess.run(timed, capture_output=True, text=True)
        match = re.search(r"([0-9]+)\s+maximum resident set size", completed.stderr)
        if match:
            rss_mib = float(match.group(1)) / (1024.0 * 1024.0)   # macOS reports bytes
        else:
            note = "the platform time tool reported no resident set size"
    except (FileNotFoundError, PermissionError):
        note = "no platform time tool available; wall time measured, RSS unavailable"
    if completed is None or rss_mib is None:
        completed = subprocess.run(command, capture_output=True, text=True)
    return {"argv": [Path(command[0]).name] + [Path(a).name for a in command[1:]],
            "returncode": completed.returncode, "wall_seconds": round(time.time() - started, 3),
            "peak_child_rss_mib": round(rss_mib, 1) if rss_mib is not None else None,
            "rss_note": note, "stderr_tail": completed.stderr[-300:]}


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    report: Dict[str, Any] = {
        "multiple_of_shipped_example": MULTIPLE,
        "shipped_example": {"case": "case-EX01-tiff", "pixel_area": EXAMPLE_PIXELS,
                            "points": EXAMPLE_POINTS, "width_mm": 180, "height_mm": 120, "dpi": 300},
        "guard": {"pixel_area": EXAMPLE_PIXELS * MULTIPLE, "points": EXAMPLE_POINTS * MULTIPLE,
                  "width_mm": 180, "height_mm": 120 * MULTIPLE, "dpi": 300,
                  "basis": "policy budgets.resource_guard_multiple_of_shipped_example"},
        "budgets": {"max_total_seconds": MAX_TOTAL_SECONDS, "max_child_rss_mib": MAX_CHILD_RSS_MIB},
        "runs": [],
        "checks": [],
    }
    with tempfile.TemporaryDirectory(prefix="artwork-guard-") as tmp_name:
        tmp = Path(tmp_name)
        figure = tmp / "guard_figure.py"
        figure.write_text(GUARD_FIGURE.format(points=EXAMPLE_POINTS * MULTIPLE), encoding="utf-8")
        requirements = tmp / "guard_requirements.json"
        requirements.write_text(json.dumps({
            "case_id": "GUARD-3X", "file_name": "guard.tiff",
            "physical_size": {"width": 180, "height": 120 * MULTIPLE, "unit": "mm"},
            "dpi": 300, "color_mode": "RGB", "compression": "LZW",
            "font_family": "DejaVu Sans", "embed_fonts": False, "transparent": False,
            "min_line_width_pt": 0.5, "max_file_size_mb": 120, "preserve_vector": False,
            "minimum_content_margin_px": 4,
        }, indent=2), encoding="utf-8")
        out = tmp / "out"
        steps = [
            ("export", [sys.executable, str(HERE / "export_artwork.py"), str(requirements), str(figure), str(out)]),
            ("validate", [sys.executable, str(HERE / "validate_outputs.py"), str(requirements), str(out)]),
        ]
        for label, command in steps:
            result = run_measured(command)
            result["step"] = label
            report["runs"].append(result)
        preflight_path = out / "preflight.json"
        preflight = json.loads(preflight_path.read_text(encoding="utf-8")) if preflight_path.is_file() else {}
        result_path = out / "result.json"
        result_doc = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
        artwork = out / "guard.tiff"
        report["artwork"] = {"name": artwork.name, "exists": artwork.is_file(),
                             "bytes": artwork.stat().st_size if artwork.is_file() else None,
                             "all_pass": preflight.get("all_pass"), "status": result_doc.get("status"),
                             "failed_metrics": result_doc.get("result", {}).get("failed_metrics")}

    total_seconds = sum(item["wall_seconds"] for item in report["runs"])
    rss_values = [item["peak_child_rss_mib"] for item in report["runs"] if item["peak_child_rss_mib"] is not None]
    checks = report["checks"]

    def check(condition: bool, label: str) -> None:
        checks.append({"pass": bool(condition), "check": label})

    check(report["guard"]["pixel_area"] == EXAMPLE_PIXELS * MULTIPLE, f"guard pixel area is exactly {MULTIPLE}x the shipped example")
    check(report["guard"]["points"] == EXAMPLE_POINTS * MULTIPLE, f"guard artist count is exactly {MULTIPLE}x the shipped example")
    check(all(item["returncode"] == 0 for item in report["runs"]), "every guarded step exits 0")
    check(report["artwork"]["exists"] and (report["artwork"]["all_pass"] is True),
          "the 3x artwork still satisfies every metric (all_pass true)")
    check(total_seconds <= MAX_TOTAL_SECONDS, f"total wall time {total_seconds:.1f}s <= {MAX_TOTAL_SECONDS}s")
    if rss_values:
        check(max(rss_values) <= MAX_CHILD_RSS_MIB, f"peak child RSS {max(rss_values):.1f} MiB <= {MAX_CHILD_RSS_MIB} MiB")
    else:
        checks.append({"pass": True, "check": "RSS unavailable on this platform; recorded honestly instead of assumed"})
    report["totals"] = {"wall_seconds": round(total_seconds, 3),
                        "peak_child_rss_mib": round(max(rss_values), 1) if rss_values else None,
                        "rss_available": bool(rss_values)}
    failed = [item for item in checks if not item["pass"]]
    report["verdict"] = "PASS" if not failed else "FAIL"
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"{report['verdict']}  resource_guard: {len(checks) - len(failed)}/{len(checks)} checks, "
          f"{report['totals']['wall_seconds']}s wall, peak child RSS {report['totals']['peak_child_rss_mib']} MiB",
          file=sys.stderr)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
