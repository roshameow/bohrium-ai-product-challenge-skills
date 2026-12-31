---
name: literature-knowledge-graph-builder
description: Build a verifiable literature knowledge graph from supplied research papers - extract entities (Researcher/Material/Method/Task/Metric/Conclusion) and typed, directed, condition-aware relations (uses/evaluates_on/reports_metric/compares/outperforms/supports/contradicts/defines/part_of) with a paragraph locator plus verbatim source quote for every node and edge; normalise and merge aliases deterministically with a recorded basis; keep cross-paper same-name terms separate unless a two-sided verified basis exists; record conflicts and abstentions with reasons; execute real queries (entity lookup, relation query, neighbourhood, alignment/conflict, undetermined) and export result.json with all declared output_contract fields, summary.md, graph.json, inventory.json and queries.json. Use when a task asks for a literature/research-paper knowledge graph, entity-relation extraction with evidence locators, alias resolution across papers, evidence binding, conflict handling, graph query or incremental graph update on academic papers (JSON/JATS/XML/text), including the Bohrium "文献知识图谱构建 / Reading 15" fixed cases.
---

# Literature Knowledge Graph Builder (`literature-knowledge-graph-builder`)

Deterministic, standard-library-only Skill that turns the papers actually
supplied at `/input` into an evidence-bound knowledge graph and a complete
`result.json`. No network, no model calls inside the scripts, no prepared answers:
every node and edge is grounded in a verbatim quote from a paragraph
that was read from disk.

## Relation polarity

Before adding a directional edge, inspect the clause around the predicate. “Did not outperform” and “no evidence that it outperforms” do not establish superiority, nor do they establish the reverse. Record the quoted limitation as an abstention. Keep a separately supported positive comparison after an explicit contrast. Manually review nested conditions and double negatives.

## Evidence scope before graph consolidation

A shared label is not a join key. Recheck the node conditions on both sides even when an alignment suggests a merge. Missing conditions cannot be borrowed from another paper. Compare opposing statements by actual endpoints and the same set of constraints, not by label alone or by the order of condition tags. Check ambiguous attribution against the original paragraph before promoting a relationship.

## 0. Quick start (3 commands)

```bash
# 1) inventory + extract + build + query + read-back, ALL in one command
python3 /skills/weekly-skill/scripts/kg_pipeline.py \
  --input /input --work /app/work --output /app/output --json

# 2) read the summary and the auto candidates, optionally author a claims ledger
cat /app/output/summary.md
sed -n '1,120p' /app/work/claims-template.json

# 3) (optional, improves quality) verify/annotate claims and re-run with them
python3 /skills/weekly-skill/scripts/kg_pipeline.py \
  --input /input --work /app/work --output /app/output \
  --claims /app/work/kg-claims.json --json

# 4) read the result back against the published rules (advisory, exit 0)
python3 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --input /input --work /app/work --json

# 5) ad-hoc queries at any time
python3 /skills/weekly-skill/scripts/kg_query.py --graph /app/output/graph.json \
  --query entity:CAC --query relation:uses --query "path:CAC|=conversion" --json
```

All entry points are **advisory and always exit 0**. Never gate your work on a
non-zero exit code; read `status`, `status_reason`, `verdict` and `failed`.

## 1. When to use / applicability

Use when the task provides research material under `/input` (typically
`case.json`, `task.md`, `corpus-manifest.json`, `material.json`,
`primary-material.json`, `secondary-material.json`, `primary-publisher.xml`,
`secondary-publisher.xml`, or any JSON/JATS/text paragraphs) and asks for any
combination of: entity extraction, typed relations, evidence binding, alias
normalisation, cross-paper alignment, conflict handling, graph queries or
incremental update. It also works on a single paper, embedded-source JSON, a
plain paragraph list or JATS XML only. If no readable paragraph exists it says
so honestly (`status: unable_to_judge`) instead of inventing one.

## 2. Runtime contract (as actually executed by the harness)

