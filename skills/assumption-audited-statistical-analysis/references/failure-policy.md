# Failure policy

The engine is written so that a failure is reported, never hidden.

## Data failures

- missing file, malformed JSON, empty table, unsupported extension, SQLite errors
  → `dataset.status` is `data_missing` or `load_failed` with the exception text;
  the run never crashes: it still writes a `result.json` whose status is
  `refused` with the reason recorded.
- a declared column absent from the table → refusal reason listing the column.

## Statistical failures

- zero variance, constant outcome, all-zero differences, perfect correlation:
  the specific statistic returns a `status` and the comparison either falls to a
  non-parametric candidate or is marked `refused` on that comparison (the run is
  not voided; the refusal is in `status.disclosures`).
- an inversion that does not bracket (e.g. a non-central interval) returns null
  bounds and a calibre note rather than a wrong number.

## Engineering failures

- `tests/run_tests.py`, `tests/case_shape_matrix.py` and
  `tests/validate_package.py` are the self-check. `self_test: PASS`,
  `case_shape_matrix: PASS` and `package_valid: PASS` are the gate.
- `stats.py analyze` does not need a valid `spec.json` to write a result: a
  missing or malformed spec is replaced by a scaffold from the real input files
  and recorded in `analysis_log.json`, and `validate` reports problems in
  `validation.json` while always exiting 0.
- The package audit also fails on a stale `MANIFEST.txt`.

## What the engine never does

- It never reports a p value without an effect size and interval.
- It never writes "significant" from a raw p value without the family correction.
- It never deletes a row silently.
- It never invents a unit, a value, a cause, or a contract field.
