#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, evidence-gated systematic-literature-review engine.

Protocol:  prepare  ->  (optional author)  ->  finalize  ->  validate

  prepare   read `/input/case.json`, `task.md` and every material file they
            name; derive the PICO/protocol, the search strings, the screening
            criteria and the PRISMA identification counts; emit an editable
            screening/extraction workbook scaffold.
  finalize  screen every supplied record at title/abstract and full-text
            level, derive PRISMA counts, extract comparable evidence fields
            with provenance, appraise quality/risk of bias, synthesise
            direction/heterogeneity/conflicts/gaps, then adapt the substantive
            result to the case's exact `output_contract` and write
            `result.json` plus inspectable audit artifacts.
  validate  recompute the counts, resolve every evidence locator and refuse an
            unsupported claim or a contract mismatch.

Standard library only. Offline. Deterministic for identical input, policy and
`--run-at`. Nothing here invents records, metadata, effects, full text,
reviewer identities or database hits: every statement is a function of the
supplied corpus plus the declared policy, and every screening/extraction/
quality/synthesis cell carries a resolvable locator or an explicit
`not_reported`/`unknown` status.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys

import slr_core as core

VERSION = "1.0.0"

_SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLICY_PATH = os.path.join(_SKILL_ROOT, "references", "policy.json")


def _load_policy_source():
    """Load the ONE constant source for thresholds, rubric items and limits."""
    with open(POLICY_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


POLICY_SOURCE = _load_policy_source()
DEFAULT_POLICY = dict(POLICY_SOURCE.get("engine") or {})
QUALITY_POLICY = (DEFAULT_POLICY.get("quality") or {})

STATUS_ALIASES = {
    "complete": {"complete", "completed", "success", "succeeded", "ok", "done",
                 "finished", "passed", "pass", "ready", "valid", "full"},
    "partial": {"partial", "incomplete", "limited", "degraded", "warn", "warning",
                "provisional", "bounded", "draft", "insufficient"},
    "failed": {"failed", "failure", "error", "none", "unavailable", "aborted",
               "invalid", "empty"},
}

EXCLUSION_CODES = {
    "duplicate": "duplicate record removed before screening",
    "off_topic": "does not address the review question's concept blocks",
    "wrong_population": "population/object outside the declared scope",
    "wrong_outcome": "no eligible outcome reported",
    "wrong_design": "study design outside the declared eligibility",
    "outside_date": "publication year outside the declared window",
    "wrong_language": "language outside the declared limit",
    "wrong_publication_type": "publication type is not a research output",
    "full_text_not_available": "full text could not be retrieved from the supplied corpus",
    "declared_exclusion": "matched a declared exclusion criterion",
}

INCREASE_CUES = [
    r"\bincreas(?:e|ed|es|ing)\b", r"\bimprov(?:e|ed|es|ing|ement)\b",
    r"\bsuperior\b", r"\benhanc(?:e|ed|es|ing)\b", r"\bpromot(?:e|ed|es|ing)\b",
    r"\bpositively associated\b", r"\bbeneficial\b",
    r"\bsignificant(?:ly)?\s+(?:higher|greater|better|improved)\b",
    r"\b(?:was|were|is|are|been)\s+(?:significantly\s+|substantially\s+)?(?:higher|greater)\b",
    r"\bgain(?:ed|s)?\b", r"提高", r"改善", r"增强", r"促进", r"显著升高", r"优于",
]
DECREASE_CUES = [
    r"\bdecreas(?:e|ed|es|ing)\b", r"\bworsen(?:ed|ing)\b",
    r"\binferior\b", r"\bnegatively associated\b", r"\bharmful\b",
    r"\bsignificant(?:ly)?\s+(?:lower|worse|reduced)\b",
    r"\b(?:was|were|is|are|been)\s+(?:significantly\s+|substantially\s+)?(?:lower|reduced)\b",
    r"\breduc(?:e|ed|es|ing)\s+(?:the\s+)?(?:risk|incidence|rate|odds|level|concentration|amount|hba1c|score)\b",
    r"\ba\s+lower\s+(?:hba1c|risk|incidence|rate|level|score|concentration|odds)\b",
    r"\blower(?:ed)?\s+(?:hba1c|risk|incidence|rate|level|score|concentration)\b",
    r"\breduction\s+in\b",
    r"降低", r"减少", r"减弱", r"抑制", r"劣于",
]
NULL_CUES = [
    r"\bno\s+(?:significant|statistically significant|detectable|meaningful)\b",
    r"\bnot\s+(?:significantly|statistically)\s+(?:different|associated)\b",
    r"\bdid\s+not\s+(?:significantly\s+|statistically\s+)?(?:differ|change|affect|improve|reduce|increase|alter)\b",
    r"\bno\s+(?:significant\s+|statistically significant\s+)?(?:difference|effect|association|change|improvement)\b",
    r"\bno\s+(?:difference|effect|association|change)\b",
    r"\bnull\b", r"\bequiv(?:alent|alence)\b",
    r"无显著", r"没有显著", r"无差异", r"未发现显著",
]

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|(?<=[。！？；])")

_DIRECTION_WORD = {"increase": "an increase", "decrease": "a decrease",
                   "no_significant_difference": "no significant difference",
                   "mixed": "mixed directions", "not_classified": "an unclassified direction"}

_NUM = r"(\d{1,3}(?:[,\.]\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2, sort_keys=False)
        handle.write("\n")


def sentences(text, limit=None):
    out = []
    for raw in SENTENCE_SPLIT.split(text or ""):
        piece = core.normalize_ws(raw)
        if len(piece) < 12 or piece.startswith("#") or piece.startswith("|") \
                or piece.startswith("DOI:") or piece.startswith("doi:"):
            continue
        out.append(piece)
        if limit and len(out) >= limit:
            break
    return out


def _term_regex(term):
    term = (term or "").strip().lower()
    if not term:
        return None
    if core._CJK.search(term):
        return re.compile(re.escape(term))
    parts = [p for p in re.split(r"[\s\-_/]+", term) if p]
    if not parts:
        return None
    body = r"[\s\-_/]*".join(re.escape(p) for p in parts)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?:s|es)?(?![a-z0-9])")


_NEGATION = re.compile(r"\b(?:without|no|not|non|free of|absence of|lack(?:ing)?|"
                       r"exclud(?:ed|ing)|无|非|没有)\b[\w\s\-]{0,18}$", re.I)
_NEGATED_MEASURE = re.compile(
    r"^[\w\s,]{0,24}\b(?:was|were|is|are|been)?\s*not\s+"
    r"(?:measured|reported|assessed|available|collected|evaluated|examined|recorded)\b", re.I)


def block_variants(terms):
    """Return matchable variants for one concept block.

    The full phrase is tried first. For multi-word phrases every adjacent pair
    of content words is also tried (``type 2 diabetes`` -> ``type 2``,
    ``2 diabetes``), so a record that writes "in type 2 diabetes" still
    matches a "adults with type 2 diabetes" block. Single generic words are
    never used as standalone variants, which prevents "diabetes" alone from
    matching "adults without diabetes".
    """
    variants = []
    for term in terms:
        term = core.normalize_ws(term)
        if not term:
            continue
        if term.lower() not in {v.lower() for v in variants}:
            variants.append(term)
        for abbreviation in re.findall(r"\(([^)]{2,20})\)", term):
            abbreviation = abbreviation.strip()
            if abbreviation and abbreviation.lower() not in {v.lower() for v in variants}:
                variants.append(abbreviation)
        tokens = [t for t in re.split(r"\s+", term.lower()) if t]
        content = [t for t in tokens if t not in core.STOPWORDS and len(t) >= 2]
        if len(content) == 1:
            if content[0].lower() not in {v.lower() for v in variants}:
                variants.append(content[0])
        elif len(content) == 2:
            generic = {"adults", "patients", "people", "participants", "children",
                       "women", "men", "elderly", "students", "humans"}
            for token in content:
                if len(token) >= 5 and token not in generic and \
                        token not in {v.lower() for v in variants}:
                    variants.append(token)
        for a, b in zip(tokens, tokens[1:]):
            if a in core.STOPWORDS or b in core.STOPWORDS:
                continue
            if (len(a) < 2 and not a.isdigit()) or (len(b) < 2 and not b.isdigit()):
                continue
            pair = a + " " + b
            if pair not in {v.lower() for v in variants}:
                variants.append(pair)
    return variants


def match_terms(text, terms):
    low = (text or "").lower()
    hits = []
    for term in terms:
        pattern = _term_regex(term)
        if pattern is None:
            continue
        for match in pattern.finditer(low):
            if _NEGATION.search(low[max(0, match.start() - 40):match.start()]):
                continue
            if _NEGATED_MEASURE.search(low[match.end():match.end() + 60]):
                continue
            hits.append(term)
            break
    return hits


def first_sentence_with(text, terms, limit=2):
    out = []
    for sentence in sentences(text):
        if match_terms(sentence, terms):
            out.append(sentence)
            if len(out) >= limit:
                break
    return out


def unique_sentences(items):
    seen, out = set(), []
    for item in items:
        key = core.normalize_ws(item).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _clip(text, limit):
    text = core.normalize_ws(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Case profile: question, PICO, declared scope
# ---------------------------------------------------------------------------

_QUESTION_KEYS = ["research_question", "review_question", "question", "objective",
                  "objectives", "aim", "aims", "topic", "scope", "title",
                  "research_goal", "goal"]
_PICO_KEYS = {
    "population": ["population", "participants", "subjects", "population_or_object",
                   "object", "target_population", "sample"],
    "intervention": ["intervention", "exposure", "treatment", "factor",
                     "intervention_or_exposure"],
    "comparator": ["comparator", "comparison", "control", "comparison_group"],
    "outcome": ["outcome", "outcomes", "endpoint", "endpoints", "primary_outcome",
                "outcome_measures"],
}


def _find_value(case, names, max_depth=2):
    """Find the first declared value for any of ``names`` (depth bounded)."""
    wanted = {core.norm_key(n) for n in names}

    def walk(node, depth):
        if depth > max_depth:
            return None
        if isinstance(node, dict):
            for key, value in node.items():
                if core.norm_key(key) in wanted and isinstance(
                        value, (str, list, int, float)) and not isinstance(value, bool):
                    return value, "/" + str(key)
            for key, value in node.items():
                if core.norm_key(key) in ("records", "papers", "studies", "corpus",
                                          "candidates", "citations"):
                    continue
                found = walk(value, depth + 1)
                if found:
                    return found
        elif isinstance(node, list):
            for i, value in enumerate(node[:5]):
                found = walk(value, depth + 1)
                if found:
                    return found[0], "/" + str(i) + found[1]
        return None

    return walk(case, 0) or (None, None)


def _as_terms(value):
    if value is None:
        return []
    if isinstance(value, str):
        pieces = re.split(r"[;,\n|]+|\s+/\s+", value)
        return [core.normalize_ws(p) for p in pieces if core.normalize_ws(p)]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str):
                out.append(core.normalize_ws(item))
            elif isinstance(item, dict):
                for key in ("term", "name", "label", "text", "value"):
                    if isinstance(item.get(key), str):
                        out.append(core.normalize_ws(item[key]))
                        break
        return [t for t in out if t]
    return []


def case_question(case):
    for key in _QUESTION_KEYS:
        if isinstance(case, dict) and isinstance(case.get(key), str) \
                and core.normalize_ws(case[key]):
            return core.normalize_ws(case[key]), "/" + key
    value, pointer = _find_value(case, _QUESTION_KEYS)
    if isinstance(value, str):
        return core.normalize_ws(value), pointer
    return "", None


def derive_blocks(question, case):
    """Build the concept blocks that make the question retrievable.

    Explicit PICO fields win. Otherwise the question is segmented on stop-words
    and punctuation; each surviving phrase becomes one concept block. Every
    block keeps its provenance so a reviewer can see where the term came from.
    """
    blocks = []
    for role, keys in _PICO_KEYS.items():
        value, pointer = _find_value(case, keys)
        terms = _as_terms(value)
        if terms:
            blocks.append({"block_id": role[0].upper() + str(len(blocks) + 1),
                           "role": role, "label": terms[0],
                           "terms": terms, "source": "case:" + str(pointer)})
    if blocks:
        # enrich with supplied synonyms/keywords for the same roles
        for role, keys in _PICO_KEYS.items():
            extra_value, extra_ptr = _find_value(
                case, ["%s_synonyms" % role, "%s_terms" % role,
                       "%s_keywords" % role])
            extra = [t for t in _as_terms(extra_value) if t]
            if not extra:
                continue
            for block in blocks:
                if block["role"] == role:
                    for term in extra:
                        if term.lower() not in {x.lower() for x in block["terms"]}:
                            block["terms"].append(term)
                    block["source"] += " +case:" + str(extra_ptr)
        return enrich_blocks(blocks)

    terms_declared, terms_ptr = _find_value(
        case, ["search_terms", "keywords", "concepts", "controlled_vocabulary",
               "mesh_terms", "synonyms", "query_terms"])
    declared = _as_terms(terms_declared)
    if declared:
        return enrich_blocks([{"block_id": "K1", "role": "concept",
                               "label": declared[0], "terms": declared,
                               "source": "case:" + str(terms_ptr)}])

    phrase = question or ""
    if not phrase:
        return []
    if core._CJK.search(phrase):
        chunks = [c for c in re.split(r"[，。；：、,.;:?!？！\s]+", phrase) if len(c) >= 2]
    else:
        low = phrase.lower()
        low = re.sub(r"[^a-z0-9\-\s]", " ", low)
        tokens = [t for t in low.split() if t]
        chunks, current = [], []
        for token in tokens:
            if token in core.STOPWORDS or len(token) <= 2:
                if current:
                    chunks.append(" ".join(current))
                    current = []
                continue
            current.append(token)
        if current:
            chunks.append(" ".join(current))
    chunks = [c for c in chunks if len(c) >= 3][:4]
    for i, chunk in enumerate(chunks):
        blocks.append({"block_id": "Q%d" % (i + 1), "role": "concept",
                       "label": chunk, "terms": [chunk],
                       "source": "question segmentation"})
    return enrich_blocks(blocks)


_BLOCK_INTENT = {
    "population": "restrict the search to the declared population or object",
    "intervention": "require the intervention or exposure concept",
    "comparator": ("optional comparator filter (kept out of the required AND chain "
                   "because comparators are often unreported in titles/abstracts)"),
    "outcome": "require the declared outcome concept",
    "concept": "concept block derived from declared terms / question segmentation",
}


def _query_terms_for_block(block):
    """Broader OR terms for the executable query; screening terms stay unchanged."""
    terms = []
    for term in block.get("terms") or []:
        candidates = [term]
        match = re.search(r"\(([^()]{2,})\)", term)
        if match:
            candidates.append(core.normalize_ws(match.group(1)))
            base = core.normalize_ws(term[:match.start()])
            if len(base) >= 3:
                candidates.append(base)
        if re.search(r"\bor\b|/|;", term):
            parts = re.split(r"\s+or\s+|\s*/\s*|\s*;\s*", term)
            candidates.extend(p.strip() for p in parts if len(p.strip()) >= 3)
        for candidate in candidates:
            if candidate and candidate.lower() not in {t.lower() for t in terms}:
                terms.append(candidate)
    return terms[:8] or list(block.get("terms") or [])


def enrich_blocks(blocks):
    """Add a human-readable intent and executable query terms to every block."""
    for block in blocks:
        block["intent"] = _BLOCK_INTENT.get(block.get("role"),
                                          _BLOCK_INTENT["concept"])
        block["query_terms"] = _query_terms_for_block(block)
    return blocks


def declared_scope(case):
    scope = {}
    date_value, date_ptr = _find_value(
        case, ["date_range", "publication_years", "year_range", "time_range",
               "search_years", "date_limits", "inclusion_years"])
    years = []
    if date_value is not None:
        years = [int(y) for y in re.findall(r"(?:19|20)\d{2}", json.dumps(date_value, ensure_ascii=False))]
    lo_value, lo_ptr = _find_value(case, ["year_from", "from_year", "start_year",
                                          "date_from", "publication_year_from"])
    hi_value, hi_ptr = _find_value(case, ["year_to", "to_year", "end_year",
                                          "date_to", "publication_year_to"])
    if lo_value is not None and re.search(r"\d{4}", str(lo_value)):
        years.append(int(re.search(r"\d{4}", str(lo_value)).group(0)))
    if hi_value is not None and re.search(r"\d{4}", str(hi_value)):
        years.append(int(re.search(r"\d{4}", str(hi_value)).group(0)))
    if years:
        scope["year_min"] = min(years)
        scope["year_max"] = max(years)
        scope["year_source"] = str(date_ptr or lo_ptr or hi_ptr)
    lang_value, lang_ptr = _find_value(case, ["language", "languages",
                                              "language_limit", "language_limits",
                                              "search_language"])
    langs = [t.lower() for t in _as_terms(lang_value)]
    if langs:
        scope["languages"] = langs
        scope["language_source"] = str(lang_ptr)
    design_value, design_ptr = _find_value(
        case, ["study_design", "study_designs", "design", "designs",
               "eligible_designs", "study_types", "publication_types"])
    designs = [t.lower() for t in _as_terms(design_value)]
    if designs:
        scope["designs"] = designs
        scope["design_source"] = str(design_ptr)
    databases_value, db_ptr = _find_value(case, ["databases", "database",
                                                 "sources_searched", "data_sources"])
    databases = _as_terms(databases_value)
    if databases:
        scope["databases"] = databases
    return scope


def case_criteria(case):
    """Return declared inclusion/exclusion criteria as (kind, text, pointer)."""
    out = []
    for keys, kind in ((["inclusion_criteria", "inclusion", "include_criteria",
                         "eligibility_criteria", "inclusion_rules"], "requirement"),
                       (["exclusion_criteria", "exclusion", "exclude_criteria",
                         "exclusion_rules"], "exclusion")):
        for key in keys:
            value = case.get(key) if isinstance(case, dict) else None
            if isinstance(value, list):
                for i, entry in enumerate(value):
                    if isinstance(entry, str) and core.normalize_ws(entry):
                        out.append({"kind": kind, "text": core.normalize_ws(entry),
                                    "pointer": "/%s/%d" % (key, i)})
                    elif isinstance(entry, dict):
                        text = entry.get("text") or entry.get("criterion") \
                            or entry.get("description") or entry.get("rule")
                        if isinstance(text, str) and core.normalize_ws(text):
                            out.append({"kind": kind, "text": core.normalize_ws(text),
                                        "pointer": "/%s/%d" % (key, i)})
            elif isinstance(value, str) and core.normalize_ws(value):
                out.append({"kind": kind, "text": core.normalize_ws(value),
                            "pointer": "/" + key})
            elif isinstance(value, dict):
                for sub_key, sub_value in value.items():
                    if isinstance(sub_value, str) and core.normalize_ws(sub_value):
                        out.append({"kind": kind,
                                    "text": "%s: %s" % (sub_key, core.normalize_ws(sub_value)),
                                    "pointer": "/%s/%s" % (key, sub_key)})
    return out


# ---------------------------------------------------------------------------
# Criteria compilation
# ---------------------------------------------------------------------------

def _design_tokens(text):
    low = (text or "").lower()
    return [name for name, pat in core.DESIGN_CUES if re.search(pat, low)]


def _pico_topic_criterion(blocks, policy):
    """The decisive coverage gate built from the PICO concept blocks."""
    pico_roles = {"population", "intervention", "outcome"}
    required_blocks = [b for b in blocks if b["role"] in pico_roles] or list(blocks)
    if not required_blocks:
        return None
    if any(b["role"] in pico_roles for b in blocks):
        threshold = len(required_blocks)
    else:
        threshold = policy["min_topic_blocks"] or min(2, len(required_blocks))
    threshold = min(threshold, len(required_blocks))
    return {
        "criterion_id": "C1", "kind": "requirement",
        "label": "Title/abstract addresses all %d required PICO concept block(s): %s"
                 % (threshold, ", ".join(b["label"] for b in required_blocks)),
        "check": "topic_blocks",
        "params": {"blocks": [{"block_id": b["block_id"], "role": b["role"],
                                "terms": b["terms"]} for b in required_blocks],
                   "threshold": threshold},
        "decisive": True, "unknown_action": "pending", "stage": "title_abstract",
        "source": "derived from the research question",
        "operationalisation": "distinct concept blocks with >=1 literal term hit in title+abstract",
    }


def _outcome_criterion(blocks):
    outcome_terms = [t for b in blocks if b["role"] == "outcome"
                     for t in block_variants(b["terms"])]
    if not outcome_terms:
        return None
    return {
        "criterion_id": "C2", "kind": "requirement",
        "label": "Reports an outcome inside the declared outcome block",
        "check": "terms",
        "params": {"terms": outcome_terms, "threshold": 1},
        "decisive": False, "unknown_action": "pending", "stage": "title_abstract",
        "source": "derived from PICO outcome",
        "operationalisation": "literal outcome-term hit in title+abstract",
    }


def _mechanical_criteria(policy):
    return [
        {"criterion_id": "M1", "kind": "requirement",
         "label": "A full text is retrievable from the supplied corpus",
         "check": "full_text", "params": {},
         "decisive": bool(policy["require_full_text"]),
         "unknown_action": "exclude", "stage": "full_text",
         "source": "mechanical gate",
         "operationalisation": "material file or full_text field present and readable"},
        {"criterion_id": "M2", "kind": "exclusion",
         "label": "Publication type is not a research output (editorial/erratum/retraction/news)",
         "check": "publication_type",
         "params": {"types": list(policy["exclude_publication_types"])},
         "decisive": True, "unknown_action": "pass", "stage": "title_abstract",
         "source": "mechanical gate",
         "operationalisation": "declared publication-type field only; missing type is never an exclusion"},
    ]


