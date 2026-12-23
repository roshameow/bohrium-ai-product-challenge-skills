# Literature Knowledge Graph — result summary

- case_id: `ILLUSTRATIVE-KG-EX02`
- status: **answered** — 14 node(s) and 7 edge(s) built from 3 paragraph(s) in 3 source(s); 5/5 queries answered; 5 abstention record(s) preserved
- skill: literature-knowledge-graph 1.0.0
- schema: literature-knowledge-graph/graph-v1

## Measured counts (from the built graph)

| measure | value |
|-|-|
| sources_read | 3 |
| paragraphs_read | 3 |
| entity_candidates | 3 |
| nodes | 14 |
| edges | 7 |
| direct_edges | 5 |
| cited_or_indirect_edges | 2 |
| abstentions | 5 |
| merge_records | 1 |
| alignment_candidates | 1 |
| non_merge_records | 7 |
| conflict_records | 7 |
| condition_split_records | 0 |
| evidence_refs | 24 |
| evidence_items_verified | 24 |

## Sources

| source_id | title | paragraphs |
|-|-|-|
| `10.0000/illustrative.c` | ILLUSTRATIVE Paper C (synthetic incremental fixture, not a real publication) | 3 |
| `10.0000/illustrative.a` | ILLUSTRATIVE Paper A (synthetic test fixture, not a real publication) | 6 |
| `10.0000/illustrative.b` | ILLUSTRATIVE Paper B (synthetic test fixture, not a real publication) | 6 |

## Nodes / edges by relation type

- node types: Conclusion=2, Material=4, Method=2, Metric=5, Task=1
- relation types: reports_metric=5, uses=2

## Executed queries

| id | kind | question | status | evidence refs |
|-|-|-|-|-|
| Q-001 | entity_lookup | What does the graph know about entity 'Cobalt-Alumina Catalyst'? | answered | 8 |
| Q-002 | relation_query | Which 'reports_metric' relations are asserted, with conditions and evidence? | answered | 5 |
| Q-003 | neighbourhood | Which nodes and edges surround 'Cobalt-Alumina Catalyst'? | answered | 5 |
| Q-004 | alignment_conflict | Which same-name terms across papers are merge candidates, non-merges or conflicts? | answered | 8 |
| Q-005 | undetermined | Which relations cannot be determined from the material? | answered | 5 |

## Cross-paper alignment and conflicts

- alignment candidates: 1
  - `Temperature-Programmed Reduction` (10.0000/illustrative.a) vs `Temperature-Programmed Reduction` (10.0000/illustrative.b): candidate_same_concept — identical_normalized_label_in_two_sources; kept separate until an explicit two-sided merge basis exists
- non-merge records: 7
  - `Cobalt-Alumina Catalyst` vs `Cobalt-Alumina Catalyst`: not merged — different_conditions_or_samples, different_reported_values
  - `Cobalt-Alumina Catalyst` vs `Cobalt-Alumina Catalyst`: not merged — different_conditions_or_samples, different_reported_values
  - `Cobalt-Alumina Catalyst` vs `Cobalt-Alumina Catalyst`: not merged — different_conditions_or_samples, different_reported_values
  - `conversion` vs `conversion`: not merged — different_conditions_or_samples, different_reported_values
  - `selectivity` vs `selectivity`: not merged — different_conditions_or_samples, different_reported_values
  - `selectivity` vs `selectivity`: not merged — different_conditions_or_samples, different_reported_values
  - `selectivity` vs `selectivity`: not merged — different_conditions_or_samples, different_reported_values
- conflict records: 7
  - same_label_different_context `Cobalt-Alumina Catalyst` (10.0000/illustrative.a / 10.0000/illustrative.c): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `Cobalt-Alumina Catalyst` (10.0000/illustrative.a / 10.0000/illustrative.b): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `Cobalt-Alumina Catalyst` (10.0000/illustrative.c / 10.0000/illustrative.b): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `conversion` (10.0000/illustrative.b / 10.0000/illustrative.a): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `selectivity` (10.0000/illustrative.a / 10.0000/illustrative.b): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `selectivity` (10.0000/illustrative.a / 10.0000/illustrative.c): not_merged — different_conditions_or_samples, different_reported_values
  - same_label_different_context `selectivity` (10.0000/illustrative.b / 10.0000/illustrative.c): not_merged — different_conditions_or_samples, different_reported_values

## Undetermined items (abstentions with reasons)

- by reason: cooccurrence_only_no_relation_cue=3, not_reported_in_source=1, relation_unresolved_no_endpoint=1
  - A-001: relation_unresolved_no_endpoint — uses cue 'used' in: In this work we used the Cobalt-Alumina Catalyst (CAC) at 275 °C and 1.5 MPa for methane conversion.
  - A-002: cooccurrence_only_no_relation_cue — Cobalt-Alumina Catalyst ~ CAC
  - A-003: cooccurrence_only_no_relation_cue — CAC ~ selectivity
  - A-004: not_reported_in_source — We conclude that the CAC is a candidate catalyst for methane conversion, while the stability was not measured.
  - A-005: cooccurrence_only_no_relation_cue — CAC ~ CAC is a candidate catalyst for methane conversion, while the

## Evidence and boundaries

- locator kind: organiser paragraph IDs from the supplied material (JATS <p id> or declared paragraph_id); NO PDF page numbers exist in this package
- verified evidence items: 24 / 24
- quote verification modes: {"auto_exact_sentence_substring": 24}

## Limitations

- locators are organiser paragraph IDs (JATS <p id> or declared paragraph_id); no PDF page numbers exist in the supplied package
- inline formulas/sub-superscripts may be linearised in the text layers; the XML files remain for checking
- no image pixels, supplementary attachments or underlying experimental/clinical data are inferred
- auto extraction is cue-based and conservative; Agent claims must pass verbatim quote verification and rejected claims are listed as abstentions
- cross-paper merges require two-sided verified quotes and compatible conditions/types; otherwise nodes stay separate and a conflict/non-merge record is kept
- abstentions are outputs with reasons, not refusals

## Decisions recorded

- EXTRACTION_SOURCES: field=claims/auto offending={'claims_entities': 0, 'claims_relations': 0, 'claims_alignm limit=claims ledger and/or deterministic auto cues
- INCREMENTAL_UPDATE: field=prior_graph offending=prior-graph.json limit=prior node/edge ids are preserved when the same entity appears again

