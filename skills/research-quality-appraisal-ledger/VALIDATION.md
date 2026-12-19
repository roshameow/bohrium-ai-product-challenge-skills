# VALIDATION — 实际跑过的检查与实测数字

本文件只记录**实际执行过**的检查与原始数字。所有命令都可在本工作区复跑；证据文件位于
`evidence/`（本包不含证据文件本身，但包含可复跑出这些数字的脚本与示例）。

日期：2026-12-19（+08:00）。环境：macOS，Python 3.12，纯标准库，无第三方依赖。

## 1. 安装自检（包内，< 1 s）

```bash
python3 outputs/scripts/precheck.py --json
```

- 结果：`PASS`，**39 项检查**，`elapsed_ms ≈ 147`（多次运行 140–150 ms 区间）（预算 `precheck_time_budget_ms = 1000`）。
- 覆盖：frontmatter 合法性、必需文件、单一常量源与公开阈值一致性（38 个阈值 + 4 个分级阈值 +
  5 组子权重 + AB 维度权重）、16 核心量表 / 4 维度 / 13 设计剖面 / 41 检查点、
  判据词表 6 项、偏倚等级 4 项、全部正则编译、禁用开关词表、示例可跑性与**证据校验识破编造片段**。

## 2. 行为自检套件

```bash
python3 tests/selftest.py
```

- 结果：**56/56 通过**（`evidence/selftest-results.json`）。
- 覆盖的关键行为（每条断言对照公开规则）：

| 组 | 断言 |
|---|---|
| 示例一致 | EX01 两篇文献、各 16 条核心行 + 类型检查点、全部 `quote_check=verified`、corpus `C`、第二篇 `critical_cap_applied=true` |
| 摘要层级 | EX02 所有证据层级 ≥ 3、无 `met`、`D4` 维度 `insufficient_evidence`、设计 `provisional`、每条弃权带理由、声明全文未提供 |
| 类型检查点 | EX03 识别 `randomized_trial`、5 条 RCT 检查点、`D4.4` 为 `not_applicable` 且离开分母、等级 `B`、报告偏倚 `明确存在` |
| 确定性 | 同一输入重复运行逐字节一致；3 档 `PYTHONHASHSEED` 一致；与 shipped golden 一致 |
| 分级算术 | 全 met → A；某维度全 not_met → 最差维度决定等级；critical item `not_met` → 封顶 C；多数弃权 → `insufficient_evidence`；`not_applicable` 离开分母且不参与最差；弃权对分数中性、只降 coverage |
| 证据锚定 | 真实片段 `verified`；编造片段 `not_found`；错位片段 `misplaced`；层级来自实际位置（表 1 / 方法 2 / 摘要 3）；无证据命中时走弃权路径；每条生成片段都是文件原文切片；片段长度 ≥ 24 字符 |
| 边界输入 | 只有题录 → `unable_to_determine` 且仍返回账本；材料缺失 → `partial` + note；契约字段未映射 → 显式 gap + `partial` |
| 复核 | 同一账本 → 0 分歧；改两处 → 2 分歧且带裁决口径 |
| 回读 | Skill 臂 `clean`；对照臂 `review`（无定位/无量表行）；计数不对账被报出 |
| 顾问层 | 包内脚本无禁用开关词；对破损输入全部 exit 0 |

## 3. 交付行缺口表

```bash
python3 tests/run_suite.py     # 内含 gap-probe-base / gap-probe-candidate / gap-table
```

- candidate：**54/54** 行闭合，缺 0（`evidence/GAP_TABLE.md`、`gap-candidate.json`）。
- base（已发布的检索/筛选侧作品 `literature-screening-ranking`）：显示评价侧行未被覆盖，
  见 `evidence/gap-base.json`。base 的未闭合行不是历史失分，而是说明「有筛选依据 ≠ 有质量评价账本」。

## 4. 同输入 A/B（示意值）

```bash
python3 tests/ab_harness.py
```

- 每案总示意分：EX01 **96.71/12.00**、EX02 **92.87/12.00**、EX03 **98.27/12.00**；
  三案平均：skill **95.95** / baseline **12.00**（Δ 83.95）。
