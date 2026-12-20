---
name: figure-table-interpretation-ledger
description: >-
  Turn one supplied scientific figure (image/PDF page) and all supplied literal
  tables into a reviewable 解读账本: a declared element inventory (panel id, axis
  label, unit, scale type, tick list, series, data point, legend entry, error-bar
  definition, significance marker, scale bar, table column/row/cell, caption) where
  every row carries a verbatim locator or a verified pixel bounding box; a set of
  20 published deterministic consistency checks (unit vs axis label; 10^k unit
  magnitude such as mV vs V; linear tick equidistance; log10/log2/ln vs arithmetic
  spacing; axis direction; reading outside the axis range; error-bar definition vs
  caption; negative error bars; panel letters vs caption; legend vs series; group n
  sum vs reported N; table arithmetic and percentage totals; dual-unit conversion;
  scale-bar pixel conversion; significance claim without a marker or p value; missing
  claim locator; category order; required-object coverage; source sha256 fidelity;
  stated precision), each with an attributed basis {field, offending value, limit};
  a severity derived from a published matrix rather than assigned freely; a
  claim → evidence → implication chain restricted to what the figure/table actually
  supports; and a graded abstention ("材料未报告") that is an output, never a refusal.
  Use for 科研图表解析、图表解读、看图画图、坐标轴与单位识别、刻度与量程、对数轴判别、柱状图/
  散点图/折线图/箱线图读数、曲线数据提取、光谱峰位与峰强、统计图与误差线、显著性标记、比例尺换算、
  子图与图注对应、多子图综合理解、表格提取与复算、双单位换算、图注缺口、像素到数据坐标标定、
  scientific figure interpretation, chart reading, axis and unit identification, log vs
  linear axis, error bar semantics, data extraction from plots, statistical chart
  interpretation, multi-panel figure understanding, table extraction and recomputation,
  evidence-anchored figure claims, whenever a case supplies a figure and/or tables plus a
  reading task and the readings must be locatable, reproducible and honestly bounded.
---

# Scientific figure & table interpretation ledger（科研图表与表格解读账本）

把「一张原图 + 全部原表」变成一份**可复核的解读账本**：元素清单 → 一致性检查 → 严重度 → 定位 →
依据 → 结论链，其中每一行都挂在材料的**可再定位证据**上，每一条阈值都来自
`resources/figure-policy.json` 这个**单一常量源**。

决定这份解读有没有用的三件事，本 Skill 正好回答这三件：

1. 每个读数都落回**图/表上的一个具体位置**（面板、轴、刻度、柱、单元格、图注）；
2. **严重度与缺陷性质匹配**，而不是所有东西都变成「有问题」；
3. 第二位复核者能**重跑这份账本**并得到同一结果。

## 用途与适用对象

**触发（load this Skill when）**：任务要求读取给定的科研图片与/或字面表格，提取坐标轴类型与刻度、
单位、图例与系列、数据点/趋势、误差线、显著性、比例尺、子图编号、表头与表内数值，并且要求给出可定位、
可复核、区分「图中直接可读 / 合理推断 / 无法确定」的结构化结果。

平台固定运行 **3 个固定案例**，每个案例 **3 次重复**；基础 Agent 与 Skill Agent 使用相同输入与任务，
需要相对比较的评分项由组织方提供/生成的**白板**对照（白板是对照结果，不是参赛者答案）。

**Does:** 登记真实材料并核对 scope 的 sha256 与表 id；按元素类型学声明清单；独立复检每条定位；
执行 20 条公开一致性检查；由公开矩阵推导严重度；把「作者没报告」「材料没给我们」「我们读不到」
三态分开；输出契约形态的 `result.json`；给出缺口清单与可人工接管位置。

**明确不处理（does not）：** 文献检索与综述、全文翻译与润色、代写论文结论、判定科学结论是否为真、
重建未提供像素的图、用领域标签补造数据。也不替作者重新作图或重新测量原数据。

