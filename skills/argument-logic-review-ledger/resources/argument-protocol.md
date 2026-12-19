# 论证审查协议（argument-protocol）

本文件是 `SKILL.md` 的判据展开：逐规则流程、公开阈值、证据优先级、四态语义、确定性算法与
容差推导、第二复核者流程、误判对照表、EX01 走查与自查清单。所有常量都出自
`resources/argument-review-policy.json`（**唯一常量源**，`single_source_of_constants: true`）；
本文件里的数字只是它的镜像，若两者不一致，以 policy 为准并视为需要修的漂移。

**只读真实文件**：一切判断只以 case.json、task.md 与它们指名的材料为事实依据。

## 1. 逐规则流程（18 条，A01–A18）

| ID | 规则 | 落地位置 |
|---|---|---|
| A01 | 只以 case.json、task.md 与它们指名的材料为事实依据；读真实文件 | `argument_ledger.py inventory/read_text` |
| A02 | "原文未报告"= `insufficient_evidence`，不是 `error` | `judge_item` 最后分支 |
| A03 | 严重度只能由 `severity_matrix[finding_type][criticality]` 推导 | `severity_grade.severity_for` |
| A04 | 每条判断必须带 locator + verbatim quote | `build_row.evidence` |
| A05 | 片段 `not_found` / `misplaced` → 该行封顶 `pending_recheck` | `build_row` 片段校验分支 |
| A06 | 材料未提供/不可解析 = `not_checked`（≠ 作者未报告） | `judge_item` 深度分支 |
| A07 | 解析失败记 `unverifiable`，绝不判 `conflict` | `argument_audit._unverifiable` |
| A08 | 同输入重复运行逐字节一致 | `self_test.determinism_byte_identical` |
| A09 | 材料缺失升级运行状态为 `partial`，不推断内容 | `build` 末尾 status 判定 |
| A10 | 不适用条目离开分母并写明由谁覆盖 | `genre_applicability` |
| A11 | 声音守卫：非 `author_claim` 不判作者缺陷 | `argument_ledger.quote_voice` / `argument_audit.guarded` |
| A12 | 对照守卫：显式比较框架内的"矛盾"只记 advisory | `argument_ledger.has_contrast_frame` |
| A13 | 材料守卫：外部文献不在材料内 → `pending_recheck` | `Z2.2` / `F07` 处置 |
| A14 | 合规限定不得当缺陷；不以条数论质量 | `Z1.2` 通过语义 + `finding_index` |
| A15 | 不做查重/不端判定；转引只记 `norm_violation` | `Z2.2D1` |
| A16 | 不做润色/翻译/投稿决策；语言意见不进 findings | `out_of_scope` + `limits_zh` |
| A17 | 探针零命中 ≠ 通过；弃权进复核队列并公开 coverage | `review_completeness` |
| A18 | 同一主张两个来源：更高更可提升才取代，否则并列 | `build` alternatives 分支 |

## 2. 公开阈值表（镜像 policy.thresholds）

| 键 | 值 | 用途 |
|---|---|---|
| `quote_min_chars` | 12 | 短于此长度的片段记 `unverifiable`（无法定位校验） |
| `quote_max_chars` | 300 | 单条引用片段上限 |
| `met_tier_max` | 2 | 判 `checked_pass` 所需的最高证据层级 |
| `abstract_only_tier` / `metadata_only_tier` | 3 / 4 | 层级封顶语义 |
| `full_text_min_chars` | 1200 | 判定"全文到手"的最小可读字符数（否则按节选处理） |
| `pct_tolerance_pp` | 0.55 | L01/L11 百分比容差（百分点） |
| `p_tolerance` | 0.0015 | L07 P 值与 α 的边界容差 |
| `n_flow_abs_tolerance` | 0.0 | L03/L12 计数零容差 |
| `quantifier_hit_min` | 1 | L04 至少一个普适量词命中才判定 |
| `unit_pair_rel_tolerance` | 0.10 | L10 双单位换算相对偏差 |
| `claim_token_overlap_min` | 0.34 | L14 结论段实词在结果段的覆盖率下限 |
| `circular_overlap_min` | 0.55 | F02 循环论证的实词重叠阈值 |
| `universal_citation_count_min` | 2 | "多项研究一致表明"所需的最小引用标记数 |
| `alpha_default` | 0.05 | L07 判定显著性的默认 α |
| `dimension_coverage_floor` / `overall_coverage_min` | 0.50 / 0.50 | 分级阈值 |
| `max_files` / `max_file_bytes` / `max_total_bytes` | 50 / 500000 / 2000000 | 包体限制 |

