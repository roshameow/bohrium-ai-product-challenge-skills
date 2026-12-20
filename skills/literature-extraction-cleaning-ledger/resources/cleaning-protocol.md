# 清洗判据协议（cleaning protocol）

本文件解释引擎**实际执行**的判定顺序与依据。所有数字阈值都来自
`resources/cleaning-policy.json`（单一常量源），本文件只复述并在两处标注它们在
`thresholds` 里的键名；若两者不一致，**以 JSON 为准**，并由 `precheck.py` 报漂移。

## 1. 规则库与执行顺序（R01–R27）

引擎按 `priority` 升序应用规则；每条操作都记录**实际触发**的 `rule_id`。

| 冲突顺序 | 规则 | 作用 |
|---|---|---|
| 0 | R01 只读原始输入 / R02 存储层修复 / R03 行身份 | 先把原文登记好，只改存储层字符 |
| 1 | R04 字段映射 / R05 未映射清单 | 列名 → canonical 字段，未命中就保留原名 |
| 2 | R06 类型强制 / R07 缺失 / R08 截尾 / R09 区间 / R10 数字区域 | 每个单元格恰好落入一个 kind |
| 3 | R11 单位解析 / R12 前缀折叠 / R13 换算 / R14 单位不支持 | 换算必须引用规则并写公式 |
| 4 | R15 允许值集合 | 枚举值归一，集合外不硬塞 |
| 5 | R16 物质同义（保守） | 只有发布断言能合并 |
| 6 | R17 上下文键 / R18 判定键 / R19 重复记录 vs 重复实验 | 同键才建议合并 |
| 7 | R20 科学冲突裁决 / R21 越界标记 | 冲突只标注，不取均值、不覆盖 |
| 8 | R22 逐操作溯源 / R23 未变行证明 | 每个改动可回放，未变行可重算 |
| 9 | R24 严重度推导 / R25 运行状态 | 严重度只从矩阵读出 |
| 10 | R26 契约适配 / R27 确定性 | 不改契约字段名/类型；同输入逐字节一致 |

## 2. 公开阈值表

| 阈值（policy `thresholds` 键） | 值 | 作用位置 |
|---|---|---|
| `scientific_conflict_rel_tol` | 0.05 | R20：同物质同上下文、换算到同一单位后相对差超过此值即判 `scientific_conflict` |
| `scientific_conflict_abs_tol` | 0.0 | R20：绝对差容差（用于 0 附近） |
| `interval_overlap_is_compatible` | true | R20：区间重叠视为相容（不判冲突） |
| `max_decimal_places` | 12 | 输出数值的小数位上限（抑制浮点噪声，保证确定性输出） |
| `dimension_coverage_floor` | 0.5 | 覆盖度披露下限 |
| `unmapped_field_ratio_warn` | 0.5 | 未映射列占比超过即在 `notes` 披露 |
| `manual_review_severity_floor` | S3 | 待确认清单的严重度下限 |
| `resource_guard_multiplier` | 3 | 资源守卫 = 3× 随包示例 |

数值区域（十进制逗号、空格千分位、科学计数、全角）默认全部接受，但**歧义不猜**：
`1,234` 在没有声明分隔符时记 `decimal_separator_ambiguous` 并列出两种读法。
若案例声明了 `decimal_separator` / `thousands_separator`，则按声明解析（R10）。

## 3. 单元格分类（kind）与证据语义

| kind | 科学含义 | `values` 里存什么 | 边界/原文存哪 |
|---|---|---|---|
| `number` | 真实观测（含真 0） | 规范化数值 | `_raw` |
| `range` | 区间 `a–b`，两端都强制类型 | `[lo, hi]` | `_bounds_or_interval` |
| `pm` | `v ± u` | `v` | `_bounds_or_interval` 存 `[v-u, v+u]` |
| `below_lod` / `over_range` | 截尾 | `null` | `_bounds_or_interval` 存 `{operator, value}` |
| `not_detected` | 仪器未检出 | `null` | `_raw` |
| `missing` | 空白或 NA 标记 | `null` | `_raw` |
| `invalid_sentinel` | 声明的缺失哨兵（如 `-999`） | `null` | `_raw`、`_flags` |
| `unclear_number` | 读法有歧义 | `null` | `_bounds_or_interval` 存候选读法 |
| `unparseable` | 声明类型无法解析 | `null` | `_raw`、issue |
| `text` / `boolean` / `datetime` | 分类/布尔/时间 | 归一值 | `_raw` |
| `number(text)` | 文本列里本来就是数字 | 数值 | `_raw` |

