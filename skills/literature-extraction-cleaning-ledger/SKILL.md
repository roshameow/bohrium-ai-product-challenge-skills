---
name: literature-extraction-cleaning-ledger
description: >-
  Clean and standardise a batch of literature-extraction records into an
  analysis-ready table while keeping every rule, raw token, unit conversion and
  decision reproducible. It maps each metric to one canonical field name, type
  and allowed-value set (including compound units, magnitude prefixes and
  interval values), deduplicates by a published, explainable decision key while
  never merging different experiments or different analyte bases, records per-
  operation provenance with a rule id, audits rows that must not change with an
  unchanged-copy proof, grades abstention instead of guessing, and adjudicates
  conflicts only when the evidence allows it. Use for 文献数据清洗, 数据清洗标准化,
  清洗规则库, 字段映射, 单位换算/单位标准化, 复合单位与量级前缀, 区间值, 重复检测,
  同义词归一, 数据质量报告, 异常报告, 可追溯导出, 缺失值处理, 文献抽取数据规整,
  literature data cleaning, extraction-table standardisation, unit normalisation,
  field mapping, deduplication, synonym normalisation, quality report, traceable
  export, data standardisation ledger.
---

# Literature-extraction cleaning & standardisation ledger

Turn a batch of **paper extraction records** into an analysis-ready table plus a
rule/evidence bundle a reviewer can replay cell by cell. The four questions the
task statement asks are answered structurally, not by prose:

| 题面问题 | 本 Skill 的答案 | 机检位置 |
|---|---|---|
| **规得齐** 同一指标统一到同一字段名/类型/允许值集合 | 字典优先 → 发布同义词表 → 诚实保留原名并把未映射字段单列 | `field_map.json`、`unmapped_fields`、`field_report` |
| **换得准** 单位与格式转换保留原值、写出公式与精度，复合单位/量级前缀/区间值不出错 | 结构化单位解析（指数向量 + 前缀因子 + 仿射项），逐操作写 `formula`/`factor`/`decimals`/`exact` | `unit_conversions`、`cleaning_log` |
| **合得对** 按可解释判定键合并，不把不同实验/不同物质错并 | 判定键 =（物质 + 规范化值 + 上下文键 + 单位）；同键才给合并建议；不同上下文/基准一律不合并 | `duplicates`、`manual_review`、`issues` |
| **追得回** 每个改动沿规则编号回到输入行与原文 | 每操作 `{rule_id, row_id, field, raw, result, basis, locator}`；未变行给可重算的 `unchanged_copy_proof` | `provenance`、`unchanged_copy_proofs` |

Anything the tool cannot confirm is an **output** (`unclear` / `not_reported` /
`manual_review`), never a refusal and never a guess.

## Nulls and repeated measurements

Do not interpret every blank canonical value as the same observation. Separate missing entries, non-detections, censoring limits and unresolved decimal formats. A shared central estimate with unequal reported uncertainties does not establish duplication. Preserve unresolved source tokens and compare their evidence before choosing a representative.

## Conditions versus observations

A temperature can be a controlled setpoint or a measured outcome. Honor explicit context fields, including a unique unit-qualified header, before constructing duplicate keys. Never collapse two unit variants when the declaration is ambiguous. Keep incompatible measured values under identical conditions for human review instead of silently adding the measured value itself to the key.

## 交表前先核对三个容易悄悄改掉结论的地方

1. **保留实验身份。** 表头可以匹配别名，条件值不能按表头规则去标点：`-5C` 和 `5C`、`Site-03` 和 `Site 03` 都不是同一个键。先对照原文补齐来源、样品、时间、温度、压力等真正的条件列。缺条件时单列待核，不把多个空值当同一个实验。切勿把重复测量当作重复抽取直接删掉。
2. **用目标单位读回一条记录。** 例如 `1500 µg/L` 变为 `1.5 mg/L`，成表的值和 `_units` 必须一起变；原值和原单位回查转换日志。不能把 1.5 误标为 µg/L。对区间、± 和删失值分别核对上下界与不等号。未知维度不得强转。
3. **从长表回查宽表。** 同条件同指标值冲突时保留各行，不让首行代替全组。用 `_merged_from` 回到 `cleaned_records_long`，逐条核对身份、单位和标志；需要人工判断的重复/冲突在报告中明确列出，不以输出行数减少作为成功依据。

