#!/usr/bin/env python3
"""Deterministic, local W3C RDF 1.1 TriG serialization of the exported graph.

Scope and honesty
-----------------
* Output is a **local, unpublished** nanopublication-shaped dataset: four
  named graphs (``sub:Head``, ``sub:assertion``, ``sub:provenance``,
  ``sub:pubinfo``) using the public nanopublication namespace
  ``http://www.nanopub.org/nschema#`` (np:). Nothing here is registered:
  no DOI, no registry entry, no cryptographic signature and no public release
  is asserted (stated explicitly in ``sub:pubinfo``).
* The nanopublication IRI is derived deterministically from the SHA-256 of
  the canonicalized exported content (same digest used for ``nanopub.json``).
* Byte-stable: no wall-clock time, no random blank nodes, fixed ordering.
* Semantics come only from the already validated/exported records
  (assertions, evidence, sources, relations, dedup). No value is invented:
  a missing metadata field yields no triple plus an explicit
  ``npev:missingMetadataField`` marker; unlocated evidence is never marked as
  supporting the assertion; ``npev:machineProven``/``npev:semanticSupportVerified``
  are always ``false`` (author-attested judgements).
* Standard vocabularies reused only where genuinely applicable:
  np: (nanopublication schema), prov: (W3C PROV-O), dct: (Dublin Core
  Terms), oa: (W3C Web Annotation selectors for exact quote + character
  offsets). Local vocabulary terms live under ``npev:``.
* Literal escaping handles quotes, backslashes, newlines, tabs, other C0
  control characters, DEL and UTF-16 surrogates (as \\uXXXX); all other
  Unicode is written verbatim as UTF-8.

This module contains no RDF parser. ``lint_trig()`` is a small standard-library
tokenizer used by tests; it is a syntax sanity check, not a substitute for a
full TriG parser validation.
"""
from __future__ import annotations

import json
import math
import urllib.parse

NPERM = "http://www.nanopub.org/nschema#"
NP_VOCAB = "urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#"
TOOL_VERSION = "1.1.0"
SKILL_NAME = "nanopublication-evidence"

PREFIXES = [
    ("np", NPERM),
    ("prov", "http://www.w3.org/ns/prov#"),
    ("dct", "http://purl.org/dc/terms/"),
    ("oa", "http://www.w3.org/ns/oa#"),
    ("npev", NP_VOCAB),
]

# Metadata keys copied from the input case only when present and non-empty.
# No default/fabricated values are ever added.
METADATA_DCT = [
    ("title", "dct:title"),
    ("venue", "dct:isPartOf"),
    ("license", "dct:license"),
    ("identifier", "dct:identifier"),
    ("url", "dct:source"),
    ("doi", "dct:identifier"),
]
AUTHOR_MISSING = "authors"


def _enc(value):
    """Percent-encode an arbitrary identifier for safe use in an IRI path."""
    text = "" if value is None else str(value)
    return urllib.parse.quote(text, safe="A-Za-z0-9._~-")


def _slug(value):
    """Sanitize a controlled-vocabulary value into a local term name."""
    out = []
    for ch in str(value):
        if ch.isalnum() or ch in "_.-":
            out.append(ch)
        else:
            out.append("-")
    return "".join(out) or "empty"


def esc_literal(value):
    """Return a double-quoted Turtle/TriG string literal with correct escapes."""
    text = value if isinstance(value, str) else str(value)
    out = ['"']
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif code < 0x20 or code == 0x7F or 0xD800 <= code <= 0xDFFF:
            out.append("\\u%04X" % code)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _valid_iri_body(iri):
    if not iri.startswith("<") or not iri.endswith(">"):
        return False
    body = iri[1:-1]
    if not body:
        return False
    for ch in body:
        code = ord(ch)
        if code <= 0x20 or code == 0x7F:
            return False
        if ch in '<>"{}|\\^`':
            return False
    return True


def _vocab_or_literal(value, allowed, prefix):
    """Controlled value -> npev:IRI when it is in the vocabulary, else literal."""
    if not isinstance(value, str) or not value:
        return None
    if isinstance(allowed, (list, tuple, set)) and value in allowed:
        return f"npev:{prefix}-{_slug(value)}"
    return esc_literal(value)


