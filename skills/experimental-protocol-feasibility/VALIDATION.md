# Validation Record

Date: 2026-12-09; full-flow example added 2026-12-13. Package version 1.1.0.

Scope: local package validation only. No organizer fixed-case inputs were available, so this record does not claim formal benchmark performance.

## Commands executed

```bash
python3 -m py_compile scripts/finite_domain_solver.py scripts/validate_result.py

python3 scripts/finite_domain_solver.py \
  --model examples/synthetic-domain-model.json \
  --output examples/synthetic-domain-result.json

python3 scripts/validate_result.py \
  --result examples/synthetic-result.json \
  --case examples/synthetic-case.json

# complete declared flow: three versioned plans, case rubrics, required validation
python3 scripts/finite_domain_solver.py \
  --model examples/versioned-domain-model.json \
  --output examples/versioned-domain-result.json

python3 scripts/validate_result.py \
  --result examples/versioned-result-synthetic.json \
  --case examples/versioned-case-synthetic.json
```

## Observed results

- Python compilation: passed.
- Finite-domain enumeration (synthetic): 4 combinations evaluated; 3 hard-feasible; 0 evaluation errors.
- Result validation (synthetic): `valid: true`; 0 errors; 0 warnings.
- Finite-domain enumeration (versioned flow): 6 combinations evaluated; 3 hard-feasible; 0 evaluation errors. The pilot run is charged to wells, cost, slots, and deadline, so a four-replicate reading leaves the budget while a three-replicate reading stays inside it.
- Result validation (versioned flow): `valid: true`; 0 errors; 0 warnings, using the unmodified `scripts/validate_result.py`.
- Both solver commands reproduce their committed example traces byte for byte on repeat runs.
- JSON parse check: every `.json` file in this package parsed as UTF-8 JSON.
- Edge arithmetic check: Decimal input, `ceil`, strict inequality, `abs`, and no-feasible-set behavior executed as expected (2 combinations, 0 hard-feasible).
- Package legality: text files only, no symlinks; file count and byte size are below the challenge limits.

## What the examples do and do not prove

The `examples/versioned-*` files demonstrate the declared interface and the complete review flow: source-role separation, three version-isolated plan assessments, exact arithmetic with margins, hard-gate decisions, ordered protocol steps, and confirmation items. They are fictional. They do not prove any real booking, price, approval, laboratory availability, or future experimental response, and they are not organizer answers.

## What remains platform-dependent

- exact fixed-case file layout and custom output-contract semantics;
- rendering verification for source PDFs/tables;
- preservation of each fixed case's own 16 public rubrics and hard thresholds;
- three-plan comparisons and their required validation records;
- baseline-versus-Skill quality/efficiency measurements;
- actual DeepSeek Harness behavior and runtime budget.

These items must be measured by the official platform and are not represented as completed here.
