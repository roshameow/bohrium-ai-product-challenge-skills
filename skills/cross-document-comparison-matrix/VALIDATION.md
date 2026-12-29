# 本版验证与复核

`python3 -B scale_test.py` 使用自编的单位、条件、缺测和成员重复对照。20 项机械测试：基线 4，首轮候选 5，完整修订 20。主体入口 `python3 -B scripts/self_test.py` 本次实际执行 276 项，无失败。测试数量受有效命中数影响，下方历史版统计不代表当前断言数量。所有对照均为离线软件检查，不推断模型增益。

## 原始版本历史记录（不含本地运行附件）

## 1. 门禁结果（全部 PASS）

| 门禁 | 命令 | 结果 |
|---|---|---|
| 安装自检 | `python3 scripts/precheck.py --json` | **PASS** 40 项检查 17 ms（预算 1000 ms） |
| 行为自检 | `python3 scripts/self_test.py --json` | **PASS 288/288** 断言（含确定性、边界、A/B） |
| 形态矩阵 | `python3 tests/case_shape_matrix.py --json` | **PASS 31/31**，8 种案例形态 |
| 资源守卫 | `python3 scripts/resource_guard.py --json` | **PASS** 0.9157 s / 峰值 29.344 MiB（限 60 s / 512 MiB） |
| 包审计 | `python3 tests/validate_package.py --json` | **PASS** 47 文件 / ≈1.79 MB / 单文件最大 236,594 B（MANIFEST 哈希一致）；确切字节数与余量以 `evidence/validate_package.json` 为准 |
| 全套入口 | `python3 tests/run_tests.py --json` | **PASS**（5 项全部 PASS） |
| 确定性 | 同一输入跑两次 EX01（`evidence/determinism.json`） | `comparison.json` 与 `result.json` **逐字节一致** |
| 题面行闭合 | `python3 tests/gap_matrix.py --candidate outputs --base …` | **40/41 闭合**，1 行声明不适用（T7），0 未闭合 |
| 回读 | `scripts/result_check.py`（EX01/EX02/EX03） | 三例均 **clean**（14 项检查） |
| 真实轨迹 | `playground trace validate --trace trace/trace.jsonl` | **valid**（见 §6） |
| dry-run | `playground submit --challenge-id challenge-95061011 … --dry-run` | **exit 0**（见 §6） |

## 2. 三个随包示例的实测结果

| 案例 | 形态 | 单元格（报告/推导/未报告） | 合并决定 | 一致性 | 确定性冲突 | 严重度 | 比较判定 | status |
|---|---|---|---|---|---|---|---|---|
| EX01 | 3 篇全文，同一污染物与介质，三种指标/时间预算 | 72（59 / 3 / 10） | `T1 = must_not_pool`（阻断轴 budget/material/metric/units） | Q1 `insufficient_evidence`、Q2 `insufficient_evidence` | M01、M03（+ 候选 M02/M07/M09/M10） | S1×2 | `not_reliable` | `success` |
| EX02 | 2 篇**只有摘要**，量子产率 vs 速率常数 | 48（25 / 2 / 21） | `T1 = must_not_pool`（阻断轴 metric/units） | Q1 `insufficient_evidence` | 无（候选 M02） | S2×1、S3×1 | `needs_revision` | `success` |
| EX03 | 3 篇全文，不同染料 + 不同数据集版本 | 72（57 / 3 / 12） | `T1 = subset_only [D1,D2]`（保留 D3）；`T2 = poolable`，合并值 79.7 % | Q1 `consistent`（可比成员 D1/D2，D3 保留为不可比） | M01、M05、M06×2 | S1×1、S2×1 | `not_reliable` | `success` |

三组案例的检查点覆盖度均为 **1.000**（24/24 可判定；无待复核/未检查项）。
报告的每个取值都带 `source_document_id` + `paragraph_id` + 原文切片，**全部**通过独立位置复检
（`quote_verification.verified` = 报告值数，`misplaced`/`not_found`/`misattributed` = 0）。

