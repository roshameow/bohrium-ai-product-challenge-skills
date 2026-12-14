# Method

This Skill turns a supplied table and question into a checkable analysis. Every
decision is either measured from the data or declared by the case, and every
decision is written to `analysis_log.json`.

## 1. Data profiling

For each file the engine records the path, byte size and sha256, then profiles
each column: total and missing counts, distinct count, inferred kind
(`integer`, `number`, `number_with_unit`, `date`, `binary`, `text`, `empty`),
observed units, unit conflicts, and numeric extrema. Exact duplicate rows are
counted for the whole table. SQLite files additionally list their tables; a
declared `SELECT`/`WITH` query is run read-only and recorded verbatim.

Lines whose first cell is a `#` comment marker (a provenance banner, a units
note, an operator remark) are skipped before the header is detected and counted in
`dataset.comment_lines`; `#1`/`#42` are kept as record ids.

A value is missing when it is absent, empty, or one of the common sentinels
(`NA`, `N/A`, `NaN`, `null`, `none`, `missing`, `.`, `-`, `--`, `?`). A value
such as `12.5 mg` is parsed to the number 12.5 with unit `mg`; `1,234.5` is parsed with
its thousands separator (valid three-digit groups only). `3,1` — a decimal-comma
export — is **not** coerced to 31: it is left unparsed and reported through the
column profile and `exceptions.ambiguous_numeric`.

## 2. Cleaning ledger

Nothing is changed unless a policy is declared; the neutral default is
complete-case over the analysis columns.

| Issue | Default | Declared alternatives | Always recorded |
|---|---|---|---|
| Missing | complete-case over the analysis columns | `available_case`, `keep`, `drop_rows` | rows before/after, rows removed, per-column missingness |
| Duplicates | report only | `drop_exact`, `collapse` | key columns, duplicate count, rows removed |
| Outliers | flag only (`iqr`, k=1.5) | `mad`, `zscore`; `winsorize`, `remove` | bounds, flagged count, examples, rows changed, rationale |
| Units | parse from value/header/`spec.units` | — | units seen, conflict flag |

A column that is more than 50% missing **before** cleaning is reported as not
supporting inference without an explicit imputation policy — including when
complete-case would drop those rows. Missing values are never replaced by zero,
and no imputation is ever performed by default.

## 3. Assumption measurement and test selection

Each comparison declares an **ordered** list of candidate tests. The engine first
measures the properties, then takes the first candidate whose applicability
conditions all hold, and records the rejection reason for every candidate before
it.

Measured properties: group sizes; per-group normality by Shapiro-Wilk
(3 ≤ n ≤ 5000, algorithm AS R94) or D'Agostino-Pearson K² (n ≥ 8) or
Jarque-Bera (n ≥ 20); variance homogeneity by Levene/Brown-Forsythe and Bartlett;
variance ratio; zero variance; pairing; counts of distinct values; and expected
cell counts for contingency tables.

Applicability rules (defaults):

- **Independent two group**
  - `student_t`: two observations per group; no zero-variance group; normality
    supported for both groups (or both groups reach n = 30, the CLT route);
    Levene p ≥ α (homogeneous variances).
  - `welch_t`: as above without the homogeneity requirement.
  - `mann_whitney`: at least one observation per group and at least two distinct
    values overall.
- **Paired / one sample**: `paired_t`/`one_sample_t` need normal differences (or
  n ≥ 30); `wilcoxon_*` need at least one non-zero difference.
- **Multi group**: `one_way_anova` needs two observations per group, no
  zero-variance group, normality (or n = 30 per group) and homogeneous variances;
  `kruskal_wallis` needs at least three observations.
- **Association**: `pearson_r` needs normal variables (or the case chooses it
  explicitly); `spearman_rho`/`kendall_tau_b` need three pairs.
- **Categorical**: `chi_square` needs a minimum expected count ≥ 5 (a small 2×2
  falls back to `fishers_exact`, which is implemented for 2×2).

A non-significant normality test is reported as *no evidence against normality*;
it is never reported as evidence that the data are normal, and small samples carry
an explicit low-power caveat. If no declared candidate is applicable, the
comparison is refused and the reason is written.

## 4. Statistics and effect sizes

| Design | Statistics | Effect size (interval calibre) |
|---|---|---|
| Independent | Student t (pooled) or Welch t; Mann-Whitney U (exact ≤ 200 pairs, else tie-corrected normal) | Hedges' g (exact non-central t; Welch df flag), rank-biserial / Cliff's delta (seeded bootstrap), Hodges-Lehmann shift (seeded bootstrap) |
| Paired / one sample | paired t or Wilcoxon signed-rank | Cohen's dz (exact non-central t); one-sample standardised mean |
| Multi group | one-way ANOVA or Kruskal-Wallis | eta-squared (non-central F), omega-squared; rank epsilon-squared for Kruskal |
| Association | Pearson t-test, Spearman, Kendall tau-b | r / rho (Fisher z), tau-b |
| Categorical | chi-square, Fisher exact 2×2 | Cramér's V and Bergsma-corrected V (non-central chi-square); odds ratio (log-scale Wald) |
| Proportion | exact binomial | Wilson score interval |

All p values, statistics and intervals are computed from the standard library.
The distributions were checked against an independent reference implementation:
the central families agree to ~1e-9 and the tests to machine precision
(`VALIDATION.md`).

## 5. Multiplicity

Every comparison joins a declared `multiplicity_family`. The engine reports raw
and adjusted p values and the number of rejections at the family α. Supported
methods: `holm`, `bonferroni`, `hochberg`, `bh`, `by`, `none`. Post-hoc
multi-group pairs use pairwise Welch or Mann-Whitney with a Holm correction and
are explicitly labelled as *not* Tukey HSD.

