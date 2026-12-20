# Paper → academic deck protocol

Companion to `SKILL.md`. This document is the decision protocol behind the scripts: the
veto-free grading vocabulary, the evidence tiers, the figure-region algorithm, the
template rules and the second-reviewer procedure. Every constant is read from
`resources/deck-policy.json` (the single constant source); nothing here overrides it.

## 1. Three questions decide whether the deck is useful

The real input files and the paper are the only ground truth. File names, domain labels and
web text are navigation only; nothing is inferred from a label. Anything the material does
not contain is reported as a graded abstention, never fabricated.

1. Does the page order follow the paper's own contribution — not the paragraph order?
   → published slide-type taxonomy + `main_line` coverage.
2. Can every page be traced to a figure, table, section or number in the paper?
   → `evidence-map.json` with `locator` + verbatim slice + independent relocation.
3. Can someone else open, present, edit and re-run it to the same result?
   → `presentation.pptx` + `presentation.pdf` + `previews/*.png` + `deck-build.json`
     + `render-manifest.json`.

## 2. Grading vocabulary (an abstention is an output, never a refusal)

| grade | 中文 | credit | when |
|---|---|---|---|
| `supported` | 论文明确支持 | 1.0 | the paper states it at a locating place |
| `partially_supported` | 只支持一部分/需要条件 | 0.5 | the paper supports it only under stated conditions |
| `contradicted` | 与论文冲突 | 0.0 | the paper says otherwise |
| `not_stated_in_source` | 论文未报告 | 0.0 | the paper (as provided) does not report it — list the probes |
| `not_checked` | 材料未提供或不可解析 | 0.0 | the material was not provided / has no text layer |
`slide-plan.json` and `result.json` carry these rows. A page may keep an explicit
"the paper does not report X" note; it may never gain a fabricated bullet for page count.

## 3. Evidence anchors and depth

- Every `reported_fact` / `derived_value` / `interpretation` claim needs a `locator`
  (≥ `locator_min_chars` = 6 characters) and a verbatim slice
  (`quote_min_chars` = 24 … `quote_max_chars` = 500 characters).
- `evidence_check` (inside `check.py`) re-opens the source and relocates the slice inside
  the cited scope:
  `verified` (in the cited location), `verified_moved` (real, but on another page),
  `not_found` (not in the source at all), `unverifiable` (too short to relocate),
  `not_checked` (no text layer).
- Depth tiers: `table_or_figure_data` = 1, `body_text` = 2, `abstract_only` = 3,
  `metadata_record` = 4, `filename_or_pointer_only` = 5; `met_tier_max` = 2. Abstract-only
  material supports an abstention, not a page claim.
- Numbers that cannot be parsed are `unverifiable` (rule A07); they are never reported as a
  conflict. `slide-plan.json` numeric claims are cross-checked against the page slices and
  the extracted number index; a unit absent from the cited slice is flagged (rule A06).

## 4. Figure / table regions (deterministic, no redrawing)

```text
pdftotext -bbox-layout paper.pdf boxes.xml      # word bounding boxes per page
   ↓ locate the object id (Figure 1 / Table 3 / 图 2) on the page it is indexed on
   ↓ build the caption line from words sharing its yMin
   ↓ band = text bottom above the caption .. caption top      (caption below the figure)
          or caption bottom .. next text top                   (caption near the top margin)
   ↓ pdftoppm -png -r 150 -f P -l P -x X -y Y -W W -H H -singlefile
   ↓ inspect the PNG: bytes ≥ 1500 and non-white coverage ≥ 0.4 %
```

A blank, tiny or non-existent crop becomes `not_extractable` with the reason; the page then
keeps the object id and locator text and the run records an abstention. Nothing is redrawn
and no unrelated image is ever substituted (rule A08).

## 5. Template rules

- Preserved parts: `ppt/slideMasters/`, `ppt/slideLayouts/`, `ppt/theme/`, `ppt/notesMasters/`,
  `ppt/presProps.xml`, `ppt/viewProps.xml`, `ppt/tableStyles.xml`, `ppt/media/`.
  Their SHA-256 must be identical before and after (recorded in `deck-build.json`).
- Every output slide references a real existing layout of the package; layout choice is
  preference-by-slide-type then capability, with requested/selected/fallback/reason logged.
- When a route needs more placeholders than the layout offers, native text boxes are added
  inside the safe area (`safe_area_margin_emu` = 182880 ≈ 0.2 in) and the event is recorded;
  content is never silently dropped.
- The font staircase is 40, 32, 28, 24, 22, 18, 16, 14 pt; body text never goes below
  `min_body_font_pt` = 14 pt. Overflow is reported (`overflow_ratio`) with its basis:
  shorten text → change layout → add a page. Never shrink the font.
- Without a template, a generated 16:9 template (12192000 × 6858000 EMU) is materialised and
  `template_constraint` is `not_applicable` with that reason (rule A11).

## 6. Render record

Backend order: organizer office renderer → `libreoffice`/`soffice` → Keynote → built-in
preview. The manifest records backend, commands, exit codes, artifact hashes, declared
limitations and parity (`slide_count = pdf_pages = png_previews`). A PDF < 800 bytes is not a
render; a PNG < 1000 bytes is not a preview. Failure is recorded as `partial`; PDF/PNG are
never fabricated (rule A14).

## 7. Second reviewer procedure

1. Open `page-gold-standard.json`; for each page read its claim and `acceptance`.
2. Re-open the source at each `required_locator` and compare the slice in
   `evidence-map.json` with the actual text — `verified_moved` and `not_found` rows must be
   re-judged before the deck is presented.
3. Re-open the deck and the rendered preview for each page; check title/body hierarchy,
   that the figure id and units on the page match the cited slice, and that the notes explain
   (rather than repeat) the page.
4. Record disagreements per page; a disagreement on a *0.0-credit* row is expected — the row
   is already flagged, not hidden.
5. `result.py readback` re-checks the result against the published rules and returns
   `clean` / `review` (advisory; it never refuses a run).
