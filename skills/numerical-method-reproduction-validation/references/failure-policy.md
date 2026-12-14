# Failure policy

| Condition | Handling |
|---|---|
| `case.json` missing | run continues with an empty case; default shape |
| `case.json` malformed | engine fails closed with a message, no traceback; partial result kept |
| no candidate method found | status `refused`; reason recorded; no fabricated run |
| candidate module missing | method `not_run`; recorded as a refusal |
| candidate raises | error text + traceback tail captured in the log; metric null |
| candidate hangs | bounded by `timeout_seconds`; recorded as `timeout`, not a crash |
| metric path absent | `not_measured`; refusal recorded |
| no claimed value / no tolerance | `no_reference` / `no_tolerance_declared`; never called within tolerance |
| attribution evidence unresolved | deviation stays `unexplained`; failure recorded |
| paper environment value mismatch | `environment_mismatch` refusal |
| declared material absent | `material_missing` refusal; recorded as a completeness gap |
| binary/PDF material | evidence is `locator_only`; excerpt not machine-verified |
| evidence path escapes `/input` | rejected as invalid |
| fabricated excerpt | hard failure in `validate`; recorded as a completeness gap |
| required contract field unmappable | null + `_unmapped_required`; status unchanged |
| contract uses `$ref`/`$defs`, `fields`, required-only or a name list | the declared field names are read and emitted; never a `$ref` placeholder |
| repeated finalize | deterministic; identical inputs yield identical `result.json` |

The engine never upgrades an unresolved, unmeasured or unattributed value into a
success. Absence of evidence is reported, never invented.
