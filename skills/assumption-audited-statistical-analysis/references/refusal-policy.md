# Refusal policy

A refusal is a first-class result, not an error. The engine returns `refused` or
`partial` and records the reason whenever it cannot honestly produce a number.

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

- `complete`: dataset loaded, every declared comparison produced an inference,
  no warnings and no disagreements.
- `partial`: some comparisons were refused, or warnings were recorded, or a
  required contract field could not be mapped.
- `refused`: no usable comparison, or the dataset could not be loaded, or every
  comparison was refused.

## Where refusals are written

- `analysis_result.status` / `status.state`;
- `status.reasons` (human-readable list);
- `exceptions.refusals`, `exceptions.refusal_reasons`, `exceptions.warnings`;
- `analysis_log.json` (`comparison` steps with `action: refused`).
