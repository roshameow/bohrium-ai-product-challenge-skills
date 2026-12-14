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
| `statistical_assumptions` | per-field assumptions + supported/unsupported statistics | `statistic`, `assumption`, `hypothes`, `distribution`, `analysis*plan`, `downstream` |
| `figure_plan` | per-field chart selection record | `figure`, `chart`, `plot`, `plotting`, `visual`, `graph` |
| `database_schema` | portable DDL for the cleaned table | `database`, `sql`, `ddl`, `query`, `db*schema`, `table*schema`, `schema` |
| `code_record` | scripts + version + phase commands | `code`, `script`, `execution`, `runtime`, `program` |
| `cleaned_table` | analysis-ready rows | `clean`, `data`, `rows`, `records`, `table`, `dataset`, `processed` |
| `field_report` | merged field-level counts | `field*report`, `quality*report`, `report`, `summary`, `quality` |
| `cleaning_log` | one entry per operation | `clean*log`, `log`, `operations`, `actions`, `changes`, `audit` |
| `duplicates` | groups + conflicts | `duplic`, `dedup` |
| `unit_conversions` | conversion provenance | `unit*convert`, `convert`, `conversion`, `units`, `unit*map` |
| `qc_report` | QC flags | `qc`, `quality*control`, `outlier`, `anomal*value` |
| `issues` | disclosures, policy conflicts and gaps (each with `kind`) | `issue`, `anomal`, `uncertain`, `refus`, `problem`, `warning`, `flag` |
| `provenance` | policy + pointers + workorder | `proven`, `evidence`, `sources`, `lineage`, `orig` |
| `status` | `complete`/`partial`/`failed` | `status`, `state`, `outcome` |
| `refusals` | issues with `kind = policy_conflict` | `refus`, `unresolved`, `gaps` |
| `notes` | a factual narrative built from the computed counts | `notes`, `narrative`, `comment`, `description`, `explanation`, `answer`, `conclusion` |

A contract block that parses to **no fields** (empty mapping/list, or a prose
block with no recognisable field names) is treated as an absent contract and the
standard field set is used, so `result.json` never collapses to `{"case_id": …}`.

Routes are matched **specific-first**: `cleaning_log` is resolved before
`cleaned_table` so the broad `clean*` pattern cannot steal the log.

A `notes`/`narrative` field receives a one-paragraph account of what the run
actually produced (tables, rows kept of raw, fields reported, duplicate groups,
conversions, QC flags, resolved policy, issue codes, evidence files). Every
number in it is read from the computed result — nothing is invented, and it is
never a substitute for a scientific value.

The four added routes supply the deliverables the task text names explicitly
("统计假设", "图表选择", "数据库字段", "代码运行") with a real computed payload.
They are derived from the already-cleaned result and never change a value or the
status; a censored numeric field reports `mean`/`standard_deviation` as
*unsupported* rather than refusing the whole field. If the contract types one as
`array`, the payload becomes a list of the per-table records.

A field with no matching route still gets content when its declared type allows
one: `string` → the narrative, `array` → `[]`, `object` → `{}`, all flagged
`BEST_EFFORT_FIELD`. Only an underivable `number`/`integer`/`boolean` stays
`null`, which yields `UNMAPPED_REQUIRED_FIELD` and `status = partial` with the
field name and a recovery action.

## Types

`array`/`list`, `object`/`dict`, `string`, `integer`, `number`, `boolean` are
enforced. A structured payload under a declared `string` key is serialised to
faithful JSON text (lossless, never `null`). A value that does not adapt to the
declared type is otherwise replaced by
`null` and the mapping entry records `type_ok: false`. Extra keys are never
added to `result.json`; the standard machine-readable artifacts live beside it
(`field_report.json`, `cleaning_log.json`, `duplicates.json`, `evidence/…`) so
contract conformance is never traded for convenience.

## Mapping receipt

`/app/output/contract_mapping.json` records, per field: the route used, the
declared type, whether it is required, whether it is present, and whether the
type adapted. This is the mechanical proof that the Skill honoured the case
contract rather than its own schema.