**相对已有方案的边界：** 基础 Agent 的典型产物是“图中可见 A 高于 B，说明处理有效”这类没有定位、
没有单位口径、没有误差线语义的读后感；通用读图工具输出像素坐标而不给「这是 SD 还是 SEM」；
本 Skill 补的正是中间那一层：逐元素挂到可再定位证据、公开的判定矩阵、可复算的数字、
以及「材料未报告」这个**被计分的输出**。

`/input/case.json`、`task.md` 与它们指名的每个文件是**唯一事实依据**；文件名、领域标签、图注标题与本
Skill 都只是导航，不能代替原文。**实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Material | 由 case 指名的图片（`artifacts/*.png` 等）、`material.json`、图注/表格文本 |
| Work artefacts | `/app/work/`（`probe.json`, `spec.json`, `evidence.json`, `findings.json`, `grade.json`, `ledger.md`） |
| Final deliverable | `/app/output/result.json`（保留准确的 `case_id` 与题目 `output_contract` 的每个字段/名字/类型），并在同目录留 `interpretation-notes.md` |
| Mounted Skill | `/skills/weekly-skill/` |
| Dependencies | Python 3.9+ **标准库即可**（无 NumPy/SciPy/pandas/PIL）；PNG/JPEG/GIF/BMP 的像素尺寸直接读文件头 |
| Determinism | 同一输入重复运行产出**逐字节一致**的 `result.json` |

读 `/input/case.json`、`task.md`、它指名的每个材料以及 `environment/resources.yaml`（若存在）。
**读真实文件，不要按文件名或标签猜内容。** 工作区在 `/app/work`；最终结果在 `/app/output`。
模型/来源/案例版本、运行时间、预算与真实原生轨迹由平台记录；本 Skill **从不编造**基准分数。
运行期产物（图表渲染、OCR 中间件）可以是二进制，独立于最终 JSON 的有效性保留。

### 先保存诚实的中期结果（checkpoint first，规则 A02）

```bash
mkdir -p /app/work /app/output
# 1) 先落盘一个合法但诚实的基线（无 spec 时 status 必为 partial / insufficient_evidence）
python3 /skills/weekly-skill/scripts/figure_ledger.py \
  --case /input/case.json --input-dir /input \
  --work /app/work --result /app/output/result.json

# 2) Agent 把从图中读到的元素写成 /app/work/spec.json（格式见下），再重建
python3 /skills/weekly-skill/scripts/figure_ledger.py \
  --case /input/case.json --input-dir /input --spec /app/work/spec.json \
  --work /app/work --result /app/output/result.json

# 3) 回读：按公开规则复核结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --case /input/case.json \
  --report /app/work/readback.json
```

脚本**恒 exit 0**（只有 advisory 层，没有任何拒答开关）。文件不可读、契约字段无法映射、材料缺失 →
运行记 `partial` / `insufficient_evidence`；**科学证据缺失只让某一行弃权，不让整次运行失败**。

## 64 次模型请求 / 900 秒下的优先级

1. **先落盘。** 先写出带准确 `case_id` 与契约字段的 `/app/output/result.json`。
2. **清点。** `material_probe` 登记每个材料（path/kind/bytes/sha256/抽取质量/像素尺寸），并核对
   `organizer_supplied_scope` 的图片 sha256 与字面表格 id。**绝不用文件名代替内容。**
3. **定必做对象。** scope 内的每张实际图片与每个原表都是必做对象；只有图注、未给像素的图列进
   `unprovided_figure_gaps`（**缺口，不是要补齐的隐藏任务**，A08）。
4. **声明元素清单**（`spec.json`），逐元素带 `locator`；读不到的量写 `unverifiable` + `absence_check`。
5. **复检定位**（`evidence_check`）：文本锚点要逐字可命中；栅格图锚点要「图存在 + sha256 匹配 + 包围盒有效」。
6. **跑 20 条检查**（`consistency_audit`），每条发现都带 `{field, offending_value, limit}`。
7. **推导严重度与状态**（`severity_grade`），只按真实证据修补，然后说明仍未完成的部分。
8. **回读**（`result_check`），再按契约字段自查一遍。

