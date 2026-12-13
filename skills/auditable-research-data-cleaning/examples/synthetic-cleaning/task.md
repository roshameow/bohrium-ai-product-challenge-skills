# Synthetic demonstration case — nutrient aggregate table

> This fixture is synthetic. It is not a real study, not a graded case, and not a
> prepared answer. It exists only to exercise the Skill end to end.

You are given a transcription of a published **aggregate** water-quality table
(one row per sample) together with a data dictionary, per-metric unit rules, QC
bounds and an explicit cleaning workorder. Repair the storage/encoding faults,
coerce types, convert units to mg/L, mark missing/censored values without
imputing, flag out-of-bound values, deduplicate by `sample_id`, and produce a
field-level quality report that is consistent with the cleaned table.

Cleaning workorder:

1. Repair storage/encoding faults without changing scientific values.
2. Coerce every field to its declared type using the dictionary.
3. Convert nutrient concentrations to mg/L and record the factor.
4. Mark missing / below-LOD / not-detected; never impute; keep true zero distinct.
5. Flag values outside the per-metric QC bounds; keep them.
6. Remove duplicates by `sample_id`, keep first, report conflicts.
7. Emit a field-level quality report consistent with the cleaned table.