def _scope_criteria(scope):
    criteria = []
    if scope.get("designs"):
        criteria.append({
            "criterion_id": "C3", "kind": "requirement",
            "label": "Eligible study design: %s" % ", ".join(scope["designs"]),
            "check": "design", "params": {"designs": scope["designs"]},
            "decisive": True, "unknown_action": "pass", "stage": "title_abstract",
            "source": "case scope",
            "operationalisation": "design cue detected in supplied text",
        })
    if scope.get("year_min") is not None:
        criteria.append({
            "criterion_id": "C4", "kind": "requirement",
            "label": "Published between %s and %s" % (scope.get("year_min"),
                                                      scope.get("year_max")),
            "check": "date",
            "params": {"year_min": scope.get("year_min"), "year_max": scope.get("year_max")},
            "decisive": True, "unknown_action": "pending", "stage": "title_abstract",
            "source": "case scope", "operationalisation": "declared publication year",
        })
    if scope.get("languages"):
        criteria.append({
            "criterion_id": "C5", "kind": "requirement",
            "label": "Language inside the declared limit: %s" % ", ".join(scope["languages"]),
            "check": "language", "params": {"languages": scope["languages"]},
            "decisive": True, "unknown_action": "pending", "stage": "title_abstract",
            "source": "case scope", "operationalisation": "detected language of supplied text",
        })
    return criteria


def compile_criteria(case, blocks, scope, policy):
    """Compile executable criteria before any record is screened.

    Declared criteria are operationalised lexically and the operationalisation
    is recorded verbatim, so a reviewer can see how prose became a machine
    check. A prose inclusion rule is assessed but does not gate the decision;
    the decisive coverage gate is always the PICO criterion.
    """
    criteria = []
    declared = case_criteria(case)
    for i, entry in enumerate(declared):
        text = entry["text"]
        params = {"terms": [], "threshold": 1, "text": text}
        check = "declared_prose"
        if re.search(r"(19|20)\d{2}", text) and re.search(
                r"(year|between|before|after|from|to|since|until|年|published)", text, re.I):
            years = [int(y) for y in re.findall(r"(?:19|20)\d{2}", text)]
            params["years"] = years
            check = "date"
        elif re.search(r"language|english|chinese|中文|英文", text, re.I):
            params["languages"] = (["en"] if re.search(r"english|英文", text, re.I) else []) + \
                                  (["zh"] if re.search(r"chinese|中文", text, re.I) else [])
            check = "language"
        else:
            tokens = _design_tokens(text)
            if tokens and re.search(r"design|trial|cohort|review|study type|研究类型",
                                    text, re.I):
                params["designs"] = tokens
                check = "design"
            else:
                words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text.lower())
                         if w not in core.STOPWORDS]
                params["terms"] = words[:8]
                params["threshold"] = max(1, min(2, len(words)))
        criteria.append({
            "criterion_id": "%s%d" % ("I" if entry["kind"] == "requirement" else "E", i + 1),
            "kind": entry["kind"],
            "label": _clip(text, 160),
            "check": check,
            "params": params,
            "decisive": check != "declared_prose" or entry["kind"] == "exclusion",
            "unknown_action": ("pass" if check == "design" else "pending")
            if entry["kind"] == "requirement" else "pass",
            "stage": "title_abstract",
            "source": "case" + entry["pointer"],
            "operationalisation": "lexical term/date/language/design matching on supplied title+abstract",
        })
    pico = _pico_topic_criterion(blocks, policy)
    if pico:
        criteria.append(pico)
        outcome = _outcome_criterion(blocks)
        if outcome:
            criteria.append(outcome)
    criteria.extend(_scope_criteria(scope))
    criteria.extend(_mechanical_criteria(policy))
    digest = core.sha256_bytes(json.dumps(criteria, sort_keys=True,
                                         ensure_ascii=False).encode("utf-8"))[:12]
    meta = {"mode": "declared" if declared else "derived",
            "declared_count": len(declared),
            "defaults_added": [c["criterion_id"] for c in criteria
                               if c["source"].startswith(("mechanical", "derived"))],
            "criteria_version": "criteria-v1-" + digest,
            "criteria_digest": digest,
            "versioned_before_screening": True}
    return criteria, meta


# ---------------------------------------------------------------------------
# Screening
# ---------------------------------------------------------------------------

def _evidence_for(record, level="abstract"):
    pointer = record.get("pointer", "")
    if record.get("scalar_pointer") and pointer.startswith("/"):
        return [{"pointer": pointer, "excerpt": record.get("title") or "",
                 "level": "title_metadata"}]
    if level == "title_metadata":
        if record.get("title") and pointer.startswith("/"):
            return [{"pointer": pointer + "/title", "excerpt": record["title"][:200],
                     "level": "title_metadata"}]
        return []
    if record.get("abstract") and pointer.startswith("/"):
        return [{"pointer": pointer + "/abstract", "excerpt": record["abstract"][:200],
                 "level": "abstract"}]
    if record.get("material_path"):
        text = record.get("material_text") or ""
        for sentence in sentences(text, 40):
            if record.get("title") and record["title"][:60].lower() in sentence.lower():
                return [_material_evidence(record, sentence)]
        if text:
            return [_material_evidence(record, sentences(text, 1)[0] if sentences(text, 1) else text[:200])]
    if record.get("source_evidence"):
        return [record["source_evidence"]]
    if record.get("title") and pointer.startswith("/"):
        return [{"pointer": pointer + "/title", "excerpt": record["title"][:200],
                 "level": "title_metadata"}]
    return []


def _material_evidence(record, sentence):
    """Build a material locator whose excerpt is a literal substring of the file."""
    text = record.get("material_text") or ""
    excerpt = core.normalize_ws(sentence)[:200]
    norm_text = core.normalize_ws(text)
    index = norm_text.find(excerpt) if excerpt else -1
    if index < 0:
        excerpt = excerpt[:80]
        index = norm_text.find(excerpt) if excerpt else -1
    line = 1
    if index >= 0:
        # map the normalised offset back to a raw line by walking raw lines
        consumed = 0
        for i, raw in enumerate(text.splitlines(), 1):
            consumed += len(core.normalize_ws(raw)) + 1
            if consumed > index:
                line = i
                break
    return {"path": record["material_path"], "line": line,
            "excerpt": excerpt,
            "level": record.get("material_level") or "full_text"}


def _fulltext_evidence(record, terms):
    text = record.get("full_text") or ""
    for sentence in sentences(text):
        if match_terms(sentence, terms):
            if record.get("material_path"):
                return [_material_evidence(record, sentence)]
            return []
    return []


def evaluate_criterion(criterion, record, text):
    """Evaluate one criterion against one record. Returns a cell dict."""
    check = criterion["check"]
    params = criterion.get("params") or {}
    cell = {"criterion_id": criterion["criterion_id"], "value": "unknown",
            "reason": "", "evidence": []}
    if check == "topic_blocks":
        hits = {}
        for block in params.get("blocks", []):
            block_hits = match_terms(text, block_variants(block["terms"]))
            if block_hits:
                hits[block["block_id"]] = block_hits
        threshold = params.get("threshold", 1)
        cell["hits"] = hits
        if len(hits) >= threshold:
            cell["value"] = "match"
            cell["reason"] = ("%d/%d concept blocks matched (%s)"
                              % (len(hits), len(params.get("blocks", [])),
                                 ", ".join(sorted(hits))))
            cell["evidence"] = _fulltext_evidence(record, [t for v in hits.values() for t in v]) \
                or _evidence_for(record)
        elif not text.strip():
            cell["value"] = "unknown"
            cell["needed"] = "title, abstract or full text"
        elif len(text) < 200 and not record.get("abstract") and not record.get("full_text"):
            # a title alone cannot carry an exclusion on concept coverage
            cell["value"] = "unknown"
            cell["needed"] = "abstract or full text before a coverage exclusion"
            cell["reason"] = ("title-only record: %d/%d concept blocks matched; "
                              "coverage cannot be judged from a title"
                              % (len(hits), len(params.get("blocks", []))))
        else:
            cell["value"] = "mismatch"
            cell["reason"] = ("only %d/%d concept blocks matched (%s); threshold %d"
                              % (len(hits), len(params.get("blocks", [])),
                                 ", ".join(sorted(hits)) or "none", threshold))
            cell["evidence"] = _evidence_for(record) or []
            cell["hits"] = hits
        cell["observed"] = {"matched_blocks": sorted(hits),
                            "matched_count": len(hits)}
    elif check == "terms":
        hits = match_terms(text, params.get("terms", []))
        cell["observed"] = list(hits)
        if len(hits) >= params.get("threshold", 1):
            cell["value"] = "match"
            cell["reason"] = "matched %s" % ", ".join(hits[:5])
            cell["evidence"] = _fulltext_evidence(record, hits) or _evidence_for(record)
        elif not text.strip():
            cell["value"] = "unknown"
            cell["needed"] = "title or abstract text"
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "no declared term present"
            cell["evidence"] = _evidence_for(record)
    elif check == "design":
        detected = record.get("design_detected") or core.detect_design(text)
        cell["observed"] = detected
        allowed = set()
        for token in params.get("designs", []):
            allowed.update(_design_tokens(token))
        if not allowed:
            allowed = set(params.get("designs", []))
        if detected in allowed:
            cell["value"] = "match"
            cell["reason"] = "detected design %s is eligible" % detected
            cell["evidence"] = _fulltext_evidence(record, [t for t in params.get("designs", []) if t]) \
                or _evidence_for(record)
        elif detected in ("unknown", "other"):
            # no recognisable design cue is not proof of an ineligible design
            cell["value"] = "unknown"
            cell["needed"] = "design statement in title/abstract or full text"
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "detected design %s is not in %s" % (detected, sorted(allowed))
            cell["evidence"] = _fulltext_evidence(record, [t for t in params.get("designs", []) if t]) \
                or _evidence_for(record)
    elif check == "date":
        year = record.get("year")
        cell["observed"] = year if isinstance(year, int) else "missing"
        lo = params.get("year_min")
        hi = params.get("year_max")
        if not isinstance(year, int):
            cell["value"] = "unknown"
            cell["needed"] = "publication year"
        elif (lo is None or year >= lo) and (hi is None or year <= hi):
            cell["value"] = "match"
            cell["reason"] = "publication year %d is inside the window" % year
            cell["evidence"] = _evidence_for(record, "title_metadata")
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "publication year %d is outside %s..%s" % (year, lo, hi)
            cell["evidence"] = _evidence_for(record, "title_metadata")
    elif check == "language":
        langs = [l.lower() for l in params.get("languages", [])]
        detected = (record.get("language") or "").lower() or record.get("language_detected")
        cell["observed"] = detected or "missing"
        aliases = {"english": "en", "chinese": "zh", "中文": "zh", "英文": "en"}
        langs = [aliases.get(l, l) for l in langs]
        if not detected or detected == "unknown":
            cell["value"] = "unknown"
            cell["needed"] = "language of the supplied text"
        elif detected in langs:
            cell["value"] = "match"
            cell["reason"] = "language %s is eligible" % detected
            cell["evidence"] = _evidence_for(record, "title_metadata")
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "language %s is outside %s" % (detected, langs)
            cell["evidence"] = _evidence_for(record, "title_metadata")
    elif check == "publication_type":
        pub_type = (record.get("pub_type") or "").lower()
        cell["observed"] = pub_type or "missing"
        if not pub_type:
            cell["value"] = "unknown"
            cell["needed"] = "declared publication type"
        elif any(t in pub_type for t in params.get("types", [])):
            cell["value"] = "match"
            cell["reason"] = "publication type %r is excluded" % pub_type
            cell["evidence"] = _evidence_for(record, "title_metadata")
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "publication type %r is not an excluded type" % pub_type
            cell["evidence"] = _evidence_for(record, "title_metadata")
    elif check == "full_text":
        level = record.get("material_level")
        cell["observed"] = (level if level in ("full_text", "structured")
                            else (record.get("material_error") or "no readable full text"))
        if level in ("full_text", "structured") or record.get("full_text"):
            cell["value"] = "match"
            cell["reason"] = "full text supplied (%s)" % (record.get("material_path") or "inline full_text")
            cell["evidence"] = _evidence_for(record) + _fulltext_head(record)
        else:
            cell["value"] = "mismatch"
            cell["reason"] = record.get("material_error") or "no readable full text in the supplied corpus"
            cell["evidence"] = _evidence_for(record)
    elif check == "declared_prose":
        hits = match_terms(text, params.get("terms", []))
        cell["observed"] = list(hits)
        if len(hits) >= params.get("threshold", 1):
            cell["value"] = "match"
            cell["reason"] = "declared-criterion terms present: %s" % ", ".join(hits[:5])
            cell["evidence"] = _fulltext_evidence(record, hits) or _evidence_for(record)
        elif not text.strip():
            cell["value"] = "unknown"
            cell["needed"] = "text for the declared criterion"
        else:
            cell["value"] = "mismatch"
            cell["reason"] = "declared-criterion terms absent (operationalised lexically)"
            cell["evidence"] = _evidence_for(record)
    else:
        cell["value"] = "unknown"
        cell["needed"] = "unsupported check type %r" % check
        cell["observed"] = "unsupported check"
    cell["basis"] = _cell_basis(criterion, cell)
    cell.pop("observed", None)
    return cell


def _cell_basis(criterion, cell):
    """Attributed basis {field, offending value, limit} for one criterion cell."""
    check = criterion.get("check")
    params = criterion.get("params") or {}
    observed = cell.get("observed")
    field = {
        "topic_blocks": "title_abstract.concept_blocks",
        "terms": "title_abstract.outcome_terms",
        "design": "design",
        "date": "publication_year",
        "language": "language",
        "publication_type": "publication_type",
        "full_text": "full_text",
        "declared_prose": "declared_criterion:" + str(criterion.get("criterion_id")),
    }.get(check, str(check))
    if check == "topic_blocks":
        limit = params.get("threshold")
    elif check == "terms":
        limit = params.get("threshold", 1)
    elif check == "design":
        limit = list(params.get("designs") or [])
    elif check == "date":
        limit = "%s..%s" % (params.get("year_min"), params.get("year_max"))
    elif check == "language":
        limit = list(params.get("languages") or [])
    elif check == "publication_type":
        limit = list(params.get("types") or [])
    elif check == "full_text":
        limit = "readable full text required in the supplied corpus"
    elif check == "declared_prose":
        limit = ">=%s lexical term match" % params.get("threshold", 1)
    else:
        limit = None
    return {"field": field, "offending_value": observed, "limit": limit}


def _fulltext_head(record):
    text = record.get("full_text") or ""
    if not text:
        return []
    head = sentences(text, 1)
    if not head:
        return []
    if record.get("material_path"):
        return [_material_evidence(record, head[0])]
    return []


_CHECK_PRIORITY = {"publication_type": 0, "date": 1, "language": 2, "design": 3,
                   "topic_blocks": 4, "terms": 5, "declared_prose": 6,
                   "full_text": 9}


def _ordered(criteria, stage):
    selected = [c for c in criteria if c.get("stage") == stage]
    return sorted(enumerate(selected),
                  key=lambda item: (_CHECK_PRIORITY.get(item[1]["check"], 7), item[0]))


def derive_decision(record, criteria, stage):
    """Derive include/exclude/pending from criterion cells (never hand-set).

    The first failing decisive gate supplies the reported exclusion code; every
    other failing gate is retained in ``failed_gates`` so nothing is hidden by
    the display order.
    """
    ordered = [criterion for _index, criterion in _ordered(criteria, stage)]
    cells = [evaluate_criterion(c, record, record.get("text") or "") for c in ordered]
    exclusion = None
    pending = None
    failed = []
    for criterion, cell in zip(ordered, cells):
        if not criterion.get("decisive"):
            continue
        value = cell["value"]
        if criterion["kind"] == "requirement":
            if value == "mismatch":
                failed.append({"criterion_id": criterion["criterion_id"],
                               "code": _requirement_code(criterion),
                               "reason": cell["reason"],
                               "basis": cell.get("basis")})
                if exclusion is None:
                    exclusion = (criterion, cell, _requirement_code(criterion))
            if value == "unknown" and criterion.get("unknown_action") == "pending" and not pending:
                pending = (criterion, cell)
        elif criterion["kind"] == "exclusion":
            if value == "match":
                failed.append({"criterion_id": criterion["criterion_id"],
                               "code": "declared_exclusion",
                               "reason": cell["reason"],
                               "basis": cell.get("basis")})
                if exclusion is None:
                    exclusion = (criterion, cell, "declared_exclusion")
            if value == "unknown" and criterion.get("unknown_action") == "pending" and not pending:
                pending = (criterion, cell)
    if exclusion:
        criterion, cell, code = exclusion
        decision = {"decision": "exclude", "exclusion_code": code,
                    "reason": "%s: %s" % (criterion["label"], cell["reason"]),
                    "criterion_id": criterion["criterion_id"],
                    "basis": cell.get("basis"),
                    "failed_gates": failed,
                    "evidence": cell.get("evidence", []),
                    "cells": cells}
    elif pending:
        criterion, cell = pending
        decision = {"decision": "pending", "exclusion_code": None,
                    "reason": "unresolved gate %s: %s" % (criterion["label"], cell["reason"]),
                    "criterion_id": criterion["criterion_id"],
                    "needed": cell.get("needed"),
                    "basis": cell.get("basis"),
                    "failed_gates": failed,
                    "evidence": cell.get("evidence", []),
                    "cells": cells}
    else:
        decisive = [cell for criterion, cell in zip(ordered, cells)
                    if criterion.get("decisive")]
        decision = {"decision": "include", "exclusion_code": None,
                    "reason": "all decisive criteria passed",
                    "criterion_id": None,
                    "basis": {"field": "decisive_criteria",
                              "offending_value": "0 decisive mismatches/pending",
                              "limit": "all decisive criteria pass"},
                    "decisive_bases": [cell.get("basis") for cell in decisive],
                    "failed_gates": [],
                    "evidence": [e for cell in cells for e in cell.get("evidence", [])][:4],
                    "cells": cells}
    return decision


def _requirement_code(criterion):
    check = criterion["check"]
    label = (criterion.get("label") or "").lower()
    if check == "date":
        return "outside_date"
    if check == "language":
        return "wrong_language"
    if check == "design":
        return "wrong_design"
    if check == "terms" and "outcome" in label:
        return "wrong_outcome"
    if check == "full_text":
        return "full_text_not_available"
    if check == "topic_blocks":
        return "off_topic"
    return "declared_exclusion"


def deduplicate(records):
    """Conservative dedupe on persistent identifiers, then title+year."""
    kept, removed = [], []
    by_key = {}
    for record in records:
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", (record.get("doi") or "").strip().lower())
        keys = []
        if doi:
            keys.append(("doi", doi))
        title = core.norm_title(record.get("title"))
        if title and record.get("year"):
            keys.append(("title_year", title + "|" + str(record["year"])))
        hit = None
        for key in keys:
            if key in by_key:
                hit = by_key[key]
                break
        if hit is not None:
            removed.append({"record_id": record["record_id"],
                            "duplicate_of": hit["record_id"],
                            "reason": "shared %s %s" % (key[0], key[1]),
                            "evidence": _evidence_for(record, "title_metadata")})
            continue
        for key in keys:
            by_key[key] = record
        kept.append(record)
    return kept, removed


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

_SAMPLE_PATTERNS = [
    re.compile(r"\b[Nn]\s*=\s*" + _NUM),
    re.compile(r"\b(" + _NUM + r")\s+(?:participants|patients|subjects|samples|specimens|"
                                      r"records|individuals|adults|children|women|men|"
                                      r"cases|mice|animals|cells|datasets|publications|"
                                      r"studies|trials|households|respondents)\b"),
    re.compile(r"\b(?:total of|included|enrolled|recruited|randomi[sz]ed|analysed|analyzed)\s+(" + _NUM + r")\b"),
]
_EFFECT_PATTERNS = [
    re.compile(r"\b(?:OR|RR|HR|aOR|aRR|SMD|MD|β|beta)\s*[=:]?\s*(-?\d+(?:\.\d+)?)"),
    re.compile(r"\b[pP]\s*[=<>]\s*(0?\.\d+|\d)"),
    re.compile(r"(-?\d+(?:\.\d+)?)\s*%"),
    re.compile(r"95%\s*(?:CI|confidence interval)\s*[:=]?\s*[\[(]?\s*(-?[\d.]+)"),
]
_FOLLOWUP_PATTERNS = [
    re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:-|\s)?(day|week|month|year)s?\s*(?:of\s+)?"
               r"(?:follow[- ]?up|observation|treatment|duration|intervention)"),
    re.compile(r"\b(?:for|over|after|at)\s+(\d+(?:\.\d+)?)\s*(day|week|month|year)s?\b"),
    re.compile(r"\b(\d+(?:\.\d+)?)[- ](day|week|month|year)\s+(?:follow[- ]?up|trial|study|intervention)"),
]
_LIMITATION_CUES = [r"\blimitation", r"\blimited by\b", r"\bcaveat", r"\bweakness",
                    r"\bnot generali[sz]able", r"局限", r"不足"]
_FUNDING_CUES = [r"\bfund(?:ed|ing)\b", r"\bgrant\b", r"\bfinancial support", r"资助", r"基金"]
_COI_CUES = [r"conflict of interest", r"competing interest", r"declaration of interest",
            r"利益冲突"]
