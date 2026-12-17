# Output schema (`result.json`)

`result.json` always carries: the case's own contract fields (see below), the five
interpretation sections, the plan/risk/confirmation blocks, the cannot-determine
list, the evidence index and the status. Field names below are the ones written by
this Skill; a case contract that declares a synonym receives a copy of the same
object under its own name.

```
result.json
├─ case_id                       string, from case.json (never invented)
├─ status
│   ├─ state                     "complete" | "partial"
│   ├─ reasons[]                 why partial / what is absent
│   ├─ sections{name:{state,reasons[]}}
│   ├─ subscores{}               per-section counts (items, with_unit, with_pointer, ...)
│   └─ definition                the rule used to derive the state
├─ quantitative_summary
│   ├─ state, reasons
│   ├─ items[]
│   │   ├─ response, unit (or "not declared"), n
│   │   ├─ baseline / endpoint / delta / relative_change      (curve cohorts)
│   │   ├─ cell / level / mean / sd / cell_median             (metric tables)
│   │   ├─ measured_decimals, max_significant_figures_in_data
│   │   ├─ aggregation      how the number was obtained, in words
│   │   └─ pointer{file,sheet,rows[],column,column_index}
│   ├─ unit_stated          "k/n summary rows carry a unit from the source header"
│   ├─ significant_figures  digits.significant_figures
│   └─ measured_resolution{response: decimals}
├─ trend_analysis
│   ├─ items[]
│   │   ├─ response, scope, direction, direction_counts
│   │   ├─ change_text      "32.17 N -> 153.5 N (+377.1%)"
│   │   ├─ interval_text / interval{...}   the band the statement rests on
│   │   ├─ shape_text      knee/plateau/ceiling counts
│   │   ├─ fit_method      the exact fit and interval used
│   │   ├─ notes[], pointer
│   └─ series_detail[]      per-sweep numbers (capped, flagged with a boolean)
├─ anomalies
│   ├─ items[]
│   │   ├─ id "A04", rule_id "R09", rule, severity, title
│   │   ├─ threshold{value, comparator, config_path, rule_doc}
│   │   ├─ observed{...}, deviation{robust_z, absolute_delta, percent_of_median, unit}
│   │   ├─ object{type, group_keys, pointer{...}}
│   │   ├─ evidence[]      pointers to the individual rows
│   │   ├─ verdict "anomalous" | "mild" | "informational"
│   │   ├─ what_would_change_verdict
│   │   ├─ cluster         file:family (used to rank causes locally)
│   │   └─ cohort{median, robust_sigma, iqr, n} (for cohort rules)
│   ├─ counts{findings, by_severity, by_rule, rules_evaluated[]}
│   └─ no_anomaly_statement  the sentence used when nothing fired
├─ possible_causes
│   ├─ items[]
│   │   ├─ rank, id "H02", family, statement, plausibility (0-1), plausibility_raw
│   │   ├─ supporting_anomalies[], supporting_evidence[] (each with pointer)
│   │   ├─ supporting_clusters[]
│   │   ├─ contradicting_evidence[]
│   │   ├─ required_evidence_present{}, missing_requirements[]
│   │   ├─ score_breakdown{weights, support_term_capped, formula}
│   │   ├─ discriminating_measurement{action, target_pointers, expected_if_supported,
│   │   │   expected_if_refuted, confound_and_residual_ambiguity, est_minutes}
│   │   ├─ causation_caution
│   │   └─ status "supported_by_present_data" | "plausible_unresolved" | "unresolved"
│   ├─ by_cluster[]         per-cluster ranking (prevents cross-object misattribution)
│   └─ ranking_rule         the published formula
├─ recheck_steps
│   ├─ items[]
│   │   ├─ id "C03", template ("C-source" ...), template_doc
│   │   ├─ action, target{pointers[], fields[]}
│   │   ├─ how{command, manual}
│   │   ├─ accept_criterion, on_fail, est_minutes, linked_hypotheses[]
│   └─ skipped_templates[]  template + anomaly + reason it could not be built
├─ next_experiments
│   └─ items[] {id, change, rationale, variables{independent,dependent,controlled},
│                controls[], n, expected_outcome_discriminates, accept_criterion,
│                cost{minutes}, risk, linked_hypotheses[]}
├─ experimental_plan        (实验方案)
│   ├─ research_question, testable_hypotheses[]
│   ├─ variables{independent,dependent,controlled,grouping_keys}
│   ├─ controls[], steps[], parameters{}, resources{}
│   ├─ acceptance_criteria[]
│   └─ responses_analysed[]
├─ evidence_and_risks       (依据与风险)
│   ├─ sources[] {id, file, sha256, tables, readable}
│   ├─ assumptions[]
│   ├─ risks[] {risk, why, mitigation}
│   └─ anomaly_handling[]
├─ confirmations[]          (确认项) {type: safety|equipment|ethics|expert, item,
│                            needed_before, status, why}
├─ cannot_determine[]       {question, why_not_determinable, missing_evidence,
│                            resolution_measurement, minimal_cost_minutes,
│                            answerable_from_this_run}
├─ sources[]                file-level provenance with sha256
├─ evidence_index[]         {id "E07", kind, pointer, why} -- every citation in one list
├─ input_identity
│   ├─ files[] {file, sha256, tables, readable, reason}
│   ├─ tables[] {name, file, sheet, rows, columns, kind, header_row, units, decimals,
│   │             comment_lines, truncated, role_confidence, unit_conflicts[]}
│   ├─ skipped[]
│   └─ unit_conflicts_across_sources[]
├─ uncertainty              dispersion_estimated, measured_resolution_per_response,
│                           significant_figures_reported, unreadable_inputs,
│                           could_not_measure[], level
├─ subscores                per-section counts (also inside status)
├─ rule_evaluation_log[]    {rule_id, rule, checked, flagged, scope, note}
├─ contract_mapping         {contract_path, contract_shape, declared_fields,
│                            mapped_fields[], unmapped_required[], policy}
├─ source_decision_log[]    every inference decision and the reason for it
├─ change_records[]         what was decided about reading/roles/thresholds
└─ environment              runtime, entry point, engine version, offline flag
```

## Contract adaptation

The engine searches the case for a contract under `output_contract`,
`output_schema`, `result_contract`, `result_schema`, `contract`, `expected_output`,
`output_format`, `output_contract_fields`, `required_outputs`, `result_fields`
(any depth, case-insensitive). Accepted shapes:

```jsonc
"output_contract": {"required": ["anomalies"], "properties": {"anomalies": {"type": "array"}}}
"output_contract": ["quantitative_summary", "anomalies", "status"]
"output_contract": [{"field": "causes", "type": "array", "required": true}]
"output_contract": "summary, anomalies, causes"      // comma/newline separated text
```

Each declared field is mapped by normalised name (English and Chinese synonyms, e.g.
`趋势/trend`, `异常点/anomalies`, `可能原因/causes`, `复核步骤/recheck`,
`后续实验建议/next_experiments`, `实验方案/plan`, `依据与风险/evidence_and_risks`,
`确认项/confirmations`, `无法判断/cannot_determine`) onto the block above, then
coerced to the declared type. An unmappable required field is written as `null`,
named in `contract_mapping.unmapped_required`, and makes the run `partial` with an
explicit reason.

## Determinism

No timestamps, no absolute paths, no iteration over unordered sets. Findings,
causes and steps are sorted by published keys, numbers are rounded to
`digits.significant_figures`, and two runs on identical input produce byte-identical
`result.json`, `interpretation_log.json` and `REPORT.md`.
