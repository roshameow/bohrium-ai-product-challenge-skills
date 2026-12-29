# 多文献对比判据协议（comparison-protocol）

> 本文件与 `resources/comparison-policy.json`（**单一常量源**，`single_source_of_constants: true`）一致；
> 所有阈值只在那里声明一次，本文件只解释它们的用法。若两者冲突，以 policy 为准，并跑
> `python3 scripts/precheck.py` 检查常量漂移。

## 1. 判据流程（固定顺序）

```
读 workorder + 全部材料
  → 1 材料清点（路径/角色/字节/sha256/抽取质量/段落 id 风格）
  → 2 建立共同字段矩阵（24 字段 × N 文档），每格带取值 + 状态 + 规则 + 定位 + 原文切片
  → 3 身份/单位归一（level 1）——未对齐不得进入 level 2
  → 4 六轴可比性逐对检验（task / metric / units / material / pollutant / budget）
  → 5 合并决定（poolable / subset_only / must_not_pool / not_attempted）+ 阻断轴
  → 6 一致性判定与归因（consistent / partially_consistent / conflicting / insufficient_evidence）
  → 7 确定性复算 M01–M12（只吃可解析数字；解析失败按 A07 弃权）
  → 8 综合陈述（每条带 derived_from，引用必须可解析）
  → 9 24 条检查点的判断 → 严重度矩阵推导 → 覆盖度 → 比较判定
  → 10 结果状态与未完成项（通过/问题/待复核/未检查/不适用）
```

顺序不可交换：level 1 未对齐时做 level 2 会产出**看起来一致但实际不可比**的数字，这正是本题要防的失效。

## 2. 六个可比性轴（题目原文声明的轴）

| 轴 | 决定性字段（`must_match_for_pooling: true`） | 规则 | 不满足时的判定 |
|---|---|---|---|
| `task` 任务 | `object_class`、`method_family` | identity | `not_comparable` |
| `metric` 指标口径 | `metric_name`、`metric_definition` | identity | `not_comparable` |
| `units` 单位 | `metric_unit` | converted_unit（只走公开换算表） | 有公开换算 → `comparable`；无 → `not_comparable` |
| `material` 材料 | `dataset_id`、`dataset_version`、`medium` | identity | `not_comparable` |
| `pollutant` 污染物 | `pollutant_identity` | identity | `not_comparable` |
| `budget` 预算 | `reaction_time` | numeric_tolerance | 比值 > `1 + budget_ratio_tolerance` → `not_comparable` |

- 决定性字段**未报告** → 该轴 `undetermined`（不当作通过，`pooling` 时按 A12/A06 记录）。
- 非决定性字段（`catalyst_identity`、`comparator`、`sample_size`、`ph`、`temperature`、
  `initial_concentration`、`catalyst_dosage`、`light_source`、`analysis_method`、
  `metric_direction`、`claim_direction`）只作为**差异解释候选**记入 `basis`，不阻断合并。
- 每个判定都带 `attributed basis`：`{axis, field_id, rule, values, limit}`（A06）。

## 3. 合并规则（A09）

```
全部成员在六轴一致                        → poolable
存在可比子集且子集规模 ≥ min_members_for_pooling(=2) → subset_only（列出子集与排除原因）
否则                                       → must_not_pool（列出阻断轴）
报告取值成员不足 2 个                       → not_attempted
```

- **不同数据集版本、不同污染物 identity、不同指标族一律不得合并**；只能在显式子集内合并。
- 被排除成员**保留**在矩阵、`retained_noncomparable` 与问题行里（A08），不得为了整洁删除。
- M07–M11 用同一套要求反向检查**已声明的合并**：已声明合并但要求不成立 → `conflict`
  （`unsupported_pooling`）；未声明合并时同样计算，但只记 `note`（信息性，不判错）。

## 4. 判断 → 状态（题面要求的结果状态）

| judgement | status | 何时判 |
|---|---|---|
| `checked_pass` | `passed` | 所需证据在材料中报告，且层级达标、片段通过校验 |
| `wrong_cell_value` | `problems` | 取值与原文不符（复算不一致、同一文档同一指标两个取值互斥） |
| `misattribution` | `problems` | 取值来自**另一篇**被提供的文档 |
| `unit_mismatch` | `problems` | 同一量的两种单位不满足公开换算表 |
| `metric_mismatch` | `problems` | 不同估计量被放进同一格比较 |
| `unsupported_pooling` | `problems` | 跨不可比条件合并（或汇总值落在成员区间之外） |
| `direction_error` | `problems` | 方向词与数值增减相反 |
| `unattributed_conflict` | `problems` | 判定不一致却找不到任何差异字段 |
| `unsupported_synthesis` | `problems` | 综合陈述无法由矩阵推导 |
| `missing_field` | `problems` | 声明的字段/维度未覆盖 |
| `insufficient_evidence` | `problems` | 作者未报告该字段（不是作者做错了） |
| `advisory` | `problems` | 建议性意见 |
| `pending_recheck` | `pending_recheck` | 证据不足（层级不够/位置未通过校验/仅摘要）→ **弃权** |
| `not_checked` | `not_checked` | 材料被声明但未提供，或无法解析 → **弃权** |
| `not_applicable` | `not_applicable` | 未声明的维度、或该文档不涉及 → **离开分母** |

