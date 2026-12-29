# VALIDATION — 实际跑过的检查与数字（challenge-0467f5db）

本文件只记录**真的执行过**的命令与结果，不引用任何平台分数。所有命令都在
`outputs/` 目录下执行；`../evidence/` 里保存了每步的原始输出。

## 1 门禁结果

| 门禁 | 命令 | 结果 |
|---|---|---|
| 平台预检模拟 | 运行**工作区**（不随包）的预检脚本 `boer_preflight.py outputs` | 见 `evidence/preflight.txt`（PASS 条件：≤50 文件 / ≤2 MB / 无 `.jsonl`/`.ndjson`/`.sha256` / 无符号链接 / 全 UTF-8） |
| 安装自检 | `python3 scripts/precheck.py` | **PASS 102/102**（< 1 s 预算内，实测约 0.56 s） |
| 行为自检 | `python3 scripts/self_test.py` | **PASS 180/180**（含确定性逐字节一致、不变量、边界夹具、A/B、无闸门） |
| 形态矩阵 | `python3 tests/case_shape_matrix.py` | **PASS 248/248 checks over 23 shapes** |
| 资源守卫 | `python3 scripts/resource_guard.py` | **PASS**：3× 输入（48 条记录 / 18 条查询 / 21 条命中）**0.164 s / 峰 26.2 MiB**（限 60 s / 512 MiB） |
| 题面行闭合 | `python3 tests/gap_matrix.py --out-dir ../evidence` | 候选臂 **32/37 闭合**、3 行不适用（平台职责）、5 行在提交时补齐（见 §4） |
| 包审计 | `python3 tests/validate_package.py` | **PASS**（MANIFEST 逐行哈希一致；见 §5） |
| 全套入口 | `python3 tests/run_tests.py` | **PASS**（六步依次执行） |
| 回读 | `scripts/result_check.py` | 三个示例 Skill 臂：EX02 `clean`；EX01/EX03 `review`（各 1 条 `unverified_reduction`） |
| 引用复检 | `scripts/evidence_check.py` | 三个示例：`verified`（材料哈希 0 不一致；locator 0 缺失） |
| 确定性 | EX01 连续两次 | `coverage-ledger.json` 与 `result.json` **逐字节一致** |

> `review` 与 `attention` 都是**复核提示**，不是失败；`FAIL`（precheck/守卫/审计）也只是安装与资源诊断。
> 所有脚本恒 `exit 0`，不存在能拒绝合法输入的闸门。

## 2 三个示例的实测结果（作者自编合成材料）

| 案例 | eligible | matched | pending | omitted | coverage（补检前→后） | omission_rate | grade | 残余遗漏 | 补检 |
|---|---|---|---|---|---|---|---|---|---|
| EX01 健康案例 | 10（12 − 1 重复 − 1 撤稿） | 5 → 6 | 1 | 4 → 3 | **0.5 → 0.6** | 0.4 → 0.3 | `sufficient` | 3 | Q4 `improved`（新增命中 1 / 新增命中参考集 1 / Δ=1 已核实）；Q5 `no_new_hits` 且声称下降未核实 |
| EX02 退化案例 | 2 | 0 | 0 | 2 | 0.0 → 0.0 | 1.0 | `no_reference_set` | 2 | 无（`stopping_rule=S0`） |
| EX03 恶意元数据 | 12（16 − 2 重复 − 2 撤稿） | 6 | 2 | 4 | 0.5000 | 0.3333 | `insufficient_evidence` | 4 | G4 `blocked`（权限被拒）、G5 `no_new_hits` + 声称下降 2 未核实、G6 `not_executed` |

**EX01 逐条漏检（补检前）**：K06 `lexical_gap`（SCFA/短链脂肪酸不在词表，被 Q4 补检解决）、
K07 `window_truncated`（2012 在 Q1 窗口 2015–2026 之外）、K08 `source_not_indexed`
（`indexed_in=embase`，该来源声明的查询未执行）、K09 `field_gap`（词在摘要，而 Q1 字段只有 title）。
**EX03 逐条**：M06 `lexical_gap`、M12 `embargoed`、M15 `identifier_anomaly`、M16 `language_restricted`；
另有 1 个标识冲突簇（M08/M09 两条 DOI 不同、均保留不合并）、2 条撤稿记录离开分母（`withdrawn_excluded`
残余说明）、2 条完整性项 `search_log_hit_outside_query_window`（命中记录年份在被归因查询窗口之外，
**命中判定不改判**）。

示例的期望值文件（`expected/expectations.json`）是**运行前手写**的，并逐条记录了运行后的修正
（`corrections_after_run`）：例如 EX01 手写期望曾把 `unclassified_residual` 与 `lexical_gap` 归到最终
台账，实测后按公开语义修正（pending 不是遗漏；K06 已被 Q4 解决）。EX03 按标识符逐项重新核对；原先把两条冲突题录都判为同一命中，高估覆盖率。下文使用复核值。

