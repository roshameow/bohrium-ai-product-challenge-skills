# argument-logic-review-ledger — 安装、调用、限制与自查

一句话：把一份论文变成一份**可复核的逻辑与论证审查单**——逐条给位置、缺陷类型、严重度、依据与
修改建议，抽取 claim ← warrant ← premise ← evidence 链，并把材料里能解析的量词/方向/引用/承诺/
口径字面量真的复算一遍；材料不足以判断的地方显式弃权。

## 1. 环境与安装

| 项 | 值 |
|---|---|
| 依赖 | Python 3.9+，**仅标准库**（无 NumPy / SciPy / pandas / 第三方包） |
| 安装 | 把本包整体放到 `/skills/weekly-skill/`（平台按题面装载；无需 pip、无需编译） |
| 入口 | `/skills/weekly-skill/scripts/argument_ledger.py` |
| 确定性 | 同一输入重复运行产出逐字节一致的 `result.json` |
| 平台预算 | 64 次模型请求 / 900 秒 / 每次回复 16384 tokens（包内脚本本身 < 1 秒） |
| 包体 | ≤ 50 个 UTF-8 文本文件 / 单文件 ≤ 500 KB / 合计 ≤ 2 MB / 无符号链接 / 无 `.jsonl`、`.ndjson`、`.sha256` |

装完先跑一次安装自检（< 1 s，纯诊断，不会拒绝任何输入）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json
```

## 2. 最小调用流程（把一个案例跑成一份审查单）

```bash
mkdir -p /app/work /app/output

# ① 先落盘：账本 + 人类可读审查单 + 契约形态的 result.json
python3 /skills/weekly-skill/scripts/argument_ledger.py \
  --case /input/case.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# ②（可选）把 Agent 从材料里读出的主张/数字声明出来，交给确定性复算与片段复检
cat > /app/work/claims.json <<'JSON'
{"findings":[{"item_id":"Z3.1","finding_type":"error","locator":"§讨论",
  "quote":"<材料里的原文句子>","justification":"<为什么这是跳跃>",
  "revision_suggestion":"<补哪一句保证>"}],
 "quantitative_claims":[{"k":31,"n":52,"percent":48.1,"locator":"§结果",
  "context":"31/52（48.1%）"}]}
JSON
python3 /skills/weekly-skill/scripts/argument_ledger.py \
  --case /input/case.json --spec /app/work/claims.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json

# ③ 回读：按公开规则复核结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/review.json \
  --case /input/case.json --report /app/work/readback.json
```

单点工具（都可独立运行）：

```bash
python3 scripts/argument_audit.py --text materials/paper-fulltext.md --json      # 14 类确定性复算
python3 scripts/chain_extract.py  --text materials/paper-fulltext.md --json      # 论证链 + 声音分类
python3 scripts/evidence_check.py --document materials/paper-fulltext.md \
        --quote "…" --locator "§结果"                                            # 片段位置复检
