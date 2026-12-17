# Optimisation Model Grammar

Version: 1.0.0 (engine `bounded-parameter-optimisation-engine` 1.0.0)

`scripts/param_optimizer.py` reads one JSON file: the evidence-linked transcription of
the case. This page is the complete grammar plus the transcription rules that keep the
arithmetic honest. `python3 scripts/param_optimizer.py --print-schema` prints a compact
key reference.

## Invocation

```bash
python3 scripts/param_optimizer.py --model optimisation_model.json --output trace.json
```

Exit code 0 writes the trace and prints a one-line summary. Exit code 2 means the model
could not be loaded; the message names the offending key. The engine never rejects a
scientific situation — only a malformed transcription.

## Top-level blocks

```json
{
  "model_id": "case-xy-v1",
  "case_id": "CASE-XY",
  "objective": { "...": "see below" },
  "objectives": [ { "...": "alternative to objective, weighted" } ],
  "parameters": [ { "...": "finite domains" } ],
  "constants": { "groups": 6, "plate_capacity_wells": 96 },
  "derived": [ { "name": "total_cost", "expression": "consumables_cost + validation_cost" } ],
  "hard_constraints": [ { "id": "HC-T-MATERIAL", "expression": "T <= 44" } ],
  "soft_constraints": [ { "id": "SC-1", "expression": "abs(T - 40) <= 4" } ],
  "budget": { "items": [ { "id": "B-COST", "quantity": "total_cost", "limit": 300 } ] },
  "required_validation": { "id": "VAL-01", "extra_runs": 1, "extra_cost": 60, "extra_hours": "1.5", "extra_consumables": 1 },
  "search": { "...": "see Search configuration" },
  "plans": [ { "plan_id": "P1", "version": "v1", "setting": { "T": 34 } } ],
  "context": { "...": "narrative and protocol" },
  "sources": [ { "evidence_id": "EV-...", "locator": "..." } ]
}
```

### `objective` / `objectives`

| Key | Required | Meaning |
|---|---|---|
| `id` | recommended | stable id used in every table |
| `expression` | yes | response model over parameters, constants and derived names |
| `direction` | yes | `maximize` or `minimize` (`max`/`min` accepted) |
| `unit` | yes | the readout unit, copied from the source |
| `weight` | only with several objectives | positive number, default 1 |
| `measurement` | recommended | `method`, `replicates`, `cv_pct` — the readout definition |
| `acceptance` | recommended | `cv_pct`, `replicates`, `min_improvement_pct` — the acceptance rule |
| `evidence_ids` | yes | locators for the response law and the readout |

With one objective the composite score is the signed objective value (larger is
always better). With several, scores are a weighted sum of min-max normalised values
on a scale fixed by the grid phase, so a point added later stays comparable.

### `parameters[]`

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | identifier used in expressions |
| `unit` | yes | unit of the declared values |
| `values` | one of | the declared finite domain, **ascending**, no duplicates |
| `range` | one of | `{min, max, step}`, expanded deterministically (only when the case declares a range) |
| `domain_source` | yes | where the domain comes from, in words |
| `equipment_range`, `material_limit`, `safety_limit` | recommended | the limits that apply, kept for the reader (enforce them as constraints) |
| `evidence_ids` | yes | locator for each declared value or limit |

Values must be numeric. A declared categorical level (solvent, lot, instrument mode) is
modelled either as one 0/1 indicator parameter per level, or as ordered integer codes in
`constants` with the human labels kept in `context.variables[].levels`. Never write
arithmetic on a category code (`level <= 3` is meaningless); use the indicator in the
expression. A non-numeric domain value is rejected at load time with a message naming the
parameter — fix the transcription rather than assuming an encoding the case never stated.

Do not re-grid, interpolate or reorder a declared domain. If a declared value violates
a limit, keep it: the rejection and its slack are the evidence.

### `derived[]`

Ordered named expressions. A derived value may use parameters, constants, earlier
derived values, and the four injected validation variables `validation_runs`,
`validation_cost`, `validation_hours`, `validation_consumables`. Each entry:
`name`, `expression`, optional `unit`, `evidence_ids`.

### `hard_constraints[]`

`id`, `expression` (Boolean), `kind` (`equipment` | `material` | `safety` | `resource` |
`budget` | `declared`), `meaning` (one sentence an operator can act on), `evidence_ids`.

