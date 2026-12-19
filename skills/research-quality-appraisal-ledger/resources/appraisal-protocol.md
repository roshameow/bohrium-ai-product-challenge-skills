# 评价协议（judgement protocol）

本协议是 `resources/appraisal-policy.json` 的判据说明。所有阈值与词表都在 policy 里，
本文件只说明**怎么用**：规则编号、判定顺序、误判对照表、复核流程、EX01 走查与自查表。

## 1. 判定顺序（每个检查点按此顺序处理）

1. **适用性**：案例是否声明该检查点不适用（`not_applicable_items`）？
   是 → `not_applicable`，离开分母，不再看证据。
2. **反证优先**：是否有 `negative_probe` 命中（明确的反向证据，例如「方便抽样」「方案中预设…但改报」
   「未报告应答率」）？是 → `not_met`，`evidence_role=contradicting`。
3. **正证层级**：有 `positive_probe` 命中时，取**实际位置层级最低**者：
   tier ≤ 2 → `met`；tier 3（仅摘要）→ `partially_met`；tier 4（仅题录）→ `unclear` + 弃权；
   tier 5（仅补充引用）→ `partially_met`。
4. **无正证**：→ `not_reported` + 弃权（`abstain_reason` 写明缺哪一层证据）。
   **没有反证时永远不判 `not_met`**（规则 A04）。

判定顺序不可颠倒：先适用性、再反证、再正证、最后弃权。任何一步都不允许「补一个看起来合理的判断」。

## 2. 规则 A01–A12（policy 里同步公开）

| 规则 | 内容 |
|---|---|
| A01 | 每条判断必须带 `source_locator` 与 verbatim quote；quote 必须是材料里的原文切片 |
| A02 | 首次运行先落盘最小 `result.json`（`case_id` + 契约字段），再逐步充实 |
| A03 | 缺证据 → `not_reported`/`unclear` + `abstain=true` + `abstain_reason` |
| A04 | 只有正向反驳证据才能判 `not_met`；无反证一律 `not_reported` |
| A05 | 层级 ≤ `met_tier_max` 才可判 `met`；仅摘要上限 `partially_met`；仅题录为 `unclear`+弃权 |
| A06 | quote 校验：locator 区域内未命中 = `misplaced`（该行上限 `partially_met`）；全篇未命中 = `not_found`（该行弃权） |
| A07 | 量表映射、分级阈值、弃权规则必须来自单一常量源，不得隐藏约定 |
| A08 | 每个维度独立评分；总体等级由公开聚合规则得到，并给出 `grade_derivation` |
| A09 | 同一输入重复运行必须逐字节一致；第二复核者按同量表独立复核，分歧进 `disagreements` |
| A10 | 类型特有检查点按 `design_profiles` 选择；无法归类时按 `other` 并声明不确定 |
| A11 | 检索侧：未执行的 query 不得作为结果报告；元数据冲突保留两组原始值；不补造文献 |
| A12 | 脚本为顾问层：恒 exit 0，`verdict` 只有 clean/review，无门槛开关，不因证据缺失拒答 |

## 3. 证据层级与实际位置

层级由片段**实际所在位置**决定，不由探针声明决定：

| 位置特征 | 层级 |
|---|---|
| 表/图/附录标题下的数据行 | 1 |
| 正文方法/结果/讨论句子 | 2 |
| 摘要段（含只有摘要的文件、≤ `abstract_doc_max_chars` 的无标题短文本） | 3 |
| 题录 / 注册库 JSON 记录 | 4 |
| 补充材料引用 | 5 |

同一层级内按章节优先：**方法 > 结果 > 讨论 > 摘要 > 标题**。每个核心检查点还公开自己的
`evidence_preference`（`prefer_tier` + `prefer_section`），用于在同层级中优先取语义正确的章节
（例如效应量取结果表、设计声明取研究设计段）。

## 4. 偏倚风险

四个领域来自 D3.1–D3.4，信号换算公开：

| 条目判断 | 信号 | 风险等级 |
|---|---|---|
| `met` | 未见迹象 | low |
| `partially_met` | 可能存在 | moderate |
| `not_met` | 明确存在 | high |
| `unclear` / `not_reported` | 证据不足 | unclear（弃权） |

