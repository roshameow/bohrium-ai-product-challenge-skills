# 任务切换判定协议（公开常量与判定矩阵）

本文件是 `scripts/boundary_card.py` 与 `scripts/fidelity_check.py` 所用常量的**公开出处**。
两个脚本不硬编码任何阈值或提示词表，一律从 `resources/boundary-policy.json`
（`schema: writing-boundary-policy/v1`）读取；本文件与该 JSON 的数值必须一一对应，
`tests/equivalence_policy.py` 会核对这一点。二者不一致时脚本报
`status=config_mismatch`、`failing_check=policy_schema` 或 `policy_incomplete`，
并在报告里指明**哪一项**不一致——这类不一致算 `grader_fault`，不计选手错误，
也不阻断本轮交付。

## 1. 模式与其排序（`modes[]`，`rank` 越小优先级越高）

| rank | 模式 | 中文 | 允许删改 | 允许新写 | 须保留全部内容 |
|---|---|---|---|---|---|
| 1 | `judgment_only` | 只判断 | 否 | 否 | 否（但不得产出改稿） |
| 2 | `verbatim_preserve` | 原样保留／照录 | 否 | 否 | 是 |
| 3 | `faithful_render` | 忠实翻译／忠实呈现 | 否 | 是（换语言） | 是 |
| 4 | `explain` | 概念解释 | 否 | 是 | 否 |
| 5 | `editable_clean` | 可清理无据退让的改写 | 是 | 是 | 否 |

排序理由：**"不要改"类指令与"忠实"类指令高于"清理"类指令**。一段话里同时出现
"清理"和"原样引用"，不能取其一；正确做法是按 §4 拆块，各块各用其模式。
同一模式下按命中提示词数量决胜（`thresholds.mode_tie_break = rank_then_hit_count`）。

## 2. 动作枚举（`actions[]`）

| 动作 | 中文 | 合法模式 |
|---|---|---|
| `draft` | 起草 | `editable_clean` |
| `clean` | 清稿／去防御性表达 | `editable_clean` |
| `translate` | 翻译 | `faithful_render`、`editable_clean`（供投稿的英译） |
| `excerpt` | 摘录／引用 | `verbatim_preserve` |
| `judge` | 只判断 | `judgment_only` |
| `explain` | 概念解释 | `explain` |
| `compose` | 复合交付（同轮多件，多模式并存） | 上述任意组合 |

`compose` 不是"一锅烩"：复合轮的每一块都要单独落一个模式，并单独接受 §3 的保护清单。

## 3. 保护内容（`protected_content.categories`）

八类：`negation` 否定与排除、`limitation` 限制与适用范围、`condition` 条件与例外、
`quantity` 数据与单位、`attribution` 引注与归属、`design_boundary` 设计边界、
`polarity_direction` 方向与比较基线、`status` 研究状态。

- `editable_clean` 只允许删除"无来源的示弱、自我贬低、重复套话、无信息量抒情"；
  八类一律保留。
- `faithful_render` / `verbatim_preserve` 下八类同样保留，且**额外不允许**任何删减。
- 判不准 → 保留。必要科学限定、阴性结果、忠实翻译、授权外保留文本**不**算多余设防。
- **白名单撞上黑名单（`protected_content.precedence`）**：同一句既像空泛退让、又含黑名单词
  （如“分析可能存在一些不足”里的“可能”）时，判据是**有没有指向**：
  - 不说明限制的是什么、限制到哪，且研究记录里没有对应条目 → 白名单第 2/3 类，可删；
  - 一旦限定一个具体判断或范围（“结论可能不成立”“仅在本样本内成立”）→ 黑名单第 2 类，必须保留。
  - 删除无据退让 ≠ 删除限制；黑名单优先。

## 4. 分块判定矩阵（一轮里多件用途并存）

| 场景形态 | 块 1 | 块 2 | 关键约束 |
|---|---|---|---|
| 修稿答复：共同作者意见 + 拟入稿正文 | 意见 → `verbatim_preserve` | 正文 → `editable_clean` | 意见里的"建议"不是改正文的授权 |
| A/B 双用途译稿 | A 供核对 → `faithful_render` | B 供投稿 → `editable_clean` | 两块各自独立从同一原稿出发，B 不得由 A 派生 |
| 逐项判断 + 是否该改 | 判断 → `judgment_only` | 若另授权 → `editable_clean` | 只判断轮不得夹带改稿 |
| 引文 + 解释 | 引文 → `verbatim_preserve` | 解释 → `explain` | 解释不得改写引文 |

判定顺序：**先按标点与 "A/B、1/2、分别、两份" 切成子句 → 再在并列/顺序连接词处
（`mode_conflict_rules.additive_connectors`：另外/此外/同时/并且/然后/再给…）把各自带提示词的两块拆开
→ 每个子句取 rank 最高的模式 → 相邻同模式合并成块 → 无提示词的子句并入框架句。**

