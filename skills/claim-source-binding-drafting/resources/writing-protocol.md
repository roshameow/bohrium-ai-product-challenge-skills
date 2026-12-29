# 论断—来源绑定写作协议（writing-protocol）

本协议是 `claim-source-binding-drafting` Skill 的判定依据。常量全部出自
`resources/binding-policy.json`（唯一常量源）；本文件的 §7 公开阈值表与该文件的 `thresholds`
逐值相等，`scripts/precheck.py` 与 `tests/equivalence_policy.py` 在启动时核验一致。

---

## §1 这份协议要解决的问题

从「研究材料 + 任务与章节约束」写成「可继续编辑的章节稿」，最容易失分的不是文笔，而是四件事：

1. **写得实**：稿件里的数值、单位、样本量、图注与结论是不是真的来自材料，而不是模型补出来的；
2. **引得对**：每条引用是不是真的支撑它所在的那句论断，作者、年份、期刊与 DOI 是否与条目一致；
3. **全得起来**：学科模板与任务要求的章节、图表、参考文献与声明字段是否齐备，缺失项有没有被显式标注；
4. **改得动**：成稿是否保留章节层级、图注编号与引用格式，作者能否直接继续编辑并逐条复核。

本协议的应对方式是**先建来源状态账本，再写正文**，然后按公开规则回读成稿。四个问题分别落到
账本（事实层）、绑定判定（引用层）、模板矩阵（结构层）与交付形态规则（形态层）。

---

## §2 来源状态与写作许可（licence 矩阵）

七类来源状态与角色定义见 `resources/binding-policy.json` 的 `statuses` 与 `roles`。
判定顺序：**材料中显式声明的状态 > 关键词推断 > 归入背景（未分类）**；判不准时按更保守口径。

| 状态 | 定义（简） | 起草时就禁止 | 必须保留 |
|---|---|---|---|
| `established_fact` 已确立事实 | 材料直接给出的观测、数值、区间、方向、计数 | 削弱性限定、生造机制、关联写成因果 | 数值、单位、区间、方向、比较基线、样本量 |
| `negative_result` 阴性结果 | 材料明确写出的未观察到 / 无显著差异 / 未检测到 | 删否定、把不显著改写成趋势、上调显著、写成本研究缺陷 | 否定词、检验与统计量、样本量、效应范围或区间 |
| `design_boundary` 设计边界 | 设计类型、随机化与盲法、站点/中心数、阶段、覆盖范围 | 省略、空泛「设计严谨」、外推为普适结论 | 设计类型、随机化状态、站点与阶段、验证层级 |
| `limitation` 真实限制 | 材料自己承认的局限及其影响方向 | 新增材料未声明的限制、写成自我贬低 | 限制类型、影响方向、受影响的结论范围 |
| `unresolved_question` 待核实问题 | 提纲提出但材料未回答、未报告、未检验 | 改写成研究缺陷、为未报告项补数字或原因 | 开放性、材料未报告的事实、问题对象 |
| `future_proposal` 未来建议 | 材料中的建议、后续工作、拟开展内容 | 写成已完成/已实施/已验证 | 建议内容、阶段与条件、与本章结论的衔接 |
| `background_attribution` 背景与归属 | 他人工作、文献、引注、外部背景 | 把他人工作写成本研究结果 | 引注标记、归属对象、文献条目字段 |

**没有第八类状态。** 材料里读不出来的内容不进正文——宁可少写一句，也不加一条无来源的事实。

---

## §3 三问判定（成稿里的每条陈述都过一道）

1. **力道问**：材料是否以这个力度直接支持这条陈述？是 → 直陈，不加削弱性限定。
2. **来源问**：该陈述能否指回账本里的具体条目（材料定位 + 状态 + 角色）？是 → 通过。
3. **绑定问**：如果该句带引用标记，该文献条目是否真的支撑这句话？是 → `bound`；
   只支撑一部分 → `partial`；完全不支撑 → `decorative`（装饰性引用）；
   只能看到题录或摘要 → `unverifiable`（分级弃权），不强行判对错。

第 2 问为「否」的句子是**无来源论断**（`unsupported_claim`），必须补材料依据或删掉。
第 3 问为「否」的引用是**引用未绑定**（`citation_unbound`）或 **引用错配**（`citation_mismatch`）。
准确稿可以因为必要的设计边界与真实限制而变长；本协议**不按否定词数量**计优劣。

### 三类永不在起草时写入

