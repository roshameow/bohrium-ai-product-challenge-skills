---
name: systematic-literature-review
description: Run a complete, reproducible systematic literature review over a supplied corpus — PICO/question decomposition, executable Boolean search strings with database/field/date/language limits and per-block intent, versioned inclusion/exclusion criteria, record-level title-abstract and full-text screening with a reason, attributed basis and evidence locator for every record, PRISMA counts that reconcile with no silent skips, an extraction table with provenance, design-aware quality/risk-of-bias appraisal, direction/heterogeneity/conflict synthesis with a conflict evidence matrix, grounded gaps, explicit bounded proposals with constraints, and an evidence-boundary notice (without downgrading a delivered review). Supports an optional evidence-grounded analyst overlay (claims, proposals, adjudications) validated against exact quotes. Use for 系统性文献综述, 文献筛选与纳排, PRISMA 流程图, 证据表, 质量评价/偏倚风险, 检索式构造, 冲突证据矩阵, 证据综合 and research-gap analysis when a finite corpus (records, PDFs, markdown/CSV/JSON exports) is supplied.
---

# Systematic literature review

This Skill turns a supplied corpus into an auditable review: **protocol → search →
screening → PRISMA → extraction → quality → synthesis → contract-shaped result**.
Every judgment it emits is either derived by a stated rule from text that exists
in the corpus, or explicitly marked `not_reported` / `unknown` / `pending`. It
never invents records, metadata, effects, full texts, reviewer identities,
database hits or benchmark numbers.

The authoritative inputs are the actual `/input/case.json`, `task.md` and every
file they name. Read those files; do not infer content from a case label.

## Execution playbook (read this first)

The complete operational steps live in `references/agent-playbook.md`; the short
version is:

1. **Read** `/input/task.md` and `/input/case.json` (question, PICO/scope,
   declared constraints, `output_contract`, any requirement not covered by the
   standard fields). The actual files and original papers are the factual basis.
2. **Inspect** the case: `slr.py inspect --input /input --out /app/work/case_inspection.json`
   (question, contract fields/required, records, material links, `task_md`
   requirement hints, warnings).
3. **Prepare**: `slr.py prepare --input /input --out-dir /app/work/review --run-at <date>`
   (protocol, versioned criteria, workbooks, `analysis_template.json`).
4. **Analyst pass (recommended)**: fill `/app/work/analysis.json` with
   evidence-grounded `summary`, `claims`, `proposals` (explicit `constraints`),
   `adjudications`, `extraction_additions`, `case_requirements`,
   `extra_sections`/`extra_fields`; build every locator with
   `slr.py locate --input /input --find "<exact quote>"` and validate with
   `slr.py check-analysis --input /input --analysis /app/work/analysis.json`.
5. **Finalize**: `slr.py finalize --input /input --out-dir /app/output --run-at <date> --analysis /app/work/analysis.json`
   (`finalize` alone is also a complete run).
6. **Validate**: `slr.py validate --input /input --result /app/output/result.json`
   and `scripts/evaluate_result.py --result /app/output --input /input`; read
   `review.md`, confirm the answer, proposal/constraints and uncertainties do not
   overreach the supplied evidence.

Run commands with `python3 -X utf8` and `PYTHONDONTWRITEBYTECODE=1`. Engine:
`/skills/weekly-skill/scripts/slr.py` (+ `slr_core.py`), Python 3.8+, standard
library only, no network.

## When to use / when not to

Use when the task supplies a finite set of bibliographic records and/or source
documents plus a research question, and asks for screening, a review, an
evidence table, a PRISMA-style flow, quality appraisal, synthesis, conflicts,
gaps, a bounded proposal/constraint scenario, or a trend/eligibility assessment
over that evidence base.

Do not use it for live database retrieval (the runtime is offline), single-paper
close reading/translation, manuscript polishing, or fact-checking the original
papers. It does not replace human adjudication: its screening is rule-based and
reproducible, not consensus.

## Runtime and entry points

- Read: `/input/case.json`, `/input/task.md`, and the material files they name.
- Work: `/app/work`; final artifacts: `/app/output`.
- Result: `/app/output/result.json` with **all** original `output_contract`
  fields and the exact `case_id`.
