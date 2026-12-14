# Lean Research Library QA

A small Agent Skill for actual multi-file research-library question answering. It produces concise answers whose claims resolve to a real file, explicit version state, page/paragraph/row, source quote, and hash. It also records exact copies, aliases, permissions, extraction gaps, and explicit no-evidence refusals.

## Why this version is lean

The official runtime has 900 seconds. The main path is therefore only:

1. `prepare` — inventory, extraction, duplicate/version/alias handling, multi-file retrieval, evidence brief, and early `result.json`;
2. Agent writes a small `answers.json` containing atomic claims and anchor IDs;
3. `finalize` + `validate` — expand citations, preserve the supplied contract, and write final artifacts.

There is no persistent index service, global conflict queue, override system, multi-schema authoring burden, or requirement to review unrelated differences.

## Runtime artifacts

- `result.json`: `case_id`, all supplied output-contract fields, rubric/checklist blocks, status, uncertainties, change log, and stable `result.library_qa` content;
- `ANSWER.md`: concise source-linked answer;
- `EVIDENCE_BRIEF.md`: compact retrieval packets for the Agent;
- `evidence/inventory.json`: actual files, hashes, permissions, types, extraction status;
- `evidence/anchors.jsonl`: stable source anchors;
- `evidence/retrieval.json`: per-question multi-file hits;
- `evidence/validation.json`: final validation;
- `MANIFEST.json`: output hashes.

## Local verification

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_tests.py
python3 scripts/library_qa.py audit-package .
```

`scripts/library_qa.py validate` reports structural errors separately from content warnings, so inspecting a best-effort deliverable never turns it into a failure.

The tests simulate three realistic official-case shapes:

1. current vs superseded files, an exact duplicate, and cross-file synthesis;
2. DOCX extraction, explicit absent-evidence refusal, and an unrelated unsupported file that remains visible without incorrectly downgrading a completed case;
3. irregular output-contract names, rubric preservation, two-file corroboration, and rejection of a fabricated anchor.

## Evidence policy

- SHA-256 equality is required for exact-copy grouping.
- Filename version hints are labels only; precedence needs explicit evidence.
- Every final claim should resolve to one or more indexed anchors; an anchor that does not resolve is dropped and reported as a non-blocking review note instead of failing the case.
- Every refusal names the missing evidence and recovery action; a missing sentence is filled with a generic gap statement and reported as a note.
- Content-level imperfections in authored answers are non-blocking notes (`result.uncertainties`, `evidence/validation.json.warnings`). Only material blocking gaps, such as an unreadable or scan-only source that a question depends on, produce an honest `partial`.
- Unrelated unreadable/unsupported files remain visible as non-blocking uncertainties; only question-relevant blockers make the run partial.
- `/input` is never modified and no network access is used.

## Limits

The helper supports common text formats, PDF text, DOCX, PPTX, and XLSX, with bounded optional local PDF OCR. It validates source linkage and quote integrity, not scientific entailment; the Agent must keep claims narrow and inspect context. Encrypted, unsupported, oversized, unreadable, or empty files are reported rather than guessed.
