# research-quality-appraisal-ledger — 使用、限制与失败处理

本文件是 `SKILL.md` 的配套使用说明：安装、调用、输入输出、限制、失败与恢复、自查、跨案例复用。

- 版本：policy `v1.0.0`（`resources/appraisal-policy.json`），Skill 与 policy 同版本号。
- 来源：全部为本包内文件，无外部依赖；纯 Python 标准库（Python ≥ 3.9）。
- 依赖：无第三方包；OCR / PDF 解析使用宿主平台提供的工具（见 `environment/resources.yaml`），
  本包不自带二进制。
- 路径：Skill 挂载点为 `/skills/weekly-skill/`；脚本、资源、示例均使用相对路径引用。

## 1. 安装与自检

```bash
# 平台会安装到 /skills/weekly-skill/；本地也可直接以包根目录运行
python3 /skills/weekly-skill/scripts/precheck.py          # 安装自检，< 1 s
python3 /skills/weekly-skill/scripts/grade_aggregate.py --ledger /app/work/appraisal.json  # 只复算分级
python3 /skills/weekly-skill/scripts/precheck.py --json    # 机器可读
```

`precheck.py` 检查 frontmatter、必需文件、单一常量源的阈值一致性、16 条核心量表 / 4 个维度 /
13 个设计剖面 / 41 个类型检查点、判据词表、正则可编译性、禁用开关词表、示例可跑性与
「证据校验能否识破编造片段」。输出 `PASS` / `FAIL`；**FAIL 只是安装诊断，不是拒答**，
安装后仍应按 `SKILL.md` 正常跑账本与回读。退出码恒为 0。

## 2. 调用方式（一个案例的完整流程）

```bash
export PATH=/opt/homebrew/bin:$PATH
mkdir -p /app/work /app/output

# ① 建账本（先落盘，再逐步充实）
python3 /skills/weekly-skill/scripts/appraisal_ledger.py \
    --case /input/case.json \
    --out /app/work/appraisal.json \
    --markdown /app/work/appraisal.md \
    --result /app/output/result.json

# ② 回读（rules-based，verdict 只有 clean/review）
python3 /skills/weekly-skill/scripts/result_check.py \
    --result /app/output/result.json --ledger /app/work/appraisal.json \
    --case /input/case.json --report /app/work/readback.json

# ③ 需要时：单独查证某条证据片段
python3 /skills/weekly-skill/scripts/evidence_check.py \
    --document /input/materials/paper.pdf.txt --quote "…" --locator "p.4 §Methods"

# ④ 需要时：第二复核者对照
python3 /skills/weekly-skill/scripts/review_workbench.py \
    --a /app/work/appraisal-r1.json --b /app/work/appraisal-r2.json \
    --out /app/work/disagreements.json
```

触发方式：任务涉及「文献研究质量评价 / 质量评价表 / 偏倚风险 / 报告完整性 / 证据定位 / 可复核评价」
时加载本 Skill。输入契约最小集：`case_id`、`documents[]`（或 `materials[]`）与可选
`output_contract`；没有 `documents` 时按 `materials` 逐个分类。

### 输入

| 字段 | 含义 |
|---|---|
| `case_id` | 案例标识，原样写入结果 |
| `documents[]` | 待评价文献：`{document_id, path, role?, not_applicable_items?}` |
| `materials[]` | 其他材料：题录 JSON、检索式 JSON、引用图 JSON、简报 Markdown |
| `scope` | `topic_terms`（筛选主题词）、`databases`、`date_range`、`full_text_available` |
| `output_contract` | 案例自带输出契约（`required` / `properties`） |

### 输出

`result.json`：`case_id`、`status`、`result`（`summary` / `documents[]` / `grades` / `appraisal` /
`selection` / `manual_review`）、`evidence`、`uncertainties`、`changes`、`contract_conformance`。
每个 document 的每行含：`item_id`、`dimension`、`judgement`(+`judgement_zh`)、`evidence[]`
（`locator` / `quote` / `evidence_tier` / `quote_check`）、`abstain` / `abstain_reason`、
`standards`、`human_review`。详见 `SKILL.md` §Output contract 与 `resources/appraisal-protocol.md` §7。