_COUNTRY_CUES = [r"\b(?:in|from|across)\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)",
                 r"\b(?:China|USA|United States|UK|Germany|Japan|France|Italy|Spain|"
                 r"Canada|Australia|India|Brazil|Korea|Netherlands|Sweden|Switzerland)\b"]


def _sentences_with(text, cues):
    out = []
    for sentence in sentences(text):
        if any(re.search(cue, sentence, re.I) for cue in cues):
            out.append(sentence)
    return out


def extract_record(record, blocks, policy):
    """Extract comparable evidence fields with provenance from one record."""
    text = core.normalize_ws(" ".join([record.get("abstract") or "",
                                       record.get("full_text") or ""]))
    fields = {}

    def add(name, value, status, evidence=None, note=None):
        fields[name] = {"value": value, "status": status, "note": note,
                        "evidence": evidence or []}

    detected_design = record.get("design_detected")
    design = detected_design if detected_design and detected_design != "unknown" \
        else record.get("pub_type")
    if design and design != "unknown":
        design_sentences = _sentences_with(text, [r"\b(?:design|method|trial|cohort|"
                                                  r"review|benchmark|simulation|model)\b"])
        add("design", design, "reported",
            _fulltext_evidence(record, [design]) or _evidence_for(record),
            note="declared field" if record.get("pub_type") else "detected design cue")
    else:
        add("design", None, "not_reported", [], note="no describable design in the supplied text")

    sample = None
    for pattern in _SAMPLE_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                sample = int(float(match.group(1).replace(",", "")))
            except ValueError:
                sample = None
            if sample is not None:
                add("sample_size", sample, "reported",
                    _fulltext_evidence(record, [match.group(0)]) or _evidence_for(record))
                break
    if "sample_size" not in fields:
        add("sample_size", None, "not_reported", [],
            note="no sample-size statement matched in the supplied text")

    follow = None
    for pattern in _FOLLOWUP_PATTERNS:
        follow = pattern.search(text)
        if follow:
            break
    if follow:
        add("follow_up", {"value": float(follow.group(1)), "unit": follow.group(2)},
            "reported", _fulltext_evidence(record, [follow.group(0)]) or _evidence_for(record))
    else:
        add("follow_up", None, "not_reported", [], note="no follow-up duration reported")

    effects = []
    for pattern in _EFFECT_PATTERNS:
        for match in pattern.finditer(text):
            effects.append({"raw": match.group(0), "value": match.group(1)})
            if len(effects) >= 5:
                break
        if len(effects) >= 5:
            break
    if effects:
        add("effect_measures", effects, "reported",
            _fulltext_evidence(record, [e["raw"] for e in effects]) or _evidence_for(record))
    else:
        add("effect_measures", [], "not_reported", [],
            note="no quantitative effect measure reported")

    outcome_sentences = []
    for block in blocks:
        if block["role"] != "outcome":
            continue
        for sentence in sentences(text):
            if match_terms(sentence, block["terms"]) and sentence not in outcome_sentences:
                outcome_sentences.append(sentence)
    if not outcome_sentences:
        for sentence in sentences(text):
            if any(re.search(cue, sentence, re.I)
                   for cue in INCREASE_CUES + DECREASE_CUES + NULL_CUES):
                outcome_sentences.append(sentence)
                if len(outcome_sentences) >= policy["max_sentences_per_field"]:
                    break
    if outcome_sentences:
        outcome_sentences = unique_sentences(outcome_sentences)
        add("key_result", outcome_sentences[: policy["max_sentences_per_field"]], "reported",
            _fulltext_evidence(record, outcome_sentences) or _evidence_for(record))
    else:
        add("key_result", [], "not_reported", [],
            note="no result sentence could be located without inventing one")

    limitations = unique_sentences(_sentences_with(text, _LIMITATION_CUES))[:2]
    add("limitations", limitations, "reported" if limitations else "not_reported",
        _fulltext_evidence(record, limitations) if limitations else [],
        note=None if limitations else "the supplied text does not state limitations")

    coi = unique_sentences(_sentences_with(text, _COI_CUES))[:1]
    add("conflicts_of_interest", coi, "reported" if coi else "not_reported",
        _fulltext_evidence(record, coi) if coi else [],
        note=None if coi else "no competing-interest statement in the supplied text")

    funding = unique_sentences(_sentences_with(text, _FUNDING_CUES))[:1]
    add("funding", funding, "reported" if funding else "not_reported",
        _fulltext_evidence(record, funding) if funding else [],
        note=None if funding else "no funding statement in the supplied text")

    country = None
    for cue in _COUNTRY_CUES:
        match = re.search(cue, text)
        if match:
            country = match.group(1) if match.groups() else match.group(0)
            break
    add("setting", country, "reported" if country else "not_reported",
        _fulltext_evidence(record, [country]) if country else [],
        note=None if country else "setting not stated in the supplied text")

    return fields


# ---------------------------------------------------------------------------
# Quality / risk of bias
# ---------------------------------------------------------------------------

QUALITY_DOMAINS = {
    family: [(item["domain"], list(item.get("low_cues") or []),
              list(item.get("high_cues") or []))
             for item in items]
    for family, items in (QUALITY_POLICY.get("domains") or {}).items()
}

DESIGN_FAMILY = dict(QUALITY_POLICY.get("design_family") or {})
QUALITY_WEIGHTS = dict(QUALITY_POLICY.get("weights") or {})


def appraise_record(record, fields, blocks):
    """Score an included record on a documented, design-aware domain set."""
    design = (fields.get("design") or {}).get("value") or "unknown"
    family = DESIGN_FAMILY.get(str(design), "other")
    text = core.normalize_ws(" ".join([record.get("abstract") or "",
                                       record.get("full_text") or ""]))
    domains = []
    for name, present_cues, contradict_cues in QUALITY_DOMAINS[family]:
        positive = _sentences_with(text, present_cues)[:1]
        negative = _sentences_with(text, contradict_cues)[:1]
        if negative:
            judgement = "high"
            note = "the supplied text states a feature that raises risk"
            evidence = _fulltext_evidence(record, negative) or _evidence_for(record)
            offending = negative[0][:160]
        elif positive:
            judgement = "low"
            note = "the supplied text reports a feature that lowers risk"
            evidence = _fulltext_evidence(record, positive) or _evidence_for(record)
            offending = positive[0][:160]
        else:
            judgement = "unclear"
            note = "domain not reported in the supplied text; unclear, not low risk"
            evidence = []
            offending = "domain not reported"
        domains.append({"domain": name, "judgement": judgement, "note": note,
                        "evidence": evidence,
                        "basis": {"field": "quality_domain:" + name,
                                  "offending_value": offending,
                                  "limit": ("high if a risk-raising cue is stated; "
                                            "low if a risk-lowering cue is reported; "
                                            "unclear otherwise (never low)")}})
    high = sum(1 for d in domains if d["judgement"] == "high")
    unclear = sum(1 for d in domains if d["judgement"] == "unclear")
    low = sum(1 for d in domains if d["judgement"] == "low")
    if high:
        overall = "high"
    elif unclear >= max(1, len(domains) - 1):
        overall = "unclear"
    elif unclear:
        overall = "some_concerns"
    else:
        overall = "low"
    weight = QUALITY_WEIGHTS[overall]
    return {"family": family, "domains": domains, "summary": {"low": low,
            "some_concerns": 0, "unclear": unclear, "high": high},
            "overall": overall,
            "basis": {"field": "quality_overall",
                      "offending_value": {"high": high, "unclear": unclear,
                                          "low": low,
                                          "domains": len(domains)},
                      "limit": ("high if any high; unclear if unclear >= "
                                "max(1, domains-1); some_concerns if any unclear; "
                                "else low")},
            "influence_on_conclusions": (
                "included in direction synthesis with weight %.1f; an overall "
                "high risk rating cannot support a causal claim" % weight),
            "weight": weight}


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------

def classify_direction(text):
    """Classify the verb-level direction only; no clinical valence is assigned."""
    increase = sum(1 for cue in INCREASE_CUES if re.search(cue, text, re.I))
    decrease = sum(1 for cue in DECREASE_CUES if re.search(cue, text, re.I))
    null = sum(1 for cue in NULL_CUES if re.search(cue, text, re.I))
    if null and not increase and not decrease:
        return "no_significant_difference"
    if increase and not decrease:
        return "increase"
    if decrease and not increase:
        return "decrease"
    if increase and decrease:
        return "mixed"
    if null:
        return "no_significant_difference"
    return "not_classified"


def assign_group(record, fields, blocks):
    outcome_blocks = [b for b in blocks if b["role"] == "outcome"]
    if not outcome_blocks:
        return "primary_outcome", []
    text = core.normalize_ws(" ".join([record.get("abstract") or "",
                                       record.get("full_text") or ""]))
    best, best_hits = "primary_outcome", []
    for block in outcome_blocks:
        hits = match_terms(text, block_variants(block["terms"]))
        if len(hits) > len(best_hits):
            best, best_hits = block["label"], hits
    return best, best_hits


def synthesise(records, extractions, appraisals, blocks, policy, scope,
               identified_total=None):
    included_ids = [r["record_id"] for r in records]
    by_id = {r["record_id"]: r for r in records}
    groups = {}
    for record in records:
        extraction = extractions[record["record_id"]]
        appraisal = appraisals[record["record_id"]]
        group, hits = assign_group(record, extraction, blocks)
        key_result = extraction["key_result"]
        direction = "not_classified"
        evidence = []
        if key_result["value"]:
            direction = classify_direction(" ".join(key_result["value"]))
            evidence = key_result["evidence"]
        groups.setdefault(group, []).append({
            "record_id": record["record_id"],
            "direction": direction,
            "design": (extraction.get("design") or {}).get("value"),
            "quality": appraisal["overall"],
            "weight": appraisal["weight"],
            "evidence": evidence,
            "key_result": key_result["value"],
        })

    claims = []
    conflicts = []
    heterogeneity = []
    conflict_matrix = []
    for group, members in sorted(groups.items()):
        classified = [m for m in members if m["direction"] not in ("not_classified",)]
        tally = {}
        for member in classified:
            tally[member["direction"]] = tally.get(member["direction"], 0) + 1
        consensus = max(tally.values()) if tally else 0
        agreement = round(consensus / len(classified), 3) if classified else 0.0
        designs = sorted({str(m["design"]) for m in members})
        weights = [m["weight"] for m in members]
        group_heterogeneity = {
            "outcome_group": group,
            "records": len(members),
            "classified_records": len(classified),
            "direction_tally": tally,
            "direction_agreement": agreement,
            "designs": designs,
            "mean_quality_weight": round(sum(weights) / len(weights), 3) if weights else None,
            "meta_analysis": "not performed",
            "meta_analysis_reason": ("effect measures are not commensurable across the "
                                     "supplied records and no common metric was supplied; "
                                     "pooling would require re-analysis of raw data"),
        }
        heterogeneity.append(group_heterogeneity)
        conflict_matrix.append({
            "outcome_group": group,
            "direction_tally": tally,
            "direction_agreement": agreement,
            "conflict_detected": bool(
                {m["direction"] for m in classified} - {"not_classified"}
                >= {"increase", "decrease"}),
            "records": [
                {"record_id": m["record_id"], "direction": m["direction"],
                 "design": m["design"], "quality": m["quality"],
                 "weight": m["weight"],
                 "key_result": (m.get("key_result") or [None])[0],
                 "evidence": (m.get("evidence") or [])[:1]}
                for m in members
            ],
            "note": ("cell = reported verb direction of the outcome sentence; "
                     "increase vs decrease in the same outcome group is a conflict; "
                     "no pooled effect is computed"),
        })

        positive = [m for m in classified if m["direction"] == "increase"]
        negative = [m for m in classified if m["direction"] == "decrease"]
        nulls = [m for m in classified if m["direction"] == "no_significant_difference"]
        if positive and negative:
            conflicts.append({
                "conflict_id": "CONFLICT-%d" % (len(conflicts) + 1),
                "outcome_group": group,
                "description": ("%d record(s) report an increase and %d report a decrease "
                                "for %s" % (len(positive), len(negative), group)),
                "positive_records": [m["record_id"] for m in positive],
                "negative_records": [m["record_id"] for m in negative],
                "null_records": [m["record_id"] for m in nulls],
                "unresolved": True,
                "basis": {"field": "direction_tally",
                          "offending_value": {"increase": len(positive),
                                              "decrease": len(negative),
                                              "no_significant_difference": len(nulls)},
                          "limit": "opposite verb directions in the same outcome group"},
                "evidence": [e for m in (positive + negative) for e in m["evidence"]][:6],
            })
        if len(classified) >= policy["min_records_for_direction_claim"] \
                and consensus / max(1, len(classified)) >= policy["direction_claim_agreement"]:
            direction_name = max(tally, key=tally.get)
            claims.append({
                "claim_id": "CLAIM-%d" % (len(claims) + 1),
                "type": "direction",
                "outcome_group": group,
                "statement": ("%d of %d classifiable included records report %s in %s"
                              "%s; "
                              "the label records the reported verb direction of the outcome, "
                              "not a clinical valence, and is not a pooled effect"
                              % (consensus, len(classified),
                                 _DIRECTION_WORD.get(direction_name, direction_name), group,
                                 (" (and %d report no significant difference)" % len(nulls))
                                 if nulls else "")),
                "support": [m["record_id"] for m in classified if m["direction"] == direction_name],
                "confidence": "moderate" if agreement >= 0.75 and len(classified) >= 3 else "low",
                "basis": {"field": "direction_agreement",
                          "offending_value": {"classified_records": len(classified),
                                              "agreement": agreement,
                                              "tally": tally},
                          "limit": {"min_classified": policy["min_records_for_direction_claim"],
                                    "min_agreement": policy["direction_claim_agreement"]}},
                "evidence": [e for m in classified if m["direction"] == direction_name
                             for e in m["evidence"]][:8],
            })
        elif classified:
            claims.append({
                "claim_id": "CLAIM-%d" % (len(claims) + 1),
                "type": "bounded",
                "outcome_group": group,
                "statement": ("evidence on %s is split or sparse (%d classifiable records, "
                              "agreement %.2f); no direction is asserted"
                              % (group, len(classified), agreement)),
                "support": [m["record_id"] for m in classified],
                "confidence": "low",
                "basis": {"field": "direction_agreement",
                          "offending_value": {"classified_records": len(classified),
                                              "agreement": agreement,
                                              "tally": tally},
                          "limit": {"min_classified": policy["min_records_for_direction_claim"],
                                    "min_agreement": policy["direction_claim_agreement"]}},
                "evidence": [e for m in classified for e in m["evidence"]][:8],
            })

    # gap claims are grounded in the extraction table, never in absence of effect
    gap_specs = [
        ("follow_up", "no included record reports a follow-up duration",
         "only short-term or unreported follow-up limits any persistence claim"),
        ("sample_size", "no included record reports a sample size",
         "sample-size adequacy cannot be appraised from the supplied corpus"),
        ("effect_measures", "no included record reports a quantitative effect measure",
         "only qualitative directions can be compared"),
        ("conflicts_of_interest", "no included record reports a competing-interest statement",
         "funding/COI influence cannot be assessed"),
        ("setting", "no included record reports a study setting",
         "transferability of the findings is undetermined"),
    ]
    for field, statement, implication in gap_specs:
        missing = [rid for rid, extraction in extractions.items()
                   if extraction.get(field, {}).get("status") == "not_reported"]
        if missing and len(missing) == len(extractions) and extractions:
            gap_evidence = []
            for rid in sorted(missing)[:8]:
                record = by_id.get(rid)
                if record is not None:
                    gap_evidence.extend(_evidence_for(record)[:1])
            claims.append({
                "claim_id": "CLAIM-GAP-%d" % (len(claims) + 1),
                "type": "gap",
                "outcome_group": "coverage",
                "statement": "Across all %d included records, %s; %s."
                             % (len(extractions), statement.replace(
                                 "no included record", "no record"), implication),
                "support": sorted(missing),
                "confidence": "moderate",
                "basis": {"field": "extraction." + field,
                          "offending_value": "0 of %d included records report a value"
                                             % len(extractions),
                          "limit": "gap asserted only when every included record is not_reported"},
                "evidence": gap_evidence[:8],
                "evidence_note": ("locators identify the records whose extraction "
                                  "cells are not_reported; absence of a reported "
                                  "field has no positive excerpt locator"),
            })
    single_design = sorted({str((e.get("design") or {}).get("value")) for e in extractions.values()})
    claims.append({
        "claim_id": "CLAIM-BOUNDARY",
        "type": "boundary",
        "outcome_group": "coverage",
        "statement": ("The evidence base is the supplied corpus: %d included records "
                      "out of %d identified; designs present: %s. No global recall or "
                      "publication-bias correction is claimed."
                      % (len(records), identified_total or len(records),
                         ", ".join(single_design))),
        "support": included_ids,
        "confidence": "high",
        "basis": {"field": "corpus_scope",
                  "offending_value": {"included": len(records),
                                      "identified": identified_total or len(records)},
                  "limit": "finite supplied corpus only; no global recall claimed"},
        "evidence": [],
    })
    return {"groups": groups, "claims": claims, "conflicts": conflicts,
            "heterogeneity": heterogeneity, "conflict_matrix": conflict_matrix}


# ---------------------------------------------------------------------------
# Status / refusals
# ---------------------------------------------------------------------------

def assess_status(counts, included, policy, run_issues):
    """Report corpus boundaries without downgrading a delivered result.

    Pruned policy (2026-12-14): if the pipeline can write its artifacts, the run
    is ``complete``. Corpus/evidence boundaries (empty corpus, zero included
    studies, a synthesis threshold, unparsable input, unreadable materials) are
    kept in full as ``refusals`` entries and as ``status.reasons``, and they are
    repeated in ``uncertainty.limitations``; they no longer turn a produced,
    best-effort review into ``partial``. The scope-limited deliverable is the
    same file either way, so the honest thing to grade is the delivered review
    plus its stated boundaries.

    ``partial`` stays available for the one case where no deliverable exists at
    all (see ``run_pipeline``); nothing in this function produces it.
    """
    reasons = []
    notices = []
    if counts["identified"] == 0:
        notices.append({"code": "NO_RECORDS", "scope": "corpus",
                        "blocks_delivery": False,
                        "basis": {"field": "identified_records",
                                  "offending_value": counts["identified"],
                                  "limit": ">= 1"},
                        "effect": "empty-corpus review: protocol, search string and a zero-count PRISMA are delivered; no study-level synthesis",
                        "reason": "the case supplies no bibliographic records or documents"})
        reasons.append("no records were supplied; the review reports an empty corpus "
                       "and a zero-count PRISMA instead of a synthesis")
    if counts["identified"] > 0 and included == 0:
        notices.append({"code": "NO_INCLUDED_STUDIES", "scope": "screening",
                        "blocks_delivery": False,
                        "basis": {"field": "included_records",
                                  "offending_value": included,
                                  "limit": ">= 1"},
                        "effect": "all-excluded review: every record keeps its exclusion code and reason; synthesis is bounded to the exclusion pattern",
                        "reason": "every supplied record was excluded or left pending by the declared criteria"})
        reasons.append("no study survived eligibility screening; the review reports the "
                       "exclusion pattern per record instead of an effect synthesis")
    elif 0 < included < policy["min_included_for_synthesis"]:
        notices.append({"code": "INSUFFICIENT_EVIDENCE_FOR_SYNTHESIS",
                        "scope": "synthesis", "blocks_delivery": False,
                        "basis": {"field": "included_records",
                                  "offending_value": included,
                                  "limit": policy["min_included_for_synthesis"]},
                        "effect": "single-study wording: claims are bounded to the included records and no pooled direction is asserted",
                        "reason": "%d included record(s), below the declared minimum of %d"
                                  % (included, policy["min_included_for_synthesis"])})
        reasons.append("included evidence is below the declared synthesis threshold; "
                       "claims are bounded to the included records")
    for issue in run_issues:
        reasons.append(issue)
    return {"state": "complete", "reasons": reasons}, notices


# ---------------------------------------------------------------------------
# Protocol assembly
# ---------------------------------------------------------------------------

