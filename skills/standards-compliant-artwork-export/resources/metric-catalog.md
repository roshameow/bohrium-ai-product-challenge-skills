# Metric catalogue — 13 measured metrics and their attributed basis

Every preflight metric is an object with the five fields published in
`resources/export-policy.json` → `preflight_contract.metric_fields`:

```json
{ "required": <the requirement>, "measured": <what was actually read>,
  "pass": <boolean>, "method": <how it was read>, "basis": <why it is required> }
```

`all_pass` is the conjunction of the 13 `pass` values. A metric that cannot be
measured because a dependency is absent is reported `pass: false` together with
the dependency name — never as success (`H1`, `H2`).

| # | metric | required from | measured from (always the written file or the real figure object) | method | basis |
|---|---|---|---|---|---|
| 1 | `format` | `file_name` extension / `format` | magic bytes + container parser of the written file | file parser | task.md §2 F1 |
| 2 | `readable` | `true` | Pillow decode for TIFF; page box + content stream for PDF/EPS; optional independent render | reopen and parse | task.md §2 F2 |
| 3 | `physical_size` | width/height/unit | TIFF resolution tags + pixel count; PDF `MediaBox`; EPS `BoundingBox` | container geometry | task.md §2 F1 |
| 4 | `resolution` | `dpi`/`resolution`/`ppi` | TIFF resolution tags; for vector output a real DPI render of the written file compared with the expected pixel count, plus native `Width×Height` of every raster XObject | tags, then render + raster XObject dimensions | task.md §2 F1/F3 |
| 5 | `color_mode` | `color_mode`/`color_space`/`colorspace` | Pillow image mode; parsed PDF operators (`rg`/`RG`/`k`/`K`/`g`/`G`) and conversion markers; EPS `setrgbcolor`/`setcmykcolor`/`setgray` counts; plus the conversion method that ran (`ghostscript-verified`, `python-operator-rewrite`, or none) with its verification checks | decoded mode or parsed colour operators, after the conversion path was verified by re-parsing the written file | task.md §2 F1 + policy `vector_color_conversion.selection` |
| 6 | `compression` | `compression` | TIFF `Compression` tag | TIFF tag; vector compression is reported, not asserted | task.md §2 F1 |
| 7 | `fonts` | `font_family`, `embed_fonts` | font resolution against the real font manager; PDF `FontDescriptor` `/FontFile`,`/FontFile2`,`/FontFile3`; EPS `%%BeginFont`, `/FontType 42`, `/sfnts` | font resource inspection | task.md §2 F3 |
| 8 | `transparency` | `transparency`/`transparent` | TIFF alpha band; `/SMask` or `/Transparency` in the written vector file | decoded band or vector resources | task.md §2 F3 |
| 9 | `line_width` | `min_line_width_pt` | measured stroke widths in the written PDF/EPS (`w`, `setlinewidth`); for raster output the measured source figure widths and their effective pixels | parsed vector operators; source widths for raster | task.md §2 F1 + §5 B3 |
| 10 | `file_size` | `max_file_size_bytes`/`kb`/`mb` | filesystem `stat` of the written file | stat | task.md §2 F1 |
| 11 | `vector_integrity` | `preserve_vector`/`vector_required` | PDF content-stream length and image XObject count; EPS `moveto`/`lineto`/`curveto`/`stroke`/`fill` operator counts | content-stream and PostScript parsing | task.md §2 F3 |
| 12 | `content_complete` | `true` + `minimum_content_margin_px` | content bounding box and margins of the decoded/rendered written file, source renderer text extents, captured missing-glyph warnings | rendered pixel bounds + source extents | task.md §2 F2 |
| 13 | `canvas_exact` | requested physical size | figure canvas size measured before/after layout plus the page box of the written file; the export path records `bbox_inches = null` | in-process canvas measurement + written-file page box | task.md §2 F1 + §5 B3 |

## Honesty rules (`resources/export-policy.json` → `honesty`)

| id | rule | basis |
|---|---|---|
| H1 | No metric value may be asserted from intent; every value is read back from the written file or measured on the real source figure and labelled with its method. | task.md §2 F4 |
| H2 | Never claim that an external application verified or is compatible with the artwork unless that application was actually run; the report records which renderer really ran. | task.md §5 B2 |
| H3 | Never claim restored native high-resolution detail: native pixel sizes are stated, and DPI tags are never rewritten and pixels never interpolated to fake resolution. | task.md §5 B3 |
| H4 | EPS cannot preserve live alpha: a preserve-transparency request for EPS is reported as failed. | task.md §2 F3 |
| H5 | A raster file cannot prove semantic vector line widths; the report gives the measured source width and effective rendered pixels and says so. | task.md §2 F1 + §5 B3 |
| H7 | A colour conversion is claimed only for the path that actually ran and verified; Ghostscript is never reported as having run when it did not, and an unverified conversion keeps the unconverted file with `color_mode` failed. | task.md §2 F4; §5 B2 |
| H8 | An RGB/RGBA requirement never triggers a colour rewrite: vector artefacts are byte-identical to a run with conversion disabled. | task.md §2 F1; §5 I4 |
| H6 | The package never writes credentials, tokens, account data or API keys. | task.md §3-3 凭证 |

## What each failure means

| situation | report | what the agent must do |
|---|---|---|
| dependency missing (matplotlib, Pillow) | every unmeasurable metric `false`, `status: failed`, dependency named | report honestly; install the dependency only if the runtime allows it |
| neither conversion path verifies for a CMYK/GRAY vector request | artwork written, `color_mode` `false`, `export.postprocess` lists every attempt with its return code and the failing verification check | report honestly; the artwork is never relabelled as converted |
| EPS asked to preserve alpha | artwork written, `transparency` `false`, note "EPS cannot preserve live alpha" | report honestly; ask for `flatten` if the case allows it |
| TIFF asked to retain vectors | artwork written, `vector_integrity` `false`, reason stated | report honestly; a raster container cannot retain vectors |
| content outside the canvas confirmed by the render | `content_complete` `false` with the confirmed clipping entries | fix the layout through a reproducible export change, never by editing `preflight.json` |
| unrecognised publisher field | retained in `unrecognised_fields` and listed in `uncertainties` | state the limitation; do not treat it as satisfied |
| raster pixels differ from the requested size by more than one pixel | fatal: report written with all metrics false and the reason | investigate the DPI/size mismatch instead of upscaling the raster (`H3`) |

## Source-side evidence that cannot be re-measured later

The validator re-measures the **file** independently but cannot observe the
in-process figure again. These values are therefore cross-checked for internal
consistency only, and are always published in `source_figure`:

* canvas size before/after layout and whether layout changed it;
* how many sub-minimum strokes were raised;
* text extents that cross the canvas edge (source-side signal, corroborated by
  the render);
* font resolution results and the applied `SOURCE_DATE_EPOCH`.
