# Method

This document describes exactly what the tracker computes. Every rule named here
exists in `scripts/` under the same name, so a reviewer can read the prose and
the code side by side.

## 1. Evidence unit and scope

The evidence unit is one organizer-supplied file (a snapshot, import batch or
retained source response) and, inside it, one supplied row. The tracker sends
zero network requests and never infers a record that no supplied byte contains.

Three questions are kept deliberately separate:

1. **Membership** — does this row belong to this half-open window?
2. **Identity** — does this row describe a work already known, and at which node?
3. **Change** — what is new for the reader relative to the previous snapshot?

Mixing these is the usual cause of "trackers" that re-announce the same paper
every week.

## 2. Input assembly and material accounting

`snapshot.discover_materials` walks the input directory deterministically
(sorted, `__pycache__`/`.git` pruned), and records for every file: relative path,
byte size, SHA-256, suffix, format, encoding, status, warnings, record count,
detected source, declared window and locator prefix.

Statuses: `parsed`, `control_file`, `unparsed`, `failed`, `ignored`, `skipped`.
Control files (`case.json`, `task.md`, `resources.yaml`, `README.md`,
`SUBMISSION.md`, `SKILL.md`, ...) are inventoried but never treated as source
rows. PDF/XML/RIS/BibTeX/NBIB/ENW/HTML are checksummed as `unparsed` with a
reason; a filename is not evidence.

Parsing supports JSON (with JSONL recovery), JSONL/NDJSON (malformed rows kept
as `{_malformed, _locator}` records), CSV/TSV (BOM, cp1252 fallback, delimiter
inference, extra-cell warnings) and blank-line separated `Key: value` blocks.
Record arrays are located through Crossref `message.items`, Europe PMC
`resultList.result`, PubMed `esearchresult.idlist`, or common array keys.

Per-material caps: 8 MiB, 5000 records, 400-character raw snippet. Reaching a cap
is reported, never silent.

## 3. Subscription extraction and window resolution

The subscription is read from `case.subscription`, falling back only to
case-level keys that actually exist (`research_question`, `sources`,
`requested_sources`, `policy`, `windows`, `window_plan`, `display_timezone`,
`queries`, `quota`, `schedule`, `as_of`). Nothing is invented: a missing policy
value falls back to a documented default (`engine.DEFAULT_POLICY`), and the
effective policy is written to `run_manifest.json` with a `policy_digest`.

Windows are resolved in this order:

1. `subscription.windows` — explicit `[start, end)` declarations.
2. `subscription.window_plan` — start + `step_hours` × `count` (used only when no
   explicit windows exist).
3. A material's own declaration: `window` object/list/string,
   `window_start`+`window_end`, or `imported_at`/`snapshot_at` with
   `lookback_hours` (default 24) forming a closed window ending at the import.
4. A date range encoded in the material path.

Every window is then normalized to UTC instants, given a deterministic
`window_id` (`w_<start>Z_<end>Z`), and labelled with its basis. Adjacent windows
are compared and `window_gap` / `window_overlap` warnings are recorded; overlaps
are allowed because the content fingerprint deduplicates re-supplied rows.

If nothing declares a window, `fallback_window` derives a single window spanning
the observed indexing instants (or `as_of − default_window_hours`) and marks the
run `partial` with the exact basis. A derived window is never presented as a
declared cadence.

**Half-open semantics.** `normalize.in_window(instant, start, end)` is
`start <= instant < end`. A record indexed exactly at a boundary belongs to the
later window only. `lookback_hours` extends the *placement* horizon
(`effective_start = start − lookback`) so a late/clock-skewed row can still be
placed; membership is still decided against the true window.

## 4. Record normalization and indexing basis

`snapshot.normalize_record` builds one canonical record per supplied row with:

- `material` (relpath, SHA-256, format, `relpath#locator`),
- `source_id`, `window_id`, `window`, `raw_field_names`,
  `raw_content_sha256`, bounded `raw_snippet`,
- normalized `title`/`title_key`/`title_tokens`, authors and author keys, year,
  venue, publication type and version label, DOI/arXiv/PMID/PMCID,
  `published_at` + precision, `indexed_at` + precision,
- `identifier_ledger` (raw → normalized → rule → origin), and
- `field_states` (`present`, `missing`, `unknown_marker`, `invalid`).

