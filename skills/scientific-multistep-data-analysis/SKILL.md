---
name: scientific-multistep-data-analysis
description: Offline multi-step scientific data analysis skill for CSV, TSV, JSON, JSONL, XLSX and SQLite datasets. Reads the actual data dictionary and task text, performs audited cleaning (missing values, duplicates, type coercion, outlier flags) with before/after row accounting, runs descriptive statistics, assumption checks, group comparisons, correlations, OLS regression and an optional k-NN baseline, emits dependency-free SVG figures, and writes a number-consistent Markdown report plus structured result.json, cleaned CSV and editable rerun script. Use when a scientific task requires data import, cleaning, statistics, hypothesis checks, chart selection, database queries or a reproducible analysis report. Do not use for causal inference, deep learning, survival analysis or network/database writes.
---

# Scientific Multi-Step Data Analysis Skill

You are using a dependency-free, offline analysis skill. It runs on the Python 3
standard library only (no numpy/pandas/scipy/matplotlib, no network, no writes to
inputs). It works on the **actual files** found in the input directory and never
substitutes demo data for missing case data.

**Before cleaning, establish the observation unit.** If identical rows can be
independent replicates, or the task requires the original sample counts, pass
`--no-dedupe`. If provenance is unclear, compare both runs in separate output
directories and report the difference before interpreting significance.
For numeric class codes, pass `--roles column=categorical` and set the group
or target explicitly. Never train on an outcome copied into the features.
Read the actual dictionary and compare row counts and units with the source;
do not treat a successful rerun as proof of a correct study design.

## Data dictionary ambiguity

For each input column prefer an exact dictionary key, then a unique normalized header, then a unique alias. Normalize semicolon-delimited aliases before resolving roles. Review unmatched or multiply claimed aliases before analysis; a shared short label must not silently assign an outcome, unit, grouping factor or identifier based on dictionary order.

## Before reporting a calibration model

Inspect `dropped_constant_predictors`, the retained columns and residual degrees of freedom. A fixed setting has no identifiable slope; report it as fixed, not as evidence of no effect. Keep it in the cleaned data. For rank correlations preserve the recorded precision until after ranking; a change of measurement units must not turn ordered readings into a constant. A missing holdout score is not a zero error. Run `python3 selftest.py` for fixed controls in multiple column orders and precision checks.

## 1. When to use

Use this skill when the task asks to take one or more raw scientific tables or a
SQLite database and produce an auditable analysis chain: import, field
alignment against a data dictionary, cleaning rules, statistical tests with
assumption checks, appropriate figures, and a report whose numbers can be traced
back to rows and code.

Typical triggers: "清洗数据并比较分组差异", "保留缺失值与重复记录处理规则",
"做统计检验并选择合适图表", "分析相关性/回归/预测影响因素", "查询数据库并给出可复核结果",
"produce a reproducible data analysis report with figures and evidence".

Do **not** use it for: causal identification, survival analysis, mixed models,
deep learning, interactive dashboards, or anything requiring network access or
writing to a database. State these boundaries in your final response.

## 2. Runtime contract and paths

The platform may provide:

- `/input/case.json` — original case metadata; may contain `case_id`, `task`,
  `data_dictionary`, `output_contract`, inline `data`/`rows`, hints (`group`,
  `target`, `sql`), and paths to input files.
- `/input/task.md` — task statement (Chinese or English).
- Other material under `/input` (CSV/TSV/JSON/JSONL/XLSX/SQLite/dictionary files).
- Work under `/app/work`; write final artifacts under `/app/output`.

The CLI defaults are aligned with that contract:

```bash
python3 scripts/run_analysis.py
# equivalent to:
python3 scripts/run_analysis.py --input /input --task /input/task.md --out /app/output
```

Always prefer explicit paths if the workspace layout differs:

```bash
python3 /skills/weekly-skill/scripts/run_analysis.py \
  --input /input \
  --task /input/task.md \
  --out /app/output
```

