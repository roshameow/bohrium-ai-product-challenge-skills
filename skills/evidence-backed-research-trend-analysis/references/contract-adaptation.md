# Contract adaptation

1. Read `/input/case.json` and find the contract. Recognised names include
   `output_contract`, `output_schema`, `result_schema`, `result_contract`,
   `expected_output`, `output_spec`, `output_requirements`, `result_format`,
   `output_format`, `response_format`, `answer_format`, `output_shape`,
   `required_fields`, `output_fields`, `rubric`, `checklist`, `checks`,
   `deliverables`, or a nested equivalent.
2. Classify the contract form (`contract_mapping.json` records it):
   `flat_mapping`, `fields_dict`, `field_list`, `json_schema`, `array_schema`,
   `checklist_fields`, `checklist_prose`, or `absent`. A prose rubric or
   checklist carries no machine field names, so the documented default shape is
   emitted and `_contract_form` records why.
3. Preserve every declared field name and type. Never replace the case schema
   with this Skill's preferred shape.
4. Always keep the exact `case_id`. The engine searches for it (`case_id`,
   `caseId`, `id`, `task_id`, `sample_id`, `item_id`, depth-bounded) and records
   the pointer it used under `_case_id_pointer`; record ids inside a corpus are
   skipped.
5. Map by normalised name using the table in `OUTPUT_CONTRACT.md`. Additional
   synonyms map the additive deliverables too: `coverage_table` /
   `coverage_breakdown` -> the coverage tables; `screening` /
   `screening_protocol` / `search_strategy` -> the screening protocol;
   `statistics` / `trend_statistics` / `significance` ->
   `time_trend.statistics`; `change_records` / `changelog` ->
   `run_manifest.change_records`. These are additive: they never replace a
declared field and never change a value an earlier engine produced.
6. Coerce explicitly by declared type: `string` -> compact JSON for structured
   values; `array` -> wrap; `object` -> wrap; number -> parse or null. A declared
   `enum` is satisfied with the nearest honest member (for example
   `complete -> ok`); if no member fits, the field is reported under
   `_enum_violations` and the run becomes `partial` rather than emitting an
   out-of-enum value silently.
7. If `additionalProperties` is `false`, emit only declared fields plus
   `case_id`.
8. A required field (top-level or nested) that cannot be sourced is left null,
   recorded under `_unmapped_required` in `contract_mapping.json`, and forces
   `partial`.
9. Write `result.json` even when the run is partial, so a crash still leaves a
   valid, honest artifact.

Audit checklist before delivery:

- `result.json` parses and contains every required field, non-empty;
- `case_id` matches exactly;
- no extra keys under `additionalProperties=false`;
- every path referenced in JSON exists under `/app/output`;
- no `NaN`/`Infinity`/comments/trailing commas;
- no credentials, session strings or signed URLs.