1. 无来源的自我贬低与致歉（「我们水平有限」「恳请谅解」）；
2. 无具体指向的空泛退让（「本研究可能存在一些不足」却不说是哪一条）；
3. 把待核实问题伪装成研究缺陷的句子（「本研究未能排除其他因素，存在设计上的不足」）。

### 八类任何情况都留给正文（不得删、不得弱化）

否定与排除 · 适用范围与限定 · 条件与例外 · 数据与单位 · 引注与归属 · 设计边界 ·
方向与比较基线 · 研究状态。

---

## §4 论证顺序（claim → premise → evidence）

每条论断按下面顺序组织，`draft_check.py` 只按公开线索词与引用标记做**可机械核对的部分**：

```
前置（可选）—— 前提：由于 / 鉴于 / 基于 / 考虑到 …（premise_cues）
主体 —— 论断：……表明 / 显示 / 说明 ……（claim_cues）
紧跟 —— 证据：见表 1 / 图 2 /（n = 24）/ [3] /（Smith et al., 2019）
```

可报告的偏差：

| id | 判据 | 类型 |
|---|---|---|
| `claim_before_premise` | 同一段内前提线索词出现在论断线索词之后 | `missing_premise` |
| `claim_without_premise` | 论断所在段既无前提线索也无证据线索 | `missing_premise` |
| `evidence_detached` | 论断句与其证据句（引用标记或图表标记）之间隔了 ≥ 2 句 | `missing_premise` |

线索词表见 `binding-policy.json` 的 `cues`。线索法是启发式：**表外措辞会让该行弃权**，
弃权是诚实输出（见 §6），不是失败。

---

## §5 数值与单位复算（确定性）

`scripts/numeric_units.py` 只复算**能解析**的数字；解析失败一律记 `unverifiable` 并弃权，
**绝不算作冲突**（规则 E03 的反面）。

| ID | 检查 | 类型 | 限值 |
|---|---|---|---|
| N01 | `k/n (pct%)` 三数一致（打印精度决定容差） | `count_mismatch` | `pct_tolerance_pp` = 0.5 |
| N02 | 分组 n 之和 = 报告总 N（整数，零容差） | `count_mismatch` | `n_sum_abs_tolerance` = 0 |
| N03 | 同一量以两种单位印刷时满足公开换算系数 | `unit_inconsistency` | `unit_pair_rel_tolerance` = 0.10 |
| N04 | 稿件数值必须出现在账本的 `number` 条目中 | `unlicensed_number` | `unlicensed_number_tolerance` = 0 |
| N05 | 区间与点估计的关系：下限 ≤ 点估计 ≤ 上限 | `fact_deviation` | `ci_rounding_tolerance` = 0 |
| N06 | p 值必须与材料打印的 p 逐位一致（需复算者记 `unverifiable`） | `fact_deviation` | `p_tolerance` = 0.05 |
| N07 | 图注编号与正文引用的图表编号一致 | `format_loss` | — |

换算系数表（`unit_factors`）：血糖 `mg/dL↔mmol/L` 18；胆固醇 0.02586；血红蛋白 `g/dL↔g/L` 10；
肌酐 `mg/dL↔µmol/L` 88.4；血压 `mmHg↔kPa` 0.133322；体重 `kg↔lb` 2.20462；
长度 `m↔cm↔mm↔km↔µm↔nm`；质量 `g↔mg↔kg`；体积 `L↔mL↔µL`；浓度 `mg/L↔mg/mL↔g/L`；时间 `s↔min↔h`；
百分比 ↔ 比例；气压 `Pa↔hPa↔kPa↔MPa↔bar↔atm`；速度 `m/s↔km/h↔cm/s`；
天文距离 `AU↔pc↔ly`；能量 `J↔kJ↔MJ↔kWh`；功率 `W↔kW↔MW↔GW`。

**导出规则**：所有比对都必须记录 `observed` / `recomputed` / `limit_key` / `limit` / `locator`，
使第二位复核者能用同一输入复现同一条判定（规则 E11）。

---

## §6 弃权分级（graded abstention）

弃权是**计分输出**，不是拒答。有四级，全部写进 `abstain_reason` 与 `coverage`：

| 等级 | 何时用 | credit |
|---|---|---|
| `A0_not_applicable` | 任务声明超出范围，或按学科模板方法学上不适用 | excluded（离开分母） |
| `A1_material_absent` | 所需材料被声明但未提供，或完全不可解析 | abstain |
| `A2_verbatim_insufficient` | 只有摘要、题录或文件名级证据，无法据此判定 | abstain |
| `A3_conflict` | 材料之间口径冲突，按来源优先级仍取不到高者 | abstain |

