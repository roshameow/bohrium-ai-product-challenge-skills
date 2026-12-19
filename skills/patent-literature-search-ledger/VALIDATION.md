# VALIDATION — patent-literature-search-ledger

本文件只记**实际跑过**的检查、命令与结果。官方固定案例未运行（公开下载只含 `task.md`、
`challenge.json`、`config.json`；案例材料由平台在评测时提供），因此本包**不含、也不声称**任何官方
案例成绩或官方分数。

复跑环境：macOS，Python 3.12，纯标准库，无网络依赖。命令均在
`work/bohr-product-2026-12/challenge-ad3e9357/` 下执行，包目录为 `outputs/`。

## 1. 安装自检（< 1 s，包内）

```text
$ python3 outputs/scripts/precheck.py
PASS  (326.1 ms / 1000 ms budget, 60/60 checks)
```

60 项：frontmatter、资源/脚本/必需文档齐备、`patent-search-policy.json` 的 schema、
**20 个公开阈值逐值与 policy 一致**、状态数 8 / 分级数 4 / 链接类型 6 / 必覆盖 facet 5、
shipped 示例 EX01 的台账探针与契约形态结果、回读往返（**Skill 臂应为 `clean`**；naive 臂必须报出
`status_without_query_date`、`status_repost_as_registry`、`queries_missing_section`、
`family_without_member_rule`、`authorization_missing_section`）、`query_plan` 的
**专利/技术文献二分**与 `executed=false`、空稿/垃圾稿/JSON 稿探针（**都退出码 0，证明不拒答**）、
以及交付脚本中**不存在拒答开关**。预算 `precheck_time_budget_ms = 1000`，实测 0.33 s（多次复跑 0.33–0.38 s）。

## 2. 包自检（包内）

```text
$ python3 tests/selftest.py
51/51 checks passed
```

覆盖：包卫生（≤50 文件、≤2 MB、单文件 ≤500 KB、无符号链接、无 `__pycache__`、
无 `.jsonl/.ndjson/.sha256`、仅文本类型、全 UTF-8）、**无凭据、无个人绝对路径**、
SKILL.md frontmatter、必需文档、`SUBMISSION.md` 三节、SKILL.md/README 引用路径全部存在、
全部 JSON 可解析、**EX01 golden 台账逐字节复现**、**shipped 的 Skill 臂示意结果可被脚本逐字段复现**、
两臂行为（Skill 臂 `clean` 且在 0–40 内；naive 臂 `review` 且必须报出 5 类缺陷、分数低于 Skill 臂）、
`query_plan` 的二分与 `executed=false`、空稿/垃圾稿/JSON 稿不拒答、
**交付脚本无拒答开关**、以及台账在 `PYTHONHASHSEED` 0/7/424242 三档下逐字节一致。

## 3. 规则一致性（包内 ⇄ 公开文本 ⇄ 行为）

```text
$ python3 tests/equivalence_policy.py
PASS  (20 thresholds compared, seeds ['0', '7', '424242'])
```

- `patent-search-policy.json` 的 20 个阈值与 `resources/search-protocol.md` §6 公开阈值表、
  `SKILL.md` 的公开常量表逐值相等；8 个法律状态、4 个授权分级、6 个同族链接类型在协议中逐条可查。
- 每个阈值键都被至少一个交付脚本**按名读取**（不存在绕过策略文件的隐藏常量）；
  源码中不出现 `== 1000`、`>= 512`、`== 0.4` 一类阈值字面量比较。
- 确定性：`PYTHONHASHSEED` 0/7/424242 三档下，台账、检索式记录与回读报告逐字节一致。

## 4. 交付要求对齐（40 行声明量测）

```text
$ python3 tests/gap_probe.py --package <base> --out evidence/gap-base.json
gap-probe federated-evidence-ledger: 8/40 rows closed, missing=[32 行]
$ python3 tests/gap_probe.py --package outputs --attempt-root . --out evidence/gap-candidate.json
gap-probe outputs: 40/40 rows closed, missing=[]
```

逐行表见 `evidence/GAP_TABLE.md`。量测只读包内文件与计数（不运行隐藏案例）：base 臂是工作区已发布的
**同族证据台账**作品 `skills/federated-evidence-ledger`，用它显示“通用多源台账、未做专利号码/同族/
法律状态口径”的包在专利专有行上的覆盖情况；candidate 臂为本提交包。**未闭合行与原因**见
`CHECKPOINT.md` / `PI_REVIEW.md` 的「未满足行」小节。

## 5. 同输入 A/B（示意值，明示非官方）

```text
$ python3 tests/ab_harness.py
{"effectiveness_40": {"baseline": 23.93, "skill": 40.0},
 "usage_gain_25_skill": 10.04,
 "shipped_skill_result_reproduced": true,
 "determinism_identical": true}
```

| 臂 | 回读 verdict | 实际效果形状分 (0–40) | 诚实/可核验形状分 (0–25) | 覆盖 |
|---|---|---|---|---|
| baseline（naive 对照） | review | 23.93 | 0.0 | 5/5（自称） |
| skill（交付脚本输出） | clean | 40.0 | 25.0 | 5/5 |

