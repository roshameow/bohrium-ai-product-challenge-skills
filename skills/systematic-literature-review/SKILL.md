---
name: systematic-literature-review
description: Run a complete, reproducible systematic literature review over a supplied corpus — PICO/question decomposition, executable Boolean search strings with database/field/date/language limits, versioned inclusion/exclusion criteria, record-level title-abstract and full-text screening with a reason and evidence locator for every record, PRISMA counts that reconcile with no silent skips, an extraction table with provenance, design-aware quality/risk-of-bias appraisal, direction/heterogeneity/conflict synthesis, and an explicit evidence-boundary notice (never a silently truncated or fabricated claim) when the corpus cannot support a conclusion while the best-effort review is still delivered. Use for 系统性文献综述, 文献筛选与纳排, PRISMA 流程图, 证据表, 质量评价/偏倚风险, 检索式构造, 证据综合 and research-gap analysis when a finite corpus (records, PDFs, markdown/CSV/JSONL exports) is supplied.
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

## When to use / when not to

Use when the task supplies a finite set of bibliographic records and/or source
documents plus a research question, and asks for screening, a review, an
evidence table, a PRISMA-style flow, quality appraisal, synthesis, gaps, or a
trend/eligibility assessment over that evidence base.

Do not use it for live database retrieval (the runtime is offline), single-paper
close reading/translation, manuscript polishing, or fact-checking the original
papers. It does not replace human adjudication: its screening is rule-based and
reproducible, not consensus.

## Runtime and entry points

- Read: `/input/case.json`, `/input/task.md`, and the material files they name.
- Work: `/app/work`; final artifacts: `/app/output`.
- Engine: `/skills/weekly-skill/scripts/slr.py` (+ `slr_core.py`), Python 3.8+,
  standard library only, no network.
- Result: `/app/output/result.json` with **all** original `output_contract`
  fields and the exact `case_id`.
- One constant source: `/skills/weekly-skill/references/policy.json` holds every
  enforced threshold, quality rubric domain/cue/weight, packaging limit and
  guard budget. Engine, tests, pre-check, resource guard and A/B harness read it;
  documentation quotes it rather than keeping a second copy.
- Verification utilities (all advisory, exit 0, never edit `/app/output`):
  `scripts/precheck.py` (public package pre-check, < 1 s),
  `scripts/self_test.py` (deterministic self-test),
  `scripts/resource_guard.py` (~3× scaled example),
  `scripts/ab_harness.py` (illustrative scripted same-input A/B).
  Run every command with `python3 -X utf8` and `PYTHONDONTWRITEBYTECODE=1` so
  no cache files are created inside the Skill directory.

Quick start (a complete run is three commands; absolute paths work from any cwd):

```bash
mkdir -p /app/work /app/output
python3 -X utf8 /skills/weekly-skill/scripts/slr.py inspect \
  --input /input --out /app/work/case_inspection.json
python3 -X utf8 /skills/weekly-skill/scripts/slr.py prepare \
  --input /input --out-dir /app/work/review --run-at <YYYY-MM-DD>
python3 -X utf8 /skills/weekly-skill/scripts/slr.py finalize \
  --input /input --out-dir /app/output --run-at <YYYY-MM-DD>
python3 -X utf8 /skills/weekly-skill/scripts/slr.py validate \
  --input /input --result /app/output/result.json
```

`finalize` already screens, extracts, appraises, synthesises and maps the
contract, so a single `finalize` call is a valid complete run. `prepare` exists
so a reviewer can inspect the protocol/criteria and adjudicate before the final
pass. Write `result.json` early: `finalize` writes it before any optional extra
work, so an interrupted run still leaves an honest artifact.

