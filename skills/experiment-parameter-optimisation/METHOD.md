# Method

Version: 1.0.0

This page explains the method itself: what is computed, why these three phases, what the
surrogate and the acquisition function are, how the trade-off between response and cost
is decided, and what the numbers do **not** mean.

## 1. The problem this method actually solves

Given

- a response `y(x)` that is modelled from the case's own quantitative content,
- a finite declared domain `x ∈ D1 × ... × Dk` from the equipment and organiser terms,
- hard limits `g_i(x) ≤ 0` from equipment range, material rating, safety bound and
  organiser rules,
- budget items `b_j(x) ≤ L_j` in money, instrument hours, consumables and runs,
- a required validation run that must be charged before a setting counts as executable,
- and three candidate plans to compare,

find the point of the declared domain with the best response among the **feasible** ones,
report how far every rejected point is from feasibility, and state how sensitive the
answer is to each parameter.

The deliverable is not "a good parameter table". It is a decision with arithmetic,
rejections with attribution, and a search whose every step another person can replay.

## 2. Why three phases

| Phase | Purpose | Why not only this phase |
|---|---|---|
| Grid (exhaustive or declared stride) | certifies coverage of the declared space; makes the feasible set explicit; produces the normalisation scale | a full factorial over a large space burns the evaluation budget before the interesting region is isolated |
| Coordinate descent from the best grid point | improves the incumbent cheaply along axes, and shows per-axis local behaviour | stalls on compensated ridges (for example temperature × time at constant dose), where the best move is a joint one |
| Seeded constraint-aware sequential design | chooses the next point from a fitted surface, so a capped or strided grid can still land near the optimum | without a feasibility model it spends picks on regions already known to be infeasible |

Keeping the phases separate is a scoring decision as much as a technical one: the trace
shows *which* phase produced the recommendation, so a reader can re-derive it.

## 3. Arithmetic

All arithmetic is `decimal.Decimal`. Parameters, constants, derived quantities and
thresholds are exact for decimal inputs; a threshold test never sees a rounded value.
Reported Decimals are shortened to 10 places at serialisation only. Inequalities keep
their original direction and strictness. Slack is defined as `limit − quantity` for
`≤`/`<` comparisons and `quantity − limit` for `≥`/`>`; a single-comparison constraint
therefore reports a signed margin, which is what the binding-constraint and sensitivity
tables consume.

Derived quantities are evaluated in declaration order, so a cost expression can use an
earlier well-count expression. The four validation variables (`validation_runs`,
`validation_cost`, `validation_hours`, `validation_consumables`) are injected into every
candidate environment, which is how the required confirmation run is charged to the same
budget as the run it validates. The engine reports `validation_charge.charged`; a model
that declares a validation run and never consumes it is flagged, because its budget
arithmetic is optimistic.

## 4. Scoring and ranking

With one objective, the composite score is the signed objective value (larger is always
better). With several, each objective is min–max normalised on a scale fixed by the grid
phase, so a point added by a later phase stays comparable with the grid, and the weighted
sum is divided by the total weight. Ranking is `score desc`, then cost, then time, then
candidate index — published in `resources/engine-constants.md`.

Feasibility is decided before ranking. An infeasible point with a better response is
reported with its response for magnitude only, never recommended; this is the single
most common failure mode in generic parameter advice, where the "best" setting quietly
exceeds a material rating or the budget.

## 5. The sequential phase in detail

- **Surrogate.** A quadratic response surface on `[-1, 1]`-scaled parameters:
  intercept, linear, square and pairwise interaction terms, fitted by ridge regression
  (`λ = 0.001`) through normal equations with partial pivoting. Pairwise terms matter:
  a compensated ridge is invisible to an additive model, which is exactly where
  coordinate descent stalls. Targets are standardised before fitting, so the exploration
  weight is comparable across response scales.
- **Uncertainty.** `σ(x) = sqrt(residual MSE + λ) · (0.5 + 0.5·min(1, d/2))`, where `d`
  is the Euclidean distance in scaled parameter space to the nearest evaluated point.
  The distance factor is bounded so an unsampled corner cannot dominate the acquisition
  by distance alone.
