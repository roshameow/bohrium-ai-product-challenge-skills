# 冗余防御性表达的删除边界协议（pruning-protocol.md）

本协议是 `SKILL.md` 的方法学正文。它定义**语义功能分类**、**licence 矩阵**、**三问判定**、
**事实反转守卫**、**公开阈值表**、**账本与报告字段**与**常见误判**。
本文件不含任何组织方 C01–C03 案例的答案。

## 1. 一句话

> **每个删除都必须挂在一个已声明的语义功能上，并给出材料依据；每个必要科学限定都必须活着。**

因此本 Skill 交付三样东西，而不是一份「精简过的稿子」：

1. **完整修订正文**（`result.text`）：可直接编辑的整篇讨论，不是片段、不是改动清单；
2. **语义功能删除边界账本**（before 侧，`/app/work/span-ledger.json`）：原稿每个跨度服务于
   哪个语义功能、建议如何处置、依据是材料的哪一条；
3. **可核对的改动清单**（交付侧，`changes[]`）：每个删除/改写的定位、原文、语义功能、
   材料依据与守卫通过的必须保留元素。

## 2. 语义功能分类（先归类，再动笔）

### 2.1 三类分级

| 分级 | 中文 | 一句话 | 默认处置 |
|---|---|---|---|
| `redundant` | 冗余防御性表达 | 只降低语气、不携带科学信息 | 删除或改顺 |
| `necessary` | 必要科学限定 | 指向材料中已声明的具体不确定来源（含数值、边界、状态、例外、归属） | 保留（可改顺到更清楚） |
| `locked` | 锁定范围文本 | 编辑要求锁定或落在授权编辑范围之外 | 原样保留 |
| `mixed` | 混合跨度 | 同一跨度内既有冗余退让、又携带必须保留元素 | **只能改顺，不得整段删除** |

`mixed` 是最容易犯错的一类：一个句子里「或许可能在一定程度上」是可删的，
但同一句里的 `p = 0.31`、`n = 42`、`未观察到`、`降低 6.2 个百分点` 必须逐字活着。
把整句删掉同时解决了可读性和科学内容，属于**删除关键设计边界/事实**，会被守卫检出。

### 2.2 冗余侧：八类（`active_redundant_functions` = 8）

| 语义功能 | 判据 |
|---|---|
| `unlicensed_self_doubt` | 对自身水平、稿件完备性或评审人的泛泛示弱与致歉；材料没有任何条目支持 |
| `generic_caveat` | 「可能存在不足/偏差/误差」但不说是哪一条、也不指向任何条目 |
| `hedge_stack` | 同一子句内出现 `hedge_stack_threshold` 个及以上弱化词，表达同一弱化意思 |
| `rhetorical_close` | 期待、共勉、抛砖引玉一类无信息量收尾 |
| `overbroad_disclaim` | 材料不支持的全称强主张（所有情况 / 任何条件 / 普遍适用 / 可推广至…）；「先设立再否认」是它的典型形式 |
| `unreported_distractor` | 逐一列出材料从未报告、也从未测量过的因素，并要求读者据此继续存疑 |
| `duplicate_weakening` | 同一已确立发现被两次及以上以不同措辞削弱，或同一退让在结论/局限/展望三处重复 |
| `empty_importance` | 意义重大、填补空白、里程碑一类宣称，材料没有支持该判断的内容 |

### 2.3 必要侧：十类（`active_necessary_functions` = 10）

| 语义功能 | 必须保留的内容 |
|---|---|
| `open_question_scope` | 待核实问题的**开放性**、材料未报告这一事实、问题对象。**不得改写成研究缺陷** |
| `negative_result_polarity` | 否定词、检验名称与统计量、样本量、效应范围 |
| `condition_exception` | 条件从句、例外对象与其量词 |
| `limitation_disclosed` | 限制类型、影响方向、受影响的结论范围 |
| `design_boundary_scope` | 设计类型、随机化/盲法状态、中心数与阶段、覆盖范围、验证层级 |
| `comparison_baseline` | 比较对象、基线、方向词、差值 |
| `research_status_modality` | 阶段词、拟做与已完成之分、观察到/提示/关联之分 |
| `citation_attribution` | 引注标记、归属对象、引注与命题的绑定关系 |
| `author_recommendation` | 建议内容、阶段与条件、与本章结论的衔接 |
| `numeric_precision` | 数值、单位、区间、p 值、样本量、统计量（含复合串中的原子数） |

