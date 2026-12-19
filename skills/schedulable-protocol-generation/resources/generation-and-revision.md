# Protocol Model Grammar and Generation/Revision Rules

Version: 1.0.0. Companion to `SKILL.md` §6 and `resources/engine-constants.md`.

`scripts/generate_protocol.py` reads one file — the **protocol model** — and nothing else.
A limit that is not in the model is not enforced, so the model *is* the evidence-linked
transcription of the case. Expressions are evaluated by the shared safe evaluator from
`scripts/finite_domain_solver.py` over exact `Decimal` values, so the arithmetic
semantics are identical to the family's measured reference package.

## 1. Invocation

```bash
python3 scripts/generate_protocol.py --model protocol_model.json --output protocol_trace.json
python3 scripts/build_result.py --case /input/case.json --model protocol_model.json \
        --trace protocol_trace.json --output /app/output/result.json
```

The engine always exits 0. A transcription error is reported inside the trace as
`status: "engine_error"` with `errors[]` and a `repair_hint`; the assembler then writes a
`status: "failed"` result. Nothing is ever truncated silently and no real constraint is
relaxed to make the engine pass.

## 2. Expression syntax

- names from `variables` (a declared level), `constants`, and previously declared `derived`
  values, evaluated in listed order;
- numeric literals, `+`, `-`, `*`, `/`, `%`, integer powers (`**`);
- comparisons `<`, `<=`, `>`, `>=`, `==`, `!=`; Boolean `and`, `or`, `not`;
- `min`, `max`, `abs`, `ceil`, `floor` (and `sqrt` for a square root).

No attribute access, indexing, imports, arbitrary calls or `eval`. A non-integer power is
rejected; use `sqrt`. A hard constraint whose expression raises yields check state
`unknown` (never `fail`, never `pass`).

## 3. Blocks

### `goal`
`goal_statement`, `estimand`, `primary_comparison`, `claim_scope`, `evidence_ids`. The
engine copies this block into the trace and the assembler into `result.problem_formulation`;
it is not turned into arithmetic.

### `variables[]`
`name`, `role` (`independent`|`dependent`|`controlled`|`nuisance`|`blocking`), `unit`,
`values` (the declared finite domain, in the declared order), `domain_source`,
`evidence_ids`, optional `notes`. A categorical level is modelled as an ordered indicator
variable with the level names in `notes`; never write arithmetic such as `level <= 3` on a
name.

### `constants`
Every fixed quantity, as numeric or numeric-string values. Numeric strings are preferred
for values copied from a source document. Example: `per_occupied_well`, `budget`,
`released_occupied_wells`, `interpretable_dose_min_um`, `min_replicates`.

### `derived[]`
`name`, `expression`, `unit`, `evidence_ids`, optional `note`. Evaluated in listed order,
so a derived value may reference an earlier one. The required validation charge belongs
here — for example `pilot_wells = validation_runs * pilot_plate_wells` and
`total_cost = consumables_cost + service_cost`, where `consumables_cost` already covers the
pilot plate.

### `hard_constraints[]`
`id`, `expression` (must evaluate to a Boolean), `kind`
(`scientific`|`equipment`|`control`|`material`|`sample`|`staffing`|`deadline`|`booking`|
`cost`|`resource`|`parameter`|`ethics`|`safety`), `requirement` (the wording a reviewer
checks), optional `field` (a name evaluated to the offending value), optional
`limit_expression`, optional `slack_expression`, optional `unit`, `evidence_ids`.

The three attribution expressions are what make a rejection auditable. `slack_expression`
should be written so that a positive value means "inside the limit". When an attribution
expression cannot be evaluated the engine records the failing expression and says the
slack is unknown rather than guessing it.

### `budget.items[]`
`id`, `quantity` (a derived or constant name), `limit` (a literal or a `constants`
name), `unit`, `kind`, `requirement`, `evidence_ids`. The engine transcribes each item into
a hard constraint `quantity <= limit` keeping the item's own id.

