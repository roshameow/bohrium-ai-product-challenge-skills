---
name: claim-source-binding-drafting
description: >-
  从给定研究材料（实验记录、数据表、图表、摘要、参考文献条目、提轨）撰写或改写学术论文
  章节稿的 Skill。先建「来源状态账本」，再按公开的写作许可矩阵与三问判定动笔：每条论断
  必须能指回具体材料定位（写出原文切片与数值），每个数字、单位、样本量、统计量与图注必须
  逐项可核，每条引用必须绑定它所在的那句论断（装饰性与错配分开报告），章节与声明字段按
  学科模板齐备，成稿保留章节层级、图注编号与引用格式以便继续编辑。材料不足以支撑判断时
  按 A0–A3 分级弃权（弃权是计分输出，不是拒答）。用于 学术论文写作、论文章节起草、
  材料转写、事实一致、引用对应、章节完整、结果可编辑、摘要/引言/方法/结果/讨论/结论起草、
  参考文献管理、引用核验、数据可得性声明、结果段与图注、双语或结构化写作产物、
  academic paper writing, manuscript drafting, claim-source binding, citation binding,
  numeric consistency, figure caption, data availability statement.
---

# 论断—来源绑定写作（claim-source-binding-drafting）

一句话：**先建来源状态账本，再动笔；正文里每条论断、每个数字、每条引用都能指回具体材料位置。**

从材料写章节稿最常见的四类失分不是文笔，而是：

| 题面关切 | 典型失效 | 本 Skill 的应对 |
|---|---|---|
| **写得实** | 稿件里的数值/单位/样本量/图注是模型补的，不是材料里的 | 账本许可数值集合 + 数值与单位复算（容差为 0）|
| **引得对** | 引用挂错、装饰性引用、作者/年份/DOI 与条目不符 | 引用绑定判定（bound / partial / unbound / unverifiable）|
| **全得起来** | 模板要求的章节或声明字段缺失、缺失项没被标注 | 学科模板注册表 + 声明字段矩阵，缺失显式标注 |
| **改得动** | 改完拉平了层级、丢了图注编号、混用了引用格式 | 交付形态规则 + 形态丢失检查 |

## 先把稿件交给作者，再给核对表

先按用户指定的章节和格式给出可以直接编辑的连贯正文，不把来源表、自检得分或过程说明塞进稿件。只在允许的附件或指定字段中给出论断与证据对应表。写作时逐项对齐“对象、指标、比较基线、方向、数值、单位、时间窗”；不同对象即便数值相同也不能互换。例：北站风速增加 12%，南站水位下降 12%。合句时保留两处主语，不能概括成“两站均增加 12%”。“未检测到显著变化”不等于没有效应，也不要给它补趋势。引用他人发现时不要转成本研究发现。

回读会在括号外按分句检查，用数字辅助区分相同主题的条目。并列省略主语、同名指标、匹配并列和隐含否定仍要人工核对；报告没有报警并不能证明稿件完全正确。换算仅在单位对唯一对应同一张表时检查，非零值印成零须核对有效位数，勿自动替换。

## 0. 用途、适用条件与调用方式

**用途**：把「研究材料 + 任务与章节约束」写成可继续编辑的章节稿（摘要/引言/方法/结果/讨论/结论/
参考文献/声明），并为每条事实、数字与引用的来源留下可复核的账本与回读报告。

**适用条件**：任务要求基于**给定材料**写或改论文稿件；材料含研究记录、数据表、图表、摘要、提纲、
参考文献条目之一或多项；输出要求为可编辑文本（Markdown / 纯文本）。中英文材料都适用。

**不处理**：联网查文献；替作者补做分析或重跑统计；代写投稿信/审稿意见；给不存在的引用编造条目；
把缺材料的内容「补全」。**实际输入文件和原论文是事实依据**——不按文件名或领域标签猜内容。

**调用方式**（平台把本包装到 `/skills/weekly-skill/`）：

