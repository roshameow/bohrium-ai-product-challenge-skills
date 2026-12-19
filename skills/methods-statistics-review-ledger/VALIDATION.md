# VALIDATION — 实际跑过的检查与实测数字

本文件只记录**实际执行过**的检查与原始数字。所有命令都可在本工作区复跑；证据文件位于
`evidence/`（本包不含证据文件本身，但包含可复跑出这些数字的脚本与示例）。

日期：2026-12-19（+08:00）。环境：macOS，Python 3.12，纯标准库，无第三方依赖。

## 1. 安装自检（包内，< 1 s）

```bash
python3 outputs/scripts/precheck.py --json
```

- 结果：`PASS`，**40 项检查**，`elapsed_ms ≈ 32`（多次运行 25–40 ms）（预算 `precheck_time_budget_ms = 1000`）。
- 覆盖：`SKILL.md` frontmatter 合法性、必需文件存在、单一常量源与公开阈值一致性（44 个阈值 +
  严重度矩阵 8 格 + 5 个严重度权重 + 2 个分级阈值 + 5 个判定级别词 + 子权重表）、27 核心检查点 /
  5 维度 / 6 审查面 / 13 设计剖面 / 36 类型检查点 / 16 条规则的结构计数、14 条 critical 检查点清单、
  六类审查面与五个维度都被核心检查点覆盖、域适用性映射引用合法、数值检查的 `limit_key` 与绑定、
  167 个探针正则全部编译、`SKILL.md` 发布全部常量、脚本无拒答开关、示例案例与示意输出标注、
  **无 home 路径 / 无 `__pycache__` / 无禁用资源类型 / 无符号链接**。

## 2. 行为自检套件

```bash
python3 outputs/scripts/self_test.py
```

- 结果：**138/138 通过**（`self_test: PASS`），分组计数见 `evidence/self_test.json`。
- 覆盖的关键行为（每条断言对照公开规则）：

| 组 | 断言数 | 断言样例 |
|---|---|---|
| example | 41 | EX01 覆盖全部 27 条核心检查点 + 3 条队列特有检查点 + 6 类审查面 + 5 个维度；`quote_check` 零 misplaced/not_found；每条 `checked_pass` 的 severity=`none`；cohort 的 D1.3 → `not_applicable`；存在 `pending_recheck`；四条结果状态齐备；每条非通过行都有 basis.limit 与修改建议；golden 账本逐字节复现 |
| determinism | 5 | 第二次运行逐字节一致；`PYTHONHASHSEED` = 0/1/42 三者一致 |
| evidence | 10 | 编造片段 → `not_found`；真实片段 → `verified`；错位片段 → `misplaced`；过短 → `unverifiable`；层级来自实际位置（摘要 3 / 结果 2 / 表 1）；生成的片段都是原文切片且 ≥ 24 字符；跨折行的片段仍 `verified` |
| numeric | 37 | N01–N12 每类的 consistent / conflict / unverifiable 三态；P 值容差含统计量四舍五入（否则 F(2,45)=3.21 会被误判）；`χ²(df=1)` 与正态双侧尾概率一致（1e-12）；`χ²(df=2)` = `exp(−x/2)`；`t(df=1)` = Cauchy；N12 不因同单位共现而误报；未知 claim kind → 弃权 |
| severity | 7 | 8 类 finding_type × 2 档 criticality 全部按矩阵推导；finding_index = 确认行权重和；未确认的 `pending_recheck` 不驱动判定；维度 `not_applicable` 离开分母 |
| grading | 8 | 全通过 → `no_findings`；只有 S4 → `minor_revision`；有 S2 → `major_revision`；有 S1 → `unsound`；多数弃权 → `insufficient_evidence`；`verdict_for_the_review` 只有 clean/review |
| boundary | 13 | 材料缺失 → `partial` + 记录；无可读材料 → `unable_to_determine` + 行全部 `not_checked`；仅摘要 → 深度 `abstract_only`、零 `checked_pass`；未映射契约字段 → 显式 gap + `partial` + 不编造；case 文件不存在 → rc 0 + `failed` |
| advisory | 6 | 六个 CLI 在不可用输入上全部 exit 0 |
| workbench | 4 | 相同账本 0 分歧；改两处 → 2 条分歧且带双方 locator；未裁决 → 沉淀为量表修订建议 |
| readback | 3 | Skill 臂回读 `clean`；篡改 verdict 后回读 `review` 且仍 exit 0 |
| ab | 3 | Skill 臂分数高于对照臂；五个维度权重和 = 100；分项齐全 |
| package | 1 | `MANIFEST.txt` 列出每个文件且 SHA-256 全命中 |

