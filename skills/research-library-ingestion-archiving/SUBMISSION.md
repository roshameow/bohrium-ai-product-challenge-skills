# 好任务

本作品解决的不是“给文件贴几个建议标签”，而是科研资料库的真实入库与交接：在论文、预印本、正式版、补充材料、数据、扫描件、旧版分析稿和行政说明混杂时，逐一盘点文件，依据可定位证据补元数据，把“扫描器猜出来的候选”与“真正接受的事实”分开并留下逐字段对账记录，按内容哈希判断重复、按内容哈希与修改时间重建版本链，执行规范命名与事务式复制，生成可检索索引、内容寻址溯源、完整性校验的归档包、未完成操作报告和哈希门控回滚。它尤其适合题面所述“9 份真实文档 + 别名 + 行政版本说明 + 元数据 + 检索问题 + 恢复/索引操作”的固定案例。

这个任务值得做，因为同名不等于同一文件，同 DOI 也可能对应预印本、正式版或补充材料。仅靠文件名猜作者、年份、仪器型号会污染元数据；直接覆盖或删除则可能丢失版本证据；只写“全部完成”而静默跳过无权限或损坏文件会让资料更不可信。本作品不负责文献发现、全文翻译或科研结论判断，也不接入私人 Zotero/出版商账户。

# 好作品

`SKILL.md` 强制 Agent 先读取真实 `case.json`、任务、资源清单、文件树、行政说明、别名与问题，并保留原始输出契约与既有 16 项 rubric 的字段、措辞和顺序。流程为：扫描 → 覆盖引导 → 证据恢复与对账 → 冻结计划 → 事务式入库 → 版本/溯源/未完成产物 → 归档包 → 检索问答 → 验证 → 组装 `result.json` → 回滚。

`scripts/research_library.py` 只依赖 Python 标准库：

- `scan`：记录路径、目录/权限、大小、**mtime**、SHA-256、提取状态与编码、候选提示（title/DOI/arXiv/year）和内容哈希重复组；
- `propose`：生成**覆盖完备**的引导决策——每个可读文件恰好一个决定，重复文件按内容哈希标记为 `exact_duplicate`，`document_id` 由内容哈希确定；元数据一律留空、版本类型一律 `unknown`，绝不凭猜测补造；
- `enrich`：把扫描候选整理成带行定位与原文引用的**候选证据草稿**，供人工/Agent 快速复核采纳，绝不自动接受；
- `plan`：检查全量覆盖、字段证据、路径安全、假重复、ID/版本关系与命名冲突，并把**逐字段对账表**与**版本链**写进冻结计划；
- `apply`：在独立输出目录中暂存、复制、哈希复核、原子落盘，并生成 `catalog.jsonl/csv/sqlite`、`aliases.json`、`version_graph.json`、`version_chains.json`、`reconciliation.json`、`provenance.json`、`unfinished.json`、`operations.jsonl`、`recovery.json`；
- `archive`：生成确定性 `archive.tar`（成员排序、时间/uid/gid 归零）、`archive_manifest.json`（来源、哈希、保存期限、权限范围）与 `archive_summary.json`，并回读 tar 逐成员复核哈希；
- `verify`、`query`、`questions`、`rollback`：独立复核、可复现检索、从 `case.json` 抽取检索问题并逐条记录查询词/定位/命中 ID、按哈希回滚。

关键设计：`reconciliation.json` 对每个文档的每个字段给出 `hint_values`（提取提示）、`accepted_value`（有来源事实或 `null`）、`evidence`（定位符）与 `status`（`accepted`/`hint_only_rejected`/`absent`），使“元数据 vs 提取提示”的判断完全可机检。`version_chains.json` 按 mtime+SHA 排序同一 `work_id`，并记录相邻版本的字节/大小/类型/关系差异；只有 SHA-256 相同才记 `exact_duplicate`。缺失字段显式退化为 `unassigned`、`unknown`、`n.d.`、`unknown-author` 或 `untitled-<hash8>`。

# 好效果

