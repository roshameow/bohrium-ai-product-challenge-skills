# 字段字典与同义词策略（field dictionary）

本文件的权威副本是 `resources/cleaning-policy.json` 的 `field_synonyms`、
`substance_synonyms`、`non_equivalent_substances`、`allowed_value_sets`、
`row_identity_names`、`context_field_names`、`substance_field_names`、
`non_metric_field_names`。此处说明**策略**与用法；数字以 JSON 为准。

## 1. canonical 字段名的构造

```
canonical_field = slug(canonical_base) [+ "_" + unit_token(canonical_unit)]
```

- `slug`：NFKC → 小写 → 分隔符（空白、`-`、`.`、`/`、`|`、`:`、`,`、`;`、括号）折成 `_`。
- `unit_token`：`mg/L` → `mgL`；`µS/cm` → `uScm`；`degC` → `degC`；无量纲则省略。
- 例：`nitrate` + `mg/L` → `nitrate_mgL`；`phosphate_phosphorus` + `mg/L` →
  `phosphate_phosphorus_mgL`；`ph`（无量纲）→ `ph`。

**同一指标永远落到同一字段名**：长表（分析物列 + 数值列 + 单位列）会被按指标拆成多个
canonical 字段，再把共享同一上下文键的行 pivot 成固定 schema 的宽表。

## 2. 列名映射优先级（R04/R05）

1. **案例字典**（`data_dictionary` / `field_dictionary` / `dictionary` / `fields` /
   `schema` / `columns` / `variables`）：字典条目最权威；字典声明的 `canonical_unit`
   覆盖从列名里解析出的单位；字典的 `role`（`primary_key` / `context` / `substance` /
   `unit` / `value`）参与行身份、上下文与指标判定。
2. **发布同义词表**（34 个 canonical 条目，覆盖 nitrate / nitrite / ammonium / phosphate /
   sulfate / chloride / DO / turbidity / pH / temperature / pressure / conductivity /
   salinity / concentration / dose / mass / volume / length / duration / rate /
   percentage / fraction / count / detection / sex + 元数据列）。
3. **原名保留**：都不命中时 `canonical = slug(原列名)`，进 `unmapped_fields`，
   记 `field_unmapped`（S3）并列入待确认清单。**不猜语义。**

冲突处置：一列命中多个 canonical → `mapping_ambiguous`（不自动选择）；两列映射到同一
canonical → 保留两列并记 `mapping_ambiguous`。

## 3. 字段名内嵌单位的切分

| 写法 | 结果 |
|---|---|
| `nitrate_mgL` | base `nitrate`，unit `mg/L` |
| `Nitrate_mg/L` | base `Nitrate`，unit `mg/L`（`_` 分隔） |
| `NO3 (mg/L)`、`Turbidity [NTU]` | 括号/方括号内为单位 |
| `Phosphate (as P) [mg/L]` | 括号内是基准说明（不是单位），方括号内才是单位 |
| `temperature_degC` | base `temperature`，unit `degC` |
| `mg L-1` / `mgL` / `uScm` 前缀/紧凑写法 | 见 `resources/unit-table.md` 的紧凑约定 |
| `record_id` / `unit` / `replicates` | **不切分**（末尾字母不是单位；见下） |

**反例保护（真实修过的 bug）**：`record_id` 曾被读成 base `recor` + unit `d`（因为 `d`
是天），`unit` 被读成 `uni` + `t`（吨），`replicates` 被读成 `replicate` + `s`（秒），
于是行身份列被误当上下文列、`replicates` 进了冲突比较。修法是：无分隔符的紧凑路径要求
候选单位串**至少两个字符**，且括号/空格路径拒绝英文虚词（`as/of/to/and/…`，除非它本身
就是发布的单位符号）与非法字符。判断列是否“测量指标”由
`non_metric_field_names`（44 个定位/计数/文本列名）与字典 role 共同决定。

## 4. 允许值集合（R15）

| set id | 成员 | 说明 |
|---|---|---|
| `boolean` | `true` / `false` | 归一 `yes/t/1/是`、`no/f/0/否` |
| `detection` | `detected` / `not_detected` | 归一 `detected`、`notdetected`、`未检出` |
| `sex` | `male` / `female` | 归一大小写与空白 |

