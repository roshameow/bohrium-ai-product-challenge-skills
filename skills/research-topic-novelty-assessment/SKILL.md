---
name: research-topic-novelty-assessment
description: >-
  Assess whether a research idea is worth pursuing by turning it into a
  testable question, retrieving prior art from the supplied corpus with exact
  locators, judging each novelty claim as not-novel, incremental, scenario
  transfer or substantive, checking every feasibility precondition against
  evidence or marking it as an assumption, and refusing global-novelty claims
  the corpus cannot support. Use for 科研选题与创新性评估, 研究问题定义,
  已有工作比较, 创新点识别, 可行性判断, 证据回链与冲突证据, novelty
  assessment, prior-art comparison, research-gap analysis, contribution
  framing, feasibility review, or any case that supplies a research idea,
  documents and an output_contract and asks whether the work is new and doable.
---

# Research-topic and novelty assessment

Turn a research idea plus a supplied corpus into a **decision-grade** record:
a testable question, a task/method/data/evaluation comparison table, a
claim-by-claim novelty verdict with quoted locators, a feasibility verdict whose
every precondition is either sourced or labelled as an assumption, and an
explicit statement of what the corpus cannot decide.

The Skill never converts "not found in these sources" into "no one has done
this", never treats a scenario change as a theoretical contribution, and never
reports a feasibility conclusion whose premises were not checked.

## When to use it

- A case supplies a research idea / proposal / hypothesis plus documents and
  asks whether it is novel, incremental, or worth pursuing.
- You must show *which* prior work the claim overlaps, on which axis, with a
  quote and a locator.
- You must state whether the data/compute/time/access preconditions hold.

Do not use it to write a paper, design an experiment, or run a systematic
database search: it works offline over the supplied material only.

## Completion criteria (完成标准)

A run is complete when, for the supplied case:

1. the research question has its five components or names the missing ones
   (`research_question.components_missing`);
2. every judged claim has a verdict, a subtype where applicable, the uncovered
   elements and a corpus-bounded statement (`novelty.per_claim`);
3. every premise is `supported`, `qualified`, `confirmed_limitation`,
   `declared_not_evidenced`, `assumed`, `contradicted` or `unverifiable`, and the
   verdict follows the rule table (`feasibility`);
4. every cited quote is an exact substring of its source at the recorded offset
   (`validate` re-reads the files);
5. counter-evidence is registered with an adjudication, and gaps are attributable
   (`conflicts`, `research_gaps`);
6. `status`, `sources`, `uncertainty` and `change_records` are filled in and do
   not contradict each other (`completeness` names where each deliverable lives).

## Boundaries (适用边界与不适用情况)

- **Scope:** the supplied material only. A verdict is corpus-relative; global
  novelty needs an external systematic search that this Skill does not run.
- **Not applicable when:** no research idea/proposal/claim can be read from the
  case (nothing to assess); the material is not about the research object (the
  engine says so instead of judging); or the task is to write, review or execute
  the proposed research rather than evaluate it.
- **Cannot decide:** questions that need the full text of a work whose only
  abstract was supplied, questions the corpus neither covers nor excludes, and
  feasibility facts that appear nowhere in the material — each is labelled
  `cannot_determine` / `unverifiable` rather than guessed.
- **Editable Office/slide/diagram deliverables are out of scope:** this Skill
  produces JSON, Markdown and a JSONL log, so no rendered preview is required or
  produced.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and every document they name |
| Work area | `/app/work` (`inspection.json`, `spec.json`) |
| Final artifacts | `/app/output` (`result.json`, `evidence_matrix.json`, `assessment_log.json`, `REPORT.md`, `novelty_threats.csv`, `coverage_accounting.csv`) |
| Installed Skill | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only (no network, no third-party packages) |
| Determinism | same input + spec ⇒ byte-identical `result.json` |

`result.json` always contains the real `case_id` and **every field of the
case's own `output_contract`**, whatever shape that contract declares. A
required field that no evidence can populate stays `null`, is listed in
`status.unmapped_contract_fields`, and forces `status.state = "partial"` — the
same policy as every other missing component. Nothing is invented to fill it and
no delivered value is withdrawn.

