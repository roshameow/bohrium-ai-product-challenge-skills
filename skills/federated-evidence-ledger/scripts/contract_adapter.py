#!/usr/bin/env python3
"""Contract-shaped result adapter.

Preserves every field declared by the case's original ``output_contract``.
Known semantic fields are mapped explicitly; unknown fields receive a
type-compatible substantive fallback and are labelled low-confidence rather
than silently invented.
"""

from __future__ import annotations

import json
import re

from fedlib import norm_key, norm_space


SEMANTIC_ALIASES = {
    "caseid": "case_id",
    "id": "case_id",
    "status": "status",
    "runstatus": "status",
    "resultstatus": "status",
    "completionstatus": "status",
    "result": "result",
    "results": "result",
    "mainresult": "result",
    "answer": "result",
    "output": "result",
    "findings": "result",
    "candidates": "candidates",
    "candidatepapers": "candidates",
    "candidaterecords": "candidates",
    "records": "candidates",
    "papers": "candidates",
    "articles": "candidates",
    "documents": "candidates",
    "literature": "candidates",
    "hits": "candidates",
    "works": "candidates",
    "mergedrecords": "candidates",
    "evidence": "evidence",
    "evidencerecords": "evidence",
    "sources": "evidence",
    "provenance": "evidence",
    "citations": "evidence",
    "sourceledger": "evidence",
    "uncertainty": "uncertainty",
    "uncertainties": "uncertainty",
    "limitations": "uncertainty",
    "risks": "uncertainty",
    "unknowns": "uncertainty",
    "conflicts": "conflicts",
    "changes": "changes",
    "changelog": "changes",
    "changerecord": "changes",
    "notes": "changes",
    "coverage": "coverage",
    "coveragereport": "coverage",
    "sourcecoverage": "coverage",
    "queries": "query_plans",
    "queryplans": "query_plans",
    "searchqueries": "query_plans",
    "searchplan": "query_plans",
    "dedup": "deduplication",
    "deduplication": "deduplication",
    "duplicates": "deduplication",
    "duplicateanalysis": "deduplication",
    "clusters": "cluster_details",
    "mergedclusters": "cluster_details",
    "review": "review",
    "manualreview": "review",
    "reviewqueue": "review",
    "failures": "failures",
    "errors": "failures",
    "issues": "failures",
    "counts": "counts",
    "statistics": "counts",
    "metrics": "counts",
    "summary": "summary",
    "report": "summary",
    "researchsummary": "summary",
    "narrative": "summary",
    "conclusion": "summary",
    "method": "method",
    "methods": "method",
    "workflow": "method",
    "artifacts": "artifacts",
    "files": "artifacts",
    "outputs": "artifacts",
    "provenanceledger": "provenance_ledger",
    "ledger": "provenance_ledger",
    "evidencechain": "provenance_ledger",
    "materials": "materials",
    "inputs": "materials",
    "filesread": "materials",
    "researchquestion": "research_question",
    "question": "research_question",
    "imports": "imports",
    "importstates": "imports",
    "incrementalimports": "imports",
    "confidence": "merge_confidence",
    "mergeconfidence": "merge_confidence",
    "decision": "merge_decision",
    "mergedecision": "merge_decision",
    "reviewstatus": "review_status",
    "clusterid": "cluster_id",
    "recordids": "record_ids",
    "sourceids": "source_ids",
    "title": "title",
    "doi": "doi",
    "pmid": "pmid",
    "pmcid": "pmcid",
    "arxiv": "arxiv",
    "authors": "authors",
    "year": "year",
    "venue": "venue",
    "journal": "venue",
    "type": "type",
    "abstractavailable": "abstract_available",
    "flags": "flags",
    "relations": "relations",
    "relevance": "relevance",
    "relevancescore": "relevance",
    "screening": "screening",
    "screeningresult": "screening",
    "screeningdecision": "relevance",
    "screeningrationale": "relevance",
    "selectionbasis": "screening",
    "inclusioncriteria": "screening",
    "ranking": "ranking",
    "ranked": "ranking",
    "rankedcandidates": "ranking",
    "orderedcandidates": "ranking",
    "orderedresults": "ranking",
    "sortorder": "ranking",
    "sorting": "ranking",
}

