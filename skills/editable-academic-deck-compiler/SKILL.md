---
name: editable-academic-deck-compiler
description: >-
  Turn one supplied research material (paper text, PDF, table or an existing deck) plus a
  supplied master/layout template into a reviewable academic presentation: a page-level plan
  whose every claim carries a locator and a verbatim slice that is re-verified independently,
  a declared 11-type slide taxonomy, object-kind-aware figure/table migration (measured data
  becomes a real editable chart with bound data, raster images are preserved byte-for-byte and
  labelled, missing figures become a labelled gap instead of a fake curve), speaker notes in
  separate notesSlide parts, machine-checkable text-length/hierarchy rules, a deterministic
  numeric and unit audit (D01-D15) with published tolerances, a template-native editable PPTX
  compiled from the real masters/layouts/theme, an honest render record with real PDF and
  per-page PNG previews, and a contract-shaped result.json that keeps every supplied
  output_contract field. Grades what the material does NOT support as a visible abstention
  instead of inventing bullets. Use for 论文转学术 PPT、论文转演示、学术汇报、页级大纲、
  证据映射、图表迁移、讲稿备注、模板版式适配、导出渲染、逐页 diff、演示稿迭代, paper-to-deck,
  paper-to-slides, academic presentation generation, slide plan with provenance, figure and
  table migration, speaker notes, template-native deck compilation, deck QA and render
  verification, whenever a case supplies material plus a template and asks for an editable
  presentation whose claims can be re-checked.
---

# Editable academic deck compiler

Turn a supplied research material into a **reviewable academic presentation**: a page-level plan
whose claims are locatable, an editable template-native deck, real exports, and a contract-shaped
result — with what the material does *not* support recorded as a visible **abstention** instead of
an invented bullet.

`/input/case.json`, `task.md`, `material.json`, `artifacts/slide-workorder.json` and every file they
name are the **only ground truth**. File names, domain labels, this Skill and any web text are
navigation aids. **实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

Work in `/app/work`; final artifacts and `result.json` go to `/app/output`.

## 用途与适用对象（what this does / does not do）

**触发（trigger）**：case 提供科研材料（正文/PDF/表格/既有演示稿）+ 目标母版 + 固定页数/听众/时长，
要求交付**可编辑的学术演示稿**、页级主张与证据定位、讲稿备注、图表迁移、导出件与版本记录时加载本 Skill。

**Does:** 识别真实输入并哈希登记；给出页级**单主张**计划（页型来自公开 11 类分类）；把每条主张挂到
`locator` + **原文切片**并由 `evidence_check.py` 独立复检；按**对象种类**决定图表迁移方式；
把讲稿写进独立的 notes 部件；按公开阈值做机器可检的长度/层级/溢出检查；用固定容差复算 D01–D15 数值与单位；
由**真实母版/版式**编译可编辑 PPTX（主题字体记号、可编辑表格/图表 + 内嵌工作簿）；产出真实 PDF 与逐页
PNG 预览并记录后端；把结果映射到案例自己的 `output_contract`；把无法验证的部分写成 `not_exercised`。

**明确不处理（does not）：** 论文精读与文献综述、科研绘图的数据可视化算法本身、学术写作润色、PPT 软件
开发；也不替作者判定科学结论真伪，只保证页面上的数字/图注/单位与材料一致、可复核。

**边界（相对已有方案）**：通用"论文转 PPT"只会把段落塞进文本框，数字按印象取整、图注对不上；
模板适配工具只换配色、常顺手改坏母版；README 式文档说明"应该做什么"但不指向**这一篇**的哪一句。
本 Skill 补的正是中间那一层：**逐页判断挂到可再定位的原文 + 公开阈值 + 可复算的数字**，并且把
"材料不足以判断"做成**被计分的输出**。

## 输入与输出契约（Runtime contract）

