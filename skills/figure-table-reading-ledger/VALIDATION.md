# VALIDATION — 实测数字与复现命令

本文件只记录**实际跑过**的结果。每项都可在包根目录重跑。所有数字来自运行输出
（2026-12-25 本地 macOS / Python 3.9+ 标准库）。

## 1. 包体与环境

| 项 | 结果 |
|---|---|
| 文件数 | 24（≤50） |
| 总字节 | 约 0.26 MB（≤2,000,000） |
| 最大单文件 | `scripts/figure_scan.py` ≈ 57 KB（≤500,000） |
| 资源类型 | 全部 UTF-8 文本（.md/.json/.py/.txt），无二进制/符号链接/`__pycache__`/`.jsonl`/`.sha256` |
| 依赖 | Python 3.9+ 标准库（无第三方包、无网络、无绝对个人路径） |
| MANIFEST | `tests/validate_package.py --write-manifest` 生成并校验通过 |

复现：
```bash
python3 tests/validate_package.py --json
python3 <workspace>/scripts/boer_preflight.py .     # 工作区预检脚本（本地验证用，路径按工作区）
```

## 2. 包内测试（全部实际运行）

| 测试 | 命令 | 实测结果 |
|---|---|---|
| 端到端自检 | `python3 scripts/self_test.py` | **SELF_TEST PASS 80/80** |
| 安装诊断 | `python3 scripts/precheck.py` | **PRECHECK PASS 35/35** |
| 包体审计 | `python3 tests/validate_package.py` | **validate_package: PASS**（24 files） |
| 一键套件 | `python3 tests/run_tests.py` | **overall: PASS**（三项全 OK） |
| 示例全流程 | `python3 examples/make_example.py --out /tmp/figread-example` | **status=answered, readback=PASS 16/16** |
| 合规 A/B 机制演示 | `python3 tests/ab_demo.py` | 见下 §3 |

`self_test.py` 的 80 项断言覆盖（真实运行，非声明）：
- 自写 PNG 编码器生成的 400×300 线性柱状图 / 200×150 噪声照片 / 300×200 连线示意图：
  stdlib PNG 解码（尺寸、背景/柱/轴像素颜色精确匹配）、`load_png` 位深/颜色路径；
- `analyze_raster`：柱状图 `chart_or_diagram`、噪声图 `photo_like`、示意图
  `chart_or_diagram|lineart_or_schematic`；水平/垂直长直线检测到 x=51、y=251（±3 px）；
  ASCII 预览非空；
- 标定：线性 `calibrate(150,250→0,50→100)=50`；log10 `calibrate(50,100→10,0→100)=31.6228`；
- `detect_bars`：3 根柱、恢复值 50/70/80（±0.51）、宽度 41±3、量化误差 > 0；
- material 索引：5 文件、scope 图片 sha256 匹配、必做表 `T01-P003`（markdown 管道表，
  表头 `['Group','UTS (MPa)','Modulus (GPa)']`、3 行、单元格 `74.9 ± 3.1`）、
  `T01-P041`（JSON columns+rows，首行 `['Nozzle','0.4 mm']`）、段落 id 索引、引文命中/缺失；
- 装配器：`answered`（3/3 对象、coverage 1.0、≥3 claims、7 字段齐、quote 全 `verified`、
  `unprovided_objects` 列出、uncertainties ≥2）、逐字节确定性、`partial`（无 readings，
  gaps 3 项）、`partial`（漏一张表进 gaps）、篡改引文 → `anchor_status=not_found` +
  `claim_quote_not_found` uncertainty、`input_error`（case 缺失仍有契约字段）、
  `insufficient_evidence`（空输入+合法 case）；
- `result_check`：好结果 PASS 16/16（0 WARN 0 FAIL）；partial 结果 0 FAIL；
  篡改引文 WARN≥1；
- CLI：`probe` 写 probe.json+scan.txt 并含 ASCII 与表 id；`render`/`bars`/坏参数全部 exit 0；
  `probe.json` 重跑逐字节一致；`--skeleton` 模板对象集正确；
