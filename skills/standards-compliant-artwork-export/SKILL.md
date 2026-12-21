---
name: standards-compliant-artwork-export
description: Export an existing matplotlib make_figure() script to specification-driven TIFF, PDF or EPS and verify the real written file with a measured preflight report. Use when exact physical size, DPI/resolution, colour mode RGB RGBA CMYK GRAY, TIFF compression, font embedding, transparency, minimum line width, vector retention, file-size caps, or content completeness, edge clipping and text loss have to be checked against a technical requirements JSON.
---

# 科研绘图·规范导出与文件检查 (standards-compliant artwork export)

Use the bundled deterministic exporter and validator instead of hand-editing a
finished file or writing measurements from memory. A figure that looks right in
the matplotlib window is not proof that the delivered file complies.

## Fixed invocation (runtime contract)

```bash
python3 <skill>/scripts/export_artwork.py <requirements.json> <figure_script.py> <output_dir>
python3 <skill>/scripts/validate_outputs.py <requirements.json> <output_dir>
```

* Exactly three positional arguments `requirements.json` then `figure_script.py`
  then `output_dir`; the exporter is independent of the current working directory.
* The supplied figure script must expose `make_figure()` returning a
  `matplotlib.figure.Figure`. It is executed from its own directory, so sibling
  imports and relative data reads work.
* The requirements file may be flat technical JSON **or** a case wrapper nesting
  it under `requirements`, `technical_requirements`, `export_requirements`,
  `specification`, `spec` (and a few more spellings) at most four levels deep.
* Each run writes exactly the artwork named by `file_name`, plus `preflight.json`
  and `result.json`, into the output directory.
* The process exits 0 for every input. A fatal input still writes
  contract-shaped failure JSON with all 13 metrics false. CI may opt into a
  non-zero code with `--exit-code-on-failure`.

If the Skill is not mounted at a fixed path, call the `export_artwork.py` that
sits beside this file and keep the same three positional arguments.

## Required outputs

1. **the artwork**, named by the requirements `file_name` including its
   extension (the extension is authoritative for the format);
2. **`preflight.json`** — every metric carries `required`, `measured`, `pass`,
   `method` and `basis`; `all_pass` is the conjunction of the metric passes;
3. **`result.json`** — outer fields `case_id`, `result`, `evidence`, `status`,
   `uncertainties`, with a non-empty `case_id`.

Never rename the artwork, never report success because `savefig` returned, and
never write a metric value from intent. Reopen the written file and read its
tags, page box, resources, operators, content bounds and byte size.

## Procedure (full detail in `resources/export-protocol.md`)

1. **Read, do not guess.** Parse the requirements, unwrap the case wrapper, and
   normalise the accepted spellings of dimensions, resolution, colour,
   compression, fonts, embedding, transparency, line width, vector retention and
   file-size caps. Basis: task.md §5 I2.
2. **Configure before figure creation.** Headless backend; `pdf.fonttype = 42`
   and `ps.fonttype = 42` for embedded fonts; `bbox_inches = None`;
   `SOURCE_DATE_EPOCH` pinned so vector output is reproducible.
3. **Create one source figure.** Exact `set_size_inches`; apply the requested
   font family; raise sub-minimum strokes; never touch data or labels
   (task.md §5 B1).
4. **Protect the canvas.** Optional subplot-only layout; the canvas is measured
   before and after and the export records `bbox_inches = null`, so a physical
   size cannot drift silently (metric `canvas_exact`, task.md §5 B3).
5. **Export by format.** TIFF: target-DPI raster render, requested Pillow mode,
   real compression and resolution tags. PDF: matplotlib vectors plus embedded
   fonts. EPS: PostScript vectors, with alpha pre-composited because PostScript
   cannot carry live alpha. When the requirement is CMYK or GRAY the colour
   conversion runs with a **verified path that needs no external tool**: compare
   `ghostscript-verified` (used only when Ghostscript is present, enabled and its
   output verifies by re-parsing) with `python-operator-rewrite` (the shipped
   pure-Python rewriting of the PDF `/Contents` colour operators and the
   PostScript `setrgbcolor`/`setgray` operators). Both formulae and the selection
   rule are published in `resources/export-policy.json` ->
   `vector_color_conversion` and in `resources/metric-catalog.md`. RGB/RGBA never
   enters this code.
