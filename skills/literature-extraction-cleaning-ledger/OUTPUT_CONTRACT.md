# 输出契约与字段路由（output contract）

案例自己的 `output_contract` 拥有最高优先级；本文件描述本 Skill 的产物、字段路由与
状态语义。权威常量在 `resources/cleaning-policy.json`（其中
`statement_minimum_fields` 是题面自己要求的最小字段集）。

## 1. `result.json`

- 保留**精确的 `case_id`**（案例声明的那个字段名）；
- 保留契约声明的**每一个字段名与类型**（不改名、不改类型）；
- 额外补齐 `statement_minimum_fields`（13 个），并把补齐的字段名写进
  `contract_conformance.extended_fields` 与 `contract_mapping.json`；
- 只有两个运行元数据键恒定存在：`contract_conformance`（形态/pointer/声明字段/
  补齐清单/无法推导清单/best-effort 清单/`status_reason`）与 `status_reason`。
  **没有其他未公开的额外顶层键。**

声明为 `string` 但无法路由的字段 → 事实性叙述 + `BEST_EFFORT_FIELD`；
`array` → `[]`；`object` → `{}`；无法推导的 `number`/`integer`/`boolean` → `null` +
`UNMAPPED_REQUIRED_FIELD`（status 降为 `partial`）。**绝不为了填字段编造科学内容。**

### 1.1 字段路由（按名字归一化后匹配，最具体优先）

| route | 命中的声明字段名（示例） |
|---|---|
| `case_id` | `case_id`, `id`, `caseid` |
| `cleaned_table` | `cleaned_table`, `standardized_records`, `standardised_table`, `clean_table`, `result_records`, `data_table`, `table`, `records`, `rows`, `清洁表`, `规范化表`, `数据表` |
| `simplified_records` | `simplified_records`, `simplified_table`, `analysis_table`, `可统计表`, `简化表` |
| `field_report` | `field_report`, `field_quality`, `quality_report`, `field_summary` |
| `cleaning_log` | `cleaning_log`, `change_log`, `changes`, `row_level_changes`, `变更记录`, `清洗记录` |
| `unit_conversions` | `unit_conversions`, `conversion_log`, `unit_changes`, `单位换算` |
| `duplicates` | `duplicates`, `duplicate_report`, `dedup`, `merge_suggestions`, `重复` |
| `duplicate_record_groups` / `duplicate_experiments` | 同名键 |
| `scientific_conflicts` | `scientific_conflicts`, `conflicts`, `科学冲突` |
| `issues` | `issues`, `anomalies`, `problems`, `flags`, `exceptions`, `异常`, `问题` |
| `manual_review` / `review_queue` | `manual_review`, `review_queue`, `pending_confirmation`, `待确认`, `人工确认清单` |
| `provenance` | `provenance`, `trace`, `source_trace`, `provenance_log`, `溯源` |
| `unchanged_copy_proofs` | `unchanged_copy_proofs`, `unchanged_proofs`, `unchanged_rows`, `未变证明` |
| `unmapped_fields` | `unmapped_fields`, `unmapped`, `unmapped_columns`, `未映射字段清单` |
| `field_map` | `field_map`, `field_mapping`, `mapping_report`, `字段映射` |
| `storage_faults` | `storage_faults`, `format_faults`, `存储误差` |
| `evidence` | `evidence`, `sources`, `evidence_and_boundaries`, `boundaries`, `evidence_locators`, `证据`, `依据` |
| `uncertainties` | `uncertainties`, `uncertainty`, `unknowns`, `not_reported`, `不确定` |
| `not_reported` | `not_reported`, `absence_report`, `未报告` |
| `status` | `status`, `run_status`, `result_status`, `状态` |
| `notes` | `notes`, `summary`, `narrative`, `report`, `说明` |
| `coverage` / `severity_counts` / `finding_index` / `policy_version` | 同名键 |

契约整块缺失（也没有 `task.md` JSON 区块）时，按上面的标准字段集输出，并在 `notes`
与 `contract_conformance` 声明“契约缺失”。

## 2. 行形状

```json
{
  "_row_id": "S-03", "_table": "extractions.csv::nitrate_mgL",
  "_source": "materials/extractions.csv", "_source_row": 3,
  "_row_identity_source": "declared",
  "_context_key": "condition=control|matrix=water|paper=smith2019|sample_id=s_03",
  "_substance": "nitrate",
  "_changed": true,
  "_locator": {"page": "4", "table": "...", "source": "...", "source_row": 3},
  "_kinds": {"nitrate_mgL": "number"},
  "_units": {"nitrate_mgL": "µg/mL"},
  "_flags": {"nitrate_mgL": []},
  "_raw": {"nitrate_mgL": "10.2 Âµg/mL"},
  "_provenance": {"nitrate_mgL": [
    {"rule_id": "R02", "op": "storage_repair", "raw_value": "10.2 Âµg/mL",
     "result": 10.2, "note": "mojibake_repaired", "locator": {...}},
    {"rule_id": "R13", "op": "unit_convert", "from_unit": "µg/mL", "to_unit": "mg/L",
     "factor": 1.0, "offset": 0.0, "formula": "10.2 × (0.001 / 0.001) = 10.2 × 1",
     "result": 10.2, "exact": true, "decimals": 1,
     "basis": {"field": "unit_rule", "offending_value": "µg/mL", "limit": "canonical_unit=mg/L"}}]},
  "_bounds_or_interval": {"nitrate_mgL": {"kind": "range", "raw": "10–20 mg/L",
                                          "bounds": [10, 20], "unit": "mg/L"}},
  "nitrate_mgL": 10.2
}
```

