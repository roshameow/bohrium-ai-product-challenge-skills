---
name: research-library-qa
description: Build a deterministic, version-aware index of a research file library and answer questions only through file/version/page-or-paragraph evidence anchors, with duplicate/alias tracking, conflict matrices, explicit no-evidence refusals, and replay manifests. Use for multi-file scientific knowledge-base QA, library repair, source-linked handoff, or questions where unreadable files, scans, permissions, duplicates, and historical versions must remain visible.
---

# Research Library QA

Use this Skill when the answer must be independently traceable to the **actual supplied files**, not to filenames, general knowledge, or model memory. Work only under `/app/work`; final artifacts belong under `/app/output`. Save a partial result early, then improve it.

## Non-negotiable rules

1. Read `/input/case.json`, `/input/task.md`, and actual materials. Preserve `case_id`, every original `output_contract` field, and organizer rubric/checklist blocks.
2. Never infer content from a filename. Never invent a page, quote, permission, version relation, OCR result, software state, or missing paper.
3. A key claim is one atomic statement. It needs at least one indexed `anchor_id`; a direct claim also needs an exact source substring in `quote_checks`.
4. “Current/latest” requires explicit version evidence. Historical text stays visible; it is not silently replaced.
5. No evidence means an explicit refusal, not a plausible answer. Distinguish `absent_in_index`, `unreadable_or_permission_blocked`, `scan_or_ocr_required`, `unparsed_format`, `conflicting_only`, and `out_of_scope`.
6. Conflict candidates are prompts for review, not automatic contradictions. Record `confirmed_conflict`, `version_difference`, or `not_conflict` with an explanation and only the candidate's two anchors.
7. Do not modify `/input`. OCR scratch data is written outside the source directory and removed. Do not make network calls.

## Runtime procedure

Set the script path once:

```bash
RLQA=/skills/weekly-skill/scripts/rlqa.py
mkdir -p /app/work/qa /app/output
python3 "$RLQA" doctor --input /input --case /input/case.json --task /input/task.md
```

### 1. Inventory and index actual files

If OCR tools are available and scans are in scope, include `--ocr`; otherwise leave scans explicit.

```bash
python3 "$RLQA" index \
  --input /input --case /input/case.json --task /input/task.md \
  --work-dir /app/work/qa --index-dir /app/work/qa --ocr
```

Immediately inspect the JSON summary and these files:

- `inventory.json`: path, SHA-256, bytes, permission mode, readability, type detection, status;
- `documents.json`: canonical document, exact copies, metadata alternatives, extraction method/quality;
- `aliases.json`: resolved, broken, and ambiguous aliases;
- `version_graph.json`: families, relations, precedence, cycles, unknown/ambiguous current state;
- `coverage.json`: unreadable, scan/OCR, unparsed, empty, truncated, and depth-limit gaps;
- `conflict_candidates.json`: bounded candidate pairs only.

If the selected library root is wrong, rerun with `--library /input/<actual-directory>`. Never choose a directory merely because its label looks scientific.

### 2. Detect questions and retrieve compact evidence

```bash
python3 "$RLQA" questions \
  --input /input --case /input/case.json \
  --out /app/work/qa/questions.json \
  --template /app/work/qa/answers.template.json
python3 "$RLQA" retrieve \
  --index-dir /app/work/qa \
  --questions /app/work/qa/questions.json \
  --out-dir /app/work/qa/queries
```

If `questions.json` is empty, transcribe only the actual questions from `task.md` into the same schema. Do not invent questions. Retrieval scans indexed anchors and records terms, stages, scope, evidence strength, and zero-hit candidates.

Use `show` before relying on a truncated packet:

```bash
python3 "$RLQA" show --index-dir /app/work/qa --anchor <anchor_id>
```

### 3. Review versions, duplicates, aliases, and conflicts

- Exact duplicates merge only by identical SHA-256; every path remains in inventory.
- Probable duplicates are review items and are never auto-merged.
- Shared explicit work IDs/DOIs/arXiv bases may form a work family but do **not** establish order.
- Administrative relations and metadata establish order only when their source locator and quote are retained.
- A supersedes cycle or multiple current documents makes precedence ambiguous.

