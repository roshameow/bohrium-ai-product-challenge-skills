# Method and criteria

This file states the exact rules the engine applies. Every threshold lives in
`novelty.DEFAULT_CRITERIA` and can be overridden per case in
`spec.json.criteria`.

## 1. Testable-question decomposition

| Component | How it is derived |
|---|---|
| object | the subject clause of the idea (first sentence, capped at 28 words) |
| variables | the two sides of an "effect of X on Y" / "whether X improves Y" / explicit comparison phrase |
| comparison baseline | the phrase after "compared with / relative to / versus / than / against" |
| expected conclusion | the sentence carrying an expectation cue ("we expect", "we predict", "hypothesise", "预期", "假设") |
| falsification conditions | a stated falsification cue, or a template derived from the expected conclusion and **marked as engine-derived** |
| scope | "within / limited to / in the context of / 范围 / 限定" phrase |
| operationalisation | "measured by / quantified / 指标 / 测量 / 操作化" phrase |

A component that cannot be found is reported in `components_missing` and in
`ambiguities`; it is never invented. `question.status` is `complete` only when
all five core components are present.

## 2. Claim extraction and typing

Claims come from `spec.claims` when supplied, otherwise from case fields whose
path names a claim/idea/proposal/hypothesis.

A field that **declares a claim list** (`claims`, `novelty_claims`,
`contributions`, `创新点`, …) is used verbatim: every sentence of it is a claim,
whether or not it carries a novelty cue. A novelty-cue filter
(`we propose`, `novel`, `first`, `contribution`, `contradict`, `创新`, `提出`, …)
applies only to narrative fields (idea, proposal, hypothesis), where it is doing
the job of telling a claim apart from background. Filtering a declared claim
silently substitutes the idea sentence for it and loses claim-level judgement.

Type is the argmax over the cue lexicon with a fixed tie order:
`conclusion_revision` > `data` > `method` > `scenario` > `evaluation` > `other`.

## 3. Retrieval and element coverage

- **Case-declared identity is kept.** When the case names its own material
  (`sources: [{"id": "S03", "path": "papers/x.md"}]`, or a record carrying both
  `source_id` and `source_path`), the loaded source keeps that id instead of a
  traversal-order id, so every locator agrees with the case's identifiers.
  Conflicting declarations of the same path fall back to the traversal id.
- **Records are pointers, not extra documents.** A record whose quote is an
  exact substring of the source it names is resolved to that source with
  `char_start`/`char_end` and does not become a source of its own. A record that
  cannot be located exactly is kept as its own artefact and is never cited as
  exact evidence.
- Passages are sentence units with exact offsets. Retrieval is BM25
  (`k1=1.2`, `b=0.75`) over bilingual tokens: Latin stems (inflectional and
  derivational) plus CJK unigrams and bigrams.
- Each claim has up to 14 **elements**: distinct content tokens, with an element
  dropped when it is only a substring of a longer element of the same claim.
- Element matching is morphology-aware: the shorter form (≥ 5 chars) must be a
  prefix of the longer one, so `causal`↔`caus`, `perturb`↔`perturbation`, but
  `control` never matches `contrastive`.
- **Negated occurrences are discounted to 0.25.** A match inside 70 characters
  after a negation cue (`not`, `no`, `never`, `without`, `cannot`, `rather than`,
  `fixed`, `undirected`, `不`, `未`, `没有`, `无法`) is treated as "discussed but
  not implemented".
- `coverage_score = 0.55 × mean(element hit) + 0.25 × lexical overlap + 0.20 ×
  normalised BM25`. Bands: `covered ≥ 0.62`, `partially_covered ≥ 0.38`,
  `not_found_in_corpus < 0.38`.
- **Core elements** are the elements that match the claim type's own vocabulary
  (`method`/`data`/`evaluation`/`scenario`/`conclusion_revision`); core coverage
  is their mean hit rate.

## 4. Novelty verdicts

`band` is **downgraded** from `covered` to `partially_covered` when
`uncovered_weight > 0.30` or `core_coverage < 0.75`.

| Condition | Verdict |
|---|---|
| no retrieval hit | `undetermined` — "absence of evidence is not evidence of novelty" |
| < 3 elements, or absolute-first language | `undetermined` with a named reason |
| band `covered`, no differing axis | `not_novel` |
| band `covered`, differences only on data/evaluation/conclusion | `incremental` |
| band `covered` after downgrade, type `data`, coverage ≥ 0.38 | `incremental` (data artefact, not mechanism) |
| core gap ≥ 2 uncovered elements, or uncovered weight ≥ 0.30, corpus ≥ 4 sources | `substantive` + subtype |
| few sources (< 4) | `undetermined` — too thin for any corpus-relative statement |
| partial overlap without a core gap | `undetermined` with the measured gap |

