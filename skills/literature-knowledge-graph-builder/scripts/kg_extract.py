#!/usr/bin/env python3
"""kg_extract.py - deterministic extraction plus verified ingestion of Agent claims.

Two complementary sources of candidates:
1. `auto_extract`: conservative cue-based extraction directly from paragraph text.
2. `ingest_claims`: the Agent's structured extraction ledger, where every claim
   must carry source_id + paragraph_id + an exact short quote.  Claims whose
   quote/label/endpoint cannot be verified are NOT asserted; they become
   abstentions with a reason and {field, offending_value, limit} decision.

Nothing here raises on malformed input; every failure is recorded.
"""
from __future__ import annotations

import re

import kgcore as C


def _new_abstention(store, candidate, reason, source_id=None, paragraph_id=None, quote=None,
                    field="relation", offending_value=None, limit=None, quote_verified=False,
                    resolution_hint="", origin="claims"):
    store.append({
        "abstention_id": "A-%03d" % (len(store) + 1),
        "candidate": candidate,
        "reason": reason,
        "field": field,
        "offending_value": offending_value if offending_value is not None else candidate,
        "limit": limit,
        "source_id": source_id,
        "paragraph_id": paragraph_id,
        "quote": quote,
        "quote_verified": bool(quote_verified),
        "resolution_hint": resolution_hint,
        "origin": origin,
    })


def _surface(label, quote):
    if not label or not quote:
        return False
    lk = C.label_key(label)
    qk = C.label_key(quote)
    if lk and lk in qk:
        return True
    # also accept punctuation-stripped token containment
    l2 = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", lk)
    q2 = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", qk)
    return bool(l2) and l2 in q2


def _normalize_conditions(raw):
    out = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                for vv in v:
                    s = C.normalize_ws(vv)
                    if s:
                        out.append("%s=%s" % (k, s))
            else:
                s = C.normalize_ws(v)
                if s:
                    out.append("%s=%s" % (k, s))
    elif isinstance(raw, list):
        for v in raw:
            s = C.normalize_ws(v)
            if s:
                out.append(s)
    elif isinstance(raw, str):
        s = C.normalize_ws(raw)
        if s:
            out.append(s)
    seen = set()
    uniq = []
    for x in out:
        k = x.casefold()
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    return uniq


def _derive_quote_for_entity(label, source_id, paragraph_id, paragraphs):
    for p in paragraphs:
        if source_id and p.get("source_id") != source_id:
            continue
        if paragraph_id and str(p.get("paragraph_id")) != str(paragraph_id):
            continue
        text = p.get("text") or ""
        if not _surface(label, text):
            continue
        pos = C.label_key(text).find(C.label_key(label))
        # find the sentence containing the first case-insensitive occurrence
        low = text.casefold()
        idx = low.find(C.normalize_label(label).casefold())
        if idx < 0:
            idx = pos if pos >= 0 else 0
        for s, e in C.split_sentences(text):
            if s <= idx <= e or _surface(label, text[s:e]):
                return C.normalize_ws(text[s:e]), p
        return C.normalize_ws(text), p
    return None, None


def _derive_quote_for_relation(slabel, olabel, source_id, paragraph_id, paragraphs):
    cands = []
    for p in paragraphs:
        if source_id and p.get("source_id") != source_id:
            continue
        if paragraph_id and str(p.get("paragraph_id")) != str(paragraph_id):
            continue
        text = p.get("text") or ""
        for s, e in C.split_sentences(text):
            sent = text[s:e]
            if _surface(slabel, sent) and _surface(olabel, sent):
                cands.append((C.normalize_ws(sent), p))
    if len(cands) == 1:
        return cands[0][0], cands[0][1]
    return None, None


def _parse_entity(raw, idx, paragraphs, policy, decisions, abstentions):
    if isinstance(raw, str):
        raw = {"label": raw}
    if not isinstance(raw, dict):
        _new_abstention(abstentions, str(raw)[:120], "invalid_entity_claim_not_object", field="entity",
                        limit="object with label/type/source_id/paragraph_id/quote", origin="claims")
        return None
    label = C.normalize_label(raw.get("label") or raw.get("name") or raw.get("text") or "")
    if not label:
        _new_abstention(abstentions, raw.get("id"), "entity_missing_label", field="label",
                        offending_value=None, limit="non-empty label", origin="claims")
        return None
    etype = raw.get("type") or raw.get("entity_type") or "Entity"
    etype_map = {t.casefold(): t for t in policy.get("entity_types", [])}
    if str(etype).casefold() not in etype_map:
        decisions.append(C.decision(
            "UNKNOWN_ENTITY_TYPE", "type", etype, list(policy.get("entity_types", [])),
            "unknown entity type mapped to generic Entity"))
        etype = "Entity"
    else:
        etype = etype_map[str(etype).casefold()]
    aliases = raw.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [aliases]
    aliases = [C.normalize_label(a) for a in aliases if C.normalize_label(a) and C.label_key(a) != C.label_key(label)]
    source_id = raw.get("source_id") or raw.get("source") or ""
    paragraph_id = raw.get("paragraph_id") or raw.get("paragraph") or raw.get("pid") or ""
    source_id = str(source_id) if source_id != "" else ""
    paragraph_id = str(paragraph_id) if paragraph_id != "" else ""
    quote = raw.get("quote") or raw.get("evidence_quote") or raw.get("text_span")
    quote = C.normalize_ws(quote) if quote else ""
    quote_origin = "claim"
    if not quote:
        q, p = _derive_quote_for_entity(label, source_id, paragraph_id, paragraphs)
        if q:
            quote = q
            quote_origin = "derived_exact_sentence"
            if p is not None:
                source_id = source_id or p.get("source_id")
                paragraph_id = paragraph_id or str(p.get("paragraph_id"))
            decisions.append(C.decision(
                "QUOTE_DERIVED_FROM_PARAGRAPH", "quote", label, "declared paragraph contains the label",
                "claim omitted quote; the exact sentence containing the label was used",
                source_id=source_id or None, paragraph_id=paragraph_id or None))
    if not quote:
        _new_abstention(abstentions, label, "missing_quote", source_id=source_id, paragraph_id=paragraph_id,
                        field="quote", offending_value=None, limit="non-empty exact quote from the paper",
                        resolution_hint="add source_id, paragraph_id and an exact quote containing the label",
                        origin="claims")
        return None
    vq = C.verify_quote(paragraphs, source_id, paragraph_id, quote, policy)
    decisions.extend(vq.get("decisions", []))
    if not vq.get("ok"):
        _new_abstention(abstentions, label, "unverified_quote:" + str(vq.get("reason")),
                        source_id=source_id, paragraph_id=paragraph_id, quote=quote,
                        field="quote", offending_value=quote[:160], limit="quote must occur verbatim in the declared paragraph",
                        quote_verified=False, resolution_hint="copy an exact substring from the declared paragraph_id",
                        origin="claims")
        # still record the validation decision so nothing silently disappears
        decisions.append(C.decision(
            "QUOTE_UNVERIFIED", "quote", quote[:160], "exact substring of declared paragraph",
            "entity claim not asserted: " + str(vq.get("reason")),
            source_id=source_id or None, paragraph_id=paragraph_id or None))
        return None
    ev = vq["evidence"]
    source_id = ev["source_id"]
    paragraph_id = ev["paragraph_id"]
    quote = ev["quote"]
    if not _surface(label, quote) and not any(_surface(a, quote) for a in aliases):
        _new_abstention(abstentions, label, "label_not_in_verified_quote", source_id=source_id,
                        paragraph_id=paragraph_id, quote=quote, field="label", offending_value=label,
                        limit="label or alias must occur verbatim in the verified quote", quote_verified=True,
                        resolution_hint="use the exact surface form written in the paper or attach a quote that contains it",
                        origin="claims")
        decisions.append(C.decision(
            "LABEL_NOT_IN_QUOTE", "label", label, "verbatim in verified quote",
            "entity claim not asserted because the label does not appear in its own evidence",
            source_id=source_id, paragraph_id=paragraph_id))
        return None
    attribution = raw.get("attribution")
    if attribution not in policy.get("attribution_values", []):
        attribution, attr_basis = C.infer_attribution(quote, policy)
    else:
        attr_basis = "declared"
    rec = {
        "origin": "claims",
        "claim_index": idx,
        "label": label,
        "type": etype,
        "aliases": aliases,
        "source_id": source_id,
        "paragraph_id": paragraph_id,
        "quote": quote,
        "evidence": ev,
        "quote_origin": quote_origin,
        "attribution": attribution,
        "attribution_basis": attr_basis,
        "conditions": _normalize_conditions(raw.get("conditions")),
        "basis": raw.get("basis") or "agent_claim_with_verified_quote",
        "attributes": raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {},
        "raw_id": raw.get("id"),
        "merge_with": raw.get("merge_with") or raw.get("alias_of"),
    }
    # optional attributes copied for metrics etc.
    for k in ("value", "unit", "definition", "role", "section"):
        if k in raw and k not in rec["attributes"]:
            rec["attributes"][k] = raw[k]
    return rec


