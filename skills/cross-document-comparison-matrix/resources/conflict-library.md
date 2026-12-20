# 缺陷类型与冲突解释库（conflict-library）

> 用于把"比较结果哪里不可信"讲清楚，并让"结论冲突"变成可归因的差异，而不是一句"结论不一致"。
> 严重度由 `severity_matrix[finding_type][criticality]` 推导（协议 §5），本文件只给锚点与例子。

## 1. 八类跨文档缺陷（+ 三类弃权态）

| finding_type | critical 主体 | standard 主体 | 什么时候判 | 典型证据形态 |
|---|---|---|---|---|
| `wrong_cell_value` | S1 | S2 | 同一文档同一指标印出两个互斥取值；取值与原文复算不一致 | `92.4%`（结果节） vs `93.4%`（讨论节） |
| `misattribution` | S1 | S2 | 该格引用的片段属于**另一篇**被提供的文档 | D2 的格子里放的是 D1 的句子 |
| `unit_mismatch` | S1 | S2 | 同一量印出两种单位且不满足公开换算表 | `0.50 g/L (5000 mg/L)`（应为 500） |
| `metric_mismatch` | S1 | S2 | 不同估计量被放进同一列比较 | 量子产率 3.2% 与速率常数 0.0125 min-1 合并 |
| `unsupported_pooling` | S1 | S2 | 跨不可比条件合并；或印出的汇总值落在成员区间外 | 三篇不同染料/版本的 81.0 / 78.4 / 64.5 求均值；印出 84.6% |
| `direction_error` | S2 | S3 | 方向词与数值增减相反 | "reduced the removal efficiency from 78.4% to 82.1%" |
| `unattributed_conflict` | S2 | S3 | 判定为冲突/部分一致，但六个轴逐对比较找不到任何差异字段 | 判定 conflicting 且 `attributions` 为空 |
| `unsupported_synthesis` | S2 | S3 | 综合陈述没有 `derived_from` 或引用无法解析 | 自由漂浮的"三篇一致认为…" |
| `insufficient_evidence` | S2 | S3 | **作者未报告**该字段（不是做错了） | 摘要里没有数据集版本 |
| `missing_field` | S3 | S3 | 声明的字段组/维度未覆盖 | 对象/数据/方法/条件/指标/结论/局限 中某组全空 |
| `advisory` | S4 | S4 | 建议性改进 | 身份归一落到 `other`；同一字段出现两种取值规则 |
| `pending_recheck` | S2（若确认） | S3（若确认） | 片段未通过位置校验、层级不够、仅摘要 → **弃权** | quote 在文档里但不在被引段落 |
| `not_checked` | none | none | 材料被声明但未提供/不可解析 → **弃权** | 声明了 3 篇只给了 2 篇 |
| `not_applicable` | none | none | 未声明的维度或该文档不涉及 → 离开分母 | workorder 只声明 6 组，局限组不适用 |

## 2. 冲突归因词表（差异来自哪里）

| attribution | 对应字段 | 判定为"差异来自这里"的证据 |
|---|---|---|
| `sample` 样本 | `sample_size`、`pollutant_identity` | 样本量或目标污染物不同（含不同染料） |
| `method` 方法 | `method_family`、`catalyst_identity`、`comparator`、`analysis_method` | 方法族/材料/对照/测定方法不同 |
| `condition` 条件 | 浓度、投加量、pH、温度、光源、时间预算 | 任一实验条件不同（含反应时间预算不同） |
| `metric` 评价指标 | `metric_name`、`metric_definition`、`metric_unit`、`metric_direction` | 指标口径/单位/方向不同 |
| `data` 数据来源 | `dataset_id`、`dataset_version`、`medium` | 数据集版本或介质不同 |
| `unattributed` 无法归因 | — | 逐对比较后没有任何差异字段（**显式记录，不猜**） |

**规则**：判定为 `conflicting` / `partially_consistent` 时，`attributions` 必须非空；找不到差异字段时
必须显式写 `unattributed`（`unattributed_conflict` 只在 critical 主体上记 S2）。归因项都带
`{axis, field_id, values, against}`，第二位复核者按字段回原文即可复现。

