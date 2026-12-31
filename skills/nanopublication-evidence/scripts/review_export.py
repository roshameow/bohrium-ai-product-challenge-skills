#!/usr/bin/env python3
"""Validate an Agent-authored assertion draft, bind evidence deterministically,
and export machine-readable records.

Division of labour (deliberate):
  * The reading Agent proposes atomic assertions, qualifiers, relation direction,
    semantic-support judgements, confidence levels/bases, assertion-to-assertion
    relations and dedup/merge decisions after reading the original text.
  * This script never infers semantics from keywords and never decides whether a
    quote entails a claim. It deterministically checks structure, controlled
    vocabularies, exact version-scoped quotation location, qualifier location,
    inference premise links, confidence defaults/audit diagnostics, relation
    endpoints/self-loops/evidence location and dedup decision integrity.
  * `located` means only that the exact quote occurs uniquely in the requested
    source version at a known block and offset. Semantic support, confidence and
    relation direction are recorded separately as author-attested judgements.
  * Dedup candidates are deterministic lexical/structural hints only; the script
    never auto-merges and never deletes assertions.

Usage:
  python3 -B scripts/review_export.py --case-index work/case_index.json \
      --draft work/assertions.json --out /app/output
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(PKG_ROOT))
from bind import bind  # noqa: E402
import rdf_trig  # noqa: E402

TOOL_VERSION = "1.1.0"
SCHEMA_VERSION = "1.1.0"
SKILL_NAME = "nanopublication-evidence"
RESERVED_RESULT_KEYS = {
    "case_id", "status", "run_status", "summary", "schema_version", "synthetic",
    "scope_note", "sources", "assertions", "evidence", "edges", "unresolved",
    "warnings", "issues", "review_flags", "contract", "nanopublication",
    "provenance", "contract_values", "assertion_relations", "dedup",
    "confidence_summary", "relation_summary",
}

DEDUP_STOPWORDS = {
    "the", "a", "an", "of", "in", "at", "to", "and", "or", "was", "were", "is",
    "are", "be", "been", "being", "by", "with", "for", "on", "that", "this",
    "these", "those", "than", "as", "from", "it", "its", "their", "we", "our",
    "has", "have", "had", "which", "who", "while", "but", "not", "no",
}



def numeric_evidence(text):
    """Return surface forms with signs/exponents; do not fold a decimal comma to an integer."""
    import re
    text = text.replace('−','-')
    return set(re.findall(r'(?<![0-9.])[-+]?(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:[.,][0-9]+)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?',text))


def numeric_key(token):
    import re
    token = token.lower().lstrip('+')
    if re.fullmatch(r'-?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:e[+-]?\d+)?',token):
        return token.replace(',','')
    return token


def load_vocab():
    return json.loads((PKG_ROOT / "vocab" / "controlled_vocab.json").read_text(encoding="utf-8"))


def contract_required_keys(contract):
    if contract is None:
        return [], "no_output_contract_in_input"
    if isinstance(contract, list):
        return [str(k) for k in contract], "list"
    if isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            return [str(k) for k in contract["required"]], "dict.required"
        fields = contract.get("fields")
        if isinstance(fields, list):
            return [str(k) for k in fields], "dict.fields"
        if isinstance(fields, dict):
            return [str(k) for k in fields.keys()], "dict.fields_map"
        props = contract.get("properties")
        if isinstance(props, dict):
            if isinstance(contract.get("required"), list):
                return [str(k) for k in contract["required"]], "dict.required"
            return [str(k) for k in props.keys()], "dict.properties"
        return [], "dict_unknown_shape"
    if isinstance(contract, str):
        return [x.strip() for x in contract.split(",") if x.strip()], "comma_string"
    return [], f"unsupported_type:{type(contract).__name__}"


def diagnose_binding(sources, ref, status):
    """Collect non-authoritative hints about why a bind failed."""
    if status == "located":
        return None
    quote = ref.get("quote")
    if not isinstance(quote, str) or not quote:
        return None
    same_other_locators = []
    other_versions = []
    for doc in sources:
        if doc.get("source_id") != ref.get("source_id"):
            continue
        for blk in doc.get("blocks", []):
            text = blk.get("text", "")
            if quote in text:
                loc = blk.get("locator")
                if doc.get("version") == ref.get("version"):
                    if loc != ref.get("locator") or "locator" not in ref:
                        same_other_locators.append(loc)
                else:
                    other_versions.append({"version": doc.get("version"), "locator": loc})
    hints = {}
    if same_other_locators:
        hints["same_version_locations"] = sorted(set(same_other_locators))
    if other_versions:
        hints["quote_present_in_other_versions_not_accepted"] = other_versions[:10]
    return hints or None


def bind_ref(sources, ref, vocab):
    """Call the untouched bind contract and normalize its result."""
    allowed = {"source_id", "version", "quote", "locator"}
    result = bind(sources, {k: v for k, v in ref.items() if k in allowed and v is not None})
    status = result.get("status")
    if status not in vocab["binding_statuses"]:
        status = "unknown"
    out = {
        "source_id": ref.get("source_id"),
        "version": ref.get("version"),
        "quote": ref.get("quote"),
        "locator_hint": ref.get("locator"),
        "status": status,
        "semantic_support_verified_by_script": False,
    }
    if status == "located":
        out.update({
            "locator": result.get("locator"),
            "start": result.get("start"),
            "end": result.get("end"),
        })
    hints = diagnose_binding(sources, ref, status)
    if hints:
        out["diagnostics"] = hints
    return out


def _is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def _norm_key(value):
    return re.sub(r"\s+", " ", (value if isinstance(value, str) else "").strip().lower())


def _tokens(text):
    raw = re.findall(r"[^\W_]+", (text or "").lower(), flags=re.UNICODE)
    out = []
    for tok in raw:
        if tok in DEDUP_STOPWORDS:
            continue
        if re.search(r"[\u4e00-\u9fff]", tok):
            out.extend(list(tok))
        else:
            out.append(tok)
    return out


def _qualifier_signature(assertion):
    """Controlled, normalized qualifier map used only for structural checks."""
    sig = {}
    for q in assertion.get("qualifiers") or []:
        if not isinstance(q, dict):
            continue
        if q.get("status") not in (None, "located"):
            continue
        kind = q.get("kind", "other")
        text = _norm_key(q.get("text") if isinstance(q.get("text"), str) else q.get("quote"))
        sig.setdefault(str(kind), set()).add(text)
    return {k: sorted(v) for k, v in sorted(sig.items())}


# ---------------------------------------------------------------------------
# Confidence
# ---------------------------------------------------------------------------

def _confidence_directness_for(epistemic_type):
    if epistemic_type == "direct_report":
        return "direct_report"
    if epistemic_type == "inference":
        return "inference"
    return "unresolved"


def validate_confidence(a, rec, vocab, issues, warnings, review_flags):
    """Validate author confidence; never crash on missing fields, default conservatively."""
    aid = rec["assertion_id"]
    ep = rec["epistemic_type"]
    default_directness = _confidence_directness_for(ep)
    default_level = "unresolved" if ep == "unresolved" else "low"
    defaults = {
        "directness": default_directness,
        "evidence_strength": "not_located_or_not_assessed",
        "consistency": "not_assessable",
        "scope": "not_bounded_or_not_assessed",
    }
    defaults_applied = []

    def warn(code, message):
        issues.append({"severity": "warning", "code": code, "assertion_id": aid,
                       "message": message})
        review_flags.append({"code": code, "assertion_id": aid,
                             "message": message, "authoritative": False})

    conf_in = a.get("confidence")
    if not isinstance(conf_in, dict):
        level = default_level
        rationale = ("DEFAULT CONSERVATIVE: confidence block missing or not an object; "
                     f"level defaulted to {level!r}, basis defaulted, marked for human review.")
        basis = dict(defaults)
        defaults_applied.append("confidence_block_missing")
        conf_in = {}
        warn("confidence_missing_default_applied",
             "confidence missing/invalid; conservative default applied with honest partial diagnostic.")
    else:
        raw_level = conf_in.get("level")
        if _is_nonempty_str(raw_level) and raw_level.strip() in vocab["confidence_levels"]:
            level = raw_level.strip()
        elif raw_level is None or (isinstance(raw_level, str) and not raw_level.strip()):
            level = default_level
            defaults_applied.append("level_missing")
            warn("confidence_level_default_applied",
                 f"confidence.level missing; conservative default {level!r} applied.")
        else:
            level = default_level
            defaults_applied.append("level_invalid")
            warn("confidence_level_invalid_default_applied",
                 f"confidence.level {raw_level!r} not in controlled vocabulary; "
                 f"conservative default {level!r} applied.")

        raw_rat = conf_in.get("rationale")
        if _is_nonempty_str(raw_rat):
            rationale = raw_rat.strip()
        else:
            rationale = ("DEFAULT CONSERVATIVE: confidence rationale missing; "
                         f"level {level!r} kept but marked for human review.")
            defaults_applied.append("rationale_missing")
            warn("confidence_rationale_missing_default_applied",
                 "confidence.rationale missing; conservative placeholder recorded for honest partial export.")

        basis_in = conf_in.get("basis")
        if not isinstance(basis_in, dict):
            basis_in = {}
            defaults_applied.append("basis_missing")
            warn("confidence_basis_missing_default_applied",
                 "confidence.basis missing/not an object; conservative defaults applied.")

        basis = {}
        mapping = (
            ("directness", "confidence_directness", "defaulted"),
            ("evidence_strength", "confidence_evidence_strength", "defaulted"),
            ("consistency", "confidence_consistency", "defaulted"),
            ("scope", "confidence_scope", "defaulted"),
        )
        for bkey, vocab_key, _ in mapping:
            raw = basis_in.get(bkey)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                basis[bkey] = defaults[bkey]
                defaults_applied.append(f"{bkey}_missing")
                warn(f"confidence_{bkey}_defaulted",
                     f"confidence.basis.{bkey} missing; conservative default {defaults[bkey]!r} applied.")
            elif isinstance(raw, str) and raw.strip() in vocab.get(vocab_key, []):
                basis[bkey] = raw.strip()
            else:
                basis[bkey] = defaults[bkey]
                defaults_applied.append(f"{bkey}_invalid")
                issues.append({
                    "severity": "error", "code": f"invalid_confidence_{bkey}",
                    "assertion_id": aid,
                    "message": f"confidence.basis.{bkey} must be one of {vocab.get(vocab_key, [])}",
                })

        if basis["directness"] != default_directness:
            issues.append({
                "severity": "error", "code": "confidence_directness_mismatch",
                "assertion_id": aid,
                "message": (f"confidence.basis.directness {basis['directness']!r} conflicts with "
                            f"epistemic_type {ep!r} (expected {default_directness!r}); distinguish "
                            "direct reports from inferences explicitly."),
            })

    # de-duplicate defaults list while preserving order
    seen_defaults = set()
    deduped_defaults = []
    for item in defaults_applied:
        if item not in seen_defaults:
            seen_defaults.add(item)
            deduped_defaults.append(item)

    if not deduped_defaults:
        source = "authored"
    elif isinstance(conf_in, dict) and any(
            conf_in.get(k) for k in ("level", "rationale", "basis")):
        source = "authored_with_conservative_defaults"
    else:
        source = "default_conservative_missing"

    return {
        "level": level,
        "rationale": rationale,
        "basis": basis,
        "source": source,
        "defaults_applied": deduped_defaults,
        "honest_partial": bool(deduped_defaults),
        "judged_by": "reading_agent_or_human",
        "author_attested": True,
        "machine_proven": False,
        "audit": {
            "computed_by_script": True,
            "semantic_truth_verified": False,
            "findings": [],
        },
    }


def audit_confidence(rec, vocab, review_flags):
    """Non-authoritative structural audit of the author's confidence claim."""
    conf = rec.get("confidence") or {}
    findings = []
    aid = rec["assertion_id"]
    loc_ev = [e for e in rec.get("evidence", []) if e.get("status") == "located"]
    rel = (rec.get("support") or {}).get("relation")
    outcome = rec.get("outcome")
    level = conf.get("level")
    basis = conf.get("basis") or {}
    strength = basis.get("evidence_strength")
    consistency = basis.get("consistency")

    if conf.get("source") != "authored" or conf.get("honest_partial"):
        findings.append({
            "code": "confidence_defaulted_diagnostic", "severity": "diagnostic",
            "message": "Confidence used conservative defaults; keep review flag visible.",
        })
    if level == "high":
        if not loc_ev:
            findings.append({
                "code": "high_confidence_without_located_evidence", "severity": "review_flag",
                "message": "Declared high confidence but no evidence quote is located.",
            })
        if rel not in ("supported", "contradicted"):
            findings.append({
                "code": "high_confidence_with_weak_relation", "severity": "review_flag",
                "message": f"Declared high confidence with support.relation={rel!r}.",
            })
        if outcome not in ("resolved", "resolved_rejected"):
            findings.append({
                "code": "high_confidence_on_unresolved_assertion", "severity": "review_flag",
                "message": f"Declared high confidence but assertion outcome is {outcome!r}.",
            })
    if strength in ("explicit_single_quote", "explicit_multiple_consistent_quotes") and not loc_ev:
        findings.append({
            "code": "strength_claimed_without_located_evidence", "severity": "review_flag",
            "message": f"evidence_strength={strength!r} claimed without located evidence.",
        })
    if strength == "explicit_multiple_consistent_quotes" and len(loc_ev) < 2:
        findings.append({
            "code": "multiple_consistency_claimed_without_two_located_quotes",
            "severity": "review_flag",
            "message": "Multiple consistent quotes claimed but fewer than two quotes are located.",
        })
    if strength == "derived_from_supported_premises" and rec.get("epistemic_type") != "inference":
        findings.append({
            "code": "premise_derived_strength_on_non_inference", "severity": "review_flag",
            "message": "Premise-derived evidence strength recorded on a non-inference assertion.",
        })
    if consistency == "multiple_consistent" and len(loc_ev) < 2:
        findings.append({
            "code": "multiple_consistent_claimed_without_two_located_quotes",
            "severity": "review_flag",
            "message": "consistency=multiple_consistent claimed but fewer than two quotes are located.",
        })
    has_contradicting = any(e.get("role") == "contradicting" and e.get("status") == "located"
                            for e in rec.get("evidence", []))
    if has_contradicting and consistency != "conflicting_evidence":
        findings.append({
            "code": "contradicting_evidence_not_reflected_in_consistency",
            "severity": "review_flag",
            "message": "Located contradicting evidence exists but consistency does not say conflicting_evidence.",
        })
    if consistency == "conflicting_evidence" and not has_contradicting and rel != "contradicted":
        findings.append({
            "code": "conflicting_consistency_without_contradicting_evidence",
            "severity": "review_flag",
            "message": "consistency=conflicting_evidence but no located contradicting evidence or contradicted relation.",
        })

    conf.setdefault("audit", {})["findings"] = findings
    for f in findings:
        review_flags.append({
            "code": f["code"], "assertion_id": aid, "message": f["message"],
            "authoritative": False,
        })
    return findings


