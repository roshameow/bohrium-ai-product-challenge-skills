# Source profiles and date semantics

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
