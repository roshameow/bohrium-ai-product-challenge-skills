# 示例（作者自编合成示例，**不是组织方案例**）

本目录是 `research-quality-appraisal-ledger` 的最小调用示例。**全部内容均为作者自编合成材料**：
示例里的论文段落、题录、DOI、期刊名、注册号都不描述真实文献，也不代表任何官方案例、官方白板或
官方成绩。包内**不含**任何预先写好的正式案例答案。

三个示例刻意覆盖三种不同的材料深度与研究类型，用来展示量表在两个方向上的判别力：

| 案例 | 材料深度 | 设计 | 账本结果（示例） | 演示的公开规则 |
|---|---|---|---|---|
| `EX01` | 两篇全文（含页标记与表/图标题）| 横断面调查 + 病例对照简要报告 | corpus_grade `C` | `negative_probe` 反证优先；`critical_item_cap` 在第二篇生效；损耗/可追溯性条目弃权 |
| `EX02` | **只有摘要**（全文未随材料提供）| 诊断准确性研究（归类 `provisional`）| 文献 `D`，`D4` 维度 `insufficient_evidence` | 摘要层级上限 `partially_met`；题录层级只 `unclear`+弃权；覆盖限制显式声明 |
| `EX03` | 全文 + 题录 + 检索式 | 随机对照试验 | `B` | 5 条类型特有检查点全判；`not_applicable_items` 离开分母；报告偏倚 `明确存在` |

## 目录

| 路径 | 内容 |
|---|---|
| `<CASE>/input.json` | 案例输入契约：`case_id`、任务、`documents[]`、`materials[]`、`scope`、`output_contract` |
| `<CASE>/materials/` | 合成材料（全文/摘要 Markdown 文本、题录 JSON、检索式 JSON、引用图 JSON、简报） |
| `<CASE>/expected/appraisal.json` | **golden 账本**：脚本在该示例上的逐字节可复现输出 |
| `<CASE>/illustrative/result-skill.json` | Skill 臂示意输出（文件内含 `_illustrative_notice`，明示为示例） |
| `<CASE>/illustrative/result-baseline.json` | 对照臂示意输出（同一输入下基础 Agent 式交付的确定性复现，明示为示例） |

`illustrative/` 下的两份文件都带 `_illustrative_notice` 字段，说明它们是**示意输出**，
不是官方案例结果；对照臂另外说明它按题面描述的三种常见失效模式生成，并且其中一句引文故意
不在原文中，用来演示 `evidence_check.py` 会把它判为 `not_found`。

## 复跑

```bash
export PATH=/opt/homebrew/bin:$PATH
cd <package-root>

# golden 账本逐字节复现
python3 scripts/appraisal_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/a.json --result /tmp/r.json
diff /tmp/a.json examples/example-case/EX01/expected/appraisal.json && echo BYTE-IDENTICAL

# 回读：Skill 臂应为 clean；对照臂应为 review（报出无定位、无量表行等问题）
python3 scripts/result_check.py --result examples/example-case/EX01/illustrative/result-skill.json \
  --case examples/example-case/EX01/input.json
python3 scripts/result_check.py --result examples/example-case/EX01/illustrative/result-baseline.json \
  --case examples/example-case/EX01/input.json

# 证据锚定单条查证
python3 scripts/evidence_check.py \
  --document examples/example-case/EX01/materials/paper-fulltext.md \
  --quote "本研究未注册、未预注册，分析计划未公开。" --locator "§统计分析"

# 两批复核对照
python3 scripts/review_workbench.py --a /tmp/a.json --b /tmp/a.json
```

示例只说明**接口与形态**，不构成任何官方案例结果。
