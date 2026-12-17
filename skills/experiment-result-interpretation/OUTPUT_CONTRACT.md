# Output contract (short form) and input contract

The field-by-field schema is in `references/output-schema.md`. This page is the
one-screen version: what comes in, what goes out, what is guaranteed.

## Input contract

| input | required | behaviour when missing/odd |
|---|---|---|
| `/input/case.json` | recommended | `case_id` falls back to `spec.case_id`, the case directory name, then `case`; the run continues |
| `output_contract` inside the case | optional | the documented default shape is written; `contract_mapping.contract_shape = "none"` |
| `/input/task.md` | optional | used only for context; no number is taken from prose |
| data files named by the case (CSV/TSV/TXT/DAT/XLSX/MAT/JSON) | at least one | no readable table -> `status = partial` with the reason; plan/cannot-determine are still produced |
| units in the header or the case | optional | `not declared` is printed and the question enters `cannot_determine` |
| declared full scale / physical bounds | optional | no default is invented; the dependent claim moves to `cannot_determine` |

## Output contract (guaranteed for every case)

```jsonc
{
  "case_id": "...",
  "status": {"state": "complete|partial", "reasons": [], "sections": {}, "subscores": {}},
  "quantitative_summary": {"items": [{"response","unit","n","baseline?","endpoint?","mean?","sd?",
                                      "delta?","relative_change?","measured_decimals",
                                      "aggregation","pointer"}]},
  "trend_analysis": {"items": [{"response","scope","direction","change_text","interval",
                                "interval_text","shape_text","fit_method","pointer"}]},
  "anomalies": {"items": [{"id","rule_id","severity","title","threshold","observed",
                           "deviation","object","evidence","verdict",
                           "what_would_change_verdict","cluster"}]},
  "possible_causes": {"items": [{"rank","id","statement","plausibility","supporting_anomalies",
                                 "supporting_evidence","contradicting_evidence",
                                 "missing_requirements","score_breakdown",
                                 "discriminating_measurement","status"}], "by_cluster": []},
  "recheck_steps": {"items": [{"id","template","action","target","how","accept_criterion",
                               "on_fail","est_minutes","linked_hypotheses"}],
                    "skipped_templates": []},
  "next_experiments": {"items": [{"id","change","rationale","variables","controls","n",
                                  "expected_outcome_discriminates","accept_criterion",
                                  "cost","risk","linked_hypotheses"}]},
  "experimental_plan": {}, "evidence_and_risks": {}, "confirmations": [],
  "cannot_determine": [], "input_identity": {}, "sources": [], "evidence_index": [],
  "uncertainty": {}, "subscores": {}, "rule_evaluation_log": [],
  "contract_mapping": {}, "source_decision_log": [], "change_records": [], "environment": {}
}
```

Plus a copy of every field the case's own contract declares (mapped by name and
coerced to the declared type).

## Guarantees

1. Every anomaly cites a threshold object (`value`, `comparator`, `config_path`,
   `rule_doc`) and an object pointer (`file`, `sheet`, `rows` 1-based, `column`).
2. Every cause cites at least one supporting anomaly and one discriminating
   measurement with `expected_if_supported`, `expected_if_refuted` and a confound.
3. Every re-check step cites a target pointer and an accept criterion.
4. `cannot_determine` is present and non-empty; a clean run states its limits.
5. A declared contract field with no evidence is `null`, named in
   `contract_mapping.unmapped_required`, and makes the run `partial` with a reason.
6. No value is imputed, deleted, capped or silently unit-converted.
7. Numbers carry a unit or the literal `not declared`, and at most
   `digits.significant_figures` significant figures.
8. Two runs on identical input produce byte-identical artifacts.

## Artifacts

| file | purpose |
|---|---|
| `/app/output/result.json` | the contract-compliant result above |
| `/app/output/REPORT.md` | the same content as a human report, every finding locatable |
| `/app/output/interpretation_log.json` | ordered engine steps, rule log, status, version |
| `/app/work/inspection.json` | what was found: files, sha256, table profiles, roles, evidence inventory |
| `/app/work/spec.json` | the (optional) author overrides actually used |
