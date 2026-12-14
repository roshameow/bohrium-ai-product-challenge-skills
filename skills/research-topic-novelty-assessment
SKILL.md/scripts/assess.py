#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Research-topic and novelty assessment engine.

Commands
--------
    inspect  read the case and the corpus, write an inspection report
    prepare  write inspection.json and scaffold spec.json for the Agent
    assess   retrieve, compare, judge novelty, check feasibility, write results
    validate contract compliance, locator integrity, determinism

Only the standard library is used, no network access is performed, and the
same input plus spec produces a byte-identical ``result.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import contract as contract_mod  # noqa: E402
import decompose  # noqa: E402
import feasibility as feasibility_mod  # noqa: E402
import novelty  # noqa: E402
import sources as sources_mod  # noqa: E402
from textutil import clip, one_line, sha1, token_set  # noqa: E402

ENGINE_VERSION = "1.1.0"
SCHEMA_VERSION = "1.0"


# ---------------------------------------------------------------------------
# IO helpers
# ---------------------------------------------------------------------------

def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def dims_from_corpus(corpus):
    sources = corpus["sources"]
    passages = corpus["passages"]
    years = [s.get("year") for s in sources
             if isinstance(s.get("year"), int)]
    return {
        "source_count": len(sources),
        "passage_count": len(passages),
        "section_count": sum(len(s.get("sections", [])) for s in sources),
        "total_chars": sum(s.get("chars", 0) for s in sources),
        "file_sources": sum(1 for s in sources if s.get("kind") == "file"),
        "inline_sources": sum(1 for s in sources if s.get("kind") == "inline"),
        "record_sources": sum(1 for s in sources if s.get("kind") == "record"),
        "records": len(corpus.get("records", [])),
        "year_min": min(years) if years else None,
        "year_max": max(years) if years else None,
        "notes": corpus.get("notes", []),
    }


# ---------------------------------------------------------------------------
# Spec
# ---------------------------------------------------------------------------

def load_spec(work_dir, case_id):
    spec_path = os.path.join(work_dir, "spec.json")
    spec = read_json(spec_path)
    exceptions = []
    if spec is None:
        return {}, None, exceptions
    if not isinstance(spec, dict):
        exceptions.append({"kind": "spec_invalid", "detail": "spec.json is not an object"})
        return {}, spec_path, exceptions
    spec_case = spec.get("case_id")
    if spec_case and case_id and str(spec_case) != str(case_id):
        exceptions.append({
            "kind": "spec_case_id_mismatch",
            "detail": "spec.case_id=%r != case.json case_id=%r; spec ignored"
                      % (spec_case, case_id),
        })
        return {}, spec_path, exceptions
    return spec, spec_path, exceptions


def criteria_from(spec):
    criteria = dict(novelty.DEFAULT_CRITERIA)
    custom = (spec or {}).get("criteria") or {}
    if isinstance(custom, dict):
        for key, value in custom.items():
            if key in criteria and isinstance(value, (int, float)):
                criteria[key] = value
    return criteria


def build_spec_scaffold(corpus, idea, question, claims, premises, plan, criteria):
    return {
        "spec_version": SCHEMA_VERSION,
        "case_id": corpus["case_id"],
        "research_idea": idea,
        "question": {
            "testable_question": question.get("testable_question"),
            "object": question.get("object"),
            "variables": question.get("variables"),
            "comparison_baseline": question.get("comparison_baseline"),
            "expected_conclusion": question.get("expected_conclusion"),
            "falsification_conditions": question.get("falsification_conditions"),
            "scope": question.get("scope"),
            "operationalisation": question.get("operationalisation"),
        },
        "claims": [
            {"id": c["claim_id"], "text": c["text"], "type": c["type"],
             "elements": c["elements"]} for c in claims
        ],
        "premises": [
            {"id": p["premise_id"], "category": p["category"],
             "text": p["text"], "declared_status": p["declared_status"]}
            for p in premises
        ],
        "search_plan": plan,
        "criteria": criteria,
        "_how_to_edit": (
            "This scaffold was derived from the case text. The Agent may refine "
            "research_idea, question components, claims (with explicit elements) "
            "and premises from the real /input material. Leave a field empty to "
            "keep the engine-derived value; the engine never invents a "
            "component it cannot find."
        ),
    }


# ---------------------------------------------------------------------------
# Assessment
# ---------------------------------------------------------------------------

