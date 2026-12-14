---
name: assumption-audited-statistical-analysis
description: >-
  Turn a messy research table into a recomputable statistical analysis: profile
  and clean the data (missing values, outliers, duplicate records, string
  numbers, unit conflicts), select the hypothesis test from the measured data
  properties and study design, report the assumption checks that rejected every
  other candidate, attach an effect size with a 95% interval to each estimate,
  control multiplicity inside a declared family, separate statistical from
  practical significance, and refuse to infer when the data cannot support it.
  Use for 统计分析与结果解读, 描述统计, 推断统计, 假设检验, 正态性检验,
  方差齐性, t 检验, 方差分析, 卡方检验, 效应量, 置信区间, 多重比较校正, 结果解读,
  statistical analysis, descriptive statistics, hypothesis testing, normality and
  variance checks, effect size with confidence interval, multiple-comparison
  correction, group comparison, correlation, contingency tables, or an auditable
  analysis log, whenever a case supplies data plus a research question and the
  numbers must be reproducible and honestly bounded.
---

# Assumption-audited statistical analysis

Turn a supplied research table and question into a **recomputable** statistical
record: what was cleaned and why, which test was chosen and which candidates the
measured data rejected, every estimate with an interval, a corrected family of
p values, and an interpretation that separates "detectable" from "important".

This Skill never treats a missing value as zero, never runs a parametric test
whose assumptions it has not measured, never reports a p value without an effect
size and interval, and never hides a refusal. When the data cannot support an
inference it says so and records the reason.

## When to use it

- The case supplies data (CSV/TSV/JSON/JSONL/SQLite) plus a research question and
  asks for descriptive statistics, group comparisons, associations, effect sizes,
  intervals or an interpretation.
- The data is described as messy: missing values, outliers, duplicate records,
  mixed types, or database-exported fields of unknown unit.
- You must show *why* a method is appropriate and make the numbers reproducible.

Do not use it to design an experiment, estimate a required sample size, or write
a paper; the topic explicitly excludes those.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the data files they name |
| Work area | `/app/work` (`inspection.json`, `spec.json`, `analysis_log.json`) |
| Final artifacts | `/app/output` (`result.json`, `analysis_log.json`, `REPORT.md`, `cleaned_data.csv`, `figures/*.svg`) |
| Installed Skill path | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only (no NumPy, SciPy, pandas) |
| Determinism | identical input + `spec.json` yield a byte-identical `result.json` |

`result.json` keeps the exact `case_id` and **every field of the real
`output_contract`**. A required contract field that no evidence can populate is
left null and forces `partial`, never invention. Read the actual
`/input/case.json`; a filename or a dataset label is not evidence.

## The five-step protocol

```bash
mkdir -p /app/work /app/output

# 1. inspect (reads, writes nothing to the case): contract, data files, profiles
python3 /skills/weekly-skill/scripts/stats.py inspect \
  --input /input --out /app/work/inspection.json

# 2. prepare: write the inspection report and scaffold /app/work/spec.json
python3 /skills/weekly-skill/scripts/stats.py prepare \
  --input /input --work /app/work --output /app/output

# 3. author (the Agent, not the script): fill /app/work/spec.json from the real
#    task -- dataset, units, field roles, cleaning rules, descriptives, and one
#    entry per comparison with the ordered `test_candidates` and (when the case
#    states one) a `practical_threshold`. Schema: OUTPUT_CONTRACT.md.

# 4. analyze: clean, select tests from measured properties, run and interpret.
#    Every planned chart is rendered as SVG and the cleaned analysis table is
#    written next to the numbers; --no-figures opts out of the figures only.
python3 /skills/weekly-skill/scripts/stats.py analyze \
  --input /input --work /app/work --output /app/output [--no-figures]

# 5. validate: contract compliance + determinism
python3 /skills/weekly-skill/scripts/stats.py validate \
  --input /input --work /app/work --output /app/output --check-determinism \
  --output-second /app/work/rerun
```

### Step 1 — read the task and the contract before touching data

Record `case_id`, every field named by `output_contract`, the scientific
question, the data dictionary, and the units. Decide which columns are the
outcome, the grouping, the identifiers and the paired columns; decide which
cleaning rules the task actually authorises.

### Step 2 — inspect the real data

Read `/app/work/inspection.json`: for every data file it lists row/column counts,
a per-column profile (type, missingness, distinct values, units seen, unit
conflicts), exact-duplicate counts, and the SQLite tables. Confirm the chosen
file/table against the data dictionary. If CSV and SQLite copies coexist, follow
the task; for a database task prefer a read-only `SELECT`/`WITH` and record it
exactly.

### Step 3 — author `spec.json`

Write the cleaning rules the case authorises (or the neutral "report only"
default), one descriptive block per requested summary, and one comparison per
question. Each comparison declares an **ordered** `test_candidates` list: the
engine only takes a test whose assumptions the measured data satisfy, and it
records why each earlier candidate was rejected.

### Step 4 — analyze

`stats.py analyze` produces:

- `result.json` — the contract-compliant structured result, including the
  cleaned-table hash, the render record of every figure and an interval for
  every effect size;
- `cleaned_data.csv` — the analysis-ready rows after the declared cleaning
  rules (declared column order, hashed in `cleaning.clean_table`);
- `figures/*.svg` — one dependency-free SVG per planned chart; the plan entry
  records `rendered`, the path, the byte size, the sha256 and the number of
  plotted observations, and a chart with no plottable data says so instead of
  shipping an empty placeholder;
