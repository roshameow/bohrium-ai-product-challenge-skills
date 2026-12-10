# Output and Contract Adaptation Specification

## Precedence

The actual case's `output_contract` has precedence over this document. Preserve all of its fields and types. Add only fields that the contract permits. `case_id` is always retained as required by the runtime instructions.

## Contract mapping

Before writing, map each contract field to its required JSON type and meaning:

- **inline text**: place the bounded answer directly in the field;
- **object or array**: preserve the requested structure instead of serializing it as prose;
- **artifact path**: write the requested file under `/app/output` and store the correct path;
- **report/file deliverable**: make that file the substantive answer, then reference or summarize it only as the contract specifies.

`result.json` is always required by the runtime. Other artifacts are conditional:

| File | Create when |
|---|---|
| `report.md` or another named report | The task/contract requests a human-readable deliverable, or a report is the clearest primary output |
| `evidence_matrix.jsonl` | Exact source support is not already clear in the report/result or the contract requests structured evidence |
| `screening_log.jsonl` | Screening decisions and exclusions are material |
| `tool_log.jsonl` | Consequential transformations, failures, or retries must be reproduced |
| `research_state.json` | A checkpoint is useful for recovery or required by the contract |

Do not create optional files merely to satisfy this recommended format, and do not duplicate identical content across files.

## Status semantics

- `complete`: all required subquestions and output fields are addressed with accessible evidence at the requested level.
- `partial`: useful work exists, but one or more required elements are blocked, inaccessible, unsupported, or budget-limited. List each limit and impact.
- `failed`: no decision-useful result can be produced. Preserve diagnostics and any valid intermediate artifacts.

A scientifically inconclusive result can still be `complete` if the task was fully executed and the evidence is genuinely insufficient. Conversely, a fluent answer with missing required sources is `partial`.

## Provenance classes

Use explicit values wherever the contract allows:

- `source_fact`: directly supported by a source packet;
- `calculation`: computed from listed source inputs and formula;
- `bounded_inference`: reasoned interpretation, with assumptions;
- `proposal`: recommended future action, not observed evidence;
- `unknown`: cannot be determined from accessible evidence.

## Source identities

A source entry should include as available:

```json
{
  "source_id": "R01",
  "study_id": "S01",
  "title": "...",
  "authors_or_issuer": "...",
  "year": 2025,
  "doi_or_url": "...",
  "local_path": "/input/materials/paper.pdf",
  "source_type": "supplied_full_text",
  "access": "full_text",
  "used": true
}
```

Do not expose signed URLs, API keys, cookies, or private credentials.

## Claim form

```json
{
  "claim_id": "C01",
  "text": "Bounded claim with population/system, comparison, outcome, and setting.",
  "subquestion_ids": ["SQ2"],
  "evidence_ids": ["E01", "E04"],
  "opposing_evidence_ids": ["E07"],
  "epistemic_class": "source_fact",
  "confidence": "moderate",
  "confidence_reason": "Direct but limited to two settings; one unresolved conflicting result.",
  "scope": "...",
  "exceptions": ["..."]
}
```

## Evidence form

Each JSONL row should be atomic. `locator` and `quote` are required for a source-backed key claim. For tables, preserve units and identify row/column. For figures, state when values are visually estimated rather than reported. Also record the comparison/extraction fields, the inclusion or exclusion reason (or a `screening_id`), and the direction relative to the linked claim (`supports`, `opposes`, `qualifies`, or `context`). That is what makes the evidence matrix auditable rather than a second copy of the prose.

## Selection form

```json
{
  "record_id": "R01",
  "study_id": "S01",
  "source": "...",
  "duplicate_of": null,
  "access": "full_text",
  "title_abstract_decision": "include",
  "full_text_decision": "include",
  "primary_exclusion_reason": null,
  "notes": ""
}
```

## Tool log form

```json
{
  "timestamp": "2026-01-01T00:00:00Z",
  "step": "parse R01",
  "tool": "pdftotext",
  "parameters": {"input": "/input/materials/R01.pdf", "pages": "all"},
  "status": "ok|error|partial",
  "result": "text extracted; 12 pages",
  "fallback": null
}
```

Log safe, reproducible parameters; redact authentication and internal reasoning.

## Report structure

Adapt headings to the requested research product. A concise default is:

1. Direct answer and decision relevance.
2. Scope, corpus mode, and brief method.
3. Findings with inline source locators or evidence IDs.
4. Conflicts, uncertainty, limitations, and bounded gaps.
5. Conclusion with confidence and scope.
6. Source list.

Add decomposition, search/screening accounting, calculations, artifact maps, or change summaries only when relevant or requested. Prefer a complete, source-grounded answer over empty template sections.

## Contract-safe completion checklist

- Parse `result.json` after writing it.
- Compare root and nested keys against every original contract property.
- Confirm each field contains the requested kind of value: inline content, structured data, or an artifact path.
- Preserve expected arrays/objects rather than serializing them as prose.
- Do not place `NaN`, `Infinity`, comments, or trailing commas in JSON.
- Ensure paths in JSON exist under `/app/output`.
- Report empty evidence honestly as empty/unknown, not as a positive or negative finding.
- Ensure `case_id` matches the input exactly.