| path | role |
|-|-|
| `/input/case.json` and `/input/task.md` | supplied by the harness; `case.json` carries `case_id` and the declared `output_contract` field names |
| `/input/*` | the supplied papers/materials (read only; never modified) |
| `/app/work/` | work artefacts: `inventory.json`, `extract-report.json`, `build-report.json`, `auto-candidates.json`, `claims-template.json`, `claims-used.json` (if `--claims`), `readback.json` |
| `/app/output/` | final deliverables: `result.json` (all original `output_contract` fields + `case_id`), `summary.md`, `graph.json`, `inventory.json`, `queries.json` |
| `/skills/weekly-skill/` | this Skill installed by the evaluator (`SKILL.md`, `resources/`, `scripts/`, `tests/`, `examples/`) |

Skill resources: 50 text files max, 500 KB per file, 2 MB total, no symlinks,
UTF-8 only. Python 3.8+ standard library only (no pip install, no network).

## 3. Required workflow (follow in order)

1. **Inventory first.** Run `kg_pipeline.py` once before anything else. It
   records every input file (`inventory.json`), maps each paper to its
   `source_id` from `corpus-manifest.json` (DOI/title/file), keeps
   `material.json` / `primary-material.json` / `secondary-material.json` /
   `*.xml` copies of the same paper under ONE `source_id`, and deduplicates
   identical `(source_id, paragraph_id, text)` copies with a
   `PARAGRAPH_INDEX_DEDUP` decision. Never copy paper A's DOI/title/authors onto
   paper B.
2. **Read the auto result.** `result.json` already contains nodes, edges,
   queries and abstentions from deterministic cue-based extraction. Open
   `work/auto-candidates.json` and `work/claims-template.json` to see every
   candidate with its `source_id`, `paragraph_id` and exact `quote`.
3. **Improve with a claims ledger (optional but recommended).** Write
   `/app/work/kg-claims.json` following the template:
   - `entities[]`: `{label, type, aliases, source_id, paragraph_id, quote, attribution, conditions, basis}`
   - `relations[]`: `{type, subject, object, source_id, paragraph_id, quote, attribution, evidence_strength, value, unit, conditions, basis}`
     (`type` ∈ `uses`, `evaluates_on`, `reports_metric`, `compares`,
     `outperforms`, `supports`, `contradicts`, `defines`, `part_of`; synonyms in
     `relation_synonyms` are mapped)
   - `alignments[]`: `{term_a, source_a, paragraph_a, quote_a, term_b, source_b,
     paragraph_b, quote_b, decision, type_a, type_b, conditions_a, conditions_b, basis}`
     with `decision` ∈ `candidate_same_concept` | `candidate_merge` | `merge` |
     `not_merged` | `distinct_conflict`
   - `abstentions[]`: `{candidate, reason, source_id, paragraph_id, field, limit}`
   Every quote MUST be copied exactly from the declared paragraph (short span,
   whitespace normalised). Unverifiable claims are rejected into abstentions
   with reasons — they never silently become edges.
4. **Re-run with claims.** `kg_pipeline.py ... --claims /app/work/kg-claims.json`.
   The pipeline re-ingests claims, re-builds, re-runs queries, overwrites the
   five output files and writes `work/readback.json`.
5. **Read back.** Run `result_check.py`; inspect `verdict` and `failed`. A
   `review` verdict is a hint to fix the artefact, not a refusal.
6. **Answer from the artefacts.** Quote `result.json` fields and the query
   results (`queries[]`) with their evidence refs. If the graph has no support
   for a relation, report the abstention with its reason and
   `resolution_hint`; do not fill the gap from general knowledge.
7. **Incremental update** (when a prior graph is supplied): add
   `--prior-graph /app/work/prior-graph.json`. Prior node/edge IDs are
   preserved, unmatched prior items are retained unchanged, new nodes are
   appended and every action is in `change_records`.

## 4. What the output contains

`/app/output/result.json` keys (all present on every run):

