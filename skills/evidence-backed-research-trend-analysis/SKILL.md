---
name: evidence-backed-research-trend-analysis
description: >-
  Build an evidence-gated research-frontier and trend analysis from a supplied
  corpus: annual publication trend with explicit year basis and changepoint
  detection, topic evolution with phases, per-phase representative works, and
  scope-bounded research gaps. Use for 研究前沿、趋势分析、时间趋势、主题演化、
  代表作选取、研究空白、文献综述、选题评估、frontier/trend/review analysis when
  a case supplies a finite set of sources (records, text or PDFs) plus an
  output contract and asks what a field has done, where it is going and what is
  still open.
---

# Evidence-backed research trend analysis

Turn a finite, supplied corpus into four *checkable* products — a time trend, a
topic evolution with explicit phases, representative works per phase, and
scope-bounded research gaps — where **every number is derivable from the record
table and every claim is anchored to an exact source passage**.

This Skill does not search the web, does not claim global recall, and never
promotes "the first N search hits" to a frontier, keyword heat to a trend, a
renamed term to an emerging topic, the most-cited papers to the
representatives, or "not found" to a research gap. Absence in the supplied
corpus is reported as a retrieval-scope gap, never as universal absence.

## When to use it

- The case supplies a research question, a finite corpus of sources (structured
  records, text, or PDFs), and an `output_contract`, and asks for
  `时间趋势 / 主题演化 / 代表作 / 研究空白 / 前沿判断 / 选题评估`.
- You must make the time-window, topic-merge and representative-work decisions
  auditable rather than asserted.
- You can spend the budget reading sources once and deriving statistics locally.

Do not use it for live/global retrieval, full-text systematic review, or
statistical meta-analysis.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the material files they name |
| Work area | `/app/work` (`analysis.json`, `materials.json`, `inspect.json`) |
| Final artifacts | `/app/output` (`result.json` + audit artifacts) |
| Installed Skill path | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only; no install, no network |
| Determinism | byte-identical core artifacts for identical input, analysis and policy |

`/app/output/result.json` keeps the exact `case_id` and **every field, name and
type of the real `output_contract`**. A required contract field that no supplied
evidence can populate is left null and reported, which forces `partial` instead
of invention. Read the actual `/input/case.json`; a filename or label is not
evidence.

## The four-step protocol (prepare -> author -> finalize -> validate)

```bash
mkdir -p /app/work /app/output

# 1. inspect (no state written): contract, materials, detected records
python3 /skills/weekly-skill/scripts/trend.py inspect \
  --input /input --out /app/work/inspect.json

# 2. prepare: inventory sources, normalise any structured records, and write
#    an editable authoring scaffold plus an honest partial result.json.
#    When the case already supplies structured records (inside case.json or a
#    JSON/JSONL material), the scaffold pre-fills a *resolvable* evidence entry
#    (a JSON pointer or a file path with the exact title) for each row, so the
#    Agent verifies and extends real evidence instead of guessing. A pre-filled
#    entry is kept only when it actually resolves.
python3 /skills/weekly-skill/scripts/trend.py prepare \
  --input /input --work /app/work --output /app/output

# 3. author (the Agent, not the script): read every actual source and fill
#    /app/work/analysis.json -- one record per source, each with a resolvable
#    locator + exact excerpt, plus evidence-gated evolution/gap claims.
#    See OUTPUT_CONTRACT.md for the schema.

# 4. finalize: derive the four products deterministically and adapt the contract
python3 /skills/weekly-skill/scripts/trend.py finalize \
  --input /input --work /app/work --output /app/output

# 5. validate: recompute every count and resolve every evidence pointer
python3 /skills/weekly-skill/scripts/trend.py validate \
  --input /input --work /app/work --output /app/output
```

