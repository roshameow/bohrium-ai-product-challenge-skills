---
name: local-figure-edit-version-guard
description: >-
  Guide an AI agent to make SURGICAL local edits to a scientific figure with
  continuous version protection: identify and version the base image (version id
  + sha256 + backup), resolve which base version each round must use, apply only
  the named minimal edit (colour / material / shape / asset replacement) inside
  the declared target region, keep every protected and untouched region
  byte-identical, inherit previously confirmed edits across rounds, record a
  measured before/after diff (changed vs untouched objects), build the
  before/after comparison image and the changes record, emit the case's exact
  output_contract result.json, and allow rollback to a previous version. Honest
  abstention (not_applied / partial) is an output, never a refusal. Use for
  科研绘图、局部修改、只改一个对象的颜色/材质/形状/替换素材、保护其他区域、
  连续多轮修改、选错底图、版本保护、回滚、surgical figure edit, local image
  edit, preserve untouched regions, multi-round version continuity, before/after
  comparison, figure edit version ledger.
---

# Local figure edit with version protection（局部修改与连续版本保护）

把「一轮局部修改」变成**可复核的、版本受保护的交付**：先确认底图版本（id + sha256 +
备份），只在声明的目标区域内改命名对象，保护范围内逐点保持原样，此前已确认的修改必须
延续，最后产出契约要求的 `figure.png`、`before_after.png`、`changes.md` 与
`result.json`。修改后的图像默认由随包确定性渲染器 `edit_render.py` 在声明目标区域内落笔生成
（也可把 `prompt.md` 交给平台图像模型执行）；本包用确定性脚本**实测**改没改对、有没有越界、有没有丢历史。

决定本题分数的三件事，本 Skill 正好回答这三件：

1. **指定的部分改好了吗** → 目标区域改动占比 ≥ `changed_frac_min`，改动包围盒不越界；
2. **不该改的地方保持原样吗** → 保护范围身份保持比 ≥ `protect_identity_min_ratio`，
   范围外身份保持比 ≥ `untouched_identity_min_ratio`；
3. **前几轮已确认的修改还在吗** → 底图必须是本轮指定版本且为已确认的最新版；已确认区域
   仍需与 round-0 原图不同（`inherited_region_min_ratio`）。

## Reference canvas or cropped panel?

For an `asset_replace` edit set `asset_layout` to `canvas` for a full reference image or `patch` for a cropped replacement. `auto` accepts a pixel-exact target-sized patch, otherwise uses the canvas mapping. An aspect ratio alone cannot distinguish them. Inspect the rendered edges and all protected pixels before approving. Prefer `canvas` when a scaled full reference happens to match the box dimensions.

## 评分维度对齐（与题面四个计分口径一一对应）

| 题面计分口径 | 本包对应的可实测证据 |
|---|---|
| **指定的部分是否改好**（目标对象是否真的**改成**了声明的颜色/材质/形状/素材） | `pixel_metrics.targets[].changed_frac ≥ changed_frac_min` 且 `landed=true`（V09）；改动包围盒不越界（V10） |
| **不该改的地方是否保持原样** | `pixel_metrics.protects[].identity_ratio ≥ protect_identity_min_ratio`（V07）；`untouched.identity_ratio ≥ untouched_identity_min_ratio`（V08/V11） |
| **是否保留前几轮已确认的修改** | 底图版本与 sha256（V01/V02/V03）+ `inherits[].still_differs_from_original_ratio ≥ inherited_region_min_ratio`（V13） |
| **修改效果和交付文件是否符合要求** | 目标改动落在允许区域内、`channel_abs_tolerance` 抗噪下的**融合**边界；`figure.png` / `before_after.png` / `changes.md` / `result.json` 四件产物齐全且契约字段完整（V14/V15/V16） |

支持的变化范围：**颜色、材质、形状、替换素材**（`edit_kinds`）；每轮的**轮次与版本依赖**
由 `versions.json` 与本轮 `edit-spec.json` 的 `round` / `base_version` 声明。

## 用途与适用对象

正式参赛**不需要**提前制作测试案例结果文件：平台会把本 Skill 挂到 `/skills/weekly-skill`，由 AI 读它并在固定案例上按工作流产出结果（默认由随包确定性渲染器写 `figure.png`，外部图像模型可选）。包内 `examples/` 的样例是作者自编的 **synthetic 合成示例**，**不是组织方案例**，也不是官方答案。