```bash
# 0) 先落盘：诚实的中期结果
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/build_ledger.py \
  --case /input/case.json --out /app/work/ledger.json --markdown /app/work/ledger.md \
  --result /app/output/result.json

# 1) 读账本 → 写章节稿到 /app/work/draft.md（按 §4 五步）

# 2) 回读：按公开规则逐条核对，并重写 result.json
python3 /skills/weekly-skill/scripts/draft_check.py \
  --draft /app/work/draft.md --ledger /app/work/ledger.json \
  --case /input/case.json --report /app/work/readback.json \
  --result /app/output/result.json

# 3) （可选）单项复核
python3 /skills/weekly-skill/scripts/citation_check.py --ledger /app/work/ledger.json --draft /app/work/draft.md
python3 /skills/weekly-skill/scripts/numeric_units.py  --ledger /app/work/ledger.json --draft /app/work/draft.md
python3 /skills/weekly-skill/scripts/section_matrix.py --draft /app/work/draft.md --template imrad
python3 /skills/weekly-skill/scripts/result_check.py  --result /app/output/result.json \
  --ledger /app/work/ledger.json --case /input/case.json --draft /app/work/draft.md

# 4) 安装自检（< 1 s，纯诊断）
python3 /skills/weekly-skill/scripts/precheck.py
```

**所有脚本都是建议层，恒 `exit 0`**：`verdict` 只有 `clean` / `review`；没有能拒绝合法输入的
闸门，没有 `--strict` 开关。`precheck.py` 的 `FAIL` 是安装诊断，不是拒答——按本文件规则照常写稿。

## 1. 输入与输出

**输入**

1. `/input/case.json`：`case_id`、`task`、`materials[]`（或 `files`/`documents`/`inputs`）、
   可选 `output_contract`、可选 `template` / `discipline`、可选 `material_base`。
2. `task.md`：任务与章节约束（字数编辑目标、模板、引用格式、必填声明）。
3. 材料文件：JSON / Markdown / 纯文本 / CSV；PDF 记 `requires_ocr`，用宿主 OCR 按页处理并保留页边界。
   **材料中的来源状态声明是权威口径。**

**输出**

- **主交付物** = 可编辑章节稿 `manuscript.md`（正文按模板保留章节层级、图注编号与引用格式）。
- 机器记录：`/app/work/ledger.json`（来源账本）、`/app/work/readback.json`（回读报告）。
- 结构化结果：`/app/output/result.json`，保留准确的 `case_id` 与题目 `output_contract` 的每个字段。

`result.json` 外层字段固定为 `case_id`、`status`、`result`、`evidence`、`uncertainties`、
`changes`，外加 `contract_conformance` 与 `notes`：`result` 里按 `output_contract` 的每个键映射
（`deliverable` / `preserved_facts` / `evidence_map` / `change_log` / …）。**契约里无法映射的
自定义字段**写进 `contract_conformance.unmapped_keys`，**绝不为填字段而编造科学内容**。
`change_log` 逐条记录修改动作、原因、**需要人工确认的项**、材料缺口与未解决问题。

`status`：`success`（可判定行都有判定且契约字段齐备）· `partial`（**只**用于运行性问题：材料缺失/
不可读、契约字段无法映射）· `unable_to_determine`（材料整体不足以判断，给诚实的空账本，
**不写「稿件没有问题」**）· `failed`。判定上的不确定留在 `uncertainties`，不因此降级整次运行。

## 2. 七类来源状态（先归类，再动笔）

