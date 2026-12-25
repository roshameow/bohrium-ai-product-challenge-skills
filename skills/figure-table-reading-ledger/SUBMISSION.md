# SUBMISSION — 科研图表解析：图表与原表的证据锚定解读账本

作品：**`figure-table-reading-ledger`** v2.0.0（入口 `SKILL.md`）
赛题：**阅读 02｜科研图表解析**（`challenge-f35e4ca5`）

---

## 好任务（解决什么真实问题，为什么值得做）

这道题的实际交付物不是一段「读后感」，而是一份**能回到材料具体位置复核的结构化读数**：
每个案例给 1 张真实图片（可能是照片/剖视示意，也可能是有坐标轴的定量图）和若干**字面原表**，
要求提取坐标轴类型与单位、刻度、图例、数据点/趋势、误差线、显著性、表头/分组/条件与全部
数值；每条主要结论要附 `paragraph_id`、**原文短引文**和条件；未报告/读不出/未提供的内容要
明确标注，不能联网补写，也不能用领域标签补造数据。

真实难点集中在四处，且都能被机检：
1. **读得准**：线性/对数轴、单位量级（mV vs V）、刻度与量程；照片/示意图没有定量对象时
   必须说「不适用」，而不是编出数据点。
2. **提得全**：scope 列出的**每张图片**与**每个原表 id** 都要有独立解析条目；只给图注、
   没给像素的图是「缺口」，不是隐藏任务，也不能构造。
3. **讲得清**：区分「图中/表中直接可读」「合理推断」「材料未报告/冲突」，并且每条结论
   能指回逐字引文与段落 id。
4. **交得出**：契约字段 `case_id / status / result / claims / uncertainties` 齐全，
   `status` 与真实覆盖度一致（全部必做对象解析 = `answered`），确定性可重跑。

基础 Agent 的典型失败正是这些：写一段总结、把估读写成精确值、把 SEM 写成 SD、漏掉原表
的 ± 与单位、把「未提供的图」当缺项、结论没有 `quote`/`paragraph_id`/`condition`。
本作品把这条链变成**可执行、可复核、可计分**的流水线。

## 好作品（怎么用，关键流程、输入输出、适用条件）

**一句话**：探针登记真实材料 → 读图者写 `readings.json`（只写真正读到的）→
确定性装配器映射到题目输出契约 → 回读审计定位待补字段；每个结论都挂在材料原文的逐字锚点上。

**固定流程（全部脚本纯标准库、恒 exit 0、cwd 无关）：**
1. `scripts/figure_scan.py probe` — 索引 `/input`：文件字节/sha256/PNG 尺寸；
   按 `organizer_supplied_scope` 核对必做图片 sha256 与必做原表 id；在 `material.json` 任意
   嵌套中找段落 id 与字面表格，逐字解析（markdown 管道表 / 空白分列表 / JSON columns+rows /
   rows-only / CSV）；列未提供对象；对每张图做像素分析（类型启发式 + basis、长直线（轴/框/
   比例尺）像素、主色与包围盒、ASCII ink 预览）并写 `probe.json` + `scan.txt`。
2. `scripts/assemble_result.py --skeleton` — 先落盘诚实基线（必做对象未解析 → `partial`）
   并生成 `readings.template.json`。
3. 读图辅助：`figure_scan.py render --box ...`（文字型读者可看结构）、
   `figure_scan.py bars --roi ... --baseline ... --calib "yp:v,yp:v" [--scale log10]`
   （**像素到数据坐标标定**，返回每个柱的 top/height/value/±0.5 px 量化误差）、
   `figure_scan.py quote --text ...`（引文 → paragraph_id）。
4. Agent 写 `/app/work/readings.json`：每个必做对象 `object_type + summary`（或
   `quantitative_applicable=false + not_applicable_reason`）；原表 `title/headers/rows/
   groups/conditions/notes`；claims 每条带 `kind/evidence/source_id/location/paragraph_id/
   quote/condition`（`inferred` 另带 `implication`）。
5. `scripts/assemble_result.py` — 生成 `/app/output/result.json`（契约字段 + `result` 内的
   `required_objects/objects/table_readings/image_readings/unprovided_objects/scope_check/
   gaps/method/evidence_index`）与 `/app/output/interpretation-notes.md`；重新核验每条
   `quote` 是否逐字命中材料（命中 `verified`，否则 `not_found` + uncertainty）；对已解析
   但没写 claim 的对象自动生成逐字可验证的 readable claim。