| Item | Location |
|-|-|
| Case + task | `/input/case.json`, `/input/task.md` |
| Workorder | `/input/artifacts/slide-workorder.json`（模式/听众/时长/页数/必需小节/是否允许省略） |
| Material | `/input/material.json` + 它指名的每个真实文件（PDF/文本/表格/独立图像/起始稿 PPTX）；清单被**真正读取**（规则 A17），声明了但缺失的材料单独记账 |
| 目标母版 | workorder 里的 `target_template`（真实 `target-template.pptx`） |
| Mounted Skill | `/skills/weekly-skill/` |
| Work artefacts | `/app/work/`（source-index / material-index / slide-plan / evidence-map / figure-migration / numeric-audit / build-record / change-log / content-preservation-ledger / validation-report / render-manifest / readback） |
| Final deliverable | `/app/output/result.json`（保留案例 `output_contract` 的每个字段名与 `case_id`） |
| Editable deck | `/app/output/presentation.pptx`（母版/版式/主题部件逐字节来自模板） |
| Rendered | `/app/output/presentation.pdf`, `/app/output/previews/slide-XX.png`, `contact-sheet.png` |
| Dependencies | **Python 3.9+ 标准库即可**（`zipfile`/`xml.etree`/`zlib`/`struct`/`re`）。可选宿主工具：LibreOffice/soffice（真实 Office 引擎渲染）、poppler `pdftoppm`（PDF 栅格）、macOS CoreGraphics/AppKit（PDF 栅格与系统字体预览）。**不需要** python-pptx / lxml / Pillow / reportlab。 |
| Determinism | 同一输入重复运行产出**逐字节一致**的 plan / evidence-map / PPTX / result.json（zip 时间戳固定、部件排序、无墙钟时间戳） |
| Budget | 每案例最多 `budget_max_model_requests_per_case = 64` 次模型请求、`budget_max_case_seconds = 900` 秒、`budget_max_response_tokens = 16384` tokens（含推理）；本包脚本自身合计 < 1 秒（渲染阶段见资源守卫） |
| Runtime artifacts | 二进制产物（PPTX/PDF/PNG）在 `/app/output` 下保留，独立于 result.json 的有效性 |

读真实文件。没有文本层的 PDF 记 `requires_ocr`（用宿主 OCR 按页处理并标明抽取质量）；加密 PDF 记
`pdf_encrypted` 且**不猜内容**。

### 先保存诚实的中期结果（checkpoint first，规则 A02）

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/ingest.py --input /input --work /app/work --output /app/output
```

`ingest.py` 先发现并哈希每个输入、抽取材料、登记模板，然后**立刻**写出契约形态的 **partial**
`/app/output/result.json`。此后中断也不会留下空包。

## 调用方式（六步，全部 advisory）

```bash
S=/skills/weekly-skill/scripts

