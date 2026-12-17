# Optimisation Checklist (16 checks, P01–P16)

Version: 1.0.0. A coverage map for the seven output areas the task names. If the case
supplies its own public rubric ids, hard/soft labels or thresholds, **use those ids and
keep them unchanged**, and use this table only as the mapping underneath. Otherwise
apply P01–P16 in order to the case as a whole.

Mark each check `pass`, `fail`, `unknown` or `not_applicable`. Silence is `unknown`,
never `pass`. A hard check that fails makes the recommendation unusable regardless of
how good the objective value looks.

| ID | Area | Check | Pass condition |
|---|---|---|---|
| P01 | Objective | Testable question and estimand | A measurable response, its unit and the question it answers are stated and consistent with the sources |
| P02 | Objective | Objective expression and direction | The response model is written as an expression over declared quantities, with direction and unit, and its basis (stated law, calibration, trend, or labelled assumption) is named |
| P03 | Readout | Measurement definition | Method, replicates, CV/tolerance, blank/control handling and the acceptance rule are explicit |
| P04 | Variables and controls | Variable roles and controls | Independent, dependent, controlled and nuisance variables are identified; each control has a purpose and a matching condition |
| P05 | Domains | Declared finite domains | Every parameter carries its declared values, ascending, with the source of each range; nothing is re-gridded or interpolated |
| P06 | Domains | Domain ∩ limits | The chosen value lies inside the intersection of equipment range, material rating, safety bound and organiser domain, with strict/inclusive endpoints honoured |
| P07 | Constraints | Constraint completeness | Every declared limit that can bind is encoded as an expression with a kind, a one-line meaning and an evidence id |
| P08 | Constraints | Capacity and material arithmetic | Well/plate/vial counts, lot mass, reagent use and sample demand are recomputed from the declared counts, including loss and the validation run |
| P09 | Budget | Cost arithmetic | Fixed, per-unit, per-run and service prices are recomputed from the price contract; the total includes the required validation charge; the unrounded total is compared with the limit |
| P10 | Budget | Time and booking arithmetic | Setup, hands-on, instrument occupancy, waiting and the required validation hours are summed against the declared slot/booking limit |
| P11 | Search | Candidate generation and coverage | The grid rule (exhaustive or the declared reduction) is recorded, and the reduction rule is stated, not silent |
| P12 | Search | Per-round evidence | Every round records the chosen point, the prediction or rationale, the observed outcome and the acceptance or rejection, with its rule quoted |
| P13 | Search | Stop criterion | The rule that fired is named, with evaluation count, patience/improvement numbers and the untried remainder |
| P14 | Search | Sensitivity and feasible intervals | One-at-a-time sweeps, tornado order, binding constraint with slack, and the measurement-resolution comparison are reported |
| P15 | Risk | Failure modes and exception handling | Each consequential risk has trigger, detection, containment, fallback, re-entry, owner; no-feasible, conflicting-constraint, missing-input, out-of-domain and evaluation-error paths each have a stated behaviour |
| P16 | Evidence and confirmation | Traceability and unconfirmed status | Every decisive number cites a locator; every safety/ethics/equipment/expert item is a confirmation item with question, role, artifact, due-before step, consequence and state; nothing unconfirmed is written as approved or executable |

## Hard / soft classification used when the case does not say

Hard: P01, P03 (a readout with no acceptance rule cannot be judged), P05, P06, P07,
P08, P09, P10, P11, P13, P16, and P15 for safety-relevant risks.

Soft: P02 basis labelling (an assumption is acceptable if it is labelled and carries a
confirmation item), P12 wording, P14 (reporting depth).

## Aggregation

For the recommendation:

1. if any hard check is `fail`, the setting is unusable: report it, do not recommend it;
2. else if any hard check is `unknown`, the case status is `partial` or
   `cannot_determine` and the unknown checks become confirmation items;
3. else the setting may be recommended, with open confirmations listed.

Never average a hard failure into a score. Never let a high objective value cancel a
failed budget, capacity, safety or material check.
