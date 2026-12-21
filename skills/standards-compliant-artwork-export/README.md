# Standards-compliant artwork export Skill

A text-only Skill package that exports a supplied matplotlib `make_figure()`
script to specification-driven TIFF, PDF or EPS and measures the **real written
file** in a contract-shaped preflight report.

## 1. Invocation

```bash
python3 scripts/export_artwork.py <requirements.json> <figure_script.py> <output_dir>
python3 scripts/validate_outputs.py <requirements.json> <output_dir>
```

* Three positional arguments, no dependence on the current working directory.
* `<figure_script.py>` exposes `make_figure()` returning a
  `matplotlib.figure.Figure`; it runs from its own directory so sibling imports
  and relative data reads resolve.
* `<requirements.json>` may be flat or a case wrapper (see §3).
* Exit code is 0 for every input, including fatal ones, which still write
  contract-shaped failure JSON. `--exit-code-on-failure` opts a CI caller into a
  non-zero code.

## 2. Outputs written into `<output_dir>`

| file | content |
|---|---|
| `<file_name>` exactly as the requirements name it | the artwork (TIFF, PDF or EPS; the extension is authoritative) |
| `preflight.json` | 13 metrics, each with `required`, `measured`, `pass`, `method`, `basis`; `all_pass`; `measured_file`; `source_figure`; `export`; `dependencies`; `decisions`; `unrecognised_fields`; `limitations` |
| `result.json` | outer fields `case_id`, `result`, `evidence`, `status`, `uncertainties` |

`status` is `success` when all metrics pass, `partial` when the artwork was
written but a requirement failed, `failed` when no conforming artwork could be
written (then all 13 metrics are false and no artwork is claimed).

## 3. Inputs

A UTF-8 JSON requirements file. Accepted spellings are published in
`resources/export-policy.json` → `aliases`:

* `file_name` / `filename` / `output_file` (required; the extension decides the format)
* dimensions: `physical_size` (object or `"40 x 30 mm"` string), `dimensions`,
  `size`, `size_mm|cm|in|pt` list, `width_mm`+`height_mm` (mixed units allowed),
  `width_cm`, `width_in`, `width_pt`, or `width`/`height` plus `unit`
* resolution: `dpi`, `resolution_dpi`, `resolution` (number or object), `ppi`
* colour: `color_mode`, `color_space`, `colorspace` → `RGB`, `RGBA`, `CMYK`,
  `GRAY` (aliases `grey`, `DeviceGrey`, `DeviceRGB`, …)
* compression: `LZW`, `TIFF_LZW`, `deflate`/`zip`, `jpeg`, `packbits`, `none`/`uncompressed`
* fonts: `font_family` (string or list), `embed_fonts`
* transparency: `transparent` / `transparency` (`preserve`, `flatten`, booleans)
* line width: `min_line_width_pt`; vector retention: `preserve_vector`
* content margin: `minimum_content_margin_px`
* size caps: `max_file_size_bytes|kb|mb`, `file_size_limit` (`"< 5 MB"` or object)

A case wrapper nests the technical object under `requirements`,
`technical_requirements`, `export_requirements`, `specification`, `spec` (plus
`specs`, `technical`, `figure_spec`, `output`, `case`, `params`, `parameters`,
`config`) up to four levels deep; `case_id` is inherited from an ancestor.

## 4. How the numbers are produced

`resources/metric-catalog.md` lists all 13 metrics with their basis. In short:
the exporter reopens the written file (Pillow for TIFF, `pypdf` or the built-in
PDF structural parser plus an independent render for PDF, DSC/PostScript parsing
plus a Ghostscript render for EPS) and reads tags, page box, resources,
operators, content bounds and byte size. Source-side evidence (canvas size
before/after layout, raised line widths, text extents, font resolution,
`SOURCE_DATE_EPOCH`) is measured on the real figure object and published
separately in `source_figure`.

### Colour conversion for CMYK / GRAY

A CMYK or GRAY requirement on vector output is satisfied by a **verified
conversion path that does not depend on an external tool**:

* `ghostscript-verified` - Ghostscript is present, enabled and its output passes
  the re-parse checks;