## 用途与适用对象（trigger / does / does not）

**触发（trigger）**：给定一批文献抽取记录（长表或宽表）、字段字典或单位/数字区域
规则、行身份与条件来源上下文，要求产出可统计的数据表 + 变更记录 + 待确认清单时，
加载本 Skill。

**Does.** 读 `/input/case.json`、`/input/task.md` 与它们指名的每个材料；识别长表
（分析物列 + 数值列 + 单位列）并**把每个指标落到同一 canonical 字段**，必要时
pivot 成固定 schema 的宽表；解析数值区域（十进制逗号、空格千分位、科学计数、全角）；
分类缺失/哨兵/截尾/未检出/区间；解析与换算单位（含复合单位与 SI 前缀）；按保守的
同义词表归一物质；构建上下文键与判定键；给出重复记录合并建议并把“重复实验”单列；
用公开的严重度矩阵推导每条缺陷的严重度；输出逐操作溯源与未变行证明；最后**逐字段适配
案例自己的 `output_contract`**。

**Does not.** 不做文献检索、不做翻译润色、不做统计推断或插补、不替作者裁决科学冲突、
不修改任何输入文件、不定量判定“论文结论是否为真”。它**不合并**任何东西：合并只是建议，
真正合并需要人工确认。

**相对已有方案的边界**：通用脚本（`pandas.read_csv` + `drop_duplicates` + 手写乘 1000）
的典型产物是“把列名洗成小写、删掉完全相同的行、单位换算不做记录”，遇到
`1,234` / `10–20` / `<0.01` / `-999` / `as N` / 两个 condition 共用 sample id 时静默
出错；现成的数据清洗库需要人先把 schema 定死，无法把“映射依据、规则编号、未映射清单、
待人工确认”一起交出。本 Skill 补的正是这一层：**规则编号 + 单一常量源 + 判定键 +
推导式严重度 + 分级弃权 + 未变证明**。

## 运行契约（Runtime contract）

| Item | Value |
|---|---|
| Input | `/input/case.json`、`/input/task.md`，以及它们指名的每个材料（`environment/resources.yaml` 若存在） |
| Work area | `/app/work/cleaning`（`ledger.json`、`EVIDENCE_BRIEF.md`、`decisions.json`） |
| Final artifacts | `/app/output`（`result.json` + 逐项 JSON + `evidence/`） |
| Mounted Skill | `/skills/weekly-skill` |
| Entry point | `/skills/weekly-skill/scripts/lit_clean.py` |
| Dependencies | Python 3.9+ **标准库即可**（无 numpy/pandas/scipy；无网络） |
| Determinism | 同一输入 + 同一 `decisions.json` ⇒ **逐字节一致**的 `result.json` |

**读真实文件，不要按文件名或标签猜内容。** 实际输入文件和原论文是事实依据；不依据错误的
领域标签补造数据。模型/来源/版本/运行时间/预算与真实轨迹由平台记录；本 Skill **从不编造**
基准分数。

```bash
mkdir -p /app/work/cleaning /app/output
CLEAN=/skills/weekly-skill/scripts/lit_clean.py

python3 "$CLEAN" inspect  --input /input                 # 只读：清点输入与契约形态
python3 "$CLEAN" prepare  --input /input --work /app/work/cleaning --output /app/output
# 可选：Agent 只按案例字典/任务要求修改 /app/work/cleaning/decisions.json
python3 "$CLEAN" finalize --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" validate --input /input --work /app/work/cleaning --output /app/output
python3 "$CLEAN" report   --output /app/output
```

**先落盘。** `prepare` 在任何展开解析之前就把带精确 `case_id` 与契约字段的
`/app/output/result.json` 写出来，之后每次都覆盖为更完整的结果；中途中断也留有诚实产物。

三个固定案例、每条件三次重复、64 次模型请求 / 900 秒 / 每次回复 16384 tokens 的预算由
平台记录；本包脚本自身总计 < 1 秒。

## 数据流（十步）

