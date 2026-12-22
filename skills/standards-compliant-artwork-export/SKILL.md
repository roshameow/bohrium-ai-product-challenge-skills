---
name: standards-compliant-artwork-export
description: Export a supplied matplotlib make_figure() script into exactly the artwork a journal requirement JSON specifies - physical width and maximum height, real DPI, TIFF colour mode and compression, embedded (non-Type-3) or outlined PDF/EPS text, flattened transparency, minimum stroke width and file-size cap - then reopen the written file and report every check as required/measured/pass. Use when a figure must be re-exported to a publisher's technical specification and preflighted before submission.
---

# Standards-compliant artwork export and technical preflight

## When to use

Use this skill when a figure has to be **re-exported to a publisher's technical
specification** and checked *before* it is submitted:

* the target format is fixed (TIFF, PDF or EPS) and must really be that format;
* the physical size is fixed (e.g. 85 mm single column) with a height cap;
* resolution, colour mode, compression, transparency, font handling,
* minimum stroke width and a maximum file size must all be satisfied;
* and the submission needs a machine-readable report of what was actually
  produced rather than what the author hoped for.

Do **not** use it to create or redesign scientific content, to change data, or
to "fix" an artwork by editing the finished file.  The supplied figure script is
the source of truth and must never be modified.

## Entry point (the graded contract)

