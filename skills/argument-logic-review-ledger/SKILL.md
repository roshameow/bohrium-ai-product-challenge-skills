---
name: argument-logic-review-ledger
description: >-
  Audit one supplied paper or research material for **logic and argumentation**
  and deliver a reviewable 审查单: extract the author's claims with their
  qualifiers, build claim ← warrant ← premise ← evidence chains, and report every
  logic defect with a verbatim locator, a typed finding (error / insufficient_evidence
  / norm_violation / advisory / pending_recheck / not_checked / not_applicable), a
  severity *derived* from a published matrix instead of assigned freely, an attributed
  basis {field, offending value, limit}, and a sentence-level revision. It detects
  unsupported leaps, circular reasoning, equivocation, scope overreach,
  correlation-as-causation, cherry-picked citation, confounding-by-citation,
  unstated assumptions, unexcluded alternatives and promised-but-undelivered
  questions; recomputes every parseable quantifier, direction, citation, promise,
  percentage, unit and n-flow literal; and separates "the authors did not report it"
  from "we were not given the material" from "the evidence says otherwise".
  Use for 论文逻辑审查、论证审查、推理链审查、章节一致性审查、主张-证据对齐、严重度分级、
  可复核审查单, argument review, logic review, claim-evidence alignment, reasoning-chain
  audit, cross-section consistency check, severity grading, evidence-anchored findings,
  whenever a case supplies a paper plus a review task and the findings must be
  locatable, reproducible and honestly bounded.
---

# Argument & logic review ledger (论文逻辑与论证审查)

Turn a supplied paper into **one reviewable review sheet**: 维度 → 判断 → 缺陷类型 → 严重度 →
原文定位 → 依据 → 修改建议, with every judgement anchored to a verbatim slice of a real file,
every executed constant read from `resources/argument-review-policy.json` (**single source of
constants**), and every quantifier / direction / citation / promise / term-sense / arithmetic
literal re-derived by `scripts/argument_audit.py` and `scripts/chain_extract.py`.

The task statement names three things that decide whether this review is useful, and this Skill
answers exactly those three:

1. 报出的问题是否真实存在，能否回到原文的某一句话 → every row carries a `locator` + a verbatim
   `quote` that is re-verified against the cited place (`verified` / `misplaced` / `not_found`).
2. 定位是否精确到评审可以直接核对 → locator = `p.N §章节`（+ 峰段偏移）而不是只有章节名。
3. 修改建议是否可执行 → 每条非通过行的 `revision_suggestion` 都落到“补什么证据 / 改哪一句 /
   把哪个结论的强度降到什么措辞”。

## Significance with censored probabilities

Use the whole reported inequality and exponent. A bound that straddles the significance threshold is inconclusive. Retain boundary cases as review notes under the published tolerance. Do not borrow a trailing letter from a field name as a P label, or call a value outside [0,1] an ordinary non-significant result.

## Percentage denominators

Separate a printed subtotal from its components. Compare disjoint categories to that subtotal, not automatically to 100%. If several distributions share a paragraph or the denominators differ, separate the scopes first. Missing context is a review request, not an arithmetic contradiction.

## Separate study design from causal assertions

Identify whether the author is asserting an effect, quoting a hypothesis, or reporting another study. A proposal to randomize is not randomization, and a negative result is not proof of the opposite direction. Separate site counts from observation counts and initial totals from retained measurements. When design cues overlap, inspect the source before assigning severity.

## 用途与适用对象（what this Skill does / does not do）

**触发（trigger）**：任务要求对给定论文或科研材料做**逻辑与论证**审查，并逐条给出位置、
缺陷类型、严重度、依据与修改建议时加载本 Skill。典型触发词：论文逻辑审查、论证审查、推理链、
主张与证据、章节衔接、前后一致性、结论超出数据、引用不支持观点、严重度分级、可复核审查单。

