# 验证（VALIDATION）

本文件只写**实际跑过**的检查与**实测**数字。所有命令都在本机 `python3 -B` 下重复运行过，
输出保存在 `evidence/`（工作目录，不随包发布）。

## 已验证（全部为机检，可复跑）

| 检查 | 命令 | 实测结果 |
|---|---|---|
| 安装自检 | `python3 scripts/precheck.py --json` | **PASS**，322 项检查，耗时 ~4 ms（预算 1000 ms） |
| 行为套件 | `python3 scripts/self_test.py --json` | **PASS 164/164**（interface 41 / pngkit 17 / EX01 19 / EX02 17 / determinism 5 / boundaries 28 / advisory 12 / ab 14 / package 9 / statement 2） |
| 形状矩阵 | `python3 tests/case_shape_matrix.py --json` | **PASS 31/31 assertions over 13 case shapes** |
| 资源守卫 | `python3 scripts/resource_guard.py --json` | **PASS**：像素 3.001×、对象 3.12×、区域 3.0×；总耗时 ~0.6 s（限 60 s），单步最大 ~0.5 s（限 10 s），子进程峰值 RSS ~35 MiB（限 512 MiB） |
| 包审计 | `python3 tests/validate_package.py --json` | **PASS**：**46 个文件**、单文件 ≤ 500 KB、合计 ≤ 2,000,000 B、无符号链接、无 `__pycache__`/`.pyc`、全部 UTF-8 文本、无绝对家目录路径、每个 Python 源可编译、MANIFEST 全部命中且无失效（逐文件字节见 `MANIFEST.txt`） |
| 缺口矩阵 | `python3 tests/gap_matrix.py --json` | candidate **34/34** 行闭合、0 行未闭合（base 声明式对照 **22/34**） |
| 平台预检模拟 | `python3 scripts/boer_preflight.py outputs`（工作区脚本） | **PASS** |

## 端到端实测（合成示例，作者自编）

EX01（单轮、`bar3` 黄→蓝，底图 v1）：

- 改动像素 **5092**（占全图 **0.066302**），改动包围盒 **`[154, 72, 192, 206]`**，连通分量 **1**；
- 目标 `bar3` `changed_frac = 1.0`、`landed = true`；
- 保护区域（yaxis/xaxis/legend/scalebar）`identity_ratio` 全部 **1.0**；
- 范围外 `untouched.identity_ratio = 1.0`、`changed_outside_allowed = 0`；
- 底图 sha256 `fidelity = match`；`edit_verdict = clean`；`status = answered`；
- `contract_conformance.missing = []`；`readback = clean`。

EX02（两轮 + 回滚，底图 v2 = round1 已确认结果）：

- 改动像素 **2812**（**0.036615**），包围盒 **`[45, 132, 83, 206]`**，连通分量 **1**；
- 目标 `bar1` `changed_frac = 1.0`、`landed = true`；保护四个区域 `identity_ratio = 1.0`；
- 继承 `bar3`：`unchanged_vs_base_ratio = 1.0`、`still_differs_from_original_ratio = 1.0`、
  `preserved = true`（延续成立）；
- 回滚到 `v2`：**ok=true**；回滚到不存在的 `v99`：**ok=false 且目标文件字节未变**（诚实失败）；
- `status = answered`。

所有像素数字都由 `edit_verify` 从真实 PNG 字节计算；期望值保存在
`examples/example-case/EX01/expected/metrics.json` 与 `EX02/expected/metrics.json`，
`self_test` 每次复跑都逐字段核对。

## 确定性

`self_test` 的 `determinism` 组把 EX01 在**同一路径**上完整跑两遍（含
`inventory → plan → verify → commit → finalize`），比较 `result.json`、`diff.json`、
`changes.md`、`prompt.md` 的字节：**四者全部逐字节一致**。
台账与输出都不写时间戳，排序与哈希都确定。

## 边界与失败路径（已实测，见 `boundaries` 组 28 项）

- `versions.json` 缺失 → `fallback-largest-raster` + `U-versions`；
- 声明底图版本不存在 → `declared-unknown` + `U-base`（不假造底图）；
- 目标坐标越界 → V05 S1，带 `offending_value=1.5` / `limit=[0.0,1.0]` 依据；
- 保护范围被破坏 → V07 S1 + `review` + `status ∈ {partial, not_applied}`；
- 目标未改好（改到别的对象）→ V09 + `status = not_applied`；
- 产物尺寸不一致 → V04 S1（对照仍写出）；
- 栅格不可读 → `pixel_metrics.unsupported` + `U-raster` + `status = partial`；
- `case.json` 不可解析 → `status = input_error`（契约回退默认三字段）；
- 无 `output_contract` → `form = default`，三字段仍产出；
- 契约多出一个本包无法产出的必填 `metrics_table` → 列进 `missing` + `status = partial`；
- 未声明保护范围 → V06 S1，prompt 仍写出。