python3 $S/ingest.py       --input /input --work /app/work --output /app/output
python3 $S/plan.py         --work /app/work --output /app/output        # 或 --plan 提交代理自写计划
python3 $S/evidence_check.py --work /app/work --output /app/output
python3 $S/figures.py      --work /app/work --output /app/output
python3 $S/numeric_audit.py --work /app/work
python3 $S/build.py        --work /app/work --output /app/output
python3 $S/render.py       --work /app/work --output /app/output
python3 $S/validate_deck.py --work /app/work --output /app/output
python3 $S/check.py        --work /app/work --output /app/output --stage bundle
python3 $S/result.py finalize --work /app/work --output /app/output --case /input/case.json
python3 $S/result.py readback  --work /app/work --output /app/output --case /input/case.json
```

代理自己的工作是中间那一步：读材料、定叙事、写主张（写进 `/app/work/agent-plan.json` 或用 `--plan`
传入）。脚本负责其余全部：哈希、定位、复检、复算、编译、渲染、校验、契约映射与回读。

### 页面计划长什么样（`/app/work/slide-plan.json`）

```json
{
 "deck_id": "实际 case_id", "mode": "generate|edit|adapt",
 "slides": [
  {
   "index": 5, "slide_type": "results_figure", "role": "results_figure",
   "layout": "Two Content",
   "title": "图 2 的漂移误差被压到 5.4%",
   "claim": "中位漂移误差从 18.4% 降到 5.4%。",
   "claim_kind": "reported_fact",
   "bullets": [{"text": "18.4% → 5.4%（24 h）", "level": 0, "source_refs": ["SU0010"]}],
   "figure_refs": [{"object_id": "Figure 2", "kind": "measured_data",
                    "caption": "Figure 2. 漂移误差随时间下降（轴：时间 (h) 与误差 (%)）",
                    "locator": "material.md#§结果¶5", "migration_state": "editable_chart"}],
   "sources": [{"id": "S5.1", "locator": "material.md#§结果¶1",
                "quote": "峰位漂移的中位误差从 18.4% (约 15%) 降到 5.4%。",
                "kind": "reported_fact", "unit_id": "SU0010", "tier": 2}],
   "speaker_notes": {"explain": "……", "transition": "下一页核对限制。", "caveat": "……"},
   "time_seconds": 75
  }
 ]
}
```

`plan.py` 会规范化任何提交的计划：页型不在公开分类里 → 记 `taxonomy_violation` 并映射到 `content`；
必需页缺失 → 从材料索引自动补页并标 `autofilled: true`（**绝不静默丢页**）；超过固定页数 → 优先保留
必需页；长度/层级/单主张/时长/页序全部按公开阈值给出**带依据**的观察项。

## 证据锚定与三态语义（规则 A03/A04/A05）

| 状态 | 含义 |
|-|-|
| `verified` | 切片是被引范围的**原文切片** |
| `misplaced` | 切片真实存在于材料，但不在被引位置 → 该判定**封顶** `pending_recheck` |
| `not_found` | 材料里根本没有这个切片（编造或改写）→ 封顶 `pending_recheck` |
| `unverifiable` | 切片 < `quote_min_chars`(24) 或该范围没有文本 → 弃权 |

**证据层级（tier）由片段实际位置决定，而不是由声明决定**（规则 A04）。层级 > `met_tier_max`(2) 的判断
封顶 `pending_recheck`（真实但太浅）。复检前做空白归一化，跨行折行的切片仍判 `verified`。

## 数值复算（D01–D15，固定容差，只有能解析的数字才判）

| ID | 检查 | 限值键 | 判定语义 |
|-|-|-|-|
| D01 | `k/n (p%)` 三数一致 | `pct_tolerance_pp` | 一致 / 冲突 / 不可判定 |
| D02 | `a + b (+ c) = total` | `sum_abs_tolerance` | 同上 |
| D03 | 百分点 vs 百分比变化混用 | `pp_vs_pct_tolerance` | 写明"百分点"时判一致 |
| D04 | "约/≈" 重复值 = 按印象取整 | `round_drift_tolerance` + 末位半格 | 同上 |
| D05 | 95% CI 关于点估计对称 | `ci_symmetry_tolerance` + 三个数末位半格 | 同上 |
| D06 | 比值 `a/b = c` | `ratio_rel_tolerance` | 同上 |
| D07 | 同一量双单位换算 | `unit_pair_rel_tolerance` | 歧义单位对（含 `mg/dL ↔ mmol/L`）→ 不可判定 |
| D08 | SI 前缀/量级 | `scale_rel_tolerance` | 同上 |
| D09 | 图表缓存数据 ↔ 页面主张 | `chart_claim_rel_tolerance` | 绑定不唯一 → 不可判定，**不判冲突** |
| D10 | 有效数字不得超过来源精度 | `sigfig_extra_digits` | norm_violation |
| D11 | 均值/中位数与所列数值一致 | `stat_rel_tolerance` | 需"关键词 + 连续枚举 + 明示值" |
| D12 | 分组人数之和 = 报告 N | `n_flow_abs_tolerance`(0) | 多个候选总量 → 不可判定 |
| D13 | 相对变化 `(new-old)/old` | `ratio_rel_tolerance` | 同上 |
| D14 | 表行"部分 = 合计" | `sum_abs_tolerance` | **仅当表头末列是 total/sum/合计** 才判 |
| D15 | 时间/长度换算 | `unit_pair_rel_tolerance` | 同上 |

只有能解析、能唯一绑定的数字才判 `conflict`；其余一律 `unverifiable` 并**弃权**（规则 A07）。
每条都带 `observed / recomputed / limit_key / limit / locator / context`，第二个人可以重算。

## 图表迁移：对象种类决定方式（规则 A09）

| kind | 迁移方式 | 可编辑性 |
|-|-|-|
| `measured_data` | 数值来自材料表格 → 可编辑图表（`strCache`/`numCache`）+ 内嵌 xlsx 工作簿 | 保留 |
| `tabular_data` | 真实单元格表格 | 保留 |
| `raster_photo` / `schematic_vector` | **保留原始字节** + 编号/图注/单位标注 | 记录丢失 |
| `equation` | 以文本保留（未转 OMML 时记录） | 记录丢失 |
| `unknown` | `pending_recheck`（弃权，不是拒答） | — |
| 材料缺图 | `labelled_gap`：留定位与标注缺口，**不替换无关图片** | — |

图注与对象必须共享 ≥2 个有意义 token（拉丁词 ≥4 字母或中文二元组）才允许绑定 —— 这条规则专门挡住
"把通过率表格冒充误差曲线图"的**数据错绑**。

## 声明的材料清单（规则 A17）

`/input/material.json`（或 case 自己的 `materials` 清单）是**声明的输入契约**，不是装饰。`ingest.py` 先走查输入树（后缀发现），再把清单里的条目**增补**进证据账本：

| 声明/真实文件 | 处理 |
|-|-|
| 清单存在，条目按**真实后缀**分类（角色只作回退，不拿标签冒充内容） | 文本/CSV-TSV/JSON 数据表/PDF/DOCX → 真实 `SU####` 单元 + locator |
| 独立图像材料（`*.png` / `*.jpg` 等，清单声明） | 记入 `declared_images`；`figures.py` 建 `raster_figure_labelled` 对象：**保留原始字节** + 真实尺寸 + 清单里的图注/编号；若计划里有对应图页则挂载并真的在 PPTX 里放图（`ppt/media/imageN.png`），数字**不从像素反推** |
| JSON 结构化数据表 | 行/列表转真实表格单元（tier 1），可与其它表一样被引用、复算、建可编辑图 |
| 声明了但输入里没有 | 逐条记进 `material_index.declared_materials.missing`，在 `result.json` 的 `content_map.declared_materials.missing`、`exceptions.limitations`（L4）与 `exceptions.uncertainties`（U4）里**说明**；至少一个声明材料能解析时运行 `status = partial`（只描述运行性，**不是拒答**） |
| 声明了但本包无抽取器（如 `*.xlsx`） | 记 `not_extracted` + `exceptions.not_exercised`，**不拿文本近似冒充** |
| 没有清单 | 退回纯后缀发现，行为与以前完全一致（逐字节无差异） |