- 人工复核条目数（应有行数 − 已有 verified 定位的行数）：EX01 **8/38**、EX02 **8/20**、EX03 **1/21**。
- 封顶规则演示（公式，非运行）：把 `D2.4` 注入为 `not_met` 后，EX01 C→C、EX02 D→D、EX03 **B→C**
  （EX03 `critical_cap_applied=true`）。
- 证据机检演示：对照臂引文经 `evidence_check.py` 判定为 **`not_found`**。
- 三档 `PYTHONHASHSEED` 下账本哈希一致。

## 5. 资源守卫（约 3× shipped example）

```bash
python3 tests/resource_guard.py
```

- 输入 x3.01（7 462 字符 → 2 篇文档、38 行、5 条弃权）。
- 总耗时 **≈0.08 s**（限 60 s）、单次最大 **≈0.05 s**（限 10 s）、峰值子进程 RSS **≈23 MiB**（限 512 MiB）；
  精确值随机器负载小幅浮动，实测区间见 `evidence/resource-guard.json`。
- 两个脚本 rc=0，回读 `clean`。

## 6. 包审计与哈希

```bash
python3 tests/regen_manifest.py && python3 tests/regen_manifest.py --check
python3 tests/package_audit.py
python3 <boer-repo>/scripts/boer_preflight.py outputs
```

- 实测：**41 文件 / ≈1.52 MB（< 2 MB 上限）/ 最大单文件 406 089 B**（`examples/example-case/EX01/expected/appraisal.json`）
  / 0 符号链接；见 `evidence/package-audit.json`。
- 全部为 UTF-8 文本类文件；无 `.jsonl` / `.ndjson` / `.sha256`；无符号链接。
- `MANIFEST.txt` 列出除自身外的每个文件；`--check` 全命中。
- 平台预检模拟：`PASS precheck simulation`（`evidence/suite-preflight.stdout.txt`）。

## 7. 真实轨迹与 dry-run

```bash
python3 <boer-repo>/scripts/pi_session_to_playground_trace.py <session> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
playground submit --challenge-id challenge-bace1c46 --outputs outputs --trace trace/trace.jsonl \
  --bundle-out playground-arm.zip --dry-run
```

- `trace validate`：见 `evidence/trace-validate.json`（真实 Pi 事件导出，非构造）。
- `--dry-run`：退出码 0，回执见 `evidence/dry-run-receipt.json`、
  `dry-run.stdout.txt`、`dry-run.stderr.txt`；bundle 逐文件哈希与 `MANIFEST.txt` 对照见
  `evidence/bundle-artifact-check.json`。
- 本轮**未**正式提交、**未**发布到 GitHub（按任务要求由主 Pi 执行）；因此
  `outputs/GITHUB_URL.txt` 指向发布后的目录，匿名可访问性由主 Pi 回读确认。

## 8. 已知限制与未覆盖项（诚实清单）

| 项 | 为什么本轮没做 | 谁来做 |
|---|---|---|
| 官方 3 个固定案例的真实运行与官方评分/对照 | 题面规定由平台统一运行；不预交答案、不自造成绩 | 平台（Harbor/DeepSeek Harness） |
| 官方白板对照值 | 白板是组织方固定产物，选手不提供 | 平台 |
| 双盲性质 | 本轮 A/B 是同一材料、同一起点条件的模型内对照（对照臂为确定性复现并明示示意） | 平台六次 A/B 实测 |
| 量表在异质真实文献上的系统精度 | 只验证了 3 个自编示例（不同材料深度与设计），未做统计评测 | 后续迭代 / 平台反馈 |
| 探针的中英文词表覆盖 | 词表/正则法；非常规措辞会导致该行弃权（可见于 coverage 与复核队列） | 后续迭代：按分歧台账补词表 |
| PDF/OCR 路径 | 包内示例是文本材料；OCR 与 PDF 解析依赖宿主工具，本包不自带二进制 | 平台（`pdf-text-tool` / `ocr-tool`） |
| GitHub 匿名可访问性与发布 | 本轮明确不发布 | 主 Pi（发布脚本 + 未登录窗口回读） |
