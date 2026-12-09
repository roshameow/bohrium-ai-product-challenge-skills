---
name: faithful-scientific-rewrite
description: Rewrite only numbered, editor-flagged passages in scientific Word manuscripts while preserving facts, conditions, citations, evidence relations, research status, directionality, and claim strength. Use for “去 AI 味儿”, faithful scientific editing, drop-in passage replacement, or fidelity-checklist tasks involving .docx files.
---

# Faithful Scientific Rewrite

Use this workflow when the input asks for direct-replacement rewrites of marked scientific passages. The source manuscript—not a domain label or an expected answer—is authoritative.

## Non-negotiable rules

1. Read the actual case JSON, task instructions, full Word body, tables, and native comments. Never infer missing manuscript content from filenames or case summaries.
2. Edit only numbered targets (normally `E01`–`E08`). Yellow highlight locates the problem; it does **not** limit the editable span when the numbered paragraph is the declared scope. Unnumbered paragraphs are read-only context.
3. Preserve every source proposition: entities, relations, polarity, modality, temporal/research status, comparison baseline, direction, conditions, exceptions, quantities, units, citations, attribution, and scope.
4. Do not add facts, citations, methods, results, causal force, certainty, generality, or completed-work status.
5. A clear passage may remain unchanged when the task permits it. In fixed case C01, E01 may be retained with a reason; do not make a cosmetic change merely to show activity.
6. Deliver a drop-in replacement and a fidelity checklist for every target. Missing material must produce an honest partial result, never a guessed rewrite.

## Runtime procedure

### 1. Establish inputs and provenance

Work under `/app/work`; write final artifacts under `/app/output`.

- Read `/input/case.json` and the supplied `task.md` (search `/input` if paths differ).
- Resolve the manuscript path relative to the case JSON. Confirm it exists and compute SHA-256. Compare with any declared hash.
- Locate this Skill at `/skills/weekly-skill` and run:

```bash
python /skills/weekly-skill/scripts/extract_docx.py INPUT.docx \
  --json /app/work/manuscript.json \
  --markdown /app/work/manuscript.md
```

If Python or the extractor is unavailable, inspect the DOCX as a ZIP/XML package with another available tool. Record the fallback. Do not proceed from the case summary alone.

### 2. Build the target map before rewriting

Read the entire extracted manuscript once for context. Then make an internal row for each expected target:

- `target_id`
- exact numbered paragraph and source locator
- editor request/native comment
- highlighted expression(s)
- paragraph function (method, result, discussion, proposal, example, etc.)
- protected proposition ledger
- allowed operation and locked material

If a target, comment, or paragraph boundary cannot be located, mark that target unresolved. Do not silently substitute nearby prose.

### 3. Build a protected proposition ledger

Decompose each target into atomic propositions. For each proposition capture:

| Field | Questions |
|---|---|
| entity/relation | Who or what does what? |
| polarity | Is it affirmed, negated, absent, or unchanged? |
| modality/status | observed, reported, interpreted, proposed, planned, constructed, pending, or hypothetical? |
| comparison/direction | higher/lower; positive/negative; versus which baseline or null model? |
| condition/exception | under what condition; which exception or boundary? |
| quantity | exact number, range, unit, sample size, statistic, figure/table label? |
| evidence/attribution | which citation or speaker supports which clause? |
| strength/scope | association vs causation; local sample vs broader population? |

This ledger is the semantic checksum. A rewrite is acceptable only when every retained claim maps back to it and every source proposition remains represented.

### 4. Rewrite by controlled operations

First diagnose the flagged issue in context. Typical valid operations are:

- delete empty metadiscourse or unsupported praise;
- merge duplicated statements of the same trend;
- split overloaded sentences;
- reorder given/new information while keeping logical relations;
- replace vague self-reference with the concrete source proposition;
- reduce mechanical parallelism without deleting distinct subitems.

Do not “improve” a passage by changing technical terminology, moving a citation to another claim, removing a necessary repetition, or strengthening an explanation into a finding. Prefer the smallest change that solves the editor’s stated problem.

Language follows the source and author request. In the English fixed case, write replacements and checks in English unless the case explicitly requests otherwise.

### 5. Apply case-risk probes

Use these as verification prompts, not as substitute source content:

- **C01 feasibility report:** preserve concept/proposal versus completed validation; phase order; pending validation; acceptance conditions and values. E01 can be unchanged if already clear.
- **C02 ecology manuscript:** preserve every trait direction, the seed-mass exception, null-model comparison, and the stated (not upgraded) strength of mechanistic interpretation.
- **C03 code-switching manuscript:** preserve participant self-report versus interaction-sequence evidence, constructed-example status, citation/speaker attribution, and limits on generalization.

If the manuscript differs from these summaries, the manuscript wins.

### 6. Run bidirectional fidelity review

For each target perform both checks:

1. **Source → replacement:** every atomic source proposition is still present.
2. **Replacement → source:** every replacement claim is licensed by the source and read-only context.

Then check citation attachment, numbers/units, negation, modality, direction, exception, and claim scope. Revise until both directions pass. Put unresolved ambiguity in `uncertainties`; do not hide it in fluent prose.

### 7. Write outputs

Create `/app/output/result.json` with outer fields exactly:

- `case_id`
- `result`
- `evidence`
- `status`
- `uncertainties`

Use the detailed structure in `resources/result-schema.json`. `result.targets` must contain one row per expected target, in source order. Each row includes exact original text, drop-in replacement, source locator, issue addressed, change summary, and a proposition-level fidelity checklist. Evidence must point to actual manuscript locations and comments, not merely say “checked”.

Also create `/app/output/result.md` for human review. It must contain only the deliverable, not hidden chain-of-thought.

Status values:

- `success`: all targets were located, rewritten/retained as permitted, audited, and validated.
- `partial`: at least one target or required source element is missing/ambiguous; completed targets remain usable.
- `unable_to_determine`: the manuscript or target mapping is unavailable enough that safe rewriting is impossible.
- `failure`: a tooling or output error prevented a usable deliverable.

### 8. Validate before finishing

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  /app/output/result.json \
  --extraction /app/work/manuscript.json \
  --report /app/output/validation.json
```

Resolve every error. Review warnings individually; warnings may be accepted only with an explicit, source-grounded note in the relevant target. Confirm that no unnumbered paragraph was presented as edited and that `case_id` matches the input.

## Failure handling

- **DOCX absent/hash mismatch:** report the exact path/hash problem and use `partial` or `unable_to_determine`; never reconstruct prose from the task description.
- **Comment/highlight extraction uncertain:** inspect XML or render the document; record which source feature could not be recovered.
- **Conflicting instructions:** prioritize case-specific author instructions, then common task instructions, then this Skill; disclose the conflict.
- **Unsafe target:** preserve the original text and explain why a faithful edit cannot be made, if retention is permitted; otherwise mark the target unresolved.

Read `resources/protocol.md` for the full checklist and `README.md` for tool usage.