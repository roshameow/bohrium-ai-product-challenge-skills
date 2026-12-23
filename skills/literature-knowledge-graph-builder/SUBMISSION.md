# 文献知识图谱构建（Reading 15）— 作品说明

作品目录：`literature-knowledge-graph-builder`（Skill 本体见 `SKILL.md`）。
所有算法脚本为标准库 Python，确定性、可复跑、无网络调用；所有阈值只来自
`resources/kg-policy.json` 一处。

## 好任务

科研阅读不是“给一句结论”，而是“给出结论、来源位置和原文依据，并说明哪里还
不能确定”。真实综述与实验型论文里，同一材料/方法常以全称、缩写、大小写或
别名重复出现；两篇论文出现同一个通用术语（如同一个催化剂名或方法名）并不意
味着它们用了同一物理样品、同一模型实例、同一数据集或同一实验条件。把共现当
关系、把综述转述当直接证据、把不同条件下的数值合成一个结论，都会制造看似合
理却无法回查的错误知识。

本题要求做一个可被 Agent 调用的文献知识图谱 Skill，在组织方提供的固定科研
案例上完成实际构建与复核。它值得做，因为评审和研究者需要的是：每个节点和每
条边都能回到论文的具体段落与原文短引；别名合并有依据；同名异物、条件不同或
关系无法确定能被明确记录；查询能返回子图、证据和“查不到”的原因；新论文加入
后既有编号不丢。这正是把“读文献”变成可验证科研资产的关键一步。

## 好作品

**方案一句话**：一条命令把 `/input` 中真实提供的两篇（或多篇）论文材料建成
带证据的图谱，并输出满足 `output_contract` 的 `result.json`、可读摘要、图文件
与查询结果；Agent 可在其基础上提交逐条带原文引用的 claims 账本再跑一次以提
高质量。

**怎么用（三条命令）**：

```bash
python3 /skills/weekly-skill/scripts/kg_pipeline.py --input /input --work /app/work --output /app/output --json
cat /app/output/summary.md && cat /app/work/claims-template.json
python3 /skills/weekly-skill/scripts/result_check.py --case /input/case.json --result /app/output/result.json --output-dir /app/output --input /input --work /app/work --json
```

**关键流程**：

1. **清点材料**（`kgcore.discover_input`）：识别 `case.json`、`task.md`、
   `corpus-manifest.json`、`material.json`、`primary/secondary-material.json`、
   JATS XML 与纯文本；按 manifest（DOI/标题/文件名）确定每篇论文的
   `source_id`，**不把第一篇文章的 DOI/标题/作者套到第二篇**；同一篇的多格式副
   本只在同一 `source_id` 下合并去重（`PARAGRAPH_INDEX_DEDUP`），不算跨篇证据。
2. **抽取候选**（`kg_extract.auto_extract`）：确定性的缩写定义、名词线索、指
   标数值规则、结论句线索；每个句子记录条件（温度/压力/浓度/pH/样本量/时间）
   与归属（作者自述 / 他人转述 / 未知）；**共现永远不是边**，只记录为带原因
   的弃权（abstention）；“未报告/未测量”保留为未报告弃权。
3. **核验 claims**（`kg_extract.ingest_claims`）：Agent 可给
   `work/kg-claims.json`，每条必须带 `source_id` + `paragraph_id` + 原文精确
   短引；逐条验证，失败的 claim 不成为边，而是带 `{field, offending_value,
   limit}` 的弃权；被引他人结论降级为 indirect；数字必须出现在原文引文中。
4. **建图与对齐**（`kg_build.build_graph`）：同篇只按规范化、缩写定义或已核
   验别名合并并记录 `merge_basis`；跨篇默认只记 `candidate_same_concept`，合
   并必须两侧都有已核验原文引文且类型、条件相容；条件/数值/类型/通用术语不同
   一律 `not_merged` 并写冲突记录；同关系不同条件拆成不同边。
5. **查询**（`kg_query`）：每个案例至少执行 3 个真实查询（默认 5 个：实体查
   询、关系查询、邻域、跨篇对齐/冲突、未确定项），每个查询返回状态、子图、证
   据引用与无法确定的原因；支持命令行与 JSON 查询规格。