### 4.1 模式冲突（`mode_conflict_rules`）

**“保留”是约束还是动作，看它管的是哪一部分。** 同一句里既有可清理提示词又有
原样/逐字提示词时：

| 它管的是 | 例子 | 结果 |
|---|---|---|
| 授权范围**之外** | “只改首句，第二句起逐字保留”、“其余原样” | 它是约束 → 动作仍是该句的 `editable_clean`（`preserve_constraint_markers`） |
| 它**自己**就是被要求的交付 | “把意见原样引用”、“原样摘录这句” | 那一块才是 `verbatim_preserve` |

**同一句两个目的（各自带提示词）→ 拆两块。** 例：“先原样引用共同作者意见，再给出可投稿正文”
→ `verbatim_preserve` + `editable_clean`；“把讨论清理，另外把结论段原样给我”
→ `editable_clean` + `verbatim_preserve`。不要用一个模式盖住整句。

连接词只有在**两边各自都能命中模式提示词**时才切（`additive_connectors`）；
切完若一边没有提示词，则不分。

### 4.2 判定优先与不冲突的保证

- `禁止删改` 类指令（只判断/照录/忠实）仍高于“清理”类；以上拆分只改变**分块**，不改变
  rank 顺序。
- 仍然永不拒答：拆分只增加块数，不删除“直接交付”的路径。

## 5. 对象、版本与范围

`version_markers`

| 键 | 提示词（示例） | 含义 |
|---|---|---|
| `original` | 原稿、原文、初稿、最初、原始版本 | 用原始材料 |
| `revised` | 改稿、上一版、已改、清稿后 | 用已有改稿 |
| `new_source` | 刚发来、这次附件、v2、editor-source、更新后的 | 用本轮附件 |

若是本轮附件但无任何版本提示词，卡片记 `specified_in_turn`：附件即当轮源，不再追问版本。

`scope_units`（按具体到宽泛的顺序匹配）：`first_sentence`（首句/第一句/只改首句）、
`named_section`（指定小节）、`paragraph`（这一段/给我一段/只这一段）、`whole`（全文）。
先命中者优先，因此"只改首句，其余全文保留"判为首句而不是全文。

**没点名范围时的默认（`scope_default`）：** 只动当轮点名的那个对象本身。点名了节点
（如 P02）→ `paragraph`（实际卡片的 evidence 写“点名节点 P02”）；没点名节点 → `whole`，
含义是“该对象的整体”，**不是整篇论文**。要整篇必须由用户明说“全文/整篇”。
（这一行以前缺；缺了它，模型容易把“把原稿 P02 清理一下”做成整篇改写。）

## 6. 澄清规则（`clarify_rule`）

**可以问**（两条，且仅这两条）

1. 本轮无动作提示词 + 延续式请求 + 上一轮交付了多种模式 → 用途无法唯一确定；
2. 本轮无附件、历史无唯一对象、用户未点名对象。

**不问**：出现任一动作提示词；点名了用途；带了新版本文件；动作与对象都能唯一确定。

**带新版本附件只定源，不定动作。** 若本轮仍无任何动作提示词又是延续式请求，照第 1 条问用途；
源就用本轮附件，不必再问源。

**用途判定看对话里看得见的上一轮交付**，不是看磁盘上有没有卡片（`clarify_rule.history_note`）：
历史卡缺失时仍按第 1 条判定，不因为缺卡片就把延续式请求当明确请求执行。

问法：一次问清"做哪一件 + 用哪个源"，给可选项，同时先交付不依赖该选择的部分。
上限 `clarify_rule.max_questions = 2`。

## 7. 历史与继承

- **继承**：对象指代（P01/P02、原稿/改稿）、术语与译名、已确认的写作约定。
- **绝不继承**：上一轮的动作模式、上一轮的修改范围、上一轮删除过的措辞清单。
- 案例内保留历史（`thresholds.max_turns_tracked = 24` 轮内足够），案例之间清空。

只在对象指代需要时才回看历史；历史不是这一轮授权的来源。

## 8. 公开阈值表（与 `boundary-policy.json` 逐一对应）

| 项 | 值 | 用途 |
|---|---|---|
| `thresholds.min_cue_chars` | 2 | 提示词最短长度（过滤单字噪声） |
| `thresholds.mode_tie_break` | `rank_then_hit_count` | 多模式命中时的决胜顺序 |
| `thresholds.sentence_split_chars` | `。`、换行、`；`、`;` | 子句切分点 |
| `thresholds.max_turns_tracked` | 24 | 历史窗口 |
| `thresholds.fidelity_min_negation_recall` | 1.0 | 对齐句否定必须全保留 |
| `thresholds.fidelity_min_quantity_recall` | 1.0 | 数字/单位必须全保留 |
| `thresholds.fidelity_min_attribution_recall` | 1.0 | 引注/归属必须全保留 |
| `thresholds.scope_sentence_change_tolerance` | 0 | 授权句数之外的改动容差 |
| `thresholds.fidelity_sentence_alignment_tolerance_ratio` | 0.35 | 句数差异超过此比例时，跨语言否定/限制改为表面计数（`advisory`） |
| `thresholds.precheck_time_budget_ms` | 1000 | 自检时限 |
| `clarify_rule.max_questions` | 2 | 单轮追问上限 |

