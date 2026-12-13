# Figure selection

The figure plan is derived from the requested summaries and comparisons, not from
a canned dataset answer. It is always written to `figure_plan` in `result.json`;
SVG rendering happens only with `--write-figures`.

| Data shape | Recommended chart | Why |
|---|---|---|
| continuous outcome x unordered group | `box_strip` (box + raw points) | keeps spread and n visible; a mean-only bar hides both |
| single continuous distribution | `histogram` (Freedman-Diaconis bins, minimum 5) | shows shape and the mean together |
| continuous x continuous | `scatter` (regression only if requested) | raw relationship; no implied trend |
| time/order x continuous | `line` (sorted within group) | ordering matters; no unrequested smoothing |
| categorical x categorical | `grouped_bar` with the table | counts stay readable |
| many-variable association | `correlation` (up to ~12 variables) | avoids unreadable labels |

Rules applied to every figure:

- no pie/donut charts for unordered comparisons;
- no truncated bar baseline for a group difference;
- raw observations stay visible for small samples;
- units stay in the axis labels;
- no dual axes.

The SVG renderer is dependency-free and deterministic; the four common layouts
(box-strip, scatter, histogram, grouped bar) are implemented. Other layouts are
described in the plan but not rendered, and the report says so.
