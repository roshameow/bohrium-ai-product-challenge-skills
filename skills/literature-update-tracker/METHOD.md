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

Per-material caps: 8 MiB, 2000 records, 400-character raw snippet. Reaching a cap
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
the observed indexing instants (or `as_of − default_window_hours`) and records
the exact basis in `windows.json` and in `uncertainty.completeness.gaps`. A
derived window is never presented as a declared cadence, and it does not
downgrade the run status (see §13.1).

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
never truncated into a plausible identifier. See section 16 for the full table. Summary:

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
  → normalized fields (title, authors, venue, year, identifiers, field states)
  → window membership
  → identity decision (work_uid, basis, origin, role, pair decisions,
     conflicts, rejected identifiers)
  → lexical relevance basis (declared terms vs normalized title)
  → change event(s)
  → alert decision(s)
  → delivery/delivery key
  → state transition (watermark before/after, window status, policy digest)
```

`event.ledger_row_ids` closes the loop in the other direction, and
`ledger_index.json` maps every row id to its window, source, material and
locator so a reviewer can jump from `result.json` to the exact supplied bytes.
The `query_plan_id` on a row is the same deterministic id that
`query_plans.json` emits (`snapshot.plan_id_for`), so the query/filter record and
the evidence row join without guessing.

## 10b. Candidate screening, relevance and omission notes

The task asks for a traceable candidate set together with the filtering basis and
an explicit omission statement. `tracker.build_candidate_ledger` derives these
from the *same* ledger rows that the evidence chain uses, so the two views can
never disagree:

- every supplied record (in-window, lookback, outside-window, malformed) becomes
  a candidate with a `disposition` and a plain-language `selection_basis`;
- a per-window `rank` orders candidates by disposition priority, escalation and
  lexical relevance — a display order, never a quality verdict;
- `engine.relevance_for` reports the deterministic overlap between the declared
  subscription terms and the record's normalized title (`matched_terms`,
  `score`, `basis`). It is a *selection basis*, not a topical judgement, and a
  low score never removes a row;
- `tracker.build_omissions` emits `uncertainty.omissions`, which lists every
  supplied row that did not become a change, with its reason, locator and
  evidence pointer, plus the source coverage gaps.

The candidate ledger is written to `candidates.json` and to
`substantive_result.candidates`. The compact `evidence` array in `result.json`
carries the same title/authors/venue/doi, disposition, rank, relevance and query
plan id, so the contract-shaped result alone is enough to review each candidate.
No new status or exit-code gate is introduced: screening describes a produced
deliverable, it never withholds one.

## 10c. Deduplication, normalization and notice accounting

Deduplication and normalization are computed once per window and reported three
ways: inline on every evidence row and candidate, in dedicated artifacts, and in
a compact projection inside `uncertainty.deliverable_accounting`.

- `tracker.dedup_key_for` builds a stable key with the preference order
  `doi:` → `arxiv:` (base, version dropped) → `pmid:` → `pmcid:` →
  `title:<title_key>|year:<y>|author:<first author key>`. The key is a label, not
  a filter.
- `tracker.build_dedup_accounting` groups the rows of one window by that key.
  The earliest-indexed row is `primary`; the others are `duplicate_source` with a
  `duplicate_of` pointer to the primary and `cross_source: true` when the group
  spans more than one source. Every group is written to `dedup_report.json`.
  This makes a cross-source duplicate visible instead of merely counted.
- `tracker.build_normalization_accounting` records, per window, identifier
  coercions (only when the raw value actually differs from the normalized one),
  rejected identifiers with their rule and locator, missing-field counts,
  title-key collisions and publication-date precision. It is written to
  `normalization_report.json`.
- `tracker.build_notice_register` collects every row whose disposition is
  `retraction` or `correction`, resolves the affected work from committed state
  and reports the notice type, title, DOI, declared `target_dois`, affected work
  status (`retracted` / `corrected`) and alert decision. It is written to
  `notices.json`. A notice is never merged into the article record and never
  counted as a new article.

## 10d. Coverage matrix and machine-readable diffs

- `tracker.build_coverage_matrix` emits `coverage_matrix.json`: for each window
  and each requested/discovered source it records the checkpoint status
  (`ok`, `failed`, `empty`, `absent_in_window`, `supplied_no_in_window_rows`),
  records supplied and in-window, the source's material relpaths and the
  window-to-window continuity (`previous_window_end`, `gap_seconds`,
  `contiguous`). It states explicitly that recall cannot be measured from a
  supplied snapshot alone.
- `tracker.build_window_diff` emits one delta per committed window (also in
  `diffs.json`): `works_added`, `works_updated` (with status before/after and new
  node fingerprints), `works_unchanged`, `status_transitions`, change events,
  watermark and state version before/after, and the snapshot membership with
  `new_dedup_keys` and `re_supplied_dedup_keys`. This is the machine-readable
  diff that lets any increment be recomputed and compared without re-deriving
  the whole history. It is frozen per window in `ledger/<wid>/diff.json`.
- `tracker.diff` command reads these artifacts back (`diff --out-dir ...
  [--window-id ...]`) and returns a read-only increment view: events, works
  added/updated, snapshot delta, candidate disposition counts and per-source
  coverage for the selected window. It never recomputes state and never changes
  a status.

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
`diff.json`, `bundle.json` (with per-artifact SHA-256).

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
   It never receives fabricated content, and the note never rewrites `status`;
   the rich `substantive_result.json` remains available for manual mapping.
4. `choose_status` maps the requested status onto the contract's enum, recording
   the substitution.
5. `validate_result` checks the exact case-id semantic (including aliases such
   as `caseId`), required fields, nested object/array requirements and type/enum
   conformance. Those are hard errors because the runtime contract itself
   mandates them. Unsupported schema composition (`$ref`, `oneOf`,
   conditionals, etc.), a required field left null and extra runtime keys under
   `additionalProperties: false` are reported as warnings.

The exact `case_id` and field names/types are preserved. Nothing is invented to
satisfy a shape.

### 13.1 Pruned-gate status policy

`_status_for` no longer downgrades a produced result. It emits `complete` and a
status note, and every coverage fact is listed in
`uncertainty.completeness` (`level`, `gaps`) plus the dedicated uncertainty
lists. `partial` is reserved for the contract enum mapping path and `skipped`
for a paused subscription; `failed` only when no result can be produced at all.
`run` exits 0 once the artifacts are written, even when `validate` still reports
a warning.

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

---

## 16. Normalization and identity rules (reference tables)

Everything here is implemented in `scripts/normalize.py` and
`scripts/identity.py`. Rules are pure: the same raw value always yields the same
normalized value, rule name and rejection reason.

### 16.1 Text normalization

| Function | Behaviour |
|---|---|
| `nfkc` | Unicode NFKC; non-strings coerced with `str()` |
| `strip_diacritics` | NFKD + drop combining marks (used for keys only) |
| `clean_text` | NFKC, control characters removed, whitespace collapsed; display-safe |
| `is_unknown` | `""`, `-`, `N/A`, `NA`, `none`, `null`, `nil`, `unknown`, `not reported`, `TBD`, `???`, em/en dash, … |
| `title_key` | casefold, diacritics stripped, punctuation → space, trailing `[preprint]`/`(v2)`/`preprint` removed |
| `title_tokens` | `title_key` tokens minus a fixed English stopword list |
| `jaccard` | token-set Jaccard, used only for review candidates |

`title_key` deliberately keeps content words (no stopword removal) so two
different titles cannot collapse because they share function words. `year`,
`venue` and identifiers are never rewritten in the output — normalization keys
exist only for matching.

### 16.2 DOI

Accepted and normalized to lowercase `10.<4-9 digits>/<suffix>`:

- `10.1000/ABC.123` → `10.1000/abc.123` (casefold)
- `https://doi.org/10.1000/abc.123` → prefix stripped
- `http://dx.doi.org/10.1000/abc.123`, `doi.org/...`, `doi:...`, `doi ...`
- percent-encoded suffixes are decoded
- surrounding `<>"'[]()` and trailing `.,;:)]}>'"` removed
- internal whitespace removed

