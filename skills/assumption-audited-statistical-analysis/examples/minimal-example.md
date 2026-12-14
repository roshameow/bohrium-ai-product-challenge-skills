# Minimal example (synthetic, illustrative)

This is a **synthetic** two-group example whose illustrative output is marked as
such. It shows the whole interface in four commands.

## 1. The input

`data.csv` (two groups, one missing value):

```
value,arm
1.9,control
2.1,control
2.0,control
4.9,treatment
5.1,treatment
5.0,treatment
,treatment
```

`case.json`:

```json
{"case_id": "demo-001",
 "output_contract": {"required": ["analysis_result", "exceptions"],
                     "properties": {"analysis_result": {"type": "object"},
                                    "exceptions": {"type": "object"}}}}
```

## 2. Author `spec.json`

```json
{
  "case_id": "demo-001",
  "dataset": {"path": "data.csv"},
  "units": {"value": "mg"},
  "cleaning": {
    "missing": {"policy": "complete_case", "columns": ["value", "arm"],
                "rationale": "the task forbids imputation"},
    "duplicates": {"policy": "keep", "key_columns": null,
                   "rationale": "no record key is declared"}
  },
  "comparisons": [
    {"id": "c1", "design": "independent", "outcome": "value", "group": "arm",
     "levels": ["control", "treatment"], "unit": "mg",
     "test_candidates": ["student_t", "welch_t", "mann_whitney"],
     "practical_threshold": {"effect_size": "cohens_d", "min_meaningful": 1.0,
                             "rationale": "declared in this illustration"}}
  ],
  "multiplicity": {"families": {"all": {"method": "holm"}}}
}
```

## 3. Run

```bash
python3 scripts/stats.py inspect  --input demo --out /tmp/inspect.json
python3 scripts/stats.py prepare  --input demo --work /tmp/work --output /tmp/out
cp spec.json /tmp/work/spec.json
python3 scripts/stats.py analyze  --input demo --work /tmp/work --output /tmp/out
python3 scripts/stats.py validate --input demo --work /tmp/work --output /tmp/out \
                                  --check-determinism --output-second /tmp/rerun
```

## 4. Illustrative output (synthetic, not a formal answer)

`REPORT.md` (excerpt):

```
### `c1` (independent)
- selected test: mann_whitney
  - `student_t` -> rejected: normality could not be tested
  - `welch_t` -> rejected: normality could not be tested
  - `mann_whitney` -> applicable
- statistic=0, p=0.1 (alpha=0.05)
- effect rank_biserial_cliff_delta = -1.0, 95% CI [-1.0, -1.0]
  (rank-biserial / Cliff's delta; percentile bootstrap interval)
- interpretation: The p value is 0.1 against alpha=0.05. There is insufficient
  evidence of a difference; this is not evidence that there is no difference.
```

`result.json` keeps `case_id` `demo-001` and the declared fields
`analysis_result` and `exceptions`, and adds the cleaning ledger, the field
dictionary, the effect sizes, intervals, the multiplicity family, the figure plan
and the reproducibility record used to recompute the numbers.  The run also
writes `cleaned_data.csv` (the analysis rows, hash recorded in
`cleaning.clean_table`) and `figures/fig_c1.svg` (the rendered box-strip of the
two groups); `REPORT.md` names both.

Inside `analysis_result` the same run records `input` (`data.csv`, its sha256,
7 rows x 2 columns) and `sources[0]` pointing at `/comparisons/0` with the
columns `value`, `arm`, the dataset hash, the 6 analysed rows and where the p
value and the effect size are recorded.  `exceptions` states the anomaly counts
explicitly instead of leaving them implied: `missing_values.n_missing_cells: 1`
(column `value`, `rows_removed: 1`), `duplicates.n_duplicate_rows: 0`,
`outliers.n_flagged: 0`, `unexplained: []` and
`needs_human_confirmation: []` with `manual_review_required: false` — this
fixture declares the unit `mg`, so nothing is left for a person to settle.  Had
the unit been missing, the same list would name the column and ask for the unit
rather than inventing one.

The numbers above are illustrative only; run the commands on your own data to get
real values.