## 6. Interpretation

The written verdict separates two questions:

1. **Is the result statistically detectable?** The (family-adjusted) p value is
   compared with α, and a non-significant result is stated as *insufficient
   evidence*, never as evidence of no difference.
2. **Is it practically meaningful?** When the case declares a
   `practical_threshold`, the 95% interval is compared with it:
   - interval entirely beyond the threshold → practically meaningful;
   - interval entirely within the threshold → smaller than what matters here
     (explicitly *not* a formal equivalence test);
   - interval spanning the threshold → undetermined at this sample size.

A threshold declared for one calibre of effect size is only applied to measured
effects of the same calibre (standardised mean difference, rank, ANOVA, associ-
ation, Cramér's V, odds, proportion); a mismatch is reported, never compared.
Observational comparisons add the caveat that no causal claim is made.

## 7. Refusal policy

The engine returns `refused` (or `partial`) instead of a fabricated number when:

- the dataset cannot be loaded, the declared column is absent, or a SQLite query
  is missing or fails;
- fewer than two observations are available for any test;
- a group has zero variance (or all paired differences are zero);
- normality cannot be tested and no candidate tolerates it;
- no declared candidate test is applicable;
- a declared analysis column is more than 50% missing.

Each refusal carries a human-readable reason in `exceptions.refusal_reasons` and
`status.reasons`.

## 8. Content artifacts

Every run writes the artifacts the task names, not only the numbers:

- **`cleaned_data.csv`** — the analysis-ready rows after the declared cleaning
  rules, in the declared column order, hashed in `cleaning.clean_table` and
  `reproducibility.clean_table_sha256`;
- **`figures/*.svg`** — one dependency-free SVG per planned chart, rendered by
  default (a bounded, deterministic, standard-library renderer).  The plan entry
  for each chart records `rendered`, the path, byte size, sha256 and the number
  of plotted observations; a chart whose data are not plottable is recorded
  `rendered: false` with its reason, never shipped as an empty placeholder.
  `--no-figures` skips only the SVG rendering;
- **`analysis_log.json`** — the ordered machine-readable step record, including
  the `figures` step;
- **`REPORT.md`** — the human-readable rendering, now carrying the cleaned-table
  hash, the per-pair post hoc table, the figure paths and the reproduction
  commands.

Effect intervals are complete: the one-sample standardised mean carries an exact
non-central-t interval and Kruskal-Wallis epsilon-squared carries a deterministic
seeded within-group bootstrap interval, so no estimate is reported as a bare
point value.  A multi-group omnibus comparison is followed by a Holm-corrected
pairwise table in which every pair carries its own effect size with a 95%
interval (Hedges' g for the parametric branch; rank-biserial/Cliff's delta for
the rank branch).

## 9. Identity, evidence location, anomalies and human confirmation

The task asks every case result to keep the input identity, the main result,
the evidence location, the run status and the uncertainty, and to cover
缺失/异常/失败查询/无法解释/人工确认 in the anomaly note.  `analysis_result` and
`exceptions` therefore carry them explicitly:

- `analysis_result.input` — 输入标识: requested and resolved path, sha256, bytes,
  rows, columns and load status (plus the table/query for a database source);
- `analysis_result.sources` — 来源定位: one entry per comparison with the
  `/comparisons/<i>` spec pointer it was declared at, the data columns that entry
  reads, the dataset hash, the analysed row count and where the p value and the
  effect size live;
- `analysis_result.uncertainty` — 不确定性: point estimate, 95% interval and calibre
  per comparison, plus the assumption checks behind it;
- `exceptions.missing_values` / `.outliers` / `.duplicates` — per-class counts and
  column names, zero included, so silence never reads as "nothing happened";
- `exceptions.failed_query` — present only when the source could not be read;
- `exceptions.unexplained` — facts the material cannot settle (a unit conflict, a
  comparison whose every candidate was rejected, an unreadable source);
- `exceptions.needs_human_confirmation` — 需要人工确认的环节: an undeclared unit on a
  continuous column, a test substitution forced by a failed assumption check,
  kept extreme values, a column above the missing ceiling, an undetermined
  practical importance, a spec/case_id disagreement, an unreadable source.  Each
  item carries `what`, `why`, `where` and the `action` a person must take, and
  `manual_review_required` is true when the list is non-empty.

These entries are *content*, not gates: they are computed from the same ledger,
profiles and comparisons the statistics already use, and adding one never changes
`status`, a p value or an interval.  That is pinned by
`tests/equivalence_vs_base.py`, which compares the whole `result.json` leaf by
leaf against the previous build.

A unit label is only taken from a suffix that contains a non-digit character:
`42.27311808441355` is one number, `25.27 MPa` and `10 m2` split.  Without that
rule the last digit of a long decimal became the unit, which fabricated a
`unit_conflict` in every purely numeric column and could hand a digit to a unit
label.  A genuine conflict is a fact about the input and is reported as
`unexplained` + `needs_human_confirmation` rather than resolved by guessing.

The same split is used by the cleaning rules: an outlier rule declared on a
column stored as `"25.27 MPa"` text now measures the numbers (and reports what it
flagged) instead of silently finding no numeric value at all.  The strict numeric
parse still runs first, so a value the ledger already accepted is used unchanged;
missing values are still missing and never become a number.

## 10. Determinism

The bootstrap uses a deterministic PRNG seeded by `spec.seed` (default
20261213), so the same input and spec produce byte-identical `result.json`,
`analysis_log.json` and `REPORT.md`. `validate --check-determinism` re-runs the
analysis to a second directory and compares the bytes.
