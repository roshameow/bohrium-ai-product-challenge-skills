# Field Dictionary and Schemas

All definitions below are version 1.0.0 of `nanopublication-evidence`.
The binding contract is exact: a quote matches only if it is a unique Unicode
substring of a block's `text` in the same `source_id` and `version`.

## 1. Normalized case index (`work/case_index.json`)

```json
{
  "schema_version": "1.0.0",
  "case_id": "string from input; never invented",
  "synthetic": false,
  "input_keys": ["keys seen in case.json"],
  "output_contract": "verbatim contract from input if present",
  "task_excerpt": "first 4000 chars of task text, informational",
  "sources": [
    {
      "source_id": "stable id",
      "version": "v1 or unversioned (warning emitted if absent)",
      "metadata": {"title": "...", "authors": ["..."], "year": 2024, "doi": null, "url": null},
      "missing_metadata_fields": ["doi", "url"],
      "metadata_verification": "copied_from_input_unverified",
      "ingestion": {"status": "ok|no_text_layer|missing_file|unreadable|empty_material", "method": "inline_blocks|inline_pages|inline_text|text_file:...|pdf_text_layer(pdftotext -layout)"},
      "blocks": [{"locator": "p2¶1", "text": "exact block text"}]
    }
  ],
  "ingestion_warnings": []
}
```

- `locator` must be unique within a source version. Evidence positions are
  reported as `locator` plus `[start, end)` offsets **into `blocks[].text`**
  (Python Unicode code-point indices; `end` is exclusive).
- Inline JSON blocks are preserved. Plain text is split on blank lines. PDF
  text uses `pdftotext -layout`, then each paragraph collapses internal
  whitespace to single spaces; quotes must match that prepared text exactly.
- Missing `title`/`authors`/`year` are listed in `missing_metadata_fields` and
  are never filled with guesses. Metadata copied from input is unverified
  against external registries (no network use).

## 2. Assertion draft (`work/assertions.json`)

```json
{
  "case_id": "must equal input case_id",
  "summary": "optional factual summary; generated if omitted",
  "synthetic": false,
  "contract_values": {"any_contract_field_not_generated": "value"},
  "assertions": [
    {
      "assertion_id": "a01",
      "claim": "one checkable proposition",
      "subject": "entity/group/condition",
      "predicate": "relation or change with direction",
      "object": "target entity or null",
      "polarity": "affirmative|negative|uncertain",
      "claim_type": "controlled value, see section 4",
      "epistemic_type": "direct_report|inference|unresolved",
      "premises": ["assertion_id list, required for inference"],
      "qualifiers": [
        {"kind": "timepoint", "text": "at 2 h", "quote": "at 2 h", "locator": "p2¶1"}
      ],
      "evidence": [
        {"evidence_id": "e01", "source_id": "s1", "version": "v1",
         "quote": "exact substring", "locator": "p2¶1", "role": "primary",
         "note": "optional"}
      ],
      "support": {
        "relation": "supported|partially_supported|contradicted|not_supported|unclear",
        "rationale": "why the quote does or does not support the claim",
        "needs_human_review": false
      },
      "uncertainty": ["explicit caveats, optional"]
    }
  ],
  "unresolved": [
    {"unresolved_id": "u1", "assertion_ids": ["a12"], "issue": "...", "needed": "what would resolve it"}
  ]
}
```

Field rules:

- `claim` must not bundle independent propositions; the script flags
  multi-sentence claims (`compound_claim_suspect`) but never auto-splits.
- `subject` / `predicate` / `object` keep relation direction inspectable.
- `polarity` preserves negation and hedging (`negative`, `uncertain`).
- Qualifiers are verbatim quotes tied to the same source version as the
  assertion's evidence context unless explicitly overridden with
  `source_id`/`version`. Every qualifier quote is bound with `bind.py`.
- `evidence.role`: `primary` (direct support), `supporting` (secondary),
  `contradicting` (used for contradicted claims), `qualifier` (reserved).
- For `supported`/`partially_supported`, at least one located `primary`
  evidence is required (for inferences: located primary/supporting evidence
  plus premises). For `contradicted`, at least one located `contradicting`
  evidence is required.
- For `inference`, `premises` must be non-empty and reference existing
  assertions marked `supported`/`partially_supported`.
