#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feasibility: turn each declared precondition into an evidenced status.

A premise is never accepted just because the proposal asserts it.  Each premise
is retrieved against the corpus and receives one of: ``supported`` (a source
reports it), ``declared_not_evidenced`` (only the proposal says so), ``assumed``
(the Agent's spec marks it as an assumption), ``contradicted`` (a source says it
is missing/restricted) or ``unverifiable`` (the corpus is silent).
"""

from __future__ import annotations

import lexicon
from textutil import clip, one_line, overlap_coefficient, token_set, tokens

BLOCKING_CATEGORIES = ("data", "access", "instrument")
CATEGORY_WEIGHT = {"data": 3, "access": 3, "compute": 2, "instrument": 2,
                   "time": 1, "personnel": 1, "other": 1}


def _premise_query(premise):
    text = premise.get("text", "")
    extra = premise.get("evidence_hint") or ""
    return (text + " " + extra).strip()


def _asserts_absence(premise):
    if (premise.get("declared_status") or "").lower() == "unavailable":
        return True
    low = premise.get("text", "").lower()
    return bool(lexicon.has_cue(low, lexicon.AVAILABILITY_NEGATIVE)) or bool(
        __import__("re").search(lexicon.NEGATIVE_RE, low))


def _polarity(sentence):
    low = sentence.lower()
    pos = bool(lexicon.has_cue(low, lexicon.AVAILABILITY_POSITIVE)) or bool(
        __import__("re").search(lexicon.POSITIVE_RE, low))
    neg = bool(lexicon.has_cue(low, lexicon.AVAILABILITY_NEGATIVE)) or bool(
        __import__("re").search(lexicon.NEGATIVE_RE, low))
    return pos, neg


def _best_sentence(window_text, query_tokens):
    sentences = [s for _, _, s in __import__("textutil").split_sentences(
        window_text)] or [window_text]
    best = None
    for idx, sentence in enumerate(sentences):
        score = overlap_coefficient(query_tokens,
                                    __import__("textutil").token_set(sentence))
        if best is None or score > best[1]:
            best = (sentence, score, idx)
    return best if best else (window_text, 0.0, 0)


def resolve_premise(premise, retriever, criteria):
    query_tokens = token_set(_premise_query(premise))
    candidates = retriever.search(_premise_query(premise), limit=6)
    best = None
    for idx, score in candidates:
        passage = retriever.passages[idx]
        window_tokens = token_set(retriever.window(idx))
        overlap = overlap_coefficient(query_tokens, window_tokens)
        if best is None or overlap > best[1]:
            best = (passage, overlap, score, idx)
    declared = (premise.get("declared_status") or "unknown").lower()
    asserts_absence = _asserts_absence(premise)
    status = "unverifiable"
    evidence = None
    reason = ""
    if best and best[1] >= 0.30:
        passage, overlap, score, idx = best
        sentence, sent_overlap, sent_index = _best_sentence(
            retriever.window(idx), query_tokens)
        pos, neg = _polarity(sentence)
        quote = sentence
        passage_text = passage["text"]
        passage_start = passage.get("char_start")
        offset = passage_text.find(quote)
        if offset < 0 or passage_start is None:
            quote = passage_text[:300]
            offset = 0
        start = (passage_start + offset) if passage_start is not None else None
        evidence = {
            "locator": {
                "source_id": passage["source_id"],
                "source_title": passage.get("source_title"),
                "section": passage.get("heading"),
                "passage_id": passage["pid"],
                "path": passage.get("path"),
                "char_start": start,
                "line_start": passage.get("line_start"),
                "quote": quote,
            },
            "overlap": round(overlap, 4),
            "sentence_overlap": round(sent_overlap, 4),
            "retrieval_score": round(score, 4),
        }
        if asserts_absence and neg:
            status = "confirmed_limitation"
            reason = ("the premise asserts an unmet condition and a supplied "
                      "source confirms the restriction")
        elif asserts_absence and pos and not neg:
            status = "contradicted"
            reason = ("the premise asserts an unmet condition but a supplied "
                      "source reports it as available")
        elif neg and pos:
            status = "qualified"
            reason = ("a supplied source reports the condition only partially "
                      "(availability and a restriction in the same sentence)")
        elif neg:
            status = "contradicted"
            reason = "a supplied source reports the condition as missing/restricted"
        elif pos:
            status = "supported"
            reason = "a supplied source reports the condition as available"
        else:
            status = "unverifiable"
            reason = ("the retrieved passage is about the same resources but "
                      "does not state availability")
    if status == "unverifiable":
        if declared == "assumed":
            status = "assumed"
            reason = "declared as an assumption by the assessment spec"
        elif declared == "available" and not asserts_absence:
            status = "declared_not_evidenced"
            reason = "only the proposal asserts availability; no source confirms it"
        elif declared == "unknown":
            reason = "no supplied source addresses this precondition"
    return {
        "premise_id": premise["premise_id"],
        "category": premise.get("category", "other"),
        "text": premise.get("text", ""),
        "source_pointer": premise.get("source_pointer"),
        "asserts_absence": asserts_absence,
        "status": status,
        "reason": reason,
        "evidence": evidence,
        "blocking": premise.get("category") in BLOCKING_CATEGORIES,
    }


def assess(premises, retriever, criteria):
    resolved = [resolve_premise(p, retriever, criteria) for p in premises]
    if not resolved:
        return {
            "verdict": "undetermined",
            "reason": ("the case states no data/compute/time/personnel "
                       "preconditions, so feasibility cannot be assessed"),
            "premises": [],
            "blocking_premises": [],
            "risks": [{"risk": "no declared precondition",
                       "category": "other",
                       "impact": "moderate",
                       "mitigation": "state the critical data/compute/time "
                                     "assumption explicitly before committing "
                                     "resources"}],
            "conditions": [],
            "confidence": "low",
        }
    counts = {}
    for item in resolved:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    blocking = [p for p in resolved if p["blocking"] and
                p["status"] in ("contradicted", "confirmed_limitation")]
    soft_gaps = [p for p in resolved if p["status"] in
                 ("unverifiable", "declared_not_evidenced", "assumed")]
    hard = [p for p in blocking if p["status"] == "contradicted"]
    if hard:
        verdict = "not_feasible_as_stated"
        reason = ("a blocking precondition is contradicted by a supplied source: "
                  + "; ".join(p["premise_id"] for p in hard))
    elif blocking:
        verdict = "feasible_with_conditions"
        reason = ("the plan relies on a condition the corpus confirms is "
                  "restricted: " + "; ".join(p["premise_id"] for p in blocking))
    elif soft_gaps:
        verdict = "feasible_with_conditions"
        reason = ("no blocking contradiction, but %d precondition(s) lack "
                  "independent evidence" % len(soft_gaps))
    else:
        verdict = "feasible_as_stated"
        reason = "every declared precondition is supported by a supplied source"
    conditions = []
    for item in resolved:
        if item["status"] != "supported":
            conditions.append({
                "premise_id": item["premise_id"],
                "condition": _condition_text(item),
                "verify_before": _verify_hint(item),
            })
    risks = []
    for item in resolved:
        if item["status"] == "contradicted":
            risks.append({
                "risk": "precondition %s is contradicted" % item["premise_id"],
                "category": item["category"],
                "impact": "blocking" if item["blocking"] else "schedule/scope",
                "mitigation": _mitigation(item),
            })
        elif item["status"] in ("unverifiable", "assumed",
                                "declared_not_evidenced", "qualified",
                                "confirmed_limitation"):
            risks.append({
                "risk": "precondition %s is unverified" % item["premise_id"],
                "category": item["category"],
                "impact": "moderate" if item["blocking"] else "low",
                "mitigation": _mitigation(item),
            })
    confidence = ("moderate" if counts.get("supported", 0) >= max(
        1, len(resolved) // 2) and not soft_gaps else "low")
    return {
        "verdict": verdict,
        "reason": reason,
        "premises": resolved,
        "status_counts": counts,
        "blocking_premises": [p["premise_id"] for p in blocking],
        "conditions": conditions,
        "risks": risks,
        "unverified_premises": [p["premise_id"] for p in soft_gaps],
        "confidence": confidence,
        "what_would_change_the_verdict": [
            "Evidence that a contradicted precondition is in fact satisfied "
            "would move the verdict up one level.",
            "Evidence that a 'declared_not_evidenced' precondition is missing "
            "would move a data/access premise to blocking.",
        ],
    }


def _condition_text(item):
    mapping = {
        "supported": "maintain: %s",
        "declared_not_evidenced": "obtain independent evidence before start: %s",
        "assumed": "treat as explicit assumption and test early: %s",
        "unverifiable": "resolve before committing resources: %s",
        "contradicted": "do not rely on: %s",
        "qualified": "treat as conditional and verify the scope: %s",
        "confirmed_limitation": "plan around this confirmed restriction: %s",
    }
    return mapping[item["status"]] % clip(item["text"], 200)


def _verify_hint(item):
    hints = {
        "data": "confirm the dataset exists, is licensed and has the needed "
                "fields/rows",
        "compute": "measure the actual runtime/memory on a pilot run",
        "time": "check the timeline against the declared deadline",
        "personnel": "confirm named people and their available hours",
        "access": "confirm written permission/ethics approval",
        "instrument": "confirm the instrument is booked and calibrated",
        "other": "obtain a source that states the condition",
    }
    return hints.get(item["category"], hints["other"])


def _mitigation(item):
    cat = item["category"]
    table = {
        "data": "substitute a public dataset or reduce the scope to the data "
                "that is confirmed available",
        "compute": "reduce model size or rent a bounded compute budget",
        "time": "cut the lowest-value experiment and pre-register a smaller one",
        "personnel": "re-plan around the confirmed team or recruit an annotator",
        "access": "start the permission/ethics process now and stage the work",
        "instrument": "book the instrument early or use a validated proxy",
    }
    return table.get(cat, "obtain a source that confirms the condition")
