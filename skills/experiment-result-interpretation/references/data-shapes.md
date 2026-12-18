# Data shapes, readers, role inference

The Skill must survive whatever the organizer hands over: a folder of 197 raw
sweeps, one workbook with twelve sheets, a table of per-split scores, or a MATLAB
array dump. This page documents exactly what is read, how a table is understood,
and what is refused instead of guessed.

## Readers (standard library only, offline)

| extension | reader | notes |
|---|---|---|
| `.csv .tsv .txt .dat .asc .prn .tab` | delimited text | delimiter detected from the first 20 non-blank lines among `, \t ; \|` and whitespace; UTF-8 (BOM stripped), then GB18030, then latin-1 |
| `.xlsx .xlsm` | `zipfile` + `xml.etree` | workbook order from `xl/workbook.xml` + rels; `sharedStrings`, `inlineStr`, numeric and boolean cells; every sheet becomes its own table named `<file>!<sheet>` |
| `.mat` | level-5 MAT parser | `miMATRIX` numeric classes (double/single/int/uint), optionally zlib-compressed; a 2-column array becomes an x-y table, a wider array is expanded column-wise |
| `.json` | record/column detector | a list of objects becomes rows; parallel arrays become columns |
| `.xls .xlsb .h5 .hdf5 .nc .png .jpg .pdf .zip ...` | **not parsed** | recorded as `unsupported_binary(<ext>)`; the file is named in cannot-determine and in the re-check step `C-export` |
| unknown extension | text if it decodes | NUL bytes mean binary -> unsupported |

Rules that apply to every reader:

* **`#` comment lines** (first cell starts with `#`) are counted in
  `comment_lines`, sampled in `comment_samples`, skipped before the header is
  detected, and can never become a header or a record. `#1`/`#42` stay data.
* **Numbers are parsed, not coerced.** `3,1` is not 31; a comma is a thousands
  separator only in valid three-digit groups (`1,234.5`). Declared missing tokens
  (`NA`, `N/D`, `BDL`, `<LOD`, `-`, `--`) are missing, not zero. A column whose
  unparseable tokens are *all* in the European convention (`1.234,5`, `2,1`) is
  read with the comma as the decimal mark — but only as a whole-column decision, so
  a lone `3,1` in a US-style column stays ambiguous and unparsed.
* **Truncation is explicit**: hitting `resources.max_rows_per_table` sets
  `truncated: true` on the table and is reported.
* **File identity** is recorded as a sha256 per input file, so a result can be tied
  to the exact bytes that produced it.

## Table kinds

| kind | test | analysis applied |
|---|---|---|
| `curve` | a numeric axis is named like an axis (time, displacement, dose, wavelength, temperature ...) or is a monotone run of ≥5 points | per-sweep feature extraction, cohort rules, knee/plateau/saturation |
| `metrics` | no continuous axis, or the axis is a level dimension (`split`, `seed`, `fold`, `run`, `batch`, `dose`, `condition`, ...) | measured cells, level trends, level gap and replication rules |
| `matrix` | numeric block without an axis and without grouping keys | cell/level summaries where possible, otherwise profile only |
| `log` | only categorical columns | missingness/duplicate rules only |
| `empty` | no rows or no column | reported, not analysed |

## Role inference (recorded per table)

| role | rule |
|---|---|
| `x` | numeric column whose name matches an axis pattern **or** a monotone run of ≥5 points (`monotone fraction ≥ 0.9`). A numeric column that names a level (`split`, `seed`, `batch`, `dose`, `sample`, ...) is never taken as a sweep axis |
| `response` | every remaining numeric column |
| `group` | categorical column matching sample/batch/channel/well/run/split/estimator/operator, or a categorical column with ≤ max(12, 20% of rows) levels; also a numeric column that names a run dimension with few distinct values |
| `identifier` | high-cardinality text, `*_id`, `#`, comments, and a bare 0/1-based unit-step counter whose name is *not* an axis (`index`, `point`, `step`, `cycle`, `iter`, `row`) |

Every table also gets a `role_confidence` and a list of `reasons`; the same text is
written to `source_decision_log`. An author can override any role in
`/app/work/spec.json`:

```jsonc
{"tables": {"traces.csv": {"x": 3, "responses": [4], "groups": [0, 1]}},
 "units": {"load": "N"}, "bounds": {"load": [0, 400]},
 "non_negative": ["load"], "declared_range": [0, 152.3]}
```

## Units

1. From the header: `Load (N)`, `Load [N]`, `位移/mm`, and underscore suffixes when
   the token is a known unit (`load_N`, `time_s`, `displacement_mm`).
2. From `spec.units`.
3. Dimensionless rule: a name like accuracy/f1/auc/score/recall/rate and values
   inside [0, 1] -> `fraction (0-1)`.
4. Otherwise `not declared` (the column is listed in cannot-determine; it is never
   presented as a bare number with an implied unit).

A unit conflict between sources for the same metric is reported in
`input_identity.unit_conflicts_across_sources` with the observed unit strings; the
engine never silently converts.

## Effective digits

* `columns_decimals` records the decimal places actually present in the raw tokens
  (the measurement resolution).
* `max_significant_figures_in_data` records the significant figures the source
  carries.
* Reported numbers use at most `digits.significant_figures`; a value is never
  printed more precisely than its source.

## Sweeps, cells and sweeps-per-cell

* A **sweep** is one combination of the group keys inside a curve table (one
  specimen, one channel, one run). Rows keep file order.
* A **measured cell** is one combination of the group keys inside a metrics table
  (split 5 x random forest).
* A second estimator/seed/channel on the same split is **not** a replicate; the
  replicate count per cell is what R13 tests and what every dispersion statement
  depends on.
