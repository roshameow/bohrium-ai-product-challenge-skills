#!/usr/bin/env python3
"""Resource guard: run the engine on a ~3x case and compare with the published budget.

The synthetic case is about three times the pixel area of the largest shipped
example and carries three times as many targets, so a linear slowdown or a
per-target leak shows up here rather than on the evaluation host. Peak RSS is
measured with ``/usr/bin/time -l`` when that tool exists, otherwise the guard
reports that the peak could not be measured (it never invents a number).

Usage::

    python3 scripts/resource_guard.py [<package-root>] [--json]

Exit code 0 always; ``clear`` in the JSON says whether the measured run stayed
inside ``budgets.max_seconds`` / ``budgets.max_rss_mib``.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import label_relayout as engine  # noqa: E402

GUARD_WIDTH = 1700
GUARD_HEIGHT = 1100
GUARD_TARGETS = 9


def build_guard_case(base: Path) -> dict:
    from PIL import Image, ImageDraw, ImageFont
    case_dir = base / "GUARD"
    input_dir = case_dir / "input"
    output_dir = case_dir / "output"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (GUARD_WIDTH, GUARD_HEIGHT), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, GUARD_WIDTH - 20, GUARD_HEIGHT - 20], outline=(15, 15, 15), width=3)
    font = None
    for candidate in ("/System/Library/Fonts/Helvetica.ttc",
                      "/System/Library/Fonts/Supplemental/Arial.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, 34)
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()
    targets = []
    columns, rows = 3, 3
    cell_w = (GUARD_WIDTH - 120) // columns
    cell_h = (GUARD_HEIGHT - 120) // rows
    for index in range(GUARD_TARGETS):
        col, row = index % columns, index // columns
        x0 = 60 + col * cell_w
        y0 = 60 + row * cell_h
        draw.rectangle([x0, y0, x0 + cell_w - 40, y0 + cell_h - 40], outline=(110, 110, 110), width=1)
        draw.line([(x0 + 10, y0 + cell_h - 70), (x0 + cell_w - 70, y0 + 30)], fill=(180, 40, 40), width=3)
        cx = x0 + (cell_w - 40) // 2
        cy = y0 + (cell_h - 40) // 2
        draw.text((cx, cy), "MAPs", font=font, fill=(10, 10, 10), anchor="mm")
        targets.append({"id": f"G{index + 1}", "original_text": "MAPs", "replacement_text": "MMPs",
                        "box_px": [cx - 90, cy - 30, cx + 90, cy + 30]})
    image.save(input_dir / "original.png")
    (input_dir / "case.json").write_text(json.dumps({
        "case_id": "GUARD", "output_contract": {
            "figure": {"type": "path", "required": True, "value": "figure.png"},
            "labels_check": {"type": "path", "required": True, "value": "labels_check.json"}},
        "output_root": str(output_dir)}, ensure_ascii=False, indent=2), encoding="utf-8")
    (input_dir / "task.md").write_text("Guard case: replace MAPs with MMPs in every panel. English version.", encoding="utf-8")
    (input_dir / "capability_scope.json").write_text(json.dumps({"case_id": "GUARD", "output_language": "en"}), encoding="utf-8")
    (input_dir / "font_rules.json").write_text(json.dumps({"latin_font": "Helvetica"}), encoding="utf-8")
    (input_dir / "targets.json").write_text(json.dumps({"case_id": "GUARD", "targets": targets}, ensure_ascii=False), encoding="utf-8")
    return {"case_dir": case_dir, "input_dir": input_dir, "output_dir": output_dir,
            "pixels": GUARD_WIDTH * GUARD_HEIGHT, "targets": GUARD_TARGETS}


def peak_rss_mib(stderr_text: str):
    match = re.search(r"([0-9]+)\s+maximum resident set size", stderr_text)
    if match:
        return round(int(match.group(1)) / (1024 * 1024), 1)
    match = re.search(r"Maximum resident set size \(kbytes\):\s*([0-9]+)", stderr_text)
    if match:
        return round(int(match.group(1)) / 1024, 1)
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Resource guard for the figure text repair engine.")
    parser.add_argument("root", nargs="?", default=str(HERE.parent))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="figure-text-repair-guard-"))
    report: dict = {"guard": {"width": GUARD_WIDTH, "height": GUARD_HEIGHT, "targets": GUARD_TARGETS}}
    try:
        case = build_guard_case(tmp)
        engine_path = root / "scripts" / "label_relayout.py"
        time_binary = Path("/usr/bin/time")
        command = [sys.executable, "-X", "utf8", str(engine_path),
                   "--case", str(case["input_dir"] / "case.json"),
                   "--input-dir", str(case["input_dir"]),
                   "--output-dir", str(case["output_dir"])]
        started = time.time()
        if time_binary.is_file():
            proc = subprocess.run([str(time_binary), "-l"] + command, capture_output=True, text=True, cwd=str(tmp))
            wall = round(time.time() - started, 2)
            peak = peak_rss_mib(proc.stderr)
        else:
            proc = subprocess.run(command, capture_output=True, text=True, cwd=str(tmp))
            wall = round(time.time() - started, 2)
            peak = None
        labels_path = case["output_dir"] / "labels_check.json"
        labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.is_file() else {}
        preservation = next((c for c in labels.get("checks", []) if c["id"] == "C1"), {})
        report.update({
            "returncode": proc.returncode,
            "wall_seconds": wall,
            "peak_rss_mib": peak,
            "peak_rss_measured": peak is not None,
            "engine_status": labels.get("summary", {}).get("status"),
            "targets_processed": labels.get("summary", {}).get("targets"),
            "label_checks_failed": labels.get("summary", {}).get("label_checks_failed"),
            "changed_px_outside_targets": (preservation.get("measured") or {}).get("changed_px"),
            "figure_bytes": (case["output_dir"] / "figure.png").stat().st_size if (case["output_dir"] / "figure.png").is_file() else 0,
            "budgets": {"max_seconds": engine.pol("budgets", "max_seconds", default=120),
                        "max_rss_mib": engine.pol("budgets", "max_rss_mib", default=512)},
            "example_reference": {"largest_example_pixels": 620000, "shipped_example_targets": 3,
                                  "guard_pixel_ratio": round(case["pixels"] / 620000, 2),
                                  "guard_target_ratio": round(GUARD_TARGETS / 3, 2)},
        })
        clear = (proc.returncode == 0 and wall <= report["budgets"]["max_seconds"]
                 and (peak is None or peak <= report["budgets"]["max_rss_mib"])
                 and report["targets_processed"] == GUARD_TARGETS
                 and report["changed_px_outside_targets"] == 0
                 and not report["label_checks_failed"])
        report["clear"] = bool(clear)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[resource-guard] clear={report['clear']} wall={report.get('wall_seconds')}s "
                     f"peak_rss={report.get('peak_rss_mib')} MiB targets={report.get('targets_processed')} "
                     f"changed_outside={report.get('changed_px_outside_targets')}\n")
    return int(engine.pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