## 5. 分级与聚合（与 policy `grades` 一致）

- `score = Σcredit / 可判定条目`；`coverage = 可判定 / (可判定 + 弃权)`；`not_applicable` 离开分母。
- 维度：A ≥ 0.85 且 coverage ≥ 0.75；B ≥ 0.65；C ≥ 0.40；否则 D；coverage < 0.50 → `insufficient_evidence`。
- 文献：取四个维度最差者（`insufficient_evidence` 先按 D 参与并列入 `provisional_from_abstain`）；
  全部为 `not_applicable` 的维度不参与最差计算；总体 coverage < 0.50 → `insufficient_evidence`。
- **critical items** = `D1.2`、`D2.4`、`D4.2`、`T-DA.1`、`T-DA.4`、`T-SR.3`；其中任一为 `not_met`
  时文献等级封顶为 `C`（GRADE 式降级：设计-问题错配、缺效应量精度、关键结果缺报、缺参照标准、
  缺 2×2 数据、系统评价未评估纳入研究偏倚）。
- 语料：`corpus_grade = 各文献最差者`。

## 6. 检索与筛选侧口径

- 决策 `include` / `pending` / `exclude`；相关性角色 `core_direct` / `core_partial` /
  `supporting_method` / `background_context` / `unclear`。
- 判据：`scope.topic_terms` 命中情况；命中术语写入 `matched_terms` 与 `relevance_basis`。
- 题名与摘要都缺 → `pending` + `metadata_incomplete`；与范围明确无关 → `exclude` + `out_of_scope`。
- 来源层级：`publisher`(1) > `crossref`(2) > `provider_supplied`(2) > `europepmc`(3) > `unclassified`(9)；
  冲突保留 `raw_by_source` + `resolved_value` + `resolution_basis`。
- 增量导入状态：`imported` / `incremental_pending` / `failed` / `not_supplied`，按原样记录并进不确定性。

## 7. 账本与结果字段（摘要）

账本 `appraisal.json`：`schema`、`case_id`、`status`、`policy{version,sha256}`、`notes`、
`documents[]`（`design`、`rows[]`、`grade`、`bias_domains`、`abstained_items`）、`result`、`evidence`、
`uncertainties[]`、`changes[]`、`operational_issues[]`、`contract_conformance`。

行 `rows[]`：`item_id`、`level`（`core` / `type_specific`）、`dimension`、`question_zh`、
`required_evidence`、`judgement`、`judgement_zh`、`credit`、`evidence[]`、`abstain`、
`abstain_reason`、`basis`、`standards`、`human_review`。

`evidence[]`：`probe_id`、`source_id`、`source_path`、`locator`、`quote`、`evidence_tier`、
`evidence_section_rank`、`evidence_class`、`evidence_role`（`supporting` / `contradicting`）、
`quote_check{status,scope_kind,matched_locator,evidence_tier,checked_locator}`。

