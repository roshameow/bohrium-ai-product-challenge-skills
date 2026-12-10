# Curve image digitizer — S05

A compact, text-only Skill package that turns a PNG/JPG line or vertical-bar
chart plus `meta.json` into:

- `data.csv` with the exact header `series,x,y`
- `figure.svg` with real editable SVG text and vector primitives
- `result.json` with status, calibration evidence, per-series confidence,
  warnings, uncertainty, artifacts, and preserved `output_contract` fields

Recovered numbers are visual estimates of the raster image, not recovered
original measurements. The source bitmap is never embedded in the SVG.

## Requirements

- Python 3.8 or newer
- **Pillow** (the only third-party dependency)

```sh
python3 -m pip install Pillow
```

The script imports Pillow lazily. If Pillow is unavailable, it still writes
all three artifacts with `status: failed` and installation guidance. It does
not require numpy, scipy, OpenCV, pandas, matplotlib, or network access.

## Usage

```sh
python3 digitize.py <image> <meta.json> <output_dir>
python3 validate_outputs.py <output_dir> --meta <meta.json>
```

Input images are limited to 5000 px on a side. Output files are fixed names
inside the requested directory; paths are never taken from metadata.

## Metadata

Canonical form (see `examples/`):

```json
{
  "title": "Example",
  "plot": {
    "pixel_bounds": {"left": 90, "top": 60, "right": 590, "bottom": 420},
    "x": {"scale": "linear", "min": 0, "max": 10, "label": "Time", "unit": "s"},
    "y": {"scale": "log", "min": 0.1, "max": 1000, "label": "Signal"}
  },
  "series": [
    {"name": "Control", "type": "line", "color": "#d62728", "width": 2},
    {"name": "Bars", "type": "bar", "color": "#2ca02c", "baseline": 0.1}
  ],
  "output_contract": {"task_id": "supplied-value", "custom_field": 42}
}
```

Accepted variations include `plot_bounds`/`bounds`/`plot_area`, `x_axis`/
`y_axis`, `colour`/`hex`/RGB arrays, `chart_type`/`kind`, nested `domain`,
`pixel_anchors`/`ticks` with pixel/value pairs, and normalized pixel fractions.
`output_contract` may be a direct value mapping, a list of field names, or a
JSON-Schema-like object with `required`/`properties`; declared fields are kept
at the result top level without replacing the digitizer's safety fields.
Explicit bounds or at least two anchors per axis are preferred; otherwise a
plot frame is inferred from long neutral spines.

## Package layout

| Path | Purpose |
| --- | --- |
| `SKILL.md` | Executable workflow for the evaluator agent |
| `SUBMISSION.md` | Required 好任务 / 好作品 / 好效果 write-up |
| `digitize.py` | Runtime entry point |
| `validate_outputs.py` | Runtime artifact validator |
| `validate_package.py` | Text-only package validator |
| `schemas/` | Canonical metadata and result JSON Schemas |
| `examples/` | Linear lines, log lines, normalized bars |
| `tests/test_digitize.py` | End-to-end tests; images are generated only in temp dirs |

## Algorithm summary

1. Parse metadata aliases defensively; reject non-finite/invalid values.
2. Use explicit pixel bounds/anchors, or infer a frame from long neutral
   horizontal/vertical spines. Low confidence yields `partial` or `failed`.
3. Estimate background and classify pixels by antialias-aware distance to the
   declared series colors, tracking ambiguity.
4. Exclude explicit or probable corner legend swatches.
5. For lines, choose a per-column centerline with continuity, bridge only
   short gaps, and split long gaps. For bars, find filled components and take
   center x plus the visible endpoint farther from the calibrated baseline,
   so both positive and negative bars remain valid.
6. Convert pixels with linear, log, or normalized y calibration; record
   quantization and calibration uncertainty.
7. Emit CSV, editable SVG, and result JSON; failures still emit header-only
   CSV and an explanatory editable SVG.

## Validation and tests

```sh
python3 -m py_compile digitize.py validate_outputs.py validate_package.py tests/test_digitize.py
python3 -m unittest discover -s tests -v
python3 validate_package.py
```

Fourteen tests create synthetic PNG/JPG images only in temporary directories.
They cover multiple linear lines, JPEG compression, a logarithmic line,
normalized bars with a nonzero baseline, positive/negative bars, inferred
frames, legend contamination, direct/list/schema-style output contracts,
invalid log domains, malformed metadata, and a missing-Pillow safe-failure
path.

## Limits

- Declared colors are the primary series separator; near-identical colors are
  ambiguous and only partially separated.
- Overlapping curves, very thin marks, dense gridlines, and heavy compression
  artifacts reduce accuracy.
- Axis tick labels are redrawn from metadata, not OCR-recovered.
- Only the chart types above are supported. Photographs, illustrations, and
  complex engineering drawings are out of scope.
- The SVG is an editable visual reconstruction, not the original plotting
  file; it does not restore hidden or lost measurements.

## Public directory

`GITHUB_URL.txt` points to this published Skill directory. Anonymous access must be verified before using the link in a contest submission.
