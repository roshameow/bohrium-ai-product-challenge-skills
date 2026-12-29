# 研究方法与统计审查：判据协议 (review-protocol)

版本与 `resources/review-policy.json`（v1.0.0，单一常量源）一致。本文件不重复列全部常量，只把
**如何做判断**写成可执行的步骤；§9 给出全部公开阈值的汇总表。

## 1. 范围与材料（Scope）

1. 读 `/input/case.json` 与 `task.md`，记录研究问题、材料清单、约束与明确排除项。
2. 记录 `case_id`、`output_contract` 的每个字段名、判定文档深度（full_text / abstract_only /
   metadata_only / unreadable）以及题目声明的超出范围项。
3. **文件名、数据集标签、网页片段都不是内容**：只读真实文件。没有文本层的 PDF 记 `requires_ocr`。

## 2. 材料登记（Inventory）

对每个材料路径记 `source_id`、`path`、`role`、`kind`、`exists`、`bytes`、`sha256`、`chars`、
`extraction`（native / empty / unreadable / requires_ocr / ocr_uncertain / missing）。
被声明但未提供的材料：记 `not_checked` 的候选，运行记 `partial`（规则 A09）。

## 3. 设计剖面识别（Design recognition）

- 对全部可读材料拼接语料，逐剖面统计 `detect_regex` 命中数，取命中最多者；无命中则取 `other`。
- 记录一条真实的 `quote` + `locator` 作为归类依据。
- 若材料中出现显式设计声明（`研究设计` / `study design` / `研究类型`），置信度记 `declared`；
  否则记 `inferred`，并在 `uncertainties` 里声明。
- 按 `domain_applicability.profiles[profile].not_applicable` 把该剖面方法学上不适用的核心检查点
  移出分母（规则 A10），并把 `covered_by` 写进结果。

## 4. 逐条判断（Per-checkpoint judgement）

对每条检查点，按**固定顺序**执行（顺序即优先级）：

| 顺序 | 条件 | judgement | 说明 |
|---|---|---|---|
| 1 | 题面声明超出范围 | `not_applicable` | 离开分母 |
| 2 | 无可读材料 | `not_checked` | 材料问题 |
| 3 | defect probe 命中 | probe 自带 `finding_type` | error / insufficient_evidence / norm_violation / advisory |
| 4 | 证据片段校验非 `verified` 且 judgement ∈ {error, checked_pass} | `pending_recheck` | 规则 A05 封顶 |
| 5 | positive probe 命中且层级 ≤ `met_tier_max` | `checked_pass` | 通过 |
| 6 | positive probe 命中但层级 > `met_tier_max` | `pending_recheck` | 摘要/题录/节选 |
| 7 | 无任何命中且深度 ∈ {abstract_only, metadata_only} | `not_checked` | **材料没给全文 ≠ 作者没报告** |
| 8 | 无任何命中且深度 = full_text | `insufficient_evidence` | 记 `absence_check` |

### 探针在"展平文本"上执行

探针跑在把 `\n` 替换为空格（**等长**）的副本上，因此像 `[^\n]{0,60}` 这样的窗口可以跨过真实文件的
折行；偏移量 1:1 映射回原文，所以每条 `quote` 仍是**原文切片**。没有这一步，折行会把窗口截断，
把"报告了"误判成"没报告"。

### `absence_check`：让"未报告"也可复核

`insufficient_evidence`（"原文未报告"）无法被引用，因为原文里没有那句话。所以该行记：

```json
"absence_check": {"probes_searched": ["D4.1-P1", "D4.1-P2", "D4.1-N1"],
                  "probe_hits": 0,
                  "note_zh": "上述探针在全部可读材料上均已执行且零命中"}
```

要推翻这个判断，只需给出一段**真实存在**的原文片段；复核成本因此固定为"贴一段原文"。

## 5. 证据锚定（Evidence anchoring）

- 每条有正证据的行带 `locator` + `quote`；`quote` 是真实文件切片，长度 ≥ `quote_min_chars`。
- `evidence_check.py` 在**被引范围内**复检：
  - `verified` 片段位于被引位置；
  - `misplaced` 文件里有、但不在被引位置 → 该行封顶 `pending_recheck`；
  - `not_found` 全文找不到 → 该行封顶 `pending_recheck`；
  - `unverifiable` 片段过短或文件不可读。
- 层级（tier）由片段**实际所在位置**决定，不由探针声明：表/图/附录 = 1，正文 = 2，摘要 = 3，
  题录 = 4，补充材料引用 = 5。`met` 需 ≤ 2；层级 3 只能到 `pending_recheck`。

