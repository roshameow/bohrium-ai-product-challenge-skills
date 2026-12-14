# Refusal, partial-status and best-effort policy

The engine delivers a **complete best-effort assessment** whenever it can read
the material, and discloses every shortfall inside that result. It never fills a
gap with a plausible sentence, and it never withholds a produced answer behind a
lowered status.

| Situation | `status.state` | Where the fact is reported |
|---|---|---|
| no readable source or passage | `refused` | `status.components.evidence_locators = refused`, `novelty.classification = refused`, `status.state_note` |
| input directory / case.json unreadable | `refused` | `exceptions[] = input_unreadable`, the four artifacts are still written |
| engine exception with an authored spec | `complete` (re-derived from the case text) | `exceptions[] = spec_ignored_after_engine_exception` |
| engine exception with no fallback | `refused` | `exceptions[] = engine_exception`, no invented fields |
| fewer than `min_sources` (default 4) | `complete` | `status.advisories[]`, `status.corpus_sufficient = false`, `novelty.corpus_bound`, low confidence |
| no research idea text | `complete` | `exceptions[] = no_research_idea_found` |
| no novelty claim found | `complete` | `exceptions[] = no_claims_extracted`, novelty `not_applicable` |
| question component missing | `complete` | `research_question.components_missing`, `status.advisories[]` |
| claim uses absolute-first language | `complete` | `novelty.absolute_novelty_refused`, verdict `undetermined` |
| claim too underspecified (< 3 elements) | `complete` | verdict `undetermined` with the reason |
| required string/object/array field unmappable | `complete` | `status.unmapped_contract_fields`, `status.advisories[]`, `contract_mapping.mapping` |
| required **numeric/boolean** field unmappable | `partial` | `status.underivable_required_fields`, `status.unmapped_contract_fields` |
| unreadable / non-UTF-8 / oversized file | `complete` | `exceptions[]`, `method.screening` |
| spec from a different case | `complete` | `exceptions[] = spec_case_id_mismatch`, spec ignored |
| a record that restates the proposal | `complete` | `exceptions[] = record_is_proposal_text`, the record is not a source |

## Rules

- A disclosure names the component, the measured value and the threshold it
  missed; a refusal names the same for the thing that could not be produced.
- Every result is a complete file: the same schema, the same `case_id`, missing
  fields explicitly `null` and declared, `status.advisories[]` populated.
- `status.state = "complete"` means "the assessment was delivered in full", not
  "every component met its threshold". `status.components` and
  `status.advisories` carry the per-component truth.
- `status.state = "partial"` exists for exactly one reason: a required
  numeric/boolean contract field the supplied evidence cannot derive. Nothing
  is invented to satisfy it.
- `status.state = "refused"` exists only when there is no assessment to
  deliver: an unreadable input or a corpus with no readable source/passage.
  A refused run still writes `result.json`, `evidence_matrix.json`,
  `assessment_log.json` and `REPORT.md`, and still exits 0.
- "Materials missing", "cannot judge" and "runtime failure" are three different
  states and are never merged into one message.
