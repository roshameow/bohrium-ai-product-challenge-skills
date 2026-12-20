# 示例案例（作者自编合成材料）

这里的三组输入是**作者自编的合成材料**，用来演示接口与完整流程，并作为确定性自检的夹具：

| 案例 | 形态 | 演示什么 |
|---|---|---|
| `EX01` | 3 篇全文，同一污染物与介质，三种不同指标/时间预算 | 六轴可比性、`must_not_pool`、单位与重复取值复算（M01/M03/M04） |
| `EX02` | 2 篇**只有摘要**，两个不同估计量（量子产率 vs 速率常数） | 指标口径错配、`insufficient_evidence`、材料深度与层级放宽的显式记录 |
| `EX03` | 3 篇全文，不同染料 + 不同数据集版本 | `subset_only`（只合并 D1+D2）、不同染料/数据集**不得合并**、方向误读与外区间汇总（M05/M06） |

本目录不是组织方的固定案例，也不是官方答案或官方白板；三组案例都是作者自编的合成材料。正式案例、白板与评分都由
平台在评测时提供；本目录只用于接口说明与自检。

## 目录内容

```
EX01/input.json                       workorder（本题运行期输入的公开形态）
EX01/materials/D1.md … D3.md          合成材料（带 <!-- page: N --> 标记，段落 id 自动编号）
EX01/expected/comparison.json         期望账本（由 scripts/comparison_ledger.py 确定性生成）
EX01/illustrative/result-skill.json   加载本 Skill 后的示意结果（契约形态，标明为示例）
EX01/illustrative/result-baseline.json 同一个输入、不加载 Skill 的基础 Agent 臂（真实运行产物，标明为示例）
```

`expected/comparison.json` 是**由脚本确定性生成**的，不是手工写的答案；`tests/case_shape_matrix.py`
会重跑它并断言上面那张表里的行为。

## 两臂输出为什么都放在这里

题面的"使用增益"要求**同输入、同预算的公平对照**。因此每个案例都保存两份输出：

- `result-baseline.json`：同一 workorder + 同一批材料交给基础 Agent（无 Skill）一次通读的产物；
- `result-skill.json`：本 Skill 在同一输入上的确定性产物。

两臂都带 `_illustrative_notice`，都只是**示意值**；`scripts/ab_harness.py` 按题面公布的子权重做
机械打分（可复算属性：声明字段覆盖率、片段可被第三方重新定位的比例、是否发布可比性/合并/严重度记录）。
**平台自己的基础臂对照才是唯一有约束力的比较。**

## 合成材料里故意植入的缺陷

为了证明确定性复算真的会响（而不是只写在文档里），合成材料里刻意放了几处错误，并在期望账本中
被检出（这些是**夹具的一部分**，不是真实文献的内容）：

| 位置 | 植入内容 | 触发的检查 |
|---|---|---|
| EX01/D1 Discussion | 同一指标第二次印成 `93.4%`（结果节为 `92.4%`） | M03 → `wrong_cell_value` |
| EX01/D3 Methods | `0.50 g/L (5000 mg/L)`（应为 500 mg/L） | M01 → `unit_mismatch` |
| EX03/D2 Abstract | `78.4% (fraction 0.620)`（应为 0.784） | M01 → `unit_mismatch` |
| EX03/D2 Abstract | `pooled mean activity was 84.6%`（成员区间 64.5–81.0） | M06 → `unsupported_pooling` |
| EX03/D2 Conclusion | `reduced the removal efficiency from 78.4% to 82.1%` | M05 → `direction_error` |

## 怎么自己跑一遍

```bash
CASE=examples/example-case/EX01
python3 scripts/comparison_ledger.py --workorder $CASE/input.json --base-dir $CASE \
    --out /tmp/c.json --markdown /tmp/c.md --result /tmp/r.json
python3 scripts/result_check.py --result /tmp/r.json --ledger /tmp/c.json \
    --workorder $CASE/input.json --base-dir $CASE
python3 scripts/ab_harness.py --a $CASE/illustrative/result-baseline.json \
    --b $CASE/illustrative/result-skill.json
```