1. **读输入**（`lit_discover`）：`case.json` / `task.md` / 材料；每个输入块记录它被找到的
   JSON pointer；缺失的块记为缺失，绝不推断。
2. **行身份**（R03）：字典 `role=primary_key` 或案例 `row_identity` 优先，否则生成
   `<table>:R<nnnn>`。
3. **字段映射**（R04/R05）：字典 → 发布同义词表 → 原名保留 + 未映射清单；两个来源冲突
   或一列命中多个 canonical 时记 `mapping_ambiguous` 并交人工。
4. **长表展开**（R04）：`分析物列 + 数值列(+单位列)` 的表按指标拆成多个 canonical 字段，
   使同一指标永远落到同一字段名；随后 pivot 成固定 schema 的宽表（缺值留空）。
5. **单元格分类**（R06–R10）：number / range / pm / datetime / boolean / text / missing /
   not_detected / below_lod / over_range / invalid_sentinel / unparseable / unclear_number。
6. **单位解析与换算**（R11–R14）：结构化单位（分子/分母/指数/前缀/仿射），同维度线性换算
   或显式规则（案例规则优先，其次发布表），公式与因子逐条记录；未知单位保留原值。
7. **物质归一（保守）**（R16）：只有发布断言（`basis_id`）能合并；分析基准不同
   （`nitrate` vs `nitrate-N`、`phosphate` vs `phosphate-P`）**永不合并**并单列。
8. **上下文与判定键**（R17/R18）：上下文 =（paper/study/sample/matrix/condition/…）的
   有序归一化元组；判定键 =（canonical_substance, canonical_field, context_key,
   单位规范化值）。没有上下文时**不做跨行比较**（记 `context_absent`）。
9. **重复与冲突**（R19/R20）：判定键完全相同 → 合并建议（保留首个，冲突字段逐条列出）；
   同物质同上下文不同数值且换算后仍不相容 → `scientific_conflict`（两值都保留、
   不取均值）；容差内一致 → “可能是重复实验”候选，仍不自动合并。
10. **严重度、状态、契约适配**（R21–R27）：`severity = severity_matrix[defect_class]
    [criticality]`；输出精确 `case_id` 与契约字段；额外补齐题面要求的字段并公开声明。

## 输入发现（同义词搜索 + pointer）

| 输入 | 搜索的键（最具体优先） |
|---|---|
| 字段字典 | `data_dictionary`、`field_dictionary`、`dictionary`、`fields`、`schema`、`columns`、`variables` |
| 单位/数字区域规则 | `unit_rules`、`numeric_region_rules`、`number_rules`、`unit_conversions`、`conversion_rules`、`units`、`metric_units`（metric→canonical unit） |
| QC/边界 | `qc_rules`、`quality_rules`、`physical_limits`、`bounds`、`metric_rules` |
| 清洗要求 | `cleaning_workorder`、`workorder`、`cleaning_steps`、`instructions`、`steps`、`tasks` |
| 数据 | `tables`、`records`、`rows`、`observations`、`data`、`extractions`、以及 `files` 指名的 `.csv/.tsv/.txt` |
| 行身份 / 上下文 | `row_identity`、`identity`、`primary_key`、`id_field` / `context_fields`、`condition_fields` |
| 输出契约 | `output_contract`、`output_spec`、`result_contract`、`expected_output`、`output_schema`（也支持 `task.md` 里的 JSON 区块） |

## 发布的常量（单一常量源，SKILL.md 全量公开）

**所有阈值与规则只存在于 `resources/cleaning-policy.json`（`single_source_of_constants: true`）**；
脚本里没有第二份阈值，`scripts/precheck.py` 只镜像**计数与键名**以在装载时发现漂移。