> Locate the skill directory from `SKILL.md`'s own location. The script resolves
> its sibling modules relative to `scripts/run_analysis.py`; it can be run from
> any current working directory.

### Input discovery rules

1. Read `task.md` and `case.json` first. Do not assume source content from file
   labels or domain guesses; load and profile the real files.
2. `--input` accepts files, directories, or `case.json` (repeatable). When a
   directory is given, the script recursively scans supported tabular files in
   sorted order and excludes the output directory.
3. `case.json` referenced paths and inline `data`/`rows` are loaded in addition
   to sibling data files next to `case.json`.
4. Same-schema files in one directory are concatenated with a
   `__source_dataset__` column and a logged anomaly; files with different
   schemas remain separate datasets (`result.json.datasets[]`). The largest
   dataset is the primary one used for the top-level `main_results`.
5. SQLite is opened read-only (`mode=ro` plus a deny-write authorizer). If the
   task or case supplies a fenced `sql`/`sqlite` code block or `--sql`, it is
   attempted read-only first. A failed query is logged (`sql_query_failed`) and
   the pipeline falls back to automatic table profiling plus safe 1:1 lookup
   joins. Input file hashes are recorded before/after work; inputs are never
   modified.
6. A data dictionary (`--dictionary`, `case.json.data_dictionary`, inline dict,
   or an automatically detected `*dict*`/`*codebook*` file) supplies field
   descriptions, units, aliases and roles. Unmatched dictionary fields are
   disclosed in `dictionary_mapping`; missing dictionary is disclosed as an
   uncertainty.

## 3. One-command pipeline

```bash
python3 scripts/run_analysis.py --input <FILE_OR_DIR_OR_CASE_JSON> \
  [--task <TASK_MD>] [--out <OUTPUT_DIR>] [--dictionary <DICT_JSON_OR_CSV>] \
  [--group <COLUMN>] [--target <COLUMN>] [--roles COL=ROLE ...] \
  [--missing-policy preserve_flag|drop_rows|median|mean|mode] \
  [--outlier-policy flag|remove] [--no-dedupe] \
  [--regression] [--classify] [--knn-k 5] \
  [--timestamp 1970-01-01T00:00:00Z | --wall-clock] [--strict]
```

Notes:

- `--timestamp` (or `SOURCE_DATE_EPOCH`) makes outputs byte-reproducible; the
  default is a fixed epoch timestamp so reruns compare cleanly.
- Prefer passing explicit `--group` / `--target` only when you have read the
  actual task text and know the columns. Otherwise let the skill infer them; any
  inferred grouping/target is flagged in `uncertainties` and
  `main_results.selected_columns`.
- `--config file.json` may carry the same options (`group`, `target`,
  `missing_policy`, `outlier_policy`, `roles`, `dedupe`, `knn_k`, `regression`,
  `classify`, `dictionary`, `sql_queries`).

## 4. Pipeline stages and what each writes

