---
name: auditable-research-data-cleaning
description: >-
  Clean dirty research aggregate tables into an analysis-ready table while
  keeping every rule, original value, unit conversion and quality count
  reviewable. It repairs storage/encoding faults (BOM, mojibake, delimiter,
  whitespace), coerces each field to its dictionary-declared type, converts
  units losslessly with a recorded factor, marks missing / below-LOD /
  not-detected / sentinel values without ever imputing them, flags values
  outside per-metric QC bounds, deduplicates by the declared primary key, and
  emits a field-level quality report whose counts are recomputed from the
  cleaned table. Use for 科研数据清洗, 数据治理, 缺失值/异常值处理, 去重,
  单位换算, 数据质量报告, research data cleaning, data quality control,
  deduplication, unit conversion, or any task that must return a cleaned table
  plus reproducible rules and evidence.
---

# Auditable research-data cleaning

Turn a dirty transcription of a published aggregate table — wrong encodings,
mojibake, mixed units, censored and missing values, near-duplicate rows — into
an **analysis-ready table plus a rule/evidence bundle** that a reviewer can
replay field by field. The pipeline never imputes and never silently resolves an
ambiguity; where the dictionary or workorder cannot support a decision it
records the alternative it applied, in machine-readable form, and still delivers
the complete result.

The engine is standard-library-only, offline and deterministic: identical input
and decisions produce a byte-identical `result.json`.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the material files they name (`/input/environment/resources.yaml` if present) |
| Work area | `/app/work/cleaning` (discovery, raw snapshot, cleaned rows, logs, decisions) |
| Final artifacts | `/app/output` (`result.json` + cleaned table, reports, evidence) |
| Installed Skill path | `/skills/weekly-skill` |
| Entry point | `/skills/weekly-skill/scripts/clean.py` |
| Dependencies | Python 3.9+ standard library only; no network, no third-party packages |
| Determinism | byte-identical `result.json` for identical input + decisions |

`/app/output/result.json` keeps the exact `case_id` and **exactly the fields of
the case's own `output_contract`** — no extra top-level keys. A declared field is
always produced when its value can be derived from the run (a text field gets a
factual narrative, an array/object gets its natural container) and is flagged
`BEST_EFFORT_FIELD`. Only a field whose declared type cannot be derived at all
stays `null`; that is the one remaining `status = partial` in the adapter. The
Skill never substitutes its own schema and never fabricates a value.

## The five cleaning concerns (all explicit)

1. **Missing / censored values** — `missing` (blank/NA), `not_detected` (ND),
   `below_lod` (`<LOD`, BDL), `over_range` (`>UL`), `invalid_sentinel`
   (`-999`/declared) and true `0` are classified as *distinct kinds*. None is
   imputed; each keeps its raw token in the cleaning log.
2. **Outliers / QC** — per-metric physical and QC bounds from the case are
   applied; violating values are **flagged and kept** by default. They are
   capped or excluded only when the workorder explicitly requests it *and* a
   bound is declared, and the action is logged.
3. **Duplicates** — grouped by the normalised declared primary key
   (case-folded, whitespace-collapsed, unit-normalised, date-canonicalised),
   with exact content duplicates hashed separately. The keeper follows the
   declared rule; conflicting fields are reported.
4. **Format / unit conversion** — encoding and delimiter faults are repaired
   from the raw bytes; numbers, dates and booleans are coerced to canonical
   types; units are converted losslessly (case `unit_rules` first, built-in SI
   table second) with the original value, from/to unit, factor and exactness.
5. **Quality report** — a field-level report (present/missing/sentinel/censored/
   unparseable/out-of-range/converted counts, missing rate) is recomputed from
   the cleaned table, and `validate` re-derives it and reports any disagreement.
   The four downstream-readiness artefacts above are generated from the same
   delivered rows, so their counts cannot drift from the report.

## Protocol (inspect → prepare → [author] → finalize → validate → report)