| 常量 | 值 |
|---|---|
| `scientific_conflict_rel_tol` | `0.05`（同物质同上下文换算后相对差超过即判冲突） |
| `scientific_conflict_abs_tol` | `0.0` |
| `interval_overlap_is_compatible` | `true`（区间重叠视为相容） |
| `max_decimal_places` | `12`（输出数值的小数位上限，防浮点噪声） |
| `dimension_coverage_floor` | `0.5` |
| `unmapped_field_ratio_warn` | `0.5`（未映射列占比超过即在 notes 披露） |
| `manual_review_severity_floor` | `S3` |
| `resource_guard_multiplier` | `3`（资源守卫 = 3× 随包示例） |
| 预算常量 | `budget_max_model_requests_per_case=64`、`budget_max_case_seconds=900`、`budget_max_response_tokens=16384` |
| 包体常量 | `package_max_files=50`、`package_max_file_bytes=500000`、`package_max_total_bytes=2000000` |
| `statement_minimum_fields` | `cleaned_table, field_report, cleaning_log, unit_conversions, duplicates, unmapped_fields, issues, manual_review, evidence, uncertainties, status, provenance, field_map` |
| `non_metric_field_names` | 44 个定位/计数/文本列名（`page, line, paragraph, section, figure, table_id, replicates, n, record_id, note, remark, unit, method, instrument, reference, doi, year, quality, flags, …`）——它们**不参与**冲突裁决 |
| 规则库 | **27 条**编号规则 R01–R27（含优先级、适用条件、动作、失效情形、冲突顺序） |
| 缺陷类 / 严重度 | **10** 个缺陷类 × 2 档 criticality → S1–S4（权重 8/4/2/1） |
| 判定/状态词表 | 17 个 decision、4 个 status、4 个 run_status（见 policy 的 `decisions`/`statuses`） |
| 单位表 | 63 个单位符号 + 20 个 SI 前后缀 + 3 个仿射温度单位 + 8 条显式换算（各带 `applies_when` 与 `assumes`） |
| 字段同义词 | 34 个 canonical 字段条目 |
| 物质同义词 | 8 条显式断言（`SYN-S01`…）+ 6 对“永不合并”基准对 |

**输出契约与题面冲突时怎么办（公开规则）**：`result.json` 永远保留精确 `case_id` 与案例
契约声明的每个字段（名字与类型都不改），另外**必须**补齐 `statement_minimum_fields`
（题面自己的输出表与六个清洗面要求的 13 个字段），并把补齐的字段名写进
`contract_conformance.extended_fields`。只有两个运行元数据键例外于“不加额外顶层键”：
`contract_conformance` 与 `status_reason`（原因见 `resources/cleaning-protocol.md` §7）。
一个声明为 `string` 但无法路由的字段得到事实性叙述（记 `BEST_EFFORT_FIELD`）；
一个无法推导的 `number` 字段保持 `null` 并记 `UNMAPPED_REQUIRED_FIELD`（status 降为
`partial`）——**绝不为了填字段编造科学内容**。

## 判定 → 状态（弃权是评分输出，不是拒答）

| decision | 何时 | 值 |
|---|---|---|
| `ok` / `unchanged` | 无需改写 | 原值 |
| `normalized` | 大小写/空白/全角归一 | 归一值 |
| `unit_converted` | 同维度或显式规则换算 | 换算值 + 公式 + 因子 |
| `unit_conversion_unsupported` | 未知单位/维度不匹配 | **原值保留**，进待确认 |
| `missing_marked` / `censored_marked` | 缺失/哨兵/截尾/未检出 | **留空**（绝不插补、绝不当 0） |
| `range_preserved` | 区间/± 不确定度 | 两端都保留的区间 |
| `out_of_range_flagged` | 超出字典或 QC 边界 | 原值保留 + 标记 |
| `duplicate_record` | 判定键完全相同 | 合并建议（保留首个） |
| `duplicate_experiment` | 同上下文同指标值一致 | 候选，**不自动合并** |
| `scientific_conflict` | 换算后仍不相容 | **两值都保留**，进待确认 |
| `field_unmapped` / `field_mapping_ambiguous` | 无命中 / 多命中 | 原名保留 / 不自动选择 |
| `unclear` | 小数分隔符、日月顺序等歧义 | 候选读法列出，不猜 |
| `not_reported` | 字典声明但输入未提供 | 明确声明缺失来源 |
| `manual_review` | 工具不确认且影响统计 | 单列，带 rule id 与原因 |

`status ∈ complete / partial / unable_to_determine / failed`。**判定上的不确定不降级整次
运行**：只有“契约字段无法推导”或“定位不到任何数据表”才降 `partial`；只有一个可读案例里
完全没有表才 `failed`。