# ---------------------------------------------------------------------------
# Assertion validation
# ---------------------------------------------------------------------------

def validate_assertion(a, sources, vocab, issues, warnings, review_flags, auto_counter):
    aid = a.get("assertion_id")
    if not _is_nonempty_str(aid):
        aid = f"auto_a{auto_counter[0]:02d}"
        auto_counter[0] += 1
        issues.append({"severity": "error", "code": "missing_assertion_id",
                       "assertion_id": aid, "message": "assertion_id missing; assigned placeholder"})
    else:
        aid = aid.strip()
    rec = {
        "assertion_id": aid,
        "claim": a.get("claim"),
        "subject": a.get("subject"),
        "predicate": a.get("predicate"),
        "object": a.get("object"),
        "polarity": a.get("polarity"),
        "claim_type": a.get("claim_type"),
        "epistemic_type": a.get("epistemic_type"),
        "qualifiers": [],
        "evidence": [],
        "support": {},
        "premises": a.get("premises", []),
        "uncertainty": a.get("uncertainty", []),
        "confidence": None,
    }

    for field in ("claim", "subject", "predicate"):
        if not _is_nonempty_str(rec[field]):
            issues.append({"severity": "error", "code": f"missing_{field}",
                           "assertion_id": aid, "message": f"{field} must be a non-empty string"})
    if rec["polarity"] not in vocab["polarities"]:
        issues.append({"severity": "error", "code": "invalid_polarity",
                       "assertion_id": aid, "message": f"polarity must be one of {vocab['polarities']}"})
    if rec["claim_type"] not in vocab["claim_types"]:
        issues.append({"severity": "error", "code": "invalid_claim_type",
                       "assertion_id": aid, "message": f"claim_type must be one of {vocab['claim_types']}"})
    if rec["epistemic_type"] not in vocab["epistemic_types"]:
        issues.append({"severity": "error", "code": "invalid_epistemic_type",
                       "assertion_id": aid, "message": f"epistemic_type must be one of {vocab['epistemic_types']}"})
    if rec["object"] is not None and not isinstance(rec["object"], str):
        issues.append({"severity": "error", "code": "invalid_object",
                       "assertion_id": aid, "message": "object must be a string or null"})

    claim = rec["claim"] if isinstance(rec["claim"], str) else ""
    sentence_ends = len(re.findall(r"[.!?。！？](?:\s|$)", claim))
    if sentence_ends > 1 or "\n" in claim.strip():
        review_flags.append({"code": "compound_claim_suspect", "assertion_id": aid,
                             "message": "Claim appears to contain multiple sentences; verify atomicity manually."})

    support = a.get("support") if isinstance(a.get("support"), dict) else {}
    relation = support.get("relation")
    rationale = support.get("rationale")
    if relation not in vocab["support_relations"]:
        issues.append({"severity": "error", "code": "invalid_support_relation",
                       "assertion_id": aid, "message": f"support.relation must be one of {vocab['support_relations']}"})
    if not _is_nonempty_str(rationale):
        issues.append({"severity": "error", "code": "missing_support_rationale",
                       "assertion_id": aid, "message": "support.rationale must explain the semantic judgement"})
    rec["support"] = {
        "relation": relation,
        "rationale": rationale,
        "judged_by": "reading_agent_or_human",
        "author_attested": True,
        "needs_human_review": bool(support.get("needs_human_review", False)),
    }

    rec["confidence"] = validate_confidence(a, rec, vocab, issues, warnings, review_flags)

    evidence_in = a.get("evidence")
    if evidence_in is None:
        evidence_in = []
    if not isinstance(evidence_in, list):
        issues.append({"severity": "error", "code": "evidence_not_list",
                       "assertion_id": aid, "message": "evidence must be a list"})
        evidence_in = []
    if not evidence_in and rec["epistemic_type"] != "inference":
        issues.append({"severity": "error", "code": "evidence_required",
                       "assertion_id": aid, "message": "non-inference assertions need at least one evidence item"})

    primary_ref = None
    first_ref_context = {}
    for i, ev in enumerate(evidence_in, 1):
        if not isinstance(ev, dict):
            issues.append({"severity": "error", "code": "evidence_not_object",
                           "assertion_id": aid, "message": f"evidence item {i} must be an object"})
            continue
        eid = ev.get("evidence_id")
        if not _is_nonempty_str(eid):
            eid = f"{aid}_e{i}"
            warnings.append({"code": "missing_evidence_id", "assertion_id": aid,
                             "message": f"evidence_id missing; assigned {eid}"})
        role = ev.get("role")
        if role not in vocab["evidence_roles"]:
            issues.append({"severity": "error", "code": "invalid_evidence_role",
                           "assertion_id": aid, "evidence_id": eid,
                           "message": f"role must be one of {vocab['evidence_roles']}"})
        ref = {
            "source_id": ev.get("source_id"),
            "version": ev.get("version"),
            "quote": ev.get("quote"),
        }
        if not first_ref_context:
            first_ref_context = {"source_id": ref.get("source_id"), "version": ref.get("version")}
        if ev.get("locator") is not None:
            ref["locator"] = ev.get("locator")
        bound = bind_ref(sources, ref, vocab)
        bound.update({"evidence_id": eid, "assertion_id": aid, "role": role,
                      "note": ev.get("note", "")})
        if bound["status"] != "located":
            issues.append({"severity": "error", "code": f"evidence_{bound['status']}",
                           "assertion_id": aid, "evidence_id": eid,
                           "message": "Exact quote is not uniquely located in the requested source version.",
                           "diagnostics": bound.get("diagnostics")})
        rec["evidence"].append(bound)
        if role == "primary" and bound["status"] == "located" and primary_ref is None:
            primary_ref = bound

    # Qualifier binding: every qualifier quote must also be in the same source
    # version as the first located primary evidence, unless explicitly scoped.
    qualifiers_in = a.get("qualifiers", [])
    if isinstance(qualifiers_in, (str, dict)):
        qualifiers_in = [qualifiers_in]
    if not isinstance(qualifiers_in, list):
        issues.append({"severity": "error", "code": "qualifiers_not_list",
                       "assertion_id": aid, "message": "qualifiers must be a list"})
        qualifiers_in = []
    for qi, q in enumerate(qualifiers_in, 1):
        if isinstance(q, str):
            q = {"kind": "other", "text": q, "quote": q}
        if not isinstance(q, dict):
            issues.append({"severity": "error", "code": "qualifier_not_object",
                           "assertion_id": aid, "message": f"qualifier {qi} must be an object or string"})
            continue
        kind = q.get("kind", "other")
        if kind not in vocab["qualifier_kinds"]:
            issues.append({"severity": "error", "code": "invalid_qualifier_kind",
                           "assertion_id": aid, "message": f"qualifier kind must be one of {vocab['qualifier_kinds']}"})
        text = q.get("text")
        quote = q.get("quote", text)
        qref = {
            "source_id": q.get("source_id") or (primary_ref or first_ref_context).get("source_id"),
            "version": q.get("version") or (primary_ref or first_ref_context).get("version"),
            "quote": quote,
        }
        if q.get("locator") is not None:
            qref["locator"] = q.get("locator")
        qbound = bind_ref(sources, qref, vocab)
        qbound.update({"qualifier_id": f"{aid}_q{qi}", "kind": kind, "text": text})
        if qbound["status"] != "located":
            severity = "error" if relation in ("supported", "partially_supported") else "warning"
            issues.append({"severity": severity, "code": "qualifier_not_located",
                           "assertion_id": aid, "qualifier_id": qbound["qualifier_id"],
                           "message": "Qualifier quote is not uniquely located in the declared source version.",
                           "diagnostics": qbound.get("diagnostics")})
        rec["qualifiers"].append(qbound)

    located_primary = any(e["role"] == "primary" and e["status"] == "located" for e in rec["evidence"])
    located_supporting = any(e["role"] in ("primary", "supporting") and e["status"] == "located"
                             for e in rec["evidence"])
    located_contradicting = any(e["role"] == "contradicting" and e["status"] == "located"
                                for e in rec["evidence"])
    if relation in ("supported", "partially_supported") and not located_primary:
        issues.append({"severity": "error", "code": "support_policy_violation",
                       "assertion_id": aid,
                       "message": "supported/partially_supported requires a located primary evidence quote"})
    if relation == "contradicted" and not located_contradicting:
        issues.append({"severity": "error", "code": "contradiction_policy_violation",
                       "assertion_id": aid,
                       "message": "contradicted requires a located contradicting evidence quote"})
    if rec["epistemic_type"] == "inference":
        if not isinstance(rec["premises"], list) or not rec["premises"]:
            issues.append({"severity": "error", "code": "inference_missing_premises",
                           "assertion_id": aid,
                           "message": "inference assertions must list premise assertion_ids"})
        if relation in ("supported", "partially_supported") and not located_supporting:
            issues.append({"severity": "error", "code": "inference_evidence_missing",
                           "assertion_id": aid,
                           "message": "inference marked supported needs located supporting/primary evidence"})

    rec["review_flags"] = []
    if isinstance(claim, str):
        # Non-authoritative numeric lint: only warns when numbers in the claim
        # are absent from located quotes. It never decides semantic correctness.
        located_text = " ".join(
            (e.get("quote") or "") for e in rec["evidence"] if e["status"] == "located"
        ) + " " + " ".join(
            (q.get("quote") or "") for q in rec["qualifiers"] if q["status"] == "located"
        )
        claim_numbers = numeric_evidence(claim)
        located = {numeric_key(n) for n in numeric_evidence(located_text)}
        missing_numbers = sorted(n for n in claim_numbers if numeric_key(n) not in located)
        if claim_numbers and missing_numbers:
            flag = {"code": "number_not_in_located_text", "assertion_id": aid,
                    "numbers": missing_numbers,
                    "message": "Numbers in claim do not appear verbatim in located evidence/qualifiers; check units, conversions, or numeric drift manually."}
            rec["review_flags"].append(flag)
            review_flags.append(flag)

    rec["binding_summary"] = {
        "evidence_total": len(rec["evidence"]),
        "evidence_located": sum(1 for e in rec["evidence"] if e["status"] == "located"),
        "qualifier_total": len(rec["qualifiers"]),
        "qualifier_located": sum(1 for q in rec["qualifiers"] if q["status"] == "located"),
        "location_only": True,
    }
    return rec