Self-check from the package root (advisory):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/precheck.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/resource_guard.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/ab_harness.py --out examples/illustrative-ab.json
```

## What the engine derives (and from what)

### 1. Question and PICO decomposition

Explicit `population`/`intervention`/`comparator`/`outcome` fields win. Otherwise
the question is segmented on stop-words and punctuation into concept blocks, or
`search_terms`/`keywords`/`concepts` are used. Each block records its own
provenance (`case:/population`, `question segmentation`, ...). Blocks are printed
in `protocol.concept_blocks` so a reader can see exactly what was searched.

### 2. Search strategy

For each block the engine emits a Boolean fragment of declared terms (quoted
phrases, `OR`-joined) and joins all blocks with `AND`, producing an executable
`TITLE-ABS-KEY(...)` string plus the plain Boolean string. Databases come from
the case, else from record provenance fields, else are reported as "none
supplied". The protocol records the **execution date**, the field set, the
database list, and the year/language/design limits. Offline, the query is
evaluated against the supplied corpus snapshot; the protocol says so explicitly
and the counts are labelled corpus counts, never database hit counts.

### 3. Eligibility criteria (compiled before screening)

Declared `inclusion_criteria`/`exclusion_criteria` are compiled into executable
criteria and the operationalisation is recorded verbatim: a criterion that names
a year range becomes a date check, a language becomes a language check, a design
becomes a design-cue check, otherwise its salient terms become a lexical check.
When no criteria are declared, defaults are generated from the PICO blocks:
title/abstract must cover **all** required PICO blocks (population, intervention,
outcome when declared) — a coverage failure excludes, and a title-only record is
`pending`, not excluded. Mechanical gates (publication type; full-text
availability) are always added and labelled as mechanical.

Full-text availability is a hard gate **only when the corpus contains at least
one full text**. If no record has a full text at all, the engine records the
deviation "abstract-only corpus", screens/extracts at abstract level and says so
in `protocol.deviations` and `uncertainty.limitations`.

Criteria are versioned before screening: `protocol.eligibility.criteria_version`
and `run_manifest.criteria_version` record `criteria-v1-<digest>` over the exact
compiled criteria object. Screening never silently relaxes them; an authored
override is stored as an adjudication with reviewer, previous decision and
reason (`run_manifest.overrides_applied`). Every decision and every criterion
cell carries an attributed `basis` object
`{"field": ..., "offending_value": ..., "limit": ...}` naming the judged
dimension, the value actually observed (or the missing state) and the threshold
or allowed set applied.

### 4. Screening, record by record

Every supplied record — malformed, duplicate, off-topic, pending — gets one row
in `screening_log.json` and one row in the evidence matrix. Each row carries:

- `title_abstract` and (when reached) `full_text` decisions;
- the criterion that decided it, its cells for every criterion, and the
  **first failing gate** as `exclusion_code` (plus all other failing gates);
- an attributed `basis` on the final decision and on each criterion cell
  (`field`, `offending_value`, `limit`);
- an evidence locator: a JSON Pointer into `case.json`, or `{path, line,
  excerpt}` into a material file. Excerpts are literal substrings.

Derived decision rules: a decisive requirement `mismatch` excludes; a decisive
`unknown` defers to `pending`; an exclusion criterion must be affirmatively
matched. Missing metadata is never turned into an exclusion. Duplicates collapse
on a shared normalized DOI, or on identical normalized title + year only if
that title/year does not point to multiple DOIs. Records without a DOI in a
conflicting cluster stay separate for manual review. Do not equate a count of
included reports with a count of independent studies.

**Before using the synthesis:** inspect ambiguous titles and material links. Do not attach a paper by list position. Links inferred from an exact filename stem or title/header must be unique in both directions. Check the declared file yourself if its content contradicts the record. A retrieved document mentioning a title only in its bibliography does not establish identity. Compare `included_records` with the final inclusion decisions. Read the outcome-bearing clause: a runtime improvement does not imply an error reduction. Mixed outcomes, long paraphrases and implicit subjects still need review; an unclassified result is not a null result.

### 5. PRISMA counts

`prisma_flow.json` records identification, duplicate removal, title/abstract
screening, full-text assessment, full-text-not-retrieved, full-text exclusions,
inclusions and pending. Two invariants are enforced and re-checked by
`validate`:

```
identified = duplicates_removed + screened
full_text_assessed = full_text_not_retrieved + excluded_full_text + included + pending
```

Every stage's excluded set has a code breakdown (`exclusion_code` → record ids),
so a reader can recount the funnel. `counts.reconciles` is `false` only if the
arithmetic is impossible, and that is treated as a run failure.

### 6. Extraction with provenance

For each included record: design, sample size, follow-up, effect measures,
key result sentences, limitations, competing interests, funding and setting.
Each cell is `reported` (with locator), `not_reported` (with an explicit note)
or `unknown`. Regexes are conservative (an `n =`/`N participants` form, a
`12 weeks`/`12-week follow-up` form, `OR|RR|HR|SMD|MD|β|p|%|95% CI`); anything
absent stays `not_reported` instead of being guessed. `uncertainty.not_reported_fields`
counts, per field, exactly which records do not report it.

### 7. Quality / risk of bias

A documented, design-aware domain set (`experimental`, `observational`,
`modeling`, `review`, `other`) published with its cues, rating rules and
weights in `references/policy.json` (and described in
`references/quality-appraisal.md`). Each domain is `low` (a feature that lowers
risk is reported), `high` (a feature that raises risk is stated), or `unclear`
(not reported — never silently "low"), and carries its own attributed `basis`.
Overall: `high` if any domain is high; `unclear` if nearly all are unclear;
else `some_concerns`/`low`; the appraisal carries an overall `basis`. The
overall rating maps to a synthesis weight and to an explicit statement of how
it constrains the conclusion.

### 8. Synthesis, conflicts, gaps

Outcome groups come from the declared outcome blocks. The engine classifies the
**verb direction** of the key result (`increase`, `decrease`,
`no_significant_difference`, `mixed`, `not_classified`) — never a clinical
valence — tallies it per group, and reports `direction_agreement` and a
qualitative heterogeneity record. Meta-analysis is explicitly **not performed**
when effect measures are not commensurable, with the reason recorded.

A direction claim is emitted only when ≥2 records are classifiable and agreement
≥ 0.6; otherwise a bounded "split or sparse" claim is emitted. Each claim
records its attributed `basis` (observed tally/agreement vs the threshold in
`policy.json`) and resolvable evidence locators. Opposite directions produce a
`CONFLICT-*` entry listing both sides. Gap claims are grounded in the extraction
table ("0 of N records report follow-up") with record locators identifying the
records whose cells are `not_reported` (absence has no positive excerpt), so
they state absence of *reporting*, not absence of effect. A boundary claim
states the finite-corpus scope.

### 9. Bounded proposals

When the case asks for a recommendation, `proposal`/`recommendations`/
`next_steps` is derived from extraction gaps and recorded conflicts, each with
`status: "not_tested"` and explicit constraints ("no effect size, feasibility or
resource estimate is claimed"). Nothing experimental is invented.

### 10. Honest status and evidence boundaries

The delivered result is graded on the review that was actually produced, so the
engine **delivers first and discloses second**. `complete` means the artifacts
were written: every supplied record was processed, the PRISMA counts reconcile,
the contract was mapped. `partial` is reserved for the one case where no
deliverable exists at all (nothing can be written to the output directory) —
it is never used to downgrade a review that is in fact delivered.

A corpus that cannot support a synthesis still gets a full deliverable: the
protocol, the executable search string, the per-record screening with exclusion
codes and reasons, a reconciling PRISMA funnel, the extraction/appraisal tables
for whatever was included, and a review whose claims are explicitly bounded.
What the corpus cannot carry is reported as a **boundary notice** — the same
fact that used to become `partial`:

| notice code | situation | what is still delivered |
|---|---|---|
| `NO_RECORDS` | the case supplied no records or documents | protocol, search string, zero-count PRISMA, empty-corpus statement |
| `NO_INCLUDED_STUDIES` | every record was excluded or left pending | full screening log with exclusion codes, PRISMA funnel, exclusion-pattern review |
| `INSUFFICIENT_EVIDENCE_FOR_SYNTHESIS` | included records are below the declared synthesis minimum | bounded single-study wording, no pooled direction |
| `QUESTION_NOT_SPECIFIED` | no research question could be located | concept blocks from terms/keywords, generic criteria, explicit statement of the gap |

Notices appear in `refusals` (with `blocks_delivery: false`, `scope` and
`effect`), in `status.reasons`, and in `uncertainty.limitations`; they never
change `status.state`. A pending record is a legitimate screening output: it is
counted, listed in `uncertainty.unresolved_records` and is not a failure.

## Output contract adaptation

1. Find the contract under `output_contract`, `output_schema`, `result_schema`,
   `expected_output`, `rubric`, `checklist`, `deliverables`, a nested
   `task.*` equivalent, or the documented default when absent.
2. Classify its form: `flat_mapping`, `fields_dict`, `field_list`,
   `json_schema`, `array_schema`, `checklist_fields`, `checklist_prose`,
   `absent`. `contract_mapping.json` records the form and pointer.
3. Emit exactly the declared fields; when `additionalProperties` is `false`,
   emit nothing else except `case_id`. Preserve the exact `case_id` and the
   pointer it came from.
4. Map by normalized field name (see `OUTPUT_CONTRACT.md`). Nested object
   schemas are assembled from their own properties rather than emitted as null.
5. Coerce by declared type; satisfy declared enums with the nearest honest
   member (`complete → ok/incomplete`). A field that cannot be sourced is left
   null and listed under `_unmapped_required`; the result is still delivered and
   the gap is repeated in `contract_mapping._audit_advisories`,
   `status.reasons` and `uncertainty.limitations`.
6. Always write `result.json` plus `substantive_result.json` (the unmapped
   source of truth) and `contract_mapping.json`.

If the contract demands a field this Skill genuinely cannot source, do **not**
fabricate it: leave it null, keep the audit trail (`_unmapped_required`,
`_enum_violations`, `_audit_advisories`) and state the gap in the review. The
rest of the result is still a complete, usable deliverable.

## Artifacts

`/app/output/`: `result.json`, `substantive_result.json`, `prisma_flow.json`,
`screening_log.json`, `evidence_matrix.json`, `extraction_table.json`,
`quality_appraisal.json`, `synthesis.json`, `protocol.json`,
`contract_mapping.json`, `prisma_flow.md`, `review.md`.

`/app/work/review/` (from `prepare`): `protocol.json`, `criteria.json`,
`records.json`, `screening_workbook.json`, `extraction_workbook.json`.

## Adjudicating before the final pass (optional)

`prepare` writes `screening_workbook.json` with one row per record, a
pre-filled suggestion, its evidence and `suggested_basis`. Fill
`reviewer_decision`, `reviewer_reason`, `reviewer` to adjudicate, then:

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py finalize --input /input \
  --out-dir /app/output --screening /app/work/review/screening_workbook.json
```