Create `/app/work/qa/conflicts.json` from every current candidate:

```json
{
  "schema": "rlqa-conflicts-1",
  "case_id": "actual-case-id",
  "decisions": [{
    "candidate_id": "cc_...",
    "decision": "confirmed_conflict",
    "explanation": "Why these exact anchors conflict rather than describe versions/context.",
    "evidence": ["anc_left", "anc_right"]
  }]
}
```

Leave a candidate `open` if it cannot be adjudicated. The run will remain honestly partial.

Optional metadata/relation corrections go in `overrides.json` and require a quote that the index can verify in the named source. Fabricated or unresolved evidence is rejected. Re-run `index --overrides ...` before retrieval.

### 4. Write atomic answers or explicit refusals

Write `/app/work/qa/answers.json` using `answers.template.json` and `schemas/answers.schema.json`.

Answered claim:

```json
{
  "question_id": "Q1",
  "question": "Actual question",
  "answer_status": "answered",
  "claims": [{
    "claim_id": "Q1-C1",
    "text": "One atomic statement, no unsupported extension.",
    "claim_type": "factual",
    "support": "direct",
    "confidence": "high",
    "version_basis": "Why this version is applicable, if relevant.",
    "evidence": ["anc_..."],
    "quote_checks": [{"anchor_id": "anc_...", "quote": "Exact source substring"}]
  }]
}
```

Refusal:

```json
{
  "question_id": "Q2",
  "question": "Actual question",
  "answer_status": "refused",
  "refusal": {
    "reason": "absent_in_index",
    "missing": "The specific evidence that is absent.",
    "checked_scope": ["all indexed files"],
    "queries": ["recorded terms or query receipt"],
    "negative_evidence": [],
    "conflict_candidate_ids": [],
    "recovery_action": "What file/access/OCR/decision would make an answer possible."
  }
}
```

For a scan, unreadable file, or unparsed format, `checked_scope` must name the supporting blocked path (or the entire library). `conflicting_only` must name confirmed conflict IDs. Do not use a blocked file as the reason when it is unrelated to the question.

### 5. Assemble early, correct, validate, and replay

```bash
python3 "$RLQA" assemble \
  --input /input --case /input/case.json --task /input/task.md \
  --index-dir /app/work/qa \
  --answers /app/work/qa/answers.json \
  --conflicts /app/work/qa/conflicts.json \
  --audit /app/work/qa/agent_audit.jsonl \
  --out-dir /app/output
```

Read the summary and `/app/output/evidence/validation.json`. Any assembly error is a real blocker: correct the answer/conflict record and rerun. Do not merely relabel the run `partial`.

```bash
python3 "$RLQA" validate \
  --input /input --case /input/case.json --task /input/task.md \
  --index-dir /app/work/qa --result /app/output/result.json --strict
python3 "$RLQA" manifest \
  --input /input --case /input/case.json \
  --index-dir /app/work/qa --out-dir /app/output --work-dir /app/work/qa \
  --out /app/output/MANIFEST.json
```

Final delivery must include `/app/output/result.json`, evidence artifacts, honest status/uncertainties, and `MANIFEST.json`. Core IDs and sorted JSON are deterministic for unchanged inputs and tool outputs; the manifest excludes itself and uses logical `/input` paths.

## Boundaries

- Supported directly: UTF-8/fallback text, Markdown, CSV/TSV, JSON/JSONL, rendered HTML, PDF text, optional PDF/image OCR, DOCX, PPTX, XLSX.
- Legacy office files, archives, encrypted PDFs, missing tools, unreadable files, and exhausted limits remain explicit gaps unless the runtime Agent uses an authorized tool and records the resulting provenance.
- OCR text is evidence only with its page/image locator and confidence; low confidence lowers claim confidence or requires review.
- The scripts verify anchors and exact quotes, not scientific entailment. The Agent must keep claims narrow and inspect full source context.
- Synthetic files under `examples/` demonstrate interfaces only. They are not organizer cases, official answers, or benchmark evidence.
