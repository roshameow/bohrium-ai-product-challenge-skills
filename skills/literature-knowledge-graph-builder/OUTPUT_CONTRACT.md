# Output contract (`result.json` + artefacts)

Schema ids (declared in `resources/kg-policy.json`):
`result_schema = literature-knowledge-graph/result-v1`,
`graph_schema = literature-knowledge-graph/graph-v1`,
`inventory_schema = literature-knowledge-graph/inventory-v1`,
`query_schema = literature-knowledge-graph/query-v1`.

## Files written on every run

| file | content |
|-|-|
| `/app/output/result.json` | complete structured result (below), written last |
| `/app/output/summary.md` | human-readable measured summary (counts, sources, queries, alignments/conflicts, abstentions, limitations, decisions) |
| `/app/output/graph.json` | graph object (same as `result.json.graph`): `sources`, `nodes`, `edges`, `merge_records`, `alignment_candidates`, `non_merge_records`, `conflict_records`, `condition_split_records`, `abstentions`, `decisions`, `uncertainty`, `change_records`, `measured`, `limits` |
| `/app/output/inventory.json` | input file inventory, manifest sources, paragraph origins, decisions |
| `/app/output/queries.json` | executed queries (`query_count`, `queries[]`) |
| `/app/work/inventory.json` | work copy of the inventory |
| `/app/work/extract-report.json` | claims/auto counts, rejected/unresolved count, decisions |
| `/app/work/build-report.json` | measured counts + record counts |
| `/app/work/auto-candidates.json` | deterministic auto entities/relations with quotes |
| `/app/work/claims-template.json` | structure template + auto candidates for an Agent claims ledger |
| `/app/work/claims-used.json` | copy of the claims ledger when `--claims` was used |
| `/app/work/readback.json` | advisory read-back verdict + checks + quote re-verification counts |

## `result.json` fields

| field | type | notes |
|-|-|-|
| `schema` | string | `literature-knowledge-graph/result-v1` |
| `skill` | object | `{name, version}` |
| `pipeline_version` | string | `literature-knowledge-graph/1.0.0` |
| `policy_digest` | string | first 16 hex of sha256 of the canonical policy JSON |
| `case_id` | string | from `case.json` (`case_id`/`caseId`, nested `case`/`meta`/`input`, `id`), else input dir name |
| `status` | enum | `answered` / `partial` / `insufficient_evidence` / `unable_to_judge` |
| `status_reason` | string | measured basis (counts) for the status |
| `summary` | string | one-line measured summary |
| `summary_markdown` | string | full markdown summary (same as `summary.md`) |
| `graph` | object | full graph |
| `nodes` | array | graph nodes (see schema doc) |
| `edges` | array | graph edges (see schema doc) |
| `queries` | array | executed queries (>= 3) |
| `evidence` | object | `sources[]`, `evidence_index[]` (one row per node/edge evidence item), `total_evidence_items`, `verified_items`, `locator_note` |
| `uncertainty` | array | `{id, field, reason, basis}` |
| `abstentions` | array | undetermined items with reasons + attributed basis |
| `alignments` | array | merge candidates (`record_kind=alignment_candidate`) + non-merge records (`record_kind=non_merge`), each with `decision`, `reasons[]`, evidence on both sides |
| `merge_records` | array | within/cross-source merges with `merged_labels[]` + `merge_basis[]` |
| `conflicts` | array | `record_kind=conflict` + `record_kind=condition_split`, each with `decision`, `reasons[]` |
| `change_records` | array | `node_created`, `preserved_id`, `node_retained_from_prior`, `edge_retained_from_prior`, `node_created_from_relation`, `cross_paper_merge` |
| `limitations` | array | strings; always includes locator and no-pixel/supplement notes |
| `decisions` | array | `{code, field, offending_value, limit, note}` (plus optional `source_id`/`paragraph_id`) |
| `measured` | object | counts from the built artefact + query counts + contract/claims flags |
| `artifacts` | object | output file names with measured `bytes` + `sha256_12` (`result.json` marked `written_last`) |
| `contract_mapping` | object | `filled[]` (field -> native/map/fallback source) and `unmapped[]` |
| any original `output_contract` field | any | copied via `contract_field_map`, keyword fallback, or an explicit `{unmapped: true, see: [...]}` pointer + `CONTRACT_FIELD_UNMAPPED` decision |

## Declared `output_contract` mapping

`kg_policy.contract_field_map` maps common contract names to native fields, e.g.
`result`/`answer`/`reading_result` -> `summary`, `knowledge_structure` ->
`graph`, `entities` -> `nodes`, `relations` -> `edges`, `sources` ->
`evidence.sources`, `changes` -> `change_records`, `text`/`markdown` ->
`summary_markdown`. Unlisted names fall back through
`contract_keyword_fallbacks` (node/entit -> nodes, edge/relation -> edges,
quer -> queries, evid -> evidence, source -> evidence.sources, uncertain ->
uncertainty, abstain -> abstentions, align/merge -> alignments, conflict ->
conflicts, change -> change_records, status/graph/summary/answer/result ->
corresponding field). Anything still unmatched is still present as a key with an
explicit unmapped pointer and attributed decision — the field list is never
silently dropped.

## Query result fields

`query_id`, `kind`, `question`, `parameters`, `status` (same four statuses),
`status_reason`, `result` (sub-graph / lists / path), `evidence[]` (verified
refs, capped at `per_query_evidence_cap` = 8), `undetermined[]` (abstentions with
reasons + resolution hints), `basis`.

## Worked example (illustrative)

`examples/example-case/EX01/expected/result.json` is the real output of the
shipped pipeline on the author-written synthetic two-paper input; it is labelled
illustrative, not an official case or answer.