Indexing basis, in priority order:

1. `record:<field>` — the row itself carries `indexed_at` / `imported_at` /
   `first_indexed` / `created` / `deposited` / `date_added` / … .
2. `material_window:<basis>` — the material declares the import/query range.
3. `unknown` — the row cannot be placed and is reported as an unplaceable gap.

Publication dates never define a window. They are used for three things only:
timing classification, coarse-date honesty and the version chain.

## 5. Identifier normalization

Rules are pure and recorded; an invalid value is rejected with a rule name and
never truncated into a plausible identifier. See
`references/dedup-and-identity.md` for the full table. Summary:

- **DOI**: strip resolver/`doi:` prefixes, percent-decode, remove whitespace and
  trailing punctuation, casefold; require `10.<4-9 digits>/<suffix>`. arXiv data
  DOIs (`10.48550/arXiv.*`) are rejected as journal DOIs and routed to the arXiv
  normalizer instead.
- **arXiv**: strip `arXiv:`, URL prefixes (`/abs/`, `/pdf/`, `/format/`), `.pdf`,
  keep the version separately (`2601.99001` + `v3`), support old-style ids
  (`hep-th/9901001`).
- **PMID**: digits only, after prefix/URL removal.
- **PMCID**: `PMC` + digits, URL/prefix removal.
- Unknown markers (`N/A`, `unknown`, `-`, `TBD`, …) are `unknown_marker`, not
  identifiers, and never merge records.

## 6. Identity clustering

`identity.cluster_window(records, prior_works, policy)` runs union-find over the
records placed in one window, in this order:

1. **Shared strong key** (`doi:`, `arxiv:<base>`, `pmid:`, `pmcid:`) — automatic
   merge, confidence high.
2. **Declared relation target** — a correction/retraction/update row naming a
   DOI that another record carries — automatic merge, so the notice joins its
   work rather than becoming a separate paper.
3. **Identical normalized title** — automatic only with author overlap ≥ 1 and
   year gap ≤ 1; conflicting DOIs on an identical title produce
   `manual_review`, never a merge.
4. **Near-title candidates** (token Jaccard ≥ `fuzzy_title_threshold`) — only
   `manual_review` or `distinct`. Title similarity alone never merges.

Post-publication notices are never merged into the article *as duplicates*: they
are related nodes of the same work family (`node_role` ∈ correction /
retraction / commentary) reached through rule 2, not rule 3.

Each cluster carries:

- `work_uid` — stable for the lifetime of the subscription;
- `identity_basis` — the strongest available key;
- `identity_origin` — `created_in_this_window` or `matched_existing_work`;
- `strong_keys`, `title_keys`, `author_keys`, `relation_targets`;
- every `pair_decision` (rule, components, decision, confidence, notes);
- `conflicts` (conflicting DOI/PMID sets, year spread) and `reviews` (rejected
  identifier values);
- `requires_review` when anything above is unresolved.

`_match_prior` links a cluster to an existing work by shared strong key (+100),
shared normalized title with author support (+50), or shared title without
author information (+20). Ties break on the older `first_window` then `work_uid`,
so a later DOI does **not** create a second work: the family keeps its uid and
its `identity_history` records that the basis evolved.

## 7. Version chain and work status

`identity.build_chain` orders the cluster's nodes into:

```
preprint vN (by version, then date)  →  published  →  correction  →  retraction
```

with explicit edges (`revised_by`, `published_as`, `corrected_by`,
`retracted_by`, `commented_by`) and flags `has_preprint`, `has_published`,
`has_correction`, `has_retraction`. `work_status` resolves to `retracted` >
`corrected` > `published` > `preprint_only` > `related_only` > `unknown`.

Consequences that matter for scoring:

- A preprint and its journal version are one work family but two visible nodes.
- A correction or retraction is a node of the same family, not a new paper and
  not a duplicate.
- Scientifically distinct related records (commentary, protocol) stay visible.

## 8. Change-event derivation

`engine.derive_events` compares this window's clusters against
`state.works[uid].node_fingerprints`. A node fingerprint
(`identity.record_fingerprint`) hashes source, DOI, arXiv base+version, PMID,
PMCID, title key, publication date and version label — deliberately **not** the
window, material path or run time, so a cumulative export re-supplying the same
row is recognized as already seen.

