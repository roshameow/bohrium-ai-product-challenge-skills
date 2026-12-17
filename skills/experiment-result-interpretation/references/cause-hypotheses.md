# Cause candidates H01-H12, ranking and discrimination

A candidate cause is only listed when at least one detected anomaly is inside its
signature. Each list entry carries: supporting evidence (anomaly ids with their
pointers), contradicting evidence, required evidence that is present or absent,
a plausibility score with its breakdown, and **one** discriminating measurement
with the outcome that would support it, the outcome that would refute it, and the
confound that would make the result uninterpretable.

## Ranking formula (published)

```
support_term      = min(sum(severity weight of supporting anomalies), causes.support_cap)
raw               = causes.weight_support * support_term
                  - causes.weight_contradiction * sum(severity weight of contradictions)
                  - causes.weight_missing_requirement * (number of required evidence items absent)
                  + causes.weight_specificity * specificity
plausibility      = max(0, raw) / max(raw over all candidates)
```

Severity weights: critical 1.0, major 0.7, minor/mild 0.4, informational 0.2.
Because the support term saturates at `support_cap`, a cause does not win by
explaining a fourth instance of the same pattern; specificity and missing evidence
decide. Deterministic tie-break: higher plausibility, then higher specificity, then
candidate id.

**Every cluster keeps a candidate.** Anomalies are grouped into clusters
(`file:cohort|shape|level|integrity|bounds|dispersion`). The ranked list is the
union of the best candidate of each cluster plus the globally best remaining
candidates, so a finding can never be left without any candidate cause. The
`possible_causes.by_cluster` view repeats the ranking inside each cluster, which is
what prevents the classic attribution error of explaining a sweep anomaly with a
cause that only speaks to the score table.

## The twelve candidates

| id | family | context | statement (short) | signature (rules it explains) | required evidence | specificity |
|---|---|---|---|---|---|---|
| H01 | specimen | physical | genuine specimen-to-specimen variability | R09, R10, R12 | – | 0.50 |
| H02 | fixture/mechanics | physical | mounting, gripping or alignment fault (grip slip, seating, off-axis load) | R09, R10, R11, R05 | – | 0.80 |
| H03 | instrument | physical | channel drift / calibration offset between runs | R09, R12, R11, R08 | device log | 0.75 |
| H04 | unit/gain | any | unit or channel-gain error in one source | R04, R14 | – | 0.95 |
| H05 | instrument/saturation | physical | sensor or acquisition clipping at full scale | R06 | declared range | 0.90 |
| H06 | pipeline | any | export/processing artefact: row order, rounding, duplicated block, re-sorted axis | R02, R05, R15, R11, R01 | – | 0.85 |
| H07 | material/batch | physical | batch or lot difference of the material | R12, R09, R07 | batch labels | 0.80 |
| H08 | operator/protocol | physical | operator, protocol or setup deviation | R12, R09, R10 | operator/protocol log | 0.75 |
| H09 | environment | physical | temperature/humidity/power/vibration drift over the session | R09, R12, R11, R03 | environmental log | 0.70 |
| H10 | computational config | computational | seed, split construction, preprocessing fitted on all data, class imbalance, metric mismatch | R12, R14, R09, R03 | – | 0.85 |
| H11 | sampling | physical | sampling interval or engineered range too coarse to resolve the feature | R11, R06, R10, R05 | – | 0.60 |
| H12 | physical event | physical | a real physical event (yield, damage, phase change, convergence) **is** the deviation | R10, R09, R12, R16 | independent channel | 0.55 |

### Context: a cause only explains objects it could have affected

Every detected anomaly is tagged with the context of the object it belongs to
(`physical` for a sweep table, `computational` for a level/score table, `unknown`
otherwise). A candidate with a context only collects support from anomalies of that
context (plus `unknown`), so a configuration artefact cannot be offered as the
explanation of a soft bending specimen, and a mounting fault cannot explain a
collapsed cross-validation fold. Candidates with context `any` (unit/gain, pipeline)
apply to both. The tag and its effect are visible per candidate in
`required_evidence_present` and per object in `possible_causes.by_cluster`.

`H99 unmodelled` is emitted when no template matches; it asserts no cause and sends
the question to the cannot-determine block.

## Exclusion evidence (peer contrast)

Beyond the static signatures, the engine derives one exclusion from the delivered
data itself: **a grouping key cannot explain a flag whose peers are normal.**

* For every cohort finding it collects the other objects that share each of its
  grouping-key values. If two or more of those peers sit inside the cohort band:
  * a batch/lot/supplier/grade/charge/grade key becomes a **contradiction for H07**
    ("N peers share batch=X and stay inside the cohort band, so the flag is not a
    property of that group");
  * a channel/site/lab/instrument/device/sensor key becomes a **contradiction for
    H03** ("N peers were measured on channel=Y and stay inside the cohort band, so a
    channel/instrument offset cannot explain the flag").
* The contradiction is weighted by the finding's severity and listed in the
  candidate's `contradicting_evidence` with its `kind` (`peer_contrast`), so the
  reader sees the exclusion argument, not just its consequence for the rank.

On the shipped example this is visible: the gross sweep outlier shares batch B2 with
three normal sweeps, so H07 carries that peer contrast and drops out of the top
candidates while H02 (the same specimen, mounting fault) stays first in the sweep
cluster.

## Dynamic contradictions

Beyond the static signatures, two data-driven contradictions are evaluated:

* **H05 weakened** when a detected ceiling does **not** equal the declared full
  scale (`saturation_equals_full_scale == false`): the flat top is then not
  explained by clipping alone.
* **H12 weakened** when a detected ceiling **does** equal the declared full scale:
  the flat top is at least partly censored and cannot be read as a physical arrest.

## Discriminating measurement (why each candidate is falsifiable)

| id | the measurement that decides it |
|---|---|
| H01 | re-measure the flagged object a second time together with one cohort member, same session/channel/operator: reproduces (object differs) vs collapses into the cohort band |
| H02 | de-mount and re-mount **the same** specimen, repeat the sweep, compare early slope and offset |
| H03 | measure a control/reference standard at the start and end of the series and plot the flags against acquisition order |
| H04 | recompute the ratio between the two sources per entity: one constant round factor (unit error) vs a scattered ratio (physical) |
| H05 | compare the repeated ceiling with the declared full scale, then re-run one flagged sweep at reduced load/range/gain |
| H06 | diff the delivered table against the raw acquisition export row by row (order, count, digits, values) |
| H07 | group flags by recorded batch/lot, then measure one fresh specimen from the implicated batch on the same day/instrument |
| H08 | cross-tabulate flags with operator/protocol version, then have a second operator repeat two flagged and two unflagged runs |
| H09 | regress residuals on the logged temperature/humidity, then repeat inside a controlled window |
| H10 | re-run with a fixed seed and preprocessing fitted inside each training fold; compare per-fold scores and their spread |
| H11 | re-acquire one flagged and one unflagged sweep at 5-10x the sampling rate over the same range |
| H12 | corroborate the feature coordinate with an independent channel (acoustic emission, second sensor, microscopy, loss vs epoch) |

## What this layer refuses to do

* It never names a single cause as fact. The top candidate is a **ranking under
  stated evidence**, and the discriminating measurement is what moves it.
* It never ranks a cause above a cause that the data support equally: a tie is
  broken deterministically and reported with the same plausibility.
* It never uses correlation as causation: each candidate carries
  `causation_caution`, and the confound of its own discriminator is written down.
* It never hides a missing requirement: a candidate that needs a device log it does
  not have is listed, penalised, and marked `plausible_unresolved`.
