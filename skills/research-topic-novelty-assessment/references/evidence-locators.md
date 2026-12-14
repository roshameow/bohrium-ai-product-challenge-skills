# Evidence locators

A judgement is only as good as the sentence behind it. Every evidence row in
`evidence_matrix` and `conflicts` carries:

```jsonc
{
  "source_id": "S03",
  "source_title": "causal-benchmark.md",
  "location": {
    "path": "sources/causal-benchmark.md",
    "section": "Evaluation",
    "passage_id": "S03-sec04-p0002",
    "char_start": 812,
    "line_start": 21
  },
  "quote": "Directed graph recovery is measured with structural intervention distance.",
  "quote_sha1": "8f2c…"
}
```

## Rules

1. **Exact substring.** `quote` is an exact slice of the source's normalised
   text: `source_text[char_start:char_start + len(quote)] == quote`. No ellipsis,
   no paraphrase, no stitching of two passages.
2. **Section and passage id** identify the block even if the file changes; the
   offsets make the quote re-findable in the packaged version.
3. **One row, one claim.** A row states which claim it supports or contests, and
   its `role` (`supporting_prior_art`, `context`, `counter_evidence`).
4. **Scores are recorded**, not just the verdict: `combined`,
   `element_coverage`, `lexical_overlap`, `bm25`. A reader can recompute the
   ranking from the passage and the claim.
5. **Screening is recorded per source**: `included`, `excluded_distant`,
   `excluded_no_passage`, `included_as_record_context`, with the matched terms
   and the reason. Exclusion is never silent. Each row also states
   `claim_element_hits`, `domain_anchor_hits`, whether the source entered the
   comparison matrix (`in_comparison_matrix`, `comparison_status`) and, when the
   case declares a protocol, which declared criteria its text matches
   (`declared_criteria`). A source screened in but not comparable carries
   `comparison_note` explaining why, so the screening table and the comparison
   matrix cannot appear to disagree.

## Case-declared sources and records

If the case names its sources (`{"id": "S07", "path": "papers/x.md"}`), the id in
every locator is that id, not a traversal-order number. A record that quotes its
named source is an evidence pointer: it is resolved to the source with an exact
`char_start`/`char_end` and never counted as an additional document (a case with
9 sources and 10 records reports 9 sources, 10 records). A record whose quote is
not an exact substring keeps its own artefact source and is never cited as a
verbatim quote.

Every declared record is then **delivered** in the `declared_records` block:

```jsonc
{"record_id": "R01", "source_id": "S01", "field": "Conclusion",
 "claim_id": "C1", "quote": "…", "quote_sha1": "…",
 "locator": {"source_id": "S01", "path": "sources/x.md",
             "section": "Conclusion", "char_start": 664,
             "line_start": 16, "passage_id": "S01-sec05-p0001"},
 "resolution": "exact_source_quote",
 "comparison_fields": {"task": false, "method": false, "data": false,
                       "evaluation": false, "conclusion": true},
 "inclusion_reason": "case-declared exact-source evidence; the quote is a
                      verbatim substring of the named source at the recorded
                      offset"}
```

The block reports `total` / `resolved` / `unresolved`, `fields_covered` and
`claims_linked`. The claim link is the record's declared one when the case gives
it, otherwise the claim whose elements overlap the quote most. An unlocatable
record is `unresolved`, is listed in `exceptions` as `record_unresolved`, and is
never promoted to evidence — the case's own evidence is delivered, not assumed.

## Validation

`assess.py validate` re-reads every source and checks each row:

- the source id exists;
- the exact slice at `char_start` equals `quote` (or, if the same quote occurs
  earlier in the source, the quote is still present and the mismatch is
  reported);
- the row belongs to a claim that exists.

A fabricated quote, a one-character offset shift or an unknown source id is a
hard validation failure. This is what makes "evidence回链" checkable rather than
rhetorical.
