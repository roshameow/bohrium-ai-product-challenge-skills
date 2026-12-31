---
name: constrained-parameter-optimisation
description: Turn a bounded experimental parameter question into an executable operating point. Transcribes declared finite domains, equipment ranges, material ratings, safety limits, price/booking contracts and required validation into one evidence-linked model, then runs a real deterministic search (exhaustive grid, coordinate descent, seeded constraint-aware sequential design) that reports per-candidate feasibility with attribution, sensitivity, feasible intervals, cost/time arithmetic and the stop decision. Use when a case supplies candidate plans, finite parameter domains, hard thresholds and a budget, and needs a recommended setting with a full evidence trail.
---

# Constrained Experimental Parameter Optimisation

## Audit a recommendation before release

Treat the acceptance threshold relative to the incumbent, not the first trial that improves it. When validation is required, follow the dependency chain from each declared budget to its actual charge. A helper field merely mentioning validation is not a budget entry. `charged` checks dependency, not the completeness of rates or whether terms cancel. Reconcile cost, time and quantities separately; retain a partial status if any necessary charge remains unresolved.

## 1. What this skill produces

A recommended operating point that a bench scientist can hand to an operator, plus
the arithmetic and evidence that make the recommendation checkable:

- the objective, its unit, its measurement method and its acceptance rule;
- every key parameter with its declared finite domain and the source of that domain;
- the hard constraints (equipment range, material rating, safety limit, capacity,
  cost, instrument hours) with the exact expression, limit, slack and evidence id;
- a real search over the declared space, with the candidate generation rule, every
  round's evaluations and their outcome, and the stop criterion that fired;
- per-candidate feasibility with attribution for every rejected point;
- one-at-a-time sensitivity, feasible intervals, binding-constraint margins and a
  measurement-resolution comparison;
- the recommended setting with its predicted response interval and budget usage;
- the three supplied candidate plans assessed on exactly the same model;
- risks with exception handling, and confirmation items that stay unconfirmed.

It does not run an experiment, invent a missing source value, quote a price that no
contract states, book an instrument, or approve a safety/ethics question. Feasibility
here is arithmetic over declared limits, and predicted responses are surrogate
estimates, never measurements.

## 2. Runtime contract

At evaluation time:

- read `/input/case.json` and `/input/task.md` first;
- open every file they reference under `/input` (PDFs: extract text, and render the
  page when a table, subscript, sign, inequality or unit affects a limit);
- work under `/app/work`;
- write the final result under `/app/output/result.json`;
- helpers live in `/skills/weekly-skill` (`scripts/`, `resources/`, `examples/`);
- preserve every field the case's own `output_contract` requires and keep `case_id`.

Write an honest partial `result.json` early (Section 6, step 7) and improve it. Never
infer a value from a filename, a domain label, or a plausible-sounding convention.

## 3. Vocabulary

Candidate status (per evaluated combination, exact string):

- `feasible` — every hard constraint and every budget limit holds;
- `infeasible` — at least one hard constraint or budget limit fails; must carry
  attribution;
- `unknown` — an expression could not be evaluated (missing input, arithmetic error);
  never treated as feasible and never silently dropped.

Recommendation status: `recommended` (a feasible point exists) or `none` (it does not;
then the relaxation analysis and the failing-check histogram carry the answer).

Case status: `success` (a feasible recommendation with the declared sections),
`partial` (a recommendation exists but a declared section, contract field or evidence
locator is missing, or some candidates are unknown), `cannot_determine` (no feasible
point and unresolved evidence), `failed` (the pipeline itself could not run).

Confirmation state: `unconfirmed`, `requested`, `confirmed`, `not_applicable`. Only
`confirmed` with an evidence id may be written as an approved fact.

## 4. Evidence rules

1. **Case sources are authoritative.** Scientific sources support the response,
   the dose/level relationship and the readout. Organiser contracts support the
   prospective resource, price, booking, capacity and deadline terms. Candidate plans
   state proposals. Derived arithmetic proves only arithmetic.
