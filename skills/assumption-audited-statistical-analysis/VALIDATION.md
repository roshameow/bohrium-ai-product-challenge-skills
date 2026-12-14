# Validation

## What is tested

| Suite | Command | Result |
|---|---|---|
| Behaviour suite | `python3 tests/run_tests.py` | **312 / 312** checks pass, `self_test: PASS` |
| Case-shape matrix | `python3 tests/case_shape_matrix.py` | **29 / 29** shapes, 54 checks pass |
| Package audit | `python3 tests/validate_package.py` | `package_valid: PASS` |

## Reference agreement

The statistical routines are compared with an independent reference
implementation (SciPy 1.11 / statsmodels) on fixed data. The central
distributions agree to ~1e-9; the hypothesis tests and multiplicity procedures
agree to machine precision (~1e-14). Pinned values asserted in `run_tests.py`:

| Quantity | Agreement |
|---|---|
| `norm_cdf`, `norm_ppf`, `t_cdf/ppf`, `f_cdf/ppf`, `chi2_cdf/ppf`, `betai`, `gammainc_p` | ≤ 1e-9 |
| Shapiro-Wilk W and p (n = 3…5000, AS R94) | ≤ 1e-5 |
| D'Agostino-Pearson K², Jarque-Bera | ≤ 1e-8 |
| Student / Welch t (statistic, df, p) | ≤ 1e-12 |
| Paired t, one-sample t | ≤ 1e-12 |
| One-way ANOVA, Kruskal-Wallis, Levene, Bartlett | ≤ 1e-12 |
| Mann-Whitney U (exact and normal), Wilcoxon signed-rank | exact matches |
| Pearson r, Spearman rho, Kendall tau-b (tau) | ≤ 1e-9 |
| Chi-square, Fisher exact 2×2 | ≤ 1e-9 |
| Holm, Bonferroni, Benjamini-Hochberg adjusted p values | ≤ 1e-9 (vs statsmodels) |
| Non-central t / chi-square / F CDFs and intervals | ≤ 1e-9 / ≤ 1e-4 |
| Cohen's d, Glass's delta | ≤ 1e-9 |

Known, documented differences:

- **Kendall tau-b p value** uses a first-order normal approximation; a reference
  implementation adds a second-order tie correction, so the p values can differ
  in the third decimal for small, tie-containing samples. The tau value itself
  matches.
- **Mann-Whitney / Wilcoxon p values** fall back to a tie-corrected normal
  approximation when the exact null distribution is large; the exact value is
  also reported whenever it is computed.

## What is exercised end to end

- CSV, TSV, JSON, JSONL input and SQLite tables and read-only queries.
- Delimited exports with `#` provenance banners / inline operator notes: the banner
  is not read as the header, a note is not counted as an observation, and every
  skipped line is reported in `dataset.comment_lines` and
  `exceptions.source_notes`.
- Complete-case missing handling, duplicate detection/removal, IQR/median-MAD/
  z-score outlier flagging with winsorise and remove policies.
- String-encoded numbers with units and unit-conflict detection; comma grouping is
  validated (`1,234.5` parsed, `3,1` reported instead of coerced to 31); a
  numeric suffix is never read as a unit, and an outlier rule on a `"25.27 MPa"`
  column measures the numbers instead of silently finding none.
- Test selection: Student t, Welch t, Mann-Whitney, paired t, one-sample t,
  one-way ANOVA, Kruskal-Wallis, Pearson, Spearman, chi-square, Fisher exact,
  exact binomial.
- Refusals: zero-variance group, too few observations, unknown column, missing
  dataset, empty table, no applicable candidate.
- Contract adaptation: schema objects, rubric-style lists of field names or
  objects, required fields, the documented default shape, and a contract object
  that maps to no evidence (analysis kept, every declared field present, `partial`
  with a recorded reason).
- Byte-identical determinism on re-run, and `validate --check-determinism`.
- Declared deliverables (added in this build): the cleaned table artifact and its
  hash, one rendered SVG per planned chart with its render record, an interval on
  every effect size (one-sample d, Kruskal-Wallis epsilon-squared), a per-pair
  post hoc effect size with an interval, and `analysis_result.input` /
  `.sources` / `.uncertainty` / `.exceptions` / `.needs_human_confirmation`.
- The anomaly ledger by class: missing cells and their columns, flagged outliers
  with the rule and the policy, duplicate counts and rows removed, an unreadable
  source as `failed_query`, an undecidable unit conflict as `unexplained`, and a
  non-empty `needs_human_confirmation` with an action per item.
- Unit parsing: `42.27311808441355` stays one number with no unit, `25.27 MPa`
  splits, `10 m2` keeps its digit, a plain numeric column reports no unit
  conflict and a real mixed-unit column still does.

## What remains unverified

- The three official organizer cases were not available at build time, so no
  claim is made about their exact shapes; the case-shape matrix is the substitute.
- The bundled example is **synthetic and labelled as such**; its numbers are not
  a formal answer and must not be presented as one.
- The platform's base-Agent comparison, model, runtime and any score are produced
  by the platform and are not claimed here.
- Figures are deterministic SVG for the six supported layouts (box-strip,
  scatter, histogram, grouped bar, paired slope, proportion bar).  A planned
  chart whose data are not plottable is reported `rendered: false` with the
  reason instead of shipping an empty SVG; nothing is drawn for a design that
  has no declared chart.
- The cleaned-table artifact, the figure render record, the anomaly ledger and
  the input/sources/confirmation blocks are new content in this build.  The
  statistical values are unchanged from the previous build (the equivalence
  check in `evidence/equivalence` proves every pre-existing leaf value is
  identical).  The one intentional value correction is the unit label: the
  previous build read the last digit of a long decimal as a unit, which reported
  a fabricated `unit_conflict` and could label a column with a digit; that is
  fixed and pinned by the same equivalence check (allowed class only).
