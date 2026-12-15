# Output contract and authoring schema

The case's own `output_contract` always has precedence. This document describes
the Skill's artifacts and the optional authoring file.

## 1. `/app/output/result.json`

Contains the exact `case_id` and **every declared contract field**. Extra keys
are never added. Fields the case does not declare are not present, even if the
Skill produced the corresponding artifact (which lives beside `result.json`).

Standard artifacts (always written, regardless of contract):

| File | Meaning |
|---|---|
| `result.json` | contract-adapted result |
| `cleaned_table.json` | the analysis-ready rows (duplicates/excluded removed) |
| `field_report.json` | per-field present/missing/censored/out-of-range/converted counts |
| `cleaning_log.json` | one entry per cleaning operation with rule + rationale |
| `duplicates.json` | duplicate groups, keeper, conflicting fields |
| `unit_conversions.json` | each conversion with original value, factor, rule source |
| `qc_report.json` | QC flags with bound, violation and action |
| `issues.json` | disclosures, policy conflicts and gaps, each with `kind` |
| `contract_mapping.json` | per-field route/type/presence receipt |
| `evidence/inventory.json` | tables, columns, storage faults, issue count |
| `evidence/raw_snapshot.json` | the untouched source rows |
| `evidence/cleaned_full.json` | all cleaned rows incl. dropped duplicates |
| `evidence/validation.json` | written by `validate` |
| `REPORT.md` | human-readable summary |
| `MANIFEST.json` | SHA-256 of every emitted artifact |

### Row shape

```json
{
  "_table": "station_nutrients", "_row_id": "...:R0001",
  "_source": "data/station_nutrients.csv", "_source_row": 1,
  "_included": true,
  "sample_id": "S-003",
  "date": "2023-01-06",
  "nitrate_mgL": 10.2,
  "_flags": {"phosphate_mgL": ["missing_blank", "missing_value_retained"]},
  "_units": {"nitrate_mgL": "μg/mL"},
  "_provenance": {"nitrate_mgL": {"converted_from": 10.2, "from_unit": "μg/mL",
                                  "to_unit": "mg/L", "factor": 1.0, "exact": true,
                                  "rule_source": "case_unit_rule"}}
}
```

`_`-prefixed keys are machine metadata; the unprefixed keys are the cleaned
typed values.

### Cleaning-log entry

```json
{"op": "unit_convert", "row_id": "...:R0003", "field": "nitrate_mgL",
 "raw": "10.2 Âµg/mL", "result": 10.2, "rule": "case_unit_rule",
 "rationale": "canonical unit mg/L declared for metric nitrate"}
```

Operation vocabulary: `unit_convert`, `unit_conversion_refused`, `flag_missing`,
`flag_invalid_sentinel`, `flag_censored`, `flag_unparseable`,
`flag_out_of_range`, `cap_outlier`, `exclude_outlier`, `deduplicate_group`,
`duplicate_key_absent`, `note_invalid_token`.

### Field-report entry

```json
{"n_rows": 8, "n_present": 7, "n_missing": 0, "n_invalid_sentinel": 1,
 "n_not_detected": 1, "n_censored_below_above": 1, "n_unparseable": 0,
 "n_out_of_range": 0, "n_unit_converted": 2, "missing_rate": 0.0}
```

## 2. `/app/work/cleaning/decisions.json` (optional authoring input)

```json
{
  "missing_policy": "mark_only",
  "outlier_policy": "keep",
  "duplicate_keep": "first_occurrence",
  "unit_targets": {"nitrate_mgL": "mg/L"}
}
```

Only edit values justifiable from the dictionary/workorder. `missing_policy` of
`imputation_requested` is recorded as `IMPUTATION_NOT_PERFORMED` and the
`mark_only` alternative is applied — never a licence to impute. The file is
created with the resolved defaults by `prepare`; `finalize` re-runs with the
author's values and records each change under `policy.evidence`.

## 3. Status semantics (pruned model)

Only a genuine gap in the declared contract reduces completeness; a caveat that
was detected, applied and recorded is a *disclosure*.

- `complete` — every declared contract field carries content derived from the
  supplied materials. Caveats (ambiguity, unparseable cell, missing dictionary,
  absent `unit_rules`, refused/impossible conversion, unhonourable workorder
  directive) are listed in `issues` with `kind = disclosure|policy_conflict`.
- `partial` — a declared field is `null` because its value cannot be derived at
  all (`UNMAPPED_REQUIRED_FIELD`, `kind = gap`), or a readable case had no
  locatable table (`NO_TABLES`).
- `failed` — no readable case input; the contract is emitted empty.

Every issue carries `kind` and `status_reason` in the run record explains the
outcome in one sentence (`REPORT.md`, `evidence/inventory.json`).

## 4. Contract routing

A contract field name is resolved to a semantic route (ordered, specific-first:
`case_id`, `cleaning_log`, `field_report`, `cleaned_table`, `duplicates`,
`unit_conversions`, `qc_report`, `issues`, `provenance`, `status`, `notes`,
`refusals`/`gaps`). `notes` yields a factual narrative built from the computed
counts. A name with no route still gets content when its declared type allows
one (`string` → the narrative, `array` → `[]`, `object` → `{}`) and is flagged
`BEST_EFFORT_FIELD`; only an underivable `number`/`integer`/`boolean` stays
`null`. A structured payload under a declared `string` key is serialised to
faithful JSON text rather than dropped. `contract_mapping.json` records route,
declared type, presence, `best_effort` and `type_ok` for every field.
