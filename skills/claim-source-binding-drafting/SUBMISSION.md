# SUBMISSION — claim-source-binding-drafting

## 好任务

**这道题解决什么真实问题。** 用给定研究材料写论文章节稿时，最贵的错误不是文笔，而是**来源失控**：
稿件里的数字、单位、样本量、图注与结论其实不是材料里的（模型顺手补出来的）；句末挂的引用并不
支撑那句话（装饰性引用或引用错配）；学科模板要求的章节或声明字段缺了却没被标注；改完稿子又把
章节层级、图注编号和引用格式拉平了。这四类错误**无法由文笔挽回**，而且往往在作者第一次复核时
才被发现，返工成本高。本题让参赛者围绕「材料 → 可复核章节稿」这一真实高频环节做一个可被
Agent 调用的最小成果。

**为什么值得做。** 现有做法各有盲区：通用大模型直接写作**不保留来源**；模板填充只保证骨架、
不保证内容可回溯；文献管理工具管条目、不管「这条引用支撑哪句论断」；同行评审是事后人工复核，
不可批量。缺的正是中间那一层：**每条论断绑到具体材料定位、每个数字绑到材料原值、每条引用绑到
它的论断、模板缺项被显式标注**。

## 好作品

**方案怎么用。** Skill 的核心是「**先建来源状态账本，再动笔**」：

1. `scripts/build_ledger.py` 读 `/input/case.json` 与它指名的每份材料，产出账本：
   `materials[]`（清单 + 字节数 + SHA-256 + 抽取质量）、`items[]`（每条含
   `item_id` / 来源状态 / 角色 / `claim_role` / 定位 / 数值 / 许可）、`citations[]`
   （`marker` / 作者 / 年份 / 题名 / 期刊 / DOI）、`numbers[]`（**许可数值集合**）、
   `sections`（模板要求）。同时先写一个 `status: partial` 的诚实中期 `result.json`。
2. 按账本写章节稿：七类来源状态决定口径（已确立事实直陈、阴性结果保留否定与区间、待核实问题
   保持开放、未来建议只写拟做、设计边界与真实限制显式归属）；每句按**前提 → 论断 → 证据**组织。
3. `scripts/draft_check.py` 把成稿回读成 findings，并把结果映射进题目 `output_contract` 的每个字段：
   合并 `numeric_units.py`（N01–N07 数值/单位/区间/许可数值/图表编号）、`citation_check.py`
   （引用绑定：bound / partial / decorative / unverifiable + 过引）、`section_matrix.py`
   （模板章节与声明字段）、以及 overclaim / 论证顺序 / 交付形态检查。
4. `scripts/result_check.py` 再回读 `result.json`，核对 `case_id` 与契约字段是否齐备。

**关键流程与输入输出。** 输入：`/input/case.json` + 材料（JSON / Markdown / 纯文本 / CSV；PDF 走宿主
OCR）。输出：主交付物 `manuscript.md`（可编辑，保留章节层级、图注编号、引用格式）+
`/app/output/result.json`（含 `case_id` 与 `output_contract` 每个字段，外加 `status` / `sources` /
`uncertainties` / `changes` / `contract_conformance`）。机器记录在 `/app/work/`。

**适用条件。** 任务要求**基于给定材料**写或改论文稿件，材料含研究记录/数据表/图表/摘要/提纲/
参考文献条目，且输出为可编辑文本。不处理联网查文献、替作者补做分析、代写评审结论。

**每个被执行的常量都在 `resources/binding-policy.json` 里公开**（单一常量源），
`SKILL.md` §7 与 `writing-protocol.md` §7 的阈值表与之逐值相等，`scripts/precheck.py` 启动时核验。

**异常与边界。** 材料缺失 → `A1`；只有摘要/题录 → `A2`；材料冲突 → `A3`；任务声明超范围 →
`A0`。**弃权是计分输出，不是拒答**：所有脚本恒 `exit 0`，没有闸门、没有 `--strict` 开关，
任何合法输入都不会被拒绝。

## 好效果

**有无对比。** `examples/example-case/EX01、EX02` 是**作者自编合成案例**（不是组织方案例）：
同一份材料、同一个账本、同一运行条件，两条臂分别是「不应用本协议规则的对照初稿」与
「按账本 + 三问判定写出的章节稿」。两侧输出都落盘在 `examples/example-case/*/illustrative/`，
分数由 `scripts/ab_harness.py` 按公开权重（40/30/20/10）计算：

| 案例 | 臂 | D1 事实绑定(40) | D2 引用绑定(30) | D3 章节完整(20) | D4 可编辑(10) | 合计 | 回读 |
|---|---|---|---|---|---|---|---|
| EX01 | baseline | 20.12 | 25.50 | 0.00 | 10.00 | **55.62** | review |
| EX01 | skill | 39.52 | 30.00 | 20.00 | 10.00 | **99.52** | clean |
| EX02 | baseline | 24.25 | 30.00 | 0.00 | 10.00 | **64.25** | review |
| EX02 | skill | 38.77 | 30.00 | 20.00 | 10.00 | **98.77** | clean |

对照臂的失效是可点名、可复算的（EX01 baseline 实际回读计数）：
`unlicensed_number`(1，凭空的「156 个小区」)、`overclaim`(4，把关联写成因果、把待核实问题写成
研究缺陷、把未来建议写成已完成)、`citation_unbound`(1，装饰性引用)、`missing_section`(6)、
`missing_declaration`(2)、`missing_premise`(1)、`unsupported_claim`(1)。
Skill 臂在同一次回读下 finding 计数为 0，必保项覆盖 0.94、阴性结果覆盖 1.00。

**效果的可验证性。** 上述分数与计数全部由包内脚本在同一次运行中产出并落盘：
`evidence/ab/ab-scores.json`、`transcript-{baseline,skill}.json`、`ab-report.md`；
每个 finding 都带（字段 / 冒犯值 / 限值）三要素依据，第二位复核者可复跑同一条判定。

**这些分数是示意值**：它们是**模型内对照**（同一模型在「不建账本」与「建账本」两种条件下写稿），
不是双盲外测，不代表隐藏案例表现，也不代表任何官方评测结果；组织方的固定案例与对照由评测平台
提供或生成。详见 `VALIDATION.md` 的「已知限制」。

## 复现

```bash
python3 scripts/precheck.py                      # 安装自检 < 1 s
python3 scripts/self_test.py                     # 约 60 项行为自检
python3 scripts/ab_harness.py --out ab-out       # 同输入 A/B（示意值）
python3 scripts/resource_guard.py                # 约 3× 输入的资源守卫
```
