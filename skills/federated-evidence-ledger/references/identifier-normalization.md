# Identifier normalization

Applies to every supplied source row. Normalization never changes the stored raw
value: each attempt is written to the record's `identifier_ledger` with the input,
the normalized value, the rule chain and the source pointer. A rejected value is
kept as a warning, not silently coerced into something else.

## DOI

Accepted: bare DOI, `doi:` prefix, `https://doi.org/…`, `http://dx.doi.org/…`,
angle-bracketed values, percent-encoded suffixes.

Transformations (rule names are concatenated with `+`):

- `doi_from_url`, `doi_prefix_stripped`, `percent_decoded`;
- `punctuation_stripped` removes trailing `. , ; : ' " < > 。 ， 》` and any
  unbalanced closing bracket;
- `lowercased`.

Rejected (`doi_pattern_not_matched`) when the value does not match
`10.<4-9 digits>/<suffix>`, for example `10.12/x` or free text. No fuzzy DOI
repair is attempted.

## PMID

`pmid_integer`, `pmid_prefix_stripped` (`PMID:`, `PMID#`), `whitespace_removed`.
Only 1–9 digits are accepted; `PMID: 12a45` is rejected rather than truncated to
`1245`.

## PMCID

`pmcid_canonical` (`PMC123`), `pmcid_from_url`
(`…/pmc/articles/PMC123/`), `uppercased`, plus `pmc-`/`pmc ` prefix repair.
Rejected when the result is not `PMC` + digits.

## arXiv

`arxiv_direct`, `arxiv_from_url` (`arxiv.org/abs|pdf/…`), `arxiv_prefix_stripped`,
`pdf_suffix_stripped`, `version_stripped` (`v3`), `old_style`
(`math.GT/0309136` → `math.gt/0309136`). New-style IDs are `YYMM.NNNN(N)`.

## Secondary identifiers

`other_ids` (Crossref `article-id`, publisher `PII`, `handle`, `isbn`, `issn`,
OpenAlex/Semantic Scholar/MAG ids, clinical-trial ids) are normalized by type
alias. When the declared type is a core kind (`doi`, `pmid`, `pmcid`, `arxiv`),
the value is routed into that strong identifier and marked
`routed_to: "doi"` with rule `other_ids+<doi rule>`. Other types stay secondary
and never trigger an automatic merge.

## A DOI URL is still a DOI

A `URL`/`link`/`html`/`self` value containing `doi.org/` is treated as a DOI and
recorded with origin `url_field`. This avoids losing identity when a retained
response only exposes the resolver link.

## Versioning

`NORMALIZATION_VERSION` is written into the run manifest and into each merged
identifier block. Changing a rule requires bumping that version so two runs are
comparable.