**四态不可混**：`missing`（未测量/未录入）≠ `not_detected`（测了没检出）≠
`below_lod`（低于检出限）≠ 真 `0`。截尾与缺失**一律留空**，绝不用均值/中位数/前值填补。

## 4. 单位与换算的判据

1. 单位来源优先级：单元格内（后缀/括号）> 字段声明 `unit` > 字段名内嵌单位。
2. 案例 `unit_rules`（`metric_units` / `conversions`）**优先**于发布表；
   发布表优先于通用同维度换算（只有需要惯例印刷因子时才覆盖，如 `kPa→mmHg`、`kg→lb`）。
3. 同维度线性换算：`value × (factor_from/factor_to)`，`exact=true`；
   仿射温度（`degC/degF/K`）用绝对温度变换；`±` 与差值用 scale 之比。
4. 维度不匹配或未知符号：`unit_conversion_unsupported`，**原值与原单位保留**，
   并把 `dimension_mismatch(…)` 写进 `note`。字面换算不裁决科学冲突（见 §5.3）。
5. 换算记录字段：`raw_value`、`from_unit`、`to_unit`、`factor`、`offset`、
   `formula`、`decimals`、`exact`、`component`（区间/截尾时标 lo/hi/bound）。

## 5. 合并、冲突与上下文（本 Skill 的核心区分）

### 5.1 上下文键（R17）
上下文 = 案例声明或按发布列名识别的上下文列（`paper/study/source/doi/sample_id/
experiment/condition/treatment/group/site/matrix/strain/method/timepoint/dose…`）
的有序归一化元组。**分析物列不是上下文列**（它是指标本身）。
没有任何上下文列时 `context_key` 为空，引擎记 `context_absent` 并**放弃**跨行冲突/重复
裁决——此时跨行比较只会伪造冲突。

### 5.2 判定键与去重（R18/R19）
判定键公开可解释：

```
decision_key = (canonical_substance, canonical_field 的规范化值, context_key, 单位)
```

- 判定键**完全相同** → `duplicate_record`：给合并建议（保留首个/末个，由 `decisions.json`
  的 `duplicate_keep` 决定），并逐条列出冲突字段；进入待确认清单。
- 行身份列与定位列（`page/line/section/…`）**不参与**内容签名，因此“换了个新编号的重复行”
  仍能被识别；而“同一行身份内容不同”另记 `duplicate_conflict`（S2）。

### 5.3 重复实验 vs 科学冲突（R20）
同物质 + 同上下文 + 同指标但数值不同：

- 换算到同一单位后相对差 ≤ `scientific_conflict_rel_tol`（或区间重叠）→
  相容，记“可能是**重复实验**（而非重复记录）”候选，**仍不自动合并**。
- 相对差超过容差 → `scientific_conflict`（critical 检查点 → S1）。**两个值都保留**，
  `basis.offending_value` 存 `[a, b]`，`manual_review.pairs` 列出相对差与容差；
  引擎**不取均值、不覆盖**，因为字面换算不能替代科学冲突裁决。

### 5.4 物质同义（R16，保守）
- 只有发布断言（`SYN-S01`…）或归一后**字面完全相同**才合并。
- `nitrate` ↔ `nitrate_nitrogen`、`ammonium` ↔ `ammonium_nitrogen`、
  `phosphate` ↔ `phosphate_phosphorus`、`nitrate` ↔ `nitrite`、`total_n` ↔ `nitrate`、
  `toc` ↔ `doc` 六对**永不合并**，并把该判定写入待确认清单（`analyte_basis_not_merged`）。

## 6. 严重度与状态（推导式）

`severity = severity_matrix[defect_class][criticality]`；每条 issue 必须带
`basis = {field, offending_value, limit}` 与 `locator`。细则见
本文件 §11（严重度矩阵）与 §12（判定词表）。状态语义：

- `complete`：契约声明的每个字段都由本次运行的内容填充；
- `partial`：某个声明字段确实无法推导（`UNMAPPED_REQUIRED_FIELD`），或定位不到表；
- `unable_to_determine`：材料不足以给出账本内容（保留空账本，**不写“没有问题”**）；
- `failed`：完全不可读（连可读的 `case.json` 都没有）。

判定上的不确定（歧义、未映射、单位不支持、冲突、待复核）留在
`uncertainties` / `manual_review`，**不降级整次运行**。

## 7. 契约适配与题面最小字段（为什么 result.json 会多出 12 个键）

