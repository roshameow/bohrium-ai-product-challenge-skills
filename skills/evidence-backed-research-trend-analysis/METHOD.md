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

### Trend eligibility gate

A *trend* is claimed only when there are at least `min_records_for_trend` dated
records (default 3) **and** at least `min_years_for_trend` distinct years
(default 3). A one-year corpus is a snapshot and two adjacent years are below
the threshold; in both cases the distribution is still reported with
`trend_supported: false` and a `TREND_NOT_SUPPORTED` refusal, and the summary
is explicitly "descriptive only".

### Ambiguous dates

`detect_ambiguous_year_fields` inspects each date field for several plausible
years (`"2019/2020"`), a fuzzy period (`"Spring 2020"`, `"circa 2021"`,
`"in press"`) or an order-ambiguous day/month string. The declared basis year is
used, every such field is listed in `uncertainty.ambiguous_dates`, and an
`AMBIGUOUS_DATES` refusal is emitted — nothing is silently coerced.

### Statistics with uncertainty

`trend_statistics` reports, for the dated distribution: the OLS
`slope_per_year` with its `slope_stderr` and a 95% `slope_ci95`, `r_squared`,
`mean_count`, `sd_count`, and one **Poisson-style 95% count interval** per year
(`count ± 1.96·sqrt(count)`). The `conclusion` states plainly whether the slope
interval excludes zero or includes it. Nothing here gates a claim: for a one- or
two-year corpus the numbers are still computed but the conclusion says the
statistics are descriptive only. `changepoint_rule` publishes the exact
thresholds (`inflection_ratio`, persistence, level floors) so a reviewer can
recompute the changepoint decision.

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
- **Canonical topic aliases** (synonyms/abbreviations) are never merged by the
  engine. It surfaces candidate pairs under `merge_candidates` (substring,
  token overlap, plausible acronym) with a `MERGE_CANDIDATES_PENDING` refusal.
  A merge happens only through an author-declared `topic_aliases` entry whose
  evidence resolves exactly; accepted aliases are recorded in `topic_merge_map`
  and rejected ones in `rejected_or_incomplete_aliases`.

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
   citation counts** for that phase. The output carries `citation_policy` and
   `citation_handling` stating that a missing count is omitted, never imputed,
   and that a global citation ranking is never used.

Every selected work carries a composed `justification` (its roles and the
reasons for them). `coverage` lists observed topics, topics covered by
representatives, topics with no representative, and source types covered; each
phase also reports its own `topics_covered_by_representatives` /
`topics_missing_representative`. Each phase's list is capped by
`max_representatives_per_phase` (default 40) with coverage-first priority; works
past the cap are disclosed under `capped_out` with the reason, so a wide corpus
cannot explode the list and nothing is silently dropped.

### Coverage table

`coverage_table` (artifact `coverage_table.json`) is the independent
comparison surface: `per_year` (records, topics, source types, access,
`record_ids`), `per_phase` (records, topics, representatives, missing topics,
`record_ids`), a `topic_phase_matrix`, and access / source-type breakdowns.
Every count is a pure function of the same rows the annual distribution uses.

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
silently dropped. When **no** gap claim is asserted, the result records
`no_defensible_gap: true` with a `refusal_reason` and a `NO_DEFENSIBLE_GAP`
refusal; that is honest refusal, not failure, and the run stays `complete`.

## 5b. Machine-readable refusals

Every honest limitation is emitted as a `refusals[]` entry with
`{code, scope, reason, detail?}`. Codes include `NO_RECORDS`,
`NO_DATED_RECORDS`, `TREND_NOT_SUPPORTED`, `NO_DEFENSIBLE_GAP`,
`REJECTED_GAP_CLAIMS`, `REJECTED_TOPIC_RELATIONS`, `REJECTED_TOPIC_ALIASES`,
`UNRESOLVED_EVIDENCE`, `UNDATED_RECORDS`, `AMBIGUOUS_DATES`,
`DUPLICATE_RECORDS`, `LOCATOR_ONLY_EVIDENCE` and `MERGE_CANDIDATES_PENDING`.
The default result shape exposes `refusals`; a declared contract exposes it
when the contract or field synonyms name it.

## 5c. Duplicate records

`detect_duplicate_records` groups records that share a normalised title/year
(a shared source path is deliberately **not** a key, because one JSONL corpus
file legitimately holds many distinct records). Duplicates are **retained** (one
row per supplied source), listed in `uncertainty.duplicate_records`, and
reported with a `DUPLICATE_RECORDS` refusal — they are never silently dropped or
double-counted.

## 5d. Screening protocol

`screening_protocol` (artifact `screening.json`) records the prospective
retrieval and screening scope: `search_strategy`, `databases`,
`inclusion_criteria`, `exclusion_criteria`, the per-record `decisions`, and the
counts `n_screened` / `n_included` / `n_with_limits`. An unreadable, metadata-
only or undated source is retained in the record table and marked
`included_with_limits` with the reason; it is never dropped. This is a
replayable protocol over a finite corpus, not a claim of global recall.

## 5e. Change records

`run_manifest.change_records` logs what each protocol stage produced
(`prepare` → `author` → `finalize`) with the engine version and no timestamps,
so the record is deterministic and diff-friendly.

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
Material text is read through a process-local cache keyed by path and mtime, so
a large corpus with many evidence entries does not re-read the same file once
per entry; the cache never persists and cannot change a verdict.

## 8. Case-shape matrix

`tests/case_shape_matrix.py` exercises 45 synthetic contract/corpus shapes
(flat/nested/array/rubric/checklist contracts, case ids in several positions,
tiny and 120/150-record corpora, one-year and two-year corpora, a single-year
spike, missing years, ambiguous dates, duplicates, CJK titles, evidenced and
unevidenced topic merges, absent defensible gaps, a bounded-proposal gap,
supplied-only citation leaders, unmappable nested required fields, enum status
fields, an empty corpus, an all-undated corpus, a malformed `case.json`, pointer
evidence, and the additive deliverables: coverage tables, trend statistics,
screening protocol, representative justification/cap disclosure and change
records). The matrix is documented in `references/case-shape-matrix.md`.
