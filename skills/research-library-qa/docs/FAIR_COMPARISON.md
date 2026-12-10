# Fair baseline/Skill comparison

Do not claim hidden-case improvement from prose or synthetic tests. For each organizer case, compare baseline Agent and Skill Agent under the same input bytes, question set, model/runtime, tool permissions, and time/request budget.

## Quality measures

1. **Question completion**: questions with an answer or explicit refusal / total.
2. **Atomic claim support**: claims with at least one resolvable source anchor / claims.
3. **Quote validity**: direct claims with an exact quote in a cited anchor / direct claims.
4. **Locator completeness**: citations with file + version state + page when real, otherwise paragraph/row/line unit.
5. **Version correctness**: current-state claims supported by applicable current/explicitly ordered sources; historical-only misuse count.
6. **Conflict preservation**: known conflicting evidence represented on both sides and not silently collapsed.
7. **No-evidence discipline**: unsupported questions explicitly refused; unsupported confident answers count.
8. **Failure honesty**: unreadable, scan, permission, format, empty, alias, and truncation states reported rather than omitted.
9. **Contract completeness**: original case ID, output fields, and rubric blocks preserved.
10. **Replay integrity**: another run resolves every cited anchor and reproduces core fingerprints for unchanged inputs/tool outputs.

## Efficiency measures

Record native trace/tool calls rather than estimates:

- discovery/index calls;
- retrieval calls per question;
- full-anchor `show` calls;
- manual file opens needed to locate a citation;
- number of citations requiring human path/page repair;
- elapsed time to a validator-clean result;
- reruns needed after validation errors.

The Skill's deterministic index is expected to reduce repeated directory scans and manual citation repair, but this is a hypothesis until measured on the fixed cases.

## Comparison artifact

A fair comparison table should include case ID, condition, run/repetition, input fingerprint, core fingerprint, measures above, actual failures, and links to native trace/output manifests. Do not ship organizer hidden cases, whiteboards, or prepared formal answers in the Skill package.
