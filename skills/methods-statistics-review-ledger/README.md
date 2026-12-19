# methods-statistics-review-ledger — 安装、调用、限制与自查

一句话：把一份稿件变成一份**可复核的研究方法与统计审查单**——逐条给位置、缺陷类型、严重度、
依据与修改建议，并把材料里能复算的数字真的复算一遍；材料不足以判断的地方显式弃权。

## 1. 环境与安装

| 项 | 值 |
|---|---|
| 依赖 | Python 3.9+，**仅标准库**（无 NumPy / SciPy / pandas / 第三方包） |
| 安装 | 把本包整体放到 `/skills/weekly-skill/`（平台按题面装载；无需 pip、无需编译） |
| 入口 | `/skills/weekly-skill/scripts/review_ledger.py` |
| 确定性 | 同一输入重复运行产出逐字节一致的 `result.json` |
| 平台预算 | 64 次模型请求 / 900 秒 / 每次回复 16384 tokens（包内脚本本身 < 1 秒） |

装完先跑一次安装自检（< 1 s，纯诊断，不会拒绝任何输入）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json
```

## 2. 最小调用流程（把一个案例跑成一份审查单）

```bash
export PATH=/opt/homebrew/bin:$PATH

# 0) 先落盘：带准确 case_id 与契约字段的 result.json 立刻存在
mkdir -p /app/work /app/output

# 1) 构建账本 + 契约映射的结果 + 人类可读审查单
python3 /skills/weekly-skill/scripts/review_ledger.py \
  --case /input/case.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# 2) （推荐）把 Agent 从材料里读出的数字与主张声明出来，再复算/复检一遍
#    文件形状见 §4 与 examples/example-case/EX01/spec.json
python3 /skills/weekly-skill/scripts/review_ledger.py \
  --case /input/case.json --spec /app/work/numeric-claims.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# 3) 回读：按公开规则复核结果本身（verdict 只有 clean / review）
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/review.json \
  --case /input/case.json --report /app/work/readback.json

# 4) （可选）第二复核者
python3 /skills/weekly-skill/scripts/review_workbench.py \
  --a /app/work/review-r1.json --b /app/work/review-r2.json \
  --out /app/work/disagreements.json
```

单条命令各有 `-h`。所有脚本 `exit 0`；`clean` / `review` 只是复查提示。

## 3. 输入 / 输出

**输入**：`/input/case.json`（含 `case_id`、`materials`/`documents`/`files` 之一、可选
`output_contract`、可选 `document_depth`、可选超出范围声明）+ `task.md` + 它指名的每个材料文件。
材料可以是 Markdown / 纯文本 / JSON；PDF 需要宿主 OCR 工具（包内不携带二进制）。

**输出**：

| 文件 | 内容 |
|---|---|
| `/app/output/result.json` | 按案例 `output_contract` 映射的交付结果（保留 `case_id` 与字段名） |
| `/app/work/review.json` | 实质账本：`rows`、`result`、`evidence`、`uncertainties`、`changes` |
| `/app/work/review.md` | 同一批数字的审查单（逐条 + 严重度矩阵 + 数值复算表 + 待复核/未检查队列） |
| `/app/work/readback.json` | `result_check.py` 的回读报告 |

`result.json` 的三块结构正好对应题面的三行输出要求：

1. `result.review_report.rows` — **审查报告**：逐条问题、位置、缺陷类型、严重度、依据、修改建议；
2. `result.evidence_and_boundaries` — **依据与边界**：来源登记、层级、片段校验、数值复算登记、
   待复核队列、未检查队列、不适用清单，并按"错误 / 证据不足 / 规范问题 / 建议"分类；
3. `result.run_status` — **结果状态**：`passed` / `problems` / `pending_recheck` / `not_checked` /
   `not_applicable`。

`status` ∈ `success` / `partial` / `unable_to_determine` / `failed`。`partial` **只**用于运行性问题
（材料缺失/不可读、契约字段无法映射）；判定上的不确定留在 `uncertainties`，不因此降级整次运行。

## 4. `--spec` 文件形状（可选，但强烈推荐）

`--spec` 是 Agent 从真实材料读出并声明的**数值主张**与**审查发现**；引擎只负责复算与复检，不猜语义。

```json
{"claims": [
   {"claim_id": "C01", "kind": "percent_of_count", "k": 42, "n": 120, "percent": 27.5,
    "locator": "§Results", "quote": "42/120 (27.5%)"},
   {"kind": "chi_square_df_p", "statistic": 4.12, "df": 1, "reported_p": 0.042},
   {"kind": "sample_size", "alpha": 0.05, "power": 0.80, "delta": 2.0, "sd": 4.0,
    "reported_n_per_group": 64},
   {"kind": "or_rr_from_2x2", "a": 20, "b": 30, "c": 15, "d": 35, "reported_or": 1.56},
   {"kind": "dual_unit_value", "value1": 5.6, "unit1": "mmol/L", "value2": 250, "unit2": "mg/dL"}
 ],
 "findings": [
   {"item_id": "D4.4", "finding_type": "advisory", "locator": "§Discussion",
    "quote": "<verbatim text that really exists in the material>",
    "justification": "...", "revision_suggestion": "..."}
 ]}
