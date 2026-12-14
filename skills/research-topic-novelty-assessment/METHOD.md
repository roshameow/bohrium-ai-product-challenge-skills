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

**Second pass (interrogative questions).** A case that states its question *as a
question* — "Does adding X improve Y over Z, and under which conditions?" — says
the same five things and is not read by the declarative patterns above. The
second pass then, and only for components the first pass left empty:

| Component | Second-pass source |
|---|---|
| object | the outcome clause of the interrogative (the phenomenon the corpus must be about) |
| variables | the intervention clause and the outcome clause of "Does ⟨X⟩ ⟨verb⟩ ⟨Y⟩" |
| comparison baseline | "over / than / compared with / relative to / versus / against / 优于 / 相比" in the question, else in a **case-declared claim** that states a comparison |
| expected conclusion | the first case-declared claim that states a direction (`improves`, `reduces`, `outperforms`, `generalises`, `is required`, …); comparative claims are preferred over a bare "we predict" |
| operationalisation | a metric cue in the question or a claim (`spearman`, `rmse`, `f1`, `calibration`, `ranking`, `误差`, …) |
| falsification conditions | derived from that expectation and **marked as engine-derived from that claim id** |

`research_question.derivation` names the source of every component
(`case question text (interrogative: outcome clause)`,
`case claim C1 (case-stated expectation)`, …). A case-written question is kept
verbatim as `testable_question`.

A component that cannot be found — in either pass — is reported in
`components_missing` and in `ambiguities`; it is never invented.
`question.status` is `complete` only when all five core components are present.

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
- **Declared records are delivered.** Every resolved record is reported in
  `declared_records` with its source id, declared comparison field, claim link
  (declared id first, else claim-element overlap), exact locator and quote
  digest; an unresolved record is counted and disclosed as `record_unresolved`.
  The case's own evidence therefore appears in the result even when the
  retriever would not have surfaced that passage. A record that merely restates
  the proposal is not a source (`record_is_proposal_text`).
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
Terms that occur in a case's scope/administrative clauses but name no research
object (`supplied`, `corpus`, `compute`, `data`, `time`, `window`, `constraint`,
`budget`, `week`, `gpu`, `personnel`, …) are excluded from the anchor set, so a
question that ends "…, and under which data and compute conditions?" cannot
supply the anchors and make a topical corpus look unrelated. The screening table
uses the same anchors (`domain_anchor_hits`) plus per-source **claim-element**
hits (`claim_element_hits`).

Overall classification: `refused` (no corpus) → `undetermined` (thin corpus) →
`substantive` (any substantive claim) → `incremental` → `not_novel` →
`undetermined`. Confidence is `moderate` only with ≥ 8 sources, a decided
classification and ≤ 2 conflict passages; otherwise `low`.

## 5. Conflicts and gaps

A retrieved passage is counter-evidence when it carries a contrast/negation cue
and shares ≥ 2 tokens with the claim. Each is adjudicated:

- limitation wording ("limitation", "only", "small sample") → bounds the scope;
- negative result ("fail", "not significant", "contradict") → contrary evidence,
  carried into `uncertainty`;
- otherwise → a scope/contrast statement.

Gaps are corpus gaps (no covering source), unresolved claims (partial overlap),
and dimensions that no **compared** source reports — the condition is evaluated
against the delivered `comparison_matrix`, so a gap statement can never
contradict a matrix row. Every gap is attributable and machine-readable.

## 6. Feasibility

Premises come from `spec.premises`, else from the case's own capability fields:
strings whose leaf key names a precondition, and strings that **descend** from a
premise-keyed container (`constraints: {data: …, compute: …, time_window: …,
personnel: …}`). When a sentence carries no recognised cue, the case's own key
is used as the category (`data` / `compute` / `instrument` / `time` /
`personnel` / `access` / `assumption`), so a declared precondition is not
silently dropped; the recorded `source_pointer` keeps the attribution. The
case's own question, proposal and claims are never read as preconditions: a
question names the conditions to check, it does not state one.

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

## 7. Screening, the declared protocol and coverage

A case may declare the review protocol the reviewer must follow
(`search_protocol` / `screening_protocol` / `protocol` / `检索方案` …, with
sub-keys `search_strings`, `inclusion_criteria`, `exclusion_criteria`,
`date_range`, `languages`, `databases`, `screening_stages`). When it does, that
protocol is loaded and:

- carried verbatim into `prior_art.search_plan.declared` with its JSON pointer
  (`declared_path`);
- applied where the engine can apply it — declared queries replace the
  engine-derived query list, declared criteria fill `include`/`exclude`,
  `date_range` and `languages` are copied;
- the engine's own terms are kept as an augmentation, and the provenance is
  recorded in `search_plan.source` and `search_plan.applied`;
- `search_plan.coverage` records, per declared query, the passages and sources
  it retrieves, plus the sources no query retrieves (`zero_hit`). A zero-hit
  query is a corpus bound, never evidence of absence;
- each screening row carries `declared_criteria` with the criteria whose content
  terms occur in the source (≥ 2 matches; the `method` field discloses that this
  is a lexical check, not a semantic review). A criterion phrased as an absence
  ("no affinity outcome is measured") cannot be verified by finding its words
  and is listed under `unverifiable_lexically` instead of being matched.

Screening decisions are the 纳排 verdicts; `comparison_status` says whether the
source additionally entered the comparison matrix, and a source that is screened
in but yields no comparable passage carries `comparison_note` explaining why.
A source that shares at most one claim element and no idea term is
`excluded_distant`: a document that overlaps the claims only on generic words
cannot be an included study.

