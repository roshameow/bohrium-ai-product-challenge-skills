---
name: methods-statistics-review-ledger
description: >-
  Audit one supplied manuscript or research material against a published
  methods-and-statistics checklist and deliver a reviewable 检查单: one row per
  checkpoint with a verbatim locator, a typed finding (error / insufficient_evidence
  / norm_violation / advisory / pending_recheck / not_checked / not_applicable), a
  severity derived from a published matrix rather than assigned freely, an
  attributed basis {field, offending value, limit}, a revision suggestion, plus a
  deterministic recomputation of the numbers the material reports (percent ↔
  count, estimate ↔ 95% CI ↔ implied p, χ²/t/F ↔ df ↔ p, 2×2 ↔ OR/RR, required
  sample size, family-wise error, CONSORT-style n flow, dual-unit conversion).
  Use for 研究方法审查、统计审查、研究设计审查、变量定义审查、统计方法审查、样本量与检验效能审查、
  结果报告审查、审稿意见单、严重度分级、数值复算、可复核审查单, methodology review, statistical
  review, study-design audit, statistical-reporting check, sample size and power
  review, effect size and confidence interval check, multiplicity check, evidence-anchored
  review findings, severity grading, whenever a case supplies a manuscript plus a
  review task and the findings must be locatable, reproducible and honestly bounded.
---

# Methods & statistics review ledger

Turn a supplied manuscript into **one reviewable review sheet**: 检查面 → 判断 → 缺陷类型 →
严重度 → 原文定位 → 依据 → 修改建议, with every judgement anchored to a verbatim slice of a
real file, every executed threshold read from `resources/review-policy.json`, and every
number the material reports re-derived by `scripts/numeric_audit.py`.

Three things decide whether this review is useful, and this Skill answers exactly those three:

1. each comment falls back onto a **specific place in the manuscript** (section / page / table / sentence);
2. the **severity matches the nature of the defect**, instead of everything becoming "major";
3. a second reviewer can **re-run the record** and obtain the same review sheet.

## Dual-unit sanity check

Read the direction of the published factor, not merely the order of the units in the paper. A 70 kg fixture is about 154.3 lb; reversing the presentation must reverse the multiplier, not the conclusion. Bind both readings to one quantity in the same sentence. Never borrow the quantity name from an unrelated neighboring sentence. Keep the raw pair and the recomputed second value together.

## Denominator and inference checks

For paired continuous outcomes count **complete pairs**, not rows. Use `paired: true`, `n_pairs`, and for power planning use the standardized within-pair difference or the SD of those differences, not either marginal SD. This is a normal approximation. Paired proportions require discordance data. Do not force an unadjusted 95% interval to agree with a multiplicity-adjusted decision, different contrast or one-sided test. A rounded endpoint at the null is inconclusive. Check denominators before combining subgroup counts or percentages.

## 用途与适用对象（what this Skill does / does not do）

**触发（trigger）**：任务要求对给定稿件或科研材料做研究方法 / 统计 / 样本量 / 结果报告审查，
并要求逐条给出位置、缺陷类型、严重度、依据与修改建议时加载本 Skill。

**Does:** recognise the study-design profile, run 27 published core checkpoints across the five
required check surfaces (研究设计 / 变量定义 / 统计方法 / 样本量与检验效能 / 结果报告) and the six
required audit surfaces (事实核验 / 引用支持 / 方法设计 / 统计报告 / 论证链 / 学术规范), add the
design profile's own type-specific checkpoints, anchor every judgement to a verbatim
location-verified snippet, derive severity from a published matrix, recompute the numbers the
material reports, separate *"the authors did not report it"* from *"the authors did it wrong"*
from *"we were not given the material"*, grade the manuscript, and produce comparison / second-
reviewer records.

