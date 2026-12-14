# SUBMISSION — 文献批注整理与检索 Skill

## 好任务（这道题解决什么真实问题）

科研人员的阅读判断散落在 PDF 高亮、划线、页边批注、扫描件手写标记和网页剪藏里。真正的问题不是“抽不出字”，而是抽出来之后**回不去**：页码和位置丢失、高亮/划线/页边注被混成一类、颜色约定被抹平、笔记退化成摘抄、同一文献的多个版本把批注拆散，换一台机器结果就变。结果是这些判断无法进入后续写作与核查。

本作品把“批注 → 结构化笔记 → 可解释关联 → 可检索入口”做成一个可独立复核的最小流程，并且把**编造**当作首要失败：定位不到就留空并如实标注不确定，片段对不上原文就直接校验失败。

## 好作品（怎么用、关键流程、输入输出、适用条件）

Skill 名为 `annotation-provenance-retrieval`，协议六步：

1. `inspect`：读取 `/input/case.json`、`task.md`、真实的材料目录与 `output_contract`，不写任何状态。
2. `prepare`：清点每个文件的路径/大小/SHA-256/权限/后缀/载体，按 SHA-256 归并完全重复文件，并派生**目录层级**（父目录、深度、文件数、字节数、载体分布）；读取每个文件自己的**元数据字段**（PDF `/Info`、OOXML core properties、HTML `<title>`/`<meta>`、边注导出顶层字段、Markdown front matter）；从真实 PDF 对象、JSON/JSONL 边注导出、HTML 剪藏、DOCX/PPTX/XLSX 评论与高亮、Markdown 引文中抽取 **anchor**（页码、页内归一化坐标、原始颜色、批注类型、作者/时间戳/载体自身 id），并先写出诚实的 partial `result.json`。
3. `author`（Agent 完成）：从 `EVIDENCE_BRIEF.md` 与真实来源出发，写 `notes.json`（每条笔记绑定 anchor、可带原文片段）、`identity.json`（版本/别名，附证据）、`answers.json`（回答或显式拒绝）。
4. `finalize`：解析每个 anchor、校验每条片段是否为 anchor 真实文本的子串、生成可机器检索的 `index.json/jsonl`（词表含主题/标签/实体/来源/作者/年份/日期）、`notes.jsonl`、`links.json`，并写出关联候选（**至少共享两个独立 facet 才成立**，只共享一个术语的成对关系计入 suppressed 过度连接，作者已写的关系不重复）、变更记录（引擎/`case.json`/`task.md`/三份作者输入各自的 SHA-256，并对比 prepare 生成的脚手架，人工改动因此留下 diff），最后按 `output_contract` 适配 `result.json`。
5. `validate`：重新解析所有证据指针、页码边界、引用完整性、拒绝记录完整性与契约保留，把每一项发现写入 `evidence/validation.json` 并始终退出 0（只报告、不扣下交付物；只有“一条 anchor 都抽不出来”或必需数值/布尔契约字段无法给出时才为 `partial`）。
6. `retrieve`：按主题/标签/实体/来源/**时间**/**作者**/类型/颜色/页码检索并写出可复跑的 receipt（含 `recall_caveat`、`precision_note` 即误召回处置、零命中的含义）。

输入：`/input/case.json`、`/input/task.md` 及其列出的真实材料。输出：`/app/output/result.json`（保留契约全部字段与精确 `case_id`）及索引、笔记、关联、证据矩阵、操作/恢复记录与报告。依赖：Python 3.9+ 标准库；可选本地 `pdftotext/pdftoppm/tesseract`（仅 `--ocr` 时）；无网络。

适用：给定材料目录、要求批注提取/笔记结构化/知识关联/检索入口的题。不适用：文献检索、学术写作、目录长期归档制度建设。

## 好效果（对照与可验证性）

- **对照口径**：基础 Agent 直接读材料，通常只能给出“摘录句子 + 大致页”，无法稳定给出页内坐标、批注类型区分、颜色原文、重复文件与版本关系，也无法保证笔记论断可回到原文。加载本 Skill 后，anchor 的页码/归一化坐标/类型/颜色/来源 id 由脚本从真实文件确定性抽取，笔记片段必须通过子串校验，缺失即失败。
- **公平性**：脚本不增加检索次数，只做本地确定性抽取；同一输入产物字节级一致（`tests/run_tests.py` 断言 anchors 与 index/result 两次运行完全相同），可同输入对照复跑。
- **可验证性**：43 项确定性行为检查（含 96 MB RSS / 128 MB RLIMIT_AS 上限下的全流程资源守卫测试与超限截断诚实性检查）+ 包体审计（文件数/体积/UTF-8/JSON/无符号链接/无密钥/前端信息）全部通过；真实运行回执见提交目录 `evidence/`。
- **稳定性（内存）**：评测在内存受限进程中运行；本版对目录遍历、单文件读取、语料总量、候选/锚点数量全部设上限，JSONL 边注直接按原始字节逐行流式解析（不再整体 decode + StringIO 复制）、PDF 文本 run 只为有批注的页解码、JSON 流式落盘，超限时仍完成并在 `operations`/`result` 中如实记录省略数量（`candidate_total`/`candidates_omitted`/`truncated`）与读取截断（`read_truncated`/`bytes_read`/`bytes_total`）。此前 attempt-1 在同一 10 文件压力语料（8 MB PDF + 5 万行 JSONL）上峰值约 1251 MB、attempt-2 约 282 MB，均被平台 OOM kill；本版单进程全流程峰值约 74–79 MB（内容补全后守卫实测 75.3 MB），`tests/resource_guard.py` 在 96 MB RSS / 128 MB `RLIMIT_AS` 上限、< 8 s 内通过。
- **效率**：抽取、去重、版本标注、索引与校验全部脚本化，避免“手工补页码 / 反复核对哪句来自哪页”。

本说明只描述方法与可复现检查，不宣称任何官方分数或全球完备性。
