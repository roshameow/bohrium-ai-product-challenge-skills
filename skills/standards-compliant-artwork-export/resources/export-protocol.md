# Export protocol — the steps an AI follows, with an attributed basis for every decision

This protocol is the procedure behind `SKILL.md`. Every rule cites its source:
the statement (`task.md`) or a published constant in
`resources/export-policy.json` (the single constant source). Thresholds are
never repeated here as literals — the table at the end names the keys.

## 0. One-line contract

```bash
python3 scripts/export_artwork.py <requirements.json> <figure_script.py> <output_dir>
```

* positional arguments only, independent of the current working directory
  (`runtime_contract.argv_order`, `runtime_contract.cwd_independent`);
* the supplied script exposes `make_figure()` returning a
  `matplotlib.figure.Figure` (task.md §5 I1) and is executed from its own
  directory so sibling imports and relative data reads resolve
  (`runtime_contract.figure_script_cwd`);
* the run writes the artwork named by `file_name`, `preflight.json` and
  `result.json` (task.md §3-2 P2–P4) — nothing else;
* the process exits 0 for every input. A fatal input still writes
  contract-shaped failure JSON with all metrics false
  (`runtime_contract.exit_code_on_input_failure`). A CI caller may opt into a
  non-zero code with `--exit-code-on-failure`.

## 1. Read the requirements, do not guess

1. Parse the JSON as UTF-8 (`utf-8-sig` tolerated).
2. Find the technical object: flat, or nested inside a case wrapper. The
   exporter searches breadth-first to `wrappers.max_depth` over
   `wrappers.container_keys`, accepts a list payload by taking its first object,
   and inherits `case_id` from a wrapper ancestor. The chosen path is recorded in
   `decisions[].decision = "wrapper_unwrapped"`. Basis: task.md §5 I1/I2.
3. Normalise every accepted spelling through `aliases`: dimensions
   (`physical_size`, `dimensions`, `size`, `"W x H unit"`, `width_mm`/`height_cm`/
   `width_in`/`width_pt`, `size_mm`…), resolution (`dpi`, `resolution_dpi`,
   `resolution` object, `ppi`), colour (`color_mode`, `color_space`,
   `colorspace`), compression, fonts, embedding, transparency, minimum line
   width, vector retention, content margin, file-size caps. Basis: task.md §5 I2.
4. **The extension of `file_name` is authoritative for the format** (task.md §3-2
   P2: "按配置中 file_name 字段指定名称与格式"). If an explicit `format` disagrees, the
   extension wins and the conflict is recorded (`decisions[] = format_conflict`).
   If the extension is not a supported artwork extension and no format field
   exists, the case cannot be produced → honest failure report.
5. A `file_name` containing directory parts is reduced to its basename and the
   sanitisation is recorded — the exporter never refuses and never writes outside
   the output directory (`decisions[] = file_name_sanitised`).
6. An unrecognised colour or compression value is kept verbatim so that the
   metric fails honestly instead of being coerced
   (`decisions[] = color_mode_unrecognised`).
7. `RGBA` implies "preserve transparency" (`colors.supported`: RGBA is the
   alpha-bearing mode). `EPS` forces flattening and, if preservation was
   requested, reports the transparency metric as failed (`H4`).

## 2. Configure before the figure is created

* Headless `Agg` backend.
* `pdf.fonttype = 42`, `ps.fonttype = 42` so vector output embeds TrueType
  programs (task.md §2 F3).
* `savefig.bbox = "standard"`, `savefig.pad_inches = 0`
  (`canvas.bbox_inches = null`, `canvas.tight_bbox_allowed = false`).
* `SOURCE_DATE_EPOCH` is pinned to `determinism.source_date_epoch_default` unless
  the environment already sets it. Measured on this host: without the pin,
  repeated matplotlib PDF/EPS exports differ (creation timestamp); with the pin
  they are byte-identical. TIFF is deterministic without it.

## 3. Create exactly one figure and protect the canvas

1. Import the supplied script from its own directory and call `make_figure()`
   once. A non-`Figure` return value or an exception is a fatal input → failure
   report (`H1`).
2. `fig.set_size_inches(width_in, height_in, forward=True)` — exact physical size.
3. Apply the requested font family to every `Text` artist; resolve each requested
   family against the real font manager and record failures.
4. Raise positive stroke widths below `min_line_width_pt` on `Line2D`, `Patch`
   and `Collection` artists and count the changes
   (`source_figure.line_widths_raised`). Data, labels and scientific content are
   never touched (task.md §5 B1).
5. For formats without live alpha, pre-composite artist colours onto the
   background (`flattened_alpha_artists`).
