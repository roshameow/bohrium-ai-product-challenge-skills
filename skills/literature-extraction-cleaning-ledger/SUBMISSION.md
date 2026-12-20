# SUBMISSION — 文献数据清洗与标准化：可复核清洗账本

## 好任务（这道题解决什么真实问题，为什么值得做）

文献抽取把论文里的数字搬进表格时，会在同一条链上同时引入四类误差：**列名各家不同**
（`Nitrate_mg/L` / `NO3 (mg/L)` / `nitrate_n`）、**单位与写法不同**
（`mg/L` / `µg/mL` / `mg L-1` / `mgkg-1`，`14,5` / `1 234,5` / `1.2E2`）、
**缺失与截尾写法不同**（空白 / `NA` / `ND` / `<0.01` / `-999` / `>50`）、
**重复与错并**（换编号的重复行、两个 condition 共用同一个 sample id、
`nitrate` 与 `nitrate-N` 被当成同一个指标）。这些误差一旦进入下游统计就不再可见：
把缺失当 0 会伪造“检出”，把 `<0.01` 写成 0.01 会系统性高估计，把 12.5 与 120 取平均
会制造一个谁都没测到过的数。

通用脚本的默认路径是 `read_csv` + 小写列名 + `drop_duplicates` + 手写乘 1000：
它不会读字典、不会分类缺失、不会记录因子、更不会把“不敢确认”的值单列。
这道题值得做的原因就是：**清洗的产出必须能被第三方复核，而不是只给一张成品表。**

## 好作品（方案怎么用、关键流程、输入输出、适用条件）

一个纯标准库、离线、确定性的 Skill（`literature-extraction-cleaning-ledger`），装在
`/skills/weekly-skill`，入口 `scripts/lit_clean.py`，五个子命令
（`inspect` / `prepare` / `finalize` / `validate` / `report`）。在 `/input/case.json`
上发现字段字典、单位与数字区域规则、QC 边界、清洗要求、行身份与上下文，然后：

1. **规得齐**：列名 → 同一 canonical 字段名 / 同一类型 / 同一允许值集合；
   长表（分析物列 + 数值列 + 单位列）按指标展开后 pivot 成固定 schema 的可统计表；
   映射不到的列保留原名并列入未映射清单（附映射依据）。字典 > 发布同义词表 > 原名保留。
2. **换得准**：结构化单位解析（分子/分母指数向量 + SI 前缀因子 + 仿射项）；
   同维度线性换算或显式规则（案例规则优先），逐条写 `factor`/`offset`/`formula`/
   `decimals`/`exact`；复合单位（`mg L-1` = `mg/L`）、量级前缀（`µg/mL`）、
   区间值（`10–20` 两端都换算、绝不折叠）、`±` 不确定度、截尾边界全部按同一套判据处理；
   **原值与原单位永不改写**。
3. **合得对**：判定键 =（canonical 物质 + 规范化值 + 上下文键 + 单位）；
   判定键相同 → 合并**建议**（保留首个，逐条列出冲突字段）；内容签名排除身份/定位列，
   所以“换了新编号的重复行”也能识别；同上下文不同数值 → 换算后比较，超过公开容差记
   `scientific_conflict`（两值都保留、不取均值），容差内记“重复实验候选”（仍不合并）；
   `nitrate` vs `nitrate-N`、`phosphate` vs `phosphate-P`、`TOC` vs `DOC`
   **由发布表断言永不合并**；上下文不同绝不合并；没有上下文列时干脆不做跨行裁决。
4. **追得回**：每次改写写 `{rule_id, row_id, field, raw, result, formula, basis{field,
   offending value, limit}, locator}`；没有任何改写的行给
   `unchanged_copy_proof`（可重算 SHA-256）；严重度只从公开矩阵读出（不允许自由设定）；
   不敢确认的值进 `manual_review`；`result.json` 严格保留案例契约字段（并公开补齐
   题面要求的 13 个最小字段）。

输出（`/app/output`）：`result.json`、`cleaned_table.json`、
`cleaned_table_simplified.json`（可直接统计）、`cleaned_records_long.json`、
`field_report.json`、`cleaning_log.json`、`unit_conversions.json`、`duplicates.json`、
`manual_review.json`、`unmapped_fields.json`、`issues.json`、`contract_mapping.json`、
`evidence/*`、`REPORT.md`、`EVIDENCE_BRIEF.md`、`MANIFEST.json`。

**适用条件**：一批文献抽取记录 + （可选）字段字典 / 单位与数字区域规则 / 行身份与
上下文声明；输入形态可以是长表、宽表、CSV/TSV、或 `case.json` 内嵌的行数组。
**不适用**：文献检索与排序、翻译润色、统计推断、插补、代写结论、替作者裁决科学争议。

## 好效果（有无对比，效果如何）

包内公布的两臂对照是**同输入、同口径**的确定性复现（`ab_harness.py` 按题面子权重机械
计算，口径全部公开在脚本里）：

| 臂 | 说明 | 实测（示意，结构级） |
|---|---|---|
| arm A（不加载 Skill） | 基础 Agent 路径的确定性复现：列名原样、单元格原样、只删完全相同的重复行、一段散文式质量说明 | **3.46 / 100** |
| arm B（加载本 Skill） | 脚本在三个合成案例上的真实输出 | **78.14 / 100** |

子维度差异（arm B − arm A）：实际效果 0.87→37.30（EX01/EX02/EX03 分别 40/32.05/34.36）、
使用增益 0→24.75、创新增益 0→11；其中 12 条**对比判据**（换算是否记录公式/脏数字是否
归一/区间是否保留/截尾是否不是点值/缺失是否留空/重复是否有可解释判定键/每处改动是否有
规则编号/未变行是否可重算/未映射列是否列出/分级弃权是否单列/严重度是否推导/定位是否存在）
arm A 通过 0 条、arm B 通过 12 条（`ab_harness.py` 的 `predicates` 逐条可查）。

包内还记录了一次**本机同模型、同输入的单轮 A/B**（`evidence/ab/`，含两臂 prompt、原始输出与
方法说明）：加载 Skill 的一臂给出了规则编号、换算公式、未映射清单与待确认项，未加载的一臂
只输出原样表加一段说明。原始输出与两臂 prompt 都在 `evidence/` 里，可直接复核。
（术语与口径：arm A/B 的分数是**合成示例上的结构级示意分**，不是平台评分，也不是官方案例
上的表现；平台会用同一固定案例对两臂各跑三次。）

## 自查与可复现

```bash
python3 scripts/precheck.py          # < 1 s，安装 + 常量漂移
python3 tests/run_tests.py           # 示例期望 + 不变量
python3 scripts/self_test.py         # 10 组行为自检
python3 tests/case_shape_matrix.py   # 10 种输入形态
python3 tests/validate_package.py    # 包体 + MANIFEST
python3 scripts/result_check.py --result <dir>/result.json --input <case-dir>
python3 scripts/resource_guard.py    # 3× 示例规模的时间/内存
```

本作品**不含**任何账号凭证或 API Key；随包的三个案例是作者自编的**合成夹具**，
两臂输出都标明为**示意**，没有预制任何官方案例答案。
