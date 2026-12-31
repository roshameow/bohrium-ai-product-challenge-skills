#!/usr/bin/env python3
"""Advisory checker for the slide plan and the built deck.

Produces, deterministically:
  /app/work/advisory-report.json       every executed rule with a basis
  /app/output/evidence-map.json        page-level claim -> locator -> verbatim slice -> verification
  /app/output/page-gold-standard.json  per-page gold standard a third party can re-check
  /app/output/fidelity-audit.json      numeric / unit / figure-migration audit
  /app/output/validation-report.json    advisory findings + six-element coverage (NO blocking gate)

Rules are read from resources/deck-policy.json only. Every executed threshold carries
{field, offending_value, limit, limit_key} so a second reviewer can reproduce it.
Nothing here rejects an input: advisory statuses are recorded, exit code is always 0.

Usage:
  python3 scripts/check.py --work /app/work --output /app/output [--fix-plan /app/work/slide-plan.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402


def slide_text_blocks(slide: dict[str, Any]) -> dict[str, Any]:
    title = str(slide.get("title") or "")
    bullets = [str(b.get("text", "") if isinstance(b, dict) else b) for b in slide.get("bullets") or []]
    blocks = [str(x) for x in slide.get("text_blocks") or []]
    notes = slide.get("speaker_notes")
    if isinstance(notes, dict):
        notes_text = " ".join(str(v) for v in notes.values() if isinstance(v, str))
        notes_sections = {k: str(v) for k, v in notes.items()}
    else:
        notes_text = str(notes or "")
        notes_sections = {"explain": notes_text}
    return {"title": title, "bullets": bullets, "blocks": blocks,
            "notes_text": notes_text, "notes_sections": notes_sections}


def language_of(profile: dict[str, Any], slide: dict[str, Any]) -> str:
    lang = profile.get("language") or "en"
    if lang == "unknown":
        return C.detect_language(slide.get("title", ""), " ".join(b.get("text", "") for b in slide.get("bullets") or []))
    return lang


def limits_for(lang: str, policy: dict[str, Any], kind: str) -> tuple[float, str]:
    th = policy["thresholds"]
    if kind == "title":
        return (th["title_max_chars_cjk"] if lang in ("zh", "mixed") else th["title_max_chars_latin"],
                "title_max_chars_cjk" if lang in ("zh", "mixed") else "title_max_chars_latin")
    if kind == "bullet":
        return (th["bullet_max_chars_cjk"] if lang in ("zh", "mixed") else th["bullet_max_chars_latin"],
                "bullet_max_chars_cjk" if lang in ("zh", "mixed") else "bullet_max_chars_latin")
    return (th["max_total_visible_chars_cjk"] if lang in ("zh", "mixed") else th["max_total_visible_chars_latin"],
            "max_total_visible_chars_cjk" if lang in ("zh", "mixed") else "max_total_visible_chars_latin")


def finding(scope: str, slide_no: Any, status: str, field: str, value: Any, limit: Any,
            limit_key: str | None, note: str = "") -> dict[str, Any]:
    return {"scope": scope, "slide": slide_no, "status": status, "field": field,
            "offending_value": value, "limit": limit, "limit_key": limit_key,
            "basis": C.make_basis(field, value, limit, limit_key), "note": note}


# ---------------------------------------------------------------- checks

def check_source_units(plan: dict[str, Any], work: Path, policy: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Starting-deck adaptation: map plan source units to real deck units."""
    inv = C.read_json(work / "deck-inventory.json", {}) or {}
    starting = inv.get("starting_deck_inventory") or {}
    units: dict[str, dict[str, Any]] = {}
    for slide in starting.get("existing_slides", []) or []:
        for unit in slide.get("units", []) or []:
            units[str(unit.get("unit_id"))] = {**unit, "slide_part": slide.get("part")}
    findings: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    claimed: set[str] = set()
    for slide in plan.get("slides", []):
        declared = [str(u) for u in slide.get("source_units") or []]
        for unit_id in declared:
            hit = units.get(unit_id)
            records.append({"slide": slide.get("index"), "unit_id": unit_id,
                            "resolved": bool(hit), "unit_text": (hit or {}).get("text"),
                            "state": "mapped" if hit else "unmapped"})
            if hit:
                claimed.add(unit_id)
            else:
                findings.append(finding("page_structure", slide.get("index"), "partial", "source_unit",
                                        unit_id, "must exist in the starting-deck inventory", None,
                                        "declared source unit not found in the staged starting deck"))
    if units:
        omitted = {o.get("unit_id") for o in (plan.get("omissions") or []) if isinstance(o, dict)}
        unresolved = [u for u in units if u not in claimed and u not in omitted]
        if unresolved:
            findings.append(finding("page_structure", None, "partial", "unmapped_source_units",
                                    len(unresolved), 0, None,
                                    "every content-bearing starting-deck unit needs a mapping or a reasoned omission"))
    ledger = {"schema": "content-preservation/v1",
              "starting_deck_units": len(units), "mapped": len(claimed),
              "omitted": [o for o in (plan.get("omissions") or []) if isinstance(o, dict)],
              "records": records,
              "note_zh": "起始演示的每个内容单元要么映射到新页，要么在 omissions 里写明理由；不静默丢弃。"}
    return ledger, findings


