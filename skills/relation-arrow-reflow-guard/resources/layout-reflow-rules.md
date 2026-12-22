# 版面重排规则（layout-reflow-rules）

版面由 `scripts/layout_engine.py` 确定性计算，先规划后出图。**不得删除**任何节点、标签
或声明关系来腾出空间；拥挤时只允许缩小节点框、增大层距或调整顺序。

## 1. 分层

- `directed` 关系作为先后约束：Kahn 拓扑 + 最长路径分层；同层内 id 字典序确定性出队。
- 有向环：环节点放入额外一层，标 `cycle_detected=true`；不丢弃、不静默、不合并。
- `both` / `none` 关系不参与分层约束（两端可同层），但仍逐条保留与绘制。

## 2. 层内顺序与坐标

- 层内顺序：本层节点在所有前驱层槽位的**均值（barycenter）**，再按节点 id 排序。
- 朝向：`portrait` → `top_to_bottom`（层沿 y 轴）；`landscape` → `left_to_right`（层沿 x 轴）。
- 边距 `layout_margin=0.06`；层中心与槽位中心均匀分布；坐标归一化 `[x0,y0,x1,y1] ∈ [0,1]`。

## 3. 框尺寸与标签

- 宽度按标签估算：CJK `layout_char_w_cjk=0.017` / ASCII `layout_char_w_ascii=0.0095`，
  加 `layout_label_pad_w=0.035`，夹在 `[layout_node_min_w=0.16, layout_node_max_w=0.36]`。
- 高度 `layout_node_min_h=0.075`。标签必须完整落在框内，不得裁切。

## 4. 重叠与避让

- 重叠指两个节点框（含标签）相交面积超过 `layout_overlap_tolerance_frac=0.0`。
- 每轮按 0.9 缩小框（最多 `layout_max_passes=6`，下限 `layout_min_box_scale=0.55`），
  重复直到 `overlap_count ≤ overlap_max=0`。
- 若迭代用尽仍有重叠，则把框夹到槽格的 `layout_node_fill_max=0.86`，保证最终无重叠
  （`overlap_count=0`），并记录 `passes_used` / `box_scale` / `clamped_to_cell`。
- 成品读回的 `overlap_pairs` / `label_clipped` 同样计入 V16。

## 5. 朝向要求

- `landscape`：成品宽/高 ≥ `min_orientation_aspect=1.05`。
- `portrait`：成品高/宽 ≥ `min_orientation_aspect=1.05`。
- 规划朝向（V09）与成品朝向（V12）分开检查，两者都要满足。

## 6. 边界

- 不得靠删除节点/标签/关系腾空间（题面能力边界）；V13 的读回覆盖会暴露任何删除。
- 不得改变关系的含义或端点；重排只改位置，不改语义。
- 连线不得穿过节点框；若无法避免，在 `changes.md` 如实记录并在读回列出遮挡。
