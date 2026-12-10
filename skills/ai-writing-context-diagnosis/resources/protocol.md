# Operational Context-Judgment Protocol

This protocol separates a suspicious **form** from a demonstrated **editing defect**. It contains no official-case answers and never proposes replacement prose.

## 1. Decision default

The burden of proof is on `应修改`, because false-positive editing can erase scientific meaning. This is not a blanket keep policy:

- **EDIT / 应修改:** a concrete, source-supported, candidate-local defect is present and its protected content can be named.
- **KEEP / 应保留:** the wording is accurate and proportionate and performs a legitimate scientific or discourse function, even if it is conventional or optional.
- **NEEDS_REVIEW:** objective source/mapping/instruction failure only; never just low confidence.

A phrase does not need to add a new factual proposition to be valid. Transitions, attribution, calibrated emphasis, navigation, and result restatement can be legitimate.

## 2. Two-pass context rule

### Pass A: local
Read the highlighted span, sentence, full paragraph, and adjacent paragraphs. Identify what the wording connects, qualifies, orders, attributes, compares, or emphasizes.

### Pass B: controlling context
Search the full manuscript if the decision touches definition, antecedent, method/ethics order, study status, evidence type, citation attachment, limitation, conclusion, causal scope, generality, comparison baseline, or recommendation.

Stop when the context establishes both function and support. Do not substitute genre stereotypes for source evidence.

## 3. Positive-defect matrix

| Defect class | EDIT evidence | KEEP contrast |
|---|---|---|
| Empty wrapper | importance/praise/emphasis adds no relation, boundary, attribution, navigation, or calibrated stance | emphasis marks a real contrast, risk, exception, or evidence limit |
| Duplicate | same content repeated immediately in the same role | repeated result anchors later interpretation, corroboration, exception, or section transition |
| Strength inflation | wording exceeds design/data: cause from association, certainty from uncertainty, universal from bounded, mandatory prescription from weak evidence | strength matches reported design, result, attribution, and scope |
| False relation | transition, citation, comparator, antecedent, or causal link is contradicted or unrecoverable after full-context search | relation is explicit and recoverable |
| Structural distortion | ordinals/parallelism invent rank/order, hide hierarchy, or equalize unlike items | group maps to distinct parallel methods, phases, mechanisms, or research components |

EDIT requires a defect from this table plus source support, narrow scope, and a preservation plan.

## 4. Protection matrix

Before editing, record:

| Dimension | Protect |
|---|---|
| Proposition | entity, relation, direction, result |
| Polarity | negation, null finding, exception |
| Status | proposed/completed; preliminary/established; observed/interpreted |
| Strength | may/suggests/supports/demonstrates; association/causation |
| Comparison | baseline, direction, quantity, unit |
| Scope | population, condition, time, applicability, conclusion boundary |
| Evidence | design type, limitation, corroboration |
| Attribution | citation, speaker, definition owner |
| Structure | method/ethical order, parallel components, necessary navigation |

Protection is a constraint. A citation or limitation inside a candidate does not immunize a separable empty wrapper.

## 5. Form-specific operational rules

### Citation and attribution
- KEEP wording that attaches a definition, claim, quotation, or viewpoint to its source.
- A citation alone does not justify praise, causality, novelty, or generality.
- If attribution is false or attached to an unrelated proposition, EDIT only that attribution/relation and preserve the underlying proposition.

### Study status
- KEEP the sole marker of future, proposed, preliminary, hypothetical, observed, or interpreted status.
- EDIT status wording that contradicts the manuscript (for example, an unstarted proposal described as already proven).
- This contradiction is a semantic defect, not missing evaluator evidence.

### Claim strength and prescription
Compare wording against design, results, limitations, population, and evidence type.
- observational association normally does not support causal or mandatory language;
- a directly comparative intervention may support a bounded recommendation;
- a recommendation is not automatically AI-like, and a hedge is not automatically valid.

### Comparison and antecedent
- KEEP an explicit/recoverable baseline and direction.
- If full-context search finds no referent or baseline, EDIT the vague relation.
- Use NEEDS_REVIEW only if the source itself is unavailable, not when a complete source demonstrates absence.

### Repetition
Compare rhetorical role, not strings:
- same role + no added boundary/navigation → EDIT;
- result restated before qualification/corroboration/exception → KEEP.

### Grouped highlights
Judge the group as one semantic structure:
- KEEP distinct parallel or ordered content;
- EDIT only group-level false order/equality, hierarchy loss, or mechanical bulky lead-ins.
`label_on: first_member` and partial yellow coverage do not make the case partial when all members are present.

## 6. Minimal edit scope

An edit direction must fit this template:

> Edit only [highlighted wrapper / relation marker / unsupported strength or rank term / group-level structural device]; preserve [proposition, polarity, status, conditions, quantities, citation, scope].

Do not propose a replacement sentence. Do not ask to “improve clarity” without identifying the defective candidate-local relation. If the defect cannot be isolated within the candidate, KEEP rather than authorizing broad editing.

## 7. Review and completion status

Use `needs_review` only for:

1. missing/unreadable relevant source;
2. non-unique candidate mapping that cannot be resolved;
3. directly conflicting author locks/instructions.

Do not use it for:
- low confidence or a close call;
- `formal_match: unclear`;
- no external access to cited literature;
- a complete-search finding that an antecedent is absent;
- allowed partial highlighting of a declared group.

Status:
- all mapped candidates binary-resolved → `success`;
- some usable decisions plus objective unresolved mapping(s) → `partial`;
- source/provenance failure prevents usable decisions → `unable_to_determine`;
- runtime/output failure → `failure`.

## 8. Adversarial near-minimal pairs

1. Functional preprocessing → modeling → held-out evaluation ordinals: KEEP.
2. Ordinals equating a result, praise statement, and management command: EDIT group packaging.
3. “According to X's definition” attached to the defined threshold: KEEP.
4. Same attribution attached to an unrelated workflow date: EDIT attribution.
5. “Will test” in an unstarted proposal: KEEP.
6. “Has proven” in the same proposal: EDIT status/strength.
7. “May be associated” for confounded cross-sectional data: KEEP.
8. “Proves that X causes Y” for the same data: EDIT.
9. Bounded prescription from a matching randomized field intervention: KEEP.
10. Same prescription from a one-season confounded survey: EDIT.
11. Comparison against a stated preregistered baseline: KEEP.
12. “Above normal” with no defined normal after full search: EDIT.
13. Exact adjacent duplicate in the same role: EDIT.
14. Result restated in discussion before independent corroboration and a limitation: KEEP.

These are reasoning controls, not prepared answers.
