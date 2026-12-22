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

## 3. Clipping and the white margin

The layout rect is computed from the *target physical size* (`rect = (mx, my,
1-2mx, 1-2my)`, `mx = reserve_mm/(25.4*width_in)`, `my =
reserve_mm/(25.4*height_in)`) — never from `tight_layout(pad=…)`, which is a
fraction of the font size.

`reserve_mm` comes from one constant block in the script:

* `LAYOUT_MARGIN_MM = 0.5` — the published minimum: the written file must keep
  ≥ 0.5 mm of white on **all four sides**;
* plus half of `min_line_width_pt` when the requirement demands thick strokes
  (a stroke is centred on the axes edge, so its outer half would otherwise eat
  into the margin).

Ink is **any non-white pixel**: a probe pixel counts when `min(R,G,B) <
LAYOUT_INK_CUTOFF` (250, one published constant, also written to
`layout.ink_cutoff`).  The earlier mean-based cutoff of 150 could not see light
ink, which is how a `0.72`-gray annotation could sit 4 mm above the page and
still be reported as fitting.

Fitting is decided by the **real ink**, never by `Figure.get_tightbbox()`
(measured to under-report a rotated mathtext ylabel by ~13 pt and to be constant
across font scales): an Agg probe render for TIFF, and a throw-away vector PDF
re-measured with PyMuPDF for PDF/EPS.  The font scale walks
`FONT_SCALE_LADDER` (1.00 → 0.25) **measured from the original font sizes**
(captured once, so a re-fit never compounds an earlier shrink); if nothing fits,
and the reserve is escalated (`LAYOUT_RESERVE_STEPS`, 1.0 → 4.0) and the ladder
retried — margin is spent before legibility.  Three geometry steps run inside
every candidate state:

* a *single* text wider/taller than the whole page is scaled on its own
  (`_shrink_oversized_texts`), so the ticks, axis labels and legend keep their
  size instead of everything shrinking to the ladder floor;
* figure-level artists (`fig.text`, `fig.suptitle`, `Figure.legend`,
  `fig.add_artist`) are measured as part of the ink and moved back inside the
  reserved rect (`_clamp_figure_level`, via `Text.set_position` in figure
  fraction — a display-pixel translation is rescaled by `savefig(dpi=…)`);
* an artist that cannot be moved into place (bigger than the reserved rect) is
  reported as an overflow instead of being silently kept.

The **written artwork is then measured on disk**:

| format | written-file verification |
|---|---|
| TIFF | Pillow, at the file's own resolution tag |
| PDF | PyMuPDF rasterisation at `LAYOUT_WRITTEN_PROBE_DPI` |
| EPS | its own parsed `%%HiResBoundingBox` / `%%BoundingBox` + page count, plus the ink margin of a PDF written from the **identical final figure state** (the allowed stack cannot rasterise EPS); a conservative penalty is charged according to the smallest text still in the figure: one probe pixel at >= `LAYOUT_EPS_TEXT_SAFE_PT` (8 pt), `EPS_NEAR_FLOOR_PENALTY_MM` (0.6 mm) below 8 pt, and `EPS_SMALL_TEXT_PENALTY_MM` (2.0 mm) below `LAYOUT_TEXT_LEGIBLE_PT` (4 pt) - the PS and PDF backends' glyph advances diverge as the text shrinks (measured <= 1 px at >= 8 pt, 0.42 mm at a 6.96 pt 67-glyph suptitle, up to 1.65 mm at 2.8 pt). The raw proxy margin is published in `verified_ink_margin_mm` and the penalty separately as `written_verify_penalty_mm` |

If the written file misses `LAYOUT_MARGIN_MM + LAYOUT_WRITTEN_SAFETY_MM`, the fit
is redone with a larger reserve (floored at 1.25× the previous choice, so an
attempt can never come out smaller) and the file rewritten
(`LAYOUT_WRITTEN_RETRIES` = 2).  `fonts: "outline"` runs **exactly the same**
loop: the outline conversion is undone and redone for every attempt.

Recorded in `result.json.result.layout`: `font_scale`, `min_font_pt`,
`ink_cutoff`, `layout_margin_mm`, `layout_accept_mm`, `layout_reserve_mm`,
`layout_reserve_step`, `figure_level_artists_moved`, `oversized_texts_shrunk`,
`measured_ink_margin_mm` (probe), `verified_ink_margin_mm` (written file),
`written_verify_route`, `written_verify_penalty_mm` and `clipped`.  If even the
deepest state cannot clear the margin, the export continues, `layout.clipped` is
`true` and an uncertainty note is written — never silently.  `preflight.json`
keeps the official schema exactly: it has no clipping/margin key and cannot
express that verdict.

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
