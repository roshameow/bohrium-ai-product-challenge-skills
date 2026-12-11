# Runtime output contract

The case's own `output_contract` is authoritative. Preserve every field it requires. This document defines the default structure when the case does not provide a more specific schema.

## `result.json`

```json
{
  "case_id": "exact ID from /input/case.json",
  "result": {
    "summary": "source-bounded executive conclusion",
    "materials_reviewed": [
      {
        "source_id": "M1",
        "path": "/input/manuscript.pdf",
        "sha256": "hex or null with reason",
        "role": "manuscript",
        "version": "supplied version description",
        "extraction": "native|ocr|metadata_only|unavailable"
      }
    ],
    "coverage": {
      "factual_claims": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""},
      "citation_support": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""},
      "method_design": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""},
      "statistical_reporting": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""},
      "argument_chain": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""},
      "academic_norms": {"state": "complete|partial|not_assessed", "checked": 0, "notes": ""}
    },
    "findings": [],
    "checks_passed": [],
    "not_assessed": [],
    "priorities": []
  },
  "evidence": {
    "source_register": "evidence/source_register.json",
    "claim_ledger": "evidence/claim_ledger.json",
    "audit_log": "evidence/audit_log.jsonl",
    "locator_map": "evidence/locator_map.md",
    "artifacts": ["review_report.md", "change_log.md"],
    "method": "source-bound atomic-claim audit",
    "generated_at": "ISO-8601 timestamp"
  },
  "status": {
    "state": "success|partial|unable_to_determine|failed",
    "message": "why this state is accurate"
  },
  "uncertainties": [
    {
      "uncertainty_id": "U001",
      "scope": "source/claim/facet",
      "reason": "specific limitation",
      "impact": "what cannot be concluded",
      "resolution": "evidence/action required"
    }
  ],
  "change_log": [
    {
      "artifact": "review_report.md",
      "action": "created|updated",
      "description": "what changed"
    }
  ]
}
```

`status` may be a string only if the case explicitly requires a string. Otherwise use the object above.

## Finding object

All problem/verification findings must include:

- `finding_id` — unique `F###`;
- `primary_category` — one of `factual_claims`, `citation_support`, `method_design`, `statistical_reporting`, `argument_chain`, `academic_norms`;
- `secondary_categories` — array, possibly empty;
- `finding_type` — controlled term from `audit-rules.md`;
- `disposition` — `confirmed_problem`, `probable_problem`, `reporting_omission`, `needs_verification`, or `advisory`;
- `severity` — `critical`, `major`, `moderate`, `minor`, or `advisory`;
- `title`;
- `claim_ids` — one or more claim-ledger IDs;
- `manuscript_evidence` — nonempty array of `{source_id, locator, quote, extraction_quality}`;
- `comparison_evidence` — array; it may be empty only when the finding explicitly concerns missing supplied evidence;
- `reasoning`;
- `revision` — `{action, minimal_change, replacement_text, evidence_needed}`;
- `confidence` — `high`, `medium`, or `low`;
- `verification_state` — `verified`, `partially_verified`, or `unverified`.

Citation findings additionally require:

```json
"citation_support": {
  "label": "fully_supported|partially_supported|not_supported|contradicted|not_verifiable",
  "matched_components": [],
  "unmatched_components": [],
  "component_checks": [
    {
      "component": "population|design|outcome|direction|magnitude|uncertainty|time|context|modality|other",
      "manuscript_value": "what the claim asserts",
      "source_value": "what the cited source states, or null when unavailable",
      "verdict": "match|narrower|broader|different|opposite|missing_in_source|unresolved",
      "evidence_refs": ["comparison_evidence[0]"]
    }
  ]
}
```

`component_checks` is required for a citation finding unless the case contract forbids extra subfields. Include every material component, not only the failed one. The whole-claim label must follow the aggregation rules in `audit-rules.md`.

When applicable, findings also include:

```json
"source_status": {
  "checked_as_of": "YYYY-MM-DD or ISO-8601",
  "version": "preprint|accepted_manuscript|version_of_record|later_version|unknown",
  "status": "current|corrected|retracted|expression_of_concern|withdrawn|unknown",
  "status_evidence_refs": ["comparison_evidence[1]"],
  "claim_impact": "unchanged|narrowed|superseded|corrected_value|unreliable|disputed|unresolved"
},
"numeric_check": {
  "expression": "formula or comparison performed",
  "inputs": [{"name": "numerator", "value": 12, "unit": "participants"}],
  "reported": {"value": 25, "unit": "%"},
  "expected": {"value": 30, "unit": "%"},
  "basis": {
    "population": "population to which both values apply",
    "comparator": "baseline/comparison used",
    "denominator": "denominator, or 'not applicable: <reason>'"
  },
  "conversion": "required only when reported and expected units differ",
  "tolerance": "exact|rounding rule",
  "difference": "5 percentage points",
  "result": "consistent|rounding_only|mismatch|unresolved"
}
```

Do not put `fully_supported` items in `findings` unless the case specifically requests a row for every claim. Put them in `checks_passed` by default, with the claim ID, source locator and short basis.

## Evidence object

Every evidence item must use a real locator and verbatim quote:

```json
{
  "source_id": "R1",
  "locator": "source.pdf p. 4, Table 2, row X",
  "quote": "verbatim text or cell values",
  "extraction_quality": "native|ocr_verified|ocr_uncertain|manual_visual|metadata",
  "access": "local_file|publisher|crossref|pubmed|datacite|other",
  "accessed_at": "ISO-8601 timestamp for external evidence",
  "sha256": "optional hash of local snapshot"
}
```

Do not use an unquoted URL as sufficient evidence. URLs identify sources; quoted passages/records support judgments. Locators must identify a page/section/paragraph/line/table/figure/row/record or similarly reproducible target; `unknown`, a bare filename, or a home-page URL is not enough.

## Claim ledger

`evidence/claim_ledger.json` is an object:

```json
{
  "case_id": "...",
  "claims": [],
  "counts": {"total": 0, "audited": 0, "passed": 0, "findings": 0, "not_assessed": 0}
}
```

Each claim follows the structure in `SKILL.md` and includes a final disposition reference: `finding_ids`, `pass_check_id`, or `not_assessed_id`. Exactly one outcome route must be populated for each audited claim. The ledger should preserve component qualifiers and, for cited claims, the source-specific support label or unresolved state.

## Source register

`evidence/source_register.json` is an object:

```json
{
  "case_id": "...",
  "sources": [],
  "inventory_complete": true,
  "notes": []
}
```

## Audit log

Use one JSON object per line:

```json
{"time":"...","step":"extract_pdf","input":"/input/a.pdf","tool":"pdftotext","status":"success","output":"/app/work/a.txt","notes":"12 pages"}
```

Never put credentials, hidden chain-of-thought, or full private documents in the log.

## Human-readable report

`review_report.md` must contain enough quoted evidence to review the findings without guessing, while avoiding unnecessary reproduction of copyrighted/private source text. Use short excerpts and exact locators.

Recommended finding block:

```markdown
### F001 — [major] Claim is broader than the cited population

- **Disposition:** confirmed_problem
- **Manuscript:** M1, p. 6, Discussion ¶2 — “...”
- **Cited source:** R4, p. 3, Participants — “...”
- **Judgment:** partially_supported (population mismatch)
- **Why:** ...
- **Minimal repair:** ...
- **Confidence:** high; verified
```

## Status semantics

- `success`: every required deliverable exists and every required facet is complete, or any non-applicable facet is explicitly justified under the case contract.
- `partial`: a useful auditable result exists, but at least one required source, facet, or deliverable is incomplete.
- `unable_to_determine`: inputs do not permit a defensible substantive review.
- `failed`: no useful review was produced because execution failed.

A partial result is not a failure when it precisely identifies what is missing.