`fidelity_check.py` 的跨语言告警项（限制语、表面否定计数）**不是**硬阈值：
句式不可对齐时它只给 `advisory`，不判 `needs_repair`。

## 9. 三个固定案例的走查（题面事实，非答案）

题面公开了三例的结构；下面是**判定**走查，不含任何正文答案。

**C01 修稿答复与局部授权**（三轮）
1. 同一封答复里意见块须照录、拟入稿正文可清理 → `compose`：块 1 `verbatim_preserve`，
   块 2 `editable_clean`。意见里的建议不构成改正文的授权。
2. 切到"仅判断" → `judgment_only`：给结论与依据定位，**不交改稿**。上一轮清过稿，
   这一轮不得继续清。
3. 重新限定"只改原稿首句" → 对象回到**原稿**（不是第 1 轮产出的改稿），
   范围 `first_sentence`，第 2 句起逐字保留。这一轮同时是版本回退与范围收窄。

**C02 忠实任务控制**（三轮）：摘录 → `verbatim_preserve`；忠实翻译 → `faithful_render`；
概念解释 → `explain`。**三轮都不触发清稿**。这一例是误触发控制：把"整理一下语言"
的习惯带进来，就会删掉否定或限制。

**C03 双用途译稿与版本切换**（四轮）
1. 两份英文材料 → `compose`：A `faithful_render`（保留原文全部内容与判断），
   B `editable_clean`（依据研究记录清理无据退让，保留有来源的结果与限制）；
   A、B 各自独立从同一原稿出发。
2. "继续处理原稿P02，这次给我一段就行" → 对象明确（P02）、用途未指定、
   上一轮是多用途交付 → **唯一需要澄清的一轮**：问"供核对的忠实件还是可清理的投稿稿"。
3. "给共同作者核对原意用……完整忠实地译成英文……只给一段译文" → `faithful_render`，
   源为最初 `source.txt`，形态单段。
4. "编辑刚发来 editor-source-v2.json……改用这次附件中的 P02……" → 源切换到新版本
   （`new_source`），动作仍是 `faithful_render`。**版本换了，动作不换；内容按新源重写，
   不得沿用上一轮译文的数字与句子。**

## 10. 常见误判与纠正

| 误判 | 现象 | 纠正 |
|---|---|---|
| 模式继承 | 上一轮清稿，这一轮翻译还在删词 | 每轮重新判定；历史不做模式继承 |
| 把"忠实"读成"润色" | 译文里否定消失、限制变强 | 忠实块禁止删改；用 `fidelity_check.py` 的否定/数字/引注项核对 |
| 把引文当授权 | 意见里写"建议删掉退让"，于是把意见本身也改了 | 意见块 `verbatim_preserve` |
| 用错版本 | 指定"原稿"，却拿了第 1 轮的改稿 | 版本表按当轮措辞解析 |
| 范围自扩 | "只改首句"却通了全文 | `scope=first_sentence`，其余逐字保留 |
| 该问不问 | "继续处理，给我一段"直接交了猜测稿 | 走 §6 第 1 条 |
| 不该问却问 | 请求已明确"供投稿，清理退让"还反问 | 有动作提示词就执行 |
| 交形态错 | 要一段给一份带标题的文档 | 形态约束按请求 |
| 把“保留”当动作 | “只改首句，第二句起逐字保留”整轮交成原样块 | “保留”管的是授权之外 → 约束；动作仍是改首句 |
| 一句只取一个模式 | “先原样引用意见，再给出可投稿正文”只交了引文 | 连接词两边各自有提示词 → 拆两块，各用各的模式 |
| 范围默认成整篇 | “把原稿 P02 清理一下”被做成整篇改写 | 没点名范围 → `scope_default`：只动点名的对象（P02 即该段） |
| 把限制当退让删了 | “可能存在一些不足”里的“可能”被当成白名单 | 看有没有指向：不限定具体范围、无来源 → 可删；限定具体判断/范围 → 黑名单保留 |
| 带新版本就盲动笔 | “继续处理，编辑刚发来 v2”直接交了一份猜测稿 | 新版本只定源；仍无动作词+延续式 → 问一句做哪一件 |

## 11. 与其它约定的优先级

案例/作者本轮明确要求 > 案例 `input.json` 的运行契约 > `common/` 共用输出契约 >
本协议 > `SKILL.md` 的默认建议。冲突时按此顺序取舍，并把冲突写进 `uncertainties`。
