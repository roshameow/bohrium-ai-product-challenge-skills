#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence retrieval, prior-art overlap, novelty judgement and conflict
registration.

Verdicts are bounded by the supplied corpus.  The engine never converts "not
found in these sources" into "no one has done this": it reports
``substantive`` only relative to the corpus and always states the bound.
"""

from __future__ import annotations

import hashlib

import lexicon
from textutil import (BM25, clip, jaccard, one_line, overlap_coefficient,
                      token_set, tokens)

DIMENSION_CUES = {
    "task": ("task", "problem", "goal", "predict", "classif", "detect",
             "estimate", "forecast", "任务", "问题", "目标", "预测", "分类"),
    "method": ("method", "model", "algorithm", "framework", "approach",
               "architecture", "training", "estimator", "方法", "模型", "算法",
               "框架", "训练"),
    "data": ("dataset", "corpus", "cohort", "sample", "benchmark", "data",
             "annotat", "数据", "样本", "语料", "标注", "基准"),
    "evaluation": ("metric", "accuracy", "f1", "auc", "rmse", "mae",
                   "baseline", "ablation", "evaluat", "评估", "指标", "基线",
                   "消融", "误差"),
    "conclusion": ("conclude", "results show", "we find", "suggest",
                   "indicate", "结论", "表明", "显示", "发现"),
}

DEFAULT_CRITERIA = {
    "coverage_covered": 0.62,
    "coverage_partial": 0.38,
    "min_sources": 4,
    "min_sources_for_confident": 8,
    "min_support_for_substantive": 2,
    "min_element_tokens": 3,
    "max_uncovered_for_covered": 0.30,
    "min_uncovered_for_substantive": 0.30,
    "core_coverage_covered": 0.75,
}


class Retriever:
    """BM25 over passages plus a neighbour window for context matching."""

    def __init__(self, passages):
        self.passages = passages
        self.vocab = set()
        for doc in passages:
            self.vocab |= token_set(doc["text"])
        self.doc_tokens = [token_set(p["text"]) for p in passages]
        self.bm25 = BM25([tokens(p["text"]) for p in passages])
        self.by_id = {p["pid"]: i for i, p in enumerate(passages)}
        self.by_source = {}
        for i, p in enumerate(passages):
            self.by_source.setdefault(p["source_id"], []).append(i)
        self._window_cache = {}

    def window(self, idx, limit=900):
        if idx in self._window_cache:
            return self._window_cache[idx]
        passage = self.passages[idx]
        parts = [passage["text"]]
        siblings = self.by_source.get(passage["source_id"], [])
        pos = siblings.index(idx) if idx in siblings else -1
        if pos > 0:
            prev = self.passages[siblings[pos - 1]]
            if prev["section_id"] == passage["section_id"]:
                parts.insert(0, prev["text"])
        if 0 <= pos < len(siblings) - 1:
            nxt = self.passages[siblings[pos + 1]]
            if nxt["section_id"] == passage["section_id"]:
                parts.append(nxt["text"])
        text = " ".join(parts)[:limit]
        self._window_cache[idx] = text
        return text

    def search(self, query_text, limit=8):
        query = tokens(query_text)
        if not query or not self.passages:
            return []
        scores = self.bm25.score(query)
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
        out = []
        for idx in order[:limit]:
            if scores[idx] <= 0:
                continue
            out.append((idx, scores[idx]))
        return out

    def search_terms(self, terms, limit=8):
        return self.search(" ".join(terms), limit=limit)


def _loose_match(a, b):
    """Morphological containment: causal/caus, perturb/perturbation.

    Requires the shorter form to be at least 5 characters and a prefix of the
    longer one, so "control" never matches "contrastive".
    """
    if a == b:
        return True
    if len(a) < 5 or len(b) < 5:
        return False
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return long.startswith(short)


_NEGATION_RE = __import__("re").compile(
    r"(?:\b(?:not|no|never|without|cannot|none|neither)\b|n't|"
    r"\b(?:do|does|did)\s+not\b|\brather\s+than\b|\binstead\s+of\b|"
    r"\bfixed\b|\bundirected\b|\babsence\s+of\b|"
    r"不|未|没有|并非|而非|无法)")


def _negated_near(text, position, before=70, after=12):
    window = text[max(0, position - before): position + after]
    return bool(_NEGATION_RE.search(window))


def _element_hit(element, window_text, window_tokens):
    """Coverage of one element, discounting occurrences that are negated.

    A source that says "we do not learn a directed regulatory graph" *discusses*
    the element but does not implement it; counting that as coverage would turn
    the absence of the mechanism into evidence for it.
    """
    low = (window_text or "").lower()
    positions = []
    probe = element
    start = low.find(probe)
    while start != -1:
        positions.append(start)
        start = low.find(probe, start + 1)
        if len(positions) > 20:
            break
    if not positions and len(element) >= 5:
        for tok in window_tokens:
            if _loose_match(element, tok):
                start = low.find(tok)
                while start != -1:
                    positions.append(start)
                    start = low.find(tok, start + 1)
                    if len(positions) > 20:
                        break
                if positions:
                    break
    if positions:
        if any(not _negated_near(low, pos) for pos in positions):
            return 1.0
        return 0.25
    if element in window_tokens:
        return 1.0
    for tok in window_tokens:
        if _loose_match(element, tok):
            return 0.85
    return 0.0


def element_frequency(retriever, element):
    """Document frequency of an element under loose morphological matching."""
    if element in retriever.bm25.df:
        return retriever.bm25.df[element]
    total = 0
    for tok in retriever.vocab:
        if _loose_match(element, tok):
            total += retriever.bm25.df.get(tok, 0)
    return total


def _element_weight(retriever, element):
    """Equal weight per distinct element.

    An IDF weight was tested and rejected: a distinctive term such as "causal"
    occurs somewhere in most real corpora, so IDF down-weighted exactly the
    element whose absence from the nearest work defines the increment.  Equal
    weights make "uncovered_weight" a transparent fraction of the claim's
    distinct elements; corpus rarity is still reported per element in
    ``element_detail.document_frequency``.
    """
    return 1.0


def score_passages(retriever, claim):
    """Score candidates: element coverage + normalised lexical retrieval."""
    elements = [e for e in claim.get("elements", []) if len(e) >= 2]
    query_tokens = set(elements)
    if claim.get("text"):
        query_tokens |= token_set(claim["text"])
    # set iteration order varies with PYTHONHASHSEED; sorting keeps the query
    # (and therefore every score) reproducible across processes
    candidates = retriever.search_terms(elements or sorted(query_tokens)[:12],
                                        limit=12)
    if not candidates:
        return [], 0.0
    max_bm25 = max(score for _, score in candidates) or 1.0
    weights = [_element_weight(retriever, e) for e in elements]
    weight_sum = sum(weights) or 1.0
    scored = []
    for idx, bm25_score in candidates:
        doc_tokens = retriever.doc_tokens[idx]
        window_tokens = token_set(retriever.window(idx))
        window_text = retriever.window(idx)
        element_scores = [_element_hit(e, window_text, window_tokens)
                          for e in elements]
        element_cov = (sum(w * h for w, h in zip(weights, element_scores))
                       / weight_sum if element_scores else 0.0)
        lexical = overlap_coefficient(query_tokens, doc_tokens)
        combined = (0.55 * element_cov + 0.25 * lexical +
                    0.20 * (bm25_score / max_bm25))
        scored.append({
            "index": idx,
            "passage": retriever.passages[idx],
            "bm25": round(bm25_score, 6),
            "element_coverage": round(element_cov, 4),
            "lexical_overlap": round(lexical, 4),
            "combined": round(combined, 6),
            "element_hits": {e: h for e, h in zip(elements, element_scores)},
        })
    scored.sort(key=lambda x: (-x["combined"], x["passage"]["pid"]))
    coverage = scored[0]["combined"] if scored else 0.0
    return scored, coverage


def _locator(passage, quote=None):
    quote = quote if quote is not None else passage["text"][:300]
    return {
        "source_id": passage["source_id"],
        "source_title": passage.get("source_title"),
        "section": passage.get("heading"),
        "section_id": passage.get("section_id"),
        "path": passage.get("path"),
        "passage_id": passage["pid"],
        "char_start": passage.get("char_start"),
        "char_end": passage.get("char_start", 0) + len(quote),
        "line_start": passage.get("line_start"),
        "line_end": passage.get("line_end"),
        "quote": quote,
        "quote_sha1": hashlib.sha1(quote.encode("utf-8")).hexdigest()[:16],
    }


def _dimension_support(passage_text, claim):
    claim_tokens = token_set(claim.get("text", ""))
    out = {}
    low = passage_text.lower()
    for dim, cues in DIMENSION_CUES.items():
        cue_hit = any(cue in low for cue in cues)
        shared = len(claim_tokens & token_set(passage_text)) >= 2
        out[dim] = bool(cue_hit and shared)
    return out


# Words that occur in a case's scope/administrative clauses but name no
# research object.  A scope sentence such as "within the supplied corpus, under
# which data and compute conditions" would otherwise supply the rarest words in
# the case ("compute", "corpu", "suppli") and the relevance test would then
# declare a perfectly topical corpus unrelated to the object.
_OBJECT_STOP = set("""
supplied suppli corpus corpu compute comput condition data time window
constraint constraint resource assumption available access week month gpu
hour budget team personnel annotator cohort agreement scope within under
which and the a an of to for in on with without from by as at is are be
add adding use using apply applying follow following given provided
""".split())


def domain_anchors(question, retriever, idea="", limit=5):
    """The research object's domain terms, used to test corpus relevance.

    The tail of the object clause usually names the phenomenon ("single-cell
    perturbation responses"). If none of those terms occurs anywhere in the
    corpus, the corpus is not about this research object and no novelty
    statement can be made from it.
    """
    object_text = " ".join(filter(None, [
        (question.get("object") or "") if question else "", idea or ""]))
    generic = {"that", "with", "this", "from", "which", "propose", "study",
               "paper", "work", "approach", "objective", "based", "using"}
    method_terms = set()
    for cue in lexicon.CONTRIBUTION_TYPES["method"]:
        method_terms |= token_set(cue)
    terms = []
    for term in token_set(object_text):
        if len(term) < 4 or term in generic or term in _OBJECT_STOP:
            continue
        if term in method_terms:
            continue
        if any(_loose_match(term, m) for m in method_terms if len(m) >= 5):
            continue
        terms.append(term)
    scored = sorted(terms, key=lambda t: (element_frequency(retriever, t), t))
    return scored[:limit]


def corpus_relevance(anchors, retriever):
    present = [a for a in anchors if element_frequency(retriever, a) > 0]
    return {
        "anchor_terms": anchors,
        "present": present,
        "related": (not anchors) or bool(present),
        "reason": ("at least one research-object term occurs in the corpus"
                   if present else
                   "none of the research-object terms occurs in the corpus; "
                   "it is not about this object"),
    }


def assess_claim(claim, retriever, criteria):
    elements = claim.get("elements", [])
    scored, coverage = score_passages(retriever, claim)
    weights = [_element_weight(retriever, e) for e in elements]
    weight_sum = sum(weights) or 1.0
    hits = scored[0]["element_hits"] if scored else {e: 0.0 for e in elements}
    uncovered = [e for e in elements if hits.get(e, 0.0) < 0.5]
    uncovered_weight = (sum(w for w, e in zip(weights, elements)
                            if hits.get(e, 0.0) < 0.5) / weight_sum
                        if elements else 0.0)
    core_elements = _core_elements(claim, elements)
    core_hits = [hits.get(e, 0.0) for e in core_elements]
    core_coverage = (sum(core_hits) / len(core_hits)) if core_hits else 1.0
    element_detail = []
    for e, w in zip(elements, weights):
        element_detail.append({
            "element": e,
            "weight": w,
            "hit_in_nearest": hits.get(e, 0.0),
            "document_frequency": element_frequency(retriever, e),
            "present_anywhere_in_corpus": element_frequency(retriever, e) > 0,
        })
    support = []
    for item in scored[:4]:
        support.append({
            "role": "supporting_prior_art" if item["combined"] >= criteria[
                "coverage_partial"] else "context",
            "locator": _locator(item["passage"]),
            "scores": {
                "combined": item["combined"],
                "element_coverage": item["element_coverage"],
                "lexical_overlap": item["lexical_overlap"],
                "bm25": item["bm25"],
            },
            "why": _why(item, claim),
        })
    dims = {}
    if scored:
        dims = _dimension_support(retriever.window(scored[0]["index"]), claim)
    difference_axes = sorted(d for d, ok in dims.items() if not ok)
    threat_ranking = _threat_ranking(scored, claim, criteria, core_elements)
    verdict = _verdict(coverage, difference_axes, claim, criteria,
                       has_evidence=bool(scored),
                       uncovered_weight=uncovered_weight,
                       uncovered=uncovered,
                       element_detail=element_detail,
                       corpus_sources=claim.get("_corpus_size", 0),
                       core_coverage=core_coverage,
                       core_elements=core_elements)
    nearest = _locator(scored[0]["passage"]) if scored else None
    return {
        "claim_id": claim["claim_id"],
        "claim": claim["text"],
        "type": claim.get("type", "other"),
        "coverage_score": round(coverage, 4),
        "coverage_band": verdict.get("band", _band(coverage, criteria)),
        "uncovered_elements": uncovered,
        "uncovered_weight": round(uncovered_weight, 4),
        "core_elements": core_elements,
        "core_coverage": round(core_coverage, 4),
        "element_detail": element_detail,
        "verdict": verdict["label"],
        "verdict_reason": verdict["reason"],
        "novelty_subtype": verdict.get("subtype"),
        "nearest_prior_art": nearest,
        "difference_axes": difference_axes,
        "dimension_support": dims,
        "supporting_evidence": support,
        "threat_ranking": threat_ranking,
        "evidence_count": len(scored),
        "absolute_language": claim.get("absolute_language", False),
        "bounded_restatement": _bounded_restatement(
            claim, verdict, coverage, criteria, difference_axes),
        "confidence": _claim_confidence(coverage, len(scored), verdict["label"]),
    }


THREAT_LIMIT = 5


def _threat_ranking(scored, claim, criteria, core_elements):
    """Rank the prior works that most threaten this claim, with the reason.

    The comparison matrix is corpus-level: it ranks works against the whole
    idea.  The brief asks whether each *innovation statement* has been covered
    by the nearest work and on which axis, so each claim gets its own ranked
    threat list.  ``threat_score`` is the same combined score the verdict uses
    (0.55 element coverage + 0.25 lexical overlap + 0.20 normalised BM25); the
    band is the deliverable decision threshold, so the ranking and the verdict
    cannot disagree.
    """
    elements = [e for e in claim.get("elements", []) if len(e) >= 2]
    rows = []
    seen_sources = set()
    candidates = []
    for item in scored:
        sid = item["passage"]["source_id"]
        if sid in seen_sources:
            continue
        seen_sources.add(sid)
        candidates.append(item)
        if len(candidates) >= THREAT_LIMIT:
            break
    for rank, item in enumerate(candidates, start=1):
        hits = item.get("element_hits", {})
        covered = [e for e in elements if hits.get(e, 0.0) >= 0.5]
        missing = [e for e in elements if hits.get(e, 0.0) < 0.5]
        core_covered = [e for e in core_elements if hits.get(e, 0.0) >= 0.5]
        core_missing = [e for e in core_elements if hits.get(e, 0.0) < 0.5]
        dims = _dimension_support(item["passage"]["text"], claim)
        overlapping = sorted(d for d, ok in dims.items() if ok)
        axes_missing = sorted(d for d, ok in dims.items() if not ok)
        score = item["combined"]
        if score >= criteria["coverage_covered"]:
            level = "high"
        elif score >= criteria["coverage_partial"]:
            level = "medium"
        else:
            level = "low"
        parts = ["overlaps %d/%d claim element(s)" % (len(covered),
                                                       len(elements))]
        if core_elements:
            parts[0] += " (core %d/%d)" % (len(core_covered),
                                            len(core_elements))
        if overlapping:
            parts.append("on the %s axis" % "/".join(overlapping))
        reason = "; ".join(parts)
        if core_missing:
            reason += "; does not report: " + ", ".join(core_missing[:6])
        rows.append({
            "rank": rank,
            "source_id": item["passage"]["source_id"],
            "source_title": item["passage"].get("source_title"),
            "passage_id": item["passage"]["pid"],
            "locator": _locator(item["passage"]),
            "threat_score": round(score, 4),
            "threat_level": level,
            "element_coverage": item["element_coverage"],
            "lexical_overlap": item["lexical_overlap"],
            "covered_elements": covered,
            "missing_elements": missing,
            "core_covered": core_covered,
            "core_missing": core_missing,
            "overlapping_axes": overlapping,
            "axes_not_reported": axes_missing,
            "reason": reason,
        })
    return rows


def _why(item, claim):
    matched = []
    window_tokens = token_set(item["passage"]["text"])
    for element in claim.get("elements", [])[:6]:
        if element in window_tokens:
            matched.append(element)
    if matched:
        return "matches claim elements: " + ", ".join(matched[:6])
    return "lexical context only; no claim element matched"


def _band(coverage, criteria):
    if coverage >= criteria["coverage_covered"]:
        return "covered"
    if coverage >= criteria["coverage_partial"]:
        return "partially_covered"
    return "not_found_in_corpus"


def _core_elements(claim, elements):
    cues = []
    mapping = {"method": ["method"], "data": ["data"],
               "evaluation": ["evaluation"], "scenario": ["scenario"],
               "conclusion_revision": ["conclusion_revision"],
               "other": ["method", "evaluation"]}
    for cat in mapping.get(claim.get("type", "other"), ["method"]):
        cues.extend(lexicon.CONTRIBUTION_TYPES.get(cat, []))
    core = []
    for element in elements:
        for cue in cues:
            low = cue.lower()
            if element == low or (len(element) >= 4 and
                                  (element in low or low.startswith(element))):
                core.append(element)
                break
    return core or list(elements)


def _verdict(coverage, difference_axes, claim, criteria, has_evidence,
             uncovered_weight=0.0, uncovered=None, element_detail=None,
             corpus_sources=0, core_coverage=1.0, core_elements=None):
    uncovered = uncovered or []
    core_elements = core_elements or []
    element_detail = element_detail or []
    band = _band(coverage, criteria)
    if not has_evidence:
        return {"label": "undetermined", "band": band,
                "reason": "no passage in the supplied corpus retrieved for this "
                          "claim; absence of evidence is not evidence of novelty"}
    if len(claim.get("elements", [])) < criteria["min_element_tokens"]:
        return {"label": "undetermined", "band": band,
                "reason": "the claim is too underspecified to retrieve against; "
                          "name the method, data and evaluation explicitly"}
    if claim.get("absolute_language"):
        return {"label": "undetermined", "band": band,
                "reason": "the claim uses absolute-first language; an offline "
                          "corpus cannot establish global firstness"}
    if band == "covered" and uncovered_weight > criteria[
            "max_uncovered_for_covered"]:
        band = "partially_covered"
    if band == "covered" and core_coverage < criteria["core_coverage_covered"]:
        band = "partially_covered"
    corpus_ok = corpus_sources >= criteria["min_sources"]
    all_present = all(d["present_anywhere_in_corpus"] for d in element_detail)
    negated = [d["element"] for d in element_detail
               if 0.0 < d.get("hit_in_nearest", 0.0) < 0.5]
    if negated:
        subtype = "rejected_in_corpus"
    elif all_present:
        subtype = "combination_not_reported"
    else:
        subtype = "element_not_reported"

    if not claim.get("_corpus_related", True) and band != "covered":
        return {"label": "undetermined", "band": band,
                "reason": "the supplied corpus does not mention any term of the "
                          "research object; unrelated material cannot support a "
                          "novelty statement"}

    if band == "covered":
        if not difference_axes:
            return {"label": "not_novel", "band": band,
                    "reason": "the retrieved prior art already covers task, "
                              "method, data and evaluation of the claim"}
        return {"label": "incremental", "band": band,
                "reason": "the core mechanism is already reported; the claim "
                          "differs on " + ", ".join(difference_axes)}

    if not corpus_ok:
        return {"label": "undetermined", "band": band,
                "reason": "the claim is not covered by the supplied sources, "
                          "but only %d source(s) were supplied; too thin for a "
                          "corpus-relative novelty statement" % corpus_sources}

    if claim.get("type") == "data" and coverage >= criteria["coverage_partial"]:
        return {"label": "incremental", "band": band,
                "reason": "a closely related dataset/resource is already "
                          "reported; the new data is an incremental artefact, "
                          "not a new mechanism"}

    substantive_gap = (core_coverage < criteria["core_coverage_covered"]
                       and (len(uncovered) >= 2 or
                            uncovered_weight >= criteria[
                                "min_uncovered_for_substantive"]))
    if coverage < criteria["coverage_partial"]:
        substantive_gap = True

    if substantive_gap:
        if uncovered_weight < criteria["min_uncovered_for_substantive"] and \
                len(uncovered) < 2 and coverage < criteria["coverage_partial"]:
            return {"label": "undetermined", "band": band,
                    "reason": "the nearest supplied work is lexically distant "
                              "but shares no evaluable element; the corpus "
                              "cannot support a novelty statement"}
        return {"label": "substantive", "band": band, "subtype": subtype,
                "reason": _substantive_reason(subtype, uncovered,
                                              uncovered_weight, core_coverage)}

    return {"label": "undetermined", "band": band,
            "reason": "the closest work partially overlaps the claim but the "
                      "uncovered share is small (weight %.2f, core coverage "
                      "%.2f); the corpus cannot separate a substantive "
                      "difference from a lexical one"
                      % (uncovered_weight, core_coverage)}


def _substantive_reason(subtype, uncovered, uncovered_weight,
                        core_coverage=0.0):
    if subtype == "rejected_in_corpus":
        return ("the nearest supplied work discusses and explicitly rejects "
                "the claim's mechanism (%s; uncovered weight %.2f, core "
                "coverage %.2f); the increment is substantive only if the "
                "rejection is overturned, and the contrary evidence is "
                "registered in conflicts"
                % (", ".join(uncovered[:6]), uncovered_weight, core_coverage))
    if subtype == "combination_not_reported":
        return ("no single supplied source reports this combination of "
                "elements (uncovered weight %.2f, core coverage %.2f; %s); the "
                "components exist separately in the corpus, so the increment is "
                "a new combination — a substantive candidate relative to this "
                "corpus" % (uncovered_weight, core_coverage,
                            ", ".join(uncovered[:6])))
    return ("the claim's distinctive element(s) %s do not occur anywhere in the "
            "supplied corpus (uncovered weight %.2f, core coverage %.2f); this "
            "is a corpus-relative gap that requires a targeted external search "
            "before it can be called a research gap"
            % (", ".join(uncovered[:6]), uncovered_weight, core_coverage))


def _core_dimensions(claim):
    mapping = {
        "method": {"method"},
        "data": {"data"},
        "evaluation": {"evaluation"},
        "scenario": {"scenario"},
        "conclusion_revision": {"conclusion"},
        "other": {"method", "task"},
    }
    return set(mapping.get(claim.get("type", "other"), {"method"}))


def _bounded_restatement(claim, verdict, coverage, criteria,
                         difference_axes=None):
    label = verdict["label"]
    axes = difference_axes or []
    if label == "substantive":
        if verdict.get("subtype") == "rejected_in_corpus":
            return ("Within the %d-source supplied corpus, the claim's "
                    "mechanism is discussed and rejected rather than reported; "
                    "claim %s is a substantive candidate only relative to this "
                    "corpus, and the rejection is contrary evidence."
                    % (claim.get("_corpus_size", 0), claim.get("claim_id")))
        return ("Within the %d-source supplied corpus, no retrieved source "
                "reports the specific combination of elements in claim %s "
                "(%s). This is a corpus-relative gap, not proof of global "
                "novelty." % (claim.get("_corpus_size", 0),
                              claim.get("claim_id"),
                              verdict.get("subtype") or "uncovered elements"))
    if label == "not_novel":
        return ("The supplied corpus already reports this claim; treat the "
                "contribution as reproduction or consolidation, not as a new "
                "mechanism.")
    if label == "incremental":
        return ("The mechanism is already reported in the supplied corpus; the "
                "defensible contribution is the stated difference in %s, which "
                "must be evaluated on its own terms."
                % (", ".join(axes) or "data/evaluation"))
    if label == "scenario_transfer":
        return ("The contribution is an application transfer: the method and "
                "data already exist and only the setting changes.")
    return ("The supplied corpus is insufficient to classify this claim; the "
            "novelty question stays open.")


def _claim_confidence(coverage, evidence_count, label):
    if evidence_count == 0:
        return "low"
    if label == "undetermined":
        return "low"
    if evidence_count >= 3 and coverage >= 0.55:
        return "moderate"
    return "low"


def prior_art_matrix(retriever, claims, sources, idea, limit=8):
    """Rows of task/method/data/evaluation/conclusion per nearest source."""
    source_scores = {}
    for claim in claims:
        for item in retriever.search_terms(claim.get("elements", []), limit=10):
            sid = item[0]
            passage = retriever.passages[sid]
            source_scores[passage["source_id"]] = max(
                source_scores.get(passage["source_id"], 0.0), item[1])
    order = sorted(source_scores, key=lambda s: (-source_scores[s], s))[:limit]
    idea_tokens = token_set(idea or "")
    rows = []
    for rank, source_id in enumerate(order, start=1):
        indices = retriever.by_source.get(source_id, [])
        fields = {}
        for dim, cues in DIMENSION_CUES.items():
            best = None
            for idx in indices:
                text = retriever.passages[idx]["text"]
                low = text.lower()
                hits = sum(1 for cue in cues if cue in low)
                if hits and (best is None or hits > best[0]):
                    best = (hits, text, retriever.passages[idx])
            if best:
                fields[dim] = {
                    "value": clip(best[1], 240),
                    "locator": _locator(best[2]),
                }
            else:
                fields[dim] = {"value": None,
                               "locator": None,
                               "note": "not reported in the retrieved passage"}
        source_tokens = set()
        for idx in indices:
            source_tokens |= retriever.doc_tokens[idx]
        overlap = jaccard(idea_tokens, source_tokens)
        present = sum(1 for d in ("task", "method", "data", "evaluation")
                      if fields[d]["value"])
        if present == 4:
            comparability = "direct"
            reason = "task, method, data and evaluation are all reported"
        elif present >= 2:
            comparability = "partial"
            reason = ("only %d of 4 comparison fields are reported; direct "
                      "comparison would require the missing fields" % present)
        else:
            comparability = "non_comparable"
            reason = "fewer than 2 comparison fields are reported"
        src = next((s for s in sources if s["source_id"] == source_id), {})
        rows.append({
            "rank": rank,
            "source_id": source_id,
            "source_title": src.get("title"),
            "year": src.get("year"),
            "path": src.get("path"),
            "task": fields["task"],
            "method": fields["method"],
            "data": fields["data"],
            "evaluation": fields["evaluation"],
            "conclusion": fields["conclusion"],
            "overlap_with_idea": round(overlap, 4),
            "comparability": comparability,
            "comparability_reason": reason,
        })
    return rows


def register_conflicts(retriever, claims):
    """Passages that argue against the claim (contrast/negation cues)."""
    conflicts = []
    seen = set()
    for claim in claims:
        scored, _ = score_passages(retriever, claim)
        for item in scored[:8]:
            passage = item["passage"]
            text = passage["text"]
            low = text.lower()
            cue = lexicon.has_cue(low, lexicon.CONTRAST_CUES)
            if not cue:
                continue
            shared = len(token_set(text) & token_set(claim["text"]))
            if shared < 2:
                continue
            key = (claim["claim_id"], passage["pid"])
            if key in seen:
                continue
            seen.add(key)
            conflicts.append({
                "claim_id": claim["claim_id"],
                "passage_id": passage["pid"],
                "cue": cue,
                "locator": _locator(passage),
                "shared_terms": shared,
                "role": "counter_evidence",
                "adjudication": _adjudicate(cue, text, shared),
            })
    conflicts.sort(key=lambda c: (c["claim_id"], c["passage_id"]))
    return conflicts


def _adjudicate(cue, text, shared):
    low = text.lower()
    if any(k in low for k in ("limitation", "only", "small sample", "局限",
                              "不足")):
        return ("Retained: the source reports a limitation that bounds the "
                "claim's scope; it does not refute the claim outright.")
    if any(k in low for k in ("fail", "not significant", "no significant",
                              "contradict", "未能", "不显著", "矛盾")):
        return ("Retained as contrary evidence: the source reports a negative "
                "or contradicting result; the disagreement is not resolved by "
                "the supplied corpus and is carried into uncertainty.")
    return ("Retained as a scope/contrast statement (cue '%s'); it narrows the "
            "conditions under which the claim is expected to hold." % cue)


def gaps_from_claims(claim_results, retriever, sources, matrix=None):
    gaps = []
    for result in claim_results:
        if result["verdict"] in ("substantive", "undetermined"):
            gaps.append({
                "gap_id": "G%d" % (len(gaps) + 1),
                "claim_id": result["claim_id"],
                "kind": ("corpus_gap" if result["verdict"] == "substantive"
                         else "unresolved"),
                "statement": (
                    "No supplied source covers the claim's element set; a "
                    "targeted external search is required before calling this "
                    "a research gap."
                    if result["verdict"] == "substantive" else
                    "The corpus partially overlaps the claim but cannot decide "
                    "whether the difference is substantive."),
                "evidence_count": result["evidence_count"],
            })
    covered_dims = set()
    for result in claim_results:
        covered_dims |= {d for d, ok in result.get("dimension_support", {}).items() if ok}
    for dim in ("task", "method", "data", "evaluation", "conclusion"):
        if dim in covered_dims:
            continue
        if matrix is not None:
            # the matrix is the delivered comparison surface: a dimension
            # counts as reported exactly when some delivered row reports it.
            reported = [row["source_id"] for row in matrix
                        if isinstance(row.get(dim), dict) and row[dim].get("value")]
            if reported:
                continue
            gaps.append({
                "gap_id": "G%d" % (len(gaps) + 1),
                "claim_id": None,
                "kind": "dimension_not_reported",
                "statement": ("No compared source reports the '%s' dimension, "
                              "so the comparison matrix cannot be completed on "
                              "that axis." % dim),
                "evidence_count": 0,
            })
            continue
        gaps.append({
            "gap_id": "G%d" % (len(gaps) + 1),
            "claim_id": None,
            "kind": "dimension_not_reported",
            "statement": ("No retrieved passage reports the '%s' dimension, "
                          "so the comparison matrix cannot be completed on "
                          "that axis." % dim),
            "evidence_count": 0,
        })
    return gaps


def overall(novelty_claims, corpus_stats, criteria, conflicts):
    """Corpus-relative overall classification (attempt-2 policy, unchanged).

    ``refused`` (no corpus) -> ``undetermined`` (thin corpus) -> ``substantive``
    -> ``incremental`` -> ``not_novel`` -> ``undetermined``.  The content
    iteration only *adds* ``corpus_bound``: the same disclosure the reason text
    already carried, as a machine-readable block.
    """
    labels = [c["verdict"] for c in novelty_claims]
    sources = corpus_stats["source_count"]
    passages = corpus_stats["passage_count"]
    if sources == 0 or passages == 0:
        classification = "refused"
        reason = ("no readable source or passage in the supplied material; a "
                  "novelty assessment would be fabricated")
    elif sources < criteria["min_sources"]:
        classification = "undetermined"
        reason = ("only %d readable source(s) supplied (minimum %d for a "
                  "corpus-relative judgement)" % (sources, criteria["min_sources"]))
    elif "substantive" in labels:
        classification = "substantive"
        reason = ("at least one claim is not covered by any supplied source; "
                  "the increment is substantive relative to this corpus")
    elif "incremental" in labels or "scenario_transfer" in labels:
        classification = "incremental"
        reason = ("the nearest supplied work already reports the mechanism; "
                  "the defensible increment is narrower than the claim")
    elif labels and all(l == "not_novel" for l in labels):
        classification = "not_novel"
        reason = "every assessed claim is already covered by supplied sources"
    else:
        classification = "undetermined"
        reason = "the retrieved evidence does not decide the novelty question"

    if sources >= criteria["min_sources_for_confident"] and classification in (
            "substantive", "incremental", "not_novel") and len(conflicts) <= 2:
        confidence = "moderate"
    elif classification == "refused":
        confidence = "none"
    else:
        confidence = "low"

    substantive_claims = [c["claim_id"] for c in novelty_claims
                          if c["verdict"] == "substantive"]
    incremental_claims = [c["claim_id"] for c in novelty_claims
                          if c["verdict"] in ("incremental", "scenario_transfer")]
    sufficient = sources >= criteria["min_sources"]
    return {
        "classification": classification,
        "relative_to": "supplied_corpus_only",
        "reason": reason,
        "confidence": confidence,
        "criteria": dict(criteria),
        "corpus_bound": {
            "sources": sources,
            "minimum_sources": criteria["min_sources"],
            "minimum_sources_for_confident_judgement": criteria[
                "min_sources_for_confident"],
            "sufficient": sufficient,
            "caveat": (None if sufficient else
                       "fewer than %d readable sources were supplied; the "
                       "classification is corpus-relative only" %
                       criteria["min_sources"]),
        },
        "substantive_claims": substantive_claims,
        "incremental_claims": incremental_claims,
        "bounded_statement": _overall_statement(classification, sources,
                                                substantive_claims,
                                                incremental_claims),
        "absolute_novelty_refused": [c["claim_id"] for c in novelty_claims
                                     if c["absolute_language"]],
        "what_would_change_the_verdict": [
            "A source in the supplied corpus that reports the claim's element "
            "combination would move a 'substantive' verdict to 'incremental' "
            "or 'not_novel'.",
            "An external systematic search (not available offline) is required "
            "before any global firstness statement.",
            "A resolved conflict result would change the confidence, not the "
            "corpus-relative classification.",
        ],
    }


def _overall_statement(classification, sources, substantive, incremental):
    if classification == "refused":
        return ("No novelty judgement is issued: the supplied material has no "
                "readable source.")
    if classification == "substantive":
        return ("Relative to the %d supplied source(s), %s show no covering "
                "prior art; the increment is a substantive candidate within "
                "this corpus. Global novelty is not established."
                % (sources, ", ".join(substantive)))
    if classification == "incremental":
        return ("Relative to the %d supplied source(s), the mechanism is "
                "already reported and %s contribute an incremental difference "
                "only." % (sources, ", ".join(incremental) or "the claims"))
    if classification == "not_novel":
        return ("Relative to the %d supplied source(s), the assessed claims are "
                "already covered; the work should be framed as consolidation."
                % sources)
    return ("Relative to the %d supplied source(s), the novelty question is "
            "undetermined; the corpus is too thin or too ambiguous." % sources)