def _normalize_relation_type(raw_type, policy):
    if raw_type is None:
        return None
    t = str(raw_type).strip()
    allowed = policy.get("relation_types", {})
    for k in allowed:
        if t.casefold() == k.casefold():
            return k
    syn = policy.get("relation_synonyms", {})
    if t.casefold() in {k.casefold() for k in syn}:
        for k, v in syn.items():
            if t.casefold() == k.casefold():
                return v
    return None


def _endpoint_label(raw):
    if isinstance(raw, dict):
        return C.normalize_label(raw.get("label") or raw.get("name") or raw.get("id") or "")
    return C.normalize_label(raw or "")


def _parse_relation(raw, idx, paragraphs, policy, decisions, abstentions):
    if not isinstance(raw, dict):
        _new_abstention(abstentions, str(raw)[:120], "invalid_relation_claim_not_object", field="relation",
                        limit="object with type/subject/object/source_id/paragraph_id/quote", origin="claims")
        return None
    rtype_raw = raw.get("type") or raw.get("relation") or raw.get("relation_type")
    rtype = _normalize_relation_type(rtype_raw, policy)
    slabel = _endpoint_label(raw.get("subject") if "subject" in raw else raw.get("from"))
    olabel = _endpoint_label(raw.get("object") if "object" in raw else (raw.get("to") or raw.get("target")))
    candidate = "%s -[%s]-> %s" % (slabel or "?", rtype_raw or "?", olabel or "?")
    if rtype is None:
        _new_abstention(abstentions, candidate, "unsupported_relation_type", field="type",
                        offending_value=rtype_raw, limit=sorted(policy.get("relation_types", {}).keys()),
                        resolution_hint="use one of the declared relation types or leave the relation undetermined",
                        origin="claims")
        decisions.append(C.decision(
            "UNSUPPORTED_RELATION_TYPE", "type", rtype_raw, sorted(policy.get("relation_types", {}).keys()),
            "relation not asserted"))
        return None
    if not slabel or not olabel:
        _new_abstention(abstentions, candidate, "relation_missing_endpoint", field="subject/object",
                        offending_value=None, limit="non-empty subject and object labels", origin="claims")
        return None
    if C.label_key(slabel) == C.label_key(olabel):
        _new_abstention(abstentions, candidate, "self_relation_endpoints_identical", field="subject/object",
                        offending_value=slabel, limit="distinct subject and object", origin="claims")
        return None
    source_id = str(raw.get("source_id") or raw.get("source") or "")
    paragraph_id = str(raw.get("paragraph_id") or raw.get("paragraph") or raw.get("pid") or "")
    quote = raw.get("quote") or raw.get("evidence_quote") or raw.get("text_span")
    quote = C.normalize_ws(quote) if quote else ""
    quote_origin = "claim"
    if not quote:
        q, p = _derive_quote_for_relation(slabel, olabel, source_id, paragraph_id, paragraphs)
        if q:
            quote = q
            quote_origin = "derived_exact_sentence"
            if p is not None:
                source_id = source_id or p.get("source_id")
                paragraph_id = paragraph_id or str(p.get("paragraph_id"))
            decisions.append(C.decision(
                "QUOTE_DERIVED_FROM_PARAGRAPH", "quote", candidate, "a sentence in the declared paragraph mentions both endpoints",
                "claim omitted quote; the unique exact sentence was used",
                source_id=source_id or None, paragraph_id=paragraph_id or None))
    if not quote:
        _new_abstention(abstentions, candidate, "missing_quote", source_id=source_id, paragraph_id=paragraph_id,
                        field="quote", offending_value=None, limit="non-empty exact quote containing both endpoints",
                        resolution_hint="include the exact supporting sentence", origin="claims")
        return None
    vq = C.verify_quote(paragraphs, source_id, paragraph_id, quote, policy)
    decisions.extend(vq.get("decisions", []))
    if not vq.get("ok"):
        _new_abstention(abstentions, candidate, "unverified_quote:" + str(vq.get("reason")),
                        source_id=source_id, paragraph_id=paragraph_id, quote=quote, field="quote",
                        offending_value=quote[:160], limit="quote must occur verbatim in the declared paragraph",
                        quote_verified=False, resolution_hint="copy the exact sentence from the declared paragraph_id",
                        origin="claims")
        decisions.append(C.decision(
            "QUOTE_UNVERIFIED", "quote", quote[:160], "exact substring of declared paragraph",
            "relation claim not asserted: " + str(vq.get("reason")),
            source_id=source_id or None, paragraph_id=paragraph_id or None))
        return None
    ev = vq["evidence"]
    source_id = ev["source_id"]
    paragraph_id = ev["paragraph_id"]
    quote = ev["quote"]
    # co-occurrence / speculation are not relation evidence
    strength_raw = raw.get("evidence_strength") or raw.get("strength") or ""
    basis_raw = str(raw.get("basis") or "")
    if str(strength_raw).casefold() == "cooccurrence" or "co-occurrence" in basis_raw.casefold() or "cooccurrence" in basis_raw.casefold():
        _new_abstention(abstentions, candidate, policy.get("cooccurrence_only_reason"),
                        source_id=source_id, paragraph_id=paragraph_id, quote=quote, field="evidence_strength",
                        offending_value=strength_raw or basis_raw[:60], limit="direct textual relation cue, not mere co-occurrence",
                        quote_verified=True, origin="claims")
        decisions.append(C.decision(
            "COOCCURRENCE_NOT_EVIDENCE", "evidence_strength", strength_raw or "cooccurrence",
            "direct textual relation cue", "relation not asserted from co-occurrence", source_id=source_id,
            paragraph_id=paragraph_id))
        return None
    # endpoints must appear in the verified quote
    slabel_in = _surface(slabel, quote)
    olabel_in = _surface(olabel, quote)
    if not (slabel_in and olabel_in):
        missing = []
        if not slabel_in:
            missing.append("subject:" + slabel)
        if not olabel_in:
            missing.append("object:" + olabel)
        _new_abstention(abstentions, candidate, "endpoint_not_in_verified_quote", source_id=source_id,
                        paragraph_id=paragraph_id, quote=quote, field="subject/object",
                        offending_value="; ".join(missing),
                        limit="both endpoint surface forms must occur in the verified quote",
                        quote_verified=True, resolution_hint="quote a sentence that contains both endpoints",
                        origin="claims")
        decisions.append(C.decision(
            "ENDPOINT_NOT_IN_QUOTE", "subject/object", "; ".join(missing), "both endpoints in quote",
            "relation claim not asserted", source_id=source_id, paragraph_id=paragraph_id))
        return None
    attribution = raw.get("attribution")
    if attribution not in policy.get("attribution_values", []):
        attribution, attr_basis = C.infer_attribution(quote, policy)
    else:
        attr_basis = "declared"
    strength = raw.get("evidence_strength") or raw.get("strength")
    if strength not in policy.get("evidence_strength_values", []):
        strength = "indirect" if attribution == "cited_other" else "direct"
    if attribution == "cited_other" and strength == "direct":
        strength = "indirect"
        decisions.append(C.decision(
            "CITED_OTHER_DOWNGRADED", "evidence_strength", "direct", "indirect for cited_other attribution",
            "relation remains attributed to another source, not asserted as the current paper's direct result",
            source_id=source_id, paragraph_id=paragraph_id))
    direct = bool(strength == "direct" and attribution != "cited_other")
    # numeric claims must occur in the quote
    num_fields = []
    for k in ("value", "metric_value", "result_value"):
        if k in raw and raw[k] is not None:
            num_fields.append(raw[k])
    if raw.get("unit"):
        num_fields.append(raw.get("unit"))
    if num_fields:
        quote_nums = set(re.findall(r"[0-9]+(?:\.[0-9]+)?", quote))
        for v in num_fields:
            for num in re.findall(r"[0-9]+(?:\.[0-9]+)?", str(v)):
                if num not in quote_nums:
                    _new_abstention(abstentions, candidate, "number_not_in_quote", source_id=source_id,
                                    paragraph_id=paragraph_id, quote=quote, field="value",
                                    offending_value=str(v), limit="explicit number must occur in the verified quote",
                                    quote_verified=True, origin="claims")
                    decisions.append(C.decision(
                        "NUMBER_NOT_IN_QUOTE", "value", str(v), "number verbatim in quote",
                        "relation claim not asserted", source_id=source_id, paragraph_id=paragraph_id))
                    return None
    conditions = _normalize_conditions(raw.get("conditions"))
    rec = {
        "origin": "claims",
        "claim_index": idx,
        "type": rtype,
        "subject_label": slabel,
        "object_label": olabel,
        "source_id": source_id,
        "paragraph_id": paragraph_id,
        "quote": quote,
        "evidence": ev,
        "quote_origin": quote_origin,
        "attribution": attribution,
        "attribution_basis": attr_basis,
        "evidence_strength": strength,
        "direct_evidence": direct,
        "conditions": conditions,
        "basis": raw.get("basis") or "agent_claim_with_verified_quote",
        "value": raw.get("value"),
        "unit": raw.get("unit"),
        "raw_id": raw.get("id"),
    }
    if "conditions" in raw and isinstance(raw.get("conditions"), dict):
        rec["conditions_map"] = raw.get("conditions")
    return rec


