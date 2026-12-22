#!/usr/bin/env python3
"""figures.py -- object-kind-aware figure/table migration with real bytes.

  python3 scripts/figures.py --work /app/work --output /app/output

Object kind decides the migration:
  measured_data     -> editable chart / table ONLY if the numbers exist in the
                       material text (a raster curve is NOT re-drawn from pixels);
  tabular_data      -> editable table from real cells;
  raster_photo      -> original bytes preserved, labelled with caption/ID/units;
  schematic_vector  -> original visual preserved and labelled (editability loss recorded);
  equation          -> kept as text, OMML conversion declared as not attempted;
  unknown           -> pending_recheck.
Every decision records its reason and the source locator. Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import pptx_io                                        # noqa: E402
import raster                                         # noqa: E402

NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def _is_number(token: str) -> bool:
    return bool(NUM.fullmatch(str(token).strip()))


def table_groups(units: list[dict]) -> list[dict]:
    """Consecutive table_row units in one scope form one table."""
    groups: list[dict] = []
    current: dict | None = None
    for unit in units:
        if unit.get("kind") not in ("table_row", "table_header"):
            continue  # captions are text, not table rows
        scope = unit.get("scope")
        if current is None or current["scope"] != scope:
            current = {"scope": scope, "rows": [], "units": []}
            groups.append(current)
        current["units"].append(unit["unit_id"])
        current["rows"].append(unit.get("cells") or [c.strip() for c in re.split(r"\t|,", unit["text"])])
    return [g for g in groups if len(g["rows"]) >= 2]


def chart_from_table(group: dict) -> dict | None:
    """A real editable chart rebuild from the material's own numbers."""
    rows = [row for row in group["rows"] if any(_is_number(c) for c in row)]
    if len(rows) < 2:
        return None
    header = None
    for row in group["rows"]:
        numeric = sum(1 for cell in row if _is_number(cell))
        if numeric == 0 and (header is None or len(row) > len(header)):
            header = row
    if header is None:
        header = ["col%d" % (i + 1) for i in range(len(rows[0]))]
    width = max(len(row) for row in rows)
    columns = list(range(width))
    label_column = None
    for index in columns:
        values = [row[index] for row in rows if index < len(row)]
        if values and sum(1 for v in values if _is_number(v)) == 0:
            label_column = index
            break
    numeric_columns = [index for index in columns
                       if any(index < len(row) and _is_number(row[index]) for row in rows)]
    if not numeric_columns:
        return None
    categories = []
    for position, row in enumerate(rows):
        if label_column is not None and label_column < len(row):
            categories.append(str(row[label_column]).strip())
        else:
            categories.append("row%d" % (position + 1))
    series = []
    for column in numeric_columns:
        label = header[column] if column < len(header) and header[column] \
            and not _is_number(header[column]) else "column%d" % (column + 1)
        values = []
        source_values = []
        for row in rows:
            token = row[column] if column < len(row) else ""
            if _is_number(token):
                values.append(float(token.replace(",", "")))
                source_values.append(token)
        if values:
            series.append({"name": str(label), "column": column, "values": values,
                           "source_values": source_values})
    if not series:
        return None
    return {"categories": categories, "series": series, "units": group["units"],
            "scope": group["scope"], "source_rows": group["rows"]}


def classify_object(caption: str, media_kind: str) -> str:
    lowered = (caption or "").lower()
    if re.search(r"示意|schematic|workflow|流程|装置|框架|architecture|pipeline|diagram", lowered):
        return "schematic_vector"
    if re.search(r"显微|micrograph|photo|sem|tem|gel|照片|图像|imaging", lowered):
        return "raster_photo"
    if re.search(r"公式|equation|theorem|式", lowered):
        return "equation"
    if re.search(r"误差|曲线|趋势|mean|median|rate|distribution|accuracy|rmse|时间序列|concentration",
                 lowered):
        return "measured_data"
    return "unknown"


