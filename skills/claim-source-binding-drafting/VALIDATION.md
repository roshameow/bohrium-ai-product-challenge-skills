# VALIDATION — actual runs, actual numbers

本文记录**实跑**的检查、命令与结果。所有数字都由下面命令在本工作区现场产出并落盘在
`evidence/`；没有第三方复算，也没有任何官方案例成绩。

## 1. 安装自检（< 1 s）

```bash
python3 -B outputs/scripts/precheck.py --json
```

`evidence/precheck.json`（`evidence/suite-install-precheck.stdout.txt`）：

`verdict: PASS`、`checks: 6`、`problems: []`、`elapsed_ms` ≈ 282 ms（预算 1000 ms）。
精确值随机器负载小幅浮动，以 `evidence/precheck.json` 的记录为准。

6 项检查：SKILL.md frontmatter；资源/脚本/文档齐备；policy schema + 7 状态 + 公开阈值表；
模板注册表；EX01 账本探针；`draft_check` 往返（clean / regressed / empty / garbage 四个探针）。

## 2. 包内行为自检（确定性）

```bash
python3 -B outputs/scripts/self_test.py --json
```

`evidence/self-test.json`：**PASS，59/59 checks passed**，覆盖：

| 组 | 内容 |
|---|---|
| 卫生 | ≤50 文件、≤2 MB、单文件 ≤500 KB、无符号链接、无 `__pycache__`/`.pyc`、无 `.jsonl/.ndjson/.sha256`、全 UTF-8、无绝对用户路径 |
| 文件与入口 | 11 个必需文件存在；frontmatter 合法；name 为 lowercase-hyphen |
| 常量 | schema、7 状态、4 绑定判定、4 弃权档、严重度矩阵覆盖所有被判定的 finding type、模板 5 个 |
| 执行=公开 | 代码里用到的每个 `thresholds` key 都出现在单一常量源里 |
| 无闸门 | 交付脚本不含闸门/拒答词；不含退出码 helper 调用 |
| golden | EX01 账本与 `expected/ledger.json` **逐字节一致** |
| 确定性 | 三个 `PYTHONHASHSEED`（0 / 7 / 424242）下回读报告逐字节一致 |
| 行为 | skill 臂 `clean`；baseline 臂命中 7 类规则；空稿/垃圾稿/JSON 稿均不拒答并 exit 0；缺 case 文件仍写账本 |
| 数值探针 | N01 三数不一致、N02 分组求和、N03 单位对、N05 区间含点估计、N07 图表编号 |
| 引用探针 | 引用错配命中；无文献条目时按 `A2` 弃权 |
| 弃权 | EX02 账本记录「声明但未提供」材料（`A1_material_absent`） |
| 模板 | EX01 skill 臂章节覆盖 1.0、声明覆盖 1.0 |
| MANIFEST | 列出除自身外的每个随包文件 |

## 3. 公开规则 == 执行规则

```bash
python3 -B tests/equivalence_policy.py
```

`PASS  (34 thresholds compared, published tables 34/34 rows, seeds ['0', '7', '424242'])`

逐值比较 `resources/binding-policy.json` 的 `thresholds` ⇄ `SKILL.md` §7 表 ⇄
`resources/writing-protocol.md` §7 表；并断言账本构建在三档 hash seed 下逐字节一致。

## 4. 同输入 A/B（示意值，非官方）

```bash
python3 -B outputs/scripts/ab_harness.py --out evidence/ab --json
```

| 案例 | 臂 | D1(40) | D2(30) | D3(20) | D4(10) | 合计 | 回读 |
|---|---|---|---|---|---|---|---|
| EX01 | baseline | 20.1216 | 25.50 | 0.00 | 10.00 | **55.6216** | review |
| EX01 | skill | 39.5152 | 30.00 | 20.00 | 10.00 | **99.5152** | clean |
| EX02 | baseline | 24.2464 | 30.00 | 0.00 | 10.00 | **64.2464** | review |
| EX02 | skill | 38.7696 | 30.00 | 20.00 | 10.00 | **98.7696** | clean |

两案平均：baseline **59.934**；skill **99.1424**；Δ **39.2084**（`evidence/ab/ab-scores.json`）。
三档 hash seed 复跑平均分完全一致（`evidence/suite-results.json` 的 `determinism`）。

对照臂的实际回读计数（不是估计）：

- EX01 baseline：`unlicensed_number` 1、`overclaim` 4、`citation_unbound` 1、`missing_premise` 1、
  `missing_section` 6、`missing_declaration` 2、`unsupported_claim` 1 → `manuscript_verdict=unsound`，
  `finding_index=54`。
- EX02 baseline：`unlicensed_number` 1、`pending_recheck` 1、`overclaim` 1、`missing_premise` 1、
  `missing_section` 8、`missing_declaration` 3 → `major_revision`，`finding_index=42`。

**这些分数与计数都是示意值**：材料是作者自编合成案例；对照是**模型内对照**（同一模型在
「不建账本」与「建账本 + 三问判定」两种条件下写稿），不是双盲外测，也不代表任何官方评测。

## 5. 资源守卫（约 3× 随包示例）

```bash
python3 -B outputs/scripts/resource_guard.py --json
```

`evidence/resource-guard.json`：**PASS**

