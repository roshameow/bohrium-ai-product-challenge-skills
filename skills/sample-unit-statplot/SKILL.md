---
name: sample-unit-statplot
description: >-
  Aggregate biological long-table measurements to the independent-biological-unit
  level (averaging technical replicates first), handle paired complete-case
  designs, compute linear or log10 geometric means with SD, SEM or t-based 95% CI,
  and export a Nature/Cell-style vector SVG, 600 dpi PNG and English caption.
  Use when raw.csv and design.json must become figure.svg, figure.png and caption.txt
  through make_plot.py; do not use it for significance testing or experimental advice.
---

# sample-unit-statplot

Turn a raw measurement long table plus an explicit experimental design into a
publication-ready statistical figure and an English caption. The bundled script
does every calculation and export deterministically; an AI agent only needs to
run it and audit its outputs.

## When to use

Use this skill when all of the following exist:

- `raw.csv`: one row per technical measurement or per biological individual,
  with group, biological-unit id, optional technical-replicate id and numeric value.
- `design.json`: declares the column names, group order, pairing, error-bar type,
  linear/log scale, y-axis title, biological unit name and figure width.
- Desired outputs: `figure.svg` (text-preserving SVG), `figure.png` (600 dpi) and
  `caption.txt` (English paragraph) in one output directory.

Do **not** use this skill to choose a new statistical test, compute p-values,
add significance letters, recommend experiments or interpret biology. It only
draws the summary defined by `design.json`.

## Package layout

| Path | Role |
|---|---|
| `SKILL.md` | This instruction file. |
| `make_plot.py` | Complete, standalone entry point; all parsing, statistics, plotting and caption logic. |
| `selftest.py` | Optional synthetic smoke test; creates temporary inputs, never ships result files. |
| `SUBMISSION.md` | Submission notes (task, design, observed checks and limitations). |

Runtime dependencies: Python 3 with `numpy`, `pandas`, `scipy`, `matplotlib`
(and `Arial` available for exact font rendering; matplotlib falls back with a
warning if Arial is absent). No network access is used.

## How to run

From the package directory, or from any other working directory with absolute
or relative paths:

```bash
python -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>
```

The script is located at the package root (`make_plot.py`), needs no arguments
beyond the three paths, creates `<output_dir>` if missing, and exits `0` after
writing exactly these files:

- `<output_dir>/figure.svg` — vector figure with editable text (`svg.fonttype = 'none'`), Arial.
- `<output_dir>/figure.png` — 600 dpi raster of the same canvas.
- `<output_dir>/caption.txt` — one English caption paragraph.

- `<output_dir>/result.json` — per-group n, center, bounds and status, echoed to stdout.
  A group with fewer than two usable units is flagged partial; do not interpret
  its zero-height graphical placeholder as an uncertainty estimate. Paired link
  IDs use a per-segment ordinal instead of disclosing subject identifiers.

Optional smoke test (uses a temporary directory and only synthetic data):

```bash
python -X utf8 selftest.py
```

## Input contract

`design.json` fields:

- `columns`: `group` (group column), `unit` (independent biological individual),
  `technical` (technical-replicate column or `null`), `value` (measurement column).
- `groups`: groups to draw, in fixed left-to-right order. Rows from other groups
  are discarded. Group strings are stripped before matching.
- `paired`: `true` keeps only individuals observed in **every** requested group;
  missing individuals are excluded across all groups. `false` treats individuals
  as independent (unit ids may repeat between groups).
- `error_bar`: `SD` (sample standard deviation, ddof = 1), `SEM`
  (SD / sqrt(n)) or `CI95` (mean ± t(0.975, n − 1) × SEM).
- `scale`: `linear` (arithmetic mean on raw values) or `log` (log10 each raw
  measurement first; aggregate technical replicates, mean, SD/SEM/CI on log10
  scale; back-transform to original units for plotting, so centre is the
  geometric mean and error bars are asymmetric on a log y-axis).
- `y_label` (used verbatim), `unit_name` (English plural biological unit for `n`),
  `width_cm` (exact figure width in cm, tolerance ±0.05 cm; height is capped at 8 cm).

`raw.csv` handling built into `make_plot.py`:

