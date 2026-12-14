# Output contract

Two schemas matter: the `spec.json` the Agent authors, and the `result.json` the
engine writes. `result.json` always preserves the case's own `output_contract`
fields and its `case_id`.

## 1. `spec.json`

```jsonc
{
  "spec_version": "1.0",
  "case_id": "<must match case.json when present>",
  "dataset": {
    "path": "data/table.csv",   // relative to /input
    "table": null,              // SQLite table (optional)
    "query": null,              // read-only SELECT/WITH (optional, preferred)
    "delimiter": null           // override CSV delimiter (optional)
  },
  "field_roles": { "col": "outcome|group|identifier|predictor|paired_outcome|binary_outcome" },
  "units": { "col": "mg" },
  "cleaning": {
    "missing": { "policy": "complete_case", "columns": ["y"], "rationale": "..." },
    "duplicates": { "policy": "keep", "key_columns": ["id"], "rationale": "..." },
    "outliers": [
      { "column": "y", "rule": "iqr", "k": 1.5, "policy": "flag_only", "rationale": "..." }
    ]
  },
  "descriptives": [
    { "id": "d1", "column": "y", "by": "group", "levels": ["a", "b"], "label": "..." }
  ],
  "comparisons": [ /* one object per question, see below */ ],
  "multiplicity": { "families": { "primary": { "method": "holm", "alpha": 0.05 } } },
  "alpha": 0.05,
  "seed": 20261213,
  "bootstrap": 2000,
  "figure_plan": true
}
```

### Comparison object

```jsonc
{
  "id": "c1",
  "design": "independent|paired|one_sample|multi_group|association|categorical|proportion",
  "claim": "plain-language question",
  "alpha": 0.05,
  "alternative": "two-sided|greater|less",
  "randomised": false,
  "test_candidates": ["student_t", "welch_t", "mann_whitney"],
  "multiplicity_family": "primary",
  "practical_threshold": {
    "effect_size": "cohens_d", "min_meaningful": 0.5, "rationale": "..."
  },
  // design-specific keys:
  "outcome": "y", "group": "g", "levels": ["a", "b"],   // independent / multi_group
  "left": "after", "right": "before",                   // paired
  "null_value": 0.0,                                    // one_sample
  "x": "dose", "y": "response",                         // association
  "rows": "responder", "cols": "sex",                   // categorical
  "success_value": "yes", "null_p": 0.5,                // proportion
  "unit": "ng/mL", "posthoc": true
}
```

Candidate test names by design:

| design | candidates |
|---|---|
| independent | `student_t`, `welch_t`, `mann_whitney` |
| paired | `paired_t`, `wilcoxon_signed_rank` |
| one_sample | `one_sample_t`, `wilcoxon_one_sample` |
| multi_group | `one_way_anova`, `kruskal_wallis` |
| association | `pearson_r`, `spearman_rho`, `kendall_tau_b` |
| categorical | `chi_square`, `fishers_exact` |
| proportion | `binomial_exact` |

## 2. `result.json`

### Contract adaptation

The engine searches `case.json` for an object **or a list** under any of
`output_contract`, `output_schema`, `result_contract`, `result_schema`,
`contract`, `output_format` (case-insensitive, at any depth). It then fills each
declared field from the substantive result by normalised-name synonymy and
coerces to the declared type (`string`, `number`, `integer`, `boolean`, `array`,
`object`). Required fields that cannot be mapped are listed in
`contract_mapping.json`, left null, and force `partial`.

A contract may be declared in any of these shapes (all accepted):

```jsonc
"output_contract": {"required": ["analysis_result"],          // JSON-Schema-like
                    "properties": {"analysis_result": {"type": "object"}}}
"output_contract": ["analysis_result", "exceptions"]          // rubric list of names
"output_contract": [{"field": "analysis_result", "type": "object"},
                    {"name": "exceptions"}]                    // rubric list of objects
```

In a list-shaped contract every item is a required deliverable unless the item
sets `required: false`. The field name is read from `field`, `name`, `key`, `id`,
`title` or `path`; a per-item `type` is honoured the same way a schema `type` is.

