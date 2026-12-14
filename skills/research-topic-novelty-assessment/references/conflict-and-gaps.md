# Conflict evidence and research gaps

## Conflicts

A retrieved passage is registered as `counter_evidence` when it carries a
contrast/negation cue (`however`, `but`, `although`, `does not`, `fails to`,
`limited`, `not significant`, `contradict`, `但是`, `然而`, `不显著`, …) **and**
shares at least two tokens with the claim.

Each conflict carries a quote, a locator, the cue and an adjudication:

| Wording | Adjudication |
|---|---|
| limitation / small sample / "only" | retained: the source bounds the claim's scope; it does not refute it |
| fail / not significant / contradict | retained as contrary evidence: unresolved by the corpus, carried into uncertainty |
| other contrast | retained as a scope/contrast statement narrowing the conditions |

Rules:

- A claim with conflicts keeps its verdict but is annotated (`contested: true`,
  `conflict_count`) and the reason gains a NOTE pointing at the conflicts.
- Conflicts are never averaged away. They appear in `conflicts`,
  `evidence_matrix`, `uncertainty.conflicts` and `REPORT.md`.
- "No conflicts found" is a retrieval result, not proof of consistency, and the
  report says so.

## Gaps

| Kind | Trigger | Reading |
|---|---|---|
| `corpus_gap` | a claim is `substantive` | no supplied source covers the element set; an external search is required before calling it a research gap |
| `unresolved` | a claim is `undetermined` with partial overlap | the corpus cannot separate a substantive difference from a lexical one |
| `dimension_not_reported` | no **compared** source reports that comparison dimension | the comparison matrix cannot be completed on that axis |

The `dimension_not_reported` test is evaluated against the delivered
`comparison_matrix` itself (a dimension counts as reported exactly when some
delivered row has a value for it), so a gap statement can never contradict a row
the reader can see. Before this, the test used a separate retrieval pass and
could report "no retrieved passage reports the task dimension" while the matrix
in the same file showed a task value — an internal inconsistency.

Every gap has an id, a linked claim (when applicable), an evidence count and a
statement that names the missing thing. Gaps feed `recommendation.actions`.