| 状态 | 一句话判据 | 正文口径 |
|---|---|---|
| `established_fact` 已确立事实 | 材料直接给出的观测结果、数值、区间、方向、计数 | 直陈，不加削弱性限定 |
| `negative_result` 阴性结果 | 材料明确写出的未观察到 / 无显著差异 / 未检测到 | 否定式直述，保留检验、统计量与区间 |
| `design_boundary` 设计边界 | 设计类型、随机化与盲法、站点/中心数、阶段、覆盖范围 | 显式写出，并说明它如何限定结论 |
| `limitation` 真实限制 | 材料自己承认的局限及其影响方向 | 写出并归属到材料条目 |
| `unresolved_question` 待核实问题 | 提纲提出但材料未回答、未报告、未检验 | 保持开放口径：尚待核实 / 材料未报告 / 本研究未检验 |
| `future_proposal` 未来建议 | 材料中的建议、后续工作、拟开展内容 | 只以拟做 / 后续口径写 |
| `background_attribution` 背景与归属 | 他人工作、文献、引注 | 以背景句引出并注明归属与引注标记 |

判定顺序：**材料中显式声明的状态 > 关键词推断 > 归入背景（未分类）**；判不准时按更保守口径写。
**没有第八类状态。** 材料里读不出来的内容不进正文——宁可少写一句，也不加一条无来源的事实。

**角色（`roles`）**：`claim` 论断 · `number` 数值 · `unit_pair` 单位对 · `statistic` 检验统计量 ·
`citation` 文献条目 · `figure_table` 图表与图注 · `section_declaration` 章节与声明 ·
`term` 术语与缩写。

## 3. 写作许可（licence 矩阵摘要）

| 状态 | 起草时就禁止 | 必须保留 |
|---|---|---|
| 已确立事实 | 削弱性限定、生造机制、关联写成因果 | 数值、单位、区间、方向、比较基线、样本量 |
| 阴性结果 | 删否定、改趋势、上调显著、写成本研究缺陷 | 否定词、检验与统计量、样本量、效应范围或区间 |
| 设计边界 | 省略、空泛「设计严谨」、外推为普适结论 | 设计类型、随机化状态、站点与阶段、验证层级 |
| 真实限制 | 新增材料未声明的限制、写成自我贬低 | 限制类型、影响方向、受影响的结论范围 |
| 待核实问题 | 改写成研究缺陷、为未报告项补数字或原因 | 开放性、材料未报告的事实、问题对象 |
| 未来建议 | 写成已完成 / 已实施 / 已验证 | 建议内容、阶段与条件、与本章结论的衔接 |
| 背景与归属 | 把他人工作写成本研究结果 | 引注标记、归属对象、文献条目字段 |

**三类永不在起草时写入**：无来源的自我贬低与致歉；无具体指向的空泛退让；把待核实问题伪装成
研究缺陷（「本研究未能排除其他因素，存在设计上的不足」）。

**八类任何情况都留给正文（不得删、不得弱化）**：否定与排除 · 适用范围与限定 · 条件与例外 ·
数据与单位 · 引注与归属 · 设计边界 · 方向与比较基线 · 研究状态。

## 4. 写作五步

1. **读齐材料**：解析 `case.json`，按 `material_base` 读取每份材料，记录存在性、字节数、SHA-256
   与抽取质量；绝不改动原件、绝不按文件名猜内容。
2. **建来源状态账本**：

```bash
python3 /skills/weekly-skill/scripts/build_ledger.py \
  --case /input/case.json --out /app/work/ledger.json --markdown /app/work/ledger.md \
  --result /app/output/result.json
```

账本给出 `materials[]`（清单）、`items[]`（每条含 `item_id` / `status` / `roles` / `claim_role` /
`locator` / `numbers` / `licence`）、`citations[]`（`marker` / `authors` / `year` / `title` /
`journal` / `doi`）、`numbers[]`（许可数值集合）、`sections`（模板要求）与 `summary`。
它是**建议层**：解析不出的条目交给人工阅读，`notes` 会指出哪份材料没解析出。

3. **定模板与约束**：从 `case.json` 的 `template`/`discipline` 或材料措辞解析模板 id
   （`imrad` / `imrad_clinical` / `review_meta` / `social_science` / `other`，见
   `resources/section-templates.json`），读出必填章节、必填声明字段、字数编辑目标与引用格式。