## 6. 数值复算（Deterministic recomputation）

`numeric_audit.py` 的 12 类检查见 SKILL.md §数值复算。三条实现要点：

1. **文本扫描保留原始精度**。对 `F(2,45)=3.21` 取 [3.205,3.215]，上尾概率为 [0.0495347,0.0499701]（可用 `(45/(45+2F))^22.5` 复核）。`p=.050` 可由四舍五入得到；`.049` 可能是截断，标 `unverifiable` 并用 `note` 请核对原始精度，不直接判错。阈值报告不作精确值；整个区间都满足才判相符，跨界则待核。结构化数字若已丢失尾零，优先复核材料原句。
2. **闭式而非近似**。χ²/t/F 的 P 值由内置不完全 Γ/Β 函数（Lentz 连分数）精确计算；
   `self_test.py` 用两条恒等式交叉验证：χ²(df=1) 等于正态双侧尾概率、χ²(df=2) 等于 `exp(−x/2)`。
3. **可解析才判 conflict**。数字无法解析、输入不足、口径不匹配 → `unverifiable` 并弃权（规则 A07）。
   N08 只用标准正态近似公式，因此只判"量级性"不匹配（ratio < 0.80 或 > 1.25）。

每条结论带 `observed` / `recomputed` / `limit_key` / `limit` / `locator` / `context`。
`conflict` 绑定到具体检查点（`N01→D5.4`、`N05→D5.2`、`N07→D5.1`、`N09→D3.3`、`N10→D4.3`、
`N12→D2.4` 等），成为 `finding_source = numeric_recompute` 的行，严重度仍由矩阵推导。

## 7. 严重度与判定（Severity and verdict）

见 SKILL.md §严重度矩阵。补充三条：

- `severity` **只能**由 `severity_matrix[finding_type][criticality]` 推导；`--spec` 里的 finding
  不允许自带 severity（规则 A03）。
- `pending_recheck` 保留"若确认后"的等级，但 `severity_confirmed=false`，**不参与**
  `manuscript_verdict` 与 `finding_index`；它们单列在 `unconfirmed_severity_counts` 与
  `pending_high_weight`。
- `review_completeness`（本次审查自身完备度）与 `manuscript_verdict`（稿件判定）是**两个问题**，
  永不混用：coverage 低不代表稿件差，稿件差也不代表审查完备。

## 8. 第二复核者（Second reviewer）

1. Reviewer B 用同一量表、同一 policy 与同一材料独立写一份账本。
2. `review_workbench.py` 逐条比对，给出双方的 `judgement` / `severity` / `evidence_tier` / `locator` / quote。
3. 裁决口径：**证据层级更低者胜出**（层级越低证据力越弱）；层级相同或缺失 → 交第三位复核者按同一量表裁决。
4. 未裁决的分歧沉淀为 `rubric_revision_suggestions`（规则 A16）——改的是量表，不是这一次结果。
5. 逐字节相同的两份账本 → 0 分歧（`self_test.py` 断言）。

## 9. 公开常量汇总（全部来自 review-policy.json）

