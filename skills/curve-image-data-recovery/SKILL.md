---
name: curve-image-digitizer
description: Convert a PNG/JPG line or vertical-bar chart plus meta.json calibration into an editable SVG, a series/x/y CSV, and an honest result.json using only Python and Pillow.
---

# Curve image digitizer

Use this skill when the input is a 2-D line chart or vertical-bar chart and the
task is to recover visibly readable data and redraw it as editable vector art.
The result is a visual estimate from pixels, never the lost original
measurements. Do not use it for photographs, illustrations, or arbitrary
engineering drawings.

## Inputs

- `image`: PNG or JPG chart.
- `meta.json`: axis calibration (pixel plot bounds or pixel/value anchors),
  x scale (linear), y scale (`linear`, `log`, or `normalized`), axis labels,
  and series names, colors, types, and optional bar baselines.
- `output_dir`: empty or disposable directory for the three artifacts.

The parser accepts common aliases (`plot_bounds`, `bounds`, `x_axis`, `y_axis`,
`colour`, `label`, `chart_type`, `baseline`, nested `domain`, etc.). Explicit
pixel bounds or two or more pixel/value anchors are preferred. If they are
absent, the script infers a plot frame from long neutral spines and lowers its
confidence.

## Run

```sh
python3 digitize.py <image> <meta.json> <output_dir>
```

This exact invocation always attempts to write:

- `data.csv` — exact header `series,x,y`; one row per recovered point or visible
  bar value endpoint. On failure the file is header-only.
- `figure.svg` — editable `<text>`, `<polyline>`, `<circle>`, `<rect>`, and
  `<line>` objects. Never a raster image, data URL, base64 payload, or
  `foreignObject`.
- `result.json` — `success|partial|failed`, calibration source/confidence,
  per-series counts/confidence, warnings, uncertainty, evidence, artifacts,
  and every supplied `output_contract` field.

Then validate:

```sh
python3 validate_outputs.py <output_dir> --meta <meta.json>
```

## Evaluator workflow

1. Read `meta.json`; confirm at least one series, axis domains, and either
   explicit pixel bounds or anchors. Do not invent missing values.
2. Run `digitize.py` exactly as shown. Do not replace its output with
   hand-written data.
3. Read `result.json` first. If `success`, report the recovered series and the
   calibration source. If `partial`, report which series/gaps are uncertain.
   If `failed`, report the honest failure and keep the three artifacts.
4. Run `validate_outputs.py --meta ...`; require exit code 0.
5. If calibration failed only because bounds were absent, you may create a
   copy of the metadata with `plot.pixel_bounds` measured from the visible
   frame and rerun. Never modify the source image, never fabricate points,
   and never embed the source bitmap in the SVG.
6. Report that all values are pixel estimates with quantization and color
   uncertainty; do not claim original measurement recovery or a benchmark
   score.

## Limits and safeguards

- Declared series colors are the primary separator. Similar colors reduce
  confidence; nearly identical colors are reported as ambiguous.
- Antialiased pixels are matched by distance to the background-to-color
  segment, not by exact RGB equality.
- Small isolated series-colored components in plot corners are treated as
  probable legend swatches and excluded.
- Line gaps larger than a conservative bridge limit stay as gaps; SVG
  polylines are split instead of inventing a connection.
- Bars are redrawn from their declared or inferred baseline; positive and
  negative bars use the visible endpoint farther from that baseline, and a
  nonzero baseline is recorded rather than silently changed to zero.
- Log axes require positive endpoints. Invalid domains, unsafe paths,
  non-finite values, malformed JSON, missing series, oversized images, and
  missing Pillow all produce the three artifacts with `status: failed` and
  installation/repair guidance.

## Dependencies

Python 3.8+ and Pillow (declared in `README.md`). No numpy, scipy, OpenCV,
pandas, matplotlib, or network access is required.
