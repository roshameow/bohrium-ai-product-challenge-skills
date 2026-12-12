# Contract adaptation

1. Read `/input/case.json` and find the contract under one of:
   `output_contract`, `output_schema`, `result_schema`, `result_contract`,
   `expected_output`, `expected_outputs`, `output_requirements`, `output_spec`
   (top level or nested).
2. Preserve every declared field name and type. Never substitute this Skill's
   preferred shape for the case's.
3. Always keep the exact `case_id`.
4. Map by normalised name (letters and digits, lower-cased). The synonym table
   is in `OUTPUT_CONTRACT.md`.
5. Coerce explicitly by declared type: `string` -> compact JSON for structured
   values, `array` -> wrap scalars, `object` -> adapt nested properties when the
   schema lists them, number -> parse or null.
6. If `additionalProperties` is `false`, emit only declared fields plus
   `case_id`.
7. A required field (including a nested one) that cannot be sourced is left null,
   recorded under `_unmapped_required` in `contract_mapping.json`, and forces the
   emitted `status` to `partial`.
8. Write `result.json` even when the run is partial, so a crash still leaves a
   valid, honest artefact. `NaN`/`Infinity` are written as `null`.

Audit checklist before delivery:

- `result.json` parses and contains every required field, non-empty;
- `case_id` matches exactly;
- no extra keys under `additionalProperties=false`;
- every path referenced in JSON exists under `/app/output`;
- no `NaN`/`Infinity`, comments or trailing commas;
- no credentials, session strings or signed URLs.
