# Missing values, duplicates and outliers

## Missing values

Sentinels treated as missing: empty, `NA`, `N/A`, `NaN`, `null`, `none`,
`missing`, `.`, `-`, `--`, `?`, `#N/A`, `#VALUE!` (case-insensitive).

Policies:

- `complete_case` (default): drop rows with a missing value in a declared analysis
  column; the ledger records rows before/after and rows removed.
- `drop_rows`: identical to complete-case but explicitly named.
- `available_case`: leave values in place; each analysis uses only complete pairs
  and the per-column missing fraction is reported.
- `keep`: leave values in place and report.

A missing value is **never** an implicit zero. No imputation is performed by
default; an imputation policy would have to be declared and documented.

A column that is more than 50% missing before cleaning is flagged even when
complete-case would drop the affected rows.

## Duplicate records

Exact duplicates (all columns identical, missing-aware) are always counted. They
are removed only when the case declares that a key identifies a record:

- `keep` (default): report only;
- `drop_exact`: drop later exact duplicates under the declared key (or the full
  row when no key is given);
- `collapse`: keep the first occurrence of each key.

The ledger records the key columns, the duplicate count and the rows removed.

## Outliers

Rules:

- `iqr` (default, Tukey): outside Q1 - k*IQR and Q3 + k*IQR (k defaults to 1.5);
- `mad` (modified z-score): |0.6745*(x - median)/MAD| > threshold (default 3.5);
- `zscore`: |(x - mean)/sd| > threshold (default 3.0).

Policies:

- `flag_only` (default): report, change nothing;
- `winsorize`: clamp flagged values to the nearest unflagged value;
- `remove`: drop rows whose value equals a flagged numeric value.

A remove/winsorise policy on an outcome column is required to carry a rationale;
the ledger records the bounds, the flagged count, examples, and how many rows
changed. When IQR or MAD are zero, no value is flagged (and that is stated).

The rule reads a column that stores "number + unit" text (`"25.27 MPa"`) through
the same parse the statistics use, so an outlier rule declared on a
unit-suffixed measurement is not silently a no-op; a value the strict numeric
parse already accepts is used unchanged.