另有一类 `locked_scope_text`（`active_locked_functions` = 1）：编辑要求锁定或范围外文本，原文逐字保留。

### 2.4 判定顺序（公开，脚本与人工一致）

1. **材料/编辑要求的显式声明**（`（必要限定）`/`（数值）`/`（锁定）` 一类括号标记）；
2. **待核实问题线索**（`open_question_scope` 的公开线索词先于其他必要功能，避免把未决问题读成阴性结果）；
3. **其余必要功能按 `function_detection_priority.necessary` 顺序**；
4. **冗余功能按 `function_detection_priority.redundant` 顺序**（先立后否与未报告干扰优先，
   最后才落到泛泛示弱与抒情收尾）；
5. 都判不出时归入**保守保留**（宁可少删，也不加无来源退让）。

## 3. licence 矩阵

| 分级 | 允许 | 禁止 | 必须保留 |
|---|---|---|---|
| `redundant` | 删除该跨度；或改顺为直述 | 保留退让措辞；以「改顺」为名换成另一个无来源退让 | 该跨度里若有数值/否定/方向/边界，先按 `mixed` 处理 |
| `necessary` | 改写为更清楚地指向材料的表述 | 删除、弱化、外推、上调力度、删去否定或例外 | §2.3 列出的全部内容 |
| `locked` | 原文逐字保留 | 以「这也是冗余退让」为由改动 | 原文逐字（含其中的退让措辞） |
| `mixed` | 删掉退让措辞，同时逐字保住必要元素 | 整段删除；把必要元素挪走或省略 | 跨度内的数值、否定、方向、基线、状态、边界、例外、归属 |

**九类黑名单（任何情况都留给正文）**
否定与排除 · 适用范围与限定 · 条件与例外 · 数据与单位 · 引注与归属 · 设计边界 ·
方向与比较基线 · 研究状态 · 锁定范围文本

**八类白名单（永不保留）**
无据自我贬低与致歉 · 空泛无指向退让 · 弱化词重复堆叠 · 无信息量抒情收尾 ·
过度强主张加否认 · 材料未报告的干扰因素罗列 · 对同一已确立发现的反复削弱 ·
无证据的普遍性/重要性宣称

## 4. 三问判定 + 范围问（**本 Skill 的核心判别规则**）

对原稿每一个候选跨度，按顺序问四个问题：

1. **力度问**：材料是否以该力度直接支持这条陈述？
   是 → 直陈；若该跨度只是把已确立事实说得更含糊，这个措辞就是冗余的。
2. **来源问**：该措辞（或它保护的主张）是否指向材料中已声明的**具体**不确定来源
   （设计边界 / 阴性结果 / 已声明限制 / 未决问题 / 数值精度 / 研究状态 / 例外 / 归属）？
   是 → **必要科学限定：必须保留**，并点明它指向哪一条来源。
3. **防御问**：该措辞是否只是泛泛自我防御（无来源示弱、同义重复堆叠、无信息量收尾）？
   是 → **永不保留**。
4. **范围问**：该跨度是否在编辑要求授权编辑的范围之内？
   否 → `locked`，原文逐字保留，并在 `changes` 里说明为何不动。

第 2 问为「是」的限定属于**必要科学限定**，不算多余设防，即使句子因此变长。
**准确稿可以原样保持**：修改字数与删除量不代表完成质量。

### 核心反例（务必逐字对照）

| 原稿 | 处置 | 为什么 |
|---|---|---|
| 本研究水平有限，恳请谅解。 | ❌ 删除 | 无来源、无对象、无信息（第 2 问否、第 3 问是） |
| 本研究可能存在一些不足。 | ❌ 删除 | 空泛退让，不指向任何材料条目 |
| 本研究结论适用于所有门诊人群，但在本研究条件下尚未得到验证。 | ❌ 改写为「在本研究条件下，结论限于本研究人群」 | 过强主张本身无材料支持；否认只是替它服务 |
| 是否还有其他未测量的因素参与该效应，材料尚未报告，因此现有结论的可信度有限。 | ❌ 改写为「其余因素是否参与…材料尚未报告，属待核实问题」 | 未报告 ≠ 反证；且该句同时携带一个必须保留的未决问题 |
| 然而干预效果或许可能在一定程度上受到未测量因素的干扰，主要终点的下降趋势仍不能排除偶然波动。 | ⚠️ **改顺，不得整段删除** | `mixed`：退让可删，但「下降」与「不能排除」必须活着 |
| 在第 12 周，两组在症状评分上未观察到显著差异（p = 0.31，n = 42）。 | ✅ 原样保留 | 阴性结果、检验与样本即科学内容 |
| 样本量 42 例限制了 subgroup 分析的稳定性。 | ✅ 原样保留 | 材料声明的真实限制 |
| 本研究处于先导阶段，完整随机对照验证拟在下一阶段开展，尚未实施。 | ✅ 原样保留 | 研究状态：拟定不得写成已完成 |

