# Contract adaptation

1. Read `/input/case.json` and find the contract: `output_contract`,
   `output_schema`, `result_contract`, `expected_output`, `output_spec`,
   `output_requirements`, or a nested equivalent.
2. Preserve every declared field name and type. Never replace the case schema
   with this Skill's preferred shape.
3. Always keep the exact `case_id`.
4. Map by normalised name using the table in `OUTPUT_CONTRACT.md`.
5. Coerce explicitly by declared type: `string` -> compact JSON for structured
   values; `array` -> wrap; `object` -> wrap; number -> parse or null.
6. If `additionalProperties` is `false`, emit only declared fields plus
   `case_id`.
7. A required field that cannot be sourced is left null, recorded under
   `_unmapped_required` in `contract_mapping.json`, and forces `partial`.
8. Write `result.json` even when the run is partial, so a crash still leaves a
   valid, honest artifact.

Audit checklist before delivery:

- `result.json` parses and contains every required field, non-empty;
- `case_id` matches exactly;
- no extra keys under `additionalProperties=false`;
- every path referenced in JSON exists under `/app/output`;
- no `NaN`/`Infinity`/comments/trailing commas;
- no credentials, session strings or signed URLs.