# Keys the adapter may carry into a contract-declared array item even though the
# item schema does not name them. Only applied when the schema allows
# additional properties; an explicit ``additionalProperties: false`` wins.
SUPPLEMENTARY_ITEM_KEYS = ("relevance",)


def _ctx_lookup(context):
    if not isinstance(context, dict):
        return {}
    return {norm_key(k): k for k in context}


def _compact(value, limit=1200):
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    text = norm_space(text)
    return text[:limit] + ("…" if len(text) > limit else "")


def _summary_text(substantive):
    counts = substantive.get("counts", {})
    cov = substantive.get("coverage", {})
    gaps = cov.get("gaps", [])
    failed = [g["source_id"] for g in gaps if g.get("type") == "source_failure"]
    text = (
        "Bounded local-snapshot federated search result for case %s. "
        "%d source record(s) from %d source(s) normalized into %d distinct "
        "cluster(s); %d cluster(s) auto-merged, %d cluster(s) under manual "
        "duplicate review. %d malformed record(s) retained. %d bounded gap(s) "
        "reported. No network request was made and no global recall is claimed."
        % (
            substantive.get("case_id"),
            counts.get("source_records", 0),
            len(cov.get("sources_present", [])),
            counts.get("clusters", 0),
            counts.get("auto_merged_clusters", 0),
            counts.get("manual_review_clusters", 0),
            counts.get("malformed_records", 0),
            len(gaps),
        )
    )
    if failed:
        text += " Failed source(s): %s." % ", ".join(failed)
    return text


def _evidence_list(substantive):
    out = []
    for cluster in substantive.get("cluster_details", []):
        for p in cluster.get("provenance", []):
            item = {
                "cluster_id": cluster.get("cluster_id"),
                "record_id": p.get("record_id"),
                "source_id": p.get("source_id"),
                "pointer": p.get("pointer"),
            }
            if item not in out:
                out.append(item)
    for src in substantive.get("sources", []):
        item = {"source_id": src.get("source_id"), "pointer": src.get("pointer"),
                "records": src.get("records"), "status": src.get("status")}
        if item not in out:
            out.append(item)
    # Screening/ranking evidence is appended (never reordered or rewritten):
    # the reviewer can re-check why a cluster entered or left the candidate set.
    screening = substantive.get("screening") or {}
    for entry in screening.get("ranking", {}).get("ordered", []):
        rel = (screening.get("per_cluster") or {}).get(entry.get("cluster_id")) or {}
        out.append({
            "kind": "screening_decision",
            "cluster_id": entry.get("cluster_id"),
            "rank": entry.get("rank"),
            "score": entry.get("score"),
            "screening_decision": entry.get("screening_decision"),
            "screening_rationale": rel.get("screening_rationale"),
            "term_evidence": rel.get("term_evidence") or [],
            "policy_version": screening.get("screening_version"),
        })
    for cid in sorted(screening.get("per_cluster") or {}):
        rel = screening["per_cluster"][cid]
        if rel.get("screening_decision") not in ("exclude", "unscored"):
            continue
        out.append({
            "kind": "screening_decision",
            "cluster_id": cid,
            "rank": None,
            "score": rel.get("score"),
            "screening_decision": rel.get("screening_decision"),
            "screening_reason": rel.get("screening_reason"),
            "screening_rationale": rel.get("screening_rationale"),
            "unmatched_terms": rel.get("unmatched_terms") or [],
            "policy_version": screening.get("screening_version"),
        })
    return out


