# Published Engine Constants

Version: 1.0.0 (engine `bounded-parameter-optimisation-engine`, version `1.0.0`)

Every enforced constant, threshold and rule the engine applies is published here.
`scripts/param_optimizer.py --print-constants` prints exactly the block below, and
`tests/run_tests.py` fails if the two ever differ. A result stamps the constants it
used into `result.optimisation_scope.engine_constants`; when that stamp differs from
this file, the discrepancy is a **package fault** (`grader_fault` in
`scripts/validate_result.py`), not a wrong case answer, and the affected arithmetic
must not be scored as a miss.

```json
{
  "max_cartesian_combinations": 200000,
  "max_evaluations_default": 5000,
  "max_stored_candidates": 2000,
  "bayes_lite_ridge_lambda": "0.001",
  "bayes_lite_default_exploration": "0.15",
  "coordinate_descent_default_passes": 3,
  "max_coordinate_descent_passes": 10,
  "default_min_improvement_pct": "0.5",
  "default_patience_rounds": 2,
  "decimal_precision_digits": 28,
  "power_exponent_safe_bound": 32,
  "objective_power_policy": "integer_exponents_only_use_sqrt",
  "evaluation_error_policy": "candidate_status_unknown_never_fail",
  "tie_break_order": [
    "higher_composite_score",
    "lower_cost",
    "lower_time",
    "lower_candidate_index"
  ],
  "normalisation_rule": "min_max_fixed_by_grid_phase_scale",
  "grid_reduction_rules": [
    "exhaustive",
    "deterministic_stride",
    "seeded_random_sample"
  ],
  "relaxation_enumeration_cap": 5000
}
```

## What each constant means

| Constant | Meaning | Where it is enforced |
|---|---|---|
| `max_cartesian_combinations` | hard ceiling for enumerating the declared domain in one pass | `grid_settings`, `Model` validation |
| `max_evaluations_default` | total evaluation budget when the model does not declare one | `Model.search_config` |
| `max_stored_candidates` | number of compact candidate rows kept in the trace | `optimise` |
| `bayes_lite_ridge_lambda` | L2 penalty of the response-surface ridge fit | `solve_ridge` |
| `bayes_lite_default_exploration` | exploration weight of the sequential acquisition | `optimise` |
| `coordinate_descent_default_passes` / `max_coordinate_descent_passes` | declared and hard-capped number of descent passes | `Model.search_config` |
| `default_min_improvement_pct` | relative improvement below which a round counts as no progress | `optimise` (patience) |
| `default_patience_rounds` | consecutive no-progress rounds before the search stops | `optimise` |
| `decimal_precision_digits` | working precision of the Decimal arithmetic | implied by `decimal` context (28 digits) |
| `power_exponent_safe_bound` | largest exponent the safe evaluator accepts | `SafeEvaluator.visit_BinOp` |
| `objective_power_policy` | non-integer powers are rejected; use `sqrt(x)` | `SafeEvaluator.visit_BinOp` |
| `evaluation_error_policy` | an evaluation error yields `unknown`, never `fail` | `Evaluator.evaluate` |
| `tie_break_order` | ranking when composite scores are equal | `rank_key` |
| `normalisation_rule` | multi-objective scale is fixed by the grid phase and reused everywhere | `normalise` step in `optimise` |
| `grid_reduction_rules` | the only allowed reductions of the declared domain | `grid_settings` |
| `relaxation_enumeration_cap` | above this Cartesian size the relaxation analysis re-scores only evaluated candidates | `relaxation_analysis` |

## Rules that are not numbers

1. Parameters are enumerated in the declared ascending order; a descending domain is
   rejected at load time because contiguous feasible intervals need an order.
2. The composite score equals the signed objective value when one objective is
   declared, and a weighted normalised sum when several are.
3. Reported Decimals are shortened to 10 decimal places for readability only; every
   threshold test ran on the unrounded value.
4. A recommendation is always the best *feasible* point seen. An infeasible point with
   a higher objective is never promoted.
