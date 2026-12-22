#!/usr/bin/env python3
"""Run the shipped example cases and compare with the hand-written expectations.

Each example is materialised from ``cases.json`` into a temporary case directory
(``case.json``, ``task.md``, ``capability_scope.json``, ``font_rules.json``,
optional ``terms.json`` and ``targets.json``), the original figure is drawn
deterministically with Pillow, and the engine is invoked through its documented
command line from a *different* working directory.  The written
``labels_check.json`` is then compared against the expectations written by hand
in ``cases.json`` before the run.

Usage::

    python3 examples/run_examples.py [--pkg <package-root>] [--cases <cases.json>] [--case EX01] [--work-dir DIR] [--json]

Exit code 0 always; the JSON summary on stdout carries ``mismatches``.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

LATIN_FONT_CANDIDATES = [
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]
CJK_FONT_CANDIDATES = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
]
_FONT_CACHE: dict = {}


def pick_font(script: str, size: int):
    from PIL import ImageFont
    key = (script, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = CJK_FONT_CANDIDATES if script == "cjk" else LATIN_FONT_CANDIDATES
    added = False
    if not added:
        try:
            import matplotlib
            candidates = candidates + [str(Path(matplotlib.__file__).resolve().parent / "mpl-data" / "fonts" / "ttf" / "DejaVuSans.ttf")]
        except Exception:
            pass
    font = None
    path = None
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, size)
                path = candidate
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = (font, path)
    return font, path


def draw_figure(spec: dict, out_path: Path) -> dict:
    from PIL import Image, ImageDraw
    image = Image.new("RGB", tuple(spec["size"]), tuple(spec.get("background", [255, 255, 255])))
    draw = ImageDraw.Draw(image)
    fonts_used: dict = {}
    for op in spec.get("ops", []):
        kind = op["op"]
        fill = tuple(op["fill"]) if "fill" in op else None
        if kind == "rect":
            draw.rectangle([tuple(op["box"][:2]), tuple(op["box"][2:])],
                           fill=fill, outline=tuple(op["outline"]) if "outline" in op else None,
                           width=int(op.get("width", 1)))
        elif kind == "ellipse":
            draw.ellipse([tuple(op["box"][:2]), tuple(op["box"][2:])],
                         fill=fill, outline=tuple(op["outline"]) if "outline" in op else None,
                         width=int(op.get("width", 1)))
        elif kind == "line":
            draw.line([tuple(p) for p in op["points"]], fill=fill or (0, 0, 0), width=int(op.get("width", 1)))
        elif kind == "text":
            size = int(op.get("size", 24))
            script = op.get("script", "latin")
            font, path = pick_font(script, size)
            draw.text(tuple(op["xy"]), op["text"], font=font, fill=fill or (0, 0, 0),
                      anchor=op.get("anchor", "mm"))
            fonts_used.setdefault(script, path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    draw_path = out_path
    image.save(draw_path)
    return {"fonts": {key: value for key, value in fonts_used.items()}, "size": list(image.size),
            "path": str(draw_path)}


def materialise(case: dict, work_dir: Path, pkg: Path) -> dict:
    case_dir = work_dir / case["case_id"]
    input_dir = case_dir / "input"
    output_dir = case_dir / "output"
    if case_dir.exists():
        shutil.rmtree(case_dir)
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    contract = case["contract"]
    case_json = {"case_id": case["case_id"], "topic_id": "G04", "title": case["title"],
                 "task_file": "/input/task.md",
                 "input_files": [{"path": "/input/capability_scope.json"}, {"path": "/input/font_rules.json"},
                                 {"path": "/input/original.png"}, {"path": "/input/task.md"}],
                 "output_contract": contract, "output_root": str(output_dir),
                 "source_type": "example", "case_schema": "figure-text-repair-examples/v1"}
    (input_dir / "case.json").write_text(json.dumps(case_json, ensure_ascii=False, indent=2), encoding="utf-8")
    (input_dir / "task.md").write_text(case["inputs"]["task_md"], encoding="utf-8")
    (input_dir / "capability_scope.json").write_text(
        json.dumps(case["inputs"]["capability_scope"], ensure_ascii=False, indent=2), encoding="utf-8")
    (input_dir / "font_rules.json").write_text(
        json.dumps(case["inputs"]["font_rules"], ensure_ascii=False, indent=2), encoding="utf-8")
    if case["inputs"].get("terms") is not None:
        (input_dir / "terms.json").write_text(
            json.dumps(case["inputs"]["terms"], ensure_ascii=False, indent=2), encoding="utf-8")
    figure_info = draw_figure(case["figure"], input_dir / "original.png")
    if case.get("targets_file"):
        (input_dir / "targets.json").write_text(
            json.dumps(case["targets_file"], ensure_ascii=False, indent=2), encoding="utf-8")
    policy_path = None
    if case.get("policy_override"):
        base = json.loads((pkg / "resources" / "typography-policy.json").read_text(encoding="utf-8"))
        base = deep_merge(base, case["policy_override"])
        policy_path = case_dir / "policy.json"
        policy_path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"case_dir": case_dir, "input_dir": input_dir, "output_dir": output_dir,
            "figure": figure_info, "policy": policy_path}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def run_engine(pkg: Path, input_dir: Path, output_dir: Path, cwd: Path, via_root: bool,
               policy: Path | None = None) -> dict:
    entry = (pkg / "relayout.py") if via_root else (pkg / "scripts" / "label_relayout.py")
    command = [sys.executable, "-X", "utf8", str(entry),
               "--case", str(input_dir / "case.json"), "--input-dir", str(input_dir),
               "--output-dir", str(output_dir)]
    if policy is not None:
        command += ["--policy", str(policy)]
    proc = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True)
    return {"command": " ".join(command), "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr[-2000:]}


def compare(case: dict, labels_check: dict, engine: dict) -> list:
    expect = case.get("expect", {})
    mismatches: list = []
    if expect.get("status") is not None and labels_check["summary"]["status"] != expect["status"]:
        mismatches.append({"field": "status", "expected": expect["status"], "actual": labels_check["summary"]["status"]})
    by_id = {target["id"]: target for target in labels_check["targets"]}
    for tid, status in (expect.get("target_status") or {}).items():
        actual = (by_id.get(tid) or {}).get("status")
        if actual != status:
            mismatches.append({"field": f"target_status.{tid}", "expected": status, "actual": actual})
    if expect.get("language_mode") is not None and labels_check["language_requirement"].get("mode") != expect["language_mode"]:
        mismatches.append({"field": "language_mode", "expected": expect["language_mode"],
                           "actual": labels_check["language_requirement"].get("mode")})
    if expect.get("language_source") is not None and labels_check["language_requirement"].get("source") != expect["language_source"]:
        mismatches.append({"field": "language_source", "expected": expect["language_source"],
                           "actual": labels_check["language_requirement"].get("source")})
    for tid, flag in (expect.get("donor_glyphs_used") or {}).items():
        actual = bool((by_id.get(tid) or {}).get("placement", {}).get("donor_glyphs_used"))
        if actual != flag:
            mismatches.append({"field": f"donor_glyphs_used.{tid}", "expected": flag, "actual": actual})
    for tid, backends in (expect.get("backends_contain") or {}).items():
        actual = set((by_id.get(tid) or {}).get("placement", {}).get("render_backends") or [])
        for backend in backends:
            if backend not in actual:
                mismatches.append({"field": f"backends_contain.{tid}", "expected": backend, "actual": sorted(actual)})
    for tid, lines in (expect.get("min_lines") or {}).items():
        actual = len((by_id.get(tid) or {}).get("placement", {}).get("lines") or [])
        if actual < lines:
            mismatches.append({"field": f"min_lines.{tid}", "expected": lines, "actual": actual})
    for tid, text in (expect.get("drawn_text") or {}).items():
        actual = (by_id.get(tid) or {}).get("required_render_text")
        if actual != text:
            mismatches.append({"field": f"drawn_text.{tid}", "expected": text, "actual": actual})
    for tid in (expect.get("glossary_driven_targets") or []):
        actual = bool((by_id.get(tid) or {}).get("location", {}).get("glossary_basis"))
        if not actual:
            mismatches.append({"field": f"glossary_driven.{tid}", "expected": True, "actual": actual})
    failed = [check["id"] for check in labels_check["checks"] if not check["pass"]]
    failed += [check["id"] for target in labels_check["targets"] for check in target.get("checks", [])
               if not check["pass"]]
    allowed = list(expect.get("failed_checks") or []) + list(expect.get("allowed_extra_failed") or [])
    for cid in failed:
        if cid not in allowed:
            mismatches.append({"field": "failed_checks", "expected": "subset of " + str(allowed), "actual": cid})
    for cid in expect.get("failed_checks") or []:
        if cid not in failed:
            mismatches.append({"field": "failed_checks", "expected": cid + " to fail", "actual": failed})
    if expect.get("missing_glyph_present"):
        if not labels_check["summary"].get("missing_glyphs"):
            mismatches.append({"field": "missing_glyphs", "expected": "non-empty", "actual": None})
    if expect.get("delete_marks_min"):
        rows = [check for target in labels_check["targets"] for check in target.get("checks", []) if check["id"] == "L13"]
        rows += [check for check in labels_check["checks"] if check["id"] == "L13"]
        actual_marks = max([row["measured"].get("delete_marks") or 0 for row in rows] or [0])
        if actual_marks < expect["delete_marks_min"]:
            mismatches.append({"field": "delete_marks", "expected": expect["delete_marks_min"], "actual": actual_marks})
    if expect.get("preserved_outside_px") is not None:
        check = next((item for item in labels_check["checks"] if item["id"] == "C1"), None)
        actual = (check or {}).get("measured", {}).get("changed_px")
        if actual != expect["preserved_outside_px"]:
            mismatches.append({"field": "preserved_outside_px", "expected": expect["preserved_outside_px"], "actual": actual})
    if engine["returncode"] != 0:
        mismatches.append({"field": "exit_code", "expected": 0, "actual": engine["returncode"]})
    return mismatches


def run_all(pkg: Path, cases_path: Path, only: str | None, work_dir: Path | None, via_root: bool) -> dict:
    pkg = Path(pkg).resolve()
    spec = json.loads(cases_path.read_text(encoding="utf-8"))
    results = []
    tmp = None
    if work_dir is None:
        tmp = tempfile.mkdtemp(prefix="figure-text-repair-examples-")
        work_dir = Path(tmp)
    else:
        # absolute, so the engine is invoked from a different working directory
        # while every path handed to it still resolves.
        work_dir = Path(work_dir).resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
    for case in spec["cases"]:
        if only and case["case_id"] != only:
            continue
        material = materialise(case, work_dir, pkg)
        engine = run_engine(pkg, material["input_dir"], material["output_dir"], cwd=work_dir, via_root=via_root,
                            policy=material.get("policy"))
        labels_path = material["output_dir"] / "labels_check.json"
        labels_check = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
        mismatches = compare(case, labels_check, engine)
        figure_path = material["output_dir"] / "figure.png"
        results.append({
            "case_id": case["case_id"], "title": case["title"],
            "status": (labels_check or {}).get("summary", {}).get("status"),
            "targets": [(t.get("id"), t.get("status")) for t in (labels_check or {}).get("targets", [])],
            "failed_checks": [c["id"] for c in (labels_check or {}).get("checks", []) if not c["pass"]],
            "figure_bytes": figure_path.stat().st_size if figure_path.exists() else 0,
            "result_json": (material["output_dir"] / "result.json").exists(),
            "figure_fonts": material["figure"]["fonts"],
            "engine_exit": engine["returncode"],
            "mismatches": mismatches,
            "pass": not mismatches,
        })
    summary = {"examples": len(results),
               "pass": sum(1 for item in results if item["pass"]),
               "fail": sum(1 for item in results if not item["pass"]),
               "mismatches": sum(len(item["mismatches"]) for item in results),
               "work_dir": str(work_dir), "via_root_forwarder": via_root,
               "notice": "synthetic author examples, not the hidden official cases; no platform score is claimed"}
    if tmp:
        summary["temporary"] = True
    return {"summary": summary, "cases": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the shipped example cases against the hand-written expectations.")
    here = Path(__file__).resolve().parent
    parser.add_argument("--pkg", default=str(here.parent))
    parser.add_argument("--cases", default=str(here / "cases.json"))
    parser.add_argument("--case", default=None)
    parser.add_argument("--work-dir", default=None)
    parser.add_argument("--via-root", action="store_true", help="invoke the package-root relayout.py forwarder instead of scripts/")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_all(Path(args.pkg), Path(args.cases), args.case, Path(args.work_dir) if args.work_dir else None, args.via_root)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    summary = report["summary"]
    sys.stderr.write(f"[examples] {summary['pass']}/{summary['examples']} examples pass, {summary['mismatches']} expectation mismatch(es), work_dir={summary['work_dir']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
