# figure-table-reading-ledger — 使用说明（README）

**Skill 名称**：`figure-table-reading-ledger` ／ 版本 2.0.0
**赛题**：阅读 02｜科研图表解析（challenge-f35e4ca5）
**入口**：`SKILL.md`（YAML frontmatter `name` + `description`）

把「一张给定原图 + 全部字面原表」读成一份**契约形态、证据可复核**的 `result.json`：
每个必做对象逐项解析，每条主要结论带 `kind / evidence / source_id / location /
paragraph_id / quote / condition`，未报告/未提供/读不出的内容写进 `uncertainties` 与
`gaps`，**不编造数值**。纯 Python 3.9+ 标准库，无需安装第三方包。

---

## 1. 安装 / 布局

把本目录放到 Skill 位置（评测器挂载到 `/skills/weekly-skill/`）：

```
SKILL.md                     Skill 本体（流程、规则、异常处理、限制、自查）
resources/reading-policy.json  单一常量源（状态/claim 字段/对象类型/像素口径/限制）
resources/figure-protocol.md   逐步判据协议与常见误判对照
scripts/figure_scan.py         探针 + PNG 解码 + ASCII 渲染 + 像素标定 + 材料索引 + 引文定位
scripts/assemble_result.py     readings + probe → 契约 result.json + interpretation-notes.md
scripts/result_check.py        19 项回读审计（advisory）
scripts/self_test.py           80 项确定性端到端自检
scripts/precheck.py            快速安装诊断
tests/validate_package.py      包体卫生与 MANIFEST 生成/校验
tests/run_tests.py             一键运行全部测试
tests/ab_demo.py               契约合规 A/B 机制演示（synthetic，非模型基准）
examples/                      作者自编合成示例 + make_example.py
MANIFEST.txt                   每个随包文件的 SHA-256 / 字节数
```

依赖：Python 3.9+ 标准库（`json, zlib, struct, hashlib, pathlib, re, math, argparse`）。
无网络、无第三方包、无绝对个人路径。

## 2. 输入要求

- `/input/case.json`：含 `case_id`、`output_contract`，通常还有 `organizer_supplied_scope`
  （`required_actual_image_files[{file,sha256}]`、`required_literal_source_table_ids[]`、
  `unprovided_objects`）。
- `/input/material.json`（或任意 JSON/MD/TXT/CSV）：段落与字面表格。支持任意嵌套：
  `paragraphs[{paragraph_id,text}]`、`tables{<id>:{columns,rows}}`、
  `{<id>: "markdown table"}`、`{<id>: [[...]]}`、markdown 管道表、空白分列表。
- `/input/artifacts/*`：图片。PNG（非隔行，位深 1/2/4/8/16，颜色类型 0/2/3/4/6）由标准库
  解码；SVG 读文本；其它格式只登记 sha256/字节并标 `unsupported_stdlib`。
- `/input/task.md`：任务说明（只读参考）。

## 3. 一次完整调用（从上传图表到拿到结构化数据）

```bash
# 1) 探针：登记材料、核对 scope、逐字抽取原表、分析图片结构
python3 /skills/weekly-skill/scripts/figure_scan.py probe --input /input --out /app/work
cat /app/work/scan.txt

# 2) 先落盘诚实基线 + 生成 readings 模板（必做对象未解析 -> partial）
python3 /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --input-dir /input --work /app/work \
  --result /app/output/result.json --skeleton

# 3) 读图辅助（按需）
python3 /skills/weekly-skill/scripts/figure_scan.py render \
  --image /input/artifacts/<fig>.png --box 0,0,1,1 --cols 72 --mode ink
python3 /skills/weekly-skill/scripts/figure_scan.py bars \
  --image /input/artifacts/<fig>.png --roi 60,40,360,250 --baseline 250 \
  --calib "250:0,50:100" --scale linear
python3 /skills/weekly-skill/scripts/figure_scan.py quote --input /input --text "<逐字引文>"

# 4) 写 /app/work/readings.json（字段见 SKILL.md），装配
python3 /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --input-dir /input --work /app/work \
  --result /app/output/result.json

# 5) 回读审计
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --case /input/case.json \
  --input-dir /input --work /app/work --report /app/work/readback.json
```

产物：
- `/app/output/result.json` — 契约字段 `case_id, status, result, claims, uncertainties`
  （+ `evidence, changes, contract_conformance, notes`）。