2. **Every limit needs a locator.** Each constraint, price, capacity and rating in the
   model carries the evidence id of the exact place it came from (file, section,
   table row, page).
3. **No invented values.** If a number the case does not state is needed, either drop
   the term and say so, or add a confirmation item naming the role and the artifact.
   Never guess a threshold, a price or a rating.
4. **Keep plan versions isolated.** Assess one named plan/version at a time; never
   borrow a parameter, allowance or mitigation from another version.
5. **Preserve units and inequalities.** Record the source unit, keep strict/inclusive
   endpoints, do not round before a threshold test.
6. **Prospective stays prospective.** An organiser catalogue entry, capacity figure or
   price list is a planning term, not a held booking, a vendor quote, a delivered lot
   or an approval.
7. **Show the arithmetic.** Every reported number is a model expression, a declared
   domain value, or another reported number; nothing appears from nowhere.

## 5. The one authoring artifact: `optimisation_model.json`

Everything the case declares is transcribed into a single model file under
`/app/work/optimisation_model.json`. The engine reads only that file, so the model
*is* the evidence-linked transcription: if a limit is not in it, it is not enforced.

Required blocks (full grammar in `resources/optimisation-model.md`):

| Block | Content |
|---|---|
| `objective` | id, expression, direction, unit, measurement method/replicates/CV, acceptance rule, evidence ids |
| `parameters[]` | name, unit, `values` (the declared finite domain, ascending), domain source, equipment range / material / safety limits, evidence ids |
| `derived[]` | named expressions for wells, plates, reagent use, cost, hours, totals, including the required validation charge |
| `hard_constraints[]` | id, expression, kind (`equipment`/`material`/`safety`/`resource`), meaning, evidence ids |
| `budget.items[]` | id, quantity (a derived name), limit, unit, kind (`cost`/`time`/`runs`/`resource`), evidence ids |
| `required_validation` | the declared confirmation run: extra runs, cost, hours, consumables |
| `search` | seed, evaluation cap, grid cap, coordinate-descent passes, sequential iterations/exploration, stop rule with rationale |
| `plans[]` | plan id, version, label, setting, evidence ids |
| `context` | hypothesis, estimand, variables, controls, readouts, protocol steps, risks, confirmation items |
| `sources[]` | evidence id, source type, title, locator, version |

Transcription rules that matter most:

1. Enumerate domains exactly as the case declares them, in ascending order; do not
   re-grid a declared domain and do not add values by interpolation.
2. Put a limit where the case puts it. If a rating is a continuous threshold
   (`T <= 44`), keep it a constraint, not a domain cut, so the rejection is visible
   with its slack.
3. Give the objective a real expression built from the case's own quantitative
   content (a stated response law, a calibration curve, a monotone dose/response
   relationship, or a stated trend). If the case only states a direction and no
   law, use the simplest declared relationship, label it as an assumption in
   `change_record`, and add a confirmation item. Never present it as measured.
4. Charge the required validation run inside `derived`/`budget` (for example
   `total_cost = consumables_cost + validation_cost`). The engine reports
   `validation_charge.charged`; if it is false, fix the model before trusting the
   budget arithmetic.
5. Numeric parameters only. A declared *categorical* level (a solvent, a lot, a mode)
   is not a number: model it either as a 0/1 indicator parameter per level, or as ordered
   codes in `constants` with the level names kept in `context.variables[].levels`, and
   never write arithmetic such as `level <= 3` on a code. The engine rejects a
   non-numeric domain value with an explicit message rather than guessing an encoding;
   that is a transcription error to fix, not a reason to withhold `result.json`.
6. `search.max_evaluations` is the total evaluation budget and `search.grid.max_points`
   the grid-phase share; together they decide whether the grid is exhaustive or
   strided. Choose them from the declared domain size and the case budget, and say
   why in `search.stop.rationale`.

## 6. Workflow

