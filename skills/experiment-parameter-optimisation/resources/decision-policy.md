# Decision Policy

Version: 1.0.0. This page is the authority for every status word, ranking rule and
rejection record in a result. `scripts/validate_result.py` checks the vocabulary;
`scripts/param_optimizer.py` and `scripts/build_result.py` apply it.

## 1. Candidate status

A candidate is one point of the declared finite domain.

| Status | Condition | Consequence |
|---|---|---|
| `feasible` | every hard constraint **and** every budget item holds | may be ranked and recommended |
| `infeasible` | at least one hard constraint or budget item fails, and nothing is unknown | must carry attribution; contributes to the failing-check histogram |
| `unknown` | an expression could not be evaluated, or a parameter is missing/outside the domain | never ranked, never recommended, never counted as pass |

Evaluation order is fixed: derived values, then hard constraints, then budget items,
then soft constraints, then objectives. A model error while computing a derived value
makes the whole candidate `unknown`; a model error inside one constraint makes that
check `unknown` and the candidate `unknown` unless another check already failed.

`soft_constraints` never change feasibility. They are reported so a reader can see how
far a recommendation is from a stated preference.

## 2. Ranking

1. higher composite score;
2. then lower cost (budget item of kind `cost`);
3. then lower time (kind `time`/`hours`);
4. then lower candidate index (evaluation order).

The order is published in `resources/engine-constants.md`. Rankings are computed among
`feasible` points only; an infeasible point with a higher objective is never promoted,
and its objective value is shown for magnitude only.

## 3. Recommendation status

| Status | Condition | Required companion content |
|---|---|---|
| `recommended` | at least one feasible point exists | candidate id, setting, objective estimate with predicted interval, per-parameter feasible interval, binding check and slack, budget usage, evidence ids |
| `none` | no feasible point exists | failing-check histogram, smallest blocking set, relaxation analysis labelled hypothetical, owner escalation |

A recommendation never implies approval. `confirmation_summary.unresolved > 0` means the
setting is arithmetic until those items close.

## 4. Case status

| Status | Condition |
|---|---|
| `success` | a feasible recommendation exists, all seven areas are populated, no contract field is missing, no cited evidence id is unlocatable, no candidate is `unknown` |
| `partial` | a recommendation exists but a declared section, contract field or evidence locator is missing, or some candidates are `unknown`, or a required validation charge is not wired in |
| `cannot_determine` | no feasible point, or the decisive evidence is missing/contradictory, so no defensible setting exists |
| `failed` | the pipeline could not run (unreadable case, engine error) |

Status is set by the assembler from what is actually present and is restated in
`result.status_reason` with the counts that produced it. Raising the status to look
better is a defect; the lint reports it as `W-STATUS-HONESTY`.

## 5. Rejection attribution (mandatory)

Every `infeasible` candidate and every rejected plan carries one record per failing
check:

```json
{
  "status": "rejected",
  "failing_check": "B-COST",
  "check_kind": "cost",
  "field": "total_cost",
  "offending_value": "307.60",
  "limit": "300",
  "slack": "-7.60",
  "reason": "total_cost = 307.60 CNY exceeds the declared limit 300 CNY",
  "expression": "total_cost <= 300",
  "evidence_ids": ["EV-..."]
}
```

plus the candidate's `subscores` (`status`, each objective value,
`min_constraint_slack`, `failing_check_count`). A rejection with no attribution is
unscoreable: the reader cannot tell whether the data, the constraint or the model was
wrong. `validate_result.py` reports `W-ATTRIBUTION` when it is missing.

## 6. Search-strategy obligations

The result must let a third party regenerate the candidate sequence:

1. the phase order and why that order;
2. the initial-point rule, including the grid reduction rule when one was applied;
3. the per-round record: which parameter moved (or which point was chosen), what was
   evaluated, what the outcome was, and whether it was accepted, with the acceptance
   rule quoted;
4. the seed of every sampled decision;
5. the stop criterion, the rule that fired, the evaluation count and the number of
   declared combinations still untried.

A search that stops because the declared cap was reached has not certified optimality;
it has found the best feasible point *seen*, and the result must say so
(`uncertainties` id `U-EVAL-CAP`).

## 7. Escalation rules

These may never be resolved by the engine or by the analyst alone:

- changing a source-stated limit (material rating, safety bound, equipment range);
- expanding a declared domain;
- approving a safety, biosafety, ethics or consent question;
- treating a prospective price, booking or capacity figure as a commitment;
- deleting a constraint that makes the case infeasible.

Each becomes a `confirmation_item` with question, role, artifact, due-before step,
consequence and state `unconfirmed`. The relaxation analysis may show *arithmetically*
what would change; it may not be written as a permitted modification.

## 8. Interpretation limit (repeat it in the result)

Feasibility is arithmetic over declared prospective limits. Predicted responses come
from a fitted surrogate and are not measurements. A recommendation is a proposed
operating point with a stated evidence trail, not a completed experiment, a booking, a
vendor quote or an approval.
