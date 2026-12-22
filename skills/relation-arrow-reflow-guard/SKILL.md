---
name: relation-arrow-reflow-guard
description: >-
  Guide an AI agent to correct arrowheads/edge directions and re-flow the layout
  of a scientific relationship diagram (flowchart, framework or mechanism scheme):
  read the declared node/relation checklist, audit the observed arrow endpoints
  and directions against it, produce an executable image-model instruction with
  a deterministic layered layout plan, honestly abstain when an arrow direction
  cannot be determined from the material, measure the produced figure bytes
  (orientation, ink coverage, change), audit the output read-back, keep every
  node/label/relation intact, and emit the case's exact output_contract
  result.json + changes.md. Use for 科研绘图、关系图、流程图、机制图、箭头方向校正、
  连线连错对象、箭头画反、横版改竖版、版面重排、节点标签遮挡、保留科学关系,
  relationship diagram arrow correction, edge direction fix, layout reflow,
  portrait/landscape re-layout, scientific mechanism figure, preserve all nodes
  and relations.
---

# 关系图的箭头校正与版面重排（G02）

把「改关系图」变成**可复核的交付**：先按 `relations.json`（唯一事实来源）建立唯一事实清单，逐条审计
原图上的端点与箭头方向，生成图像模型可执行的修正与重排指令（含确定性分层版面规划），
让 AI 调用生图模型产出真实图稿，再用**成品读回**（多模态 Agent 的逐条观察）与**像素实测**
（尺寸、朝向、空白覆盖率、与原图差异）核对结果，最后按案例自己的 `output_contract`
写出 `result.json` 与 `changes.md`。方向无法判定时**诚实弃权**，绝不猜测。

决定本题分数的四件事，本 Skill 正好回答：

1. **连线和箭头方向是否正确** → 8 类方向判定（`ok/reversed/arrowhead_mismatch/
   endpoint_wrong/missing_edge/extra_edge/direction_unknown/observation_missing`），
   修正指令逐条给出 `from → to` 与箭头位置（V05/V14）。
2. **节点、标签和连线是否清楚** → 确定性分层布局 + 框尺寸按标签长度估算 + 重叠迭代
   缩小；规划与成品读回都核对重叠（V08/V16）。
3. **内容是否完整、版面是否符合要求** → 节点/标签读回覆盖 `node_coverage_min=1.0`、
   `label_coverage_min=1.0`；目标朝向实测满足 `min_orientation_aspect=1.05`（V12/V13）。
4. **修改后的图稿是否可直接使用** → 成品图必须真实存在、可解码、非空白、相对原图确有
   变化，契约字段齐全（V10/V11/V17）。

支持的变化范围：**错误连线位置（endpoint_wrong）**、**箭头方向类型（reversed /
arrowhead_mismatch）**、**缺失或多余连线（missing_edge / extra_edge）**、**横版/竖版
（landscape / portrait）目标版面重排**；具体随案例变化，全部由输入材料声明。

## 用途与适用对象

正式参赛**不需要**提前制作测试案例结果文件：平台会把本 Skill 挂到 `/skills/weekly-skill`，
由 AI 读它并在固定案例上调用图像模型产出结果。包内 `examples/` 的样例是作者自编的
**synthetic 合成示例**，**不是组织方案例**，也不是官方答案。

**触发（load this Skill when）**：题面给出已有关系图图片（`original.png`）、
`relations.json`（节点与关系清单、正确箭头方向及含义）、`capability_scope.json`
（允许修改的范围与目标版面要求）与 `task.md`，要求修正错误连线/箭头方向并可能重排
版面（如横版改竖版），且必须保留全部节点、标签与科学关系。

**Does:** 清点输入并计算 sha256；把 `relations.json` 规范化为唯一事实清单；审计原图
逐条观察（`observed.json`）；分类每个关系的当前状态并生成修正指令与 `prompt.md`；
用确定性分层算法生成目标朝向的版面规划；指示图像模型产出真实 `figure.png`；
要求 observing Agent 对成品填写 `readback.json`；实测像素与读回；产出 `changes.md`、
契约化 `result.json`；把「弃权 / 未验证 / 缺字段」如实写入结果，绝不伪造成功。