### 1. Freeze the case
Record `case_id`, the case version, the output contract fields, every referenced file
with its role and version, and the declared plans. If a file is missing or unreadable,
name it and continue with an explicit gap.

### 2. Build the source register
Give every source, contract, plan and historical record a stable id (`EV-...`) with a
locator. Read the actual numbers; open the rendered page when a table or inequality
decides a limit.

### 3. Extract the parameter space
For each parameter: declared values, unit, domain source, and every limit that
applies to it. Write the intersection down. A value outside the intersection must
stay in the domain and be rejected by a constraint, so the rejection is auditable.

### 4. Define objectives and constraints
State the response, its measurement and its acceptance rule. Write each hard limit as
an expression over parameters and derived quantities. Write each budget as a quantity
and a limit. Add the required validation charge.

### 5. Transcribe the context
Hypothesis, estimand, variable roles, controls, readouts, ordered protocol steps (with
gate and owner), risks (trigger, detection, containment, fallback, re-entry, owner) and
confirmation items (question, role, artifact, due-before step, consequence, state).

### 6. Run the search

```bash
python3 /skills/weekly-skill/scripts/param_optimizer.py \
  --model /app/work/optimisation_model.json \
  --output /app/work/optimiser_trace.json
```

Read the trace before writing prose: `grid_phase`, `coordinate_descent_phase`,
`bayes_lite_phase`, `stop_decision`, `recommendation`, `sensitivity`,
`feasibility_summary`, `rejection_ledger`, `unknown_ledger`, `relaxation_analysis`,
`plans`.

### 7. Assemble the result early, then improve it

```bash
python3 /skills/weekly-skill/scripts/build_result.py \
  --case /input/case.json \
  --model /app/work/optimisation_model.json \
  --trace /app/work/optimiser_trace.json \
  --output /app/output/result.json
```

This writes the whole declared structure from computed facts and names every gap
(`uncertainties`, `contract_conformance.missing`). It never invents a field. Re-run it
after any model change; it is idempotent.

### 8. Review, then validate

```bash
python3 /skills/weekly-skill/scripts/validate_result.py \
  --result /app/output/result.json \
  --case /input/case.json

python3 /skills/weekly-skill/scripts/precheck.py \
  --result /app/output/result.json --case /input/case.json
```

Both are advisory lints, never gates. Fix what they report and re-run. A warning is a
gap to close or to declare, not a reason to withhold `result.json`.

## 7. What the result must contain

`result.json` keeps `case_id`, `result`, `evidence`, `status`, `uncertainties`
(unmodified if the case declares them). Inside `result`, the seven areas the task names
must all be present:

| Area (task wording) | Field | Completion standard |
|---|---|---|
| 实验方案: 假设、变量、对照、步骤、参数、资源和判读标准 | `problem_formulation`, `execution_ready_protocol`, `recommended_setting`, `acceptance_criteria` | an operator can execute it, or knows exactly what is missing |
| 搜索策略与每轮评估 | `search_strategy` (`rounds`, `stop_criteria`, `stop_decision`) | another person can reproduce each candidate and see why the search stopped |
| 响应指标口径与验证方式 | `problem_formulation.objective`, `recommended_setting.measurement_plan` | unit, method, replicates, CV and acceptance rule are explicit |
| 实验成本与时间 | `cost_and_time` | cost, hours, plates/wells and the validation charge are recomputed with margins |
| 可行域与灵敏度 | `sensitivity`, `recommended_setting.feasible_intervals` | per-parameter interval, tornado order, binding constraint, measurement resolution |
| 依据与风险 | `evidence`, `risks_and_exceptions` | every decisive number cites a locator; every risk has an exception path |
| 确认项 | `confirmation_items`, `confirmation_summary` | nothing unconfirmed is written as approved or executable |

Rejection attribution (mandatory for every `infeasible` row and every plan rejection):
`status`, `failing_check`, `field`, `offending_value`, `limit`, `slack`, `reason`,
`evidence_ids`, and the candidate's `subscores`. The engine emits these; do not delete
them when editing prose.