`finalize` writes `result.json`, `substantive_result.json`,
`trend_table.json`, `trend_statistics.json`, `topic_evolution.json`,
`research_gaps.json`, `coverage.json`, `coverage_table.json`, `screening.json`,
`evidence_matrix.jsonl`, `contract_mapping.json` and `REPORT.md`. Re-running
`render --output /app/output` rebuilds `REPORT.md`. The screening protocol
(`screening_protocol`) records the prospective search/screening scope and each
record's inclusion decision; `run_manifest.change_records` records what each
stage produced.

## What each product requires

1. **Time trend** — declare one `year_basis` (`printed`, `online` or
   `preprint`) and record every alternative candidate year per source. The
   engine computes annual counts, year-over-year growth, CAGR and a least-squares
   slope, and separates a **sustained level shift** (a changepoint that persists
   for at least two following years) from a **single-year fluctuation** (never
   called a trend). `time_trend.statistics` adds the slope standard error and
   95% interval, R² and per-year Poisson count intervals, and
   `time_trend.changepoint_rule` states the exact thresholds used.
   `year_basis_sensitivity` recomputes the whole distribution under every
   declared basis and states whether the conclusion changes.
2. **Topic evolution** — every topic gets a first year, last year and per-year
   counts. Appearance and decline are derived from counts; **merge, split and
   term drift are honoured only when the author supplies a real excerpt**,
   otherwise they are listed as rejected/incomplete. Phases come from detected
   changepoints or from explicitly declared, evidenced phase boundaries.
3. **Representative works** — a stated selection rule: per phase, per topic the
   earliest record (origin) and the latest record (activity), plus every
   multi-topic bridging work, plus supplied citation leaders *only when a
   citation count is actually supplied*. Every selected work carries a
   `justification`; works beyond the declared cap are disclosed under
   `capped_out`; per-phase topic coverage and `citation_handling` (supplied vs
   missing counts) are reported. A single global citation ranking is never used.
   The coverage table (`coverage_table`) tabulates per-year, per-phase and
   topic×phase counts so the coverage claim is independently checkable.
4. **Research gaps** — every gap is a bounded claim with `raised_by` records, a
   required `checked_scope`, explicit inclusion/exclusion criteria and an
   `absence_statement`. A "repeatedly raised" gap needs at least three records
   spanning two years or two phases; a gap with a resolving record is rejected;
   every accepted gap carries `not_global_absence: true`. When no gap is
   defensible the result says so with `no_defensible_gap: true`, a
   `refusal_reason` and a `NO_DEFENSIBLE_GAP` refusal — an honest refusal, not a
   failure.

## Machine-readable refusals and honest limits

Every limitation the run cannot resolve is emitted as a `refusals[]` entry
`{code, scope, reason, detail?}`: `NO_RECORDS`, `NO_DATED_RECORDS`,
`TREND_NOT_SUPPORTED`, `NO_DEFENSIBLE_GAP`, `REJECTED_GAP_CLAIMS`,
`REJECTED_TOPIC_RELATIONS`, `REJECTED_TOPIC_ALIASES`, `UNRESOLVED_EVIDENCE`,
`UNDATED_RECORDS`, `AMBIGUOUS_DATES`, `DUPLICATE_RECORDS`,
`LOCATOR_ONLY_EVIDENCE`, `MERGE_CANDIDATES_PENDING`. `partial` is reserved for
genuinely unresolved work (a failed excerpt, a rejected authored claim, an
unmappable required field); a fully executed run that is merely descriptively
inconclusive stays `complete`.

## Contract and case-id robustness

The engine finds the contract wherever it is declared (`output_contract`,
`output_schema`, `result_contract`, `result_format`, `rubric`, `checklist`,
`deliverables`, nested equivalents) and classifies its form: flat mapping,
fields dict, field list, JSON schema, array schema, checklist(fields) or
checklist(prose). A prose rubric has no field names, so the documented default
shape is emitted. The exact `case_id` is searched for at the top level and,
failing that, depth-bounded under `caseId`/`id`/`task_id`/`sample_id`/`item_id`;
the pointer is recorded in `contract_mapping.json`.

