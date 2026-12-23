# failure-policy.md — status machine, findings and exceptions

## Principle

There is **no blocking gate and no refusal path**. Every script exits 0. Problems are data:
`findings[]` with `{rule_id, category, severity, field, offending_value, limit, message}`,
`uncertainty[]` with `{id, field, reason, basis}`, and a `status` with `status_reason`.
Missing values stay `null`; nothing is zero-filled, reverse-inferred or guessed as fact.

## Status derivation (measured, not asserted)

| status | condition (evaluated in `eq_pipeline.cmd_finalize`) |
|---|---|
| `unable_to_judge` | no readable input files; OR no formula representation and no explicit metric at all (and the case did not explicitly declare a missing branch) |
| `insufficient_evidence` | case explicitly declares no formula representation; OR no formula representation and no recomputable data (only explicit reported values/conditions checked) |
| `partial` | formula work exists but: opaque/unparsed nodes; unresolved symbols; symbol attribution claims downgraded (`Y04/Y05/Y06`); derivation not provided or partial; only heuristic plain-text equations; input read/parse errors; required `output_contract` field unmappable |
| `answered` | formula work exists and all of the above are clean |

`status_reason` lists every measured reason; when there are none it says all declared deliverables
were parsed, attributed and checked without unresolved items.

## Exception handling table

| situation | behaviour | rule |
|---|---|---|
| unreadable/oversized input file | recorded in `capabilities.input_errors`, skipped; run continues | `P01` / input error entry |
| malformed XML | parse error entry + finding; other files still processed | `P01` |
| malformed `case.json` | finding; case treated as empty (no contract) | `P01` + `H04` |
| LaTeX parse exception | opaque `unknown` node with raw snippet; equation still reported | `P01` |
| unknown LaTeX command | opaque node preserved; parse continues | `P03` |
| unbalanced delimiters | finding; parser recovers best-effort | `P02` |
| plain-text division/script ambiguity | finding with offending substring; conservative parse | `P05`/`P06` |
| multi-character identifier | finding (product vs name ambiguity) | `P07` |
| too many equations / AST nodes / findings | truncated to declared limit + finding | `P09` / `S02` |
| symbol without definition | `basis=unresolved`, fields null, uncertainty entry | `Y01` |
| missing unit / range | null + low-severity finding / uncertainty | `Y02` / `Y03` |
| claimed original definition without locator | downgraded to context_inference | `Y04` |
| locator quote not found verbatim | downgraded to context_inference (or unresolved) | `Y05` |
| context inference without rule | downgraded to common_sense_supplement | `Y06` |
| common-sense supplement without note | finding; basis kept labelled | `Y07` |
| declared unit/dimension conflict | finding; both recorded | `Y08` |
| unit unparsable / affine unit | finding or skipped with reason | `Y02` / `A05` |
| dimension unknown for a symbol | `skipped` + `D05`, not a false failure | `D05` |
| transcendental function with dimensioned argument | `fail` | `D04` |
| exponent not dimensionless | `fail` | `D03` |
| additive/equality/relational dimension mismatch | `fail` | `D01`/`D02`/`D06` |
| law/definitional equation under free symbols | `skipped` with reason (not `fail`) | — |
| constant arithmetic contradiction | `fail` | `A01` |
| too few defined sample points | `skipped` + finding | `A02` |
| numeric substitution mismatch | `fail` + finding | `A03` |
| substitutions missing / partial | `skipped`, lhs/rhs null + finding | `A04` |
| value unit incompatible | `skipped` + finding | `A05` |
| derivation step missing operation/basis | step `fail`, basis unresolved | `R01` |
| claimed transform not equivalent | step `fail` | `R02` |
| claimed original_text quote not found | step `fail` | `R03` |
| no derivation plan | `derivation.status=not_provided` + finding; structural explanation still emitted | `R04` |
| declared dependency does not resolve | step keeps `depends_on`, `depends_on_resolved` only the resolved ones, finding for the rest | `R05` |
| explicit metric condition fails | `fail` + finding | `M01` |
| condition without numeric value | `skipped` + finding + uncertainty | `M02` |
| no formula representation | finding + uncertainty (status per above) | `H01` |
| no recomputable raw data | finding + uncertainty | `H02` |
| required contract field unmappable | `null` + finding + uncertainty + `status=partial` | `H03` |
| no output_contract declared | `contract={case_id}`, info finding | `H04` |
| no usable input | finding + `status=unable_to_judge` | `H05` |
| unsupported binary/file format | inventoried, not parsed deterministically (documented limitation) | `H06` |

## Budgets and resource limits

All limits are in `resources/equation-policy.json`:
`limits.*` (AST nodes, equations, symbols, derivation steps, findings, uncertainty, input scan),
`precheck.*` (package file count/bytes, per-file bytes, forbidden suffixes, precheck budget ms),
`resource_guard.*` (example multiplier, measured range, wall/peak budgets).
