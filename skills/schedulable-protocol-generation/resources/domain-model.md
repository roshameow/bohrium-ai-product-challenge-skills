# Finite-Domain Solver Model

Version: 1.0.0

`finite_domain_solver.py` exhaustively evaluates a finite Cartesian product with Decimal arithmetic. It is intended for the organizer's finite parameter domains and transparent arithmetic, not continuous optimization.

## Invocation

```bash
python scripts/finite_domain_solver.py --model domain_model.json --output domain_result.json
```

## Model format

```json
{
  "model_id": "synthetic-example-v1",
  "variables": [
    {"name": "replicates", "values": [3, 4], "unit": "count", "evidence_ids": ["EV-PLAN-01"]},
    {"name": "volume_ul", "values": [50, 100], "unit": "uL", "evidence_ids": ["EV-SCI-02"]}
  ],
  "constants": {
    "groups": "4",
    "available_ul": "1500",
    "budget": "200"
  },
  "derived": [
    {"name": "sample_demand_ul", "expression": "groups * replicates * volume_ul", "unit": "uL", "evidence_ids": ["EV-PLAN-01", "EV-SCI-02"]},
    {"name": "cost", "expression": "replicates * 40", "unit": "currency", "evidence_ids": ["EV-PRICE-01"]}
  ],
  "constraints": [
    {"id": "C-SAMPLE", "expression": "sample_demand_ul <= available_ul", "severity": "hard", "evidence_ids": ["EV-STOCK-01"]},
    {"id": "C-BUDGET", "expression": "cost <= budget", "severity": "hard", "evidence_ids": ["EV-BUDGET-01"]}
  ],
  "objectives": [
    {"id": "O-COST", "expression": "cost", "direction": "min"}
  ]
}
```

JSON numbers and numeric strings are converted to exact Decimal values. Numeric strings are recommended for values copied from source documents.

## Supported expression syntax

- names from variables, constants, and previously declared derived values;
- numeric literals;
- `+`, `-`, `*`, `/`, `%`, and integer powers (`**`);
- comparisons `<`, `<=`, `>`, `>=`, `==`, `!=`;
- Boolean `and`, `or`, `not`;
- functions `min`, `max`, `abs`, `ceil`, and `floor`.

No attribute access, indexing, imports, arbitrary function calls, or Python `eval` is used. Derived expressions are evaluated in listed order, so a derived value may reference an earlier one.

## Output meaning

The output includes:

- input model hash;
- total combinations;
- every evaluated combination;
- derived values;
- each constraint result;
- hard-feasible combinations;
- objective values;
- error records, if any.

A combination is hard-feasible only when all hard constraints evaluate to true and no evaluation error occurs. Soft constraints are reported but do not change `hard_feasible`.

## Modeling rules

1. Transcribe only case-supported values and domains.
2. Convert units before comparison; name converted values clearly.
3. Represent ranges by enumerating the organizer-supplied finite values. Do not discretize a continuous range silently.
4. Include all stated fixed costs, per-run costs, overage/loss, setup/cleanup, capacity, and validation requirements.
5. Model strict versus inclusive bounds exactly.
6. Keep uncertain values as finite alternatives if the case supplies alternatives; otherwise handle them as an explicit assumption/sensitivity outside the solver.
7. Preserve the model and solver output as evidence for the final review.
8. Never call a solver combination experimentally validated; it is only arithmetically feasible under the encoded prospective constraints.
