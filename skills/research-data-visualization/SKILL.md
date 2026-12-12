---
name: auditable-scientific-visualization
description: Create publication-sized scientific figures from CSV, TSV, JSON, or SQLite data while preserving cleaning rules, plotted values, statistics, captions, source hashes, and measured output checks. Use for research data visualization, grouped comparisons, trends, correlations, PCA, or database-backed plotting when results must be reproducible and auditable.
---

# Auditable Scientific Visualization

Turn the actual case data into a usable figure **and** a source-to-figure evidence bundle. Never answer with only chart advice.

## Runtime paths

- Read `/input/case.json`, `/input/task.md`, all supplied data files, and `/input/environment/resources.yaml` if present.
- Work in `/app/work`.
- Write final artifacts to `/app/output`.
- The helper is `/skills/weekly-skill/scripts/viz_pipeline.py`.

## Required workflow

### 1. Read the task and contract before touching data

Read the complete task and `case.json`. Record:

- `case_id` and every field named by `output_contract`;
- scientific question and comparison/trend/distribution/correlation goal;
- data dictionary, units, requested variables, grouping/order, target format and dimensions;
- whether the task requests a SQL query, significance test, error bars, log scale, fixed color range, panel labels, or a particular output filename.

Actual files are authoritative. Do not infer scientific facts from filenames or dataset labels.

### 2. Inspect all candidate data

Run:

```bash
mkdir -p /app/work/inspection /app/output
python /skills/weekly-skill/scripts/viz_pipeline.py inspect \
  --input-dir /input --output /app/work/inspection
```

Read `/app/work/inspection/inspection.json`. Confirm the chosen file/table, row count, columns, inferred types, missing cells and duplicates against the data dictionary. If CSV and SQLite copies coexist, follow the task; for a database task use a read-only `SELECT`/`WITH` query and record it exactly.

### 3. Write a task-specific plot specification

Create `/app/work/plot_spec.json` from the task, not from a canned dataset answer. Use `schemas/plot_spec.schema.json` as the field reference and `templates/plot_spec.example.json` only as syntax.

Selection rules:

- continuous × continuous relationship → `scatter`; add regression only if requested or scientifically useful, never imply causality;
- continuous outcome × unordered group → `grouped_distribution` so raw observations remain visible; use box + points plus the task-defined `mean_ci95`, `mean_sd`, or `mean_se` error bar rather than a mean-only bar;
- time/order × continuous → `line`, sorted within group, with no unrequested smoothing;
- multivariable association → `correlation` with a fixed −1…1 color scale and numeric cell labels;
- high-dimensional class structure → `pca`, z-standardized, with explained variance on axis labels;
- one continuous distribution → `histogram` with a data-driven bin rule.

Encoding rules:

- encode categories redundantly by color **and** shape/position;
- use the Okabe–Ito color-blind-friendly palette supplied by the renderer;
- do not use pie/donut charts for unordered comparisons;
- do not use dual y-axes unless the task explicitly requires them and the relationship is defensible;
- do not truncate a bar baseline; prefer raw-data plots for group comparison;
- use log axes only when explicitly justified, and state the transform in labels/caption;
- preserve requested group order and units in explicit `x_label`/`y_label` fields;
- keep at most 12 variables in a correlation panel; split or select justified variables instead of making unreadable labels.

Cleaning rules:

- default `missing_policy` is `complete_cases_per_panel`; never impute silently;
- default `duplicate_policy` is `keep`; drop exact duplicates only if the task/data dictionary defines them as duplicate records;
- default `outlier_policy` is `keep`; do not delete IQR-flagged values merely because they are extreme;
- never overwrite the source.

Use `group_order` when the task defines category order. Set `significance` only when inferential annotation is explicitly requested and Welch pairwise comparisons are appropriate; the renderer records two-sided tests and Holm adjustment in `statistics.json`. If another statistical method is required, calculate it in a separate script, save the exact code/result, and only add a visual annotation when the test, comparison family and correction are fully specified. Do not turn a descriptive benchmark into an unsupported hypothesis test.

### 4. Render the actual deliverables

```bash
python /skills/weekly-skill/scripts/viz_pipeline.py run \
  --input-dir /input \
  --case /input/case.json \
  --task /input/task.md \
  --spec /app/work/plot_spec.json \
  --output /app/output
```

The renderer supports CSV/TSV/JSON and real SQLite databases. It produces:

- `figure.png` (default 600 dpi), `figure.pdf` and `figure.svg`;
- `cleaned_data.csv` and `data_profile.json`;
- `figure_data.csv`, linking plotted marks to source-row numbers;
- `statistics.json`, `visual_mapping.json`, and `figure_caption.txt`;
- `source_manifest.json`, `plot_spec.json`, `reproduce.py`, and `reproduce_command.txt`;
- `quality_report.json` based on the real files;
- `result.json` with case status, sources, uncertainty, change record and artifacts.

### 5. Inspect, correct, and validate

Do not stop because the command returned zero.

1. Open/read the rendered PNG with an available image inspection tool. Check clipping, overlaps, tiny labels, legend/series correspondence, units, panel letters and colorbar range.
2. Compare at least three plotted values in `figure_data.csv` with source rows or the SQL result.
3. Check every number/definition in `figure_caption.txt` against `plot_spec.json` and `statistics.json`.
4. Run:

```bash
python /skills/weekly-skill/scripts/viz_pipeline.py validate --output /app/output
```

5. If any check fails, fix the specification or data selection and rerun. Never edit the PNG by hand.
6. Review the measured export checks in `quality_report.json`: PNG/PDF/SVG dimensions and dpi, PDF embedded-font stream, SVG accessibility metadata, and grayscale/redundant colour encoding. Figure bytes should match a rerun.
7. Open `result.json`; preserve **all** original output-contract fields. Fill any contract field the generic runner could not infer. Use honest `partial`/`failed` status where appropriate.

## Minimum completion standard

A successful case has a readable figure, plotting code/specification, standalone caption, source hash/query, cleaned table, plotted-value ledger, statistics, measured file checks, explicit missing/duplicate/outlier policy, uncertainty, and a contract-complete `result.json`.

A partial case must identify exactly what is absent or unverifiable. If data, required fields, fonts, permissions, or export support are missing, do not fabricate success.

## Boundaries

This Skill does not redesign experiments, invent missing measurements, establish causal claims, choose a hypothesis after seeing significance, or claim compatibility with software that was not actually tested. PCA is descriptive. Automatically inferred plots are fallback drafts and require task-specific review.
