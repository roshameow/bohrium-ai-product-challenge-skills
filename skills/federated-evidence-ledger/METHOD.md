# Method

## 1. Scope and material accounting

The evidence unit is an organizer-supplied local response, import, graph, or document. The pipeline sends zero network requests.

`material_loader.py` scans the case input deterministically. It parses JSON wrappers, JSONL/NDJSON, CSV/TSV, and structured `Key: value` text. Every material keeps relative path, format, encoding, byte count, SHA-256, status, warnings, and `relpath#locator` pointers. Malformed JSONL/CSV rows are retained. Relevant unsupported scientific formats such as PDF, XML, RIS, BibTeX, NBIB, ENW, and HTML are checksummed as `unparsed`; the runtime Agent may inspect them with provided tools and add only verified extracted fields to `assembled-case.json`. Root control files such as `case.json`, `task.md`, `README.md`, and `resources.yaml` are not mistaken for source responses.

Case-embedded and file-based source bundles are merged without dropping rows. Failed, empty, denied, and unparsed inputs remain in the material/source/gap ledgers.

## 2. Source-specific query planning

`build_plans` extracts the research question, terms, dates, seeds, supplied queries, pagination, import batches, and declared quotas. It emits source-specific descriptive plans rather than copying one executable query everywhere:

- Crossref bibliographic/date-filter semantics;
- Europe PMC field tags and cursor semantics;
- PubMed-like terms and paging;
- publisher syntax only when supplied, otherwise a labelled placeholder;
- reference-graph seed/direction/depth iterations;
- local/incremental batch accounting.

Each plan contains variants, planned/observed budget, status/access ledger, next action, and `executed_requests: 0`. A plan is never presented as proof that a request ran.

## 3. Normalized records and identifier ledger

Every row receives a stable input-order record ID and keeps source ID, source pointer, material path, locator, canonical-row SHA-256, bounded raw snippet, and raw field names. Normalized fields include title, authors, year, venue, abstract, publication type, DOI, PMID, PMCID, arXiv, secondary identifiers, and relations.

Field states remain distinct: `present`, `missing`, `unknown`, `conflicting`, and `not_applicable`.

Identifier normalization is rule-based and recorded as raw value → normalized value/rejection → rule → origin/pointer. It covers DOI resolver URLs, prefixes, punctuation and case; strict PMID validation; PMCID URLs/prefixes; arXiv URLs, versions and old-style IDs; and secondary identifiers routed to a core identifier only when the value and type support it. Invalid values are never truncated into plausible IDs. See `references/identifier-normalization.md`.

## 4. Duplicate decisions

Candidate generation uses persistent identifiers, title-token signatures, low-frequency title tokens, normalized titles, and author-year blocks. Generated/truncated pair counts and strategies are reported.

- shared compatible DOI/PMID/PMCID/arXiv: automatic merge;
- identifier conflict: no automatic merge, manual review;
- high-confidence fuzzy evidence requires title, author, exact-year and compatible-venue support;
- probable but incomplete evidence: manual review;
- similar title alone: distinct or review, never automatic.

Each pair exposes title/author/year/venue components, thresholds, rule, reasons, and identifier conflicts. Corrections, retractions, preprints, and later versions remain visible as source-derived relations/flags rather than being silently collapsed.

## 5. Deterministic merge and conflict ledger

Identifier conflicts prevent transitive union. Each cluster has a positional `cluster_id` and a content-derived `cluster_key` based on member record hashes for cross-run alignment.

For every merged field, all candidates retain value, source, pointer, state, and quality. Winner selection is deterministic: support count, source priority, completeness, then input order. Disagreeing values remain in `alternatives`; unavailable values carry a specific `null_reason`. No conflict is resolved by deleting the inconvenient value.

## 6. Provenance chain

`provenance_ledger.jsonl` supplies one row per merged field or identifier kind. Rows connect:

`material path/checksum → source/status → query plan or import batch → raw record pointer/content hash → duplicate edge/decision → cluster → merged winner and alternatives`.

This complements `source_records.jsonl`, `clusters.jsonl`, `query_plans.json`, `imports.json`, and `materials.json`, allowing a reviewer to reconstruct each decision without relying on prose.

## 7. Coverage, failures, and status

Coverage is computed after clustering so duplicate exports do not inflate unique-work counts. It reports requested/present/failed sources, supplied/active/malformed rows, unique-to-source clusters, overlap matrix, critical-field state counts, pages/imports, materials, access failures, and bounded gaps.

Successful inputs are still delivered when another source/material fails. Source failure/partial state, malformed rows, unparsed/failed material, or unsupported contract mapping makes the run `partial`. Manual duplicate-review pairs and metadata conflicts remain explicit uncertainty even when the rest of the run completes. Zero rows can be a valid bounded empty snapshot; it never proves global absence.

## 8. Output-contract adaptation

The rich substantive result is built first. The adapter then maps known semantic fields into the original contract while preserving exact `case_id`, names, nesting, and types where evidence permits. Each decision is written to `contract_mapping.json`. Ambiguous required fields stay honest and force partial mapping rather than receiving invented content.

## 9. Reproducibility

Core outputs use deterministic source/material order, stable candidate generation, deterministic tie-breaks, sorted serialization, explicit policy/normalization versions, and idempotent incremental-import accounting. `run_manifest.json` records case/material hashes, input fingerprint, policy/config digest, output hashes, counts, and issues. Identical bytes plus policy reproduce byte-identical core artifacts.

## Boundaries

The method does not authenticate to services, bypass limits, infer unseen records, claim live/global/latest coverage, establish full-text/citation/retraction facts beyond supplied evidence, or replace human adjudication for unresolved fuzzy duplicates and metadata conflicts.
