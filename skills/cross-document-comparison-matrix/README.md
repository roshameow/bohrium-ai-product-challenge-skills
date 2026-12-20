# cross-document-comparison-matrix — 安装、调用、限制与自查

把同一研究问题下的多篇论文落到**同一套共同字段**上，交付一张可逐格对照的比较矩阵；在把任何数字
放进同一格之前，先检验 **task / metric / units / material / pollutant / budget** 六个可比性轴；
结论一致或冲突时说明差异来自样本、方法、条件、指标还是数据来源；每个取值与每条差异结论都能回到
原文的具体位置。

- Skill 本体：`SKILL.md`
- 单一常量源：`resources/comparison-policy.json`（`single_source_of_constants: true`）
- 判据协议：`resources/comparison-protocol.md`
- 字段字典：`resources/field-dictionary.md`
- 冲突解释库：`resources/conflict-library.md`

## 依赖

| 依赖 | 版本 / 说明 |
|---|---|
| Python | 3.9+，**只用标准库**（不用 NumPy / SciPy / pandas） |
| PDF 文本层 | 可选：宿主 `pdftotext`（`-layout`）。没有文本层时记 `requires_ocr`，不猜内容 |
| 平台运行时 | 评测方把本目录装到 `/skills/weekly-skill/`，输入在 `/input/`，产物写 `/app/output/` |
| 平台预算 | 每案例 64 次模型请求 / 900 秒 / 单次回复 16384 tokens（公开常量，见 policy `thresholds`） |

安装方式：把本目录整体放到 `/skills/weekly-skill/`（保持相对路径）。先跑安装自检：

```bash
python3 /skills/weekly-skill/scripts/precheck.py          # < 1 s；--json 可机读
python3 /skills/weekly-skill/tests/run_tests.py           # 全套自检（诊断，恒 exit 0）
```

## 入口一览

| 脚本 | 作用 | 何时跑 |
|---|---|---|
| `scripts/comparison_ledger.py` | 建矩阵 + 六轴可比性 + 合并决定 + 一致性/归因 + 综合陈述 → `comparison.json` / `comparison.md` / `result.json` | 每次（先跑一遍落盘） |
| `scripts/evidence_check.py` | 段落索引与片段复检（`verified`/`misplaced`/`misattributed`/`not_found`/`unverifiable`） | 抽查某一格、确认段落编号约定 |
| `scripts/result_check.py` | 按公开规则回读结果 | 落盘后、按契约适配后再各跑一次 |
| `scripts/numeric_compare.py` | 确定性复算 M01–M06、M12 | 单独调试复算 |
| `scripts/comparability_audit.py` | 六轴归一与判定、合并决定、M07–M11 | 单独调试可比性 |
| `scripts/conflict_audit.py` | 方向归一、一致性等级、冲突归因、综合陈述 | 单独调试一致性 |
| `scripts/severity_grade.py` | 严重度矩阵与聚合规则的可执行版本（`--show-matrix`） | 想核对严重度从哪来 |
| `scripts/comparison_workbench.py` | 第二复核者 diff、待复核队列、规则修订建议 | 有第二份账本时 |
| `scripts/ab_harness.py` | 同输入 A/B 机械打分 | 需要出具增益证据时 |
| `scripts/self_test.py` | 行为自检（含确定性、边界、A/B） | 改过任何脚本/资源后 |
| `scripts/resource_guard.py` | ≈3× 示例输入的资源守卫 | 改过主链后 |
| `scripts/precheck.py` | 快速安装自检（常量漂移检测） | 最开始与每次改 policy 后 |

## 最小调用流程

```bash
mkdir -p /app/work /app/output

# 1) 先落盘：契约形态的结果先写出来
python3 /skills/weekly-skill/scripts/comparison_ledger.py \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --out /app/work/comparison.json --markdown /app/work/comparison.md \
  --result /app/output/result.json

# 2) 把你从材料里读出、探针没覆盖的格子写进 spec（每格必须带 paragraph_id + 原文切片）
python3 /skills/weekly-skill/scripts/comparison_ledger.py \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --spec /app/work/agent-cells.json \
  --out /app/work/comparison.json --markdown /app/work/comparison.md \
  --result /app/output/result.json

# 3) 回读（按公开规则核对结果本身）
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/comparison.json \
  --workorder /input/comparison-workorder.json --base-dir /input \
  --report /app/work/readback.json
```

### `--spec` 的写法（Agent 自己读到的格子）

```json
{
  "cells": [
    {"field_id": "reaction_time", "source_document_id": "D2", "paragraph_id": "P007",
     "value": 60, "unit": "min",
     "quote": "The reaction time budget was 60 min.",
     "basis_zh": "结果节明确写出的时间预算"}
  ],
  "synthesis": [
    {"statement_id": "S-agent-1", "kind": "agent",
     "statement_zh": "……", "derived_from": ["cell:metric_value@D2", "diff:Q1"]}
  ]
}
```

- `quote` 会在被引段落内被**独立复检**；`misplaced`/`not_found` 让该格封顶 `pending_recheck`，
  `misattributed`（片段属于另一篇文档）记 `misattribution`（严重度由矩阵推导）。
- `agent_read` 的格子**不会静默覆盖**探针取值：探针值保留在 `probe_alternative`。
- `synthesis` 的 `derived_from` 必须解析到已存在的 `cell:…` / `diff:…` / `target:…`，否则记
  `unsupported_synthesis` 并保留。

