---
name: versioned-feasibility-review
description: Audit and compare versioned experimental plans against source-grounded scientific, resource, price, booking, sample, timing, parameter, risk, ethics, and safety constraints. Use when a case supplies candidate plan versions, finite parameter domains, hard thresholds, or required validation and needs reproducible arithmetic plus an auditable feasible, conditionally feasible, infeasible, or indeterminate decision.
---

# Versioned Experimental Feasibility Review

## Decision consistency

Join recommendations and eligible alternatives by both plan ID and version. An obsolete version cannot borrow a replacement's feasibility. Reconcile the rubric matrix with the seven-area review before ranking. A hard failure blocks execution even for the lowest-cost option; keep unresolved constraints visible. Prefer explicit `plan_id` and `version` objects to prose references.

## Goal and boundary

Produce a reproducible go/no-go review, not a plausible-sounding protocol. Inspect the actual fixed-case files, compare every supplied plan version under the same case contract, expose arithmetic, and identify exactly what can start, what must change, and what still needs expert confirmation.

Cover seven areas:

1. hypothesis and variables;
2. controls and readouts;
3. equipment, materials, staff, and samples;
4. time, booking, turnaround, and cost;
5. parameter ranges and finite-domain choices;
6. risks, exceptions, fallback, and stop rules;
7. ethics and safety.

Do not execute experiments, fabricate missing records, replace specialist approval, perform an unrelated literature review, or describe a prospective organizer scenario as an actual laboratory, vendor quote, approval, booking, or future response.

## Runtime contract

At evaluation time:

- read `/input/case.json` and `/input/task.md` first;
- inspect every actual file they reference under `/input`;
- work under `/app/work`;
- write final artifacts under `/app/output`;
- always write `/app/output/result.json`;
- preserve every field in the case's original `output_contract` and its `case_id`;
- use helper files from `/skills/weekly-skill`.

Save an honest partial `result.json` early and improve it. Never infer source content from a filename or domain label.

## Decision vocabulary

Plan decision:

- `feasible`: every hard requirement is evidenced and passes, including required validation.
- `conditionally_feasible`: no hard requirement fails, but explicit pre-start conditions remain and can be resolved without changing the scientific question. Name each condition, required evidence/owner, and trigger or deadline.
- `infeasible`: at least one hard requirement fails. Report every hard failure and the smallest actionable blocking set.
- `indeterminate`: missing, contradictory, unreadable, or out-of-domain evidence prevents a defensible decision.

Case execution status is separate: `success`, `partial`, `cannot_determine`, or `failed`.

Check state: `pass`, `fail`, `unknown`, `not_applicable`. Silence is `unknown`, never `pass` or `not_applicable`.

Resource state: `available`, `bookable`, `procurement_required`, `outsourcable`, `unavailable`, `unknown`.

## Evidence rules

1. **Case evidence is authoritative.** Read actual scientific sources, candidate plans, resource lists, price/booking contracts, SOPs, and approval material.
2. **Keep source roles separate.** Scientific sources support scientific method/range claims. Organizer contracts support the prospective scenario's resource, price, booking, deadline, and capacity. Candidate plans state proposed actions. Derived calculations prove only arithmetic under cited inputs.
3. **Case rubrics stay unchanged.** If the case supplies its own 16 public rubric items, IDs, hard/soft labels, thresholds, or validation requirements, reproduce them exactly. Do not rename, weaken, average, or replace them. `resources/checklist.md` is only a coverage map when case rubrics exist.
4. **Do not mix versions.** Assess one named plan/version at a time. Never borrow a control, resource, parameter, or mitigation from another version. If modifications are allowed, create a labeled derived option and recompute every affected constraint.
5. **Cite before concluding.** Every pass, fail, unknown, number, blocker, condition, and recommendation cites evidence IDs.
6. **Preserve units and inequalities.** Record original and normalized units; honor strict/inclusive endpoints; do not round before threshold tests.
7. **Hard gates dominate preference.** A score or attractive benefit cannot cancel safety, ethics, scientific-validity, deadline, resource, or other hard failure.
8. **Missing is not satisfied.** Unknown hard checks block `feasible`.
9. **No unsupported precision.** Preserve ranges, record assumptions, and show sensitivity. Do not invent a point estimate.
10. **Web evidence cannot silently replace fixed-case evidence.** Use external information only if the task permits it, label it, and explain conflicts.

