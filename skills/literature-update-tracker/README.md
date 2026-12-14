# Literature Update Tracker

A text-only, standard-library-only Skill that runs a **stateful literature
update subscription** over organizer-supplied local snapshots.

It answers one question per window: *what changed since the previous snapshot,
and can every reported change be replayed from the supplied bytes?*

It does not search the live web, does not claim global or "latest publication"
coverage, and does not turn an alert into a scientific conclusion.

- Runtime: Python 3.9+, no third-party packages, no network, no API key.
- Input: `/input/case.json` plus material files under `/input`.
- Work: `/app/work`. Output: `/app/output` (including `result.json`).
- Installed Skill path assumed by examples: `/skills/weekly-skill`.

## Install

Copy this directory to `/skills/weekly-skill` (or point `PYTHONPATH` at its
`scripts/` directory). Nothing needs to be built or installed:

```bash
python3 /skills/weekly-skill/scripts/tracker.py --help
```

The scripts import each other by module name from their own directory, so they
run from any working directory.

## First run

```bash
mkdir -p /app/work /app/output

python3 /skills/weekly-skill/scripts/tracker.py inspect \
  --input-dir /input --out /app/work/case_inspection.json

python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /input --work-dir /app/work --out-dir /app/output
```

`run` is idempotent: processing the same windows twice produces the same events
and no second delivery. To continue a long history in bounded batches:

```bash
python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /input --work-dir /app/work --out-dir /app/output --max-windows 2
```

Each batch resumes exactly after the committed watermark.

## Try the examples

The package ships one explicit synthetic example. Nothing in it is real
literature or an official case. The behaviour suite generates its own
synthetic multi-window material in a throwaway directory, so no fixture
files ship.

```bash
python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /skills/weekly-skill/examples/synthetic-two-windows \
  --work-dir /tmp/lut-demo/work --out-dir /tmp/lut-demo/out \
  --run-at 2026-05-18T00:00:00Z

sed -n '1,40p' /tmp/lut-demo/out/alert_digest.md
```

See `examples/minimal-example.md` for the annotated walkthrough and the exact
expected shape of the output.

## What the tracker keeps in state

| State key | Why it exists |
|---|---|
| `watermarks.global`, `watermarks.by_source` | "last time we saw" cursor; per-source cursors freeze on failure |
| `windows` | committed window ledger with input fingerprint and counts |
| `works` | work families with node fingerprints, strong keys and status |
| `event_index` | every emitted event and the deliveries that carried it |
| `deliveries` | committed delivery keys; the duplicate-delivery guard |
| `alert_cooldowns` | last alerted window/severity per work |
| `source_checkpoints` | per-source success/failure history |
| `pending_backfill` | open ranges that a failed source still owes |
| `lifecycle` | create/pause/resume audit trail |

Because the work family (`work_uid`) is preserved when a later window adds a
DOI to a preprint, alerts, cooldowns and deliveries stay attached to the work
instead of fragmenting across identifiers.

## Reading the output

Start with `result.json` (contract) and `status.json` (state summary), then:

1. `alert_digest.md` — what a human would actually receive (with authors).
2. `change_events.jsonl` — every event, including suppressed ones.
3. `candidates.json` — the traceable candidate set: every supplied record with
   its disposition (reported change / already known / review / not delivered /
   malformed), a per-window rank, the lexical relevance basis, a stable dedup
   key and role, the normalization decisions and an evidence pointer.
   `uncertainty.omissions` gives the per-window omission summary.
4. `evidence_ledger.jsonl` — join each record to material, locator, checksum,
   authors, identity decision, query-plan id, dedup key, declared relations,
   alert decision and delivery.
5. `dedup_report.json` / `normalization_report.json` — per-window
   deduplication groups and normalization accounting (identifier coercions and
   rejections, missing fields, date precision).
6. `diffs.json` / `coverage_matrix.json` / `notices.json` — the
   machine-readable window delta, the window × source coverage matrix with
   continuity gaps, and the retraction/erratum register with declared targets.
7. `ledger/<window_id>/` — the frozen inputs that make replay possible.

Retrieve one increment without recomputing anything:

```bash
python3 /skills/weekly-skill/scripts/tracker.py diff \
  --out-dir /app/output --window-id w_20260112T000000Z_20260119T000000Z
```

Replay a single window:

```bash
python3 /skills/weekly-skill/scripts/tracker.py replay \
  --out-dir /app/output --window-id w_20260112T000000Z_20260119T000000Z
```

A replay report contains `replayable`, the recorded and recomputed event ids,
delivery ids, ledger row counts and state digests, plus artifact hash integrity.
A mismatch is a real defect, not a warning to ignore.

## Design in one page