- One constant source: `/skills/weekly-skill/references/policy.json` holds every
  enforced threshold, quality rubric domain/cue/weight, packaging limit, analysis
  limit and guard budget. Engine, tests, pre-check, resource guard and A/B harness
  read it; documentation quotes it rather than keeping a second copy.

Quick start (three commands; absolute paths work from any cwd):

```bash
mkdir -p /app/work /app/output
python3 -X utf8 /skills/weekly-skill/scripts/slr.py inspect \
  --input /input --out /app/work/case_inspection.json
python3 -X utf8 /skills/weekly-skill/scripts/slr.py prepare \
  --input /input --out-dir /app/work/review --run-at <YYYY-MM-DD>
python3 -X utf8 /skills/weekly-skill/scripts/slr.py finalize \
  --input /input --out-dir /app/output --run-at <YYYY-MM-DD> \
  --analysis /app/work/analysis.json   # omit --analysis for engine-only run
python3 -X utf8 /skills/weekly-skill/scripts/slr.py validate \
  --input /input --result /app/output/result.json
```

Helpful subcommands: `locate` (exact quote → valid evidence locator),
`check-analysis` (validate an overlay before finalize), `render` (review.md from
result.json). `prepare` writes `protocol.json`, `criteria.json`, `records.json`,
`screening_workbook.json`, `extraction_workbook.json` and
`analysis_template.json`.

Self-check from the package root (all advisory, exit 0):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/precheck.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/resource_guard.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/ab_harness.py --out examples/illustrative-ab.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/evaluate_result.py \
  --result /app/output --input /input