集合外取值 → `unknown_category`（保留原值，不改写）并进待确认清单。**不硬塞**。

## 5. 物质同义词（保守，R16）

| canonical | 断言 id | 可合并的写法 |
|---|---|---|
| `nitrate` | SYN-S01 | `no3`, `no3-`, `nitrate ion`, `硝酸盐` |
| `nitrite` | SYN-S02 | `no2`, `no2-`, `亚硝酸盐` |
| `ammonium` | SYN-S03 | `nh4`, `nh4+`, `铵盐` |
| `phosphate` | SYN-S04 | `po4`, `po4 3-`, `磷酸盐` |
| `dissolved_oxygen` | SYN-S05 | `do`, `o2`, `溶解氧` |
| `nitrate_nitrogen` | SYN-S06 | `nitrate-n`, `no3-n`, `nitrate_n`, `nitrate (as n)` |
| `phosphate_phosphorus` | SYN-S07 | `phosphate-p`, `po4-p`, `phosphate_p`, `phosphate (as p)` |
| `ammonium_nitrogen` | SYN-S08 | `ammonium-n`, `nh4-n`, `ammonium_n`, `ammonium (as n)` |

### 5.1 永不合并的基准对（`non_equivalent_substances`）

| a | b | 原因 |
|---|---|---|
| `nitrate` | `nitrate_nitrogen` | 分析基准不同：NO3⁻ 离子式 vs NO3-N 氮基准 |
| `ammonium` | `ammonium_nitrogen` | NH4⁺ vs NH4-N |
| `phosphate` | `phosphate_phosphorus` | PO4³⁻ vs PO4-P |
| `nitrate` | `nitrite` | 不同物质：NO3⁻ vs NO2⁻ |
| `total_n` | `nitrate` | 总量指标 vs 单一形态 |
| `toc` | `doc` | 总量指标 vs 溶解态指标 |

命中“永不合并”的行会进入待确认清单（`analyte_basis_not_merged`），并把
`not_merged_with` 与原因写清。**把 nitrate 与 nitrate-N 合成一条是本课题点名的失败模式。**

## 6. 身份列与上下文列

| 角色 | 识别方式 | 用途 |
|---|---|---|
| 行身份 | 字典 `role=primary_key` / `row_identity` 声明 / 发布名 `row_id, record_id, entry_id, extraction_id, sample_id, id, uid, key` | `_row_id`；不参与内容签名（因此“换编号的重复行”仍可识别） |
| 上下文 | 字典 `role=context` / `context_fields` 声明 / 发布名 `experiment, condition, treatment, group, arm, source, study, paper, doi, site, station, timepoint, dose_level, batch, strain, species, matrix, medium, method, assay, replicate, run` | 构成 `context_key`；**不同上下文绝不合并、不比较** |
| 分析物 | 字典 `role=substance` / 发布名 `analyte, substance, compound, chemical, determinand, metric_name, variable, measure, parameter` | canonical_substance；**不是**上下文 |
| 单位列 | 字典 `role=unit` / 发布名 `unit, units, unit_raw, unit_string, unit_text` | 长表里作为该行数值的单位 |
| 数值列 | 字典 `role=value` / 发布名 `value, measure, measurement, result, reading, value_raw` | 长表里的取值 |

## 7. 不参与冲突裁决的列（`non_metric_field_names`，44 个）

`page, page_number, line, line_number, paragraph, paragraph_number, section, figure, fig,
table_id, table_number, plates, well, replicates, replicate, n, n_replicates, n_samples,
n_observations, count_of_replicates, record_id, row_id, entry_id, extraction_id, uid, key,
note, notes, remark, comment, unit, units, unit_raw, unit_string, method, assay,
instrument, device, reference, citation, doi, year, quality, flags`

理由：它们是定位、计数或自由文本，**不是测量值**。把它们纳入冲突裁决会立刻产生假冲突
（真实修过：`page` 3 vs 5、`replicates` 3 vs 3 曾被报成冲突/重复实验候选）。
