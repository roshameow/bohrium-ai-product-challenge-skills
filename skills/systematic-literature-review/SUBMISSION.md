# Submission — systematic-literature-review

## 好任务 (the real problem)

A systematic review is not a search plus a paragraph. It is a walkable process:
question → searchable structure → executable query with databases/fields/limits →
pre-registered inclusion/exclusion criteria → two screening stages with a reason
and a source location for **every** record → quality appraisal → synthesis that
distinguishes convergence, conflict, gap and unknown. Agents break this chain in
predictable ways: the query degrades into a keyword string, criteria are quietly
relaxed mid-screening, exclusion reasons go missing, quality becomes "high
quality", review claims cannot be traced to a sentence in a paper, and a
task-specific proposal is written without constraints. The result looks like a
review but cannot enter a real research workflow.

This Skill attacks those five joints (query, criteria, screening log, quality,
traceable synthesis), adds an objective conflict evidence matrix and explicit
bounded proposals with constraints, and adds the one thing the task explicitly
rewards: an honest, machine-readable boundary when the supplied corpus cannot
support a conclusion. The boundary never costs the deliverable — the review is
produced and the limit is disclosed as a structured notice (`refusals` with
`blocks_delivery: false`, `status.reasons`, `protocol.deviations`,
`uncertainty.limitations`).

## 好作品 (what it is and how to use it)

`SKILL.md` + a stdlib-only deterministic engine (`scripts/slr.py`,
`scripts/slr_core.py`) that runs the whole chain over whatever the case supplies,
plus an optional evidence-grounded analyst overlay for the loaded model:

- **Protocol:** PICO decomposition with per-block provenance, human-readable
  **intent** and broader **query terms** (abbreviations, `or` alternatives);
  executable `TITLE-ABS-KEY(...)` Boolean string, optional comparator filter,
  databases, field set, execution date, year/language/design limits, declared
  controlled vocabulary (or "none declared"); labels the query as executed
  against the supplied corpus snapshot offline.
- **Criteria:** declared criteria compiled into executable checks with the
  operationalisation recorded verbatim; otherwise PICO-derived defaults;
  mechanical gates labelled. Criteria are versioned (`criteria-v1-<digest>`)
  before screening; an authored change is an audited adjudication.
- **Screening:** every supplied record (including duplicates, malformed entries
  and non-research items) gets a row with per-criterion cells, the first failing
  gate as a code **and** all other failing gates, an attributed
  `basis = {field, offending_value, limit}`, plus a JSON-Pointer or
  file+line+literal-excerpt locator. Records link to supplied material files
  only by unambiguous rules (declared path → DOI in text → title in text →
  record-id/number in filename → positional when counts match), with unlinked
  records reported. Title-only records are `pending`, never excluded; "no
  abstract" never becomes "off topic".
- **PRISMA:** reconciled counts with per-stage code breakdowns; invariants are
  asserted and re-derived by `validate`.
- **Extraction & quality:** design, sample size, follow-up, effect measures, key
  results, limitations, COI, funding, setting — each `reported` with provenance
  or `not_reported` with a note; absent values stay absent. Quality is a
  design-aware domain scale whose cues/weights live in `references/policy.json`;
  unreported = `unclear`, never `low`; every rating carries its basis and maps to
  a bounded synthesis weight.
- **Synthesis & conflicts:** verb-level direction tally, `direction_agreement`,
  qualitative heterogeneity, explicit "meta-analysis not performed" reason,
  `CONFLICT-*` records and an objective **conflict evidence matrix** (outcome
  group × record × direction × design × quality × locator), gap claims grounded
  in the extraction table with record locators (absence of *reporting*, not
  absence of effect), a finite-corpus boundary claim, and attributed bases on
  every claim.
- **Bounded proposals with constraints:** proposals from extraction gaps and
  recorded conflicts (or a bounded fallback), each `status: "not_tested"` with
  `grounded_in` records and explicit constraints, including case-declared
  constraints collected from `constraints`/`boundary_conditions`/etc. Nothing
  experimental, feasible or costed is invented.