- **Windows are half-open `[start, end)` on UTC instants.** Display timezone is
  declared and rendered, but never changes window membership.
- **Membership uses an explicit indexing basis.** A record's own
  `indexed_at`/`imported_at` wins; otherwise the material's declared window or
  import time is used. `indexed_basis` names the rule.
- **Deduplication is conservative and reported.** Shared persistent identifiers
  merge; identical normalized title with author/year support merges; title
  similarity alone only produces a review pair; corrections and retractions
  remain separate records attached to the work by a declared relation. The
  token `evidence_ledger.jsonl` records the dedup key and role for every row,
  and `dedup_report.json` names each duplicate with its primary pointer.
- **Version chains stay visible.** `preprint v1 → v2 → published → correction →
  retraction` is emitted as ordered nodes and edges plus a `work_status`.
- **Late indexing is labelled.** An old paper newly indexed becomes
  `late_index_backfill` with `newly_published_claim: false`.
- **Retries are explicit backfills.** Only rows whose supplied `retry_of` range
  covers their original index instant become `retry_backfill`; a successful
  retry clears that exact debt. Future normal rows from the source stay normal.
- **Commits are two-phase.** State is staged, artifacts are written, then the
  stage is promoted under a deterministic token; a stale stage is abandoned and
  reported.
- **Alerts are suppressed by policy, not by luck.** Severity threshold, type
  suppression, per-work cooldown with escalation, in-window supersession,
  digest chunking and a delivery index that stops duplicate notifications.
- **Every decision is ledgered.** The evidence ledger row carries source,
  checksum, locator, raw hash, normalization, identity, event, alert and
  delivery references.
- **Coverage and diffs are explicit.** `coverage_matrix.json` records window ×
  source status and continuity gaps; `diffs.json` records each window's work
  additions, status transitions and snapshot/dedup delta, so an increment can be
  recomputed and audited independently.

Details: `METHOD.md` (algorithm and every rule, with the normalization and
source-profile reference tables in sections 16-17).

## Honest limits

- Only supplied material is evidence. A record that no snapshot contains cannot
  be discovered; the output says so instead of implying global recall.
- Publication dates below day precision support ordering, not a "newly
  published" claim.
- Topic relevance is **reported, not used to filter**. Each candidate carries a
  deterministic lexical overlap with the declared subscription terms
  (`uncertainty.relevance_basis`); the organizer's query result is still
  accepted as supplied, and a low score never drops a row. This Skill tracks
  change; it does not claim topical precision.
- Fuzzy duplicate candidates are flagged for human review rather than merged.
- PDF/XML/RIS/BibTeX/HTML materials are inventoried but not parsed; use the
  runtime's extraction tools and supply a supported format.
- `GITHUB_URL.txt` points at the intended public location. Publication of that
  repository is a separate step; the link is not verified by any test here.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `status: complete` with `uncertainty.source_failures` | A supplied source failed. The result is still emitted; the failure and the queued range are listed in `uncertainty.completeness`. Retry the range with a `retry_of` material — the matching debt clears only after a successful covered retry. |
| `windows: []` and note "already committed" | Nothing pending. Use `--force-recompute` to re-derive evidence for a window. |
| `skipped` status | Subscription is paused: `resume --work-dir /app/work`. |
| `record_without_window_or_index_time` | A row has neither an index time nor a declared window. Supply one rather than letting the tracker guess. |
| `window_derived_from_record_timestamps` | No window was declared anywhere. Declare `subscription.windows` for reproducible boundaries. |
| `validate` reports warnings | Read `contract_mapping.json`; map the named field or accept the honest null. `run` still exits 0; only a missing/mismatched `case_id`, an absent required key or a wrong type/enum is a hard error. |
| `validate` reports an error | The runtime contract itself is violated (case id, required key presence, type/enum). Fix the mapping before delivery; the artifacts are already on disk. |
| Replay reports `differences` | Do not hand-edit ledgers. Re-run the window from its frozen snapshot and investigate the code/policy change. |

## Files

```
SKILL.md  README.md  METHOD.md  OUTPUT_CONTRACT.md  SUBMISSION.md
VALIDATION.md  GITHUB_URL.txt
scripts/      tracker.py engine.py identity.py snapshot.py normalize.py
              state.py contract.py replay.py serial.py
examples/     minimal-example.md synthetic-two-windows/
tests/        run_tests.py validate_package.py resource_guard.py
```

## Self-validation

```bash
python3 tests/run_tests.py         # deterministic behaviour suite (100 checks)
python3 tests/validate_package.py  # packaging limits and hygiene
python3 tests/resource_guard.py    # 10-file corpus under a 150 MB / time cap
```

Both are deterministic, bounded and write only to temporary directories.