### `controls[]`
`control_id`, `kind` (`vehicle`|`blank`|`positive`|`negative`|`dose_gradient`|`baseline`),
`required_by` (which source requires it), `excludes` (which confounding it removes),
`indicator` (the 0/1 variable that carries it), `evidence_ids`. The corresponding hard
constraint is the expression that forces the indicator, e.g. `vehicle_control == 1`. This
is how the case's control requirement is reverse-derived into the generated plan rather
than assumed.

### `readouts[]`, `equipment[]`
Readout: `readout_id`, `unit`, `sampling_time`, `acceptance_rule`, `evidence_ids`.
Equipment: `equipment_id`, `label`, `capacity_per_run`, `run_hours`, `availability`
(one of the published resource states), `limits[]` with `id`/`expression`/`evidence_ids`,
`evidence_ids`.

### `required_validation`
`required`, `runs`, (optional `plate_wells`), `charge_names` (the derived quantities that
must exist and be strictly positive for the charge to count), `charged_to`
(`wells`, `cost`, `reader_slots`, `deadline` …), `qc_acceptance`, `evidence_ids`. The engine
reports `validation_charge.charged`; when it is false the budget arithmetic must not be
trusted, so fix the model instead of the prose.

### `schedule`
`earliest_slot`, `days` (allowed weekday names), `runs_per_day`, `run_hours`,
`runs_expression` (the derived quantity holding the number of runs that need a slot),
`deadline`, `deadline_constraint_id`, `evidence_ids`.

Rule (`schedule_rule`): the step template is ordered by its declared `depends_on` chain
first, then the runs are placed from the earliest released slot forward, accepting up to
`runs_per_day` runs on each allowed weekday until `runs_expression` is satisfied. The
completion timestamp is the finishing time of the last placed run. `slack_days` is
`(deadline - completion)` in days and is negative when the plan finishes late. The engine
appends this as a check (default id `C-DEADLINE`) whose `offending_value` is the computed
completion, whose `limit` is the deadline and whose `slack` is the day difference.

### `steps.template[]`
`step_id`, `action`, `depends_on` (a predecessor `step_id` or `null`), `resource`, `hours`,
`owner`, `gate`, `occupies_instrument` (Boolean), `evidence_ids`. The engine emits the
dependency-ordered list together with `total_hours` and `instrument_hours`; the assembler
writes it into `execution_ready_protocol.steps` with `order`, `predecessor`, `duration_hours`
and the same gate/owner fields.

### `risks[]`
`risk_id`, `trigger`, `detection`, `stop_or_containment`, `fallback`, `reentry`, `owner`,
`evidence_ids`. An unevidenced fallback is not a fallback: if the case states no
pre-authorised re-run, say so instead of inventing one.

### `confirmation_items[]`
`item_id`, `category` (`safety`|`ethics`|`equipment_availability`|`expert_confirmation`),
`question` (one bounded question), `role` (who is qualified to answer), `required_artifact`,
`due_before` (a step id or a date), `consequence_if_unresolved`, `state`
(`open`|`requested`|`confirmed`|`not_applicable`). Only `confirmed` with an evidence id may
ever be written as an approved fact; an open item is a pre-start condition and lowers
`feasible` to `conditionally_feasible`.

### `supplied_versions[]`
`plan_id`, `version`, `label`, `values` (one value per declared variable), `claims`,
`evidence_ids`. A version that states a value outside the declared domain, or omits a
declared variable, is reported as `indeterminate` with the offending field and value; it is
never snapped into range and never completed by borrowing from another version.

### `generation`
`enabled`, `max_generated_versions`, `selection` (the published order), `rule` (the wording
a reviewer checks), `evidence_ids`.

Generation rule (`selection_order`): every declared combination is evaluated; only
combinations with no failing and no unknown hard check are candidates; candidates are
ranked by `higher_objective`, then `lower_cost`, then `lower_runs`, then
`lower_candidate_index`; the first `max_generated_versions` become `GEN-<rank>/g<n>`.
Each generated version records the source candidate id and the selection rules, and
remains an **arithmetically feasible** combination under the encoded prospective
constraints — never an experimentally validated design.

### `revision[]`
Either one flat list of changes (a single state `rev1`) or a list of labelled states:

