# Validation

This records what is mechanically verified for this package and what remains
unverified. It is honest about the boundary: the Skill is validated against its
own synthetic fixture and its invariants, **not** against the organiser's hidden
cases (the platform runs and grades those).

This build is the **pruned** variant: the cleaning computation is identical to
the audited baseline; the status/gate logic was reduced. See
`references/failure-policy.md` §Status semantics and the attempt-level
`PI_REVIEW_PRUNE.md` for the exact list of removed gates.

## Automated checks

| Check | Command | Result |
|---|---|---|
| Behaviour suite | `python3 tests/run_tests.py` | 81 / 81 pass — see `evidence/tests.stdout.txt` |
| Resource guard | `python3 tests/resource_guard.py` | 10 files / 25 000 rows: ≈66 MB peak RSS, ≈2.3 s wall (< 200 MB / 30 s) |
| Case-shape matrix | `python3 tests/case_shape_matrix.py` | 22 / 22 shapes pass — see `evidence/case-shape-matrix.json` |
| Package validator | `python3 tests/validate_package.py` | limits, UTF-8, no `.jsonl`/`.ndjson`/`.sha256`, no symlinks, frontmatter, compile, secrets, MANIFEST hashes — see `evidence/package-audit.json` |
| End-to-end example | `clean.py prepare/finalize/validate` on `examples/synthetic-cleaning` | `status = complete` with 1 disclosure, `validate = pass` |
| Determinism | `finalize` twice | byte-identical `result.json` |
| Privacy | validator secret patterns + manual review | clean |

## What the checks cover

- **Typed coercion**: numbers, true zero, missing markers, `ND`, `<LOD`, `>UL`,
  declared sentinels, scientific notation, comma decimals, `value ± uncertainty`,
  text columns keeping `not detected`, ISO and ambiguous dates.
- **Encoding faults**: UTF-8/UTF-16 BOM, mojibake round-trip (and refusal when
  not provable), delimiter sniffing, unbalanced quotes, Unicode spaces/controls.
- **Units**: `µg/mL → mg/L`, `µg/L → mg/L`, case-rule precedence, affine
  temperature, dimension mismatch and unknown-unit disclosure.
- **Policy**: negated imputation ("do not impute") does not trigger the
  directive; an explicit imputation request applies `mark_only`, records
  `IMPUTATION_NOT_PERFORMED` and still ships the complete contract; cap/exclude
  directives fire; a conditional mention ("unless … says cap or exclude") does
  not.
- **Contract**: json-schema, array-schema, fields-dict/list, flat, prose and
  fallback forms; `cleaning_log` is resolved before the broad `clean*` pattern;
  exactly the declared keys are emitted; an unroutable `string`/`object`/`array`
  field is filled best-effort; a structured payload under a declared `string`
  key is serialised losslessly; only an underivable `number` stays `null` and
  yields `partial`.
- **Status coherence**: `result.json.status`, the issue kinds and
  `evidence/inventory.json.status` always agree.
- **Downstream-readiness artefacts**: the four sidecars are always written;
  declared `statistical_assumptions`/`figure_plan`/`database_schema`/
  `code_record` fields carry the real payload (no `BEST_EFFORT_FIELD`); a
  censored numeric field lists `mean`/`sd` as unsupported; the figure plan covers
  every column; the DDL is deterministic; an `array`-typed declaration receives
  a list shape.
- **Boundaries**: empty input declares its limit; malformed `case.json` is
  readable-parts-only; no dictionary raises `DICTIONARY_ABSENT`; all-null column
  reported; a 5 000-row table completes.

## Resource envelope (recorded run)

```
files=10  rows_in=25000  rows_out=25000
seconds=2.16  wall_seconds=2.25  peak_rss_mb=65.7
limits: peak < 200 MB, wall < 30 s   → ok
```

## Not verified here (honest limits)

- The organiser's three fixed cases are not available locally; their field
  names, dictionary layout and workorder wording may differ. The discovery layer
  is synonym-based and pointer-recording precisely because of this.
- Unit coverage is a curated SI table plus case-declared rules; an exotic unit
  with no rule is preserved unconverted (flagged), not guessed.
- The behaviour suite uses synthetic data; it does not prove correctness on any
  real study's numbers, only that the rules are applied consistently.
- No official score is claimed. Model/source/case versions, runtime and native
  traces are recorded by the platform.