def _side_evidence(side, paragraphs, policy, decisions, label_suffix):
    if not isinstance(side, dict):
        return None
    source_id = str(side.get("source_id") or side.get("source") or "")
    paragraph_id = str(side.get("paragraph_id") or side.get("paragraph") or "")
    quote = C.normalize_ws(side.get("quote") or "")
    if not quote:
        return {"ok": False, "reason": "missing_quote", "source_id": source_id, "paragraph_id": paragraph_id}
    vq = C.verify_quote(paragraphs, source_id, paragraph_id, quote, policy)
    decisions.extend(vq.get("decisions", []))
    if not vq.get("ok"):
        return {"ok": False, "reason": vq.get("reason"), "source_id": source_id, "paragraph_id": paragraph_id, "quote": quote}
    ev = vq["evidence"]
    label = C.normalize_label(side.get("label") or side.get("term") or "")
    if label and not _surface(label, ev["quote"]):
        return {"ok": False, "reason": "label_not_in_quote", "source_id": ev["source_id"],
                "paragraph_id": ev["paragraph_id"], "quote": ev["quote"]}
    ev["label"] = label
    ev["ok"] = True
    return ev


def _parse_alignment(raw, idx, paragraphs, policy, decisions, abstentions):
    if not isinstance(raw, dict):
        return None
    term_a = C.normalize_label(raw.get("term_a") or raw.get("label_a") or raw.get("a") or "")
    term_b = C.normalize_label(raw.get("term_b") or raw.get("label_b") or raw.get("b") or "")
    if not term_a or not term_b:
        _new_abstention(abstentions, "%s <-> %s" % (term_a, term_b), "alignment_missing_term",
                        field="term_a/term_b", offending_value=None, limit="non-empty terms on both sides",
                        origin="claims")
        return None
    dec_raw = str(raw.get("decision") or raw.get("verdict") or "candidate_same_concept").strip().casefold()
    allowed = policy.get("alignment_decisions", [])
    dec_map = {
        "same_concept": "candidate_same_concept",
        "candidate": "candidate_same_concept",
        "merge_candidate": "candidate_merge",
        "candidate_merge": "candidate_merge",
        "merge": "merge",
        "merged": "merge",
        "distinct": "not_merged",
        "not_mergeable": "not_merged",
        "do_not_merge": "not_merged",
        "conflict": "distinct_conflict",
        "distinct_conflict": "distinct_conflict",
    }
    dec = dec_map.get(dec_raw, dec_raw)
    if dec not in allowed:
        dec = "candidate_same_concept"
        decisions.append(C.decision(
            "UNKNOWN_ALIGNMENT_DECISION", "decision", dec_raw, allowed,
            "alignment recorded as candidate_same_concept, not merged"))
    side_a = None
    if isinstance(raw.get("evidence_a"), dict):
        side_a = dict(raw["evidence_a"])
    elif isinstance(raw.get("a"), dict) and (raw.get("a").get("quote") or raw.get("a").get("source_id")):
        side_a = dict(raw["a"])
    if side_a is not None:
        side_a.setdefault("label", term_a)
        side_a.setdefault("source_id", raw.get("source_a"))
        side_a.setdefault("paragraph_id", raw.get("paragraph_a"))
        side_a.setdefault("quote", raw.get("quote_a"))
    elif raw.get("source_a") or raw.get("quote_a"):
        side_a = {"label": term_a, "source_id": raw.get("source_a"), "paragraph_id": raw.get("paragraph_a"),
                  "quote": raw.get("quote_a")}
    side_b = None
    if isinstance(raw.get("evidence_b"), dict):
        side_b = dict(raw["evidence_b"])
    elif isinstance(raw.get("b"), dict) and (raw.get("b").get("quote") or raw.get("b").get("source_id")):
        side_b = dict(raw["b"])
    if side_b is not None:
        side_b.setdefault("label", term_b)
        side_b.setdefault("source_id", raw.get("source_b"))
        side_b.setdefault("paragraph_id", raw.get("paragraph_b"))
        side_b.setdefault("quote", raw.get("quote_b"))
    elif raw.get("source_b") or raw.get("quote_b"):
        side_b = {"label": term_b, "source_id": raw.get("source_b"), "paragraph_id": raw.get("paragraph_b"),
                  "quote": raw.get("quote_b")}
    ev_a = _side_evidence(side_a, paragraphs, policy, decisions, "a") if side_a else None
    ev_b = _side_evidence(side_b, paragraphs, policy, decisions, "b") if side_b else None
    raw_conditions = raw.get("conditions") if isinstance(raw.get("conditions"), dict) else None
    cond_a_src = raw.get("conditions_a")
    cond_b_src = raw.get("conditions_b")
    if isinstance(raw_conditions, dict):
        cond_a_src = cond_a_src if cond_a_src is not None else raw_conditions.get("a")
        cond_b_src = cond_b_src if cond_b_src is not None else raw_conditions.get("b")
    cond_a = _normalize_conditions(cond_a_src)
    cond_b = _normalize_conditions(cond_b_src)
    type_a = C.normalize_label(raw.get("type_a") or "")
    type_b = C.normalize_label(raw.get("type_b") or "")
    reasons = []
    if dec == "merge":
        mp = policy.get("merge_policies", {})
        if mp.get("cross_paper_merge_min_basis") == "two_sided_verified_quote":
            if not (ev_a and ev_a.get("ok") and ev_b and ev_b.get("ok")):
                dec = "candidate_same_concept"
                reasons.append("merge_basis_insufficient: both sides need a verified quote")
                decisions.append(C.decision(
                    "MERGE_BASIS_INSUFFICIENT", "evidence_a/evidence_b",
                    {"a_ok": bool(ev_a and ev_a.get("ok")), "b_ok": bool(ev_b and ev_b.get("ok"))},
                    "two_sided_verified_quote", "alignment downgraded to candidate_same_concept; no cross-paper merge"))
        if mp.get("never_merge_on_condition_diff") and (cond_a or cond_b) and set(cond_a) != set(cond_b):
            dec = "not_merged"
            reasons.append("different_conditions_or_samples" if (cond_a and cond_b)
                           else "conditions_reported_in_only_one_paper_not_transferable")
            decisions.append(C.decision(
                "MERGE_BLOCKED_CONDITION_DIFF", "conditions", {"a": cond_a, "b": cond_b},
                "identical conditions for a cross-paper merge",
                "conditions differ or are reported only in one paper; nodes stay separate"))
        if mp.get("never_merge_on_type_mismatch") and type_a and type_b and type_a.casefold() != type_b.casefold():
            dec = "not_merged"
            reasons.append("type_mismatch")
            decisions.append(C.decision(
                "MERGE_BLOCKED_TYPE_MISMATCH", "type_a/type_b", [type_a, type_b],
                "same entity type for a merge", "type mismatch; nodes stay separate"))
    if C.looks_generic_term(term_a, policy) and C.looks_generic_term(term_b, policy):
        if dec == "merge":
            dec = "not_merged"
        if "generic_term_does_not_identify_physical_object" not in reasons:
            reasons.append("generic_term_does_not_identify_physical_object")
    if dec == "merge" and not reasons:
        reasons.append("two_sided_verified_basis")
    if dec in ("not_merged", "distinct_conflict") and not reasons:
        reasons.append(str(raw.get("reason") or "declared_not_mergeable"))
    record = {
        "alignment_id": None,
        "term_a": term_a,
        "term_b": term_b,
        "type_a": type_a or None,
        "type_b": type_b or None,
        "source_a": (ev_a or {}).get("source_id") or raw.get("source_a"),
        "source_b": (ev_b or {}).get("source_id") or raw.get("source_b"),
        "evidence_a": ev_a if (ev_a and ev_a.get("ok")) else None,
        "evidence_b": ev_b if (ev_b and ev_b.get("ok")) else None,
        "conditions_a": cond_a,
        "conditions_b": cond_b,
        "decision": dec,
        "reasons": reasons,
        "basis": raw.get("basis") or "agent_declared_alignment",
        "origin": "claims",
    }
    return record


