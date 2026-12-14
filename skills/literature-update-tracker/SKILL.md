---
name: literature-update-tracker
description: >-
  Run a stateful literature update subscription over organizer-supplied local
  snapshots instead of a one-shot search. Use for 最新文献发现与追踪, incremental
  retrieval, half-open time windows with watermarks, DOI/arXiv/version/PMID
  normalization, conservative deduplication, preprint-to-published and
  correction/retraction chains, late-index backfill, idempotent two-phase
  retries, alert suppression/digest, and replayable evidence ledgers.
---

# Literature Update Tracker

A subscription tracker, not a search wrapper. Every run compares the supplied
snapshot against the committed subscription state and reports **what changed
since the previous watermark** — new works, revised preprints, the published
version of a preprint, corrections, retractions, late-indexed old papers and
recovered rows from a failed source — each with a replayable evidence chain.

The Skill reads only the case file and the material files that ship beside it.
It performs **zero network requests** and claims **no live, global or
"latest publication" coverage**. Absence of a row in the supplied snapshot is
reported as a coverage gap, never as absence of literature.

## When to use it

- The task provides a research question plus dated snapshot material (one or
  more windows of Crossref / Europe PMC / PubMed / arXiv / publisher / local
  import rows) and asks for incremental tracking rather than one-off retrieval.
- The task mentions 订阅、时间窗、增量、水位、去重、预印本、勘误、撤稿、延迟入库、
  重试、提醒 or 回放.
- You must keep state across windows and prove that a re-run neither loses a
  window nor delivers the same change twice.

Scope, stated positively: the Skill does *change accounting* over the supplied
snapshot. It does not fetch from a live service, does not synthesise full text,
and does not claim a scientific verdict on any paper. Anything the supplied
material does not support is reported as a gap (see
`uncertainty.completeness`) rather than used as a reason to withhold the
deliverable: always produce the complete result first, then state its limits.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and any material files under `/input` |
| Work area | `/app/work` (subscription state, staged commits, run manifest) |
| Final artifacts | `/app/output` (`result.json`, ledger, digest, projections) |
| Installed Skill path | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only; no install step, no network |
| Budget | pure local computation, seconds not minutes; no model calls needed |
| Determinism | byte-identical core artifacts for identical input, policy and `--run-at` |

`result.json` keeps the exact `case_id` and every field/name/type of the real
`output_contract`, plus `status`. A contract field that no supplied evidence can
populate is left null and reported in `uncertainty.contract_problems`; the run
status is not downgraded for it. **A reported gap is not a discarded answer:**
the complete contract is always written, and coverage limits are stated in
`uncertainty.completeness` and `status_note`.

## Quick start

```bash
mkdir -p /app/work /app/output

# 1. look before you run (no state is written)
python3 /skills/weekly-skill/scripts/tracker.py inspect \
  --input-dir /input --out /app/work/case_inspection.json

# 2. inventory every supplied file with checksum and parse status
python3 /skills/weekly-skill/scripts/tracker.py materials \
  --input-dir /input --out /app/work/materials.json

# 3. process every pending half-open window, commit state, adapt the contract
python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /input --work-dir /app/work --out-dir /app/output

# 4. verify the contract, then replay from the frozen ledger
python3 /skills/weekly-skill/scripts/tracker.py validate \
  --result /app/output/result.json --input-dir /input
python3 /skills/weekly-skill/scripts/tracker.py replay --out-dir /app/output
```

Lifecycle control uses the same state file:

```bash
python3 /skills/weekly-skill/scripts/tracker.py status  --work-dir /app/work
python3 /skills/weekly-skill/scripts/tracker.py pause   --work-dir /app/work --reason "operator pause"
python3 /skills/weekly-skill/scripts/tracker.py resume  --work-dir /app/work

# retrieve one increment (read-only) or prove a window from its frozen ledger
python3 /skills/weekly-skill/scripts/tracker.py diff   --out-dir /app/output \
  --window-id w_20260112T000000Z_20260119T000000Z
python3 /skills/weekly-skill/scripts/tracker.py replay --out-dir /app/output
```

A paused subscription consumes no window. A resumed one starts from the
committed watermark; it does not re-deliver what was already delivered.

## What one run writes

