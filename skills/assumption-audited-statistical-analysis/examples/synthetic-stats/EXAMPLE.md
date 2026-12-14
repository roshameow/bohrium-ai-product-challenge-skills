# Synthetic example (clearly labelled — not an organizer case)

`examples/synthetic-stats/` is a **fully synthetic** fixture used to demonstrate
the interface and to self-check the engine. It is not an organizer case and its
numbers are not a formal answer.

## Files

- `case.json` — a case with an `output_contract` requiring `analysis_result`,
  `quality_and_reproduction_evidence` and `exceptions`;
- `task.md` — the four questions and the cleaning constraints;
- `data/measurements.csv` — 49 rows with deliberately injected defects (a missing
  value, an exact duplicate record and one gross outlier);
- `data/dose_response.json` — a JSON copy of two columns;
- `spec.json` — the authored analysis plan: units, cleaning rules, two
  descriptive blocks and seven comparisons.

## Run it

```bash
mkdir -p /tmp/work /tmp/out
cp examples/synthetic-stats/spec.json /tmp/work/spec.json
python3 scripts/stats.py analyze --input examples/synthetic-stats \
        --work /tmp/work --output /tmp/out
python3 scripts/stats.py validate --input examples/synthetic-stats \
        --work /tmp/work --output /tmp/out
```

## What the engine does with it

The cleaning ledger removes one exact duplicate (`subject_id` key) and two
complete-case rows, and flags three `biomarker_ng_mL` values by the IQR rule
without deleting them. Because the extreme value makes normality fail at n < 30,
the arm comparison moves from `student_t`/`welch_t` to `mann_whitney`, and the
shell `response_pct` comparison moves to `kruskal_wallis` when Levene rejects the
ANOVA. The categorical comparison falls back to Fisher's exact test because a
2×2 cell has an expected count below 5. The dose–response association selects
Pearson only because both variables pass the normality check.

The seven declared comparisons resolve as follows (synthetic numbers, quoted to
show the shape of the output, not as a formal answer):

| id | selected test | effect size (95% interval) |
|---|---|---|
| `c1_arm_biomarker` | `mann_whitney` | rank-biserial −0.629 (−0.841, −0.364) |
| `c2_site_response` | `kruskal_wallis` | rank epsilon-squared |
| `c3_dose_response` | `pearson_r` | r = 0.583 (0.353, 0.747) |
| `c4_responder_sex` | `fishers_exact` | odds ratio 0.913 (0.222, 3.751) |
| `c5_followup_vs_baseline` | `paired_t` | Cohen's dz −0.145 (−0.435, 0.146) |
| `c6_dose_one_sample` | `one_sample_t` | standardised mean 0.102 |
| `c7_responder_rate` | `binomial_exact` | proportion 0.761 (0.621, 0.861) |

The arm comparison's declared practical threshold is 0.5 SD; the Hedges' g
interval spans it, so the report states that the practical importance is
undetermined at this sample size rather than calling the effect meaningful.

Seven SVG figures are written under `/app/output/figures` (box-strip for the two
grouped summaries, scatter for the association, grouped bar for the table,
paired slope for the within-subject comparison, histogram for the one-sample
comparison and a proportion bar for the rate).  The cleaned analysis table is
written to `/app/output/cleaned_data.csv` with its sha256 recorded in
`result.json`.

`analysis_result` also carries `input` (the file, its sha256 and its row/column
counts), `sources` (one entry per comparison with its `/comparisons/<i>` spec
pointer and the columns it reads), `uncertainty`, `exceptions` and
`needs_human_confirmation`.  On this fixture the confirmation list is not empty:
the arm biomarker was compared with a rank test because the declared t-tests were
rejected by the normality check, three extreme values were flagged and kept, and
the practical importance of the arm difference is undetermined — the report lists
all three as items a person must settle rather than deciding them silently.

Running the analysis twice produces a byte-identical `result.json`, which
`validate --check-determinism` confirms.
