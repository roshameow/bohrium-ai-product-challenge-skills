# Quality / risk-of-bias appraisal

The scale is a design-aware domain checklist, not a numeric score out of ten.
Every domain item, cue, overall rule and synthesis weight is published in the
single constant source `references/policy.json` under `engine.quality`; this
document describes the same rules and the engine loads them from that file.
Each domain is judged from text that exists in the supplied record; a domain
that the record does not report is `unclear`, **never** `low`. Every domain
judgement and every overall rating carries an attributed
`basis = {field, offending_value, limit}`.

## Domain sets

### experimental (RCT, clinical trial)

| domain | `low` when the text reports | `high` when the text states |
|---|---|---|
| randomisation | randomisation / random allocation / randomly assigned | non-randomised, quasi-experimental, convenience sample |
| allocation concealment | allocation concealment, sealed envelope, central/web randomisation | — |
| blinding | double/single blind, blinded, masked | open-label, unblinded |
| attrition | loss to follow-up, attrition, withdrawal, dropout, missing data, complete-case handling | — |
| selective reporting | pre-registration, registered protocol, trial registry | — |

### observational (cohort, case-control, cross-sectional)

| domain | `low` | `high` |
|---|---|---|
| confounding | adjustment, confounder, covariate, propensity, multivariable, matching | — |
| selection | consecutive, population-based, registry, sampling frame, random sample | convenience sample, volunteer, self-selected |
| measurement | validated, blinded assessment, standardised, calibration, inter-rater | — |
| missing data | multiple imputation, inverse-probability weighting | — |
| selective reporting | pre-registration, registered protocol | — |

### modeling (benchmark, simulation, ML)

| domain | `low` |
|---|---|
| data provenance | public data, repository, dataset availability, code/data DOI |
| baseline adequacy | baseline, state-of-the-art, ablation, comparison to existing work |
| evaluation leakage | held-out set, train/test split, cross-validation, independent test |
| reproducibility | code available, hyperparameters, random seed, supplementary |
| uncertainty reporting | confidence interval, error bar, standard deviation, bootstrap |

No `high` cues are defined for modeling domains; a stated leakage or missing
baseline is captured by the absent cue (`unclear`) rather than asserted.

### review (systematic review, meta-analysis)

| domain | `low` |
|---|---|
| search comprehensiveness | systematic search, multiple databases, search strategy, PRISMA |
| risk-of-bias assessment | risk of bias, GRADE, Newcastle-Ottawa, Cochrane, AMSTAR |
| synthesis method | meta-analysis, narrative synthesis, heterogeneity, I², random/fixed effects |
| publication bias | publication bias, funnel plot, Egger, grey literature |

### other

`reporting_completeness`, `reproducibility` with generic cues.

## Overall rating

```
high          if any domain is high
unclear       if (number of unclear domains) >= max(1, domains - 1)
some_concerns if at least one domain is unclear
low           otherwise
```

Mapping to synthesis: `low → 1.0`, `some_concerns → 0.8`, `unclear → 0.6`,
`high → 0.4`. The rating carries an `influence_on_conclusions` sentence; an
overall `high` rating explicitly cannot support a causal claim.

## Evidence discipline

Every `low`/`high` judgement carries the sentence that produced it (JSON Pointer
or material path + line + literal excerpt). An `unclear` judgement carries an
empty evidence list plus the note "domain not reported in the supplied text;
unclear, not low risk", so absence is visible instead of being scored as quality.


## Reusable template

`templates/quality-appraisal.json` is a copy-paste appraisal template containing
the design-family domain shape, the `low`/`high`/`unclear` rule, the overall
rating rules, weights and the basis object. It mirrors `references/policy.json`;
the engine always reads the rubric from policy, so the template is for manual or
external reuse and never becomes a second source of constants.
