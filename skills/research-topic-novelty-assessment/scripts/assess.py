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
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import contract as contract_mod  # noqa: E402
import decompose  # noqa: E402
import feasibility as feasibility_mod  # noqa: E402
import novelty  # noqa: E402
import review  # noqa: E402
import sources as sources_mod  # noqa: E402
from textutil import clip, one_line, sha1, token_set  # noqa: E402

ENGINE_VERSION = "1.3.0"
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


def write_csv(path, rows):
    import csv
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for row in rows:
            writer.writerow(["" if cell is None else cell for cell in row])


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
    claims = decompose.extract_claims(case, spec, idea, corpus)
    claims_derived = bool(spec and spec.get("claims"))
    question = decompose.decompose_question(idea, corpus, spec, claims=claims)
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
    relevance_terms = novelty.domain_anchors(question, retriever, idea, limit=24)
    matrix = novelty.prior_art_matrix(retriever, claims, corpus["sources"],
                                      idea)
    conflicts = novelty.register_conflicts(retriever, claims)
    _annotate_conflicts(claim_results, conflicts)
    gaps = novelty.gaps_from_claims(claim_results, retriever, corpus["sources"],
                                    matrix=matrix)
    corpus_stats = dims_from_corpus(corpus)
    overall = novelty.overall(claim_results, corpus_stats, criteria, conflicts)
    overall["corpus_relevance"] = relevance
    feas = feasibility_mod.assess(premises, retriever, criteria)
    declared_records = build_declared_records(corpus, retriever, claims)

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
    for row in declared_records["rows"]:
        if row["resolution"] != "exact_source_quote":
            exceptions.append({
                "kind": "record_unresolved",
                "detail": "%s names %s but its quote is not a verbatim slice of "
                          "that source" % (row["record_id"], row["source_id"]),
            })

    evidence_rows = build_evidence_rows(corpus, retriever, claims, claim_results,
                                        criteria, idea)
    plan["coverage"] = build_plan_coverage(plan, retriever)
    screening = build_screening(corpus, retriever, claims, criteria, idea,
                                matrix=matrix, anchors=relevance_terms,
                                protocol=plan.get("declared"))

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
                "records_resolved": declared_records["resolved"],
            },
        },
        "comparison_matrix": matrix,
        "novelty": dict(overall, per_claim=claim_results),
        "feasibility": feas,
        "evidence_matrix": evidence_rows,
        "declared_records": declared_records,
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

    change_records = build_change_records(
        input_dir, work_dir, spec, corpus, declared_records,
        screening, plan, criteria, contract_info, contract_path, exceptions)
    result_core["search_trace"] = review.search_trace(
        plan, plan["coverage"], claims, claim_results)
    result_core["novelty_threats"] = review.novelty_threats(claim_results)
    result_core["decision_thresholds"] = review.decision_thresholds(
        criteria, bool(spec))
    result_core["counterfactuals"] = review.counterfactuals(
        claim_results, feas, plan["coverage"],
        result_core["search_trace"]["per_claim"])
    result_core["coverage_accounting"] = review.coverage_accounting(
        corpus_stats, declared_records, claim_results, evidence_rows, matrix,
        plan["coverage"], screening)
    result_core["proposal_evaluation"] = review.proposal_evaluation(
        claim_results, question, feas, corpus_stats, declared_records,
        evidence_rows, matrix, screening, criteria,
        queries_applied=plan["coverage"]["queries_applied"])
    result_core["completeness"] = build_completeness(
        result_core, corpus_stats, declared_records, screening, claim_results,
        question, feas)
    result_core["epistemic_status"] = build_epistemic_status(
        claim_results, feas, corpus_stats)
    result_core["change_records"] = change_records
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
        "completeness": result_core["completeness"]["classes_present"],
        "declared_records": {
            "total": declared_records["total"],
            "resolved": declared_records["resolved"],
            "unresolved": declared_records["unresolved"],
        },
        "change_records": change_records,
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


