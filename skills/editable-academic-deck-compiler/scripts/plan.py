#!/usr/bin/env python3
"""plan.py -- page-level plan: one claim per page, locator + verbatim slice, notes separated.

  python3 scripts/plan.py --work /app/work --output /app/output
  python3 scripts/plan.py --work /app/work --output /app/output --plan /app/work/agent-plan.json

Every emitted slice is taken FROM the material text (never paraphrased), and is
re-verified independently by evidence_check.py. Machine-checkable text rules all
report their basis as {field, offending value, limit}. Always exit 0 (rule A06).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import raster                                         # noqa: E402

SECTION_KEYWORDS = {
    "background": ["background", "introduction", "motivation", "problem", "背景", "引言", "研究问题",
                   "问题", "动机"],
    "methods": ["method", "approach", "materials and methods", "experiment", "方法", "材料与方法",
                "实验", "模型", "设计"],
    "results_figure": ["results", "finding", "结果", "发现", "实验数据", "结果与讨论"],
    "limitations": ["limitation", "discussion", "caveat", "局限", "限制", "讨论", "不足"],
    "conclusion": ["conclusion", "concluding", "summary", "outlook", "结论", "总结", "展望"],
}
FIGURE_KIND_HINTS = [
    ("measured_data", [r"误差", r"曲线", r"趋势", r"mean", r"median", r"distribution", r"rate",
                       r"误差", r"时间序列", r"concentration", r"accuracy", r"rmse", r"误差率"]),
    ("schematic_vector", [r"示意", r"schematic", r"workflow", r"流程", r"装置", r"框架",
                          r"architecture", r"pipeline", r"diagram"]),
    ("raster_photo", [r"显微", r"micrograph", r"photo", r"sem", r"tem", r"gel", r"图像", r"照片",
                      r"imaging"]),
    ("equation", [r"公式", r"equation", r"式\s*\\?\(", r"theorem"]),
]


def guess_figure_kind(text: str) -> str:
    lowered = text.lower()
    for kind, patterns in FIGURE_KIND_HINTS:
        if any(re.search(pattern, lowered, re.I) for pattern in patterns):
            return kind
    return "unknown"


def classify_section(section: str) -> str:
    lowered = (section or "").lower()
    for slide_type, keywords in SECTION_KEYWORDS.items():
        if any(keyword.lower() in lowered for keyword in keywords):
            return slide_type
    return "content"


def best_scope_text(material: dict, scope: str) -> str:
    scopes = material.get("scopes") or {}
    if scope in scopes:
        return scopes[scope]
    return ""


def build_draft(material: dict, workorder: dict, policy: dict) -> dict:
    """Deterministic draft: real slices only, notes separated, taxonomy-typed pages."""
    limits = policy.get("thresholds", {})
    taxonomy = {t["slide_type"]: t for t in policy.get("slide_taxonomy", [])}
    units = material.get("units") or []
    slide_count = int(workorder.get("slide_count") or 0)
    if slide_count <= 0:
        slide_count = 8
        workorder["slide_count_assumed"] = slide_count
    duration = int(workorder.get("duration_seconds") or 0)
    per_page = max(int(limits.get("time_min_page_s", 20)),
                   int(round((duration or slide_count * int(limits.get("time_per_content_page_s", 75)))
                             / max(1, slide_count))))
    required = list(workorder.get("required_sections") or [])
    required_types = [t for t in required if t in taxonomy] or \
        ["title", "agenda", "background", "methods", "results_figure", "limitations", "conclusion"]
    section_units: dict[str, list[dict]] = {}
    for unit in units:
        section_units.setdefault(classify_section(unit.get("section", "")), []).append(unit)
    figure_units = [u for u in units if u.get("kind") == "figure_caption"]
    table_units = [u for u in units if u.get("kind") in ("table_row", "table_caption")]
    numeric_units = [u for u in units if re.search(r"\d", u.get("text", ""))]
    paper = material.get("paper") or {}

    def slice_from(unit: dict, index: int = 0) -> str:
        return dc.slice_at(unit["text"], min(index, max(0, len(unit["text"]) - 1)), policy)

    pages: list[dict] = []
    minimum_quote = int(limits.get("quote_min_chars", 24))

    def quotable(pool: list[dict]) -> list[dict]:
        """Units long enough to carry a verifiable verbatim slice; headings last."""
        good = [u for u in pool if u.get("kind") != "section_heading"
                and len(u.get("text", "")) >= minimum_quote]
        for unit in good:
            if unit.get("kind") in ("table_row", "table_header", "figure_caption", "table_caption"):
                unit = unit
        headings = [u for u in pool if u.get("kind") == "section_heading"]
        return good + headings or list(pool)

    title = str(workorder.get("title") or "")
    if not title:
        headings = [u for u in units if u.get("kind") == "section_heading"]
        title = (headings[0]["text"] if headings else
                 str(pathlib.Path(paper.get("path") or "study").stem))
    title = dc.clip_text(title, int(limits.get("title_max_chars", 64)))

    def add_page(slide_type: str, claim: str, bullets: list[dict], sources: list[dict],
                 notes: dict, figures: list[dict] | None = None, **extra) -> None:
        role = taxonomy.get(slide_type, {}).get("role", "content")
        warnings=[]
        for bullet in bullets:
            text=bullet.get('text','')
            conflicts=dc.threshold_conflicts(text)
            if conflicts:
                warnings.extend(conflicts)
                bullet['text']=dc.clip_text('原文待核：'+text,int(limits.get('bullet_max_chars',120)))
        if warnings:
            notes=dict(notes)
            notes['caveat']='百分数与达标表述不符，请核对原始比较符号及阈值：'+'；'.join(warnings)+'。'+str(notes.get('caveat') or '')
            extra['threshold_review']=warnings
        pages.append({"index": len(pages) + 1, "slide_type": slide_type, "role": role,
                      "title": extra.pop("page_title", title if slide_type in
                                         ("title", "agenda") else dc.clip_text(claim,40)),
                      "claim": claim, "claim_kind": extra.pop("claim_kind", "reported_fact"),
                      "bullets": bullets, "figure_refs": figures or [], "sources": sources,
                      "speaker_notes": notes, "time_seconds": per_page,
                      "autofilled": extra.pop("autofilled", False), **extra})

    first_unit = (quotable([u for u in units if u.get("text")])[0] if units else None)
    add_page("title", title, [{"text": title, "level": 0}],
             [{"id": "S0", "locator": first_unit["locator"],
               "quote": slice_from(first_unit) if first_unit else "",
               "kind": "reported_fact", "unit_id": first_unit["unit_id"] if first_unit else "",
               "tier": first_unit.get("tier", 2) if first_unit else 4}] if first_unit else [],
             {"explain": "报告主题与范围。", "transition": "先说明为什么这个问题重要。",
              "caveat": "标题取自材料中最早的小节标题。", "emphasis": ""},
             page_title=title, claim_kind="interpretation")

    add_page("agenda", "汇报路线：问题 → 方法 → 结果 → 限制 → 结论",
             [{"text": "研究问题与动机", "level": 0}, {"text": "方法与数据", "level": 0},
              {"text": "关键结果", "level": 0}, {"text": "限制与不确定性", "level": 0},
              {"text": "结论", "level": 0}],
             [], {"explain": "给出讲解顺序，便于听众跟上。", "transition": "从研究问题开始。",
                  "caveat": "", "emphasis": ""}, claim_kind="interpretation")

    def pick(section_type: str, pool: list[dict], count: int) -> list[dict]:
        pool = quotable(pool)
        if pool:
            return pool[:count]
        fallback = quotable(section_units.get(section_type) or numeric_units or units)
        return fallback[:count]

    counter = 0

    def emit_content(section_type: str, pool: list[dict], figures: list[dict] | None = None,
                     extra_notes: str = "") -> None:
        nonlocal counter
        chosen = [u for u in quotable([u for u in pool if u.get("text")])
                  if u.get("kind") != "section_heading"][:3]
        if not chosen:
            chosen = [u for u in quotable(units) if u.get("kind") != "section_heading"][:1]
        if not chosen:
            return
        captions = pool_captions = [u for u in quotable(pool)
                                    if u.get("kind") in ("figure_caption", "table_caption")]
        tables = [u for u in chosen if u.get("kind") in ("table_row", "table_header")]
        if captions:
            chosen = captions[:1] + [u for u in chosen if u not in captions[:1]]
        elif tables:
            chosen = tables[:3]
        counter += 1
        primary = chosen[0]
        heading = next((u["text"] for u in units
                        if u.get("kind") == "section_heading"
                        and u.get("section") == primary.get("section")), "") \
            or str(primary.get("section") or "")
        claim = slice_from(primary)
        bullets = []
        for unit in chosen:
            text = slice_from(unit)  # show the same passage that the source map cites
            bullets.append({"text": dc.clip_text(text, int(limits.get("bullet_max_chars", 120))),
                            "level": 0, "source_refs": [unit["unit_id"]]})
        bullets = bullets[:int(limits.get("bullets_per_page_max", 7))]
        sources = [{"id": "S%d.%d" % (len(pages) + 1, position + 1),
                    "locator": unit["locator"], "quote": slice_from(unit),
                    "kind": "reported_fact", "unit_id": unit["unit_id"],
                    "tier": unit.get("tier", 2)} for position, unit in enumerate(chosen)]
        add_page(section_type, claim, bullets, sources,
                 {"explain": "本页只讲一条主张：%s" % dc.clip_text(claim,60),
                  "transition": extra_notes or "进入下一页。", "caveat": "",
                  "emphasis": ""},
                 figures or [],
                 page_title=dc.clip_text(heading or claim, int(limits.get("title_max_chars", 64))))

    emit_content("background", pick("background", section_units.get("background", []), 3))
    emit_content("methods", pick("methods", section_units.get("methods", []), 3))

    figure_pool = figure_units or [u for u in numeric_units if re.search(r"[0-9]", u["text"])]
    figure_refs = []
    if figure_pool:
        caption_unit = figure_pool[0]
        figure_refs.append({"object_id": _figure_id(caption_unit["text"]),
                            "kind": guess_figure_kind(caption_unit["text"]),
                            "caption": dc.clip_text(caption_unit["text"],200),
                            "locator": caption_unit["locator"],
                            "migration_state": "pending"})
        emit_content("results_figure", figure_pool[:3], figure_refs,
                     "下一页把数据换成表格/图表以便核对。")

    table_pool = table_units
    if table_pool:
        emit_content("results_table", table_pool[:3])

    remaining_required = [t for t in required_types
                          if t not in ("title", "agenda")
                          and not any(page["slide_type"] == t for page in pages)]
    if table_pool and slide_count >= len(pages) + len(remaining_required) + 1:
        caption_unit = next((u for u in table_pool if u.get("kind") == "table_caption"),
                            table_pool[0]) if table_pool else None
        rows_units = [u for u in table_pool if u.get("kind") == "table_row" and u.get("scope")==caption_unit.get("scope")][:int(limits.get("bullets_per_page_max", 7))] if table_pool else []
        if caption_unit and rows_units:
            claim = slice_from(caption_unit)
            bullets = [{"text": dc.clip_text(slice_from(u),
                                               int(limits.get("bullet_max_chars", 120))),
                        "level": 0, "source_refs": [u["unit_id"]]} for u in rows_units]
            sources = [{"id": "S%d.1" % (len(pages) + 1), "locator": caption_unit["locator"],
                        "quote": slice_from(caption_unit), "kind": "reported_fact",
                        "unit_id": caption_unit["unit_id"], "tier": caption_unit.get("tier", 1)}]
            sources += [{"id": "S%d.%d" % (len(pages) + 1, position + 2), "locator": unit["locator"],
                         "quote": slice_from(unit), "kind": "reported_fact",
                         "unit_id": unit["unit_id"], "tier": unit.get("tier", 1)}
                        for position, unit in enumerate(rows_units)]
            add_page("results_chart", claim, bullets, sources,
                     {"explain": "把同一批读数画成可编辑图表，方便听众看出差异。",
                      "transition": "下一页核对限制与不确定性。", "caveat": "", "emphasis": ""},
                     [{"object_id": _figure_id(caption_unit["text"]), "kind": "measured_data",
                       "caption": dc.clip_text(caption_unit["text"],200), "locator": caption_unit["locator"],
                       "migration_state": "pending"}],
                     page_title=dc.clip_text("数据图：" + caption_unit["text"],
                                             int(limits.get("title_max_chars", 64))))

    if len(pages) < len(required_types) or required_types:
        for required_type in required_types:
            if required_type in ("title", "agenda"):
                continue
            if any(p["slide_type"] == required_type for p in pages):
                continue
            if required_type == "results_figure" and not figure_pool:
                add_page("results_figure", "材料未提供可迁移的图；本页保留图位并按 workorder 记缺口。",
                         [{"text": "材料缺图：留定位与标注缺口，不替换无关图片。", "level": 0}],
                         [], {"explain": "明确说明缺图，而不是放占位图冒充结果。",
                              "transition": "", "caveat": "缺图是不可判定项，不是缺陷。",
                              "emphasis": ""}, claim_kind="unknown",
                         open_gap={"kind": "labelled_gap",
                                   "reason": "material contains no figure caption or figure image"})
                continue
            pool = section_units.get(required_type) or numeric_units or table_pool or figure_pool
            emit_content(required_type, pool[:3], None)
    if not any(p["slide_type"] == "limitations" for p in pages):
        emit_content("limitations", pick("limitations", section_units.get("limitations", []), 3))
    if not any(p["slide_type"] == "conclusion" for p in pages):
        emit_content("conclusion", pick("conclusion", section_units.get("conclusion", []), 3))

    guard = 0
    while len(pages) < slide_count and guard < 16:          # bounded filler, never spins
        guard += 1
        before = len(pages)
        pool = units[(len(pages) * 2) % max(1, len(units)):][:3] or units[:3]
        emit_content("content", pool)
        if len(pages) == before:
            break
    if len(pages) > slide_count:
        priority = [p for p in pages if p["slide_type"] not in ("content", "comparison")]
        rest = [p for p in pages if p["slide_type"] in ("content", "comparison")]
        pages = (priority + rest)[:slide_count]
    for index, page in enumerate(pages, start=1):
        page["index"] = index
    cited = {ref["unit_id"] for page in pages for ref in page.get("sources", [])
             if ref.get("unit_id")}
    omissions = [{"unit_id": unit["unit_id"],
                  "reason": "not selected by the deterministic draft; available for the agent to promote"}
                 for unit in units if unit["unit_id"] not in cited][:400]
    return {"deck_id": str(workorder.get("case_id") or "deck"),
            "mode": workorder.get("mode", "generate"),
            "language": workorder.get("language", ""), "audience": workorder.get("audience", ""),
            "duration_seconds": duration, "slide_count": slide_count, "slides": pages,
            "omissions": omissions, "draft": True}


def _figure_id(text: str) -> str:
    match = re.search(r"(?:figure|fig\.?|图)\s*(\d+[a-z]?)", str(text), re.I)
    return "Figure %s" % match.group(1) if match else "Figure (unlabelled)"


def validate_plan(plan: dict, material: dict, workorder: dict, policy: dict) -> dict:
    """Normalise + machine-check the plan; every issue carries an attributed basis."""
    limits = policy.get("thresholds", {})
    taxonomy = {t["slide_type"]: t for t in policy.get("slide_taxonomy", [])}
    claim_kinds = policy.get("claim_kinds", {})
    issues: list[dict] = []
    full_text = material.get("full_text", "")
    scopes = material.get("scopes") or {}
    notes_text_check = []

    slides = plan.get("slides") or []
    seen_types = set()
    for position, slide in enumerate(slides, start=1):
        slide["index"] = position
        slide_type = str(slide.get("slide_type") or "")
        if slide_type not in taxonomy:
            original = slide_type
            slide["slide_type"] = "content"
            slide["role"] = taxonomy["content"]["role"]
            slide["taxonomy_note"] = ("unknown slide_type mapped onto the published taxonomy: %r"
                                      % original)
            issues.append({"page": position, "field": "slide_type", "value": original,
                           "limit": sorted(taxonomy), "rule": "taxonomy_membership",
                           "finding_type": "taxonomy_violation"})
        else:
            slide["role"] = taxonomy[slide_type]["role"]
        seen_types.add(slide["slide_type"])
        title = str(slide.get("title") or "")
        title_limit = int(limits.get("title_max_chars", 64))
        if len(title) > title_limit:
            issues.append({"page": position, "field": "title_chars", "value": len(title),
                           "limit": title_limit, "rule": "title_max_chars"})
        claim = str(slide.get("claim") or "").strip()
        claim_limit = int(limits.get("claim_max_chars", 180))
        if len(claim) > claim_limit:
            issues.append({"page": position, "field": "claim_chars", "value": len(claim),
                           "limit": claim_limit, "rule": "claim_max_chars"})
        countable = re.sub(r"(?:figure|fig\.?|table|图|表)\s*\d+[a-z]?\.", "", claim, flags=re.I)
        countable = countable.split("——")[0]
        sentence_count = len(re.findall(r"。(?!\u3000)", countable)) + \
            len(re.findall(r"(?<![\dA-Z])\.\s", countable))
        multi_claim = (sentence_count > 1 and slide["slide_type"] not in ("title", "content")
                       and claim.count("|") < 2)
        if multi_claim:
            issues.append({"page": position, "field": "claim_sentences", "value": sentence_count,
                           "limit": 1, "rule": "single_claim_per_page",
                           "finding_type": "taxonomy_violation"})
        claim_kind = str(slide.get("claim_kind") or "reported_fact")
        if claim_kind not in claim_kinds:
            issues.append({"page": position, "field": "claim_kind", "value": claim_kind,
                           "limit": sorted(claim_kinds), "rule": "claim_kind_membership"})
            slide["claim_kind"] = "reported_fact"
        bullets = slide.get("bullets") or []
        bullet_limit = int(limits.get("bullet_max_chars", 120))
        bullets_max = int(limits.get("bullets_per_page_max", 7))
        for index, bullet in enumerate(bullets):
            text = str(bullet.get("text") or "")
            if len(text) > bullet_limit:
                issues.append({"page": position, "field": "bullet_chars", "value": len(text),
                               "limit": bullet_limit, "rule": "bullet_max_chars",
                               "item": index})
            level = int(bullet.get("level", 0) or 0)
            hierarchy = int(limits.get("hierarchy_levels_max", 2))
            if level > hierarchy:
                issues.append({"page": position, "field": "bullet_level", "value": level,
                               "limit": hierarchy, "rule": "hierarchy_levels_max",
                               "item": index})
        if len(bullets) > bullets_max:
            issues.append({"page": position, "field": "bullet_count", "value": len(bullets),
                           "limit": bullets_max, "rule": "bullets_per_page_max"})
        if slide_type == "title" and bullets:
            pass
        notes = slide.get("speaker_notes")
        if isinstance(notes, str):
            notes = {"explain": notes}
            slide["speaker_notes"] = notes
        if not isinstance(notes, dict):
            notes = {}
            slide["speaker_notes"] = notes
        notes_text = "\n".join(str(v) for v in notes.values() if v)
        notes_limit = int(limits.get("notes_max_chars", 1200))
        if len(notes_text) > notes_limit:
            issues.append({"page": position, "field": "notes_chars", "value": len(notes_text),
                           "limit": notes_limit, "rule": "notes_max_chars"})
        if not notes_text.strip():
            issues.append({"page": position, "field": "speaker_notes", "value": "", "limit": "non-empty",
                           "rule": "notes_present"})
        notes_text_check.append({"page": position, "chars": len(notes_text)})
        # evidence re-verification (three-state semantics)
        sources = slide.get("sources") or []
        checks = []
        for ref in sources:
            locator = str(ref.get("locator") or "")
            scope = scopes.get(locator.split("¶")[0], "")
            if not scope:
                scope = best_match_scope(scopes, locator)
            result = dc.quote_check(str(ref.get("quote") or ""), scope, full_text, policy)
            ref["quote_check"] = result["state"]
            checks.append({"id": ref.get("id"), "locator": locator,
                           "quote_check": result["state"], "tier": ref.get("tier", 2),
                           "reason": result.get("reason")})
            if result["state"] in ("misplaced", "not_found", "unverifiable"):
                issues.append({"page": position, "field": "quote_check", "value": result["state"],
                               "limit": "verified", "rule": "quote_must_be_verbatim_slice",
                               "locator": locator, "finding_type": "unsupported_claim"})
        slide["sources"] = sources
        slide["evidence_checks"] = checks
        if claim_kind in ("reported_fact", "derived_value") and not sources:
            issues.append({"page": position, "field": "sources", "value": 0, "limit": 1,
                           "rule": "claim_needs_locator", "finding_type": "unsupported_claim"})
        slide["time_seconds"] = int(slide.get("time_seconds") or
                                    limits.get("time_per_content_page_s", 75))
    # time budget
    duration = int(workorder.get("duration_seconds") or 0)
    total_time = sum(int(s.get("time_seconds") or 0) for s in slides)
    tolerance = int(limits.get("time_total_tolerance_s", 30))
    if duration and total_time < duration - tolerance:
        issues.append({"page": 0, "field": "total_time_seconds", "value": total_time,
                       "limit": duration - tolerance, "rule": "time_budget"})
    # required sections
    for required in (workorder.get("required_sections") or []):
        if required in taxonomy and required not in seen_types:
            issues.append({"page": 0, "field": "required_section", "value": required,
                           "limit": "present", "rule": "required_sections",
                           "finding_type": "structure_deviation"})
    slide_count = int(workorder.get("slide_count") or 0)
    if slide_count and len(slides) != slide_count:
        issues.append({"page": 0, "field": "slide_count", "value": len(slides), "limit": slide_count,
                       "rule": "fixed_slide_count", "finding_type": "structure_deviation"})
    precedence = policy.get("slide_taxonomy", [])
    order_index = {t["slide_type"]: i for i, t in enumerate(precedence)}
    positions = [order_index.get(s["slide_type"], 99) for s in slides]
    inversions = sum(1 for i in range(len(positions) - 1) if positions[i] > positions[i + 1])
    if inversions > 0 and len(slides) > 3:
        issues.append({"page": 0, "field": "page_order_inversions", "value": inversions,
                       "limit": 0, "rule": "narrative_order"})
    return {"issues": issues, "issue_count": len(issues), "notes": notes_text_check,
            "slide_count": len(slides), "total_time_seconds": total_time,
            "issue_fields": sorted({i["field"] for i in issues})}


def best_match_scope(scopes: dict, locator: str) -> str:
    if locator in scopes:
        return scopes[locator]
    key = locator.split("#")[-1].split("¶")[0]
    for scope, body in scopes.items():
        if scope.endswith(key):
            return body
    for scope, body in scopes.items():
        if key and key in scope:
            return body
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Page-level plan (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--plan", default=None, help="agent-authored plan to normalise")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    work = pathlib.Path(args.work)
    output = pathlib.Path(args.output)
    material = dc.read_json(work / "material-index.json", {}) or {}
    source_index = dc.read_json(work / "source-index.json", {}) or {}
    workorder = source_index.get("workorder", {}) or {}
    plan = dc.read_json(args.plan, {}) if args.plan else dc.read_json(work / "agent-plan.json", {})
    if not plan or not plan.get("slides"):
        plan = build_draft(material, workorder, policy)
    report = validate_plan(plan, material, workorder, policy)
    plan["validation"] = report
    dc.write_json(work / "slide-plan.json", plan)
    dc.write_json(output / "slide-plan.json", plan)
    dc.write_json(work / "plan-issues.json", report)
    print(json.dumps({"pages": report["slide_count"], "issues": report["issue_count"],
                      "fields": report["issue_fields"], "plan": str(work / "slide-plan.json")},
                     ensure_ascii=False) if args.json else
          "plan: %d pages, %d machine-checked issues" % (report["slide_count"], report["issue_count"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
