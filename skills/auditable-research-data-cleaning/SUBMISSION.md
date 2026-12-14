# SUBMISSION — auditable research-data cleaning

## 好任务 (the real problem)

Research data almost never arrives clean. A published *aggregate* table gets
transcribed into a spreadsheet and picks up the whole dirty path at once: BOM and
mojibake, `;` where a `,` was expected, missing values written as blank, `NA`,
`-999` or `ND`, censored values written `<0.01`, units split between `mg/L`,
`µg/mL` and `µg/L`, ratios written `1.2E2`, a decimal comma, and the same sample
copied twice with a different letter case.

Generic Agents fail this in predictable ways: they never read the data
dictionary, they fill missing cells with a column mean and thereby erase the
difference between "not measured" and "zero", they delete only byte-identical
rows, they lose precision in unit conversion, and their quality report is prose
whose numbers disagree with the table they just produced. This matters because
the cleaned table feeds downstream statistics: a mean-imputed nitrate value
looks like a real observation and silently bends every conclusion drawn from it.

## 好作品 (what this is and how to use it)

A deterministic, standard-library-only Skill installed at
`/skills/weekly-skill`, driven by `scripts/clean.py` with five subcommands
(`inspect`, `prepare`, `finalize`, `validate`, `report`). On `/input/case.json`
it discovers the data dictionary, per-metric unit rules, per-metric QC rules and
the explicit cleaning workorder, then performs all five required cleanings:

- **missing / censored**: classifies `missing`, `not_detected`, `below_lod`,
  `over_range`, `invalid_sentinel` and a true `0` as distinct kinds; **never
  imputes**; a workorder that asks for imputation is answered with the
  `mark_only` alternative and disclosed as `IMPUTATION_NOT_PERFORMED`, because an
  aggregate transcription carries no raw observations a population statistic
  could use;
- **outliers / QC**: applies the case's declared bounds, flags violations and
  keeps them by default; caps or excludes only when the workorder explicitly
  says so and a bound exists;
- **duplicates**: groups by the normalised declared primary key (case-folded,
  whitespace-collapsed, NFKC), keeps the declared first/last/most-complete row,
  reports each conflicting field, and preserves dropped rows in
  `cleaned_full.json`;
- **format / units**: repairs BOM/mojibake/delimiter/whitespace from the raw
  bytes, coerces numbers/dates/booleans, and converts units losslessly with the
  original value, factor and rule source (case rules first, built-in SI second);
- **quality report**: a field-level report whose counts are recomputed from the
  delivered rows; `validate` re-derives them and reports any disagreement.

Beyond the table, four review artefacts make the result feed-forward:
`statistical_assumptions.json` states, per field, which descriptive statistics
the cleaned cells support (a censored field never claims `mean`/`sd`, and
population inference is never claimed for an aggregate transcription),
`figure_plan.json` records which chart is defensible and what it depends on,
`database_schema.json` is a portable DDL for loading the table, and
`code_record.json` pins the scripts and version. All four are derived from the
delivered rows and cannot disagree with the field report.

`result.json` keeps the exact `case_id` and every field of the case's own
`output_contract` (json-schema, array-schema, fields-dict, field-list, flat or
prose). An unpopulatable required field stays `null` with
`UNMAPPED_REQUIRED_FIELD` rather than being replaced by this Skill's schema.

Inputs, outputs and the failure policy are in `SKILL.md`; the rule sheets are in
`references/`; a runnable end-to-end fixture is in `examples/synthetic-cleaning`.

## 好效果 (comparison and evidence)

A base Agent tends to (a) emit a generic script that ignores the dictionary,
(b) impute or drop dirt silently, and (c) describe quality in prose. This Skill
makes each of those impossible or explicit, and the improvement is checkable on
the supplied fixture:

| Aspect | Base-Agent pattern | This Skill (fixture evidence) |
|---|---|---|
| missing vs zero | mean-fill or single "NA" bucket | 5 distinct kinds; `0` is a number; nothing imputed |
| censoring | `<0.01` read as `0.01` or dropped | `below_lod` kind, threshold logged |
| sentinel | `-999` read as a real value | `invalid_sentinel`, flagged, kept |
| duplicates | only byte-identical rows removed | normalised key `S-001`/`S-003` grouped; conflicts listed |
| units | value copied, unit dropped | `µg/mL → mg/L` factor 1.0 recorded; unknown unit kept + flagged |
| QC | silent IQR deletion | declared bounds only; out-of-range flagged + kept |
| report | prose | 8 counts/field recomputed; `validate` re-derives and reports drift |
| ambiguity | silently guessed | `AMBIGUOUS_*` disclosure with the applied reading |

Verified locally (see `VALIDATION.md`): 81/81 behaviour checks, resource guard
completing a 10-file / 25 000-row corpus at ≈65 MB peak RSS in ≈2 s under a
200 MB / 30 s budget, package validator clean, and a `validate` pass that proves
report↔table equality, conversion provenance, no imputation and byte-identical
determinism. No official case results are claimed; the platform owns grading.