| Stage | Method | Evidence emitted |
|---|---|---|
| Load | CSV/TSV delimiter sniff + encoding fallback, JSON/JSONL, XLSX (openpyxl if installed), SQLite read-only + join detection | `evidence.sources[]` with path, format, bytes, sha256, table list; anomalies for empty/broken/ragged/encoding cases |
| Profile | Role inference (numeric/categorical/identifier/datetime/constant/text), missing counts, unique counts, units from dictionary or bracket notation | `datasets[].columns[]`, `dictionary_mapping`, `rule` and `uncertainty` notes |
| Clean | R1 trim + missing tokens → null; R2 exact duplicate removal (keep first); R3 strict numeric coercion with failure counts; R4 IQR + MAD outlier flagging (or removal if configured); R5 preserve missing by default (or explicit policy) | `rules[]` with rows before/after, changed rows/cells, examples; `main_results.cleaning` |
| Describe | n, missing, mean, sd, se, median, Q1/Q3, IQR, min, max, CV, skewness, kurtosis, 95% CI, outlier counts; category frequencies | `main_results.descriptive` |
| Test | Jarque-Bera normality, Brown-Forsythe Levene, Welch/Student t, Mann-Whitney U (exact for small no-tie samples), one-way/Welch ANOVA, Kruskal-Wallis, pairwise comparisons with Holm correction, chi-square for categorical pairs | `main_results.group_comparisons`, `categorical_associations` |
| Correlate | Pairwise-complete Pearson r and Spearman rho, Holm-adjusted p-values | `main_results.correlations` |
| Regress | OLS with standardized solve, coefficient SE/t/p/CI, VIF, residual diagnostics, deterministic 80/20 holdout (illustrative) | `main_results.regression`, `figures/regression_diagnostics.svg` |
| Classify (optional) | Deterministic k-NN on z-scored numeric features when classification intent/config is present | `main_results.classification` |
| Visualize | Chart chosen by data shape: missingness bar, distribution histograms, group count bar, group box+points, correlation heatmap, top-correlation scatter+fit, regression diagnostics | `figures/*.svg` with embedded `<metadata>`, `<title>`, `<desc>`, selection rule |
| Report | Markdown report rendered strictly from `result.json` values | `report.md`, consistency checks in `result.json.checks` |

### Output files

```text
<out>/
├── result.json          # structured result: case_id, status, input_id, main_results,
│                        # rules, evidence/sources, figures, uncertainties, anomalies,
│                        # limitations, checks, change_records, output contract echo
├── report.md            # human-readable Chinese report with same numbers as result.json
├── cleaned_data.csv     # cleaned primary table (missing preserved by default)
├── reproduce.py         # editable rerun + independent check script
├── figures/*.svg        # dependency-free SVG charts with embedded data metadata
└── reproduced/          # created only when `python3 reproduce.py --rerun` is run
```

`result.json` top-level keys: `schema_version`, `skill`, `case_id`, `input_id`,
`created_at`, `status` (`ok`/`partial`/`failed`), `task`, `main_results`,
`datasets`, `rules`, `evidence`, `figures`, `uncertainties`, `anomalies`,
`limitations`, `change_records`, `checks`, `reproduce`, `outputs`,
`output_contract` (when supplied). Any unknown field required by
`output_contract` is explicitly set to `null` with a
`contract_field_not_mapped` anomaly rather than fabricated. Known contract
aliases (for example `analysis_result`, `quality_evidence`, `exception_notes`)
are mapped to the corresponding real result blocks.

## 5. Decision rules you must explain to the user

- **Missing values**: default `preserve_flag` — no silent imputation. Every
  analysis reports its own `n` and missing exclusions. `median`/`mean`/`mode`
  imputation and `drop_rows` are explicit non-default options and are logged.
- **Duplicates**: exact duplicates after string trimming/missing-token
  normalization are removed keeping the first row, with row-index examples.
  Duplicate column headers are renamed (`name__2`) instead of merged.
- **Outliers**: flagged by union of IQR 1.5×IQR fences and MAD modified
  z-score (>3.5). Default keeps rows and reports sensitivity descriptives
  excluding flagged values; `--outlier-policy remove` removes flagged rows and
  logs before/after counts.
- **Test selection**: report Jarque-Bera and Levene checks. If normality is
  rejected or any group has n<8, the nonparametric test (Mann-Whitney or
  Kruskal-Wallis) is the primary selected test while parametric results remain
  visible for transparency. Otherwise use Student t / one-way ANOVA when
  variances look homogeneous, Welch versions when they do not. All pairwise
  tests get Holm correction within family; primary group tests get a second
  Holm correction across numeric variables.
- **Charts**: never plot a bar chart over raw continuous distributions when a
  box+point plot is available; never show an unlabeled axis; always disclose
  selected subset if panels/variables are capped; every SVG carries data
  summary metadata and n.
- **SQL/database**: read-only only. Query failure is an explicit anomaly
  (`sql_query_failed`, status `partial`) with fallback profiling; a write
  attempt is denied by the authorizer and never changes the DB.

