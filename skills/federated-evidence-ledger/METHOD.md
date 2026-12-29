# Method

## 1. Scope and accounting

The unit of evidence is an actual local source response or import supplied by the case. Every source has an ID, kind, status, pointer, declared capabilities and record list. Failed and empty sources remain in accounting. The pipeline sends zero network requests.

## 2. Query plans and workflow evidence

`build_plans` extracts the research question, explicit search terms, dates and seeds. It preserves organizer queries and workflow logs (query/reference/iteration/quality steps) with their original JSON pointers and declared states. An item with `executed: false`, a planned/pending/skipped state, or a plan-only container is recorded as `planned_not_executed`; declared execution logs keep their supplied status. The Skill itself always sends zero requests. Otherwise it emits source-specific descriptive syntax. Each plan records source capability, terms/filters, pagination/import mode, observed local records/pages/batches, supplied workflow state counts, and zero executed requests by the Skill.

## 3. Normalized records

Records nested inside a declared source's query/workflow objects are located there, attributed to that owning source (not a synthetic container name), and keep their original pointer. Distinct raw source IDs are not silently merged just because their slug aliases coincide; declared kind, capabilities and raw-ID priority take precedence.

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

Successful sources are still normalized and merged when another source fails. The run becomes `partial`, and each failure records impact and a retry/manual action. Malformed rows are retained and also cause partial status. A source that supplies only planned/not-executed queries and zero records is not treated as a completed zero-result search; it is marked partial with a bounded gap and manual action.

## 8. Output-contract adaptation

The rich substantive artifact is built before adaptation. The adapter maps known semantic field names and nested item schemas, preserves exact `case_id`, and writes a mapping ledger. Unknown/ambiguous fields are left honest and force partial mapping; they are not populated with scientific claims. A contract that cannot be parsed receives a default substantive result plus an explicit unsupported mapping report.

## 9. Determinism

Input order is the final tie-break. Stable IDs, sorted candidate generation and deterministic serialization make repeated runs over the same assembled input byte-identical for core outputs.

## Boundaries

The method does not authenticate to services, bypass limits, infer unseen records, establish a paper's retraction status beyond supplied relations, or replace human adjudication for fuzzy duplicates and unresolved metadata conflicts.

### Identity bridges and execution flags

Exact-ID components precede fuzzy links. On each pass, conflicting DOI, PMID, PMCID or arXiv values in a connected proposal block automatic joins on that pass. This prioritizes precision over recall: even a valid fuzzy neighbour in that component may need review. The pair ledger records the final decision, not a stale proposal. This applies to generated candidate pairs only. A literal execution flag of 0 is false, 1 is true. An affirmative flag paired with explicit not-run status is unresolved. Supplied records are not proof that a proposed query ran.