## 3. 同输入 A/B（诚实对照，示意值）

`scripts/ab_harness.py` 用题面公布的子权重做**机械**打分；两臂使用同一 workorder 与同一批材料。

| 案例 | 基础 Agent 臂（无 Skill） | 加载本 Skill 臂 | 需人工回查的行（基→技） |
|---|---|---|---|
| EX01 | **48.83** / 100 | **82.79** / 100 | 2 → 0 |
| EX02 | **24.65** / 100 | **79.54** / 100 | 2 → 0 |
| EX03 | **42.53** / 100 | **80.14** / 100 | 7 → 0 |

- 基础臂是**真实 agent 运行**的产物（同一输入、一次通读、无任何本包脚本），原始输出存在
  `evidence/ab/arm-A/EX0x/result.json`；随包副本只把一处本机绝对路径替换为 `<local-path-redacted>`。
- 两臂都带 `_illustrative_notice`。**这些是示意值，不是平台分，也不是官方白板**；
  平台自己的基础臂对照才是唯一有约束力的比较。
- 打分口径（`ab_harness.py`）：声明字段覆盖率、片段可被第三方重新定位的比例、字段组/轴覆盖、
  是否发布六轴判定 / 合并决定 / 严重度 / 确定性复算 / 闭集词表 / 契约字段，以及需人工回查的行数。
  基础臂自己的字段命名通过公开同义词桥接后再计覆盖率（否则会不公平地低估它）。

## 4. 资源守卫（≈3× 随包示例）

| 项 | 值 | 限值 |
|---|---|---|
| 输入 | 9 篇文档 / 22,182 字符（3× EX01）/ 216 格 | — |
| `comparison_ledger.py` | 0.6159 s | 单步 10 s |
| `result_check.py` | 0.053 s | 10 s |
| `comparability_audit.py` | 0.2056 s | 10 s |
| 合计 | **0.9157 s** | 60 s |
| 峰值子进程 RSS | **29.344 MiB** | 512 MiB |

（`evidence/resource_guard.json`；精确值随机器负载小幅浮动。）

## 5. 包体与复用

- 47 个文本文件，单文件最大 236,594 B；余量 3 个文件、≈210 KB 总字节、≈263 KB 单文件。
  **确切值以 `evidence/validate_package.json`（`files`/`bytes`/`headroom`）为准**——本文件自身的字节数也计入包体，
  所以任何写在本文件里的绝对字节数都会随它自己变动；机读证据才是权威。
- 无符号链接、无 `*.jsonl`/`*.ndjson`/`*.sha256`、无 `__pycache__`/`*.pyc`，全部 UTF-8 文本。
- MANIFEST.txt 覆盖 46 个文件（除自身）的 SHA-256 与字节数，`tests/validate_package.py` 逐字节核对。
- 追加规则：单元格 id 为 `cell:<field>@<source_document_id>`，新增文档只追加新列（`self_test.py` B7 断言）。

## 6. 轨迹与 dry-run

- 真实轨迹：本会话的 Pi session（`trace/session-raw.jsonl`，私密，不入包）经
  `scripts/pi_session_to_playground_trace.py` 转换为 `trace/trace.jsonl`；
  `playground trace validate` 返回 `"valid": true`（确切 event 数见 `evidence/trace-validate.json`
  的 `jsonl_events` / `usable_events` —— 轨迹随会话增长，所以这里不写死数字）。
- dry-run：`playground submit --challenge-id challenge-95061011 --outputs outputs --trace trace/trace.jsonl
  --bundle-out evidence/dry-run-bundle.zip --dry-run` **exit 0**；bundle 摘要、`trace_steps`、
  `manifest_artifact_count` 与 `sha_match`（CLI 回执 vs 落盘 zip）见 `evidence/dry-run-receipt.json`，
  完整回执见 `evidence/dry-run.stdout.txt`。**未正式提交**（按任务说明由主 Pi 执行）。

