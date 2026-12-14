# Method

## 1. Scope and accounting

The unit of evidence is an actual local source response or import supplied by the case. Every source has an ID, kind, status, pointer, declared capabilities and record list. Failed and empty sources remain in accounting. The pipeline sends zero network requests.

## 2. Query plans

`build_plans` extracts the research question, explicit search terms, dates and seeds. It preserves organizer queries when supplied; otherwise it emits source-specific descriptive syntax. Each plan records source capability, terms/filters, pagination/import mode, observed local records/pages/batches, and zero executed requests.

## 3. Normalized records

Every input row receives a stable input-order ID and keeps its source pointer, bounded raw snippet and raw field names. The normalized fields are title, authors, year, venue, abstract, publication type, DOI, PMID, PMCID, arXiv, other IDs and relations.

Each field has a state:

- `present`: usable source value;
- `missing`: field absent;
- `unknown`: explicit unknown/unparseable value;
- `conflicting`: disagreeing candidates after merge;
- `not_applicable`: source profile does not support that field.

Missing and unknown are never converted into inferred metadata.

## 4. Duplicate decisions

Pairs are blocked/generated using identifiers and title tokens, then scored with visible components.

- Shared DOI/PMID/PMCID/arXiv: `auto_merge`, unless another persistent identifier conflicts.
- Identifier conflict: `manual_review`; records remain separate.
- Fuzzy score uses title similarity, author overlap, year agreement/tolerance and venue similarity.
- High fuzzy evidence with title, overlapping authors, exact year, compatible venue and composite threshold may auto-merge; the full components/rule remain visible.
- Probable but incomplete fuzzy evidence becomes `manual_review`.
- Similar title with disjoint authors is `distinct`; similar title alone can never auto-merge.

The exact weights and thresholds are written in each run's `deduplication` object and summarized in `references/dedup-and-merge-policy.md`.

## 5. Merge and field ledger

Exact-identifier and narrowly defined high-confidence fuzzy pairs may form automatic clusters; identifier conflicts prevent transitive merging. For every field, the merge retains all candidates with source and pointer. The winner is selected deterministically by support, source priority, completeness and original input order. Disagreeing values set `conflicting` and remain in `alternatives`. Retraction, correction and version relations remain visible.

## 6. Coverage

Coverage is calculated after canonical clustering so duplicate exports do not inflate unique-work counts. It includes:

- requested/present/failed sources;
- supplied, active and malformed source rows;
- canonical clusters and unique-to-source clusters;
- source overlap matrix;
- per-source critical-field state counts and snapshot-relative present rate;
- page/import/query accounting;
- source failures, absent sources and zero-record gaps.

These are bounded observations, not recall estimates.

## 7. Partial failure

Successful sources are still normalized and merged when another source fails. The run becomes `partial`, and each failure records impact and a retry/manual action. Malformed rows are retained and also cause partial status.

## 8. Screening and ranking

After merging, every cluster is screened against the query the case declares. The indexed fields, component weights, thresholds, matching rules and ranking tie-breaks are fixed in `references/screening-and-ranking.md`; the layer is deterministic and offline.

- Terms come only from the case (`search_terms`/`keywords`/`concepts`) or, failing that, from the queries the case itself supplied or from question content tokens; the definition records which. No synonyms, expansion or outside knowledge are used.
- Every matched term keeps the field it matched and the winning source pointer as evidence; `match_kind` distinguishes an exact phrase from partial token coverage; CJK text matches by character bigrams.
- Decisions are `include`, `borderline`, `exclude` (retained with reason) or `unscored` (no query definition, or no indexable text). No cluster is ever dropped.
- Ranking is score desc → year desc → `cluster_id`; equal scores share a rank and a tie group. The delivered candidate array keeps its stable dedup order, with the ranked view reported separately.
- Terms that hit nothing become `query_term_no_match` omissions, and an entirely unmatched query reports `no_query_term_matched_snapshot` instead of returning a confident-looking candidate list.
- The layer never changes dedup/merge decisions or the run status; with no usable query it reports `unscored` rather than inventing relevance.

## 9. Output-contract adaptation

The rich substantive artifact is built before adaptation. The adapter maps known semantic field names and nested item schemas, preserves exact `case_id`, and writes a mapping ledger. Unknown/ambiguous fields are left honest and force partial mapping; they are not populated with scientific claims. A contract that cannot be parsed receives a default substantive result plus an explicit unsupported mapping report.

## 10. Determinism

Input order is the final tie-break. Stable IDs, sorted candidate generation and deterministic serialization make repeated runs over the same assembled input byte-identical for core outputs.

## Boundaries

The method does not authenticate to services, bypass limits, infer unseen records, establish a paper's retraction status beyond supplied relations, or replace human adjudication for fuzzy duplicates, screening borderline items and unresolved metadata conflicts. Screening is a statement about this snapshot and the declared query only; it is not a global relevance or novelty judgement.