## 6. Handling incomplete or broken inputs

- Missing input path / unreadable file / empty file / header-only table /
  invalid JSON / unsupported suffix: recorded as `anomalies` with severity; if
  other usable datasets exist status becomes `partial`; if nothing is usable
  status is `failed`, exit code 2, and a minimal `report.md` + `result.json` are
  still written with no fabricated numbers or figures.
- Ragged CSV rows: short rows padded with null, extra cells preserved in
  `__extra_columns__` and logged.
- Non-UTF-8 text: latin-1 fallback with warning (characters may change).
- All-missing / constant / single-row / n<2 group cases: no crash; stats that
  are undefined return `null` with notes; tests requiring minimum n are skipped
  and recorded.
- `status=partial` when any input/query/stage failure occurred alongside usable
  results (or when `--strict` downgrades exit code to 2 for partial).
- Distinguish missing data from unsupported analysis in the final answer:
  "not computed because ..." is preferred to guessing.

## 7. Reproducing and verifying a run

```bash
# 1. Independent recomputation from cleaned_data.csv (means, medians, row counts, group counts)
python3 <out>/reproduce.py --check

# 2. Full deterministic rerun into <out>/reproduced and canonical comparison
python3 <out>/reproduce.py --rerun
```

`reproduce.py` embeds the input paths, CLI overrides and skill entrypoint. If
the skill is moved, set `SDAL_SCRIPT=/path/to/scripts/run_analysis.py`. Both
commands exit nonzero on mismatch.

Checks stored in `result.json.checks`: cleaned CSV row count vs recorded shape,
formatted numeric means found in `report.md`, group counts sum to non-missing
rows, every SVG parses as XML, status header present, and row accounting
(raw − duplicates [− removed outliers] = cleaned). Review any `fail` check
before trusting the run.

## 8. Configuration examples

```bash
# Explicit grouping/target and median imputation on a synthetic example
python3 scripts/run_analysis.py \
  --input examples/input.csv \
  --task examples/task.md \
  --dictionary examples/dictionary.json \
  --group arm --target response \
  --out /tmp/sdal_example
```

```bash
# SQLite with a read-only query supplied in task.md or via CLI
python3 scripts/run_analysis.py \
  --input data.sqlite \
  --sql "SELECT o.id, g.name, o.value FROM observations o LEFT JOIN groups g ON o.group_id=g.id" \
  --out /tmp/sdal_sql
```

```json
{
  "group": "species",
  "target": "sepal_length",
  "roles": {"class": "categorical", "sample_id": "identifier"},
  "missing_policy": "preserve_flag",
  "outlier_policy": "flag"
}
```

## 9. Tests and measurements

```bash
python3 -m unittest discover -s tests -v
python3 tests/test_resources.py -v
```

Tests use deterministic synthetic fixtures only; they do not contain or claim
results for any official hidden case. `tests/test_resources.py` verifies the
package constraints (file count ≤ 50, total ≤ 2 MB, each ≤ 500 KB, UTF-8 text
only, no forbidden suffixes/symlinks, no credential-like strings), runs the
synthetic example, and checks byte-identical repeatability.

## 10. Known limits (must be mentioned in final answers when relevant)

- Observational association only; no causal inference or confounding control.
- No multiple imputation, survey weights, clustering, repeated-measures or
  survival models.
- Normality screening via Jarque-Bera is low-powered at small n; nonparametric
  tests are selected as primary when normality is rejected or n<8.
- OLS assumes linearity, independence, homoscedasticity and acceptable
  collinearity; VIF and residual diagnostics are reported, not auto-corrected.
- Classification/k-NN and the 80/20 holdout are single-split illustrative
  baselines, not validated predictive performance claims.
- SVG charts are static and follow a clean default style, not a journal's
  custom figure template.
- If a supplied SQL query fails or a file is missing, the result is `partial`
  and the fallback is clearly labelled; never treat fallback tables as the
  requested query result.
