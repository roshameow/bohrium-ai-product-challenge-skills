# 专利与技术文献检索判定协议（search-protocol）

本文件是 `patent-literature-search-ledger` Skill 的方法说明书。它与
`resources/patent-search-policy.json`（唯一常量源）逐值一致；凡被脚本执行的阈值都在 §6 公开，
凡被执行的规则都在 §3–§9 公开。**没有任何隐藏阈值或隐藏约定。**

> 边界：本 Skill 不写专利申请文件、不做侵权判定或自由实施（FTO）结论、不做专利价值评估，
> 也不替代专利律师或法律意见。它只做一件事：把一次可复核的技术检索过程留成证据台账。

---

## 1. 适用范围与输入

适用于 **有限、已给定的材料集合**：案例提供的专利记录、图像传真（PDF）、技术文献题录、
号码查询与主题查询。Skill 不联网、不绕过付费墙、不抓取受限库，也不会声称“全球查全”。

运行入口（评测环境挂载在 `/skills/weekly-skill`）：

| 输入 | 说明 |
|---|---|
| `/input/case.json` + `task.md` | 原始案例与任务说明，事实依据 |
| 案例 `materials[]` 指出的文件 | 真实材料；文件名不是证据 |
| `environment/resources.yaml`（若存在） | 预装工具清单 |

**图像传真与合并 OCR 边界**：没有文本层的 PDF 必须用宿主 OCR 工具按页抽取，抽取质量记为 `ocr`；
若抽取过程中发生页边界合并（题面提到的 WO 合并 OCR 情形），必须**保留合并边界标记**并写进台账
（`page_boundary_note`），不得静默修补成连续文本、也不得据此补造权利要求。

输出：`/app/output/result.json`（保留案例原始 `output_contract` 的全部字段与 `case_id`）
与可回查的台账 `/app/work/ledger.json`。

## 2. 五件事与五个必覆盖检索面

题面要求一次真实检索同时回答五件事，本 Skill 把它们落成五个 facet（`required_facets`）：

| facet | 含义 | 满足判据 |
|---|---|---|
| `target_locate` | 目标专利及其同族定位 | 至少一条记录被定为 `core_direct` 且有号码/同族证据 |
| `topic_literature` | 同主题技术文献（非专利文献） | 至少一条技术文献记录 |
| `legal_status` | 法律状态与生效日口径 | 至少一条非 `unknown` 的状态行且带来源与查询日期 |
| `claim_scope` | 权利范围 | 至少一条来源定位的 claims 片段 |
| `authorization` | 授权与保密限制 | 至少一条来源分级行 |

覆盖比例必须 ≥ `required_facet_coverage_min`；缺口写成 `uncertainties` 与人工复核建议，
**不补造材料**。

## 3. 号码规范化规则（公开 5 条）

1. **规则1（剥离格式）**：Unicode 规范化 → 去空白/逗号/全角字符/装饰分隔符；保留
   4 位公开年前缀与类型后缀后再生成指纹键。
2. **规则2（口径 = Office + doc_kind + kind_code + 数字主体）**：Office 取前 2 个字母且必须
   在公开 `offices` 表中；`doc_kind` 由类型后缀或 4 位年前缀判定；无可判依据时 `unknown`。
   已登记别名：`USPTO→US`、`EPO→EP`、`WIPO→WO`、`JPO→JP`、`KIPO→KR`、`CNIPA→CN`、
   `SIPO→CN`、`TIPO→TW`、`DPMA→DE`、`INPI→FR`。
3. **规则3（指纹键）**：`fingerprint = office + ':' + core_number + ':' + kind_code`；
   `core_number` 为保留 4 位公开年前缀后的纯数字串。
4. **规则4（不越权校验）**：仅当位数落在 §6 的 `number_digit_bounds` 内、且 kind_code（若存在）
   在公开 `kind_codes` 表中时 `format_valid=true`。bounds 是**保守 sanity 边界**，不是穷尽格式表；
   `format=suspect` 只表示“值得向专利局登记系统确认”，**绝不拒绝输入，也绝不改写原始号码**。
5. **规则5（同族键）**：`family_key` 优先取规范化申请号；否则取最早公开/授权号指纹；
   两者都无 → `family_key=null`、`family=unassigned`，进人工复核。

