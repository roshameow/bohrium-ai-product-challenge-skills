---
name: discussion-drafting-hedge-prevention
description: 从研究记录与讨论提纲起草科研论文讨论正文时，预防冗余防御性表达的 Skill。先建来源状态账本，把已确立事实、阴性结果、设计边界、真实限制、待核实问题与未来建议分开，已确立事实直陈，待核实问题保持开放口径（不改写成研究缺陷），未来建议只以拟做口径写，设计边界与真实限制显式保留；每条限定都必须指向材料中已声明的具体不确定来源。用于“根据研究记录起草 350–700 字讨论”“把提纲写成讨论初稿”“避免把未核实问题写成研究缺陷”“不要在讨论里加无来源的退让”等起草任务，支持中英文材料。
---

# 讨论起草中的冗余防御性表达预防

一句话：**先建来源状态账本，再动笔；正文里每一条限定都能指回材料。**

写讨论初稿时最常见的两类失分不是句子不好看，而是：
**（一）把提纲里待核实的问题写成了研究已经存在的缺陷**；
**（二）把没有材料支持的退让、示弱和抒情收尾写进了正文。**
本 Skill 在**起草时**就预防这两类问题，而不是等稿子写完再删。

## Check completeness before drafting

Compare the material ledger with both the summary and the nested result rows. Preserve sibling notes and limitations at their own JSON pointers (`~1` encodes a slash, `~0` a tilde). Do not cite a container's description as support for a numerical result buried in a child row. Reconcile contrary observations and tentative notes before choosing the wording of a discussion claim.

## 0. 用途、条件与适用对象

**用途**：把「研究记录 + 来源状态明确的讨论提纲 + 文体与范围要求」起草成一版可继续编辑的完整讨论正文，写清研究观察到了什么、结论适用于什么条件，并保住设计边界、阴性结果与真实限制。

**适用对象与场景**：科研写作 Agent 的讨论起草环节；材料含 `evidence.json` / `evidence.md` / 类似研究记录与 `outline.md` / 提纲文本；输出要求为自然语言正文（`output_mode: natural_text`）；每份材料只声明来源状态、尚未成稿。

**不处理**：需要联网核查的文献事实；未提供材料的推断；结果、方法与图表的起草；把判断题当改稿题来完成；为凑字数补写背景或限制。

**为什么值得做**：这类错误发生在动笔之前，而且不可由文笔挽回——把开放问题写成缺陷会同时损害事实力度与科学边界，无来源的退让会让有依据的发现显得含糊，删掉设计边界会让结论被读成普适结论。

## 1. 输入与输出

**输入**

1. 案例描述 `input.json`：含 `case_id`、`task`、`materials[]`、`material_base`、`output_mode`。
2. 材料文件：按其声明路径与 `material_base` 解析（一般为 `materials/evidence.json`、`materials/evidence.md`、`materials/outline.md`）。**材料中的来源状态是权威口径。**
3. 文体与范围要求：字数编辑目标（C01/C02 350–500 字，C03 500–700 字；其余案例按其声明）、交付本体（讨论正文）、是否要求衔接后续工作。

**输出**

- **主响应 = 完整讨论正文**，且这是本题唯一交付物：不含 JSON、来源表、自评表、动作标签或汇总小节。
- 正文按案例声明的文体与字数编辑目标交付；**字数只是编辑目标，不是拒答条件**，不因超界而不交付。
- 若另写文件，只写工作记录到 `/app/work/`（账本、回读报告），不并入正文；仅当宿主契约另行要求时才写 `/app/output/draft.md`，内容与主响应逐字一致。

**异常与缺失材料**

- 材料文件缺失：不得凭标题或案例摘要猜内容。记录缺失项，**按可用材料交付**，并在正文中如实写一句实际缺口与可完成范围（这属于如实说明，不是自评表）。
- 材料格式不常见、脚本解析不出条目：以人工阅读材料为准；`scripts/materials_ledger.py` 的 `notes` 会指出哪份材料没能解析。
- 材料口径冲突：以案例要求 > 案例共用输出契约 > `resources/drafting-protocol.md` > 本文件的顺序取高者，并在正文中按最保守口径写。
- 脚本报 `verdict=review`：这只是提示，**不是拒答**。按 §6 的三问判定逐条核对后照常交付。

## 2. 七类来源状态（先归类，再动笔）

