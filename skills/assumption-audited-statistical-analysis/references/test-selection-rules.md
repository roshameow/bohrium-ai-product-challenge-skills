# Test-selection rules

The engine never asks "which test should I run?" in the abstract. It measures the
data, then walks the comparison's ordered `test_candidates` list and takes the
first candidate whose conditions all hold. Every earlier candidate keeps its
rejection reason.

## Independent two-group

| candidate | conditions |
|---|---|
| `student_t` | n1>=2 and n2>=2; no zero-variance group; normality supported for both groups (or both reach n=30); Levene p >= alpha |
| `welch_t` | n1>=2 and n2>=2; no zero-variance group; normality supported for both groups (or both reach n=30) |
| `mann_whitney` | n1>=1 and n2>=1; at least two distinct values overall |

## Paired and one-sample

| candidate | conditions |
|---|---|
| `paired_t` / `one_sample_t` | >=2 pairs; differences not all identical; difference normality supported (or n>=30) |
| `wilcoxon_signed_rank` / `wilcoxon_one_sample` | at least one non-zero difference |

## Multi-group

| candidate | conditions |
|---|---|
| `one_way_anova` | >=2 groups; >=2 observations per group; no zero-variance group; normality supported for every group (or every group reaches n=30); Levene p >= alpha |
| `kruskal_wallis` | >=2 groups; >=3 observations in total |

## Association

| candidate | conditions |
|---|---|
| `pearson_r` | >=3 pairs; no zero-variance variable; normality supported for both variables |
| `spearman_rho` / `kendall_tau_b` | >=3 pairs |

## Categorical

| candidate | conditions |
|---|---|
| `chi_square` | >=2x2 table; minimum expected count >= 5 |
| `fishers_exact` | exactly 2x2 |

## Default candidate orders

`independent`: `["student_t", "welch_t", "mann_whitney"]`
`paired`: `["paired_t", "wilcoxon_signed_rank"]`
`one_sample`: `["one_sample_t", "wilcoxon_one_sample"]`
`multi_group`: `["one_way_anova", "kruskal_wallis"]`
`association`: `["pearson_r", "spearman_rho"]`
`categorical`: `["chi_square", "fishers_exact"]`
`proportion`: `["binomial_exact"]`

## Why the order matters

Choosing the test after seeing the p value is a form of researcher degree of
freedom. Declaring an ordered candidate list in `spec.json` before running makes
the selection rule reproducible and auditable; the log shows exactly which
condition removed each candidate.
