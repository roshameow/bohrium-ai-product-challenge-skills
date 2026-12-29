# Local reproduction

From this package root, with Python 3.10+ and no network:

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 selftest.py
python3 tests/run_tests.py
python3 scripts/self_test.py
python3 scripts/precheck.py
python3 scripts/resource_guard.py
python3 tests/validate_package.py .
out=$(mktemp -d)
python3 scripts/slr.py finalize --input examples/synthetic-review --out-dir "$out" --run-at 2026-12-29
python3 scripts/slr.py validate --input examples/synthetic-review --result "$out/result.json" --strict
```

Read the reported verdicts as well as the exit status. In the local run, 43 regression tests and 28 case shapes passed. Two runs using the same inputs and date produced byte-identical `result.json`. In `substantive_result.json`, compare the five IDs in `included_records` with `prisma.included` and the inclusion decisions in `screening_log.json`. Identification and inclusion are not interchangeable.

`selftest.py` checks that two DOI-bearing reports cannot be collapsed via an ambiguous third title/year match, regardless of input order. It also checks that a file with two possible owners stays unlinked, and a secondary result about runtime is not treated as the direction of the error metric. Inspect ambiguous reports and possible shared underlying studies before synthesis. A confidence level or isolated confidence limit is not treated as a stand-alone effect size.

These are synthetic regression checks, not estimates of hidden-case performance or evidence of an agent comparison. The review is restricted to provided material, not an independent literature search.