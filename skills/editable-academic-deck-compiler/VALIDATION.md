# VALIDATION — 实际跑过的检查与实测数字

本文件只记录**实际执行过**的检查与原始数字。所有命令都可在本工作区复跑；对应的原始输出在
挑战目录的 `evidence/`（`precheck.json` / `package-audit.json` / `self-test.json` /
`resource-guard.json` / `three-case-summary.json` / `gap-matrix.json` / `GAP_TABLE.md`）。

日期：2026-12-21（+08:00）。环境：macOS 15.3.1（Darwin 24.70），Python **3.12.7**，仅标准库。
本机**没有** LibreOffice/PowerPoint，**没有** poppler `pdftoppm`；有 macOS CoreGraphics 与 AppKit。

## 1. 安装自检（< 1 s）

```bash
python3 scripts/precheck.py --json
```

- 结果：**PASS**，**57 项检查**，`elapsed_ms ≈ 66`（预算 `precheck_time_budget_ms = 1000`）。
- 覆盖：必需文件清单、policy schema 与 `single_source_of_constants`、**60 个阈值**逐项漂移比对、
  17 个结构计数（11 页型 / 7 审查面 / 21 检查项 / 12 数值检查 + 3 补充算术 / 16 规则 / 5 状态 /
  8 判定级别 / 5 严重度 / 4 claim_kind / 3 模式 / 7 对象种类 / 8 迁移状态 / 6 误判对照 / 13 缺陷类型 /
  17 单位对）、**16 格严重度矩阵**、5 个严重度权重、8 条"判定→状态"映射、临界条目清单、
  15 条数值检查的 `limit_key` 与绑定、每条 finding_type 是否在矩阵里、脚本可编译且**无拒答开关**、
  全部 JSON 可解析、`SKILL.md` frontmatter 与**公开常量文本**、示例与示意输出的合成标注、
  包体卫生（≤50 文件 / ≤500 KB 单文件 / ≤2 MB / 无二进制 / 无 `__pycache__` / 无符号链接）、
  `GITHUB_URL.txt` 首行与已发布目录名一致。

## 2. 包体审计（独立于 precheck）

```bash
python3 scripts/validate_package.py --root . --json
```

- 结果：**PASS**，`files = 44`，`bytes = 747,461`（上限 50 文件 / 2,000,000 字节），`problems = []`，
  示意输出 7 份全部带 `_illustrative_notice`，无二进制、无符号链接、无 `*.jsonl/*.ndjson/*.sha256`。

## 3. 行为自检套件（确定性）

```bash
python3 scripts/self_test.py
```

- 结果：**PASS 86/86**（套件总耗时 ≈ 23 s，主要是渲染与栅格化）。

| 组 | 断言 | 断言样例 |
|-|-|-|
| policy | 11 | schema / 单一常量源 / 11 页型 / 21 检查项 7 面 / 16 规则 / 12+3 数值检查 / 三个预算常量 / D10 的 finding_type 在矩阵里 / 无拒答开关 |
| evidence | 6 | 原文切片 `verified`；改写 → `not_found`；错位 → `misplaced`；过短 → `unverifiable`；折行归一化仍 `verified`；**层级由实际位置推导**（表里的数字 → tier 1） |
| numeric | 15 | D01/D02/D03/D04/D05/D06/D07/D08/D11/D12/D14/D15 每类的 consistent/conflict/unverifiable；D07 歧义单位对弃权；D12 总量歧义弃权；D14 只在表头写 total 时才判 |
| severity | 2 | 13 类 finding_type × 2 档 criticality 全部按矩阵推导；未确认行 `severity_confirmed=false` |
| grading | 5 | 全通过 → `no_findings`；有 S2 → `major_revision`；有 S1 → `unsound`；多数弃权 → `insufficient_evidence`；`not_applicable` 离开分母 |
| contract | 3 | 必需字段来自案例契约；缺字段 → `partial` 且列名（**不编造**） |
| pipeline | 18 | 页数=固定页数；切片全部 verified；图表带缓存数据；notes 分离且每页有文本；模板部件零改动；无字面字体；页数一致；数值冲突被检出；缺图 → `labelled_gap`；Office 引擎记 `not_exercised`；真实 PDF + 逐页 PNG；契约字段齐备；readback PASS；无未解析 rels/悬空 rid/内容类型缺口 |
| modes | 6 | EX02(edit)/EX03(adapt) 端到端跑通、页数正确、结果结构化 |
| render | 2 | 缺 PPTX 时**不产出 PDF**（不编造）；几何预览回退标注 `box_glyph` |
| determinism | 3 | 同一目录二次运行：`result.json`/计划/证据映射/渲染清单/PPTX **逐字节一致**；`PYTHONHASHSEED=7` 同样一致 |
| package | 4 | 独立包体审计 PASS；无二进制；无字节码缓存；`GITHUB_URL.txt` 首行是规范链接且目录名=已发布 skill 名 |
| advisory | 11 | 11 个 CLI 在不可用/正常输入上全部 `exit 0` |