## 8. Exception handling (this is scored)

| Situation | Required behaviour |
|---|---|
| No feasible combination | `recommended_setting.status = "none"`; report the failing-check histogram, the relaxation analysis (which single limit would have to move, labelled hypothetical), the smallest blocking set, and escalate to the limit's owner. Never relabel a near miss as feasible. |
| Conflicting constraints (e.g. target temperature above the material rating) | Keep both constraints; the intersection is empty or narrow. Show which one binds and by how much, and name the owner who could revise it. Do not delete the inconvenient constraint. |
| Candidate outside the declared domain | `status = "indeterminate"` for that plan with the offending field and value; do not silently snap it into range. |
| Missing input or unreadable source | Drop the term, mark affected candidates `unknown`, lower the case status, and add a confirmation item with the role and artifact that would close it. |
| Evaluation error in an expression | `unknown` with the recorded reason, never a fail and never a pass. |
| Contradictory metrics or a domain effect below measurement resolution | Report `distinguishable: false` from `sensitivity.measurement_resolution` and refuse to over-interpret that parameter. |
| Device/booking/permission unavailable | That is a resource state, not a parameter value: record it as an unconfirmed confirmation item; the setting stays arithmetic. |
| Evaluation cap reached | Keep the recommendation (it is the best *seen* feasible point), state `candidates_still_untried`, and say optimality is not certified. |

## 9. Validation and reproducibility

- `param_optimizer.py` is deterministic: the seed, the grid rule, the reduction rule,
  the tie-break order and the ridge penalty are all published in
  `resources/engine-constants.md` and stamped into the trace. Re-running the same model
  reproduces the trace byte for byte (verified in `VALIDATION.md`).
- The engine never rounds before a threshold test; it reports Decimals at 10 decimal
  places for readability only.
- If the constants stamped in a result differ from the published table, that is a
  package fault (`grader_fault` in the lint), not a wrong case answer.
- `python3 scripts/precheck.py --self-test` runs the whole pipeline on the bundled
  fictional example in well under a second.

## 10. Failure handling

- Model transcription error: the engine prints `ENGINE-ERROR` and the repair hint, and
  writes no trace. Fix the model; do not relax a constraint to make it pass.
- Unreadable case: write a `result.json` with `status: "failed"`, the exact error, and
  the gap list; never fabricate case content.
- Plan setting that cannot be charged against the model: keep it as `indeterminate`
  with the offending field recorded.
- Ambiguous custom output contract: keep the named fields, add the namespaced
  `parameter_optimisation` block, and document the interpretation in
  `contract_conformance`.

## 11. Resources

- `resources/optimisation-model.md` — model grammar, expression subset, arithmetic
  rules, worked transcription order.
- `resources/decision-policy.md` — status vocabulary, ranking and tie-break rules,
  attribution schema, escalation rules.
- `resources/checklist.md` — 16 coverage checks (P01–P16) mapped to the seven output
  areas; use the case's own rubric ids instead when it supplies them.
- `resources/engine-constants.md` — every enforced constant, published for reuse.
- `resources/result-template.json` — generic skeleton, not a case answer.
- `scripts/param_optimizer.py`, `scripts/build_result.py`, `scripts/validate_result.py`,
  `scripts/precheck.py`.
- `examples/synthetic-*` — one explicitly fictional end-to-end example (case, model,
  trace, result). Never a fixed-case answer.

## 12. Scope and limits

Applies when a case supplies (a) finite parameter domains, (b) hard limits and a
budget that can be written as expressions, and (c) a response that can be modelled
from the case's own quantitative content. It does not cover experiment execution, raw
data analysis, continuous unconstrained optimisation, or approving a safety question.
The response surface is a fitted surrogate: predicted values and intervals are
disclosure, not measurement. Where the case supplies no quantitative relationship, the
recommendation is conditional on the stated assumption and the confirmation item that
would test it.
