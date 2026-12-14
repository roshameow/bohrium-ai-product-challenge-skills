# Input and output contract

This file is the reference for what the tracker accepts and what it promises to
write. It is written against the platform runtime contract: input at
`/input/case.json` (+ materials), work at `/app/work`, final artifacts under
`/app/output`, including `result.json` with every original `output_contract`
field and the exact `case_id`.

## 1. Input

### 1.1 `case.json`

Only these keys are read. Everything else is preserved untouched and ignored.

```json
{
  "case_id": "the exact id that must be echoed in result.json",
  "research_question": "optional: the question text",
  "subscription": {
    "subscription_id": "optional stable id",
    "topic": "what is being tracked",
    "terms": ["optional", "topic", "terms"],
    "display_timezone": "Asia/Shanghai",
    "requested_sources": ["crossref", "europe_pmc", "arxiv"],
    "queries": {"crossref": "query.bibliographic=..."},
    "schedule": {"cadence_hours": 168},
    "quota": {"crossref": 1000},
    "policy": { "...": "see 1.2" },
    "windows": [
      {"start": "2026-01-05T00:00:00Z", "end": "2026-01-12T00:00:00Z"}
    ],
    "window_plan": {"start": "2026-01-05T00:00:00Z",
                    "step_hours": 168, "count": 5},
    "default_window_hours": 24,
    "as_of": "2026-02-09T00:00:00Z"
  },
  "sources": {
    "crossref": {"status": "ok", "records": []},
    "europe_pmc": {"status": "failed", "error": "rate_limited", "records": []}
  },
  "output_contract": { "...": "the real contract; any supported shape" }
}
```

Notes:

- `windows` wins over `window_plan`; `window_plan` is used only when no explicit
  windows exist.
- `sources` may be a map of source → `{status, error, records}` or a list of
  `{name, status, records}`. A declared `status: failed/denied/partial` becomes a
  source checkpoint without any row being invented.
- Snapshots may also live under `snapshots`, `imports`, `import_batches`,
  `batches`, `incremental_imports` or a top-level `records` array.
- `subscription` may be omitted; case-level `research_question`, `sources`,
  `policy`, `windows`, `display_timezone` are then used if present.

### 1.2 Policy

| Key | Default | Meaning |
|---|---|---|
| `min_severity` | `normal` | lowest severity that may alert |
| `alert_mode` | `digest` | `digest` or `immediate` (label on the delivery) |
| `digest_window_hours` | `24` | declared cadence of the digest |
| `cooldown_hours` | `24` | per-work quiet period after an alerted window |
| `max_alerts_per_window` | `25` | chunk size before a second digest is created |
| `suppress_types` | `["duplicate_source_addition","metadata_update"]` | event types that never notify |
| `escalate_on_severity_increase` | `true` | a higher severity may break a cooldown |
| `late_index_threshold_days` | `90` | publication-to-window lag that counts as late indexing |
| `lookback_hours` | `0` | placement horizon before the window start |
| `fuzzy_title_threshold` | `0.92` | token-Jaccard level that creates a review pair |
| `quiet_hours` | `null` | reserved; not applied (declared, never silently used) |

Unknown keys are kept in the effective policy and folded into `policy_digest`.

### 1.3 Material files

Any file under the input directory is inventoried. Parsed formats:

| Format | Shape |
|---|---|
| `.json` | record array, Crossref `message.items`, Europe PMC `resultList.result`, PubMed `idlist`, `records`/`items`/`results`/`hits`/`docs`, or a single record |
| `.jsonl`/`.ndjson` | one record per line; a bad line is retained as a malformed row at `relpath#L<n>` |
| `.csv`/`.tsv` | header aliases mapped to canonical fields; extra cells flagged |
| `.txt`/`.md` | blank-line separated `Key: value` blocks |

A material may declare its window with `window_start`+`window_end`, `window`,
`imported_at`/`snapshot_at` (+ `lookback_hours`), and may declare a retry with
`retry_of`/`backfill_of`/`retry_range`/`covers` = `{start, end}`. It may declare a
source with `source`/`source_id`/`provider`/`database`; otherwise the source is
detected from the path, query text and row shape.

