# Assumption checks and normality

## Normality

- **Shapiro-Wilk** (algorithm AS R94, Royston 1995) for 3 <= n <= 5000. API:
  `shapiro_wilk(values)`.
- **D'Agostino-Pearson K^2** for n >= 8 (skewness + kurtosis omnibus).
- **Jarque-Bera** for n >= 20.

The default order is Shapiro-Wilk, then D'Agostino-Pearson, then Jarque-Bera. The
verdict is one of:

- `no_evidence_against_normality` (p >= alpha) — explicitly **not** "the data are
  normal";
- `normality_violated` (p < alpha);
- `not_testable` (n too small, zero variance, or all values identical).

Small samples carry a caveat: a normality test with n < 15 has low power, so a
non-significant result does not by itself license a parametric test; the engine
only allows the parametric route for such samples when both groups are
individually supported **and** variances are homogeneous.

## Variance homogeneity

- **Levene / Brown-Forsythe** (absolute deviations from the median) is the
  default; it is robust to non-normality.
- **Bartlett** is also computed and reported; it is more powerful but assumes
  normality.
- The variance ratio (max / min) is reported alongside.

`student_t` and `one_way_anova` require Levene p >= alpha (or too few groups to
test). When homogeneity fails, the selection moves to `welch_t` (independent) or
to the non-parametric route.

## Other properties measured before selection

- group sizes;
- zero variance per group (skips all parametric candidates);
- number of distinct values (a constant outcome cannot be compared);
- pairing completeness;
- expected cell counts for categorical tables.

Every measured property is written to `assumption_checks` in `result.json` and to
`analysis_log.json`.
