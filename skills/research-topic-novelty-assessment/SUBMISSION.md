# Submission statement

## 好任务 / The task is real

Before a grant, a thesis chapter or a submission, a researcher has to answer four
linked questions: is the idea expressible as a testable claim, how far have
others already got, what exactly is the increment, and can it be done with the
available data, compute, time and access. Today's agents answer with a fluent
literature-shaped paragraph: "not retrieved" becomes "no one has studied this",
an old method becomes a new one, an application switch is sold as theory, and
feasibility is one sentence ("the technical route is feasible"). None of it can
support a decision, because no sentence points at a paper, a section or a quote,
and the contradicting evidence is silently dropped. This Skill targets exactly
that failure: it makes the four questions produce machine-checkable answers and
refuses the parts the supplied corpus cannot support.

## 好作品 / How it works

The Skill turns `/input/case.json` plus its documents into
`/app/output/result.json`:

1. **Load and index the real material** — inline case documents and referenced
   files, with real parsers for Markdown/text, HTML, CSV/TSV, JSON, DOCX and PDF
   text layers. Sections and sentence passages carry exact character offsets and
   line numbers. A filename is never treated as evidence; a case-declared source
   id is kept, and a record that quotes its source exactly is resolved to that
   source instead of inflating the source count.
2. **Decompose the idea** into object, variables, comparison baseline, expected
   conclusion, falsification conditions, scope and operationalisation; a question
   written as a question ("Does X improve Y over Z, and under which conditions?")
   is read in a second pass, every component names the case sentence it came
   from, and a missing component is reported, not invented.
3. **Retrieve and compare prior art** per claim with BM25 plus morphology-aware
   element coverage. Negated mentions ("we do not learn a directed regulatory
   graph") are discounted, so a source that *rejects* the mechanism cannot count
   as having it.
4. **Judge every claim** as `not_novel` / `incremental` / `scenario_transfer` /
   `substantive` / `undetermined`, with the subtype
   `combination_not_reported` or `element_not_reported`, the uncovered elements,
   the nearest work and a bounded restatement that names the corpus size.
5. **Register conflicts and gaps** with quotes and adjudications; a
   "dimension not reported" gap is evaluated against the delivered matrix, so a
   gap can never contradict a comparison row.
6. **Resolve every feasibility premise** to `supported` / `qualified` /
   `confirmed_limitation` / `declared_not_evidenced` / `assumed` /
   `contradicted` / `unverifiable`, then give a conditional verdict and risks.
7. **Use the case's own inputs** — a declared search/screening protocol is
   carried into `search_plan.declared` with its pointer and applied, with
   per-query retrieval coverage and per-source criterion mapping; the evidence
   records a case ships are located and reported in `declared_records`
   (resolved vs unresolved); constraints grouped by name become typed premises
   for data, compute, instrument, time and personnel; the case's own question is
   never read as a precondition.
8. **Report its own coverage** — `completeness` maps the delivered result onto
   the six required content classes and four required deliverables;
   `epistemic_status` separates material fact, reasonable inference and
   cannot-determine for every claim and premise; `change_records` states that
   the inputs are read-only and names what the run applied, excluded and wrote.
   All three are descriptive and none of them changes `status.state`.
9. **Keep gaps consistent with the matrix** — a "dimension not reported" gap is
   evaluated against the delivered comparison rows, so the result cannot
   contradict itself.
10. **Publish the review surface** — `novelty_threats` ranks the nearest work
    per claim with the reason; `search_trace` gives every query its provenance
    and the passages it returns; `decision_thresholds` publishes every threshold
    (marking a declared-but-unused one `applied: false`) and the rule table;
    `counterfactuals` states the negative result with its denominators and the
    condition that would flip a verdict; `coverage_accounting` reports every
    ratio with its numerator and denominator; `proposal_evaluation` maps the
    brief's sixteen scoring criteria onto locators and labels itself
    self-assessed. `assess.py replay` recomputes the run and diffs it against
    the stored result, so reproducibility is a check, not a claim.
11. **Preserve the case contract** — every declared field and the `case_id`, with
    seven declaration shapes, bilingual synonyms and type coercion; an
    unmappable required field stays null, is declared, and (as before) leaves
    `status.state = "partial"`.

The Agent may refine `work/spec.json` with the case's own question, claims and
premises; the scaffold already runs end to end, so the Skill is useful even
without editing.

## 好效果 / Evidence of effect

- **Behaviour, not prose**: 397 behaviour checks, 29 adversarial checks and a
  22-shape matrix (213 checks) assert specific verdicts, refusals and locator
  integrity, including "empty corpus → refused", "single source → undetermined,
  never substantive", "negated mention is not coverage", "fabricated quote fails
  validation", and the new "9 sources / 10 declared records / declared protocol"
  case in which every declared record is located and every declared search
  string is applied, plus the review-block suite that recomputes each threat
  ranking, ratio and rule from the result it summarises and proves `replay`
  detects a moved leaf.
- **Auditability**: every evidence row is an exact substring of its source at a
  recorded offset; `validate` re-reads the files and rejects a one-character
  offset error. This is the part a base agent cannot do reliably: it cannot
  quote at an offset it never recorded.
- **The four deliverables stay consistent**: the novelty verdict refers to the
  comparison matrix rows, the feasibility verdict refers to premises with
  locators, `completeness` names where each of the four deliverables lives, and
  `status` names every component that is partial and why. A disagreement between
  sections is a validation failure, not a narrative choice.
- **Runtime**: 23 MB / 0.07 s for the bundled example, 30 MB / 0.38 s for a
  30-source, 1.2 MB corpus — far inside the 200 MB / 20 s budget, so the Skill
  runs on all repetitions of all fixed cases.
- **Honest failure**: no source, thin corpus, missing idea, absolute-first
  claim, unmappable contract field and engine exception each produce a distinct,
  machine-readable status instead of a plausible-looking answer.
- **The case's own declared material is delivered, not summarised**: on the
  synthetic declared-shape case the result carries 9 sources, 10 located
  records, 3 applied search strings with per-query coverage, 5 typed premises
  from grouped constraints, 8 comparison rows and the six content classes
  reported present — all computed deterministically from the case files, plus
  8 ranked per-claim novelty threats, 16 published scoring rows, a coverage
  accounting table (10/10 records resolved, 8/9 sources compared, 24/40 matrix
  cells reported) and a per-claim counterfactual.

The bundled synthetic fixture and its output excerpt are labelled as synthetic;
no organizer case, hidden answer or scored result is included or claimed.