Unsupported-but-relevant formats (`.pdf`, `.xml`, `.ris`, `.bib`, `.nbib`,
`.enw`, `.html`, `.docx`, `.xlsx`, `.zip`) are checksummed as `unparsed` with a
reason. They are never parsed by guessing.

## 2. Output

All paths are relative to `/app/output`.

### 2.1 `result.json` (contract-shaped)

- `case_id` — the exact input value, never normalized. Always emitted, because
  the platform runtime requires it; if the contract omits it the extra key is
  recorded in `contract_mapping.runtime_required_keys` and reported as a
  validation warning.
- One key per `output_contract` field, with the contract's type where evidence
  permits.
- `status` — chosen from the contract enum when one exists; emitted under the
  contract's own name (`status`, `run_status`, ...) and added only when the
  contract declares no status field at all.
- No field is filled with invented content. An unmappable field is `null` plus
  a `problems` entry and an `uncertainty.contract_problems` note; the result is
  still written and still validates, and `substantive_result.json` remains
  available for manual mapping. **Pruned-gate policy: a mapping note never
  rewrites `status` and never makes `run` exit non-zero.**

Typical mapping when the contract asks for the common fields:

| Contract field | Source in the substantive result |
|---|---|
| `case_id` | input `case_id` |
| `status` | run status, mapped into the contract enum |
| `result` | subscription id, watermark, processed windows, changes, digest ref |
| `changes` | full change events |
| `evidence` | compact ledger references (`evidence_ledger.jsonl#<row_id>`) with title/authors/venue/doi, a screening `disposition`, a per-window `rank`, the lexical `relevance` basis and the `query_plan_id` |
| `uncertainty` | scope limits, failures, review queue, anomalies, contract problems, `omissions` and `relevance_basis` |
| `candidates` | the traceable candidate set: every supplied record with disposition, rank, relevance and evidence pointer |
| `windows` | window ledger with bounds, basis and counts |
| `alerts` | policy, deliveries, suppressed decisions |
| `coverage` | supplied-snapshot coverage statement |
| `queries` | descriptive query plans (`executed_requests: 0`) |
| `counts` | run and lifetime counters |
| `subscription` | effective subscription, policy, watermark, lifecycle status |
| `run` | run manifest facts (versions, digests, python, network_requests 0) |

### 2.2 Status values

The tracker emits `complete` or `skipped` (and `failed` only when no result can
be produced at all, e.g. an unreadable `case.json`).

- `complete` — every pending half-open window was processed and the
  contract-shaped result was written from supplied evidence.
- `skipped` — the subscription is paused; no window was consumed and nothing was
  delivered.

Coverage gaps do **not** downgrade the status. An unparsed/failed material, a
failed source, a derived window, an unplaceable record, a window gap or an
unmapped contract field is reported in `uncertainty.completeness`
(`level: complete_with_gaps`, plus a `gaps` list), in
`uncertainty.source_failures` / `unparsed_materials` / `window_anomalies` /
`contract_problems`, and in `status_note`. The rationale: the deliverable is
produced and reviewable, so discarding it to `partial` would hide real work
without helping anyone — the gap list is the honest signal. The internal
vocabulary still contains `partial` so that a contract enum without `complete`
can be mapped; the engine does not emit it for a produced run.

The emitted value is mapped into the contract enum if the contract restricts it,
and the substitution is recorded in `substantive_result.status_mapping`.

### 2.3 `substantive_result.json`

The full result before adaptation. Top-level keys: `case_id`, `status`,
`status_note`, `research_question`, `scope_note`, `subscription`, `counts`,
`windows`, `window_runs`, `candidates`, `result`, `changes`, `alerts`,
`evidence`, `uncertainty`, `coverage`, `sources`, `review_queue`, `limitations`,
`run`, `artifacts`.

