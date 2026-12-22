# editable-academic-deck-compiler — 安装、调用、限制与自查

## 1. 版本、依赖、路径、来源、使用条件

| 项 | 值 |
|-|-|
| 版本 | 1.1.0（`resources/deck-policy.json` 的 `version`；1.1.0 加入规则 A17：声明的材料清单被真正读取） |
| 语言 | Python 3.9+（在 macOS 15 / Python 3.12.7 上实测） |
| 依赖 | **仅标准库**：`zipfile` / `xml.etree.ElementTree` / `zlib` / `struct` / `re` / `subprocess`。不依赖 python-pptx、lxml、Pillow、reportlab、numpy。 |
| 可选宿主工具 | `soffice`/`libreoffice`（真实 Office 引擎渲染）、`pdftoppm`（poppler 栅格）、macOS CoreGraphics/AppKit（PDF 栅格与系统字体预览）。缺失时对应的能力记 `not_exercised`，不影响主流程。 |
| 提交形态 | 包根 `SKILL.md` 就是平台契约里的 `/app/submission/SKILL.md`；平台随后把同一目录挂到 `/skills/weekly-skill/`（本机也可直接用包内相对路径运行）。 |
| 路径 | 脚本 `scripts/*.py`；资源 `resources/*`；示例 `examples/example-case/EX01`、`examples/ab`；测试 `tests/*.py` |
| 来源 | 作者自建；页型分类、证据层级、严重度矩阵、单位换算系数与判定阈值均为作者公开的常量，集中在 `resources/deck-policy.json` |
| 使用条件 | 输入必须包含科研材料（正文/PDF/表格/既有演示稿）+ 目标母版 + 固定页数/听众/时长（`slide-workorder.json`）。不满足时按"异常与失败处理"表降级，**不拒答** |

**单一常量源**：`resources/deck-policy.json` 声明 `single_source_of_constants: true`。SKILL.md、
README.md、`resources/*.md` 与每个脚本里出现的阈值都必须与它一致；
`scripts/precheck.py` 逐项比对（不一致 = constant drift = FAIL 诊断）。

## 2. 一次完整调用（六步 + 两个收尾）

```bash
export PATH=/opt/homebrew/bin:$PATH           # 本机习惯，不影响逻辑
S=/skills/weekly-skill/scripts

# ① 盘点输入 + 抽取材料 + 立刻写诚实 partial result.json（checkpoint first）
python3 $S/ingest.py        --input /input --work /app/work --output /app/output

# ② 页级计划（确定性草稿；或把你的计划放进 /app/work/agent-plan.json）
python3 $S/plan.py          --work /app/work --output /app/output
#    python3 $S/plan.py --work /app/work --output /app/output --plan /app/work/agent-plan.json

# ③ 独立复检每条切片并推导证据层级
python3 $S/evidence_check.py --work /app/work --output /app/output

# ④ 对象种类感知的图表迁移（真实字节；缺图记 labelled_gap）
python3 $S/figures.py       --work /app/work --output /app/output

# ⑤ 确定性数值/单位复算（D01–D15）
python3 $S/numeric_audit.py --work /app/work

# ⑥ 由真实母版编译可编辑稿 → 渲染 → 机器校验
python3 $S/build.py         --work /app/work --output /app/output
python3 $S/render.py        --work /app/work --output /app/output --backend auto
python3 $S/validate_deck.py --work /app/work --output /app/output

# 收尾：把全部观察项合并成一份顾问记录，然后映射契约并回读
python3 $S/check.py         --work /app/work --output /app/output --stage bundle
python3 $S/result.py finalize --work /app/work --output /app/output --case /input/case.json
python3 $S/result.py readback  --work /app/work --output /app/output --case /input/case.json
```

**每次运行都请加 `python3 -B` 或 `PYTHONDONTWRITEBYTECODE=1`**：包里不允许出现 `__pycache__`
（`validate_package.py` 会把它判 FAIL）。

## 3. 输入输出解释