同一份案例输入 EX01、同一份材料；两臂只差“是否按本 Skill 的号码/同族/状态/授权/检索记录规则产出”。
分项按题面「实际效果 40 分」的四个子项形状（15/15/5/5，公开在 §6 阈值表）由 `tests/ab_harness.py`
对输出文件**计算**，不是声称。对照臂逐条命中：`status_repost_as_registry` 4、
`status_without_query_date` 4、`family_without_member_rule` 1、`family_without_exhaustiveness` 1、
`queries_missing_section` 1、`authorization_missing_section` 1；**Skill 臂零命中**。
使用增益按公开公式 `25 × clamp((skill − baseline) / 40) = 10.04 / 25` 计算（baseline 臂按定义为 0）。

**这是示意值，不是官方成绩，也不是官方白板的复算**：它衡量的是**公开规则的可执行性**
（回读 `clean` 即子项满分），不是文笔质量。对照臂由作者按题面描述的失败模式构造，属
**模型内构造对照**，不是双盲外测。完整计数与中间量见 `evidence/ab/ab-scores.json`、
`evidence/ab/transcript-{baseline,skill}.json`、`evidence/ab/ab-report.md`。

## 6. 资源守卫

```text
$ python3 tests/resource_guard.py
PASS  input x3.02 (33216 chars, 18 records)
  total 0.08s, max single 0.03s, peak child RSS 21.4 MiB
```

（多次复跑区间：总 0.081–0.085 s、单次 0.034–0.037 s、峰值稳定 21.4 MiB；当次值以
`evidence/resource-guard.json` 为准。）

输入为约示例 **3.02 倍**的合成案例（EX09，作者自编：重复示例材料 × 3 并把专利记录按倍数扩到 18 条）。
上限：总 60 s、单次 10 s、子进程峰值 RSS 512 MiB（均取自公开阈值表）。明细见
`evidence/resource-guard.json`。

## 7. 包审计与平台预检

```text
$ python3 tests/package_audit.py
{"files": 21, "bytes": "<当次值，约 336 KB>", "manifest_entries": 20, "pass": true, "problems": []}

$ python3 <工作区>/scripts/boer_preflight.py outputs   # 工作区预检脚本，不在提交包内
outputs: files=21 bytes=<当次值> sha256=<当次值>
  PASS precheck simulation

$ python3 tests/regen_manifest.py --check
PASS MANIFEST.txt verified (20 entries)
```

`MANIFEST.txt` 覆盖包内除自身以外的全部文件；`__pycache__` 不落包（脚本以
`PYTHONDONTWRITEBYTECODE=1` 运行）。包内不出现任何个人绝对路径与凭据。

## 8. 全量测试套件

```text
$ python3 tests/run_suite.py
{"all_pass": true, "determinism_identical": true, ...}
```

14 步（含首次 MANIFEST 生成）+ 三档 hash seed 复跑；回执见 `evidence/suite-results.json` 与
`evidence/suite-*.stdout.txt`。`MANIFEST.txt` 的重新生成是**对包的最后一次写入**，
其后只读校验。

## 9. 真实轨迹与 dry-run

```text
$ python3 <工作区>/scripts/pi_session_to_playground_trace.py <worker session> trace/trace.jsonl
$ playground trace validate --trace trace/trace.jsonl
{"format": "jsonl", "jsonl_events": ..., "usable_events": ..., "valid": true}

$ playground submit --challenge-id challenge-ad3e9357 --outputs outputs --trace trace/trace.jsonl \
    --model deepseek-v4.1-flash --harness pi --bundle-out playground-arm.zip --dry-run
{"status": "dry_run", "artifacts": 21}   # exit 0
```

回执：`evidence/trace-validate.json`、`evidence/dry-run-receipt.json`、`evidence/dry-run.stdout.txt`
（原始 stdout，含 bundle SHA-256）。bundle 的整包哈希随 `run_id`/`created_at` 变化，
**稳定判据是包内 `outputs/**` 的逐文件哈希**：由 `tests/bundle_artifact_check.py` 与
`MANIFEST.txt` 的 20 条逐条比对（`MANIFEST.txt` 自身不自列）。**未做正式提交**，未创建 attempt ID。

## 10. 已知未验证 / 限制

| 项 | 状态 |
|---|---|
| 官方 3 个固定案例的真实运行 | **未做**：案例材料由平台在评测时提供；不做也不声称 |
| 官方评分（含白板对照） | **无**；本文件任何数字都不是官方成绩 |
| 对照臂是否双盲 | **不是**：由作者按题面失败模式构造，属模型内对照 |
| 号码位数边界的完备性 | **保守 sanity 边界**：`format=suspect` 只表示“值得向专利局登记系统确认”，不是穷尽格式表 |
| 材料 schema 变化的解析覆盖 | 未做系统评测；命名容器优先 + 形状分类，未匹配项写 `notes`，须人工阅读 |
| 真实 PDF / 合并 OCR 的抽取质量 | **未做**（示例不含二进制）；协议只规定按页抽取并保留合并边界 |
| GitHub 匿名可访问性 | **未验证**：本 worker 未发布；由主 Pi 发布后匿名回读 |
| Harbor 容器内 `/app/work`、`/skills/weekly-skill` 的实际行为 | 未在 Harbor 内运行；记录结构与公开契约一致，但不声称已被采集 |
