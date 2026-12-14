# Screening and ranking policy

Deduplication answers "how many distinct works are in this snapshot". It does
not answer "which of them address the research question, and on what basis".
This document defines the second layer: a bounded, deterministic screen of the
merged clusters against the query the case declares, plus a ranked candidate
view and the omissions it exposes.

Scope statement (also emitted in every `screening.json`):

> Screening and ranking describe how well each cluster in this local snapshot
> matches the query terms declared in the case. They are not a scientific
> judgement about the literature, not global relevance and not a live search
> result. No cluster is removed from the ledger: excluded clusters are retained
> with their reason.

## 1. What is indexed, and what is not

| Field | Weight | Why |
|---|---|---|
| title | 1.00 | the strongest bibliographic statement of topic |
| abstract | 0.85 | explicit topical text, when the snapshot supplies it |
| venue | 0.45 | journal/proceedings names carry weak topical signal |
| authors | 0.35 | author names carry almost no topical signal; kept for named-author queries |

Nothing else is indexed. The screen never reads the case's task prose beyond the
declared question/terms, never expands synonyms, never consults general
knowledge, and never infers a missing field. An unparsed PDF, a malformed row and
a failed source contribute exactly the text that survived normalization - no more.

## 2. Query definition

The terms come from the case itself (`search_terms`, `keywords`, `concepts`,
`terms`) or, only when the case declares none, from the query phrases the case
itself supplied per source, or from the question's content tokens. The
definition records its own provenance:

| `definition_source` | `definition_strength` | Meaning |
|---|---|---|
| `case.search_terms` (etc.) | `declared` | the organiser/anchor supplied the terms |
| `source_supplied_queries` | `declared_queries` | the case shipped its own per-source query workflow; its phrases are used |
| `question_tokens` | `derived` | terms were derived from the question text |
| `absent` | `none` | no usable query; screening is skipped, not guessed |

When no definition exists, every cluster is `unscored` with
`screening_reason = no_query_definition`, `score = null`, and the ranking list is
empty. The Skill does not invent relevance to fill the gap, and the status stays
exactly what it would have been without this layer.

## 3. Matching

Matching is encoding-safe and script-aware:

* text is NFKC-normalized and casefolded;
* latin terms match on light-stemmed content tokens (so `ledgers` matches
  `ledger`) and on the padded normalized phrase;
* CJK has no whitespace between words, so CJK text is matched with character
  bigrams; a CJK term therefore matches a CJK title/abstract without a
  tokenizer;
* per term, the reported field is the field with the highest weighted
  contribution, and `match_kind` is `phrase` (exact phrase hit, coverage 1.0) or
  `token_partial` (share of the term's own tokens found).

Each matched term carries a real `pointer` to the winning source row for that
field (`<material>#<locator>`), so a reviewer can open the exact bytes behind the
decision.

## 4. Score

```
score = Σ_w  (weight_w × component_w) / Σ_w weight_w     over applicable components

components
  query_match            mean over query terms of (coverage × best field weight)
  metadata_completeness  present critical fields / critical fields
  identity_strength      DOI 1.0 · PMID/PMCID 0.8 · arXiv 0.7 · none 0.0
                         (a disagreeing identifier halves the value)
  recency                1.0 inside the declared year window else 0.0
  corroboration          1 - 1/(number of independent sources)

weights
  query_match 0.40 · metadata_completeness 0.20 · identity_strength 0.15
  recency 0.10 · corroboration 0.15
```

Components that do not apply to a cluster (no declared year window, unknown
year) are dropped and the remaining weights are renormalized; the emitted
`applied_weights` always sum to 1.0, so the same score can be recomputed by hand.

Critical fields default to `title, authors, year, doi, venue` and are replaced
by the case's own `critical_fields` when it declares one.

## 5. Decisions

| Decision | Rule | Handling |
|---|---|---|
| `include` | score ≥ 0.60 and query evidence present | ranked candidate set |
| `borderline` | 0.40 ≤ score < 0.60 | ranked, `human_review_required = true` |
| `exclude` | score < 0.40, or `query_match` < 0.15 (`no_query_evidence`) | retained with score and reason, no rank |
| `unscored` | no query definition, or no indexable text | retained with reason, `human_review_required = true` when text is missing |

The `query_match` floor exists because well-formed metadata must never promote a
paper that contains none of the query terms. A record with a perfect metadata
profile and zero term hits scores 0.60 minus its query share but is still
excluded, and the rationale says `no_query_evidence`.

`exclude` is a statement about this snapshot and this query only. It is never
presented as "this paper is irrelevant", and the cluster stays in
`clusters`, `clusters.jsonl` and `excluded_or_unscored[]` with its reason and
unmatched terms.

## 6. Ranking

```
rank order: score desc → publication year desc → cluster_id
```

Only `include` and `borderline` clusters are ranked; excluded and unscored
clusters keep their score (or `null`) and are listed in
`excluded_or_unscored[]`. Equal (score, year) pairs share a rank and, when the
group has more than one member, a `tie_group` id.

The delivered candidate array keeps its stable dedup order. A separate ranked
view is emitted (`screening.json → ranking.ordered`, `result.ranked_candidates`,
and `result.screening.ranking.ordered`) so that ranking never makes the byte
output order-dependent on relevance and reruns stay comparable row by row.

## 7. Omissions

`screening.json → omissions` reports what the screen cannot find, instead of
staying silent:

| Type | Meaning |
|---|---|
| `query_term_no_match` | a declared term occurs in no cluster's title/abstract/venue/authors |
| `no_query_term_matched_snapshot` | every declared term is unmatched: recall for this query is zero in these materials |

Each omission carries `impact` and `action` (widen the term, verify spelling,
query another source, or request a snapshot produced by the declared query).

## 8. Evidence

Every decision is reproducible from the artifacts:

* `screening.json` — policy, query definition, per-cluster relevance, ranking,
  term coverage, omissions, excluded set;
* each cluster in `result.clusters`, `result.clusters.jsonl` and
  `substantive_result.json` carries the same `relevance` object (the adapter
  also carries it into contract item objects when the item schema allows
  additional properties);
* `clusters.jsonl` rows carry the same `relevance` object;
* `result.evidence` gains appended `screening_decision` rows, and
  `result.uncertainty.screening` / `result.uncertainty.query_term_omissions`
  summarise the layer.

Boundary: the layer never changes dedup/merge results, never drops rows and
never changes the run status (`complete` / `partial` / `failed`).
