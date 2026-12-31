---
name: figure-table-reading-ledger
description: >-
  Read one supplied scientific figure image (photo, schematic, micrograph or chart;
  PNG decoded with stdlib, ASCII rendered for text-only readers, pixel-to-data
  calibration incl. log axes) plus every supplied literal table into a contracted
  evidence-anchored result.json: per-object readings, verbatim table headers/rows,
  claims each carrying kind/evidence/source_id/location/paragraph_id/quote/condition
  verified against the material, a graded status (answered|partial|
  insufficient_evidence|input_error), and explicit uncertainties/gaps that are never
  fabricated. Use for 科研图表解析、图表解读、读图、坐标轴与单位识别、刻度与量程、
  线性/对数轴判别、柱状图/散点图/折线图/箱线图读数、曲线数据提取、光谱峰位、误差线
  (SD/SEM/CI)语义、显著性标记、比例尺换算、子图与图注对应、多子图综合理解、原表提取
  与逐字保留、表头/分组/条件、双单位换算、图注缺口、像素到数据坐标标定、
  scientific figure interpretation, chart reading, table extraction, evidence-anchored
  claims with paragraph_id and verbatim quote, honest uncertainty, whenever a case
  supplies figures and/or tables whose readings must be locatable and verifiable.
---

# 科研图表解析：图表 + 原表 → 可复核的结构化结果（figure-table-reading-ledger）

**一句话**：把「一张原图 + 全部字面原表」变成一份**带证据定位的 `result.json`**：
先机器登记真实材料（文件/sha256/原表逐字抽取/图像结构分析），读图者只写真正读到的东西，
最后由一个确定性装配器映射到题目 `output_contract`（`case_id / status / result / claims /
uncertainties`），每条主要结论都附 `paragraph_id` + 原文短引文 `quote` + 条件 `condition`，
未报告/未提供/读不出的内容写进 `uncertainties` 与 `gaps`，**绝不编造**。

## Check what a bar reading means

Compare `baseline_px` (supplied) with `bar_base_px` (after skipping up to eight nearly full-ROI axis rows). Inspect the original image if bars cover ≥95% of the ROI, the axis is broken, the background is not dominant or a frame is thicker. Use the supplied tick coordinates for calibration, not the thickness of the axis. For log axes report `half_pixel_interval` rather than assuming symmetric data errors. This interval covers pixel quantisation only, not tick choice, compression, occlusion or calibration uncertainty.

## 用途与适用条件

**适用**：任务给出固定科研材料（图片：照片/示意图/显微图/坐标图；`material.json` 内的字面
表格与段落），要求提取坐标轴类型与单位、刻度、图例、数据点/趋势、误差线、显著性、比例尺、
表头/分组/条件/数值，并给出可定位、可复核、区分「直接可读 / 合理推断 / 无法确定」的结果。

**不适用（明确不做）**：文献检索/综述、全文翻译润色、代写论文结论、判定科学结论真假、
重建未提供像素的图、用领域标签或物理直觉补造数据、修改原表或交换列。

**依据优先级**：`/input/case.json`、`/input/task.md` 及 `/input` 内实际文件是**唯一事实依据**。
文件名、领域标签、图注标题、`figure_scan` 的启发式猜测都只是提示，不能代替读真实文件。

## 调用方式（固定 6 步；全部脚本仅用 Python 3.9+ 标准库，恒 exit 0，cwd 无关）

Skill 挂载在 `/skills/weekly-skill/`；工作区 `/app/work`；最终产物 `/app/output/`。

