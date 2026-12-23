# Method

The method is a deterministic, evidence-gated pipeline implemented in
`scripts/kgcore.py`, `scripts/kg_extract.py`, `scripts/kg_build.py`,
`scripts/kg_query.py`, `scripts/kg_pipeline.py` and `scripts/result_check.py`.
All thresholds/vocabularies come from `resources/kg-policy.json`.

## 1. Inventory (`kgcore.discover_input`)

- Reads every text file under the input dir (`max_input_files` = 200), records
  `file`, `bytes`, `sha256`, `read` status and skipped non-text files.
- Finds `case.json` (tries `output_contract`, `case_id`, `case`/`bundle`
  scoring), `task.md`, `corpus-manifest.json`.
- Paragraph sources, in deterministic order: paragraphs embedded in `case.json`
  (`sources`/`papers`/`documents`/`corpus`/`materials`) -> JSON material files
  (primary/secondary/material index) -> JATS XML `<p id>` -> plain text/markdown.
- Source identity: paragraph `source_id` > file top-level `source_id`/`doi` >
  manifest match (by `source_id`/`doi`/`title`/exact filename) > `src-N`
  fallback with `file_order_fallback_not_cross_paper_identity`. XML uses the
  manifest `source_id` matched by DOI/title/file so its paragraphs dedup with
  the JSON copy of the same paper.
- Dedup key `(source_id, paragraph_id, normalized text)` collapses index +
  per-paper + XML copies (`PARAGRAPH_INDEX_DEDUP`).
- `locator_kind`: `declared_jats_paragraph_id_not_pdf_page` /
  `declared_paragraph_id_not_pdf_page` / `derived_paragraph_id_not_jats`.

## 2. Extraction (`kg_extract`)

### 2a. Deterministic auto extraction (`auto_extract`)

- Acronym definitions `Full Name (ACR)` -> entity with acronym alias, cleaned by
  `label_cleanup` (lead phrases, lead stopwords, boundary cues, trailing generic
  nouns, max chars/words).
- Noun-cue entity patterns (`entity_cue_patterns`) for Material / Method / Task
  / Dataset names (must start with an uppercase letter, not generic).
- Metric values via `metric_value` rule: a number within 48 chars after a
  metric name is accepted only with a connector or metric unit, and rejected if
  followed by a condition unit (`°C`, `MPa`, `K`, `M`, ...). Values are kept as
  strings with their unit, both verbatim in the quote.
- Conclusion sentences via `conclusion_cues` (label = cleaned sentence prefix,
  <= 160 chars at a word boundary).
- Per sentence: `conditions` from `condition_patterns` (temperature,
  concentration, pH, pressure, sample size, time; capped at 6 values);
  `attribution` from `cited_other_cues` -> `author_claim_cues` -> `unknown`.
- Relations via `relation_types[*].cues`: nearest grounded entity before the cue
  -> nearest grounded entity after the cue; acronym/expansion pairs of the same
  definition are skipped; all auto quotes are exact sentence substrings.
- Co-occurrence without a cue -> `cooccurrence_only_no_relation_cue` abstention
  (capped per source); cues without both endpoints ->
  `relation_unresolved_no_endpoint`; `not_reported_cues` ->
  `not_reported_in_source`. Sentence splitting keeps decimals ("78.5 %") and
  abbreviations ("et al.", "Fig.", "vs.") intact.

### 2b. Verified claims ingestion (`ingest_claims`)

An Agent may supply `{entities, relations, alignments, abstentions}`. Each claim
must have `source_id`, `paragraph_id` and an exact quote. `verify_quote` accepts
whitespace-normalised exact substrings or `…`/`...` fragments (each >=
`min_fragment_chars`, in order) and only inside the declared paragraph. Rejected
claims become abstentions with reasons and attributed decisions:
`unverified_quote:*`, `missing_quote`, `label_not_in_verified_quote`,
`endpoint_not_in_verified_quote`, `number_not_in_quote`,
`unsupported_relation_type`, `unsupported/cooccurrence`, `self_relation_*`,
`relation_missing_endpoint`, `alignment_missing_term`.
`cited_other` attribution downgrades `direct` to `indirect` (`CITED_OTHER_DOWNGRADED`);
unknown entity types map to `Entity` (`UNKNOWN_ENTITY_TYPE`).

### 2c. Alignment validation (`_parse_alignment`)

