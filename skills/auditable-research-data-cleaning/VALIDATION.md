# Validation

This records what is mechanically verified for this package and what remains
unverified. It is honest about the boundary: the Skill is validated against its
own synthetic fixture and its invariants, **not** against the organiser's hidden
cases (the platform runs and grades those).

## Automated checks

| Check | Command | Result |
|---|---|---|
| Behaviour suite | `python3 tests/run_tests.py` | 61 / 61 pass — see `evidence/tests.stdout.txt` |
| Resource guard | `python3 tests/resource_guard.py` | 10 files / 25 000 rows: 65.6 MB peak RSS, 2.28 s wall (< 200 MB / 30 s) |
| Case-shape matrix | `python3 tests/case_shape_matrix.py` | 22 / 22 shapes pass |
| Package validator | `python3 tests/validate_package.py` | limits, UTF-8, no `.jsonl`/`.ndjson`/`.sha256`, no symlinks, frontmatter, compile, secrets — see `evidence/validate_package.json` |
| End-to-end example | `clean.py prepare/finalize/validate` on `examples/synthetic-cleaning` | `status = partial` (ambiguous date), `validate = pass` |
| Determinism | `finalize` twice | byte-identical `result.json` |
| Privacy | validator secret patterns + manual review | clean |

## What the checks cover

- **Typed coercion**: numbers, true zero, missing markers, `ND`, `<LOD`, `>UL`,
  declared sentinels, scientific notation, comma decimals, `value ± uncertainty`,
  text columns keeping `not detected`, ISO and ambiguous dates.
- **Encoding faults**: UTF-8/UTF-16 BOM, mojibake round-trip (and refusal when
  not provable), delimiter sniffing, unbalanced quotes, Unicode spaces/controls.
- **Units**: `µg/mL → mg/L`, `µg/L → mg/L`, case-rule precedence, affine
  temperature, dimension mismatch and unknown-unit refusal.
- **Policy**: negated imputation ("do not impute") does not trigger a refusal;
  an explicit imputation request does; cap/exclude directives fire; a
  conditional mention ("unless … says cap or exclude") does not.
- **Contract**: json-schema, fields-dict/list, flat, prose and fallback forms;
  an unmappable required field forces `partial`.
- **Boundaries**: empty input fails closed; malformed `case.json` fails closed;
  no dictionary raises `DICTIONARY_ABSENT`; all-null column reported; a
  5 000-row table completes.

## Resource envelope (recorded run)

```
files=10  rows_in=25000  rows_out=25000
seconds=1.94  wall_seconds=2.28  peak_rss_mb=65.6
limits: peak < 200 MB, wall < 30 s   → ok
```

## Not verified here (honest limits)

- The organiser's three fixed cases are not available locally; their field
  names, dictionary layout and workorder wording may differ. The discovery layer
  is synonym-based and pointer-recording precisely because of this, but a case
  shape outside the documented forms will degrade to `partial` with an explicit
  `UNMAPPED_REQUIRED_FIELD` rather than a wrong answer.
- Unit coverage is a curated SI table plus case-declared rules; an exotic unit
  with no rule is refused, not converted.
- The behaviour suite uses synthetic data; it does not prove correctness on any
  real study's numbers, only that the rules are applied consistently.
- No official score is claimed. Model/source/case versions, runtime and native
  traces are recorded by the platform.