**明确不处理（does not）：** 文献检索与综述（走 `literature-screening-ranking` / `deep-research`）、
全文翻译与语言润色、代写审稿结论或投稿决策、替作者重跑分析、判定某科学结论是否为真。它也不"修补"稿件，
只审阅它。不做文献检索、不做翻译、不做润色、不代写结论、不替作者重跑分析。

**相对已有方案的边界**：基础 Agent 的典型产物是"统计方法不当""建议补充样本量说明"这类没有定位、
没有类型、没有依据的读后感；公开报告清单（CONSORT/STROBE/PRISMA/ARRIVE）说明"应该报告什么"，
但不指向**这一篇**的哪一句；期刊编辑初筛是单一专家意见。本 Skill 补的正是中间那一层：逐条判断挂到
可再定位的原文、公开的严重度矩阵、可复算的数字、以及"材料不足以判断"这个**被计分的输出**。

`/input/case.json`、`task.md` 与它们指名的每个文件是**唯一事实依据**；文件名、数据集标签、网页片段与
本 Skill 都只是导航，不能代替原文。**实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Work artefacts | `/app/work/`（`review.json`、`review.md`、`numeric-claims.json`） |
| Final deliverable | `/app/output/result.json`（保留准确的 `case_id` 与题目 `output_contract` 的每个字段/名字/类型） |
| Mounted Skill | `/skills/weekly-skill/` |
| Dependencies | Python 3.9+ **标准库即可**（无 NumPy/SciPy/pandas；χ²/t/F 的 p 值由内置不完全 Γ/Β 函数精确复算） |
| Determinism | 同一输入重复运行产出**逐字节一致**的 `result.json` |

读 `/input/case.json`、`task.md`、它指名的每个材料以及 `environment/resources.yaml`（若存在）。
**读真实文件，不要按文件名或标签猜内容。** 没有文本层的 PDF 记 `requires_ocr`：用宿主 OCR 工具按页处理、
保留页边界、标明抽取质量。工作区在 `/app/work`；最终结果与可编辑产物在 `/app/output`。
模型/来源/案例版本、运行时间、预算与真实原生轨迹由平台记录；本 Skill **从不编造**基准分数。

### 先保存诚实的中期结果（checkpoint first）

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/review_ledger.py \
  --case /input/case.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# 把 Agent 从材料里读出的数字与主张声明出来，再复算一遍
python3 /skills/weekly-skill/scripts/review_ledger.py \
  --case /input/case.json --spec /app/work/numeric-claims.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# 回读：按公开规则复核结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/review.json \
  --case /input/case.json --report /app/work/readback.json