- `_` 前缀键是机器元数据；无前缀键是规范化后的值（缺失/截尾/未检出为 `null`）。
- 未变行没有 `_provenance`，但有
  `_unchanged_copy_proof: {row_id, sha256_of_canonical_raw_row, field_count, changed:false}`。
- 长表 pivot 出的宽表行有 `_merged_from` / `_merged_tables`（同一上下文键来自哪些行）。
- 没有上下文列的行 `_context_key` 为空，且进入 `context_absent` 披露。

## 3. 操作词表（`cleaning_log`）

`storage_repair`、`mark_missing`、`mark_not_detected`、`mark_invalid_sentinel`、
`censored_marked`、`range_preserved`、`prefix_fold`、`unit_convert`、
`unit_conversion_refused`、`canonicalise_category`、`unknown_category`、
`note_decimal_ambiguity`、`note_date_ambiguity`、`flag_unparseable`、
`deduplicate_group`，以及字段/上下文/判定键记账项。

每条都带：`rule_id`、`row_id`、`field`、`raw_value`、`result`、`basis`
（`{field, offending_value, limit}`）、`locator`；换算项另带 `from_unit`/`to_unit`/
`factor`/`offset`/`formula`/`decimals`/`exact`。

## 4. `field_report` 条目

```json
{"field": "nitrate_mgL", "table": "extractions.csv::nitrate_mgL", "n_rows": 17,
 "n_present": 12, "n_missing": 0, "n_not_detected": 1, "n_invalid_sentinel": 1,
 "n_censored": 2, "n_range": 1, "n_unparseable": 2, "n_out_of_range": 0,
 "n_unit_converted": 2, "n_unchanged": 6, "n_unclear": 1}
```

## 5. `duplicates.json`

```json
{"record_groups": [{"group_id": "DUP-…", "kind": "duplicate_record",
                    "context_key": "…", "substance": "nitrate",
                    "rows": ["…#E-007", "…#E-008"], "keeper": "…#E-007",
                    "keep_rule": "first_occurrence", "conflicting_fields": [],
                    "basis": {"decision_key": "…",
                              "segments": ["canonical_substance",
                                           "canonical_field values",
                                           "context_key",
                                           "unit-normalised values"]},
                    "rule_id": "R19"}],
 "suggestions": [{"group_id": "DUP-…", "action": "merge", "keep": "…",
                  "drop": ["…"], "reason": "判定键完全相同", "rule_id": "R19"}],
 "experiment_candidates": [{"kind": "duplicate_experiment_candidate",
                            "substance": "…", "context_key": "…", "field": "…",
                            "rows": ["…"], "pairs": [{"abs_diff": 0, …}],
                            "decision": "compatible_within_tolerance",
                            "rule_id": "R19"}],
 "manual_review": [...],
 "tolerance": {"scientific_conflict_rel_tol": 0.05,
               "scientific_conflict_abs_tol": 0.0,
               "interval_overlap_is_compatible": true}}
```

## 6. `manual_review.json` 的 kind 词表

`unclear_value`、`unit_conversion_unsupported`、`unknown_category`、
`analyte_basis_not_merged`、`scientific_conflict`、`duplicate_conflict`、
`row_identity_reused`、`duplicate_experiment_candidate`、`context_absent`、
`unmapped_field`。每条带 `rule_id`、`decision`、`reason`（中文原因）以及定位信息。

## 7. `evidence/`

| 文件 | 内容 |
|---|---|
| `inventory.json` | 输入清点（表/列/行/存储误差/notes）、各输入块的 pointer、数值区域、QC 规则与清洗要求、`case_id` 来源 |
| `raw_snapshot.json` | **未改动**的原始行（逐文件） |
| `field_map.json` | 每列的 canonical 名、单位、类型、来源与依据、decision |
| `provenance.json` | 价值改写类操作（去掉纯去重记账项） |
| `unchanged_copy_proofs.json` | 未变行证明（可重算 SHA-256） |
| `uncertainties.json` | 分级弃权汇总（kind/decision/subject/reason/rule_id） |
| `validation.json` | `lit_clean.py validate` 写出的独立回读结果（advisory） |

`result.json` 里的 `evidence` 块还包含：`locators`（逐行定位）、`formulas`（换算公式）、
`source_locator_fields`、`severity_counts`、`severity_weights`、`finding_index`、
`issue_counts_by_defect`、`issues_summary`（id/缺陷类/严重度/decision/字段/规则）。

## 8. 状态语义（剪枝模型）

- `complete` — 契约声明的每个字段都由本次运行的内容填充。检测到并已记录的注意项
  （歧义、不可解析格、缺字典、无单位规则、单位不支持、无法执行的指令）写进 `issues`，
  属**披露**，不降级。
- `partial` — 某个声明字段确实无法推导（`UNMAPPED_REQUIRED_FIELD`），或可读案例里
  定位不到任何数据表。
- `unable_to_determine` — 材料不足以给出账本内容（输出空账本 + 明确限制说明）。
- `failed` — 完全不可读；契约按空值输出并附限制说明。

`status_reason` 用一句话说明属于哪一种（也写进 `REPORT.md` / `evidence/inventory.json`）。