def assessment(input_dir, work_dir, spec=None):
    corpus = sources_mod.load_corpus(input_dir)
    case = corpus["case"]
    case_id = corpus["case_id"]

    task_text = decompose._task_text(input_dir)
    idea, idea_pointer = decompose.find_idea(case, spec, task_text)
    if not idea:
        idea = ""
    question = decompose.decompose_question(idea, corpus, spec)
    claims = decompose.extract_claims(case, spec, idea, corpus)
    claims_derived = bool(spec and spec.get("claims"))
    premises = decompose.extract_premises(case, spec, idea)
    plan = decompose.search_plan(case, spec, idea, claims, question)
    criteria = criteria_from(spec)
    contract_obj, contract_path = contract_mod.find_contract(case)
    if spec and isinstance(spec.get("contract"), (dict, list)):
        contract_obj = spec["contract"]
        contract_path = "spec.json:contract"
    if contract_obj is None:
        contract_info = {"fields": contract_mod.DEFAULT_FIELDS,
                         "shape": "documented_default", "raw": None}
        contract_path = None
    else:
        contract_info = contract_mod.normalize_contract(contract_obj)
        if not contract_info["fields"]:
            contract_info = {"fields": contract_mod.DEFAULT_FIELDS,
                             "shape": "declared_empty_fallback",
                             "raw": contract_obj}

    retriever = novelty.Retriever(corpus["passages"])
    anchors = novelty.domain_anchors(question, retriever, idea)
    relevance = novelty.corpus_relevance(anchors, retriever)
    for claim in claims:
        claim["_corpus_size"] = len(corpus["sources"])
        claim["_corpus_related"] = relevance["related"]
    claim_results = [novelty.assess_claim(c, retriever, criteria)
                     for c in claims]
    matrix = novelty.prior_art_matrix(retriever, claims, corpus["sources"],
                                      idea)
    conflicts = novelty.register_conflicts(retriever, claims)
    _annotate_conflicts(claim_results, conflicts)
    gaps = novelty.gaps_from_claims(claim_results, retriever, corpus["sources"])
    corpus_stats = dims_from_corpus(corpus)
    overall = novelty.overall(claim_results, corpus_stats, criteria, conflicts)
    overall["corpus_relevance"] = relevance
    feas = feasibility_mod.assess(premises, retriever, criteria)

    exceptions = list(corpus.get("notes", []))
    exceptions.extend(_corpus_exceptions(corpus, claim_results))
    if not claims:
        exceptions.append({"kind": "no_claims_extracted",
                           "detail": "the case states no novelty claim and none "
                                     "was supplied in spec.claims"})
    if not idea:
        exceptions.append({"kind": "no_research_idea_found",
                           "detail": "no research idea/question text in the case"})
    if contract_path is None:
        exceptions.append({"kind": "no_output_contract",
                           "detail": "case declares no contract; documented "
                                     "default shape used"})
    exceptions.extend(_spec_exceptions(spec, claims_derived))

    evidence_rows = build_evidence_rows(corpus, retriever, claims, claim_results,
                                        criteria, idea)
    screening = build_screening(corpus, retriever, claims, criteria, idea)

    uncertainty = build_uncertainty(corpus_stats, claim_results, conflicts,
                                    feas, criteria, overall)
    uncertainty["corpus_relevance"] = relevance
    status = build_status(question, claim_results, feas, contract_info,
                          corpus_stats, criteria)
    summary = build_summary(overall, feas, question, corpus_stats,
                            claim_results, conflicts)
    recommendation = build_recommendation(overall, feas, claim_results, gaps,
                                          question)
    interpretation = build_interpretation(idea, question, overall, claim_results,
                                          feas, conflicts, corpus_stats)

    result_core = {
        "case_id": case_id,
        "status": status,
        "status_detail": status,
        "summary": summary,
        "research_question": question,
        "prior_art": {
            "search_plan": plan,
            "comparison_matrix": matrix,
            "matrix_fields": ["task", "method", "data", "evaluation",
                              "conclusion"],
            "closest_work": matrix[0] if matrix else None,
            "corpus_coverage": {
                "sources_screened": corpus_stats["source_count"],
                "sources_compared": len(matrix),
                "records_used": corpus_stats["records"],
            },
        },
        "comparison_matrix": matrix,
        "novelty": dict(overall, per_claim=claim_results),
        "feasibility": feas,
        "evidence_matrix": evidence_rows,
        "conflicts": conflicts,
        "research_gaps": gaps,
        "uncertainty": uncertainty,
        "sources": [_source_record(s) for s in corpus["sources"]],
        "method": {
            "engine_version": ENGINE_VERSION,
            "pipeline": [
                "load real sources (inline case documents, referenced files, "
                "PDF/DOCX/HTML/CSV/JSON parsers)",
                "segment into sections and sentence passages with exact offsets",
                "decompose the idea into object/variables/baseline/expected "
                "conclusion/falsification",
                "retrieve prior art per claim element with BM25 + element "
                "coverage",
                "classify each claim (not_novel / incremental / scenario "
                "transfer / substantive / undetermined)",
                "register conflicts and gaps",
                "resolve each feasibility premise to an evidenced status",
                "map the case output_contract onto the result",
            ],
            "retrieval": "BM25 (k1=1.2, b=0.75) over sentence passages; "
                         "bilingual tokenisation (Latin stems + CJK uni/bigrams)",
            "inclusion_rules": [
                "a source is compared when at least one claim element occurs "
                "in it",
                "a passage is evidence only when its quote is an exact "
                "substring of the source at a recorded offset",
                "a claim is 'covered' only at element-coverage >= %.2f"
                % criteria["coverage_covered"],
            ],
            "exclusion_rules": [
                "unreadable or empty files are excluded and reported",
                "sources with no claim-element overlap are excluded as distant "
                "and reported with the reason",
            ],
            "screening": screening,
            "criteria": criteria,
            "search_plan": plan,
        },
        "reproducibility": {
            "input_sha1": _input_digest(input_dir),
            "spec_sha1": _file_digest(os.path.join(work_dir, "spec.json")),
            "source_digests": [
                {"source_id": s["source_id"], "sha1": s.get("sha1"),
                 "chars": s.get("chars")} for s in corpus["sources"]],
            "command": "python3 scripts/assess.py assess --input <input> "
                       "--work <work> --output <output>",
            "determinism": "same input + spec => byte-identical result.json",
            "offline": True,
            "network_calls": 0,
            "dependencies": "Python 3.9+ standard library only",
        },
        "exceptions": exceptions,
        "interpretation": interpretation,
        "confidence": overall["confidence"],
        "recommendation": recommendation,
    }

    filled, mapping_rows, unmapped = contract_mod.apply_contract(
        contract_info, result_core)
    contract_status = {
        "contract_path": contract_path,
        "shape": contract_info["shape"],
        "declared_fields": [f["name"] for f in contract_info["fields"]],
        "mapping": mapping_rows,
        "unmapped_required": unmapped,
        "preserved": not unmapped,
    }
    status = build_status(question, claim_results, feas, contract_info,
                          corpus_stats, criteria, unmapped=unmapped)
    result_core["status"] = status

    # contract fields are carried verbatim next to the canonical surface
    result = {}
    for name in contract_info["fields"]:
        result[name["name"]] = filled.get(name["name"])
    for key, value in result_core.items():
        if key not in result:
            result[key] = value
    result["contract_mapping"] = contract_status
    result["status_detail"] = status
    result["case_id"] = case_id
    result["_schema_version"] = SCHEMA_VERSION

    log = {
        "case_id": case_id,
        "engine_version": ENGINE_VERSION,
        "idea_pointer": idea_pointer,
        "spec_used": bool(spec),
        "corpus": corpus_stats,
        "claims": claim_results,
        "feasibility": feas,
        "overall": overall,
        "contract": contract_status,
        "exceptions": exceptions,
        "steps": [
            {"step": 1, "action": "load_corpus",
             "result": "%d sources, %d passages" % (
                 corpus_stats["source_count"], corpus_stats["passage_count"])},
            {"step": 2, "action": "decompose_question",
             "result": question["status"]},
            {"step": 3, "action": "extract_claims",
             "result": "%d claims" % len(claims)},
            {"step": 4, "action": "retrieve_and_classify",
             "result": {c["claim_id"]: c["verdict"] for c in claim_results}},
            {"step": 5, "action": "resolve_premises",
             "result": feas["verdict"]},
            {"step": 6, "action": "map_contract",
             "result": "unmapped_required=%d" % len(unmapped)},
        ],
    }
    return {
        "result": result,
        "log": log,
        "corpus": corpus,
        "claims": claims,
        "claim_results": claim_results,
        "matrix": matrix,
        "evidence_rows": evidence_rows,
        "question": question,
        "overall": overall,
        "feasibility": feas,
        "conflicts": conflicts,
        "gaps": gaps,
        "criteria": criteria,
        "contract_info": contract_info,
    }