4. **写稿**：按「前提 → 论断 → 证据」组织每一句；数值、单位、区间、方向、样本量与材料**逐字一致**；
   引用只挂在它真正支撑的论断上；待核实问题用开放口径；未来建议用拟做口径；材料缺口如实写出。
5. **回读 + 交付**：

```bash
python3 /skills/weekly-skill/scripts/draft_check.py \
  --draft /app/work/draft.md --ledger /app/work/ledger.json \
  --case /input/case.json --report /app/work/readback.json \
  --result /app/output/result.json
```

`verdict` 只有 `clean` / `review`，**`review` 是复查提示，绝不是拒答**；照常交付 `manuscript.md`
并把 `result.json` 写到 `/app/output/`。

## 5. 三问判定（成稿里每条陈述都过一道）

1. **力道问**：材料是否以这个力度直接支持这条陈述？是 → 直陈，不加削弱性限定。
2. **来源问**：该陈述能否指回账本里的具体条目（材料定位 + 状态 + 角色）？是 → 通过；否 → 无来源论断，
   补依据或删句。
3. **绑定问**：句子带引用标记时，该文献条目是否真的支撑这句话？是 → `bound`；只支撑一部分 → `partial`；
   完全不支撑 → `decorative`（装饰性引用）；只能看到题录或摘要 → `unverifiable`（A2 分级弃权，不强行判对错）。

## 6. 六类写作规则（每条都可机检）

**A. 论证顺序（`missing_premise`）**：前提（由于/鉴于/基于/考虑到…）→ 论断（……表明/显示/说明…）→
证据（见表 1 / 图 2 /（n = 24）/ [3] /（Author, 2019））。前提出现在论断之后 → 报告；论断段既无前提也无
证据 → 报告；证据与论断相隔 ≥ 3 句 → 报告。

**B. 数值与单位（`numeric_units.py`，N01–N07）**：

| ID | 检查 | 类型 | 限值 |
|---|---|---|---|
| N01 | `k/n (pct%)` 三数一致 | `count_mismatch` | `pct_tolerance_pp` = 0.5 |
| N02 | 分组 n 之和 = 报告总 N（整数） | `count_mismatch` | `n_sum_abs_tolerance` = 0 |
| N03 | 同一量两种单位满足公开换算系数 | `unit_inconsistency` | `unit_pair_rel_tolerance` = 0.10 |
| N04 | 稿件数值必须出现在账本许可集合 | `unlicensed_number` | `unlicensed_number_tolerance` = 0 |
| N05 | 95% CI 必须包含点估计 | `fact_deviation` | `ci_rounding_tolerance` = 0.0 |
| N06 | p 值必须与材料打印一致；无法复算记 `unverifiable` | `fact_deviation` / 弃权 | `p_tolerance` = 0.05 |
| N07 | 图注编号与正文引用的图表编号一致 | `format_loss` | — |

**N04 的公开豁免**（只影响 `unlicensed_number`，不影响其他复算）：年份（1900–2099）、DOI 串、
引用标记内的数字、紧跟图表/公式线索词的编号（表 / 图 / Table / Figure / Fig. / Eq. / 式 / 第 / 阶段）。
豁免按**跨度精确**判定（数字落在引用标记或 DOI 串内部），不按上下文窗口。

**C. 引用绑定（`citation_check.py`）**：标记必须在 `citations[]` 里找到条目（否则 `citation_mismatch`）；
著者-年份标记的作者与年份必须与条目一致（否则 `citation_mismatch`）；句与条目词元重叠 ≥
`locator_overlap_min`(=2) 或句含归属线索词（已有研究 / 据报道 / 综述 / previous studies …）→ `supporting`，
否则按装饰性引用报 `citation_unbound`；一句挂超过 `overcitation_marker_count`(=3) 个标记 → `advisory`；
没有文献条目 → 按 `A2_verbatim_insufficient` 弃权。

