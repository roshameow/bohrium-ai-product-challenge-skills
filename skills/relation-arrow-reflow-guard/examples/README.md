# 示例（作者自编 synthetic，**不是组织方案例**，**不是官方答案**）

> 本目录所有案例与数字均由作者自编/实测，**不是组织方固定案例，也不是官方答案**。
> 渲染用 PNG 在运行期由 `figure-spec.json` 确定性生成（提交包只收文本文件，故不随包
> 发布 PNG）。`expected/metrics.json` 与 `expected/changes.md` 是构建时跑真实流水线的
> 实测值，可用 `python3 scripts/self_test.py --json` 复跑核对。

## 两个案例

| 案例 | 主题 | 规模 | 诊断 | 目标版面 | 实测 status |
|---|---|---|---|---|---|
| `EX01` | TFEE 机制图箭头校正（横版保持，含 1 条方向弃权） | 5 节点 / 6 关系 | ok 1, reversed 1, endpoint_wrong 1, arrowhead_mismatch 1, missing_edge 1, extra_edge 1, direction_unknown 1（弃权） | landscape（320×220） | `partial`（17/18；V14 因 E5 弃权诚实失败） |
| `EX02` | 信号通路图箭头校正 + 横改竖 | 6 节点 / 7 关系 | ok 4, reversed 1, endpoint_wrong 1, arrowhead_mismatch 1；0 弃权 | portrait（240×360） | `answered`（18/18） |

## 每个案例的文件

```
EX01/input/{case.json, relations.json, capability_scope.json, task.md,
            figure-spec.json, observed.json, readback.json}
EX01/expected/{metrics.json, changes.md}
EX02/input/{...}
EX02/expected/{metrics.json, changes.md}
EX02/illustrative/ab.json        # 同输入示意 A/B（带 illustrative:true）
```

- `observed.json`：Agent 对**原图**的逐条观察（含 `arrowhead_at` 与 `basis`）；
  `readback.json`：Agent 对**成品图**的逐条读回。
- `expected/metrics.json`：`reflow_verify.py` 实测结果的确定性摘要（status、18 检查通过数、
  发现列表、图形尺寸/空白覆盖率/差异、读回覆盖/方向比、契约覆盖率）。
- `expected/changes.md`：`reflow_verify.py` 写出的实测修改说明。
- `EX02/illustrative/ab.json`：同输入 A/B 示意（arm A 47.143 → arm B 100.0，**非官方分数**）。

## 复跑

```bash
python3 scripts/self_test.py --json        # 在临时目录渲染 PNG 并复跑 EX01/EX02 全流程
python3 examples/../scripts/precheck.py --json   # 安装自检 < 1 s
```

## 重要声明

- 示例图是**合成**的矩形节点 + 连线 + 箭头三角形，用于确定性验证像素测量与流程；它们不代表
  真实论文插图的视觉复杂性。
- 示例中的 `observed.json` / `readback.json` 观察与合成渲染一致；真实案例中必须由多模态
  Agent 对真实图像填写并写 `basis`。
- 不包含组织方隐藏案例、白板对照或官方分数。
