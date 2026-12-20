#!/usr/bin/env python3
"""Compile /app/work/slide-plan.json into an editable, template-native deck.

Real template inheritance: the output package keeps the supplied template's masters,
layouts, themes and media byte-identical (hashes recorded) and creates every slide
from a real existing layout. When no template is supplied, a generated 16:9 template
is materialised and that fact is recorded as `template_constraint=not_applicable`.

Writes /app/output/presentation.pptx and /app/work/deck-build.json. Advisory: exit 0.

Usage:
  python3 scripts/build.py --work /app/work --output /app/output
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402
import _ooxml as OO  # noqa: E402


def run(args: argparse.Namespace) -> dict:
    policy = C.load_policy()
    work = Path(args.work)
    output = Path(args.output)
    profile = C.read_json(work / "case-profile.json", {}) or {}
    plan_path = Path(args.plan) if args.plan else work / "slide-plan.json"
    plan = C.read_json(plan_path, {}) or {}
    if not plan.get("slides"):
        C.write_json(work / "deck-build.json", {
            "status": "partial", "generated_template": True, "slides": [],
            "limitations": ["no slide plan found; nothing was compiled"],
            "preserved_parts_sha256_input": {}, "preserved_parts_sha256_output": {},
        })
        return {"status": "partial", "reason": "no slide plan", "presentation": None}
    template = args.template or profile.get("template_path")
    notes_mode = "no" if args.no_notes else "yes"
    out_path = output / "presentation.pptx"
    record = OO.build_deck(plan, policy, Path(template) if template else None, out_path,
                           embed_notes=(notes_mode == "yes"))
    record["case_id"] = profile.get("case_id")
    record["plan_path"] = str(plan_path)
    record["figure_assets"] = _figure_asset_status(plan)
    missing_figures = [f for f in record["figure_assets"] if not f["present"]]
    if missing_figures:
        record["limitations"].append(
            f"{len(missing_figures)} figure/table object(s) have no extracted image asset; "
            "they are referenced by id and locator only (export the figure renderer output to add them)")
        if record["status"] == "ok":
            record["status"] = "partial"
    C.write_json(work / "deck-build.json", record)
    C.write_json(output / "deck-build.json", record)
    return {"status": record["status"], "presentation": str(out_path),
            "slides": record.get("slide_count", 0),
            "generated_template": record.get("generated_template"),
            "notes_mode": record.get("notes_mode"),
            "layout_names_used": record.get("layout_names_used"),
            "overflow": len(record.get("overflow", [])),
            "missing_figure_assets": len(missing_figures),
            "limitations": record.get("limitations"),
            "bytes": out_path.stat().st_size if out_path.is_file() else 0}


def _figure_asset_status(plan: dict) -> list[dict]:
    out = []
    for slide in plan.get("slides", []):
        for ref in slide.get("figure_refs") or []:
            path = slide.get("figure_path")
            present = bool(path) and Path(path).is_file()
            out.append({"slide": slide.get("index"), "object_id": ref.get("object_id"),
                        "kind": ref.get("kind"), "figure_path": path, "present": present})
        if slide.get("figure_path") and not (slide.get("figure_refs") or []):
            present = Path(slide["figure_path"]).is_file()
            out.append({"slide": slide.get("index"), "object_id": None, "kind": None,
                        "figure_path": slide["figure_path"], "present": present})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--plan")
    ap.add_argument("--template")
    ap.add_argument("--no-notes", action="store_true", help="do not embed notes parts; keep the JSON sidecar")
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "build-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