固定顺序：`figure_ledger`（可先无 spec）→ 人工过一遍 → 写 `spec.json` → `figure_ledger` 再跑 →
`result_check` → 有第二份解读时用 `review_workbench`。

## 元素清单 `spec.json`（Agent 声明的读数）

只放**你在材料里真的看到/读到的东西**。`kind` 决定证据层级与复检方式（见 `resources/element-taxonomy.md`）。

```json
{
  "case_id": "C01",
  "objects": [{"object_id": "C01-fig1", "kind": "image", "file": "artifacts/C01-fig1.png"},
              {"object_id": "C01-P003", "kind": "table", "table_id": "C01-P003"}],
  "panels":  [{"panel_id": "a", "figure": "C01-fig1", "label": "a"}],
  "axes":    [{"element_id": "C01-fig1.y", "panel_id": "a", "axis": "y",
               "label": "Ultimate tensile strength (MPa)", "unit": "MPa",
               "scale_type": "linear", "direction": "increasing",
               "ticks": [0, 20, 40, 60, 80, 100],
               "locator": {"source_id": "artifacts/C01-fig1.png", "kind": "figure_axis",
                           "anchor": "Ultimate tensile strength (MPa)",
                           "bbox": [0.02, 0.02, 0.30, 0.12]}}],
  "series":  [{"element_id": "C01-fig1.s1", "panel_id": "a", "name": "HIP",
               "legend_token": "HIP"}],
  "points":  [{"element_id": "C01-fig1.pt1", "panel_id": "a", "axis_x": "x", "axis_y": "y",
               "x": "HIP", "y": 74.9, "decimals": 1,
               "locator": {"source_id": "artifacts/C01-fig1.png", "kind": "figure_bar",
                           "anchor": "74.9", "bbox": [0.78, 0.50, 0.94, 0.94]}}],
  "error_bars": [{"element_id": "C01-fig1.eb1", "panel_id": "a", "definition": "sd",
                  "value": 3.1,
                  "locator": {"source_id": "artifacts/C01-fig1.png", "kind": "figure_caption"}}],
  "significance": [{"element_id": "C01-fig1.sig1", "panel_id": "a", "marker": "*",
                    "comparison": ["Annealed", "HIP"], "test": "t-test", "p": 0.02}],
  "tables":  [{"table_id": "C01-P003", "groups": [{"label": "As-built", "n": 6}],
               "reported_total_n": 18}],
  "unit_pairs": [{"pair_id": "u1", "value_a": 108.0, "unit_a": "mg/dL",
                  "value_b": 6.0, "unit_b": "mmol/L"}],
  "captions": [{"source_id": "artifacts/caption.txt", "kind": "caption_text",
                "anchor": "Error bars denote standard deviation (SD)"}],
  "claims": [{"claim_id": "CL1", "text": "HIP 的平均强度最高。", "kind": "readable",
              "evidence": "74.9", "source_id": "artifacts/C01-fig1.png",
              "location": "artifacts/C01-fig1.png#panel a bar 3",
              "implication": "HIP 条件强度更高。", "supports": ["C01-fig1.pt1"]}]
}
```

**文本锚点 vs 像素锚点。** 栅格图（png/jpeg/gif/bmp/tiff）上的锚点由 `evidence_check` 核验为
`visual_anchored`（图存在 + sha256 等于 scope 声明 + 归一化包围盒有效）；像素语义再由算术与量程检查
（C03/C04/C06/C14）交叉复核。SVG/PDF 文本层/表格 JSON/图注文本上的锚点则要求**逐字切片**（`verified`）。
若你在宿主 OCR 工具下得到图内文字，可作为工作产物引用，但要在 `uncertainties` 标注其来源与质量。

## 三态结论语义（readable / inferred / unverifiable，外加 conflict）

