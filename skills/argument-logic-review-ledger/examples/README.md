# 示例（author-authored synthetic examples）

**重要声明**：这里的三个案例是**作者自编的合成示例**，用于说明接口与完整流程。
它们不是组织方的固定案例，是作者自编示例；它们不是官方白板，也不是官方答案，不是组织方的固定案例结果，也不冒充任何正式案例结果。
每个案例目录下的 `illustrative/` 输出都带 `_illustrative_notice` 字段，明确标注为示意值。

| 案例 | 材料形态 | 体裁 | 演示什么 | 期望观察 |
|---|---|---|---|---|
| `EX01` | 全文（约 1.6k 字符） | empirical_quantitative | 完整审查：10+ 条确定性冲突、跨章节数字不一致、普适量词越界、引用缺条目、图表引用缺失、结论层升级 | coverage 1.0，判定 `unsound`，S1 ≥ 3 |
| `EX02` | 仅摘要 + 一份**声明但未提供**的全文 | preprint_protocol | 材料不足时的诚实弃权与 `partial` | `not_checked` ≥ 10、无 S1、判定 `insufficient_evidence` |
| `EX03` | 全文（约 1.3k 字符） | theoretical_conceptual | 体裁条件适用性（统计类检查点不适用）+ 循环论证 + 普适量词 | `Z2.3/Z3.7/Z4.3/Z4.5` 记 `not_applicable`，循环论证记 error |

每个案例目录：

```
input.json                    案例输入（含 materials 路径与 output_contract）
materials/                    合成材料（纯作者自编文本，UTF-8）
expected/review.json          该示例的**golden 账本**（由 submitted 版本实际跑出）
expected/review.md            同上的人类可读审查单
illustrative/result-skill.json      加载本 Skill 的输出（示意）
illustrative/result-baseline.json   同输入下"基础 Agent 风格"的输出（示意，无片段校验）
```

复跑：

```bash
python3 scripts/argument_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/ex01/review.json --markdown /tmp/ex01/review.md --result /tmp/ex01/result.json
python3 scripts/result_check.py --result /tmp/ex01/result.json --ledger /tmp/ex01/review.json \
  --case examples/example-case/EX01/input.json
python3 scripts/ab_harness.py \
  --a examples/example-case/EX01/illustrative/result-baseline.json \
  --b examples/example-case/EX01/illustrative/result-skill.json
```

`expected/review.json` 是**作者自编示例的期望账本**，用来验证"同一输入重复运行逐字节一致"和
"规则改动是否改变示例行为"；它不是官方评分依据。真实案例由平台提供。