```

文件不可读、契约字段无法映射、材料缺失 → 运行记 `partial`；**科学证据缺失只让某一行弃权，
不让整次运行失败**。脚本**恒 exit 0**（只有 advisory 层，没有任何拒答开关）。

## 64 次模型请求 / 900 秒下的优先级

1. **先落盘。** 在展开解析之前，先把带准确 `case_id` 与契约字段的 `/app/output/result.json` 写出来。
2. **清点。** 每个材料记 path、角色、字节数、SHA-256 与抽取质量（native / ocr / ocr_uncertain /
   metadata_only / requires_ocr / missing）。绝不用文件名代替内容。
3. **识别设计剖面。** 用公开的 `design_profiles` 判定，并记录支撑该判断的原文片段；仅摘要支撑时记
   `confidence=inferred|provisional`。
4. **填 27 条核心检查点**：每条给 判断 / 证据层级 / locator / verbatim quote / 片段校验 / 依据 / 修改建议。
5. **加设计剖面的类型特有检查点**，并**把该剖面方法学上不适用的核心检查点移出分母**（见下）。
6. **复算数字**（`numeric_audit.py`），把 `conflict` 变成绑定到具体检查点的 `error` 行。
7. **补充声明**：Agent 从材料里读出的、探针没覆盖的主张写进 `--spec` 的 `findings`（必须带真实
   locator + verbatim quote，片段会被复检；严重度仍由矩阵推导，不允许自带）。
8. **回读**（`result_check.py`），只按真实证据修补，然后说明仍未完成的部分。

固定顺序：`review_ledger.py` → 人工过一遍 → `result_check.py` → 按契约适配 → `result_check.py`
再跑一次 → 有第二份审查时用 `review_workbench.py`。

## 工作流（六步）

1. **Scope.** 从 case/task 读出研究问题、材料清单、约束与明确排除项；把范围记录进账本。
2. **Inventory.** 材料登记表（路径、角色、字节数、sha256、抽取质量）。绝不改动原件。
3. **Design recognition.** 依公开 `design_profiles` 判定剖面（13 个剖面含 `other`）；只有摘要/用词
   支撑时记 `inferred`，并按 `domain_applicability` 处理不适用项。
4. **Core checkpoints.** 27 条核心检查点每条都产出，分五个维度：
   D1 研究设计（D1.1–D1.5）、D2 变量定义（D2.1–D2.5）、D3 统计方法（D3.1–D3.5）、
   D4 样本量与检验效能（D4.1–D4.4）、D5 结果报告（D5.1–D5.8）。
   题目声明超出范围、或按剖面不适用的条目记 `not_applicable`，**离开分母**。
5. **Type-specific checkpoints.** 每个剖面 2–5 条（随机对照试验 / 队列 / 病例对照 / 横断面 /
   诊断准确性 / 系统评价 / 荟萃分析 / 质性 / 动物实验 / 建模仿真 / 二手数据 / 病例报告 / 其他）。
6. **Evidence anchoring.** 每条判断带 `locator` 与 `quote`，且 `quote` 必须是真实文件的**原文切片**。
   `evidence_check.py` 在**被引范围内**重验：`verified` / `misplaced`（文件里有、但不在被引位置 →
   该行封顶为待复核）/ `not_found`（→ 该行封顶为待复核）/ `unverifiable`。
7. **Numeric recomputation.** 见下表；只有能解析的数字才判 `conflict`，无法解析记 `unverifiable` 并弃权。
8. **Grade & state.** 逐条 → 逐维度 → 逐审查面 → 稿件判定；然后诚实声明未完成/待复核项。

## 判断与状态（judgement → status）

`status` 就是题面要求的四个结果状态（外加"不适用"）——**弃权是评分输出，不是拒答**。

| judgement | status | 中文 | credit | 何时判 |
|---|---|---|---|---|
| `checked_pass` | `pass` | 通过 | 1.0 | 所需证据在材料中报告，且证据层级 ≤ `met_tier_max` |
| `error` | `problem` | 问题 | 0.0 | **有正向反驳证据**：数字自相矛盾、方法用错、结论越界等可判定的实际错误 |
| `insufficient_evidence` | `problem` | 问题 | 0.0 | 该检查点所需的报告类别在本次材料中**缺失（作者没有报告）**，不补造判断 |
| `norm_violation` | `problem` | 问题 | 0.0 | 有证据表明违反报告规范/惯例，但不足以改变结论成立性 |
| `advisory` | `problem` | 问题 | 0.0 | 可改进的写法/建议性意见（严重度 S4） |
| `pending_recheck` | `pending_recheck` | 待复核 | abstain | 有片段但层级过低 / 位置无法确认 / 材料为节选，无法据此判定 |
| `not_checked` | `not_checked` | 未检查 | abstain | 该检查点所需材料**被声明但未提供、或无法解析**（缺页/扫描件/表图不可解析） |
| `not_applicable` | `not_applicable` | 不适用 | excluded | 题目声明超出范围，或按设计剖面方法学上不适用 |

**关键区分（题面的核心要求）**：`insufficient_evidence` = "作者没有报告"；
`not_checked` = "材料没给我们全文/那一页"；`error` = "有证据表明做错了"。三者不可混。

## 严重度矩阵（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`。
`pending_recheck` 取"若确认后"的等级并在行内标 `severity_confirmed=false`。