- **Feasibility model.** A second ridge fit on the 0/1 feasibility indicator, passed
  through a logistic with slope 2, gives `p_feasible(x)`. No candidate is hard-filtered:
  an unexpected feasible region can still be discovered, but a region the constraint
  model has already rejected is not preferred.
- **Acquisition.** `p_feasible · (mean_z + β·σ_z) − (1 − p_feasible)`, with `β` the
  declared exploration weight (default 0.15). The mean term keeps the phase exploitative;
  the uncertainty term keeps it from ignoring unsampled space.
- **Seed.** Initial design points are drawn with `random.Random(seed)`; every tie is
  broken by index, so two runs of the same model are identical. The seed, the surrogate
  name, the acquisition name and the ridge penalty are stamped into the trace.
- **Honest outcome.** If no candidate improves the incumbent, the phase says so
  (`observed_improvement ≤ 0`, `relative_change_pct < 0`) and the patience rule stops it.
  A trace that shows "sequential design added nothing, and here is the proof" is a
  correct result, not a failure.

## 6. Sensitivity and the response/cost trade-off

- **One-at-a-time (OAT)** sweeps: at the recommendation, move one parameter across its
  whole declared domain, holding the rest fixed. This yields the per-parameter feasible
  interval (the contiguous run of feasible domain values around the recommendation), the
  cost range, and the response range.
- **Tornado order** ranks parameters by the composite spread across their OAT sweep: the
  highest bar is where the response is most sensitive, which is where a bench error is
  most expensive.
- **Binding constraint** is the smallest positive slack at the recommendation; it bounds
  further movement and names the term a requester would have to renegotiate.
- **Measurement resolution** compares each OAT response range with the standard error of
  the mean implied by the declared CV and replicate count. A parameter whose domain
  effect is below that noise is reported `distinguishable: false` — moving it cannot be
  demonstrated by the declared readout, however the model ranks it.
- **The budget trade-off** is explicit rather than rhetorical: the cost-boundary is a
  hard item, its slack is reported for every candidate, and `relaxation_analysis` states
  arithmetically how many additional points (and which one) a relaxed limit would open.
  That is the number behind "how much response we would gain for how much money", and it
  is labelled hypothetical because the analyst may not revise a source-stated limit.

## 7. Where the response model comes from

In order of preference:

1. a quantitative law, calibration or trend stated in the case sources;
2. a monotone relationship the sources state in words (for example "signal rises with
   dose and saturates"), written as the simplest expression that respects it;
3. a labelled assumption, recorded in `change_record`, with a confirmation item naming
   the artifact that would replace it.

The third case is legitimate only while it is labelled. A surrogate fitted to an
assumption predicts the assumption's consequences, not the experiment's response — the
result says so in `method_limits` and `uncertainties`.

## 8. What the numbers do not mean

- Feasibility is arithmetic over declared prospective limits: not a booking, not a
  delivered lot, not an approval, not a safety clearance.
- The predicted response and its interval are disclosure, not measurement. The interval
  only propagates the declared CV and replicate count; it does not include model error.
- A capped search has found the best feasible point *seen*. When the cap fires, the
  result reports the untried remainder and does not claim optimality.
- A plan that is feasible is not automatically good; the gap to the recommendation is
  reported so the comparison is explicit.

## 9. Failure modes this method is designed to make visible

| Failure it prevents | How |
|---|---|
| "best" value outside a rating or the budget | limits are constraints with slacks; infeasible points are never ranked first |
| cost arithmetic that forgets the validation run | validation variables are injected and the charge is checked |
| a search with no stopping rule | the stop decision names the rule, the count and the untried remainder |
| an unreproducible suggestion | seed, rules and constants are published and stamped |
| a missing quantity filled in by intuition | the model cannot reference an undeclared name; the gap becomes an uncertainty |
| an unconfirmed safety point presented as settled | confirmation items carry role, artifact and state; only `confirmed` with evidence is an approved fact |