已执行九文件端到端合成测试（`tests/self_test.py`）与入库/版本/归档扩展测试（`tests/ingest_test.py`），二者都明确标注为合成测试，不冒充组织方正式案例。`ingest_test.py` 实测：4 个输入经 `propose` 全部覆盖（3 个入库 + 1 个内容重复），对账表生成 15 条字段记录（3 文档 × 5 字段）且初始 `accepted=0`、`hint_only_rejected≥3`；补充逐字段证据后 `accepted=5`；版本链按 mtime+哈希排序并记录差异；`unfinished.status=clear`；归档 3 个成员全部回读校验通过；`result.json` 状态为 `success` 且包含 reconciliation/version_chains/unfinished/provenance/archive 摘要与指纹。`self_test.py` 实测 9 个输入、8 个独立记录、1 个字节重复、版本关系验证通过、二次 apply 幂等、回滚按哈希删除 8 个文件。具体命令与 stdout 见 `VALIDATION.md`。

这些测试证明了执行链、覆盖保证、内容哈希去重、版本链、对账、幂等、检索问答、归档完整性与恢复机制，但不等于固定案例得分，也不宣称基础 Agent 对照增益。正式案例的元数据、别名、16 项 rubric 与问题答案必须由运行时真实材料决定。扫描 PDF 时若无文本层，只在本地工具可用且允许时执行 OCR；否则诚实隔离并报告。

公开作品链接指向维护中的公共仓库目录；本包是该目录的更新候选，正式提交前必须由维护者先推送并匿名回读，使公开目录内容与本提交包一致。

## 门禁修剪（本轮）

本轮不再新增功能，而是把“检查失败就降级/中止”的 fail-closed 门禁改为“完整交付 + 诚实披露”：

- **计划不再中止整批**：`plan` 对可修复的决策问题（缺覆盖、缺 document_id/work_id/classification/version、元数据无证据、路径不安全、伪造的 exact_duplicate、重复 document_id、断裂或跨 work 的 version 关系）逐项修复，把修复写入 `plan.degradations`，仍然输出计划；只有 `decisions.items` 不是数组时才拒绝；
- **`verify`/`archive`/`rollback` 始终产出并退出 0**：发现写入 `verification.json`（`valid`/`errors`/`warnings`）、`archive_summary.errors`（`status=incomplete`）、回滚 `refused`，不再用非零退出码代替报告；
- **`result.status` 不再因隔离件、隔离目录、未回答问题、验证发现而降级**：只要产出了可索引的库就是 `success`，缺口写进 `uncertainties` 与 `result.delivery_note`（一句话列明隔离数、跳过数、失败数、未回答问题与验证发现）；`partial` 仅保留给“有操作记录但没有任何已索引文档”，`failed`/`unable_to_determine` 保留给“完全没有交付物”；
- **原样保留的不变量**：仅 SHA-256 相同才算重复；同名不同内容绝不覆盖；未读文件不编造哈希；缺字段保持 `null`/`unknown`；元数据无证据则保留并标记而非删除；版本链仍按 mtime+SHA 排序。

实验结果（`evidence/status-matrix.json`，17 个合成场景、两个完整包黑盒对比）：16/17 场景向“保留交付物”方向变化；其中 11 个科学载荷逐字节相同，另外 5 个是因为基线根本不产出计划。`evidence/equivalence.json` 进一步证明：同一计划在两包上运行时，`catalog.jsonl/csv/sqlite`、`aliases.json`、`version_graph.json`、`version_chains.json`、`reconciliation.json`、`provenance.json`、每个 `library/` 文件哈希、`archive.tar` 与整个科学载荷在 16/16 场景 SHA-256 完全一致，`result.json` 顶层键集合也一致。原有 `self_test`/`ingest_test`/`regression_test` 与 19 例形态矩阵全部保持通过。

## 内容完整性补全（本轮 attempt 4）

本轮只做“交付题面已经要求、上一版只隐含承载”的内容，不新增也不删除任何门禁、阈值、状态规则或拒绝路径，全部用真实计算补齐：