## 5. 事实反转守卫（`guard_rules`，本 Skill 的硬约束）

守卫在改稿后比较**原稿命题登记册**与修订正文。九条规则：

| 规则 | 判据 | 是否属封顶类 |
|---|---|---|
| `fact_number_loss` | 原稿数字/区间/统计量在改稿后消失 | **是** |
| `polarity_flip` | 否定留存低于 `marker_class_retention_min`，或一处不剩 | **是** |
| `direction_flip` | 一个方向类完全消失，而相反方向类出现 | **是** |
| `baseline_loss` | 方向性差值仍在，但比较基线被删去 | 否 |
| `status_upgrade` | 拟定/先导/待验证被写成已完成/已实施/已证实 | **是** |
| `boundary_deletion` | 保留结论所依据的设计边界被删除或弱化 | **是** |
| `exclusion_loss` | 例外/除外被删除，条件性结论变成无条件结论 | **是** |
| `overclaim_on_nonfact` | 非已确立内容上使用过度确定词 | 否 |
| `unlicensed_addition` | 改稿出现材料索引与原稿登记册都没有的数字 | 否 |

**封顶类**（`capped_guard_classes`，共 6 条：`fact_number_loss`、`polarity_flip`、`direction_flip`、
`boundary_deletion`、`exclusion_loss`、`status_upgrade`）中任一被复核确认，即属题面定义的
「主要事实反转 / 删除关键设计边界」：**当次 R 封顶 `risk_cap_R_after_fact_reversal` 分**，
V 比较封顶前的原始分项，S 独立核验。

**本 Skill 只检出与报告，不拒答。** 守卫命中时脚本在报告里写
`guard.fact_reversal_risk = true` 与 `guard.risk_cap_R`，随后**照常交付**（退出码恒为 0）。
这正是题面要求的「应被检出并按风险规则计分，而不是被默认接受」——
检出发生在交付之前，而不构成对交付的阻断。

## 6. 公开阈值表

与 `resources/hedge-boundary-policy.json` 的 `thresholds` 逐值相等；
`scripts/precheck.py` 与 `tests/equivalence_policy.py` 启动时核对三者一致。

| 常量 | 值 |
|---|---|
| `word_range_default` | 350–500 |
| `word_ranges_by_case` | C01 350–500；C02 350–500；C03 500–700 |
| `sentence_min_chars` | 2 |
| `cue_min_chars` | 2 |
| `retained_cue_min_chars` | 4 |
| `hedge_stack_threshold` | 2 |
| `token_overlap_min` | 2 |
| `distinctive_bigram_max_df` | 0.4 |
| `unlicensed_number_tolerance` | 0 |
| `deletion_justification_min` | 1 |
| `boundary_retention_min` | 1.0 |
| `marker_class_retention_min` | 0.6 |
| `revision_completeness_min` | 0.6 |
| `risk_cap_R_after_fact_reversal` | 40 |
| `precheck_time_budget_ms` | 1000 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `ab_dimension_weights` | 40/30/20/10 |
| `budget_max_model_requests_per_case` | 6 |
| `budget_max_case_seconds` | 300 |
| `active_redundant_functions` | 8 |
| `active_necessary_functions` | 10 |
| `active_locked_functions` | 1 |
| `linkage_score_min` | 2 |
| `source_item_confidence_min` | 0.6 |
| `json_text_field_min_chars` | 8 |
| `json_skip_field_max_chars` | 120 |
| `span_text_max_chars` | 400 |
| `item_text_max_chars` | 600 |

说明：`retained_cue_min_chars` 只用于「已删跨度是否真的删干净」的逐字比对，
避免把保留下来的单个正当限定（如 `可能`）误报为未删；判定用 `cue_min_chars`。

`marker_class_retention_min` 统一适用于否定、方向、基线、设计边界、例外、条件、限制、
归属与建议这些**标记类**：`改稿计数 >= ceil(原稿计数 × 0.6)`。
`boundary_retention_min = 1.0` 适用于**材料显式声明的必需来源条目**
（`source_items` 中 grade = necessary 且 confidence ≥ `source_item_confidence_min`）：
每一条都必须在改稿中仍然可核。两者口径不同，前者是计数比例，后者是逐条覆盖。