| kind | 中文 | 允许层级 | 要求 |
|---|---|---|---|
| `readable` | **图中直接可读** | ≤ `met_tier_max = 2` | 锚点 `verified` / `visual_anchored` |
| `inferred` | **合理推断** | ≤ 3 | 必须写 `implication`（推理步骤），锚点仍须通过复检 |
| `unverifiable` | **无法确定** | 5 | 必须给 `absence_check`（被执行的探针清单与命中数） |
| `conflict` | **材料冲突** | ≤ 2 | 两处材料互相矛盾，两处都要定位 |

**层级由锚点的实际位置决定**：1 = 图/表本体（像素或表格单元格）、2 = 图注/表注、3 = 正文、
4 = 题录/元数据、5 = 只有交叉引用。「作者没有报告」（`unverifiable`）与「材料没给我们」
（`not_checked`）与「有证据表明读错/做错」（`conflict`）**三者不可混**。

## 20 条确定性一致性检查（全部公开）

| ID | 名称 | criticality | finding_type | 限值（常量） |
|---|---|---|---|---|
| C01 | 单位与轴标签一致 | critical | conflict | `unit_label_required=true` |
| C02 | 单位量级（mV vs V…） | critical | conflict | `unit_pair_rel_tolerance=0.10` |
| C03 | 线性刻度等距 | standard | inconsistency | `tick_rel_tolerance=0.02` |
| C04 | 对数/线性与刻度间隔 | critical | conflict | `log_spacing_rel_tolerance=0.05` |
| C05 | 轴方向与刻度序 | standard | inconsistency | `tick_rel_tolerance=0.02` |
| C06 | 数据点在轴量程内 | critical | conflict | `value_range_tolerance_frac=0.02` + 一个刻度步长 |
| C07 | 误差线定义与图注一致 | critical | conflict | `errorbar_caption_required=true` |
| C08 | 误差线符号/可负性 | standard | inconsistency | `errorbar_min_value=0.0` |
| C09 | 面板与图注字母对应 | standard | missing_element | `panel_caption_required=true` |
| C10 | 图例与系列对应 | standard | missing_element | `legend_series_required=true` |
| C11 | 分组 n 之和 = 总 N | critical | conflict | `n_abs_tolerance=0`（整数零容差） |
| C12 | 表内算术/百分比合计 | critical | conflict | `pct_tolerance_pp=0.5` |
| C13 | 双单位换算一致 | standard | conflict | 公开换算系数，`unit_pair_rel_tolerance=0.10` |
| C14 | 比例尺换算一致 | critical | conflict | `scale_bar_rel_tolerance=0.05` |
| C15 | 显著性结论有图中证据 | critical | unsupported_claim | `significance_claim_required=true` |
| C16 | 每条结论有可复核定位 | critical | unsupported_claim | `claim_keys_required=true` |
| C17 | 分类顺序与图注/表一致 | standard | inconsistency | `category_order_required=true` |
| C18 | 必做对象覆盖 | critical | missing_element | `coverage_floor=0.5` |
| C19 | 原文件保真（sha256） | critical | conflict | `fidelity_required=true` |
| C20 | 读数精度声明 | standard | advisory | `numeric_min_decimals=1`（S4） |

`criticality` 的含义公开：**若该检查不满足就会动摇任务对象的读数/结论，则为 `critical`，否则 `standard`**；
未列出的检查默认 `standard`。每条发现都带 `{field, offending_value, limit}`，使第二位复核者能复现。

**圆整容差（A18）**：由打印值复算时必须传播被打印值自身的末位圆整，否则会算出假冲突。
**判据细节**：C04 用「等差 or 等比」这一对判据双向检查，因此「声明 log 但刻度等差」与
「声明 linear 但刻度等比」都判冲突——这正是**不把对数轴当线性轴**的直接判据。

## 严重度矩阵（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`。

| finding_type | critical | standard |
|---|---|---|
| `conflict` | **S1 致命** | **S2 重大** |
| `missing_element` | **S1 致命** | **S2 重大** |
| `unsupported_claim` | **S2 重大** | **S3 一般** |
| `inconsistency` | **S2 重大** | **S3 一般** |
| `advisory` | **S4 建议** | **S4 建议** |
| `pending_recheck` | S2（若确认） | S3（若确认） |

