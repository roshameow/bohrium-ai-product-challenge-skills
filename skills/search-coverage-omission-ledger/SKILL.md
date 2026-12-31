---
name: search-coverage-omission-ledger
description: >-
  Measure and explain search coverage against a frozen, independent reference set:
  normalise identifiers (DOI/PMID/arXiv/ISBN/handle), merge duplicates with a
  published rule while keeping conflicts unmerged, adjudicate every known record
  against the executed queries (identifier → title+author+year → title-only →
  omitted), compute coverage / omission-rate / upper bound over explicit
  denominators, classify every miss into nine operational omission classes
  (lexical gap, field gap, window truncation, source not indexed, identifier
  anomaly, language restriction, embargo, withdrawn record, unclassified residual)
  with a four-part attribution {query, field, source, window} and a concrete
  offending value, then design targeted supplementary queries, account for
  net-new hits / net-new matches / marginal yield, verify that claimed omission
  reductions really happened, publish the stopping rule and the residual
  omissions, and read the record back with a second-reviewer pass.
  Use for 检索覆盖率、遗漏分析、漏检归因、参考集比对、补检设计、覆盖率报告、检索质量审计,
  search coverage, recall accounting, missed-reference analysis, omission
  classification, supplementary search design, search-strategy audit,
  reference-set alignment, PRISMA-style search reporting against a known set,
  whenever a case supplies a research question plus a known/reference list and
  executed queries and the coverage must be reproducible rather than asserted.
---

# Search-coverage & omission ledger

Turn a supplied research question into **one auditable coverage record**: 冻结参考集（分母）→ 逐条命中状态
→ 覆盖率/遗漏率 → 每条遗漏的可操作归因 → 定向补检与边际收益 → 残余遗漏与停止规则。三条判据决定这份
记录是否可用，本 Skill 正好回答这三条：

1. 覆盖率的**分子分母是否来自可核对的参考集**（而不是来自本次检索结果自身）；
2. **每一条漏检能否指认**是哪一次查询、哪一个字段、哪一个来源、哪一个时间窗造成的；
3. **补检之后遗漏是否真的下降**，残余遗漏是否有解释。

## Missing years and competing candidates

An unknown publication year is not a zero-year difference. Without an exact identifier, retain the unresolved reference and mark a similar title for rechecking. If another hit has both a matching author and an in-window year, count only that confirmed hit. Do not silently merge two reference records merely because one lacks its date.

## Source-local hit identifiers

Preserve the original export. When a source reuses a hit ID, inspect the query-qualified collision keys before counting additional hits. Distinct strong IDs cannot be joined by a title-only bridge. An ambiguous title match may remain separate and must be resolved by a reviewer. Assess the initial coverage on the original pool, and audit final recovery against the union of **executed** searches, never merely planned searches.

## 用途与适用对象（what this Skill does / does not do）

**触发**：任务提供研究问题、已知集/参考集（综述、指南、专家清单、已有系统综述的参考文献表之一）与
一次或多次检索执行记录，要求给出覆盖率、遗漏清单、漏检原因与补检结论时加载本 Skill。也适用于只给出
检索范围与概念词表、需要先**设计**检索计划的场景（`scripts/query_plan.py`）。

**Does：** 参考集冻结与去重（含冲突保守拆分）→ 逐条命中判定（M1–M4 四层）→ 覆盖率与逐来源/逐窗口核算 →
九类漏检归因（带四元组与具体证据）→ 定向补检台账与边际收益核实 → 残余遗漏、停止规则与人工裁决队列 →
契约形态的 `result.json` 与可直接复算的回读报告。

**Does not：** 不做数据库接入或代理检索（本 Skill 只读所给材料里的执行记录）、不做全文阅读或发表偏倚评估、
不做系统综述的正式纳排决策、不判定科学结论是否成立、不补造文献或分数。它给出的是**可复核的检索覆盖记录**，
不是"检索做得对不对"的最终鉴定。

`/input/case.json`、`task.md` 与它们指名的每个文件是**唯一事实依据**；文件名、数据库标签、网页片段与本
Skill 都只是导航，不能代替原文。**实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Work artefacts | `/app/work/`（`coverage-ledger.json`、`coverage-ledger.md`、`query-plan.json`、`readback.json`、`evidence-check.json`） |
| Final deliverable | `/app/output/result.json`（保留准确的 `case_id` 与题目 `output_contract` 的每个字段/名字/类型） |
| Mounted Skill | `/skills/weekly-skill/` |
| Dependencies | Python 3.9+ **标准库即可**（`difflib`、`unicodedata`、`hashlib`、`json`）；无第三方包 |
| Determinism | 同一输入重复运行产出**逐字节一致**的 `coverage-ledger.json` 与 `result.json` |