**触发（load this Skill when）**：题面给出原图、目标对象/修改区域、具体修改说明、保护
范围、本轮应使用的底图版本（必要时含替换素材），要求**只改图中指定部分并保留其他内容**，
且可能连续多轮、每轮基于指定版本并保留此前已确认的修改。

**Does:** 清点输入并核对底图 sha256；确定本轮底图版本；把目标/保护范围归一化为可像素
复核的区域；生成图像模型可执行的局部修改指令（含高亮底图），并默认用确定性渲染器在目标区域内落笔产出 `figure.png`；实测改动与未改动区域；把
版本登记进只追加的版本台账（含字节备份）；支持回滚到台账里存在的版本；按案例自己的
`output_contract` 产出 `result.json`；把「没改好 / 越界 / 丢了历史 / 证据不足」如实写进
结果，而不是猜。

**明确不处理（does not）：** 成组文字与语言版本排版（G04）；重新绘制整张图、重排布局、
改坐标轴/刻度/单位/图例/比例尺语义；凭空捏造或恢复原图中不存在的实验细节；替作者重新
测量数据；检索文献或撰写论文结论。也不把「看起来差不多」当作改好了。

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`、`/input/task.md` |
| 输入材料 | 原图（`current.png` 等）、`versions.json`、`capability_scope.json`、必要时替换素材；一切以**实际文件**为唯一事实依据 |
| 结构化修改声明（Agent 填） | `/app/work/edit-spec.json`（见下） |
| Work artefacts | `/app/work/`（`inventory.json`、`plan.json`、`prompt.md`、`mask-overlay.png`、`diff.json`、`version-ledger.json`、`rollback.json`、`readback.json`、`versions/`） |
| 最终产物 | `/app/output/figure.png`、`/app/output/before_after.png`、`/app/output/changes.md`、`/app/output/result.json` |
| Mounted Skill | `/skills/weekly-skill/`（提交入口 `/app/submission/SKILL.md`） |
| 提交包形态 | 纯文本，≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256` |
| 依赖 | Python 3.9+ 标准库即可（纯标准库 PNG 编解码，无 NumPy/SciPy/PIL） |
| Determinism | 同一输入重复运行，`result.json` / `diff.json` / `changes.md` / `prompt.md` **逐字节一致** |
| 运行资源 | 以运行环境中的 `environment/resources.yaml` 为准 |

读 `/input/case.json`、`/input/task.md`、它指名的每个文件与 `environment/resources.yaml`
（若存在）。**只读真实文件，不要按文件名或标签猜内容。**

## 首先保护已确认版本

分别核对 `plan.base.fidelity` 与 `diff.base.fidelity`。两者有 `mismatch` 就拿原始版本标识回查：不要把相对错误底图的零变化说成“已保留”，也不要发布为确认版本。确认前的图稿只作为候选，记录哪些内容尚未核实。多边形坐标为连续画布边界，1.0 表示外沿而不是最后一个像素中心。检查目标面积及边缘漏改。

每案使用独立工作目录，串行登记。每个不同内容要用新版本号；`commit` 重复登记相同 ID 与内容时返回原条目，遇到同名异稿则返回空条目而不覆盖。读取返回的 `entry`，不能仅依据退出码。`rollback` 指定原因及台账、备份目录之外的输出路径，只有与原记录摘要一致的字节才能用于恢复。读回 `ok` 后再使用。

## 工作流（7 步，命令按顺序）

