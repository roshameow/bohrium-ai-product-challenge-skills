# OUTPUT_CONTRACT — result.json fields and resolution rules

`result.json` is written to `/app/output/result.json` (and a human-readable `result.md` next to it).
Top-level keys are ordered and deterministic. No absolute paths, no timestamps.

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | `paper-equation-audit/result-v1` |
| `skill` | object | `{name, version, policy_digest}` — digest of the single constant source |
| `case_id` | string | from `case.json` (`case_id`/`caseId`/`id`/`name`/`case`) or the input directory name |
| `status` | string | `answered` / `partial` / `insufficient_evidence` / `unable_to_judge` |
| `status_reason` | string | measured reasons, semicolon-joined (empty reasons → all resolved) |
| `summary` | object | measured counts (equations, formats, parse failures, symbols by basis, unresolved, per-category verdict counts, derivation status, findings/uncertainty/sources totals, contract mapped/total) |
| `contract` | object | every declared `output_contract` field mapped through `contract_field_map`; unmappable required fields are `null`; always contains `case_id` |
| `contract_meta` | object | `{declared, fields, mapped, unmapped}` |
| `equations` | array | `{equation_id, source_id, origin_format, equation_number?, locator, raw_input, canonical_latex, structure_digest, metrics, checks{roundtrip}, annotation_check, symbols_used, ast}`; `equation_number` is present only when the source carries a display number (MathML `(n)` / LaTeX `\tag{n}`) |
| `variables` | array | `{name, occurrences, equations, definition, unit, dimension, value_range, basis, claimed_basis, verified, auto_extracted, locator, unit_dimension, uncertainty_ids, findings}` |
| `derivation` | object | `{status, reason, steps[], equation_explanations[], plan_origin, dependencies[]?}`; step `depends_on`/`depends_on_resolved` and the top-level `dependencies` graph appear only when a plan declares cross-formula references |
| `checks` | object | `{structure[], dimension[], algebraic[], numeric_substitution[], explicit_metrics[]}` |
| `findings` | array | every decision problem as `{rule_id, category, severity, field, offending_value, limit, message}` |
| `uncertainty` | array | `{id, field, reason, basis}` for every unresolved/unreported item |
| `sources` | array | `{source_id, equation_id?, kind, file, line?, quote?, xpath?, verified?, page?, paragraph?, figure?, table?}`; position fields are present only when the material carries explicit markers |
| `change_records` | array | deterministic pipeline steps with produced artifacts and measured notes |
| `limitations` | array | honest scope limits (subset, no OCR/CAS, missing-branch semantics) |

## Field resolution rules

- `output_contract` may be a dict (`name → spec` where `spec.required == false` marks optional) or a
  list of strings / dicts with `name`/`field`/`key`.
- Names are matched against `resources/equation-policy.json#contract_field_map` (exact lowercase, then
  the last dotted token). Mapped fields take the value at the mapped path in the result bundle
  (e.g. `verification` → `checks`, `variable_table` → `variables`, `metrics` → `checks.explicit_metrics`).
- Unmapped optional fields are `null` without findings; unmapped required fields are `null` with
  `H03`, an uncertainty entry and `status=partial` with the field named in `status_reason`.
- Numeric substitution checks with evaluated values also carry `intermediate` (per-subexpression `{path, latex, value}` trace) and `validity_range` (declared symbol ranges) when available.
- Locator position fields (`page`, `paragraph`, `figure`, `table`) are derived only from explicit page markers / captions, or passed through when an Agent declares them; they are never invented.
- Missing data is never coerced: unresolved variables keep `definition/unit/value_range = null`;
  skipped substitutions keep `lhs_value/rhs_value = null`.
- `result_check.py` re-reads the file and validates: required keys, decision fields on findings and
  checks, uncertainty record shape, verdict values, summary/count consistency and the honest-null rules.

## Minimal observed output

See `examples/EX01/expected/result.json` (2 MathML equations, 5 verified variables, verified derivation,
dimension checks pass, contract fully mapped, `status=answered`) and
`examples/EX02/expected/result.json` (real missing branch: 0 equations, 0 fabricated variables,
explicit conditions checked, `status=insufficient_evidence`). Both are author-made synthetic
examples, explicitly labelled illustrative in `examples/README.md`.