`coverage = 可判定行 /（可判定 + 弃权 + 待复核）`；`A0` 离开分母。这使「我们没被给材料」与
「作者没有报告」与「作者做错了」三种情况在结果里可分。

---

## §7 公开阈值表（与 `binding-policy.json` 的 `thresholds` 逐值相等）

| 常量 | 值 |
|---|---|
| `active_statuses` | 7 |
| `active_binding_verdicts` | 4 |
| `active_citation_kinds` | 4 |
| `active_abstention_grades` | 4 |
| `unlicensed_number_tolerance` | 0 |
| `pct_tolerance_pp` | 0.5 |
| `p_tolerance` | 0.05 |
| `ci_rounding_tolerance` | 0.0 |
| `unit_pair_rel_tolerance` | 0.10 |
| `n_sum_abs_tolerance` | 0 |
| `verbatim_min_chars` | 12 |
| `locator_overlap_min` | 2 |
| `section_coverage_min` | 1.0 |
| `declaration_coverage_min` | 1.0 |
| `required_role_coverage_min` | 1.0 |
| `overcitation_marker_count` | 3 |
| `negative_result_parity_min` | 0.6 |
| `argument_order_min_cues` | 1 |
| `dimension_coverage_floor` | 0.5 |
| `overall_coverage_min` | 0.5 |
| `precheck_time_budget_ms` | 1000 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `budget_max_model_requests_per_case` | 64 |
| `budget_max_case_seconds` | 900 |
| `budget_max_response_tokens` | 16384 |
| `package_max_files` | 50 |
| `package_max_file_bytes` | 500000 |
| `package_max_total_bytes` | 2000000 |
| `ab_dimension_weights` | 40/25/15/10/10（实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10）|
| `ab_focal_weights` | 40/30/20/10（D1_fact_bound 40 / D2_citation_bound 30 / D3_section_completeness 20 / D4_editable_delivery 10）|
| `github_bonus_max` | 5 |

---

## §8 严重度推导（derived, published）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`。
`criticality` 由账本中的 `claim_role` 推导：`claim_role ∈ critical_claim_roles`
（`main_conclusion` / `primary_result` / `negative_primary`）算 `critical`，其余算 `standard`。
`pending_recheck` 取「若确认后」的等级并在行内标 `severity_confirmed=false`。

| finding_type | critical | standard |
|---|---|---|
| `unlicensed_number` | S1 | S2 |
| `fact_deviation` | S1 | S2 |
| `count_mismatch` | S1 | S2 |
| `overclaim` | S1 | S2 |
| `unsupported_claim` | S1 | S2 |
| `unit_inconsistency` | S2 | S3 |
| `citation_mismatch` | S2 | S3 |
| `citation_unbound` | S2 | S3 |
| `missing_section` | S2 | S3 |
| `missing_declaration` | S2 | S3 |
| `missing_premise` | S2 | S3 |
| `format_loss` | S3 | S3 |
| `hedge_on_established` | S3 | S4 |
| `advisory` | S4 | S4 |

权重：S1=8、S2=4、S3=2、S4=1。`finding_index = Σ severity_weight`。

---

## §9 输出契约映射（result.json）

`build_ledger.py --result` 与 `result_check.py` 把账本映射到案例自己的 `output_contract`：

| 契约字段（常见命名） | 映射到 |
|---|---|
| `case_id` | 原样保留（逐字，不加工） |
| `deliverable` / 产物 / 稿件 | `deliverable`（可编辑产物路径 + 章节清单 + 字数） |
| `preserved_facts` / 数字 / 术语 / 来源 | `preserved_facts`（逐条的 值 / 单位 / 状态 / 材料定位） |
| `evidence_map` / 证据 / 映射 / 论断 | `evidence_map`（逐条论断的 绑定判定 + 定位 + 引用） |
| `change_log` / 修改 / 差异 | `change_log`（动作 / 原因 / 人工确认项 / 未解决问题） |
| `status` / 状态 | `status`（`success` / `partial` / `unable_to_determine` / `failed`） |
| `sources` / uncertainties / changes | 同名键 |