## 输入 / 输出

**输入**：`/input/comparison-workorder.json`（或 `/input/case.json`）与其中 `documents[].path` 指名的
每篇真实材料。workorder 的可用键：`case_id`、`task`、`research_question`、`documents[]`、
`comparison_dimensions[]`、`comparison_questions[]`、`synthesis_targets[]`、`output_contract.required[]`。

**输出**：

| 文件 | 内容 |
|---|---|
| `/app/work/comparison.json` | 实质账本：`cells`（逐格）、`field_coverage`、`comparability`、`pooling`、`agreement`、`synthesis`、`checkpoints`、`numeric_audit`、`grades`、`run_status`、`evidence_and_boundaries` |
| `/app/work/comparison.md` | 同上的人类可读报告（矩阵表 / 六轴表 / 合并决定 / 归因 / 检查点） |
| `/app/output/result.json` | 契约形态结果：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`（+ `contract_conformance`、`limits`） |

`result.comparison_matrix.rows` 的每一格都带 `value`、`unit`、`value_status`、`value_rule`、
`source_document_id`、`paragraph_id`、`quote`、`quote_check`。

## 适用条件与不适用情况

**适用**：同一研究问题下 ≥2 篇材料（全文/节选/摘要/PDF）；需要共同字段对照、条件对齐、可比性判定、
结论冲突解释、跨文档证据卡片或主题整合。

**不适用 / 不处理**：文献检索（走检索类 Skill）；全文翻译；单篇论文的统计审查；**加权元分析合成**
（本 Skill 只判可否合并与在哪个子集内合并）；判断科学结论真伪；在没有材料的情况下补造数据。

## 限制

- 探针是关键字/正则法且限中英文：**非常规措辞会让该格弃权**（`not_reported`/`pending_recheck`），
  这是诚实输出，不是失败；Agent 读到的非常规表述走 `--spec` 补声明。
- 身份表（污染物/介质/材料/方法/指标）与单位换算表是**公开且有限**的；落到 `other` 是允许的结果。
- 度量量默认要求正文（tier ≤ 2）证据；只有整篇都是摘要时才放宽到 tier 3，并在
  `material_depth` 与 `uncertainties` 中显式记录。
- 复算只吃**能解析**的数字；解析失败一律 `unverifiable` 弃权。
- M04 假定表观一阶动力学；M06 只检查区间包含，不做加权。
- 文本类交付物：本包不含二进制产物（运行期可以产生 PDF/PNG，见 `VALIDATION.md`）。

## 失败与恢复

| 情况 | 结果 | 恢复方式 |
|---|---|---|
| 全部材料不可读 | `status = unable_to_determine`，空账本 + 原因 | 换材料/OCR 后重跑；**不会**写"没有问题" |
| 某篇材料缺失 | 该文档各格 `not_reported`，`not_checked` 行 + `status = partial` | 补交材料后重跑 |
| PDF 无文本层 | `extraction = requires_ocr`，该文档各格弃权 | 用宿主 OCR 按页处理后重跑 |
| 图表不可读 | `value_status = unreadable` + `reason_zh` | 人工读图后走 `--spec` |
| 片段找不到/位置不符 | 该格封顶 `pending_recheck` | 修正 `paragraph_id` 或换更合适的切片 |
| 契约字段无法映射 | `contract_conformance.missing` 列出 + `status = partial` | 在 `SYNONYM_MAP` 里加同义词或人工映射 |
| 结论矛盾且无法归因 | `attribution_ids = ["unattributed"]` + `uncertainties` | 人工裁决；改判沉淀为规则修订 |
| Markdown 渲染异常 | 最小报告 + `notes` 说明，**结构化结果不受影响** | 修渲染器后重跑 |

所有脚本**恒 exit 0**（advisory 层）：`readback` 只有 `clean`/`review`，`precheck` 的 FAIL 是安装诊断。

## 复用（把本 Skill 用到你自己的论文集合）

1. 写一个 workorder（照 `examples/example-case/EX01/input.json`），把你的论文放进 `materials/`。
2. 需要新字段/新别名/新单位时，**只改** `resources/comparison-policy.json`，然后跑
   `scripts/precheck.py` 看常量漂移，再重跑 `tests/run_tests.py`。
3. 追加论文是**增量**的：单元格 id 为 `cell:<field>@<source_document_id>`，只追加新列，既有格不变
   （`tests/case_shape_matrix.py` 与 `self_test.py` 的 B7 会检查这一点）。
4. 复用输出：`comparison.json` 的 `cells` 可直接喂给 pandas/Excel；`pooling` 与 `agreement` 可直接生成
   报告段落；`checkpoints` 可生成审稿意见单。

## 自查

```bash
python3 scripts/precheck.py          # PASS/FAIL（安装诊断，< 1 s）
python3 scripts/self_test.py         # 行为 + 确定性 + 边界 + A/B
python3 tests/case_shape_matrix.py   # 8 种案例形态的行为矩阵
python3 scripts/resource_guard.py    # ≈3× 示例输入的时间/内存
python3 tests/validate_package.py    # 包体限制 + MANIFEST 哈希
python3 scripts/result_check.py --result /app/output/result.json --ledger /app/work/comparison.json \
    --workorder /input/comparison-workorder.json --base-dir /input
```