| key | content |
|-|-|
| `case_id` | from `case.json` (`case_id` / `caseId` / nested), else input dir label |
| `status` | `answered` / `partial` / `insufficient_evidence` / `unable_to_judge` |
| `status_reason` | measured one-line basis for the status |
| `summary`, `summary_markdown` | human-readable measured summary |
| `graph` | full graph object (same as `graph.json`) |
| `nodes[]` | entity nodes with `node_id`, `label`, `type`, `aliases`, `source_ids`, `conditions`, `attributes`, `evidence[]`, `merged_labels[]`, `merge_basis[]`, `attribution`, `degree` |
| `edges[]` | typed, directed relations with `edge_id`, `type`, `subject`, `object`, `subject_label`, `object_label`, `direction`, `source_id`, `paragraph_id`, `quote`, `conditions[]`, `direct_evidence`, `attribution`, `evidence_strength`, `value`, `unit`, `evidence[]` |
| `queries[]` | >= 3 executed queries: `query_id`, `kind`, `question`, `parameters`, `status`, `status_reason`, `result`, `evidence[]`, `undetermined[]`, `basis` |
| `evidence` | `sources[]` + `evidence_index[]` (one row per node/edge evidence item, all with `source_id`, `paragraph_id`, `quote`, `quote_verified`, `locator_kind`) |
| `uncertainty[]` | `{id, field, reason, basis}` |
| `abstentions[]` | `{abstention_id, candidate, reason, field, offending_value, limit, source_id, paragraph_id, quote, quote_verified, resolution_hint}` |
| `alignments[]` | merge candidates + non-merge records, each with `record_kind`, `decision`, `reasons[]` |
| `merge_records[]` | within/cross-source merges with `merged_labels[]` + `merge_basis[]` |
| `conflicts[]` | conflict records + condition splits with `decision`, `reasons[]` |
| `change_records[]` | node creation / id preservation / retention / cross-paper merge actions |
| `decisions[]` | every decision carries `{code, field, offending_value, limit, note}` |
| `limitations[]` | explicit limits of this run |
| `measured` | measured counts from the built artefact (nodes, edges, queries, evidence, ...) |
| `artifacts` | output file names with measured bytes and sha256 prefix |
| every original `output_contract` field | mapped by `contract_field_map` / keyword fallback, or present with an explicit unmapped pointer + `CONTRACT_FIELD_UNMAPPED` decision |

Output files: `result.json`, `summary.md`, `graph.json`, `inventory.json`,
`queries.json`. Work files: `inventory.json`, `extract-report.json`,
`build-report.json`, `auto-candidates.json`, `claims-template.json`,
`claims-used.json`, `readback.json`.

## 5. Non-negotiable evidence rules

- Every node and every edge carries at least one evidence item
  `{source_id, paragraph_id, quote, quote_verified, locator_kind}`; the quote is
  an exact (whitespace-normalised) substring of the declared paragraph, at least
  `min_quote_chars` (4) and at most `max_quote_chars` (800) chars.
- Locators are **organiser paragraph IDs** (`JATS <p id="...">` or declared
  `paragraph_id`). There are NO PDF page numbers in this package; never call a
  self-made page 1 an original PDF page.
- Entity labels must appear in their quote; both relation endpoints must appear
  in the relation quote; numeric `value`/`unit` must appear in the quote.
- Co-occurrence alone is never an edge; it is recorded as
  `cooccurrence_only_no_relation_cue` abstention. A relation cue without a
  grounded subject before and object after it is recorded as
  `relation_unresolved_no_endpoint`.
- `cited_other` ("et al.", "previously reported", ...) relations are kept but
  marked `indirect` / `direct_evidence: false`; they are not this paper's own
  result. Review/reported phrasing (`previous studies`, `has been reported`,
  `meta-analysis`, `a survey`, ...) is in the same cue list.
- Entity recognition also covers a `Researcher` for every in-text person citation
  (`Wang et al.`, `Wang and Li`, `Wang (2020)`) and accepts a two-word proper name
  in front of a generic head noun (`Alpha Model`, `Beta Task`, `Alpha Dataset`); a
  bare generic head (`the model`) is still rejected. A person mention is an entity
  only and never re-pairs relation endpoints.
- When a sentence opens with an author-action subject (`we`, `in this study`,
  `this work`, ...) and a relation cue has no subject before it but two grounded
  entities after it, the first two are paired (`We evaluate X on Y`), unless they
  are a bare list (`X and Y`) or an acronym definition.
- Cross-paper same-name terms are NEVER auto-merged. Merge requires
  `decision: merge` + verified quotes on BOTH sides + compatible type +
  compatible conditions. Different conditions (temperature/pressure/
  concentration/pH/sample size/time), different values, different types or
  generic terms force `not_merged` with a conflict/non-merge record. Generic
  terms (`sample`, `method`, `dataset`, `model`, ...) never identify a physical
  sample/model instance/dataset/condition across papers.
