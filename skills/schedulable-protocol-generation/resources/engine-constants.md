# Published Engine Constants

Version: 1.0.0 (engine `source-grounded-protocol-engine`, version `1.0.0`)

Every enforced constant, threshold and rule the generation/revision engine and the result
assembler apply is published here. The single machine-readable source is
`ENGINE_CONSTANTS` in `scripts/generate_protocol.py`; `SKILL.md` §10 embeds an identical
JSON block, and the block below is the same text.
`scripts/precheck.py --print-constants` prints the engine block and
`scripts/precheck.py --check-constants` reports whether the three agree; the package
self-test (`scripts/precheck.py --self-test`) fails when they differ. There are **no
hidden conventions**.

```json
{
  "engine": "source-grounded-protocol-engine",
  "engine_version": "1.0.0",
  "max_cartesian_combinations": 200000,
  "max_stored_candidates": 2000,
  "max_generated_versions_default": 3,
  "max_generated_versions_cap": 10,
  "max_revision_states": 10,
  "decimal_precision_digits": 28,
  "power_exponent_safe_bound": 32,
  "objective_power_policy": "integer_exponents_only_use_sqrt",
  "evaluation_error_policy": "candidate_status_unknown_never_fail",
  "unknown_is_not_satisfied": true,
  "hard_gate_dominates_preference": true,
  "candidate_statuses": ["feasible", "infeasible", "unknown", "indeterminate"],
  "plan_decisions": ["feasible", "conditionally_feasible", "infeasible", "indeterminate"],
  "case_statuses": ["success", "partial", "cannot_determine", "failed"],
  "check_states": ["pass", "fail", "unknown", "not_applicable"],
  "resource_states": ["available", "bookable", "procurement_required", "outsourcable", "unavailable", "unknown"],
  "selection_order": ["higher_objective", "lower_cost", "lower_runs", "lower_candidate_index"],
  "normalisation_rule": "min_max_fixed_by_first_pass_scale",
  "schedule_rule": "topological_order_earliest_slot_forward",
  "revision_rule": "append_new_label_never_mutate_assessed_version",
  "decision_mapping_rule": "infeasible_then_indeterminate_then_conditionally_feasible_then_feasible",
  "open_confirmation_is_pre_start_condition": true,
  "budget_item_constraint_prefix": "BUD-",
  "deadline_constraint_id_default": "C-DEADLINE",
  "report_decimal_places": 10,
  "resource_guard_trials": 3,
  "resource_guard_wall_bound_seconds": 20.0,
  "resource_guard_rss_bound_bytes": 268435456,
  "precheck_wall_bound_seconds": 1.0
}
```

## What each constant means

| Constant | Meaning | Where it is enforced |
|---|---|---|
| `max_cartesian_combinations` | hard ceiling on the enumerated declared domain | `generate_protocol.enumerate_state` |
| `max_stored_candidates` | number of per-combination rows kept in the trace | `generate_protocol.build_trace` |
| `max_generated_versions_default` | generated versions emitted when the model declares none | `generate_protocol.generate_versions` |
| `max_generated_versions_cap` | hard ceiling on emitted generated versions | `generate_protocol.generate_versions` |
| `max_revision_states` | number of declared revision states processed | `generate_protocol.build_trace` |
| `decimal_precision_digits` | working precision of the Decimal arithmetic (from the shared evaluator) | `finite_domain_solver` `Decimal` context |
| `power_exponent_safe_bound` | largest exponent the safe evaluator accepts | `finite_domain_solver.SafeEvaluator.visit_BinOp` |
| `objective_power_policy` | non-integer powers are rejected; use `sqrt(x)` | `finite_domain_solver.SafeEvaluator.visit_BinOp` |
| `evaluation_error_policy` | an evaluation error yields `unknown`, never `fail` | `generate_protocol.evaluate_row` |
| `unknown_is_not_satisfied` | an unknown hard check blocks `feasible` | `generate_protocol.evaluate_row` status rule |
| `hard_gate_dominates_preference` | a hard failure is never averaged away | `generate_protocol.rank_feasible`, `build_result.decision_for` |
| `candidate_statuses` / `plan_decisions` / `case_statuses` / `check_states` / `resource_states` | the only admissible vocabulary strings | engine output and assembler |
| `selection_order` | ranking of feasible combinations; first key wins, ties fall to the next | `generate_protocol.rank_feasible` |
| `normalisation_rule` | multi-objective scale is fixed once and reused | `generate_protocol.rank_feasible` (single objective in the shipped example) |
| `schedule_rule` | steps follow their declared dependency chain, then runs are placed from the earliest released slot forward at `runs_per_day` on the allowed weekday names | `generate_protocol.compute_schedule` |
| `revision_rule` | a revision never mutates an assessed version; it creates a new label | `generate_protocol.apply_revision`, `generate_versions` |
| `decision_mapping_rule` | decision precedence order | `build_result.decision_for` |
| `open_confirmation_is_pre_start_condition` | an open confirmation item lowers `feasible` to `conditionally_feasible` instead of failing it | `build_result.decision_for` |
| `budget_item_constraint_prefix` | fallback id prefix for a budget item without an id | `generate_protocol.budget_constraints` |
| `deadline_constraint_id_default` | check id used when the model names none | `generate_protocol.evaluate_row` |
| `report_decimal_places` | decimals are printed to this many places; thresholds were tested unrounded | `generate_protocol.short` |
| `resource_guard_trials` | number of full pipeline trials the published resource guard runs | `precheck.resource_guard` |
| `resource_guard_wall_bound_seconds` / `resource_guard_rss_bound_bytes` | the bound every helper invocation must stay under | `precheck.resource_guard` |
| `precheck_wall_bound_seconds` | target wall time of the fast public pre-check | `precheck.check` |

## Rules that are not numbers

1. Parameters are enumerated in the declared order; the declared values are the only
   admissible values, so a value outside the sourced window stays in the domain and is
   rejected with its slack instead of being silently dropped.
2. Budget items are transcribed into hard constraints with the item's own id
   (`quantity <= limit`); a budget item declares its own `limit` or the name of a
   `constants` entry that holds it.
3. The deadline check is evaluated by the engine from the placed slots; its
   `offending_value` is the computed completion, its `limit` the deadline and its `slack`
   the day difference (negative when the completion is late).
4. An attribution whose slack cannot be computed says `unknown` rather than guessing.
5. `precheck.py` is advisory: it exits 0 unless `--strict` is passed. A case with no
   feasible plan is a legitimate answer and passes the pre-check.
6. `finite_domain_solver.py` and `validate_result.py` are reused byte-identical from the
   family's measured reference package; their arithmetic and contract semantics are
   therefore unchanged by construction.
