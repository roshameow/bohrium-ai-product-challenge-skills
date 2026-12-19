# Usage and Method Document

Version: 1.0.0. Companion to `SKILL.md`. Everything below describes exactly the shipped
bytes.

## 1. Complete invocation procedure

1. **Read the case.** Open `/input/case.json` and `/input/task.md`, then every file they
   reference under `/input`. For a PDF, extract the text and render the page whenever a
   table, subscript, sign, inequality or unit decides a limit. Never infer content from a
   filename or a domain label.
2. **Transcribe the model.** Write `/app/work/protocol_model.json` following
   `resources/generation-and-revision.md`. Every constant, declared value and limit carries
   the evidence id of the exact place it came from.
3. **Run the engine.**
   ```bash
   python3 /skills/weekly-skill/scripts/generate_protocol.py \
     --model /app/work/protocol_model.json --output /app/work/protocol_trace.json
   ```
4. **Run the shared enumerator too when the case supplies an explicit finite-domain model.**
   ```bash
   python3 /skills/weekly-skill/scripts/finite_domain_solver.py \
     --model /app/work/domain_model.json --output /app/work/domain_result.json
   ```
5. **Assemble the result early.**
   ```bash
   python3 /skills/weekly-skill/scripts/build_result.py \
     --case /input/case.json --model /app/work/protocol_model.json \
     --trace /app/work/protocol_trace.json --output /app/output/result.json
   ```
   This writes the whole declared structure from computed facts and names every gap in
   `uncertainties` and `contract_conformance.missing`. Re-run it after any model change; it
   is idempotent.
6. **Improve the model, not the prose.** If the trace shows a check that is unknown, a
   quantity the model never charges, or a route the case does not evidence, transcribe it
   properly and re-run steps 3–5. Never relax a real constraint to make the engine pass.
7. **Validate.**
   ```bash
   python3 /skills/weekly-skill/scripts/validate_result.py \
     --result /app/output/result.json --case /input/case.json
   python3 /skills/weekly-skill/scripts/precheck.py \
     --result /app/output/result.json --case /input/case.json
   ```
   Both are advisory lints. There is no gate: a case with no feasible plan, or an input
   the case under-specifies, must still produce `result.json`.

## 2. Input list

| Input | Required? | Used for |
|---|---|---|
| `/input/case.json` | yes | `case_id`, `contract_id`, case version, task text, sources, organizer prospective contracts, supplied versioned plans, declared finite domain, public rubrics, required validation, declared revision terms, `output_contract` |
| `/input/task.md` | yes | the deliverable and output tables, the seven areas, and the declared output contract wording |
| files referenced by the case | per case | the actual scientific source, price/booking/stock terms, SOPs, approval material |
| `/app/work/protocol_model.json` | produced by the Agent | the single evidence-linked transcription the engine reads |
| `/app/work/protocol_trace.json` | produced by the engine | every evaluated combination, rejection, generated version, revision state and schedule |
| `/app/work/domain_model.json` (optional) | produced by the Agent | the case's explicit finite-domain model for the shared enumerator |

If a number the case does not state is needed, either drop the term and say so, or add a
confirmation item naming the role and the artifact that would close it. Never guess a
threshold, a price, a rating, a capacity or a lot.

## 3. Output structure

