# Submission — systematic-literature-review

## 好任务 (the real problem)

A systematic review is not a search plus a paragraph. It is a walkable process:
question → searchable structure → executable query with databases/fields/limits →
pre-registered inclusion/exclusion criteria → two screening stages with a reason
and a source location for **every** record → quality appraisal → synthesis that
distinguishes convergence, conflict, gap and unknown. Agents break this chain in
predictable ways: the query degrades into a keyword string, criteria are quietly
relaxed mid-screening, exclusion reasons go missing, quality becomes "high
quality", and review claims cannot be traced back to a sentence in a paper. The
result looks like a review but cannot enter a real research workflow.

This Skill attacks those five joints (query, criteria, screening log, quality,
traceable synthesis) and adds the one thing the task explicitly rewards: an
honest, machine-readable boundary when the supplied corpus cannot support a
conclusion. The boundary never costs the deliverable — the review is produced,
and the limit is disclosed as a structured notice (`refusals` with
`blocks_delivery: false`, `status.reasons`, `protocol.deviations`,
`uncertainty.limitations`).

## 好作品 (what it is and how to use it)

`SKILL.md` + a stdlib-only deterministic engine (`scripts/slr.py`,
`scripts/slr_core.py`) that runs the whole chain over whatever the case supplies:

- **Protocol:** PICO decomposition with per-block provenance; executable
  `TITLE-ABS-KEY(...)` Boolean string, databases, execution date,
  year/language/design limits; comparator kept as a separate optional filter.
- **Criteria:** declared criteria compiled into executable checks with the
  operationalisation recorded verbatim; otherwise PICO-derived defaults;
  mechanical gates (publication type, full-text availability) explicitly labelled.
  Criteria are fixed before screening; an authored change is an audited
  adjudication, not a silent relaxation.
- **Screening:** every supplied record (including duplicates, malformed entries
  and non-research items) gets a row with per-criterion cells, the first failing
  gate as a code **and** all other failing gates, plus a JSON-Pointer or
  file+line+literal-excerpt locator. Title-only records are `pending`, never
  excluded; "no abstract" never becomes "off topic".
- **PRISMA:** reconciled counts with per-stage code breakdowns; two invariants
  are asserted and re-derived by `validate`.
- **Extraction:** design, sample size, follow-up, effect measures, key results,
  limitations, COI, funding, setting — each `reported` with provenance or
  `not_reported` with a note; absent values stay absent.
- **Quality/risk of bias:** design-aware domain tables; unreported = `unclear`,
  never `low`; rating maps to a bounded synthesis weight and a stated constraint
  on the conclusion.
- **Synthesis:** verb-level direction tally, `direction_agreement`, qualitative
  heterogeneity, explicit "meta-analysis not performed" reason, `CONFLICT-*`
  matrices, gap claims grounded in the extraction table (absence of *reporting*),
  a finite-corpus boundary claim, and evidence locators on every empirical claim.
- **Adaptive contract:** flat/dict/list/JSON-schema/array-schema/prose-rubric
  contracts, nested containers, enums, `additionalProperties:false`, dotted
  required paths, exact `case_id`; unmappable required fields are left null and
  listed in the audit (`_unmapped_required`, `_audit_advisories`) rather than
  being fabricated, while the rest of the result is still delivered.
- **Honest failure:** missing/invalid `case.json`, unreadable or scanned material,
  empty search, no included studies, abstract-only corpora, contradictory
  criteria, conflicting evidence — each has a defined response
  (`references/failure-policy.md`).

Inputs: `/input/case.json`, `task.md`, records and material files (markdown, text,
CSV, JSON, JSONL, PDF text layers). Outputs: `result.json` in the exact declared
contract, plus `prisma_flow.json`, `screening_log.json`, `evidence_matrix.json`,
`extraction_table.json`, `quality_appraisal.json`, `synthesis.json`,
`protocol.json`, `contract_mapping.json`, `prisma_flow.md`, `review.md`.

Usage is three commands (`inspect` → `prepare` → `finalize`, then `validate`), and
`finalize` alone is a complete run. Human adjudication is optional and audited.

## 好效果 (evidence, without invented scores)

This package does **not** claim organizer-case scores, rankings or a measured
gain over the base Agent — the platform runs that comparison. What is verifiable
locally is recorded in `VALIDATION.md` and reproduced by the included commands:

- 34 unit/end-to-end tests and a **28-shape synthetic matrix**, all passing;
- every emitted claim and extraction cell has a locator that `validate`
  re-resolves against the real case/material files; 0 unresolved locators on all
  fixtures;
- PRISMA arithmetic reconciles on every shape, including duplicates, pending
  records, missing full text and abstract-only corpora;
- byte-identical `result.json` across repeated runs (determinism), 500 records in
  0.77 s at 28 MB peak RSS;
- explicit, machine-readable boundary notices for the cases where a baseline
  agent tends to fabricate: no records, no included studies, missing full text,
  unmappable required contract fields, and single-study evidence — each one
  delivered with a full artifact set plus the stated limit;
- a verified gate-status matrix (`tests/status_matrix.py`, 16 synthetic shapes)
  showing the delivered status and the science payload of every shape, so the
  boundary policy is auditable rather than asserted.

The design difference against a one-shot "search and summarise" baseline is
structural, not rhetorical: the baseline can produce prose but cannot answer
"why was record 7 excluded, and where is that written?"; this Skill answers it
with a code, a criterion id, and a literal excerpt from the supplied file, and
declines the claims the corpus cannot carry while still delivering the review.