## 3. 证据优先级与层级（tier 由片段实际所在位置决定）

同一层级内按 **方法 > 结果 > 讨论 > 摘要 > 标题** 排序（`section_rank`）；探针命中按
`(tier, section_rank, document_position)` 取第一条，因此一条判断引用的是**最强可用位置**。

| Tier | 位置 | 可否支撑 `checked_pass` |
|---|---|---|
| 1 | 表格/图/附录数据 | 可 |
| 2 | 正文句子（方法/结果/讨论/引言） | 可 |
| 3 | 摘要 | 否（只能 `pending_recheck`） |
| 4 | 题录/注册/元数据 | 否 |
| 5 | 仅文件名或"见补充材料" | 否 |

片段校验四态：`verified`（在被引范围内找到）/ `misplaced`（文件里有但不在被引位置）/
`not_found`（文件里没有）/ `unverifiable`（空片段、太短、无可读文本）。
跨章节边界的**连续**切片由 `locate_span()` 定位到最长共享前缀所在块，避免把真实的跨节引用误判为
`not_found`。

## 4. 四态语义（题面的核心要求）

| 判断 | 含义 | 记什么 | 是否进复核队列 |
|---|---|---|---|
| `error` | 有正向反驳证据 | locator + verbatim quote + 确定性复算 | 否（已判定） |
| `insufficient_evidence` | 作者没有报告该类别 | `absence_check`（搜过的探针清单、命中数） | 否（是作者的缺口） |
| `not_checked` | 未检查：材料没给我们（缺页/扫描/节选） | 缺失路径/解析质量 | 是 |
| `pending_recheck` | 待复核：有片段但不足以判定 | 片段 + 若确认后的严重度（`severity_confirmed=false`） | 是 |

**不允许**出现的行为：把 `not_checked` 写成 `insufficient_evidence`；把 `pending_recheck` 直接当结论；
在没有片段的情况下写出 `error` 行（`result_check.py` 会点名）。

状态用词固定为：通过 / 问题 / 待复核 / 未检查 / 不适用（与 `result.run_status` 一一对应）。

## 5. 确定性算法与容差推导

- **L01/L11 百分比**：`calc = k/n*100`；容差 = `pct_tolerance_pp`，当印刷百分比没有小数位时减半
  （避免整位印刷造成的假冲突）。L11 只在含"分别/占比/构成/合计"等分布线索的段上求和，
  且跳过含 P 值或 CI 的段落。
- **L07 显著性**：同句（句界为 `。；！？\n`）内必须同时出现 P 值与显著性表述才判定；
  由 `op` 与 `α` 推 `significant_by_alpha`，与文中"有/无统计学意义"比对；
  与 α 的距离 ≤ `p_tolerance` 时记 note 弃权。
- **L04 量词范围**：普适量词须出现在**结论型句子**（含 表明/说明/证明/因此/综上/可见/提示/结论/本文
  /本研究，或位于摘要/结论/讨论章节）才作数；随后要求材料里存在窄样本线索
  （单中心/小样本/方便抽样/大学生/…）才判 conflict，否则记 note。
- **L05 因果-设计**：因果动词命中 + 观察性设计线索命中 + 无随机化线索（排除"仍需随机对照试验"
  这类**未来建议**措辞）→ conflict；有随机化线索且无观察性线索 → consistent。
- **L06 引用**：`[n]` 标记集合与参考文献条目编号集合求差；无参考文献表 → note；作者-年份标记与
  条目姓氏比对。第二层只用 `universal_citation_count_min` 判"普适引用句的相邻标记数不足"，
  结论写 note（不足不等于错）。
- **L09 术语歧义**：术语必须在材料中出现；对每对含义线索各要求命中一次；若两处位于**不同章节**
  且全文无区分句（不等同/不等于/区分/≠/…）才判 conflict。
- **L12 样本量**：分组计数（"…组 N 例"）求和与报告总数比较，零容差；不把 `n=` 的**分组内**计数当作
  总数（那会造成假冲突）。
- **L13 图表引用**：正文编号集合 − 标题/图注编号集合；材料无任何标题时记 note（节选不判缺陷）。
- **L14 结论新颖度**：结论段实词集合与结果段实词集合的覆盖率 = |交集|/|结论段|，
  低于 `claim_token_overlap_min` 记 advisory（"讨论回填了新证据"）。

