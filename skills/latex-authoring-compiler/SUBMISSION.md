# LaTeX 写作与编译（Writing 13）— 作品说明

作品目录：`latex-authoring-compiler`（Skill 本体见 `SKILL.md`）。所有脚本为
Python 标准库实现，确定性、可复跑、无网络调用；所有阈值只来自
`resources/latex-policy.json` 一处。

## 好任务

LaTeX 稿件修改是一个“看起来简单、实际处处连锁”的真实科研高频任务：改一段
正文可能同时影响数学符号、交叉引用、文献引用、浮动体编号、模板必填项和编译
轮次；把 PDF 或截图当交付物，或者在没有 TeX 环境时声称“已编译通过”，都会让
同行无法复核。真实需求是：交付**可继续编辑的 .tex 源码**，每个数字/段落能回到
材料定位，结构问题能确定性定位到文件行号，编译状态诚实可复现，材料不足或必需
元素缺失时明确弃权而不是编造。

本题值得做，因为评审和合作者需要同时得到四个保证：**编译得通**（有真实
TeX 工具链才报告 compiled，并验证 PDF 魔数；没有就说 toolchain_unavailable）、
**改得对**（label/ref/cite/bib/float/表格列数/公式编号/章节层级/模板逐项检查，
显式任务要求逐条核对）、**交得可用**（可编辑源码树 + 确定性的安全修复/补全 +
变更记录 + 待办修复建议）、**复现得了**（记录引擎、轮次、宏包、命令与日志摘要，
且同输入结果字节确定）。

## 好作品

**方案一句话**：一条命令把 `/input` 的 `.tex` 稿件或材料（JSON/markdown/文本/PDF）
变成 `/app/output/manuscript/` 可编辑源码树：先做**安全确定性修复/补全**，再跑
17 项结构检查、**显式任务要求清单（C15）**、逐段来源映射与诚实编译，输出
`result.json`、`summary.md`、`structural-report.json`、`provenance.json`、
`compile-report.json`、`changes.json`；Agent 按清单补齐剩余内容后重跑，已有编辑
不会被覆盖（`--refresh-manuscript` 才重置，`--no-repair` 可关闭自动修复）。

**怎么用（三条命令）**：

```bash
python3 /skills/weekly-skill/scripts/latex_pipeline.py \
  --input /input --work /app/work --output /app/output --json
cat /app/output/summary.md
python3 /skills/weekly-skill/scripts/result_check.py \
  --input /input --work /app/work --output /app/output --json
```

**关键流程**：

1. **清点与构建**：识别 `case.json`、`task.md`、`.tex/.bib/.cls/.sty`、材料
   JSON/markdown/text、**PDF（有文字层则用 `pdftotext` 或纯 Python 读取并记录
   页标记/提取质量；扫描件或无编码字体如实标记为未提取，不 OCR 造假）**、
   图形；有 `.tex` 则原样复制为可编辑树，没有 `.tex` 但有材料则组装 `main.tex`
   并为每段写入 `% @source <locator> :: <verbatim quote>`；组装稿用
   `\providecommand` 安全定义 `\keywords`，输入 `.bib` 会被复制并在无正文
   `\cite` 时用 `\nocite{*}` 列出参考文献。
2. **安全确定性修复/补全（默认开启，逐条留痕，可幂等重跑）**：在下一个
   section/参考文献/`\end{document}` 边界补 `\end{env}`；补缺失
   `\end{document}`；采用提供的模板 `.cls` 类；修正大小写不一致的 `\ref`；
   为唯一同名未标注章节补 `\label{sec:...}`；为未定义的 `\keywords` 补
   `\providecommand`（类/宏包已定义则为空操作）；把 `\cite` 键修正到唯一相近
   `.bib` 键（相似度 ≥ 0.85）；若必需字段/章节缺失且**所供材料中确实存在**，
   按材料补入并附 `% @source` 标记。任何不确定或材料中没有的内容一律不改，
   留给 `suggested_fixes` / `task_requirements` / 弃权记录。
