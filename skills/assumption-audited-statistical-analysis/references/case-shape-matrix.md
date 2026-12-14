# Case-shape matrix

`tests/case_shape_matrix.py` runs the engine end to end over 28 synthetic shapes
(never organizer cases) and asserts a specific expectation for each.

| # | shape | expectation |
|---|---|---|
| 1 | CSV, two normal groups | Student t selected; status complete |
| 2 | TSV | parsed and compared |
| 3 | JSON records | parsed |
| 4 | JSONL input | read (input data, never a packaged file) |
| 5 | SQLite table | compared; dataset hashed |
| 6 | SQLite read-only query | query recorded verbatim |
| 7 | zero-variance group | refused; no parametric test |
| 8 | tiny n | no parametric test |
| 9 | missing complete-case | rows dropped and counted |
| 10 | high missingness | warned |
| 11 | exact duplicate | detected |
| 12 | outlier flag-only | flagged, kept |
| 13 | outlier remove | removal recorded |
| 14 | string numbers with units | parsed and compared |
| 15 | unit conflict | flagged in the field dictionary |
| 16 | skewed three groups | Kruskal-Wallis selected |
| 17 | small 2x2 categorical | Fisher exact selected |
| 18 | monotone non-linear association | Spearman selected |
| 19 | paired normal differences | paired t selected |
| 20 | proportion | exact binomial + Wilson interval |
| 21 | unknown column | refused with reason |
| 22 | empty table | cannot complete |
| 23 | no contract | documented default shape; case_id preserved |
| 24 | contract with required fields | fields populated |
| 25 | contract as a list of deliverables | every declared field emitted |
| 26 | contract object that maps to no evidence | analysis kept; every declared field present; gap disclosed in `status.disclosures`; status stays complete |
| 27 | CSV with a `#` provenance banner and an inline note | banner is not the header; note is not a row; skipped lines reported |
| 28 | descriptives only | descriptives computed without comparisons |
| 29 | unit-suffixed outcome, two groups | a real figure is rendered, `cleaned_data.csv` is written and hashed, and every effect carries an interval |