三态语义不可混：**"作者没报告" ≠ "材料没给我们" ≠ "有证据表明做错了"**。

## 5. 严重度矩阵（推导，不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`；
对象 criticality 取自**该行主体**（单元格取字段、检查点取检查点、合并声明取 critical）。

| finding_type | critical 主体 | standard 主体 |
|---|---|---|
| `wrong_cell_value` | **S1 致命** | **S2 重大** |
| `misattribution` | **S1** | **S2** |
| `unit_mismatch` | **S1** | **S2** |
| `metric_mismatch` | **S1** | **S2** |
| `unsupported_pooling` | **S1** | **S2** |
| `direction_error` | **S2** | **S3 一般** |
| `unattributed_conflict` | **S2** | **S3** |
| `unsupported_synthesis` | **S2** | **S3** |
| `insufficient_evidence` | **S2** | **S3** |
| `missing_field` | **S3** | **S3** |
| `advisory` | **S4 建议** | **S4** |
| `pending_recheck` | S2（若确认） | S3（若确认） |
| `checked_pass` / `not_applicable` / `not_checked` | none | none |

- S1 = 该格取值或该条合并结论按原文方式不能成立。
- `pending_recheck` 保留"若确认后"的等级并标 `severity_confirmed=false`，**不参与**判定。
- 权重 S1=8 / S2=4 / S3=2 / S4=1，`finding_index = Σ weight`；**意见条数不是质量指标**。

## 6. 证据层级与片段校验

| Tier | 内容 | 是否满足（`met`） |
|---|---|---|
| 1 | 全文表格/图/附录中的数据 | 是 |
| 2 | 全文正文句子 | 是 |
| 3 | 摘要 | 描述性字段可以（`met_tier_max=3`）；测量量不可以（`met_tier_max=2`） |
| 4 | 题录/元数据/工作单自述 | 否 |
| 5 | 仅有文件名或指向补充材料 | 否 |

片段校验（`evidence_check.check_quote`，NFKC + casefold + 去空白）：

```
verified       片段在被引段落内
misplaced      片段在该文档内，但不在被引段落 → 该格封顶 pending_recheck（A05）
misattributed  片段在另一篇被提供的文档中 → misattribution（这是"填得准"的机器检查）
not_found      片段在提供的材料中不存在 → 该格封顶 pending_recheck（A05）
unverifiable   材料不可读或片段短于 quote_min_chars(=24) → 弃权
```

**层级放宽只有一种**：整篇文档没有 tier ≤ 2 的正文（只有摘要）时，测量量的层级上限放宽到 3，
并把它记进 `material_depth` 与 `uncertainties`。放宽是显式记录，不是静默通过。

## 7. 指标选择规则（"指标口径随值记录"）

1. **主指标** = 摘要中最先出现且带取值的指标（无自有摘要时取全文最先出现者）；同位置按公开
   `priority` 降序；其余带取值指标全部保留在 `extra_metrics`。
2. **证据位置** = 该指标**同一取值**的最高层级出现处（正文优先于摘要）。
3. **身份归一**（污染物/介质/材料/方法）= 出现在**该指标取值所在段落**的别名优先；否则按出现
   段落数；同分按公开 identity 表顺序。
4. **数据集** = 与取值同段的数据集版本优先；同段没有时取文档中最先出现的版本号，并把全部版本号
   记进 `dataset_versions_seen`。

这四条合起来保证"每个单元格的取值确实来自它标注的那篇论文，且单位/数据集/指标口径随值记录"。

## 8. 确定性复算 M01–M12

| ID | 检查 | 绑定 | 限值 | 说明 |
|---|---|---|---|---|
| M01 | 同一量两种单位（`0.50 g/L (5000 mg/L)`、`92.4% (fraction 0.924)`） | C1.5 | `unit_pair_rel_tolerance` | 表外单位只记 `note`（A17） |
| M02 | 每个单位能否按公开别名表落到规范单位 | C1.5 | `numeric_rel_tolerance` | 不可归一只记候选 |
| M03 | 同一文档同一指标两个印出的取值必须一致 | C2.5 | `pct_tolerance_pp`（比率族）/ `rate_rel_tolerance`（速率族） | 含 from-X-to-Y 的条件对比句被 G5 排除 |
| M04 | 一阶动力学 `k = ln2 / t_half` | C2.5 | `rate_rel_tolerance` | 任一 k 匹配即判一致（k 随条件变化） |
| M05 | 方向词与数值增减同号 | C3.1 | `direction_sign_tolerance` | 只看命中句窗口 |
| M06 | 印出的汇总值必须落在成员取值区间内 | C4.6 | `pooled_range_tolerance` | 无对应汇总值时为 unverifiable，不把参考均值当作材料印证 |
| M07 | 合并要求数据集 id + 版本相同 | C1.6 | `numeric_rel_tolerance` | 已声明合并才判 `conflict` |
| M08 | 合并要求污染物 identity 相同 | C1.4 | 同上 | 不同染料不得合并 |
| M09 | 合并要求指标名称与单位族相同 | C3.2 | 同上 | 否则 `metric_mismatch` |
| M10 | 反应时间预算比在容差内 | C4.6 | `budget_ratio_tolerance` | 60 vs 90 min → 1.5 > 1.25 |
| M11 | 子集成员的规模与两两可比性 | C4.6 | `min_members_for_pooling` | 不可比时说明"不存在达标子集" |
| M12 | 每条综合陈述的 `derived_from` 可解析 | C4.3 | `min_members_for_agreement` | 不可解析 → `unsupported_synthesis` |

