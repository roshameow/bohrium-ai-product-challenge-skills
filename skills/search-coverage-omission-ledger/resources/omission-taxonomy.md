# 漏检分类库（omission taxonomy）

九个类别、判定顺序、所需证据、补救动作与常见真实形态。类别、标签、优先级与补救动作由
`resources/coverage-policy.json → omission_classes` 定义（单一常量源），本文件只做可读展开。

分类决策顺序固定为 **D1 → D8**（见 `resources/coverage-protocol.md` §5）。每条未命中记录最后得到：

```
{ref_id, title, year, class, class_label_zh,
 attribution: {query_id, field, source, window},
 evidence:    {field, offending_value, limit},
 remediation: {action, target_query, target_source, template_query, priority},
 confidence, status, abstain_reason, locator_chain}
```

`status ∈ open / resolved（由某次补检消除）`；`confidence` 反映该类别所需元数据是否齐全。

---

## D1 `window_truncated` — 时间窗截断（priority 3）

- **判据**：记录年份落在检索范围窗口内、但落在被归因查询的日期窗之外，该查询结构上不可能命中它。
- **需要**：`record.year`、被归因查询的 `date_window`、`scope.window`。
- **证据示例**：`{"field":"date_window","offending_value":"2012","limit":"query Q1 window 2015..2026"}`。
- **补救**：把该查询窗口扩到 `[记录年 − 1, 范围窗口末]` 并重跑；记录扩展动作。
- **真实形态**：综述纳入 2012 年基础文献，而本轮查询窗口只从 2015 起；或分年批次导入时漏掉最早一段。
- **常见误判**：把"记录比窗口早"当作"记录本身不合格"——只有显式排除理由才能离开分母。

## D2 `identifier_anomaly` — 记录标识异常（priority 5）

- **判据**：同类型标识符互相冲突（同一 DOI 两个值）或不可解析（PMID 非数字），使 M1 标识符比对无法命中。
- **需要**：`record.identifier_issues`（`conflict` / `unparsable` 及其值）。
- **证据示例**：`{"field":"identifiers","offending_value":"10.3000/m08; 10.3000/m08x",
  "limit":"one canonical value per identifier key"}`。
- **补救**：改走 M2（标题+作者+年份）或精确题名查询；冲突记录进人工裁决队列，**不静默合并**。
- **真实形态**：二次登记造成同名不同 DOI；出版商更正后 DOI 变更；导入时把两个字段拼进一个 DOI 字段。
- **常见误判**：记录**缺少**标识符 ≠ 标识异常；缺标识符只降低匹配层级，不单独构成遗漏原因（规则 G2）。

## D3 `language_restricted` — 语言限制遗漏（priority 6）

- **判据**：被归因查询带语言过滤，而记录声明的语言不在允许集合内。
- **需要**：`record.language`、被归因查询的 `filters.language`。
- **证据示例**：`{"field":"filters.language","offending_value":"zh","limit":"query G1 allows ['en']"}`。
- **补救**：去掉该查询的语言过滤，或补译该记录的关键词后重跑。
- **真实形态**：中文期刊记录以英文关键词登记，被英文-only 查询过滤掉；中英对照题名被按语言整体排除。
- **常见误判**：把语言过滤造成的遗漏改判为 `lexical_gap`——两者补救动作不同（规则 G6）。

## D4 `embargoed` — 禁运/未公开（priority 7）

- **判据**：记录声明 `availability=embargoed`，或 `embargo_until` 晚于范围窗口末，检索当时不可得。
- **需要**：`record.availability`、`record.embargo_until`、`scope.window`。
- **证据示例**：`{"field":"availability","offending_value":"embargoed","limit":"scope window ends 2026;
  embargo_until=2027"}`。
- **补救**：**检索式无法修复**；记 `defer` 并给出重跑日期（窗口末之后）。它属于"非检索可解"的残余。
- **真实形态**：多中心试验方案在注册平台 embargo 到次年；出版社"in press"未给全文。
- **常见误判**：把它算成查询设计问题，导致补检空转却报告遗漏下降。

## D5 `source_not_indexed` — 来源库未收录（priority 4）

- **判据**：记录的 `indexed_in` 与**已执行来源**集合不相交；包含"在范围里声明了但本轮没执行"的情形
  与前两种证据：`limit` 里同时给出 `executed sources` 与 `declared but not executed`。
- **需要**：`record.indexed_in`、`scope.sources`、已执行来源集合。
- **证据示例**：`{"field":"indexed_in","offending_value":"embase",
  "limit":"executed sources = ['crossref','pubmed']; declared but not executed = ['embase']"}`。
- **补救**：把该来源加入 query plan 并重跑；无权限时记 `blocked` 并写清授权需求。
- **真实形态**：指南附录把 Embase 独家收录的会议摘要当作证据；机构未订阅该库。
- **常见误判**：在范围里"声明过"就当作已覆盖——**声明不等于执行**。