- Same-paper acronym definitions and verified alias claims merge with
  `merge_basis` (`normalization`, `acronym_definition_in_text`,
  `verified_alias_claim`); same-paper same-label different-type stays separate
  (`same_label_type_mismatch`).
- `not reported` / `not measured` statements are preserved as
  `not_reported_in_source` abstentions. Contradictions are preserved as
  `contradicts` edges + `explicit_contradiction_relation` conflicts and are
  never resolved by averaging.
- No pixel/supplementary/underlying-data inference; inline formula/sub-superscript
  linearisation is noted as a limitation, the XML files remain for checking.
- No fail-closed gates, no refusal switches, no `--strict`; abstention is an
  OUTPUT with a reason, never a gate.

## 6. Published constants (single source: `resources/kg-policy.json`)

Every threshold used by the scripts lives in `resources/kg-policy.json`. This
table mirrors it; `scripts/precheck.py` fails on any drift.

<!-- CONSTANTS-TABLE -->
| constant | value |
|-|-|
| `max_package_files` | 50 |
| `max_package_bytes` | 2000000 |
| `max_file_bytes` | 500000 |
| `max_input_files` | 200 |
| `max_paragraphs` | 5000 |
| `max_claims` | 5000 |
| `min_quote_chars` | 4 |
| `max_quote_chars` | 800 |
| `min_fragment_chars` | 3 |
| `max_evidence_per_edge` | 8 |
| `max_evidence_per_node` | 8 |
| `max_abstentions_per_source` | 40 |
| `max_cooccurrence_records_per_source` | 10 |
| `max_queries` | 12 |
| `min_queries_required` | 3 |
| `max_results_per_query` | 20 |
| `max_edges_per_query` | 20 |
| `max_top_nodes` | 3 |
| `max_sentence_chars` | 600 |
| `max_alignment_records` | 200 |
| `max_values_per_condition` | 6 |
| `precheck_budget_ms` | 1000 |
| `resource_scale` | 3.0 |
| `resource_wall_limit_s` | 60.0 |
| `resource_step_limit_s` | 10.0 |
| `resource_rss_limit_mib` | 512.0 |
| `example_paragraphs_baseline` | 12 |
| `example_entities_baseline` | 13 |
| `example_edges_baseline` | 7 |
| `example_queries_baseline` | 5 |
| `min_executed_queries` | 3 |
| `entity_type_count` | 9 |
| `relation_type_count` | 9 |
| `status_count` | 4 |
| `alignment_decision_count` | 5 |
| `max_files` | 50 |
| `max_file_bytes` | 500000 |
| `max_total_bytes` | 2000000 |

<!-- /CONSTANTS-TABLE -->

## 7. Exception handling (see `resources/failure-policy.md`)

| situation | behaviour |
|-|-|
| `/input` missing / empty / unparseable | `status: unable_to_judge` + decision (`INPUT_DIR_MISSING`, `NO_PARAGRAPHS`); all 5 output files still written |
| `case.json` missing | `NO_CASE_JSON` decision; `case_id` falls back to input dir name |
| malformed JSON / binary file | skipped, `JSON_PARSE_ERROR` decision / `inventory.skipped[]`, remaining material still parsed |
| claims ledger unreadable | `CLAIMS_UNREADABLE` decision; auto extraction still runs |
| unverifiable claim (quote/label/endpoint/number/type/co-occurrence) | not asserted; abstention with reason + `{field, offending_value, limit}` decision |
| same label, different conditions/values/type | not merged; non-merge + conflict record with reasons |
| query returns nothing | `status: insufficient_evidence` with `undetermined[]` reasons, never an invented answer |
| prior-graph edge endpoint missing | `PRIOR_EDGE_ENDPOINT_MISSING` decision, edge not carried |