`changes` is the authoritative scientific-change list; `result.changes` is its
compact projection (now including authors, venue, year, arXiv/PubMed ids and the
evidence-row pointers). `candidates` is the screening view of the *same* supplied
rows — every in-window and supplementary record, whether it produced a change or
not — so the candidate set, the filtering basis and the omission notes are
reviewable without re-deriving anything. It is also written to
`candidates.json`. The operational `no_change` sentinel remains in
`change_events.jsonl` and the evidence ledger but is deliberately excluded from
both candidate-change lists.

### 2.4 Change event

```json
{
  "event_id": "ev_<20 hex>",
  "event_type": "new_work | preprint_posted | revised_preprint |
                 preprint_to_published | new_published_version | correction |
                 retraction | metadata_update | duplicate_source_addition |
                 late_index_backfill | retry_backfill | no_change",
  "underlying_event_type": "present when the type was reclassified",
  "severity": "info | low | normal | high | critical",
  "work_uid": "w_<12 hex>",
  "window_id": "w_<start>Z_<end>Z",
  "window": ["<start ISO>", "<end ISO>"],
  "identity": {"title", "titles", "authors", "doi", "arxiv",
               "arxiv_version", "pmid", "pmcid", "venue", "year",
               "identity_basis", "nodes"},
  "timing": {"indexed_at", "indexed_basis", "published_at",
             "published_precision", "published_rule", "relation",
             "late_index", "late_index_days", "newly_published", "basis"},
  "work_status": "preprint_only | published | corrected | retracted |
                  related_only | unknown | not_applicable",
  "prior_work_status": "previous status or null",
  "version_chain": {"nodes": [...], "edges": [...], "has_preprint",
                    "has_published", "has_correction", "has_retraction",
                    "latest_node"},
  "records": ["r0001", "..."],
  "sources": ["crossref", "..."],
  "retry_sources": ["..."],
  "notes": ["..."],
  "first_observation": true,
  "newly_published_claim": false,
  "ledger_row_ids": ["lr_<20 hex>", "..."]
}
```

### 2.5 Alert decision

```json
{
  "event_id": "ev_...",
  "work_uid": "w_...",
  "window_id": "w_...",
  "event_type": "correction",
  "severity": "high",
  "decision": "alert | suppress",
  "reason_code": "alerted | suppressed_type | no_change_window |
                  below_min_severity | cooldown_active |
                  cooldown_overridden_by_escalation |
                  superseded_by_higher_severity_event |
                  duplicate_delivery_prevented",
  "rule_id": "alert.default | alert.suppressed_type | alert.no_change |
              alert.threshold | alert.cooldown | alert.cooldown_escalation |
              alert.supersession | alert.idempotent_delivery",
  "cooldown_hours": 24.0,
  "cooldown_until": "ISO or null",
  "superseded_by": "event id or null",
  "delivery_key": "dlk_... or null",
  "delivery_id": "dlv_... or null",
  "notes": ["..."]
}
```

### 2.6 Delivery

```json
{
  "delivery_id": "dlv_<20 hex>",
  "delivery_key": "dlk_<20 hex>",
  "kind": "digest | instant",
  "chunk_index": 1,
  "chunk_total": 1,
  "window_id": "w_...",
  "window": ["<start>", "<end>"],
  "subscription_id": "sub_...",
  "event_ids": ["ev_...", "..."],
  "item_count": 3,
  "suppressed_in_window": 4,
  "previously_delivered": false,
  "duplicate_delivery_prevented": false,
  "created_for_window_end": "<ISO>",
  "items": [{"event_id", "event_type", "severity", "work_uid", "title", "doi",
             "arxiv", "venue", "published_at", "published_precision",
             "indexed_at", "newly_published_claim", "work_status",
             "version_chain_stages", "sources", "evidence_rows"}]
}
```

### 2.7 Evidence ledger row (record rows)

