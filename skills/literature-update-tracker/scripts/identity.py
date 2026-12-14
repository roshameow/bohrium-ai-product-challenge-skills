#!/usr/bin/env python3
"""Conservative identity clustering and version-chain construction.

Two different questions are answered here and deliberately kept apart:

* **Identity** -- do two supplied records describe the same work?
* **Versioning** -- which node of the work is a preprint, a revised preprint, the
  published article, a correction or a retraction?

Identity is stateful: a work family receives one ``work_uid`` the first time it
is observed and keeps it for the lifetime of the subscription.  When a later
window supplies a DOI for a family that started as an arXiv preprint, the
identifier basis evolves while the uid stays fixed, so alerts, watermarks and
deliveries remain stable.

Nothing is merged on title similarity alone.
"""

from __future__ import annotations

from normalize import (
    content_hash,
    jaccard,
    normalize_arxiv,
    normalize_doi,
    sha256_text,
    title_key,
    token_set,
    version_rank,
)

AUTO = "auto_merge"
REVIEW = "manual_review"
DISTINCT = "distinct"

POST_PUBLICATION_ROLES = {"correction", "retraction", "commentary"}


# ---------------------------------------------------------------------------
# Record fingerprints and strong keys
# ---------------------------------------------------------------------------

def record_fingerprint(record):
    """Content-derived identity of one supplied record.

    Independent of window, material path and run time, so the same row exported
    twice in consecutive cumulative snapshots is recognised as already seen.
    """
    arxiv = record.get("arxiv") or {}
    basis = {
        "source_id": record.get("source_id"),
        "doi": record.get("doi"),
        "arxiv": arxiv.get("base") if isinstance(arxiv, dict) else None,
        "arxiv_version": arxiv.get("version") if isinstance(arxiv, dict) else None,
        "pmid": record.get("pmid"),
        "pmcid": record.get("pmcid"),
        "title_key": record.get("title_key"),
        "published_at": record.get("published_at") and record["published_at"].isoformat(),
        "version_label": record.get("version_label"),
    }
    return "rf_" + sha256_text(content_hash(basis))[:20]


def strong_keys(record):
    keys = []
    if record.get("doi"):
        keys.append("doi:" + record["doi"])
    if record.get("arxiv_base"):
        keys.append("arxiv:" + record["arxiv_base"])
    if record.get("pmid"):
        keys.append("pmid:" + record["pmid"])
    if record.get("pmcid"):
        keys.append("pmcid:" + record["pmcid"])
    return keys


def relation_target_keys(record):
    """Persistent identifiers a source-declared relation points at."""
    keys = set()
    for relation in record.get("relations") or []:
        target = relation.get("target_doi")
        if not target:
            continue
        normalized = normalize_doi(target)
        if normalized["value"]:
            keys.add("doi:" + normalized["value"])
    return keys


def node_role(record):
    ptype = record.get("publication_type")
    label = record.get("version_label") or "unknown"
    if ptype == "retraction" or label == "retraction":
        return "retraction"
    if ptype == "correction" or label == "correction":
        return "correction"
    if ptype == "commentary":
        return "commentary"
    if ptype == "preprint" or label.startswith("preprint"):
        return "preprint_version"
    if label == "published" or ptype in ("published", "review"):
        return "primary_version"
    return "related_update"


def is_post_publication(record):
    return node_role(record) in POST_PUBLICATION_ROLES


def _supported_version_family(records):
    """Whether distinct DOI values are explained by supplied version evidence."""
    roles = {node_role(record) for record in records}
    if "preprint_version" in roles and "primary_version" in roles:
        return True
    dois = {record.get("doi") for record in records if record.get("doi")}
    for record in records:
        if not is_post_publication(record):
            continue
        if relation_target_keys(record) & {"doi:" + doi for doi in dois}:
            return True
    return False


def _component_conflicts(uf, left, right, records):
    """Return identifier kinds that would conflict after a transitive union."""
    roots = {uf.find(left), uf.find(right)}
    members = [record for index, record in enumerate(records)
               if uf.find(index) in roots]
    conflicts = []
    fields = (("doi", "doi"), ("pmid", "pmid"),
              ("pmcid", "pmcid"), ("arxiv", "arxiv_base"))
    for label, field in fields:
        values = {record.get(field) for record in members if record.get(field)}
        if len(values) <= 1:
            continue
        if label == "doi" and _supported_version_family(members):
            continue
        conflicts.append(label)
    return conflicts