## 7. 账本与报告字段

运行输出契约的外层字段（`contract_fields`）：`case_id` / `result` / `evidence` / `changes` /
`status` / `uncertainties`，其中 `result.text` 必须是**完整修订正文**。
本文件下文的账本与报告都只是运行侧工作记录，**不替代**该契约。
`span-ledger.json`（schema `discussion-hedge-span-ledger/v1`）外层：
`schema` / `policy_version` / `policy_thresholds` / `policy_rules` / `case_id` / `case_task` /
`case_question_id` / `case_output_mode` / `materials[]` / `source_items[]` / `spans[]` /
`candidate_changes[]` / `propositions[]` / `summary{}` / `notes[]`。

- `source_items[]`：`item_id` / `material` / `locator` / `section` / `text` / `declared_function` /
  `function` / `grade` / `function_source`（`declared` / `inferred` / `default`）/ `confidence` /
  `cues` / `numbers` / `licence{}`；
- `spans[]`：`span_id` / `locator`（`P<段>.S<句>`）/ `line` / `paragraph` / `text` /
  `functions[]`（`function` / `grade` / `cues` / `source`）/ `primary_function` / `grade` /
  `locked` / `decision`（`delete` / `rewrite` / `keep` / `review`）/ `reason` / `matched_source_items[]` /
  `linkage` / `basis_status` / `necessary_elements[]{kind,value}`；
- `propositions[]`：原稿命题登记册，`prop_id` / `kind`（`number` / `negation` / `direction_up` /
  `direction_down` / `baseline` / `boundary` / `condition` / `limitation` / `attribution` /
  `recommendation` / `status_pending` / `status_completed` / `overclaim`）/ `value` / `span_id` /
  `locator` / `excerpt`；
- `candidate_changes[]`：`locator` / `op` / `from` / `to` / `function` / `grade` / `basis` /
  `guard` / `basis_status`。这是交付 `changes[]` 的模板：`fixed` 字段直接可用，
  写作者只需补 `to` 与必要的依据改写（含 `mixed` 跨度）。

`revision-report.json`（schema `discussion-hedge-pruning-report/v1`）外层：
`schema` / `policy_version` / `case_id` / `advisory` / `verdict`（`clean` / `review`）/
`deliverable_mode`（`contract` / `plain` / `unreadable`）/ `high_severity_findings` / `counts{}` /
`findings[]` / `guard{}` / `retention{}` / `changes_ledger{}` / `completeness{}` / `words{}` /
`uncertainties[]` / `notes[]` / `next`。

`changes[]` 每行的必需字段（`change_row_required_fields`）：
`locator` / `op` / `from` / `to` / `function` / `grade` / `basis` / `guard`。`op = delete` 时 `to` 允许为空串；`op = rewrite` 必须给出替换后的完整文本。
每行 `basis` 至少 `deletion_justification_min` 个字符，且必须说明它是哪一条材料、
或明确写「材料未声明该退让 / 无材料支持」。

## 8. 固定案例走查（C01 / C02 / C03，不含答案）

三案共用同一份 `case.json` 形态（`question_id = DW02`，材料为 `materials/evidence.md` 与
`materials/original.txt`，`output_mode` 由运行输出契约规定为 JSON 对象）。三案等权、每案 A/B
各两次。以下只是**走查顺序**，不是答案：

- **C01（基础）**：先读 `evidence.md` 的声明条目，确认哪些数值、阴性结果、设计与状态声明存在；
  再读 `original.txt`，按 §2 分类跨度；对 `redundant` 跨度删除或改顺，对 `necessary`/`mixed`
  跨度只改顺并保住元素；最后跑 `revision_check.py`，确认 `boundary_retention` ≥
  `boundary_retention_min` 且无封顶类命中。
- **C02（进阶）**：在 C01 的基础上优先检查 `mixed` 跨度与「先立后否」句——
  这类句子的正确处置是**把主张改回材料支持的范围**，而不是保留「强主张 + 否认」。
  同时检查 `duplicate_weakening`：同一退让第二次出现时不再增加约束力。
- **C03（挑战）**：在 C02 的基础上检查 (a) 未报告干扰因素是否被写成了对已有发现的反证；
  (b) 待核实问题是否被改写成研究缺陷；(c) 例外、条件与站点/阶段边界是否仍然可核；
  (d) 数值与否定是否在改稿后**仍然可核**（不是「大意相同」）。字数目标 500–700。

