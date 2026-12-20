# 科研图表与表格解读协议（figure-protocol）

本文件是判据协议；**所有阈值与枚举的唯一常量源是 `resources/figure-policy.json`**（每份账本都记录它的
SHA-256）。本文件解释怎么用这些常量，不另设数值。

## 1. 三条不可违背的事实纪律（规则 A01/A03/A17）

1. **只读真实文件**：`/input/case.json`、`task.md` 及其指名的每个文件是唯一事实依据。文件名、领域标签、
   图注标题、本 Skill 都只是导航，不能代替原文。
2. **每条正向读数都有定位**：`locator = {source_id, kind, anchor[, bbox]}`，`anchor` 必须是真实文件里的
   逐字切片（文本源），或带有效归一化包围盒的像素锚点（栅格图）。
3. **不编造**：未报告的量写 `unverifiable` 并给 `absence_check`；缺失的软件状态、误差线、基准分数一律不写。

## 2. 六步工作流

### 第 0 步 — 先落盘（预算纪律）

在展开任何解析之前先跑一次无 `--spec` 的账本，得到一个合法的 `result.json`（status 必为
`partial` 或 `insufficient_evidence` 之一，并列出缺口）。之后每一次补充都只是覆盖它。

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/figure_ledger.py \
  --case /input/case.json --input-dir /input \
  --work /app/work --result /app/output/result.json
```

### 第 1 步 — 清点材料（material_probe）

读 `/input` 下的每个真实文件，登记 `path/kind/bytes/sha256/抽取质量/像素尺寸`，并核对
`organizer_supplied_scope`：

* 每个 `required_actual_image_files[].sha256` 用**实际字节**重算；
* 每个 `required_literal_source_table_ids` 在真实 JSON 材料中查找；
* 只在文字里出现、**未给像素**的图（如 “Figure 3”）列进 `unprovided_figure_gaps` —— 这是**缺口**，
  不是要补齐的隐藏任务（修订 v2）。

```bash
python3 /skills/weekly-skill/scripts/material_probe.py \
  --input-dir /input --case /input/case.json --out /app/work/probe.json
```

抽取质量记 `native` / `pixels` / `requires_ocr` / `ocr_uncertain` / `unreadable`。栅格图的像素语义不能
逐字引用：像素锚点由 `evidence_check` 以「图存在 + sha256 匹配 + 包围盒有效」核验为 `visual_anchored`，
再由数值一致性检查（C03/C04/C06/C14）交叉复核。

### 第 2 步 — 声明元素清单（spec.json）

按 `resources/element-taxonomy.md` 逐元素声明。**清单里只放你在材料里真的看到/读到的内容**；
读不到就写进 `uncertainties` 并给 `absence_check`，不要用“大概”填数。

### 第 3 步 — 锚点复检（evidence_check）

```bash
python3 /skills/weekly-skill/scripts/evidence_check.py \
  --spec /app/work/spec.json --probe /app/work/probe.json --out /app/work/evidence.json