**Does**：识别材料的**体裁剖面**（10 类，含 other）；跑 27 条核心检查点（5 个维度：
论点与主张抽取 / 证据支撑核查 / 推理链完整性 / 章节衔接与前后一致性 / 严重度与修订可执行性）
与 6 类审查面（事实核验 / 引用支持 / 方法设计 / 统计报告 / 论证链 / 学术规范）；抽取
claim ← warrant ← premise ← evidence 链并标注缺失环节；跑 14 类**确定性**复算（量词范围、
因果-设计匹配、显著性-方向、引用可解析、承诺-交付、术语歧义、方向符号、跨章数值、百分比三数、
样本量闭合、双单位换算、图表引用、结论新颖度）；由公开矩阵推导严重度；区分"错误 / 作者未报告 /
规范问题 / 建议"与"待复核 / 未检查 / 不适用"；最后给稿件的判定与本次审查的覆盖度。

**明确不处理（does not）**：文字润色与语言表达优化、查重与学术不端判定、参考文献格式规范检查、
原始数据重分析与统计复算（只做**报告内自洽性**复算）、投稿策略与期刊选择、全文翻译、代写审稿结论。
它也不改写材料，只审查它。

**相对已有方案的边界**：基础 Agent 的典型产物是"本文结构完整、论证较为充分"这类无法核对的判断，
定位只到章节名，严重度一律写"中"，建议是"建议补充论证"。公开报告清单（CONSORT/PRISMA/STROBE）
说明"应该报告什么"，但不指向**这一篇**的哪一句。本 Skill 补的正是中间那一层：逐条判断挂到可再定位的
原文、公开的严重度矩阵、可复算的字面量、以及"材料不足以判断"这个**被计分的输出**。

`/input/case.json`、`task.md` 与它们指名的每个文件是**唯一事实依据**；文件名、数据集标签、
网页片段与本 Skill 都只是导航，不能代替原文。**实际输入文件和原论文是事实依据；不依据错误的
领域标签补造数据。**

## 输入与输出契约（runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Work artefacts | `/app/work/`（`review.json`、`review.md`、`claims.json`、`readback.json`） |
| Final deliverable | `/app/output/result.json`（保留准确的 `case_id` 与题目 `output_contract` 的每个字段/名字/类型） |
| Mounted Skill | `/skills/weekly-skill/` |
| Dependencies | Python 3.9+，**标准库即可**（无 NumPy/SciPy/pandas/第三方包） |
| Determinism | 同一输入重复运行产出**逐字节一致**的 `result.json` |
| Budget | 64 次模型请求 / 900 秒 / 每次回复 16384 tokens（平台记录；包内脚本单次总计 < 1 秒） |

读 `/input/case.json`、`task.md`、它指名的每个材料以及 `environment/resources.yaml`（若存在）。
**读真实文件，不要按文件名或标签猜内容。** 没有文本层的 PDF 记 `requires_ocr`：用宿主 OCR 工具
按页处理、保留页边界、标明抽取质量。工作区在 `/app/work`，最终结果与可编辑产物在 `/app/output`。
模型/来源/案例版本、运行时间、预算与真实原生轨迹由平台记录；本 Skill **从不编造**基准分数。

```bash
mkdir -p /app/work /app/output
# 1) 先落盘诚实的中期结果
python3 /skills/weekly-skill/scripts/argument_ledger.py \
  --case /input/case.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json
# 2) 把 Agent 从材料里读出的主张/数字声明出来，再复算一遍（片段会被复检）
python3 /skills/weekly-skill/scripts/argument_ledger.py \
  --case /input/case.json --spec /app/work/claims.json \
  --out /app/work/review.json --markdown /app/work/review.md \
  --result /app/output/result.json
# 3) 回读：按公开规则复核结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/review.json \
  --case /input/case.json --report /app/work/readback.json
```

文件不可读、契约字段无法映射、材料缺失 → 运行记 `partial`；**科学证据缺失只让某一行弃权，
不让整次运行失败**。脚本**恒 exit 0**（只有 advisory 层，没有任何拒答开关）。

## 64 次模型请求 / 900 秒下的优先级

1. **先落盘。** 在展开解析之前，先把带准确 `case_id` 与契约字段的 `/app/output/result.json` 写出来。
2. **清点。** 每份材料记 path、角色、字节数、SHA-256 与抽取质量（native / ocr / ocr_uncertain /
   metadata_only / requires_ocr / missing）。绝不用文件名代替内容。