## Non-negotiable invariants

1. **Contract first.** Copy the exact `case_id`; preserve required field names,
   types, enums and strict extra-field rules. Never substitute this Skill's
   schema for the case's.
2. **One record per supplied source.** Include excluded, unreadable and
   metadata-only items; never silently drop one.
3. **Evidence before claim.** A record or an evolution/gap claim needs a
   resolvable path/pointer, a locator and a short exact excerpt. Unevidenced
   claims fail validation rather than passing as prose.
4. **No absence as discovery.** "Not in the corpus" is a retrieval gap with a
   stated scope, not a fact about the literature.
5. **Basis and policy are explicit.** State the year basis, the window rule and
   the merge rule; a different basis that changes the conclusion is reported.
6. **Separate fact, calculation, inference, proposal and unknown.**
7. **Finite-snapshot wording.** Say "the N supplied sources", not "the field".
8. **Honest partials.** An inaccessible source or an unmapped required field
   yields `partial` with a reason, never a fabricated value. Every honest limit
   is also emitted as a machine-readable `refusals[]` entry.
9. **Synonyms need evidence.** Surface forms are never merged automatically;
   `merge_candidates` are listed and a `topic_aliases` entry merges them only
   with an exact evidence excerpt. Duplicate-looking records are retained and
   reported, never silently dropped.

## Failure policy (short form)

| Condition | Handling |
|---|---|
| No dated records | descriptive trend, `undated` list, no trend claim |
| Missing year for some records | excluded from the distribution, counted and reported |
| Single-year spike | reported as fluctuation, not as a trend |
| One-year or two-year corpus | `trend_supported: false`, descriptive snapshot, `TREND_NOT_SUPPORTED` |
| Ambiguous / fuzzy date field | declared basis used; disclosed in `uncertainty.ambiguous_dates`; `AMBIGUOUS_DATES` |
| Duplicate-looking records | retained and grouped; `DUPLICATE_RECORDS` |
| No defensible gap | `no_defensible_gap: true` + `NO_DEFENSIBLE_GAP`; run stays `complete` |
| Synonym / abbreviation topics | surfaced in `merge_candidates`; merged only via an evidenced `topic_aliases` |
| Ambiguous topic term | kept as separate labels unless merge evidence is supplied |
| Topic merge without evidence | listed in `rejected_or_incomplete_relations` |
| Huge corpus | `policy` caps phases and per-topic representatives; batch by source |
| Conflicting evidence | recorded as an `unresolved_conflict` gap, both sides kept |
| Missing permission / unreadable source | record kept with `access`, evidence `locator_only`, `partial` |
| Malformed input JSON | fails closed with a message, no traceback, partial result kept |
| Empty corpus | honest empty result and `partial`/`failed` status |

Full rules: `references/time-window-rules.md`,
`references/topic-evolution-rules.md`,
`references/representative-and-gap-rules.md`,
`references/contract-adaptation.md`, `references/failure-policy.md`.

## Self-check before delivery

```bash
python3 /skills/weekly-skill/tests/run_tests.py         # 104 checks incl. a 45-entry matrix
python3 /skills/weekly-skill/tests/validate_package.py  # packaging limits and hygiene
```

The case-shape matrix (`tests/case_shape_matrix.py`, summarised in
`references/case-shape-matrix.md`) exercises flat/nested/array/rubric/checklist
contracts, `case_id` in several positions, tiny and 120/150-record corpora,
one/two-year corpora, a single-year spike, missing/ambiguous dates, duplicates,
CJK titles, evidenced and unevidenced topic merges, no-defensible-gap and
bounded-proposal cases, supplied-only citation leaders, unmappable nested
required fields, enum status fields, and the additive deliverables (coverage
tables, trend statistics, screening protocol, representative justification and
cap disclosure, change records).

`VALIDATION.md` records what those checks cover and what remains unverified.