## Four-step protocol

```bash
mkdir -p /app/work /app/output

# 1. inspect: read the case, the corpus and the contract; print a summary
python3 /skills/weekly-skill/scripts/assess.py inspect \
  --input /input --out /app/work/inspection.json

# 2. prepare: write inspection.json and scaffold /app/work/spec.json
python3 /skills/weekly-skill/scripts/assess.py prepare \
  --input /input --work /app/work --output /app/output

# 3. author (the Agent, not the script): refine /app/work/spec.json from the
#    real task -- the idea, the five question components, one claim per
#    contribution with its elements, one premise per precondition, and the
#    search criteria. Schema: OUTPUT_CONTRACT.md. This step is optional: the
#    scaffold already runs end to end.

# 4. assess + validate
python3 /skills/weekly-skill/scripts/assess.py assess \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/assess.py validate \
  --input /input --work /app/work --output /app/output --check-determinism

# 5. optional: replay the assessment and diff it against the stored result
python3 /skills/weekly-skill/scripts/assess.py replay \
  --input /input --work /app/work --output /app/output
```

`replay` writes nothing: it recomputes the whole pipeline and reports every
leaf that moved, so "this run is reproducible" is checked rather than claimed.
It exits `0` when the stored `result.json` is identical and `1` when it drifted.

Step 3 is where the Agent adds judgement: read `/input/task.md` and the real
documents, then state the idea and claims in the case's own terms. Do not
invent an expected conclusion or a falsifier the case never states — leave them
empty and the engine reports `question_definition: partial` with the missing
components. That is a correct outcome, not a failure.

### What the engine does

1. **Loads the real material**: inline case documents, referenced files, and
   real parsers for Markdown/text, HTML, CSV/TSV, JSON (including lists of
   documents), DOCX (OOXML) and PDF text layers (FlateDecode content streams,
   with a bounded `pdftotext` fallback). A file is read, never inferred from its
   label. A case that declares its own source ids keeps them, and a record that
   quotes its source exactly is resolved to that source instead of being
   counted as another document.
2. **Indexes sections and sentence passages with exact offsets** (`char_start`,
   `char_end`, line numbers) so every quote is re-locatable.
3. **Decomposes the idea** into object, variables, comparison baseline, expected
   conclusion, falsification conditions, scope and operationalisation, and
   reports which components are missing. A question written *as a question*
   ("Does X improve Y over Z, and under which conditions?") is read in a second
   pass: the intervention and outcome become the variables, the outcome clause
   becomes the object, the comparison is taken from the question or from a
   case-declared claim, and the expectation is taken from the claim that states
   a direction — with `research_question.derivation` naming the source of every
   component. Nothing is invented when the case states nothing.
4. **Retrieves prior art per claim** with BM25 plus element coverage. Element
   matching is morphology-aware (`causal`↔`caus`, `perturb`↔`perturbation`) and
   **discounts negated mentions**: "we do not learn a directed regulatory graph"
   is not coverage of a directed-regulatory-graph claim.
5. **Classifies each claim** with explicit thresholds (see METHOD.md):
   `not_novel`, `incremental`, `scenario_transfer`, `substantive`,
   `undetermined`, plus the subtype `combination_not_reported` /
   `element_not_reported` / `rejected_in_corpus` for substantive verdicts. A
   corpus-relevance gate stops unrelated material (sharing only "graph" or
   "model") from being read as a research gap.
6. **Registers conflicting evidence**: every retrieved passage with a
   contrast/negation cue that overlaps a claim becomes a `conflicts` row with a
   quote, a locator and an adjudication ("retained", "bounds the scope",
   "contrary result").
   **Screens against the declared criteria**: when the case states the review
   protocol it expects (search strings, include/exclude criteria, date range,
   languages), that protocol is carried into `prior_art.search_plan.declared`
   with its pointer and applied; `search_plan.coverage` records what each
   declared query retrieves and which sources no query reaches; each screening
   row maps the source onto the declared criteria and states whether it entered
   the comparison matrix.
   **Locates the case's own records**: the evidence records a case ships are
   resolved to exact offsets and reported in `declared_records` with source,
   comparison field, claim link and digest; an unlocatable record is counted and
   disclosed, never promoted to evidence.