def check_text_rules(plan: dict[str, Any], profile: dict[str, Any], policy: dict[str, Any]) -> list[dict[str, Any]]:
    th = policy["thresholds"]
    out: list[dict[str, Any]] = []
    for slide in plan.get("slides", []):
        lang = language_of(profile, slide)
        blocks = slide_text_blocks(slide)
        tlimit, tkey = limits_for(lang, policy, "title")
        if C.char_len(blocks["title"]) > tlimit:
            out.append(finding("text_rules", slide["index"], "partial", tkey,
                               C.char_len(blocks["title"]), tlimit, tkey,
                               "shorten the title at a clause boundary; do not shrink a font below the floor"))
        blimit, bkey = limits_for(lang, policy, "bullet")
        for bi, b in enumerate(blocks["bullets"], start=1):
            if C.char_len(b) > blimit:
                out.append(finding("text_rules", slide["index"], "partial", bkey, C.char_len(b), blimit, bkey,
                                   f"bullet {bi} exceeds the per-bullet budget"))
        if len(blocks["bullets"]) > th["max_bullets_per_slide"]:
            out.append(finding("text_rules", slide["index"], "partial", "max_bullets_per_slide",
                               len(blocks["bullets"]), th["max_bullets_per_slide"], "max_bullets_per_slide",
                               "split the page or move detail into the speaker notes"))
        levels = [int(b.get("level", 0) or 0) if isinstance(b, dict) else 0 for b in slide.get("bullets") or []]
        if levels and max(levels) + 1 > th["max_bullet_levels"]:
            out.append(finding("text_rules", slide["index"], "partial", "max_bullet_levels",
                               max(levels) + 1, th["max_bullet_levels"], "max_bullet_levels", ""))
        total, ttotal_key = limits_for(lang, policy, "total")
        visible = C.char_len(blocks["title"]) + sum(C.char_len(b) for b in blocks["bullets"]) + \
            sum(C.char_len(b) for b in blocks["blocks"])
        if visible > total:
            out.append(finding("text_rules", slide["index"], "partial", ttotal_key, visible, total, ttotal_key,
                               "page is denser than the declared budget"))
        if not blocks["title"]:
            out.append(finding("page_structure", slide["index"], "missing", "title", "", "non-empty title", None,
                               "every page needs a title that states its claim"))
        if not slide.get("claim"):
            out.append(finding("page_structure", slide["index"], "missing", "claim", "", "one claim per page", None, ""))
        if slide["slide_type"] not in ("title",) and not blocks["bullets"] and not blocks["blocks"] and not slide.get("table") and not slide.get("figure_refs"):
            out.append(finding("page_structure", slide["index"], "partial", "content", "", "at least one bullet", "min_bullets_per_content_slide", ""))
        # notes discipline
        nchars = C.char_len(blocks["notes_text"])
        if nchars < th["notes_min_chars"]:
            out.append(finding("narration_logic", slide["index"], "partial", "notes_min_chars", nchars,
                               th["notes_min_chars"], "notes_min_chars",
                               "notes must explain, hand over and state a caveat"))
        if nchars > th["notes_max_chars"]:
            out.append(finding("narration_logic", slide["index"], "partial", "notes_max_chars", nchars,
                               th["notes_max_chars"], "notes_max_chars", ""))
        page_text = " ".join([blocks["title"], *blocks["bullets"]])
        overlap = C.word_overlap_ratio(blocks["notes_text"], page_text)
        if overlap > th["notes_repeat_overlap_max"]:
            out.append(finding("narration_logic", slide["index"], "partial", "notes_repeat_overlap_max",
                               overlap, th["notes_repeat_overlap_max"], "notes_repeat_overlap_max",
                               "notes repeat the page text; rewrite them as explanation/transition/caveat"))
        for key in policy["text_rules"]["notes_required_sections"]:
            value = blocks["notes_sections"].get(key, "")
            if not str(value).strip():
                out.append(finding("narration_logic", slide["index"], "partial", f"notes_sections.{key}",
                                   "", f"non-empty {key}", None,
                                   "notes must be generated separately from the page text"))
        if slide["slide_type"] in policy["text_rules"].get("notes_caveat_required_slide_types", []):
            if not str(blocks["notes_sections"].get("caveat", "")).strip():
                out.append(finding("narration_logic", slide["index"], "partial", "notes_sections.caveat",
                                   "", "non-empty caveat on evidence slides", None,
                                   "state the condition/limit exactly as written in the cited source"))
    return out


