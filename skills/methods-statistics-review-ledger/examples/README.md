# 示例（作者自编合成示例，**不是组织方案例**）

本目录是 `methods-statistics-review-ledger` 的最小调用示例。**全部内容均为作者自编合成材料**：
示例里的论文段落、注册号、期刊名、病例、数字都不描述真实研究，也不代表任何官方案例、官方白板或官方成绩。
包内**不含**任何预先写好的正式案例答案。

三个示例刻意覆盖三种材料深度、三种设计剖面与三种判定结果，用来展示量表与复算引擎在两个方向上的判别力：

| 示例 | 材料深度 / 设计剖面 | 账本结果（示例） | 演示的公开规则 |
|---|---|---|---|
| `EX01` | 全文 / 队列研究（`declared`） | 39 行；通过 21 / 问题 16 / 待复核 1 / 不适用 1；coverage 0.9737；7 条复算冲突；`unsound`（S1 2） | 复算冲突绑定到具体检查点；设计不适用项移出分母；`pending_recheck` 不参与稿件判定；Agent 声明的 advisory 行 |
| `EX02` | **只有摘要** + 案例声明的统计输出文件未提供 | 30 行；通过 0 / 问题 0 / **待复核 11** / **未检查 17** / 不适用 2；coverage 0.0 → `insufficient_evidence`；`partial` | 摘要层级 3 只能待复核；材料未提供记未检查（≠作者未报告）；运行记 `partial` |
| `EX03` | 全文 / 随机对照试验（`declared`） | 30 行；通过 23 / 问题 7；coverage 1.0；**0 条复算冲突**；`unsound`（S1 1、S3 2） | 不制造假冲突；已满足的随机化/盲法不被挑刺；严重度与缺陷性质匹配 |

## 目录

| 路径 | 内容 |
|---|---|
| `<CASE>/input.json` | 案例输入契约：`case_id`、任务、`materials[]`、可选 `output_contract`、`synthetic_notice` |
| `<CASE>/materials/` | 合成材料（Markdown 全文 / 摘要） |
| `<CASE>/spec.json` | （仅 EX01）Agent 从材料读出并声明的数值主张与审查发现；由 `numeric_audit.py` 复算、`evidence_check.py` 复检 |
| `<CASE>/expected/review.json` | **golden 账本**：脚本在该示例上的**逐字节可复现**输出 |
| `<CASE>/illustrative/result-skill.json` | Skill 臂示意输出（含 `_illustrative_notice`，明示为示例；去掉了体积较大的 locator 索引） |
| `<CASE>/illustrative/result-baseline.json` | 对照臂示意输出（**同一输入**下"基础 Agent 式"交付的确定性复现，明示为示例） |

`illustrative/` 下两份都带 `_illustrative_notice` 字段。对照臂另外说明它按题面描述的常见失效模式生成：
定位粗糙（只写 "Methods/Results"）、严重度一律 critical/major、引文未经校验、且**其中至少一条引文
故意不在原文中**（`scripts/evidence_check.py` 会判为 `not_found`），也不做任何数值复算。

## 复跑

```bash
export PATH=/opt/homebrew/bin:$PATH
cd <package-root>

# golden 账本逐字节复现（EX01 带 --spec）
python3 -B scripts/review_ledger.py --case examples/example-case/EX01/input.json \
  --spec examples/example-case/EX01/spec.json \
  --out /tmp/a.json --result /tmp/r.json
diff /tmp/a.json examples/example-case/EX01/expected/review.json && echo BYTE-IDENTICAL

# 三例回读：Skill 臂的 verdict 由 result_check 独立复算
python3 -B scripts/result_check.py --result /tmp/r.json --ledger /tmp/a.json \
  --case examples/example-case/EX01/input.json

# 证明对照臂那句引文确实不在原文中
python3 -B scripts/evidence_check.py \
  --document examples/example-case/EX01/materials/paper-fulltext.md \
  --quote "本研究未注册、未预注册，分析计划未公开。" --locator "§研究设计"

# 单条数值复算（k/n 与百分比不一致）
python3 -B scripts/numeric_audit.py --text examples/example-case/EX01/materials/paper-fulltext.md
```

示例只说明**接口与形态**，不构成任何官方案例结果。