A single numeric comparison also yields a **slack** (positive when satisfied), which is
what the sensitivity and binding-constraint tables use. A compound Boolean constraint
(`T >= 25 and T <= 60`) is judged by truth value and reports no slack.

### `budget.items[]`

`id`, `quantity` (a derived name or a small expression), `limit`, `unit`,
`kind` (`cost` | `time` | `runs` | `resource`), `evidence_ids`. Each item is evaluated
as `quantity <= limit` and contributes a slack.

### `required_validation`

The confirmation run the case declares. `extra_runs`, `extra_cost`, `extra_hours`,
`extra_consumables` are injected into every candidate's environment. Wire them into
`derived` (for example `total_cost = consumables_cost + validation_cost`) and into the
budget items; the trace reports `validation_charge.charged`, and a `false` there is a
real defect to fix before trusting the arithmetic.

### Search configuration

```json
"search": {
  "seed": 7,
  "max_evaluations": 120,
  "grid": {"max_points": 40},
  "coordinate_descent": {"passes": 3, "accept_min_improvement": "0", "order": ["T", "t"]},
  "bayes_lite": {"iterations": 8, "init_points": 4, "exploration": "0.15"},
  "stop": {"min_improvement_pct": "0.5", "patience_rounds": 3, "rationale": "why this rule"}
}
```

`max_evaluations` bounds the three search phases together. `grid.max_points` is the
grid share; when the declared domain is larger, the grid is strided by a declared rule
(recorded in `grid_phase.note`) and the later phases add points the stride skipped.
One-at-a-time sensitivity sweeps and plan assessments run after the search and are not
charged to that cap.

### `context`

Held verbatim into the result: `hypothesis`, `estimand`, `variables` (`role`, `name`,
`levels`, `evidence_ids`), `controls` (`kind`, `purpose`, `setting`), `readouts`
(`quantity`, `unit`, `method`, `acceptance`), `protocol_steps` (`step_id`, `order`,
`action`, `resource`, `duration`, `owner`, `gate`), `risks` (`risk`, `trigger`,
`detection`, `containment`, `fallback`, `re_entry`, `owner`), `confirmation_items`
(`question`, `role`, `artifact`, `due_before_step`, `consequence`, `state`).

`scripts/build_result.py` writes these into the result. An empty block is reported as a
transcription gap in `uncertainties` — an empty section is never a clean section.

## Expression subset

Accepted: names (parameters, constants, earlier derived, the validation variables),
numeric literals, `+ - * / %`, integer powers `**`, comparisons `< <= > >= == !=`,
`and`/`or`/`not`, and the functions `min`, `max`, `abs`, `sqrt`, `ceil`, `floor`.

Rejected on purpose: non-integer exponents (use `sqrt`), attribute access, indexing,
imports, arbitrary calls, and `eval`. That is why the arithmetic is reproducible and
why a model cannot reach outside the case.

Arithmetic is `decimal.Decimal` throughout: JSON numbers and numeric strings both
convert exactly, and no threshold test sees a rounded value. Report Decimals as strings
when the case's contract is sensitive to binary float semantics.

## Transcription order that avoids rework

1. Copy the declared domains first, ascending, with the domain source.
2. Copy the price/resource/booking terms into `constants` and `derived`.
3. Copy the required validation charge and wire it in.
4. Write the budget items, then the hard constraints, each with its `kind` and one-line
   `meaning`.
5. Write the response expression last, so it can use everything above.
6. Run the engine once, read `validation_charge.charged`,
   `feasibility_summary.failing_check_histogram` and `unknown_ledger`, and fix
   transcription before writing any prose.

## Reading the trace

| Key | What it answers |
|---|---|
| `grid_phase` | how the declared space was covered, and the best grid point |
| `coordinate_descent_phase.rounds` | each axis move, its trials, and whether it was accepted |
| `bayes_lite_phase.rounds` | each sequential point, predicted vs observed, seed, acquisition |
| `stop_decision` | which rule fired, with the evaluation count and the untried remainder |
| `recommendation` | the setting, objective estimate and predicted interval, intervals, budget usage |
| `sensitivity` | per-parameter sweep, feasible interval, tornado order, binding constraint, measurement resolution |
| `rejection_ledger` / `unknown_ledger` | attributed rejections and undetermined points |
| `relaxation_analysis` | which single limit would have to move for any point to become feasible (hypothetical) |
| `plans` | the supplied candidate plans scored on the same model |

Every number in a section is a Decimal string exactly as computed, shortened to 10
decimal places at serialisation.