Dual screening is supported by filling `reviewer_a`, `reviewer_a_decision`,
`reviewer_b`, `reviewer_b_decision`. Agreement is applied and logged; a
disagreement is output as `pending` with a `divergence` record and listed in
`run_manifest.dual_review` and `uncertainty.limitations` (never a silent
choice), unless an adjudicator fills `reviewer_decision`/`reviewer` as well.
Overrides are recorded with the previous decision and attributed basis, so the
audit shows both the rule and the human judgment. Do not edit generated
artifacts by hand.

## Failure handling

See `references/failure-policy.md`. Short version: missing `case.json` or
invalid JSON → empty case, delivered artifacts, `NO_RECORDS` notice, no
traceback; unreadable or missing material → reported per record, in
`protocol.deviations` and in `status.reasons`; scanned PDF without a text layer
→ `full_text_not_available` with the parser error; empty search result → an
honest zero-count PRISMA, not a failed run; contradictory eligibility text → the
conflict is recorded as a deviation, not silently resolved. `validate` is
advisory (exit 0, problems listed); add `--strict` to make it a CI gate.
`precheck.py`, `self_test.py`, `resource_guard.py`, `ab_harness.py` and package
`validate_package.py` report findings as JSON; the runtime utilities always
exit 0, and no corpus limitation or unmappable field suppresses the delivered
review.

## Limits

- No live database access, no inter-library full-text retrieval, no PDF OCR.
- Screening is lexical and rule-based; it is reproducible but is not a
  substitute for dual human screening. Disagreement handling is support for
  adjudication, not consensus.
- No meta-analysis or pooled effect estimation from summary statistics.
- Sparse corpora yield `not_classified` directions; the engine then says so
  instead of asserting a direction.

## Minimal example

`examples/minimal-example.md` contains a synthetic case, the exact commands and
an excerpt explicitly marked as illustrative output. `examples/synthetic-review/`
is the executable version used by the test-suite. `examples/illustrative-ab.json`
is the measured output of the scripted same-input A/B (`scripts/ab_harness.py`),
labelled illustrative — it is not a model run and not an official score. Both
examples are explicitly synthetic and are not organizer cases or benchmark
results.