读 `/input/case.json`、`task.md`、它指名的每个材料以及 `environment/resources.yaml`（若存在）。
**读真实文件，不要按文件名或标签猜内容。** 材料为无可文本层 PDF 时记 `requires_ocr`：用宿主 OCR 按页处理、
保留页边界、标明抽取质量。工作区在 `/app/work`；最终结果与可编辑产物在 `/app/output`。
模型/来源/案例版本、运行时间、预算与真实原生轨迹由平台记录；本 Skill **从不编造**基准分数。

### 固定调用顺序（先落盘，再迭代）

```bash
mkdir -p /app/work /app/output

# 1. 先落一份诚实的结果（材料缺失/不可读时也不会空手而归）
python3 /skills/weekly-skill/scripts/coverage_ledger.py \
  --case /input/case.json \
  --out /app/work/coverage-ledger.json --markdown /app/work/coverage-ledger.md \
  --result /app/output/result.json

# 2. 只给出范围与概念、还没有执行记录时，先出查询计划（计划里的查询都是 executed=false）
python3 /skills/weekly-skill/scripts/query_plan.py \
  --case /input/case.json --out /app/work/query-plan.json --markdown /app/work/query-plan.md

# 3. （可选）把 Agent 从材料里读出的参考条目/遗漏声明出来，再合并进账本；
#    每条声明必须带真实 locator 与 quote，quote 会被逐字复检
python3 /skills/weekly-skill/scripts/coverage_ledger.py \
  --case /input/case.json --spec /app/work/agent-declared.json \
  --out /app/work/coverage-ledger.json --result /app/output/result.json

# 4. 回读：按公开规则 C01–C16 复核结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/coverage-ledger.json \
  --case /input/case.json --report /app/work/readback.json

# 5. 引用与定位的独立复检（引用必须在材料里逐字找到）
python3 /skills/weekly-skill/scripts/evidence_check.py \
  --case /input/case.json --ledger /app/work/coverage-ledger.json \
  --report /app/work/evidence-check.json
```

材料不可读、契约字段无法映射、内部解析异常 → 运行记 `partial`（或 `unable_to_determine`）并给出
**诚实的空账本**；**科学证据缺失只让某一条记录归入弃权/残余，不让整次运行失败**。脚本**恒 exit 0**：
只有 advisory 层，没有任何拒答开关，也没有能拒绝合法输入的阈值闸门。

## 64 次模型请求 / 900 秒下的优先级

1. **先落盘**：在展开解析之前就写出带准确 `case_id` 与契约字段的 `/app/output/result.json`。
2. **清点材料**：每个材料记 path、角色、字节、SHA-256、抽取质量（`native` / `ocr_uncertain` /
   `metadata_only` / `requires_ocr` / `missing`）。绝不用文件名代替内容。
3. **冻结参考集**（分母）→ **逐条命中判定** → **覆盖率** → **遗漏分类** → **补检台账** → **回读**。
4. 只按真实证据修补，然后说明仍未完成的部分（不要为了填字段编造科学内容）。

## 工作流（八步）

1. **Scope**：研究问题、范围来源、日期窗、语言、字段口径、明确排除项。
2. **Inventory**：材料登记表（路径、类型、字节、sha256、抽取质量）。
3. **Reference-set freeze**：已知文献 → 规范化标识符 → 去重归并（公开规则）→ 冲突保守拆分 →
   排除项标注 → `refset_version`（分母来源：`frozen_reference_set`）。
4. **Hit adjudication**：M1 标识符 → M2 标题+作者+年份 → M3 仅标题（封顶待复核）→ M4 未命中。
5. **Coverage accounting**：`coverage = matched/eligible`、上界 `(matched+pending)/eligible`、
   `omission_rate = omitted/eligible`、命中利用率、逐来源矩阵、窗口连续性与缺口。
6. **Omission classification**：D1→D8 决策顺序，九类之一，附四元组归因与
   `{field, offending_value, limit}` 证据与定向补救。
