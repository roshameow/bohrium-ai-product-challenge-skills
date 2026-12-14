# Minimal example (illustrative, not a formal case result)

This shows the interface end to end on the bundled synthetic case. The input is
`examples/synthetic-numerics/`; the numbers below are the values this Skill
actually produced for that example and are shown only to explain the interface.
They are **not** an official case result and must not be presented as one. Wall
clock and the runtime metric vary between machines; the verdicts and orders do
not.

## 1. Inspect

```bash
python3 scripts/numerics.py inspect --input examples/synthetic-numerics --out /tmp/inspect.json
```

```json
{"status": "inspected", "materials": 6,
 "contract_fields": ["case_id", "status", "summary", "methods", "parameters",
                     "comparisons", "tolerances", "deviations", "environment",
                     "materials", "refusals", "evidence", "cross_checks",
                     "convergence", "tolerance_sensitivity", "replay",
                     "uncertainty"],
 "python_modules": 2, "case_state": {"present": true, "error": null}}
```

## 2. Prepare and author

```bash
python3 scripts/numerics.py prepare --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
cp examples/synthetic-numerics/spec.json /tmp/work/spec.json
```

`prepare` scaffolds `spec.json`; here we copy the authored example spec. The
authored spec declares two methods, three metrics, one cross-check and one
step-refinement sweep per method.

## 3. Run

```bash
python3 scripts/numerics.py run --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
```

```json
{"status": "ran", "methods": 2, "ok": 2, "failed": 0}
```

## 4. Finalize and validate

```bash
python3 scripts/numerics.py finalize --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
python3 scripts/numerics.py validate --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
```

```json
{"status": "finalized", "state": "complete", "methods": 2, "comparisons": 6,
 "explained": 1, "unexplained": 2, "cross_checks": 1, "cross_agreements": 1,
 "convergence_studies": 2, "evidence_failures": 0, "attribution_failures": 0}
{"valid": true, "state": "complete", "evidence_failures": 0,
 "spec_errors": 0, "result_errors": 0}
```

`finalize` also writes `tolerance_sensitivity.json`,
`cross_method_comparison.json`, `convergence.json` and `replay.json`.

## Illustrative result excerpt

| method | metric | measured | claimed | tolerance | margin | verdict |
|---|---|---|---|---|---|---|
| M01 (RK4) | final_value | 0.9428256186 | 0.9428256 | relative 1e-7 | 5.08 | within_tolerance |
| M02 (Heun) | final_value | 0.9428250631 | 0.9428256 | relative 1e-7 | 0.18 | explained_deviation |
| M01 (RK4) | runtime_seconds | varies (wall clock) | 0.12 | relative 0.5 | ~0.5 | unexplained_deviation |
| M01 (RK4) | step_count | 1000 | 1000 | absolute 0 | - | within_tolerance |

Cross-method check and convergence study:

| check | value |
|---|---|
| X01 M01 vs M02 on final_value | rel. deviation 5.9e-7 vs tol 1e-4 -> within_tolerance |
| SW01 M01 (RK4) over N | observed order 4.00, expected 4, match (inverse_param) |
| SW02 M02 (Heun) over N | observed order 2.00, expected 2, match (inverse_param) |

Tolerance sensitivity (grid factor at which the comparison would pass):

| comparison | sensitivity | first passing factor |
|---|---|---|
| M01 final_value | marginal | 0.5 |
| M02 final_value | out_of_tolerance | 10.0 |
| M01/M02 runtime_seconds | out_of_tolerance | 2.0 |

The runtime deviation is deliberately left unexplained -- there is no sourced
attribution for a wall-clock difference on unknown hardware, so the Skill does
not invent one. See `examples/synthetic-numerics/EXAMPLE.md`.