Decision matrix:

| Prior work | New node role | Event |
|---|---|---|
| absent | any | `new_work` (downgraded to `retraction` when already retracted) |
| present | `retraction` | `retraction` |
| present | `correction` | `correction` |
| present | `primary_version`, prior had only preprints | `preprint_to_published` |
| present | `primary_version`, same strong key known | `metadata_update` |
| present | `primary_version`, new strong key | `new_published_version` |
| present | `preprint_version`, higher arXiv version | `revised_preprint` |
| present | `preprint_version`, known version | `duplicate_source_addition` |
| present | `preprint_version`, new work but already known keys | `preprint_posted` |
| present | commentary/related | `metadata_update` or `duplicate_source_addition` |
| present | same role/version from a new source | `duplicate_source_addition` |
| window produced nothing | — | `no_change` |

Post-processing on each event:

- **Late index**: if the publication instant precedes the window start by more
  than `late_index_threshold_days`, a `new_work`/`new_published_version`/
  `preprint_to_published` event becomes `late_index_backfill` with severity
  `low`, `underlying_event_type` preserved and `newly_published_claim: false`.
- **Retry backfill**: only nodes explicitly placed as `retry_batch_member`
  because a supplied `retry_of`/`backfill_of` range covers their original index
  instant can become `retry_backfill`. A later normal row from a source that
  failed in the past is not relabelled. The matching open range is cleared only
  after that source checkpoint succeeds.
- **Multi-source corroboration** is noted; the change is still reported once.

`timing` records `relation` (`in_window`, `before_window`, `after_window_end`,
`coarse_publication_date`, `unknown`), `late_index`, `late_index_days`,
`newly_published`, `published_at` + precision and the basis string. A
`newly_published_claim` is only ever true for an in-window, day-or-better
precise publication or the transition of a preprint to its published version.

## 9. Alert policy

`engine.decide_alerts` applies, in order:

1. `suppress_types` (default `duplicate_source_addition`, `metadata_update`) —
   evidence kept, notification dropped.
2. `no_change` — suppressed as `no_change_window`.
3. `min_severity` threshold (`info < low < normal < high < critical`).
4. Per-work cooldown (`cooldown_hours`, measured from the last alerted window
   end). Inside the cooldown, an increased severity can override it
   (`escalate_on_severity_increase`), otherwise `cooldown_active`.
5. In-window supersession: for one work, lower-severity events are suppressed in
   favour of the highest-severity change (`superseded_by_higher_severity_event`).

`engine.build_deliveries` then chunks the surviving alerts by
`max_alerts_per_window` and computes a deterministic `delivery_key` from
subscription + window + chunk index + sorted event ids, and a `delivery_id` from
that key. If the key already exists in `state.deliveries`, the delivery is
marked `previously_delivered` and every event in it is flipped to
`duplicate_delivery_prevented` — that is the mechanism that stops a rerun, a
retry or a recompute from notifying twice.

Every decision row carries `decision`, `reason_code`, `rule_id`,
`cooldown_until`, `superseded_by`, `delivery_key`, `delivery_id` and notes.

## 10. Evidence ledger

`engine.build_ledger_rows` emits one row per supplied record plus one row per
source checkpoint, and `tracker.supplementary_rows` adds rows for lookback-only
and outside-window records so nothing supplied disappears from the audit trail.

Each record row links, in one object:

```
window + basis
  → material relpath + SHA-256 + locator
  → source id + status + query plan id
  → raw record id + raw content SHA-256 + snippet
  → normalized fields (+ identifier ledger, field states)
  → window membership
  → identity decision (work_uid, basis, origin, role, pair decisions,
     conflicts, rejected identifiers)
  → change event(s)
  → alert decision(s)
  → delivery/delivery key
  → state transition (watermark before/after, window status, policy digest)
```

`event.ledger_row_ids` closes the loop in the other direction, and
`ledger_index.json` maps every row id to its window, source, material and
locator so a reviewer can jump from `result.json` to the exact supplied bytes.

## 11. State and two-phase commit

State (`state/state.json`) holds: subscription spec, policy + digest, lifecycle,
watermarks (global and per source), committed windows, works, event index,
deliveries, alert cooldowns, source checkpoints, pending backfill ranges, input
fingerprints and counters.

