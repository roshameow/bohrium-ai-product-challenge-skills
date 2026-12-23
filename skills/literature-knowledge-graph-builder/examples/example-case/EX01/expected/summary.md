# Literature Knowledge Graph — result summary

- case_id: `ILLUSTRATIVE-KG-EX01`
- status: **answered** — 13 node(s) and 7 edge(s) built from 12 paragraph(s) in 2 source(s); 5/5 queries answered; 20 abstention record(s) preserved
- skill: literature-knowledge-graph 1.0.0
- schema: literature-knowledge-graph/graph-v1

## Measured counts (from the built graph)

| measure | value |
|-|-|
| sources_read | 2 |
| paragraphs_read | 12 |
| entity_candidates | 16 |
| nodes | 13 |
| edges | 7 |
| direct_edges | 5 |
| cited_or_indirect_edges | 2 |
| abstentions | 20 |
| merge_records | 5 |
| alignment_candidates | 1 |
| non_merge_records | 3 |
| conflict_records | 3 |
| condition_split_records | 0 |
| evidence_refs | 23 |
| evidence_items_verified | 23 |

## Sources

| source_id | title | paragraphs |
|-|-|-|
| `10.0000/illustrative.a` | ILLUSTRATIVE Paper A (synthetic test fixture, not a real publication) | 6 |
| `10.0000/illustrative.b` | ILLUSTRATIVE Paper B (synthetic test fixture, not a real publication) | 6 |

## Nodes / edges by relation type

- node types: Conclusion=1, Material=4, Method=2, Metric=4, Researcher=1, Task=1
- relation types: reports_metric=4, uses=2, evaluates_on=1

## Executed queries

| id | kind | question | status | evidence refs |
|-|-|-|-|-|
| Q-001 | entity_lookup | What does the graph know about entity 'Cobalt-Alumina Catalyst'? | answered | 8 |
| Q-002 | relation_query | Which 'reports_metric' relations are asserted, with conditions and evidence? | answered | 4 |
| Q-003 | neighbourhood | Which nodes and edges surround 'Cobalt-Alumina Catalyst'? | answered | 5 |
| Q-004 | alignment_conflict | Which same-name terms across papers are merge candidates, non-merges or conflicts? | answered | 8 |
| Q-005 | undetermined | Which relations cannot be determined from the material? | answered | 8 |

## Cross-paper alignment and conflicts

- alignment candidates: 1
  - `Temperature-Programmed Reduction` (10.0000/illustrative.a) vs `Temperature-Programmed Reduction` (10.0000/illustrative.b): candidate_same_concept — identical_normalized_label_in_two_sources; kept separate until an explicit two-sided merge basis exists
- non-merge records: 3
  - `Cobalt-Alumina Catalyst` vs `Cobalt-Alumina Catalyst`: not merged — different_conditions_or_samples, different_reported_values
  - `conversion` vs `conversion`: not merged — different_conditions_or_samples, different_reported_values
  - `selectivity` vs `selectivity`: not merged — different_conditions_or_samples, different_reported_values
- conflict records: 3
  - same_label_different_context `Cobalt-Alumina Catalyst` (10.0000/illustrative.a / 10.0000/illustrative.b): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `conversion` (10.0000/illustrative.b / 10.0000/illustrative.a): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `selectivity` (10.0000/illustrative.a / 10.0000/illustrative.b): not_merged — different_conditions_or_samples, different_reported_values

## Undetermined items (abstentions with reasons)

- by reason: cooccurrence_only_no_relation_cue=10, relation_unresolved_no_endpoint=9, not_reported_in_source=1
  - A-001: relation_unresolved_no_endpoint — uses cue 'used' in: In this study, we used the Cobalt-Alumina Catalyst (CAC) to convert syngas at 250 °C and 2 MPa.
  - A-002: cooccurrence_only_no_relation_cue — Cobalt-Alumina Catalyst ~ CAC
  - A-003: cooccurrence_only_no_relation_cue — CAC ~ conversion
  - A-004: relation_unresolved_no_endpoint — compares cue 'compared with' in: Compared with the Iron-Based Catalyst (IBC), the CAC outperformed IBC in selectivity.
  - A-005: relation_unresolved_no_endpoint — outperforms cue 'outperform' in: Compared with the Iron-Based Catalyst (IBC), the CAC outperformed IBC in selectivity.
  - A-006: cooccurrence_only_no_relation_cue — Iron-Based Catalyst ~ IBC
  - A-007: cooccurrence_only_no_relation_cue — Iron-Based Catalyst ~ IBC
  - A-008: cooccurrence_only_no_relation_cue — CAC ~ CAC is suitable for methane conversion

## Evidence and boundaries

- locator kind: organiser paragraph IDs from the supplied material (JATS <p id> or declared paragraph_id); NO PDF page numbers exist in this package
- verified evidence items: 23 / 23
- quote verification modes: {"auto_exact_sentence_substring": 23}

## Limitations

- locators are organiser paragraph IDs (JATS <p id> or declared paragraph_id); no PDF page numbers exist in the supplied package
- inline formulas/sub-superscripts may be linearised in the text layers; the XML files remain for checking
- no image pixels, supplementary attachments or underlying experimental/clinical data are inferred
- auto extraction is cue-based and conservative; Agent claims must pass verbatim quote verification and rejected claims are listed as abstentions
- cross-paper merges require two-sided verified quotes and compatible conditions/types; otherwise nodes stay separate and a conflict/non-merge record is kept
- abstentions are outputs with reasons, not refusals

## Decisions recorded

- PARAGRAPH_INDEX_DEDUP: field=paragraphs.duplicates offending=24 limit=identical (source_id, paragraph_id, text) kept once
- EXTRACTION_SOURCES: field=claims/auto offending={'claims_entities': 0, 'claims_relations': 0, 'claims_alignm limit=claims ledger and/or deterministic auto cues