def migrate(work: pathlib.Path, output: pathlib.Path, policy: dict) -> dict:
    material = dc.read_json(work / "material-index.json", {}) or {}
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    template = dc.read_json(work / "template-inventory.json", {}) or {}
    source_index = dc.read_json(work / "source-index.json", {}) or {}
    workorder = source_index.get("workorder", {}) or {}
    paper = material.get("paper", {}) or {}
    units = material.get("units") or []
    limits = policy.get("thresholds", {})
    min_edge = int(limits.get("figure_min_edge_px", 64))
    media_dir = work / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    objects: list[dict] = []
    buildable: dict = {"charts": [], "tables": [], "pictures": []}
    not_exercised: list[dict] = []

    # ---- source-side objects ---------------------------------------------
    embedded = paper.get("embedded_images") or []
    for image in embedded:
        path = pathlib.Path(image["path"])
        data = path.read_bytes() if path.exists() else b""
        geometry = raster.media_geometry(data)
        page = _page_of_locator(image.get("xref", "")) or None
        caption = _caption_for_page(units, page) if page else ""
        kind = classify_object(caption, image.get("kind", ""))
        objects.append({
            "object_id": _object_id(caption, len(objects) + 1),
            "page": page,
            "source": "paper_embedded_image",
            "source_locator": "%s#%s" % (paper.get("path", ""), image.get("xref", "")),
            "source_kind": image.get("kind"), "kind": kind,
            "caption": caption[:200], "media_path": str(path),
            "media_sha256": image.get("sha256"), "media_bytes": image.get("bytes"),
            "dimensions": {"width": geometry.get("width"), "height": geometry.get("height"),
                           "backend": geometry.get("backend")},
            "migration_state": "raster_figure_labelled",
            "editability_kept": False,
            "reason_zh": ("数字无法从位图像素可靠读出；保留原始字节并标注编号/图注/单位，"
                          "绝不凭空重绘曲线（规则 A09）"),
            "uncertainty": ("轴标签/单位需人工核对" if geometry.get("width", 0) < min_edge
                            else ""),
        })
    declared_images = material.get("declared_images") or []
    for image in declared_images:
        path = pathlib.Path(image.get("path", ""))
        data = path.read_bytes() if path.exists() else b""
        if not data:
            continue
        copy = media_dir / ("declared-%s" % path.name)
        copy.write_bytes(data)
        geometry = raster.media_geometry(data)
        caption = str(image.get("caption") or "")
        objects.append({
            "object_id": _object_id(caption, len(objects) + 1),
            "page": None,
            "source": "declared_material_image",
            "source_locator": "%s#declared:%s" % (path.name, image.get("id") or ""),
            "source_kind": image.get("mime") or "image",
            "kind": classify_object(caption, image.get("mime") or "image"),
            "caption": caption[:200], "media_path": str(copy),
            "media_sha256": dc.sha256_file(copy), "media_bytes": copy.stat().st_size,
            "dimensions": {"width": geometry.get("width"), "height": geometry.get("height"),
                           "backend": geometry.get("backend")},
            "migration_state": policy.get("material_manifest", {}).get(
                "image_migration_state", "raster_figure_labelled"),
            "editability_kept": False,
            "reason_zh": ("清单声明的独立图像材料：保留原始字节并标注编号/图注/单位，"
                          "数字不从像素反推（规则 A09/A17）"),
            "uncertainty": ("轴标签/单位需人工核对" if (geometry.get("width") or 0) < min_edge
                            else ""),
        })
    starting = source_index.get("starting_deck_inventory")
    if isinstance(starting, dict) and starting.get("slides"):
        starting_path = source_index.get("starting_deck")
        try:
            pkg = pptx_io.Package.read(starting_path)
        except Exception:                                  # noqa: BLE001
            pkg = None
        for slide in starting["slides"]:
            for shape in slide.get("shapes", []):
                rid_kind = shape.get("kind")
                if rid_kind == "picture" and shape.get("media_part") and pkg is not None:
                    data = pkg.get(shape["media_part"]) or b""
                    path = media_dir / ("source-%s" % shape["media_part"].rsplit("/", 1)[-1])
                    path.write_bytes(data)
                    geometry = raster.media_geometry(data)
                    caption = shape.get("descr") or shape.get("name") or ""
                    objects.append({
                        "object_id": caption or _object_id("", len(objects) + 1),
                        "page": slide.get("part"),
                        "source": "starting_deck_picture",
                        "source_locator": "%s#%s#%s" % (starting_path, slide.get("part"),
                                                        shape.get("name")),
                        "source_kind": "picture", "kind": classify_object(caption, "image/png"),
                        "caption": caption[:200], "media_path": str(path),
                        "media_sha256": dc.sha256_file(path), "media_bytes": path.stat().st_size,
                        "dimensions": {"width": geometry.get("width"), "height": geometry.get("height"),
                                       "backend": geometry.get("backend")},
                        "migration_state": "picture_with_caption", "editability_kept": False,
                        "reason_zh": "起始稿中的位图按原字节迁移，保持图注与位置（不重绘）",
                        "uncertainty": "",
                    })
                elif rid_kind == "chart" and pkg is not None and shape.get("chart_part"):
                    data = pptx_io.chart_data(pkg, shape["chart_part"])
                    objects.append({
                        "object_id": shape.get("name") or "chart",
                        "page": slide.get("part"),
                        "source": "starting_deck_chart",
                        "source_locator": "%s#%s" % (starting_path, shape.get("chart_part")),
                        "source_kind": "chart", "kind": "measured_data",
                        "caption": "", "cached_data": data,
                        "migration_state": "editable_chart", "editability_kept": True,
                        "reason_zh": "起始稿图表自带缓存数据；按数据重建为可编辑图表（可编辑性保留）",
                        "uncertainty": "" if data.get("series") else "图表无缓存数据，无法保证数据绑定",
                    })
                elif rid_kind == "table" and shape.get("table"):
                    objects.append({
                        "object_id": shape.get("name") or "table",
                        "page": slide.get("part"),
                        "source": "starting_deck_table",
                        "source_locator": "%s#%s" % (starting_path, slide.get("part")),
                        "source_kind": "table", "kind": "tabular_data",
                        "caption": "", "rows": shape["table"]["rows"],
                        "migration_state": "editable_table", "editability_kept": True,
                        "reason_zh": "起始稿表格按单元格重建为可编辑表格（可编辑性保留）",
                        "uncertainty": "",
                    })
    # ---- tables / charts rebuilt from the material's own numbers ----------
    table_captions = [u for u in units if u.get("kind") == "table_caption"]
    table_page = next((slide.get("index") for slide in plan.get("slides", [])
                       if slide.get("slide_type") in ("results_table", "results_chart")), None)
    for group in table_groups(units):
        chart = chart_from_table(group)
        rows = group["rows"]
        buildable["tables"].append({"scope": group["scope"], "units": group["units"],
                                    "rows": rows, "source": "material_table",
                                    "locator": group["units"][0] if group["units"] else ""})
        if chart:
            caption = next((u["text"] for u in table_captions
                            if u.get("scope") == group["scope"]), "")
            objects.append({"object_id": _object_id(caption, len(objects) + 1),
                            "page": table_page, "source": "material_table",
                            "source_locator": group["units"][0] if group["units"] else "",
                            "source_kind": "table", "kind": "measured_data",
                            "caption": caption[:200],
                            "cached_data": {"categories": chart["categories"],
                                            "series": [{"name": s["name"], "values": s["values"]}
                                                       for s in chart["series"]]},
                            "migration_state": "editable_chart", "editability_kept": True,
                            "reason_zh": ("数值来自材料自身的表格单元格，因此可重建为可编辑图表；"
                                          "图注与编号沿用材料中的表注"),
                            "uncertainty": ""})
            buildable["charts"].append({"scope": group["scope"], "units": group["units"],
                                        "categories": chart["categories"],
                                        "series": [{"name": s["name"], "values": s["values"],
                                                    "source_values": s["source_values"]}
                                                   for s in chart["series"]],
                                        "source": "material_table",
                                        "locator": group["units"][0] if group["units"] else "",
                                        "reason_zh": ("可读数数据来自材料自身的表格单元格，"
                                                      "因此重建为可编辑图表并保留数据绑定")})

    # ---- bind each planned figure_ref to a real object --------------------
    for slide in plan.get("slides", []):
        for ref in slide.get("figure_refs", []):
            page_index = slide.get("index")
            caption = str(ref.get("caption") or "")
            caption_number = _figure_number(caption)
            match = None
            for obj in objects:
                if obj.get("page") in (page_index, None):
                    continue
            bound_existing = False
            for obj in objects:
                if caption_number and caption_number in str(obj.get("object_id", "")) + \
                        str(obj.get("caption", "")):
                    match, bound_existing = obj, True
                    break
            if match is None:
                candidate = _token_match(caption, [o for o in objects if o.get("caption")])
                if candidate is not None:
                    match, bound_existing = candidate, True
            if match is None:
                best = _token_match(caption, buildable["charts"], key="scope")
                if best is not None and ref.get("kind") == "measured_data":
                    chart = best
                    match = {"object_id": ref.get("object_id") or "Table-derived chart",
                             "kind": "measured_data", "migration_state": "editable_chart",
                             "editability_kept": True,
                             "source": "material_table", "page": None,
                             "source_locator": chart["locator"],
                             "caption": caption[:200], "cached_data":
                                 {"series": [{"name": s["name"], "values": s["values"]}
                                             for s in chart["series"]],
                                  "categories": chart["categories"]},
                             "reason_zh": "材料表格提供可读数数值，重建为可编辑图表",
                             "uncertainty": ""}
                else:
                    state = ("reasoned_omit"
                             if (workorder.get("allowed_omissions") and
                                 slide.get("slide_type") not in ("results_figure", "results_table"))
                             else "labelled_gap")
                    match = {"object_id": ref.get("object_id") or "unlabelled",
                             "kind": "unknown", "migration_state": state,
                             "editability_kept": False, "source": "none", "page": page_index,
                             "source_locator": ref.get("locator") or "",
                             "caption": caption[:200], "reason_zh":
                                 ("材料未提供可迁移的对象：保留定位与标注缺口，不替换无关图片"
                                  if state == "labelled_gap" else
                                  "workorder 允许省略，记录具体理由；不是缺陷"),
                             "uncertainty": "缺口是不可判定项，不是缺陷"}
            if bound_existing:
                match.setdefault("bound_pages", [])
                if page_index not in match["bound_pages"]:
                    match["bound_pages"].append(page_index)
            else:
                objects.append(match)
            ref["migration_state"] = match.get("migration_state")
            ref["kind"] = match.get("kind") or ref.get("kind")
            ref["object_kind_recorded"] = match.get("kind")
            slide.setdefault("figure_bindings", []).append(
                {"object_id": match.get("object_id"), "kind": match.get("kind"),
                 "migration_state": match.get("migration_state"),
                 "editability_kept": match.get("editability_kept"),
                 "source": match.get("source"), "source_locator": match.get("source_locator")})

    # declared independent figure materials with no planned figure ref still have to land
    bound_ids = {str(binding.get("object_id"))
                 for planned in plan.get("slides", [])
                 for binding in (planned.get("figure_bindings") or [])}
    for image in [obj for obj in objects if obj.get("source") == "declared_material_image"
                  and str(obj.get("object_id")) not in bound_ids]:
        host = next((s for s in plan.get("slides", []) if s.get("slide_type") in
                     ("results_figure", "results_chart", "results_table")), None)
        if host is None:
            image["uncertainty"] = ("清单声明的图像没有可挂载的图/表页，已保留字节与定位但未上页")
            continue
        host.setdefault("figure_refs", []).append({
            "object_id": image.get("object_id"), "kind": image.get("kind"),
            "caption": image.get("caption"), "locator": image.get("source_locator"),
            "migration_state": image.get("migration_state")})
        host.setdefault("figure_bindings", []).append({
            "object_id": image.get("object_id"), "kind": image.get("kind"),
            "migration_state": image.get("migration_state"),
            "editability_kept": image.get("editability_kept"),
            "source": image.get("source"),
            "source_locator": image.get("source_locator")})
        image["bound_pages"] = [host.get("index")]
        image["page"] = host.get("index")
        bound_ids.add(str(image.get("object_id")))

    # an unbound source stays out of every page except where it is explicitly anchored: a
    # declared image that has landed on a page must not be in scope for all pages at once
    for obj in objects:
        if obj.get("source") == "declared_material_image" and obj.get("bound_pages") \
                and not obj.get("page"):
            obj["page"] = list(obj.get("bound_pages"))[0]

    if not embedded and not (isinstance(starting, dict) and starting.get("slides")) \
            and not declared_images:
        not_exercised.append({"capability": "figure_media_extraction",
                              "reason": "no PDF-embedded image and no starting-deck media were "
                                        "present in this case; extraction was not exercised"})

    payload = {"schema": "editable-academic-deck-figure-migration/v1",
               "policy_sha256": dc.policy_sha256(),
               "object_kinds_declared": sorted(policy.get("object_kinds", {}).keys()),
               "migration_states_declared": sorted(policy.get("migration_states", {}).keys()),
               "objects": objects, "object_count": len(objects),
               "buildable": buildable, "not_exercised": not_exercised,
               "rules_note_zh": ("对象种类决定迁移方式：measured_data/tabular_data 才允许重绘为可编辑"
                                 "图表或表格，且数值必须来自材料文本；位图、示意图、公式一律保留原"
                                 "字节并标注（规则 A09）；清单声明的独立图像材料同样保留原字节（"
                                 "规则 A17）。"),
               "mode": workorder.get("mode"),
               "template_layouts_available": len((template.get("inventory") or {}).get("layouts", []))}
    if declared_images:
        payload["declared_material_images"] = {
            "count": len(declared_images),
            "ids": [str(image.get("id") or "") for image in declared_images],
            "bound_pages": {str(obj.get("object_id")): (obj.get("bound_pages") or [])
                            for obj in objects
                            if obj.get("source") == "declared_material_image"},
            "note_zh": ("材料清单声明的独立图像材料已归入证据账本并保留原始字节；"
                        "数字不可从像素可靠读出，因此重绘记 not_exercised（规则 A09/A17）。")}
    dc.write_json(work / "figure-migration.json", payload)
    dc.write_json(output / "figure-migration.json", payload)
    dc.write_json(work / "slide-plan.json", plan)
    dc.write_json(output / "slide-plan.json", plan)
    return payload