**四舍五入容差**：数值比对至少取 ±（印出位数的一半）与相对容差的较大者，否则会把正确舍入判成冲突。

## 9. 分级（两个问题分开问）

**A `comparison_completeness`（本次比较有多完备）**
`coverage = 可判定行 /（可判定 + 待复核 + 未检查）`；`not_applicable` 离开分母。
某维度 coverage < `dimension_coverage_floor(0.50)` → 该维度 `insufficient_evidence`；
总体 < `overall_coverage_min(0.50)` → `grade = insufficient_evidence`。

**B `comparison_verdict`（比较结果有多可靠）**

| 条件 | verdict |
|---|---|
| coverage < 0.50 | `insufficient_evidence` |
| 存在已确认 S1 | `not_reliable` |
| 存在已确认 S2 | `needs_revision` |
| 只有 S3/S4 | `minor_gaps` |
| 无 finding | `clean` |

## 10. 误判对照表（防错，全部公开）

| guard | 规则 |
|---|---|
| G1 | 作者明说不报告的项不得判 error，只能记 `insufficient_evidence`/`not_reported`。 |
| G2 | 方向判定先看数值再看词；同一句同时出现升降词时不据词判方向。 |
| G3 | 指标不同但可换算（`%` 与 fraction）不判 `metric_mismatch`，只判单位换算一致性。 |
| G4 | 局限章节的否定表述（未测试/未评估）是作者自陈局限，不是缺陷。 |
| G5 | 含 `from X to Y` 或显式条件变化措辞的句子是条件对比句，不参与同一指标重复值检查。 |
| G6 | `dark adsorption equilibrium` 一类的句子不命名文档的方法族（`deny_context`）。 |
| G7 | 只有一篇文档（或一个可比成员）时不构成多文档比较：照常输出矩阵，比较结论记 `insufficient_evidence`。 |

## 11. 第二位复核者流程

1. 跑 `scripts/comparison_workbench.py --ledger comparison.json`，取出待复核队列（弃权项本身）。
2. 另一次运行或另一位复核者的账本用 `--other` 对比：只列事实与两侧取值，不自动裁决。
3. 逐条回原文裁决；**改判必须落到规则/identity 表/字段字典**（新增 alias、补 probe、改
   `met_tier_max`），并同步 `SKILL.md`、`resources/*` 与 `MANIFEST.txt`。
4. 改完重跑 `scripts/self_test.py` 与 `scripts/result_check.py`，确认确定性没有被破坏。

## 12. EX01 走查（随包示例，作者自编合成材料）

| 步骤 | EX01 实际结果 |
|---|---|
| 矩阵 | 24 字段 × 3 文档 = 72 格；报告 61 / 未报告 8 / 推导 3 |
| 身份归一 | 三篇都是 `methylene_blue`；D3 主数据集 `DS-REAL-v2`（与取值同段） |
| 六轴 | `metric`（速率常数 vs 去除率）、`units`（min-1 vs %）、`material`（DS-REAL-v2）、`budget`（60 vs 90 min）不一致 |
| 合并 | T1 `must_not_pool`：不存在达标子集 |
| 复算 | M01 conflict（`0.50 g/L (5000 mg/L)`）、M03 conflict（92.4 vs 93.4）、M04 consistent（k 由半衰期复算） |
| 判定 | S1×2 → `not_reliable`；两个问题均 `insufficient_evidence`（没有可比成员） |

EX01 里那两处冲突是**故意植入的合成缺陷**（见 `examples/README.md`），用来证明复算器真的会响。

## 13. 自查清单

- [ ] `python3 scripts/precheck.py` → PASS（< 1 s）
- [ ] `python3 scripts/self_test.py` → PASS（含确定性、边界、A/B）
- [ ] `python3 scripts/resource_guard.py` → PASS（约 3× 示例输入）
- [ ] `python3 scripts/result_check.py --result … --ledger …` → `clean`
- [ ] `python3 tests/validate_package.py` → PASS（MANIFEST 哈希一致）
- [ ] 每个报告值都能在 `paragraph_id` 处找到原文切片（`verified`）
- [ ] 每条综合陈述的 `derived_from` 都能解析
- [ ] 每个合并决定都带阻断轴与依据
