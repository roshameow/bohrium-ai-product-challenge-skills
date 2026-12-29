#!/usr/bin/env python3
"""build.py -- compile the editable, template-native deck from the plan.

  python3 scripts/build.py --work /app/work --output /app/output

* every page is created from a layout of the supplied template (masters, layouts,
  theme and props are copied byte-identical; only presentation.xml, its rels and
  [Content_Types].xml are rebuilt);
* text uses THEME font tokens (+mj-lt/+mn-lt/+mj-ea/+mn-ea) -- never a literal personal font;
* measured data becomes a real chart part with cached data AND an embedded minimal
  workbook (so the chart stays editable and its data stays bound);
* speaker notes are written to separate ppt/notesSlides parts (rule A12);
* overflow is estimated with the published text model and reported, never hidden by
  shrinking below body_min_pt;
* deterministic: no timestamps, fixed zip timestamps, sorted parts (rule A16).
Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import pptx_io                                        # noqa: E402
import raster                                         # noqa: E402

ROLE_LAYOUT_HINTS = {
    "title": ["title slide", "title", "titelfolie"],
    "agenda": ["title and content", "content", "obj", "title"],
    "background": ["title and content", "content", "obj", "two content"],
    "methods": ["title and content", "content", "obj", "two content"],
    "results_figure": ["title and content", "content", "obj", "picture with caption",
                       "two content", "blank"],
    "results_chart": ["title and content", "content", "obj", "two content", "blank"],
    "results_table": ["title and content", "content", "obj", "two content"],
    "comparison": ["two content", "title and content", "obj"],
    "limitations": ["title and content", "content", "obj"],
    "conclusion": ["title and content", "content", "obj"],
    "content": ["title and content", "content", "obj"],
}

LAYOUT_TYPE_HINTS = {"title": ["title"], "obj": ["obj", "content", "fourObj"],
                     "twoObj": ["twoObj", "obj", "content"], "blank": ["blank", "obj"],
                     "picTx": ["picTx", "obj", "content"], "secHead": ["secHead", "obj"],
                     "titleOnly": ["titleOnly", "obj", "content"]}


def choose_layout(slide: dict, layouts: list[dict]) -> tuple[dict | None, str]:
    if not layouts:
        return None, "no layout available (bundled default template will be used)"
    requested = str(slide.get("layout") or "")
    if requested:
        for layout in layouts:
            if layout.get("name", "").lower() == requested.lower():
                return layout, "exact layout request by name"
    role = slide.get("role") or "content"
    for hint in ROLE_LAYOUT_HINTS.get(role, []):
        matches = [layout for layout in layouts
                   if hint and hint.lower() in (layout.get("name") or "").lower()]
        if matches:
            # A single body placeholder is split into text + visual; prefer the widest body.
            def body_width(layout: dict) -> int:
                widths = [p["geom"]["cx"] for p in layout.get("placeholders", [])
                          if p.get("ph_type") in ("body", "obj", "subTitle")
                          and (p.get("geom") or {}).get("cx", 0) > 0]
                return max(widths) if widths else 0
            best = max(matches, key=body_width)
            return best, "role %s -> layout name contains %r (widest body %d EMU)" % (
                role, hint, body_width(best))
    for token in LAYOUT_TYPE_HINTS.get(role, []):
        for layout in layouts:
            if token and token.lower() == (layout.get("layout_type") or "").lower().replace("_", ""):
                return layout, "role %s -> layout type %s" % (role, token)
    # capability fallback: needs a body placeholder for content pages
    for layout in layouts:
        if any(p.get("ph_type") in ("body", "obj") for p in layout.get("placeholders", [])):
            return layout, "fallback: first layout carrying a body placeholder"
    return layouts[0], "fallback: first layout"


def placeholder_of(layout: dict, kinds: list[str]) -> dict | None:
    for kind in kinds:
        for placeholder in layout.get("placeholders", []):
            if placeholder.get("ph_type") == kind and placeholder["geom"]["cx"] > 0:
                return placeholder
    return None


def size_for(kind: str, text: str, level: int, policy: dict) -> float:
    limits = policy.get("thresholds", {})
    if kind == "title":
        base = 32.0 if len(text) <= 28 else 28.0
        return max(float(limits.get("title_min_pt", 24)), base)
    staircase = {0: 18.0, 1: 16.0, 2: 14.0}
    return max(float(limits.get("body_min_pt", 14)), staircase.get(min(level, 2), 14.0))


def _geom_capacity(layout: dict, size_emu: list[int]) -> list[int]:
    """Left/top/right/bottom margins (EMU) used when a layout has no body box."""
    return [int(size_emu[0] * 0.06), int(size_emu[1] * 0.10),
            int(size_emu[0] * 0.94), int(size_emu[1] * 0.90)]


def build(work: pathlib.Path, output: pathlib.Path, policy: dict) -> dict:
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    material = dc.read_json(work / "material-index.json", {}) or {}
    template_record = dc.read_json(work / "template-inventory.json", {}) or {}
    migration = dc.read_json(work / "figure-migration.json", {}) or {}
    source_index = dc.read_json(work / "source-index.json", {}) or {}
    workorder = source_index.get("workorder", {}) or {}
    limits = policy.get("thresholds", {})
    inventory = template_record.get("inventory") or {}
    layouts = inventory.get("layouts") or []
    size_emu = inventory.get("slide_size_emu") or [12192000, 6858000]
    theme = inventory.get("theme_fonts") or {}
    token_theme = {"major_latin": "+mj-lt", "minor_latin": "+mn-lt",
                   "major_ea": "+mj-ea", "minor_ea": "+mn-ea",
                   "major_cs": "+mj-cs", "minor_cs": "+mn-cs"}
    # real template package (or bundled default template, recorded honestly)
    template_pkg = None
    template_source = "bundled_default"
    template_path = template_record.get("path") or ""
    if template_path and pathlib.Path(template_path).exists():
        try:
            template_pkg = pptx_io.Package.read(template_path)
            template_source = "supplied"
        except Exception as exc:                          # noqa: BLE001
            template_pkg = None
            workorder.setdefault("warnings", []).append("template unreadable: %s" % exc)
    notes_master = inventory.get("notes_master")

    media: dict[str, bytes] = {}
    buildable = migration.get("buildable") or {}
    objects = migration.get("objects") or []
    for obj in objects:
        path = obj.get("media_path")
        if path and pathlib.Path(path).exists() and obj.get("source") != "none":
            media[path] = pathlib.Path(path).read_bytes()

    pages: list[dict] = []
    issues: list[dict] = []
    change_entries: list[dict] = []
    ledger_rows: list[dict] = []
    mapped_units: set[str] = set()

    for slide in plan.get("slides", []):
        layout, why = choose_layout(slide, layouts)
        slide["_layout_part"] = (layout or {}).get("part") or "ppt/slideLayouts/slideLayout1.xml"
        slide["_layout_reason"] = why
        blocks: list[dict] = []
        title_text = dc.clip_text(str(slide.get("title") or slide.get("claim") or ""),
                                  int(limits.get("title_max_chars", 64)))
        title_ph = placeholder_of(layout or {}, ["ctrTitle", "title"])
        title_geom = title_ph["geom"] if title_ph else {
            "x": int(size_emu[0] * 0.06), "y": int(size_emu[1] * 0.06),
            "cx": int(size_emu[0] * 0.88), "cy": int(size_emu[1] * 0.16)}
        title_size = size_for("title", title_text, 0, policy)
        blocks.append({"kind": "text", "is_title": True, "name": "Title %d" % slide.get("index"),
                       "ph_type": "ctrTitle" if slide.get("slide_type") == "title" else "title",
                       "ph_idx": None, "geom": dict(title_geom),
                       "paragraphs": [{"text": title_text, "level": 0, "size_pt": title_size}],
                       "size_pt": title_size, "slide_type": slide.get("slide_type")})
        body_ph = placeholder_of(layout or {}, ["body", "obj", "subTitle"])
        body_geom = body_ph["geom"] if body_ph else {
            "x": int(size_emu[0] * 0.06), "y": int(size_emu[1] * 0.24),
            "cx": int(size_emu[0] * 0.88), "cy": int(size_emu[1] * 0.64)}
        bullets = slide.get("bullets") or []
        figure_bindings = slide.get("figure_bindings") or []
        bound_ids = [str(b.get("object_id")) for b in figure_bindings]
        page_ids = [o.get("object_id") for o in objects
                    if o.get("page") in (slide.get("index"), None) or
                    slide.get("index") in (o.get("bound_pages") or [])]
        in_scope = lambda obj: (str(obj.get("object_id")) in bound_ids
                               or obj.get("object_id") in page_ids)
        chart_objects = [o for o in objects if o.get("migration_state") == "editable_chart"
                         and o.get("cached_data") and in_scope(o)]
        table_objects = [o for o in objects if o.get("migration_state") == "editable_table"
                         and in_scope(o)]
        picture_objects = [o for o in objects if o.get("migration_state") in
                           ("raster_figure_labelled", "picture_with_caption", "preserved_visual")
                           and o.get("media_path") and in_scope(o)]
        wants_figure = slide.get("slide_type") in ("results_figure",) or any(
            b.get("kind") in ("raster_photo", "measured_data", "schematic_vector", "photo")
            for b in figure_bindings) or bool(slide.get("figure_refs"))
        placed_visual = False
        if wants_figure and chart_objects:
            chart = chart_objects[0]
            data = chart.get("cached_data") or {}
            series = [{"name": s.get("name") or "series%d" % (i + 1), "values": s.get("values", [])}
                      for i, s in enumerate(data.get("series", []))]
            if series:
                blocks.append({"kind": "chart", "name": "Chart %d" % slide.get("index"),
                               "geom": _split_right(body_geom), "categories": data.get("categories", []),
                               "series": series, "title": "",
                               "provenance": {"source": chart.get("source"),
                                              "locator": chart.get("source_locator")},
                               "source_object": chart.get("object_id")})
                placed_visual = True
        if not placed_visual and wants_figure and picture_objects:
            picture = picture_objects[0]
            geom = _fit(picture, _split_right(body_geom), limits)
            blocks.append({"kind": "picture", "name": "Picture %d" % slide.get("index"),
                           "geom": geom, "media_part": picture.get("media_path"),
                           "descr": "%s | source: %s" % (picture.get("object_id"),
                                                         picture.get("source_locator")),
                           "source_object": picture.get("object_id")})
            placed_visual = True
        if not placed_visual and slide.get("slide_type") == "results_table" and buildable.get("tables"):
            table = buildable["tables"][0]
            table_geom = _split_right(body_geom) if bullets else body_geom
            blocks.append({"kind": "table", "name": "Table %d" % slide.get("index"),
                           "geom": table_geom, "table": {"grid_cols": []}, "rows": table["rows"],
                           "sizes": [12.0] * max(1, len(table["rows"][0]) if table["rows"] else 1),
                           "provenance": {"source": "material_table",
                                          "locator": table.get("locator")}})
            placed_visual = True
        bullet_geom = body_geom if not placed_visual else _split_left(body_geom)
        if bullets:
            paragraphs = []
            for bullet in bullets:
                level = int(bullet.get("level", 0) or 0)
                text = dc.clip_text(str(bullet.get("text") or ""),
                                    int(limits.get("bullet_max_chars", 120)))
                size = size_for("body", text, level, policy)
                paragraphs.append({"text": text, "level": min(level, 2), "size_pt": size})
                if bullet.get("source_refs"):
                    mapped_units.update(bullet["source_refs"])
            blocks.append({"kind": "text", "name": "Content %d" % slide.get("index"),
                           "ph_type": "body", "ph_idx": (body_ph or {}).get("idx") or "1",
                           "geom": bullet_geom, "paragraphs": paragraphs,
                           "size_pt": max(float(limits.get("body_min_pt", 14)),
                                          max(p["size_pt"] for p in paragraphs))})
        # overflow estimation (published model, attributed basis)
        for block in blocks:
            if block["kind"] != "text":
                continue
            estimate = raster.estimate_text_block(block["paragraphs"],
                                                  raster.emu_to_pt(block["geom"]["cx"]),
                                                  raster.emu_to_pt(block["geom"]["cy"]),
                                                  limits, block.get("size_pt") or 18.0)
            block["overflow"] = estimate
            if estimate["level"] != "ok":
                issues.append({"page": slide.get("index"), "field": "overflow_ratio",
                               "value": estimate["overflow_ratio"],
                               "limit": estimate["limits"]["overflow_ratio_warn"],
                               "rule": "overflow_ratio_warn", "box": block.get("name"),
                               "finding_type": "overflow_or_clip"})
            for paragraph in block["paragraphs"]:
                if paragraph["size_pt"] < float(limits.get("body_min_pt", 14)) and not block.get("is_title"):
                    issues.append({"page": slide.get("index"), "field": "font_size_pt",
                                   "value": paragraph["size_pt"],
                                   "limit": limits.get("body_min_pt", 14),
                                   "rule": "body_min_pt", "item": paragraph["text"][:20],
                                   "finding_type": "overflow_or_clip"})
        slide["_blocks"] = blocks
        # notes: separate part, never page text
        notes = slide.get("speaker_notes") or {}
        notes_text = "\n".join("%s：%s" % (key, value) for key, value in sorted(notes.items())
                              if value)[:int(limits.get("notes_max_chars", 1200))]
        slide["speaker_notes"] = notes
        slide["_notes_text"] = notes_text
        change_entries.append({
            "page": slide.get("index"),
            "slide_type": slide.get("slide_type"),
            "action": ("created_from_scratch" if not workorder.get("starting_deck")
                       else "migrated_from_starting_deck"),
            "from_source": slide.get("changed_from_source_slide") or
            (slide.get("sources") or [{}])[0].get("locator") if slide.get("sources") else None,
            "changed_fields": [s for s in ("title", "claim", "bullets", "figure_refs", "speaker_notes")
                               if slide.get(s)],
            "reason_zh": "按 workorder 的页数/听众/时长组织；每页一条主张，备注独立成 notes 部件",
            "template_layout": slide.get("_layout_part"),
            "layout_choice_basis": why,
            "revert_method_zh": ("同一输入 + 同一 slide-plan.json（sha256 见本记录）确定性重跑即可"
                                 "回到本版；PPTX 内不含时间戳，可直接逐页比对"),
            "plan_sha256_note": "plan hash is recorded in build-record.json",
        })
        for ref in slide.get("sources", []):
            if ref.get("unit_id"):
                ledger_rows.append({"unit_id": ref["unit_id"], "page": slide.get("index"),
                                    "disposition": "mapped", "reason_zh":
                                    "作为该页主张的原文定位"}, )
                mapped_units.add(ref["unit_id"])
        change_entries[-1]["mapped_units"] = sorted({r["unit_id"] for r in slide.get("sources", [])
                                                     if r.get("unit_id")})
        pages.append({"index": slide.get("index"), "layout": slide.get("_layout_part"),
                      "blocks": blocks, "speaker_notes": notes_text,
                      "slide_type": slide.get("slide_type")})

    # content preservation ledger -------------------------------------------
    omissions = {o.get("unit_id"): o.get("reason", "") for o in (plan.get("omissions") or [])}
    for unit in material.get("units", []):
        if unit["unit_id"] in mapped_units:
            continue
        if unit.get("kind") == "section_heading":
            disposition, reason = "nonsemantic", "小节标题只用于定位，不单独成页"
        elif unit["unit_id"] in omissions:
            disposition, reason = "omitted", omissions[unit["unit_id"]]
        else:
            disposition, reason = "unmapped", "未被任何页引用；材料中仍可用，待代理提升"
        ledger_rows.append({"unit_id": unit["unit_id"], "page": None, "disposition": disposition,
                            "reason_zh": reason, "locator": unit.get("locator")})

    parts, record = pptx_io.build_package(template_pkg, {"slides": [
        {"index": page["index"], "_layout_part": page["layout"], "_blocks": page["blocks"],
         "speaker_notes": page["speaker_notes"]} for page in pages]},
        {"layouts": layouts, "slide_size_emu": size_emu, "theme_fonts": theme},
        media=media, theme=token_theme, slide_size_emu=size_emu, notes_master=notes_master)
    pptx_path = output / "presentation.pptx"
    pptx_io.deterministic_zip(pptx_path, parts)
    pptx_sha = dc.sha256_file(pptx_path)
    record.update({"template_source": template_source, "template_path": template_path,
                   "pptx_path": "presentation.pptx", "pptx_sha256": pptx_sha,
                   "pptx_bytes": pptx_path.stat().st_size,
                   "slide_size_emu": size_emu,
                   "media_copied": len(media), "part_count": len(parts),
                   "plan_sha256": dc.sha256_file(work / "slide-plan.json"),
                   "layout_choices": {str(p["index"]): p["layout"] for p in pages},
                   "part_hashes": {name: dc.sha256_bytes(parts[name]) for name in sorted(parts)},
                   "deterministic": True,
                   "notes_parts_separate": True})
    dc.write_json(work / "build-record.json", record)
    dc.write_json(output / "build-record.json", record)
    ledger = {"schema": "editable-academic-deck-preservation-ledger/v1",
              "rows": ledger_rows,
              "mapped": sum(1 for r in ledger_rows if r["disposition"] == "mapped"),
              "omitted": sum(1 for r in ledger_rows if r["disposition"] == "omitted"),
              "nonsemantic": sum(1 for r in ledger_rows if r["disposition"] == "nonsemantic"),
              "unmapped": sum(1 for r in ledger_rows if r["disposition"] == "unmapped"),
              "note_zh": "每个材料单位都被映射、声明省略或标为不可判定；不静默丢弃（规则 A15）。"}
    dc.write_json(work / "content-preservation-ledger.json", ledger)
    dc.write_json(output / "content-preservation-ledger.json", ledger)
    change_log = {"schema": "editable-academic-deck-change-log/v1", "version": "v1",
                  "parent_version": ("starting-deck" if workorder.get("starting_deck") else "none"),
                  "mode": workorder.get("mode"),
                  "entries": change_entries,
                  "diff_note_zh": ("v1 与起始稿/材料的逐页对应关系见 entries[].from_source 与 "
                                   "changed_from_source_slide；回退方法写在每条 entry 的 "
                                   "revert_method_zh"),
                  "determinism": {"plan_sha256": dc.sha256_file(work / "slide-plan.json"),
                                  "pptx_sha256": pptx_sha}}
    dc.write_json(work / "change-log.json", change_log)
    dc.write_json(output / "change-log.json", change_log)
    build_issues = {"schema": "editable-academic-deck-build-issues/v1",
                    "issue_count": len(issues), "issues": issues,
                    "note_zh": "溢出/字号风险按公开阈值记录并带依据，不靠缩小字号掩盖。"}
    dc.write_json(work / "build-issues.json", build_issues)
    return {"pages": len(pages), "parts": len(parts), "pptx_bytes": record["pptx_bytes"],
            "pptx_sha256": pptx_sha, "template_source": template_source,
            "media": len(media), "charts": len(record["charts"]), "issues": len(issues),
            "layout_choices": record["layout_choices"]}


def _split_right(geom: dict) -> dict:
    return {"x": geom["x"] + int(geom["cx"] * 0.5), "y": geom["y"],
            "cx": int(geom["cx"] * 0.5), "cy": geom["cy"]}


def _split_left(geom: dict) -> dict:
    return {"x": geom["x"], "y": geom["y"], "cx": int(geom["cx"] * 0.42), "cy": geom["cy"]}


def _fit(obj: dict, box: dict, limits: dict) -> dict:
    """Aspect-preserving fit (no stretching); records distortion."""
    width = (obj.get("dimensions") or {}).get("width") or 0
    height = (obj.get("dimensions") or {}).get("height") or 0
    if not width or not height:
        return dict(box)
    target = width / height
    box_ratio = box["cx"] / box["cy"] if box["cy"] else target
    if target > box_ratio:
        cx = box["cx"]
        cy = int(cx / target)
    else:
        cy = box["cy"]
        cx = int(cy * target)
    return {"x": box["x"] + (box["cx"] - cx) // 2, "y": box["y"] + (box["cy"] - cy) // 2,
            "cx": cx, "cy": cy}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile the editable deck (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    try:
        summary = build(pathlib.Path(args.work), pathlib.Path(args.output), policy)
    except Exception as exc:                              # noqa: BLE001
        summary = {"error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "build: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