| 键 | 值 |
|---|---|
| `precheck_time_budget_ms` | 1000 |
| `quote_min_chars` / `quote_max_chars` / `quote_context_chars` | 24 / 300 / 120 |
| `met_tier_max` / `abstract_only_tier` / `metadata_only_tier` | 2 / 3 / 4 |
| `core_item_count` / `dimension_count` / `audit_surface_count` | 27 / 5 / 6 |
| `min_design_checkpoints` | 2 |
| `active_judgement_levels` / `active_statuses` / `active_finding_types` | 8 / 5 / 6 |
| `active_severity_levels` / `active_evidence_tiers` / `active_rules` | 4 / 5 / 16 |
| `active_design_profiles` / `active_design_checkpoints` / `active_numeric_checks` | 13 / 36 / 9(+3) |
| `pct_tolerance_pp` | 0.55 |
| `p_tolerance` | 0.0015（实际按报告精度取 `max(最后一位小数的一半, 5e-4)`） |
| `ci_log_center_tolerance` | 0.02 |
| `ci_symmetry_tolerance` | 点估计与区间上下限各自"最后一位小数的一半"之和 |
| `unit_pair_rel_tolerance` | 0.10 |
| `alpha_default` / `z_two_sided_95` / `z_power_80` | 0.05 / 1.959964 / 0.841621 |
| `sample_size_ratio_floor` / `sample_size_ratio_ceil` | 0.80 / 1.25 |
| `multiplicity_inflation_flag` / `multiplicity_min_family` | 0.10 / 2 |
| `n_flow_abs_tolerance` | 0.0 |
| `dimension_coverage_floor` / `overall_coverage_min` | 0.50 / 0.50 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` / `max_single_seconds` / `max_child_rss_mib` | 60 / 10 / 512 |
| `budget_max_model_requests_per_case` / `max_case_seconds` / `max_response_tokens` | 64 / 900 / 16384 |
| `max_files` / `max_file_bytes` / `max_total_bytes` | 50 / 500000 / 2000000 |
| `ab_dimension_weights` | 40 / 25 / 15 / 10 / 10 |
| 16 条规则 | A01–A16（见 policy.rules 与 SKILL.md 各节） |

## 10. 误判对照表（misjudgement table）

| 常见误判 | 正确做法 |
|---|---|
| 把"作者没有报告"写成"作者做错了" | `insufficient_evidence`（+ `absence_check`），严重度按矩阵给 S2/S3 |
| 把可接受的写法写成硬伤 | 只有 defect probe 有正向证据才记 `error`；否则 `checked_pass` 或 `advisory` |
| 把真正的硬伤写成建议 | `error` 落在 `critical` 检查点上必然是 S1，不允许降级为 S4 |
| 用 P > 0.05 证明"无差异" | 记 `error`（D4.4），改为报告区间能排除 / 不能排除的效应 |
| 把节选或摘要当作全文判定 | 层级 3 只能 `pending_recheck`，不得 `checked_pass` |
| 把图表不可解析算成作者未报告 | 记 `not_checked`（材料不可解析），不是 `insufficient_evidence` |
| 把随机化/盲法缺失算成非随机设计的缺陷 | 按 `domain_applicability` 记 `not_applicable`，由类型特有检查点覆盖 |
| 让一个未确认的待复核行推动整篇判定 | `severity_confirmed=false` 的行不参与 `manuscript_verdict` |

## 11. EX01 走查（walkthrough，示意，非正式案例）

EX01 是作者自编合成队列研究（见 `examples/example-case/EX01/`）。按本协议应得到：

1. **设计剖面** `cohort`（declared，`quote` 取自 §2.1）；`D1.3`（随机化/盲法）→ `not_applicable`，
   由 `T-COH.1` / `T-COH.2` 覆盖。
2. **27 条核心检查点**全产出 + 3 条队列特有检查点。
3. **有正证据的通过行**（如 D1.1 设计、D2.1 暴露、D3.1 结构匹配、D5.1 效应量与区间）带
   `quote_check=verified` 的原文片段。
4. **错误行**：D5.6（`prove ... causes` 因果越界，S1）、D2.4（切点在同一数据上最优化，S2），
   以及 6 条复算冲突（N01 百分比、N05 t/P、N07 比值比区间中心、N09 多重比较膨胀、N10 流程求和、
   N11 百分比合计、N12 双单位换算）。
5. **规范问题行**：D2.3（逐步回归筛选）、D5.5（未声明报告规范）、D5.8（未报告资助）。
6. **待复核行**：`T-COH.2`（时间零点只在摘要中出现，层级 3）→ `pending_recheck`，S2 但
   `severity_confirmed=false`。
7. **建议行**：`D4.4.A1` 与 `T-COH.3.A1`（Agent 声明的 advisory，片段已校验）。
8. **判定**：coverage 0.9737（`sufficient`），S1 存在 → `manuscript_verdict = unsound`。

## 12. 自查清单

跑完账本后逐条人工确认：

- [ ] `case_id` 与契约字段完全一致；未映射字段在 `contract_conformance.missing` 中显式列出；
- [ ] 27 条核心检查点都在（或明确 `not_applicable` 并给出理由）；
- [ ] 六类审查面 `audit_surface` 全部出现在 `result.review_completeness.per_audit_surface`；
- [ ] 每条有正证据的行都有 `locator` + `quote`，且 `quote_check=verified`；
- [ ] 每条 `insufficient_evidence` 都有 `absence_check`；
- [ ] 每条 `pending_recheck`（待复核）/ `not_checked`（未检查）都有 `reason_zh`；
- [ ] 每条 `error` 都有正向证据（defect probe 命中或复算 conflict），没有"凭感觉"的断言；
- [ ] 每行的 `severity` 等于 `severity_matrix[finding_type][criticality]`；
- [ ] `run_status` 四项计数与行数对账；`manuscript_verdict` 只用 `severity_confirmed` 的行；
- [ ] 复算登记里 `unverifiable` 的条目没有被写成 `conflict`；
- [ ] 重复运行逐字节一致。
