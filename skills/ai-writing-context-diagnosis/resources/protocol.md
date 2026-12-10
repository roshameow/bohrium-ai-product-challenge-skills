# Context-Judgment Protocol

This protocol diagnoses whether a script-flagged expression is an editorial problem. It never supplies replacement prose and contains no official-case answers.

## 1. Scope ledger

For every declared candidate, record:

- candidate ID and every grouped highlighted member, including `label_on` and highlight completeness;
- exact paragraph/table locators;
- candidate sentence plus enough preceding/following context, and any distant section that controls its meaning;
- author scope, locked strings, native comment, terminology/design notes;
- document section and rhetorical/scientific function.

Candidate labels may be inline or in native comments; a separate candidate list supplies IDs, not manuscript locators. A list row is an index, not the candidate sentence, so resolve each ID to the place where the highlighted expression actually occurs. `candidate_groups` overrides highlight count: all members in one group produce one decision. When `label_on` is `first_member`, a single highlighted first member may stand for the whole group, but every declared member must still be present; record partial highlight completeness rather than inventing rows. Context may be read outside the candidate; edits may not be proposed outside it.

## 2. Separate three questions

1. **Observed form:** What surface feature did the script notice (transition, ordinal, emphasis, repetition, comparison, summary phrase)?
2. **Formal match:** Is it a confirmed rule hit, only a similar surface form, or unclear? A surface resemblance is not automatically a formal hit. Use the case's `reference_boundary` or rule wording; a within-paragraph ordinal group can be `surface_only` even when it is a declared candidate.
3. **Editorial decision:** In this context, does the expression create a real problem?

Do not answer question 3 from a banned-word list, and do not copy the formal-match state into the verdict. Formal match is reporting metadata, not evidence for `revise` or `keep`.

## 3. Scientific-function inventory

Before deciding, test whether the candidate serves a legitimate, proportionate function. The wording need not be indispensable or add a new factual proposition:

- formal definition or term boundary;
- method, phase, temporal, or ethical sequence;
- cause/evidence distinction, hedge, uncertainty, negation, or exception;
- applicability/population/clinical boundary;
- comparison baseline, measurement corroboration, or result-to-interpretation bridge;
- citation/speaker attribution or constructed-example status;
- necessary navigation, contrast, enumeration, conclusion boundary, or author-locked wording.

Reuse the faithful-rewrite proposition ledger only as a **protection audit**: entity/relation, polarity, modality/research status, comparison direction/baseline, conditions/exceptions, quantities, citation attachment, evidence type, claim strength, and scope. Do not rewrite these propositions. For proposals, ethics, definitions, and cross-section claims, locate the controlling earlier statement in the full extraction before deciding.

## 4. Harm test

A candidate is harmful only when contextual evidence supports at least one concrete defect:

- empty importance or praise packaging adds no proposition or navigation;
- immediate duplication repeats the same conclusion without a distinct role;
- mechanical navigation or enumeration obscures rather than exposes hierarchy;
- vague self-reference has no recoverable antecedent;
- emphasis inflates certainty, causality, novelty, generality, or practical prescription;
- a transition states a relation the surrounding claims do not support;
- formulaic parallelism falsely equalizes items with different logical status.

Necessary repetition is not empty when it changes function—for example, result → qualified explanation, general pattern → exception, measurement A → independent corroboration B, or recommendation → explicit evidence boundary. Formal enumeration is harmful only when it obscures hierarchy or falsely equalizes items with different logical status; a functional method/phase order is protected navigation.

## 5. Decision rule

### `revise` / `应修改`

Use only when all are true:

1. the source and candidate mapping are adequate;
2. a specific contextual defect is identified;
3. the defect can be addressed within the candidate scope;
4. protected functions and propositions can be named.

The handling direction must identify only the removable/reducible artifact and list what must remain. It must not draft replacement text.

### `keep` / `应保留`

Use when the wording is accurate and proportionate and performs a legitimate scientific, rhetorical, or document function, including a distinct-role restatement. Name the protected function; “academic style is acceptable” alone is insufficient. Compare repetition by rhetorical role, not surface similarity.

Protected content constrains edit scope but does not immunize a separable empty wrapper, unsupported strength term, or false relation.

### `needs_review` (review classification, not verdict)

Use only for an objectively missing/unreadable source, unresolved candidate mapping, or directly conflicting lock/instruction. Do not create a third-verdict candidate row. Put the ID in `result.review_items` with `classification: needs_review`, a reason, and the exact required evidence; set outer `status: partial`. Never use it for low confidence, semantic uncertainty, or a close call.

## 6. Bias counterchecks

Before finalizing each binary decision, run both counterfactuals:

- **Against over-editing:** What legitimate definition, relation, sequence, limit, attribution, navigation, emphasis, or distinct rhetorical role does the wording serve?
- **Against over-protection:** Does the complete source positively show a candidate-local defect, rather than merely conventional or optional wording?

Revise a first impression when the opposite counterfactual has stronger source evidence.

## 7. Case-risk prompts

These are attention prompts, not answers:

- medical review: treat statistical significance, effect direction, dose/degree, and ordering terms as technical claims unless the context clearly uses them as empty emphasis; distinguish these from causal limitation, clinical applicability, and evidence-strength boundaries;
- ecology paper: distinguish result interpretation, independent measurement corroboration, null/random-model comparison, limitation language, and management prescription unsupported by observational evidence;
- sociology proposal: inspect distant project propositions, ethics limits, theoretical role, method sequence, evidence status, and value claims before judging local wording.

The manuscript and author instructions always outrank these genre prompts.

## 8. Evidence standard

Each decision needs at least one exact source locator and excerpt at the candidate itself; for long-range reasoning, add separate refs for the controlling context. The rationale should state the relation between them, not merely quote both. A distant-context ref alone is not traceable evidence for the candidate's own wording.

Provide reviewer-visible findings, not hidden chain-of-thought. A concise rationale is enough when it identifies function, defect/protection, and evidence.

## 9. Completion

- all declared candidates mapped and binary-decided, `review_items` empty, no rewrite fields, validator clean → `success`;
- one or more IDs have objective source/mapping/lock failure and legitimately appear in `result.review_items`, while completed binary rows remain usable → `partial`;
- manuscript/candidate list unavailable enough that safe rows cannot be produced → `unable_to_determine`;
- runtime/output failure → `failure`.