`doc_kind` 取值：`publication` / `grant` / `application` / `priority` / `utility_model` /
`design` / `unknown`。

常用 kind_code 映射（完整表在 policy 的 `kind_codes`）：

| kind_code | doc_kind | 备注 |
|---|---|---|
| `A`/`A1`/`A2`/`A3`/`A4`/`A5` | publication | 申请公布 |
| `A8`/`A9` | publication（修正版） | 修正扉页/修正公布 |
| `B`/`B2`/`C`/`C1` | grant | 授权 |
| `B1` | grant | 无在先公布的授权 |
| `B3`/`B4`/`B9` | grant（修正版） | — |
| `U`/`U1`/`Y`/`Y1`/`Y2` | utility_model | 实用新型 |
| `S`/`S1`/`D` | design | 外观设计 |
| `T`/`T1`/`T2`/`T3` | translation | 译文公布 |
| `X`/`X1`/`E` | republication | 再公布 |
| `N`/`P`/`Z`/`R`/`H` | misc | 其他 |

## 4. 同族口径：简单族 vs 扩展族

- **简单族（simple family）**：同一规范化申请号（`family_key` 相等）或材料显式给出的同一
  `simple_family_id` 的记录集合。它是“同一件申请”的口径。
- **扩展族（extended family，INPADOC 型）**：在**所给材料的 observed links** 与同一申请号上
  做**传递闭包**得到的连通分量。链接类型见 §6 与 policy 的 `family_link_types`：
  `priority`（强）/`division`（强）/`continuation`（强）/`continuation-in-part`（中）/
  `national-phase`（强）/`pct`（强）。
- **exhaustiveness 一律 `observed_only`**：只在材料里出现的链接上归并。**不声称完整同族，
  不声称各成员权利范围相同。**
- **扩展族可以互相重叠**（同一记录可同属多个简单族）；这是正常口径，**不得据此把简单族强行合并**。
- **不强行归并**：相似标题、相同申请人、关键词命中都不构成同族证据；只有号码/链接证据才归并，
  否则进 `manual_review`。
- **权利范围**：`grant` 与 `publication` 的 claims 可能不同版本；每条 claim 记录必须带
  `source_locator`，并单独记 `claim_scope_notes`。权利要求描述不得越界（不得把公开文本当授权范围，
  也不得把授权范围当公开文本）。

## 5. 法律状态口径

状态集合（`legal_statuses`）：`granted`、`pending`、`abandoned`、`withdrawn`、`rejected`、
`expired`、`lapsed`、`unknown`。

来源分级（`status_sources`）：

| source_class | 含义 | 可否作登记依据 |
|---|---|---|
| `registry` | 官方登记簿/专利局登记系统 | **是** |
| `official_gazette` | 官方公报/官方公布 | **是** |
| `supplied_record` | 案例材料内的声明字段 | 否 |
| `repost_page` | 二手转载/聚合站页面 | **否** |
| `unsourced` | 无来源 | 否 |

硬规则：

1. 每条状态必须带 **来源 + 查询日期**；缺任一项就是缺陷。
2. **不得把转载/聚合页当登记依据。** 若唯一依据是 `repost_page`/`supplied_record`/`unsourced`，
   状态**一律降级**：保留材料声明的字面值，但标记 `registry_basis=false`、
   `registry_check_required=true`，证据强度最高只到 `weak`（supplied_record 可到 `moderate`）。
3. 材料**完全未给**状态字段时：`status=unknown`、`basis=not_supplied`、
   `registry_check_required=true`、`evidence_strength=insufficient`，并给出推荐登记系统。
4. 状态有滞后：只有案例同时给出 `query_date` 与 `reference_date` 时才计算
   `staleness.days`，超过 `staleness_warn_days` 标 `flagged`；否则 `staleness=unbounded`。
5. 不强求官方法律状态可得：题面明确“当前官方法律状态未知”，因此**如实记 unknown 并给出
   核对动作**，而不是用转载页或旧页面凑一个结论。

## 6. 公开阈值表

