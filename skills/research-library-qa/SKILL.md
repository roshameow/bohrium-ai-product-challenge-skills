---
name: lean-research-library-qa
description: Answer questions over an actual multi-file research library with concise per-claim file/version/paragraph or page citations, exact-copy and explicit-version handling, honest no-evidence refusals, recovery records, and preservation of the supplied result contract. Use for research knowledge-base QA, messy file libraries, duplicate/version-aware retrieval, and source-linked handoff.
---

# Lean Research Library QA

Produce the useful answer first. Do not build a database, rewrite the library, or review unrelated global conflicts.

## Hard rules

1. Read `/input/case.json`, `/input/task.md`, and the actual supplied files. Never infer scientific content from filenames.
2. Work only in `/app/work/library-qa`; write final artifacts to `/app/output`; never modify `/input`.
3. Every factual claim must cite at least one real anchor. The finalizer expands each anchor into **file + version state + page/paragraph/row + exact source quote + hash**.
4. Treat byte-identical files as copies, not independent evidence. Keep every path visible.
5. A filename such as `v2` is only a label. Call a version current/superseded only when the case, metadata, or an administrative note says so.
6. If the checked library does not support a question, explicitly refuse and state what is missing and how to recover it. Do not answer from model memory.
7. Preserve every supplied `output_contract` field and organizer rubric/checklist block. Keep the answer concise; evidence artifacts carry the detail.

## 1. Prepare once and land an early result

```bash
QA=/skills/weekly-skill/scripts/library_qa.py
mkdir -p /app/work/library-qa /app/output
python3 "$QA" prepare \
  --input /input \
  --case /input/case.json \
  --task /input/task.md \
  --work /app/work/library-qa \
  --output /app/output
```

This immediately writes:

- `/app/output/result.json` — honest early `partial` result with the original contract preserved;
- `/app/output/EVIDENCE_BRIEF.md` — questions plus compact multi-file evidence packets;
- `/app/output/evidence/inventory.json` — path, bytes, SHA-256, permission, type, extraction status;
- `/app/output/evidence/anchors.jsonl` — stable source anchors;
- `/app/output/evidence/retrieval.json` — query terms and ranked hits;
- `/app/work/library-qa/answers.template.json` — minimal authoring shape.

If a relevant PDF is a scan, rerun the same command with `--ocr`. Do not OCR unrelated files merely to eliminate a warning.

## 2. Inspect the brief, then verify the actual source

Read `EVIDENCE_BRIEF.md`. For each question:

- use evidence from more than one relevant file when the answer requires synthesis; the packet shows the strongest hit from each independent path before extra same-file context;
- compare a current source with historical material when versions differ, and cite a current anchor when the question asks for the current/latest answer;
- do not count an exact duplicate as corroboration;
- inspect the full source/anchor when a short packet is ambiguous;
- if lexical retrieval misses a paraphrase, search the extracted anchors or actual files directly before refusing.

Do not perform a global review of every numerical difference. Only resolve differences that affect an asked question or requested library repair.

## 3. Write a small `answers.json`

Create `/app/work/library-qa/answers.json`.

Answered question:

```json
{
  "answers": [{
    "question_id": "Q1",
    "status": "answered",
    "answer": "Concise source-linked answer.",
    "claims": [
      {
        "text": "One atomic factual claim.",
        "anchor_ids": ["A-actual-anchor"],
        "confidence": "high",
        "version_note": "Why this version applies, if version-sensitive."
      }
    ],
    "limitations": ["Optional supported boundary or unresolved subpart."]
  }]
}
```

Use separate claims when one sentence would require different sources. A claim may cite multiple anchors when it genuinely synthesizes files.

Unsupported question:

```json
{
  "question_id": "Q2",
  "status": "refused",
  "reason": "absent_in_library",
  "missing": "The supplied files contain no measured value for the requested endpoint.",
  "checked_scope": ["all indexed files"],
  "anchor_ids": ["A-optional-explicit-not-measured-statement"],
  "recovery_action": "Provide the missing study, supplement, or database export."
}
```

Allowed refusal reasons:

- `absent_in_library`
- `unreadable_or_permission_blocked`
- `scan_or_ocr_required`
- `unparsed_format`
- `conflicting_evidence`
- `out_of_scope`

Use `anchor_ids` when a source explicitly says the requested measurement was not performed; the finalizer records it as negative evidence. Omit it when absence is based on the documented checked scope. Every refusal must provide `checked_scope`. For `unreadable_or_permission_blocked`, `scan_or_ocr_required`, or `unparsed_format`, also provide `blocked_paths` naming actual relevant inventory gaps. `conflicting_evidence` needs anchors from at least two distinct files. Otherwise use `absent_in_library` and separately report unrelated gaps.

## 4. Finalize and validate

```bash
python3 "$QA" finalize \
  --input /input \
  --case /input/case.json \
  --work /app/work/library-qa \
  --answers /app/work/library-qa/answers.json \
  --output /app/output

python3 "$QA" validate --output /app/output
```

Final outputs include:

- `result.json` — original contract fields plus stable `result.library_qa` data;
- `ANSWER.md` — concise human-readable answer with source links;
- `evidence/` — inventory, anchors, retrieval, validation;
- `MANIFEST.json` — hashes of final artifacts.

Correct validation errors and rerun `finalize`. Never hide an invalid claim by changing the overall status to `partial`.

## Status policy

- `success`: every detected question has an anchored answer or an honest `absent_in_library`/`out_of_scope` refusal; unrelated library gaps remain visible but do not downgrade the entire case.
- `partial`: a requested answer is blocked by access, scan/OCR, unsupported format, unresolved conflict, or authored validation error.
- Never mark unread or unsupported material as completed.

## Supported inputs and limits

Direct extraction supports UTF-8/fallback text, Markdown, CSV/TSV, JSON/JSONL, HTML/XML, PDF text, DOCX, PPTX, and XLSX. Optional local OCR handles a bounded number of PDF pages. Unsupported, encrypted, over-limit, unreadable, or empty files remain explicit gaps with recovery actions.

The helper is standard-library-only, offline, bounded to 500 files and 30 MB per file, and designed for the official 900-second runtime. PDF and Office citations use page/slide plus paragraph-level locators where the source structure permits. It creates no index service and requires only two main commands.
