# 判据协议（coverage protocol）

本文件是 `search-coverage-omission-ledger` 的判据说明。所有常量、阈值、类别与规则编号只有一个
来源：`resources/coverage-policy.json`（`single_source_of_constants: true`）；本文件只展开它，
不另立约定。每份账本都记录该 policy 文件的 SHA-256。

## 0 一句话口径

> 先用**独立于本次命中的冻结参考集**定分母，再逐条判定命中，再把每一条未命中写成**可操作的
> 归因**，最后做**定向补检**并核实遗漏是否真的下降。覆盖率的分母绝不来自检索结果自身。

## 1 输入与工作顺序（八步）

1. **Scope**：从 `case.json` / `task.md` 读出研究问题、范围来源、日期窗、语言、字段口径与明确排除项。
2. **Inventory**：逐个材料记 path / 角色 / 字节 / SHA-256 / 抽取质量（`native`、`ocr_uncertain`、
   `metadata_only`、`requires_ocr`、`missing`）。绝不改动原件，绝不用文件名代替内容。
3. **Reference-set freeze（C01）**：把综述 / 指南 / 专家清单 / 已有系统综述里的已知文献整理成
   参考集 → 规范化标识符 → 去重归并 → 标注排除项 → 冻结版本（`refset_version` 记 SHA-256 前缀）。
4. **Hit adjudication**：按 M1→M4 逐条比对，输出每条记录的命中状态与匹配层级。
5. **Coverage accounting**：按公开口径算 coverage / omission_rate / 上界，并给逐来源矩阵与窗口连续性。
6. **Omission classification**：按 D1→D8 给每条未命中归类，附归因四元组与具体证据。
7. **Supplementary search & closure**：按遗漏类别设计新查询/新来源，逐次迭代记新增命中、新增命中参考集、
   边际收益与停止规则；核实 `omission_delta == net_new_matches`。
8. **Read-back**：用 `scripts/result_check.py` 按 C01–C16 回读，按真实证据修补，再说明未完成的部分。

## 2 身份与匹配（M1–M4）

标识符键：`doi`、`pmid`、`arxiv`、`isbn`、`handle`（`active_identifier_keys = 5`）。
规范化：DOI 小写去前缀；PMID 只留数字；arXiv 去前缀与版本号；ISBN 只留数字与 X；handle 小写去空白。
标题 key：NFKD 去组合附加符（保留 CJK）→ 小写 → 非字母数字/CJK 替换为空格 → 压缩空白。
首作者姓氏 key：NFKD+小写+只留字母数字。

| 层级 | 规则 | 判据 | 强度 | 命中状态 |
|---|---|---|---|---|
| M1 | `identifier_exact` | 参考集记录与命中记录共享任一规范化标识符（同 key 同值） | strong | matched |
| M2 | `title_author_year` | 标题 key 完全相等或相似度 ≥ `title_similarity_threshold = 0.92`，且首作者姓氏相等、`|年份差| ≤ ta_year_window = 1` | strong | matched |
| M3 | `title_only` | 标题相似但作者/年份缺失或不一致 | weak | **pending_recheck** |
| M4 | `none` | 任何层级都不命中 | none | **omitted** |

**M3 是匹配层面的弃权，不是遗漏**：它不计入覆盖率分子，也不计入 `omission_rate`，只在覆盖率里
单列 `pending_recheck` 并进人工裁决队列（规则 C09/C13）。

**相似度的实现**：`difflib.SequenceMatcher` 于标题 key 上的比值，四舍五入到 4 位；同一对只算一次
（结果缓存），因此重复运行逐字节一致。标题 key 短于 `title_exact_required_chars = 12` 时不做精确匹配
的加分，只按相似度阈值处理。

**已知的保守行为（模板化题名）**：共享长前缀的题名（例如"…：a multicentre study"这类模板）即使研究
对象不同也可能超过 0.92，从而落成 M3 `pending_recheck`。这是**有意为之的保守**：pending 不计入覆盖率分子、
也不计入 `omission_rate`，只会进入人工裁决队列，因此不会抬高覆盖率；复核者可用
`--spec` 或人工裁决把它升级为 matched/omitted。反过来，若把阈值调低以求"命中更多"，会引入假命中。

## 3 参考集冻结与去重（C02）

- **合并规则（公开）**：同一 key 的规范化标识符相等即合并；否则「标题 key 完全相同 且（首作者姓氏
  相同或都为空）且 `|年份差| ≤ ta_year_window` 且无同类型标识符冲突」时合并；其余不合并。
- **冲突检测**：同类型标识符不同值（记录内多条或两记录之间）→ 建 `conflict_clusters`，**双方都保留**，
  不静默合并，进人工裁决队列。