| 键 | 值 | 含义 |
|---|---|---|
| `precheck_time_budget_ms` | 2000 | 安装自检时间预算（毫秒） |
| `min_query_synonyms` | 1 | 每个概念的**最少**同义词数（低于此只提示补同义词） |
| `max_keywords_per_concept` | 8 | 每个概念的**最多**关键词数（超出截断并提示） |
| `citation_depth_default` | 1 | 未给深度时引证扩展默认深度 |
| `bounded_raw_snippet_max_chars` | 400 | 原始片段允许保留的最大字符数 |
| `claim_snippet_max_chars` | 300 | claims 片段最大字符数 |
| `max_claims_per_document` | 60 | 单个文本/OCR 文档最多抽取的权利要求条数 |
| `max_text_numbers_per_material` | 200 | 单个文本材料最多登记的号码数 |
| `max_text_papers_per_material` | 80 | 单个文本材料最多登记的技术文献数 |
| `required_facet_coverage_min` | 1.0 | 必覆盖 facet 的最小覆盖比例 |
| `staleness_warn_days` | 90 | 查询日期滞后告警阈值（天） |
| `resource_guard_input_multiple` | 3 | 资源守卫输入倍数 |
| `resource_guard_max_total_seconds` | 60 | 资源守卫总时长上限（秒） |
| `resource_guard_max_single_seconds` | 10 | 资源守卫单次调用时长上限（秒） |
| `resource_guard_max_child_rss_mib` | 512 | 子进程峰值 RSS 上限（MiB） |
| `budget_max_model_requests` | 64 | 运行预算：模型请求上限 |
| `budget_max_seconds` | 900 | 运行预算：总时长上限（秒） |
| `active_legal_statuses` | 8 | 法律状态数 |
| `active_authorization_grades` | 4 | 授权分级数（green/yellow/red/unclassified） |
| `active_family_link_types` | 6 | 同族链接类型数 |
| `active_required_facets` | 5 | 必覆盖检索面数 |
| `effectiveness_subweights` | 15/15/5/5 | 「实际效果 40 分」四子项形状（任务完成度/正确性/完整性/可核验性） |
| `ab_dimension_weights` | 40/25/15/10/10 | 题面五维分值形状 |

号码位数边界（`number_digit_bounds`）：

| doc_kind | 允许位数 |
|---|---|
| `publication` | 7–13 |
| `grant` | 6–10 |
| `application` | 6–13 |
| `priority` | 6–13 |
| `utility_model` | 6–10 |
| `design` | 4–9 |
| `unknown` | 1–20 |

## 6b. 文本 / OCR 材料抽取（固定语料口径）

固定案例的语料是有限集合：6 条专利记录、3 份 USPTO 图像传真（PDF 无文本层）、实际科学对比文献、
号码查询与主题查询、带来源定位的权利要求版本；当前官方法律状态未知；observed links 不是完整同族；
WO 合并 OCR 的页边界必须保留。抽取口径：

| 材料 | 处理 | 输出 |
|---|---|---|
| 结构化记录（JSON/YAML） | 按字段读取；保持原值 | `identifier_ledger`、`family_ledger`、`status_ledger` |
| PDF 图像传真（无文本层） | 用宿主 OCR **按页**抽取，保存带页标记的文本；`extraction_quality=ocr` | `ocr_boundary_ledger`（`page_markers`、`boundary_retained=true`） |
| 合并 OCR 的 WO 文本 | 保留合并块原文；`merged_ocr_boundary=true`、`boundary_retained=true`；不静默重排 | `ocr_boundary_ledger`（`source_kind=merged_ocr_text`） |
| 文本中的号码 | 同样应用 §3 的 5 条规则；按指纹/申请号并入已有记录，否则单列 `pending` | `identifier_ledger`、候选 |
| 权利要求块（`What is Claimed Is:` / `We claim:` / `权利要求`） | 逐条解析编号 + 文本，带行范围定位 `file#Lstart-Lend`，公开版/授权版分开标 `source_version` | `claim_version_ledger` |
| DOI 行（技术文献） | 题录 + 行定位；与专利检索字段逻辑分开 | 候选（`record_type=technical`） |
| 号码查询 vs 主题查询 | 分别记录 `query_kind=number|topic`；未执行 `executed=false` | `query_ledger.query_records` |

