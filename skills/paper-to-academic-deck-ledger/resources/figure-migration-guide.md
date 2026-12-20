# Figure / table migration guide

Moving an object from the paper to a page is a **migration with an audit trail**, not a
screenshot. Every used object gets one record in `figure-migration.json`:

```json
{
  "object_id": "Figure 2", "slide": 4, "kind": "experimental_data",
  "caption": "Figure 2 shows the drift error over 24 hours for both groups.",
  "migration_state": "raster_figure_labelled",
  "source_locator": "p.6 Figure 2",
  "preserved": ["object_id", "caption", "units", "conditions", "source_locator"],
  "quantitative_use": true
}
```

## Object kinds (published vocabulary)

| kind | 中文 | may support a quantitative claim? |
|---|---|---|
| `experimental_data` | 实验/实测数据图 | yes |
| `table_data` | 数据表 | yes |
| `schematic` | 示意图 | **no** |
| `model_diagram` | 模型/流程图示 | **no** |
| `qualitative_image` | 定性图片（显微、影像、照片） | **no** |
| `equation` | 公式 | as a derivation, not as measured data |
| `unknown` | 无法判定 | no — abstain rather than guess |

Rule A08: `schematic` / `model_diagram` / `qualitative_image` may be *moved to a page* and
discussed, but never cited as the evidence for a number. `fidelity-audit.json` flags any
page where that happens (`schematic_as_quantitative_flagged`).

## Migration states

| state | meaning |
|---|---|
| `reused_verbatim` | the object's data is re-created as native, editable content |
| `reused_relabelled` | the object moves to another page and its page title changes while the id/caption stay |
| `regenerated_from_data` | the plotted numbers are re-plotted from the source values (formula recorded) |
| `raster_figure_labelled` | a labelled crop of the source page around the caption (see below) |
| `omitted_reasoned` | deliberately not used; the page count limit or the narrative reason is written |
| `not_extractable` | the region/image could not be obtained; the id and locator remain, no substitute is used |

## Preservation rules (published)

1. The original id (`Figure N` / `Fig. N` / `Table N` / `图 N` / `表 N`) stays the primary
   identifier; a page title may restate the message but the evidence map always carries the
   original id.
2. Caption conditions, units, sample sizes and significance wording are never rewritten.
3. Reusing an object on several pages re-registers a locator on each page — no "see earlier".
4. An object that cannot be reconstructed as editable data is preserved as a *labelled raster*
   (`raster_figure_labelled`) and its loss of editability is recorded.
5. A missing figure is never replaced by an unrelated image; the page keeps a labelled gap
   plus an abstention row.

## Where the images come from

`figures.py` derives the region from the caption's bounding box (`pdftotext -bbox-layout`,
band above the caption, or below it when the caption sits at the top of the page) and crops
it with `pdftoppm`, then inspects the pixels. Without poppler the region may still be computed
and recorded, but the image stays unattached and the run abstains — nothing is drawn by hand.
