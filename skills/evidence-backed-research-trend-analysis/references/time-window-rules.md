# Time-window and year-basis rules

## Year basis

Choose exactly one headline basis and say why:

- `printed` — the issue/volume year (most stable for venue-level output);
- `online` — the online-first year (moves output earlier, can create a spike
  when a backlog is released);
- `preprint` — the first preprint posting year (earliest, noisiest).

A source may carry several candidate years. Record each one; the engine
recomputes the whole distribution under every basis present and reports whether
the inflection set changes (`year_basis_sensitivity.basis_changes_conclusion`).
Never silently mix bases in one distribution.

## Window rule

- Default bins are calendar years on the basis year.
- If the case declares windows, use them as **half-open** `[start, end)` and map
  each record by its basis year; a record on a boundary belongs to exactly one
  window.
- Sparse years (`< 2` records on either side of a year-over-year change) are
  marked `sparse` and must not be read as a real acceleration.
- A missing year is not inferred. The record stays in scope counts and is listed
  as `undated`.

## Changepoint vs fluctuation

A year is a sustained inflection only when the level **strictly after** the
event year is elevated/depressed by at least the configured ratio for the
persistence length. Otherwise a one-year spike is a fluctuation. This prevents
the single most common false trend claim ("output doubled in year X"). The
exact thresholds are published in `time_trend.changepoint_rule`, and the
per-changepoint `before_mean` / `after_mean` / `ratio` / `span` /
`evidence_records` make the decision independently checkable.

## Statistics with uncertainty

`time_trend.statistics` reports the OLS slope with its standard error and a 95%
confidence interval, R², and one Poisson-style count interval per year
(`count +/- 1.96*sqrt(count)`). The `conclusion` states whether the slope
interval excludes zero. These quantities are descriptive: they inform the
trend judgement but never manufacture one, and on a one- or two-year corpus
they are explicitly marked descriptive-only.

## Trend eligibility

A *trend* is claimed only when there are at least `min_records_for_trend` dated
records (default 3) **and** at least `min_years_for_trend` distinct years
(default 3). A one-year corpus is a snapshot; two adjacent years are below the
threshold. In both cases the distribution is still reported, but
`time_trend.trend_supported` is `false`, the summary says "descriptive only",
and a `TREND_NOT_SUPPORTED` refusal is emitted. Slope and catch-up figures are
never labelled a trend below the threshold.

## Ambiguous dates

A single date field can carry several plausible years (`"2019/2020"`), a fuzzy
period (`"Spring 2020"`, `"circa 2021"`, `"in press"`) or an order-ambiguous
day/month string. The declared basis year is still used, but every such field is
listed in `uncertainty.ambiguous_dates` with its `kind`, and an `AMBIGUOUS_DATES`
refusal is emitted. The engine never silently picks one and hides the other.

## Wording

- "the N supplied records show ..." not "the field produced ...".
- "the rise is robust to the printed and online bases" only when the
  sensitivity block supports it.
- "no sustained level shift met the threshold" is a legitimate result.
