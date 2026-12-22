# 编辑协议（edit-protocol）

本文件是 `SKILL.md` 的判据细则：区域归一化、方向判定、三态结论、误判对照表、自查清单。
所有阈值都在 `resources/edit-policy.json`（**单一常量源**）里；此处不重复定义新阈值。

## 0. 只读真实文件，不按标签猜

每一轮的**底图版本**、**改哪里**、**怎么改**、**哪些区域不能动**，均由输入明确指定；本 Skill 的每一步都只是把输入里的这些声明变成可机检的约束，不自行发明目标或保护范围。

`/input/case.json`、`/input/task.md` 与它们指名的每个文件是**唯一事实依据**。
文件名、扩展名、领域标签、模板与本 Skill 都只是导航，不能代替原文。**只读真实文件**：
不存在的像素不构造，没写的数值不补全，没给的对象不假设它存在。

## 1. 七步流程（每一步都可单独重跑）

1. `inventory` — 登记每个输入文件（rel / bytes / sha256 / kind / 宽高）、解析
   `case.json` 的 `output_contract`、解析 `versions.json`、读 `capability_scope.json`。
2. 写 `edit-spec.json` — Agent 从 `task.md` 归一化出本轮 `edits` / `targets` / `protect` /
   `inherit` 与 `base_version`。**只写材料里真的写了的**。
3. `plan` — 解析底图版本（id / sha256 / 路径），归一化区域，写出 `plan.json`、
   `prompt.md`、`mask-overlay.png`。
4. 渲染 — 默认 `edit_render.py --plan plan.json --out figure.png` 确定性写出 `figure.png`（只在目标区域内改，保护区域优先）；也可用 `prompt.md` + 底图（必要时 `mask-overlay.png`）交给图像模型生成同一路径。
5. `edit_verify` — 实测改动、保护、未触及、继承；写 `diff.json`、`before_after.png`、
   `changes.md`。
6. `commit` + `finalize` — 只追加版本台账；按案例 `output_contract` 组装 `result.json`。
7. `result_check` — 回读契约、状态对齐、台账哈希、产物存在；必要时 `rollback`。

## 2. 区域归一化（区域坐标口径）

- 坐标一律是**归一化** `[x0, y0, x1, y1] ∈ [0,1]`，左上为原点，`x0<x1` 且 `y0<y1`。
- 归一化坐标 → 像素：`px0=round(x0*W)`，`px1=max(px0+1, round(x1*W))`（确定性）。
- 也支持 `kind:"polygon"`（`points` 顶点列表，偶奇扫描线填充）与 `kind:"object_id"`
  （必须带 `coord` 才能像素复核；不带则 V05）。
- 目标区域（`targets`）是**允许改动**的范围；保护区域（`protect`）是**必须保持原样**的
  范围；两者之外的所有像素也必须保持原样（由 `untouched.identity_ratio` 度量）。
- 红色分区不是保护：**保护优先于目标**——若某像素同时落在目标与保护里，它按保护判定
  （`allowed` 是两者的并集用于 untouched 计算，但 `protects[].identity_ratio` 单独判定）。

## 3. 方向判定（怎样才算「改好」）

| 方向 | 判据 | 阈值（常量） |
|---|---|---|
| 目标改好了 | `changed_frac = 目标区域内改动像素 / 区域面积 ≥ changed_frac_min` → `landed=true` | 0.005 |
| 改动不越界 | 改动包围盒 ⊆ 目标并集按 `bbox_growth_max_frac` 外扩 | 0.02 |
| 保护保持原样 | `identity_ratio = 1 − 保护区域内改动像素 / 区域面积 ≥ protect_identity_min_ratio` | 0.99 |
| 范围外保持原样 | `untouched.identity_ratio ≥ untouched_identity_min_ratio` | 0.995 |
| 改动不过散 | 改动连通分量 ≤ 目标数 × `changed_components_per_target_max` | 2 |
| 继承延续 | `inherits[].still_differs_from_original_ratio ≥ inherited_region_min_ratio` | 0.90 |
| 尺寸一致 | `|edited − base| ≤ dimension_mismatch_tolerance_px` | 0 |