def _uncertainty_object(substantive):
    conflicts = []
    manual = []
    malformed = []
    for u in substantive.get("uncertainties", []):
        if u.get("type") == "field_conflict":
            conflicts.append(u)
        elif u.get("type") == "manual_duplicate_review":
            manual.append(u)
        elif u.get("type") in {"malformed_record", "low_information_record"}:
            malformed.append(u)
    return {
        "conflicts": conflicts,
        "manual_review": manual,
        "malformed_or_low_information": malformed,
        "gaps": substantive.get("coverage", {}).get("gaps", []),
        "limitations": substantive.get("limitations", []),
        "zero_results": any(u.get("type") == "zero_results"
                            for u in substantive.get("uncertainties", [])),
        "run_issues": substantive.get("run_issues", []),
        "screening": _screening_uncertainty(substantive),
        "query_term_omissions": (substantive.get("screening", {})
                                 or {}).get("omissions", []),
    }


def _screening_uncertainty(substantive):
    screening = substantive.get("screening") or {}
    if not screening:
        return {}
    return {
        "defined": (screening.get("query") or {}).get("defined", False),
        "definition_source": (screening.get("query") or {}).get("definition_source"),
        "decisions": screening.get("decisions", {}),
        "borderline_or_unscored": [
            cid for cid, rel in (screening.get("per_cluster") or {}).items()
            if rel.get("screening_decision") in ("borderline", "unscored")],
        "note": screening.get("scope_statement"),
        "policy_version": screening.get("screening_version"),
    }


def _semantic_value(semantic, substantive, context):
    ctx = context if isinstance(context, dict) else {}
    if semantic == "case_id":
        return substantive.get("case_id")
    if semantic == "status":
        return substantive.get("status")
    if semantic == "summary":
        return _summary_text(substantive)
    if semantic == "result":
        screening = substantive.get("screening") or {}
        return {
            "research_question": substantive.get("research_question"),
            "counts": substantive.get("counts"),
            "clusters": substantive.get("clusters", []),
            "ranked_candidates": (screening.get("ranking") or {}).get("ordered", []),
            "screening": {
                "screening_version": screening.get("screening_version"),
                "query": screening.get("query"),
                "policy": screening.get("policy"),
                "decisions": screening.get("decisions"),
                "ranking": {
                    "basis": (screening.get("ranking") or {}).get("basis"),
                    "ordered": (screening.get("ranking") or {}).get("ordered", []),
                    "note": (screening.get("ranking") or {}).get("note"),
                },
                "term_coverage": screening.get("term_coverage", []),
                "omissions": screening.get("omissions", []),
                "excluded_or_unscored": screening.get("excluded_or_unscored", []),
                "scope_statement": screening.get("scope_statement"),
            },
            "coverage_summary": {
                "requested_sources": substantive.get("coverage", {}).get(
                    "requested_sources", []),
                "sources_present": substantive.get("coverage", {}).get(
                    "sources_present", []),
                "gaps": substantive.get("coverage", {}).get("gaps", []),
            },
        }
    if semantic == "screening":
        return substantive.get("screening", {})
    if semantic == "ranking":
        return (substantive.get("screening") or {}).get("ranking", {}).get(
            "ordered", [])
    if semantic == "relevance":
        if isinstance(ctx.get("relevance"), dict):
            return ctx["relevance"]
        # No per-cluster context (top-level field): expose the screening block so
        # the declared name still resolves to real computed content.
        return substantive.get("screening", {})
    if semantic == "candidates":
        return substantive.get("clusters", [])
    if semantic == "cluster_details":
        return substantive.get("cluster_details", [])
    if semantic == "evidence":
        return _evidence_list(substantive)
    if semantic == "uncertainty":
        return _uncertainty_object(substantive)
    if semantic == "conflicts":
        return [u for u in substantive.get("uncertainties", [])
                if u.get("type") == "field_conflict"]
    if semantic == "changes":
        return substantive.get("changes", [])
    if semantic == "coverage":
        return substantive.get("coverage", {})
    if semantic == "query_plans":
        return substantive.get("query_plans", {}).get("plans", [])
    if semantic == "deduplication":
        return substantive.get("deduplication", {})
    if semantic == "review":
        return substantive.get("deduplication", {}).get("review_pairs", [])
    if semantic == "failures":
        return substantive.get("failures", [])
    if semantic == "counts":
        return substantive.get("counts", {})
    if semantic == "method":
        return ("Normalize source records, plan per-source descriptive queries, "
                "deduplicate by identifiers then explainable fuzzy scoring, merge "
                "with per-field winners and alternatives, screen and rank the "
                "merged clusters against the declared query terms with per-term "
                "pointers, report bounded coverage, and degrade honestly when a "
                "source fails.")
    if semantic == "artifacts":
        return ["result.json", "substantive_result.json", "contract_mapping.json",
                "query_plans.json", "coverage_report.json", "screening.json",
                "imports.json", "materials.json", "provenance_ledger.jsonl",
                "source_records.jsonl", "clusters.jsonl", "run_manifest.json"]
    if semantic == "provenance_ledger":
        provenance = substantive.get("provenance", {})
        return {
            "artifact": provenance.get("artifact", "provenance_ledger.jsonl"),
            "row_count": provenance.get("row_count", 0),
            "truncated": provenance.get("truncated", False),
            "chain": provenance.get("chain", []),
            "note": provenance.get("note", ""),
        }
    if semantic == "materials":
        return [{
            "material_id": m.get("material_id"),
            "path": m.get("path"),
            "format": m.get("format"),
            "status": m.get("status"),
            "records": m.get("records"),
            "sha256": m.get("sha256"),
        } for m in substantive.get("materials", [])]
    if semantic == "research_question":
        return substantive.get("research_question")
    if semantic == "imports":
        return substantive.get("imports", {})
    if semantic == "merge_confidence":
        if ctx.get("review_status") == "manual_review":
            return "low"
        if ctx.get("conflicts"):
            return "low"
        if ctx.get("merge_decision") == "auto_merge":
            return "high"
        return "medium"
    if semantic == "merge_decision":
        return ctx.get("merge_decision")
    if semantic == "review_status":
        return ctx.get("review_status")
    if semantic == "cluster_id":
        return ctx.get("cluster_id")
    if semantic == "record_ids":
        return ctx.get("record_ids")
    if semantic == "source_ids":
        return ctx.get("source_ids")
    if semantic == "abstract_available":
        return ctx.get("abstract_available")
    if semantic in {"title", "doi", "pmid", "pmcid", "arxiv", "authors",
                    "year", "venue", "type", "flags", "relations"}:
        return ctx.get(semantic)
    return None


