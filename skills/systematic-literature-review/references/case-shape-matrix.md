# Case-shape matrix

All cases below are **explicitly synthetic** mechanics fixtures. They prove that
the engine returns the declared contract across plausible organizer shapes, and
that a corpus limit is disclosed (boundary notice, `status.reasons`,
`protocol.deviations`, `uncertainty.limitations`) without suppressing the
deliverable. They are not organizer cases and a passing matrix is not a
benchmark score.

Executed by `tests/case_shape_matrix.py` (also invoked from `tests/run_tests.py`).
Machine-readable results: `tests/matrix-results.json`. On every shape the matrix
also asserts that eligibility criteria are versioned before screening and that
every screening decision, stage decision and criterion cell carries an attributed
`basis = {field, offending_value, limit}`.

Reproduce:

```bash
python3 tests/case_shape_matrix.py -v          # 30 shapes
python3 tests/run_tests.py                     # 51 unit/e2e tests + matrix
```

| # | shape | exercises | expected behaviour |
|---|---|---|---|
| 1 | `flat-contract-tiny` | flat `{name: type}` contract, 2 records | exactly the declared keys |
| 2 | `fields-dict-default` | documented `fields`/`required` form, 5 records | declared keys, all required non-empty |
| 3 | `nested-json-schema` | nested required object in a JSON schema | nested object assembled, no null container |
| 4 | `array-contract` | `{"type":"array","items":{...}}` | item properties become fields |
| 5 | `field-list-contract` | `{fields:[names]}` | exactly those names |
| 6 | `rubric-prose-contract` | prose rubric, no field names | default shape + `checklist_prose` form |
| 7 | `contract-under-task` | contract at `task.output_contract` | located, exact keys |
| 8 | `case-id-sample-id` | `meta.sample_id` as the case id | exact id preserved |
| 9 | `enum-status` | status enum `ok/incomplete/error` | `complete → ok`, no enum violation |
| 10 | `empty-corpus` | `records: []` | delivered empty-corpus review, `NO_RECORDS` boundary notice, no crash |
| 11 | `documents-only` | no record array, 3 source documents | one record per document, 3 included |
| 12 | `duplicate-doi` | same DOI, different title | 1 duplicate removed, 2 screened |
| 13 | `cjk-topic` | Chinese question/PICO/records | 1 included, Chinese terms preserved |
| 14 | `malformed-case-json` | invalid JSON | `NO_RECORDS` notice + parse error disclosed, artifacts written, no traceback |
| 15 | `mixed-record-types` | string and null entries in the array | all 4 retained, 2 included |
| 16 | `pdf-material` | PDF full text with a text layer | parsed, record included |
| 17 | `jsonl-corpus` | JSONL material rows | rows become records at runtime |
| 18 | `csv-corpus` | CSV material rows | rows become records at runtime |
| 19 | `declared-prose-criteria` | prose inclusion/exclusion criteria | operationalised, declared mode |
| 20 | `additional-properties-false` | strict contract | no undeclared keys |
| 21 | `no-full-text` | abstracts only | audited abstract-level run, 2 included |
| 22 | `conflicting-evidence` | opposite directions | 1 conflict record, 4 included |
| 23 | `missing-year-with-window` | undated record + declared window | pending, 1 included |
| 24 | `unmappable-required` | required field with no source | `_unmapped_required` + `_audit_advisories`, result still delivered |
| 25 | `large-corpus-120` | 120 records | all counted, no silent drops |
| 26 | `unreadable-material` | binary material | reported as a run issue, 1 included |
| 27 | `missing-case-json` | no case file | delivered empty-corpus review, `NO_RECORDS` notice, no crash |
| 28 | `single-record` | one included record | single-study bounded wording |
| 29 | `content-linked-materials` | 10 records / 9 unnamed source files | filename-number linking, 1 duplicate removed, 9 included |
| 30 | `analysis-overlay` | validated analyst overlay | custom required field filled, adjudication applied, no overlay rejections |

## What the matrix does not claim

- It does not establish review quality on the organizer's cases.
- It does not measure model or agent skill.
- It only establishes that no plausible case shape causes a fabricated count, a
  crash, a mismatched contract, a silently dropped record or an unresolved
  evidence locator.