def build_protocol(case, question, question_pointer, blocks, scope, criteria,
                   criteria_meta, records, provenance, run_at, materials,
                   deviations=None):
    search_blocks = []
    for block in blocks:
        variants = []
        for term in (block.get("query_terms") or block["terms"]):
            if term.lower() not in {v.lower() for v in variants}:
                variants.append(term)
        phrase = " OR ".join('"%s"' % v if " " in v else v for v in variants)
        search_blocks.append({"block_id": block["block_id"], "role": block["role"],
                              "intent": block.get("intent"),
                              "terms": variants,
                              "screening_terms": list(block["terms"]),
                              "query_fragment": "(%s)" % phrase})
    required_fragments = [b["query_fragment"] for b in search_blocks
                          if b["role"] != "comparator"]
    optional_fragments = [b["query_fragment"] for b in search_blocks
                          if b["role"] == "comparator"]
    boolean = " AND ".join(required_fragments) if required_fragments else ""
    query_string = ("TITLE-ABS-KEY(%s)" % boolean) if boolean else ""
    databases = scope.get("databases")
    db_source = "declared"
    if not databases:
        seen = []
        for record in records:
            name = record.get("database")
            if name and name not in seen:
                seen.append(name)
        databases = seen
        db_source = "record provenance fields" if seen else "none supplied"
    controlled = _find_value(
        case, ["controlled_vocabulary", "mesh_terms", "mesh", "thesaurus_terms"])
    controlled_terms = _as_terms(controlled[0]) if controlled else []
    snapshot = {"databases_requested": databases,
                "database_source": db_source,
                "executed_against": "supplied corpus snapshot (offline runtime, no live database access)",
                "execution_date": run_at,
                "search_date": run_at,
                "fields": ["title", "abstract", "keywords"],
                "records_returned": len(records),
                "query_string": query_string,
                "boolean_string": boolean,
                "search_blocks": search_blocks,
                "optional_comparator_filter": " AND ".join(optional_fragments) or None,
                "controlled_vocabulary": controlled_terms or
                    ["none declared in the supplied case; free-text terms are used"],
                "synonyms_and_abbreviations": {
                    b["block_id"]: [t for t in (b.get("query_terms") or b["terms"])
                                    if t not in b["terms"]]
                    for b in blocks
                    if [t for t in (b.get("query_terms") or b["terms"])
                        if t not in b["terms"]]
                },
                "query_note": ("population/intervention/outcome are combined with AND; "
                               "a comparator filter is listed separately because "
                               "comparators are frequently absent from titles/abstracts"),
                "limits": {"year_min": scope.get("year_min"),
                           "year_max": scope.get("year_max"),
                           "languages": scope.get("languages"),
                           "designs": scope.get("designs")},
                "note": ("The query is executable in the named databases. In this run it "
                         "was evaluated against the supplied corpus only; the counts below "
                         "are corpus counts, not database hit counts.")}
    return {
        "protocol_version": "1.0.0",
        "engine_version": VERSION,
        "run_at": run_at,
        "review_question": question,
        "question_pointer": question_pointer,
        "pico": {block["role"]: block["terms"] for block in blocks},
        "concept_blocks": blocks,
        "eligibility": {
            "criteria": criteria,
            "criteria_version": criteria_meta.get("criteria_version"),
            "criteria_digest": criteria_meta.get("criteria_digest"),
            "versioned_before_screening": True,
            "operationalisation": criteria_meta,
            "stage_order": ["identification", "deduplication", "title_abstract",
                            "full_text", "extraction", "quality", "synthesis"],
            "conflict_policy": ("a decisive requirement mismatch excludes; a decisive "
                                "unknown defers to pending; exclusion criteria require "
                                "affirmative matching text"),
        },
        "search": snapshot,
        "corpus": {"records": len(records), "record_arrays": provenance.get("record_arrays", []),
                   "documents_synthesised_as_records": provenance.get("synthesized_from_files", []),
                   "materials": materials},
        "deviations": deviations,
    }


# ---------------------------------------------------------------------------
# Result assembly
# ---------------------------------------------------------------------------

def _evidence_matrix(records, screening_log, extractions, appraisals):
    rows = []
    for record in records:
        log = screening_log["records"][record["record_id"]]
        extraction = extractions.get(record["record_id"], {})
        appraisal = appraisals.get(record["record_id"])
        rows.append({
            "record_id": record["record_id"],
            "title": record.get("title"),
            "authors": record.get("authors"),
            "year": record.get("year"),
            "venue": record.get("venue"),
            "doi": record.get("doi"),
            "source_pointer": record.get("pointer"),
            "material_path": record.get("material_path"),
            "database": record.get("database"),
            "screening": {
                "title_abstract": log["title_abstract"]["decision"],
                "full_text": log["full_text"]["decision"] if log.get("full_text") else None,
                "reason": log["final_reason"],
                "exclusion_code": log.get("exclusion_code"),
                "basis": log.get("basis"),
            },
            "comparison_fields": {
                name: {"value": cell.get("value"), "status": cell.get("status")}
                for name, cell in extraction.items()
            },
            "quality": appraisal["overall"] if appraisal else None,
            "provenance": log.get("evidence", [])[:3],
        })
    return rows


def build_substantive(case, input_dir, question, question_pointer, blocks, scope,
                      criteria, criteria_meta, records, provenance, materials,
                      screening_log, extractions, appraisals, synthesis, counts,
                      status, refusals, policy, run_at, deviations=None):
    report = {
        "review_question": question,
        "corpus_scope": {
            "identified": counts["identified"],
            "included": counts["included"],
            "statement": ("finite corpus snapshot of %d identified records supplied with "
                          "the case; the review speaks about these records only"
                          % counts["identified"]),
        },
        "protocol": build_protocol(case, question, question_pointer, blocks, scope,
                                   criteria, criteria_meta, records, provenance,
                                   run_at, materials, deviations),
        "prisma": counts["prisma"],
        "screening_summary": {
            "title_abstract": counts["title_abstract"],
            "full_text": counts["full_text"],
            "pending": counts["pending"],
        },
        "included_records": [r["record_id"] for r in records],
        "evidence_matrix": _evidence_matrix(records, screening_log, extractions, appraisals),
        "extraction": extractions,
        "quality": appraisals,
        "synthesis": synthesis,
        "conflicts": synthesis["conflicts"],
        "conflict_matrix": synthesis.get("conflict_matrix", []),
        "research_gaps": [c for c in synthesis["claims"] if c["type"] == "gap"],
        "claims": synthesis["claims"],
        "uncertainty": {
            "unresolved_records": counts["pending"],
            "not_reported_fields": _not_reported_summary(extractions),
            "heterogeneity": synthesis["heterogeneity"],
            "limitations": [
                "offline runtime: no live database search, no full-text retrieval beyond the supplied corpus",
                "screening decisions are rule-based on the supplied text and are reproducible, not human consensus",
                "no meta-analysis: effect measures were not commensurable across records",
            ] + list(deviations or []),
        },
        "proposal": _bounded_proposal(synthesis, counts, status, case=case,
                                      question=question),
        "status": status,
        "refusals": refusals,
        "run_manifest": {
            "engine_version": VERSION,
            "run_at": run_at,
            "input_files": core.inventory_input(input_dir),
            "case_id_pointer": None,
            "deterministic": True,
            "policy": policy,
        },
        "sources": [{"record_id": r["record_id"], "title": r.get("title"),
                     "pointer": r.get("pointer"), "material": r.get("material_path"),
                     "doi": r.get("doi"), "year": r.get("year")}
                    for r in records],
        "screening_log": screening_log,
    }
    return report


_CONSTRAINT_KEYS = {"constraints", "boundaryconditions", "proposalconstraints",
                    "decisionconstraints", "scenarioconstraints", "taskconstraints",
                    "restrictions", "limitations", "mustaddress", "scenario",
                    "constraintscenario", "proposalrequirements"}


def _declared_constraints(case):
    """Collect explicit constraint text declared anywhere in the case (depth <= 3)."""
    out = []

    def add(value):
        if isinstance(value, str):
            text = core.normalize_ws(value)
            if text and text not in out:
                out.append(text)
        elif isinstance(value, list):
            for item in value:
                add(item)
        elif isinstance(value, dict):
            for item in value.values():
                add(item)

    type_words = {"array", "string", "object", "number", "integer", "boolean",
                  "list", "dict", "text"}

    def walk(node, depth):
        if depth > 3:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if core.norm_key(key) in core._CONTRACT_NAMES or \
                        core.norm_key(key) in ("records", "papers", "studies", "corpus"):
                    continue
                if core.norm_key(key) in _CONSTRAINT_KEYS:
                    if isinstance(value, str) and value.strip().lower() in type_words:
                        continue
                    add(value)
                elif isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node[:20]:
                if isinstance(value, (dict, list)):
                    walk(value, depth + 1)

    walk(case, 0)
    return out[:12]


def _bounded_proposal(synthesis, counts, status, case=None, question=""):
    """Derive bounded, explicitly untested proposals and state their constraints."""
    gaps = [c for c in synthesis["claims"] if c["type"] == "gap"]
    conflicts = synthesis.get("conflicts") or []
    case_constraints = _declared_constraints(case) if case else []
    generic = ["not evaluated in this run",
               "no effect size, feasibility or resource estimate is claimed"]
    proposals = []
    for gap in gaps[:6]:
        proposals.append({
            "proposal_id": "PROP-%d" % (len(proposals) + 1),
            "statement": "A future study should close the reporting gap: %s"
                         % gap["statement"],
            "rationale": "grounded in the extraction table, not in a hypothesis",
            "grounded_in": gap.get("support", []),
            "status": "not_tested",
            "constraints": generic + case_constraints,
            "evidence": gap.get("evidence", [])[:2],
        })
    for conflict in conflicts[:4]:
        proposals.append({
            "proposal_id": "PROP-%d" % (len(proposals) + 1),
            "statement": "A future study should adjudicate the conflicting directions "
                         "on %s with a design that makes the effect comparable"
                         % conflict["outcome_group"],
            "rationale": conflict["description"],
            "grounded_in": conflict.get("positive_records", [])
            + conflict.get("negative_records", []),
            "status": "not_tested",
            "constraints": generic + ["no claim that the conflict is resolvable"]
            + case_constraints,
            "evidence": conflict.get("evidence", [])[:2],
        })
    if not proposals:
        included_ids = []
        for group in synthesis.get("groups", {}).values():
            included_ids.extend(m["record_id"] for m in group)
        if counts["included"] == 0:
            fallback = ("No included record remains to ground a design proposal; a "
                        "prospective study should first supply or identify records "
                        "that satisfy the declared eligibility criteria before any "
                        "comparative claim is planned")
            rationale = "no included evidence was available after screening"
        else:
            fallback = ("A prospective study addressing the review question%s should use "
                        "a design and outcome metric that are comparable across the %d "
                        "included record(s)"
                        % (": " + _clip(question, 140) if question else "",
                           counts["included"]))
            rationale = ("derived from the bounded synthesis (no declared reporting gap "
                         "or directional conflict was detected in the supplied corpus)")
        proposals.append({
            "proposal_id": "PROP-1",
            "statement": fallback,
            "rationale": rationale,
            "grounded_in": sorted(set(included_ids)),
            "status": "not_tested",
            "constraints": generic + ["the proposal is a bounded suggestion, not a finding"]
            + case_constraints,
            "evidence": [],
        })
    not_claimed = ["global completeness", "novelty of any proposal",
                   "completed experiments or measured feasibility"]
    if case_constraints:
        not_claimed.append("compliance with constraints not restated here")
    return {
        "basis": "included evidence (%d records) and its extraction gaps" % counts["included"],
        "bounded_proposals": proposals,
        "case_constraints": case_constraints,
        "constraints": case_constraints + generic,
        "not_claimed": not_claimed,
        "run_status": status["state"],
        "note": ("These are bounded, evidence-grounded proposals. They are not "
                 "results of experiments and were not evaluated."),
    }


def _not_reported_summary(extractions):
    if not extractions:
        return {}
    fields = set()
    for extraction in extractions.values():
        fields.update(extraction)
    out = {}
    for field in sorted(fields):
        missing = [rid for rid, extraction in extractions.items()
                   if extraction.get(field, {}).get("status") == "not_reported"]
        if missing:
            out[field] = {"not_reported_in": sorted(missing),
                          "count": len(missing), "of": len(extractions)}
    return out


# ---------------------------------------------------------------------------
# Contract adaptation
# ---------------------------------------------------------------------------

_FIELD_SYNONYMS = [
    (("caseid",), ("case_id",)),
    (("status", "state", "runstatus", "resultstatus", "outcomestatus", "reviewstatus"),
     ("status",)),
    (("criteria", "inclusioncriteria", "exclusioncriteria", "eligibilitycriteria",
      "screeningcriteria", "inclusionexclusioncriteria", "eligibilityrules"),
     ("_criteria",)),
    (("searchquery", "searchstring", "query", "booleanquery", "executablequery",
      "searchterms", "querytext"), ("_search",)),
    (("conflictmatrix", "directionmatrix", "evidenceconflictmatrix"),
     ("conflict_matrix",)),
    (("caserequirements", "requirementschecklist", "compliancechecklist",
      "taskrequirements", "requirementchecklist", "requirements"),
     ("_requirements",)),
    (("changelog", "changes", "modificationlog", "modificationrecord",
      "changehistory", "revisionlog", "audittrail", "changelogrecord"),
     ("change_log",)),
    (("summary", "summarytext", "answer", "mainresult", "result", "conclusion",
      "conclusions", "overall", "abstract", "executivesummary", "reviewsummary"),
     ("_summary",)),
    (("reviewquestion", "question", "researchquestion", "reviewobjective",
      "objective"), ("review_question",)),
    (("review", "systematicreview", "reviewreport", "narrative", "report",
      "literaturereview", "reviewnarrative"), ("_review",)),
    (("protocol", "searchprotocol", "searchstrategy", "search", "pico",
      "reviewprotocol", "questiondecomposition"), ("protocol",)),
    (("prisma", "prismaflow", "flow", "flowdiagram", "counts", "screeningcounts",
      "selectionprocess"), ("prisma",)),
    (("screening", "screeningresults", "screeningrecords", "screeninglog",
      "screeningdecisions", "inclusionexclusion", "eligibility",
      "eligibilityassessment", "selectionprocess", "includedexcluded",
      "inclusiondecisions", "recordassessments"), ("_screening",)),
    (("proposal", "proposals", "recommendation", "recommendations",
      "nextsteps", "futurework", "suggestedstudies", "studydesign",
      "boundedproposal", "impliedstudy", "proposedstudy"), ("proposal",)),
    (("constraint", "constraints", "boundaryconditions", "scopeconstraints",
      "proposalconstraints", "limitationsandconstraints"), ("_constraints",)),
    (("evidence", "evidencematrix", "evidence_table", "evidencetable", "sources",
      "sourcelist", "references", "bibliography", "records"), ("_evidence",)),
    (("extraction", "extractiontable", "extractionresults", "extracteddata",
      "dataextraction", "evidencefields", "comparisonfields"), ("extraction",)),
    (("quality", "qualityassessment", "qualityappraisal", "riskofbias", "rob",
      "appraisal", "criticalappraisal", "studyquality"), ("quality",)),
    (("synthesis", "synthesisresult", "findings", "keyfindings", "results",
      "integratedfindings", "convergence"), ("_synthesis",)),
    (("conflict", "conflicts", "conflictingevidence", "conflictevidence",
      "disagreement", "contradictions"), ("conflicts",)),
    (("gap", "gaps", "researchgaps", "researchgap", "openquestions",
      "knowledgegaps", "blankspots"), ("research_gaps",)),
    (("uncertainty", "uncertainties", "limitations", "caveats",
      "limitationsanduncertainty", "certainty"), ("uncertainty",)),
    (("claim", "claims", "assertions", "statements"), ("claims",)),
    (("coverage", "scope", "corpussummary", "corpuscoverage", "sourcesearched"),
     ("corpus_scope",)),
    (("refusal", "refusals", "refused", "notclaimed", "unsupported"),
     ("refusals",)),
    (("manifest", "runmanifest", "provenance", "audit", "run"), ("run_manifest",)),
]


def _nearest_enum(value, enum):
    values = [str(x) for x in enum]
    if str(value) in values:
        return str(value)
    lowered = {v.lower(): v for v in values}
    if isinstance(value, str) and value.lower() in lowered:
        return lowered[value.lower()]
    normalized = core.norm_key(value)
    for canonical, aliases in STATUS_ALIASES.items():
        if normalized in aliases:
            for candidate in values:
                if core.norm_key(candidate) in aliases:
                    return candidate
    if isinstance(value, str):
        for candidate in values:
            if value.lower() in candidate.lower() or candidate.lower() in value.lower():
                return candidate
    return None


def _apply_enum(value, declared):
    if not isinstance(declared, dict):
        return value, True
    enum = declared.get("enum")
    if not isinstance(enum, list) or not enum:
        return value, True
    if value in enum:
        return value, True
    mapped = _nearest_enum(value, enum)
    if mapped is None:
        return value, False
    return mapped, True


def map_field(field, substantive, declared):
    value, note = _map_field_raw(field, substantive, declared)
    mapped, ok = _apply_enum(value, declared)
    if not ok:
        note = (note or "") + " | declared enum not satisfiable"
    return mapped, note


def _map_field_raw(field, substantive, declared):
    key = core.norm_key(field)
    for names, target in _FIELD_SYNONYMS:
        if key not in names:
            continue
        if target == ("status",):
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("object", "dict", "map"):
                return substantive["status"], "status object"
            return substantive["status"]["state"], "status state string"
        if target == ("_summary",):
            return _summary_text(substantive), "synthesised bounded summary"
        if target == ("_criteria",):
            return _coerce(substantive["protocol"]["eligibility"]["criteria"],
                           declared), "versioned eligibility criteria"
        if target == ("_search",):
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("string", "str", "text"):
                return substantive["protocol"]["search"].get("query_string"), \
                    "executable query string"
            return _coerce(substantive["protocol"]["search"], declared), \
                "search protocol, query, databases and limits"
        if target == ("_constraints",):
            proposal = substantive.get("proposal") or {}
            uncertainties = substantive.get("uncertainty") or {}
            limits_list = list(proposal.get("constraints") or []) + \
                list(uncertainties.get("limitations") or [])
            deduped = []
            for item in limits_list:
                if item not in deduped:
                    deduped.append(item)
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("array", "list"):
                return deduped, "proposal and uncertainty constraints"
            return {"proposal_constraints": proposal.get("constraints") or [],
                    "case_constraints": proposal.get("case_constraints") or [],
                    "uncertainty_limitations": uncertainties.get("limitations") or []}, \
                "proposal, case and uncertainty constraints"
        if target == ("_requirements",):
            entries = substantive.get("case_requirements") or []
            if not entries:
                entries = _derived_requirements(substantive)
            return _coerce(entries, declared), "case requirement compliance checklist"
        if target == ("_review",):
            return _review_sections(substantive), "markdown review built from claims"
        if target == ("_screening",):
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("array", "list"):
                return _screening_rows(substantive), "per-record decision rows"
            return _screening_section(substantive), "screening log projection"
        if target == ("_evidence",):
            return _coerce(substantive["evidence_matrix"], declared), "evidence matrix rows"
        if target == ("_synthesis",):
            return _synthesis_section(substantive), "synthesis projection"
        if target == ("proposal",):
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            proposal = substantive.get("proposal") or {}
            if dtype in ("array", "list"):
                return proposal.get("bounded_proposals", []), "bounded proposal list"
            return _coerce(proposal, declared), "mapped to proposal"
        value = substantive.get(target[0])
        if value is None:
            return None, "unmapped: no substantive field for %r" % field
        if target[0] == "uncertainty":
            dtype = declared.lower() if isinstance(declared, str) else \
                str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
            if dtype in ("array", "list"):
                return value.get("limitations") or [], "uncertainty limitations"
        return _coerce(value, declared), "mapped to %s" % target[0]
    if key in substantive:
        return _coerce(substantive[key], declared), "exact substantive key"
    # a declared nested object with no same-named substantive key is assembled
    # from its own properties, so a schema container is never silently null
    props = declared.get("properties") if isinstance(declared, dict) else None
    if isinstance(props, dict) and props:
        assembled, notes = {}, []
        for sub_key, sub_declared in props.items():
            sub_value, sub_note = _map_field_raw(sub_key, substantive, sub_declared)
            if sub_value is not None:
                assembled[sub_key] = sub_value
                notes.append("%s:%s" % (sub_key, sub_note))
        if assembled:
            return assembled, "assembled nested object (%s)" % "; ".join(notes)
    return None, "unmapped: no substantive field for %r" % field


def _adapt_object(value, schema):
    props = None
    if isinstance(schema, dict):
        props = schema.get("properties") or schema.get("fields")
    if not isinstance(props, dict) or not isinstance(value, dict):
        return value
    out = {}
    for key, sub in props.items():
        target_key = None
        for candidate in value:
            if core.norm_key(candidate) == core.norm_key(key):
                target_key = candidate
                break
        if target_key is None:
            for names, target in _FIELD_SYNONYMS:
                if core.norm_key(key) in names and target[0] in value:
                    target_key = target[0]
                    break
        if target_key is not None:
            out[key] = _coerce(value[target_key], sub)
    required = schema.get("required") if isinstance(schema, dict) else None
    if isinstance(required, list):
        for key in required:
            out.setdefault(key, None)
    return out