def _int_literal(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return None


def _bool_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return None


def _float_literal(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    return repr(f)


def _json_literal(obj):
    if obj is None:
        return None
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return esc_literal(text)


def _authors_literals(authors):
    """Return literal author strings copied from input; never invent authors."""
    out = []
    if isinstance(authors, str):
        if authors.strip():
            out.append(authors)
        return out
    if isinstance(authors, list):
        for item in authors:
            if isinstance(item, str) and item.strip():
                out.append(item)
            elif isinstance(item, dict):
                name = item.get("name")
                if isinstance(name, str) and name.strip():
                    out.append(name)
    return out


class _Graph:
    """Collect triples per named graph, preserving deterministic order."""

    def __init__(self):
        self.order = []
        self.by_subject = {}

    def add(self, subject, predicate, obj):
        if obj is None:
            return
        if subject not in self.by_subject:
            self.by_subject[subject] = []
            self.order.append(subject)
        self.by_subject[subject].append((predicate, obj))

    def render(self):
        lines = []
        for subject in self.order:
            triples = self.by_subject[subject]
            lines.append(f"    {subject}")
            for i, (pred, obj) in enumerate(triples):
                sep = " ." if i == len(triples) - 1 else " ;"
                lines.append(f"        {pred} {obj}{sep}")
        return "\n".join(lines)


def build_trig(case_id, sources, assertions, flat_evidence, unresolved, run_status,
               edges, relation_records, dedup_section, vocab, np_id, digest):
    """Build the deterministic TriG text for the local nanopublication graph."""
    if not isinstance(np_id, str) or not np_id.startswith("urn:nanopub:local:"):
        raise ValueError("np_id must be a local urn:nanopub:local: IRI")
    base = np_id + "#"
    this = "this:"

    def res(kind, key):
        return f"<{base}{kind}-{_enc(key)}>"

    def term(prefix, value):
        return f"npev:{prefix}-{_slug(value)}"

    head = _Graph()
    assertion_g = _Graph()
    provenance = _Graph()
    pubinfo = _Graph()

    oa = "http://www.w3.org/ns/oa#"
    dct = "http://purl.org/dc/terms/"
    _ = (oa, dct)

    # --- HEAD graph (standard nanopublication declaration) -----------------
    head.add(this, "a", "np:Nanopublication")
    head.add(this, "np:hasAssertion", "sub:assertion")
    head.add(this, "np:hasProvenance", "sub:provenance")
    head.add(this, "np:hasPublicationInfo", "sub:pubinfo")

    # --- indexes -----------------------------------------------------------
    assertions = assertions if isinstance(assertions, list) else []
    flat_evidence = flat_evidence if isinstance(flat_evidence, list) else []
    relation_records = relation_records if isinstance(relation_records, list) else []
    unresolved = unresolved if isinstance(unresolved, list) else []
    sources = sources if isinstance(sources, list) else []
    dedup_section = dedup_section if isinstance(dedup_section, dict) else {}

    a_by_id = {}
    for a in assertions:
        if isinstance(a, dict) and isinstance(a.get("assertion_id"), str):
            a_by_id.setdefault(a["assertion_id"], a)
    ev_by_id = {}
    for e in flat_evidence:
        if isinstance(e, dict) and isinstance(e.get("evidence_id"), str):
            ev_by_id.setdefault(e["evidence_id"], e)

    # --- ASSERION graph: assertions, qualifiers, confidence, relations, dedup
    v = vocab if isinstance(vocab, dict) else {}
    merge_map = dedup_section.get("merge_map") if isinstance(dedup_section.get("merge_map"), dict) else {}
    merged_members = {}
    for rep, members in merge_map.items():
        if isinstance(members, list):
            for m in members:
                if isinstance(m, str):
                    merged_members.setdefault(m, []).append(rep)
    valid_out_rel = {}
    valid_edges_by_from = {}
    for edge in edges if isinstance(edges, list) else []:
        if not isinstance(edge, dict):
            continue
        if edge.get("type") == "inference_premise":
            valid_edges_by_from.setdefault(edge.get("to"), []).append(edge.get("from"))
    for rec in relation_records:
        if isinstance(rec, dict) and rec.get("status") == "valid" and isinstance(rec.get("from"), str):
            valid_out_rel.setdefault(rec["from"], []).append(rec.get("relation_id"))

    group_by_assertion = {}
    for rec in dedup_section.get("decisions", []) if isinstance(dedup_section.get("decisions"), list) else []:
        if not isinstance(rec, dict):
            continue
        for m in rec.get("member_assertion_ids") or []:
            if isinstance(m, str):
                group_by_assertion.setdefault(m, []).append(rec.get("group_id"))

    for a in assertions:
        if not isinstance(a, dict):
            continue
        aid = a.get("assertion_id")
        if not isinstance(aid, str) or not aid:
            continue
        node = res("assertion", aid)
        assertion_g.add(node, "a", "npev:Assertion")
        assertion_g.add(node, "npev:assertionId", esc_literal(aid))
        for field in ("claim", "subject", "predicate", "object"):
            val = a.get(field)
            if isinstance(val, str):
                assertion_g.add(node, f"npev:{field}", esc_literal(val))
        assertion_g.add(node, "npev:polarity",
                        _vocab_or_literal(a.get("polarity"), v.get("polarities"), "polarity"))
        assertion_g.add(node, "npev:claimType",
                        _vocab_or_literal(a.get("claim_type"), v.get("claim_types"), "claim-type"))
        assertion_g.add(node, "npev:epistemicType",
                        _vocab_or_literal(a.get("epistemic_type"), v.get("epistemic_types"),
                                          "epistemic-type"))
        if isinstance(a.get("outcome"), str):
            assertion_g.add(node, "npev:outcome",
                            term("outcome", a["outcome"]))
        support = a.get("support") if isinstance(a.get("support"), dict) else {}
        assertion_g.add(node, "npev:supportRelation",
                        _vocab_or_literal(support.get("relation"), v.get("support_relations"),
                                          "support"))
        if isinstance(support.get("rationale"), str):
            assertion_g.add(node, "npev:supportRationale", esc_literal(support["rationale"]))
        if support:
            assertion_g.add(node, "npev:supportAuthorAttested", "true")
            assertion_g.add(node, "npev:supportNeedsHumanReview",
                            _bool_literal(bool(support.get("needs_human_review", False))))
        assertion_g.add(node, "npev:keptInExport", "true")

        # confidence node
        conf = a.get("confidence") if isinstance(a.get("confidence"), dict) else None
        if conf:
            cnode = res("assertion", f"{aid}-confidence")
            assertion_g.add(node, "npev:confidence", cnode)
            assertion_g.add(cnode, "a", "npev:Confidence")
            assertion_g.add(cnode, "npev:confidenceLevel",
                            _vocab_or_literal(conf.get("level"), v.get("confidence_levels"),
                                              "confidence"))
            if isinstance(conf.get("rationale"), str):
                assertion_g.add(cnode, "npev:confidenceRationale", esc_literal(conf["rationale"]))
            if isinstance(conf.get("source"), str):
                assertion_g.add(cnode, "npev:confidenceSource", term("confidence-source", conf["source"]))
            basis = conf.get("basis") if isinstance(conf.get("basis"), dict) else {}
            assertion_g.add(cnode, "npev:confidenceDirectness",
                            _vocab_or_literal(basis.get("directness"),
                                              v.get("confidence_directness"), "directness"))
            assertion_g.add(cnode, "npev:confidenceEvidenceStrength",
                            _vocab_or_literal(basis.get("evidence_strength"),
                                              v.get("confidence_evidence_strength"), "strength"))
            assertion_g.add(cnode, "npev:confidenceConsistency",
                            _vocab_or_literal(basis.get("consistency"),
                                              v.get("confidence_consistency"), "consistency"))
            assertion_g.add(cnode, "npev:confidenceScope",
                            _vocab_or_literal(basis.get("scope"),
                                              v.get("confidence_scope"), "scope"))
            assertion_g.add(cnode, "npev:authorAttested", "true")
            assertion_g.add(cnode, "npev:machineProven", "false")
            assertion_g.add(cnode, "npev:honestPartial", _bool_literal(bool(conf.get("honest_partial"))))
            for item in conf.get("defaults_applied") or []:
                if isinstance(item, str):
                    assertion_g.add(cnode, "npev:defaultApplied", esc_literal(item))
            audit = conf.get("audit") if isinstance(conf.get("audit"), dict) else {}
            for finding in audit.get("findings") or []:
                if isinstance(finding, dict) and isinstance(finding.get("code"), str):
                    assertion_g.add(cnode, "npev:auditFinding", esc_literal(finding["code"]))

        # qualifiers
        for qi, q in enumerate(a.get("qualifiers") or [], 1):
            if not isinstance(q, dict):
                continue
            qid = q.get("qualifier_id") if isinstance(q.get("qualifier_id"), str) else f"{aid}_q{qi}"
            qnode = res("qualifier", qid)
            assertion_g.add(node, "npev:hasQualifier", qnode)
            assertion_g.add(qnode, "a", "npev:Qualifier")
            assertion_g.add(qnode, "npev:qualifierId", esc_literal(qid))
            assertion_g.add(qnode, "npev:qualifierFor", node)
            assertion_g.add(qnode, "npev:qualifierKind",
                            _vocab_or_literal(q.get("kind"), v.get("qualifier_kinds"),
                                              "qualifier-kind"))
            if isinstance(q.get("text"), str):
                assertion_g.add(qnode, "npev:qualifierText", esc_literal(q["text"]))
            assertion_g.add(qnode, "npev:bindingStatus",
                            _vocab_or_literal(q.get("status"), v.get("binding_statuses"), "binding"))
            if isinstance(q.get("quote"), str):
                assertion_g.add(qnode, "npev:quote", esc_literal(q["quote"]))
            if q.get("status") == "located":
                if isinstance(q.get("locator"), str):
                    assertion_g.add(qnode, "npev:locator", esc_literal(q["locator"]))
                assertion_g.add(qnode, "npev:start", _int_literal(q.get("start")))
                assertion_g.add(qnode, "npev:end", _int_literal(q.get("end")))
                if isinstance(q.get("source_id"), str):
                    assertion_g.add(qnode, "npev:sourceId", esc_literal(q["source_id"]))
                if isinstance(q.get("version"), str):
                    assertion_g.add(qnode, "npev:sourceVersion", esc_literal(q["version"]))

        # evidence links (nodes live in the provenance graph)
        for e in a.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            eid = e.get("evidence_id")
            if isinstance(eid, str) and eid:
                assertion_g.add(node, "npev:hasEvidence", res("evidence", eid))

        # inference premises (only link to assertions that exist)
        for p in a.get("premises") or []:
            if isinstance(p, str) and p in a_by_id:
                assertion_g.add(node, "npev:hasPremise", res("assertion", p))
        for p in valid_edges_by_from.get(aid, []):
            if isinstance(p, str) and p in a_by_id:
                assertion_g.add(node, "npev:inferencePremise", res("assertion", p))

        # dedup links: never delete; keep merge mapping visible
        if aid in merged_members:
            for rep in sorted(set(merged_members[aid])):
                if rep in a_by_id:
                    assertion_g.add(node, "npev:mergedInto", res("assertion", rep))
        if aid in merge_map and isinstance(merge_map[aid], list):
            for member in sorted(m for m in merge_map[aid] if isinstance(m, str)):
                if member in a_by_id:
                    assertion_g.add(node, "npev:mergedMember", res("assertion", member))
        for gid in sorted(set(g for g in group_by_assertion.get(aid, []) if isinstance(g, str))):
            assertion_g.add(node, "npev:dedupDecision", res("dedup-decision", gid))
        for rid in valid_out_rel.get(aid, []):
            if isinstance(rid, str):
                assertion_g.add(node, "npev:validOutgoingRelation", res("relation", rid))

    # --- ASSERTION graph: relation records (valid and rejected, honestly) ---
    for rec in relation_records:
        if not isinstance(rec, dict):
            continue
        rid = rec.get("relation_id")
        if not isinstance(rid, str) or not rid:
            continue
        rnode = res("relation", rid)
        assertion_g.add(rnode, "a", "npev:AssertionRelation")
        assertion_g.add(rnode, "npev:relationId", esc_literal(rid))
        assertion_g.add(rnode, "npev:relationType",
                        _vocab_or_literal(rec.get("type"), v.get("assertion_relation_types"),
                                          "relation"))
        frm = rec.get("from")
        to = rec.get("to")
        if isinstance(frm, str) and frm in a_by_id:
            assertion_g.add(rnode, "npev:fromAssertion", res("assertion", frm))
        if isinstance(to, str) and to in a_by_id:
            assertion_g.add(rnode, "npev:toAssertion", res("assertion", to))
        if isinstance(rec.get("rationale"), str):
            assertion_g.add(rnode, "npev:relationRationale", esc_literal(rec["rationale"]))
        if isinstance(rec.get("direction_semantics"), str):
            assertion_g.add(rnode, "npev:directionSemantics",
                            esc_literal(rec["direction_semantics"]))
        if isinstance(rec.get("status"), str):
            assertion_g.add(rnode, "npev:relationStatus", term("relation-status", rec["status"]))
        for eid in rec.get("evidence_ids") or []:
            if isinstance(eid, str) and eid in ev_by_id:
                assertion_g.add(rnode, "npev:citesEvidence", res("evidence", eid))
        dcheck = rec.get("direction_check") if isinstance(rec.get("direction_check"), dict) else {}
        if isinstance(dcheck.get("status"), str):
            assertion_g.add(rnode, "npev:directionCheckStatus", esc_literal(dcheck["status"]))
        assertion_g.add(rnode, "npev:authorAttested", "true")
        assertion_g.add(rnode, "npev:machineProven", "false")
        for issue in rec.get("issues") or []:
            if isinstance(issue, dict) and isinstance(issue.get("code"), str):
                assertion_g.add(rnode, "npev:issueCode", esc_literal(issue["code"]))

    # --- ASSERTION graph: dedup decisions and hint-only candidate clusters ---
    for rec in dedup_section.get("decisions", []) if isinstance(dedup_section.get("decisions"), list) else []:
        if not isinstance(rec, dict):
            continue
        gid = rec.get("group_id")
        if not isinstance(gid, str) or not gid:
            continue
        dnode = res("dedup-decision", gid)
        assertion_g.add(dnode, "a", "npev:DedupDecision")
        assertion_g.add(dnode, "npev:groupId", esc_literal(gid))
        assertion_g.add(dnode, "npev:dedupDecision",
                        _vocab_or_literal(rec.get("decision"), v.get("dedup_decisions"),
                                          "dedup-decision"))
        if isinstance(rec.get("status"), str):
            assertion_g.add(dnode, "npev:decisionStatus", term("decision-status", rec["status"]))
        rep = rec.get("representative_assertion_id")
        if isinstance(rep, str) and rep in a_by_id:
            assertion_g.add(dnode, "npev:representativeAssertion", res("assertion", rep))
        for m in rec.get("member_assertion_ids") or []:
            if isinstance(m, str) and m in a_by_id:
                assertion_g.add(dnode, "npev:memberAssertion", res("assertion", m))
        if isinstance(rec.get("rationale"), str):
            assertion_g.add(dnode, "npev:rationale", esc_literal(rec["rationale"]))
        for eid in rec.get("evidence_ids") or []:
            if isinstance(eid, str) and eid in ev_by_id:
                assertion_g.add(dnode, "npev:citesEvidence", res("evidence", eid))
        assertion_g.add(dnode, "npev:authorAttested", "true")
        assertion_g.add(dnode, "npev:machineProven", "false")
        for issue in rec.get("issues") or []:
            if isinstance(issue, dict) and isinstance(issue.get("code"), str):
                assertion_g.add(dnode, "npev:issueCode", esc_literal(issue["code"]))

    for cluster in dedup_section.get("candidate_clusters", []) if isinstance(dedup_section.get("candidate_clusters"), list) else []:
        if not isinstance(cluster, dict):
            continue
        cid = cluster.get("cluster_id")
        if not isinstance(cid, str) or not cid:
            continue
        cnode = res("dedup-cluster", cid)
        assertion_g.add(cnode, "a", "npev:DedupCandidateCluster")
        assertion_g.add(cnode, "npev:clusterId", esc_literal(cid))
        for m in cluster.get("member_assertion_ids") or []:
            if isinstance(m, str) and m in a_by_id:
                assertion_g.add(cnode, "npev:memberAssertion", res("assertion", m))
        assertion_g.add(cnode, "npev:candidateOnly",
                        _bool_literal(bool(cluster.get("candidate_only"))))
        assertion_g.add(cnode, "npev:autoMergeApplied",
                        _bool_literal(bool(cluster.get("auto_merge_applied"))))
        assertion_g.add(cnode, "npev:requiresAgentReview",
                        _bool_literal(bool(cluster.get("requires_agent_review"))))
        if isinstance(cluster.get("review_status"), str):
            assertion_g.add(cnode, "npev:reviewStatus", esc_literal(cluster["review_status"]))
        assertion_g.add(cnode, "npev:maxLexicalSimilarity",
                        _float_literal(cluster.get("max_lexical_similarity")))
        signals = cluster.get("signals") if isinstance(cluster.get("signals"), dict) else {}
        for sig in sorted((signals.get("positive") or {}).keys()) if isinstance(signals.get("positive"), dict) else []:
            assertion_g.add(cnode, "npev:positiveSignal", esc_literal(sig))
        for sig in sorted((signals.get("caution") or {}).keys()) if isinstance(signals.get("caution"), dict) else []:
            assertion_g.add(cnode, "npev:cautionSignal", esc_literal(sig))

    # --- PROVENANCE graph: source versions (metadata copied, never invented) ---
    source_node_by_key = {}
    for s in sources:
        if not isinstance(s, dict):
            continue
        sid = s.get("source_id")
        ver = s.get("version")
        key = (sid, ver)
        snode = res("source", f"{_enc(sid)}/{_enc(ver)}")
        source_node_by_key[key] = snode
        provenance.add(snode, "a", "npev:SourceVersion")
        provenance.add(snode, "a", "prov:Entity")
        if sid is not None:
            provenance.add(snode, "npev:sourceId", esc_literal(str(sid)))
        if ver is not None:
            provenance.add(snode, "npev:sourceVersion", esc_literal(str(ver)))
        ing = s.get("ingestion") if isinstance(s.get("ingestion"), dict) else {}
        if isinstance(ing.get("status"), str):
            provenance.add(snode, "npev:ingestionStatus", esc_literal(ing["status"]))
        blocks = s.get("blocks") if isinstance(s.get("blocks"), list) else []
        provenance.add(snode, "npev:blockCount", _int_literal(len(blocks)))
        for blk in blocks:
            if isinstance(blk, dict) and isinstance(blk.get("locator"), str):
                provenance.add(snode, "npev:blockLocator", esc_literal(blk["locator"]))
        if isinstance(s.get("metadata_verification"), str):
            provenance.add(snode, "npev:metadataVerification",
                           esc_literal(s["metadata_verification"]))
        md = s.get("metadata") if isinstance(s.get("metadata"), dict) else {}
        for key_name, pred in METADATA_DCT:
            val = md.get(key_name)
            if key_name == "doi" and isinstance(val, str) and val.strip():
                provenance.add(snode, "dct:identifier", esc_literal(val.strip()))
            elif isinstance(val, str) and val.strip():
                provenance.add(snode, pred, esc_literal(val.strip()))
            elif isinstance(val, int) and not isinstance(val, bool):
                provenance.add(snode, pred, esc_literal(str(val)))
        for author in _authors_literals(md.get(AUTHOR_MISSING)):
            provenance.add(snode, "dct:creator", esc_literal(author))
        year = md.get("year")
        if isinstance(year, bool):
            year = None
        if isinstance(year, (int, str)) and str(year).strip():
            provenance.add(snode, "dct:date", esc_literal(str(year).strip()))
        for missing in s.get("missing_metadata_fields") or []:
            if isinstance(missing, str):
                provenance.add(snode, "npev:missingMetadataField", esc_literal(missing))

    # --- PROVENANCE graph: evidence nodes with verbatim quote + OA selectors ---
    for e in flat_evidence:
        if not isinstance(e, dict):
            continue
        eid = e.get("evidence_id")
        if not isinstance(eid, str) or not eid:
            continue
        enode = res("evidence", eid)
        provenance.add(enode, "a", "npev:Evidence")
        provenance.add(enode, "npev:evidenceId", esc_literal(eid))
        aid = e.get("assertion_id")
        if isinstance(aid, str) and aid:
            provenance.add(enode, "npev:assertionId", esc_literal(aid))
            if aid in a_by_id:
                provenance.add(enode, "npev:evidenceFor", res("assertion", aid))
        provenance.add(enode, "npev:role",
                       _vocab_or_literal(e.get("role"), v.get("evidence_roles"), "role"))
        status = e.get("status")
        provenance.add(enode, "npev:bindingStatus",
                       _vocab_or_literal(status, v.get("binding_statuses"), "binding"))
        if isinstance(e.get("quote"), str):
            provenance.add(enode, "npev:quote", esc_literal(e["quote"]))
        if isinstance(e.get("source_id"), str):
            provenance.add(enode, "npev:sourceId", esc_literal(e["source_id"]))
        if isinstance(e.get("version"), str):
            provenance.add(enode, "npev:sourceVersion", esc_literal(e["version"]))
        snode = source_node_by_key.get((e.get("source_id"), e.get("version")))
        if snode:
            provenance.add(enode, "npev:source", snode)
        if isinstance(e.get("note"), str) and e["note"].strip():
            provenance.add(enode, "npev:note", esc_literal(e["note"]))
        provenance.add(enode, "npev:semanticSupportVerified", "false")

        if status == "located":
            if isinstance(e.get("locator"), str):
                provenance.add(enode, "npev:locator", esc_literal(e["locator"]))
            provenance.add(enode, "npev:start", _int_literal(e.get("start")))
            provenance.add(enode, "npev:end", _int_literal(e.get("end")))
            tgt = f"<{base}evidence-{_enc(eid)}-target>"
            provenance.add(enode, "oa:hasTarget", tgt)
            provenance.add(tgt, "a", "oa:SpecificResource")
            if snode:
                provenance.add(tgt, "oa:hasSource", snode)
            qsel = f"<{base}evidence-{_enc(eid)}-quote>"
            provenance.add(tgt, "oa:hasSelector", qsel)
            provenance.add(qsel, "a", "oa:TextQuoteSelector")
            if isinstance(e.get("quote"), str):
                provenance.add(qsel, "oa:exact", esc_literal(e["quote"]))
            if isinstance(e.get("start"), int) and not isinstance(e.get("start"), bool) \
                    and isinstance(e.get("end"), int) and not isinstance(e.get("end"), bool):
                psel = f"<{base}evidence-{_enc(eid)}-position>"
                provenance.add(tgt, "oa:hasSelector", psel)
                provenance.add(psel, "a", "oa:TextPositionSelector")
                provenance.add(psel, "oa:start", str(e["start"]))
                provenance.add(psel, "oa:end", str(e["end"]))
        else:
            if isinstance(e.get("locator_hint"), str):
                provenance.add(enode, "npev:locatorHint", esc_literal(e["locator_hint"]))
            if isinstance(e.get("diagnostics"), dict):
                provenance.add(enode, "npev:diagnostics", _json_literal(e["diagnostics"]))

    # --- PROVENANCE graph: generator, run status, unresolved items ---
    generator = f"<{base}generator>"
    provenance.add(generator, "a", "prov:SoftwareAgent")
    provenance.add(generator, "a", "npev:Generator")
    provenance.add(generator, "npev:skillName", esc_literal(SKILL_NAME))
    provenance.add(generator, "npev:skillVersion", esc_literal(TOOL_VERSION))
    provenance.add(generator, "npev:tool", esc_literal("scripts/review_export.py"))
    provenance.add(this, "prov:wasGeneratedBy", generator)
    if isinstance(case_id, str):
        provenance.add(this, "npev:caseId", esc_literal(case_id))
    if isinstance(run_status, str):
        provenance.add(this, "npev:runStatus", term("run-status", run_status))
    for idx, u in enumerate(unresolved, 1):
        if not isinstance(u, dict):
            continue
        uid = u.get("unresolved_id") if isinstance(u.get("unresolved_id"), str) else f"u{idx:02d}"
        unode = res("unresolved", uid)
        provenance.add(unode, "a", "npev:UnresolvedItem")
        provenance.add(unode, "npev:unresolvedId", esc_literal(uid))
        if isinstance(u.get("issue"), str):
            provenance.add(unode, "npev:issue", esc_literal(u["issue"]))
        if isinstance(u.get("needed"), str):
            provenance.add(unode, "npev:needed", esc_literal(u["needed"]))
        for aid in u.get("assertion_ids") or []:
            if isinstance(aid, str) and aid in a_by_id:
                provenance.add(unode, "npev:assertion", res("assertion", aid))

    # --- PUBINFO graph: honest local/unpublished status ---
    pubinfo.add(this, "npev:publicationState", "npev:publication-state-local-unpublished")
    pubinfo.add(this, "npev:publiclyRegistered", "false")
    pubinfo.add(this, "npev:signed", "false")
    pubinfo.add(this, "npev:registrationClaim",
                esc_literal("none: local unpublished draft; no DOI, registry publication, "
                            "signature or public release is asserted"))
    pubinfo.add(this, "npev:contentDigest", esc_literal(f"sha256:{digest}"))
    pubinfo.add(this, "npev:schemaVersion", esc_literal(TOOL_VERSION))
    pubinfo.add(this, "prov:wasGeneratedBy", generator)
    if isinstance(case_id, str):
        pubinfo.add(this, "npev:caseId", esc_literal(case_id))
    if isinstance(run_status, str):
        pubinfo.add(this, "npev:runStatus", term("run-status", run_status))

    # --- render -------------------------------------------------------------
    lines = [
        "# Local unpublished nanopublication-shaped TriG (W3C RDF 1.1 TriG).",
        f"# Deterministic serialization by nanopublication-evidence {TOOL_VERSION} (review_export.py).",
        "# NOT registered/published: no DOI, registry entry, signature or public release is asserted.",
        f"# Local IRI base: {np_id}",
    ]
    for prefix, iri in PREFIXES:
        lines.append(f"@prefix {prefix}: <{iri}> .")
    lines.append(f"@prefix this: <{np_id}> .")
    lines.append(f"@prefix sub: <{base}> .")
    lines.append("")
    blocks = [
        ("sub:Head", head),
        ("sub:assertion", assertion_g),
        ("sub:provenance", provenance),
        ("sub:pubinfo", pubinfo),
    ]
    for name, graph in blocks:
        lines.append(f"{name} {{")
        rendered = graph.render()
        if rendered:
            lines.append(rendered)
        lines.append("}")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------
# Standard-library TriG syntax lint (NOT a substitute for an RDF parser)
# ---------------------------------------------------------------------------

_HEX = set("0123456789abcdefABCDEF")
_ALLOWED_ESCAPES = set('tbnrf"\'\\')
_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")
_LOCAL_EXTRA = set("~%!$&'()*+,;=/:@#?")


def _check_prefixed_name(token, declared, problems, line_no):
    if token.startswith("<") or token in ("a", "true", "false"):
        return
    if ":" not in token:
        # numeric literal?
        if any(ch.isdigit() for ch in token) and all(ch.isdigit() or ch in ".eE+-" for ch in token):
            return
        problems.append(f"line {line_no}: unexpected bare token {token!r}")
        return
    prefix, local = token.split(":", 1)
    if prefix not in declared:
        problems.append(f"line {line_no}: undeclared prefix {prefix!r} in {token!r}")
    if prefix == "" and local == "":
        problems.append(f"line {line_no}: empty token")
    # local names in this file must not contain raw whitespace/control chars
    for ch in local:
        if ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in '<>"{}|\\^`':
            problems.append(f"line {line_no}: illegal character in local name {token!r}")


def lint_trig(text):
    """Tokenize and sanity-check TriG structure using only the standard library."""
    problems = []
    if not isinstance(text, str) or not text:
        return ["empty TriG text"]
    declared = set()
    i = 0
    n = len(text)
    depth = 0
    graph_names = {}
    statement_tokens = 0
    current_graph = None
    line_no = 1

    def read_prefixed_or_name():
        nonlocal i
        start = i
        while i < n and (text[i].isalnum() or text[i] in "_:-." or text[i] in _LOCAL_EXTRA or ord(text[i]) > 127):
            i += 1
        return text[start:i]

    while i < n:
        ch = text[i]
        if ch == "\n":
            line_no += 1
            i += 1
            continue
        if ch in " \t\r":
            i += 1
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "<":
            start = i
            i += 1
            while i < n and text[i] != ">":
                if text[i] in "\n\r":
                    problems.append(f"line {line_no}: newline inside IRI")
                    break
                if ord(text[i]) <= 0x20 or text[i] in '<"{}|\\^`':
                    problems.append(f"line {line_no}: illegal character in IRI")
                    break
                i += 1
            if i >= n or text[i] != ">":
                problems.append(f"line {line_no}: unterminated IRI")
                break
            i += 1
            if depth == 1:
                statement_tokens += 1
                if statement_tokens > 3:
                    problems.append(f"line {line_no}: too many terms before statement end")
            continue
        if ch == '"':
            i += 1
            closed = False
            while i < n:
                c = text[i]
                if c == "\\":
                    if i + 1 >= n:
                        problems.append(f"line {line_no}: dangling escape")
                        break
                    nxt = text[i + 1]
                    if nxt == "u":
                        esc = text[i + 2:i + 6]
                        if len(esc) != 4 or not all(e in _HEX for e in esc):
                            problems.append(f"line {line_no}: bad \\u escape")
                        i += 6
                        continue
                    if nxt == "U":
                        esc = text[i + 2:i + 10]
                        if len(esc) != 8 or not all(e in _HEX for e in esc):
                            problems.append(f"line {line_no}: bad \\U escape")
                        i += 10
                        continue
                    if nxt not in _ALLOWED_ESCAPES:
                        problems.append(f"line {line_no}: bad escape \\{nxt}")
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    closed = True
                    break
                if c == "\n" or c == "\r":
                    problems.append(f"line {line_no}: raw newline inside string literal")
                    break
                if ord(c) < 0x20 or ord(c) == 0x7F:
                    problems.append(f"line {line_no}: raw control character inside string literal")
                    break
                i += 1
            if not closed:
                problems.append(f"line {line_no}: unterminated string literal")
                break
            if depth == 1:
                statement_tokens += 1
                if statement_tokens > 3:
                    problems.append(f"line {line_no}: too many terms before statement end")
            continue
        if ch == "@":
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] in "_-"):
                i += 1
            word = text[start:i]
            if word != "@prefix":
                problems.append(f"line {line_no}: unknown directive {word!r}")
                break
            while i < n and text[i] in " \t":
                i += 1
            if i >= n or not text[i].isalpha():
                problems.append(f"line {line_no}: @prefix missing prefix name")
                break
            pstart = i
            while i < n and (text[i].isalnum() or text[i] in "_-"):
                i += 1
            pname = text[pstart:i]
            if i >= n or text[i] != ":":
                problems.append(f"line {line_no}: @prefix missing colon")
                break
            i += 1
            while i < n and text[i] in " \t":
                i += 1
            if i >= n or text[i] != "<":
                problems.append(f"line {line_no}: @prefix missing IRI")
                break
            start_iri = i
            i += 1
            while i < n and text[i] != ">":
                i += 1
            if i >= n:
                problems.append(f"line {line_no}: unterminated @prefix IRI")
                break
            iri = text[start_iri:i + 1]
            if not _valid_iri_body(iri):
                problems.append(f"line {line_no}: invalid @prefix IRI {iri!r}")
            i += 1
            while i < n and text[i] in " \t":
                i += 1
            if i >= n or text[i] != ".":
                problems.append(f"line {line_no}: @prefix not terminated by '.'")
                break
            i += 1
            declared.add(pname)
            continue
        if ch == "{":
            if depth != 0:
                problems.append(f"line {line_no}: nested graph block")
            # preceding token should be the graph name
            depth += 1
            i += 1
            graph_names[current_graph] = graph_names.get(current_graph, 0) + 1
            statement_tokens = 0
            continue
        if ch == "}":
            if depth != 1:
                problems.append(f"line {line_no}: unbalanced '}}'")
            depth -= 1
            i += 1
            current_graph = None
            continue
        if ch == ".":
            if depth == 1:
                if statement_tokens != 3:
                    problems.append(f"line {line_no}: statement has {statement_tokens} terms (expected subject predicate object)")
                statement_tokens = 0
            elif depth != 0:
                problems.append(f"line {line_no}: '.' outside graph")
            i += 1
            continue
        if ch == ";":
            if depth == 1:
                if statement_tokens != 3:
                    problems.append(f"line {line_no}: ';' predicate-object list has {statement_tokens} terms")
                statement_tokens = 1
            else:
                problems.append(f"line {line_no}: ';' outside graph")
            i += 1
            continue
        if ch == ",":
            if depth == 1:
                if statement_tokens != 3:
                    problems.append(f"line {line_no}: ',' outside object list")
                statement_tokens = 2
            else:
                problems.append(f"line {line_no}: ',' outside graph")
            i += 1
            continue
        # name / number
        token = read_prefixed_or_name()
        if not token:
            problems.append(f"line {line_no}: unexpected character {ch!r}")
            i += 1
            continue
        if depth == 0:
            # graph name before '{'
            j = i
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] == "{":
                current_graph = token
                _check_prefixed_name(token, declared, problems, line_no)
            else:
                problems.append(f"line {line_no}: unexpected token outside graph: {token!r}")
            continue
        statement_tokens += 1
        _check_prefixed_name(token, declared, problems, line_no)
        if statement_tokens > 3:
            problems.append(f"line {line_no}: too many terms before statement end")

    if depth != 0:
        problems.append("unbalanced graph braces: unclosed graph block")
    expected_graphs = {"sub:Head", "sub:assertion", "sub:provenance", "sub:pubinfo"}
    got_graphs = {g for g in graph_names if g}
    for missing in sorted(expected_graphs - got_graphs):
        problems.append(f"missing named graph {missing}")
    for extra in sorted(got_graphs - expected_graphs):
        problems.append(f"unexpected named graph {extra}")
    for prefix in ("np", "prov", "dct", "oa", "npev", "this", "sub"):
        if prefix not in declared:
            problems.append(f"missing @prefix {prefix}:")
    return problems
