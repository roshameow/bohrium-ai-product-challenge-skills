# ALIGNMENT — statement rows vs candidate

> 机器生成（`tests/gap_matrix.py`）。每行对应题面真实表格/约定中的一行；
> `partial` 行在 `note` 说明边界，不冒充满足。完整 base 对照表在证据目录 `evidence/GAP_TABLE.md`。

| 指标 | 值 |
|---|---|
| 总行数 | 38 |
| satisfied | 29 |
| partial | 8 |
| platform_provided | 1 |

| id | 题面来源 | candidate | 证据 / 备注 |
|---|---|---|---|
| R01 | task.md §2 实际效果/任务完成度 15 | satisfied | SKILL.md 工作流；scripts/eqcore.py 解析 MathML/LaTeX/plain → IR；EX01 expected/result.json（2 equations + 5 variables + 1 derivation step） — 结果来自确定性脚本处理真实输入文件，不是预制答案 |
| R02 | task.md §2 实际效果/结果正确性 15 | satisfied | canonical_latex 往返结构一致检查 S01（self_test 逐式 roundtrip）；quote 逐字校验 Y05；量纲 D01–D06；数值代入 A03；EX01 fidelity=1.0 — 结构保真与校验均为实测；未验证的声明会降级并记录 finding |
| R03 | task.md §2 实际效果/结果完整性 5 | satisfied | result.json: equations/variables/derivation(steps+assumption/approximation/boundary_condition)/checks/uncertainty；derivation-plan 支持边界条件字段；缺失时 status=partial 并说明 — EX01 示例含 2 式、5 符号、1 推导步骤、2 量纲检查、2 代数检查 |
| R04 | task.md §2 实际效果/结果可核验性 5 | satisfied | locator={file,line,xpath,source_id,quote} + verify_quote 逐字匹配；run 幂等（self_test determinism 字节一致）；scripts/result_check.py readback 196+ 检查 — XPath/source_id 来自真实 XML；行号为真实扫描位置 |
| R05 | task.md §2 使用增益/质量增益 15 | partial | examples/EX01/illustrative/ab.json (illustrative scripted, not a model run)：base=8.333 → skill=98.958（delta=90.625） — 脚本化同输入 A/B，非模型运行、非官方分数；正式对照由平台生成 |
| R06 | task.md §2 使用增益/效率增益 5 | partial | examples/EX01/illustrative/ab.json (illustrative scripted, not a model run)：manual_reconstruction_actions 10 → 0；一次 run 生成全部产物 — 代理指标为实测缺项计数（非人类工时测量），明确标注为示意 |
| R07 | task.md §2 使用增益/增益可验证性 5 | partial | scripts/ab_harness.py 在同一输入上生成两臂产物并逐项实测写入 ab.json；可本地复跑 — 仅本地脚本化对照；缺少真实模型两臂运行（平台负责） |
| R08 | task.md §2 创新增益/新增能力 5 | satisfied | scripts/eqcore.py/eq_dimension.py/eq_algebra.py/eq_symbols.py；case_shape_matrix 78 assertions across 17 shapes；self_test 248 checks — 所有能力在离线纯标准库实现，可独立复跑 |
| R09 | task.md §2 创新增益/方法改进 5 | satisfied | 符号 basis 分类 + 逐字 quote 校验并降级；{field,offending_value,limit} 决策记录；单一常量源 resources/equation-policy.json（precheck 镜像 32 项）；三态 verdict 与诚实 partial — 降级阶梯与决策字段在 resources/symbol-basis-rules.md 与 SKILL.md 有说明 |
| R10 | task.md §2 创新增益/创新证据 5 | partial | self_test 248/248、case_shape_matrix 78/78、resource_guard 3x 实测、A/B（示意）measured — 只与脚本化 naive baseline 对比；未与外部工具或官方白板做基准比较 |
| R11 | task.md §2 可靠体验/调用与易用性 3 | satisfied | SKILL.md YAML frontmatter + 触发条件 + 逐步命令 + 输入输出契约；result.md 人类可读报告；result_check.py 回读 — 命令以 `python3 -X utf8 /skills/weekly-skill/scripts/...` 写死路径并验证可从不同 cwd 运行 |
| R12 | task.md §2 可靠体验/运行稳定性 4 | satisfied | case_shape_matrix 17 shapes（MathML/LaTeX/plain/unicode/矩阵/根式/分段对齐/缺失分支/畸形 XML/空输入）；determinism 字节一致；resource_guard PASS — 全部脚本恒 exit 0（advisory） |
| R13 | task.md §2 可靠体验/异常处理 3 | partial | 截断/畸形/未知名命令→P01/P02/P03/P04；歧义→P05/P06/P07；缺单位→Y02+uncertainty；代入无解/缺值→A04/A05 skipped 不填 0；缺失公式分支→insufficient_evidence — 模糊图像 OCR 与权限问题由平台工具/Agent 处理；脚本只声明限制（SKILL.md 限制节），不内置 OCR |
| R14 | task.md §2 生态贡献/文档完整性 3 | satisfied | SKILL.md、README.md、METHOD.md、OUTPUT_CONTRACT.md、VALIDATION.md、resources/protocol.md、resources/failure-policy.md、resources/symbol-basis-rules.md — 依赖：Python 3.9+ 标准库；版本 1.0.0；policy 单常量源 |
| R15 | task.md §2 生态贡献/资源可复用性 4 | partial | 可复用：scripts 12 个、tests 5 个、examples EX01/EX02（合成）、symbol-notes/derivation-plan/substitutions 模板、ab_harness — 不含真实论文公式图像题集与外部 LaTeX 参考答案集（合成示例替代，标注 illustrative） |
| R16 | task.md §2 生态贡献/分享推广价值 3 | partial | METHOD.md 方法、examples/EX01/EX02 合成案例、case_shape_matrix 形状矩阵、A/B harness — 未建立公开 benchmark 数据集；示例为作者自编合成 |
| R17 | task.md §2 GitHub 公开作品链接 5 | platform_provided | outputs/GITHUB_URL.txt 第一行已写精确目录 https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/paper-equation-audit；预检校验第一行 — 本 worker 不发布；需主 Pi 发布后匿名回读确认 |
| R18 | task.md §3 交付材料/Skill 本体 | satisfied | outputs/SKILL.md（有效 name/description frontmatter，工作流、输入输出、异常处理）；examples 仅合成示例并标注；pipeline 读取真实 /input 运行 — 包内无组织方答案或预制正式结果 |
| R19 | task.md §3 交付材料/运行必需的脚本与资源 | satisfied | scripts/（12 个纯标准库脚本）、resources/equation-policy.json（阈值/单位/函数/规则单一来源）、模板字段见 METHOD.md；无外部依赖、无个人路径 — 所有脚本从 __file__ 解析 skill root，无绝对个人路径；validate_package 实测文件数/字节 |
| R20 | task.md §3 交付材料/使用与方法说明 | satisfied | SKILL.md（命令/契约/限制/自查）、METHOD.md、OUTPUT_CONTRACT.md、resources/protocol.md、resources/failure-policy.md、VALIDATION.md（实测数字） — VALIDATION.md 由实测产物生成，不含意图数字 |
| R21 | task.md §3 交付材料/最小调用示例 | satisfied | examples/minimal-example.md、examples/README.md（明确标注 synthetic/illustrative）、examples/EX01、EX02（input + expected 实测）、EX01/illustrative/ab.json — 每个示例文件均写明不是组织方案例、不是官方答案 |
| R22 | task.md §3 输出要求/阅读解析结果 | satisfied | result.json equations[] {equation_id,source_id,origin_format,locator,canonical_latex,structure_digest,metrics,ast} — AST 为声明式结构形式 equation-ir；canonical LaTeX 可往返 |
| R23 | task.md §3 输出要求/证据与边界 | satisfied | locator file/line/xpath/source_id/quote；uncertainty[] {id,field,reason,basis}；无法判断→status=partial/insufficient_evidence/unable_to_judge + status_reason；未报告项不填值 — 对缺失值保持 null，result_check 校验未捏造 |
| R24 | task.md §3 输出要求/运行状态 | satisfied | status ∈ {answered, partial, insufficient_evidence, unable_to_judge}；status_reason；result.md 列出 findings/uncertainty/limitations；无拒答路径（所有脚本恒 exit 0，缺失以状态输出） — abstention 是输出而非拒绝门 |
| R25 | task.md 提交说明/SUBMISSION.md | satisfied | outputs/SUBMISSION.md 三节：好任务 / 好作品 / 好效果（含示意 A/B 与诚实标注） |
| R26 | task.md 提交说明/文件类型与凭据 | satisfied | validate_package.py / precheck.py 实测：全 UTF-8 文本、无二进制、敏感模式扫描（api key/token/手机号/家目录路径）0 命中；包内无 pdf/docx/pptx — 证据在 evidence/validate_package.json 与 evidence/preflight.txt |
| R27 | task.md 提交说明/GITHUB_URL.txt | satisfied | outputs/GITHUB_URL.txt 第一行精确链接（precheck + validate_package 均校验） — 发布动作由主 Pi 完成 |
| R28 | Harbor 技术提交约定/Skill authoring task | satisfied | outputs/SKILL.md（提交根即 outputs/）；examples 全部标注 synthetic illustrative；无组织方案例结果 — evaluator 将 Skill 安装到 /skills/weekly-skill 运行固定案例 |
| R29 | Harbor 技术提交约定/Skill 安装位置 | satisfied | SKILL.md 全部命令使用 /skills/weekly-skill/scripts/...；脚本用 Path(__file__).resolve().parent.parent 解析 skill root；case_shape_matrix 以 cwd=/tmp 运行验证 — 已实测不同 cwd 与 `python3 -X utf8` 调用 |
| R30 | Harbor 技术提交约定/输入路径 | partial | pipeline 默认 --input /input，真实读取 case.json/task.md/*.xml/*.md；Agent 用平台 pdf-text 工具抽取后放 work 目录，corpus 扫描 work:/… 文本 — 离线脚本不内置 PDF/图像解析、不做 OCR；PDF 文本抽取依赖平台工具与 Agent 按 SKILL.md 写 work 上下文 |
| R31 | Harbor 技术提交约定/输出路径与契约 | satisfied | 默认 --work /app/work --output-dir /app/output 写 result.json + result.md；case.json output_contract 逐字段映射（policy contract_field_map）；case_id 始终在 contract；不可映射必填字段→null+H03+uncertainty+partial — R31 已由 self_test contract 映射与 unmappable 用例覆盖 |
| R32 | Harbor 技术提交约定/诚实性 | satisfied | result.json: status/status_reason/sources/uncertainty/change_records/limitations；无值不填 0（result_check 强制校验）；A/B 明确标注示意 — 所有报告数字来自实测产物 |
| R33 | Harbor 技术提交约定/预算 | satisfied | Skill 纯标准库、无模型/网络调用；resource_guard 实测 ~0.2 s / ~27 MiB；SKILL.md 不声称官方分数 — 预算由平台强制，Skill 仅提供轻量确定性脚本 |
| R34 | Harbor 技术提交约定/对照与白板 | satisfied | 包内无 hidden tests/whiteboard；A/B 仅为 illustrative 脚本化同输入对照并明确标注 — 正式 3 案例×3 重复对照由平台生成 |
| R35 | Harbor 技术提交约定/资源限制 | satisfied | validate_package.py / precheck.py 实测（见 evidence/validate_package.json, evidence/precheck.json）；资源限制值来自单一常量源 — 真实计数在 evidence 中，包文档不写死会过期的总字节数 |
| R36 | 本版共同输入与可评范围/两个 MathML 案例 | satisfied | eq_parse 优先解析 source-formulas.xml 的 MathML 节点并保留 source_id/xpath/line/quote；publisher-source.xml 只作补充且按 (source_id,signature) 去重；annotation 只作交叉核对不当作答案 — 未把公式目录当答案；套用 dedupe 避免重复计数 |
| R37 | 本版共同输入与可评范围/缺失分支案例 | satisfied | 显式 formula_representation=false/None 被尊重：equations=0、variables=0、status=insufficient_evidence、H01/H02 记录；显式指标与条件按 M01/M02 核对；EX02 expected + case_shape_matrix missing_branch 验证 — result_check 强制：unresolved 变量字段为 null、跳过代入不得有 lhs/rhs 数值 |
| R38 | 本版共同输入与可评范围/对照与分档 | satisfied | ab_harness 同输入两臂；status 如实区分 answered/partial/insufficient_evidence/unable_to_judge；A/B 明确为 illustrative，不声称官方分 — 正式对照运行与分档由平台执行 |
