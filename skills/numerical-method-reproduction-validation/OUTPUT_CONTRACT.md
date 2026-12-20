# spec.json schema and output-contract mapping

`spec.json` is authored by the Agent under `/app/work`. It is the only place
where domain judgement is recorded; the engine derives everything numeric from it
and from the actual runs.

## Contract shapes the engine accepts

The case's `output_contract` (or the nested synonym, see below) may be any of:

* a JSON-Schema object with `properties`;
* a `{"fields": {...}}` object or a `{"fields": [names...]}` hint;
* a JSON Schema that declares only `required` (the fields are synthesised);
* a real JSON Schema reached through `$ref` + `$defs` / `definitions`;
* a bare list of field names, or a list of `{"name": ...}` objects.

The engine reads the declared field names in every shape and never treats
`$ref`, `$defs` or `fields` as ordinary output keys.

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
         "reported_value": 1000, "reported_unit": "steps",
         "conversion": null,
         "evidence": [{"path": "materials/paper.md", "locator": "§2",
                       "excerpt": "The step count is N = 1000"}]}
      ],
      "outputs": [
        {"metric_id": "MET01", "path": "/final", "reduce": "identity"},
        {"metric_id": "MET02", "path": "/errors", "reduce": "l2",
         "reference_path": "/reference"}
      ],
      "sweeps": [
        {"sweep_id": "SW01", "param": "N", "values": [100, 200, 400, 800],
         "metric_id": "MET02", "reference": 0.0, "expected_order": 4,
         "note": "step-refinement study",
         "evidence": [{"path": "materials/paper.md", "excerpt": "fourth order"}]}
      ],
      "justification": "The paper states this scheme is used throughout.",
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
     "version": "v1.2.0", "license": "MIT", "url": "https://…",
     "commit": "b57e3f2", "requires_application": true,
     "sha256": "…declared checksum, compared with the observed file hash…",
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
  "cross_checks": [
    {"check_id": "X01", "metric_id": "MET01",
     "method_id_a": "M01", "method_id_b": "M02",
     "tolerance": {"kind": "relative", "value": 1e-3,
                   "source_kind": "case_declared", "evidence": []},
     "note": "two plausible implementations of the same quantity"}
  ],
  "policy": {"determinism_repeats": 1, "timeout_seconds": 120,
             "default_tolerance": null,
             "tolerance_factors": [0.01, 0.1, 0.5, 1.0, 2.0, 10.0, 100.0],
             "max_sweep_points": 12},
  "change_records": ["read the case and scaffolded the spec"]
}
```

Allowed `status` in `materials_checklist`: `located`, `missing`, `unclear`,
`not_required`. Optional declared provenance per row: `version`, `license`,
`url`/`source_url`, `commit`, `requires_application`, `sha256`. When the case
declares any of these for the same material, the spec value wins only if it is
present; otherwise the case's declaration is used. Evidence is always
`{path|pointer, locator?, excerpt}` and the excerpt must appear in the referenced
text (whitespace-normalised, case-insensitive); for a readable PDF the excerpt is
matched against the extracted text of a page and the matching page is recorded.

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
| `tolerance_sensitivity` (derived) | `tolerance_sensitivity`, `sensitivity`, `tolerance_analysis`, `tolerance_margin`, `margin` |
| `cross_checks` (derived) | `cross_checks`, `method_comparison`, `cross_method`, `cross_method_comparison`, `inter_method_comparison`, `agreement` |
| `convergence` (derived) | `convergence`, `convergence_study`, `order_study`, `step_size_convergence`, `orders` |
| `replay` (derived) | `replay`, `reproducibility`, `reproduce`, `replay_commands`, `commands`, `reproduction`, `rerun` |
| `change_records` (derived) | `change_records`, `change_history`, `changes`, `revision_history`, `changelog`, `decision_records`, `decision_log`, `modifications` |
| `environment` | `environment`, `env`, `versions`, `runtime`, `runtime_snapshot` |
| `environment_findings` | `environment_findings`, `versions_match` |
| `materials_checklist` | `materials`, `checklist`, `inventory`, `location_checklist` |
| `refusals` | `refusals`, `unsupported`, `limitations`, `not_done`, `incomplete` |
| per-method runs (derived) | `runs`, `logs`, `run_log`, `execution` |
| `evidence_matrix` | `evidence`, `evidence_matrix`, `citations` |
| `sources` | `sources`, `references`, `bibliography` |
| `uncertainty` | `uncertainty`, `uncertainties`, `caveats` |
| `dependencies` (declared + observed) | `dependencies`, `dependency`, `deps`, `requirements`, `packages`, `environment_dependencies`, `third_party` |
| `material_provenance` (declared + observed per material) | `material_provenance`, `materials_provenance`, `provenance_of_materials`, `material_versions`, `licenses`, `licence`, `versioned_materials` |

If the case declares no contract, the documented default shape is emitted (all
substantive fields above, plus `change_records`, `uncertainty`, `sources`,
`dependencies` and `material_provenance`).

`case.json` may also declare a `dependencies` block (`dependencies` /
`requirements` / `packages` / `depends_on`, as a list or a mapping): it is
reported as the `dependencies` field with the observed environment value and a
computed `satisfied` flag for a leading-operator numeric constraint, plus any
candidate import that is neither declared nor standard-library.

`convergence` entries report `observed_order_vs_param`,
`observed_order_vs_inverse_param`, `expected_order`, `matched_convention` and
`order_match`. `order_match` is `false` when the error *grows* with the swept
parameter (divergence is not order-p convergence) and `null` when every point
matches the reference exactly (no order is observable); it is never a false
match.
