---
name: scientific-writing-context-judge
description: Decide whether each script-flagged AI-like expression in a scientific manuscript is a genuine editing problem or valid academic writing that should be preserved. Use for evidence-bound candidate-by-candidate revise/keep decisions without rewriting or expanding scope.
---

# Scientific Writing Context Judge

Use this Skill only when a manuscript and a declared candidate list or anchors are supplied. The task is **semantic triage**, not AI detection and not rewriting.

## Non-negotiable rules

1. Read the actual case instructions, complete Word body and tables, native comments, candidate mapping, author scope, locks, and relevant terminology/design notes.
2. Output exactly one row per declared candidate, in source order. A declared group is one candidate even when it contains several highlighted members.
3. A script hit, common phrase, conventional transition, or deletable phrase is **not** proof of an editing problem.
4. For every adequately mapped candidate choose exactly one verdict: `应修改` or `应保留`. Difficulty or medium confidence is not a third state.
5. Do not rewrite. For an edit verdict, name only the defective candidate-local feature and the claims/functions that must survive.
6. Do not inspect or recommend changes outside the declared candidate, although wider context may be read as evidence.

## Runtime workflow

### 1. Load and verify the case

Work under `/app/work`; write final files under `/app/output`. Resolve paths from the case JSON. Read:

- case JSON and `candidate_groups`;
- common task/output instructions;
- complete manuscript, including tables and comments;
- author scope, locked strings, terminology, and research-design notes.

Confirm the manuscript exists and compare its SHA-256 when supplied. Run the standard-library extractor if useful:

```bash
python /skills/weekly-skill/scripts/extract_docx.py INPUT.docx \
  --case-json /input/case.json \
  --json /app/work/extraction.json \
  --markdown /app/work/extraction.md
```

The extractor helps with inventory and locators; it does not decide semantics.

### 2. Freeze candidate identity and grouping

For each declared ID record the candidate span, paragraph/table locator, grouped members, comment/rule note, and read-only context.

Organizer `candidate_groups` overrides highlight count. For `label_on: first_member`, one highlighted first marker is enough to identify the group when all declared members occur. Output one verdict for the whole group. Partial highlight coverage is an extraction observation, not a partial task result.

Use `needs_review` only when an **objective input failure** prevents a safe mapping:

- manuscript or relevant content is missing/unreadable;
- one candidate anchor maps to multiple locations and cannot be disambiguated;
- author locks or case instructions directly conflict.

Do not use `needs_review` for a hard semantic choice, `formal_match: unclear`, lack of external access to a cited paper, ordinary ambiguity that the manuscript resolves, or moderate/low confidence. If official inputs are complete and the candidate is mapped, make a binary decision.

### 3. Read enough context

First read the candidate sentence, full paragraph, and adjacent paragraphs. Then search the whole manuscript whenever the decision can change:

- a definition or antecedent;
- method, phase, temporal, or ethical order;
- proposed versus completed work;
- observation versus interpretation;
- results, limitations, discussion, or conclusion scope;
- citation/speaker attachment;
- causality, generality, applicability, comparison baseline, or recommendation strength.

The relevant unit is the smallest context that settles function and support, not merely the highlighted words and not automatically the whole document.

### 4. Build a compact protection record

Before deciding, identify any content carried by the candidate that must not be lost:

- proposition and relation;
- polarity/negation;
- research status and modality;
- cause versus association;
- comparison direction, baseline, quantity, and unit;
- condition, exception, population, and applicability;
- evidence type and claim strength;
- citation or speaker attachment;
- method/ethical order and document navigation.

Protection constrains edit scope; it does not automatically force `应保留`.

### 5. Apply the positive-defect gate

Choose `应修改` only when **all four** conditions are met:

1. **Concrete defect:** the candidate contains at least one demonstrated defect:
   - empty importance/praise packaging with no discourse or scientific function;
   - purposeless immediate duplication;
   - unsupported causal, certainty, novelty, universality, ranking, or prescriptive strength;
   - false transition, attribution, comparator, antecedent, or relation;
   - enumeration/parallelism that imposes a false order, hides hierarchy, or equates unlike items.
2. **Source support:** the defect is shown by the manuscript, author instruction, or candidate mapping—not by a generic style preference.
3. **Candidate-local scope:** the defective wrapper, relation marker, rank claim, strength term, or structural device can be named within the highlighted candidate.
4. **Preservation plan:** the proposition, status, polarity, conditions, quantities, citation, and scope that must remain can be stated.

If any condition is not met, choose `应保留` unless there is an objective input failure.

Choose `应保留` when the expression is accurate, proportionate, and serves a legitimate scientific or discourse function. It need not be indispensable or add a new factual proposition. Valid functions include definition, attribution, calibrated hedge/emphasis, comparison, contrast, result-to-discussion bridge, necessary repetition, method order, ethical order, formal enumeration, and conclusion boundary.

### 6. Use form-specific checks

- **Citation/attribution:** preserve source or speaker attachment. A citation does not validate nearby praise, causality, or generalization; edit only the unsupported wrapper/relation if separable.
- **Research status:** preserve the sole carrier of proposed/completed, preliminary/established, observed/interpreted, hypothetical/asserted, or may/will/did.
- **Claim strength:** retain strength supported by the reported design/data or explicit attribution. Edit only unsupported escalation.
- **Comparison:** keep when baseline, direction, and measure are recoverable. If a complete search shows no baseline/antecedent, that is evidence for edit, not `needs_review`.
- **Repetition:** edit only when it repeats the same content in the same role. Keep when it re-establishes a result for qualification, corroboration, exception, contrast, or section navigation.
- **Prescription:** do not reject all recommendations. Compare recommendation strength and scope with study design, intervention evidence, limitations, and population.
- **Grouped ordinals:** keep functional parallel steps/components. Edit only the group-level packaging when it invents order, falsely equalizes unlike items, obscures hierarchy, or repeats bulky lead-ins.

### 7. Record the decision

Use the existing result schema. For each resolved candidate provide:

- ID and source locator(s);
- ordinary-language observed feature;
- `formal_match` as reporting metadata only (`confirmed`, `surface_only`, or `unclear`);
- binary decision and Chinese verdict;
- context function;
- concise evidence-bound rationale;
- exact candidate evidence plus any controlling distant evidence;
- handling direction:
  - revise: `remove_or_reduce` or `clarify_relation`, with `edit_scope` starting `only:` / `仅限：`;
  - keep: `retain`, with `edit_scope` starting `none:` / `无：`;
  - concrete `must_preserve` and `do_not` items.

For an edit verdict, if no narrow defective subspan/device can be named without drafting a rewrite, choose keep.

### 8. Complete and validate

Write `/app/output/result.json` with outer fields `case_id`, `result`, `evidence`, `status`, and `uncertainties`; set `result.task` to `scientific_writing_context_judgment`; also write a concise `result.md`.

Run the validator as a structural check:

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  /app/output/result.json \
  --case-json /input/case.json \
  --extraction /app/work/extraction.json \
  --report /app/output/validation.json
```

Fix formatting, coverage, ID, and traceability errors. **Never change a semantically complete case to `partial` merely to satisfy validator convenience.** `partial` is reserved for one or more objectively unresolved mappings while other decisions remain usable. A whole untrusted/missing source with no usable decisions is `unable_to_determine`.

Final checklist:

- one row per declared candidate/group, source order, no additions;
- every adequately mapped item has a binary verdict;
- every edit passes all four positive-defect conditions;
- every keep names its legitimate function;
- citation/status/claim-strength/scope are preserved;
- edit scope is candidate-local and contains no replacement prose;
- complete input produces `success`, not bureaucratic `partial`.

Read `resources/protocol.md` for the compact matrix and adversarial examples.
