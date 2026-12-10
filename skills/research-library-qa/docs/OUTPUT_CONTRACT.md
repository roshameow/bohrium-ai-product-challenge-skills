# Runtime output contract

## Required final path

`/app/output/result.json` always contains:

```json
{
  "case_id": "original case id",
  "result": {
    "<every original output_contract field>": "mapped or preserved value",
    "library_qa": {}
  },
  "evidence": {},
  "status": {"state": "success|partial|unable_to_determine|failed", "message": "..."},
  "uncertainties": [],
  "contract_mapping": {},
  "change_log": []
}
```

Organizer rubric/checklist blocks present in `case.json` are copied verbatim at top level. `result.library_qa` is the stable substantive record even when organizer field names differ.

## Substantive fields

- `summary`, `library`: counts and selected scope;
- `documents`: compact metadata/version/extraction rows;
- `inventory`, `duplicates`, `aliases`, `versions`, `coverage`;
- `answers`: one row per actual question;
- `claims`: atomic claim ledger with anchors and verified quotes;
- `refusals`: typed no-evidence records;
- `conflict_matrix`: candidate pair, decision, explanation, evidence;
- `failures`, `uncertainties`, `operations`, `validation`, `overrides`;
- `artifacts`: paths relative to `/app/output`.

## Evidence artifacts

| Path | Purpose |
|---|---|
| `evidence/inventory.json` | every discovered entry, permission, type, hash, status |
| `evidence/documents.json` | canonical documents, exact paths, metadata alternatives |
| `evidence/anchors.jsonl` | file/version/page-or-unit evidence anchors |
| `evidence/duplicates.json` | exact/probable/near duplicate decisions |
| `evidence/aliases.json` | resolved/broken/ambiguous aliases |
| `evidence/version_graph.json` | work families, edges, precedence, cycles |
| `evidence/conflict_candidates.json` | deterministic candidate generation |
| `evidence/conflict_matrix.json` | Agent adjudication |
| `evidence/claim_ledger.json` | claims, refusals, counts |
| `evidence/coverage.json` | scope and failure coverage |
| `evidence/validation.json` | assembly errors/warnings |
| `evidence/validation_report.json` | independent result recheck |
| `evidence/contract_mapping.json` | output-contract field mapping |
| `evidence/overrides.json` | accepted/rejected evidence-backed corrections |
| `evidence/audit_log.jsonl` | inventory and Agent operation records |
| `evidence/extracts/` or `extract_manifest.json` | bounded extracted text/provenance |
| `MANIFEST.json` | replay steps, fingerprints, output/work hashes |

## Anchor semantics

An anchor's locator is never stronger than the extractor:

- PDF native/OCR: `page` is a 1-based PDF page index, not a printed label;
- PPTX: structural slide number;
- DOCX/Markdown/text: paragraph/line units, page is `null`;
- CSV/XLSX: row/sheet-row units;
- OCR: confidence is retained and extraction quality is `ocr`.

## Input authoring schemas

- `schemas/answers.schema.json`
- `schemas/conflicts.schema.json`
- `schemas/overrides.schema.json`

These schemas document the Agent-authored records. Runtime validation is authoritative and additionally checks anchors, quotes, versions, blocked-path scope, and candidate-specific conflict evidence.