def resolve_value(name, context, substantive):
    """Resolve a field name against the item context first, then semantics."""
    nk = norm_key(name)
    cmap = _ctx_lookup(context)
    if nk in cmap:
        return context[cmap[nk]], "context", "high"
    if isinstance(context, dict):
        if nk in {"sources", "source", "databases"} and "source_ids" in context:
            return context["source_ids"], "context:source_ids", "high"
        if nk in {"identifier", "identifiers"} and "doi" in context:
            return context["doi"], "context:doi", "high"
        if nk in {"evidence", "provenance", "locators"} and "provenance" in context:
            return context["provenance"], "context:provenance", "high"
    # direct sibling aliases inside a cluster item
    for alias in ("source_ids", "record_ids", "merge_decision", "review_status",
                  "cluster_id", "provenance", "conflicts", "uncertainties",
                  "abstract_available"):
        if nk == norm_key(alias) and isinstance(context, dict) and alias in context:
            return context[alias], "context", "high"
    semantic = SEMANTIC_ALIASES.get(nk)
    if semantic:
        return _semantic_value(semantic, substantive, context), "semantic:" + semantic, "high"
    # fuzzy semantic: "candidate_papers" -> candidates
    for key in sorted(SEMANTIC_ALIASES, key=len, reverse=True):
        if key in nk:
            semantic = SEMANTIC_ALIASES[key]
            return _semantic_value(semantic, substantive, context), \
                "fuzzy_semantic:" + semantic, "medium"
    return None, "unmapped", "low"


def expected_types(desc):
    if isinstance(desc, str):
        return []
    if not isinstance(desc, dict):
        return []
    t = desc.get("type")
    if isinstance(t, str):
        return [t]
    if isinstance(t, list):
        return [x for x in t if isinstance(x, str)]
    return []


