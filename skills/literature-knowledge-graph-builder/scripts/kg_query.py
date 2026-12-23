#!/usr/bin/env python3
"""kg_query.py - query a built literature knowledge graph with evidence read-back.

Supported query kinds (constants: resources/kg-policy.json -> query_defaults):
  entity_lookup      find a node by label / alias / node_id, with incident edges
  relation_query     list edges of a relation type (optionally filtered by endpoint)
  neighbourhood      BFS sub-graph around a node (depth 1-2, capped)
  alignment_conflict cross-paper alignment candidates, non-merges and conflicts
  undetermined       relations the material does not support (abstentions)
  path               shortest path between two labels
  source_summary     per-source counts

Every query result carries: status (answered / partial / insufficient_evidence /
unable_to_judge), the result sub-graph, evidence refs {source_id, paragraph_id,
quote, locator_kind, attribution}, and the undetermined items with reasons.
Advisory only: the CLI always exits 0.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re

import kgcore as C

QUERY_SCHEMA = "literature-knowledge-graph/query-v1"
DEFAULT_KINDS = ["entity_lookup", "relation_query", "neighbourhood",
                 "alignment_conflict", "undetermined"]


def _norm_kind(kind):
    k = str(kind or "").strip().casefold().replace("-", "_")
    aliases = {
        "entity": "entity_lookup", "lookup": "entity_lookup", "node": "entity_lookup",
        "entity_lookup": "entity_lookup", "neighbors": "neighbourhood", "neighbours": "neighbourhood",
        "neighborhood": "neighbourhood", "neighbourhood": "neighbourhood", "neighborhood_query": "neighbourhood",
        "relation": "relation_query", "relations": "relation_query", "edges": "relation_query",
        "relation_query": "relation_query", "alignment": "alignment_conflict",
        "alignments": "alignment_conflict", "conflict": "alignment_conflict",
        "alignment_conflict": "alignment_conflict", "undetermined": "undetermined",
        "abstentions": "undetermined", "abstain": "undetermined", "unresolved": "undetermined",
        "path": "path", "sources": "source_summary", "source_summary": "source_summary",
    }
    return aliases.get(k, k)


def _cap_ev(ev_list, cap):
    out = []
    for ev in ev_list or []:
        if not isinstance(ev, dict):
            continue
        out.append({
            "source_id": ev.get("source_id"),
            "paragraph_id": str(ev.get("paragraph_id")) if ev.get("paragraph_id") is not None else None,
            "quote": ev.get("quote"),
            "quote_verified": bool(ev.get("quote_verified", False)),
            "locator_kind": ev.get("locator_kind"),
            "attribution": ev.get("attribution"),
            "evidence_strength": ev.get("evidence_strength"),
            "basis": ev.get("basis"),
        })
        if len(out) >= cap:
            break
    return out


def node_view(node, cap=8):
    return {
        "node_id": node.get("node_id"),
        "label": node.get("label"),
        "type": node.get("type"),
        "aliases": list(node.get("aliases") or []),
        "source_ids": list(node.get("source_ids") or []),
        "conditions": list(node.get("conditions") or []),
        "degree": node.get("degree"),
        "evidence": _cap_ev(node.get("evidence"), cap),
        "merge_basis": list(node.get("merge_basis") or []),
    }


def edge_view(edge, cap=8):
    return {
        "edge_id": edge.get("edge_id"),
        "type": edge.get("type"),
        "subject": edge.get("subject"),
        "object": edge.get("object"),
        "subject_label": edge.get("subject_label"),
        "object_label": edge.get("object_label"),
        "direction": edge.get("direction", "subject->object"),
        "source_id": edge.get("source_id"),
        "paragraph_id": edge.get("paragraph_id"),
        "conditions": list(edge.get("conditions") or []),
        "direct_evidence": bool(edge.get("direct_evidence")),
        "attribution": edge.get("attribution"),
        "evidence_strength": edge.get("evidence_strength"),
        "value": edge.get("value"),
        "unit": edge.get("unit"),
        "evidence": _cap_ev(edge.get("evidence"), cap),
    }


def _labels_of(node):
    keys = {C.label_key(node.get("label"))}
    keys.update(C.label_key(a) for a in node.get("aliases") or [])
    for ml in node.get("merged_labels") or []:
        if isinstance(ml, dict) and ml.get("label"):
            keys.add(C.label_key(ml.get("label")))
    return {k for k in keys if k}


def find_nodes(graph, target):
    if target is None:
        return []
    t = str(target)
    hits = []
    for n in graph.get("nodes") or []:
        if n.get("node_id") == t:
            hits.append(n)
            continue
        if C.label_key(t) in _labels_of(n):
            hits.append(n)
    return sorted(hits, key=lambda n: n.get("node_id") or "")


def _query_record(kind, question, parameters, status, status_reason, result, evidence,
                  undetermined, basis):
    return {
        "schema": QUERY_SCHEMA,
        "query_id": None,
        "kind": kind,
        "question": question,
        "parameters": parameters,
        "status": status,
        "status_reason": status_reason,
        "result": result,
        "evidence": evidence,
        "undetermined": undetermined,
        "basis": basis,
    }


def _abstentions_matching(graph, target=None, rel_type=None, source_id=None):
    out = []
    tk = C.label_key(target) if target else None
    for ab in graph.get("abstentions") or []:
        cand = str(ab.get("candidate") or "")
        if tk and tk not in C.label_key(cand) and tk not in C.label_key(ab.get("reason")):
            continue
        if rel_type and rel_type.casefold() not in C.label_key(cand) and rel_type.casefold() not in str(ab.get("reason") or "").casefold():
            # keep records whose reason is generic relation uncertainty for the same target
            if not tk:
                continue
        if source_id and ab.get("source_id") != source_id:
            continue
        out.append({
            "abstention_id": ab.get("abstention_id"),
            "candidate": ab.get("candidate"),
            "reason": ab.get("reason"),
            "field": ab.get("field"),
            "offending_value": ab.get("offending_value"),
            "limit": ab.get("limit"),
            "source_id": ab.get("source_id"),
            "paragraph_id": ab.get("paragraph_id"),
            "quote": ab.get("quote"),
            "quote_verified": bool(ab.get("quote_verified")),
            "resolution_hint": ab.get("resolution_hint"),
        })
    return out


def run_query(graph, spec, policy):
    """Execute one query spec against a graph. Never raises on malformed spec."""
    cap = int(policy.get("query_defaults", {}).get("per_query_evidence_cap", 8))
    max_nodes = int(policy.get("limits", {}).get("max_top_nodes", 3))
    max_results = int(policy.get("limits", {}).get("max_results_per_query", 20))
    max_edges = int(policy.get("limits", {}).get("max_edges_per_query", 20))
    if isinstance(spec, str):
        spec = parse_query_string(spec)
    if not isinstance(spec, dict):
        return _query_record("entity_lookup", "unparseable query", {}, "unable_to_judge",
                             "query spec is not an object or string", {}, [], [], "adapter")
    kind = _norm_kind(spec.get("kind") or spec.get("type"))
    target = spec.get("target") or spec.get("label") or spec.get("term") or spec.get("node_id")
    rtype = spec.get("relation_type") or spec.get("relation") or (target if kind == "relation_query" else None)
    source_id = spec.get("source_id")
    nodes_by_id = {n.get("node_id"): n for n in graph.get("nodes") or []}
    edges = list(graph.get("edges") or [])
    all_abs = list(graph.get("abstentions") or [])
    ev_refs = []
    undetermined = []

    def collect_ev(obj_list):
        refs = []
        for obj in obj_list:
            for ev in obj.get("evidence") or []:
                refs.append(ev)
        return _cap_ev(refs, cap)

    if kind == "entity_lookup":
        hits = find_nodes(graph, target)
        if not hits:
            undetermined = _abstentions_matching(graph, target=target)
            return _query_record(
                kind, "What does the graph know about entity '%s'?" % target,
                {"target": target, "source_id": source_id},
                "insufficient_evidence",
                "no node with this label/alias/node_id was grounded in the material",
                {"nodes": [], "incident_edges": []}, [],
                undetermined[:max_results],
                "label/alias lookup over graph nodes; empty result is reported as insufficient evidence, not invented")
        hit_ids = {n["node_id"] for n in hits}
        incident = [e for e in edges
                    if (e.get("subject") in hit_ids or e.get("object") in hit_ids)
                    and (not source_id or e.get("source_id") == source_id)]
        incident.sort(key=lambda e: e.get("edge_id") or "")
        ev = collect_ev(hits[:max_nodes] + incident[:max_edges])
        if not incident:
            undetermined = _abstentions_matching(graph, target=hits[0].get("label"))
            status = "partial"
            reason = "node is grounded with evidence but has no asserted relation in the graph"
        else:
            status = "answered"
            reason = "node and %d incident edge(s) matched" % len(incident)
        return _query_record(
            kind, "What does the graph know about entity '%s'?" % target,
            {"target": target, "source_id": source_id},
            status, reason,
            {"nodes": [node_view(n, cap) for n in hits[:max_nodes]],
             "incident_edges": [edge_view(e, cap) for e in incident[:max_edges]],
             "truncated": len(incident) > max_edges},
            ev, undetermined[:max_results],
            "exact normalized label/alias/node_id lookup with verified quote evidence")

    if kind == "relation_query":
        norm_type = None
        if rtype:
            syn = policy.get("relation_synonyms", {})
            cand = str(rtype).strip()
            if cand in policy.get("relation_types", {}) or cand in syn:
                norm_type = cand if cand in policy.get("relation_types", {}) else syn[cand]
            elif cand.casefold() in {k.casefold() for k in policy.get("relation_types", {})}:
                norm_type = next(k for k in policy.get("relation_types", {}) if k.casefold() == cand.casefold())
            elif cand.casefold() in {k.casefold() for k in syn}:
                norm_type = next(syn[k] for k in syn if k.casefold() == cand.casefold())
        matched = []
        for e in edges:
            if norm_type and e.get("type") != norm_type:
                continue
            if source_id and e.get("source_id") != source_id:
                continue
            subj_t = spec.get("subject")
            obj_t = spec.get("object")
            if subj_t and C.label_key(subj_t) not in _labels_of(nodes_by_id.get(e.get("subject"), {})):
                continue
            if obj_t and C.label_key(obj_t) not in _labels_of(nodes_by_id.get(e.get("object"), {})):
                continue
            matched.append(e)
        matched.sort(key=lambda e: (str(e.get("source_id")), str(e.get("paragraph_id")), e.get("edge_id") or ""))
        if matched:
            ev = collect_ev(matched[:max_results])
            return _query_record(
                kind, "Which '%s' relations are asserted, with conditions and evidence?" % (norm_type or "any"),
                {"relation_type": norm_type, "subject": spec.get("subject"), "object": spec.get("object"),
                 "source_id": source_id},
                "answered", "%d edge(s) matched" % len(matched),
                {"edges": [edge_view(e, cap) for e in matched[:max_results]],
                 "count": len(matched), "truncated": len(matched) > max_results},
                ev, [], "typed relation lookup; each edge carries its own verified quote and conditions")
        # no edge: honest gap with the abstention reasons that explain it
        undetermined = _abstentions_matching(graph, target=None, rel_type=norm_type or rtype, source_id=source_id)
        if not undetermined and (norm_type or rtype):
            undetermined = [a for a in all_abs if str(a.get("field") or "") == "relation"][:max_results]
        if norm_type is None and rtype:
            undetermined = _abstentions_matching(graph, target=rtype, source_id=source_id)
            return _query_record(
                kind, "Which '%s' relations are asserted?" % rtype,
                {"relation_type": rtype, "source_id": source_id},
                "insufficient_evidence",
                "relation type is not declared in kg-policy.json relation_types",
                {"edges": [], "count": 0}, [], undetermined[:max_results],
                "declared relation vocabulary check")
        return _query_record(
            kind, "Which '%s' relations are asserted?" % (norm_type or "any"),
            {"relation_type": norm_type, "source_id": source_id},
            "insufficient_evidence",
            "no asserted edge of this type; the material does not support one (see undetermined)",
            {"edges": [], "count": 0}, [], undetermined[:max_results],
            "relation lookup; absent edges are never fabricated and co-occurrence is not evidence")

    if kind in ("neighbourhood", "path"):
        if kind == "path":
            src = spec.get("from") or spec.get("subject") or target
            dst = spec.get("to") or spec.get("object")
            starts = find_nodes(graph, src)
            goals = find_nodes(graph, dst)
            if not starts or not goals:
                return _query_record(
                    "path", "Is there an evidenced path between '%s' and '%s'?" % (src, dst),
                    {"from": src, "to": dst}, "insufficient_evidence",
                    "one or both endpoint labels are not grounded nodes",
                    {"path": None, "nodes": [], "edges": []}, [],
                    _abstentions_matching(graph, target=src if not starts else dst)[:max_results],
                    "BFS over asserted edges only")
            start_ids = {n["node_id"] for n in starts}
            goal_ids = {n["node_id"] for n in goals}
            adj = {}
            for e in edges:
                a, b = e.get("subject"), e.get("object")
                if not a or not b:
                    continue
                adj.setdefault(a, []).append((b, e))
                adj.setdefault(b, []).append((a, e))
            max_depth = int(spec.get("max_depth", 4))
            frontier = [(sid, [sid], []) for sid in sorted(start_ids)]
            seen = set(start_ids)
            found = None
            for _ in range(max_depth):
                nxt = []
                for cur, npath, epath in frontier:
                    for nb, edge in adj.get(cur, []):
                        if nb in seen and nb not in goal_ids:
                            continue
                        if nb in goal_ids:
                            found = (npath + [nb], epath + [edge])
                            break
                        seen.add(nb)
                        nxt.append((nb, npath + [nb], epath + [edge]))
                    if found:
                        break
                if found:
                    break
                frontier = nxt
            if found:
                pnodes = [nodes_by_id.get(i) for i in found[0] if nodes_by_id.get(i)]
                pedges = found[1]
                return _query_record(
                    "path", "Is there an evidenced path between '%s' and '%s'?" % (src, dst),
                    {"from": src, "to": dst, "max_depth": max_depth}, "answered",
                    "shortest evidenced path has %d edge(s)" % len(pedges),
                    {"path": found[0], "nodes": [node_view(n, cap) for n in pnodes[:max_results]],
                     "edges": [edge_view(e, cap) for e in pedges[:max_edges]]},
                    collect_ev(pnodes + pedges), [], "BFS over asserted edges only")
            return _query_record(
                "path", "Is there an evidenced path between '%s' and '%s'?" % (src, dst),
                {"from": src, "to": dst, "max_depth": max_depth}, "insufficient_evidence",
                "no path of asserted edges within depth %d; unrelated nodes are not linked" % max_depth,
                {"path": None, "nodes": [], "edges": []}, [], [], "BFS over asserted edges only")

        hits = find_nodes(graph, target)
        if not hits:
            return _query_record(
                "neighbourhood", "Which nodes and edges surround '%s'?" % target,
                {"target": target, "depth": 1}, "insufficient_evidence",
                "no node with this label/alias/node_id was grounded in the material",
                {"center": None, "nodes": [], "edges": []}, [],
                _abstentions_matching(graph, target=target)[:max_results],
                "label lookup before neighbourhood expansion")
        depth = 1 if int(spec.get("depth", 1)) <= 1 else 2
        center = hits[0]
        node_ids = {center["node_id"]}
        frontier = {center["node_id"]}
        picked_edges = {}
        for _ in range(depth):
            nxt = set()
            for e in edges:
                if source_id and e.get("source_id") != source_id:
                    continue
                a, b = e.get("subject"), e.get("object")
                if a in frontier or b in frontier:
                    picked_edges[e.get("edge_id")] = e
                    for x in (a, b):
                        if x and x not in node_ids:
                            node_ids.add(x)
                            nxt.add(x)
            frontier = nxt
            if not frontier:
                break
        sub_nodes = [nodes_by_id[i] for i in sorted(node_ids) if i in nodes_by_id]
        sub_edges = [picked_edges[k] for k in sorted(picked_edges.keys(), key=lambda x: str(x))]
        if sub_edges:
            status, reason = "answered", "1-hop sub-graph has %d node(s) and %d edge(s)" % (len(sub_nodes), len(sub_edges))
        else:
            status, reason = "partial", "node is grounded with evidence but has no incident asserted edge"
            undetermined = _abstentions_matching(graph, target=center.get("label"))
        return _query_record(
            "neighbourhood", "Which nodes and edges surround '%s'?" % target,
            {"target": target, "depth": depth, "source_id": source_id},
            status, reason,
            {"center": center["node_id"],
             "nodes": [node_view(n, cap) for n in sub_nodes[:max_results]],
             "edges": [edge_view(e, cap) for e in sub_edges[:max_edges]],
             "truncated": len(sub_nodes) > max_results or len(sub_edges) > max_edges},
            collect_ev(sub_nodes + sub_edges), undetermined[:max_results],
            "bounded BFS over asserted edges with per-item verified evidence")

    if kind == "alignment_conflict":
        tk = C.label_key(target) if target else None
        def matches(rec):
            if not tk:
                return True
            blob = " ".join(str(rec.get(k) or "") for k in
                            ("term", "term_a", "term_b", "canonical_label", "type"))
            return tk in C.label_key(blob)
        aligns = [a for a in graph.get("alignment_candidates") or [] if matches(a)]
        nonmerge = [a for a in graph.get("non_merge_records") or [] if matches(a)]
        conflicts = [a for a in graph.get("conflict_records") or [] if matches(a)]
        merges = [a for a in graph.get("merge_records") or [] if matches(a)]
        total = len(aligns) + len(nonmerge) + len(conflicts)
        result = {
            "alignment_candidates": aligns[:max_results],
            "non_merge_records": nonmerge[:max_results],
            "conflict_records": conflicts[:max_results],
            "merge_records_matching": merges[:max_results],
            "counts": {"alignment_candidates": len(aligns), "non_merge_records": len(nonmerge),
                       "conflict_records": len(conflicts)},
        }
        ev = []
        for rec in (aligns + nonmerge + conflicts)[:max_results]:
            for k in ("evidence_a", "evidence_b", "evidence"):
                e = rec.get(k)
                if isinstance(e, dict):
                    ev.append(e)
        ev = _cap_ev(ev, cap)
        if total:
            return _query_record(
                kind, "Which same-name terms across papers are merge candidates, non-merges or conflicts?",
                {"target": target}, "answered",
                "%d alignment/conflict record(s) matched" % total, result, ev, [],
                "cross-paper records preserve the merge basis or the reason they must not be merged")
        n_sources = len(graph.get("sources") or [])
        reason = ("no cross-paper alignment or conflict record was produced yet"
                  if n_sources >= 2 else "only one source is in the graph, so there is no cross-paper pair")
        return _query_record(
            kind, "Which same-name terms across papers are merge candidates, non-merges or conflicts?",
            {"target": target}, "insufficient_evidence", reason, result, [], [],
            "single-source or record-free graphs report insufficient evidence instead of inventing conflicts")

    if kind == "undetermined":
        abst = _abstentions_matching(graph, target=target, source_id=source_id)
        if target is not None and not abst:
            return _query_record(
                kind, "Which relations about '%s' cannot be determined from the material?" % target,
                {"target": target}, "answered",
                "no unresolved record mentions this target; the graph holds no unsupported relation for it",
                {"abstentions": [], "count": 0, "graph_abstention_total": len(all_abs)}, [], [],
                "explicit abstention records only; absence of a record is stated, not invented")
        recs = abst[:max_results] if (target is not None or not all_abs) else all_abs[:max_results]
        return _query_record(
            kind, "Which relations cannot be determined from the material?",
            {"target": target, "source_id": source_id}, "answered",
            "%d undetermined item(s) reported with reason and resolution hint" % len(recs),
            {"abstentions": recs, "count": len(recs), "graph_abstention_total": len(all_abs)},
            _cap_ev([{"source_id": a.get("source_id"), "paragraph_id": a.get("paragraph_id"),
                      "quote": a.get("quote"), "quote_verified": a.get("quote_verified"),
                      "locator_kind": "declared_paragraph_id_not_pdf_page"} for a in recs], cap),
            recs[:max_results],
            "abstention records are an output with reasons, never a refusal")

    if kind == "source_summary":
        srcs = graph.get("sources") or []
        if not srcs:
            return _query_record(kind, "What sources are in the graph?", {}, "insufficient_evidence",
                                 "no source metadata is available", {"sources": []}, [], [], "source inventory")
        out = []
        for s in srcs:
            sid = s.get("source_id")
            out.append({
                "source_id": sid, "title": s.get("title"), "doi": s.get("doi"),
                "paragraph_count": s.get("paragraph_count"),
                "node_count": sum(1 for n in graph.get("nodes") or [] if sid in (n.get("source_ids") or [])),
                "edge_count": sum(1 for e in edges if e.get("source_id") == sid),
            })
        return _query_record(kind, "What sources are in the graph?", {}, "answered",
                             "%d source(s) inventoried" % len(out), {"sources": out}, [], [],
                             "source metadata from corpus manifest and observed paragraphs")

    return _query_record(
        kind or "entity_lookup", "unsupported query kind", spec, "unable_to_judge",
        "query kind '%s' is not supported by this skill" % kind,
        {"supported_kinds": DEFAULT_KINDS + ["path", "source_summary"]}, [], [],
        "declared query kinds in resources/query-templates.md")


def parse_query_string(text):
    """Parse 'kind:target' (also 'relation:uses', 'entity:CAC', 'abstention:*')."""
    s = str(text or "").strip()
    if ":" in s:
        k, v = s.split(":", 1)
        kind = _norm_kind(k)
        spec = {"kind": kind}
        if v.strip() and v.strip() != "*":
            if kind == "relation_query":
                spec["relation_type"] = v.strip()
            else:
                spec["target"] = v.strip()
        return spec
    return {"kind": "entity_lookup", "target": s}


def default_queries(graph, policy):
    """Deterministically choose real queries from the built graph (>= min required)."""
    qd = policy.get("query_defaults", {})
    min_q = int(qd.get("min_executed_queries", policy.get("limits", {}).get("min_queries_required", 3)))
    max_q = int(policy.get("limits", {}).get("max_queries", 12))
    nodes = list(graph.get("nodes") or [])
    edges = list(graph.get("edges") or [])
    specs = []
    used = set()

    def add(spec):
        key = (spec.get("kind"), str(spec.get("target") or spec.get("relation_type") or ""))
        if key in used or len(specs) >= max_q:
            return
        used.add(key)
        specs.append(spec)

    if nodes:
        top = sorted(nodes, key=lambda n: (-(n.get("degree") or 0), -len(n.get("evidence") or []),
                                           str(n.get("label")).casefold(), n.get("node_id") or ""))[0]
        add({"kind": "entity_lookup", "target": top.get("label")})
    if edges:
        counts = {}
        for e in edges:
            counts[e.get("type")] = counts.get(e.get("type"), 0) + 1
        rel_top = sorted(counts.keys(), key=lambda t: (-counts[t], str(t)))[0]
        add({"kind": "relation_query", "relation_type": rel_top})
    else:
        declared = list(policy.get("relation_types", {}).keys())
        add({"kind": "relation_query", "relation_type": declared[0] if declared else "uses"})
    if nodes:
        top = sorted(nodes, key=lambda n: (-(n.get("degree") or 0), -len(n.get("evidence") or []),
                                           str(n.get("label")).casefold(), n.get("node_id") or ""))[0]
        add({"kind": "neighbourhood", "target": top.get("label"), "depth": 1})
    add({"kind": "alignment_conflict"})
    add({"kind": "undetermined"})
    absts = graph.get("abstentions") or []
    if absts:
        add({"kind": "undetermined", "target": None})
    # guarantee the declared minimum number of executed queries
    if len(specs) < min_q:
        add({"kind": "relation_query", "relation_type": None})
    if len(specs) < min_q:
        add({"kind": "source_summary"})
    if len(specs) < min_q and nodes:
        for n in nodes:
            add({"kind": "entity_lookup", "target": n.get("label")})
            if len(specs) >= min_q:
                break
    return specs[:max_q]


def execute_queries(graph, specs, policy):
    out = []
    for i, spec in enumerate(specs or []):
        rec = run_query(graph, spec, policy)
        rec["query_id"] = "Q-%03d" % (i + 1)
        out.append(rec)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Query a literature knowledge graph (advisory, exit 0).")
    ap.add_argument("--graph", default="/app/output/graph.json")
    ap.add_argument("--query", action="append", default=[], help="kind:target, e.g. entity:CAC or relation:uses")
    ap.add_argument("--queries-json", default=None, help="JSON list of query specs")
    ap.add_argument("--policy", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = C.load_policy(args.policy)
        graph = C.read_json(args.graph, {}) or {}
        specs = []
        if args.queries_json:
            loaded = C.read_json(args.queries_json, [])
            if isinstance(loaded, dict):
                loaded = loaded.get("queries") or []
            if isinstance(loaded, list):
                specs.extend(loaded)
        for q in args.query:
            specs.append(parse_query_string(q))
        if not specs:
            specs = default_queries(graph, policy)
        results = execute_queries(graph, specs, policy)
        payload = {"schema": "literature-knowledge-graph/query-result-v1",
                   "graph_case_id": graph.get("case_id"), "query_count": len(results),
                   "queries": results}
        if args.out:
            C.write_json(args.out, payload)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            for r in results:
                print("%s [%s] %s -> %s" % (r["query_id"], r["kind"], r["question"], r["status"]))
    except Exception as exc:  # noqa: BLE001 - advisory layer, never a refusal
        print(json.dumps({"advisory": True, "ok": False,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