```bash
mkdir -p /app/work /app/output

# 1) 清点输入 + 读取案例契约 + 解析 versions.json
python3 /skills/weekly-skill/scripts/edit_guard.py inventory \
  --input-dir /input --case /input/case.json --out /app/work/inventory.json

# 2) 依据 task.md 写 /app/work/edit-spec.json（结构见下），再解析底图与区域
python3 /skills/weekly-skill/scripts/edit_guard.py plan \
  --input-dir /input --case /input/case.json \
  --inventory /app/work/inventory.json --spec /app/work/edit-spec.json \
  --work /app/work --out /app/work/plan.json \
  --prompt-out /app/work/prompt.md --overlay /app/work/mask-overlay.png

# 3) 确定性局部渲染 figure.png（只改目标区域，保护区域与其他像素不动；外部图像模型可选）
python3 /skills/weekly-skill/scripts/edit_render.py \
  --plan /app/work/plan.json --out /app/output/figure.png --json
# 也可改用 /app/work/prompt.md（+ mask-overlay.png 底图）调用图像模型，把它保存为同一路径

# 4) 实测差异，生成对照与修改记录
python3 /skills/weekly-skill/scripts/edit_verify.py \
  --base /input/current.png --edited /app/output/figure.png \
  --original /input/original.png \
  --plan /app/work/plan.json \
  --comparison /app/output/before_after.png --changes /app/output/changes.md \
  --out /app/work/diff.json --json

# 5) 登记版本（只追加），再组装契约形态的 result.json
python3 /skills/weekly-skill/scripts/edit_guard.py commit \
  --work /app/work --file /app/output/figure.png --id v2 --role candidate --round 1
python3 /skills/weekly-skill/scripts/edit_guard.py finalize \
  --case /input/case.json --work /app/work --output-dir /app/output

# 6) 回读
python3 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json --json

# 7) 需要时回滚到台账里的版本（必须写原因）
python3 /skills/weekly-skill/scripts/edit_guard.py rollback \
  --work /app/work --to v2 --target /app/output/figure.png --reason "回退到上一轮已确认版本"
```

**所有脚本恒 exit 0**（只有 advisory 层，没有 `--strict`、没有任何能拒绝合法输入的阈值）。
文件不可读、契约字段无法映射、栅格不支持 → 运行记 `partial` / `input_error` 并保留证据；
**缺失证据只让某一行弃权，不让整次运行失败**。

## 结构化修改声明 `/app/work/edit-spec.json`

只放**你在 task.md / case.json 里真的看到的**信息；`round` 与 `base_version` 必须写明。

```json
{
  "case_id": "CASE-001",
  "round": 2,
  "base_version": "v2",
  "edits": [{"edit_id": "E2", "kind": "colour", "object": "第 1 根柱",
             "object_id": "bar1", "from": "#c23c3c", "to": "#9467bd",
             "to_rgb": [148, 103, 189], "region_index": 0,
             "instruction": "第 1 根柱由红色改为紫色，形状/位置不变",
             "locator": "input/task.md#round-2"}],
  "targets": [{"kind": "rect", "coord": [0.14, 0.55, 0.26, 0.86], "label": "bar1",
               "locator": "input/task.md#round-2"}],
  "protect": [{"kind": "rect", "coord": [0.08, 0.10, 0.10, 0.88], "label": "yaxis"},
              {"kind": "rect", "coord": [0.79, 0.14, 0.95, 0.44], "label": "legend"}],
  "inherit": [{"edit_id": "E1", "round": 1, "confirmed": true,
               "kind": "rect", "coord": [0.48, 0.30, 0.60, 0.86], "label": "bar3"}],
  "replace_asset": null
}
```

- `targets` / `protect` 的 `coord` 是**归一化坐标** `[x0,y0,x1,y1] ∈ [0,1]`（左上原点）；
  也支持 `kind:"polygon"` + `points`，或 `kind:"object_id"` + `coord`。
- `inherit` 列的是**此前已确认**、本轮必须原样保留的改动区域（带 `round`）。
- `edits[].kind ∈ {colour, material, shape, asset_replace}`（`text_scope_out` 属 G04，本 Skill 不处理）。

## 底图版本怎么定（三件事）

1. **版本 id**（`versions.json` 的 `version_id`）、**sha256**（与声明比对，记 `fidelity`）、
   **来源路径**。缺一即记 `uncertainties`，绝不用文件名代替内容。
2. **本轮指定版本**：优先 `edit-spec.base_version`，其次 `versions.json` 的
   `base_version/base/current_version/required_base`；都没有才回退到「已确认的最新版」
   （`confirmed=true`、`round` 最大）或「最大的栅格文件」，并写明 `base_selection_rule`
   与 `base_selection_basis`（field / offending_value / limit）。
3. **连续性**：本轮底图必须**已经包含此前已确认的改动**。选错底图（例如用 round-0 原图）
   会被 `V13` 抓出：继承区域「相对原图仍改动比」< `inherited_region_min_ratio`。

## 16 条确定性一致性检查（全部公开，见 `resources/edit-policy.json`）