python3 scripts/severity_grade.py --ledger /app/work/review.json --json          # 严重度推导与聚合
python3 scripts/review_workbench.py --a r1.json --b r2.json --out diff.json      # 第二复核者 diff
```

> 本包只随附**文本类**文件（Markdown / Python / JSON）；不携带任何二进制产物。

## 3. 输入 / 输出

**输入**：`/input/case.json`（含 `materials` 等材料路径与 `output_contract`）、`/input/task.md`，
以及它们指名的每个材料文件（Markdown / 文本 / JSON；PDF 由宿主 OCR 工具处理）。
读**真实文件**，不按文件名或标签猜内容。

**输出**：

| 产出 | 位置 | 说明 |
|---|---|---|
| `review.json` | `/app/work/` | 完整账本：rows、证据块、确定性复算登记、论证链、不确定性与复核队列 |
| `review.md` | `/app/work/` | 同一批数字的人类可读审查单（可直接交给作者） |
| `result.json` | `/app/output/` | 按案例 `output_contract` 映射的最终结果，`case_id` 原样保留 |
| `readback.json` | `/app/work/` | `result_check.py` 的回读报告（`clean` / `review`） |

`result.json` 的三大输出行（题面要求）：
`result.review_report`（逐条问题 + 主张清单）、`result.evidence_and_boundaries`（依据与边界）、
`result.run_status`（通过 / 问题 / 待复核 / 未检查 / 不适用）。字段模板见
`resources/report-template.json`。

## 4. 关键方法（一页说完）

1. **体裁判定**（10 类）→ 决定哪些核心检查点适用；不适用的移出分母并写明由谁覆盖。
2. **27 条核心检查点**（5 维度）× 每条探针 → 判断；探针命中按证据层级取最强位置。
3. **片段锚定**：每条判断的 quote 必须是真实文件切片，并由 `evidence_check.py` 在被引范围内复检；
   `misplaced`/`not_found` 封顶为待复核。
4. **确定性复算 L01–L14**：百分比三数、方向符号、跨章数值、量词范围、因果-设计、引用可解析、
   显著性-方向、承诺-交付、术语歧义、双单位换算、百分比合计、样本量闭合、图表引用、结论新颖度；
   解析失败一律弃权，绝不判 conflict。
5. **论证链抽取**：claim ← warrant ← premise ← evidence + 7 条 link rule；缺环节/循环对写进证据块。
6. **三守卫**：声音（A11）、对照（A12）、材料（A13）——防止把对照、假设情形、转述观点当作作者缺陷。
7. **严重度推导**：`severity_matrix[finding_type][criticality]`；结论层错误可升一档并记 `escalated_from`。
8. **分级**：审查完备度（coverage）与稿件判定（verdict）分开；判定只由严重度与覆盖度决定。
9. **弃权是输出**：`insufficient_evidence`（作者未报告）/ `not_checked`（材料没给）/
   `pending_recheck`（不足以判断）/ `not_applicable`（体裁不适用）都照常列出并各带原因。

## 5. 适用条件与不适用情况

**适用**：论文或科研材料的逻辑与论证审查——主张与证据对齐、推理链、章节衔接与前后一致性、
引用支持、量词与口径自洽、严重度与修订建议。覆盖题面六类审查面（事实核验 / 引用支持 / 方法设计 /
统计报告 / 论证链 / 学术规范）。

**不适用（题面明确排除，本 Skill 也不做）**：文字润色与语言表达优化、查重与学术不端判定、
参考文献格式规范检查、原始数据重分析与统计复算（只做报告内自洽性）、投稿策略与期刊选择、
全文翻译、代写审稿结论。语言类观察可以放在 `notes`，但不进 `findings`。

## 6. 限制

- 探针是关键字/正则法且限中英文：非常规措辞会让该行弃权；**弃权是诚实输出**，可见于 `coverage`、
  `abstain_reason` 与复核队列。
- L01–L14 只使用可解析字面量；解析失败记 `unverifiable`；非本分析物的双单位量记 note 弃权。
- 被引文献原文不在材料内时，无法核验引用是否支持观点 → `pending_recheck`（不猜）。
- 完整性与正确性受材料深度限制：只有摘要时层级 3 只能支撑 `pending_recheck`；材料缺失会让运行记 `partial`。
- 量表不是"论文科学质量分"：它报告这份材料主张了什么、证据在哪、哪些无法判定；
  刻意不是同行评审的替代品。

## 7. 失败与恢复

| 情况 | 现象 | 处置 |
|---|---|---|
| 材料未提供 / 不可解析 | 相关行 `not_checked`，运行 `partial`，`notes` 写明路径 | 补齐材料后重跑；不推断缺失内容 |
| 文件不可读 / 编码混乱 | 用 replacement 读取并标 `ocr_uncertain` | 保留原片段，人工核对 |
| 无文本层 PDF | `requires_ocr` | 用宿主 OCR 按页处理并保留页边界 |
| 契约字段无法映射 | `contract_conformance.missing` + `partial` | 保留实质账本；不编造字段内容 |
| 片段校验 `not_found`/`misplaced` | 该行封顶 `pending_recheck` | 修正 locator 或 quote 后重跑 |
| 脚本报错 | 恒 exit 0，问题记进该行 `reason_zh` | 看 `reason_zh` 与 `notes`；不用重试代替诊断 |

## 8. 复用与二次开发

- **换审查对象**：改 policy 的 `core_items` / `genre_profiles` 即可；脚本不需要改。
- **换阈值**：只改 `thresholds`（policy 是唯一常量源；`precheck.py` 会检测漂移）。
- **加确定性检查**：在 `argument_audit.py` 里加一个 `check_*(...)`，注册到 `CHECK_FUNCS`，
  并在 policy 的 `argument_audit.checks` 里发布 `limit_key` / `binds_to` / `finding_type`。
- **第二复核者**：`review_workbench.py` 直接 diff 两份账本并登记量表修订建议。

## 9. 自查（跑完必看）

```bash
python3 scripts/precheck.py            # PASS：文件齐全、常量无漂移、探针可编译、脚本无拒答开关
python3 scripts/self_test.py           # PASS：119 项行为用例（含三案例形态、确定性、回读）
python3 scripts/resource_guard.py      # PASS：≈3× 示例输入的时间/内存/退出码
python3 tests/run_tests.py             # 包审计 + 案例形态矩阵（退出码仅用于 CI）
```

`precheck` / `self_test` / `resource_guard` 都是诊断：它们**不会**因为输入而拒绝任何案例，
恒 exit 0；`FAIL` 表示需要修包或需要人看一遍，不表示不能跑。

## 10. 目录

```
SKILL.md                        调用契约与全部公开常量
README.md                       本文件
SUBMISSION.md / VALIDATION.md   提交叙述 / 实际跑过的检查与数字
MANIFEST.txt                    每个文件的 SHA-256 与字节数
GITHUB_URL.txt                  公开作品链接
resources/argument-review-policy.json   单一常量源
resources/argument-protocol.md          判据协议（阈值、算法、走查、自查）
resources/defect-library.md             缺陷类型库（判据→锚点→修改模板）
resources/review-checklist.md           可复用审查清单
resources/report-template.json          result.json 字段模板
scripts/argument_ledger.py              主入口：账本 + result.json
scripts/argument_audit.py               确定性复算 L01–L14
scripts/chain_extract.py                论证链抽取与声音分类
scripts/evidence_check.py               片段位置复检
scripts/severity_grade.py               严重度推导与聚合
scripts/result_check.py                 回读结果本身
scripts/review_workbench.py             第二复核者 diff
scripts/self_test.py                    行为自检套件
scripts/resource_guard.py               资源守卫
scripts/ab_harness.py                   同输入 A/B 打分（示意）
scripts/precheck.py                     快速安装自检
examples/example-case/EX01…EX03/        作者自编合成案例（示意输出，非官方案例/答案）
tests/                                  包审计、案例形态矩阵、题面行闭合矩阵
```
