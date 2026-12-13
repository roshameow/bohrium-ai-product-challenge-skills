# Representative-work and gap rules

## Representative works

Selection is per phase, per topic — a single global citation ranking is
forbidden because it systematically misses method-origin work in the long tail.

Pick, in order:

1. earliest record for the topic in the phase (origin);
2. latest record for the topic in the phase (activity);
3. every multi-topic bridging record;
4. the top supplied citation counts **only when citation data actually exists**.

The output records `citation_policy` and `citation_handling` stating that a
missing citation count is omitted, never imputed, and each phase's
representative list is capped by `max_representatives_per_phase` (default 40)
with coverage-first priority, so a wide corpus cannot explode the list. Works
past the cap are disclosed under `capped_out` with the reason, and every
selected work carries a composed `justification`. Report coverage: which
observed topics have no representative, which source types are covered, and the
per-phase `topics_missing_representative`. State the rule in the output so a
reviewer can re-derive the list (see the independent `coverage_table`).

## Research gaps

A gap is a bounded claim, not a missing keyword. Accepted types:
`repeatedly_raised_unresolved`, `method_boundary`, `unresolved_conflict`,
`evidence_limitation`, `bounded_proposal`.

Required fields: `raised_by` (real records), `resolved_by` (must be empty),
`checked_scope`, `inclusion_criteria`, `exclusion_criteria`,
`absence_statement`, `evidence`. Accepted gaps carry `not_global_absence: true`.

Additional gates:

- `repeatedly_raised_unresolved`: at least 3 records spanning at least 2 years
  or 2 phases.
- A gap with any resolving record is rejected.
- "Insufficient information" is not an exclusion reason and not a gap.

Wording template:

> Within [checked scope], no supplied source [resolves X]; this is a
> retrieval-scope gap and does not establish universal absence.

When no gap claim is asserted at all, the result says so honestly:
`research_gaps.no_defensible_gap` is `true`, `refusal_reason` is populated, and a
`NO_DEFENSIBLE_GAP` refusal is emitted. That is a refusal, not a failure: the run
stays `complete`. Only an *authored* claim that fails its gates (missing scope,
criteria or exact evidence) moves the run to `partial` and is listed under
`rejected_or_incomplete`.

## Conflicts

A `unresolved_conflict` keeps both sides, names the records, and states why the
corpus cannot adjudicate. Do not resolve a conflict by vote count.