3. **识别体裁剖面**（10 类：实证量化 / 质性 / 系统综述 / 叙述性综述 / 理论概念 / 病例报告 /
   方法学论文 / 建模仿真 / 预印本或方案 / 其他），并记录支撑该判断的原文片段；仅用词支撑时记
   `confidence=inferred`。
4. **填 27 条核心检查点**：每条给 判断 / 证据层级 / locator / verbatim quote / 片段校验 / 依据 / 修改建议。
5. **加体裁特有检查点**，并把该剖面上不适用（或结构上不存在）的核心检查点移出分母（见下）。
6. **跑确定性复算**（`argument_audit.py`），把 `conflict` 变成绑定到具体检查点的 `error`/`norm_violation` 行。
7. **跑论证链抽取**（`chain_extract.py`），把 `missing_links` 与 `circular_pairs` 记入证据块。
8. **补充声明**：探针没覆盖的主张写进 `--spec` 的 `findings`（必须带真实 locator + verbatim quote，
   片段会被复检；**严重度仍由矩阵推导，不允许自带**）。
9. **回读**（`result_check.py`），只按真实证据修补，然后说明仍未完成的部分。

固定顺序：`argument_ledger.py` → 人工过一遍 → `result_check.py` → 按契约适配 → `result_check.py`
再跑一次 → 有第二份审查时用 `review_workbench.py`。

## 工作流（六步）

1. **Scope.** 从 case/task 读出任务、材料清单、约束与明确排除项；把范围记录进账本。
2. **Inventory.** 材料登记表（路径、角色、字节数、sha256、抽取质量）。绝不改动原件。
3. **Genre recognition.** 依公开 `genre_profiles` 判定体裁（10 类含 other）；只有用词支撑时记 `inferred`。
4. **Core checkpoints.** 27 条核心检查点每条都产出，分五个维度：
   Z1 论点与主张抽取（Z1.1–Z1.5）、Z2 证据支撑核查（Z2.1–Z2.5）、Z3 推理链完整性（Z3.1–Z3.7）、
   Z4 章节衔接与前后一致性（Z4.1–Z4.6）、Z5 严重度与修订可执行性（Z5.1–Z5.4）。
   题目声明超出范围、或按体裁不适用的条目记 `not_applicable`，**离开分母**。
5. **Genre-specific checkpoints.** 每个体裁 2–4 条（T-EQ / T-QL / T-SR / T-NR / T-TH / T-CR /
   T-MP / T-MS / T-PP / T-OT）。
6. **Evidence anchoring.** 每条判断带 `locator` 与 `quote`，且 `quote` 必须是真实文件的**原文切片**。
   `evidence_check.py` 复检：`verified` / `misplaced`（文件里有、但不在被引位置 → 该行封顶为
   待复核）/ `not_found`（→ 该行封顶为待复核）/ `unverifiable`。
7. **Deterministic recomputation.** 见下表 L01–L14。
8. **Chain extraction.** claim ← warrant ← premise ← evidence；缺失环节与循环对写进证据块。
9. **Grade & state.** 逐条 → 逐维度 → 逐审查面 → 稿件判定；然后诚实声明未完成/待复核项。

## 判断与状态（judgement → status）

`status` 就是题面要求的四种结果状态（外加"不适用"）——**弃权是评分输出，不是拒答**。

| judgement | status | 中文 | credit | 何时判 |
|---|---|---|---|---|
| `checked_pass` | `pass` | 通过 | 1.0 | 所需证据在材料中报告，且证据层级 ≤ `met_tier_max` |
| `error` | `problem` | 错误 | 0.0 | **有正向反驳证据**：方向相反、推理跳跃可被原文证实、相关写成因果、引用与观点不符、承诺未交付 |
| `insufficient_evidence` | `problem` | 证据不足 | 0.0 | 该检查点所需的报告类别在本次材料中**缺失（作者没有报告）**，不补造判断 |
| `norm_violation` | `problem` | 规范问题 | 0.0 | 有证据表明违反写作/报告惯例，但不直接改变结论成立性 |
| `advisory` | `problem` | 建议 | 0.0 | 可改进的写法/清晰度问题（严重度恒定 S4） |
| `pending_recheck` | `pending_recheck` | 待复核 | abstain | 有片段但层级过低 / 位置无法确认 / 材料为节选，无法据此判定 |
| `not_checked` | `not_checked` | 未检查 | abstain | 该检查点所需材料**被声明但未提供、或无法解析**（缺页/扫描件/表图不可解析） |
| `not_applicable` | `not_applicable` | 不适用 | excluded | 题目声明超出范围，或按体裁剖面方法学/结构上不适用 |