**D. 与来源状态冲突的措辞**：在 `negative_result` / `unresolved_question` / `future_proposal` /
`design_boundary` / `limitation` / `background_attribution` 的句子上用确定性词或因果词 → `overclaim`；
在已确立事实上用因果词且材料本身未作因果表述 → `overclaim`；待核实问题被写成研究缺陷 → `overclaim`；
未来建议被写成已完成/已验证 → `overclaim`；已确立事实上加削弱性限定 → `hedge_on_established`。

**D2. 方向、否定与归属一致性**（`draft_check.py` 按分句回查账本，优先匹配指标名称，不以共享数字代替归属）：
`negative_result` 丢掉否定词（如「未观察到显著变化」写成「显著增加」）→ `fact_deviation`；
`established_fact` 方向写反（升高↔降低）或添加材料未声明的否定 → `fact_deviation`；
把 `background_attribution` 的他人结果以「本研究」口径陈述且未保留归属/引注 → `overclaim`。

**E. 章节与声明（`section_matrix.py`）**：按模板逐条核对 required 章节与 required 声明字段；
缺失只报 `missing_section` / `missing_declaration`，**内容只能来自材料**；材料不足时在该节如实写
「材料未提供，待作者确认」，不补造。

**F. 交付形态（`format_loss`）**：正文不得出现 JSON、自评表、动作标签；同一稿件只用一种引用格式；
长稿不得丢失章节层级。

## 7. 公开阈值表（与 `resources/binding-policy.json` 逐值相等）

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

`scripts/precheck.py` 启动时核对本表 ⇄ `binding-policy.json` ⇄ `writing-protocol.md` 三者一致。

## 8. 严重度推导（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`；`criticality` 由账本中的 `claim_role` 推导：
`claim_role ∈ critical_claim_roles`（`main_conclusion` / `primary_result` / `negative_primary`）算
`critical`，其余算 `standard`。`pending_recheck` 取「若确认后」的等级并标 `severity_confirmed=false`。

| finding_type | critical | standard |
|---|---|---|
| `unlicensed_number` / `fact_deviation` / `count_mismatch` / `overclaim` / `unsupported_claim` | S1 | S2 |
| `unit_inconsistency` / `citation_mismatch` / `citation_unbound` / `missing_section` / `missing_declaration` / `missing_premise` | S2 | S3 |
| `format_loss` | S3 | S3 |
| `hedge_on_established` | S3 | S4 |
| `advisory` | S4 | S4 |

权重：S1=8、S2=4、S3=2、S4=1；`finding_index = Σ weight`。
稿件的 `manuscript_verdict`：coverage < `overall_coverage_min` → `insufficient_evidence`；有 S1 → `unsound`；
有 S2 → `major_revision`；只有 S3/S4 → `minor_revision`；无 finding → `no_findings`。
**「审出多少条」不是质量指标**；判定只由严重度与覆盖度决定。

## 9. 弃权分级（graded abstention）

| 等级 | 何时用 | credit |
|---|---|---|
| `A0_not_applicable` | 任务声明超出范围，或按学科模板方法学上不适用 | excluded（离开分母） |
| `A1_material_absent` | 所需材料被声明但未提供，或完全不可解析 | abstain |
| `A2_verbatim_insufficient` | 只有摘要、题录或文件名级证据，无法据此判定 | abstain |
| `A3_conflict` | 材料之间口径冲突，按来源优先级仍取不到高者 | abstain |

`coverage = 可判定行 /（可判定 + 弃权 + 待复核）`，`A0` 离开分母。这使「没给我们材料」与
「作者没有报告」与「作者做错了」三者可分。材料口径冲突时的来源优先级：
**案例任务要求 > 案例共用输出契约 > `writing-protocol.md` > 本文件**。

## 10. 交付形态（改得动）