def ingest_claims(claims_obj, paragraphs, policy, decisions, abstentions):
    out = {"entities": [], "relations": [], "alignments": [], "declared_abstentions": []}
    lim = policy.get("limits", {})
    if not isinstance(claims_obj, dict):
        if isinstance(claims_obj, list):
            claims_obj = {"entities": claims_obj}
        else:
            if claims_obj is not None and "_error" in claims_obj:
                decisions.append(C.decision("CLAIMS_UNREADABLE", "claims_file", claims_obj.get("_error"),
                                            "readable JSON claims ledger", "no claims ingested; auto extraction still runs"))
            return out
    if claims_obj.get("_error"):
        decisions.append(C.decision("CLAIMS_UNREADABLE", "claims_file", claims_obj.get("_error"),
                                    "readable JSON claims ledger", "no claims ingested; auto extraction still runs"))
        return out
    ents = claims_obj.get("entities") or []
    rels = claims_obj.get("relations") or claims_obj.get("edges") or []
    aligns = claims_obj.get("alignments") or claims_obj.get("cross_paper_alignments") or []
    absts = claims_obj.get("abstentions") or []
    max_claims = int(lim.get("max_claims", 5000))
    if len(ents) + len(rels) > max_claims:
        decisions.append(C.decision("CLAIMS_CAP", "claims.count", len(ents) + len(rels), max_claims,
                                    "claims beyond the cap were not ingested"))
        ents = ents[:max_claims]
        rels = rels[:max(0, max_claims - len(ents))]
    for i, raw in enumerate(ents):
        rec = _parse_entity(raw, i, paragraphs, policy, decisions, abstentions)
        if rec is not None:
            out["entities"].append(rec)
    for i, raw in enumerate(rels):
        rec = _parse_relation(raw, i, paragraphs, policy, decisions, abstentions)
        if rec is not None:
            out["relations"].append(rec)
    for i, raw in enumerate(aligns):
        rec = _parse_alignment(raw, i, paragraphs, policy, decisions, abstentions)
        if rec is not None:
            out["alignments"].append(rec)
    for i, raw in enumerate(absts):
        if isinstance(raw, str):
            raw = {"candidate": raw, "reason": "declared_undetermined"}
        if not isinstance(raw, dict):
            continue
        _new_abstention(
            abstentions, str(raw.get("candidate") or raw.get("relation") or "")[:200],
            str(raw.get("reason") or "declared_undetermined"),
            source_id=raw.get("source_id"), paragraph_id=raw.get("paragraph_id"),
            quote=raw.get("quote"), field=str(raw.get("field") or "relation"),
            offending_value=raw.get("offending_value"), limit=str(raw.get("limit") or "not determined from the material"),
            quote_verified=False, resolution_hint=str(raw.get("resolution_hint") or ""), origin="claims")
        out["declared_abstentions"].append(raw)
    return out