**明确不处理（does not）：** **不负责发现**生物机制或判断新的科学结论（正确关系完全
由输入直接给出）；**不得删除**、合并或改名任何节点、标签或关系来腾出空间；不做 OCR/
目标检测（观察由多模态 Agent 读图填写，脚本只审计记录与真实像素几何）；不处理非关系图
（柱状图/热图/显微图）的局部改色；不渲染位图（图稿由图像模型产出）；不声称任何官方分数。

## 评分维度对齐（与题面四个计分口径一一对应）

| 题面计分口径 | 本包对应的可实测证据 |
|---|---|
| **连线和箭头方向是否正确**（关联关系、方向、连接端点与输入一致） | `plan.observations[].outcome` + `corrections[]`（V05）；成品 `readback.edges[].outcome == ok` 且 `edge_direction_match_ratio ≥ edge_direction_match_min`（V14）；多余连线 `extra_edge_count ≤ extra_edge_max`（V15） |
| **节点、标签和连线是否清楚**（重排后清楚可读、无杂乱交错或遮挡） | 布局规划 `overlap_count ≤ overlap_max`（V08）；成品读回 `overlap_pairs + label_clipped ≤ overlap_max`（V16）；像素非空白覆盖率在 `[ink_coverage_min, ink_coverage_max]`（V10） |
| **内容是否完整、版面是否符合要求**（节点/标签/关系完整保留，满足目标版面） | 读回 `node_coverage ≥ node_coverage_min` 且 `label_coverage ≥ label_coverage_min`（V13）；实测高/宽比或宽/高比 `≥ min_orientation_aspect`（V12）；契约字段完整（V17） |
| **修改后的图稿是否可直接使用**（实际输出图稿可用） | `relation_guard render` 直接把 `figure.png` 落盘（不依赖外部生图模型）；`figure.png` 存在、PNG 可解码、非空白（V10）；相对原图确有变化（尺寸变化或 `changed_frac ≥ changed_frac_min`，V11）；`result.json` 指向真实产物且 status 与证据一致（V17/V18） |

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`、`/input/task.md`（`task_file` 所指文件） |
| 输入材料 | 原图（`original.png`）、`relations.json`（节点/关系/箭头方向/含义）、`capability_scope.json`（允许修改范围 + 目标版面）、必要时 `figure-spec.json`；**只读真实文件**，一切以实际文件为唯一事实依据 |
| 观察记录（Agent 填） | `/app/work/observed.json`：对**原图**逐条关系的观察，格式见下 |
| Work artefacts | `/app/work/`（`inventory.json`、`plan.json`、`prompt.md`、`render_report.json`、`verification.json`、`readback.json`） |
| 成品读回（Agent 填） | `/app/work/readback.json`：对**成品图**逐条关系的观察 |
| 最终产物 | `/app/output/figure.png`（`relation_guard render` 确定性底版，可再由图像模型润色）、`/app/output/changes.md`、`/app/output/result.json` |
| Mounted Skill | `/skills/weekly-skill/`（提交入口 `/app/submission/SKILL.md`） |
| 提交包形态 | 纯文本，≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256` |
| 依赖 | Python 3.9+ 标准库即可（纯标准库 PNG 编解码，无 NumPy/SciPy/PIL） |
| Determinism | 同一输入重复运行，`plan.json` / `verification.json` / `changes.md` / `result.json` 逐字节一致 |
| 运行资源 | 以运行环境中的 `environment/resources.yaml` 为准（参考预算 64 次模型请求、900 秒、单次响应含推理 16384 tokens） |

## 工作流（7 步，命令按顺序；未另注明的调用都可在任意 cwd 运行）

