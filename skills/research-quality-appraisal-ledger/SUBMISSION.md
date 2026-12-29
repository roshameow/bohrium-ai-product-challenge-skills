# SUBMISSION — research-quality-appraisal-ledger（文献研究质量评价）

## 好任务：这道题解决什么真实问题

研究者拿到一篇文献时真正要判断的是：**研究设计是否支撑它的结论、样本与统计是否站得住、
偏倚落在哪个具体环节、报告缺了哪一项，以及每条判断对应原文的哪一段**。现实里这件事主要靠个人经验：
同一篇文献换个评价人，维度划分、证据选择和风险等级经常对不上，复核时也无法逐条回到原文。

现有 Agent 的典型输出是「设计合理、样本量适中、结论可靠」式的整体评价：复述摘要、给等级但
不给证据位置、原文没报告的内容倾向补一个看起来合理的判断。结果是评价表看起来完整，
但**第二个人无法按记录复核**。

这道题值得做，因为它把「可复核」变成硬约束：判断必须锚定到真实存在的原文片段，
维度覆盖必须与该文献类型应有的检查点匹配，评价结果必须能被第二个人独立复现。

## 好作品：方案怎么用、关键流程、输入输出与适用条件

**一句话**：把一篇文献变成一份「维度—判断—证据—等级」账本，并公开所有阈值、证据优先级与弃权规则。

关键流程（每一步都可复跑）：

1. **材料清点**：`documents[]` / `materials[]` 逐个记录 role、字符数、SHA-256 与抽取质量
   （native / ocr / metadata_only / unavailable）；不改动原件。
2. **设计识别**：从 13 个设计剖面里选一个；若只有摘要支撑则标 `confidence=provisional`，
   类型特有检查点相应弃权。
3. **量表打分**：16 条核心检查点（研究设计 4 / 证据充分性 4 / 偏倚风险 4 / 报告完整性 4）
   + 该设计剖面的 3–5 条类型特有检查点；案例声明不适用者记 `not_applicable` 并离开分母。
4. **证据锚定**：每行的 `quote` 都是真实文件的原文切片，`locator` 指向页/章节；
   `evidence_check.py` 独立复检 `verified` / `misplaced` / `not_found`。
   **层级由片段实际位置决定**：表格=1、正文=2、摘要=3、题录=4、补充引用=5；
   层级 3 上限 `partially_met`，层级 4 只允许 `unclear`+弃权。每个条目还公开自己的
   `evidence_preference`（优先层级 + 优先章节），所以效应量取结果表、设计声明取研究设计段。
5. **分级**：`score = Σcredit / 可判定条目`、`coverage = 可判定/(可判定+弃权)`；
   A ≥ 0.85（且 coverage ≥ 0.75）/ B ≥ 0.65 / C ≥ 0.40 / 否则 D；coverage < 0.50 → `insufficient_evidence`；
   文献等级取四维最差者；**critical items**（`D1.2`/`D2.4`/`D4.2`/`T-DA.1`/`T-DA.4`/`T-SR.3`）判 `not_met`
   时封顶 `C`（GRADE 式降级）；语料等级取各文献最差者。
6. **显式弃权**：材料没报告的条目 → `not_reported` + `abstain_reason`，进不确定性队列与人工复核队列。
   **ABSTAIN 是评分输出，不是拒答**：条目照常列出、只降 coverage、绝不补造判断。
7. **第二复核**：`review_workbench.py --a --b` 逐条对照、记录分歧双方证据位置与裁决口径，
   反复分歧的条目沉淀为量表修订建议。

输入：`/input/case.json`（`case_id`、`documents[]`、`materials[]`、`scope`、可选 `output_contract`）。
输出：`/app/output/result.json`（`case_id` / `status` / `result` / `evidence` / `uncertainties` / `changes`
+ `contract_conformance`），主响应是逐文献的账本与等级推导。

