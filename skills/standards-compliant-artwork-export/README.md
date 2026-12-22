# standards-compliant-artwork-export

A reusable, dependency-light Skill for the challenge **科研绘图 - 规范导出与文件检查**
(challenge-aa714625): export a supplied `make_figure()` matplotlib script into the
artwork a journal requirement JSON asks for, and preflight the *written* file.

## Contents

```
SKILL.md                       agent procedure (the Skill itself)
README.md                      this file
SUBMISSION.md                  好任务 / 好作品 / 好效果 submission note
VALIDATION.md                  generated measured evidence (re-runnable)
GITHUB_URL.txt                 public repository URL
MANIFEST.txt                   file list + sha256 (regenerated last)
out/export_artwork.py          runnable entry point (graded artefact)
export_artwork.py              byte-identical copy at the package root
resources/export-protocol.md   step-by-step decision rules and tolerances
resources/check-schema.json    the preflight.json contract as machine-readable JSON
tests/fixture_suite.py         text-only fixture definitions (12 cases + 2 official)
tests/run_tests.py             runs the whole suite, re-measures independently, asserts
```

## Quick start

From the package root, exactly as the platform evaluates it:

```bash
python -X utf8 out/export_artwork.py 输入/要求_示例A.json 输入/fig_example.py out_A
python -X utf8 out/export_artwork.py 输入/要求_示例B.json 输入/fig_example.py out_B
```

Each directory then contains the artwork (`Figure2.tif`, `Fig2.pdf`), the
measured `preflight.json` and the platform `result.json`.  The same command
works from inside `out/` (`python -X utf8 export_artwork.py ...`) and with the
root copy (`python -X utf8 export_artwork.py ...`).

## Requirement fields

`journal` (note only), `file_name`, `format` (`TIFF`/`PDF`/`EPS`), `width_mm`,
`max_height_mm`, `dpi`, `color_mode` (TIFF), `compression` (TIFF),
`transparency_allowed`, `fonts` (PDF/EPS), `min_line_width_pt` (PDF/EPS),
`max_file_size_mb`.

## Runtime dependencies

Only what the task guarantees: Python 3, `matplotlib`, `numpy`, `Pillow`,
`PyMuPDF` (`pymupdf`/`fitz`) (`pypdf` is available but not needed: the PDF
measurement engine is PyMuPDF).  **No** Ghostscript, Inkscape or any
external program is used or required; the exporter contains no `subprocess`,
`os.system` or `Popen` call at all and has been verified with
`PATH=/usr/bin:/bin`.

## Limits (stated honestly)

* The four-side **≥ 0.5 mm white margin** is enforced on the *written* file (the
  geometry is re-fitted and the file re-measured until it clears it), and it holds
  whenever a state within the allowed adjustments reaches it.  If an input
  cannot reach it, the exporter does **not** pretend it did:
  `result.json.result.layout.clipped` becomes `true` with an uncertainty note
  (`preflight.json` keeps the official schema exactly and has no clipping key).
  A single text wider than the page is scaled on its own (the other labels keep
  their size); text that has to go below 4 pt to fit is reported as a legibility
  casualty, never as a satisfied margin.
* EPS cannot be rasterised with the allowed stack: its white margin is verified
  through its own parsed `%%BoundingBox` plus a PDF written from the identical
  final state, and that route is published in `layout.written_verify_route`.
  Because the PS and PDF backends' glyph advances diverge as text shrinks, a
  font-size-dependent conservative penalty is charged on top (one probe pixel at
  >= 8 pt, 0.6 mm below 8 pt, 2.0 mm below 4 pt) and published separately as
  `layout.written_verify_penalty_mm`.
* Text-to-outline conversion supports ordinary and mathtext text, but **not**
  `text.usetex=True` (LaTeX is an external program); that case is reported as a
  failure instead of being silently mis-handled.
* EPS has no alpha in PostScript, so `fonts: "outline"` / `transparency: "none"`
  are satisfiable, but EPS text *searchability* cannot be verified with the
  allowed libraries (PyMuPDF cannot open EPS); the report says so.
* A raster whose native resolution is below the requested DPI is resampled by
  matplotlib to the requested DPI; the report records both the effective and the
  native resolution and never claims native detail was restored.
* A requirement whose file-size cap is smaller than any faithful export can be
  is reported as a failure, not worked around by degrading the content.
