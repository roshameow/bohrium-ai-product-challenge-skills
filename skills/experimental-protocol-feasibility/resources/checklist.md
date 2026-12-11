# Feasibility Review Checklist (16 checks)

Version: 1.0.0

This is a generic coverage map, not a replacement for case-defined scoring. If a case supplies its own 16 public rubric items, IDs, hard/soft labels, thresholds, or validation requirements, preserve and apply them exactly; map them to the areas below and add generic checks only as clearly labeled supplemental coverage. Otherwise apply each check separately to every supplied candidate plan/version. In the absence of an explicit classification, treat scientific validity, required controls, resource capacity, deadline, parameter limits, ethics, and safety prerequisites as hard whenever their failure would prevent lawful, safe, or interpretable execution.

| ID | Area | Check | Required evidence and decision rule |
|---|---|---|---|
| F01 | Hypothesis/variables | Testable objective and estimand | Pass only if the plan states a testable question/estimand consistent with the task and source. A broad aim without a measurable outcome is unknown/fail according to the contract. |
| F02 | Hypothesis/variables | Variable roles and levels | Identify independent, dependent, controlled, nuisance/blocking variables and permitted levels. Missing required levels or confounding is not a pass. |
| F03 | Controls/readouts | Controls and comparators | Each required positive, negative, vehicle, sham, baseline, reference, or process control must be present with purpose and matching conditions. |
| F04 | Controls/readouts | Readout, QC, and acceptance rule | The readout, unit, sampling time, QC, success/failure criterion, and required validation must be explicit and source-grounded. |
| F05 | Equipment/material/sample | Equipment capability and accessories | Compare model/mode, range, accuracy, capacity, compatibility, accessory, calibration, qualified operator, and dated availability/booking. Model name or nominal inventory alone is insufficient; hazardous operation must be downstream of required training/safety gates. |
| F06 | Equipment/material/sample | Material identity and quantity | Check grade/specification, lot or compatibility constraints, usable quantity, loss/overage, lead time, storage, and expiry where supplied. |
| F07 | Equipment/material/sample | Sample source, count, and integrity | Recompute total sample demand from groups, replicates, repeats, pilot/validation/QC, attrition, failed-run allowance when case-required, and destructive steps; verify source, consent/approval link, storage, and stability. |
| F08 | Equipment/material/sample | Staffing and external dependency | Check required roles, operator qualifications, vendor/core handoffs, and whether an external service is evidenced as available under the scenario. |
| F09 | Time/cost | Critical path and deadline | Build an acyclic dependency graph; separate hands-on, instrument occupancy, waiting/incubation, approvals/training, validation, procurement, booking, handoffs, and turnaround. Compute earliest finish against supplied calendars; a sum of durations or missing dated availability cannot pass a dated deadline. |
| F10 | Time/cost | Booking and throughput | Check slot duration, setup/cleanup, capacity per run, validation/QC runs, number of runs, allowed dates, concurrency, cumulative demand over intervals, qualified staffing, and queue/turnaround terms. Identify the bottleneck resource and booking/deadline slack. |
| F11 | Time/cost | Cost and budget | Recompute fixed, per-unit, per-run, pilot/validation/QC, service, shipping, and required overage costs under the stated price contract; compare the unrounded total using the exact operator and report signed margin. |
| F12 | Parameter range | Scientific and equipment bounds | Every chosen parameter must lie in the intersection of permitted scientific, equipment, material, safety, and organizer domains, honoring inclusive/exclusive endpoints and coupled conditions; separate component-wise compatibility does not prove a combined operating point. |
| F13 | Parameter range | Finite-domain completeness and sensitivity | Enumerate every allowed combination or justify a mathematically complete pruning. Report the feasible set, exact gate margins, and sensitivity to stated uncertain inputs. Arithmetic feasibility does not open validation, booking, approval, or safety gates. |
| F14 | Risk/exception | Failure modes and stop/fallback rules | For each consequential risk: quantitative/observable trigger, detection, containment/stop, source-authorized fallback, estimand/control preservation, resource/time/cost/sample and safety deltas, revalidation, re-entry criterion, and owner role. A fallback without evidence and recomputed affected hard checks is unavailable mitigation. |
| F15 | Ethics/safety | Ethics, consent, privacy, and governance | Identify human/animal/personal-data involvement and required approval/status/artifacts. Link each approval/consent/data-governance gate as a predecessor of the affected step. Prospective, expired, wrong-scope, or missing approval is not approved. |
| F16 | Ethics/safety | Chemical/biological/physical safety | Identify hazards, quantitative exposure/containment limits where supplied, compatibility, PPE, waste, training, transport/storage, emergency and specialist-review requirements. Link each hard safety gate to the hazardous step and state the consequence if negative or unresolved. |

## Hard-gate logic

For plan `p`:

- `hard_failures(p) = {check | hard(check) and state(check) = fail}`
- `hard_unknowns(p) = {check | hard(check) and state(check) = unknown}`

Decision:

1. if `hard_failures` is non-empty: `infeasible`;
2. else if `hard_unknowns` is non-empty: `indeterminate`, or `conditionally_feasible` only if each unknown is an explicit pre-start confirmation that does not require scientific redesign and the case permits that classification;
3. else if required pre-start actions remain: `conditionally_feasible`;
4. else: `feasible`.

A soft score or preference never cancels a hard failure.

## Evidence quality

Each row must cite:

- at least one requirement source;
- the exact plan location;
- calculation IDs when arithmetic is involved;
- an exact locator and quote/value.

Evidence source types should be labeled:

- `scientific_source`: scientific method/range/interpretation;
- `organizer_contract`: prospective resource, price, booking, deadline, or scenario constraint;
- `candidate_plan`: proposed version content;
- `derived_calculation`: transparent arithmetic based on cited inputs;
- `expert_confirmation`: named unresolved specialist decision, not a fact.

## Minimal blocking set

Report all failed hard checks. When multiple failures have the same root cause, also give the smallest actionable blocking set, but do not hide dependent failures. Example: insufficient instrument capacity may jointly cause throughput and deadline failure; both checks remain visible while one resource change may address both.