3. **确定性结构检查（17 项）**：文档结构、环境配对、括号/数学定界符与数学环境
   标签（编号公式多标签、带星环境内 `\label`）、章节层级与必填章节、front-matter
   必填字段、标签唯一、引用解析、文献键解析、`.bib` 文件/键/必填字段、浮动体
   caption/label/graphic、**表格结构**（每行单元格数 vs 列声明、`p{}/m{}/b{}`
   宽度和 vs `max_table_width_pt`、`\resizebox` 缩放标记）、include 解析与环、
   模板类与 `required_files`、占位符扫描、**显式任务要求 C15**、provenance 覆盖、
   编译诚实性。每项检查和每条问题都带 `{field, offending_value, limit}` 归因，
   `suggested_fixes[]` 给出文件行号与具体修改建议。
4. **显式任务要求清单（C15）**：从 `task.md` / `case.json` 抽取明确要求（公式、
   表格、图、引用、参考文献、双语、必需字段/章节/文件、`\ref`/`\cite` 可解析），
   逐条给出 `met/unmet/not_applicable/unverifiable`、实测证据、来源定位与
   补救建议；未满足项进入 `suggested_fixes` 并把状态降为 `needs_review`，
   `summary.md` 末尾直接列出 "Remaining work to complete"。
5. **逐段来源映射**：JSON 用 JSON pointer、文本/PDF 提取文本用行区间、`.bib`
   用字段定位；支持显式 `@source` 标记、自动逐字片段匹配（>=12 字符，CJK >=8）
   和 Agent claims 账本，引文必须逐字存在于声明定位。正文与浮动体中的数字必须能
   在材料/文献中找到，否则记为 `unsupported_number` 弃权；`change_records` 用
   行级 diff 记录相对输入的增删改。
6. **编译诚实性**：探测 `pdflatex/xelatex/lualatex/latexmk/tectonic` 及
   `bibtex/biber`；没有工具链时报告 `toolchain_unavailable`、
   `verified_by=static_structural_only`、不声称 PDF；有工具链时按提示/偏好选
   引擎，限时多轮编译并在需要时跑文献工具，解析真实日志（首错 primary、后续
   cascade、缺宏包/缺类/缺字体/未定义命令/数学错误/权限等分类），只有返回码 0、
   无解析错误且 PDF 头部为 `%PDF-` 才标记 `compiled`。
7. **回读**：`result_check.py` 重新核验字段、归因 basis、`measured` 与真实数组
   一致（含 requirements/repairs）、产物哈希、provenance 引文、编译诚实性、
   任务要求与修复记录、契约字段；只给 pass/review 建议，**恒 exit 0**。

**输入**：`/input` 下 `case.json`、`task.md`、`.tex`、`.bib`、模板、材料
JSON/markdown/text/PDF、图形。**输出**：`/app/output/` 下 `result.json`（含原
`output_contract` 全部字段与 `case_id`）、`summary.md`、
`structural-report.json`、`provenance.json`、`compile-report.json`、
`changes.json`、`manuscript/` 可编辑源码树。

**异常处理**：缺输入/空输入 → `unable_to_judge`；缺必需字段/章节 → critical
abstention + `insufficient_evidence`；缺宏包/字体/类/权限 → 编译错误分类并标
primary/cascade；无 TeX 工具链 → `toolchain_unavailable` 不声称 PDF；PDF 无文字层
/提取过少 → 如实记录并当作图形，不猜测；无法确定的修复 → 留在建议/清单，不静默
改稿；表格行超列/固定宽度超限/`\resizebox` 缩放 → C11 major/minor；显式任务
要求未满足 → C15 review + 补救建议；所有路径恒 exit 0，弃权是**输出**而非拒答闸门。

**适用条件与限制**：适用于单文件或多文件 `.tex`、带/不带模板、有/无材料、需
结构核验、任务要求核对与来源溯源的学术写作任务；是轻量 TeX 结构分析器，
**不是完整 TeX 宏展开器/渲染器**（不执行宏、不求值条件、不渲染版式/列宽；表格
只做结构检查不做视觉溢出测量；公式只查环境/标签不判符号语义）；PDF 无 OCR，
PDF 定位是提取文本的行区间而非原始页码坐标；无真实 TeX 发行版时只做静态核验；
官方固定案例/白板/模型对照/官方分数由平台提供，本包不编造；包内 A/B 是合成
夹具上的确定性脚本示意。

**创新点**：
1. **安全确定性修复/补全闭环**：已记录、幂等的修复（环境闭合、模板类切换、
   唯一 label/citation 推断、按材料补必需字段/章节并带 `@source` 标记），把
   一类“能机械判定”的问题直接修好，其余留给 Agent。