| ID | 名称 | criticality | finding_type | 限值（常量） |
|---|---|---|---|---|
| V01 | 声明了本轮底图版本 | critical | missing_element | `version_required=true` |
| V02 | 底图 sha256 与声明一致 | critical | conflict | `fidelity_required=true` |
| V03 | 底图是本轮指定且为已确认的最新版 | critical | conflict | `inherited_region_min_ratio=0.90` |
| V04 | 产物与底图同尺寸 | critical | conflict | `dimension_mismatch_tolerance_px=0` |
| V05 | 目标区域带可定位声明 | critical | missing_element | `target_required=true` |
| V06 | 保护范围已声明 | critical | missing_element | `protect_required=true` |
| V07 | 保护范围内身份保持 | critical | conflict | `protect_identity_min_ratio=0.99` |
| V08 | 目标与保护范围之外的像素保持 | critical | conflict | `untouched_identity_min_ratio=0.995` |
| V09 | 目标区域确实发生声明类型的改动 | standard | unsupported_claim | `changed_frac_min=0.005` |
| V10 | 改动包围盒不越出目标区域容差 | standard | inconsistency | `bbox_growth_max_frac=0.02` |
| V11 | 目标/保护范围外无越界改动 | critical | conflict | `channel_abs_tolerance=8` |
| V12 | 对象计数保持 | standard | missing_element | `object_count_tolerance=0`（连通分量 ≤ `changed_components_per_target_max`×目标数） |
| V13 | 此前已确认轮次的改动被延续 | critical | conflict | `inherited_region_min_ratio=0.90` |
| V14 | output_contract 字段完整 | critical | missing_element | `coverage_min=1.0` |
| V15 | 对照与修改记录指向同一底图 sha256 | standard | missing_element | `comparison_required=true` |
| V16 | status 与实际证据一致 | critical | unsupported_claim | `status_evidence_alignment=true` |

每条发现都带 **`{field, offending_value, limit}`**，第二位复核者可按同一依据复现。

## 严重度矩阵（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`：

| finding_type | critical | standard |
|---|---|---|
| `conflict` | **S1 致命**（8） | **S2 重大**（4） |
| `missing_element` | **S1 致命** | **S2 重大** |
| `unsupported_claim` | **S2 重大** | **S3 一般**（2） |
| `inconsistency` | **S2 重大** | **S3 一般** |
| `advisory` | **S4 建议**（1） | **S4 建议** |

## 判定与状态（两件事，不可混）

**A. `edit_verdict`（本次编辑自身有多闭环）**：`clean` / `review`。`review` 是**复查提示**，
不是拒答。有 S1/S2、有未落实项、有不可复核区域 → `review`。

**B. `status`（契约状态，四值）**

| 条件 | status |
|---|---|
| `case.json` 缺失/不可解析 | `input_error` |
| 有可复核像素指标，目标已改好，无 S1/S2，且契约必填字段齐全 | `answered` |
| 有像素指标，但目标未检出声明改动 | `not_applied`（诚实输出，不是拒答） |
| 其余（缺字段、栅格不可读、区域不可复核、存在 S1/S2） | `partial` |

`not_applied` 表示「本轮声明的修改没能在产物中被检出」；仍保留已产出的对照、记录与证据，
**绝不伪造成功**。

## 公开常量总表（唯一来源：`resources/edit-policy.json`）

