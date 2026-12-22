#!/usr/bin/env python3
"""resource_guard — run the real pipeline on ~3x the shipped example workload.

PASS/REVIEW here is a **resource diagnosis, never a refusal**: the engineer still
runs the guard by the SKILL.md rules. The guard measures wall time and child RSS
of the real pipeline on an input about three times the largest shipped example
(bigger canvas -> ~3x pixels, ~3x objects, ~3x regions) and compares them to the
published limits in `resources/edit-policy.json -> resource_guard`.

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

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import fixtures  # noqa: E402
import pngkit  # noqa: E402

PY = sys.executable


def example_workload():
    """(pixels, objects, regions) of the largest shipped example."""
    spec = json.loads((PKG_ROOT / "examples" / "example-case" / "EX01" / "input"
                       / "figure-spec.json").read_text(encoding="utf-8"))
    edit = json.loads((PKG_ROOT / "examples" / "example-case" / "EX01" / "input"
                       / "edit-spec.json").read_text(encoding="utf-8"))
    return int(spec["width"]) * int(spec["height"]), len(spec["objects"]), \
        len(edit.get("targets", [])) + len(edit.get("protect", []))


def big_spec(multiple):
    px, nobj, nreg = example_workload()
    scale = multiple ** 0.5
    w = int(round(320 * scale))
    h = int(round(240 * scale))
    cols = 6
    rows = max(1, (nobj * multiple) // cols)
    objects = []
    for r in range(rows):
        for c in range(cols):
            x0 = 0.09 + c * (0.86 / cols)
            y0 = 0.12 + r * (0.74 / max(1, rows))
            objects.append({"id": "obj%02d" % (r * cols + c), "kind": "bar",
                            "rect": [round(x0, 4), round(y0, 4),
                                     round(x0 + 0.10, 4), round(min(0.99, y0 + 0.10), 4)],
                            "colour": [40 + (r * 7) % 200, 60 + (c * 11) % 190, 90 + (r * 3) % 150],
                            "role": "series"})
    objects.append({"id": "frame", "kind": "axis", "rect": [0.04, 0.05, 0.97, 0.97],
                    "colour": [30, 30, 30], "role": "protect"})
    return {"figure_id": "GUARD-3X", "synthetic": True, "width": w, "height": h,
            "background": [255, 255, 255], "objects": objects,
            "note_zh": "资源守卫用的合成大图（约 3x 随包示例的工作量），不是正式案例。"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    ap.add_argument("--skill-root", default=str(PKG_ROOT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root)
    policy = json.loads((root / "resources" / "edit-policy.json").read_text(encoding="utf-8"))
    guard = policy["resource_guard"]
    limits = {"input_multiple": guard["input_multiple"],
              "max_total_seconds": guard["max_total_seconds"],
              "max_single_seconds": guard["max_single_seconds"],
              "max_child_rss_mib": guard["max_child_rss_mib"]}

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="edit-resource-guard-"))
    example_bytes = sum(p.stat().st_size for p in
                        (root / "examples" / "example-case" / "EX01" / "input").rglob("*")
                        if p.is_file())
    try:
        spec = big_spec(limits["input_multiple"])
        px, nobj, nreg = example_workload()
        w, h = int(spec["width"]), int(spec["height"])
        (tmp / "input").mkdir(parents=True)
        (tmp / "work").mkdir(parents=True)
        (tmp / "output").mkdir(parents=True)
        (tmp / "input" / "figure-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        orig = fixtures.build_figure(spec)[2]
        objects = spec["objects"]
        targets = [{"kind": "rect", "coord": objects[3]["rect"], "label": objects[3]["id"]}]
        protects = [{"kind": "rect", "coord": objects[-1]["rect"], "label": "frame"}]
        want_protects = max(1, round((nreg * limits["input_multiple"]) - len(targets)) - 1)
        for k in range(want_protects):
            o = objects[6 + k]
            protects.append({"kind": "rect", "coord": o["rect"], "label": o["id"]})
        edit_spec = {"case_id": "GUARD-3X", "round": 1, "base_version": "v1",
                     "edits": [{"edit_id": "E1", "kind": "colour", "object_id": objects[3]["id"],
                                "object": objects[3]["id"], "to_rgb": [31, 119, 180],
                                "from_rgb": objects[3]["colour"]}],
                     "targets": targets, "protect": protects, "inherit": []}
        case = {"case_id": "GUARD-3X", "title": "resource guard synthetic",
                "output_contract": {"figure": {"type": "path", "required": True},
                                    "comparison": {"type": "path", "required": True},
                                    "changes": {"type": "path", "required": True}}}
        versions = {"base_version": "v1", "versions": [
            {"version_id": "v1", "file": "current.png", "confirmed": True}]}
        (tmp / "input" / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (tmp / "input" / "edit-spec.json").write_text(json.dumps(edit_spec), encoding="utf-8")
        (tmp / "input" / "versions.json").write_text(json.dumps(versions), encoding="utf-8")
        (tmp / "input" / "task.md").write_text("guard synthetic task\n", encoding="utf-8")
        pngkit.write_png(tmp / "input" / "current.png", w, h, orig)
        v = json.loads((tmp / "input" / "versions.json").read_text(encoding="utf-8"))
        v["versions"][0]["sha256"] = fixtures.sha_bytes((tmp / "input" / "current.png").read_bytes())
        (tmp / "input" / "versions.json").write_text(json.dumps(v), encoding="utf-8")
        edited, _infos = fixtures.apply_declared_edits(spec, orig, w, h, edit_spec)
        pngkit.write_png(tmp / "output" / "figure.png", w, h, edited)

        steps = [
            ("inventory", [root / "scripts" / "edit_guard.py", "inventory",
                           "--input-dir", tmp / "input", "--case", tmp / "input" / "case.json",
                           "--out", tmp / "work" / "inventory.json"]),
            ("plan", [root / "scripts" / "edit_guard.py", "plan",
                      "--input-dir", tmp / "input", "--case", tmp / "input" / "case.json",
                      "--inventory", tmp / "work" / "inventory.json",
                      "--spec", tmp / "input" / "edit-spec.json", "--work", tmp / "work",
                      "--out", tmp / "work" / "plan.json", "--overlay", tmp / "work" / "overlay.png"]),
            ("verify", [root / "scripts" / "edit_verify.py", "--base", tmp / "input" / "current.png",
                        "--edited", tmp / "output" / "figure.png",
                        "--original", tmp / "input" / "current.png",
                        "--plan", tmp / "work" / "plan.json",
                        "--comparison", tmp / "output" / "before_after.png",
                        "--changes", tmp / "output" / "changes.md",
                        "--out", tmp / "work" / "diff.json", "--json"]),
            ("finalize", [root / "scripts" / "edit_guard.py", "finalize",
                          "--case", tmp / "input" / "case.json", "--work", tmp / "work",
                          "--output-dir", tmp / "output"]),
        ]
        runs, total = [], 0.0
        for label, argv2 in steps:
            t0 = time.monotonic()
            proc = subprocess.run([PY, "-B"] + [str(a) for a in argv2],
                                  capture_output=True, text=True)
            secs = time.monotonic() - t0
            total += secs
            runs.append({"step": label, "rc": proc.returncode, "seconds": round(secs, 4),
                         "stderr_tail": proc.stderr.strip().splitlines()[-2:]})
        peak_raw = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        peak_mib = (peak_raw / (1024.0 * 1024.0)) if sys.platform == "darwin" else (peak_raw / 1024.0)

        problems = []
        if any(r["rc"] != 0 for r in runs):
            problems.append("a pipeline step returned non-zero")
        if total > limits["max_total_seconds"]:
            problems.append("total %.2fs > %ss" % (total, limits["max_total_seconds"]))
        if max(r["seconds"] for r in runs) > limits["max_single_seconds"]:
            problems.append("single step %.2fs > %ss" % (max(r["seconds"] for r in runs),
                                                         limits["max_single_seconds"]))
        if peak_mib > limits["max_child_rss_mib"]:
            problems.append("peak RSS %.1f MiB > %s MiB" % (peak_mib, limits["max_child_rss_mib"]))
        payload = {
            "verdict": "PASS" if not problems else "REVIEW",
            "limits": limits,
            "example": {"pixels": px, "objects": nobj, "regions": nreg,
                        "input_bytes": example_bytes},
            "generated": {"pixels": w * h, "objects": len(spec["objects"]),
                          "regions": len(targets) + len(protects),
                          "pixel_multiple": round((w * h) / float(px), 3),
                          "object_multiple": round(len(spec["objects"]) / float(nobj), 2),
                          "region_multiple": round((len(targets) + len(protects)) / float(nreg), 2)},
            "runs": runs, "total_seconds": round(total, 4),
            "peak_child_rss_mib": round(peak_mib, 3),
            "host": "%s %s" % (sys.platform, sys.version.split()[0]),
            "problems": problems,
            "note_zh": "PASS/REVIEW 是资源诊断，绝不是拒答；精确值随机器负载小幅浮动。",
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("resource_guard: %s total=%ss peak=%sMiB" % (payload["verdict"],
                                                           payload["total_seconds"],
                                                           payload["peak_child_rss_mib"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