## Workflow

### 1. Freeze case, versions, contract, and sources

Read task and case JSON before interpretation. Record:

- `case_id`, case version, and output contract;
- all candidate plan IDs and versions (normally three versions per case when supplied);
- case rubric IDs, hard thresholds, finite domains, required validation, and tie-break rules;
- every referenced file, role, version/date, and local SHA-256;
- missing or unreadable files and affected checks.

Do not continue as if a required file exists. Continue only with an explicit partial/unknown record.

### 2. Build source register and evidence ledger

Assign stable IDs such as `EV-P2-04`. Each evidence record contains:

- source type: `scientific_source`, `organizer_contract`, `candidate_plan`, `derived_calculation`, or `expert_confirmation`;
- path/title and supplied version/date;
- exact locator: JSON pointer, text lines, CSV row/key, or PDF page plus section/table/figure;
- a short exact quote or value;
- a narrow interpretation;
- local SHA-256 when practical.

For PDFs, use extraction to locate content but inspect the rendered page when tables, subscripts, signs, inequalities, or units affect a decision. Record both sides of contradictions. Apply only a precedence rule stated by the case; otherwise mark the check unknown.

### 3. Create a version-isolated requirement matrix

When the case has its own public rubrics, use those exact IDs as rows and map them to the seven areas. Otherwise use the generic 16 checks in `resources/checklist.md`.

For each plan/version and each applicable row, record:

- rubric/check ID and area;
- exact requirement and hard/soft class;
- plan claim/action with plan locator;
- requirement and plan evidence IDs;
- normalized values/units;
- `pass`, `fail`, `unknown`, or `not_applicable`;
- consequence;
- smallest case-permitted correction;
- required expert confirmation.

Add supplemental checks only when needed for seven-area coverage, clearly labeled as supplemental so they do not alter the case's own rubric denominator.

### 4. Reconstruct each plan without silent repair

Extract:

- testable hypothesis/estimand;
- independent, dependent, controlled, nuisance, and blocking variables;
- controls and purpose;
- ordered steps/dependencies;
- parameter values, ranges, and allowed alternatives;
- equipment model/mode/accessories/capacity/calibration;
- materials, quantities, grades, loss/overage, storage, and lead time;
- samples, source, groups, replicates, attrition, destructive use, storage, and approval links;
- staffing/external dependencies;
- readouts, QC, acceptance, validation, and stop criteria.

Flag missing or contradictory content. Suggestions go in corrective actions; they do not become part of the assessed version.

### 5. Normalize and calculate

Maintain a calculation ledger. Every calculation shows:

- formula;
- substituted source values and evidence IDs;
- unit conversion;
- unrounded result;
- threshold and direction;
- slack/margin;
- assumptions or input range.

Calculate all relevant totals and bottlenecks: group/replicate/sample demand, material demand including stated loss, number of runs, capacity, setup/cleanup, hands-on labor, instrument occupancy, waiting/incubation, procurement, booking, external turnaround, critical path, completion date, fixed/per-unit/per-run/service/shipping cost, budget margin, and scientific/equipment parameter intersection.

For finite domains, create `/app/work/domain_model.json` from source-supported values and run:

```bash
python /skills/weekly-skill/scripts/finite_domain_solver.py \
  --model /app/work/domain_model.json \
  --output /app/work/domain_result.json
```

See `resources/domain-model.md`. The solver uses exact Decimal arithmetic and a safe expression subset. Inspect the complete feasible set and all errors. Do not discretize a continuous range unless the case explicitly supplies the discrete domain. Do not call a passing combination experimentally validated.

### 6. Apply hard gates, then preferences

For each version:

1. evaluate every case hard threshold and required validation;
2. collect all failed hard checks;
3. collect unresolved hard checks separately;
4. assign the plan decision;
5. only among plans without hard failures compare soft criteria using the case tie-break rules.

