---
name: scientific-writing-context-judge
description: Decide whether each script-flagged AI-like expression in a scientific manuscript is a real editing problem or a necessary academic form. Use for candidate-by-candidate revise/keep judgments with source evidence, protected claim/citation/status boundaries, and actionable edit scope without rewriting.
---

# Scientific Writing Context Judge

Use this Skill only when a task supplies a manuscript and a declared candidate list or anchors. The goal is diagnosis, not de-AI rewriting.

## Feature labels are not replacement prose

Preserve quoted source labels, decimal measurements, and abbreviated references in a diagnosis. Distinguish a quoted fragment being discussed from a full replacement offered in quotation marks. A label may identify the feature and the allowed scope; do not draft a new sentence in this task. Review ambiguous quotations against the original paragraph.

## Hard rules

1. Read the actual case JSON, common instructions, full Word body, tables, native comments, author scope, locked requirements, and terminology/research-design notes. Never infer manuscript content from a filename or genre summary.
2. Output exactly one row per declared candidate. If `candidate_groups` combines several highlighted members, output one group row. Do not add attractive but undeclared examples.
3. A script hit or formal match is metadata about form, not the verdict. Decide from contextual evidence of the candidate's scientific and rhetorical function.
4. Protect definitions, method/phase/ethical order, negation, conditions, exceptions, comparison baselines, evidence and causal limits, research status, citations/attribution, applicability, and conclusion scope.
5. Never output replacement, rewritten, or polished prose. Give only an actionable edit boundary: what may be removed/reduced and what must remain.
6. Every mapped candidate must use the strict binary verdict `应修改` or `应保留`. Use `needs_review` only for objective source or mapping failure, never for low confidence or a close semantic call. If all declared candidates are mapped and resolved, outer `status` must be `success`.

## Runtime workflow

### 1. Resolve inputs and provenance

Work under `/app/work`; write final artifacts under `/app/output`. Start with `/input/case.json`; if absent, inspect `/input`, `/app/input`, and the current working directory. Follow paths relative to the case JSON.

Read in order:

- case `input.json` and its `candidate_groups`;
- referenced common task/output files;
- complete Word manuscript and native comments;
- author range/locks and supporting terminology/design materials;
- any runtime task or output contract.

Confirm the manuscript exists and compare SHA-256 with the declared value. Missing or mismatched material must be disclosed, not reconstructed.

Run the standard-library extractor:

```bash
python /skills/weekly-skill/scripts/extract_docx.py INPUT.docx \
  --case-json /input/case.json \
  --json /app/work/extraction.json \
  --markdown /app/work/extraction.md
```

If paths differ, pass the actual case path. If the extractor cannot recover a feature, inspect the DOCX ZIP/XML with another available tool and record the fallback.

### 2. Freeze the candidate map

Before judging, make an ordered inventory from the supplied candidate list/anchors:

- candidate ID;
- grouped members and their highlight text;
- exact candidate paragraph/table locator;
- author comment or rule trigger;
- nearby and distant controlling context;
- read-only context versus candidate edit scope.

Candidate labels may be in body text or native comments; a separate candidate list supplies IDs, not manuscript locators. Resolve each ID to the paragraph/table cell where the highlighted expression actually occurs, and judge from the manuscript. Do not equate highlight count with candidate count. Organizer `candidate_groups` overrides: verify every declared member and output one row under the group ID. When `label_on` is `first_member`, one highlighted first member can still represent the whole group; record partial highlight completeness instead of inventing extra rows. If a declared member is missing or one anchor maps to several plausible locations, use `needs_review` rather than guessing.

### 3. Identify the form without deciding yet

For each candidate describe `observed_feature` in ordinary language. Separately set:

- `confirmed`: the supplied rule/list actually identifies this form;
- `surface_only`: it resembles a trigger but the stated rule boundary excludes it;
- `unclear`: the formal match cannot be established from supplied material.

Use the case's `reference_boundary` or rule wording to set this field; for example, a within-paragraph ordinal group can be `surface_only` even when it is a declared candidate. This field is not the editorial verdict.

### 4. Determine contextual function

Read the candidate sentence, full paragraph, and adjacent paragraphs. Search farther only when the meaning depends on a controlling definition, proposition, method/ethics order, result baseline, limitation, citation, research status, or conclusion boundary. Use the nearest sufficient source evidence; do not replace evidence with genre assumptions.

Name what the expression does here, such as:

- defines or delimits a term;
- orders methods, phases, ethics, or analytic steps;
- marks cause versus association, observation versus interpretation, completed versus proposed work;
- preserves a null result, exception, limitation, applicability range, or clinical boundary;
- links two measurements as corroboration rather than repetition;
- supports citation/speaker attribution;
- provides necessary navigation, contrast, enumeration, or conclusion scope;
- adds empty packaging, duplicate summary, unjustified emphasis, or unsupported prescription.

Build a small internal protection ledger for entity/relation, polarity, modality/status, comparison direction/baseline, condition/exception, quantity, citation attachment, evidence type, claim strength, and scope. This ledger is for safe diagnosis; do not produce a rewrite.

### 5. Apply the decision gate

Use both counterchecks:

1. **Over-editing check:** What legitimate scientific, rhetorical, or structural function does the expression serve here?
2. **Over-protection check:** Does the complete source positively show a candidate-local defect rather than merely conventional wording?

Then decide:

- `keep` + `应保留`: the wording is accurate and proportionate and serves a legitimate function such as definition/scope, attribution, method or ethics order, evidence/causal limitation, comparison baseline, research status, necessary navigation, or restatement in a distinct role. It need not be indispensable or add a new factual proposition.
- `revise` + `应修改`: the complete source positively shows empty packaging, same-role duplication, unsupported strength/causality/prescription, a false relation/antecedent/comparison, or structure that falsely ranks or equalizes items; the defect is confined to the candidate and a narrow direction can preserve protected meaning.
- `needs_review`: put the ID in `result.review_items` only for an objectively missing/unreadable source, unresolved candidate mapping, or directly conflicting lock/instruction. Use `partial`; do not use review status for uncertainty or difficulty.

Protected content constrains edit scope but does not immunize a separable empty wrapper, unsupported strength term, or false relation. Do not keep empty packaging merely because it is grammatical, and do not revise a formal ordinal, comparison, emphasis, citation, or repeated term merely because it looks model-like. Compare repetition by rhetorical role. Judge a declared ordinal group as one unit: functional order is protected navigation; mechanical enumeration is harmful only when it obscures hierarchy or falsely equalizes unequal items.

### 6. State handling direction without rewriting

For each resolved row provide:

- `action`: `remove_or_reduce` or `clarify_relation` for revise; `retain` for keep;
- `edit_scope`: use a short feature label, not a sentence: revise starts `only:` / `仅限：`; keep starts `none:` / `无：`;
- `must_preserve`: concrete claims, citations, status, conditions, order, limits, or navigation;
- `do_not`: forbidden actions such as deleting the limitation, broadening scope, moving a citation, converting association to causation, or editing outside the candidate.

For `review_items`, state the missing/conflicting evidence and what is required before a binary decision. No field may contain proposed replacement prose.

### 7. Write the required outputs

Create `/app/output/result.json` with exactly these outer fields:

- `case_id`
- `result`
- `evidence`
- `status`
- `uncertainties`

Use `resources/result-schema.json`. `result.task` is `scientific_writing_context_judgment`; `result.candidates` follows source order. `result.candidate_order` freezes all source-order IDs. Resolved `result.candidates` rows contain ID, locators, observed feature, formal-match state, binary decision, Chinese verdict, contextual function, concise rationale, evidence refs, handling direction, confidence, and null review reason. Unresolved IDs go only in `result.review_items` with `classification: needs_review`, reason, and required evidence.

Also write `/app/output/result.md` as a concise human-readable rendering of the same findings. Include no chain-of-thought and no rewrite suggestions.

### 8. Validate

Use the extractor's `candidate_index` as the authoritative source-order ID list; a manually supplied list is only a cross-check. If the declared IDs are not recoverable from the Word but are supplied by the case/list, pass them with `--expected-ids`; if no candidate inventory exists at all, do not invent IDs—record `unable_to_determine` or put affected IDs in `review_items`. Then run:

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  /app/output/result.json \
  --case-json /input/case.json \
  --extraction /app/work/extraction.json \
  --expected-ids 'C01-1,C01-2,...' \
  --report /app/output/validation.json \
  --strict
```

Use the actual IDs, not the example. Resolve every error and warning. Final gate:

- every declared candidate appears once and in source order;
- grouped highlights appear once under their group ID, and extraction reports no unassigned yellow highlight;
- every mapped item has a binary decision and matching Chinese verdict; if all declared IDs are mapped and resolved, `review_items` is empty and status is `success`;
- each rationale cites candidate context and any controlling distant context;
- revise rows name a narrow artifact and protected content;
- keep rows name the necessary function;
- no candidate outside scope and no rewrite/replacement field exists;
- `case_id` and status match the input and completion state.

## Failure handling

- DOCX absent or hash mismatch: disclose the exact path/hash problem, do not reconstruct the manuscript, and use `partial` or `unable_to_determine`.
- Declared IDs not recoverable from the Word: use the separately supplied list with `--expected-ids`; if no inventory exists, do not invent IDs.
- Extractor cannot recover a Word object: inspect the DOCX ZIP/XML or render it, record the fallback, and use `needs_review` for affected IDs if the evidence remains unsafe.
- Conflicting instructions: case-specific author requirements outrank the common task file, which outranks this Skill; disclose the conflict.
- Runtime/output error: use `failure` with a reason; never fabricate candidate rows, locators, or evidence.

## Genre risk prompts

Use only as attention prompts; source text wins:

- medical review: treat statistical significance, effect direction, dose/degree, and ordering terms as technical claims unless the context clearly uses them as empty emphasis; distinguish these from causal restrictions, evidence strength, and clinical applicability;
- ecology paper: distinguish explanation, limitation, independent measurement corroboration, null/random-model comparison, and management prescription exceeding observational evidence;
- sociology proposal: inspect project propositions, ethics, theoretical role, method order, evidence status, and value statements across distant context.

Read `resources/protocol.md` for the full decision matrix and `README.md` for commands and failure handling.