| finding_type | critical 检查点上 | standard 检查点上 |
|---|---|---|
| `error` | **S1 致命** | **S2 重大** |
| `insufficient_evidence` | **S2 重大** | **S3 一般** |
| `norm_violation` | **S2 重大** | **S3 一般** |
| `advisory` | **S4 建议** | **S4 建议** |
| `pending_recheck` | S2（若确认） | S3（若确认） |
| `checked_pass` / `not_checked` / `not_applicable` | none | none |

- **S1 致命**（权重 8）：主要结论不能按原文方式成立（数字自相矛盾、设计-问题错配、无对照、统计量不可复算）。
- **S2 重大**（权重 4）：影响效应解释、可复现性或可核查性，需作者实质性回应。
- **S3 一般**（权重 2）：报告规范或局部瑕疵。
- **S4 建议**（权重 1）：建议性意见。
- `criticality` 也公开：`critical` 是"不满足就会动摇结论"的检查点（共 14 条：D1.1 D1.2 D1.4 D1.5 D2.1 D2.2 D2.5 D3.1 D3.3 D4.1 D4.2 D5.1 D5.3 D5.6），其余 13 条为 `standard`。

## 证据锚定与层级（tier comes from the actual location）

| Tier | Class | 例子 |
|---|---|---|
| 1 | 全文表格 / 图 / 附录中的数据 | 回归表、2×2 数据、流程图 |
| 2 | 全文正文句子 | 方法 / 结果 / 讨论正文 |
| 3 | 摘要 | structured or unstructured abstract |
| 4 | 题录 / 注册库 / 元数据文件 | Crossref、注册平台、case.json |
| 5 | 补充材料引用 / 仅有文件名 | "见补充材料"而没有内容 |

`met` 需层级 ≤ `met_tier_max(=2)`；层级 3 只能到 `pending_recheck`；层级 4/5 只支撑 pending/not_checked。
同一层级内按 `方法 > 结果 > 讨论 > 摘要 > 标题` 排序。

## 数值复算（把材料里的数字真的算一遍）

| ID | 检查 | 绑定检查点 | 由 finding_type 决定的类型 | 限值 |
|---|---|---|---|---|
| N01 | `k/n (pct%)` 三数一致 | D5.4 | error | `pct_tolerance_pp` |
| N02 | 差值类估计量的 95% CI 关于点估计对称 | D5.1 | error | `ci_symmetry_tolerance`（= 点估计与上下限各自"最后一位小数的一半"之和） |
| N03 | 由估计量与 CI 反推 SE、z 与双侧 p | D5.1 | error | `p_tolerance` |
| N04 | χ²/df → p 复算 | D5.2 | error | `p_tolerance` |
| N05 | t/df → 双侧 p 复算 | D5.2 | error | `p_tolerance` |
| N06 | F(df1,df2) → p 复算 | D5.2 | error | `p_tolerance` |
| N07 | 2×2 → OR/RR 及 log 尺度 CI 复算 | D5.1 | error | `ci_log_center_tolerance` |
| N08 | 由 α/把握度/效应量复算所需每组样本量 | D4.1 | error | `sample_size_ratio_floor` 0.80 / `ceil` 1.25 |
| N09 | k 个比较在 α 下的族错误率 `1-(1-α)^k` | D3.3 | norm_violation | `multiplicity_inflation_flag` 0.10 |
| N10 | 分组 n 之和 = 报告总 N（整数，零容差） | D4.3 | error | `n_flow_abs_tolerance` 0 |
| N11 | 明示合计的百分比 = 各部分之和（无合计时对 100） | D5.4 | error | `pct_tolerance_pp` |
| N12 | 同一数值同时印刷两种单位时必须满足公开换算系数 | D2.4 | error | `unit_pair_rel_tolerance` 0.10 |

- **P 值容差含统计量自身的四舍五入**：在 `statistic ± 半个末位小数` 处重算 p，取两点之差作为额外容差。
  没有这一步，一个印成 3 位的 P 值会算出**假冲突**。
