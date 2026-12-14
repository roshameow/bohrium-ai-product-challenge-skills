# Synthetic cleaning case (demonstration)

> **Fully synthetic.** This directory is a fixture for exercising the Skill. It
> is not a real study, not a graded case, and not a prepared answer. It should
> never be presented as an official case result.

## What it exercises

- `data/station_nutrients.csv` carries a UTF-8 BOM, CRLF line endings, a
  mojibake unit (`Âµg/mL`), an empty cell, `ND`, `<0.01`, `-999`, `>50`,
  `1.2E2`, a comma decimal (`"14,5"`) and two near-duplicate rows (same
  `sample_id`, different `station` case / duplicate content).
- `records` is a second, embedded table with an all-blank `value` column and a
  `%` value.
- `case.json` declares a dictionary, per-metric `unit_rules`, per-metric
  `qc_rules`, an explicit `cleaning_workorder` and an `output_contract`.

## Run it

```bash
python3 ../../scripts/clean.py inspect  --input .
python3 ../../scripts/clean.py prepare  --input . --work /tmp/sc-work --output /tmp/sc-out
python3 ../../scripts/clean.py validate --input . --work /tmp/sc-work --output /tmp/sc-out
```

## Expected observable behaviour

| Token in input | Result |
|---|---|
| BOM / CRLF / mojibake | repaired; recorded in `discovery.json` / log |
| `12.5` | `number` 12.5 |
| `ND` (nitrate) | `not_detected` → `null` + flag |
| `<0.01` (phosphate) | `below_lod` → `null` + flag |
| `-999` (nitrate) | `invalid_sentinel` → `null` + flag, **not** a real -999 |
| `>50` (nitrate) | `over_range` → `null` + flag |
| `1.2E2` (turbidity) | `number` 120.0 |
| `10.2 Âµg/mL` | 10.2 with a `µg/mL → mg/L` conversion record |
| `06/01/2023` | parsed with `day_month_order_ambiguous` + an issue |
| `2000.0` turbidity (QC max 1000) | flagged `qc_out_of_range:above_max`, retained |
| duplicate `S-001` / `S-003` | one kept, one in `cleaned_full.json`, group reported |
| `not detected` in the text `remark` column | kept as text (not censored) |

`status` is `complete` with one disclosed caveat: the ambiguous date is recorded
in `issues` as `AMBIGUOUS_DAY_MONTH_ORDER` (`kind = disclosure`) together with the
reading that was applied — what a reviewer needs, without reducing the
completeness of the deliverable.