**关键区分**：`insufficient_evidence` = "作者没有报告"；`not_checked` = "材料没给我们全文/那一页"；
`error` = "有证据表明做错了"。三者不可混。

## 严重度矩阵（derived, published — 不允许自由设定）

`severity = severity_matrix[finding_type][criticality]`，`criticality ∈ {critical, standard}`。
`pending_recheck` 取"若确认后"的等级并在行内标 `severity_confirmed=false`。

| finding_type | critical 检查点上 | standard 检查点上 |
|---|---|---|
| `error` | **S1 致命** | **S2 重大** |
| `insufficient_evidence` | **S2 重大** | **S3 一般** |
| `norm_violation` | **S2 重大** | **S3 一般** |
| `advisory` | **S4 建议** | **S4 建议** |
| `pending_recheck` | S2（若确认） | S3（若确认） |
| `checked_pass` / `not_checked` / `not_applicable` | none | none |

- **S1 致命**（权重 8）：主要结论不能按原文方式成立（方向相反、推理链断裂、承诺的核心问题未交付、
  普适断言与有限证据直接冲突）。
- **S2 重大**（权重 4）：影响结论解释、可核查性或可复现性，需作者实质性回应。
- **S3 一般**（权重 2）：规范或局部瑕疵，不影响结论成立性。
- **S4 建议**（权重 1）：建议性意见。
- `criticality` 也公开：`critical` 是"不满足就会动摇结论"的检查点（共 15 条：Z1.1 Z1.2 Z1.3 Z1.5
  Z2.1 Z2.2 Z2.3 Z2.5 Z3.1 Z3.2 Z3.3 Z3.6 Z4.1 Z4.2 Z4.3），其余 12 条为 `standard`。
- **升级只允许一步且必须记录**（`severity_escalation`）：`error` 出现在结论层（摘要/结论）时升一档
  （S3→S2、S2→S1），行内写 `escalated_from`；不得无故升级。

## 证据锚定与层级（tier comes from the actual location）

| Tier | Class | 例子 |
|---|---|---|
| 1 | 全文表格 / 图 / 附录中的数据 | 对照表、回归表、流程表 |
| 2 | 全文正文句子 | 方法 / 结果 / 讨论 / 引言正文 |
| 3 | 摘要 | structured or unstructured abstract |
| 4 | 题录 / 注册库 / 元数据文件 | Crossref、注册平台、case.json |
| 5 | 补充材料引用 / 仅有文件名 | "见补充材料"而没有内容 |

`met` 需层级 ≤ `met_tier_max(=2)`；层级 3 只能到 `pending_recheck`；层级 4/5 只支撑 pending/not_checked。
`quote_min_chars(=12)`：短于此长度的片段记 `unverifiable`（无法定位校验）。
同一层级内按 `方法 > 结果 > 讨论 > 摘要 > 标题` 排序。

## 确定性论证复算（把材料里的量词/方向/引用/口径真的算一遍）

