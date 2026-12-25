# EX01 — 作者自编合成示例（**不是组织方案例**）

本目录是 `patent-literature-search-ledger` 的最小调用示例，用作者自编合成材料演示完整的接口与流程。

**全部内容均为作者自编合成材料**：示例中的专利记录、号码、申请人、文献 DOI 都不描述真实专利或
真实论文，也不代表任何官方案例、官方白板或官方成绩。包内**不含**任何预先写好的正式案例答案。

## 目录

| 路径 | 内容 |
|---|---|
| `EX01/input.json` | 案例输入契约：`case_id`、任务、`targets`、`materials[]`、`output_contract` |
| `EX01/materials/patent-records.json` | 7 条合成专利记录（号码、family_links、来源定位的 claims、状态字段） |
| `EX01/materials/comparison-papers.json` | 3 条合成技术文献（题录 + DOI） |
| `EX01/materials/queries.json` | 号码查询 + 主题查询 + 来源分级声明 |
| `EX01/materials/topic-brief.md` | 研究问题、检索范围、授权约束、图像传真说明 |
| `EX01/materials/uspto-facsimile-1.ocr.txt` | 合成 USPTO 授权传真 OCR 文本（2 页，含 `What Is Claimed Is:` 权利要求块） |
| `EX01/materials/uspto-facsimile-2.ocr.txt` | 合成 USPTO 公开传真 OCR 文本（2 页，含权利要求块） |
| `EX01/materials/uspto-facsimile-3.ocr.txt` | 合成 USPTO 传真 OCR 文本（仅扉页，无权利要求块） |
| `EX01/materials/WO-merged-ocr.txt` | 合成 WO 合并 OCR 文本（`merged_ocr_boundary`，保留合并边界） |
| `EX01/expected/ledger.json` | **golden 台账**：脚本在该示例上的逐字节可复现输出 |
| `EX01/illustrative/result-skill.json` | Skill 臂示意输出（明示为示例） |
| `EX01/illustrative/result-baseline.json` | naive 对照臂示意输出（明示为示例） |

## 复跑

```bash
export PATH=/opt/homebrew/bin:$PATH
cd <package-root>

# golden 台账逐字节复现
python3 scripts/patent_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/ledger.json
diff /tmp/ledger.json examples/example-case/EX01/expected/ledger.json && echo BYTE-IDENTICAL

# 契约形态结果 + 回读（Skill 臂应为 clean；naive 臂应为 review 且报出 6 类缺陷）
python3 scripts/patent_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/ledger.json --result /tmp/result.json
python3 scripts/result_check.py --result /tmp/result.json --ledger /tmp/ledger.json \
  --case examples/example-case/EX01/input.json
python3 scripts/result_check.py \
  --result examples/example-case/EX01/illustrative/result-baseline.json \
  --case examples/example-case/EX01/input.json

# 可解释检索式记录
python3 scripts/query_plan.py --brief examples/example-case/EX01/input.json \
  --out /tmp/plan.json --json-only
```

示例只说明**接口与形态**，不构成任何官方案例结果。
