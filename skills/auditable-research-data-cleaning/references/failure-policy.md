# Failure policy

The Skill fails closed: a condition it cannot justify produces an explicit
issue and a valid `result.json`, never a traceback and never a fabricated value.

## Status semantics

| status | when |
|---|---|
| `complete` | tables read, values coerced, report consistent, `validate` passes |
| `partial` | a report disagreement, an ambiguous token, a refused conversion, a missing dictionary, an unmapped required contract field, or an open refusal |
| `failed` | no table could be read, or no decision-useful result is possible |

## Condition → handling

| Condition | Code / behaviour |
|---|---|
| `case.json` absent | `case_json_missing`; material files are still read |
| `case.json` malformed | `case_json_invalid`; readable parts used |
| no data table | `NO_TABLES`; `status = failed` |
| no dictionary/schema | `DICTIONARY_ABSENT`; only auto-detected types used |
| fields declare units but no `unit_rules` | `UNIT_RULES_PARTIAL`; built-in SI only |
| workorder asks for imputation | `IMPUTATION_REFUSED`; values marked |
| unknown / mismatched unit | `unit_conversion_unsupported`; original kept |
| no declared primary key | `duplicate_key_absent`; only exact duplicates reported |
| ambiguous day/month or decimal | `AMBIGUOUS_DAY_MONTH_ORDER_AMBIGUOUS` / `AMBIGUOUS_DECIMAL_SEPARATOR_AMBIGUOUS` |
| report disagrees with table | `REPORT_INCONSISTENT`; `status = partial` |
| required contract field with no source | `UNMAPPED_REQUIRED_FIELD` |
| unreadable file | `file_unreadable`; the file is skipped |
| referenced-but-absent file | `referenced_file_missing` |
| malformed material JSON | `material_json_invalid`; skipped |
| all-null column | reported with `missing_rate = 1.0`; column kept |
| huge / many files | bounded: one table resident at a time; skip-on-error |

## What `validate` enforces

1. every flagged cell has a well-formed flag list;
2. the quality report equals a **fresh recomputation** from the included rows;
3. every unit conversion cites a rule and preserves the original value;
4. no `impute` / `fill_missing` operation exists anywhere in the log;
5. re-running the pipeline produces a byte-identical `result.json`.

Any failure makes `validate` exit non-zero and writes
`/app/output/evidence/validation.json` with the exact problem list. A returned
`partial` or `failed` is a valid, honest result; only a fabricated or
inconsistent one is unacceptable.

## Non-goals

This Skill does not do statistical modelling or hypothesis testing, figure
polishing, database administration, experiment design, or paper writing. It
cleans and documents; it does not infer science the supplied aggregate table
cannot support.