If the located object declares fields but **none** of them maps to computed
evidence (for example a metadata object such as `{"format": "json"}` under a
contract-looking key), the engine does not return a null-only result: it emits
the documented default shape so the analysis survives, keeps every declared field
present (null where unmapped), records `_declared_unmapped` in
`contract_mapping.json`, and reports `partial` with the reason.

Common contract field names and where they land:

| contract field (synonyms) | source |
|---|---|
| `analysis_result`, `results`, `findings`, `conclusions` | composite of summary, descriptives, comparisons, effects, intervals, assumptions, multiplicity, interpretation |
| `descriptive_statistics`, `summary_statistics` | `descriptive_statistics` |
| `comparisons`, `inference`, `tests` | `comparisons` |
| `effect_sizes`, `effects` | `effect_sizes` |
| `confidence_intervals`, `intervals` | `confidence_intervals` |
| `assumption_checks`, `diagnostics` | `assumption_checks` |
| `multiplicity`, `multiple_comparisons` | `multiplicity` |
| `cleaning`, `data_quality` | `cleaning` |
| `field_dictionary`, `units`, `data_dictionary` | `field_dictionary` |
| `dataset`, `data_source`, `input` | `dataset` |
| `figure_plan`, `figures`, `charts` | `figure_plan` |
| `quality_and_reproduction_evidence` | composite of cleaning, assumptions, multiplicity, reproducibility, field dictionary, figure plan |
| `reproducibility`, `evidence`, `provenance` | `reproducibility` |
| `exceptions`, `warnings`, `anomalies` | `exceptions` |
| `interpretation`, `report` | `interpretation` |
| `uncertainty`, `limitations` | `uncertainty` |
| `status` | `status` (object) or its `state` (string) |
| `case_id` | always present |

If `case.json` declares no contract, the documented default shape is used: a flat
object with `case_id`, `status`, `summary`, `descriptive_statistics`,
`comparisons`, `effect_sizes`, `confidence_intervals`, `assumption_checks`,
`multiplicity`, `cleaning`, `field_dictionary`, `dataset`, `figure_plan`,
`reproducibility`, `interpretation`, `uncertainty`, `exceptions`,
`needs_human_confirmation`, `input`, `sources`, `code`, `environment`.

`reproducibility` also carries `engine`, `engine_version`, `dataset_status`,
`input_files` (path/size/sha256 of every data file), `clean_table_sha256`,
`reproduce_commands` (the exact four CLI invocations) and `figures`
(`written` / `not_rendered`). The `quality_and_reproduction_evidence` block
also includes the raw `dataset` snapshot record, `code` and `environment`
(Python version, implementation, platform, seed, bootstrap).

`analysis_result` carries the case's own identity and evidence pointers as well
as the numbers, so a consumer of the declared contract still has them:

```jsonc
"analysis_result": {
  "summary": "...", "status": "complete", "units": { "value": "mg" },
  "descriptive_statistics": [...], "comparisons": [...],
  "effect_sizes": [...], "confidence_intervals": [...],
  "assumption_checks": [...], "multiplicity": {...},
  "interpretation": [...], "uncertainty": [ {...} ],
  "exceptions": { ... }, "needs_human_confirmation": [ {...} ],
  "input": { "dataset_path": "...", "sha256": "...", "n_rows": 49, ... },
  "sources": [ { "id": "c1", "spec_pointer": "/comparisons/0",
                 "columns": ["biomarker", "arm"], "dataset_sha256": "...",
                 "n_analysis_rows": 46, "evidence": [ ... ] } ]
}
```

`input` is the **输入标识** (requested path, resolved path, sha256, bytes, rows,
columns, status, error). `sources` is the **来源定位**: one entry per comparison
with the `/comparisons/<i>` spec pointer it came from, the declared data
columns, the dataset hash, the analysed row count and where the p value and the
effect size are recorded. `uncertainty` is 不确定性 (one entry per comparison with
the point estimate, the interval and the calibre of each). `exceptions` is the
异常说明 block described below.

### `exceptions`

The anomaly note covers every class the task names; the keys are always present,
so a zero count is visible instead of implied:

```jsonc
"exceptions": {
  "warnings": [], "refusals": [], "refusal_reasons": [],
  "missing_values": { "policy": "complete_case", "n_missing_cells": 2,
                      "rows_removed": 2,
                      "columns": [ { "column": "value", "n_missing": 1 } ] },
  "outliers": { "policy": ["flag_only"], "rule": ["iqr"],
                "columns": ["value"], "n_flagged": 3, "rows_changed": 0,
                "detail": [ { ... } ] },
  "duplicates": { "policy": ["drop_exact"], "key_columns": [["subject_id"]],
                  "n_duplicate_rows": 1, "rows_removed": 1 },
  "unexplained": [ { "what": "...", "why": "...", "where": "..." } ],
  "needs_human_confirmation": [ { "what": "...", "why": "...",
                                  "where": "...", "action": "..." } ],
  "manual_review_required": true,
  "source_notes": [ "..." ]
}
```

- `missing_values`, `outliers` and `duplicates` restate the cleaning ledger with
explicit counts per class and per column; nothing is imputed and no flagged value
is deleted silently.
- `failed_query` appears **only** when the source could not be read (missing file,
unreadable table, failing SQL), with the status, the path, the table, the query
and the exception text.
- `unexplained` lists facts the engine cannot settle from the supplied material
(a unit conflict, a comparison whose every candidate was rejected, an unreadable
source).
- `needs_human_confirmation` is 需要人工确认的环节: an undeclared unit on a continuous
column, a test substitution forced by a failed assumption check, kept extreme
values, a column above the missing ceiling, an undetermined practical
importance, a spec/case_id disagreement or an unreadable source. Every item
states `what`, `why`, `where` and the `action` a person must take. An addition
to this list never changes `status`.

### `cleaning.clean_table`

The cleaned analysis table is written to `cleaned_data.csv` and recorded as:

```jsonc
"clean_table": {
  "path": "cleaned_data.csv", "n_rows": 46, "n_columns": 9,
  "columns": ["..."], "bytes": 4100, "sha256": "...",
  "preview_rows": [ { "col": "value" } ],      // first three analysis rows
  "note": "the analysis-ready rows after the declared cleaning rules; ..."
}
```
`reproducibility.clean_table_sha256` repeats the hash, and
`reproducibility.input_files` lists every supplied data file with its sha256.

### `figure_plan`

```jsonc
"charts": [
  { "id": "fig_y_by_g", "chart": "box_strip", "rationale": "...",
    "x": "g", "y": "y", "levels": ["a", "b"], "units": "mg",
    "rendered": true, "path": "figures/fig_y_by_g.svg", "bytes": 4595,
    "sha256": "...", "n_observations": 46 }
],
"rendered_count": 7,
"renderer": "dependency-free SVG (scripts/figures.py)",
"rules": [ "...", ]
```

`rendered: false` carries `note` or `error` explaining why nothing was drawn.
Charts are produced for the descriptive blocks and for every declared
association, categorical, two-group, multi-group, paired, one-sample and
proportion comparison.  Figures are rendered by default; `--no-figures` skips
them but still writes `result.json`.

### `analysis_log.json`

```jsonc
{
  "engine": "stats.py",
  "version": "1.0.0",
  "spec_sha256": "...",
  "steps": [ { "step": "load_dataset", "status": "loaded", "path": "..." }, ... ]
}
```

Step names: `load_case`, `load_dataset`, `clean`, `descriptives`, `multiplicity`
and `figures` (which also lists the charts that were not rendered and why). When a delimited source contained
`#` comment lines the `load_dataset` step also carries `comment_lines`, and
`dataset.comment_lines` / `dataset.comments` record the count and the first five
skipped lines. The log contains no timestamps or
absolute paths, so it is byte-stable.

### `REPORT.md`

A human-readable rendering of the same numbers: status and reasons, the data
hash, the cleaning ledger, an **Exceptions and human confirmation** section
(unexplained facts and the `confirm:` items with the action each needs), the
descriptive tables, per-comparison selection candidates with rejection reasons,
statistics, adjusted p values, effect sizes, intervals and interpretations, the
multiplicity families, the pairwise post hoc table, the figure paths and the
reproducibility record with the reproduction commands.