```
python -X utf8 export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

The runnable script is shipped twice, byte-identical, so that both documented
locations resolve:

* `out/export_artwork.py`  -> run as
  `python -X utf8 out/export_artwork.py 要求.json 脚本.py 输出目录` from the
  package root;
* `export_artwork.py` at the package root -> run as
  `python -X utf8 export_artwork.py 要求.json 脚本.py 输出目录`.

It is cwd-independent (it inserts its own directory into `sys.path`, and the
supplied figure script is executed from *its own* directory so sibling imports
and relative data reads work).  It only uses `matplotlib`, `numpy`, `Pillow`,
`PyMuPDF` (`pymupdf` / `fitz`) - all of which the task guarantees (`pypdf` is
available too but unnecessary) - and never spawns an
external program (`subprocess`, `os.system` and `Popen` appear nowhere in the
source; it runs with `PATH=/usr/bin:/bin`).

The output directory receives:

1. the artwork named exactly by `file_name` (same name, same declared format);
2. `preflight.json` measured from the written file;
3. `result.json` in the platform's `case_id` / `status` / `result` / `evidence` /
   `uncertainties` shape.

## Procedure (what the exporter does, in order)

1. **Read the requirement, never guess.** Parse the 12-field JSON
   (`journal, file_name, format, width_mm, max_height_mm, dpi, color_mode,
   compression, transparency_allowed, fonts, min_line_width_pt,
   max_file_size_mb`); wrapper objects (`{"requirements": {...}}`) and the
   common spelling aliases are also accepted.  A genuinely unusable JSON
   (missing `file_name`, unknown `format`, ...) is a fatal input: the script
   still writes a contract-shaped `preflight.json` + `result.json` and exits 0.
2. **Import the figure script and call `make_figure()` once.** The script is
   never edited.  `Agg` is forced, `plt` is headless.
3. **Override import-time rcParams, after the import.** A script may set
   `savefig.bbox='tight'`, a tiny `savefig.dpi`, or `pdf/ps.fonttype=3`
   (matplotlib's default is Type 3!).  Those are overridden *after* the script
   is imported, and `savefig` is always called with `bbox_inches=None` +
   `savefig.bbox` rcParam cleared + `pad_inches=0`, so an import-time
   `bbox_inches='tight'` cannot silently change the physical size.
4. **Set the canvas.** `width = width_mm` exactly; `height = width*(H0/W0)`
   while that fits under `max_height_mm`, otherwise `height = max_height_mm`
   minus a 0.01 mm safety margin (so a rounded PDF/EPS page box cannot land
   above the cap).  Aspect ratio is preserved whenever the cap allows it.
5. **Re-layout with a *physical* margin; nothing may be clipped.**  The layout
   rect is derived from the target physical size - `rect = (mx, my, 1-2mx,
   1-2my)` with `mx = reserve_mm/(25.4*width_in)`, `my =
   reserve_mm/(25.4*height_in)` - never from `tight_layout(pad=…)`, which is a
   fraction of the *font size* and therefore shrinks with the fonts.  The
   published rule (`LAYOUT_MARGIN_MM`, one constant in the script) is:

   > every exported artwork keeps **>= 0.5 mm** of white on all four sides,
   > measured on the written file, and no drawn ink touches the page edge.

   That rule is *guaranteed and self-checked*: the geometry is re-fitted until
   the written file clears it, and the written file is measured again after it
   has been written.  What the exporter cannot promise for an unseen input is
   that such a state exists at all: it never ships a file it believes is
   clipped, but if the deepest fit still cannot reach the margin it ships the
   best state it found and says so - `result.json.result.layout.clipped` becomes
   `true` and an uncertainty note is written.  (`preflight.json` keeps the
   official schema exactly and has no clipping key, so it cannot express this;
   the verdict lives in `result.json` and in the note.)

   "Fits" is decided from the **real rendered ink** of an Agg probe render (and,
   for PDF/EPS, of a throw-away vector PDF re-measured with PyMuPDF) - *not* from
   `Figure.get_tightbbox()`, which was measured to under-report a rotated
   mathtext ylabel by ~13 pt and to ignore the font scale entirely.  Ink is
   **any non-white pixel** (`min(R,G,B) < LAYOUT_INK_CUTOFF`, one published
   constant, currently 250): a light-gray `0.72` annotation counts exactly like
   dark text.  **Figure-level artists** (`fig.text`, `fig.suptitle`,
   `Figure.legend`, `fig.add_artist`) are measured as well and are moved back
   inside the reserved rect (`Text.set_position` in figure fraction, exact at
   every render dpi); a *single* text that is wider than the whole page cannot
   be moved into place, so that one artist is scaled down on its own
   (`_shrink_oversized_texts`) while every other label keeps its size.  The font
   scale walks a ladder (1.00 -> 0.25) measured **from the original font sizes**
   (a re-fit never compounds an earlier shrink); if no scale fits, the reserve is
   escalated (1.5x -> 4x) and the ladder retried, spending white space before
   legibility.  The **written artwork is then re-measured on disk**: TIFF with
   Pillow, PDF with PyMuPDF, EPS through its own parsed `%%BoundingBox` plus a
   PDF written from the identical final figure state (EPS cannot be rasterised
   with the allowed stack).  Because the PS and PDF backends' glyph advances
   diverge as text shrinks, that EPS proxy carries a conservative,
   font-size-dependent penalty (one probe pixel at >= 8 pt, 0.6 mm below 8 pt,
   2.0 mm below 4 pt; measured <= 1 px at >= 8 pt, 0.42 mm at a 6.96 pt suptitle
   over 67 glyphs, up to 1.65 mm at 2.8 pt) which the fit also charges, so no
   margin is claimed that the written EPS may not have; the raw proxy margin is
   published separately from `written_verify_penalty_mm`.  If it misses
   `LAYOUT_MARGIN_MM +
   LAYOUT_WRITTEN_SAFETY_MM` the fit is redone with a larger reserve and the file
   rewritten (bounded, twice).  `fonts: "outline"` follows **exactly the same**
   escalated re-fit and written-file verification as `fonts: "embed"`: the
   outline conversion is undone and redone on every attempt, so an over-long
   single line can no longer be clipped in outline mode while embed mode passes.
   Only font size, position and the reserved margin change; data, labels and
   legend content do not.  The result is recorded in
   `result.json.result.layout` (`font_scale`, `min_font_pt`, `ink_cutoff`,
   `layout_margin_mm`, `layout_accept_mm`, `layout_accept_used_mm`,
   `layout_reserve_mm`, `figure_level_artists_moved`,
   `oversized_texts_shrunk`, `measured_ink_margin_mm`,
   `verified_ink_margin_mm`, `written_verify_route`, `written_verify_penalty_mm`,
   `clipped`).
6. **Allowed adjustments only** (never content):
   * every *stroked* line below `min_line_width_pt` is thickened to it - axes,
     spines, ticks, grid lines, error bars (line + cap + marker edges), bar
     edges, legend frame, contour/lines collections; `lw == 0` stays 0;
   * when `transparency_allowed` is `false`, every semi-transparent object
     (fills, lines, patches, collections, legend frames, images) is composited
     onto white with `c_out = alpha*c + (1-alpha)*1.0` and its alpha is cleared,
     so it *looks the same* on white instead of being dropped or made solid;
   * `fonts: "outline"` converts every drawn text into filled vector paths by
     intercepting the renderer during a real `fig.draw` (the same technique
     matplotlib's SVG backend uses for `svg.fonttype='path'`), covering axis
     labels, tick labels, legends, offset boxes and mathtext; the text artists
     are then hidden so no font is written at all;
   * `pdf.fonttype = ps.fonttype = 42` is always forced, so Type 3 fonts - which
     many submission systems reject - never appear.
7. **Write the real format.**
   * TIFF: rendered at the required DPI into a lossless PNG, flattened on white
     if needed, converted to RGB / CMYK / Grayscale, saved as a single-page
     TIFF with the resolution tag and LZW compression when LZW was requested.
   * PDF / EPS: written as vector output with `dpi = required`, which is also
     the resampling budget for any embedded raster (matplotlib resamples
     `imshow`/colour-bar rasters to the save DPI, so their *effective*
     resolution is measured, not assumed).
8. **Reopen and measure the written bytes** (Pillow tags / PyMuPDF page box,
   fonts, drawings, images / DSC + operator parsing for EPS).  `measured`
   always comes from the file on disk.
9. **Report honestly.** `pass` per check, `all_pass` is the conjunction.  When
   the export falls short - a low-resolution raster, a size cap that cannot be
   met - the failure is reported, never hidden.

## Output contract

`preflight.json`:

```json
{
  "file": "<file_name>",
  "checks": {
    "format":            {"required": "PDF", "measured": "PDF", "pass": true},
    "width_mm":          {"required": 89,    "measured": 88.99, "pass": true},
    "height_mm":         {"required": "<= 240", "measured": 58.4,  "pass": true},
    "fonts":             {"required": "embed", "measured": "TrueType", "pass": true},
    "min_line_width_pt": {"required": ">= 0.5", "measured": 0.5,  "pass": true},
    "transparency":      {"required": "none", "measured": "none", "pass": true},
    "file_size_mb":      {"required": "<= 5",  "measured": 0.021, "pass": true}
  },
  "all_pass": true
}
```

Which checks are emitted:

| condition | checks |
|---|---|
| always | `format`, `width_mm`, `height_mm`, `file_size_mb` |
| `format == "TIFF"` | `dpi`, `color_mode`, and `compression` when LZW was required |
| `format` is `PDF`/`EPS` | `fonts`, `min_line_width_pt` |
| PDF that contains an embedded bitmap | `dpi` (minimum effective raster resolution) |
| `transparency_allowed == false` | `transparency` |

Units: mm for sizes, dpi for resolution, pt for line width, MB = 1024×1024
bytes for size, `RGB`/`CMYK`/`Grayscale` for TIFF colour.

## Decision rules (tolerances)

| check | rule |
|---|---|
| `format` | real signature of the file (TIFF magic / `%PDF` / `%!PS-Adobe ... EPSF`) and exactly one page/frame |
| `width_mm` | `|measured - width_mm| <= 0.5 mm` |
| `height_mm` | `measured <= max_height_mm + 0.01 mm` (the slack absorbs page-box rounding) |
| TIFF `dpi` | resolution tag equals `dpi` within 0.5, the pixel count equals `round(width_mm/25.4*dpi)` within 1 px, and height never exceeds `round(max_height_mm/25.4*dpi)` - i.e. it was really rendered at that DPI |
| TIFF `color_mode` | Pillow mode `RGB` / `CMYK` / `L` |
| TIFF `compression` | tag 259 == 5 (LZW) |
| PDF/EPS `dpi` | minimum effective resolution of the embedded rasters `>= dpi - 0.5` |
| `fonts: embed` | at least one embedded font program, text extractable, **no Type 3** |
| `fonts: outline` | no font programs and no text-showing operators / no extractable text |
| `min_line_width_pt` | minimum of all stroke widths (PyMuPDF `get_drawings` for PDF, `setlinewidth` operators for EPS) `>= required - 0.001`; "no vector strokes" is only accepted when vector content exists at all |
| `transparency` | no alpha channel (TIFF) / no `ca` or `CA` in (0,1), no `/SMask`, no `/S /Transparency` group (PDF) / PostScript writes no alpha (EPS) |
| `file_size_mb` | `bytes <= max_file_size_mb * 1024 * 1024` |

## Honesty rules

* Never claim compatibility with software that was not actually run.
* Never call an interpolated bitmap "native high-resolution detail": when a
  raster's *native* resolution (source pixels / placed size) is below the
  requested DPI, the exporter records that in
  `result.json.result.native_raster_resolution` and adds an explicit
  uncertainty note - it does not pretend the file gained detail.
* Never edit `preflight.json` to force a pass.
* A failure of the *input* (malformed JSON, a script that raises) still produces
  a valid `preflight.json` with `all_pass: false` and a `result.json` with
  `status: "failed"`, the real exception text and no traceback, and the process
  still exits 0.

## Verifying the skill

```bash
python3 tests/run_tests.py <package_dir> --out <evidence_dir> --report <report.md>
```

runs the two official public cases plus twelve fixtures (CMYK/Grayscale TIFF,
outlined and embedded EPS, an `imshow` PDF with an embedded bitmap, alpha bands,
an import-time-hostile rcParams script, a very tall figure, an unsatisfiable
file-size cap, malformed JSON and a raising script) from all three invocation
locations, re-measures each written file with Pillow / PyMuPDF independently of
the exporter's own code, and asserts every preflight value.