## 严重度矩阵（推导式，不允许自由设定）

`severity = severity_matrix[defect_class][criticality]`，`criticality ∈ {critical, standard}`。

| defect_class | critical | standard | 说明 |
|---|---|---|---|
| `scientific_conflict` | **S1 致命** | **S2 重大** | 同条件同指标数值冲突 |
| `duplicate_conflict` | S2 | S3 | 同判定键但字段取值不同 |
| `missing_not_marked` | S1 | S3 | 缺失被当成 0/点值 |
| `unit_unsupported` | S2 | S3 | 单位无法换算 |
| `field_unmapped` | S2 | S3 | 字段未映射 |
| `mapping_ambiguous` | S2 | S3 | 多候选/基准不同 |
| `value_unparseable` | S2 | S3 | 声明数值但不可解析 |
| `out_of_range` | S4 建议 | S4 | 越界标记保留 |
| `encoding_repair_failed` | S2 | S3 | 存储修复无法 round-trip |
| `contract_gap` | S2 | S2 | 契约字段无法导出 |

权重 S1=8 / S2=4 / S3=2 / S4=1；`finding_index = Σ weight`（公开给出）。
"审出了多少条"不是质量指标——**判定只由推导出的严重度与覆盖度决定**。

## 输出契约（`result.json` 与随附产物）

`lit_clean.py prepare/finalize --output <dir>` 写出：

| 文件 | 含义 |
|---|---|
| `result.json` | 适配案例契约的主结果（契约字段 + `statement_minimum_fields`） |
| `cleaned_table.json` | 分析就绪的宽表/长表（含 `_` 前缀机器元数据） |
| `cleaned_table_simplified.json` | 只剩 canonical 字段与值的可直接统计表（缺值留空） |
| `cleaned_records_long.json` | 逐输入行的长表（每行一个指标） |
| `field_report.json` | 逐字段 present/missing/censored/range/unparseable/out_of_range/converted/unchanged |
| `cleaning_log.json` | 每条操作（含字段映射、上下文、判定键、去重、冲突） |
| `unit_conversions.json` | 每次换算的 原值/原单位/目标单位/因子/公式/精度/exact |
| `duplicates.json` | 判定键、合并建议、冲突字段、重复实验候选、容差 |
| `manual_review.json` | 工具不敢确认的值（单列，带 rule id 与原因） |
| `unmapped_fields.json` | 未映射列清单（保留原名 + 依据） |
| `issues.json` | 缺陷、严重度、decision、basis{field, offending value, limit}、locator |
| `contract_mapping.json` | 契约字段路由/类型/补齐清单/无法推导清单 |
| `evidence/` | `inventory`（输入清点 + pointer）、`raw_snapshot`、`field_map`、`provenance`、`unchanged_copy_proofs`、`uncertainties` |
| `REPORT.md` / `EVIDENCE_BRIEF.md` | 人可读报告与给复核人的证据摘要 |
| `MANIFEST.json` | 每个产物的 SHA-256 与字节数 |

行形状（`_` 前缀为机器元数据，无前缀键为规范化后的值）：

```json
{"_row_id": "S-03", "_table": "...", "_context_key": "condition=control|...",
 "_changed": true, "_locator": {"page": "4", "source_row": 3},
 "_raw": {"nitrate_mgL": "10.2 µg/mL"}, "_units": {"nitrate_mgL": "µg/mL"},
 "_kinds": {"nitrate_mgL": "number"}, "_flags": {"nitrate_mgL": ["unit_conversion_unsupported"]},
 "_provenance": {"nitrate_mgL": [{"rule_id": "R13", "raw_value": "10.2 µg/mL",
   "from_unit": "µg/mL", "to_unit": "mg/L", "factor": 1.0,
   "formula": "10.2 × (0.001 / 0.001) = 10.2 × 1", "result": 10.2, "exact": true}]},
 "nitrate_mgL": 10.2}
```

未变行给 `_unchanged_copy_proof`：`{row_id, sha256_of_canonical_raw_row, field_count,
changed:false}`，可独立重算。

## `decisions.json`（唯一可选的人工输入）

