# 论文逻辑与论证审查单（EX01）

- 运行状态：`success`
- 体裁剖面：实证研究（量化）（inferred）
- 稿件判定：`unsound`（S1 12 / S2 4 / S3 4 / S4 4）
- 审查覆盖度：1.0（sufficient）
- 结果状态：通过 17 / 问题 24 / 待复核 0 / 未检查 0 / 不适用 0
- 策略版本：policy v1.0.0 (sha256 a2b89607886344f2…)

## 一、审查报告（逐条：位置 / 类型 / 严重度 / 依据 / 修改建议）

| 条目 | 审查面 | 维度 | 判断 | 类型 | 严重度 | 位置 | 依据（限值） | 修改建议 |
|---|---|---|---|---|---|---|---|---|
| Z1.1 | argument | Z1 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.2 | argument | Z1 | 错误 | 事实错误/逻辑错误 | S1 | §结论 | evidence_tier=2 vs met_tier_max=2 | 在结论句中加入限定语：把“适用于所有 X”改为“在本研究纳入的 X（n=…，单中心/条件…）中观察到”。 |
| Z1.3 | argument | Z1 | 建议 | 建议性意见 | S4 | §摘要 | evidence_tier=3 vs met_tier_max=2 | 给出被转述观点的出处与范围（“X 等（年份）在 Y 条件下报告了 Z”），并把作者自己的判断单独成句。 |
| Z1.4 | argument | Z1 | 通过 | 无 | none | §方法 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.5 | argument | Z1 | 通过 | 无 | none | §方法 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.1 | argument | Z2 | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.2 | citation | Z2 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.3 | statistics | Z2 | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.4 | citation | Z2 | 证据不足 | 证据不足（作者未报告） | S3 | §结论 | evidence_tier=2 vs met_tier_max=2 | 为“多项研究一致表明”给出至少两条可解析引用；若引用文献之间存在不一致，单独一句说明差异来源。 |
| Z2.5 | method | Z2 | 通过 | 无 | none | §方法 | evidence_tier=2 vs met_tier_max=2 |  |
| Z3.1 | argument | Z3 | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 在“因此”之前补一句保证（warrant）：说明从该前提推出该结论依据的是什么一般规则；若该规则有条件，把条件写出来。 |
| Z3.2 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S1 | §结论 | evidence_tier=2 vs met_tier_max=2 | 把量词降级为与证据相称的强度：“所有/均”→“在本样本中多数/部分”，并给出支持该量词的计数。 |
| Z3.3 | method | Z3 | 建议 | 建议性意见 | S4 | §讨论 | evidence_tier=2 vs met_tier_max=2 | 把因果动词改为关联表述，或补上因果识别的设计证据（随机化/工具变量/自然实验/时序证据）并说明剩余混杂。 |
| Z3.4 | argument | Z3 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z3.5 | argument | Z3 | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z3.6 | method | Z3 | 错误 | 事实错误/逻辑错误 | S1 | §结果 | evidence_tier=2 vs met_tier_max=2 | 增加一段替代解释讨论：列出至少一个竞争解释并说明为何不成立（或如何用敏感性分析检验）。 |
| Z3.7 | statistics | Z3 | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z4.1 | argument | Z4 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z4.2 | norm | Z4 | 错误 | 事实错误/逻辑错误 | S1 | §摘要 | evidence_tier=3 vs met_tier_max=2 | 让摘要的每个断言与正文完全一致：摘要不出现正文未支持的强度词（证明/首次/完全/所有）。 |
| Z4.3 | statistics | Z4 | 通过 | 无 | none | §方法 | evidence_tier=2 vs met_tier_max=2 |  |
| Z4.4 | fact | Z4 | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z4.5 | method | Z4 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把方法中声明的每个指标与结果中的对应数值一一对齐；缺失的在结果中显式标注未报告及原因。 |
| Z4.6 | norm | Z4 | 建议 | 建议性意见 | S4 | §结论 | evidence_tier=2 vs met_tier_max=2 | 把讨论中出现的新发现移回结果章节（或删除）；讨论只解释、不回填新证据。 |
| Z5.1 | argument | Z5 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把不可证伪的表述改写为可检验预测（“若 A 机制成立，则在 B 条件下应观察到 C”）。 |
| Z5.2 | norm | Z5 | 通过 | 无 | none | §结论 | evidence_tier=2 vs met_tier_max=2 |  |
| Z5.3 | fact | Z5 | 错误 | 事实错误/逻辑错误 | S1 | §结论 | evidence_tier=2 vs met_tier_max=2 | 按证据强度选择结论动词：观察性证据用“提示/相关”，实验证据才用“表明/支持”，并对“证明”类表述给出方法学依据。 |
| Z5.4 | argument | Z5 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把“见前文”改为准确编号（第 2.3 节 / 表 2）；为每条修订建议标注需要改动的最小句段位置。 |
| T-EQ.1 | argument | T | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| T-EQ.2 | argument | T | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| T-EQ.3 | argument | T | 通过 | 无 | none | §结果 | evidence_tier=2 vs met_tier_max=2 |  |
| Z4.3.L01 | statistics | Z4 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | pct_tolerance_pp=0.275 / recomputed=59.6154 | 让百分比与分子/分母同源：同一行的百分比一律由同一组 k/n 计算，并标出分母。 |
| Z4.3.L01#2 | statistics | Z4 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | pct_tolerance_pp=0.275 / recomputed=43.9655 | 让百分比与分子/分母同源：同一行的百分比一律由同一组 k/n 计算，并标出分母。 |
| Z3.1.L02 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | direction_conflict_flag=1.0 / recomputed={"sign": "negative" | 让方向词与估计量符号一致：同一比较的方向、符号与区间位置必须同源（必要时重复关键数字）。 |
| Z4.3.L03 | statistics | Z4 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | n_flow_abs_tolerance=0.0 / recomputed={"max_minus_min": 2, " | 统一全书的样本量口径：摘要、方法、结果中的总数必须是同一个数，分组计数不要写成总数。 |
| Z3.2.L04 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | quantifier_hit_min=1.0 / recomputed={"narrow_sample_cues": 4 | 把普适量词降级为与证据相称的表述（“在本样本中多数/部分”），并给出支持该量词的计数。 |
| Z2.2.L06 | citation | Z2 | 规范问题 | 规范问题 | S2 | materials/paper-fulltext.md | citation_unresolved_flag=1.0 / recomputed={"unresolved": [3] | 补齐可解析的参考文献条目：正文引用标记与条目一一对应；若为节选材料，请把参考文献表一并提供。 |
| Z4.1.L08 | argument | Z4 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | promise_delivery_gap_abs=0.0 / recomputed={"gap": 3} | 把引言承诺编号（Q1…Qn），并在结果中逐条交付；未交付的问题显式说明理由或移出承诺。 |
| Z3.4.L09 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S2 | materials/paper-fulltext.md | equivocation_pairs_min=1.0 / recomputed={"pairs": 1} | 为关键术语给出操作性定义并全文统一；若确有两种含义，分别命名（如统计显著 vs 实践显著）。 |
| Z4.3.L12 | statistics | Z4 | 错误 | 事实错误/逻辑错误 | S1 | materials/paper-fulltext.md | n_flow_abs_tolerance=0.0 / recomputed={"sum": 116, "differen | 分组样本量之和应与总数闭合；若差额为脱落/剔除，请在流程中写明去向。 |
| Z4.4.L13 | fact | Z4 | 错误 | 事实错误/逻辑错误 | S2 | materials/paper-fulltext.md | table_reference_missing_cap=1.0 / recomputed={"missing_count | 为每次图表引用给出准确编号，并确认材料中包含该图表标题；核对正文描述与图表一致。 |
| Z4.6.L14 | norm | Z4 | 建议 | 建议性意见 | S4 | materials/paper-fulltext.md | claim_token_overlap_min=0.34 / recomputed={"overlap": 0.1967 | 把结论段出现但结果段未报告的主张移回结果章节（或删除）；讨论只解释、不回填新证据。 |

### 严重度与缺陷性质对应（判定矩阵）

| finding_type | critical | standard |
|---|---|---|
| error | S1 | S2 |
| insufficient_evidence | S2 | S3 |
| norm_violation | S2 | S3 |
| advisory | S4 | S4 |
| pending_recheck | S2 | S3 |

### 每条判断的原文依据（verbatim + 定位校验）

| 条目 | 位置 | 层级 | 校验 | 原文片段 |
|---|---|---|---|---|
| Z1.1 | §引言 | 2 | verified | 本研究的目标是：（1）比较睡眠不足组与对照组空腹血糖的差异； |
| Z1.2 | §结论 | 2 | verified | 此外，我们还发现睡眠不足会降低胰岛素敏感性并导致体重增加，这一发现在基层人群中具有普遍适用价值。 |
| Z1.3 | §摘要 | 3 | verified | 背景：睡眠不足被广泛认为与代谢异常有关。方法：我们于 2024 年在本中心开展横断面调查，共纳入 120 名成年受试者，测量睡眠时长与空腹血糖。 |
| Z1.4 | §方法 | 2 | verified | 假设情形：如果我们把睡眠时长当作唯一的暴露变量，则观察到的差异应完全由睡眠时长解释。 |
| Z1.5 | §方法 | 2 | verified | 为便于讨论，这里给出该思想实验，它不构成实证结论。 |
| Z2.1 | §结果 | 2 | verified | 睡眠不足组空腹血糖均值 5.9 mmol/L，对照组 5.4 mmol/L，差值 0.5 mmol/L（95% CI 0.05–0.95）。 |
| Z2.2 | §引言 | 2 | verified | 前人研究表明睡眠时长与糖代谢指标相关[3]。目前尚不清楚在本中心人群中睡眠时长与空腹血糖的关系。 |
| Z2.3 | §结果 | 2 | verified | 差异有统计学意义（P=0.03）。睡眠不足组的异常血糖比例为 31/52（48.1%）； |
| Z2.4 | §结论 | 2 | verified | 此外，我们还发现睡眠不足会降低胰岛素敏感性并导致体重增加，这一发现在基层人群中具有普遍适用价值。 |
| Z2.5 | §方法 | 2 | verified | 睡眠时长由自报问卷获得，分为睡眠不足组（<6 小时）与对照组（≥6 小时）。 |
| Z3.1 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z3.2 | §结论 | 2 | verified | 所有患者均应从每晚 8 小时睡眠开始。 |
| Z3.3 | §讨论 | 2 | verified | 前人研究报告睡眠不足导致血糖升高，但该结论来自观察性设计，仍需随机对照试验确认。 |
| Z3.4 | §引言 | 2 | verified | 本文所称“显著”指统计学显著（P<0.05）。 |
| Z3.5 | §结果 | 2 | verified | 表 1 给出基线特征，图 1 给出血糖分布，表 3 给出敏感性分析结果。 |
| Z3.6 | §结果 | 2 | verified | 此外，睡眠不足组的体重指数高于对照组（P=0.32），差异有统计学意义，说明体重指数是唯一的原因。 |
| Z3.7 | §结果 | 2 | verified | 差异有统计学意义（P=0.03）。睡眠不足组的异常血糖比例为 31/52（48.1%）； |
| Z4.1 | §引言 | 2 | verified | 本研究的目标是：（1）比较睡眠不足组与对照组空腹血糖的差异； |
| Z4.2 | §摘要 | 3 | verified | 背景：睡眠不足被广泛认为与代谢异常有关。方法：我们于 2024 年在本中心开展横断面调查，共纳入 120 名成年受试者，测量睡眠时长与空腹血糖。结果：睡眠不足组的空腹血糖显著高于对照组（P=0.03）。多项研究一致表明睡眠不足是代谢风险升高的关键原因。结论：所有成年人均应把睡眠时长延长至 8 小时以 |
| Z4.3 | §方法 | 2 | verified | 本研究为单中心横断面调查，采用方便抽样，于 2024 年 1 月至 3 月在本地一家体检中心招募受试者，共纳入 118 例自愿参与者（n=118）。 |
| Z4.4 | §结果 | 2 | verified | 表 1 给出基线特征，图 1 给出血糖分布，表 3 给出敏感性分析结果。 |
| Z4.5 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z4.6 | §结论 | 2 | verified | 此外，我们还发现睡眠不足会降低胰岛素敏感性并导致体重增加，这一发现在基层人群中具有普遍适用价值。 |
| Z5.1 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z5.2 | §结论 | 2 | verified | 本研究存在局限：为单中心横断面设计，不能推断因果，且未测量体力活动等混杂因素。 |
| Z5.3 | §结论 | 2 | verified | 充分证明延长睡眠可以改善代谢健康。本研究存在局限：为单中心横断面设计，不能推断因果，且未测量体力活动等混杂因素。 |
| Z5.4 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| T-EQ.1 | §结果 | 2 | verified | 在多因素模型中，睡眠不足使空腹血糖升高的回归系数 β=-0.41（P=0.04）。 |
| T-EQ.2 | §结果 | 2 | verified | 表 1 给出基线特征，图 1 给出血糖分布，表 3 给出敏感性分析结果。 |
| T-EQ.3 | §结果 | 2 | verified | 表 1 给出基线特征，图 1 给出血糖分布，表 3 给出敏感性分析结果。 |
| Z4.3.L01 | materials/paper-fulltext.md | 2 | verified | 睡眠不足组的异常血糖比例为 31/52（48.1%）； |
| Z4.3.L01#2 | materials/paper-fulltext.md | 2 | verified | 两组合计异常血糖比例为 51/116（40.5%）。 |
| Z3.1.L02 | materials/paper-fulltext.md | 2 | verified | 在多因素模型中，睡眠不足使空腹血糖升高的回归系数 β=-0.41（P=0.04）。 |
| Z4.3.L03 | materials/paper-fulltext.md | 2 | verified | 方法：我们于 2024 年在本中心开展横断面调查，共纳入 120 名成年受试者，测量睡眠时长与空腹血糖。 |
| Z3.2.L04 | materials/paper-fulltext.md | 2 | verified | 结论：所有成年人均应把睡眠时长延长至 8 小时以上，本研究证明延长睡眠可以降低代谢风险。 |
| Z2.2.L06 | materials/paper-fulltext.md | 2 | not_found | 正文引用标记 [3] 在参考文献表中无对应条目 |
| Z4.1.L08 | materials/paper-fulltext.md | 2 | verified | 本研究的目标是：（1）比较睡眠不足组与对照组空腹血糖的差异；（2）检验睡眠时长与胰岛素抵抗指数的相关性；（3）评估干预睡眠时长后代谢风险的变化。本文所称“显著”指统计学显著（P<0.05）。  ## 方法  本研究为单中心横断面调查，采用方便抽样，于 2024 年 1 月至 3 月在本地一家体检中心 |
| Z3.4.L09 | materials/paper-fulltext.md | 2 | verified | 结果：睡眠不足组的空腹血糖显著高于对照组（P=0.03）。 |
| Z4.3.L12 | materials/paper-fulltext.md | 2 | verified | 睡眠不足组 52 例，对照组 64 例。 |
| Z4.4.L13 | materials/paper-fulltext.md | 2 | verified | 表 1 给出基线特征，图 1 给出血糖分布，表 3 给出敏感性分析结果。 |
| Z4.6.L14 | materials/paper-fulltext.md | 2 | verified | ## 结论  睡眠时长与空腹血糖相关。在 116 名受试者中，异常血糖比例为 40.5%。结论：睡眠不足与糖代谢异常相关（P<0.05）。此外，我们还发现睡眠不足会降低胰岛素敏感性并导致体重增加，这一发现在基层人群中具有普遍适用价值。充分证明延长睡眠可以改善代谢健康。本研究存在局限：为单中心横断面设 |

## 二、确定性论证复算（量词/方向/引用/承诺/术语/口径）

- 复算条目 29：consistent 2 / conflict 12 / note 15 / unverifiable 0

| 检查 | 类型 | 状态 | 观测值 | 复算值 | 限值 | 位置 |
|---|---|---|---|---|---|---|
| L01 | percent_of_count | conflict | {'k': 31, 'n': 52, 'percent': 48.1} | 59.6154 | pct_tolerance_pp=0.275 | materials/paper-fulltext.md |
| L01 | percent_of_count | consistent | {'k': 20, 'n': 64, 'percent': 31.3} | 31.25 | pct_tolerance_pp=0.275 | materials/paper-fulltext.md |
| L01 | percent_of_count | conflict | {'k': 51, 'n': 116, 'percent': 40.5} | 43.9655 | pct_tolerance_pp=0.275 | materials/paper-fulltext.md |
| L02 | direction_conflict | conflict | {'estimate': -0.41, 'direction_word': '升高'} | {'sign': 'negative'} | direction_conflict_flag=1.0 | materials/paper-fulltext.md |
| L03 | cross_section_number | conflict | {'摘要': 120, '方法': 118} | {'max_minus_min': 2, 'expected': 0} | n_flow_abs_tolerance=0.0 | materials/paper-fulltext.md |
| L04 | quantifier_scope | conflict | {'universal_claim': '结论：所有成年人均应把睡眠时长延长至 8 小时以上，本研究证明延长睡 | {'narrow_sample_cues': 4, 'limited_evidence_cues': 0} | quantifier_hit_min=1.0 | materials/paper-fulltext.md |
| L05 | causal_from_observational | note | {'causal_verb': '导致', 'design_cue': '横断面', 'randomizati | {'design': 'observational', 'randomization_absent': Tru | causal_from_observational_flag=1.0 | materials/paper-fulltext.md |
| L06 | citation_resolvable | conflict | {'markers': [1, 2, 3, 4], 'reference_numbers': [1, 2, 4 | {'unresolved': [3]} | citation_unresolved_flag=1.0 | materials/paper-fulltext.md |
| L06 | universal_citation_claim | note | {'claim': '多项研究一致表明睡眠不足是代谢风险升高的关键原因。', 'citation_marker | {'required': 2} | universal_citation_count_min=2 | materials/paper-fulltext.md |
| L07 | significance_consistency | consistent | {'p_text': 'P=0.03', 'claim': '显著高于', 'claimed_signific | {'significant_by_alpha': True, 'alpha': 0.05} | p_tolerance=0.0015 | materials/paper-fulltext.md |
| L07 | significance_consistency | note | {'p_text': 'P<0.05', 'claim': '统计学显著'} | {'alpha': 0.05, 'boundary': True} | p_tolerance=0.0015 | materials/paper-fulltext.md |
| L07 | significance_consistency | conflict | {'p_text': 'P=0.32', 'claim': '有统计学意义', 'claimed_signif | {'significant_by_alpha': False, 'alpha': 0.05} | p_tolerance=0.0015 | materials/paper-fulltext.md |
| L08 | promise_delivery | conflict | {'enumerated_promises': 5, 'delivered_markers': 2} | {'gap': 3} | promise_delivery_gap_abs=0.0 | materials/paper-fulltext.md |
| L09 | equivocation | conflict | {'term': '显著', 'sense_a': '统计学显著（P<α）', 'sense_a_sectio | {'pairs': 1} | equivocation_pairs_min=1.0 | materials/paper-fulltext.md |
| L09 | equivocation | note | {'term': '风险', 'sense_a_hits': 0, 'sense_b_hits': 0} | None | equivocation_pairs_min=1.0 | materials/paper-fulltext.md |
| L10 | unit_pair | note | None | None | unit_pair_rel_tolerance=0.1 | materials/paper-fulltext.md |
| L11 | percent_sum | note | None | None | pct_tolerance_pp=1.1 | materials/paper-fulltext.md |
| L12 | n_flow | conflict | {'groups': [52, 64], 'total': 120} | {'sum': 116, 'difference': 4} | n_flow_abs_tolerance=0.0 | materials/paper-fulltext.md |
| L13 | table_reference | conflict | {'missing': ['table 3'], 'captions': ['figure 1', 'tabl | {'missing_count': 1} | table_reference_missing_cap=1.0 | materials/paper-fulltext.md |
| L14 | conclusion_novelty | conflict | {'conclusion_tokens': 122, 'shared': 24} | {'overlap': 0.1967} | claim_token_overlap_min=0.34 | materials/paper-fulltext.md |
| L02 | direction_conflict | note | None | None | direction_conflict_flag=1.0 | input.json |
| L03 | cross_section_number | note | None | None | n_flow_abs_tolerance=0.0 | input.json |
| L04 | quantifier_scope | note | None | None | quantifier_hit_min=1.0 | input.json |
| L05 | causal_from_observational | note | None | None | causal_from_observational_flag=1.0 | input.json |
| L06 | citation_resolvable | note | {'markers': 0} | None | citation_unresolved_flag=1.0 | input.json |
| L08 | promise_delivery | note | None | None | promise_delivery_gap_abs=0.0 | input.json |
| L12 | n_flow | note | {'groups': [], 'totals': []} | None | n_flow_abs_tolerance=0.0 | input.json |
| L13 | table_reference | note | {'references': 0} | None | table_reference_missing_cap=1.0 | input.json |
| L14 | conclusion_novelty | note | None | None | claim_token_overlap_min=0.34 | input.json |

## 三、论证链抽取（claim ← warrant ← premise ← evidence）

- 链数：1；声音分布：{"author_claim": 52, "cited_view": 4, "assumed_scenario": 3, "quoted_material": 5}；节点计数：{"evidence": 19, "claim": 1, "premise": 3, "qualifier": 1, "rebuttal": 1}

| 链 | 主张（verbatim） | 缺失环节 | 位置 |
|---|---|---|---|
| 4 | 结论：所有成年人均应把睡眠时长延长至 8 小时以上，本研究证明延长睡眠可以降低代谢风险。 | warrant, premise | §摘要 |

## 四、依据与边界（错误 / 证据不足 / 规范问题 / 建议 / 待复核 / 未检查 / 不适用）

| 类别 | 说明 | 计数 |
|---|---|---|
| error | 有正向证据的可判定错误 | 14 |
| insufficient_evidence | 作者未报告（证据不足） | 5 |
| norm_violation | 规范问题（有证据） | 1 |
| advisory | 建议性意见 | 4 |
| pending_recheck | 待复核（材料不足以确认） | 0 |
| not_checked | 未检查（材料未提供或不可解析） | 0 |
| not_applicable | 不适用（题目声明超出范围/体裁不适用） | 0 |

材料深度：`full_text`

### 待复核队列（有片段但不足以判定，严重度为'若确认后'）

| 条目 | 位置 | 若确认后严重度 | 原因 |
|---|---|---|---|

### 未检查队列（材料未提供或不可解析）

| 条目 | 原因 |
|---|---|

## 五、结果状态与不确定性与人工复核

- 通过 17 ｜ 问题 24 ｜ 待复核 0 ｜ 未检查 0 ｜ 不适用 0

| ID | 范围 | 原因 | 影响 | 需要的证据/动作 |
|---|---|---|---|---|
| U001 | genre | 体裁剖面由材料用词推断，未发现显式声明；体裁特有检查点按推断执行。 | 体裁归类为推断值，体裁特有检查点可能不完整。 | 由正文声明确认体裁后重跑。 |

> 待复核 / 未检查是评分输出，不是拒答：条目照常列出、只降 coverage、进复核队列。
> 每个 evidence.quote 都是材料文件的原文切片，并由 `evidence_check.py` 独立复检定位。
> 本审查单中的所有数字由 `argument_audit.py` 复算，脚本恒 exit 0，无任何拒答开关。