- **declared duplicate**：记录里写 `duplicate_of=<REF-ID>` 时并入目标，并在 `merged_from` 留痕。
- **分母**：`eligible = records_supplied − duplicates_collapsed − excluded`。
- **排除理由（6 类）**：`withdrawn_or_retracted`、`duplicate_of_other_record`、`identifier_unusable`、
  `not_a_publication`、`out_of_scope_by_definition`、`declared_unavailable_full_text`。排除项一律进
  `excluded_records` 并带理由与 locator；**撤稿记录离开分母而不是被当成遗漏**（规则 C03/G3）。

## 4 覆盖测量口径（C05/C12）

- `coverage = matched / eligible`（保守下界：只计 M1/M2）；
- `coverage_upper_bound = (matched + pending_recheck) / eligible`；
- `omission_rate = omitted / eligible`（不含分母排除项）；
- 四舍五入位数 `denominator_rounding_digits = 4`，同时保留原始计数；
- `hit_utilisation = hits_matched_to_refset / hits_total`；落在参考集之外的命中单列
  `hits_outside_refset`（**命中记录不在参考集里不是遗漏**，规则 G1）；
- 逐来源矩阵：每个范围来源一行（`executed_queries` / `hits` / `matched` / `refset_indexed_declared` /
  `coverage` / `below_floor`）。当参考集声明了 `indexed_in` 时用该集合作分母（`coverage_basis =
  declared_indexed_in`），否则退化为共享分母（`shared_denominator`），两种口径都写在行里；
  低于 `per_source_coverage_floor = 0.5` 的来源被标 `below_floor`（提示，不是闸门）。
- 窗口连续性：范围窗口被各**初始轮**已执行查询的窗口覆盖；未覆盖的子区间记 `gaps`，并统计落在范围窗口内、
  却在查询窗口外的记录数。补检轮窗口单列 `query_spans_all` 与 `supplementary_window_extension`；
  窗口年份不可解析时比率记 `null` 并写明（不猜日期）。

## 5 漏检分类决策顺序（D1→D8）

每条**未命中**记录按下列顺序判定，先满足者定类；全部不满足才落 `unclassified_residual`。
归因四元组 `{query_id, field, source, window}` 的记录方式：先选出**归因查询**
（在已执行查询里取「与记录词形匹配数最多」的一条，平手按 `query_id` 字典序取最小——因此结果确定），
再从该查询取 `fields` / `source` / `date_window`；任一格未知时写 `unknown` 并在 `abstain_reason` 说明（规则 G7）。

| 序 | 类别 | 判据（必须有具体证据） |
|---|---|---|
| D1 | `window_truncated` | 记录年份在范围窗口内、但不在归因查询的日期窗内 |
| D2 | `identifier_anomaly` | 记录的同类型标识符冲突或不可解析，使 M1 无法命中 |
| D3 | `language_restricted` | 归因查询带语言过滤，记录语言不在允许集合内 |
| D4 | `embargoed` | 记录声明 `embargoed`，或 `embargo_until` 晚于范围窗口末 |
| D5 | `source_not_indexed` | 记录的 `indexed_in` 与**已执行来源**不相交（含"在范围里声明了但没执行"） |
| D6 | `field_gap` | 记录的词形在概念词表里有匹配，但该词只出现在被查询字段之外（需 `token_fields` 声明） |
| D7 | `lexical_gap` | 记录的词形没有任何查询概念/变体匹配 |
| D8 | `unclassified_residual` | 以上都无证据支撑 → 显式残余，附 `abstain_reason`，转人工裁决 |

证据字段固定为 `{"field", "offending_value", "limit"}`（规则 C04）：例如
`{"field":"date_window","offending_value":"2012","limit":"query Q1 window 2015..2026"}`。**不允许**
只写「数据库覆盖不足」「关键词不佳」这类没有具体值的归因。

分类的补救动作与优先级见 `resources/omission-taxonomy.md` 与
`policy.omission_classes[class].remediation_zh`；未分类残余只给"转人工裁决"，绝不硬凑原因。

## 6 补检与边际收益（C06/C07/C08）

- `net_new_hits` = 该次补检命中中 id 不在此前所有已执行查询命中集合内的数量；
- `net_new_matches` = 该次补检后由 `omitted/pending` 转为 `matched` 的参考集记录数；
- `marginal_yield = net_new_matches / max(1, net_new_hits)`，保留 4 位；
- **不变式** `omission_delta = unresolved_before − unresolved_after == net_new_matches`，
  其中 `unresolved = omitted + pending_recheck`（pending 转正也算消除未决；
  `omitted_before/after` 另列，供只看严格遗漏数的人核对）；
  不等即记 `unverified_reductions`，且**不得**据此报告遗漏下降（规则 C06/G5）；