| Artifact | Meaning |
|---|---|
| `result.json` | contract-shaped result: exact `case_id`, mapped fields, legal status |
| `substantive_result.json` | full substantive result before contract adaptation |
| `change_events.jsonl` | one row per change with timing, chain and sources |
| `alert_decisions.jsonl` | every alert or suppression with reason code and rule id |
| `delivery_log.jsonl` | deterministic delivery/digest records and idempotency flags |
| `candidates.json` | the traceable candidate set + omission notes (disposition, rank, relevance, dedup key/role, normalization detail, relations, evidence pointer) |
| `evidence_ledger.jsonl` | the replayable chain: material → record (authors, locator, query plan, dedup key, relations) → identity → event → alert → delivery |
| `dedup_report.json` | per-window deduplication accounting: stable keys, duplicate rows, primary pointer, cross-source groups |
| `normalization_report.json` | per-window normalization accounting: identifier coercions/rejections, missing fields, title-key collisions, date precision |
| `coverage_matrix.json` | window × source coverage matrix with explicit continuity gaps and a recall caveat |
| `diffs.json` | one machine-readable delta per window: works added/updated, status transitions, change events and the snapshot/dedup keys behind them |
| `notices.json` | retraction/erratum register: each notice, its declared target and the affected work status |
| `windows.json` | half-open windows, watermarks, gaps/overlaps, display timezone |
| `source_checkpoints.json` | per-source per-window status and open backfill ranges |
| `subscription_state.json` | committed tracking memory (works, watermarks, deliveries) |
| `materials.json` | every supplied file with SHA-256, format, status, warnings |
| `query_plans.json` | descriptive per-source plans; `executed_requests` is always 0 |
| `contract_mapping.json` | field-by-field contract mapping decisions |
| `coverage_and_failures.json` | coverage, source failures, uncertainty, counts |
| `alert_digest.md` | the human digest (suppressed items listed, not sent) |
| `ledger/<window_id>/` | frozen snapshot, state, bundle hashes for replay |
| `run_manifest.json` | input hashes, policy digest, output hashes, counts, issues |

## Guarantees

1. **Half-open windows.** A window is `[start, end)` on UTC instants. A record
   indexed exactly at `end` belongs to the next window, exactly once.
2. **Monotonic watermarks.** The global watermark only moves forward; a window
   whose end is behind it can still be recomputed for evidence but is not
   re-scanned as new. Per-source watermarks advance only on success.
3. **Explicit indexing basis.** Membership uses the record's own indexing
   instant when supplied, otherwise the material's declared window/import time.
   `indexed_basis` records which rule decided, so a re-supplied cumulative
   export cannot masquerade as new rows.
4. **Conservative identity.** Shared DOI / arXiv base / PMID / PMCID merges
   automatically. Identical normalized title needs author/year support.
   Near-title similarity alone only ever produces a review pair. Publication
   notices stay separate records attached to their work by declared relation.
5. **Visible chains.** A work family keeps one `work_uid` across windows and
   exposes preprint `v1..vN` → published → correction → retraction as ordered
   nodes and edges, even when the DOI arrives in a later window.
6. **Late index is not new publication.** An old paper indexed today becomes
   `late_index_backfill` with `newly_published_claim: false`.
7. **Two-phase commit.** State is staged (`state/state.pending.json`), artifacts
   are written, then the stage is promoted under a deterministic commit token.
   A crash leaves a resumable or abandonable stage, never a duplicate delivery.
8. **Deterministic ids.** Event ids hash work + type + window + node
   fingerprints; delivery keys hash subscription + window + chunk + event ids.
   A re-run reproduces the same ids and is suppressed by the delivery index.
9. **Alerts are policy, not noise.** Minimum severity, type suppression, per-work
   cooldown with severity escalation, in-window supersession, digest chunking.
   Every suppression keeps its evidence row.
10. **Replay is first class.** `replay` recomputes a window from its frozen
    snapshot + pre-window state + policy and compares event ids, delivery ids,
    ledger row ids and the resulting state digest with what was recorded. A
    separate read-only `diff` command retrieves the same window's increment
    without recomputing anything.
11. **Accounting is explicit.** Every supplied row carries a stable `dedup_key`
    and a `dedup_role` (`primary` / `duplicate_source`) plus its normalization
    decisions; each window records a dedup group list, a coverage matrix
    (window × source, with continuity gaps) and a machine-readable state diff,
    so duplication, normalization and coverage can be audited independently of
    the change events.

