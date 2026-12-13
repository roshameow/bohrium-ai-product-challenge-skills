# Fields, units and databases

## Field profiling

For each column the engine infers a kind from the observed values:

- `integer` / `number` when every present value parses as a number;
- `number_with_unit` when every value is "number + unit" text;
- `date` when every value parses as a date;
- `binary` when there are exactly two distinct values;
- `text` otherwise;
- `empty` when no value is present.

It also records the missing count and fraction, the distinct count, numeric
extrema, and whether the column is numeric-as-text (a common export defect).

## Units

A unit is taken from, in order: `spec.units[column]`, a unit parsed from the
values (`12.5 mg`), a unit lifted from the header (`strength (MPa)`,
`dose_mg`). When values carry more than one unit the column is flagged
`unit_conflict` and both units are listed. A missing unit is reported as
`unknown`, never guessed.

Units stay attached to every reported statistic (descriptive tables, effect
sizes, axis labels) so a reader can check the calibre.

## Databases

SQLite (`.db`, `.sqlite`, `.sqlite3`) is read with the standard `sqlite3` module.

- Without a query, the engine lists the user tables and reads the declared table
  (or the first table).
- With a `query`, only a **single** `SELECT`/`WITH` statement is allowed; comment
  stripping is applied before the check and multiple statements are rejected.
- The exact query string is recorded in `reproducibility.sql_query`.
- Declared vs observed column types, `NULL` handling and empty strings are all
  visible in the field dictionary, so an export whose unit or type is unclear is
  reported rather than assumed.

A connection or query failure is a `load_failed` status with the exception text,
and the overall analysis is refused — never an empty, silently-successful result.
