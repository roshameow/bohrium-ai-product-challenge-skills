---
name: cross-document-comparison-matrix
description: >-
  Turn several papers about one research question into a reviewable comparison
  ledger: one common-field matrix (24 fields across 7 groups) in which every cell
  carries its value, unit, dataset, metric definition, a verbatim slice and an exact
  source_document_id + paragraph_id that a third party can re-locate, then a two-level
  comparability check on the six axes the organizer declares (task / metric / units /
  material / pollutant / budget) BEFORE any number is put in a shared cell, an explicit
  pooling verdict per target (poolable / subset_only / must_not_pool / not_attempted,
  so unlike datasets or dyes are never pooled), agreement/conflict classification with
  the difference attributed to sample / method / condition / metric / data source, twelve
  deterministic recomputations (unit pairs, duplicate printed values, k = ln2/t_half,
  direction sign, pooled-value range, identity/version/metric-family/budget requirements,
  synthesis derivability), and a severity derived from a published matrix rather than
  assigned freely.
  Use for 多文献对比与综合、多篇论文对照表、共同字段抽取、方法与条件对齐、跨文献可比性判定、
  结论一致性与冲突解释、跨文档证据卡片、主题整合报告、能否合并/meta 合并可行性、
  multi-document comparison, cross-paper comparison matrix, common-field extraction,
  method and condition alignment, comparability and pooling decisions, conclusion
  conflict attribution, evidence cards, literature synthesis, whenever a case supplies
  several documents for one question and the values must be traceable, comparable and
  honestly bounded.
---

# Cross-document comparison matrix（多文献对比与综合）

把同一研究问题下的多篇论文落到**同一套字段定义**上，交付一张可逐格对照的比较矩阵；在把任何数字
放进同一格之前，先检验**六个可比性轴**；结论一致或冲突时，指出差异来自样本、方法、条件、指标还是
数据来源；每个取值和每条差异结论都能回到原文的具体位置。

三件事决定这张表有没有用，本 Skill 正好回答这三件事：

1. **对得齐**：不同论文的字段落到同一套定义（identity + 单位 + 指标口径 + 条件），逐格对照才有意义；
2. **填得准**：每格取值来自它标注的那篇论文，单位/数据集/指标口径随值记录，切片可被独立复检；
3. **查得回**：每格带 `source_document_id` + `paragraph_id` + 原文切片，合并决定与差异归因都可由矩阵复算。

中间那两条是**说得清**：一致或冲突都要落到一个被指名的差异轴上。

## Measurement conditions

Bind values to the conditions in their own source clause. Distinguish sub-zero from positive temperatures; compare Celsius and Kelvin only through the declared offset. Preserve measurable differences in pH. A real change in conditions is not a within-condition contradiction. If one statement describes multiple experiments, split the evidence before grouping values.

## Recompute the denominator before reporting a composite

Use distinct document IDs. Reconcile measurement time, medium, denominator and units before comparing values. Report original and normalized numbers alongside one another. Do not silently average a subset when any included value lacks a conversion to the requested unit. Return to the source if units or conditions remain ambiguous; do not infer them from a typical numerical range.

## 用途与适用对象（what this Skill does / does not do）

**触发（trigger）**：多文档比较任务；给出**同一研究问题**下的多篇材料（论文节选/全文/摘要）并要求做对照表、
方法矩阵、可比性判断、结论冲突解释、跨文档证据整合或主题综合时加载本 Skill。

**Does**：清点材料 → 用 24 个共同字段 × N 篇文档建立矩阵 → 身份/单位归一（level 1）→
六轴逐对可比性检验 → 每个目标给出显式合并决定 → 每个比较问题给出一致性等级并把差异归因 →
跑 12 类确定性复算 → 由公开严重度矩阵推导严重度 → 由覆盖度与严重度得出比较判定 →
按案例 `output_contract` 输出 `result.json`，并把未报告/不可比/待复核**全部保留**。

**明确不处理（does not）**：不做文献检索（走检索类 Skill）、不做全文翻译、不做单篇论文的统计审查
（走方法学审查类 Skill）、不代替元分析做效应量合成与异质性检验（本 Skill 只判**可否合并**以及
**在哪个子集内合并**，不做加权估计）、不判断科学结论是否为真。**只比较被提供材料里的取值。**

