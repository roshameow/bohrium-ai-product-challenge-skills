# Method

This document explains *why* the engine behaves as it does, so a reviewer can
check the method rather than trust the prose.

## Pipeline

```
case.json + task.md + material files
   │  discover records (arrays, structured files, or one record per document)
   │  link materials to records (declared path, identifier/title, 1:1 order)
   ▼
 prepare ── derive PICO blocks ──► search strings + limits + databases
   │        compile eligibility criteria (declared first, defaults otherwise)
   │        deduplicate (normalized DOI, then title+year)
   │        write protocol.json / criteria.json / workbooks
   ▼
 finalize ─ title/abstract screening (one cell per criterion, per record)
   │        full-text screening (availability gate + criteria)
   │        PRISMA counts and code breakdown
   │        extraction with provenance
   │        design-aware quality / risk-of-bias appraisal
   │        direction / heterogeneity / conflict / gap synthesis
   │        contract adaptation → result.json
   ▼
 validate ─ recompute counts, re-resolve every evidence locator,
            audit the contract, refuse unsupported claims
```

`prepare` and `finalize` are separate only to allow human adjudication in
between. `finalize` alone is a complete, valid run.

## Determinism

The engine is a pure function of: the input directory contents, the declared
policy (defaults loaded from the single constant source
`references/policy.json` into `slr.DEFAULT_POLICY`), the `--run-at` date, and
any authored workbook overrides. It reads files, never the network or the clock
(except the date it records), and it never writes into the input tree. Two runs
with the same inputs and `--run-at` produce byte-identical `result.json`.

Criteria are versioned before screening (`criteria-v1-<digest>`), and every
screening decision, criterion cell, quality domain/overall rating and synthesis
claim carries an attributed `basis = {field, offending_value, limit}`. A dual
screening disagreement is output as `pending` with a `divergence` marker and is
never silently resolved.

## Why rule-based screening is honest here

A lexical screen can only ever say "the supplied text does or does not contain
the declared concepts". The engine never dresses that up as expert judgment:

- a decisive requirement **mismatch** excludes, but only when there is enough
  text to judge (a title-only record is `pending`, not excluded);
- a decisive **unknown** becomes `pending` with the exact missing fact;
- every cell stores its hits, so a reviewer can recompute the decision;
- negation guards prevent "adults **without** diabetes" matching a "type 2
  diabetes" population block and "HbA1c was **not** measured" matching an
  outcome block;
- multi-word blocks also match their adjacent content-word pairs and
  parenthesised abbreviations, so "in type 2 diabetes" and "HbA1c" still match
  "adults with type 2 diabetes" / "glycaemic control (HbA1c)";
- an authored adjudication is stored with the previous decision, the reviewer
  and the reason.

## PRISMA arithmetic

```
identified            = every supplied record (including duplicates/malformed)
duplicates_removed    = collapsed duplicate export rows
screened              = identified − duplicates_removed
excluded_title_abstract
full_text_assessed    = screened − excluded_title_abstract
full_text_not_retrieved   mechanical (no readable full text supplied)
excluded_full_text        eligibility failure with a code
included                  carried into extraction/quality/synthesis
pending                   unresolved gate, retained in uncertainty
```

Both invariants are asserted in `prisma.reconciles` and re-derived by
`validate`. Exclusions at each stage ship a code→records breakdown. Full-text
availability is only a gate when at least one full text exists; a corpus with no
full texts is treated as an abstract-only review with the deviation recorded.

## Direction labels

Directions are verb-level and outcome-agnostic: `increase`, `decrease`,
`no_significant_difference`, `mixed`, `not_classified`. For an HbA1c outcome a
decrease is usually desirable, but the engine does not assert valence; that is
the reviewer's job. This prevents a "reduced risk" sentence in one record and a
"decreased score" sentence in another from being pooled as if they meant the
same thing.

`direction_agreement` is the share of the largest tally among classified
records. A direction claim needs ≥2 classified records and agreement ≥0.6;
otherwise the output is a bounded "split or sparse" claim.

## Heterogeneity and meta-analysis

Effect measures found in the corpus are listed per record. Because summary
statistics are not commensurable across heterogeneous designs and metrics
(`SMD`, `beta`, `%`, `p`), no pooling is performed and
`meta_analysis_reason` says so. Heterogeneity is reported qualitatively:
direction tally, agreement, designs present, mean quality weight.

## Gaps

Gap claims are generated only from the extraction table, e.g. "0 of N included
records report a follow-up duration". They therefore describe **absence of
reporting** in the supplied corpus, which is a factual statement, rather than
absence of effect, which the corpus cannot establish. The boundary claim states
the finite scope and lists the designs present.