```bash
mkdir -p /app/work /app/output

# 1) 清点输入（哈希 / 规范化 relations / 读案例契约）
python3 /skills/weekly-skill/scripts/relation_guard.py inventory \
  --input-dir /input --case /input/case.json --out /app/work/inventory.json

# 2) 写 /app/work/observed.json（对原图的逐条观察），再生成诊断 + 版面规划 + prompt.md
python3 /skills/weekly-skill/scripts/relation_guard.py plan \
  --input-dir /input --case /input/case.json \
  --observed /app/work/observed.json --work /app/work \
  --out /app/work/plan.json --prompt-out /app/work/prompt.md

# 3) 先把图稿落盘：确定性底版（全部节点/标签 + 全部声明关系 + 箭头）
#    弃权的关系只画连线不画箭头（不猜方向）；多余连线按修正移除
python3 /skills/weekly-skill/scripts/relation_guard.py render \
  --plan /app/work/plan.json --out /app/output/figure.png --work /app/work

# 3b) 推荐：把 /app/output/figure.png 当结构底图交给图像模型做排版润色
#     （字体/配色/线条样式），只允许润色：不得移动节点、增删关系、改箭头方向；
#     改用 /app/work/prompt.md 的指令；润色后写回 /app/output/figure.png。
#     若图像模型不可用，第 3 步的底版就是交付的 /app/output/figure.png。

# 4) 对 /app/output/figure.png 写 /app/work/readback.json（逐条读回成品）
#    5) 实测成品像素并审计读回，写出 changes.md + verification.json
python3 /skills/weekly-skill/scripts/reflow_verify.py \
  --case /input/case.json --original /input/original.png \
  --figure /app/output/figure.png --plan /app/work/plan.json \
  --readback /app/work/readback.json \
  --changes /app/output/changes.md --output-dir /app/output \
  --out /app/work/verification.json

# 6) 按案例自己的 output_contract 组装 result.json
python3 /skills/weekly-skill/scripts/relation_guard.py finalize \
  --case /input/case.json --work /app/work --output-dir /app/output

# 7) 回读 result.json（契约字段 / 产物存在 / 状态与证据一致）
python3 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work \
  --out /app/work/readback.json --json
```

**所有脚本恒 exit 0**（只有 advisory 层，没有 `strict`、没有任何能拒绝合法输入的阈值）。
`FAIL`/`review` 是诊断与复查提示，不是拒答：文件不可读、契约字段无法映射、栅格不支持
→ 诚实记 `partial` / `input_error` 并保留证据；缺失证据只让对应行失败。

自检安装：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。

## `observed.json`（对原图的逐条观察）

由多模态 Agent 目视原图填写；每条声明关系写一条（缺失的连线用 `present:false`）：

```json
{
  "case_id": "CASE-001",
  "basis": "Agent 目视 /input/original.png 逐条记录端点与箭头",
  "observations": [
    {"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N3", "arrowhead_at": "to", "basis": "箭头在 N3 端"},
    {"edge_id": "E2", "drawn_from": "N2", "drawn_to": "N3", "arrowhead_at": "from", "basis": "箭头指向 N2"},
    {"edge_id": "E3", "drawn_from": "N3", "drawn_to": "N5", "arrowhead_at": "to", "basis": "连到错误的 N5"},
    {"edge_id": "E4", "drawn_from": "N4", "drawn_to": "N5", "arrowhead_at": "unknown", "basis": "箭头被标签遮挡，无法判定"},
    {"edge_id": "E5", "present": false, "basis": "原图中未找到该连线"},
    {"edge_id": "X1", "drawn_from": "N1", "drawn_to": "N2", "arrowhead_at": "to", "basis": "未声明的多余连线"}
  ]
}
```

- `arrowhead_at ∈ {to, from, both, none, unknown}`；`to` 表示箭头在 `drawn_to` 端，
  `from` 表示箭头在 `drawn_from` 端。**方向无法判定时写 `unknown` 并给 `basis`**：
  脚本记为 `direction_unknown` 并弃权（不生成猜测性修正，提示词要求保留原方向）。
- 可以省略 `edge_id` 只给 `drawn_from/drawn_to`（按无向端点对匹配）；若同一端点对有多条
  声明关系则记为歧义 → `direction_unknown` 弃权，不猜。
- 完全没有写某条声明关系的观察记录 → `observation_missing`（证据缺口，V04 失败）。

## `readback.json`（对成品图的逐条读回）

```json
{
  "case_id": "CASE-001",
  "basis": "Agent 目视 /app/output/figure.png 逐条读回",
  "nodes_present": ["N1", "N2", "N3", "N4", "N5"],
  "labels_present": ["TFEE", "受体", "通路A", "通路B", "结局"],
  "edges": [{"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N3",
             "arrowhead_at": "to", "basis": "箭头在 N3 端"}],
  "overlap_pairs": [],
  "label_clipped": []
}
```

缺少 `readback.json` 时不会伪造通过：V13/V14 判失败、`U-readback` 不确定项、
`status=partial`。

## 方向判定与 8 类 outcome（`plan.observations[].outcome`）

