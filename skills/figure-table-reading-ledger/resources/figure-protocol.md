# 判据协议 — figure-table-reading-ledger v2

本协议把 `SKILL.md` 的 6 步流程展开成可复核判据。所有阈值/枚举以
`resources/reading-policy.json` 为准；本文件只解释怎么用。

## 1. 必做对象与分母

1. 读 `/input/case.json`：`organizer_supplied_scope.required_actual_image_files`
   （每项 `file` + `sha256`）与 `required_literal_source_table_ids`。
2. scope 缺失时，退回 `figure_scan` 的发现结果（`artifacts/` 下图片、material 中的表对象），
   并在 `uncertainties` 注明「scope 未声明，使用发现清单」。
3. `unprovided_objects`（scope 文字里说明未提供的图/只在文字中提到的图）→ 列进
   `result.unprovided_objects` 与 `uncertainties`，**不进分母、不构造内容**。
4. 覆盖度 = 已解析必做对象 / 必做对象总数；`answered` 要求 = 1.0。

## 2. 五类对象的读法

| object_type | 必写字段 | 不该写 |
|---|---|---|
| `photo` | summary、visible_features、caption_quote（若有） | 任何坐标/数据点/单位换算 |
| `schematic` / `diagram` | summary、visible_features、标注文字（引用原文） | 没有刻度的「数值」 |
| `micrograph` | scale_bar（像素长/标注长/换算）、可见结构 | 无比例尺时推算实际尺寸 |
| `chart` | axes(label/unit/scale_type/ticks)、series、data_points、legend、error_bars、significance | 未标注的误差线语义（写 unknown） |
| `table` | title、headers、rows（逐字）、groups、conditions、notes | 改列、四舍五入、把无单位当无量纲 |

**定性顺序**：先读图注/正文（material 段落）→ 再看 `figure_scan` 的 `image_type_guess` 与
`basis` → 再用 `render --box`/`bars` 核对。启发式与图注冲突时**以材料原文为准**并记录冲突。

## 3. 像素到数据坐标标定（`figure_scan bars`）

1. `probe.json.image_analysis[*].long_lines` 给出检测到的水平/垂直长直线像素坐标
   （`center_px` 与 `norm`）。水平线通常是 x 轴（基线）或图框；垂直线是 y 轴/图框。
2. 选**横轴（y=基线）**与**两个已知刻度**：`--calib "y_px1:v1,y_px2:v2"`。
   刻度像素可以从 `long_lines` 的短刻度或图框位置得到；刻度数值来自图中标注（宿主视觉/OCR
   或材料原文），**不许猜**。
3. 线性轴 `--scale linear`；对数轴（1/10/100 等距或 1,2,5 序列）`--scale log10`；
   对数轴标定要求两刻度值 > 0。
4. ROI `--roi x0,y0,x1,y1` 应只覆盖柱区（不含标题、图例文字）；`--baseline` 是基线 y 像素。
   工具要求柱**接触基线**（3 px 内），柱之间的背景间隙 ≥3 px 才会被分成不同柱。
5. 输出每柱：`x_start_px/x_end_px/width_px/top_px/height_px/value/quantisation_error`。
   写进 `readings.json` 的 `pixel_measurements` 与 `data_points`，值标 `approximate: true`，
   并写「±0.5 px 量化误差 = ±X 单位」。
6. 标定不可靠（找不到刻度/裁剪/曲线重叠）→ 不写数值，`kind: unverifiable`，
   在 `uncertainties` 写明「无法从像素可靠标定，原因…」。

## 4. 原表逐字保真

- `probe.json.tables[*]` 已给出：`table_id, found, source, title, parse_method, is_tabular,
  headers, rows, raw_text, raw_object`。
  - `markdown_pipe`：原文管道表；表头=首行，行=其余行（分隔行已跳过）。
  - `whitespace_table`：按制表符/≥2 空格分列。
  - `json_columns_rows`：JSON 的 `columns+rows`。
  - `json_rows_only`：有 `rows` 无 `columns`，表头需读图者从表题/原文补。
  - `verbatim_only`：未解析出规整行列，原文逐字保留，读图者手工摘录表头/行。
