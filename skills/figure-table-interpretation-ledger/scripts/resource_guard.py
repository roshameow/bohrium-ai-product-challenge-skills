#!/usr/bin/env python3
"""Resource guard: the pipeline on ~3x the shipped example input.

PASS/FAIL here is a **resource diagnosis, never a refusal**: an engineer still
runs the ledger. The guard measures wall time and child RSS of the real pipeline
on an input about three times the largest shipped example, and compares them to
the published limits in `resources/figure-policy.json -> resource_guard`.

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
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    policy = json.loads((root / "resources" / "figure-policy.json").read_text(encoding="utf-8"))
    guard = policy["resource_guard"]
    limits = {"input_multiple": guard["input_multiple"],
              "max_total_seconds": guard["max_total_seconds"],
              "max_single_seconds": guard["max_single_seconds"],
              "max_child_rss_mib": guard["max_child_rss_mib"]}

    example = root / "examples" / "example-case" / "EX01"
    example_chars = sum(p.stat().st_size for p in (example / "materials").rglob("*") if p.is_file())
    target = example_chars * limits["input_multiple"]

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="fig-resource-guard-"))
    try:
        mats = tmp / "materials"
        mats.mkdir(parents=True)
        material_files = sorted(p for p in (example / "materials").rglob("*") if p.is_file())
        seed = max(material_files, key=lambda p: p.stat().st_size)
        block = (seed.read_text(encoding="utf-8")[:4000]
                 + "Axis Speed (m/s), linear ticks 0,5,10,15,20,25,30. Table T rows follow.\n")
        text = ""
        i = 0
        while len(block) + len(text) < target:
            text += f"row{i},{i % 97},{i % 13}.0\n"
            i += 1
        (mats / "notes.txt").write_text(block + text, encoding="utf-8")

        # a spec with roughly 3x the example's element count
        axes = []
        points = []
        for k in range(6):
            axes.append({"element_id": f"ax{k}", "panel_id": "a", "axis": "y" if k % 2 else "x",
                         "label": "Speed (m/s)", "unit": "m/s", "scale_type": "linear",
                         "ticks": [0, 5, 10, 15, 20, 25, 30],
                         "locator": {"source_id": "notes.txt", "kind": "axis_label_text",
                                     "anchor": "Speed (m/s)"}})
            points.append({"element_id": f"p{k}", "panel_id": "a", "axis_y": "y", "y": 5 + k,
                           "decimals": 1})
        spec = {"case_id": "GUARD", "axes": axes, "points": points,
                "claims": [{"claim_id": f"c{k}", "text": "x", "kind": "readable",
                            "evidence": "Speed (m/s)", "source_id": "notes.txt",
                            "location": "notes.txt"} for k in range(6)]}
        (tmp / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        (tmp / "input.json").write_text(json.dumps({"case_id": "GUARD"}), encoding="utf-8")

        work = tmp / "work"
        steps = [
            ("material_probe", [root / "scripts" / "material_probe.py",
                                "--input-dir", str(mats), "--case", str(tmp / "input.json"),
                                "--out", str(work / "probe.json")]),
            ("evidence_check", [root / "scripts" / "evidence_check.py",
                                "--spec", str(tmp / "spec.json"),
                                "--probe", str(work / "probe.json"),
                                "--out", str(work / "evidence.json")]),
            ("consistency_audit", [root / "scripts" / "consistency_audit.py",
                                   "--spec", str(tmp / "spec.json"),
                                   "--probe", str(work / "probe.json"),
                                   "--evidence", str(work / "evidence.json"),
                                   "--out", str(work / "findings.json")]),
            ("figure_ledger", [root / "scripts" / "figure_ledger.py",
                               "--case", str(tmp / "input.json"), "--input-dir", str(mats),
                               "--spec", str(tmp / "spec.json"), "--work", str(work),
                               "--result", str(work / "result.json")]),
        ]
        runs = []
        total = 0.0
        for label, argv in steps:
            t0 = time.monotonic()
            proc = subprocess.run([PY, "-B"] + [str(a) for a in argv],
                                  capture_output=True, text=True)
            secs = time.monotonic() - t0
            total += secs
            runs.append({"step": label, "rc": proc.returncode, "seconds": round(secs, 4),
                         "stderr_tail": proc.stderr.strip().splitlines()[-3:]})
        peak_raw = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        # macOS reports ru_maxrss in bytes, Linux in KiB
        peak_mib = (peak_raw / (1024.0 * 1024.0)) if sys.platform == "darwin" else (peak_raw / 1024.0)

        problems = []
        if any(r["rc"] != 0 for r in runs):
            problems.append("a pipeline step returned non-zero")
        if total > limits["max_total_seconds"]:
            problems.append(f"total {total:.2f}s > {limits['max_total_seconds']}s")
        if max(r["seconds"] for r in runs) > limits["max_single_seconds"]:
            problems.append(f"single step {max(r['seconds'] for r in runs):.2f}s > "
                            f"{limits['max_single_seconds']}s")
        if peak_mib > limits["max_child_rss_mib"]:
            problems.append(f"peak RSS {peak_mib:.1f} MiB > {limits['max_child_rss_mib']} MiB")
        payload = {
            "verdict": "PASS" if not problems else "REVIEW",
            "limits": limits,
            "input": {"example_materials_bytes": example_chars,
                      "generated_material_bytes": (mats / "notes.txt").stat().st_size,
                      "multiple": round((mats / "notes.txt").stat().st_size / max(example_chars, 1), 2),
                      "spec_elements": len(axes) + len(points) + 6},
            "runs": runs, "total_seconds": round(total, 4),
            "peak_child_rss_mib": round(peak_mib, 3),
            "host": f"{sys.platform} {sys.version.split()[0]}",
            "problems": problems,
            "note_zh": "PASS/REVIEW 是资源诊断，绝不是拒答；精确值随机器负载小幅浮动。",
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"resource_guard: {payload['verdict']} total={payload['total_seconds']}s "
              f"peak={payload['peak_child_rss_mib']}MiB")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
