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

### Numeric parsing and comma formats

A value is numeric only if it parses exactly:

- `3.1`, `-3.2e2`, `1_000`-style text is not accepted; `.5` is not accepted;
- a comma is a **thousands separator only** in valid three-digit groups, so
  `1,234.5` → `1234.5` but `3,1` and `12,34` are not numbers.

`3,1` is what a decimal-comma export (semicolon-delimited) produces. Coercing it
would silently multiply the value by ten, so the value is left unparsed and
reported: the column profile gains `n_ambiguous_numeric` and
`ambiguous_numeric_examples`, and the result carries `exceptions.ambiguous_numeric`
plus a `source_notes` line. Convert the file at the source (or fix the decimal
separator) and re-run; the engine will not guess.

### Source comment lines

Delimited exports often open with a provenance banner or interleave operator
notes:

```
# UCI Concrete, snapshot 2024; unit: kg/m3 (all columns)
cement_kg_m3,strength_MPa
540,79.99
# rows 3-4 re-measured by operator B
332.5,40.27
```

A line whose first cell is a `#` comment marker is not data. It is skipped before
header detection (otherwise the banner becomes the header and every declared
column is reported missing), counted in `dataset.comment_lines`, and listed in
`exceptions.source_notes`. `#1`/`#42` are kept: a hash followed by digits only is
treated as a record id. A file that contains nothing but comment lines raises an
explicit error instead of producing an empty table.

## Units

A unit is taken from, in order: `spec.units[column]`, a unit parsed from the
values (`12.5 mg`), a unit lifted from the header (`strength (MPa)`,
`dose_mg`). When values carry more than one unit the column is flagged
`unit_conflict` and both units are listed. A missing unit is reported as
`unknown`, never guessed.

A purely numeric tail is part of the number, **not** a unit: the reader only
treats a trailing token as a unit when it contains a non-digit character, so
`42.27311808441355` stays one number with no unit instead of being truncated to
`42.2731180844135` with the invented unit `"5"`. A digit that belongs to a real
unit (`10 m2`, `5 cm3`) is kept. This is what makes a `unit_conflict` flag
meaningful: with the old rule every long decimal column was reported as a
conflict and every unit-less numeric column inherited a fabricated unit label.
When a conflict or an undeclared unit remains, it is listed in
`exceptions.unexplained` and `exceptions.needs_human_confirmation` so the
reader is asked to supply the unit instead of being given a guess.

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