`decision: merge` requires verified quotes on both sides
(`two_sided_verified_quote`); differing conditions
(`MERGE_BLOCKED_CONDITION_DIFF`) or types (`MERGE_BLOCKED_TYPE_MISMATCH`)
downgrade to `not_merged`; generic-vs-generic terms are never merged; missing
basis downgrades to `candidate_same_concept`.

## 3. Graph build (`kg_build.build_graph`)

- Candidates sorted by `(source_id, type, label_key, label, paragraph_id, quote)`.
- Within-source union-find on `(source_id, type, label_key)` (`normalization`),
  acronym alias links (`acronym_definition_in_text`), verified `merge_with`
  (`verified_alias_claim`). Same-label different-type stays separate
  (`same_label_type_mismatch`).
- Node id = `N-` + sha1(scope|type|label_key)[:10]; `scope` is the source id or
  `cross_source:a|b` for merged nodes. Canonical label prefers the non-acronym,
  longest, lexicographically first surface. Evidence deduped and capped
  (`max_evidence_per_node`); reported values are kept per source/paragraph
  (`reported_values`), never averaged.
- Cross-paper pairs are NEVER auto-merged: same-label cross-source nodes become
  `alignment_candidates` or `non_merge_records` + `conflict_records` with
  reasons (`type_mismatch`, `different_conditions_or_samples`,
  `conditions_reported_in_only_one_paper_not_transferable`,
  `different_reported_values`,
  `generic_term_does_not_identify_physical_object`). Accepted cross-paper merges
  are recorded in `merge_records` with `two_sided_verified_quote` and add the
  basis to the merged node.
- Edges resolve both endpoints inside the relation's own source (alias-aware
  index); unresolved endpoints create an abstention + `ENDPOINT_UNRESOLVED`
  decision; grounded endpoints not separately claimed can be created from the
  verified relation quote (`NODE_CREATED_FROM_RELATION_ENDPOINT`).
- Edge key `(source, type, subject, object, conditions)`; identical keys merge
  evidence (capped `max_evidence_per_edge`); same key with different conditions
  is kept separate and recorded in `condition_split_records`.
- Contradiction edges create `explicit_contradiction_relation` conflicts;
  opposite-polarity pairs create `supports_vs_contradicts` conflicts, both sides
  preserved.
- `uncertainty[]` records missing metadata, file-order identity, unresolved
  relations and non-merged same-name terms.
- `measured` counts are computed from the built arrays.

## 4. Incremental merge (`kg_build.merge_prior_graph`)

Matched nodes keep prior IDs (`preserved_id`), unmatched prior nodes/edges are
retained unchanged (`node_retained_from_prior`, `edge_retained_from_prior`),
new nodes are recorded (`node_created`), prior sources are carried with
`carried_from_prior`, and `cross_align_merged_graph` re-runs cross-source
alignment between new and prior nodes with the same non-merge rules.

## 5. Queries (`kg_query`)

`default_queries` deterministically selects entity lookup (top-degree node),
relation query (most frequent edge type, or declared type with no edges),
neighbourhood (top-degree node, depth 1), alignment/conflict, undetermined; plus
optional path and source summary. `run_query` returns status, result sub-graph,
verified evidence refs (`per_query_evidence_cap` = 8) and `undetermined[]`
reasons. Query CLI supports `kind:target` strings and JSON specs.

## 6. Result assembly and read-back (`kg_pipeline`, `result_check`)

- `status` rules: `unable_to_judge` if 0 paragraphs; `insufficient_evidence` if
  0 nodes; `partial` if 0 edges or fewer than `min(min_queries_required, N)`
  queries answered; else `answered`. `status_reason` carries the counts.
- `fill_contract_fields` ensures every field declared in `case.json`
  `output_contract` exists in `result.json` (native, `contract_field_map`,
  keyword fallback, or explicit unmapped pointer + decision).
- `result_check.run_readback` re-verifies every quote against the input
  material on disk (skipping `retained_from_prior` items whose prior material is
  not in the current input, counted as `quotes_skipped_prior_graph`), checks
  required/contract fields, graph vs result counts, edge endpoints and relation
  types, >= 3 queries with statuses/evidence/reasons, attributed decisions and
  abstentions, status consistency and artifact existence. Verdict `pass` or
  `review`; always exit 0.

## Determinism

No clock, random or dict-order dependence: all collections are sorted before
hashing; running the pipeline twice on the same input yields byte-identical
`result.json` / `summary.md` (verified in `self_test.py` and for the shipped
EX01 example).