## 同输入 A/B（示意，脚本化）

`scripts/ab_harness.py` 在**同一输入**（EX02）上构造两臂并用同一套 `edit_verify` 指标与
`edit-policy.json` 的公开权重（30/30/25/15）打分：

| 臂 | 做法 | 实测总分 |
|---|---|---|
| A（无版本纪律） | 把本轮修改应用到 round-0 原图（选错底图） | **62.083**（continuity 0，protection 29.083） |
| B（本 Skill） | 应用到本轮声明底图，仅改目标对象区域 | **100.0** |

差值 **37.917**，主要来自 continuity（25）与 protection。**这是脚本化的示意对比，不是任何
图像模型的真实运行，也不是官方分数**；完整两臂指标见
`examples/example-case/EX02/illustrative/ab.json`。

## 仍未验证（诚实列出）

- **组织方固定案例**：本题的隐藏案例、组织方白板对照与官方分数由平台提供与生成，
  本包既没有它们的输入，也没有它们的结果，**不包含也不猜测**。
- **真实图像模型的端到端运行**：本包不含图像模型调用；示例中的「产物图」由确定性脚本
  从合成 spec 生成。A/B 是脚本化的，不是模型运行。
- **像素语义识别**：本包不重读像素内容（不做目标检测/OCR），目标与保护范围由 Agent
  从 `task.md` 归一化；归一化误差会体现为 findings，而不是被自动纠正。
- **PNG 变体覆盖**：解码支持 8-bit 非隔行（颜色类型 0/2/3/4/6、滤波 0–4）；16-bit、
  隔行、APNG 记 `unsupported_raster` 弃权（已在 `pngkit` 组用构造样本验证会抛 `RasterError`）。
- **素材替换语义**：只登记路径与 sha256，不判断素材是否是正确的实验对象。
- **平台评分口径**：`result.json` 的字段名以案例 `output_contract` 为准；本包无法预知
  隐藏案例的字段集合，只能保证「对齐契约 + 缺失即降级 `partial`」。

## 内容补全（content-completeness iteration，本次新增）

对打分基线（97.0 构建）用**严格按题面构造**的合成案例实测三处缺口，均已在本次以
**加法**方式补上（不改阈值、不加拒答门、不删旧行为）；基线与候选的逐叶对照、状态策略
等价与核心不变量证据见工作区 `evidence/`（不随包发布）：

| 缺口（题面行） | 基线实测 | 候选实测 |
|---|---|---|
| 随附替换素材（输入材料：必要时随附替换素材；变化范围：素材替换） | `plan.replace_asset` 只原样透传 spec；`prompt.md` / `changes.md` 不出现素材路径与 sha256；错误声明 sha256 无任何记录 | 从真实字节重算 sha256，`fidelity = match/mismatch/unverified/absent`；`prompt.md` 有 `## 替换素材` 段，`changes.md` 有替换素材表，`result.edit_summary.replace_asset` 有记录；不一致记 `U-asset-sha` / `U-asset-file` |
| `output_contract` 声明的文件名（result.json 满足全部输出字段 / 交付文件符合要求） | 契约 `value` 为 `edited_figure.png` / `comparison.png` / `change_log.md` 时，产物仍是默认名 → `missing` 三项、`status=partial`、`readback=review` | 把默认产物字节复制到契约文件名（记 `U-contract-alias`），`missing=[]`、`status=answered`、`readback=clean` |
| `output_contract` 字段在 `result.json` 顶层（result.json 包含 case_id 并满足全部输出字段） | 顶层只有 `case_id` 与硬编码 `changes`；`figure`/`comparison` 只在 `result` 块内 | 契约字段同时镜像到 `result.json` 顶层（`result` 块保持原结构） |

- 实测（本机，`python3 -B`）：5 个题面合成案例（S1/S2/V1/V2/V3）完整 6 步流程**总耗时 1.71 s**，
  子进程峰值 RSS **22.7 MiB**（限制 60 s / 512 MiB），全部返回码 0；基线同口径 1.73 s / 22.8 MiB。
- 等价性：随包 EX01/EX02 的 40 个产物叶子中 36 个逐字节一致、4 个为纯加法超集
  （`result.json` 顶层多 `figure`/`comparison`，`diff.json` 多 `replace_asset`）；
  10 个状态场景的 `status` / `edit_verdict` / findings 完全一致（answered / not_applied /
  partial / input_error 的判定口径未变）。
- 核心不变量（S1/S2，逐像素）：改动像素分别 2520 / 360，**全部落在声明目标框内（框外 0 像素）**；
  保护区域与允许范围外**严格字节一致（差异 0 像素）**；基线与候选数值相同。
- 包体不变：仍 46 个 UTF-8 文本文件（≤50）；`MANIFEST.txt` 最后重生成。
