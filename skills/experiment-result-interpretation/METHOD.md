# Method: from readings to recomputable conclusions

This page explains the analytic choices, not the file layout. The intent is that a
reviewer can disagree with a specific decision and find the exact place it is
implemented and published.

## 1. Why the pipeline is shaped this way

The failure modes the task names are all attribution failures:

| failure | mechanism in this Skill that prevents it |
|---|---|
| a trend written as a restatement of the readings | a trend statement must carry direction, the interval (baseline/endpoint windows for sweeps, within-cell sd for level tables), the fit method and the shape counts; without them no trend item is emitted |
| normal fluctuation called an anomaly | every rule has a published threshold and a false-positive guard (MAD instead of SD, local-median residuals, level-axis detection, comparability guard for cells, one finding per object) |
| an anomaly pinned on the wrong sample/batch | every finding carries the combination of grouping keys plus 1-based row numbers and a column, and the rule acts on sweeps/cells, not on columns alone |
| a single unexcluded mechanism | candidates are scored by predicted signature, required evidence presence, specificity and contradictions; each carries the measurement that would refute it |
| "check the data quality" as a re-check | steps are built from templates that must name file/sheet/rows/column, a command or lookup, an accept criterion and what failure means; unbuildable templates are listed with the reason |

## 2. Quantitative summary

* A **sweep** (curve table) is one combination of the grouping keys. Its baseline
  is the mean of the first `trend.head_frac` of points (2..10), the endpoint the
  mean of the last `trend.tail_frac`; the change is endpoint - baseline with the
  relative change against |baseline|.
* A **measured cell** (level table) is one combination of the grouping keys, and a
  cell mean is reported with its own n and sd. Cells are never counted as
  replicates of each other.
* **Units** come from the header (`Load (N)`, `位移/mm`, `load_N`), from the case,
  or from the dimensionless rule; otherwise `not declared` and a cannot-determine
  item. Magnitudes are never silently rescaled.
* **Effective digits**: the reported number is rounded to
  `digits.significant_figures` (4) and never printed with more decimals than
  `digits.max_decimals` (6); below 1e-4 the same digits are printed in scientific
  notation. The column's own resolution (decimals present in the raw tokens) and
  its maximum significant figures are reported next to the value, so a reader can
  see whether the data even support four digits.

## 3. Trend statements

* Smoothing: centred moving average with window
  `max(min, min(max, n//divisor*2+1))` forced odd (3..21), shrinking at the edges.
* Fit: OLS of the smoothed series on x, reported with R^2; head and tail slopes are
  fitted separately on the baseline/endpoint windows.
* **Knee**: maximum perpendicular distance from the chord joining the first and
  last smoothed point (Kneedle), cross-checked with the maximum second difference;
  both coordinates are reported and the agreement flag says whether they coincide.
* **Plateau**: tail slope <= `trend.plateau_slope_ratio` x max|slope| **and** tail
  range <= `trend.plateau_amplitude_frac` x amplitude.
* **Ceiling**: a value repeated at the recorded maximum at least
  `anomaly.saturation_repeat_min` times and `anomaly.saturation_repeat_frac` of the
  points. Whether that is clipping is *decided separately*: if a declared full
  scale matches the maximum the shape is `ceiling_limited` and R06 is `major`;
  otherwise the shape is `plateau_at_maximum`, R06 is `minor`, and the question
  goes to cannot-determine. No default full scale is invented.
* **Level tables**: levels are ordered only when every level parses as a number
  *and* the dimension names a condition (split/seed/run/...). An identity dimension
  (sample/lot/subject) yields descriptive dispersion, not a slope and not a
  direction.

## 4. Anomaly detection

Rules R01-R16 (`references/anomaly-rules.md`) with thresholds from
`config/thresholds.json`. Design decisions worth knowing:

* **Robust statistics.** Cohort comparisons use median and 1.4826 x MAD, so one
  gross outlier cannot inflate the scale and hide itself.
* **Residuals, not raw values, for point spikes.** R11 subtracts a 3-point local
  median, so a ramp or a knee produces no residual and no false positive.
* **One finding per object.** R09 reports the strongest feature per sweep/cell and
  lists the other deviating features as corroboration, so one object cannot
  generate five findings and distort the cause ranking.
