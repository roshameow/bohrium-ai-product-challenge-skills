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
**改得对**（label/ref/cite/bib/float/章节层级/模板逐项检查）、**交得可用**
（可编辑源码树 + 变更记录 + 建议修复）、**复现得了**（记录引擎、轮次、宏包、
命令与日志摘要，且同输入结果字节确定）。

## 好作品

**方案一句话**：一条命令把 `/input` 的 `.tex` 稿件或材料变成
`/app/output/manuscript/` 可编辑源码树，输出带逐条证据的 `result.json`、
`summary.md`、`structural-report.json`、`provenance.json`、
`compile-report.json`、`changes.json`；Agent 可继续编辑源码、补充 claims 或
`@source` 标记后重跑，已有编辑不会被覆盖。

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
   JSON/markdown/text、图形；有 `.tex` 则原样复制为可编辑树（保留子目录），
   没有 `.tex` 但有材料则组装 `main.tex` 并为每段写入
   `% @source <locator> :: <verbatim quote>`；已有输出稿件默认保留，
   `--refresh-manuscript` 才从 `/input` 重建。
2. **确定性结构检查（16 项）**：文档结构、环境配对、括号与数学定界符、章节层级
   与必填章节、front-matter 必填字段、标签唯一、引用解析、文献键解析、`.bib`
   文件/键/必填字段、浮动体 caption/label/graphic、include 解析与环、模板类
   一致性、占位符扫描、provenance 覆盖、编译诚实性。每项检查和每条问题都带
   `{field, offending_value, limit}` 归因；`suggested_fixes[]` 给出文件行号与
   具体修改建议，不静默改稿。
3. **逐段来源映射**：JSON 用 JSON pointer、文本用行区间、`.bib` 用字段定位；
   支持显式 `@source` 标记、自动逐字片段匹配（>=12 字符，CJK >=8）和 Agent
   claims 账本（`work/latex-claims.json`），引文必须逐字存在于声明定位。
   材料/文献绑定优先于草稿绑定；正文与浮动体中的数字必须能在材料/文献中找到，
   否则记为 `unsupported_number` 弃权；`change_records` 用行级 diff 记录相对
   输入的增删改。
4. **编译诚实性**：探测 `pdflatex/xelatex/lualatex/latexmk/tectonic` 及
   `bibtex/biber`；没有工具链时报告 `toolchain_unavailable`、
   `verified_by=static_structural_only`、不声称 PDF；有工具链时按提示/偏好选
   引擎，限时多轮编译并在需要时跑文献工具，解析真实日志（首错 primary、后续
   cascade、缺宏包/缺类/缺字体/未定义命令/数学错误/权限等分类），只有返回码 0、
   无解析错误且 PDF 头部为 `%PDF-` 才标记 `compiled`。
5. **回读**：`result_check.py` 重新核验字段、归因 basis、`measured` 与真实数组
   一致、产物哈希、provenance 引文、编译诚实性和契约字段；只给 pass/review
   建议，**恒 exit 0**。

**输入**：`/input` 下 `case.json`、`task.md`、`.tex`、`.bib`、模板、材料
JSON/markdown/text、图形。**输出**：`/app/output/` 下 `result.json`（含原
`output_contract` 全部字段与 `case_id`）、`summary.md`、
`structural-report.json`、`provenance.json`、`compile-report.json`、
`changes.json`、`manuscript/` 可编辑源码树。

**异常处理**：缺输入/空输入 → `unable_to_judge`；缺必需字段/章节 → critical
abstention + `insufficient_evidence`；缺宏包/字体/类/权限 → 编译错误分类并标
primary/cascade；无 TeX 工具链 → `toolchain_unavailable` 不声称 PDF；非法
marker/claim → 拒绝并记 abstention/decision；缺 .bib/图形/include → 对应检查
问题；所有路径恒 exit 0，弃权是**输出**而非拒答闸门。

**适用条件与限制**：适用于单文件或多文件 `.tex`、带/不带模板、有/无材料、
需结构核验与来源溯源、需诚实编译状态的学术写作任务；是轻量 TeX 结构分析器，
**不是完整 TeX 宏展开器**（不执行宏、不求值条件、不渲染版式/列宽）；无真实
TeX 发行版时只做静态核验；定位为材料 JSON pointer/行区间/`.bib` 字段，没有
PDF 页码；官方固定案例/白板/模型对照/官方分数由平台提供，本包不编造；包内
A/B 是合成夹具上的确定性脚本示意。

**创新点**：
1. **工具链诚实编译状态**：真实探测 + 限时多轮 + `%PDF-` 魔数校验；缺失时
   显式 `toolchain_unavailable`/`static_structural_only`，不伪造“编译通过”。
2. **引文逐字核验的来源映射**：显式标记/自动片段/claims 三种绑定都走同一
   逐字核验；材料覆盖率与不支持数字弃权，可逐条回查。
3. **根因优先的错误分诊**：真实 `.log` 解析将首个错误标为 primary、后续标为
   cascade，并按缺包/缺类/缺字体/未定义命令/数学/权限分类。
4. **确定性结构目录 + 归因 basis + 回读**：16 项检查、建议修复、行级 diff、
   `measured` 实时计数，所有决策带 `{field, offending_value, limit}`。

## 好效果

**包内实测（合成夹具，非官方分数）**：

- **EX01 正常样例**（示例输入，非官方固定案例）：16/16 检查通过，
  `status=verified_static`；provenance `units_bound=9/9`、`coverage=1.0`、
  `material_coverage=1.0`；`compile=toolchain_unavailable` 且
  `claims_compiled_pdf=false`；回读 21/21 通过。见
  `examples/example-case/EX01/expected/result.json`。
- **EX02 缺陷样例**：检出未闭合 itemize、未配对 `$`、章节层级跳级、重复
  label、未定义 `\ref`/`\cite`、`.bib` 缺字段、浮动体缺 caption/label、
  缺失图形、TODO 占位符、未支持数字 77.7；`status=insufficient_evidence`
  （缺 abstract 与必需章节，critical abstention），回读 21/21 通过。见
  `examples/example-case/EX02/expected/result.json`。
- **同输入示意 A/B**（`examples/illustrative/ab.json`，脚本化基线代理 vs
  真实 pipeline，同一评分函数与权重）：示范性加权分 **19.0 → 96.66**
  （delta 77.66）。该对比是合成夹具上的确定性脚本示意，**不是任何大模型的
  真实运行，也不是官方分数**。
- **确定性与资源**：同输入两次运行 `result.json` 字节一致；14 种输入形状
  （含空目录、坏 JSON、二进制、材料组装、模板不匹配、长段落、非法 claims）
  全部完成且 exit 0；~3x 样例资源守卫（37 units）实测 wall ≈0.03 s、
  峰值 RSS ≈20.5 MiB（低于 60 s / 512 MiB 门限，数值见 `VALIDATION.md`）。
- **效率增益未测（not measured）**：没有在真实任务上测量减少查宏包/反复编译
  的时间；不把资源守卫耗时当作效率增益。官方 3 案例 × 3 次重复的模型对照
  由平台运行，本包不声称其结果。
