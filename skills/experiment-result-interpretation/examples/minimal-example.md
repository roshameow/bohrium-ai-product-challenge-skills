# Minimal call example (illustrative, synthetic)

> **This is an example, not a case result.** The data live in
> `examples/minimal-example/data/` and were generated for this document. They are
> not an organizer case, not a formal answer and not a benchmark score. The output
> below is abridged; run the command to get the full file.

## Input

```
examples/minimal-example/
├─ case.json          # case_id, question, declared range, output_contract
├─ task.md            # what the case asks for
└─ data/
   ├─ bending_traces.csv   # 6 sweeps x 12 points, columns sample,batch,channel,displacement_mm,load_N
   └─ split_scores.csv     # 5 splits x 2 estimators, columns split,estimator,seed,accuracy,f1_macro
```

```bash
python3 scripts/interpret.py analyze \
  --input examples/minimal-example \
  --work  /tmp/example-work \
  --output /tmp/example-output
```

Exit code 0; three artifacts written. The console prints a status object:

```json
{
  "status": "complete",
  "case_id": "example-synthetic",
  "sections": {"summary": "present", "trend": "present", "anomalies": "present",
               "causes": "present", "recheck": "present",
               "next_experiments": "present", "cannot_determine": "present"},
  "reasons": []
}
```

## Abridged output (`/tmp/example-output/result.json`)