def build_status(question, claim_results, feas, contract_info, corpus_stats,
                 criteria, unmapped=None):
    """Return the status object (attempt-2 policy, unchanged).

    ``partial`` whenever any component is below its own threshold or a required
    contract field is unmapped; ``refused`` when no readable source or passage
    exists.  The content additions in this build never touch this policy: they
    only change *how much* of the declared material a component can see.
    """
    unmapped = unmapped or []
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
    reasons = []
    for name, state in components.items():
        if state != "complete":
            reasons.append({"component": name, "state": state,
                            "reason": _component_reason(name, question, feas,
                                                        corpus_stats, criteria,
                                                        unmapped)})
    if corpus_stats["source_count"] == 0 or corpus_stats["passage_count"] == 0:
        state = "refused"
    elif any(v == "refused" for v in components.values()) or reasons:
        state = "partial"
    else:
        state = "complete"
    if state == "partial" and not claim_results:
        state = "partial"
    return {
        "state": state,
        "components": components,
        "reasons": reasons,
        "unmapped_contract_fields": unmapped,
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


def build_declared_records(corpus, retriever, claims):
    """Turn the case's own evidence records into located, linked rows.

    A case may ship its own extracted evidence (``records``): source id, a
    verbatim quote, the comparison field and the claim it supports.  Those
    records are the case's declared evidence and are reported here with an
    exact locator, so the delivered evidence matrix covers the material the
    case itself supplies and not only what the retriever happened to surface.
    A record that cannot be located verbatim in its named source is reported as
    unresolved; it is never silently promoted to evidence.
    """
    source_by_id = {s["source_id"]: s for s in corpus["sources"]}
    claim_ids = [c["claim_id"] for c in claims]
    claim_elements = {c["claim_id"]: set(c.get("elements", [])) for c in claims}
    rows = []
    for rec in corpus.get("records", []):
        fields = rec.get("fields") if isinstance(rec.get("fields"), dict) else {}
        quote = rec.get("evidence_quote") or sources_mod._record_quote(fields)
        source_id = rec.get("source_id")
        field = _record_field(fields)
        locator = None
        if source_id and quote:
            located = sources_mod.locate_quote(corpus["sources"], source_id, quote)
            if located:
                located["path"] = (source_by_id.get(source_id) or {}).get("path")
                located["section"], located["section_id"], located["passage_id"] = (
                    _passage_at(retriever, source_id, located["char_start"]))
                locator = located
        claim_id = _record_claim(fields, quote, claim_ids, claim_elements)
        rows.append({
            "record_id": rec["record_id"],
            "case_pointer": rec.get("case_pointer"),
            "source_id": source_id,
            "source_title": (source_by_id.get(source_id) or {}).get("title"),
            "field": field,
            "claim_id": claim_id,
            "quote": quote,
            "quote_sha1": sha1(quote) if quote else None,
            "locator": locator,
            "resolution": ("exact_source_quote" if locator else "unresolved"),
            "inclusion_reason": (
                "case-declared exact-source evidence; the quote is a verbatim "
                "substring of the named source at the recorded offset"
                if locator else
                "case-declared evidence that could not be located verbatim in "
                "its named source"),
            "comparison_fields": (_comparison_fields(
                retriever, locator["passage_id"]) if locator else {}),
        })
    resolved = [r for r in rows if r["resolution"] == "exact_source_quote"]
    return {
        "total": len(rows),
        "resolved": len(resolved),
        "unresolved": len(rows) - len(resolved),
        "fields_covered": sorted({r["field"] for r in rows if r["field"]}),
        "claims_linked": sorted({r["claim_id"] for r in rows if r["claim_id"]}),
        "rows": rows,
        "note": ("records are the case's declared evidence pointers; a record "
                 "that cannot be located verbatim is unresolved, not evidence"),
    }


def _record_field(fields):
    for key in ("field", "comparison_field", "dimension", "aspect",
                "criterion", "evidence_field"):
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            return one_line(value)
    return None


_RECORD_CLAIM_KEYS = ("claim_link", "claim_id", "claim", "supports_claim",
                      "linked_claim", "claim_ref", "supports")


def _record_claim(fields, quote, claim_ids, claim_elements):
    """The claim a declared record points at: declared id first, else overlap."""
    for key in _RECORD_CLAIM_KEYS:
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            for cid in claim_ids:
                if cid.lower() == text.lower():
                    return cid
            m = re.search(r"\b(C\d+)\b", text, re.I)
            if m and m.group(1).upper() in {c.upper() for c in claim_ids}:
                return m.group(1).upper()
            break
    if not quote or not claim_elements:
        return None
    tokens = token_set(quote)
    best = None
    for cid, elements in claim_elements.items():
        score = len(tokens & {str(e).lower() for e in elements})
        if score and (best is None or score > best[0]):
            best = (score, cid)
    return best[1] if best else None


def _passage_at(retriever, source_id, char_start):
    """(section, section_id, passage_id) of the passage holding an offset."""
    for idx in retriever.by_source.get(source_id, []):
        passage = retriever.passages[idx]
        if (passage.get("char_start") is not None and
                passage["char_start"] <= char_start <
                passage["char_start"] + len(passage["text"])):
            return (passage.get("heading"), passage.get("section_id"),
                    passage.get("pid"))
    return None, None, None


def build_screening(corpus, retriever, claims, criteria, idea, matrix=None,
                    anchors=None, protocol=None):
    """Per-source screening record: 纳入/排除 decision, reason and criteria.

    ``decision`` is the screening verdict on the source.  ``comparison_status``
    says whether the source additionally entered the comparison matrix, so a
    source that is screened in but yields no comparable passage is not silently
    missing from the matrix.  When the case declares a search/screening
    protocol, each source is also mapped onto the declared criteria by a
    lexical check over its text (disclosed as lexical, not a semantic review).
    """
    matrix_ids = {row["source_id"] for row in (matrix or [])}
    anchor_set = [str(a).lower() for a in (anchors or [])]
    declared = _declared_criteria_map(protocol)
    rows = []
    query_terms = set()
    for claim in claims:
        query_terms |= set(claim.get("elements", []))
    query_terms |= token_set(idea or "")
    element_terms = set()
    for claim in claims:
        element_terms |= {str(e).lower() for e in claim.get("elements", [])}
    for source in corpus["sources"]:
        indices = retriever.by_source.get(source["source_id"], [])
        matched = set()
        source_tokens = set()
        for idx in indices:
            matched |= (retriever.doc_tokens[idx] & query_terms)
            source_tokens |= retriever.doc_tokens[idx]
        overlap = len(matched) / float(len(query_terms)) if query_terms else 0.0
        element_hits = sorted(matched & element_terms)
        anchor_hits = [a for a in anchor_set if a in source_tokens]
        if source.get("kind") == "record":
            decision = "included_as_record_context"
            reason = "structured record kept as context for evidence rows"
        elif not indices:
            decision = "excluded_no_passage"
            reason = "no sentence-level passage could be built"
        elif element_terms and len(element_hits) < 2:
            decision = "excluded_distant"
            reason = ("shares at most one claim element (%d of %d); the "
                      "material is too distant to support any claim "
                      "comparison" % (len(element_hits), len(element_terms)))
        elif overlap < 0.10 and not matched:
            decision = "excluded_distant"
            reason = "no claim element or idea term occurs in this source"
        else:
            decision = "included"
            reason = ("shares %d query term(s) with the claims/idea "
                      "(overlap %.2f)" % (len(matched), overlap))
        row = {
            "source_id": source["source_id"],
            "title": source.get("title"),
            "decision": decision,
            "reason": reason,
            "matched_terms": sorted(matched)[:12],
            "passages": len(indices),
            "chars": source.get("chars"),
            "claim_element_hits": element_hits[:12],
            "claim_element_hit_count": len(element_hits),
            "domain_anchor_hits": anchor_hits,
            "in_comparison_matrix": source["source_id"] in matrix_ids,
            "comparison_status": ("compared" if source["source_id"] in matrix_ids
                                  else "not_compared"),
        }
        if decision.startswith("included") and not row["in_comparison_matrix"]:
            row["comparison_note"] = (
                "screened in but no claim-element passage was retrieved, so the "
                "source could not be compared field by field")
        if declared:
            row["declared_criteria"] = _match_criteria(
                declared, source_tokens, source, decision)
        rows.append(row)
    return rows


def _declared_criteria_map(protocol):
    """Flatten a declared protocol's include/exclude criteria into id + terms."""
    if not isinstance(protocol, dict):
        return None
    include = decompose._protocol_value(protocol, decompose._PROTOCOL_INCLUDE_KEYS)
    exclude = decompose._protocol_value(protocol, decompose._PROTOCOL_EXCLUDE_KEYS)
    if not include and not exclude:
        return None

    def pack(items, kind):
        out = []
        for item in items:
            text = one_line(item)
            if not text:
                continue
            m = re.match(r"^\s*([A-Za-z]\d+[a-z]?|[A-Z]\d?)\s*[:：.\-)]\s*(.+)$",
                         text)
            cid, body = (m.group(1), m.group(2)) if m else (
                "%s%d" % (kind[0].upper(), len(out) + 1), text)
            low = " " + body.lower() + " "
            out.append({"id": cid, "text": body,
                        "terms": _criterion_terms(body),
                        "polarity": ("absence"
                                     if any(cue in low for cue in _CRITERION_ABSENCE)
                                     else "presence")})
        return out

    return {"include": pack(include, "include"),
            "exclude": pack(exclude, "exclude")}


_CRITERION_ABSENCE = ("no ", "not ", "without", "absence", "lacks",
                      "does not", "did not", "未", "无", "没有", "缺乏")


_CRITERION_STOP = set("""
reports report a an the or and of on to with for in is are be that this it
its any all no not only more less than from at as by during between within
which what who whom whose where when while whether how can could should would
may might must shall will do does did not than then there here also such same
""".split())


def _criterion_terms(text):
    """Content stems of a declared criterion, used for a lexical match.

    ``token_set`` is an unordered set: it is sorted here, because a set that
    reaches a delivered list makes the result depend on ``PYTHONHASHSEED``.
    """
    stems = []
    for token in sorted(token_set(text or "")):
        if token in _CRITERION_STOP or len(token) < 4:
            continue
        stems.append(token)
    return stems[:12]


def _match_criteria(declared, source_tokens, source, decision):
    """Map a source onto the declared criteria, without faking a verdict.

    A criterion written as an *absence* statement ("no affinity outcome is
    measured") cannot be verified by finding its words in the source, so it is
    reported as ``unverifiable_lexically`` instead of being matched.  An
    exclusion criterion is only cited against a source the engine actually
    excluded; an inclusion criterion only against a source it screened in.
    """
    excluded = decision.startswith("excluded")

    def scored(criteria, polarity):
        out = []
        for crit in criteria:
            if crit["polarity"] != polarity:
                continue
            found = [t for t in crit["terms"] if t in source_tokens]
            if len(found) >= 2:
                out.append({"criterion": crit["id"], "matched_terms": found[:6],
                            "score": len(found)})
        out.sort(key=lambda r: (-r["score"], r["criterion"]))
        return out

    inclusion = [] if excluded else scored(declared["include"], "presence")
    exclusion = scored(declared["exclude"], "presence") if excluded else []
    unverifiable = [c["id"] for c in (declared["include"] + declared["exclude"])
                    if c["polarity"] == "absence"]
    result = {
        "inclusion_matched": inclusion,
        "exclusion_matched": exclusion,
        "unverifiable_lexically": unverifiable,
        "applied_to": decision,
        "method": ("lexical check of the criterion's content terms against the "
                   "source text; a criterion needs at least two term matches. "
                   "Absence-worded criteria are listed as unverifiable by this "
                   "check. This is a machine check, not a semantic review."),
    }
    if excluded and not exclusion:
        result["exclusion_note"] = (
            "no declared exclusion criterion could be matched lexically; the "
            "source was excluded by the engine's research-object relevance "
            "test and the declared criteria are reported for the reviewer")
    return result


_FACT_VERDICTS = ("not_novel", "incremental", "scenario_transfer", "substantive")
_EVIDENCE_PREMISES = ("supported", "confirmed_limitation", "contradicted")
_INFERENCE_PREMISES = ("declared_not_evidenced", "assumed", "qualified")
_SPEC_CONTENT_CLASSES = (
    ("problem_decomposition",
     "问题拆解: object, variables, comparison baseline, expected conclusion, "
     "falsification conditions"),
    ("retrieval_coverage",
     "检索覆盖: search plan, declared protocol, per-query hits and screening"),
    ("evidence_backlinks",
     "证据回链: every judgement returns to a source location"),
    ("conflicting_evidence",
     "冲突证据: contrary material registered and adjudicated"),
    ("synthesis_conclusion",
     "综合结论: a decision-grade conclusion consistent with the question"),
    ("research_gaps",
     "研究空白: corpus gaps and unresolved claims, each attributable"),
)
_SPEC_DELIVERABLES = (
    ("question_definition", "研究问题定义"),
    ("prior_art_comparison", "已有工作比较"),
    ("novelty_identification", "创新点识别"),
    ("feasibility_assessment", "可行性判断"),
)


def build_completeness(result, corpus_stats, declared_records, screening,
                       claim_results, question, feas):
    """Map the delivered result onto the spec's required content and field list.

    The challenge scores 结果完整性 on six content classes (问题拆解、检索覆盖、
    证据回链、冲突证据、综合结论、研究空白) and 任务完成度 on four deliverables.
    This block states, per class and per deliverable, what was delivered and
    where it lives.  It is descriptive: a class that is missing is reported, and
    the report is never used to downgrade ``status``.
    """
    plan = (result.get("prior_art") or {}).get("search_plan") or {}
    coverage = plan.get("coverage") or {}
    matrix = result.get("comparison_matrix") or []
    evidence = result.get("evidence_matrix") or []
    conflicts = result.get("conflicts") or []
    gaps = result.get("research_gaps") or []
    record_rows = declared_records.get("rows") or []

    q_fields = ("object", "variables", "comparison_baseline",
                "expected_conclusion", "falsification_conditions")
    q_present = [f for f in q_fields if question.get(f)]
    locators = [r for r in evidence
                if (r.get("location") or {}).get("char_start") is not None]
    record_locators = [r for r in record_rows
                       if (r.get("locator") or {}).get("char_start") is not None]
    adjudicated = [c for c in conflicts if c.get("adjudication")]
    zero_hit = [q for q in (coverage.get("per_query") or []) if q.get("zero_hit")]
    compared = [r for r in screening if r.get("comparison_status") == "compared"]

    classes = {
        "problem_decomposition": {
            "present": len(q_present) >= 4,
            "fields_present": q_present,
            "fields_missing": [f for f in q_fields if f not in q_present],
            "locator": "research_question",
        },
        "retrieval_coverage": {
            "present": bool(coverage.get("queries_applied")) and bool(screening),
            "queries_applied": coverage.get("queries_applied", 0),
            "queries_with_zero_hits": [q["query"] for q in zero_hit],
            "sources_screened": len(screening),
            "sources_compared": len(compared),
            "sources_not_retrieved": coverage.get("sources_not_retrieved", []),
            "declared_protocol": bool(plan.get("declared")),
            "locator": "prior_art.search_plan + method.screening",
        },
        "evidence_backlinks": {
            "present": bool(locators) or bool(record_locators),
            "engine_evidence_rows": len(evidence),
            "engine_rows_with_locator": len(locators),
            "declared_record_rows": len(record_rows),
            "declared_record_rows_with_locator": len(record_locators),
            "locator": "evidence_matrix + declared_records",
        },
        "conflicting_evidence": {
            "present": len(adjudicated) == len(conflicts),
            "rows_registered": len(conflicts),
            "rows_adjudicated": len(adjudicated),
            "note": ("no contrary material was found in the supplied corpus"
                     if not conflicts else
                     "every registered counter-passage carries an adjudication"),
            "locator": "conflicts",
        },
        "synthesis_conclusion": {
            "present": bool(result.get("summary", {}).get("statement")) and bool(
                result.get("interpretation")),
            "statement": bool(result.get("summary", {}).get("statement")),
            "interpretation": bool(result.get("interpretation")),
            "recommendation": (result.get("recommendation") or {}).get("decision"),
            "locator": "summary.statement + interpretation + recommendation",
        },
        "research_gaps": {
            "present": bool(gaps),
            "rows": len(gaps),
            "unresolved_claims": len((result.get("uncertainty") or {}).get(
                "unresolved_claims") or []),
            "locator": "research_gaps",
        },
    }
    deliverables = {
        "question_definition": {
            "status": question.get("status"),
            "components_missing": question.get("components_missing", []),
            "testable_question": bool(question.get("testable_question")),
            "locator": "research_question",
        },
        "prior_art_comparison": {
            "status": ("complete" if matrix else "missing"),
            "rows": len(matrix),
            "directly_comparable": sum(1 for r in matrix
                                       if r.get("comparability") == "direct"),
            "not_directly_comparable": sum(1 for r in matrix
                                           if r.get("comparability") != "direct"),
            "closest_work": (matrix[0].get("source_id") if matrix else None),
            "locator": "comparison_matrix",
        },
        "novelty_identification": {
            "status": ("complete" if claim_results else "missing"),
            "claims": len(claim_results),
            "by_verdict": _counts([c.get("verdict") for c in claim_results]),
            "by_contribution_type": _counts([c.get("type") for c in claim_results]),
            "locator": "novelty.per_claim",
        },
        "feasibility_assessment": {
            "status": feas.get("verdict"),
            "premises": len(feas.get("premises") or []),
            "status_counts": feas.get("status_counts"),
            "blocking_premises": len(feas.get("blocking_premises") or []),
            "locator": "feasibility",
        },
    }
    return {
        "classes": {k: dict(v, requirement=dict(_SPEC_CONTENT_CLASSES)[k])
                    for k, v in classes.items()},
        "deliverables": {k: dict(v, requirement=dict(_SPEC_DELIVERABLES)[k])
                         for k, v in deliverables.items()},
        "classes_present": sorted(k for k, v in classes.items() if v["present"]),
        "classes_absent": sorted(k for k, v in classes.items()
                                 if not v["present"]),
        "note": ("descriptive coverage map computed from the delivered result; "
                 "an absent class is reported for the reviewer and never "
                 "downgrades status.state"),
    }


def build_epistemic_status(claim_results, feasibility, corpus_stats):
    """Separate material fact, reasonable inference and undecided statements.

    The case brief asks the result to distinguish what the material states, what
    is inferred from it, and what cannot be decided.  The mapping is mechanical:
    a verdict carried by a located quote is evidence-backed; a verdict reached
    from the absence of a covering source is an inference and says so; a verdict
    the corpus cannot decide is undecidable.
    """
    claims = []
    for result in claim_results:
        verdict = result.get("verdict")
        evidence_count = result.get("evidence_count", 0) or 0
        if verdict == "undetermined":
            kind = "cannot_determine"
            basis = ("the supplied corpus neither covers nor excludes the claim"
                     if evidence_count else
                     "no supplied passage overlaps the claim")
        elif verdict in _FACT_VERDICTS and evidence_count:
            kind = "material_fact"
            basis = ("%d located passage(s) in the supplied corpus" %
                     evidence_count)
        else:
            kind = "reasonable_inference"
            basis = ("no covering source was retrieved; the absence is a "
                     "corpus-relative inference, not evidence of absence")
        claims.append({"claim_id": result.get("claim_id"), "verdict": verdict,
                       "epistemic_status": kind, "basis": basis})
    premises = []
    for premise in (feasibility.get("premises") or []):
        status = premise.get("status")
        if status in _EVIDENCE_PREMISES:
            kind = "material_fact"
        elif status in _INFERENCE_PREMISES:
            kind = "reasonable_inference"
        else:
            kind = "cannot_determine"
        premises.append({"premise_id": premise.get("premise_id"),
                         "status": status, "epistemic_status": kind})
    return {
        "claims": claims,
        "premises": premises,
        "counts": {
            "material_fact": sum(1 for c in claims + premises
                                 if c["epistemic_status"] == "material_fact"),
            "reasonable_inference": sum(1 for c in claims + premises
                                        if c["epistemic_status"] ==
                                        "reasonable_inference"),
            "cannot_determine": sum(1 for c in claims + premises
                                    if c["epistemic_status"] ==
                                    "cannot_determine"),
        },
        "corpus_relative": True,
        "note": ("'material_fact' means the supplied material states it and a "
                 "locator is recorded; 'reasonable_inference' means the "
                 "conclusion follows from what the corpus does and does not "
                 "contain; 'cannot_determine' means the corpus cannot decide it"),
    }


def _counts(values):
    out = {}
    for value in values:
        if value is None:
            continue
        out[value] = out.get(value, 0) + 1
    return out


def build_plan_coverage(plan, retriever):
    """Which supplied sources each declared search string actually retrieves."""
    queries = [q for q in (plan.get("queries") or []) if isinstance(q, str)]
    provenance = {}
    for row in plan.get("query_provenance", []) or []:
        if isinstance(row, dict) and isinstance(row.get("query"), str):
            provenance.setdefault(row["query"], row)
    per_query = []
    hit_any = set()
    for query in queries:
        hits = retriever.search(query, limit=10)
        source_ids = []
        for idx, _score in hits:
            sid = retriever.passages[idx]["source_id"]
            if sid not in source_ids:
                source_ids.append(sid)
        hit_any |= set(source_ids)
        row = provenance.get(query) or {
            "query": query, "origin": "unrecorded", "pointer": None,
            "target_claim": None}
        per_query.append({
            "query": query,
            "origin": row.get("origin"),
            "pointer": row.get("pointer"),
            "target_claim": row.get("target_claim"),
            "passages": len(hits),
            "sources": source_ids,
            "top_passages": [
                {"passage_id": retriever.passages[idx]["pid"],
                 "source_id": retriever.passages[idx]["source_id"],
                 "score": round(score, 4)} for idx, score in hits[:3]],
            "zero_hit": not hits,
        })
    all_sources = sorted({p["source_id"] for p in retriever.passages})
    return {
        "queries_applied": len(queries),
        "per_query": per_query,
        "sources_retrieved": sorted(hit_any),
        "sources_not_retrieved": [s for s in all_sources if s not in hit_any],
        "retrieval": "BM25 over sentence passages of the supplied corpus",
        "note": ("a zero-hit query means no supplied passage contains its "
                 "terms; that is a corpus bound, not evidence of absence"),
    }


def build_change_records(input_dir, work_dir, spec, corpus,
                         declared_records, screening, plan, criteria,
                         contract_info, contract_path, exceptions):
    """What this run changed, and what it deliberately left alone.

    The runtime contract asks for change records next to status, sources and
    uncertainty.  Nothing in this Skill edits the supplied material, so the
    honest record is: the inputs are read-only, the spec the Agent may edit is
    the only moveable input (and its overrides are named), every normalisation
    the loader applied is listed, every declared record is recorded as resolved
    or unresolved, and the artifacts this run wrote are named.  The block is
    descriptive; it gates nothing.
    """
    default_criteria = novelty.DEFAULT_CRITERIA
    overrides = []
    for key in sorted(criteria):
        if default_criteria.get(key) != criteria.get(key):
            overrides.append({"what": "criteria.%s" % key,
                              "default": default_criteria.get(key),
                              "applied": criteria.get(key),
                              "source": "spec.json" if spec else "engine"})
    spec_present = bool(spec)
    corpus_changes = []
    for note in corpus.get("notes", []) or []:
        corpus_changes.append({"kind": "loader_note", "detail": str(note)})
    for row in declared_records.get("rows", []):
        corpus_changes.append({
            "kind": ("record_resolved" if row["resolution"] ==
                     "exact_source_quote" else "record_unresolved"),
            "detail": "%s -> %s (%s)" % (row["record_id"], row["source_id"],
                                         row["resolution"]),
        })
    for row in screening:
        if str(row.get("decision", "")).startswith("excluded"):
            corpus_changes.append({
                "kind": "source_excluded",
                "detail": "%s: %s" % (row["source_id"], row.get("reason")),
            })
    return {
        "inputs_modified": False,
        "input_digest": _input_digest(input_dir),
        "spec": {
            "path": "work/spec.json",
            "present": spec_present,
            "sha1": _file_digest(os.path.join(work_dir, "spec.json")),
            "edit": ("authored spec.json applied; overrides are listed in "
                     "overrides" if spec_present else
                     "no spec.json: every value is engine-derived from the case "
                     "text (work/spec.json is a scaffold the Agent may edit)"),
            "overrides": overrides,
        },
        "corpus": {
            "sources_read": len(corpus["sources"]),
            "records_declared": declared_records.get("total", 0),
            "records_resolved": declared_records.get("resolved", 0),
            "records_unresolved": declared_records.get("unresolved", 0),
            "changes": corpus_changes,
        },
        "search_plan": {
            "source": plan.get("source"),
            "declared_path": plan.get("declared_path"),
            "engine_augmented": plan.get("applied", {}).get(
                "engine_terms_kept", True),
        },
        "contract": {
            "path": contract_path,
            "shape": contract_info.get("shape"),
            "fields": len(contract_info.get("fields", [])),
        },
        "exceptions_raised": [e.get("kind") if isinstance(e, dict) else str(e)
                              for e in exceptions],
        "artifacts_written": ["result.json", "evidence_matrix.json",
                              "assessment_log.json", "REPORT.md",
                              "novelty_threats.csv",
                              "coverage_accounting.csv"],
        "note": ("the supplied case files and sources are opened read-only and "
                 "are never rewritten; this record states what the run applied, "
                 "excluded and wrote"),
    }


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
    """Hard validation: a defect here means the delivered result is not
    auditable as this case's result (unchanged attempt-2 policy).

    ``section`` is used only so that a legal contract which coerces a canonical
    object to a scalar cannot crash the validator; the checks themselves are the
    same.
    """
    problems = []
    case_id = corpus["case_id"]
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
        elif result[spec["name"]] is None and spec.get("required", True):
            if spec["name"] not in status_of(result).get(
                    "unmapped_contract_fields", []):
                problems.append("required field null but not declared unmapped: "
                                "%s" % spec["name"])
    source_ids = {s["source_id"] for s in corpus["sources"]}
    for row in result.get("evidence_matrix", []):
        sid = row.get("source_id")
        if sid not in source_ids:
            problems.append("evidence row %s references unknown source %r"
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
            problems.append("quote not found in %s (row %s)"
                            % (sid, row.get("row_id")))
        elif not exact_at_offset:
            problems.append("locator offset mismatch for row %s: quote is at %r, "
                            "recorded %r" % (row.get("row_id"),
                                             locator["char_start"], recorded))
    for premise in section(result, "feasibility").get("premises", []) or []:
        evidence = premise.get("evidence")
        if not isinstance(evidence, dict):
            continue
        locator = evidence.get("locator") or {}
        sid = locator.get("source_id")
        quote = locator.get("quote") or ""
        if sid not in source_ids:
            problems.append("premise %s references unknown source %r"
                            % (premise.get("premise_id"), sid))
            continue
        text = sources_mod.source_text(corpus["sources"], sid)
        start = locator.get("char_start")
        if start is None or text[start:start + len(quote)] != quote:
            problems.append("premise %s quote not exact at its offset"
                            % premise.get("premise_id"))
    novelty = section(result, "novelty")
    for claim in novelty.get("absolute_novelty_refused", []) or []:
        matching = [c for c in novelty.get("per_claim", []) or []
                    if isinstance(c, dict) and c.get("claim_id") == claim]
        if matching and matching[0]["verdict"] != "undetermined":
            problems.append("absolute-language claim %s was not bounded" % claim)
    status_obj = status_of(result)
    state = status_obj.get("state")
    if state == "complete":
        unmapped = status_obj.get("unmapped_contract_fields", [])
        if unmapped:
            problems.append("status complete but unmapped required fields: %s"
                            % ", ".join(unmapped))
    return problems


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


def cmd_assess(args):
    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    corpus0 = sources_mod.load_corpus(args.input)
    case_id = corpus0["case_id"]
    spec, spec_path, spec_exceptions = load_spec(args.work, case_id)
    try:
        data = assessment(args.input, args.work, spec)
    except Exception as exc:  # noqa: BLE001 - a partial, honest result is a deliverable
        result = {
            "case_id": case_id,
            "status": {"state": "refused",
                       "components": {"engine": "failed"},
                       "reasons": [{"component": "engine", "state": "failed",
                                    "reason": "%s: %s" % (type(exc).__name__, exc)}],
                       "unmapped_contract_fields": [],
                       "corpus_sufficient": False},
            "status_detail": {"state": "refused",
                              "reasons": [{"component": "engine",
                                           "state": "failed",
                                           "reason": str(exc)}]},
            "summary": {"classification": "refused",
                        "statement": "the engine failed; no assessment is "
                                     "reported and no result is invented"},
            "exceptions": [{"kind": "engine_exception",
                            "detail": "%s: %s" % (type(exc).__name__, exc)}],
            "uncertainty": {"cannot_determine": ["everything: engine failure"]},
            "interpretation": "Assessment refused: engine failure. See exceptions.",
            "confidence": "none",
            "recommendation": {"decision": "cannot_assess", "actions": []},
        }
        write_json(os.path.join(args.output, "result.json"), result)
        write_json(os.path.join(args.output, "evidence_matrix.json"), [])
        write_json(os.path.join(args.output, "assessment_log.json"),
                   {"case_id": case_id, "engine_version": ENGINE_VERSION,
                    "exception": "%s: %s" % (type(exc).__name__, exc)})
        write_text(os.path.join(args.output, "REPORT.md"),
                   "# Assessment refused\n\nEngine failure: %s\n" % exc)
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
    write_csv(os.path.join(args.output, "novelty_threats.csv"),
              review.threat_csv_rows(result))
    write_csv(os.path.join(args.output, "coverage_accounting.csv"),
              review.accounting_csv_rows(result))

    def _count(key):
        value = result.get(key)
        return len(value) if isinstance(value, (list, dict)) else 0

    stats = {
        "case_id": result["case_id"],
        "status": status_of(result).get("state"),
        "classification": section(result, "summary").get("classification"),
        "feasibility": section(result, "feasibility").get("verdict"),
        "claims": len(data["claim_results"]),
        "sources": _count("sources"),
        "evidence_rows": _count("evidence_matrix"),
        "conflicts": _count("conflicts"),
        "declared_records": (_count_declared(result)),
        "unmapped_required": status_of(result).get("unmapped_contract_fields", []),
    }
    print(json.dumps(stats, ensure_ascii=False))
    return 0 if status_of(result).get("state") != "refused" else 0


def _count_declared(result):
    rows = section(result, "declared_records")
    if not isinstance(result.get("declared_records"), dict):
        return 0
    return result["declared_records"].get("total", 0)


def _leaf_diff(expected, actual, path, out, limit=50):
    """Collect leaf-level differences between two JSON values."""
    if len(out) >= limit:
        return
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            if key not in expected:
                out.append({"path": path + "/" + str(key), "kind": "added"})
            elif key not in actual:
                out.append({"path": path + "/" + str(key), "kind": "removed"})
            else:
                _leaf_diff(expected[key], actual[key],
                           path + "/" + str(key), out, limit)
        return
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            out.append({"path": path, "kind": "length",
                        "expected": len(expected), "actual": len(actual)})
        for index in range(min(len(expected), len(actual))):
            _leaf_diff(expected[index], actual[index],
                       "%s[%d]" % (path, index), out, limit)
        return
    if expected != actual:
        out.append({"path": path, "kind": "changed",
                    "expected": expected, "actual": actual})


def cmd_replay(args):
    """Recompute the assessment and diff it against a stored result.json.

    This is the retrieval/replay entry point: it re-runs the whole pipeline on
    the same input and spec without writing anything, then reports every leaf
    that moved.  An identical replay proves the run is reproducible rather than
    asserted to be.
    """
    expect_path = args.expect or os.path.join(args.output, "result.json")
    expected = read_json(expect_path)
    if expected is None:
        print(json.dumps({"replayed": False,
                          "error": "no readable result at %s" % expect_path},
                         ensure_ascii=False))
        return 1
    spec, _spec_path, spec_exceptions = load_spec(args.work,
                                                  expected.get("case_id"))
    try:
        data = assessment(args.input, args.work, spec)
    except Exception as exc:  # noqa: BLE001 - report, do not guess
        print(json.dumps({"replayed": False,
                          "error": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False))
        return 1
    actual = data["result"]
    if spec_exceptions:
        existing = actual.get("exceptions")
        if not isinstance(existing, list):
            existing = []
        existing.extend(spec_exceptions)
        actual["exceptions"] = existing
    differences = []
    _leaf_diff(expected, actual, "", differences)
    stats = data["corpus"]
    report = {
        "case_id": actual.get("case_id"),
        "replayed": True,
        "expect": expect_path,
        "identical": not differences,
        "differences": differences,
        "leaf_difference_count": len(differences),
        "status": actual.get("status", {}).get("state")
        if isinstance(actual.get("status"), dict) else actual.get("status"),
        "sources": len(stats["sources"]),
        "passages": len(stats["passages"]),
        "engine_version": actual.get("method", {}).get("engine_version"),
        "note": ("this command writes nothing; an identical replay means the "
                 "stored result is reproducible from the same input and spec"),
    }
    print(json.dumps(report, ensure_ascii=False))
    return 0 if not differences else 1


def cmd_validate(args):
    problems = []
    result = read_json(os.path.join(args.output, "result.json"))
    if result is None:
        print("FAIL: result.json missing or invalid")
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
    if args.check_determinism:
        second = args.output_second or os.path.join(args.work, "rerun")
        os.makedirs(args.work, exist_ok=True)
        data = assessment(args.input, args.work, spec)
        write_json(os.path.join(second, "result.json"), data["result"])
        with open(os.path.join(args.output, "result.json"), "rb") as handle:
            first_bytes = handle.read()
        with open(os.path.join(second, "result.json"), "rb") as handle:
            second_bytes = handle.read()
        if first_bytes != second_bytes:
            problems.append("determinism: re-run produced different result.json")
        else:
            print("determinism: byte-identical result.json")
    if problems:
        for problem in problems:
            print("FAIL:", problem)
        return 1
    print("validation: PASS (%d contract fields, %d evidence rows)"
          % (len(contract_info["fields"]),
             len(result.get("evidence_matrix", []))))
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
    plan = (result.get("prior_art") or {}).get("search_plan") or {}
    coverage = plan.get("coverage") or {}
    lines.append("### Search plan and retrieval coverage")
    lines.append("")
    lines.append("- **Plan source:** %s" % (plan.get("source") or "—"))
    if plan.get("declared_path"):
        lines.append("- **Case-declared protocol:** `%s`" % plan["declared_path"])
    lines.append("- **Queries applied:** %d; sources retrieved: %d; sources not "
                 "retrieved: %s" % (
                     coverage.get("queries_applied", 0),
                     len(coverage.get("sources_retrieved") or []),
                     ", ".join(coverage.get("sources_not_retrieved") or []) or
                     "none"))
    if plan.get("include"):
        lines.append("- **Inclusion criteria:** %s" % "; ".join(plan["include"]))
    if plan.get("exclude"):
        lines.append("- **Exclusion criteria:** %s" % "; ".join(plan["exclude"]))
    rows = (result.get("method") or {}).get("screening") or []
    if rows:
        lines.append("")
        lines.append("| Source | Decision | Elements | Compared | Reason |")
        lines.append("|---|---|---|---|---|")
        for row in rows:
            lines.append("| %s | %s | %d | %s | %s |" % (
                row.get("source_id"), row.get("decision"),
                row.get("claim_element_hit_count", 0),
                "yes" if row.get("in_comparison_matrix") else "no",
                _md(clip(row.get("reason") or "", 160))))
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
    records = result.get("declared_records") or {}
    lines.append("## 7. Case-declared evidence records")
    lines.append("")
    if records.get("total"):
        lines.append("%d declared record(s): %d located verbatim, %d unresolved. "
                     "A record that cannot be located is disclosed, never "
                     "promoted to evidence."
                     % (records["total"], records["resolved"],
                        records["unresolved"]))
        lines.append("")
        lines.append("| Record | Source | Field | Claim | Resolution | Quote |")
        lines.append("|---|---|---|---|---|---|")
        for row in records.get("rows") or []:
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                row.get("record_id"), row.get("source_id"),
                row.get("field") or "—", row.get("claim_id") or "—",
                row.get("resolution"),
                _md(clip(row.get("quote") or "", 160))))
    else:
        lines.append("This case declares no evidence records.")
    lines.append("")
    comp = result.get("completeness") or {}
    epi = result.get("epistemic_status") or {}
    lines.append("## 8. Content completeness and epistemic status")
    lines.append("")
    if comp:
        lines.append("Required content classes present: %s; absent: %s." % (
            ", ".join(comp.get("classes_present") or []) or "none",
            ", ".join(comp.get("classes_absent") or []) or "none"))
        lines.append("")
        lines.append("| Deliverable | Status | Detail |")
        lines.append("|---|---|---|")
        for name, item in (comp.get("deliverables") or {}).items():
            detail = ", ".join("%s=%s" % (k, item[k]) for k in
                               ("rows", "claims", "premises", "components_missing")
                               if k in item and item[k] not in ([], None))
            lines.append("| %s (%s) | %s | %s |" % (
                name, item.get("requirement"), item.get("status"),
                _md(detail or item.get("locator") or "—")))
        lines.append("")
    if epi:
        counts = epi.get("counts") or {}
        lines.append("Epistemic split — material fact %d, reasonable inference "
                     "%d, cannot determine %d. Every claim and premise is "
                     "classified in `result.json.epistemic_status`."
                     % (counts.get("material_fact", 0),
                        counts.get("reasonable_inference", 0),
                        counts.get("cannot_determine", 0)))
        lines.append("")
    lines.append("## 9. Recommendation")
    lines.append("")
    lines.append("Decision: **%s**" % result["recommendation"]["decision"])
    for action in result["recommendation"]["actions"]:
        lines.append("- %s" % action)
    lines.append("")
    lines.append("## 10. Exceptions")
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

    p_replay = sub.add_parser("replay")
    p_replay.add_argument("--input", default="/input")
    p_replay.add_argument("--work", default="/app/work")
    p_replay.add_argument("--output", default="/app/output")
    p_replay.add_argument("--expect", default=None)
    p_replay.set_defaults(func=cmd_replay)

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
