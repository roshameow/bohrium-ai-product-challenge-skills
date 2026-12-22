# 示例（examples）

> **重要声明**：这里的所有内容都由**作者自编**，是 **synthetic（合成）示例**，
> **不是组织方案例，也不是官方答案**；其中的数字是构建时用确定性脚本从合成数据实测的，
> 不是基准分数、不是隐藏测试结果。

## 为什么例子是「文本描述的图」而不是 PNG

题面规定提交包**只收文本类文件**（`.md/.json/.yaml/.py/...`），PNG 等二进制不属于可接收
的提交内容。所以示例不随包携带 PNG，而是随包携带 **`figure-spec.json`（一张合成图的文字
描述）**；`tests/fixtures.py` 在运行期用纯标准库 PNG 编解码把它渲染成像素，再应用声明的
局部修改。这既遵守包体规则，又能离线复跑整条链路。

运行期生成的图像（`figure.png`、`before_after.png`、`mask-overlay.png`）是**平台测试时
由 AI 调用随包 `scripts/edit_render.py`（或外部图像模型）产出的结果文件**，不受提交包文本限制，也不在包内。

## 两个示例

| 示例 | 形状 | 演示什么 |
|---|---|---|
| `EX01/` | 单轮、单对象颜色替换 | 基本链路：目标改好、保护保持、对照与记录、契约 `result.json` |
| `EX02/` | 两轮连续修改 + 回滚 | 继承上一轮已确认改动（`inherit`/V13）、回滚到 v2、对不存在版本诚实失败 |

每个示例包含：

```
input/    case.json, versions.json, capability_scope.json, figure-spec.json,
          task.md, edit-spec.json          （全部文本，可读）
expected/ metrics.json, changes.md, EXPECTED.md   （合成示例的实测期望值）
illustrative/  ...（EX02 有 ab.json：同输入 A/B 的示意打分）
```

## 调用

```bash
# 端到端复跑并核对期望值（确定性）
python3 tests/self_test.py --json
python3 tests/case_shape_matrix.py --json

# 手工跑一遍（IN/WORK/OUT 分别指输入、工作、输出目录）
python3 scripts/edit_guard.py inventory --input-dir IN --case IN/case.json --out WORK/inventory.json
python3 scripts/edit_guard.py plan --input-dir IN --case IN/case.json \
  --inventory WORK/inventory.json --spec IN/edit-spec.json --work WORK \
  --out WORK/plan.json --prompt-out WORK/prompt.md --overlay WORK/mask-overlay.png
python3 scripts/edit_render.py --plan WORK/plan.json --out OUT/figure.png --json
python3 scripts/edit_verify.py --base IN/current.png --edited OUT/figure.png \
  --plan WORK/plan.json --comparison OUT/before_after.png --changes OUT/changes.md \
  --out WORK/diff.json --json
python3 scripts/edit_guard.py finalize --case IN/case.json --work WORK --output-dir OUT
```

最小调用示例见 `examples/minimal-example.md`。

## 同输入 A/B（示意）

`EX02/illustrative/ab.json` 用 `scripts/ab_harness.py` 在**同一输入**上构造两臂并实测：

- **arm A（无版本纪律）**：把本轮修改应用到 round-0 原图上（即「选错底图」的典型错法）；
- **arm B（本 Skill 的纪律）**：应用到本轮声明的底图上，只改目标对象区域。

两臂用同一套 `edit_verify` 指标与 `edit-policy.json` 的公开权重打分（30/30/25/15）。
这是**脚本化的示意对比，不是任何图像模型的真实运行，也不是官方分数**。
