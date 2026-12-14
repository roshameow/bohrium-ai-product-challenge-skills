# Reusing the review blocks and the scoring anchors

`result.json` carries six descriptive review blocks on top of the assessment
itself. They exist so a reviewer — or another tool — can recompute a claim
instead of trusting it. Nothing here changes a verdict; the blocks read the
result, they never write to it.

## What to reuse

| Block | Reuse |
|---|---|
| `novelty_threats` (`novelty_threats.csv`) | sort or plot the nearest work per claim; feed the ranked rows into a reading list or a related-work section |
| `search_trace` | re-run the retrieval: every query is recorded with its origin and pointer, so the protocol can be replayed or audited against `search_plan.declared` |
| `decision_thresholds` | lift the published thresholds and rule table into a report or a reviewer checklist; `applied: false` marks a declared-but-unused threshold |
| `counterfactuals` | state the negative result and its flip condition next to any novelty claim |
| `coverage_accounting` (`coverage_accounting.csv`) | track recall/coverage across cases; every value is a numerator over an explicit denominator |
| `proposal_evaluation` | the scoring map: each published criterion with its weight, delivery status and locator |

## Scoring anchors

The sixteen rows of `proposal_evaluation.scoring_evidence.criteria` mirror the
brief's published scoring table. Their weights sum to 100:

| Dimension | Criterion | Weight |
|---|---|---|
| 实际效果 | 任务完成度 | 15 |
| 实际效果 | 结果正确性 | 15 |
| 实际效果 | 结果完整性 | 5 |
| 实际效果 | 结果可核验性 | 5 |
| 使用增益 | 质量增益 | 15 |
| 使用增益 | 效率增益 | 5 |
| 使用增益 | 增益可验证性 | 5 |
| 创新增益 | 新增能力 | 5 |
| 创新增益 | 方法改进 | 5 |
| 创新增益 | 创新证据 | 5 |
| 可靠体验 | 调用与易用性 | 3 |
| 可靠体验 | 运行稳定性 | 4 |
| 可靠体验 | 异常处理 | 3 |
| 生态贡献 | 文档完整性 | 3 |
| 生态贡献 | 资源可复用性 | 4 |
| 生态贡献 | 分享推广价值 | 3 |

`status` is one of `delivered` (the artefact exists and is checkable inside the
package), `partly_platform_scored` (this run supplies the material the platform
compares) or `platform_scored` (only the platform can score it). Every row is
`self_assessed: true`. A reviewer should read the `locator` and the evidence
counts, not the status word: the status word is the submission's own claim.

## Decision thresholds

Published in `decision_thresholds.thresholds` and applied by the rule table in
`decision_thresholds.rules`. The values are `novelty.DEFAULT_CRITERIA` and can
be overridden from `spec.json:criteria`; the `source` field says which was
used. The rule table is grouped as `novelty`, `feasibility_premise`,
`feasibility_verdict`, `screening` and `status`.

## Replay

```bash
python3 scripts/assess.py replay --input <case-dir> --work <work> \
        --output <out> [--expect <stored-result.json>]
```

Recomputes the assessment without writing anything and diffs it leaf-by-leaf
against the stored result (default `<out>/result.json`). Exit `0` identical,
exit `1` drifted, with the moved leaf path in `differences`.