`evidence_ledger.jsonl` rows contain: `ledger_row_id`, `row_kind` (`record`,
`source_checkpoint`, `supplementary`), `window_id`, `window`, `window_basis`,
`material` (relpath/sha256/format/locator), `source_id`, `source_status`,
`query_plan_id` (resolvable as `query_plans.json#<id>`), `raw_record_id`,
`raw_content_sha256`, `raw_snippet`, `normalized` (title, authors, author_keys,
venue, year, identifiers, instants, type/version), `identifier_ledger`,
`field_states`, `window_membership` (`member`, `lookback_overlap`,
`outside_window`, `malformed_member`, `retry_batch`), `identity`, `change_event`,
`alert_decision`, `delivery`, `state_transition`, `malformed`, `missing_fields`,
`relations`/`relation_targets` (declared correction/retraction/version links),
`dedup` (`key`, `key_kind`, `role`, `duplicate_of`, `group_size`) and
`relevance` (the lexical selection basis for the row).

### 2.8 Candidate ledger and omission notes

`candidates.json` (also `substantive_result.candidates`) is the screening view of
the supplied snapshot. Each row has `window_id`, `ledger_row_id`, `source_id`,
`locator`, `material`, `title`, `authors`, `venue`, `year`, `doi`, `arxiv`,
`pmid`, `pmcid`, `published_at`, `published_precision`, `indexed_at`,
`indexed_basis`, `publication_type`, `version_label`, `work_uid`, `event_ids`,
`disposition`, `selection_basis`, `dedup_key`, `dedup_key_kind`, `dedup_role`,
`duplicate_of`, `dedup_group_size`, `normalization` (doi/arxiv/author keys,
identifier rules, rejected identifiers, field states), `relations`,
`relation_targets`, `relevance`, `query_plan_id`, `evidence_pointer` and a
per-window `rank`.

`disposition` is one of the emitted event types (`new_work`,
`preprint_to_published`, `retraction`, ...), or `already_known`,
`review_required`, `not_delivered` (lookback/out-of-window), or `malformed`.
`selection_basis` is the plain-language reason. `rank` orders a window by
disposition priority, escalation and lexical relevance; **it is a display order,
not a scientific judgement**, and a low relevance never removes a row.

`uncertainty.omissions` states, per window, how many rows were supplied, how
many produced a change, and every row that did not, with its reason, locator and
evidence pointer. `uncertainty.relevance_basis` documents the lexical method and
its limits. This is the "omission notes" the challenge asks for: an unreported
row is never silently dropped and never claimed to be unrelated.

### 2.8b Deduplication, normalization and coverage accounting

`dedup_key` is a stable, reproducible key (`doi:`, `arxiv:`, `pmid:`, `pmcid:`,
otherwise a title/year/author key). Rows that share one key inside one window
are grouped; one is `primary` and the rest are `duplicate_source` with a
`duplicate_of` pointer. `dedup_report.json` lists every group per window
(`dedup_key`, `dedup_key_kind`, `group_size`, `cross_source`, `sources`,
`primary`, `duplicates`) and the totals. Nothing is removed from the candidate
set: the group is an audit trail, not a filter.

`normalization_report.json` records, per window, how the supplied metadata was
normalized: identifier coercions, rejected identifiers (with raw value, rule and
locator), missing-field counts, title-key collisions and publication-date
precision. `coverage_matrix.json` records window × source status
(`ok`, `failed`, `empty`, `absent_in_window`, `supplied_no_in_window_rows`),
records supplied/in-window, the source's material relpaths and window-to-window
continuity (`previous_window_end`, `gap_seconds`, `contiguous`), plus an explicit
`recall_caveat` (recall cannot be measured from a supplied snapshot alone).

`notices.json` is the retraction/erratum register: each notice's type, title,
DOI, declared `target_dois`, the affected `work_uid`, the affected work status
(`retracted` / `corrected`) and its alert decision.

### 2.8c Machine-readable window diffs

`diffs.json` carries one delta per committed window: `works_added`,
`works_updated` (with `status_before`/`status_after` and new node
fingerprints), `works_unchanged`, `status_transitions`, the change `events`,
watermark and state-version before/after, and the snapshot membership
(`records_supplied`/`in_window`/`lookback_only`/`outside_window`/`malformed`)
with the `new_dedup_keys` and `re_supplied_dedup_keys`. It lets any increment be
recomputed and compared without re-deriving the whole history.