- 状态：`improved` / `no_new_hits` / `no_new_matches` / `blocked` / `not_executed`。
  其中 `no_new_hits`/`no_new_matches` 进 `null_yield_iterations`（补检空转显式记录）；
  `blocked`/`not_executed` 不参与下降核实（`verified_reduction = null`）；
- **未执行的查询永不当作结果**：`executed=false`、无命中指针（规则 C08/G4）；
- **停止规则（S1→S4）**：S1 达 `max_iterations_reported`；S2 最近一次迭代零新增命中或零新增命中参考集；
  S3 仅剩 `embargoed` / `withdrawn_excluded` 等检索式不可解的类别；S4 来源权限被拒且无替代来源。
  判定后写 `stopping_rule` 与 `stopping_basis`，并在 `recommend_search_more` 给出仍可定向消除的条目。

## 7 阈值表（published thresholds）

| 键 | 值 | 作用 |
|---|---|---|
| `precheck_time_budget_ms` | 1000 | 安装自检时间预算 |
| `title_similarity_threshold` | 0.92 | M2/M3 标题相似度阈值 |
| `title_exact_required_chars` | 12 | 标题 key 最低长度 |
| `ta_year_window` | 1 | M2 年份容差 |
| `token_min_chars` | 4 | 词形最短长度 |
| `max_tokens_per_record` | 12 | 每条记录抽取词形上限 |
| `bounded_snippet_max_chars` | 240 | 摘录长度上限 |
| `denominator_rounding_digits` | 4 | 覆盖率输出位数 |
| `min_denominator_records` | 3 | 低于此值 → `no_reference_set` |
| `per_source_coverage_floor` | 0.5 | 逐来源覆盖提示线 |
| `max_unclassified_share` | 0.25 | 未分类残余占比上限 |
| `sufficient_min_coverage` | 0.6 | `sufficient` 的最低覆盖率 |
| `min_supplementary_iterations` | 1 | 建议的最少补检次数 |
| `marginal_yield_min` | 0.05 | 边际收益提示线 |
| `max_iterations_reported` | 8 | 记入账本的补检迭代上限 |
| `resource_guard_input_multiple` | 3 | 资源守卫输入倍数 |
| `resource_guard_max_total_seconds` | 60 | 资源守卫总时限 |
| `resource_guard_max_single_seconds` | 10 | 单次调用时限 |
| `resource_guard_max_child_rss_mib` | 512 | 子进程峰值内存 |
| `budget_max_model_requests` | 64 | 平台每案例模型请求上限 |
| `budget_max_seconds` | 900 | 平台每案例时限 |
| `budget_max_response_tokens` | 16384 | 平台每响应 token 上限 |
| 子权重 | 15/15/5/5 | 实际效果四项 |
| 维度权重 | 40/25/15/10/10 | 五个评分维度 |

## 8 分级（弃权是输出，不是拒答）

`grade ∈ sufficient / insufficient_evidence / no_reference_set`（`active_coverage_grades = 3`）：

- `eligible < min_denominator_records = 3` → `no_reference_set`：覆盖率**不可计算**，如实声明；
- 否则 `coverage ≥ sufficient_min_coverage = 0.6` 且未分类残余占比 ≤ `max_unclassified_share = 0.25`
  → `sufficient`；否则 `insufficient_evidence`。

运行状态与分级分开：运行状态只有 `success` / `partial` / `unable_to_determine` / `failed`，
其中 `partial` **只**用于运行性问题（材料缺失/不可读、契约字段无法映射）；判定上的不确定留在
`uncertainties`、`pending_recheck`、`unclassified_residual` 与 `manual_review`，不因此降级整次运行。

## 9 规则 C01–C16（可机检）

| 规则 | 内容 | 由谁执行 |
|---|---|---|
| C01 | 先冻结参考集再算覆盖；分母绝不来自命中集合 | `coverage_ledger.build_reference_set` / `result_check` |
| C02 | 兼容合并、保守拆分（冲突不静默合并） | `pair merge` / `conflict_clusters` |
| C03 | 每条遗漏都有归因四元组 | `classify_omissions` / `result_check` |
| C04 | 归因证据必须是具体值 | 遗漏行 `evidence{field, offending_value, limit}` |
| C05 | 未命中不移出清单；只有显式排除理由能离开分母 | `adjudication` + `exclusion_reasons` |
| C06 | 声称的遗漏下降必须等于 `net_new_matches` | `supplementary` 不变式 |
| C07 | 零新增命中的补检不减少残余遗漏 | `supplementary` 状态 + 残余重算 |
| C08 | 未执行的查询绝不当作结果 | 查询记录 + `result_check` |
| C09 | 弱匹配封顶为 `pending_recheck`，不计入分子 | M3 + 覆盖率 |
| C10 | 缺全文不影响命中判定；缺元数据转人工并写清缺什么 | `pending_reason` |
| C11 | 口径只有一个来源，账本记录 policy SHA-256 | 每份账本 |
| C12 | 覆盖率/遗漏率按公开位数四舍五入 | `coverage.round` |
| C13 | 弃权是输出：未分类残余与待复核必须出现并带原因 | 遗漏台账 + `uncertainties` |
| C14 | 空结果/权限/接口异常记入 `run_status`，不补造文献 | `run_status` + `operational_issues` |
| C15 | 同一输入重复运行逐字节一致 | `self_test` 确定性检查 |
| C16 | 脚本是顾问层：任何入口 exit 0，没有可拒绝合法输入的闸门 | 全部随包脚本 |

