#!/usr/bin/env python3
"""Query-term screening and candidate ranking for the federated evidence ledger.

The task asks for a traceable candidate set **and** the screening/ranking basis
for it ("找到文献，也保留筛选依据").  Deduplication answers "how many distinct
works are in this snapshot"; it does not answer "which of them answer the
research question, and why".  This module adds that second, separate layer.

Design constraints:

* offline and standard-library only;
* deterministic: identical input bytes and policy produce identical output;
* additive: it never drops a record, never changes a dedup/merge decision and
  never changes the run status (screening is a presentation of evidence, not a
  gate);
* honest about absence: with no usable query definition the layer reports
  ``unscored`` instead of inventing a relevance judgement, and a missing field
  is never replaced by a guess.

Every relevance score is a bounded sum of declared components, and every
component is backed by a pointer to the exact source row that produced the
matched text.
"""

from __future__ import annotations

import re
import unicodedata

SCREENING_VERSION = "screening-1.0"

# Component weights.  They sum to 1.0; a component that is not applicable for a
# given cluster (for example recency with no declared year window) is dropped
# and the remaining weights are renormalised.
WEIGHTS = {
    "query_match": 0.40,
    "metadata_completeness": 0.20,
    "identity_strength": 0.15,
    "recency": 0.10,
    "corroboration": 0.15,
}

# Screening bands.  Inclusive lower bound.
THRESHOLDS = {"include": 0.60, "borderline": 0.40}

# Where a query term was found matters: a title hit is stronger evidence than a
# venue hit.  Ordering here also drives the excerpt pointer used as evidence.
FIELD_WEIGHTS = {"title": 1.0, "abstract": 0.85, "venue": 0.45, "authors": 0.35}
FIELD_ORDER = ("title", "abstract", "venue", "authors")

# Below this query_match value nothing in the snapshot supports the query, so
# rich metadata cannot lift a record into the candidate set.
QUERY_EVIDENCE_FLOOR = 0.15

DEFAULT_CRITICAL_FIELDS = ("title", "authors", "year", "doi", "venue")

STOP = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "could",
    "do", "does", "for", "from", "how", "in", "into", "is", "it", "its",
    "may", "of", "on", "or", "should", "that", "the", "their", "these",
    "this", "those", "to", "was", "were", "what", "when", "where", "which",
    "who", "why", "will", "with", "within", "under", "over", "about", "than",
    "then", "there", "we", "our", "you", "your", "us", "not", "no", "but",
    "also", "such", "study", "studies", "paper", "papers", "article",
    "articles", "review", "reviews", "analysis", "analyses", "result",
    "results", "using", "used", "use", "based", "between", "among", "have",
    "has", "had", "more", "most", "less", "some", "any", "all", "each",
    "other", "only", "very", "same", "both", "one", "two", "best", "new",
    "novel", "research", "researches", "science", "scientific",
    "的", "了", "和", "与", "在", "是", "有", "对", "及", "等", "研究",
    "文献", "方法", "分析", "结果",
}

_WORD = re.compile(r"[0-9a-z][0-9a-z/+.\-]*")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
                  r"\uac00-\ud7af]+")
_SPACE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# Text handling
# ---------------------------------------------------------------------------

def fold(text):
    """Casefold + NFKC so matching is encoding- and case-insensitive."""
    if text is None:
        return ""
    return unicodedata.normalize("NFKC", str(text)).casefold()


def norm_space(text):
    return _SPACE.sub(" ", fold(text)).strip()


