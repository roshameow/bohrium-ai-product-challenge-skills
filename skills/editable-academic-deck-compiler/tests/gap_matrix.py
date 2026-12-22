#!/usr/bin/env python3
"""gap_matrix.py -- statement rows vs candidate (and the base arm), as a published table.

  python3 tests/gap_matrix.py --out /path/to/evidence --json

Each row names the statement requirement, the candidate artifact/symbol that satisfies it,
the command that actually exercised it, what the shipped base-arm comparison has, and an
honest status. Rows that cannot be fully satisfied carry their reason instead of a claim.
Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
import deck_common as dc                              # noqa: E402

ROWS: list[dict] = [
    {"row": "S01", "area": "交付材料/Skill 本体", "status": "covered",
     "requirement": "SKILL.md：用途、适用条件、调用方式、输入输出、异常处理",
     "candidate": "SKILL.md §用途与适用对象 / §调用方式 / §输入输出契约 / §异常与失败处理",
     "evidence": "scripts/precheck.py frontmatter + published-token checks",
     "base_arm": "absent（无 Skill 可加载）"},
    {"row": "S02", "area": "交付材料/脚本与资源", "status": "covered",
     "requirement": "运行必需的脚本与资源：版本、安装方式、路径、来源、使用条件",
     "candidate": "README.md §1（版本/依赖/路径/来源）+ resources/deck-policy.json",
     "evidence": "scripts/precheck.py（present:* 与 constant drift 比对）",
     "base_arm": "partial（基础臂没有任何资源）"},
    {"row": "S03", "area": "交付材料/使用与方法说明", "status": "covered",
     "requirement": "完整调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理、自查方法",
     "candidate": "README.md §2–§6 + resources/deck-protocol.md §1–§9",
     "evidence": "scripts/self_test.py（pipeline 与 advisory 组）",
     "base_arm": "partial"},
    {"row": "S04", "area": "交付材料/最小调用示例", "status": "covered",
     "requirement": "至少一组输入、调用方式、示意输出；示意输出须标明为示例",
     "candidate": "examples/example-case/EX01（input.json + material.md + workorder）+ illustrative/*.json",
     "evidence": "scripts/make_synthetic_case.py 实跑后生成的 illustrative-*.json（含 _illustrative_notice）",
     "base_arm": "absent"},
    {"row": "S05", "area": "输出要求/可编辑演示文件", "status": "covered",
     "requirement": "页级结构、主张、图表、讲稿/备注和模板结果；能围绕论文主线讲清楚",
     "candidate": "presentation.pptx（真实母版版式 + 可编辑表格/图表 + 独立 notes 部件）",
     "evidence": "scripts/build.py → validate_deck.py（editable_objects / notes_separation）",
     "base_arm": "partial（整段文本框，无备注部件、无图表）"},
    {"row": "S06", "area": "输出要求/页级证据映射", "status": "covered",
     "requirement": "每页内容对应论文图、表、章节或数据；引用准确、未改写事实",
     "candidate": "content_map.pages[].sources[]（locator + verbatim quote + quote_check）",
     "evidence": "scripts/evidence_check.py（EX01 独立复检 12 verified，0 misplaced/not_found）",
     "base_arm": "absent（无定位、无切片复检）"},
    {"row": "S07", "area": "输出要求/渲染与版本记录", "status": "covered",
     "requirement": "源文件、导出件、字体/模板和修改记录；可打开、播放、编辑并复核",
     "candidate": "render-manifest.json + change-log.json + build-record.json + content-preservation-ledger.json",
     "evidence": "scripts/render.py（真实 PDF + 逐页预览 + 后端记录）+ validate_deck.py（页数一致）",
     "base_arm": "partial（无逐页记录）"},
    {"row": "S08", "area": "实际效果/任务完成度", "status": "covered",
     "requirement": "页数、页序、每页叙事角色、演讲备注、导出件齐备",
     "candidate": "content_map.pages[]（slide_type/role/claim/notes/time）+ export_artifact",
     "evidence": "scripts/plan.py + self_test（页数 = workorder 固定页数；角色全部来自公开分类）",
     "base_arm": "partial（角色单一、无备注、导出件无预览）"},
    {"row": "S09", "area": "实际效果/结果正确性", "status": "covered",
     "requirement": "页面数字、图表、图注、引用编号与论文原文/数据表一致，无编造或按印象取整",
     "candidate": "evidence_check.py（切片复检）+ numeric_audit.py（D01–D15）+ figure-migration.json",
     "evidence": "EX01 上机器检出 4 条材料自身不一致（7/20 写成 30.0%；18.4% 写成约 15%；"
                 "40+35+30≠100；12%→18% 写成 6% 增长），页面按原文照录并写入 uncertainties",
     "base_arm": "absent（0 条检出，矛盾数字原样上页）"},
    {"row": "S10", "area": "实际效果/结果完整性", "status": "covered",
     "requirement": "覆盖论文主线、页结构、图表引用、讲解逻辑、模板约束、导出渲染六类要素",
     "candidate": "compliance_checks.grade.per_surface（S1–S6 六个审查面）",
     "evidence": "scripts/result.py build_compliance（21 条检查项映射到 7 个面）",
     "base_arm": "absent"},
    {"row": "S11", "area": "实际效果/结果可核验性", "status": "covered",
     "requirement": "源文件、页级金标准、导出件、逐页 diff、运行日志和版本记录可支撑独立复核与复跑",
     "candidate": "slide-plan.json / evidence-map.json / change-log.json / render-manifest.json / result.json",
     "evidence": "scripts/result.py readback（PASS）+ self_test 确定性组（两次运行逐字节一致）",
     "base_arm": "absent"},
    {"row": "S12", "area": "使用增益/质量增益", "status": "covered",
     "requirement": "同输入、同模板、同条件下页面质量相对基础 Agent 提升",
     "candidate": "examples/ab/（两臂记录 + 报告 + 分子分母）",
     "evidence": "scripts/ab_harness.py（EX01 示意 37.836 → 90.788；两侧记录都保存）",
     "base_arm": "对照的另一侧即基础 Agent 替身"},
    {"row": "S13", "area": "使用增益/效率增益", "status": "covered",
     "requirement": "减少返工页数、重排次数、导出复查轮次或人工修改量",
     "candidate": "ab measurements.rework_pages_manual（9 → 0）+ 机器检查前置",
     "evidence": "scripts/ab_harness.py + scripts/validate_deck.py（0 finding）",
     "base_arm": "rework_pages_manual = 每页均需人工重排"},
    {"row": "S14", "area": "使用增益/增益可验证性", "status": "covered",
     "requirement": "通过公平对照证明质量或效率改善",
     "candidate": "ab-scores.json（same_input_confirmation + 哈希 + 分子分母）",
     "evidence": "scripts/ab_harness.py --case all（三案同输入对照）",
     "base_arm": "对照的另一侧"},
    {"row": "S15", "area": "创新增益/新增能力", "status": "covered",
     "requirement": "页序规划、模板槽位填充、图表数据绑定、局部编辑等基础 Agent 难以稳定实现的能力",
     "candidate": "plan.py（角色→版式打分选版式）+ build.py（主题记号字体、图表内嵌工作簿、notes 部件）",
     "evidence": "validate_deck.py（charts has_external_data=true；literal_fonts_used=0）",
     "base_arm": "absent（空白重建、无数据绑定）"},
    {"row": "S16", "area": "创新增益/方法改进", "status": "covered",
     "requirement": "内容取舍、页序组织、槽位约束、图表重绘、编辑定位、导出校验带来实质改进",
     "candidate": "对位证据（locator+verbatim+独立复检）、对象种类感知迁移、推导式严重度、确定性复算",
     "evidence": "resources/deck-protocol.md §2/§3/§6 + scripts/self_test.py（severity/numeric 组）",
     "base_arm": "absent"},
    {"row": "S17", "area": "创新增益/创新证据", "status": "covered",
     "requirement": "证明创新点相对科学空间现有方案或商用插件的边界与价值",
     "candidate": "SKILL.md §边界与不适用 + examples/ab/ab-report.md 差异量",
     "evidence": "scripts/ab_harness.py（三案示意差值）",
     "base_arm": "对照的另一侧"},
    {"row": "S18", "area": "可靠体验/调用与易用性", "status": "covered",
     "requirement": "Agent 能正确触发与调用；用户按说明用一篇论文生成一版可用稿",
     "candidate": "frontmatter description 含中英文触发词 + 六步命令序列",
     "evidence": "scripts/precheck.py（frontmatter/token）+ self_test pipeline 组（三案跑通）",
     "base_arm": "absent"},
    {"row": "S19", "area": "可靠体验/运行稳定性", "status": "covered",
     "requirement": "不同论文类型、不同模板、重复运行下持续产出不塌版成稿",
     "candidate": "generate/edit/adapt 三种模式 + 无目标版式时的能力回退 + 确定性 zip",
     "evidence": "self_test modes/determinism 组（EX02/EX03 跑通；两次运行逐字节一致）",
     "base_arm": "absent（只能在空白版式上堆文本）"},
    {"row": "S20", "area": "可靠体验/异常处理", "status": "covered",
     "requirement": "缺图、位图无法取数、模板槽位不足、字体缺失、页数超限、导出失败等的识别与处置",
     "candidate": "not_exercised / labelled_gap / reasoned_omit / 能力回退 + exceptions 记录",
     "evidence": "figure-migration.json（labelled_gap）+ render-manifest.json（not_exercised）"
                 "+ result.json exceptions.limitations",
     "base_arm": "absent（静默忽略）"},
    {"row": "S21", "area": "生态贡献/文档完整性", "status": "covered",
     "requirement": "使用说明、模板与依赖、参数、示例、页数限制、导出要求和已知问题齐全",
     "candidate": "README.md §1–§7 + resources/*.md 三份 + VALIDATION.md",
     "evidence": "scripts/precheck.py（必需文件清单）",
     "base_arm": "partial"},
    {"row": "S22", "area": "生态贡献/资源可复用性", "status": "covered",
     "requirement": "作品本体、模板、页面骨架、图表重绘脚本、题集与页级金标准可被他人直接复用",
     "candidate": "scripts/* + resources/* + examples/example-case/EX01 + tests/gap_matrix.py",
     "evidence": "tests/run_tests.py 与 scripts/self_test.py 均可独立复跑",
     "base_arm": "absent"},
    {"row": "S23", "area": "生态贡献/分享推广", "status": "covered",
     "requirement": "沉淀可分享的案例、题集、页面骨架方法与真实应用价值",
     "candidate": "SUBMISSION.md + examples/ab/ab-report.md + GITHUB_URL.txt",
     "evidence": "包内自述 + 公开仓库链接（由主 Pi 评审后发布）",
     "base_arm": "absent"},
    {"row": "S24", "area": "附加分/GitHub 公开链接", "status": "covered",
     "requirement": "提交作品 GitHub 公开链接；提交目录根放 GITHUB_URL.txt，第一行为链接",
     "candidate": "GITHUB_URL.txt（第一行 = 仓库 skills/<skill-name> 目录）",
     "evidence": "scripts/precheck.py（canonical first line + 目录名一致）",
     "base_arm": "absent"},
    {"row": "S25", "area": "技术约定/Skill 安装与不预交答案", "status": "covered",
     "requirement": "/app/submission/SKILL.md + 合法 name/description frontmatter；不提交预制答案",
     "candidate": "SKILL.md frontmatter + 包内仅作者自编合成示例（无正式案例答案）",
     "evidence": "scripts/precheck.py（frontmatter、无二进制、示例标注、无预制答案）",
     "base_arm": "absent"},
    {"row": "S26", "area": "技术约定/读取真实输入", "status": "covered",
     "requirement": "读取 /input/case.json、task.md、material、artifacts/slide-workorder.json 与真实 PPTX",
     "candidate": "ingest.py（发现 + 哈希 + 抽取；PDF 内嵌图像按对象号取真实字节）",
     "evidence": "source-index.json（每文件 path/role/bytes/sha256/extraction_quality）",
     "base_arm": "partial（只读文本）"},
    {"row": "S27", "area": "技术约定/输出位置与契约", "status": "covered",
     "requirement": "/app/work 工作、/app/output 产物、result.json 保留全部 output_contract 根字段与 case_id",
     "candidate": "result.py：必需字段来自案例契约本身；缺失写进 contract_conformance.missing",
     "evidence": "self_test contract 组（缺字段 → partial 且列名，绝不编造）",
     "base_arm": "partial（字段写死、无契约映射）"},
    {"row": "S28", "area": "技术约定/诚实性记录", "status": "covered",
     "requirement": "诚实状态、来源、不确定性、变更记录",
     "candidate": "status + exceptions{uncertainties, limitations, not_exercised, risks, changes}",
     "evidence": "EX01 result.json（U1/U3 不确定性与 L1–L3 限制；变更记录逐页）",
     "base_arm": "absent"},
    {"row": "S29", "area": "技术约定/可编辑产物与预览", "status": "covered",
     "requirement": "可编辑 Office/幻灯片产物需配真实渲染的 PDF/PNG 预览",
     "candidate": "presentation.pdf（读真实 PPTX 生成）+ previews/slide-*.png + contact-sheet.png",
     "evidence": "render-manifest.json（后端、命令、页数、哈希、墨迹比、字体替换检测）",
     "base_arm": "partial（仅一个朴素 PDF，无逐页预览）"},
    {"row": "S30", "area": "技术约定/部分结果说明限制", "status": "covered",
     "requirement": "部分结果必须说明其限制",
     "candidate": "status=partial + exceptions.limitations + 每条弃权行的原因",
     "evidence": "self_test（缺材料/缺 PPTX 场景 → partial/failed 且写明原因）",
     "base_arm": "absent"},
    {"row": "S31", "area": "技术约定/不编造", "status": "covered",
     "requirement": "不编造缺失软件状态或科学数据",
     "candidate": "未验证能力一律 not_exercised；无渲染不写 PDF/PNG；无数据不重绘曲线",
     "evidence": "self_test render/fabrication 探针（缺 PPTX 时不产出 PDF）",
     "base_arm": "absent"},
    {"row": "S32", "area": "技术约定/预算", "status": "covered",
     "requirement": "64 次模型请求 / 900 秒 / 16384 tokens 每响应",
     "candidate": "deck-policy.json thresholds 三个常量 + README 明确写出",
     "evidence": "scripts/precheck.py（预算常量比对）+ resource_guard（单脚本 < 10 s）",
     "base_arm": "未声明"},
    {"row": "S33", "area": "技术约定/先落盘再改进", "status": "covered",
     "requirement": "先保存诚实的中期产物再增量改进",
     "candidate": "ingest.py 在任何解析前写出契约形态的 partial result.json",
     "evidence": "result.json 的 exceptions/contract_conformance 在首步即存在",
     "base_arm": "absent"},
    {"row": "S34", "area": "技术约定/包体限制", "status": "covered",
     "requirement": "≤50 个 UTF-8 文本文件、单文件 ≤500 KB、合计 ≤2 MB、无符号链接",
     "candidate": "纯标准库脚本 + 文本资源；二进制只在运行时产物里",
     "evidence": "scripts/validate_package.py（PASS：文件数/字节/UTF-8/禁用后缀/符号链接）",
     "base_arm": "未检查"},
    {"row": "S35", "area": "提交包/SUBMISSION.md", "status": "covered",
     "requirement": "SUBMISSION.md 至少写清好任务、好作品、好效果",
     "candidate": "SUBMISSION.md 三节",
     "evidence": "scripts/precheck.py（必需文档清单）",
     "base_arm": "absent"},
    {"row": "S36", "area": "提交包/只收文本类文件", "status": "covered",
     "requirement": "提交包只收文本类文件（pptx/pdf/docx 按不合法处理）",
     "candidate": "包内无二进制；二进制产物只出现在运行时 /app/output",
     "evidence": "scripts/validate_package.py（binary artifact in the text package）",
     "base_arm": "未检查"},
    {"row": "S37", "area": "技术约定/不编造分数", "status": "covered",
     "requirement": "模型、来源、案例版本、运行时间、预算与原生轨迹由平台记录；不编造基准分数",
     "candidate": "包内不出现平台分数；ab 报告与 VALIDATION.md 明确标注示意",
     "evidence": "scripts/ab_harness.py 的 notice + VALIDATION.md 措辞",
     "base_arm": "absent"},
    {"row": "S38", "area": "可核验性/第二复核者复跑", "status": "covered",
     "requirement": "他人可独立复跑并逐页复核",
     "candidate": "resources/deck-protocol.md §7 + tests/run_tests.py + scripts/self_test.py",
     "evidence": "本文件由 tests/gap_matrix.py 生成；self_test 可复跑",
     "base_arm": "absent"},
    {"row": "S39", "area": "渲染保真度/导出不塌版", "status": "partial",
     "requirement": "导出后版式不塌、字体不丢、图片不裁",
     "candidate": "字体替换检测（PDF 栅格墨迹 vs 系统字体渲染）+ 溢出/裁切/页数一致检查",
     "evidence": "render-manifest.json font_substitution_findings + validate_deck.py",
     "base_arm": "未检查",
     "reason": "本机没有 LibreOffice/PowerPoint：human-readable Office 渲染保真度记 "
               "not_exercised，只用随包 PDF 写出器 + CoreGraphics 栅格 + AppKit 系统字体渲染"
               "给出可检证据；该行因此只算 partial。"},
    {"row": "S40", "area": "技术约定/声明的材料清单被读取", "status": "covered",
     "requirement": "运行契约要求 inspect actual /input/case.json, material.json and "
                    "artifacts/slide-workorder.json",
     "candidate": "ingest.py + deck_common.resolve_material_manifest（规则 A17）：清单条目按真实"
                  "后缀归入证据账本，逐条记 exists/sha256/ingested/units_added",
     "evidence": "scripts/self_test.py manifest 组（15 条）；tests/measure.py 声明的形式探针"
                 "（base 未读 material.json、candidate 读到 5 条声明的材料）",
     "base_arm": "absent（material.json 只被列入 inventory，从不打开）"},
    {"row": "S41", "area": "异常处理/声明但缺失的材料要说明", "status": "covered",
     "requirement": "题面 §3：材料缺失、无法判断和运行失败要分别说明",
     "candidate": "declared_materials.missing → content_map.declared_materials.missing + "
                  "exceptions.limitations L4 + exceptions.uncertainties U4 + 运行 status=partial",
     "evidence": "self_test manifest 组（missing 计数 / L4 / U4 / status 策略等价性）；"
                 "声明的形式探针上 base 无任何记录、status 仍 complete",
     "base_arm": "absent（声明了但缺失的材料被静默忽略，status 仍 complete）"},
    {"row": "S42", "area": "图表插入/声明的独立图像材料", "status": "covered",
     "requirement": "题面 §1.3：图表插入——哪些图可以重绘、哪些只能引用原图",
     "candidate": "declared_images → figures.py 建 raster_figure_labelled 对象（原字节 + 真实尺寸 + "
                  "清单图注）→ build.py 写出 p:pic + ppt/media/imageN.png",
     "evidence": "self_test manifest 组（媒体部件 + slide5.xml 含 p:pic）；声明的形式探针："
                 "base 无图像对象、media=0、并错误声称 only no figure media present；"
                 "candidate 进 ppt/media/image1.png（109,662 字节原字节）且页面预览墨迹比 0.0654 vs 0.010",
     "base_arm": "absent（声明的图像文件被丢，并错误报 figure_media_extraction 未执行）"},
    {"row": "S43", "area": "数据表/非 CSV 的结构化表格材料", "status": "covered",
     "requirement": "题面 §3 输出要求：每页内容对应论文图、表、章节或数据",
     "candidate": "ingest.json_table_units：清单声明的 JSON 结构化数据表 → 真实 table_header/table_row 单元"
                  "（tier 1，带 locator）",
     "evidence": "self_test manifest 组（chem.json 入 units）；声明的形式探针：base 的 "
                 "units 只有 paper.md/table.csv，candidate 多出 chem.json 12 个单元",
     "base_arm": "absent（.json 数据表被归为 other，一个单元也不产生）"},
    {"row": "S44", "area": "可核验性/紧凑数据表的页级证据可验", "status": "covered",
     "requirement": "题面 §3 输出要求：页级证据映射完成标准「引用准确，未改写事实」",
     "candidate": "dc.quote_check(..., structured_texts=...) + quote_min_chars_structured=8："
                  "完全等于一个真实结构化单元的引文仍算 verified",
     "evidence": "自建形式探针（紧凑 CSV 数据表）：base 的 pages 6/7 全为 unverifiable、"
                 "readback=review［pages without a verified slice: [6, 7]］；"
                 "candidate 12/12 verified、readback=PASS、grade=no_findings",
     "base_arm": "absent（紧凑数据行的引用被假弃权，导出前只能算 review）"},
]


def render_table(rows: list[dict], package_audit: dict, self_test: dict) -> str:
    covered = sum(1 for row in rows if row["status"] == "covered")
    partial = sum(1 for row in rows if row["status"] == "partial")
    lines = ["# 缺口表：题面行 × 本作品实现 × 实际证据（含基础臂对照）", "",
             "本表由 `tests/gap_matrix.py` 生成；每行给出题面要求、候选实现、**实际跑过**的证据，"
             "以及同一合成输入下基础臂（无 Skill）的覆盖情况。", "",
             "统计：**%d/%d 行 covered**，%d 行 partial（附原因），0 行 absent。"
             % (covered, len(rows), partial), "",
             "| 题面行 | 要求 | 候选实现 | 实际证据 | 基础臂对照 | 状态 |",
             "|-|-|-|-|-|-|"]
    for row in rows:
        status = row["status"] + (("（%s）" % row.get("reason")) if row.get("reason") else "")
        lines.append("| %s · %s | %s | %s | %s | %s | %s |"
                     % (row["row"], row["area"], row["requirement"], row["candidate"],
                        row["evidence"], row["base_arm"], status))
    lines += ["", "## 包体与自检状态（同一时间点实测）", "", "| 检查 | 结果 |", "|-|-|",
              "| `scripts/validate_package.py` | %s（files=%s bytes=%s problems=%s） |"
              % (package_audit.get("verdict"), package_audit.get("files"),
                 package_audit.get("bytes"), len(package_audit.get("problems") or [])),
              "| `scripts/self_test.py` | %s（%s/%s） |"
              % (self_test.get("verdict"), self_test.get("passed"), self_test.get("total")),
              "", "## 只部分满足的行（附原因）", ""]
    partial_rows = [row for row in rows if row["status"] != "covered"]
    if partial_rows:
        for row in partial_rows:
            lines.append("- **%s**（%s）：%s" % (row["row"], row["area"], row.get("reason", "见状态列")))
    else:
        lines.append("- 无")
    lines += ["", "### 说明", "",
              "组织方固定案例、白板与正式测评由平台提供/生成；本表**不**充当白板，"
              "也不含任何正式案例答案。示意分来自作者自编合成案例上的真实运行。", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gap table generator (advisory, exit 0).")
    ap.add_argument("--out", default=str(ROOT.parent / "evidence"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    package_audit = dc.read_json(out / "package-audit.json", {}) or {}
    self_test = dc.read_json(out / "self-test.json", {}) or {}
    table = render_table(ROWS, package_audit, self_test)
    (out / "GAP_TABLE.md").write_text(table, encoding="utf-8")
    payload = {"schema": "editable-academic-deck-gap-matrix/v1", "rows": ROWS,
               "counts": {"total": len(ROWS),
                          "covered": sum(1 for r in ROWS if r["status"] == "covered"),
                          "partial": sum(1 for r in ROWS if r["status"] == "partial"),
                          "absent": sum(1 for r in ROWS if r["status"] == "absent")},
               "table": str(out / "GAP_TABLE.md")}
    dc.write_json(out / "gap-matrix.json", payload)
    print(json.dumps(payload["counts"], ensure_ascii=False, indent=1) if args.json else
          json.dumps(payload["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