| 文件 | 读/写 | 内容 |
|-|-|-|
| `/input/case.json` | 读 | 案例、`output_contract`、约束；`case_id` 必须保留 |
| `/input/task.md` | 读 | 题面（唯一事实依据之一） |
| `/input/artifacts/slide-workorder.json` | 读 | `mode`/`audience`/`duration_seconds`/`slide_count`/`language`/`target_template`/`starting_deck`/`required_sections`/`allowed_omissions`/`full_source_rule`/`notes_policy` |
| `/input/material.json`（或 case 的 `materials` 清单） | 读 | 声明的材料清单：读入后按**真实后缀**把条目归入证据账本，逐条记录 `exists`/`sha256`/`ingested`/`units_added`（规则 A17） |
| `/app/work/source-index.json` | 写 | 每个输入文件：path/role/bytes/sha256/extraction_quality + workorder 解析结果 |
| `/app/work/material-index.json` | 写 | `units[]`（`SU####`：file/locator/scope/page/section/kind/tier/text[/cells]）与 `scopes`；`declared_materials`（清单逐条账本 + `missing`/`added`/`not_extracted`）；`declared_images`（声明的图像材料） |
| `/app/work/slide-plan.json` | 读写 | 页级计划 + `validation`（机器可检观察项，每条带 `{field, value, limit}`） |
| `/app/work/evidence-map.json` | 写 | 每条切片的复检状态、**由实际位置推导**的层级、`page_state` |
| `/app/work/figure-migration.json` | 写 | `objects[]`（kind / migration_state / 字节 / 哈希 / 尺寸 / 后端）+ `buildable` |
| `/app/work/numeric-audit.json` | 写 | D01–D15 每条的 `observed/recomputed/limit_key/limit/locator/context` + `totals` |
| `/app/work/build-record.json` | 写 | 模板来源、逐页版式选择理由、部件哈希、图表与内嵌工作簿、确定性标记 |
| `/app/work/change-log.json` | 写 | 逐页变更、理由、回退方法 |
| `/app/work/validation-report.json` | 写 | 继承/母版完整性/字面字体/可编辑对象/几何/溢出/碰撞/页数一致/包完整性 |
| `/app/work/render-manifest.json` | 写 | 后端链、每次尝试、导出件哈希、预览与墨迹比、字体替换检测、`not_exercised` |
| `/app/work/readback.json` | 写 | 按公开规则回读 result.json 的结果（PASS / review + problems） |
| `/app/output/presentation.pptx` | 写 | 可编辑、模板原生（母版/版式/主题逐字节来自模板） |
| `/app/output/presentation.pdf` | 写 | 真实导出件（记录后端） |
| `/app/output/previews/slide-*.png`、`contact-sheet.png` | 写 | 逐页预览与联络表（记录字形保真度与字体来源） |
| `/app/output/result.json` | 写 | 案例 `output_contract` 全部根字段 + `case_id` + 诚实状态/来源/不确定性/变更 |

## 4. 关键方法

1. **对位证据**：`locator` + 原文切片，切片由 `evidence_check.py` 在**被引范围内**重验；
   `verified` / `misplaced` / `not_found` / `unverifiable` 四态；层级由片段**实际位置**决定，
   层级 > `met_tier_max` 或状态不佳 → 封顶 `pending_recheck`。
2. **对象种类感知迁移**：`measured_data`/`tabular_data` 才允许重绘（且数值必须来自材料文本/单元格）；
   位图/示意图/公式保留字节 + 标注；缺图 `labelled_gap`；图注与对象须共享 ≥2 个有意义 token 才绑定。
3. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`；弃权三态照常列出。
4. **确定性复算**：D01–D15，容差含**印出数末位半格**；无法解析一律弃权。
5. **模板零破坏**：母版/版式/主题部件逐字节不变；页面只引用版式；字体只走主题记号（`+mj-lt` 等）。
6. **诚实渲染**：后端链 + 每条尝试 + `not_exercised` + 字体替换检测；没有真实渲染就不写 PDF/PNG。
7. **声明的材料清单真正被读取（规则 A17）**：`ingest.py` 先按后缀走查，再把清单条目按真实后缀
   增补进账本：独立图像材料保留真实字节、建 `raster_figure_labelled` 对象并挂到图页（真的写进
   `ppt/media/` 并被 PDF 导出）；JSON 结构化数据表转真实表格单元；声明了但缺失的材料逐条记
   入 `missing` 并在 `result.json` 说明。清单只做增补，没有清单时行为与以前**逐字节一致**。

## 5. 适用场景

- 组会汇报 / 开题与中期 / 答辩 / 项目评审 / 基金申请：把一篇材料做成**能讲、能核对**的一版稿。
- 三种模式：`generate`（从零建稿）、`edit`（在起始稿上按指令改内容/换受众）、
  `adapt`（把起始稿迁移到目标母版并保留源单位映射账本）。
- 模板约束严的环境（既定母版、字号层级、配色、页脚），以及必须**导出后不塌版**的交付。

## 6. 限制（与 SKILL.md 一致）

- 技术性检查（部件哈希、rels、XML 合法性、几何、页数）**不认证**演示科学质量或版式美观。
- 本机未安装 LibreOffice/PowerPoint：`office_engine_render` 记 `not_exercised`；PDF 由随包写出器读取
  真实 PPTX 生成（真实导出件，但不是 Office 引擎渲染）。
- 随包 PDF 的 CJK 用预定义 CID 字体写出，**字形是否可见取决于查看器替换**；墨迹异常会被检测并记
  `font_substitution`。字体最忠实的预览来自 AppKit 通道（记录字体来源与替换）。
- 内嵌工作簿只做结构校验，未在 Excel/LibreOffice 打开（记 `not_exercised`）。
- 探针是启发式：非常规措辞会让某条复算**弃权**（可见于 `totals.unverifiable`），不会被猜成判断。
- 结构化短引文只在**完全等于**一个真实结构化单元（表行/表头/图注/标题）且 ≥ `quote_min_chars_structured = 8`
  时才算 `verified`；不是子串模糊匹配，`misplaced`/`not_found` 语义不变。
- 清单声明的 `*.xlsx` 工作薄没有抽取器：逐条记 `not_extracted` + `not_exercised`，**不用文本近似冒充**。
- 不从位图像素反推数据点；不做"看起来像"的近似重绘。

## 7. 失败处理与恢复

见 `SKILL.md §异常与失败处理`。要点：材料不可读 → `unable_to_determine` + 诚实空账本；
材料缺失 → 相关行 `not_checked` + `partial`；缺图 → `labelled_gap`；
导出失败 → 保留 PPTX + `partial` + `not_exercised`；契约字段无法映射 → 列进
`contract_conformance.missing` 并降级为 `partial`。**任何情况都不编造。**

恢复方法：每一步只读 `/app/work` 的 JSON 与 `/app/output` 的产物，可单独重跑；
`change-log.json` 的每条 entry 都写了 `revert_method_zh`（同输入 + 同一 `slide-plan.json` 的
SHA-256 确定性重跑即可回到该版）。

## 8. 自查（一条命令一把梭）

```bash
python3 tests/run_tests.py                 # 安装自检 + 包体审计 + 行为套件 + 资源守卫
python3 scripts/precheck.py                # < 1 s；FAIL 是安装诊断，不是拒答
python3 scripts/self_test.py               # 行为套件（确定性、三态证据、D01–D15、矩阵、契约）
python3 scripts/resource_guard.py          # 3x 输入：单脚本 < 10 s、总 < 60 s、子进程 RSS < 512 MiB
python3 scripts/validate_package.py --root . --json
python3 tests/gap_matrix.py --out ../evidence  # 生成题面行缺口表（含基础臂对照）
```

## 9. 复用于其他材料

1. 换材料：把 `/input` 指向新的 case（材料文本/PDF/表格 + `slide-workorder.json` + 目标模板）。
2. 换模板：把 workorder 的 `target_template` 换掉即可；版式按**角色→版式名/版式类型→能力**打分选择，
   无匹配时记录回退理由，不会重建母版。
3. 换页型集合：`resources/deck-policy.json` 的 `slide_taxonomy` 是公开分类；自定义时同时更新
   `resources/slide-taxonomy.md` 与 `scripts/precheck.py` 的计数镜像（否则 precheck 会报 constant drift）。
4. 换预算：`thresholds` 里的 `budget_*` 与 `resource_guard_*` 是公开常量，改了就同步 README 与 SKILL.md。
