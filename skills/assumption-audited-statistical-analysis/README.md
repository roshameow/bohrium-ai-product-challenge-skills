# assumption-audited-statistical-analysis

A standalone, standard-library-only Skill for **statistical analysis whose
numbers can be recomputed and whose claims stay inside the evidence**.

Given a case that supplies a table (CSV/TSV/JSON/JSONL/SQLite) and a research
question, it produces:

- a **data profile** and a **cleaning ledger** for missing values, exact
  duplicates, outliers, string-encoded numbers and unit conflicts — with counts
  for every change and nothing imputed by default;
- **descriptive statistics** (n, centre, spread, quartiles, skewness, kurtosis,
  MAD) with an explicit calibre and unit for each quantity;
- a **measured test selection**: normality, variance homogeneity, sample size,
  zero variance, pairing and expected cell counts are computed first, then the
  first *applicable* candidate test is taken, and every rejected candidate keeps
  the condition that rejected it;
- an **effect size with a 95% interval and a stated calibre** for each estimate
  (analytic non-central-t / non-central-F, Fisher z, Wilson, or a deterministic
  seeded bootstrap) — including one-sample d and Kruskal-Wallis epsilon-squared;
- a **cleaned analysis table** (`cleaned_data.csv`) whose hash is recorded in
  the structured result, plus a **rendered SVG figure for every planned chart**
  (written by default; `--no-figures` opts out);
- a **Holm-corrected pairwise post hoc** in which every pair carries its own
  effect size with a 95% interval;
- **multiplicity control** inside declared families (Holm, Bonferroni, Hochberg,
  Benjamini-Hochberg, BY, none) with adjusted p values;
- an **interpretation** that separates statistical detectability from the
  declared practical threshold and never claims causality from an observational
  table;
- an explicit **refusal** on any comparison the data cannot support, recorded
  with its reason and disclosed without voiding the rest of the analysis.

It never fabricates a statistic, a unit, a p value or a cause.

## Install

Copy this directory to `/skills/weekly-skill` (the platform path) or run it in
place. No installation, no network, no third-party dependency.

## Quick start

```bash
python3 scripts/stats.py inspect  --input examples/synthetic-stats \
                                  --out /tmp/inspect.json
python3 scripts/stats.py prepare  --input examples/synthetic-stats \
                                  --work /tmp/work --output /tmp/out
cp examples/synthetic-stats/spec.json /tmp/work/spec.json   # authored
python3 scripts/stats.py analyze  --input examples/synthetic-stats \
                                  --work /tmp/work --output /tmp/out
python3 scripts/stats.py validate --input examples/synthetic-stats \
                                  --work /tmp/work --output /tmp/out --check-determinism \
                                  --output-second /tmp/rerun
```

See `examples/minimal-example.md` and `examples/synthetic-stats/EXAMPLE.md`.

## Layout

```
SKILL.md                    Agent-facing instructions and runtime contract
README.md                   this file
METHOD.md                   cleaning, selection, effect-size and refusal method
OUTPUT_CONTRACT.md          spec.json and result.json schemas
VALIDATION.md               what is tested and what remains unverified
SUBMISSION.md               good-task / good-work / good-effect summary
GITHUB_URL.txt              public link + in-package path
MANIFEST.txt                sha256 of every packaged file
scripts/stats.py            engine + CLI (stdlib only)
scripts/distributions.py    normal/t/F/chi-square and non-central families
scripts/analysis_methods.py descriptive stats, tests, effect sizes, multiplicity
scripts/data_io.py          CSV/TSV/JSON/JSONL/SQLite readers + field profiling
scripts/cleaning.py         missing / duplicate / outlier ledger
scripts/figures.py          dependency-free SVG figures
tests/run_tests.py          deterministic behaviour suite (288 checks)
tests/case_shape_matrix.py  28 synthetic case shapes
tests/validate_package.py   packaging limits and hygiene
references/                  selection, assumptions, effect sizes, multiplicity,
                            refusal, field/units, database, figure, failure rules
examples/                   a clearly-labelled synthetic example
```

## Tests

```bash
python3 tests/run_tests.py            # behaviour suite, pinned to a reference
python3 tests/case_shape_matrix.py    # 29 case shapes end to end
python3 tests/validate_package.py     # package limits and hygiene
```

The pinned values in `tests/run_tests.py` were produced independently with
SciPy/statsmodels and are asserted to 1e-6 or tighter, so the suite is a real
correctness regression test. The distributions agree with the reference to
~1e-9 and the central tests to machine precision (see `VALIDATION.md`).

## Scope and limits

- The Skill analyses the **supplied** data; it does not fetch external data or
  reproduce the original authors' full pipeline.
- Confidence intervals for standardised mean differences use the exact
  non-central t (pooled) or a Welch-approximation non-central t; the calibre is
  always printed.
- Kendall's tau-b p value uses a first-order normal approximation.
- The bundled example is synthetic and is not an organizer case.