`prepare` 会写出模板；只有能从案例字典/任务要求证成的值才可修改：

| 键 | 允许值 | 说明 |
|---|---|---|
| `duplicate_keep` | `first_occurrence`（默认）/ `last_occurrence` | 合并建议保留哪一条 |
| `unit_targets` | `{canonical_field: unit}` | 只覆盖该字段的目标单位 |
| `row_identity` | 列名 | 声明行身份列 |
| `context_fields` | 列名列表 | 声明上下文列（越具体越不会错并） |

`missing_policy` 与 `outlier_policy` **不接受** `impute` / `drop`：请求插补会被记录为
`IMPUTATION_NOT_PERFORMED` 并改用 `mark_only`，值仍然留空。

## 异常与失败处理（Failure policy）

| 条件 | 处置 |
|---|---|
| 空输入目录 | `failed`（若连 `case.json` 都没有）/ `partial`（有但不可解析），空契约 + 明确限制说明 |
| `case.json` 不可解析 | 读出可读部分，记 `case_json_invalid`；仍产出可产出的一切 |
| 没有字段字典 | 类型判定退化为自动识别；记 `DICTIONARY_ABSENT`（披露，不降级） |
| 没有单位 | 不换算，原值保留；`canonical_unit_unavailable` 记入 uncertainties |
| 未知单位 / 维度不匹配 | 保留原值与原单位；`unit_conversion_unsupported` + R14 溯源 |
| 缺少上下文列 | **不做**跨行冲突/重复裁决（否则会伪造冲突）；记 `context_absent` |
| 没有行身份声明 | 生成 `<table>:R<nnnn>`，标 `generated` |
| 同一行身份内容不同 | 保留全部 + `duplicate_conflict`(S2) + 待确认 |
| 小数分隔符歧义（`1,234`） | 不猜测：列出两种读法，记 `unclear` + 待确认（除非案例声明了分隔符） |
| 日月顺序歧义 | 按 ISO 读法记录 + `day_month_order_ambiguous` + 待确认 |
| 整列全空 | `missing_rate = 1.0`，不静默删列 |
| 全部数据行不可解析 | 值留空、逐条 `value_unparseable` + 待确认；**不写“数据没问题”** |
| 契约字段无法推导 | `null` + `UNMAPPED_REQUIRED_FIELD`；status `partial`；**不编造** |
| 编码错乱 | 仅修存储层并做数字 round-trip 断言；失败则保留原文并记 `encoding_repair_failed` |
| 重复运行 | 同一输入逐字节一致（见 `scripts/self_test.py` 的 determinism 组） |

## 限制与自查（Limits and self-check）

- 脚本是**顾问层**：任何入口都 `exit 0`，没有 `--strict` 闸门，没有任何能拒绝合法输入的
  阈值。`validate` 的分歧只报告、不强制。
- 同义词表是**保守**的：只有发布断言才能合并物质；`as N` / `as P` 一律不与离子式合并。
  映射不到的列保留原名——**未映射就是诚实输出**，不是骨架。
- 数值区域是正规式法且限中英文数字写法；非常规写法会让该格弃权（可见于 `unclear`
  与待确认清单），而不是被猜出来。
- 单位表覆盖 SI 及其常见文献写法（`mg L-1`、`µg/mL`、`mg dL-1`、`mgm3`、`uS/cm`…）。
  复合单位的分隔约定公开写在 `resources/unit-table.md`：无分隔符的紧凑字母串按字段名
  惯例读作比值（`mgL` = `mg/L`），单一已知符号不改写（`mL` 仍是毫升）。
- 资源守卫：3× 随包示例（153 行 / 4 文件）实测总 0.47 s、单次最大 0.16 s、峰值子进程
  RSS 24.2 MiB（见 `VALIDATION.md`）。
- 包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；
  无符号链接；无 `.jsonl`/`.ndjson`/`.sha256`；无 `__pycache__`；无作者主目录绝对路径。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是**安装诊断**（缺文件或常量漂移），不是拒答。
- 行为自检：`python3 /skills/weekly-skill/tests/run_tests.py`、
  `/skills/weekly-skill/scripts/self_test.py`、`/skills/weekly-skill/tests/case_shape_matrix.py`、
  `/skills/weekly-skill/scripts/result_check.py`。