```jsonc
{
  "case_id": "example-synthetic",
  "status": {"state": "complete", "reasons": []},

  "quantitative_summary": {"items": [
    {"response": "load_N", "unit": "N", "n": 6,
     "baseline": 32.17, "endpoint": 153.5, "delta": 121.3, "relative_change": 3.771,
     "measured_decimals": 2, "aggregation": "median over 6 sweep(s)",
     "pointer": {"file": "data/bending_traces.csv", "rows": [3, 74], "column": "load_N"}},
    {"response": "accuracy", "unit": "fraction (0-1)", "n": 1,
     "cell": "estimator=linear_svm / seed=1 / split=5", "mean": 0.6444,
     "relative_change": -0.3333,
     "pointer": {"file": "data/split_scores.csv", "rows": [10, 10], "column": "accuracy"}}
  ]},

  "trend_analysis": {"items": [
    {"response": "load_N", "scope": "cohort of 6 sweep(s) in bending_traces.csv",
     "direction": "rising", "change_text": "32.17 N -> 153.5 N (+377.1%)",
     "interval_text": "cohort band = median ± robust sigma",
     "interval": {"median": 153.5, "robust_sigma": 4.34, "lower": 149.2, "upper": 157.8},
     "shape_text": "0/6 plateau, 6/6 show a knee, 1/6 at ceiling",
     "fit_method": "OLS on 3-point centered moving average; R^2 against the smoothed series"},
    {"response": "accuracy", "scope": "split_scores.csv across split (condition dimension)",
     "direction": "falling", "change_text": "0.8111 (worst 5) -> 0.9834 (best 4)",
     "interval_text": "within-level sd = 0.05596; gap/sd = 3.08",
     "fit_method": "OLS of level mean against level order (0..n-1)"}
  ]},

  "anomalies": {"items": [
    {"id": "A04", "rule_id": "R06", "severity": "major",
     "title": "'load_N' repeats its maximum value 3 times (25.0% of points) at the declared full scale",
     "threshold": {"value": 3, "comparator": ">=",
                   "config_path": "config/thresholds.json#anomaly.saturation_repeat_min",
                   "rule_doc": "references/anomaly-rules.md#R06"},
     "observed": {"repeat_count": 3, "fraction_of_points": 0.25, "maximum": 152.3},
     "deviation": {"repeat_count": 3},
     "object": {"type": "sweep", "group_keys": {"sample": "S06", "batch": "B2", "channel": "CH1"},
                "pointer": {"file": "data/bending_traces.csv", "rows": [63, 74],
                            "column": "load_N", "column_index": 5}},
     "verdict": "anomalous"},
    {"id": "A01", "rule_id": "R09", "severity": "critical",
     "title": "batch=B2 / channel=CH2 / sample=S05: 'load_N' is -12.6 sigma from the cohort median on 'endpoint'",
     "threshold": {"value": 3.5, "comparator": ">",
                   "config_path": "config/thresholds.json#anomaly.cohort_z_threshold"},
     "observed": {"feature": "endpoint", "value": 98.6, "cohort_median": 153.5,
                  "cohort_robust_sigma": 4.342, "unit": "N"},
     "deviation": {"robust_z": -12.65, "absolute_delta": -54.9, "percent_of_median": -35.8,
                   "unit": "N"},
     "object": {"type": "sweep", "group_keys": {"sample": "S05", "batch": "B2", "channel": "CH2"},
                "pointer": {"file": "data/bending_traces.csv", "rows": [51, 62]}}}
  ]},

  "possible_causes": {"items": [
    {"rank": 1, "id": "H10", "plausibility": 1.0,
     "statement": "Analysis/estimator configuration effect: seed, split construction, ...",
     "supporting_anomalies": ["A05", "A06", "A02", "A03"],
     "discriminating_measurement": {
       "action": "Re-run the same estimator/split with a fixed seed and preprocessing fitted "
                 "inside each training fold, then report the per-fold score with its spread.",
       "expected_if_supported": "The gap changes or disappears once preprocessing is fold-local "
                                "and seeds are fixed.",
       "expected_if_refuted": "The gap and its sign stay the same after the fix.",
       "confound_and_residual_ambiguity": "With few folds the score spread is large, so a "
                                          "surviving gap may still be within seed noise."}}
  ]},

  "recheck_steps": {"items": [
    {"id": "C01", "template": "C-source",
     "action": "Re-read data/bending_traces.csv rows 51-62 for A02 and compare it with the raw "
               "instrument export of the same run.",
     "target": {"pointers": [{"file": "data/bending_traces.csv", "rows": [51, 62],
                              "column": "load_N"}], "fields": ["load_N"]},
     "accept_criterion": "Delivered value equals the raw export within ±1 unit in the last "
                         "recorded digit (2 decimals).",
     "on_fail": "A mismatch means the delivered table is not the acquisition record (H06).",
     "est_minutes": 30}
  ]},

  "cannot_determine": [
    {"question": "Did the measurement system drift over the run series?",
     "why_not_determinable": "No device/instrument log or ordering metadata was supplied.",
     "missing_evidence": "instrument channel, session, tare/zero and calibration records",
     "resolution_measurement": "Bracket the next session with a control specimen measured before "
                               "and after the runs and log temperature with each run.",
     "minimal_cost_minutes": 120}
  ]
}
```

The full run has 11 re-check steps and 3 cannot-determine entries; the file also
contains `trend_analysis.series_detail` (per-sweep numbers),
`possible_causes.by_cluster`, `recheck_steps.skipped_templates`,
`next_experiments`, `experimental_plan`, `evidence_and_risks`, `confirmations`,
`evidence_index`, `rule_evaluation_log`, `source_decision_log` and
`contract_mapping`.

## Reading it

* `A04` is a ceiling: three points sit exactly at 152.3 N, which **is** the
  declared full scale in `case.json`, so the shape is `ceiling_limited` and the
  finding is `major` rather than an ambiguous plateau.
* `A01` (the most severe finding, cited first because findings are ordered by
  severity) is bound to `batch=B2 / channel=CH2 / sample=S05` and cited as rows 51-62;
  the deviation is given as -12.6 robust sigma **and** -54.9 N **and** -35.8% of the
  cohort median, because those three answer different questions.
* The top candidate is the computational one because the largest deviations live in
  the score table; the sweep findings are ranked separately under
  `possible_causes.by_cluster`, so the sweep is not explained by a cause that only
  concerns the score table.
* The absence of a device log is not filled with an assumption: it is a
  cannot-determine entry with the measurement that would settle it.

A second person can recompute every number above: the file, the row range, the
column and the threshold are all printed.