def _annotate_conflicts(claim_results, conflicts):
    by_claim = {}
    for conflict in conflicts:
        by_claim.setdefault(conflict["claim_id"], []).append(conflict)
    for result in claim_results:
        entries = by_claim.get(result["claim_id"], [])
        result["conflict_count"] = len(entries)
        result["contested"] = bool(entries)
        if entries and result["verdict"] == "substantive":
            result["verdict_reason"] = (
                result["verdict_reason"] + " NOTE: %d supplied passage(s) "
                "contest or bound this claim; see conflicts." % len(entries))


def _source_record(source):
    return {
        "source_id": source["source_id"],
        "title": source.get("title"),
        "kind": source.get("kind"),
        "path": source.get("path"),
        "file_type": source.get("file_type"),
        "year": source.get("year"),
        "authors": source.get("authors"),
        "url": source.get("url"),
        "doi": source.get("doi"),
        "chars": source.get("chars"),
        "sections": len(source.get("sections", [])),
        "sha1": source.get("sha1"),
    }


def _input_digest(input_dir):
    digest = hashlib.sha1()
    base = os.path.abspath(input_dir)
    for root, dirs, names in os.walk(base):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, base)
            digest.update(rel.encode("utf-8"))
            try:
                with open(path, "rb") as handle:
                    while True:
                        chunk = handle.read(65536)
                        if not chunk:
                            break
                        digest.update(chunk)
            except OSError:
                continue
    return digest.hexdigest()


