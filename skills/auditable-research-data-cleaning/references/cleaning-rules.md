# Cleaning rules (normative)

This sheet is the normative statement of what the engine does. `scripts/*.py`
implements it; `examples/synthetic-cleaning` exercises it end to end.

## 1. Value kinds

Every cell is classified into exactly one kind; the kind drives policy.

| kind | trigger | output value |
|---|---|---|
| `number` | parses as a finite number (incl. `0`) | float |
| `text` | a declared text/enum field, or a non-numeric token | string |
| `datetime` | a declared date/time field that parses | ISO-8601 string |
| `boolean` | a declared boolean field with a true/false token | bool |
| `missing` | blank or an explicit NA marker (`NA`, `n/a`, `null`, `--`, `?`, `未测`, ...) | `null` |
| `not_detected` | `ND`, `n.d.`, `未检出`, ... on a numeric field | `null` |
| `below_lod` | `<x`, `≤x`, `bdl`, `below lod`, `低于检出限` | `null` (threshold kept in the log) |
| `over_range` | `>x`, `above ul`, `超量程` | `null` |
| `invalid_sentinel` | equals `-999`/`-9999`/dictionary-declared sentinel | `null` |
| `unparseable` | a numeric field whose token cannot be coerced | `null` |

Censoring words (`ND`, `<LOD`, `>UL`) are only interpreted as *censoring* on a
numeric field. In a declared text column `not detected` is a legitimate
category and is kept as text.

## 2. Never impute

No rule in this Skill replaces a missing or invalid source value with a
summary statistic, an interpolation, or a model output. The default
`missing_policy` is `mark_only`. If the workorder explicitly asks for
imputation, the run applies the `mark_only` alternative, records
`IMPUTATION_NOT_PERFORMED` with `applied_alternative: mark_only`, and still
delivers the complete result; the values remain marked. Rationale: the case inputs are transcriptions of
*published aggregate tables*, which do not contain the raw observations a
population estimate would require. Inventing values would corrupt the
downstream analysis and cannot be reviewed.

## 3. Number coercion

- Unicode minus/plus and dash variants are normalised.
- Thousands separators and decimal commas are handled; a genuinely ambiguous
  token (`1,234`, `14,5` with no declared separator) is parsed but flagged
  (`decimal_separator_ambiguous` / `comma_decimal`).
- Scientific notation is accepted in `1.2E3`, `1.2e-3`, `1.5×10^3` and
  `1.5*10^3` forms.
- `value ± uncertainty` keeps both parts.
- A token that already parses as a number is not re-split into value+unit, so
  `1.2E2` is `120`, never value `1.2` with unit `E2`.

## 4. Dates

- ISO, `YYYY/MM/DD`, `DD/MM/YYYY`, `DD-Mon-YYYY`, month-name and month/year
  forms are recognised; the dictionary may declare a `date_format` that wins.
- A `DD/MM` vs `MM/DD` ambiguity is parsed with a recorded reading and flagged
  `day_month_order_ambiguous`; an `AMBIGUOUS_DAY_MONTH_ORDER` issue records the
  reading and the affected rows. The ambiguity is never hidden, and disclosing it
  does not downgrade the result.

## 5. Units

- Target unit resolution order: field `canonical_unit`/`target_unit`/`unit`,
  then the matching case `unit_rules` entry, then none.
- Conversion order: matching case rule (metric-scoped) → built-in affine
  temperature rules → built-in SI ratio table → refusal.
- Every conversion records original value, from/to unit, factor, affine flag,
  exactness and rule source. Unknown unit or dimension mismatch →
  `unit_conversion_unsupported` and the original value/unit are kept.
- A detected-but-unconverted unit is preserved per cell as `_units`.

## 6. QC bounds

- Bounds come only from the case (`min`/`max`/`lod`/`loq`/`allowed_range`).
  No bound is ever derived from the observed distribution.
- Default `outlier_policy` is `keep`: an out-of-range value is flagged
  (`qc_out_of_range:below_min|above_max`) and retained.
- `cap` applies only when the workorder explicitly says to cap *and* a bound
  exists; the capped value and bound are logged.
- `exclude` applies only when the workorder explicitly says to exclude *and* a
  bound exists; the row is kept in `evidence/cleaned_full.json` with `_excluded`
  and left out of the deliverable table, and the action is logged.

## 7. Duplicates

- Key fields come from the dictionary (`role: primary_key`, `is_key`, `*_id`),
  else from an explicit workorder phrase such as `deduplicate by sample_id`.
  With no key, only exact-content duplicates are reported (`duplicate_key_absent`).
- Key normalisation: strip, case-fold, collapse whitespace, NFKC.
- Exact-content duplicates are grouped by a SHA-256 of the canonical row.
- The keeper follows `duplicate_keep` (`first_occurrence` default,
  `last_occurrence`, `most_complete`, `source_order`); conflicting non-key
  fields are listed per group.
- Non-keeper rows stay in `cleaned_full.json` with `_duplicate_of`; the
  deliverable `cleaned_table` and its report exclude them.

## 8. Quality report

The report is built from the analysis-ready (included) rows only. `validate`
recomputes every count from the same rows and reports any difference, so the
report can never drift from the table.