7. **Resolves each feasibility premise**: `supported`, `qualified`,
   `confirmed_limitation`, `declared_not_evidenced`, `assumed`, `contradicted`
   or `unverifiable`, with the conditional feasibility verdict and the failure
   risks.
8. **Maps the case's output contract** onto the result (five declaration
   shapes, bilingual synonyms, type coercion) and records the mapping.

## What you get in `result.json`

| Field | Content |
|---|---|
| `case_id` | the case's own identifier, unchanged |
| `status` | `complete` / `partial` / `refused`, per-component states, machine-readable reasons, unmapped contract fields |
| `summary` | classification, counts of covered/uncovered/undetermined claims, feasibility, confidence |
| `research_question` | object, variables, baseline, expected conclusion, falsification conditions, missing components, ambiguities |
| `prior_art` | `search_plan`, `comparison_matrix` (task/method/data/evaluation/conclusion per work), `closest_work`, coverage |
| `novelty` | overall classification, per-claim verdicts, coverage and element detail, bounded statements, criteria, "what would change the verdict" |
| `feasibility` | verdict, per-premise status with evidence, blocking premises, conditions, risks |
| `evidence_matrix` | one row per quote: source, section, passage id, offsets, quote, sha1, role, scores, screening reason |
| `declared_records` | the case's own evidence records: total/resolved/unresolved, fields covered, claim links, one located row each |
| `conflicts` | counter-evidence with adjudication |
| `research_gaps` | corpus gaps and unresolved claims, each attributable |
| `uncertainty` | corpus bound, unresolved claims, conflicts, bias notes, "cannot determine" |
| `sources` | every source with id, title, kind, path, chars, sha1 |
| `method` | pipeline, retrieval, include/exclude rules, screening decisions, criteria, search plan |
| `reproducibility` | input/spec/source digests, command, determinism statement, offline flag |
| `exceptions` | unreadable files, empty corpus, missing claims, ignored spec, engine failure |
| `completeness` | the six required content classes and four required deliverables, each with what was delivered and where |
| `epistemic_status` | every claim and premise as material fact, reasonable inference or cannot-determine, with the basis |
| `change_records` | inputs read-only, the spec and its overrides, loader normalisations, record resolutions, source exclusions, artifacts written |
| `novelty_threats` | per claim: the ranked prior works that threaten it, with score, level and the reason (which elements/axes overlap, which are missing) |
| `search_trace` | every applied query with its origin (`declared:search_protocol`, `engine:claim`, …), the passages it returns, and the per-claim element query with its top passage |
| `decision_thresholds` | every threshold with value, default, scope, effect and `applied` flag, plus the published novelty / feasibility / screening / status rule table |
| `counterfactuals` | per claim: the negative result with its denominators and the condition that would flip the verdict; per premise: the status-changing evidence |
| `coverage_accounting` | record resolution, claim/evidence/source coverage, zero-hit queries and matrix cell fill, each as numerator/denominator (null, never 0, when the corpus cannot supply it) |
| `proposal_evaluation` | machine-readable evaluation of the proposal: per claim the numbers behind the verdict, the four deliverables, and 16 scoring rows with locators |
| `interpretation`, `confidence`, `recommendation` | the human-readable judgement, its confidence and the next action |

`evidence_matrix.json`, `assessment_log.json` and `REPORT.md` are written next
to it. `REPORT.md` is the same numbers as a readable report.

## Rules the engine enforces

- **Corpus-relative only.** Every novelty statement names the number of supplied
  sources and says "relative to this corpus". Absolute firstness language
  ("first", "no one has", "unprecedented") is refused: the claim becomes
  `undetermined` and is listed in `novelty.absolute_novelty_refused`.
- **No close work ≠ novelty.** `substantive` requires (a) enough sources
  (default ≥ 4), (b) a core-element gap, and (c) evidence passages that show the
  nearest work is genuinely different. Otherwise the verdict is `undetermined`.