调用与安装（3 条命令即可完成一次评价）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py                       # 安装自检 < 1 s
python3 /skills/weekly-skill/scripts/appraisal_ledger.py \
  --case /input/case.json --out /app/work/appraisal.json --result /app/output/result.json
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/appraisal.json --case /input/case.json
```

适用条件与边界：适用于对**给定材料**做可复核的研究质量评价（13 个设计剖面 + `other`，中英文材料）。
不替代同行评审、不做事实核查、不做临床/政策结论、不做实时联网检索、不对全局新颖性或最新发表作断言。
单一常量源是 `resources/appraisal-policy.json`；所有阈值、词表、检查点与规则都在包内公开。

## 好效果：有无对比、效果如何

**可复核的定位反例**：两页有相同的 Methods 标题，但第二处引文只出现在物理第 10 页。旧的范围回退在第 1 页找不到时会把第 10 页引文也判成已核实。现在按页号和完整章节取交集，并在位置不对时回报实际位置。用 `python3 -B selftest.py` 复核。PDF 使用可选本地 PyMuPDF，不再将容器字节当作研究证据；缺失页单独记录。这不是官方隐藏案例或新的模型对照实验。


**1) 同输入 A/B（示意值，两臂交付物都已落盘并明示为示例）**

同一案例输入、同一批材料、同一量表，两个臂：

- `skill` 臂 = 本 Skill 的交付（量表行 + 证据定位 + 公开分级 + 显式弃权）
- `baseline` 臂 = 同一输入下基础 Agent 式交付的确定性复现（整体评价、无证据定位、缺证据时补合理判断）

按题面 40/25/15/10/10 维度形状与公开子权重计算的示意分（按案例列出，避免平均后再平均的歧义）：

| 案例 | 臂 | 实际效果/40 | 使用增益/25 | 创新增益/15 | 可靠体验/10 | 生态贡献/10 | 合计 |
|---|---|---|---|---|---|---|---|
| EX01 | baseline | 0.00 | 0.00 | 0.00 | 2.00 | 10.00 | 12.00 |
| EX01 | skill | 37.76 | 23.95 | 15.00 | 10.00 | 10.00 | 96.71 |
| EX02 | baseline | 0.00 | 0.00 | 0.00 | 2.00 | 10.00 | 12.00 |
| EX02 | skill | 36.75 | 21.12 | 15.00 | 10.00 | 10.00 | 92.87 |
| EX03 | baseline | 0.00 | 0.00 | 0.00 | 2.00 | 10.00 | 12.00 |
| EX03 | skill | 39.76 | 24.76 | 13.75 | 10.00 | 10.00 | 98.27 |

**三案平均：skill 95.95 / baseline 12.00（Δ 83.95）。** EX03 的创新增益 13.75 略低，是因为该案例
没有弃权行，「新增能力」四项中只有三项可被证据支持——指标没有齐平化。

可核验输入（`evidence/ab/ab-scores.json`、`ab-report.md`、`transcript-{baseline,skill}.json`）：

- 质量增益输入 `(correctness+completeness)/2`：EX01 1.000 vs 0.000；EX02 0.875 vs 0.000；EX03 1.000 vs 0.000；
- 效率增益：**人工复核条目数**（= 应有行数 − 已有 verified 定位的行数）= 原行数口径下
  EX01 **8 vs 38**、EX02 **8 vs 20**、EX03 **1 vs 21**，即需要人工回原文定位的条目下降
  79% / 60% / 95%；
- 结果正确性/可核验性可由机检复现：`skill` 臂 100% 的已判定行带 `verified` 定位，
  `baseline` 臂 0%，且其示意引文被 `evidence_check.py` 判为 `not_found`。

**2) 规则的可执行性证据（不是文字自述）**

- 交付行缺口表：`evidence/GAP_TABLE.md`，**54/54** 条题面声明行闭合（base 臂为已发布的检索/筛选侧作品，
  用来显示评价侧行在既有包中未覆盖）。
- 自检：`tests/selftest.py` **56/56** 通过，覆盖反证优先、摘要层级上限、弃权、封顶规则、
  `not_applicable` 离开分母、编造片段 `not_found`、错位片段 `misplaced`、计数对账、契约缺口、
  破损输入仍 exit 0。
- 确定性：同一输入在 3 档 `PYTHONHASHSEED` 下账本逐字节一致（`evidence/suite-results.json`）。
- 资源守卫：3.01× shipped example（2 篇文档、38 行、5 条弃权）总耗时 **≈0.08 s**、
  单次最大 **≈0.05 s**、峰值子进程 RSS **≈23 MiB**（`evidence/resource-guard.json`）。
- 安装自检：`precheck.py` PASS（39 项检查），**≈147 ms / 1000 ms** 预算内。
- 包审计：**41 文件 / ≈1.52 MB（< 2 MB 上限）/ 最大单文件 406 089 B / 0 符号链接**。
- 平台预检：`boer_preflight.py outputs` → `PASS precheck simulation`；
  `playground trace validate` 通过；`playground submit … --dry-run` 退出码 0（回执见 `evidence/`）。

**3) 与既有方案的分工（不夸大）**

摘要式评价给整体结论；公开报告清单（CONSORT/STROBE/PRISMA 等）说「应当报告什么」；
期刊编辑初筛是一次专家判断。本 Skill 补的是中间那层：逐条判断 + 可定位证据 + 公开聚合规则 +
被计分的弃权状态。它不替代上述任何一项，只是让它们的输入可审计。

> 以上全部数字都是本包脚本在**作者自编合成示例**上的实测/示意值，不是官方案例成绩，
> 也不代表隐藏案例表现。平台会用官方 3 个固定案例与基础 Agent 对照生成正式结果。