# ---------------------------------------------------------------------------
# Assertion-to-assertion controlled relations
# ---------------------------------------------------------------------------

def validate_relations(draft, assertions, flat_evidence, vocab, issues, warnings,
                       review_flags, fatal):
    by_id = {a["assertion_id"]: a for a in assertions}
    ev_index = {}
    for e in flat_evidence:
        ev_index.setdefault(e["evidence_id"], []).append(e)

    relations_in = draft.get("assertion_relations")
    if relations_in is None:
        relations_in = draft.get("relations", [])
    if relations_in is None:
        relations_in = []
    if not isinstance(relations_in, list):
        issues.append({"severity": "error", "code": "assertion_relations_not_list",
                       "message": "draft.assertion_relations must be a list"})
        relations_in = []

    semantics = vocab.get("relation_direction_semantics", {})
    records = []
    valid_edges = []
    seen_rids = set()
    for idx, r in enumerate(relations_in, 1):
        rel_issues = []
        if not isinstance(r, dict):
            issues.append({"severity": "error", "code": "relation_not_object",
                           "message": f"assertion_relations item {idx} is not an object"})
            continue
        rid_in = r.get("relation_id")
        if not _is_nonempty_str(rid_in):
            rid = f"r{idx:02d}"
            warnings.append({"code": "missing_relation_id", "relation_id": rid,
                             "message": f"relation_id missing; assigned {rid}"})
        else:
            rid = rid_in.strip()
        if rid in seen_rids:
            fatal.append({"severity": "fatal", "code": "duplicate_relation_id",
                          "relation_id": rid,
                          "message": "relation_id must be unique across assertion_relations"})
        seen_rids.add(rid)

        rtype = r.get("type")
        frm = r.get("from")
        to = r.get("to")
        rationale = r.get("rationale")
        evidence_ids = r.get("evidence_ids")
        frm_id = frm.strip() if _is_nonempty_str(frm) else None
        to_id = to.strip() if _is_nonempty_str(to) else None

        if rtype not in vocab["assertion_relation_types"]:
            rel_issues.append({"severity": "error", "code": "invalid_relation_type",
                               "relation_id": rid,
                               "message": f"type must be one of {vocab['assertion_relation_types']}"})
        if frm_id is None or to_id is None:
            rel_issues.append({"severity": "error", "code": "relation_endpoint_missing",
                               "relation_id": rid,
                               "message": "from and to must be non-empty assertion_id strings"})
        else:
            if frm_id == to_id:
                rel_issues.append({"severity": "error", "code": "relation_self_loop",
                                   "relation_id": rid, "assertion_id": frm_id,
                                   "message": "self-loop relation is forbidden: from and to must differ"})
            for side, endpoint in (("from", frm_id), ("to", to_id)):
                if endpoint not in by_id:
                    rel_issues.append({"severity": "error", "code": "relation_endpoint_not_found",
                                       "relation_id": rid, "endpoint": side, "value": endpoint,
                                       "message": f"{side} endpoint {endpoint!r} does not exist"})
        if not _is_nonempty_str(rationale):
            rel_issues.append({"severity": "error", "code": "relation_missing_rationale",
                               "relation_id": rid,
                               "message": "relation rationale must explain the relation and direction"})

        ev_refs = []
        ev_ids_clean = []
        if not isinstance(evidence_ids, list) or not evidence_ids:
            rel_issues.append({"severity": "error", "code": "relation_evidence_required",
                               "relation_id": rid,
                               "message": "relation must cite at least one located evidence_id"})
            evidence_ids = []
        for eid in evidence_ids:
            if not _is_nonempty_str(eid):
                rel_issues.append({"severity": "error", "code": "relation_evidence_invalid",
                                   "relation_id": rid,
                                   "message": "evidence_ids entries must be non-empty strings"})
                continue
            eid = eid.strip()
            ev_ids_clean.append(eid)
            hits = ev_index.get(eid, [])
            if not hits:
                rel_issues.append({"severity": "error", "code": "relation_evidence_not_found",
                                   "relation_id": rid, "evidence_id": eid,
                                   "message": "evidence_id does not exist in this export"})
                continue
            if len(hits) > 1:
                rel_issues.append({"severity": "error", "code": "relation_evidence_ambiguous",
                                   "relation_id": rid, "evidence_id": eid,
                                   "message": "evidence_id is not unique; cannot resolve relation evidence"})
                continue
            ev = hits[0]
            if ev.get("status") != "located":
                rel_issues.append({"severity": "error", "code": "relation_evidence_not_located",
                                   "relation_id": rid, "evidence_id": eid,
                                   "status": ev.get("status"),
                                   "message": "relation may cite only located evidence; unlocated evidence is not upgraded"})
                ev_refs.append({"evidence_id": eid, "assertion_id": ev.get("assertion_id"),
                                "status": ev.get("status"), "located": False})
                continue
            if frm_id and to_id and ev.get("assertion_id") not in (frm_id, to_id):
                rel_issues.append({"severity": "error", "code": "relation_evidence_not_endpoint",
                                   "relation_id": rid, "evidence_id": eid,
                                   "message": "cited evidence must belong to one of the two endpoint assertions"})
            ev_refs.append({
                "evidence_id": eid, "assertion_id": ev.get("assertion_id"),
                "status": "located", "located": True, "role": ev.get("role"),
                "source_id": ev.get("source_id"), "version": ev.get("version"),
                "locator": ev.get("locator"), "start": ev.get("start"), "end": ev.get("end"),
            })

        direction_check = {"status": "not_applicable", "rules": []}
        if frm_id in by_id and to_id in by_id and rtype in vocab["assertion_relation_types"]:
            src = by_id[frm_id]
            dst = by_id[to_id]
            if rtype in ("supports", "refutes", "refines"):
                src_has_located = any(e.get("status") == "located" for e in src["evidence"])
                src_rel = (src.get("support") or {}).get("relation")
                direction_check["rules"].append("from_must_be_supported_with_located_evidence")
                if not (src_has_located and src_rel in ("supported", "partially_supported")):
                    rel_issues.append({
                        "severity": "error", "code": "relation_direction_invalid",
                        "relation_id": rid, "assertion_id": frm_id,
                        "message": (f"directed relation {rtype!r} requires from={frm_id!r} to be "
                                    "supported/partially_supported with located evidence; "
                                    "check whether direction is reversed or source is unresolved"),
                    })
                    direction_check["status"] = "failed"
                else:
                    direction_check["status"] = "passed_basic"
                if rtype == "refines":
                    direction_check["rules"].append("from_should_not_have_fewer_qualifiers_than_to")
                    from_q = _qualifier_signature(src)
                    to_q = _qualifier_signature(dst)
                    from_n = sum(len(v) for v in from_q.values())
                    to_n = sum(len(v) for v in to_q.values())
                    if from_n < to_n:
                        direction_check["status"] = "suspect"
                        direction_check.setdefault("warnings", []).append(
                            "from_has_fewer_located_qualifiers_than_to")
                        review_flags.append({
                            "code": "relation_refines_direction_suspect", "relation_id": rid,
                            "message": (f"refines from {frm_id!r} has fewer located qualifiers "
                                        f"({from_n}) than to {to_id!r} ({to_n}); verify direction manually."),
                            "authoritative": False,
                        })
            elif rtype == "equivalent_or_duplicate":
                direction_check["rules"].append("equivalence_requires_same_polarity")
                if src.get("polarity") != dst.get("polarity"):
                    rel_issues.append({
                        "severity": "error", "code": "relation_equivalence_polarity_mismatch",
                        "relation_id": rid,
                        "message": (f"equivalent_or_duplicate endpoints have different polarity "
                                    f"({src.get('polarity')!r} vs {dst.get('polarity')!r}); "
                                    "negation is not equivalence"),
                    })
                    direction_check["status"] = "failed"
                direction_check["rules"].append("equivalence_requires_compatible_qualifiers")
                qa = _qualifier_signature(src)
                qb = _qualifier_signature(dst)
                if qa != qb:
                    for kind in sorted(set(qa) & set(qb)):
                        if set(qa[kind]).isdisjoint(set(qb[kind])):
                            rel_issues.append({
                                "severity": "error",
                                "code": "relation_equivalence_qualifier_conflict",
                                "relation_id": rid, "qualifier_kind": kind,
                                "message": (f"same qualifier kind {kind!r} has different values "
                                            f"{qa[kind]} vs {qb[kind]}; use different_scope_or_population"),
                            })
                            direction_check["status"] = "failed"
                    if direction_check["status"] != "failed":
                        direction_check["status"] = "suspect"
                        review_flags.append({
                            "code": "relation_equivalence_qualifier_difference",
                            "relation_id": rid,
                            "message": "equivalent_or_duplicate qualifiers differ; confirm equivalence or use different_scope_or_population.",
                            "authoritative": False,
                        })
                elif direction_check["status"] == "not_applicable":
                    direction_check["status"] = "passed_basic"
            elif rtype == "different_scope_or_population":
                direction_check["rules"].append("scope_difference_should_be_visible")
                if (src.get("polarity") == dst.get("polarity")
                        and _qualifier_signature(src) == _qualifier_signature(dst)
                        and _norm_key(str(src.get("subject"))) == _norm_key(str(dst.get("subject")))
                        and _norm_key(src.get("claim")) == _norm_key(dst.get("claim"))):
                    direction_check["status"] = "suspect"
                    review_flags.append({
                        "code": "relation_different_scope_without_visible_difference",
                        "relation_id": rid,
                        "message": "different_scope_or_population has identical claim/qualifiers; verify scope difference.",
                        "authoritative": False,
                    })
                else:
                    direction_check["status"] = "passed_basic"

        has_error = any(i["severity"] == "error" for i in rel_issues)
        status = "rejected" if has_error else "valid"
        rec = {
            "relation_id": rid,
            "type": rtype,
            "from": frm_id,
            "to": to_id,
            "direction_semantics": semantics.get(rtype, "unspecified"),
            "rationale": rationale if _is_nonempty_str(rationale) else None,
            "evidence_ids": ev_ids_clean,
            "evidence_refs": ev_refs,
            "direction_check": direction_check,
            "status": status,
            "issues": rel_issues,
            "judged_by": "reading_agent_or_human",
            "author_attested": True,
            "machine_proven": False,
        }
        issues.extend(rel_issues)
        records.append(rec)
        if status == "valid":
            valid_edges.append({
                "from": frm_id, "to": to_id, "type": rtype,
                "relation_id": rid, "rationale": rec["rationale"],
                "evidence_ids": ev_ids_clean, "evidence_refs": ev_refs,
                "direction_check": direction_check,
                "judged_by": "reading_agent_or_human",
                "author_attested": True,
                "machine_proven": False,
            })
    return records, valid_edges


