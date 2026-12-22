# 判据协议（deck-protocol）

本文是 `resources/deck-policy.json`（唯一常量源）的人类可读版本：流程、公开阈值、三态证据语义、
数值复算算法与容差推导、模板继承规则、第二复核者流程、误判对照表与自查清单。

## 0. 单一常量源

`deck-policy.json` 里有 `single_source_of_constants: true`。每个脚本读取它；`scripts/precheck.py`
把 60 个阈值、17 个结构计数、16 格严重度矩阵、5 个严重度权重、8 条判定→状态映射、15 条数值检查的
`limit_key` 与绑定、临界条目清单逐项与本文件/SKILL.md 比对；不一致就是 **constant drift**，
是 `precheck` 存在的唯一理由。`SKILL.md`、`README.md`、`slide-taxonomy.md`、
`figure-table-migration.md` 里出现的每个数字都必须能在 `deck-policy.json` 里找到同名键。

## 1. 六步流程（全部 advisory）

```bash
S=/skills/weekly-skill/scripts

# ① 盘点 + 抽取 + 立刻落盘诚实 partial 结果
python3 $S/ingest.py      --input /input --work /app/work --output /app/output
# ② 页级计划（确定性草稿，或规范化代理写的计划）
python3 $S/plan.py        --work /app/work --output /app/output
# ③ 独立复检每一条切片并推导层级
python3 $S/evidence_check.py --work /app/work --output /app/output
# ④ 对象种类感知的图表迁移（真实字节）
python3 $S/figures.py     --work /app/work --output /app/output
# ⑤ 确定性数值/单位复算
python3 $S/numeric_audit.py --work /app/work
# ⑥ 由真实母版编译可编辑稿 → 渲染 → 机器校验 → 契约映射 → 回读
python3 $S/build.py       --work /app/work --output /app/output
python3 $S/render.py      --work /app/work --output /app/output
python3 $S/validate_deck.py --work /app/work --output /app/output
python3 $S/check.py       --work /app/work --output /app/output --stage bundle
python3 $S/result.py finalize --work /app/work --output /app/output --case /input/case.json
python3 $S/result.py readback --work /app/work --output /app/output --case /input/case.json
```

顺序固定；每一步都可以单独重跑（它们只读 `/app/work` 里的 JSON 与 `/app/output` 里的产物）。

## 2. 证据锚定与三态语义（规则 A03/A04/A05/A17）

- 每条判断必须带 `locator` + `quote`，且 `quote` 是**真实文件的原文切片**。
- `quote_check()` 在**被引范围内**先查：命中 → `verified`；范围内没有、但材料里有 → `misplaced`；
  材料里也没有 → `not_found`；切片 < `quote_min_chars`(24) 或该范围没有文本 → `unverifiable`。
- **结构化单元的硬例外（规则 A17）**：表行/表头/图注/标题这类**完整结构化单元**本身就是一条记录。
  当 `quote` 空白归一化后与某个真实结构化单元**完全相等**且长度 ≥ `quote_min_chars_structured`(8) 时，
  它在被引范围内 → `verified`（并标 `structured_exact: true`）；不在被引范围但材料里有 → 仍 `misplaced`。
  不是子串模糊匹配：只认“完全等于一个真实单元”，所以 `linear,7,20,35.0` 能通过、改写过的则不能。
  这一条专门消除“紧凑数据行比 24 字短→假弃权→图/表页无已验切片”的假阴性。
- 复检前先做空白归一化（`\s+ → 单个空格`），所以跨行折行的切片仍判 `verified`。
- **层级由片段实际位置决定**：出现该切片的单位里选择最浅的层级；层级 > `met_tier_max`(2) 时
  该判断封顶 `pending_recheck`（真实但太浅）。
- `misplaced` / `not_found` → 封顶 `pending_recheck` 并写明原因；**绝不放行**。

| Tier | 类别 | 例子 |
|-|-|-|
| 1 | 全文表格/图/附录数据 | 结果表、2×2、流程表 |
| 2 | 全文正文句子 | 方法/结果/讨论句子 |
| 3 | 摘要 | abstract |
| 4 | 题录/元数据/标签 | case.json、注册库、文件名 |
| 5 | 仅有文件名或外部引用 | "见补充材料" |

同层内优先 `方法 > 结果 > 讨论 > 摘要 > 标题`。

## 3. 数值复算（D01–D15）