清单是**增补**：走查已经找到的材料不会被清单限制或删掉。

## 模板约束与讲稿分离（规则 A11/A12）

- 母版、版式、主题、`presProps/viewProps/tableStyles`、`docProps` 部件**逐字节复制**；只有
  `ppt/presentation.xml`、它的 rels、`[Content_Types].xml` 是重建的 → 改一页不会连带改坏后面所有页。
- 页面文字只允许**主题字体记号** `+mj-lt` / `+mn-lt` / `+mj-ea` / `+mn-ea` / `+mj-cs` / `+mn-cs`
  与 `a:schemeClr` 引用；出现字面个人字体名会被记为 `literal_fonts_used` 并报 `template_deviation`。
- 讲稿写进**独立的 `ppt/notesSlides/notesSlideN.xml`**（`p:ph type="body" idx="1"`），与 slide 部件分离。
- 文本长度/层级/溢出按公开常量估算（`latin_char_width_factor` 0.52 / `cjk_char_width_factor` 1.04 /
  `line_height_factor` 1.25）；溢出比只**记录**，**绝不靠缩小字号掩盖**（不得低于 `body_min_pt` 14）。

### 机器可检的文本规则（每条违规都带 `{field, value, limit}`）

`title_max_chars = 64` · `claim_max_chars = 180` · `bullet_max_chars = 120` ·
`bullets_per_page_max = 7` · `hierarchy_levels_max = 2` · `notes_max_chars = 1200` ·
`title_min_pt = 24` · `body_min_pt = 14` · `overflow_ratio_warn = 0.95` ·
`overflow_ratio_critical = 1.10` · `quote_min_chars = 24` · `quote_min_chars_structured = 8` · `met_tier_max = 2`