# ---------------------------------------------------------------------------
# Union-find
# ---------------------------------------------------------------------------

class _UnionFind:
    def __init__(self, size):
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, item):
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != root:
            self.parent[item], item = root, self.parent[item]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1
        return True


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------

def cluster_window(records, prior_works, policy):
    """Group one window's records into work clusters.

    Returns ``(clusters, pair_decisions)`` where every pair decision is
    explainable and no automatic merge relies on title similarity alone.
    """
    active = [r for r in records if not r.get("malformed")]
    pair_decisions = []
    uf = _UnionFind(len(active))

    # -- rule 1: shared persistent identifier ------------------------------
    key_map = {}
    for index, record in enumerate(active):
        for key in strong_keys(record):
            key_map.setdefault(key, []).append(index)
    for key, members in sorted(key_map.items()):
        if len(members) < 2:
            continue
        for other in members[1:]:
            conflicts = _component_conflicts(uf, members[0], other, active)
            if conflicts:
                pair_decisions.append({
                    "rule": "shared_identifier_but_conflicting_identity",
                    "identifier": key,
                    "records": [active[members[0]]["record_id"],
                                active[other]["record_id"]],
                    "decision": REVIEW,
                    "confidence": "low",
                    "notes": ["shared %s did not override conflicting %s; "
                              "the records remain separate pending review"
                              % (key, ", ".join(conflicts))],
                })
                continue
            merged = uf.union(members[0], other)
            if merged:
                pair_decisions.append({
                    "rule": "shared_persistent_identifier",
                    "identifier": key,
                    "records": [active[members[0]]["record_id"],
                                active[other]["record_id"]],
                    "decision": AUTO,
                    "confidence": "high",
                    "notes": ["records share the normalized identifier %s" % key],
                })

    # -- rule 1b: source-declared relation target (correction/retraction) --
    for index, record in enumerate(active):
        targets = relation_target_keys(record)
        if not targets:
            continue
        for other_index, other in enumerate(active):
            if other_index == index:
                continue
            if targets & set(strong_keys(other)):
                if uf.union(index, other_index):
                    pair_decisions.append({
                        "rule": "declared_relation_target",
                        "identifier": sorted(targets & set(strong_keys(other)))[0],
                        "records": [record["record_id"], other["record_id"]],
                        "decision": AUTO,
                        "confidence": "high",
                        "notes": ["the notice names this work's persistent "
                                  "identifier as its target"],
                    })

    # -- rule 2: conservative title + author + year linkage ---------------
    title_groups = {}
    for index, record in enumerate(active):
        if not record.get("title_key"):
            continue
        title_groups.setdefault(record["title_key"], []).append(index)
    for tkey, members in sorted(title_groups.items()):
        if len(members) < 2:
            continue
        for i, left in enumerate(members):
            for right in members[i + 1:]:
                decision = _title_pair_decision(active[left], active[right])
                if decision["decision"] == AUTO:
                    conflicts = _component_conflicts(uf, left, right, active)
                    if conflicts and not _supported_version_family(
                            [active[left], active[right]]):
                        decision["decision"] = REVIEW
                        decision["confidence"] = "low"
                        decision["notes"].append(
                            "the proposed union would create conflicting %s"
                            % ", ".join(conflicts))
                        pair_decisions.append(decision)
                    elif uf.union(left, right):
                        pair_decisions.append(decision)
                elif decision["decision"] == REVIEW:
                    pair_decisions.append(decision)

    # -- rule 3: near-title review candidates (never auto) ----------------
    fuzzy_threshold = float(policy.get("fuzzy_title_threshold", 0.92))
    if fuzzy_threshold < 1.0:
        blocks = {}
        for index, record in enumerate(active):
            tokens = set(record.get("title_tokens") or [])
            if len(tokens) < 4:
                continue
            for token in sorted(tokens)[:4]:
                blocks.setdefault(token, []).append(index)
        seen_pairs = set()
        for token, members in sorted(blocks.items()):
            if len(members) < 2 or len(members) > 40:
                continue
            for i, left in enumerate(members):
                for right in members[i + 1:]:
                    pair = (min(left, right), max(left, right))
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    if uf.find(left) == uf.find(right):
                        continue
                    score = jaccard(set(active[left].get("title_tokens") or []),
                                    set(active[right].get("title_tokens") or []))
                    if score < fuzzy_threshold:
                        continue
                    pair_decisions.append(_near_title_decision(
                        active[left], active[right], score, fuzzy_threshold))

    # -- assemble raw groups ---------------------------------------------
    groups = {}
    for index in range(len(active)):
        groups.setdefault(uf.find(index), []).append(active[index])

    clusters = []
    for root in sorted(groups, key=lambda r: min(
            int(rec["record_id"][1:]) for rec in groups[r])):
        members = sorted(groups[root], key=lambda r: int(r["record_id"][1:]))
        clusters.append(_build_cluster(members, prior_works, pair_decisions))
    clusters.sort(key=lambda c: c["order_index"])
    return clusters, pair_decisions


