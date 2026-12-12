# Failure policy

| Condition | Handling |
|---|---|
| `case.json` missing | run continues with an empty case; contract defaults to the documented shape |
| `case.json` malformed | fail closed with a message, no traceback, partial result kept |
| empty corpus | honest empty result; `partial`/`failed` status; no trend claim |
| no dated records | descriptive trend only; `undated` list; no trend claim |
| some records undated | excluded from the distribution, counted and reported; `partial` reason |
| single-year spike | reported as fluctuation; never a trend |
| sparse year | `sparse: true`; no acceleration claim |
| basis changes conclusion | `basis_changes_conclusion: true`; conclusion stated per basis |
| ambiguous topic label | keep labels separate; require merge evidence; else rejected |
| merge without evidence | `rejected_or_incomplete_relations` |
| conflicting evidence | `unresolved_conflict` gap; both sides kept |
| corpus explosion | `policy` caps phases and per-topic representatives; process in batches |
| missing permission / unreadable source | record kept with `access`; evidence `locator_only`; `partial` |
| binary material | excerpt not machine-verified; locator retained; honest verdict |
| path escapes input | rejected as invalid |
| fabricated excerpt | hard validation failure; run stays partial |
| required contract field unmappable | null + `_unmapped_required`; `partial` |
| repeated run | deterministic; identical input yields identical artifacts |
