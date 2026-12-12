# Case-shape matrix

`tests/case_shape_matrix.py` builds every shape the fixed cases may take in a
temporary directory and checks the declared handling. It runs offline, writes
nothing inside the package, and is also executed by `tests/validate_package.py`.

| # | shape | expected handling |
|---|---|---|
| 01 | missing parameter value | parameter unresolved, `parameter_unresolved` refusal, `partial` |
| 02 | paper value contradicts a code default | both kept, `conflict_with` set, counted unresolved |
| 03 | reported unit differs from the run unit, conversion shown | converted value used, `reported_value`/`conversion` reported |
| 04 | unit change with no conversion note | `validate_spec` warning (a hidden unit error is not silent) |
| 05 | claimed value is zero with a relative tolerance | falls back to the absolute deviation, still graded |
| 06 | `absolute_or_relative` tolerance | passes when either deviation is inside |
| 07 | candidate raises | `error` run status, `not_run` verdict, refusal, no crash |
| 08 | candidate module missing | `missing_module`, `refused` state |
| 09 | candidate exceeds its timeout | `timeout`, `not_run` verdict |
| 10 | two valid implementations | both run, cross-check inside tolerance, justifications kept |
| 11 | implementations disagree beyond the cross tolerance | `cross_method_disagreement` refusal |
| 12 | materials with no runnable code | `refused`, no fabricated run |
| 13 | observed order contradicts the declared order | `convergence_order_mismatch` refusal |
| 14 | one-point sweep | no order reported; "fewer than two usable points" reason |
| 15 | sweep longer than `max_sweep_points` | truncated and flagged, never silent |
| 16 | no `output_contract` | documented default shape, including the new sections |
| 17 | strict contract with an unmappable required field | null + `_unmapped_required`, `partial` |
| 18 | malformed `case.json` | `inspect`/`finalize` exit 2, partial artefact kept |
| 19 | binary/PDF material | `locator_only`, never a false exact match |
| 20 | sweeps included, re-finalize | byte-identical `result.json`; `validate` passes |

Run it:

```bash
python3 tests/case_shape_matrix.py          # human-readable
python3 tests/case_shape_matrix.py --json   # machine-readable
```

The matrix is deliberately separate from `tests/run_tests.py`: the behaviour
suite checks the comparison and evidence *logic*, the matrix checks that no case
*shape* wedges the pipeline or is handled dishonestly.
