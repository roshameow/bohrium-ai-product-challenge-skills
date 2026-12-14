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

- use evidence from more than one relevant file when the answer requires synthesis;
- compare a current source with historical material when versions differ;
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

Use `anchor_ids` when a source explicitly says the requested measurement was not performed; the finalizer records it as negative evidence. Omit it when absence is based on the documented checked scope. Use a blocked-file reason only when that file could materially answer the question. Otherwise use `absent_in_library` and separately report the unrelated gap.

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

`validate` only fails on structural breakage (missing/invalid `result.json`, no
`case_id`, no `result` object, unknown status vocabulary). Citation and refusal
completeness problems are printed as `warnings` and keep `valid: true`.

Final outputs include:

- `result.json` — original contract fields plus stable `result.library_qa` data;
- `ANSWER.md` — concise human-readable answer with source links;
- `evidence/` — inventory, anchors, retrieval, validation;
- `MANIFEST.json` — hashes of final artifacts.

`finalize` completes best-effort. If an authored row or claim is imperfect — a
stale anchor ID, a claim without an anchor, an undocumented refusal reason, a
missing `missing`/`recovery_action` sentence, a duplicate row, or a detected
question you did not answer — it keeps every usable piece of your answer, drops
only the unusable fragment, and writes a non-blocking review note into
`result.uncertainties` (`answer_review_note`, `question_not_addressed`) and into
`evidence/validation.json.warnings`. The run still finishes `success` with exit
code 0. Read the notes, fix what matters, and rerun `finalize` if you want the
citation restored. Never lower the overall status yourself to hide a problem.

## Status policy

- `success`: the best-effort deliverable is complete. Every detected question has an anchored answer or an honest `absent_in_library`/`out_of_scope` refusal, unrelated library gaps stay visible, and any remaining authored-answer imperfection is reported as a non-blocking review note.
- `partial`: a requested answer is *blocked by the material itself* — access denied, scan without OCR, unsupported/encrypted format, or unresolved conflicting evidence. This is the only remaining downgrade, because the library really cannot support that answer.
- Authored-answer imperfections never downgrade the whole case; they are recorded as notes so the reader still sees exactly what is weak.
- Never mark unread or unsupported material as completed.

## Supported inputs and limits

Direct extraction supports UTF-8/fallback text, Markdown, CSV/TSV, JSON/JSONL, HTML/XML, PDF text, DOCX, PPTX, and XLSX. Optional local OCR handles a bounded number of PDF pages. Unsupported, encrypted, over-limit, unreadable, or empty files remain explicit gaps with recovery actions.

The helper is standard-library-only, offline, bounded to 500 files and 30 MB per file, and designed for the official 900-second runtime. It creates no index service and requires only two main commands.