# ---------------------------------------------------------------------------
# Deterministic dedup candidate hints (never auto-merge)
# ---------------------------------------------------------------------------

def generate_dedup_candidates(assertions, threshold=0.72):
    infos = []
    for a in assertions:
        claim = a.get("claim") if isinstance(a.get("claim"), str) else ""
        toks = set(_tokens(claim))
        spo = (
            _norm_key(a.get("subject") if isinstance(a.get("subject"), str) else ""),
            _norm_key(a.get("predicate") if isinstance(a.get("predicate"), str) else ""),
            _norm_key(a.get("object") if isinstance(a.get("object"), str) else ""),
        )
        quotes = set()
        versions = set()
        has_status = False
        located_flag = None
        for e in a.get("evidence") or []:
            if not isinstance(e, dict):
                continue
            q = e.get("quote")
            if isinstance(q, str) and q.strip():
                quotes.add(_norm_key(q))
            if isinstance(e.get("version"), str) and e.get("version"):
                versions.add(e.get("version"))
            if "status" in e:
                has_status = True
        if has_status:
            located_flag = any(e.get("status") == "located" for e in (a.get("evidence") or [])
                               if isinstance(e, dict))
        infos.append({
            "assertion_id": a.get("assertion_id"),
            "claim_norm": _norm_key(claim),
            "tokens": toks,
            "spo": spo,
            "polarity": a.get("polarity"),
            "qualifiers": _qualifier_signature(a),
            "quotes": quotes,
            "versions": versions,
            "located_flag": located_flag,
        })

    pairwise = []
    parent = {i: i for i in range(len(infos))}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(len(infos)):
        for j in range(i + 1, len(infos)):
            x, y = infos[i], infos[j]
            if not x["assertion_id"] or not y["assertion_id"]:
                continue
            ti, tj = x["tokens"], y["tokens"]
            union_t = ti | tj
            sim = (len(ti & tj) / len(union_t)) if union_t else 0.0
            pos_signals = []
            caution = []
            if x["claim_norm"] and x["claim_norm"] == y["claim_norm"]:
                pos_signals.append("exact_normalized_claim_match")
            if sim >= threshold:
                pos_signals.append("high_lexical_similarity")
            if any(x["spo"]) and x["spo"] == y["spo"]:
                pos_signals.append("identical_normalized_spo")
            shared_quotes = sorted(x["quotes"] & y["quotes"])
            if shared_quotes:
                pos_signals.append("shared_evidence_quote")
            if not pos_signals:
                continue
            if x["polarity"] != y["polarity"]:
                caution.append("polarity_differs")
            if x["qualifiers"] != y["qualifiers"]:
                caution.append("qualifier_values_differ")
            if x["versions"] and y["versions"] and x["versions"] != y["versions"]:
                caution.append("version_differs")
            if (x["located_flag"] is not None and y["located_flag"] is not None
                    and x["located_flag"] != y["located_flag"]):
                caution.append("one_side_unlocated")
            pair = {
                "assertion_ids": sorted([x["assertion_id"], y["assertion_id"]]),
                "positive_signals": pos_signals,
                "caution_signals": caution,
                "lexical_similarity": round(sim, 3),
                "shared_quote_count": len(shared_quotes),
            }
            pairwise.append((i, j, pair))
            union(i, j)

    groups = {}
    for i in range(len(infos)):
        groups.setdefault(find(i), []).append(i)
    # keep clusters with >= 2 members reached by at least one positive signal
    clusters = []
    for root, idxs in groups.items():
        if len(idxs) < 2:
            continue
        member_ids = sorted(infos[i]["assertion_id"] for i in idxs)
        if len(member_ids) < 2:
            continue
        idx_to_id = {infos[i]["assertion_id"]: i for i in idxs}
        related_pairs = [p for (i, j, p) in pairwise if i in idxs and j in idxs]
        if not related_pairs:
            continue
        agg_pos = {}
        agg_caution = {}
        for p in related_pairs:
            for s in p["positive_signals"]:
                agg_pos.setdefault(s, []).append(p["assertion_ids"])
            for s in p["caution_signals"]:
                agg_caution.setdefault(s, []).append(p["assertion_ids"])
        clusters.append({
            "cluster_id": None,  # filled after deterministic sort
            "member_assertion_ids": member_ids,
            "max_lexical_similarity": max(p["lexical_similarity"] for p in related_pairs),
            "signals": {"positive": agg_pos, "caution": agg_caution},
            "pairwise": related_pairs,
            "candidate_only": True,
            "auto_merge_applied": False,
            "requires_agent_review": True,
            "note": ("Lexical/structural hint only (not semantic equivalence). "
                     "Agent must review and record kept/merged/rejected in dedup_decisions."),
        })
        _ = idx_to_id
    clusters.sort(key=lambda c: c["member_assertion_ids"])
    for n, c in enumerate(clusters, 1):
        c["cluster_id"] = f"c{n:02d}"
    return clusters