def _title_pair_decision(left, right):
    base = {
        "rule": "normalized_title_plus_author_year",
        "records": [left["record_id"], right["record_id"]],
        "title": left.get("title"),
        "components": {},
        "notes": [],
    }
    # Post-publication notices are related nodes, never duplicates of the article.
    if is_post_publication(left) or is_post_publication(right):
        base["decision"] = DISTINCT
        base["confidence"] = "high"
        base["notes"].append("correction/retraction nodes are related records, "
                             "not duplicate article records")
        return base
    left_doi, right_doi = left.get("doi"), right.get("doi")
    authors_overlap = len(set(left.get("author_keys") or []) &
                          set(right.get("author_keys") or []))
    year_gap = None
    if left.get("year") and right.get("year"):
        year_gap = abs(int(left["year"]) - int(right["year"]))
    same_venue = bool(left.get("venue") and right.get("venue") and
                      left["venue"].casefold() == right["venue"].casefold())
    base["components"] = {
        "title_equal": True,
        "author_overlap": authors_overlap,
        "year_gap": year_gap,
        "same_venue": same_venue,
        "doi_left": left_doi,
        "doi_right": right_doi,
    }
    if left_doi and right_doi:
        left_norm = normalize_doi(left_doi)["value"]
        right_norm = normalize_doi(right_doi)["value"]
        if left_norm is None or right_norm is None:
            base["decision"] = REVIEW
            base["confidence"] = "low"
            base["notes"].append(
                "identical normalized title but at least one supplied DOI does "
                "not normalize; the identifier cannot prove identity, so the "
                "pair is reviewed instead of merged")
            return base
        if left_norm != right_norm:
            roles = {node_role(left), node_role(right)}
            if (roles == {"preprint_version", "primary_version"}
                    and authors_overlap >= 1
                    and (year_gap is None or year_gap <= 1)):
                base["decision"] = AUTO
                base["confidence"] = "medium"
                base["notes"].append(
                    "distinct preprint and journal DOIs are retained as version "
                    "nodes; title, author and year support one work family")
                return base
            base["decision"] = REVIEW
            base["confidence"] = "low"
            base["notes"].append("identical normalized title but conflicting DOIs")
            return base
    if authors_overlap >= 1 and (year_gap is None or year_gap <= 1):
        base["decision"] = AUTO
        base["confidence"] = "high" if authors_overlap >= 1 and year_gap == 0 else "medium"
        base["notes"].append("identical normalized title with author/year support")
        return base
    base["decision"] = REVIEW
    base["confidence"] = "low"
    base["notes"].append("identical normalized title but author/year support is "
                         "insufficient for an automatic merge")
    return base


def _near_title_decision(left, right, score, threshold):
    authors_overlap = len(set(left.get("author_keys") or []) &
                          set(right.get("author_keys") or []))
    year_gap = None
    if left.get("year") and right.get("year"):
        year_gap = abs(int(left["year"]) - int(right["year"]))
    decision = REVIEW if (authors_overlap >= 1 and (year_gap is None or year_gap <= 1)) else DISTINCT
    return {
        "rule": "near_title_review_candidate",
        "records": [left["record_id"], right["record_id"]],
        "title": left.get("title"),
        "components": {
            "title_jaccard": round(score, 4),
            "threshold": threshold,
            "author_overlap": authors_overlap,
            "year_gap": year_gap,
        },
        "decision": decision,
        "confidence": "low",
        "notes": ["title similarity alone never auto-merges"],
    }