「改动像素」的定义：任一 RGB 通道的绝对差 **> `channel_abs_tolerance`（8）**。
这是抗锯齿/有损压缩的容差（A18），不是「允许改」——保护区域只容许极少量噪声像素落在
`1 − 0.99 = 1%` 以内；理想情况下保护区域 `identity_ratio = 1.0`。

**视觉融合**的判据只有两个可测代理：①改动落在允许区域内（不越界）；②改动区域的像素边界
在 `channel_abs_tolerance` 内不产生额外散落分量（V12）。其余主观融合度由平台评测，本包不
声称能自动打分。

## 4. 三态结论（readable / inferred / unverifiable）

- **readable**：由字节计算得到的数字（改动像素、占比、身份比、包围盒、连通分量）。
- **inferred**：由 readable 数字 + 公开阈值推出的判断（`landed`、`clean/review`、
  `answered/partial/not_applied`）。
- **unverifiable**：像素不可读、区域无几何、未提供 round-0 原图时的 `still_differs_from_original_ratio`。
  它出现在 `uncertainties` 里，带 `{field, offending_value, limit}` 依据，**不猜值**。

## 5. 误判对照表（常见错法 → 被抓出的检查）

| 现象 | 检查 | 说明 |
|---|---|---|
| 整图被重绘（不只目标变） | V08 / V11 / V12 | 范围外改动或连通分量飙升 |
| 只改了相邻对象、目标没变 | V09 | 目标改动占比 < `changed_frac_min` |
| 保护范围（图例/坐标轴/比例尺）被改 | V07 | 保护区域 `identity_ratio < 0.99` |
| 产物被缩放/裁剪 | V04 | 尺寸不一致 |
| 用 round-0 原图当底图，丢了上一轮已确认修改 | V13 | `still_differs_from_original_ratio < 0.90` |
| 继承区域相对底图变了 | V13 / V07 | `inherits[].unchanged_vs_base_ratio` 下跌 |
| 底图换了文件却没对 sha256 | V02 | `fidelity=mismatch` |
| 把整张 PNG 重编码导致保护区域大面积变了 | V07/V08 | 用容差判定，不要求逐字节相同 |
| 目标区域写错（坐标越界/归一化错） | V05 / V10 | 区域不可复核或包围盒越界 |
| 无法改却写成已改 | V16 | `status=answered` 但没有实测指标 |

## 6. 对比文件口径

`before_after.png` = **before | after | diff** 三联（左→右，`compare_gap_px=6` 间隔）：
左 = 底图（本轮声明的 `base`），中 = 产物（`figure.png`），右 = diff 面板（白底，改动像素
标红）。尺寸不一致时只出 before|after 两联，并在 `findings` 写 V04。

## 7. 失败处理（摘要，详表见 `resources/failure-policy.md`）

任何一步失败都不静默：写进 `findings`（带 `{field, offending_value, limit}` 与 `severity`）、
`uncertainties`（带 `reason_zh` 与依据），并且**仍产出契约形态的 `result.json`**。
`partial` / `not_applied` / `input_error` 是**诚实输出**，不是拒答；所有脚本恒 exit 0。

## 8. 自查清单（Agent 每轮跑完对照）

1. `result.json.case_id` 是否等于 `case.json` 的 `case_id`？
2. `output_contract` 的每个必填字段是否都在 `result` 里？`contract_conformance.missing` 是否为空？
3. `pixel_metrics.targets[].landed` 是否全部为 true？否则 `status` 不是 `answered`。
4. `pixel_metrics.protects[].identity_ratio` 是否都 ≥ `protect_identity_min_ratio`？
5. `pixel_metrics.untouched.identity_ratio` 是否 ≥ `untouched_identity_min_ratio`？
6. `inherits[]` 是否都 `preserved=true`（或在 `uncertainties` 里写明为何不可验证）？
7. `version_ledger.entries` 是否有本轮产物、sha256 是否与字节一致？
8. `before_after.png` 与 `changes.md` 是否都指向同一个底图 sha256（V15）？
9. 有没有把「没改好」写成「改好」？有没有编造原图里没有的实验细节？
10. `result_check.py` 的 `readback` 是否为 `clean`？若不是，是否把 findings 带进了交付？
