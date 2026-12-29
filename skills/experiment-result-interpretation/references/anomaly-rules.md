# Anomaly rules R01-R16

Each rule has a stable id, an explicit formula, a threshold published in
`references/thresholds.md` / `config/thresholds.json`, an object it applies to, and
the false-positive guard that keeps it from firing on clean data. Every finding
written by the engine carries `rule_id`, `threshold{value, comparator,
config_path, rule_doc}`, `observed`, `deviation` (robust z, absolute delta in the
unit of the column, percent of the reference) and a `pointer` (file, sheet,
1-based spreadsheet rows, column).

Anomalies are **flagged, never removed**. No value is dropped, winsorised or
imputed to make a series cleaner; the ledger keeps the original number.

## What "not an anomaly" means

The rule evaluation log records, per rule, how many objects were checked and how
many were flagged (for example `R09 checked 36 flagged 1`). A run with zero
findings therefore states "no deviation exceeded the published thresholds on the
supplied data", which is not the same claim as "the experiment was correct"; the
cannot-determine block says so explicitly.

---

## R01 column missingness

* **Formula** `missing_rows / rows > anomaly.missing_rate_max`
* **Object** column; the first ten empty row numbers are cited.
* **Guard** an all-empty column is *also* reported (rate 1.0); it is not silently
  dropped, because "the column exists but was never filled" is itself the finding.
* **Not an anomaly** blank cells inside a comment/provenance line: comment lines are
  counted separately and never become records.

## R02 exact duplicate rows

* **Formula** count of byte-identical normalised rows (all columns, whitespace
  trimmed) `> anomaly.duplicate_rows_max`.
* **Object** the duplicate row pairs; both rows of every pair are cited.
* **Guard** a declared key column is not used here: this rule reports *exact* row
  duplicates only. Two rows that differ in one field are not duplicates.
* **Why it matters** a duplicated export block inflates n and shrinks every stated
  uncertainty.

## R03 zero-variance response

* **Formula** `sd(value) <= anomaly.zero_variance_tol` with `n >= 3`.
* **Object** column.
* **Interpretation** a stuck channel, a rounded export or a repeated value. A
  constant column cannot support any dispersion or precision statement, so all
  statements about it are downgraded to descriptive.

## R04 unit / scale conflict

* **Formula** for adjacent rows in one response column,
  `max(|a|,|b|)/min(|a|,|b|) >= anomaly.unit_scale_jump`.
* **Object** the two rows (before/after), cited by row number.
* **Guard** only *adjacent* rows are compared, so a legitimate wide range is not
  flagged; the finding names the exact factor so a 10^k unit switch is obvious.
* **Cross-source variant** two tables that report the same metric in different unit
  strings produce an entry in `input_identity.unit_conflicts_across_sources`.

## R05 non-monotone independent axis

* **Formula** `reversals / (n-1) > anomaly.axis_reversal_frac_max` inside one sweep.
* **Object** sweep (group keys) with the axis column cited.
* **Guards** (a) a level axis (`split`, `seed`, `fold`, `run`, `batch`, `dose`,
  `condition`, `sample`, ...) is never treated as a sweep, so repeated levels are
  not "reversals"; (b) an axis with fewer distinct values than `max(4, n/2)` is a
  repeated-level table, not a reversed sweep; both cases are written to the log.

## R06 saturation / clipping

* **Formula** count of points within `anomaly.saturation_tolerance_rel` of the
  sweep maximum must reach both `anomaly.saturation_repeat_min` and
  `anomaly.saturation_repeat_frac` x n.
* **Object** the sweep, rows cited.
* **Interpretation** a repeated ceiling is either instrument clipping or a genuine
  physical arrest; the cause layer decides, using `declared_range`. When the case
  declares a full scale the inventory sets `saturation_equals_full_scale`, which
  strengthens H05 (clipping) and weakens H12 (physical event).
* **Guard** a monotone ramp that touches its maximum once is not saturating.

## R07 value outside declared physical bounds

* **Formula** `value < low or value > high` for bounds supplied by the case or
  `spec.json` (`bounds: {column: [low, high]}`).
* **Object** the offending rows.
* **Guard** no bound is invented. Without a declaration the rule is not evaluated
  and the gap appears in cannot-determine ("physical bounds are not declared").