Commit sequence for a window:

1. `state.window_input_fingerprint` hashes window bounds, policy digest, material
   checksums, record hashes and malformed hashes.
2. `state.window_commit_token` = hash(previous state digest, window id, input
   fingerprint) — deterministic, so a retry of the same work produces the same
   token.
3. `state.begin_commit` writes `state/state.pending.json` containing the staged
   new state, digest and token.
4. The window ledger artifacts and aggregate projections are written.
5. `state.finish_commit(token)` promotes the stage to `state.json` and removes
   the pending file.

If a stage exists with the same token, the run resumes it
(`two_phase.resumed_existing_stage: true`). If it exists with a different token,
it is abandoned and reported (`abandoned_pending_commit`) rather than merged —
the safer failure. A crash therefore cannot lose a window (state never advanced)
or duplicate a delivery (delivery index never advanced twice).

Watermarks: the global watermark is the maximum committed window end. Per-source
watermarks advance only for `ok`/`empty`/`supplied_no_in_window_rows`; a
`failed`/`denied`/`partial` source keeps its old watermark, records
`last_failure_window` and `pending_backfill_from`, and appends a
`pending_backfill` range. A successful explicit retry clears only the matching
source/window debt and recomputes `pending_backfill_from` from any ranges still
open.

## 12. Replay

`replay.replay_window` needs only `ledger/<window_id>/`:

`window.json`, `snapshot.json`, `state_before_full.json`, `events.json`,
`decisions.json`, `deliveries.json`, `checkpoints.json`, `ledger_rows.jsonl`,
`bundle.json` (with per-artifact SHA-256).

It re-runs `records_for_window → cluster_window → derive_events → decide_alerts →
build_deliveries → build_ledger_rows → apply_window` with the recorded policy and
state, then compares recorded vs recomputed event ids, delivery ids, ledger row
ids and the resulting state digest, and verifies every frozen artifact hash. It
does not read `/input` unless `--input-dir` is passed for checksum verification,
and it never mutates committed state.

## 13. Output-contract adaptation

The substantive result is built first, then adapted:

1. `contract.parse_contract` accepts JSON-Schema (`properties`/`required`),
   `fields` as a map or list, a plain field map, or an embedded
   `output_contract`.
2. `build_mapping` maps each contract field through a semantic alias table
   (`case_id`, `status`, `result`, `evidence`, `uncertainty`, `changes`,
   `windows`, `alerts`, `subscription`, `coverage`, `queries`, `counts`, `run`,
   `research_question`, `summary`, `artifacts`), coercing only when the declared
   type allows it.
3. A field with no defensible mapping becomes `null` plus a `problems` entry.
   Required non-nullable fields therefore fail validation rather than receiving
   fabricated content; the rich `substantive_result.json` remains available for
   manual mapping.
4. `choose_status` maps the requested status onto the contract's enum, recording
   the substitution.
5. `validate_result` checks the exact case-id semantic (including aliases such
   as `caseId`), required fields, nested object/array requirements, type/enum
   conformance and strict additional-property restrictions. Unsupported schema
   composition (`$ref`, `oneOf`, conditionals, etc.) fails closed and is listed
   for manual mapping.

The exact `case_id` and field names/types are preserved. Nothing is invented to
satisfy a shape.

## 14. Determinism and versions

- Sorting is always explicit (materials by relpath, clusters by first record
  index, events by role/severity/work/event id).
- Identifiers and keys are content hashes, not counters or clock values.
- `--run-at` is the only wall-clock input; the same value reproduces byte
  identical core artifacts (verified by the test suite).
- Versions: `TRACKER_VERSION=1.0.0`, `NORMALIZATION_VERSION=lut-norm-1.0`,
  `POLICY_VERSION=lut-policy-1.0`, state schema `lut-state-1`, result schema
  `lut-1`. The policy digest is recorded with every window and every ledger row.

## 15. Boundaries

The method does not authenticate to services, bypass limits, invent records,
claim live/global/latest coverage, judge topical relevance, or establish
full-text citation facts beyond the supplied rows. It does not merge probable
duplicates without identifier or author/year support, and it does not hide a
failed source behind a successful one.
