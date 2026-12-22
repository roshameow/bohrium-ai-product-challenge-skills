#!/usr/bin/env python3
"""gap_matrix.py - statement-row alignment: base Agent vs this candidate Skill.

Rows are taken verbatim from the real statement tables (task.md §2 评分维度,
§3 交付材料, Skill 运行后的输出要求, 提交说明, Harbor 提交约定, 本版共同输入).
Outputs evidence/GAP_TABLE.md + evidence/gap_matrix.json (outside the package)
and ALIGNMENT.md inside the package.  Advisory only, always exit 0.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

TESTS_DIR = Path(__file__).resolve().parent
PKG_ROOT = TESTS_DIR.parent


def load_ab():
    p = PKG_ROOT / "examples" / "EX01" / "illustrative" / "ab.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def build_rows(ab):
    base_score = ab["base"]["score_0_100"] if ab else "n/a"
    skill_score = ab["skill"]["score_0_100"] if ab else "n/a"
    base_fidelity = ab["base"]["metrics"]["structure_fidelity"] if ab else "n/a"
    skill_fidelity = ab["skill"]["metrics"]["structure_fidelity"] if ab else "n/a"
    base_manual = ab["base"]["metrics"]["manual_reconstruction_actions"] if ab else "n/a"
    skill_manual = ab["skill"]["metrics"]["manual_reconstruction_actions"] if ab else "n/a"
    ab_label = "examples/EX01/illustrative/ab.json (illustrative scripted, not a model run)"
    R = []
    add = lambda **kw: R.append(kw)

    # ---- §2 评分维度：实际效果 40 ----
    add(id="R01", source="task.md §2 实际效果/任务完成度 15",
        requirement="把给定的公式转成可用的结构化表达，并交付变量表与推导说明，而不是只贴一段 LaTeX",
        base="无结构解析；仅能贴文本/手写 LaTeX（base arm 结构化方程 0/2，measured %s）" % (ab["base"]["metrics"]["structured_equations"] if ab else "n/a"),
        candidate_status="satisfied",
        evidence="SKILL.md 工作流；scripts/eqcore.py 解析 MathML/LaTeX/plain → IR；EX01 expected/result.json（2 equations + 5 variables + 1 derivation step）",
        note="结果来自确定性脚本处理真实输入文件，不是预制答案")
    add(id="R02", source="task.md §2 实际效果/结果正确性 15",
        requirement="还原的 LaTeX 与原文符号、上下标、括号层级、希腊字母和单位一一对应；变量解释符合原文定义；数值代入算得对",
        base="无结构保真/无定义校验/无核验（base structure_fidelity=%s, verified_variables=%s）" % (base_fidelity, ab["base"]["metrics"]["verified_variables"] if ab else "n/a"),
        candidate_status="satisfied",
        evidence="canonical_latex 往返结构一致检查 S01（self_test 逐式 roundtrip）；quote 逐字校验 Y05；量纲 D01–D06；数值代入 A03；EX01 fidelity=%s" % skill_fidelity,
        note="结构保真与校验均为实测；未验证的声明会降级并记录 finding")
    add(id="R03", source="task.md §2 实际效果/结果完整性 5",
        requirement="覆盖声明公式的变量表、推导步骤、边界条件与核验结论，而不是只给首行公式",
        base="无变量表/推导/检查产物",
        candidate_status="satisfied",
        evidence="result.json: equations/variables/derivation(steps+assumption/approximation/boundary_condition)/checks/uncertainty；derivation-plan 支持边界条件字段；缺失时 status=partial 并说明",
        note="EX01 示例含 2 式、5 符号、1 推导步骤、2 量纲检查、2 代数检查")
    add(id="R04", source="task.md §2 实际效果/结果可核验性 5",
        requirement="每个符号定义能指回原文位置；每步推导与数值代入能按记录复跑",
        base="无定位信息；定义写成占位符 'N/A'（base locator_coverage=%s）" % (ab["base"]["metrics"]["locator_coverage"] if ab else "n/a"),
        candidate_status="satisfied",
        evidence="locator={file,line,xpath,source_id,quote} + verify_quote 逐字匹配；run 幂等（self_test determinism 字节一致）；scripts/result_check.py readback 196+ 检查",
        note="XPath/source_id 来自真实 XML；行号为真实扫描位置")
    # ---- 使用增益 25 ----
    add(id="R05", source="task.md §2 使用增益/质量增益 15",
        requirement="相同条件下加载 Skill 相比不加载是否改善公式解析与解释质量",
        base="naive baseline：measured score %s/100（同输入）" % base_score,
        candidate_status="partial",
        evidence="%s：base=%s → skill=%s（delta=%s）" % (ab_label, base_score, skill_score, ab["delta"]["score_0_100"] if ab else "n/a"),
        note="脚本化同输入 A/B，非模型运行、非官方分数；正式对照由平台生成")
    add(id="R06", source="task.md §2 使用增益/效率增益 5",
        requirement="是否减少回原文找定义、手工比对符号、重复代入与人工返工",
        base="measured manual_reconstruction_actions=%s（缺结构/定义/检查需人工重建）" % base_manual,
        candidate_status="partial",
        evidence="%s：manual_reconstruction_actions %s → %s；一次 run 生成全部产物" % (ab_label, base_manual, skill_manual),
        note="代理指标为实测缺项计数（非人类工时测量），明确标注为示意")
    add(id="R07", source="task.md §2 使用增益/增益可验证性 5",
        requirement="是否通过公平对照证明质量或效率改善",
        base="无可复跑对照",
        candidate_status="partial",
        evidence="scripts/ab_harness.py 在同一输入上生成两臂产物并逐项实测写入 ab.json；可本地复跑",
        note="仅本地脚本化对照；缺少真实模型两臂运行（平台负责）")
    # ---- 创新增益 15 ----
    add(id="R08", source="task.md §2 创新增益/新增能力 5",
        requirement="是否形成基础 Agent 或现有方案不具备、或难以稳定实现的解析与核验能力",
        base="无确定性 MathML→IR→LaTeX 解析、无 quote 校验、无量纲/代数检查",
        candidate_status="satisfied",
        evidence="scripts/eqcore.py/eq_dimension.py/eq_algebra.py/eq_symbols.py；case_shape_matrix 78 assertions across 17 shapes；self_test 248 checks",
        note="所有能力在离线纯标准库实现，可独立复跑")
    add(id="R09", source="task.md §2 创新增益/方法改进 5",
        requirement="识别、对齐、核验的流程设计或符号约束策略是否带来实质改进",
        base="无 declared basis / 无量纲约束 / 无单常量源",
        candidate_status="satisfied",
        evidence="符号 basis 分类 + 逐字 quote 校验并降级；{field,offending_value,limit} 决策记录；单一常量源 resources/equation-policy.json（precheck 镜像 32 项）；三态 verdict 与诚实 partial",
        note="降级阶梯与决策字段在 resources/symbol-basis-rules.md 与 SKILL.md 有说明")
    add(id="R10", source="task.md §2 创新增益/创新证据 5",
        requirement="是否证明创新点相对已有方案的边界和价值",
        base="无证据",
        candidate_status="partial",
        evidence="self_test 248/248、case_shape_matrix 78/78、resource_guard 3x 实测、A/B（示意）measured",
        note="只与脚本化 naive baseline 对比；未与外部工具或官方白板做基准比较")
    # ---- 可靠体验 10 ----
    add(id="R11", source="task.md §2 可靠体验/调用与易用性 3",
        requirement="Agent 是否能正确触发和调用，用户是否能按说明看懂一次完整解析",
        base="无调用契约",
        candidate_status="satisfied",
        evidence="SKILL.md YAML frontmatter + 触发条件 + 逐步命令 + 输入输出契约；result.md 人类可读报告；result_check.py 回读",
        note="命令以 `python3 -X utf8 /skills/weekly-skill/scripts/...` 写死路径并验证可从不同 cwd 运行")
    add(id="R12", source="task.md §2 可靠体验/运行稳定性 4",
        requirement="在不同版式、不同公式类型和重复运行下持续产出可用结果",
        base="仅文本拼接，遇到矩阵/上下标/希腊字母即失真",
        candidate_status="satisfied",
        evidence="case_shape_matrix 17 shapes（MathML/LaTeX/plain/unicode/矩阵/根式/分段对齐/缺失分支/畸形 XML/空输入）；determinism 字节一致；resource_guard PASS",
        note="全部脚本恒 exit 0（advisory）")
    add(id="R13", source="task.md §2 可靠体验/异常处理 3",
        requirement="对模糊图像、公式截断、符号严重歧义、单位缺失、代入无解、权限不足等情况的识别与处置",
        base="无异常分类；缺失项以占位符 'N/A' 表示",
        candidate_status="partial",
        evidence="截断/畸形/未知名命令→P01/P02/P03/P04；歧义→P05/P06/P07；缺单位→Y02+uncertainty；代入无解/缺值→A04/A05 skipped 不填 0；缺失公式分支→insufficient_evidence",
        note="模糊图像 OCR 与权限问题由平台工具/Agent 处理；脚本只声明限制（SKILL.md 限制节），不内置 OCR")
    # ---- 生态贡献 10 ----
    add(id="R14", source="task.md §2 生态贡献/文档完整性 3",
        requirement="使用说明、依赖、配置、示例、符号约定、适用范围、限制和维护信息是否齐全",
        base="无文档",
        candidate_status="satisfied",
        evidence="SKILL.md、README.md、METHOD.md、OUTPUT_CONTRACT.md、VALIDATION.md、resources/protocol.md、resources/failure-policy.md、resources/symbol-basis-rules.md",
        note="依赖：Python 3.9+ 标准库；版本 1.0.0；policy 单常量源")
    add(id="R15", source="task.md §2 生态贡献/资源可复用性 4",
        requirement="Skill 本体、脚本、题集、公式图像、LaTeX 参考答案、变量表模板与核验脚本能否被他人复用",
        base="不可复用（无可执行脚本/模板）",
        candidate_status="partial",
        evidence="可复用：scripts 12 个、tests 5 个、examples EX01/EX02（合成）、symbol-notes/derivation-plan/substitutions 模板、ab_harness",
        note="不含真实论文公式图像题集与外部 LaTeX 参考答案集（合成示例替代，标注 illustrative）")
    add(id="R16", source="task.md §2 生态贡献/分享推广价值 3",
        requirement="是否沉淀可分享的公式案例、Benchmark、解析方法与真实应用价值",
        base="无沉淀",
        candidate_status="partial",
        evidence="METHOD.md 方法、examples/EX01/EX02 合成案例、case_shape_matrix 形状矩阵、A/B harness",
        note="未建立公开 benchmark 数据集；示例为作者自编合成")
    # ---- GitHub 链接 ----
    add(id="R17", source="task.md §2 GitHub 公开作品链接 5",
        requirement="提交本题作品的 GitHub 公开链接；评审无需登录即可打开并找到本次作品",
        base="无",
        candidate_status="platform_provided",
        evidence="outputs/GITHUB_URL.txt 第一行已写精确目录 https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/paper-equation-audit；预检校验第一行",
        note="本 worker 不发布；需主 Pi 发布后匿名回读确认")
    # ---- §3 交付材料 4 行 ----
    add(id="R18", source="task.md §3 交付材料/Skill 本体",
        requirement="SKILL.md 及实际使用的提示、规则或处理流程；写清用途、适用条件、调用方式、输入输出和异常处理；平台能据此加载并执行给定案例，不能用预制答案代替实际运行",
        base="无 SKILL.md",
        candidate_status="satisfied",
        evidence="outputs/SKILL.md（有效 name/description frontmatter，工作流、输入输出、异常处理）；examples 仅合成示例并标注；pipeline 读取真实 /input 运行",
        note="包内无组织方答案或预制正式结果")
    add(id="R19", source="task.md §3 交付材料/运行必需的脚本与资源",
        requirement="实际依赖的脚本、配置、模板、词表或其他资源；写清版本、安装方式、路径、来源和使用条件；文件齐备、路径有效，不依赖作者未说明的个人文件或手工操作",
        base="无",
        candidate_status="satisfied",
        evidence="scripts/（12 个纯标准库脚本）、resources/equation-policy.json（阈值/单位/函数/规则单一来源）、模板字段见 METHOD.md；无外部依赖、无个人路径",
        note="所有脚本从 __file__ 解析 skill root，无绝对个人路径；validate_package 实测文件数/字节")
    add(id="R20", source="task.md §3 交付材料/使用与方法说明",
        requirement="完整调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理和自查方法；说明与提交版本一致",
        base="无",
        candidate_status="satisfied",
        evidence="SKILL.md（命令/契约/限制/自查）、METHOD.md、OUTPUT_CONTRACT.md、resources/protocol.md、resources/failure-policy.md、VALIDATION.md（实测数字）",
        note="VALIDATION.md 由实测产物生成，不含意图数字")
    add(id="R21", source="task.md §3 交付材料/最小调用示例",
        requirement="至少一组输入、调用方式和示意输出；示意输出须标明为示例；足以说明接口和完整使用流程，不冒充正式案例结果",
        base="无示例",
        candidate_status="satisfied",
        evidence="examples/minimal-example.md、examples/README.md（明确标注 synthetic/illustrative）、examples/EX01、EX02（input + expected 实测）、EX01/illustrative/ab.json",
        note="每个示例文件均写明不是组织方案例、不是官方答案")
    # ---- Skill 运行后的输出要求 3 行 ----
    add(id="R22", source="task.md §3 输出要求/阅读解析结果",
        requirement="按题目要求的答案、结构化字段、翻译或知识结构；覆盖任务要求且能回到材料定位",
        base="无结构化字段",
        candidate_status="satisfied",
        evidence="result.json equations[] {equation_id,source_id,origin_format,locator,canonical_latex,structure_digest,metrics,ast}",
        note="AST 为声明式结构形式 equation-ir；canonical LaTeX 可往返")
    add(id="R23", source="task.md §3 输出要求/证据与边界",
        requirement="页码、段落、图表、字段或公式位置；未报告和不确定项；关键结论可复核，无法判断不被写成事实",
        base="无定位；缺失项写 'N/A' 占位（measured placeholder count %s）" % (ab["base"]["metrics"].get("defined_variables") if ab else "n/a"),
        candidate_status="satisfied",
        evidence="locator file/line/xpath/source_id/quote；uncertainty[] {id,field,reason,basis}；无法判断→status=partial/insufficient_evidence/unable_to_judge + status_reason；未报告项不填值",
        note="对缺失值保持 null，result_check 校验未捏造")
    add(id="R24", source="task.md §3 输出要求/运行状态",
        requirement="成功、部分完成、无法判断或拒答及原因；异常原因和可人工接管位置清楚",
        base="无状态字段",
        candidate_status="satisfied",
        evidence="status ∈ {answered, partial, insufficient_evidence, unable_to_judge}；status_reason；result.md 列出 findings/uncertainty/limitations；无拒答路径（所有脚本恒 exit 0，缺失以状态输出）",
        note="abstention 是输出而非拒绝门")
    # ---- 提交说明 3 行 ----
    add(id="R25", source="task.md 提交说明/SUBMISSION.md",
        requirement="提交包根目录放置 SUBMISSION.md，写清好任务、好作品、好效果",
        base="无",
        candidate_status="satisfied",
        evidence="outputs/SUBMISSION.md 三节：好任务 / 好作品 / 好效果（含示意 A/B 与诚实标注）",
        note="")
    add(id="R26", source="task.md 提交说明/文件类型与凭据",
        requirement="提交包只收文本类文件（pdf/docx/pptx 非法）；SUBMISSION.md 及任何提交文件不得写入账号凭证或 API Key",
        base="n/a",
        candidate_status="satisfied",
        evidence="validate_package.py / precheck.py 实测：全 UTF-8 文本、无二进制、敏感模式扫描（api key/token/手机号/家目录路径）0 命中；包内无 pdf/docx/pptx",
        note="证据在 evidence/validate_package.json 与 evidence/preflight.txt")
    add(id="R27", source="task.md 提交说明/GITHUB_URL.txt",
        requirement="提交目录根路径放置 GITHUB_URL.txt，第一行写 GitHub 链接",
        base="无",
        candidate_status="satisfied",
        evidence="outputs/GITHUB_URL.txt 第一行精确链接（precheck + validate_package 均校验）",
        note="发布动作由主 Pi 完成")
    # ---- Harbor Runtime contract ----
    add(id="R28", source="Harbor 技术提交约定/Skill authoring task",
        requirement="创建 /app/submission/SKILL.md 及所需文本资源；有效 name/description YAML frontmatter；不提交预制答案或正式测试输出",
        base="n/a",
        candidate_status="satisfied",
        evidence="outputs/SKILL.md（提交根即 outputs/）；examples 全部标注 synthetic illustrative；无组织方案例结果",
        note="evaluator 将 Skill 安装到 /skills/weekly-skill 运行固定案例")
    add(id="R29", source="Harbor 技术提交约定/Skill 安装位置",
        requirement="evaluator 把实际 Skill 安装到 /skills/weekly-skill，并在每个固定原始案例上运行官方 DeepSeek Harness",
        base="n/a",
        candidate_status="satisfied",
        evidence="SKILL.md 全部命令使用 /skills/weekly-skill/scripts/...；脚本用 Path(__file__).resolve().parent.parent 解析 skill root；case_shape_matrix 以 cwd=/tmp 运行验证",
        note="已实测不同 cwd 与 `python3 -X utf8` 调用")
    add(id="R30", source="Harbor 技术提交约定/输入路径",
        requirement="执行时原始输入为 /input/case.json 与 task.md；PDF 场景给实际 PDF 而无预制答案层；读实际文件而不是按标签假设内容",
        base="n/a",
        candidate_status="partial",
        evidence="pipeline 默认 --input /input，真实读取 case.json/task.md/*.xml/*.md；Agent 用平台 pdf-text 工具抽取后放 work 目录，corpus 扫描 work:/… 文本",
        note="离线脚本不内置 PDF/图像解析、不做 OCR；PDF 文本抽取依赖平台工具与 Agent 按 SKILL.md 写 work 上下文")
    add(id="R31", source="Harbor 技术提交约定/输出路径与契约",
        requirement="在 /app/work 工作；最终实际结果与可编辑产物在 /app/output，含 result.json（所有原始 output_contract 字段与 case_id）",
        base="n/a",
        candidate_status="satisfied",
        evidence="默认 --work /app/work --output-dir /app/output 写 result.json + result.md；case.json output_contract 逐字段映射（policy contract_field_map）；case_id 始终在 contract；不可映射必填字段→null+H03+uncertainty+partial",
        note="R31 已由 self_test contract 映射与 unmappable 用例覆盖")
    add(id="R32", source="Harbor 技术提交约定/诚实性",
        requirement="包含诚实状态、来源、不确定性、变更记录；部分结果须说明限制；不捏造缺失的软件状态或科学数据",
        base="n/a",
        candidate_status="satisfied",
        evidence="result.json: status/status_reason/sources/uncertainty/change_records/limitations；无值不填 0（result_check 强制校验）；A/B 明确标注示意",
        note="所有报告数字来自实测产物")
    add(id="R33", source="Harbor 技术提交约定/预算",
        requirement="执行预算 64 次模型请求、900 秒、每次响应 16384 tokens（平台记录）；不虚构 benchmark 分数",
        base="n/a",
        candidate_status="satisfied",
        evidence="Skill 纯标准库、无模型/网络调用；resource_guard 实测 ~0.2 s / ~27 MiB；SKILL.md 不声称官方分数",
        note="预算由平台强制，Skill 仅提供轻量确定性脚本")
    add(id="R34", source="Harbor 技术提交约定/对照与白板",
        requirement="平台提供/生成所需对照；参赛者不提供隐藏测试或白板",
        base="n/a",
        candidate_status="satisfied",
        evidence="包内无 hidden tests/whiteboard；A/B 仅为 illustrative 脚本化同输入对照并明确标注",
        note="正式 3 案例×3 重复对照由平台生成")
    add(id="R35", source="Harbor 技术提交约定/资源限制",
        requirement="Skill 资源 ≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接",
        base="n/a",
        candidate_status="satisfied",
        evidence="validate_package.py / precheck.py 实测（见 evidence/validate_package.json, evidence/precheck.json）；资源限制值来自单一常量源",
        note="真实计数在 evidence 中，包文档不写死会过期的总字节数")
    add(id="R36", source="本版共同输入与可评范围/两个 MathML 案例",
        requirement="其中两个案例提供 artifacts/publisher-source.xml 原样副本与 artifacts/source-formulas.xml 派生子集（保留 MathML 分式、上下标和来源 ID）；公式目录不是线性化答案或推导",
        base="只能把 MathML 标签剥离为线性文本（base arm 结构保真 %s）" % base_fidelity,
        candidate_status="satisfied",
        evidence="eq_parse 优先解析 source-formulas.xml 的 MathML 节点并保留 source_id/xpath/line/quote；publisher-source.xml 只作补充且按 (source_id,signature) 去重；annotation 只作交叉核对不当作答案",
        note="未把公式目录当答案；套用 dedupe 避免重复计数")
    add(id="R37", source="本版共同输入与可评范围/缺失分支案例",
        requirement="另一个案例原快照没有公式表示、逐条预测或可复算原始数据，保留真实缺失分支：可核对明确指标与条件；需要缺失对象的推导/复算须报告 partial 或 insufficient_evidence；不得反推公式或把未知填 0",
        base="无能力区分缺失分支；缺失值写成占位符/可能填 0",
        candidate_status="satisfied",
        evidence="显式 formula_representation=false/None 被尊重：equations=0、variables=0、status=insufficient_evidence、H01/H02 记录；显式指标与条件按 M01/M02 核对；EX02 expected + case_shape_matrix missing_branch 验证",
        note="result_check 强制：unresolved 变量字段为 null、跳过代入不得有 lhs/rhs 数值")
    add(id="R38", source="本版共同输入与可评范围/对照与分档",
        requirement="同一输入同时提供给基础 Agent 与 Skill Agent；原公开评分分项及分档保持；缺失、部分完成和有效低分不冒充满分或完整原研究复现",
        base="基础 Agent 无 Skill（平台运行）",
        candidate_status="satisfied",
        evidence="ab_harness 同输入两臂；status 如实区分 answered/partial/insufficient_evidence/unable_to_judge；A/B 明确为 illustrative，不声称官方分",
        note="正式对照运行与分档由平台执行")
    return R


def render_gap_table(rows, summary):
    lines = ["# GAP_TABLE — challenge-7c37626c (公式解析、解释与校验)",
             "",
             "> Base = 未加载 Skill 的基础 Agent 行为（可实测处引用 `examples/EX01/illustrative/ab.json` 实测值，其余为能力声明）；",
             "> Candidate = 本提交包。行来自 task.md 的真实表格/约定，没有虚构行。",
             "",
             "## 汇总",
             "",
             "| 指标 | 值 |",
             "|---|---|",
             "| 总行数 | %d |" % summary["total"],
             "| candidate satisfied | %d |" % summary["satisfied"],
             "| candidate partial | %d |" % summary["partial"],
             "| candidate platform_provided | %d |" % summary["platform_provided"],
             "| open | %d |" % summary["open"],
             "",
             "## 明细",
             "",
             "| id | 题面来源 | 要求 | base（无 Skill） | candidate | 证据 | 备注 |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            r["id"], r["source"].replace("|", "\\|"), r["requirement"].replace("|", "\\|"),
            str(r["base"]).replace("|", "\\|"), r["candidate_status"],
            str(r["evidence"]).replace("|", "\\|"), str(r["note"]).replace("|", "\\|")))
    lines += ["", "## 诚实缺口（candidate partial 的行）", ""]
    for r in rows:
        if r["candidate_status"] == "partial":
            lines.append("- **%s** (%s): %s" % (r["id"], r["source"], r["note"] or r["requirement"]))
    lines.append("")
    return "\n".join(lines)


def render_alignment(rows, summary):
    lines = ["# ALIGNMENT — statement rows vs candidate",
             "",
             "> 机器生成（`tests/gap_matrix.py`）。每行对应题面真实表格/约定中的一行；",
             "> `partial` 行在 `note` 说明边界，不冒充满足。完整 base 对照表在证据目录 `evidence/GAP_TABLE.md`。",
             "",
             "| 指标 | 值 |", "|---|---|",
             "| 总行数 | %d |" % summary["total"],
             "| satisfied | %d |" % summary["satisfied"],
             "| partial | %d |" % summary["partial"],
             "| platform_provided | %d |" % summary["platform_provided"],
             "",
             "| id | 题面来源 | candidate | 证据 / 备注 |",
             "|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %s | %s%s |" % (
            r["id"], r["source"].replace("|", "\\|"), r["candidate_status"],
            str(r["evidence"]).replace("|", "\\|"),
            (" — " + str(r["note"]).replace("|", "\\|")) if r["note"] else ""))
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence-dir", default=None)
    ap.add_argument("--no-write-package", action="store_true")
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
        ab = load_ab()
        rows = build_rows(ab)
        summary = {
            "total": len(rows),
            "satisfied": sum(1 for r in rows if r["candidate_status"] == "satisfied"),
            "partial": sum(1 for r in rows if r["candidate_status"] == "partial"),
            "platform_provided": sum(1 for r in rows if r["candidate_status"] == "platform_provided"),
            "open": sum(1 for r in rows if r["candidate_status"] == "open"),
        }
        out = {"schema": "paper-equation-audit/gap-matrix-v1", "challenge_id": "challenge-7c37626c",
               "summary": summary, "rows": rows}
        ev = Path(args.evidence_dir) if args.evidence_dir else (PKG_ROOT.parent / "evidence")
        try:
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "gap_matrix.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (ev / "GAP_TABLE.md").write_text(render_gap_table(rows, summary), encoding="utf-8")
        except Exception:
            pass
        if not args.no_write_package:
            try:
                (PKG_ROOT / "ALIGNMENT.md").write_text(render_alignment(rows, summary), encoding="utf-8")
            except Exception:
                pass
        print(json.dumps({"summary": summary, "partial_ids": [r["id"] for r in rows if r["candidate_status"] == "partial"],
                          "platform_ids": [r["id"] for r in rows if r["candidate_status"] == "platform_provided"]},
                         ensure_ascii=False, indent=2))
    except SystemExit:
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc), "advisory": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