```

| 状态 | 含义 | 后果 |
|---|---|---|
| `verified` | 引文是所引源里的逐字切片 | 可用；层级由锚点类型决定 |
| `misplaced` | 引文存在但不在所引文件 | 该行封顶 `pending_recheck` |
| `not_found` | 材料里找不到 | 该行封顶 `pending_recheck` |
| `visual_anchored` | 栅格图存在、sha256 与 scope 一致、包围盒有效 | 可用（层级 1） |
| `visual_unanchored` | 图/sha/包围盒缺一 | 该行封顶 `pending_recheck` |
| `absence_recorded` | “材料未报告”，附可执行探针清单 | 合法弃权输出 |

### 第 4 步 — 确定性一致性检查（consistency_audit）

20 条公开检查（C01–C20），每条给出 `{field, offending_value, limit}`。见 §4。

### 第 5 步 — 严重度与状态（severity_grade）

`severity = severity_matrix[finding_type][criticality]`；`run_status` 由**必做对象覆盖度与输入契约**决定，
**不**由发现数量决定。见 §6。

### 第 6 步 — 回读（result_check）

```bash
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --case /input/case.json --report /app/work/readback.json
```

`clean` 表示内部一致；`review` 是**复查提示**，永远不是拒答。

## 3. 三态结论语义（readable / inferred / unverifiable，外加 conflict）

| kind | 中文 | 允许的证据层级 | 要求 |
|---|---|---|---|
| `readable` | 图中直接可读 | ≤ `met_tier_max = 2` | 锚点 `verified` / `visual_anchored`；读的是刻度/单元格/图例/标注 |
| `inferred` | 合理推断 | ≤ 3 | 必须写 `implication`（推理步骤），锚点仍须通过复检 |
| `unverifiable` | 无法确定 | 5 | 必须给 `absence_check`（被执行的探针清单与命中数） |
| `conflict` | 材料冲突 | ≤ 2 | 两处材料互相矛盾，两处都要定位 |

**层级（tier）由锚点的实际位置决定**：1=图/表本体（像素或表格单元格）、2=图注/表注、
3=正文、4=题录/元数据、5=只有交叉引用。判 `readable` 必须 ≤ 2；只看摘要/正文就写成“图中直接可读”
会被 C16 的封顶规则挡回来。

**“未报告”没有可引的句子**：用 `absence_check` 记录被执行的探针 id 与命中数（探针库在
`figure-policy.json → absence_probe_library`）。要推翻它，只需贴一段真实存在的原文片段。

## 4. 20 条确定性检查（全部公开，见 policy 的 `consistency_checks`）

| ID | 名称 | criticality | finding_type | 判据（限值） |
|---|---|---|---|---|
| C01 | 单位与轴标签一致 | critical | conflict | 标签须含声明单位（`unit_label_required`） |
| C02 | 单位量级 | critical | conflict | 同族不同 10 的幂须报倍数（`unit_pair_rel_tolerance=0.10`） |
| C03 | 线性刻度等距 | standard | inconsistency | 相邻差相对容差 `tick_rel_tolerance=0.02` |
| C04 | 对数/线性与间隔 | critical | conflict | 等比 vs 等差，容差 `log_spacing_rel_tolerance=0.05` |
| C05 | 轴方向与刻度序 | standard | inconsistency | 声明方向须与刻度单调序一致 |
| C06 | 数据点在轴量程内 | critical | conflict | 超出 `[min,max]` 放宽 `value_range_tolerance_frac=0.02` + 一个刻度步长 |
| C07 | 误差线定义与图注 | critical | conflict | 图注标记与声明定义须一致（SD/SEM/95%CI/范围） |
| C08 | 误差线符号/可负性 | standard | inconsistency | 幅值 > 0 |
| C09 | 面板与图注字母对应 | standard | missing_element | 图注字母与清单面板一一对应 |
| C10 | 图例与系列对应 | standard | missing_element | 系列↔图例条目双向映射 |
| C11 | 分组 n 之和 = 总 N | critical | conflict | 整数零容差 `n_abs_tolerance=0` |
| C12 | 表内算术/百分比合计 | critical | conflict | `pct_tolerance_pp=0.5` |
| C13 | 双单位换算 | standard | conflict | 公开换算系数，容差 `unit_pair_rel_tolerance=0.10` |
| C14 | 比例尺换算 | critical | conflict | `scale_bar_rel_tolerance=0.05` |
| C15 | 显著性结论有图中证据 | critical | unsupported_claim | 须挂到标记或 p 值 |
| C16 | 每条结论有可复核定位 | critical | unsupported_claim | 四键齐全 + 锚点通过复检 |
| C17 | 分类顺序与图注/表一致 | standard | inconsistency | 首现顺序 |
| C18 | 必做对象覆盖 | critical | missing_element | scope 的图与表都要被解析 |
| C19 | 原文件保真（sha256） | critical | conflict | 重算值必须等于 scope 声明值 |
| C20 | 读数精度声明 | standard | advisory | 小数位或近似标记（S4） |

**圆整容差（A18）**：由打印值复算时必须保留被打印值自身的末位圆整，否则会算出假冲突。

## 5. 单位族与量级

`unit_families` 把同一物理量的不同前缀归为一族；`unit_prefix_order` 给出每个前缀的 10 的幂。
C02 对同族不同量级（mV vs V、kPa vs Pa、µL vs mL…）报错并给出倍数 `10^(p_label − p_declared)`。
双单位换算按 `unit_conversions`：key `"A->B"` 的语义是 `value_B = value_A × F`；
表里没收录的单位对一律 `unverifiable` 弃权，**不**判冲突。

## 6. 严重度矩阵与状态（derived, not assigned）

| finding_type | critical | standard |
|---|---|---|
| `conflict` | **S1** | **S2** |
| `missing_element` | **S1** | **S2** |
| `unsupported_claim` | **S2** | **S3** |
| `inconsistency` | **S2** | **S3** |
| `advisory` | **S4** | **S4** |
| `pending_recheck` | S2（若确认） | S3（若确认） |

权重：S1=8, S2=4, S3=2, S4=1。`pending_recheck` 行带 `severity_confirmed=false`，**不计入**索引。

`run_status` 四值由以下顺序决定（出首个命中）：

1. case.json 缺失/不可解析/契约无法映射 → `input_error`
2. `coverage < overall_coverage_min(0.50)` 或材料完全不可读 → `insufficient_evidence`
3. 存在未解析的必做对象 → `partial`
4. 其余 → `answered`

`interpretation_verdict` 只有 `clean` / `review`：`review` 是复查提示，绝不是拒答。

## 7. 误判对照表（必须在自查时过一遍）

| 症状 | 控制 |
|---|---|
| 把非数据元素当数据（轴标题/网格/图例框/比例尺当数据点） | 必须声明 `kind`；`series`/`data_point` 须有 `panel_id` 与轴映射 |
| 一律写成“有问题” | 只有正向反驳证据才判 `conflict`；其余进 `pending_recheck`/`not_checked`/`advisory` |
| 把“未标注”写成 0 或猜测值 | 写 `unverifiable` + `absence_check`，绝不填数 |
| 把对数轴当线性轴 | C04 等差/等比双向判据 + 给定容差 |
| 跨子图错配编号 | 每个 element/claim 带 `panel_id`；C09 校验图注字母 |
| 图表不支持的解释写成观测 | C15 要求显著性挂标记/统计量；claim 链只引 `readable` |
| 把 scope 未提供的图当缺项 | A08：scope 内未解析 vs scope 外未提供分列，后者只记缺口 |

## 8. EX01 走查（合成示例，见 `examples/example-case/EX01/`）

* `material_probe`：`artifacts/figure1.svg` 存在、sha256 与 scope 一致；`EX01-P003` 在表 JSON 中找到；
  caption 只提到 Figure 1，且该图已提供 → 无“未提供图”缺口。
* `spec`：y 轴 `Ultimate tensile strength (MPa)` / MPa / linear / ticks `[0,20,40,60,80,100]`，
  三个柱值 52.3 / 61.7 / 74.9，误差线声明 `sem`，caption 写明 `standard deviation (SD)`。
* `consistency_audit`：**C07 S1**（声明 sem，图注只写 SD）；**C11 S1**（分组 n 之和 18 ≠ 报告 N=20）；
  **C20 S4**（第三个读数没写精度）。其余 17 条通过。
* `severity_grade`：`answered`（必做对象都已解析）；`interpretation_verdict=review`（存在 S1）。
* 三条 claim：`CL1 readable`（锚点 verified，层级 1）、`CL2 inferred`（含算术 implication）、
  `CL3 unverifiable`（`absence_check=["errorbar_definition"]`）。

## 8.5 失败处理与恢复

| 失败 | 处置 | 恢复 |
|---|---|---|
| case.json 缺失/不可解析 | `input_error`，仍产出契约形态空账本 | 修好输入后重跑 |
| 必做图/表未解析 | 该对象 `missing_element`，`status=partial` | 补 `spec.json` 后重跑 |
| 图片 sha256 与 scope 不一致 | C19 conflict + uncertainty | 核对 scope 或材料版本 |
| 锚点未通过复检 | 该行封顶 `pending_recheck` | 修引文或改 `unverifiable`+`absence_check` |
| 材料完全不可读 | `status=insufficient_evidence` | 用宿主 OCR 后重跑，并记抽取质量 |

**脚本恒 exit 0**：任何数据问题都不会让运行失败，只会改变某一行的状态。

## 9. 自查清单

- [ ] 先跑过无 spec 的账本，`/app/output/result.json` 已存在
- [ ] `probe.image_fidelity` 每张必做图都 `match=true`，或已在 `uncertainties` 说明
- [ ] `probe.table_fidelity` 每个必做表 id 都 `present=true`
- [ ] 每个 `readable` claim 的 `anchor_status ∈ {verified, visual_anchored}` 且 `tier ≤ 2`
- [ ] 每个“未报告”都带 `absence_check`
- [ ] 未提供像素的图只在 `gaps`，没有为它编造点/轴/误差线
- [ ] `result_check.py` 报 `clean`，或每条 problem 都能解释
- [ ] 账本里的 `status`、`claims[].kind`、字段名与 case 的 `output_contract` 完全一致