- For supported assertions, all qualifiers must be located; otherwise an error
  is recorded.

## 3. Exported result (`/app/output/result.json`)

Top-level fields:

| Field | Meaning |
|---|---|
| `case_id` | Exact input case ID; mismatch with draft is fatal |
| `status` / `run_status` | `success`, `partial` or `failed` |
| `summary` | Agent summary or generated factual count summary |
| `synthetic` | Mirrors input/synthetic marker; never claim platform case if true |
| `sources` | Source metadata, missing fields, ingestion status and block count (no full text duplicated) |
| `assertions` | Validated assertion records with `outcome`, `binding_summary`, `issues` |
| `evidence` | Flat list of every evidence item with binding status, locator, offsets, diagnostics |
| `edges` | `inference_premise` edges from premises to derived assertions |
| `unresolved` | Explicit unresolved items plus auto-entries for non-resolved assertions |
| `issues` | Per-assertion errors/warnings with codes |
| `fatal_errors` | Schema/contract failures that make the run `failed` |
| `review_flags` | Non-authoritative manual-review hints (e.g. numeric presence) |
| `contract` | Shape, required fields, missing fields, applied contract values |
| `nanopublication` | Local draft ID and state; never registered/published |
| `provenance` | Generator version, binding contract description, semantic verification note |

Assertion `outcome` values: `resolved`, `resolved_rejected` (contradicted with
located contradicting evidence), `needs_fix` (has error issues), `unresolved`.

Evidence record fields: `evidence_id`, `assertion_id`, `role`, `source_id`,
`version`, `quote`, `locator_hint`, `status`, `semantic_support_verified_by_script`
(always `false`), and when located `locator`, `start`, `end`; plus optional
`diagnostics` (`same_version_locations`,
`quote_present_in_other_versions_not_accepted`).

## 4. Controlled vocabularies (`vocab/controlled_vocab.json`)

- `claim_types`: `measurement`, `observation`, `comparison`,
  `negative_finding`, `method`, `condition`, `limitation`, `hypothesis`,
  `synthesis_inference`, `scope_statement`
- `polarities`: `affirmative`, `negative`, `uncertain`
- `epistemic_types`: `direct_report`, `inference`, `unresolved`
- `support_relations`: `supported`, `partially_supported`, `contradicted`,
  `not_supported`, `unclear`
- `evidence_roles`: `primary`, `supporting`, `contradicting`, `qualifier`
- `qualifier_kinds`: `timepoint`, `condition`, `population`, `sample`,
  `comparator`, `temperature`, `dose`, `location`, `scope`, `unit`, `other`
- `binding_statuses`: `located`, `quote_missing`, `ambiguous`, `empty_quote`,
  `source_missing`

## 5. Diagnostic and issue codes

Binding diagnostics (never accepted as evidence): `same_version_locations`,
`quote_present_in_other_versions_not_accepted`.

Issue codes include: `evidence_quote_missing`, `evidence_ambiguous`,
`evidence_empty_quote`, `evidence_source_missing`, `evidence_required`,
`evidence_not_list`, `invalid_evidence_role`, `support_policy_violation`,
`contradiction_policy_violation`, `qualifier_not_located`,
`invalid_qualifier_kind`, `inference_missing_premises`,
`inference_evidence_missing`, `premise_not_found`, `premise_not_supported`,
`invalid_claim_type`, `invalid_polarity`, `invalid_epistemic_type`,
`missing_claim`, `missing_subject`, `missing_predicate`,
`missing_support_rationale`, `invalid_support_relation`,
`duplicate_assertion_id`, `case_id_mismatch`, `contract_fields_missing`.
Review flags: `compound_claim_suspect`, `number_not_in_located_text`
(non-authoritative; manual verification required).

## 6. Local nanopublication shape (`nanopub.json`)

`state` is always `local_draft_not_registered`; `registration_claim` is
`none; no DOI/pubkey/registry publication is asserted`. Named graphs:
`assertion_graph` (assertions + inference edges), `evidence_graph` (evidence
with location and semantics boundary), `provenance_graph` (generator, sources,
unresolved). `id` is `urn:nanopub:local:<sha256 prefix>`, derived from content
for local reference only. It is **not** a published nanopublication.