Do not collapse checks to a weighted score unless the case requires it. If no feasible option exists, report `none` as recommendation plus blockers. “Closest” options remain infeasible and must be labeled as such.

For a recommended version state:

- why alternatives lose, with evidence;
- conditions precedent to starting;
- allowed modifications, if any;
- recomputation and validation status after modifications.

### 7. Review risks, exceptions, ethics, and safety

For each consequential risk, record trigger, detection, immediate containment/stop action, allowed fallback, re-entry criterion, owner/confirmation role, and evidence. An unevidenced fallback is unavailable.

Escalate rather than auto-resolve ethics approval, consent, animal use, personal data, biosafety, hazardous handling, equipment operation outside documented capability, contradictory hard thresholds, or changes to the scientific estimand.

### 8. Write the result

Honor the original output contract exactly. At minimum retain:

```json
{
  "case_id": "...",
  "result": {},
  "evidence": [],
  "status": "success|partial|cannot_determine|failed",
  "uncertainties": []
}
```

Within `result`, include when compatible:

- `review_scope` and source/case versions;
- `source_register`;
- `plan_assessments`, one per supplied version;
- exact case-rubric matrix and seven-area mapping;
- `comparison` and hard-gate summary;
- `recommended_plan` or `null`;
- `conditions_to_start`;
- `execution_ready_protocol` carrying the ordered `steps` (step id, order, action, predecessor, resource, duration, owner, gate, evidence) or exact blockers preventing one;
- `confirmation_items`, one row for each safety, ethics, equipment-availability, and expert-confirmation item, each naming the bounded question, the qualified role, the required artifact, the due-before step or date, the consequence of leaving it unresolved, its state, and evidence;
- `change_record` for every permitted derived option.

Each plan assessment includes plan/version, decision, hard failures, unresolved hard checks, calculations, risks/exceptions, and expert confirmations carrying the same bounded question/role/artifact/due-point/consequence fields. A confirmation that is not closed is never written as an executable or approved fact. Structured evidence must contain exact locators. Preserve exact decimals as strings when binary JSON-number semantics could obscure threshold arithmetic.

### 9. Validate

Run:

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  --result /app/output/result.json \
  --case /input/case.json
```

Then manually confirm:

- every supplied plan/version appears once;
- all seven areas and every case-supplied public rubric/hard threshold appear unchanged;
- every decisive claim cites evidence;
- every derived number exposes formula, units, threshold, and margin;
- no hard-failing plan is recommended;
- no plan with unresolved hard checks is called feasible;
- modifications were recomputed, not patched narratively;
- prospective scenarios are not written as actual real-world commitments or approvals;
- status and uncertainty match missing/conflicting evidence.

If validation fails, repair it or return an honest partial/failed result with findings.

## Failure handling

- Missing/unreadable source: name it, list affected rubrics/plans, mark unknown, lower status.
- Contradictory versions: isolate them; never merge.
- Parameter outside supplied domain: fail unless domain expansion is explicitly allowed.
- No feasible combination: report full blockers; do not relabel near misses.
- Solver/model error: preserve error and model; correct only transcription errors grounded in source.
- Ethics/safety undecidable: stop at conditional or indeterminate and name required specialist/artifact.
- Ambiguous custom output contract: preserve named fields, add a namespaced `feasibility_review`, and document the interpretation.

## Resources

- `resources/checklist.md` — generic 16-check coverage map and hard-gate rules.
- `resources/domain-model.md` — finite-domain input format.
- `resources/result-template.json` — generic skeleton, not a fixed-case answer.
- `scripts/finite_domain_solver.py` — safe exhaustive Decimal solver.
- `scripts/validate_result.py` — result/evidence/decision consistency lint.
- `examples/synthetic-*` — explicitly synthetic solver/interface demonstration.
- `examples/versioned-*` — explicitly synthetic input, finite-domain model and output showing the complete declared flow: three versioned plans, source-grounded evidence roles, organizer prospective contracts, the case's own 16 public rubrics, the required validation run, ordered protocol steps and confirmation items. Never a fixed-case answer.
