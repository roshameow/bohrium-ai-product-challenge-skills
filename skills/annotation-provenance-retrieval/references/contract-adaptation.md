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
| `metadata` / `filemetadata` / `documentmetadata` | per-file document metadata |
| `directories` / `directorytree` / `directoryhierarchy` | the directory hierarchy |
| `changes` / `diffrecord` | authoring change records (list) |
| `changejournal` / `modifications` / `audittrail` | the full change log object |
| `relationcandidates` / `suggestedrelations` | association candidates (list) |
| `documents` / `documentindex` | PDF document records |

## Coercion and preservation

- A declared `type` is honoured: `string` serialises structured values,
  `array` wraps a scalar, `object` wraps a non-dict, numbers parse or become
  `null`.
- When `additionalProperties` is `false`, only declared fields (plus `case_id`)
  are emitted.
- A required field whose **name** the run cannot route is *not* treated as
  missing data: it gets the best faithful value for its declared type
  (`string` -> a factual sentence built from the computed counts, `array` ->
  `[]`, `object` -> `{"available": false, "reason": ...}`), recorded in
  `validation.best_effort_fields`. Only a declared `number`, `integer` or
  `boolean` has no honest empty value: it stays `null` and is the one
  contract-level cause of `status = partial`. The run never invents a value.
- A top-level `rubric`, `checklist`, `checks` or `output_contract` block in the
  case is copied through unchanged: ids, wording, order and thresholds are not
  rewritten.