A compact projection of all four reports is carried in
`result.json`/`substantive_result.uncertainty.deliverable_accounting`, so the
accounting is visible even when the case contract declares only `uncertainty`.

### 2.9 Companion artifacts

| File | Needed for |
|---|---|
| `status.json` | watermark, works, deliveries, open backfills, counters, lifecycle |
| `windows.json` | window ledger + `half_open: true` + `display_timezone` |
| `source_checkpoints.json` | per-source failures and queued ranges |
| `coverage_and_failures.json` | coverage statement, sources, uncertainty, counts |
| `candidates.json` | the traceable candidate set + omission notes + dedup/normalization detail |
| `dedup_report.json` | per-window deduplication groups (key, primary, duplicates, cross-source) |
| `normalization_report.json` | per-window normalization accounting (coercions, rejections, missing fields, precision) |
| `coverage_matrix.json` | window × source coverage matrix, continuity gaps, recall caveat |
| `diffs.json` | machine-readable per-window state/snapshot delta |
| `notices.json` | retraction/erratum register with declared targets and affected work status |
| `query_plans.json` | per-source descriptive plan, `executed_requests: 0`, plan ids used by evidence rows |
| `materials.json` | every supplied file, checksum, status, warnings |
| `contract_mapping.json` | field decisions, problems/advisories, runtime-required keys |
| `validation_report.json` | contract validation of `result.json` |
| `ledger_index.json` | row → window/source/material/locator index |
| `ledger/<wid>/` | frozen snapshot, pre-window state, bundle hashes |
| `run_manifest.json` | input hashes, policy digest, output hashes, counts, issues |

## 3. Validation

```bash
python3 /skills/weekly-skill/scripts/tracker.py validate \
  --result /app/output/result.json --input-dir /input
```

The command returns 0 when the result is contract-valid and 2 otherwise, and
writes/prints a report with `valid`, `errors`, `warnings`, `contract_shape`,
`required` and `checked_fields`.

Hard errors are limited to what the runtime contract itself mandates: the result
is not a JSON object, the exact `case_id` is missing/mismatched, a required key
is absent, or a present value has the wrong type/enum. Everything advisory —
unsupported schema composition, a required field left null because no supplied
evidence defines it, extra runtime keys under `additionalProperties: false` — is
a warning. `run` therefore exits 0 whenever it wrote its artifacts; use
`validate` when you want the fail-closed check.

A delivery is acceptable only when all of the following hold:

- `result.json` parses, echoes the exact `case_id`, and satisfies the contract;
- every supplied material appears in `materials.json` with a checksum and status;
- every supplied source appears in `source_checkpoints.json` with a status;
- no auto-merge lacks identifier or author/year support;
- every event resolves to at least one ledger row, and every ledger row resolves
  to a real `relpath#locator`;
- failed/empty/unparsed sources are explicit, with impact and next action;
- `run_manifest.json` hashes match the files actually written;
- replay of each committed window reports `replayable: true`;
- no text claims live access, global recall, latest-publication coverage or a
  benchmark score.

## 4. Compatibility notes

- The contract may be a JSON Schema, a `fields` map/list, a plain field map or a
  string containing JSON. Unsupported composition keywords (`$ref`, `oneOf`,
  conditionals, etc.) are detected and named in
  `contract_mapping.advisories` and in the validation warnings; the supported
  subset is still mapped and the result is still emitted.
- `additionalProperties: false` produces a warning, not an error, because the
  runtime requires `case_id` in `result.json`. The mapper preserves exact alias
  names such as `caseId`/`run_status` and does not duplicate a declared status
  field.
- Nested object requirements and array-item requirements are validated for the
  supported schema subset.
- Field names are matched case-insensitively with punctuation removed, and a
  conservative substring fallback is used only for the known semantic families
  listed above.