```

- `claims` 的 `kind` 取值见 `numeric_audit.KINDS`；缺字段一律 `unverifiable` 弃权，不会硬判冲突。
- `findings` 的 `quote` 会被 `evidence_check.py` 复检；**校验不通过的行封顶为 `pending_recheck`**，
  且不会覆盖已经通过的同一检查点（只作为 `alternatives` 并列）。
- `findings` **不允许自带 severity**：严重度由 `severity_matrix[finding_type][criticality]` 推导。

## 5. 适用条件与不适用情况

**适用**：给定稿件的设计 / 变量定义 / 统计方法 / 样本量与效能 / 结果报告审查；需要逐条定位、
区分"未报告"与"做错了"、严重度分级、数值复算、二次复核的场景。

**不适用**：文献检索与综述；全文翻译与语言润色；代写审稿结论或投稿决策；替作者重跑分析；
判定某科学结论是否为真。它也不修补稿件。

## 6. 限制（诚实清单）

1. 探针是关键字/正则法且限中英文（`zh`/`en`）。措辞非常规时该行会弃权——**弃权是诚实输出**，
   可见于 `coverage`、`abstain_reason` 与复核队列，而不是被猜出来的判断。
2. `numeric_audit` 只复算**能解析**的数字；N08 用标准正态近似公式，只判量级性不匹配（0.80–1.25）。
3. 单位换算表只有 6 对常见指标（血糖、胆固醇、血红蛋白、肌酐、血压、体重）。
4. 图表不可解析 / 无文本层 PDF 依赖宿主工具；本包不携带二进制或 OCR 模型。
5. 量表不是"论文科学质量分"：它报告这份材料报告了什么、报告在哪、哪些无法判定；
   刻意**不是**同行评审的替代品。
6. 包体限制：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；无符号链接；
   无 `.jsonl` / `.ndjson` / `.sha256` 资源。

## 7. 失败与恢复

| 情况 | 处置 | 恢复 |
|---|---|---|
| 材料不可读 / 缺失 | 相关检查点 `not_checked`，运行 `partial`，`notes` 记路径与影响 | 补齐材料后重跑同一条命令 |
| 只有摘要 | 层级 3 只能 `pending_recheck`；设计记 `inferred`；覆盖限制写入结果 | 补全文后重跑 |
| 契约字段无法映射 | 进 `contract_conformance.missing`，运行 `partial`；**不编造内容** | 在 `CONTRACT_SYNONYMS` 增补新字段名 |
| 数字无法解析 | 该复算 `unverifiable` + 弃权 | 用 `--spec` 显式声明该数字 |
| 片段校验不通过 | 该行封顶 `pending_recheck` | 换成真实存在的原文片段 |
| 自定义契约 | 保留实质账本，映射已知字段 | 增补映射或后处理 |

## 8. 自查（Self-check）

```bash
python3 scripts/precheck.py                 # 安装自检，< 1 s
python3 scripts/self_test.py                # 全量行为套件（含确定性、数值、边界、回读、A/B）
python3 scripts/resource_guard.py           # 约 3× shipped example 的时间/内存
python3 scripts/ab_harness.py --a examples/example-case/EX01/illustrative/result-baseline.json \
                              --b examples/example-case/EX01/illustrative/result-skill.json
python3 tests/run_tests.py                  # 包内测试入口（转调上面三个）
python3 tests/validate_package.py           # 包审计：文件数/大小/MANIFEST/禁用类型/符号链接
```

## 9. 复用与二次开发

- 改判定规则只改 `resources/review-policy.json`（单一常量源）与 `scripts/precheck.py` 的镜像表；
  然后 `python3 scripts/self_test.py` 与 `python3 scripts/precheck.py` 会立刻报出漂移。
- 加检查点：在 `core_items` 增一条（含 `dimension`、`audit_surface`、`criticality`、探针与
  `revision_hint`），并同步 `precheck.py` 的 `core_item_count` 与 `PUBLISHED_CRITICAL_ITEMS`。
- 加设计剖面：在 `design_profiles` 增一条（`detect_regex` + `checkpoints`），并在
  `domain_applicability.profiles` 声明其 `not_applicable` 项。
- 加数值检查：在 `numeric_audit.checks` 增一条（id / kind / binds_to / finding_type / limit_key），
  在 `numeric_audit.py` 实现，并同步 `precheck.py` 的 `PUBLISHED_NUMERIC_LIMIT_KEYS`。