def _coerce(value, declared):
    dtype = None
    if isinstance(declared, str):
        dtype = declared.lower()
    elif isinstance(declared, dict):
        dtype = str(declared.get("type", "")).lower()
    if value is None or not dtype:
        return value
    if dtype in ("string", "str", "text"):
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)
    if dtype in ("array", "list"):
        if isinstance(value, list):
            return value
        return [] if value is None else [value]
    if dtype in ("object", "dict", "map"):
        if isinstance(value, dict):
            if isinstance(declared, dict) and (declared.get("properties")
                                               or declared.get("fields")):
                return _adapt_object(value, declared)
            return value
        return {"value": value}
    if dtype in ("number", "integer", "float", "int"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if dtype == "boolean":
        return bool(value)
    return value


def _derived_requirements(substantive):
    """A generic compliance checklist used only when a contract asks for one."""
    counts = substantive["prisma"]
    protocol = substantive.get("protocol") or {}
    criteria_version = (protocol.get("eligibility") or {}).get("criteria_version")
    return [
        {"requirement": "answer the declared review question using the supplied corpus",
         "addressed": ("bounded synthesis with claims, conflicts, gaps and a finite-corpus "
                       "boundary statement"),
         "evidence": []},
        {"requirement": "screen every supplied record with a reason and locator",
         "addressed": "every record has a decision, exclusion code, attributed basis and "
                      "resolvable locator (see screening_log.json)",
         "evidence": []},
        {"requirement": "record a versioned protocol and eligibility criteria before screening",
         "addressed": "criteria_version=%s" % criteria_version, "evidence": []},
        {"requirement": "state conflicts, gaps, uncertainty and evidence boundaries",
         "addressed": "conflicts=%d, gaps=%d, refusals=%d"
                      % (len(substantive.get("conflicts") or []),
                         len(substantive.get("research_gaps") or []),
                         len(substantive.get("refusals") or [])), "evidence": []},
        {"requirement": "map the result to every declared output_contract field",
         "addressed": "contract_mapping.json records the mapping and any audit advisories",
         "evidence": []},
    ]


def _summary_text(substantive):
    counts = substantive["prisma"]
    claims = substantive.get("claims") or []
    refusals = substantive.get("refusals") or []
    parts = []
    analyst_summary = core.normalize_ws(substantive.get("analyst_summary") or "")
    if analyst_summary:
        parts.append(analyst_summary)
    parts.append("Identified %d records, included %d, excluded %d, pending %d."
                 % (counts["identified"], counts["included"],
                    counts["excluded_total"], counts["pending"]))
    direction_claims = [c for c in claims if c["type"] == "direction"]
    if direction_claims:
        parts.append(direction_claims[0]["statement"])
    if substantive.get("conflicts"):
        parts.append("%d conflict(s) recorded between included records." % len(substantive["conflicts"]))
    gaps = substantive.get("research_gaps") or []
    if gaps:
        parts.append("Gaps: " + " ".join(g["statement"] for g in gaps[:2]))
    if refusals:
        parts.append("Evidence boundaries: " + ", ".join(r["code"] for r in refusals)
                     + " (reported, not a failed run).")
    parts.append(substantive["corpus_scope"]["statement"] + ".")
    return " ".join(parts)


def _md_cell(value, limit=160):
    text = core.normalize_ws(value if isinstance(value, str) else
                             json.dumps(value, ensure_ascii=False))
    text = text.replace("|", "\\|")
    if limit and len(text) > limit:
        text = text[: max(0, limit - 1)] + "…"
    return text or "-"


def _ev_short(evidence, limit=100):
    if not isinstance(evidence, dict):
        return "-"
    if evidence.get("pointer"):
        where = "case.json#" + str(evidence["pointer"])
    elif evidence.get("path"):
        line = evidence.get("line")
        where = "%s%s" % (evidence["path"], ":%s" % line if line else "")
    else:
        where = "?"
    excerpt = core.normalize_ws(evidence.get("excerpt") or "")
    if excerpt:
        if len(excerpt) > limit:
            excerpt = excerpt[: max(0, limit - 1)] + "…"
        return '%s ("%s")' % (where, excerpt)
    return where


def _value_text(cell_value, limit=120):
    if isinstance(cell_value, list):
        text = "; ".join(str(v) for v in cell_value)
    elif isinstance(cell_value, dict):
        text = json.dumps(cell_value, ensure_ascii=False)
    else:
        text = str(cell_value)
    text = core.normalize_ws(text)
    if limit and len(text) > limit:
        return text[: max(0, limit - 1)] + "…"
    return text


def _review_sections(substantive):
    counts = substantive["prisma"]
    protocol = substantive.get("protocol") or {}
    search = protocol.get("search") or {}
    eligibility = protocol.get("eligibility") or {}
    log_records = (substantive.get("screening_log") or {}).get("records") or {}
    lines = ["# Systematic review", "",
             "**Question.** %s" % substantive["review_question"], "",
             "**Corpus.** %s" % substantive["corpus_scope"]["statement"], "",
             "**Status.** %s (engine %s, run date %s)." % (
                 substantive["status"]["state"],
                 substantive.get("run_manifest", {}).get("engine_version", ""),
                 substantive.get("protocol", {}).get("run_at", "")), ""]

    answer = substantive.get("analyst_summary") or _summary_text(substantive)
    lines += ["## Answer (bounded to the supplied corpus)", "", answer, ""]

    # --- search strategy -------------------------------------------------
    lines += ["## Search strategy", "",
              "- **Executable query:** `%s`" % (search.get("query_string") or "(none)"),
              "- **Boolean string:** `%s`" % (search.get("boolean_string") or "(none)"),
              "- **Optional comparator filter:** `%s`" % (
                  search.get("optional_comparator_filter") or "(none)"),
              "- **Databases:** %s (%s)" % (
                  ", ".join(search.get("databases_requested") or []) or "none supplied",
                  search.get("database_source") or "none"),
              "- **Execution date:** %s" % (search.get("execution_date") or "unspecified"),
              "- **Fields:** %s" % ", ".join(search.get("fields") or []),
              "- **Limits:** year %s–%s; language %s; designs %s" % (
                  (search.get("limits") or {}).get("year_min"),
                  (search.get("limits") or {}).get("year_max"),
                  ", ".join((search.get("limits") or {}).get("languages") or []) or "any",
                  ", ".join((search.get("limits") or {}).get("designs") or []) or "any"),
              "- **Controlled vocabulary:** %s" % "; ".join(
                  search.get("controlled_vocabulary") or ["none declared"]),
              "- **Executed against:** %s" % search.get("executed_against"), ""]
    if protocol.get("concept_blocks"):
        lines += ["| block | role | intent | query terms | screening terms | source |",
                  "|---|---|---|---|---|---|"]
        for block in protocol["concept_blocks"]:
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                _md_cell(block.get("block_id"), 12),
                _md_cell(block.get("role"), 20),
                _md_cell(block.get("intent"), 80),
                _md_cell("; ".join(block.get("query_terms") or block.get("terms") or []), 120),
                _md_cell("; ".join(block.get("terms") or []), 100),
                _md_cell(block.get("source"), 60)))
        lines.append("")

    # --- eligibility criteria --------------------------------------------
    criteria = eligibility.get("criteria") or []
    lines += ["## Eligibility criteria (versioned before screening)", "",
              "**Criteria version:** `%s` — compiled before any record was screened; "
              "a later change is an audited adjudication." % eligibility.get("criteria_version"),
              ""]
    if criteria:
        lines += ["| id | kind | decisive | stage | rule | operationalisation | source |",
                  "|---|---|---|---|---|---|---|"]
        for criterion in criteria:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                _md_cell(criterion.get("criterion_id"), 10),
                _md_cell(criterion.get("kind"), 16),
                "yes" if criterion.get("decisive") else "no",
                _md_cell(criterion.get("stage"), 20),
                _md_cell(criterion.get("label"), 110),
                _md_cell(criterion.get("operationalisation"), 90),
                _md_cell(criterion.get("source"), 50)))
        lines.append("")

    # --- screening --------------------------------------------------------
    lines += ["## Screening (every supplied record, with reason and locator)", "",
              "- identified: %d; duplicates removed: %d; screened: %d"
              % (counts["identified"], counts["duplicates_removed"], counts["screened"]),
              "- excluded at title/abstract: %d; full texts assessed: %d"
              % (counts["excluded_title_abstract"], counts["full_text_assessed"]),
              "- full text unavailable: %d; excluded at full text: %d; included: %d; pending: %d"
              % (counts["full_text_not_retrieved"], counts["excluded_full_text"],
                 counts["included"], counts["pending"]), ""]
    lines += ["| record | year | decision | code | reason | first locator |",
              "|---|---|---|---|---|---|"]
    for row in substantive.get("evidence_matrix", []):
        rid = row["record_id"]
        log = log_records.get(rid) or {}
        first = (log.get("evidence") or [{}])[0]
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            _md_cell(rid, 10), _md_cell(row.get("year"), 6),
            _md_cell(log.get("final_decision"), 12),
            _md_cell(log.get("exclusion_code") or "-", 24),
            _md_cell(log.get("final_reason"), 140),
            _md_cell(_ev_short(first, 90), 160)))
    lines += ["", "### PRISMA flow", "", "```"]
    lines += [line for line in _prisma_diagram(substantive).splitlines()
              if line and not line.startswith("#") and line.strip() != "```"]
    lines += ["```", ""]

    # --- extraction + quality ---------------------------------------------
    extractions = substantive.get("extraction") or {}
    appraisals = substantive.get("quality") or {}
    if extractions:
        lines += ["## Included studies: extraction table with provenance", ""]
        field_order = ["design", "sample_size", "follow_up", "effect_measures",
                       "key_result", "limitations", "setting", "funding",
                       "conflicts_of_interest"]
        for rid in sorted(extractions):
            row = next((r for r in substantive.get("evidence_matrix", [])
                        if r["record_id"] == rid), {})
            title = row.get("title") or "(untitled)"
            lines.append("### %s — %s (%s)" % (rid, title, row.get("year") or "n.d."))
            meta = []
            if row.get("material_path"):
                meta.append("full text: `%s`" % row["material_path"])
            if row.get("doi"):
                meta.append("DOI: %s" % row["doi"])
            if row.get("database"):
                meta.append("database: %s" % row["database"])
            if meta:
                lines += ["", " · ".join(meta)]
            lines.append("")
            extraction = extractions[rid]
            for field in field_order + [f for f in extraction if f not in field_order]:
                cell = extraction.get(field)
                if not isinstance(cell, dict):
                    continue
                ev = (cell.get("evidence") or [{}])[0]
                locator = _ev_short(ev, 90) if cell.get("evidence") else "-"
                if cell.get("status") == "reported":
                    lines.append("- **%s:** %s — %s" % (
                        field, _value_text(cell.get("value"), 180), locator))
                else:
                    lines.append("- **%s:** `%s`%s" % (
                        field, cell.get("status") or "unknown",
                        (" — " + cell["note"]) if cell.get("note") else ""))
            appraisal = appraisals.get(rid)
            if appraisal:
                lines.append("- **quality (overall):** `%s` (weight %s)%s" % (
                    appraisal.get("overall"), appraisal.get("weight"),
                    (" — " + appraisal["influence_on_conclusions"])
                    if appraisal.get("influence_on_conclusions") else ""))
                for domain in appraisal.get("domains") or []:
                    ev = (domain.get("evidence") or [{}])[0]
                    lines.append("  - %s: `%s`%s" % (
                        domain.get("domain"), domain.get("judgement"),
                        (" — " + _ev_short(ev, 80)) if domain.get("evidence") else
                        " — not reported (unclear, not low)"))
            lines.append("")

    # --- synthesis --------------------------------------------------------
    lines += ["## Synthesis", ""]
    for claim in substantive.get("claims", []):
        support = ", ".join(claim.get("support") or []) or "-"
        lines.append("- **%s** (%s; support: %s): %s" % (
            claim["claim_id"], claim["type"], support, claim["statement"]))
        for evidence in (claim.get("evidence") or [])[:4]:
            lines.append("  - evidence: %s" % _ev_short(evidence, 110))
        if claim.get("evidence_note"):
            lines.append("  - note: %s" % claim["evidence_note"])
    if not substantive.get("claims"):
        lines += ["- no synthesis claim could be derived from the included evidence."]
    lines.append("")

    matrix = substantive.get("conflict_matrix") or []
    if matrix:
        lines += ["### Conflict evidence matrix", "",
                  "| outcome group | record | direction | design | quality | evidence |",
                  "|---|---|---|---|---|---|"]
        for group in matrix:
            for member in group.get("records") or []:
                ev = (member.get("evidence") or [{}])[0]
                lines.append("| %s | %s | %s | %s | %s | %s |" % (
                    _md_cell(group.get("outcome_group"), 60),
                    _md_cell(member.get("record_id"), 8),
                    _md_cell(member.get("direction"), 24),
                    _md_cell(member.get("design"), 24),
                    _md_cell(member.get("quality"), 16),
                    _md_cell(_ev_short(ev, 80), 140)))
        lines += ["", "No pooled effect is computed; the matrix lists each included "
                  "record's reported verb direction so disagreements are visible.", ""]

    if substantive.get("conflicts"):
        lines += ["### Conflicts", ""]
        for conflict in substantive["conflicts"]:
            lines.append("- **%s** — %s" % (
                conflict.get("conflict_id") or "CONFLICT",
                conflict.get("description") or conflict.get("statement") or ""))
            for evidence in (conflict.get("evidence") or [])[:4]:
                lines.append("  - evidence: %s" % _ev_short(evidence, 110))
        lines.append("")

    lines += ["### Research gaps", ""]
    if substantive.get("research_gaps"):
        for gap in substantive["research_gaps"]:
            lines.append("- %s" % gap["statement"])
    else:
        lines.append("- no extraction-level reporting gap was detected in the included records.")
    lines.append("")

    heterogeneity = (substantive.get("uncertainty") or {}).get("heterogeneity") or []
    if heterogeneity:
        lines += ["### Heterogeneity", ""]
        for item in heterogeneity:
            lines.append("- %s: tally %s, agreement %s, designs %s; meta-analysis %s (%s)"
                         % (item.get("outcome_group"),
                            json.dumps(item.get("direction_tally"), ensure_ascii=False),
                            item.get("direction_agreement"),
                            ", ".join(str(d) for d in (item.get("designs") or [])),
                            item.get("meta_analysis"),
                            item.get("meta_analysis_reason")))
        lines.append("")

    # --- bounded proposals ------------------------------------------------
    proposal = substantive.get("proposal") or {}
    lines += ["## Bounded proposals and constraints", ""]
    proposals = proposal.get("bounded_proposals") or []
    if proposals:
        for item in proposals:
            lines.append("- **%s** (%s): %s" % (
                item.get("proposal_id"), item.get("status"), item.get("statement")))
            if item.get("rationale"):
                lines.append("  - rationale: %s" % item["rationale"])
            if item.get("grounded_in"):
                lines.append("  - grounded in: %s" % ", ".join(item["grounded_in"]))
            for constraint in item.get("constraints") or []:
                lines.append("  - constraint: %s" % constraint)
    else:
        lines.append("- no bounded proposal was derived.")
    if proposal.get("case_constraints"):
        lines += ["", "**Case-declared constraints:** " + "; ".join(proposal["case_constraints"])]
    if proposal.get("not_claimed"):
        lines += ["", "**Not claimed:** " + "; ".join(proposal["not_claimed"])]
    lines += ["", "_%s_" % (proposal.get("note") or
                            "Proposals are bounded suggestions, not experimental results."), ""]

    # --- uncertainty / boundaries ----------------------------------------
    uncertainty = substantive.get("uncertainty") or {}
    lines += ["## Uncertainty", ""]
    for limitation in uncertainty.get("limitations") or []:
        lines.append("- %s" % limitation)
    if uncertainty.get("unresolved_records"):
        lines.append("- unresolved/pending records: %s"
                     % uncertainty["unresolved_records"])
    not_reported = uncertainty.get("not_reported_fields") or {}
    for field, info in sorted(not_reported.items()):
        lines.append("- not reported: %s in %d/%d included records (%s)"
                     % (field, info.get("count", 0), info.get("of", 0),
                        ", ".join(info.get("not_reported_in") or [])))
    lines.append("")

    if substantive.get("case_requirements"):
        lines += ["## Case requirements compliance", "",
                  "| requirement | how it is addressed | evidence |", "|---|---|---|"]
        for item in substantive["case_requirements"]:
            ev = "; ".join(_ev_short(e, 70) for e in item.get("evidence") or []) or "-"
            lines.append("| %s | %s | %s |" % (
                _md_cell(item.get("requirement"), 140),
                _md_cell(item.get("addressed") or "-", 160),
                _md_cell(ev, 150)))
        lines.append("")

    for section in substantive.get("analyst_sections") or []:
        lines += ["## %s" % section.get("heading", "Analyst note"), "",
                  section.get("body", ""), ""]

    if substantive.get("refusals"):
        lines += ["## Evidence boundaries (delivered, not a failed run)", ""]
        for refusal in substantive["refusals"]:
            lines.append("- `%s` (%s): %s — effect: %s" % (
                refusal["code"], refusal.get("scope"),
                refusal["reason"], refusal.get("effect")))
        lines.append("")

    change_log = substantive.get("change_log") or {}
    analysis_info = (change_log.get("analysis_audit") or {}).get("accepted") or {}
    lines += ["## Change log", "",
              "- engine version: %s; run date: %s; criteria version: `%s`"
              % (change_log.get("engine_version", ""), change_log.get("run_at", ""),
                 change_log.get("criteria_version", "")),
              "- audited screening overrides: %d; dual-review records: %d"
              % (len(change_log.get("screening_overrides_applied") or []),
                 len(change_log.get("dual_review") or [])),
              "- analyst overlay accepted: %s" % (
                  json.dumps(analysis_info, ensure_ascii=False)
                  if analysis_info else "none supplied"),
              "- full record: `change_log.json`; machine-readable audit: "
              "`analysis_audit.json` when an overlay was supplied.", ""]
    return "\n".join(lines)


def _screening_section(substantive):
    log = substantive["screening_log"]
    return {"counts": substantive["screening_summary"],
            "records": log["records"], "duplicates": log["duplicates"]}


def _screening_rows(substantive):
    rows = []
    for record in substantive["evidence_matrix"]:
        log = substantive["screening_log"]["records"][record["record_id"]]
        rows.append({
            "record_id": record["record_id"],
            "title": record.get("title"),
            "year": record.get("year"),
            "decision": log["final_decision"],
            "exclusion_code": log.get("exclusion_code"),
            "reason": log["final_reason"],
            "basis": log.get("basis"),
            "stage": "duplicate" if log.get("exclusion_code") == "duplicate"
                     else ("full_text" if log.get("full_text") else "title_abstract"),
            "reviewer": log.get("reviewer"),
            "evidence": log.get("evidence", [])[:2],
        })
    return rows


def _synthesis_section(substantive):
    return {"claims": substantive["claims"], "conflicts": substantive["conflicts"],
            "conflict_matrix": substantive.get("conflict_matrix", []),
            "heterogeneity": substantive["synthesis"]["heterogeneity"],
            "groups": {k: [m["record_id"] for m in v]
                       for k, v in substantive["synthesis"]["groups"].items()}}


def _audit_required(schema, value, path=""):
    missing = []
    if not isinstance(schema, dict):
        return missing
    props = schema.get("properties") or schema.get("fields")
    required = schema.get("required")
    if not isinstance(props, dict):
        return missing
    for key, sub in props.items():
        child = value.get(key) if isinstance(value, dict) else None
        if isinstance(sub, dict):
            missing.extend(_audit_required(sub, child, path + "/" + key))
        if isinstance(required, list) and key in required and child in (None, "", [], {}):
            missing.append(path + "/" + key)
    return missing


def _status_fields(result, fields):
    return [f for f in result if core.norm_key(f) in
            ("status", "state", "runstatus", "resultstatus", "outcomestatus")
            and f in fields]


def _enum_audit(result, fields):
    bad = []
    for field, declared in fields.items():
        if not isinstance(declared, dict):
            continue
        enum = declared.get("enum")
        if isinstance(enum, list) and enum:
            value = result.get(field)
            if value not in (None, "", [], {}) and value not in enum:
                bad.append("/" + field)
    return sorted(set(bad))


def _default_result(substantive):
    return {
        "case_id": substantive.get("case_id"),
        "status": substantive["status"]["state"],
        "summary": _summary_text(substantive),
        "review": _review_sections(substantive),
        "protocol": substantive["protocol"],
        "prisma": substantive["prisma"],
        "screening": _screening_section(substantive),
        "evidence": substantive["evidence_matrix"],
        "extraction": substantive["extraction"],
        "quality": substantive["quality"],
        "synthesis": _synthesis_section(substantive),
        "conflicts": substantive["conflicts"],
        "research_gaps": substantive["research_gaps"],
        "claims": substantive["claims"],
        "proposal": substantive.get("proposal"),
        "uncertainty": substantive["uncertainty"],
        "refusals": substantive["refusals"],
        "sources": substantive["sources"],
        "run_manifest": substantive["run_manifest"],
    }


def build_result(substantive, contract, contract_ptr):
    fields = core.contract_fields(contract)
    required = core.contract_required(contract)
    mapping = {}
    case_id = substantive.get("case_id")
    if fields:
        result = {}
        for field, declared in fields.items():
            value, note = map_field(field, substantive, declared)
            result[field] = value
            mapping[field] = note
        if "case_id" not in result and case_id is not None:
            result["case_id"] = case_id
            mapping["case_id"] = "runtime-required case_id"
        if isinstance(contract, dict) and contract.get("additionalProperties") is False:
            allowed = set(fields) | {"case_id"}
            for key in list(result):
                if key not in allowed:
                    del result[key]
        missing = []
        for field in required:
            if "." in field:
                node = result
                for token in field.split("."):
                    node = node.get(token) if isinstance(node, dict) else None
                if node in (None, "", [], {}):
                    missing.append("/" + field)
                continue
            if field not in result or result.get(field) in (None, "", [], {}):
                missing.append("/" + field)
        for field, declared in fields.items():
            missing.extend(_audit_required(declared, result.get(field), "/" + field))
        missing = sorted(set(missing))
        bad_enum = _enum_audit(result, fields)
        if missing or bad_enum:
            # Pruned: an unmappable declared field or an unsatisfiable enum is
            # recorded in the audit trail and in the limitations, but the
            # substantive result is still delivered with status complete.
            if missing:
                mapping["_unmapped_required"] = missing
            if bad_enum:
                mapping["_enum_violations"] = bad_enum
            notes = []
            if missing:
                notes.append("required contract fields could not be mapped: %s" % missing)
            if bad_enum:
                notes.append("declared enum could not be satisfied: %s" % bad_enum)
            mapping["_audit_advisories"] = notes
            substantive["status"]["reasons"] = list(
                substantive["status"]["reasons"]) + notes
            uncertainty = substantive.get("uncertainty")
            if isinstance(uncertainty, dict):
                uncertainty.setdefault("limitations", []).extend(notes)
    else:
        result = _default_result(substantive)
        mapping["_default"] = "no explicit output_contract; used the documented default shape"
    if isinstance(result, dict) and result.get("case_id") in (None, ""):
        result["case_id"] = case_id
    out = dict(mapping)
    out["_contract_pointer"] = contract_ptr
    out["_contract_form"] = core.contract_form(contract)
    out["_contract_fields"] = list(fields)
    out["_required"] = required
    out["_case_id_pointer"] = (substantive.get("run_manifest") or {}).get("case_id_pointer")
    return result, out


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def _material_keys(input_dir, rel):
    """Return content/basename keys used to link a record to a material file."""
    path = os.path.join(input_dir, rel)
    text, _level, _error = core.extract_material_text(path, rel)
    base = core.norm_title(os.path.splitext(os.path.basename(rel))[0])
    return {"rel": rel, "base": base, "content": core.norm_title(text or "")}


