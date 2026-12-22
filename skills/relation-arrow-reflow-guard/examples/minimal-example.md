# 最小示例（synthetic，示意）

> 作者自编合成示例（**不是组织方案例，不是官方答案**）。数字是实测值（见
> `examples/example-case/EX01/expected/metrics.json`），可用 `python3 scripts/self_test.py --json` 复跑。

## 输入（全部为文本，随包发布）

```
examples/example-case/EX01/input/
  case.json             案例 + output_contract（figure / changes）
  relations.json        5 节点 / 6 关系，directed + 含义（唯一事实来源）
  capability_scope.json 允许修改范围 + target_layout=landscape
  task.md               横版保持，修正错误连线与箭头；方向不可判定要如实标注
  figure-spec.json      合成原图规格（节点框 + 连线 + 箭头；运行期渲染 PNG）
  observed.json         对原图的逐条观察（含 unknown 与 present:false 的记录）
  readback.json         对成品图的逐条读回
```

原图 PNG 由运行期从 `figure-spec.json` 确定性渲染（320×220 横版）。

## 调用

```bash
python3 scripts/relation_guard.py inventory --input-dir IN --case IN/case.json --out WORK/inventory.json
python3 scripts/relation_guard.py plan --input-dir IN --case IN/case.json \
    --observed IN/observed.json --work WORK --out WORK/plan.json --prompt-out WORK/prompt.md
# 图像模型按 prompt.md 产出 OUT/figure.png；readback.json 由观察 Agent 填写
python3 scripts/reflow_verify.py --case IN/case.json --original IN/original.png \
    --figure OUT/figure.png --plan WORK/plan.json --readback IN/readback.json \
    --changes OUT/changes.md --output-dir OUT --out WORK/verification.json
python3 scripts/relation_guard.py finalize --case IN/case.json --work WORK --output-dir OUT
python3 scripts/result_check.py --case IN/case.json --result OUT/result.json \
    --output-dir OUT --work WORK --out WORK/readback.json --json
```

（`IN` = `examples/example-case/EX01/input` 的临时副本，`original.png` 由
`tests/fixtures.render_figure` 从 `figure-spec.json` 渲染。）

## 诊断结果（实测）

- 原图观察：E1 `ok`；E2 `reversed`；E3 `endpoint_wrong`；E4 `arrowhead_mismatch`；
  E5 `direction_unknown`（弃权，保留原方向，不猜测）；E6 `missing_edge`（`present:false`）；
  X1 `extra_edge`（未声明连线，安排移除）。
- 修正指令 5 条（E2/E3/E4/E6 + 移除 X1）；弃权 1 条（E5）；提示词覆盖 1.0；观察覆盖 1.0。
- 布局：landscape / left_to_right，3 层，节点框重叠 0。
- 成品实测：320×220，可解码，非空白覆盖率 0.135227；相对原图改动 1196 像素
  （占比 0.016989 ≥ 0.002）。
- 成品读回：节点覆盖 1.0、标签覆盖 1.0、方向一致比 0.833333（6 条中 5 条 ok；
  E5 仍 unknown → 诚实弃权）、多余连线 0、重叠 0。
- 18 检查：17/18 通过；唯一失败 V14（`readback.edge_direction_match_ratio=0.833333 < 1.0`，
  S1）→ `status=partial`、`verdict=review`、`result.json` 如实记录弃权。

## 为什么 EX01 是 `partial` 而不是失败

E5 的箭头方向在原图与观察材料中都无法判定。本 Skill 的规则是**诚实弃权**：不生成猜测
修正、提示词保留原方向、成品读回记为 `direction_unknown`，于是 V14 如实失败、status 记
`partial`。这正是题面「如实在结果中说明限制」的要求——不把未判定写成已通过。

`EX02` 则展示了全部可判定时的结果：`status=answered`、18/18 通过、240×360 竖版、
节点/标签/方向覆盖 1.0、重叠 0；示意 A/B 47.143 → 100.0（`illustrative/ab.json`，
**非官方分数**）。
