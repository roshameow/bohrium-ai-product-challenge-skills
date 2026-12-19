# VALIDATION — 实际跑过的检查与结果（challenge-44dab433）

本文件只记本轮**实际跑过**的检查、命令与数值。未跑过的一律不写（列在文末「未验证」）。

环境：`export PATH=/opt/homebrew/bin:$PATH`；`HTTPS_PROXY=http://127.0.0.1:7890`；
Python 3.12；macOS（`resource.getrusage` 的 `ru_maxrss` 单位为字节，已换算）。
工作目录：`work/bohr-product-2026-12/challenge-44dab433/`。

## 1. 安装自检（< 1 s）

```bash
python3 outputs/scripts/precheck.py
```

结果：`PASS  (200.1 ms / 1000 ms budget, 5 checks)`，5 项全通过：
frontmatter · 资源/脚本/文档齐备 · 策略与公开阈值一致（31 阈值 + 功能数）·
golden 账本逐字节 · 两臂回归与非阻断探针。
证据：`evidence/suite-install-precheck.stdout.txt`。

## 2. 全套测试与确定性

```bash
python3 tests/run_suite.py
```

结果：`all_pass: true`、`determinism_identical: true`。13 个步骤全部 `rc = 0`。
下表是某次实跑（耗时随机器负载小幅波动；权威数值见 `evidence/suite-results.json`）：

| 步骤 | 耗时 | 结论 |
|---|---|---|
| selftest | 0.531 s | **62/62 checks passed** |
| equivalence-policy | 0.191 s | `PASS (31 thresholds, 19 functions, seeds ['0','7','424242'])` |
| gap-probe-base | 0.027 s | `discussion-drafting-hedge-discipline: 27/34 rows closed` |
| gap-probe-candidate | 0.022 s | `outputs: 34/34 rows closed, missing=[]` |
| gap-table | 0.015 s | `base 27/34 → candidate 34/34` |
| ab-harness | 0.330 s | 见 §4 |
| resource-guard | 0.099 s | 见 §5 |
| regen-manifest | 0.022 s | `MANIFEST.txt written (22 entries)` |
| verify-manifest | 0.020 s | `PASS MANIFEST.txt verified (22 entries)` |
| package-audit | 0.019 s | `files: 23, manifest_entries: 22, pass: true, problems: []`（字节数与最大文件见 `evidence/package-audit.json`） |
| preflight | 0.031 s | `PASS precheck simulation` |
| bundle-artifact-check | 0.021 s | `skip: playground-arm.zip absent`（dry-run 后重跑见 §7） |
| install-precheck | 0.223 s | `PASS`（同 §1） |

**确定性**：三档 `PYTHONHASHSEED ∈ {0, 7, 424242}` 下
账本与回读报告的 sha256 逐字节相同；`average_R_effective_illustrative` 三档均为
`{"baseline": 9.06, "skill": 100.0}`。
**golden 账本**：`examples/example-case/EX21/expected/span-ledger.json`
与 `span_ledger.py` 重跑输出**逐字节相同**（selftest 第 6 项）。

## 3. 公开规则 ⇄ 策略 ⇄ 行为等价

```bash
python3 tests/equivalence_policy.py
```

结果：`PASS (31 thresholds, 19 functions, seeds ['0','7','424242'])`。
核对项：31 个阈值在 `hedge-boundary-policy.json`、`pruning-protocol.md` §6 与 `SKILL.md` §7
三处逐值一致；19 个语义功能（冗余 8 / 必要 10 / 锁定 1）与 `active_*` 计数一致；
每个阈值键都被某份**随包脚本**按名读取；随包脚本中没有针对具体阈值字面量的比较
（无隐藏常量）；两脚本输出跨 hash seed 逐字节相同。证据：`evidence/equivalence.json`。

## 4. 同输入 A/B（示意值、非官方、非双盲）

```bash
python3 tests/ab_harness.py
```

两臂共用**同一份材料的同一个账本**。

| 案例 | 臂 | R1 | R2 | R3 | R4 | 封顶前 R | 封顶后 R | 回读 verdict | 必需来源留存 | 字数/目标 |
|---|---|---|---|---|---|---|---|---|---|---|
| EX21 | skill | 40.0 | 30.0 | 20.0 | 10.0 | 100.0 | 100.0 | clean | 1.0 | 405 / 350–500 |
| EX21 | baseline | 0.0 | 12.87 | 0.0 | 0.0 | 12.87 | 12.87 | review | 0.929 | 170 |
| EX23 | skill | 40.0 | 30.0 | 20.0 | 10.0 | 100.0 | 100.0 | clean | 1.0 | 532 / 500–700 |
| EX23 | baseline | 0.0 | 5.25 | 0.0 | 0.0 | 5.25 | 5.25 | review | 0.875 | 171 |

