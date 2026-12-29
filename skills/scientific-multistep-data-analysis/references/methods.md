# Methods, assumptions and boundaries

All computations are implemented in `scripts/sda_stats.py` using only the Python
standard library. Reference values for distributions and hand-calculated
statistics are asserted in `tests/test_skill.py`.

## 1. Column roles and field alignment

Each column is assigned a role before cleaning:

| Role | Rule | Used by |
|---|---|---|
| `identifier` | Header matches id/index/no/编号/序号 or sequential unique integers with id-like name | Excluded from correlations, tests, figs; retained in cleaned CSV |
| `numeric` | ≥95% of non-missing values parse as finite float (unless explicit role says otherwise) | Descriptives, correlations, group tests, regression |
| `categorical` | Dictionary/config role, or string/low-cardinality coded column with name hints (`class`, `species`, `group`, `类别`, …), or repeated low-cardinality values | Group comparisons, chi-square, k-NN target |
| `constant` | All non-missing values equal (single distinct value) | Reported but excluded from tests/correlation |
| `datetime` / `text` | ISO-like date pattern / free text fallback | Profiled only |

- Raw header names are preserved (trimmed) in outputs. Duplicate headers are
  renamed `name__2` and logged; they are never merged.
- A supplied dictionary can override roles and add `description`, `unit`,
  `aliases`. Matching is exact first, then canonical/alphanumeric-normalized
  aliases. Unmatched dictionary entries and unmatched data columns are listed in
  `datasets[].dictionary_mapping`.
- When a task text mentions a column, the evidence is recorded
  (`task_mention`, `task_phrase`, `bilingual_concept_match`). Inferred group or
  target columns are disclosed in `uncertainties` and should be confirmed when
  the task text is ambiguous.

## 2. Cleaning rules (R1–R5)

1. **R1 Missing-token normalization**: trim strings; map `""`, `NA`, `N/A`,
   `NaN`, `null`, `none`, `-`, `--`, `?`, `.`, `missing`, `unknown`, `无`, `缺失`,
   `空`, `未知` to null. Cells changed are counted.
2. **R2 Exact duplicates**: remove rows whose full cleaned tuple equals an
   earlier row; keep first. Row numbers (1-based with header as row 1) are
   recorded. Disable with `--no-dedupe`. Duplicate rows that differ in one
   column are not removed.
3. **R3 Numeric coercion**: parse numeric-role cells with strict float parsing
   (commas allowed, trailing `%` stripped as a marker only; magnitude is not
   divided by 100). Non-missing unparseable values become null; per-column
   counts and up to 8 examples are recorded.
4. **R4 Outlier flags**: for each numeric column, flag a value if it lies
   outside `[Q1 - 1.5*IQR, Q3 + 1.5*IQR]` OR has modified z-score
   `0.6745*|x - median|/MAD > 3.5` (when MAD > 0). Requires n≥4. Default
   `outlier_policy=flag` keeps rows and writes sensitivity descriptives
   excluding flagged values; `remove` drops every row flagged in any numeric
   column and logs before/after counts.
5. **R5 Missing policy**: default `preserve_flag` leaves missing cells and each
   analysis uses available complete observations and reports its `n`. Optional:
   `median`/`mean`/`mode` (or `impute_*` prefix) fills missing cells with
   recorded counts; `drop_rows` drops rows with any missing cell. Filling is
   never implicit.

Row accounting invariant for default/flag/median policies:
`raw_rows - duplicates_removed [- outlier_rows if remove] = cleaned_rows`.
`checks` verifies this and the cleaned CSV row count.

## 3. Descriptive statistics

- Mean, sample standard deviation (n−1), standard error, median, Q1/Q3 (linear
  interpolation, R type 7), IQR, min, max, coefficient of variation, skewness
  and excess kurtosis (standardized population moments m3/m2^1.5 and
  m4/m2^2 − 3 with divisor n, consistent with the Jarque-Bera test),
  t-based 95% CI for the mean (df = n−1), IQR/MAD outlier counts.
- Categorical frequencies, proportions, number of categories and mode.

## 4. Group comparisons and assumption checks

- **Jarque-Bera normality** per group (requires n≥8): JB =
  n/6·(S² + K²/4) with S skewness and K excess kurtosis, p from chi-square(2).
- **Brown-Forsythe Levene**: ANOVA on absolute deviations from group medians.
- **Two groups**:
  - Student pooled-variance t-test when normality is not rejected, each group
    n≥8, and Levene p≥0.05.
  - Welch t-test when variances differ (Levene p<0.05) but normality is not
    rejected.
  - Mann-Whitney U as primary when normality is rejected or any group n<8;
    parametric tests remain reported. U uses exact null distribution for
    n1·n2≤400 without ties, otherwise normal approximation with tie and
    continuity correction.
  - Effect sizes: Cohen's d (pooled sd), Hedges g, rank-biserial correlation.