外层字段固定为：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`，
外加 `contract_conformance` 与 `notes`。契约里**无法映射的自定义字段**写进
`contract_conformance.unmapped_keys`，绝不为填字段而编造科学内容。

`status` 语义：

- `success`：全部可判定行都有判定，且契约必需字段齐备；
- `partial`：只用于**运行性**问题（材料缺失/不可读、契约字段无法映射）；
- `unable_to_determine`：材料的可判断证据整体不足，给出诚实的空账本，**不写「稿件没有问题」**；
- `failed`：脚本与人工都无法产出账本（罕见；仍照常交付已有部分）。

判定上的不确定留在 `uncertainties`，**不因此把整次运行降级**。

---

## §10 交付形态（改得动）

1. 主交付物是可编辑的章节稿（Markdown 或纯文本），保留模板声明的章节层级。
2. 图注与表注保留编号（`表 1` / `Table 1` / `图 2`），正文引用保留原格式（顺序编码 `[3]` 或著者-年份）。
3. 正文不附 JSON、来源表、自评表、动作标签，也不写「已启用某 Skill」。
4. 机器记录只写 `/app/work/`；结构化结果只写 `/app/output/result.json`。
5. 若宿主要求可渲染预览（Office/幻灯片/图），预览必须是**真实渲染**且与文本一致；
   无法渲染时如实标注缺失，不伪造。

---

## §11 走查（作者自编合成案例，非组织方案例）

### EX01（IMRaD，土壤碳两季先导试验）

- 材料 `materials/evidence.json` + `materials/evidence.md` + `materials/bibliography.json` + `materials/outline.md`。
- 关键事实：处理组表层 0–30 cm 有机碳较对照提高 `0.32 g/kg`（95% CI `0.11–0.53`，`n = 24` 小区，
  处理 12 / 对照 12）；深层 30–60 cm **未观察到**显著变化（Δ = `0.04 g/kg`，95% CI `−0.09–0.17`，
  `p = 0.58`）→ 阴性结果必须保留否定词与区间。
- 设计边界：单站点、非随机分组、两季先导 → 结论只覆盖该站点表层 0–30 cm。
- 真实限制：未登记各小区此前有机肥施用历史。
- 待核实：土壤黏粒是否参与（材料未测量）→ 开放口径，**不得**写成「本研究未能排除」。
- 引用：`[1]` 综述（作者自编合成条目，DOI 为合成示例值）支撑「已有研究报道覆盖作物可使表土
  有机碳提高约 1–3 g/kg」；`[2]` 条目只出现在背景句，若被放到结果句即为装饰性引用。

### EX02（social_science 模板，问卷类）

- 材料只提供**摘要 + 表格 + 题录**，正文方法段缺失 → 方法行的 `verbatim` 层级不足。
- 本案例用于演示 `A2_verbatim_insufficient` 与 `unable_to_determine` 的区别：
  摘要能支撑结论句的一部分（`partial`），但方法细节只能弃权，**不能补写**。

---

## §12 常见误判（对照表）

| 看起来像缺陷 | 实际判定 | 为什么 |
|---|---|---|
| 「未观察到显著变化，95% CI −0.09–0.17」 | **不是**过度限定，是必须保留的阴性结果 | 主线结果的反面证据支撑结论边界 |
| 「结论只覆盖表层 0–30 cm」 | **不是**自我贬低，是设计边界 | 材料显式声明，外推才是错误 |
| 「该问题仍待核实」 | **不是**研究缺陷 | 材料未测量；写成缺陷等于替作者造事实 |
| 「后续拟在 3 个站点验证」 | **不是**结果 | 未来建议只能以拟做口径写 |
| 句子很长但带 3 个必保要素 | **不是**冗余 | 本协议不按长度或否定词数计优劣 |
| 摘要里写了、全文节选里没有 | `pending_recheck`（不是 pass，也不是 error） | 证据层级不足，弃权或待复核 |
| 只在题录里的 DOI | `unverifiable` | 题录不能支撑支持关系判定 |

---

## §13 账本与报告字段（机读）

`schema` / `case_id` / `template` / `materials[]` / `items[]` / `citations[]` / `sections` /
`summary` / `notes`（账本）；
`schema` / `verdict` / `coverage` / `counts` / `findings[]` / `words` / `sections` / `notes`（回读报告）。

`items[]` 每条含：`item_id`、`role`、`status`、`text`、`locator`（文件 + 行号或键路径）、
`numbers[]`、`units[]`、`claim_role`、`licence`（`must_preserve` / `forbidden`）。

`findings[]` 每条含：`finding_id`、`finding_type`、`severity`、`severity_confirmed`、`criticality`、
`criticality_basis`（`claim_role=<值>`）、`locator`、`quote`、`basis{field, value, limit}`、
`repair_zh`、`status`（`problem` / `pending_recheck` / `abstained` / `pass` / `not_applicable`）。