- **Negation is not coverage** (see above).
- **Incremental vs substantive.** A covered mechanism with a new dataset,
  evaluation or application is `incremental` / `scenario_transfer`; a new
  *combination* of components that no single source reports is `substantive`
  with subtype `combination_not_reported`; a component absent from the whole
  corpus is `substantive` with subtype `element_not_reported` and a warning that
  an external search is required; if the nearest work explicitly *rejects* the
  mechanism the subtype is `rejected_in_corpus` and the rejection is contrary
  evidence, never coverage.
- **Feasibility premises are never assumed for free.** A premise only the
  proposal asserts is `declared_not_evidenced`; only an explicit spec
  assumption is `assumed`.
- **A declared precondition is not dropped.** Constraints grouped by name
  (`constraints: {data, compute, time_window, personnel}`) become typed premises
  (`data`/`compute`/`instrument`/`time`/`personnel`/`access`/`assumption`), so
  the five preconditions the brief names are each resolved.
- **Gaps cannot contradict the matrix.** A "dimension not reported" gap is
  evaluated against the delivered comparison rows.
- **The case's own inputs are used.** A declared search/screening protocol is
  applied and its per-query coverage reported; the evidence records a case ships
  are located in `declared_records`; constraints grouped by name become typed
  premises. Every one of them is disclosed, including the ones the corpus cannot
  satisfy.
- **Self-report, not self-praise.** `completeness` names the six content classes
  and four deliverables the brief scores, with what was delivered and where;
  `epistemic_status` separates material fact, reasonable inference and
  cannot-determine for every claim and premise; `change_records` states what the
  run applied and wrote (the inputs are read-only). None of these blocks changes
  `status.state`.
- **The review blocks are recomputable, not rhetorical.** `novelty_threats`
  ranks prior works per claim by the same combined score the verdict uses;
  `search_trace` names the origin of every query; `decision_thresholds`
  publishes the thresholds and the rule table, marking a declared-but-unused
  threshold `applied: false`; `counterfactuals` states the negative result with
  its denominators; `coverage_accounting` reports every ratio with its
  numerator and denominator; `proposal_evaluation` maps each published scoring
  criterion onto the locator a reviewer checks and labels itself
  `self_assessed`. None of them changes a verdict.
- **Refusal is a result.** No readable source, no idea, or too few sources
  produce `refused`/`partial` with the reason in `status.reasons` and
  `exceptions`, never a fabricated assessment.
- **Declared claims are not filtered.** A `claims` list is used verbatim; only
  narrative fields are filtered by novelty cues, so a plain "We train X on Y"
  claim is assessed instead of being replaced by the idea sentence.
- **Declared source identity is preserved.** Traversal order never renames a
  case-named source, and records are evidence pointers, not extra corpus items.
- **The contract is preserved.** Fields are filled by name, normalised name,
  bilingual synonym or token overlap, then coerced to the declared type; an
  unmappable required field is null and recorded.

## Minimal example

```bash
python3 scripts/assess.py assess \
  --input examples/synthetic-topic --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate \
  --input examples/synthetic-topic --work /tmp/work --output /tmp/out --check-determinism
```

`examples/synthetic-topic/` is a **synthetic** fixture, not an organizer case.
It contains a proposal, six topical sources, one deliberately off-topic source
and one output contract with a mixed shape. See `examples/minimal-example.md`
for the input, the call and an illustrative (clearly labelled) excerpt of the
output.

## Limits

- Offline corpus only: retrieval recall is bounded by the supplied vocabulary
  and language mix; a synonym-heavy or cross-lingual match can be missed.
- The engine cannot establish global novelty, priority, or publication bias.
- The comparison matrix reports what the retrieved passage states; a missing
  cell means "not reported in that passage", never "the source did not do it".
- `spec.json` is authored by the Agent from the real task. A wrong spec yields a
  wrong but honest analysis, and the log makes the mistake traceable.

See `METHOD.md` for the criteria and `references/` for the per-topic rules.