```json
{"state_id": "rev1", "label": "...", "changes": [ ... ]}
```

Supported change kinds:

| kind | required fields | effect |
|---|---|---|
| `override_constant` | `constant`, `value` | replaces a `constants` entry (a price, a ceiling, a rating) |
| `remove_domain_value` | `variable`, `value` | removes one declared level (an unavailable lot or reagent); never interpolated |
| `restrict_schedule` | `field` (`days` or `runs_per_day`), `value` | narrows the booking window |
| `override_limit` | `constraint_id`, `value` (optionally `field`) | replaces a constraint or budget-item expression/limit |

Each state builds on the previous one (`revision_rule`: a revision never mutates an
assessed version; it creates a new label). Per state the engine re-enumerates, re-ranks
and re-emits generated versions with the next label (`g2`, `g3`, …), re-assesses the
supplied versions under a suffixed label (`v2-rev1`), and reports
`effect_on_conclusion_scope`:

| `state` | meaning |
|---|---|
| `scope_preserved` | the feasible set is unchanged in size; re-check whether it is the same set |
| `scope_narrowed` | fewer combinations remain; claims resting on the removed ones are no longer supported |
| `scope_closed` | no combination remains; **no** claim about the goal is supported until the binding check is relaxed |
| `scope_widened` | a previously blocked design becomes admissible |
| `unchanged_no_feasible_set` | there was and still is no feasible plan |

Every change also lands in `change_record` with the term, the old and new value, the
reason, the evidence id, the applied detail and the scope effect.

## 4. Worked transcription order

1. Copy `goal`, then list every `variables[]` entry with the declared `values` and the
   source of each domain.
2. Copy every fixed quantity into `constants`, keeping numeric strings for values read
   from a document.
3. Write `derived[]` in dependency order: plate sizes → wells → runs → costs → totals →
   ratios. Charge the required validation plate here.
4. Write `hard_constraints[]` with `field`, `limit_expression` and `slack_expression`, and
   put each continuous threshold where the case puts it.
5. Write `budget.items[]` for the cost and capacity ceilings.
6. Write `controls[]` and the indicator variables that carry them.
7. Write `readouts[]`, `equipment[]`, `required_validation`, `schedule`, `steps.template[]`.
8. Write `risks[]` and `confirmation_items[]` from the case's own exception-handling terms.
9. Transcribe the supplied versions into `supplied_versions[]` exactly as stated.
10. Write `generation` (rule + selection + cap) and `revision` (labelled states with reasons
    and evidence ids).
11. Copy `sources[]` with exact locators; every id referenced anywhere must exist here.

## 5. Reading the trace

| Field | What it tells you |
|---|---|
| `domain`, `base_state.counts` | the declared domain and its cartesian size |
| `feasibility_summary`, `failing_check_histogram` | how many combinations passed and which check rejected the most |
| `candidate_evaluations.stored` | the per-combination rows with their derived values |
| `rejection_ledger` | every rejected combination with check, offending value, limit, slack, reason |
| `unknown_ledger` | every combination whose check could not be evaluated, with the reason |
| `validation_charge` | whether the required validation run is really charged |
| `parameter_intervals` | declared values against feasible values, with the extreme endpoints |
| `generated_versions` | the emitted plan versions with their values, objective, schedule and rules |
| `supplied_version_assessments` | the supplied versions on the same model, with attribution |
| `revisions[]` | per state: applied changes, counts, generated versions, scope effect |
| `change_record` | the flat change ledger crossing into the result |
| `parameter_intervals`, `cost_and_time`, `best_schedule`, `stop_decision` | the summary numbers the prose must quote |

## 6. Arithmetic rules

1. Never round before a threshold test; reported decimals are shortened for readability only.
2. Keep the source unit and record any converted value next to it.
3. Honour strict and inclusive endpoints exactly.
4. An interval reported in `parameter_intervals` only spans declared values; it states the
   extreme feasible declared values and never implies interpolation.
5. If the declared domain exceeds the published ceiling the engine reports
   `engine_error` with the size and the ceiling instead of truncating silently.