7. **Supplementary search & closure**：按类别设计新查询/新来源，记 `net_new_hits` / `net_new_matches` /
   `marginal_yield`，核实 `omission_delta == net_new_matches`，写停止规则与残余遗漏。
8. **Read-back & second review**：`result_check.py` 按 C01–C16 回读；`evidence_check.py` 复检引用；
   抽检第二遍判定并记录一致率。

## 判断与状态（弃权是计分的输出，不是拒答）

| 状态 | 中文 | 计入分母 | 计入分子 | 何时判 |
|---|---|---|---|---|
| `matched` | 命中 | 是 | 是（M1/M2） | 标识符或标题+作者+年份确认同一文献 |
| `pending_recheck` | 待复核 | 是 | 否 | 仅标题相似（M3）或标识符有冲突，不足以确认 |
| `omitted` | 未命中 | 是 | 否 | M4；**一律进入遗漏台账**，不因未命中而移出清单 |
| `excluded_from_denominator` | 分母排除 | 否 | 否 | 撤稿/撤回、重复归并、非文献、范围外、标识不可用 |
| `not_in_scope` | 范围外 | 否 | 否 | 题面明确排除的类型（学位论文/会议摘要等） |

**关键区分**：`pending_recheck` = "匹配层面证据不足"（既不是命中也不是遗漏）；
`omitted` = "确定未命中"（必须有归因）；`excluded` = "记录本身离开分母"（必须有理由）。
`coverage` 只由 M1/M2 的命中数构成，因此**弱匹配永远不会抬高覆盖率**。

## 覆盖率口径（公开、可复算）

- 分母：`eligible = records_supplied − duplicates_collapsed − excluded`，来源写死为 `frozen_reference_set`；
- `coverage = matched / eligible`（保守下界）；`coverage_upper_bound = (matched + pending_recheck) / eligible`；
- `omission_rate = omitted / eligible`；四舍五入到 `denominator_rounding_digits = 4`，并同时保留原始计数；
- `hits_outside_reference_set` 单列（**命中记录不在参考集里不是遗漏**）；
- 逐来源行给 `coverage_basis`（`declared_indexed_in` 或 `shared_denominator`）与 `below_floor` 标记；
- 窗口连续性按**初始轮**已执行查询计算缺口，补检轮窗口单列。

**分级（`grade`，3 档）**：`eligible < min_denominator_records(=3)` → `no_reference_set`（覆盖率不可计算，
如实声明）；否则 `coverage ≥ sufficient_min_coverage(=0.6)` 且未分类残余占比 ≤
`max_unclassified_share(=0.25)` → `sufficient`；其余 `insufficient_evidence`。分级是**输出标签**，
不影响运行的完成性。

## 匹配与身份（M1–M4）

标识符键 `doi` / `pmid` / `arxiv` / `isbn` / `handle`；规范化：DOI 小写去前缀、PMID 只留数字、
arXiv 去前缀与版本号、ISBN 只留数字与 X。标题 key：NFKD 去组合附加符（保留 CJK）→ 小写 → 非
字母数字/CJK 替换为空格 → 压缩空白。相似度用 `difflib.SequenceMatcher`，阈值
`title_similarity_threshold = 0.92`；M2 另需首作者姓氏相等且 `|年份差| ≤ ta_year_window = 1`。
M3（仅标题相似）封顶 `pending_recheck`，**不计入覆盖率分子**。

## 漏检分类（D1→D8，九类）

| 序 | 类别 | 判据（需具体证据） | 补救动作 |
|---|---|---|---|
| D1 | `window_truncated` 时间窗截断 | 记录年份在范围窗口内、在归因查询窗口外 | 扩窗口后重跑 |
| D2 | `identifier_anomaly` 记录标识异常 | 同类型标识符冲突或不可解析 | 改精确题名/M2，冲突进人工裁决 |
| D3 | `language_restricted` 语言限制 | 查询语言过滤排除记录语言 | 去语言过滤或补译词形 |
| D4 | `embargoed` 禁运/未公开 | 声明 embargoed 或公开日晚于窗口末 | 检索式不可解，安排重跑日期 |
| D5 | `source_not_indexed` 来源未收录 | `indexed_in` 与**已执行**来源不相交 | 加入该来源；无权限记 blocked |
| D6 | `field_gap` 字段过窄 | 词形匹配词表但只出现在被查询字段之外 | 扩字段或另立字段限定查询 |
| D7 | `lexical_gap` 同义表达缺失 | 记录词形不与任何概念/变体匹配 | 补同义/缩写/变体后重跑 |
| D8 | `unclassified_residual` 未归类残余 | 以上均无证据 | 转人工裁决，绝不硬凑原因 |