6. **Measure the written file** (13 metrics, see `resources/metric-catalog.md`):
   TIFF via Pillow tags/bands; PDF via `pypdf` or the built-in structural parser
   plus an independent render; EPS via DSC/PostScript parsing plus a Ghostscript
   render. Optional renderers are never required for plain RGB output, and their
   absence is reported instead of crashed.
7. **Be honest about limits.** A raster file cannot prove semantic vector line
   widths; report the measured source width and effective pixels. No external
   application compatibility is claimed unless it was actually run. Never rewrite
   DPI tags or interpolate pixels to fake restored resolution.
8. **Validate.** Run `scripts/validate_outputs.py`; it re-measures the artefact
   independently and recomputes every metric, so a report copied from the
   requirements is rejected. Treat any failure as `partial` or `failed` and
   report it — never edit `preflight.json` to force a pass.

## Failure handling

A fatal input (missing `file_name`, missing dimensions, malformed JSON,
unsupported format, a figure script that raises or returns a non-Figure, a
missing required dependency) still writes `preflight.json` with all 13 metrics
false and `result.json` with `status: failed`, the real exception and no
artwork claim. Input oddities that can be recovered (a traversal-shaped
`file_name`, a `format` that disagrees with the extension, an RGBA colour mode
with no explicit transparency flag, an unrecognised publisher field) are
sanitised, applied and recorded in `decisions[]` / `uncertainties[]` instead of
blocking the run.

## Accepted requirement spellings

`file_name`/`filename`/`output_file`; `format`/`file_format`; dimensions via
`physical_size`, `dimensions`, `size`, `"40 x 30 mm"`, `size_mm`, `width_mm`/
`height_mm`, `width_cm`, `width_in`, `width_pt`, `width`+`height`+`unit`;
resolution via `dpi`, `resolution_dpi`, `resolution` or its `{value|dpi|x}`
object, `ppi`; colour via `color_mode`, `color_space`, `colorspace` (`RGB`,
`RGBA`, `CMYK`, `GRAY`, plus `grey`/`DeviceGrey` aliases); `compression`
(`LZW`, `TIFF_LZW`, `deflate`, `jpeg`, `packbits`, `none`, `uncompressed`);
`font_family`/`font`; `embed_fonts`; `transparent`/`transparency`
(`preserve`/`flatten`); `min_line_width_pt`; `preserve_vector`; content margin
`minimum_content_margin_px`; size caps `max_file_size_bytes|kb|mb` or
`"< 5 MB"`.

Unrecognised publisher-specific fields are retained in
`preflight.unrecognised_fields` and listed in `result.uncertainties`; they are
never silently treated as satisfied (task.md §5 B2).

## Runtime dependencies

* Required by the contract: Python 3 and matplotlib (the supplied script itself
  returns a matplotlib Figure).
* Required for TIFF and decoded/raster inspection: Pillow.
* Optional: `pypdf` (PDF structure), PyMuPDF or Ghostscript (independent
  render). Ghostscript is used for CMYK/GRAY vector conversion only when its
  output verifies; otherwise the shipped pure-Python operator rewrite runs, so a
  CMYK/GRAY case does not fail merely because Ghostscript is absent. Missing
  optional dependencies never crash plain RGB export; they turn the affected
  metric into a reported failure, and the report always names the path that ran.

## Package map

| path | role |
|---|---|
| `SKILL.md` | this procedure and the runtime contract |
| `README.md` | install, invocation, inputs/outputs, applicability, recovery, reuse, self-check |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 submission statement |
| `VALIDATION.md` | what was actually run on the packaged build, with measured numbers |
| `resources/export-policy.json` | single constant source: thresholds, aliases, modes, budgets, honesty rules |
| `resources/export-protocol.md` | step-by-step decision rules with an attributed basis |
| `resources/metric-catalog.md` | the 13 metrics: required/measured/method/basis and failure semantics |
| `scripts/export_artwork.py` | runtime entry point (export + measured preflight) |
| `scripts/validate_outputs.py` | independent re-measurement and metric recomputation |
| `scripts/precheck.py` | fast install pre-check (< 1 s), mirror-drift detection |
| `scripts/self_test.py` | deterministic behavioural self-test |
| `scripts/resource_guard.py` | 3× shipped-example resource guard |
| `scripts/ab_harness.py` | same-input A/B, labelled illustrative |
| `examples/` | four example cases with real `make_figure()` scripts and hand-written expectations |
| `tests/` | shape matrix, statement gap matrix, package audit, Ghostscript-free conversion proof, single test entry point |
| `GITHUB_URL.txt` | public directory link |