6. Optional subplot-only `tight_layout(pad=max(layout_pad, canvas.layout_pad_minimum))`.
   Layout never resizes the figure: the canvas is measured before and after and
   `canvas_unchanged_by_layout` is published.
7. Draw, then measure on the real figure object: canvas size, text extents that
   cross the canvas edge (source-side signal only), minimum stroke width.

## 4. Export by format

| format | pipeline | what is real |
|---|---|---|
| TIFF | render at the target DPI, convert to the requested Pillow mode, encode with the mapped `compressions.tiff_encoder`, write real resolution tags | pixels, tags, compression tag |
| PDF | matplotlib vector output with `pdf.fonttype = 42`, then the colour-conversion selection (below) when `color_mode` is CMYK/GRAY | page box, content stream, fonts, operators |
| EPS | PostScript vector output with `ps.fonttype = 42`, alpha pre-composited, then the colour-conversion selection (below); the page DSC is restored afterwards so the requested physical size stays authoritative | DSC box, operators, font program |

### Colour conversion for CMYK / GRAY (no external tool required)

The conversion path is chosen at runtime and published per metric
(`preflight.metrics.color_mode.measured.conversion`) and in
`preflight.dependencies.color_conversion`:

1. **`ghostscript-verified`** - if Ghostscript is present and enabled
   (`dependencies.ghostscript_allowed` / the published switch
   `ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT`), run it, then **verify** the result by
   re-parsing the written file. Only a verified conversion is used.
2. **`python-operator-rewrite`** - otherwise the dependency-free rewrite runs:
   * **PDF**: the `/Contents` streams referenced by each page object are
     tokenised and the colour operators are rewritten in place
     (`R G B rg` to `C M Y K k`, `R G B RG` to `C M Y K K`, `g`/`G` to
     `k`/`K`, and `/DeviceRGB cs|CS` to `/DeviceCMYK cs|CS`; for GRAY,
     `rg`/`RG` to `g`/`G`, `k`/`K` to `g`/`G`, and `/DeviceGray`). Strings, hex
     strings, text operators, paths, fonts, resources, page boxes and inline
     image data are never reinterpreted; the `/Length` object and the classic
     `xref`/`startxref` offsets are repaired so the file stays strictly valid.
   * **EPS**: line-anchored rewriting of the plain-text body
     (`R G B setrgbcolor` to `C M Y K setcmykcolor` for CMYK, to `v setgray` for
     GRAY; `v setgray` to `0 0 0 K setcmykcolor` for CMYK), with `%%BeginFont`,
     `%%BeginData` and `%%BeginBinary` sections left untouched, so font
     programmes, the `%%BoundingBox` and the vector body survive.

Published naive formulae (`resources/export-policy.json` ->
`vector_color_conversion.formulae`, device-space, no ICC profile, no ink limit):

| conversion | formula |
|---|---|
| RGB -> CMYK | `K = 1 - max(R,G,B)`; if `K >= 1 - 1e-12` then `C = M = Y = 0, K = 1`; else `C = (1-R-K)/(1-K)`, `M = (1-G-K)/(1-K)`, `Y = (1-B-K)/(1-K)` |
| RGB -> GRAY | `v = 0.299*R + 0.587*G + 0.114*B` (Rec.601 luma) |
| gray -> CMYK | `C = M = Y = 0`, `K = 1 - v` |
| CMYK -> GRAY | `v = 1 - min(1, C+K, M+K, Y+K)` |

Every value is clamped to 0..1 and rounded to six digits.

Verification of both paths (all must hold before the converted file becomes the
artwork): the file is readable, the page box/DSC size is unchanged, the target
colour space is present and the competing space is absent, font embedding is not
lost, and vector content is not lost. If neither path verifies, the unconverted
matplotlib file is kept and `color_mode` is reported as failed (`H7`). A
**RGB or RGBA** requirement never enters this code at all, so the vector artefact
is byte-identical to a run with conversion disabled (`H8`).

Post-conversion is recorded in `export.postprocess` (attempts, tool, argv tail,
return code, stderr tail, the verification checks, and the selected `method`),
and `preflight.dependencies.color_conversion` names the path that ran
(`selected_method`, `ghostscript_present`, `ghostscript_used_for_conversion`,
`pure_python_rewrite_available`). No conversion is claimed unless its own
verification passed (`H7`); RGB/RGBA never enters this code (`H8`).

A raster render whose pixel dimensions differ from the requested size by more
than `tolerances.raster_pixel_rounding_max_px` is a fatal input: the report is
written with all metrics false and the message states that relabelling or
upscaling would be a fabricated restoration (`H3`).

