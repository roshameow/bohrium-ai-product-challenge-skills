# Failure policy: what happens when the evidence is missing

The Skill is built so that a bad input never yields an empty result and never
yields an invented one. There is no fail-closed path: the run always writes
`result.json`, `REPORT.md` and `interpretation_log.json`, and the honest limits
are inside the result rather than in an error message that discards the work.

## Statuses

| where | value | meaning |
|---|---|---|
| `status.state` | `complete` | every declared section was filled from measured evidence and no contract field is unmapped |
| `status.state` | `partial` | at least one section is thin/absent, the input had no readable table, or a contract field had no evidence; every reason is listed in `status.reasons` |
| `status.sections.<name>.state` | `present` / `thin` / `absent` | per-section verdict with its own reasons |
| a single question | `cannot_determine[]` entry | the question, why it cannot be answered from this evidence, what is missing, and the minimal measurement that would answer it |

`partial` is never a silent zero: the sections that *did* produce content stay in
`result.json` and carry their subscores, so a reader can see exactly which part is
thin (`subscores.anomalies.with_pointer`, `subscores.recheck.with_criterion`, ...).

## Situation -> behaviour

| situation | behaviour |
|---|---|
| no `case.json` | case_id falls back to `spec.case_id`, the case directory name, then `case`; the run continues |
| no `output_contract` | the documented default shape is written (all native sections); `contract_mapping.contract_shape = "none"` |
| contract declares a field with no evidence | field written as `null`, named in `contract_mapping.unmapped_required`, status becomes `partial` with that reason |
| contract declares a field that maps to a block | block copied and coerced to the declared type (string/number/integer/boolean/array/object) |
| a file is unreadable (binary/xls/HDF5/corrupt) | recorded in `input_identity.files[].reason`, named in cannot-determine, `C-export` re-check step built; other files still analysed |
| a table has a header but no rows | reported as `empty`; no trend/anomaly claim is made about it |
| one sweep raises an exception in feature extraction | that sweep is skipped, the reason is written to `source_decision_log`, the rest continues |
| no numeric response column | summary/trend sections are `thin` with the reason; anomalies/plan/cannot-determine still produced |
| fewer than 4 objects in a cohort | cohort rule declares "not informative" in the rule log instead of firing |
| one row per measured cell | R13 fires (`informational`), the replication gap enters cannot-determine, and no dispersion is claimed |
| units missing | column reported as `not declared`, cannot-determine entry created; no conversion is invented |
| the same metric appears in two units | `unit_conflicts_across_sources` entry; the two sources are never merged |
| a value is saturated, duplicated or non-monotone | flagged with its rule + threshold and **kept**; nothing is deleted or winsorised |
| two findings contradict each other (e.g. one says level 5 is low, another says the level-5 cell is not separated) | both are kept; `possible_causes.by_cluster` ranks causes per cluster; the cannot-determine block names the unresolved question |
| `spec.json` is wrong (bad column name, impossible bound) | the override is recorded in `source_decision_log`; a column that does not exist simply produces no matching finding, and the run continues |
| runtime is Python 3.9 (older stdlib) | no f-strings-in-format tricks, no `match`, no third-party import; the code targets 3.9+ |

## What the Skill never does

* It never imputes, interpolates, deletes or caps a measurement.
* It never converts a unit silently; a conversion must be declared in `spec.json`
  and is then reported.
* It never prints a number with more precision than the source carries, and never
  omits the unit of a quantity.
* It never states a cause as fact, and never lists a cause without a measurement
  that would refute it.
* It never emits a re-check step without a pointer and an accept criterion.
* It never turns a missing declaration into a default value (`full scale = maximum
  observed`, `LOD = 0`, ...).
* It never claims that "no anomaly" means "the experiment was correct".

## Recovery

Any run can be replayed: `result.json` + `interpretation_log.json` +
`input_identity` (file sha256) + the published thresholds are enough to recompute
every number. If a later input changes, re-run:

```bash
python3 /skills/weekly-skill/scripts/interpret.py analyze \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/interpret.py validate \
  --input /input --work /app/work --output /app/output --check-determinism
```

`validate --check-determinism` re-runs into a second directory and compares the
bytes of `result.json`, `interpretation_log.json` and `REPORT.md`.