结果 `result.json`：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`、
`contract_conformance`（`required_fields` / `mapped_fields` / `missing`）。

## 8. EX01 走查（shipped example，非官方案例）

| 观察 | 账本里的表现 |
|---|---|
| D1-survey 用因果语气描述横断面关联 | `D1.2` + `T-CS.3` 命中 `negative_probe` → `not_met`；证据在 §结论，`evidence_role=contradicting` |
| 未报告失访/应答/完成率 | `D3.3`、`T-CS.2` → `not_reported` + 弃权，附缺证据说明 |
| 未提补充材料/数据可用性 | `D4.4` → 弃权 |
| 未注册、方案未公开 | `D3.4` → `not_met`；偏倚领域 `reporting = 明确存在` |
| D2-letter 预设次要结局未给出结果 | `D4.2` → `not_met`；`D4.2` 是 critical item → 文献等级封顶 `C`（`critical_cap_applied=true`） |
| 两个注册库年份冲突 | `selection.records[R6].conflict` 保留两组原始值 + 按 source tier 裁决 |
| 一条检索式未执行 | `queries[Q3].executed=false`、`results_pointer=null`，进入遗漏声明 |

## 9. 已公开阈值表（与 `SKILL.md` §Published constants 一致）

| 键 | 值 | 键 | 值 |
|---|---|---|---|
| `precheck_time_budget_ms` | 1000 | `budget_max_model_requests_per_case` | 64 |
| `met_tier_max` | 2 | `budget_max_case_seconds` | 900 |
| `abstract_only_tier` | 3 | `budget_max_response_tokens` | 16384 |
| `metadata_only_tier` | 4 | `max_files` | 50 |
| `quote_max_chars` | 300 | `max_file_bytes` | 500000 |
| `quote_min_chars` | 24 | `max_total_bytes` | 2000000 |
| `abstract_doc_max_chars` | 2500 | `active_design_profiles` | 13 |
| `core_item_count` | 16 | `active_checkpoints` | 41 |
| `dimension_count` | 4 | `active_rules` | 12 |
| `min_design_checkpoints` | 1 | `active_judgement_levels` | 6 |
| `required_summary_rows_per_document` | 16 | `active_bias_levels` | 4 |
| `selection_coverage_min` | 1.0 | `active_evidence_tiers` | 5 |
| `resource_guard_input_multiple` | 3 | `active_decisions` | 3 |
| `resource_guard_max_total_seconds` | 60 | `active_relevance_codes` | 5 |
| `resource_guard_max_single_seconds` | 10 | `active_source_tiers` | 5 |
| `resource_guard_max_child_rss_mib` | 512 | 维度权重 | 40/25/15/10/10 |

评分点权重：实际效果 15/15/5/5；使用增益 15/5/5；创新增益 5/5/5；可靠体验 3/4/3；生态贡献 3/4/3。

## 10. 常见误判对照表

| 症状 | 常见误判 | 正确处置 |
|---|---|---|
| 摘要里有「随机双盲」 | 直接判设计/盲法 `met` | 摘要层级只能 `partially_met`；设计置信标 `provisional` |
| 方法段没写失访 | 判「失访少，偏倚低」 | `not_reported` + 弃权；损耗偏倚记「证据不足」 |
| 结论用了因果动词，但设计是横断面 | 判「关联合理」 | `D1.2` + 类型检查点 `not_met`（反证优先） |
| 表格数字漂亮 | 只看表格给全维度 `met` | 表格只支撑数字类条目；设计与流程条目仍要求正文证据 |
| 有注册号 | 直接判报告偏倚「未见迹象」 | 还要看预设结局与报告结局是否一致（`N-D3.4b`） |
| 引用片段是改写而不是原文 | 直接判 `verified` | 片段必须是原文切片；改写会 `not_found` |
| 片段可搜到但不在所标位置 | 判 `verified` | `misplaced`：该行上限 `partially_met`，并记不确定性 |
| 只有题录 | 用题名补一个判断 | 层级 4 只允许 `unclear`+弃权 |
| 多个来源年份不一致 | 选一个看起来对的 | 保留两组原始值 + `resolution_basis` |
| 检索式没跑 | 把历史结果当本次结果 | `executed=false` + 空 pointer；补执行后写明 |

## 11. 第二复核与争议裁决

1. 复核者 B 读同一份 policy 与同一批材料，按同一结构写出自己的账本（`--case` 相同）。
2. `review_workbench.py --a <A> --b <B> --out disagreements.json` 逐条对照，输出
   `items_disagree`、每条分歧的两侧 locator、`adjudication_rule`。
3. 裁决口径：**证据层级低者优先**；同层级由第三人按同一量表独立判定；裁决结果写回
   `disagreements.json` 的 `adjudication` 字段。
4. 同一 `item_id` 反复分歧 → `rubric_revision_suggestions`：作为量表/判据修订依据（可加检查点、
   收窄 `required_evidence`、拆分为更窄的可判定条目），而不是一次性修补某篇结果。
5. 复核者 B 与 A 完全一致时 `items_disagree = 0`；本包对同一输入重复运行可复现零分歧。

## 12. 自查清单（与 README §5 一致）

见 `README.md` §5。核心三条：每个 `met`/`partially_met`/`not_met` 行都有 verified 定位与原文片段；
每个弃权行都有理由；等级推导与 `critical_item_cap` 是否命中都能从 `grade_derivation` 复算。