两条**检索式不可解**的残余：`embargoed`、`withdrawn_excluded`（后者离开分母并写理由，不是检索缺陷）。
每条遗漏都带：`attribution{query_id, field, source, window}`（未知格写 `unknown` 并说明）、
`evidence{field, offending_value, limit}`、`remediation{action, target_query, target_source, template_query, priority}`、
`confidence`、`locator_chain`。详细定义、真实形态与误判见 `resources/omission-taxonomy.md`。

## 补检与边际收益（可核实）

- `net_new_hits` = 本次补检命中中此前从未出现过的命中数；
- `net_new_matches` = 本次补检后由 omitted/pending 转为 matched 的参考集记录数；
- `marginal_yield = net_new_matches / max(1, net_new_hits)`（4 位）；
- **不变式**：`omission_delta = unresolved_before − unresolved_after == net_new_matches`
  （`unresolved = omitted + pending_recheck`，pending 转正也算消除未决；`omitted_before/after` 另列）；
  不等即记 `unverified_reductions`，且**不得**据此报告遗漏下降（规则 C06 / G5）；
- 状态 `improved` / `no_new_hits` / `no_new_matches` / `blocked` / `not_executed`；
  零收益迭代进 `null_yield_iterations`（补检空转显式记录）；`blocked`/`not_executed` 不参与下降核实；
- **未执行的查询永不当作结果**（`executed=false`、无命中指针，规则 C08 / G4）；
- **停止规则 S1–S4**：达迭代上限 / 最近一次零新增命中或零新增命中参考集 / 仅剩检索式不可解类别 /
  来源权限被拒且无替代；停止时写 `stopping_rule`、`stopping_basis`，并列出 `recommend_search_more`。

## 公开发布的常量（无隐藏约定）

一切阈值、口径、类别与规则只有一个来源：`resources/coverage-policy.json`
（`single_source_of_constants: true`），每份账本记录它的 SHA-256。

| 键 | 值 |
|---|---|
| `precheck_time_budget_ms` | 1000 |
| `title_similarity_threshold` | 0.92 |
| `title_exact_required_chars` | 12 |
| `ta_year_window` | 1 |
| `token_min_chars` | 4 |
| `max_tokens_per_record` | 12 |
| `bounded_snippet_max_chars` | 240 |
| `denominator_rounding_digits` | 4 |
| `min_denominator_records` | 3 |
| `per_source_coverage_floor` | 0.5 |
| `max_unclassified_share` | 0.25 |
| `sufficient_min_coverage` | 0.6 |
| `min_supplementary_iterations` | 1 |
| `marginal_yield_min` | 0.05 |
| `max_iterations_reported` | 8 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `budget_max_model_requests` | 64 |
| `budget_max_seconds` | 900 |
| `budget_max_response_tokens` | 16384 |
| 类别/层级/排除/命中状态计数 | 9 / 4 / 6 / 5 |
| 分级档数 / 标识符键数 | 3 / 5 |
| 实际效果子权重 | 15/15/5/5 |
| 维度权重 | 40/25/15/10/10 |

## 参考集文本语法（可读材料路径）

以 `- [REF-ID]` 开头的行，管子分段：`- [REF-ID] 年份 | 作者 | 标题 | 来源 | 标识符 | 标注`；
标注键值之间用 `;` 分隔、键内多值用 `,` 分隔；支持的键：
`state=`、`availability=`、`lang=`、`indexed_in=`、`keywords=`、
`token_fields=词形:字段,词形:字段`、`duplicate_of=`、`inclusion_reason=`、`kind=`、`embargo_until=`。
未识别的键进 `notes` 而非静默丢弃；`case.json` 内联记录优先于文本解析，两条路径都记 `parse_mode`。

## Output contract（`result.json`）

`coverage_ledger.py --result <path>` 先产出实质账本，再映射到案例自己的 `output_contract`：

