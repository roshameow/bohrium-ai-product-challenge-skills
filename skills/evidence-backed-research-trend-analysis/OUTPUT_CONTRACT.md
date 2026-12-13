# Output contract and authoring schema

The actual case's `output_contract` has precedence over everything here.
`result.json` must contain the exact `case_id` and every declared field with the
declared type. Add other keys only when the contract permits or the runtime
requires it.

## 1. What the Agent authors: `/app/work/analysis.json`

Produced as a scaffold by `trend.py prepare` and then filled from the **actual**
sources.

```json
{
  "case_id": "exact case id",
  "research_question": "the question actually asked",
  "year_basis": "printed | online | preprint",
  "year_basis_note": "how the year was read from each source",
  "corpus_mode": "closed_supplied",
  "policy": {},
  "records": [ { "...": "see below" } ],
  "phases": [ { "phase_id": "P1", "label": "...", "start": 2016, "end": 2019,
                "basis": "why", "evidence": [ {"path": "...", "excerpt": "..."} ] } ],
  "topic_aliases": [ { "canonical": "solid electrolyte",
                       "variants": ["solid-electrolyte"],
                       "evidence": [ {"path": "...", "locator": "...",
                                      "excerpt": "exact text"} ] } ],
  "topic_relations": [ { "type": "merge|split|term_drift",
                         "topics": ["a","b"], "at_year": 2019,
                         "statement": "...", "confidence": "moderate",
                         "evidence": [ {"path": "...", "locator": "...",
                                        "excerpt": "exact text"} ] } ],
  "gap_claims": [ { "...": "see gaps" } ],
  "conflict_claims": [ { "...": "see gaps" } ],
  "screening": { "search_strategy": "...", "databases": [],
                 "inclusion_criteria": ["..."], "exclusion_criteria": ["..."] },
  "conflicts": [], "biases": [], "sources": []
}
```

### Record row

```json
{
  "record_id": "R01",
  "source_path": "materials/paper-01.pdf",
  "title": "...",
  "authors": "...",
  "year": 2019,
  "online_year": 2018,
  "preprint_year": 2017,
  "source_type": "journal_article | review | preprint | conference_paper | protocol | dataset | book_chapter | thesis | report | editorial | commentary | abstract | other | unknown",
  "access": "full_text | partial_text | abstract | metadata_only | unreadable | missing",
  "topics": ["interface stability", "stack pressure"],
  "citations": 42,
  "evidence": [
    {"path": "materials/paper-01.pdf", "locator": "printed p.3, abstract",
     "excerpt": "short exact passage from that source", "level": "full_text"}
  ]
}
```

Rules:

- one row per **supplied source**, including excluded/unreadable items;
- `year` (and any alternative year) must come from the source text;
- `topics` are the author's controlled labels, normalised to lower case;
- `citations` may be supplied only when the source or metadata really contains
  it — a missing count is omitted, never guessed;
- every row needs at least one `evidence` entry with a real path/pointer, a
  locator and an exact excerpt (or an honest `locator_only` for binary files).

### Gap / conflict claim

```json
{
  "gap_id": "GAP1",
  "type": "repeatedly_raised_unresolved | method_boundary | unresolved_conflict | evidence_limitation | bounded_proposal",
  "statement": "bounded claim",
  "raised_by": ["R07", "R09", "R10"],
  "resolved_by": [],
  "checked_scope": {"corpus": "all supplied sources", "years": "2016-2024"},
  "inclusion_criteria": ["..."],
  "exclusion_criteria": ["..."],
  "absence_statement": "no supplied source resolves this within the scope above; this is a retrieval-scope gap, not proof of global absence",
  "evidence": [{"path": "...", "locator": "...", "excerpt": "..."}],
  "confidence": "low | moderate | high"
}
```

## 2. What the engine writes: `/app/output`

| File | Meaning |
|---|---|
| `result.json` | contract-adapted result: exact `case_id`, every declared field |
| `substantive_result.json` | full substantive result before contract adaptation |
| `trend_table.json` | the annual distribution, growth, changepoints and sensitivity |
| `trend_statistics.json` | slope SE + 95% CI, R², and per-year Poisson count intervals |
| `topic_evolution.json` | topics, co-occurrence, phases and events |
| `research_gaps.json` | accepted gaps plus rejected/incomplete claims |
| `coverage.json` | finite-snapshot scope statement and counts |
| `coverage_table.json` | per-year, per-phase and topic×phase coverage tables |
| `screening.json` | prospective search/screening protocol and per-record decisions |
| `evidence_matrix.jsonl` | one row per record/claim evidence entry with its verdict |
| `contract_mapping.json` | field-by-field adaptation decisions |
| `REPORT.md` | human-readable report derived from the artifacts |

## 3. Contract adaptation rules

`scripts/trend.py` discovers the contract wherever it appears
(`output_contract`, `output_schema`, `result_contract`, `expected_output`, …)
and maps declared fields to substantive fields by normalised name:

