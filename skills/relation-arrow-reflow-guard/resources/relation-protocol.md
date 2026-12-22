# 判据协议（relation-protocol）

本协议定义「关系图箭头校正与版面重排」从输入到交付的确定性判据。所有阈值/枚举的唯一
来源是 `resources/relation-policy.json`；本文件只解释怎么用。

## 0. 事实来源纪律

- **只读真实文件**：`/input/case.json`、`/input/task.md`、`relations.json`、
  `capability_scope.json`、`original.png` 等，一切以实际文件与字节为准；文件名/标签不能
  代替内容。输入文件清单与 sha256 记录在 `inventory.json`。
- 正确关系、箭头方向与含义均由输入直接给出（`relations.json`）；不得从图中或常识
  反推科学结论，不得发明新节点/新关系。

## 1. 七步流程

1. `inventory`：清点输入、哈希、规范化 `relations.json` → 节点/关系唯一清单。
2. `observed.json`：多模态 Agent 对**原图**逐条关系写观察（`arrowhead_at ∈ {to, from,
   both, none, unknown}`，含 `basis`）。
3. `plan`：8 类 outcome 分类 → 修正指令 + 弃权记录 + 确定性版面规划 + `prompt.md`。
4. 图像模型按 `prompt.md` 产出 `/app/output/figure.png`（保留全部节点/标签/关系）。
5. `readback.json`：Agent 对**成品图**逐条读回。
6. `reflow_verify`：像素实测 + 读回审计 → 18 检查 + `changes.md` + `verification.json`。
7. `relation_guard finalize` + `result_check`：按案例 `output_contract` 组装并回读
   `result.json`。

## 2. 方向分类口径（每条声明关系）

| 声明 | 观察 | outcome |
|---|---|---|
| directed `S→T` | `drawn_from=S, drawn_to=T, arrowhead_at=to` | `ok` |
| directed `S→T` | 同端点对但箭头在 S 端（或 `from`/交换端点+`to`） | `reversed` |
| directed `S→T` | 同端点对但 `both`/`none` | `arrowhead_mismatch` |
| 任意 | 无向端点对与声明不同 | `endpoint_wrong` |
| 任意 | `present:false` | `missing_edge` |
| 任意 | 观察里没有对应关系（未声明连线） | `extra_edge` |
| 任意 | 已看到线但 `arrowhead_at=unknown` | `direction_unknown`（弃权） |
| 任意 | 完全没有观察记录 | `observation_missing`（证据缺口） |
| both | 同端点对且 `both` | `ok`；否则 `arrowhead_mismatch` |
| none | 同端点对且 `none` | `ok`；否则 `arrowhead_mismatch` |

端点对的比较是**无向**的（`{S,T}` vs `{from,to}`）；方向由 `arrowhead_at` 决定。

## 3. 三态结论

- `answered`：成品可读非空白、相对原图有变化、朝向达标、读回节点/标签/方向/无多余连线/
  无重叠全部达标、契约字段齐全。
- `partial`：产物已产出但存在弃权、证据缺口、读回缺失或不达标项。**这是诚实输出**，
  仍保留全部证据与逐条发现。
- `input_error`：case 不可解析或关键输入/图稿不可读；仍写出诚实记录。

`verdict`：`clean`（无 S1/S2 且有读回）/ `review`（复查提示）。

## 4. 误判对照表（自查）

| 现象 | 正确处置 | 错误处置（禁止） |
|---|---|---|
| 箭头被标签遮挡看不清 | `direction_unknown` + 保留原方向 + `basis` | 猜一个方向并写 `ok` |
| 原图缺一条声明连线 | `missing_edge` + 补画指令 | 假装它存在 |
| 原图有未声明连线 | `extra_edge` + 移除指令 | 保留并写成 `ok` |
| 同一端点对两条相反关系 | 记 `conflicts`，按 edge_id 分列 | 合并成一条双向箭头 |
| 成品朝向不符 | V12 失败 + `partial` | 声称已满足 |
| 没有 `readback.json` | V13/V14 失败 + `U-readback` | 以规划代替实测 |
| 契约字段缺失 | `contract_conformance.missing` + `partial` | 编造该字段 |

## 5. 自查清单

- [ ] `inventory.json` 的输入清单与 sha256 来自真实文件；
- [ ] `observed.json` 覆盖每条声明关系（缺线也要 `present:false`）；
- [ ] 所有 `unknown` 都进入 `abstentions` 且没有对应的猜测修正；
- [ ] `prompt.md` 列出全部节点/标签、全部关系、全部修正指令与硬性约束；
- [ ] `readback.json` 依据成品图写成并带 `basis`；
- [ ] `changes.md` 的每个数字都来自实测（未测得写「未测得」）；
- [ ] `result.json` 的必填字段与案例 `output_contract` 一致，缺失如实列出。