- 写 `readings` 时可以直接采用 probe 的 `headers/rows`（推荐），此时
  `headers_source/rows_source = probe_verbatim`；若手工转录，必须与原文逐字一致。
- `groups` / `conditions`：分组名、每组 n、mean±SD / ±SEM / 95% CI、温度/时间/单位条件。
  原文未报告 → 显式写「材料未报告」到 `notes` 或 `uncertainties`。
- 表内算术冲突（如 n 总和不一致、百分比合计≠100%）→ 记 `kind: conflict` 的 claim +
  `uncertainties`，保留原文数字不作修正。

## 5. claim 写法与锚定

```json
{"text": "HIP 组 UTS 为 74.9 ± 3.1 MPa。",
 "kind": "readable",
 "evidence": "| HIP | 74.9 ± 3.1 | 2.55 |",
 "quote": "| HIP | 74.9 ± 3.1 | 2.55 |",
 "paragraph_id": "C01-P003",
 "location": "material.json#C01-P003",
 "condition": "n = 6 per group；mean ± SD；UTS (MPa)"}
```

- `kind`：
  - `readable`：材料里直接读到（表行、图注、原文句子）；
  - `inferred`：由读数算术/比较推得，必须写 `implication`（如「(74.9-52.3)/52.3=43.2%」）；
  - `unverifiable`：材料未报告/读不出，写清查过什么；
  - `conflict`：两处材料矛盾，两处都给 `quote` 与 `location`。
- `quote` 必须是从材料**逐字复制**的短句（2–400 字符）；`assemble_result` 会重新核验，
  命中则 `anchor_status=verified`，否则 `not_found` 并写入 `uncertainties`。
- `paragraph_id` 优先用材料自带 id（如 `C01-P003`）；引文唯一命中某段时可留空让装配器回填。
- `condition` 必填：比较对象/分组/n/单位/标定点等。缺条件会在 `result_check` 报 WARN。
- 每条主要结论（每张图至少 1 条、每个表至少 1 条）都要有 claim；推导性结论单独列
  `inferred`，不要把推断写成 `readable`。

## 6. 常见误判对照

| 误判 | 正确处置 |
|---|---|
| 把照片/示意图里的形状当数据点 | `quantitative_applicable=false` + 理由 |
| 把对数轴当线性轴 | 看刻度值序列（1/10/100）或等距刻度；`--scale log10`；写标定点 |
| 把无单位标注写成「无量纲」 | 写「材料未标注单位」，不擅自补单位 |
| 把 SEM 写成 SD | 误差线语义必须来自图注/表题；未写则 `unknown` + uncertainty |
| 把原文没给的数值补出来 | `unverifiable` + 写明「材料未报告」 |
| 把只有图注的图当作缺失任务 | 列 `unprovided_objects`；不影响 `answered` |
| 把不同子图/面板的数字混用 | 每个 data_point 写 `panel_id`/`source_id`；跨面板不合并 |
| 像素值写得像精确值 | 标 `approximate`、`quantisation_error`、±0.5 px 口径 |
| 用领域标签补造表头/数值 | 逐字保留原文；缺什么写什么 |

## 7. 交付前自查（与 `result_check.py` 的 19 项对应）

1. `case_id/status/result/claims/uncertainties` 都在；`case_id` 与 case.json 一致。
2. `status ∈ {answered, partial, insufficient_evidence, input_error}`，且与覆盖度一致。
3. 每张必做图片、每个必做原表在 `result.objects` 中 `status=parsed`。
4. 每条 claim 有 7 个字段；`quote` 逐字命中；`kind` 合法；`paragraph_id`/`condition` 非空。
5. 每个必做原表有 `headers+rows` 或 `verbatim_text`；表格读数进入 `table_readings`。
6. `uncertainties` 非空且每条有 `reason_zh`；至少包含：未报告项、读图边界、未提供图缺口。
7. 无占位符（TODO/TBD/FIXME/PLACEHOLDER/待填写/待补充）。
8. `evidence_index.files` 的 sha256 与磁盘一致。
9. 图片对象若有 `data_points`，必有 `pixel_measurements` 或 `uncertainties` 说明近似口径。
10. `interpretation-notes.md` 与 `result.json` 一致。
