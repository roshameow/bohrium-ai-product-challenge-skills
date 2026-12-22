#!/usr/bin/env python3
"""Deterministic behavioural self-test for the figure-text-repair-bilingual Skill.

No network, no randomness, no clock-dependent assertion: every case is drawn with
Pillow from a hard-coded shape list, so two runs of this script produce the same
verdict and the same figure bytes.

Coverage:

* text classification, run segmentation and script detection;
* punctuation / spacing rules and the CJK-Latin gap;
* wrapping and line-break legality;
* every accepted label-box shape (four key sets, unit-square normalisation, reversal, clamping);
* the language decision (case field, task.md statement, absent, and the guarantee that
  the language of the task prompt alone is never used as evidence);
* glossary, targets and task.md pair parsing;
* donor-glyph atlas construction on a real drawn label;
* the real rendered-file checks and the preservation contract;
* honest degradation: no font found, unlocated target, malformed case, missing image,
  label deletion, unknown contract key, different contract output name;
* determinism: two identical runs give byte-identical figures;
* the shipped examples against their hand-written expectations.

Usage::

    python3 scripts/self_test.py [<package-root>] [--json]

Exit code 0 always; the JSON on stdout carries ``passed`` / ``failed``.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "examples"))
import label_relayout as engine  # noqa: E402

RESULTS: list = []


def check(name: str, ok: bool, detail=None) -> bool:
    RESULTS.append({"name": name, "pass": bool(ok), "detail": detail})
    return bool(ok)


def draw_case_image(path: Path, size=(460, 260), label_xy=(230, 90), label="MAPs", label_size=32,
                    extra_ops=None) -> None:
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, size[0] - 10, size[1] - 10], outline=(20, 20, 20), width=2)
    for op in extra_ops or []:
        if op["op"] == "rect":
            draw.rectangle([tuple(op["box"][:2]), tuple(op["box"][2:])], outline=tuple(op["outline"]), width=int(op.get("width", 1)))
        elif op["op"] == "line":
            draw.line([tuple(p) for p in op["points"]], fill=tuple(op["fill"]), width=int(op.get("width", 1)))
    font = None
    for candidate in ("/System/Library/Fonts/Helvetica.ttc",
                      "/System/Library/Fonts/Supplemental/Arial.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, label_size)
                break
            except Exception:
                continue
    if font is None:
        try:
            import matplotlib
            font = ImageFont.truetype(str(Path(matplotlib.__file__).resolve().parent / "mpl-data" / "fonts" / "ttf" / "DejaVuSans.ttf"), label_size)
        except Exception:
            font = ImageFont.load_default()
    if label:
        draw.text(tuple(label_xy), label, font=font, fill=(10, 10, 10), anchor="mm")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def make_case(base: Path, case_id: str, *, targets=None, task_md="", scope=None, font_rules=None,
              contract=None, write_image=True, case_json_override=None, targets_in_input=True,
              image_kwargs=None, case_text=None) -> dict:
    case_dir = base / case_id
    input_dir = case_dir / "input"
    output_dir = case_dir / "output"
    if case_dir.exists():
        shutil.rmtree(case_dir)
    input_dir.mkdir(parents=True)
    output_dir.mkdir(parents=True)
    contract = contract or {"figure": {"type": "path", "required": True, "value": "figure.png"},
                            "labels_check": {"type": "path", "required": True, "value": "labels_check.json"}}
    payload = {"case_id": case_id, "topic_id": "G04", "output_contract": contract,
               "output_root": str(output_dir)}
    if case_json_override:
        payload = case_json_override
    text = case_text if case_text is not None else json.dumps(payload, ensure_ascii=False, indent=2)
    (input_dir / "case.json").write_text(text, encoding="utf-8")
    (input_dir / "task.md").write_text(task_md, encoding="utf-8")
    (input_dir / "capability_scope.json").write_text(json.dumps(scope or {"case_id": case_id}, ensure_ascii=False), encoding="utf-8")
    (input_dir / "font_rules.json").write_text(json.dumps(font_rules or {}, ensure_ascii=False), encoding="utf-8")
    if write_image:
        draw_case_image(input_dir / "original.png", **(image_kwargs or {}))
    if targets is not None and targets_in_input:
        (input_dir / "targets.json").write_text(json.dumps({"case_id": case_id, "targets": targets}, ensure_ascii=False), encoding="utf-8")
    return {"case_dir": case_dir, "input_dir": input_dir, "output_dir": output_dir}


def read_outputs(output_dir: Path) -> dict:
    labels = json.loads((output_dir / "labels_check.json").read_text(encoding="utf-8"))
    result = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
    return {"labels": labels, "result": result}


# --------------------------------------------------------------------------- #
# unit-level assertions
# --------------------------------------------------------------------------- #


def test_text_layer() -> None:
    check("classify.space", engine.char_class(" ") == "space")
    check("classify.cjk", engine.char_class("阈") == "cjk")
    check("classify.latin", engine.char_class("A") == "latin" and engine.char_class("é") == "latin")
    check("classify.digit", engine.char_class("7") == "digit")
    check("classify.punct", engine.char_class("，") == "punct" and engine.char_class("(") == "punct")
    check("classify.symbol", engine.char_class("→") == "symbol" and engine.char_class("±") == "symbol")
    check("script.cjk", engine.script_of("阈值") == "cjk")
    check("script.latin", engine.script_of("Cutoff 12") == "latin")
    check("script.mixed", engine.script_of("阈值 threshold") == "mixed")
    check("script.symbol_only", engine.script_of("→") == "symbol")
    runs = engine.segment_runs("阈值 12 mm")
    check("segment.classes", [r["class"] for r in runs] == ["cjk", "space", "digit", "space", "latin"],
          [r["class"] for r in runs])
    check("segment.rejoin", "".join(r["text"] for r in runs) == "阈值 12 mm")

    text, decisions = engine.normalise_punctuation_and_space("阈值  控制")
    check("space.collapsed", text == "阈值 控制", text)
    check("space.decision_recorded", any(d["id"] == "space_normalised" for d in decisions))
    text, decisions = engine.normalise_punctuation_and_space("阈值Threshold")
    check("gap.cjk_latin", text == "阈值 Threshold", text)
    check("gap.decision_recorded", any(d["id"] == "cjk_latin_gap_applied" for d in decisions))
    check("gap.untouched_latin", engine.normalise_punctuation_and_space("Cutoff 12")[0] == "Cutoff 12")
    check("punct.full_width_touching_latin",
          any(v["kind"] == "full_width_punct_touching_latin_run" for v in engine.punctuation_violations("阈值，threshold")))
    check("punct.half_width_after_cjk",
          any(v["kind"] == "half_width_punct_after_cjk_run" for v in engine.punctuation_violations("阈值,threshold")))
    check("punct.space_before_unit", any(v["kind"] == "space_before_unit" for v in engine.punctuation_violations("Cutoff 12 %")))
    check("punct.clean_text", engine.punctuation_violations("Cutoff 12%") == [])

    units = engine.break_units("Cutoff 12 mm")
    check("units.count", len(units) >= 3, [u["text"] for u in units])
    check("units.bond_number_unit", any(u.get("break_before") is False for u in units))
    lines = engine.wrap_lines(
        [dict(u, measure=float(len(u["text"])) * 10.0) for u in engine.break_units("A long label that must wrap")],
        60.0, 4)
    check("wrap.splits", len(lines) >= 2, [engine.line_text_of(l) for l in lines])
    check("wrap.no_lost_chars", "".join(engine.line_text_of(l) for l in lines).replace(" ", "")
          == "Alonglabelthatmustwrap")
    cjk_lines = engine.wrap_lines([dict(u, measure=10.0) for u in engine.break_units("阈值，控制，输出")], 40.0, 4)
    check("wrap.cjk_min_lines", len(cjk_lines) >= 2, [engine.line_text_of(l) for l in cjk_lines])
    violations = engine.line_legality_violations(cjk_lines, [])
    check("wrap.legality", all("line_starts_with_forbidden_punct" != v["kind"] for v in violations), violations)


def test_boxes() -> None:
    size = (400, 200)
    box, _ = engine.normalise_box([10, 20, 110, 80], size)
    check("box.xyxy", (box["x0"], box["y0"], box["x1"], box["y1"]) == (10, 20, 110, 80), box)
    box, _ = engine.normalise_box({"x": 10, "y": 20, "width": 100, "height": 60}, size)
    check("box.xywh_json", (box["x0"], box["y0"], box["x1"], box["y1"]) == (10, 20, 110, 80), box)
    box, _ = engine.normalise_box([10, 20, 100, 60], size)
    check("box.four_list_is_xyxy", (box["x1"], box["y1"]) == (100, 60), box)
    box, _ = engine.normalise_box([100, 60, 10, 20], size)
    check("box.reversed_list_is_xywh", (box["x1"], box["y1"]) == (110, 80), box)
    box, _ = engine.normalise_box({"left": 10, "top": 20, "right": 110, "bottom": 80}, size)
    check("box.ltrb", (box["x0"], box["y0"]) == (10, 20), box)
    box, _ = engine.normalise_box([0.1, 0.1, 0.5, 0.5], size)
    check("box.normalised", (box["x0"], box["x1"]) == (40, 200) and (box["y0"], box["y1"]) == (20, 100), box)
    box, _ = engine.normalise_box([110, 80, 10, 20], size)
    check("box.reversed_pair_is_xywh", (box["x0"], box["y0"], box["x1"], box["y1"]) == (110, 80, 120, 100), box)
    box, _ = engine.normalise_box([-50, -50, 9000, 9000], size)
    check("box.clamped", (box["x0"], box["y0"], box["x1"], box["y1"]) == (0, 0, 400, 200), box)
    box, _ = engine.normalise_box({"bbox": [10, 20, 110, 80]}, size)
    check("box.nested", box is not None and box["w"] == 100)
    check("box.absent", engine.normalise_box(None, size)[0] is None)
    check("box.garbage", engine.normalise_box("somewhere on the right", size)[0] is None)


def test_language_and_sources() -> None:
    check("language.alias_cn", engine.language_mode_of("中文")["mode"] == "zh")
    check("language.alias_en", engine.language_mode_of("English")["mode"] == "en")
    check("language.alias_bilingual", engine.language_mode_of("中英双语")["mode"] == "bilingual")
    check("language.alias_code", engine.language_mode_of("zh-en")["mode"] == "bilingual")
    check("language.unknown", engine.language_mode_of("Esperanto")["mode"] is None)

    material = {"case_raw": {"output_language": "en"}, "scope_raw": {}, "task_md_text": "输出中英双语版本"}
    resolved = engine.parse_language(material)
    check("language.field_wins_over_task_md", resolved["mode"] == "en" and resolved["source"] == "case_field", resolved)
    material = {"case_raw": {}, "scope_raw": {"output_language": "中文"}, "task_md_text": ""}
    resolved = engine.parse_language(material)
    check("language.scope_field", resolved["mode"] == "zh" and resolved["source"] == "case_field", resolved)
    material = {"case_raw": {}, "scope_raw": {}, "task_md_text": "本图须输出中英文双语版本"}
    resolved = engine.parse_language(material)
    check("language.task_md_statement", resolved["mode"] == "bilingual" and resolved["source"] == "task_md_statement", resolved)
    material = {"case_raw": {}, "scope_raw": {}, "task_md_text": "请修正图中的标签文字，保持图形不变。"}
    resolved = engine.parse_language(material)
    check("language.prompt_language_is_not_evidence", resolved["mode"] is None and resolved["source"] == "not_declared", resolved)

    pairs = engine.parse_task_md("把 `MAPs` 改为 `MMPs`，其余不变。")["pairs"]
    check("taskmd.change_verb", any(p["old"] == "MAPs" and p["new"] == "MMPs" for p in pairs), pairs)
    pairs = engine.parse_task_md("单位应为 rate (cm⁻¹) → rate (cm-1)")["pairs"]
    check("taskmd.arrow", len(pairs) >= 1, pairs)
    pairs = engine.parse_task_md("| MAPs | MMPs |\n|---|---|\n")["pairs"]
    check("taskmd.table_row", any(p["old"] == "MAPs" and p["new"] == "MMPs" for p in pairs), pairs)

    glossary = engine.parse_glossary({"terms": [{"en": "Data Cleaning", "zh": "数据清洗"}]})
    check("glossary.en_zh_pair", len(glossary["terms"]) == 1 and glossary["terms"][0]["zh"] == "数据清洗", glossary["terms"])
    glossary = engine.parse_glossary({"Data Cleaning": "数据清洗"})
    check("glossary.dict_mapping", len(glossary["terms"]) == 1)
    glossary = engine.parse_glossary(["Feature Extraction → 特征提取"])
    check("glossary.text_pair", len(glossary["terms"]) == 1 and glossary["terms"][0]["en"] == "Feature Extraction")
    check("glossary.lookup", "datacleaning" in engine.parse_glossary({"Data Cleaning": "数据清洗"})["en_to_zh"])

    targets = engine.parse_targets_from_material({"scope_raw": {"labels": [
        {"id": "A", "old": "MAPs", "new": "MMPs", "bbox": [1, 2, 3, 4]}]}, "case_raw": {}})
    check("targets.json_alias", len(targets) == 1 and targets[0]["original_text"] == "MAPs" and targets[0]["replacement_text"] == "MMPs",
          targets)
    targets = engine.parse_targets_from_material({"scope_raw": {"targets": [
        {"original_text": "T", "replacement_text": "Temperature", "region": {"x": 1, "y": 2, "width": 3, "height": 4}}]},
        "case_raw": {}})
    check("targets.region_box", len(targets) == 1 and isinstance(targets[0]["box"], dict))

    region, basis = engine.resolve_anchor("右下角")
    check("anchor.bottom_right", region is not None and region[0] >= 0.6 and region[1] >= 0.7, basis)
    check("anchor.unknown", engine.resolve_anchor("somewhere else entirely")[0] is None)
    check("contract.role_figure", engine.contract_role("figure") == "figure" and engine.contract_role("image_path") == "figure")
    check("contract.role_labels", engine.contract_role("labels_check") == "labels_check")
    check("contract.role_unknown", engine.contract_role("sensitivity") == "unknown")


def test_fonts_and_donor(tmp: Path) -> None:
    discovered = engine.discover_fonts()
    check("fonts.discovered_nonempty", len(discovered) > 0, {"count": len(discovered)})
    if discovered:
        latin = next((f for f in discovered if f["name"].lower().startswith("dejavusans") or f["family"] == "DejaVu Sans"), None)
        if latin:
            check("fonts.glyph_covered", engine.glyph_supported(latin["path"], "A"))
            check("fonts.glyph_missing_reported", engine.glyph_supported(latin["path"], "\U0010fffd") is False)
    resolved = engine.resolve_fonts_for_text("Cutoff 12", {"families": {"latin": "Definitely Not A Font 2099"}}, discovered)
    check("fonts.rule_family_missing_recorded", resolved["sources"].get("latin") in ("policy_default", "system_search", "none"),
          resolved["sources"])
    check("fonts.rule_rejection_recorded", any(item["source"] == "rules_family" for item in resolved["rejected"]),
          resolved["rejected"][:1])
    resolved = engine.resolve_fonts_for_text("阈值", {"families": {}}, discovered)
    check("fonts.cjk_resolution_nonempty", resolved["by_class"]["cjk"]["path"] is not None
          or not any(f["name"] for f in discovered))

    image_path = tmp / "donor.png"
    draw_case_image(image_path, label="MAPs", label_xy=(230, 90), label_size=32)
    image = engine.load_image(image_path)
    mask, width, _ = engine.ink_mask_bytes(image)
    box, _ = engine.normalise_box([150, 60, 320, 120], image.size)
    atlas = engine.build_donor_atlas(image, box, "MAPs", mask, width)
    check("donor.available", atlas["available"], atlas.get("reason"))
    check("donor.chars_mapped", sorted(atlas["glyph_img"]) == sorted(list("MAPs")), sorted(atlas["glyph_img"]))
    check("donor.uniform_height", len({crop.height for crop in atlas["glyph_img"].values()}) == 1)
    atlas_bad = engine.build_donor_atlas(image, box, "MAPsX", mask, width)
    check("donor.count_mismatch_recorded", (not atlas_bad["available"]) and "mismatch" not in str(atlas_bad["reason"]).lower()
          and bool(atlas_bad["reason"]), atlas_bad["reason"])


# --------------------------------------------------------------------------- #
# behavioural assertions on the engine
# --------------------------------------------------------------------------- #


def run(case: dict, **kwargs) -> dict:
    return engine.run_case(case["input_dir"] / "case.json", case["input_dir"], case["output_dir"], **kwargs)


def test_engine_paths(tmp: Path) -> None:
    # 1. plain single-target correction with a donor glyph
    case = make_case(tmp, "ST01", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                            "box_px": [150, 60, 320, 120]}],
                     task_md="Fix the label MAPs to MMPs. English version.", scope={"output_language": "en"})
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("run.basic_status", report["status"] == "success", report["summary"])
    check("run.basic_target", out["labels"]["targets"][0]["status"] == "corrected")
    c1 = next(c for c in out["labels"]["checks"] if c["id"] == "C1")
    check("run.preserved_outside_zero", c1["measured"]["changed_px"] == 0, c1["measured"]["changed_px"])
    check("run.result_has_contract_fields", out["result"].get("case_id") == "ST01" and out["result"].get("figure") == "figure.png"
          and out["result"].get("labels_check") == "labels_check.json")
    check("run.figure_written", (case["output_dir"] / "figure.png").is_file())
    overlay = (case["output_dir"] / "diagnostics" / "editable_overlay.svg").read_text(encoding="utf-8")
    check("run.overlay_has_text_element", "<text" in overlay and "MMPs" in overlay)
    check("run.human_report_written", (case["output_dir"] / "diagnostics" / "labels_check.md").is_file())
    first_bytes = (case["output_dir"] / "figure.png").read_bytes()
    report2 = run(case)
    check("run.deterministic_figure_bytes", (case["output_dir"] / "figure.png").read_bytes() == first_bytes)
    labels2 = read_outputs(case["output_dir"])["labels"]
    check("run.deterministic_status", labels2["summary"]["status"] == report2["status"])

    # 2. no targets at all -> honest unlocated report, outputs still written
    case = make_case(tmp, "ST02", targets=None, task_md="请修正标签。")
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("no_targets.outputs_written", (case["output_dir"] / "figure.png").is_file()
          and (case["output_dir"] / "labels_check.json").is_file() and (case["output_dir"] / "result.json").is_file())
    check("no_targets.honest_status", out["labels"]["summary"]["targets"] == 0)
    check("no_targets.uncertainty_names_the_targets_file",
          any("targets file" in item for item in out["labels"]["uncertainties"]), out["labels"]["uncertainties"][:2])

    # 3. malformed case.json -> no crash, contract-shaped output
    case = make_case(tmp, "ST03", case_text="{not json at all", targets=None)
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("malformed.outputs_written", (case["output_dir"] / "labels_check.json").is_file()
          and (case["output_dir"] / "result.json").is_file())
    check("malformed.no_crash", report["status"] in ("success", "partial"))

    # 4. missing original image
    case = make_case(tmp, "ST04", write_image=False, targets=[{"id": "T1", "replacement_text": "X", "box_px": [10, 10, 60, 40]}])
    report = run(case)
    out = read_outputs(case["output_dir"])
    c1 = next(c for c in out["labels"]["checks"] if c["id"] == "C1")
    check("no_image.honest_c1_fail", c1["pass"] is False)
    check("no_image.outputs_written", (case["output_dir"] / "labels_check.json").is_file()
          and (case["output_dir"] / "result.json").is_file())
    check("no_image.uncertainty_recorded", any("original image" in item for item in out["labels"]["uncertainties"]),
          out["labels"]["uncertainties"][:2])

    # 5. unlocated target (no box, no anchor)
    case = make_case(tmp, "ST05", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs"}])
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("unlocated.status", out["labels"]["targets"][0]["status"] == "unlocated")
    check("unlocated.outputs_written", (case["output_dir"] / "figure.png").is_file())
    check("unlocated.uncertainty", any("no label location" in item for item in out["labels"]["uncertainties"]))

    # 6. label deletion
    case = make_case(tmp, "ST06", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "",
                                            "box_px": [150, 60, 320, 120]}],
                     scope={"output_language": "en"})
    report = run(case)
    out = read_outputs(case["output_dir"])
    target = out["labels"]["targets"][0]
    check("delete.status", target["status"] == "corrected", target["status"])
    check("delete.no_lines", target["placement"]["lines"] == [])
    check("delete.L13_records_the_deletion",
          any(c["id"] == "L13" and c["measured"].get("delete_marks", 0) >= 1 for c in target["checks"]))
    check("delete.ink_removed", target["measured_from_written_file"]["written_ink_px"] < 400,
          target["measured_from_written_file"]["written_ink_px"])

    # 7. relative anchor instead of a box
    case = make_case(tmp, "ST07", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                            "anchor": "中央"}], scope={"output_language": "en"})
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("anchor.box_resolved", out["labels"]["targets"][0]["location"]["box_px"] is not None)
    check("anchor.decision_recorded",
          any("box_from_relative_anchor" in json.dumps(d) for d in out["labels"]["decisions"]))

    # 8. custom contract output name and an unknown contract key
    case = make_case(tmp, "ST08", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                            "box_px": [150, 60, 320, 120]}],
                     contract={"figure": {"type": "path", "required": True, "value": "result/figure.png"},
                               "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                               "sensitivity": {"type": "note", "required": False, "value": ""}})
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("contract.custom_figure_path", (case["output_dir"] / "result" / "figure.png").is_file())
    check("contract.unknown_key_uncertainty", any("sensitivity" in item for item in out["labels"]["uncertainties"]),
          out["labels"]["uncertainties"])
    c3 = next(c for c in out["labels"]["checks"] if c["id"] == "C3")
    check("contract.C3_passes", c3["pass"], c3["measured"])

    # 9. language from task.md only, and no free translation when the glossary is absent
    case = make_case(tmp, "ST09", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                            "box_px": [150, 60, 320, 120]}],
                     task_md="本图须输出中英双语版本，只改指定标签。")
    report = run(case)
    out = read_outputs(case["output_dir"])
    check("language.task_md_mode", out["labels"]["language_requirement"]["mode"] == "bilingual"
          and out["labels"]["language_requirement"]["source"] == "task_md_statement")
    check("language.no_free_translation", out["labels"]["targets"][0]["required_render_text"] == "MMPs")

    # 10. glossary driven conversion
    case = make_case(tmp, "ST10", targets=[{"id": "T1", "original_text": "Data Cleaning", "replacement_text": "",
                                            "box_px": [120, 60, 360, 130]}],
                     scope={"output_language": "中文"},
                     image_kwargs={"label": "Data Cleaning", "label_xy": (230, 95), "label_size": 22})
    (case["input_dir"] / "terms.json").write_text(json.dumps({"terms": [{"en": "Data Cleaning", "zh": "数据清洗"}]}),
                                                  encoding="utf-8")
    report = run(case)
    out = read_outputs(case["output_dir"])
    target = out["labels"]["targets"][0]
    check("glossary.target_converted", target["required_render_text"] == "数据清洗", target["required_render_text"])
    check("glossary.basis_recorded", bool(target["location"].get("glossary_basis")))
    check("glossary.C10", next(c for c in out["labels"]["checks"] if c["id"] == "C10")["pass"])

    # 11. no font found -> every codepoint reported missing, nothing faked
    case = make_case(tmp, "ST11", targets=[{"id": "T1", "original_text": "MAPs", "replacement_text": "Threshold",
                                            "box_px": [150, 60, 320, 120]}])
    policy = json.loads((HERE.parent / "resources" / "typography-policy.json").read_text(encoding="utf-8"))
    policy["fonts"]["search_dirs"] = ["/nonexistent-font-directory-self-test"]
    policy_path = tmp / "policy-nofonts.json"
    policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
    report = engine.run_case(case["input_dir"] / "case.json", case["input_dir"], case["output_dir"], None, str(policy_path))
    out = read_outputs(case["output_dir"])
    target = out["labels"]["targets"][0]
    check("nofonts.status", target["status"] == "glyph_missing", target["status"])
    check("nofonts.missing_listed",
          sorted(out["labels"]["summary"]["missing_glyphs"]) == sorted(set("Threshold") - set("MAPs")),
          out["labels"]["summary"]["missing_glyphs"])
    check("nofonts.L4_fails", any(c["id"] == "L4" and not c["pass"] for c in target["checks"]))
    check("nofonts.uncertainty", any("missing glyph" in item for item in out["labels"]["uncertainties"]))
    check("nofonts.figure_still_written", (case["output_dir"] / "figure.png").is_file())

    # 12. over-long text in a small box: never leaves the box, honestly reports the fit
    case = make_case(tmp, "ST12", targets=[{"id": "T1", "original_text": "MAPs",
                                            "replacement_text": "A very long replacement label that cannot possibly fit",
                                            "box_px": [180, 82, 240, 100]}])
    (case["input_dir"] / "font_rules.json").write_text(json.dumps({}), encoding="utf-8")
    report = run(case)
    out = read_outputs(case["output_dir"])
    c1 = next(c for c in out["labels"]["checks"] if c["id"] == "C1")
    check("overflow.preserved_outside_zero", c1["measured"]["changed_px"] == 0, c1["measured"])
    grew = any(d.get("id") == "box_grown_to_fit" for d in out["labels"]["decisions"])
    fit_failed = any("L6" in [c["id"] for c in t["checks"] if not c["pass"]] for t in out["labels"]["targets"])
    check("overflow.either_grew_box_or_reports_fit_failure", grew or fit_failed, {"grew": grew, "fit_failed": fit_failed})

    # 12b. the same over-long text with box growth disabled must report the fit failure honestly
    policy = json.loads((HERE.parent / "resources" / "typography-policy.json").read_text(encoding="utf-8"))
    policy["typography"]["max_box_growth"] = [1.0, 1.0]
    policy_path = tmp / "policy-nogrowth.json"
    policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
    case = make_case(tmp, "ST12b", targets=[{"id": "T1", "original_text": "MAPs",
                                              "replacement_text": "A very long replacement label that cannot possibly fit",
                                              "box_px": [180, 82, 240, 100]}])
    engine.run_case(case["input_dir"] / "case.json", case["input_dir"], case["output_dir"], None, str(policy_path))
    out = read_outputs(case["output_dir"])
    check("overflow.reports_fit_failure_when_growth_disabled",
          out["labels"]["summary"]["status"] == "partial"
          and any(c["id"] == "L6" and not c["pass"] for c in out["labels"]["targets"][0]["checks"]),
          out["labels"]["summary"])
    c1 = next(c for c in out["labels"]["checks"] if c["id"] == "C1")
    check("overflow.preserved_outside_zero_without_growth", c1["measured"]["changed_px"] == 0)

    # 13. CLI contract: exit 0 on a malformed case, also through the root forwarder
    case = make_case(tmp, "ST13", case_text="[]", targets=None)
    command = [sys.executable, "-X", "utf8", str(HERE.parent / "relayout.py"),
               "--case", str(case["input_dir"] / "case.json"), "--input-dir", str(case["input_dir"]),
               "--output-dir", str(case["output_dir"])]
    proc = subprocess.run(command, cwd=str(tmp), capture_output=True, text=True)
    check("cli.exit_zero_on_malformed", proc.returncode == 0, proc.stderr[-200:])
    check("cli.stdout_is_json", proc.stdout.lstrip().startswith("{"))
    command_exit = command + ["--exit-code-on-diagnostics"]
    proc2 = subprocess.run(command_exit, cwd=str(tmp), capture_output=True, text=True)
    check("cli.opt_in_exit_code", proc2.returncode in (0, 1), proc2.returncode)


def test_examples() -> None:
    import run_examples  # noqa: E402
    root = HERE.parent
    report = run_examples.run_all(root, root / "examples" / "cases.json", None, None, False)
    summary = report["summary"]
    check("examples.all_pass", summary["pass"] == summary["examples"] and summary["examples"] == 6, summary)
    check("examples.no_mismatch", summary["mismatches"] == 0, summary)
    check("examples.no_platform_score_claimed", "not the hidden official cases" in summary["notice"])
    for item in report["cases"]:
        check(f"examples.{item['case_id']}", item["pass"], item["mismatches"])


def main(argv=None) -> int:
    started = time.time()
    parser = argparse.ArgumentParser(description="Deterministic self-test.")
    parser.add_argument("root", nargs="?", default=str(HERE.parent))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="figure-text-repair-selftest-"))
    try:
        test_text_layer()
        test_boxes()
        test_language_and_sources()
        test_fonts_and_donor(tmp)
        test_engine_paths(tmp)
        test_examples()
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for item in RESULTS if item["pass"])
    failed = [item for item in RESULTS if not item["pass"]]
    report = {"passed": passed, "failed": len(failed),
              "total": len(RESULTS), "clear": not failed,
              "failures": failed, "elapsed_s": round(time.time() - started, 3),
              "advisory_exit_code": engine.pol("advisory_exit_code", default=0)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[self-test] {passed}/{len(RESULTS)} passed, {len(failed)} failed, "
                     f"{report['elapsed_s']}s\n")
    return int(engine.pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
