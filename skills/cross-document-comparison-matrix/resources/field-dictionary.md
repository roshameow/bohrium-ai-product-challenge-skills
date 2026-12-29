# 共同字段字典（field-dictionary）

> 24 个共同字段分 7 组，落在**同一套**字段定义上，逐篇抽取、逐格对照。所有取值规则、identity 表、层级上限与推导规则都
> 与 `resources/comparison-policy.json` 一致（该文件是**单一常量源**）。

## 0. 使用方法

```bash
# 看某篇文档的段落编号与层级（定位约定先确认，再谈取值）
python3 scripts/evidence_check.py --document /input/paper-a.pdf --print-index

# 看某一格的取值来自哪里
python3 scripts/evidence_check.py --document /input/paper-a.pdf \
    --quote "<原文切片>" --paragraph P007
```

- `paragraph_id` 是**本文档内**的顺序编号（`P001`…），若文档自带 `<!-- para: ID -->` 标记则沿用其编号。
- `source_document_id` 来自 workorder 的 `documents[].source_document_id`；缺失时用文件名去扩展名。
- 单元格 id 形如 `cell:<field_id>@<source_document_id>`，因此**新增文档只追加自己的列**，
  既有单元格不变（追加规则 C4.5）。

## 1. 字段总表

| 组 | field_id | 中文 | 取值类型 | 可比性轴 | criticality | 必须随合并一致 | 层级上限 |
|---|---|---|---|---|---|---|---|
| 对象 | `object_class` | 研究对象类别 | 推导（identity 组合） | task | critical | 是 | 3 |
| 对象 | `pollutant_identity` | 目标污染物 | identity | pollutant | critical | 是 | 3 |
| 对象 | `sample_size` | 样本量 | number | budget | standard | 否 | 2 |
| 数据 | `dataset_id` | 数据集 | identity | material | critical | 是 | 3 |
| 数据 | `dataset_version` | 数据集版本 | identity | material | critical | 是 | 3 |
| 数据 | `medium` | 介质/水样 | identity | material | standard | 是 | 3 |
| 方法 | `method_family` | 方法族 | identity | task | critical | 是 | 3 |
| 方法 | `catalyst_identity` | 材料/催化剂 | identity | material | standard | 否 | 3 |
| 方法 | `comparator` | 对照设置 | text | material | standard | 否 | 3 |
| 方法 | `analysis_method` | 测定方法 | text | metric | standard | 否 | 3 |
| 条件 | `initial_concentration` | 初始浓度 | quantity | units | critical | 否 | 2 |
| 条件 | `catalyst_dosage` | 催化剂投加量 | quantity | units | critical | 否 | 2 |
| 条件 | `ph` | pH | number | units | standard | 否 | 2 |
| 条件 | `temperature` | 温度 | quantity | units | standard | 否 | 2 |
| 条件 | `light_source` | 光源/辐照 | text | material | standard | 否 | 3 |
| 条件 | `reaction_time` | 反应时间预算 | quantity | budget | critical | 是 | 2 |
| 指标 | `metric_name` | 指标名称 | identity | metric | critical | 是 | 3 |
| 指标 | `metric_definition` | 指标口径 | text（公开定义） | metric | critical | 是 | 3 |
| 指标 | `metric_value` | 指标取值 | number | metric | critical | 否 | 2 |
| 指标 | `metric_unit` | 指标单位 | unit | units | critical | 是 | 3 |
| 指标 | `metric_direction` | 指标方向 | identity | metric | standard | 否 | 3 |
| 结论 | `claim_direction` | 结论方向 | identity | metric | critical | 否 | 3 |
| 结论 | `claim_strength` | 结论强度 | identity | metric | standard | 否 | 3 |
| 局限 | `stated_limitation` | 局限性 | text | — | standard | 否 | 3 |

24 字段 / 7 组 / 6 轴。`criticality` 决定缺陷的严重度（见协议 §5）。

## 2. 取值规则（每格必须记录 `value_rule`）

| 模式 | `rule_id` 示例 | 说明 |
|---|---|---|
| `probe` | `metric_value#probe1` | 由 policy 中该字段的公开探针在**真实文本**上命中并展开为完整句子 |
| `derived` | `object_class#derived` | 由公开推导规则从同文档的其它格组合（见 §5） |
| `agent_read` | `spec` | 由 Agent 自己阅读材料后写入（`--spec`），**不覆盖**探针值，探针值保留在 `probe_alternative` |

`value_status ∈ {reported, derived, not_reported, unreadable, not_applicable}`，其中
`not_reported` 必带 `absence_check`（搜过的探针清单 + 命中数），使"没报告"可被复核。

## 3. 公开 identity 表（身份归一，A04）

| 表 | 规范 id |
|---|---|
| pollutant | `methylene_blue`、`rhodamine_b`、`methyl_orange`、`congo_red`、`phenol`、`tetracycline`、`cr6`、`other` |
| medium | `ds_lab`（实验室合成水样/去离子水）、`ds_real`（真实废水/尾水）、`other` |
| catalyst | `titania_ndoped`、`titania_p25`、`titania_generic`、`zinc_oxide`、`biox`、`iron_oxide`、`other` |
| method | `photocatalysis`、`adsorption`、`fenton`、`electrolysis`、`other` |
| metric | `quantum_yield`、`rate_constant`、`half_life`、`toc_removal`、`removal_efficiency` |

- 别名（中英）与 `deny_context` 都在 policy 的 `identity_tables` 中；**没有隐藏别名表**。
- `adsorption` 带 `deny_context`：出现在 `dark / equilibrium / before illumination` 语境的
  "adsorption" 是暗吸附平衡，不命名方法族（guard G6）。
