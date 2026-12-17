# Published thresholds (single source of truth)

Every threshold and constant the engine enforces is published here and lives in
`config/thresholds.json`. `scripts/interpret.py` reads the JSON, never a literal;
`validate` and `precheck` compare this table with the JSON and, on a mismatch,
report `grader_fault` (`failing_check: published_threshold_matches_config`)
instead of silently applying a different number.

| key | value | meaning |
|---|---|---|
| `digits.significant_figures` | 4 | significant figures used in every reported quantity |
| `digits.max_decimals` | 6 | hard cap on decimals in a rendered number |
| `digits.relative_change_digits` | 3 | significant figures for relative changes (percentages) |
| `anomaly.robust_z_threshold` | 3.5 | point/residual outlier: \|z\| above this is flagged (R11) |
| `anomaly.iqr_k_mild` | 1.5 | mild IQR fence factor (reported, never deletes) |
| `anomaly.iqr_k_extreme` | 3.0 | extreme IQR fence factor |
| `anomaly.missing_rate_max` | 0.2 | column missingness above this rate is an anomaly (R01) |
| `anomaly.duplicate_rows_max` | 0 | exact duplicate rows tolerated (R02) |
| `anomaly.saturation_repeat_min` | 3 | repetitions of the maximum value that count as a ceiling (R06) |
| `anomaly.saturation_repeat_frac` | 0.01 | same, as a fraction of the sweep length (R06) |
| `anomaly.saturation_tolerance_rel` | 1.0e-06 | relative tolerance for "equal to the maximum" |
| `anomaly.axis_reversal_frac_max` | 0.01 | fraction of reversed axis steps tolerated (R05) |
| `anomaly.cohort_z_threshold` | 3.5 | robust z of a sweep/cell against its cohort (R09) |
| `anomaly.group_gap_sigma` | 3.0 | level gap / within-cell sd above which a gap is separated from noise (R12) |
| `anomaly.unit_scale_jump` | 1000.0 | adjacent-row ratio that indicates a unit switch (R04) |
| `anomaly.cross_source_rel_tol` | 0.01 | relative disagreement tolerated between two sources (R14) |
| `anomaly.min_replicates` | 3 | minimum independent replicates per measured cell (R13) |
| `anomaly.zero_variance_tol` | 1.0e-12 | sd below which a response counts as constant (R03) |
| `anomaly.severity_major_z` | 5.0 | \|z\| from which a finding is reported `major` |
| `anomaly.severity_critical_z` | 8.0 | \|z\| from which a finding is reported `critical` |
| `anomaly.severity_group_gap_ratio_major` | 2.0 | gap/sd multiplier for a `major` level finding |
| `trend.smooth_window_min` | 3 | smallest smoothing window |
| `trend.smooth_window_max` | 21 | largest smoothing window |
| `trend.smooth_window_divisor` | 50 | window = max(min, min(max, n//divisor*2+1)), forced odd |
| `trend.head_frac` | 0.3 | baseline window fraction (first 30% of points, 2..10 points) |
| `trend.tail_frac` | 0.3 | endpoint window fraction (last 30% of points, 2..10 points) |
| `trend.plateau_slope_ratio` | 0.1 | plateau requires tail slope <= 0.10 x max\|slope\| |
| `trend.plateau_amplitude_frac` | 0.05 | and tail range <= 0.05 x amplitude |
| `trend.monotone_fraction_min` | 0.9 | monotone share required for a monotone verdict |
| `trend.r2_linear_min` | 0.9 | R^2 required to call a sweep linear |
| `trend.knee_min_points` | 5 | minimum points before a knee is reported |
| `trend.change_point_min_jump_sigma` | 3.0 | jump size (robust sigma) that marks a change point |
| `trend.min_points_for_trend` | 5 | minimum points before any trend statement is made |
| `causes.weight_support` | 1.0 | weight of the (capped) supporting-evidence term |
| `causes.support_cap` | 2.0 | the supporting term saturates at this value |
| `causes.weight_contradiction` | 1.5 | weight of contradicting evidence |
| `causes.weight_missing_requirement` | 0.6 | penalty per required evidence item that is absent |
| `causes.weight_specificity` | 1.0 | weight of the cause's own specificity |
| `causes.max_candidates` | 6 | maximum candidates in the ranked list |
| `causes.min_score` | 0.05 | plausibility below which a candidate is dropped |
| `recheck.min_steps_per_major` | 2 | steps built per major/critical finding where possible |
| `recheck.est_minutes_default` | 30 | default time estimate for a data/metadata re-check |
| `recheck.est_minutes_control` | 120 | default time estimate for a control measurement |
| `resources.max_rows_per_table` | 200000 | rows read per table before truncation is flagged |
| `resources.max_files` | 400 | files read per run before the budget is exhausted |
| `resources.max_columns` | 400 | columns carried per table |

## Reading rule

* A finding is only "anomalous" when it is **beyond** the published threshold; the
  threshold object inside every finding repeats the value, the comparator, the
  config path and the doc anchor, so a reader never has to infer what "abnormal" meant.
* Severity bands are deterministic: `|z| >= 8` critical, `>= 5` major, else minor;
  level findings use gap/sd >= 2 (major) and >= 4 (critical).
* Nothing in this table deletes, caps or imputes data. A flagged value stays in the
  table and in every summary.

## Number formatting rule

* Reported numbers carry at most `digits.significant_figures` significant figures.
* The measured resolution of a column (decimal places actually present in the raw
  tokens) is reported separately; a value is never printed with more precision than
  the source carries.
* Dimensionless metrics are reported with the explicit unit `fraction (0-1)`;
  a column with no declared unit is reported as `not declared` and listed in the
  cannot-determine block instead of being silently presented as a bare number.
