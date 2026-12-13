# Effect sizes and intervals

An estimate is always reported with a point value, a 95% interval, a calibre and a
direction convention.

| Effect | Design | Interval calibre |
|---|---|---|
| Hedges' g | independent two-group | exact non-central t (pooled); Welch df for the unequal-variance route |
| Glass's delta | independent two-group | difference standardised by the control SD |
| rank-biserial / Cliff's delta | independent (rank test) | deterministic seeded percentile bootstrap |
| Hodges-Lehmann shift | independent (rank test) | deterministic seeded percentile bootstrap |
| Cohen's dz | paired | exact non-central t |
| eta-squared | one-way ANOVA | non-central F, lambda/(lambda+N) |
| omega-squared | one-way ANOVA | point estimate |
| rank epsilon-squared | Kruskal-Wallis | H/(N-1) |
| Pearson r | association | Fisher z |
| Spearman rho | association | Fisher z on rho |
| Kendall tau-b | association | point estimate (normal-approximation p) |
| Cramer's V / Bergsma-corrected V | categorical | non-central chi-square |
| odds ratio | 2x2 | log-scale Wald (Haldane-Anscombe when a cell is zero) |
| proportion | binomial | Wilson score |

## Direction conventions

- standardised mean differences: positive means the first group/condition is
  larger;
- rank-biserial: positive means the first group tends to be larger;
- odds ratio: > 1 means the first row/column odds are higher.

## Bootstrap

Bootstrap intervals use Python's `random.Random(seed)` with `seed` from
`spec.seed` (default 20261213) and `spec.bootstrap` resamples (default 2000), so
they are deterministic and reproducible. The number of resamples and the seed are
printed in the effect-size record and in the analysis log.

## Calibre matching

A `practical_threshold` is only applied to a measured effect of the same calibre
family (standardised mean difference, rank, ANOVA, association, Cramer's V, odds,
proportion). If the declared effect name is in a different family, the engine
reports the mismatch and does not compare, rather than comparing a rank
correlation with a Cohen's d threshold.
