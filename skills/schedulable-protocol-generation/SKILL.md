---
name: schedulable-protocol-generation
description: Turn a research goal into a plan a bench scientist can actually schedule, and revise it when the organizer's prospective resource, price, booking or availability terms change. Transcribes one evidence-linked model of the goal, variables, controls, equipment, materials, readouts, finite parameter domains, budget, booking window, step dependencies, risks and confirmation items; enumerates the declared domain with exact Decimal arithmetic and attributes every rejection to a named check with its offending value, limit and unrounded slack; generates new labelled plan versions from the goal; assesses every supplied candidate version on the same model; applies each declared term change to a labelled derived state and reports what it does to the conclusion scope. Use when a generate_and_revise_plan case supplies actual scientific sources, prospective organizer contracts, versioned candidate plans, finite parameter domains, hard thresholds and a required validation run.
---

# Schedulable Experimental Protocol Generation and Revision

## Booking check for one shared instrument

Treat `runs_per_day` as a cap on **starts**, not a count of parallel machines. Supply the per-run occupancy in `run_hours`; missing or zero means a slot-only projection, not evidence of instantaneous processing. `earliest_slot` fixes the daily opening time. A job may finish overnight; the next starts only after release and on an allowed day. Do not infer weekend staffing or unattended-operation clearance. Compare completion and signed slack to the actual deadline before endorsing a plan. Multiple machines or closing-time constraints require an explicit separate resource review.

## 1. What this skill produces

A plan version that an operator can put in a calendar, plus the arithmetic and the
evidence that make it checkable:

- the research goal restated as a testable hypothesis, an estimand and a bounded claim scope;
- the variable roles and permitted levels, each level carrying the source of its domain;
- the controls the sources require, and which confounding each control excludes;
- equipment, materials and sample demand **recomputed including the required validation
  run**, with the loss/overage and the released-lot ceiling;- ordered steps with their dependency chain, owner, duration, gate and resource, and a
  dependency-aware completion date compared with the deadline;
- key parameters inside the intersection of the sourced scientific bounds and the
  equipment/material range, with the unrounded slack of every binding limit;
- the generated plan versions, the ranking rule that produced them, and every rejected
  combination with its attribution;
- the supplied candidate versions assessed on exactly the same model, version-isolated;
- each declared term change applied to a labelled derived state, with the reason and the
  effect on the conclusion scope;
- failure modes with trigger, detection, containment, fallback, re-entry and owner;
- confirmation items that stay unconfirmed, each naming the role and the artifact that
  closes it.

It does not run an experiment, invent a missing source value, quote a price no contract
states, hold a booking, approve a safety or ethics question, or replace an expert. A
prospective organizer term stays prospective. A solver/engine combination is
**arithmetically feasible under the encoded prospective constraints** — never
experimentally validated.

## 2. Applicability

Use it when the case supplies all three of:

1. versioned candidate plan versions, or a research goal from which versions must be
   generated (the `generate_and_revise_plan` shape);
2. evidence that can be located in actual files (scientific source, organizer
   prospective resource/price/booking/stock/validation contracts);
3. a decision expressible as feasible / conditionally feasible / infeasible /
   indeterminate plus a schedulable step list.

Do not use it for: experiment execution, raw-data analysis, a literature review, paper
writing, continuous unconstrained optimisation, or approving a safety/ethics question.

## 3. Runtime contract

At evaluation time:

- read `/input/case.json` and `/input/task.md` first;
- open every file they reference under `/input`; for a PDF, extract text and render the
  page when a table, subscript, sign, inequality or unit decides a limit;
- work under `/app/work`;
- write the final result at `/app/output/result.json`, preserving every field the case's
  own `output_contract` requires and keeping `case_id`;
- helpers live in `/skills/weekly-skill` (`scripts/`, `resources/`, `examples/`).

Write an honest partial `result.json` early (workflow step 7) and improve it. Never infer
a value from a filename, a domain label, or a plausible convention.

## 4. Decision vocabulary

Per combination / per plan version:

- `feasible` — every hard check passes and no pre-start condition is open;
- `conditionally_feasible` — no hard check fails, but an explicit pre-start confirmation
  is still open and can be closed without changing the scientific question;
- `infeasible` — at least one hard check fails; report every failure and the smallest
  actionable blocking set;