6. **回读**（`result_check`）：对落盘材料重新逐条核验引文，检查
   `output_contract` 字段、计数一致性、状态一致性、查询/弃权/决策的归因字段
   与产物文件；只给 `pass` / `review` 建议，**恒 exit 0**，不设拒答闸门。

**输入**：`/input` 下的 `case.json`、`task.md` 及论文材料（JSON 段落、
`corpus-manifest.json`、JATS XML、纯文本均可混合）。**输出**：`/app/output/`
下 `result.json`（含原 `output_contract` 全部字段与 `case_id`）、`summary.md`、
`graph.json`、`inventory.json`、`queries.json`；`/app/work/` 下清单、抽取/建图
报告、自动候选、claims 模板与回读结果。

**异常处理**：缺输入/空输入 → `unable_to_judge` + 带归因决策；无非空段落 →
`insufficient_evidence`；坏 JSON/二进制 → 跳过并记决策；无 case.json → 目录
名回退；查询无结果 → `insufficient_evidence` + 原因；同名不同条件 → 不合并 +
冲突记录；不在任何情况下以退出码拒绝，弃权作为**输出**而非闸门。

**适用条件与限制**：适用于两篇或多篇论文、要求实体/关系/证据定位/别名归一/
冲突处置/查询/增量更新的任务。仅做确定性线索抽取（不做 OCR、不读图像与补充材
料、不推断未给出的数值）；位置是组织方段落 ID（JATS `<p id>` 或声明ID），本
包没有 PDF 页码；跨篇语义同一性默认只是候选；引用式对比需平台模型实际运行，
包内 A/B 是确定性脚本示意。详见 `SKILL.md §9` 与 `resources/failure-policy.md`。

**创新点**：

- 证据门控建图：节点/边必须有自己的原文短引并在声明段落中重新核验通过，否
  则转成带原因的弃权；
- 跨篇纪律：候选对齐、两侧已核验才可合并、条件/数值/类型/通用术语冲突与同
  关系条件拆分边；
- 增量更新保留旧节点与边编号并记录全部变更；
- 查询即回读：每案例 ≥3 个实际执行查询，返回子图 + 证据 + 无法确定原因。

## 好效果

**同输入对照（示意，确定性脚本，非任何大模型真实运行、非官方分数）**：

`scripts/ab_harness.py` 在同一合成输入上构造两臂并用同一测量函数对产物打分：

| 维度（权重） | 臂 A：基础 Agent 风格脚本代理 | 臂 B：本 Skill 管线 |
|-|-|-|
| 证据绑定（0.25） | 0.0 | 1.0 |
| 别名合并（0.20） | 0.2 | 1.0 |
| 关系方向与条件（0.20） | 0.0 | 1.0 |
| 弃权诚实度（0.15） | 0.0 | 1.0 |
| 查询可回答性（0.20） | 0.0 | 1.0 |
| **加权总分 / 100** | **4.0** | **100.0** |

差值 96.0；逐项原始测量（绑定条目数、重复节点、错误跨篇合并数、有效边数、诚
实记录数、违规数、可回答查询数）见 `examples/illustrative/ab.json`。臂 A 是
本包脚本按常见失败模式写的确定性代理（无引文核验、跨篇同名盲合、共现当关系、
无弃权、查询无证据），**不是模型运行结果**；官方对照由平台用同一批固定案例与
基础 Agent / Skill Agent 实际运行生成。

**本包内可复跑的实测（全部来自真实运行，回执与命令见 `VALIDATION.md`）**：

- 合成两篇示例 EX01（12 段落、2 来源）：13 节点、7 边（5 直接、2 转述间接）、
  20 条弃权、1 个跨篇候选对齐、3 条不合并记录、3 条冲突记录、5/5 查询已答；
  回读 `pass`、全部引文重核验 0 失败；两次运行 `result.json`/`summary.md`
  逐字节一致。
- 增量示例 EX02：保留全部 11 个旧节点与 6 条旧边，新增 3 节点 1 边，变更记录
  含保留/新建动作；回读 `pass`。
- 自测 108/108、场景套件 30/30、输入形状矩阵 232/232（13 种形状）、资源守卫
  3.0× 工作量（36 段落、42 节点、24 边）总耗时约 0.047 秒、峰值约 34.9 MiB。

**诚实边界**：以上均为本包在合成示例上的实测；不含官方案例、官方白板或官方
分数；A/B 只证明同输入下的可测量差异，不替代平台模型对照。