# ---------------------------------------------------------------------------
# Deterministic auto extraction (fallback when the Agent supplies no claims)
# ---------------------------------------------------------------------------


def _auto_quote(sent, labels, max_quote):
    """Return an exact substring of `sent` (already whitespace-normalised)."""
    if len(sent) <= max_quote:
        return sent
    low = sent.casefold()
    positions = []
    last = 0
    for label in labels:
        if not label:
            continue
        pos = low.find(C.normalize_label(label).casefold())
        if pos >= 0:
            positions.append(pos)
            last = max(last, pos + len(label))
    first = min(positions) if positions else 0
    start = max(0, first - 80)
    end = min(len(sent), max(start + max_quote, last + 20))
    return sent[start:end].strip()

_NEGATION_RE = re.compile(
    r"(?<![a-z])(?:"
    r"(?:not|never|no|nor|neither|without|cannot|can't|can\u2019t|couldn't|didn't|doesn't|"
    r"don't|isn't|wasn't|weren't|aren't|won't|wouldn't|shouldn't|hardly|rarely|seldom|none)"
    r"|(?:fail|fails|failed|failing|unable)\s+to|lacks?|lacking)"
    r"(?:(?:\s*,\s*|\s+)(?:significantly|statistically|directly|consistently|clearly|"
    r"substantially|markedly|much|any|really|actually|also|necessarily|however|further|"
    r"apparently|still|yet|longer|always|generally|truly|fully|completely|entirely|totally|"
    r"been|be|being|is|was|were|are|shown|observed|found|seen|demonstrated|able|to)){0,4}"
    r"\s*,?\s*$"
)
_NEGATION_ZH_RE = re.compile(
    r"(?:并未|并不是|并不|并没有|没有|未能|不能|无法|不再|不|未|没|非)"
    r"(?:显著地?|明显地?|直接|完全|大幅)?$"
)


def _cue_is_negated(sent_low, cue_start):
    """True when a negation in the same clause scopes over the cue at cue_start."""
    prefix = sent_low[:cue_start]
    for sep in ".!?;:()":
        pos = prefix.rfind(sep)
        if pos >= 0:
            prefix = prefix[pos + 1:]
    tail = prefix.strip()
    # Preserve polarity across a short parenthetical qualifier, but do not
    # transfer it across a new assertion or an explicit contrast.
    scope = re.split(r'[.!?;:。；！？]|\b(?:but|whereas|however)\b|但是|然而',
                     re.sub(r'\([^()]{0,90}\)', ' ', sent_low[:cue_start]))[-1].strip()
    if re.search(r"(?:\bnot only|不仅|不但)$",scope):return False
    if _NEGATION_RE.search(scope):return True
    if re.search(r"(?:\b(?:no evidence|no indication|no proof) ?(?:that(?: it| this)?|of)?|\b(?:isn|wasn|weren|aren|didn|doesn|couldn|wouldn|shouldn|don)ʼ?t|(?:未发现|未证实|未显示|并无证据表明)(?:其|该方法)?)$",scope.replace('’','').replace("'",'')):
        return True
    if _NEGATION_ZH_RE.search(tail):
        return True
    return _NEGATION_RE.search(tail) is not None


