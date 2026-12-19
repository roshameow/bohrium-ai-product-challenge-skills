# 报告规范项映射（用于 D5.5 与 D5.8 的可复核判断）

本文件只做**条目 → 稿件位置**的映射：D5.5 检查"是否命名并遵循适用规范"，D5.8 检查
"学术规范声明项是否齐备"。规范原文的权威版本在各自官网；本文件是便于机检与人工复核的摘要，
不替代规范原文。

## 1. 按设计剖面选规范

| 设计剖面 | 首选规范 | 次选 |
|---|---|---|
| randomized_trial | CONSORT (+ 各扩展) | SPIRIT（协议） |
| cohort / case_control / cross_sectional | STROBE | RECORD（常规数据） |
| diagnostic_accuracy | STARD | QUADAS-2（偏倚评估） |
| systematic_review / meta_analysis | PRISMA | MOOSE、AMSTAR-2 |
| preclinical_animal | ARRIVE | — |
| modelling_simulation | TRIPOD | CHEERS（经济评价） |
| qualitative | COREQ | SRQR |
| secondary_data | RECORD | STROBE |
| case_report | CARE | — |

## 2. 与 27 条核心检查点的对应（哪些条目由哪个检查点兜住）

| 规范条目族 | 核心检查点 | 说明 |
|---|---|---|
| 设计与目标（design, objectives, prespecified primary outcome） | D1.1 / D1.4 | 设计-问题匹配、主要终点与假设 |
| 分配与偏倚控制（randomisation, concealment, blinding, bias） | D1.2 / D1.3 / D1.5 | 对照、分配、偏倚来源 |
| 变量定义（exposures, outcomes, covariates, coding, units） | D2.1–D2.5 | 暴露/结局/协变量/切点单位/缺失 |
| 分析方法（statistical methods, multiplicity, model specification, software） | D3.1–D3.5 | 数据结构匹配、假设、多重比较、模型 |
| 样本量（sample size, effect size source, power, flow） | D4.1–D4.3 | 估算依据、α/把握度、实际入组流程 |
| 结果报告（effect estimates, intervals, exact P, participants） | D5.1–D5.4 | 效应量区间、统计量 df、图表一致、计数分母 |
| 规范声明（registration, protocol, ethics, consent, COI, funding, data, software version） | D5.5 / D5.8 | 报告规范一致性与学术规范 |
| 讨论与结论（limitations, interpretation, generalisability） | D4.4 / D5.6 | 结论强度与精度、因果语言纪律 |

## 3. 常见"应报未报"条目 → 复算/机检检查点

| 条目 | 机检点 |
|---|---|
| 入组/分析流程计数（participant flow） | **N10** 分组 n 之和 = 报告总 N（零容差） |
| 效应量与区间口径 | **N02**（差值对称）/ **N07**（比值 log 居中） |
| 精确 P 与统计量、自由度 | **N04 / N05 / N06**（精确重算，含统计量四舍五入容差） |
| 计数与百分比 | **N01**（k/n ↔ pct，容差 0.55pp）/ **N11**（合计） |
| 单位与换算 | **N12**（双单位印刷必须满足换算系数，相对容差 0.10） |
| 样本量算术 | **N08**（α/把握度/效应量 → 所需 n，ratio 界 0.80–1.25） |
| 多重比较族错误率 | **N09**（`1−(1−α)^k`，阈值 0.10） |

## 4. 判断纪律

- **"规范未命名"是 S3 规范问题（`norm_violation`），不是"做错了"**；
- 只有某条目族**存在且可报却明确未报/被隐瞒证据**时，才记 `norm_violation` 并引用原文或
  `absence_check`；
- 图表不可解析导致无法核对某条目 → 记 `not_checked`，不得记"未报告"；
- 当规范要求的内容只在摘要中出现（层级 3）→ `pending_recheck`（层级不够），不是通过。