**结构化短引文的硬条件**：`quote_min_chars = 24` 是面向散文的长度阀值。当一个引文**完全等于**
一个结构化材料单元（表行/表头/图注/标题，已空白归一化）且长度 ≥ `quote_min_chars_structured = 8` 时，
它是**完整的原文切片**（例如 `linear,7,20,35.0` 是一整条数据记录，不是被截断的碎片）→ `verified`；
仅当仍在被引范围内才算，所以语义不变：`misplaced` 仍封顶 `pending_recheck`，改写仍 `not_found`。

## 渲染与诚实性（规则 A14）

后端链（`--backend auto`）：`office 引擎（LibreOffice/soffice）→ PDF → 栅格` →
`随包 PDF 写出器（读取真实 presentation.pptx）→ PDF → 栅格（poppler / macOS CoreGraphics）` →
`macOS AppKit 系统字体渲染（含 CJK 字形）` → `内部几何预览（glyph_fidelity = box_glyph）`。
每次尝试都写进 `render-manifest.json.attempts`（命令、退出码、页数、stderr 尾巴）。**没有真实渲染就记
`not_exercised` 并写原因；绝不编造 PDF/PNG，也绝不以退出码代替"渲染成功"。**
**导出字体替换是被检测的**：PDF 栅格墨迹显著少于本机字体渲染（比值 < 0.2）时，该页记
`font_substitution` 观察项并给出 `{field, value, limit}`。

## 分级与严重度（推导，不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`，
12 类缺陷 × 2 档全部公开；未确认行标 `severity_confirmed = false`；`pending_recheck` 取"若确认后"的等级。

| finding_type | critical 检查项上 | standard 检查项上 |
|-|-|-|
| `value_mismatch` | S1 | S2 |
| `unsupported_claim` | S1 | S2 |
| `caption_mismatch` | S1 | S2 |
| `figure_fabricated` | S1 | S2 |
| `master_damage` | S1 | S2 |
| `template_deviation` | S2 | S3 |
| `overflow_or_clip` | S2 | S3 |
| `font_substitution` | S2 | S3 |
| `version_loss` | S2 | S3 |
| `taxonomy_violation` | S2 | S3 |
| `structure_deviation` | S2 | S3 |
| `advisory` | S4 | S4 |

**A. 复核完备度**：`coverage = 可判定 /（可判定 + 待复核 + 未检查）`；`not_applicable` 离开分母；
审查面 coverage < `dimension_coverage_floor`(0.50) → 该面 `insufficient_evidence`；
总体 < `overall_coverage_min`(0.50) → `verdict = insufficient_evidence`；
`verdict_for_the_review` 只有 `clean` / `review`，**`review` 是复查提示，绝不是拒答**。

