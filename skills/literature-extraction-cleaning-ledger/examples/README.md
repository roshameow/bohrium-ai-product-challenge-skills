# examples/ — 随包合成示例（examples only）

> 这里的三个案例、期望与两臂输出**全部是作者自编的合成夹具**。
> 它们不是组织方正式案例，不是官方答案，也不是正式测试输出；
> 平台会用自己固定的 3 个真实案例运行 Skill。

## 目录

```
examples/
└── example-case/
    ├── EX01/  long 形态 + 密集脏数据（BOM/mojibake/缺失/哨兵/截尾/区间/逗号/科学计数/
    │         未知单位/精确重复/同采样冲突）
    │   ├── case.json  task.md  materials/extractions.csv
    │   ├── expected/expectations.json       # 手写期望：具体单元格 + 不变量
    │   └── illustrative/result-skill.json   # 加载 Skill 后的**真实**引擎输出（示例）
    │       illustrative/result-baseline.json# 基础 Agent 路径的确定性复现（示例）
    │       illustrative/NOTICE.md
    ├── EX02/  没有字段字典、有未映射列与缺值（分级弃权是重点）
    └── EX03/  列名同义（Nitrate_mg/L / Phosphate (as P) [mg/L] / temperature_degC）、
               复合单位、科学计数、两个 condition、复用行身份
```

## 怎么用

```bash
# 直接跑一个示例（当作就是 /input）
python3 scripts/lit_clean.py inspect  --input examples/example-case/EX01
python3 scripts/lit_clean.py prepare  --input examples/example-case/EX01 \
        --work /tmp/w --output /tmp/o
python3 tests/run_tests.py            # 用 expected/expectations.json 校验三个示例
```

`expected/expectations.json` 是**手写**的，不是从引擎输出反向生成的：
它列出具体单元格应有的值（如 `S-03` 的 `nitrate_mgL = 10.2`、`S-09` 的
`[10, 20]`、`S-04` 的 `null`）以及不变量（至少 1 个科学冲突、至少 1 组重复记录、
至少 1 次单位换算、`nitrate_mgL` 与 `nitrate_nitrogen_mgL` 必须同时存在且不合并、
缺失字段不得被插补、必须存在 `unchanged_copy_proof`、两个 condition 不得被合并）。

## 两臂对照（示意，非平台评分）

`scripts/ab_harness.py` 用**公开的机械口径**给两臂打分（口径写在脚本的 `RUBRIC` 与
`criteria` 里）：arm A（`result-baseline.json`，只删掉完全相同的重复行、单元格原样）
与 arm B（`result-skill.json`，本 Skill 的真实输出）。三个示例的平均分是
**3.46 → 78.14**（满分 100，另有 GitHub 公开链接 5 分），逐判据结果可查
`python3 scripts/ab_harness.py --json`。

**口径限制**：这是**结构级**示意分，衡量的是“该有的字段、证据、判定键与溯源是否存在”，
不衡量官方案例上的科学正确性。平台会用同一固定案例对两臂各跑三次，那才是真分数。

## 最小调用示例（示意，非正式案例结果）

> 本节是**示例**：输入是作者自编的合成数据，输出是**示意**输出，既不是组织方正式案例，
> 也不是官方答案。完整复跑命令见 `tests/run_tests.py` 与 `examples/example-case/`。

### 输入

`/input/case.json`

```json
{
  "case_id": "demo-litre-0001",
  "output_contract": {
    "case_id": "string",
    "cleaned_table": "array",
    "unit_conversions": "array",
    "manual_review": "array",
    "evidence": "object",
    "status": "string"
  },
  "data_dictionary": {
    "record_id": {"type": "text", "role": "primary_key"},
    "paper": {"type": "text", "role": "context"},
    "sample_id": {"type": "text", "role": "context"},
    "analyte": {"type": "text", "role": "substance"},
    "value": {"type": "number", "role": "value", "unit_column": "unit"},
    "unit": {"type": "text", "role": "unit"}
  },
  "metric_units": {"nitrate": "mg/L"},
  "unit_rules": {"decimal_separator": ".",
                 "numeric_regions": {"decimal_comma_allowed": true}},
  "row_identity": ["record_id"],
  "context_fields": ["paper", "sample_id"],
  "files": ["materials/demo.csv"]
}
```

`/input/materials/demo.csv`

```csv
record_id,paper,sample_id,analyte,value,unit
R-1,P-2019,S-01,nitrate,12.5,mg/L
R-2,P-2019,S-02,nitrate,"14,5",mg/L
R-3,P-2019,S-03,nitrate,<0.01,mg/L
R-4,P-2019,S-04,nitrate,-999,mg/L
R-5,P-2019,S-05,nitrate,8.0,furlongs
R-6,P-2019,S-01,nitrate,1.2E2,mg/L
R-1,P-2019,S-01,nitrate,12.5,mg/L
```

### 调用

```bash
CLEAN=/skills/weekly-skill/scripts/lit_clean.py
mkdir -p /app/work/cleaning /app/output
python3 "$CLEAN" inspect  --input /input
python3 "$CLEAN" prepare  --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" finalize --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" validate --input /input --work /app/work/cleaning --output /app/output
```

### 示意输出（节选，值与本示例的合成数据对应）

`/app/output/result.json`（只列契约声明的字段；实际运行时还会按公开常量
`statement_minimum_fields` 补齐另外 13 个题面要求字段，并在
`contract_conformance.extended_fields` 列出它们）