## 4. 资源守卫（约 3× 随包示例）

```bash
python3 scripts/resource_guard.py
```

- 结果：**PASS**。输入 7,783 字节 ≈ 3× 随包示例材料。
- 单脚本耗时：`ingest 0.052 s` · `plan 0.054 s` · `evidence_check 0.037 s` · `figures 0.053 s` ·
  `numeric_audit 0.045 s` · `build 0.058 s` · **`render 6.087 s`** · `validate_deck 0.064 s` · `result 0.041 s`
  （限 `resource_guard_max_single_seconds = 10`）。
- 总耗时 **6.491 s**（限 `resource_guard_max_total_seconds = 60`）；
  子进程峰值 RSS **277.6 MiB**（限 `resource_guard_max_child_rss_mib = 512`）。
- 说明：render 的耗时几乎全部来自**真实栅格化 + 逐页预览解码**；它是唯一的重活，且被公开限值约束。

## 5. 三案端到端（generate / edit / adapt）

```bash
python3 scripts/make_synthetic_case.py --out /tmp/cases --case all
# 再对每个 case 跑 10 步流水线（见 README §2）
```

| case | 模式 | 页数 | 计划观察项 | 切片复检 | 数值复算 | 校验 | 结果 | 回读 |
|-|-|-|-|-|-|-|-|-|
| EX01 | generate | 9 | 0 | 12 verified / 0 misplaced / 0 not_found / 0 unverifiable | 4 conflict / 6 consistent / 2 unverifiable(弃权) | `ok`，0 findings | `complete`，`no_findings`，coverage 1.0 | PASS |
| EX02 | edit | 6 | 0 | 7 / 0 / 0 / 0 | 4 / 6 / 2 | `ok`，0 findings | `complete`，`minor_revision`，coverage 1.0 | PASS |
| EX03 | adapt | 5 | 0 | 4 / 0 / 0 / 0 | 4 / 6 / 2 | `ok`，0 findings | `complete`，`minor_revision`，coverage 1.0 | PASS |

每个 case 的产物：可编辑 PPTX（模板部件逐字节一致，`changed = []`，`literal_fonts_used = 0`，
`overflow_worst ≈ 0.44`，碰撞 0，出界 0）、真实 PDF、逐页预览 + 联络表、9/6/5 个**独立** notes 部件、
以及契约形态 `result.json`。EX01 的图表对象带 `cached_series` 与 `has_external_data = true`（**数据绑定**）。

**机器检出的 4 条材料自身不一致**（EX01 材料里故意写错，属于"来源不一致"而不是页面缺陷）：
`7/20 (30.0%)`（D01，实为 35.0%）、`18.4% (约 15%)`（D04，按印象取整）、
`40+35+30 = 105` 却写 `N = 100`（D12）、`From 12% to 18%, i.e. 6% increase`（D03，实为 6 个百分点 / 相对 50%）。
同时 `126 mg/dL (7.0 mmol/L)` 因缺分析物名 → **D07 弃权**（歧义单位对），不误报。

## 6. 同输入 A/B（示意分，非平台分数）

```bash
python3 scripts/ab_harness.py --out examples/ab --case all --json
```