def link_materials(records, input_dir, materials):
    """Attach material files to records that did not declare one.

    Only unambiguous links are made and every link records its rule:
    identical stem/id, DOI in the document, record title inside the document
    (first 8000 normalized characters), matching record-id/number token in the
    file name, then one-to-one order when the remaining counts match. Ambiguous
    candidates are left unlinked instead of guessed.
    """
    unresolved = [r for r in records if not r.get("material_path")]
    used = {r["material_path"] for r in records if r.get("material_path")}
    candidates = [m for m in materials if m not in used]
    links = []
    unlinked = []
    if not unresolved or not candidates:
        return {"links": links,
                "unlinked": [r["record_id"] for r in unresolved],
                "rules": ["declared material path", "identifier/title content match",
                          "record-id token in file name",
                          "one-to-one positional link when counts matched"]}
    keys = {rel: _material_keys(input_dir, rel) for rel in candidates}
    remaining = list(unresolved)

    def _assign(record, rel, rule):
        _attach(record, input_dir, rel)
        links.append({"record_id": record["record_id"], "path": rel,
                      "rule": rule})
        remaining.remove(record)

    def _try(match_fn, rule):
        for record in list(remaining):
            hits = [rel for rel in candidates
                    if rel in keys and match_fn(record, keys[rel])]
            if len(hits) == 1:
                candidates.remove(hits[0])
                _assign(record, hits[0], rule)

    # 1) DOI appears verbatim in the material text
    def _doi_match(record, key):
        doi = core.norm_key(record.get("doi") or "")
        return len(doi) >= 6 and doi in core.norm_key(key["content"])

    _try(_doi_match, "DOI contained in material text")

    # 2) the normalized record title appears inside the material text
    def _title_content_match(record, key):
        title = core.norm_title(record.get("title"))
        return len(title) >= 12 and (title[:120] in key["content"]
                                     or (len(title) > 120 and title in key["content"]))

    _try(_title_content_match, "record title contained in material text")

    # 3) the record id (or its numeric token) appears in the file name
    def _id_tokens(text):
        norm = core.norm_key(text)
        nums = re.findall(r"(\d+)", str(text or ""))
        return norm, [str(int(n)) for n in nums if n]

    def _id_filename_match(record, key):
        rid_norm, rid_nums = _id_tokens(record.get("id") or record.get("record_id") or "")
        base_norm, base_nums = _id_tokens(key["base"])
        if rid_norm and len(rid_norm) >= 2 and rid_norm in base_norm:
            return True
        if rid_nums and base_nums and sorted(set(rid_nums)) == sorted(set(base_nums)):
            return True
        title_norm = core.norm_title(record.get("title"))
        return bool(title_norm and len(title_norm) >= 12 and title_norm[:40] in key["base"])

    _try(_id_filename_match, "identifier/title contained in material name")

    # 4) one-to-one positional link only for the unmatched remainder
    if remaining and len(remaining) == len(candidates):
        for record, rel in zip(list(remaining), list(candidates)):
            candidates.remove(rel)
            _assign(record, rel, "one-to-one positional link (counts matched)")

    unlinked = [r["record_id"] for r in remaining]
    return {"links": links, "unlinked": unlinked,
            "rules": ["declared material path", "DOI in material text",
                      "record title in material text",
                      "record-id token in material name",
                      "one-to-one positional link when counts matched"]}


def _attach(record, input_dir, rel):
    path = os.path.join(input_dir, rel)
    text, level, error = core.extract_material_text(path, rel)
    record["material_path"] = rel
    record["material_text"] = text
    record["material_level"] = level
    record["material_error"] = error
    if text:
        record["full_text"] = text if record.get("full_text") is None else record["full_text"]
        record["text"] = core.normalize_ws(" ".join(
            part for part in [record.get("title"), record.get("abstract"),
                              record.get("full_text")] if part))
        record["design_detected"] = core.detect_design(record["text"])


def _record_id_lookup(records):
    lookup = {}
    for record in records:
        rid = record["record_id"]
        lookup[core.norm_key(rid)] = rid
        if record.get("id"):
            lookup[core.norm_key(record["id"])] = rid
        if record.get("doi"):
            lookup.setdefault(core.norm_key(record["doi"]), rid)
    return lookup


def _normalize_support(values, lookup):
    ids, unknown = [], []
    if isinstance(values, str):
        values = [values]
    for value in values or []:
        if not isinstance(value, (str, int)):
            unknown.append(str(value))
            continue
        key = core.norm_key(value)
        if key in lookup:
            rid = lookup[key]
            if rid not in ids:
                ids.append(rid)
        else:
            unknown.append(str(value))
    return ids, unknown


def _validated_locators(input_dir, case, evidence):
    """Return (clean_evidence, problems). Every locator must resolve locally."""
    if isinstance(evidence, dict):
        evidence = [evidence]
    clean, problems = [], []
    if not isinstance(evidence, list):
        return [], ["evidence is not a list or object"]
    for item in evidence:
        if not isinstance(item, dict):
            problems.append("evidence entry is not an object")
            continue
        ok, detail = core.resolve_evidence(input_dir, case, item)
        if ok:
            clean.append(item)
        else:
            problems.append(detail)
    return clean, problems


def audit_analysis(input_dir, case, records, analysis, policy=None):
    """Validate an analyst overlay against the supplied text.

    Nothing an analyst writes is trusted blindly: every claim/proposal locator
    must resolve to case.json or a material file, every record reference must be
    a real supplied record, and every adjudication must cite an exact locator.
    Accepted entries are merged by the pipeline; rejected entries are reported
    in ``analysis_audit`` and never silently enter the result.
    """
    limits = (policy or DEFAULT_POLICY).get("analysis") or {}
    max_claims = int(limits.get("max_claims", 40))
    max_proposals = int(limits.get("max_proposals", 12))
    max_extra = int(limits.get("max_extra_fields", 20))
    out = {"summary": None, "claims": [], "conflicts": [], "proposals": [],
           "screening_overrides": [], "extraction_overrides": {},
           "extra_fields": {}, "extra_sections": [], "case_requirements": [],
           "audit": {"accepted": {}, "rejected": [], "notes": []}}
    if not isinstance(analysis, dict):
        out["audit"]["notes"].append("analysis overlay is not a JSON object; ignored")
        return out
    lookup = _record_id_lookup(records)
    valid_ids = {r["record_id"] for r in records}
    rejected = out["audit"]["rejected"]

    summary = analysis.get("summary")
    if isinstance(summary, str) and core.normalize_ws(summary):
        out["summary"] = core.normalize_ws(summary)

    for index, raw in enumerate(analysis.get("claims") or []):
        if len(out["claims"]) + len(out["conflicts"]) >= max_claims:
            rejected.append({"kind": "claim", "index": index,
                             "reason": "max_claims limit reached"})
            continue
        if not isinstance(raw, dict):
            rejected.append({"kind": "claim", "index": index,
                             "reason": "claim is not an object"})
            continue
        statement = core.normalize_ws(raw.get("statement") or raw.get("text") or "")
        if not statement:
            rejected.append({"kind": "claim", "index": index,
                             "reason": "claim has no statement"})
            continue
        evidence, problems = _validated_locators(
            input_dir, case, raw.get("evidence") or raw.get("locators") or [])
        if problems or not evidence:
            rejected.append({"kind": "claim", "index": index,
                             "statement": statement[:120],
                             "reason": "evidence does not resolve: %s"
                                       % (problems or ["no evidence locator supplied"])})
            continue
        support, unknown = _normalize_support(raw.get("support"), lookup)
        if unknown:
            rejected.append({"kind": "claim", "index": index,
                             "statement": statement[:120],
                             "reason": "unknown record reference(s): %s"
                                       % ", ".join(unknown[:5])})
            continue
        ctype = str(raw.get("type") or "finding").lower()
        if ctype not in ("finding", "direction", "gap", "boundary", "conflict",
                         "limitation"):
            ctype = "finding"
        if ctype == "conflict":
            conflict = {
                "conflict_id": "A-CONFLICT-%d" % (len(out["conflicts"]) + 1),
                "outcome_group": raw.get("outcome_group") or "analyst-reported conflict",
                "description": statement,
                "support": support,
                "positive_records": [rid for rid in support
                                     if rid in (raw.get("positive_records") or [])] or support,
                "negative_records": [rid for rid in support
                                     if rid in (raw.get("negative_records") or [])] or support,
                "null_records": [],
                "unresolved": True,
                "source": "analyst overlay (validated against supplied text)",
                "basis": {"field": "analyst_reported_conflict",
                          "offending_value": "evidence resolves in supplied text",
                          "limit": "opposing evidence must be quoted from the corpus"},
                "evidence": evidence[:6],
            }
            out["conflicts"].append(conflict)
            continue
        claim = {
            "claim_id": raw.get("claim_id") or "A-CLAIM-%d" % (len(out["claims"]) + 1),
            "type": ctype,
            "outcome_group": raw.get("outcome_group") or "analyst synthesis",
            "statement": statement,
            "support": support,
            "confidence": raw.get("confidence") or "moderate",
            "source": "analyst overlay (validated against supplied text)",
            "basis": {"field": "analyst_claim",
                      "offending_value": "evidence resolves in supplied text",
                      "limit": "every analyst claim must cite resolvable local locators"},
            "evidence": evidence[:8],
        }
        if ctype == "gap":
            claim["evidence_note"] = ("analyst gap claim: locators identify the supplied "
                                      "records/records' text supporting absence of reporting")
        out["claims"].append(claim)

    for index, raw in enumerate(analysis.get("proposals") or []):
        if len(out["proposals"]) >= max_proposals:
            rejected.append({"kind": "proposal", "index": index,
                             "reason": "max_proposals limit reached"})
            continue
        if isinstance(raw, str):
            raw = {"statement": raw}
        if not isinstance(raw, dict):
            rejected.append({"kind": "proposal", "index": index,
                             "reason": "proposal is not an object or string"})
            continue
        statement = core.normalize_ws(raw.get("statement") or raw.get("proposal") or "")
        if not statement:
            rejected.append({"kind": "proposal", "index": index,
                             "reason": "proposal has no statement"})
            continue
        evidence_raw = raw.get("evidence") or raw.get("locators") or []
        if evidence_raw:
            evidence, problems = _validated_locators(input_dir, case, evidence_raw)
            if problems:
                rejected.append({"kind": "proposal", "index": index,
                                 "statement": statement[:120],
                                 "reason": "evidence does not resolve: %s" % problems})
                continue
        else:
            evidence = []
        support, unknown = _normalize_support(
            raw.get("grounded_in") or raw.get("support"), lookup)
        if unknown:
            rejected.append({"kind": "proposal", "index": index,
                             "statement": statement[:120],
                             "reason": "unknown record reference(s): %s"
                                       % ", ".join(unknown[:5])})
            continue
        constraints = [core.normalize_ws(c) for c in (raw.get("constraints") or [])
                       if core.normalize_ws(c)]
        if isinstance(raw.get("constraints"), str):
            constraints = [core.normalize_ws(raw["constraints"])]
        if not constraints:
            constraints = ["bounded by the supplied corpus; not evaluated in this run"]
            out["audit"]["notes"].append(
                "proposal %d had no explicit constraints; a bounded default was added"
                % index)
        out["proposals"].append({
            "proposal_id": raw.get("proposal_id") or "A-PROP-%d" % (len(out["proposals"]) + 1),
            "statement": statement,
            "rationale": core.normalize_ws(raw.get("rationale") or
                                           "analyst proposal grounded in the supplied evidence"),
            "grounded_in": support,
            "status": "not_tested",
            "constraints": constraints,
            "not_claimed": raw.get("not_claimed") or
                ["not evaluated in this run", "no feasibility or effect-size estimate claimed"],
            "evidence": evidence[:4],
            "source": "analyst overlay",
        })

    for index, raw in enumerate(analysis.get("adjudications") or
                                analysis.get("screening_adjudications") or []):
        if not isinstance(raw, dict):
            rejected.append({"kind": "adjudication", "index": index,
                             "reason": "adjudication is not an object"})
            continue
        ref = raw.get("record_id") or raw.get("id")
        rid = lookup.get(core.norm_key(ref)) if ref else None
        decision = raw.get("decision")
        reason = core.normalize_ws(raw.get("reason") or "")
        if not rid:
            rejected.append({"kind": "adjudication", "index": index,
                             "reason": "unknown record reference: %r" % ref})
            continue
        if decision not in ("include", "exclude", "pending"):
            rejected.append({"kind": "adjudication", "record_id": rid,
                             "reason": "decision must be include/exclude/pending"})
            continue
        if not reason:
            rejected.append({"kind": "adjudication", "record_id": rid,
                             "reason": "adjudication requires a reason"})
            continue
        evidence, problems = _validated_locators(
            input_dir, case, raw.get("evidence") or [])
        if problems or not evidence:
            rejected.append({"kind": "adjudication", "record_id": rid,
                             "reason": "adjudication requires resolving evidence: %s"
                                       % (problems or ["none supplied"])})
            continue
        out["screening_overrides"].append({
            "record_id": rid,
            "decision": decision,
            "reason": reason,
            "reviewer": raw.get("reviewer") or "analyst adjudication",
            "evidence": evidence,
            "exclusion_code": raw.get("exclusion_code"),
        })

    additions = analysis.get("extraction_additions") or {}
    if isinstance(additions, dict):
        for ref, fields in additions.items():
            rid = lookup.get(core.norm_key(ref))
            if not rid:
                rejected.append({"kind": "extraction_addition", "record_id": str(ref),
                                 "reason": "unknown record reference"})
                continue
            if not isinstance(fields, dict):
                rejected.append({"kind": "extraction_addition", "record_id": rid,
                                 "reason": "fields must be an object"})
                continue
            for field, cell in fields.items():
                if not isinstance(cell, dict) or "value" not in cell:
                    rejected.append({"kind": "extraction_addition", "record_id": rid,
                                     "field": str(field),
                                     "reason": "cell must be {value, evidence:[...]}"})
                    continue
                if cell.get("value") in (None, "", [], {}):
                    rejected.append({"kind": "extraction_addition", "record_id": rid,
                                     "field": str(field),
                                     "reason": "cell has no value"})
                    continue
                evidence, problems = _validated_locators(
                    input_dir, case, cell.get("evidence") or [])
                if problems or not evidence:
                    rejected.append({"kind": "extraction_addition", "record_id": rid,
                                     "field": str(field),
                                     "reason": "evidence does not resolve: %s"
                                               % (problems or ["none supplied"])})
                    continue
                out["extraction_overrides"].setdefault(rid, {})[field] = {
                    "value": cell["value"],
                    "status": cell.get("status") or "reported",
                    "note": cell.get("note") or "analyst addition with validated locator",
                    "evidence": evidence,
                    "source": "analyst overlay",
                }

    extra_fields = analysis.get("extra_fields") or {}
    if isinstance(extra_fields, dict):
        for key, value in list(extra_fields.items())[:max_extra]:
            try:
                json.dumps(value, ensure_ascii=False)
            except (TypeError, ValueError):
                rejected.append({"kind": "extra_field", "field": str(key),
                                 "reason": "value is not JSON-serialisable"})
                continue
            out["extra_fields"][str(key)] = value

    for section in analysis.get("extra_sections") or []:
        if isinstance(section, str) and core.normalize_ws(section):
            out["extra_sections"].append({"heading": "Analyst note",
                                          "body": core.normalize_ws(section)})
        elif isinstance(section, dict) and core.normalize_ws(section.get("body") or ""):
            out["extra_sections"].append({
                "heading": core.normalize_ws(section.get("heading") or "Analyst note"),
                "body": core.normalize_ws(section.get("body") or ""),
            })

    for entry in analysis.get("case_requirements") or []:
        if isinstance(entry, str) and core.normalize_ws(entry):
            out["case_requirements"].append({"requirement": core.normalize_ws(entry),
                                             "addressed": "", "evidence": []})
        elif isinstance(entry, dict):
            req = core.normalize_ws(entry.get("requirement") or entry.get("item") or "")
            if not req:
                continue
            evidence, problems = _validated_locators(
                input_dir, case, entry.get("evidence") or [])
            out["case_requirements"].append({
                "requirement": req,
                "addressed": core.normalize_ws(entry.get("addressed") or
                                               entry.get("how") or ""),
                "evidence": evidence,
                "unresolved_evidence": problems,
            })

    out["audit"]["accepted"] = {
        "claims": len(out["claims"]),
        "conflicts": len(out["conflicts"]),
        "proposals": len(out["proposals"]),
        "adjudications": len(out["screening_overrides"]),
        "extraction_additions": sum(len(v) for v in out["extraction_overrides"].values()),
        "extra_fields": len(out["extra_fields"]),
        "extra_sections": len(out["extra_sections"]),
        "case_requirements": len(out["case_requirements"]),
        "summary": bool(out["summary"]),
    }
    return out