| 常量 | 值 |
|---|---|
| `channel_abs_tolerance` | 8（0–255 通道差；抗锯齿/压缩抗噪） |
| `changed_frac_min` | 0.005 |
| `protect_identity_min_ratio` | 0.99 |
| `untouched_identity_min_ratio` | 0.995 |
| `bbox_growth_max_frac` | 0.02 |
| `object_count_tolerance` | 0 |
| `dimension_mismatch_tolerance_px` | 0 |
| `version_ledger_min_entries` | 1 |
| `compare_gap_px` | 6 |
| `changed_components_per_target_max` | 2 |
| `inherited_region_min_ratio` | 0.90 |
| `region_coord_min` / `region_coord_max` | 0.0 / 1.0 |
| `consistency_check_count` | 16（V01–V16） |
| `active_edit_kinds` | 5（colour, material, shape, asset_replace, text_scope_out） |
| `active_region_kinds` | 3（rect, polygon, object_id） |
| `active_object_classes` | 3（target, protect, context） |
| `active_statuses` | 4（answered, partial, not_applied, input_error） |
| `active_verdicts` | 2（clean, review） |
| `active_finding_types` | 5（conflict, missing_element, unsupported_claim, inconsistency, advisory） |
| `active_severity_levels` | 4（S1 8 / S2 4 / S3 2 / S4 1） |
| `active_rules` | 18（A01–A18） |
| `budget_max_model_requests_per_case` / `budget_max_case_seconds` / `budget_max_response_tokens` | 64 / 900 / 16384 |
| `ab_max_total` | 100（target_edit 30 / protection 30 / continuity 25 / delivery 15） |
| 包体限制 | ≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256`、无二进制 |
| 资源守卫 | 约 3× 随包示例；`max_total_seconds=60`、`max_single_seconds=10`、`max_child_rss_mib=512` |

## 输出契约（`result.json`）

`edit_guard finalize` 读取案例自己的 `output_contract`（字段名/类型/是否必填），把本包
已知产物适配上去，**对齐案例而非本包默认值**：

```json
{
  "case_id": "CASE-001",
  "status": "answered",
  "result": {
    "figure": "figure.png",
    "comparison": "before_after.png",
    "changes": "changes.md",
    "edit_summary": {"round": 2, "base_version": "v2", "base_sha256": "...", "edits": [], "targets": [], "protects": []},
    "pixel_metrics": {"changed": {}, "targets": [], "protects": [], "untouched": {}, "inherits": []},
    "findings": [{"check_id": "V07", "field": "...", "offending_value": 0.61, "limit": 0.99, "severity": "S1"}],
    "contract_conformance": {"required": [], "present": [], "missing": []}
  },
  "changes": "changes.md",
  "contract_conformance": {"form": "case:dict", "required": [], "present": [], "missing": []},
  "version_ledger": {"entries": [{"version_id": "v2", "sha256": "...", "backup": "...", "role": "candidate"}]},
  "rollback": {"entries": []},
  "uncertainties": [{"id": "U-versions", "reason_zh": "...", "basis": {"field": "...", "offending_value": "...", "limit": "..."}}],
  "edit_verdict": "clean",
  "notes": "..."
}
```

- `case_id` 必填；`output_contract` 的每个必填字段都必须出现，缺失列进
  `contract_conformance.missing` 并把 `status` 降为 `partial`（**绝不为填字段而编造**）。
- 路径类字段默认映射：`figure*`→`figure.png`、`compar*`/`before*`→`before_after.png`、
  `change*`/`record*`/`log*`→`changes.md`；案例给了 `value` 就按 `value`。
- 契约缺失时回退到本包默认三字段（`form: "default"`）。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| `case.json` 缺失/不可解析 | `input_error`，仍产出契约形态的诚实空记录 |
| `versions.json` 缺失 | 记 `U-versions`，回退「最大栅格」并写明 `base_selection_rule` |
| 声明的底图版本不存在 | `declared-unknown` + `U-base`；不假造底图 |
| 底图 sha256 与声明不一致 | V02 conflict；`fidelity=mismatch`，仍继续比对并写明 |
| 产物与底图尺寸不一致 | V04 S1；对照图仍写出（两侧并排），不做像素指标断言 |
| 栅格不可读/不支持的 PNG 变体 | `pixel_metrics.unsupported`，`status=partial`，**不猜像素** |
| 目标区域不可像素复核 | V05 + 该目标 `verifiable=false`，计入 `uncertainties` |
| 保护范围内出现改动 | V07 S1，`edit_verdict=review`，`status∈{partial, not_applied}` |
| 目标区域未检出改动 | V09 + `status=not_applied`（诚实输出） |
| 允许范围外出现改动 | V08/V11 S1（越界） |
| 选错底图 / 丢失已确认改动 | V13 S1（继承区域相对原图不再改动） |
| 回滚请求不存在的版本 | `ok=false`，**不改动目标文件**，写 `basis` 原因 |
| 案例要求本包不产出的字段 | 列进 `missing`，`status=partial`，不伪造 |
| 重复运行 | 同一输入产出逐字节一致的结果（A14） |

## 限制与自查（Limits and self-check）

- **脚本是顾问层**：所有入口恒 exit 0；没有 `--strict` 闸门、没有任何能拒绝合法输入的阈值。
- **像素语义的复核边界**：本包只比对「底图 vs 产物」的像素与几何，不做目标检测/OCR；目标与
  保护区域必须由 Agent 从 `task.md` 归一化为坐标（`edit-spec.json`）。归一化不精确会把
  「保护范围」判得过宽或过窄——这会体现在 findings 里，而不是被隐藏。
- **PNG 子集**：解码支持 8-bit 非隔行、颜色类型 0/2/3/4/6、滤波 0–4；16-bit、隔行、APNG
  等会记 `unsupported_raster`（诚实弃权），不猜像素。
- **抗锯齿/压缩**：判定用公开容差 `channel_abs_tolerance=8`，不要求逐字节相同（A18）。
- **素材替换** `edit_render.py` 按目标区域拷贝声明的替换素材（如 `reference.png`）像素，不做语义判断。
- **确定性渲染范围** `edit_render.py` 支持颜色替换（`to_rgb`/`to`）与素材替换（`asset_replace` + `replace_asset`）；
  自由材质/形状仍可把 `prompt.md` 交给外部图像模型，产物再由 `edit_verify` 实测。
- **成组文字与语言版本排版（G04）** 明确不处理。
- **不捏造**：未落实的改动写「未检出/未保留」，绝不写成已改好；不凭空恢复原图中不存在的
  实验细节。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **版本保护三元组 + 只追加台账**：每个版本带 `version_id` / `sha256` / 字节备份；`commit`
   只追加，`rollback` 必须写原因且不改写历史；回滚请求不存在的版本会诚实失败而不动文件。
2. **把「选错底图」变成可机检事实**：`inherits` 区域同时算「相对底图未变比」与「相对
   round-0 原图仍改动比」，只有后者 ≥ `inherited_region_min_ratio` 才算延续——这正是
   「连续修改几轮后选错底图、把已确认修改弄丢」的直接判据（V13）。
3. **局部性可度量**：用**允许区域栅格**（目标∪保护）之外的改动像素数计算
   `untouched.identity_ratio`，并统计改动**连通分量**数（V12），把「整图重绘」与
   「只改一处」区分开。
4. **像素级实测替代口头保证**：改动像素数、包围盒、各区域占比、各向量的 attributed basis
   全部由字节计算并写进 `changes.md` 与 `result.json`。
5. **契约适配而非硬编码**：读案例自己的 `output_contract`，映射字段/类型，缺失即降级
   `partial`；例子里的三字段只是默认回退。
6. **诚实弃权分级**：`answered / partial / not_applied / input_error` 四态分离，
   「没改好」和「没证据」都成为**被计分的输出**，不是猜测。

## Resources

- `resources/edit-policy.json` — **单一常量源**（`single_source_of_constants: true`）：
  16 条检查、严重度矩阵、S1–S4 权重、5 类 edit_kind、3 类 region、4 状态、2 判定、
  全部阈值、预算、包体限制、资源守卫、A/B 权重、18 条规则（A01–A18）。
- `resources/edit-protocol.md` — 判据协议：七步流程、区域归一化、三态结论、误判对照表、自查清单。
- `resources/version-ledger-rules.md` — 版本台账与回滚规则（只追加、sha256、继承判定）。
- `resources/image-model-prompt-library.md` — 图像模型局部修改指令模板与反例。
- `resources/failure-policy.md` — 失败与弃权处置表。
- `scripts/pngkit.py` — 纯标准库 PNG 编解码 + 几何 + 差异 + 三联对照合成。
- `scripts/edit_guard.py` — `inventory / plan / commit / rollback / finalize / check`。
- `scripts/edit_render.py` — 确定性局部渲染器：按 `plan.json` 写 `figure.png`，只动声明目标区域。
- `scripts/edit_verify.py` — 像素实测、对照图、`changes.md`、`diff.json`。
- `scripts/result_check.py` — 结果回读（契约、状态对齐、台账哈希、产物存在）。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `scripts/self_test.py` — 全量行为自检（deterministic）。
- `scripts/resource_guard.py` — 约 3× 随包示例的资源守卫。
- `scripts/ab_harness.py` — 同输入 A/B 示意对比（按公开权重，示意值）。
- `examples/` — 作者自编合成示例（EX01 单轮 / EX02 两轮+回滚），含**标明为示意**的输出。
  **不是组织方固定案例，也不是官方答案。**
- `tests/` — 包入口套件、形状矩阵、包审计与 MANIFEST 校验、题面行缺口矩阵、fixtures。
- `README.md`、`SUBMISSION.md`、`VALIDATION.md`、`METHOD.md`、`OUTPUT_CONTRACT.md`、
  `GITHUB_URL.txt`、`MANIFEST.txt`。
