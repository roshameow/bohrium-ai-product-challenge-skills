# SUBMISSION — argument-logic-review-ledger（论文逻辑与论证审查）

> 提交包只含文本类文件；无 pdf/docx/pptx；无账号凭证或 API Key。

## 一、好任务：这道题解决什么真实问题

论文里最难查的不是错别字和格式，而是**主张与证据之间的断裂**：一段文字读起来通顺、引用格式规范、
数据也齐全，结论的强度却超出了数据能支撑的范围；引用的文献并不支持所引的那句话；研究方法回答不了
研究问题；引言承诺要分析的问题在结果章节没有交付；讨论用因果表述描述一个只能说明相关性的设计。

题面把现有 Agent 的失效讲得很清楚：把审查做成摘要复述（"本文结构完整、论证较为充分"）、定位只到
章节名、把作者有意设置的对照与明确标注的假设情形误判为自相矛盾、严重度一律写"中"、建议不可执行、
长文截断后仍宣称完成审查。判断做没做对的标准因此只有三条：**报出的问题是否真实存在并能回到原文某一句；
定位是否精确到评审可以直接核对；修改建议是否可执行。**

这个任务真实、高频、可检查——而且"能否复核"本身就是可机检的：位置能不能被独立验证、严重度能不能从
公开规则推导、同样的输入能不能跑出同一份审查单。

## 二、好作品：Skill 怎么用、关键流程、输入输出、适用条件

**触发**：任务要求对给定论文做逻辑与论证审查，并逐条给出位置、类型、严重度、依据与修改建议时加载。
典型触发词：论文逻辑审查、论证审查、推理链、主张—证据对齐、章节一致性、严重度分级、可复核审查单。

**用法**（详见 `README.md` 与 `SKILL.md`）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py                       # 安装自检 < 1 s
python3 /skills/weekly-skill/scripts/argument_ledger.py \
    --case /input/case.json --spec /app/work/claims.json \
    --out /app/work/review.json --markdown /app/work/review.md \
    --result /app/output/result.json                                   # 账本 + 契约结果 + 审查单
python3 /skills/weekly-skill/scripts/argument_audit.py --text <material> --json   # 14 类确定性复算
python3 /skills/weekly-skill/scripts/chain_extract.py  --text <material> --json   # 论证链 + 声音
python3 /skills/weekly-skill/scripts/result_check.py \
    --result /app/output/result.json --ledger /app/work/review.json \
    --case /input/case.json                                            # 回读（clean / review）
```

**关键流程**：① 材料清点（路径/字节/sha256/抽取质量）→ ② 体裁判定（10 类，含 other）→
③ 27 条核心检查点（5 维度：主张抽取 / 证据支撑 / 推理链 / 章节衔接 / 严重度与修订）× 6 类审查面
（事实核验 / 引用支持 / 方法设计 / 统计报告 / 论证链 / 学术规范）→ ④ **论证链抽取**
（claim ← warrant ← premise ← evidence + 7 条公开 link rule）→ ⑤ **14 类确定性复算**
（量词范围、因果-设计、显著性-方向、引用可解析、承诺-交付、术语歧义、跨章数值、百分比三数、
样本量闭合、双单位、图表引用、结论新颖度、方向符号）→ ⑥ 每条判断锚定**真实原文片段**并在被引范围内
独立复检 → ⑦ 由公开矩阵**推导**严重度（结论层错误可升一档并记录）→ ⑧ **三守卫**过滤误判
（声音 / 对照 / 材料）→ ⑨ 分级（审查完备度 vs 稿件判定，两个问题分开）→ ⑩ 诚实声明
待复核 / 未检查 / 不适用。

**输入**：`/input/case.json` + `task.md` + 它指名的材料（Markdown/文本/JSON；PDF 走宿主 OCR，
无文本层记 `requires_ocr` 并按页处理）。只读真实文件，不按文件名或标签猜内容。

**输出**：`/app/work/review.json`（账本）、`/app/work/review.md`（人类可读审查单）、
`/app/output/result.json`（按案例 `output_contract` 映射，保留准确 `case_id`），
含题面要求的三行：`review_report`（逐条问题 + 主张清单）、`evidence_and_boundaries`（依据与边界）、
`run_status`（通过/问题/待复核/未检查/不适用），以及 `status`、`uncertainties`、`changes`。

**适用条件**：论文/科研材料的逻辑与论证审查。**不适用**（题面排除，本作品也不做）：文字润色、
查重与学术不端判定、参考文献格式规范、原始数据重分析、投稿策略与期刊选择、全文翻译。

## 三、好效果：对照、证据与边界

**机制上的具体增益（可机检）**

1. **主张—证据逐条对齐**：把论证抽成 claim ← warrant ← premise ← evidence，缺失环节落成可复核定位
   （`evidence.argument_chains`），基础 Agent 通常只给一段通读感想。
2. **确定性检查**：14 类只用可解析字面量的复算，把"量词越界""相关当因果""P=0.32 却说显著"
   "引言承诺 3 项只交付 1 项""31/52 印成 48.1%""引用 [3] 无条目""正文引用表 3 但无该表"
   这类问题变成带 observed/recomputed/limit/locator 的行，而不是形容词。
3. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`，5 类缺陷 × 2 档 +
   一步升级规则，杜绝"一律中"和"把硬伤写成建议"。
4. **三守卫防误判**：把题面点名的三类误读（对照、假设情形、转述观点）做成机械降级规则，
   并把降级动作写进行内 `misjudgement_guard`。
5. **弃权是输出**：`insufficient_evidence`（作者未报告）/ `not_checked`（材料没给）/
   `pending_recheck`（不足以判断）分离，且**不因为某一行的不确定而让整次运行失败**。

**同输入 A/B（示意值）**：`scripts/ab_harness.py` 用题面自己的子权重对同一输入的两臂机械打分。
两臂都存放在示例目录并标 `_illustrative_notice`。示例三例的结果（基础臂 → 本 Skill 臂，满分 100）：

| 案例 | 基础 Agent 臂 | 本 Skill 臂 | 需人工回查原文的行数 |
|---|---|---|---|
| EX01 | 5.50 | 75.37 | 6 → 1 |
| EX02 | 5.50 | 82.06 | 3 → 0 |
| EX03 | 5.50 | 78.06 | 3 → 0 |

打分只看两条可复算的性质：**覆盖了多少条公开检查点**与**多少条结论能被第三方重新定位**。
基础臂是作者按"基础 Agent 风格"写的同输入对照（自由文本意见、单一严重度、只到章节名、
无 verbatim 片段、无覆盖记录），它的低分主要来自不可复核，而不是"没发现问题"。

**可靠体验**：同输入重复运行逐字节一致（`self_test` 断言）；13 种材料形态（全文 / 仅摘要 /
声明缺失 / 空文件 / 二进制 PDF / 坏 JSON / 自定义契约 / 理论论文 / 伪造片段 / 转述观点 /
声明超出范围 / 无法解析的数字字面量）都有明确处置，见 `tests/case_shape_matrix.py`；
所有入口恒 exit 0，缺文件、缺材料、解析失败都记进结果而不是报错退出。

**边界（不夸大的部分）**：探针是关键字/正则法且限中英文，非常规措辞会让该行弃权——弃权是诚实输出，
可见于 `coverage` 与复核队列。被引文献原文不在材料内时只能记 `pending_recheck`，不猜它是否支持观点。
官方 3 个固定案例、白板与平台评分**由平台提供**，本作品不预生成、不冒充；示例全部是作者自编的合成材料，
并明确标注为示例。A/B 总分是示意值，**不是平台分数**。