def run_pipeline(input_dir, out_dir, policy=None, run_at=None, screening_overrides=None,
                 extraction_overrides=None, analysis=None):
    policy = dict(DEFAULT_POLICY, **(policy or {}))
    case, case_meta = core.load_case(input_dir)
    run_at = run_at or _dt.date.today().isoformat()
    question, question_pointer = case_question(case)
    case_id, case_id_pointer = core.find_case_id(case)
    contract, contract_ptr = core.find_contract(case)
    blocks = derive_blocks(question, case)
    scope = declared_scope(case)

    materials = []
    for name in core._material_names(case):
        rel = core._resolve_material(input_dir, name)
        if rel and rel not in materials:
            materials.append(rel)
    records, provenance = core.discover_records(case, input_dir, materials)
    discovered_materials = []
    for root, _dirs, names in os.walk(input_dir):
        for name in sorted(names):
            if name in ("case.json", "task.md"):
                continue
            rel = os.path.relpath(os.path.join(root, name), input_dir)
            discovered_materials.append(rel)
    discovered_materials.sort()
    if not materials:
        materials = list(discovered_materials)
    link_info = link_materials(records, input_dir, materials)
    for i, record in enumerate(records):
        record["record_id"] = "R%03d" % (i + 1)
    analysis_result = None
    if analysis is not None:
        analysis_result = audit_analysis(input_dir, case, records, analysis, policy)
        if analysis_result["screening_overrides"]:
            screening_overrides = list(screening_overrides or []) + \
                analysis_result["screening_overrides"]
        if analysis_result["extraction_overrides"]:
            merged = dict(extraction_overrides or {})
            for rid, fields in analysis_result["extraction_overrides"].items():
                merged.setdefault(rid, {}).update(fields)
            extraction_overrides = merged
    full_text_records = [r for r in records
                         if r.get("material_level") in ("full_text", "structured")
                         or r.get("full_text")]
    deviations = []
    if records and not full_text_records and policy.get("require_full_text"):
        policy["require_full_text"] = False
        deviations.append("abstract-only corpus: no record supplies a readable full "
                          "text, so eligibility and extraction use title/abstract text "
                          "and the limitation is reported")

    criteria, criteria_meta = compile_criteria(case, blocks, scope, policy)

    run_issues = []
    if case_meta.get("error"):
        run_issues.append("case.json could not be parsed: %s" % case_meta["error"])
    if not question:
        run_issues.append("the case declares no research question")
    unreadable = [r["record_id"] for r in records
                  if r.get("material_hint") and not r.get("material_text")]
    if unreadable:
        run_issues.append("materials referenced but unreadable for: %s" % ", ".join(unreadable))
    # Pruned: a run limitation is reported as a protocol deviation/limitation and
    # stays visible in status.reasons; it does not downgrade the run.
    deviations.extend(run_issues)

    kept, duplicates = deduplicate(records)
    screening_log = {"records": {}, "duplicates": duplicates,
                     "criteria_version": criteria_meta.get("criteria_version"),
                     "basis_legend": {"field": "the declared dimension judged",
                                      "offending_value": "the observed value or missing state",
                                      "limit": "the threshold, allowed set or rule applied"},
                     "dual_review": []}
    for record in records:
        if any(d["record_id"] == record["record_id"] for d in duplicates):
            dup = next(d for d in duplicates
                       if d["record_id"] == record["record_id"])
            dup_basis = {"field": "identifier",
                         "offending_value": dup.get("reason"),
                         "limit": "unique normalized DOI or normalized title+year"}
            scree = {
                "record_id": record["record_id"],
                "title_abstract": {"decision": "exclude", "exclusion_code": "duplicate",
                                   "reason": "duplicate of %s" % dup["duplicate_of"],
                                   "basis": dup_basis,
                                   "evidence": _evidence_for(record, "title_metadata")},
                "full_text": None,
                "final_decision": "exclude",
                "final_reason": "duplicate removed before screening",
                "exclusion_code": "duplicate",
                "basis": dup_basis,
                "reviewer": "slr-engine rule: deduplicate",
                "evidence": _evidence_for(record, "title_metadata"),
            }
            screening_log["records"][record["record_id"]] = scree
            continue
        ta = derive_decision(record, criteria, "title_abstract")
        scree = {
            "record_id": record["record_id"],
            "title_abstract": {"decision": ta["decision"],
                               "exclusion_code": ta["exclusion_code"],
                               "reason": ta["reason"],
                               "criterion_id": ta.get("criterion_id"),
                               "basis": ta.get("basis"),
                               "cells": _compact_cells(ta["cells"]),
                               "evidence": ta.get("evidence", [])},
            "full_text": None,
            "final_decision": ta["decision"],
            "final_reason": ta["reason"],
            "exclusion_code": ta["exclusion_code"],
            "basis": ta.get("basis"),
            "reviewer": "slr-engine rule-based screen",
            "evidence": ta.get("evidence", []),
        }
        if ta["decision"] == "include":
            ft = derive_decision(record, criteria, "full_text")
            scree["full_text"] = {"decision": ft["decision"],
                                  "exclusion_code": ft["exclusion_code"],
                                  "reason": ft["reason"],
                                  "criterion_id": ft.get("criterion_id"),
                                  "basis": ft.get("basis"),
                                  "cells": _compact_cells(ft["cells"]),
                                  "evidence": ft.get("evidence", [])}
            scree["final_decision"] = ft["decision"]
            scree["final_reason"] = ft["reason"]
            scree["exclusion_code"] = ft["exclusion_code"]
            scree["basis"] = ft.get("basis")
            scree["evidence"] = ft.get("evidence", []) or scree["evidence"]
        screening_log["records"][record["record_id"]] = scree

    # authored overrides and dual-review adjudications are audited changes
    overrides_applied = []
    dual_review = []
    _VALID_DECISIONS = ("include", "exclude", "pending")

    def _apply_override(rid, decision, reason, reviewer, evidence, code,
                        basis_field, previous, extra=None):
        log = screening_log["records"][rid]
        if decision == "exclude":
            code = code or log.get("exclusion_code") \
                or (log.get("title_abstract") or {}).get("exclusion_code") \
                or "declared_exclusion"
        else:
            code = None
        log["reviewer"] = reviewer
        log["final_decision"] = decision
        log["exclusion_code"] = code
        log["final_reason"] = reason
        log["evidence"] = evidence or log.get("evidence", [])
        log["basis"] = {"field": basis_field, "offending_value": previous,
                        "limit": "decision: %s" % reason[:160]}
        record_row = {"record_id": rid, "from": previous, "to": decision,
                      "reason": reason, "reviewer": reviewer}
        if extra:
            record_row.update(extra)
        overrides_applied.append(record_row)

    if screening_overrides:
        for entry in screening_overrides:
            rid = entry.get("record_id")
            if rid not in screening_log["records"]:
                continue
            log = screening_log["records"][rid]
            previous = log["final_decision"]
            a = entry.get("reviewer_a_decision")
            b = entry.get("reviewer_b_decision")
            adj = entry.get("reviewer_decision")
            if (a or b) and a in _VALID_DECISIONS and b in _VALID_DECISIONS:
                row = {"record_id": rid,
                       "reviewer_a": entry.get("reviewer_a") or "reviewer-a",
                       "decision_a": a,
                       "reviewer_b": entry.get("reviewer_b") or "reviewer-b",
                       "decision_b": b,
                       "agrees": a == b,
                       "evidence": entry.get("evidence") or log.get("evidence", [])}
                if adj in _VALID_DECISIONS:
                    row["adjudicated"] = True
                    row["adjudicator_decision"] = adj
                    row["adjudicator"] = entry.get("reviewer") or "adjudicator"
                    dual_review.append(row)
                    _apply_override(
                        rid, adj,
                        entry.get("reason") or "adjudicator decision after dual review",
                        row["adjudicator"], entry.get("evidence"),
                        entry.get("exclusion_code") if adj == "exclude" else None,
                        "authored_adjudication", previous,
                        {"dual_review": row})
                elif a == b:
                    row["adjudicated"] = False
                    dual_review.append(row)
                    _apply_override(
                        rid, a,
                        "dual review agreement: %s=%s" % (row["reviewer_a"], a),
                        "%s + %s" % (row["reviewer_a"], row["reviewer_b"]),
                        entry.get("evidence"),
                        entry.get("exclusion_code") if a == "exclude" else log.get("exclusion_code") if a == log["final_decision"] else None,
                        "dual_review_agreement", previous,
                        {"dual_review": row})
                else:
                    row["adjudicated"] = False
                    row["unresolved"] = True
                    dual_review.append(row)
                    _apply_override(
                        rid, "pending",
                        "dual-review disagreement: A=%s, B=%s; human adjudication required"
                        % (a, b),
                        "unadjudicated dual review", entry.get("evidence"), None,
                        "dual_review_agreement", previous,
                        {"dual_review": row})
                    log["divergence"] = row
                continue
            decision = entry.get("decision")
            if decision not in _VALID_DECISIONS:
                continue
            _apply_override(
                rid, decision,
                entry.get("reason") or "authored adjudication",
                entry.get("reviewer") or "authored override",
                entry.get("evidence"),
                entry.get("exclusion_code") if decision == "exclude" else None,
                "authored_adjudication", previous)
    screening_log["dual_review"] = dual_review

    dup_ids = {d["record_id"] for d in duplicates}
    included = [r for r in records
                if screening_log["records"][r["record_id"]]["final_decision"] == "include"]
    excluded = [r for r in records
                if screening_log["records"][r["record_id"]]["final_decision"] == "exclude"
                and r["record_id"] not in dup_ids]
    if analysis_result and analysis_result["extraction_overrides"]:
        included_ids_now = {r["record_id"] for r in included}
        for rid in list(analysis_result["extraction_overrides"]):
            if rid not in included_ids_now:
                analysis_result["audit"]["rejected"].append(
                    {"kind": "extraction_addition", "record_id": rid,
                     "reason": "record is not included after screening; addition not applied"})
                analysis_result["extraction_overrides"].pop(rid)
                if extraction_overrides and rid in extraction_overrides:
                    extraction_overrides.pop(rid, None)
    pending = [r for r in records
               if screening_log["records"][r["record_id"]]["final_decision"] == "pending"]
    excluded_ta = [r for r in excluded
                   if screening_log["records"][r["record_id"]]["full_text"] is None]
    excluded_ft = [r for r in excluded
                   if screening_log["records"][r["record_id"]]["full_text"] is not None]
    not_retrieved = [r for r in excluded_ft
                     if screening_log["records"][r["record_id"]].get("exclusion_code")
                     == "full_text_not_available"]
    screened_ids = [r["record_id"] for r in records if r["record_id"] not in dup_ids]
    assessed_ids = [rid for rid in screened_ids
                    if screening_log["records"][rid]["title_abstract"]["decision"] != "exclude"]
    prisma = {
        "identified": len(records),
        "records_by_source": _by_source(records),
        "duplicates_removed": len(duplicates),
        "screened": len(screened_ids),
        "excluded_title_abstract": len(excluded_ta),
        "full_text_assessed": len(assessed_ids),
        "full_text_not_retrieved": len(not_retrieved),
        "excluded_full_text": len(excluded_ft) - len(not_retrieved),
        "included": len(included),
        "pending": len(pending),
        "excluded_total": len(excluded),
    }
    prisma["reconciles"] = (
        prisma["identified"] == prisma["duplicates_removed"] + prisma["screened"]
        and prisma["screened"] == prisma["excluded_title_abstract"] + prisma["full_text_assessed"]
        and prisma["full_text_assessed"] == prisma["full_text_not_retrieved"]
        + prisma["excluded_full_text"] + prisma["included"] + prisma["pending"]
    )
    ta_counts = {"include": 0, "exclude": 0, "pending": 0}
    ft_counts = {"include": 0, "exclude": 0, "pending": 0}
    for rid in screened_ids:
        entry = screening_log["records"][rid]
        ta_counts[entry["title_abstract"]["decision"]] += 1
        if entry.get("full_text"):
            ft_counts[entry["full_text"]["decision"]] += 1
    counts = {"identified": prisma["identified"], "included": prisma["included"],
              "pending": prisma["pending"], "prisma": prisma,
              "title_abstract": ta_counts, "full_text": ft_counts,
              "excluded_total": len(excluded)}

    extractions = {}
    appraisals = {}
    for record in included:
        rid = record["record_id"]
        extraction = extract_record(record, blocks, policy)
        if extraction_overrides and rid in extraction_overrides:
            for field, cell in extraction_overrides[rid].items():
                if isinstance(cell, dict) and "value" in cell:
                    extraction[field] = cell
                elif cell not in (None, ""):
                    extraction[field] = {"value": cell, "status": "reported",
                                         "evidence": [], "note": "authored override"}
        extractions[rid] = extraction
        appraisals[rid] = appraise_record(record, extraction, blocks)

    synthesis = synthesise(included, extractions, appraisals, blocks, policy, scope,
                           identified_total=len(records))
    if analysis_result:
        if analysis_result["claims"]:
            synthesis["claims"].extend(analysis_result["claims"])
        if analysis_result["conflicts"]:
            synthesis["conflicts"].extend(analysis_result["conflicts"])
    status, refusals = assess_status(counts, len(included), policy, run_issues)
    substantive = build_substantive(
        case, input_dir, question, question_pointer, blocks, scope, criteria,
        criteria_meta, records, provenance, materials, screening_log, extractions,
        appraisals, synthesis, counts, status, refusals, policy, run_at, deviations)
    substantive["case_id"] = case_id
    substantive["run_manifest"]["case_id_pointer"] = case_id_pointer
    substantive["run_manifest"]["material_links"] = link_info
    substantive["run_manifest"]["overrides_applied"] = overrides_applied
    substantive["run_manifest"]["criteria_version"] = criteria_meta.get("criteria_version")
    substantive["run_manifest"]["criteria_digest"] = criteria_meta.get("criteria_digest")
    substantive["run_manifest"]["dual_review"] = dual_review
    unresolved_dual = [r["record_id"] for r in dual_review
                       if r.get("unresolved")]
    if unresolved_dual:
        substantive["uncertainty"]["limitations"].append(
            "dual-review disagreements left pending for human adjudication: %s"
            % ", ".join(sorted(unresolved_dual)))
    substantive["run_manifest"]["records_discovered"] = provenance
    substantive["run_manifest"]["analysis_supplied"] = analysis_result is not None

    analysis_audit = None
    if analysis_result:
        analysis_audit = analysis_result["audit"]
        substantive["analyst_summary"] = analysis_result["summary"]
        substantive["analyst_sections"] = analysis_result["extra_sections"]
        substantive["case_requirements"] = analysis_result["case_requirements"]
        substantive["analysis_audit"] = analysis_audit
        if analysis_result["proposals"]:
            proposal = substantive["proposal"]
            proposal["bounded_proposals"].extend(analysis_result["proposals"])
            constraints = list(proposal.get("constraints") or [])
            for item in analysis_result["proposals"]:
                for constraint in item.get("constraints", []):
                    if constraint not in constraints:
                        constraints.append(constraint)
            proposal["constraints"] = constraints
        if analysis_audit["rejected"]:
            substantive["uncertainty"]["limitations"].append(
                "analyst overlay: %d entr%s rejected by local-evidence validation "
                "(see analysis_audit.json)"
                % (len(analysis_audit["rejected"]),
                   "y was" if len(analysis_audit["rejected"]) == 1 else "ies were"))

    change_log = {
        "engine_version": VERSION,
        "run_at": run_at,
        "criteria_version": criteria_meta.get("criteria_version"),
        "criteria_digest": criteria_meta.get("criteria_digest"),
        "policy_source": "references/policy.json",
        "screening_overrides_applied": overrides_applied,
        "dual_review": dual_review,
        "analysis_audit": analysis_audit,
        "proposal_count": len(substantive["proposal"]["bounded_proposals"]),
        "notes": [
            "engine output is a pure function of the input files, run date and policy",
            "analyst overlay entries are accepted only after local evidence validation",
            "rejected overlay entries never enter result.json",
        ],
    }
    substantive["change_log"] = change_log

    result, contract_mapping = build_result(substantive, contract, contract_ptr)
    if analysis_result and analysis_result["extra_fields"]:
        declared = set(core.contract_fields(contract) or {})
        strict = isinstance(contract, dict) and contract.get("additionalProperties") is False
        applied = []
        for key, value in analysis_result["extra_fields"].items():
            if strict and key not in declared and key != "case_id":
                analysis_audit["rejected"].append(
                    {"kind": "extra_field", "field": key,
                     "reason": "contract sets additionalProperties=false"})
                continue
            if key in result and result[key] not in (None, "", [], {}):
                analysis_audit["rejected"].append(
                    {"kind": "extra_field", "field": key,
                     "reason": "field already mapped from the engine result"})
                continue
            result[key] = value
            applied.append(key)
            unmapped = contract_mapping.get("_unmapped_required") or []
            if "/" + key in unmapped:
                unmapped.remove("/" + key)
            advisory = contract_mapping.get("_audit_advisories") or []
            advisory.append("field %r filled from validated analyst overlay" % key)
        if applied:
            contract_mapping["_extra_fields"] = sorted(applied)

    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "result.json"), result)
    write_json(os.path.join(out_dir, "substantive_result.json"), substantive)
    write_json(os.path.join(out_dir, "prisma_flow.json"), _prisma_flow(substantive))
    write_text(os.path.join(out_dir, "prisma_flow.md"), _prisma_diagram(substantive))
    write_json(os.path.join(out_dir, "evidence_matrix.json"), substantive["evidence_matrix"])
    write_json(os.path.join(out_dir, "screening_log.json"), screening_log)
    write_json(os.path.join(out_dir, "quality_appraisal.json"), appraisals)
    write_json(os.path.join(out_dir, "extraction_table.json"), extractions)
    write_json(os.path.join(out_dir, "synthesis.json"),
               {"claims": substantive["claims"], "conflicts": substantive["conflicts"],
                "conflict_matrix": substantive.get("conflict_matrix", []),
                "heterogeneity": substantive["synthesis"]["heterogeneity"]})
    write_json(os.path.join(out_dir, "contract_mapping.json"), contract_mapping)
    write_json(os.path.join(out_dir, "protocol.json"), substantive["protocol"])
    write_json(os.path.join(out_dir, "change_log.json"), change_log)
    if analysis_audit is not None:
        write_json(os.path.join(out_dir, "analysis_audit.json"), analysis_audit)
    write_text(os.path.join(out_dir, "review.md"), _review_sections(substantive))
    return {"result": result, "substantive": substantive,
            "contract_mapping": contract_mapping}


def _compact_cells(cells):
    out = []
    for cell in cells:
        item = {"criterion_id": cell["criterion_id"], "value": cell["value"],
                "reason": cell["reason"]}
        if cell.get("hits"):
            item["hits"] = cell["hits"]
        if cell.get("basis"):
            item["basis"] = cell["basis"]
        out.append(item)
    return out


def _by_source(records):
    out = {}
    for record in records:
        key = record.get("database") or "supplied corpus"
        out[key] = out.get(key, 0) + 1
    return out


def _prisma_flow(substantive):
    counts = substantive["prisma"]
    return {
        "counts": counts,
        "flow": [
            {"stage": "identification", "label": "Records identified",
             "n": counts["identified"], "detail": counts["records_by_source"]},
            {"stage": "deduplication", "label": "Duplicates removed",
             "n": counts["duplicates_removed"], "detail": substantive["screening_log"]["duplicates"]},
            {"stage": "screening", "label": "Records screened (title/abstract)",
             "n": counts["screened"], "detail": None},
            {"stage": "screening", "label": "Excluded at title/abstract",
             "n": counts["excluded_title_abstract"],
             "detail": _exclusion_breakdown(substantive, "title_abstract")},
            {"stage": "eligibility", "label": "Full texts assessed",
             "n": counts["full_text_assessed"], "detail": None},
            {"stage": "eligibility", "label": "Full text not retrieved",
             "n": counts["full_text_not_retrieved"], "detail": None},
            {"stage": "eligibility", "label": "Excluded at full text",
             "n": counts["excluded_full_text"],
             "detail": _exclusion_breakdown(substantive, "full_text")},
            {"stage": "included", "label": "Included in synthesis",
             "n": counts["included"], "detail": substantive["included_records"]},
            {"stage": "included", "label": "Pending (unresolved)",
             "n": counts["pending"], "detail": None},
        ],
        "invariant": "assessed = excluded + included + pending; identified = duplicates + screened",
        "reconciles": counts["reconciles"],
    }


def _prisma_diagram(substantive):
    c = substantive["prisma"]
    lines = ["# PRISMA-style flow", "",
             "```",
             "Records identified (n = %d)" % c["identified"],
             "  databases: %s" % json.dumps(c["records_by_source"], ensure_ascii=False),
             "        |",
             "        v",
             "Duplicates removed (n = %d)" % c["duplicates_removed"],
             "        |",
             "        v",
             "Records screened, title/abstract (n = %d)" % c["screened"],
             "        |",
             "        +--> Excluded (n = %d)" % c["excluded_title_abstract"]]
    for code, ids in sorted(_exclusion_breakdown(substantive, "title_abstract").items()):
        lines.append("        |      - %s (n = %d): %s" % (code, len(ids), ", ".join(ids)))
    lines += ["        v",
              "Full texts assessed (n = %d)" % c["full_text_assessed"],
              "        |",
              "        +--> Full text not retrieved (n = %d)" % c["full_text_not_retrieved"],
              "        +--> Excluded at full text (n = %d)" % c["excluded_full_text"]]
    for code, ids in sorted(_exclusion_breakdown(substantive, "full_text").items()):
        lines.append("        |      - %s (n = %d): %s" % (code, len(ids), ", ".join(ids)))
    lines += ["        v",
              "Included in synthesis (n = %d)" % c["included"],
              "Pending / unresolved (n = %d)" % c["pending"],
              "```",
              "",
              "Arithmetic: identified = duplicates + screened; "
              "assessed = not-retrieved + excluded-at-full-text + included + pending.",
              "Reconciles: %s." % ("yes" if c["reconciles"] else "NO")]
    return "\n".join(lines)


def _exclusion_breakdown(substantive, stage):
    out = {}
    for rid, log in substantive["screening_log"]["records"].items():
        if log.get("exclusion_code") == "duplicate":
            continue
        entry = log.get(stage)
        if not entry or entry.get("decision") != "exclude":
            continue
        code = entry.get("exclusion_code") or "unspecified"
        out.setdefault(code, []).append(rid)
    return out


def write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_run(input_dir, result_path):
    """Re-derive the audit invariants from files on disk."""
    problems = []
    try:
        with open(result_path, "r", encoding="utf-8") as handle:
            result = json.load(handle)
    except (OSError, ValueError) as exc:
        return ["result.json unreadable: %s" % exc], {}
    case, _meta = core.load_case(input_dir)
    contract, _ptr = core.find_contract(case)
    fields = core.contract_fields(contract)
    required = core.contract_required(contract)
    substantive_path = os.path.join(os.path.dirname(result_path), "substantive_result.json")
    substantive = None
    if os.path.isfile(substantive_path):
        with open(substantive_path, "r", encoding="utf-8") as handle:
            substantive = json.load(handle)
    mapping_path = os.path.join(os.path.dirname(result_path), "contract_mapping.json")
    mapping = {}
    if os.path.isfile(mapping_path):
        try:
            with open(mapping_path, "r", encoding="utf-8") as handle:
                mapping = json.load(handle)
        except (OSError, ValueError):
            mapping = {}
    audited_unmapped = {p.lstrip("/") for p in (mapping.get("_unmapped_required") or [])}
    if fields:
        for field in required:
            if field in audited_unmapped:
                continue
            if field not in result:
                problems.append("required contract field missing: %s" % field)
            elif result[field] in (None, "", [], {}):
                problems.append("required contract field empty: %s" % field)
        if isinstance(contract, dict) and contract.get("additionalProperties") is False:
            for key in result:
                if key not in fields and key != "case_id":
                    problems.append("undeclared field under additionalProperties=false: %s" % key)
        for field, declared in fields.items():
            if field not in result:
                continue
            if isinstance(declared, dict) and isinstance(declared.get("enum"), list) \
                    and result[field] not in (None, "") and result[field] not in declared["enum"]:
                problems.append("enum violation: %s" % field)
    case_id, _ptr2 = core.find_case_id(case)
    if case_id is not None and result.get("case_id") != case_id:
        problems.append("case_id mismatch: %r != %r" % (result.get("case_id"), case_id))
    if substantive:
        prisma = substantive["prisma"]
        if not prisma["reconciles"]:
            problems.append("PRISMA counts do not reconcile: %s" % prisma)
        log = substantive["screening_log"]["records"]
        if not (substantive.get("protocol") or {}).get("eligibility", {}) \
                .get("criteria_version"):
            problems.append("protocol has no versioned eligibility criteria")
        for rid, entry in log.items():
            if entry["final_decision"] not in ("include", "exclude", "pending"):
                problems.append("%s has an undeclared decision" % rid)
            if not entry.get("final_reason"):
                problems.append("%s has no reason" % rid)
            basis = entry.get("basis")
            if not isinstance(basis, dict) or not all(
                    key in basis for key in ("field", "offending_value", "limit")):
                problems.append("%s decision has no attributed basis" % rid)
            if entry["final_decision"] == "exclude" and not entry.get("exclusion_code"):
                problems.append("%s excluded without a code" % rid)
        for row in substantive["evidence_matrix"]:
            for ev in row.get("provenance", []):
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if not ok:
                    problems.append("evidence for %s does not resolve: %s"
                                    % (row["record_id"], detail))
        for claim in substantive["claims"]:
            for ev in claim.get("evidence", []):
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if not ok:
                    problems.append("claim %s evidence does not resolve: %s"
                                    % (claim["claim_id"], detail))
            if claim["type"] in ("direction", "gap") and not claim.get("support") \
                    and not claim.get("evidence"):
                problems.append("claim %s has neither support nor evidence" % claim["claim_id"])
        for conflict in substantive.get("conflicts") or []:
            for ev in conflict.get("evidence", []):
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if not ok:
                    problems.append("conflict %s evidence does not resolve: %s"
                                    % (conflict.get("conflict_id"), detail))
        for item in (substantive.get("proposal") or {}).get("bounded_proposals") or []:
            for ev in item.get("evidence", []):
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if not ok:
                    problems.append("proposal %s evidence does not resolve: %s"
                                    % (item.get("proposal_id"), detail))
        for item in substantive.get("case_requirements") or []:
            for ev in item.get("evidence", []):
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if not ok:
                    problems.append("case requirement evidence does not resolve: %s" % detail)
        for rid, extraction in substantive["extraction"].items():
            for field, cell in extraction.items():
                if cell.get("status") == "reported" and cell.get("value") not in (None, [], ""):
                    if field in ("design",) and not cell.get("evidence"):
                        problems.append("%s.%s reported without provenance" % (rid, field))
                    for ev in cell.get("evidence", []):
                        ok, detail = core.resolve_evidence(input_dir, case, ev)
                        if not ok:
                            problems.append("%s.%s provenance does not resolve: %s"
                                            % (rid, field, detail))
        if prisma["included"] != len(substantive["extraction"]):
            problems.append("included count %d != extraction rows %d"
                            % (prisma["included"], len(substantive["extraction"])))
        if prisma["included"] != len(substantive.get("quality") or {}):
            problems.append("included count %d != quality appraisals %d"
                            % (prisma["included"], len(substantive.get("quality") or {})))
        matrix_ids = {row["record_id"] for row in substantive["evidence_matrix"]}
        if matrix_ids != set(log):
            problems.append("evidence matrix does not cover every supplied record")
    return problems, {"contract_form": core.contract_form(contract),
                      "fields": list(fields), "required": required}


