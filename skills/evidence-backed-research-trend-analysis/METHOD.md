# Method

This document explains every decision rule the engine applies. The engine is
`scripts/trend.py`; it is pure standard library and deterministic.

## 0. Inputs and the two phases of work

The Skill separates *reading* from *computing*:

- The **Agent** reads the actual sources and authors `/app/work/analysis.json`:
  a record table (one row per source) plus optional, evidence-gated claims.
- The **engine** derives every trend, evolution, representative and gap
  product from that table, and validates that every claim is sourced.

Nothing in the engine invents a year, a topic, a representative or a gap.

## 1. Records and the year basis

For each supplied source the author fills one record with `record_id`,
`source_path`, `title`, `source_type`, `access`, `topics`, an optional
`citations` count and at least one `evidence` entry. A record may declare
alternative years: `year` (printed), `online_year`, `preprint_year`, or a
`candidate_years` object.

`year_basis` names the basis used for the headline distribution. The engine
never infers a year from a filename or a label; if no usable year is present the
record is `undated` and is excluded from the distribution but retained in scope
counts.

## 2. Time trend

Given the chosen basis:

- `annual_counts[year] = number of records with that year`;
- `yoy_growth` reports each year-over-year change and marks `sparse` years
  (`< 2` records on either side);
- `cagr` is `(last/first)^(1/span) - 1` when the span and endpoints are usable;
- `slope_per_year` is the ordinary least-squares slope of count on year;
- `trend_summary` is generated text, never hand-written.

### Changepoint rule

A year `y` is a **sustained inflection** when:

1. at least two of the three preceding years are populated;
2. the window `[y, y+p)` (persistence length `p`, default 2) is fully populated,
   and **every** year in it is strictly above the median of `[y-3, y-1]`;
3. the **median** of `[y-3, y-2, y-1]` is at least `min_local_level` (default 1) and the median post level is at least `min_after_level` (default 3), so a 1->2 wobble is not a trend but a genuine 1->20 rise is;
4. the ratio `mean(y+1 .. y+p) / mean(y-3 .. y-1)` is `>= 1.75` (up) or
   `<= 1/1.75` (down).

Because every year in the post window must exceed the prior mean, a single-year
spike cannot be reported as a trend. The whole rule is only applied when the
corpus has at least `min_total_records_for_inflection` (default 8) dated
records.

### Consolidation

A level shift often ramps over several years, so consecutive same-direction
years can each satisfy the rule. They are collapsed into **one changepoint**,
reported at the onset year with a `span` and the peak ratio, so one transition
is not reported as three inflections.

### Fluctuation rule

A populated year whose count deviates by more than `2 * sqrt(local_mean)` from
the mean of its immediate neighbours is reported under `fluctuations` with
`reason = single-year deviation without persistence`. Fluctuations are never
promoted to trends.

### Year-basis sensitivity

`year_basis_sensitivity` recomputes the full distribution and the changepoints
under every basis present in the records and reports:

- `robust_up_years` / `robust_down_years` — inflections that survive every basis;
- `basis_changes_conclusion` — true when the inflection set differs across bases.

This is the required "数据口径对结论的影响" statement.

## 3. Topic evolution and phases

`topic_timeline` gives each topic a first year, last year and per-year counts.
`topic_cooccurrence` counts topic pairs.

- **Appearance** is derived: a topic with at least
  `min_topic_records_for_appearance` (default 2) records, dated at its first year.
- **Decline** is derived: no supplied record for that topic in the last 3+ years
  of the corpus.
- **Merge / split / term drift** are *authored* relations. They are accepted
  only when `type` is valid **and** the relation carries evidence that resolves.
  Otherwise the relation is listed under `rejected_or_incomplete_relations`.
  Accepted relations are labelled `bounded_inference`, never `source_fact`.

### Phase division

Phases are either declared in the analysis (each with a `basis` and evidence) or
derived from the detected changepoint years. Derived phases are consecutive
half-open year intervals between changepoints, capped at `max_phase_count`
(default 6); a phase with no records is dropped. Every phase states its
boundary basis.

## 4. Representative works

Selection is per phase, never a single global ranking:

1. for each topic active in the phase, the earliest record (origin) and the
   latest record (activity);
2. every record that co-occurs across two or more topics (bridging work);
3. the top two supplied citation counts **only when the corpus actually supplies
   citation counts** for that phase.

`coverage` lists observed topics, topics covered by representatives, topics
with no representative, and source types covered. If a topic is uncovered the
report says so instead of silently padding the list.

## 5. Research gaps

Accepted gap types: `repeatedly_raised_unresolved`, `method_boundary`,
`unresolved_conflict`, `evidence_limitation`, `bounded_proposal`.

Every gap must carry:

- `raised_by` — at least one real `record_id` (three for repeatedly-raised);
- `resolved_by` — must be empty, otherwise it is not a gap;
- `checked_scope` — the retrieval scope actually examined;
- `inclusion_criteria` / `exclusion_criteria` — why records were in or out;
- `absence_statement` — bounded wording, with `not_global_absence: true`;
- `evidence` — at least one resolvable excerpt.

`repeatedly_raised_unresolved` additionally needs its records to span at least
two years or two phases. Rejected or incomplete gap claims are reported, not
silently dropped.

## 6. Evidence resolution

Evidence is `{"path": ..., "locator": ..., "excerpt": ...}` or
`{"pointer": ..., "excerpt": ...}`.

- For a readable text material the excerpt is matched after Unicode/whitespace
  normalization; failure is a hard validation error.
- For a binary/non-text material the locator is retained with level
  `locator_only`; the excerpt is *not* machine-verified and the run stays honest.
- A path that escapes the input directory is rejected.
- A JSON pointer must resolve inside `case.json`.

## 7. Determinism and policy

Every ordering is a stable sort on a declared key (year, then `record_id`,
then input order). JSON is written with `ensure_ascii=False`, fixed key order
and no floating-point formatting beyond 4 decimals. Identical input, analysis
and policy yield byte-identical core artifacts. `policy` overrides are recorded
in `substantive_result.json.run_manifest.policy` so a result can be replayed.