- `analysis_log.json` — a machine-readable, ordered record of every step,
  including the `figures` step;
- `REPORT.md` — the same numbers as a human-readable report, with the pairwise
  post hoc table, the figure paths, the reproduction commands and an
  **Exceptions and human confirmation** section.

### Step 5 — validate

`validate` re-reads the contract, checks every required field, and (with
`--check-determinism`) re-runs the analysis elsewhere and compares the bytes.

## Rules the engine enforces

- **Never a zero for a missing value.** Missing values are dropped as a declared
  complete-case rule (with the count) or left in place and flagged; the neutral
  default is complete-case over the declared analysis columns.
- **Source comments are not data.** A delimited export may open with a provenance
  banner or carry operator notes (`# UCI Concrete, snapshot 2024`, `# rows 3-8
  re-measured`). Lines whose first cell is a `#` comment marker are skipped before
  the header is detected, counted in `dataset.comment_lines`, recorded in
  `analysis_log.json` and listed in `exceptions.source_notes`; a comment line can
  never become the header or an extra observation. `#1`/`#42` stay data.
- **Numbers are parsed, not coerced.** A comma is read as a thousands separator
  only in valid three-digit groups (`1,234.5`); `3,1` is left unparsed and
  reported in the field dictionary plus `exceptions.ambiguous_numeric`, instead of
  becoming 31.
- **Duplicates.** Exact duplicate rows are always counted; they are only removed
  when the case declares that the key identifies a record.
- **Outliers.** Flagged, never deleted by default. A remove/winsorise policy must
  carry a rationale and reports how many rows changed.
- **Units.** Parsed from the value, the header or `spec.units`; a unit conflict is
  reported in the field dictionary.
- **Test selection.** Normality (Shapiro-Wilk for 3 ≤ n ≤ 5000, otherwise
  D'Agostino-Pearson), variance homogeneity (Levene/Brown-Forsythe), sample size,
  zero variance, pairing, and expected cell counts are measured before any test
  is chosen. A non-significant normality test is reported as "no evidence
  against normality", never as "the data are normal".
- **Effect size + interval.** Every estimate carries a point value, a 95%
  interval and a stated calibre (analytic non-central-t / non-central-F, Fisher
  z, Wilson, or a deterministic seeded bootstrap). This includes the one-sample
  standardised mean (exact non-central t) and Kruskal-Wallis epsilon-squared
  (deterministic seeded within-group bootstrap); a `confidence_intervals` entry
  also reports the raw-scale difference and, for a rank test, the
  Hodges-Lehmann shift interval.
- **Post hoc carries the per-pair answer.** A multi-group omnibus test is
  followed by a Holm-corrected pairwise table, and every pair reports its own
  effect size with a 95% interval (Hedges' g with a non-central-t interval for
  the parametric branch, rank-biserial/Cliff's delta with a bounded seeded
  bootstrap for the rank branch), the pair sizes and the uncorrected and
  adjusted p values.
- **The cleaned table is an artifact, not only a ledger.** `cleaned_data.csv`
  holds the exact rows the statistics were computed on, and its sha256 is
  recorded in `cleaning.clean_table` and `reproducibility.clean_table_sha256`.
- **The anomaly note covers every class the task names.** `exceptions` carries
  `missing_values`, `outliers`, `duplicates` (with explicit counts and the
  column names, zero included), `failed_query` when the source could not be
  read, `unexplained` for facts the engine cannot settle and
  `needs_human_confirmation` for the decisions a person must make (undeclared
  unit, forced test substitution, kept extremes, a column above the missing
  ceiling, an undetermined practical importance). Each confirmation item states
  `what`, `why`, `where` and the `action`; the list never changes the status.
- **The main result block keeps the case's identity and evidence pointers.**
  `analysis_result` carries `input` (path, sha256, bytes, rows, columns, status),
  `sources` (one entry per comparison with its `/comparisons/<i>` spec pointer,
  the declared columns, the dataset hash and the analysed n), `uncertainty` and
  `exceptions`, so a contract that only asks for `analysis_result` still gets
  them.
- **A numeric tail is never a unit.** `42.27311808441355` is one number; only a
  trailing token with a non-digit character (`25.27 MPa`, `10 m2`) is read as a
  unit. A genuine unit conflict or an undeclared unit is reported in
  `exceptions.unexplained` / `needs_human_confirmation`, never guessed. An
  outlier rule declared on a `"25.27 MPa"` column reads the same numbers, so it
  is not silently a no-op.
- **Multiplicity.** Every comparison joins a declared family and receives an
  adjusted p value (Holm, Bonferroni, Hochberg, Benjamini-Hochberg, BY or none).
- **Statistical vs practical significance.** When the case declares a practical
  threshold, the interval is compared with it and the verdict separates
  "detectable", "important", "detectable but trivial" and "undetermined". A
  threshold declared for a different calibre of effect size is never silently
  compared.
- **Refusal.** Too few observations, a zero-variance group, an unknown column, an
  unreadable database or a missing dataset produce an explicit `refused` status
  and a reason.

## Minimal example

See `examples/minimal-example.md`; the runnable synthetic fixture lives in
`examples/synthetic-stats/` and is clearly labelled as synthetic.

## Limits

- The engine reports what the supplied data support. It does not fetch external
  data, run the authors' full pipeline, or reproduce a public benchmark.
- The bundled example is synthetic; it is not an organizer case and not a formal
  answer.
- `spec.json` is authored by the Agent from the real task; a wrong spec yields a
  wrong (but honest) analysis, and the log makes the mistake traceable.