def _metric_entity_and_edge(sentence, ents_in_sentence, source_id, paragraph_id, policy, entities, relations):
    """Ground a reported metric value in the sentence.

    A number is accepted as a metric value only when the policy's connector/unit
    rule holds (see policy['metric_value']) and the number is not a condition
    (temperature/pressure/concentration/time) that merely follows the word.
    """
    low_sentence = sentence.casefold()
    metric_names = sorted(policy.get("metric_names", []), key=len, reverse=True)
    mv = policy.get("metric_value", {})
    window_chars = int(mv.get("window_chars", 48))
    connectors = [c.casefold() for c in mv.get("connectors", [])]
    units = mv.get("units", [])
    cond_units = mv.get("condition_units", [])
    cond_rx = re.compile(r"^\s*(%s)(?![A-Za-z])" % "|".join(re.escape(u) for u in sorted(cond_units, key=len, reverse=True)))
    found_any = False
    for metric in metric_names:
        idx = low_sentence.find(metric.casefold())
        if idx < 0:
            continue
        m_end = idx + len(metric)
        window = sentence[m_end: m_end + window_chars]
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(%|‰|mg/L|g/L|mol%|wt%|ms|s|min|h|MB|GB|fold|×|x)?", window)
        if not m:
            continue
        before = window[:m.start()].strip().casefold()
        unit = m.group(2) or ""
        after = window[m.end():]
        if cond_rx.match(after):
            continue  # a condition value (e.g. "at 300 °C"), not a metric result
        connector_ok = any(re.search(r"(?<![a-z])%s$" % re.escape(c), before) for c in connectors)
        if not connector_ok and unit not in units:
            continue
        if not connector_ok:
            # unit alone is allowed only when the unit is not a bare seconds/minute symbol attached to a condition phrase
            pass
        if unit not in units and cond_rx.match(unit + after):
            continue
        value = m.group(1)
        label = C.normalize_label(metric)
        quote = _auto_quote(sentence, [label], int(policy.get("limits", {}).get("max_quote_chars", 800)))
        ents_in_sentence.setdefault(("Metric", C.label_key(label)), {"label": label, "type": "Metric"})
        entities.append({
            "origin": "auto",
            "label": label,
            "type": "Metric",
            "aliases": [],
            "source_id": source_id,
            "paragraph_id": paragraph_id,
            "quote": quote,
            "evidence": None,
            "attribution": "unknown",
            "conditions": C.find_condition_strings(sentence, policy),
            "basis": "metric_value_pattern",
            "attributes": {"value": value, "unit": unit, "reported_metric": label},
            "auto": True,
        })
        # nearest entity before the metric occurrence
        subj = None
        best_pos = -1
        for (etype, key), info in ents_in_sentence.items():
            if etype == "Metric":
                continue
            pos = low_sentence.rfind(C.label_key(info["label"]), 0, idx)
            if pos > best_pos:
                best_pos = pos
                subj = info["label"]
        if subj and C.label_key(subj) != C.label_key(label):
            attribution, _ = C.infer_attribution(sentence, policy)
            relations.append({
                "origin": "auto",
                "type": "reports_metric",
                "subject_label": subj,
                "object_label": label,
                "source_id": source_id,
                "paragraph_id": paragraph_id,
                "quote": quote,
                "evidence": None,
                "attribution": attribution,
                "evidence_strength": "indirect" if attribution == "cited_other" else "direct",
                "direct_evidence": attribution != "cited_other",
                "conditions": C.find_condition_strings(sentence, policy),
                "basis": "metric_value_pattern",
                "value": value,
                "unit": unit,
                "auto": True,
            })
        found_any = True
    return found_any


def _clean_auto_label(label, policy, use_boundary=True):
    """Deterministically trim leading words and boundary cues from an auto label.

    Rule constants live in policy['label_cleanup']; no model judgement is used.
    Returns "" when the result is shorter than the policy minimum.
    """
    lc = policy.get("label_cleanup", {})
    s = C.normalize_label(label)
    lead_phrases = sorted([p for p in lc.get("lead_phrases", []) if p], key=len, reverse=True)
    lead_words = {w.casefold() for w in lc.get("lead_stopwords", [])}
    cues = sorted([c for c in lc.get("boundary_cues", []) if c], key=len, reverse=True)
    for _ in range(8):
        changed = False
        low = s.casefold()
        for ph in lead_phrases:
            phl = ph.casefold()
            if low.startswith(phl + " "):
                s = s[len(ph):].strip(" ,;:-")
                changed = True
                break
            if low == phl:
                return ""
        if changed:
            continue
        words = s.split()
        if len(words) > 1 and words[0].casefold().strip(".,;:()") in lead_words:
            s = " ".join(words[1:]).strip(" ,;:-")
            changed = True
        if not changed:
            break
    if use_boundary:
        low = s.casefold()
        best = -1
        cut_len = 0
        for cue in cues:
            pos = low.rfind(cue.casefold())
            if pos > best:
                best = pos
                cut_len = len(cue)
        if best >= 0:
            tail = s[best + cut_len:].strip(" ,;:-")
            if len(tail) >= int(lc.get("min_label_chars", 3)):
                s = tail
                # trim again after cutting (e.g. " the X" -> cue keeps " the X" trimmed above)
                words = s.split()
                while len(words) > 1 and words[0].casefold().strip(".,;:()") in lead_words:
                    words = words[1:]
                s = " ".join(words).strip(" ,;:-")
    if use_boundary:
        trail = {w.casefold() for w in lc.get("trailing_stopwords", [])}
        words = s.split()
        if len(words) >= 3 and words[-1].casefold().strip(".,;:()") in trail:
            cand = " ".join(words[:-1]).strip(" ,;:-")
            if len(cand) >= 5:
                s = cand
    s = C.normalize_label(s)
    if len(s) < int(lc.get("min_label_chars", 3)):
        return ""
    if len(s) > int(lc.get("max_label_chars", 80)):
        s = s[: int(lc.get("max_label_chars", 80))].strip()
    max_words = int(lc.get("max_label_words", 10))
    words = s.split()
    if len(words) > max_words:
        s = " ".join(words[:max_words]).strip(" ,;:-")
    return s


def _type_from_phrase(low):
    if any(w in low for w in ("dataset", "benchmark", "corpus", "database")):
        return "Dataset"
    if any(w in low for w in ("material", "sample", "catalyst", "polymer", "alloy", "compound", "substrate", "electrode", "membrane")):
        return "Material"
    if any(w in low for w in ("task", "classification", "detection", "prediction", "segmentation", "retrieval", "summarization", "translation")):
        return "Task"
    if any(w in low for w in ("conclusion",)):
        return "Conclusion"
    return "Method"


