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
   and the reason. Exclusion is never silent.

## Case-declared sources and records

If the case names its sources (`{"id": "S07", "path": "papers/x.md"}`), the id in
every locator is that id, not a traversal-order number. A record that quotes its
named source is an evidence pointer: it is resolved to the source with an exact
`char_start`/`char_end` and never counted as an additional document (a case with
9 sources and 10 records reports 9 sources, 10 records). A record whose quote is
not an exact substring keeps its own artefact source and is never cited as a
verbatim quote.

## Validation

`assess.py validate` re-reads every source and checks each row:

- the source id exists;
- the exact slice at `char_start` equals `quote` (or, if the same quote occurs
  earlier in the source, the quote is still present and the mismatch is
  reported);
- the row belongs to a claim that exists.

A fabricated quote, a one-character offset shift or an unknown source id is
reported by `validate` as a `WARN:` **advisory** and by
`validate_advisories()`; it does not make the delivered result unusable, so a
locator defect is visible without discarding the assessment. `validate` only
fails on a structurally unreadable `result.json`. This is what makes
"evidence回链" checkable rather than rhetorical.