## R08 negative value where the quantity cannot be negative

* **Formula** `value < 0` for columns named in `spec.non_negative` (or in the case's
  declaration).
* **Interpretation** usually baseline offset / tare drift, which is why it is
  reported `minor` unless it is large relative to the sweep amplitude.

## R09 cohort outlier (sweep or measured cell)

* **Formula** `|x - median(cohort)| / (1.4826 * MAD(cohort)) > anomaly.cohort_z_threshold`
  where `x` is a per-object feature. Features used for sweeps: `baseline`,
  `endpoint`, `amplitude`, `slope`, `head_slope`, `tail_slope`. For measured cells:
  `cell_mean`.
* **Object** **one finding per object**, not one per feature. The strongest \|z\|
  names the object; the other deviating features are listed in
  `also_deviating_features` so the same object cannot be counted twice.
* **Guard** fewer than 4 objects -> the cohort test is declared "not informative"
  in the log instead of producing a finding; a cohort with zero dispersion
  (all identical) produces no finding.
* **Why MAD** a single gross outlier would inflate an SD and hide itself; the MAD
  based sigma does not move with the outlier.

## R10 shape deviation from the cohort

* **Formula** the sweep's shape label differs from the cohort majority, where the
  majority must cover at least 60% of the sweeps in that table.
* **Object** sweep.
* **Guard** a sweep already reported by R06 for the same object is skipped, so a
  clipped trace is not counted twice (once as ceiling, once as shape).

## R11 single-point excursion inside a sweep

* **Formula** residual against a 3-point local median, then
  `|residual| / (1.4826*MAD(residuals)) > anomaly.robust_z_threshold`; at most five
  points per sweep are reported, strongest first.
* **Guard** residuals are taken against the *local median*, so a monotone ramp or a
  smooth knee produces no residual and no false positive.

## R12 level-to-level gap beyond replicate noise

* **Formula** `(best_level_mean - worst_level_mean) / mean_within_level_sd >
  anomaly.group_gap_sigma`.
* **Object** the worst level, with the pointer to its rows.
* **Guard** when no within-level dispersion exists (one row per cell) the rule
  reports "not separated from noise" in the log and R13 takes over; a gap smaller
  than three within-level SDs is never called an anomaly.

## R13 insufficient replication

* **Formula** `replicates_per_cell < anomaly.min_replicates`, where a cell is
  `level x (other grouping keys)`. A second estimator, seed or channel on the same
  split is **not** a replicate; each cell must contain independent repeats.
* **Object** table.
* **Interpretation** descriptive only: no level or cell difference can be separated
  from run noise, and the question is added to cannot-determine.

## R14 cross-source value conflict

* **Formula** two tables share an entity key (sample/id/name) and a metric
  (same normalised column base name); `|a-b| / max(|a|,|b|,1e-12) >
  anomaly.cross_source_rel_tol`.
* **Object** the entity + metric, with both pointers.
* **Guard** at least two shared entities are required before the comparison is
  attempted; a single coincidental key match is ignored.

## R15 time/order inconsistency

* **Formula** a timestamp column (name matched as time/date/clock/elapsed/duration)
  decreases between consecutive known readings within the same series key in file order. Skip incomplete group keys; if no grouping column is identified, treat the file as one series. The diagnostic gives both source rows and the first signed time change.
* **Guard** the axis must *be* a time axis. A word-boundary match is used, so
  `displacement_mm` is not mistaken for a timestamp column (`...t_mm`).
* **Interpretation** compare both records against the acquisition log before inferring drift. A restart, clock reset or a reordered export are alternatives, not conclusions.

## R16 response column absent or unparsed

* **Formula** a declared response column yields fewer than two parseable numeric
  values, or the file that should contain it could not be read.
* **Interpretation** the run is reported `partial` for that response, and the
  question moves to cannot-determine. No value is estimated.

---

## Ordering, ids and determinism

Findings are sorted by `(severity, rule_id, file, first row, group keys, title)` and
named `A01..Ann` in that order, so the most severe finding is `A01` and a reviewer
reading top-down never meets a minor finding above a critical one. Two runs on identical input therefore produce the
same ids, and a review comment can cite `A04` unambiguously.