## 创新点（全部可机检）

1. **单一常量源 + 漂移检测**：27 条规则、10 个缺陷类、严重度矩阵、63 个单位符号、34 个
   字段同义词、13 个必答字段全部只存在于 `resources/cleaning-policy.json`；
   `precheck.py` 只镜像计数与键名并在装载时报漂移。没有隐藏约定。
2. **确定性重推导 + 未变证明**：每个值都由 raw token 重新推导（从不信任自报的
   “cleaned” 列）；任何改写都必须有 `{rule_id, raw, result, formula, basis}`；
   没有任何改写的行给可重算 SHA-256 的 `unchanged_copy_proof`。
3. **判定键驱动的去重与冲突裁决分离**：判定键公开可解释（物质 + 规范化值 + 上下文键 +
   单位）；键相同只给**建议**；不同上下文/不同分析基准永不合并；同键不同值时
   **对比换算后的值并只标注冲突**（不取均值、不覆盖）——正是“字面换算不能替代科学冲突
   裁决”的落点；没有上下文时干脆不做跨行比较。
4. **保守物质同义 + 基准隔离**：`nitrate` vs `nitrate-N`、`phosphate` vs `phosphate-P`、
   `TO C` vs `DOC` 由发布表断言“永不合并”，并把该判定写进待确认清单。
5. **分级弃权四态**：`unclear`（读法歧义）/ `not_reported`（输入未提供）/ `manual_review`
   （不敢确认）/ `unit_conversion_unsupported` 各自带 rule id，且**全部照常输出**，
   不构成拒答。
6. **推导式严重度 + 题面最小字段补齐**：严重度不允许自由设定；契约缺字段时按题面
   `statement_minimum_fields` 补齐并公开声明补齐清单。

## Resources

- `resources/cleaning-policy.json` — **单一常量源**（`single_source_of_constants: true`）。
- `resources/cleaning-protocol.md` — 判据协议：27 条规则的执行顺序与冲突顺序、公开阈值表、
  证据/定位语义、分级弃权四态、**严重度矩阵与判定词表**、第二复核者流程、EX01 走查、自查清单。
- `resources/field-dictionary.md` — canonical 字段字典 + 同义词策略 + 未映射策略 +
  允许值集合 + 物质同义词与“永不合并”基准对。
- `resources/unit-table.md` — 单位表：SI 前后缀、单位符号、显式换算（含 `applies_when`/
  `assumes`）、仿射温度、复合单位与紧凑约定、区间与精度处理、逐步算例。
- - `resources/fault-catalog.md` — 脏数据类型库（12+ 类真实高频故障：症状 / 识别 / 处置 /
  规则编号 / 可迁移经验）。
- `scripts/` — `lit_clean.py`（CLI）、`lit_policy.py`（常量源）、`lit_codec.py`（存储层修复
  与文件读取）、`lit_units.py`（单位解析换算）、`lit_value.py`（单元格分类）、
  `lit_norm.py`（字段/物质/上下文归一）、`lit_discover.py`（输入发现）、
  `lit_engine.py`（账本引擎）、`precheck.py`、`result_check.py`、`self_test.py`、
  `resource_guard.py`、`ab_harness.py`（全部顾问层，恒 exit 0）。
- `tests/` — `run_tests.py`（示例期望+不变量）、`case_shape_matrix.py`（10 种输入形态）、
  `validate_package.py`（包体与 MANIFEST 审计）。
- `examples/example-case/EX01…EX03/` — 作者自编**合成**案例；共享手写期望
  `expectations.json`；以及**标明为示例**的两臂输出（`illustrative/result-skill.json` /
  `result-baseline.json`）。绝不是组织方正式案例，也绝不是官方答案。
- `examples/README.md` — 示例说明 + **最小调用示例**（输入、调用、标明为示例的输出）。
- `README.md` / `OUTPUT_CONTRACT.md` / `SUBMISSION.md` / `VALIDATION.md` / `MANIFEST.txt` —
  安装、调用、契约、提交叙述、实跑数字与逐文件哈希。
