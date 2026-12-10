# Normalization and identity rules

Everything here is implemented in `scripts/normalize.py` and
`scripts/identity.py`. Rules are pure: the same raw value always yields the same
normalized value, rule name and rejection reason.

## 1. Text normalization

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

## 2. DOI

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

## 3. arXiv

The **base id and version are separate**. `2601.99001v3` → base
`2601.99001`, version `3`; a missing version defaults to 1. Accepted forms:
`arXiv:2601.99001`, `https://arxiv.org/abs/2601.99001v2`,
`https://arxiv.org/pdf/2601.99001v2.pdf`, `10.48550/arXiv.2601.99001`,
old-style `hep-th/9901001v2`. `arxiv:<base>` is the strong key, so `v1` and `v2`
are one work family with two nodes, while `v2` alone is a revision event.

## 4. PMID / PMCID

- PMID: `PMID: 12345678`, `https://pubmed.ncbi.nlm.nih.gov/12345678/` →
  `12345678`; non-numeric values rejected (`pmid:digits_only_rejected`).
- PMCID: `PMC1234567`, `1234567`, `https://ncbi.nlm.nih.gov/pmc/articles/PMC1234567/`
  → `PMC1234567`; malformed values rejected (`pmcid:shape_rejected`).

## 5. Instants, windows, time zones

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

## 6. Publication type and version label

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

## 7. Identity decisions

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

## 8. Prior-work matching and uid stability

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

## 9. Conflicts and reviews

`_detect_conflicts` emits `conflicting_doi`, `conflicting_pmid` and `year_spread`
(>3 years) records. None of them deletes a row or forces a resolution: the
cluster is retained and flagged, and `requires_review` becomes true in the state
and in the result's `review_queue`. Rejected identifier values are recorded per
record as `rejected_identifier` reviews, so `N/A` in a DOI field is visible
rather than invisible.