- **目录（directory tree）**：`directory_tree.json` 同时给出交付库树与来源树，含深度、每目录文件数与 `empty`/`effectively_empty` 标记；`result.directory_tree`/`result.source_directory_tree` 同步暴露；
- **权限（六要素之一）**：`permissions.json` 与 `result.permissions` 记录每个文档源文件与交付副本的权限位、可读/可写（真实 `stat()`/`os.access`），`result.evidence` 每条也带源权限位与文件类型；
- **大文件**：`large_files.json` 报告达到阈值的文件、提取状态与“文本提取被上限截断”标记；哈希始终流式，不因体积拒绝；
- **空目录清理**：`empty_directories.json` 递归判定空目录/实质空目录并给出清理候选；**绝不删除原件**；
- **压缩包展开**：`archive_members.json` 对 `.zip`/`.tar`/`.tar.*`/`.gz` 给出有界（成员数/总字节双上限）只读成员清单（名称/大小/SHA-256）；容器仍作为一个入库对象，需要展开时显式展开；
- **从文件名抽取字段**：`file_annotations[*].filename_candidates` 记录文件名 tokens/年份/DOI，`filename_hints.json` 与已接受元数据比对（`hint_matches_accepted`/`hint_only_rejected`/`absent`）；文件名候选永不自动成为事实；
- **文件类型库存**：新增 RTF、OpenDocument（`odt/ods/odp`）、Jupyter `ipynb` 与 RFC 5322 `eml` 的标准库文本读取。

证据：`tests/content_completeness_test.py`（题面要素合成的 11 文件案例，含空目录、大文件、真实 zip、中文/特殊字符名、无权限文件）全部断言通过；`tests/equivalence_attempt4.py` 在同一份 `EXAMPLE.md` 场景上逐叶对比本包与基线：**995 叶相同、0 改动、0 删除、256 叶新增、6 个新增产物、`library/` 文件与 `catalog.sqlite`/`catalog.csv`/`archive.tar` 逐字节相同**；三个指纹（inventory/decision/plan）保持不变，因为新增记录位于被指纹子集之外。原有 self/ingest/regression/19 例矩阵与 validate_package 全部保持通过。

## 稳健性升级（上一轮）

针对隐藏案例形态不可见的问题，上一轮把运行时管线按“任意合理案例形态都不崩溃、不编造”加固，并新增 19 例合成形态矩阵（`tests/case_shape_matrix_test.py`，全部通过）：

- **自适应契约映射**：契约片段可位于扁平 `output_contract`、嵌套 `spec`/`contract`、字符串字段列表或 rubric/checklist；未知嵌套键原样保留，字典型契约键提升到顶层，可识别的占位符与声明字段用真实操作数据回填，并在 `result.contract_mapping` 记录映射；
- **case_id 多位置解析**：顶层强键 > 嵌套非契约键 > 顶层弱 `id` > 仅契约内 id，覆盖 `case_id`/`challenge_id`/`meta.case_id` 等位置；
- **逐文件失败隔离**：`scan` 对单个坏文件记录 `probe_error` 而不中止全局；`apply` 遇到计划后被删除/改动的源文件时继续处理其余文件，把失败写入 `unfinished.failed_operations` 与 `refusals`，并在 `result.delivery_note` 披露；同名不同内容用确定性哈希后缀共存，绝不覆盖；
- **无问题案例不再误判**：`case.json` 没有检索问题时 `result.questions_required=false`，空答案即为完整；无法由资料库支持的问题记录 `no_catalog_match` 并写入拒绝不确定性，绝不编造答案；
- **敌意输入全覆盖**：CJK/空格/括号/`&` 文件名、零字节文件、损坏/无文本层 PDF、断链符号链接、无权限文件、7 层深目录与 >9 份文档均完整跑通。

矩阵实测状态：19 例全部 `success`，`version_edges`（含隔离件）与 `apply_isolation` 的缺口在 `result.delivery_note` 与 `uncertainties` 中披露。原有 `self_test`/`ingest_test`/`regression_test` 全部保持通过。