- `indeterminate` — a value lies outside the declared domain, or a hard check could not
  be evaluated. Silence and out-of-domain are **never** pass, and an out-of-domain value
  is never snapped into range.

Case status: `success`, `partial` (a recommendation exists but a declared section,
contract field, evidence locator or candidate is unresolved), `cannot_determine` (no
feasible plan and unresolved evidence), `failed` (the pipeline itself could not run).

Check state: `pass`, `fail`, `unknown`, `not_applicable`. Resource state: `available`,
`bookable`, `procurement_required`, `outsourcable`, `unavailable`, `unknown`.

Published mapping (enforced by `scripts/build_result.py`, mirrored in the constants
block below): `infeasible` > `indeterminate` > `conditionally_feasible` > `feasible`.
An open confirmation item is a **pre-start condition**, not a hard failure.

## 5. Evidence rules

1. **Case sources are authoritative.** Read the actual scientific sources, candidate
   plans, resource lists and price/booking/stock/validation contracts.
2. **Keep source roles separate.** `scientific_source` supports method/range/readout
   claims; `organizer_contract` supports the prospective resource, price, booking,
   capacity, stock and deadline terms; `candidate_plan` states a proposal;
   `derived_calculation` proves only arithmetic under cited inputs;
   `expert_confirmation` is an open question, never a fact.
3. **Case rubrics stay unchanged.** If the case supplies its own public rubric items,
   ids, hard/soft labels, thresholds or validation requirements, reproduce them exactly
   and map them at the area granularity the case declares. `resources/checklist.md` is
   only a coverage map when case rubrics exist.
4. **Do not mix versions.** Assess one named plan/version at a time. Never borrow a
   control, resource, parameter, level or mitigation from another version. A permitted
   modification becomes a **new labelled derived version** and every affected check is
   recomputed.
5. **Put a limit where the case puts it.** A continuous threshold (`dose <= 2.0`) stays a
   constraint, not a domain cut, so the rejection is visible together with its slack.
6. **Preserve units and inequalities.** Record the source unit, honour strict/inclusive
   endpoints, and never round before a threshold test.
7. **Hard gates dominate preference.** No objective gain cancels a safety, ethics,
   scientific-validity, capacity, deadline, parameter or resource failure.
8. **Missing is not satisfied.** An unknown hard check blocks `feasible`.
9. **Prospective stays prospective.** A catalogue entry, a capacity figure, a price list
   or an inventory level is a planning term — not a held booking, a vendor quote, a
   delivered lot or an approval.
10. **Show the arithmetic.** Every reported number is a declared value, a model
    expression, or another reported number. Nothing appears from nowhere, and an
    attribution whose slack cannot be computed says so instead of guessing.

## 6. The one transcription artifact: `protocol_model.json`

Everything the case declares is transcribed into one model file under
`/app/work/protocol_model.json`. The engine reads only that file, so **the model is the
evidence-linked transcription**: a limit that is not in it is not enforced. Full grammar
and a worked transcription order are in `resources/generation-and-revision.md`.

| Block | Content |
|---|---|
| `goal` | goal statement, estimand, primary comparison, bounded claim scope, evidence ids |
| `variables[]` | name, role (`independent`/`dependent`/`controlled`/`nuisance`/`blocking`), unit, declared `values`, domain source, evidence ids |
| `constants` | every fixed quantity (groups, plate sizes, per-unit price, budget, stock ceiling, sourced window, replicate floor) |
| `derived[]` | named expressions in dependency order: plates, wells, runs, costs, totals, ratios |
| `hard_constraints[]` | id, expression, kind, requirement, `field`, `limit_expression`, `slack_expression`, evidence ids |
| `budget.items[]` | id, quantity (a derived name or `constants` name), limit, unit, kind (`cost`/`resource`/`time`/`runs`) |
| `controls[]` | control id, kind, what it excludes, the indicator variable that carries it |
| `readouts[]` | unit, sampling time, acceptance rule |
| `equipment[]` | capacity, run hours, usable range, availability state |
| `required_validation` | required, runs, plate wells, `charge_names`, `charged_to`, QC rule |
| `schedule` | earliest slot, allowed days, runs/day, run hours, `runs_expression`, deadline |
| `steps.template[]` | step id, action, `depends_on`, resource, hours, owner, gate, `occupies_instrument` |
| `risks[]` | trigger, detection, containment/stop, fallback, re-entry, owner |
| `confirmation_items[]` | category (`safety`/`ethics`/`equipment_availability`/`expert_confirmation`), question, role, artifact, due-before, consequence, state |
| `supplied_versions[]` | plan id, version, label, `values`, claims |
| `generation` | enabled, `max_generated_versions`, `selection`, rule |
| `revision[]` | labelled states, each with `changes[]` (`override_constant`, `remove_domain_value`, `restrict_schedule`, `override_limit`) and a reason |
| `sources[]` | evidence id, source type, title, locator, version, quote/value, interpretation, supports |

