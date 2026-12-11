# Executable ledger contract

This is the input contract for `scripts/screening_pipeline.py`. It is generic procedure, not a formal-case answer.

## `criteria.json`

```json
{
  "research_question": "exact question",
  "search_context": {
    "query_inputs": [],
    "scope": "finite supplied snapshot",
    "date_or_source_limits": [],
    "notes": []
  },
  "top_k": null,
  "role_order": [
    "core_direct",
    "core_partial",
    "supporting_method",
    "background_context",
    "unclear"
  ],
  "criteria": [
    {
      "criterion_id": "population",
      "kind": "requirement",
      "description": "normalized case rule",
      "decisive": true,
      "unknown_action": "pending",
      "allow_not_applicable": false,
      "allow_external_evidence": false,
      "acceptable_evidence": ["abstract", "structured"]
    }
  ]
}
```

`kind` is `requirement`, `exclusion`, or `preference`. `unknown_action` is `pending` or `pass` and governs both `unknown` and an allowed `not_applicable` value for requirement/exclusion criteria; this prevents non-applicability from bypassing a hard gate. `allow_not_applicable` defaults to false. `allow_external_evidence` defaults to false; enable it only for criteria that legitimately depend on task/policy evidence outside the paper record. `acceptable_evidence` must use `full_text`, `structured`, `abstract`, `title_metadata`, or `opinion_or_label`. Missing evidence is represented by `unknown` plus `needed`, not an evidence object. Every criterion ID must be unique. `top_k` is a non-negative integer or `null`.

## `workbook.json`

```json
{
  "records_pointer": "/candidates",
  "records": [
    {
      "source_pointer": "/candidates/0",
      "criterion_matrix": {
        "population": {
          "value": "match",
          "reason": "The abstract explicitly names the target population.",
          "evidence": [
            {
              "pointer": "/candidates/0/abstract",
              "excerpt": "exact short excerpt",
              "level": "abstract"
            }
          ]
        }
      },
      "evidence_role": "core_direct",
      "confidence": "high",
      "uncertainty": [],
      "policy_conflicts": [],
      "opinion_conflicts": [],
      "version_preference": {
        "value": 0,
        "reason": "No supported version preference."
      }
    }
  ],
  "duplicate_overrides": [],
  "run_issues": []
}
```

There must be exactly one record row for every array index. Every criterion must appear in every matrix.

Values: `match`, `mismatch`, `unknown`, `not_applicable`.

- `match`/`mismatch` require one or more evidence objects.
- Each excerpt must be exact text found at the JSON Pointer after Unicode/whitespace normalization.
- `level` is `full_text`, `structured`, `abstract`, `title_metadata`, `opinion_or_label`, or `missing`.
- Paper-fact evidence points inside the record. External task/policy evidence additionally requires `"scope":"external"`, a descriptive `source_role`, and criterion-level `allow_external_evidence=true`.
- `unknown` requires `needed` and a reason. A derived pending record also requires at least one uncertainty string.
- `opinion_conflicts` preserves supplied labels/opinions; these do not become paper facts.
- `version_preference.value` is an integer from -2 to 2. Any non-zero value requires a record-local exact status/version excerpt and reason; a bare arbitrary score is rejected.
- `run_issues` records operational incompleteness such as an inaccessible named file or failed interface. Pending literature judgments alone do not make an otherwise completed run operationally partial.

## Supported duplicate override

```json
{
  "members": ["/candidates/0", "/candidates/7"],
  "relationship": "preprint_final",
  "confidence": "high",
  "canonical": "/candidates/7",
  "evidence": [
    {
      "pointer": "/links/0/note",
      "excerpt": "exact supplied relation evidence",
      "level": "structured"
    }
  ]
}
```

Relationship values: `same_work`, `preprint_final`, `duplicate_export`, `same_version`, `other_supported`. Omit `canonical` when the case does not support a version preference. The evidence must be supplied by the case; title similarity alone is insufficient.

## Derived outputs

The pipeline, not the workbook author, computes:

- include/pending/exclude;
- hard/preference match counts;
- evidence specificity;
- duplicate families and canonical flags;
- rank key and rank;
- reconciled counts and status.

This separation prevents an unsupported hand-written verdict from bypassing the declared criteria.
