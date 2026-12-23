# Layout rules (deterministic, published)

All numeric thresholds are defined **once** in `resources/pdf-policy.json`
(`limits.*`, `resource_guard.*`). This file names the rules; the policy file holds
the values. `scripts/precheck.py` fails if the policy drifts from the values the
code mirrors.

## 1. Glyphs → lines → segments

| rule | definition | constant |
|---|---|---|
| line clustering | glyphs are sorted by baseline and grouped while `|Δbaseline| ≤ line_y_tolerance_em × font size` | `line_y_tolerance_em` |
| segment (cell) split | inside one line, a horizontal gap `≥ cell_gap_em × size` starts a new segment | `cell_gap_em` |
| word space | a gap `≥ space_gap_em × size` between two non-space glyphs inserts one space | `space_gap_em` |
| superscript / subscript | a glyph whose size ratio is below the script threshold and whose baseline is offset within the script window is tagged `sup`/`sub` (N09) | `script_size_ratio_max`, `script_baseline_min_em`, `script_baseline_max_em` |

Glyph boxes come from the font's `/Widths` (simple fonts) or `/W`/`/DW` (CID
fonts). When a font has no widths, the width is estimated from the default width
and the page records `widths_estimated`; nothing is hidden.

## 2. Margin zones → headers / footers / page numbers

A segment whose box lies inside the top `header_zone_frac` (or bottom
`footer_zone_frac`) of the page is a margin candidate. It is **removed from the
body flow** when either

* its text (digits normalised to `#`) repeats on at least
  `max(margin_repeat_min_pages, ceil(margin_repeat_min_frac × pages))` pages, or
* it matches a page-number pattern (`12`, `- 12 -`, `12/34`, `Page 12 of 34`,
  `第 12 页`, roman numerals).

Every removed item is kept verbatim in `headers` / `footers` with its page and
bbox, and the removal is recorded (N06). A single-page document cannot prove
repetition, so it records the abstention `margin_strip_single_page` instead of
silently stripping text.

## 3. Tables (geometric, x-alignment)

Rows are segments sharing a baseline. A row is *multi-cell* when at least two
cells are separated by `≥ cell_gap_em`. Consecutive multi-cell rows form a table
candidate when

* the vertical gap to the previous row is `≤ table_row_gap_max_em × size`,
* the rows share an x skeleton (`table_col_x_tolerance_em`), and
* at least `table_min_rows` rows and `table_min_cols` column bands result.

Column bands are the union of cell x-intervals. Each cell is assigned to the band
with maximum overlap; the assignment ratio is reported as
`cell_alignment_ratio` and compared with `table_cell_alignment_min`.

A run of multi-cell rows is **also** what two-column prose looks like when the
gutter is mistaken for a cell gap. Therefore a candidate with fewer than three
column bands is kept only when its cells are short (median
`≤ table_cell_median_chars`, maximum `≤ table_cell_max_chars`). This is a
declared precision/recall trade-off: a two-column table with very long cells can
be missed, and the miss is visible (no table, no invented one).

## 4. Figures

Image XObject placements and clusters of vector paths larger than
`figure_region_min_area_frac` / `vector_region_min_area_frac` of the page are
figure regions. A figure is a *region*, not an interpretation: the Skill never
claims to understand the plotted science.

## 5. Reading order (recursive XY profiling)

1. Build an x-coverage profile of the segment boxes with step `x_profile_step_pt`.
2. A **gutter** is a maximal x-interval whose coverage is `≤ gutter_max_coverage_frac`
   of the region height, wider than `gutter_min_width_frac × region width`, not in
   the outer `gutter_search_margin_frac` on either side.
3. A segment **spans** a gutter only when it covers at least half of the gutter
   width (a ragged line that overhangs the gutter edge by a few points does not).
4. If spanning segments exist, the region is cut into horizontal bands at their
   y-ranges; each band is ordered on its own (spanning bands by `(y, x)`, other
   bands by columns).
5. Otherwise the region is split into columns at the gutters, ordered
   left-to-right, and each column is ordered recursively (nested columns, e.g. a
   table inside a column) up to `reading_order_max_region_depth`.
6. Without a gutter, the region is cut into horizontal bands when the next band
   starts `≥ hcut_min_gap_em × size` below the previous one.
7. A violation is counted when two consecutive segments of the same column move
   backwards in y by more than the line tolerance. The target is
   `reading_order_violation_max = 0`.

## 6. Text normalisation (recorded, never silent)

| id | rule |
|---|---|
| N01 | line-end hyphen + lowercase next line → drop the hyphen and join |
| N02 | line-end hyphen + uppercase/digit next line → keep the hyphen (compound) |
| N03 | ligatures U+FB00–U+FB06 expanded |
| N04 | soft hyphen U+00AD removed |
| N05 | whitespace collapsed, line ends trimmed |
| N06 | margin text removed from the body flow |
| N07 | wrapped lines of one paragraph joined |
| N08 | paragraph continued across a page joined (page_from/page_to recorded) |
| N09 | superscript/subscript runs marked `^{...}` / `_{...}` |
| N10 | page `/Rotate` recorded; text is reported in stored orientation |

## 7. Structure

A line is a **heading** when it is short (`heading_max_chars`), not a table/caption,
and either numbered (`1`, `1.2`, `IV.`), a known section word (Abstract,
Introduction, Methods, Results, Discussion, Conclusion, References, 摘要, 引言,
方法, 结果, 讨论, 结论, 致谢, 参考文献), or set at
`≥ heading_size_ratio_min ×` the body font size and does not end like a sentence.
Level = numbering depth, capped at 4; a heading with no number takes the level
implied by the current stack. Parents are the nearest open heading with a smaller
level; an orphan is a check failure (C13).

Title: the largest-size candidate in the top `title_zone_frac` of page 1 with
`size ≥ title_size_ratio_min ×` body size. If none qualifies the Skill records
`title_not_detected` instead of guessing.