## 3. 案例形态矩阵

```bash
python3 outputs/tests/case_shape_matrix.py
```

- 结果：**10 shapes / 10 assertions PASS**。
- 覆盖的形态：全文+队列+完整契约、全文+无声明契约、未映射必需字段、仅摘要、二进制不可读、
  声明但未提供的材料、随机对照试验剖面、不可解析数值+编造片段（证明封顶为待复核且不覆盖已验证的通过行）、
  空材料、缺 `case_id`。
- 每个形状都断言"**不得**凭空给出通过/冲突/契约字段"。

## 4. 交付行缺口表

`evidence/GAP_TABLE.md` 逐行列出题面两张表的每一行（提交材料 4 行 + 运行后输出 3 行 + 提交说明 3 项 +
GitHub 链接 + 技术提交约定 6 项），写明 base（已发布的同族作品 `research-quality-appraisal-ledger`）
覆盖与否、candidate 覆盖与否、以及对应的机检位置。
candidate：**29/30 闭合 + 1 行声明不适用（T7：本作品交付物是文本类，不产出可编辑 Office/幻灯片/图），
0 未闭合**（见 `evidence/gap-candidate.json`）。base 的 9 条通用行全部闭合，其余 21 行标注为
"base 是另一道题的包，本行不可比"（见 `evidence/gap-base.json`）。

## 5. 同输入 A/B（示意值，非平台分数）

```bash
python3 outputs/scripts/ab_harness.py \
  --a examples/example-case/EX01/illustrative/result-baseline.json \
  --b examples/example-case/EX01/illustrative/result-skill.json
```

| 示例 | baseline 总分 | skill 总分 | 人工回查行数 baseline → skill |
|---|---|---|---|
| EX01（全文 / 队列） | 13.85 | **89.52** | 5 → 0 |
| EX02（仅摘要 + 材料缺失） | 10.82 | **97.36** | 3 → 0 |
| EX03（全文 / 随机对照试验） | 14.85 | **88.08** | 5 → 0 |

- 打分完全机械化，权重取自题面（40/25/15/10/10 与各子权重）：覆盖了多少条核心检查点、多少段引文
  通过位置校验、严重度是否等于公开矩阵推导值、是否落盘与自描述。
- **口径说明**：该分数衡量"覆盖清单 + 证据可再定位"，不衡量结论的深度；材料薄时 Skill 臂诚实弃权，
  在 coverage/verifiability 上拿满分，而**稿件判定**仍是 `insufficient_evidence`。
- 对照臂的引文经 `evidence_check.py` 判为 `not_found`（第 4 条引文故意不在原文中）。
- 三例平均：baseline **13.17** / skill **91.66**（Δ 78.49）。
- 本地开发期另做过一次**同输入、同模型、无工具、单轮**的 A/B（记录在 `evidence/ab/`，
  **不随包发布**，因为协作模型的原始输出不得公开或提交）。两臂 prompt 仅差"是否附上候选成果"，
  输出上限 6 条 finding；结果：引文通过位置校验 **5/6 → 6/6**、命中已发布检查点 id **0 → 6**、
  命名维度 **[] → D2/D3/D5**、需要人工回查的行 **1 → 0**，示意总分 **21.56 → 38.55**。
  前两次"不限制输出长度"的尝试在记录窗口内未产出最终文本，已如实记录在 `evidence/ab/AB_METHOD.md`。
  **口径限制**：输出被压到 6 条，因此该对比只证明"每条发现是否挂到已发布检查点、引文可否再定位、
  严重度是否按矩阵纪律"，不证明全清单覆盖与判定行为（后者由包内确定性两臂示例证明）。

