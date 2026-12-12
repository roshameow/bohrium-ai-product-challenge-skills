# Minimal example (illustrative, not a formal case result)

This shows the interface end to end on the bundled synthetic case. The input is
`examples/synthetic-numerics/`; the numbers below are the values this Skill
actually produced for that example and are shown only to explain the interface.
They are **not** an official case result and must not be presented as one.

## 1. Inspect

```bash
python3 scripts/numerics.py inspect --input examples/synthetic-numerics --out /tmp/inspect.json
```

```json
{"status": "inspected", "materials": 5,
 "contract_fields": ["case_id", "status", "summary", "methods", "parameters",
                     "comparisons", "tolerances", "deviations", "environment",
                     "materials", "refusals", "evidence", "uncertainty"],
 "python_modules": 2, "case_state": {"present": true, "error": null}}
```

## 2. Prepare and author

```bash
python3 scripts/numerics.py prepare --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
cp examples/synthetic-numerics/spec.json /tmp/work/spec.json
```

`prepare` scaffolds `spec.json`; here we copy the authored example spec.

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
{"status": "finalized", "state": "partial", "methods": 2, "comparisons": 6,
 "explained": 1, "unexplained": 2, "evidence_failures": 0}
{"valid": true, "state": "partial", "evidence_failures": 0,
 "spec_errors": 0, "result_errors": 0}
```

## Illustrative result excerpt

| method | metric | measured | claimed | tolerance | verdict |
|---|---|---|---|---|---|
| M01 (RK4) | final_value | 0.9428256186 | 0.9428256 | relative 1e-7 | within_tolerance |
| M02 (Heun) | final_value | 0.9428250631 | 0.9428256 | relative 1e-7 | explained_deviation |
| M01 (RK4) | runtime_seconds | 0.0002 | 0.12 | relative 0.5 | unexplained_deviation |
| M01 (RK4) | step_count | 1000 | 1000 | absolute 0 | within_tolerance |

The runtime deviation is deliberately left unexplained -- there is no sourced
attribution for a wall-clock difference on unknown hardware, so the Skill does
not invent one. See `examples/synthetic-numerics/EXAMPLE.md`.