def coerce(value, types, desc):
    if not types:
        return value, None
    enum = desc.get("enum") if isinstance(desc, dict) else None
    if isinstance(enum, list) and enum and value is not None:
        if value not in enum:
            # map run status explicitly; otherwise preserve the value and flag.
            mapped = None
            if isinstance(value, str):
                low = value.lower()
                for candidate in enum:
                    if isinstance(candidate, str) and candidate.lower() == low:
                        mapped = candidate
                        break
            if mapped is not None:
                value = mapped
    if value is None:
        return None, "missing_value_preserved_as_null"
    t = types[0]
    if "null" in types and value is None:
        return None, None
    try:
        if t in ("array", "list"):
            if isinstance(value, list):
                return value, None
            if value is None:
                return [], None
            return [value], None
        if t == "object":
            if isinstance(value, dict):
                return value, None
            if value is None:
                return {}, None
            return {"value": value}, None
        if t == "string":
            if isinstance(value, str):
                return value, None
            if isinstance(value, (list, dict)):
                return _compact(value), None
            return str(value) if value is not None else "", None
        if t == "integer":
            if isinstance(value, bool):
                return int(value), None
            if isinstance(value, (int, float)):
                return int(value), None
            return 0, "non_numeric_fallback_zero"
        if t == "number":
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value), None
            return 0.0, "non_numeric_fallback_zero"
        if t == "boolean":
            return bool(value), None
        if t == "null":
            return None, None
    except (TypeError, ValueError) as exc:
        return None, "coercion_failed:%s" % exc
    return value, None


def map_object(fields, required, context, substantive, path, mapping,
               deferred=None):
    out = {}
    for name, desc in fields:
        child_path = path + "/" + name
        value, source, confidence = resolve_value(name, context, substantive)
        child_desc = desc if isinstance(desc, dict) else {}
        types = expected_types(child_desc)
        if types and types[0] in ("array", "list") and isinstance(value, dict) \
                and source in {"semantic:result", "fuzzy_semantic:result"}:
            value = value.get("clusters", [])
        if isinstance(child_desc, dict) and child_desc.get("properties"):
            base = value
            if isinstance(base, dict) and isinstance(base.get("by_source"), dict):
                base = {**base, **base["by_source"]}
            if isinstance(base, dict):
                nested = map_object(
                    list(child_desc["properties"].items()),
                    child_desc.get("required", []), base, substantive,
                    child_path, mapping, deferred)
                # Declared source objects that are absent locally get a clear,
                # non-fabricated gap object rather than a bare null.
                for prop_name, prop_desc in child_desc["properties"].items():
                    if prop_name not in nested or nested.get(prop_name) is not None:
                        continue
                    if isinstance(prop_desc, dict) and prop_desc.get("type") == "object":
                        nested[prop_name] = {
                            "status": "not_supplied",
                            "records": 0,
                            "note": "declared source is absent from the local snapshot",
                        }
                        mapping.append({
                            "path": child_path + "/" + prop_name,
                            "field": prop_name,
                            "resolution": "declared_source_absent",
                            "confidence": "medium",
                            "requested_type": ["object"],
                            "note": "explicit gap object; no records were inferred",
                        })
                value = nested
            else:
                value, _ = coerce(value, expected_types(child_desc), child_desc)
        elif isinstance(child_desc, dict) and isinstance(child_desc.get("items"), dict) \
                and child_desc["items"].get("properties"):
            item_desc = child_desc["items"]
            items = value if isinstance(value, list) else ([] if value is None else [value])
            item_allow_extra = item_desc.get("additionalProperties", True) is not False
            mapped_items = []
            for idx, item in enumerate(items):
                item_ctx = item if isinstance(item, dict) else {"value": item}
                mapped_item = map_object(
                    list(item_desc["properties"].items()),
                    item_desc.get("required", []), item_ctx, substantive,
                    child_path + "/items/%d" % idx, mapping, deferred)
                # A declared item schema describes the minimum the case asks
                # for. When it permits additional properties, carry the
                # screening record through so the ranking basis stays attached
                # to the paper it explains. An explicit
                # ``additionalProperties: false`` is honoured instead.
                if item_allow_extra and isinstance(item, dict):
                    for extra in SUPPLEMENTARY_ITEM_KEYS:
                        if extra in item and extra not in mapped_item:
                            mapped_item[extra] = item[extra]
                            # Deferred so the baseline mapping entries keep
                            # their original order and indices.
                            target = deferred if deferred is not None else mapping
                            target.append({
                                "path": child_path + "/items/%d/%s" % (idx, extra),
                                "field": extra,
                                "resolution": "item_supplementary_passthrough",
                                "confidence": "high",
                                "requested_type": [],
                                "note": ("declared item schema allows additional "
                                         "properties; screening evidence kept "
                                         "attached to the record"),
                            })
                mapped_items.append(mapped_item)
            value = mapped_items
        else:
            coerced, note = coerce(value, expected_types(child_desc), child_desc)
            if note == "missing_value_preserved_as_null":
                mapping.append({
                    "path": child_path,
                    "field": name,
                    "resolution": source,
                    "confidence": "high",
                    "requested_type": expected_types(child_desc),
                    "note": "source value is missing/unknown; preserved as null "
                            "instead of fabricating a value",
                })
            elif note:
                confidence = "low"
            value = coerced
        if confidence != "high":
            mapping.append({
                "path": child_path,
                "field": name,
                "resolution": source,
                "confidence": confidence,
                "requested_type": expected_types(child_desc),
                "note": ("type-compatible substantive fallback" if source == "unmapped"
                         else "semantic mapping"),
            })
        out[name] = value
    for name in required:
        if name not in out:
            value, source, confidence = resolve_value(name, context, substantive)
            out[name] = value
            mapping.append({
                "path": path + "/" + name,
                "field": name,
                "resolution": source,
                "confidence": "low",
                "requested_type": [],
                "note": "required field absent from properties; added with fallback",
            })
    return out