Rejected (never truncated):

| Input | Rule | Reason |
|---|---|---|
| `N/A`, `unknown`, `-` | `doi:unknown_marker_rejected` | unknown marker |
| `10.1000` (no suffix) | `doi:shape_rejected` | shape |
| `10.48550/arXiv.2601.99001` | `doi:arxiv_data_doi_not_a_journal_doi` | data DOI; route to arXiv |
| empty after stripping | `doi:empty_after_strip` | empty |

### 16.3 arXiv

The **base id and version are separate**. `2601.99001v3` → base
`2601.99001`, version `3`; a missing version defaults to 1. Accepted forms:
`arXiv:2601.99001`, `https://arxiv.org/abs/2601.99001v2`,
`https://arxiv.org/pdf/2601.99001v2.pdf`, `10.48550/arXiv.2601.99001`,
old-style `hep-th/9901001v2`. `arxiv:<base>` is the strong key, so `v1` and `v2`
are one work family with two nodes, while `v2` alone is a revision event.

### 16.4 PMID / PMCID

- PMID: `PMID: 12345678`, `https://pubmed.ncbi.nlm.nih.gov/12345678/` →
  `12345678`; non-numeric values rejected (`pmid:digits_only_rejected`).
- PMCID: `PMC1234567`, `1234567`, `https://ncbi.nlm.nih.gov/pmc/articles/PMC1234567/`
  → `PMC1234567`; malformed values rejected (`pmcid:shape_rejected`).

