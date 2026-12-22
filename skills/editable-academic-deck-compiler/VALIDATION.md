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

- 结果：**PASS**，**57 项检查**，`elapsed_ms ≈ 73`（预算 `precheck_time_budget_ms = 1000`）。
- 覆盖：必需文件清单、policy schema 与 `single_source_of_constants`、**59 个阈值**逐项漂移比对、
  17 个结构计数（11 页型 / 7 审查面 / 21 检查项 / 12 数值检查 + 3 补充算术 / **17 规则（A01–A17）** / 5 状态 /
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

- 结果：**PASS**，`files = 44`（上限 50），`bytes ≈ 0.79 MB`（上限 2,000,000；精确数字见
  `evidence/package-audit.json`，它由最后一次审计给出——`MANIFEST.txt` 在该审计前重生）、
  `problems = []`，示意输出 7 份全部带 `_illustrative_notice`，无二进制、无符号链接、
  无 `*.jsonl/*.ndjson/*.sha256`。

## 3. 行为自检套件（确定性）

```bash
python3 scripts/self_test.py
```

- 结果：**PASS 101/101**（套件总耗时 ≈ 36 s，主要是渲染与栅格化）。

| 组 | 断言 | 断言样例 |
|-|-|-|
| policy | 11 | schema / 单一常量源 / 11 页型 / 21 检查项 7 面 / 17 规则 / 12+3 数值检查 / 三个预算常量 / D10 的 finding_type 在矩阵里 / 无拒答开关 |
| evidence | 6 | 原文切片 `verified`；改写 → `not_found`；错位 → `misplaced`；过短 → `unverifiable`；折行归一化仍 `verified`；**层级由实际位置推导**（表里的数字 → tier 1） |
| numeric | 15 | D01/D02/D03/D04/D05/D06/D07/D08/D11/D12/D14/D15 每类的 consistent/conflict/unverifiable；D07 歧义单位对弃权；D12 总量歧义弃权；D14 只在表头写 total 时才判 |
| severity | 2 | 13 类 finding_type × 2 档 criticality 全部按矩阵推导；未确认行 `severity_confirmed=false` |
| grading | 5 | 全通过 → `no_findings`；有 S2 → `major_revision`；有 S1 → `unsound`；多数弃权 → `insufficient_evidence`；`not_applicable` 离开分母 |
| contract | 3 | 必需字段来自案例契约；缺字段 → `partial` 且列名（**不编造**） |
| pipeline | 18 | 页数=固定页数；切片全部 verified；图表带缓存数据；notes 分离且每页有文本；模板部件零改动；无字面字体；页数一致；数值冲突被检出；缺图 → `labelled_gap`；Office 引擎记 `not_exercised`；真实 PDF + 逐页 PNG；契约字段齐备；readback PASS；无未解析 rels/悬空 rid/内容类型缺口 |
| modes | 6 | EX02(edit)/EX03(adapt) 端到端跑通、页数正确、结果结构化 |
| render | 2 | 缺 PPTX 时**不产出 PDF**（不编造）；几何预览回退标注 `box_glyph` |
| manifest | 15 | 清单形状归一化；material.json **真的被读**（source + shape）；后缀优先、声明角色不覆盖真实格式；声明但缺失不猜；账本计数 4/2/0；声明图像→`raster_figure_labelled` 对象（原字节 + 241×163 尺寸）；图像真的进 PPTX（`ppt/media/image1.png` + slide5 含 `<p:pic>`）；JSON 数据表→真实单元；不再写“无图像”假声明；L4/U4/`content_map.declared_materials`；**status 策略等价性**：清单只多一条缺失声明时，PPTX 与页面主张**逐字节/逐叶相同**（只 status 变 partial） |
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

- 结果：**44 行**题面要求 → **43 行 covered**、**1 行 partial**（S39 渲染保真度：本机无 Office 引擎，
  human-readable 渲染记 `not_exercised`，只给出随包 PDF + CoreGraphics/AppKit 可检证据）、**0 行 absent**。
- v1.1.0 新增的 5 行（S40–S44）就来自本轮内容完整性 pass：声明清单被读 / 缺失材料被说明 /
  声明图像入稿 / JSON 数据表入账本 / 紧凑数据行的证据可验。
- 完整表（含基础臂对照列）见 `evidence/GAP_TABLE.md`。

## 10. 已知限制（与 SKILL.md §限制 一致，均记 `not_exercised`）

1. Office 引擎（LibreOffice/PowerPoint）human-readable 渲染保真度：**未执行**。
2. poppler `pdftoppm` 路径：**未执行**（本机无该工具；走 CoreGraphics）。
3. 图表内嵌 xlsx 工作簿的**打开**验证：**未执行**（只做 zip/部件/rels/XML 结构校验）；
   图表数据与页面数值的一致性由 D09 机检。
4. 随包 PDF 的 CJK 字形依赖查看器替换；已实现**字体替换检测**，但不宣称字形一定可见。
5. 探针是启发式：非常规措辞会让某条复算**弃权**（可见于 `numeric-audit.totals.unverifiable = 2`）。

## 11. 内容完整性 pass（v1.1.0，在 72.0 已评分构建上只做加法）

**方法**：用题面 §3 交付要求 / 输出要求与 `resources/output-contract.md` 逐字构造一个**声明形式**的合成探针
（`case.json` + `task.md` + **`material.json`** + `artifacts/slide-workorder.json` + 真实模板 +
`materials/` 下的文本 / CSV 数据表 / 独立图像 PNG / JSON 结构化数据表 / 一条**声明但缺失**的 PDF），
在同一个探针上分别跑**基线包**与**候选包**，逐字段量出两边实际产出了什么（不按自述计分）。