**相对已有方案的边界**：基础 Agent 的典型产物是"三篇都研究了亚甲基蓝，去除率分别是 92.4%、88.1%、
76.5%，总体较高"这类把不同估计量放进同一句的综述；参考文献管理器的表格没有可比性判定；元分析
工具（RevMan/R 包）假定**你已经决定能合并**，不解决"到底该不该合并"。本 Skill 补的正是中间那一层：
**逐格可定位的取值 + 公开的可比性判定 + 显式的合并决定 + 可归因的差异**，以及在材料不足时**被计分的弃权**。

`/input/comparison-workorder.json`、`/input/case.json`、`task.md` 及其指名的**每个真实文件**是唯一
事实依据。**实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

## 输入与输出契约（Runtime contract）

读 `/input/case.json`、`/input/comparison-workorder.json`、`task.md` 以及 workorder 指名的每篇材料
（若存在 `environment/resources.yaml` 也读）。**读真实文件，不要按文件名或标签猜内容。**

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/comparison-workorder.json`, `task.md` |
| Work artefacts | `/app/work/`（`comparison.json`、`comparison.md`、`agent-cells.json`、`readback.json`） |
| Final deliverable | `/app/output/result.json`（保留准确的 `case_id` 与题目 `output_contract` 的每个字段/名字/类型） |
| Mounted Skill | `/skills/weekly-skill/` |
| Dependencies | Python 3.9+ **标准库即可**（不用 NumPy/pandas；PDF 走宿主 `pdftotext`，无文本层则记 `requires_ocr`） |
| Determinism | 同一输入重复运行产出**逐字节一致**的 `comparison.json` 与 `result.json` |

workorder 的字段（可能出现的键）：`case_id`、`task`、`research_question`、`documents[]`
（`source_document_id`/`path`/`role`/`label`）、`comparison_dimensions[]`、`comparison_questions[]`
（`question_id`/`question`/`subject_field_ids`/`direction_reference`）、`synthesis_targets[]`
（`target_id`/`question`/`quantity`/`member_field_id`/`member_document_ids`）、`output_contract.required[]`。
`documents` 缺失时按 `materials`/`corpus` 或 `materials/` 目录回退，并在结果里注明来源。

### 先保存诚实的中期结果（artifact first）

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/comparison_ledger.py \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --out /app/work/comparison.json --markdown /app/work/comparison.md \
  --result /app/output/result.json

# 把你从材料里读出、探针没覆盖的格子（以及你自己写的综合陈述）声明出来，再跑一遍
python3 /skills/weekly-skill/scripts/comparison_ledger.py \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --spec /app/work/agent-cells.json \
  --out /app/work/comparison.json --markdown /app/work/comparison.md \
  --result /app/output/result.json

# 回读：按公开规则核对结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/comparison.json \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --report /app/work/readback.json
```

`--spec` 的 `agent_read` 格子**不会静默覆盖**探针取值：探针值保留在 `probe_alternative`。
文件不可读、契约字段无法映射、材料缺失 → 运行记 `partial`；**科学证据缺失只让某一行弃权，
不让整次运行失败**。脚本**恒 exit 0**（只有 advisory 层，没有任何拒答开关）。

## 64 次模型请求 / 900 秒 / 单次回复 16384 tokens 下的优先级

1. **先落盘**：在展开逐篇阅读之前，先把带准确 `case_id` 与契约字段的 `/app/output/result.json` 写出来。
2. **清点**：每篇材料记 path、角色、字节、SHA-256、抽取质量（native / ocr / ocr_uncertain /
   metadata_only / requires_ocr / missing）、`paragraph_id_style`（auto / explicit）。绝不用文件名代替内容。
3. **建矩阵**：24 字段 × N 篇文档；每格给取值 / 取值状态 / 取值规则 / 定位 / 原文切片。
4. **身份与单位归一（level 1）**：污染物、介质、材料、方法、数据集、单位先落到公开规范 id。
   **level 1 未对齐不得进入 level 2 的定量比较**（规则 A02）。
5. **六轴可比性**：逐对检验 `task / metric / units / material / pollutant / budget`，每条判定带
   `attributed basis {axis, field_id, rule, values, limit}`。
