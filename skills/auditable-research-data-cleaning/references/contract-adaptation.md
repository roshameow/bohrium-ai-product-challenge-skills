# Contract adaptation

The case's own `output_contract` has precedence over everything in this Skill.
`/app/output/result.json` contains:

- the exact `case_id` (from the case, never invented);
- every declared contract field, with the declared type where the value can be
  adapted, otherwise `null`.

## Forms recognised

| Form | Example | Handling |
|---|---|---|
| `json-schema` | `{"type":"object","properties":{...},"required":[...]}` | properties become fields; `required` respected |
| `array-schema` | `{"type":"array","items":{"type":"object","properties":{...}}}` | item properties become fields |
| `fields-dict` | `{"fields": {"cleaned_table":"array"}}` | each key is a field |
| `field-list` | `{"fields":[{"name":"cleaned_table","type":"array"}]}` | list of specs |
| `flat` | `{"cleaned_table":"array","status":"string"}` | mapping |
| `prose` | a sentence listing ``cleaned_table: array`` | extracted pairs |
| `fallback` | no contract found | the standard eight fields |

## Semantic routes

Each declared field name is matched (case-insensitively) to a route that
supplies its value. First match wins:

| route | payload | patterns |
|---|---|---|
| `case_id` | exact case id | `case_id`, `case`, `id` |
| `cleaned_table` | analysis-ready rows | `clean`, `data`, `rows`, `records`, `table`, `dataset`, `processed` |
| `field_report` | merged field-level counts | `field*report`, `quality*report`, `report`, `summary`, `quality` |
| `cleaning_log` | one entry per operation | `clean*log`, `log`, `operations`, `actions`, `changes`, `audit` |
| `duplicates` | groups + conflicts | `duplic`, `dedup` |
| `unit_conversions` | conversion provenance | `unit*convert`, `convert`, `conversion`, `units`, `unit*map` |
| `qc_report` | QC flags | `qc`, `quality*control`, `outlier`, `anomal*value` |
| `issues` | anomalies, refusals, ambiguities | `issue`, `anomal`, `uncertain`, `refus`, `problem`, `warning`, `flag` |
| `provenance` | policy + pointers + workorder | `proven`, `evidence`, `sources`, `lineage`, `orig` |
| `status` | `complete`/`partial`/`failed` | `status`, `state`, `outcome` |
| `refusals` | issues whose code ends `REFUSED` | `refus`, `unresolved`, `gaps` |
| `notes` | **not populated** unless a supplied source defines it | `notes`, `narrative`, `comment`, `description`, `explanation`, `answer`, `conclusion` |

A `notes`/`narrative` field is deliberately **not** generated from the model:
if the contract requires a narrative the Agent must author it from the case
material. An unpopulated required field becomes `null` and forces `partial`
with `UNMAPPED_REQUIRED_FIELD`, including the field name and a recovery action.

## Types

`array`/`list`, `object`/`dict`, `string`, `integer`, `number`, `boolean` are
enforced. A value that does not adapt to the declared type is replaced by
`null` and the mapping entry records `type_ok: false`. Extra keys are never
added to `result.json`; the standard machine-readable artifacts live beside it
(`field_report.json`, `cleaning_log.json`, `duplicates.json`, `evidence/…`) so
contract conformance is never traded for convenience.

## Mapping receipt

`/app/output/contract_mapping.json` records, per field: the route used, the
declared type, whether it is required, whether it is present, and whether the
type adapted. This is the mechanical proof that the Skill honoured the case
contract rather than its own schema.