* `python-operator-rewrite` - the shipped pure-Python rewrite of the PDF
  `/Contents` colour operators (`rg`/`RG`/`g`/`G` to `k`/`K`, colour-space
  declarations to `/DeviceCMYK`) or of the PostScript `setrgbcolor`/`setgray`
  operators, leaving text, fonts, paths, vector operators and the page box
  untouched.

The exact naive formulae (RGB to CMYK with the `K = 1` edge, Rec.601 RGB to
GRAY, gray to CMYK, CMYK to GRAY), the clamp, the rounding, the selection order
and the five verification checks are published in
`resources/export-policy.json` -> `vector_color_conversion` and summarised in
`resources/export-protocol.md`. The report always says which path ran, with its
`method`, `verified` flag and `basis` (`preflight.metrics.color_mode.measured.conversion`
and `preflight.dependencies.color_conversion`). An RGB or RGBA requirement never
enters this code, so its vector artefact is byte-identical to a run with
conversion disabled.

## 5. 适用范围与限制 (applicability and limits)

Applies to: regulation-style delivery of an existing matplotlib figure to
TIFF/PDF/EPS with physical-size, resolution, colour, compression, font,
transparency, line-width, vector-retention, file-size and content-completeness
requirements.

Explicitly out of scope: analysing or redesigning scientific data (task.md §5
B1); certifying compatibility with an application that was not actually run;
recovering vector semantics or native resolution from a raster file; converting
to formats other than TIFF/PDF/EPS. EPS cannot carry live alpha, so a
preserve-transparency request for EPS is reported as failed. A CMYK or GRAY
vector requirement is converted by the shipped pure-Python operator rewrite when
Ghostscript is absent or its output does not verify, so it no longer depends on an
external tool; if neither path verifies, the colour metric is reported as failed
rather than claimed. A raster file cannot prove semantic vector line widths — the
report gives the measured source width and effective rendered pixels instead.
These limits are listed in every `result.json` as `uncertainties`.

## 6. Failure and recovery

| symptom | meaning | action |
|---|---|---|
| `status: failed`, all metrics false | no conforming artwork could be written | read `result.uncertainties` and `preflight.error`; fix the input/dependency and re-run |
| `status: partial` | artwork written, some requirement failed | read `result.result.failed_metrics`; fix through a reproducible export change |
| `preflight.unrecognised_fields` non-empty | the requirement cannot be verified by this checker | report the limitation to the user; do not claim it is satisfied |
| validator reports a mismatch | the report is not reproducible from the file | re-run the exporter; never edit `preflight.json` |

The exporter never refuses a recoverable case: a directory-shaped `file_name` is
reduced to its basename, a `format`/extension conflict resolves to the extension,
and both are recorded in `preflight.decisions`.

## 7. Reuse in a new case

1. Put the new `requirements.json` and the supplied `figure_script.py` anywhere.
2. Run the exporter with the three positional arguments.
3. Run the validator on the same arguments.
4. Read `preflight.json` for the measured values and `result.json` for the
   status, the failed metrics and the uncertainties.

Nothing in the package is specific to the four shipped examples; they exist so
that the agent can see a worked run for each outcome (all-pass TIFF, wrapped
vector PDF with sibling assets, honest partial EPS, transparent RGBA TIFF).

## 8. Self-check

```bash
python3 scripts/precheck.py          # < 1 s install diagnostic, mirror drift check
python3 scripts/self_test.py         # deterministic behavioural self-test
python3 tests/ghostscript_free_demo.py  # CMYK PDF + GRAY EPS all-pass with Ghostscript unavailable
python3 scripts/resource_guard.py    # 3x the largest shipped example
python3 scripts/ab_harness.py        # same-input A/B, labelled illustrative
python3 tests/run_tests.py           # everything, including the gap matrix and package audit
```

Dependencies: Python 3 + matplotlib (required by the supplied figure script),
Pillow (required for raster output and decoded inspection); optional `pypdf`,
PyMuPDF, Ghostscript. See `VALIDATION.md` for what was actually measured on the
packaged build and which checks could not be run on this host.