- **S1 致命**（权重 8）：任务对象读错或必做对象缺失，结论按原文不能成立。
- **S2 重大**（权重 4）：影响读数正确性、可复现性或可核查性。
- **S3 一般**（权重 2）：局部不一致或完整性瑕疵。
- **S4 建议**（权重 1）：表述/精度层面的改进提示。
- `pending_recheck` 行带 `severity_confirmed=false`，**不参与** `finding_index` 与状态判定。
- 加权指标 `finding_index = Σ severity_weight` 公开给出；「提出多少条问题」不是质量指标。

## 分级与状态（两件事，不可混）

**A. `interpretation_verdict`（本次解读自身有多闭环）**：`clean` / `review`。
`review` 是**复查提示**，绝不是拒答。有 S1/S2、有待复核项、有必做对象未解析、有未提供图缺口 → `review`。

**B. `run_status`（契约状态，四值，按顺序取首个命中）**

| 条件 | status |
|---|---|
| case.json 缺失/不可解析/契约无法映射 | `input_error` |
| `checks_coverage < overall_coverage_min=0.50` 或材料完全不可读 | `insufficient_evidence` |
| 存在未解析的必做对象（缺口） | `partial` |
| 其余 | `answered` |

`coverage = 可判定行 / (可判定行 + 待复核行 + 未检查行)`；`not_applicable` 离开分母（A11）。
`dimension_coverage_floor = 0.50`。**弃权是评分输出，不是拒答。**

## 单位族、量级与换算（公开常量）

`unit_families` 把同一物理量的不同前缀归族（V/mV/µV/kV、Pa/kPa/MPa/GPa、m/mm/µm/nm、
g/mg/µg/kg、L/mL/µL/nL、s/ms/µs/ns/min/h、M/mM/µM/nM、Hz/kHz/MHz/GHz、bar/mbar、A/mA/µA/nA、
W/mW/kW/MW、J/mJ/kJ/MJ、%/percent/pct）；`unit_prefix_order` 给出每个前缀的 10 的幂，
C02 报出倍数 `10^(p_label − p_declared)`。双单位换算按 `unit_conversions`，key `"A->B"` 的语义是
**`value_B = value_A × F`**（例如 `mg/dL->mmol/L:glucose = 0.0555555556`、
`mmHg->kPa = 0.1333224`、`cm->in = 0.39370079`、`eV->J = 1.602176634e-19`）。
**换算表未收录的单位对一律 `unverifiable` 弃权，不判冲突（A07）。**

## 公开常量总表（唯一来源：`resources/figure-policy.json`）