def _build_cluster(members, prior_works, pair_decisions):
    member_ids = {rec["record_id"] for rec in members}
    # Pairs that touch this cluster are kept even when the counterpart record
    # stayed in a different cluster: that is exactly the unresolved case a
    # reviewer must see, and silently dropping it would hide a conflict.
    relevant_pairs = [p for p in pair_decisions
                      if set(p["records"]) & member_ids]
    conflicts, reviews = _detect_conflicts(members)
    cluster = _freeze_cluster(
        members,
        prior_uid=_match_prior(members, prior_works),
        conflicts=conflicts,
        reviews=reviews,
        pair_decisions=relevant_pairs,
        order_index=min(int(r["record_id"][1:]) for r in members),
    )
    return cluster


def _detect_conflicts(members):
    conflicts = []
    reviews = []
    dois = sorted({r["doi"] for r in members if r.get("doi")})
    if len(dois) > 1 and not _supported_version_family(members):
        conflicts.append({
            "kind": "conflicting_doi",
            "values": dois,
            "records": [r["record_id"] for r in members if r.get("doi")],
            "resolution": "not_automatically_resolved",
            "action": "verify each DOI against the supplied source row before "
                      "treating these rows as one work",
        })
    pmids = sorted({r["pmid"] for r in members if r.get("pmid")})
    if len(pmids) > 1:
        conflicts.append({
            "kind": "conflicting_pmid",
            "values": pmids,
            "records": [r["record_id"] for r in members if r.get("pmid")],
            "resolution": "cluster_retained_but_flagged",
        })
    years = sorted({int(r["year"]) for r in members if r.get("year")})
    if years and (years[-1] - years[0]) > 3:
        conflicts.append({
            "kind": "year_spread",
            "values": years,
            "resolution": "flagged_for_review",
        })
    for record in members:
        bad = [entry for entry in record.get("identifier_ledger", [])
               if not entry["ok"]]
        for entry in bad:
            reviews.append({
                "kind": "rejected_identifier",
                "record": record["record_id"],
                "identifier_kind": entry["kind"],
                "raw": entry["raw"],
                "rule": entry["rule"],
                "reason": (entry.get("rejected") or {}).get("reason"),
            })
    return conflicts, reviews


def _match_prior(members, prior_works):
    """Find the existing work uid this cluster belongs to, if any."""
    if not prior_works:
        return None
    keys = set()
    for record in members:
        keys.update(strong_keys(record))
        keys.update(relation_target_keys(record))
    title_keys = {r["title_key"] for r in members if r.get("title_key")}
    author_keys = set()
    for record in members:
        author_keys.update(record.get("author_keys") or [])
    scored = []
    for uid, work in prior_works.items():
        prior_keys = set(work.get("strong_keys") or [])
        overlap = keys & prior_keys
        score = 0
        reason = None
        if overlap:
            score = 100 + len(overlap)
            reason = "shared_persistent_identifier"
        elif title_keys & set(work.get("title_keys") or []):
            prior_authors = set(work.get("author_keys") or [])
            if author_keys & prior_authors:
                score = 50 + len(author_keys & prior_authors)
                reason = "shared_normalized_title_and_author"
            elif not author_keys or not prior_authors:
                score = 20
                reason = "shared_normalized_title_without_author_check"
        if score:
            scored.append((score, work.get("first_window") or "", uid, reason, sorted(overlap)))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    best = scored[0]
    if len(scored) > 1 and scored[1][0] == best[0]:
        # A tie is not enough evidence to attach a new cluster to one prior
        # family. Keeping it separate is conservative and replayable.
        return None
    return best[2]


def _identity_basis(members):
    for record in members:
        if record.get("doi"):
            return "doi:" + record["doi"]
    for record in members:
        if record.get("arxiv_base"):
            return "arxiv:" + record["arxiv_base"]
    for record in members:
        if record.get("pmid"):
            return "pmid:" + record["pmid"]
    for record in members:
        if record.get("pmcid"):
            return "pmcid:" + record["pmcid"]
    first = members[0]
    return "title_author_year:%s|%s|%s" % (
        first.get("title_key"), (first.get("author_keys") or [""])[0],
        first.get("year") or "unknown")