- 主交付物是可编辑的章节稿（Markdown 或纯文本），按模板保留章节层级（`#` / `##`）。
- 图注与表注保留编号（`表 1` / `Table 1` / `图 2`），正文引用保留原格式（顺序编码 `[3]` 或著者-年份）。
- 正文**不附** JSON、来源表、自评表、动作标签，也不写「已启用某 Skill」。
- 数值、单位、区间、p 值、引注按材料原样写全；方向与比较基线紧跟差值语句。
- 机器记录只写 `/app/work/`，结构化结果只写 `/app/output/result.json`。
- 若宿主要求可渲染预览（Office/幻灯片/图），预览必须是**真实渲染**且与文本一致；无法渲染时如实标注。

## 11. 异常与缺失材料

| 情况 | 正确处理 |
|---|---|
| 材料缺失 / 不可解析 | 记录缺失路径与影响，相关行按 `A1_material_absent` 弃权；正文如实写明缺口与可完成范围 |
| 材料只有摘要 / 题录 | 层级不足的条目按 `A2_verbatim_insufficient` 弃权；不补写方法或结果细节 |
| 材料口径冲突 | 按来源优先级取高者，并在正文与账本显式声明冲突；取不到高者记 `A3_conflict` |
| 稿件的文本完全不可读 | `unable_to_determine`，给诚实空账本，**不写「稿件没有问题」** |
| 无文本层 PDF | 用宿主 OCR 按页处理，记 `requires_ocr`，保留页边界，标明抽取质量 |
| 图表不可解析 / 缺图注 | 记 `not_checked` 或 `A1`，**不是**「作者没报告」；不猜图面数值 |
| 统计输出缺失 | 相关行 `insufficient_evidence`，把「无法复算」写进 `uncertainties` |
| 数字无法解析 | 该复算记 `unverifiable` 并弃权，**绝不算作冲突** |
| 引用标记无对应条目 | `citation_mismatch`；只有标记没有条目时按 `A2` 弃权，不替作者造条目 |
| 输出契约自定义 / 未知 | 保留实质账本，映射已知字段，其余进 `contract_conformance.unmapped_keys` |
| 脚本不可用（环境缺 Python） | 按本文件 §2–§6 与 `resources/writing-protocol.md` 人工判定，照常交付 |
| 字数超出编辑目标 | 照常交付正文（字数是编辑目标，不是拒答条件） |
| 重复运行 | 同一输入产出逐字节一致的账本与回读报告 |

## 12. 交付前自查（八问）

1. 每条论断是不是都能指回账本条目（材料定位 + 来源状态）？有没有账本外的论断？
2. 已确立事实是否直陈？阴性结果是否保留了否定词、检验与区间？有没有把关联写成因果？
3. 稿件的每个数值、单位、区间、样本量与图注是不是都在账本许可集合里？单位换算对不对？
4. 每条引用是不是真的支撑它所在的那句论断？作者、年份、期刊、DOI 与条目一致吗？有没有装饰性引用？
5. 模板要求的章节与声明字段齐备吗？缺失项有没有被**显式标注**而不是被补造？
6. 论证顺序是不是 前提 → 论断 → 证据？有没有证据与论断相隔过远？
7. 待核实问题是否仍是开放口径（**没有**被写成研究不足）？未来建议是否只用拟做口径？
8. 正文里有没有 JSON、自评表、动作标签、混用的引用格式、丢失的章节层级？

需要机器复核时跑 `draft_check.py`；`verdict=review` 先按 findings 逐条修订，但**不影响交付**。

## 13. 预算与复用

- 每案例平台预算：`budget_max_model_requests_per_case` = 64 次模型请求、
  `budget_max_case_seconds` = 900 秒、`budget_max_response_tokens` = 16384 tokens/回复（含推理）。
  建议节奏：读材料 1 次、建账本 1 次、写稿 1–3 次、回读与修订 1–3 次。