```

## What the engine derives (and from what)

### 1. Question and PICO decomposition

Explicit `population`/`intervention`/`comparator`/`outcome` fields win. Otherwise
the question is segmented on stop-words and punctuation into concept blocks, or
`search_terms`/`keywords`/`concepts` are used. Each block records its own
provenance (`case:/population`, `question segmentation`, ...), a human-readable
**intent**, screening terms, and broader **query terms** (parenthesised
abbreviations such as `HbA1c`, split `or` alternatives) used only in the
executable query. Blocks are printed in `protocol.concept_blocks`.

### 2. Search strategy

For each block the engine emits a Boolean fragment of declared query terms
(quoted phrases, `OR`-joined) and joins population/intervention/outcome with
`AND`, producing an executable `TITLE-ABS-KEY(...)` string plus the plain
Boolean string and a separately-listed optional comparator filter. Databases
come from the case, else from record provenance fields, else are reported as
"none supplied". The protocol records the **execution date**, field set
(`title`, `abstract`, `keywords`), database list, year/language/design limits,
declared controlled vocabulary (or an explicit "none declared") and per-block
intent. Offline, the query is evaluated against the supplied corpus snapshot;
the protocol says so explicitly and counts are labelled corpus counts, never
database hit counts.

### 3. Eligibility criteria (compiled and versioned before screening)

Declared `inclusion_criteria`/`exclusion_criteria` are compiled into executable
criteria and the operationalisation is recorded verbatim: a criterion naming a
year range becomes a date check, a language becomes a language check, a design
becomes a design-cue check, otherwise its salient terms become a lexical check.
When no criteria are declared, defaults are generated from the PICO blocks:
title/abstract must cover **all** required PICO blocks (population,
intervention, outcome when declared) — a coverage failure excludes, and a
title-only record is `pending`, not excluded. Mechanical gates (publication
type; full-text availability) are always added and labelled as mechanical.

Criteria are versioned before screening: `protocol.eligibility.criteria_version`
and `run_manifest.criteria_version` record `criteria-v1-<digest>` over the exact
compiled criteria object. Screening never silently relaxes them; an authored
override is stored as an adjudication with reviewer, previous decision and
reason (`run_manifest.overrides_applied`, `change_log.json`). Every decision and
every criterion cell carries an attributed `basis` object
`{"field": ..., "offending_value": ..., "limit": ...}` naming the judged
dimension, the value actually observed (or the missing state) and the threshold
or allowed set applied.

### 4. Material linking and record discovery

Records may come from a bibliographic array in `case.json`, a structured file
(CSV/JSON/JSONL), or one record per supplied document. Records without a
declared file are linked to material files only unambiguously, recording the
rule: DOI in the document text → record title inside the document text →
record-id/number token in the file name → one-to-one positional order when the
remaining counts match. Ambiguous/unmatched records are left unlinked and
reported (`inspect` warnings, `run_manifest.material_links`); nothing is guessed.

### 5. Screening, record by record

Every supplied record — malformed, duplicate, off-topic, pending — gets one row
in `screening_log.json` and one row in the evidence matrix. Each row carries:

- `title_abstract` and (when reached) `full_text` decisions;
- the criterion that decided it, its cells for every criterion, and the **first
  failing gate** as `exclusion_code` (plus all other failing gates);
- an attributed `basis` on the final decision and on each criterion cell
  (`field`, `offending_value`, `limit`);
- an evidence locator: a JSON Pointer into `case.json`, or `{path, line,
  excerpt}` into a material file. Excerpts are literal substrings.

Derived decision rules: a decisive requirement `mismatch` excludes; a decisive
`unknown` defers to `pending`; an exclusion criterion must be affirmatively
matched. Missing metadata is never turned into an exclusion. Duplicates collapse
only on a shared normalized DOI (or identical normalized title + year) and are
reported separately from screening.

### 6. PRISMA counts

`prisma_flow.json` records identification, duplicate removal, title/abstract
screening, full-text assessment, full-text-not-retrieved, full-text exclusions,
inclusions and pending. Two invariants are enforced and re-checked by `validate`:

```
identified = duplicates_removed + screened
full_text_assessed = full_text_not_retrieved + excluded_full_text + included + pending
```

Every stage's excluded set has a code breakdown (`exclusion_code` → record ids),
so a reader can recount the funnel. `counts.reconciles` is `false` only if the
arithmetic is impossible, and that is treated as a run failure.

### 7. Extraction with provenance

For each included record: design, sample size, follow-up, effect measures, key
result sentences, limitations, competing interests, funding and setting. Each
cell is `reported` (with locator), `not_reported` (with an explicit note) or
`unknown`. Regexes are conservative (`n =`/`N participants`, `12 weeks`/`12-week
follow-up`, `OR|RR|HR|SMD|MD|β|p|%|95% CI`); anything absent stays `not_reported`
instead of being guessed. The analyst overlay may add a missed/custom field only
with a validated locator. `uncertainty.not_reported_fields` counts, per field,
exactly which records do not report it.

### 8. Quality / risk of bias

A documented, design-aware domain set (`experimental`, `observational`,
`modeling`, `review`, `other`) published with its cues, rating rules and weights
in `references/policy.json` (described in `references/quality-appraisal.md`).
Each domain is `low` (a feature that lowers risk is reported), `high` (a feature
that raises risk is stated), or `unclear` (not reported — never silently "low"),
and carries its own attributed `basis`. Overall: `high` if any domain is high;
`unclear` if nearly all are unclear; else `some_concerns`/`low`; the appraisal
carries an overall `basis`. The overall rating maps to a synthesis weight and to
an explicit statement of how it constrains the conclusion.

### 9. Synthesis, conflicts, gaps, conflict evidence matrix

Outcome groups come from the declared outcome blocks. The engine classifies the
**verb direction** of the key result (`increase`, `decrease`,
`no_significant_difference`, `mixed`, `not_classified`) — never a clinical
valence — tallies it per group, and reports `direction_agreement` and a
qualitative heterogeneity record. Meta-analysis is explicitly **not performed**
when effect measures are not commensurable, with the reason recorded.

A direction claim is emitted only when ≥2 records are classifiable and agreement
≥ 0.6; otherwise a bounded "split or sparse" claim is emitted. Each claim
records its attributed `basis` and resolvable evidence locators. Opposite
directions produce a `CONFLICT-*` entry listing both sides, and
`conflict_matrix` always lists each included record's direction, design, quality
and one evidence locator per outcome group (empty when no included records).
Gap claims are grounded in the extraction table ("0 of N records report
follow-up") with record locators identifying the records whose cells are
`not_reported` (absence has no positive excerpt), so they state absence of
*reporting*, not absence of effect. A boundary claim states the finite-corpus
scope.

### 10. Bounded proposals and constraints

`proposal.bounded_proposals` is derived from extraction gaps and recorded
conflicts (with a bounded fallback when neither exists), each with
`status: "not_tested"`, `grounded_in` records, and explicit `constraints`.
Case-declared constraints (`constraints`, `boundary_conditions`,
`proposal_constraints`, `limitations`, ... anywhere in `case.json`) are collected
into `proposal.case_constraints` and repeated on each proposal. Nothing
experimental, feasible or costed is invented.

### 11. Evidence-grounded analyst overlay (optional)

`--analysis <json>` accepts an analyst overlay; every entry is validated against
the supplied text before it is merged. `summary` supplies the bounded answer;
`claims` need a statement, resolvable locator(s) and optional record support
(record ids or raw ids are accepted); `proposals` need a statement and explicit
constraints (a bounded default is added and noted if absent); `adjudications`
change a screening decision only with a reason and a resolving locator;
`extraction_additions` add values with locators; `extra_fields` fill only
unmapped/empty fields the contract allows; `extra_sections` and
`case_requirements` document task-specific compliance. Accepted entries are
tagged as analyst-sourced; rejected entries appear in `analysis_audit.json` and
never enter `result.json`. `locate` and `check-analysis` support this loop.

### 12. Honest status and evidence boundaries

The delivered result is graded on the review that was actually produced, so the
engine **delivers first and discloses second**. `complete` means the artifacts
were written: every supplied record was processed, PRISMA reconciles, the
contract was mapped. `partial` is reserved for the case where no deliverable
exists at all.

A corpus that cannot support a synthesis still gets a full deliverable: the
protocol, executable search string, per-record screening with exclusion codes
and reasons, a reconciling PRISMA funnel, extraction/appraisal for whatever was
included, and a review whose claims are explicitly bounded. The limit is
reported as a **boundary notice** in `refusals` (with `blocks_delivery: false`,
`scope` and `effect`), `status.reasons`, `protocol.deviations` and
`uncertainty.limitations`:

| notice code | situation | what is still delivered |
|---|---|---|
| `NO_RECORDS` | the case supplied no records or documents | protocol, search string, zero-count PRISMA, empty-corpus statement |
| `NO_INCLUDED_STUDIES` | every record was excluded or left pending | full screening log with exclusion codes, PRISMA funnel, exclusion-pattern review |
| `INSUFFICIENT_EVIDENCE_FOR_SYNTHESIS` | included records are below the declared synthesis minimum | bounded single-study wording, no pooled direction |
| `QUESTION_NOT_SPECIFIED` | no research question could be located | concept blocks from terms/keywords, generic criteria, explicit statement of the gap |

A pending record is a legitimate screening output: it is counted, listed in
`uncertainty.unresolved_records` and is not a failure.

## Output contract adaptation

1. Find the contract under `output_contract`, `output_schema`, `result_schema`,
   `expected_output`, `result_contract`, `rubric`, `checklist`, `deliverables`,
   `required_outputs`, a nested `task.*` equivalent, or the documented default.
2. Classify its form: `flat_mapping`, `fields_dict`, `field_list`,
   `json_schema`, `array_schema`, `checklist_fields`, `checklist_prose`,
   `absent`. `contract_mapping.json` records the form and pointer.
3. Emit exactly the declared fields; when `additionalProperties` is `false`,
   emit nothing else except `case_id`. Preserve the exact `case_id` and pointer.
4. Map by normalized field name (see `OUTPUT_CONTRACT.md`). Recognised aliases
   include `criteria`/`inclusion_criteria`, `search_query`, `constraints`,
   `conflict_matrix`, `case_requirements`, `change_log`, `proposal`,
   `uncertainty`, `evidence`, `screening_records`, `synthesis`. Nested object
   schemas are assembled from their own properties rather than emitted as null.
5. Coerce by declared type; satisfy declared enums with the nearest honest
   member (`complete → ok/incomplete`). A field that cannot be sourced is left
   null and listed under `_unmapped_required`; the result is still delivered and
   the gap is repeated in `contract_mapping._audit_advisories`,
   `status.reasons` and `uncertainty.limitations`. A validated analyst
   `extra_fields` entry may fill such a field (or an undeclared field when the
   contract allows extra properties).
6. Always write `result.json` plus `substantive_result.json` (the unmapped
   source of truth) and `contract_mapping.json`.

If the contract demands a field this Skill genuinely cannot source, do **not**
fabricate it.

## Artifacts

`/app/output/`: `result.json`, `substantive_result.json`, `prisma_flow.json`,
`screening_log.json`, `evidence_matrix.json`, `extraction_table.json`,
`quality_appraisal.json`, `synthesis.json`, `protocol.json`,
`contract_mapping.json`, `change_log.json`, `review.md`; plus
`analysis_audit.json` when an overlay was supplied and `prisma_flow.md`.

`/app/work/review/` (from `prepare`): `protocol.json`, `criteria.json`,
`records.json`, `screening_workbook.json`, `extraction_workbook.json`,
`analysis_template.json`.

`templates/` ships reusable JSON/Markdown templates for the search protocol,
criteria, screening record, evidence row, quality appraisal, synthesis claims,
analysis overlay and a copy-paste `case-protocol.md`.

## Reusable utilities

- `scripts/precheck.py` — fast public package pre-check (< 1 s, advisory).
- `scripts/self_test.py` — deterministic self-test (advisory).
- `scripts/resource_guard.py` — ~3× scaled example runtime/RSS guard (advisory).
- `scripts/ab_harness.py` — illustrative scripted same-input A/B, explicitly
  not a model run and not an official score.
- `scripts/evaluate_result.py` — 17-check mechanical completeness checklist for
  any output directory, with `--compare` for two directories (not an official
  score).
- `tests/run_tests.py`, `tests/case_shape_matrix.py`,
  `tests/validate_package.py` — unit/e2e, 28-shape matrix and package checks.

## Adjudicating before the final pass (optional)

`prepare` writes `screening_workbook.json` with one row per record, a pre-filled
suggestion, its evidence and `suggested_basis`. Fill `reviewer_decision`,
`reviewer_reason`, `reviewer` to adjudicate, then run `finalize --screening`.
Dual screening is supported with `reviewer_a`/`reviewer_a_decision` and
`reviewer_b`/`reviewer_b_decision`: agreement is applied and logged; disagreement
becomes `pending` with a `divergence` marker unless an adjudicator fills
`reviewer_decision`. The `--analysis` `adjudications` array is an additional
audited route requiring a reason and resolving locator. Do not edit generated
artifacts by hand.

## Failure handling

See `references/failure-policy.md`. Short version: missing/invalid `case.json` →
empty case, delivered artifacts, `NO_RECORDS` notice, no traceback; unreadable or
missing material → reported per record in `protocol.deviations` and
`status.reasons`; scanned PDF without a text layer → `full_text_not_available`
with the parser error; empty search → honest zero-count PRISMA; contradictory
eligibility text → recorded as a deviation, not silently resolved; rejected
overlay entry → listed in `analysis_audit.json`, never merged. `validate` is
advisory (exit 0; add `--strict` for a CI gate). Runtime utilities always exit 0
and never suppress the delivered review.

## Limits

- No live database access, no inter-library full-text retrieval, no PDF OCR.
- Screening is lexical and rule-based; it is reproducible but not a substitute
  for dual human screening. Disagreement handling supports adjudication, not
  consensus. The analyst overlay can adjudicate with audited reasons and exact
  locators, but it is still reviewed against the supplied text only.
- No meta-analysis or pooled effect estimation from summary statistics.
- Sparse corpora yield `not_classified` directions; the engine then says so
  instead of asserting a direction.

## Minimal example

`examples/minimal-example.md` contains a synthetic case, exact commands and an
excerpt explicitly marked as illustrative output. `examples/synthetic-review/`
is the executable synthetic example used by the test-suite.
`examples/illustrative-ab.json` is the measured output of the scripted
same-input A/B (`scripts/ab_harness.py`), labelled illustrative — not a model run
and not an official score. All examples are explicitly synthetic and are not
organizer cases or benchmark results.
