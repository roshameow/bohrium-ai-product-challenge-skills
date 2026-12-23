# KG construction protocol (v1)

This protocol is the step-by-step definition the shipped scripts implement. All
numeric limits and vocabularies live in `resources/kg-policy.json` — this file
only explains the order and the meaning of each step.

## Step 0 — inventory the supplied material (`kgcore.discover_input`)

1. List every readable text file under the input directory (for the platform:
   `/input`; `case.json` and `task.md` are supplied by the harness).
2. Identify:
   - the case file (`case.json` / `caseId` / `output_contract`), giving
     `case_id` and the declared `output_contract` field names;
   - the corpus manifest (`corpus-manifest.json`), giving per-paper `source_id`,
     `doi`, `title`, `authors`, `license`, `sha256` and file mapping;
   - material files: paragraph JSON (`paragraphs[{paragraph_id,text}]`),
     a paragraph index (`material.json`), per-paper copies
     (`primary-material.json`, `secondary-material.json`) and JATS XML
     (`primary-publisher.xml`, `secondary-publisher.xml`).
3. A source id is taken, in order, from: the paragraph's own `source_id`; the
   material file's top-level `source_id`/`doi`; a manifest entry matched by
   DOI/title/file; otherwise `src-N` with an explicit `file_order_fallback`
   uncertainty note. **Metadata is never copied from one paper to another.**
4. JATS `<p id="...">` is the locator. XML copies of a paper share the manifest
   `source_id` of their JSON copy, and identical `(source_id, paragraph_id,
   text)` copies (index + per-paper + XML) are deduplicated with a
   `PARAGRAPH_INDEX_DEDUP` decision. One paper in several file formats is never
   counted as cross-paper evidence.
5. No PDF page numbers exist in this package. `locator_kind` is always
   `declared_jats_paragraph_id_not_pdf_page`, `declared_paragraph_id_not_pdf_page`
   or a derived-paragraph marker. Never present a self-made page 1 as an
   original PDF page.

## Step 1 — extract candidate entities (`kg_extract.auto_extract`)

Deterministic, cue-based, conservative:

- acronym definitions `Full Name (ACR)` -> one entity with `aliases: [ACR]`,
  `basis: acronym_definition_in_text`, cleaned by `label_cleanup` rules;
- noun-cue patterns (`... method|dataset|material|task ...`) for named objects;
- metric values only through the `metric_value` connector/unit rule (a number
  followed by a condition unit like `°C`/`MPa` is a condition, not a result);
- conclusion sentences through `conclusion_cues`;
- every sentence gets `conditions` from `condition_patterns` and an
  `attribution` (`author_claim` / `cited_other` / `unknown`) from cue lists;
- co-occurrence alone is **never** an edge: it becomes a
  `cooccurrence_only_no_relation_cue` abstention;
- sentences with `not_reported_cues` become `not_reported_in_source`
  abstentions (unreported stays unreported);
- relation cues (`relation_types[*].cues`) only emit an edge when a grounded
  subject appears before the cue and a grounded object after it; otherwise a
  `relation_unresolved_no_endpoint` abstention is recorded.

## Step 2 — ingest Agent claims (`kg_extract.ingest_claims`)

An Agent may supply a claims ledger (`--claims`, template in
`work/claims-template.json`) with `entities`, `relations`, `alignments`,
`abstentions`. Every claim is checked:

- `source_id` + `paragraph_id` + an exact `quote` (substring, whitespace
  normalised, or `…`-separated fragments in order); a quote is verified only in
  the declared paragraph. Failures become abstentions with reasons and
  `{field, offending_value, limit}` decisions — never edges.
- Entity label (or one of its aliases) must occur in its verified quote.
- Both relation endpoint surface forms must occur in the verified quote.
- A numeric `value`/`unit` must occur verbatim in the verified quote.
- `evidence_strength: cooccurrence` claims are rejected as abstentions.
- `cited_other` attribution (e.g. "et al.", "previously reported") downgrades
  `direct` to `indirect`; the relation is kept but marked as another paper's
  claim, not this paper's own result.
