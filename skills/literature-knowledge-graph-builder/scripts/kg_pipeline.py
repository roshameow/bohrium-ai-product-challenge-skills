#!/usr/bin/env python3
"""kg_pipeline.py - one-command literature knowledge graph build.

  python3 kg_pipeline.py --input /input --work /app/work --output /app/output

Steps (all deterministic, standard library only, no network):
  1. inventory the supplied material (files, case.json, corpus manifest, JATS/JSON
     paragraphs, paragraph IDs) -> inventory.json
  2. ingest an optional Agent claims ledger (`--claims`, every claim needs
     source_id + paragraph_id + verbatim quote) and/or run conservative
     cue-based auto extraction
  3. build the graph: same-paper alias merge, cross-paper candidate alignment,
     non-merge conflicts, condition-split edges, per-item evidence
  4. execute >= 3 real queries (entity lookup / relation / neighbourhood /
     alignment-conflict / undetermined) plus any Agent-supplied queries
  5. write /app/output/{result.json, summary.md, graph.json, inventory.json,
     queries.json} and /app/work/{inventory.json, extract-report.json,
     build-report.json, auto-candidates.json, claims-template.json, readback.json}

Advisory only: this entry point ALWAYS exits 0.  A missing input directory,
unreadable JSON or zero paragraphs produce an honest status in result.json
(unable_to_judge / insufficient_evidence) with reasons - never a refusal.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import kgcore as C  # noqa: E402
import kg_extract as X  # noqa: E402
import kg_build as B  # noqa: E402
import kg_query as Q  # noqa: E402

PIPELINE_VERSION = "literature-knowledge-graph/1.0.0"
STATUSES = ["answered", "partial", "insufficient_evidence", "unable_to_judge"]


def _dig(obj, path):
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def extract_case_id(case, fallback):
    if isinstance(case, dict):
        for key in ("case_id", "caseId", "caseID"):
            v = case.get(key)
            if isinstance(v, (str, int)) and str(v).strip():
                return str(v).strip()
        for container in ("case", "meta", "metadata", "input"):
            sub = case.get(container)
            if isinstance(sub, dict):
                for key in ("case_id", "caseId", "id"):
                    v = sub.get(key)
                    if isinstance(v, (str, int)) and str(v).strip():
                        return str(v).strip()
        v = case.get("id")
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return fallback


def extract_contract_fields(case):
    """Return the list of output_contract field names declared by case.json."""
    if not isinstance(case, dict):
        return []
    oc = case.get("output_contract") or case.get("outputContract")
    if oc is None:
        # a contract may be declared under a nested "output" / "schema" block
        for key in ("output", "contract"):
            sub = case.get(key)
            if isinstance(sub, dict) and ("output_contract" in sub or "required" in sub):
                oc = sub.get("output_contract") or sub
                break
    names = []
    if isinstance(oc, dict):
        props = oc.get("properties")
        if isinstance(props, dict) and props:
            names = list(props.keys())
        elif isinstance(oc.get("required"), list) and oc.get("required"):
            names = [str(x) for x in oc["required"]]
        elif isinstance(oc.get("fields"), (list, dict)):
            f = oc["fields"]
            names = list(f.keys()) if isinstance(f, dict) else [
                str(x.get("name") if isinstance(x, dict) else x) for x in f]
        elif oc and not any(k in oc for k in ("type", "$schema", "additionalProperties", "description")):
            names = list(oc.keys())
    elif isinstance(oc, list):
        names = [str(x.get("name") if isinstance(x, dict) else x) for x in oc]
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


def fill_contract_fields(result, contract_fields, policy, decisions):
    """Ensure every field declared by output_contract exists in result.json."""
    mapping = policy.get("contract_field_map", {})
    fallbacks = policy.get("contract_keyword_fallbacks", [])
    filled = []
    unmapped = []
    for field in contract_fields:
        if field in result:
            filled.append({"field": field, "source": "native"})
            continue
        target = mapping.get(field)
        source = "contract_field_map"
        if not target:
            low = field.casefold()
            for kw, tgt in fallbacks:
                if kw in low:
                    target = tgt
                    source = "contract_keyword_fallback:" + kw
                    break
        value = _dig(result, target) if target else None
        if target and value is not None:
            result[field] = value
            filled.append({"field": field, "source": source, "target": target})
            decisions.append(C.decision(
                "CONTRACT_FIELD_MAPPED", "output_contract.%s" % field, field, target,
                "declared output_contract field filled from %s (%s)" % (target, source)))
        else:
            result[field] = {
                "unmapped": True,
                "note": "no dedicated pipeline field for this declared output_contract name; see summary/graph/evidence",
                "status": result.get("status"),
                "see": ["summary", "graph", "evidence", "uncertainty"],
            }
            unmapped.append(field)
            decisions.append(C.decision(
                "CONTRACT_FIELD_UNMAPPED", "output_contract.%s" % field, field,
                "a native result field or a declared contract_field_map entry",
                "field is present in result.json with an explicit pointer instead of a fabricated value"))
    return filled, unmapped


def _rel_counts(edges):
    counts = {}
    for e in edges:
        counts[e.get("type")] = counts.get(e.get("type"), 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0]))))


def _abstention_reasons(abstentions):
    counts = {}
    for a in abstentions:
        r = str(a.get("reason") or "unknown")
        counts[r] = counts.get(r, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def build_summary_markdown(case_id, status, status_reason, graph, queries, decisions,
                           limitations, evidence_meta):
    m = graph.get("measured", {})
    lines = []
    lines.append("# Literature Knowledge Graph — result summary")
    lines.append("")
    lines.append("- case_id: `%s`" % case_id)
    lines.append("- status: **%s** — %s" % (status, status_reason))
    lines.append("- skill: %s %s" % (graph.get("skill", {}).get("name"), graph.get("skill", {}).get("version")))
    lines.append("- schema: %s" % graph.get("schema"))
    lines.append("")
    lines.append("## Measured counts (from the built graph)")
    lines.append("")
    lines.append("| measure | value |")
    lines.append("|-|-|")
    for k in ("sources_read", "paragraphs_read", "entity_candidates", "nodes", "edges",
              "direct_edges", "cited_or_indirect_edges", "abstentions", "merge_records",
              "alignment_candidates", "non_merge_records", "conflict_records",
              "condition_split_records", "evidence_refs", "evidence_items_verified"):
        if k in m:
            lines.append("| %s | %s |" % (k, m.get(k)))
    lines.append("")
    lines.append("## Sources")
    lines.append("")
    lines.append("| source_id | title | paragraphs |")
    lines.append("|-|-|-|")
    for s in graph.get("sources") or []:
        lines.append("| `%s` | %s | %s |" % (
            s.get("source_id"), str(s.get("title") or "(no title declared)").replace("|", "/"),
            s.get("paragraph_count")))
    lines.append("")
    rel = _rel_counts(graph.get("edges") or [])
    lines.append("## Nodes / edges by relation type")
    lines.append("")
    node_types = {}
    for n in graph.get("nodes") or []:
        node_types[n.get("type")] = node_types.get(n.get("type"), 0) + 1
    lines.append("- node types: " + (", ".join("%s=%d" % kv for kv in sorted(node_types.items())) or "(none)"))
    lines.append("- relation types: " + (", ".join("%s=%d" % kv for kv in rel.items()) or "(none)"))
    lines.append("")
    lines.append("## Executed queries")
    lines.append("")
    lines.append("| id | kind | question | status | evidence refs |")
    lines.append("|-|-|-|-|-|")
    for q in queries:
        lines.append("| %s | %s | %s | %s | %d |" % (
            q.get("query_id"), q.get("kind"), str(q.get("question")).replace("|", "/"),
            q.get("status"), len(q.get("evidence") or [])))
    lines.append("")
    lines.append("## Cross-paper alignment and conflicts")
    lines.append("")
    ac = graph.get("alignment_candidates") or []
    nm = graph.get("non_merge_records") or []
    cf = graph.get("conflict_records") or []
    lines.append("- alignment candidates: %d" % len(ac))
    for a in ac[:8]:
        lines.append("  - `%s` (%s) vs `%s` (%s): %s — %s" % (
            a.get("term_a"), a.get("source_a"), a.get("term_b"), a.get("source_b"),
            a.get("decision"), ", ".join(a.get("reasons") or [])))
    lines.append("- non-merge records: %d" % len(nm))
    for a in nm[:8]:
        lines.append("  - `%s` vs `%s`: not merged — %s" % (
            a.get("term_a"), a.get("term_b"), ", ".join(a.get("reasons") or [])))
    lines.append("- conflict records: %d" % len(cf))
    for c in cf[:8]:
        lines.append("  - %s `%s` (%s / %s): %s — %s" % (
            c.get("type"), c.get("term"), c.get("source_a"), c.get("source_b"),
            c.get("decision"), ", ".join(c.get("reasons") or [])))
    lines.append("")
    lines.append("## Undetermined items (abstentions with reasons)")
    lines.append("")
    reasons = _abstention_reasons(graph.get("abstentions") or [])
    lines.append("- by reason: " + (", ".join("%s=%d" % kv for kv in reasons.items()) or "(none)"))
    for a in (graph.get("abstentions") or [])[:8]:
        lines.append("  - %s: %s — %s" % (a.get("abstention_id"), a.get("reason"), str(a.get("candidate"))[:120]))
    lines.append("")
    lines.append("## Evidence and boundaries")
    lines.append("")
    lines.append("- locator kind: %s" % evidence_meta.get("locator_note"))
    lines.append("- verified evidence items: %s / %s" % (
        evidence_meta.get("verified_items"), evidence_meta.get("total_items")))
    lines.append("- quote verification modes: %s" % json.dumps(evidence_meta.get("match_modes") or {},
                                                              ensure_ascii=False, sort_keys=True))
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for lim in limitations:
        lines.append("- %s" % lim)
    lines.append("")
    lines.append("## Decisions recorded")
    lines.append("")
    for d in decisions[:12]:
        lines.append("- %s: field=%s offending=%s limit=%s" % (
            d.get("code"), d.get("field"), str(d.get("offending_value"))[:60], str(d.get("limit"))[:80]))
    if len(decisions) > 12:
        lines.append("- ... %d more in result.json `decisions`" % (len(decisions) - 12))
    lines.append("")
    return "\n".join(lines)


def _evidence_meta(graph):
    items = []
    for n in graph.get("nodes") or []:
        items.extend(n.get("evidence") or [])
    for e in graph.get("edges") or []:
        items.extend(e.get("evidence") or [])
    modes = {}
    for ev in items:
        mode = str(ev.get("match_mode") or "unknown")
        modes[mode] = modes.get(mode, 0) + 1
    return {
        "total_items": len(items),
        "verified_items": sum(1 for ev in items if ev.get("quote_verified")),
        "match_modes": dict(sorted(modes.items())),
        "locator_note": "organiser paragraph IDs from the supplied material (JATS <p id> or declared paragraph_id); NO PDF page numbers exist in this package",
    }


def _artifacts_block(output_dir, names, skip=("result.json",)):
    out = {}
    for name in names:
        p = pathlib.Path(output_dir) / name
        if name in skip:
            out[name] = {"path": name, "written_last": True}
            continue
        if p.exists():
            out[name] = {"path": name, "bytes": p.stat().st_size,
                         "sha256_12": C.sha256_file(p)[:12]}
        else:
            out[name] = {"path": name, "missing": True}
    return out


def _candidate_template(auto_result, graph):
    """A structure template + auto candidates the Agent can review or extend."""
    ents = []
    seen = set()
    for e in auto_result.get("entities") or []:
        k = (e.get("source_id"), e.get("paragraph_id"), e.get("type"), C.label_key(e.get("label")))
        if k in seen:
            continue
        seen.add(k)
        ents.append({
            "label": e.get("label"), "type": e.get("type"),
            "aliases": e.get("aliases") or [],
            "source_id": e.get("source_id"), "paragraph_id": e.get("paragraph_id"),
            "quote": e.get("quote"), "attribution": e.get("attribution"),
            "conditions": e.get("conditions") or [],
            "basis": "auto:" + str(e.get("basis")),
        })
    rels = []
    seen_r = set()
    for r in auto_result.get("relations") or []:
        k = (r.get("source_id"), r.get("paragraph_id"), r.get("type"),
             C.label_key(r.get("subject_label")), C.label_key(r.get("object_label")))
        if k in seen_r:
            continue
        seen_r.add(k)
        rels.append({
            "type": r.get("type"), "subject": r.get("subject_label"),
            "object": r.get("object_label"),
            "source_id": r.get("source_id"), "paragraph_id": r.get("paragraph_id"),
            "quote": r.get("quote"), "attribution": r.get("attribution"),
            "evidence_strength": r.get("evidence_strength"),
            "value": r.get("value"), "unit": r.get("unit"),
            "conditions": r.get("conditions") or [],
            "basis": "auto:" + str(r.get("basis")),
        })
    return {
        "note": "Template for an Agent-authored claims ledger. Pass with --claims <path>. "
                "Every entity/relation MUST carry source_id, paragraph_id and an exact quote; "
                "unverifiable claims become abstentions with reasons, never edges.",
        "entities": ents,
        "relations": rels,
        "alignments": [
            {"term_a": "Term in paper A", "source_a": "<source_id>", "quote_a": "<verbatim short quote>",
             "paragraph_a": "<paragraph_id>", "term_b": "Term in paper B", "source_b": "<source_id>",
             "quote_b": "<verbatim short quote>", "paragraph_b": "<paragraph_id>",
             "decision": "candidate_same_concept | candidate_merge | merge | not_merged | distinct_conflict",
             "basis": "why", "conditions_a": [], "conditions_b": [], "type_a": "Material", "type_b": "Material"}
        ],
        "abstentions": [
            {"candidate": "relation that cannot be determined", "reason": "why it is undetermined",
             "source_id": "<source_id>", "paragraph_id": "<paragraph_id>",
             "field": "relation", "limit": "what evidence would be required"}
        ],
    }


def run_pipeline(input_dir, work_dir, output_dir, case_path=None, claims_path=None,
                 prior_graph_path=None, queries_path=None, policy_path=None,
                 no_auto=False):
    policy = C.load_policy(policy_path)
    inp = pathlib.Path(input_dir)
    work = pathlib.Path(work_dir)
    out = pathlib.Path(output_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    decisions = []
    abstentions = []

    # ---------------- 1. inventory ----------------
    disc = C.discover_input(str(inp), policy, case_path=case_path)
    inventory = disc["inventory"]
    case = disc["case"] or {}
    sources = disc["sources"]
    paragraphs = disc["paragraphs"]
    decisions.extend(inventory.get("decisions") or [])
    case_id = extract_case_id(case, fallback=inp.name or "unknown-case")
    contract_fields = extract_contract_fields(case)

    # ---------------- 2. claims + auto extraction ----------------
    if claims_path is None:
        for cand in ("kg-claims.json", "claims.json"):
            p = work / cand
            if p.exists():
                claims_path = str(p)
                break
    claims_obj = C.load_claims_file(claims_path) if claims_path else None
    validated = X.ingest_claims(claims_obj, paragraphs, policy, decisions, abstentions)
    if no_auto:
        auto_result = {"entities": [], "relations": [], "alignments": []}
    else:
        auto_result = X.auto_extract(paragraphs, policy, decisions, abstentions)
    decisions.append(C.decision(
        "EXTRACTION_SOURCES", "claims/auto",
        {"claims_entities": len(validated.get("entities") or []),
         "claims_relations": len(validated.get("relations") or []),
         "claims_alignments": len(validated.get("alignments") or []),
         "auto_entities": len(auto_result.get("entities") or []),
         "auto_relations": len(auto_result.get("relations") or []),
         "auto_enabled": not no_auto},
        "claims ledger and/or deterministic auto cues",
        "counts of validated claim records and auto-extracted candidates"))

    # ---------------- 3. build graph ----------------
    graph = B.build_graph(case_id, sources, paragraphs, validated, auto_result, policy,
                          decisions, abstentions)
    prior_graph = C.read_json(prior_graph_path, None) if prior_graph_path else None
    if isinstance(prior_graph, dict):
        graph = B.merge_prior_graph(graph, prior_graph, policy, decisions)
        decisions.append(C.decision(
            "INCREMENTAL_UPDATE", "prior_graph", prior_graph_path,
            "prior node/edge ids are preserved when the same entity appears again",
            "prior graph merged: matched nodes keep their node_id; unmatched prior nodes/edges are retained"))
    # attach the shared decision list so result and graph never disagree
    graph["decisions"] = decisions
    graph["abstentions"] = abstentions

    # ---------------- 4. queries ----------------
    specs = Q.default_queries(graph, policy)
    if queries_path:
        loaded = C.read_json(queries_path, [])
        if isinstance(loaded, dict):
            loaded = loaded.get("queries") or []
        if isinstance(loaded, list):
            specs = list(loaded) + specs
    queries = Q.execute_queries(graph, specs, policy)
    min_q = int(policy.get("limits", {}).get("min_queries_required", 3))
    if len(queries) < min_q:
        decisions.append(C.decision(
            "QUERY_MIN_NOT_MET", "queries.count", len(queries), min_q,
            "fewer than the required minimum queries were executed; graph may be empty"))

    # ---------------- 5. status + result ----------------
    m = graph.get("measured", {})
    answered_q = sum(1 for q in queries if q.get("status") == "answered")
    partial_q = sum(1 for q in queries if q.get("status") == "partial")
    insufficient_q = sum(1 for q in queries if q.get("status") == "insufficient_evidence")
    if not paragraphs:
        status = "unable_to_judge"
        status_reason = ("no readable paragraph could be read from the input directory; "
                         "the material is missing or unparseable (see decisions)")
    elif not (graph.get("nodes") or []):
        status = "insufficient_evidence"
        status_reason = ("%d paragraph(s) were read but no grounded entity node could be built; "
                         "abstentions record why" % len(paragraphs))
    elif not (graph.get("edges") or []) or answered_q < min(min_q, len(queries)):
        status = "partial"
        status_reason = ("%d node(s) and %d edge(s) built from %d paragraph(s); %d/%d queries answered, "
                         "%d partial, %d insufficient_evidence"
                         % (m.get("nodes", 0), m.get("edges", 0), len(paragraphs),
                            answered_q, len(queries), partial_q, insufficient_q))
    else:
        status = "answered"
        status_reason = ("%d node(s) and %d edge(s) built from %d paragraph(s) in %d source(s); "
                         "%d/%d queries answered; %d abstention record(s) preserved"
                         % (m.get("nodes", 0), m.get("edges", 0), len(paragraphs),
                            m.get("sources_read", 0), answered_q, len(queries),
                            m.get("abstentions", 0)))

    evidence_meta = _evidence_meta(graph)
    limitations = []
    if not paragraphs:
        limitations.append("no readable paragraphs: input directory missing, empty or unparseable")
    if not case:
        limitations.append("no case.json was found; case_id falls back to '%s'" % case_id)
    if len(sources) < 2:
        limitations.append("fewer than two sources: cross-paper alignment/conflict evidence is limited to what was supplied")
    limitations.append("locators are organiser paragraph IDs (JATS <p id> or declared paragraph_id); no PDF page numbers exist in the supplied package")
    limitations.append("inline formulas/sub-superscripts may be linearised in the text layers; the XML files remain for checking")
    limitations.append("no image pixels, supplementary attachments or underlying experimental/clinical data are inferred")
    limitations.append("auto extraction is cue-based and conservative; Agent claims must pass verbatim quote verification and rejected claims are listed as abstentions")
    limitations.append("cross-paper merges require two-sided verified quotes and compatible conditions/types; otherwise nodes stay separate and a conflict/non-merge record is kept")
    limitations.append("abstentions are outputs with reasons, not refusals")

    summary = (
        "case_id=%s; status=%s; sources=%d; paragraphs=%d; nodes=%d; edges=%d; "
        "direct_edges=%d; abstentions=%d; alignments=%d; non_merges=%d; conflicts=%d; "
        "queries=%d (answered=%d)"
        % (case_id, status, m.get("sources_read", 0), m.get("paragraphs_read", 0),
           m.get("nodes", 0), m.get("edges", 0), m.get("direct_edges", 0),
           m.get("abstentions", 0), m.get("alignment_candidates", 0),
           m.get("non_merge_records", 0), m.get("conflict_records", 0),
           len(queries), answered_q)
    )
    summary_md = build_summary_markdown(case_id, status, status_reason, graph, queries,
                                        decisions, limitations, evidence_meta)

    # write non-result artifacts first so their measured sizes can go into result.json
    C.write_json(out / "inventory.json", inventory)
    C.write_json(out / "graph.json", graph)
    C.write_json(out / "queries.json", {"schema": "literature-knowledge-graph/queries-v1",
                                        "case_id": case_id, "query_count": len(queries),
                                        "queries": queries})
    (out / "summary.md").write_text(summary_md + "\n", encoding="utf-8")

    # work artifacts
    C.write_json(work / "inventory.json", inventory)
    C.write_json(work / "extract-report.json", {
        "case_id": case_id,
        "claims_used": pathlib.Path(claims_path).name if claims_path else None,
        "claims_counts": {"entities": len(validated.get("entities") or []),
                          "relations": len(validated.get("relations") or []),
                          "alignments": len(validated.get("alignments") or [])},
        "auto_counts": {"entities": len(auto_result.get("entities") or []),
                        "relations": len(auto_result.get("relations") or [])},
        "auto_enabled": not no_auto,
        "rejected_or_unresolved_records": len(abstentions),
        "decisions": decisions,
    })
    C.write_json(work / "build-report.json", {
        "case_id": case_id, "measured": graph.get("measured", {}),
        "node_count": len(graph.get("nodes") or []), "edge_count": len(graph.get("edges") or []),
        "alignment_candidates": len(graph.get("alignment_candidates") or []),
        "non_merge_records": len(graph.get("non_merge_records") or []),
        "conflict_records": len(graph.get("conflict_records") or []),
        "merge_records": len(graph.get("merge_records") or []),
        "change_records": len(graph.get("change_records") or []),
    })
    C.write_json(work / "auto-candidates.json", {
        "note": "deterministic cue-based candidates; every item carries source_id, paragraph_id and an exact quote",
        "entities": auto_result.get("entities") or [],
        "relations": auto_result.get("relations") or [],
    })
    C.write_json(work / "claims-template.json", _candidate_template(auto_result, graph))
    if claims_path and pathlib.Path(claims_path).exists():
        try:
            C.write_json(work / "claims-used.json", json.loads(pathlib.Path(claims_path).read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass

    evidence_items = []
    for n in graph.get("nodes") or []:
        for ev in n.get("evidence") or []:
            evidence_items.append({
                "item_kind": "node", "item_id": n.get("node_id"), "label": n.get("label"),
                "type": n.get("type"), "source_id": ev.get("source_id"),
                "paragraph_id": ev.get("paragraph_id"), "quote": ev.get("quote"),
                "quote_verified": ev.get("quote_verified"), "locator_kind": ev.get("locator_kind"),
                "attribution": ev.get("attribution"),
            })
    for e in graph.get("edges") or []:
        for ev in e.get("evidence") or []:
            evidence_items.append({
                "item_kind": "edge", "item_id": e.get("edge_id"), "relation": e.get("type"),
                "subject_label": e.get("subject_label"), "object_label": e.get("object_label"),
                "source_id": ev.get("source_id"), "paragraph_id": ev.get("paragraph_id"),
                "quote": ev.get("quote"), "quote_verified": ev.get("quote_verified"),
                "locator_kind": ev.get("locator_kind"), "attribution": ev.get("attribution"),
            })

    files_manifest = _artifacts_block(str(out), policy.get("artifact_files", {}).get("output", []),
                                      skip=("result.json",))
    result = {
        "schema": policy.get("result_schema"),
        "skill": {"name": policy.get("skill_name"), "version": policy.get("skill_version")},
        "pipeline_version": PIPELINE_VERSION,
        "policy_digest": C.policy_digest(policy),
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "summary": summary,
        "summary_markdown": summary_md,
        "graph": graph,
        "nodes": graph.get("nodes") or [],
        "edges": graph.get("edges") or [],
        "queries": queries,
        "evidence": {
            "sources": graph.get("sources") or [],
            "evidence_index": evidence_items,
            "total_evidence_items": len(evidence_items),
            "verified_items": sum(1 for x in evidence_items if x.get("quote_verified")),
            "locator_note": evidence_meta["locator_note"],
        },
        "uncertainty": graph.get("uncertainty") or [],
        "abstentions": graph.get("abstentions") or [],
        "alignments": (
            [dict(a, record_kind="alignment_candidate") for a in (graph.get("alignment_candidates") or [])]
            + [dict(a, record_kind="non_merge") for a in (graph.get("non_merge_records") or [])]
        ),
        "merge_records": graph.get("merge_records") or [],
        "conflicts": (
            [dict(c, record_kind="conflict") for c in (graph.get("conflict_records") or [])]
            + [dict(c, record_kind="condition_split") for c in (graph.get("condition_split_records") or [])]
        ),
        "change_records": graph.get("change_records") or [],
        "limitations": limitations,
        "decisions": decisions,
        "measured": {
            **m,
            "queries_total": len(queries),
            "queries_answered": answered_q,
            "queries_partial": partial_q,
            "queries_insufficient_evidence": insufficient_q,
            "contract_fields_declared": contract_fields,
            "contract_fields_filled": len(contract_fields),
            "claims_used": bool(claims_path),
            "auto_enabled": not no_auto,
        },
        "artifacts": files_manifest,
        "work_dir": str(work),
        "output_dir": str(out),
    }
    filled, unmapped = fill_contract_fields(result, contract_fields, policy, decisions)
    result["measured"]["contract_fields_filled"] = len([f for f in contract_fields if f in result])
    result["contract_mapping"] = {"filled": filled, "unmapped": unmapped}
    result["decisions"] = decisions
    result["graph"]["decisions"] = decisions

    C.write_json(out / "result.json", result)

    # read-back (advisory; in-process, never raises)
    readback = None
    try:
        import result_check
        readback = result_check.run_readback(
            case_path=str(case_path) if case_path else None,
            result_path=str(out / "result.json"),
            output_dir=str(out),
            input_dir=str(inp),
            work_dir=str(work),
            policy=policy,
            write=True)
    except Exception as exc:  # noqa: BLE001
        readback = {"advisory": True, "ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
        C.write_json(work / "readback.json", readback)

    return {
        "ok": True,
        "advisory": True,
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "summary": summary,
        "measured": result["measured"],
        "artifacts": {
            "result": str(out / "result.json"),
            "summary_markdown": str(out / "summary.md"),
            "graph": str(out / "graph.json"),
            "inventory": str(out / "inventory.json"),
            "queries": str(out / "queries.json"),
            "work_dir": str(work),
        },
        "readback_verdict": (readback or {}).get("verdict"),
        "query_statuses": [{"query_id": q["query_id"], "kind": q["kind"], "status": q["status"]}
                           for q in queries],
    }


def _args_to_kwargs(args):
    return dict(input_dir=args.input, work_dir=args.work, output_dir=args.output,
                case_path=args.case, claims_path=args.claims,
                prior_graph_path=args.prior_graph, queries_path=args.queries,
                policy_path=args.policy, no_auto=args.no_auto)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build a literature knowledge graph (advisory, exit 0).")
    ap.add_argument("--input", default="/input", help="input directory (case.json, task.md, materials)")
    ap.add_argument("--case", default=None, help="explicit path to case.json (default: discovered in --input)")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--claims", default=None, help="Agent claims ledger JSON (source_id+paragraph_id+quote per claim)")
    ap.add_argument("--prior-graph", default=None, help="prior graph.json for an incremental update")
    ap.add_argument("--queries", default=None, help="JSON list of extra query specs")
    ap.add_argument("--policy", default=None, help="override kg-policy.json path")
    ap.add_argument("--no-auto", action="store_true", help="disable cue-based auto extraction")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        payload = run_pipeline(**_args_to_kwargs(args))
    except Exception as exc:  # noqa: BLE001 - advisory entry point never refuses
        payload = {"ok": False, "advisory": True, "status": "unable_to_judge",
                   "error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