def auto_extract(paragraphs, policy, decisions=None, abstentions=None):
    """Conservative cue-based extraction.  Every quote is an exact substring."""
    decisions = decisions if decisions is not None else []
    abstentions = abstentions if abstentions is not None else []
    lim = policy.get("limits", {})
    max_quote = int(lim.get("max_quote_chars", 800))
    max_abst = int(lim.get("max_abstentions_per_source", 40))
    max_cooc = int(lim.get("max_cooccurrence_records_per_source", 10))
    entities = []
    relations = []
    cooc_count = {}
    abst_count = {}
    seen_entities = set()
    acronym_rx = re.compile(policy.get("acronym_pattern", ""))
    stop_acr = {x.casefold() for x in policy.get("acronym_stopwords", [])}
    stop_words = {x.casefold() for x in policy.get("stop_label_words", [])}
    cue_patterns = []
    for spec in policy.get("entity_cue_patterns", []):
        try:
            cue_patterns.append((spec.get("type", "Entity"), re.compile(spec.get("regex", ""), re.IGNORECASE)))
        except re.error:
            continue
    metric_names = [m.casefold() for m in policy.get("metric_names", [])]

    def _emit_entity(rec):
        key = (rec.get("source_id"), str(rec.get("paragraph_id")), rec.get("type"), C.label_key(rec.get("label")))
        if key in seen_entities:
            return False
        seen_entities.add(key)
        entities.append(rec)
        return True

    def _mentions(label, sent_text):
        lab = C.normalize_label(label)
        if not lab:
            return False
        if re.fullmatch(r"[A-Za-z0-9\-]+", lab):
            return re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(lab), sent_text) is not None
        return C.label_key(lab) in C.label_key(sent_text)

    generic_keys = {C.label_key(x) for x in policy.get("generic_terms", [])}
    known_mentions = {}  # source_id -> list of {label, type, keys}

    for p in paragraphs:
        source_id = p.get("source_id")
        paragraph_id = str(p.get("paragraph_id"))
        text = p.get("text") or ""
        abst_count.setdefault(source_id, 0)
        cooc_count.setdefault(source_id, 0)
        for s, e in C.split_sentences(text):
            sent_raw = text[s:e]
            sent = C.normalize_ws(sent_raw)
            if len(sent) < 4:
                continue
            sentence_ents = {}
            sentence_alias_pairs = set()
            conditions = C.find_condition_strings(sent, policy)
            # ---- acronym definitions: collect expansion/acronym locally ----
            for m in acronym_rx.finditer(sent):
                expansion = _clean_auto_label(m.group(1), policy, use_boundary=True)
                acronym = C.normalize_label(m.group(2))
                if acronym.casefold() in stop_acr or not expansion:
                    continue
                if C.label_key(expansion) in stop_words:
                    continue
                if C.label_key(expansion) == C.label_key(acronym):
                    continue
                etype = _type_from_phrase(expansion.casefold())
                quote = _auto_quote(sent, [expansion, acronym], max_quote)
                _emit_entity({
                    "origin": "auto",
                    "label": expansion,
                    "type": etype,
                    "aliases": [acronym],
                    "source_id": source_id,
                    "paragraph_id": paragraph_id,
                    "quote": C.normalize_ws(quote),
                    "evidence": None,
                    "attribution": "unknown",
                    "conditions": conditions,
                    "basis": "acronym_definition_in_text",
                    "attributes": {"definition": expansion, "acronym": acronym},
                    "auto": True,
                })
                sentence_ents[(etype, C.label_key(expansion))] = {"label": expansion, "type": etype}
                sentence_ents[(etype, C.label_key(acronym))] = {"label": acronym, "type": etype}
                sentence_alias_pairs.add(frozenset((C.label_key(expansion), C.label_key(acronym))))
                known_mentions.setdefault(source_id, []).append(
                    {"label": expansion, "type": etype, "surface": expansion})
                known_mentions.setdefault(source_id, []).append(
                    {"label": acronym, "type": etype, "surface": acronym})
            # ---- in-text researcher mentions (declared Researcher entity type) ----
            for spec in policy.get("researcher_patterns", []):
                try:
                    rx_person = re.compile(spec.get("regex") or "")
                except re.error:
                    continue
                etype = spec.get("type", "Researcher")
                for m in rx_person.finditer(sent):
                    label = _clean_auto_label(m.group(0), policy, use_boundary=False)
                    if not label or len(label) < 3 or not _surface(label, sent):
                        continue
                    quote = _auto_quote(sent, [label], max_quote)
                    if _emit_entity({
                        "origin": "auto",
                        "label": label,
                        "type": etype,
                        "aliases": [],
                        "source_id": source_id,
                        "paragraph_id": paragraph_id,
                        "quote": C.normalize_ws(quote),
                        "evidence": None,
                        "attribution": "author_claim",
                        "conditions": conditions,
                        "basis": spec.get("basis", "in_text_citation"),
                        "attributes": {},
                        "auto": True,
                    }):
                        pass  # entity only: a person mention must not re-pair existing relation endpoints
            # ---- noun-cue entities ----
            for etype, rx in cue_patterns:
                for m in rx.finditer(sent):
                    raw_label = C.normalize_label(m.group(1))
                    label = _clean_auto_label(raw_label, policy, use_boundary=True)
                    if not label or len(label) < 4 or len(label) > 80:
                        continue
                    first = label.split()[0].casefold().strip(".,;:()")
                    if first in stop_words:
                        continue
                    if label[0].islower():
                        continue  # a lower-case phrase is not a named scientific object for a noun cue
                    words_l = [w.casefold().strip(".,;:()") for w in label.split()]
                    if C.label_key(label) in generic_keys:
                        continue
                    if len(words_l) <= 2 and words_l[-1] in generic_keys:
                        # a bare generic head noun ('the model') is not an object, but a
                        # proper name in front of it ('Alpha Model') is: allow only when
                        # the first token is a capitalised non-generic name.
                        allow = policy.get("proper_name_head_allow") or {}
                        first_ok = bool(allow.get("enabled")) and re.match(
                            allow.get("first_token_regex", "^[A-Z]"), label.split()[0]) is not None
                        if not first_ok or words_l[0] in generic_keys or words_l[0] in stop_words:
                            continue
                    quote = _auto_quote(sent, [label], max_quote)
                    _emit_entity({
                        "origin": "auto",
                        "label": label,
                        "type": etype,
                        "aliases": [],
                        "source_id": source_id,
                        "paragraph_id": paragraph_id,
                        "quote": C.normalize_ws(quote),
                        "evidence": None,
                        "attribution": "unknown",
                        "conditions": conditions,
                        "basis": "noun_cue",
                        "attributes": {},
                        "auto": True,
                    })
                    sentence_ents[(etype, C.label_key(label))] = {"label": label, "type": etype}
                    known_mentions.setdefault(source_id, []).append(
                        {"label": label, "type": etype, "surface": label})
            # ---- carry-in: previously seen same-source labels/aliases mentioned in this sentence ----
            for km in known_mentions.get(source_id, []):
                if km["surface"] in {info["label"] for info in sentence_ents.values()}:
                    continue
                if (km["type"], C.label_key(km["surface"])) in sentence_ents:
                    continue
                if _mentions(km["surface"], sent):
                    sentence_ents[(km["type"], C.label_key(km["surface"]))] = {
                        "label": km["surface"], "type": km["type"]}
            # ---- metrics ----
            if any(mn in sent.casefold() for mn in metric_names):
                _metric_entity_and_edge(sent, sentence_ents, source_id, paragraph_id, policy, entities, relations)
                for rec in entities:
                    seen_entities.add((rec.get("source_id"), str(rec.get("paragraph_id")),
                                       rec.get("type"), C.label_key(rec.get("label"))))
            # ---- conclusion sentences ----
            if any(cue.casefold() in sent.casefold() for cue in policy.get("conclusion_cues", [])):
                label = _clean_auto_label(sent, policy, use_boundary=False)
                if len(label) > 8:
                    if len(label) > 160:
                        cut = sent[:160]
                        sp = cut.rfind(" ")
                        if sp > 40:
                            cut = cut[:sp]
                        label = C.normalize_label(cut)
                    if _surface(label, sent):
                        _emit_entity({
                            "origin": "auto",
                            "label": label,
                            "type": "Conclusion",
                            "aliases": [],
                            "source_id": source_id,
                            "paragraph_id": paragraph_id,
                            "quote": sent,
                            "evidence": None,
                            "attribution": "unknown",
                            "conditions": conditions,
                            "basis": "conclusion_cue",
                            "attributes": {},
                            "auto": True,
                        })
                        sentence_ents[("Conclusion", C.label_key(label))] = {"label": label, "type": "Conclusion"}
                        known_mentions.setdefault(source_id, []).append(
                            {"label": label, "type": "Conclusion", "surface": label})
            # ---- relation cues ----
            sent_low = sent.casefold()
            emitted = False
            ent_list = [(pos, info) for (etype, key), info in sentence_ents.items()
                        for pos in [sent_low.find(C.label_key(info["label"]))] if pos >= 0]
            ent_list.sort(key=lambda x: x[0])
            # remove duplicate positions for the same label (acronym + expansion share node type)
            dedup_ent = []
            seen_pos_label = set()
            for pos, info in ent_list:
                k = (pos, C.label_key(info["label"]))
                if k in seen_pos_label:
                    continue
                seen_pos_label.add(k)
                dedup_ent.append((pos, info))
            ent_list = dedup_ent
            for rtype, spec in policy.get("relation_types", {}).items():
                if rtype == "reports_metric":
                    continue  # handled with numeric grounding above
                cue_hit = None
                negated_hit = None
                for cue in spec.get("cues", []):
                    cue_low = cue.casefold()
                    start = 0
                    while True:
                        idx = sent_low.find(cue_low, start)
                        if idx < 0:
                            break
                        if _cue_is_negated(sent_low, idx):
                            if negated_hit is None:
                                negated_hit = (cue, idx)
                        else:
                            cue_hit = (cue, idx)
                            break
                        start = idx + max(1, len(cue_low))
                    if cue_hit:
                        break
                if not cue_hit:
                    if negated_hit is not None and abst_count[source_id] < max_abst:
                        cue, _ = negated_hit
                        _new_abstention(
                            abstentions, "%s cue '%s' negated in: %s" % (rtype, cue, sent[:120]),
                            "negated_relation_cue", source_id=source_id, paragraph_id=paragraph_id,
                            quote=sent, field="relation", offending_value=cue,
                            limit="a negated cue does not assert the positive relation",
                            quote_verified=True, origin="auto")
                        abst_count[source_id] += 1
                    continue
                cue, cidx = cue_hit
                before = [(pos, info) for pos, info in ent_list if pos < cidx]
                after = [(pos, info) for pos, info in ent_list if pos > cidx]
                if not before or not after:
                    # "We evaluate X on Y": the author-action subject follows the cue.
                    # Take the first two grounded entities only when the sentence opens
                    # with an author-action subject and the two are not a bare list.
                    recovered = None
                    if not before and len(after) >= 2:
                        low_head = sent_low[:40]
                        if any(low_head.startswith(pref.casefold())
                               for pref in policy.get("author_subject_prefixes", [])):
                            for i in range(len(after) - 1):
                                a_lab, b_lab = after[i][1]["label"], after[i + 1][1]["label"]
                                between = sent_raw[after[i][0] + len(a_lab):after[i + 1][0]]
                                if C.label_key(a_lab) == C.label_key(b_lab):
                                    continue
                                if frozenset((C.label_key(a_lab), C.label_key(b_lab))) in sentence_alias_pairs:
                                    continue
                                if re.fullmatch(r"\s*(?:,|;|and|or|as well as|&)\s*", between):
                                    continue
                                recovered = (after[i][1], after[i + 1][1])
                                break
                    if recovered is None:
                        if abst_count[source_id] < max_abst:
                            _new_abstention(
                                abstentions, "%s cue '%s' in: %s" % (rtype, cue, sent[:120]),
                                "relation_unresolved_no_endpoint", source_id=source_id, paragraph_id=paragraph_id,
                                quote=sent, field="subject/object", offending_value=cue,
                                limit="both a subject before the cue and an object after the cue must be grounded in the sentence",
                                quote_verified=True, origin="auto")
                            abst_count[source_id] += 1
                        continue
                    before = [(0, recovered[0])]
                    after = [(1, recovered[1])]
                subj = before[-1][1]
                obj = after[0][1]
                if C.label_key(subj["label"]) == C.label_key(obj["label"]):
                    continue
                if frozenset((C.label_key(subj["label"]), C.label_key(obj["label"]))) in sentence_alias_pairs:
                    continue  # an acronym definition is not a relation between the expansion and its acronym
                attribution, attr_basis = C.infer_attribution(sent, policy)
                relations.append({
                    "origin": "auto",
                    "type": rtype,
                    "subject_label": subj["label"],
                    "object_label": obj["label"],
                    "source_id": source_id,
                    "paragraph_id": paragraph_id,
                    "quote": _auto_quote(sent, [subj["label"], obj["label"]], max_quote),
                    "evidence": None,
                    "attribution": attribution,
                    "attribution_basis": attr_basis,
                    "evidence_strength": "indirect" if attribution == "cited_other" else "direct",
                    "direct_evidence": attribution != "cited_other",
                    "conditions": conditions,
                    "basis": "direct_cue:%s" % cue,
                    "auto": True,
                })
                emitted = True
            # ---- not reported / unknown statements ----
            if any(cue.casefold() in sent.casefold() for cue in policy.get("not_reported_cues", [])):
                if abst_count[source_id] < max_abst:
                    _new_abstention(
                        abstentions, sent[:160], "not_reported_in_source", source_id=source_id,
                        paragraph_id=paragraph_id, quote=sent, field="reported_value",
                        offending_value=None, limit="the material explicitly reports no value",
                        quote_verified=True, origin="auto")
                    abst_count[source_id] += 1
            # ---- co-occurrence only: explicitly recorded, never asserted as an edge ----
            if not emitted and len(ent_list) >= 2 and cooc_count[source_id] < max_cooc:
                a = ent_list[0][1]
                b = ent_list[1][1]
                if C.label_key(a["label"]) != C.label_key(b["label"]):
                    _new_abstention(
                        abstentions, "%s ~ %s" % (a["label"], b["label"]),
                        policy.get("cooccurrence_only_reason"), source_id=source_id,
                        paragraph_id=paragraph_id, quote=sent,
                        field="relation", offending_value="co-occurrence only",
                        limit="a relation needs an explicit textual relation cue; co-occurrence is not evidence",
                        quote_verified=True, origin="auto")
                    cooc_count[source_id] += 1
    # fill verified evidence for auto items (their quote is an exact sentence substring)
    for item in entities + relations:
        if item.get("evidence") is None:
            item["evidence"] = {
                "source_id": item.get("source_id"),
                "paragraph_id": str(item.get("paragraph_id")),
                "quote": item.get("quote"),
                "quote_verified": True,
                "match_mode": "auto_exact_sentence_substring",
                "locator_kind": "declared_paragraph_id_not_pdf_page",
            }
    return {"entities": entities, "relations": relations, "alignments": []}