def parse_contract(contract):
    if contract is None:
        return None
    if isinstance(contract, str):
        return {"unsupported": "contract is a string description"}
    if isinstance(contract, list):
        fields = []
        required = []
        for item in contract:
            if isinstance(item, str):
                fields.append((item, {}))
                required.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("id")
                if name:
                    fields.append((str(name), item))
                    if item.get("required", True):
                        required.append(str(name))
        return {"fields": fields, "required": required,
                "additional": True, "raw": contract}
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            fields = list(contract["properties"].items())
            required = [str(x) for x in contract.get("required", []) if isinstance(x, str)]
            return {"fields": fields, "required": required,
                    "additional": contract.get("additionalProperties", True),
                    "raw": contract}
        if isinstance(contract.get("fields"), dict):
            fields = list(contract["fields"].items())
            required = [str(x) for x in contract.get("required", []) if isinstance(x, str)]
            return {"fields": fields, "required": required,
                    "additional": contract.get("additionalProperties", True),
                    "raw": contract}
        if isinstance(contract.get("fields"), list):
            parsed = parse_contract(contract["fields"])
            if parsed:
                parsed["additional"] = contract.get("additionalProperties", True)
                parsed["raw"] = contract
            return parsed
        # A plain map of field name -> type/description is ambiguous but usable.
        value_keys = {"type", "description", "title", "enum", "items", "properties"}
        if contract and not (set(contract) & value_keys):
            fields = [(str(k), v if isinstance(v, dict) else {})
                      for k, v in contract.items()]
            return {"fields": fields, "required": [str(k) for k in contract],
                    "additional": True, "raw": contract}
        return {"unsupported": "unrecognized contract shape"}
    return {"unsupported": "contract is not an object, list, or string"}


