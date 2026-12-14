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

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and every document they name |
| Work area | `/app/work` (`inspection.json`, `spec.json`) |
| Final artifacts | `/app/output` (`result.json`, `evidence_matrix.json`, `assessment_log.json`, `REPORT.md`) |
| Installed Skill | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only (no network, no third-party packages) |
| Determinism | same input + spec ⇒ byte-identical `result.json` |

`result.json` always contains the real `case_id` and **every field of the
case's own `output_contract`**, whatever shape that contract declares. A
required field that no evidence can populate stays `null`, is listed in
`status.unmapped_contract_fields` and disclosed in `status.advisories`; it does
**not** downgrade the delivered assessment. `status.state = "partial"` is
reserved for a required numeric/boolean field the evidence cannot derive, and
`"refused"` for a corpus with no readable source at all.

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
```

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
   reports which components are missing.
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
| `conflicts` | counter-evidence with adjudication |
| `research_gaps` | corpus gaps and unresolved claims, each attributable |
| `uncertainty` | corpus bound, unresolved claims, conflicts, bias notes, "cannot determine" |
| `sources` | every source with id, title, kind, path, chars, sha1 |
| `method` | pipeline, retrieval, include/exclude rules, screening decisions, criteria, search plan |
| `reproducibility` | input/spec/source digests, command, determinism statement, offline flag |
| `exceptions` | unreadable files, empty corpus, missing claims, ignored spec, engine failure |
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
- **Best effort, then disclose.** A well-formed assessment is delivered with
  `status.state = "complete"`; every shortfall (missing question component,
  thin corpus, undetermined claim, unmappable string field) is listed in
  `status.advisories`/`components` rather than turned into a downgrade.
  `refused` is kept for a corpus with no readable source, where no assessment
  exists; `partial` only for an underivable required numeric/boolean field.
- **Refusal is a result.** A refusal still writes the same four artifacts and
  still exits 0, naming the missing component in `status.reasons` and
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
