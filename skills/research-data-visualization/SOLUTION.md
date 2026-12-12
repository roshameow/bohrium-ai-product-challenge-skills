# Research Data Visualization — Solution

## Outcome

Implemented a reusable, text-only Harbor Skill package in this challenge's `outputs/` directory. It converts actual CSV/TSV/JSON/SQLite scientific data into publication-sized figures while retaining the calculation and source evidence needed to audit each visual element.

The solution deliberately does not contain prepared organizer-case answers. At runtime the Agent reads `/input/case.json`, `/input/task.md`, the actual data dictionary/materials and `environment/resources.yaml`, then creates a case-specific plot specification and writes actual artifacts to `/app/output`.

## Core contribution: source-to-mark evidence

Most plotting workflows retain code but not an easy answer to “which source values produced this mark?” This solution emits `figure_data.csv`, a normalized ledger for plotted points, line vertices, histogram bins, correlations and PCA scores. It is paired with:

- source SHA-256, selected SQLite table and exact read-only SQL;
- raw and cleaned row counts, missing cells, exact duplicates and IQR flags;
- explicit missing/duplicate/outlier policies and change record;
- statistics and visual mappings;
- standalone figure caption defining raw points, boxes, confidence intervals, transforms and exclusions;
- editable `plot_spec.json` and copied `reproduce.py`;
- measured PNG/PDF/SVG checks and contract-aware `result.json`.

## Scientific and visual rules

`SKILL.md` requires the Agent to inspect all files before choosing a chart. It maps scientific goals to scatter, grouped raw-data distributions, unsmoothed trends, histograms, fixed-range Pearson matrices or standardized PCA. Defaults are conservative:

- no silent imputation;
- no automatic duplicate deletion;
- no outlier deletion from an IQR flag alone;
- no pie charts or unrequested dual axes;
- no causal interpretation of association;
- category encoded by Okabe–Ito color plus shape/position;
- group comparisons show raw data rather than mean-only bars;
- correlation color range fixed to −1…1 and numerically labelled;
- PCA axes report explained variance;
- 600 dpi PNG plus vector PDF/SVG by default.

## Publication-readiness guarantees

Besides scientific correctness, the export chain is made checkable:

- identical reruns produce byte-identical `figure.png`, `figure.pdf` and `figure.svg` (no wall-clock timestamps; fixed SVG id salt), so figure hashes can be compared across machines;
- the PDF contains an embedded font program (verified via a `/FontFile` stream in `quality_report.json`);
- the SVG exposes `role="img"`, `<title>` and `<desc>` for assistive technology;
- the quality report measures the palette's grayscale luminance separation and states that colour is always backed by redundant marker/position encoding.

## Runtime implementation

`scripts/viz_pipeline.py` uses Python standard-library CSV/JSON/SQLite plus NumPy and Matplotlib; SciPy and Pillow enhance inferential summaries and file inspection. It avoids pandas/seaborn to reduce environment fragility.

Commands:

```bash
python /skills/weekly-skill/scripts/viz_pipeline.py inspect \
  --input-dir /input --output /app/work/inspection

python /skills/weekly-skill/scripts/viz_pipeline.py run \
  --input-dir /input --case /input/case.json --task /input/task.md \
  --spec /app/work/plot_spec.json --output /app/output

python /skills/weekly-skill/scripts/viz_pipeline.py validate --output /app/output
```

The runner preserves `case_id`, common result fields, and named fields from the case output contract. The Skill explicitly instructs the Agent to fill any contract field whose semantics cannot be inferred generically.

## Reproducible validation

Executed:

```bash
python outputs/scripts/validate_submission.py
```

The synthetic fixture is labelled as non-organizer data. Validation passed for:

- Python syntax and full pipeline exit;
- required raster/vector/evidence artifacts;
- `case_id` and example output-contract fields;
- one missing value detected without imputation;
- one exact duplicate reported and retained under the declared policy;
- non-empty plotted-value ledger;
- deterministic cleaned data, plotted values, statistics, mapping, caption and specification across two runs;
- temporary SQLite database ingestion using a recorded read-only `SELECT` query.

Exact observed checks are in `validation/validation_report.json`. No formal benchmark score, hidden-case answer or baseline-vs-Skill gain is claimed.

## Deliverables

- `SKILL.md` — Agent runtime procedure and safety/quality gates.
- `scripts/viz_pipeline.py` — inspection, rendering, evidence and validation engine.
- `schemas/plot_spec.schema.json` — plot-spec field contract.
- `templates/plot_spec.example.json` — syntax-only example.
- `tests/fixture/*` — synthetic minimum example.
- `scripts/validate_submission.py` — reproducible package validation.
- `validation/validation_report.json` — actual validation result.
- `README.md`, `SUBMISSION.md`, `requirements.txt` — use, method, boundaries and dependencies.
- `GITHUB_URL.txt` — direct link to this anonymously accessible public Skill directory.

## Known limits

The Agent must still interpret the actual scientific request and units. Automatic plot inference is only a recovery draft. The built-in ANOVA is explicitly exploratory and does not replace a task-specific inference plan or multiplicity correction. The package does not claim experimental validity, causality, native image-detail recovery, or compatibility with software that was not actually tested.