```bash
CLEAN=/skills/weekly-skill/scripts/clean.py
mkdir -p /app/work /app/output

# 0. discover what the case actually contains (writes nothing)
python3 "$CLEAN" inspect --input /input

# 1. clean deterministically and land an honest early result.json
python3 "$CLEAN" prepare --input /input --work /app/work/cleaning --output /app/output

# 2. (optional) the Agent reviews /app/work/cleaning/EVIDENCE_BRIEF.md and edits
#    only decisions it can justify in /app/work/cleaning/decisions.json
#    (missing_policy, outlier_policy, duplicate_keep, unit_targets).

# 3. regenerate with the author decisions and adapt to the exact contract
python3 "$CLEAN" finalize --input /input --work /app/work/cleaning --output /app/output

# 4. re-check consistency, provenance, no-imputation and determinism (advisory)
python3 "$CLEAN" validate --input /input --work /app/work/cleaning --output /app/output

# 5. print a compact receipt
python3 "$CLEAN" report --output /app/output
```

`prepare`/`finalize` write `discovery.json`, `raw_snapshot.json`, `cleaned.json`,
`cleaned_full.json`, `cleaning_log.json`, `field_report.json`, `duplicates.json`,
`unit_conversions.json`, `qc_report.json`, `issues.json`, `policy.json`,
`decisions.json`, `statistical_assumptions.json`, `figure_plan.json`,
`database_schema.json`, `code_record.json` and `EVIDENCE_BRIEF.md` under
`--work`, and `result.json`, `REPORT.md`, `MANIFEST.json` plus per-artifact JSON
(including the four review artefacts) and `evidence/` under `--output`. The
contract is authoritative for `result.json`; the other artifacts are the
machine-readable cleaning log and provenance.

### Downstream-readiness artefacts

Four artefacts answer "what may the next analysis assume?" without changing a
cleaned value or the status:

| File | Content |
|---|---|
| `statistical_assumptions.json` | per `table.field`: kind, point-observation / censored / missing counts, missing rate, `applied_actions` + impact count, assumptions, and `supported_statistics` vs `unsupported_statistics` with reasons. A censored field never lists `mean`/`sd` as supported; population inference is never supported by an aggregate transcription. |
| `figure_plan.json` | per `table.field`: recommended chart, alternatives, rationale from the field type, `data_dependencies` (usable / total, censored) and annotations (mark censored limits, do not clip retained outliers). |
| `database_schema.json` | portable ANSI/SQLite DDL per cleaned table: SQL types, `PRIMARY KEY`, declared `CHECK` bounds, units, plus a load note. Internal `_`-keys are not columns. |
| `code_record.json` | Skill name/version, entry point, `scripts/*.py` sha256, the five phase commands and the self-check list. |

A contract field named like one of these (e.g. `statistical_assumptions`,
`figures`, `database_fields`, `code_execution`) receives the computed payload
instead of an empty container; see `references/contract-adaptation.md`.

## Input discovery (key-synonym search, with pointers)

The case shapes differ, so every input is found by synonym search and the JSON
pointer where it was found is recorded in `discovery.json` / `report.json`:

| Input | Keys searched (most specific first) |
|---|---|
| dictionary | `data_dictionary`, `dictionary`, `field_dictionary`, `fields`, `schema`, `columns`, `variables` |
| unit rules | `unit_rules`, `units`, `unit_conversions`, `conversion_rules`, `metric_units` |
| QC rules | `qc_rules`, `quality_rules`, `qc`, `metric_rules`, `bounds`, `physical_limits` |
| workorder | `cleaning_workorder`, `workorder`, `cleaning_steps`, `steps`, `instructions`, `tasks` |
| tables | `tables`, `data`, `records`, `rows`, `table`, `dataset`, `observations` |
| files | `files`, `materials`, `sources`, `data_files`, `paths` |
| contract | `output_contract`, `output_spec`, `result_contract`, `expected_output`, `output_schema` |

Embedded record arrays and `.csv`/`.tsv` files are both supported; referenced
`.json` files are read as tables. A missing input is reported, never invented.

## Hard rules

1. Read `/input/case.json`, `/input/task.md` and the actual files. A filename or
   a domain label is not evidence of content.