```bash
# 0) 先落盘一个诚实基线（此时必做对象尚未解析 -> status=partial，并生成 readings 模板）
python3 /skills/weekly-skill/scripts/figure_scan.py probe --input /input --out /app/work
python3 /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --input-dir /input --work /app/work \
  --result /app/output/result.json --skeleton

# 1) 阅读 /app/work/scan.txt（人/机可读摘要）与 /app/work/probe.json（完整索引）
# 2) 需要放大/确认图片时（文字型模型也能读）：
python3 /skills/weekly-skill/scripts/figure_scan.py render \
  --image /input/artifacts/<fig>.png --box 0,0,1,1 --cols 72 --mode ink
#    若图是带坐标轴的定量图，先取 probe 里的长线像素（轴），再按刻度标定读柱/点：
python3 /skills/weekly-skill/scripts/figure_scan.py bars \
  --image /input/artifacts/<fig>.png --roi 60,40,360,250 --baseline 250 \
  --calib "250:0,50:100" --scale linear        # 对数轴用 --scale log10

# 3) 写 /app/work/readings.json（格式见下；只写真实读到的内容）
# 4) 装配契约结果 + 解读记录
python3 /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --input-dir /input --work /app/work \
  --result /app/output/result.json
# 5) 回读审计（PASS / WARN 定位要补的字段或未验证锚点；不是拒答）
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --case /input/case.json \
  --input-dir /input --work /app/work --report /app/work/readback.json
# 6) 按 WARN 补 readings 后重复 4) 5)，直到没有可补项，再检查 uncertainties/gaps
```

**预算**：每案例 64 次模型请求 / 900 秒 / 16384 tokens。优先级：**先落盘 → 清点必做对象 →
逐表逐图解析 → 锚定证据 → 自查**。任何时候都不要让某一步失败阻断交付：脚本只做诊断，不拒答。

## 输入与输出

| 项 | 位置 / 字段 |
|---|---|
| Case 与任务 | `/input/case.json`（含 `output_contract`、`organizer_supplied_scope`）、`/input/task.md` |
| 材料 | `/input/material.json`（或其它 JSON/MD/TXT：段落 + 字面表格）、`/input/artifacts/*`（图片） |
| 工作产物 | `/app/work/probe.json`、`scan.txt`、`readings.json`、`readings.template.json`、`readback.json` |
| 最终产物 | `/app/output/result.json`（保留契约每个字段）+ `/app/output/interpretation-notes.md` |
| 输出顶层字段 | `case_id`, `status`, `result`, `claims`, `uncertainties`（另含 `evidence`, `changes`, `contract_conformance`, `notes`） |
| `result` 关键键 | `case_overview`, `required_objects`, `objects`, `image_readings`, `table_readings`, `unprovided_objects`, `scope_check`, `gaps`, `method`, `evidence_index` |
| `claims[*]` | `claim_id, text, kind, evidence, source_id, location, paragraph_id, quote, condition, anchor_status, quote_verified` |
| `uncertainties[*]` | `{item, kind, reason_zh}`（可带 `excerpt`/`source`） |

## 必做对象与状态（按 `resources/reading-policy.json`）

- **必做对象** = `organizer_supplied_scope.required_actual_image_files` 列出的每张图片
  + `required_literal_source_table_ids` 列出的每个字面原表 id。scope 缺失时才退回到
  probe 发现的图片/表。
- **未提供的图**（只在文字/图注中提到、没有像素）→ 列进 `unprovided_objects` 与
  `uncertainties`，**不构造其点/轴/误差线**，也**不计入**必做对象分母。
- `status` 取值（严格按顺序）：
  1. `input_error`：`case.json` 缺失/不可解析，或契约无法映射；
  2. `insufficient_evidence`：输入目录没有任何材料，或全部必做对象在磁盘上都不存在；
  3. `partial`：任一必做对象（scope 内图片或原表 id）尚未解析；
  4. `answered`：全部必做对象都已解析（未提供的图注缺口不影响 `answered`）。
- 每个图片对象必须给出 `object_type`（`photo|schematic|chart|micrograph|diagram|other`）+
  `summary`（或 `quantitative_applicable=false` + `not_applicable_reason`）；每个原表必须有
  逐字 `headers`+`rows`（或 `verbatim_text`）。

## 读图规则（读得准 / 提得全 / 讲得清）

1. **先看图注与文字再定性**：`object_type` 必须结合材料图注/正文确认，不能只看
   `figure_scan` 的 `image_type_guess`（那是启发式，probe 里同时给了 basis）。
2. **照片 / 剖视示意 / 装置图**：没有坐标轴、刻度、比例尺时 `quantitative_applicable=false`，
   写明 `not_applicable_reason`（如「照片无坐标轴与比例尺」），只记录 `visible_features`
   与可引用的图注，**不申报任何数据点/数值**。