* **Comparability guard.** Cells are only compared when a *condition* key varies
  (channel, split, run, operator, method, dose ...). Distinct specimens are
  expected to differ; treating that as an anomaly is the classic error the task
  names. R12 likewise refuses a level gap on an identity dimension and says so in
  the log.
* **Axis hygiene.** A numeric column naming a level is never a sweep axis; a level
  axis with repeated values is not a "reversed sweep"; only a time axis can produce
  R15 (word-boundary match, so `displacement_mm` is not a timestamp).
* **Nothing is deleted.** Flagged values stay in every summary and table.

## 5. Cause ranking

Published formula (`references/cause-hypotheses.md`):

```
support_term = min(sum(severity weights of supporting anomalies), causes.support_cap)
raw = w_support*support_term - w_contradiction*contradiction_weight
    - w_missing_requirement*#missing_required_evidence + w_specificity*specificity
plausibility = max(0, raw) / max(raw)
```

* **Saturating support** stops "explains more instances of the same pattern" from
  dominating specificity and evidence gaps.
* **Context requirements and per-object context**: each anomaly is tagged
  `physical` / `computational` / `unknown` from its own table, and a candidate only
  collects support from objects of its own context (or `unknown`). That is what
  stops a configuration artefact being offered as the explanation of a soft
  specimen when the same run also contains a collapsed CV fold. The separate
  requirement flags (`computational_table` / `physical_table`) are still reported
  per candidate, and a penalised candidate is listed rather than deleted.
* **Dynamic contradictions**: a ceiling equal to the declared full scale weakens
  the physical-event candidate; a ceiling that matches no declared scale weakens
  the clipping candidate.
* **Peer contrast (exclusion from the data)**: a batch that also contains two or
  more normal objects contradicts the batch cause; a channel that also contains two
  or more normal objects contradicts the channel/instrument cause. This is the one
  exclusion argument that can be made from the delivered numbers alone, and it is
  reported as `contradicting_evidence` with `kind: peer_contrast`.
* **Cluster coverage**: anomalies are grouped by `file:family`; the ranked list is
  the union of each cluster's best candidate plus the globally best remaining ones,
  and `by_cluster` repeats the ranking locally. This is the mechanism that prevents
  explaining a sweep with a cause that only speaks to a score table.
* Every candidate carries the discriminating measurement, its support/refute
  outcomes, its confound, and a causation caution. `status` distinguishes
  `supported_by_present_data` from `plausible_unresolved`.

## 6. Re-check steps and next experiments

Steps come from templates `C-source`, `C-metadata`, `C-control`, `C-replicate`,
`C-declare`, `C-export` (`references/recheck-playbook.md`). A template that cannot
name a target is recorded in `skipped_templates` instead of being emitted vaguely.
Experiments are generated from the evidence gaps that would move the ranking, each
with variables, controls, n, discriminating outcome, acceptance criterion, cost and
risk.

## 7. Honesty machinery

* `status.sections` gives a state and reasons per section; `subscores` counts what
  is actually present (items, with_unit, with_pointer, with_criterion ...).
* `rule_evaluation_log` shows checked/flagged per rule, so "no anomaly" is a
  measured statement rather than an empty list.
* `cannot_determine` is mandatory and never empty: even a clean run records that no
  anomaly is not proof of normality.
* `validate` re-checks the structural promises and the doc-vs-config agreement;
  a mismatch is reported as `grader_fault`, not as a silent zero.

## 8. Determinism

No timestamps, no absolute paths, no unordered iteration in output; findings,
causes and steps are sorted by published keys and numbers rounded once at write
time. `validate --check-determinism` re-runs into a second directory and compares
the bytes of all three artifacts.

### Source coordinates and separate clocks

Delimited readings use 1-based physical lines (one record per line); blanks and `#` comments are not measurements. Sparse XLSX uses the worksheet row number, not the ordinal of a nonempty row. For R11 the axis and the affected channel use the same original row even after channel-specific gaps. For R15 only compare known times within the same grouping tuple in source order. A range spanning interleaved records is context: the two exact evidence pointers identify the comparison. A wrong inferred key, unrecorded reset or ambiguous column name still requires review. Multiline quoted CSV fields are outside this reader's contract.