2. **显式任务要求清单（C15）**：把 `task.md` 的要求变成可核对的 met/unmet
   清单 + 实测证据 + 补救建议，驱动 Agent 完成而不是泛泛描述。
3. **表格与公式结构诊断**：列声明 vs 单元格数、固定列宽和 vs 文本宽度守卫、
   `\resizebox` 缩放、编号公式标签卫生，全部带文件行号。
4. **PDF 源材料读取**：提供的论文 PDF 可直接作为材料参与溯源/组装（有文字层，
   `pdftotext` 或纯 Python），无文字层诚实记录，不猜不造假。
5. **工具链诚实编译状态**：真实探测 + 限时多轮 + `%PDF-` 魔数校验；缺失时
   显式 `toolchain_unavailable`/`static_structural_only`。
6. **引文逐字核验的来源映射 + 根因优先错误分诊 + 确定性结构目录**：所有决策带
   `{field, offending_value, limit}` 并可被回读复核。

## 好效果

**包内实测（合成夹具，非官方分数）**：

- **EX01 正常样例**（示例输入，非官方固定案例）：17/17 检查通过，8/8 任务要求
  满足，自动补 1 处 `\keywords` 定义（`define_keywords_command`），
  `status=verified_static`；provenance `units_bound=9/9`、`coverage=1.0`、
  `material_coverage=1.0`；`compile=toolchain_unavailable` 且
  `claims_compiled_pdf=false`；回读 23/23 通过。见
  `examples/example-case/EX01/expected/result.json`。
- **EX02 缺陷样例**：自动闭合未闭合的 `itemize`（记为 `close_unclosed_envs`
  修复）；仍检出未配对 `$`、章节层级跳级、重复 label、未定义 `
ef`/`\cite`、
  `.bib` 缺字段、浮动体缺 caption/label、缺失图形、TODO 占位符、未支持数字 77.7；
  `status=insufficient_evidence`（缺 abstract 与必需章节 Conclusion，critical
  abstention），5/7 任务要求满足（2 项由 C05/C06 强制），回读 23/23 通过。见
  `examples/example-case/EX02/expected/result.json`。
- **确定性修复/补全与任务要求实测（自测夹具）**：缺 abstract/keywords/Conclusion
  的稿件在材料中存在对应内容时被自动补齐并带 `@source` 标记，C05/C06 转 pass，
  回读引文逐字复核通过且重跑幂等；表格行超列/固定宽度超限/`
esizebox` 与公式
  多标签/带星环境 `\label` 均被检出并带行号；任务要求缺表格/公式/引用时 C15 报
  review 并把状态置为 `needs_review`，补齐后转 pass；合成的带文字层 PDF 被提取为
  材料并按其标题组装章节，无文字层 PDF 如实标记为未提取。
- **同输入示意 A/B**（`examples/illustrative/ab.json`，脚本化基线代理 vs
  真实 pipeline，同一评分函数与权重）：示范性加权分 **19.0 → 96.66**
  （delta 77.66）。该对比是合成夹具上的确定性脚本示意，**不是任何大模型的
  真实运行，也不是官方分数**。
- **确定性与资源**：同输入两次运行 `result.json` 字节一致；15 种输入形状
  （含空目录、坏 JSON、二进制、材料组装、模板自动修复、长段落、非法 claims、
  PDF 材料）全部完成且 exit 0；~3x 样例资源守卫实测 wall/RSS 远低于
  60 s / 512 MiB 门限（数值见 `VALIDATION.md`）。
- **效率增益未测（not measured）**：没有在真实任务上测量减少查宏包/反复编译
  的时间；不把资源守卫耗时当作效率增益。官方 3 案例 × 3 次重复的模型对照
  由平台运行，本包不声称其结果。

**为什么预期优于基础 Agent（对照设计说明，非官方分数）**：基础 Agent 往往只复制
或改写 `.tex` 文本、口头声称“已编译/已修复”，不做逐项核对；本 Skill 在同样的
输入上自动修复可机械判定的缺陷、显式列出未满足的任务要求、逐条给出带归因的
检查结果与可复核的来源引文，并对“没有 TeX 工具链/没有 PDF 文字层”如实报告。
这些差异由包内确定性脚本可复现地产生，官方对照结果以平台为准。