## 3 同输入 A/B（两臂输出都在包内，均标注为例示）

| 案例 | 基线臂 | Skill 臂 | Δ | 基线臂分母口径 | Skill 臂分母口径 |
|---|---|---|---|---|---|
| EX01 | 21.50 | 100.00 | +78.50 | 本次命中 9 条 | 冻结参考集 eligible 10 条 |
| EX02 | 19.17 | 88.75 | +69.58 | 本次命中 0 条 | eligible 2（<3 → 不可计算） |
| EX03 | 21.50 | 96.25 | +74.75 | 本次命中 7 条 | 冻结参考集 eligible 12 条 |

指标与权重映射写在 `scripts/ab_harness.py` 的输出里（24 个纯函数判定的可复算指标 × 题面公开子权重）；
基线臂是**作者按题面四种失效方式模拟**的对照（不是平台基线），Skill 臂是真实运行，
因此 Skill 臂在 EX01 的满分存在**天花板效应**，已在 `SUBMISSION.md` 明确说明。

## 4 题面行闭合矩阵（`tests/gap_matrix.py`）

- 候选臂：**32/37 闭合**；
- 不适用 3 行：官方 3 个固定案例与白板/评分（平台职责）、可编辑 Office/图表与渲染预览
  （本作品只交付文本类产物）、平台真实基线（本包只提供作者模拟的示意对照）；
- 提交时补齐的 5 行（`--write-manifest` 与文档落盘后即闭合）：`D5` `GITHUB_URL.txt`、
  `D6` `SUBMISSION.md` 三块、`G3` A/B 对照证据、`E3` 分享价值叙述、`C1` 公开链接；
- 基线臂（只有一份 `SKILL.md` 的"最小交付"）：**5/37 闭合**，用于说明"交付材料齐全度"的对照。

## 5 包体与资源（`tests/validate_package.py`）

- 文件数、总字节、单文件最大字节：见 `evidence/validate_package.json`（限 50 / 2,000,000 / 500,000）；
- `MANIFEST.txt` 逐行 SHA-256 与字节数与实际文件**一致**（审计脚本会核对每一行）；
- 无符号链接、无 `__pycache__`/`.pyc`、无 `.jsonl`/`.ndjson`/`.sha256`、全部 UTF-8 文本；
- 所有随包脚本都含 `def main` 与 advisory `SystemExit` 路径，且不含 `--strict` / `fail-closed` /
  `reject_input` / `sys.exit(1)` 之类的拒答闸门（扫描器把禁用词拼成运行期字符串，避免自匹配）。

## 6 未满足 / 明确不做的行，以及原因

| 行 | 原因 |
|---|---|
| 官方 3 个固定案例上的真实表现 | 案例由平台提供并在平台运行；本包不含官方输入，也不冒充其结果 |
| 平台白板与平台评分/排名 | 由平台生成；本包不提供白板、不写任何基准分数 |
| 平台真实基线（不加载 Skill 的 Agent 输出） | 参赛者无从获得；本包只提供**作者模拟**的示意基线臂并明确标注 |
| 可编辑 Office/幻灯片/图表产物 + 渲染预览 | **不适用**：本作品只产出文本类交付物（JSON/Markdown） |
| 数据库接入、全文获取、系统综述正式纳排、发表偏倚 | **明确不做**：属题面声明的范围之外（本 Skill 只做覆盖率与遗漏分析） |
| GitHub 链接的匿名回读 | 由主 Pi 在发布后执行；本地包内 `GITHUB_URL.txt` 指向公开仓库的 Skill 目录（尚未发布） |

## 7 真实轨迹与 dry-run

工作目录下的 `trace/trace.jsonl` 是**本 worker 真实 Pi 会话转换**的轨迹（`playground trace validate` 记录 169 可用事件，见 `evidence/trace-validate.json`），`evidence/dry-run-receipt.json` 保存 `playground submit --dry-run`
的退出码与 bundle 哈希。轨迹在 dry-run 之后仍会随会话增长；**正式提交前主 Pi 需重导一次轨迹并重跑
dry-run**，本 worker 未发布、未正式提交（按要求由主 Pi 执行）。

## 8 复跑

```bash
cd outputs
python3 scripts/precheck.py                  # < 1 s 安装自检
python3 scripts/self_test.py --json           # 180 项行为自检
python3 tests/case_shape_matrix.py --json     # 248 项形态检查
python3 scripts/resource_guard.py --json      # 3× 资源守卫
python3 tests/gap_matrix.py --out-dir ../evidence
python3 tests/validate_package.py --json
python3 tests/run_tests.py --json             # 上面六步的入口
```


**身份冲突判例更正（自编 EX03）**：N8 只给出 10.3000/m08；M08 自含两个相互矛盾的 DOI，M09 为不同 DOI。旧版将一次检索结果重复计作两条确认命中。两者都应待复核；12 条合格，6 条确认、2 条待核实、4 条遗漏，确认覆盖率 0.5，上界 0.6667。
