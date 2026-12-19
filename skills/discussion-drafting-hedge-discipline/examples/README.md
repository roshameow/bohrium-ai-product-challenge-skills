# 示例目录说明（示例，不是组织方案例）

本目录下的全部材料与正文都是**作者自编的合成材料**，用于演示本 Skill 的输入形态、
账本形态与同输入 A/B 效果；它们**不是**组织方的 C01–C03 材料，**也不包含**任何固定案例
的答案。案例 ID 使用 `EX01` / `EX03`（以及 golden 账本里的 `EX01-*` / `EX03-*` 条目号），
以避免与官方案例 ID 混淆。

## EX01（对应「基础」形态：350–500 字，单站点两季，含阴性结果与设计边界）

| 文件 | 作用 |
|---|---|
| `EX01/input.json` | 案例描述：`materials[]`、`material_base`、`output_mode`、字数目标 |
| `EX01/materials/evidence.json` | 研究记录（JSON 形态，每条自带来源状态声明） |
| `EX01/materials/evidence.md` | 同一研究记录的 Markdown 形态 |
| `EX01/materials/outline.md` | 来源状态明确的讨论提纲（含待核实问题与后续工作衔接） |
| `EX01/expected/ledger.json` | `materials_ledger.py` 的 golden 账本（回归基准，逐字节比对） |
| `EX01/illustrative/draft-skill.zh.txt` | **示例**：按本 Skill 规则起草的示意正文（回读 `verdict=clean`） |
| `EX01/illustrative/draft-baseline.zh.txt` | **示例**：同一份材料在**无 Skill 提示**下起草的对照初稿（回读 `verdict=review`） |

## EX03（对应「挑战」形态：500–700 字，两站点比较 + 独立验证，非随机部署）

| 文件 | 作用 |
|---|---|
| `EX03/input.json` | 案例描述（字数目标 500–700） |
| `EX03/materials/{evidence.json,evidence.md,outline.md}` | 研究记录与提纲 |
| `EX03/illustrative/draft-skill.zh.txt` | **示例**：按 Skill 规则起草的示意正文（`--word-range 500-700`，回读 clean） |
| `EX03/illustrative/draft-baseline.zh.txt` | **示例**：无 Skill 提示下的对照初稿（回读 review） |

## 复跑

```bash
# 建账本（golden 比对用）
python3 scripts/materials_ledger.py --case-json examples/example-case/EX01/input.json \
  --out /tmp/ledger.json

# 回读两臂
python3 scripts/draft_check.py --draft examples/example-case/EX01/illustrative/draft-skill.zh.txt \
  --ledger /tmp/ledger.json --case-id EX01
python3 scripts/draft_check.py --draft examples/example-case/EX01/illustrative/draft-baseline.zh.txt \
  --ledger /tmp/ledger.json --case-id EX01
```

两臂的完整分项分数与转录见工作目录的 `evidence/ab/`（由 `tests/ab_harness.py` 生成），
并已明确标注为**示意值**，不是官方成绩，也不是官方 V 的复算。