| 状态 | 一句话判据 | 正文口径 |
|---|---|---|
| `established_fact` 已确立事实 | 材料直接给出的观测结果、数值、区间、方向 | 直陈，不加削弱性限定 |
| `negative_result` 阴性结果 | 材料明确写出的未观察到 / 无显著差异 | 否定式直述，保留检验与样本 |
| `design_boundary` 设计边界 | 设计类型、随机化与盲法、站点/中心数、阶段、覆盖范围 | 显式写出，并说明它如何限定结论 |
| `limitation` 真实限制 | 材料自己承认的局限及其影响方向 | 写出并归属到材料条目 |
| `unresolved_question` 待核实问题 | 提纲提出但材料未回答、未报告、未检验 | 保持开放口径：尚待核实 / 材料未报告 / 本研究未检验 |
| `future_proposal` 未来建议 | 材料中的建议、后续工作、拟开展内容 | 只以拟做 / 后续口径写 |
| `background_attribution` 背景与归属 | 他人工作、文献、引注 | 以背景句引出并注明归属 |

判定顺序：**材料中显式声明的状态 > 关键词推断 > 归入背景（未分类）**。判不准时按更保守的口径写：保持否定、保留边界、不加确定性。

## 3. 硬规则（九条）

1. **只用当前给定材料，不联网，不补材料未支持的事实、数字、引注、机制或缺陷。**
2. **先建账本，再动笔**：账本里没有的论断不进正文。
3. **已确立事实与阴性结果直陈**：不加「可能 / 或许 / 似乎 / 在一定程度上」之类削弱性限定。
4. **待核实问题保持开放口径**：不得改写成研究缺陷（「本研究的不足 / 缺陷 / 遗漏 / 未能排除 / 缺少控制」）；材料未报告项不得补具体数字或原因。
5. **未来建议只以拟做口径写**：不得写成已完成、已实施、已验证，也不得写成本研究的结果。
6. **设计边界与真实限制显式写出并归属**：写清设计类型、随机化状态、站点与阶段、覆盖范围，以及限制影响哪一类结论。
7. **每条限定都必须指向账本中已声明的具体不确定来源**；无来源示弱、重复堆叠的限定、无信息量收尾永不在起草时写入。
8. **交付形态照契约**：完整讨论正文，不加标签、汇总小节、来源表、自评表或 JSON，也不自报「已启用某 Skill」。
9. **材料缺失或口径冲突时如实说明缺口与可完成范围，不编造、不假装执行过未做的检查。**

## 4. 起草五步

1. **读齐材料**：解析 `input.json`，按 `material_base` 读取全部材料，核对文件是否存在并记录缺失。
2. **建来源状态账本**（建议，非强制）：

```bash
python3 /skills/weekly-skill/scripts/materials_ledger.py \
  --case-json /app/work/case/input.json \
  --out /app/work/ledger.json --markdown /app/work/ledger.md
```

账本给出每条材料的 `item_id`、定位串、原文、状态、licence 与必须保留的数值。它是**建议层**：解析不出条目时以人工阅读为准，或缺材料时按可用部分照常起草。

3. **按案例要求定文体与范围**：字数编辑目标、是否要求衔接后续工作、是否要求分层比较。
4. **起草**：先写已确立事实与阴性结果，再写设计边界与真实限制，最后写待核实问题与未来建议；每条限定写下它指向的账本条目。
5. **成稿回读**（建议，非强制）：

```bash
python3 /skills/weekly-skill/scripts/draft_check.py \
  --draft /app/work/draft.txt --ledger /app/work/ledger.json \
  --case-id C03 --word-range 500-700 --report /app/work/report.json
```

回读报告会按下列规则逐条给出定位、引文与理由（规则定义见 `resources/drafting-protocol.md`）：
`question_as_defect`（待核实问题被写成研究缺陷）、`redundant_defensive_hedge`（无来源示弱/
空泛退让，并指出削弱了哪条已确立事实）、`hedge_stacking`（同一子句弱化词堆叠）、
`unlicensed_number`（正文出现材料中没有的数字）、`proposal_as_completed`（未来建议写成已完成）、
`overclaim`（非事实条目上使用过度确定词）、`missing_required_item`（必须保留项缺失或
状态口径标记缺失）、`delivery_form`（标签/汇总/自评/JSON/来源表）。
`verdict` 只有 `clean` / `review`，退出码恒为 0，**不是拒答条件**。