### 16.5 Instants, windows, time zones

`parse_instant` accepts ISO 8601 with `Z` or `±HH:MM` (converted to UTC),
space-separated datetimes, `YYYY-MM-DD`, `YYYY-MM`, `YYYY`, epoch seconds (10
digits) and milliseconds (13 digits), Crossref `date-parts` (list or
`{"date-parts": [[y, m, d]]}`), and common dict keys (`value`, `date`, `iso`,
`datetime`, `timestamp`). It returns `(utc_datetime, precision, rule)`.

Precision is one of `second`, `minute`, `day`, `month`, `year`. Coarse values are
anchored at the **start** of their period and are never widened: a
`2026` publication date is `2026-01-01T00:00:00Z` with precision `year`, and the
timing classifier then refuses a newly-published claim.

Window membership is half-open: `start <= instant < end`.

`format_instant(instant, display_timezone)` renders through `zoneinfo` when
available and falls back to a fixed `UTC±HH:MM` offset; an unavailable zone is
rendered as an explicit string rather than silently treated as UTC.

### 16.6 Publication type and version label

`classify_publication` inspects declared types, title prefixes, venue hints,
source id and identifier shape, in this order:

1. retraction markers (`retraction`, `retracted publication`, `withdrawal`,
   `concern`, title starting `Retraction Note:`) → `retraction`
2. correction markers (`correction`, `corrigendum`, `erratum`, `expression of
   concern`, `addendum`, title starting `Correction to:`) → `correction`
3. preprint markers (`posted-content`, `preprint`, preprint server venues such as
   arXiv/bioRxiv/medRxiv/SSRN, or arXiv id without a DOI) → `preprint` +
   `preprint_vN`
4. review types → `review`; comment/editorial/letter → `commentary`
5. journal-article / proceedings / book / report → `published`
6. DOI present without a type → `published` (rule recorded as
   `type:doi_implies_published`)
7. otherwise `other` / `unknown`

`VERSION_RANK` orders `unknown 0 < preprint_v1 10 < v2 20 < v3 30 < … <
published 55 < correction 60 < retraction 70`.

### 16.7 Identity decisions

| Signal | Decision | Confidence |
|---|---|---|
| shared normalized DOI / arXiv base / PMID / PMCID | `auto_merge` | high |
| record declares a relation targeting another record's strong key | `auto_merge` | high |
| identical `title_key` + ≥1 shared author + year gap ≤1 | `auto_merge` | high (year gap 0) / medium |
| identical `title_key`, conflicting DOIs | `manual_review` | low |
| identical `title_key`, insufficient author/year support | `manual_review` | low |
| token Jaccard ≥ threshold + author/year support | `manual_review` | low |
| token Jaccard ≥ threshold, no support | `distinct` | low |
| corrections/retractions with the article's title | `distinct` (related node) | high |

There is no rule under which title similarity alone merges two records.

### 16.8 Prior-work matching and uid stability

`_match_prior` scores a new cluster against committed works:

| Evidence | Score |
|---|---|
| shared strong key +100 per key | `100 + n` |
| shared `title_key` + author overlap | `50 + overlap` |
| shared `title_key` without author information on either side | `20` |

Ties break on the older `first_window`, then `work_uid`. A matched cluster keeps
the existing `work_uid`; the new `identity_basis` is appended to
`identity_history`. That is what keeps a preprint's alerts and cooldown attached
to the work after its DOI appears.

### 16.9 Conflicts and reviews