def _stem(token):
    """Very small, conservative plural stripper (English-ish only)."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("es") and not token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokens(text):
    """Content tokens: latin words (lightly stemmed) plus CJK bigrams.

    CJK is written without spaces, so matching a Chinese query term needs
    character n-grams rather than whitespace tokens.  Both scripts are emitted
    for a mixed string, which keeps bilingual queries usable.
    """
    out = set()
    norm = norm_space(text)
    if not norm:
        return out
    for match in _WORD.finditer(norm):
        token = match.group(0).strip(".-/+")
        if len(token) < 2 or token in STOP:
            continue
        out.add(_stem(token))
    for run in _CJK.findall(norm):
        if len(run) == 1:
            if run not in STOP:
                out.add(run)
            continue
        for i in range(len(run) - 1):
            out.add(run[i:i + 2])
    return out


def has_cjk(text):
    return bool(_CJK.search(text or ""))


def phrase_present(term, haystack_norm):
    """True when the normalized term occurs as a phrase in the normalized text."""
    needle = norm_space(term)
    if not needle:
        return False
    if has_cjk(needle):
        return needle.replace(" ", "") in haystack_norm.replace(" ", "")
    return (" %s " % needle) in (" %s " % haystack_norm)


def excerpt(raw_text, terms, limit=180):
    """Bounded quote around the first matching term, for the evidence row."""
    text = _SPACE.sub(" ", str(raw_text or "")).strip()
    if not text:
        return ""
    if len(text) <= limit:
        return text
    low = text.casefold()
    best = len(text)
    for term in terms:
        needle = norm_space(term)
        if not needle:
            continue
        idx = low.find(needle)
        if idx == -1 and has_cjk(needle):
            idx = low.find(needle.replace(" ", ""))
        if idx != -1 and idx < best:
            best = idx
    if best >= len(text):
        return text[:limit] + "…"
    start = max(0, min(best - 40, len(text) - limit))
    piece = text[start:start + limit]
    if start > 0:
        piece = "…" + piece
    if start + limit < len(text):
        piece = piece + "…"
    return piece


# ---------------------------------------------------------------------------
# Per-cluster indexing
# ---------------------------------------------------------------------------

def _author_text(value):
    if not isinstance(value, list):
        return ""
    names = []
    for item in value:
        if isinstance(item, dict):
            label = item.get("display") or " ".join(
                x for x in (item.get("given"), item.get("family")) if x)
            if label:
                names.append(str(label))
        elif isinstance(item, str):
            names.append(item)
    return "; ".join(names)


def cluster_texts(merged):
    """Indexable fields of one merged cluster, with the winning source pointer."""
    out = {}
    fields = (merged or {}).get("fields") or {}
    for field in FIELD_ORDER:
        info = fields.get(field) or {}
        value = info.get("value")
        if field == "authors":
            value = _author_text(value)
        elif field == "year":
            value = str(value) if value is not None else ""
        if not isinstance(value, str):
            value = "" if value is None else str(value)
        value = _SPACE.sub(" ", value).strip()
        if not value:
            continue
        winner = info.get("winner") or {}
        out[field] = {
            "text": value,
            "normalized": norm_space(value),
            "pointer": winner.get("pointer"),
            "field_path": winner.get("field_path"),
            "source_id": winner.get("source_id"),
            "record_id": winner.get("record_id"),
            "state": info.get("state"),
        }
    return out


def match_terms(terms, texts):
    """Score each query term against the cluster text fields.

    Returns one row per term.  ``coverage`` is the share of the term's own
    tokens found in the field (1.0 for an exact phrase hit), and the term's
    contribution is its best field, weighted by field strength.
    """
    rows = []
    for term in terms:
        term_tokens = tokens(term)
        row = {
            "term": term,
            "matched": False,
            "coverage": 0.0,
            "field": None,
            "match_kind": None,
            "contribution": 0.0,
            "fields": [],
            "pointer": None,
            "excerpt": "",
            "record_id": None,
            "source_id": None,
        }
        best = None
        for field in FIELD_ORDER:
            payload = texts.get(field)
            if not payload:
                continue
            phrase = phrase_present(term, payload["normalized"])
            if phrase:
                coverage, kind = 1.0, "phrase"
            elif term_tokens:
                shared = term_tokens & tokens(payload["text"])
                if not shared:
                    continue
                coverage, kind = len(shared) / float(len(term_tokens)), "token_partial"
            else:
                continue
            contribution = coverage * FIELD_WEIGHTS[field]
            row["fields"].append({
                "field": field,
                "coverage": round(coverage, 4),
                "match_kind": kind,
                "field_weight": FIELD_WEIGHTS[field],
            })
            if best is None or contribution > best[0]:
                best = (contribution, coverage, field, kind, payload)
        if best is not None:
            contribution, coverage, field, kind, payload = best
            row.update({
                "matched": True,
                "coverage": round(coverage, 4),
                "field": field,
                "match_kind": kind,
                "contribution": round(contribution, 4),
                "pointer": payload.get("pointer"),
                "record_id": payload.get("record_id"),
                "source_id": payload.get("source_id"),
                "excerpt": excerpt(payload["text"], [term]),
            })
        rows.append(row)
    return rows


def _identity_strength(merged):
    ids = (merged or {}).get("identifiers") or {}
    for kind, strength in (("doi", 1.0), ("pmid", 0.8), ("pmcid", 0.8),
                           ("arxiv", 0.7)):
        info = ids.get(kind) or {}
        state = info.get("state")
        if state == "present":
            return {"kind": kind, "state": state, "strength": strength,
                    "reason": "persistent identifier present from the source row"}
        if state == "conflicting":
            return {"kind": kind, "state": state, "strength": strength * 0.5,
                    "reason": "sources disagree on this identifier; identity is weaker"}
    return {"kind": None, "state": "missing", "strength": 0.0,
            "reason": "no persistent identifier in any member row"}


def _critical_fields(case):
    declared = case.get("critical_fields") or case.get("required_fields")
    if isinstance(declared, list):
        fields = [str(x) for x in declared if isinstance(x, str) and x.strip()]
        if fields:
            return fields, "case.critical_fields"
    return list(DEFAULT_CRITICAL_FIELDS), "skill_default"


def _year_of(merged):
    info = ((merged or {}).get("fields") or {}).get("year") or {}
    value = info.get("value")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _int_or_none(value):
    if value is None:
        return None
    text = str(value).strip()
    match = re.search(r"\d{4}", text)
    return int(match.group(0)) if match else None


def terms_from_supplied_queries(plans):
    """Derive screenable terms from the queries the case actually supplied.

    An organizer that ships a per-source query workflow has already told us what
    it searched for; those phrases are better screening terms than tokens of the
    question prose. Syntax operators and field prefixes are stripped, but no
    synonym or expansion is added.
    """
    texts = []
    for plan in (plans or {}).get("plans") or []:
        supplied = plan.get("supplied_queries")
        if isinstance(supplied, list):
            for item in supplied:
                if isinstance(item, str):
                    texts.append(item)
                elif isinstance(item, dict):
                    for key in ("query", "q", "expression", "query_text",
                                "text", "terms", "term"):
                        if isinstance(item.get(key), str):
                            texts.append(item[key])
        elif isinstance(supplied, str):
            texts.append(supplied)
    terms = []
    for text in texts:
        quoted = re.findall(r'"([^"]{2,80})"', text) + \
            re.findall(r"'([^']{2,80})'", text)
        candidates = quoted or re.split(r"(?i)\s+(?:and|or|not)\s+", text)
        for candidate in candidates:
            cleaned = re.sub(r"(?i)^(?:\s*[a-z_.]+\s*[:=]\s*)+", "", candidate)
            cleaned = norm_space(cleaned.strip(" ()[]{},;"))
            if len(cleaned) < 2 or cleaned in STOP:
                continue
            if cleaned.lower() not in {x.lower() for x in terms}:
                terms.append(cleaned)
    return terms[:8]


def query_definition(case, plans):
    """Describe the query the screening layer is allowed to use.

    A definition counts as declared only when the case itself names search
    terms; terms derived from question tokens are labelled weaker instead of
    being presented as the organiser's query.
    """
    plans = plans or {}
    terms = [str(t) for t in (plans.get("terms") or []) if str(t).strip()]
    question = plans.get("question") or ""
    declared_source = None
    for key in ("search_terms", "keywords", "concepts", "terms"):
        value = case.get(key)
        if isinstance(value, list) and any(isinstance(x, str) and x.strip()
                                           for x in value):
            declared_source = "case." + key
            break
        if isinstance(value, str) and value.strip():
            declared_source = "case." + key
            break
    if not terms and not question:
        source, strength, defined = "absent", "none", False
    elif declared_source:
        source, strength, defined = declared_source, "declared", True
    elif question:
        source, strength, defined = "question_tokens", "derived", True
    else:
        source, strength, defined = "question_text_only", "derived", True
    # A supplied per-source query workflow carries the organiser's own phrases;
    # prefer those over tokens of the question prose.
    if not declared_source:
        supplied_terms = terms_from_supplied_queries(plans)
        if supplied_terms:
            terms = supplied_terms
            source, strength, defined = "source_supplied_queries", "declared_queries", True
    window = plans.get("date_range") or {}
    return {
        "defined": defined and bool(terms),
        "definition_source": source,
        "definition_strength": strength if terms else "none",
        "research_question": question,
        "terms": terms,
        "year_window": {"from": _int_or_none(window.get("from")),
                         "to": _int_or_none(window.get("to"))},
        "note": ("Screening uses only the research question and search terms "
                 "declared in the case, or the queries the case itself supplied. "
                 "No external query expansion, synonym list or outside knowledge "
                 "is applied."),
    }


# ---------------------------------------------------------------------------
# Cluster scoring
# ---------------------------------------------------------------------------

def _band(score):
    if score is None:
        return "unscored"
    if score >= THRESHOLDS["include"]:
        return "high"
    if score >= THRESHOLDS["borderline"]:
        return "medium"
    return "low"


def score_cluster(merged, definition, critical_fields):
    """Return the relevance record for one merged cluster."""
    texts = cluster_texts(merged)
    terms = definition.get("terms") or []
    indexable = bool(texts.get("title") or texts.get("abstract")
                     or texts.get("venue"))
    record = {
        "screening_version": SCREENING_VERSION,
        "screening_decision": "unscored",
        "screening_reason": None,
        "screening_rationale": "",
        "score": None,
        "score_band": "unscored",
        "components": {},
        "applied_weights": {},
        "matched_terms": [],
        "unmatched_terms": list(terms),
        "term_evidence": [],
        "metadata_completeness": {"present": [], "missing": []},
        "identity": {},
        "corroboration": {"sources": [], "count": 0},
        "recency": {},
        "rank": None,
        "tie_group": None,
        "human_review_required": False,
        "notes": [],
    }

    # Metadata completeness: field-level, using merged field states.
    present, missing = [], []
    fields = (merged or {}).get("fields") or {}
    for field in critical_fields:
        info = fields.get(field) or {}
        if field in ("doi", "pmid", "pmcid", "arxiv"):
            info = ((merged or {}).get("identifiers") or {}).get(field) or {}
            state = info.get("state")
        else:
            state = info.get("state")
        if state in ("present", "conflicting"):
            present.append(field)
        else:
            missing.append(field)
    record["metadata_completeness"] = {
        "present": present, "missing": missing,
        "critical_fields": list(critical_fields),
        "rate": round(len(present) / float(len(critical_fields)), 4)
        if critical_fields else 0.0,
    }
    identity = _identity_strength(merged)
    record["identity"] = identity
    sources = sorted((merged or {}).get("source_ids") or [])
    corroboration = 0.0
    if sources:
        corroboration = round(1.0 - 1.0 / len(sources), 4)
    record["corroboration"] = {
        "sources": sources,
        "count": len(sources),
        "note": "independent source rows that agree on this work; not independent corroboration of the claim",
    }

    if not definition.get("defined") or not terms:
        record["screening_reason"] = "no_query_definition"
        record["screening_rationale"] = (
            "The case declares no usable search terms, so no relevance "
            "judgement is made. The cluster is retained unranked.")
        record["notes"].append(
            "Screening is skipped rather than guessed; add search_terms to the "
            "case to obtain a ranked, screened candidate set.")
    elif not indexable:
        record["screening_reason"] = "no_indexable_text"
        record["screening_rationale"] = (
            "No title, abstract or venue survived normalization, so the query "
            "terms cannot be matched against this cluster. It is retained and "
            "left for manual review instead of being scored as irrelevant.")
        record["human_review_required"] = True
    else:
        term_rows = match_terms(terms, texts)
        matched = [r for r in term_rows if r["matched"]]
        unmatched = [r["term"] for r in term_rows if not r["matched"]]
        record["matched_terms"] = [
            {"term": r["term"], "coverage": r["coverage"], "field": r["field"],
             "match_kind": r["match_kind"], "contribution": r["contribution"]}
            for r in matched]
        record["unmatched_terms"] = unmatched
        record["term_evidence"] = [
            {"term": r["term"], "field": r["field"], "match_kind": r["match_kind"],
             "coverage": r["coverage"], "pointer": r["pointer"],
             "record_id": r["record_id"], "source_id": r["source_id"],
             "excerpt": r["excerpt"]}
            for r in matched][:12]
        query_match = round(sum(r["contribution"] for r in term_rows)
                            / float(len(terms)), 4)

        components = {
            "query_match": query_match,
            "metadata_completeness": record["metadata_completeness"]["rate"],
            "identity_strength": identity["strength"],
            "corroboration": corroboration,
        }
        window = definition.get("year_window") or {}
        year = _year_of(merged)
        applicable = set(components)
        if window.get("from") is not None or window.get("to") is not None:
            if year is None:
                record["recency"] = {"applicable": False, "value": None,
                                     "year": None,
                                     "reason": "no publication year survived normalization"}
                record["notes"].append(
                    "Recency is not applied because the year is unknown; the "
                    "score renormalises over the remaining components.")
            else:
                low = window.get("from")
                high = window.get("to")
                inside = ((low is None or year >= low) and
                          (high is None or year <= high))
                component = 1.0 if inside else 0.0
                components["recency"] = component
                applicable.add("recency")
                record["recency"] = {"applicable": True, "value": component,
                                     "year": year, "window": dict(window),
                                     "inside_window": inside,
                                     "reason": "declared year window in the case"
                                     if inside else "outside the declared year window"}
        else:
            record["recency"] = {"applicable": False, "value": None,
                                 "year": year, "window": {},
                                 "reason": "the case declares no year window"}

        total_weight = sum(WEIGHTS[k] for k in applicable)
        score = sum(WEIGHTS[k] * components[k] for k in applicable) / total_weight
        score = round(score, 4)
        record["score"] = score
        record["components"] = {k: round(components[k], 4) for k in sorted(components)}
        record["applied_weights"] = {
            k: round(WEIGHTS[k] / total_weight, 4) for k in sorted(applicable)}

        if query_match < QUERY_EVIDENCE_FLOOR:
            decision, reason = "exclude", "no_query_evidence"
        elif score >= THRESHOLDS["include"]:
            decision, reason = "include", "score_at_or_above_include_threshold"
        elif score >= THRESHOLDS["borderline"]:
            decision, reason = "borderline", "score_between_borderline_and_include"
        else:
            decision, reason = "exclude", "score_below_borderline_threshold"
        record["screening_decision"] = decision
        record["screening_reason"] = reason
        record["score_band"] = _band(score)
        record["human_review_required"] = decision == "borderline"

        parts = []
        if matched:
            detail = "; ".join(
                "%s → %s (%s, coverage %.2f)" % (r["term"], r["field"],
                                                 r["match_kind"], r["coverage"])
                for r in matched[:4])
            parts.append("matched %d/%d query term(s): %s"
                         % (len(matched), len(terms), detail))
        else:
            parts.append("matched 0/%d query terms in title/abstract/venue/authors"
                         % len(terms))
        if unmatched:
            parts.append("unmatched: " + ", ".join(unmatched[:6]))
        parts.append("query_match %.3f" % query_match)
        parts.append("metadata %d/%d critical fields"
                     % (len(present), len(critical_fields)))
        parts.append("identity: %s" % (identity.get("kind") or "none"))
        if record["recency"].get("applicable"):
            parts.append("year %s inside_window=%s"
                         % (record["recency"].get("year"),
                            record["recency"].get("inside_window")))
        parts.append("sources: %s" % (", ".join(sources) or "none"))
        parts.append("score %.4f → %s" % (score, decision))
        record["screening_rationale"] = "; ".join(parts) + "."

    return record


def _rank_key(item):
    score = item["relevance"].get("score")
    year = item["relevance"].get("recency", {}).get("year")
    return (-(score if score is not None else -1.0),
            -(year if isinstance(year, int) else 0),
            item["cluster_id"])


def build_screening(case, plans, summaries, merged_by_id):
    """Build the screening/ranking block plus per-cluster relevance records.

    ``summaries`` is the ordered list of cluster summaries (base behaviour keeps
    that order untouched); the ranking is reported separately as an ordered
    view so the delivered candidate array stays byte-stable across runs.
    """
    definition = query_definition(case, plans)
    critical, critical_source = _critical_fields(case)
    per_cluster = {}
    for summary in summaries:
        cid = summary.get("cluster_id")
        per_cluster[cid] = score_cluster(merged_by_id.get(cid) or {},
                                        definition, critical)

    scored = [{"cluster_id": s.get("cluster_id"), "relevance": per_cluster[s.get("cluster_id")]}
              for s in summaries]
    ranked = sorted(scored, key=_rank_key)

    # Only clusters that survive screening form the ranked candidate set; an
    # excluded or unscored cluster keeps its score (or null) and its reason but
    # is deliberately not given a rank.
    candidates = [item for item in ranked
                  if item["relevance"].get("screening_decision")
                  in ("include", "borderline")]
    group_size = {}
    for item in candidates:
        rel = item["relevance"]
        key = (rel.get("score"), rel.get("recency", {}).get("year"))
        group_size[key] = group_size.get(key, 0) + 1

    ordered = []
    previous_key = None
    for position, item in enumerate(candidates, start=1):
        rel = item["relevance"]
        score = rel.get("score")
        year = rel.get("recency", {}).get("year")
        key = (score, year)
        if previous_key is not None and key == previous_key:
            rank = ordered[-1]["rank"]
        else:
            rank = position
        previous_key = key
        rel["rank"] = rank
        rel["tie_group"] = ("tie_%s_%s" % (str(score).replace(".", "p"),
                                            year if year is not None else "na")
                            if group_size.get(key, 0) > 1 else None)
        ordered.append({
            "rank": rank,
            "tie_group": rel["tie_group"],
            "cluster_id": item["cluster_id"],
            "score": score,
            "score_band": rel.get("score_band"),
            "screening_decision": rel.get("screening_decision"),
            "human_review_required": rel.get("human_review_required"),
            "year": year,
            "title": next((s.get("title") for s in summaries
                           if s.get("cluster_id") == item["cluster_id"]), None),
            "matched_terms": [m["term"] for m in rel.get("matched_terms") or []],
        })
    for item in scored:
        rel = item["relevance"]
        if rel.get("screening_decision") not in ("include", "borderline"):
            rel["rank"] = None
            rel["tie_group"] = None

    decisions = {"include": 0, "borderline": 0, "exclude": 0, "unscored": 0}
    for rel in per_cluster.values():
        decisions[rel.get("screening_decision", "unscored")] = \
            decisions.get(rel.get("screening_decision", "unscored"), 0) + 1

    # Term-level coverage and omissions: a declared term that matches nothing in
    # the snapshot is a reportable gap, not silence.
    term_rows = []
    omissions = []
    for term in definition.get("terms") or []:
        matched_clusters = [cid for cid, rel in per_cluster.items()
                            if any(m["term"] == term
                                   for m in rel.get("matched_terms") or [])]
        fields_hit = {}
        for cid, rel in per_cluster.items():
            for evidence in rel.get("term_evidence") or []:
                if evidence["term"] == term:
                    fields_hit[evidence["field"]] = fields_hit.get(
                        evidence["field"], 0) + 1
        row = {
            "term": term,
            "matched_clusters": sorted(matched_clusters),
            "matched_cluster_count": len(matched_clusters),
            "fields_hit": fields_hit,
            "zero_hits": not matched_clusters,
        }
        term_rows.append(row)
        if not matched_clusters:
            omissions.append({
                "type": "query_term_no_match",
                "term": term,
                "impact": ("no cluster in the supplied snapshot contains this "
                           "declared search term in title, abstract, venue or authors"),
                "action": ("widen the term, verify its spelling, or query another "
                           "source; the snapshot does not cover it"),
            })

    if definition.get("defined") and term_rows and \
            all(row["zero_hits"] for row in term_rows):
        omissions.append({
            "type": "no_query_term_matched_snapshot",
            "terms": [row["term"] for row in term_rows],
            "impact": ("the supplied snapshot contains no record matching any "
                       "declared query term; recall for this question is zero in "
                       "these materials"),
            "action": ("retain the empty screened set, report the gap and request "
                       "a snapshot produced by the declared query"),
        })

    excluded = [{"cluster_id": cid,
                 "title": next((s.get("title") for s in summaries
                                if s.get("cluster_id") == cid), None),
                 "score": rel.get("score"),
                 "reason": rel.get("screening_reason"),
                 "unmatched_terms": rel.get("unmatched_terms"),
                 "retained": True}
                for cid, rel in per_cluster.items()
                if rel.get("screening_decision") in ("exclude", "unscored")]
    excluded.sort(key=lambda x: (x["cluster_id"] or ""))

    return {
        "screening_version": SCREENING_VERSION,
        "scope_statement": (
            "Screening and ranking describe how well each cluster in this local "
            "snapshot matches the query terms declared in the case. They are not "
            "a scientific judgement about the literature, not global relevance "
            "and not a live search result. No cluster is removed from the ledger: "
            "excluded clusters are retained with their reason."),
        "query": definition,
        "policy": {
            "weights": dict(WEIGHTS),
            "thresholds": dict(THRESHOLDS),
            "field_weights": dict(FIELD_WEIGHTS),
            "query_evidence_floor": QUERY_EVIDENCE_FLOOR,
            "critical_fields": list(critical),
            "critical_fields_source": critical_source,
            "decisions": {
                "include": "score >= include threshold and query evidence present",
                "borderline": "score between thresholds; human adjudication required",
                "exclude": "score below borderline, or no query term evidence",
                "unscored": "no query definition, or no indexable text",
            },
            "ranking": ("score descending, then publication year descending, "
                        "then cluster_id; equal scores share a rank and a tie_group"),
            "renormalisation": ("components that do not apply to a cluster are "
                                "dropped and the remaining weights renormalised"),
        },
        "decisions": decisions,
        "ranking": {
            "defined": bool(ordered),
            "basis": "relevance_score_desc_year_desc_cluster_id",
            "ordered": ordered,
            "scored_clusters": len(ordered),
            "unscored_clusters": decisions.get("unscored", 0),
            "ranked_set": "clusters decided include or borderline; excluded clusters keep a score and a reason but no rank",
            "note": ("The delivered candidate array keeps its stable dedup order; "
                     "this block is the ranked view of the same clusters."),
        },
        "per_cluster": per_cluster,
        "term_coverage": term_rows,
        "omissions": omissions,
        "excluded_or_unscored": excluded,
        "artifacts": {"screening": "screening.json"},
    }


def _cluster_key(summary):
    """Only present when the host package derives a content cluster key.

    The scored base identifies clusters positionally, so this returns None and
    the key is omitted from the evidence row instead of being emitted as null.
    """
    return (summary or {}).get("cluster_key")


def screening_evidence_rows(screening, summaries):
    """Evidence rows that let a reviewer re-check each screening decision."""
    by_id = {s.get("cluster_id"): s for s in summaries}
    rows = []
    for entry in screening.get("ranking", {}).get("ordered", []):
        cid = entry["cluster_id"]
        rel = screening["per_cluster"].get(cid) or {}
        summary = by_id.get(cid) or {}
        row = {
            "kind": "screening_decision",
            "cluster_id": cid,
            "title": summary.get("title"),
            "rank": rel.get("rank"),
            "score": rel.get("score"),
            "screening_decision": rel.get("screening_decision"),
            "screening_reason": rel.get("screening_reason"),
            "screening_rationale": rel.get("screening_rationale"),
            "matched_terms": [m["term"] for m in rel.get("matched_terms") or []],
            "unmatched_terms": rel.get("unmatched_terms") or [],
            "term_evidence": rel.get("term_evidence") or [],
            "components": rel.get("components") or {},
            "policy_version": SCREENING_VERSION,
        }
        if _cluster_key(summary):
            row["cluster_key"] = _cluster_key(summary)
        rows.append(row)
    for cid in sorted(screening.get("per_cluster") or {}):
        rel = screening["per_cluster"][cid]
        if rel.get("screening_decision") in ("exclude", "unscored"):
            row = {
                "kind": "screening_decision",
                "cluster_id": cid,
                "title": (by_id.get(cid) or {}).get("title"),
                "rank": None,
                "score": rel.get("score"),
                "screening_decision": rel.get("screening_decision"),
                "screening_reason": rel.get("screening_reason"),
                "screening_rationale": rel.get("screening_rationale"),
                "matched_terms": [],
                "unmatched_terms": rel.get("unmatched_terms") or [],
                "term_evidence": [],
                "components": rel.get("components") or {},
                "policy_version": SCREENING_VERSION,
            }
            if _cluster_key(by_id.get(cid)):
                row["cluster_key"] = _cluster_key(by_id.get(cid))
            rows.append(row)
    return rows