- `/app/output/interpretation-notes.md` — 人可读的解读记录（对象、claims、uncertainties、缺口）。

## 4. 字段定义与误差口径

- `status ∈ {answered, partial, insufficient_evidence, input_error}`：按 policy 顺序判定；
  `answered` 要求 scope 内全部必做对象已解析；未提供像素的图注缺口**不**降低 status。
- `claims[*]`：`kind ∈ {readable, inferred, unverifiable, conflict}`；
  `quote` 必须逐字命中材料（否则 `anchor_status=not_found`）；
  `condition` 写比较对象/分组/n/单位/标定点；`inferred` 必须写 `implication`。
- `result.objects[*]`：图片 `object_type/summary/quantitative_applicable/not_applicable_reason/
  axes/series/data_points/legend/error_bars/significance/scale_bar/visible_features/
  pixel_measurements/claims/uncertainties`；原表 `title/headers/rows/groups/conditions/
  parse_method/verbatim_text/claims/uncertainties`。
- **像素误差口径**：`figure_scan bars` 给出 `quantisation_error`（±0.5 px 换算到数据单位）；
  像素读数必须标 `approximate: true` 与所用标定点；不写「精确值」。
- **原表口径**：表头/数值/± 号/单位逐字保留；无单位标注 ≠ 无量纲；冲突保留原文两处。

## 5. 适用场景与限制

**适用**：固定材料下的科研图表/原表解析、读数可定位与可复核、照片/示意图的「不适用」
申报、表格逐字提取与分组/条件说明、缺口与不确定性诚实列出。

**限制（诚实声明）**：
- 不做 OCR：栅格图内的文字/刻度数字需宿主视觉/OCR 或从材料原文/图注引用；`figure_scan`
  提供结构（长直线/颜色区域/柱高/ASCII），不替读图者判断语义。
- `bars` 适用于背景清晰、柱接触基线、ROI 不含标题文字的柱状图；不满足时以 `render` 目视
  确认为准并写进 `uncertainties`。
- `image_type_guess` 是启发式（probe 同时给 basis），最终 `object_type` 必须结合图注确认。
- JPEG/GIF/BMP/TIFF/PDF 不做像素解码，只登记 sha256；不假装读过。
- 不联网补写、不构造未提供像素的图、不修改原表。

## 6. 失败处理与恢复

- 脚本全部 **advisory、恒 exit 0**；没有拒答闸门。`input_error`/`insufficient_evidence`/
  `partial` 都是**被计分的诚实输出**，不是报错退出。
- 常见修复：`status=partial` → 看 `result.gaps.required_object_gaps` 与 `uncertainties` 的
  `required_*_unparsed` 条目，补 `readings.json` 后重跑 `assemble_result`。
- `result_check` 报 `A11` WARN → 某条 claim 的 `quote` 未逐字命中，用 `figure_scan quote`
  找原文短句改正；`A12` WARN → 补 `paragraph_id` / `condition`。
- `result_check` 报 `A13` WARN → 原表缺表头/行，补 readings 的 `headers/rows` 或
  `verbatim_text`。

## 7. 复用（用于新图表 / 新题集）

- 新案例只需提供 `/input/case.json` + 材料，复用同一 `figure_scan probe` 与
  `assemble_result`；原表支持 5 种存储形态（见 `resources/figure-protocol.md §4`）。
- 阈值/枚举集中在 `resources/reading-policy.json`，改一处即可；`precheck.py` 检查一致性。
- `examples/make_example.py` 可生成合成 PNG + 表格 fixture，作为新任务卡/测试集的起点。

## 8. 自查

```bash
python3 scripts/precheck.py         # 安装诊断
python3 scripts/self_test.py        # 80 项行为自检
python3 tests/run_tests.py          # self_test + precheck + validate_package
python3 tests/validate_package.py --write-manifest   # 重新生成 MANIFEST（改动后）
```

### 版本与证据复核

换材料后重新生成读数，不能只改案例号。探针按输入文件和内容摘要判断是否需要重建。旧 `answered` 在同一来源漏交读数时受保护；若材料已变，旧稿备份到工作目录而不沿用其完成判定。`source_id` 和 `paragraph_id` 同时约束引文，材料里仅出现表号不能代替原表。`partial` 时先处理 `uncertainties`，再用 `result_check.py` 回读。
