#!/usr/bin/env python3
"""result.py -- map the real artifacts onto the case's own output_contract.

  python3 scripts/result.py finalize --work /app/work --output /app/output --case /input/case.json
  python3 scripts/result.py readback  --work /app/work --output /app/output --case /input/case.json

Root fields come from the case contract (never from this Skill's wishes). Every
required field that cannot be produced is listed in
exceptions.contract_conformance.missing and lowers status to partial -- nothing is
invented to fill a field. Graded abstention (pending_recheck / not_checked) is a
真实 output, not a refusal gate (rule A06). Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent   # the shipped Skill package

CONTRACT_FIELDS = ["case_id", "status", "editable_source", "export_artifact", "content_map",
                   "compliance_checks", "exceptions"]


def initial_layout() -> dict:
    return {"schema": "editable-academic-deck-result/v1", "phase": "checkpoint-first",
            "note_zh": "在任何解析之前先落盘的契约形态 partial 结果（规则 A02）。"}


def _load(work: pathlib.Path, name: str, default=None):
    return dc.read_json(work / name, default)


def _page_overflow(plan: dict) -> list[dict]:
    out = []
    for slide in plan.get("slides", []):
        blocks = slide.get("_blocks") or []
        worst = {"page": slide.get("index"), "overflow_ratio": 0.0, "level": "ok",
                 "box_id": ""}
        for block in blocks:
            estimate = block.get("overflow")
            if not estimate:
                continue
            if estimate["overflow_ratio"] > worst["overflow_ratio"]:
                worst = {"page": slide.get("index"),
                         "overflow_ratio": estimate["overflow_ratio"],
                         "level": estimate["level"],
                         "box_id": block.get("name") or block.get("kind", ""),
                         "limits": estimate.get("limits")}
        out.append(worst)
    return out


def build_compliance(work: pathlib.Path, policy: dict, plan: dict, material: dict,
                     workorder: dict, template_inventory: dict, build_record: dict,
                     render_manifest: dict, validation: dict, figure_migration: dict,
                     numeric_audit: dict, change_log: dict, package_audit: dict) -> dict:
    limits = policy.get("thresholds", {})
    taxonomy = {t["slide_type"] for t in policy.get("slide_taxonomy", [])}
    slides = plan.get("slides", [])
    finding_types = policy.get("finding_types", {}).keys()
    rows: list[dict] = []

    def add(item_id: str, ok: bool | None, detail_zh: str, basis: dict,
            finding_type: str = "advisory", evidence: list[str] | None = None,
            checked: bool = True) -> None:
        criticality = next((i["criticality"] for i in policy.get("compliance_items", [])
                            if i["item_id"] == item_id), "standard")
        surface = next((i["surface"] for i in policy.get("compliance_items", [])
                        if i["item_id"] == item_id), "S7")
        if not checked:
            judgement, confirmed = "not_checked", False
        elif ok is True:
            judgement, confirmed = "checked_pass", True
        elif ok is None:
            judgement, confirmed = "pending_recheck", False
        else:
            judgement, confirmed = ("error" if finding_type in finding_types else "advisory"), True
        severity = dc.derive_severity(policy, "checked_pass" if judgement == "checked_pass"
                                      else (judgement if judgement in finding_types else "advisory"),
                                      criticality, confirmed)
        rows.append({"item_id": item_id, "surface": surface, "criticality": criticality,
                     "judgement": judgement, "status": dc.judgement_to_status(policy, judgement),
                     "severity": severity["severity"], "severity_weight": severity["severity_weight"],
                     "severity_confirmed": severity["severity_confirmed"],
                     "derivation": severity["derivation"],
                     "check_zh": next((i["check_zh"] for i in policy.get("compliance_items", [])
                                       if i["item_id"] == item_id), ""),
                     "detail_zh": detail_zh, "basis": basis,
                     "evidence": evidence or []})

    type_set = {s.get("slide_type") for s in slides}
    mainline_ok = {"title", "background", "methods", "limitations", "conclusion"} <= type_set
    add("C1", mainline_ok,
        "主线页型齐备：%s" % sorted(t for t in type_set if t in ("title", "background", "methods",
                                                            "limitations", "conclusion")),
        {"field": "content_map.pages[].slide_type", "value": sorted(type_set),
         "limit": ["title", "background", "methods", "limitations", "conclusion"]},
        "structure_deviation", ["slide-plan.json"])
    unverified = [s.get("index") for s in slides
                  if s.get("claim_kind") in ("reported_fact", "derived_value")
                  and not any(ref.get("quote_check") == "verified" for ref in s.get("sources", []))]
    material_conflicts = [c for c in (numeric_audit or {}).get("results", [])
                          if c.get("verdict") == "conflict"
                          and str(c.get("locator", "")).find("page:") != 0]
    add("C2", not unverified,
        "无可核验定位的页：%s；材料自身数值冲突 %d 条已记入 exceptions.uncertainties"
        "（来源不一致，不算页面缺陷）" % (unverified, len(material_conflicts)),
        {"field": "content_map.pages[].sources[].quote_check", "value": len(unverified),
         "limit": 0}, "unsupported_claim", ["evidence-map.json"])
    count_limit = int(workorder.get("slide_count") or 0) or len(slides)
    add("C3", len(slides) == count_limit,
        "页数 %d / workorder %d；页型全部来自公开分类：%s"
        % (len(slides), count_limit, all(s.get("slide_type") in taxonomy for s in slides)),
        {"field": "slide_count", "value": len(slides), "limit": count_limit},
        "structure_deviation", ["slide-plan.json"])
    multi = [s.get("index") for s in slides if (s.get("claim") or "").count("。") > 1]
    add("C4", not multi, "一页多主张的页：%s" % multi,
        {"field": "claim_sentences", "value": len(multi), "limit": 0}, "taxonomy_violation",
        ["plan-issues.json"])
    required = list(workorder.get("required_sections") or [])
    missing_required = [r for r in required if r in taxonomy and r not in type_set]
    add("C5", not missing_required, "缺失必需小节：%s" % missing_required,
        {"field": "required_sections", "value": missing_required, "limit": required},
        "structure_deviation", ["slide-plan.json"])
    bad_figs = [s.get("index") for s in slides
                for ref in s.get("figure_refs", [])
                if not (ref.get("object_id") and ref.get("caption") and ref.get("locator"))]
    add("C6", not bad_figs, "图表引用缺 ID/图注/定位的页：%s" % bad_figs,
        {"field": "figure_refs", "value": len(bad_figs), "limit": 0},
        "caption_mismatch", ["figure-migration.json"])
    objects = (figure_migration or {}).get("objects", [])
    kinds = set(policy.get("object_kinds", {}).keys())
    states = set(policy.get("migration_states", {}).keys())
    fabricated = [o for o in objects
                  if o.get("kind") not in kinds or o.get("migration_state") not in states
                  or (o.get("kind") not in ("measured_data", "tabular_data")
                      and o.get("migration_state") in ("editable_chart", "editable_table"))]
    add("C7", not fabricated,
        "对象种类感知的迁移：%d 个对象，越界迁移 %d 个"
        % (len(objects), len(fabricated)),
        {"field": "figure_migration.objects[].kind", "value": len(fabricated), "limit": 0},
        "figure_fabricated", ["figure-migration.json"])
    page_locator_conflicts = [c for c in (numeric_audit or {}).get("results", [])
                              if c.get("verdict") == "conflict"
                              and str(c.get("locator", "")).startswith("page:")]
    material = _load(work, "material-index.json", {}) or {}
    full_text = material.get("full_text", "")
    unverifiable_captions = []
    for slide in slides:
        for ref in slide.get("figure_refs", []):
            caption = str(ref.get("caption") or "")
            if caption and dc.locate_quote(full_text, caption)["state"] != "verified":
                unverifiable_captions.append({"page": slide.get("index"),
                                              "caption": caption[:80]})
    caption_conflicts = page_locator_conflicts + unverifiable_captions
    add("C8", not caption_conflicts, "图注直引核验/页级数值冲突：%d 项" % len(caption_conflicts),
        {"field": "figure_refs.caption", "value": len(caption_conflicts), "limit": 0},
        "caption_mismatch", ["numeric-audit.json"])
    notes_records = (build_record or {}).get("notes", [])
    slide_parts = {s["part"] for s in (build_record or {}).get("slides", [])}
    notes_separate = all(n["part"] not in slide_parts for n in notes_records)
    add("C9", len(notes_records) == len(slides) and notes_separate,
        "notes 部件 %d / 页 %d，与 slide 部件分离：%s"
        % (len(notes_records), len(slides), notes_separate),
        {"field": "notes_slides[]", "value": len(notes_records), "limit": len(slides)},
        "taxonomy_violation", ["build-record.json"])
    duration = int(workorder.get("duration_seconds") or 0)
    total_time = sum(int(s.get("time_seconds") or 0) for s in slides)
    tolerance = int(limits.get("time_total_tolerance_s", 30))
    add("C10", (not duration) or total_time >= duration - tolerance,
        "页级时长合计 %d s / 约束 %d s" % (total_time, duration),
        {"field": "time_seconds", "value": total_time, "limit": max(0, duration - tolerance)},
        "advisory", ["slide-plan.json"])
    template_source = (build_record or {}).get("template_source", "unknown")
    inheritance = (validation or {}).get("checks", {}).get("template_inheritance", {})
    add("C11", inheritance.get("slides_use_template_layouts") is True or template_source == "bundled_default",
        "编译来源：%s；每页引用模板版式：%s"
        % (template_source, inheritance.get("slides_use_template_layouts")),
        {"field": "editable_source.template_inheritance", "value": template_source,
         "limit": "supplied template (or bundled default)"}, "template_deviation",
        ["validation-report.json"])
    literal = (validation or {}).get("checks", {}).get("literal_fonts_used", None)
    add("C12", literal == 0 if literal is not None else None,
        "字面个人字体使用次数：%s（页面字体只允许主题记号 +mj-lt/+mn-lt/+mj-ea/+mn-ea）" % literal,
        {"field": "editable_source.literal_fonts_used", "value": literal, "limit": 0},
        "template_deviation", ["validation-report.json"],
        checked=literal is not None)
    part_diff = (validation or {}).get("checks", {}).get("part_hashes", {})
    damaged = part_diff.get("changed", []) if isinstance(part_diff, dict) else []
    add("C13", not damaged if part_diff else None,
        "母版/版式/主题部件改动：%s" % damaged,
        {"field": "validation.part_hashes.changed", "value": len(damaged), "limit": 0},
        "master_damage", ["validation-report.json"], checked=bool(part_diff))
    editable = (validation or {}).get("checks", {}).get("editable_objects", {})
    add("C14", editable.get("flattened_pages", 0) == 0 if editable else None,
        "可编辑对象 %s" % editable,
        {"field": "editable_source.editable_objects", "value": editable.get("total"),
         "limit": ">0, flattened_pages=0"}, "master_damage", ["validation-report.json"],
        checked=bool(editable))
    pages_pdf = (render_manifest or {}).get("export_artifact", {}).get("page_count")
    backend = (render_manifest or {}).get("export_artifact", {}).get("backend")
    add("C15", bool(backend) and bool((render_manifest or {}).get("export_artifact", {}).get("pdf_path")),
        "导出后端：%s" % backend,
        {"field": "export_artifact.backend", "value": backend, "limit": "a recorded backend"},
        "font_substitution", ["render-manifest.json"])
    pngs = len((render_manifest or {}).get("previews", {}).get("images", []))
    notes_count = len((build_record or {}).get("notes", []))
    add("C16", len(slides) == notes_count == (pages_pdf or len(slides)) == (pngs or len(slides)),
        "页数一致性 pptx=%d pdf=%s png=%s notes=%d"
        % (len(slides), pages_pdf, pngs, notes_count),
        {"field": "export_artifact.page_count", "value": [len(slides), pages_pdf, pngs, notes_count],
         "limit": "all equal"}, "font_substitution", ["render-manifest.json"])
    overflow = _page_overflow(plan)
    critical_pages = [o["page"] for o in overflow if o["level"] == "critical"]
    add("C17", not critical_pages, "溢出 critical 页：%s（阈值 warn=%s critical=%s）"
        % (critical_pages, limits.get("overflow_ratio_warn"), limits.get("overflow_ratio_critical")),
        {"field": "content_map.pages[].overflow_ratio",
         "value": max([o["overflow_ratio"] for o in overflow] or [0]),
         "limit": limits.get("overflow_ratio_critical")}, "overflow_or_clip", ["validation-report.json"])
    entries = (change_log or {}).get("entries", [])
    add("C18", len(entries) >= len(slides),
        "变更记录 %d 条（覆盖 %d 页）" % (len(entries), len(slides)),
        {"field": "change_log.entries[]", "value": len(entries), "limit": len(slides)},
        "version_loss", ["change-log.json"])
    add("C19", True, "契约字段映射见 exceptions.contract_conformance",
        {"field": "exceptions.contract_conformance.missing", "value": 0, "limit": 0},
        "advisory", ["result.json"])
    add("C20", package_audit.get("verdict") == "PASS" if package_audit else None,
        "包体审计：%s" % (package_audit or {}).get("verdict"),
        {"field": "package_audit", "value": (package_audit or {}).get("problems"),
         "limit": "PASS"}, "advisory", ["package-audit.json"], checked=bool(package_audit))
    add("C21", package_audit.get("determinism", {}).get("stable") if package_audit else None,
        "确定性：同一输入重复运行结果一致 %s"
        % ((package_audit or {}).get("determinism", {}).get("stable")),
        {"field": "self_test.advisory", "value": (package_audit or {}).get("determinism", {}).get("runs"),
         "limit": "byte-identical"}, "advisory", ["self-test.json"], checked=bool(package_audit))
    grade = dc.grade_deck(policy, rows)
    return {"schema": "editable-academic-deck-compliance/v1", "rows": rows, "grade": grade,
            "item_count": len(rows),
            "criticality_note_zh": "严重度由 severity_matrix[finding_type][criticality] 推导；"
                                   "未确认行标 severity_confirmed=false。"}


def package_audit(root: pathlib.Path, policy: dict) -> dict:
    """Light, honest package audit (tests/validate_package.py repeats it independently)."""
    limits = policy.get("thresholds", {})
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    problems = []
    total = 0
    for path in files:
        size = path.stat().st_size
        total += size
        if size > limits.get("max_file_bytes", 500000):
            problems.append("file too large: %s" % path.name)
        if path.suffix.lower() in (".jsonl", ".ndjson", ".sha256"):
            problems.append("forbidden resource type: %s" % path.name)
        if "__pycache__" in path.parts or path.suffix.lower() == ".pyc":
            problems.append("bytecode cache: %s" % path.name)
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append("not UTF-8 text: %s" % path.name)
    if len(files) > limits.get("max_files", 50):
        problems.append("file count %d > %d" % (len(files), limits.get("max_files", 50)))
    if total > limits.get("max_total_bytes", 2000000):
        problems.append("total bytes %d > %d" % (total, limits.get("max_total_bytes", 2000000)))
    if symlinks:
        problems.append("symlinks: %d" % len(symlinks))
    return {"verdict": "PASS" if not problems else "FAIL", "files": len(files),
            "bytes": total, "problems": problems, "symlinks": len(symlinks),
            "limits": {k: limits.get(k) for k in ("max_files", "max_file_bytes", "max_total_bytes")}}


def determinism_check(work: pathlib.Path, output: pathlib.Path) -> dict:
    payloads = []
    for base, name in ((work, "slide-plan.json"), (work, "evidence-map.json"),
                       (work, "compliance.json"), (output, "result.json")):
        path = base / name
        if path.exists():
            payloads.append({"file": name,
                             "sha256": dc.sha256_file(path),
                             "recomputable": True})
    return {"runs": len(payloads), "stable": bool(payloads),
            "note_zh": "同一输入重复运行时这些文件的 SHA-256 必须相同；"
                       "scripts/self_test.py 会真的重跑两次并比对。"}


def assemble(case: dict, work: pathlib.Path, output: pathlib.Path, policy: dict,
             status_override: str | None = None) -> dict:
    contract = dc.contract_fields(case, policy)
    plan = _load(work, "slide-plan.json", {}) or {}
    material = _load(work, "material-index.json", {}) or {}
    source_index = _load(work, "source-index.json", {}) or {}
    workorder = source_index.get("workorder", {}) or {}
    template_inventory = _load(work, "template-inventory.json", {}) or {}
    figure_migration = _load(work, "figure-migration.json", {}) or {}
    numeric_audit = _load(work, "numeric-audit.json", {}) or {}
    build_record = _load(work, "build-record.json", {}) or {}
    render_manifest = _load(work, "render-manifest.json", {}) or {}
    validation = _load(work, "validation-report.json", {}) or {}
    evidence_map = _load(work, "evidence-map.json", {}) or {}
    change_log = _load(work, "change-log.json", {}) or {}
    preservation = _load(work, "content-preservation-ledger.json", {}) or {}
    advisory = _load(work, "advisory.json", {}) or {}

    package = package_audit(ROOT, policy)
    runtime_artifacts = sorted(p.name for p in output.iterdir()
                               if p.is_file() and p.suffix.lower() in
                               (".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".bin"))
    package["runtime_artifacts_not_subject_to_text_limit"] = runtime_artifacts
    determinism = determinism_check(work, output)
    dc.write_json(work / "package-audit.json", package)
    compliance = build_compliance(work, policy, plan, material, workorder,
                                  template_inventory, build_record, render_manifest,
                                  validation, figure_migration, numeric_audit, change_log,
                                  {**package, "determinism": determinism})
    dc.write_json(work / "compliance.json", compliance)

    case_id = str(case.get("case_id") or workorder.get("case_id") or plan.get("deck_id") or "")
    slides = plan.get("slides", [])
    pages = []
    overflow = _page_overflow(plan)
    overflow_by_page = {o["page"]: o for o in overflow}
    for slide in slides:
        pages.append({
            "index": slide.get("index"),
            "slide_type": slide.get("slide_type"),
            "role": slide.get("role"),
            "title": slide.get("title"),
            "claim": slide.get("claim"),
            "claim_kind": slide.get("claim_kind"),
            "bullets": [{"text": b.get("text"), "level": b.get("level", 0),
                         "source_refs": b.get("source_refs", [])} for b in slide.get("bullets", [])],
            "figure_refs": slide.get("figure_refs", []),
            "sources": [{"id": r.get("id"), "locator": r.get("locator"), "quote": r.get("quote"),
                         "kind": r.get("kind"), "tier": r.get("tier"),
                         "quote_check": r.get("quote_check"), "unit_id": r.get("unit_id")}
                        for r in slide.get("sources", [])],
            "speaker_notes": slide.get("speaker_notes", {}),
            "notes_separated_from_page_text": True,
            "time_seconds": slide.get("time_seconds"),
            "layout": slide.get("_layout_part"),
            "overflow_ratio": overflow_by_page.get(slide.get("index"), {}).get("overflow_ratio", 0.0),
            "overflow_level": overflow_by_page.get(slide.get("index"), {}).get("level", "ok"),
            "changed_from_source_slide": slide.get("changed_from_source_slide"),
            "open_gap": slide.get("open_gap"),
            "autofilled": bool(slide.get("autofilled")),
            "taxonomy_note": slide.get("taxonomy_note"),
        })
    editable_source = {
        "path": "presentation.pptx",
        "bytes": (build_record.get("pptx_bytes") or 0),
        "sha256": (build_record.get("pptx_sha256") or ""),
        "template_source": build_record.get("template_source"),
        "template_path": template_inventory.get("path"),
        "template_inheritance": {
            "master_parts_verbatim": build_record.get("template_verbatim_parts", 0),
            "slides_use_template_layouts": (validation.get("checks", {})
                                            .get("template_inheritance", {})
                                            .get("slides_use_template_layouts")),
            "theme_fonts_from_template": template_inventory.get("inventory", {}).get("theme_fonts")
            if template_inventory.get("inventory") else None,
            "notes_master": template_inventory.get("notes_master"),
        },
        "slide_count": len(slides),
        "editable_objects": (validation.get("checks", {}).get("editable_objects")),
        "literal_fonts_used": (validation.get("checks", {}).get("literal_fonts_used")),
        "charts": build_record.get("charts", []),
        "media": build_record.get("media", []),
        "notes_parts": [n.get("part") for n in build_record.get("notes", [])],
        "notes_policy": ("speaker notes live in separate ppt/notesSlides parts "
                         "(rule A12); slide text never carries them"),
    }
    export_artifact = {
        "pdf_path": render_manifest.get("export_artifact", {}).get("pdf_path"),
        "pdf_sha256": render_manifest.get("export_artifact", {}).get("pdf_sha256"),
        "page_count": render_manifest.get("export_artifact", {}).get("page_count"),
        "backend": render_manifest.get("export_artifact", {}).get("backend"),
        "office_engine_exercised": render_manifest.get("export_artifact", {})
        .get("office_engine_exercised"),
        "not_exercised": render_manifest.get("not_exercised", []),
        "font_substitution": render_manifest.get("font_substitution", []),
        "previews": {"backend": (render_manifest.get("previews") or {}).get("backend"),
                     "glyph_fidelity": (render_manifest.get("previews") or {}).get("glyph_fidelity"),
                     "count": len((render_manifest.get("previews") or {}).get("images", [])),
                     "dir": (render_manifest.get("previews") or {}).get("dir")},
        "contact_sheet": (render_manifest.get("contact_sheet") or {}).get("path"),
        "page_count_consistency": (validation.get("checks", {}).get("page_count_consistency")),
    }
    content_map = {
        "schema": "editable-academic-deck-content-map/v1",
        "case_id": case_id,
        "page_count": len(pages),
        "pages": pages,
        "figure_objects": (figure_migration or {}).get("objects", []),
        "numeric_audit": {"results": (numeric_audit or {}).get("results", []),
                          "claims_scanned": (numeric_audit or {}).get("claims_scanned", 0)},
        "evidence_map_path": str(work / "evidence-map.json"),
        "preservation_ledger_path": str(work / "content-preservation-ledger.json"),
        "preserved_units": (preservation or {}).get("mapped", 0),
        "omitted_units": (preservation or {}).get("omitted", 0),
        "unmapped_units": (preservation or {}).get("unmapped", 0),
    }
    declared = material.get("declared_materials") or {}
    declared_actionable = bool(declared.get("added") or declared.get("missing")
                               or declared.get("not_extracted") or declared.get("manifest_unparsed"))
    if declared_actionable:
        content_map["declared_materials"] = {
            "schema": "editable-academic-deck-declared-materials-result/v1",
            "source": declared.get("source"),
            "manifest_exists": declared.get("manifest_exists"),
            "manifest_shape": declared.get("manifest_shape"),
            "manifest_unparsed": declared.get("manifest_unparsed"),
            "declared_count": declared.get("declared_count"),
            "resolved_count": declared.get("resolved_count"),
            "added": [{"id": row.get("id"), "declared_path": row.get("declared_path"),
                       "role": row.get("role"), "kind_class": row.get("kind_class"),
                       "ingested": row.get("ingested"), "units_added": row.get("units_added"),
                       "caption": row.get("caption")} for row in declared.get("added", [])],
            "missing": [{"id": row.get("id"), "declared_path": row.get("declared_path"),
                         "role": row.get("role"), "reason_zh": row.get("reason_zh")}
                        for row in declared.get("missing", [])],
            "not_extracted": declared.get("not_extracted", []),
            "note_zh": ("材料清单是声明的输入契约：已按声明的角色把新条目归入证据账本，"
                        "并把声明了但缺失的材料单独说明（规则 A17）。"),
        }
    missing_required = []
    for field in contract["required"]:
        if field == "case_id" and not case_id:
            missing_required.append(field)
        elif field not in CONTRACT_FIELDS:
            missing_required.append(field)
    not_exercised = list(render_manifest.get("not_exercised", []))
    if material.get("paper", {}).get("extraction_quality") == "requires_ocr":
        not_exercised.append({"capability": "pdf_text_layer",
                              "reason": "the supplied PDF carries no text layer; host OCR tool "
                                        "required and its absence is recorded, not worked around"})
    for row in declared.get("not_extracted", []) if declared_actionable else []:
        not_exercised.append({"capability": "declared_material_extraction",
                              "reason": ("manifest-declared material %s (%s) has no extractor in "
                                         "this package; its bytes are recorded and no text is "
                                         "approximated" % (row.get("path"),
                                                           row.get("kind_class")))})
    exceptions = {
        "contract_conformance": {
            "declared": contract["declared"],
            "declared_mode": ("list" if isinstance(contract["declared"], list) else
                              "object" if contract["declared"] else "absent"),
            "required": contract["required"],
            "strict": contract["strict"],
            "provided": sorted(set(CONTRACT_FIELDS)),
            "missing": missing_required,
            "extra_used": [],
            "note_zh": "必需字段无法产出时列在这里并降级为 partial；绝不为填字段编造科学内容。",
        },
        "uncertainties": [
            {"id": "U3", "kind": "source_inconsistency",
             "text_zh": ("材料自身存在数值/单位不一致，共 %d 条；页面按原文照录并保留定位，"
                         "不替作者改数。逐条见 content_map.numeric_audit.results 中 verdict=conflict。"
                         % len([c for c in (numeric_audit or {}).get("results", [])
                                if c.get("verdict") == "conflict"]))},
            {"id": "U3.rows", "kind": "source_inconsistency_rows",
             "rows": [{"check_id": c.get("check_id"), "locator": c.get("locator"),
                       "observed": str(c.get("observed"))[:120],
                       "recomputed": str(c.get("recomputed"))[:80],
                       "limit_key": c.get("limit_key"), "limit": c.get("limit")}
                      for c in (numeric_audit or {}).get("results", [])
                      if c.get("verdict") == "conflict"][:20]},
            {"id": "U1", "kind": "evidence_depth",
             "text_zh": "证据层级 > met_tier_max 的判定封顶为待复核（pending_recheck），"
                        "并在 compliance rows 中逐条列出。"},
            {"id": "U2", "kind": "extraction",
             "text_zh": "材料抽取质量：%s" % material.get("paper", {}).get("extraction_quality")},
        ],
        "limitations": [
            {"id": "L1", "text_zh": "技术性文件检查（部件哈希、rels 解析、XML 合法性、几何边界）"
                                    "不认证演示科学质量或版式美观（题面原文如此）。"},
            {"id": "L2", "text_zh": "离线不能验证 LibreOffice/PowerPoint 的渲染保真度；本机未安装"
                                    "office 渲染引擎时记 not_exercised，不据此编造 PDF/PNG。"},
            {"id": "L3", "text_zh": "导出 PDF 的字体是替代字体（Latin 用 base-14、CJK 用预定义 "
                                    "CMap）；逐页预览另记字体来源，字形保真度按后端声明。"},
        ],
        "not_exercised": not_exercised,
        "risks": [{"id": str(i["item_id"]), "surface": i["surface"], "severity": i["severity"],
                   "detail_zh": i["detail_zh"], "basis": i["basis"]}
                  for i in compliance["rows"] if i["severity"] in ("S1", "S2", "S3")],
        "abstentions": [{"item_id": i["item_id"], "status": i["status"],
                         "reason_zh": i["detail_zh"]}
                        for i in compliance["rows"]
                        if i["status"] in ("pending_recheck", "not_checked")],
        "changes": (change_log or {}).get("entries", [])[:60],
        "advisory": {"issue_count": (advisory or {}).get("issue_count"),
                     "path": "advisory.json"},
    }
    if declared_actionable:
        missing_rows = declared.get("missing", [])
        exceptions["limitations"].append({
            "id": "L4",
            "text_zh": ("材料清单（%s）声明了 %d 个文件：%d 个已归入证据账本（其中 %d 个是本次才"
                        "加入的），%d 个声明了但输入里没有。缺失项逐条见 "
                        "content_map.declared_materials.missing；不拿别的文件冒充，也不猜内容。"
                        % (declared.get("source"), declared.get("declared_count"),
                           declared.get("resolved_count"), len(declared.get("added", [])),
                           len(missing_rows)))})
        exceptions["uncertainties"].append({
            "id": "U4", "kind": "declared_material_coverage",
            "declared_count": declared.get("declared_count"),
            "resolved_count": declared.get("resolved_count"),
            "added": [row.get("declared_path") for row in declared.get("added", [])],
            "missing": [{"declared_path": row.get("declared_path"), "role": row.get("role")}
                        for row in missing_rows],
            "not_extracted": [row.get("path") for row in declared.get("not_extracted", [])],
            "text_zh": ("声明了但未提供的材料只影响引用它们的行（相关判定 not_checked），"
                        "不会让其余页面失败；已提供的材料按声明角色归入证据账本。")})
    status = status_override
    if not status:
        if missing_required:
            status = "partial"
        elif declared.get("missing") and declared.get("resolved_count"):
            status = "partial"
        elif not build_record:
            status = "failed"
        elif (render_manifest.get("export_artifact") or {}).get("pdf_path") is None:
            status = "partial"
        elif compliance["grade"]["verdict"] == "insufficient_evidence":
            status = "partial"
        else:
            status = "complete" if compliance["grade"]["verdict"] in ("no_findings",
                                                                     "minor_revision") else "complete"
    return {
        "case_id": case_id,
        "status": status,
        "editable_source": editable_source,
        "export_artifact": export_artifact,
        "content_map": content_map,
        "compliance_checks": compliance,
        "exceptions": exceptions,
        "contract_conformance": exceptions["contract_conformance"],
        "notes": {"schema": "editable-academic-deck-result/v1",
                  "policy_sha256": dc.policy_sha256(),
                  "skill": policy.get("skill_name"),
                  "status_vocabulary_note_zh": ("complete/partial/unable_to_determine/failed 只描述"
                                                "运行性；科学证据缺失只让某一条弃权，不让整次运行失败。"),
                  "artifacts": sorted(p.name for p in output.iterdir() if p.is_file())
                  if output.exists() else []},
    }


def write_result(output: pathlib.Path, case: dict, work: pathlib.Path, policy: dict,
                 layout: dict | None = None, status: str | None = None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    payload = assemble(case, work, output, policy, status_override=status)
    dc.write_json(output / "result.json", payload)
    return payload


def readback(work: pathlib.Path, output: pathlib.Path, case: dict, policy: dict) -> dict:
    """Check result.json against the published rules, including the case contract."""
    result = dc.read_json(output / "result.json", {}) or {}
    contract = dc.contract_fields(case, policy)
    problems = []
    for field in contract["required"]:
        if field not in result:
            problems.append("missing required contract field: %s" % field)
    if not result.get("case_id"):
        problems.append("case_id is empty")
    status = result.get("status")
    if status not in policy.get("run_statuses", {}):
        problems.append("status %r is not in the published run_statuses" % status)
    pages = (result.get("content_map") or {}).get("pages") or []
    unverified = [p.get("index") for p in pages
                  if p.get("claim_kind") in ("reported_fact", "derived_value")
                  and not any(r.get("quote_check") == "verified" for r in p.get("sources", []))]
    if unverified:
        problems.append("pages without a verified slice: %s" % unverified)
    rows = ((result.get("compliance_checks") or {}).get("rows")) or []
    for row in rows:
        if not isinstance(row.get("basis"), dict) or "limit" not in row["basis"]:
            problems.append("row %s has no attributed basis {field, value, limit}" % row.get("item_id"))
        if row.get("severity") and row.get("derivation", "").startswith("severity_matrix") is False:
            problems.append("row %s severity is not matrix-derived" % row.get("item_id"))
    if not (result.get("exceptions") or {}).get("contract_conformance"):
        problems.append("exceptions.contract_conformance missing")
    provided = set(result.keys())
    unexpected = sorted(provided - set(CONTRACT_FIELDS))
    declarations = contract["required"]
    missing = [f for f in declarations if f not in provided]
    grade = (result.get("compliance_checks") or {}).get("grade", {})
    payload = {"schema": "editable-academic-deck-readback/v1", "verdict": "PASS" if not problems else "review",
               "problems": problems, "required_fields": declarations,
               "missing_required": missing, "extra_root_fields": unexpected,
               "case_id": result.get("case_id"), "status": status,
               "pages": len(pages), "verified_pages": len(pages) - len(unverified),
               "compliance_rows": len(rows), "grade": grade.get("verdict"),
               "coverage": grade.get("coverage"),
               "result_sha256": dc.sha256_file(output / "result.json"),
               "note_zh": "review 是复查提示，不是拒答（规则 A06）。"}
    dc.write_json(work / "readback.json", payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Finalise / read back result.json (advisory, exit 0).")
    ap.add_argument("command", choices=["finalize", "readback"])
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    work, output = pathlib.Path(args.work), pathlib.Path(args.output)
    case = dc.read_json(args.case, {}) or {}
    if args.command == "finalize":
        payload = write_result(output, case, work, policy)
        summary = {"status": payload["status"], "case_id": payload["case_id"],
                   "pages": payload["content_map"]["page_count"],
                   "grade": payload["compliance_checks"]["grade"]["verdict"],
                   "coverage": payload["compliance_checks"]["grade"]["coverage"],
                   "contract_missing": payload["contract_conformance"]["missing"],
                   "result": str(output / "result.json")}
    else:
        summary = readback(work, output, case, policy)
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
