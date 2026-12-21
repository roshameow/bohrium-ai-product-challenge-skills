# Export protocol — decision rules and tolerances

Published thresholds and rules behind `out/export_artwork.py`. Everything here
is measured on the **written** file; nothing is inferred from matplotlib
settings or copied from the requirement.

## 1. Format

| target | how it is produced | how it is verified |
|---|---|---|
| TIFF | rendered at the required DPI into a lossless PNG, flattened on white if needed, converted to the requested colour mode, saved as a single-page TIFF with resolution tags and LZW when asked | file signature (`II*\0` / `MM\0*`), Pillow mode, `n_frames == 1`, tags 282/283, tag 259, `cmode` + `alpha` channel |
| PDF | matplotlib vector backend, `dpi=required`, `bbox_inches=None`, `pad_inches=0` | `%PDF` signature, PyMuPDF `page_count == 1`, MediaBox in mm |
| EPS | matplotlib PostScript backend, `ps.fonttype=42` | `%!PS-Adobe ... EPSF`, `%%HiResBoundingBox` (preferred) or `%%BoundingBox` |

`format` passes only when the real signature matches **and** the file is single
page/frame.

## 2. Physical size

* `width_mm`: `|measured - required| <= 0.5 mm`.
* `height_mm`: `measured <= max_height_mm + 0.01 mm` (the slack absorbs page-box
  rounding; a real overflow is orders of magnitude larger).
* Canvas: `width = width_mm`; `height = width*(H0/W0)` while that fits the cap,
  otherwise `height = max_height_mm` (0.01 mm safety margin).
* Raster sizes: TIFF mm is derived from real pixels + the real resolution tag.
* Vector sizes: PDF MediaBox / EPS bounding box in points → mm.

## 3. Clipping

`tight_layout` is re-run after resizing and the figure's tight bounding box is
compared with the canvas. If it does not fit, the fonts are scaled down in 12
steps (1.00 → 0.50) and the layout is retried; the applied factor is recorded in
`result.json.result.layout.font_scale`. If even 0.50× does not fit, the export
continues and `result.layout.clipped` is `true` plus an uncertainty note —
never silently.

## 4. Allowed adjustments (nothing else is touched)

* stroke widths raised to `min_line_width_pt` (only widths `> 0` are raised; a
  `lw=0` line stays unstroked);
* semi-transparent colours composited onto white with the contract formula
  `c_out = alpha * c + (1 - alpha) * 1.0`, then alpha cleared;
* text converted to vector paths for `fonts: "outline"`;
* re-layout/font scaling as above;
* raster interpolation is left to matplotlib.

## 5. Font rules

| `fonts` | required in the file | how it is verified |
|---|---|---|
| `embed` | at least one embedded font program, text still extractable/searchable, **no Type 3** | PyMuPDF `get_fonts()` + `extract_font()` (PDF), `/FontType 42`/true-type prolog markers outside the PPR fallback block (EPS) |
| `outline` | no font programs and no text-showing operators | `get_fonts()` empty + no extractable text (PDF); no real `/FontType` definition and no `glyphshow`/`show` (EPS) |

matplotlib defaults to Type 3 in both the PDF and the PS backend, so
`pdf.fonttype = ps.fonttype = 42` is forced for **every** run.

EPS caveat: PostScript text *searchability* cannot be verified with the allowed
libraries (PyMuPDF cannot open EPS); the report states this as an uncertainty
rather than claiming it.

## 6. Line width

| format | measurement |
|---|---|
| PDF | minimum `width` over all PyMuPDF `get_drawings()` entries whose type is a stroke (`s` / `fs`) with `width > 0` |
| EPS | minimum positive operand of every `setlinewidth` operator; path operators prove vector content is present |

Pass: `measured >= required - 0.001 pt`. When a file contains no stroked vector
line at all, `min_line_width_pt` is `"none"` and passes only if vector content
exists at all; a fully rasterised file reports `"no vector content"` and fails.

## 7. Transparency

Triggered by `transparency_allowed == false`.

| format | failing evidence |
|---|---|
| TIFF | Pillow mode carries alpha (`RGBA`/`LA`/`PA`), or an image `transparency` entry |
| PDF | any ExtGState `ca` or `CA` strictly inside (0,1), any `/SMask`, any `/S /Transparency` group |

EPS has no alpha in PostScript; flattening happens before saving so the
PostScript colours already match the white-composited appearance.

## 8. File size

`bytes <= max_file_size_mb * 1024 * 1024` (1 MB = 1024×1024). The comparison
uses the exact byte count; the reported `measured` is rounded MB.

## 9. DPI of embedded rasters (PDF/EPS)

matplotlib resamples `imshow`/colour-bar rasters to the **save DPI**; the
exporter therefore saves vector formats with `dpi = required` and then measures
the *effective* resolution of each embedded image as
`min(pixels_x / placed_in_x, pixels_y / placed_y)`. It also records the raster's
*native* resolution (source pixels / placed size) and, when that is below the
requirement, adds an explicit uncertainty: interpolation does **not** restore
native detail.

## 10. Failure and exit behaviour

| situation | behaviour |
|---|---|
| malformed JSON, unknown format, missing `file_name` | `preflight.json` (all required checks `pass: false`, `measured: "not produced"`) + `result.json` (`status: "failed"`, real exception) written, exit code 0 |
| figure script raises / returns a non-Figure | same contract-shaped failure report, exit code 0 |
| export produced but a check fails | full measured `preflight.json` with the honest `false`, `result.status: "partial"`, exit code 0 |

Wrong argument count is the only non-zero exit (`2`), and it prints usage
without writing anything.