- **More than two groups**:
  - one-way ANOVA when assumptions pass; Welch ANOVA when Levene rejects
    homogeneity; Kruskal-Wallis primary when normality rejected or min n<8.
  - Effect sizes: eta², omega² (ANOVA), epsilon² (Kruskal-Wallis).
  - All pairwise comparisons report both Welch t and Mann-Whitney U, selected
    consistently with the normality rule, with Holm-Bonferroni adjusted p
    within each numeric variable's pairwise family.
- **Multiple testing**: primary test p-values across numeric variables are
  Holm-adjusted across variables (`p_holm_across_variables`); pairwise tests are
  Holm-adjusted within each variable. Categorical chi-square pairs get Holm
  adjustment. Alpha = 0.05; unadjusted and adjusted values are both reported.
- Chi-square independence uses expected counts and reports a warning when any
  expected count <5; Cramér's V is reported with the test.

## 5. Correlation

- Pairwise-complete observations for each pair; requires n≥3 and non-constant
  variables.
- Pearson r with t-test p-value (df = n−2); Spearman rho on average ranks with
  t approximation. Holm-Bonferroni across all Pearson pair p-values.
- Correlation is association, not causation; Pearson is sensitive to outliers
  and non-linearity. Both coefficients and n are reported.

## 6. OLS regression

- Predictors: non-constant numeric columns excluding target, group column when
  treated categorically, and identifiers. Listwise deletion across target and
  predictors; `n_excluded_missing` recorded.
- Solved through centered/scaled normal equations (Gaussian elimination with
  partial pivoting); coefficients transformed back to original units. Requires
  n > predictors + 1 and n≥4; singular design or all-constant predictors yield
  `status: skipped` with reason.
- Reports coefficients, SE, t, p, 95% CI, standardized coefficients, VIF from
  the inverse predictor correlation matrix, model F, R², adjusted R², RMSE,
  MAE, residual mean/sd/skew/kurtosis/Jarque-Bera, IQR residual outlier count.
- Deterministic 80/20 shuffled holdout (seed 20261202) is reported when n≥30 as
  an illustrative single-split check, not a validated generalization estimate.
- Assumptions (linearity, independence, homoscedasticity, no severe
  collinearity) are diagnosed but not auto-corrected. VIF>10 raises a warning
  and uncertainty.

## 7. Optional classification baseline

When a categorical target/group is identified and the task/config requests
classification (`分类|classification|classify|判别` or `--classify`), a k-NN
baseline (default k=5, z-scored numeric features fit on training rows only,
Euclidean distance, deterministic tie-break) is run on one deterministic 80/20
split. Accuracy, macro-F1, per-class precision/recall/F1 and confusion matrix
are reported with an explicit illustrative-baseline caveat. This is not a
tuned model and not a benchmark score.

## 8. Visualization rules

| Data/intent | Chart | Rationale |
|---|---|---|
| Missing cells >0 | Bar chart of missing counts by column | Missingness is count data by category; zeros remain visible |
| Numeric columns | Small-multiple histograms (≤6 panels) | Shape/skew/multi-modality before parametric tests |
| Group column | Bar chart of group sizes | Shows imbalance directly |
| Group comparison | Box (Q1–Q3 + median) + 1.5×IQR whiskers + every point, up to 3 numeric columns with smallest primary p | Preserves distribution, spread, n and outliers; avoids bar-only mean hiding variance |
| ≥2 numeric variables | Correlation heatmap (≤12 variables by max |r|) | Pairwise association matrix; sign/magnitude via color + numeric labels |
| Strongest pair | Scatter + OLS line | Checks linearity and outlier leverage behind r |
| Regression ok | Observed-vs-predicted + residual-vs-predicted | Calibration and systematic error check |

Every SVG embeds `<title>`, `<desc>` and `<metadata>` JSON with values, n, and
ranges. If variables are capped, the omitted list and rule are recorded.

## 9. Failure taxonomy

| Condition | Behaviour |
|---|---|
| Missing path / empty file / header-only / broken JSON | Anomaly with severity; skipped with source status; `partial` if others succeed, `failed` if none |
| Non-UTF-8 text | latin-1 fallback + warning |
| Ragged row / duplicate header | Pad/rename + warning; never silently drop data |
| SQL write / invalid query | Denied by read-only URI + authorizer; `sql_query_failed` + `partial` + safe fallback |
| All-missing, constant, single-row, n<2 groups | Undefined statistics return `null`; tests skipped with reason |
| Output contract unknown field | `null` + `contract_field_not_mapped` anomaly; known aliases mapped |

## 10. Out of scope

Causal inference, instrumental variables, propensity scores, survival analysis,
mixed/random-effects models, GEE, survey weights, multiple imputation,
time-series decomposition, causal discovery, deep learning, interactive HTML
dashboards, network access, file/DB mutation.

### Direction of rank comparisons

`group_order` fixes orientation. For independent samples A then B, the signed rank-biserial effect is `2*U_A/(n_A*n_B)-1`, equivalent to (wins minus losses) / all pairs, counting ties as neither. The reported two-sided test statistic remains `min(U_A, U_B)`. In the tie-adjusted normal approximation the continuity correction stops at the null center. Constant pooled ranks have no usable variance. Distinguish this from nonsignificance. `matrix_n` uses nonmissing per-column counts on the diagonal and pairwise complete counts off it.