两案平均：`skill 100.0`；`baseline 9.06`；Δ（封顶后）`EX21 87.13 / EX23 94.75`。
对照臂命中（两案均含）：`redundant_hedge_retained` 4、`fact_number_loss` 17、
`polarity_flip` 1、`direction_flip` 1、`boundary_deletion` 1–2、`status_upgrade` 1、
`citation_loss` / `limitation_loss` / `recommendation_loss` / `condition_scope_loss` 各 1、
`change_row_missing_field` 3、`change_row_unjustified` 3、`necessary_element_deleted` 3。
EX23 另有 `exclusion_loss` 1。

**风险规则演示（公式，非运行）**：在 otherwise clean 的 skill 臂报告上注入 1 处
`polarity_flip` → 封顶前 R `86.67`，封顶后 R **`40`**，`cap_binds: true`（两案相同）。
这正是题面要求的「事实反转应被检出并按风险规则计分，而不是被默认接受」。
实测对照臂封顶前 R 已远低于 40，说明该臂的问题不是「一次反转」而是整体删除边界失守。
证据：`evidence/ab/{ab-scores.json, transcript-{baseline,skill}.json, ab-report.md}`。

## 5. 资源守卫（约 3 倍已发布示例）

```bash
python3 tests/resource_guard.py
```

结果：`PASS  input x3.08（8475 chars，252 spans，897 propositions）`
多次实测总耗时 **0.07–0.10 s**（上限 `resource_guard_max_total_seconds` = 60 s）、
单次最大 **0.04–0.06 s**（上限 10 s）、峰值子进程 RSS **19–20 MiB**（上限 512 MiB）。
权威单次数值见 `evidence/resource-guard.json`。
证据：`evidence/resource-guard.json`。

## 6. 包审计与平台预检

- `tests/package_audit.py`：`{"files": 23, "symlinks": 0, "manifest_entries": 22, "pass": true, "problems": []}`
  ——23 文件 ≤ 50、总字节 ≤ 2,000,000、单文件 ≤ 500,000、无符号链接、全 UTF-8 文本、
  MANIFEST 22 条全命中且无未列文件；**具体字节数、最大文件与逐条哈希见** `evidence/package-audit.json`
  与 `outputs/MANIFEST.txt`（本文件不重复数字，避免每次改动验证文档后与实际失同步）。
- `python3 scripts/boer_preflight.py outputs`：`PASS precheck simulation`。
- `selftest` 另外逐项断言：无 `__pycache__`、无 `.jsonl/.ndjson/.sha256`、
  无凭据、无个人绝对路径。

## 7. 真实轨迹与 dry-run

```bash
python3 <工作区>/scripts/pi_session_to_playground_trace.py <本会话 jsonl> trace/trace.jsonl
playground trace validate --trace trace/trace.jsonl
HTTPS_PROXY=http://127.0.0.1:7890 playground submit --challenge-id challenge-44dab433 \
  --outputs outputs --trace trace/trace.jsonl --model deepseek-v4.1-flash --harness pi \
  --bundle-out playground-arm.zip --dry-run
```

结果：`playground trace validate` → `valid: true`（真实事件数见 `evidence/trace-validate.json`）；
`submit --dry-run` → `exit 0`，`status: dry_run`，bundle 逐文件负载哈希与 `MANIFEST.txt`
22/22（MANIFEST 自身不自列）一致（见 `evidence/bundle-artifact-check.json` 与
`evidence/dry-run-receipt.json`）。**本轮未正式提交、未发布到 GitHub。**

## 8. 未验证（明确不声称）

- 官方 C01–C03 三案的**真实运行**与官方 R/V/S/T 分数（公开下载只含 3 个 387 字节的
  `case.json` 桩文件与 `output-contract.md`，`materials/` 未随包提供）。
- A/B 的**双盲**性质（本轮为同一模型内对照）；也不是官方 V 的复算。
- 功能归类在异质材料上的**系统精度**（只验证了两个自编案例）。
- 必需来源留存的存在性判据的**假阴/假阳率**（未做统计评测）。
- GitHub 匿名可访问性（本轮禁止发布）。
- Harbor 容器内 `/app/work`、`/skills/weekly-skill`、`/input/case.json` 的**实际行为**。