# ---------------------------------------------------------------------------
# Dedup/merge decisions
# ---------------------------------------------------------------------------

def validate_dedup_decisions(draft, assertions, flat_evidence, clusters, vocab,
                             issues, warnings, review_flags, fatal):
    by_id = {a["assertion_id"]: a for a in assertions}
    ev_index = {}
    for e in flat_evidence:
        ev_index.setdefault(e["evidence_id"], []).append(e)

    decisions_in = draft.get("dedup_decisions")
    if decisions_in is None:
        decisions_in = []
    if not isinstance(decisions_in, list):
        issues.append({"severity": "error", "code": "dedup_decisions_not_list",
                       "message": "draft.dedup_decisions must be a list"})
        decisions_in = []

    records = []
    seen_group_ids = set()
    merged_membership = {}
    merge_map = {}

    for idx, d in enumerate(decisions_in, 1):
        d_issues = []
        if not isinstance(d, dict):
            issues.append({"severity": "error", "code": "dedup_decision_not_object",
                           "message": f"dedup_decisions item {idx} is not an object"})
            continue
        gid_in = d.get("group_id")
        if not _is_nonempty_str(gid_in):
            gid = f"g{idx:02d}"
            warnings.append({"code": "missing_dedup_group_id", "group_id": gid,
                             "message": f"group_id missing; assigned {gid}"})
        else:
            gid = gid_in.strip()
        if gid in seen_group_ids:
            fatal.append({"severity": "fatal", "code": "duplicate_dedup_group_id",
                          "group_id": gid,
                          "message": "dedup group_id must be unique"})
        seen_group_ids.add(gid)

        decision = d.get("decision")
        if decision not in vocab["dedup_decisions"]:
            d_issues.append({"severity": "error", "code": "invalid_dedup_decision",
                             "group_id": gid,
                             "message": f"decision must be one of {vocab['dedup_decisions']}"})

        members_in = d.get("member_assertion_ids")
        member_ids = []
        if not isinstance(members_in, list) or not members_in:
            d_issues.append({"severity": "error", "code": "dedup_members_required",
                             "group_id": gid,
                             "message": "member_assertion_ids must be a non-empty list"})
        else:
            for m in members_in:
                if not _is_nonempty_str(m):
                    d_issues.append({"severity": "error", "code": "dedup_member_invalid",
                                     "group_id": gid,
                                     "message": "member_assertion_ids entries must be non-empty strings"})
                    continue
                m = m.strip()
                if m in member_ids:
                    d_issues.append({"severity": "error", "code": "duplicate_dedup_member_id",
                                     "group_id": gid, "assertion_id": m,
                                     "message": "member_assertion_ids contains duplicate assertion_id"})
                    continue
                member_ids.append(m)
        for m in member_ids:
            if m not in by_id:
                d_issues.append({"severity": "error", "code": "dedup_dangling_member_reference",
                                 "group_id": gid, "assertion_id": m,
                                 "message": "member_assertion_id does not exist (dangling reference)"})

        rationale = d.get("rationale")
        if not _is_nonempty_str(rationale):
            d_issues.append({"severity": "error", "code": "dedup_missing_rationale",
                             "group_id": gid,
                             "message": "dedup decision requires a non-empty rationale; no unexplained discard/merge"})

        rep_in = d.get("representative_assertion_id")
        rep = None
        if rep_in is not None:
            if not _is_nonempty_str(rep_in):
                d_issues.append({"severity": "error", "code": "dedup_representative_invalid",
                                 "group_id": gid,
                                 "message": "representative_assertion_id must be a non-empty string"})
            elif rep_in.strip() not in member_ids:
                d_issues.append({"severity": "error", "code": "dedup_representative_invalid",
                                 "group_id": gid, "representative_assertion_id": rep_in.strip(),
                                 "message": "representative_assertion_id must be a member of the group"})
            else:
                rep = rep_in.strip()

        ev_in = d.get("evidence_ids")
        ev_ids_clean = []
        ev_refs = []
        located_evidence_assertions = set()
        if not isinstance(ev_in, list) or not ev_in:
            d_issues.append({"severity": "error", "code": "dedup_evidence_required",
                             "group_id": gid,
                             "message": "dedup decision requires located member evidence_ids"})
            ev_in = []
        for eid in ev_in:
            if not _is_nonempty_str(eid):
                d_issues.append({"severity": "error", "code": "dedup_evidence_invalid",
                                 "group_id": gid,
                                 "message": "evidence_ids entries must be non-empty strings"})
                continue
            eid = eid.strip()
            ev_ids_clean.append(eid)
            hits = ev_index.get(eid, [])
            if not hits:
                d_issues.append({"severity": "error", "code": "dedup_evidence_not_found",
                                 "group_id": gid, "evidence_id": eid,
                                 "message": "evidence_id does not exist (dangling reference)"})
                continue
            if len(hits) > 1:
                d_issues.append({"severity": "error", "code": "dedup_evidence_ambiguous",
                                 "group_id": gid, "evidence_id": eid,
                                 "message": "evidence_id is not unique; cannot resolve"})
                continue
            ev = hits[0]
            if ev.get("status") != "located":
                d_issues.append({"severity": "error", "code": "dedup_evidence_not_located",
                                 "group_id": gid, "evidence_id": eid,
                                 "status": ev.get("status"),
                                 "message": "dedup evidence must be located; unlocated evidence is never promoted"})
                ev_refs.append({"evidence_id": eid, "assertion_id": ev.get("assertion_id"),
                                "status": ev.get("status"), "located": False})
                continue
            if ev.get("assertion_id") not in member_ids:
                d_issues.append({"severity": "error", "code": "dedup_evidence_not_member",
                                 "group_id": gid, "evidence_id": eid,
                                 "message": "evidence_id must belong to one of the group members"})
            located_evidence_assertions.add(ev.get("assertion_id"))
            ev_refs.append({
                "evidence_id": eid, "assertion_id": ev.get("assertion_id"),
                "status": "located", "located": True, "role": ev.get("role"),
                "source_id": ev.get("source_id"), "version": ev.get("version"),
                "locator": ev.get("locator"), "start": ev.get("start"), "end": ev.get("end"),
            })

        if decision == "merged":
            if rep is None and not any(i.get("code") in ("dedup_representative_invalid",)
                                       for i in d_issues):
                d_issues.append({"severity": "error", "code": "dedup_representative_required",
                                 "group_id": gid,
                                 "message": "merged decision requires representative_assertion_id in members"})
            if len(member_ids) < 2:
                d_issues.append({"severity": "error", "code": "dedup_merged_requires_multiple_members",
                                 "group_id": gid,
                                 "message": "merged group must contain at least two members"})
            if rep is not None and rep in by_id:
                rp = by_id[rep]
                if not ((rp.get("support") or {}).get("relation") in ("supported", "partially_supported")
                        and any(e.get("role") == "primary" and e.get("status") == "located"
                                for e in rp["evidence"])):
                    d_issues.append({"severity": "error", "code": "dedup_representative_not_supported",
                                     "group_id": gid, "assertion_id": rep,
                                     "message": "merged representative must be supported with a located primary quote"})
                rep_q = _qualifier_signature(rp)
                for m in member_ids:
                    if m == rep or m not in by_id:
                        continue
                    ma = by_id[m]
                    if ma.get("polarity") != rp.get("polarity"):
                        d_issues.append({"severity": "error", "code": "dedup_merge_polarity_conflict",
                                         "group_id": gid, "assertion_id": m,
                                         "message": "cannot merge assertions with different polarity (e.g. negation vs affirmative)"})
                    if _qualifier_signature(ma) != rep_q:
                        d_issues.append({"severity": "error", "code": "dedup_merge_qualifier_conflict",
                                         "group_id": gid, "assertion_id": m,
                                         "message": "cannot merge assertions with different located qualifier values (e.g. different dose/timepoint); record them as distinct/scope-different"})
                    if (ma.get("support") or {}).get("relation") not in ("supported", "partially_supported"):
                        d_issues.append({"severity": "error", "code": "dedup_merge_unsupported_member",
                                         "group_id": gid, "assertion_id": m,
                                         "message": "cannot merge a member whose support relation is not supported/partially_supported"})
                    elif not any(e.get("status") == "located" for e in ma["evidence"]):
                        d_issues.append({"severity": "error", "code": "dedup_merge_unsupported_member",
                                         "group_id": gid, "assertion_id": m,
                                         "message": "cannot merge a member without located evidence"})
                for m in member_ids:
                    if m in by_id and m not in located_evidence_assertions:
                        d_issues.append({"severity": "error", "code": "dedup_merged_member_evidence_missing",
                                         "group_id": gid, "assertion_id": m,
                                         "message": "merged decision evidence_ids must include a located evidence item for each member"})
            for m in member_ids:
                if m in merged_membership:
                    d_issues.append({"severity": "error",
                                     "code": "dedup_assertion_in_multiple_merged_groups",
                                     "group_id": gid, "assertion_id": m,
                                     "other_group_id": merged_membership[m],
                                     "message": "assertion cannot be merged into more than one group"})

        has_error = any(i["severity"] == "error" for i in d_issues)
        status = "rejected" if has_error else "valid"
        rec = {
            "group_id": gid,
            "decision": decision,
            "status": status,
            "member_assertion_ids": member_ids,
            "representative_assertion_id": rep,
            "rationale": rationale.strip() if _is_nonempty_str(rationale) else None,
            "evidence_ids": ev_ids_clean,
            "evidence_refs": ev_refs,
            "issues": d_issues,
            "judged_by": "reading_agent_or_human",
            "author_attested": True,
            "machine_proven": False,
        }
        issues.extend(d_issues)
        records.append(rec)
        if status == "valid" and decision == "merged" and rep is not None:
            merge_map[rep] = sorted(m for m in member_ids if m != rep)
            for m in member_ids:
                merged_membership[m] = gid

    # Candidate clusters not covered by any agent decision remain visible.
    covered_pairs = set()
    for rec in records:
        mids = sorted(rec["member_assertion_ids"])
        for x, y in itertools.combinations(mids, 2):
            covered_pairs.add((x, y))
    unreviewed_pairs = []
    for cluster in clusters:
        for p in cluster["pairwise"]:
            pair = tuple(sorted(p["assertion_ids"]))
            if pair not in covered_pairs:
                entry = {
                    "cluster_id": cluster["cluster_id"],
                    "assertion_ids": list(pair),
                    "positive_signals": p["positive_signals"],
                    "caution_signals": p["caution_signals"],
                    "lexical_similarity": p["lexical_similarity"],
                }
                unreviewed_pairs.append(entry)
                issues.append({
                    "severity": "warning", "code": "dedup_candidate_unreviewed",
                    "cluster_id": cluster["cluster_id"], "assertion_ids": list(pair),
                    "message": ("Candidate duplicate pair has no dedup_decisions entry; "
                                "hint only (not auto-merged), but agent review is required."),
                })
    for cluster in clusters:
        cluster["review_status"] = (
            "unreviewed" if any(
                any(c["cluster_id"] == cluster["cluster_id"]
                    and tuple(sorted(c["assertion_ids"])) == pair
                    for c in unreviewed_pairs)
                for pair in [tuple(sorted(p["assertion_ids"])) for p in cluster["pairwise"]]
            ) else "reviewed"
        )
        # simpler honest status: partially_reviewed if some pairs covered
        total_pairs = len(cluster["pairwise"])
        missing = sum(1 for c in unreviewed_pairs if c["cluster_id"] == cluster["cluster_id"])
        if missing == 0:
            cluster["review_status"] = "reviewed"
        elif missing < total_pairs:
            cluster["review_status"] = "partially_reviewed"
        else:
            cluster["review_status"] = "unreviewed"

    for a in assertions:
        aid = a["assertion_id"]
        groups = [rec for rec in records if aid in rec["member_assertion_ids"]]
        merged_into = None
        for rep, members in merge_map.items():
            if aid in members:
                merged_into = rep
                break
        a["dedup"] = {
            "group_ids": [g["group_id"] for g in groups],
            "decisions": [{"group_id": g["group_id"], "decision": g["decision"],
                           "status": g["status"]} for g in groups],
            "merged_into": merged_into,
            "kept_in_export": True,
        }

    summary = {
        "assertion_count": len(assertions),
        "candidate_clusters": len(clusters),
        "candidate_pairs": sum(len(c["pairwise"]) for c in clusters),
        "decisions": len(records),
        "valid_decisions": sum(1 for r in records if r["status"] == "valid"),
        "rejected_decisions": sum(1 for r in records if r["status"] == "rejected"),
        "kept": sum(1 for r in records if r["status"] == "valid" and r["decision"] == "kept"),
        "merged": sum(1 for r in records if r["status"] == "valid" and r["decision"] == "merged"),
        "rejected": sum(1 for r in records if r["status"] == "valid" and r["decision"] == "rejected"),
        "merged_members": sum(len(v) for v in merge_map.values()),
        "unreviewed_pairs": len(unreviewed_pairs),
        "assertions_kept_in_export": len(assertions),
        "auto_merge_applied": False,
    }
    section = {
        "policy": ("Deterministic lexical/structural candidates are hints only. Similarity is "
                   "never treated as equivalence; Agent records kept/merged/rejected with "
                   "rationale and located member evidence. No assertion is auto-deleted."),
        "lexical_similarity_threshold": 0.72,
        "candidate_clusters": clusters,
        "decisions": records,
        "merge_map": merge_map,
        "unreviewed_pairs": unreviewed_pairs,
        "summary": summary,
    }
    return section


