# VALIDATION — discussion-drafting-hedge-prevention

本文件只记**实际跑过**的检查、命令与结果。官方 C01–C03 未运行（公开下载只含案例
`input.json`、`common/task-instruction.txt` 与 `common/output-requirements.md`，
`materials/` 未随包提供），因此本包不含、也不声称任何官方案例成绩或官方分数。

复跑环境：macOS（MacBook），Python 3.12.7，纯标准库，无网络。命令均在
`work/bohr-product-2026-12/challenge-b54a152b/` 下执行，包目录为 `outputs/`。

## 1. 安装自检（< 1 s，包内）

```text
$ python3 outputs/scripts/precheck.py
PASS  (0.2 s / 1000 ms budget, 5 checks)
  ok   SKILL.md frontmatter
  ok   resources, scripts and required documents present
  ok   policy schema, statuses and published thresholds
  ok   ledger probe on shipped example
  ok   draft_check round trip and advisory probes
```

5 项：frontmatter（`name` 合法、`description` 可被宿主发现）、资源/脚本/必需文档齐备、
`hedge-policy.json` 的 schema 与**状态数 7**及**公开阈值表逐值一致**、
shipped 示例 EX01 的账本探针、以及回读往返（clean 臂判 `clean`；人造回归稿必须报出
`question_as_defect`、`unlicensed_number`、`redundant_defensive_hedge` 三条）
外加**空稿/垃圾稿/JSON 稿探针**（三者都退出码 0，证明脚本不因输入无效而拒答）。
预算 `thresholds.precheck_time_budget_ms = 1000`，实测约 0.20 s。

## 2. 包自检（包内）

```text
$ python3 tests/selftest.py
48/48 checks passed
```

覆盖：包卫生（≤50 文件、≤2 MB、单文件 ≤500 KB、无符号链接、无 `__pycache__`、
无 `.jsonl/.ndjson/.sha256`、仅文本类型、全 UTF-8）、**无凭据、无个人绝对路径**、
SKILL.md frontmatter、必需文档（`SKILL.md` / `README.md` / `SUBMISSION.md` /
`VALIDATION.md` / `GITHUB_URL.txt` / `MANIFEST.txt`）、`SUBMISSION.md` 三节、
SKILL.md/README 里引用的资源路径全部存在、全部 JSON 可解析、
**EX01 golden 账本逐字节复现**、示例两臂的行为（skill 臂 `clean` 且在字数区间；
baseline 臂 `review` 且必须报出 `question_as_defect` / `redundant_defensive_hedge` /
`unlicensed_number`）、空稿/垃圾稿/JSON 稿不拒答、**交付脚本里不存在拒答开关**
（`--strict` / `fail-closed` / `reject_input` / `sys.exit(1)` 均未出现）、
以及账本在 `PYTHONHASHSEED` 0/7/424242 三档下逐字节一致。

## 3. 规则一致性（包内 ⇄ 公开文本 ⇄ 行为）

```text
$ python3 tests/equivalence_policy.py
PASS  (18 thresholds compared, seeds ['0', '7', '424242'])
```

- `hedge-policy.json` 的 18 个阈值与 `drafting-protocol.md` §6 公开阈值表、
  `SKILL.md` §7 表逐值相等；七类状态在协议 licence 矩阵中逐条可查。
- 每个阈值键都被至少一个交付脚本**按名读取**（不存在绕过策略文件的隐藏常量）；
  源码中不出现 `== 1000`、`== 0.6`、`== 512`、`== 0.25` 一类阈值字面量比较。
- 确定性：`PYTHONHASHSEED` 0/7/424242 三档下，账本与回读报告逐字节一致；
  两次重复运行与 `examples/example-case/EX01/expected/ledger.json` 完全一致。

## 4. 交付要求对齐（34 行声明量测）

```text
$ python3 tests/gap_probe.py --package <base> --out evidence/gap-base.json
gap-probe ai-writing-revision: 6/34 rows closed, missing=[... 28 行 ...]
$ python3 tests/gap_probe.py --package outputs --attempt-root . --out evidence/gap-candidate.json
gap-probe outputs: 34/34 rows closed, missing=[]
```

逐行表见 `evidence/GAP_TABLE.md`。量测只读包内文件与计数（不运行隐藏案例）：
base 臂是工作区已发布的**改写侧**姊妹作品 `skills/ai-writing-revision`，用它显示
「只做改稿、不声明起草预防」的包在起草侧行上的覆盖情况；candidate 臂为本提交包。
**未闭合行与原因**在 CHECKPOINT / PI_REVIEW 的「未满足行」小节中逐条说明。

## 5. 同输入 A/B（示意值，明示非官方）

```text
$ python3 tests/ab_harness.py
{"average_R_total_illustrative": {"baseline": 30.93, "skill": 100.0},
 "delta_total": {"EX01": 68.0, "EX03": 70.14}, "determinism_identical": true}
```

| 案例 | 臂 | R1 | R2 | R3 | R4 | 合计 | verdict | 字数/目标 |
|---|---|---|---|---|---|---|---|---|
| EX01 | baseline | 0.0 | 27.0 | 0.0 | 5.0 | 32.0 | review | 282 / 350–500 |
| EX01 | skill | 40.0 | 30.0 | 20.0 | 10.0 | 100.0 | clean | 367 / 350–500 |
| EX03 | baseline | 0.0 | 24.86 | 0.0 | 5.0 | 29.86 | review | 214 / 500–700 |
| EX03 | skill | 40.0 | 30.0 | 20.0 | 10.0 | 100.0 | clean | 509 / 500–700 |