## 6. 声音分类与三道守卫

声音由 `voice_guard.voices` 的线索表判定，顺序即优先级：`author_claim` → `cited_view` →
`assumed_scenario` → `quoted_material` → `hypothetical`（未命中任何线索记为 `author_claim`，
因为默认作者是本位）。

- **A11 声音守卫**：命中句的 voice ≠ `author_claim` 时，`error`/`insufficient_evidence`/
  `norm_violation` 一律降级为 `advisory`（探针层，行内记 `misjudgement_guard`）或 `note`
  （确定性层，行内记 `guarded_by="A11"`）。
- **A12 对照守卫**：只有句子**同时**带有矛盾线索（然而/但/相反/不一致）与对照线索
  （对照组/相比/分别/一方面/基线）时才降级，避免把"提到对照组"当成挡箭牌。
- **A13 材料守卫**：判定需要外部文献原文而材料未附时，只能 `pending_recheck`。

## 7. 第二复核者流程（`review_workbench.py`）

1. 复核者 B 用同一 policy、同一材料独立产出 `review-r2.json`（可先用 ledger 得到骨架，再逐条改判）。
2. `python3 scripts/review_workbench.py --a review-r1.json --b review-r2.json --out disagreements.json`
   逐条 diff：`missing_row` / 判定不同 / 证据层级不同 / 严重度不同。
3. 裁决规则：证据层级更低者胜出；层级相同由第三位复核者按同一量表裁决；每轮未裁决的分歧登记为
   `rubric_revision_suggestions`——**让分歧改进量表，而不是补丁单个结果**。
4. 两份账本逐字节一致时分歧为零（由 `self_test.py` 的确定性用例保证）。

## 8. EX01 走查（作者自编合成例，非官方案例）

材料：单中心横断面研究，摘要在两个数字上与正文冲突，结论把关联写成因果并给普适建议。
预期（见 `examples/example-case/EX01/expected/review.md`）：

| 现象 | 期望判定 | 由谁给出 |
|---|---|---|
| 摘要 N=120 vs 方法 N=118 | L03 conflict → Z4.3 error S1 | `argument_audit` |
| 31/52 印成 48.1% | L01 conflict → Z4.3 error S1 | `argument_audit` |
| 分组和 116 vs 总数 120 | L12 conflict → Z4.3 error S1 | `argument_audit` |
| 横断面设计 + "导致" | L05（若作者口吻）→ Z3.3 | `argument_audit`（EX01 中该句为转述 → note + A11） |
| P=0.32 却称"差异有统计学意义" | L07 conflict → Z3.7 error | `argument_audit` |
| 结论"所有成年人…普遍适用" + 单中心小样本 | L04 conflict → Z3.2 error S1 | `argument_audit` |
| 引言（1)(2)(3) 三项承诺，结果交付标记不足 | L08 conflict → Z4.1 error S1 | `argument_audit` |
| 正文引用"表 3"但无该表标题 | L13 conflict → Z4.4 error S2 | `argument_audit` |
| 引用 [3] 无参考文献条目 | L06 conflict → Z2.2 norm_violation S2 | `argument_audit` |
| "显著的临床意义" 与方法的"统计学显著" | L09（需跨章节且无区分句） | `argument_audit` |
| 作者把"体重指数是唯一的原因"写成结论 | Z3.6 error S1 | 探针（声音=作者） |
| 前人研究报告"导致" | **不判**作者缺陷，记 advisory | 探针 + A11 声音守卫 |

## 9. 自查清单（跑完必看）

1. `python3 scripts/precheck.py` → PASS（安装诊断，不是拒答）。
2. `python3 scripts/self_test.py` → PASS（119 项）。
3. `python3 scripts/resource_guard.py` → PASS（≈3× 示例输入，时间/内存/退出码）。
4. `python3 scripts/result_check.py --result /app/output/result.json --ledger /app/work/review.json
   --case /input/case.json` → `clean`；若有 `review`，逐条看 `problems` 是否只是"需要人看一遍"。
5. 三行输出表齐全：`review_report` / `evidence_and_boundaries` / `run_status`；`case_id` 与契约字段齐全。
6. 每条非通过行都有：locator、verbatim quote（除 `insufficient_evidence` 用 `absence_check` 锚定）、
   basis{field, offending_value, limit}、revision_suggestion。
7. 没有把 `not_checked` 写成 `insufficient_evidence`；没有无片段支撑的 `error`。
8. 同一输入重跑两次，`result.json` 逐字节一致。
