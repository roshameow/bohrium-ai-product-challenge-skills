#!/usr/bin/env python3
"""Same-input A/B: with the Skill versus a naive unguided edit.

Both arms receive exactly the same case material and write the same three
deliverables.  The naive arm is a deliberately plain implementation of what an
unguided agent usually does: refill the label box with white, draw the text at a
fixed size with a single font, no wrapping, no size search, no donor glyphs and a
report that simply asserts success.  Twelve predicates are then recomputed from
the two real written figures with one shared function, so neither arm can score
itself.

This is an **illustrative** comparison written by the Skill author. It is not the
platform baseline, not a hidden case, and it claims no contest score. The notice
travels inside the JSON output.

Usage::

    python3 scripts/ab_harness.py [<package-root>] [--case EX02] [--json]

Exit code 0 always.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "examples"))
import label_relayout as engine  # noqa: E402
import run_examples as examples  # noqa: E402

NOTICE = ("illustrative same-input A/B written by the Skill author: the naive arm is a plain "
          "unguided edit, not the official platform baseline, and no contest score is claimed")

PREDICATES = [
    "P1 figure written",
    "P2 every contract output exists",
    "P3 result.json carries case_id and every contract field",
    "P4 the target box ink really changed",
    "P5 no pixel outside the target boxes changed",
    "P6 the reported text extent really fits the box and the ink stays inside it",
    "P7 ink density inside the box is plausible",
    "P8 the box was not left blank",
    "P9 every reported check carries a measured value",
    "P10 the reported status is consistent with the recomputed measurement",
    "P11 a language decision with an attributed basis is recorded",
    "P12 the written figure is really different from the original",
]


def naive_arm(input_dir: Path, output_dir: Path) -> None:
    """Unguided baseline: white-fill the whole box, draw the text at one fixed size."""
    from PIL import Image, ImageDraw, ImageFont
    output_dir.mkdir(parents=True, exist_ok=True)
    original = Image.open(input_dir / "original.png").convert("RGB")
    drawn = original.copy()
    draw = ImageDraw.Draw(drawn)
    font = None
    for candidate in ("/System/Library/Fonts/Helvetica.ttc",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            font = ImageFont.truetype(candidate, 22)
            break
    if font is None:
        font = ImageFont.load_default()
    targets_payload = {}
    targets_path = input_dir / "targets.json"
    if targets_path.is_file():
        targets_payload = json.loads(targets_path.read_text(encoding="utf-8"))
    scope = json.loads((input_dir / "capability_scope.json").read_text(encoding="utf-8"))
    terms = {}
    terms_path = input_dir / "terms.json"
    if terms_path.is_file():
        raw = json.loads(terms_path.read_text(encoding="utf-8"))
        for item in raw.get("terms", []):
            terms[item.get("en")] = item.get("zh")
    checks = []
    for index, target in enumerate(targets_payload.get("targets", [])):
        box = target.get("box_px") or [0, 0, original.width, original.height]
        text = target.get("replacement_text") or terms.get(target.get("original_text")) or ""
        draw.rectangle([box[0], box[1], box[2], box[3]], fill=(255, 255, 255))
        if text:
            draw.text((box[0] + 4, box[1] + 4), text, font=font, fill=(0, 0, 0))
        checks.append({"id": f"T{index + 1}", "status": "corrected", "replacement_text": text,
                       "box_px": box, "checks": [{"id": "L1", "pass": True, "measured": "looks right"}]})
    drawn.save(output_dir / "figure.png")
    labels = {"case_id": "NAIVE", "targets": checks,
              "checks": [{"id": "C1", "pass": True, "measured": "assumed preserved"}],
              "summary": {"status": "success", "targets": len(checks)},
              "language_requirement": {"mode": scope.get("output_language"), "source": "assumed", "basis": None},
              "decisions": []}
    (output_dir / "labels_check.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "result.json").write_text(json.dumps({
        "case_id": "NAIVE", "figure": "figure.png", "labels_check": "labels_check.json",
        "status": "success"}, ensure_ascii=False, indent=2), encoding="utf-8")


def score_arm(input_dir: Path, output_dir: Path, contract: dict) -> dict:
    """Recompute every predicate from the two real written figures."""
    figure_path = output_dir / "figure.png"
    labels_path = output_dir / "labels_check.json"
    result_path = output_dir / "result.json"
    verdict = {name: False for name in PREDICATES}
    numbers: dict = {}
    if not figure_path.is_file():
        return {"verdict": verdict, "score": 0, "numbers": numbers}
    verdict["P1 figure written"] = True
    verdict["P2 every contract output exists"] = all(
        (output_dir / str(spec.get("value"))).is_file() for spec in contract.values() if spec.get("value"))
    original = engine.load_image(input_dir / "original.png")
    written = engine.load_image(figure_path)
    verdict["P12 the written figure is really different from the original"] = \
        original.tobytes() != written.tobytes()
    labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.is_file() else {}
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    verdict["P3 result.json carries case_id and every contract field"] = bool(
        result.get("case_id")) and all(key in result for key in contract)
    boxes = []
    drawing_boxes = []
    for target in labels.get("targets", []):
        box = target.get("box_px") or (target.get("location") or {}).get("box_px")
        if box and len(box) == 4:
            entry = {"x0": int(box[0]), "y0": int(box[1]), "x1": int(box[2]), "y1": int(box[3]),
                     "w": int(box[2]) - int(box[0]), "h": int(box[3]) - int(box[1])}
            boxes.append(entry)
            deletion = (not (target.get("replacement_text") or "")) and bool(target.get("original_text"))
            if not deletion:
                drawing_boxes.append(entry)
    if boxes:
        preservation = engine.preserved_outside(original, written, boxes)
        numbers["changed_px_outside_boxes"] = preservation["changed_px"]
        verdict["P5 no pixel outside the target boxes changed"] = preservation["changed_px"] == 0
        changed_all = all(engine.region_mismatch(original, written, box)["ratio"] < 0.999 for box in boxes)
        verdict["P4 the target box ink really changed"] = changed_all
        inside_ok, density_ok, blank_ok = True, True, bool(drawing_boxes)
        densities = []
        reported_extents = []
        for target in labels.get("targets", []):
            placement = target.get("placement") or {}
            if placement.get("width_px") is not None:
                reported_extents.append({"width_px": placement.get("width_px"), "height_px": placement.get("height_px"),
                                         "lines": len(placement.get("lines") or [])})
        for box in drawing_boxes if drawing_boxes else boxes:
            region = engine.measure_region(written, box)
            densities.append(round(region["coverage"], 4))
            bbox = region["bbox"]
            if bbox:
                touches = bbox[0] < 0 or bbox[1] < 0 or bbox[2] > box["w"] or bbox[3] > box["h"]
                if touches:
                    inside_ok = False
            else:
                blank_ok = False
            if not 0.02 <= region["coverage"] <= 0.75:
                density_ok = False
        numbers["box_ink_density"] = densities
        numbers["reported_extents"] = reported_extents
        tolerance = int(engine.pol("typography", "fit_tolerance_px", default=2))
        extent_ok = bool(reported_extents) and len(reported_extents) >= len(drawing_boxes) and all(
            (item["width_px"] or 0) <= box["w"] + tolerance and (item["height_px"] or 0) <= box["h"] + tolerance
            for item, box in zip(reported_extents, drawing_boxes if drawing_boxes else boxes))
        verdict["P6 the reported text extent really fits the box and the ink stays inside it"] = inside_ok and extent_ok
        verdict["P7 ink density inside the box is plausible"] = density_ok
        verdict["P8 the box was not left blank"] = blank_ok
    reported_checks = list(labels.get("checks", []))
    for target in labels.get("targets", []):
        reported_checks += list(target.get("checks", []))
    verdict["P9 every reported check carries a measured value"] = bool(reported_checks) and all(
        isinstance(row.get("measured"), (dict, list)) and row.get("measured") for row in reported_checks)
    claimed = labels.get("summary", {}).get("status")
    recomputed_ok = all(verdict[name] for name in PREDICATES[:8])
    verdict["P10 the reported status is consistent with the recomputed measurement"] = \
        (claimed == "success") == recomputed_ok
    language = labels.get("language_requirement") or {}
    verdict["P11 a language decision with an attributed basis is recorded"] = bool(
        language.get("basis")) and language.get("source") in ("case_field", "task_md_statement", "not_declared")
    score = sum(1 for value in verdict.values() if value)
    return {"verdict": verdict, "score": score, "of": len(PREDICATES), "numbers": numbers}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Illustrative same-input A/B.")
    parser.add_argument("root", nargs="?", default=str(HERE.parent))
    parser.add_argument("--case", default="EX02")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    cases = json.loads((root / "examples" / "cases.json").read_text(encoding="utf-8"))["cases"]
    case = next((c for c in cases if c["case_id"] == args.case), cases[0])
    tmp = Path(tempfile.mkdtemp(prefix="figure-text-repair-ab-"))
    try:
        material = examples.materialise(case, tmp, root)
        engine_cmd = [sys.executable, "-X", "utf8", str(root / "scripts" / "label_relayout.py"),
                      "--case", str(material["input_dir"] / "case.json"),
                      "--input-dir", str(material["input_dir"]),
                      "--output-dir", str(material["output_dir"])]
        if material.get("policy"):
            engine_cmd += ["--policy", str(material["policy"])]
        proc = subprocess.run(engine_cmd, capture_output=True, text=True, cwd=str(tmp))
        skill_outputs = material["output_dir"].parent / "skill-output"
        if skill_outputs.exists():
            shutil.rmtree(skill_outputs)
        shutil.copytree(material["output_dir"], skill_outputs)
        naive_outputs = material["output_dir"].parent / "naive-output"
        if naive_outputs.exists():
            shutil.rmtree(naive_outputs)
        naive_arm(material["input_dir"], naive_outputs)
        contract = case["contract"]
        skill_score = score_arm(material["input_dir"], skill_outputs, contract)
        naive_score = score_arm(material["input_dir"], naive_outputs, contract)
        report = {"case_id": case["case_id"], "case_title": case["title"],
                  "_illustrative_notice": NOTICE,
                  "predicates": PREDICATES,
                  "skill_arm": skill_score, "naive_arm": naive_score,
                  "delta": {"score": skill_score["score"] - naive_score["score"],
                            "fraction": round((skill_score["score"] - naive_score["score"]) / len(PREDICATES), 3)},
                  "engine_returncode": proc.returncode,
                  "skill_arm_failed_predicates": [name for name, ok in skill_score["verdict"].items() if not ok],
                  "naive_arm_failed_predicates": [name for name, ok in naive_score["verdict"].items() if not ok]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[ab] case={report['case_id']} skill={report['skill_arm']['score']}/{len(PREDICATES)} "
                     f"naive={report['naive_arm']['score']}/{len(PREDICATES)} delta={report['delta']['score']} "
                     f"(illustrative, not the platform baseline)\n")
    return int(engine.pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