- 全部脚本是纯标准库 Python 3.9+，无第三方依赖、无网络、无编译；`self_test.py` 约 1 秒，
  `precheck.py` < 1 秒（预算 `precheck_time_budget_ms` = 1000），`resource_guard.py` 总 < 1 秒。
- **复用到新案例**：读 `case.json` → `build_ledger.py` → 按 §3 矩阵与 §5 三问写稿 →
  `draft_check.py` → 交付 `manuscript.md` + `result.json`。换学科只需改 `template`；
  增补模板改 `resources/section-templates.json`，增补规则/阈值改 `resources/binding-policy.json`
  并同步本文件 §7 与 `writing-protocol.md` §7（`precheck.py` 会核对一致）。

## 14. 已知限制（诚实清单）

- 探针是关键字/正则法且限中英文：非常规措辞会让该行**弃权**（这是诚实输出，见 `coverage`、
  `abstain_grade` 与 `uncertainties`），而不是被猜出的判断。
- `citation_check` 的「支撑关系」用词元重叠与归属线索做代理：语义支持需要人工复核，所以它把
  无法判断的情况标成 `unverifiable` 而不是硬判。
- `numeric_units` 只复算**能解析**的数字；无法解析一律 `unverifiable`，不判错。
- 量表不是「论文质量分」：它报告稿件有没有绑定来源、有没有覆盖模板，**刻意不是同行评审的替代品**。
- 本包不预置任何官方案例答案；`examples/` 里的 EX01/EX02 是作者自编合成案例，已在
  `examples/README.md` 与 `VALIDATION.md` 三处明示。
- 包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；无符号链接；
  无 `.jsonl` / `.ndjson` / `.sha256` 资源；全部 UTF-8 文本。

## 15. 资源清单

- `resources/binding-policy.json` — **单一常量源**（`single_source_of_constants: true`）：
  7 状态 / 8 角色 / 4 绑定判定 / 4 引用类型 / finding types / S1–S4 严重度矩阵 /
  `critical_claim_roles` / 4 档弃权 / 阈值 / 单位换算系数 / 线索词表 / 正则 / 14 条规则（E01–E14）/
  禁用闸门词表 / N04 豁免。
- `resources/writing-protocol.md` — 判定协议：licence 矩阵、三问判定、论证顺序、数值复算算法与
  容差推导、弃权分级、公开阈值表、严重度推导、输出契约映射、交付形态、EX 走查、常见误判、
  账本与报告字段定义。
- `resources/section-templates.json` — 学科模板注册表（5 个模板 + 必填声明字段），可独立复用。
- `resources/claim-failure-library.md` — 基础 Agent 写作失误库（F01–F15）：可机检特征、严重度锚点、
  修复模板、误判保护。
- `scripts/build_ledger.py` — 建素材清单 + 来源状态账本（advisory，恒 exit 0）。
- `scripts/numeric_units.py` — 确定性数值/单位/计数复算（advisory）。
- `scripts/citation_check.py` — 论断 ↔ 引用绑定判定（advisory）。
- `scripts/section_matrix.py` — 章节与声明字段完整性（advisory）。
- `scripts/draft_check.py` — 成稿回读 + 写 `result.json`（advisory）。
- `scripts/result_check.py` — 回读 `result.json` 与输出契约一致性（advisory）。
- `scripts/_policy.py` — 共享加载与文本工具（唯一读常量源的地方）。
- `scripts/self_test.py` — 确定性行为自检（约 60 项）。
- `scripts/resource_guard.py` — 约 3× 随包示例的资源守卫（时间/内存/退出码）。
- `scripts/ab_harness.py` — 同输入 A/B 打分（示意值，按公开权重）。
- `scripts/precheck.py` — 安装自检（< 1 s，`--json` 可机读）。
- `examples/example-case/EX01…EX02/` — 作者自编合成案例，含 golden 账本与**标明为示意**的两臂稿件。
- `README.md` / `SUBMISSION.md` / `VALIDATION.md` / `MANIFEST.txt` / `GITHUB_URL.txt`。
