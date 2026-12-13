# Case-shape matrix (attempt 3)

Every case below is **explicitly synthetic**. The matrix proves the engine
returns the exact declared contract with an honest status across plausible
organizer case shapes. It is executed by `tests/case_shape_matrix.py`, which is
also folded into `tests/run_tests.py`. Rows 30–45 were added in attempt 3 to
cover the additive completeness deliverables (coverage tables, trend
statistics, screening protocol, representative justification / cap disclosure,
change records) and additional corpus shapes (all-undated, 150 records,
bounded-proposal gap, contracts that declare the new fields).

Reproduce:

```bash
python3 tests/case_shape_matrix.py -v          # 45 cases
python3 tests/run_tests.py                     # 104 checks: unit + e2e + matrix
```

## Covered shapes

| # | Case id | Shape exercised | Expected honest behaviour |
|---|---|---|---|
| 1 | `flat-contract-tiny` | flat contract mapping; 3 records | exactly the declared keys; exact `case_id` |
| 2 | `nested-contract-large` | JSON-schema contract with nested required; 120 records over 10 years | exact keys; all 120 counted; no crash, no evidence failure |
| 3 | `array-contract` | top-level `{"type":"array","items":{...}}` contract; 5 records | item properties become the declared fields |
| 4 | `rubric-prose-contract` | prose rubric list (no field names); 5 records | documented default shape + `_contract_form: checklist_prose` |
| 5 | `field-list-contract` | `{"fields":[...]}` name list; 4 records | exactly those fields |
| 6 | `checklist-dict-contract` | checklist of `{field,type}`; 4 records | those fields, types coerced |
| 7 | `contract-nested-location` | contract under `task.output_schema`; 4 records | contract located; exact keys |
| 8 | `case-id-nested` | `case_id` under `meta`; 2 records | exact `case_id` preserved, pointer recorded |
| 9 | `case-id-sample-id` | top-level `sample_id`; 1 record | accepted as the case id |
| 10 | `missing-year` | one dated, one undated record | undated excluded+retained; `UNDATED_RECORDS` refusal |
| 11 | `single-year` | all records in 2020 | `trend_supported: false`; `TREND_NOT_SUPPORTED` |
| 12 | `two-adjacent-years` | 2020+2021 only | below `min_years_for_trend`; no trend claim |
| 13 | `single-year-spike` | 2019 spike amid flat 2/year | no inflection; 2019 is a fluctuation |
| 14 | `ambiguous-dates` | `2019/2020`, `Spring 2020`, `circa 2021` | kinds disclosed; `AMBIGUOUS_DATES` refusal |
| 15 | `duplicate-records` | same title/year twice | retained (3 analyzed); `DUPLICATE_RECORDS` refusal |
| 16 | `cjk-titles-topics` | Chinese titles and topics | topics preserved end to end |
| 17 | `topic-merge-with-evidence` | `固体电解质` alias to `solid electrolyte` with exact evidence | canonicalised; counts merged; `topic_merge_map` |
| 18 | `topic-merge-without-evidence` | unevidenced alias | `rejected_or_incomplete_aliases`; candidates surfaced; `partial` |
| 19 | `no-defensible-gap` | no gap claim asserted | `NO_DEFENSIBLE_GAP`; run stays `complete` |
| 20 | `citations-supplied-only` | only 2 of 3 records carry citation counts | citation leaders only from supplied counts; `citation_policy` present |
| 21 | `unmappable-nested-required` | nested required field with no substantive source | `_unmapped_required` dotted path; `partial` |
| 22 | `enum-status-contract` | status enum `["ok","incomplete","error"]` | `complete -> ok`; value is in the enum |
| 23 | `empty-corpus` | zero records | `NO_RECORDS`; `partial`; no crash |
| 24 | `evidence-pointer-into-case` | evidence JSON-pointer into `case.json` | resolves exactly; machine-verified |
| 25 | `malformed-case-json` | invalid `case.json` | degrades to empty case with an error; no traceback |
| 26 | `evidence-cache-consistent` | 40 records sharing one material path | cached reads resolve identically |
| 27 | `deliverables-not-misread` | `deliverables` list of file descriptors | not mistaken for result fields; default shape used |
| 28 | `rubric-dict-not-misread` | rubric of criterion dicts | falls back to the default shape |
| 29 | `scaffold-auto-evidence` | structured `records` inside `case.json` | scaffold records carry resolving pointer evidence |
| 30 | `coverage-table-recomputes` | 4 records, mixed access | per-year counts recompute; topic×phase matrix present |
| 31 | `coverage-table-breakdowns` | access / source-type spread | access and source-type breakdowns reported |
| 32 | `screening-protocol` | 2 records, one unreadable | strategy + criteria + per-record decisions |
| 33 | `screening-limits-disclosed` | unreadable source | retained and marked `included_with_limits` |
| 34 | `trend-statistics-interval` | 12 records over 4 years | slope SE + 95% CI present |
| 35 | `trend-count-intervals` | 12 records | one Poisson count interval per dated year |
| 36 | `trend-statistics-mapped` | contract declares `trend_statistics` | mapped to the statistics object |
| 37 | `trend-statistics-short-descriptive` | two adjacent years | descriptive-only conclusion; no trend claim |
| 38 | `citation-handling-supplied-only` | 1 of 2 records has citations | supplied-only leaders; no imputation |
| 39 | `representative-capped-out` | 20 topics, cap=1 | works beyond the cap disclosed, not dropped |
| 40 | `representative-justification` | 20 topics, cap=1 | each selected work carries a justification |
| 41 | `no-dated-records` | all records undated | `NO_DATED_RECORDS`; records retained |
| 42 | `contract-new-fields` | contract declares coverage/screening/change records | all honoured |
| 43 | `bounded-proposal-gap` | an evidenced `bounded_proposal` gap | accepted and typed |
| 44 | `large-150-records` | 150 records over 12 years | all counted; coverage table complete |
| 45 | `change-records` | run manifest | deterministic stage log, no timestamps |

## What the matrix does **not** claim

- These are synthetic mechanics tests, not real literature and not benchmark
  scores.
- A passing matrix does not establish trend quality on the official cases; it
  establishes that no plausible case shape produces a fabricated count, a
  crash, a mismatched contract or a silently hidden limitation.
