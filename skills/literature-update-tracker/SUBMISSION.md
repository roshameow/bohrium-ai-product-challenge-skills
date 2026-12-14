# 提交说明 / Submission note

作品：`literature-update-tracker`（最新文献发现与追踪 Skill）。本文件说明三件事：
这道题解决什么真实问题、这个 Skill 怎么用、以及目前有哪些**可核验但非官方**的效果证据。

> 诚实声明：本文不声称任何官方固定案例得分、隐藏用例表现或平台白板对照结果。
> 平台的三个固定案例由组织方运行与评分，参赛者不应也无法在此宣称其结果。

## 好任务：为什么值得做

科研人员真正需要的不是"再搜一次"，而是"自上次看到哪儿之后，发生了什么变化"。

但"新"本身并不干净：数据库入库滞后，同一篇论文会先以预印本出现、再上线正式版、
之后又出修订版或勘误甚至撤稿；同一批结果里混着刚被索引的旧文献、跨来源重复条目
和被撤稿记录。如果把这些都当成新发现推送，订阅会迅速失去价值：重复让人不再看，
延迟提醒错过时机，误报直接消耗信任。

所以这道题的核心不是召回量，而是三件事：**每个窗口是否真的找出了相对上次快照的
新增；重复与误报是否被压住；每一次增量判定是否能拿出可回放的依据。** 这正是一个
可被 Agent 调用、可长期运行的追踪链路要解决的问题，也是本作品只做这一件事的原因。

## 好作品：是什么、怎么用

**一句话**：一个有状态的文献增量追踪器。它把"订阅配置 → 按时间窗检索/读取快照 →
与上次状态比对 → 产出新增清单 → 按策略提醒 → 留下可回放证据"做成一条真实闭环，
而不是把一次性检索改名成"追踪"。

**运行方式**（Skill 安装到 `/skills/weekly-skill`，输入在 `/input`，产物在 `/app/output`）：

```bash
python3 /skills/weekly-skill/scripts/tracker.py inspect   --input-dir /input --out /app/work/inspection.json
python3 /skills/weekly-skill/scripts/tracker.py materials --input-dir /input --out /app/work/materials.json

python3 /skills/weekly-skill/scripts/tracker.py run \
  --input-dir /input --work-dir /app/work --out-dir /app/output

python3 /skills/weekly-skill/scripts/tracker.py validate --result /app/output/result.json --input-dir /input
python3 /skills/weekly-skill/scripts/tracker.py replay   --out-dir /app/output
```

生命周期：`status` / `pause` / `resume`；批量推进：`run --max-windows N`；
证据重算：`run --force-recompute --window-id <id>`（重算不会二次推送）。

**关键设计**