## 10 常见误判对照表

| 误判 | 正确处理 | 规则 |
|---|---|---|
| 命中记录不在参考集 → 当成遗漏 | 记 `hits_outside_refset` | G1 |
| 参考集缺标识符 → 判 `identifier_anomaly` | 只有冲突/不可解析才判；缺标识符只降低匹配层级 | G2 |
| 撤稿记录计入 `omission_rate` | 离开分母并写理由 | G3 |
| 未执行查询报告为「0 命中」 | 记 `not_executed` | G4 |
| 补检新增命中但不命中参考集 → 声称遗漏下降 | 记 `unverified_reduction` | G5 |
| 语言受限查询的遗漏改判为 `lexical_gap` | 判 `language_restricted`（补救动作不同） | G6 |
| 归因四元组留空 | 写 `unknown` 并在 `abstain_reason` 说明 | G7 |
| 窗口年份不可解析 → 编一个窗口 | 记 `null` + `window_unparsable` | C12/G7 |

## 11 EX01 走查（作者自编合成案例）

1. 材料：范围说明、2021 系统综述的已知集 12 行、查询执行日志（Q1 roll=initial、Q2、Q3 未执行、Q4/Q5 补检）。
2. 冻结：12 行 → K12 `duplicate_of:K04` 归并 1 条、K11 `state=retracted` 排除 1 条 → `eligible = 10`，
   `refset_version = refset@…`。
3. 命中判定：K01/K02/K04/K05 由 M1（标识符）命中，K03 由 M2（标题+作者+年份）命中 → `matched = 5`；
   K10 标题相似但作者年份不一致 → `pending_recheck`；K06/K07/K08/K09 → `omitted = 4`。
   `coverage = 0.5`、`omission_rate = 0.4`。
4. 分类：K06 `lexical_gap`（"short chain fatty acid"/"scfa" 不在词表）、K07 `window_truncated`（2012 在
   Q1 窗口 2015–2026 之外）、K08 `source_not_indexed`（`indexed_in=embase`，embase 声明的查询未执行）、
   K09 `field_gap`（"intestinal permeability" 在摘要，而 Q1 字段只有 title）。
5. 补检：Q4（`derived_from_class=lexical_gap`，扩展到 title+abstract+keywords，窗口 2012–2026）命中 K06 →
   `net_new_hits=1`、`net_new_matches=1`、`omission_delta=1`（已核实）→ `improved`；Q5 换序重跑无新命中 →
   `no_new_hits` + `unverified_reduction`（声称下降 1 未被核实）。
6. 结果：`coverage = 0.6`、`omission_rate = 0.3`、残余遗漏 3（K07/K08/K09）各带归因与补救建议；
   分级 `sufficient`（0.6 ≥ 0.6，未分类占比 0）。

## 12 第二位复核者流程与自查清单

1. 用 `scripts/result_check.py` 回读：`verdict` 只可能是 `clean`/`review`；`review` 是复核提示。
2. 用 `scripts/evidence_check.py` 复验引用与哈希：引用必须在材料里逐字找到（空白折叠后）。
3. 用 `scripts/query_plan.py` 检查计划：所有来源有查询、所有概念被覆盖、计划里的查询 `executed=false`。
4. 自查：分母来源是否为冻结参考集？每条未命中是否有四元组与具体证据？补检下降是否与新鲜命中一致？
   未执行查询是否被当作结果？空结果/权限/接口异常是否进了 `run_status`？弃权项是否出现在结果里？
5. 抽检：`closed_loop.second_pass` 记录抽检行数、一致数与不一致队列；不一致以证据更强者为准。
6. 确定性：同一输入重复运行必须逐字节一致（`scripts/self_test.py`）。

> 本协议覆盖范围限于**检索覆盖率与遗漏分析**：不做数据库接入、不做全文阅读、不替代系统综述的
> 正式纳排流程、不判定科学结论是否成立。