- UTF-8 with or without BOM; arbitrary column order; extra columns ignored.
- Missing values written as empty string, `NA`, `nan`, `N/A`, `null`, `none`, `-`
  (case-insensitive) are dropped; non-numeric or non-finite values are dropped.
- Group names are `strip()`-ed; stray whitespace around values/ids is stripped.
- Scientific-notation numbers are parsed as floats.
- For `scale = "log"`, non-positive measurements are treated as missing because
  log10 is undefined for them.
- Technical replicates are averaged within each `(group, unit)` pair; an
  individual whose wells are all missing contributes no data point. When
  `technical` is `null`, each individual contributes its single measurement
  (duplicate rows for the same unit are averaged).
- In paired designs, after unit aggregation, only units present in all groups
  are retained, so each group has the same `n` and every pairing line is complete.

## Step-by-step workflow for an AI agent

1. Confirm `SKILL.md`, `make_plot.py`, `raw.csv` and `design.json` exist. Read
   `design.json` and note `paired`, `error_bar`, `scale`, `columns.technical`,
   `unit_name` and `groups`.
2. Run `python -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>` with
   the actual paths (working directory does not matter). Check the exit code is 0
   and that `figure.svg`, `figure.png`, `caption.txt` exist and are non-empty.
3. Audit the figure against the returned stdout summary and `design.json`:
   - one `pts-*` marker per biological individual in each group (total per group = `n`);
   - one `mean-*` horizontal centre marker and one `err-*` vertical error line per group;
   - `pair-*` lines only when `paired` is true, count = n × (number of adjacent group pairs);
   - x tick labels follow `design.json` `groups` order with a separate `n = <integer>` row above each group;
   - SVG root width matches `width_cm` within 0.05 cm and height ≤ 8 cm;
   - PNG pixel width = round(`width_cm` / 2.54 × 600), DPI metadata ≈ 600.
4. Audit `caption.txt`: for `scale=log` it must say `geometric mean`; otherwise
   `arithmetic mean`. Exactly one of `SD`, `SEM`, `95% CI` may appear, matching
   `error_bar`. It must state that each point and `n` refer to biological
   individuals using `unit_name`; when `columns.technical` is non-null it must
   mention `technical replicates`; when `paired` is true it must describe the
   lines and exclusion of incomplete individuals.
5. Report actual output paths and the printed summary. Never claim values or
   checks that were not produced by the run.

## Plot and SVG conventions produced

- Font Arial, text 6–7 pt (within the 6–8 pt requirement), `svg.fonttype = 'none'`.
- No bars hiding points: individual data points are drawn as small filled circles
  (deterministically jittered horizontally inside the group band when unpaired;
  offset consistently by subject when paired so pairing line endpoints lie exactly on
  the points). Mean is a short horizontal line, error bar a vertical line; the
  y-axis is padded to contain all points, means and error-bar bounds.
- `gid` prefixes: `pts-<group>-<point>`, `mean-<group>`, `err-<group>`,
  `pair-<left-group>-<subject-ordinal>` (paired only). Prefix plus suffix is unique per element.
- Group labels stay horizontal when they fit the available width; otherwise they
  are rotated 90°. Sample counts sit above the matching tick, rotated only if crowded. Group labels are literal, including a declared group named NA; missing measurement codes still apply to values.
- `figure.png` is saved at 600 dpi from the same canvas with no `bbox_inches`
  trimming, so the canvas width equals `width_cm` and height stays ≤ 8 cm.
- The caption is English, UTF-8, one paragraph. It names the centre, names exactly
  one error-bar definition, defines each point and `n` in terms of `unit_name`,
  and adds technical-replicate and paired-design sentences when applicable.

## Limitations and boundaries

- No p-values, significance markers, model fitting, outlier removal, imputation
  or experimental recommendations are performed.
- Error bars require n ≥ 2 to be non-zero; for n = 1 the SD/SEM/CI half-width is 0.
- Non-positive values cannot enter a log-scale analysis; they are dropped as missing
  before aggregation.
- Extremely long group names (> 28 characters) on a narrow figure are hard-wrapped
  to keep the canvas within 8 cm height; labels of 28 characters or fewer remain
  single text elements.
- Inspect the status and bounds in `result.json` before interpreting the figure.
- If Arial is missing on the machine, matplotlib logs a font fallback warning and
  renders with its default sans-serif while the SVG still requests Arial.
