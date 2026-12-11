# Dependency, Gate, and Recovery Record

Version: 1.0.0

Use this structure when the case output contract permits additive fields. Case-defined rubric IDs and thresholds remain authoritative.

## 1. Dependency graph

Create one graph per plan/version. A node is an activity or gate, not a paragraph.

```json
{
  "node_id": "P2-N07",
  "kind": "approval|training|procurement|booking|preparation|validation|execution|qc|handoff|acceptance",
  "description": "Required assay validation batch",
  "predecessor_ids": ["P2-N03", "P2-G-SAFE-01"],
  "duration": {"value": "4", "unit": "day", "type": "turnaround"},
  "resource_ids": ["RES-PLATE-READER", "MAT-KIT"],
  "capacity_demand": "1 slot; 12 samples",
  "availability_window": "case-supplied dates or unknown",
  "acceptance_gate_id": "P2-G-VAL-01",
  "evidence_ids": ["EV-..."]
}
```

Rules:

1. Reject cycles and missing predecessors.
2. Approval, training, containment, and validation gates precede the regulated/hazardous/main-execution node.
3. Compute earliest start/finish from predecessors and supplied calendars. Parallel branches use `max(predecessor_finish)`, not summed duration.
4. Add setup/cleanup and external handoff/turnaround where stated.
5. Check cumulative resource demand over each dated interval. A nominally available instrument can still be infeasible because slots overlap or throughput is insufficient.
6. Report critical path, deadline slack, zero/low-slack nodes, and the resource whose capacity/calendar controls completion.
7. If a required date, booking calendar, or predecessor duration is absent, schedule feasibility is `unknown`; a duration-only estimate cannot pass a dated deadline gate.

## 2. Quantitative hard gate

```json
{
  "gate_id": "P2-G-BUDGET-01",
  "check_id": "R11",
  "class": "hard",
  "expression": "fixed + runs*per_run + shipping <= budget",
  "left_value": "9840.00",
  "operator": "<=",
  "threshold": "10000.00",
  "unit": "CNY",
  "margin": "160.00",
  "margin_definition": "threshold-left_value; nonnegative passes",
  "state": "open",
  "predecessor_ids": [],
  "evidence_ids": ["EV-PRICE", "EV-CALC"]
}
```

Keep original and normalized units. Use the exact source operator (`<` differs from `<=`). Do not round before testing. State the sign convention for margin. For ranges, evaluate the whole supported range or show best/worst-case gates; do not replace it with an invented midpoint.

Validation, pilot, QC, overage, attrition, destructive use, failed-run allowance, setup/cleanup, service, and shipping are included only when supported by the case; when required by the case, omitting them is a failed or unknown gate, not a zero.

## 3. Expert-confirmation gate

```json
{
  "gate_id": "P2-G-EXPERT-03",
  "affected_check_ids": ["R12", "R16"],
  "affected_step_ids": ["P2-N08"],
  "question": "Does the documented equipment mode permit 37 C operation with solvent X at the proposed concentration?",
  "why_unresolved": "The supplied manual covers temperature and solvent compatibility separately but not their combination.",
  "confirming_role": "equipment safety officer or manufacturer-authorized application specialist",
  "required_artifact": "signed compatibility determination referencing model/accessory and concentration",
  "due_before": "P2-N08",
  "state": "unresolved",
  "if_negative": "plan is infeasible unless a case-permitted compatible mode is fully recomputed",
  "if_unresolved": "execution remains blocked; decision cannot be feasible",
  "evidence_ids": ["EV-MANUAL-...", "EV-PLAN-..."]
}
```

Do not name a person not supplied by the case. The question must be answerable as yes/no or within a bounded range. “Confirm with an expert” alone is not a gate.

## 4. Recovery path

```json
{
  "recovery_id": "P2-REC-02",
  "trigger": "validation recovery <= stated threshold",
  "detection": "validation report metric and locator",
  "immediate_action": "stop main run; quarantine affected batch",
  "fallback": "case-authorized alternate preparation",
  "estimand_and_controls_preserved": true,
  "source_authorization_evidence_ids": ["EV-SOP-..."],
  "changed_step_ids": ["P2-N05", "P2-N07"],
  "resource_time_cost_sample_deltas": ["+1 validation batch", "+12 samples", "+4 days", "+CNY 600"],
  "new_or_changed_gate_ids": ["P2-G-SAMPLE-02", "P2-G-DEADLINE-02"],
  "revalidation_threshold": "source-backed exact threshold",
  "reentry_criterion": "all changed hard gates open and validation passes",
  "classification": "ready|conditional|proposed_unverified|forbidden",
  "residual_risk": "...",
  "evidence_ids": ["EV-...", "EV-CALC-..."]
}
```

A recovery path cannot reduce risk unless it is source-authorized, preserves the scientific question/required controls, and all affected sample/resource/schedule/cost/parameter/safety gates are recomputed. If it changes the estimand, violates a hard requirement, or requires an unavailable resource, classify it `forbidden`. If evidence or recomputation is missing, classify it `proposed_unverified`.

## 5. Conditions to start

List conditions in topological/dependency order. Each condition references a closed or unresolved gate, required artifact, responsible role, and due-before step/date. A plan is execution-ready only when every hard gate is open and every required validation/acceptance gate has passed; a promising finite-domain combination alone is not execution readiness.
