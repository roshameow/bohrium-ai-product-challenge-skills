# Multiple candidate implementations, cross-checks and convergence

A case can ship more than one plausible implementation of the same numerical
method. The Skill never silently picks one: each candidate runs in its own
subprocess and the report states which candidate is the primary reproduction
target and why.

## Method justification

Each method may carry a `justification` string. Use it to say, in one sentence,
why this candidate is the paper's method or why a second candidate is still
worth running. The justification is copied into the report's method view; it is
never inferred from a filename.

## Cross-method checks

A cross-check grades the **direct disagreement between two implementations of
the same metric**, independently of the paper's claimed value:

```json
"cross_checks": [
  {"check_id": "X01", "metric_id": "MET01",
   "method_id_a": "M01", "method_id_b": "M02",
   "tolerance": {"kind": "relative", "value": 0.001,
                 "source_kind": "case_declared",
                 "evidence": [{"pointer": "/tolerances/final_value",
                               "excerpt": "relative"}]},
   "note": "fourth- vs second-order at the paper's step count"}
]
```

* `deviation_absolute = |a - b|`, `deviation_relative = |a - b| / max(|a|,|b|)`.
* The tolerance falls back to the metric's own tolerance when the check declares
  none.
* Verdicts: `within_tolerance`, `method_deviation` (an open item and a refusal),
  `no_tolerance_declared`, or `not_computable` when a method did not measure the
  metric.

This is what lets a report say *the two plausible implementations agree to
5.9e-7 relative* without pretending that a single number proves reproduction.

## Convergence (step-size) studies

A sweep reruns a method over a declared parameter grid and records the measured
metric and the error against a reference at each point:

```json
"sweeps": [
  {"sweep_id": "SW01", "param": "N", "values": [100, 200, 400, 800],
   "metric_id": "MET01", "reference": 0.9428256185740149,
   "expected_order": 4,
   "evidence": [{"path": "materials/paper.md",
                 "excerpt": "y(5) = 0.9428256185740149"}]}
]
```

* `reference` may be a number or `reference_metric` (a metric whose claimed value
  is the reference). Without one, the sweep still records the metric values but
  no error and no observed order.
* The observed order is the **magnitude of the log-log slope** of the error
  against the swept parameter. Both the parameter and its inverse are tried,
  because a paper may refine by step count (`error ~ N^-p`) or by step size
  (`error ~ h^p`). The convention that matches a declared `expected_order` is
  recorded (`matched_convention`); it is never assumed.
* The **trend is inspected before the magnitude**: a slope that is positive in
  the parameter means the error grows as the grid is refined, which is
  divergence, not order-p convergence. A diverging sweep with a declared order
  is `order_match: false` and a `convergence_order_mismatch` refusal, even when
  `|slope|` happens to sit near the expected `p`.
* A sweep whose error is **exactly zero at every point** has no observable
  order: `order_match` is `null` and it is neither a match nor a mismatch.
* Otherwise `order_match` is `true` when either convention lands within
  `max(0.5, 0.25 * |expected_order|)`; a mismatch is an open item and a refusal.
* Runs are bounded by `policy.max_sweep_points` (default 12) per sweep and
  `policy.max_sweep_runs` (default 60) in total across all sweeps and methods; an
  over-long or over-budget sweep is truncated with `truncated: true` (and
  `budget_exhausted: true`), never silently. Unreached grid points are recorded
  with `run_status: budget_exhausted`.

A convergence study is the evidence that a claimed order is real: it shows the
error falling at the declared power as the step size is refined, rather than
repeating the paper's order as a fact.