6. `scripts/result_check.py` — 19 项回读审计（契约字段/状态与覆盖一致/必做图片与表已解析/
   claim 七字段/引文逐字复核/表读取/不确定性/占位符/sha256/像素误差声明），输出 PASS/WARN。

**状态规则（`resources/reading-policy.json` 单一常量源）：**
`input_error`（case 缺失/不可解析）→ `insufficient_evidence`（无材料）→ `partial`（任一
必做对象未解析）→ `answered`（全部必做对象已解析；未提供的图注缺口不影响）。

**输入 / 输出**：`/input/case.json` + `/input/material.json` + `/input/artifacts/*`
→ `/app/output/result.json` + `/app/output/interpretation-notes.md`。
**适用条件**：给定材料的科研图表与原表解析、读数须可定位可复核。**不适用**：文献检索、
翻译润色、代写结论、重建未提供像素的图、用领域标签补造数据。

**关键改进（相对第一版账本式作品）**：
- 输出直接对齐题目契约与任务指令（`paragraph_id` + 原文短引文 + 条件；`claims` 逐字复核）；
- **真·栅格读图**：纯标准库 PNG 解码 + 长直线/颜色区域检测 + ASCII 渲染 + 线性/对数像素
  标定（`bars`）+ ±0.5 px 误差——文字型 Agent 不依赖视觉模型也能读真实 PNG；
- 原表**逐字抽取**（5 种存储形态），保留 `raw_object/raw_text` 与 `headers_source`；
- 必做对象覆盖用 scope 的图片 sha256 与原表 id 机检；未提供图列缺口不构造；
- 照片/示意图的 `quantitative_applicable=false` + 理由成为**被计分的输出**；
- 流程更短（4 个入口脚本 + 2 个资源文件），适配 64 请求 / 900 秒预算。

## 好效果（有无对比，效果如何）

**A. 端到端自检（可重跑，真实断言 80 项）**
`python3 scripts/self_test.py` → `SELF_TEST PASS 80/80`：覆盖 stdlib PNG 编码/解码
（400×300 柱状图、噪声照片、连线示意图）、图像类型分类、长直线检测、ASCII 渲染、
`bars` 标定恢复 50/70/80 (±0.51)、log10 标定、任意嵌套 material 解析（markdown 表 +
JSON columns/rows）、引文逐字命中/缺失、状态机（answered / partial / input_error /
insufficient_evidence）、篡改引文检测、逐字节确定性、CLI 入口 exit 0。

**B. 契约合规 A/B（同一合成 fixture，机制演示，非模型基准）**
`python3 tests/ab_demo.py` → 输出 `examples/EX01/illustrative/ab-demo.json`：

| 指标 | A 基础风格读数 | B Skill 读数 |
|---|---|---|
| `claims` 七字段齐全 | 0 / 2 | **3 / 3** |
| 引文逐字命中（`quote_verified`） | 0 | **3** |
| 原表 `groups/conditions` 条目 | 0 | **5** |
| 图片像素标定记录 `pixel_measurements` | 0 | **1** |
| `result_check` | WARN（13/16，3 WARN） | **PASS（16/16）** |

差异来自可机检的事实：A 臂数值是目测估读、无标定、无七字段、无分组/条件；B 臂每条结论
逐字命中材料、像素读数带 ±0.5 px 量化误差与标定点、原表行逐字保留。

**C. 合成示例全流程（可重跑）**
`python3 examples/make_example.py --out /tmp/figread-example` → 生成 400×300 线性轴柱状图
PNG + markdown 表 → `status=answered`、3 条 claim 全部 `verified`、`result_check` **PASS 16/16**。
示例结果与审计在 `examples/EX01/illustrative/`（明确标注 synthetic / illustrative，**不是**
组织方案例或官方答案）。

**D. 诚实边界**
- 官方 3 个固定案例、白板和正式分数由平台生成；本包不含、不猜、不写任何官方答案。
- 合成 fixture 的值（50/70/80 MPa）来自作者构造的像素几何，不代表真实科学数据。
- `figure_scan` 不做 OCR；无法从像素可靠标定或以图注/原文为准时写 `unverifiable` + 说明。
- 包体：24 个 UTF-8 文本文件（≤50），约 0.26 MB（≤2 MB），最大单文件 < 60 KB（≤500 KB），
  无二进制/符号链接/`.jsonl`/`.sha256`；`scripts/boer_preflight.py` PASS（见 `VALIDATION.md`）。
