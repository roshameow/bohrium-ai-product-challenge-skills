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
   citation counts** for that phase. The output carries `citation_policy`
   stating that a missing count is omitted, never imputed.

`coverage` lists observed topics, topics covered by representatives, topics
with no representative, and source types covered. Each phase's list is capped
by `max_representatives_per_phase` (default 40) with coverage-first priority, so
a wide corpus cannot explode the list. If a topic is uncovered the report says
so instead of silently padding the list.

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

`detect_duplicate_records` groups records that share a normalised title/year or
source path. Duplicates are **retained** (one row per supplied source), listed
in `uncertainty.duplicate_records`, and reported with a `DUPLICATE_RECORDS`
refusal — they are never silently dropped or double-counted.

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

## 7b. Synthesis statement and statements

After the four products, status and refusals are derived, the engine adds:

- `synthesis_statement` — one deterministic, length-bounded (<= 1800 characters)
  snapshot statement covering the supplied question, finite scope, time trend
  and year-basis sensitivity, topic evolution phases/events, representative
  coverage, accepted gaps (or the honest no-gap reason), refusal codes and
  uncertainty counts. It uses only already-derived values; no new count or
  external claim is introduced. A contract field named `statement`, `synthesis`,
  `synthesis_statement`, `research_statement`, `review_statement`,
  `conclusion_statement`, `narrative`, `review` or `literature_review` maps to
  it; the legacy `summary`/`answer`/`conclusion` fields use the same statement.
- `statements` — an evidence-linked list of the derived trend, evolution,
  representative-selection and gap statements. Each entry carries
  `statement_id`, `kind`, `statement`, `epistemic_class`, `confidence`,
  `evidence_records` and any exact `evidence` entries supplied by the author.
  `claims` / `findings` retain the legacy claim IDs, fields and ordering.

This layer is purely additive: it never relaxes an evidence gate, never creates
a new refusal code, and never changes a `complete`/`partial` decision.

## 8. Case-shape matrix

`tests/case_shape_matrix.py` exercises 29 synthetic contract/corpus shapes
(flat/nested/array/rubric/checklist contracts, case ids in several positions,
tiny and 120-record corpora, one-year and two-year corpora, a single-year
spike, missing years, ambiguous dates, duplicates, CJK titles, evidenced and
unevidenced topic merges, absent defensible gaps, supplied-only citation
leaders, unmappable nested required fields, enum status fields, an empty corpus,
a malformed `case.json` and pointer evidence). The matrix is documented in
`references/case-shape-matrix.md`.