- **只有能解析的数字才判 `conflict`**；解析失败一律 `unverifiable` 并弃权（规则 A07）。
- 每条数值结论都带 `observed` / `recomputed` / `limit_key` / `limit` / `locator` / `context`，
  使第二位复核者能复现。
- 单位对与换算系数：血糖 `mg/dL↔mmol/L` 18、胆固醇 38.67、血红蛋白 `g/dL↔g/L` 10、肌酐 88.4、
  血压 `mmHg↔kPa` 7.5006、体重 `kg↔lb` 2.20462。

## 设计剖面与不适用项（domain applicability）

按设计剖面把**方法学上不适用**的核心检查点移出分母（记 `not_applicable`，**不计入 coverage**），
由该剖面的类型特有检查点覆盖同一关切（规则 A10）。这避免把"随机化/盲法不适用于队列研究"误判为缺陷：

| 剖面 | 记 not_applicable 的核心检查点 | 由谁覆盖 |
|---|---|---|
| randomized_trial | — | — |
| cohort | D1.3 | T-COH.1, T-COH.2 |
| case_control | D1.3 | T-CC.1, T-CC.3 |
| cross_sectional | D1.2, D1.3 | T-CS.1 |
| diagnostic_accuracy | D1.2, D1.3 | T-DA.1, T-DA.2 |
| systematic_review | D1.3, D4.1, D4.2 | T-SR.1, T-SR.2 |
| meta_analysis | D1.3, D4.1, D4.2 | T-MA.1, T-MA.3 |
| qualitative | D1.2, D1.3, D3.2, D4.1, D4.2 | T-QL.1, T-QL.2 |
| preclinical_animal | — | — |
| modelling_simulation | D1.2, D1.3, D4.2 | T-MS.2 |
| secondary_data | D1.3 | T-SD.1, T-SD.2 |
| case_report | D1.3, D3.3, D3.4, D4.1, D4.2, D5.2 | T-CR.1, T-CR.2 |
| other | — | 通用检查点 |

## 分级（two separate questions, never mixed）

**A. `review_completeness` —— 本次审查自身有多完备**（与稿件好坏无关）

- `coverage` = 可判定条目 /（可判定 + 待复核 + 未检查）；`not_applicable` 离开分母；
- 某维度 coverage < `dimension_coverage_floor(=0.50)` → 该维度 `insufficient_evidence` 并进复核队列；
- 总体 coverage < `overall_coverage_min(=0.50)` → `grade = insufficient_evidence`；否则 `sufficient`；
- `verdict_for_the_review` 只有 `clean` / `review` 两种，**`review` 是复查提示，绝不是拒答**。

**B. `manuscript_verdict` —— 稿件本身的判定**（由推导出的 severity 计数与 coverage 决定）

| 条件 | verdict |
|---|---|
| coverage < 0.50 | `insufficient_evidence` |
| 存在 S1 | `unsound`（主要结论按原文不能成立） |
| 存在 S2 | `major_revision` |
| 只有 S3/S4 | `minor_revision` |
| 无 finding | `no_findings` |

**"审出了多少条意见"不是质量指标**：判定只由严重度与覆盖度决定，避免"一律写成重大缺陷"或
"把硬伤写成建议"。加权指标 `finding_index = Σ severity_weight`（S1=8, S2=4, S3=2, S4=1）公开给出。

## Output contract（`result.json`）

`review_ledger.py --result <path>` 先产出实质账本，再映射到案例自己的 `output_contract`：