**B. 演示稿判定**：存在 S1 → `unsound`；存在 S2 → `major_revision`；只有 S3/S4 → `minor_revision`；
无 finding → `no_findings`。`finding_index = Σ severity_weight`（S1=8, S2=4, S3=2, S4=1）。
**"审出多少条"不是质量指标。**

**状态词表**：`pass` / `problem` / `pending_recheck` / `not_checked` / `not_applicable`。
**关键区分**：`error` = 有正向反驳证据；`insufficient_evidence` = 材料**没有报告**；
`not_checked` = 材料**没给我们**（缺图/无文本层/不可解析）。三者不可混。
`status` → `complete` / `partial` / `unable_to_determine` / `failed` 只描述**运行性**；
科学证据缺失只让某一行弃权，**不让整次运行失败**。

## 输出契约（result.json）

根字段来自案例自己的 `output_contract`（必要时也接受 `{required, strict}` 形式）：

- `case_id`；`status`（`complete` / `partial` / `unable_to_determine` / `failed`）；
- `editable_source`：源文件路径与哈希、模板来源与逐字节继承记录、课件版式、可编辑对象计数、
  **`literal_fonts_used`**（必须为 0）、图表与媒体、notes 部件清单；
- `export_artifact`：PDF 路径/哈希/页数/后端、`office_engine_exercised`、`not_exercised`、
  字体替换记录、预览后端与字形保真度、页数一致性；
- `content_map`：逐页 `index/slide_type/role/title/claim/claim_kind/bullets/figure_refs/
  sources(locator+quote+quote_check+tier)/speaker_notes/time_seconds/layout/overflow_ratio/open_gap`
  + `figure_objects` + `numeric_audit` + 保留账本计数 +（仅当清单有新增/缺失时）`declared_materials`；
- `compliance_checks`：21 条检查项（7 个审查面）× `judgement/status/severity/basis{field,value,limit}`
  + `grade`（coverage / per_surface / finding_index / verdict）；
- `exceptions`：`contract_conformance`（declared/required/strict/missing）、`uncertainties`、
  `limitations`、`not_exercised`、`risks`、`abstentions`、`changes`。

必需字段无法产出 → 在 `contract_conformance.missing` 显式列出并把 `status` 降为 `partial`；
**绝不为了填字段编造科学内容**。

## 异常与失败处理（Failure policy）

| Condition | Handling |
|-|-|-|
| 材料不可读 / 无可读文本 | `status = unable_to_determine`，给出诚实空账本；不写"材料没有问题" |
| 材料被声明但未提供 | 逐条记进 `declared_materials.missing`，在 `content_map.declared_materials.missing` + `exceptions.limitations`（L4）+ `exceptions.uncertainties`（U4）里说明路径与影响；至少一个声明材料能解析时运行 `partial`（只描述运行性） |
| 材料清单声明了独立图像 | 建 `raster_figure_labelled` 对象（原字节 + 尺寸 + 图注）并挂到图页；数字不从像素反推 |
| 清单声明了本包无抽取器的文件（如 `*.xlsx`） | 记 `not_extracted` + `exceptions.not_exercised`，不拿文本近似冒充 |
| 只有摘要 | 层级 3 → 该行封顶 `pending_recheck`；写明覆盖限制 |
| PDF 无文本层 | 记 `requires_ocr`；宿主 OCR 按页处理并保留页边界、标明抽取质量；无 OCR 工具则记 `not_exercised` |
| 图表不可解析 | 记 `not_checked`（材料不可解析），**不是** `insufficient_evidence`（作者未报告） |
| 材料缺图 | `labelled_gap` + `open_gap`；**不替换无关图片**，也不碰 `figure_fabricated` |
| 位图无法取数 | 迁移状态 `raster_figure_labelled`；理由写明"数字无法从像素可靠读出"（规则 A09） |
| 目标版式不足 | 按能力选择最接近的目标版式并记录回退理由；无目标模板时用 `bundled_default` 并说明 |
| 字体缺失 | 预览记字体替换来源；PDF 记 `font_substitution`；**不假装字体没丢** |
| 页数超限 | 优先保留必需页并记录被裁页与理由；`single_claim_per_page` 观察项照常给出 |
| 溢出/裁切 | 记录溢出比与依据；可拆页/换版式，**不缩字号低于 `body_min_pt`** |
| 导出失败 | 保留 PPTX 与日志，记 `partial` + `not_exercised`；**不编造 PDF/PNG** |
| 数字无法解析 | 该条复算 `unverifiable` 并弃权，**绝不算 conflict** |
| 切片不在原文 | `not_found` → 该行封顶 `pending_recheck`，写明原因（规则 A05） |
| 同一主张两来源 | 并列进 alternatives，**绝不静默覆盖** |
| 输出契约自定义/未知 | 保留实质记录，映射已知字段，其余进 `contract_conformance.missing`，运行 `partial` |
| 重复运行 | 同一输入产出逐字节一致的 plan / evidence-map / PPTX / result.json（规则 A16） |