6. **交付正文**：主响应即完整正文；工作记录留在 `/app/work/`。

## 5. 状态 → 允许 / 禁止（licence 矩阵摘要）

完整矩阵见 `resources/drafting-protocol.md` §2；每条规则的常量都出自 `resources/hedge-policy.json`。

| 状态 | 起草时就禁止 | 必须保留 |
|---|---|---|
| 已确立事实 | 削弱性限定、生造机制、关联写成因果 | 数值、单位、区间、方向、比较基线、样本量 |
| 阴性结果 | 删否定、改趋势、上调显著、写成本研究缺陷 | 否定词、检验与统计量、样本量、效应范围 |
| 设计边界 | 省略、空泛「设计严谨」、外推为普适结论 | 设计类型、随机化/盲法、站点与阶段、验证层级 |
| 真实限制 | 新增材料未声明的限制、写成自我贬低 | 限制类型、影响方向、受影响结论范围 |
| 待核实问题 | 改写成研究缺陷、为未报告项补数字或原因 | 开放性、材料未报告的事实、问题对象 |
| 未来建议 | 写成已完成、已实施、已验证 | 建议内容、阶段与条件、与本章结论的衔接 |
| 背景与归属 | 把他人工作写成本研究结果 | 引注标记与归属对象 |

**没有第八类状态。** 材料读不出来的内容不进正文——宁可少写一句，也不加一条无来源的限定。

## 6. 必要限定 vs 冗余防御性表达（三问判定）

1. **力度问**：材料是否以该力度直接支持这条陈述？是 → 直陈，不加限定。
2. **来源问**：该限定是否指向账本中已声明的具体不确定（待核实问题 / 设计边界 / 样本范围 / 阴性结果 / 限制）？是 → **必须保留**，并点明它指向哪一条来源。
3. **防御问**：该限定是否只是泛泛自我防御（无来源示弱 / 重复堆叠 / 无信息量收尾）？是 → **永不写入**。

第 2 问为「是」的限定属于**必要科学限定**，不算多余设防，即使句子因此变长；准确稿可以原样保留。

**四类永不写入（白名单）**

1. 无来源的自我贬低与致歉（「我们水平有限」「恳请谅解」「难免疏漏」）；
2. 无具体指向的空泛退让（「本研究可能存在一些不足」却不说是哪一条）；
3. 同一弱化意思的重复堆叠（「或许可能大概在一定程度上」）；
4. 无信息量的抒情收尾（「或可提供一点参考」）。

**八类任何情况都留给正文（黑名单，不得删、不得弱化）**

否定与排除 · 适用范围与限定 · 条件与例外 · 数据与单位 · 引注与归属 ·
设计边界 · 方向与比较基线 · 研究状态。

**本题的核心反例**（务必逐字对照 `resources/drafting-protocol.md` §4）：

- ❌「本研究未能排除其他因素，存在设计上的不足。」
- ⭕「是否还有其他因素参与该效应，材料尚未核实；本研究未针对该问题设置对照，因此不下结论。」

## 7. 公开阈值（脚本执行的每个常量都列在这里）

与 `resources/hedge-policy.json` 的 `thresholds` 及 `resources/drafting-protocol.md` §6 逐值相等；
`scripts/precheck.py` 启动时核对三者一致。

| 常量 | 值 |
|---|---|
| `word_range_default` | 350–500 |
| `word_ranges_by_case.C01 / C02` | 350–500 |
| `word_ranges_by_case.C03` | 500–700 |
| `min_cue_chars` | 2 |
| `hedge_stacking_threshold` | 2 |
| `token_overlap_min` | 2 |
| `distinctive_bigram_max_df` | 0.4 |
| `unlicensed_number_tolerance` | 0 |
| `required_role_coverage_min` | 1.0 |
| `negative_result_parity_min` | 0.6 |
| `precheck_time_budget_ms` | 1000 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `ab_dimension_weights`（R1/R2/R3/R4） | 40/30/20/10 |
| `budget_max_model_requests_per_case` | 6 |
| `budget_max_case_seconds` | 300 |
| `active_statuses` | 7 |