## 3. 限制与适用边界（已知边界）

1. **不是同行评审**：只报告「原文报告了什么、在哪」，不判定科学结论真假、不做临床/政策结论、
   不做事实核查（那属于 `citation-fact-checking` 类技能）。
2. **覆盖范围有限**：13 个设计剖面 + `other`；不覆盖全部研究与全部学科。设计无法归类时按
   `other` 出检查点并声明归类不确定。
3. **探针是词表/正则**：中英文为主。作者用非常规措辞报告某检查点时，该行可能弃权（这是诚实输出，
   会进入 `coverage`、`abstain_reason` 与人工复核队列）。
4. **不做实时联网**：不检索在线文献、不断言全局新颖性或最新发表；只对给定材料负责。
5. **不补造**：题录缺字段 → `pending`；材料缺文件 → `partial` + note；原文未报告 → ABSTAIN。
6. **等级是报告质量口径**：`corpus_grade` 取各文献最差者，单篇不足不会被平均掩盖。
7. **包限制**：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总 ≤2 MB、无符号链接、无
   `.jsonl`/`.ndjson`/`.sha256` 资源。

## 4. 失败与恢复表

| 现象 | 判定 | 处理 / 恢复 |
|---|---|---|
| `case.json` 不存在或非法 JSON | `failed` | 保留空账本 + note；补齐输入后重跑 |
| 材料文件在 `documents[]` 里但没提供 | `partial` | 记 missing note，不推断内容；补文件后重跑 |
| 非 UTF-8 / 乱码 | 继续 | 按替换字符读取，标 `ocr_uncertain`，片段原样保留 |
| PDF 无文本层 | 继续 | 宿主 OCR 逐页，标 `extraction_quality=ocr`，保留页边界 |
| 表格/图不可解析 | 依赖该图的行走 ABSTAIN | 记录 `not_parsed`；人工读图后可更新行 |
| 只有摘要/题录 | 继续 | 层级 3 上限 `partially_met`；层级 4 只 `unclear`+弃权；声明覆盖限制 |
| 元数据两源冲突 | 继续 | 保留两组原始值 + `resolved_value` + `resolution_basis`（source tier）|
| 检索式未执行 | 继续 | `executed=false` + 空 `results_pointer`，绝不作为结果报告 |
| 输出契约字段未映射 | `partial` | 写进 `contract_conformance.missing`，不编造科研内容 |
| 证据片段编造/错位 | 该行受限 | `not_found` → 该行弃权；`misplaced` → 上限 `partially_met` |
| 脚本不可用 | 人工路径 | 按 `resources/appraisal-protocol.md` 手填同结构账本；回读仍可跑 |
| 重复运行结果不一致（确定性不成立） | 视为缺陷 | 记录两次输出哈希与差异位置，冻结使用前先修（本包有确定性自检） |

## 5. 交付前自查清单

- [ ] `python3 scripts/precheck.py` 输出 `PASS`（或已解释 FAIL 原因）
- [ ] `case_id` 与案例一致；契约 `required` 字段全部存在（缺的写进 `contract_conformance.missing`）
- [ ] 每篇文献 16 条核心行 + 该设计剖面全部类型检查点
- [ ] 每条 `met`/`partially_met`/`not_met` 行都有 `locator` + `quote`，且 `quote_check.status == verified`
- [ ] 每条弃权行有 `abstain_reason`，且 `evidence == []`
- [ ] 每条 `not_met` 行有 `evidence_role == contradicting` 的证据
- [ ] `grade_derivation` 与 `per_dimension` 一致；`critical_item_cap` 是否命中已说明
- [ ] `reconciled_counts`：`records_total == include + pending + exclude`
- [ ] 未执行检索式未出现在结果中；无编造文献/DOI
- [ ] `result_check.py` 的 `verdict` 已看过并解释 `review` 项
- [ ] 确定性：同一输入重复运行两次，账本字节一致；3 档 PYTHONHASHSEED 一致

