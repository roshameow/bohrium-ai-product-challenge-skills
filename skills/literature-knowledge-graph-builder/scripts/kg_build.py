#!/usr/bin/env python3
"""kg_build.py - deterministic node normalisation, dedup, cross-paper handling,
edge assembly with provenance, query-ready graph artefact.

Rules encoded here (constants come from resources/kg-policy.json):
- Same-paper identical normalized label + same type -> one node (normalization).
- Same-paper acronym definitions and verified alias claims -> alias merge.
- Same-paper same label but different type -> NOT merged (conflict recorded).
- Cross-paper nodes are NEVER auto-merged; they become alignment candidates and
  condition/value-difference non-merge conflicts.  A cross-paper merge happens
  only when a claim supplies verified quotes from BOTH papers and conditions and
  types are compatible.
- Every asserted edge resolves both endpoints inside the relation's own source.
- Co-occurrence is never an edge; abstentions stay in the output with reasons.
"""
from __future__ import annotations

import re

import kgcore as C


def _evidence_dict(ev, extra=None):
    out = dict(ev or {})
    out.setdefault("quote_verified", True)
    if extra:
        out.update(extra)
    return out


def _surface(label, quote):
    if not label or not quote:
        return False
    lk = C.label_key(label)
    qk = C.label_key(quote)
    if lk and lk in qk:
        return True
    l2 = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", lk)
    q2 = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", qk)
    return bool(l2) and l2 in q2


def _is_acronym_like(label):
    s = C.normalize_label(label)
    letters = [ch for ch in s if ch.isalpha()]
    return bool(s) and len(s) <= 10 and len(letters) >= 2 and all(ch.isupper() for ch in letters)


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra > rb:
            ra, rb = rb, ra
        self.p[rb] = ra
        return True


def _new_conflict(store, ctype, term, source_a, source_b, decision, reasons, evidence_a=None,
                  evidence_b=None, conditions_a=None, conditions_b=None, values_a=None, values_b=None,
                  node_a=None, node_b=None, basis="deterministic_build"):
    store.append({
        "conflict_id": "CF-%03d" % (len(store) + 1),
        "type": ctype,
        "term": term,
        "source_a": source_a,
        "source_b": source_b,
        "node_a": node_a,
        "node_b": node_b,
        "decision": decision,
        "reasons": reasons,
        "conditions_a": conditions_a or [],
        "conditions_b": conditions_b or [],
        "values_a": values_a or [],
        "values_b": values_b or [],
        "evidence_a": evidence_a,
        "evidence_b": evidence_b,
        "basis": basis,
    })


def _node_context_conditions(node, edges_by_node):
    conds = set(node.get("conditions") or [])
    for e in edges_by_node.get(node["node_id"], []):
        for c in e.get("conditions") or []:
            conds.add(c)
    return sorted(conds)


def _node_reported_values(node, edges_by_node):
    vals = []
    for rv in (node.get("attributes") or {}).get("reported_values", []) or []:
        vals.append({"value": rv.get("value"), "unit": rv.get("unit"), "source_id": rv.get("source_id")})
    for e in edges_by_node.get(node["node_id"], []):
        if e.get("type") == "reports_metric" and e.get("value") is not None:
            vals.append({"value": e.get("value"), "unit": e.get("unit") or "", "source_id": e.get("source_id")})
    seen = set()
    out = []
    for v in vals:
        key = (str(v.get("value")), str(v.get("unit")), str(v.get("source_id")))
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out