## Accepted input shapes

`case.json` may embed snapshots (`sources`, `snapshots`, `imports`, `records`)
and/or point at material files. Materials may be `.json`, `.jsonl`/`.ndjson`,
`.csv`/`.tsv` or `Key: value` text. Crossref `message.items`, Europe PMC
`resultList.result`, PubMed `esearchresult.idlist` and plain record arrays are
recognised. PDFs, XML, RIS, BibTeX and HTML are checksummed as `unparsed` with a
reason; they are never guessed. A malformed JSONL row is retained at its
`relpath#L<n>` locator instead of being dropped.

Windows come from `subscription.windows`, `subscription.window_plan`, a
material's `window_start`/`window_end`/`imported_at`/`retry_of`, or a
date-encoded path. If nothing declares a window, the run derives one from the
observed indexing instants and says so in the status.

## Commands

| Command | Purpose |
|---|---|
| `inspect` | describe case, contract, materials and detected windows |
| `materials` | per-file checksum/format/status inventory |
| `create` | create the subscription state explicitly (no windows processed) |
| `run` | process pending windows, commit, write artifacts (main path) |
| `status` | subscription summary: watermark, works, deliveries, failures |
| `pause` / `resume` | lifecycle control with audit entries |
| `validate` | check `result.json` against the real contract |
| `replay` | recompute one window or all windows from frozen ledgers |
| `diff` | read-only retrieval of one window's increment, or every window (`--window-id`, `--out`) |

Useful `run` flags: `--max-windows N` (bounded batch), `--window-id ID`
(single window), `--force-recompute` (re-derive a committed window and prove no
second delivery), `--ignore-pause`, `--run-at ISO`.

## Failure policy

| Condition | Handling |
|---|---|
| Empty window | committed `no_change` event; watermark advances; never re-scanned |
| Zero rows in a source | checkpoint `empty`/`absent_in_window`; coverage gap, not "no papers exist" |
| Source failed / denied / rate-limited | other sources kept, per-source watermark frozen, backfill range queued; the failure is listed in `uncertainty.source_failures` and counts as a `complete_with_gaps` gap, not a `partial` result |
| Explicit retry material for a failed range | only rows covered by `retry_of` become `retry_backfill`; a successful retry clears that matching debt, while later normal rows are not mislabeled |
| Malformed JSONL/CSV row | retained at its locator, counted, run stays honest |
| Unparsed material | checksum + reason + gap entry; never guessed from filename |
| Conflicting identifiers | separate clusters + `manual_review`, never a forced merge |
| Coarse publication date (year/month) | reported as coarse; no newly-published claim |
| Record with no time and no window | reported as an unplaceable-row gap, not silently assigned |
| Paused subscription | `skipped` status, no window consumed, no delivery |
| Re-run of committed windows | no-op; delivery index prevents a second notification |
| Unmapped non-null required field / unsupported schema composition | honest null (never fabricated) + `contract_mapping.json` + `uncertainty.contract_problems`; the mapping note does not rewrite `status` and does not make `run` exit non-zero |
| Coverage gap of any kind (unparsed material, derived window, window gap, failed source) | listed in `uncertainty.completeness.gaps`; the status stays `complete` because the deliverable was produced from the supplied evidence |
| Hard run failure (no readable `case.json`, unusable state file) | non-zero exit and a message; nothing is invented as a substitute |

## Self-check before delivery

```bash
python3 /skills/weekly-skill/tests/run_tests.py        # deterministic behaviour suite
python3 /skills/weekly-skill/tests/validate_package.py # packaging limits and hygiene
python3 /skills/weekly-skill/tests/resource_guard.py    # memory/time ceiling on a 10-file corpus
```

`VALIDATION.md` records what those checks cover and what remains unverified.

## Resources

- `README.md` — install, usage, artifact map, troubleshooting.
- `METHOD.md` — the algorithm and every decision rule.
- `OUTPUT_CONTRACT.md` — input schema, output artifacts, contract adaptation.
- `METHOD.md` sections 16-17 — normalization/identity and source date semantics.
- `examples/` — a small explicitly synthetic, runnable two-window example.
- `tests/run_tests.py`, `tests/validate_package.py`, `tests/resource_guard.py` — behaviour, packaging and resource-limit checks.
