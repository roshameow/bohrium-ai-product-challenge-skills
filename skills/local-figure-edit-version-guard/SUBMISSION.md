# SUBMISSION.md — 提交说明（好任务 / 好作品 / 好效果）

# 好任务：为什么值得做

科研插图里「只换一个对象的颜色、材质或形状」听起来简单，实际一改就容易连带把坐标轴、
图例、其他柱、画布尺寸一起重画；连续改几轮后还容易**选错底图**，把前几轮已确认的修改
弄丢。这不是「模型不够强」，而是任务本身要求三件互相牵制的事同时成立：

1. **指定的部分真的改好了**（颜色 / 材质 / 形状 / 替换素材落实）；
2. **不该改的地方保持原样**（保护范围内的非目标对象、背景、未要求改动的内容）；
3. **前几轮已确认的修改被完整继承**（每轮基于指定版本，不丢历史）。

**适用对象与场景**：给定的科研插图 + 目标对象/修改区域 + 具体修改说明 + 保护范围 +
本轮底图版本（必要时附替换素材），可能是单轮，也可能是连续多轮、每轮的底图版本不同。

**典型输入**：`/input/case.json`（含 `output_contract`）、`/input/task.md`、原图（如
`current.png`）、`versions.json`、`capability_scope.json`，必要时替换素材。

**期望产出**：真实修改后的 `figure.png`、修改前后对照 `before_after.png`、简明修改记录
`changes.md`、以及对齐案例 `output_contract` 的 `result.json`。

**明确不处理**：成组文字与语言版本排版（G04）；重绘整图、重排布局、改坐标轴/刻度/单位/
图例语义；凭空捏造或恢复原图中不存在的实验细节；替作者重测数据或写论文结论。

**为什么值得做**：这三件事正好对应「改准」「保住」「接续」，缺一件都会让上一轮或这一轮
的工作白费；把它做成可复用的 Skill，就能把「模型自由发挥」变成**可复核、可回滚、
可按同一口径重跑**的流程。

# 好作品：Skill 怎么设计

一个纯标准库（Python 3.9+，无网络、无安装、无 NumPy/PIL）的 Skill 包，按
`inventory → plan → （图像模型产出 figure.png）→ edit_verify → commit → finalize →
result_check` 运行，需要时 `rollback`。

**入口与分工**

- `SKILL.md`：Agent 读的入口（有效 `name`/`description` YAML frontmatter）。写清运行路径、
  7 步工作流、`edit-spec.json` 结构、16 条检查表、严重度矩阵、状态语义、公开常量总表、
  失败处理、限制与自查、创新点。
- `resources/edit-policy.json`：**单一常量源**。所有被执行的阈值、状态取值、严重度矩阵、
  预算、包体限制、A/B 权重与 18 条规则都在这里；`SKILL.md` 的常量表与
  `scripts/precheck.py` 的镜像表必须与它一致（漂移即故障）。
- `resources/edit-protocol.md`：判据协议（区域归一化、方向判定、三态结论、误判对照表、
  自查清单）；`version-ledger-rules.md`：版本台账与回滚规则；
  `image-model-prompt-library.md`：图像模型的局部修改指令模板与反例；
  `plan` 自动生成的 `prompt.md` 含 `## 替换素材（replace_asset）` 段（素材路径 +
  从真实字节重算的 sha256 + 用法与目标区域坐标）；
  `failure-policy.md`：失败与弃权处置表。
- `scripts/pngkit.py`：纯标准库 PNG 编解码 + 几何 + 差异掩码 + 三联对照合成。
- `scripts/edit_guard.py`：`inventory / plan / commit / rollback / finalize / check`。
- `scripts/edit_verify.py`：像素实测（改动、保护、未触及、继承）+ `before_after.png` +
  `changes.md` + `diff.json`。
- `scripts/result_check.py`：结果回读（契约、状态对齐、台账哈希、产物存在）。
- `scripts/precheck.py`：< 1 s 安装自检；`scripts/self_test.py`：全量确定性自检；
  `scripts/resource_guard.py`：约 3× 示例的资源守卫；`scripts/ab_harness.py`：同输入 A/B 示意。
- `tests/`：套件入口、形状矩阵、包审计与 MANIFEST 校验、题面行缺口矩阵、fixtures。

**主要步骤与判断规则**

1. **底图三件事**：`version_id` + 从真实字节重算的 `sha256`（与声明比对）+ 来源路径；
   缺一即记 `uncertainties`。
2. **版本台账只追加**：每次 `commit` 追加一条 entry 与字节备份；`rollback` 必须写原因、
   不改写历史；回滚不存在的版本会诚实失败且**不动目标文件**。
3. **局部性**：目标区域（允许改）与保护区域（必须原样）归一化为 `[0,1]` 矩形或多边形；
   允许区域 = 目标 ∪ 保护；用「改动像素 = 任一 RGB 通道差 > `channel_abs_tolerance`」
   计算各区域占比、改动包围盒与连通分量数。
4. **保护**：保护区域 `identity_ratio ≥ protect_identity_min_ratio`；范围外
   `untouched.identity_ratio ≥ untouched_identity_min_ratio`。
5. **连续性**：本轮底图必须是本轮指定版本且含此前已确认改动；继承区域要满足
   「相对 round-0 原图仍改动比 ≥ `inherited_region_min_ratio`」——**选错底图**会在这里被 V13 抓出。
