# Source-Bound Rewrite Protocol

This protocol operationalizes faithful local rewriting. It is intentionally source-generic and contains no official-case answers.

## A. Scope gate

Before editing, answer all items:

- Is the target ID explicit?
- What exact paragraph/table cell is the editable unit?
- Which neighboring text is context only?
- What did the editor ask to improve?
- Are any strings locked verbatim?
- Is unchanged text allowed?
- What language and register are required?

A yellow span identifies a symptom. The numbered target and author instruction define scope.

## B. Proposition ledger

Create one row per atomic proposition:

```text
P1 | source words | entity/relation | polarity | status/modality |
comparison/direction | condition/exception | number/unit |
citation/attribution | scope/strength | replacement words
```

High-risk distinctions:

- observed vs inferred vs proposed vs planned;
- association vs causation;
- participant self-report vs analyst-observed behavior;
- authentic observation vs constructed/illustrative example;
- comparison with empirical baseline vs null/random model;
- general pattern vs named exception;
- phase sequence vs unordered list;
- acceptance criterion vs provisional target.

## C. Edit-decision ladder

Choose the lowest rung that solves the problem:

1. retain unchanged and justify;
2. delete empty framing only;
3. replace vague reference with an already stated concrete proposition;
4. merge true duplicates;
5. split or reorder clauses;
6. recast the paragraph while preserving the full ledger.

Never jump to broad recasting when a smaller operation works.

## D. AI-style diagnosis without semantic damage

Potential issues are contextual, not banned-word matches:

- empty importance claims (“This is of great significance”);
- repeated conclusion immediately after the same result;
- formulaic “not only…but also” where the relation is not genuinely paired;
- mechanical headings or parallel clauses that obscure hierarchy;
- vague “this result/phenomenon” with an unclear antecedent;
- inflated closing statements that exceed the evidence;
- stacked transitions that do no logical work.

Necessary repetitions must remain when they serve a distinct role, such as restating a result before a qualified explanation, naming a comparison baseline, or preserving an exception.

## E. Fidelity checklist per target

Every target must explicitly check:

1. facts and study objects;
2. methods or phase order;
3. numbers, units, statistics, figure/table labels;
4. technical terms and definitions;
5. directions and comparison baseline;
6. negation, exclusions, conditions, and exceptions;
7. research status/modality;
8. citation and speaker/source attribution;
9. evidence relation (observation, interpretation, example, plan);
10. claim strength and population/domain boundary;
11. edit scope and locked text;
12. newly introduced content (must be none unless directly licensed).

Use `pass`, `not_applicable`, or `needs_review`; never use `pass` without a short source-grounded note that names the protected element and its survival. A bare “retained” or “unchanged” is not evidence.

## F. Reverse-entailment audit

For each sentence in the replacement:

- Identify which source proposition(s) license it.
- If no proposition licenses it, delete or qualify it.
- If a source proposition has no replacement sentence, restore it.
- If two propositions were merged, verify their logical connector remains accurate.

Specific drift tests:

- Did “may/could/suggests” become an unqualified assertion?
- Did “associated with” become “caused/led to”?
- Did “planned/proposed/to be tested” become past-tense completion?
- Did “some/within this sample” become “all/generally”?
- Did a citation move across a semicolon or sentence boundary to support a different claim?
- Did a negative or exception disappear?
- Did a comparison lose its baseline?

## G. Evidence design

Evidence must permit an independent reviewer to find the source:

- stable extractor locator (for example `word/document.xml#body.p0017`);
- exact source excerpt;
- native comment ID/author/text when present;
- highlight excerpt when present;
- concise list of protected anchors;
- exact change summary.

Do not provide private chain-of-thought. Provide auditable findings and source mappings.

## H. Completion decision

- All targets located + all checks passed + validator has no errors → `success`.
- Some safe targets complete but one or more unresolved → `partial`.
- Actual manuscript/targets unavailable → `unable_to_determine`.
- Runtime prevented output → `failure`.

Never upgrade status merely because the prose sounds fluent.