# search-coverage-omission-ledger — 安装、调用与限制

一个可被 Agent 调用的 Skill：用**独立于本次命中的冻结参考集**核对检索覆盖，把每一条漏检写成可操作的
原因，并核实补检之后遗漏是否真的下降。产出可在第二位复核者手里复算的 `coverage-ledger.json` 与
契约形态的 `result.json`。

## 1 安装

```bash
# 平台把本目录装到 /skills/weekly-skill/（平台按 SKILL.md frontmatter 加载）
ls /skills/weekly-skill/SKILL.md

# 依赖：仅 Python 3.9+ 标准库（difflib / unicodedata / hashlib / json / subprocess / resource）
python3 -V

# 快速安装自检（< 1 s；FAIL 是安装诊断，不是拒答）
python3 /skills/weekly-skill/scripts/precheck.py
```

包体为纯文本：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB、无符号链接、
无 `.jsonl`/`.ndjson`/`.sha256` 资源（见 `tests/validate_package.py` 与 `MANIFEST.txt`）。

## 2 调用（完整步骤）

```bash
mkdir -p /app/work /app/output

# (a) 主链：参考集冻结 → 命中判定 → 覆盖率 → 遗漏分类 → 补检 → 闭合 → result.json
python3 /skills/weekly-skill/scripts/coverage_ledger.py \
  --case /input/case.json \
  --out /app/work/coverage-ledger.json \
  --markdown /app/work/coverage-ledger.md \
  --result /app/output/result.json

# (b) 只有范围与概念、没有执行记录时：先出「待执行」的查询计划
python3 /skills/weekly-skill/scripts/query_plan.py \
  --case /input/case.json --out /app/work/query-plan.json --markdown /app/work/query-plan.md

# (c) 可选：把 Agent 从材料里读出的参考条目/遗漏声明出来（每条带 locator + verbatim quote）
python3 /skills/weekly-skill/scripts/coverage_ledger.py \
  --case /input/case.json --spec /app/work/agent-declared.json \
  --out /app/work/coverage-ledger.json --result /app/output/result.json

# (d) 回读：规则 C01–C16
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/coverage-ledger.json \
  --case /input/case.json --report /app/work/readback.json

# (e) 引用与材料哈希的独立复检
python3 /skills/weekly-skill/scripts/evidence_check.py \
  --case /input/case.json --ledger /app/work/coverage-ledger.json \
  --report /app/work/evidence-check.json

# (f) 同输入 A/B（两臂输出都是已有文件；分数是示意值）
python3 /skills/weekly-skill/scripts/ab_harness.py \
  --case /input/case.json \
  --skill-result <加载 Skill 臂的结果.json> --baseline-result <基线臂的结果.json> \
  --out /app/work/ab.json --markdown /app/work/ab.md
```

全部脚本恒 `exit 0`；`--json-only` 抑制人类可读输出，便于机器消费。

## 3 输入解释

| 输入 | 说明 |
|---|---|
| `/input/case.json` | 案例：`case_id`、研究问题、`materials`、`search_scope`（sources/window/languages/fields）、`reference_sources`（可内联 `records` 或用 `locator` 指向可读材料）、`queries`（或由 `materials` 里的 `search-log.json` 提供）、`unexecuted_queries`、`output_contract` |
| `materials/*.md` | 范围说明；已知集/参考集（可用公开的 `- [REF-ID]` 管子语法）；补充材料 |
| `materials/*.json` | 检索执行记录：每条查询带 `query_id`/`source`/`syntax`/`fields`/`filters`/`date_window`/`concepts`/`executed`/`hits`；补检轮另有 `round=supplementary`、`derived_from_class`、可选 `claimed_reduction` |
| `environment/resources.yaml` | 平台声明的预装工具清单（若存在则读） |

**参考集与命中是两套东西**：参考集决定分母（来自综述/指南/专家清单/已有系统综述），命中只决定分子。
材料里的 `hits` 一律按真实字段读取，不按文件名猜内容；PDF 无可文本层时记 `requires_ocr`。

## 4 输出解释

| 输出 | 关键字段 |
|---|---|
| `coverage-ledger.json` | `reference_set.freeze`（records_supplied / duplicates_collapsed / excluded / eligible / merge_rule / refset_version）、`adjudication`（逐条状态与匹配层级）、`coverage`（分母/命中/遗漏/覆盖率/上界/遗漏率）、`coverage_after_supplementary`、`per_source_matrix`、`window_continuity`、`omission_ledger`（九类 + 四元组归因 + 证据 + 补救）、`supplementary`（迭代、边际收益、不变式、停止规则、残余遗漏）、`closed_loop`、`status` 级别相关的 `run_status`、`uncertainties`、`manual_review`、`policy_sha256` |
| `coverage-ledger.md` | 人类可读的同内容台账（材料、参考集、覆盖率、漏检、补检、状态、闭环、不确定性） |
| `result.json` | 契约形态：`result.search_results`（题面第 1 行）、`result.evidence_records`（第 2 行）、`result.run_status`（第 3 行）、`result.coverage_report`、`result.omission_analysis`、`result.supplementary_search`，外层 `case_id`/`status`/`evidence`/`uncertainties`/`changes`，以及 `contract_conformance` |
| `query-plan.json` | 逐查询 provenance（source/dialect/syntax/fields/filters/window/concepts/变体 derivation），全部 `executed=false` |
| `readback.json` | 规则 C01–C16 的计数与明细，`verdict ∈ clean/review` |
| `evidence-check.json` | 材料哈希、引用 anchor、locator 的复检计数，`verdict ∈ verified/attention` |