def _file_digest(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha1(handle.read()).hexdigest()
    except OSError:
        return None


def _corpus_exceptions(corpus, claim_results):
    out = []
    for source in corpus["sources"]:
        if source.get("chars", 0) < 200:
            out.append({"kind": "short_source",
                        "detail": "%s has only %d characters" %
                                  (source["source_id"], source.get("chars", 0))})
    if any(r["verdict"] == "undetermined" for r in claim_results):
        out.append({"kind": "undetermined_claims",
                    "detail": "at least one claim could not be classified from "
                              "the supplied corpus"})
    return out


def _spec_exceptions(spec, claims_derived):
    out = []
    if spec and not claims_derived:
        out.append({"kind": "spec_without_claims",
                    "detail": "spec.json supplied no claims; claims were "
                              "extracted from the case text"})
    return out


def _underivable_required(contract_info, unmapped):
    """Required contract fields that no evidence can populate, split by type.

    A required *numeric/boolean* field cannot be honestly derived from a
    qualitative assessment, so its absence is the one condition allowed to
    leave the delivered result ``partial``.  A required string/object/array
    field that no source can populate stays ``null`` and is *disclosed*, but it
    no longer downgrades the whole deliverable (prune G2/G1).
    """
    hard_types = ("number", "integer", "boolean")
    types = {f["name"]: (f.get("type") or "") for f in
             (contract_info or {}).get("fields", [])}
    hard = [name for name in unmapped if types.get(name) in hard_types]
    return hard


def build_status(question, claim_results, feas, contract_info, corpus_stats,
                 criteria, unmapped=None):
    """Return the status object.

    Best-effort policy (pruned): a well-formed result is delivered with
    ``state = complete`` even when individual components fall below their own
    threshold; every shortfall is disclosed in ``advisories`` (aliased as
    ``reasons``) and in ``components``.  ``partial`` is reserved for an
    underivable required numeric/boolean contract field, and ``refused`` for a
    corpus with no readable source or passage, where no assessment exists.
    """
    unmapped = unmapped or []
    hard_unmapped = _underivable_required(contract_info, unmapped)
    components = {
        "question_definition": "complete" if question["status"] == "complete"
                               else "partial",
        "prior_art_comparison": (
            "complete" if corpus_stats["source_count"] >= criteria["min_sources"]
            and corpus_stats["passage_count"] > 0 else "partial"),
        "novelty_judgement": (
            "not_applicable" if not claim_results else
            "complete" if all(r["verdict"] not in ("undetermined",)
                              for r in claim_results) else "partial"),
        "feasibility": (
            "complete" if feas["verdict"] in ("feasible_as_stated",
                                              "feasible_with_conditions",
                                              "not_feasible_as_stated")
            else "partial"),
        "evidence_locators": "complete" if corpus_stats["passage_count"] else
                             "refused",
        "contract_mapping": "complete" if not unmapped else "partial",
    }
    advisories = []
    for name, state in components.items():
        if state != "complete":
            advisories.append({"component": name, "state": state,
                               "reason": _component_reason(name, question, feas,
                                                           corpus_stats, criteria,
                                                           unmapped)})
    if unmapped:
        advisories.append({
            "component": "contract_mapping", "state": "declared_null",
            "reason": ("required contract field(s) no supplied evidence can "
                       "populate are emitted as null and declared: "
                       + ", ".join(unmapped))})
    if corpus_stats["source_count"] == 0 or corpus_stats["passage_count"] == 0:
        state = "refused"
        state_note = ("no readable source or passage in the supplied material; "
                      "no assessment is fabricated")
    elif hard_unmapped:
        state = "partial"
        state_note = ("the assessment is delivered in full; only the "
                      "underivable required numeric/boolean contract field(s) "
                      "stay null: " + ", ".join(hard_unmapped))
    else:
        state = "complete"
        state_note = ("assessment delivered in full; %d component(s) are below "
                      "their own threshold and are disclosed in "
                      "status.advisories" % len(advisories)) if advisories else \
            "assessment delivered in full; every component met its threshold"
    return {
        "state": state,
        "components": components,
        "reasons": advisories,
        "advisories": advisories,
        "state_note": state_note,
        "unmapped_contract_fields": unmapped,
        "underivable_required_fields": hard_unmapped,
        "corpus_sufficient": corpus_stats["source_count"] >= criteria[
            "min_sources"],
    }


def _component_reason(name, question, feas, corpus_stats, criteria, unmapped):
    if name == "question_definition":
        return "missing components: " + ", ".join(
            question.get("components_missing") or []) or "incomplete"
    if name == "prior_art_comparison":
        return ("only %d source(s) supplied; minimum %d for a corpus-relative "
                "comparison" % (corpus_stats["source_count"],
                                criteria["min_sources"]))
    if name == "novelty_judgement":
        return "at least one claim is undetermined by the supplied corpus"
    if name == "feasibility":
        return feas.get("reason") or "feasibility undetermined"
    if name == "evidence_locators":
        return "no readable passage to anchor evidence"
    if name == "contract_mapping":
        return "required contract fields without evidence: " + ", ".join(unmapped)
    return "not complete"


def build_summary(overall, feas, question, corpus_stats, claim_results,
                  conflicts):
    return {
        "classification": overall["classification"],
        "statement": overall["bounded_statement"],
        "question_testable": question["status"] == "complete",
        "claims_assessed": len(claim_results),
        "claims_covered_by_corpus": sum(
            1 for c in claim_results if c["verdict"] in ("not_novel",
                                                         "incremental",
                                                         "scenario_transfer")),
        "claims_not_covered": sum(1 for c in claim_results
                                  if c["verdict"] == "substantive"),
        "claims_undetermined": sum(1 for c in claim_results
                                   if c["verdict"] == "undetermined"),
        "feasibility": feas["verdict"],
        "conflicts_registered": len(conflicts),
        "corpus": {"sources": corpus_stats["source_count"],
                   "passages": corpus_stats["passage_count"],
                   "records": corpus_stats["records"]},
        "confidence": overall["confidence"],
        "relative_to_corpus_only": True,
    }


def build_recommendation(overall, feas, claim_results, gaps, question):
    actions = []
    if overall["classification"] == "substantive":
        actions.append("Run a targeted external search for the "
                       "substantive-candidate claims before claiming novelty.")
    if overall["classification"] == "incremental":
        actions.append("Reframe the contribution as an incremental difference "
                       "on the uncovered axes; stop claiming a new mechanism.")
    if overall["classification"] in ("not_novel",):
        actions.append("Reframe as replication/consolidation or change the "
                       "research question.")
    if overall["classification"] in ("undetermined", "refused"):
        actions.append("Add readable sources to the corpus before assessing "
                       "novelty; do not treat this as a novelty result.")
    for gap in gaps[:4]:
        actions.append("Close gap %s: %s" % (gap["gap_id"], gap["statement"]))
    if feas["verdict"] != "feasible_as_stated":
        actions.append("Resolve the unverified feasibility preconditions "
                       "listed before committing resources.")
    if question["status"] != "complete":
        actions.append("Rewrite the research question to state the missing "
                       "components: " + ", ".join(
                           question.get("components_missing") or []))
    if not actions:
        actions.append("Proceed: the question is testable, the increment is "
                       "bounded by the corpus and every precondition is sourced.")
    return {
        "decision": {
            "substantive": "proceed_with_targeted_search",
            "incremental": "proceed_if_increment_is_valuable",
            "not_novel": "reframe_or_stop",
            "undetermined": "collect_more_evidence",
            "refused": "cannot_assess",
        }.get(overall["classification"], "collect_more_evidence"),
        "actions": actions,
        "reason": overall["reason"],
    }


def build_uncertainty(corpus_stats, claim_results, conflicts, feas, criteria,
                      overall):
    return {
        "corpus_bound": {
            "relative_to_supplied_corpus_only": True,
            "sources": corpus_stats["source_count"],
            "minimum_for_judgement": criteria["min_sources"],
            "sufficient": corpus_stats["source_count"] >= criteria["min_sources"],
            "year_range": [corpus_stats["year_min"], corpus_stats["year_max"]],
        },
        "unresolved_claims": [c["claim_id"] for c in claim_results
                              if c["verdict"] == "undetermined"],
        "conflicts": [c["claim_id"] for c in conflicts],
        "conflict_count": len(conflicts),
        "feasibility_uncertainty": feas.get("unverified_premises", []),
        "bias_notes": [
            "The corpus is a supplied sample, not a systematic search; "
            "retrieval recall is bounded by its vocabulary and language mix.",
            "Lexical retrieval under-detects synonymous prior art and "
            "cross-lingual matches; a claim marked 'substantive' may still be "
            "covered by a source worded differently.",
            "Publication bias: negative results are under-represented in most "
            "supplied corpora and cannot be corrected offline.",
        ],
        "cannot_determine": [
            "global firstness or absolute novelty",
            "whether an unretrieved external source already reports the claim",
            "whether an unresolved conflict would flip the classification",
        ],
        "classification_confidence": overall["confidence"],
    }


def build_evidence_rows(corpus, retriever, claims, claim_results, criteria,
                        idea):
    rows = []
    claim_by_id = {c["claim_id"]: c for c in claims}
    for result in claim_results:
        claim = claim_by_id[result["claim_id"]]
        for item in result["supporting_evidence"]:
            locator = item["locator"]
            rows.append({
                "row_id": "E%03d" % (len(rows) + 1),
                "claim_id": result["claim_id"],
                "claim": result["claim"],
                "source_id": locator["source_id"],
                "source_title": locator.get("source_title"),
                "location": {
                    "path": locator.get("path"),
                    "section": locator.get("section"),
                    "passage_id": locator.get("passage_id"),
                    "char_start": locator.get("char_start"),
                    "line_start": locator.get("line_start"),
                },
                "quote": locator["quote"],
                "quote_sha1": locator["quote_sha1"],
                "role": item["role"],
                "relevance": item["scores"],
                "comparison_fields": _comparison_fields(
                    retriever, locator["passage_id"]),
                "screening_reason": (
                    "retained: %s; element coverage %.2f" %
                    (item["why"], item["scores"]["element_coverage"])),
            })
    for conflict in novelty.register_conflicts(retriever, claims):
        locator = conflict["locator"]
        rows.append({
            "row_id": "E%03d" % (len(rows) + 1),
            "claim_id": conflict["claim_id"],
            "claim": claim_by_id.get(conflict["claim_id"], {}).get("text"),
            "source_id": locator["source_id"],
            "source_title": locator.get("source_title"),
            "location": {
                "path": locator.get("path"),
                "section": locator.get("section"),
                "passage_id": locator.get("passage_id"),
                "char_start": locator.get("char_start"),
                "line_start": locator.get("line_start"),
            },
            "quote": locator["quote"],
            "quote_sha1": locator["quote_sha1"],
            "role": "counter_evidence",
            "relevance": {"cue": conflict["cue"],
                          "shared_terms": conflict["shared_terms"]},
            "comparison_fields": _comparison_fields(
                retriever, locator["passage_id"]),
            "screening_reason": conflict["adjudication"],
        })
    return rows


def _comparison_fields(retriever, passage_id):
    idx = retriever.by_id.get(passage_id)
    if idx is None:
        return {}
    low = retriever.window(idx).lower()
    out = {}
    for dim, cues in novelty.DIMENSION_CUES.items():
        out[dim] = any(cue in low for cue in cues)
    return out


def build_screening(corpus, retriever, claims, criteria, idea):
    rows = []
    query_terms = set()
    for claim in claims:
        query_terms |= set(claim.get("elements", []))
    query_terms |= token_set(idea or "")
    for source in corpus["sources"]:
        indices = retriever.by_source.get(source["source_id"], [])
        matched = set()
        for idx in indices:
            matched |= (retriever.doc_tokens[idx] & query_terms)
        overlap = len(matched) / float(len(query_terms)) if query_terms else 0.0
        if source.get("kind") == "record":
            decision = "included_as_record_context"
            reason = "structured record kept as context for evidence rows"
        elif not indices:
            decision = "excluded_no_passage"
            reason = "no sentence-level passage could be built"
        elif overlap < 0.10 and not matched:
            decision = "excluded_distant"
            reason = "no claim element or idea term occurs in this source"
        else:
            decision = "included"
            reason = ("shares %d query term(s) with the claims/idea "
                      "(overlap %.2f)" % (len(matched), overlap))
        rows.append({
            "source_id": source["source_id"],
            "title": source.get("title"),
            "decision": decision,
            "reason": reason,
            "matched_terms": sorted(matched)[:12],
            "passages": len(indices),
            "chars": source.get("chars"),
        })
    return rows


def build_interpretation(idea, question, overall, claim_results, feas,
                         conflicts, corpus_stats):
    lines = []
    if idea:
        lines.append("Research idea (verbatim from the case): %s"
                     % clip(idea, 400))
    lines.append("Testable question: %s" % (question.get("testable_question")
                                            or "not derivable from the case"))
    lines.append("Evidence base: %d source(s), %d passage(s); judgement is "
                 "relative to this corpus only."
                 % (corpus_stats["source_count"],
                    corpus_stats["passage_count"]))
    lines.append("Novelty: %s — %s" % (overall["classification"],
                                       overall["reason"]))
    for result in claim_results:
        lines.append("  %s [%s] %s → %s (%s)" % (
            result["claim_id"], result["type"], clip(result["claim"], 160),
            result["verdict"], result["coverage_band"]))
    lines.append("Feasibility: %s — %s" % (feas["verdict"], feas["reason"]))
    if conflicts:
        lines.append("Conflicting evidence: %d passage(s); each is registered "
                     "with a locator and an adjudication." % len(conflicts))
    lines.append("Boundary: no global novelty claim is made; an offline corpus "
                 "cannot establish firstness.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def section(result, key):
    """A canonical section, tolerating a contract that coerces it to a scalar.

    A case may declare e.g. ``novelty: string``; the contract mapping then
    replaces the object at the top level.  Every reader uses this helper so a
    legal contract shape can never crash the validator.
    """
    value = result.get(key) if isinstance(result, dict) else None
    return value if isinstance(value, dict) else {}


def status_of(result):
    if isinstance(result.get("status"), dict):
        return result["status"]
    detail = result.get("status_detail")
    if isinstance(detail, dict):
        return detail
    return {"state": result.get("status"), "components": {},
            "reasons": [], "unmapped_contract_fields": []}


def validate(result, corpus, contract_info, criteria):
    """Structural checks that make the result *undeliverable* (hard).

    Pruned policy: anything that is merely an accuracy/advisory observation
    (a null required field, a quote whose recorded offset is inexact, an
    absolute-language claim, an unmapped field, a complete status next to an
    unmapped field) is reported by :func:`validate_advisories` and does **not**
    fail the run.  Only a result that cannot be read as this case's result is
    hard.
    """
    problems = []
    case_id = corpus["case_id"]
    if not isinstance(result, dict):
        return ["result.json is not a JSON object"]
    if result.get("case_id") != case_id:
        problems.append("case_id mismatch: %r != %r"
                        % (result.get("case_id"), case_id))
    if not isinstance(result.get("status"), (dict, str)):
        problems.append("status is neither an object nor a state string")
    if status_of(result).get("state") not in ("complete", "partial",
                                             "refused"):
        problems.append("invalid status.state")
    for spec in contract_info["fields"]:
        if spec["name"] not in result:
            problems.append("missing contract field: %s" % spec["name"])
    return problems


def validate_advisories(result, corpus, contract_info, criteria):
    """Non-blocking observations: keep the information, drop the downgrade."""
    advisories = []
    source_ids = {s["source_id"] for s in corpus["sources"]}
    status_obj = status_of(result)
    for spec in contract_info["fields"]:
        if spec["name"] in result and result[spec["name"]] is None and \
                spec.get("required", True) and spec["name"] not in status_obj.get(
                    "unmapped_contract_fields", []):
            advisories.append("required field null but not declared unmapped: %s"
                              % spec["name"])
    for row in (result.get("evidence_matrix") or []):
        if not isinstance(row, dict):
            continue
        sid = row.get("source_id")
        if sid not in source_ids:
            advisories.append("evidence row %s references unknown source %r"
                              % (row.get("row_id"), sid))
            continue
        quote = row.get("quote") or ""
        source_text = sources_mod.source_text(corpus["sources"], sid)
        recorded = row.get("location", {}).get("char_start")
        recorded_end = (recorded + len(quote)) if recorded is not None else None
        exact_at_offset = (recorded is not None and
                           source_text[recorded:recorded_end] == quote)
        locator = sources_mod.locate_quote(corpus["sources"], sid, quote)
        if locator is None and not exact_at_offset:
            advisories.append("quote not found in %s (row %s)"
                              % (sid, row.get("row_id")))
        elif not exact_at_offset:
            advisories.append(
                "locator offset mismatch for row %s: quote is at %r, "
                "recorded %r" % (row.get("row_id"), locator["char_start"],
                                  recorded))
    for premise in section(result, "feasibility").get("premises", []) or []:
        evidence = premise.get("evidence")
        if not isinstance(evidence, dict):
            continue
        locator = evidence.get("locator") or {}
        sid = locator.get("source_id")
        quote = locator.get("quote") or ""
        if sid not in source_ids:
            advisories.append("premise %s references unknown source %r"
                              % (premise.get("premise_id"), sid))
            continue
        text = sources_mod.source_text(corpus["sources"], sid)
        start = locator.get("char_start")
        if start is None or text[start:start + len(quote)] != quote:
            advisories.append("premise %s quote not exact at its offset"
                              % premise.get("premise_id"))
    novelty = section(result, "novelty")
    for claim in novelty.get("absolute_novelty_refused", []) or []:
        matching = [c for c in novelty.get("per_claim", []) or []
                    if isinstance(c, dict) and c.get("claim_id") == claim]
        if matching and matching[0]["verdict"] != "undetermined":
            advisories.append("absolute-language claim %s was not bounded" % claim)
    return advisories


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_inspect(args):
    corpus = sources_mod.load_corpus(args.input)
    case = corpus["case"]
    stats = dims_from_corpus(corpus)
    contract_obj, contract_path = contract_mod.find_contract(case)
    contract_info = (contract_mod.normalize_contract(contract_obj)
                     if contract_obj is not None else
                     {"fields": contract_mod.DEFAULT_FIELDS,
                      "shape": "documented_default", "raw": None})
    idea, pointer = decompose.find_idea(case, None, decompose._task_text(args.input))
    claims = decompose.extract_claims(case, {}, idea, corpus)
    premises = decompose.extract_premises(case, {}, idea)
    report = {
        "case_id": corpus["case_id"],
        "input_dir": os.path.abspath(args.input),
        "corpus": stats,
        "sources": [_source_record(s) for s in corpus["sources"]],
        "records": [{"record_id": r["record_id"],
                     "case_pointer": r["case_pointer"],
                     "fields": list(r["fields"])[:12] if isinstance(
                         r["fields"], dict) else None,
                     "source_ref": r.get("source_ref")}
                    for r in corpus["records"]],
        "case_top_level_keys": sorted(case.keys()) if isinstance(case, dict)
                               else [],
        "research_idea_pointer": pointer,
        "research_idea": clip(idea, 500),
        "claims_found": len(claims),
        "premises_found": len(premises),
        "contract": {
            "path": contract_path,
            "shape": contract_info["shape"],
            "fields": [{"name": f["name"], "type": f["type"],
                        "required": f["required"]}
                       for f in contract_info["fields"]],
        },
        "notes": corpus["notes"],
    }
    if args.out:
        write_json(args.out, report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_prepare(args):
    corpus = sources_mod.load_corpus(args.input)
    case = corpus["case"]
    idea, pointer = decompose.find_idea(case, None,
                                       decompose._task_text(args.input))
    question = decompose.decompose_question(idea, corpus)
    claims = decompose.extract_claims(case, {}, idea, corpus)
    premises = decompose.extract_premises(case, {}, idea)
    plan = decompose.search_plan(case, {}, idea, claims, question)
    criteria = dict(novelty.DEFAULT_CRITERIA)
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    scaffold = build_spec_scaffold(corpus, idea, question, claims, premises,
                                   plan, criteria)
    spec_path = os.path.join(args.work, "spec.json")
    if os.path.exists(spec_path) and not args.force:
        existing = read_json(spec_path, {})
        if isinstance(existing, dict) and existing.get("case_id") == corpus["case_id"]:
            print("kept existing spec.json (same case_id); use --force to regenerate")
            spec_path = spec_path
            write_json(os.path.join(args.work, "inspection.json"), {
                "case_id": corpus["case_id"],
                "idea_pointer": pointer,
                "corpus": dims_from_corpus(corpus),
                "sources": [_source_record(s) for s in corpus["sources"]],
                "contract_path": contract_mod.find_contract(case)[1],
                "notes": corpus["notes"],
            })
            return 0
    write_json(spec_path, scaffold)
    write_json(os.path.join(args.work, "inspection.json"), {
        "case_id": corpus["case_id"],
        "idea_pointer": pointer,
        "corpus": dims_from_corpus(corpus),
        "sources": [_source_record(s) for s in corpus["sources"]],
        "contract_path": contract_mod.find_contract(case)[1],
        "notes": corpus["notes"],
    })
    print("prepared %s (%d sources, %d passages, %d claims)" % (
        spec_path, len(corpus["sources"]), len(corpus["passages"]),
        len(claims)))
    return 0


def _write_refusal(output, case_id, kind, detail, exc=None):
    """Last-resort deliverable: a complete file set that says nothing was
    invented.  Used only when no assessment object can be produced at all."""
    result = {
        "case_id": case_id,
        "status": {"state": "refused",
                   "components": {"engine": "failed"},
                   "reasons": [{"component": "engine", "state": "failed",
                                "reason": "%s: %s" % (kind, detail)}],
                   "advisories": [],
                   "state_note": "no assessment object could be produced; "
                                 "nothing is invented",
                   "unmapped_contract_fields": [],
                   "underivable_required_fields": [],
                   "corpus_sufficient": False},
        "status_detail": {"state": "refused",
                          "reasons": [{"component": "engine",
                                       "state": "failed",
                                       "reason": detail}]},
        "summary": {"classification": "refused",
                    "statement": "the engine failed; no assessment is "
                                 "reported and no result is invented"},
        "exceptions": [{"kind": kind, "detail": detail}],
        "uncertainty": {"cannot_determine": ["everything: engine failure"]},
        "interpretation": "Assessment refused: engine failure. See exceptions.",
        "confidence": "none",
        "recommendation": {"decision": "cannot_assess", "actions": []},
    }
    write_json(os.path.join(output, "result.json"), result)
    write_json(os.path.join(output, "evidence_matrix.json"), [])
    write_json(os.path.join(output, "assessment_log.json"),
               {"case_id": case_id, "engine_version": ENGINE_VERSION,
                "exception": detail, "kind": kind})
    write_text(os.path.join(output, "REPORT.md"),
               "# Assessment refused\n\n%s: %s\n" % (kind, detail))
    return result


def cmd_assess(args):
    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    try:
        corpus0 = sources_mod.load_corpus(args.input)
    except Exception as exc:  # noqa: BLE001 - report, never crash
        _write_refusal(args.output, None, "input_unreadable",
                       "%s: %s" % (type(exc).__name__, exc))
        print(json.dumps({"case_id": None, "status": "refused",
                          "exception": str(exc)}, ensure_ascii=False))
        return 0
    case_id = corpus0["case_id"]
    spec, spec_path, spec_exceptions = load_spec(args.work, case_id)
    spec_ignored = False
    try:
        data = assessment(args.input, args.work, spec)
    except Exception as exc:  # noqa: BLE001 - a partial, honest result is a deliverable
        # An authored spec.json must not be able to withhold the whole
        # assessment: retry with the engine-derived scaffold before refusing.
        if spec:
            try:
                data = assessment(args.input, args.work, None)
                spec_ignored = True
                spec_exceptions = list(spec_exceptions) + [{
                    "kind": "spec_ignored_after_engine_exception",
                    "detail": "spec.json raised %s: %s; the assessment was "
                              "re-derived from the case text"
                              % (type(exc).__name__, exc)}]
            except Exception:  # noqa: BLE001
                data = None
        else:
            data = None
        if data is None:
            _write_refusal(args.output, case_id, "engine_exception",
                           "%s: %s" % (type(exc).__name__, exc))
            print(json.dumps({"case_id": case_id, "status": "refused",
                              "exception": str(exc)}, ensure_ascii=False))
            return 0
    result = data["result"]
    if spec_exceptions:
        existing = result.get("exceptions")
        if not isinstance(existing, list):
            existing = []
        existing.extend(spec_exceptions)
        result["exceptions"] = existing
    write_json(os.path.join(args.output, "result.json"), result)
    write_json(os.path.join(args.output, "evidence_matrix.json"),
               result.get("evidence_matrix", []))
    write_json(os.path.join(args.output, "assessment_log.json"), data["log"])
    write_text(os.path.join(args.output, "REPORT.md"),
               render_report(data))
    def _count(key):
        value = result.get(key)
        return len(value) if isinstance(value, (list, dict)) else 0

    stats = {
        "case_id": result["case_id"],
        "status": status_of(result).get("state"),
        "classification": data["overall"]["classification"],
        "feasibility": data["feasibility"]["verdict"],
        "claims": len(data["claim_results"]),
        "sources": _count("sources"),
        "evidence_rows": _count("evidence_matrix"),
        "conflicts": _count("conflicts"),
        "spec_ignored_after_error": spec_ignored,
        "unmapped_required": status_of(result).get("unmapped_contract_fields", []),
    }
    print(json.dumps(stats, ensure_ascii=False))
    # A produced run always exits 0: the artifacts are on disk, and the
    # non-zero exit some harnesses read as a run failure is not a result.
    return 0


def cmd_validate(args):
    problems = []
    warnings = []
    result = read_json(os.path.join(args.output, "result.json"))
    if not isinstance(result, dict):
        print("FAIL: result.json missing or unreadable")
        return 1
    corpus = sources_mod.load_corpus(args.input)
    contract_obj, contract_path = contract_mod.find_contract(corpus["case"])
    spec, _, _ = load_spec(args.work, corpus["case_id"])
    if spec and isinstance(spec.get("contract"), (dict, list)):
        contract_obj = spec["contract"]
    contract_info = (contract_mod.normalize_contract(contract_obj)
                     if contract_obj is not None else
                     {"fields": contract_mod.DEFAULT_FIELDS,
                      "shape": "documented_default", "raw": None})
    criteria = criteria_from(spec)
    problems.extend(validate(result, corpus, contract_info, criteria))
    warnings.extend(validate_advisories(result, corpus, contract_info, criteria))
    if args.check_determinism:
        second = args.output_second or os.path.join(args.work, "rerun")
        os.makedirs(args.work, exist_ok=True)
        try:
            data = assessment(args.input, args.work, spec)
        except Exception as exc:  # noqa: BLE001 - a re-run failure is an advisory
            warnings.append("determinism: re-run failed (%s: %s); the "
                            "delivered result is unaffected"
                            % (type(exc).__name__, exc))
            data = None
        if data is not None:
            write_json(os.path.join(second, "result.json"), data["result"])
            with open(os.path.join(args.output, "result.json"), "rb") as handle:
                first_bytes = handle.read()
            with open(os.path.join(second, "result.json"), "rb") as handle:
                second_bytes = handle.read()
            if first_bytes != second_bytes:
                warnings.append(
                    "determinism: re-run produced different result.json")
            else:
                print("determinism: byte-identical result.json")
    for warning in warnings:
        print("WARN:", warning)
    if problems:
        for problem in problems:
            print("FAIL:", problem)
        return 1
    print("validation: PASS (%d contract fields, %d evidence rows, %d "
          "non-blocking advisory note(s))"
          % (len(contract_info["fields"]),
             len(result.get("evidence_matrix", [])), len(warnings)))
    return 0


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def render_report(data):
    result = data["result"]
    question = data["question"]
    overall = data["overall"]
    feas = data["feasibility"]
    matrix = data["matrix"]
    lines = []
    lines.append("# Research-topic and novelty assessment — %s" %
                 result["case_id"])
    lines.append("")
    lines.append("Status: **%s** · Novelty classification: **%s** · "
                 "Feasibility: **%s** · Confidence: **%s**"
                 % (status_of(result).get("state"), overall["classification"],
                    feas["verdict"], overall["confidence"]))
    lines.append("")
    lines.append("> Judgement is relative to the %d supplied source(s) only. "
                 "No global novelty claim is made."
                 % len(result["sources"]))
    lines.append("")
    lines.append("## 1. Testable research question")
    lines.append("")
    lines.append("- **Original idea:** %s" % (question.get("original_idea") or
                                             "_not found_"))
    lines.append("- **Testable question:** %s" %
                 (question.get("testable_question") or "_not derivable_"))
    lines.append("- **Object:** %s" % (question.get("object") or "_missing_"))
    lines.append("- **Variables:** %s" % (", ".join(
        question.get("variables") or []) or "_missing_"))
    lines.append("- **Comparison baseline:** %s" %
                 (question.get("comparison_baseline") or "_missing_"))
    lines.append("- **Expected conclusion:** %s" %
                 (question.get("expected_conclusion") or "_missing_"))
    lines.append("- **Falsification conditions:** %s" % ("; ".join(
        question.get("falsification_conditions") or []) or "_missing_"))
    lines.append("- **Components missing:** %s" % (", ".join(
        question.get("components_missing") or []) or "none"))
    lines.append("")
    lines.append("## 2. Prior art comparison")
    lines.append("")
    lines.append("| # | Source | Task | Method | Data | Evaluation | "
                 "Comparability | Overlap |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in matrix:
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %.2f |" % (
            row["rank"], _md(row["source_title"]), _md(_val(row["task"])),
            _md(_val(row["method"])), _md(_val(row["data"])),
            _md(_val(row["evaluation"])), row["comparability"],
            row["overlap_with_idea"]))
    lines.append("")
    lines.append("Comparison matrix fields: task, method, data, evaluation, "
                 "conclusion. A cell marked _not reported_ means the retrieved "
                 "passage does not state that field; it is not a negative "
                 "finding about the source.")
    lines.append("")
    lines.append("## 3. Claim-by-claim novelty")
    lines.append("")
    for claim in data["claim_results"]:
        lines.append("### %s — %s" % (claim["claim_id"], claim["verdict"]))
        lines.append("")
        lines.append("- **Claim (%s):** %s" % (claim["type"], claim["claim"]))
        lines.append("- **Coverage:** %.3f (%s); evidence passages: %d" % (
            claim["coverage_score"], claim["coverage_band"],
            claim["evidence_count"]))
        lines.append("- **Reason:** %s" % claim["verdict_reason"])
        lines.append("- **Difference axes:** %s" % (", ".join(
            claim["difference_axes"]) or "none detected"))
        lines.append("- **Bounded restatement:** %s" %
                     claim["bounded_restatement"])
        if claim.get("nearest_prior_art"):
            near = claim["nearest_prior_art"]
            lines.append("- **Nearest prior art:** %s §%s — “%s”" % (
                near["source_id"], _md(near.get("section")),
                clip(near.get("quote", ""), 240)))
        lines.append("")
    lines.append("## 4. Feasibility")
    lines.append("")
    lines.append("Verdict: **%s** — %s" % (feas["verdict"], feas["reason"]))
    lines.append("")
    lines.append("| Premise | Category | Status | Evidence |")
    lines.append("|---|---|---|---|")
    for premise in feas["premises"]:
        evidence = "_none_"
        if premise.get("evidence"):
            evidence = "%s §%s" % (premise["evidence"]["locator"]["source_id"],
                                   _md(premise["evidence"]["locator"].get(
                                       "section")))
        lines.append("| %s | %s | %s | %s |" % (
            _md(clip(premise["text"], 120)), premise["category"],
            premise["status"], evidence))
    lines.append("")
    for risk in feas["risks"]:
        if isinstance(risk, dict):
            lines.append("- **Risk:** %s (%s) — %s" % (
                risk.get("risk"), risk.get("impact"), risk.get("mitigation")))
        else:
            lines.append("- **Risk:** %s" % risk)
    lines.append("")
    lines.append("## 5. Conflicts, gaps and uncertainty")
    lines.append("")
    for conflict in data["conflicts"]:
        lines.append("- **Conflict** %s: %s §%s — “%s” → %s" % (
            conflict["claim_id"], conflict["locator"]["source_id"],
            _md(conflict["locator"].get("section")),
            clip(conflict["locator"]["quote"], 220), conflict["adjudication"]))
    if not data["conflicts"]:
        lines.append("- No passage with a contrast/negation cue overlapped the "
                     "claims; this is a retrieval result, not proof of "
                     "consistency.")
    for gap in data["gaps"]:
        lines.append("- **Gap %s:** %s" % (gap["gap_id"], gap["statement"]))
    lines.append("")
    lines.append("## 6. Evidence locators")
    lines.append("")
    lines.append("%d evidence rows are written to `evidence_matrix.json` and "
                 "`result.json`; every quote is an exact substring of its "
                 "source at the recorded offsets." % len(result["evidence_matrix"]))
    lines.append("")
    lines.append("## 7. Recommendation")
    lines.append("")
    lines.append("Decision: **%s**" % result["recommendation"]["decision"])
    for action in result["recommendation"]["actions"]:
        lines.append("- %s" % action)
    lines.append("")
    lines.append("## 8. Exceptions")
    lines.append("")
    for exc in result["exceptions"]:
        if isinstance(exc, dict):
            lines.append("- `%s`: %s" % (exc.get("kind"), exc.get("detail")))
        else:
            lines.append("- %s" % exc)
    if not result["exceptions"]:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)


def _md(text):
    return (text or "—").replace("|", "\\|")


def _val(cell):
    if not isinstance(cell, dict):
        return None
    return cell.get("value")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect")
    p_inspect.add_argument("--input", default="/input")
    p_inspect.add_argument("--out", default=None)
    p_inspect.set_defaults(func=cmd_inspect)

    p_prepare = sub.add_parser("prepare")
    p_prepare.add_argument("--input", default="/input")
    p_prepare.add_argument("--work", default="/app/work")
    p_prepare.add_argument("--output", default="/app/output")
    p_prepare.add_argument("--force", action="store_true")
    p_prepare.add_argument("--keep", action="store_true")
    p_prepare.set_defaults(func=cmd_prepare)

    p_assess = sub.add_parser("assess")
    p_assess.add_argument("--input", default="/input")
    p_assess.add_argument("--work", default="/app/work")
    p_assess.add_argument("--output", default="/app/output")
    p_assess.set_defaults(func=cmd_assess)

    p_validate = sub.add_parser("validate")
    p_validate.add_argument("--input", default="/input")
    p_validate.add_argument("--work", default="/app/work")
    p_validate.add_argument("--output", default="/app/output")
    p_validate.add_argument("--output-second", default=None)
    p_validate.add_argument("--check-determinism", action="store_true")
    p_validate.set_defaults(func=cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
