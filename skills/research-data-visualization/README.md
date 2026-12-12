# Auditable Scientific Visualization Skill

Submission package for **Research Data Visualization**.

## What it does

The Skill guides an Agent from actual CSV/TSV/JSON/SQLite input to a publication-sized figure and a reproducibility bundle. Its distinctive artifact is `figure_data.csv`: every plotted point/cell/bin is linked to source rows or named source variables, so visual marks can be checked without reverse-engineering the image.

Supported panels: scatter, raw-point + box grouped distributions, histogram, line/trend, Pearson correlation matrix, and standardized PCA score plot.

## Runtime dependencies

- Python 3.9+
- NumPy
- Matplotlib
- SciPy (optional for p-values/t critical values; descriptive output remains available)
- Pillow (optional but expected for measured PNG preflight)
- SQLite via Python standard library

No pandas or seaborn dependency is required.

## Agent call

The normal evaluator call is described in `SKILL.md`. Direct use:

```bash
python scripts/viz_pipeline.py inspect --input-dir /input --output /app/work/inspection
python scripts/viz_pipeline.py run \
  --input-dir /input --case /input/case.json --task /input/task.md \
  --spec /app/work/plot_spec.json --output /app/output
python scripts/viz_pipeline.py validate --output /app/output
```

If `--spec` is omitted, the script creates an explicit fallback specification. This is useful for recovery but is not a substitute for reading the actual task and data dictionary.

## Output bundle

`figure.{png,pdf,svg}`, `cleaned_data.csv`, `data_profile.json`, `figure_data.csv`, `statistics.json`, `visual_mapping.json`, `figure_caption.txt`, `source_manifest.json`, `plot_spec.json`, `reproduce.py`, `reproduce_command.txt`, `quality_report.json`, and contract-aware `result.json`.

## Publication and accessibility guarantees

- **Byte-reproducible exports.** PNG, PDF and SVG omit wall-clock timestamps and use a fixed SVG id salt, so an identical rerun produces identical figure bytes that can be hash-verified.
- **Embedded fonts.** PDF export uses embedded TrueType (`pdf.fonttype 42`); `quality_report.json` records a measured `/FontFile` stream check.
- **Accessible vector asset.** `figure.svg` carries `role="img"`, `<title>` and `<desc>` for assistive technology.
- **Colour is redundant, not sole.** Groups use the Okabe–Ito palette *and* marker/position encodings; the quality report records the measured grayscale luminance separation so the risk is explicit rather than assumed.

## Reproducible package validation

```bash
python scripts/validate_submission.py
```

This uses only `tests/fixture/`, a clearly labelled synthetic fixture. It does not contain or claim results for organizer cases. The report is written to `validation/validation_report.json`.

## Limits

- The Agent must choose a scientifically appropriate plot and labels from the actual task.
- The renderer does not infer causal effects or experimental validity.
- The built-in one-way ANOVA is exploratory and uncorrected; task-specific inferential requests require an explicit analysis plan.
- Font embedding beyond Matplotlib PDF TrueType settings and compatibility with untested external software are not claimed.
- `GITHUB_URL.txt` points to this public Skill directory; verify anonymous access before using it in a contest submission.
