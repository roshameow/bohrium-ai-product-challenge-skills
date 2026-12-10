# Context-Judgment Protocol

This protocol diagnoses whether a script-flagged expression is an editorial problem. It never supplies replacement prose and contains no official-case answers.

## 1. Scope ledger

For every declared candidate, record:

- candidate ID and every grouped highlighted member, including `label_on` and highlight completeness;
- exact paragraph/table locators;
- candidate sentence plus enough preceding/following context, and any distant section that controls its meaning;
- author scope, locked strings, native comment, terminology/design notes;
- document section and rhetorical/scientific function.

Candidate labels may be inline or in native comments; a separate candidate list supplies IDs, not manuscript locators. Resolve each ID to the actual highlighted expression. `candidate_groups` overrides highlight count: all members in one group produce one decision. When `label_on` is `first_member`, one highlighted first member may stand for the group only when every declared member is present. Context may be read outside the candidate; edits may not be proposed outside it.

## 2. Separate three questions

1. **Observed form:** What surface feature did the script notice?
2. **Formal match:** Is it a confirmed rule hit, a similar surface form, or unclear?
3. **Editorial decision:** In this context, does the expression create a real problem?

Do not answer question 3 from a phrase list, and do not copy the formal-match state into the verdict. Formal match is reporting metadata, not decision evidence.

## 3. Legitimate-function inventory

Before deciding, test whether the candidate accurately and proportionately serves a function such as:

- definition or term boundary;
- method, phase, temporal, analytic, or ethical order;
- cause/evidence distinction, hedge, uncertainty, negation, condition, or exception;
- applicability/population/clinical boundary;
- comparison baseline or direction, independent measurement corroboration, or result-to-interpretation bridge;
- citation/speaker attribution or constructed-example status;
- research status, including completed versus proposed work;
- necessary navigation, contrast, hierarchy, conclusion boundary, or a restatement with a distinct role or changed document scope;
- an explicitly marked value or positionality statement that is not presented as an empirical finding;
- an anaphoric reference with a recoverable antecedent;
- author-locked wording.

Optionality is not a defect. A candidate need not add a new factual proposition if it accurately performs a real rhetorical or scientific job. Verify the claimed job against the surrounding items, evidence, and document structure rather than the connective or label alone.

Use the proposition ledger only as a protection audit: entity/relation, polarity, modality/research status, comparison direction/baseline, conditions/exceptions, quantities, citation attachment, evidence type, claim strength, and scope. Do not rewrite these propositions.

## 4. Positive defect inventory

A revise verdict requires contextual evidence for at least one candidate-local defect:

- **D1 empty packaging:** attention, importance, praise, or novelty framing adds no proposition, relation, boundary, attribution, or useful navigation. Test what disappears if only the frame is removed; a phrase is not defective merely because it is conventional.
- **D2 same-role duplication:** the same statement, scope, and rhetorical role is repeated without qualification or progression. Repetition is not D2 when it changes role, for example result → qualified explanation, pattern → exception, measurement A → independent corroboration B, recommendation → evidence limit, or abstract → conclusion.
- **D3 unsupported strength, causality, generality, or prescription:** the candidate claims more than the supplied study design, results, limitations, or cited support warrant. Check association versus cause, observed versus proposed work, sample/site scope versus general scope, and observation versus clinical/management prescription. A hedge that matches or lowers evidential strength is not a defect.
- **D4 false relation, antecedent, or comparison:** a transition, reference, or comparison asserts a contrast, cause, consequence, antecedent, direction, or baseline that the supplied text does not support. A bare additive connective is not defective solely because it is removable.
- **D5 misleading enumeration or parallelism:** items of materially different logical status are presented as equal, interchangeable, ranked, or sequential without support. Genuine method, phase, ethics, or argument order is protected.

Protected content does not immunize a separable defect. Conversely, the presence of a familiar AI-like form does not establish any defect.

## 5. Balanced decision rule

Run both sides before deciding:

1. Name the candidate's strongest legitimate function, if any.
2. Name the strongest positive defect, if any, and point to the source evidence that establishes it.
3. Ask whether a narrow candidate-local handling direction can remove or reduce the defect while preserving every legitimate function.

Then decide:

- **`keep` / `应保留`:** the wording is accurate and proportionate, performs a legitimate function, and no positive defect is established; or it is neutral scaffolding whose removability alone does not make it an editing problem.
- **`revise` / `应修改`:** a D1–D5 defect is positively established, confined to the candidate, and a narrow direction can preserve all protected meaning.
- If legitimate function and a separable defect coexist, revise only the separable defect. If the alleged defect cannot be isolated without weakening the function or rewriting the claim, keep.
- If the case is close but the source and mapping are adequate, still give a binary verdict; use `confidence` and the rationale to record evidence distance.

For a declared candidate group, judge the group's controlling function. A group is revise when the enumeration or parallel framing itself creates D2 or D5; it is keep when the grouping carries real phase, method, ethics, or argument structure. Do not let one visually salient member determine the whole group.

## 6. `needs_review` boundary

`needs_review` is a review classification, not a third verdict. Use it only for:

- an objectively missing, unreadable, or hash-invalid manuscript/candidate source;
- an unresolved candidate-to-locator or group-member mapping;
- a directly conflicting lock or instruction;
- an explicitly referenced required source that is unavailable and without which a binary judgment would be fabricated.

Do not use it merely because more background would be desirable, evidence is thin, confidence is low, or the semantic choice is difficult. Put the ID only in `result.review_items`, state the exact missing/conflicting evidence, and use outer `status: partial`.

## 7. Bias counterchecks

Before finalizing each binary decision, ask:

- **Against over-editing:** What definition, relation, sequence, limit, attribution, status, navigation, or distinct rhetorical role would the proposed change weaken?
- **Against over-protection:** What exact candidate-local defect does the source establish, and can it be removed without losing that function?

Change the first impression when the opposite side has stronger source evidence.

## 8. Case-risk prompts

These are attention prompts, not answers; the manuscript wins:

- medical review: distinguish technical effect direction, severity/dose ordering, causal restriction, evidence strength, and clinical applicability from empty evaluative emphasis or causal upgrade;
- ecology paper: distinguish interpretation, limitation, independent measurement corroboration, null/random-model comparison, and hypothesis status from management prescription exceeding observational evidence;
- sociology proposal: inspect distant propositions, ethics limits, theoretical role, method order, evidence status, and explicit value positions; do not present proposed work, limitations, or values as completed empirical findings.

## 9. Evidence and completion

Each decision needs an exact candidate locator and excerpt; add a separate reference when distant context controls the judgment. The rationale should state the relation between sources, not merely quote them.

- all declared candidates mapped and binary-decided, `review_items` empty, no rewrite fields, validator clean → `success`;
- objective source/mapping/lock failure for some IDs while other rows remain usable → `partial`;
- manuscript/candidate inventory unavailable enough that safe rows cannot be produced → `unable_to_determine`;
- runtime/output failure → `failure`.