- **Evidence-grounded analyst overlay:** `finalize --analysis` accepts `summary`,
  `claims`, `proposals`, `adjudications`, `extraction_additions`,
  `case_requirements`, `extra_sections` and contract-allowed `extra_fields`.
  Every locator is re-resolved against the actual supplied files; every record
  must exist; failures are rejected and listed in `analysis_audit.json`. `locate`
  turns an exact quote into a locator; `check-analysis` validates before the run;
  `change_log.json` records criteria version, overrides, dual review and overlay
  audit; `review.md` renders search strategy, criteria, every screening row,
  per-study extraction/quality with locators, synthesis, conflict matrix,
  proposals/constraints, uncertainty, case requirements and change log.
- **Adaptive contract:** flat/dict/list/JSON-schema/array-schema/prose-rubric
  contracts plus aliases for `criteria`, `search_query`, `constraints`,
  `conflict_matrix`, `case_requirements`, `change_log`, `proposal`, nested
  containers, enums, `additionalProperties:false`, dotted required paths and the
  exact `case_id`. Unmappable required fields are left null and audited; a
  validated overlay field may fill one when the contract allows.
- **Honest failure & templates:** missing/invalid `case.json`, unreadable or
  scanned material, empty search, no included studies, abstract-only corpora,
  contradictory criteria, conflicting evidence — each has a defined response in
  `references/failure-policy.md`. `references/agent-playbook.md` gives the exact
  operational steps; `templates/` ships reusable JSON/Markdown protocol,
  criteria, screening, evidence-row, quality, claim, overlay and case-protocol
  templates for manual reuse or fallback.

Inputs: `/input/case.json`, `task.md`, records and material files (markdown, text,
CSV, JSON, JSONL, PDF text layers). Outputs: `result.json` in the exact declared
contract, plus `prisma_flow.json`, `screening_log.json`, `evidence_matrix.json`,
`extraction_table.json`, `quality_appraisal.json`, `synthesis.json`,
`protocol.json`, `contract_mapping.json`, `change_log.json`, `review.md` (and
`analysis_audit.json` when an overlay is used). Usage is `inspect` → `prepare` →
(`locate`/`check-analysis` → `finalize --analysis`) → `validate` →
`evaluate_result.py`.

Verification utilities shipped in `scripts/`: `precheck.py` (fast public
pre-check < 1 s), `self_test.py` (46 deterministic checks), `resource_guard.py`
(3× example, median timing), `ab_harness.py` (illustrative same-input scripted
A/B), `evaluate_result.py` (17-check mechanical completeness checklist, with
`--compare`), plus `tests/` (51 unit/e2e tests, 30-shape matrix, package
validator).

## 好效果 (evidence, without invented scores)

This package does **not** claim organizer-case scores, rankings or a measured
gain over the base Agent — the platform runs that comparison. What is verifiable
locally is reproduced by the included commands:

- 51 unit/end-to-end tests and a **30-shape synthetic matrix**, all passing
  (including material linking without declared paths, search intent/query terms,
  conflict matrix, proposal/case constraints, overlay validation/rejection,
  contract aliases and extra-field rules);
- deterministic self-test **46/46** checks in 7 groups;
- fast public pre-check and package validation clean, with MANIFEST digests
  verified against shipped bytes;
- 3× resource guard: 30-record scaled example runs with linear inclusion counts
  and PRISMA reconciliation inside the published budgets (median-of-3 timing);
- `evaluate_result.py` reports **17/17** on the shipped example output and on an
  overlay run, and can apply the same mechanical checklist to two output
  directories (`--compare`) for a reproducible verifiability contrast;
- every emitted decision/cell/claim carries `basis = {field, offending_value,
  limit}`; every reported extraction cell, claim, conflict, proposal and case
  requirement locator is re-resolved by `validate` (0 unresolved on the example);
- byte-identical `result.json` across repeated runs (determinism), including
  with the same analyst overlay;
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
supplied file, surfaces each included record's direction in a conflict matrix,
states explicit constraints on every proposal, and declines claims the corpus
cannot carry while still delivering the review.