> 说明：轨迹数、bundle 哈希与包体字节数都会随最后一次运行变化，因此本文件只收录
> **不随编辑变化**的数字（门禁项数、断言数、形态数、比例、限值），易变的绝对值一律指向
> `evidence/` 下的机读文件。

## 7. 题面行闭合（GAP TABLE）

`evidence/GAP_TABLE.md` 逐行列出题面表格（提交材料 4 行、运行后的输出要求 3 行、提交说明 3 行、
GitHub 1 行、评分维度 5 行、技术提交约定 14 行、Concrete input interface v2 共 7 行、题面四个关注点 4 行，
合计 41 行）与 base（同族已发布作品 `methods-statistics-review-ledger`）的对照：

- **candidate 40/41 闭合，0 未闭合，1 行声明不适用（T7）**；
- base 9/41 闭合（base 并非本题提交，只作对照；它不覆盖六轴可比性 / 合并决定 / 不可比与未报告保留 /
  不同染料与数据集不合并）。

**T7 为什么判不适用**：题面要求"可编辑 Office/幻灯片/图产物应附真实渲染 PDF/PNG 预览"。本作品的
交付物是**文本类**（`SKILL.md`、脚本、资源、JSON 结果与 Markdown 报告），不产出可编辑 Office/幻灯片/图，
因此该项不适用；已在 `examples/README.md` 与 `SKILL.md` 声明。

## 8. 合成夹具里故意植入的缺陷（证明复算真的会响）

| 位置 | 植入内容 | 检出 |
|---|---|---|
| EX01/D1 Discussion | 同一指标第二次印成 `93.4%`（结果节 `92.4%`） | M03 → `wrong_cell_value`（S1） |
| EX01/D3 Methods | `0.50 g/L (5000 mg/L)`（应为 500 mg/L） | M01 → `unit_mismatch`（S1） |
| EX03/D2 Abstract | `78.4% (fraction 0.620)`（应为 0.784） | M01 → `unit_mismatch`（S1） |
| EX03/D2 Abstract | `pooled mean activity was 84.6%`（成员区间 64.5–81.0） | M06 → `unsupported_pooling` |
| EX03/D2 Conclusion | `reduced the removal efficiency from 78.4% to 82.1%` | M05 → `direction_error`（S2） |

## 9. 未做 / 诚实清单

**未做**（也不该由本包做）：

- **未**在组织方的官方 3 个固定案例上运行——正式案例、白板与评测结果由**平台**提供/生成，本包不含也不冒充；
- **未**提交任何预写答案或正式测试输出；`examples/` 全部是作者自编合成材料；
- **未**做加权元分析合成与异质性检验（只判可否合并与在哪个子集内合并）；
- **未**做文献检索、全文翻译、单篇论文的统计审查；
- **未**在真实 PDF 上端到端验证 OCR 质量（宿主工具链不在本机复现；代码路径存在，`requires_ocr` 为诚实降级）；
- **未**发布到 GitHub，也**未**正式提交（按任务说明由主 Pi 执行）；`GITHUB_URL.txt` 指向将要发布的精确目录。

**已知限制**（诚实清单）：

- 探针是关键字/正则法且限中英文；非常规措辞会让该格 `not_reported`/`pending_recheck`（弃权是输出）。
- identity 表与单位换算表公开且有限；落到 `other` 记 `advisory`，不猜。
- `ab_harness.py` 的分数是**示意值**；`_illustrative_notice` 在每一份示意输出里。
- 合成材料的数值是编造的（仅用于演示接口与检查），不得当作科学数据引用。
- M04 假定表观一阶动力学；M06 只做区间包含检查。

## 10. 复跑方式

```bash
cd outputs
python3 tests/run_tests.py                 # 5 入口（precheck / shapes / self_test / guard / audit）
python3 scripts/result_check.py --result /tmp/r.json --ledger /tmp/c.json \
        --workorder examples/example-case/EX01/input.json --base-dir examples/example-case/EX01
cd .. && python3 work/collect_evidence.py  # 重新生成 evidence/ 下的机器可读输出
```