| 能力 | 具体做法 |
|---|---|
| 时间窗 | 一律 UTC、半开 `[start, end)`；声明窗口 + `window_plan` + 材料自带窗口 + `retry_of`；显示时区只用于展示，不参与归属判定 |
| 水位 | 全局水位只前进；按源水位只在该源成功时前进，失败则冻结并登记 backfill 区间；只有显式 `retry_of` 行覆盖该区间且来源成功时才清除欠账 |
| 归属依据 | 优先用记录自身的 `indexed_at`/`imported_at`，否则用材料的声明窗口；`indexed_basis` 明写用了哪条规则，累计导出无法伪装成新记录 |
| 归一化 | DOI（URL/`doi:`/大小写/尾部标点）、arXiv（base 与 version 分离、旧式 id）、PMID、PMCID；非法值只拒绝，绝不截断成"像"的 id |
| 身份判定 | 共享持久标识仅在无冲突时自动归并；预印本 DOI→期刊 DOI 需标题/作者/年份支持；同标题冲突 ID 与仅标题相似都进人工复核；勘误/撤稿靠显式关系并入作品族 |
| 版本链 | `预印本 v1→v2→正式版→勘误→撤稿` 有序节点+边，并给出 `work_status`；后到的 DOI 不新建作品，只扩展 `identity_history` |
| 延迟入库 | 旧文新索引 → `late_index_backfill`，`newly_published_claim: false` |
| 重试幂等 | 两阶段提交（staging → 产物 → 提升），提交令牌由"前状态摘要+窗口+输入指纹"决定；同令牌可恢复，异令牌废弃并报告 |
| 提醒抑制 | 最低严重度、类型抑制、按作品冷却 + 严重度升级、窗口内抑制、摘要分块；`delivery_key` 内容化，重跑/重算不会二次推送 |
| 证据账本 | 一份 JSONL 串起：窗口 → 材料与 SHA-256 → 定位 → 原始行哈希 → 归一化（含作者/期刊/年份）→ 身份判定 → 查询计划 id → 变更事件 → 提醒决策 → 投递 → 水位迁移 |
| 候选与遗漏 | `candidates.json` 把每条被提供的记录列成可追溯候选集：处理结果（新作品/版本更新/已知/待复核/未投递/畸形）、窗口内排序、词面相关性依据、稳定去重键与角色、归一化明细、关系目标与证据指针；`uncertainty.omissions` 逐窗列出未成为变更的记录及原因，不把“未报告”说成“不相关” |
| 去重与归一化账目 | 每条记录带 `dedup_key`（DOI→arXiv 基号→PMID→PMCID→标题/年/作者）；同窗同键的行分 `primary` / `duplicate_source` 并给出主行指针。`dedup_report.json` 逐窗列出每个重复组（含跨来源标记），`normalization_report.json` 逐窗记录标识符改写/拒收、缺失字段、标题键冲突与日期精度 |
| 覆盖与差异 | `coverage_matrix.json` 逐窗×来源记录状态（ok/failed/empty/absent）与窗口连续性缺口，并声明召回不可由本地快照单独衡量；`diffs.json` 逐窗给出作品新增/更新、状态迁移与快照/去重键差异，任何增量可独立复算；`diff` 命令只读检索单窗增量 |
| 撤稿/勘误登记 | `notices.json` 把撤稿/勘误通告挂到其声明的目标 DOI 与被影响作品状态（retracted/corrected），通告永不并入正文记录、也不当作新文章 |
| 契约适配 | 解析 JSON-Schema / `fields` / 纯字段表；保留精确 `case_id` 与字段名类型；`case_id` 与运行状态按运行时约定必出，嵌套必填和枚举均校验；无法支持的 `$ref`/组合 schema、非空必填映射、`additionalProperties:false` 下的必要键一律"报告不降级"：写进 `contract_mapping.json` 与 `uncertainty`，不编造内容、不把已产出的结果改成 partial |
| 覆盖率声明 | 任何缺口（来源失败、材料未解析、窗口推导/断档、记录无时间）进入 `uncertainty.completeness`（`level: complete_with_gaps` + `gaps` 列表）与 `status_note`；`status` 只描述"是否产出了契约完整的结果"，不因缺口降级 |
| 诚实边界 | 零网络、零密钥；只读组织方提供的本地快照；失败源不隐藏；空窗口 ≠ 世界上没有论文 |

**输入与输出**：`/input/case.json` + 任意 `.json/.jsonl/.csv/.tsv/Key: Value` 材料（Crossref /
Europe PMC / PubMed / arXiv / 本地导入批次均可识别，PDF/XML 等只登记校验和不臆测）。
`/app/output` 产出 `result.json`、`substantive_result.json`、`change_events.jsonl`、
`alert_decisions.jsonl`、`delivery_log.jsonl`、`evidence_ledger.jsonl`、`candidates.json`、`windows.json`、
`source_checkpoints.json`、`subscription_state.json`、`alert_digest.md`、`ledger/<window>/` 等。

**适用与不适用**：适用于"有固定主题 + 有按窗口的本地快照 + 要持续增量"的场景；
不做全文阅读、不写综述、不评判单篇科学结论、不绕过任何访问限制。

## 好效果：有什么证据，以及不能声称什么

**能证明的（本地可复现）**

