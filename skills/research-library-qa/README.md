# Lean Research Library QA

A small Agent Skill for actual multi-file research-library question answering. It produces concise answers whose claims resolve to a real file, explicit version state, page/paragraph/row, source quote, and hash. It also records exact copies, aliases, permissions, extraction gaps, and explicit no-evidence refusals.

## Why this version is lean

The official runtime has 900 seconds. The main path is therefore only:

1. `prepare` — inventory, extraction, supplied/document metadata, duplicate/version/alias handling, multi-file retrieval, evidence brief, and early `result.json`;
2. Agent writes a small `answers.json` containing atomic claims and anchor IDs;
3. `finalize` + `validate` — expand citations, preserve the supplied contract, and write final artifacts.

There is no persistent index service, global conflict queue, override system, multi-schema authoring burden, or requirement to review unrelated differences.

## Runtime artifacts

- `result.json`: `case_id`, all supplied output-contract fields, rubric/checklist blocks, status, uncertainties, change log, and stable `result.library_qa` content;
- `ANSWER.md`: concise source-linked answer;
- `EVIDENCE_BRIEF.md`: compact retrieval packets plus a supplied/document-metadata section for the Agent;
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

The tests simulate five realistic official-case shapes:

1. current vs superseded files, an exact duplicate, and cross-file synthesis;
2. DOCX extraction, explicit absent-evidence refusal, and an unrelated unsupported file that remains visible without incorrectly downgrading a completed case;
3. irregular output-contract names, rubric preservation, two-file corroboration, and rejection of a fabricated anchor;
4. version precedence and document metadata taken only from explicit frontmatter/`case.json` fields, plus state inheritance for a byte-identical copy;
5. an authoritative administrative note overriding a conflicting document frontmatter label.

## Evidence policy

- SHA-256 equality is required for exact-copy grouping; a byte-identical copy inherits its canonical version state and is never reported as an independent unknown version.
- Filename version hints are labels only; precedence needs explicit evidence from an administrative note, `case.json`, or document frontmatter (`version_state`, `status`, `supersedes`, `superseded_by`). An administrative note and organizer `case.json` metadata outrank a document's own frontmatter label when they conflict.
- Supplied `case.json` metadata and document frontmatter (title, authors, year, DOI, project, document/version kind) are surfaced with a source locator: a JSON pointer for `case.json` and a frontmatter line for a document.
- Every final claim must resolve to one or more indexed anchors.
- Every refusal names the missing evidence and recovery action.
- Unrelated unreadable/unsupported files remain visible as non-blocking uncertainties; only question-relevant blockers make the run partial.
- `/input` is never modified and no network access is used.

## Limits

The helper supports common text formats, PDF text, DOCX, PPTX, and XLSX, with bounded optional local PDF OCR. It validates source linkage and quote integrity, not scientific entailment; the Agent must keep claims narrow and inspect context. Encrypted, unsupported, oversized, unreadable, or empty files are reported rather than guessed.