Subtypes: `combination_not_reported` (every element exists somewhere in the
corpus but no single source reports the combination), `element_not_reported`
(an element is absent from the whole corpus, so an external search is required
before calling it a gap), and `rejected_in_corpus` (the nearest work discusses
and explicitly rejects the mechanism — the rejection is registered as contrary
evidence, not as coverage).

**Corpus relevance gate.** Before any substantive verdict, the research object's
rarest domain terms are checked against the corpus (`novelty.corpus_relevance`).
If none of them occurs, the material is not about this object and every
non-covered claim is `undetermined` with the reason "unrelated material cannot
support a novelty statement". This is what stops an unrelated corpus — one that
merely shares the words "graph" or "model" — from being read as a research gap.

Overall classification follows the per-claim verdicts: `refused` (no readable
corpus) → `substantive` (any substantive claim) → `incremental` → `not_novel` →
`undetermined`. A corpus below `min_sources` cannot yield `substantive` (the
per-claim gate enforces this); for a *decided* claim verdict it no longer
overrides the headline result, it is recorded as `novelty.corpus_bound`
(`sufficient: false` + caveat), appended to `novelty.reason`, and the confidence
stays `low`. Confidence is `moderate` only with ≥ 8 sources, a decided
classification and ≤ 2 conflict passages; otherwise `low`.

## 5. Conflicts and gaps

A retrieved passage is counter-evidence when it carries a contrast/negation cue
and shares ≥ 2 tokens with the claim. Each is adjudicated:

- limitation wording ("limitation", "only", "small sample") → bounds the scope;
- negative result ("fail", "not significant", "contradict") → contrary evidence,
  carried into `uncertainty`;
- otherwise → a scope/contrast statement.

Gaps are corpus gaps (no covering source), unresolved claims (partial overlap),
and dimensions no retrieved passage reports. Every gap is attributable and
machine-readable.

## 6. Feasibility

A premise asserts either presence ("we have X") or absence ("X is not
available"; `declared_status: unavailable`). The best-matching passage sentence
is scored for polarity:

| Situation | Status |
|---|---|
| presence asserted, source reports availability | `supported` |
| presence asserted, source reports both availability and a restriction | `qualified` |
| presence asserted, source reports missing/restricted | `contradicted` |
| absence asserted, source confirms a restriction | `confirmed_limitation` |
| absence asserted, source reports it available | `contradicted` |
| no relevant source, spec marks an assumption | `assumed` |
| no relevant source, only the proposal asserts it | `declared_not_evidenced` |
| no relevant source | `unverifiable` |

Verdict: `not_feasible_as_stated` when a blocking premise (data/access/
instrument) is `contradicted`; `feasible_with_conditions` when a blocking
premise is `confirmed_limitation`/qualified/unverified or any premise is not
supported; `feasible_as_stated` when all are supported; `undetermined` when the
case states no preconditions.

## 7. Best-effort delivery and refusal policy

The engine never guesses, and it never withholds a produced answer behind a
lowered status. A well-formed assessment is delivered with
`status.state = "complete"`; every shortfall is disclosed in
`status.components`, `status.advisories` (alias `status.reasons`) and
`status.state_note`:

- fewer than `min_sources` (default 4) sources → decided claim verdicts kept,
  thinness disclosed in `novelty.corpus_bound` + a caveat in the reason;
- the idea or any claim is absent → named exception, result still delivered;
- a research question is missing components → question `partial`, disclosed;
- a claim uses absolute-first language → verdict `undetermined` + refusal record;
- a required string/object/array contract field has no evidence → `null`,
  listed in `status.unmapped_contract_fields`, disclosed as an advisory;
- an authored `spec.json` makes the engine fail → the assessment is re-derived
  from the case text and the ignored spec is named in `exceptions`.

Two states remain downgrades:

- `status = "partial"` — a required numeric/boolean contract field cannot be
  derived (nothing is invented to satisfy it);
- `status = "refused"` — no assessment exists at all (unreadable input, or a
  corpus with no readable source/passage). A refused run still writes all four
  artifacts and still exits 0.

## 8. Determinism

No timestamps, no randomness, no network, no environment-dependent ordering.
Sources are ordered by (inline discovery order, then sorted file path); retrieval
ties break on passage id; every threshold is explicit. Unordered sets are sorted
before they can reach a query term list or a float accumulation, so a different
`PYTHONHASHSEED` cannot move a score. `validate --check-determinism` re-runs the
whole assessment and compares bytes; `tests/run_tests.py` also runs the CLI in
two processes with different hash seeds and compares `result.json` bytes.
