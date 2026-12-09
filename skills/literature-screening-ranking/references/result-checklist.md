# Result completion checklist

## Contract and invocation
- [ ] Actual `/input/case.json` and `task.md` were read.
- [ ] Exact `case_id` is preserved.
- [ ] Every required nested field, type, enum, pattern, size bound, combination branch, and strict extra-key rule passes `case_tool.py validate`.
- [ ] Unsupported contract keywords fail closed and are manually mapped/validated rather than ignored.
- [ ] Custom contract fields, if any, were mapped from `substantive_result.json` rather than guessed.
- [ ] Final files are under `/app/output`, not only `/app/work`.

## Scope and criteria
- [ ] Result states finite supplied snapshot.
- [ ] Research question is reproduced without changing meaning.
- [ ] Supplied query inputs, finite scope, date/source limits, and notes are retained in `search_context`.
- [ ] Requirements, exclusion conditions, and preferences are separate.
- [ ] Every hard rule declares the action when evidence is unknown.
- [ ] Conflicting/underspecified rules are disclosed.
- [ ] No generic prestige, citation, recency, or design bias was added.

## Coverage
- [ ] Candidate-array pointer and input count are recorded.
- [ ] Every input pointer appears exactly once in `screening_table.json`.
- [ ] Include + pending + exclude equals input total.
- [ ] Malformed and duplicate records were not silently dropped.
- [ ] `case_tool.py coverage` passes.

## Evidence and decisions
- [ ] Every match/mismatch has a literal scalar-field excerpt and resolvable pointer.
- [ ] Evidence level is allowed by that criterion.
- [ ] Paper-fact evidence points inside the record; permitted external policy evidence is explicitly configured and labelled.
- [ ] Every unknown names the exact fact needed.
- [ ] Missing evidence did not become automatic exclusion.
- [ ] The program derived labels from the criterion matrix; labels were not merely asserted.
- [ ] Confidence and uncertainty are separate and honest.
- [ ] Opinions/labels were preserved as provenance, not treated as paper facts.

## Duplicates and versions
- [ ] Persistent identifiers were normalized and checked first.
- [ ] Title-only similarity did not trigger a merge.
- [ ] Each manual family relation has exact evidence, confidence, and members.
- [ ] Malformed identifiers were preserved but not used for automatic merging.
- [ ] Every non-zero version preference is bounded and backed by a local status/version excerpt.
- [ ] Preprint/final and related-publication handling is explicit.
- [ ] Canonicalization did not change record-level coverage counts.
- [ ] Conflicting identifiers/authors/years remain visible.

## Ranking
- [ ] Hard gating occurs before ranking.
- [ ] Evidence role reflects the actual question.
- [ ] Complete lexicographic key and input-order tie-break are exposed.
- [ ] Requested `k` is followed and any shortfall explained.
- [ ] Repeated execution with the same ledger produces the same order.

## Edge cases and honesty
- [ ] Empty, malformed, missing-abstract, policy-conflict, opinion-conflict, many-tie, and access-failure behavior is explicit.
- [ ] Actual source paths/locators are listed.
- [ ] Partial status identifies what is incomplete and why.
- [ ] No global recall, completed-human-review, time-saving, or benchmark-improvement claim was invented.
- [ ] `validation_report.json` is valid and no check was weakened to force a pass.
