# 论文逻辑与论证审查单（EX03）

- 运行状态：`success`
- 体裁剖面：理论/概念论文（inferred）
- 稿件判定：`unsound`（S1 1 / S2 6 / S3 5 / S4 0）
- 审查覆盖度：0.9615（sufficient）
- 结果状态：通过 13 / 问题 12 / 待复核 1 / 未检查 0 / 不适用 4
- 策略版本：policy v1.0.0 (sha256 a2b89607886344f2…)

## 一、审查报告（逐条：位置 / 类型 / 严重度 / 依据 / 修改建议）

| 条目 | 审查面 | 维度 | 判断 | 类型 | 严重度 | 位置 | 依据（限值） | 修改建议 |
|---|---|---|---|---|---|---|---|---|
| Z1.1 | argument | Z1 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.2 | argument | Z1 | 通过 | 无 | none | §框架的推导 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.3 | argument | Z1 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.4 | argument | Z1 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z1.5 | argument | Z1 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.1 | argument | Z2 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.2 | citation | Z2 | 通过 | 无 | none | §引言 | evidence_tier=2 vs met_tier_max=2 |  |
| Z2.3 | statistics | Z2 | 不适用 | 无 | none | — | 按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3  |  |
| Z2.4 | citation | Z2 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 为“多项研究一致表明”给出至少两条可解析引用；若引用文献之间存在不一致，单独一句说明差异来源。 |
| Z2.5 | method | Z2 | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把断言强度降到设计允许的上限：观察性设计用“与…相关/提示”，并在结论后加一句该设计的推断上限。 |
| Z3.1 | argument | Z3 | 通过 | 无 | none | §讨论 | evidence_tier=2 vs met_tier_max=2 |  |
| Z3.2 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S1 | §摘要 | evidence_tier=3 vs met_tier_max=2 | 把量词降级为与证据相称的强度：“所有/均”→“在本样本中多数/部分”，并给出支持该量词的计数。 |
| Z3.3 | method | Z3 | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把因果动词改为关联表述，或补上因果识别的设计证据（随机化/工具变量/自然实验/时序证据）并说明剩余混杂。 |
| Z3.4 | argument | Z3 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 为关键术语给出操作性定义并全文统一；若确实存在两种含义，分别命名（如“统计显著”与“实践显著”）。 |
| Z3.5 | argument | Z3 | 错误 | 事实错误/逻辑错误 | S2 | §讨论 | evidence_tier=2 vs met_tier_max=2 | 为结论补充一条独立于结论本身的证据，或把该段落改写为“已知 X 条件的独立来源为 …”。 |
| Z3.6 | method | Z3 | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 增加一段替代解释讨论：列出至少一个竞争解释并说明为何不成立（或如何用敏感性分析检验）。 |
| Z3.7 | statistics | Z3 | 不适用 | 无 | none | — | 按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3  |  |
| Z4.1 | argument | Z4 | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把引言承诺编号（Q1…Qn），并在方法与结果中逐条对应；对未交付的问题显式说明理由或移出承诺。 |
| Z4.2 | norm | Z4 | 待复核 | 待复核（不足以判断） | S2（待确认） | §摘要 | evidence_tier=3 vs met_tier_max=2 | 让摘要的每个断言与正文完全一致：摘要不出现正文未支持的强度词（证明/首次/完全/所有）。 |
| Z4.3 | statistics | Z4 | 不适用 | 无 | none | — | 按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3  |  |
| Z4.4 | fact | Z4 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 为每次图表引用给出准确编号，并核对正文描述的方向、数值与图表一致。 |
| Z4.5 | method | Z4 | 不适用 | 无 | none | — | 按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.2  |  |
| Z4.6 | norm | Z4 | 通过 | 无 | none | §讨论 | evidence_tier=2 vs met_tier_max=2 |  |
| Z5.1 | argument | Z5 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把不可证伪的表述改写为可检验预测（“若 A 机制成立，则在 B 条件下应观察到 C”）。 |
| Z5.2 | norm | Z5 | 通过 | 无 | none | §讨论 | evidence_tier=2 vs met_tier_max=2 |  |
| Z5.3 | fact | Z5 | 通过 | 无 | none | §框架的推导 | evidence_tier=2 vs met_tier_max=2 |  |
| Z5.4 | argument | Z5 | 证据不足 | 证据不足（作者未报告） | S3 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把“见前文”改为准确编号（第 2.3 节 / 表 2）；为每条修订建议标注需要改动的最小句段位置。 |
| T-TH.1 | argument | T | 证据不足 | 证据不足（作者未报告） | S2 | — | 未检出该检查点所需的证据类别（finding_type=insufficient_evidence） | 把理论推演依赖的前提逐条编号列出，并说明每条前提的来源或理由。 |
| T-TH.2 | argument | T | 通过 | 无 | none | §框架的推导 | evidence_tier=2 vs met_tier_max=2 |  |
| T-TH.3 | argument | T | 通过 | 无 | none | §命题的可检验性 | evidence_tier=2 vs met_tier_max=2 |  |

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
| Z1.1 | §引言 | 2 | verified | 本文提出三个命题。为便于讨论，我们假设协调成本是可观测的。 |
| Z1.2 | §框架的推导 | 2 | verified | 这些变量在本文中被视为边界条件，而不是被排除的干扰因素。 |
| Z1.3 | §引言 | 2 | verified | 已有研究多关注个体层面的知识共享[1]。本理论框架试图回答一个被忽视的问题：组织层面的知识共享如何转化为团队创新绩效。 |
| Z1.4 | §引言 | 2 | verified | 为便于讨论，我们假设协调成本是可观测的。上述假设情形只是推演起点，不构成实证结论。 |
| Z1.5 | §引言 | 2 | verified | 为便于讨论，我们假设协调成本是可观测的。上述假设情形只是推演起点，不构成实证结论。 |
| Z2.1 | §引言 | 2 | verified | 已有研究多关注个体层面的知识共享[1]。本理论框架试图回答一个被忽视的问题：组织层面的知识共享如何转化为团队创新绩效。 |
| Z2.2 | §引言 | 2 | verified | 已有研究多关注个体层面的知识共享[1]。本理论框架试图回答一个被忽视的问题：组织层面的知识共享如何转化为团队创新绩效。 |
| Z2.3 | — | — | 不适用 | **按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3 覆盖（规则 A10）。** |
| Z2.4 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z2.5 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z3.1 | §讨论 | 2 | verified | 由于知识共享是创新的核心，因此创新绩效的提升就是知识共享的提升。 |
| Z3.2 | §摘要 | 3 | verified | 我们认为知识共享通过降低协调成本提升创新绩效，并且该机制在所有类型的研发团队中均成立。 |
| Z3.3 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z3.4 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z3.5 | §讨论 | 2 | verified | 由于知识共享是创新的核心，因此创新绩效的提升就是知识共享的提升。 |
| Z3.6 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z3.7 | — | — | 不适用 | **按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3 覆盖（规则 A10）。** |
| Z4.1 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z4.2 | §摘要 | 3 | verified | 本文提出一个关于团队知识共享与创新绩效的理论框架。 |
| Z4.3 | — | — | 不适用 | **按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.3 覆盖（规则 A10）。** |
| Z4.4 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z4.5 | — | — | 不适用 | **按体裁剖面 theoretical_conceptual 该关切在方法学/结构上不适用；由体裁特有检查点 T-TH.2 覆盖（规则 A10）。** |
| Z4.6 | §讨论 | 2 | verified | 本文构建的框架与既有研究不同之处在于强调组织层面。 |
| Z5.1 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| Z5.2 | §讨论 | 2 | verified | 本文的局限在于尚未进行实证检验，未来需要用面板数据检验三个命题。 |
| Z5.3 | §框架的推导 | 2 | verified | 资源冗余、任务不确定性以及团队规模都可能改变该机制的强度。 |
| Z5.4 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| T-TH.1 | — | — | 证据不足 | **本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。** |
| T-TH.2 | §框架的推导 | 2 | verified | 这些变量在本文中被视为边界条件，而不是被排除的干扰因素。 |
| T-TH.3 | §命题的可检验性 | 2 | verified | 命题 1 与命题 2 各自给出一个可观察预测：协调成本应随知识共享水平上升而下降； |

