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
  mechanical gates (publication type, full-text availability) explicitly
  labelled. Criteria are fixed and versioned (`criteria-v1-<digest>`) before
  screening; an authored change is an audited adjudication, not a silent
  relaxation. Dual-review disagreement is marked and output as `pending`.
- **Screening:** every supplied record (including duplicates, malformed entries
  and non-research items) gets a row with per-criterion cells, the first failing
  gate as a code **and** all other failing gates, an attributed
  `basis = {field, offending_value, limit}`, plus a JSON-Pointer or
  file+line+literal-excerpt locator. Title-only records are `pending`, never
  excluded; "no abstract" never becomes "off topic".
- **PRISMA:** reconciled counts with per-stage code breakdowns; two invariants
  are asserted and re-derived by `validate`.
- **Extraction:** design, sample size, follow-up, effect measures, key results,
  limitations, COI, funding, setting — each `reported` with provenance or
  `not_reported` with a note; absent values stay absent.
- **Quality/risk of bias:** design-aware domain tables published with their
  cues, rating rules and weights in the single constant source
  `references/policy.json`; unreported = `unclear`, never `low`; every domain
  and overall rating carries its basis and maps to a bounded synthesis weight.
- **Synthesis:** verb-level direction tally, `direction_agreement`, qualitative
  heterogeneity, explicit "meta-analysis not performed" reason, `CONFLICT-*`
  matrices, gap claims grounded in the extraction table with record locators
  (absence of *reporting*, not absence of effect), a finite-corpus boundary
  claim, and attributed bases on every claim.
- **Adaptive contract:** flat/dict/list/JSON-schema/array-schema/prose-rubric
  contracts, nested containers, enums, `additionalProperties:false`, dotted
  required paths, exact `case_id`; unmappable required fields are left null and
  listed in the audit (`_unmapped_required`, `_audit_advisories`) rather than
  fabricated, while the rest of the result is still delivered.
- **Honest failure:** missing/invalid `case.json`, unreadable or scanned material,
  empty search, no included studies, abstract-only corpora, contradictory
  criteria, conflicting evidence — each has a defined response
  (`references/failure-policy.md`).

Inputs: `/input/case.json`, `task.md`, records and material files (markdown, text,
CSV, JSON, JSONL, PDF text layers). Outputs: `result.json` in the exact declared
contract, plus `prisma_flow.json`, `screening_log.json`, `evidence_matrix.json`,
`extraction_table.json`, `quality_appraisal.json`, `synthesis.json`,
`protocol.json`, `contract_mapping.json`, `prisma_flow.md`, `review.md`.

Usage is `inspect` → `prepare` → `finalize` → `validate` (and `finalize` alone is
a complete run), all invoked with `python3 -X utf8` from any cwd. Human/dual
adjudication is optional and audited.

Verification utilities shipped in `scripts/`: `precheck.py` (fast public
pre-check < 1 s), `self_test.py` (deterministic self-test),
`resource_guard.py` (~3× shipped example), `ab_harness.py` (illustrative
same-input scripted A/B), plus `tests/` (unit/e2e + 28-shape matrix + package
validator).

## 好效果 (evidence, without invented scores)

This package does **not** claim organizer-case scores, rankings or a measured
gain over the base Agent — the platform runs that comparison. What is verifiable
locally is reproduced by the included commands:

- 39 unit/end-to-end tests and a **28-shape synthetic matrix**, all passing;
- deterministic self-test **34/34** checks in 6 groups;
- fast public pre-check and package validation clean, with MANIFEST digests
  verified against shipped bytes;
- 3× resource guard: 30-record scaled example runs with linear inclusion counts
  and PRISMA reconciliation inside the published budgets;
- every emitted decision/cell/claim carries `basis = {field, offending_value,
  limit}`; every reported extraction cell and claim evidence locator is
  re-resolved by `validate` (0 unresolved on the example);
- byte-identical `result.json` across repeated runs (determinism);
- explicit, machine-readable boundary notices for empty corpus, no included
  studies, missing full text, unmappable required fields, undated/title-only
  records and single-study evidence — each delivered with the full artifact set
  and the stated limit;
- **illustrative same-input scripted A/B** (`examples/illustrative-ab.json`,
  labelled `illustrative_scripted_ab_not_model_run`, not a model run, not an
  official score): on the 8-item checklist the naive single-pass baseline arm
  measures 1/8 (12.5) and the Skill arm 8/8 (100.0), delta 87.5. The official
  base-vs-Skill comparison is generated by the platform, not claimed here.

The design difference against a one-shot "search and summarise" baseline is
structural, not rhetorical: the baseline can produce prose but cannot answer
"why was record 7 excluded, and where is that written?"; this Skill answers it
with a code, a criterion id, an attributed basis and a literal excerpt from the
supplied file, and declines the claims the corpus cannot carry while still
delivering the review.


### Reproducible identity and outcome checks

Run `python3 -B selftest.py` from this directory. The synthetic example checks six input orders for two conflicting DOI records and one unkeyed record with the same title/year, prevents ambiguous source ownership and distinguishes the named outcome from a secondary metric. It is a regression test, not an official benchmark. Coverage is limited to supplied documents; uncertain record identity, alternative reports of one study, and complex multi-outcome sentences require manual review before interpreting counts or conclusions.
