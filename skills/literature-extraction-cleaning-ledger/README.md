# README — literature-extraction cleaning & standardisation ledger

一个**标准库、离线、确定性**的 Skill：把一批文献抽取记录清洗成可统计的数据表，
同时交出规则编号、原值、单位换算、未映射清单、重复合并建议与待人工确认清单。

- 安装路径：`/skills/weekly-skill`
- 入口：`python3 /skills/weekly-skill/scripts/lit_clean.py`
- 依赖：Python 3.9+ 标准库；**无网络、无第三方包**

## 1. 安装与自检

```bash
python3 /skills/weekly-skill/scripts/precheck.py           # < 1 s，安装自检 + 常量漂移
python3 /skills/weekly-skill/tests/run_tests.py            # 示例期望 + 不变量
python3 /skills/weekly-skill/scripts/self_test.py          # 10 组行为自检
python3 /skills/weekly-skill/tests/case_shape_matrix.py    # 10 种输入形态
python3 /skills/weekly-skill/tests/validate_package.py     # 包体与 MANIFEST 审计
```

全部为**顾问层**，任何入口 `exit 0`；`FAIL` / `WARN` 是诊断信息，不是拒答。

## 2. 输入

`/input/case.json`、`/input/task.md`，以及它们指名的材料（`.csv/.tsv/.txt`）。
支持的输入块（同义词搜索，pointer 会记录在 `evidence/inventory.json`）：

```jsonc
{
  "case_id": "...",
  "output_contract": {"<field>": "<declared type>", ...},   // 也可在 task.md 的 JSON 区块里
  "data_dictionary": {"<raw column>": {"type": "number|text|datetime|boolean",
                                       "role": "primary_key|context|substance|unit|value",
                                       "unit": "mg/L", "canonical_unit": "mg/L",
                                       "metric": "nitrate", "min_allowed": 0,
                                       "max_allowed": 50, "invalid_sentinels": [-999],
                                       "allowed_values": "detection",
                                       "date_format": "%Y-%m-%d",
                                       "decimal_separator": ".", "thousands_separator": " "}},
  "metric_units": {"nitrate": "mg/L"},          // metric → canonical unit
  "unit_rules": {"decimal_separator": ".",
                 "numeric_regions": {"decimal_comma_allowed": true},
                 "conversions": [{"metric": "nitrate", "from": "µg/mL", "to": "mg/L", "factor": 1.0}]},
  "qc_rules": {"nitrate": {"min": 0, "max": 50}},
  "row_identity": ["record_id"],
  "context_fields": ["paper", "sample_id", "matrix", "condition"],
  "cleaning_workorder": ["1. ...", "2. ..."],
  "files": ["materials/extractions.csv"]
}
```

`records` / `rows` / `tables` / `data` / `observations` 里的 JSON 行数组同样支持；
没有字典、没有单位规则、没有契约也能跑（各自记一条披露）。

## 3. 调用

```bash
CLEAN=/skills/weekly-skill/scripts/lit_clean.py
mkdir -p /app/work/cleaning /app/output

python3 "$CLEAN" inspect  --input /input
python3 "$CLEAN" prepare  --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" finalize --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" validate --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" report   --output /app/output
```

`prepare` 先把 `/app/output/result.json` 落盘，再逐步补全；每个子命令都打印回执
（`case_id`、`status`、契约形态与 kpis）。

可选人工输入 `/app/work/cleaning/decisions.json`（`prepare` 会写模板）：

```json
{"duplicate_keep": "first_occurrence",
 "unit_targets": {"nitrate_mgL": "mg/L"},
 "row_identity": "record_id",
 "context_fields": ["paper", "sample_id", "matrix", "condition"]}
```

`missing_policy` / `outlier_policy` 不接受 `impute` / `drop`：请求插补会被记成
`IMPUTATION_NOT_PERFORMED` 并改用 `mark_only`，值仍留空。

## 4. 输出

| 文件（在 `--output` 下） | 内容 |
|---|---|
| `result.json` | 适配案例契约的主结果（契约字段 + 12 个题面最小字段 + 2 个运行元数据键） |
| `cleaned_table.json` | 分析就绪表（含 `_` 机器元数据：`_raw`/`_kinds`/`_units`/`_flags`/`_provenance`/`_locator`） |
| `cleaned_table_simplified.json` | 只有 canonical 字段与值的可直接统计表（缺值留空） |
| `cleaned_records_long.json` | 逐输入行的长表（每行一个指标） |
| `field_report.json` | 逐字段 present/missing/censored/range/unparseable/out_of_range/converted/unchanged |
| `cleaning_log.json` | 每条操作（含字段映射、上下文、判定键、去重、冲突） |
| `unit_conversions.json` | 每次换算：原值/原单位/目标单位/因子/偏移/公式/精度/`exact` |
| `duplicates.json` | 判定键、合并建议、冲突字段、重复实验候选、容差 |
| `manual_review.json` | 工具不敢确认的值（单列，带 rule id 与原因） |
| `unmapped_fields.json` | 未映射列清单（保留原名 + 依据） |
| `issues.json` | 缺陷、严重度、decision、`basis{field, offending value, limit}`、locator |
| `contract_mapping.json` | 契约字段路由、补齐清单、无法推导清单 |
| `evidence/` | `inventory`、`raw_snapshot`、`field_map`、`provenance`、`unchanged_copy_proofs`、`uncertainties`、`validation.json` |
| `REPORT.md` / `EVIDENCE_BRIEF.md` | 人可读运行报告 / 给复核人的证据摘要 |
| `MANIFEST.json` | 每个产物 SHA-256 与字节数 |