`_detect_conflicts` emits `conflicting_doi`, `conflicting_pmid` and `year_spread`
(>3 years) records. None of them deletes a row or forces a resolution: the
cluster is retained and flagged, and `requires_review` becomes true in the state
and in the result's `review_queue`. Rejected identifier values are recorded per
record as `rejected_identifier` reviews, so `N/A` in a DOI field is visible
rather than invisible.

---

## 17. Source profiles and date semantics (reference tables)

The tracker never executes a query. These profiles document what each source's
dates mean so that "new" is not confused with "published", and so the emitted
query plan is a truthful description rather than a fake request.

`query_plans.json` contains one plan per (window, source) with
`executed_requests: 0`, the profile, supplied query text, variants (all
`executed: false`), budget (planned vs observed) and a status ledger.

## Crossref

| Item | Value |
|---|---|
| Syntax | `query.bibliographic=<terms>` with `filter=from-index-date,until-index-date` |
| Index date field | `indexed`/`created`/`deposited` (record level) |
| Publication dates | `published`, `published-print`, `published-online`, `issued` |
| Pitfall | index date ≠ publication date; a 2019 paper can appear in today's index |
| Tracker use | membership from `indexed_at` when supplied; `issued`/`published-*` for timing and late-index detection |

Crossref `issued` frequently has only a year. The tracker keeps precision
`year`, anchors at January 1, and refuses a newly-published claim.

## Europe PMC

| Item | Value |
|---|---|
| Syntax | `query=TITLE_ABS:"…" AND AUTH:"…"` with `resultType=core`, `cursorMark` |
| Date fields | `firstPublicationDate` (publication), `firstIndexDate`/`dateOfCreation` (index) |
| Pitfall | cumulative exports re-supply rows already delivered |
| Tracker use | re-supplied rows get the same `record_fingerprint` and yield no new event; a genuinely new row is placed by its own index instant |

`commentCorrectionList.commentCorrection` is read as a declared relation, which
is how a retraction note joins its article's work family.

## PubMed

| Item | Value |
|---|---|
| Syntax | `term=…`, `datetype=edat`, `mindate`/`maxdate`, `retstart`/`retmax` |
| Date fields | `edat` (Entrez/indexing), `dp`/`pubdate` (publication) |
| Pitfall | `edat` is an indexing event, not a publication event |
| Tracker use | `esearchresult.idlist` is supported as PMID-only rows; those rows cannot produce a publication claim |

## arXiv

| Item | Value |
|---|---|
| Syntax | `search_query=…` with `submittedDate` range, `sortBy=submittedDate` |
| Date fields | `published`/`submitted` (v1 date), `updated` (latest version date) |
| Pitfall | `v2` is a revision of one work, not a new work |
| Tracker use | `arxiv:<base>` is the strong key; version is kept separately; a higher version is a `revised_preprint` event |

## Publisher / retained response

Syntax is used **only** when the case declares it. An undeclared `q=` form is a
labelled placeholder, never an executable guess. A retained failed response
(`status: failed`, `error: rate_limited`) becomes a source checkpoint with the
observed error, a frozen per-source watermark and a queued backfill range.

## Reference graph

Seeds, direction and depth define expansion. Graph expansion is not a
new-publication signal, so it is described and never converted into an indexing
event.

## Local / incremental import

The batch's `imported_at`/`window_start`/`window_end` is the only indexing
evidence. `batch_id`/`import_batch`/`import_id` are preserved; a repeated or
conflicting batch declaration is flagged rather than collapsed, and older rows
are never deleted.

## Alert-relevant severity by change type

| Event | Base severity |
|---|---|
| `retraction` | critical |
| `preprint_to_published` | high |
| `correction` | high |
| `new_work`, `new_published_version` | normal |
| `preprint_posted`, `revised_preprint`, `late_index_backfill`, `retry_backfill` | low |
| `metadata_update`, `duplicate_source_addition`, `no_change` | info |

`min_severity` filters these; `suppress_types` removes event types entirely from
notification while keeping their evidence; a per-work cooldown and in-window
supersession then thin the remainder.

## Honesty statement repeated in every run

- Only organizer-supplied local snapshots were read.
- No live, global or complete coverage is claimed.
- A source failure is a coverage gap, not an empty result set.
- A late-indexed old paper is a backfill event, not a new publication.
- An empty window means "nothing new in the supplied snapshot", not "no such
  literature exists".