def build_graph(case_id, sources, paragraphs, validated, auto_result, policy, decisions,
                abstentions, prior_graph=None):
    lim = policy.get("limits", {})
    max_ev_node = int(lim.get("max_evidence_per_node", 8))
    max_ev_edge = int(lim.get("max_evidence_per_edge", 8))
    max_align = int(lim.get("max_alignment_records", 200))
    graph_decisions = decisions
    graph_abstentions = abstentions

    all_entities = list(validated.get("entities") or []) + list(auto_result.get("entities") or [])
    all_relations = list(validated.get("relations") or []) + list(auto_result.get("relations") or [])
    claim_alignments = list(validated.get("alignments") or [])

    # ------------------------------------------------------------------ #
    # 1. entity candidates -> within-source union-find
    # ------------------------------------------------------------------ #
    cands = []
    for rec in all_entities:
        if not rec.get("label") or not rec.get("evidence"):
            continue
        rec = dict(rec)
        rec["key"] = C.label_key(rec["label"])
        rec["type"] = rec.get("type") or "Entity"
        rec["aliases"] = [C.normalize_label(a) for a in (rec.get("aliases") or []) if C.normalize_label(a)]
        cands.append(rec)
    cands.sort(key=lambda r: (str(r.get("source_id")), r["type"], r["key"], r["label"], str(r.get("paragraph_id")),
                              r.get("quote") or ""))
    uf = _UF(len(cands))
    base_index = {}
    for i, r in enumerate(cands):
        base_index.setdefault((r.get("source_id"), r["type"], r["key"]), []).append(i)
    for idxs in base_index.values():
        for j in idxs[1:]:
            uf.union(idxs[0], j)

    non_merge_records = []
    conflict_records = []

    # same source, same label key, different type -> keep separate, record conflict
    by_source_key = {}
    for i, r in enumerate(cands):
        by_source_key.setdefault((r.get("source_id"), r["key"]), []).append(i)
    for (sid, key), idxs in sorted(by_source_key.items()):
        types = sorted({cands[i]["type"] for i in idxs})
        if len(types) > 1:
            _new_conflict(
                non_merge_records, "same_label_type_mismatch", cands[idxs[0]]["label"], sid, sid,
                "not_merged", ["type_mismatch_same_paper"],
                evidence_a=cands[idxs[0]].get("evidence"),
                basis="same normalized label with different declared entity types in one paper")
            graph_decisions.append(C.decision(
                "SAME_LABEL_TYPE_MISMATCH", "type", types, "one entity type per node",
                "same-paper same-label entities with different types were kept as separate nodes",
                source_id=sid))

    # verified alias claims (merge_with) and acronym aliases within one source
    alias_merge_basis = {}  # candidate index -> set of bases
    for i, r in enumerate(cands):
        sid = r.get("source_id")
        # acronym definitions carry aliases on the entity itself
        if r.get("basis") == "acronym_definition_in_text" or "acronym_definition_in_text" in str(r.get("basis")):
            for a in r.get("aliases") or []:
                akey = C.label_key(a)
                for j in by_source_key.get((sid, akey), []):
                    if j == i:
                        continue
                    if cands[j]["type"] == r["type"] or cands[j]["type"] == "Entity":
                        uf.union(i, j)
                        alias_merge_basis.setdefault(j, set()).add("acronym_definition_in_text")
                        alias_merge_basis.setdefault(i, set()).add("acronym_definition_in_text")
                    else:
                        _new_conflict(
                            non_merge_records, "alias_type_mismatch", a, sid, sid, "not_merged",
                            ["type_mismatch"], evidence_a=cands[i].get("evidence"),
                            basis="acronym alias candidate has a different entity type; not merged")
        mw = r.get("merge_with")
        if isinstance(mw, str) and mw.strip():
            mkey = C.label_key(mw)
            targets = [j for j in by_source_key.get((sid, mkey), []) if j != i]
            if not targets:
                graph_decisions.append(C.decision(
                    "ALIAS_TARGET_NOT_GROUNDED", "merge_with", mw, "a grounded node candidate in the same source",
                    "merge_with target has no verified evidence in this source; no alias was invented",
                    source_id=sid))
            for j in targets:
                if cands[j]["type"] == r["type"] or cands[j]["type"] == "Entity":
                    uf.union(i, j)
                    alias_merge_basis.setdefault(i, set()).add("verified_alias_claim")
                    alias_merge_basis.setdefault(j, set()).add("verified_alias_claim")
                else:
                    _new_conflict(
                        non_merge_records, "alias_type_mismatch", mw, sid, sid, "not_merged",
                        ["type_mismatch"], evidence_a=cands[i].get("evidence"),
                        basis="merge_with target has a different type; not merged")
    # merge aliases that point to a grounded candidate across different labels (same source)
    for i, r in enumerate(cands):
        if r.get("basis") == "acronym_definition_in_text":
            for a in r.get("aliases") or []:
                # attach acronym label to the expansion node even if no separate candidate exists
                alias_merge_basis.setdefault(i, set()).add("acronym_definition_in_text")

    # cross-paper merge claims (only accepted alignments with decision == "merge")
    groups = {}
    for i in range(len(cands)):
        groups.setdefault(uf.find(i), []).append(i)
    group_keys = sorted(groups.keys())
    g_uf = _UF(len(group_keys))
    g_index = {k: i for i, k in enumerate(group_keys)}

    def _groups_for(source_id, label):
        key = C.label_key(label)
        hits = []
        for gi, gk in enumerate(group_keys):
            for ci in groups[gk]:
                r = cands[ci]
                if r.get("source_id") != source_id:
                    continue
                labels = [r.get("label")] + list(r.get("aliases") or [])
                if any(C.label_key(x) == key for x in labels):
                    hits.append(gi)
                    break
        return sorted(set(hits))

    accepted_cross_merges = []
    for al in claim_alignments:
        dec = al.get("decision")
        if dec == "merge":
            ev_a = al.get("evidence_a") or {}
            ev_b = al.get("evidence_b") or {}
            sa = al.get("source_a") or ev_a.get("source_id")
            sb = al.get("source_b") or ev_b.get("source_id")
            ha = _groups_for(sa, al.get("term_a"))
            hb = _groups_for(sb, al.get("term_b"))
            ta = {cands[groups[group_keys[x]][0]]["type"] for x in ha}
            tb = {cands[groups[group_keys[x]][0]]["type"] for x in hb}
            def _group_conditions(hits):
                return sorted({c for x in hits for ci in groups[group_keys[x]]
                               for c in (cands[ci].get("conditions") or [])})
            ca = _group_conditions(ha) if len(ha) == 1 else []
            cb = _group_conditions(hb) if len(hb) == 1 else []
            cond_diff = len(ha) == 1 and len(hb) == 1 and (ca or cb) and set(ca) != set(cb)
            if len(ha) == 1 and len(hb) == 1 and ha[0] != hb[0] and ta == tb and not cond_diff:
                g_uf.union(g_index[group_keys[ha[0]]], g_index[group_keys[hb[0]]])
                accepted_cross_merges.append(al)
            elif cond_diff and ha[0] != hb[0] and ta == tb:
                al["decision"] = "not_merged"
                prev = [r for r in (al.get("reasons") or []) if r != "two_sided_verified_basis"]
                al["reasons"] = prev + [
                    "different_conditions_or_samples" if (ca and cb)
                    else "conditions_reported_in_only_one_paper_not_transferable",
                    "blocked_by_node_conditions"]
                graph_decisions.append(C.decision(
                    "MERGE_BLOCKED_NODE_CONDITION_DIFF", "conditions", {"a": ca, "b": cb},
                    "identical node conditions for a cross-paper merge",
                    "candidate node conditions differ; cross-paper merge downgraded to not_merged"))
            else:
                al["decision"] = "candidate_same_concept"
                al["reasons"] = list(al.get("reasons") or []) + ["cross_merge_target_not_uniquely_grounded"]
                graph_decisions.append(C.decision(
                    "CROSS_MERGE_TARGET_UNRESOLVED", "term_a/term_b",
                    {"a_matches": len(ha), "b_matches": len(hb), "types_a": sorted(ta), "types_b": sorted(tb)},
                    "exactly one compatible node per side", "cross-paper merge downgraded to candidate_same_concept"))

    # ------------------------------------------------------------------ #
    # 2. node records
    # ------------------------------------------------------------------ #
    final_groups = {}
    for gi, gk in enumerate(group_keys):
        final_groups.setdefault(g_uf.find(gi), []).append(gk)
    prior_nodes = []
    if isinstance(prior_graph, dict):
        prior_nodes = [n for n in (prior_graph.get("nodes") or []) if isinstance(n, dict)]

    nodes = []
    group_to_node = {}
    change_records = []
    merge_records = []
    for root in sorted(final_groups.keys()):
        member_cis = []
        for gk in final_groups[root]:
            member_cis.extend(groups[gk])
        member_cis = sorted(set(member_cis))
        members = [cands[i] for i in member_cis]
        types = sorted({m["type"] for m in members})
        ntype = types[0]
        if len(types) > 1:
            _new_conflict(non_merge_records, "cross_merge_type_mismatch", members[0]["label"],
                          members[0].get("source_id"), members[0].get("source_id"), "not_merged",
                          ["type_mismatch"], evidence_a=members[0].get("evidence"))
        # canonical label: prefer non-acronym, longer, then lexical
        labels = sorted({C.normalize_label(m["label"]) for m in members})
        canonical = sorted(labels, key=lambda x: (_is_acronym_like(x), -len(x), x.casefold(), x))[0]
        aliases = set()
        for m in members:
            if C.label_key(m["label"]) != C.label_key(canonical):
                aliases.add(C.normalize_label(m["label"]))
            for a in m.get("aliases") or []:
                if C.label_key(a) != C.label_key(canonical):
                    aliases.add(C.normalize_label(a))
        aliases = sorted(aliases, key=lambda x: (x.casefold(), x))
        source_ids = sorted({str(m.get("source_id")) for m in members if m.get("source_id") is not None})
        scope = source_ids[0] if len(source_ids) == 1 else "cross_source:" + "|".join(source_ids)
        # evidence dedup, capped
        ev_items = []
        seen_ev = set()
        raw_ev_count = 0
        for m in members:
            ev = dict(m.get("evidence") or {})
            key = (ev.get("source_id"), str(ev.get("paragraph_id")), ev.get("quote"))
            # add member-level semantics on a parallel copy
            item = {
                "source_id": ev.get("source_id"),
                "paragraph_id": str(ev.get("paragraph_id")),
                "quote": ev.get("quote"),
                "quote_verified": bool(ev.get("quote_verified", True)),
                "match_mode": ev.get("match_mode"),
                "locator_kind": ev.get("locator_kind"),
                "file": ev.get("file"),
                "attribution": m.get("attribution") or "unknown",
                "basis": m.get("basis"),
                "origin": m.get("origin"),
            }
            raw_ev_count += 1
            if key in seen_ev:
                continue
            seen_ev.add(key)
            ev_items.append(item)
        ev_items.sort(key=lambda e: (str(e.get("source_id")), str(e.get("paragraph_id")), str(e.get("quote"))))
        if len(ev_items) > max_ev_node:
            graph_decisions.append(C.decision(
                "NODE_EVIDENCE_CAP", "evidence.count", len(ev_items), max_ev_node,
                "node evidence list truncated to the policy cap; quotes beyond cap remain in work/claims",
                source_id=source_ids[0] if source_ids else None))
            ev_items = ev_items[:max_ev_node]
        conditions = sorted({c for m in members for c in (m.get("conditions") or [])})
        attributes = {}
        reported_values = []
        for m in members:
            attrs = dict(m.get("attributes") or {})
            for k, v in attrs.items():
                if k in ("value", "unit", "reported_metric"):
                    if "value" in attrs:
                        reported_values.append({
                            "value": attrs.get("value"),
                            "unit": attrs.get("unit") or "",
                            "source_id": m.get("source_id"),
                            "paragraph_id": str(m.get("paragraph_id")),
                        })
                    continue
                if k not in attributes and v is not None:
                    attributes[k] = v
        if reported_values:
            # dedup reported values per source/paragraph/value
            seen_rv = set()
            uniq_rv = []
            for rv in reported_values:
                k = (rv.get("source_id"), rv.get("paragraph_id"), str(rv.get("value")), str(rv.get("unit")))
                if k not in seen_rv:
                    seen_rv.add(k)
                    uniq_rv.append(rv)
            attributes["reported_values"] = sorted(
                uniq_rv, key=lambda x: (str(x.get("source_id")), str(x.get("paragraph_id")),
                                        str(x.get("value")), str(x.get("unit"))))
        node_id = "N-" + C.short_hash("node", scope, ntype, C.label_key(canonical), n=10)
        # prior id preservation for incremental updates
        matched_prior = []
        if prior_nodes:
            for pn in prior_nodes:
                if pn.get("type") != ntype:
                    continue
                plabels = {C.label_key(pn.get("label"))}
                plabels.update(C.label_key(a) for a in (pn.get("aliases") or []))
                nlabels = {C.label_key(canonical)} | {C.label_key(a) for a in aliases}
                psrc = set(str(x) for x in (pn.get("source_ids") or ([pn.get("source_id")] if pn.get("source_id") else [])))
                if not (psrc & set(source_ids)):
                    continue
                if not (plabels & nlabels):
                    continue
                if pn.get("node_id"):
                    matched_prior.append(pn)
        if len(matched_prior) == 1:
            old_id = matched_prior[0]["node_id"]
            if old_id != node_id:
                change_records.append({
                    "action": "preserved_id", "entity": canonical, "old_node_id": old_id,
                    "new_node_id": node_id, "basis": "matched by overlapping source_id + normalized label/alias + type",
                })
            node_id = old_id
        else:
            change_records.append({
                "action": "node_created", "entity": canonical, "node_id": node_id,
                "source_ids": source_ids,
            })
        merged_labels = []
        for m in members:
            lab = C.normalize_label(m["label"])
            basis = m.get("basis") or "claim"
            if lab != canonical or len(labels) > 1 or m.get("aliases"):
                merged_labels.append({"label": lab, "source_id": m.get("source_id"), "basis": basis})
        for a in aliases:
            if not any(C.label_key(ml["label"]) == C.label_key(a) for ml in merged_labels):
                merged_labels.append({"label": a, "source_id": source_ids[0] if source_ids else None,
                                      "basis": "alias_in_verified_claim"})
        merged_labels = sorted(
            {(ml["label"], str(ml.get("source_id")), str(ml.get("basis"))): ml for ml in merged_labels}.values(),
            key=lambda x: (str(x.get("source_id")), x["label"].casefold(), x["label"]))
        merge_basis = sorted({b for m in members for b in (alias_merge_basis.get(cands.index(m), set()) if m in cands else set())})
        if len(labels) > 1 and not merge_basis:
            if all(C.label_key(x) == C.label_key(canonical) for x in labels):
                merge_basis = ["normalization"]
            else:
                merge_basis = ["verified_alias_claim"]
        if any(C.label_key(x) == C.label_key(canonical) for x in labels) and len(labels) == 1 and not aliases:
            pass
        node = {
            "node_id": node_id,
            "label": canonical,
            "type": ntype,
            "aliases": aliases,
            "source_ids": source_ids,
            "scope": scope,
            "conditions": conditions,
            "attributes": attributes,
            "evidence": ev_items,
            "mention_count": len(members),
            "merged_labels": merged_labels,
            "merge_basis": merge_basis,
            "attribution": "author_claim" if any(m.get("attribution") == "author_claim" for m in members)
                           else ("cited_other" if any(m.get("attribution") == "cited_other" for m in members) else "unknown"),
            "origin": "claims+auto" if any(m.get("origin") == "claims" for m in members) and any(m.get("origin") == "auto" for m in members)
                      else members[0].get("origin"),
        }
        nodes.append(node)
        for gk in final_groups[root]:
            group_to_node[gk] = node_id
        if len(labels) > 1 or aliases:
            merge_records.append({
                "merge_id": "MR-%03d" % (len(merge_records) + 1),
                "scope": "within_source" if len(source_ids) == 1 else "cross_source_or_within",
                "decision": "merged",
                "node_id": node_id,
                "canonical_label": canonical,
                "merged_labels": [{"label": ml["label"], "source_id": ml.get("source_id")} for ml in merged_labels],
                "merge_basis": merge_basis or ["normalization"],
                "source_ids": source_ids,
                "evidence_ref": {"source_id": ev_items[0].get("source_id") if ev_items else None,
                                 "paragraph_id": ev_items[0].get("paragraph_id") if ev_items else None,
                                 "quote": ev_items[0].get("quote") if ev_items else None},
            })
    # accepted cross-paper merges -> merge records
    for al in accepted_cross_merges:
        sa = al.get("source_a")
        sb = al.get("source_b")
        ha = _groups_for(sa, al.get("term_a"))
        na = group_to_node.get(group_keys[ha[0]]) if len(ha) == 1 else None
        merge_records.append({
            "merge_id": "MR-%03d" % (len(merge_records) + 1),
            "scope": "cross_source",
            "decision": "merged",
            "node_id": na,
            "canonical_label": next((n["label"] for n in nodes if n["node_id"] == na), al.get("term_a")),
            "merged_labels": [{"label": al.get("term_a"), "source_id": sa},
                              {"label": al.get("term_b"), "source_id": sb}],
            "merge_basis": ["two_sided_verified_quote"] + list(al.get("reasons") or []),
            "source_ids": sorted({str(sa), str(sb)}),
            "evidence_a": al.get("evidence_a"),
            "evidence_b": al.get("evidence_b"),
        })
        node_obj = next((n for n in nodes if n.get("node_id") == na), None)
        if node_obj is not None:
            mb = list(node_obj.get("merge_basis") or [])
            if "two_sided_verified_quote" not in mb:
                mb.append("two_sided_verified_quote")
            node_obj["merge_basis"] = sorted(mb)
        change_records.append({
            "action": "cross_paper_merge", "node_id": na, "term_a": al.get("term_a"), "term_b": al.get("term_b"),
            "basis": "two-sided verified quote + compatible conditions/types",
        })

    # ------------------------------------------------------------------ #
    # 3. edge assembly
    # ------------------------------------------------------------------ #
    nodes.sort(key=lambda n: n["node_id"])
    node_by_id = {n["node_id"]: n for n in nodes}
    index = {}  # (source_id, label_key) -> set(node_id)

    def _index_node(node):
        keys = {C.label_key(node["label"])}
        keys.update(C.label_key(a) for a in node.get("aliases") or [])
        for ml in node.get("merged_labels") or []:
            keys.add(C.label_key(ml.get("label")))
        for sid in node.get("source_ids") or []:
            for k in keys:
                if k:
                    index.setdefault((sid, k), set()).add(node["node_id"])

    for n in nodes:
        _index_node(n)

    def _resolve(source_id, label, rel_ev, rel_type, is_object, auto_relations_list):
        key = C.label_key(label)
        hits = sorted(index.get((source_id, key), set()))
        if len(hits) == 1:
            return hits[0], None
        if len(hits) > 1:
            return None, ("endpoint_ambiguous_in_source", "multiple nodes match label '%s' in source %s" % (label, source_id))
        # create a grounded endpoint node from the relation's verified quote
        if not rel_ev or not rel_ev.get("quote_verified") or not _surface(label, rel_ev.get("quote")):
            return None, ("endpoint_not_grounded", "label '%s' does not occur in a verified quote in source %s" % (label, source_id))
        etype = "Entity"
        if rel_type == "reports_metric" and is_object:
            etype = "Metric"
        elif C.label_key(label) in {C.label_key(m) for m in policy.get("metric_names", [])}:
            etype = "Metric"
        scope = source_id
        node_id = "N-" + C.short_hash("node", scope, etype, key, n=10)
        ev_item = {
            "source_id": source_id,
            "paragraph_id": str(rel_ev.get("paragraph_id")),
            "quote": rel_ev.get("quote"),
            "quote_verified": bool(rel_ev.get("quote_verified", True)),
            "match_mode": rel_ev.get("match_mode"),
            "locator_kind": rel_ev.get("locator_kind"),
            "file": rel_ev.get("file"),
            "attribution": "unknown",
            "basis": "created_from_relation_endpoint_verified_quote",
            "origin": "build",
        }
        new_node = {
            "node_id": node_id,
            "label": C.normalize_label(label),
            "type": etype,
            "aliases": [],
            "source_ids": [source_id],
            "scope": scope,
            "conditions": sorted(set(C.find_condition_strings(rel_ev.get("quote") or "", policy))),
            "attributes": {},
            "evidence": [ev_item],
            "mention_count": 1,
            "merged_labels": [{"label": C.normalize_label(label), "source_id": source_id,
                               "basis": "created_from_relation_endpoint"}],
            "merge_basis": [],
            "attribution": "unknown",
            "origin": "build",
        }
        nodes.append(new_node)
        node_by_id[node_id] = new_node
        _index_node(new_node)
        auto_relations_list.append(new_node)
        graph_decisions.append(C.decision(
            "NODE_CREATED_FROM_RELATION_ENDPOINT", "endpoint", label,
            "label must occur in the relation's verified quote",
            "endpoint label not separately claimed; a grounded node was created from the verified quote",
            source_id=source_id, paragraph_id=str(rel_ev.get("paragraph_id"))))
        change_records.append({"action": "node_created_from_relation", "entity": new_node["label"],
                               "node_id": node_id, "source_ids": [source_id]})
        return node_id, None

    edges = []
    edge_index = {}  # key -> edge dict
    condition_splits = []
    createdNodes = []
    relations_sorted = sorted(
        all_relations,
        key=lambda r: (str(r.get("source_id")), str(r.get("paragraph_id")), r.get("type") or "",
                       C.label_key(r.get("subject_label")), C.label_key(r.get("object_label")),
                       r.get("quote") or ""))
    for rel in relations_sorted:
        sid = str(rel.get("source_id") or "")
        ev = dict(rel.get("evidence") or {})
        if not ev.get("quote_verified") or not ev.get("quote"):
            graph_abstentions.append({
                "abstention_id": "A-%03d" % (len(graph_abstentions) + 1),
                "candidate": "%s -[%s]-> %s" % (rel.get("subject_label"), rel.get("type"), rel.get("object_label")),
                "reason": "missing_verified_evidence",
                "field": "evidence",
                "offending_value": None,
                "limit": "verified exact quote",
                "source_id": sid or None,
                "paragraph_id": str(rel.get("paragraph_id")) if rel.get("paragraph_id") is not None else None,
                "quote": rel.get("quote"),
                "quote_verified": False,
                "resolution_hint": "supply a verified quote in the declared paragraph",
                "origin": rel.get("origin") or "build",
            })
            continue
        ev["source_id"] = ev.get("source_id") or sid
        ev["paragraph_id"] = str(ev.get("paragraph_id")) if ev.get("paragraph_id") is not None else str(rel.get("paragraph_id"))
        sid = ev["source_id"]
        subj_id, err = _resolve(sid, rel.get("subject_label"), ev, rel.get("type"), False, createdNodes)
        if err:
            graph_abstentions.append({
                "abstention_id": "A-%03d" % (len(graph_abstentions) + 1),
                "candidate": "%s -[%s]-> %s" % (rel.get("subject_label"), rel.get("type"), rel.get("object_label")),
                "reason": err[0] + ":subject", "field": "subject",
                "offending_value": rel.get("subject_label"), "limit": err[1],
                "source_id": sid, "paragraph_id": ev["paragraph_id"], "quote": ev["quote"],
                "quote_verified": True, "resolution_hint": "provide a grounded subject node in this source",
                "origin": rel.get("origin") or "build",
            })
            graph_decisions.append(C.decision("ENDPOINT_UNRESOLVED", "subject", rel.get("subject_label"),
                                              err[1], "relation not asserted", source_id=sid, paragraph_id=ev["paragraph_id"]))
            continue
        obj_id, err = _resolve(sid, rel.get("object_label"), ev, rel.get("type"), True, createdNodes)
        if err:
            graph_abstentions.append({
                "abstention_id": "A-%03d" % (len(graph_abstentions) + 1),
                "candidate": "%s -[%s]-> %s" % (rel.get("subject_label"), rel.get("type"), rel.get("object_label")),
                "reason": err[0] + ":object", "field": "object",
                "offending_value": rel.get("object_label"), "limit": err[1],
                "source_id": sid, "paragraph_id": ev["paragraph_id"], "quote": ev["quote"],
                "quote_verified": True, "resolution_hint": "provide a grounded object node in this source",
                "origin": rel.get("origin") or "build",
            })
            graph_decisions.append(C.decision("ENDPOINT_UNRESOLVED", "object", rel.get("object_label"),
                                              err[1], "relation not asserted", source_id=sid, paragraph_id=ev["paragraph_id"]))
            continue
        if subj_id == obj_id:
            graph_abstentions.append({
                "abstention_id": "A-%03d" % (len(graph_abstentions) + 1),
                "candidate": "%s -[%s]-> %s" % (rel.get("subject_label"), rel.get("type"), rel.get("object_label")),
                "reason": "self_relation_after_alias_merge", "field": "subject/object",
                "offending_value": rel.get("subject_label"), "limit": "distinct nodes",
                "source_id": sid, "paragraph_id": ev["paragraph_id"], "quote": ev["quote"],
                "quote_verified": True, "resolution_hint": "check whether the two labels are truly distinct",
                "origin": rel.get("origin") or "build",
            })
            continue
        conditions = sorted({C.normalize_ws(c) for c in (rel.get("conditions") or []) if C.normalize_ws(c)})
        attribution = rel.get("attribution") or "unknown"
        direct = bool(rel.get("direct_evidence")) and attribution != "cited_other"
        strength = rel.get("evidence_strength") or ("direct" if direct else "indirect")
        ev_item = {
            "source_id": sid,
            "paragraph_id": ev["paragraph_id"],
            "quote": ev["quote"],
            "quote_verified": True,
            "match_mode": ev.get("match_mode"),
            "locator_kind": ev.get("locator_kind"),
            "file": ev.get("file"),
            "attribution": attribution,
            "evidence_strength": strength,
            "direct_evidence": direct,
            "basis": rel.get("basis"),
            "origin": rel.get("origin"),
        }
        key = (sid, rel.get("type"), subj_id, obj_id, tuple(conditions))
        if key in edge_index:
            edge = edge_index[key]
            dup = any(e.get("source_id") == sid and e.get("paragraph_id") == ev["paragraph_id"]
                      and e.get("quote") == ev["quote"] for e in edge["evidence"])
            if not dup:
                if len(edge["evidence"]) < max_ev_edge:
                    edge["evidence"].append(ev_item)
                    edge["merged_evidence_count"] = len(edge["evidence"])
                else:
                    graph_decisions.append(C.decision(
                        "EDGE_EVIDENCE_CAP", "evidence.count", len(edge["evidence"]) + 1, max_ev_edge,
                        "additional evidence for the same edge was not appended",
                        source_id=sid, paragraph_id=ev["paragraph_id"]))
            edge["direct_evidence"] = bool(edge["direct_evidence"] or direct)
            attrs = {e.get("attribution") for e in edge["evidence"]}
            edge["attribution"] = "author_claim" if "author_claim" in attrs else ("cited_other" if attrs == {"cited_other"} else "unknown")
            edge["evidence_strength"] = "direct" if edge["direct_evidence"] else "indirect"
            edge["assertion_level"] = "direct" if edge["direct_evidence"] else "cited_attributed_or_indirect"
            if rel.get("basis") and rel.get("basis") not in edge["basis"]:
                edge["basis"].append(rel.get("basis"))
        else:
            edge_id = "E-" + C.short_hash("edge", sid, rel.get("type"), subj_id, obj_id, "|".join(conditions), n=10)
            edge = {
                "edge_id": edge_id,
                "type": rel.get("type"),
                "type_zh": (policy.get("relation_types", {}).get(rel.get("type")) or {}).get("label_zh"),
                "subject": subj_id,
                "object": obj_id,
                "subject_label": node_by_id[subj_id]["label"],
                "object_label": node_by_id[obj_id]["label"],
                "direction": "subject->object",
                "source_id": sid,
                "paragraph_id": ev["paragraph_id"],
                "quote": ev["quote"],
                "conditions": conditions,
                "direct_evidence": direct,
                "attribution": attribution,
                "evidence_strength": strength,
                "assertion_level": "direct" if direct else "cited_attributed_or_indirect",
                "basis": [rel.get("basis")] if rel.get("basis") else [],
                "evidence": [ev_item],
                "merged_evidence_count": 1,
                "value": rel.get("value"),
                "unit": rel.get("unit"),
                "origin": rel.get("origin"),
            }
            edges.append(edge)
            edge_index[key] = edge
        # condition difference for the same (source,type,subject,object)
        for other_key, other in edge_index.items():
            if other_key == key:
                continue
            if other_key[:4] == key[:4] and other_key[4] != key[4] and other_key[4] and key[4]:
                condition_splits.append({
                    "type": "same_relation_different_conditions",
                    "source_id": sid,
                    "relation": rel.get("type"),
                    "subject": node_by_id[subj_id]["label"],
                    "object": node_by_id[obj_id]["label"],
                    "edge_a": other["edge_id"], "conditions_a": other["conditions"],
                    "edge_b": edge["edge_id"], "conditions_b": edge["conditions"],
                    "decision": "kept_separate",
                    "basis": "conditions differ; outcomes are not combined across conditions",
                })
    edges.sort(key=lambda e: e["edge_id"])

    # edges_by_node for context aggregation
    edges_by_node = {}
    for e in edges:
        for nid in (e["subject"], e["object"]):
            edges_by_node.setdefault(nid, []).append(e)
    for n in nodes:
        n["degree"] = len(edges_by_node.get(n["node_id"], []))
        n["context_conditions"] = _node_context_conditions(n, edges_by_node)
        n["reported_values"] = _node_reported_values(n, edges_by_node)

    # ------------------------------------------------------------------ #
    # 4. cross-paper alignments, non-merge conflicts, explicit contradictions
    # ------------------------------------------------------------------ #
    alignment_candidates = []
    agent_align_pairs = set()
    for al in claim_alignments:
        al = dict(al)
        al["alignment_id"] = "AL-" + C.short_hash("align", al.get("term_a"), al.get("source_a"),
                                                  al.get("term_b"), al.get("source_b"),
                                                  al.get("decision"), n=8)
        dec = al.get("decision")
        if dec in ("candidate_same_concept", "candidate_merge"):
            alignment_candidates.append(al)
        elif dec in ("not_merged", "distinct_conflict"):
            non_merge_records.append({
                "merge_id": "NM-" + C.short_hash("nm", al.get("term_a"), al.get("source_a"),
                                                 al.get("term_b"), al.get("source_b"), n=8),
                "scope": "cross_source", "decision": "not_merged",
                "term_a": al.get("term_a"), "term_b": al.get("term_b"),
                "source_a": al.get("source_a"), "source_b": al.get("source_b"),
                "reasons": al.get("reasons") or [],
                "conditions_a": al.get("conditions_a") or [], "conditions_b": al.get("conditions_b") or [],
                "evidence_a": al.get("evidence_a"), "evidence_b": al.get("evidence_b"),
                "basis": al.get("basis"),
            })
            _new_conflict(conflict_records, "same_concept_not_mergeable", al.get("term_a"),
                          al.get("source_a"), al.get("source_b"), dec,
                          al.get("reasons") or [], evidence_a=al.get("evidence_a"),
                          evidence_b=al.get("evidence_b"), conditions_a=al.get("conditions_a"),
                          conditions_b=al.get("conditions_b"), basis=al.get("basis") or "declared_alignment")
        pkey = frozenset([(al.get("source_a"), C.label_key(al.get("term_a"))),
                          (al.get("source_b"), C.label_key(al.get("term_b")))])
        agent_align_pairs.add(pkey)

    # auto cross-paper same-label alignment
    label_to_nodes = {}
    for n in nodes:
        keys = {C.label_key(n["label"])}
        keys.update(C.label_key(a) for a in n.get("aliases") or [])
        for k in keys:
            label_to_nodes.setdefault(k, set()).add(n["node_id"])
    auto_align_count = 0
    auto_align_seen = set()
    for key in sorted(label_to_nodes.keys()):
        nids = sorted(label_to_nodes[key])
        if len(nids) < 2:
            continue
        pairs = []
        for i in range(len(nids)):
            for j in range(i + 1, len(nids)):
                na, nb = node_by_id[nids[i]], node_by_id[nids[j]]
                sa = (na.get("source_ids") or [None])[0]
                sb = (nb.get("source_ids") or [None])[0]
                if not sa or not sb or sa == sb:
                    continue
                pairs.append((na, nb, sa, sb))
        for na, nb, sa, sb in pairs:
            if frozenset((na["node_id"], nb["node_id"])) in auto_align_seen:
                continue
            auto_align_seen.add(frozenset((na["node_id"], nb["node_id"])))
            pkey = frozenset([(sa, C.label_key(na["label"])), (sb, C.label_key(nb["label"]))])
            if pkey in agent_align_pairs:
                continue
            if auto_align_count >= max_align:
                graph_decisions.append(C.decision(
                    "ALIGNMENT_CAP", "alignments.count", auto_align_count + 1, max_align,
                    "additional same-label cross-paper candidates were not recorded",
                    source_id=sa))
                break
            ev_a = {"source_id": sa, "paragraph_id": na["evidence"][0]["paragraph_id"],
                    "quote": na["evidence"][0]["quote"], "quote_verified": True,
                    "locator_kind": na["evidence"][0].get("locator_kind")}
            ev_b = {"source_id": sb, "paragraph_id": nb["evidence"][0]["paragraph_id"],
                    "quote": nb["evidence"][0]["quote"], "quote_verified": True,
                    "locator_kind": nb["evidence"][0].get("locator_kind")}
            cond_a = na.get("context_conditions") or []
            cond_b = nb.get("context_conditions") or []
            vals_a = na.get("reported_values") or []
            vals_b = nb.get("reported_values") or []
            vals_diff = False
            if vals_a and vals_b:
                set_a = {(str(v.get("value")), str(v.get("unit"))) for v in vals_a}
                set_b = {(str(v.get("value")), str(v.get("unit"))) for v in vals_b}
                vals_diff = set_a != set_b
            reasons = []
            decision = "candidate_same_concept"
            if na.get("type") != nb.get("type"):
                decision = "not_merged"
                reasons.append("type_mismatch")
            if cond_a and cond_b and set(cond_a) != set(cond_b):
                decision = "not_merged"
                reasons.append("different_conditions_or_samples")
            elif cond_a != cond_b and (cond_a or cond_b):
                decision = "not_merged"
                reasons.append("conditions_reported_in_only_one_paper_not_transferable")
            if vals_diff:
                decision = "not_merged"
                reasons.append("different_reported_values")
            if C.looks_generic_term(na["label"], policy) and C.looks_generic_term(nb["label"], policy):
                if decision == "candidate_same_concept":
                    decision = "not_merged"
                reasons.append("generic_term_does_not_identify_physical_object")
            al = {
                "alignment_id": "AL-" + C.short_hash("align", na["label"], sa, nb["label"], sb, decision, n=8),
                "term_a": na["label"], "term_b": nb["label"],
                "type_a": na.get("type"), "type_b": nb.get("type"),
                "source_a": sa, "source_b": sb,
                "node_a": na["node_id"], "node_b": nb["node_id"],
                "evidence_a": ev_a, "evidence_b": ev_b,
                "conditions_a": cond_a, "conditions_b": cond_b,
                "values_a": vals_a, "values_b": vals_b,
                "decision": decision,
                "reasons": reasons or (["identical_normalized_label_in_two_sources; kept separate until an explicit two-sided merge basis exists"]
                                       if decision == "candidate_same_concept" else reasons),
                "basis": "deterministic_cross_paper_label_match",
                "origin": "build",
            }
            auto_align_count += 1
            if decision == "candidate_same_concept":
                alignment_candidates.append(al)
            else:
                non_merge_records.append({
                    "merge_id": "NM-" + C.short_hash("nm", na["label"], sa, nb["label"], sb, n=8),
                    "scope": "cross_source", "decision": "not_merged",
                    "term_a": na["label"], "term_b": nb["label"],
                    "source_a": sa, "source_b": sb,
                    "node_a": na["node_id"], "node_b": nb["node_id"],
                    "reasons": reasons, "conditions_a": cond_a, "conditions_b": cond_b,
                    "evidence_a": ev_a, "evidence_b": ev_b,
                    "basis": "same label in two papers does not establish the same physical sample/model/dataset/condition",
                })
                _new_conflict(conflict_records, "same_label_different_context", na["label"], sa, sb,
                              "not_merged", reasons, evidence_a=ev_a, evidence_b=ev_b,
                              conditions_a=cond_a, conditions_b=cond_b, values_a=vals_a, values_b=vals_b,
                              node_a=na["node_id"], node_b=nb["node_id"],
                              basis="same normalized label with different conditions/samples/values or generic term")

    # explicit contradiction edges and support-vs-contradiction pairs
    for e in edges:
        if e.get("type") == "contradicts":
            _new_conflict(conflict_records, "explicit_contradiction_relation",
                          "%s / %s" % (e["subject_label"], e["object_label"]),
                          e["source_id"], e["source_id"], "recorded_not_resolved",
                          ["author_states_contradiction"],
                          evidence_a=e["evidence"][0], basis=e["quote"])
    polarity = {}
    for e in edges:
        if e.get("type") in ("supports", "contradicts"):
            pkey = (e.get("subject"), e.get("object"), tuple(sorted(set(e.get("conditions") or []))))
            polarity.setdefault(pkey, []).append(e)
    for pkey, elist in sorted(polarity.items()):
        types = {e["type"] for e in elist}
        if "supports" in types and "contradicts" in types:
            a = next(e for e in elist if e["type"] == "supports")
            b = next(e for e in elist if e["type"] == "contradicts")
            _new_conflict(conflict_records, "supports_vs_contradicts",
                          "%s / %s" % (a["subject_label"], a["object_label"]),
                          a["source_id"], b["source_id"], "recorded_not_resolved",
                          ["conflicting_evidence_across_edges"],
                          evidence_a=a["evidence"][0], evidence_b=b["evidence"][0],
                          basis="opposite polarity assertions on the same nodes/conditions were both preserved and not collapsed into one conclusion")

    # ------------------------------------------------------------------ #
    # 5. uncertainty + summary + decisions finalisation
    # ------------------------------------------------------------------ #
    uncertainty = []
    for s in sources:
        if not s.get("doi") and not s.get("title") and not s.get("authors"):
            uncertainty.append(C.uncertainty_item(
                len(uncertainty) + 1, "sources.%s.metadata" % s.get("source_id"),
                "no bibliographic metadata was declared for this source_id; metadata was not copied from another paper",
                s.get("manifest_basis") or "observed_in_paragraphs"))
        if str(s.get("source_id", "")).startswith("src-") or s.get("mapping_basis", "").startswith("file_order_fallback"):
            uncertainty.append(C.uncertainty_item(
                len(uncertainty) + 1, "sources.%s.identity" % s.get("source_id"),
                "source_id was assigned by file order; cross-paper identity is a candidate alignment only",
                s.get("mapping_basis") or "file_order_fallback"))
    for ab in graph_abstentions:
        if ab.get("reason") in ("not_reported_in_source", "relation_unresolved_no_endpoint",
                                "cooccurrence_only_no_relation_cue") or "ambig" in str(ab.get("reason")):
            uncertainty.append(C.uncertainty_item(
                len(uncertainty) + 1, ab.get("field") or "relation",
                "%s: %s" % (ab.get("reason"), str(ab.get("candidate"))[:160]),
                ab.get("abstention_id")))
    for nm in non_merge_records:
        uncertainty.append(C.uncertainty_item(
            len(uncertainty) + 1, "alignment.%s" % nm.get("term_a"),
            "same-name term not merged: " + ",".join(nm.get("reasons") or []),
            "non_merge:" + str(nm.get("merge_id"))))

    evidence_refs = 0
    for n in nodes:
        evidence_refs += len(n.get("evidence") or [])
    for e in edges:
        evidence_refs += len(e.get("evidence") or [])
    measured = {
        "paragraphs_read": len(paragraphs),
        "sources_read": len(sources),
        "entity_candidates": len(cands),
        "nodes": len(nodes),
        "edges": len(edges),
        "direct_edges": sum(1 for e in edges if e.get("direct_evidence")),
        "cited_or_indirect_edges": sum(1 for e in edges if not e.get("direct_evidence")),
        "abstentions": len(graph_abstentions),
        "alignment_candidates": len(alignment_candidates),
        "non_merge_records": len(non_merge_records),
        "conflict_records": len(conflict_records),
        "merge_records": len(merge_records),
        "condition_split_records": len(condition_splits),
        "evidence_refs": evidence_refs,
        "evidence_items_verified": sum(1 for n in nodes for ev in n.get("evidence") or [] if ev.get("quote_verified"))
                                 + sum(1 for e in edges for ev in e.get("evidence") or [] if ev.get("quote_verified")),
    }
    graph = {
        "schema": policy.get("graph_schema"),
        "case_id": case_id,
        "skill": {"name": policy.get("skill_name"), "version": policy.get("skill_version")},
        "policy_digest": C.policy_digest(policy),
        "sources": sources,
        "nodes": nodes,
        "edges": edges,
        "merge_records": merge_records,
        "alignment_candidates": alignment_candidates,
        "non_merge_records": non_merge_records,
        "conflict_records": conflict_records,
        "condition_split_records": condition_splits,
        "abstentions": graph_abstentions,
        "decisions": graph_decisions,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "measured": measured,
        "limits": {
            "locator_kind": "organiser paragraph ID from the supplied material; NO PDF page numbers exist in this package",
            "cross_paper_policy": policy.get("merge_policies", {}).get("cross_paper_default"),
        },
    }
    return graph


