# SUBMISSION — paper-to-academic-deck-ledger

本题：`ppt-c7b80f0d` 论文转学术 PPT（From Research Paper to Academic Presentation）。
本包以 `SKILL.md` 为入口（实验运行时对应 `/app/submission/SKILL.md`，并挂载到
`/skills/weekly-skill/`）。

## 好任务：这道题解决什么真实问题，为什么值得做

论文是连续叙述，学术汇报是页级表达。把它变成 PPT 的真正难点不是"生成幻灯片"，而是三件
评审会逐页核对的事：**主线**是否与论文自身贡献一致（而不是按段落顺序搬运）、**每一页**能否
回溯到论文的图/表/章节/数据、**成品**能否在指定模板里打开、播放、编辑，并让别人按记录复跑出
同一版式。常见失败恰好相反：把摘要与正文按顺序贴进页面；图表编号与正文引用错位；把示意图当
实验数据展示；数值与单位在搬运中被改写；模板母版被覆盖；备注要么缺失、要么只是把页面文字
复述一遍；导出后字体替换、版面崩坏。本题值得做，因为它把"页级可核验"变成了可交付、可复核的
产物，而不是一份看起来像 PPT 的文档。

## 好作品：方案怎么用，关键流程、输入输出和适用条件

`SKILL.md` 给出一条固定工作流，八步、全部为**顾问层**（任何入口 exit 0，没有任何拒答闸门）：

```text
ingest(盘点+抽取+先落盘诚实 partial result)
  → plan(页级计划：一页一主张 + locator + 原文切片 + 备注 + 弃权)
  → figures(从图注包围盒裁切真实图表区域，裁到空白即弃权)
  → check --stage plan(独立重定位切片 + 数字/单位/图表审计)
  → build(按真实母版/版式编译可编辑 PPTX，保留部件哈希不变)
  → render(PDF + 逐页 PNG，记录后端与已知限制)
  → check --stage bundle(六类要素覆盖 + 模板/渲染核验)
  → result finalize / readback(按案例 output_contract 组装 result.json 并回读)
```

关键机制：

1. **页级金标准 + 独立切片复检**：每页公开可接受标准与必须存在的 locator、对象；
   `check.py` 重开源文件在**被引范围内**重定位切片：`verified` / `verified_moved` /
   `not_found` / `unverifiable` / `not_checked`；错位或不存在一律**封顶为待复核**而不隐藏。
2. **弃权是被计分的输出**：论文没有报告的内容给出 `not_stated_in_source` 行并写出检索过的
   探针；页面上以显式待补说明呈现，绝不为了页数补造条目，也不是拒答。
3. **对象类型感知的图表迁移**：`experimental_data` / `table_data` 可支撑量化结论，
   `schematic` / `model_diagram` / `qualitative_image` 永不支撑（规则 A08），每页每对象都有迁移记录。
4. **图注包围盒裁切**：`pdftotext -bbox-layout` 定位图注行 → 取其上（或图注在页顶时取下）
   连续文本带 → `pdftoppm` 裁切 → 像素检查（空白/过小记 `not_extractable`），不重绘、不替换。
5. **零依赖模板原生编译**：仅用标准库写 OOXML，母版/版式/主题/备注母版/媒体**逐字节保留**，
   每页都来自真实版式，字体走主题令牌并有显式字号阶梯（正文不低于 14 pt）。
6. **发布式常量与六要素覆盖**：所有阈值集中在 `resources/deck-policy.json`，
   `SKILL.md` 逐条公开；六类要素（`main_line`/`page_structure`/`figure_reference`/
   `narration_logic`/`template_constraint`/`export_render`）各有可机检状态与依据。

输入：`/input/case.json` + `task.md` + 论文（PDF/文本）+ 模板 pptx（可选起始演示）。
输出：`/app/output/` 下的 `result.json`（保留案例 `output_contract` 每个字段与 `case_id`）、
`presentation.pptx`、`presentation.pdf`、`previews/slide-XX.png`、`slide-plan.json`、
`evidence-map.json`、`page-gold-standard.json`、`figure-migration.json`、`speaker-notes.json`、
`fidelity-audit.json` 等。

适用条件：给定一篇真实论文（可含 PDF 无文本层/加密，记明状态）与给定模板；页数与听众/时长
由案例约束。不适用：不负责论文精读结论生成、不做科研绘图美化、不做写作润色、不代替同行评审。

## 好效果：有无对比，效果如何

- **确定性 A/B（同输入、同模板、同页数上限）**：`examples/example-case/EX01…EX03/` 各存两臂
  （基础 Agent 式搬运 vs 本 Skill），分数由 `scripts/ab_harness.py` 按题面子权重机械重算；
  两臂都标注 `_illustrative_notice`（示意值，非平台分，非官方案例答案）。
- **实际运行证据**：`VALIDATION.md` 记录本机真实跑过的 precheck / self_test / resource_guard /
  gap_matrix / validate_package / dry-run 数字与回执来源；本 worker 未正式提交、未发布。
- **可复跑**：`python3 tests/run_tests.py`、`tests/gap_matrix.py`、`tests/validate_package.py`
  与包内 `scripts/self_test.py` 都能重跑出同一结果；同一输入重复运行产物逐字节一致。

本包**不含**：官方 3 个固定案例的任何答案、官方白板、真实平台分数。平台在三案例 × 三次重复
下运行本 Skill 并生成对照；本包只提供可运行、可复核的方法与确定性示例。
