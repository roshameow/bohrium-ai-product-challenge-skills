# Figure selection

The figure plan is derived from the requested summaries and comparisons, not from
a canned dataset answer. It is written to `figure_plan` in `result.json` and every
planned chart is rendered to SVG **by default**; `--no-figures` skips only the
rendering. Each plan entry records `rendered`, the path, the byte size, the
sha256 and the number of plotted observations, and a chart whose data cannot be
plotted is recorded `rendered: false` with the reason instead of shipping an
empty placeholder.

| Data shape | Recommended chart | Why |
|---|---|---|
| continuous outcome x unordered group | `box_strip` (box + raw points) | keeps spread and n visible; a mean-only bar hides both |
| single continuous distribution | `histogram` (Freedman-Diaconis bins, minimum 5) | shows shape and the mean together |
| continuous x continuous | `scatter` (regression only if requested) | raw relationship; no implied trend |
| time/order x continuous | `line` (sorted within group) | ordering matters; no unrequested smoothing |
| categorical x categorical | `grouped_bar` with the table | counts stay readable |
| paired two-condition design | `paired_slope` (one line per subject) | a between-group box would hide the pairing |
| proportion against a null | `proportion_bar` (observed success and failure counts) | shows the denominator the interval is built on |
| many-variable association | `correlation` (up to ~12 variables) | avoids unreadable labels |

Rules applied to every figure:

- no pie/donut charts for unordered comparisons;
- no truncated bar baseline for a group difference;
- raw observations stay visible for small samples;
- units stay in the axis labels;
- no dual axes.

The SVG renderer is dependency-free and deterministic; the six common layouts
(box-strip, scatter, histogram, grouped bar, paired slope, proportion bar) are
implemented. A chart with no plottable observations, and any layout without an
implementation, is reported as not rendered with the reason, and `REPORT.md`
names the files that were written.

Values are read through `dio.to_number`, so a numeric column that carries an
inline unit (`"25.27 MPa"`) plots the same values the statistics used; the strict
`to_float` rule that the cleaning ledger relies on is unchanged (`3,1` is still
left unparsed and reported).
