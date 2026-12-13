# Tolerance, comparison and deviation-attribution rules

## Tolerance

A comparison can only be graded when the case declares a tolerance for the
metric. The tolerance record is
`{kind, value, source_kind, evidence}` with `kind` in
`relative`, `absolute`, `absolute_or_relative`.

* No claimed value -> verdict `no_reference`.
* Claimed value but no tolerance -> verdict `no_tolerance_declared`.
* Both present -> the deviation is graded.

For `relative`, the deviation used is `|measured - claimed| / |claimed|`; if the
claimed value is zero the absolute deviation is used instead. For
`absolute_or_relative`, the value passes if **either** deviation is inside the
limit.

## Verdicts

| verdict | condition |
|---|---|
| `within_tolerance` | deviation inside the declared tolerance |
| `explained_deviation` | outside tolerance and a sourced attribution explains it |
| `unexplained_deviation` | outside tolerance and no sourced attribution exists |
| `no_reference` | no numeric claimed value with provenance |
| `no_tolerance_declared` | a claimed value exists but no tolerance |
| `not_measured` | the metric did not resolve from the run output |
| `not_run` | the method did not produce a result (error/timeout/missing module) |

## Attribution

An attribution is `{method_id, metric_id, cause, explanation, confidence,
evidence}` with `cause` in:

`environment`, `data`, `implementation`, `paper_insufficient`,
`method_inherent`, `nondeterminism`.

An attribution **only** converts an `unexplained_deviation` into an
`explained_deviation` when (a) its `cause` is in the controlled list and (b) at
least one of its evidence entries resolves. An attribution whose evidence does
not resolve is kept in the record but explains nothing, and is reported as a
failure. This prevents "explained by hand-waving".

An attribution targets a comparison by the most specific key it supplies:

| keys present | matches |
|---|---|
| `method_id` + `metric_id` | that exact `(method, metric)` comparison |
| `metric_id` only | every method that reports that metric (a cause shared by the implementations) |
| `method_id` only | every metric that method reports |

Only an attribution that matches no comparison at all is reported as an
`attribution_orphan` refusal. This keeps an honest, sourced but succinct
attribution from being discarded for leaving out the other key.

Deviations that lack a reference or a tolerance are never called explained or
unexplained; they are reported as `unclassifiable` so a human can supply the
missing piece.
