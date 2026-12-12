# spec.json schema and output-contract mapping

`spec.json` is authored by the Agent under `/app/work`. It is the only place
where domain judgement is recorded; the engine derives everything numeric from it
and from the actual runs.

## spec.json

```jsonc
{
  "case_id": "…",
  "task_summary": "…",
  "methods": [
    {
      "method_id": "M01",
      "name": "Runge-Kutta 4",
      "candidate_kind": "candidate_package",
      "invoke": {
        "mode": "direct",              // "direct" imports the candidate; "adapter" calls an Agent-written wrapper
        "module": "materials/methods/rk4.py",  // relative to /input, or to /app/work for adapters
        "callable": "solve",
        "inputs": [{"name": "x", "path": "materials/data.csv", "loader": "csv"}],
        "seed": 0,
        "timeout_seconds": 120
      },
      "params": [
        {"name": "N", "value": 1000, "unit": "steps", "source_kind": "paper",
         "conflict_with": null,
         "evidence": [{"path": "materials/paper.md", "locator": "§2",
                       "excerpt": "The step count is N = 1000"}]}
      ],
      "outputs": [
        {"metric_id": "MET01", "path": "/final", "reduce": "identity"},
        {"metric_id": "MET02", "path": "/errors", "reduce": "l2",
         "reference_path": "/reference"}
      ],
      "evidence": [{"path": "materials/methods/rk4.py", "excerpt": "fourth-order"}]
    }
  ],
  "metrics": [
    {"metric_id": "MET01", "name": "final_value", "unit": "1",
     "claimed_value": 0.9428256,
     "claimed_evidence": [{"path": "materials/paper.md", "excerpt": "y(5) = 0.9428256"}],
     "tolerance": {"kind": "relative", "value": 1e-7, "source_kind": "case_declared",
                   "evidence": [{"pointer": "/tolerances/final_value", "excerpt": "relative"}]}}
  ],
  "parameters_policy": {"conflict_rule": "paper_over_code_default"},
  "materials_checklist": [
    {"item": "reference_dataset.csv", "kind": "data", "status": "missing",
     "note": "declared by the paper but not supplied",
     "evidence": [{"path": "materials/paper.md", "excerpt": "reference_dataset.csv"}]}
  ],
  "environment_claims": [
    {"field": "python", "claimed_value": "3.9",
     "evidence": [{"path": "materials/paper.md", "excerpt": "produced with Python 3.9"}]}
  ],
  "attributions": [
    {"method_id": "M02", "metric_id": "MET01", "cause": "method_inherent",
     "explanation": "…", "confidence": "moderate",
     "evidence": [{"path": "materials/methods/heun.py", "excerpt": "Second-order Heun"}]}
  ],
  "policy": {"determinism_repeats": 1, "timeout_seconds": 120, "default_tolerance": null}
}
```

Allowed `status` in `materials_checklist`: `located`, `missing`, `unclear`,
`not_required`. Evidence is always `{path|pointer, locator?, excerpt}` and the
excerpt must appear in the referenced text (whitespace-normalised,
case-insensitive).

## Output-contract field mapping

Names are matched after normalisation (lower case, letters and digits only).
The first matching synonym wins.

| substantive field | recognised contract field names |
|---|---|
| `case_id` | `case_id` |
| `status` | `status`, `state`, `run_status` |
| summary text | `summary`, `answer`, `result`, `conclusion`, `overall`, `verdict`, `report_text` |
| `methods` | `methods`, `candidates`, `algorithms`, `numerical_methods`, `method_table` |
| `parameters` | `parameters`, `params`, `hyperparameters`, `param_table`, `provenance`, `parameter_provenance` |
| `comparisons` | `comparisons`, `metrics`, `measurements`, `indicators`, `results`, `validation`, `claims`, `findings` |
| `tolerances` (derived) | `tolerances`, `tolerance_table`, `acceptance_criteria` |
| `deviations` | `deviations`, `attribution`, `attributions`, `differences`, `gap_analysis`, `deviation_analysis` |
| `environment` | `environment`, `env`, `versions`, `runtime`, `runtime_snapshot` |
| `environment_findings` | `environment_findings`, `versions_match` |
| `materials_checklist` | `materials`, `checklist`, `inventory`, `location_checklist` |
| `refusals` | `refusals`, `unsupported`, `limitations`, `not_done`, `incomplete` |
| per-method runs (derived) | `runs`, `logs`, `run_log`, `execution` |
| `evidence_matrix` | `evidence`, `evidence_matrix`, `citations` |
| `sources` | `sources`, `references`, `bibliography` |
| `uncertainty` | `uncertainty`, `uncertainties`, `caveats` |

If the case declares no contract, the documented default shape is emitted (all
substantive fields above, plus `uncertainty` and `sources`).