- 归一到 `other` 是允许的**诚实结果**：原样保留 `normalised_from`，记 `advisory` 而不是猜。

## 4. 单位与换算（只走公开换算表，A17）

| family | 换算 |
|---|---|
| mass_per_volume | `g/L ↔ mg/L` 1000；`mg/L ↔ ppm` 1.0；`µg/L ↔ mg/L` 0.001 |
| time | `h ↔ min` 60 |
| temperature | `degC → K` +273.15 |
| ratio | `% → fraction` 0.01 |
| rate | `min-1 → h-1` 60 |
| power | `W → mW` 1000 |

表外换算一律**不做**：M02 记 `note`（候选），不判错。同一量印出两种单位时由 M01 校验
（`unit_pair_rel_tolerance=0.10`，并叠加印出位数的舍入容差）。

## 5. 公开推导规则

| 目标字段 | 来源字段 | 模板 | 条件 |
|---|---|---|---|
| `object_class` | `method_family` + `pollutant_identity` | `{method_family}_of_{pollutant_identity}` | 两者任一未报告则**不推导**，保留未报告 |

推导格必须带 `derivation {rule_id, template, inputs, evidence_refs}`，`evidence_refs` 指向来源格，
片段的 `quote_check` 沿用来源格的校验结论。

## 6. 指标口径（`metric_definition`）

`metric_definition` 记**公开的规范定义**（policy `identity_tables.metric[].definition_en`），
例如：

- `removal_efficiency`：(C0 − Ct)/C0 的百分比，**必须带反应时间**；吸光度脱色与 TOC 矿化是不同口径。
- `rate_constant`：由 ln(Ct/C0) 对 t 的斜率得到的表观一阶速率常数，单位 min-1。
- `toc_removal`：总有机碳去除率，衡量矿化而非脱色。
- `quantum_yield`：反应的污染物分子数 / 吸收的光子数。
- `half_life`：浓度降到一半所需时间。

不同口径**不得放进同一格比较**（axis `metric`，`must_match_for_pooling: true`）。

## 7. 时间预算（`reaction_time`）为什么重要

`reaction_time` 只取**明示的时间预算**（"reaction time budget was 60 min"、"after 60 min" 类表述）。
它是 budget/`material` 轴的决定性字段：60 min 与 90 min 的结果不能直接放进同一列
（M10，`budget_ratio_tolerance=0.25`）。指标取值自身的时间点另记在 `metric_value.metric_time_point`
（信息性，供人工核对），不参与合并判定。

## 8. 逐篇抽取顺序（推荐）

1. 先抽 `metric_name` / `metric_unit` / `metric_value`（"要点"决定后面看什么）；
2. 再抽 `pollutant_identity` / `dataset_version` / `medium`（身份与介质，随值记录）；
3. 再抽 `method_family` / `catalyst_identity` / `comparator` / `analysis_method`；
4. 再抽条件组（浓度、投加量、pH、温度、光源、时间预算）；
5. 最后抽 `claim_direction` / `claim_strength` / `stated_limitation`；
6. 每抽完一篇立刻跑一次 `comparison_ledger.py`（先落盘），再继续下一篇。

## 8.1 跨领域与别名边界（2026-12 补丁）

- **别名匹配带 ASCII 词边界**：长度 ≤ 5 的 ASCII 别名（`MB`、`MO`、`P25`、`ZnO`、`TiO2`、`Fe2O3`）不再匹配普通单词内部；`numbers` 里的 `mb`、`removal` 里的 `mo` 不会被当成亚甲基蓝/甲基橙。
- **污染去除指标探针带领域上下文守卫**：`comparison-policy.json` 的 `metric_scope_guard` 只在文档出现废水/污染物/光催化/吸附/电解等上下文时启用 `quantum_yield`、`rate_constant`、`half_life`、`toc_removal`、`removal_efficiency` 五个探针。天文闪烁体量子产率、光伏转换效率、膜法 CO₂ 去除率等不再被套上污染物去除定义，而是 `not_reported`（诚实弃权）。这些领域由 Agent 读原文后用 `--spec` 写入真实 `metric_name` / `metric_definition` / `metric_value` / `metric_unit`。
- **印出单位原样保留**：`metric_value` / `metric_unit` 记录句中印出的单位（`h-1`、`h`、`%`…），仅在未印出单位时回退到表的 `default_unit`；M03/M04 在比较前按公开换算表归一到 `min-1` / `min`。
- **未归一 `other` 不算通过**：可比性轴上两侧决定性身份都是 `other` 时记 `undetermined`，不把「未知 == 未知」当同一口径（同名异义指标不得因此被合并）。
- **同段重复取值也检**：M03 扫描每段内**所有**匹配，不只每段第一个；同一段里 `78.4%` 与 `81.0%` 的互斥重述会被检出。

## 9. 字段缺失时怎么办

| 情况 | 该格 | 运行 |
|---|---|---|
| 材料里确实没写 | `not_reported` + `absence_check` | 该字段不进比较结论，`uncertainties` 记录 |
| 只出现在摘要（测量量） | 封顶 `pending_recheck`（`reason_zh` 说明层级） | coverage 相应下降 |
| 整篇只有摘要 | 放宽到 tier 3 并在 `material_depth`/`uncertainties` 显式记录 | 问题行通常 `insufficient_evidence` |
| 扫描件/图表不可读 | `unreadable` | 该格弃权，绝不猜 |
| workorder 没声明该维度 | 照常抽取，但**不计入比较结论**（A10） | 检查点 `not_applicable` |