同一份材料的**同一个账本**、同一批案例；两臂只差"是否应用本 Skill 的账本与三问判定"。
分项按题面 R1/R2/R3/R4 = 40/30/20/10 的权重形状由 `tests/ab_harness.py` 对文件计算。
对照臂的逐条命中共 `redundant_defensive_hedge` 9（EX01）/ 7（EX03）、
`hedge_stacking` 3 / 1、`question_as_defect` 1 / 1、`unlicensed_number` 1 / 1，
EX03 另有 4 类必须保留项缺失；Skill 臂两案零命中。

**这是示意值，不是官方成绩，也不是官方 V 的复算**（V 需要组织方六对真实 A/B）。
Skill 臂满分反映的是**规则合规**（回读 clean 即分项满分），不是文笔质量；
对照臂由同一模型在"不建账本、不应用本 Skill 规则"的条件下写就，属**模型内对照**，
不是双盲外测。完整计数与覆盖率见 `evidence/ab/ab-scores.json`、
`evidence/ab/transcript-{baseline,skill}.json`、`evidence/ab/ab-report.md`。

## 6. 资源守卫

```text
$ python3 tests/resource_guard.py
PASS  input x3.07 (15537 chars, 363 items)
  total 1.15–1.20 s, max single 1.11–1.16 s, peak child RSS 17.7–18.2 MiB（多次复跑区间）
```

输入为约示例 **3.07 倍**的合成案例（EX99，作者自编），正文为示例正文的 2 倍拼接。
上限：总 60 s、单次 10 s、子进程峰值 RSS 512 MiB（均取自公开阈值表）。
明细与当次实测值见 `evidence/resource-guard.json`。

## 7. 包审计与平台预检

```text
$ python3 tests/package_audit.py
{"files": 25, "bytes": "<当次值，约 167 KB>", "manifest_entries": 24, "pass": true, "problems": []}

$ python3 <工作区>/scripts/boer_preflight.py outputs   # 工作区预检脚本，不在提交包内
outputs: files=25 bytes=<当次值> sha256=<当次值>
  PASS precheck simulation

$ cd outputs && shasum -a 256 -c MANIFEST.txt
```

`MANIFEST.txt` 覆盖包内除自身以外的全部文件；`__pycache__` 不落包（脚本以
`PYTHONDONTWRITEBYTECODE=1` 运行）。包内不出现任何个人绝对路径与凭据。

## 8. 真实轨迹与 dry-run

```text
$ python3 <工作区>/scripts/pi_session_to_playground_trace.py <worker session> trace/trace.jsonl
$ playground trace validate --trace trace/trace.jsonl
{"format": "jsonl", "jsonl_events": ..., "usable_events": ..., "valid": true}

$ playground submit --challenge-id challenge-b54a152b --outputs outputs --trace trace/trace.jsonl \
    --model deepseek-v4.1-flash --harness pi --bundle-out playground-arm.zip --dry-run
{"status": "dry_run", "artifacts": 25}   # exit 0（bundle 约 2.17 MB）
```

**注意 bundle 的 SHA-256 会随运行而变**：ARM bundle 内嵌本次 `run_id` 与 `created_at`
（`submission.json`、`characterization.json`），因此整包哈希每次 dry-run 都不同。
**稳定且可比的是包内 `outputs/**` 的逐文件哈希**：`submission.json` 的 `artifacts[].sha256`
与 `outputs/MANIFEST.txt` 的 24 条逐条一致（见 `evidence/bundle-artifact-check.json`）。
判据应以逐文件负载哈希为准，而不是整包 zip 哈希。`tests/bundle_artifact_check.py` 已核验
`submission.json` 的负载哈希与 `outputs/MANIFEST.txt` 的 24 条逐条一致（`MANIFEST.txt` 不自列，
另行用 `tests/regen_manifest.py --check` 校验），结果见 `evidence/bundle-artifact-check.json`。

回执：`trace/trace.jsonl`（111 行，1 user + 110 assistant）、`evidence/trace-validate.json`、`evidence/dry-run-receipt.json`、
`evidence/dry-run.stdout.txt`（原始 stdout，含 bundle SHA-256）。
**未做正式提交**，未创建 attempt ID。

## 9. 全量测试套件

```text
$ python3 tests/run_suite.py
{"all_pass": true, "determinism_identical": true, ...}
```

13 步 + 三档 hash seed 复跑；回执见 `evidence/suite-results.json` 与
`evidence/suite-*.stdout.txt`。

## 10. 已知未验证 / 限制

| 项 | 状态 |
|---|---|
| 官方 C01–C03 真实运行 | **未做**：`materials/` 未随公开下载提供；不做也不声称 |
| 官方 R / V / S / T 分数 | **无**；本文件任何数字都不是官方成绩 |
| 对照臂是否双盲 | **不是**：两臂由同一模型在同一会话写出，对照臂为"不应用规则"条件 |
| 账本状态归类在异常材料上的精度 | 未做系统评测；不常见 Markdown / 特殊字段只写 `notes`，须人工阅读 |
| 回读脚本在极端改写下的召回 | 未做；归属用字符二元组 + 数字匹配，漏报时 `review`/`clean` 都只是提示 |
| 字数口径（CJK vs 含数字总字符） | 只按 CJK 报告，且题面明确字数是编辑目标，不构成拒答 |
| GitHub 匿名可访问性 | **未验证**：本 worker 未发布；发布由主 Pi 执行 |
| Harbor 环境中的真实 `/app/work` 行为 | 未在 Harbor 内运行；记录结构与公开契约一致，但不声称已被采集 |
