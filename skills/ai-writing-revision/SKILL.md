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

- Read the case JSON, supplied `task.md`, and any referenced common task/output-requirements files. Start with `/input/case.json`; if it is absent, inspect `/input`, `/app/input`, and the working directory for declared paths rather than guessing.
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

Do not stop at a synonym swap or an added transition. Deleting empty framing is sufficient when that fully addresses the flagged issue; otherwise diagnose the concrete AI-style source—such as a repeated conclusion, mechanical parallelism, or an inflated close—and remove or restructure it while keeping the paragraph’s original function. If the extracted paragraph contains the visible target label (for example `E01`) as literal text, keep that label in the replacement; do not add a label that exists only as a comment anchor. Never let a target contain only analysis: `replacement_text` must be the complete drop-in passage.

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

Then check citation attachment, numbers/units, negation, modality, direction, exception, and claim scope. In particular:

- carry every exact number, unit, figure/table label, and citation unless the task explicitly authorizes a change;
- keep each citation attached to the same claim, even after a sentence split or reordering;
- keep the comparison baseline next to any higher/lower/difference statement, and preserve its direction;
- preserve the meaning of hedges such as `may`, `suggests`, or `consistent with` and scope qualifiers such as `in this sample`; removing their force is a claim-strength change, not a style gain;
- keep planned, proposed, constructed, and pending status from becoming completed work.

Revise until both directions pass. Put unresolved ambiguity in `uncertainties`; do not hide it in fluent prose.

### 7. Write outputs

Create `/app/output/result.json` with outer fields exactly:

- `case_id`
- `result`
- `evidence`
- `status`
- `uncertainties`

Use the detailed structure in `resources/result-schema.json`. `result.targets` must contain one row per expected target, in source order. Each row includes exact original text, drop-in replacement, source locator, issue addressed, change summary, and a proposition-level fidelity checklist. Each checklist note must name the concrete protected element and where it survives (for example “n = 48 retained” or “seed-mass exception retained in clause 2”); a bare “retained” is not evidence. Evidence must point to actual manuscript locations and comments, not merely say “checked”. Do not add outer fields, and write raw JSON rather than a Markdown code fence.

Also create `/app/output/result.md` for human review. It must contain only the deliverable, not hidden chain-of-thought.

Status values:

- `success`: all targets were located, rewritten/retained as permitted, audited, and validated.
- `partial`: at least one target or required source element is missing/ambiguous; completed targets remain usable.
- `unable_to_determine`: the manuscript or target mapping is unavailable enough that safe rewriting is impossible.
- `failure`: a tooling or output error prevented a usable deliverable.

Ordinary stylistic uncertainty does not by itself downgrade `success`: if all expected targets are present, source-mapped, rewritten or validly retained, and validated, use `success` and record minor questions in `uncertainties`. Use `partial` only when a target or required source element is genuinely missing, unreadable, or unsafe to rewrite.

### 8. Validate before finishing

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  /app/output/result.json \
  --extraction /app/work/manuscript.json \
  --report /app/output/validation.json
```

Resolve every error. Review warnings individually; warnings may be accepted only with an explicit, source-grounded note in the relevant target. Final gate: one target row per expected ID in source order; every replacement is a complete drop-in passage; every exact number, citation attachment, comparison direction, research status, and claim-strength/scope qualifier is preserved in meaning or explicitly justified; every checklist note names the protected element; no unnumbered paragraph appears as edited; and `case_id` matches the input.

## Failure handling

- **DOCX absent/hash mismatch:** report the exact path/hash problem and use `partial` or `unable_to_determine`; never reconstruct prose from the task description.
- **Comment/highlight extraction uncertain:** inspect XML or render the document; record which source feature could not be recovered.
- **Conflicting instructions:** prioritize case-specific author instructions, then common task instructions, then this Skill; disclose the conflict.
- **Unsafe target:** preserve the original text and explain why a faithful edit cannot be made, if retention is permitted; otherwise mark the target unresolved.

Read `resources/protocol.md` for the full checklist and `README.md` for tool usage.