## 8. Self-check before finishing a case

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json        # install + constants drift (<1 s)
python3 /skills/weekly-skill/scripts/self_test.py --json       # deterministic unit/integration suite
python3 /skills/weekly-skill/scripts/resource_guard.py --json  # ~3x example workload
python3 /skills/weekly-skill/scripts/result_check.py --json    # read-back of the current result.json
```

Checklist for the agent after a case run:

- [ ] `result.json` exists and contains every field declared by the case's
      `output_contract` plus `case_id`.
- [ ] `status` ∈ the four declared values and `status_reason` cites real counts.
- [ ] Every node/edge has a `source_id`, `paragraph_id`, verbatim `quote`,
      `quote_verified: true`.
- [ ] `>= 3` queries in `queries[]`, each with a declared status and either
      verified evidence or `undetermined[]` reasons.
- [ ] `alignments[]`/`conflicts[]` state the merge basis or the non-merge reason;
      different-condition values are never combined into one conclusion.
- [ ] `abstentions[]` explain what the material does not support.
- [ ] `work/readback.json` verdict is `pass` (or you inspected `failed`).

## 9. Limitations (honest scope)

- Extraction is deterministic and cue-based; subtle paraphrases, coreference and
  implicit relations are NOT asserted (they appear as abstentions or absent).
- Only English/Chinese cue lists in `kg-policy.json` are recognised; other
  languages need new cues in the same single source.
- BRAT/CoNLL/PubMed XML dialects other than JATS `<p id>` and JSON paragraph
  lists are treated as plain text with derived paragraph IDs.
- No OCR, no PDF parsing, no image/supplementary reading; no page numbers.
- Cross-paper semantic identity is only ever a candidate unless an explicit
  two-sided verified claim says otherwise.
- The A/B in `scripts/ab_harness.py` is an illustrative scripted comparison, not
  a model run and not an official score.

## 10. Resources

| path | content |
|-|-|
| `resources/kg-policy.json` | single source of all thresholds, vocabularies, patterns, rubric weights, published constants |
| `resources/protocol.md` | step-by-step method (inventory -> extract -> ingest -> build -> query -> read back), incremental update |
| `resources/entity-relation-schema.md` | entity types, relation types, evidence/merge/conflict record schemas |
| `resources/failure-policy.md` | status semantics, failure table, abstention policy |
| `resources/query-templates.md` | query kinds, CLI, JSON specs, result shape |
| `scripts/kgcore.py` | inventory/paragraph discovery, quote verification, shared helpers |
| `scripts/kg_extract.py` | deterministic auto extraction + verified claims ingestion |
| `scripts/kg_build.py` | node normalisation/alias merge, cross-paper alignment/conflict, edge assembly, incremental merge |
| `scripts/kg_query.py` | query engine + CLI |
| `scripts/kg_pipeline.py` | one-command entry point writing result.json + artefacts + work files |
| `scripts/result_check.py` | advisory read-back (contract fields, quote re-verification, status consistency) |
| `scripts/precheck.py`, `self_test.py`, `resource_guard.py`, `ab_harness.py` | install check, deterministic suite, ~3x resource guard, illustrative same-input A/B |
| `tests/fixtures.py`, `tests/run_tests.py`, `tests/case_shape_matrix.py`, `tests/validate_package.py`, `tests/gap_matrix.py` | synthetic fixtures, scenario suite, 13-shape matrix, package audit + MANIFEST, statement gap matrix |
| `examples/` | labelled illustrative two-paper example (EX01), incremental example (EX02), A/B, minimal invocation example |
| `README.md`, `METHOD.md`, `OUTPUT_CONTRACT.md`, `SUBMISSION.md`, `VALIDATION.md`, `ALIGNMENT.md` | usage, method, output contract, submission text, validation receipts, statement-row alignment |

## 11. Innovation (what a base agent does not get)

1. **Evidence-gated graph construction**: no node/edge exists without a quoted
   span re-verified in its declared paragraph; claims that fail verification are
   converted into attributed abstentions instead of edges.
2. **Cross-paper discipline**: deterministic candidate alignment, two-sided
   verified merge rule, condition/value/type/generic-term non-merge conflicts,
   and condition-split edges that keep different experimental settings apart.
3. **Incremental update with stable IDs**: prior node/edge IDs preserved and
   retained items recorded in `change_records`.
4. **Query-first read-back**: every case runs >= 3 real queries and each query
   reports sub-graph + evidence + undetermined reasons.