- 外层字段：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`（外加
  `contract_conformance`、`notes`）；
- `result.review_report` = **逐条问题**（`rows`：位置、缺陷类型、严重度、依据、修改建议）——题面输出表第 1 行；
- `result.evidence_and_boundaries` = **依据与边界**（原始登记、层级、片段校验、数值复算登记、
  待复核队列、未检查队列、不适用清单、`boundary_kinds` 区分 错误/证据不足/规范问题/建议）——第 2 行；
- `result.run_status` = **结果状态**（`passed` / `problems` / `pending_recheck` / `not_checked` /
  `not_applicable`）——第 3 行；
- `status` ∈ `success` / `partial` / `unable_to_determine` / `failed`。`partial` **只**用于运行性
  问题（材料缺失/不可读、契约字段无法映射）；判定上的不确定留在 `uncertainties`，不因此降级整次运行；
- 必需字段无法映射 → 在 `contract_conformance.missing` 显式列出并升级为 `partial`，
  **绝不为了填字段而编造科学内容**；
- 未检查/待复核的条目照常列出，并各自带 `reason_zh`；部分结果必须说明其限制。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| 稿件的文本完全不可读 | `unable_to_determine`，给出诚实的空账本，**不写"稿件没有问题"** |
| 材料被声明但未提供 | 记录缺失路径与影响，相关检查点 `not_checked`，运行 `partial`；绝不推断其内容 |
| 只有摘要（全文未随材料提供） | 层级 3 只能 `pending_recheck`；设计记 `inferred`；写明覆盖限制 |
| 只有题录/注册记录 | 相关条目 `pending_recheck` + `unchecked`；维度 `insufficient_evidence` |
| 无文本层 PDF | 用宿主 OCR 按页处理，记 `requires_ocr`，保留页边界，标明抽取质量 |
| 图表不可解析 | 记 `not_checked`（材料不可解析），**不是** `insufficient_evidence`（作者未报告） |
| 非 UTF-8 或部分乱码 | 用 replacement 读取，标 `ocr_uncertain`，保留原片段 |
| 统计输出缺失（无表无结果段） | 相关检查点 `insufficient_evidence`，并把"无法复算"写进 uncertainties |
| 语言混杂 / 预印本状态 | 审查可定位部分，显式声明语言/版本不确定性 |
| 数字无法解析 | 该复算记 `unverifiable` 并弃权，**绝不算作 conflict** |
| 片段不存在于原文 | `not_found`；该行封顶 `pending_recheck` 并写明原因（A05） |
| 片段真实但不在被引位置 | `misplaced`；该行封顶 `pending_recheck`（A05） |
| 同一主张有两个来源 | 严重度更高且可提升时才取代；否则作为 `alternatives` 并列，绝不静默覆盖 |
| 输出契约自定义/未知 | 保留实质账本，映射已知字段，其余进 `contract_conformance.missing` |
| 重复运行 | 同一输入产出逐字节一致的账本 |

## 限制与自查（Limits and self-check）

- 脚本是**顾问层**：任何入口都 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值。
  `verdict` 只有 `clean`/`review`，`review` 是复查提示。
- 探针是关键字/正则法且限中英文：非常规措辞会让该行弃权——**弃权就是诚实输出**，可见于
  `coverage`、`abstain_reason` 与复核队列，而不是被猜出的判断。
- `numeric_audit` 只复算**能解析**的数字，并对统计量自身的四舍五入做容差传播；
  N08 假定标准正态近似公式，因此只判"量级性"不匹配（ratio < 0.80 或 > 1.25），不做精确判定。
- 量表不是"论文科学质量分"：它报告这份材料报告了什么、报告在哪、以及哪些无法判定。
  它刻意**不是**同行评审的替代品。
- 确定性：同一输入重复运行逐字节一致（见 `scripts/self_test.py`、`scripts/resource_guard.py`）。
- 包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；无符号链接；
  无 `.jsonl` / `.ndjson` / `.sha256` 资源。
- 平台预算（公开常量，写在 `review-policy.json` thresholds 里）：每案例最多
  `budget_max_model_requests_per_case = 64` 次模型请求、`budget_max_case_seconds = 900` 秒、
  `budget_max_response_tokens = 16384` tokens（含推理）。本包脚本自身总计 < 1 秒。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`，5 类缺陷 × 2 档
   criticality 全公开；`pending_recheck` 保留"若确认后"的等级并标 `confirmed=false`。
   它取代了"一律重大缺陷"和"把硬伤写成建议"这两种常见失效。
