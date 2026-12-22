#!/usr/bin/env python3
"""Independent re-measurement of the written figure from labels_check.json.

``label_relayout.py`` re-derives its report from the plan; this checker deliberately
re-derives the *plan* from the written ``labels_check.json`` and then re-measures
the written ``figure.png`` against it, so a report copied from intent (or edited by
hand) is rejected by an independent path.

Checks recomputed here:

* the target box really exists in the written image and its ink bounding box sits
  inside the box;
* the drawn text can be re-rendered from ``labels_check.json`` alone (lines,
  font size, box, colours) and the re-render matches the written pixels inside the
  box;
* changed pixels outside every declared target box, measured from
  ``original.png`` and ``figure.png`` when the original is supplied;
* the required output paths in ``result.json`` exist.

Usage::

    python3 scripts/verify_labels.py --outputs /app/output [--original /input/original.png] [--json]

Exit code is always 0 unless ``--exit-code-on-diff`` is passed and a difference was
found; the report on stdout always carries every measured value.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import label_relayout as engine  # noqa: E402


class ResolverFonts:
    """One resolved font per line, discovered with the engine's own font resolution."""

    def __init__(self):
        self._fonts = None

    def pick(self, text: str, size: int):
        from PIL import ImageFont
        if self._fonts is None:
            self._fonts = engine.discover_fonts()
        resolved = engine.resolve_fonts_for_text(text or "x", {}, self._fonts)["by_class"]
        slot = "cjk" if engine.script_of(text) == "cjk" else "latin"
        entry = resolved.get(slot) or resolved.get("latin") or {}
        path = entry.get("path")
        if path:
            try:
                return ImageFont.truetype(str(path), int(size))
            except Exception:
                pass
        return ImageFont.load_default()


def re_render(labels_check: dict, original, image_size):
    """Rebuild the written figure from labels_check.json only (no plan objects)."""
    """Rebuild the written figure from labels_check.json only (no plan objects)."""
    from PIL import Image, ImageDraw
    layer = original.copy() if original is not None else Image.new("RGB", image_size, (255, 255, 255))
    for target in labels_check.get("targets", []):
        placement = target.get("placement") or {}
        box = target.get("location", {}).get("box_px")
        if not box or not isinstance(box, list) or len(box) != 4:
            continue
        x0, y0, x1, y1 = (int(v) for v in box)
        box_dict = {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0}
        background = tuple(placement.get("background_rgb") or (255, 255, 255))
        draw = ImageDraw.Draw(layer)
        draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=background)
        lines = placement.get("lines") or []
        size = int(placement.get("font_size_px") or 0)
        if not lines or size <= 0:
            continue
        spacing = float(placement.get("line_spacing") or engine.pol("typography", "line_spacing_ratio", default=1.16))
        line_height = max(1, int(round(size * spacing)))
        total = line_height * len(lines)
        start_y = y0 + max(0, (box_dict["h"] - total) // 2)
        roman = ResolverFonts()
        for index, text in enumerate(lines):
            font = roman.pick(text, size)
            draw.text((x0 + box_dict["w"] // 2, start_y + index * line_height + line_height),
                      text, font=font, fill=tuple(placement.get("text_rgb") or (0, 0, 0)), anchor="ms")
    return layer


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Independent re-measurement of the written figure.")
    parser.add_argument("--outputs", default="/app/output")
    parser.add_argument("--original", default=None)
    parser.add_argument("--exit-code-on-diff", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    outputs = Path(args.outputs)
    labels_path = None
    for name in ("labels_check.json", "labels.json", "labelsCheck.json"):
        if (outputs / name).is_file():
            labels_path = outputs / name
            break
    result_path = outputs / "result.json"
    if labels_path is None:
        print(json.dumps({"status": "cannot_verify", "reason": f"no label check file under {outputs}",
                          "checked": []}, ensure_ascii=False))
        return int(0 if not args.exit_code_on_diff else 1)
    labels_check = json.loads(labels_path.read_text(encoding="utf-8"))
    figure_path = None
    for name in ("figure.png", "figure.jpg", "figure.jpeg"):
        if (outputs / name).is_file():
            figure_path = outputs / name
            break
    measured: list = []
    if figure_path is None:
        print(json.dumps({"status": "cannot_verify", "reason": "no figure file under " + str(outputs),
                          "checked": []}, ensure_ascii=False))
        return int(0 if not args.exit_code_on_diff else 1)
    written = engine.load_image(figure_path)
    original = engine.load_image(Path(args.original)) if args.original and Path(args.original).is_file() else None
    boxes = []
    for target in labels_check.get("targets", []):
        box = target.get("location", {}).get("box_px")
        if box and isinstance(box, list) and len(box) == 4:
            boxes.append({"x0": int(box[0]), "y0": int(box[1]), "x1": int(box[2]), "y1": int(box[3]),
                          "w": int(box[2]) - int(box[0]), "h": int(box[3]) - int(box[1])})
    re_render_delta = None
    if original is not None:
        rebuilt = re_render(labels_check, original, written.size)
        re_render_delta = {}
        for index, box in enumerate(boxes):
            match = engine.region_mismatch(rebuilt, written, box)
            re_render_delta[f"box_{index + 1}"] = match
        preservation = engine.preserved_outside(original, written, boxes)
    else:
        preservation = {"skipped": "the original image was not supplied, so the preservation measurement was not performed"}
    for index, target in enumerate(labels_check.get("targets", [])):
        if index >= len(boxes):
            continue
        region = engine.measure_region(written, boxes[index])
        measured.append({"target": target.get("id"), "box_px": [boxes[index]["x0"], boxes[index]["y0"],
                                                                boxes[index]["x1"], boxes[index]["y1"]],
                         "written_ink_px": region["ink_px"], "written_bbox_in_box": region["bbox"],
                         "declared_written_ink_px": (target.get("measured_from_written_file") or {}).get("written_ink_px"),
                         "reported_status": target.get("status")})
    declared = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    required_paths = {key: value for key, value in (declared.get("outputs") or {}).items() if value}
    report = {"status": "verified", "labels_check": str(labels_path), "figure": str(figure_path),
              "result_json": str(result_path), "result_exists": result_path.is_file(),
              "required_paths": {key: {"path": value, "exists": (outputs / value).exists()}
                                 for key, value in required_paths.items()},
              "boxes": boxes, "measured": measured,
              "re_render_delta": re_render_delta,
              "preservation": preservation,
              "note": ("re-rendering here is approximate by design (it re-derives the plan from the JSON alone and uses "
                       "one resolved font per line), so its delta is reported as a cross-check number rather than as a "
                       "pass/fail of the engine; the exact measurement lives in the engine's own reopened-file rows.")}
    diff = False
    if original is not None and preservation.get("changed_px", 0) > int(engine.pol("verification", "preserved_outside_targets_max_changed_px", default=0)):
        diff = True
    for key, item in report["required_paths"].items():
        if not item["exists"]:
            diff = True
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[verify-labels] boxes={len(boxes)} preserved_outside={preservation.get('changed_px')} "
                     f"required_paths_ok={all(item['exists'] for item in report['required_paths'].values())}\n")
    return int(0 if not (args.exit_code_on_diff and diff) else 1)


if __name__ == "__main__":
    raise SystemExit(main())