def default_result(substantive):
    screening = substantive.get("screening") or {}
    return {
        "case_id": substantive.get("case_id"),
        "status": substantive.get("status"),
        "result": {
            "research_question": substantive.get("research_question"),
            "counts": substantive.get("counts"),
            "clusters": substantive.get("clusters", []),
            "ranked_candidates": (screening.get("ranking") or {}).get("ordered", []),
            "screening": {
                "screening_version": screening.get("screening_version"),
                "query": screening.get("query"),
                "policy": screening.get("policy"),
                "decisions": screening.get("decisions"),
                "term_coverage": screening.get("term_coverage", []),
                "omissions": screening.get("omissions", []),
                "excluded_or_unscored": screening.get("excluded_or_unscored", []),
                "scope_statement": screening.get("scope_statement"),
            },
            "coverage_summary": {
                "requested_sources": substantive.get("coverage", {}).get(
                    "requested_sources", []),
                "sources_present": substantive.get("coverage", {}).get(
                    "sources_present", []),
                "gaps": substantive.get("coverage", {}).get("gaps", []),
            },
        },
        "evidence": _evidence_list(substantive),
        "uncertainty": _uncertainty_object(substantive),
        "changes": substantive.get("changes", []),
        "artifacts": {
            "substantive_result": "substantive_result.json",
            "coverage_report": "coverage_report.json",
            "query_plans": "query_plans.json",
            "screening": "screening.json",
            "provenance_ledger": "provenance_ledger.jsonl",
            "materials": "materials.json",
            "source_records": "source_records.jsonl",
            "clusters": "clusters.jsonl",
            "run_manifest": "run_manifest.json",
        },
    }


def adapt_result(substantive, contract):
    mapping = {
        "contract_present": contract is not None,
        "contract_shape": type(contract).__name__ if contract is not None else None,
        "fields": [],
        "mapping_status": "mapped",
        "notes": [],
    }
    if contract is None:
        mapping["mapping_status"] = "absent"
        mapping["notes"].append("No output_contract was supplied; used the Skill's default schema.")
        return {"result": default_result(substantive), "mapping": mapping,
                "mapping_status": "mapped"}

    parsed = parse_contract(contract)
    if not parsed or parsed.get("unsupported"):
        mapping["mapping_status"] = "unsupported"
        mapping["notes"].append(parsed.get("unsupported") if parsed
                                else "contract could not be parsed")
        mapping["notes"].append(
            "Preserved a substantive result artifact; contract-shaped output "
            "could not be guaranteed.")
        result = default_result(substantive)
        result["contract_mapping_note"] = mapping["notes"]
        return {"result": result, "mapping": mapping,
                "mapping_status": "unsupported"}

    fields = parsed["fields"]
    required = parsed["required"]
    if not fields:
        mapping["mapping_status"] = "unsupported"
        mapping["notes"].append("contract declares no fields")
        return {"result": default_result(substantive), "mapping": mapping,
                "mapping_status": "unsupported"}

    # Top-level context exposes substantive keys; semantic resolution fills the rest.
    deferred = []
    result = map_object(fields, required, substantive, substantive, "",
                        mapping["fields"], deferred)
    if deferred:
        mapping["fields"].extend(deferred)

    # case_id is required by the runtime even if the contract omitted it.
    if "case_id" not in result:
        result = {"case_id": substantive.get("case_id"), **result}
        mapping["notes"].append(
            "Added case_id because the runtime requires the exact input identifier.")

    # If additionalProperties is false, keep only declared fields plus case_id.
    if parsed.get("additional") is False:
        allowed = {name for name, _ in fields} | {"case_id"}
        result = {k: v for k, v in result.items() if k in allowed}

    low = [m for m in mapping["fields"] if m["confidence"] == "low"]
    medium = [m for m in mapping["fields"] if m["confidence"] == "medium"]
    if low:
        mapping["mapping_status"] = "partial"
        mapping["notes"].append(
            "%d field(s) used a documented substantive fallback." % len(low))
    elif medium:
        mapping["mapping_status"] = "partial"
        mapping["notes"].append(
            "%d field(s) used a fuzzy semantic mapping." % len(medium))
    else:
        mapping["mapping_status"] = "mapped"

    mapping["required_fields"] = required
    mapping["declared_fields"] = [name for name, _ in fields]
    mapping["extra_keys_allowed"] = parsed.get("additional", True)
    return {"result": result, "mapping": mapping,
            "mapping_status": mapping["mapping_status"]}