2. **确定性数值复算**：内置不完全 Γ/Β 函数精确重算 χ²/t/F 的 p 值，含**统计量四舍五入的容差传播**
   （否则会算出假冲突）；再加百分比三数一致、CI 对称、OR/RR 的 log 尺度中心、样本量算术、
   族错误率、流程求和、双单位换算。共 12 类检查，每条都带 observed/recomputed/limit/locator。
3. **三态证据语义**：`error`（做错了）/ `insufficient_evidence`（没报告）/ `not_checked`
   （材料没给）与 `pending_recheck`（不足以判断）四者分离，并把"材料深度"显式写进结果。
4. **证据锚定 + 片段复检**：每行 quote 都是真实文件切片，由 `evidence_check.py` 在**被引范围内**
   独立复检；`misplaced`/`not_found` 一律封顶为待复核，编造的片段无法通过。
5. **设计条件适用性**：按 13 个设计剖面把方法学上不适用的核心检查点移出分母并说明由谁覆盖，
   避免对非随机设计误判"没有随机化/盲法"。

相对通用摘要式审稿、公开报告清单与编辑初筛的边界见上文"用途与适用对象"。

## Resources

- `resources/review-policy.json` — **单一常量源**（`single_source_of_constants: true`，SHA-256 记在每份账本里）：
  5 维度 / 6 审查面 / 8 判断等级 / 5 结果状态 / 5 类缺陷 / S1–S4 严重度矩阵 / 5 档证据层级 /
  27 条核心检查点（含探针与证据偏好）/ 13 个设计剖面与 36 条类型特有检查点 / 数值复算 12 类检查 /
  域适用性映射 / 分级阈值 / 16 条规则（A01–A16）/ 误判对照表 / 禁用开关词表 / 全部阈值。
- `resources/review-protocol.md` — 判据协议：逐规则流程、公开阈值表、证据优先级表、
  三态语义、数值复算算法与容差推导、第二复核者流程、误判对照表、EX01 走查与自查清单。
- `resources/defect-library.md` — 缺陷类型库：12 类检查点 × 常见真实缺陷 × 严重度锚点 × 修改模板。
- `resources/reporting-standards.md` — 报告规范项映射（CONSORT / STROBE / PRISMA / STARD / ARRIVE / TRIPOD）。
- `scripts/review_ledger.py` — 构建账本与契约形态的 `result.json`（advisory）。
- `scripts/evidence_check.py` — 复验片段是否真实存在于被引位置并判定层级（advisory）。
- `scripts/numeric_audit.py` — 确定性数值复算引擎（advisory）。
- `scripts/severity_grade.py` — 公开的严重度推导与聚合规则的可执行版本（advisory）。
- `scripts/result_check.py` — 按公开规则回读结果（advisory）。
- `scripts/self_test.py` — 全量行为自检套件（deterministic）。
- `scripts/resource_guard.py` — 约 3× shipped example 的资源守卫（时间/内存/退出码）。
- `scripts/ab_harness.py` — 同输入 A/B 打分（按题目子权重，示意值）。
- `scripts/review_workbench.py` — 第二复核者 diff、裁决队列与规则修订建议。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `examples/example-case/EX01…EX03/` — 作者自编合成案例，含 golden 账本与**标明为示意**的两臂输出
  （绝不是官方案例、绝不是官方答案）。
- `tests/` — 行为套件、案例形态矩阵、包审计。
- `README.md` — 安装、调用、限制、失败与恢复、复用、自查。
- `SUBMISSION.md` / `VALIDATION.md` — 提交叙述与**实际跑过**的检查与数字。
- `MANIFEST.txt` — 每个随包资源的 SHA-256 与字节数。
