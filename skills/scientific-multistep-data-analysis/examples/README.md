# Synthetic example (interface demonstration only)

All files here are **synthetic** and exist only to show the call interface and
artifact shape. They are not official case data and the numbers below are not
answers for any fixed platform case.

## Files

- `input.csv` — 49-row synthetic table with `id`, `arm`, `x_measure`,
  `response`, `covariate`; contains one duplicate row, one `NA`, one non-numeric
  value, and one extreme covariate value.
- `dictionary.json` — field descriptions, units and roles.
- `task.md` — example analysis request.
- `run_example.py` — runs the skill against these files in a temporary
  directory (or a directory passed as argument) and prints a summary.

## Run

```bash
python3 examples/run_example.py
# or keep artifacts for inspection:
python3 examples/run_example.py /tmp/sdal_example
python3 /tmp/sdal_example/reproduce.py --check
python3 /tmp/sdal_example/reproduce.py --rerun
```

CLI equivalent:

```bash
python3 scripts/run_analysis.py \
  --input examples/input.csv \
  --task examples/task.md \
  --dictionary examples/dictionary.json \
  --out /tmp/sdal_example \
  --timestamp 2026-01-01T00:00:00Z
```

## Illustrative output (synthetic example, not a formal case result)

The runner prints a summary extracted from `result.json`:

```json
{
  "status": "ok",
  "case_id": "task",
  "shape": {
    "raw_rows": 49,
    "raw_columns": 5,
    "cleaned_rows": 48,
    "complete_case_analysis_rows": 46,
    "analysis_columns": ["arm", "x_measure", "response", "covariate"],
    "excluded_identifier_columns": ["id"]
  },
  "selected_columns": {"group": "arm", "target": "response"},
  "cleaning_rules": [
    {"id": "R1", "rows_before": 49, "rows_after": 49, "changed_rows": 0},
    {"id": "R2", "rows_before": 49, "rows_after": 48, "changed_rows": 1},
    {"id": "R3", "rows_before": 48, "rows_after": 48, "changed_rows": 1},
    {"id": "R4", "rows_before": 48, "rows_after": 48, "changed_rows": 0},
    {"id": "R5", "rows_before": 48, "rows_after": 48, "changed_rows": 0}
  ],
  "figures": [
    "figures/missingness.svg",
    "figures/numeric_distributions.svg",
    "figures/group_counts_arm.svg",
    "figures/group_box_response.svg",
    "figures/group_box_x_measure.svg",
    "figures/group_box_covariate.svg",
    "figures/correlation_heatmap.svg",
    "figures/correlation_scatter.svg",
    "figures/regression_diagnostics.svg"
  ],
  "checks_all_pass": true,
  "out_dir": "<temporary directory>"
}
```

Generated artifacts in `out_dir`: `result.json` (all statistics, rules,
sources, uncertainties, anomalies, figure metadata, checks), `report.md`
(number-consistent Chinese report), `cleaned_data.csv`, `reproduce.py`, and
`figures/*.svg`. Exact numeric values depend on the synthetic data in
`input.csv` and are intentionally not reproduced here as a static answer key;
run the command to inspect them.
