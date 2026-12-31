#!/usr/bin/env python3
"""Build (or normalise) the page-level slide plan from the ingested paper index.

Deterministic first pass: every slide gets one claim, bullets shortened at clause
boundaries, verbatim source slices with locators, a figure-migration record, speaker
notes split into explain/transition/caveat, and graded abstention for anything the
paper does not support. An agent-authored plan can be passed with --plan; it is
normalised (never silently dropped) and any missing required page is filled from the
paper index with an explicit `autofilled` marker.

Advisory only: exit 0 even on empty input (the plan then records the limitation).

Usage:
  python3 scripts/plan.py --work /app/work --output /app/output
  python3 scripts/plan.py --work /app/work --output /app/output --plan /app/work/agent-plan.json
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


CLAUSE_SPLIT = re.compile(r'(?<=[，；;、。!?！？])|(?<=[.,])(?!\d)')


def shorten(text: str, limit: int) -> str:
    """Keep the original slice and avoid severing decimal/exponent tokens."""
    t = C.normalize_ws(text)
    if len(t) <= limit:
        return t
    cut = max(0,limit-1)
    ends = [m.end() for m in CLAUSE_SPLIT.finditer(t) if cut//2 < m.end() <= cut]
    if ends:
        return t[:ends[-1]].rstrip('，,；;、')+'…'
    for m in re.finditer(r'[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+−-]?\d+)?(?:\s?(?:[%‰℃°]|[a-zA-Zµμ]+)(?:/[A-Za-z]+)?)?', t):
        if m.start()<cut<m.end():
            cut=m.start()
            break
    if cut and cut<len(t) and t[cut].isalpha() and t[cut-1].isalpha() and t[cut].isascii():
        space=t.rfind(' ',0,cut)
        if space>cut//2: cut=space
    return t[:cut].rstrip(' ，,；;、')+'…'


def limits_for(kind: str, language: str, policy: dict[str, Any]) -> int:
    th = policy["thresholds"]
    if kind == "title":
        return th["title_max_chars_cjk"] if language in ("zh", "mixed") else th["title_max_chars_latin"]
    return th["bullet_max_chars_cjk"] if language in ("zh", "mixed") else th["bullet_max_chars_latin"]


def title_for(claim: str, policy: dict[str, Any], language: str) -> str:
    th = policy["thresholds"]
    limit = th["title_max_chars_cjk"] if language in ("zh", "mixed") else th["title_max_chars_latin"]
    return shorten(claim, limit).rstrip("。")


def sentence_kind(sentence: str, policy: dict[str, Any]) -> str:
    low = sentence.casefold()
    for kind, probes in policy["evidence_rules"]["probe_coverage"].items():
        if kind in ("contribution", "conclusion", "limitation"):
            continue
        if any(re.search(pat, low) for pat in probes):
            return "reported_fact"
    return "interpretation"


def pick_sentences(paper: dict[str, Any], probes: list[str], limit: int = 4,
                   exclude: set[str] | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    exclude = exclude or set()
    for row in paper.get("claims", []) + paper.get("limitations", []) + paper.get("contributions", []):
        text = row.get("text", "")
        if text in exclude:
            continue
        low = text.casefold()
        if probes and any(re.search(p, low) for p in probes):
            out.append(row)
        elif not probes:
            out.append(row)
        if len(out) >= limit:
            break
    return out


def probes_for(paper: dict[str, Any], policy: dict[str, Any], key: str) -> list[str]:
    return list(policy["evidence_rules"]["probe_coverage"].get(key, []))


def source_from(paper: dict[str, Any], sentence: dict[str, Any], sid: str,
                section: str = "") -> dict[str, Any]:
    page = sentence.get("page", 1)
    loc = f"p.{page}"
    if section:
        loc += f" {section}"
    if section == 'Conclusion':
        loc = f'p.{page}'
        for sec in paper.get('sections', []):
            if sec.get('page') == page and re.match(r'(?i)^(?:conclusions?\b|结论|总结)',sec.get('name','')):
                loc=sec.get('locator') or loc
                break
    else:
        for sec in paper.get('sections', []):
            if sec.get('page') == page:
                loc = sec.get('locator', loc)
                break
    return {"id": sid, "locator": loc, "page": page, "quote": sentence.get("text", ""),
            "kind": sentence.get("kind", "interpretation"), "section": section}


def draft_slide(slide_type: str, claim: str, paper: dict[str, Any], policy: dict[str, Any],
                language: str, sentences: list[dict[str, Any]], section: str = "",
                sid: str = "S1") -> dict[str, Any]:
    th = policy["thresholds"]
    bullet_limit = th["bullet_max_chars_cjk"] if language in ("zh", "mixed") else th["bullet_max_chars_latin"]
    bullets = []
    for s in sentences[: th["max_bullets_per_slide"]]:
        bullets.append({"text": shorten(s.get("text", ""), bullet_limit), "level": 0})
    sources = [source_from(paper, s, f"{sid}.{i+1}", section) for i, s in enumerate(sentences)]
    if not sources and claim:
        sources = [{"id": f"{sid}.1", "locator": "p.1", "page": 1, "quote": claim,
                    "kind": "interpretation", "section": section}]
    locator = (sources[0].get("locator") if sources else "the cited source") or "the cited source"
    nums = C.extract_numbers(" ".join(b["text"] for b in bullets))
    notes = {
        "explain": (f"Open by naming the page claim, then point at {locator} and explain how it "
                    "follows from the source; do not read the bullets aloud."),
        "transition": "transition",
        "emphasis": (f"say aloud: {nums[0]['value']}{nums[0]['unit']}" if nums else ""),
        "caveat": "",
        "qa_backup": f"if asked, re-open {locator} and quote the slice verbatim.",
    }
    return {
        "index": 0,
        "slide_type": slide_type,
        "role": slide_type,
        "title": title_for(claim, policy, language),
        "claim": C.normalize_ws(claim),
        "claim_kind": sentence_kind(claim, policy),
        "bullets": bullets,
        "figure_refs": [],
        "sources": sources,
        "speaker_notes": notes,
        "uncertainty": "",
        "auto": True,
    }


def build_draft(profile: dict[str, Any], paper: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    language = profile.get("language", "en")
    slide_count = int(profile.get("slide_count") or policy["thresholds"]["default_slide_count"])
    probes = policy["evidence_rules"]["probe_coverage"]
    abstract_rows = [r for r in paper.get("claims", []) if r.get("page", 9) <= 2]
    contribs = paper.get("contributions", [])
    limitations = paper.get("limitations", [])
    conclusions = list(paper.get("conclusions") or [])
    if not conclusions:
        conclusions = [r for r in paper.get("claims", [])
                       if any(re.search(p, r.get("text", "").casefold()) for p in probes["conclusion"])]
    # A section heading or a reference to a later conclusion is not a result.
    conclusions = [r for r in conclusions if r.get('text','').strip()
                   and not re.fullmatch(r'(?i)[#\d.\s]*(?:conclusions?|结论|总结)[:：.。]?', r['text'].strip())]
    direct = [r for r in conclusions if re.search(r'(?i)\b(?:in conclusion|we conclude)\b|综上|结论[:：]',r['text'])]
    if direct:conclusions=direct
    method_rows = [r for r in paper.get("claims", []) if r.get("page", 9) <= 4]
    number_rows = [r for r in paper.get("claims", []) if r.get("kind") == "reported_fact"]

    figures = [f for f in paper.get("figures", []) if f.get("kind") != "unknown"] or paper.get("figures", [])
    tables = paper.get("tables", [])

    slides: list[dict[str, Any]] = []
    title_sentence = contribs[0] if contribs else (abstract_rows[0] if abstract_rows else
                                                   (conclusions[0] if conclusions else None))
    title_claim = (title_sentence["text"] if title_sentence else
                   (paper.get("title", "") or "Paper overview"))
    s = draft_slide("title", title_claim, paper, policy, language,
                    ([title_sentence] if title_sentence else []), "Abstract", "S1")
    s["title"] = (paper.get("title") or title_claim)[: limits_for("title", language, policy)]
    s["claim"] = title_claim
    s["bullets"] = [{"text": shorten(title_claim, limits_for("bullet", language, policy)), "level": 0}]
    s["speaker_notes"] = {"explain": "Open by naming the title-slide claim, then hand over to the motivation page.",
                          "transition": "transition to motivation",
                          "emphasis": "", "caveat": "",
                          "qa_backup": "if asked, point at the paper title and the contribution sentence."}
    mot_claim = (abstract_rows[1]["text"] if len(abstract_rows) > 1 else
                 (paper.get("title", "") or title_claim))
    candidates: list[dict[str, Any]] = [s]
    candidates.append(draft_slide("motivation", mot_claim, paper, policy, language,
                                  abstract_rows[:3] or method_rows[:2], "Abstract", "S2"))
    candidates.append(draft_slide("method", (method_rows[0]["text"] if method_rows else mot_claim),
                                  paper, policy, language, method_rows[:4], "Methods", "S3"))
    for i, fig in enumerate(figures + tables, start=1):
        caption = fig.get("caption", "")
        slide = draft_slide("figure-explanation", caption, paper, policy, language,
                            [{"page": fig.get("page", 1), "text": caption,
                              "kind": "reported_fact" if fig.get("kind") in
                              policy["figure_rules"]["quantitative_evidence_kinds"] else "interpretation"}],
                            "Results", f"F{i}")
        slide["figure_refs"] = [{
            "object_id": fig.get("object_id"), "kind": fig.get("kind"),
            "caption": caption, "locator": fig.get("locator"),
            "migration_state": "reused_relabelled",
        }]
        slide["figure_path"] = None
        candidates.append(slide)
    for i, row in enumerate(number_rows[:5], start=1):
        candidates.append(draft_slide("result", row["text"], paper, policy, language, [row],
                                      "Results", f"R{i}"))
    if limitations:
        lim_slide = draft_slide("limitation", limitations[0]["text"], paper, policy, language,
                                limitations[:2], "Discussion", "L1")
    else:
        lim_slide = {
            "index": 0, "slide_type": "limitation", "role": "limitation",
            "title": "No limitations reported",
            "claim": ("The material provided does not report the study's own limitations; this page states "
                      "that explicitly instead of inventing one."),
            "claim_kind": "unknown",
            "bullets": [{"text": shorten("The material provided does not report its own limitations.",
                                            limits_for("bullet", language, policy)), "level": 0}],
            "figure_refs": [], "sources": [], "abstention_page": True,
            "speaker_notes": {"explain": "Say explicitly that the provided material does not state its limits.",
                              "transition": "transition", "emphasis": "",
                              "caveat": "Do not fill the gap with an invented limitation.",
                              "qa_backup": "Point at the abstention row in the evidence record."},
            "uncertainty": "abstention: the material does not state its own limitations", "auto": True,
        }
    candidates.append(lim_slide)
    con_claim = (conclusions[0]["text"] if conclusions else
                 (contribs[0]["text"] if contribs else title_claim))
    candidates.append(draft_slide("conclusion", con_claim, paper, policy, language,
                                  (conclusions[:3] or contribs[:2]), "Conclusion", "C1"))

    close = candidates[-1]
    if conclusions:
        summary = re.sub(r'(?i)^in conclusion,\s*|^综上[，,：:]*', '', con_claim).strip()
        if summary:
            close['title'] = title_for(summary,policy,language)
            limit = limits_for('bullet',language,policy)
            if len(summary) > limit and len(close['bullets']) < policy['thresholds']['max_bullets_per_slide']:
                split = list(re.finditer(r'(?i)\s+(?=(?:over|across|during|under|within|for|at)\s)',summary))
                pivot = next((m for m in split if m.start() <= limit and len(summary)-m.end() <= limit),None)
                if pivot:
                    close['bullets'].insert(1,{'text':summary[pivot.end():],'level':0})
                    summary = summary[:pivot.start()]
            close['bullets'][0]['text'] = shorten(summary,limit)
            if close['title'].endswith('…'):
                close['title'] = '论文结论' if language == 'zh' else 'Study conclusion'
    required_types = policy["slide_types"]["required_for_mainline"]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for cand in candidates:
        by_type.setdefault(cand["slide_type"], []).append(cand)
    keep = []
    for t in required_types:
        if by_type.get(t):
            keep.append(by_type[t][0])
    extras = [c for c in candidates if c not in keep]
    closing = [row for row in keep if row['slide_type']=='conclusion']
    body = [row for row in keep + extras if row['slide_type']!='conclusion']
    if closing and slide_count >= 2:
        keep = body[:slide_count-1] + closing[:1]
    else:
        keep = (keep+extras)[:slide_count]
    # pad to the fixed page count with additional source-supported pages, inserted before the conclusion
    used_texts = {k.get("claim") for k in keep} | {
        (s.get("sources") or [{}])[0].get("quote") for s in keep if s.get("sources")}
    pad_pool = [r for r in paper.get("sentences", []) if r.get("text") and r["text"] not in used_texts]
    num_probes = policy["evidence_rules"]["probe_coverage"]["number"]
    pad_i = 0
    while len(keep) < slide_count and pad_pool:
        row = pad_pool.pop(0)
        if not row.get("text") or len(row["text"]) < policy["thresholds"]["quote_min_chars"]:
            continue
        pad_i += 1
        ptype = "result" if any(re.search(p, row["text"].casefold()) for p in num_probes) else "motivation"
        ins = draft_slide(ptype, row["text"], paper, policy, language, [row], row.get("section", ""),
                          f"P{pad_i}")
        ins["padded"] = True
        pos = max(1, len(keep) - 1) if keep and keep[-1]["slide_type"] == "conclusion" else len(keep)
        keep.insert(pos, ins)
    slide_count_padded = len(keep) == slide_count
    for i, sl in enumerate(keep, start=1):
        sl["index"] = i
    # transitions point at the next slide
    for i, sl in enumerate(keep):
        nxt = keep[i + 1]["title"] if i + 1 < len(keep) else ""
        notes = sl.get("speaker_notes") or {}
        if not isinstance(notes, dict):
            notes = {"explain": str(notes)}
        notes.setdefault("explain", "")
        notes["transition"] = (f"transition to: {nxt}" if nxt else "close the talk and invite questions")
        if not notes.get("caveat") and sl["slide_type"] in ("figure-explanation", "result", "limitation", "conclusion"):
            notes["caveat"] = ("state the conditions and limits exactly as written in the cited source, and say what "
                               "the paper does not claim."
                               if sl["slide_type"] != "limitation" else
                               "say explicitly that these are the paper's own stated limits.")
        sl["speaker_notes"] = notes

    figure_migration = []
    for sl in keep:
        for ref in sl.get("figure_refs", []):
            figure_migration.append({
                "object_id": ref.get("object_id"), "slide": sl["index"],
                "kind": ref.get("kind"), "caption": ref.get("caption"),
                "migration_state": ref.get("migration_state", "reused_relabelled"),
                "source_locator": ref.get("locator"),
                "preserved": ["object_id", "caption", "source_locator"],
                "quantitative_use": ref.get("kind") in policy["figure_rules"]["quantitative_evidence_kinds"],
            })

    abstention: list[dict[str, Any]] = []
    if not limitations:
        abstention.append(_abstain("limitations reported by the paper", "Discussion/Limitations",
                                   policy, material_ok=paper.get("page_count", 0) > 0))
    if not number_rows:
        abstention.append(_abstain("quantitative results", "Results", policy,
                                   material_ok=paper.get("page_count", 0) > 0))
    if not (figures or tables):
        abstention.append(_abstain("figure/table evidence", "Results", policy,
                                   material_ok=paper.get("page_count", 0) > 0))
    probes_small = policy["evidence_rules"]["probe_coverage"]["sample_size"]
    if not any(re.search(p, c.get("text", "").casefold())
               for c in paper.get("claims", []) + paper.get("contributions", []) for p in probes_small):
        abstention.append(_abstain("sample size / participants", "Methods", policy,
                                   material_ok=paper.get("page_count", 0) > 0))
    if paper.get("page_count", 0) == 0:
        abstention.append(_abstain("paper text", "whole material", policy, material_ok=False))

    plan = {
        "schema": "paper-to-academic-deck-plan/v1",
        "deck_id": profile.get("case_id", "case"),
        "case_id": profile.get("case_id", "case"),
        "language": language,
        "slide_count_declared": slide_count,
        "slide_count_source": profile.get("slide_count_source"),
        "audience": profile.get("audience"),
        "duration_minutes": profile.get("duration_minutes"),
        "design_profile": paper.get("design_profile", {}),
        "slides": keep,
        "slide_count_padded": bool(slide_count_padded),
        "figure_migration": figure_migration,
        "abstention": abstention,
        "omissions": [],
        "auto": True,
    }
    return plan


def _abstain(item: str, where: str, policy: dict[str, Any], material_ok: bool) -> dict[str, Any]:
    grade = "not_stated_in_source" if material_ok else "not_checked"
    return {
        "item": item,
        "grade": grade,
        "grade_zh": policy["abstention"]["grade_zh"][grade],
        "probes_searched": ([where] if material_ok else ["material availability"]),
        "zero_hit": True,
        "material_status": "text_extracted" if material_ok else "no_text_layer",
        "note_zh": policy["abstention"]["placeholder_policy_zh"],
    }


# ---------------------------------------------------------------- normalisation

def normalise_plan(plan: dict[str, Any], profile: dict[str, Any], paper: dict[str, Any],
                   policy: dict[str, Any]) -> dict[str, Any]:
    language = plan.get("language") or profile.get("language", "en")
    role_map = policy["slide_types"]["role_to_slide_type"]
    fallback = build_draft(profile, paper, policy)
    auto_index = 0
    normalised: list[dict[str, Any]] = []
    for i, slide in enumerate(plan.get("slides", []) or [], start=1):
        if not isinstance(slide, dict):
            continue
        role = str(slide.get("role") or slide.get("slide_type") or "").lower().replace(" ", "_")
        slide_type = slide.get("slide_type") or role_map.get(role)
        if slide_type not in policy["slide_types"]["taxonomy"]:
            slide_type = _infer_type(slide)
        bullets = []
        for b in slide.get("bullets") or []:
            if isinstance(b, dict):
                bullets.append({"text": C.normalize_ws(str(b.get("text", ""))),
                                "level": int(b.get("level", 0) or 0)})
            else:
                bullets.append({"text": C.normalize_ws(str(b)), "level": 0})
        notes = slide.get("speaker_notes") or slide.get("notes") or ""
        if isinstance(notes, str):
            notes = split_notes_string(notes, bullets, policy)
        sources = []
        for k, src in enumerate(slide.get("sources") or []):
            if isinstance(src, str):
                sources.append({"id": f"S{k+1}", "locator": "unspecified", "page": 1,
                                "quote": src, "kind": "interpretation"})
            elif isinstance(src, dict):
                sources.append({
                    "id": src.get("id") or f"S{k+1}",
                    "locator": src.get("locator") or "unspecified",
                    "page": src.get("page"),
                    "quote": C.normalize_ws(str(src.get("quote", ""))),
                    "kind": src.get("kind") or slide.get("claim_kind") or "interpretation",
                    "section": src.get("section", ""),
                })
        claim = C.normalize_ws(str(slide.get("claim") or slide.get("title") or ""))
        normalised.append({
            "index": i,
            "slide_type": slide_type,
            "role": role or slide_type,
            "layout": slide.get("layout"),
            "title": C.normalize_ws(str(slide.get("title") or title_for(claim, policy, language))),
            "claim": claim,
            "claim_kind": slide.get("claim_kind") or sentence_kind(claim, policy),
            "bullets": bullets,
            "text_blocks": [C.normalize_ws(str(x)) for x in (slide.get("text_blocks") or [])],
            "blocks": [b for b in (slide.get("blocks") or []) if isinstance(b, dict)],
            "source_units": [str(u) for u in (slide.get("source_units") or []) if isinstance(u, str)],
            "table": slide.get("table") if isinstance(slide.get("table"), dict) else None,
            "figure_path": slide.get("figure_path") or slide.get("image_path"),
            "figure_refs": [r for r in (slide.get("figure_refs") or []) if isinstance(r, dict)],
            "sources": sources,
            "speaker_notes": notes,
            "uncertainty": C.normalize_ws(str(slide.get("uncertainty") or "")),
            "abstention_page": bool(slide.get("abstention_page", False)),
            "auto": bool(slide.get("auto", False)),
        })

    # fill required page types that the submitted plan omitted
    present = {s["slide_type"] for s in normalised}
    required = policy["slide_types"]["required_for_mainline"]
    for t in required:
        if t not in present:
            auto_index += 1
            src = next((x for x in fallback["slides"] if x["slide_type"] == t), None)
            if src:
                src = json.loads(json.dumps(src))
                src["index"] = len(normalised) + 1
                src["autofilled"] = True
                src["auto"] = True
                normalised.append(src)

    normalised.sort(key=lambda s: (policy["slide_types"]["mainline_sequence"].index(s["slide_type"])
                                   if s["slide_type"] in policy["slide_types"]["mainline_sequence"] else 99,
                                   s["index"]))
    slide_count = int(profile.get("slide_count") or policy["thresholds"]["default_slide_count"])
    if len(normalised) > slide_count:
        required_positions = {s["slide_type"]: j for j, s in enumerate(normalised)}
        keep_ids = []
        for t in required:
            idx = required_positions.get(t)
            if idx is not None:
                keep_ids.append(idx)
        extra = [j for j in range(len(normalised)) if j not in keep_ids]
        keep_ids += extra[: max(0, slide_count - len(keep_ids))]
        normalised = [normalised[j] for j in sorted(keep_ids)]
    for i, s in enumerate(normalised, start=1):
        s["index"] = i
    for i, s in enumerate(normalised):
        nxt = normalised[i + 1]["title"] if i + 1 < len(normalised) else ""
        notes = s["speaker_notes"]
        notes.setdefault("explain", s["claim"][:160])
        if not notes.get("transition"):
            notes["transition"] = f"transition to: {nxt}" if nxt else "close the talk"
        if not notes.get("caveat") and s["slide_type"] in ("figure-explanation", "result"):
            notes["caveat"] = "conditions/limits as stated in the cited source"

    fig_mig = plan.get("figure_migration")
    if not isinstance(fig_mig, list) or not fig_mig:
        fig_mig = []
        for s in normalised:
            for ref in s.get("figure_refs", []):
                fig_mig.append({"object_id": ref.get("object_id"), "slide": s["index"],
                                "kind": ref.get("kind"), "caption": ref.get("caption"),
                                "migration_state": ref.get("migration_state", "reused_relabelled"),
                                "source_locator": ref.get("locator"),
                                "preserved": ["object_id", "caption", "source_locator"],
                                "quantitative_use": ref.get("kind") in
                                policy["figure_rules"]["quantitative_evidence_kinds"]})
    abst = plan.get("abstention")
    if not isinstance(abst, list) or not abst:
        abst = fallback["abstention"]
    return {
        "schema": "paper-to-academic-deck-plan/v1",
        "deck_id": plan.get("deck_id") or profile.get("case_id", "case"),
        "case_id": profile.get("case_id", "case"),
        "language": language,
        "slide_count_declared": slide_count,
        "slide_count_source": profile.get("slide_count_source"),
        "audience": profile.get("audience"),
        "duration_minutes": profile.get("duration_minutes"),
        "design_profile": paper.get("design_profile", {}),
        "slides": normalised,
        "slide_count_padded": bool(plan.get("slide_count_padded", len(normalised) == slide_count)),
        "figure_migration": fig_mig,
        "abstention": abst,
        "omissions": [o for o in (plan.get("omissions") or []) if isinstance(o, dict)],
        "auto": bool(plan.get("auto", False)),
    }


def split_notes_string(notes: str, bullets: list[dict[str, Any]], policy: dict[str, Any]) -> dict[str, str]:
    out = {"explain": C.normalize_ws(notes), "transition": "", "caveat": "", "emphasis": "", "qa_backup": ""}
    parts = re.split(r"(?:\n|---)", notes)
    for p in parts:
        low = p.casefold()
        if re.search(r"transition|过渡|接下来|next", low) and not out["transition"]:
            out["transition"] = C.normalize_ws(p)
        elif re.search(r"caveat|limit|限制|注意|条件|uncertain", low) and not out["caveat"]:
            out["caveat"] = C.normalize_ws(p)
        elif re.search(r"emphasis|强调|key point", low) and not out["emphasis"]:
            out["emphasis"] = C.normalize_ws(p)
    if not out["caveat"] and len(parts) > 1 and bullets:
        out["caveat"] = C.normalize_ws(parts[-1])
    return out


def _infer_type(slide: dict[str, Any]) -> str:
    text = f"{slide.get('title','')} {slide.get('claim','')}".casefold()
    if re.search(r"limitation|限制|局限|caveat", text):
        return "limitation"
    if re.search(r"conclusion|结论|takeaway|总结|outlook", text):
        return "conclusion"
    if re.search(r"method|方法|setup|procedure|workflow|流程", text):
        return "method"
    if re.search(r"figure|图|table|表|result", text):
        return "figure-explanation"
    if slide.get("index") == 1:
        return "title"
    return "result"


def run(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    work = Path(args.work)
    output = Path(args.output)
    profile = C.read_json(work / "case-profile.json", {}) or {}
    paper = C.read_json(work / "paper-index.json", {}) or {}
    if args.plan:
        submitted = C.read_json(Path(args.plan), {}) or {}
        plan = normalise_plan(submitted, profile, paper, policy)
        mode = "normalised-agent-plan"
    else:
        plan = build_draft(profile, paper, policy)
        plan = normalise_plan(plan, profile, paper, policy)
        mode = "deterministic-draft"
    C.write_json(work / "slide-plan.json", plan)
    C.write_json(output / "slide-plan.json", plan)
    figure_migration = {"schema": "figure-migration/v1",
                        "records": plan["figure_migration"],
                        "policy_notes": policy["figure_rules"]["relabel_rules"]}
    C.write_json(work / "figure-migration.json", figure_migration)
    C.write_json(output / "figure-migration.json", figure_migration)
    return {"status": "planned", "mode": mode,
            "slides": len(plan["slides"]),
            "slide_types": [s["slide_type"] for s in plan["slides"]],
            "figure_migration_records": len(plan["figure_migration"]),
            "abstention": len(plan["abstention"]),
            "slide_plan": str(output / "slide-plan.json")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--plan", help="agent-authored plan to normalise instead of drafting")
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "plan-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
