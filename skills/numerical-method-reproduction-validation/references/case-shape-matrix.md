# Case-shape matrix

`tests/case_shape_matrix.py` builds every shape the fixed cases may take in a
temporary directory and checks the declared handling. It runs offline, writes
nothing inside the package, and is also executed by `tests/validate_package.py`.

| # | shape | expected handling |
|---|---|---|
| 01 | missing parameter value | parameter unresolved, `parameter_unresolved` refusal, recorded gap |
| 02 | paper value contradicts a code default | both kept, `conflict_with` set, counted unresolved |
| 03 | reported unit differs from the run unit, conversion shown | converted value used, `reported_value`/`conversion` reported |
| 04 | unit change with no conversion note | `validate_spec` warning (a hidden unit error is not silent) |
| 05 | claimed value is zero with a relative tolerance | falls back to the absolute deviation, still graded |
| 06 | `absolute_or_relative` tolerance | passes when either deviation is inside |
| 07 | candidate raises | `error` run status, `not_run` verdict, refusal, no crash |
| 08 | candidate module missing | `missing_module`, `refused` state (nothing ran, no comparison) |
| 09 | candidate exceeds its timeout | `timeout`, `not_run` verdict |
| 10 | two valid implementations | both run, cross-check inside tolerance, justifications kept |
| 11 | implementations disagree beyond the cross tolerance | `cross_method_disagreement` refusal |
| 12 | materials with no runnable code | `refused`, no fabricated run |
| 13 | observed order contradicts the declared order | `convergence_order_mismatch` refusal |
| 14 | one-point sweep | no order reported; "fewer than two usable points" reason |
| 15 | sweep longer than `max_sweep_points` | truncated and flagged, never silent |
| 16 | no `output_contract` | documented default shape, including the new sections |
| 17 | strict contract with an unmappable required field | null + `_unmapped_required`, recorded gap, status unchanged |
| 18 | malformed `case.json` | `inspect`/`finalize` exit 2, partial artefact kept |
| 19 | binary/PDF material | `locator_only`, never a false exact match |
| 20 | sweeps included, re-finalize | byte-identical `result.json`; `validate` passes |
| 21 | a candidate whose error *grows* with the swept parameter | `order_match: false`, `convergence_order_mismatch` refusal (divergence, not order-p) |
| 22 | every sweep point matches the reference exactly | `order_match: null`; no mismatch refusal (no order observable) |
| 23 | contract is `{"fields": [names...]}` | declared fields emitted, no null placeholder |
| 24 | contract is a required-only JSON Schema | fields synthesised from `required`, no default-shape fallback |
| 25 | contract is a real JSON Schema behind `$ref`/`$defs` | unwrapped; `$ref`/`$defs` never emitted as keys |
| 26 | contract is a bare list of field names | each named field emitted |
| 27 | an attribution names only the metric (no `method_id`) | it explains the deviation instead of being an orphan |
| 28 | an over-size (>8 MB) material | `locator_only`, retained, not a crash or false match |
| 29 | a zero-byte material | inventoried; cannot satisfy an excerpt |
| 30 | a malformed JSON material | degrades to text; parsed as text, never as JSON |
| 31 | a metric unit change without a conversion note | `validate_spec` warning |
| 32 | the default shape (no contract) | carries an ordered `change_records` log, declared entries first |

Run it:

```bash
python3 tests/case_shape_matrix.py          # human-readable
python3 tests/case_shape_matrix.py --json   # machine-readable
```

The matrix is deliberately separate from `tests/run_tests.py`: the behaviour
suite checks the comparison and evidence *logic*, the matrix checks that no case
*shape* wedges the pipeline or is handled dishonestly. Attempt 3 adds shapes
21-32: non-convergent and exactly-converged sweeps, four more contract shapes,
metric-wide attribution, over-size/zero-byte/malformed materials, a metric unit
mismatch and the change-record log.
