---
name: curve-image-data-recovery
description: Recover readable line and vertical-bar chart data from a PNG/JPG image plus meta.json, and write editable data.csv, vector figure.svg, and result.json using the bundled root-level digitize.py CLI.
---

# curve-image-data-recovery

Use this skill when the user has a **2-D PNG/JPG line chart or vertical-bar chart**
and a companion `meta.json` describing axes/series, and wants the visually readable
data recovered as `series,x,y` CSV plus an editable SVG redraw.  The bundled
`digitize.py` is a complete general-purpose CLI: **run it directly**.  Do not
generate a case-specific digitizer, and do not guess or hardcode chart values.

## Edge audit

For a dark curve, compare the first and last recovered coordinates to the original crop. A short inward tick is not an observation. Review any frame-filtering warning, especially for flat readings coincident with the plot boundary or low-resolution plots. Do not extrapolate through a removed border segment or treat the axis range as recovered data coverage.

## Contract

The script lives at the package root and accepts exactly three positional arguments:

```bash
python3 -B /skills/weekly-skill/digitize.py <image> <meta.json> <output_dir>
```

It can be invoked from any current working directory.  It writes three files into
`<output_dir>`:

| file | content |
| --- | --- |
| `data.csv` | UTF-8 CSV with exact header `series,x,y`, one recovered pixel-estimate point per row |
| `figure.svg` | pure-text editable SVG: `<text>` labels/ticks/legend, `<polyline>`/`<rect>`/`<circle>` data objects |
| `result.json` | status (`success`/`partial`/`failed`), calibration evidence, per-series summaries, warnings, uncertainty, and echoed `output_contract` fields |

## Execution steps

1. Locate the real image (`.png`, `.jpg`, or `.jpeg`) and metadata (`.json`).  Read the
   metadata; keep any `case_id` / `output_contract` fields in the file (the script
   echoes them automatically).  Do not copy case data into this skill.
2. Run the three-argument command above from the harness working directory.  Use the
   already-installed Python environment; do not install packages or use the network.
3. Check the outputs:
   - `data.csv` has the exact `series,x,y` header and finite numeric rows;
   - `figure.svg` contains `<text>` and vector primitives, and contains no `<image>`,
     `data:image`, `base64`, `foreignObject`, or `<script>`;
   - `result.json` reports `status`, `calibration`, `series`, `warnings`, and
     `uncertainty`.  Read warnings rather than assuming success.
4. Report what was recovered, using `success`, `partial`, or `failed` honestly.
   Values are estimates read from pixels, not recovered original measurements.

## What the bundled digitizer handles

- **Plot bounds**: uses metadata pixel bounds when present, otherwise auto-detects
  the left/bottom (and optional top/right) axis spines from pixels, including light
  or dark grid lines, legends, and partial spine occlusion.
- **Calibration**: linear x and linear / log10 / normalized (frame-height fraction) /
  relative / percent y; accepts explicit axis min/max, domains/ranges/limits, tick
  lists (numeric or label strings), tick pixel anchors, and separate tick
  value/label/pixel arrays.  If limits are missing it matches declared tick values
  to detected tick marks.  If no numeric calibration exists it records a transparent
  low-confidence fraction fallback instead of inventing numbers.
- **Series**: declared colors as hex (`#rgb`, `#rrggbb`, `#rrggbbaa`), `rgb(...)`,
  arrays, color dicts, or common CSS/matplotlib color names (including `tab:*`, `C0`..`C9`);
  line and filled/hollow vertical bars; optional per-series baseline; multiple series
  separated by nearest-declared-color with an anti-alias/JPEG blend model.
- **Distractors**: light/medium neutral grid lines, legend swatches inside a corner,
  tick marks, and neutral axes are filtered from series masks.
- **Metadata variants**: top-level or nested (`metadata`, `meta`, `plot`, `chart`, etc.),
  series under `series`/`curves`/`datasets`/`lines`, top-level or nested axes, and
  flat keys such as `x_ticks`, `xlim`, `x_label`, `x_scale`.
- **Output SVG**: editable text for title, axis labels, ticks (preserving supplied
  tick labels), and legend; data drawn as real `<polyline>` / `<rect>` / `<circle>`
  primitives in declared colors and metadata axis ranges.

## Dependencies

Python 3 with `numpy` and `Pillow` only.  No network, OCR engine, OpenCV, or
Matplotlib is required at runtime.

## Self-test

The package includes a synthetic pixel-readback test that creates temporary charts
outside the package, runs the real three-argument CLI from an unrelated working
directory, and checks data errors and SVG editability:

```bash
python3 -B tests/selftest.py
```

## Honest limitations

- No OCR: axis numeric calibration requires metadata limits/domains or numeric tick
  values (or tick pixel anchors).  If only unlabeled pixels exist, the script emits a
  low-confidence fraction fallback and warns.
- Two series with effectively identical colors, or a curve crossed by a same-colored
  annotation, cannot be separated reliably by color.
- Very low-resolution images, heavy JPEG artifacts, semi-transparent overlaps,
  stacked bars, multi-panel/subplot figures, 3-D charts, photographs, or charts whose
  frame is not a long straight axis line may fail or need manual review.
- Legend-covered curve segments are left as gaps (not interpolated), because
  reconstructing hidden data would be guessing.
- Non-white backgrounds, colored frames that are neither neutral-dark nor long
  straight non-background lines, and rotated/sheared plots are outside reliable scope.

### Wrapper and quality check
If a separate `case.json` declares `case_id` or `output_contract`, read it before invoking the CLI. Merge those fields into a **working copy** of the metadata, keep all original chart fields and confirm the final result against the actual contract. Do not treat defaults or undeclared coordinates as observations. If calibration is missing, verify the reported fallback units and keep a partial status. When running outside an installed harness, replace the script path with the actual local package path. Legends are drawn outside the axes so that upper-right peaks remain editable and visible.

Always choose a fresh, dedicated output directory. On failure the three named outputs are replaced with a failed receipt and explicit empty placeholders to avoid leaking values from an earlier chart. Read stderr for diagnosis.