3. **坐标图（chart）**：必须写 `axes`（axis、label、unit、scale_type、ticks/刻度像素、
   量程）、`series`、`data_points`、`legend`、`error_bars`、`significance`（若无则 null 并
   在 uncertainties 说明「图中未给出」）。`scale_type` 用 `linear|log10|log2|ln|categorical|dual|unknown`；
   **不能把对数轴当线性轴**——若轴刻度像素等距但标注是 1/10/100，就是 log10；用
   `bars --scale log10` 标定并在 uncertainties 写标定点。
4. **像素读数**：写进 `pixel_measurements`（工具、roi、baseline、标定点、±0.5 px 量化误差），
   `data_points` 的值标 `approximate: true` 与 `quantisation_error`。像素读数永远写「近似」。
5. **显微图**：有比例尺则写 `scale_bar`（像素长度、标注长度、换算 µm/px、实测值带误差）；
   没有比例尺写「材料未给出比例尺」，不推算实际尺寸。
6. **原表**：`probe.json` 已把 `material.json` 里的字面表格（markdown 管道表 / 空白分列表 /
   JSON columns+rows）原样抽出。**数字、± 号、单位、表头逐字保留**，不四舍五入、不改列、
   不把「无单位标注」写成无量纲；`groups`/`conditions`（分组、n、mean±SD/±SEM、温度等）
   和 `notes` 必须写；来源冲突写进 `uncertainties` 并保持原文两处都记录。
7. **未提供/未报告**：`unverifiable` 必须写清查过什么；`uncertainties` 写「材料未报告 X」。
   不联网补写，不用领域标签补造。

## `readings.json`（Agent 声明的读数；最小可用形态）

```json
{
  "case_id": "C01",
  "objects": {
    "artifacts/C01-fig1.png": {
      "object_type": "photo",
      "summary": "机械手照片/剖视示意；无坐标轴与比例尺，不申报数据点。",
      "quantitative_applicable": false,
      "not_applicable_reason": "照片/示意图没有坐标轴、刻度或比例尺。",
      "visible_features": ["机械手照片", "剖视示意"],
      "caption_quote": "<从 material 逐字复制的图注短句>",
      "caption_paragraph_id": "C01-P001",
      "claims": [{"text": "…", "kind": "readable", "evidence": "<短句>",
                  "quote": "<逐字引文>", "paragraph_id": "C01-P001",
                  "condition": "所给图片；无坐标轴"}]
    },
    "C01-P003": {
      "object_type": "table",
      "title": "<原文表题逐字>",
      "headers": ["…"], "rows": [["…"]],
      "groups": ["…"], "conditions": ["…"],
      "notes": ["单位与逐字保留说明"],
      "claims": [{"text": "…", "kind": "readable",
                  "evidence": "<表行原文>", "quote": "<逐字表行/表题>",
                  "paragraph_id": "C01-P003", "condition": "分组/n/单位"}],
      "uncertainties": ["…"]
    }
  },
  "claims": [],
  "uncertainties": [{"item": "…", "kind": "note", "reason_zh": "…"}],
  "changes": ["初始读数"]
}
```

说明：
- `objects` 的键用 scope 里的**原始对象 id**（图片文件相对路径或原表 id）；也可用
  `object_id`/`file`/`table_id` 字段匹配。
- 原表的 `headers`/`rows` 可以省略，装配器会自动采用 `probe.json` 的**逐字抽取**；但
  `title/groups/conditions/notes` 与至少一条 `claim` 仍需读图者给出。
- 没有写 `quote` 的 claim 会在 `result_check` 报 WARN；引文未逐字命中的 claim 会被标
  `anchor_status=not_found` 并写进 `uncertainties`。用 `figure_scan.py quote --text "<引文>"`
  可查该引文命中的 `paragraph_id`。
- `assemble_result` 会为已解析但没写 claim 的对象自动生成一条**逐字可验证**的 readable
  claim（`auto_generated: true`）；这不能替代读图者自己的关键结论。

## `figure_scan.py` 能做什么（纯标准库，无 NumPy/PIL）