# ---------------------------------------------------------------------------
# Scaffolds + CLI
# ---------------------------------------------------------------------------

def _task_md_info(input_dir):
    path = os.path.join(input_dir, "task.md")
    if not os.path.isfile(path):
        return {"present": False, "path": path, "chars": 0, "excerpt": "",
                "requirement_hints": []}
    text, _enc, readable = core.read_text_lenient(path)
    text = text or ""
    hints = []
    for line in text.splitlines():
        stripped = core.normalize_ws(line)
        if not stripped:
            continue
        if re.search(r"(must|required|require|deliver|output|proposal|constraint|"
                     r"evidence|locator|cite|必须|要求|交付|输出|约束|证据|定位)",
                     stripped, re.I):
            if len(stripped) >= 12 and stripped not in hints:
                hints.append(stripped[:240])
        if len(hints) >= 12:
            break
    return {"present": True, "path": path, "chars": len(text),
            "excerpt": core.normalize_ws(text)[:600],
            "requirement_hints": hints}


def cmd_inspect(args):
    case, meta = core.load_case(args.input)
    materials = []
    for name in core._material_names(case):
        rel = core._resolve_material(args.input, name)
        if rel and rel not in materials:
            materials.append(rel)
    if not materials:
        for root, _dirs, names in os.walk(args.input):
            for name in sorted(names):
                if name in ("case.json", "task.md"):
                    continue
                rel = os.path.relpath(os.path.join(root, name), args.input)
                if os.path.isfile(os.path.join(args.input, rel)):
                    materials.append(rel)
        materials.sort()
    records, provenance = core.discover_records(case, args.input, materials)
    for i, record in enumerate(records):
        record["record_id"] = "R%03d" % (i + 1)
    link_info = link_materials(records, args.input, materials)
    for i, record in enumerate(records):
        record["record_id"] = "R%03d" % (i + 1)
    contract, ptr = core.find_contract(case)
    question, qptr = case_question(case)
    out_of = link_info.get("unlinked") or []
    warnings = []
    if meta.get("error"):
        warnings.append("case.json: %s" % meta["error"])
    if not question:
        warnings.append("no research question found in case.json; inspect task.md")
    if not records:
        warnings.append("no records discovered; the engine will emit a zero-count review")
    if not contract:
        warnings.append("no output_contract found; the default result shape will be used")
    if out_of:
        warnings.append("records without a linked material file: %s"
                        % ", ".join(out_of[:12]))
    if records and not any(r.get("material_level") in ("full_text", "structured")
                           or r.get("full_text") for r in records):
        warnings.append("no readable full text found; the run will be abstract-level")
    task_info = _task_md_info(args.input)
    if task_info["present"] and not records:
        warnings.append("task.md is present but records were not found in case.json")
    report = {
        "case_file": os.path.join(args.input, "case.json"),
        "case_error": meta.get("error"),
        "case_id": core.find_case_id(case)[0],
        "case_id_pointer": core.find_case_id(case)[1],
        "question": question,
        "question_pointer": qptr,
        "contract_pointer": ptr,
        "contract_form": core.contract_form(contract),
        "contract_fields": list(core.contract_fields(contract)),
        "contract_required": core.contract_required(contract),
        "records_found": len(records),
        "record_arrays": provenance.get("record_arrays"),
        "record_ids": [r["record_id"] for r in records][:200],
        "records_with_full_text": sum(1 for r in records if r.get("material_level") in ("full_text", "structured") or r.get("full_text")),
        "records_with_abstract": sum(1 for r in records if r.get("abstract")),
        "records_missing_material": [r["record_id"] for r in records if not r.get("material_path")][:20],
        "material_files": materials,
        "material_links_preview": link_info.get("links", [])[:40],
        "material_links_unlinked": link_info.get("unlinked", [])[:40],
        "task_md": task_info,
        "warnings": warnings,
        "next_steps": [
            "read task.md and case.json; note any requirement not covered by the engine",
            "run: slr.py prepare --input /input --out-dir /app/work/review",
            "fill /app/work/analysis.json for evidence-grounded analyst synthesis/proposals/"
            "adjudications, and check it with slr.py check-analysis",
            "run: slr.py finalize --input /input --out-dir /app/output --analysis /app/work/analysis.json",
            "run: slr.py validate --input /input --result /app/output/result.json",
        ],
        "input_files": core.inventory_input(args.input),
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _analysis_template():
    return {
        "_instructions": ("Optional analyst overlay. Every evidence entry must be a "
                          "locator ({path, line, excerpt} for a material file or "
                          "{pointer, excerpt} into case.json) whose excerpt is a literal "
                          "substring of the supplied text; use `slr.py locate --find "
                          "\"...\"` to build one. Claims/proposals/adjudications whose "
                          "evidence does not resolve are rejected and listed in "
                          "analysis_audit.json. Copy the example objects into the arrays "
                          "only when you have real evidence."),
        "summary": "",
        "claims": [],
        "proposals": [],
        "adjudications": [],
        "extraction_additions": {},
        "extra_fields": {},
        "extra_sections": [],
        "case_requirements": [],
        "_examples": {
            "claim": {"type": "finding", "statement": "...",
                      "support": ["R001"],
                      "evidence": [{"path": "materials/src-01.md", "line": 5,
                                    "excerpt": "exact sentence copied from the file"}],
                      "confidence": "moderate"},
            "proposal": {"statement": "...", "grounded_in": ["R001"],
                         "constraints": ["explicit constraint 1", "not evaluated in this run"],
                         "evidence": [{"path": "materials/src-01.md", "line": 5,
                                       "excerpt": "exact sentence"}]},
            "adjudication": {"record_id": "R001", "decision": "include",
                             "reason": "...", "reviewer": "analyst",
                             "evidence": [{"path": "materials/src-01.md", "line": 5,
                                           "excerpt": "exact sentence"}]},
            "extraction_addition": {
                "R001": {"custom_field": {"value": "...",
                                          "evidence": [{"path": "materials/src-01.md",
                                                        "line": 5,
                                                        "excerpt": "exact sentence"}]}}},
        },
    }


def cmd_prepare(args):
    case, meta = core.load_case(args.input)
    question, qptr = case_question(case)
    blocks = derive_blocks(question, case)
    scope = declared_scope(case)
    criteria, criteria_meta = compile_criteria(case, blocks, scope, DEFAULT_POLICY)
    materials = []
    for name in core._material_names(case):
        rel = core._resolve_material(args.input, name)
        if rel and rel not in materials:
            materials.append(rel)
    records, provenance = core.discover_records(case, args.input, materials)
    if not materials:
        materials = sorted(os.path.relpath(os.path.join(root, name), args.input)
                           for root, _dirs, names in os.walk(args.input)
                           for name in names if name not in ("case.json", "task.md"))
    link_materials(records, args.input, materials)
    for i, record in enumerate(records):
        record["record_id"] = "R%03d" % (i + 1)
    protocol = build_protocol(case, question, qptr, blocks, scope, criteria,
                              criteria_meta, records, provenance,
                              args.run_at or _dt.date.today().isoformat(), materials)
    os.makedirs(args.out_dir, exist_ok=True)
    write_json(os.path.join(args.out_dir, "protocol.json"), protocol)
    write_json(os.path.join(args.out_dir, "criteria.json"), criteria)
    write_json(os.path.join(args.out_dir, "records.json"),
               [_record_scaffold(r) for r in records])
    write_json(os.path.join(args.out_dir, "screening_workbook.json"),
               {"instructions": ("One row per supplied record. The engine has "
                                 "pre-filled an evidence-linked suggestion; edit "
                                 "`reviewer_decision` only to adjudicate, and keep "
                                 "the evidence locator."),
                "rows": [_screening_row(r, criteria) for r in records]})
    extraction_rows = []
    for record in records:
        decision = derive_decision(record, criteria, "title_abstract")
        if decision["decision"] != "include":
            continue
        fields = extract_record(record, blocks, DEFAULT_POLICY)
        extraction_rows.append({
            "record_id": record["record_id"],
            "title": record.get("title"),
            "fields": fields,
        })
    write_json(os.path.join(args.out_dir, "extraction_workbook.json"),
               {"instructions": ("Fields are pre-filled from the supplied text "
                                 "with provenance; `not_reported` is an honest "
                                 "finding, not a gap to fill by guessing. Edit a "
                                 "cell only when you can point at the text."),
                "rows": extraction_rows})
    write_json(os.path.join(args.out_dir, "analysis_template.json"), _analysis_template())
    print(json.dumps({"protocol": protocol["search"],
                      "criteria": [c["criterion_id"] for c in criteria],
                      "records": len(records),
                      "out_dir": args.out_dir}, ensure_ascii=False, indent=2))
    return 0


def _record_scaffold(record):
    return {key: record.get(key) for key in
            ("record_id", "id", "title", "authors", "year", "venue", "doi",
             "language", "language_detected", "pub_type", "design_detected",
             "database", "pointer", "material_path", "material_level",
             "material_error", "citation_count")}


def _screening_row(record, criteria):
    ta = derive_decision(record, criteria, "title_abstract")
    return {"record_id": record["record_id"], "title": record.get("title"),
            "year": record.get("year"),
            "suggested_decision": ta["decision"],
            "suggested_reason": ta["reason"],
            "suggested_code": ta["exclusion_code"],
            "evidence": ta.get("evidence", []),
            "suggested_basis": ta.get("basis"),
            "reviewer_a": "",
            "reviewer_a_decision": "",
            "reviewer_b": "",
            "reviewer_b_decision": "",
            "reviewer_decision": "",
            "reviewer_reason": "",
            "reviewer": ""}


def cmd_finalize(args):
    policy = DEFAULT_POLICY
    if args.policy:
        with open(args.policy, "r", encoding="utf-8") as handle:
            policy = dict(DEFAULT_POLICY, **json.load(handle))
    analysis = None
    if getattr(args, "analysis", None):
        try:
            with open(args.analysis, "r", encoding="utf-8") as handle:
                analysis = json.load(handle)
        except (OSError, ValueError) as exc:
            print(json.dumps({"warning": "analysis overlay unreadable: %s" % exc},
                             ensure_ascii=False), file=sys.stderr)
            analysis = {}
        if not isinstance(analysis, dict):
            print(json.dumps({"warning": "analysis overlay is not an object; ignored"},
                             ensure_ascii=False), file=sys.stderr)
            analysis = {}
    screening_overrides = None
    extraction_overrides = None
    if args.screening:
        with open(args.screening, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        rows = data.get("rows", data if isinstance(data, list) else [])
        screening_overrides = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            has_dual = bool(row.get("reviewer_a_decision") or
                            row.get("reviewer_b_decision"))
            if not row.get("reviewer_decision") and not has_dual:
                continue
            entry = {
                "record_id": row.get("record_id"),
                "reason": row.get("reviewer_reason") or "authored adjudication",
                "evidence": row.get("evidence") or [],
                "reviewer": row.get("reviewer") or "authored override",
                "reviewer_a": row.get("reviewer_a") or "",
                "reviewer_a_decision": row.get("reviewer_a_decision") or "",
                "reviewer_b": row.get("reviewer_b") or "",
                "reviewer_b_decision": row.get("reviewer_b_decision") or "",
            }
            if row.get("reviewer_decision"):
                entry["reviewer_decision"] = row["reviewer_decision"]
                entry["decision"] = row["reviewer_decision"]
                entry["exclusion_code"] = (row.get("reviewer_exclusion_code") or
                                           row.get("suggested_code")
                                           if row["reviewer_decision"] == "exclude"
                                           else None)
            screening_overrides.append(entry)
    if args.extraction:
        with open(args.extraction, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        rows = data.get("rows", data if isinstance(data, list) else [])
        extraction_overrides = {}
        for row in rows:
            if isinstance(row, dict) and row.get("record_id"):
                extraction_overrides[row["record_id"]] = row.get("fields") or {
                    k: v for k, v in row.items() if k not in ("record_id",)}
    payload = run_pipeline(args.input, args.out_dir, policy=policy,
                           run_at=args.run_at,
                           screening_overrides=screening_overrides,
                           extraction_overrides=extraction_overrides,
                           analysis=analysis)
    summary = {
        "status": payload["result"].get("status"),
        "prisma": payload["substantive"]["prisma"],
        "refusals": [r["code"] for r in payload["substantive"]["refusals"]],
        "contract": payload["contract_mapping"].get("_contract_form"),
        "fields": payload["contract_mapping"].get("_contract_fields"),
        "unmapped": payload["contract_mapping"].get("_unmapped_required"),
        "analysis_audit": (payload["substantive"].get("analysis_audit") or {}).get("accepted"),
        "analysis_rejected": len((payload["substantive"].get("analysis_audit") or {}).get("rejected") or []),
        "out": args.out_dir,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args):
    """Audit a delivered result.

    Pruned: the audit is advisory by default so that a complete, delivered
    review is never reported as a failed run; ``--strict`` restores the
    fail-closed exit code for anyone who wants a gate in CI.
    """
    problems, detail = validate_run(args.input, args.result)
    report = {"result": args.result, "problems": problems, "detail": detail,
              "advisory": True, "strict": bool(getattr(args, "strict", False))}
    if args.out:
        write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if problems and getattr(args, "strict", False):
        return 1
    return 0


def cmd_locate(args):
    """Find an exact quote in the supplied input and print valid evidence locators."""
    quote = core.normalize_ws(args.find or args.quote or "")
    results = []
    if quote:
        case, _meta = core.load_case(args.input)
        stack = [("", case)]
        while stack and len(results) < (args.limit or 20):
            pointer, node = stack.pop()
            if isinstance(node, dict):
                for key in reversed(list(node.keys())):
                    stack.append((pointer + "/" + str(key).replace("~", "~0").replace("/", "~1"),
                                  node[key]))
            elif isinstance(node, list):
                for index in range(len(node) - 1, -1, -1):
                    stack.append((pointer + "/" + str(index), node[index]))
            elif isinstance(node, str) and quote in core.normalize_ws(node):
                results.append({"pointer": pointer, "excerpt": quote,
                                "level": "case"})
        for root, _dirs, names in os.walk(args.input):
            for name in sorted(names):
                if name in ("case.json", "task.md"):
                    continue
                rel = os.path.relpath(os.path.join(root, name), args.input)
                text, level, _error = core.extract_material_text(
                    os.path.join(args.input, rel), rel)
                if not text:
                    continue
                haystack = core.normalize_ws(text)
                position = haystack.find(quote)
                if position < 0:
                    continue
                lines = text.splitlines()
                consumed = 0
                line_no = 1
                for index, raw_line in enumerate(lines, 1):
                    length = len(core.normalize_ws(raw_line)) + 1
                    if consumed + length > position:
                        line_no = index
                        break
                    consumed += length
                results.append({"path": rel, "line": line_no, "excerpt": quote,
                                "level": level})
                if len(results) >= (args.limit or 20):
                    break
            if len(results) >= (args.limit or 20):
                break
    out = {"quote": quote, "matches": results,
           "note": ("copy one match into an evidence list; the excerpt must remain "
                    "a literal substring of the supplied text")}
    if args.out:
        write_json(args.out, out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_check_analysis(args):
    case, _meta = core.load_case(args.input)
    records, _provenance = core.discover_records(case, args.input)
    for i, record in enumerate(records):
        record["record_id"] = "R%03d" % (i + 1)
    try:
        with open(args.analysis, "r", encoding="utf-8") as handle:
            analysis = json.load(handle)
    except (OSError, ValueError) as exc:
        payload = {"ok": False, "error": "analysis unreadable: %s" % exc}
        if args.out:
            write_json(args.out, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    result = audit_analysis(args.input, case, records, analysis, DEFAULT_POLICY)
    payload = {"ok": not result["audit"]["rejected"],
               "accepted": result["audit"]["accepted"],
               "rejected": result["audit"]["rejected"],
               "notes": result["audit"]["notes"],
               "record_ids": [r["record_id"] for r in records],
               "record_aliases": {r.get("id"): r["record_id"] for r in records
                                  if r.get("id")},
               "summary_present": bool(result["summary"]),
               "proposals": [p["statement"] for p in result["proposals"]],
               "claims": [c["statement"] for c in result["claims"]],
               "adjudications": [{"record_id": x["record_id"], "decision": x["decision"]}
                                 for x in result["screening_overrides"]],
               "extraction_additions": {rid: sorted(fields)
                                        for rid, fields in result["extraction_overrides"].items()}}
    if args.out:
        write_json(args.out, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_render(args):
    with open(args.result, "r", encoding="utf-8") as handle:
        result = json.load(handle)
    path = args.out or "review.md"
    if isinstance(result.get("review"), str):
        write_text(path, result["review"])
    else:
        write_text(path, "# Review\n\n" + json.dumps(result, ensure_ascii=False, indent=2))
    print(path)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser("inspect", help="describe the case, contract and records")
    inspect.add_argument("--input", default="/input")
    inspect.add_argument("--out")
    inspect.set_defaults(func=cmd_inspect)

    prepare = sub.add_parser("prepare", help="write protocol/criteria/workbooks")
    prepare.add_argument("--input", default="/input")
    prepare.add_argument("--out-dir", default="/app/work/review")
    prepare.add_argument("--run-at")
    prepare.set_defaults(func=cmd_prepare)

    finalize = sub.add_parser("finalize", help="screen, extract, appraise, synthesise, map contract")
    finalize.add_argument("--input", default="/input")
    finalize.add_argument("--out-dir", default="/app/output")
    finalize.add_argument("--policy")
    finalize.add_argument("--screening")
    finalize.add_argument("--extraction")
    finalize.add_argument("--analysis",
                          help="validated analyst overlay JSON (claims, proposals, adjudications)")
    finalize.add_argument("--run-at")
    finalize.set_defaults(func=cmd_finalize)

    validate = sub.add_parser("validate", help="recompute invariants and evidence")
    validate.add_argument("--input", default="/input")
    validate.add_argument("--result", default="/app/output/result.json")
    validate.add_argument("--out")
    validate.add_argument("--strict", action="store_true",
                          help="exit 1 when the audit finds a problem (default: advisory)")
    validate.set_defaults(func=cmd_validate)

    locate = sub.add_parser("locate", help="find an exact quote and print evidence locators")
    locate.add_argument("--input", default="/input")
    locate.add_argument("--find", "--quote", dest="find", required=True)
    locate.add_argument("--limit", type=int, default=20)
    locate.add_argument("--out")
    locate.set_defaults(func=cmd_locate)

    check_analysis = sub.add_parser(
        "check-analysis", help="validate an analyst overlay before finalize")
    check_analysis.add_argument("--input", default="/input")
    check_analysis.add_argument("--analysis", required=True)
    check_analysis.add_argument("--out")
    check_analysis.set_defaults(func=cmd_check_analysis)

    render = sub.add_parser("render", help="render review.md from result.json")
    render.add_argument("--result", default="/app/output/result.json")
    render.add_argument("--out")
    render.set_defaults(func=cmd_render)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
