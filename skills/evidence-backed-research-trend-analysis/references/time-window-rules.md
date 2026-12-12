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
the single most common false trend claim ("output doubled in year X").

## Wording

- "the N supplied records show ..." not "the field produced ...".
- "the rise is robust to the printed and online bases" only when the
  sensitivity block supports it.
- "no sustained level shift met the threshold" is a legitimate result.