# ---------------------------------------------------------------------------
# Nanopublication shape
# ---------------------------------------------------------------------------

def build_nanopublication(case_id, sources, assertions, flat_evidence, unresolved,
                          run_status, edges, relation_records, dedup_section):
    core = {
        "case_id": case_id,
        "sources": [
            {k: s.get(k) for k in ("source_id", "version", "metadata", "missing_metadata_fields")}
            for s in sources
        ],
        "assertions": [
            {k: a.get(k) for k in ("assertion_id", "claim", "subject", "predicate", "object",
                                   "polarity", "claim_type", "epistemic_type", "qualifiers",
                                   "support", "premises", "confidence", "dedup")}
            for a in assertions
        ],
        "evidence": flat_evidence,
        "edges": edges,
        "assertion_relations": relation_records,
        "dedup_decisions": dedup_section.get("decisions", []),
        "unresolved": unresolved,
    }
    canonical = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    np_id = f"urn:nanopub:local:{digest[:32]}"
    return {
        "@context": "https://nanopub.net/ns# (local shape; not a registered nanopublication)",
        "id": np_id,
        "state": "local_draft_not_registered",
        "registration_claim": "none; no DOI/pubkey/registry publication is asserted",
        "serializations": {
            "json": "nanopub.json",
            "trig": "nanopub.trig",
            "trig_note": ("W3C RDF 1.1 TriG with nanopublication head/assertion/provenance/pubinfo "
                          "named graphs; local unpublished content, not a registered nanopublication"),
        },
        "case_id": case_id,
        "run_status": run_status,
        "named_graphs": {
            "assertion_graph": {
                "assertions": core["assertions"],
                "edges": edges,
                "assertion_relations": relation_records,
                "dedup_decisions": dedup_section.get("decisions", []),
                "candidate_clusters": dedup_section.get("candidate_clusters", []),
            },
            "evidence_graph": {
                "evidence": flat_evidence,
                "location_semantics": "exact version-scoped substring; semantic support is not automated",
            },
            "provenance_graph": {
                "generator": {"skill": SKILL_NAME, "version": TOOL_VERSION},
                "sources": core["sources"],
                "unresolved": unresolved,
                "dedup_summary": dedup_section.get("summary", {}),
            },
        },
    }, digest


# ---------------------------------------------------------------------------
# Export pipeline
# ---------------------------------------------------------------------------