6. **合并决定**：对每个 `synthesis_target` 给出 `poolable / subset_only / must_not_pool / not_attempted`
   与阻断轴；被排除成员**保留**在矩阵与 `retained_noncomparable` 中。
7. **一致性 + 归因**：每个比较问题给出 `consistent / partially_consistent / conflicting /
   insufficient_evidence`，并把差异归因到 `sample / method / condition / metric / data`
   （找不到就显式 `unattributed`）。
8. **补声明**：Agent 读出的非常规表述写进 `--spec`（每格必须带真实 `paragraph_id` + 原文切片，
   切片会被复检；严重度仍由矩阵推导，不允许自带）。
9. **回读**：`result_check.py` → 只按真实证据修补 → 说明仍未完成的部分。

固定顺序：`comparison_ledger.py` → 人工过一遍 → `result_check.py` → 按契约适配 →
`result_check.py` 再跑一次 → 有第二份复核时用 `comparison_workbench.py`。

## 工作流（七步）

1. **Scope**：从 workorder 读出研究问题、材料清单、声明维度、比较问题与合并目标、明确排除项。
2. **Inventory**：材料登记表（路径、角色、字节、sha256、抽取质量、段落 id 风格）。绝不改动原件。
3. **Matrix**：24 字段逐篇填充，每格 `value_status ∈ {reported, derived, not_reported, unreadable,
   not_applicable}` 与 `value_rule ∈ {probe, derived, agent_read}`。
4. **Level-1 alignment**：identity 归一（5 张公开表）+ 单位归一（公开换算表）+ 指标口径 + 时间预算。
5. **Level-2 comparability**：六轴逐对判定；`comparable / not_comparable / undetermined` 逐轴发布。
6. **Pooling + agreement + attribution**：显式合并决定 + 一致性等级 + 差异归因。
7. **Recompute → severity → grade → status**：M01–M12 → `severity = severity_matrix[finding_type][criticality]`
   → 覆盖度 → `comparison_verdict` → 结果状态（通过/问题/待复核/未检查/不适用）。

## 判断与状态（judgement → status）

**弃权是评分输出，不是拒答。**

| judgement | status | 中文 | 何时判 |
|---|---|---|---|
| `checked_pass` | `passed` | 通过 | 证据在材料中报告、层级达标、切片通过位置校验 |
| `wrong_cell_value` | `problems` | 问题 | 取值与原文不符（复算不一致、同一文档同一指标两个取值互斥） |
| `misattribution` | `problems` | 问题 | 该格取值来自**另一篇**被提供的文档 |
| `unit_mismatch` | `problems` | 问题 | 同一量两种单位不满足公开换算表 |
| `metric_mismatch` | `problems` | 问题 | 不同估计量放进同一格比较 |
| `unsupported_pooling` | `problems` | 问题 | 跨不可比条件合并，或汇总值落在成员区间外 |
| `direction_error` | `problems` | 问题 | 方向词与数值增减相反 |
| `unattributed_conflict` | `problems` | 问题 | 判定不一致却找不到任何差异字段 |
| `unsupported_synthesis` | `problems` | 问题 | 综合陈述无法由矩阵推导 |
| `missing_field` | `problems` | 问题 | 声明的字段组/维度未覆盖 |
| `insufficient_evidence` | `problems` | 问题 | **作者未报告**（≠ 作者做错了） |
| `advisory` | `problems` | 问题 | 建议性改进 |
| `pending_recheck` | `pending_recheck` | 待复核 | 证据不足（层级不够/位置未通过校验/仅摘要）→ **弃权** |
| `not_checked` | `not_checked` | 未检查 | 材料被声明但未提供或无法解析 → **弃权** |
| `not_applicable` | `not_applicable` | 不适用 | 未声明的维度或该文档不涉及 → **离开分母** |

**关键区分（题面核心要求）**：`insufficient_evidence` = "作者没报告"；`not_checked` = "材料没给我们"；
`misattribution` / `wrong_cell_value` = "有证据表明取错了/填错了"。三者不可混。

## 六个可比性轴与合并规则（公开、唯一）