| 常量 | 值 |
|---|---|
| `met_tier_max` | 2 |
| `tick_rel_tolerance` | 0.02 |
| `log_spacing_rel_tolerance` | 0.05 |
| `value_range_tolerance_frac` | 0.02 |
| `unit_pair_rel_tolerance` | 0.10 |
| `n_abs_tolerance` | 0（整数） |
| `pct_tolerance_pp` | 0.5 |
| `scale_bar_rel_tolerance` | 0.05 |
| `tick_min_count` | 3 |
| `quote_min_chars` / `quote_max_chars` | 2 / 400 |
| `dimension_coverage_floor` / `overall_coverage_min` | 0.50 / 0.50 |
| `consistency_check_count` | 20 |
| `active_element_kinds` | 16 |
| `active_scale_types` | 8（linear, log10, log2, ln, categorical, dual, date, unknown） |
| `active_error_bar_definitions` | 8（sd, sem, ci95, ci_other, min_max, iqr, range, unknown） |
| `active_claim_kinds` | 4（readable, inferred, unverifiable, conflict） |
| `active_statuses` | 4（answered, partial, insufficient_evidence, input_error） |
| `active_finding_types` | 5（conflict, missing_element, unsupported_claim, inconsistency, advisory） |
| `active_severity_levels` | 4（S1 8 / S2 4 / S3 2 / S4 1） |
| `active_evidence_tiers` | 5 |
| `active_rules` | 20（A01–A20） |
| `budget_max_model_requests_per_case` | 64 |
| `budget_max_case_seconds` | 900 |
| `budget_max_response_tokens` | 16384 |
| 包体限制 | ≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256` |
| 资源守卫 | 约 3× 随包示例；`max_total_seconds=60`、`max_single_seconds=10`、`max_child_rss_mib=512` |

## 输出契约（`result.json`）

`figure_ledger.py --result <path>` 先产出实质账本，再映射到案例自己的 `output_contract`：

- 外层字段：`case_id`、`status`、`result`、`claims`、`uncertainties`（外加 `evidence`、`changes`、
  `contract_conformance`、`notes`）；
- `result.element_inventory` = **逐元素清单**（kind、panel、label、unit、scale_type、读数、误差线语义、
  n、证据层级、锚点状态、locator）——「读得准 / 提得全」；
- `result.consistency_findings` = **20 条检查的发现**（每条带 `{field, offending_value, limit}` 与
  推导出的 severity）；`result.consistency_checks` = 20 行检查状态；
- `result.claim_chain` = **claim → evidence → implication**，只引 `readable` 证据，被封顶的结论显式标出；
- `result.coverage` = 检查覆盖度、必做对象覆盖度、缺口与解读判定；
- `result.gaps` = 未提供像素的图注缺口 + 未解析的必做对象（分开列）；
- `claims` = 契约要求的 `{kind, evidence, source_id, location}`（外加文本、含义、锚点状态、层级）；
- `uncertainties` = 未报告、无法判断、冲突、被降级项与缺口，各带 `reason_zh`；
- `contract_conformance` = 必需字段的命中/缺失；缺字段时运行降级为 `partial`，
  **绝不为填字段而编造科学内容**（A20）。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| case.json 缺失/不可解析/契约无法映射 | `input_error`，仍需产出契约形态的诚实空账本 |
| 材料被声明但未提供 | 相关必做对象 `missing_element`，运行 `partial`，**绝不推断其内容** |
| 图片 sha256 与 scope 不一致 | C19 conflict + `uncertainties`，运行仍继续 |
| 无文本层 PDF / 无 OCR | 记 `requires_ocr`，像素锚点走 `visual_anchored` 并说明其复核边界 |
| 图被裁剪 / 无坐标刻度 / 图例缺失 | 相关检查 `pending_recheck` 或 `not_checked`，写明原因 |
| 单位不明 | C01 报缺；「材料未标注单位」写进 `uncertainties`（不要等于无量纲） |
| 误差线未标注含义 | C07 要求必须是 `unknown`/`inferred` + `absence_check` |
| 曲线重叠/过曝导致读数不确定 | 读数量给 `decimals`/`approximate`，并在 `uncertainties` 说明 |
| 换算表未收录该单位对 | `unverifiable` 弃权，不判冲突 |
| 引文在材料中不存在 / 不在被引位置 | `not_found` / `misplaced` → 该行封顶 `pending_recheck`（A05） |
| 只有图注、未给像素的图 | `unprovided_figure_gaps`（缺口），**不构造**其点/轴/误差线（A08） |
| 同一主张有两个来源 | 更保守者优先；并列记录，绝不静默覆盖 |
| 重复运行 | 同一输入产出逐字节一致的账本（A15） |

## 限制与自查（Limits and self-check）

- 脚本是**顾问层**：任何入口都 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值。
  `interpretation_verdict` 只有 `clean`/`review`，`review` 是复查提示。
- 探针是关键字/正则法且限中英文：非常规措辞会让该行弃权——**弃权就是诚实输出**，可见于
  `coverage`、`pending_recheck` 与 `uncertainties`，而不是被猜出的判断。
- **像素语义的复核边界**：本包不重读像素内容，只核验「图存在 + sha256 匹配 + 包围盒有效」，
  并用算术/量程一致性交叉复核。要 OCR 灰度内容请用宿主 OCR 工具，并把质量写进 `uncertainties`。
- 本包只读材料，**不修改原件**；不替作者重画或重测。
- 确定性：同一输入重复运行逐字节一致（见 `scripts/self_test.py`、`scripts/resource_guard.py`）。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`，5 类缺陷 × 2 档
   criticality 全公开；`pending_recheck` 保留「若确认后」的等级但 `severity_confirmed=false`。
   它取代了「一律写成有问题」和「把硬伤写成建议」这两种常见失效。
