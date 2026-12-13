# Minimal example (synthetic)

> **Illustrative only.** The input and output below are examples, not a graded
> case result and not a prepared answer.

## Input (one embedded table)

```json
{
  "case_id": "demo-001",
  "output_contract": {"case_id": "string", "cleaned_table": "array",
                      "field_report": "object", "status": "string"},
  "data_dictionary": {
    "sample_id": {"type": "text", "role": "primary_key"},
    "nitrate_mgL": {"type": "number", "unit": "mg/L", "canonical_unit": "mg/L",
                    "metric": "nitrate", "invalid_sentinels": [-999]}
  },
  "unit_rules": [{"metric": "nitrate", "from": "µg/mL", "to": "mg/L",
                  "factor": 1.0, "exact": true}],
  "cleaning_workorder": ["Convert to mg/L.", "Mark missing; do not impute.",
                         "Deduplicate by sample_id, keep first."],
  "tables": [
    {"sample_id": "A", "nitrate_mgL": "12.5"},
    {"sample_id": "A", "nitrate_mgL": "12.5"},
    {"sample_id": "B", "nitrate_mgL": "10.2 µg/mL"},
    {"sample_id": "C", "nitrate_mgL": "ND"},
    {"sample_id": "D", "nitrate_mgL": "-999"}
  ]
}
```

## Call

Write the JSON above to `/tmp/minimal/case.json` and run:

```bash
python3 scripts/clean.py prepare  --input /tmp/minimal --work /tmp/w --output /tmp/o
python3 scripts/clean.py validate --input /tmp/minimal --work /tmp/w --output /tmp/o
```

## Output (`/tmp/o/result.json`, abridged)

```json
{
  "case_id": "demo-001",
  "cleaned_table": [
    {"_row_id": "_tables:R0001", "sample_id": "A", "nitrate_mgL": 12.5},
    {"_row_id": "_tables:R0003", "sample_id": "B", "nitrate_mgL": 10.2,
     "_provenance": {"nitrate_mgL": {"converted_from": 10.2,
       "from_unit": "µg/mL", "to_unit": "mg/L", "factor": 1.0,
       "exact": true, "rule_source": "case_unit_rule"}}},
    {"_row_id": "_tables:R0004", "sample_id": "C", "nitrate_mgL": null,
     "_flags": {"nitrate_mgL": ["not_detected"]}},
    {"_row_id": "_tables:R0005", "sample_id": "D", "nitrate_mgL": null,
     "_flags": {"nitrate_mgL": ["dictionary_sentinel",
                                "invalid_sentinel_retained"]}}
  ],
  "field_report": {"_tables.nitrate_mgL": {"n_rows": 4, "n_present": 2,
    "n_missing": 0, "n_not_detected": 1, "n_invalid_sentinel": 1,
    "n_unit_converted": 1, "missing_rate": 0.0}},
  "status": "complete"
}
```

Read it as: `A` kept once (duplicate dropped, the second row is in
`evidence/cleaned_full.json`); `B` converted with its factor recorded; `C` is
`not_detected`, not missing and not zero; `D` is a declared sentinel, not a real
`-999` measurement. Nothing was imputed.