| 子命令 | 作用 |
|---|---|
| `probe` | 索引 `/input`：所有文件（字节/sha256/kind/PNG 尺寸）、scope 必做对象与 sha256 核对、`material.json` 任意嵌套中的段落 id 与字面表格（markdown 管道表/空白分列表/JSON columns+rows/rows-only/CSV）、未提供对象、每张图的像素分析（类型启发式、长直线（轴/框/比例尺）、主色与包围盒、ASCII ink 预览）；写 `probe.json` + `scan.txt` |
| `render` | 把图片或归一化裁剪框渲染为 ASCII（`--box x0,y0,x1,y1 --cols 72 --mode ink|lum`），供文字型读图者查看结构/标签布局 |
| `bars` | **像素到数据坐标标定**：给定 ROI、基线像素、两个刻度 `yp:value` 与 `--scale linear|log10|log2`，检测柱/柱段并返回每个柱的 `top_px/x span/height_px/value/quantisation_error(±0.5 px)` |
| `quote` | 在已索引材料中逐字查找引文，返回命中的 `paragraph_id/source_id/offset` |

**栅格支持边界**：PNG（非隔行，位深 1/2/4/8/16，颜色类型 0/2/3/4/6）由标准库解码；SVG 读文本
与 `<text>`；JPEG/GIF/BMP/TIFF/PDF 只登记字节与 sha256 并标 `raster_decode: unsupported_stdlib`
——**不假装读过像素**，在 `uncertainties` 写明该边界；若宿主有 OCR/视觉工具，其结果须标注来源
与质量。`image_type_guess` 是启发式（basis 一并给出），不是结论。

## 异常与失败处理（Failure policy）

| 情况 | 处置 |
|---|---|
| `case.json` 缺失/不可解析 | `status=input_error`，仍写出契约形态的诚实空结果 |
| 材料目录为空 / 必做对象磁盘上都不存在 | `status=insufficient_evidence`，不推断内容 |
| 图片文件被 scope 声明但缺失 | 该对象 `status=missing`，`partial`，写 uncertainty；不构造 |
| 图片 sha256 与 scope 不一致 | 以实际文件为准，记 `sha256_match=false` + uncertainty（不静默覆盖） |
| 栅格格式标准库不能解码（JPEG/TIFF/隔行 PNG） | 标 `raster_decode: unsupported_stdlib`；只登记 sha256，不编像素读数 |
| 无坐标轴/照片/示意图 | `quantitative_applicable=false` + 理由；不写数据点 |
| 缺少图例/误差线/显著性/单位/比例尺 | 对应字段 null，在 claims/uncertainties 写「图中未给出 / 材料未报告」；不把「无单位标注」当无量纲 |
| 曲线重叠/过曝/低分辨率导致读数不确定 | 给近似值 + `quantisation_error`/`approximate` + uncertainty |
| 原表非规整行列 | `verbatim_text` 逐字保留，由读图者按原文摘录；`parse_method=verbatim_only` |
| 只有图注、未给像素的图 | 列入 `unprovided_objects`/`gaps`，**不构造** |
| 任一必需对象未解析 | `status=partial`；`gaps.required_object_gaps` 列出 |
| 重复运行 | 同一输入产出**逐字节一致**的 `result.json`；若已有 `answered` 结果，低状态重跑不会覆盖它（写入 `result.candidate.json`） |

## 限制与自查（Limits and self-check）

- 本 Skill 不做 OCR：栅格图上的**文字/刻度数字**要么由宿主视觉/OCR 工具读出（标明来源），
  要么只能从材料原文/图注引用；`figure_scan` 提供结构（线/色块/柱高/ASCII），不替代读数判断。
- 像素读数只对「背景清晰、柱/线颜色可分辨」的图可靠（`bars` 要求柱接触基线、ROI 不含标题
  文字）；不满足时以 `render` 目视确认为准并在 `uncertainties` 说明局限。
