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
`contract_mapping.json` and left null. A null field is **disclosed** in
`status.disclosures`; it only downgrades the run to `partial` when the field is
required *and* declared with a numeric/boolean type, because no computed value
may be invented.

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
`contract_mapping.json`, and records the gap in `status.disclosures` (the run
stays `complete`, because the whole analysis is still present).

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
`reproducibility`, `interpretation`, `uncertainty`, `exceptions`, `code`,
`environment`.

`reproducibility` also carries `engine`, `engine_version`, `dataset_status`,
`input_files` (path/size/sha256 of every data file), `clean_table_sha256`,
`reproduce_commands` (the exact four CLI invocations) and `figures`
(`written` / `not_rendered`). The `quality_and_reproduction_evidence` block
also includes the raw `dataset` snapshot record, `code` and `environment`
(Python version, implementation, platform, seed, bootstrap).

The `status` object has four parts: `state` (`complete` | `partial` | `refused`),
`reasons` (why the run is `partial`/`refused`), `disclosures` (every non-fatal
limitation — refused comparisons, cleaning warnings, a spec/case_id
disagreement, unmapped contract names) and the engine name/version. A
`disclosures` entry never changes `state`; it is how a limitation stays visible
without downgrading a deliverable that is otherwise complete.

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

A human-readable rendering of the same numbers: status, reasons and disclosed
limitations, the data hash, the cleaning ledger, the descriptive tables,
per-comparison selection candidates with rejection reasons, statistics, adjusted
p values, effect sizes, intervals and interpretations, the multiplicity
families, the figure plan and the reproducibility record.