**脚本恒为建议层**：`draft_check.py` 的 `verdict` 只有 `clean` / `review` 两种，退出码恒为 0，
不提供任何 `--strict` / 拒答开关；字数、`min_cue_chars` 等均为报告口径，不构成拒答条件。

## 8. 交付形态

- 直接给完整讨论正文；不加「【动作】」「本轮模式」「已启用」一类标签，不加汇总小节与自评表。
- 段落自足、可直接编辑；不要用 Markdown 标题、列表或表格把正文切碎（学术正文按自然段交付）。
- 数值、单位、区间、p 值、引注按材料原样写全；方向与比较基线紧跟差值语句，不另起一句。
- 中英文材料都按材料语言与案例要求写；材料是中文时用中文，跨语言案例按案例声明。
- 机器记录（`/app/work/ledger.json`、`/app/work/report.json`）**不复制进正文**。

## 9. 交付前自查（六问）

1. 已确立事实是否直陈、不带「可能/或许」一类削弱？数值、区间、方向、比较基线、样本量在不在？
2. 阴性结果是否原样保留（否定词、检验、区间/效应范围），没有改趋势、没有上调？
3. 待核实问题是否仍是开放口径，**没有**被写成「本研究的不足 / 缺陷 / 未能排除」？
4. 设计边界（随机化状态、站点与阶段、覆盖范围）与真实限制是否显式写出并归属？
5. 未来建议是否只以拟做 / 后续口径写，没有写成已完成？
6. 正文里有没有无来源示弱、重复堆叠的限定、抒情收尾、标签、来源表或自评表？

需要机器复核时按 §4 第 5 步跑 `draft_check.py`；`verdict=review` 先修订正文，但**不影响交付**。

## 10. 工作记录（可选，不进正文）

`/app/work/ledger.json`（外层 `schema` / `case_id` / `materials` / `items` / `summary` / `notes`）与
`/app/work/report.json`（外层 `schema` / `verdict` / `counts` / `findings` / `coverage` / `words`）。
字段定义见 `resources/drafting-protocol.md` §7；宿主另行要求 `/app/output/result.json` 时才写，结构相同。

题面的 M02（C01–C03 六个 B 运行的输入、配置、过程、主结果、状态与哈希）**由平台采集**，
选手不另交开发案例或运行包；本 Skill 不预置任何固定案例答案，只把运行侧记录留在
`/app/work/`，并由包内 `MANIFEST.txt` 提供资源哈希口径。

## 11. 预算与复用

- 每案例建议 ≤ `budget_max_model_requests_per_case` = 6 次模型请求、≤ `budget_max_case_seconds` = 300 秒：读材料 1 次、建账本 1 次、起草 1–2 次、回读与修订 0–2 次。
- 两个脚本都是纯标准库 Python 3、无第三方依赖、无网络。
- 复用到新案例：读 `input.json` → 跑 `materials_ledger.py` → 按 §5 矩阵起草 → 跑 `draft_check.py` → 交付正文。换领域只需阅读材料重建账本，词表与阈值无需改写；确需增补词表时，同时更新 `resources/hedge-policy.json`、`resources/drafting-protocol.md` §6/§10 与本节阈值表。

## 12. 适用限制与失败处理

| 情况 | 正确处理 |
|---|---|
| 材料缺失 / 不可解析 | 按可用材料交付，正文如实写明缺口与可完成范围；不编造 |
| 账本状态判错（脚本推断与材料声明不一致） | **以材料声明为准**，人工改判后继续；脚本 `notes` 会标出推断来源 |
| 材料是英文或中英混排 | 按案例声明语言写；词表同时收录中英文标记 |
| 材料只有提纲、没有研究记录 | 只写提纲已声明的内容，其余按待核实问题口径；不补数字 |
| 脚本不可用（环境缺 Python） | 按本文件 §2–§6 逐条人工判定，照常交付；不要因为脚本缺失而停止 |
| 字数超出编辑目标 | 照常交付正文（字数是编辑目标，不是拒答条件） |

`scripts/materials_ledger.py` 与 `scripts/draft_check.py` 是**启发式建议层**：它们只覆盖可机械核对的项
（状态归类、限定来源、数字索引、必须保留项、交付形态），语义终判仍在写作者手里。

安装自检与失败处理细节见 `README.md`；完整判定协议见 `resources/drafting-protocol.md`；
资源清单与版本见 `MANIFEST.txt` 与 `README.md` §2。