| outcome | 含义 | 脚本动作 |
|---|---|---|
| `ok` | 端点/方向/箭头类型与输入一致 | 保留 |
| `reversed` | 同端点对但方向相反 | 修正指令：翻转箭头 |
| `arrowhead_mismatch` | 声明双向/无箭头，画成单向或反之 | 修正指令：按声明设置箭头 |
| `endpoint_wrong` | 连线连到错误端点 | 修正指令：重连到声明端点 |
| `missing_edge` | `present:false`，原图缺该声明连线 | 修正指令：补画声明关系 |
| `extra_edge` | 观察中有未声明连线 | 修正指令：移除该连线 |
| `direction_unknown` | 图中箭头方向无法判定 | **弃权**：不生成修正，保留原方向，不猜测 |
| `observation_missing` | Agent 未提供该关系的观察记录 | 证据缺口：不生成修正，V04 失败 |

**渲染层（`relation_guard render`）**把上表逐条落到 `figure.png`：`ok` 保持观察到的方向；
`reversed / arrowhead_mismatch / endpoint_wrong / missing_edge` 按修正重画；`extra_edge`
**不画**；`direction_unknown / observation_missing` **只画连线、不画箭头**（不猜方向）；
全部声明节点与标签都会画出（不得删除）。画布 600×900（竖版）/ 900×600（横版），跨层
关系走侧边折线以免穿框；`render_report.json` 逐条记录画成了什么，它**不是读回**。

## 18 条确定性一致性检查（全部公开，见 `resources/relation-policy.json`）

| ID | 名称 | criticality | finding_type | 限值（常量） |
|---|---|---|---|---|
| V01 | case.json 可解析且含 case_id | critical | missing_element | `case_id_required=true` |
| V02 | 输入材料清单与 sha256 可核对 | standard | missing_element | `input_hash_required=true` |
| V03 | relations.json 可规范化为节点与关系清单且非空 | critical | missing_element | `relations_required=true` |
| V04 | 每个声明关系都有观察记录（无遗漏证据） | critical | missing_element | `edge_observation_coverage_min=1.0` |
| V05 | 每条需修正的连线都在提示词中生成明确修正指令 | critical | missing_element | `prompt_coverage_min=1.0` |
| V06 | 方向不可判定时诚实弃权而非猜测 | critical | unsupported_claim | `abstain_required=true` |
| V07 | 观察到的多余连线被标出并安排移除 | standard | inconsistency | `extra_edge_handling_required=true` |
| V08 | 版面规划节点框与标签框无重叠 | standard | inconsistency | `overlap_max=0` |
| V09 | 版面规划采用目标朝向与阅读顺序 | standard | inconsistency | `orientation_required=true` |
| V10 | 图稿存在且为可读栅格、非空白 | critical | missing_element | `ink_coverage_min=0.002` |
| V11 | 图稿相对原图确有变化（尺寸或像素） | standard | unsupported_claim | `changed_frac_min=0.002` |
| V12 | 成品朝向符合目标版面要求 | critical | conflict | `min_orientation_aspect=1.05` |
| V13 | 成品节点与标签完整保留 | critical | missing_element | `node_coverage_min=1.0` |
| V14 | 成品连线方向与输入语义一致 | critical | conflict | `edge_direction_match_min=1.0` |
| V15 | 成品无多余或捏造连线 | critical | conflict | `extra_edge_max=0` |
| V16 | 成品读回无节点/标签重叠遮挡 | standard | inconsistency | `overlap_max=0` |
| V17 | output_contract 字段完整且指向真实产物 | critical | missing_element | `coverage_min=1.0` |
| V18 | status 与实际证据一致，不把未验证写成已验证 | critical | unsupported_claim | `status_evidence_alignment=true` |

每条失败发现都带 **`{field, offending_value, limit, severity}`**，第二位复核者可复现。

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

**A. `verdict`**：`clean`（无 S1/S2 且有成品读回）/ `review`（复查提示，不是拒答）。

**B. `status`（契约状态，三值）**

| 条件 | status |
|---|---|
| `case.json` 缺失/不可解析，或关键输入/图稿不可读 | `input_error` |
| 成品可读非空白、相对原图有变化、朝向达标、读回节点/标签/方向/无多余连线/无重叠全部达标、契约字段齐全 | `answered` |
| 其余（方向弃权、证据缺口、读回缺失、不达标项、缺契约字段） | `partial`（诚实输出，不是拒答） |

`partial` 表示「产物已产出但仍有权衡/未验证项」；仍保留 `figure.png`、`changes.md`、
`verification.json` 与逐条发现，**绝不伪造成功**。

## 确定性版面规划（`scripts/layout_engine.py`）

