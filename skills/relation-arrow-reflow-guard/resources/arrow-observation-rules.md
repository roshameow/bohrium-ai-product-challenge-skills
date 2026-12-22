# 箭头观察与成品读回规则（arrow-observation-rules）

本文件规定 `observed.json`（原图观察）与 `readback.json`（成品读回）怎么填。观察必须
由**能看图的 Agent**填写，并写 `basis`；脚本不做 OCR/目标检测，只确定性审计这些记录。

## 1. `arrowhead_at` 的五个取值

| 取值 | 含义 | 对应实际画法 |
|---|---|---|
| `to` | 箭头在 `drawn_to` 端 | `drawn_from → drawn_to` 单向 |
| `from` | 箭头在 `drawn_from` 端 | `drawn_to → drawn_from` 单向 |
| `both` | 两端都有箭头 | 双向 |
| `none` | 无箭头（只有连线） | 纯连线 |
| `unknown` | 无法判定方向 | **弃权**：既不算 `ok` 也不算错，保留原方向 |

## 2. 端点身份的写法

- 优先写 `edge_id`（必须与 `relations.json` 的 id 完全一致）。
- 可以省略 `edge_id`，只写 `drawn_from`/`drawn_to`：脚本按**无向端点对**匹配唯一声明
  关系。若同一端点对有多条声明关系，匹配歧义 → 记 `direction_unknown`（弃权），不猜。
- 声明关系在原图中找不到：写 `{"edge_id": "...", "present": false, "basis": "..."}`
  → `missing_edge`（修正指令补画）。
- 原图有未声明连线：单列一条 `edge_id`（可用 `X1` 等）→ `extra_edge`（修正指令移除）。

## 3. `basis` 要求

每条观察/读回必须写清**依据**（例如「箭头三角形在 N3 框右侧」「箭头被图例遮挡，无法判定」
「连线连到 N5 而声明端点是 N4」）。缺 `basis` 的 readback 会记 `U-readback-basis` 不确定项。

## 4. 成品读回 `readback.json`

```json
{
  "case_id": "CASE-001",
  "basis": "Agent 目视 /app/output/figure.png 逐条读回",
  "nodes_present": ["N1", "N2"],
  "labels_present": ["标签A", "标签B"],
  "edges": [{"edge_id": "E1", "drawn_from": "N1", "drawn_to": "N2",
             "arrowhead_at": "to", "basis": "箭头在 N2 端"}],
  "overlap_pairs": [["N3", "N4"]],
  "label_clipped": ["N5"]
}
```

- `nodes_present` / `labels_present`：成品图中**实际可见**的节点 id 与标签文本；
  与声明清单逐项比对得到 `node_coverage` / `label_coverage`。
- `edges`：与 `observed.json` 同一格式；分类后 `ok` 占比即
  `edge_direction_match_ratio`。
- `overlap_pairs` / `label_clipped`：成品中互相遮挡的节点对、被裁切/遮挡的标签。

## 5. 禁止

- 不得用规划/提示词代替成品观察：没有 `readback.json` 就是 V13/V14 失败 + `partial`。
- 不得把 `unknown` 写成某个方向来「凑」通过。
- 不得把未观察到的节点/标签列入 `nodes_present`（那就是伪造覆盖）。
