# SUBMISSION — methods-statistics-review-ledger（研究方法与统计审查）

> 提交包只含文本类文件；无 pdf/docx/pptx；无账号凭证或 API Key。

## 一、好任务：这道题解决什么真实问题

稿件进入发表流程前的最后一关是**研究方法与统计审查**。这一步的产物不是读后感，而是一份能交给
作者逐条回复的审查单：问题在哪一段、属于哪一类缺陷、严重到什么程度、依据是什么、应该怎么改。

现有 AI Agent 在这个场景里的典型失效有三种，题面已经点明：

1. 说"统计方法不当""建议补充样本量说明"，却指不出第几节、哪张表、哪一句；
2. 把"作者没有报告"和"作者做错了"混为一谈；
3. 把可接受的写法判成硬伤，把真正的硬伤写成建议。

判断是否做对的标准也因此只有三条：每条意见能否落回稿件原文的具体位置；严重度是否与缺陷性质匹配；
复核人能否按记录独立重跑得到同一份审查单。这个任务真实、高频、可检查，而且"能否复核"本身就是可机检的。

## 二、好作品：Skill 怎么用、关键流程、输入输出、适用条件

**用法**（详见 `README.md` 与 `SKILL.md`）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py                     # 安装自检 < 1 s
python3 /skills/weekly-skill/scripts/review_ledger.py \
    --case /input/case.json --spec /app/work/numeric-claims.json \
    --out /app/work/review.json --markdown /app/work/review.md \
    --result /app/output/result.json                                   # 账本 + 契约结果 + 审查单
python3 /skills/weekly-skill/scripts/result_check.py \
    --result /app/output/result.json --ledger /app/work/review.json \
    --case /input/case.json                                            # 回读（clean / review）
```

**关键流程**：① 材料清点（路径/字节/sha256/抽取质量）→ ② 设计剖面识别 → ③ 27 条核心检查点
（5 个检查面）+ 该剖面的类型特有检查点，并**按剖面把方法学上不适用的检查点移出分母** →
④ 每条判断锚定到**真实存在的原文片段**并在被引范围内复检 → ⑤ 由公开矩阵**推导**严重度 →
⑥ 对材料里能解析的数字做**确定性复算** → ⑦ 分级（本次审查完备度 vs 稿件判定，两个问题分开）→
⑧ 诚实声明待复核/未检查/不适用。

**输入**：`/input/case.json` + `task.md` + 它指名的材料（Markdown/文本/JSON；PDF 走宿主 OCR）。
可选的 `--spec` 让 Agent 把从材料读出的数字与主张声明出来（带 locator + verbatim quote）。

**输出**：`result.json` 的三块结构正好对应题面三行输出要求——`result.review_report` 审查报告、
`result.evidence_and_boundaries` 依据与边界、`result.run_status` 结果状态（通过/问题/待复核/未检查/不适用）；
另有 `review.json`（实质账本）与 `review.md`（人读审查单）。

**适用条件**：给定稿件的设计/变量定义/统计方法/样本量与效能/结果报告审查；需要定位、类型区分、
严重度分级、数值复算与二次复核的场景。**不适用**：文献检索与综述、翻译、润色、代写审稿结论、
投稿决策、替作者重跑分析、判定科学结论是否为真。

## 三、好效果：对照与增益

`examples/example-case/` 下三个作者自编合成示例（**明示为示意，不是官方案例、不是官方答案**），
每例同时存放两臂输出：

| 示例 | 材料深度 / 设计 | Skill 臂（示例） | 对照臂（基础 Agent 式） |
|---|---|---|---|
| `EX01` | 全文 / 队列 | 39 行、coverage 0.974、7 条复算冲突、verdict `unsound`（S1 2） | 5 条无定位的口语化意见，一律 critical/major，含 1 条**不存在于原文**的引文 |
| `EX02` | **只有摘要**，且案例声明的统计输出文件未提供 | 30 行：11 待复核 + 17 未检查 + 2 不适用，coverage 0.0 → `insufficient_evidence` | 3 条印象式意见，未区分"作者未报告"与"材料未提供" |
| `EX03` | 全文 / 随机对照试验 | 30 行、coverage 1.0、0 条复算冲突（不制造假冲突）、verdict `unsound`（S1 1） | 5 条意见，把已满足的随机化/盲法也一并挑刺，全判重大缺陷 |

**同输入 A/B（示意值，`scripts/ab_harness.py`，按题目子权重打分）**：

```
effectiveness  baseline  9.61  skill 36.59  (max 40)
usage_gain     baseline  0.00  skill 19.99  (max 25)
innovation     baseline  0.00  skill 12.31  (max 15)
reliability    baseline  0.50  skill 10.00  (max 10)
ecosystem      baseline  3.74  skill 10.00  (max 10)
TOTAL          baseline 13.85  skill 88.89  (max 100)
人工回查行数    baseline  5   ->  skill  1
```

打分**完全机械化**：覆盖了 27 条核心检查点的多少条、有多少段引文通过位置校验、严重度是否等于公开
矩阵的推导值、是否落盘/自描述，都是可复算的属性；对照臂的引文经 `evidence_check.py` 会判为
`not_found`。**它们是示意值，不是平台分数、不是官方白板**；平台六次 A/B 实测由组织方运行。

**公平性**：两臂使用**同一份材料、同一份任务说明、同一模型、同一资源预算**；Skill 臂唯一的额外
输入是本包（也就是被评测的成果本身）。本地 A/B 的原始运行记录只用于开发性证据，不随包发布。

### 关键增益点（可机检）

1. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`（5 类缺陷 × 2 档
   criticality 全公开）。实测 EX01 得到 S1 2 / S2 8 / S3 5 / S4 2，而不是"全是重大缺陷"。
2. **确定性数值复算**（12 类）含**统计量四舍五入的容差传播**：不加这一步，`F(2,45)=3.21, p=0.049`
   会被算出假冲突（见 `resources/review-protocol.md` §6）。
3. **三态证据语义**：`error`（做错了）/ `insufficient_evidence`（没报告，附 `absence_check`）/
   `not_checked`（材料没给）/ `pending_recheck`（不足以判断）四者分离——EX02 就是这条的直接演示：
   材料只有摘要时，它给 11 条待复核 + 17 条未检查，而不是编造 28 条意见。
4. **片段锚定 + 位置复检**：每行 quote 都是真实文件切片，由独立脚本在**被引范围内**复检；
   `misplaced` / `not_found` 一律封顶为待复核并单列一行（`.R` 后缀），编造的引文无法通过。
5. **设计条件适用性**：按 13 个剖面把不适用的核心检查点移出分母并说明由谁覆盖，
   避免对队列研究误判"没有随机化/盲法"（EX01 的 D1.3 即此）。

### 未覆盖项（诚实清单，详见 `VALIDATION.md` §8）

官方 3 个固定案例的真实运行与官方评分/白板对照由平台提供；本轮不做真双盲；探针词表的中英文覆盖有限；
PDF/OCR 依赖宿主工具；本轮未发布 GitHub、未正式提交（由主 Pi 执行）。

## 四、GitHub 公开链接

见包根 `GITHUB_URL.txt`（第一行为仓库路径，第二行为相对文件路径 `SKILL.md`）。
发布与匿名可访问性回读由主 Pi 执行。