def merge_prior_graph(graph, prior_graph, policy, decisions):
    """Incremental update: retain prior nodes/edges that the new input does not mention.

    Node IDs of entities that appear in both graphs are preserved by build_graph;
    here we only carry over prior items that are absent from the current build,
    recording every retention in change_records.  Nothing is deleted.
    """
    if not isinstance(prior_graph, dict):
        return graph
    lim = policy.get("limits", {})
    max_ev_node = int(lim.get("max_evidence_per_node", 8))
    max_ev_edge = int(lim.get("max_evidence_per_edge", 8))
    nodes_by_id = {n.get("node_id"): n for n in graph.get("nodes") or []}
    edges_by_id = {e.get("edge_id"): e for e in graph.get("edges") or []}
    changes = graph.setdefault("change_records", [])
    retained_nodes = 0
    retained_edges = 0
    for pn in prior_graph.get("nodes") or []:
        if not isinstance(pn, dict) or not pn.get("node_id"):
            continue
        nid = pn["node_id"]
        if nid in nodes_by_id:
            continue  # already matched and re-derived by build_graph
        new_node = dict(pn)
        new_node["retained_from_prior"] = True
        new_node["evidence"] = list(pn.get("evidence") or [])[:max_ev_node]
        graph["nodes"].append(new_node)
        nodes_by_id[nid] = new_node
        retained_nodes += 1
        changes.append({
            "action": "node_retained_from_prior",
            "node_id": nid,
            "entity": pn.get("label"),
            "basis": "prior graph node is not mentioned in the new input; kept unchanged with its original node_id",
        })
    for pe in prior_graph.get("edges") or []:
        if not isinstance(pe, dict) or not pe.get("edge_id"):
            continue
        eid = pe["edge_id"]
        if eid in edges_by_id:
            continue
        if pe.get("subject") not in nodes_by_id or pe.get("object") not in nodes_by_id:
            decisions.append(C.decision(
                "PRIOR_EDGE_ENDPOINT_MISSING", "edge.subject/object",
                {"edge_id": eid, "subject": pe.get("subject"), "object": pe.get("object")},
                "both endpoints present in the merged node set",
                "prior edge not carried over because one endpoint is missing from the merged graph"))
            continue
        new_edge = dict(pe)
        new_edge["retained_from_prior"] = True
        new_edge["evidence"] = list(pe.get("evidence") or [])[:max_ev_edge]
        graph["edges"].append(new_edge)
        edges_by_id[eid] = new_edge
        retained_edges += 1
        changes.append({
            "action": "edge_retained_from_prior",
            "edge_id": eid,
            "type": pe.get("type"),
            "basis": "prior graph edge is not re-derived from the new input; kept unchanged with its original edge_id",
        })
    # carry prior sources that are not part of the new input
    have_src = {s.get("source_id") for s in graph.get("sources") or []}
    for ps in prior_graph.get("sources") or []:
        if not isinstance(ps, dict) or not ps.get("source_id"):
            continue
        if ps["source_id"] in have_src:
            continue
        copy = dict(ps)
        copy["carried_from_prior"] = True
        graph["sources"].append(copy)
        have_src.add(ps["source_id"])
    graph["nodes"].sort(key=lambda n: str(n.get("node_id")))
    graph["edges"].sort(key=lambda e: str(e.get("edge_id")))
    # recompute degree / context / measured block from the merged artefact
    edges_by_node = {}
    for e in graph["edges"]:
        for nid in (e.get("subject"), e.get("object")):
            edges_by_node.setdefault(nid, []).append(e)
    for n in graph["nodes"]:
        n["degree"] = len(edges_by_node.get(n.get("node_id"), []))
        if "context_conditions" not in n:
            n["context_conditions"] = _node_context_conditions(n, edges_by_node)
        if "reported_values" not in n:
            n["reported_values"] = _node_reported_values(n, edges_by_node)
    measured = graph.setdefault("measured", {})
    measured["nodes"] = len(graph["nodes"])
    measured["edges"] = len(graph["edges"])
    measured["direct_edges"] = sum(1 for e in graph["edges"] if e.get("direct_evidence"))
    measured["cited_or_indirect_edges"] = sum(1 for e in graph["edges"] if not e.get("direct_evidence"))
    measured["sources_read"] = len(graph["sources"])
    measured["evidence_refs"] = (sum(len(n.get("evidence") or []) for n in graph["nodes"])
                                 + sum(len(e.get("evidence") or []) for e in graph["edges"]))
    measured["evidence_items_verified"] = (
        sum(1 for n in graph["nodes"] for ev in n.get("evidence") or [] if ev.get("quote_verified"))
        + sum(1 for e in graph["edges"] for ev in e.get("evidence") or [] if ev.get("quote_verified")))
    measured["retained_prior_nodes"] = retained_nodes
    measured["retained_prior_edges"] = retained_edges
    graph["change_records"] = changes
    cross_align_merged_graph(graph, policy, decisions)
    return graph


