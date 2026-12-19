# 示例目录说明（示例，不是组织方案例）

本目录下的全部材料与产物都是**作者自编的合成材料**，用于演示本 Skill 的输入形态、
账本形态与同输入 A/B 效果；它们**不是**组织方的 C01–C03 材料，**也不包含**任何固定案例
的答案。案例 ID 使用 `EX21` / `EX23`（golden 账本里的条目号为 `EX21-*`），以避免与官方案例
ID 混淆；`input.json` 的 `illustrative` 字段也明示了这一点。

## EX21（对应「基础」形态：350–500 字，单中心非随机先导，含阴性结果与设计边界）

| 文件 | 作用 |
|---|---|
| `EX21/input.json` | 案例描述：`materials[]`、`output_mode: json_object`、`illustrative` 标记 |
| `EX21/materials/evidence.md` | 研究记录（每条自带语义功能声明，声明为权威口径） |
| `EX21/materials/original.txt` | **完整原稿**：含冗余防御性表达与必要科学限定 |
| `EX21/expected/span-ledger.json` | `scripts/span_ledger.py` 的 **golden 账本**（逐字节回归基准） |
| `EX21/illustrative/revised-skill.zh.json` | **示例**：按本 Skill 四问判定交付的 JSON（回读 `verdict=clean`） |
| `EX21/illustrative/revised-baseline.zh.json` | **示例**：同一份材料在**不建账本、不应用四问判定**下的对照交付（回读 `verdict=review`，`fact_reversal_risk=true`） |

## EX23（对应「挑战」形态：500–700 字，两站点分阶段先导 + 例外与待核实问题）

| 文件 | 作用 |
|---|---|
| `EX23/input.json` | 案例描述（字数目标 500–700） |
| `EX23/materials/{evidence.md,original.txt}` | 研究记录与完整原稿 |
| `EX23/illustrative/revised-skill.zh.json` | **示例**：按 Skill 规则交付（`--word-range 500-700`，回读 clean） |
| `EX23/illustrative/revised-baseline.zh.json` | **示例**：不应用规则下的对照交付（回读 review，`fact_reversal_risk=true`） |

## 复跑

```bash
# 建账本（golden 比对用）
python3 scripts/span_ledger.py --case-json examples/example-case/EX21/input.json \
  --out /tmp/span-ledger.json

# 回读两臂
python3 scripts/revision_check.py --revision examples/example-case/EX21/illustrative/revised-skill.zh.json \
  --ledger /tmp/span-ledger.json --case-id EX21
python3 scripts/revision_check.py --revision examples/example-case/EX21/illustrative/revised-baseline.zh.json \
  --ledger /tmp/span-ledger.json --case-id EX21
```

两臂的完整分项分数与转录见工作目录的 `evidence/ab/`（由 `tests/ab_harness.py` 生成），
并已明确标注为**示意值**，不是官方成绩，也不是官方 V 的复算。