2. Preserve the exact `case_id` and every declared `output_contract` field.
3. **Never impute.** Aggregate transcriptions do not carry the raw observations
   a population statistic would need. A workorder that asks for imputation is
   answered with the `mark_only` alternative and disclosed as
   `IMPUTATION_NOT_PERFORMED` (`kind = policy_conflict`); the values are marked,
   never invented, and the result is still delivered.
4. Keep `missing`, `not_detected`, `below_lod`, `over_range`, `invalid_sentinel`
   and a true `0` as distinct kinds; a true zero is never treated as missing.
5. A unit conversion must cite a rule (case rule or built-in SI) and keep the
   original value and factor. An unknown unit or a dimension mismatch is not
   guessed: the original value is preserved and the cell is flagged
   `unit_conversion_unsupported`.
6. Deduplicate only by a declared or workorder-named primary key; normalise
   case/whitespace/units/dates before comparing. Never invent a key.
7. Only cap or exclude an out-of-range value when the workorder explicitly says
   so *and* a bound exists; otherwise flag and keep it.
8. The quality report is recomputed from the cleaned table; `validate` re-derives
   it and reports any disagreement as a defect (it never discards the result).
9. Ambiguous tokens (day/month order, decimal separator) are disclosed as
   issues, never silently resolved.
10. Never modify or delete an input file. The raw snapshot is preserved and all
    edits happen on new objects.

## Status policy

Only a genuine hole in the declared contract reduces completeness. A caveat that
was detected, applied and recorded is a **disclosure** and ships inside a
complete result.

- `complete` — every declared contract field carries content derived from the
  supplied materials. Ambiguities, unparseable cells, a missing dictionary, an
  absent `unit_rules` block, an impossible conversion and an unhonourable
  workorder directive are listed in `issues` with `kind` (`disclosure` /
  `policy_conflict`).
- `partial` — a declared field is `null` because its value cannot be derived at
  all (`UNMAPPED_REQUIRED_FIELD`), or a readable case had no locatable table
  (`NO_TABLES`).
- `failed` — no readable case input (empty directory, unparseable `case.json`);
  the contract is emitted empty with an explicit limit note.

`issues[].kind` and the `status_reason` in `REPORT.md` /
`evidence/inventory.json` say exactly which of these applies.

## Resource bounds

The evaluator runs the Skill in a memory-limited process. Every read is bounded
by the corpus size; the pipeline streams files and keeps one table in memory at
a time (the process is cleaned per phase). `tests/resource_guard.py` proves the
defaults complete a 10-file / 25 000-row corpus in about 2 s with **≈65 MB peak
RSS** (< 200 MB) — see `VALIDATION.md` for the recorded run.

## Self-check before delivery

```bash
python3 /skills/weekly-skill/tests/run_tests.py          # behaviour suite
python3 /skills/weekly-skill/tests/resource_guard.py     # 10-file / 200 MB / 30 s guard
python3 /skills/weekly-skill/tests/validate_package.py   # packaging limits and hygiene
```

## Failure policy (short form)

| Condition | Handling |
|---|---|
| Empty input / no table | empty contract + `NO_TABLES`; `failed` if nothing was readable, else `partial` |
| Malformed `case.json` | read what is readable; `case_json_invalid` note |
| No dictionary | coercion limited to auto-detected types; `DICTIONARY_ABSENT` (disclosure) |
| Workorder asks to impute | `IMPUTATION_NOT_PERFORMED`; `mark_only` applied; not downgraded |
| Unknown unit / dimension mismatch | `unit_conversion_unsupported`; original kept |
| No declared primary key | only exact-content duplicates reported; `duplicate_key_absent` |
| All-null column | reported with `missing_rate = 1.0`; not dropped silently |
| Ambiguous date / decimal | disclosed as an `AMBIGUOUS_*` issue; reading recorded |
| Contract field with a routable-ish type | filled from the run + `BEST_EFFORT_FIELD` |
| Contract field whose type cannot be derived | `null` + `UNMAPPED_REQUIRED_FIELD`; `partial` |
| Empty/unparsable `output_contract` block | standard field set used; `result.json` never collapses to `case_id` alone |

Full rules: `references/cleaning-rules.md`, `references/fault-catalog.md`,
`references/unit-and-qc.md`, `references/contract-adaptation.md`,
`references/failure-policy.md`.