def export(case_index, draft, out_dir, allow_missing_contract=False, contract_override=None):
    vocab = load_vocab()
    sources = case_index.get("sources")
    if not isinstance(sources, list):
        raise ValueError("case_index.sources must be a list")
    case_id = case_index.get("case_id")
    draft_case_id = draft.get("case_id")
    fatal = []
    issues = []
    warnings = []
    review_flags = []

    if not _is_nonempty_str(case_id):
        fatal.append({"severity": "fatal", "code": "case_id_missing_in_index",
                      "message": "case_index has no case_id"})
    if draft_case_id is not None and draft_case_id != case_id:
        fatal.append({"severity": "fatal", "code": "case_id_mismatch",
                      "message": f"draft case_id {draft_case_id!r} != input case_id {case_id!r}; use the actual input case_id"})

    assertions_in = draft.get("assertions")
    if not isinstance(assertions_in, list):
        fatal.append({"severity": "fatal", "code": "assertions_not_list",
                      "message": "draft.assertions must be a list"})
        assertions_in = []

    assertions = []
    seen = set()
    auto_counter = [1]
    for item in assertions_in:
        if not isinstance(item, dict):
            issues.append({"severity": "error", "code": "assertion_not_object",
                           "message": "assertion entry is not an object"})
            continue
        rec = validate_assertion(item, sources, vocab, issues, warnings, review_flags, auto_counter)
        if rec["assertion_id"] in seen:
            fatal.append({"severity": "fatal", "code": "duplicate_assertion_id",
                          "assertion_id": rec["assertion_id"],
                          "message": "assertion_id must be unique"})
        seen.add(rec["assertion_id"])
        assertions.append(rec)

    # Flatten evidence and check evidence identifier uniqueness.
    flat_evidence = []
    for a in assertions:
        for e in a["evidence"]:
            item = dict(e)
            item["assertion_id"] = a["assertion_id"]
            flat_evidence.append(item)
    ev_seen = {}
    for e in flat_evidence:
        eid = e["evidence_id"]
        if eid in ev_seen:
            issues.append({"severity": "error", "code": "duplicate_evidence_id",
                           "assertion_id": e["assertion_id"], "evidence_id": eid,
                           "message": "evidence_id must be unique across the export"})
        else:
            ev_seen[eid] = e["assertion_id"]

    # Cross-assertion premise validation (inference edges preserved).
    by_id = {a["assertion_id"]: a for a in assertions}
    inference_edges = []
    for a in assertions:
        for p in a.get("premises") or []:
            prem = by_id.get(p)
            if prem is None:
                issues.append({"severity": "error", "code": "premise_not_found",
                               "assertion_id": a["assertion_id"], "premise": p,
                               "message": "premise assertion_id does not exist"})
                continue
            inference_edges.append({"from": p, "to": a["assertion_id"], "type": "inference_premise"})
            if prem["support"].get("relation") not in ("supported", "partially_supported"):
                issues.append({"severity": "error", "code": "premise_not_supported",
                               "assertion_id": a["assertion_id"], "premise": p,
                               "message": "inference premise is not marked supported/partially_supported"})

    relation_records, valid_relation_edges = validate_relations(
        draft, assertions, flat_evidence, vocab, issues, warnings, review_flags, fatal)
    edges = inference_edges + valid_relation_edges

    dedup_section = validate_dedup_decisions(
        draft, assertions, flat_evidence, generate_dedup_candidates(assertions),
        vocab, issues, warnings, review_flags, fatal)

    # Attach per-assertion issues and derive outcomes.
    for a in assertions:
        aid = a["assertion_id"]
        a_issues = [i for i in issues if i.get("assertion_id") == aid]
        a["issues"] = a_issues
        has_error = any(i["severity"] == "error" for i in a_issues)
        rel = a["support"].get("relation")
        located_primary = any(e["role"] == "primary" and e["status"] == "located" for e in a["evidence"])
        if has_error:
            a["outcome"] = "needs_fix"
        elif rel in ("supported", "partially_supported") and located_primary:
            a["outcome"] = "resolved"
        elif rel == "contradicted" and any(e["role"] == "contradicting" and e["status"] == "located" for e in a["evidence"]):
            a["outcome"] = "resolved_rejected"
        else:
            a["outcome"] = "unresolved"

    # Non-authoritative structural confidence audit (after outcome is known).
    for a in assertions:
        audit_confidence(a, vocab, review_flags)

    # Stable relation annotations per assertion.
    for a in assertions:
        aid = a["assertion_id"]
        outgoing = [r["relation_id"] for r in relation_records
                    if r["status"] == "valid" and r.get("from") == aid]
        incoming = [r["relation_id"] for r in relation_records
                    if r["status"] == "valid" and r.get("to") == aid]
        rejected_related = [r["relation_id"] for r in relation_records
                            if r["status"] == "rejected" and aid in (r.get("from"), r.get("to"))]
        a["relations"] = {"outgoing": outgoing, "incoming": incoming,
                          "rejected_related": rejected_related}

    unresolved_in = draft.get("unresolved", [])
    if isinstance(unresolved_in, str):
        unresolved_in = [unresolved_in]
    unresolved = []
    if isinstance(unresolved_in, list):
        for i, u in enumerate(unresolved_in, 1):
            if isinstance(u, str):
                u = {"issue": u}
            if not isinstance(u, dict):
                warnings.append({"code": "unresolved_entry_ignored", "message": f"unresolved item {i} is not an object"})
                continue
            rec = dict(u)
            rec.setdefault("unresolved_id", f"u{i:02d}")
            unresolved.append(rec)
    # Every assertion with a non-resolved outcome is also listed explicitly.
    for a in assertions:
        if a["outcome"] not in ("resolved", "resolved_rejected"):
            already = any(a["assertion_id"] in (u.get("assertion_ids") or []) for u in unresolved)
            if not already:
                unresolved.append({
                    "unresolved_id": f"auto_{a['assertion_id']}",
                    "issue": f"assertion outcome is {a['outcome']}",
                    "assertion_ids": [a["assertion_id"]],
                    "needed": "Fix schema/binding issue or keep as explicitly unresolved; do not mark supported without located evidence.",
                })
    # Unreviewed dedup candidate pairs stay visible in unresolved as hints.
    for pair in dedup_section["unreviewed_pairs"]:
        unresolved.append({
            "unresolved_id": f"dedup_hint_{pair['cluster_id']}_{pair['assertion_ids'][0]}_{pair['assertion_ids'][1]}",
            "assertion_ids": pair["assertion_ids"],
            "issue": "Dedup candidate pair has not been reviewed (hint only; no auto-merge).",
            "needed": "Review the pair and add a dedup_decisions record with rationale and located evidence.",
        })

    # Contract check.
    contract = contract_override if contract_override is not None else case_index.get("output_contract")
    required_keys, contract_shape = contract_required_keys(contract)
    contract_values = draft.get("contract_values") if isinstance(draft.get("contract_values"), dict) else {}
    if contract is not None and not required_keys:
        warnings.append({"code": "contract_not_parsed",
                         "message": f"output_contract shape {contract_shape!r} yielded no required field names; "
                                    "supply --contract-keys or contract_values explicitly."})

    # Build result skeleton.
    if fatal:
        run_status = "failed"
    elif any(a["outcome"] not in ("resolved", "resolved_rejected") for a in assertions) or unresolved or issues:
        run_status = "partial"
    elif not assertions:
        run_status = "failed"
    else:
        run_status = "success"

    resolved_count = sum(1 for a in assertions if a["outcome"] == "resolved")
    rejected_count = sum(1 for a in assertions if a["outcome"] == "resolved_rejected")
    unresolved_count = sum(1 for a in assertions if a["outcome"] not in ("resolved", "resolved_rejected"))
    conf_levels = {}
    for a in assertions:
        lv = a["confidence"].get("level")
        conf_levels[lv] = conf_levels.get(lv, 0) + 1
    audit_counts = {}
    for a in assertions:
        for f in a["confidence"].get("audit", {}).get("findings", []):
            audit_counts[f["code"]] = audit_counts.get(f["code"], 0) + 1
    confidence_summary = {
        "levels": conf_levels,
        "authored": sum(1 for a in assertions if a["confidence"].get("source") == "authored"),
        "defaulted_or_partially_authored": sum(1 for a in assertions if a["confidence"].get("source") != "authored"),
        "honest_partial_assertions": sum(1 for a in assertions if a["confidence"].get("honest_partial")),
        "audit_finding_counts": audit_counts,
        "semantic_truth_verified_by_script": False,
        "note": ("Confidence is author-attested, not machine-proven; audit findings are structural "
                 "diagnostics only and never upgrade or prove a claim."),
    }
    relation_summary = {
        "total": len(relation_records),
        "valid": sum(1 for r in relation_records if r["status"] == "valid"),
        "rejected": sum(1 for r in relation_records if r["status"] == "rejected"),
        "by_type": {},
        "inference_premise_edges": len(inference_edges),
    }
    for r in relation_records:
        t = r.get("type")
        relation_summary["by_type"][t] = relation_summary["by_type"].get(t, 0) + 1
    auto_summary = (
        f"{len(assertions)} assertion(s): {resolved_count} resolved, "
        f"{rejected_count} resolved as contradicted, {unresolved_count} unresolved; "
        f"evidence located for {sum(1 for e in flat_evidence if e['status'] == 'located')}/{len(flat_evidence)} quote(s); "
        f"confidence authored={confidence_summary['authored']}/{len(assertions)}; "
        f"relations valid={relation_summary['valid']}/{relation_summary['total']}; "
        f"dedup candidates={dedup_section['summary']['candidate_clusters']} "
        f"decisions={dedup_section['summary']['decisions']} "
        f"(merged={dedup_section['summary']['merged']}, unreviewed_pairs={dedup_section['summary']['unreviewed_pairs']}). "
        "Semantic support, confidence and relation direction are author-attested and require review; "
        "location alone does not prove support. Dedup hints are never auto-merged."
    )
    summary = draft.get("summary") if _is_nonempty_str(draft.get("summary")) else auto_summary

    source_records = []
    for s in sources:
        source_records.append({
            "source_id": s.get("source_id"),
            "version": s.get("version"),
            "metadata": s.get("metadata", {}),
            "missing_metadata_fields": s.get("missing_metadata_fields", []),
            "metadata_verification": s.get("metadata_verification", "copied_from_input_unverified"),
            "ingestion": s.get("ingestion", {}),
            "block_count": len(s.get("blocks", [])),
        })
        if s.get("missing_metadata_fields"):
            warnings.append({"code": "metadata_missing", "source_id": s.get("source_id"),
                             "version": s.get("version"),
                             "fields": s["missing_metadata_fields"],
                             "message": "Fields absent from input are kept null/missing; do not invent them."})

    result = {
        "schema_version": SCHEMA_VERSION,
        "case_id": case_id,
        "status": run_status,
        "run_status": run_status,
        "summary": summary,
        "synthetic": bool(case_index.get("synthetic", False)),
        "scope_note": (
            "Evidence binding is exact, version-scoped substring location only. "
            "Semantic support/contradiction, confidence and assertion-relation direction are the "
            "reading Agent's attested judgements with rationale; they are not machine-proven and "
            "should be spot-checked against the quoted span. Dedup candidates are lexical/structural "
            "hints only and are never auto-merged or auto-deleted."
        ),
        "sources": source_records,
        "assertions": assertions,
        "evidence": flat_evidence,
        "edges": edges,
        "assertion_relations": relation_records,
        "dedup": dedup_section,
        "confidence_summary": confidence_summary,
        "relation_summary": relation_summary,
        "unresolved": unresolved,
        "warnings": warnings,
        "issues": issues,
        "fatal_errors": fatal,
        "review_flags": review_flags,
        "contract": {
            "contract_shape": contract_shape,
            "required_fields": required_keys,
            "missing_fields": [],
            "contract_values_applied": [],
        },
        "nanopublication": {
            "id": None,
            "state": "local_draft_not_registered",
        },
        "provenance": {
            "generator": {"skill": SKILL_NAME, "version": TOOL_VERSION},
            "binding_contract": "bind.py exact version-scoped substring",
            "semantic_verification": "not_automated; author-attested",
            "confidence_verification": "author-attested; structural audit diagnostics only (not machine-proven)",
            "relation_verification": "endpoints/self-loop/evidence-location/direction-policy checked; semantic direction author-attested",
            "dedup_policy": "deterministic lexical/structural hints only; no auto-merge; no assertion deletion; decisions author-attested",
            "draft_supplied_by": "reading_agent_or_human",
        },
    }

    for k, v in contract_values.items():
        if k in RESERVED_RESULT_KEYS:
            if result.get(k) != v:
                warnings.append({"code": "contract_value_reserved_ignored", "field": k,
                                 "message": f"contract_values[{k!r}] conflicts with a generated field; kept generated value"})
            continue
        result[k] = v
        result["contract"]["contract_values_applied"].append(k)

    missing = [k for k in required_keys if k not in result or result[k] is None]
    result["contract"]["missing_fields"] = missing
    if missing:
        if allow_missing_contract:
            warnings.append({"code": "contract_fields_missing_allowed",
                             "message": "output_contract required fields missing or null: " + ", ".join(missing),
                             "fields": missing})
        else:
            fatal.append({"severity": "fatal", "code": "contract_fields_missing",
                          "message": "output_contract required fields missing or null: " + ", ".join(missing),
                          "fields": missing})
            result["fatal_errors"] = fatal
            # Recompute status honestly when contract fields are missing.
            result["status"] = "failed"
            result["run_status"] = "failed"
    if contract is not None and not required_keys:
        warnings.append({"code": "contract_not_parsed",
                         "message": "output_contract did not yield required field names; use --contract-keys or contract_values explicitly."})

    nanopub, np_digest = build_nanopublication(
        case_id, sources, assertions, flat_evidence, unresolved,
        result["status"], edges, relation_records, dedup_section)
    trig_text = rdf_trig.build_trig(
        case_id, sources, assertions, flat_evidence, unresolved, result["status"],
        edges, relation_records, dedup_section, vocab, nanopub["id"], np_digest)
    result["nanopublication"] = {
        "id": nanopub["id"],
        "state": nanopub["state"],
        "named_graphs": list(nanopub["named_graphs"].keys()),
        "serializations": {"json": "nanopub.json", "trig": "nanopub.trig"},
        "trig_graphs": ["sub:Head", "sub:assertion", "sub:provenance", "sub:pubinfo"],
        "trig_sha256": hashlib.sha256(trig_text.encode("utf-8")).hexdigest(),
    }

    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "nanopub.json").write_text(json.dumps(nanopub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "nanopub.trig").write_text(trig_text, encoding="utf-8")

    with (out / "assertions.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["assertion_id", "claim", "subject", "predicate", "object", "polarity",
                         "claim_type", "epistemic_type", "support_relation", "outcome",
                         "evidence_ids", "qualifier_count", "binding_located", "unresolved_flag",
                         "confidence_level", "confidence_source", "confidence_directness",
                         "confidence_evidence_strength", "confidence_consistency",
                         "confidence_scope", "confidence_rationale", "confidence_defaults_applied",
                         "confidence_audit_codes", "relations_out", "relations_in",
                         "relations_rejected_related", "dedup_group_ids", "dedup_merged_into"])
        for a in assertions:
            conf = a["confidence"]
            writer.writerow([
                a["assertion_id"], a["claim"], a["subject"], a.get("predicate"), a.get("object") or "",
                a["polarity"], a["claim_type"], a["epistemic_type"], a["support"].get("relation"),
                a["outcome"], ";".join(e["evidence_id"] for e in a["evidence"]),
                len(a["qualifiers"]), a["binding_summary"]["evidence_located"],
                "yes" if a["outcome"] not in ("resolved", "resolved_rejected") else "no",
                conf.get("level"), conf.get("source"),
                conf.get("basis", {}).get("directness"),
                conf.get("basis", {}).get("evidence_strength"),
                conf.get("basis", {}).get("consistency"),
                conf.get("basis", {}).get("scope"),
                conf.get("rationale"),
                ";".join(conf.get("defaults_applied") or []),
                ";".join(f["code"] for f in conf.get("audit", {}).get("findings", [])),
                ";".join(a["relations"]["outgoing"]),
                ";".join(a["relations"]["incoming"]),
                ";".join(a["relations"]["rejected_related"]),
                ";".join(a["dedup"]["group_ids"]),
                a["dedup"].get("merged_into") or "",
            ])
    with (out / "evidence.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["evidence_id", "assertion_id", "role", "source_id", "version",
                         "binding_status", "locator", "start", "end", "quote"])
        for e in flat_evidence:
            writer.writerow([
                e["evidence_id"], e["assertion_id"], e.get("role"), e.get("source_id"),
                e.get("version"), e["status"], e.get("locator", ""),
                e.get("start", ""), e.get("end", ""), e.get("quote", ""),
            ])
    with (out / "relations.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["relation_id", "type", "from_assertion_id", "to_assertion_id",
                         "direction_semantics", "status", "rationale", "evidence_ids",
                         "evidence_refs", "direction_check_status", "issue_codes"])
        for r in relation_records:
            refs = ";".join(
                f"{x['evidence_id']}@{x.get('assertion_id')}:{x.get('status')}"
                + (f":{x.get('locator')}[{x.get('start')},{x.get('end')}]" if x.get("located") else "")
                for x in r.get("evidence_refs") or []
            )
            writer.writerow([
                r["relation_id"], r.get("type"), r.get("from"), r.get("to"),
                r.get("direction_semantics"), r["status"], r.get("rationale") or "",
                ";".join(r.get("evidence_ids") or []), refs,
                (r.get("direction_check") or {}).get("status", ""),
                ";".join(i["code"] for i in r.get("issues") or []),
            ])
    with (out / "dedup_decisions.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["group_id", "decision", "status", "representative_assertion_id",
                         "member_assertion_ids", "evidence_ids", "rationale", "issue_codes"])
        for d in dedup_section["decisions"]:
            writer.writerow([
                d["group_id"], d.get("decision"), d["status"],
                d.get("representative_assertion_id") or "",
                ";".join(d.get("member_assertion_ids") or []),
                ";".join(d.get("evidence_ids") or []),
                d.get("rationale") or "",
                ";".join(i["code"] for i in d.get("issues") or []),
            ])
    with (out / "dedup_candidates.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["cluster_id", "member_assertion_ids", "max_lexical_similarity",
                         "positive_signals", "caution_signals", "pairwise_count",
                         "review_status", "candidate_only", "requires_agent_review",
                         "auto_merge_applied"])
        for c in dedup_section["candidate_clusters"]:
            pos = ";".join(sorted(c["signals"]["positive"].keys()))
            caution = ";".join(sorted(c["signals"]["caution"].keys()))
            writer.writerow([
                c["cluster_id"], ";".join(c["member_assertion_ids"]),
                c["max_lexical_similarity"], pos, caution, len(c["pairwise"]),
                c.get("review_status"), c["candidate_only"], c["requires_agent_review"],
                c["auto_merge_applied"],
            ])

    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case-index", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--contract-keys", default=None,
                    help="Comma-separated override for output_contract required field names")
    ap.add_argument("--allow-missing-contract", action="store_true",
                    help="Downgrade missing contract fields from fatal to warning (default: strict)")
    args = ap.parse_args()
    case_index = json.loads(pathlib.Path(args.case_index).read_text(encoding="utf-8"))
    draft = json.loads(pathlib.Path(args.draft).read_text(encoding="utf-8"))
    override = [k.strip() for k in args.contract_keys.split(",") if k.strip()] if args.contract_keys else None
    result = export(case_index, draft, args.out, allow_missing_contract=args.allow_missing_contract,
                    contract_override=override)
    status = result["status"]
    print(f"case_id={result['case_id']} status={status} assertions={len(result['assertions'])} "
          f"evidence_located={sum(1 for e in result['evidence'] if e['status']=='located')}/{len(result['evidence'])} "
          f"unresolved={len(result['unresolved'])} issues={len(result['issues'])} "
          f"fatal={len(result['fatal_errors'])}")
    print(f"relations valid={result['relation_summary']['valid']}/{result['relation_summary']['total']} "
          f"confidence authored={result['confidence_summary']['authored']}/{len(result['assertions'])} "
          f"dedup candidates={result['dedup']['summary']['candidate_clusters']} "
          f"decisions={result['dedup']['summary']['decisions']} "
          f"merged={result['dedup']['summary']['merged']} "
          f"unreviewed_pairs={result['dedup']['summary']['unreviewed_pairs']}")
    for f in result["fatal_errors"]:
        print(f"FATAL {f['code']}: {f['message']}", file=sys.stderr)
    if status == "failed":
        return 2
    if status == "partial":
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
