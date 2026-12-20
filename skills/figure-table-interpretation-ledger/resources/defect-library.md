# 缺陷类型库（defect-library）

按检查点列出**真实高频的读图缺陷**、触发它的可观测现象、由矩阵推导出的严重度锚点，
以及可复核的处置方式。严重度不在这里自由设定：`severity = severity_matrix[finding_type][criticality]`
（`figure-policy.json`）。本库只说明「什么样的现象属于哪一类缺陷」。

## 坐标轴与单位

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C01 | 标签 `…(mV)` 但声明单位 `V` | conflict | S1 | 给出 `10^(p_label−p_declared)` 倍数 |
| C01 | 标签完全没有单位，却声明了单位 | missing_element | S1 | 记单位缺失；把“单位由作者未标注”写进 uncertainty |
| C02 | 同族不同前缀（kPa vs Pa、µL vs mL） | conflict | S1 | 报倍数，提示量级误读 |
| C03 | 线性轴刻度既不等差也不等比 | inconsistency | S2 | 列出刻度数组与容差 |
| C04 | 声明 `log10` 但刻度等差（1,100,200,300） | conflict | S1 | “把对数轴当线性轴”的直接判据 |
| C04 | 声明 `linear` 但刻度等比（1,10,100） | conflict | S1 | 同上，方向相反 |
| C05 | 声明 `increasing`，刻度却递减 | inconsistency | S2 | 报方向与刻度序 |
| C17 | 分类顺序与图注/表内不一致 | inconsistency | S2 | 给声明序与材料序 |

## 数据点与量程

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C06 | 读数 1200 落在轴量程 [0,600] 之外 | conflict | S1 | 报 value 与 [lo,hi]（含放宽量） |
| C06 | 同一读数被标到两套轴中的错的那一套（双轴） | conflict | S1 | 要求 `axis_x/axis_y` 明确归属 |
| C20 | 像素读数没写小数位/近似标记 | advisory | S4 | 提示精度口径 |
| — | 把网格线/轴标题当数据点 | missing/absent | — | 必须有 `kind`，否则不入清单 |

## 误差线

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C07 | 声明 SEM，图注只写 SD | conflict | S1 | 引图注原文片段 |
| C07 | 图注没写误差线含义，清单却给了 `sd` | conflict | S1 | 必须 `unknown`/`inferred` + absence_check |
| C08 | 误差幅值 ≤ 0，或非负量出现负的下界 | inconsistency | S2 | 报幅值与读数 |

## 图例、面板与编号

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C09 | 图注有 `(c)` 但清单只有 `(a)(b)` | missing_element | S2 | **列缺口**，不构造 (c) 的像素内容 |
| C09 | 清单声明 `(c)`，图注没有 | missing_element | S2 | 报图注字母集合 |
| C10 | 系列无图例也无图注命名 | missing_element | S2 | 报系列 id |
| C10 | 图例条目没有对应系列 | missing_element | S2 | 报 token |

## 表格

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C11 | 分组 n 之和 18 ≠ 报告 N=20 | conflict | S1 | 整数零容差 |
| C12 | 百分比列合计 99.0 | inconsistency | S2 | 容差 0.5 个百分点 |
| C12 | 印出的合计 ≠ 各行相加 | conflict | S1 | 报 printed 与 recomputed |
| C13 | 108 mg/dL 印成 6.0 mmol/L（应为 6.0，正确）vs 1.2 mg/dL 印成 120 µmol/L（应为 106.1） | conflict | S2 | 用公开系数复算，给 expected |
| C13 | 换算表未收录该单位对 | unverifiable | — | **弃权**，不判冲突 |
| C13 | 同一数值两单位满足系数 | pass | — | — |

## 比例尺与显微图

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C14 | 声明 50 µm，按 200/100 px × 20 µm 应为 40 µm | conflict | S1 | 报 declared 与 expected |
| C14 | 只有比例尺没有目标像素/实际尺寸 | inconsistency/pending | — | 记未检查，不猜 |

## 结论与解释

| 检查点 | 现象 | finding_type | 严重度锚点 | 处置 |
|---|---|---|---|---|
| C15 | 断言“差异显著”，图中无标记、图注无 p | unsupported_claim | S2 | 必须降级为 inferred/unverifiable |
| C15 | 断言相关/因果，图中只有同时上升的曲线 | unsupported_claim | S2 | 只能 `inferred` 并写明推断依据 |
| C16 | claim 缺 `source_id`/`location` | unsupported_claim | S2 | 补定位或封顶待复核 |
| C16 | 引文在材料里不存在 | unsupported_claim | S2 | 封顶 `pending_recheck` |

## 缺口与材料不足（不是缺陷，是分级输出）

| 现象 | 记法 |
|---|---|
| scope 内图片/表格未解析 | `missing_element`（critical）+ `run_status=partial` |
| 只有图注、未给像素的图 | `unprovided_figure_gaps`（缺口清单），**不构造** |
| 图片 sha256 与声明不一致 | C19 conflict + uncertainty |
| 无文本层 PDF / 栅格图无法逐字引用 | 像素锚点走 `visual_anchored`，并说明其可复核边界 |
| 材料完全不可读 | `run_status=insufficient_evidence`，给诚实空账本 |