| ID | 检查 | 绑定检查点 | 由 finding_type 决定的类型 | 限值 |
|---|---|---|---|---|
| L01 | `k/n（pct%）` 三数一致 | Z4.3 | error | `pct_tolerance_pp` 0.55 |
| L02 | 主张方向词与带符号估计量一致 | Z3.1 | error | `direction_conflict_flag` |
| L03 | 同一量跨章节（摘要 vs 正文）取值一致 | Z4.3 | error | `n_flow_abs_tolerance` 0 |
| L04 | 普适量词与窄样本/有限证据相称 | Z3.2 | error | `quantifier_hit_min` 1 |
| L05 | 因果动词与设计能力匹配（观察性→不可因果） | Z3.3 | error | `causal_from_observational_flag` |
| L06 | 引用标记可解析（`[n]`/`(Author, year)` 有条目） | Z2.2 | norm_violation | `citation_unresolved_flag` |
| L07 | P 值与"有/无统计学意义"方向一致 | Z3.7 | error | `p_tolerance` 0.0015 |
| L08 | 引言承诺条数 vs 结果交付标记 | Z4.1 | error | `promise_delivery_gap_abs` 0 |
| L09 | 同一术语跨章节命中对立含义线索 | Z3.4 | error | `equivocation_pairs_min` 1 |
| L10 | 同一分析物的双单位换算 | Z4.5 | error | `unit_pair_rel_tolerance` 0.10 |
| L11 | 互斥分类百分比合计 = 100（或明示合计） | Z4.3 | error | `pct_tolerance_pp` 0.55 |
| L12 | 分组样本量之和 = 报告总数 | Z4.3 | error | `n_flow_abs_tolerance` 0 |
| L13 | 正文引用的表/图编号存在对应标题 | Z4.4 | error | `table_reference_missing_cap` |
| L14 | 结论段实词在结果段的覆盖率 ≥ 阈值 | Z4.6 | advisory | `claim_token_overlap_min` 0.34 |

- **只有能解析的字面量才判 `conflict`**；解析失败一律 `unverifiable`，非本分析物的双单位量记 note
  弃权（规则 A07/A17）。
- **声音守卫先于定级**：若命中句不是作者自己的主张（转述他人观点 / 明确标注的假设情形 / 引文原句 /
  可能情形推演），L02/L04/L05/L07/L08/L13/L14 一律降为 `note`，不得判作者缺陷（规则 A11）。
- 每条结论都带 `observed` / `recomputed` / `limit_key` / `limit` / `locator` / `context`，
  使第二位复核者能复现。
- 单位对与换算系数（公开）：血糖 `mg/dL↔mmol/L` 18、胆固醇 38.67、血红蛋白 `g/dL↔g/L` 10、
  肌酐 88.4、血压 `mmHg↔kPa` 7.5006、体重 `kg↔lb` 2.20462；**且必须在句内指明分析物**
  （血糖与胆固醇共用同一对单位）。

## 论证链模型（claim ← warrant ← premise ← evidence）

`chain_extract.py` 把材料切成句级节点并标注六类节点：`claim`（含强度与范围）、`warrant`（推理规则）、
`premise`（前提）、`evidence`（数字/统计/图表/引文）、`qualifier`（限定）、`rebuttal`（替代解释）。
`link_rules K1–K7` 公开：找不到 warrant → F01 证据跳跃；前提只能由读者补足 → F08 隐含假设；
观察性证据支撑因果主张 → F05；缺限定且量词普适 → F04；未讨论替代解释 → F09；
前提与结论互为证据（实词重叠 ≥ `circular_overlap_min(=0.55)` 且其间无独立证据）→ F02 循环论证。

`defect_classes` 公开 10 类：`unsupported_leap`、`circular_reasoning`、`equivocation`、
`scope_overreach`、`correlational_to_causal`、`cherry_picked_evidence`、`confounding_by_citation`、
`unstated_assumption`、`alternative_not_excluded`、`promised_not_delivered`（与 `fallacy_types`
F01–F10 一一对应，每条写明确定性检查与默认 finding_type）。

## 误判守卫（题面点名的三类误读，必须机械可检）

| 情形 | 错判 | 本 Skill 的处置 | 规则 |
|---|---|---|---|
| 作者有意设置的对照组/比较组 | 当作自相矛盾报出 | 对照守卫：句内同时有对照线索与矛盾线索时才降级；否则按数值口径检查判 | A12 |
| 明确标注的假设情形/思想实验 | 当作作者实际主张 | 声音守卫：`voice=assumed_scenario` → 不判作者缺陷（除非 Z1.4D1 把假设当已证） | A11 |
| 转述他人观点 | 当作作者立场判错 | 声音守卫：`voice=cited_view` → 顶多 advisory；真正的问题记在引用支持（Z2.2） | A11 |
| 被引文献原文不在材料内 | 断言"该引用不支持此观点" | 材料守卫：记 `pending_recheck` 并写明需要哪一篇的哪一句 | A13 |
| 作者自述的合规限定 | 把限定当含糊报出 | 不把合规限定当缺陷；不以条数论质量 | A14 |
| 转引/二次文献 | 直接判学术不端 | 本题不做不端判定，只记 `norm_violation` | A15 |
| 语言/表达问题 | 写进逻辑审查报告 | 题面排除润色；语言意见不进 findings（可放 notes） | A16 |