## 5. Measure the written file

`inspect_output` reopens the file (see `resources/metric-catalog.md` for the
13 metrics):

* TIFF: `verify()`, then decode; tags, mode, compression, alpha band, pixel
  dimensions, effective inches, content bounding box and margins.
* PDF: `pypdf` when importable, otherwise a built-in structural parser
  (header/EOF, page box, streams with Flate decoding, `/BaseFont`, embedded
  font programmes, image XObjects, `w`/colour operators, `/SMask`), plus the
  native `Width×Height` of every raster XObject and an independent render
  (PyMuPDF, else Ghostscript) at `min(dpi, 300)`.
* EPS: DSC `BoundingBox`/`HiResBoundingBox`, `setlinewidth`, colour operator
  counts, font program markers, vector operator count, plus a Ghostscript render
  with `-dEPSCrop`.
* Every format: `stat` size, content bounding box (alpha band only when the
  render really has a transparent background, otherwise a difference against the
  real corner pixel), margins, channel extrema.

A source text extent is only called clipping when the written file corroborates
it (the render's content margin on that same edge is ≤ 1 px). Otherwise it is
listed as a dormant extent that matplotlib never painted — tick labels outside
the view interval behave exactly like that. Basis: task.md §2 F2.

## 6. Decide the status

* all 13 metrics pass → `status: success`, `all_pass: true`;
* artwork written but at least one metric fails → `status: partial`,
  `all_pass: false`, `result.result.failed_metrics` lists them;
* no artwork could be written (missing requirement, malformed JSON, figure
  raised, dependency missing) → `status: failed`, `all_pass: false`, all 13
  metrics false, `result.result.artifacts: []`.

`preflight.all_pass` is authoritative (task.md §3-2 P3).

## 7. Validate, then report

```bash
python3 scripts/validate_outputs.py <requirements.json> <output_dir>
```

The validator re-measures the artefact from scratch and re-computes every metric
from the re-measured values, so a report whose numbers were written from intent
is rejected. It is a diagnostic: a failure never becomes a blocking gate in the
export path — the agent reports what failed and why.

## 8. What the Skill will not do

* It does not invent measurements, benchmark scores or external-software
  compatibility (`H1`, `H2`).
* It does not relabel DPI tags or interpolate pixels to fake native resolution
  (`H3`).
* It does not claim EPS can preserve live alpha (`H4`).* It does not claim a semantic vector line width from raster pixels (`H5`).
* It does not analyse data or redesign the scientific content (task.md §5 B1).

## Thresholds — where each one is published

| key in `resources/export-policy.json` | what it governs |
|---|---|
| `tolerances.physical_size_in_absolute` / `_from_dpi` / `_max` | physical-size tolerance (never more than one pixel at the requested DPI) |
| `tolerances.dpi_absolute` | TIFF resolution tag tolerance |
| `tolerances.vector_page_in_absolute` | vector page-box tolerance |
| `tolerances.line_width_pt_epsilon` | stroke-width comparison epsilon |
| `tolerances.raster_pixel_rounding_max_px` | allowed ±px render rounding before a raster is rejected |
| `tolerances.text_edge_crossing_px` | source extent crossing that counts as clipping evidence |
| `tolerances.content_bbox_near_transparent_alpha_max`, `..._min_transparent_fraction` | when a render counts as transparent-background |
| `canvas.layout_pad_default`, `canvas.layout_pad_minimum`, `canvas.savefig_pad_inches`, `canvas.bbox_inches`, `canvas.tight_bbox_allowed` | layout and page-box behaviour |
| `determinism.source_date_epoch_default`, `determinism.source_date_epoch_env` | reproducible vector bytes |
| `budgets.precheck_milliseconds`, `budgets.exporter_wall_seconds_per_case`, `budgets.resource_guard_*` | timing and memory budgets of the shipped tests |
| `margins.default_minimum_content_margin_px` | default content margin |
| `formats.*`, `colors.*`, `compressions.*`, `aliases.*`, `wrappers.*` | accepted values and spellings |
| `status.*`, `preflight_contract.*`, `result_contract.*` | report contract |
| `vector_color_conversion.*` | colour-conversion targets, the `never_for` RGB/RGBA rule, container-specific operator lists, the published RGB->CMYK / RGB->GRAY / gray->CMYK / CMYK->GRAY formulae (including the `K = 1` edge), the rounding and clamp, and the selection rule with its verification checks and disable switch |
| `honesty[]` | H1-H8 honesty rules |

`scripts/precheck.py` compares the exporter's embedded `POLICY_MIRROR` with this
file on every mirrored path, so a threshold cannot drift between the published
policy and the code.