2. **双向尺度判据**：C04 用等差/等比这一对判据同时抓「声明 log 而刻度等差」与「声明 linear 而刻度等比」，
   即题面点名的「不把对数轴当线性轴」；C06 再抓「读数落在轴量程之外」。
3. **保真的来源核验**：对 scope 的每张图重算 sha256 并与声明比对，把「我们读的是真材料」变成可机检事实。
4. **证据锚定 + 独立复检**：文本锚点必须是真实文件的逐字切片；栅格图锚点必须带有效包围盒并通过
   sha256 核验。`not_found`/`misplaced`/`visual_unanchored` 一律封顶为待复核，编造的片段无法通过。
5. **四态语义 + 分级弃权**：`readable` / `inferred` / `unverifiable` / `conflict` 分离，
   「材料未报告」用可执行的 `absence_check` 支撑，成为**被计分的输出**而不是猜测。
6. **缺口与必做对象分列**：scope 内未解析（缺项）与 scope 外未提供像素（缺口）分列，
   响应组织方修订 v2，**绝不构造未给像素的图**。

## Resources

- `resources/figure-policy.json` — **单一常量源**（`single_source_of_constants: true`，SHA-256 记在每份账本里）：
  16 元素类型 / 8 尺度 / 8 误差线语义 / 20 条检查（含 criticality 与限值）/ S1–S4 矩阵 /
  5 档证据层级 / 4 种 claim 语义 / 4 个状态 / 单位族与量级 / 换算系数 / 分级阈值 /
  20 条规则（A01–A20）/ 误判对照表 / 探针库 / A-B 示意口径 / 全部阈值与预算。
- `resources/figure-protocol.md` — 判据协议：六步流程、三态语义、20 条检查、严重度与状态、
  误判对照表、EX01 走查与自查清单。
- `resources/element-taxonomy.md` — 元素类型学：16 类元素的声明字段、锚点类型与典型失败。
- `resources/defect-library.md` — 缺陷库：按检查点列出真实高频缺陷与处置。
- `scripts/material_probe.py` — 登记真实材料 + 核对 scope（sha256/表 id/未提供图缺口）。
- `scripts/evidence_check.py` — 独立复检每条锚点（verified/misplaced/not_found/visual_anchored/absence）。
- `scripts/consistency_audit.py` — 20 条确定性一致性检查引擎。
- `scripts/severity_grade.py` — 公开矩阵的严重度推导、覆盖度与四状态判定。
- `scripts/figure_ledger.py` — 账本编排与契约形态 `result.json`。
- `scripts/result_check.py` — 按公开规则回读结果。
- `scripts/self_test.py` — 全量行为自检（deterministic）。
- `scripts/resource_guard.py` — 约 3× 示例的资源守卫。
- `scripts/ab_harness.py` — 同输入 A/B 示意打分（按题面子权重，示意值）。
- `scripts/review_workbench.py` — 第二复核者 diff 与裁决队列。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `examples/example-case/EX01…EX03/` — 作者自编合成示例（SVG/文本图 + 字面表格），含 golden 账本与
  **标明为示意**的两臂输出。**不是组织方案例，也不是官方答案。**
- `tests/` — 包入口套件、案例形态矩阵、包审计与 MANIFEST 校验、题面行缺口矩阵。
- `README.md` — 安装、调用、限制、失败与恢复、复用、自查。
- `SUBMISSION.md` / `VALIDATION.md` — 提交叙述与**实际跑过**的检查与数字。
- `MANIFEST.txt` — 每个随包资源的 SHA-256 与字节数。
