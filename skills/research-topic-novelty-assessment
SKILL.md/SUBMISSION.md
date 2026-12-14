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
   conclusion, falsification conditions, scope and operationalisation; missing
   components are reported, not invented.
3. **Retrieve and compare prior art** per claim with BM25 plus morphology-aware
   element coverage. Negated mentions ("we do not learn a directed regulatory
   graph") are discounted, so a source that *rejects* the mechanism cannot count
   as having it.
4. **Judge every claim** as `not_novel` / `incremental` / `scenario_transfer` /
   `substantive` / `undetermined`, with the subtype
   `combination_not_reported` or `element_not_reported`, the uncovered elements,
   the nearest work and a bounded restatement that names the corpus size.
5. **Register conflicts and gaps** with quotes and adjudications.
6. **Resolve every feasibility premise** to `supported` / `qualified` /
   `confirmed_limitation` / `declared_not_evidenced` / `assumed` /
   `contradicted` / `unverifiable`, then give a conditional verdict and risks.
7. **Preserve the case contract** — every declared field and the `case_id`, with
   seven declaration shapes, bilingual synonyms and type coercion; an
   unmappable required field stays null, is declared and disclosed, and never
   downgrades the delivered assessment.
8. **Deliver, then disclose** — a produced result is complete and exits 0; a
   missing question component, a thin corpus, an unmappable field or a locator
   defect is reported in `status.advisories`, `novelty.corpus_bound` and
   `exceptions` instead of being converted into `partial`/`refused`.

The Agent may refine `work/spec.json` with the case's own question, claims and
premises; the scaffold already runs end to end, so the Skill is useful even
without editing.

## 好效果 / Evidence of effect

- **Behaviour, not prose**: 315 behaviour checks, 29 adversarial checks and a
  22-shape matrix (215 checks) assert specific verdicts, disclosures and locator
  integrity, including "empty corpus → refused", "single source → decided claim
  verdict kept + thin-corpus caveat, never substantive",
  "negated mention is not coverage", "fabricated quote is reported and does not
  discard the result", "unmappable string field disclosed; underivable number
  partial".
- **Auditability**: every evidence row is an exact substring of its source at a
  recorded offset; `validate` re-reads the files and rejects a one-character
  offset error. This is the part a base agent cannot do reliably: it cannot
  quote at an offset it never recorded.
- **The four deliverables stay consistent**: the novelty verdict refers to the
  comparison matrix rows, the feasibility verdict refers to premises with
  locators, and `status.advisories` names every component below its threshold
  and why. A
  disagreement between sections is a validation failure, not a narrative choice.
- **Runtime**: 23 MB / 0.07 s for the bundled example, 30 MB / 0.38 s for a
  30-source, 1.2 MB corpus — far inside the 200 MB / 20 s budget, so the Skill
  runs on all repetitions of all fixed cases.
- **Honest failure without withholding**: no source, thin corpus, missing idea,
  absolute-first claim, unmappable contract field and engine exception each
  produce a distinct, machine-readable disclosure on a *delivered* result;
  `refused` is reserved for an input with no readable material, and a refused
  run still writes all four artifacts and exits 0.

The bundled synthetic fixture and its output excerpt are labelled as synthetic;
no organizer case, hidden answer or scored result is included or claimed.