| ID | 检查 | 绑定条目 | 限值键 | 判定 |
|-|-|-|-|-|
| D01 | `k/n (p%)` 三数一致 | C2 | `pct_tolerance_pp` | 一致/冲突/不可判定 |
| D02 | `a + b = c` 显式算术 | C2 | `sum_abs_tolerance` | 同上 |
| D03 | 百分点 vs 百分比变化混用 | C8 | `pp_vs_pct_tolerance` | 同上（写明"百分点"时判一致） |
| D04 | "约/≈"重复值 = 按印象取整 | C2 | `round_drift_tolerance` + 末位半格 | 同上 |
| D05 | 95% CI 关于点估计对称 | C2 | `ci_symmetry_tolerance` + 三个数的末位半格 | 同上 |
| D06 | 比值 `a/b = c` | C2 | `ratio_rel_tolerance` | 同上 |
| D07 | 同一量双单位换算 | C8 | `unit_pair_rel_tolerance` | 歧义单位对（mg/dL↔mmol/L 无分析物名）→ 不可判定 |
| D08 | SI 前缀/量级 | C8 | `scale_rel_tolerance` | 同上 |
| D09 | 图表缓存数据 ↔ 页面主张数值 | C7 | `chart_claim_rel_tolerance` | 绑定不唯一 → 不可判定，**不判冲突** |
| D10 | 有效数字不得超过来源精度 | C2 | `sigfig_extra_digits` | norm_violation |
| D11 | 均值/中位数与所列数值一致 | C2 | `stat_rel_tolerance` | 必须是"关键词 + 连续枚举 + 明示值"才判 |
| D12 | 分组人数之和 = 报告 N | C2 | `n_flow_abs_tolerance`(0) | 范围内有多个候选总量 → 不可判定 |
| D13 | 相对变化 `(new-old)/old` | C2 | `ratio_rel_tolerance` | 同上 |
| D14 | 表行"部分=合计" | C8 | `sum_abs_tolerance` | **仅当表头末列是 total/sum/合计** 才判 |
| D15 | 时间/长度换算（h/min/s, km/m） | C8 | `unit_pair_rel_tolerance` | 同上 |

**容差推导（关键）**：

- 印出值的容差要包含**印刷四舍五入**：比较两个印出数字时，容差 = 两个数各自"最后一位小数的一半"之和 + 公开常数。
  D04/D05 都这么做；否则 `18.0 (95% CI: 4.1 - 31.9)` 这种写法会算出假冲突。
- D05 用每个数的末位半格作为对称性容差（`ci_symmetry_tolerance` 只是额外常数，默认 0）。
- D02/D14 的 `sum_abs_tolerance = 0.51` 对应"最多两位小数之和"的最坏舍入。

**弃权优先**：任何无法解析、无法唯一绑定、单位歧义的写法一律 `unverifiable`（`totals.unverifiable`
计数可见），**绝不算作 conflict**（规则 A07）。

## 4. 模板继承与编译（规则 A11/A12）

- 母版、版式、主题、`presProps/viewProps/tableStyles`、`docProps` 部件**逐字节原样复制**；
  只有 `ppt/presentation.xml`、它的 rels、`[Content_Types].xml` 是重建的。
- 每页只**引用**模板版式（`r:id` → `ppt/slideLayouts/...`），几何从被引版式的占位符复制，
  不复制版式的图形，也不碰母版。
- 页面 run 属性只允许**主题记号** `+mj-lt` / `+mn-lt` / `+mj-ea` / `+mn-ea` / `+mj-cs` / `+mn-cs`
  与 `a:schemeClr val="tx1"`；写字面字体名（不以 `+` 开头）会被 `validate_deck.py` 记为
  `literal_fonts_used` 并报 `template_deviation`。
- 讲稿备注写进**独立的 `ppt/notesSlides/notesSlideN.xml`**（`p:ph type="body" idx="1"`），
  与 slide 部件分离；`validate_deck.py` 要求"每页一个不同的 notes 部件且含文本"。
- 可读数数据 → 真实 `ppt/charts/chartN.xml`（字面 `strCache`/`numCache`）+ 内嵌
  `ppt/embeddings/Microsoft_Excel_WorksheetN.xlsx`（`c:externalData` 指向它）。
- 文本长度/层级/溢出全部按公开阈值估算（`latin_char_width_factor` 0.52 / `cjk_char_width_factor` 1.04 /
  `line_height_factor` 1.25），**溢出比只记录，不靠缩小字号掩盖**（不得低于 `body_min_pt` 14）。

## 5. 渲染与诚实性（规则 A14）

后端链：`office 引擎（LibreOffice/soffice）→ PDF → 栅格` → `随包 PDF 写出器读取真实 PPTX → PDF →
栅格（poppler / macOS CoreGraphics）` → `macOS AppKit 系统字体渲染` → `内部几何预览（box_glyph）`。
每次尝试都写进 `render-manifest.json.attempts`（命令、退出码、页数、stderr 尾巴）。
**没有真实渲染就记 `not_exercised` 并写原因；不编造 PDF/PNG，也不以退出码代替渲染成功。**
字体替换是**被检测**的：当 PDF 栅格化的墨迹显著少于本机字体渲染（比值 < 0.2）时，
该页记 `font_substitution` 观察项（带 `{field, value, limit}` 依据）。

