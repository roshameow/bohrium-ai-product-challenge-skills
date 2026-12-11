# Validation Record

Date: 2026-12-11

Scope: exact candidate package local validation. No organizer fixed-case inputs were available, so this record does not claim formal benchmark performance or hidden-case correctness.

## Commands executed

```bash
python3 -m py_compile \
  scripts/finite_domain_solver.py \
  scripts/validate_result.py \
  tests/test_validator.py

python3 scripts/finite_domain_solver.py \
  --model examples/synthetic-domain-model.json \
  --output /tmp/pi-feasibility-v3-domain-result.json

diff -u \
  examples/synthetic-domain-result.json \
  /tmp/pi-feasibility-v3-domain-result.json

python3 scripts/validate_result.py \
  --result examples/synthetic-result.json \
  --case examples/synthetic-case.json

python3 -m unittest discover -s tests -p 'test_*.py'
```

## Observed results

- Python compilation: passed.
- Finite-domain enumeration: 4 combinations evaluated; 3 hard-feasible; generated output byte-equivalent to the checked-in demonstration.
- Result validation: `valid: true`; 0 errors; 0 warnings.
- Adversarial validator suite: 5/5 passed.
- The suite verifies rejection of unresolved safety/expert gates labeled feasible, cyclic dependencies, unsupported ready recovery, and quantitative gates without exact margin.
- JSON parse check: every `.json` file parsed as UTF-8 JSON.
- Package legality: UTF-8 text/source files only; no symlinks or bytecode retained; below the challenge's 50-file, 500KB-per-file, and 2MB-total limits.

## Evaluator-visible focus of this candidate

The candidate preserves the scored 82-point baseline and adds focused review semantics for:

- dependency-ordered approval, training, procurement, booking, validation, execution, QC, and external handoff;
- critical-path and interval-capacity reasoning rather than duration summation;
- exact quantitative gates with operators, unrounded values, and signed margins;
- explicit expert-confirmation gates with role, artifact, due point, and negative/unresolved consequence;
- evidence-backed recovery paths that preserve the estimand and recompute affected resource, schedule, cost, sample, safety, and validation gates.

## Platform-dependent limits

- exact fixed-case file layout and custom output-contract semantics;
- rendering verification for source PDFs/tables;
- preservation of each fixed case's own 16 public rubrics and hard thresholds in an actual run;
- three-plan dependency/calendar/resource calculations on organizer data;
- baseline-versus-Skill quality/efficiency measurements;
- actual DeepSeek Harness behavior and runtime budget.

These items must be measured by the official platform and are not represented as completed here.