def _freeze_cluster(members, prior_uid, conflicts, reviews, pair_decisions,
                    order_index):
    basis = _identity_basis(members)
    if prior_uid:
        uid = prior_uid
        identity_origin = "matched_existing_work"
    else:
        seed = content_hash({
            "basis": basis,
            "first_node": record_fingerprint(members[0]),
        })
        uid = "w_" + seed[:12]
        identity_origin = "created_in_this_window"
    nodes = []
    for record in sorted(members, key=_node_sort_key):
        nodes.append({
            "record_id": record["record_id"],
            "window_id": record.get("window_id"),
            "fingerprint": record_fingerprint(record),
            "source_id": record["source_id"],
            "role": node_role(record),
            "version_label": record.get("version_label"),
            "version_rank": version_rank(record.get("version_label")),
            "doi": record.get("doi"),
            "arxiv": record.get("arxiv"),
            "arxiv_base": record.get("arxiv_base"),
            "arxiv_version": record.get("arxiv_version"),
            "pmid": record.get("pmid"),
            "pmcid": record.get("pmcid"),
            "published_at": record.get("published_at").isoformat()
            if record.get("published_at") else None,
            "published_precision": record.get("published_precision"),
            "indexed_at": record.get("indexed_at").isoformat()
            if record.get("indexed_at") else None,
            "indexed_basis": record.get("indexed_basis"),
            "title": record.get("title"),
            "venue": record.get("venue"),
            "year": record.get("year"),
            "material": record.get("material"),
            "record_hash": record.get("raw_content_sha256"),
            "retry_batch_member": bool(record.get("retry_batch_member")),
        })
    return {
        "work_uid": uid,
        "identity_basis": basis,
        "identity_origin": identity_origin,
        "prior_uid": prior_uid,
        "order_index": order_index,
        "records": members,
        "record_ids": [r["record_id"] for r in members],
        "nodes": nodes,
        "title_keys": sorted({r["title_key"] for r in members if r.get("title_key")}),
        "titles": _unique([r["title"] for r in members if r.get("title")]),
        "authors": _ordered_authors(members),
        "author_keys": sorted({k for r in members for k in (r.get("author_keys") or [])}),
        "strong_keys": sorted({k for r in members for k in strong_keys(r)}),
        "relation_targets": sorted({k for k in
                                    (relation_target_keys(r) for r in members)
                                    for k in k}),
        "doi_set": sorted({r["doi"] for r in members if r.get("doi")}),
        "arxiv_bases": sorted({r["arxiv_base"] for r in members if r.get("arxiv_base")}),
        "pmids": sorted({r["pmid"] for r in members if r.get("pmid")}),
        "pmcids": sorted({r["pmcid"] for r in members if r.get("pmcid")}),
        "year": min([r["year"] for r in members if r.get("year")], default=None),
        "venue": _most_common([r["venue"] for r in members if r.get("venue")]),
        "conflicts": conflicts,
        "reviews": reviews,
        "pair_decisions": pair_decisions,
        "requires_review": bool(conflicts) or any(
            p["decision"] == REVIEW for p in pair_decisions),
        "post_publication_roles": sorted({n["role"] for n in nodes
                                          if n["role"] in POST_PUBLICATION_ROLES}),
    }


def _node_sort_key(record):
    role = node_role(record)
    rank = version_rank(record.get("version_label"))
    published = record.get("published_at")
    return (0 if role in ("preprint_version", "primary_version") else 1,
            rank, published.isoformat() if published else "",
            record["record_id"])


def _unique(values):
    out = []
    for value in values:
        if value and value not in out:
            out.append(value)
    return out


def _ordered_authors(members):
    """Author list in supplied order, de-duplicated, capped for output size.

    Prefers the member that carries the longest author list (normally the
    published version) instead of merging unrelated partial lists.
    """
    best = []
    for record in members:
        authors = [a for a in (record.get("authors") or []) if a]
        if len(authors) > len(best):
            best = authors
    out = []
    for author in best:
        if isinstance(author, str):
            key = author.casefold()
            if any((a.casefold() if isinstance(a, str) else "|") == key
                   for a in out):
                continue
            if len(out) >= 40:
                break
            out.append(author)
            continue
        key = (author.get("family") or "").casefold() + "|" + (
            author.get("given") or "").casefold()
        if any((((a.get("family") or "") + "|" + (a.get("given") or ""))
                .casefold()) == key for a in out if isinstance(a, dict)):
            continue
        out.append(author)
    return out[:40]


