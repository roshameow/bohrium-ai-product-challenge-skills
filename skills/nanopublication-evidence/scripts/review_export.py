#!/usr/bin/env python3
"""Validate an Agent-authored assertion draft, bind evidence deterministically,
and export machine-readable records.

Division of labour (deliberate):
  * The reading Agent proposes atomic assertions, qualifiers, relation direction,
    semantic-support judgements and rationales after reading the original text.
  * This script never infers semantics from keywords and never decides whether a
    quote entails a claim. It deterministically checks structure, controlled
    vocabularies, exact version-scoped quotation location, qualifier location,
    inference premise links and contract-field presence.
  * `located` means only that the exact quote occurs uniquely in the requested
    source version at a known block and offset. Semantic support is recorded
    separately as an author-attested judgement with a rationale.

Usage:
  python3 -B scripts/review_export.py --case-index work/case_index.json \
      --draft work/assertions.json --out /app/output
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(PKG_ROOT))
from bind import bind  # noqa: E402

TOOL_VERSION = "1.0.0"
SKILL_NAME = "nanopublication-evidence"
RESERVED_RESULT_KEYS = {
    "case_id", "status", "run_status", "summary", "schema_version", "synthetic",
    "scope_note", "sources", "assertions", "evidence", "edges", "unresolved",
    "warnings", "issues", "review_flags", "contract", "nanopublication",
    "provenance", "contract_values",
}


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
        claim_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", claim))
        missing_numbers = sorted(
            n for n in claim_numbers
            if n not in located_text and n.replace(",", "") not in located_text.replace(",", "")
        )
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


def build_nanopublication(case_id, sources, assertions, flat_evidence, unresolved, run_status):
    core = {
        "case_id": case_id,
        "sources": [
            {k: s.get(k) for k in ("source_id", "version", "metadata", "missing_metadata_fields")}
            for s in sources
        ],
        "assertions": [
            {k: a.get(k) for k in ("assertion_id", "claim", "subject", "predicate", "object",
                                   "polarity", "claim_type", "epistemic_type", "qualifiers",
                                   "support", "premises")}
            for a in assertions
        ],
        "evidence": flat_evidence,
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
        "case_id": case_id,
        "run_status": run_status,
        "named_graphs": {
            "assertion_graph": {
                "assertions": core["assertions"],
                "edges": [
                    {"from": p, "to": a["assertion_id"], "type": "inference_premise"}
                    for a in assertions for p in (a.get("premises") or [])
                ],
            },
            "evidence_graph": {
                "evidence": flat_evidence,
                "location_semantics": "exact version-scoped substring; semantic support is not automated",
            },
            "provenance_graph": {
                "generator": {"skill": SKILL_NAME, "version": TOOL_VERSION},
                "sources": core["sources"],
                "unresolved": unresolved,
            },
        },
    }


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

    # Cross-assertion premise validation.
    by_id = {a["assertion_id"]: a for a in assertions}
    edges = []
    for a in assertions:
        for p in a.get("premises") or []:
            prem = by_id.get(p)
            if prem is None:
                issues.append({"severity": "error", "code": "premise_not_found",
                               "assertion_id": a["assertion_id"], "premise": p,
                               "message": "premise assertion_id does not exist"})
                continue
            edges.append({"from": p, "to": a["assertion_id"], "type": "inference_premise"})
            if prem["support"].get("relation") not in ("supported", "partially_supported"):
                issues.append({"severity": "error", "code": "premise_not_supported",
                               "assertion_id": a["assertion_id"], "premise": p,
                               "message": "inference premise is not marked supported/partially_supported"})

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

    flat_evidence = []
    for a in assertions:
        for e in a["evidence"]:
            item = dict(e)
            item["assertion_id"] = a["assertion_id"]
            flat_evidence.append(item)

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
    auto_summary = (
        f"{len(assertions)} assertion(s): {resolved_count} resolved, "
        f"{rejected_count} resolved as contradicted, {unresolved_count} unresolved; "
        f"evidence located for {sum(1 for e in flat_evidence if e['status'] == 'located')}/{len(flat_evidence)} quote(s). "
        "Semantic support is author-attested and requires review; location alone does not prove support."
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
        "schema_version": "1.0.0",
        "case_id": case_id,
        "status": run_status,
        "run_status": run_status,
        "summary": summary,
        "synthetic": bool(case_index.get("synthetic", False)),
        "scope_note": "Evidence binding is exact, version-scoped substring location only. "
                      "Semantic support/contradiction is the reading Agent's attested judgement with rationale; "
                      "it is not machine-proven and should be spot-checked against the quoted span.",
        "sources": source_records,
        "assertions": assertions,
        "evidence": flat_evidence,
        "edges": edges,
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

    nanopub = build_nanopublication(case_id, sources, assertions, flat_evidence, unresolved, result["status"])
    result["nanopublication"] = {
        "id": nanopub["id"],
        "state": nanopub["state"],
        "named_graphs": list(nanopub["named_graphs"].keys()),
    }

    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "nanopub.json").write_text(json.dumps(nanopub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (out / "assertions.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["assertion_id", "claim", "subject", "predicate", "object", "polarity",
                         "claim_type", "epistemic_type", "support_relation", "outcome",
                         "evidence_ids", "qualifier_count", "binding_located", "unresolved_flag"])
        for a in assertions:
            writer.writerow([
                a["assertion_id"], a["claim"], a["subject"], a.get("predicate"), a.get("object") or "",
                a["polarity"], a["claim_type"], a["epistemic_type"], a["support"].get("relation"),
                a["outcome"], ";".join(e["evidence_id"] for e in a["evidence"]),
                len(a["qualifiers"]), a["binding_summary"]["evidence_located"],
                "yes" if a["outcome"] not in ("resolved", "resolved_rejected") else "no",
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
    for f in result["fatal_errors"]:
        print(f"FATAL {f['code']}: {f['message']}", file=sys.stderr)
    if status == "failed":
        return 2
    if status == "partial":
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