| 轴 | 决定性字段（`must_match_for_pooling`） | 规则 | 不满足 |
|---|---|---|---|
| `task` | `object_class`、`method_family` | identity | `not_comparable` |
| `metric` | `metric_name`、`metric_definition` | identity | `not_comparable` |
| `units` | `metric_unit` | converted_unit（只走公开换算表） | 无公开换算 → `not_comparable` |
| `material` | `dataset_id`、`dataset_version`、`medium` | identity | `not_comparable` |
| `pollutant` | `pollutant_identity` | identity | `not_comparable` |
| `budget` | `reaction_time` | numeric_tolerance | 比值 > `1 + budget_ratio_tolerance(=0.25)` → `not_comparable` |

决定性字段缺失 → 该轴 `undetermined`（**不当作通过**）。非决定性字段只作为差异解释候选记录。

```
全部成员六轴一致                              → poolable
存在规模 ≥ min_members_for_pooling(=2) 的可比子集 → subset_only（列出子集与排除原因）
否则                                        → must_not_pool（列出阻断轴）
报告取值成员不足 2                            → not_attempted
```

**不同数据集版本、不同污染物 identity、不同指标族一律不得合并。** 被排除成员保留（A08）。
公开阈值：`min_members_for_pooling=2`、`budget_ratio_tolerance=0.25`、`unit_pair_rel_tolerance=0.10`、
`numeric_rel_tolerance=0.02`、`pct_tolerance_pp=0.55`、`rate_rel_tolerance=0.05`、
`pooled_range_tolerance=0.0`、`consistent_rel_spread=0.25`、`partially_consistent_rel_spread=0.60`、
`min_members_for_agreement=2`、`dimension_coverage_floor=0.50`、`overall_coverage_min=0.50`、
`sample_recheck_cells=3`。全部只在 `resources/comparison-policy.json` 声明一次
（`single_source_of_constants: true`）。

## 指标与身份归一（指标口径随值记录）

1. **主指标** = 摘要中最先出现且带取值的指标（无自有摘要时取全文最先出现者）；其余带取值指标保留在
   `extra_metrics`。**证据位置**取该指标**同一取值**的最高层级出现处（正文优先于摘要）。
2. **身份归一**：出现在该指标取值所在段落的别名优先 → 否则按出现段落数 → 同分按公开 identity 表顺序。
3. **数据集**：与取值同段的版本优先；否则文档中最早出现的版本号，全部版本号记 `dataset_versions_seen`。
4. **推导字段**：`object_class = {method_family}_of_{pollutant_identity}`（两者任一未报告则不推导）。

## 证据锚定与层级（tier 来自文本**实际所在的位置**）

| Tier | 内容 | met |
|---|---|---|
| 1 | 全文表格/图/附录中的数据 | 是 |
| 2 | 全文正文句子 | 是 |
| 3 | 摘要 | 描述性字段可以（`met_tier_max=3`）；**测量量不可以**（`met_tier_max=2`） |
| 4 | 题录/元数据/工作单自述 | 否 |
| 5 | 仅有文件名或指向补充材料 | 否 |

片段校验（NFKC + casefold + 去空白；`quote_min_chars=24`）：`verified` / `misplaced`（在文档里但不在
被引段落 → 该格封顶 `pending_recheck`）/ `misattributed`（在**另一篇**文档里 → `misattribution`，
这是"填得准"的机器检查）/ `not_found`（→ 封顶 `pending_recheck`）/ `unverifiable`（不可读或过短）。
**唯一放宽**：整篇没有 tier ≤ 2 的正文时，测量量上限放宽到 3，并在 `material_depth` 与
`uncertainties` 中显式记录。

## 确定性复算（把格子里的数字真的算一遍）