- `tests/run_tests.py`：100 项确定性检查全部通过。覆盖半开边界（记录恰好落在 `end`
  只属于后一窗口）、预印本与期刊版合并为一个作品族、勘误/撤稿关系链、延迟入库
  标注为 backfill 而非新发表、失败源在缺口清单中显式列出而 `status` 仍为 complete、
  显式重试清除对应欠账且未来正常行不误标、空窗口提交、跨窗口水位、
  DOI/arXiv/PMID/PMCID/日期/标题归一、冲突 ID 阻止错误合并、严格契约
  （JSON-Schema/fields/枚举/额外字段/别名/报告不降级）、重跑为零投递、`validate` 通过、
  冻结窗口 `replay` 逐 id 一致、核心产物逐字节确定，以及无网络客户端/无字节码的静态断言。
  其中 7 项（M12–M18）验证上一轮内容补全（查询计划 id、相关性依据、作者、
  候选表、遗漏清单、摘要作者行、状态不变）；新增 M19–M29 验证本轮补全：
  每条记录带稳定去重键与角色、跨来源重复行点名主行、逐窗归一化账目、
  逐窗机器可读差异（作品新增/更新/状态迁移/去重键）、逐窗×来源覆盖矩阵与
  连续性缺口、撤稿/勘误登记（目标 DOI 与被影响状态）、契约内 `deliverable_accounting`
  与产物一致、`diff`/`replay` 两个只读检索/回放命令单窗与全量均可用，状态仍为 `complete`。
- `tests/resource_guard.py`：在 10 文件真实形态语料（Crossref 300 条 + CSV 120 条 +
  JSON 导出 200 条 + 单条 preprint/EuropePMC/publisher/retry + 文本）上跑通
  `run → validate → replay`，峰值内存 **126.8 MB**（上限 150 MB）、耗时 **1.4 s**，
  远低于平台 900 s 预算。
- `tests/validate_package.py`：包体约束（≤50 文件、≤500 KB/文件、≤2 MB、UTF-8、
  无符号链接、无字节码）、必需文件、SKILL.md frontmatter、Python 内存编译、行为套件、
  凭据形态扫描，并显式拒绝平台预检不接受的 `.jsonl`/`.ndjson`/`.sha256` 等后缀。
- 同一输入 + 同一策略 + 同一 `--run-at` 下，核心产物逐字节一致（内容哈希生成事件 id 与
  投递 id），因此"可回放"不是文档承诺而是可执行断言。

**相对"一次性检索"的机制性改善（可核查，不作分数主张）**

**相对"一次性检索"的机制性改善（可核查，不作分数主张）**

- **交付格式合规**：平台预检只接受特定文本后缀；此前两版因携带 `.jsonl` 被判定
  "unsupported Skill resource" 而未进入评测。本版不再携带任何 `.jsonl`/`.ndjson`/
  `.sha256`，并把该约束写进包校验器（`tests/validate_package.py` 会直接报错），
  同时运行时仍能解析组织方可能提供的 `.jsonl` 输入。
- **有界资源**：多窗口 + 多来源语料下峰值内存 104.8 MB、1.2 s；单材料记录上限
  2000，避免大响应把内存放大。

**不能声称的**

- 没有官方三案例运行结果、没有隐藏用例得分、没有平台白板对照数据；
  也没有"实时数据库覆盖""全球最新文献"或"全领域召回"的能力。
- 未在真实生产调度上长期运行；当前证据是合成多窗口语料与确定性测试。
- 内存随记录数近似线性增长（约 0.15 MB/条）；本版把单材料记录上限设为 2000，
  组织方 9 篇文献规模的固定案例远在此之下。
- `GITHUB_URL.txt` 指向的公开仓库位置需在发布后从未登录浏览器复核一次；
  本提交包只声明链接位置，不声明其可访问性。

## 文件导航

`SKILL.md`（接口与保证）· `README.md`（安装/用法/排错）· `METHOD.md`（算法与每条规则）·
`OUTPUT_CONTRACT.md`（输入输出与契约适配）· `METHOD.md` 第 16–17 节（归一化/身份与来源语义）·
`examples/`（显式合成的最小示例）· `tests/`（行为套件、包校验、合成 fixture）·
`VALIDATION.md`（验证记录与已知限制）。