## Quality appraisal

See `references/quality-appraisal.md` for the domain tables. The two rules that
matter most: an unreported domain is `unclear` (never `low`), and a stated
risk-raising feature (`non-randomised`, `convenience sample`, `open-label`) is
`high`. The overall rating maps to a bounded synthesis weight and to a sentence
describing how it constrains the conclusion.

## What "partial" means

`partial` means one thing only: **no deliverable could be produced** (the output
directory cannot be written). Everything else is delivered and disclosed.

An empty corpus, a corpus in which every record is excluded, included evidence
below a synthesis threshold, unreadable referenced material, an unmappable
required contract field, an abstract-only deviation or a semantic gap between
the question and the corpus all still produce the full artifact set: protocol,
executable search string, per-record screening with codes and reasons,
reconciling PRISMA, extraction/appraisal for whatever was included, and a review
whose claims are bounded to that evidence. The limit is recorded in `refusals`
(`blocks_delivery: false`), `status.reasons`, `protocol.deviations` and
`uncertainty.limitations`. A pending record is a screening result, not a failure.


## Material linking without declared paths

When a record does not declare a file, the linker only makes unambiguous
matches and records the rule in `run_manifest.material_links`: DOI in the
document text → normalized record title inside the document text → record-id or
numeric token in the file name → one-to-one positional order for the remaining
unmatched records when the counts are equal. Ambiguous or unmatched records are
listed as unlinked rather than guessed (a duplicate row with no file is removed
by deduplication before the full-text gate, so 10 records / 9 unique source files
works). `inspect` previews the links and warns about unlinked records.

## Search intent, query terms and controlled vocabulary

Each concept block carries an `intent` sentence and a `query_terms` list separate
from its screening `terms`. Query terms add parenthesised abbreviations
(`glycaemic control (HbA1c)` → `HbA1c`) and `or`-separated alternatives, so the
executable query is broader than the literal block without silently changing the
screening semantics. The protocol also records the field set, declared
controlled vocabulary (or an explicit "none declared"), execution/search date
and per-block `query_fragment` in `protocol.search.search_blocks`.

## Conflict evidence matrix

For every outcome group `synthesis.conflict_matrix` lists each included record's
reported verb direction, design, quality rating, weight, key result and one
evidence locator. `conflict_detected` is true when both `increase` and `decrease`
occur in the same outcome group. The matrix is stored in `synthesis.json` and
projected into the contract when a `conflict_matrix`/`direction_matrix` field is
declared.

## Bounded proposals and constraints

`proposal` is always populated: proposals derived from extraction gaps and
recorded conflicts, or a bounded fallback when neither exists. Each proposal has
`status: "not_tested"`, `grounded_in` records and explicit `constraints`.
Case-declared constraints (`constraints`, `boundary_conditions`,
`proposal_constraints`, `limitations`, ... anywhere outside the contract/records)
are gathered into `proposal.case_constraints` and repeated on every proposal.
The contract mapping for `constraints` returns the flattened constraint list for
an array schema, or a `{proposal_constraints, case_constraints,
uncertainty_limitations}` object otherwise.

## Evidence-grounded analyst overlay

`finalize --analysis <json>` (see `templates/analysis-overlay.json`) lets the
loaded model contribute summary prose, additional claims, proposals,
adjudications, extraction additions, task-requirement compliance, extra report
sections and contract-allowed extra fields. Every evidence locator is re-resolved
against the actual input; every record reference must be a real record id or raw
id. Accepted entries are tagged as analyst-sourced; rejected entries are recorded
in `analysis_audit.json` with the reason and never enter `result.json`. An
adjudication also requires a reason and a resolving locator and is recorded in
`run_manifest.overrides_applied` and `change_log.json`. `check-analysis`
performs the same validation before the final pass and `locate` converts an exact
quote into a valid locator. `change_log.json` records the criteria version,
applied overrides, dual review and overlay audit; `review.md` is rendered with
search strategy, criteria, every screening row, per-study extraction/quality with
locators, synthesis, conflict matrix, proposals/constraints, uncertainty, case
requirements and the change log.

## Mechanical completeness checklist

`scripts/evaluate_result.py --result <dir> [--input <case-dir>] [--compare <dir>]`
applies 17 structural/evidence checks to any delivered output directory (contract
keys, PRISMA reconciliation, screening coverage/reasons/codes/basis/locators,
criteria version, executable search, claim evidence/basis, uncertainty, bounded
proposals with constraints, conflict matrix, review sections, change log, and
locator re-resolution against the input). It is a reproducible completeness
checklist, not an official rubric score or a model comparison.