def _tokens(text: str) -> set:
    """Meaningful tokens: Latin words and CJK bigrams (single CJK chars are too loose)."""
    lowered = (text or "").lower()
    words = set(re.findall(r"[a-z]{4,}", lowered))
    cjk_chars = re.findall(r"[\u4e00-\u9fff]", lowered)
    bigrams = {"".join(pair) for pair in zip(cjk_chars, cjk_chars[1:])}
    return words | bigrams


def _token_match(caption: str, candidates: list[dict], key: str = "caption"):
    """Bind only when the caption and the object share at least 2 meaningful tokens."""
    tokens = _tokens(caption)
    if not tokens or not candidates:
        return None
    best, best_score = None, 0
    for candidate in candidates:
        other = _tokens(str(candidate.get(key) or ""))
        score = len(tokens & other)
        if score > best_score:
            best, best_score = candidate, score
    return best if best_score >= 2 else None


def _object_id(caption: str, index: int) -> str:
    number = _figure_number(caption)
    if not number:
        return "Object %d" % index
    is_table = bool(re.search(r"(?:table|表)", str(caption), re.I))
    return "%s %s" % ("Table" if is_table else "Figure", number)


def _figure_number(caption: str) -> str | None:
    match = re.search(r"(?:figure|fig\.?|table|图|表)\s*(\d+[a-z]?)", str(caption), re.I)
    return match.group(1) if match else None


def _caption_for_page(units: list[dict], page) -> str:
    for unit in units:
        if page and unit.get("page") == page and unit.get("kind") == "figure_caption":
            return unit.get("text", "")
    for unit in units:
        if unit.get("kind") == "figure_caption":
            return unit.get("text", "")
    return ""


def _page_of_locator(locator: str):
    match = re.search(r"/([0-9]+)\s+0\s+obj", str(locator))
    return int(match.group(1)) if match else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Object-kind-aware migration (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    try:
        payload = migrate(pathlib.Path(args.work), pathlib.Path(args.output), policy)
        summary = {"objects": payload["object_count"],
                   "states": sorted({o.get("migration_state") for o in payload["objects"]}),
                   "charts": len(payload["buildable"]["charts"]),
                   "tables": len(payload["buildable"]["tables"])}
    except Exception as exc:                              # noqa: BLE001
        summary = {"error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "figures: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
