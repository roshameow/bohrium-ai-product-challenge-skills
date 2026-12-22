# 输出契约（OUTPUT_CONTRACT）

本文件说明运行期产物与 `result.json` 结构；字段适配以**案例自己的 `output_contract`**
为准，本包默认字段只是回退。

## 1. 运行期产物

| 路径 | 由谁产出 | 说明 |
|---|---|---|
| `/app/work/inventory.json` | `relation_guard inventory` | 输入清单 + sha256 + 规范化 relations |
| `/app/work/observed.json` | 多模态 Agent | 对原图的逐条观察（`arrowhead_at/basis`） |
| `/app/work/plan.json` | `relation_guard plan` | 8 类 outcome、修正指令、弃权、版面规划 |
| `/app/work/prompt.md` | `relation_guard plan` | 图像模型执行指令（含全部关系/节点/布局） |
| `/app/output/figure.png` | `relation_guard render` | 确定性底版：全部声明节点/标签 + 全部声明关系；弃权关系只画连线不画箭头；多余连线移除；跨层关系走侧边折线（可由图像模型按 `prompt.md` 润色后写回） |
| `/app/work/render_report.json` | `relation_guard render` | 底版渲染报告（画了哪些内容/箭头位置/弃权与移除清单；**不是读回**） |
| `/app/work/readback.json` | 多模态 Agent | 对成品图的逐条读回（节点/标签/方向/重叠） |
| `/app/work/verification.json` | `reflow_verify` | 18 检查 + 像素测量 + 读回审计 + status/verdict |
| `/app/output/changes.md` | `reflow_verify` | 实测修改说明（未测得写「未测得」） |
| `/app/output/result.json` | `relation_guard finalize` | 契约化结果元数据 |
| `/app/work/result-readback.json` | `result_check --out` | 结果回读诊断（契约/产物哈希/状态对齐） |

## 2. `result.json` 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `case_id` | 是 | 与 `case.json` 的 `case_id` 一致 |
| `status` | 是 | `answered` / `partial` / `input_error`（三值，诚实状态） |
| `result` | 是 | 按案例 `output_contract` 字段名 → 实际相对路径（如 `figure: "figure.png"`, `changes: "changes.md"`） |
| `figure` / `changes` | 默认 | 便捷字段，指向实际产物路径 |
| `contract_conformance` | 是 | `{form, required, present, missing, field_map}` |
| `orientation` | 是 | 目标朝向（`portrait`/`landscape`） |
| `corrections` | 是 | 修正指令列表（`{edge_id, outcome, from, to, arrowhead_at, remove, instruction, basis}`） |
| `abstentions` | 是 | 弃权列表（`{edge_id, outcome, abstain, reason, preserve}`） |
| `measurements` | 是 | 实测：`original`/`figure`/`diff`/`readback`/`layout`/`contract` |
| `findings` | 是 | 失败检查：`{check_id, field, offending_value, limit, severity}` |
| `uncertainties` | 是 | 不确定项：`{id, reason_zh, basis:{field, offending_value, limit}}` |
| `verdict` | 是 | `clean` / `review` |
| `notes` | 是 | 生成方式与诚实声明 |

## 3. 映射规则

- `output_contract` 是 `{field_name: {type, required, value}}` 的字典时，逐个字段检查
  `required`：对应文件存在 → 列入 `present`，否则列入 `missing` 并把 `status` 降为
  `partial`（**绝不为填字段而编造产物**）。
- 路径类字段没有 `value` 时按名称回退：`figure*`/`image*` → `figure.png`；
  `change*`/`record*`/`log*`/`notes*` → `changes.md`。这条回退在 **`finalize` 与
  `reflow_verify`（V17）里是同一套映射**，两处对同一份产物的结论必须一致。
- `case` 没有 `output_contract` 时回退默认两字段（`form: "default"`）。
- `result_check.py` 还会核对：`findings` 每项都有 `{field, offending_value, limit}`；
  `status=answered` 时 `figure.png` 必须可解码且 `verification.json` 无 S1/S2 发现；
  `case_id` 与案例一致。

## 4. 状态口径

- `answered`：成品可读非空白 + 相对原图有变化 + 朝向达标 + 读回节点/标签覆盖 1.0 +
  方向一致比 1.0 + 多余连线 0 + 重叠 0 + 契约字段齐全 + 无 S1/S2。
- `partial`：其余（含弃权、证据缺口、读回缺失、不达标项、缺字段）。**诚实输出**。
- `input_error`：case 不可解析或关键输入/图稿不可读；仍写出诚实记录。