| ID | 检查 | 绑定检查点 | 限值 |
|---|---|---|---|
| M01 | 同一量两种单位（`0.50 g/L (5000 mg/L)`）满足公开换算 | C1.5 | `unit_pair_rel_tolerance` |
| M02 | 每个单位能按公开别名表落到规范单位 | C1.5 | `numeric_rel_tolerance` |
| M03 | 同一文档同一指标两个印出的取值必须一致 | C2.5 | `pct_tolerance_pp` / `rate_rel_tolerance` |
| M04 | 一阶动力学 `k = ln2 / t_half` | C2.5 | `rate_rel_tolerance` |
| M05 | 方向词与数值增减同号 | C3.1 | `direction_sign_tolerance` |
| M06 | 印出的汇总值必须落在成员取值区间内 | C4.6 | `pooled_range_tolerance` |
| M07 | 合并要求数据集 id + 版本相同 | C1.6 | `numeric_rel_tolerance` |
| M08 | 合并要求污染物 identity 相同（不同染料不得合并） | C1.4 | `numeric_rel_tolerance` |
| M09 | 合并要求指标名称与单位族相同 | C3.2 | `numeric_rel_tolerance` |
| M10 | 反应时间预算比在容差内 | C4.6 | `budget_ratio_tolerance` |
| M11 | 子集规模与两两可比性 | C4.6 | `min_members_for_pooling` |
| M12 | 每条综合陈述的 `derived_from` 可解析 | C4.3 | `min_members_for_agreement` |

- **只有能解析的数字才判 `conflict`**；解析失败一律 `unverifiable` 并弃权（A07）。
- **舍入容差**：比对容差取 ±（印出位数的一半）与相对容差的较大者，避免把正确舍入判成冲突。
- 每条都带 `observed` / `recomputed` / `limit_key` / `limit` / `locator` / `context_zh`。
- 单位换算只走公开表；表外换算一律不做，只记 `unit_mismatch` 候选（A17）。

## 严重度矩阵（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`
取自该行主体（单元格取字段、检查点取检查点、合并声明取 critical）。

| finding_type | critical 主体 | standard 主体 |
|---|---|---|
| `wrong_cell_value` / `misattribution` / `unit_mismatch` / `metric_mismatch` / `unsupported_pooling` | **S1 致命** | **S2 重大** |
| `direction_error` / `unattributed_conflict` / `unsupported_synthesis` / `insufficient_evidence` | **S2 重大** | **S3 一般** |
| `missing_field` | **S3 一般** | **S3 一般** |
| `advisory` | **S4 建议** | **S4 建议** |
| `pending_recheck` | S2（若确认） | S3（若确认） |
| `checked_pass` / `not_applicable` / `not_checked` | none | none |

权重 S1=8 / S2=4 / S3=2 / S4=1；`finding_index = Σ weight`。`pending_recheck` 保留"若确认后"的等级并标
`severity_confirmed=false`，**不参与**判定。**"比较出多少问题"不是质量指标。**

## 分级（两个问题分开问，绝不混）

**A `comparison_completeness`（本次比较有多完备）**：
`coverage = 可判定行 /（可判定 + 待复核 + 未检查）`；`not_applicable` 离开分母；
某维度 coverage < `dimension_coverage_floor(0.50)` → 该维度 `insufficient_evidence`；
总体 < `overall_coverage_min(0.50)` → `grade = insufficient_evidence`。

**B `comparison_verdict`（比较结果有多可靠）**：

| 条件 | verdict |
|---|---|
| coverage < 0.50 | `insufficient_evidence` |
| 存在已确认 S1 | `not_reliable` |
| 存在已确认 S2 | `needs_revision` |
| 只有 S3/S4 | `minor_gaps` |
| 无 finding | `clean` |

## Output contract（`result.json`）

`comparison_ledger.py --result <path>` 先产出实质账本，再映射到案例自己的 `output_contract`：

