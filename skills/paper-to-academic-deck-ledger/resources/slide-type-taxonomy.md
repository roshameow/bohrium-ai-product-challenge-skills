# Slide-type taxonomy and page-structure rules

The seven published slide types and what each page must carry. The narrative is a
**restructure**, not a paragraph dump: each page states one claim, and the claim points at
a place in the paper.

## The main line

```text
title  →  motivation  →  method  →  figure-explanation*  →  result  →  limitation  →  conclusion
                                   (one page per cited object, may repeat)
```

`figure-explanation` and `result` pages may interleave (evidence before the conclusion), but
`conclusion` never precedes `result`. `main_line` coverage passes only when the required
roles (`title`, `motivation`, `method`, `figure-explanation`, `result`, `conclusion`) are
present, the first page is `title`, a `conclusion` page exists late in the deck, and the
types do not move backwards along the sequence.

## Per-type contract

| slide_type | 中文 | one claim | evidence expected | common failure avoided |
|---|---|---|---|---|
| `title` | 标题页 | the paper's contribution in one sentence | title + abstract/contribution sentence | cover with a paragraph pasted under it |
| `motivation` | 问题/动机页 | the problem and the gap | Introduction/Abstract sentences | invented motivation the paper never states |
| `method` | 方法页 | the approach and its conditions | Methods sentences, names as written | method renamed or conditions dropped |
| `figure-explanation` | 图表讲解页 | what one figure/table shows | caption sentence + object id + units | schematic shown as measured data |
| `result` | 结果页 | the main result | number-bearing Results sentence | number/unit rewritten while moving |
| `limitation` | 限制页 | the paper's own limits | Discussion/Limitations sentences | silent omission of limits |
| `conclusion` | 结论页 | the conclusion, no further | Conclusion/contribution sentences | claim beyond the paper |

## Page structure rules (machine-checked)

- exactly one `claim` per page (rule A02); a page without one must be a title/section page that
  says so;
- title ≤ `title_max_chars_cjk` = 24 (CJK) / `title_max_chars_latin` = 68 (Latin);
- bullet ≤ `bullet_max_chars_cjk` = 32 / `bullet_max_chars_latin` = 96;
- ≤ `max_bullets_per_slide` = 4 bullets, hierarchy ≤ `max_bullet_levels` = 2;
- visible characters ≤ `max_total_visible_chars_cjk` = 240 / `..._latin` = 640;
- speaker notes 80 … 900 characters, at most `notes_repeat_overlap_max` = 0.72 3-gram overlap
  with the page text, and on evidence pages carrying an explicit caveat;
- the fixed slide count is obeyed (`slide_count_tolerance` = 0); without a case constraint the
  default is 9 pages; the absolute ceiling is 40 pages.

Shortening is allowed, rewriting a number or a unit is not. When the paper states nothing for
a required page, the page becomes an abstention page (see `resources/deck-protocol.md`).

## Language handling

CJK and Latin text have separate budgets because they occupy different line widths. mixed decks pick
the budget matching each page's dominant script. Notes may be written in the talk's language but must
still be generated separately from the page text (rule A13).
