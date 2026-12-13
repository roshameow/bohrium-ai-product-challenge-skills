# Refusal and partial-status policy

Refusal is a first-class result. The engine never fills a gap with a plausible
sentence.

| Situation | `status.state` | Where the reason lives |
|---|---|---|
| no readable source or passage | `refused` | `status.components.evidence_locators = refused`, `novelty.classification = refused` |
| fewer than `min_sources` (default 4) | `partial` | `status.reasons[]` + `status.corpus_sufficient = false` |
| no research idea text | `partial` | `exceptions[] = no_research_idea_found` |
| no novelty claim found | `partial` | `exceptions[] = no_claims_extracted` |
| question component missing | `partial` | `research_question.components_missing`, `status.reasons[]` |
| claim uses absolute-first language | unchanged | `novelty.absolute_novelty_refused`, verdict `undetermined` |
| claim too underspecified (< 3 elements) | unchanged | verdict `undetermined` with the reason |
| required contract field unmappable | `partial` | `status.unmapped_contract_fields`, `contract_mapping.mapping` |
| unreadable / non-UTF-8 / oversized file | unchanged | `exceptions[]`, `method.screening` |
| engine exception | `refused` | `exceptions[] = engine_exception`, no invented fields |
| spec from a different case | unchanged | `exceptions[] = spec_case_id_mismatch`, spec ignored |

## Rules

- A refusal names the component, the measured value and the threshold it missed.
- A refused or partial result is still a complete file: the same schema, the
  same `case_id`, the missing fields explicitly `null` and declared.
- `status.state = complete` is only possible when no component is partial or
  refused and no required contract field is unmapped.
- "Materials missing", "cannot judge" and "runtime failure" are three different
  states and are never merged into one message.