`/app/work/cleaning/` 另外留 `ledger.json`、`EVIDENCE_BRIEF.md`、`decisions.json`、
`validation.json`。

字段级细节、契约路由与状态语义：`OUTPUT_CONTRACT.md`。

## 5. 适用场景

- 不同论文/抽取工具给出的列名、单位、数字格式不一致，需要统一到同一字段名/单位/类型；
- 有重复抽取、缺失、哨兵、截尾、未检出、区间值、未知单位；
- 需要“每个被改动的值都能沿规则编号回到输入行”，并单独列出不敢确认的值；
- 需要一份可直接统计的数据表 + 变更记录 + 待人工确认清单，而不是一段单位换算脚本。

**不适用**：文献检索/排序、全文翻译润色、统计推断、插补、代写结论、替作者裁决科学争议。

## 6. 限制

- 同义词表保守：只有发布断言能合并物质；`nitrate` 与 `nitrate-N` **永不合并**。
- 数字/单位识别是正规式 + 结构化解析，限常见中英文写法；非常规写法会让该格弃权
  （可见于 `unclear` 与待确认清单），而不是被猜出来。
- 没有上下文列时不进行跨行冲突/重复裁决（否则会伪造冲突），记 `context_absent`。
- 不插补、不取均值、不覆盖任何原始值。
- 资源：3× 随包示例（153 行 / 4 文件）实测总 0.47 s、单次最大 0.16 s、
  峰值子进程 RSS 24.2 MiB。
- 包体：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、合计 ≤2 MB、无符号链接、
  无 `.jsonl/.ndjson/.sha256`。

## 7. 失败与恢复

| 情况 | 现象 | 恢复 |
|---|---|---|
| `precheck.py` FAIL | 缺文件或常量漂移（`policy` 与 `lit_policy.MIRROR` 计数不符） | 改 `resources/cleaning-policy.json` 或同步镜像计数 |
| 未映射列太多 | `notes` 出现 `unmapped_field_ratio=…`，`unmapped_fields` 很长 | 在案例字典里声明这些列，或在 policy 里加同义词（单一常量源） |
| 单位大量不支持 | `issues` 里成片 `unit_unsupported` | 案例加 `metric_units` / `unit_rules.conversions`，或在 `unit_symbols` 里补符号 |
| 冲突偏多 | `manual_review` 里 `scientific_conflict` 多 | 检查 `context_fields` 是否过粗（把 sample/条件分开），或调 `scientific_conflict_rel_tol` |
| 结果与上次不一致 | `validate` 的 `deterministic_rerun` WARN | 检查是否有随机/时钟/绝对路径进入产物 |
| 契约字段为空 | `status=partial` 且 `UNMAPPED_REQUIRED_FIELD` | 按 `contract_mapping.json` 看该字段的声明类型；补路由别名或在案例里改声明 |

## 8. 复用（换成自己的数据）

1. 把 `resources/cleaning-policy.json` 的 `field_synonyms` 换成你自己指标的 canonical 名、
   类型、canonical unit 与同义词；
2. 需要新单位时加进 `unit_symbols` / `affine_units` / `explicit_unit_conversions`
   （每条显式规则都写 `applies_when` 与 `assumes`）；
3. 需要新的“永不合并”基准对时加进 `non_equivalent_substances`；
4. 列身份/上下文列名加进 `row_identity_names` / `context_field_names` /
   `non_metric_field_names`；
5. 改完跑 `precheck.py`（报漂移）+ `self_test.py` + `tests/run_tests.py`；
6. `tests/case_shape_matrix.py` 会用 10 种合成形态验证你的改动不会崩。

## 9. 文件清单

`SKILL.md`、`OUTPUT_CONTRACT.md`、`README.md`、`SUBMISSION.md`、`VALIDATION.md`、
`GITHUB_URL.txt`、`MANIFEST.txt`、`resources/*`（policy JSON + 4 份说明，含严重度矩阵）、
`scripts/*`（9 个引擎/工具 + 4 个顾问脚本）、`tests/*`（3 个套件）、
`examples/example-case/EX01…EX03`（合成案例 + 共享期望 + 标明为示例的两臂输出）、`examples/README.md`（含最小调用示例）。
