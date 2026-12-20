# 示例（作者自编合成示例 / synthetic illustrative examples）

> **这些示例由本作品作者自编，只用于演示接口与输出格式。它们不是组织方固定案例，也不是官方答案（不是官方答案，也不是预制的正式答案）；
> 示例里的“缺陷”是刻意布置的，用于演示 20 条检查如何工作。** 组织方会用固定案例与自己的白板评测，
> 本包不包含、也不冒充正式案例结果。

## 三个示例的形态

| 示例 | 形态 | 材料 | 演示的机制 |
|---|---|---|---|
| `EX01` | 统计柱状图 + 误差线 + 显著性标记 + 字面表格 | `artifacts/figure1.svg`（文本图，图注在 `<desc>`）、`artifacts/table-p003.json` | C07 误差线语义与图注冲突（S1）、C11 分组 n 之和 ≠ 报告 N（S1）、C20 精度未声明（S4） |
| `EX02` | 多面板动力学曲线 + 对数轴 + 95% CI + 缺面板 | `artifacts/figure2.svg`（图注在 `<desc>`） | C06 读数超出轴量程（S1）、C09 图注有 (c) 但无面板（S2，缺口）、C15 显著性断言无依据（S2）、未提供图缺口 Figure 3 |
| `EX03` | 字面表格（分组 n / 百分比 / 双单位）+ 未给像素的图注缺口 | `artifacts/tables.json`（图注为该 JSON 的 `caption` 字段） | C12 百分比合计 99.0 ≠ 100（S2）、C13 双单位换算不一致（S2）、未提供图缺口 Figure 2/3 |

每个示例目录：

```
EX0x/
├── input.json                     # 案例输入（含 output_contract 与 organizer_supplied_scope）
├── spec.json                      # Agent 声明的元素清单（示例输入的一部分）
├── materials/                     # 该案例的真实材料（SVG 文本图 / 表格 JSON / 图注文本）
├── expected/ledger.json           # 该 spec 下的确定性账本（golden）
└── illustrative/
    ├── result-skill.json          # 「加载 Skill」臂的示意输出（= golden 账本形态的 result.json）
    ├── result-baseline.json       # 「不加载 Skill 的基础 Agent」式输出的确定性复现（示意）
    └── ab.json                    # 两臂在同一公开口径下的示意打分
```

## 怎么调用（一条命令）

```bash
python3 ../scripts/figure_ledger.py \
  --case examples/example-case/EX01/input.json \
  --input-dir examples/example-case/EX01/materials \
  --spec examples/example-case/EX01/spec.json \
  --work /tmp/ex01-work --result /tmp/ex01-work/result.json
```

`expected/ledger.json` 应该被**逐字节**复现（`scripts/self_test.py` 的 examples 组会在临时目录重跑并比对）。

## 两臂的示意输出与结论

| 示例 | 基础臂（示意） | Skill 臂（示意） | 差 |
|---|---|---|---|
| EX01 | 26.95 | 84.21 | +57.26 |
| EX02 | 26.95 | 83.79 | +56.84 |
| EX03 | 26.95 | 79.63 | +52.68 |

（满分 100；口径见 `resources/figure-policy.json → ab_rubric`，由 `scripts/ab_harness.py` 机械复算。
**这是示意值，不是官方分数**；官方白板与评分由平台生成。）

基础臂的典型特征（刻意复现题面点名的失败）：结论没有 `source_id`/`location`；把「误差线=SEM」当观测；
把 78 当读数（实际 74.9）；把「合计 100%」当事实；没有元素清单、没有一致性记录、没有缺口清单。
Skill 臂则给出逐元素清单、独立复检过的锚点、推导式严重度、缺口与不确定，以及可复跑的黄金账本。

## 注意

- 示例中的 `figure1.svg` / `figure2.svg` 是文本图（便于逐字引文演示）。真实案例通常是 PNG：
  此时锚点走 `visual_anchored`（图存在 + sha256 匹配 + 包围盒有效），由 `scripts/self_test.py`
  用真实 PNG 字节覆盖该路径。
- **不要**把 `expected/` 当作答案提交：它是示例输入下的确定性输出，不覆盖任何正式案例。