案例的 `output_contract` 决定 `result.json` 的字段名与类型；本 Skill 严格遵守。
但题面**自己的**输出表要求每个案例都返回“阅读/解析结果 + 证据与边界 + 运行状态”，
并且评分点明确要求六个清洗面（字段规范/单位转换/同义词归一/缺失与异常/重复记录/
来源与变更记录）与逐行变更记录。因此当案例契约没有覆盖这些内容时，引擎按公开常量
`statement_minimum_fields` 补齐 13 个字段，并把补齐的字段名写进
`contract_conformance.extended_fields` 与 `contract_mapping.json`。
另有两个运行元数据键始终存在（`contract_conformance`、`status_reason`），
原因与内容如上——**没有未公开的额外键**。

无法路由的字段按声明类型给事实性叙述 / 空数组 / 空对象并标 `BEST_EFFORT_FIELD`；
连类型都无法满足时保持 `null` 并记 `UNMAPPED_REQUIRED_FIELD`。

## 8. 第二复核者流程

1. `python3 scripts/precheck.py`（< 1 s）确认装载与常量无漂移。
2. 读 `/app/output/EVIDENCE_BRIEF.md`：输入清点、未映射列、未报告字段、待确认队列、
   严重度分布、状态原因。
3. 挑任意一条 `provenance`，按 `{row_id, field, rule_id}` 回到 `case.json`/材料，
   用 `_raw` 复算 `result`；单位换算可用 `unit_conversions.formula` 验算。
4. `python3 scripts/result_check.py --result /app/output/result.json --input /input`
   ——独立重推导每个改动、重算未变证明哈希、核对严重度矩阵与契约键集合。
5. 拿 `_unchanged_copy_proof.sha256_of_canonical_raw_row` 对原始行重算一次哈希。
6. 若与规则分歧：改 `resources/cleaning-policy.json`（单一常量源）与 `precheck.py` 的
   镜像计数，然后跑 `precheck.py` + `self_test.py`（会立刻报漂移）。

## 9. EX01 走查（随包合成示例）

`E-003` 的 `10.2 Âµg/mL`：R02 修 mojibake（数字 round-trip 通过）→ R11 解析出 `µg/mL`
→ R13 换算 `10.2 × (0.001/0.001)`，写公式、因子、精度 → `nitrate_mgL = 10.2`。
`E-005` 的 `1.2E2` 与 `E-001` 的 `12.5` 同 paper/sample/condition → R20 判
`scientific_conflict`（相对差 0.896 > 0.05），**两值都保留**，S1，进待确认。
`E-008` 与 `E-007` 内容签名相同 → R19 给合并建议（保留 E-007），`conflicting_fields` 为空。
`E-012` 的 `xylophones` 单位无法解析 → R14 保留 `15.0` 并记 `unit_conversion_unsupported`。
`E-006` 的 `Nitrate (as N)` → R16 归一到 `nitrate_nitrogen`，**不与 nitrate 合并**。

## 1. 推导式严重度（不允许自由设定）

```
severity = severity_matrix[defect_class][criticality]
```

| defect_class | critical 检查点上 | standard 检查点上 |
|---|---|---|
| `scientific_conflict`（同条件同指标数值冲突） | **S1 致命** | **S2 重大** |
| `duplicate_conflict`（同判定键但字段取值不同） | **S2 重大** | **S3 一般** |
| `missing_not_marked`（缺失被当成 0/点值） | **S1 致命** | **S3 一般** |
| `unit_unsupported`（单位无法换算） | **S2 重大** | **S3 一般** |
| `field_unmapped`（字段未映射） | **S2 重大** | **S3 一般** |
| `mapping_ambiguous`（多候选 / 基准不同 / 歧义） | **S2 重大** | **S3 一般** |
| `value_unparseable`（声明数值却不可解析） | **S2 重大** | **S3 一般** |
| `out_of_range`（超出声明边界） | **S4 建议** | **S4 建议** |
| `encoding_repair_failed`（存储修复无法 round-trip） | **S2 重大** | **S3 一般** |
| `contract_gap`（契约字段无法导出） | **S2 重大** | **S2 重大** |

| 等级 | 权重 | 定义 |
|---|---|---|
| **S1 致命** | 8 | 改动或误合会让下游统计结论直接不成立（数值冲突被静默裁决、缺失被当 0） |
| **S2 重大** | 4 | 影响可核验性或可比性，需人工确认后才可进入统计 |
| **S3 一般** | 2 | 局部规范或可读性缺陷，值仍可用 |
| **S4 建议** | 1 | 标记保留，不改变任何值 |

`finding_index = Σ severity_weight`（公开给出）。未知 defect_class 取 S4 并标
`severity_defaulted`。

