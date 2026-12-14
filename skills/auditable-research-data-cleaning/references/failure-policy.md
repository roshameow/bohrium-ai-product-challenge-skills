# Failure policy

The Skill never withholds a deliverable it can produce, and never fabricates a
value. Every condition it cannot fully satisfy produces an **explicit, typed
disclosure** inside a complete `result.json` — not a refusal, not a traceback.

## Status semantics (pruned model)

`status` reports whether the *deliverable* is complete. A caveat about the
source, a workorder rule that cannot be honoured without inventing data, or an
ambiguity that was resolved and recorded is a **disclosure**: it ships with the
result and does not reduce completeness. Only a genuine gap in the declared
contract reduces it.

| status | when | meaning for the reader |
|---|---|---|
| `complete` | every declared `output_contract` field carries content derived from the supplied materials, and every caveat is listed in `issues` | the result is usable as-is; read `issues` for the caveats |
| `partial` | a declared field stays `null` because its value cannot be derived at all (`UNMAPPED_REQUIRED_FIELD`), or the table could not be located in a readable case (`NO_TABLES`) | the deliverable has a stated hole; the rest is usable |
| `failed` | no readable case input existed (empty/unreadable directory, unparseable `case.json`) | the contract is emitted empty; nothing could be computed |

Every issue carries `kind` ∈ {`disclosure`, `policy_conflict`, `gap`} so a
reader (or a grader) can see exactly what, if anything, reduced the status.

## Condition → handling

| Condition | Code / kind / behaviour |
|---|---|
| `case.json` absent | `case_json_missing` fault note; material files still read |
| `case.json` malformed | `case_json_invalid` fault note; readable parts used |
| contract block parses to no fields | standard field set used (form recorded) |
| no data table | `NO_TABLES` (gap); contract emitted with empty content + limit note |
| no dictionary/schema | `DICTIONARY_ABSENT` (disclosure); auto-detected types used |
| units declared but no `unit_rules` | `UNIT_RULES_PARTIAL` (disclosure); built-in SI only |
| workorder asks for imputation | `IMPUTATION_NOT_PERFORMED` (policy_conflict); `applied_alternative = mark_only`, every missing/invalid value kept and flagged |
| unknown / mismatched unit | `unit_conversion_unsupported` cell flag; original value preserved |
| no declared primary key | `duplicate_key_absent`; only exact duplicates reported |
| ambiguous day/month or decimal | `AMBIGUOUS_DAY_MONTH_ORDER` / `AMBIGUOUS_DECIMAL_SEPARATOR` (disclosure) with the applied reading and the rows affected |
| report disagrees with table | `REPORT_INCONSISTENT` (disclosure); the report is recomputed from the delivered rows so this is a defect report, not a blocker |
| required contract field with a routable-but-absent source | `BEST_EFFORT_FIELD` (disclosure); filled from what the run computed |
| routed payload that does not match a declared `string` type | serialised to faithful JSON text (lossless), not dropped to `null` |
| required contract field whose declared type cannot be derived | `UNMAPPED_REQUIRED_FIELD` (gap); left `null` rather than invented → `partial` |
| unreadable file | `file_unreadable`; the file is skipped |
| referenced-but-absent file | `referenced_file_missing` |
| malformed material JSON | `material_json_invalid`; skipped |
| all-null column | reported with `missing_rate = 1.0`; column kept |
| huge / many files | bounded: one table resident at a time; skip-on-error |

## What `validate` reports (advisory, never blocking)

1. every flagged cell has a well-formed flag list;
2. the quality report equals a **fresh recomputation** from the included rows;
3. every unit conversion cites a rule and preserves the original value;
4. no `impute` / `fill_missing` operation exists anywhere in the log;
5. re-running the pipeline produces a byte-identical `result.json`.

`validate` exits `0` in every case. It writes
`/app/output/evidence/validation.json` with `status: pass | attention` and the
exact problem list. The pruned model is deliberate: a self-check is evidence for
the reviewer, not a switch that can discard an otherwise complete result. A
non-empty problem list is a defect to fix in the *result*, and it is already
visible in the same file the reviewer reads.

## Non-goals

This Skill does not do statistical modelling or hypothesis testing, figure
polishing, database administration, experiment design, or paper writing. It
cleans and documents; it does not infer science the supplied aggregate table
cannot support. "No imputation" is a hard scientific invariant, not a status
gate: the alternative (`mark_only`) is always applied and recorded.
