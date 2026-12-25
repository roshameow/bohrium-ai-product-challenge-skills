# Result contract and field mapping

The case's own contract wins. This document describes how the engine reads it
and how it maps its substantive result onto declared field names.

## Contract discovery

Recognised keys (normalized, case-insensitive, non-alphanumerics removed):
`output_contract`, `output_schema`, `result_schema`, `result_contract`,
`expected_output`, `output_requirements`, `contract`, `output_spec`,
`result_format`, `output_format`, `response_format`, `answer_format`,
`output_shape`, `result_shape`, `required_fields`, `output_fields`, `rubric`,
`checklist`, `checks`, `deliverables`, `output_template`, or a nested equivalent
(bounded depth, e.g. `task.output_contract`). A specific `output_contract` wins
over a generic `rubric`/`deliverables`.

## Forms and behaviour

| form | detected as | emitted |
|---|---|---|
| `flat_mapping` | `{field: "string"}` | exactly those fields |
| `fields_dict` | `{"fields": {name: type}}` | exactly those fields |
| `field_list` | `{"fields": [name, ...]}` | those fields, typed `string` |
| `json_schema` | `{"type":"object","properties":{...}}` | top-level properties, nested objects assembled from their properties |
| `array_schema` | `{"type":"array","items":{"properties":{...}}}` | `items.properties` become the fields |
| `checklist_fields` | list of `{field|name, type}` or short field-like strings | those fields |
| `checklist_prose` | list of long prose strings | the documented default shape, `_contract_form` says why |
| `absent` | no contract found | the documented default shape |

`required` (or `required_fields`) is honoured at top level and recursively in
nested object schemas. `additionalProperties: false` removes everything not
declared except `case_id`.

## Default shape (only when no field names are declared)

```json
{
  "case_id": "...", "status": "complete|partial (partial = no deliverable written)",
  "summary": "...", "review": "markdown",
  "protocol": {...}, "prisma": {...},
  "screening": {"counts": {...}, "records": {...}, "duplicates": [...]},
  "evidence": [ ... ], "extraction": {...}, "quality": {...},
  "synthesis": {...}, "conflicts": [...], "research_gaps": [...],
  "claims": [...], "proposal": {...}, "uncertainty": {...}, "refusals": [...],
  "sources": [...], "run_manifest": {...}
}
```

## Mapping table (normalized names)

| declared field name (any of) | substantive source |
|---|---|
| `case_id` | `case_id` (exact copy; never regenerated) |
| `status`, `state`, `run_status`, `result_status` | `status.state` (`status` object if declared as object) |
| `summary`, `conclusion(s)`, `main_result`, `overall`, `answer` | synthesised bounded summary |
| `review`, `review_report`, `literature_review`, `report` | markdown review built from claims |
| `review_question`, `question`, `research_question`, `objective` | the exact question |
| `protocol`, `search_protocol`, `search_strategy`, `search`, `pico` | `protocol` (query string, databases, fields, limits, execution date, per-block intent/query terms) |
| `search_query`, `search_string`, `query`, `boolean_query` | executable query string (or the full search protocol if declared as an object) |
| `criteria`, `inclusion_criteria`, `exclusion_criteria`, `eligibility_criteria` | versioned compiled criteria array |
| `prisma`, `prisma_flow`, `flow`, `counts`, `selection_process` | `prisma` |
| `screening`, `screening_records`, `screening_log`, `inclusion_exclusion`, `eligibility` | counts + per-record decisions + duplicates |
| `evidence`, `evidence_matrix`, `evidence_table`, `sources`, `references`, `records` | evidence matrix rows |
| `extraction`, `extraction_table`, `extracted_data`, `comparison_fields` | extraction table |
| `quality`, `quality_assessment`, `quality_appraisal`, `risk_of_bias`, `rob` | quality appraisal |
| `synthesis`, `findings`, `key_findings`, `integrated_findings` | claims + conflicts + heterogeneity |
| `conflicts`, `conflicting_evidence`, `disagreement` | conflict records |
| `conflict_matrix`, `direction_matrix` | outcome-group × record direction matrix with evidence locators |
| `research_gaps`, `gaps`, `open_questions` | gap claims |
| `claims`, `assertions` | all claims |
| `proposal`, `recommendations`, `next_steps`, `future_work`, `bounded_proposal` | bounded, explicitly untested proposals from extraction gaps/conflicts (or a bounded fallback) with explicit constraints and case constraints; array form returns the proposal list |
| `constraints`, `boundary_conditions`, `proposal_constraints` | array form: flattened proposal+case+uncertainty constraints; object form: `{proposal_constraints, case_constraints, uncertainty_limitations}` |
| `uncertainty`, `limitations`, `caveats` | uncertainty object (array form returns the limitations list) |
| `case_requirements`, `requirements_checklist`, `compliance_checklist` | analyst-supplied case requirement compliance list, or a derived generic checklist |
| `change_log`, `changes`, `modification_log`, `audit_trail` | `change_log` object (criteria version, overrides, dual review, overlay audit) |
| `coverage`, `scope`, `corpus_summary` | corpus scope |
| `refusals`, `refused`, `unsupported` | refusal list |
| `run_manifest`, `manifest`, `provenance`, `audit` | run manifest |

## Type coercion

`string` → the value itself, or compact JSON for structured values; `array` →
wrapped; `object` → nested schema adapted property by property; `number` →
parsed or null; `boolean` → truthiness. Declared `enum`s are satisfied with the
nearest honest member (`complete→ok`, `partial→incomplete`); if nothing fits,
`_enum_violations` records it and the mapped value is emitted anyway — the audit
shows what happened instead of the run being withheld.

## Decision basis and version fields

The screening rows in contract output (and `screening_log.json`) carry:
`basis = {"field": ..., "offending_value": ..., "limit": ...}` on each final
decision and each criterion cell; `criteria_version` is recorded in
`protocol.eligibility` and `run_manifest`. Quality domains/overall and synthesis
claims carry their own attributed `basis`. `search_protocol` includes the
executable query, database list, execution date, limits and concept blocks.
`uncertainty` includes `unresolved_records`, `not_reported_fields`,
`heterogeneity` and `limitations`; `refusals` lists boundary notices with
`blocks_delivery: false` and their basis.

## Audit trail

`contract_mapping.json` contains: `_contract_pointer`, `_contract_form`,
`_contract_fields`, `_required`, `_case_id_pointer`, per-field notes,
`_unmapped_required` and `_enum_violations` when applicable, plus
`_audit_advisories` with the human-readable version of those findings. The
findings are also repeated in `status.reasons` and `uncertainty.limitations`;
they do not downgrade the delivered result.
`substantive_result.json` is the unmapped source of truth used to re-map if the
contract was misread.

`change_log.json` records the criteria version/digest, applied screening
overrides, dual-review records, analyst overlay audit and proposal count. When an
overlay was supplied, `analysis_audit.json` lists accepted counts and every
rejected entry with its reason. An accepted `extra_fields` entry may fill an
unmapped/empty declared field or add an undeclared field only when the contract
does not set `additionalProperties: false`; those keys are listed in
`contract_mapping._extra_fields`.