| case | 基础 Agent（无 Skill） | 本 Skill | 差值 | 关键量（base → skill） |
|-|-|-|-|-|
| EX01 | 37.836 | 90.788 | +52.952 | 可核验切片 0 → 12；返工页 9 → 0；真实图表 0 → 1；notes 页 0 → 9 |
| EX02 | 37.836 | 82.975 | +45.139 | 可核验切片 0 → 7；返工页 6 → 0 |
| EX03 | 37.836 | 83.562 | +45.726 | 可核验切片 0 → 4；返工页 5 → 0 |

两臂记录都保存在 `examples/ab/ab-scores.json`（含 `same_input_confirmation` 与两边哈希），
报告在 `examples/ab/ab-report.md`，其中逐项子权重都给出"权重 × 机器可核验的分子/分母"。
**这些是作者自编合成案例上的示意值，不是平台分数。**

## 7. 确定性

- 同一 work/output 目录二次运行：`result.json`、`slide-plan.json`、`evidence-map.json`、
  `render-manifest.json`、`validation-report.json`、`content-preservation-ledger.json` 与
  `presentation.pptx` **SHA-256 全部相同**；`PYTHONHASHSEED=7` 亦相同（self_test determinism 组 3/3）。
- 实现手段：zip 时间戳固定为 1980-01-01、部件名排序、JSON `sort_keys` + 1 空格缩进 + 结尾换行、
  记录里不写墙钟时间戳（PDF 的 `/CreationDate` 固定为 `D:19800101000000Z`）。

## 8. 渲染与诚实性（真实执行）

- 后端链实测：`office 引擎` → **not_exercised**（本机无 soffice/libreoffice，原因写入
  `render-manifest.json.not_exercised`）；`pdftoppm` → **not_installed**；PDF 栅格 →
  **macOS CoreGraphics**（`CGPDFDocument → CGBitmapContext → CGImageDestination`，命令与页数入记录）；
  PDF 由**随包写出器读取真实 `presentation.pptx`** 生成（真实导出件，非 Office 引擎渲染，已声明）。
- 预览：每页真实 PNG（120 DPI 栅格 / AppKit 路径另记录系统字体与替换），联络表用**真实预览**拼接。
- 字体替换检测**已启用**：比较 PDF 栅格与系统字体渲染的墨迹比（< 0.2 记 `font_substitution`）。
  在本机这三案的检出数为 0（PDF 栅格确实带墨迹），该字段为 0 是**实测**结果而非占位。
- 未编造项：缺 PPTX 时**不产出 PDF**（self_test render 组）；无 soffice 时**不写"渲染成功"**。

## 9. 缺口表

```bash
python3 tests/gap_matrix.py --out ../evidence --json
```

- 结果：**39 行**题面要求 → **38 行 covered**、**1 行 partial**（S39 渲染保真度：本机无 Office 引擎，
  human-readable 渲染记 `not_exercised`，只给出随包 PDF + CoreGraphics/AppKit 可检证据）、**0 行 absent**。
- 完整表（含基础臂对照列）见 `evidence/GAP_TABLE.md`。

## 10. 已知限制（与 SKILL.md §限制 一致，均记 `not_exercised`）

1. Office 引擎（LibreOffice/PowerPoint）human-readable 渲染保真度：**未执行**。
2. poppler `pdftoppm` 路径：**未执行**（本机无该工具；走 CoreGraphics）。
3. 图表内嵌 xlsx 工作簿的**打开**验证：**未执行**（只做 zip/部件/rels/XML 结构校验）；
   图表数据与页面数值的一致性由 D09 机检。
4. 随包 PDF 的 CJK 字形依赖查看器替换；已实现**字体替换检测**，但不宣称字形一定可见。
5. 探针是启发式：非常规措辞会让某条复算**弃权**（可见于 `numeric-audit.totals.unverifiable = 2`）。

新增 `numbers_test.py`、`chart_test.py`，在包根直接用 Python 3 运行。自编输入覆盖小数、指数、符号、百分比阈值、计数与率混列、缺测类别和千分位。布局和源文歧义仍需人工复核；这些检查不代表 Office 引擎渲染或盲测分数。