## 6. 分级（两个问题，绝不混）

**A. 本次复核有多完备**：`coverage = 可判定条目 /（可判定 + 待复核 + 未检查）`；
`not_applicable` 离开分母；某审查面 coverage < `dimension_coverage_floor`(0.50) → 该面标
`insufficient_evidence`；总体 < `overall_coverage_min`(0.50) → `verdict = insufficient_evidence`。
`verdict_for_the_review` 只有 `clean` / `review` 两种，`review` 是复查提示，**绝不是拒答**。

**B. 演示稿本身的判定**：

| 条件 | verdict |
|-|-|
| coverage < 0.50 | `insufficient_evidence` |
| 存在 S1 | `unsound` |
| 存在 S2 | `major_revision` |
| 只有 S3/S4 | `minor_revision` |
| 无 finding | `no_findings` |

`finding_index = Σ severity_weight`（S1=8, S2=4, S3=2, S4=1），公开给出。
**"审出多少条"不是质量指标**：判定只由推导出的严重度与覆盖度决定。

## 7. 第二复核者流程

1. 取 `slide-plan.json` 与 `evidence-map.json`，按 `references[].locator` 自己去材料里找切片；
   复检状态与记录不同即记分歧（`pending_recheck`，不放行也不拒答）。
2. 取 `numeric-audit.json` 的每条 `observed/recomputed/limit_key/limit`，自己重算一遍；
   任何一条重算不出 → 该条降级 `unverifiable`。
3. 取 `validation-report.json` 的 `part_hashes.changed`，自己比对模板与产物部件哈希。
4. 取 `render-manifest.json`，确认后端与 `not_exercised` 与事实一致（不把失败写成成功）。
5. 结论写回 `compliance_checks.rows` 的 `alternatives` 或复核队列，**绝不静默覆盖**。

## 8. 误判对照表（`misjudgement_table`）

| 误判 | 防住它的规则 |
|-|-|
| 把"材料缺图"判成 `figure_fabricated` | 缺图 → `labelled_gap` + `not_checked` |
| 把"workorder 允许的省略"判成 `structure_deviation` | 省略 → `reasoned_omit` + `not_applicable` |
| 把切片的行内换行当成 `not_found` | 复检前空白归一化 |
| 把图表缓存差一点当成冲突 | D09 只判 `chart_claim_rel_tolerance` 之外且绑定唯一 |
| 同一数字两处冲突 → 静默取一个 | 两源并列进 `alternatives` |
| 把"没报告"判成"做错了" | `insufficient_evidence` 与 `error` 分离 |

## 9. 声明的材料清单（规则 A17）

1. `ingest.py` 先按后缀走查输入树（与以前一致），再读声明的清单（`material.json` / case 的 `materials`）。
2. 清单条目**按真实后缀**分类（角色只在后缀没有抽取器时回退）——不拿标签冒充内容。
3. 走查已找到的条目标 `ingested: extension_walk`（不重复抽取）；走查漏掉的条目按种类增补：
   - 文本/CSV/TSV/JSON 数据表/PDF/DOCX → 真实单元 + locator（JSON 数据表转真实表格单元，tier 1）；
   - 独立图像 → `declared_images` → `figures.py` 建 `raster_figure_labelled` 对象（原字节 + 尺寸 + 图注）
     并挂到图页；
   - 无抽取器的种类（如 `*.xlsx`）→ `not_extracted` + `not_exercised`。
4. 声明了但找不到的条目录入 `declared_materials.missing`；至少一个声明材料能解析时运行 `status = partial`，
   并在 `content_map.declared_materials`、`exceptions.limitations`（L4）、`exceptions.uncertainties`（U4）里说明。
5. **等价性**：没有清单（或清单条目都已被走查找到、无缺失）时，产物与只靠后缀发现**逐字节一致**。

## 10. 自查清单

- [ ] `python3 scripts/precheck.py` → PASS（< `precheck_time_budget_ms` 1000 ms）。
- [ ] `python3 scripts/self_test.py` → 全部分组通过。
- [ ] `python3 scripts/resource_guard.py` → PASS（3× 输入、单脚本 < 10 s、总 < 60 s、子进程 RSS < 512 MiB）。
- [ ] `python3 scripts/validate_package.py --root .` → PASS（≤50 文件、≤500 KB/文件、≤2 MB、无二进制/无符号链接）。
- [ ] `result.json` 的每个契约字段都在；缺的写进 `exceptions.contract_conformance.missing` 并把 `status` 降为 `partial`。
- [ ] `render-manifest.json.not_exercised` 与 SKILL.md 的限制一节一致（不夸大、不隐藏）。