def check_evidence(plan: dict[str, Any], pages: list[dict[str, Any]],
                   policy: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fr = policy["figure_rules"]
    records: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    for slide in plan.get("slides", []):
        page_records = []
        for src in slide.get("sources") or []:
            kind = src.get("kind") or "interpretation"
            if kind == "unknown":
                v = {"state": "not_checked", "credit": 0.0,
                     "basis": C.make_basis("claim_kind", "unknown", "a locatable source for every claim", None)}
            else:
                v = C.find_quote(pages, src.get("quote", ""), src.get("locator", ""), policy)
            state, credit, basis = v["state"], v["credit"], v["basis"]
            page_records.append({**src, "verification": v})
            if state in ("not_found",):
                findings.append(finding("figure_reference" if "fig" in (src.get("locator") or "").casefold() else "main_line",
                                        slide["index"], "partial", "quote", src.get("quote", "")[:80],
                                        "verbatim slice of the cited location", None,
                                        "quote could not be relocated; the row is capped at review (rule A05)"))
            elif state == "verified_moved":
                findings.append(finding("main_line", slide["index"], "partial", "locator",
                                        src.get("locator"), "quote must sit in the cited location", None,
                                        f"quote exists on page {v.get('found_page')} instead"))
            elif state == "unverifiable":
                findings.append(finding("main_line", slide["index"], "partial", "quote_min_chars",
                                        len(src.get("quote", "")), policy["thresholds"]["quote_min_chars"],
                                        "quote_min_chars", "quote too short to relocate"))
        records.append({"slide": slide["index"], "slide_type": slide["slide_type"],
                        "claim": slide.get("claim"), "claim_kind": slide.get("claim_kind"),
                        "source_units": slide.get("source_units") or [],
                        "blocks": slide.get("blocks") or [],
                        "sources": page_records,
                        "mean_credit": round(sum(r["verification"]["credit"] for r in page_records) / len(page_records), 3)
                        if page_records else 0.0,
                        "uncertainty": slide.get("uncertainty")})
    return records, findings


def _numbers_text(slide: dict[str, Any], blocks: dict[str, Any]) -> str:
    """Text that is actually delivered on the page: title, bullets, text blocks and table cells."""
    parts = [blocks["title"], *blocks["bullets"], *blocks["blocks"]]
    table = slide.get("table")
    if isinstance(table, dict):
        for row in table.get("rows") or []:
            if isinstance(row, (list, tuple)):
                parts.extend("" if cell is None else str(cell) for cell in row)
            elif isinstance(row, dict):
                parts.extend("" if cell is None else str(cell) for cell in row.values())
            elif row is not None:
                parts.append(str(row))
    return " ".join(parts)


def check_numbers(plan: dict[str, Any], records: list[dict[str, Any]],
                  paper: dict[str, Any], policy: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    known = {C.normalize_number(n["value"]) for n in paper.get("numbers", [])}
    for slide, rec in zip(plan.get("slides", []), records):
        blocks = slide_text_blocks(slide)
        quotes = " ".join(str(s.get("quote", "")) for s in rec["sources"])
        numbers = C.extract_numbers(_numbers_text(slide, blocks))
        quoted = C.extract_numbers(quotes)
        pairs = {(C.normalize_number(x['value']),x['unit']) for x in quoted if x['unit']}
        measured = {value for value,_unit in pairs}
        for num in numbers:
            val = C.normalize_number(num["value"])
            if not val or len(num["value"]) > 12:
                continue
            in_quote = re.search(r"(?<!\d)" + re.escape(num["value"]) + r"(?!\d)", quotes) is not None
            in_index = val in known
            if not in_quote and not in_index:
                out.append(finding("figure_reference", slide["index"], "partial", "number_on_page",
                                   num["value"], "number must appear in the cited source slice or the paper index",
                                   None,
                                   f"number {num['value']}{num['unit']} appears on the page but in neither the cited quotes nor the extracted paper numbers"))
            if num['unit'] and val in measured and (val,num['unit']) not in pairs:
                out.append(finding('figure_reference',slide['index'],'partial','unit_on_page',
                                   num['value']+' '+num['unit'],'verify the value and unit together',None,
                                   'The quoted value has a different unit. Check the individual measurement or show the conversion.'))
            elif num["unit"] and not in_quote and num["unit"] not in quotes:
                out.append(finding("figure_reference", slide["index"], "partial", "unit_on_page",
                                   num["unit"], "unit must be preserved from the source", None,
                                   "unit not found in the cited slice"))
        if slide.get("claim_kind") == "derived_value" and not slide.get("derivation"):
            out.append(finding("figure_reference", slide["index"], "partial", "derivation", "",
                               "formula + inputs", None,
                               "derived values must publish the formula and the source numbers"))
    return out


def check_figures(plan: dict[str, Any], paper: dict[str, Any], policy: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fr = policy["figure_rules"]
    findings: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    index_ids = {}
    for row in paper.get("figures", []) + paper.get("tables", []):
        index_ids[_norm_id(row.get("object_id", ""))] = row
    migration_by_key = {_norm_id(m.get("object_id", "")): m for m in plan.get("figure_migration", [])}
    for slide in plan.get("slides", []):
        for ref in slide.get("figure_refs") or []:
            oid = ref.get("object_id") or ""
            key = _norm_id(oid)
            known = key in index_ids
            kind = ref.get("kind") or (index_ids.get(key, {}) or {}).get("kind")
            migration = migration_by_key.get(key)
            records.append({"slide": slide["index"], "object_id": oid, "kind": kind,
                            "resolved_in_index": known, "caption": ref.get("caption"),
                            "locator": ref.get("locator"),
                            "migration_state": (migration or {}).get("migration_state"),
                            "quantitative_use": kind in fr["quantitative_evidence_kinds"],
                            "schematic_flag": (kind in ("schematic", "model_diagram", "qualitative_image", "equation")
                                               and slide.get("claim_kind") == "reported_fact"
                                               and bool(_quantitative_numbers(
                                                   f"{slide.get('title','')} " +
                                                   " ".join(str(b.get('text', b) if isinstance(b, dict) else b)
                                                            for b in (slide.get('bullets') or [])), oid)))})
            if not known:
                findings.append(finding("figure_reference", slide["index"], "partial", "figure_ref",
                                        oid, "object id must exist in the extracted source index", None,
                                        "figure/table number could not be resolved in the source; label carefully"))
            if not migration:
                findings.append(finding("figure_reference", slide["index"], "partial", "figure_migration",
                                        oid, "one migration record per used object", None, ""))
            if records[-1]["schematic_flag"]:
                findings.append(finding("figure_reference", slide["index"], "partial", "schematic_as_quantitative",
                                        kind, "quantitative kinds only", None,
                                        "schematic/model/qualitative object used with a numeric claim (rule A08)"))
    return records, findings


def _quantitative_numbers(text: str, object_id: str) -> list[dict[str, Any]]:
    """Numbers that are actual values, not figure/table identifiers."""
    out: list[dict[str, Any]] = []
    oid_num = re.sub(r"\D", "", object_id or "")
    for m in C.NUM_RE.finditer(text or ""):
        if m.group(0) == oid_num:
            continue
        before = (text or "")[max(0, m.start() - 24) : m.start()]
        if re.search(r"(?i)(fig(ure)?|table|图|表|eq(uation)?|公式)\s*$", before):
            continue
        out.append({"value": m.group(0)})
    return out


def _norm_id(value: str) -> str:
    s = C.normalize_ws(str(value)).casefold()
    s = s.replace("fig.", "figure").replace("fig ", "figure ")
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s)
    return s


def check_template(build: dict[str, Any] | None, policy: dict[str, Any]) -> list[dict[str, Any]]:
    if not build:
        return [finding("template_constraint", None, "not_checked", "deck-build", "",
                        "build.py run", None, "deck not built yet; template constraint not verified")]
    out: list[dict[str, Any]] = []
    if build.get("generated_template"):
        out.append(finding("template_constraint", None, "not_applicable", "template",
                           "none provided", "a supplied master/layout template", None,
                           "no template was supplied; a generated 16:9 template was materialised (rule A11)"))
    changed = build.get("preserved_parts_changed") or []
    missing = build.get("preserved_parts_missing") or []
    if changed or missing:
        out.append(finding("template_constraint", None, "partial", "preserved_parts",
                           changed + missing, "all preserved parts byte-identical", None, ""))
    else:
        out.append(finding("template_constraint", None, "pass", "preserved_parts",
                           "unchanged", "all preserved parts byte-identical", None, ""))
    for d in build.get("layout_decisions", []):
        if d.get("fallback"):
            out.append(finding("template_constraint", d.get("slide"), "partial", "layout_fallback",
                               d.get("selected"), d.get("requested") or "preference", None,
                               "requested layout not present; closest existing layout used and recorded"))
    for ov in build.get("overflow", []):
        out.append(finding("template_constraint", ov.get("slide"), "partial", ov.get("limit_key", "overflow_ratio"),
                           ov.get("ratio"), ov.get("limit"), ov.get("limit_key"),
                           "estimated overflow: shorten content or change layout; never shrink below the font floor"))
    fonts = build.get("fonts", {})
    if fonts.get("body_pt", 0) < policy["thresholds"]["min_body_font_pt"]:
        out.append(finding("template_constraint", None, "partial", "min_body_font_pt", fonts.get("body_pt"),
                           policy["thresholds"]["min_body_font_pt"], "min_body_font_pt", ""))
    return out


def check_render(manifest: dict[str, Any] | None, build: dict[str, Any] | None,
                 policy: dict[str, Any]) -> list[dict[str, Any]]:
    if not manifest:
        return [finding("export_render", None, "not_checked", "render-manifest", "",
                        "a PDF plus one PNG per slide", None, "deck not rendered yet")]
    out: list[dict[str, Any]] = []
    th = policy["thresholds"]
    parity = manifest.get("parity", {})
    ok = (parity.get("slide_count") == parity.get("pdf_pages") == parity.get("png_previews")
          and (parity.get("slide_count") or 0) > 0)
    out.append(finding("export_render", None, "pass" if ok else "partial", "parity",
                       [parity.get("slide_count"), parity.get("pdf_pages"), parity.get("png_previews")],
                       "slide_count == pdf_pages == png_previews", None, ""))
    if (manifest.get("pdf_bytes") or 0) < th["min_render_pdf_bytes"]:
        out.append(finding("export_render", None, "partial", "min_render_pdf_bytes",
                           manifest.get("pdf_bytes"), th["min_render_pdf_bytes"], "min_render_pdf_bytes", ""))
    for warning in manifest.get("known_limitations", []):
        out.append(finding("export_render", None, "partial", "render_backend", warning, "tool-fidelity render", None, ""))
    return out


def coverage_of(findings: list[dict[str, Any]], policy: dict[str, Any],
                plan: dict[str, Any], paper: dict[str, Any], stage: str = "bundle") -> dict[str, Any]:
    six = policy["six_elements"]
    statuses: dict[str, list[str]] = {k: [] for k in six["keys"]}
    for f in findings:
        scope = f.get("scope")
        if scope in statuses:
            statuses[scope].append(f["status"])
    required = policy["slide_types"]["required_for_mainline"]
    present = [s["slide_type"] for s in plan.get("slides", [])]
    if present and paper.get("page_count"):
        first_ok = present[0] == policy["slide_types"]["first_slide_type"]
        last_ok = policy["slide_types"]["last_slide_type"] in present
        order_ok = True
        seq = policy["slide_types"]["mainline_sequence"]
        seen = -1
        for t in present:
            if t in seq:
                if seq.index(t) < seen:
                    order_ok = False
                seen = max(seen, seq.index(t))
        required_ok = set(required) - {"limitation"} <= set(present)
        statuses["main_line"].append("pass" if (first_ok and last_ok and order_ok and required_ok) else "partial")
    else:
        statuses["main_line"].append("missing")
    summary: dict[str, Any] = {"elements": {}, "coverage": 0.0}
    counted = 0
    passed = 0
    for key in six["keys"]:
        if key in ("template_constraint", "export_render") and stage == "plan":
            summary["elements"][key] = {"status": "not_applicable",
                                        "zh": six["zh_label"][key], "check": six["element_checks"][key],
                                        "findings": 0,
                                        "note": "verified after build.py / render.py"}
            continue
        st = statuses[key] or (["pass"] if plan.get("slides") else ["missing"])
        if all(s == "not_applicable" for s in st):
            summary["elements"][key] = {"status": "not_applicable",
                                        "zh": six["zh_label"][key], "check": six["element_checks"][key],
                                        "findings": 0}
            continue
        worst = C.worst_status([s for s in st if s != "not_applicable"],
                               order=("missing", "partial", "not_checked", "pass"))
        if worst == "not_checked":
            worst = "partial"
        counted += 1
        if worst == "pass":
            passed += 1
        summary["elements"][key] = {"status": worst, "zh": six["zh_label"][key],
                                    "check": six["element_checks"][key],
                                    "findings": sum(1 for f in findings if f.get("scope") == key)}
    coverage = passed / counted if counted else 0.0
    summary["coverage"] = round(coverage, 3)
    grade_th = policy["coverage"]
    parts = plan.get("slides") or []
    if not parts and not paper.get("page_count"):
        summary["deck_grade"] = "insufficient_source"
    elif coverage >= policy["thresholds"]["coverage_floor_pass"]:
        summary["deck_grade"] = "ready"
    else:
        summary["deck_grade"] = "review"
    summary["deck_grade_zh"] = policy["coverage"]["deck_grade_zh"][summary["deck_grade"]]
    return summary


def page_gold_standard(plan: dict[str, Any], records: list[dict[str, Any]],
                       policy: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for slide, rec in zip(plan.get("slides", []), records):
        checks = []
        for src in rec["sources"]:
            checks.append({"check": "evidence_slice", "source_id": src.get("id"),
                           "locator": src.get("locator"), "quote": src.get("quote"),
                           "verification": (src.get("verification") or {}).get("state"),
                           "credit": (src.get("verification") or {}).get("credit")})
        for ref in slide.get("figure_refs") or []:
            checks.append({"check": "figure_migration", "object_id": ref.get("object_id"),
                           "kind": ref.get("kind"), "locator": ref.get("locator"),
                           "migration_state": ref.get("migration_state")})
        expected = {
            "title": "one claim, <= title budget, states the page's message",
            "motivation": "the paper's own problem/gap, no invented motivation",
            "method": "method names and conditions exactly as written",
            "figure-explanation": "one figure/table claim with preserved id, units and caption conditions",
            "result": "main result; numbers and units match the cited slice",
            "limitation": "the paper's own limits, or an explicit abstention record",
            "conclusion": "no claim beyond the paper's conclusion",
        }.get(slide.get("slide_type"), "one claim with a locatable source")
        out.append({
            "slide": slide["index"], "slide_type": slide["slide_type"],
            "claim": slide.get("claim"), "claim_kind": slide.get("claim_kind"),
            "acceptance": ("an explicit abstention page: the material does not state this; the page says so "
                           "and the probes are listed")
                          if slide.get("abstention_page") else expected,
            "required_locators": [s.get("locator") for s in rec["sources"]],
            "required_objects": [r.get("object_id") for r in slide.get("figure_refs") or []],
            "checks": checks,
            "status": ("abstention" if slide.get("abstention_page") else
                       ("pass" if (rec["mean_credit"] >= 0.6 and checks) else
                        ("partial" if checks else "not_checked"))),
            "reviewer_note_zh": "复核者按 locator 重开源文件，逐条比对 quote 与页内主张；数值与单位逐字核对。",
        })
    return out


# ---------------------------------------------------------------- run

def run(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    stage = getattr(args, "stage", "bundle")
    work = Path(args.work)
    output = Path(args.output)
    profile = C.read_json(work / "case-profile.json", {}) or {}
    paper = C.read_json(work / "paper-index.json", {}) or {}
    plan_path = Path(args.fix_plan) if args.fix_plan else work / "slide-plan.json"
    plan = C.read_json(plan_path, {}) or {}
    pages = (C.read_json(work / "paper-pages.json", {}) or {}).get("pages", [])
    build = C.read_json(work / "deck-build.json", {})
    manifest = C.read_json(output / "render-manifest.json", {})
    source_index = C.read_json(work / "source-index.json", {}) or {}

    findings: list[dict[str, Any]] = []
    records, ev_findings = check_evidence(plan, pages, policy)
    findings += ev_findings
    findings += check_text_rules(plan, profile, policy)
    findings += check_numbers(plan, records, paper, policy)
    fig_records, fig_findings = check_figures(plan, paper, policy)
    findings += fig_findings
    if stage != "plan":
        findings += check_template(build, policy)
        findings += check_render(manifest, build, policy)
    preservation, pres_findings = check_source_units(plan, work, policy)
    findings += pres_findings
    C.write_json(work / "content-preservation.json", preservation)

    evidence_map = {
        "schema": "evidence-map/v1",
        "case_id": profile.get("case_id"),
        "input_signature": source_index.get("input_signature"),
        "slides": records,
        "evidence_rules": {"verbatim_required_for": policy["evidence_rules"]["verbatim_required_for"],
                           "verification_states": policy["evidence_rules"]["verification_states"],
                           "met_tier_max": policy["thresholds"]["met_tier_max"]},
        "note_zh": "每页主张 -> locator -> 原文切片 -> 独立重定位结果；not_found/verified_moved 一律封顶为待复核。",
    }
    gold = {"schema": "page-gold-standard/v1", "case_id": profile.get("case_id"),
            "pages": page_gold_standard(plan, records, policy),
            "note_zh": "页级金标准：每页可接受的主张、必须存在的定位与对象、以及复核方式。"}
    fidelity = {"schema": "fidelity-audit/v1", "case_id": profile.get("case_id"),
                "numeric_findings": [f for f in findings if f.get("field") in
                                     ("number_on_page", "unit_on_page", "derivation")],
                "figure_records": fig_records,
                "schematic_as_quantitative_flagged": sum(1 for r in fig_records if r.get("schematic_flag")),
                "objects_quantitative": [r for r in fig_records if r.get("quantitative_use")],
                "objects_non_quantitative": [r for r in fig_records if not r.get("quantitative_use")],
                "note_zh": "数字与单位必须挂在被引切片上；示意图/模型图/定性图片不得作为量化结论的证据（规则 A08）。"}

    coverage = coverage_of(findings, policy, plan, paper, stage=args.stage)
    counts = {s: sum(1 for f in findings if f["status"] == s) for s in
              ("pass", "partial", "missing", "not_checked", "not_applicable")}
    review_items = [f for f in findings if f["status"] in ("partial", "missing", "not_checked")]
    verdict = "clean" if not review_items else "review"
    advisory = {
        "schema": "advisory-report/v1",
        "case_id": profile.get("case_id"),
        "review_verdict": verdict,
        "review_verdict_zh": policy["coverage"]["review_verdict_zh"][verdict],
        "counts": counts,
        "six_elements": coverage["elements"],
        "coverage": coverage["coverage"],
        "deck_grade": coverage["deck_grade"],
        "findings": findings,
        "review_items": review_items,
        "advisory_note_zh": "本报告是顾问层：没有任何闸门、没有 blocking_issues、脚本恒 exit 0。partial 是提示，不是拒答。",
    }
    validation = {
        "schema": "validation-report/v1",
        "case_id": profile.get("case_id"),
        "advisory_only": True,
        "review_verdict": verdict,
        "six_element_coverage": coverage,
        "finding_counts": counts,
        "review_items": review_items,
        "blocking_gate": None,
        "note_zh": "技术自检不代表科学正确；页级科学复核仍由 page-gold-standard.json 承担。",
    }
    C.write_json(work / "advisory-report.json", advisory)
    C.write_json(output / "validation-report.json", validation)
    C.write_json(output / "evidence-map.json", evidence_map)
    C.write_json(output / "page-gold-standard.json", gold)
    C.write_json(output / "fidelity-audit.json", fidelity)
    return {"status": "checked", "review_verdict": verdict, "coverage": coverage["coverage"],
            "deck_grade": coverage["deck_grade"], "counts": counts,
            "slides": len(records), "figure_records": len(fig_records),
            "review_items": len(review_items)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--fix-plan", help="plan to check (default: /app/work/slide-plan.json)")
    ap.add_argument("--stage", choices=["plan", "bundle"], default="bundle",
                    help="plan: template/render elements are verified after build/render")
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "check-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