## 限制与自查（Limits and self-check）

**已在这台作者机上真实跑过**：包体审计、安装自检、行为套件、3× 资源守卫、三案（generate/edit/adapt）
端到端、同输入 A/B、确定性双跑。数字见 `VALIDATION.md` 与 `evidence/`。

**离线不能验证、已记录为 `not_exercised`（绝不编造）**：

1. **Human-readable Office 渲染保真度**：本机未安装 LibreOffice/PowerPoint。`render.py` 会尝试
   `soffice`，失败时把 `office_engine_render` 记进 `not_exercised` 并写明原因；PDF 由随包写出器
   **读取真实 PPTX** 生成（真实导出件，但不是 Office 引擎渲染）。
2. **poppler 路径**：本机无 `pdftoppm`；PDF 栅格走 macOS CoreGraphics（记录在 `attempts`）。
3. **内嵌工作簿的打开验证**：图表内嵌的最小 xlsx 只做了结构校验（zip/部件/rels/XML），
   未在 Excel/LibreOffice 里打开（同样记 `not_exercised`）。图表缓存数据与页面数值的一致性由 D09 机检。
4. **CJK 字形在 PDF 里**：随包 PDF 用预定义 CID 字体 `STSong-Light`（`UniGB-UCS2-H`）写出 CJK 文本，
   **是否落到字形取决于查看器是否提供替换字体**；该页若墨迹显著少于本机字体渲染，会**被检测**并记
   `font_substitution`。字体最忠实的预览由 AppKit 通道提供（记录字体来源与替换）。
5. **平台分数**：本 Skill 从不记录或编造平台/基准分数；`examples/ab/` 的分值是**示意**，来自作者自编
   合成案例上的真实运行。

**自查清单**：

```bash
python3 /skills/weekly-skill/scripts/precheck.py        # < 1 s，FAIL 是安装诊断，不是拒答
python3 /skills/weekly-skill/scripts/self_test.py       # 行为套件（确定性）
python3 /skills/weekly-skill/scripts/resource_guard.py  # 3x 输入的资源守卫
python3 /skills/weekly-skill/scripts/validate_package.py --root .   # 包体审计
```

包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB、无符号链接、
无 `.jsonl` / `.ndjson` / `.sha256` 资源、无 `__pycache__`。`constant drift` 是本包唯一会主动报 FAIL 的事情
（`single_source_of_constants` 要求所有阈值只出现在 `resources/deck-policy.json`）。

**探针是启发式且公开为启发式**：非常规措辞会让某条复算弃权 —— **弃权就是诚实输出**，
体现在 `numeric-audit.totals.unverifiable`、`evidence-map.pages[].page_state` 与
`compliance_checks.abstentions` 里，而不是被猜出的判断。

