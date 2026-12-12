# Representative-work and gap rules

## Representative works

Selection is per phase, per topic — a single global citation ranking is
forbidden because it systematically misses method-origin work in the long tail.

Pick, in order:

1. earliest record for the topic in the phase (origin);
2. latest record for the topic in the phase (activity);
3. every multi-topic bridging record;
4. the top supplied citation counts **only when citation data actually exists**.

Report coverage: which observed topics have no representative, which source
types are covered. State the rule in the output so a reviewer can re-derive the
list.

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

## Conflicts

A `unresolved_conflict` keeps both sides, names the records, and states why the
corpus cannot adjudicate. Do not resolve a conflict by vote count.