## 6. 跨案例复用到新案例

1. 把新案例材料按 `documents[]`（待评价文献）/ 其他材料分类放进案例目录。
2. 若新案例口径不同（新的设计类型或新的检查点），**先在
   `resources/appraisal-policy.json` 里加数据**（`design_profiles` + `checkpoint_dimension_map`），
   再在 `SKILL.md` 与 `resources/appraisal-protocol.md` §9 的阈值/检查点表里同步公开；
   不要在脚本里加隐藏约定。
3. 用 `python3 scripts/appraisal_ledger.py --case <new>/input.json --out /tmp/a.json` 先跑通，
   再跑 `result_check.py`；把该案例的 golden 落盘到 `examples/`（示例必须标明为示例）。
4. 用 `review_workbench.py` 跑一次两批复核对照，把 `rubric_revision_suggestions` 作为量表修订依据。
5. 平台侧：`documents[]` 指向真实提供的材料路径即可，不需要改脚本。

## 7. 与既有方案的分工，以及分享/推广材料

- 与**通用摘要式评价**的分工：摘要式评价给整体结论，本 Skill 给逐条可定位判断 + 公开分级规则。
- 与**公开报告清单**（CONSORT/STROBE/PRISMA 等）的分工：清单说「应当报告什么」，本 Skill 说
  「这篇在哪一行报告了、层级如何、没报告就弃权」；检查点条目按标准编号对齐，但不冒充合规判定。
- 与**期刊编辑初筛**的分工：初筛是一次专家判断，本 Skill 产出可被第二人复现的记录与分歧台账。
- 可分享材料：`resources/appraisal-policy.json`（量表本体）、`resources/appraisal-protocol.md`（判据）、
  `examples/example-case/EX01…EX03`（三个自编案例 + golden + 两臂示意输出）、`scripts/grade_aggregate.py`（可单独复算分级）、`tests/`（自检、
  缺口探针、A/B、资源守卫）、以及本文件的失败与误判经验表（失败经验沉淀）。

## 8. 复跑（本仓库作者侧）

```bash
export PATH=/opt/homebrew/bin:$PATH
cd <workdir>/challenge-bace1c46

python3 tests/run_suite.py          # 全套测试 + 确定性三档
python3 tests/regen_examples.py     # 由账本重建 golden 与两臂示意输出
python3 outputs/scripts/precheck.py # 安装自检 < 1 s
python3 <boer-repo>/scripts/boer_preflight.py outputs   # 平台预检模拟 → PASS

# 真实轨迹与提交演练（作者侧）
python3 <boer-repo>/scripts/pi_session_to_playground_trace.py <session> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
playground submit --challenge-id <id> --outputs outputs --trace trace/trace.jsonl --dry-run
```

### 独立复核时怎么看

`python3 -B selftest.py` 在包根运行 20 项合成对照。`grade_aggregate.py --ledger ... --json` 以逐篇 `documents[].rows` 为准，输出 `by_document` 与 `corpus_grade`。`overall_grade` 是保留的合并条目诊断，不能当作整组最差单篇等级。审阅时优先使用完整原始账本，不能只交编辑过的扁平副本。

`review_workbench.py` 要求同案、同一量表快照、文献 ID 对应同一来源摘要和唯一条目。标识不齐或冲突时不报一致率。`agreement_rate` 按条目并集计，`paired_agreement_rate` 只按两边都有的行计，`missing_pairs` 列出数量。`evidence_differences` 单列同判异据；顺序不同不算分歧。`grade_if_b_replaces_a` 只把一个 B 判断代入 A 的其余记录，供排定复核顺序，既非第三人裁决也非改写原始研究。指纹比较只能验证两份登记记录相符，仍需回原件检查。
