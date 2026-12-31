---
name: experimental-result-interpretation
version: 1.0.0
description: >-
  Turn supplied experiment outputs (raw sweeps, per-run score tables, multi-sheet
  workbooks, MATLAB/CSV dumps) into five checkable conclusions: a quantitative
  summary with stated units and effective digits, trend statements bound to an
  interval and a fit, anomaly findings bound to file/sheet/row/column with the
  published rule and threshold they broke, a ranked list of plausible causes each
  with the measurement that would refute it, executable re-check steps, and
  next-round experiments -- plus an explicit cannot-determine list instead of a
  guess. Use for 实验结果解释, 异常分析, 趋势判读, 异常点定位, 可能原因排序, 复核步骤,
  后续实验建议, data-quality triage of a run, or whenever a set of readings and
  logs must be turned into conclusions a second person can recompute.
---

# Experimental-result interpretation

A run is finished and the researcher holds readings, curves, spectra and device
logs. The four questions are: *what trend do these data show, which point is
really anomalous and how far from normal is it, what could have caused it and why
do I believe that, and what must I re-check or run next?*

This Skill answers all four **from the supplied files**, and writes down what it
cannot answer instead of filling the gap. Every number carries the interval it
came from, the unit, the effective digits, and a pointer (file, sheet, 1-based
rows, column) that a reviewer can open.

## Physical declarations

Match bounds to the named response channel and unit, not the entire table. Check input declarations as well as the analysis specification. Bounds can be pairs or min/max objects. Treat reversed, malformed or missing declarations as unresolved, not evidence that values are safe. Verify the triggering cells before attributing the cause of a violation.

## Before attributing a signal to a batch or setting

Inspect actual nonmissing values. Column names are not measurements. A batch header without labels does not support a batch explanation; specimen identity alone does not establish a designed condition contrast. A second populated channel is a lead to check, not proof of its independence. Verify overlap, calibration and censored values before attributing an anomaly; request missing logs rather than inventing them.

## When to use it

* A case supplies data files and asks for trend / anomaly / cause / re-check /
  follow-up conclusions (not for a new experiment design from scratch).
* The data may be messy: `#` provenance banners, mixed delimiters, units in the
  header, duplicated export blocks, several sheets with overlapping entities,
  MATLAB arrays, curves acquired in both directions, one-row-per-cell score tables.
* The conclusion must be reproducible: a second person has to be able to recompute
  every statement and see which threshold produced it.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the data files they name |
| Work area | `/app/work` (`inspection.json`, `spec.json`) |
| Final artifacts | `/app/output` (`result.json`, `REPORT.md`, `interpretation_log.json`) |
| Installed path | `/skills/weekly-skill` |
| Entry point | `/skills/weekly-skill/scripts/interpret.py` |
| Dependencies | Python 3.9+ standard library only; offline; no third-party packages |
| Determinism | identical input + `spec.json` -> byte-identical `result.json`, `REPORT.md`, `interpretation_log.json` |

## Usage (five minutes, no authoring required)

```bash
mkdir -p /app/work /app/output

# 0. what did the case hand over? (writes nothing)
python3 /skills/weekly-skill/scripts/interpret.py inspect --input /input

# 1. interpret: reads the real files, writes the result immediately
python3 /skills/weekly-skill/scripts/interpret.py prepare \
  --input /input --work /app/work --output /app/output

# 2. optional: review /app/work/inspection.json and record only the overrides you
#    can justify in /app/work/spec.json (table roles, units, bounds, non_negative,
#    declared_range). The pipeline runs with none of them.

# 3. re-run with the overrides and check the result
python3 /skills/weekly-skill/scripts/interpret.py analyze \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/interpret.py validate \
  --input /input --work /app/work --output /app/output --check-determinism

# 4. compact receipt
python3 /skills/weekly-skill/scripts/interpret.py report --output /app/output
```

`result.json` keeps the case's own `case_id` and every field of its
`output_contract`, and always adds the five interpretation sections, the plan, the
risk/basis block, the confirmation list and the cannot-determine list.

## The five-step protocol

1. **Read before computing.** `case.json`, `task.md`, every data file with a
   sha256; the reader is chosen by extension and an unreadable file is recorded
   with the reason instead of being skipped silently.
2. **Understand the table.** Each table gets a kind (`curve`, `metrics`, `matrix`,
   `log`, `empty`), an x axis, responses, grouping keys and a recorded reason for
   every decision (`source_decision_log`). A numeric column that names a level
   (`split`, `seed`, `run`, `dose`, ...) is never mistaken for a sweep axis.
3. **Summarise and detect.** Trend statements carry the interval, the fit and the
   shape counts (knee, plateau, ceiling). Every anomaly rule R01-R16 in
   `references/anomaly-rules.md` is evaluated against the published thresholds in
   `references/thresholds.md`; the rule evaluation log records what was checked,
   not only what fired.
4. **Explain with falsifiable candidates.** Causes H01-H12 are ranked by the
   published formula, each with supporting evidence pointers, contradictions,
   missing required evidence, and one discriminating measurement with a
   support/refute outcome and its confound. Ranking is per anomaly cluster as well
   as globally, so a sweep finding is never explained by a score-table cause.
5. **Say what you cannot determine.** Missing device logs, absent batch labels,
   undeclared units or bounds, unreadable files and single-replicate cells are
   listed with the measurement that would resolve them. A run with no detected
   anomaly says exactly that, and says it is not proof that the experiment was
   correct.

## What the Skill will not do

* It does not invent values, units, bounds, full scales, replicates or causes.
* It does not delete, cap or winsorise a flagged value; anomalies are flagged and kept.
* It does not present a cause as a fact: every candidate carries the measurement
  that would refute it and its residual ambiguity.
* It does not emit a re-check step without a target pointer and an accept criterion,
  and it says why a step could not be built.
* It does not treat a failed rule as a clean experiment.

## Reference material

| file | content |
|---|---|
| `references/thresholds.md` | every published constant (machine-checked against `config/thresholds.json`) |
| `references/anomaly-rules.md` | R01-R16: formula, threshold, object, false-positive guard |
| `references/cause-hypotheses.md` | H01-H12: signature, required evidence, discriminator, ranking formula |
| `references/recheck-playbook.md` | step templates, executability contract, experiment triggers |
| `references/data-shapes.md` | readers, table kinds, role inference, units, effective digits |
| `references/failure-policy.md` | statuses, degradation table, what is never done |
| `references/output-schema.md` | field-by-field `result.json` schema and contract adaptation |
| `examples/minimal-example/` | runnable **synthetic** case (not an organizer case) |

## Limits

* The Skill interprets what the supplied data support; it does not fetch external
  reference values, run the authors' original pipeline, or replace domain judgement.
* Cause ranking orders hypotheses under the evidence at hand; a different
  measurement can reorder them, which is why each one names its discriminator.
* The bundled example is synthetic and labelled as such; it is not a formal answer
  and no organizer case result is shipped with the Skill.