## 体裁剖面与不适用项（genre-conditional applicability）

按体裁把方法学/结构上不适用的核心检查点移出分母（记 `not_applicable`，**不计入 coverage**），
由该体裁的特有检查点覆盖同一关切（规则 A10）。这避免把"理论论文没有统计方法"误判为缺陷。

| 剖面 | 记 not_applicable 的核心检查点 | 由谁覆盖 |
|---|---|---|
| empirical_quantitative | — | — |
| qualitative | Z2.3, Z3.7, Z4.3 | T-QL.1, T-QL.2 |
| systematic_review | Z3.6 | T-SR.2 |
| narrative_review | Z2.3, Z3.7, Z4.3 | T-NR.2 |
| theoretical_conceptual | Z2.3, Z3.7, Z4.3, Z4.5 | T-TH.2, T-TH.3 |
| case_report | Z2.3, Z2.5, Z3.7, Z4.3 | T-CR.1, T-CR.2 |
| methods_paper | — | — |
| modelling_simulation | — | — |
| preprint_protocol | Z2.1, Z2.3, Z3.7, Z4.3 | T-PP.1, T-PP.2 |
| other | — | 通用检查点 |

## 分级（两个问题，绝不混）

**A. `review_completeness` —— 本次审查自身有多完备**（与稿件好坏无关）

- `coverage` = 可判定条目 /（可判定 + 待复核 + 未检查）；`not_applicable` 离开分母；
- 某维度 coverage < `dimension_coverage_floor(=0.50)` → 该维度进复核队列；
- 总体 coverage < `overall_coverage_min(=0.50)` → `grade = insufficient_evidence`；否则 `sufficient`；
- `verdict_for_the_review` 只有 `clean` / `review` 两种，**`review` 是复查提示，绝不是拒答**。

**B. `manuscript_verdict` —— 稿件本身的判定**（由推导出的 severity 计数与 coverage 决定）

| 条件 | verdict |
|---|---|
| coverage < 0.50 | `insufficient_evidence` |
| 存在 S1 | `unsound`（主要结论按原文不能成立） |
| 存在 S2 | `major_revision` |
| 只有 S3/S4 | `minor_revision` |
| 无 finding | `no_findings` |

**"审出了多少条意见"不是质量指标**：判定只由严重度与覆盖度决定，避免"一律写重大缺陷"或
"把硬伤写成建议"。加权指标 `finding_index = Σ severity_weight`（S1=8, S2=4, S3=2, S4=1）公开给出。

## Output contract（`result.json`）

`argument_ledger.py --result <path>` 先产出实质账本，再映射到案例自己的 `output_contract`：

- 外层字段：`case_id`、`status`、`result`、`evidence`、`uncertainties`、`changes`（外加
  `contract_conformance`、`notes`）；
- `result.review_report` = **逐条问题**（`rows`：位置、缺陷类型、严重度、依据、修改建议）+ `claims`
  （主张清单，带 locator/voice/missing_links）——题面输出表第 1 行；
- `result.evidence_and_boundaries` = **依据与边界**（材料登记、层级、片段校验、确定性复算登记、
  论证链、误判守卫记录、待复核队列、未检查队列、不适用清单、`boundary_kinds` 区分
  错误/证据不足/规范问题/建议）——第 2 行；
- `result.run_status` = **结果状态**（`passed` / `problems` / `pending_recheck` / `not_checked` /
  `not_applicable`）——第 3 行；