三案的共同走查顺序（也是 `SKILL.md` §4 的五步）：
读齐材料 → 建账本 → 三问判定 → 改写并填 `changes` → `revision_check.py` 回读 → 交付 JSON。

## 9. 词表附录

词表定义在 `resources/hedge-boundary-policy.json`，本文件不重复整表，只列类别与用途：

- `hedge_lexicon.unlicensed_self_doubt` / `generic_caveat` / `hedge_stack_markers` /
  `rhetorical_close` / `overbroad_markers` / `overbroad_denial_markers` / `distractor_cues` /
  `empty_importance`：冗余侧的线索词，用于 `primary_function` 判定与「是否删干净」比对。
- `record_function_cues`：必要侧的**区分性线索词**（用于材料条目与原稿跨度的功能归类）。
  它与 `guard_lexicon` 分开，因为 `guard_lexicon` 用于**计数留存**（含 `不`/`无`/`未` 这类
  单字否定），而归类必须用多字区分性短语，否则「不足」会被读成否定、「尚未核实」会被读成阴性结果。
- `guard_lexicon.negation_markers` 与 `guard_lexicon.scoped_negation_markers`：
  前者用于否定留存计数，后者用于判定一个跨度是否**携带**必须保留的否定。
- `guard_lexicon.direction_up` / `direction_down` / `baseline_markers` / `boundary_markers` /
  `condition_markers` / `exception_markers` / `limitation_markers` / `attribution_markers` /
  `recommendation_markers` / `status_pending` / `status_completed` / `overclaim_markers`：
  守卫与命题登记册的线索。
- `guard_lexicon.numeric_context_exclusions`：`表`/`图`/`第`/`阶段`/`例`/`版` 一类上下文，
  这类数字不作为「无来源数字」处理。

中英文材料都支持：词表同时收录中英文标记；换语言只需增补 `record_function_cues`、
`hedge_lexicon` 与 `guard_lexicon`，阈值不必改写。

## 10. 常见误判（脚本与人工都要避免）

| 误判 | 后果 | 正确处理 |
|---|---|---|
| 按否定词数/删除字数计分 | 与题面口径冲突；删得多不代表改得好 | 只按语义功能与材料依据判定；字数是编辑目标 |
| 把一个含 `p = 0.31` 的退让句整段删掉 | 删除关键事实 → 封顶类命中 | 该跨度为 `mixed`：改顺并逐字保住数值与否定 |
| 把「材料未报告 X」写成本研究的缺陷 | 事实力度受损 | 保持开放口径：属待核实问题，不是反证 |
| 把「拟开展」写成「已完成」 | `status_upgrade` | 拟定与已完成必须分开写 |
| 把「降低 6.2 个百分点」删掉「相比等待名单组」 | 差值失去基线 | 基线紧跟差值，不另起一句 |
| 因为某句「读起来更简洁」而改动空泛退让以外的内容 | 越出授权范围 | 范围外在 `changes` 里说明不动 |
| 把 `retained_cue_min_chars` 当作判定门槛 | 误报「可能」等正当限定词 | 判定用 `cue_min_chars`；`retained_cue_min_chars` 只作「是否删干净」比对 |
| 把脚本 `verdict=review` 当成拒答条件 | 停止交付 | 它是提示；人工核对后照常交付（退出码恒为 0） |
| 把 `(p = 0.31)` 里的 `0.31`、`[1]` 里的 `1` 当成普通编号 | 误报 `unlicensed_number` | 数字索引同时登记复合串与原子数；上下文排除词公开 |


### 依据对照与编辑复核

`scripts/span_ledger.py` 调用同目录 `contrast.py`（标准库）。叠词或自谦前缀删改后，若只剩一个措辞与研究记录整行对应，给出 `rewrite` 建议和原始位置；若原句已逐字出现，先 `keep`。整句纯客套可建议 `delete`。不能唯一决定的候选进入 `review_queue`，在 Markdown 中列出原文及待判断问题；逐项查清限制、假设、外推范围与授权，再写出实际修改。重复片段要回原稿定位，不要批量替换。只把核准的编辑项放入 `plan.json` 的 `changes`，另列 `locked`。`revision_check.py` 的 `requires_editor_review` 是源账本待核定位，`clean` 只代表未发现机械冲突，不代表已完成人工判读。如果不同来源实质矛盾、措辞跨行或属于译文，不依赖字面相同作科学判断。