```json
{
  "case_id": "demo-litre-0001",
  "cleaned_table": [
    {"_row_id": "R-1", "_context_key": "paper=p_2019|sample_id=s_01",
     "_changed": true, "_kinds": {"nitrate_mgL": "number"},
     "_raw": {"nitrate_mgL": "12.5 mg/L"}, "nitrate_mgL": 12.5},
    {"_row_id": "R-2", "_changed": true, "_kinds": {"nitrate_mgL": "number"},
     "_raw": {"nitrate_mgL": "14,5 mg/L"}, "nitrate_mgL": 14.5},
    {"_row_id": "R-3", "_changed": true, "_kinds": {"nitrate_mgL": "below_lod"},
     "_raw": {"nitrate_mgL": "<0.01 mg/L"},
     "_bounds_or_interval": {"nitrate_mgL": {"kind": "below_lod",
       "operator": "<", "bounds": null, "bound": 0.01, "unit": "mg/L"}},
     "nitrate_mgL": null},
    {"_row_id": "R-4", "_changed": true, "_kinds": {"nitrate_mgL": "invalid_sentinel"},
     "_raw": {"nitrate_mgL": "-999 mg/L"}, "nitrate_mgL": null},
    {"_row_id": "R-5", "_changed": true, "_kinds": {"nitrate_mgL": "number"},
     "_flags": {"nitrate_mgL": ["unit_conversion_unsupported"]},
     "_raw": {"nitrate_mgL": "8.0 furlongs"}, "nitrate_mgL": 8.0},
    {"_row_id": "R-6", "_changed": true, "_kinds": {"nitrate_mgL": "number"},
     "_raw": {"nitrate_mgL": "1.2E2 mg/L"}, "nitrate_mgL": 120}
  ],
  "unit_conversions": [],
  "manual_review": [
    {"kind": "scientific_conflict", "row_ids": ["…::nitrate_mgL#R-1", "…#R-6"],
     "field": "nitrate_mgL", "substance": "nitrate",
     "context_key": "paper=p_2019|sample_id=s_01",
     "pairs": [{"a_value": 12.5, "b_value": 120.0, "rel_diff": 0.896,
                "within_tolerance": false}],
     "reason": "换算到同一单位后仍不相容；未取均值、未覆盖，交人工科学裁决",
     "rule_id": "R20", "decision": "manual_review"},
    {"kind": "unit_conversion_unsupported", "row_id": "…::nitrate_mgL#R-5",
     "field": "nitrate_mgL", "raw": "8.0 furlongs",
     "reason": "单位未知或维度不匹配；保留原值，未猜换算",
     "rule_id": "R14", "decision": "unit_conversion_unsupported"},
    {"kind": "duplicate_record", "group_id": "DUP-…",
     "rows": ["…::nitrate_mgL#R-1", "…::nitrate_mgL#R-1"],
     "reason": "合并建议存在冲突字段；需人工确认后合并",
     "rule_id": "R19", "decision": "manual_review"}
  ],
  "evidence": {
    "inventory": {"case_path": "case.json", "tables": [{"name": "demo.csv",
      "source": "materials/demo.csv", "columns": 6, "rows": 7}]},
    "locators": [{"table": "materials/demo.csv", "source": "materials/demo.csv",
                  "source_row": 1}],
    "formulas": [],
    "severity_counts": {"S1": 1, "S2": 1, "S3": 1},
    "finding_index": 14
  },
  "status": "complete",
  "run_status": "success",
  "contract_conformance": {
    "form": "declared", "pointer": "/output_contract",
    "declared_fields": ["case_id", "cleaned_table", "unit_conversions",
                        "manual_review", "evidence", "status"],
    "extended_fields": ["field_report", "cleaning_log", "duplicates",
                        "unmapped_fields", "issues", "uncertainties",
                        "provenance"],
    "missing": [], "best_effort": [],
    "status_reason": "全部契约字段均可由本次运行推导。"
  }
}
```

> 注：上表把 `R-1` 的两条记录合并成一行（判定键完全相同 → 合并建议）；
> `R-1` 的 `12.5` 与 `R-6` 的 `120` 在同一 `paper+sample_id` 上下文中不相容 →
> `scientific_conflict`（S1），**两个值都保留**；`8.0 furlongs` 的单位无法解析 →
> 保留 `8.0` 并进待确认；`<0.01` 与 `-999` 留空。示意输出中的 `…` 表示被省略的
> 表名前缀；实际产物里是 `materials/demo.csv::nitrate_mgL#R-1` 这样的完整 id。

### 复核这条示意输出

```bash
python3 scripts/result_check.py --result /app/output/result.json --input /input --json
python3 "$CLEAN" report --output /app/output         # 紧凑回执
cat /app/output/EVIDENCE_BRIEF.md                    # 输入清点 / 未映射 / 待确认 / 严重度
```

`result_check.py` 会独立地：从 `_raw` 重推导每个改动、重算未变证明哈希、
核对换算算术（`raw × factor + offset == result`）、核对每条 issue 的严重度等于矩阵单元、
核对 `result.json` 的键集合等于契约字段 + 12 个最小字段 + 2 个运行元数据键。

## 不要把这些当答案

- 预测官方案例的内容或用这里的数值回答正式案例；
- 把 `illustrative/*.json` 直接当作提交结果；
- 在 `case.json` 里塞入正式案例的材料。