| 项 | 值 | 公开限值 |
|---|---|---|
| 输入倍数 | **3.04×** 随包示例材料 | `resource_guard_input_multiple = 3` |
| 总时长（5 个脚本） | **≈ 0.21 s** | `resource_guard_max_total_seconds = 60` |
| 单脚本最长 | ≈ 0.07 s | `resource_guard_max_single_seconds = 10` |
| 峰值子进程 RSS | **≈ 19.3 MiB** | `resource_guard_max_child_rss_mib = 512` |
| 退出码 | 5/5 为 0 | 脚本恒 exit 0 |

覆盖脚本：`build_ledger` / `draft_check` / `citation_check` / `numeric_units` / `section_matrix`。

## 6. 交付行对齐（gap table）

```bash
python3 -B tests/gap_probe.py --package outputs --attempt-root . --out evidence/gap-candidate.json
python3 -B tests/gap_table.py
```

`evidence/GAP_TABLE.md`：base **17/48** → candidate **48/48**（未闭合 0）。
量测只读包内文件、计数与已落盘证据，不运行隐藏案例、不声称案例成绩。

## 7. 包体、平台预检与 MANIFEST

```bash
python3 -B tests/regen_manifest.py            # 对包的最后一次写入
python3 -B tests/regen_manifest.py --check
python3 -B tests/package_audit.py
python3 -B ~/boer/scripts/boer_preflight.py outputs
```

- `evidence/package-audit.json`：`pass: true`，41 文件、40 条 MANIFEST、无符号链接、无绝对用户路径；
  文件数/总字节/单文件最大值见该文件的最新一次测量。
- `evidence/suite-preflight.stdout.txt`：`PASS precheck simulation`（boer 预检，exit 0）。
- `evidence/suite-verify-manifest.stdout.txt`：`PASS MANIFEST.txt verified (40 entries)`。

## 8. 全量套件

```bash
python3 -B tests/run_suite.py
```

`evidence/suite-results.json`：13 步 **全部 ok**，`all_pass: true`，`determinism_identical: true`。
步骤：selftest / equivalence-policy / install-precheck / ab-harness / resource-guard /
gap-probe-base / gap-probe-candidate / gap-table / regen-manifest / verify-manifest /
package-audit / preflight / bundle-artifact-check。

## 9. 真实轨迹与 dry-run

```bash
python3 ~/boer/scripts/pi_session_to_playground_trace.py <真实 Pi 会话> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
```

`evidence/trace-validate.json`：**121 events，121 usable，`valid: true`**（真实 Pi 会话导出，不伪造）。

```bash
HTTPS_PROXY=http://127.0.0.1:7890 playground submit --challenge-id challenge-308a6fdc \
  --outputs outputs --trace trace/trace.jsonl --model deepseek-v4.1-flash --harness pi \
  --bundle-out playground-arm.zip --dry-run
```

`evidence/dry-run-receipt.json`：**exit 0**，`status: dry_run`，41 artifacts；
整包字节数与哈希随 run_id 变，精确值见该回执；**逐文件负载哈希**才是稳定判据。
`evidence/bundle-artifact-check.json`：**PASS**，bundle 内 40/40 个文件的 SHA-256 与
`MANIFEST.txt` 一致（`MANIFEST.txt` 自身由 `regen_manifest.py --check` 单独验证）。

**本轮未创建任何 attempt**：只跑 `--dry-run`，不消耗提交次数。

## 10. 已知限制与未验证项（诚实清单）

| 项 | 状态 | 说明 |
|---|---|---|
| 组织方 3 个固定案例的真实表现 | **未运行** | 公开下载只含 `resources/` 接口示例；不编造案例答案、不声称成绩 |
| 官方对照（基础 Agent / Skill Agent 白板） | **未生成** | 题面规定由平台提供或生成；选手不另交隐藏测试或白板 |
| 三案例 × 三重复的官方运行记录 | **未生成** | 由平台采集；本包只把运行侧记录留在 `/app/work/` 并由 MANIFEST 提供哈希口径 |
| A/B 是否为双盲 | **否** | 模型内对照（同一模型两种写作条件），已在 3 处标注为示意值 |
| A/B 两臂字数是否对齐 | **否** | 交付形态一致（同模板、同引用格式、同工具、同账本），但对照臂只有 226 字（EX01）对目标 700–900 字；对照臂字数不足本身就是覆盖不全的表现，但严格意义上两臂未按同一字数范围匹配——这是本工作区本轮唯一已知的不公平因素 |
| GitHub 匿名可访问性 | **未验证** | 本轮被明确禁止发布；由主 Pi 发布后匿名回读 |
| 正式提交 | **未执行** | 本轮被明确禁止；仅验证 `--dry-run` exit 0 |
| 探针的语言覆盖 | 中英文 | 非常规措辞会让该行弃权（诚实输出，见 `coverage` 与 `abstain_grade`） |
| `citation_check` 的语义支持判定 | 代理指标 | 用词元重叠 + 归属线索做代理；无法判断时标 `unverifiable` 而不硬判 |
| 可渲染预览（Office/幻灯片/图） | 不适用 | 本 Skill 交付的是文本章节稿；若宿主需要预览，规则写在 SKILL.md §10 |