- 外层字段：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`
  （外加 `residual_omissions`、`recommend_search_more`、`manual_review`、`contract_conformance`、`notes`）；
- `result.search_results` = **检索结果**（候选文献、排序筛选、元数据与来源定位）——题面输出表第 1 行；
- `result.evidence_records` = **证据记录**（查询 provenance、逐条命中判定、排除项、冲突簇、闭环复核）——第 2 行；
- `result.run_status` = **状态说明**（空结果/冲突/权限或接口异常、已完成与未完成）——第 3 行；
  另有 `result.coverage_report`（覆盖率报告）与 `result.omission_analysis` / `supplementary_search`（漏检与补检）；
- `status` ∈ `success` / `partial` / `unable_to_determine` / `failed`；`partial` **只**用于运行性问题
  （材料缺失/不可读、契约字段无法映射）；判定上的不确定留在 `uncertainties`；
- 无法映射的契约字段写进 `contract_conformance.missing` 并把运行升级为 `partial`，
  **绝不为了填字段而编造科学内容**；
- 部分结果必须说明其限制（哪些材料/字段/环节未完成、影响与下一步需要什么证据）。
- `resources/coverage-report-template.json` 是**空壳模板**（占位符），不是答案。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| case.json 不可读/非 JSON | 产出诚实空账本，`status=unable_to_determine`，**不写"没有遗漏"** |
| 参考集无法解析（无可用记录） | `grade=no_reference_set`，覆盖率记不可计算，列出缺口 |
| 查询记录缺失 | 查询数为 0，归因写 `unknown` 并说明；建议先用 `query_plan.py` 出计划 |
| 查询未执行 | `executed=false`、无命中指针、`not_executed`；**绝不当作 0 命中结果** |
| 零命中查询 | 记 `empty_results` 标记与该查询 id，不补造文献 |
| 来源权限被拒/超时 | `blocked` / `interface_error` 标记；给出授权或替代来源建议，不显示受限全文 |
| 标识符互相冲突 | 建冲突簇、双方保留、进人工裁决队列，**不静默合并** |
| 记录撤稿/撤回 | 离开分母并写理由（`withdrawn_excluded`），**不计入 omission_rate** |
| 声明无法获取全文 | `availability` 如实记录；命中判定照做，全文级核验标不可做 |
| 记录缺年份/作者 | 只按标题/标识符判定，并把该元数据缺口写进 `uncertainties` |
| 窗口年份不可解析 | 连续性比率记 `null` 并说明，**不猜日期** |
| 搜索日志与窗口声明矛盾 | 记 `search_log_hit_outside_query_window` 等完整性项；**命中判定不改判** |
| 补检声称下降但无新增命中 | 记 `unverified_reduction`，**拒绝据此报告改善** |
| 零新增命中的补检 | `no_new_hits` + `null_yield_iterations`，残余遗漏不减少 |
| Agent 声明的条目/遗漏缺真实 quote | quote 复检为 `not_found` → 不采纳其分类，转人工裁决 |
| 契约字段无法映射 | 写进 `contract_conformance.missing` 并把运行升级为 `partial` |
| 重复运行 | 同一输入产出逐字节一致的账本与结果 |

## 限制与自查（Limits and self-check）

- 脚本是**顾问层**：任何入口 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值；
  `verdict` 只有 `clean`/`review`，`review` 是**复核提示**，不是拒答。
- 匹配是规范化字符串法（标识符精确 + 标题相似度阈值），跨语言题名、翻译题名、同形异义词与
  数据源自身的歧义会让该行转为 `pending_recheck`——**弃权就是诚实输出**，可见于覆盖率、遗漏台账与人工队列。
  特别地，**共享长前缀的模板化题名**可能超过 0.92 而成为 pending：这是保守行为（pending 不抬高覆盖率），
  复核者可用 `--spec` 或人工裁决升级。
- 归因依赖材料里真实存在的元数据（`keywords`/`token_fields`/`indexed_in`/`language`/`date_window`）：
  缺哪一项就只能落到更保守的类别或 `unclassified_residual`，并写明缺什么。
- 本 Skill 不访问任何数据库：`hits` 全部来自所给材料；它**不能**发现材料之外的遗漏。
- 资源与包体限制：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB、无符号链接、
  无 `.jsonl`/`.ndjson`/`.sha256` 资源。平台预算（公开常量）：每案例
  `budget_max_model_requests = 64` 次模型请求、`budget_max_seconds = 900` 秒、
  `budget_max_response_tokens = 16384` tokens（含推理）。本包脚本自身总计远小于 1 秒。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。
- 回读：`result_check.py`（规则 C01–C16）与 `evidence_check.py`（引用逐字复检）；
  资源守卫：`resource_guard.py`（约 3× 随包示例）；全量行为套件：`self_test.py`。

## 创新点（全部可机检）

1. **分母独立性**：覆盖率分母写死为 `frozen_reference_set` 并带 `refset_version` 哈希，
   命中集合另算 `hits_outside_reference_set`；因此不可能出现"以结果定义分母"的 100% 覆盖率。
   直接消灭题面点名的第一种失效。
2. **归因四元组 + 具体证据**：每条遗漏必须给 `{query_id, field, source, window}` 与
   `{field, offending_value, limit}`；`result_check.py` 逐条判定"是否可被第二位复核者复算"。
   直接消灭"归因泛泛"。
3. **补检收益不变式**：`omission_delta == net_new_matches` 是机检不变式，零收益迭代被标
   `no_new_hits`/`null_yield_iterations` 且**不减少残余遗漏**。直接消灭"补检空转"。
4. **九类漏检体系 + 决策顺序**：D1→D8 有固定优先级（窗口 → 标识 → 语言 → 禁运 → 来源 → 字段 → 词汇 → 残余），
   每条带补救模板与优先级；不可解的两类单独说明"为什么检索式解决不了"。
5. **保守拆分**：标识符冲突与撤稿记录不被静默合并、不被计入遗漏，而是留痕 + 进人工队列；
   M3 弱匹配封顶待复核且不抬高覆盖率。
6. **引用锚定复检**：Agent 声明的参考条目/遗漏必须带真实 locator 与 verbatim quote，
   由 `evidence_check.py` 在材料范围内逐字复检；找不到的引用不能通过。

相对"检索日志 + 相关度排序""PRISMA 流程图"与"单一专家初筛"的边界见
`resources/omission-taxonomy.md` 末节与 `resources/coverage-protocol.md` §12。

## Resources

- `resources/coverage-policy.json` — **单一常量源**：阈值、身份规范化、M1–M4、命中状态、排除理由、
  记录状态、可得性、九类遗漏、覆盖率口径与分级、补检状态与停止规则、闭环抽检、规则 C01–C16、
  误判守卫 G1–G7、参考集语法、契约与 `run_status` 标记、来源方言与概念展开规则、预算。
- `resources/coverage-protocol.md` — 判据协议：八步流程、匹配规则、去重与冲突、覆盖测量、D1→D8、
  补检算法与不变式、阈值表、分级、规则表、误判对照、EX01 走查、第二复核者流程与自查清单。
- `resources/omission-taxonomy.md` — 漏检分类库：九类 × 定义/所需证据/真实形态/补救/误判 + 类别—补救对照。
- `resources/coverage-report-template.json` — 报告**空壳模板**（占位符；不是答案）。
- `scripts/coverage_ledger.py` — 主链：参考集冻结、命中判定、覆盖率、遗漏分类、补检、闭环、契约映射（advisory）。
- `scripts/query_plan.py` — 只给范围与概念时生成**待执行**的查询计划（逐条 provenance、executed=false）。
- `scripts/result_check.py` — 按 C01–C16 回读结果与账本（advisory；`clean`/`review`）。
- `scripts/evidence_check.py` — 引用逐字复检与材料哈希核对（advisory）。
- `scripts/ab_harness.py` — 同输入两臂评分（24 个可复算指标 × 公开子权重，示意值）。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `scripts/self_test.py` — 全量行为自检（示例一致性、确定性、不变量、边界形态、A/B、无闸门）。
- `scripts/resource_guard.py` — 约 3× 随包示例的资源守卫（时间/内存/退出码）。
- `examples/example-case/EX01…EX03/` — 作者自编合成案例：健康案例 / 退化案例 / 恶意元数据案例，
  各含 `input.json`、`materials/`、`expected/expectations.json`（运行前手写并以修正记录留痕）与
  `illustrative/` 的两臂输出（**标明为例示**，绝不是官方案例或官方答案）。
- `examples/README.md`、`examples/minimal-example.md` — 示例索引与最小调用示例（示意输出）。
- `tests/` — 行为套件入口、案例形态矩阵、题面行闭合矩阵与包审计。
- `README.md`、`SUBMISSION.md`、`VALIDATION.md`、`MANIFEST.txt` — 安装/调用/限制/失败恢复，
  提交叙述，实际跑过的检查与数字，以及每个随包资源的 SHA-256 与字节数。
