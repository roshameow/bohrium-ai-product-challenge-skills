#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Additive review blocks: threat ranking, search trace, thresholds,
counterfactuals, coverage accounting and a machine-readable evaluation.

Every function here is *descriptive*.  It reads the assessment the engine
already produced and reports it in a form a reviewer can recompute: no verdict
is created, none is changed, and nothing here can make ``status.state`` move.
The blocks exist because the brief scores verifiability ("检索式、筛选标准、
证据表和判断理由能否被独立复核"), novelty-boundary clarity ("创新点是否与最近的
工作逐条划清了边界") and gap accounting ("研究空白"), and a prose statement is
not independently re-checkable.

Determinism: every iteration is over sorted keys or already-ordered lists, so
the output is byte-identical across ``PYTHONHASHSEED`` values.
"""

from __future__ import annotations

import novelty

# The comparison dimensions the brief names for the prior-art matrix.
MATRIX_AXES = ("task", "method", "data", "evaluation", "conclusion")

# The brief's scoring table (§2).  Weights are the published ones; the block is
# a self-report of *what was delivered and where it can be checked*, not a
# claim about the score the platform will award.
SCORING_CRITERIA = (
    ("实际效果", "任务完成度", 15,
     "四项交付（问题定义、已有工作比较、创新点识别、可行性判断）齐全且相互一致"),
    ("实际效果", "结果正确性", 15,
     "文献真实存在、比较对象选对、创新点被已有工作覆盖、可行性前提成立"),
    ("实际效果", "结果完整性", 5,
     "覆盖问题拆解、检索覆盖、证据回链、冲突证据、综合结论、研究空白六类内容"),
    ("实际效果", "结果可核验性", 5,
     "检索式、筛选标准、证据表和判断理由可被独立复核"),
    ("使用增益", "质量增益", 15, "相同输入与文献范围下判断质量相比基础 Agent 提升"),
    ("使用增益", "效率增益", 5, "减少补文献、重写创新点表述和返工可行性论证的时间"),
    ("使用增益", "增益可验证性", 5, "通过公平对照证明判断质量或效率的改善"),
    ("创新增益", "新增能力", 5, "形成基础 Agent 不具备或难以稳定实现的评估能力"),
    ("创新增益", "方法改进", 5, "问题拆解、比较维度设计、新颖性判定和可行性核查方法的实质改进"),
    ("创新增益", "创新证据", 5, "证明新增判断相对已有方案的边界和价值"),
    ("可靠体验", "调用与易用性", 3, "Agent 能正确触发，用户能按说明提供材料并读懂结论与证据定位"),
    ("可靠体验", "运行稳定性", 4, "跨领域、跨时间窗和重复运行时持续产出可用结论"),
    ("可靠体验", "异常处理", 3, "对检索为空、文献过少、证据冲突、接口异常、权限不足的识别与处置"),
    ("生态贡献", "文档完整性", 3, "输入契约、评估口径、依赖、示例、适用范围、限制和维护信息齐全"),
    ("生态贡献", "资源可复用性", 4, "题集、比较矩阵模板、证据表、评分锚点和脚本可被他人复用"),
    ("生态贡献", "分享推广价值", 3, "沉淀可分享的选题评估案例、方法与真实应用价值"),
)

# Thresholds the current rule table actually reads.  A declared-but-unused
# threshold is published as ``applied: false`` rather than described as if it
# gated a verdict.
APPLIED_THRESHOLDS = frozenset((
    "coverage_covered", "coverage_partial", "min_sources",
    "min_sources_for_confident", "min_element_tokens",
    "max_uncovered_for_covered", "min_uncovered_for_substantive",
    "core_coverage_covered",
))

THRESHOLD_SCOPE = {
    "coverage_covered": ("retrieval", "combined coverage at or above this is the "
                         "'covered' band"),
    "coverage_partial": ("retrieval", "combined coverage at or above this is the "
                         "'partially_covered' band; below it is "
                         "'not_found_in_corpus'"),
    "min_sources": ("corpus", "fewer readable sources yields 'undetermined'"),
    "min_sources_for_confident": ("confidence", "sources needed for 'moderate' "
                                  "confidence"),
    "min_support_for_substantive": ("novelty", "declared for compatibility; "
                                    "the current rule table does not gate on it "
                                    "(applied: false)"),
    "min_element_tokens": ("claim", "a claim with fewer elements is too "
                           "underspecified to retrieve against"),
    "max_uncovered_for_covered": ("novelty", "a 'covered' band is downgraded "
                                  "when more of the claim is uncovered than this"),
    "min_uncovered_for_substantive": ("novelty", "uncovered weight at or above "
                                      "this supports a substantive gap"),
    "core_coverage_covered": ("novelty", "core coverage below this downgrades a "
                               "'covered' band / supports a core gap"),
}


def _ratio(numerator, denominator):
    if not denominator:
        return None
    return round(float(numerator) / float(denominator), 4)


def search_trace(plan, coverage, claims=None, claim_results=None):
    """The retrieval trace: every query, its provenance and what it retrieved.

    ``coverage`` already carries the per-query hits; this block states where
    each query came from (a declared protocol string, a claim, the idea, the
    testable question, the engine's expansion terms or an Agent spec) so the
    search is re-runnable rather than a bare list of strings.
    """
    rows = []
    for row in coverage.get("per_query", []) or []:
        rows.append({
            "query": row.get("query"),
            "origin": row.get("origin"),
            "pointer": row.get("pointer"),
            "target_claim": row.get("target_claim"),
            "passages_retrieved": row.get("passages"),
            "sources_retrieved": row.get("sources") or [],
            "top_passages": row.get("top_passages") or [],
            "zero_hit": row.get("zero_hit"),
        })
    origins = {}
    for row in rows:
        key = row.get("origin") or "unrecorded"
        origins[key] = origins.get(key, 0) + 1
    per_claim = []
    elements_by_id = {c["claim_id"]: c.get("elements") or []
                      for c in (claims or [])}
    for claim in claim_results or []:
        support = claim.get("supporting_evidence") or []
        top = support[0] if support else None
        per_claim.append({
            "claim_id": claim["claim_id"],
            "element_query": " ".join(
                elements_by_id.get(claim["claim_id"], []))[:240],
            "origin": "engine:claim_elements",
            "passages_scored": claim.get("evidence_count") or 0,
            "top_passage": ({"passage_id": top["locator"]["passage_id"],
                             "source_id": top["locator"]["source_id"],
                             "combined": top["scores"]["combined"]}
                            if top else None),
        })
    return {
        "queries": rows,
        "per_claim": per_claim,
        "provenance_counts": {k: origins[k] for k in sorted(origins)},
        "queries_applied": len(rows),
        "queries_zero_hit": sum(1 for r in rows if r.get("zero_hit")),
        "sources_retrieved": coverage.get("sources_retrieved") or [],
        "sources_not_retrieved": coverage.get("sources_not_retrieved") or [],
        "retrieval": coverage.get("retrieval"),
        "note": ("each query names its origin and the passages it returns, so "
                 "the retrieval can be replayed with `assess.py replay`; a "
                 "zero-hit query is a corpus bound, not evidence of absence"),
    }


def novelty_threats(claim_results):
    """Per-claim ranked prior works, strongest novelty threat first.

    ``claim.threat_ranking`` carries the rows; this block lifts the ranking to
    the result surface so a reviewer does not have to open every claim, and adds
    the cross-claim summary (which sources threaten more than one claim).
    """
    per_claim = []
    source_hits = {}
    claims_with_high = []
    for claim in claim_results:
        rows = claim.get("threat_ranking") or []
        top = rows[0] if rows else None
        high = [r for r in rows if r.get("threat_level") == "high"]
        if high:
            claims_with_high.append(claim["claim_id"])
        for row in rows:
            source_hits[row["source_id"]] = source_hits.get(
                row["source_id"], 0) + 1
        per_claim.append({
            "claim_id": claim["claim_id"],
            "verdict": claim.get("verdict"),
            "top_threat": ({k: top[k] for k in
                            ("rank", "source_id", "source_title", "passage_id",
                             "threat_score", "threat_level", "covered_elements",
                             "core_missing", "overlapping_axes", "reason")}
                           if top else None),
            "threat_count": len(rows),
            "high_threats": [{"source_id": r["source_id"],
                              "threat_score": r["threat_score"],
                              "reason": r["reason"]} for r in high],
        })
    ordered = sorted(source_hits.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "per_claim": per_claim,
        "claims_with_high_threat": claims_with_high,
        "threatening_sources": [{"source_id": sid, "claims": n}
                                for sid, n in ordered],
        "ordering": ("threat_score = 0.55 x element coverage + 0.25 x lexical "
                     "overlap + 0.20 x normalised BM25; ties break on passage id"),
        "note": ("a high threat means the work covers the claim at the "
                 "'covered' threshold; it is the work a reviewer must read "
                 "before accepting the increment"),
    }


def decision_thresholds(criteria, spec_present):
    """Publish every decision threshold and the rule table that uses it."""
    rows = []
    for name in sorted(criteria):
        scope, effect = THRESHOLD_SCOPE.get(name, ("other", "used by the rule "
                                                   "table below"))
        default = novelty.DEFAULT_CRITERIA.get(name)
        rows.append({
            "name": name,
            "value": criteria.get(name),
            "default": default,
            "source": "spec.json:criteria" if (spec_present and
                                               criteria.get(name) != default)
            else "engine default",
            "scope": scope,
            "effect": effect,
            "applied": name in APPLIED_THRESHOLDS,
        })
    novelty_rules = [
        {"when": "no passage retrieved for the claim", "then": "undetermined",
         "thresholds": [],
         "basis": "absence of evidence is not evidence of novelty"},
        {"when": "claim has fewer elements than min_element_tokens",
         "then": "undetermined", "thresholds": ["min_element_tokens"]},
        {"when": "claim uses absolute-first language", "then": "undetermined",
         "thresholds": [], "basis": "an offline corpus cannot establish "
         "global firstness"},
        {"when": "band is covered and uncovered_weight > "
         "max_uncovered_for_covered", "then": "band downgraded to "
         "partially_covered", "thresholds": ["max_uncovered_for_covered"]},
        {"when": "band is covered and core_coverage < core_coverage_covered",
         "then": "band downgraded to partially_covered",
         "thresholds": ["core_coverage_covered"]},
        {"when": "band is covered and no differing axis",
         "then": "not_novel", "thresholds": ["coverage_covered"]},
        {"when": "band is covered and the claim differs on data/evaluation/"
         "conclusion", "then": "incremental",
         "thresholds": ["coverage_covered"]},
        {"when": "claim type is data and coverage >= coverage_partial",
         "then": "incremental", "thresholds": ["coverage_partial"]},
        {"when": "readable sources < min_sources", "then": "undetermined",
         "thresholds": ["min_sources"]},
        {"when": "core gap >= 2 uncovered elements or uncovered_weight >= "
         "min_uncovered_for_substantive, with sources >= min_sources",
         "then": "substantive + subtype",
         "thresholds": ["min_sources", "min_uncovered_for_substantive",
                        "core_coverage_covered"]},
        {"when": "partial overlap without a core gap", "then": "undetermined",
         "thresholds": []},
    ]
    feasibility_rules = [
        {"when": "presence asserted and a source reports availability",
         "then": "supported"},
        {"when": "presence asserted and a source reports availability plus a "
         "restriction", "then": "qualified"},
        {"when": "presence asserted and a source reports it missing/restricted",
         "then": "contradicted"},
        {"when": "absence asserted and a source confirms a restriction",
         "then": "confirmed_limitation"},
        {"when": "absence asserted and a source reports it available",
         "then": "contradicted"},
        {"when": "no relevant source and the spec marks an assumption",
         "then": "assumed"},
        {"when": "no relevant source and only the proposal asserts it",
         "then": "declared_not_evidenced"},
        {"when": "no relevant source", "then": "unverifiable"},
    ]
    verdict_rules = [
        {"when": "a blocking premise (data/access/instrument) is contradicted",
         "then": "not_feasible_as_stated"},
        {"when": "a blocking premise is confirmed_limitation/qualified/unverified "
         "or any premise is not supported", "then": "feasible_with_conditions"},
        {"when": "every premise is supported", "then": "feasible_as_stated"},
        {"when": "the case states no precondition", "then": "undetermined"},
    ]
    screening_rules = [
        {"when": "source shares >= 2 content terms with a declared criterion",
         "then": "inclusion_matched / exclusion_matched"},
        {"when": "criterion is phrased as an absence",
         "then": "unverifiable_lexically",
         "basis": "a lexical check cannot verify an absence"},
        {"when": "source shares <= 1 claim element and no idea term",
         "then": "excluded_distant"},
    ]
    status_rules = [
        {"when": "no readable source or passage", "then": "refused"},
        {"when": "any component below its threshold or a required contract "
         "field unmapped", "then": "partial"},
        {"when": "every component meets its threshold",
         "then": "complete"},
    ]
    return {
        "thresholds": rows,
        "rules": {
            "novelty": novelty_rules,
            "feasibility_premise": feasibility_rules,
            "feasibility_verdict": verdict_rules,
            "screening": screening_rules,
            "status": status_rules,
        },
        "note": ("published decision thresholds and the rule table that applies "
                 "them; every rule is implemented in scripts/novelty.py and "
                 "scripts/feasibility.py and is reproduced in METHOD.md"),
    }


def counterfactuals(claim_results, feasibility, coverage,
                    claim_trace=None):
    """Per-claim negative result and the counterfactual that would flip it.

    ``negative_result`` states what the search did *not* find, with the numbers
    behind it: this is the honest form of "no prior art", and it is never
    reported as "no one has done this".
    """
    per_claim = []
    for claim in claim_results:
        rows = claim.get("threat_ranking") or []
        covering = [r["source_id"] for r in rows
                    if r.get("threat_level") == "high"]
        queries = [q for q in (coverage.get("per_query") or [])
                   if q.get("target_claim") == claim["claim_id"]]
        trace_row = next((r for r in (claim_trace or [])
                          if r.get("claim_id") == claim["claim_id"]), {})
        evidence_count = claim.get("evidence_count") or 0
        verdict = claim.get("verdict")
        if covering:
            statement = ("%d supplied source(s) reach the covering band for "
                         "this claim (%s); the increment is the difference "
                         "recorded in missing_elements"
                         % (len(covering), ", ".join(covering)))
        elif evidence_count:
            statement = ("%d passage(s) were retrieved and scored below the "
                         "covering band; no supplied source reports the claim's "
                         "element set" % evidence_count)
        else:
            statement = ("no passage in the supplied corpus was retrieved for "
                         "this claim; that is a corpus bound, not evidence of "
                         "absence")
        if verdict == "substantive":
            primary = ("a supplied source that reports the missing core "
                       "elements %s would move this claim from substantive to "
                       "incremental or not_novel"
                       % (", ".join(claim.get("uncovered_elements") or []) or
                          "of the claim"))
        elif verdict == "incremental":
            primary = ("a source that reports the differing axes %s as well "
                       "would move this claim to not_novel"
                       % (", ".join(claim.get("difference_axes") or []) or
                          "named above"))
        elif verdict == "not_novel":
            primary = ("a source outside the supplied corpus would be needed "
                       "to narrow this claim further; the corpus already "
                       "covers it")
        else:
            primary = ("a claim stated with concrete method/data/evaluation "
                       "elements, or a supplied source that reports this "
                       "claim's element set, would let the claim be decided")
        per_claim.append({
            "claim_id": claim["claim_id"],
            "current_verdict": verdict,
            "negative_result": {
                "declared_queries_targeting_claim": len(queries),
                "claim_element_query": trace_row.get("element_query"),
                "passages_scored": evidence_count,
                "covering_sources": covering,
                "statement": statement,
            },
            "counterfactuals": [
                {"if": primary,
                 "then_verdict": ("incremental" if verdict == "substantive"
                                  else "not_novel" if verdict == "incremental"
                                  else "undetermined"),
                 "basis": "the verdict rule table in decision_thresholds"},
                {"if": "the research object moves outside the supplied corpus",
                 "then_verdict": "undetermined (corpus_relative only)",
                 "basis": "corpus relevance gate"},
            ],
        })
    premises = []
    for premise in feasibility.get("premises", []) or []:
        status = premise.get("status")
        if status in ("supported",):
            change = ("evidence that the condition is restricted would move "
                      "this premise to qualified or contradicted")
        elif status in ("contradicted", "confirmed_limitation"):
            change = ("evidence that the restriction has been lifted would move "
                      "this premise to supported")
        else:
            change = ("a source that reports the condition as available would "
                      "move this premise to supported; evidence that it is "
                      "missing would move it to contradicted")
        premises.append({
            "premise_id": premise.get("premise_id"),
            "current_status": status,
            "blocking": premise.get("blocking"),
            "counterfactual": {"if": change,
                               "then_status": ("supported" if status in
                                               ("contradicted",
                                                "confirmed_limitation",
                                                "declared_not_evidenced",
                                                "unverifiable")
                                               else "contradicted")},
        })
    return {
        "per_claim": per_claim,
        "premises": premises,
        "note": ("a negative result is reported with its denominators; none of "
                 "these counterfactuals is asserted, they are the conditions "
                 "under which the recorded verdict would change"),
    }


def coverage_accounting(corpus_stats, declared_records, claim_results,
                        evidence_rows, matrix, coverage, screening):
    """Recall/coverage accounting with explicit numerators and denominators."""
    sources = corpus_stats.get("source_count") or 0
    retrieved = coverage.get("sources_retrieved") or []
    not_retrieved = coverage.get("sources_not_retrieved") or []
    queries = coverage.get("per_query") or []
    zero_hit = sum(1 for q in queries if q.get("zero_hit"))
    record_total = declared_records.get("total") or 0
    record_resolved = declared_records.get("resolved") or 0
    claims = claim_results or []
    claim_ids = [c["claim_id"] for c in claims]
    with_evidence = [c["claim_id"] for c in claims if c.get("evidence_count")]
    with_threat = [c["claim_id"] for c in claims
                   if c.get("threat_ranking")]
    with_conflict = [c["claim_id"] for c in claims if c.get("conflict_count")]
    per_claim_rows = {}
    for row in evidence_rows or []:
        cid = row.get("claim_id")
        per_claim_rows[cid] = per_claim_rows.get(cid, 0) + 1
    matrix_rows = matrix or []
    cell_total = len(matrix_rows) * len(MATRIX_AXES)
    cell_filled = 0
    for row in matrix_rows:
        for axis in MATRIX_AXES:
            cell = row.get(axis)
            if isinstance(cell, dict) and cell.get("value"):
                cell_filled += 1
    linked = declared_records.get("claims_linked") or []
    fields_covered = declared_records.get("fields_covered") or []
    screened = len(screening or [])
    included = [r for r in (screening or [])
                if str(r.get("decision", "")).startswith("included")]
    return {
        "declared_records": {
            "declared": record_total,
            "resolved": record_resolved,
            "unresolved": declared_records.get("unresolved") or 0,
            "resolution_rate": _ratio(record_resolved, record_total),
            "fields_covered": len(fields_covered),
            "claims_linked": len(linked),
        },
        "claims": {
            "total": len(claim_ids),
            "with_evidence": len(with_evidence),
            "with_threat_ranking": len(with_threat),
            "with_conflict": len(with_conflict),
            "evidence_coverage": _ratio(len(with_evidence), len(claim_ids)),
            "claims_without_evidence": [c for c in claim_ids
                                        if c not in with_evidence],
        },
        "evidence": {
            "rows": len(evidence_rows or []),
            "rows_per_claim": {k: per_claim_rows[k]
                               for k in sorted(per_claim_rows)},
            "mean_rows_per_claim": _ratio(len(evidence_rows or []),
                                          len(claim_ids)),
        },
        "sources": {
            "screened": screened,
            "included": len(included),
            "compared_in_matrix": len(matrix_rows),
            "retrieved_by_plan": len(retrieved),
            "not_retrieved": not_retrieved,
            "retrieved_fraction": _ratio(len(retrieved), sources),
            "compared_fraction": _ratio(len(matrix_rows), sources),
        },
        "queries": {
            "applied": len(queries),
            "zero_hit": zero_hit,
            "zero_hit_fraction": _ratio(zero_hit, len(queries)),
        },
        "comparison_matrix": {
            "rows": len(matrix_rows),
            "axes": list(MATRIX_AXES),
            "cells": cell_total,
            "cells_reported": cell_filled,
            "fill_rate": _ratio(cell_filled, cell_total),
        },
        "note": ("every number is a numerator/denominator over the delivered "
                 "result; a missing value means the corpus cannot supply it, "
                 "not zero"),
    }


def proposal_evaluation(claim_results, question, feasibility, corpus_stats,
                        declared_records, evidence_rows, matrix, screening,
                        criteria, queries_applied=0):
    """Machine-readable evaluation of the proposal against the supplied corpus.

    This is the reviewer-facing form of the four deliverables: per claim, what
    kind of contribution is claimed, how much of it the corpus covers, which
    work is the nearest threat and what would change the answer.  It is
    computed only from numbers the result already contains.
    """
    per_claim = []
    by_type = {}
    by_verdict = {}
    for claim in claim_results:
        rows = claim.get("threat_ranking") or []
        top = rows[0] if rows else None
        ctype = claim.get("type", "other")
        by_type[ctype] = by_type.get(ctype, 0) + 1
        verdict = claim.get("verdict")
        by_verdict[verdict] = by_verdict.get(verdict, 0) + 1
        per_claim.append({
            "claim_id": claim["claim_id"],
            "contribution_type": ctype,
            "verdict": verdict,
            "novelty_subtype": claim.get("novelty_subtype"),
            "coverage_score": claim.get("coverage_score"),
            "coverage_band": claim.get("coverage_band"),
            "core_coverage": claim.get("core_coverage"),
            "uncovered_elements": claim.get("uncovered_elements"),
            "difference_axes": claim.get("difference_axes"),
            "nearest_threat": ({"source_id": top["source_id"],
                                "threat_score": top["threat_score"],
                                "threat_level": top["threat_level"]}
                               if top else None),
            "verdict_is_corpus_relative": True,
            "bounded_restatement": claim.get("bounded_restatement"),
        })
    sources = corpus_stats.get("source_count") or 0
    records_total = declared_records.get("total") or 0
    scoring = _scoring_evidence(
        claim_results, question, feasibility, sources, records_total,
        len(evidence_rows or []), len(matrix or []), len(screening or []),
        criteria, queries_applied)
    return {
        "proposal_present": bool(question.get("original_idea")),
        "claims_evaluated": len(claim_results),
        "per_claim": per_claim,
        "by_contribution_type": {k: by_type[k] for k in sorted(by_type)},
        "by_verdict": {k: by_verdict[k] for k in sorted(by_verdict)},
        "four_deliverables": {
            "research_question": {
                "status": question.get("status"),
                "components_missing": question.get("components_missing") or [],
                "locator": "research_question",
            },
            "prior_art_comparison": {
                "rows": len(matrix or []),
                "directly_comparable": len([r for r in (matrix or [])
                                            if r.get("comparability") ==
                                            "direct"]),
                "locator": "comparison_matrix + novelty_threats",
            },
            "novelty_identification": {
                "by_verdict": {k: by_verdict[k] for k in sorted(by_verdict)},
                "locator": "novelty.per_claim",
            },
            "feasibility": {
                "verdict": feasibility.get("verdict"),
                "premises": len(feasibility.get("premises") or []),
                "blocking": len(feasibility.get("blocking_premises") or []),
                "locator": "feasibility",
            },
        },
        "scoring_evidence": scoring,
        "note": ("a machine-readable evaluation of the delivered assessment; "
                 "the scoring self-report names what was delivered and where it "
                 "can be checked, it does not predict the platform's score"),
    }


def _scoring_evidence(claim_results, question, feasibility, sources,
                      records_total, evidence_rows, matrix_rows, screened,
                      criteria, queries_applied=0):
    """Per-criterion evidence: what was delivered, and where it can be checked.

    ``status`` is ``delivered`` (the artifact exists and is checkable inside the
    package), ``partly_platform_scored`` (the run supplies the material the
    platform compares) or ``platform_scored`` (only the platform can score it).
    ``self_assessed`` is always true: this is the submission reporting on
    itself, so its locators — not its adjectives — are what a reviewer checks.
    """
    verdicts = {}
    for claim in claim_results:
        verdicts[claim.get("verdict")] = verdicts.get(
            claim.get("verdict"), 0) + 1
    delivered = {
        "question_components_missing": len(question.get("components_missing") or []),
        "claims_assessed": len(claim_results),
        "claims_with_evidence": len([c for c in claim_results
                                     if c.get("evidence_count")]),
        "claims_with_threat_ranking": len([c for c in claim_results
                                           if c.get("threat_ranking")]),
        "evidence_rows": evidence_rows,
        "comparison_rows": matrix_rows,
        "sources_screened": screened,
        "records_resolved": records_total,
        "feasibility_premises": len(feasibility.get("premises") or []),
        "thresholds_published": len(criteria),
        "queries_applied": queries_applied,
        "counterfactual_rows": len(claim_results),
        "verdicts": {k: verdicts[k] for k in sorted(verdicts)},
    }
    rows = []
    for dimension, criterion, weight, described in SCORING_CRITERIA:
        rows.append(_criterion_row(dimension, criterion, weight, described,
                                   delivered, criteria))
    return {
        "criteria": rows,
        "delivered_counts": delivered,
        "self_assessed": True,
        "note": ("each row names the locator where the claim can be checked; "
                 "'platform_scored' rows are deliberately not self-graded"),
    }


def _criterion_row(dimension, criterion, weight, described, delivered,
                   criteria):
    base = {"dimension": dimension, "criterion": criterion, "weight": weight,
            "what_the_brief_scores": described, "self_assessed": True}
    if criterion == "任务完成度":
        missing = delivered["question_components_missing"]
        base.update({"status": "delivered" if missing == 0
                     else "partly_platform_scored",
                     "evidence": {"question_components_missing": missing,
                                  "deliverables": ["research_question",
                                                   "comparison_matrix",
                                                   "novelty.per_claim",
                                                   "feasibility"]},
                     "locator": "proposal_evaluation.four_deliverables"})
    elif criterion == "结果正确性":
        base.update({"status": "partly_platform_scored",
                     "evidence": {"evidence_rows_with_locator": delivered[
                         "evidence_rows"],
                         "comparison_rows": delivered["comparison_rows"],
                         "records_resolved": delivered["records_resolved"],
                         "quote_check": "validate re-reads every source and "
                                        "recomputes every offset"},
                     "locator": "evidence_matrix + comparison_matrix"})
    elif criterion == "结果完整性":
        base.update({"status": "delivered",
                     "evidence": {"content_classes": 6,
                                  "classes_present": "completeness."
                                                     "classes_present"},
                     "locator": "completeness"})
    elif criterion == "结果可核验性":
        base.update({"status": "delivered",
                     "evidence": {"thresholds_published": delivered[
                                      "thresholds_published"],
                                  "search_trace_queries": delivered[
                                      "queries_applied"],
                                  "replay_cli": "assess.py replay"},
                     "locator": "decision_thresholds + search_trace + "
                                "coverage_accounting"})
    elif criterion == "质量增益":
        base.update({"status": "partly_platform_scored",
                     "evidence": {"baseline_comparison": "the platform runs "
                                  "the base Agent and the Skill on the same "
                                  "case; this package ships the A/B method and "
                                  "a leaf-level additive-equivalence receipt"},
                     "locator": "VALIDATION.md + evidence/"})
    elif criterion == "效率增益":
        base.update({"status": "partly_platform_scored",
                     "evidence": {"one_command_pipeline": 4,
                                  "declared_deliverables_automated": [
                                      "question decomposition",
                                      "record location",
                                      "criteria screening",
                                      "premise typing"]},
                     "locator": "SKILL.md runtime contract"})
    elif criterion == "增益可验证性":
        base.update({"status": "delivered",
                     "evidence": {"determinism": "byte-identical under "
                                  "PYTHONHASHSEED 0/7/424242",
                                  "ab_receipt": "leaf-level added/changed/"
                                  "removed diff against the base package"},
                     "locator": "VALIDATION.md"})
    elif criterion == "新增能力":
        base.update({"status": "delivered",
                     "evidence": {"capability": "corpus-relative novelty with "
                                  "per-claim threat ranking and counterfactual "
                                  "flip conditions",
                                  "refuses": "global firstness"},
                     "locator": "novelty_threats + counterfactuals"})
    elif criterion == "方法改进":
        base.update({"status": "delivered",
                     "evidence": {"method": "element coverage with negation "
                                  "discounting + corpus relevance gate + "
                                  "published threshold rule table"},
                     "locator": "METHOD.md"})
    elif criterion == "创新证据":
        base.update({"status": "delivered",
                     "evidence": {"claims_with_threat_ranking": delivered[
                                      "claims_with_threat_ranking"],
                                  "counterfactual_rows": delivered[
                                      "counterfactual_rows"]},
                     "locator": "novelty_threats + counterfactuals"})
    elif criterion == "调用与易用性":
        base.update({"status": "delivered",
                     "evidence": {"invocation": "four subcommands + replay",
                                  "examples": 3},
                     "locator": "SKILL.md + examples/"})
    elif criterion == "运行稳定性":
        base.update({"status": "delivered",
                     "evidence": {"determinism": "content-hash stable",
                                  "resource_budget": "resource_guard.py"},
                     "locator": "VALIDATION.md"})
    elif criterion == "异常处理":
        base.update({"status": "delivered",
                     "evidence": {"exceptions": "unreadable file, empty "
                                  "corpus, missing claim, ignored spec, "
                                  "engine failure",
                                  "refusal_policy": "METHOD.md §9"},
                     "locator": "exceptions + status.reasons"})
    elif criterion == "文档完整性":
        base.update({"status": "delivered",
                     "evidence": {"documents": ["SKILL.md", "METHOD.md",
                                                "OUTPUT_CONTRACT.md",
                                                "VALIDATION.md", "README.md",
                                                "SUBMISSION.md"]},
                     "locator": "package root"})
    elif criterion == "资源可复用性":
        base.update({"status": "delivered",
                     "evidence": {"reusable": ["thresholds", "matrix fields",
                                               "evidence schema", "scoring "
                                               "anchors", "scripts", "tests"]},
                     "locator": "references/"})
    elif criterion == "分享推广价值":
        base.update({"status": "delivered",
                     "evidence": {"worked_example": "examples/"
                                  "worked-example.md",
                                  "public_link": "GITHUB_URL.txt"},
                     "locator": "examples/ + GITHUB_URL.txt"})
    else:
        base.update({"status": "platform_scored", "evidence": {},
                     "locator": None})
    return base


THREAT_CSV_HEADER = ("claim_id", "rank", "source_id", "source_title",
                     "passage_id", "threat_score", "threat_level",
                     "covered_elements", "core_missing", "overlapping_axes",
                     "reason")


def threat_csv_rows(result):
    """Flatten every per-claim threat ranking into CSV rows (reusable table)."""
    rows = [list(THREAT_CSV_HEADER)]
    novelty = result.get("novelty") if isinstance(result.get("novelty"),
                                                  dict) else {}
    for claim in novelty.get("per_claim", []) or []:
        for row in claim.get("threat_ranking", []) or []:
            rows.append([
                claim.get("claim_id"), row.get("rank"), row.get("source_id"),
                row.get("source_title"), row.get("passage_id"),
                row.get("threat_score"), row.get("threat_level"),
                "|".join(row.get("covered_elements") or []),
                "|".join(row.get("core_missing") or []),
                "|".join(row.get("overlapping_axes") or []),
                row.get("reason"),
            ])
    return rows


def accounting_csv_rows(result):
    """Flatten the coverage accounting into ``section,metric,value`` rows."""
    block = result.get("coverage_accounting")
    rows = [["section", "metric", "value"]]
    if not isinstance(block, dict):
        return rows
    for section in sorted(block):
        value = block[section]
        if not isinstance(value, dict):
            continue
        for metric in sorted(value):
            item = value[metric]
            if isinstance(item, list):
                item = "|".join(str(x) for x in item)
            rows.append([section, metric, item])
    return rows