def _shared_label_keys(node):
    keys = {C.label_key(node.get("label"))}
    keys.update(C.label_key(a) for a in node.get("aliases") or [])
    for ml in node.get("merged_labels") or []:
        if isinstance(ml, dict) and ml.get("label"):
            keys.add(C.label_key(ml.get("label")))
    return {k for k in keys if k}


def cross_align_merged_graph(graph, policy, decisions):
    """Recompute cross-source candidate alignments on a merged (incremental) graph.

    build_graph aligns nodes that were candidates in the current input; after a
    prior graph is merged in, new-paper nodes can share a label with prior nodes
    from other sources.  This pass records those pairs with the same rules:
    never auto-merge, block on type/condition/value differences, record a
    conflict/non-merge with reasons, otherwise keep a candidate alignment.
    """
    lim = policy.get("limits", {})
    max_align = int(lim.get("max_alignment_records", 200))
    nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
    node_by_id = {n.get("node_id"): n for n in nodes}
    aligns = graph.setdefault("alignment_candidates", [])
    non_merges = graph.setdefault("non_merge_records", [])
    conflicts = graph.setdefault("conflict_records", [])

    def pair_key(a, b, sa, sb):
        ka = C.label_key(a)
        kb = C.label_key(b)
        return frozenset([(str(sa), ka), (str(sb), kb)])

    recorded = set()
    for rec in list(aligns) + list(non_merges):
        if isinstance(rec, dict):
            recorded.add(pair_key(rec.get("term_a"), rec.get("term_b"),
                                  rec.get("source_a"), rec.get("source_b")))
    label_to_nodes = {}
    for n in nodes:
        for k in _shared_label_keys(n):
            label_to_nodes.setdefault(k, set()).add(n.get("node_id"))
    added = 0
    for key in sorted(label_to_nodes.keys()):
        nids = sorted(x for x in label_to_nodes[key] if x in node_by_id)
        if len(nids) < 2:
            continue
        for i in range(len(nids)):
            for j in range(i + 1, len(nids)):
                na, nb = node_by_id[nids[i]], node_by_id[nids[j]]
                sas = sorted(set(na.get("source_ids") or []))
                sbs = sorted(set(nb.get("source_ids") or []))
                common = set(sas) & set(sbs)
                for sa in sas:
                    for sb in sbs:
                        if sa == sb or sa in common or sb in common:
                            continue
                        pk = pair_key(na.get("label"), nb.get("label"), sa, sb)
                        if pk in recorded:
                            continue
                        if added >= max_align:
                            decisions.append(C.decision(
                                "ALIGNMENT_CAP", "alignments.count", added + 1, max_align,
                                "additional merged-graph alignment candidates were not recorded"))
                            return graph
                        decisions_list = []
                        decision = "candidate_same_concept"
                        if na.get("type") != nb.get("type"):
                            decision = "not_merged"
                            decisions_list.append("type_mismatch")
                        cond_a = na.get("context_conditions") or []
                        cond_b = nb.get("context_conditions") or []
                        if cond_a and cond_b and set(cond_a) != set(cond_b):
                            decision = "not_merged"
                            decisions_list.append("different_conditions_or_samples")
                        elif cond_a != cond_b and (cond_a or cond_b):
                            decision = "not_merged"
                            decisions_list.append("conditions_reported_in_only_one_paper_not_transferable")
                        vals_a = na.get("reported_values") or []
                        vals_b = nb.get("reported_values") or []
                        if vals_a and vals_b:
                            set_a = {(str(v.get("value")), str(v.get("unit"))) for v in vals_a}
                            set_b = {(str(v.get("value")), str(v.get("unit"))) for v in vals_b}
                            if set_a != set_b:
                                decision = "not_merged"
                                decisions_list.append("different_reported_values")
                        if C.looks_generic_term(na.get("label"), policy) and C.looks_generic_term(nb.get("label"), policy):
                            if decision == "candidate_same_concept":
                                decision = "not_merged"
                            decisions_list.append("generic_term_does_not_identify_physical_object")
                        ev_a = {"source_id": sa,
                                "paragraph_id": str((na.get("evidence") or [{}])[0].get("paragraph_id"))
                                if na.get("evidence") else None,
                                "quote": (na.get("evidence") or [{}])[0].get("quote"),
                                "quote_verified": True,
                                "locator_kind": (na.get("evidence") or [{}])[0].get("locator_kind")}
                        ev_b = {"source_id": sb,
                                "paragraph_id": str((nb.get("evidence") or [{}])[0].get("paragraph_id"))
                                if nb.get("evidence") else None,
                                "quote": (nb.get("evidence") or [{}])[0].get("quote"),
                                "quote_verified": True,
                                "locator_kind": (nb.get("evidence") or [{}])[0].get("locator_kind")}
                        rec = {
                            "alignment_id": "AL-" + C.short_hash("align", na.get("label"), sa,
                                                                  nb.get("label"), sb, decision, n=8),
                            "term_a": na.get("label"), "term_b": nb.get("label"),
                            "type_a": na.get("type"), "type_b": nb.get("type"),
                            "source_a": sa, "source_b": sb,
                            "node_a": na.get("node_id"), "node_b": nb.get("node_id"),
                            "evidence_a": ev_a, "evidence_b": ev_b,
                            "conditions_a": cond_a, "conditions_b": cond_b,
                            "values_a": vals_a, "values_b": vals_b,
                            "decision": decision,
                            "reasons": decisions_list or [
                                "identical_normalized_label_in_two_sources; kept separate until an explicit two-sided merge basis exists"],
                            "basis": "incremental_cross_source_label_match",
                            "origin": "incremental_merge",
                        }
                        recorded.add(pk)
                        added += 1
                        if decision == "candidate_same_concept":
                            aligns.append(rec)
                        else:
                            nm = {
                                "merge_id": "NM-" + C.short_hash("nm", na.get("label"), sa,
                                                                 nb.get("label"), sb, n=8),
                                "scope": "cross_source", "decision": "not_merged",
                                "term_a": na.get("label"), "term_b": nb.get("label"),
                                "source_a": sa, "source_b": sb,
                                "node_a": na.get("node_id"), "node_b": nb.get("node_id"),
                                "reasons": decisions_list,
                                "conditions_a": cond_a, "conditions_b": cond_b,
                                "evidence_a": ev_a, "evidence_b": ev_b,
                                "basis": "same label in two papers does not establish the same physical sample/model/dataset/condition",
                            }
                            non_merges.append(nm)
                            _new_conflict(conflicts, "same_label_different_context", na.get("label"),
                                          sa, sb, "not_merged", decisions_list, evidence_a=ev_a,
                                          evidence_b=ev_b, conditions_a=cond_a, conditions_b=cond_b,
                                          values_a=vals_a, values_b=vals_b,
                                          node_a=na.get("node_id"), node_b=nb.get("node_id"),
                                          basis="incremental cross-source label match with different context")
    measured = graph.setdefault("measured", {})
    measured["alignment_candidates"] = len(aligns)
    measured["non_merge_records"] = len(non_merges)
    measured["conflict_records"] = len(conflicts)
    return graph