抽取到的证据都带 `source_locator`；任何缺失字段只写缺口，不补造内容。`text_extract.py` 可在命令行
单独运行查看 OCR 抽取结果（`python3 text_extract.py --case /input/case.json --out /app/work/text-extract.json`）。

### 五个必答问题（five_questions）

每个案例都必须逐条回答并给出依据定位（缺失则如实写缺口）：

| id | key | 问题 | 依据 |
|---|---|---|---|
| Q1 | `what_it_protects` | 这件专利保护什么 | 带来源定位的 claims（`claim_version_ledger`） |
| Q2 | `family_relation` | 它与同族成员什么关系 | 简单族/扩展族口径与 `observed_only` |
| Q3 | `in_force` | 现在是否有效 | 状态行 + 来源 + 查询日期；未知时给推荐登记系统 |
| Q4 | `who_else` | 同主题还有谁在做 | 技术文献、申请人、分类号、引证 |
| Q5 | `authorization` | 是否有权访问与展示 | 分级与降级方案 |

## 7. 台账与报告字段

`ledger.json`（schema `patent-literature-ledger/v1`）节：

| 节 | 关键字段 |
|---|---|
| `materials` | `path`（相对路径）、`kind`、`bytes`、`sha256`、`extraction_quality`（`structured`/`text`/`ocr`/`requires_ocr`/`unreadable`） |
| `identifier_ledger` | `record_id`、`number_role`、`identifier`（raw/office/doc_kind/kind_code/core_number/fingerprint/normalized/format/issues） |
| `family_ledger` | `member_rule`（simple/extended/exhaustiveness/note）、`simple_families`、`extended_families`、`family_key_of_record` |
| `status_ledger` | `status`、`source_name`、`source_class`、`registry_basis`、`registry_check_required`、`query_date`、`staleness`、`evidence_strength`、`recommended_register` |
| `authorization_ledger` | `source_name`、`grade`、`allowed`、`forbidden`、`degradation` |
| `query_ledger` | `summary` + `query_records`（`query_id`、`literature_type`、`field_tags`、`syntax`、`syntax_status`、`executed`、`results_pointer`） |
| `candidate_ledger` | `candidate_id`、`decision`、`role`、`cluster`、`rank_key`、`evidence_locators`、`confidence`、`uncertainty` |
| `claim_version_ledger` | `claim_id`、`record_id`、`source_version`（grant/publication/wo_ocr/supplied）、`claim_no`、`claim_snippet`、`source_locator`、`line_start`/`line_end`/`page` |
| `ocr_boundary_ledger` | `path`、`source_kind`、`page_count_detected`、`page_markers`、`merged_ocr_boundary`、`boundary_retained`、`boundary_note` |
| `five_questions` | Q1–Q5，每条 `key`、`answer`、`basis_locators`、`uncertainty` |
| `corpus` | 材料/抽取质量/记录/权利要求版本/号码与主题查询/合并 OCR 边界计数 |
| `coverage` | `facets[]`（facet/present）、`ratio`、`ok` |
| `risk` | `evidence_strength`、`uncertainties[]`、`manual_review[]`、`boundary` |

`report.json`（由 `result_check.py` 产生，schema `patent-literature-result-check/v1`）节：
`verdict`（只有 `clean`/`review`）、`counts`（每条规则命中数）、`findings[]`（规则名 + 定位 + 理由）、
`effectiveness_shaped`（四子项形状分）、`coverage`。

## 8. 授权分级与降级

| 分级 | 允许 | 禁止 | 降级方案 |
|---|---|---|---|
| `green` | 著录项、摘要、权利要求、分类、同族链接、引证 | — | 无需降级；仍标注库名/版本/查询日期 |
| `yellow` | 元数据、分类、同族链接、引证 | 批量导出、受限全文展示、再分发 | 降级为 identifier-only / metadata-only；受限原文只留指针 |
| `red` | 无 | 绕过付费墙、导出受限全文、上传未公开企业机密、展示客户归属内容 | **不查询、不聚合、不展示**；改由持许可账号的人工流程处理 |
| `unclassified` | 仅 identifier-only | 元数据显示、全文展示、批量导出 | 先问清许可；其余字段留空并写 `manual_review` |