- `directed` 关系作为先后约束：Kahn 拓扑 + 最长路径分层（id 字典序确定性出队）。
- 有向环：环节点放入额外一层并标 `cycle_detected=true`（不丢弃、不静默）。
- 层内顺序：前驱层槽位的均值（barycenter），再按节点 id 排序。
- 节点框宽度由标签估算：CJK 字符 `layout_char_w_cjk=0.017`，ASCII `layout_char_w_ascii=0.0095`，
  `layout_node_min_w=0.16`、`layout_node_max_w=0.36`、`layout_label_pad_w=0.035`，
  高度 `layout_node_min_h=0.075`。
- 朝向：`portrait` → `top_to_bottom`；`landscape` → `left_to_right`。
- 重叠：每轮按 0.9 缩小（`layout_max_passes=6`、`layout_min_box_scale=0.55`）；
  若仍有重叠则把框夹到槽格的 `layout_node_fill_max=0.86`，保证 `overlap_count=0`。
- 全部坐标是归一化 `[x0, y0, x1, y1] ∈ [0,1]`，左上原点，确定性可复跑。

## 公开常量总表（唯一来源：`resources/relation-policy.json`）

| 常量 | 值 |
|---|---|
| `channel_abs_tolerance` | 8（0–255 通道差；抗锯齿/压缩抗噪） |
| `changed_frac_min` | 0.002 |
| `ink_threshold` | 245 |
| `ink_coverage_min` | 0.002 |
| `ink_coverage_max` | 0.95 |
| `min_orientation_aspect` | 1.05 |
| `orientation_tolerance_px` | 0 |
| `node_coverage_min` | 1.0 |
| `label_coverage_min` | 1.0 |
| `edge_direction_match_min` | 1.0 |
| `endpoint_match_min` | 1.0 |
| `prompt_coverage_min` | 1.0 |
| `edge_observation_coverage_min` | 1.0 |
| `coverage_min` | 1.0 |
| `extra_edge_max` | 0 |
| `overlap_max` | 0 |
| `layout_margin` | 0.06 |
| `layout_node_min_w` | 0.16 |
| `layout_node_min_h` | 0.075 |
| `layout_node_max_w` | 0.36 |
| `layout_char_w_cjk` | 0.017 |
| `layout_char_w_ascii` | 0.0095 |
| `layout_label_pad_w` | 0.035 |
| `layout_node_fill_max` | 0.86 |
| `layout_max_passes` | 6 |
| `layout_min_box_scale` | 0.55 |
| `layout_overlap_tolerance_frac` | 0.0 |
| `region_coord_min` / `region_coord_max` | 0.0 / 1.0 |
| `compare_gap_px` | 6 |
| `render_canvas_portrait_w` / `render_canvas_portrait_h` | 600 / 900 |
| `render_canvas_landscape_w` / `render_canvas_landscape_h` | 900 / 600 |
| `render_line_thickness` / `render_arrowhead_size` / `render_box_outline` | 3 / 14 / 2 |
| `render_gutter_frac` / `render_gutter_lane` | 0.035 / 0.022 |
| `render_font_scale` | 3（纯标准库 5×7 ASCII 字模的像素倍率） |
| `consistency_check_count` | 18（V01–V18） |
| `active_edge_directions` | 3（directed, both, none） |
| `active_arrowhead_positions` | 5（to, from, both, none, unknown） |
| `active_direction_outcomes` | 8 |
| `active_orientations` / `active_layout_axes` | 2 / 2 |
| `active_statuses` / `active_verdicts` | 3 / 2 |
| `active_finding_types` / `active_severity_levels` | 5 / 4 |
| `active_rules` | 18（A01–A18） |
| `budget_max_model_requests_per_case` / `budget_max_case_seconds` / `budget_max_response_tokens` | 64 / 900 / 16384 |
| `ab_max_total` | 100（arrow_direction 30 / clarity_layout 25 / content_completeness 30 / delivery 15） |
| 包体限制 | ≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256`、无二进制 |
| 资源守卫 | 约 3× 随包示例；`max_total_seconds=60`、`max_single_seconds=10`、`max_child_rss_mib=512` |

## 输出契约（`result.json`）

`relation_guard finalize` 读取案例自己的 `output_contract`（字段名/类型/是否必填），
把本包产物适配上去，**对齐案例而非本包默认值**：

```json
{
  "case_id": "CASE-001",
  "status": "answered",
  "result": {"figure": "figure.png", "changes": "changes.md"},
  "figure": "figure.png",
  "changes": "changes.md",
  "contract_conformance": {"form": "case:dict", "required": ["figure", "changes"],
                           "present": ["figure", "changes"], "missing": []},
  "orientation": "portrait",
  "corrections": [{"edge_id": "E2", "outcome": "reversed", "from": "N2", "to": "N3",
                   "arrowhead_at": "to", "meaning": "激活", "remove": false}],
  "abstentions": [{"edge_id": "E4", "outcome": "direction_unknown", "abstain": true,
                   "reason": "箭头被标签遮挡，无法判定", "preserve": "keep the original direction"}],
  "measurements": {"original": {}, "figure": {}, "diff": {}, "readback": {}, "layout": {}, "contract": {}},
  "findings": [{"check_id": "V14", "field": "readback.edge_direction_match_ratio",
                "offending_value": 0.833333, "limit": "edge_direction_match_min=1.0", "severity": "S1"}],
  "uncertainties": [{"id": "U-readback", "reason_zh": "...", "basis": {"field": "...", "offending_value": "...", "limit": "..."}}],
  "verdict": "review",
  "notes": "..."
}
```

- `case_id` 必填；`output_contract` 的每个必填字段都必须出现，缺失列进
  `contract_conformance.missing` 并把 `status` 降为 `partial`（**绝不为填字段而编造**）。
- 路径类字段默认映射：`figure*`/`image*`→`figure.png`、`change*`/`record*`/`log*`/`notes*`→`changes.md`；
  案例给了 `value` 就按 `value`。
- 契约缺失时回退到本包默认两字段（`form: "default"`）。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| `case.json` 缺失/不可解析 | `input_error`，仍写出契约形态的诚实记录与 `changes.md` |
| `relations.json` 缺失/无法规范化 | V03 S1；`partial`；不编造关系 |
| 某关系没有观察记录 | `observation_missing`（V04 S1）；不生成猜测修正 |
| 箭头方向无法判定 | `direction_unknown` + `abstentions`（V06 通过）；不生成修正；成品读回 unknown → V14 S1、`partial` |
| 同一对端点有多条声明关系 | 记 `conflicts`，按 edge_id 分别处理，不合并；无 id 观察记为歧义弃权 |
| 原图有未声明连线 | `extra_edge` → 修正指令移除（V07）；成品读回仍有 → V15 S1 |
| 成品图缺失/不可读/空白 | V10 S1；`partial`；`changes.md` 明确写「未测得」。先跑 `relation_guard render` 落盘确定性底版，再接图像模型润色 |
| 图像模型不可用 / 超预算 | 第 3 步的 `render` 底版就是交付图稿：节点框、标签、全部声明关系与箭头已按 `plan.json` 画出 |
| 方向不可判定的关系 | 底版只画连线、**不画箭头**（不猜方向）；`render_report.abstained[]` + `result.json.abstentions[]` 双记录 |
| 标签是 CJK 且环境既无 PIL 也无系统字体 | 纯标准库路径只画 ASCII 字模（5×7）；`render_report.text.missing_glyphs` 如实列出未渲染的字符，提示词要求图像模型补排版 |
| 成品朝向不符 | V12 S1 |
| `readback.json` 缺失 | V13/V14 S1、`U-readback`；`partial` |
| 节点/标签被删 | V13 S1，`partial` |
| 成品读回有重叠/裁切 | V16 S2，`partial` |
| 契约要求本包不产出的字段 | 列进 `missing`，`partial`，不伪造 |
| 重复运行 | 同一输入产出逐字节一致的结果（A14） |

## 限制与自查（Limits and self-check）

- **脚本是顾问层**：所有入口恒 exit 0；没有 `strict` 闸门、没有任何能拒绝合法输入的阈值。
- **不做视觉语义识别**：本包不做 OCR/目标检测；`observed.json` 与 `readback.json` 必须由
  多模态 Agent 读图填写（带 `basis`）。脚本只确定性审计这些记录与真实像素几何；记录缺失
  时如实写「未验证」，不把未验证当通过。
- **PNG 子集**：解码支持 8-bit 非隔行、颜色类型 0/2/3/4/6、滤波 0–4；16-bit、隔行、APNG 等
  记 `unsupported_or_unreadable`（诚实弃权，不猜像素）。
- **抗锯齿/压缩**：像素差异判定使用公开容差 `channel_abs_tolerance=8`（A18）。
- **不负责发现**生物机制或判断新科学结论；正确关系完全由输入直接给出。
- **不得删除**节点/标签/关系来腾出空间；读回覆盖检查 V13 会暴露任何删除。
- **不捏造**：未落实/未验证的项写「未检出/未验证」，绝不写成已改好；不编造官方分数。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **方向语义分类器 + 诚实弃权**：8 类 outcome 把「画反 / 连错端点 / 箭头类型错 / 缺线 /
   多余线 / 方向不可判定 / 未观察」分开；`unknown` 只记弃权与原因，不生成猜测性修正。
2. **确定性分层版面规划**：最长路径分层 + 前驱重心排序 + 标签宽度估算 + 重叠迭代缩小，
   同一输入逐字节可复现，先规划后出图。
3. **读回 + 像素双证据**：成品 `readback.json` 逐条核对关系方向与节点/标签覆盖，同时从
   真实 PNG 字节实测尺寸、朝向、空白覆盖率、与原图差异；两者缺一即 `partial`。
4. **每条发现都带 attributed basis** `{field, offending_value, limit, severity}`，严重度由
   公开矩阵推导，复核者可复现。
5. **契约适配而非硬编码**：读案例自己的 `output_contract` 映射字段，缺失即降级 `partial`。
6. **图稿由本包确定性落盘**：`relation_guard render` 用纯标准库 PNG 把 `plan.json` 画成
   `figure.png`（600×900 竖版 / 900×600 横版），全部声明节点、标签与关系都在图中；
   弃权关系只画连线不画箭头；跨层关系走侧边折线以免穿框；图像模型只需在此基础上润色。
7. **纯标准库离线可跑**：PNG 编解码/布局/渲染/验证全部标准库，确定性自检 + <1 s precheck +
   ~3× 示例资源守卫 + 同输入示意 A/B。

## Resources

- `resources/relation-policy.json` — **单一常量源**（`single_source_of_constants: true`）：
  18 条检查、严重度矩阵、S1–S4 权重、方向/箭头/朝向/结果枚举、全部阈值、预算、包体限制、
  资源守卫、A/B 权重、18 条规则（A01–A18）。
- `resources/relation-protocol.md` — 判据协议：七步流程、方向分类、三态结论、误判对照表、自查清单。
- `resources/arrow-observation-rules.md` — 原图观察与成品读回的填写规则（`arrowhead_at` 语义、歧义、弃权）。
- `resources/layout-reflow-rules.md` — 分层版面重排规则与「不得删除」边界。
- `resources/image-model-prompt-library.md` — 图像模型箭头修正/竖排重排指令模板与反例。
- `resources/failure-policy.md` — 失败与弃权处置表。
- `scripts/pngkit.py` — 纯标准库 PNG 编解码 + 像素差异/空白覆盖率/几何。
- `scripts/layout_engine.py` — 确定性分层版面规划。
- `scripts/relation_guard.py` — `inventory / plan / render / finalize / check`。
  `render` 把 `plan.json` 确定性地栅格化为 `figure.png`（节点框 + 标签 + 全部声明关系与箭头；
  弃权关系只画连线不画箭头；多余连线移除；跨层关系走侧边 gutter 折线），
  并写出 `render_report.json`（不是读回：成品仍须 `readback.json` + `reflow_verify.py` 实测）。
- `scripts/reflow_verify.py` — 像素实测 + 读回审计 + 18 检查 + `changes.md` + `verification.json`。
- `scripts/result_check.py` — 结果回读（契约、产物哈希、状态对齐）。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `scripts/self_test.py` — 全量行为自检（deterministic）。
- `scripts/resource_guard.py` — 约 3× 随包示例的资源守卫。
- `scripts/ab_harness.py` — 同输入 A/B 示意对比（按公开权重，示意值）。
- `examples/` — 作者自编 synthetic 示例（EX01 弃权 + 横版保持 / EX02 全修正 + 横改竖），
  含**标明为示意**的输出。**不是组织方固定案例，也不是官方答案。**
- `tests/` — 形状矩阵、包审计与 MANIFEST 校验、题面行缺口矩阵、fixtures、测试入口。
- `README.md`、`SUBMISSION.md`、`VALIDATION.md`、`METHOD.md`、`OUTPUT_CONTRACT.md`、
  `GITHUB_URL.txt`、`MANIFEST.txt`。
