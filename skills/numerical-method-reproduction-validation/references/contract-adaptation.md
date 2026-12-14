# Contract adaptation

1. Read `/input/case.json` and find the contract under one of:
   `output_contract`, `output_schema`, `result_schema`, `result_contract`,
   `expected_output`, `expected_outputs`, `output_requirements`, `output_spec`
   (top level or nested).
2. Accept every contract shape a real case may use and read the declared field
   names from it:
   * a JSON-Schema object with `properties`;
   * a `{"fields": {...}}` object or a `{"fields": [names...]}` hint;
   * a required-only JSON Schema (fields are synthesised from `required`);
   * a real JSON Schema reached through `$ref` + `$defs` / `definitions`
     (resolved, bounded, sibling keys overriding the referenced base);
   * a bare list of field names, or a list of `{"name": ...}` objects.
   `$ref`, `$defs`, `definitions` and `fields` are never emitted as output keys.
3. Preserve every declared field name and type. Never substitute this Skill's
   preferred shape for the case's.
4. Always keep the exact `case_id`.
5. Map by normalised name (letters and digits, lower-cased). The synonym table
   is in `OUTPUT_CONTRACT.md`.
6. Coerce explicitly by declared type: `string` -> compact JSON for structured
   values, `array` -> wrap scalars, `object` -> adapt nested properties when the
   schema lists them, number -> parse or null.
7. If `additionalProperties` is `false`, emit only declared fields plus
   `case_id`.
8. A required field (including a nested one) that cannot be sourced is left null,
   recorded under `_unmapped_required` in `contract_mapping.json`, and listed in
   `uncertainty.completeness.gaps`; it does not rewrite the emitted `status`.
   A contract that declares no status still receives the runtime-required
   `status` (unless a status alias is already declared).
9. Write `result.json` even when there are open gaps, so a crash still leaves a
   valid, honest artefact. `NaN`/`Infinity` are written as `null`.
10. The ordered `change_records` log is mapped to any declared change-record
    field; under `additionalProperties: false` without such a field it stays in
    `substantive_result.json` rather than breaking the contract.

Audit checklist before delivery:

- `result.json` parses and contains every required field, non-empty;
- `case_id` matches exactly;
- no extra keys under `additionalProperties=false`;
- a `$ref`/`$defs`, required-only, `fields`-list or bare-list contract still
  emits exactly its declared keys and no `$ref`/`$defs` placeholder;
- every path referenced in JSON exists under `/app/output`;
- no `NaN`/`Infinity`, comments or trailing commas;
- no credentials, session strings or signed URLs.
