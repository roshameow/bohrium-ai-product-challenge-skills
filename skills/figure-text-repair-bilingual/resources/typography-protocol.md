# Typography protocol — decision rules with an attributed basis

Every rule below is enforced by `scripts/label_relayout.py` and carries the
statement row it comes from. Thresholds are **not** written here as new numbers:
the single constant source is `resources/typography-policy.json`, and each rule
names the key it reads.

## 0. Reading the case material

| rule | policy key | basis |
|---|---|---|
| `case.json` gives `case_id`, `output_contract`, `output_root` | `output_contract` | task.md §4 Harbor 结果元数据文件 / 实际结果目录 |
| nested wrappers are unwrapped to `spec_keys.max_wrapper_depth` | `spec_keys.wrapper_keys` | task.md §5 输入材料 (publisher shape may vary) |
| a target array may be spelled any of the published names | `spec_keys.array_keys` | robustness: a recoverable spelling difference is reduced and recorded |
| old/new/id/box/anchor fields accept the published aliases | `spec_keys.old_keys`, `new_keys`, `id_keys`, `box_keys`, `anchor_keys` | task.md §5 输入材料 |
| an unrecognised field is kept and listed, never assumed satisfied | — | task.md §4 真实性要求 |

## 1. Language version

1. Look for a field under `language.field_aliases` in `case.json`, then in
   `capability_scope.json`. Resolve the value with `language.value_aliases`
   (code, English word, Chinese word, or a longer sentence containing the word).
2. If no field resolves, scan `task.md` with `language.task_md_language_patterns`.
   A match is recorded with the matched text as its basis.
3. Otherwise record `mode: null`, `source: not_declared`. **The language of the task
   prompt is never used** (`language.prompt_language_is_no_evidence`) — basis:
   task.md §5 能力边界.

## 2. Target resolution

1. `targets.json` written from the published schema (`targets_file.search_order`).
2. machine-readable arrays in `case.json` / `capability_scope.json`.
3. old→new pairs parsed from `task.md` (`TASK_PAIR_PATTERNS`: arrow forms, 改为/应为
   forms, 将…改为…, and two-column table rows).
4. if a target has no replacement text and the required language is `zh` or
   `bilingual`, look the text up in the confirmed glossary
   (`glossary.en_keys` / `zh_keys`); record `glossary_basis`. Free translation is
   never attempted — basis: task.md §5 已给定信息 + 能力边界.

Box shapes and their recorded decisions:

| shape | reading | decision id |
|---|---|---|
| `[x0,y0,x1,y1]` all increasing | corners | — |
| 4 numbers where the 3rd < 1st or 4th < 2nd | `[x, y, w, h]` | `box_from_xywh_reversed_extent` |
| `{x,y,width,height}` / `{x,y,w,h}` | origin + size | `box_from_xywh` |
| `{left,top,right,bottom}` | corners | `box_from_ltrb` |
| all values ≤ `spec_keys.normalized_if_max_le` | unit square | `box_normalised_from_unit_square` |
| prose anchor (`右下角`, `中央`, `底部` …) | `spec_keys.anchor_regions` | `box_from_relative_anchor` |
| prose anchor + supplied original text | region tightened to the label ink row that matches the original character count | `anchor_box_tightened_to_label_ink` |
| nothing usable | target reported `unlocated` | `unlocated_target_reported` |

## 3. Typography

| rule | policy key | basis |
|---|---|---|
| runs split into `cjk/latin/digit/punct/symbol/space` | `language_of_text.cjk_ranges`, `full_width_punct` | task.md §2 语言版本 + §5 中英双语 |
| repeated whitespace collapsed | `typography.double_space_regex` | task.md §2 文字排版 |
| gap inserted between a CJK run and a Latin/digit run | `typography.cjk_latin_gap_em` | task.md §2 文字排版 |
| numbers bonded to their unit and not broken | `typography.keep_units_with_number` | task.md §2 文字排版 (unit readability) |
| no line starts with closing punctuation | `typography.line_start_forbidden` | task.md §2 换行 |
| no line ends with an opening bracket | `typography.line_end_forbidden` | task.md §2 换行 |
| Latin words are not split without a hyphen | `typography.no_hyphenation_by_default`, `latin_hyphen_min_chars` | task.md §2 换行 |
| full-width punctuation inside a CJK run, half-width inside a Latin run | `language_of_text.full_width_punct` | task.md §2 文字排版 |
| no space before `%` / `°` | `typography.space_before_unit` | unit convention |

Size search: when `font_rules` declares a numeric size it is the starting ceiling
(`typography.font_size_from_rules_enabled`, decision `font_size_from_font_rules`);
otherwise from `min(typography.max_font_px, inner_h × 2)` down to
`typography.min_font_px` in `typography.size_search_step_px` steps, stopping at the
first size whose measured extent fits `inner_w/h = box − 2 × fit_margin_px` within
`typography.fit_tolerance_px` and at most `typography.max_lines` lines. After drawing,
the measured ink bbox of the text is translated inside the box when it fits
(`typography.ink_fit_translate_enabled`, decision `text_fitted_inside_box`), so the
reported `clipped_px` is 0 for every label whose ink fits. Basis:
task.md §2 字号失衡 / 换行 / 文字是否完整清楚.

## 4. Fonts

1. `font_rules` family for the run class (`fonts.rules_family_keys`), accepted only
   when a discovered file matches **and** covers a sample of the class.
2. donor glyphs from the figure's own label (column clusters mapped in reading order
   to the supplied original text; used only when the counts match).
3. policy default families for the slot, then the first discovered font covering the
   class sample.
4. `missing` — the codepoint is reported, never faked.

A rejected family is recorded with its reason in `font_provenance.rejected`; basis:
task.md §5 输入材料 (font requirements are part of the input). Superscript and
subscript forms are composed from ASCII digits when the Unicode codepoint has no
glyph (`typography.script_scale`, `typography.script_rise_em`).

## 5. Drawing and preservation

* erase only inside the exact target box, and only components that do **not** touch
  the padded box border (`typography.box_padding_px`); border-touching components are
  protected structure — basis: task.md §2 不该改的图形和关系是否保持原样.
* draw on a transparent layer, clip with the box mask, composite once — so
  `verification.preserved_outside_targets_max_changed_px` can be 0.
* a deletion target (no replacement text, box present) removes the label ink and
  draws nothing; its non-applicable rows say so in the `method`.
* when the text cannot fit: `typography.max_box_growth` defaults to `[1.0, 1.0]`
  (no expansion outside the declared target box); only an explicit policy override
  may grow the box by `typography.growth_step`, into space that adds **zero** ink
  pixels (`typography.growth_requires_free_ink`); otherwise use the smallest tested
  size and report L6 as failing. Thin long line-like components inside the box are
  protected structure and the text is shifted inside the box to avoid them.

## 6. Measurement and honesty

* every row is recomputed from the reopened `figure.png`
  (`verification.reopen_required`); `verification.reopen_box_match_min_ratio` and
  `verification.ink_coverage_min_ratio/max_ratio` are the bounds.
* `verification.preserved_outside_targets_max_changed_px` must be 0 for row C1.
* honesty rules `honesty_rules` H1–H8 are published in the policy; the runtime exit
  code stays `advisory_exit_code` (0) unless the caller opts in.
* a missing glyph, an unlocated target, a missing image, a malformed case JSON, an
  unknown contract key: each becomes a recorded status plus an `uncertainties`
  entry, never a refusal — basis: task.md §4 真实性要求.