def _most_common(values):
    if not values:
        return None
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


# ---------------------------------------------------------------------------
# Version chain
# ---------------------------------------------------------------------------

def build_chain(cluster, declared_relations=None):
    """Order a work family into a visible preprint -> published -> notice chain."""
    nodes = list(cluster["nodes"])
    preprints = [n for n in nodes if n["role"] == "preprint_version"]
    published = [n for n in nodes if n["role"] == "primary_version"]
    corrections = [n for n in nodes if n["role"] == "correction"]
    retractions = [n for n in nodes if n["role"] == "retraction"]
    commentary = [n for n in nodes if n["role"] == "commentary"]
    others = [n for n in nodes if n["role"] == "related_update"]

    preprints.sort(key=lambda n: (n.get("arxiv_version") or 1,
                                 n.get("published_at") or "",
                                 n["record_id"]))
    published.sort(key=lambda n: (n.get("published_at") or "", n["record_id"]))
    chain = []
    edges = []
    previous = None
    for node in preprints:
        chain.append(_chain_entry(node, "preprint"))
        if previous is not None:
            if _same_version(previous, node):
                edges.append(_edge(
                    previous, node, "duplicate_source_version",
                    "the same preprint version was supplied by more than one "
                    "source; it is one version node with several source rows"))
            else:
                edges.append(_edge(previous, node, "revised_by",
                                   "consecutive arXiv versions of one preprint"))
        previous = node
    for node in published:
        chain.append(_chain_entry(node, "published"))
        if previous is not None:
            if _same_version(previous, node):
                edges.append(_edge(
                    previous, node, "duplicate_source_version",
                    "the same published version was supplied by more than one "
                    "source; it is one version node with several source rows"))
            else:
                edges.append(_edge(previous, node, "published_as",
                                   "journal version of the same work"))
        previous = node
    for node in corrections:
        chain.append(_chain_entry(node, "correction"))
        if previous is not None:
            edges.append(_edge(previous, node, "corrected_by",
                               "correction notice attached to this work"))
            previous = node
    for node in retractions:
        chain.append(_chain_entry(node, "retraction"))
        if previous is not None:
            edges.append(_edge(previous, node, "retracted_by",
                               "retraction notice attached to this work"))
            previous = node
    for node in commentary:
        chain.append(_chain_entry(node, "commentary"))
        if previous is not None:
            edges.append(_edge(previous, node, "commented_by",
                               "commentary related to this work"))
    for node in others:
        chain.append(_chain_entry(node, "related"))
    declared = declared_relations or []
    return {
        "nodes": chain,
        "edges": edges,
        "has_preprint": bool(preprints),
        "has_published": bool(published),
        "has_correction": bool(corrections),
        "has_retraction": bool(retractions),
        "declared_relations": declared,
        "latest_node": chain[-1] if chain else None,
    }


def _same_version(left, right):
    """True when two nodes describe the same version from different sources."""
    return (left.get("doi") == right.get("doi")
            and left.get("arxiv_version") == right.get("arxiv_version")
            and left.get("version_label") == right.get("version_label")
            and left.get("published_at") == right.get("published_at"))


def _chain_entry(node, stage):
    return {
        "stage": stage,
        "record_id": node["record_id"],
        "window_id": node.get("window_id"),
        "role": node["role"],
        "version_label": node.get("version_label"),
        "doi": node.get("doi"),
        "arxiv": node.get("arxiv"),
        "arxiv_version": node.get("arxiv_version"),
        "published_at": node.get("published_at"),
        "published_precision": node.get("published_precision"),
        "source_id": node.get("source_id"),
        "title": node.get("title"),
        "venue": node.get("venue"),
    }


def _edge(source, target, relation, reason):
    return {
        "from": source["record_id"],
        "to": target["record_id"],
        "relation": relation,
        "reason": reason,
    }


def work_status(chain):
    if chain["has_retraction"]:
        return "retracted"
    if chain["has_correction"]:
        return "corrected"
    if chain["has_published"]:
        return "published"
    if chain["has_preprint"]:
        return "preprint_only"
    if chain["nodes"]:
        return "related_only"
    return "unknown"


def stage_index(role):
    return {
        "preprint_version": 1,
        "primary_version": 2,
        "correction": 3,
        "retraction": 4,
        "commentary": 5,
        "related_update": 6,
    }.get(role, 9)