`/app/output/result.json` keeps `case_id`, `result`, `evidence`, `status`, `uncertainties`
(plus `contract_id` and any further field the case's `output_contract` names). Inside
`result`:

| Field | Content | Completion standard |
|---|---|---|
| `review_scope` | case version, contract id, task, every version assessed with its decision, generation flag, revision state ids | a reader can see what was assessed |
| `coverage` | whether the case supplied public rubrics, their ids and definitions, the seven areas, the generic fallback note | the case's own rubrics are reproduced unchanged |
| `source_register` | every evidence record with type, title, version, exact locator, quote/value and a narrow interpretation | each decisive claim has a locator |
| `problem_formulation` | goal/hypothesis/estimand/claim scope, variable roles and declared levels, required controls with the confounding each excludes, readouts, equipment with limits and availability, the objective, the required validation and whether its charge really applied | an operator can execute it or knows exactly what is missing |
| `domain` | variables with role, unit, declared values, domain source, and the cartesian size | the declared domain is enumerated, not re-gridded |
| `generation` | the generation rule, the published selection order, the emitted versions with values/objective/schedule/source candidate, and the stop decision | another person can reproduce each candidate and see why the run stopped |
| `revision` | the revision rule, the flat change record, per-state applied changes with feasible-before/after, the scope state and the scope statement, and whether a recommendation survives the last state | every change keeps its reason and its effect on the conclusion scope |
| `constraint_catalog` | the static wording and evidence ids of every enforced check | a rejection is auditable without repeating text |
| `feasibility` | cartesian size, per-status counts, the failing-check histogram, a rejection sample, the unknown ledger, and the interpretation limit | arithmetic is exposed and its limits are stated |
| `cost_and_time` | the recommended candidate's totals and its schedule with completion, slack and verdict | cost and hours are recomputed including the validation charge |
| `sensitivity` | declared versus feasible values per parameter with the extreme endpoints, and the measurement-resolution note | no interpolation is implied |
| `plan_assessments` | one row per supplied and generated version per state: decision, hard failures with attribution, unresolved checks, selected values, objective, schedule check, checks, rubric states, the seven-area review, the calculations, and the risk/confirmation ids | every version appears exactly once and stays isolated |
| `comparison` | hard-gate summary, eligible plans, the tie-break statement | no hard-failing plan is recommended |
| `recommended_plan` | the best feasible generated version with its parameters, totals, schedule, basis and the decision scope | a plan is recommended only when no hard check fails |
| `recommendation_after_revision` | the last revision state and whether a recommendation survives it | the effect of the change on the recommendation is explicit |
| `conditions_to_start` | each open confirmation item with its question, role, artifact, due point and consequence | nothing unconfirmed is written as executable |
| `execution_ready_protocol` | state, blocking items and the ordered steps with predecessor, resource, duration, owner, gate and instrument flag | a reader can schedule it or sees what blocks it |
| `confirmation_items` | safety, ethics, equipment-availability and expert-confirmation items | category, role, artifact, due point, consequence and state are all present |
| `risks_and_exceptions` | per risk: trigger, detection, stop/containment, fallback, re-entry, owner, evidence ids | an unevidenced fallback is reported as unavailable |
| `change_record` | every applied change: term, kind, from, to, detail, reason, evidence ids, scope effect | a change is never a narrative patch |
| `evidence` | the source ledger plus one `derived_calculation` record per reported total | every reported number is traceable |
| `status` / `uncertainties` | `success` / `partial` / `cannot_determine` / `failed`, and every unresolved item with the resolution that would close it | missing or contradictory evidence lowers the status instead of being hidden |
| `contract_conformance` | the case's required fields, which are present, and which could not be met | the contract is checked explicitly |

## 4. Key method

- **One transcription artifact.** The engine reads only `protocol_model.json`. A limit that
  is not in the model is not enforced, so the model is the auditable transcription rather
  than a hidden convention.
- **Exact arithmetic.** Expressions are evaluated over `Decimal` by the shared safe
  evaluator from `finite_domain_solver.py`. No `eval`, no attribute access, no imports.
- **Thresholds where the case puts them.** A continuous threshold stays a hard constraint,
  not a domain cut, so a rejection carries its offending value, its limit and its unrounded
  slack.
- **Attribution.** Every rejected combination and every rejected version names the failing
  check, the offending value, the limit, the slack and the evidence ids. An attribution
  whose slack cannot be computed says `unknown` rather than guessing.
- **Controls are reverse-derived from the goal.** The sources declare the required controls;
  the model carries them as indicator variables and hard constraints, so a design missing
  the positive control is rejected by a named check rather than by opinion.
- **Generation.** Every declared combination is evaluated; only combinations with no failing
  and no unknown hard check become candidates; candidates are ranked by the published
  selection order; the first `max_generated_versions` become `GEN-<rank>/g<n>`.
- **Validation is charged.** The required validation run is modelled inside the derived
  quantities and listed in `required_validation.charge_names`; the engine reports
  `validation_charge.charged` and a false value must be fixed before the budget arithmetic
  is trusted.
- **Schedule.** The step template is ordered by its declared dependency chain, then runs are
  placed from the earliest released slot forward at `runs_per_day` on the allowed weekday
  names; completion is compared with the deadline and the day difference is the slack.
- **Revisions are labelled states.** A revision never mutates an assessed version: it
  creates a new label, re-enumerates, re-ranks and re-assesses, then reports
  `scope_preserved` / `scope_narrowed` / `scope_closed` / `scope_widened` /
  `unchanged_no_feasible_set`.
- **Advisory by design.** The engine always exits 0; a transcription error is reported inside
  the trace as `engine_error` with a repair hint. `precheck.py` exits 0 unless `--strict`.

## 5. Applicable and inapplicable situations

Applies to: a research goal plus a finite parameter domain; versioned candidate plans under
prospective organizer terms; a plan that must be revised when a price, capacity, booking or
availability term changes; a case whose answer is a schedulable plan with an evidence trail.

Does not apply to: running the experiment; analysing raw data; a literature review or
paper writing; continuous unconstrained optimisation; approving a safety or ethics
question; anything where the case states no locatable evidence and no declared domain.

## 6. Limits

1. Engine feasibility is arithmetic under the encoded prospective constraints. It is not
   experimental validation, not a held booking, not a vendor quote, not a delivered lot, and
   not an approval.
2. A predicted response, a surrogate objective or an interval is disclosure, not
   measurement. Where the case states only a direction, the recommendation is conditional on
   the labelled assumption and the confirmation item that would test it.
3. Declared values are the only admissible values: an interval in `sensitivity` states the
   extreme feasible declared values and never implies interpolation.
4. The assembler cannot invent a field the case never declares and never states; it names
   the gap in `uncertainties` and `contract_conformance.missing` instead.
5. The lints cannot verify a bespoke non-JSON-Schema output contract, and they cannot judge
   the scientific correctness of a transcribed constant — that is the reader's check
   against the cited locator.
6. The package ships fictional examples only. It makes no claim about any organizer fixed
   case and reports no invented score.

## 7. Failure handling

| Situation | Behaviour | Where it is visible |
|---|---|---|
| Model transcription error (bad expression, unknown name, oversized domain) | engine writes a trace with `status: "engine_error"`, `errors[]` and a `repair_hint`, prints `ENGINE-ERROR`, exits 0 | `result.feasibility` is empty of claims; the assembler writes `status: "failed"` |
| Unreadable or missing case/model file | assembler writes `result.json` with the exact error and the gap list, exits 0 | `uncertainties[].id = U-MODEL` |
| Unreadable source file referenced by the case | the term is dropped, affected versions become `unknown`, the case status is lowered, a confirmation item names the role and artifact to close it | `uncertainties`, `confirmation_items` |
| Conflicting constraints (booking window shorter than the slots the required validation plus the main run need) | both constraints are kept; the binding check is named with its slack; the state reports `scope_closed` | `revision.states[].scope_state` |
| No feasible combination | `recommended_plan = null`; the failing-check histogram, binding checks, smallest blocking set and scope statement carry the answer | `feasibility`, `uncertainties` |
| Value outside the declared domain | that version is `indeterminate` with the offending field and value; never snapped into range and never completed from another version | `unresolved_hard_checks`, `uncertainties[].id = U-UNKNOWN` |
| Evaluation error in an expression | check state `unknown`, with the recorded reason; never `fail` and never `pass` | `feasibility.unknown_ledger` |
| Required validation not actually charged | `validation_charge.charged = false` with the per-quantity checks | `problem_formulation.validation_charge` |
| Resource merely catalogue-listed, or an approval unconfirmed | kept as an open confirmation item; the plan stays arithmetic | `conditions_to_start`, `execution_ready_protocol.blocking_items` |
| Ambiguous custom output contract | the named fields are kept, the namespaced `generation` / `revision` blocks are added, and the interpretation is documented | `contract_conformance` |

## 8. Self-check (what a user runs to decide the result is usable)

```bash
python3 scripts/precheck.py --result /app/output/result.json --case /input/case.json
```

This reports, without changing the file: the outer contract fields, the declared result
sections, whether every referenced evidence id exists in the ledger, whether every evidence
record has a locator, whether every plan assessment carries the seven areas, whether any
`feasible` row still has an unresolved hard check, whether a hard-failing row was marked
feasible, whether a recommended plan exists with selected parameters, whether every protocol
step has its id/order/action/resource/owner/gate, whether a revision change record exists
without its states, and whether every case-supplied rubric id appears in each assessment's
rubric matrix. It exits 0 by default (`--strict` opts into a non-zero exit).

Package-level self-check:

```bash
python3 scripts/precheck.py --check-constants   # the three constants copies agree
python3 scripts/precheck.py --self-test         # full pipeline, determinism, hygiene
python3 scripts/precheck.py --resource-guard    # wall/RSS bound at the published trial count and ~3x scale
```
