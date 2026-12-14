# Refusal policy

A refusal is a first-class result on the affected statistic, not an error in the
whole run. The engine records `refused` on a comparison and keeps the rest of
the deliverable whenever it cannot honestly produce a number for that one.

## Refusal conditions

| Condition | Reported as |
|---|---|
| dataset path missing | `dataset.status = data_missing`; overall `refused` |
| SQLite query invalid, multiple statements, or a write statement | `dataset.status = load_failed` with the exception text |
| declared analysis column absent | refusal reason on the comparison and in `status.reasons` |
| fewer than two observations for a test | comparison `refused`, no chosen test |
| a group has zero variance | parametric candidates rejected; refusal if nothing applies |
| all paired differences are zero | paired parametric rejected; Wilcoxon refuses |
| normality untestable and no candidate tolerates it | comparison `refused` |
| no declared candidate applicable | comparison `refused`, candidates listed with reasons |
| an analysis column more than 50% missing before cleaning | warning (and refusal to infer on it) |
| empty table | overall `refused` |

## Status semantics

- `complete`: the run produced its deliverable (the dataset loaded and at least
  one descriptive statistic or comparison was computed). Refused comparisons,
  cleaning warnings, a spec/case_id disagreement, and unmappable contract names
  are all listed under `status.disclosures`; they never hide behind a downgrade.
- `partial`: a **required** contract field whose declared type is numeric or
  boolean could not be derived and was left null (inventing the value is not an
  option). Every other unmapped field is disclosed only.
- `refused`: no descriptive statistic and no comparison could be computed at all
  (dataset could not be loaded, empty table, or every declared comparison
  refused with no descriptives requested).

`validate` writes its problems to `validation.json` and always exits 0; a
non-zero exit cannot improve an artifact that was already produced.

## Where refusals are written

- `analysis_result.status` / `status.state`;
- `status.reasons` (human-readable list);
- `exceptions.refusals`, `exceptions.refusal_reasons`, `exceptions.warnings`;
- `status.disclosures` (top-level) and the per-comparison `refusal_reason`;
- `analysis_log.json` (`comparison` steps with `action: refused`).