**没有拒答开关**：任何入口都 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值
（`validate_package.py --exit-nonzero` 只给测试 harness 用）。规则 A06 是刻意保留的。

## 创新点（全部可机检）

1. **对位证据 + 独立复检**：每条主张挂 `locator` + 原文切片，由 `evidence_check.py` 在**被引范围内**
   重验；`misplaced`/`not_found`/层级过低一律封顶 `pending_recheck`，编造的切片无法通过。
2. **对象种类感知迁移 + 真实数据绑定**：可读数数据必须来自材料表格，重建为 `c:ser` 带字面缓存的
   可编辑图表，并写内嵌 xlsx 工作簿（`c:externalData`），因此**图表在 PowerPoint 里仍可编辑、数据仍绑定**；
   位图/示意图/公式只保留字节 + 标注，**不从像素反推曲线**。
3. **推导式严重度 + 弃权是输出**：`severity = severity_matrix[finding_type][criticality]`，
   `pending_recheck`/`not_checked`/`not_applicable` 三类弃权照常列出、可解释、不被当成 verdict。
4. **确定性数值/单位复算含印刷舍入容差**：D01–D15，其中 D04/D05 的容差 = 印出数末位半格之和
   （否则 `18.0 (95% CI: 4.1 - 31.9)` 这类写法会算出**假冲突**）。
5. **模板零破坏编译**：母版/版式/主题部件逐字节不变、页面只引用版式、字体只走主题记号；
   `validate_deck.py` 比对部件哈希、几何、溢出、碰撞、页数一致性与包完整性。
6. **诚实渲染记录**：后端链 + 每次尝试的命令/退出码/页数 + `not_exercised` + **字体替换检测**
   （只用真实渲染，绝不拿退出码代替成功）。
7. **声明清单真正被读取（规则 A17）**：`material.json` 声明的材料（含**独立图像文件**与**JSON 结构化数据表**）
   被按真实后缀归入证据账本，声明的图像保字节挂页、声明的 JSON 表转真实表格单元；声明了但缺失的
   材料逐条记账并在 `result.json` 里说明。没有清单时行为与纯后缀发现**逐字节一致**（可机检的等价性）。

## 随包资源（Resources）

- `resources/deck-policy.json` — **单一常量源**（`single_source_of_constants: true`，SHA-256 记在每份记录里）：
  11 类页型 / 7 个审查面 / 21 条检查项 / 12 类缺陷 / S1–S4 矩阵 / 5 档证据层级 / 15 条数值复算 /
  17 个单位对 / 3 个模式 / 7 类对象 / 8 种迁移状态 / 17 条规则（A01–A17）/ 误判对照表 / 全部阈值。
- `resources/deck-protocol.md` — 判据协议：流程、公开阈值表、三态语义、复算与容差推导、
  模板继承规则、第二复核者流程、误判对照表、自查清单。
- `resources/slide-taxonomy.md` — 11 类页型 × 叙事角色 × 必需块 × 机器可检文本规则。
- `resources/figure-table-migration.md` — 对象种类 → 迁移方式 → 迁移状态，以及"明确不做"。
- `scripts/*.py` — 18 个纯标准库脚本（见 `README.md` 的清单与依赖说明）。
- `examples/example-case/EX01/` — 作者自编合成输入（材料/工作单/目标模板生成脚本）；
  `illustrative/*.json` — **实跑**得到的示意输出（每份都带 `_illustrative_notice`，
  **不是**正式案例结果）。
- `examples/ab/` — 同输入 A/B 报告与分值（示意）。
- `tests/` — 行为套件入口与缺口表生成器。
- `README.md` / `SUBMISSION.md` / `VALIDATION.md` / `MANIFEST.txt` / `GITHUB_URL.txt` — 使用说明、
  提交叙述、实跑证据与资源哈希。
