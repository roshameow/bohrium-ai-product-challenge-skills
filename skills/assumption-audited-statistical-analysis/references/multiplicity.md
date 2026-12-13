# Multiplicity control

Comparisons are grouped into **families** declared in `spec.multiplicity.families`.
A comparison joins a family through its `multiplicity_family` key; comparisons
without one fall into the `all` family. Families are analysed independently.

Supported methods:

| method | key | controls |
|---|---|---|
| Holm | `holm` | family-wise error rate, uniformly more powerful than Bonferroni |
| Bonferroni | `bonferroni` | family-wise error rate |
| Hochberg | `hochberg` | family-wise error rate (assumes independence or PRDS) |
| Benjamini-Hochberg | `bh` | false discovery rate |
| Benjamini-Yekutieli | `by` | false discovery rate under arbitrary dependence |
| none | `none` | no correction (must be an explicit choice) |

For each family the engine reports the method, the alpha, the number of tests,
the raw and adjusted p values, and the number of rejections. Every comparison
carries `adjusted_p_value` and `multiplicity_method`.

## Post hoc

For a multi-group comparison, pairwise follow-ups use Welch t (if the primary test
was ANOVA) or Mann-Whitney (if Kruskal-Wallis) with a **Holm** correction. This is
labelled explicitly as *not* Tukey HSD; the report never implies a studentized-range
procedure that was not run.

## Interaction with interpretation

The interpretation uses the **family-adjusted** p value when present. The raw p
value is also shown, so a reader can see the effect of the correction.