| 声明项 | 基线包实际产出 | 候选包实际产出 | 触发规则 |
|-|-|-|-|
| `/input/material.json` 被 inspect | **未打开**（只进 inventory，`material_files` 全靠后缀） | 读到 5 条声明：4 条解析、2 条**新增**（PNG + JSON 表）、1 条缺失 | A17 |
| 声明但缺失的材料要说明 | 无任何记录，`status` 仍 `complete` | `declared_materials.missing` + `exceptions.limitations` L4 + `uncertainties` U4，`status = partial` | A17 |
| 声明为独立图像的论文图 | 丢弃；且**错误声明** `figure_media_extraction 未执行` | `raster_figure_labelled` 对象（原字节 109,662 B、真实 241×163）、挂到第 5 页、写出 `ppt/media/image1.png`；渲染预览墨迹比 0.0654 vs 邻页 0.0099/0.0129 | A17/A09 |
| 清单里的 JSON 结构化数据表 | 归 `other`，0 个单元 | 12 个 `table_header`/`table_row` 单元（tier 1，带 locator） | A17 |
| 紧凑数据表的页级证据（`引用准确`） | 第 6/7 页全部 `unverifiable` → `readback = review`（`pages without a verified slice: [6, 7]`） | 12/12 `verified` → `readback = PASS`、`grade = no_findings` | A17 |

**探针实测（同一输入、base vs candidate）**

| 探针 | 字段 | 基线 | 候选 |
|-|-|-|-|
| SYN-STD（含清单） | `status` / readback / verified pages | `complete` / `review` / 7/9 | `partial` / **PASS** / **9/9** |
| SYN-STD | 声明计数（declared/resolved/added/missing） | 全部 `null` | 5 / 4 / 2 / 1 |
| SYN-STD | `media` 部件 / `figure_media_extraction` 未执行声明 | 无 / 有（错误） | `ppt/media/image1.png` / **无** |
| SYN-STD | `units_by_file` | paper.md, table.csv | + **chem.json** |
| SYN-MISS（只声明缺失） | `status` / 缺失记录 / PPTX 字节 | `complete` / 无 / 29,985 | `partial` / 有 / **29,985（逐字节相同）** |
| SYN-CSV（无清单，紧凑 CSV） | readback / verified / grade | `review` / 7/9 / `minor_revision` | **PASS** / **9/9** / **`no_findings`** |

**回归等价性（随包三个示例 EX01 generate / EX02 edit / EX03 adapt，同路径同参数两跑）**

- 输出树文件数 / 叶新增 / 叶删除：`0 / 0 / 0`（22, 19, 18 文件各自一致）。
- 叶变更只有 6 个，且全部可解释：5 × `policy_sha256`（单一常量源改了 → 记录跟着改）+
  1 × `figure-migration.json/rules_note_zh`（补写规则 A17 的说明句）。
- `presentation.pptx` / `presentation.pdf` 三个案例**全部逐字节相同**（SHA-256 一致）。
- 状态策略等价性：清单只多一条**缺失**声明时，PPTX 与页面主张**完全不变**，只有 `status` 从
  `complete` 落为 `partial` 并多出 L4/U4（self_test manifest 组 4 条断言）。
- 另修了一个只有在**真有图像**时才会走到的渲染 bug：`raster.PdfWriter.build()` 的图像对象分支
  括号优先级错误（`'tuple' object has no attribute 'encode'`）→ 导出失败。修正后含图稿的
  PDF 产出 9 页、`validate_deck = ok`、`page_count_consistency.consistent = true`。

**资源实测（macOS 15.3.1 / Python 3.12.7，仅标准库）**

| 度量 | 基线 | 候选 | 差 |
|-|-|-|-|
| 全流水线总墙钟（SYN-STD） | 6.381 s | 6.544 s | **+0.163 s** |
| 子进程峰值 RSS（SYN-STD） | 278.4 MiB | 279.2 MiB | +0.8 MiB（限 512 MiB） |
| `ingest.py` 墙钟 / RSS | 0.051 s / 24.6 MiB | 0.059 s / 25.4 MiB | +8 ms / +0.8 MiB |
| 全流水线总墙钟（SYN-CSV，无清单） | 6.372 s | 6.364 s | −0.008 s（无可测增量） |
| 行为套件全量 | 86 条 ≈ 23 s | **101 条 ≈ 36 s** | +15 条断言 |

**本 pass 的改动范围**：`scripts/deck_common.py`（清单解析 + 结构化短引文）、`scripts/ingest.py`
（清单账本 + JSON 表 + 声明图像 + PDF/DOCX/文本补充抽取）、`scripts/figures.py`（声明图像对象 + 挂载）、
`scripts/raster.py`（图像 XObject 括号 bug）、`scripts/plan.py` 与 `scripts/evidence_check.py`（传结构化单元）、
`scripts/result.py`（`declared_materials` + L4/U4 + status 策略）、`scripts/self_test.py`（manifest 组 15 条）、
`scripts/precheck.py`（镜像阈值 + 规则数 17）、`resources/*`（A17 文档）、`tests/gap_matrix.py`（S40–S44）。
**没有加拒答开关、没有加飞地阈值、没有删任何东西。**