## D6 `field_gap` — 检索字段限制过窄（priority 2）

- **判据**：记录的词形在概念词表里有匹配，但该词只出现在被查询字段之外（需要记录声明
  `token_fields` 标明词形所在字段，查询声明 `fields`）。
- **需要**：`record.keywords`、`record.token_fields`、被归因查询的 `fields`。
- **证据示例**：`{"field":"query_fields","offending_value":"intestinal permeability",
  "limit":"query fields = ['title']; token occurs in abstract"}`。
- **补救**：把查询字段扩到 `title+abstract+keywords`，或另立一条字段限定不同的查询。
- **真实形态**：查询只检索题名，而记录把关键概念写在摘要/关键词里；数据库把术语落在 MeSH 字段。
- **常见误判**：把字段问题一律写成"关键词不好"——补救动作完全不同（规则 C04）。

## D7 `lexical_gap` — 查询词未覆盖同义表达（priority 1）

- **判据**：记录的关键词/题名词形与**所有**查询概念及其变体都不匹配（词形比对：相等或互为子串，
  归一化后；长度 ≥ `token_min_chars = 4`；停用词剔除）。
- **需要**：`record.keywords`（或题名切分）、被归因查询的概念词表。
- **证据示例**：`{"field":"concept_vocabulary","offending_value":"acid; chain; declines",
  "limit":"query Q1 concept vocabulary has 9 tokens; none matches acid; chain; declines"}`。
- **补救**：为该概念补同义表达（近义、缩写、拼写变体、中英对应、连字符/空格互写）后重跑该查询。
- **真实形态**：综述用 "short-chain fatty acid"，本轮查询只写 "microbiota"；缩写 SCFA 从未出现在词表。
- **常见误判**：语言过滤造成的遗漏改判为词汇遗漏（G6）；或把"参考集外的命中"当成词表覆盖证据（G1）。

## D8 `unclassified_residual` — 未归类残余遗漏（priority 9）

- **判据**：按 D1–D7 逐类判定后仍无可用证据支撑具体原因（含"没有任何已执行查询可归因"的情形）。
- **需要**：无需额外元数据；但必须写 `abstain_reason`。
- **证据示例**：`{"field":"abstain_reason","offending_value":"no class-specific evidence present in the
  supplied material","limit":"each class requires the metadata listed in
  policy.omission_classes[].requires"}`。
- **补救**：转人工裁决队列，写清已知事实与缺失证据；**绝不硬凑一个原因**。
- **真实形态**：日志缺 `fields` 与 `date_window`，或参考集只有题名与年份。
- **要求**：未分类残余占比 > `max_unclassified_share = 0.25` 时运行分级降为 `insufficient_evidence`，
  这是**输出标签**而不是失败。

---

## 非检索可解的两类残余（残余遗漏说明）

| 类别 | 是否可由检索式解决 | 报告方式 |
|---|---|---|
| `embargoed` | 否 | 残余遗漏行 + `defer_or_no_action`，给出重跑时机 |
| `withdrawn_excluded` | 否（不是检索缺陷） | 离开分母的 `excluded_records` + `residual_explanations`，写明理由 |

## 类别—补救动作对照（供 `recommend_search_more` 使用）

| 类别 | `template_query` 形态 | 目标 |
|---|---|---|
| `lexical_gap` | `(<词形1> OR <词形2> OR <词形3>) [fields: title,abstract,keywords]` | 补同义表达 |
| `field_gap` | `(<题名前 60 字>) [fields: title,abstract,keywords]` | 扩字段 |
| `window_truncated` | `(<题名前 60 字>) [window: <记录年>..]` | 扩窗口 |
| `source_not_indexed` | `(<题名前 60 字>) [source: <声明的来源>]` | 加来源/取授权 |
| `identifier_anomaly` | `exact-title: <题名> [fields: title]` → 再 M2 | 绕过标识符 |
| `language_restricted` | `(<题名前 60 字>) [language: none]` | 去语言过滤 |
| `embargoed` | `no query can fix it: schedule a re-run after the embargo date` | 延后重跑 |
| `unclassified_residual` | `manual resolver` | 人工裁决 |

## 与既有做法的边界

- 通用检索日志只记录"跑了哪些库、返回多少条"，**不把未命中的已知文献写成可操作原因**；
- 数据库自身的"相关度排序"没有参考集分母，因而无法给出可核对的覆盖率；
- 系统综述的 PRISMA 流程图记录筛选去向，但其分母是**筛选流程**的记录数，不是独立冻结的已知集；
- 本分类库补的是中间那一层：**每一条遗漏 → 四元组归因 + 具体证据 + 定向补救 + 是否可解**。
