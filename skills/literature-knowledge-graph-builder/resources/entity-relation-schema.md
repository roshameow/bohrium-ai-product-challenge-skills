# Entity and relation schema (v1)

All vocabularies are declared in `resources/kg-policy.json`:
`entity_types`, `relation_types`, `relation_synonyms`, `attribution_values`,
`evidence_strength_values`, `alignment_decisions`.

## Entity types (`entity_types`)

| type | meaning | example surface from the material |
|-|-|-|
| `Researcher` | a named person/author (only when written in the text) | "Wang et al." is attribution, not an invented person node |
| `Material` | catalyst, polymer, alloy, compound, substrate, sample-class | `Cobalt-Alumina Catalyst` |
| `Method` | named method/approach/model/framework/algorithm/pipeline/protocol/assay/technique | `Temperature-Programmed Reduction` |
| `Task` | named task / benchmark task / dataset task | `Syngas Conversion Task` |
| `Metric` | a measured quantity name | `conversion`, `selectivity` |
| `Conclusion` | a claim sentence anchored to its quote | `CAC is suitable for methane conversion` |
| `Dataset` | named dataset/benchmark/corpus/database | `... Benchmark` |
| `Condition` | reserved for explicit condition entities (conditions are normally edge/node fields) | `250 °C` |
| `Entity` | grounded object whose type could not be determined | any verified quote surface |

Nodes only exist when at least one verified quote contains their label or
alias. Node fields: `node_id` (stable hash of scope+type+normalized label),
`label` (canonical), `type`, `aliases`, `source_ids`, `scope`, `conditions`,
`attributes`, `evidence[]`, `mention_count`, `merged_labels`,
`merge_basis`, `attribution`, `degree`, `context_conditions`,
`reported_values`.

## Relation types (`relation_types`)

| type | 中文 | direction | required cues (subset) |
|-|-|-|-|
| `uses` | 使用 | subject uses object | using, used, uses, employ, based on, rely on, utilize |
| `evaluates_on` | 在…上评估 | method/task evaluated on object | evaluated on, tested on, applied to, trained on, benchmarked on |
| `reports_metric` | 报告指标 | subject reports metric object | achieves, reached, reports, value + metric name |
| `compares` | 比较 | subject compared with object | compared with/to, versus, vs |
| `outperforms` | 优于 | subject better than object | outperform(s/ed), better than, superior to, higher than, exceeds |
| `supports` | 支持 | subject supports object | support(s/ed), confirm(s/ed), consistent with, corroborate |
| `contradicts` | 矛盾 | subject contradicts object | contradict(s/ed), inconsistent with, conflicts with, contrary to |
| `defines` | 定义 | subject defines object | is defined as, refers to, stands for, denotes |
| `part_of` | 属于 | subject part of object | part of, component of, belongs to, subset of |

Synonyms in `relation_synonyms` (`use`, `used`, `使用`, `report`, `compare`,
`better_than`, `support`, `contradict`, `define`, `part-of`, ...) are mapped to
the declared types on ingestion. Anything else is rejected as
`unsupported_relation_type` and kept as an abstention.

Edge fields: `edge_id`, `type`, `type_zh`, `subject`, `object`,
`subject_label`, `object_label`, `direction` (`subject->object`), `source_id`,
`paragraph_id`, `quote`, `conditions[]`, `direct_evidence`, `attribution`,
`evidence_strength`, `assertion_level`, `basis[]`, `evidence[]`, `value`,
`unit`, `origin`.

- `direct_evidence = true` only when attribution is not `cited_other` and the
  strength is `direct`.
- `evidence_strength` ∈ `{direct, indirect, cooccurrence, missing}`;
  `cooccurrence` is never asserted as an edge.
- `attribution` ∈ `{author_claim, cited_other, unknown}` (from
  `author_claim_cues` / `cited_other_cues`, or declared explicitly).

## Evidence item

```json
{"source_id": "10.xxxx/paper", "paragraph_id": "P12",
 "quote": "exact short span from that paragraph",
 "quote_verified": true, "match_mode": "exact_or_whitespace_normalized",
 "locator_kind": "declared_jats_paragraph_id_not_pdf_page",
 "attribution": "author_claim", "basis": "..."}
```

- `quote` is a whitespace-normalised exact substring of the declared paragraph,
  length >= `min_quote_chars` (4), clipped to <= `max_quote_chars` (800) at a
  sentence boundary when possible.
- Fragmented quotes (`...`/`…`) are accepted only when every fragment is >=
  `min_fragment_chars` (3) and the fragments appear in order.

## Alignment / merge / conflict records

- `merge_records`: within-source merges with `merged_labels[]` and
  `merge_basis[]` (`normalization`, `acronym_definition_in_text`,
  `verified_alias_claim`); accepted cross-paper merges add
  `two_sided_verified_quote`.
- `alignment_candidates`: cross-paper pairs kept separate with
  `decision: candidate_same_concept|candidate_merge` and a `reasons[]` list.
- `non_merge_records`: pairs that must not merge with `reasons[]` such as
  `type_mismatch`, `different_conditions_or_samples`,
  `different_reported_values`, `generic_term_does_not_identify_physical_object`,
  `declared_not_mergeable`.
- `conflict_records`: `same_label_type_mismatch`,
  `same_label_different_context`, `same_concept_not_mergeable`,
  `explicit_contradiction_relation`, `supports_vs_contradicts`, each with
  `decision` (`not_merged` / `recorded_not_resolved`) and evidence on both sides
  when available.
- `condition_split_records`: same `(source, type, subject, object)` asserted
  under different conditions; edges are kept separate and never averaged.
