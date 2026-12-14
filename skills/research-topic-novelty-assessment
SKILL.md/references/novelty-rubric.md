# Novelty rubric

The rubric answers one question per claim: **which part of this claim does the
supplied corpus already report, and what exactly is left?**

## Categories

| Verdict | Definition | What must be true |
|---|---|---|
| `not_novel` | the claim is already reported | coverage ≥ 0.62, core coverage ≥ 0.75, no differing axis |
| `incremental` | the mechanism exists, the contribution is a new dataset, evaluation or application | band covered (after downgrade) with differences only on data/evaluation/conclusion; a data-type claim with a closely related resource also lands here |
| `scenario_transfer` | only the application setting changes | the closest work shares the method but targets another setting |
| `substantive` | a new combination, or a component absent from the corpus | core gap ≥ 2 elements, or uncovered weight ≥ 0.30, with ≥ 4 sources |
| `undetermined` | the corpus cannot decide | too few sources for a substantive call, partial overlap without a core gap, absolute-first language, or no retrieval hit |

Subtypes for `substantive`:

- `combination_not_reported` — every element occurs somewhere in the corpus, but
  no single source reports the combination. The increment is a new combination.
- `element_not_reported` — at least one element occurs nowhere in the corpus.
  This is a corpus-relative gap and needs an external search before it can be
  called a research gap.
- `rejected_in_corpus` — the nearest work discusses the mechanism and explicitly
  rejects it ("we do not use a causal graph"). The rejection is contrary
  evidence, not coverage.

## Corpus relevance gate

The object's rarest domain terms (method words filtered out) are checked against
the corpus before any substantive verdict. If none occurs, the corpus is not
about this object and non-covered claims are `undetermined`, not `substantive`:
keyword overlap on "graph" or "model" is not relevance.

## Separation rules (incremental vs substantive)

1. **Mechanism over vocabulary.** A different word for the same method is not a
   contribution. The mechanism must be uncovered, not merely renamed.
2. **Data and evaluation are increments, not mechanisms.** A new benchmark, a
   new annotation layer or a new metric on an existing method is `incremental`
   even when the artefact is valuable.
3. **Scenario transfer is not theory.** Changing domain, population or modality
   while keeping the mechanism is `scenario_transfer`.
4. **A combination can be substantive.** If no single work reports the
   combination of components, the combination itself is the candidate
   contribution — with the explicit caveat that the corpus is a sample.
5. **Negation is not coverage.** A source that says "we do not model X" tells
   you X is absent from that source; it cannot support a claim about X.
6. **Absence of evidence is not evidence of novelty.** No retrieval hit yields
   `undetermined`, never `substantive`.

## Confidence

| Level | Condition |
|---|---|
| `moderate` | ≥ 8 sources, decided classification, ≤ 2 conflict passages |
| `low` | otherwise |
| `none` | refused |

Confidence describes the corpus, not the idea. A `substantive` verdict with
`low` confidence means "the supplied sample does not cover it"; it does not mean
"the world does not cover it".

## What would change a verdict

Every overall judgement carries `what_would_change_the_verdict`: the source that
would move `substantive` to `incremental`, the external search required before
any global statement, and the conflict result that would change confidence.