| Declared field (normalised) | Source |
|---|---|
| `case_id` | exact `case_id` |
| `status` / `state` | `status` object, or `status.state` when a string is declared |
| `summary` / `answer` / `conclusion` / `result` | generated bounded summary |
| `time_trend` / `trend` / `frontier` / `temporal_trend` | `time_trend` |
| `topic` / `evolution` / `themes` | `topic_evolution` |
| `phase` / `phases` / `stages` | `topic_evolution.phases` |
| `representative_works` / `key_works` / `landmarks` | `representative_works` |
| `gaps` / `research_gaps` / `open_questions` | `research_gaps` |
| `evidence` / `evidence_matrix` | `evidence_matrix` |
| `sources` / `references` | `sources` |
| `uncertainty` / `limitations` | `uncertainty` |
| `refusals` / `not_claimed` / `unsupported` | `refusals` (machine-readable codes) |
| `coverage` / `scope` | `scope` |
| `claims` / `findings` | flattened deterministic claim list |
| `confidence` | derived from status |
| `coverage_table` / `coverage_breakdown` | `coverage_table` |
| `screening` / `screening_protocol` / `search_strategy` | `screening_protocol` |
| `statistics` / `trend_statistics` / `significance` | `time_trend.statistics` |
| `change_records` / `changelog` | `run_manifest.change_records` |

Type coercion is explicit: `string` serialises structured values as compact
JSON; `array` wraps a non-list; `object` wraps a non-dict; numbers parse or null.
A declared `enum` is mapped to its nearest honest member; an unsatisfiable enum
is reported under `_enum_violations` and forces `partial`.
When `additionalProperties` is `false`, only declared fields (plus `case_id`)
are emitted. A required field that cannot be mapped is recorded under
`_unmapped_required`, left null, and forces `status = partial` — the run never
invents a value to satisfy a contract.

### Contract forms and case id

The engine classifies the declared contract as `flat_mapping`, `fields_dict`,
`field_list`, `json_schema`, `array_schema`, `checklist_fields`,
`checklist_prose` or `absent`, and records it in `contract_mapping.json` under
`_contract_form`. A prose rubric/checklist has no machine field names, so the
documented default shape is emitted. The exact `case_id` is searched for at the
top level and, failing that, depth-bounded under `caseId`/`id`/`task_id`/
`sample_id`/`item_id`; the pointer used is recorded under `_case_id_pointer`.

### topic_aliases

Each entry has a `canonical` topic, one or more `variants`, and `evidence`. A
variant is canonicalised only when the alias evidence resolves exactly to
supplied text; the merge is recorded in `topic_evolution.topic_merge_map`. An
unevidenced alias is listed under `rejected_or_incomplete_aliases` and forces
`partial`. Candidate pairs are surfaced under `merge_candidates` and are never
auto-merged.

### refusals

`refusals[]` entries are `{"code", "scope", "reason", "detail?"}`. They make
every honest limitation machine-readable: `NO_RECORDS`, `NO_DATED_RECORDS`,
`TREND_NOT_SUPPORTED`, `NO_DEFENSIBLE_GAP`, `REJECTED_GAP_CLAIMS`,
`REJECTED_TOPIC_RELATIONS`, `REJECTED_TOPIC_ALIASES`, `UNRESOLVED_EVIDENCE`,
`UNDATED_RECORDS`, `AMBIGUOUS_DATES`, `DUPLICATE_RECORDS`,
`LOCATOR_ONLY_EVIDENCE`, `MERGE_CANDIDATES_PENDING`.

## 4. Additive completeness deliverables (attempt 3)

These are **additive**: they add fields/artifacts without adding any new hard
failure gate. Every one is a pure function of the authored record table, so a
reviewer can recompute it, and none of them changes an attempt-2 value.

| Deliverable | Where | What it contains |
|---|---|---|
| Coverage tables | `coverage_table.json`, `coverage_table` | `per_year` (year, records, topics, source types, access, record_ids); `per_phase` (records, topics, representatives, missing topics, record_ids); `topic_phase_matrix`; `access_breakdown`; `source_type_breakdown` |
| Trend statistics with uncertainty | `time_trend.statistics`, `trend_statistics.json` | OLS `slope_per_year`, `slope_stderr`, `slope_ci95` (95%), `r_squared`, `mean_count`, `sd_count`, per-year Poisson `count_intervals`, and a plain-language `conclusion` |
| Changepoint evidence | `time_trend.changepoint_rule` + `inflections[]` | the exact ratio/persistence/level thresholds, the spike rule, the consolidation rule, and per-changepoint `before_mean`/`after_mean`/`ratio`/`span`/`evidence_records` |
| Representative justification | `representative_works.by_phase[].representatives[].justification` | the composition of the selection roles/reasons for each selected work |
| Representative cap disclosure | `representative_works.by_phase[].capped_out` | works beyond the declared per-phase cap, with the reason; never silently dropped |
| Phase coverage | `representative_works.by_phase[].topics_covered_by_representatives` / `topics_missing_representative` | per-phase topic coverage |
| Citation handling | `representative_works.citation_handling` | supplied vs missing counts, supplied-only leaders, explicit no-imputation / no-global-ranking policy |
| Screening / search protocol | `screening.json`, `screening_protocol` | search strategy, databases, inclusion/exclusion criteria, per-record decisions and limits |
| Change records | `run_manifest.change_records` | deterministic stage log (prepare/author/finalize) with no timestamps |

## 5. Status semantics

- `complete`: all four products were derived from the supplied corpus with
  resolving evidence, even if the result is descriptively inconclusive.
- `partial`: at least one evidence entry failed, a claim was rejected as
  unsupported, a required contract field could not be mapped, or there are no
  usable records.
- `failed`: no decision-useful result can be produced.
