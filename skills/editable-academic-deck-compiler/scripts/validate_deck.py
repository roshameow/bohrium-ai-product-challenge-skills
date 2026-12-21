#!/usr/bin/env python3
"""validate_deck.py -- machine checks on the compiled deck (technical, not scientific).

  python3 scripts/validate_deck.py --work /app/work --output /app/output

Checks (each with an attributed basis {field, value, limit}):
  * template inheritance  : every slide resolves to a layout of the supplied template;
  * master integrity      : master / layout / theme / props parts byte-identical to the template;
  * literal fonts         : no literal personal font name in any slide run;
  * editable objects      : counts of text / table / chart objects; no whole-page flattening;
  * notes separation      : every page has a notesSlide part, distinct from the slide part;
  * geometry              : shapes inside the slide, collisions above collision_overlap_ratio;
  * overflow              : estimated text height vs box height (published model);
  * page-count consistency: pptx == plan == notes == pdf == previews;
  * package integrity     : XML well-formed, rels resolve, content types cover every part.
Advisory only: prints findings, always exits 0 (rule A06).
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

LITERAL_FONT_RE = r'typeface="(?!\+)[^"]+"'
PICTURE_FULL_PAGE_RATIO = 0.85


def validate(work: pathlib.Path, output: pathlib.Path, policy: dict) -> dict:
    limits = policy.get("thresholds", {})
    pptx_path = output / "presentation.pptx"
    template_record = dc.read_json(work / "template-inventory.json", {}) or {}
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    render_manifest = dc.read_json(work / "render-manifest.json", {}) or {}
    build_record = dc.read_json(work / "build-record.json", {}) or {}
    checks: dict = {}
    findings: list[dict] = []
    if not pptx_path.exists():
        return {"schema": "editable-academic-deck-validation/v1", "verdict": "unavailable",
                "error": "presentation.pptx missing", "checks": {}, "findings": []}
    pkg = pptx_io.Package.read(pptx_path)
    inventory = pptx_io.deck_inventory(pkg)
    layouts = {layout["part"] for layout in inventory["layouts"]}
    slide_parts = pptx_io.deck_slide_parts(pkg)
    size = inventory["slide_size_emu"]
    notes_pairs = pptx_io.slide_notes_pairs(pkg, slide_parts)

    # --- template inheritance ------------------------------------------------
    resolved = []
    for part in slide_parts:
        layout = pptx_io.slide_via_layout(pkg, part)
        resolved.append({"slide": part, "layout": layout, "in_template": layout in layouts})
    checks["template_inheritance"] = {
        "slides_use_template_layouts": all(item["in_template"] for item in resolved) and bool(resolved),
        "layouts_available": len(layouts), "resolved": resolved}
    if not checks["template_inheritance"]["slides_use_template_layouts"]:
        findings.append({"check": "template_inheritance", "value": [
            item for item in resolved if not item["in_template"]],
            "limit": "every slide resolves to a layout of the supplied template",
            "finding_type": "template_deviation"})

    # --- master / layout / theme integrity ----------------------------------
    template_hashes = template_record.get("part_hashes") or {}
    changed = []
    for name, digest in template_hashes.items():
        if name in ("ppt/presentation.xml", "ppt/_rels/presentation.xml.rels",
                    "[Content_Types].xml"):
            continue
        if name.startswith(("ppt/slides/", "ppt/notesSlides/")):
            continue
        current = dc.sha256_bytes(pkg.parts.get(name, b"")) if name in pkg.parts else None
        if current != digest:
            changed.append({"part": name, "template_sha256": digest, "output_sha256": current})
    checks["part_hashes"] = {"compared": len(template_hashes), "changed": changed,
                             "unchanged": len(template_hashes) - len(changed)}
    if changed:
        findings.append({"check": "master_integrity", "value": changed, "limit": 0,
                         "finding_type": "master_damage"})

    # --- literal fonts -------------------------------------------------------
    literal_fonts = []
    for part in slide_parts + [n for n in notes_pairs.values()]:
        text = pkg.parts.get(part, b"").decode("utf-8", "replace")
        for match in __import__("re").finditer(LITERAL_FONT_RE, text):
            literal_fonts.append({"part": part, "typeface": match.group(0)})
    theme_latin = (inventory.get("theme_fonts") or {}).get("minor_latin", "")
    literal_fonts = [item for item in literal_fonts
                     if str(item["typeface"]).replace('typeface="', "").rstrip('"') != str(theme_latin)]
    checks["literal_fonts_used"] = len(literal_fonts)
    checks["literal_font_examples"] = literal_fonts[:6]
    if literal_fonts:
        findings.append({"check": "literal_fonts", "value": literal_fonts[:6], "limit": 0,
                         "finding_type": "template_deviation"})

    # --- editable objects, geometry, overflow, collisions --------------------
    editable = {"text": 0, "table": 0, "chart": 0, "picture": 0, "flattened_pages": 0}
    overflow_rows = []
    collision_rows = []
    out_of_bounds_rows = []
    tolerance_tol = float(limits.get("slide_geometry_tolerance_pt", 2.0))
    collision_limit = float(limits.get("collision_overlap_ratio", 0.15))
    for index, part in enumerate(slide_parts, start=1):
        shapes = pptx_io.slide_shapes(pkg, part)
        boxes = []
        pictures = 0
        for shape in shapes:
            kind = shape["kind"]
            if kind in editable:
                editable[kind] += 1
            xfrm = shape.get("xfrm") or {}
            if not xfrm.get("cx") or not xfrm.get("cy"):
                continue
            geom_pt = [raster.emu_to_pt(xfrm[key]) for key in ("x", "y", "cx", "cy")]
            if (geom_pt[0] < -tolerance_tol or geom_pt[1] < -tolerance_tol
                    or geom_pt[0] + geom_pt[2] > raster.emu_to_pt(size[0]) + tolerance_tol
                    or geom_pt[1] + geom_pt[3] > raster.emu_to_pt(size[1]) + tolerance_tol):
                out_of_bounds_rows.append({"page": index, "shape": shape.get("name"),
                                           "geom_pt": [round(v, 2) for v in geom_pt]})
            if kind == "text" and shape.get("paragraphs"):
                estimate = raster.estimate_text_block(
                    shape["paragraphs"], geom_pt[2], geom_pt[3], limits,
                    default_size=18.0)
                overflow_rows.append({"page": index, "shape": shape.get("name"),
                                      "overflow_ratio": estimate["overflow_ratio"],
                                      "level": estimate["level"], "basis": estimate["limits"]})
                if estimate["level"] != "ok":
                    findings.append({"check": "overflow", "page": index,
                                     "shape": shape.get("name"),
                                     "value": estimate["overflow_ratio"],
                                     "limit": estimate["limits"][
                                         "overflow_ratio_warn" if estimate["level"] == "warn"
                                         else "overflow_ratio_critical"],
                                     "finding_type": "overflow_or_clip"})
            if kind == "picture":
                pictures += 1
                page_area = raster.emu_to_pt(size[0]) * raster.emu_to_pt(size[1])
                if geom_pt[2] * geom_pt[3] >= page_area * PICTURE_FULL_PAGE_RATIO:
                    editable["flattened_pages"] += 1
                    findings.append({"check": "flattened_page", "page": index,
                                     "shape": shape.get("name"), "value":
                                     round(geom_pt[2] * geom_pt[3] / page_area, 3),
                                     "limit": PICTURE_FULL_PAGE_RATIO,
                                     "finding_type": "master_damage"})
            boxes.append({"name": shape.get("name"), "kind": kind, "geom": geom_pt})
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a["kind"] not in ("text", "picture", "table", "chart") or \
                        b["kind"] not in ("text", "picture", "table", "chart"):
                    continue
                overlap = _overlap_ratio(a["geom"], b["geom"])
                if overlap > collision_limit:
                    collision_rows.append({"page": index, "a": a["name"], "b": b["name"],
                                           "overlap_ratio": round(overlap, 4)})
                    findings.append({"check": "collision", "page": index,
                                     "value": round(overlap, 4), "limit": collision_limit,
                                     "finding_type": "overflow_or_clip"})
    editable["total"] = sum(editable[k] for k in ("text", "table", "chart", "picture"))
    checks["editable_objects"] = editable
    worst_overflow = max([row["overflow_ratio"] for row in overflow_rows] or [0.0])
    checks["overflow"] = {"rows": overflow_rows, "worst_ratio": worst_overflow,
                         "warn": limits.get("overflow_ratio_warn"),
                         "critical": limits.get("overflow_ratio_critical")}
    checks["collisions"] = collision_rows
    checks["out_of_bounds"] = out_of_bounds_rows
    if out_of_bounds_rows:
        findings.append({"check": "out_of_bounds", "value": out_of_bounds_rows[:4],
                         "limit": "inside the slide", "finding_type": "overflow_or_clip"})

    # --- notes separation ----------------------------------------------------
    notes_ok = all(notes_pairs.get(part) and notes_pairs[part] not in slide_parts
                   for part in slide_parts)
    notes_text_pages = 0
    for part in slide_parts:
        notes_part = notes_pairs.get(part)
        if notes_part:
            para = [p["text"] for p in pptx_io.notes_text(pkg, notes_part) if p["text"].strip()]
            if para:
                notes_text_pages += 1
    checks["notes_separation"] = {"slides": len(slide_parts), "notes_parts": len(notes_pairs),
                                  "separate_parts": notes_ok, "pages_with_notes_text": notes_text_pages}
    if not notes_ok or notes_text_pages < len(slide_parts):
        findings.append({"check": "notes_separation", "value": checks["notes_separation"],
                         "limit": "one distinct notesSlide part with text per page",
                         "finding_type": "taxonomy_violation"})

    # --- package integrity ---------------------------------------------------
    integrity = {"wellformed": pptx_io.all_parts_wellformed(pkg),
                 "unresolved_rels": pptx_io.unresolved_rels(pkg),
                 "dangling_rids": pptx_io.dangling_rids(pkg),
                 "content_type_gaps": pptx_io.content_type_gaps(pkg)}
    checks["package_integrity"] = integrity
    if not integrity["wellformed"]["ok"] or integrity["unresolved_rels"] \
            or integrity["dangling_rids"] or integrity["content_type_gaps"]:
        findings.append({"check": "package_integrity", "value": integrity,
                         "limit": "all parts well-formed and resolvable",
                         "finding_type": "master_damage"})

    # --- page count consistency ---------------------------------------------
    pdf_pages = (render_manifest.get("export_artifact") or {}).get("page_count")
    png_pages = len((render_manifest.get("previews") or {}).get("images") or [])
    counts = {"plan": len(plan.get("slides") or []), "pptx": len(slide_parts),
              "notes": len(notes_pairs), "pdf": pdf_pages, "previews": png_pages}
    reference = counts["pptx"]
    consistent = all(value in (None, reference) for value in counts.values())
    checks["page_count_consistency"] = {"counts": counts, "consistent": consistent,
                                        "limit": "all equal to the pptx slide count"}
    if not consistent:
        findings.append({"check": "page_count_consistency", "value": counts,
                         "limit": reference, "finding_type": "font_substitution"})

    # --- charts stay editable and data-bound --------------------------------
    charts = []
    for part in sorted(n for n in pkg.parts if n.startswith("ppt/charts/chart")):
        data = pptx_io.chart_data(pkg, part)
        charts.append({"part": part, "categories": len(data.get("categories", [])),
                       "series": len(data.get("series", [])),
                       "has_external_data": data.get("has_external_data"),
                       "cached_series": [s.get("values") for s in data.get("series", [])][:4]})
    checks["charts"] = charts
    for chart in charts:
        if not chart["cached_series"]:
            findings.append({"check": "chart_data_binding", "value": chart["part"], "limit":
                             "cached data present", "finding_type": "figure_fabricated"})

    verdict = "ok" if not findings else "review"
    payload = {"schema": "editable-academic-deck-validation/v1", "verdict": verdict,
               "policy_sha256": dc.policy_sha256(),
               "pptx_sha256": dc.sha256_file(pptx_path),
               "checks": checks, "findings": findings, "finding_count": len(findings),
               "scope_note_zh": ("技术性检查不认证演示科学质量或版式美观（题面原文）；它只核验继承、"
                                 "可编辑性、几何、页数与包完整性。"),
               "notes_from_build": (build_record.get("notes") or [])[:12]}
    dc.write_json(work / "validation-report.json", payload)
    dc.write_json(output / "validation-report.json", payload)
    return payload


def _overlap_ratio(a: list[float], b: list[float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    smaller = min(aw * ah, bw * bh) or 1.0
    return intersection / smaller


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Technical deck validation (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    try:
        payload = validate(pathlib.Path(args.work), pathlib.Path(args.output), policy)
        summary = {"verdict": payload.get("verdict"), "findings": payload.get("finding_count"),
                   "checks": {k: (v if not isinstance(v, dict) else
                                  {kk: vv for kk, vv in v.items()
                                   if kk in ("slides_use_template_layouts", "changed",
                                             "separate_parts", "consistent", "worst_ratio")})
                              for k, v in payload.get("checks", {}).items()}}
    except Exception as exc:                              # noqa: BLE001
        summary = {"error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "validate_deck: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