- Unknown relation types are rejected (abstention); unknown entity types map to
  `Entity` with a decision.

## Step 3 — build the graph (`kg_build.build_graph`)

1. Node candidates are sorted deterministically and merged only within one
   source when `(source_id, type, normalized label)` matches (`normalization`),
   when an acronym definition links the forms (`acronym_definition_in_text`),
   or when a verified claim declares `merge_with` (`verified_alias_claim`).
2. Same-paper same-label different-type entities are **not** merged: a
   `same_label_type_mismatch` conflict is recorded.
3. Cross-paper nodes are never auto-merged. Same-label nodes from different
   papers produce an `alignment_candidate` or a non-merge conflict:
   - type mismatch -> `not_merged` (`type_mismatch`);
   - different conditions (temperature, pressure, concentration, pH, sample
     size, time) -> `not_merged` (`different_conditions_or_samples`); conditions
     reported in only one paper are also not transferable;
   - different reported values -> `not_merged` (`different_reported_values`);
   - generic terms (`sample`, `method`, `dataset`, ...) -> never merged;
   - otherwise `candidate_same_concept` (kept separate until a two-sided basis).
4. A cross-paper **merge** happens only when an alignment claim is
   `decision: merge` with verified quotes on **both** sides, compatible types
   and compatible conditions (`two_sided_verified_quote`). Otherwise it is
   downgraded (`MERGE_BASIS_INSUFFICIENT` / `MERGE_BLOCKED_CONDITION_DIFF` /
   `MERGE_BLOCKED_TYPE_MISMATCH` decision).
5. Edges: every asserted relation points to two nodes of **the same source**
   and carries its verified quote, `conditions`, `attribution`,
   `evidence_strength`, `direct_evidence`, `direction: subject->object`.
   Edges with the same `(source, type, subject, object)` but different
   conditions are kept separate and recorded in `condition_split_records`.
6. Contradiction edges are preserved (`explicit_contradiction_relation` in
   `conflict_records`); `supports` vs `contradicts` pairs on the same terms are
   both kept and recorded (`supports_vs_contradicts`), never collapsed.
7. Every node and edge has `evidence[]` items:
   `{source_id, paragraph_id, quote, quote_verified, match_mode, locator_kind,
   attribution, basis}`.

## Step 4 — answer queries (`kg_query`)

Default queries (deterministically selected from the built graph, at least 3):
`entity_lookup`, `relation_query`, `neighbourhood`, `alignment_conflict`,
`undetermined`; optional `path`, `source_summary`. Each query returns
`status` (`answered` / `partial` / `insufficient_evidence` /
`unable_to_judge`), a `result` sub-graph, verified `evidence` refs and an
`undetermined` list with reasons. A query with no matching evidence is reported
as `insufficient_evidence`, never answered from general knowledge.

## Step 5 — write artefacts and read back

`kg_pipeline.py` writes `/app/output/{result.json, summary.md, graph.json,
inventory.json, queries.json}` and `/app/work/{inventory.json,
extract-report.json, build-report.json, auto-candidates.json,
claims-template.json, readback.json}`. `result_check.py` re-verifies every quote
against the material on disk and re-checks contract fields, status consistency,
query/reason coverage and attributed decisions. It is advisory (`verdict:
pass|review`, exit 0).

## Incremental update (`--prior-graph`)

`kg_build.merge_prior_graph` preserves node ids when a node matches a prior node
by overlapping source id + normalized label/alias + type (`preserved_id`), keeps
prior nodes/edges not mentioned in the new input unchanged
(`node_retained_from_prior` / `edge_retained_from_prior`), records every new node
(`node_created`), re-runs cross-source alignment between new and prior nodes,
and re-computes `measured`. Nothing is deleted; every action is in
`change_records`.
