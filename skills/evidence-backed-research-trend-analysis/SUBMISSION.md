# SUBMISSION — 研究前沿与趋势分析 Skill

## 好任务（这道题解决什么真实问题）

科研人员判断一个方向“现在做到哪、往哪走、哪里还空着”时，常见的失败是：把检索结果前几条当“前沿”，把关键词热度当“趋势”，把术语换说法当“新兴主题”，把总被引当“代表作”，把“没检索到”当“研究空白”。这些都是**结论先于证据**。

本作品把这件事做成一个可复核的最小流程：所有趋势数字都由作者录入的文献记录表**纯函数式计算**得到，所有演化/空白主张都必须带可解析的来源定位与原文片段，否则校验直接失败；无法确定的项一律显式写成 `partial` / `unknown`，而不是用流畅文字掩盖。

## 好作品（怎么用、关键流程、输入输出、适用条件）

Skill 名为 `evidence-backed-research-trend-analysis`，协议四步：

1. `prepare`：清点 `/input` 下真实材料、归一化已有结构化记录、发现 `output_contract`、生成可编辑的 `/app/work/analysis.json` 脚手架，并先写出诚实的 partial `result.json`。
2. `author`：Agent 阅读**实际来源**，为每个来源写一行记录（年份、口径、主题、来源类型、可访问性、至少一条带确切片段与定位的证据），可选地补充有证据的 merge/split/term-drift 关系与 gap/conflict 主张。
3. `finalize`：脚本确定性地派生四类产物并适配契约。
4. `validate`：重算所有计数、解析每条证据指针，失败即拒绝。

四类产物：

- **时间趋势**：按声明口径（printed/online/preprint）统计年度产出、同比增速、CAGR、最小二乘斜率；`statistics` 额外给出斜率标准误与 95% 置信区间、R²、以及逐年 Poisson 计数区间，`changepoint_rule` 列出全部阈值；用“持续 ≥2 年的水平跃迁”识别拐点，单年尖峰只记为 fluctuation；对所有口径重算并给出 `basis_changes_conclusion`。少于 3 个不同年份时 `trend_supported=false`，只给描述性快照，绝不报趋势。
- **主题演化**：主题首/末年份与逐年计数；appearance/decline 由计数派生；merge/split/term drift 仅在有原文证据时接受，否则列入 rejected；同义词/缩写先作为 `merge_candidates` 候选列出，只有作者提供**可解析原文证据**的 `topic_aliases` 才真正归并，并记录 `topic_merge_map`；阶段由拐点或显式声明（含依据+证据）划分。
- **代表作**：按阶段、按主题取最早（首创）与最新（活跃）记录，加上跨主题桥接工作；仅在语料真的提供被引数时才使用被引领先项；每件入选作品带 `justification`，超出上限的候选列入 `capped_out` 而**不静默丢弃**；`citation_handling` 说明被引口径与缺口。
- **研究空白**：每条空白必须有 `raised_by`、空的 `resolved_by`、`checked_scope`、纳入/排除条件与 `absence_statement`，并显式标注 `not_global_absence: true`；“反复提出”需 ≥3 条跨 ≥2 年或 ≥2 阶段的记录。

另附独立、可复算的完整性产物：`coverage_table`（逐年/逐阶段/主题×阶段覆盖表）、`screening_protocol`（检索式与纳排协议、逐篇处置）、`run_manifest.change_records`（无时间戳的确定性变更记录）。

输入：`/input/case.json`、`/input/task.md` 与其中列出的真实材料。输出：`/app/output/result.json`（保留契约全部字段与精确 `case_id`）及审计产物（趋势表、主题演化、空白、覆盖声明、证据矩阵、契约映射、报告）。依赖：Python 3.9+ 标准库，无网络、无安装。

每个结果还带机器可读的 `refusals[]`（如 `TREND_NOT_SUPPORTED`、`AMBIGUOUS_DATES`、`DUPLICATE_RECORDS`、`NO_DEFENSIBLE_GAP`、`REJECTED_TOPIC_ALIASES`）；契约形态自动识别（flat / nested / array / field-list / rubric / checklist），`case_id` 可在多层寻找并在 `contract_mapping.json` 记录指针。

适用：有限语料 + 明确研究问题 + 要求时间趋势/主题演化/代表作/空白的题。不适用：实时/全球检索、系统综述全文筛选、统计 meta 分析。

## 好效果（对照与可验证性）

- **对照口径**：同一组固定案例下，基础 Agent 直接回答，通常只能给“前沿清单 + 关键词热度 + 高被引”，无法给出可复算的年度分布、拐点判据、口径敏感性、阶段依据与空白排除证据；加载本 Skill 后，这些都由脚本强制产出并可在 `validate` 中独立复算。
- **公平性**：脚本不增加检索次数，只做本地确定性统计；同一输入与策略下产物字节级一致，可重复运行对照。
- **可验证性**：`tests/run_tests.py` 104 项确定性检查（拐点/尖峰/口径/缺失年份/证据真伪/空白门禁/契约适配/契约形态/案例 ID 发现/歧义日期/重复记录/主题别名/覆盖表/趋势统计/检索协议/代表作理由与上限/变更记录/端到端/确定性/负例 + 45 项合成案例形态矩阵）与 `tests/validate_package.py` 包体审计全部通过；真实运行的回执见提交目录的 `evidence/`。
- **效率**：年度统计、口径重算、阶段划分、代表作覆盖与空白门禁全部脚本化，避免“手工补年份 / 重新统计 / 反复核对”。

本说明只描述方法与本仓库可复现的检查，不宣称任何官方分数或全球完备性。