## 6. 资源守卫（约 3× shipped example）

```bash
python3 outputs/scripts/resource_guard.py
```

- 输入：15,387 字符 / 15,462 字节（3× 随包示例）。
- 总耗时 **0.21 s**（限 60 s）；单次最大 **0.15 s**（限 10 s）；峰值子进程 RSS **27.0 MiB**（限 512 MiB）；
  三步 `rc=0`。精确值随机器负载小幅浮动，实测见 `evidence/resource_guard.json`。

## 7. 包审计与哈希

```bash
python3 outputs/tests/validate_package.py
python3 <boer-repo>/scripts/boer_preflight.py outputs
```

- 实测：**40 文件 / 1 473 748 B（< 2 MB 上限）/ 最大单文件 244 534 B**
  （`examples/example-case/EX01/expected/review.json`）/ 0 符号链接。`MANIFEST.txt` 列出 39 行。
- 全部为 UTF-8 文本类文件；无 `.jsonl` / `.ndjson` / `.sha256`；无 `__pycache__` / `.pyc`；
  无 home 绝对路径。
- `MANIFEST.txt` 列出除自身外的每个文件，SHA-256 全命中。
- 平台预检模拟：`PASS precheck simulation`（`evidence/preflight.txt`）。

## 8. 真实轨迹与 dry-run

```bash
python3 <boer-repo>/scripts/pi_session_to_playground_trace.py <session> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
playground submit --challenge-id challenge-9e7302fd --outputs outputs --trace trace/trace.jsonl \
  --bundle-out playground-arm.zip --dry-run
```

- `trace validate`：**184 事件 / 184 usable / `valid: true`**，见 `evidence/trace-validate.json`
  （真实 Pi 会话导出，非构造）。
- `--dry-run`：**退出码 0**，bundle `60cc960e…`（7 359 825 B，重算一致）、`artifacts 40`、
  `stderr 0 字节`；回执见 `evidence/dry-run-receipt.json`、`dry-run.stdout.txt`、`dry-run.stderr.txt`。
- 本轮**未**正式提交、**未**发布到 GitHub（按任务要求由主 Pi 执行）；`outputs/GITHUB_URL.txt`
  指向发布后的目录，匿名可访问性由主 Pi 回读确认。

## 9. 已知限制与未覆盖项（诚实清单）

| 项 | 为什么本轮没做 | 谁来做 |
|---|---|---|
| 官方 3 个固定案例的真实运行与官方评分/对照 | 题面规定由平台统一运行；不预交答案、不自造成绩 | 平台（Harbor / DeepSeek Harness） |
| 官方白板对照值 | 白板是组织方固定产物，选手不提供 | 平台 |
| 双盲性质 | 本轮 A/B 是同一材料、同一起点条件的确定性对照（对照臂明示为示意复现） | 平台三次 × 三次重复 A/B 实测 |
| 量表在异质真实稿件上的系统精度 | 只验证了 3 个自编示例（三种深度、三种设计）与 10 个生成形态，未做统计评测 | 后续迭代 / 平台反馈 |
| 探针的中英文词表覆盖 | 词表/正则法；非常规措辞会导致该行弃权（可见于 coverage 与复核队列） | 后续迭代：按分歧台账补词表 |
| PDF / OCR 路径 | 包内示例是文本材料；OCR 与 PDF 解析依赖宿主工具，本包不自带二进制 | 平台（`pdf-text-tool` / `ocr-tool`） |
| 单位换算表 | 只有 6 对常见指标 | 按实际案例补表 |
| 样本量复算（N08）精度 | 只判量级性不匹配（0.80–1.25），因假设的效应量本身被四舍五入 | 可加一个区间版本 |
| GitHub 匿名可访问性与发布 | 本轮明确不发布 | 主 Pi（发布脚本 + 未登录窗口回读） |