- `status` ∈ `success` / `partial` / `unable_to_determine` / `failed`。`partial` **只**用于运行性
  问题（材料缺失/不可读、契约字段无法映射）；判定上的不确定留在 `uncertainties`，不因此降级整次运行；
- 必需字段无法映射 → 在 `contract_conformance.missing` 显式列出并升级为 `partial`，
  **绝不为了填字段而编造科学内容**；
- 未检查/待复核的条目照常列出，并各自带 `reason_zh`；部分结果必须说明其限制。

模板见 `resources/report-template.json`。

## 异常与失败处理（failure policy）

| Condition | Handling |
|---|---|
| 稿件文本完全不可读 | `unable_to_determine`，给出诚实的空账本，**不写"稿件没有问题"** |
| 材料被声明但未提供 | 记录缺失路径与影响，相关检查点 `not_checked`，运行 `partial`；绝不推断其内容 |
| 只有摘要（全文未随材料提供） | 层级 3 只能 `pending_recheck`；体裁记 `inferred`；写明覆盖限制 |
| 只有题录/注册记录 | 相关条目 `pending_recheck` + `not_checked`；维度进复核队列 |
| 无文本层 PDF | 用宿主 OCR 按页处理，记 `requires_ocr`，保留页边界，标明抽取质量 |
| 图表不可解析 | 记 `not_checked`（材料不可解析），**不是** `insufficient_evidence`（作者未报告） |
| 非 UTF-8 或部分乱码 | 用 replacement 读取，标 `ocr_uncertain`，保留原片段 |
| 被引文献原文不在材料内 | 引用支持记 `pending_recheck`，写明需要哪一篇的哪一句（A13） |
| 语言混杂 / 预印本状态 | 审查可定位部分，显式声明语言/版本不确定性 |
| 数字/量词无法解析 | 该复算记 `unverifiable` 并弃权，**绝不算作 conflict** |
| 片段不存在于原文 | `not_found`；该行封顶 `pending_recheck` 并写明原因（A05） |
| 片段真实但不在被引位置 | `misplaced`；该行封顶 `pending_recheck`（A05） |
| 同一主张有两个来源 | 严重度更高且可提升时才取代；否则作为 `alternatives` 并列，绝不静默覆盖（A18） |
| 输出契约自定义/未知 | 保留实质账本，映射已知字段，其余进 `contract_conformance.missing` |
| 重复运行 | 同一输入产出逐字节一致的账本 |

## 限制与自查（limits and self-check）

- 脚本是**顾问层**：任何入口都 exit 0；没有 `--strict` 闸门、没有能拒绝合法输入的阈值。
  `verdict` 只有 `clean`/`review`，`review` 是复查提示。
- 探针是关键字/正则法且限中英文：非常规措辞会让该行弃权——**弃权就是诚实输出**，可见于
  `coverage`、`abstain_reason` 与复核队列，而不是被猜出的判断。
- L01–L14 只使用可解析字面量；解析失败记 `unverifiable`；非本分析物的双单位量记 note。
- 量表不是"论文科学质量分"：它报告这份材料主张了什么、证据在哪、哪些无法判定；
  它刻意**不是**同行评审的替代品。
- 确定性：同一输入重复运行逐字节一致（见 `scripts/self_test.py`、`scripts/resource_guard.py`）。
- 包体限制（平台预检）：≤ 50 个 UTF-8 文本文件、单文件 ≤ 500 KB、合计 ≤ 2 MB；无符号链接；
  无 `.jsonl` / `.ndjson` / `.sha256` 资源。
- 平台预算（公开常量，写在 policy thresholds 里）：每案例最多
  `budget_max_model_requests_per_case = 64` 次模型请求、`budget_max_case_seconds = 900` 秒、
  `budget_max_response_tokens = 16384` tokens（含推理）。本包脚本自身总计 < 1 秒。
- 先跑安装自检：`python3 /skills/weekly-skill/scripts/precheck.py`（< 1 s，`--json` 可机读）。
  `FAIL` 是安装诊断（缺文件或常量漂移），**不是拒答**。

## 创新点（全部可机检）

1. **论证链抽取**：claim ← warrant ← premise ← evidence 的句级标注 + 7 条公开 link rule，
   把"论证跳跃"这类通常只能人工描述的缺陷落成可复核的定位（缺失环节 + 位置）。
2. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`，5 类缺陷 × 2 档
   criticality + 一步升级规则（记录 `escalated_from`），取代"一律重大缺陷"与"把硬伤写成建议"。
3. **确定性论证复算**：14 类量词/方向/引用/承诺/术语/口径检查，只使用可解析字面量，
   每条都带 observed/recomputed/limit/locator；解析失败即弃权。
4. **声音/对照/材料三守卫**：把题面点名的三类误读（把对照、假设情形、转述观点当作作者缺陷）
   做成机械可检的降级规则，并把降级动作写进行内 `misjudgement_guard`。
5. **四态证据语义**：`error`（做错了）/ `insufficient_evidence`（没报告）/ `not_checked`
   （材料没给）/ `pending_recheck`（不足以判断）四者分离，并把"材料深度"显式写进结果。
6. **证据锚定 + 片段复检**：每行 quote 都是真实文件切片，由 `evidence_check.py` 独立复检；
   `misplaced`/`not_found` 一律封顶为待复核，跨章节边界的连续切片也能被正确定位。
7. **体裁条件适用性**：10 个体裁剖面把不适用条目移出分母并说明由谁覆盖。

## Resources

- `resources/argument-review-policy.json` — **单一常量源**（`single_source_of_constants: true`，
  SHA-256 记在每份账本里）：5 维度 / 6 审查面 / 8 判断等级 / 5 结果状态 / 6 类 finding_type / S1–S4 严重度矩阵与升级规则 / 5 档证据层级 / 27 条核心检查点（含探针与修订模板）/ 10 个体裁剖面与 26 条体裁特有
  检查点 / 14 类确定性检查 / 论证链 6 节点与 7 条 link rule / 10 类 fallacy / 3 类守卫 /
  误判对照表 / 18 条规则 A01–A18 / 全部阈值（含摘自尊的 A/B 子权重）。
- `resources/argument-protocol.md` — 判据协议：逐规则流程、公开阈值表、证据优先级表、四态语义、
  确定性算法与容差推导、第二复核者流程、误判对照表、EX01 走查与自查清单。
- `resources/defect-library.md` — 缺陷类型库：27 条检查点 × 常见真实缺陷 × 严重度锚点 × 修改模板。
- `resources/review-checklist.md` — 可直接复用的审查清单（核心 + 体裁 + 六审查面映射）。
- `resources/report-template.json` — `result.json` 字段模板与填写规则。
- `scripts/argument_ledger.py` — 构建账本与契约形态的 `result.json`（advisory）。
- `scripts/argument_audit.py` — 确定性论证复算引擎（L01–L14，advisory）。
- `scripts/chain_extract.py` — claim ← warrant ← premise ← evidence 链抽取与声音分类（advisory）。
- `scripts/evidence_check.py` — 复验片段是否真实存在且位于被引位置（advisory）。
- `scripts/severity_grade.py` — 公开的严重度推导与聚合规则的可执行版本（advisory）。
- `scripts/result_check.py` — 按公开规则回读结果（advisory）。
- `scripts/self_test.py` — 全量行为自检套件（deterministic，119 项）。
- `scripts/resource_guard.py` — 约 3× shipped example 的资源守卫（时间/内存/退出码）。
- `scripts/ab_harness.py` — 同输入 A/B 打分（按题面子权重，示意值）。
- `scripts/review_workbench.py` — 第二复核者 diff、裁决队列与规则修订建议。
- `scripts/precheck.py` — 快速安装自检（< 1 s，`--json`）。
- `examples/example-case/EX01…EX03/` — 作者自编合成案例（含 golden 账本与**标明为示意**的两臂输出，
  绝不是官方案例、绝不是官方答案）。
- `tests/` — 行为套件、案例形态矩阵、包审计、题面行闭合矩阵。
- `README.md` — 安装、调用、限制、失败与恢复、复用、自查。
- `SUBMISSION.md` / `VALIDATION.md` — 提交叙述与**实际跑过**的检查与数字。
- `MANIFEST.txt` — 每个随包资源的 SHA-256 与字节数。
