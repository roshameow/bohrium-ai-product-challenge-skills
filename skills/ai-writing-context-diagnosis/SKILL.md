---
name: scientific-writing-context-judge
description: Decide whether each script-flagged AI-like expression in a scientific manuscript is a real editing problem or a necessary academic form. Use for candidate-by-candidate revise/keep judgments with source evidence, protected claim/citation/status boundaries, and actionable edit scope without rewriting.
---

# Scientific Writing Context Judge

Use this Skill only when a task supplies a manuscript and a declared candidate list or anchors. The goal is diagnosis, not de-AI rewriting.

## Hard rules

1. Read the actual case JSON, common instructions, full Word body, tables, native comments, author scope, locked requirements, and terminology/research-design notes. Never infer manuscript content from a filename or genre summary.
2. Output exactly one row per declared candidate. If `candidate_groups` combines several highlighted members, output one group row. Do not add attractive but undeclared examples.
3. A script hit or formal match is metadata about form, not the verdict. Decide from contextual evidence of the candidate's scientific and rhetorical function.
4. Protect definitions, method/phase/ethical order, negation, conditions, exceptions, comparison baselines, evidence and causal limits, research status, citations/attribution, applicability, and conclusion scope.
5. Never output replacement, rewritten, or polished prose. Give only an actionable edit boundary: what may be removed/reduced and what must remain.
6. Every mapped candidate must use the strict binary verdict `应修改` or `应保留`. Use `needs_review` only for objective source, mapping, or lock failure, never for low confidence or a close semantic call. `confidence` records evidence distance; it never creates a third verdict. If all declared candidates are mapped and resolved, outer `status` must be `success`.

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
- adds empty packaging, same-role duplication, unsupported strength/causality/prescription, a false relation, or misleading enumeration.

Build a small internal protection ledger for entity/relation, polarity, modality/status, comparison direction/baseline, condition/exception, quantity, citation attachment, evidence type, claim strength, and scope. This ledger is for safe diagnosis; do not produce a rewrite.

### 5. Apply the balanced decision gate

Do not short-circuit from either a protected form or a suspicious phrase. For every adequately mapped candidate, run both sides:

1. **Legitimate-function check:** name the strongest scientific, rhetorical, or structural job the candidate performs, if any. Check definition/scope, attribution, method or ethics order, evidence/causal limit, comparison baseline, research status, necessary navigation, conclusion boundary, explicit value position, or a restatement with a distinct role.
2. **Positive-defect check:** name the strongest candidate-local defect, if any, and the source evidence establishing it:
   - **D1 empty packaging:** attention, importance, praise, or novelty framing adds no proposition, relation, boundary, attribution, or useful navigation;
   - **D2 same-role duplication:** the same statement, scope, and rhetorical role is repeated without qualification or progression;
   - **D3 unsupported strength, causality, generality, or prescription:** the candidate exceeds the supplied design, results, limitations, or cited support—for example association → cause, observed → completed, sample/site → general population, or observation → clinical/management prescription;
   - **D4 false relation, antecedent, or comparison:** the asserted contrast, cause, consequence, reference, direction, or baseline is absent or contrary in the supplied text;
   - **D5 misleading enumeration or parallelism:** items of different logical status are falsely equalized, ranked, or ordered.
3. **Preservation check:** ask whether a narrow candidate-local direction can remove or reduce the defect while preserving every legitimate function.

Then decide:

- `keep` + `应保留`: the wording is accurate and proportionate, serves a legitimate function, and no positive defect is established; or it is neutral scaffolding whose removability alone is not an editing problem. Conventional or optional wording need not be indispensable or add a new factual proposition.
- `revise` + `应修改`: a D1–D5 defect is positively established, confined to the candidate, and a narrow direction can preserve protected meaning.
- If function and a separable defect coexist, revise only the separable defect. If the alleged defect cannot be isolated without weakening the function or rewriting the claim, keep.
- If the source and mapping are adequate but the choice is close, still give a binary verdict; record the tension in `rationale` and use medium/low `confidence`.

Compare repetition by rhetorical role, not string similarity: result → qualified explanation, pattern → exception, measurement A → independent corroboration B, recommendation → evidence limit, and abstract → conclusion can be distinct functions. A hedge matching or lowering evidential strength is not D3. A bare additive connective is not D4 solely because it is removable. Genuine method, phase, ethics, or argument order is not D5.

For a declared candidate group, judge the group's controlling function, not its most striking member. Revise when the enumeration or parallel framing itself creates D2/D5; keep when the grouping carries real phase, method, ethics, or argument structure.

Use `needs_review` only for an objectively missing/unreadable/hash-invalid source, unresolved candidate/group mapping, directly conflicting lock/instruction, or an explicitly required referenced source whose absence would make a verdict fabricated. Extra background that would merely be helpful, thin evidence, low confidence, or a difficult choice is not review status. Put unresolved IDs only in `result.review_items`, state the required evidence, and set outer `status: partial`.

Before finalizing, run both counterchecks:

- **Against over-editing:** what definition, relation, sequence, limit, attribution, status, navigation, or distinct role would the proposed change weaken?
- **Against over-protection:** what exact candidate-local defect does the source establish, and can it be removed without losing that function?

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

- medical review: distinguish technical effect direction, severity/dose ordering, causal restriction, evidence strength, and clinical applicability from empty evaluative emphasis or causal upgrade;
- ecology paper: distinguish interpretation, limitation, independent measurement corroboration, null/random-model comparison, and hypothesis status from management prescription exceeding observational evidence;
- sociology proposal: inspect distant propositions, ethics limits, theoretical role, method order, evidence status, and explicit value positions; do not present proposed work, limitations, or values as completed findings.

Read `resources/protocol.md` for the full decision matrix and `README.md` for commands and failure handling.