- 不覆写保护：已 `answered` 的 result 再被无 readings 重跑时保留原结果、低状态候选另存。

## 3. A/B 对照（两套，均注明边界）

### 3.1 契约合规机制演示（包内，可重跑）：`python3 tests/ab_demo.py`

同一合成 fixture（400×300 柱状图 PNG + markdown 表），两种 readings 经同一流水线：

| 指标 | A 基础风格读数 | B Skill 读数 |
|---|---|---|
| claims 七字段齐全 | 0 / 2 | **3 / 3** |
| 引文逐字命中 `quote_verified` | 0 | **3** |
| 原表 groups/conditions 条目 | 0 | **5** |
| 图片 pixel_measurements | 0 | **1** |
| `result_check` | WARN 13/16（3 WARN，0 FAIL） | **PASS 16/16** |

结果文件：`examples/EX01/illustrative/ab-demo.json`。

### 3.2 本地真实模型单轮对照（**prompt 级**；原始输出在工作目录，未随包发布）

同一模型 `opencode-go-3/deepseek-v4.1-flash`、同一合成 EX01 fixture、同样要求输出 JSON，
两臂均**无工具**（单轮）：
- A 臂：任务 + case + material 文本（告知无法查看 PNG 像素）；
- B 臂：同一输入 + `figure_scan probe` 的 `scan.txt` + `figure_scan bars` 标定输出 + Skill 规则。

命令（两臂相同，仅 prompt 不同）：
```bash
pi -p --mode text --no-session --no-skills --no-extensions --no-mcp --no-context-files \
   --no-builtin-tools --provider opencode-go-3 --model deepseek-v4.1-flash @arm-X-prompt.md
```
实测：A 臂 16.6 s / 4,091 B，B 臂 55.1 s / 8,597 B，rc=0。

| 机械指标 | A 基线 | B Skill |
|---|---|---|
| valid JSON | yes | yes |
| status | `partial` | **`answered`** |
| claims | 6 | 6 |
| claims 七字段齐全 | **0** | **6 / 6** |
| 引文逐字命中材料 | **0** | **6 / 6** |
| 图片校准值 50/70/80 | **无** | **有** |
| 表头逐字 `UTS (MPa)`/`Modulus (GPa)` | **无** | **有** |
| 量化/近似误差声明 | **无** | **有** |
| 提到 Figure 2 缺口 | 有 | 有 |
| uncertainties | 5 | 7 |

**诚实限制**：这是单轮 prompt 级对照（B 臂看到的是 Skill 工具输出，而不是自己调用工具），
fixture 为作者合成；它证明的是「探针 + 像素标定 + 七字段规则」带来的可机检差异，
**不是**官方三案例分数，也不替代平台生成的正式 A/B。

## 4. 示例流水线（synthetic illustrative）

`python3 examples/make_example.py --out /tmp/figread-example`
→ `status=answered`；3 条 claim 全部 `verified`；`result_check` **PASS 16/16**；
`examples/EX01/illustrative/result.json` 与 `readback.json` 已更新。
PNG 由 `make_example.py` 用标准库 `zlib+struct` 生成（因提交包只收文本，不能随包放 PNG）。

## 5. 诚实边界 / 未声称的事

- 官方 3 个固定案例、白板、正式分数与排名由平台提供/生成；本包**不含、不猜、不写**官方答案。
- 合成 fixture 的数值（50/70/80 MPa、52.3±1.2 等）是作者构造的测试几何与表格，不是真实论文数据。
- `figure_scan` 不做 OCR：栅格内文字/刻度数字需宿主视觉/OCR 或从原文图注引用；JPEG/TIFF/
  隔行 PNG 只登记 sha256，标 `raster_decode: unsupported_stdlib`，不推断像素。
- 本地真实模型 A/B 为单轮 prompt 级，已在上文注明；未声称它是官方对照。
- 未调用 `playground submit`；是否发布/提交由主流程决定。