**关于分级与弃权**：`grade` 三档（`sufficient` / `insufficient_evidence` / `no_reference_set`）；
`pending_recheck`、`unclassified_residual`、`unknown` 归因格、`not_executed` 查询都是**如实输出**，
不是失败，也不会让整次运行降级（`partial` 只用于运行性问题，如材料缺失/不可读或契约字段无法映射）。

## 5 关键方法

1. **参考集冻结（分母）**：标识符规范化 → 公开归并规则去重 → 冲突保守拆分 → 排除项标注 → 版本哈希。
2. **四层命中判定 M1–M4**：标识符精确 → 标题+作者+年份 → 仅标题（待复核）→ 未命中。
3. **覆盖测量**：保守下界 `matched/eligible` + 上界 + 遗漏率 + 命中利用率 + 逐来源矩阵 + 窗口连续性。
4. **九类漏检（D1→D8 决策顺序）**：每类都有「所需元数据 → 证据字段 → 补救动作 → 优先级」。
5. **补检与不变式**：`omission_delta == net_new_matches`；零收益迭代显式记录且不减少残余遗漏。
6. **闭环复核**：抽检第二遍判定（一致率与不一致队列）+ 残余遗漏规模与原因 + 确定性复跑。

## 6 适用场景

- 已有系统综述/指南/专家清单当作已知集，需要**核对本次检索的覆盖率**；
- 需要把"漏掉了哪些已知文献、为什么漏"写成可执行的补检清单；
- 需要向协作者/审稿人交付**可复算**的检索覆盖报告；
- 只有范围与概念词表，需要先**设计**可审计的检索计划（`query_plan.py`）。

## 7 不适用 / 边界

- 不做数据库接入、代理检索或全文获取；`hits` 只能来自所给材料；
- 不做系统综述的正式纳排、发表偏倚评估或科学结论判定；
- 不做跨库去重的全局权威判定（同形异义/翻译题名会让该行转 `pending_recheck`）；
- 不判定"检索策略优劣"的最终结论，只给出可复核的覆盖记录与归因。

## 8 失败与恢复

| 情况 | 处置 | 恢复动作 |
|---|---|---|
| case.json 不可读 | 诚实空账本 + `unable_to_determine` | 修好输入后重跑主链 |
| 参考集不足（< 3 条 eligible） | `grade=no_reference_set`，覆盖率记不可计算 | 补充已知集材料后重跑 |
| 没有查询记录 | 归因写 `unknown`，建议先出查询计划 | 用 `query_plan.py` 出计划，拿到执行记录后重跑 |
| 材料缺失/不可读 | `partial` + `run_status.flags` 标记 + `uncertainties` | 补齐材料后重跑 |
| 契约字段无法映射 | `contract_conformance.missing` + `partial` | 按案例契约调整映射或人工补齐 |
| 引用无法在材料中复检 | 该声明不被采纳，转人工裁决队列 | 提供可定位的真实材料切片后重跑 |
| 平台预算紧张 | 先落 `result.json`，再逐段迭代（每步都可在中途交付） | — |

## 9 复用（换主题时）

1. 复制目录，改 `resources/coverage-policy.json` 的常量与概念无关部分（阈值/类别/规则）；
2. 把新主题的已知集写成 `- [REF-ID] …` 管子语法（或内联 `records`）；
3. 把新的执行记录写成 `search-log.json`（或用 `query_plan.py` 从范围+概念生成计划再补执行记录）；
4. 跑 `scripts/precheck.py` → 主链 → `result_check.py` → `self_test.py`；
5. 若阈值/类别有改动，同步更新 `SKILL.md` §常量、`resources/coverage-protocol.md` §7 与
   `scripts/precheck.py` 的镜像常量（`validate_package.py` 与 precheck 会兜底发现漂移）。

## 10 自查清单

- [ ] `python3 scripts/precheck.py` PASS（< 1 s）；
- [ ] `python3 scripts/self_test.py` PASS（示例一致性 / 确定性 / 不变量 / 边界形态 / A/B / 无闸门）；
- [ ] `python3 scripts/resource_guard.py` PASS（约 3× 示例的输入在时限与内存内）；
- [ ] `python3 tests/run_tests.py` PASS（含形态矩阵、题面行闭合矩阵与包审计）；
- [ ] `result_check.py` 的 `verdict` 为 `clean`/`review`；`evidence_check.py` 的 `verdict` 为
  `verified`/`attention`；两者都只是复核提示。