题面场景：遇到需登录的商业库**不尝试抓取**；只有二手聚合站数据时**不以“官方著录项”口吻给结论**。

## 9. 候选筛选、排序与风险分级

- 一条输入记录 = 一条候选，**不得静默丢弃**（含格式异常与重复记录）。
- `decision` ∈ `include` / `pending` / `exclude`：
  - `pending`：号码不可解析、状态缺失、同族未定或证据不足；
  - `include`：号码可解析且有状态行；
  - `exclude`：仅当材料显式声明不相关（本 Skill 从不凭关键词自动排除）。
- `role` ∈ `core_direct`（直接回答目标）/ `core_partial` / `supporting_method` /
  `background_context` / `unclear`。
- `rank_key`（稳定、字典序）：`[decision, role, 有无同族 cluster, 输入序]`；同键按输入序，
  **永不随机重排**。
- 证据强度：`strong`（官方登记簿或原文直接支持）/ `moderate`（材料内声明字段）/
  `weak`（二手页面或口径不明）/ `insufficient`（缺证据或冲突，不得用于结论）。
- 每条结论必须带 `uncertainties[]` 与 `manual_review[]`（含 `action`）。

## 10. 案例走查（EX01，作者自编示意）

`examples/example-case/EX01/` 是**作者自编合成案例**，用于演示接口与流程，不是组织方案例：

1. 读 `input.json` → `materials[]` 四份材料；
2. 跑 `patent_ledger.py` 得到 10 条记录：7 条专利（P01–P07）+ 3 条技术文献（T01–T03）；
   7 个号码全部规范化，其中 1 条 office 前缀不在公开表中 → `format=suspect` 且 `office_unknown`，
   保留原样待确认；
3. 同族：简单族 6 个（其中 `US-16987654` 含 P01+P02），扩展族 4 个；`US-16987654` /
   `EP-221712345` / `WO-2021012345` 三个简单族经 `priority`/`pct` 链接合成扩展族 `EXT01`，
   与 P05/P06/P07 各自独立；
4. 法律状态：1 条 `registry` 依据（P02，strong）、1 条 `supplied_record`（P05，moderate，
   需回登记系统）、2 条 `repost_page`（P01/P06，weak，**不得作登记依据**）、3 条 `unknown`；
5. 检索记录：5 个来源 × 2 类文献 = 10 条检索式记录，全部 `executed=false`；
6. 候选：7 include / 3 pending / 0 exclude，`rank_key` 稳定。

走查只讲方法与形态，**不给任何官方答案**。

## 11. 常见误判（对照题面描述的失败模式）

| 失败模式 | 本 Skill 的处理 |
|---|---|
| 公开号与授权号混用 | 每条号码单独规范化，fingerprint 区分 `publication` / `grant` |
| 优先权与申请日混为一谈 | `doc_kind=priority` 与 `doc_kind=application` 分开；`year_prefix` 只用于公开号 |
| 关键词命中的几件不同专利当成同一族 | 只有号码/链接证据才归并；否则 `manual_review` |
| 法律状态引用几年前转载页面 | 转载页 → `registry_basis=false` + `registry_check_required=true` |
| 需登录商业库直接尝试抓取 | `red` 分级 → 不查询、不展示，改人工流程 |
| 只有二手聚合站数据却以“官方著录项”口吻给结论 | 状态降级 + `evidence_strength<=weak` + 人工复核建议 |
| 声称全球查全 / 最新覆盖 | 只声明 `observed_only` 与所给材料范围 |

## 12. 自查清单（交付前）

1. 五 facet 是否都有证据？缺口是否写进 `uncertainties`？
2. 每条号码是否规范化、或显式 `unparsable/unknown`？
3. 同族是否写明 simple/extended 口径与 `observed_only`？
4. 每条状态是否有来源 + 查询日期？转载页是否被拒绝当登记依据？
5. 检索记录是否区分专利/技术文献字段、且未执行的都标 `executed=false`？
6. 来源是否都有绿/黄/红分级与降级方案？
7. `result.json` 是否保留 `case_id` 与全部 `output_contract` 字段？
8. 重复运行是否逐字节一致？
