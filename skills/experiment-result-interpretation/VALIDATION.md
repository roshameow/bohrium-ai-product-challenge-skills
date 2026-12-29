# Validation

Three independent gates, all runnable locally in under a minute:

```bash
python3 -B tests/run_tests.py              # behaviour suite (unit + end-to-end)
python3 -B tests/case_shape_matrix.py      # adversarial input matrix
python3 -B tests/validate_package.py       # package audit + manifest freshness
python3 scripts/interpret.py precheck      # <1 s package + live-run check
```

## What the behaviour suite covers

| area | checks |
|---|---|
| readers | `#` banner counting and header offset, BOM, semicolon/pipe/space delimiters, quoted commas and escaped quotes, US thousands vs European decimals (`1.234,5` vs `1,234.5`), ambiguous `3,1` left unparsed, unicode minus, xlsx shared/inline strings with sheet order and comment rows, MATLAB level-5 compressed and uncompressed with column-major semantics, JSON records, binary refusal with a reason |
| statistics | median/quantile/MAD/robust-sigma/OLS against hand-checked values, zero dispersion, significant-figure rounding and scientific notation below 1e-4 |
| roles | axis by name, level axis not treated as a sweep, 1..n counter dropped, grouping vs identity keys, comparability guard, entity column, series split |
| curve features | knee of a bilinear sweep, plateau yes/no, repeated maximum vs confirmed clipping, peak-then-decline, axis reversals counted on x (a falling tail is not a reversal) |
| rules | each of R01-R16 fires on its constructed case and **does not** fire on clean data; R13 counts replicates per cell (two estimators are not two replicates); R12 refuses an identity level dimension; R09 yields one finding per object with corroborating features; row pointers are 1-based |
| causes | deterministic ranking, context requirements (computational vs physical), missing-requirement penalty, saturation contradiction, falsifiable measurement present for every candidate |
| steps | every step has a target pointer, an accept criterion and a time estimate; skipped templates are recorded |
| contract | four contract shapes (schema-like, list, rubric objects, free text incl. Chinese names), unmapped required field -> `null` + `partial` + reason, type coercion |
| end-to-end | curve / metrics / workbook / MATLAB fixtures plus 17 adversarial edge cases, determinism (byte-identical reruns), validate rejecting a stripped result with an attributed `failing_check` |
| publication | every enforced threshold appears in `references/thresholds.md` with the same value |

## Validation of a produced result

```bash
python3 scripts/interpret.py validate --input /input --work /app/work \
  --output /app/output --check-determinism
```

It returns `{"valid": true/false, "problems": [...], "grader_faults": [...],
"determinism": {...}}`. Each problem carries `failing_check`, `field`,
`offending_value`, `reason` and `status` so a rejection is attributable rather than
a bare "invalid".

Checks performed:

1. `result.json` exists and carries every declared section.
2. Every anomaly has a threshold and a pointer.
3. Every cause has a discriminating measurement with a refutation outcome.
4. Every re-check step has a target pointer and an accept criterion.
5. `cannot_determine` is present and non-empty.
6. Every threshold in `references/thresholds.md` equals the enforced value in
   `config/thresholds.json`; a mismatch is reported as `grader_fault`
   (`published_threshold_matches_config`) because it is the package's fault, not
   the input's.
7. With `--check-determinism`, a second run must produce byte-identical
   `result.json`, `interpretation_log.json` and `REPORT.md`.

## Evidence of the current build

See `evidence/` in the submission directory (not part of the Skill resources):
suite output, case-shape matrix output, determinism hashes, resource-guard
measurements at ~3x the example size, the example run, and the same-input A/B
comparison against a no-Skill baseline (labelled illustrative).

## Known limits of the validation

* The suite proves the engine is deterministic and that every published promise is
  mechanically checked; it does not prove the physics of any particular case.
* Fixtures are synthetic and generated in a temp directory, so no real case data
  and no binary blob are shipped.
* The adversarial matrix checks that every shape yields a usable result; it cannot
  enumerate every malformed file a real instrument exports.

Additional local source checks: CSV with a missing reading, comment and blank line located the same load spike at row 37 in both response orders. Sparse workbook header/data were at rows 3/4/7. Six clock probes cover independent starts, interleaving, a true reversal, equal times, missing lines and absent keys. These are deterministic software checks, not a model comparison.
