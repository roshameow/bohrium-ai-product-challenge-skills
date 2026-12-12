# Failure policy

| Condition | Handling |
|---|---|
| `case.json` missing | run continues with an empty case; contract defaults to the documented shape |
| `case.json` malformed | fail closed with a message, no traceback, partial result kept |
| empty corpus | honest empty result; `partial`/`failed` status; no trend claim |
| no dated records | descriptive trend only; `undated` list; no trend claim |
| some records undated | excluded from the distribution, counted and reported; `partial` reason |
| single-year spike | reported as fluctuation; never a trend |
| one-year corpus | `trend_supported: false`; descriptive snapshot; `TREND_NOT_SUPPORTED` refusal |
| two adjacent years | below `min_years_for_trend`; `TREND_NOT_SUPPORTED` refusal |
| ambiguous/fuzzy date field | declared basis used; field listed in `uncertainty.ambiguous_dates`; `AMBIGUOUS_DATES` refusal |
| duplicate-looking records | retained (one row per supplied source), grouped in `uncertainty.duplicate_records`; `DUPLICATE_RECORDS` refusal |
| no defensible gap | `no_defensible_gap: true` + `NO_DEFENSIBLE_GAP` refusal; run stays `complete` |
| authored gap fails gates | `rejected_or_incomplete` + `REJECTED_GAP_CLAIMS`; `partial` |
| sparse year | `sparse: true`; no acceleration claim |
| basis changes conclusion | `basis_changes_conclusion: true`; conclusion stated per basis |
| ambiguous topic label | keep labels separate; surface `merge_candidates`; merge only with an evidenced `topic_aliases` entry |
| merge/alias without evidence | `rejected_or_incomplete_relations` / `rejected_or_incomplete_aliases`; `partial` |
| conflicting evidence | `unresolved_conflict` gap; both sides kept |
| corpus explosion | `policy` caps phases and per-topic representatives; process in batches |
| missing permission / unreadable source | record kept with `access`; evidence `locator_only`; `partial` |
| binary material | excerpt not machine-verified; locator retained; honest verdict |
| path escapes input | rejected as invalid |
| fabricated excerpt | hard validation failure; run stays partial |
| required contract field unmappable | null + `_unmapped_required`; `partial` |
| repeated run | deterministic; identical input yields identical artifacts |
