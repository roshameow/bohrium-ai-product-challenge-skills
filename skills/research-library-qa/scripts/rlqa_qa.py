#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Retrieval, claim validation, contract-safe assembly, validation and manifests.

The deterministic scripts do the bookkeeping. The runtime Agent reads evidence
packets and writes claims; every claim is then re-checked against the indexed
text before it can enter result.json. No source, no claim.
"""

from __future__ import annotations

import glob
import os
import re
import shutil

from rlqa_common import (
    ANSWERS_SCHEMA, CLAIM_TYPES, CONFLICTS_SCHEMA, DEFAULT_LIMITS,
    OVERRIDES_SCHEMA, POLICY_VERSION, REFUSAL_REASONS, SCHEMA_VERSION,
    SKILL_VERSION, STATUS_VALUES, SkillError, canonical_json, canonical_jsonl,
    entry_id_for, normalize_text, numbers_conflict, polarity, read_json,
    read_jsonl, relpath_posix, sha256_file, sha256_text, short_id, term_matches,
    tokenize, write_json, write_jsonl, split_query_terms, ordered_unique,
)

CONTRACT_KEYWORDS = [
    ("inventory", ("inventory", "files", "file_list", "filelist", "materials",
                   "material_list", "documents", "document_list", "directory",
                   "tree", "catalog", "清单", "目录", "文件")),
    ("metadata", ("metadata", "meta", "fields", "元数据")),
    ("versions", ("version", "versions", "version_graph", "version_relations",
                  "revision", "history", "版本", "关系")),
    ("duplicates", ("duplicate", "duplicates", "dedup", "dup", "重复")),
    ("aliases", ("alias", "aliases", "别名", "别名表")),
    ("answers", ("answer", "answers", "qa", "question", "questions", "response",
                 "responses", "问答", "回答", "答案")),
    ("claims", ("claim", "claims", "finding", "findings", "statement", "statements",
                "断言", "论断")),
    ("evidence", ("evidence", "citation", "citations", "sources", "references",
                  "source", "证据", "引用", "来源")),
    ("anchors", ("anchor", "anchors", "locator", "locators", "coordinates", "坐标")),
    ("coverage", ("coverage", "scope", "range", "检索范围", "覆盖")),
    ("permissions", ("permission", "permissions", "access", "权限")),
    ("uncertainties", ("uncertainty", "uncertainties", "limitation", "limitations",
                       "unknown", "gaps", "不确定性", "限制")),
    ("failures", ("failure", "failures", "error", "errors", "skip", "skipped",
                  "recovery", "失败", "跳过", "恢复")),
    ("operations", ("operation", "operations", "log", "logs", "change", "changes",
                    "audit", "history", "操作", "日志", "记录")),
    ("status", ("status", "state", "run_status", "结果状态", "状态")),
    ("summary", ("summary", "overview", "abstract", "conclusion", "摘要", "概述")),
    ("questions", ("questions", "question_list", "query", "queries", "问题")),
    ("rubric", ("rubric", "checklist", "checks", "criteria", "scoring", "评分")),
    ("knowledge", ("knowledge", "structure", "index", "knowledge_base", "知识")),
    ("paths", ("path", "paths", "artifact", "artifacts", "output", "outputs",
               "deliverable", "deliverables", "产物")),
]


def match_contract_key(key: str):
    norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(key).lower())
    for canonical, words in CONTRACT_KEYWORDS:
        for word in words:
            if norm == word:
                return canonical
    for canonical, words in CONTRACT_KEYWORDS:
        for word in words:
            if len(word) >= 3 and word in norm:
                return canonical
    return None


# ---------------------------------------------------------------------------
# Index loading
# ---------------------------------------------------------------------------

def load_index(index_dir: str):
    def must(name):
        path = os.path.join(index_dir, name)
        if not os.path.isfile(path):
            raise SkillError("index artifact missing: %s (run `rlqa.py index` first)" % path)
        return path

    index = {
        "index_dir": os.path.abspath(index_dir),
        "meta": read_json(must("index_meta.json")),
        "inventory": read_json(must("inventory.json")),
        "documents": read_json(must("documents.json")),
        "anchors": read_jsonl(must("anchors.jsonl")),
        "duplicates": read_json(must("duplicates.json")),
        "aliases": read_json(must("aliases.json")),
        "version_graph": read_json(must("version_graph.json")),
        "conflict_candidates": read_json(must("conflict_candidates.json")),
        "coverage": read_json(must("coverage.json")),
    }
    index["anchors_by_id"] = {a["anchor_id"]: a for a in index["anchors"]}
    index["docs_by_id"] = {d["document_id"]: d for d in index["documents"]["documents"]}
    index["extracts"] = {}
    extract_dir = os.path.join(index_dir, "extracts")
    if os.path.isdir(extract_dir):
        for name in sorted(os.listdir(extract_dir)):
            if name.endswith(".json"):
                try:
                    payload = read_json(os.path.join(extract_dir, name))
                except Exception:
                    continue
                index["extracts"][payload.get("entry_id", name[:-5])] = payload
    return index


def anchor_full_text(index, anchor):
    payload = index["extracts"].get(anchor.get("entry_id"))
    if not payload:
        return None
    text = payload.get("canonical_text", "")
    start, end = anchor.get("char_start"), anchor.get("char_end")
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    if start < 0 or end > len(text) or start >= end:
        return None
    return text[start:end]


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

def document_frequencies(anchors):
    seen = {}
    df = {}
    for anchor in anchors:
        tokens = tokenize(anchor.get("excerpt", ""))
        seen[anchor["anchor_id"]] = tokens
        for token in tokens:
            df[token] = df.get(token, 0) + 1
    return seen, df, max(1, len(anchors))


def score_anchor(anchor, terms, token_sets, doc_freq, n_docs):
    norm = normalize_text(" ".join([anchor.get("excerpt", ""),
                                    anchor.get("unit", ""),
                                    anchor.get("context") or ""]))
    tokens = token_sets.get(anchor["anchor_id"], set())
    matched = [t for t in terms if term_matches(t, norm, tokens)]
    if not matched:
        return 0.0, []
    import math
    weight = 0.0
    for term in matched:
        df = doc_freq.get(term, 0)
        weight += math.log(1 + n_docs / max(1, df))
    if len(matched) == len(terms) and len(terms) > 1:
        weight *= 1.5
    return round(weight, 4), matched


def retrieve(index, question: dict, explicit_terms=None, k=8, max_chars=420,
             include_states=None):
    terms = list(explicit_terms or [])
    phrase = None
    qtext = question.get("question", "")
    quoted = re.findall(r"[\"“”']([^\"“”']{3,80})[\"“”']", qtext)
    if quoted:
        phrase = quoted[0]
    if not terms:
        terms = split_query_terms(qtext)
    token_sets, doc_freq, n_docs = document_frequencies(index["anchors"])
    stage_stats = []
    phrase_hits = []
    if phrase:
        for anchor in index["anchors"]:
            norm = normalize_text(anchor.get("excerpt", ""))
            if normalize_text(phrase) in norm:
                phrase_hits.append(anchor["anchor_id"])
        stage_stats.append({"stage": "phrase", "phrase": phrase,
                            "hits": len(phrase_hits)})
    scored = []
    for anchor in index["anchors"]:
        if include_states:
            if anchor.get("version_state") not in include_states:
                continue
        score, matched = score_anchor(anchor, terms, token_sets, doc_freq, n_docs)
        if score <= 0:
            continue
        if phrase and anchor["anchor_id"] in phrase_hits:
            score = round(score + 5.0, 4)
        scored.append((score, matched, anchor))
    scored.sort(key=lambda row: (-row[0], row[2]["anchor_id"]))
    stage_stats.append({"stage": "term_score", "terms": terms,
                        "candidates": len(scored)})
    selected = scored[:k]
    packets = []
    for score, matched, anchor in selected:
        full = anchor_full_text(index, anchor)
        excerpt = (full if full is not None else anchor.get("excerpt", ""))[:max_chars]
        packets.append({
            "anchor_id": anchor["anchor_id"],
            "document_id": anchor["document_id"],
            "relpath": anchor["relpath"],
            "locator": anchor["locator"],
            "page": anchor.get("page"),
            "page_unit": anchor.get("page_unit"),
            "unit": anchor.get("unit"),
            "line_start": anchor.get("line_start"),
            "line_end": anchor.get("line_end"),
            "excerpt": excerpt,
            "excerpt_sha256": anchor.get("excerpt_sha256"),
            "extraction_quality": anchor.get("extraction_quality"),
            "ocr_confidence": anchor.get("ocr_confidence"),
            "work_id": anchor.get("work_id"),
            "version_kind": anchor.get("version_kind"),
            "version_state": anchor.get("version_state"),
            "context": anchor.get("context"),
            "matched_terms": matched,
            "score": score,
        })
    metadata_hits = metadata_search(index, terms, qtext)
    zero_reason = None
    strong = any(len(p["matched_terms"]) == len(terms) and len(terms) >= 2
                 for p in packets)
    if not strong and packets:
        best = max(len(p["matched_terms"]) / max(1, len(terms)) for p in packets)
        strong = best >= 0.6
    evidence_strength = "strong" if strong else ("weak" if packets else "none")
    if not packets:
        zero_reason = classify_zero(index, terms)
        refusal_hints = zero_reason
    elif not strong:
        refusal_hints = classify_zero(index, terms)
        refusal_hints = dict(refusal_hints)
        refusal_hints["detail"] = ("weak term overlap only; do not answer from these "
                                   "anchors unless one states the fact directly")
        refusal_hints["weak_best_ratio"] = round(
            max(len(p["matched_terms"]) / max(1, len(terms)) for p in packets), 3)
    else:
        refusal_hints = None
    nonreport_re = re.compile(
        r"(does not report|did not report|not reported|not measured|not tested|"
        r"not available|no [a-z ]{0,30}data|no [a-z ]{0,20}experiment|"
        r"未报告|未测量|未检测|没有.{0,12}数据)", re.I)
    nonreporting = []
    for packet in packets:
        if nonreport_re.search(packet["excerpt"]):
            nonreporting.append({"anchor_id": packet["anchor_id"],
                                 "relpath": packet["relpath"],
                                 "locator": packet["locator"]})
    if nonreporting:
        if refusal_hints is None:
            refusal_hints = {}
        refusal_hints = dict(refusal_hints)
        refusal_hints["explicit_non_reporting"] = nonreporting
        refusal_hints.setdefault("detail", "")
        refusal_hints["detail"] += (" ; anchors explicitly state that the information is "
                                    "not reported, which supports absent_in_index")
    return {
        "schema": "rlqa-retrieval-1",
        "policy_version": POLICY_VERSION,
        "question_id": question.get("question_id"),
        "question": qtext,
        "question_source": question.get("source"),
        "terms": terms,
        "phrase": phrase,
        "strategy": stage_stats,
        "metadata_hits": metadata_hits,
        "anchors": packets,
        "scope": {
            "documents_in_index": len(index["documents"]["documents"]),
            "documents_with_anchors": sum(1 for d in index["documents"]["documents"]
                                          if d.get("anchor_count", 0) > 0),
            "anchors_scanned": len(index["anchors"]),
            "index_core_fingerprint": index["meta"].get("core_fingerprint"),
        },
        "evidence_strength": evidence_strength,
        "refusal_hints": refusal_hints,
        "zero_reason_candidates": zero_reason,
        "receipt": {
            "queries_executed": 1,
            "stages": len(stage_stats),
            "returned": len(packets),
            "max_returned": k,
        },
    }


def metadata_search(index, terms, qtext):
    """Alias/title/metadata lookup so name questions are not silent misses."""
    hits = []
    for alias in index["aliases"].get("aliases", []):
        if alias.get("status") != "resolved":
            continue
        if any(term_matches(t, normalize_text(alias.get("alias", "")), set())
               for t in terms) or normalize_text(alias.get("alias", "")) in normalize_text(qtext):
            hits.append({"kind": "alias", "alias": alias["alias"],
                         "targets": alias.get("targets", []),
                         "evidence": alias.get("evidence", [])})
    for doc in index["documents"]["documents"]:
        title = ((doc.get("metadata", {}).get("title") or {}).get("winner") or "")
        doi = ((doc.get("metadata", {}).get("doi") or {}).get("winner") or "")
        hay = normalize_text(" ".join([title, doi, " ".join(doc.get("aliases", []))]))
        if not hay:
            continue
        if any(term_matches(t, hay, set()) for t in terms):
            hits.append({"kind": "document_metadata", "document_id": doc["document_id"],
                         "relpath": doc["canonical_relpath"], "title": title,
                         "doi": doi or None})
    return hits[:20]


def classify_zero(index, terms):
    """Classify a zero-hit search without blaming unrelated blocked files."""
    coverage = index["coverage"]
    unreadable = coverage["access"].get("unreadable", [])
    scan = coverage["extraction"].get("scan_or_ocr_required", [])
    unparsed = coverage["extraction"].get("unparsed", [])
    empty = coverage["extraction"].get("empty", [])
    searchable_docs = sum(1 for d in index["documents"]["documents"]
                          if d.get("anchor_count", 0) > 0)

    doc_hay = {}
    for doc in index["documents"]["documents"]:
        meta = doc.get("metadata", {})
        title = ((meta.get("title") or {}).get("winner") or "")
        aliases = " ".join(doc.get("aliases", []))
        hay = normalize_text(" ".join([doc.get("canonical_relpath", ""),
                                       str(title), aliases]))
        doc_hay[doc.get("canonical_relpath")] = hay

    def matched(paths):
        rows = []
        for path in paths:
            hay = doc_hay.get(path, normalize_text(path))
            tokens = tokenize(hay)
            if any(term_matches(t, hay, tokens) for t in terms):
                rows.append(path)
        return rows

    matched_scan = matched(scan)
    matched_unreadable = matched(unreadable)
    matched_unparsed = matched(unparsed)
    blocked = {
        "scan_or_ocr_required": scan,
        "unreadable_or_permission_blocked": unreadable,
        "unparsed_format": unparsed,
    }
    if searchable_docs == 0:
        for reason, paths in (("scan_or_ocr_required", scan),
                              ("unreadable_or_permission_blocked", unreadable),
                              ("unparsed_format", unparsed)):
            if paths:
                return {"reason": reason,
                        "detail": "no searchable text; blocked paths: " + ", ".join(paths[:5]),
                        "missing": "readable/extracted source text",
                        "blocked_sources": blocked}
        return {"reason": "absent_in_index",
                "detail": "no searchable document text exists in scope",
                "missing": "a non-empty readable source document",
                "blocked_sources": blocked}
    if matched_scan:
        return {"reason": "scan_or_ocr_required",
                "detail": "question terms match scan/encrypted path metadata: " +
                          ", ".join(matched_scan[:5]),
                "missing": "OCR/decrypted text for the matched document",
                "matched_blocked_sources": matched_scan,
                "blocked_sources": blocked}
    if matched_unreadable:
        return {"reason": "unreadable_or_permission_blocked",
                "detail": "question terms match unreadable path metadata: " +
                          ", ".join(matched_unreadable[:5]),
                "missing": "read access to the matched document",
                "matched_blocked_sources": matched_unreadable,
                "blocked_sources": blocked}
    if matched_unparsed:
        return {"reason": "unparsed_format",
                "detail": "question terms match an unparsed path/title: " +
                          ", ".join(matched_unparsed[:5]),
                "missing": "a supported extraction for the matched document",
                "matched_blocked_sources": matched_unparsed,
                "blocked_sources": blocked}
    detail = "no anchor matched the recorded terms in searchable documents"
    if scan or unreadable or unparsed:
        detail += "; unrelated blocked files are listed separately, not treated as the cause"
    if empty:
        detail += "; empty files provide no evidence"
    return {"reason": "absent_in_index", "detail": detail,
            "missing": "a supplied document that states the requested fact",
            "blocked_sources": blocked}


# ---------------------------------------------------------------------------
# Claim validation
# ---------------------------------------------------------------------------

def resolve_anchors(index, anchor_ids, claim_id):
    errors, warnings, resolved = [], [], []
    for anchor_id in anchor_ids or []:
        anchor = index["anchors_by_id"].get(anchor_id)
        if not anchor:
            errors.append({"code": "E_ANCHOR_UNKNOWN", "claim_id": claim_id,
                           "detail": "anchor_id not in index: %s" % anchor_id})
            continue
        full = anchor_full_text(index, anchor)
        if full is None:
            warnings.append({"code": "W_ANCHOR_TEXT_UNAVAILABLE", "claim_id": claim_id,
                             "detail": "extract for %s missing; quote not verifiable" % anchor_id})
        else:
            recomputed = sha256_text(full)
            if recomputed != anchor.get("excerpt_sha256"):
                errors.append({"code": "E_ANCHOR_HASH_MISMATCH", "claim_id": claim_id,
                               "detail": "anchor %s text hash changed since indexing" % anchor_id})
        resolved.append(anchor)
    return resolved, errors, warnings


def validate_quote(index, anchor, quote, claim_id):
    full = anchor_full_text(index, anchor)
    if full is None:
        return [{"code": "W_QUOTE_NOT_VERIFIABLE", "claim_id": claim_id,
                 "detail": "anchor %s has no extract text" % anchor["anchor_id"]}], []
    norm_full = re.sub(r"\s+", " ", full)
    norm_quote = re.sub(r"\s+", " ", quote)
    if norm_quote and norm_quote in norm_full:
        return [], [{"code": "V_QUOTE_VERIFIED", "claim_id": claim_id,
                     "detail": "quote matches anchor %s" % anchor["anchor_id"]}]
    return [{"code": "E_QUOTE_NOT_IN_ANCHOR", "claim_id": claim_id,
             "detail": "quote is not a substring of anchor %s: %r" %
                       (anchor["anchor_id"], quote[:120])}], []


def validate_answers(index, answers, conflicts=None):
    errors, warnings, claim_rows, refusals, answer_rows = [], [], [], [], []
    if not isinstance(answers, dict):
        raise SkillError("answers file must be a JSON object")
    if answers.get("schema") not in (None, ANSWERS_SCHEMA):
        warnings.append({"code": "W_ANSWERS_SCHEMA", "detail":
                         "unknown answers schema %r" % answers.get("schema")})
    questions = index["meta"].get("questions", [])
    known_q = {q["question_id"]: q for q in questions}
    answered_qids = set()
    claim_ids = set()
    family_by_doc = {}
    for family in index["version_graph"].get("families", []):
        for doc_id in family["document_ids"]:
            family_by_doc[doc_id] = family
    conflict_decisions = {}
    known_conflicts = {c["candidate_id"]: c for c in
                       index["conflict_candidates"].get("candidates", [])}
    if conflicts:
        for decision in conflicts.get("decisions", []) or []:
            candidate_id = decision.get("candidate_id")
            if candidate_id in conflict_decisions:
                errors.append({"code": "E_DUPLICATE_CONFLICT_DECISION",
                               "detail": str(candidate_id)})
                continue
            if candidate_id not in known_conflicts:
                errors.append({"code": "E_CONFLICT_CANDIDATE_UNKNOWN",
                               "detail": str(candidate_id)})
                continue
            state = decision.get("decision")
            if state not in ("confirmed_conflict", "not_conflict", "version_difference", "open"):
                errors.append({"code": "E_CONFLICT_DECISION_INVALID",
                               "detail": "%s: %r" % (candidate_id, state)})
                continue
            if state != "open" and not str(decision.get("explanation") or "").strip():
                errors.append({"code": "E_CONFLICT_EXPLANATION_MISSING",
                               "detail": str(candidate_id)})
            cited = decision.get("evidence") or []
            allowed = {known_conflicts[candidate_id]["a_anchor"],
                       known_conflicts[candidate_id]["b_anchor"]}
            if cited and not set(cited).issubset(allowed):
                errors.append({"code": "E_CONFLICT_EVIDENCE_MISMATCH",
                               "detail": "%s evidence must use candidate anchors" % candidate_id})
            conflict_decisions[candidate_id] = decision
    for idx, answer in enumerate(answers.get("answers", []) or []):
        qid = answer.get("question_id")
        if not qid:
            errors.append({"code": "E_ANSWER_WITHOUT_QUESTION_ID", "index": idx})
            continue
        if qid in answered_qids:
            errors.append({"code": "E_DUPLICATE_ANSWER", "question_id": qid})
        answered_qids.add(qid)
        state = answer.get("answer_status") or ("refused" if answer.get("refusal") else "answered")
        if state not in ("answered", "refused", "partial"):
            errors.append({"code": "E_ANSWER_STATUS_INVALID", "question_id": qid,
                           "detail": str(state)})
        claims = answer.get("claims") or []
        if state in ("answered", "partial") and not claims:
            errors.append({"code": "E_ANSWER_WITHOUT_CLAIMS", "question_id": qid,
                           "detail": "answered/partial answer needs at least one claim"})
        if state == "refused":
            refusal = answer.get("refusal") or {}
            ref_errors, ref_rows = validate_refusal(index, qid, refusal, conflict_decisions)
            errors.extend(ref_errors)
            if ref_rows:
                refusals.append(ref_rows)
        for claim in claims:
            cid = claim.get("claim_id") or short_id("cl_", qid + str(idx), 8)
            if cid in claim_ids:
                errors.append({"code": "E_DUPLICATE_CLAIM_ID", "claim_id": cid})
            claim_ids.add(cid)
            claim_type = claim.get("claim_type", "factual")
            if claim_type not in CLAIM_TYPES:
                errors.append({"code": "E_CLAIM_TYPE_INVALID", "claim_id": cid,
                               "detail": str(claim_type)})
            if claim_type == "refusal":
                errors.append({"code": "E_REFUSAL_AS_CLAIM", "claim_id": cid,
                               "detail": "use answer.refusal, not a refusal claim type"})
            if not str(claim.get("text", "")).strip():
                errors.append({"code": "E_CLAIM_EMPTY_TEXT", "claim_id": cid})
            evidence = claim.get("evidence") or []
            if not evidence:
                errors.append({"code": "E_CLAIM_WITHOUT_EVIDENCE", "claim_id": cid,
                               "detail": "no anchor; use an explicit refusal instead"})
            anchors, aerr, awarn = resolve_anchors(index, evidence, cid)
            errors.extend(aerr)
            warnings.extend(awarn)
            quote_checks = claim.get("quote_checks") or []
            support = claim.get("support", "direct")
            evidence_ids = {a["anchor_id"] for a in anchors}
            verified_quote_ids = set()
            if support == "direct" and not quote_checks and anchors:
                warnings.append({"code": "W_DIRECT_CLAIM_WITHOUT_QUOTE", "claim_id": cid,
                                 "detail": "add quote_checks for a directly supported claim"})
            for check in quote_checks:
                check_id = check.get("anchor_id")
                if check_id not in evidence_ids:
                    errors.append({"code": "E_QUOTE_NOT_CLAIM_EVIDENCE", "claim_id": cid,
                                   "detail": "quote anchor %r is not listed in claim.evidence" % check_id})
                    continue
                anchor = index["anchors_by_id"].get(check_id)
                if not anchor:
                    errors.append({"code": "E_QUOTE_ANCHOR_UNKNOWN", "claim_id": cid,
                                   "detail": str(check_id)})
                    continue
                qerr, qok = validate_quote(index, anchor, check.get("quote", ""), cid)
                errors.extend(qerr)
                warnings.extend(qok)
                if not qerr:
                    verified_quote_ids.add(check_id)
            if support == "direct" and anchors and not verified_quote_ids:
                errors.append({"code": "E_DIRECT_CLAIM_WITHOUT_VERIFIED_QUOTE",
                               "claim_id": cid,
                               "detail": "at least one cited anchor needs a verified quote"})
            state_states = {a.get("version_state") for a in anchors if a}
            families = {family_by_doc.get(a["document_id"], {}).get("work_id"):
                        family_by_doc.get(a["document_id"]) for a in anchors
                        if family_by_doc.get(a["document_id"])}
            current_docs = sorted({d for family in families.values()
                                   for d in family.get("current_documents", [])})
            if claim_type == "current_state":
                if state_states and state_states <= {"superseded", "historical"} and current_docs:
                    errors.append({
                        "code": "E_STALE_CURRENT_CLAIM", "claim_id": cid,
                        "detail": "current_state claim cites only superseded/historical "
                                  "documents while a current document exists in a cited family"})
                elif not claim.get("version_basis") and any(
                        family.get("precedence") in ("unknown", "ambiguous")
                        for family in families.values()):
                    warnings.append({
                        "code": "W_CURRENT_CLAIM_NO_VERSION_BASIS", "claim_id": cid,
                        "detail": "version ordering is unknown/ambiguous; state version_basis"})
            if claim.get("confidence") not in (None, "high", "medium", "low"):
                warnings.append({"code": "W_CONFIDENCE_VALUE", "claim_id": cid,
                                 "detail": str(claim.get("confidence"))})
            claim_rows.append({
                "claim_id": cid,
                "question_id": qid,
                "text": claim.get("text"),
                "claim_type": claim_type,
                "support": support,
                "confidence": claim.get("confidence"),
                "version_basis": claim.get("version_basis"),
                "evidence": [{
                    "anchor_id": a["anchor_id"], "document_id": a["document_id"],
                    "relpath": a["relpath"], "locator": a["locator"],
                    "page": a.get("page"), "page_unit": a.get("page_unit"),
                    "unit": a.get("unit"),
                    "excerpt": (anchor_full_text(index, a) or a.get("excerpt", ""))[:420],
                    "excerpt_sha256": a.get("excerpt_sha256"),
                    "extraction_quality": a.get("extraction_quality"),
                    "ocr_confidence": a.get("ocr_confidence"),
                    "version_state": a.get("version_state"),
                    "work_id": a.get("work_id"),
                } for a in anchors],
                "quote_checks": quote_checks,
                "validation": {
                    "anchors_resolved": len(anchors) == len(evidence),
                    "quotes_verified": sum(1 for c in quote_checks),
                    "version_states": sorted(s for s in state_states if s),
                },
            })
        answer_rows.append({
            "question_id": qid,
            "question": answer.get("question") or (known_q.get(qid) or {}).get("question"),
            "answer_status": state,
            "claim_ids": [c.get("claim_id") for c in claims if c.get("claim_id")],
            "refusal": answer.get("refusal"),
            "notes": answer.get("notes"),
        })
    for q in questions:
        if q["question_id"] not in answered_qids:
            errors.append({"code": "E_QUESTION_UNANSWERED", "question_id": q["question_id"],
                           "detail": "case question has no answer or refusal record"})
    for qid in answered_qids:
        if qid not in known_q:
            warnings.append({"code": "W_UNKNOWN_QUESTION_ID", "question_id": qid,
                             "detail": "answer references a question id not declared in the case"})
    return {
        "errors": errors, "warnings": warnings, "claims": claim_rows,
        "answers": answer_rows, "refusals": refusals,
        "counts": {"claims": len(claim_rows), "answers": len(answer_rows),
                   "errors": len(errors),
                   "warnings": sum(1 for w in warnings
                                   if str(w.get("code", "")).startswith("W_"))},
    }


def validate_refusal(index, qid, refusal, conflict_decisions):
    errors, row = [], None
    reason = refusal.get("reason")
    coverage = index["coverage"]
    if reason not in REFUSAL_REASONS:
        errors.append({"code": "E_REFUSAL_REASON_INVALID", "question_id": qid,
                       "detail": "reason must be one of %s" % (REFUSAL_REASONS,)})
    if not str(refusal.get("missing", "")).strip():
        errors.append({"code": "E_REFUSAL_MISSING_DETAIL", "question_id": qid,
                       "detail": "state what evidence is missing"})
    scope = refusal.get("checked_scope") or []
    if not scope:
        errors.append({"code": "E_REFUSAL_NO_SCOPE", "question_id": qid,
                       "detail": "state the checked scope (files/documents/terms)"})
    normalized_scope = [str(s).replace("\\", "/").lstrip("./") for s in scope]

    def scope_covers(paths):
        broad = {"all", "all files", "all indexed files", "entire library",
                 "full library", "all supplied documents"}
        if any(s.lower() in broad for s in normalized_scope):
            return True
        for path in paths:
            if any(s == path or s == os.path.basename(path) or
                   s.endswith("/" + path) or path.endswith("/" + s)
                   for s in normalized_scope):
                return True
        return False

    reason_paths = {
        "scan_or_ocr_required": coverage["extraction"].get("scan_or_ocr_required", []),
        "unreadable_or_permission_blocked": coverage["access"].get("unreadable", []),
        "unparsed_format": coverage["extraction"].get("unparsed", []),
    }
    if reason in reason_paths:
        paths = reason_paths[reason]
        if not paths:
            errors.append({"code": "E_REFUSAL_REASON_UNSUPPORTED", "question_id": qid,
                           "detail": "no matching blocked document is recorded in the index"})
        elif not scope_covers(paths):
            errors.append({"code": "E_REFUSAL_SCOPE_MISMATCH", "question_id": qid,
                           "detail": "checked_scope does not include a document that supports %s" % reason})
    conflict_ids = refusal.get("conflict_candidate_ids") or []
    if reason == "conflicting_only":
        if not conflict_ids:
            errors.append({"code": "E_REFUSAL_CONFLICT_IDS_MISSING", "question_id": qid,
                           "detail": "name the confirmed conflict candidate(s) used"})
        for candidate_id in conflict_ids:
            decision = conflict_decisions.get(candidate_id)
            if not decision or decision.get("decision") != "confirmed_conflict":
                errors.append({"code": "E_REFUSAL_REASON_UNSUPPORTED", "question_id": qid,
                               "detail": "conflict %s is not adjudicated as confirmed" % candidate_id})
    if reason == "absent_in_index" and not (refusal.get("queries") or scope):
        errors.append({"code": "E_REFUSAL_NO_QUERY_RECEIPT", "question_id": qid,
                       "detail": "absent_in_index needs the recorded query/terms and scope"})
    negative = []
    for item in refusal.get("negative_evidence") or []:
        anchor_id = item.get("anchor_id") if isinstance(item, dict) else item
        anchor = index["anchors_by_id"].get(anchor_id)
        if not anchor:
            errors.append({"code": "E_ANCHOR_UNKNOWN", "question_id": qid,
                           "detail": "negative_evidence anchor not in index: %s" % anchor_id})
            continue
        negative.append({"anchor_id": anchor_id, "relpath": anchor["relpath"],
                         "locator": anchor["locator"],
                         "excerpt": (anchor_full_text(index, anchor)
                                     or anchor.get("excerpt", ""))[:420]})
    row = {
        "question_id": qid,
        "reason": reason,
        "missing": refusal.get("missing"),
        "checked_scope": scope,
        "queries": refusal.get("queries", []),
        "conflict_candidate_ids": conflict_ids,
        "negative_evidence": negative,
        "recovery_action": refusal.get("recovery_action"),
        "notes": refusal.get("notes"),
    }
    return errors, row


# ---------------------------------------------------------------------------
# Conflict matrix
# ---------------------------------------------------------------------------

def build_conflict_matrix(index, conflicts):
    decisions = {}
    if conflicts:
        for decision in conflicts.get("decisions", []) or []:
            decisions[decision.get("candidate_id")] = decision
    matrix = []
    open_count = 0
    for candidate in index["conflict_candidates"].get("candidates", []):
        decision = decisions.get(candidate["candidate_id"])
        status = decision.get("decision") if decision else "open"
        if status not in ("confirmed_conflict", "not_conflict", "version_difference", "open"):
            status = "open"
        if status == "open":
            open_count += 1
        matrix.append({
            "candidate_id": candidate["candidate_id"],
            "a_anchor": candidate["a_anchor"],
            "b_anchor": candidate["b_anchor"],
            "a_relpath": candidate["a_relpath"],
            "b_relpath": candidate["b_relpath"],
            "same_work_family": candidate.get("same_work_family"),
            "reasons": candidate.get("reasons"),
            "numeric_pairs": candidate.get("numeric_pairs"),
            "severity": ("version_conflict" if candidate.get("same_work_family")
                         else "cross_document"),
            "decision": status,
            "explanation": (decision or {}).get("explanation"),
            "evidence": (decision or {}).get("evidence", []),
            "decided": bool(decision),
        })
    return {
        "schema": "rlqa-conflict-matrix-1",
        "policy_version": POLICY_VERSION,
        "resolution_policy": ("conflicts are surfaced, never silently resolved; a version "
                              "difference is not the same as a contradiction"),
        "rows": matrix,
        "counts": {"candidates": len(matrix), "open": open_count,
                   "confirmed": sum(1 for r in matrix if r["decision"] == "confirmed_conflict"),
                   "version_difference": sum(1 for r in matrix
                                             if r["decision"] == "version_difference")},
    }


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

def build_uncertainties(index, validation, matrix, mapping, overrides_report):
    rows = []
    coverage = index["coverage"]
    for rel in coverage["access"].get("unreadable", []):
        rows.append({
            "uncertainty_id": short_id("U_", "unreadable" + rel, 6),
            "scope": rel, "issue": "unreadable_or_permission_blocked",
            "impact": "this file contributes no evidence",
            "resolution": "restore read permission or supply an accessible copy",
        })
    for rel in coverage["extraction"].get("scan_or_ocr_required", []):
        rows.append({
            "uncertainty_id": short_id("U_", "scan" + rel, 6),
            "scope": rel, "issue": "scan_or_ocr_required",
            "impact": "content cannot be quoted until OCR/decryption is performed",
            "resolution": "run OCR on the actual file and record OCR confidence",
        })
    for rel in coverage["extraction"].get("unparsed", []):
        rows.append({
            "uncertainty_id": short_id("U_", "unparsed" + rel, 6),
            "scope": rel, "issue": "unparsed_format",
            "impact": "no anchor can be produced for this format",
            "resolution": "convert to a supported text format or attach an extractor",
        })
    for rel in coverage["extraction"].get("truncated", []):
        rows.append({
            "uncertainty_id": short_id("U_", "trunc" + rel, 6),
            "scope": rel, "issue": "extraction_truncated",
            "impact": "only the indexed prefix was searchable",
            "resolution": "raise max_text_chars/max_chunks_per_doc and rerun",
        })
    for alias in index["aliases"].get("aliases", []):
        if alias.get("status") == "broken_alias":
            rows.append({
                "uncertainty_id": short_id("U_", "alias" + alias["alias"], 6),
                "scope": "alias:%s" % alias["alias"], "issue": "broken_alias",
                "impact": "alias resolves to no supplied file",
                "resolution": "ask the organizer for the missing target or correct the alias",
            })
    for family in index["version_graph"].get("families", []):
        if len(family.get("document_ids", [])) > 1 and \
                family.get("precedence") in ("unknown", "ambiguous"):
            rows.append({
                "uncertainty_id": short_id("U_", "version" + family["work_id"], 6),
                "scope": "work:%s" % family["work_id"],
                "issue": "version_precedence_" + family["precedence"],
                "impact": "current/latest state is not asserted for this family",
                "resolution": "supply an explicit version relation or administrative note",
            })
    for row in matrix.get("rows", []):
        if row["decision"] == "open":
            rows.append({
                "uncertainty_id": short_id("U_", "conflict" + row["candidate_id"], 6),
                "scope": "conflict:%s" % row["candidate_id"],
                "issue": "unadjudicated_conflict_candidate",
                "impact": "two anchors disagree or differ; no decision was recorded",
                "resolution": "record a decision in conflicts.json (confirmed/not/version)",
            })
    for name, info in (mapping.get("unmapped_paths") or {}).items():
        rows.append({
            "uncertainty_id": short_id("U_", "contract" + name, 6),
            "scope": "output_contract:%s" % name, "issue": "contract_path_unmapped",
            "impact": "the organizer field kept its template value",
            "resolution": "map it explicitly in contract_mapping.json and rerun assemble",
        })
    for item in overrides_report.get("rejected", []):
        rows.append({
            "uncertainty_id": short_id("U_", "override" + str(item), 6),
            "scope": "override", "issue": "override_rejected",
            "impact": "correction not applied", "resolution": str(item)[:240],
        })
    for warning in validation.get("warnings", []):
        if warning["code"].startswith("W_"):
            rows.append({
                "uncertainty_id": short_id("U_", warning["code"] + str(warning), 6),
                "scope": warning.get("claim_id") or warning.get("question_id") or "run",
                "issue": warning["code"].lower(),
                "impact": warning.get("detail", ""),
                "resolution": "review the claim or the index entry",
            })
    unique = {}
    for row in rows:
        unique[row["uncertainty_id"]] = row
    return [unique[k] for k in sorted(unique)]


def build_operations(index, validation, matrix, audit_rows):
    ops = []
    ops.append({"step": "inventory", "tool": "rlqa.py index",
                "detail": "%d files discovered, %d library-scope" % (
                    index["coverage"]["scope"]["files_discovered"],
                    index["coverage"]["scope"]["files_in_library_scope"])})
    ops.append({"step": "extract", "tool": "rlqa.py index",
                "detail": "documents=%d anchors=%d" % (
                    index["coverage"]["extraction"]["documents"],
                    index["coverage"]["extraction"]["anchors"])})
    ops.append({"step": "deduplicate", "tool": "rlqa.py index",
                "detail": index["duplicates"]["counts"]})
    ops.append({"step": "version_graph", "tool": "rlqa.py index",
                "detail": index["version_graph"]["counts"]})
    ops.append({"step": "conflict_candidates",
                "tool": "Agent review recorded in conflicts.json; enforced by rlqa.py assemble",
                "detail": index["conflict_candidates"]["counts"]})
    ops.append({"step": "assemble", "tool": "rlqa.py assemble",
                "detail": {"claims": validation["counts"]["claims"],
                           "errors": validation["counts"]["errors"],
                           "open_conflicts": matrix["counts"]["open"]}})
    ops.extend(audit_rows)
    return ops


def build_substantive(index, validation, matrix, mapping, audit_rows, overrides_report):
    inventory = index["inventory"]
    docs = index["documents"]["documents"]
    compact_docs = []
    for doc in docs:
        meta = doc.get("metadata", {})
        compact_docs.append({
            "document_id": doc["document_id"],
            "relpaths": doc.get("relpaths"),
            "sha256": doc.get("sha256"),
            "media_type": doc.get("media_type"),
            "extraction_status": doc.get("extraction_status"),
            "extraction_method": doc.get("extraction_method"),
            "extraction_quality": doc.get("extraction_quality"),
            "anchor_count": doc.get("anchor_count"),
            "title": ((meta.get("title") or {}).get("winner")),
            "authors": ((meta.get("authors") or meta.get("author") or {}).get("winner")),
            "year": ((meta.get("year") or {}).get("winner")),
            "doi": ((meta.get("doi") or {}).get("winner")),
            "project": ((meta.get("project") or {}).get("winner")),
            "document_type": ((meta.get("document_type") or {}).get("winner")),
            "version_kind": doc.get("version_kind"),
            "version_state": doc.get("version_state"),
            "version_basis": doc.get("version_basis"),
            "work_id": doc.get("work_id"),
            "aliases": doc.get("aliases"),
            "duplicate_of": doc.get("duplicate_entry_ids"),
            "metadata_states": {k: v.get("state") for k, v in sorted(meta.items())},
            "warnings": doc.get("warnings"),
        })
    failures = []
    for entry in inventory["entries"]:
        if entry.get("status") not in ("indexed", None):
            failures.append({"relpath": entry["relpath"], "status": entry["status"],
                             "notes": entry.get("notes", [])})
        elif entry.get("extraction_status") in ("scan_or_ocr_required", "pdf_encrypted",
                                                "unparsed_format", "unparsed_tool_missing",
                                                "unsupported_media", "partial"):
            failures.append({"relpath": entry["relpath"],
                             "status": entry["extraction_status"],
                             "notes": entry.get("notes", [])})
    question_answers = []
    claims_by_q = {}
    for claim in validation["claims"]:
        claims_by_q.setdefault(claim["question_id"], []).append(claim)
    validated_refusals = {r["question_id"]: r for r in validation["refusals"]}
    for answer in validation["answers"]:
        entry = {
            "question_id": answer["question_id"],
            "question": answer["question"],
            "answer_status": answer["answer_status"],
            "claims": claims_by_q.get(answer["question_id"], []),
        }
        if answer["question_id"] in validated_refusals:
            entry["refusal"] = validated_refusals[answer["question_id"]]
        elif answer.get("refusal"):
            entry["refusal"] = answer["refusal"]
        if answer.get("notes"):
            entry["notes"] = answer["notes"]
        question_answers.append(entry)
    substantive = {
        "summary": ("Indexed %d file(s) into %d document(s) and %d anchor(s); "
                    "answered %d question(s) with %d evidence-linked claim(s); "
                    "%d refusal(s)." % (
                        index["coverage"]["scope"]["files_discovered"],
                        len(docs), index["coverage"]["extraction"]["anchors"],
                        len(validation["answers"]), len(validation["claims"]),
                        len(validation["refusals"]))),
        "library": {
            "root": index["meta"].get("library_root"),
            "discovery": index["meta"].get("library_discovery"),
            "file_count": index["coverage"]["scope"]["files_discovered"],
            "document_count": len(docs),
            "anchor_count": index["coverage"]["extraction"]["anchors"],
            "formats": sorted({d.get("media_type") for d in docs if d.get("media_type")}),
        },
        "documents": compact_docs,
        "inventory": {
            "artifact": "evidence/inventory.json",
            "counts": inventory.get("counts"),
            "entries": len(inventory["entries"]),
        },
        "duplicates": {
            "counts": index["duplicates"]["counts"],
            "exact": index["duplicates"]["exact"],
            "probable": index["duplicates"]["probable"],
            "method": index["duplicates"]["method"],
            "artifact": "evidence/duplicates.json",
        },
        "aliases": {
            "counts": index["aliases"]["counts"],
            "items": index["aliases"]["aliases"],
            "unresolved_admin_notes": index["aliases"]["unresolved_admin_notes"],
        },
        "versions": {
            "families": index["version_graph"]["families"],
            "edges": index["version_graph"]["edges"],
            "unresolved_notes": index["version_graph"]["unresolved_notes"],
            "artifact": "evidence/version_graph.json",
        },
        "coverage": index["coverage"],
        "answers": question_answers,
        "claims": validation["claims"],
        "refusals": validation["refusals"],
        "conflict_matrix": matrix,
        "failures": failures,
        "operations": build_operations(index, validation, matrix, audit_rows),
        "validation": {
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            "counts": validation["counts"],
            "artifact": "evidence/validation.json",
        },
        "overrides": overrides_report,
        "artifacts": {
            "inventory": "evidence/inventory.json",
            "documents": "evidence/documents.json",
            "anchors": "evidence/anchors.jsonl",
            "duplicates": "evidence/duplicates.json",
            "aliases": "evidence/aliases.json",
            "version_graph": "evidence/version_graph.json",
            "conflict_candidates": "evidence/conflict_candidates.json",
            "coverage": "evidence/coverage.json",
            "claims": "evidence/claim_ledger.json",
            "queries": "evidence/queries",
            "mapping": "evidence/contract_mapping.json",
        },
    }
    return substantive


def adapt_contract(contract, substantive):
    """Fill organizer contract fields without dropping or renaming any field."""
    mapping = {"schema": "rlqa-contract-mapping-1", "policy_version": POLICY_VERSION,
               "filled": {}, "unmapped_paths": {}, "preserved_paths": {},
               "contract_type": type(contract).__name__ if contract is not None else "absent"}
    if contract is None:
        mapping["note"] = ("no output_contract supplied; substantive schema used and "
                          "case_id preserved")
        return {}, mapping
    builders = {
        "inventory": {"artifact": "evidence/inventory.json",
                      "counts": substantive["inventory"]["counts"],
                      "documents": substantive["documents"]},
        "metadata": {d["document_id"]: {
            "title": d.get("title"), "authors": d.get("authors"), "year": d.get("year"),
            "doi": d.get("doi"), "document_type": d.get("document_type"),
            "states": d.get("metadata_states")}
            for d in substantive["documents"]},
        "versions": substantive["versions"],
        "duplicates": substantive["duplicates"],
        "aliases": substantive["aliases"],
        "answers": {"answers": substantive["answers"],
                    "claims": substantive["claims"],
                    "refusals": substantive["refusals"]},
        "claims": substantive["claims"],
        "evidence": {"conflict_matrix": substantive["conflict_matrix"],
                     "claims": substantive["claims"],
                     "artifacts": substantive["artifacts"]},
        "anchors": {"artifact": "evidence/anchors.jsonl",
                    "count": substantive["library"]["anchor_count"]},
        "coverage": substantive["coverage"],
        "permissions": substantive["coverage"]["access"],
        "uncertainties": substantive.get("__uncertainties__", []),
        "failures": substantive["failures"],
        "operations": substantive["operations"],
        "status": substantive.get("__status__") or {"state": "partial",
                                                    "message": "status not derived"},
        "summary": substantive["summary"],
        "questions": index_questions_placeholder(substantive),
        "rubric": None,
        "knowledge": {"documents": substantive["documents"],
                      "aliases": substantive["aliases"],
                      "versions": substantive["versions"]},
        "paths": substantive["artifacts"],
    }

    def walk(template, path, out):
        if isinstance(template, dict):
            result = {}
            for key, value in template.items():
                child_path = path + "/" + str(key)
                canonical = match_contract_key(key)
                if canonical and builders.get(canonical) is not None:
                    result[key] = builders[canonical]
                    mapping["filled"][child_path] = canonical
                elif isinstance(value, dict):
                    result[key] = walk(value, child_path, {})
                    if not result[key]:
                        result[key] = value
                        mapping["preserved_paths"][child_path] = "template_object_preserved"
                else:
                    result[key] = value
                    mapping["unmapped_paths"][child_path] = "kept_template_value"
            return result
        if isinstance(template, list):
            mapping["unmapped_paths"][path or "/"] = "template_list_kept"
            return template
        canonical = match_contract_key(path.rsplit("/", 1)[-1])
        if canonical and builders.get(canonical) is not None:
            mapping["filled"][path] = canonical
            return builders[canonical]
        mapping["unmapped_paths"][path or "/"] = "kept_template_scalar"
        return template

    adapted = walk(contract, "", {})
    return adapted, mapping


def _provisional_mapping(contract, substantive):
    _, mapping = adapt_contract(contract, substantive)
    return mapping


def index_questions_placeholder(substantive):
    return [{"question_id": a["question_id"], "question": a.get("question"),
             "answer_status": a.get("answer_status")}
            for a in substantive.get("answers", [])]


def merge_result(case, index, substantive, validation, matrix, mapping,
                 rubric_blocks, contract):
    case_id = str(case.get("case_id") or case.get("id") or
                  index["meta"].get("case_id") or "unknown-case")
    uncertainties = substantive.get("__uncertainties__") or []
    provisional, _ = adapt_contract(contract, substantive)
    status, status_reason = derive_status(index, validation, matrix, _provisional_mapping(
        contract, substantive), uncertainties)
    substantive["__status__"] = {"state": status, "message": status_reason}
    result_body, contract_mapping = adapt_contract(contract, substantive)
    if isinstance(result_body, dict):
        result_body = dict(result_body)
    elif result_body is None:
        result_body = {}
    else:
        result_body = {"output_contract": result_body}
        contract_mapping["unmapped_paths"].setdefault(
            "/", "non-object contract preserved under result.output_contract")
    result_body.setdefault("library_qa", substantive)
    result = {
        "case_id": case_id,
        "result": result_body,
        "evidence": {
            "inventory": "evidence/inventory.json",
            "documents": "evidence/documents.json",
            "anchors": "evidence/anchors.jsonl",
            "claim_ledger": "evidence/claim_ledger.json",
            "conflict_candidates": "evidence/conflict_candidates.json",
            "conflict_matrix": "evidence/conflict_matrix.json",
            "version_graph": "evidence/version_graph.json",
            "duplicates": "evidence/duplicates.json",
            "aliases": "evidence/aliases.json",
            "coverage": "evidence/coverage.json",
            "validation": "evidence/validation.json",
            "contract_mapping": "evidence/contract_mapping.json",
            "queries": "evidence/queries",
            "method": "version-aware index + evidence-anchored claims",
            "policy_version": POLICY_VERSION,
            "skill_version": SKILL_VERSION,
            "core_fingerprint": index["meta"].get("core_fingerprint"),
            "input_fingerprint": index["meta"].get("input_fingerprint"),
            "tool_versions": index["meta"].get("tool_versions"),
        },
        "status": {"state": status, "message": status_reason},
        "uncertainties": uncertainties,
        "contract_mapping": {
            "artifact": "evidence/contract_mapping.json",
            "filled": len(contract_mapping["filled"]),
            "unmapped": len(contract_mapping["unmapped_paths"]),
        },
        "change_log": [
            {"artifact": "result.json", "action": "assembled",
             "description": "from index artifacts and validated Agent claims"},
        ],
    }
    for key, value in rubric_blocks.items():
        result[key] = value
    return result, contract_mapping


def derive_status(index, validation, matrix, mapping, uncertainties):
    coverage = index["coverage"]
    reasons = []
    if validation["errors"]:
        reasons.append("%d validation error(s)" % len(validation["errors"]))
    if validation["counts"]["claims"] == 0 and not validation["refusals"]:
        reasons.append("no claims or refusals produced")
    if matrix["counts"]["open"]:
        reasons.append("%d conflict candidate(s) not adjudicated" % matrix["counts"]["open"])
    if mapping["unmapped_paths"]:
        reasons.append("%d contract path(s) kept template values" %
                       len(mapping["unmapped_paths"]))
    blocking = []
    for key in ("unreadable", "scan_or_ocr_required", "unparsed", "truncated"):
        items = coverage["extraction"].get(key) or coverage["access"].get(key)
        if key == "unreadable":
            items = coverage["access"].get("unreadable")
        if items:
            blocking.append("%s=%d" % (key, len(items)))
    if index["aliases"]["counts"]["broken"]:
        blocking.append("broken_aliases=%d" % index["aliases"]["counts"]["broken"])
    if index["version_graph"]["counts"]["unknown_precedence"]:
        blocking.append("version_precedence_unknown=%d" %
                        index["version_graph"]["counts"]["unknown_precedence"])
    if coverage["scope"]["depth_truncated"]:
        blocking.append("discovery_depth_truncated")
    if blocking:
        reasons.extend(blocking)
    if coverage["empty_library"]:
        return "unable_to_determine", "no readable library document was indexed"
    if validation["errors"] and validation["counts"]["claims"] == 0:
        return "failed", "; ".join(reasons) or "no usable output"
    if reasons or blocking:
        return "partial", ("usable result with explicit limits: " + "; ".join(reasons))[:900]
    return "success", "all questions answered from verified anchors; no open conflicts"


# ---------------------------------------------------------------------------
# Output writing
# ---------------------------------------------------------------------------

def write_outputs(out_dir, index, substantive, validation, matrix, mapping,
                  case, audit_rows, overrides_report):
    os.makedirs(os.path.join(out_dir, "evidence", "queries"), exist_ok=True)
    evidence_dir = os.path.join(out_dir, "evidence")
    write_json(os.path.join(evidence_dir, "inventory.json"), index["inventory"])
    write_json(os.path.join(evidence_dir, "documents.json"), index["documents"])
    write_jsonl(os.path.join(evidence_dir, "anchors.jsonl"), index["anchors"])
    write_json(os.path.join(evidence_dir, "duplicates.json"), index["duplicates"])
    write_json(os.path.join(evidence_dir, "aliases.json"), index["aliases"])
    write_json(os.path.join(evidence_dir, "version_graph.json"), index["version_graph"])
    write_json(os.path.join(evidence_dir, "conflict_candidates.json"),
               index["conflict_candidates"])
    write_json(os.path.join(evidence_dir, "coverage.json"), index["coverage"])
    write_json(os.path.join(evidence_dir, "conflict_matrix.json"), matrix)
    write_json(os.path.join(evidence_dir, "claim_ledger.json"), {
        "schema": "rlqa-claim-ledger-1",
        "policy_version": POLICY_VERSION,
        "case_id": index["meta"].get("case_id"),
        "claims": validation["claims"],
        "refusals": validation["refusals"],
        "counts": validation["counts"],
    })
    write_json(os.path.join(evidence_dir, "validation.json"), {
        "errors": validation["errors"], "warnings": validation["warnings"],
        "counts": validation["counts"]})
    write_json(os.path.join(evidence_dir, "contract_mapping.json"), mapping)
    write_json(os.path.join(evidence_dir, "overrides.json"), overrides_report)
    # copy extracts when they stay within the submission-independent size budget
    extract_dir = os.path.join(index["index_dir"], "extracts")
    total = 0
    if os.path.isdir(extract_dir):
        for name in sorted(os.listdir(extract_dir)):
            if name.endswith(".json"):
                total += os.path.getsize(os.path.join(extract_dir, name))
    if total <= DEFAULT_LIMITS["max_extract_output_bytes"] and os.path.isdir(extract_dir):
        shutil.copytree(extract_dir, os.path.join(evidence_dir, "extracts"),
                        dirs_exist_ok=True)
        substantive["artifacts"]["extracts"] = "evidence/extracts"
    else:
        write_json(os.path.join(evidence_dir, "extract_manifest.json"), {
            "note": "extract texts exceed output size budget; they remain in the work dir",
            "work_extract_dir": extract_dir,
            "files": sorted(os.listdir(extract_dir)) if os.path.isdir(extract_dir) else [],
        })
        substantive["artifacts"]["extracts"] = "evidence/extract_manifest.json"
    write_jsonl(os.path.join(evidence_dir, "audit_log.jsonl"), audit_rows)


def collect_audit(path):
    if not path or not os.path.isfile(path):
        return []
    rows = []
    for line in open(path, "r", encoding="utf-8-sig"):
        line = line.strip()
        if not line:
            continue
        try:
            import json
            obj = json.loads(line)
        except Exception:
            obj = {"note": line[:400]}
        if isinstance(obj, dict):
            rows.append(obj)
        else:
            rows.append({"value": obj})
    return rows


# ---------------------------------------------------------------------------
# Result validation
# ---------------------------------------------------------------------------

def validate_result(case, result, index, manifest_path=None, strict=False):
    errors, warnings, checks = [], [], []

    def ok(name, detail=""):
        checks.append({"check": name, "status": "pass", "detail": detail})

    def fail(code, detail):
        errors.append({"code": code, "detail": detail})

    def warn(code, detail):
        warnings.append({"code": code, "detail": detail})

    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    if result.get("case_id") != case_id:
        fail("E_CASE_ID_MISMATCH", "result.case_id=%r case_id=%r" %
             (result.get("case_id"), case_id))
    else:
        ok("case_id")
    for field in ("case_id", "result", "evidence", "status", "uncertainties"):
        if field not in result:
            fail("E_REQUIRED_FIELD_MISSING", "top-level field %r missing" % field)
        else:
            ok("field:" + field)
    status = result.get("status")
    state = status.get("state") if isinstance(status, dict) else status
    if state not in STATUS_VALUES:
        fail("E_STATUS_INVALID", "status=%r" % (state,))
    else:
        ok("status_value")
    contract, contract_locator = find_contract(case)
    if isinstance(contract, dict):
        body = result.get("result") or {}
        missing = [k for k in contract.keys() if k not in body]
        if missing:
            fail("E_CONTRACT_FIELD_MISSING", "missing contract keys: %s" % missing)
        else:
            ok("contract_fields", "%d keys preserved" % len(contract))
    rubric_blocks = case_rubric_blocks(case)
    for key, value in rubric_blocks.items():
        if key not in result:
            fail("E_RUBRIC_MISSING", "rubric key %r dropped" % key)
        elif canonical_json(result[key]) != canonical_json(value):
            fail("E_RUBRIC_ALTERED", "rubric key %r changed" % key)
        else:
            ok("rubric:" + key)
    # claims re-check
    library_qa = (result.get("result") or {}).get("library_qa", {})
    claim_rows = library_qa.get("claims") or []
    answer_rows = library_qa.get("answers") or []
    if not claim_rows and not any(a.get("answer_status") == "refused" for a in answer_rows):
        warn("W_NO_CLAIMS_OR_REFUSALS", "no claims or explicit refusals found")
    anchor_ids = set(index["anchors_by_id"])
    for claim in claim_rows:
        cid = claim.get("claim_id")
        claim_evidence_ids = set()
        for evidence in claim.get("evidence") or []:
            anchor_id = evidence.get("anchor_id")
            claim_evidence_ids.add(anchor_id)
            if anchor_id not in anchor_ids:
                fail("E_ANCHOR_UNKNOWN", "claim %s cites unknown anchor %s" %
                     (cid, anchor_id))
                continue
            anchor = index["anchors_by_id"][anchor_id]
            if evidence.get("excerpt_sha256") != anchor.get("excerpt_sha256"):
                fail("E_EXCERPT_HASH_MISMATCH", "claim %s anchor %s hash differs" %
                     (cid, anchor_id))
            full = anchor_full_text(index, anchor)
            if full is None:
                warn("W_ANCHOR_TEXT_UNAVAILABLE", "anchor %s text unavailable" % anchor_id)
            else:
                quote = evidence.get("excerpt", "")
                if quote and quote.strip():
                    norm_full = re.sub(r"\s+", " ", full)
                    head = re.sub(r"\s+", " ", quote)[:200]
                    if head not in norm_full:
                        fail("E_EXCERPT_NOT_IN_SOURCE", "claim %s excerpt not in anchor %s" %
                             (cid, anchor_id))
        if not (claim.get("evidence") or []):
            fail("E_CLAIM_WITHOUT_EVIDENCE", "claim %s has no evidence" % cid)
        verified_quotes = 0
        for check in claim.get("quote_checks") or []:
            check_id = check.get("anchor_id")
            if check_id not in claim_evidence_ids:
                fail("E_QUOTE_NOT_CLAIM_EVIDENCE",
                     "claim %s quote anchor %r is not cited" % (cid, check_id))
                continue
            anchor = index["anchors_by_id"].get(check_id)
            if not anchor:
                fail("E_QUOTE_ANCHOR_UNKNOWN", "claim %s anchor %r" % (cid, check_id))
                continue
            qerr, _ = validate_quote(index, anchor, check.get("quote", ""), cid)
            if qerr:
                for item in qerr:
                    fail(item["code"], item.get("detail", ""))
            else:
                verified_quotes += 1
        if claim.get("support") == "direct" and claim_evidence_ids and verified_quotes == 0:
            fail("E_DIRECT_CLAIM_WITHOUT_VERIFIED_QUOTE",
                 "claim %s has no verified source quote" % cid)
    # refusals: rerun the same evidence/scope checks used during assembly
    conflict_rows = library_qa.get("conflict_matrix", {}).get("rows", [])
    conflict_decisions = {r.get("candidate_id"): r for r in conflict_rows}
    for answer in answer_rows:
        if answer.get("answer_status") == "refused":
            refusal = answer.get("refusal") or {}
            ref_errors, _ = validate_refusal(index, answer.get("question_id"),
                                             refusal, conflict_decisions)
            for item in ref_errors:
                fail(item.get("code", "E_REFUSAL_INVALID"),
                     item.get("detail", "question %s" % answer.get("question_id")))
    # questions coverage
    expected = {q["question_id"] for q in index["meta"].get("questions", [])}
    got = {a.get("question_id") for a in
           (result.get("result") or {}).get("library_qa", {}).get("answers") or []}
    missing = sorted(expected - got)
    if missing:
        fail("E_QUESTION_UNANSWERED", "questions without output: %s" % missing)
    else:
        ok("question_coverage", "%d question(s)" % len(expected))
    # status honesty
    lib = (result.get("result") or {}).get("library_qa", {})
    open_conflicts = (lib.get("conflict_matrix") or {}).get("counts", {}).get("open")
    if open_conflicts and state == "success":
        fail("E_STATUS_DISHONEST", "%d open conflict(s) but status=success" % open_conflicts)
    embedded_errors = lib.get("validation", {}).get("errors") or []
    blocking = lib.get("validation", {}).get("counts", {}).get("errors")
    if embedded_errors or blocking:
        fail("E_ASSEMBLY_VALIDATION_ERRORS",
             "%d assembly validation error(s) remain" %
             (len(embedded_errors) if embedded_errors else int(blocking)))
    coverage = index["coverage"]
    limited = (coverage["access"].get("unreadable")
               or coverage["extraction"].get("scan_or_ocr_required")
               or coverage["extraction"].get("unparsed")
               or coverage["extraction"].get("truncated"))
    if limited and state == "success":
        fail("E_STATUS_DISHONEST",
             "unreadable/scan/unparsed/truncated inputs exist but status=success")
    # tool versions must match the index, not be invented
    evidence = result.get("evidence") or {}
    if evidence.get("tool_versions") and index["meta"].get("tool_versions"):
        if canonical_json(evidence["tool_versions"]) != canonical_json(
                index["meta"]["tool_versions"]):
            fail("E_TOOL_VERSION_MISMATCH", "result tool_versions differ from index record")
    # manifest hashes
    if manifest_path and os.path.isfile(manifest_path):
        manifest = read_json(manifest_path)
        for row in manifest.get("files", []):
            path = os.path.join(os.path.dirname(os.path.abspath(manifest_path)), row["path"])
            if not os.path.isfile(path):
                warn("W_MANIFEST_FILE_MISSING", row["path"])
                continue
            if sha256_file(path) != row.get("sha256"):
                fail("E_MANIFEST_HASH_MISMATCH", row["path"])
        ok("manifest_hashes", "%d file(s)" % len(manifest.get("files", [])))
    summary = {"errors": errors, "warnings": warnings, "checks": checks,
               "valid": not errors, "strict_valid": not errors and not (strict and warnings)}
    return summary


def find_contract(case):
    for key in ("output_contract", "outputContract", "contract", "output_schema"):
        if key in case and isinstance(case[key], (dict, list)):
            return case[key], "#/" + key
    return None, None


def case_rubric_blocks(case):
    return {k: case[k] for k in ("rubric", "checklist", "checks", "criteria",
                                 "scoring_rubric") if k in case}


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def build_manifest(case_path, index_dir, output_dir, work_dir, extra_files=None,
                   manifest_path=None):
    index = load_index(index_dir)
    rows = []
    excluded = {os.path.abspath(manifest_path)} if manifest_path else set()
    roots = [("output", output_dir), ("work", work_dir)]
    for label, root in roots:
        if not root or not os.path.isdir(root):
            continue
        base = os.path.abspath(root)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__"))
            for name in sorted(filenames):
                path = os.path.join(dirpath, name)
                if os.path.abspath(path) in excluded:
                    continue
                if os.path.islink(path):
                    rows.append({"scope": label, "path": relpath_posix(path, base),
                                 "sha256": None, "bytes": None,
                                 "status": "symlink_not_hashed"})
                    continue
                try:
                    rows.append({"scope": label, "path": relpath_posix(path, base),
                                 "sha256": sha256_file(path),
                                 "bytes": os.path.getsize(path), "status": "hashed"})
                except OSError as exc:
                    rows.append({"scope": label, "path": relpath_posix(path, base),
                                 "sha256": None, "bytes": None,
                                 "status": "%s" % type(exc).__name__})
    rows.sort(key=lambda r: (r["scope"], r["path"]))
    replay = [
        "python3 /skills/weekly-skill/scripts/rlqa.py index "
        "--case /input/case.json --task /input/task.md --input /input "
        "--work-dir /app/work/qa --index-dir /app/work/qa",
        "python3 /skills/weekly-skill/scripts/rlqa.py questions "
        "--case /input/case.json --out /app/work/qa/questions.json",
        "python3 /skills/weekly-skill/scripts/rlqa.py retrieve "
        "--index-dir /app/work/qa --questions /app/work/qa/questions.json "
        "--out-dir /app/work/qa/queries",
        "# Agent reads /app/work/qa/queries/*.json and writes /app/work/qa/answers.json, "
        "/app/work/qa/conflicts.json, optional /app/work/qa/overrides.json",
        "python3 /skills/weekly-skill/scripts/rlqa.py assemble "
        "--case /input/case.json --index-dir /app/work/qa "
        "--answers /app/work/qa/answers.json --conflicts /app/work/qa/conflicts.json "
        "--out-dir /app/output",
        "python3 /skills/weekly-skill/scripts/rlqa.py validate "
        "--case /input/case.json --index-dir /app/work/qa "
        "--result /app/output/result.json --strict",
        "python3 /skills/weekly-skill/scripts/rlqa.py manifest "
        "--index-dir /app/work/qa --out-dir /app/output --work-dir /app/work/qa "
        "--out /app/output/MANIFEST.json",
    ]
    input_root = index["meta"].get("input_root")

    def logical_input_path(path):
        if not path:
            return None
        if input_root:
            try:
                rel = os.path.relpath(os.path.abspath(path), os.path.abspath(input_root))
                if rel != ".." and not rel.startswith("../"):
                    return "/input" if rel == "." else "/input/" + rel.replace(os.sep, "/")
            except (OSError, ValueError):
                pass
        return "/input/" + os.path.basename(path)

    tool_versions = {}
    for name, info in (index["meta"].get("tool_versions") or {}).items():
        if isinstance(info, dict):
            tool_versions[name] = {k: info.get(k) for k in
                                   ("name", "available", "version", "args")
                                   if k in info}
        else:
            tool_versions[name] = info
    manifest = {
        "schema": "rlqa-manifest-1",
        "policy_version": POLICY_VERSION,
        "skill_version": SKILL_VERSION,
        "case_id": index["meta"].get("case_id"),
        "case_path": logical_input_path(case_path),
        "input_fingerprint": index["meta"].get("input_fingerprint"),
        "core_fingerprint": index["meta"].get("core_fingerprint"),
        "library_root": logical_input_path(index["meta"].get("library_root")),
        "tool_versions": tool_versions,
        "limits": index["meta"].get("limits"),
        "counts": {
            "files_hashed": sum(1 for r in rows if r["status"] == "hashed"),
            "non_hashed": sum(1 for r in rows if r["status"] != "hashed"),
            "anchors": index["coverage"]["extraction"]["anchors"],
            "documents": index["coverage"]["extraction"]["documents"],
        },
        "files": rows,
        "replay_steps": replay,
        "determinism": {
            "core_fingerprint_excludes_absolute_paths": True,
            "json_serialization": "sorted keys, UTF-8, LF, no timestamps in core artifacts",
            "stable_when": "inputs and tool versions are unchanged",
        },
    }
    return manifest


def compare_manifests(previous, current):
    prev = {(r["scope"], r["path"]): r.get("sha256") for r in previous.get("files", [])}
    cur = {(r["scope"], r["path"]): r.get("sha256") for r in current.get("files", [])}
    added = sorted(k for k in cur if k not in prev)
    removed = sorted(k for k in prev if k not in cur)
    changed = sorted(k for k in cur if k in prev and cur[k] != prev[k])
    return {
        "core_fingerprint_equal": previous.get("core_fingerprint") ==
        current.get("core_fingerprint"),
        "input_fingerprint_equal": previous.get("input_fingerprint") ==
        current.get("input_fingerprint"),
        "added": ["%s:%s" % (s, p) for s, p in added],
        "removed": ["%s:%s" % (s, p) for s, p in removed],
        "changed": ["%s:%s" % (s, p) for s, p in changed],
    }
