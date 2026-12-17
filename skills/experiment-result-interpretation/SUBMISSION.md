# 实验结果解释与异常分析 -- Experimental-result interpretation

## 好任务 (the task)

A finished run leaves readings, curves, spectra and device logs behind. The
researcher needs four answers: what trend do these data show, which point is
genuinely anomalous and how far from normal is it, what could have caused it and
why is that believable, and what must be re-checked or run next. The usual failure
is not "no answer" but a fluent answer that cannot be used: a trend that restates
the readings, normal wobble promoted to an anomaly, an anomaly pinned on the wrong
sample or batch, a single mechanism asserted without an exclusion step, and a
re-check written as "check the data quality".

That failure is expensive because an interpretation enters the record only if a
second person can recompute it: back to the row, back to the threshold, back to the
file version. This Skill makes that property structural instead of stylistic.

## 好作品 (the work)

One standard-library-only engine (`scripts/interpret.py`, Python 3.9+, offline,
deterministic) reads whatever the case supplies -- delimited text, `.xlsx` (zip +
XML, every sheet its own table), MATLAB level-5 arrays, JSON -- and writes
`result.json`, `REPORT.md` and `interpretation_log.json` with:

1. **Quantitative summary** with the unit of every number (a dimensionless score
   is stated as `fraction (0-1)`; an undeclared unit is stated as `not declared`),
   the measured resolution of the column, the effective digits actually supported,
   and a pointer to file/sheet/rows/column.
2. **Trend** per response: direction, the baseline/endpoint (or level) interval the
   statement rests on, the fit method, the knee (max chord distance, cross-checked
   with the second difference), plateau test, and ceiling counts. A level axis that
   names distinct objects produces descriptive dispersion instead of an invented
   slope.
3. **Anomalies** from 16 published rules (R01-R16), each finding carrying the rule,
   the threshold object (value, comparator, config path, doc anchor), the observed
   value, the deviation in robust sigma *and* in the column's unit *and* in percent,
   the object pointer, and what would overturn it. One finding per object; rules
   that could not be evaluated say why.
4. **Ranked causes** (H01-H12) scored by the published formula, with supporting
   anomaly ids, contradicting evidence, missing required evidence, and exactly one
   discriminating measurement per candidate (support outcome, refute outcome,
   confound). Ranking is per anomaly cluster as well as globally, so a sweep is
   never explained by a cause that only speaks to a score table.
5. **Executable re-check steps** (template, target pointer, command/manual lookup,
   accept criterion, what failure means, minutes) plus the templates that could not
   be built and why; and **next-round experiments** with variables, controls, n,
   discriminating outcome, acceptance, cost and risk.
6. `experimental_plan`, `evidence_and_risks`, `confirmations` (方案 / 依据与风险 /
   确认项), and a non-empty **cannot_determine** list, because the honest limits are
   part of the answer.

Guarantees that are mechanically checked: no value is imputed or deleted; a
declared contract field without evidence is `null` and forces `partial` with a
reason; every enforced constant is published in `references/thresholds.md` and a
doc-vs-config mismatch is reported as `grader_fault`; two runs produce byte-identical
artifacts.

## 好效果 (the effect, and how it is evidenced)

Same input, same permission, two conditions, both outputs recorded in `evidence/`:

* **without the Skill**: the base agent reads the same files and writes a prose
  interpretation;
* **with the Skill**: the engine output for the identical input.

The comparison is scored on a fixed rubric (five required conclusions present,
every claim locatable to rows, thresholds stated, discrimination present per cause,
cannot-determine honesty) by `tests/ab_rubric.py`, and is labelled **illustrative**:
it is one case, not an organizer whiteboard, and it is not a claim about any
official score.

## Files

The Skill is this directory: `SKILL.md`, `scripts/`, `config/thresholds.json`,
`references/`, `tests/`, and a clearly labelled synthetic example under
`examples/minimal-example/`. No organizer case, no prepared answer and no formal
test output is included.
