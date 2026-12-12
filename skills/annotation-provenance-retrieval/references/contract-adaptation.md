# Contract adaptation

The case's own output contract has precedence over this Skill's preferred
schema. `result.json` keeps the exact `case_id` and every declared field.

## Discovery

`engine.discover_contract` looks for `output_contract`, `output_schema`,
`result_contract`, `expected_output`, `expected_result` or `output_shape` in
`case.json`, and also accepts a JSON-Schema-shaped object with `properties`,
`required` and `additionalProperties`.

## Mapping

Declared field names are normalised (lower-case, non-alphanumerics removed) and
matched:

| Declared field (normalised) | Source |
|---|---|
| `case_id` | exact case id |
| `status` / `state` | run status |
| `summary` / `answer` / `conclusion` / `result` | bounded summary |
| `inventory` / `files` / `catalog` / `library` | file inventory |
| `annotations` / `highlights` / `provenance` | annotation index |
| `notes` / `structurednotes` / `knowledge` | structured notes |
| `relations` / `links` | relation and version links |
| `index` / `retrieval` / `searchindex` | retrieval index |
| `answers` / `questions` / `qa` | answers and refusals |
| `refusals` / `unsupported` | refusal records |
| `coverage` / `scope` | coverage counts |
| `evidence` / `evidencematrix` / `sources` | evidence matrix |
| `uncertainties` / `limitations` | uncertainty records |
| `operations` / `log` | operation log |
| `validation` / `checks` | self-check record |
| `legend` / `colorsemantics` | colour legend |

## Coercion and preservation

- A declared `type` is honoured: `string` serialises structured values,
  `array` wraps a scalar, `object` wraps a non-dict, numbers parse or become
  `null`.
- When `additionalProperties` is `false`, only declared fields (plus `case_id`)
  are emitted.
- A required field that cannot be mapped is recorded under
  `_unmapped_required`, left `null`, and forces `status = partial`. The run
  never invents a value to satisfy a contract.
- A top-level `rubric`, `checklist`, `checks` or `output_contract` block in the
  case is copied through unchanged: ids, wording, order and thresholds are not
  rewritten.