Transcription rules that matter most:

1. Enumerate the declared domain exactly as the case declares it, in the declared order.
   Do not re-grid, interpolate or drop a declared value; a value outside the sourced
   window stays in the domain and is rejected by a named check.
2. Give the objective a real expression built from the case's own quantitative content.
   If the case states only a direction, use the simplest declared relationship, label it
   in `change_record`, and add a confirmation item. Never present it as measured.
3. Charge the required validation run inside `derived` **and** list it in
   `required_validation.charge_names`; the engine reports `validation_charge.charged` and
   a false value must be fixed before the budget arithmetic is trusted.
4. A declared categorical level (a solvent, a lot, a mode) is not a number: model it as an
   ordered indicator variable with the level names kept in `variables[].notes`, and never
   write arithmetic such as `level <= 3` on a name.
5. `schedule.runs_expression` must name a derived quantity; the deadline check is
   evaluated by the engine from the placed slots and is reported as check
   `C-DEADLINE` (or the id named in `schedule.deadline_constraint_id`).

## 7. Workflow

### 1. Freeze the case
Record `case_id`, the case version, the output contract fields, every referenced file
with its role and version, the declared plans, the declared finite domain, the required
validation and any declared revision terms. A missing or unreadable file is named and
carried as an explicit gap — never assumed present.

### 2. Build the source register
Give every source, contract, plan and historical record a stable `EV-...` id with an
exact locator (JSON pointer, lines, CSV row/key, PDF page plus section/table/figure) and
a short exact quote or value. Read the actual numbers; open the rendered page when a
table or inequality decides a limit. Record both sides of a contradiction.

### 3. Transcribe the model
Fill every block of Section 6 from the case. Every constant, domain value and limit gets
the evidence id of the exact place it came from. If a number the case does not state is
needed, either drop the term and say so, or add a confirmation item naming the role and
artifact — never guess a threshold, price, rating or capacity.

### 4. Run the generation/revision engine

```bash
python3 /skills/weekly-skill/scripts/generate_protocol.py \
  --model /app/work/protocol_model.json \
  --output /app/work/protocol_trace.json
```

Read the trace before writing prose: `feasibility_summary`, `rejection_ledger`,
`unknown_ledger`, `validation_charge`, `generated_versions`,
`supplied_version_assessments`, `revisions[].effect_on_conclusion_scope`,
`change_record`, `parameter_intervals`, `cost_and_time`, `best_schedule`,
`stop_decision`.

When the case also supplies an explicit `finite_domain.model_ref`, run the shared
Decimal enumerator as well and keep both traces:

```bash
python3 /skills/weekly-skill/scripts/finite_domain_solver.py \
  --model /app/work/domain_model.json --output /app/work/domain_result.json
```

### 5. Generate from the goal
The engine keeps every declared value, rejects out-of-window and out-of-range values
through named checks, requires the controls the sources declare, charges the required
validation run against wells, cost, slots and deadline, then ranks the surviving
combinations by the published selection order and emits up to `max_generated_versions`
labelled versions. Say which rule produced them; never call a ranked combination
experimentally validated.

### 6. Revise under a changed term
For each declared term change the engine builds a labelled derived state, recomputes
every affected check, and reports the effect on the conclusion scope
(`scope_preserved`, `scope_narrowed`, `scope_closed`, `scope_widened`,
`unchanged_no_feasible_set`). Record for every change: the term, the old and new value,
the reason, the evidence id, the binding check, and **what the change does to the range
of conclusions the plan may support**. Never mutate an already-assessed version, and
never interpolate a withdrawn level.

### 7. Assemble the result early, then improve it

```bash
python3 /skills/weekly-skill/scripts/build_result.py \
  --case /input/case.json \
  --model /app/work/protocol_model.json \
  --trace /app/work/protocol_trace.json \
  --output /app/output/result.json
```