## 8. Content completeness, epistemic status and change records

Three blocks are computed from the delivered result. All three are descriptive:
they report what was delivered, they never raise or lower `status.state`.

- `completeness` — the six content classes the brief names (问题拆解、检索覆盖、
  证据回链、冲突证据、综合结论、研究空白) and the four deliverables (问题定义、
  已有工作比较、创新点识别、可行性判断), each with what was delivered, counts and
  a `locator`. `classes_present` / `classes_absent` summarise it.
- `epistemic_status` — every claim and premise classified as `material_fact`
  (the material states it and a locator is recorded), `reasonable_inference`
  (the conclusion follows from what the corpus does and does not contain) or
  `cannot_determine` (the corpus cannot decide it), with a `basis` string.
- `change_records` — inputs are read-only (`inputs_modified: false`); the spec
  the Agent may edit is named with its overrides, the loader normalisations,
  record resolutions and source exclusions are listed, and the artifacts the
  run wrote are named. This is the "change records" the runtime contract asks
  for, without inventing edits that did not happen.

## 9. Refusal policy

The engine refuses rather than guesses when:

- no readable source or passage exists → `status = refused`;
- fewer than `min_sources` (default 4) sources exist → novelty
  `undetermined`, status `partial`;
- the idea or any claim is absent → named exception;
- a research question is missing components → question `partial`;
- a claim uses absolute-first language → `undetermined` + refusal record;
- the engine itself fails → `status = refused` with the exception, and no
  invented fields.

All refusals are machine-readable in `status.components`, `status.reasons` and
`exceptions`. The same status policy applies to every case: a delivered
assessment is `complete` only when no component is below its own threshold and
no required contract field is unmapped; a produced result is `partial`
otherwise and `refused` only when no assessment exists. The content blocks above
never override that rule.

## 10. Determinism

No timestamps, no randomness, no network, no environment-dependent ordering.
Sources are ordered by (inline discovery order, then sorted file path); retrieval
ties break on passage id; every threshold is explicit. Unordered sets are sorted
before they can reach a query term list or a float accumulation, so a different
`PYTHONHASHSEED` cannot move a score. `validate --check-determinism` re-runs the
whole assessment and compares bytes; `tests/run_tests.py` also runs the CLI in
two processes with different hash seeds and compares `result.json` bytes.

## 11. Review blocks: threat ranking, trace, thresholds, counterfactuals, accounting

Six blocks are computed from the delivered result by `scripts/review.py`. All
six are descriptive: they report and re-derive what the assessment already did,
they never create a verdict, and none of them can move `status.state`.

- **`novelty_threats`** — for each claim, the prior works ranked by
  `threat_score = 0.55 × element coverage + 0.25 × lexical overlap + 0.20 ×
  normalised BM25` (the same combined score the verdict uses, so the ranking and
  the verdict cannot disagree). At most five works per claim, one row per
  source (the best passage), ties broken on passage id; `threat_level` is
  `high` at the `coverage_covered` band, `medium` at `coverage_partial`, else
  `low`. The reason names the overlapping axes and the core elements the work
  does not report. Also written to `novelty_threats.csv`.
- **`search_trace`** — every applied query with its `origin` and JSON `pointer`
  (`declared:search_protocol`, `engine:research_idea`, `engine:testable_question`,
  `engine:claim` with its `target_claim`, `engine:expansion_terms`,
  `spec.json:search_plan`), the passages and top-scoring passages it returns,
  and a per-claim trace carrying the element query and the claim's top passage.
  A declared protocol string is attributed to `$/search_protocol`, so the trace
  is re-checkable against the case, not just the engine.
- **`decision_thresholds`** — every entry of `novelty.DEFAULT_CRITERIA` with its
  value, default, `source` (`engine default` or `spec.json:criteria`), scope,
  effect and `applied` flag, plus the published rule table for novelty
  verdicts, premise statuses, feasibility verdicts, screening decisions and
  status. A threshold the rule table does not read
  (`min_support_for_substantive`) is published with `applied: false` rather
  than described as if it gated a verdict.
- **`counterfactuals`** — per claim the *negative result* with its
  denominators (`passages_scored`, `covering_sources`, the element query) and
  the condition under which the verdict would change; per feasibility premise
  the evidence that would move its status. Nothing here is asserted; it is the
  flip condition of a recorded verdict.
- **`coverage_accounting`** — declared-record resolution (`resolved / total`),
  claim evidence coverage, evidence rows per claim, source retrieval and
  comparison fractions, zero-hit query fraction and matrix cell fill rate. Each
  ratio is a numerator over an explicit denominator; a ratio whose denominator
  is zero is `null`, never `0`. Also written to `coverage_accounting.csv` as
  `section,metric,value`.
- **`proposal_evaluation`** — the machine-readable evaluation of the proposal:
  per claim the numbers behind the verdict (coverage, band, subtype, nearest
  threat, uncovered elements, difference axes), the four deliverables, and
  sixteen scoring rows matching the brief's published criteria with their
  weights (sum 100), a `status` of `delivered` / `partly_platform_scored` /
  `platform_scored`, and the locator where the claim can be checked. Every row
  is labelled `self_assessed: true`: it is the submission reporting on itself,
  and only its locators, not its adjectives, are evidence.

`assess.py replay` closes the loop: it recomputes the assessment on the same
input and spec without writing anything, then diffs the result leaf-by-leaf
against the stored `result.json`. Exit `0` means identical; exit `1` means a
leaf moved, and the report names it. The command never modifies the output
directory and never changes the exit codes of `assess` or `validate`.