## 3. 四类常见"看起来冲突、其实不算"的情形（按 guard 处理）

| 情形 | 正确处理 | guard |
|---|---|---|
| 一篇用 `%`、一篇用 fraction | 单位可换算 → 不算指标错配；只查换算一致性 | G3 |
| A 说"升高"、B 说"降低"，但两者的曝光时间预算是 60 vs 90 min | 先判 `budget` 轴不可比 → 该问题 `insufficient_evidence`，不是 `conflicting` | A02 |
| 同一篇 Discussion 里"更强/更高"是对**别的研究**的比较 | 只把作者自己的数据用于一致性；外部文献记 `pending_recheck` | G4 |
| 一篇的结论句提到另一篇的染料名 | 污染物 identity 按**指标取值所在段落**归一 | 字段字典 §7 |

## 4. 典型冲突场景与建议写法

**场景 1：可比子集内的真实差异。**
三篇同为亚甲基蓝 + DS-LAB-v1 + 60 min，去除率 92.4 / 88.1 / 78.4%。判定
`partially_consistent`（极差比 0.152 ≤ 0.25 → 也可能 `consistent`，以公开阈值为准），归因写
`method`（催化剂不同）与 `condition`（投加量不同），并给出三者取值。**不要**把它们写成一个均值。

**场景 2：不同染料的合并请求。**
D1/D2 为亚甲基蓝、D3 为罗丹明 B，且 D3 介质版本不同。
→ `T1` 决定 `subset_only`，`pooled_document_ids=[D1,D2]`，`excluded=[D3]`，
`blocking` 记 `pollutant`（`rhodamine_b` vs `methylene_blue`）与 `material`（`DS-REAL-v2` vs `DS-LAB-v1`）；
D3 仍完整保留在矩阵与问题行的 `retained_noncomparable_document_ids` 中。

**场景 3：指标口径不同却都叫"效率"。**
一篇是吸光度脱色率、一篇是 TOC 矿化率。
→ `metric_name` 不同（`removal_efficiency` vs `toc_removal`）→ `must_not_pool`，
并写明两者定义（`metric_definition`）与各自 locator。

**场景 4：无法归因的不一致。**
两篇六个轴逐对一致，数值却差 20 个百分点且都没给不确定度。
→ 判定 `partially_consistent` 或 `conflicting`，`attribution_ids=["unattributed"]`，
`uncertainties` 记"材料内找不到可归因差异，需要作者补充信息"，**不猜原因**。

## 5. 效率上的诚实收益（为什么这套记录能减少返工）

| 环节 | 基础做法 | 本 Skill | 可复算指标 |
|---|---|---|---|
| 逐格核对 | 靠记忆/重新翻 PDF | 每格带 `source_document_id` + `paragraph_id` + 原文切片，第三方可复检 | `quote_verification.verified` 比例 |
| 合并判断 | 靠感觉"能不能平均" | 六轴逐对判定 + 显式合并决定 + 阻断轴 | `pooling[].decision` / `blocking_axes` |
| 冲突解释 | 一句"结论不一致" | 归因到样本/方法/条件/指标/数据来源 | `agreement[].attributions` |
| 复算 | 手工重算 | M01–M12 确定性复算，含舍入容差 | `numeric_audit.summary` |
| 返工 | 全表重做 | 单元格 id 为 `cell:<field>@<doc>`，只追加新列 | `tests` 中的追加规则检查 |

## 6. 不要做的事

- 不要因为"跨文献比较通常都要平均"就把不同染料/不同数据集版本的数字合并（A09）。
- 不要把"作者没报告"写成"作者做错了"（G1、三态语义）。
- 不要在找不到差异字段时编一个原因（`unattributed` 是合法且被计分的诚实输出）。
- 不要为了让表好看而删掉不可比/未报告条件（A08）。
- 不要在脚本里加"能拒绝合法输入"的闸门；弃权是**输出**，不是拒绝服务。
