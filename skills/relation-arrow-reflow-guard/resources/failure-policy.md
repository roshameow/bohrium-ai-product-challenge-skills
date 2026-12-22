# 失败与弃权处置表（failure-policy）

原则：**脚本恒 exit 0；弃权是输出，不是拒答；不编造成功。**

| Condition | 处置 | status |
|---|---|---|
| `case.json` 缺失/不可解析 | 写 V01 发现 + 空记录 + `changes.md`「未测得」 | `input_error` |
| `relations.json` 缺失/空 | V03 S1；不编造关系；仍写 `changes.md` | `partial` |
| 输入文件缺失 | V02 失败；`inventory.json` 列出 `missing` | `partial` |
| 某声明关系没有观察记录 | `observation_missing`；V04 S1；不生成猜测修正 | `partial` |
| 箭头方向无法判定 | `direction_unknown` + `abstentions`；保留原方向；提示词写「不要猜测」 | `partial` |
| 成品仍有 unknown 方向 | 读回记 `direction_unknown`；V14 S1；`U-output-direction` | `partial` |
| 同一对端点多条声明关系 | 记 `conflicts`；按 edge_id 分别修正；不合并 | 视其余而定 |
| 原图有未声明连线 | `extra_edge` + 移除指令；成品读回仍有 → V15 S1 | `partial` |
| 成品图缺失 | V10 S1；`changes.md` 写「未测得（file_missing）」 | `partial` |
| 成品不是 PNG 或变体不支持 | V10 S1（`unsupported_or_unreadable`）；不猜像素 | `partial` |
| 成品空白/几乎空白 | V10 S1（ink_coverage < min 或 > max） | `partial` |
| 成品与原图完全相同 | V11 S3 | `partial` |
| 成品朝向不符 | V12 S1 | `partial` |
| `readback.json` 缺失 | V13/V14 S1；`U-readback`；不伪造通过 | `partial` |
| 读回缺节点/标签 | V13 S1 | `partial` |
| 读回方向不一致 | V14 S1 | `partial` |
| 读回有重叠/裁切 | V16 S2 | `partial` |
| 契约字段缺失 | `contract_conformance.missing`；V17 S1 | `partial` |
| 有向环 | `cycle_detected=true`，环节点放入额外一层 | 视其余而定 |
| 布局规划仍有重叠 | 迭代缩小 + 夹到槽格；若仍重叠 V08 失败 | 视其余而定 |
| 运行异常 | 捕获并输出 `{advisory: true, error}`，exit 0；不崩溃、不拒绝 | `partial` |

## 三条硬规则

1. **诚实**：未测得的数字写「未测得」，未验证的项写「未验证」，绝不写成已通过。
2. **不猜测**：`unknown` 方向不生成修正；不得把弃权升级为 `ok`。
3. **顾问层**：任何入口都不因数据问题返回非 0；`FAIL`/`review`/`partial` 只是诊断与复查提示。