This writes the whole declared structure from computed facts and names every gap
(`uncertainties`, `contract_conformance.missing`). It is idempotent and never invents a
field.

### 8. Review, then validate

```bash
python3 /skills/weekly-skill/scripts/validate_result.py \
  --result /app/output/result.json --case /input/case.json

python3 /skills/weekly-skill/scripts/precheck.py \
  --result /app/output/result.json --case /input/case.json
```

`validate_result.py` checks the outer contract, evidence linkage, the seven-area keys and
two decision contradictions. `precheck.py` additionally checks the declared sections,
evidence locators, protocol-step fields and the case rubric coverage. Both are
**advisory lints, never gates**: fix what they report and re-run. A warning is a gap to
close or to declare, never a reason to withhold `result.json`. `precheck.py` exits 0 by
default and only `--strict` makes a problem return 1.

### 9. Check the package
```bash
python3 /skills/weekly-skill/scripts/precheck.py --self-test   # deterministic, well under a second
python3 /skills/weekly-skill/scripts/precheck.py --resource-guard
```

## 8. What `result.json` must contain

`result.json` keeps `case_id`, `result`, `evidence`, `status`, `uncertainties` unchanged
if the case declares them. Inside `result`, all seven areas the task names must be present:

| Area | Field | Completion standard |
|---|---|---|
| 实验方案: 假设、变量、对照、步骤、参数、资源和判读标准 | `problem_formulation`, `domain`, `generation`, `execution_ready_protocol`, `recommended_plan`, `cost_and_time` | an operator can execute it, or knows exactly what is missing |
| 依据与风险 | `source_register`, `evidence`, `risks_and_exceptions`, `confirmation_items` | every decisive number cites a locator; every risk has an exception path |
| 确认项 | `conditions_to_start`, `confirmation_items`, `execution_ready_protocol.blocking_items` | nothing unconfirmed is written as approved or executable |
| 版本与改动记录 | `plan_assessments[].revision_state`, `revision`, `change_record` | every version and every permitted modification is labelled and recomputed |

Rejection attribution is mandatory for every `infeasible` row and every plan rejection:
`check_id`, `kind`, `requirement`, `expression`, `field`, `offending_value`, `limit`,
`slack`, `unit`, `reason`, `evidence_ids`. The engine emits these; do not delete them when
editing prose.

## 9. Exception handling (this is scored)

| Situation | Required behaviour |
|---|---|
| Conflicting constraints (a booking window shorter than the slots the required validation plus the main run need) | Keep both constraints. Show which one binds and by how much, name the owner who could revise it, and report `scope_closed` instead of quietly dropping the deadline. |
| No feasible combination | `recommended_plan = null`, report the failing-check histogram, the binding checks, the smallest blocking set and the scope statement. A near miss is never relabelled feasible. |
| Candidate or supplied value outside the declared domain | `indeterminate` for that version, with the offending field and value. Never snap it into range, and never interpolate a withdrawn level. |
| Missing input or unreadable source | Drop the term, mark affected versions `unknown`, lower the case status, and add a confirmation item naming the role and artifact that would close it. |
| Evaluation error in an expression | `unknown` with the recorded reason — never a fail and never a pass. |
| Resource, price or booking term changed | Build a labelled derived state, recompute, and report the effect on the conclusion scope together with the reason and evidence id. |
| Resource state unknown or merely catalogue-listed | That is a resource state, not a parameter value: record it as an open confirmation item; the plan stays arithmetic. |
| Only a direction and no stated law | Use the simplest declared relationship, label it a labelled assumption in `change_record`, add a confirmation item, and never present the result as measured. |
| Domain larger than the published ceiling | The engine reports `engine_error` with the size and the ceiling instead of truncating silently; transcribe a case-declared reduction or split the case into labelled partial runs. |

## 10. Published constants (single source)

These are the **only** thresholds and conventions the engine and the assembler apply.
`scripts/generate_protocol.py` holds the single machine-readable copy in
`ENGINE_CONSTANTS`; `resources/engine-constants.md` explains each entry and mirrors this
block; `scripts/precheck.py --check-constants` (part of `--self-test`) fails the package
self-test if the three ever differ. There are no hidden conventions.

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

Rules that are not numbers:

1. The declared domain is enumerated ascending; the only admissible values are the
   declared ones (no interpolation, no re-gridding).
2. Reported decimals are shortened to `report_decimal_places` for readability only;
   every threshold test ran on the unrounded value.
3. A recommendation is always the best **feasible** seen point; a higher objective on an
   infeasible point never promotes it.
4. `finite_domain_solver.py` and `validate_result.py` are reused byte-identical from the
   family's measured reference package; their arithmetic and contract semantics are
   therefore unchanged by construction.

## 11. Minimal use

Input `examples/proposal-case-synthetic.json`, model
`examples/proposal-model-synthetic.json` (a fictional stand-in written to demonstrate the
declared shape). Commands:

```bash
python3 scripts/generate_protocol.py \
  --model examples/proposal-model-synthetic.json --output /tmp/proposal_trace.json
python3 scripts/build_result.py \
  --case examples/proposal-case-synthetic.json --model examples/proposal-model-synthetic.json \
  --trace /tmp/proposal_trace.json --output /tmp/proposal_result.json
python3 scripts/validate_result.py \
  --result /tmp/proposal_result.json --case examples/proposal-case-synthetic.json
```

Illustrative output (*example only, fictional, not a fixed-case answer*):
120 declared combinations, 12 feasible; generated `GEN-1/g1` = 4 dose levels, top dose
1.0 uM, 4 replicates, both controls — 74 occupied wells, 168.8 currency units against a
200 budget and an 80-well release, completion 2026-02-03T11:00 against a 2026-02-06
deadline (2.54 days slack); supplied `P-ALPHA/v1` is infeasible on the missing positive
control, `P-GAMMA/v1` on the 3.0 uM top dose, `P-BETA/v2` is feasible; the price revision
plus the withdrawn four-replicate level narrows the feasible set 12 → 6 (`scope_narrowed`);
the Monday-only booking notice then closes it 6 → 0 (`scope_closed`,
`recommendation_after_last_state: none`). The committed copy is
`examples/proposal-result-synthetic.json`; `examples/proposal-trace-synthetic.json` is the
engine trace behind it. Both are fictional and reproducible byte for byte.

## 12. Failure handling

- Model transcription error: the engine writes a trace with `status: "engine_error"`, the
  exact error and a repair hint, prints `ENGINE-ERROR`, and still exits 0. Fix the model;
  never relax a real constraint to make the engine pass.
- Unreadable case or model: the assembler writes a `result.json` with `status: "failed"`,
  the exact error and the gap list, and exits 0. Never fabricate case content.
- A plan setting that cannot be charged against the model: keep it `indeterminate` with the
  offending field recorded.
- Ambiguous custom output contract: keep the named fields, add the namespaced
  `generation`/`revision` blocks, and document the interpretation in
  `contract_conformance`.
- No feasible plan: that is a legitimate answer. Report the blockers and the scope; do not
  withhold `result.json`.

## 13. Resources

- `resources/generation-and-revision.md` — model grammar, expression subset, arithmetic
  rules, generation rule, revision kinds, worked transcription order.
- `resources/engine-constants.md` — every enforced constant and rule, explaining the block
  above.
- `resources/checklist.md` — generic 16 coverage checks (F01–F16) used only when the case
  supplies no public rubric list.
- `resources/domain-model.md` — finite-domain model format for `finite_domain_solver.py`.
- `resources/result-template.json` — generic output skeleton, not a case answer.
- `scripts/generate_protocol.py`, `scripts/build_result.py`, `scripts/validate_result.py`,
  `scripts/precheck.py`, `scripts/finite_domain_solver.py`.
- `examples/proposal-*` — the fictional generate-and-revise flow (case, model, trace,
  result). `examples/synthetic-*` — the minimal solver interface. `examples/versioned-*` —
  the fictional versioned-feasibility flow retained from the family reference. All are
  explicitly fictional; none is a fixed-case answer.

## 14. Scope and limits

Applies when a case supplies a schedulable goal, a finite parameter domain, locatable
evidence and a decision expressible in the vocabulary above. It does not cover experiment
execution, raw-data analysis, continuous unconstrained optimisation, or approving a
safety/ethics question. Predicted responses and intervals are disclosure, not
measurement. Where the case supplies no quantitative relationship, the recommendation is
conditional on the stated assumption and the confirmation item that would test it.