**criticality 公开**：`critical` 指“不满足就会动摇结论”的检查点（数值冲突、缺失被当 0、
同键冲突、契约缺口）；其余为 `standard`。

## 2. 为什么是“推导”而不是“自由设定”

题面点名的两种失效：把一切都写成重大缺陷、把硬伤写成建议。本 Skill 的对策是让
`severity` 只能从**缺陷类 + criticality** 的公开矩阵读出：

- `scientific_conflict` 在关键指标上必然是 S1（无论文字怎么写）；
- `out_of_range` 必然是 S4（保留原值、只标记）；
- `unit_unsupported` 必然是 S2/S3，因为“没换算”不能悄悄变成“没数据”。

`result_check.py` 会独立重算每一条 issue 的矩阵单元，与存储值不一致即报 WARN。

## 3. decision 词表（17 个）

`ok`、`normalized`、`missing_marked`、`censored_marked`、`range_preserved`、
`out_of_range_flagged`、`unit_converted`、`unit_conversion_unsupported`、
`field_unmapped`、`field_mapping_ambiguous`、`duplicate_record`、
`duplicate_experiment`、`scientific_conflict`、`not_reported`、`unclear`、
`manual_review`、`unchanged`。

语义映射（固定）：`scientific_conflict`/`duplicate_conflict` →
`manual_review`；`unit_unsupported` → `unit_conversion_unsupported`；
`value_unparseable` → `unclear`；`out_of_range` → `out_of_range_flagged`；
`field_unmapped` → `field_unmapped`；`missing_not_marked` → `missing_marked`。

## 4. status / run_status（4 + 4）

| status | 何时 | run_status |
|---|---|---|
| `complete` | 契约声明的每个字段都由本次运行的内容填充 | `success` |
| `partial` | 某声明字段确实无法推导（`UNMAPPED_REQUIRED_FIELD`）或定位不到表 | `partial` |
| `unable_to_determine` | 材料不足以给出账本内容（保留空账本，不写“没有问题”） | `partial` |
| `failed` | 完全不可读（连可读的 `case.json` 都没有） | `failed` |

**判定上的不确定不降级整次运行**：歧义、未映射、单位不支持、冲突、待复核都留在
`uncertainties` / `manual_review`，照常输出。

## 5. 误判对照表（常见误读 ↔ 本 Skill 的处理）

| 常见误读 | 本 Skill 的处理 | 落地位置 |
|---|---|---|
| “两个数值不同 → 取平均” | 判 `scientific_conflict`，两值都保留，不取均值 | R20 + `manual_review.pairs` |
| “单位不同 → 直接换算就当同一条件” | 换算只给出可比的值；是否同一实验由上下文键决定 | R17 + `_context_key` |
| “nitrate 与 nitrate-N 差不多，合并吧” | **永不合并**，记 `analyte_basis_not_merged` | R16 + `non_equivalent_substances` |
| “删掉完全相同的行就去重完成” | 判定键相同才给建议；换编号的重复行也识别；不同上下文的绝不合并 | R18/R19 |
| “缺失填列均值/0” | 缺失、哨兵、截尾、未检出**一律留空** | R07/R08 + `mark_only` |
| “截尾 `<0.01` 就写 0.01” | 值留空，边界换算后记在 `_bounds_or_interval` | R08/R09 |
| “`1,234` 就是 1234” | 无声明分隔符时不猜：列候选、进待确认 | R10 |
| “`mgL` 就是 mg/L 吗” | 公开紧凑约定读作 mg/L；无法解析则不猜 | R11/R14 |
| “未知单位就用最像的那个” | 保留原值与单位，记 `unit_conversion_unsupported` | R14 |
| “契约没要字段就不给了” | 补齐题面 12 个最小字段并公开声明补齐清单 | R26 + `statement_minimum_fields` |
| “把没报告的写成没问题” | `not_reported` / `unclear` / `manual_review` 是**输出** | 分级弃权四态 |

## 11. 自查清单（每次交付前）

- [ ] `precheck.py` PASS（含常量漂移检查）。
- [ ] `tests/run_tests.py` 与 `scripts/self_test.py` 全 PASS。
- [ ] `scripts/result_check.py` 无 WARN。
- [ ] `tests/case_shape_matrix.py` 十种输入形态都不崩、状态词汇合法。
- [ ] `tests/validate_package.py` `package_valid: PASS`。
- [ ] 同一输入跑两次 `result.json` 逐字节一致。
- [ ] 抽查 3 条 provenance 能回到输入行；抽查 1 个 `unchanged_copy_proof` 哈希可重算。
- [ ] `result.json` 只有契约字段 + 13 个题面最小字段 + 2 个运行元数据键。