## 二、确定性论证复算（量词/方向/引用/承诺/术语/口径）

- 复算条目 15：consistent 0 / conflict 0 / note 15 / unverifiable 0

| 检查 | 类型 | 状态 | 观测值 | 复算值 | 限值 | 位置 |
|---|---|---|---|---|---|---|
| L02 | direction_conflict | note | None | None | direction_conflict_flag=1.0 | materials/paper-fulltext.md |
| L03 | cross_section_number | note | None | None | n_flow_abs_tolerance=0.0 | materials/paper-fulltext.md |
| L04 | quantifier_scope | note | {'universal_claim': '我们认为知识共享通过降低协调成本提升创新绩效，并且该机制在所有类型的 | {'limited_evidence_cues': 3} | quantifier_hit_min=1.0 | materials/paper-fulltext.md |
| L05 | causal_from_observational | note | None | None | causal_from_observational_flag=1.0 | materials/paper-fulltext.md |
| L06 | citation_resolvable | note | {'markers': 3} | None | citation_unresolved_flag=1.0 | materials/paper-fulltext.md |
| L07 | significance_consistency | note | None | None | p_tolerance=0.0015 | materials/paper-fulltext.md |
| L08 | promise_delivery | note | None | None | promise_delivery_gap_abs=0.0 | materials/paper-fulltext.md |
| L09 | equivocation | note | {'term': '有效', 'sense_a_hits': 0, 'sense_b_hits': 0} | None | equivocation_pairs_min=1.0 | materials/paper-fulltext.md |
| L10 | unit_pair | note | None | None | unit_pair_rel_tolerance=0.1 | materials/paper-fulltext.md |
| L11 | percent_sum | note | None | None | pct_tolerance_pp=1.1 | materials/paper-fulltext.md |
| L12 | n_flow | note | {'groups': [], 'totals': []} | None | n_flow_abs_tolerance=0.0 | materials/paper-fulltext.md |
| L13 | table_reference | note | {'references': 0} | None | table_reference_missing_cap=1.0 | materials/paper-fulltext.md |
| L14 | conclusion_novelty | note | None | None | claim_token_overlap_min=0.34 | materials/paper-fulltext.md |
| L06 | citation_resolvable | note | {'markers': 0} | None | citation_unresolved_flag=1.0 | input.json |
| L09 | equivocation | note | None | None | equivocation_pairs_min=1.0 | input.json |

## 三、论证链抽取（claim ← warrant ← premise ← evidence）

- 链数：6；声音分布：{"author_claim": 39, "cited_view": 5, "assumed_scenario": 6, "quoted_material": 5}；节点计数：{"claim": 6, "evidence": 3, "premise": 6, "qualifier": 1, "warrant": 1}

| 链 | 主张（verbatim） | 缺失环节 | 位置 |
|---|---|---|---|
| 0 | 本文提出一个关于团队知识共享与创新绩效的理论框架。 | warrant, premise, evidence | §摘要 |
| 1 | 我们认为知识共享通过降低协调成本提升创新绩效，并且该机制在所有类型的研发团队中均成立。 | warrant, premise, evidence | §摘要 |
| 2 | 由于该机制是团队创新的核心，因此知识共享的提升就是创新绩效的提升。 | warrant, premise, evidence | §摘要 |
| 5 | 本文提出三个命题。 | warrant, premise | §引言 |
| 34 | 由于知识共享是创新的核心，因此创新绩效的提升就是知识共享的提升。 | warrant, premise, evidence | §讨论 |
| 39 | 本文提出并论证了知识共享影响创新绩效的理论框架。 | warrant, premise, evidence | §结论 |

## 四、依据与边界（错误 / 证据不足 / 规范问题 / 建议 / 待复核 / 未检查 / 不适用）

| 类别 | 说明 | 计数 |
|---|---|---|
| error | 有正向证据的可判定错误 | 2 |
| insufficient_evidence | 作者未报告（证据不足） | 10 |
| norm_violation | 规范问题（有证据） | 0 |
| advisory | 建议性意见 | 0 |
| pending_recheck | 待复核（材料不足以确认） | 1 |
| not_checked | 未检查（材料未提供或不可解析） | 0 |
| not_applicable | 不适用（题目声明超出范围/体裁不适用） | 4 |

材料深度：`full_text`

### 待复核队列（有片段但不足以判定，严重度为'若确认后'）

| 条目 | 位置 | 若确认后严重度 | 原因 |
|---|---|---|---|
| Z4.2 | §摘要 | S2 | 证据只位于 §摘要（层级 3 > met_tier_max=2），不足以判定，进入待复核。 |

### 未检查队列（材料未提供或不可解析）

| 条目 | 原因 |
|---|---|

## 五、结果状态与不确定性与人工复核

- 通过 13 ｜ 问题 12 ｜ 待复核 1 ｜ 未检查 0 ｜ 不适用 4

| ID | 范围 | 原因 | 影响 | 需要的证据/动作 |
|---|---|---|---|---|
| U001 | Z4.2 | 证据只位于 §摘要（层级 3 > met_tier_max=2），不足以判定，进入待复核。 | 该检查点未计入可判定条目；等级由可判定检查点支撑。 | 补充可定位的全文/表格/被引文献证据后重跑，或在人工复核中裁决。 |
| U002 | genre | 体裁剖面由材料用词推断，未发现显式声明；体裁特有检查点按推断执行。 | 体裁归类为推断值，体裁特有检查点可能不完整。 | 由正文声明确认体裁后重跑。 |

> 待复核 / 未检查是评分输出，不是拒答：条目照常列出、只降 coverage、进复核队列。
> 每个 evidence.quote 都是材料文件的原文切片，并由 `evidence_check.py` 独立复检定位。
> 本审查单中的所有数字由 `argument_audit.py` 复算，脚本恒 exit 0，无任何拒答开关。