- 外层字段：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`（外加
  `contract_conformance`、`notes`、`limits`）；
- `result.comparison_matrix` = **逐格对照表**（`rows`：每格带 `source_document_id`、`paragraph_id`、
  原文切片、`value_status`、`value_rule`、校验结果；`by_document`、`field_groups`）——题面输出表第 1 行；
- `result.comparability` = **六轴可比性**（逐对判定 + `attributed basis`）；
- `result.pooling` = **合并决定**（`poolable` / `subset_only` / `must_not_pool` / `not_attempted` + 阻断轴 + 排除原因）；
- `result.agreement` = **一致性与归因**（每问题一个等级 + 归因字段 + `retained_noncomparable_document_ids`）；
- `result.synthesis` = **综合陈述**（每条带 `derived_from`，没有自由漂浮结论）；
- `result.field_coverage` = 七组字段 × 每篇文档的报告值覆盖；
- `result.evidence_and_boundaries` = **依据与边界**（`boundary_kinds`、`not_reported` 与 `absence_check`、
  `unreadable`、`pending_recheck`、`retained_noncomparable`、`quote_verification`、`material_notes`）——第 2 行；
- `result.run_status` = **结果状态**（`passed` / `problems` / `pending_recheck` / `not_checked` /
  `not_applicable`）——第 3 行；
- `status ∈ success / partial / unable_to_determine / failed`。`partial` **只**用于运行性问题
  （材料缺失/不可读、契约字段无法映射）；判定上的不确定留在 `uncertainties`，不因此降级整次运行；
- 必需字段无法映射 → 在 `contract_conformance.missing` 显式列出并升级为 `partial`，
  **绝不为了填字段而编造科学内容**；未检查/待复核项照常列出并各自带 `reason_zh`；部分结果必须说明限制。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| 全部材料的文本都不可读 | `unable_to_determine`，给出诚实的空账本，**不写"这些论文没有问题"** |
| 材料被声明但未提供 | 记 `not_checked` + `RUN-MATERIALS` 行，运行 `partial`；绝不推断其内容 |
| 只有摘要（无全文） | 描述性字段可采；测量量放宽到 tier 3 并显式记录；问题行通常 `insufficient_evidence` |
| 只有题录/元数据 | 相关格 `pending_recheck`/`not_checked`；维度 `insufficient_evidence` |
| 无文本层 PDF | 用宿主 OCR 按页处理，记 `requires_ocr`，保留页边界，标明抽取质量 |
| 图表不可解析 | 记 `unreadable`（材料不可解析），**不是** `insufficient_evidence`（作者未报告） |
| 非 UTF-8 或部分乱码 | 用 replacement 读取，标 `ocr_uncertain`，保留原片段 |
| 论文主题不相关 | 该文档各格 `not_reported`，并在 `uncertainties` 说明；不强行比较 |
| 同一论文多版本 | 版本号随值记录（`dataset_versions_seen`），不同版本不得合并 |
| 数字无法解析 | 该复算 `unverifiable` 并弃权，**绝不算作 conflict** |
| 片段不存在于原文 | `not_found` → 该格封顶 `pending_recheck`（A05） |
| 片段真实但不在被引位置 | `misplaced` → 该格封顶 `pending_recheck`（A05） |
| 片段属于另一篇文档 | `misattributed` → `misattribution`（严重度由矩阵推导） |
| 同一格有两个来源 | 保留 `probe_alternative` 并列，绝不静默覆盖 |
| 结论互相矛盾且无法归因 | 记 `conflicting` + `attribution_ids=["unattributed"]` + `uncertainties`，不猜原因 |
| 输出契约自定义/未知 | 保留实质账本，映射已知字段，其余进 `contract_conformance.missing` |
| 重复运行 | 同一输入产出逐字节一致的 `comparison.json` 与 `result.json` |

## 限制与自查（Limits and self-check）

- 脚本是**顾问层**：任何入口都 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值。
  `readback` 只有 `clean` / `review` 两种，`review` 是复查提示。
- 探针是关键字/正则法且限中英文：**非常规措辞会让该格弃权**，弃权就是诚实输出，可见于
  `value_status`、`coverage` 与待复核队列，而不是被猜出的判断。Agent 读到的非常规表述走 `--spec` 补声明。
- 复算只吃**能解析**的数字，并对印出位数做舍入容差传播；M04 假定表观一阶动力学。
- 本 Skill 判**可否合并**与**在哪个子集内合并**，不做加权估计、不做异质性检验、不判断科学结论真伪。
- 身份表与单位表是**公开且有限**的；落到 `other` 是允许的诚实结果（记 `advisory`）。
- 确定性：同一输入重复运行逐字节一致（见 `scripts/self_test.py`、`scripts/resource_guard.py`）。
- 包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；无符号链接；
  无 `.jsonl` / `.ndjson` / `.sha256` 资源。
- 平台预算（公开常量，写在 `comparison-policy.json` thresholds 里）：每案例最多
  `budget_max_model_requests_per_case = 64` 次模型请求、`budget_max_case_seconds = 900` 秒、
  `budget_max_response_tokens = 16384` tokens（含推理）。本包脚本自身总计 < 1 秒。
- 本 Skill 从不编造基准分数，也不补造缺失的科学数据。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **两级对齐（level 1 → level 2）**：身份/单位/指标口径先归一，未对齐不进入定量比较；六轴逐对判定，
   每条判定带 `{axis, field_id, rule, values, limit}`，第二位复核者可逐字段复现。
2. **显式合并决定 + 不可比项保留**：`poolable / subset_only / must_not_pool / not_attempted` 与被排除原因
   全部公开发布；不同数据集版本、不同污染物 identity、不同指标族**永不合并**（题面原话：不合并不同数据集或染料）。
3. **`misattributed` 证据语义**：片段若属于**另一篇**被提供的文档，机器直接判定该格取值来自错误的论文——
   基础 Agent 的表格无法自查这一点。
4. **推理式严重度**：`severity = severity_matrix[finding_type][criticality]`，9 类缺陷 × 2 档 criticality 全公开；
   取代"一律重大缺陷"与"把硬伤写成建议"。
5. **12 类确定性复算**：单位对、重复印值、`k = ln2/t_half`、方向符号、汇总值区间、数据集/污染物/指标族/
   预算要求、子集成员、综合陈述可推导性；含舍入容差传播，解析失败一律弃权。
6. **可推导的综合陈述**：每条综合句都带 `derived_from`，引用必须解析到矩阵对象；无法解析记
   `unsupported_synthesis` 而不是删掉——"结论脱离出处"变成可见缺陷。

## Resources

- `resources/comparison-policy.json` — **单一常量源**（`single_source_of_constants: true`，SHA-256 记在每份账本里）：
  7 字段组 / 24 共同字段（含层级上限与 `scope`）/ 6 可比性轴 / 4 维度与 4 个关注问题 / 24 条核心检查点 /
  12 类确定性复算 / 5 张 identity 表 / 9 类缺陷与 S1–S4 严重度矩阵 / 5 档证据层级 /
  8 个 stability verdict / 6 类归因 / 18 条规则 A01–A18 / 7 条误判防护 / 全部阈值。
- `resources/comparison-protocol.md` — 判据协议：流程、轴表、合并规则、三态语义、复算算法与容差推导、
  误判对照表、第二复核者流程、EX01 走查与自查清单。
- `resources/field-dictionary.md` — 字段字典：24 字段的定义、取值规则、identity 表、单位表、推导规则、缺失处理。
- `resources/conflict-library.md` — 冲突解释库：缺陷类型锚点、归因词表、四类"看似冲突其实不算"、典型场景写法。
- `scripts/comparison_ledger.py` — 构建矩阵 + 可比性 + 合并 + 一致性 + 综合，并映射契约形态的 `result.json`（advisory）。
- `scripts/evidence_check.py` — 段落索引与片段复检（`verified`/`misplaced`/`misattributed`/`not_found`/`unverifiable`）。
- `scripts/numeric_compare.py` — 确定性复算 M01–M06、M12。
- `scripts/comparability_audit.py` — 六轴归一与判定、合并决定、M07–M11。
- `scripts/conflict_audit.py` — 方向归一、一致性等级、冲突归因、综合陈述生成。
- `scripts/severity_grade.py` — 公开严重度推导与聚合规则的可执行版本。
- `scripts/result_check.py` — 按公开规则回读结果。
- `scripts/comparison_workbench.py` — 第二复核者 diff、待复核队列与规则修订建议。
- `scripts/self_test.py` — 全量行为自检（含确定性、边界、A/B）。
- `scripts/resource_guard.py` — 约 3× shipped example 的资源守卫（时间/内存/退出码）。
- `scripts/ab_harness.py` — 同输入 A/B 打分（按题目子权重，示意值）。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `examples/example-case/EX01…EX03/` — 作者自编合成案例，含期望账本与**标明为示意**的两臂输出
  （绝不是官方案例、绝不是官方答案）。
- `tests/` — 行为套件、案例形态矩阵、包审计、题面行闭合矩阵。
- `README.md` — 安装、调用、限制、失败与恢复、复用、自查。
- `SUBMISSION.md` / `VALIDATION.md` — 提交叙述与**实际跑过**的检查与数字。
- `MANIFEST.txt` — 每个随包资源的 SHA-256 与字节数。