6. **交付**：按案例自己的 `output_contract` 组装 `result.json`（字段名/类型/必填）；
   契约要求的自定义文件名会把默认产物按同一字节落地，契约字段同时镜像到
   `result.json` 顶层（`result` 块保持原结构），缺失记
   `missing` 并把 `status` 降为 `partial`；绝不编造字段。
7. **所有脚本恒 exit 0**：没有 `--strict`、没有任何能拒绝合法输入的阈值；`partial` /
   `not_applied` / `input_error` 是诚实输出，不是拒答。

**怎么调用并复用到新案例**：换案例时只改 `/app/work/edit-spec.json`（对象、归一化区域、
底图版本、继承项），命令与路径不变（见 `SKILL.md` 与 `README.md` 的 6 步命令，及
`examples/minimal-example.md`）。包内两个合成示例 `EX01`（单轮）与 `EX02`（两轮 + 回滚）
演示同一套接口。

# 好效果：实际做过的验证与仍会失败的情况

**实际做过的验证**（全部离线、可复跑，命令与数字见 `VALIDATION.md`）；未做过的检查不在本文件声称：

- `scripts/self_test.py`：**164/164** 项行为检查通过；`tests/case_shape_matrix.py`：
  **31/31** 断言通过，覆盖 **13** 种案例形状（单轮、两轮继承、选错底图、保护被破坏、
  目标未改好、尺寸不一致、栅格不可读、缺 `versions.json`、底图版本不存在、无契约、
  坐标越界、无保护范围、`case.json` 不可解析）。
- 端到端合成示例实测：EX01 改动 **5092** 像素（6.63% 全图），目标 `landed=true`，
  四个保护区域与范围外 `identity_ratio` 全为 **1.0**，`status=answered`；
  EX02 改动 **2812** 像素（3.66%），继承 `bar3` `preserved=true`（仍与原图不同），
  回滚到 v2 成功、回滚到不存在的 v99 **诚实失败且未改动文件**。
- 确定性：同一输入在同一路径完整跑两遍，`result.json` / `diff.json` / `changes.md` /
  `prompt.md` **逐字节一致**。
- 资源：约 3× 示例（像素 3.001×、对象 3.12×、区域 3.0×）下总耗时约 **0.6 s**、
  子进程峰值 RSS 约 **35 MiB**，均在公开限制内。
- 包审计：`tests/validate_package.py` PASS（≤50 文本文件、单文件 ≤500 KB、合计 ≤2 MB、
  无符号链接、无 `__pycache__`、全部 UTF-8、MANIFEST 全命中）；
  `scripts/boer_preflight.py`（平台预检模拟）PASS。
- 同输入 A/B（**示意，脚本化，不是模型运行**）：在同一 EX02 输入上，arm A（选错底图，
  把本轮修改应用到 round-0 原图）实测 **62.083/100**，arm B（按本 Skill 用声明底图、只改
  目标区域）**100.0/100**，差 **37.917**（continuity 0→25、protection 29.083→30）。
  权重来自 `edit-policy.json`，两臂用同一套 `edit_verify` 指标。**这不是官方分数。**

**仍会失败或有限制的情况（不编造、不捏造、不掩盖）**：

- **没有在组织方隐藏案例上跑过**：隐藏输入、白板对照与官方分数由平台提供/生成，本作品
  不包含也不猜测；`SUBMISSION.md` 中的数字全部来自作者自编合成示例。
- **真实图像模型未在本包内运行**：本包只产出指令与实测；示例的「产物图」由确定性脚本
  从 `figure-spec.json` 生成。若模型完全不按要求改（重绘整图、改尺寸、改保护对象），
  本包会**如实报** V04/V07/V08/V11/V12，`status` 降为 `partial`/`not_applied`——它不会
  把失败写成成功，但也**不能替模型把图改对**。
- **不做像素语义识别**：目标与保护区域必须由 Agent 从 `task.md` 归一化为坐标；归一化
  偏差会导致保护/目标判错，这会体现在 findings 里而不是被自动纠正。
- **PNG 变体**：解码只支持 8-bit 非隔行（颜色类型 0/2/3/4/6、滤波 0–4）；16-bit、隔行、
  APNG 记 `unsupported_raster` 并降级 `partial`（弃权，不猜像素）。
- **素材替换语义**：只登记路径与 sha256，不判断替换素材是否正确。
- **G04 范围**：成组文字与语言版本排版明确不处理。

- **内容补全实测（本次新做）**：严格按题面构造的 5 个合成案例（含替换素材与两轮继承）上，
  补上了替换素材 sha256 实测/上屏、`output_contract` 自定义文件名落地、契约字段顶层镜像
  三处缺口；基线与候选 40 个产物叶子中 36 个逐字节一致、4 个为纯加法超集，10 个状态
  场景判定完全一致，核心不变量（框外改动 0 像素、保护/未触及区域逐字节一致）保持；
  5 案例总耗时 1.71 s、峰值 RSS 22.7 MiB。详见 `VALIDATION.md`。

本作品不宣称任何已知分数或排名；它能被他人复用与复跑的是：Skill 本体、判据协议、
版本台账规则、图像模型指令模板、示例与测试脚本。