- 脚本是顾问层：任何入口 **exit 0**，不设拒答闸门；诊断 FAIL/WARN 只用来补字段，不是拒答。
- 自查清单（交付前逐项确认）：
  1. `result.json` 有 `case_id`、`status`、`result`、`claims`、`uncertainties`；`case_id` 原样一致。
  2. 每个必做图片/原表在 `result.objects` 中 `status=parsed`（否则 `status` 是 `partial`）。
  3. 每条 claim 有 `kind/evidence/source_id/location/paragraph_id/quote/condition`，quote 逐字命中。
  4. 原表表头/数值逐字保留；分组/条件写清或写明材料未报告。
  5. 照片/示意图写了 `quantitative_applicable=false` 与理由，没有任何臆造数值。
  6. 未提供图列在 `unprovided_objects`/`uncertainties`，未被构造。
  7. `result_check.py` 无 FAIL、无未处理 WARN。
  8. `interpretation-notes.md` 已生成，内容与 `result.json` 一致。

## 公开常量（唯一来源：`resources/reading-policy.json`）

- `statuses.allowed`：`answered | partial | insufficient_evidence | input_error`
- `claim_kinds.allowed`：`readable | inferred | unverifiable | conflict`
- `claim_required_fields`：`kind, evidence, source_id, location, paragraph_id, quote, condition`
- `object_types`：`photo | schematic | chart | micrograph | diagram | table | text | other | unknown`
- `raster_reading.pixel_quantisation_px = 0.5`（像素量化误差 ±0.5 px）
- `placeholder_tokens_forbidden`：`TODO/TBD/FIXME/PLACEHOLDER/待填写/待补充`
- 包体限制：≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2 MB、无符号链接/二进制/`.jsonl`/`.ndjson`/`.sha256`
- 预算：64 模型请求 / 900 秒 / 16384 tokens per case

## 创新点（相对基础 Agent 与通用读图工具）

1. **纯标准库栅格读图 + 像素到数据坐标标定**：`figure_scan` 解码 PNG、检测长直线（轴/框/
   比例尺）与主色区域、`bars` 用两刻度做线性/对数标定并给 ±0.5 px 误差——**文字型 Agent
   不需要视觉模型也能对真实 PNG 给出可复算的近似读数**；宽泛工具只给像素坐标或直接猜数字。
2. **逐字保真的原表抽取**：对任意嵌套 `material.json` 递归找 id，解析 markdown 管道表 /
   空白分列表 / JSON columns+rows / rows-only / CSV，保留原始对象与逐字文本，数值不改写。
3. **claim 锚点自动核验**：每条结论的 `quote` 必须在材料里逐字命中才标 `verified`，否则
   `not_found` + uncertainty；`paragraph_id` 可只凭引文唯一定位自动回填（`figure_scan quote`）。
4. **必做对象覆盖与状态机**：按 `organizer_supplied_scope` 逐项核对图片 sha256 与原表 id，
   `answered/partial` 由真实覆盖度推导；未提供像素的图列为缺口而非任务缺项。
5. **照片/示意图的「不适用」是被计分的输出**：`quantitative_applicable=false` + 理由，
   拒绝把没有坐标轴的图编成数据。

## Resources

- `resources/reading-policy.json` — 单一常量源：状态规则、claim 字段、对象类型语义、
  必做对象规则、像素读数口径、占位符禁用表、包体限制。
- `resources/figure-protocol.md` — 逐步判据协议：五类对象读法、原表逐字保真、claim 写法、
  像素标定步骤、常见误判对照、交付自查。
- `scripts/figure_scan.py` — 探针 + PNG 解码 + ASCII 渲染 + 像素标定 + 材料/表格索引 + 引文定位。
- `scripts/assemble_result.py` — readings + probe → 契约形态 `result.json` + `interpretation-notes.md`。
- `scripts/result_check.py` — 19 项回读审计（契约字段/覆盖/claim 锚点/引文逐字/表读取/不确定性/占位符/sha256）。
- `scripts/self_test.py` — 80 项确定性端到端自检（含真实 PNG 编码/解码/柱标定/对数标定/状态机/篡改检测/不覆写保护）。
- `scripts/precheck.py` — 快速安装诊断。
- `tests/validate_package.py` — 包体卫生与 MANIFEST 生成/校验；`tests/run_tests.py` — 一键运行全部测试。
- `examples/` — 作者自编合成示例（`make_example.py` 生成 PNG 并跑全流程），**不是**组织方案例或答案。
- `README.md` / `SUBMISSION.md` / `VALIDATION.md` — 使用说明、提交叙述、实测验证数字。
