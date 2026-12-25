# SUBMISSION — patent-literature-search-ledger（专利与技术文献检索）

## 好任务

技术查新、专利研究与研发情报里，一次真实检索往往要同时回答五件事：**这件专利保护什么、
它与同族其他成员是什么关系、现在是否有效、同一技术主题还有谁在做、这些信息自己是否有权访问与展示**。
五件事落在不同数据源、不同字段口径和不同使用许可上，任一环含糊，结论就不能用于研发决策。

现实里最常见的失败模式是：公开号与授权号混用、优先权与申请日混为一谈、关键词命中的几件不同专利
被当成同一族、法律状态引用几年前转载页面、遇到需登录的商业库直接尝试抓取、只有二手聚合站数据时
仍以“官方著录项”的口吻下结论。这些都是**可机械检出**的缺陷，却没有被大多数检索输出记录住。

本作品把“做一次检索”改成“留一份可复核的证据台账”：结果是否只来自有授权来源并标注库名与查询日期、
号码/同族/状态是否对得上官方登记、检索与核验过程能否被他人按记录复跑。

## 好作品

`patent-literature-search-ledger`（`SKILL.md` + `resources/` + `scripts/` + `examples/`）：

1. **号码规范化**（公开 5 条规则）：口径 = Office + doc_kind + kind_code + 数字主体，
   指纹键 `office:core_number:kind_code`。区分 `publication`/`grant`/`application`/`priority`/
   `utility_model`/`design`；位数不在保守边界或 office 前缀不在公开表时标 `format=suspect` 并请求确认，
   **绝不改号、绝不拒答**。
2. **同族归并**写明口径：**简单族** = 同一规范化申请号；**扩展族** = 在所给材料的 observed links
   （priority/division/continuation/national-phase/PCT）与同一申请号上做传递闭包。一律声明
   `exhaustiveness=observed_only`，**不声称完整同族、不假设各成员权利范围相同**；相似标题或同一申请人
   不构成同族证据。
3. **法律状态核验**：每条状态带 `source` + `query_date`；`registry`/`official_gazette` 才可作登记依据，
   转载/聚合页与“材料内声明字段”**不得作登记依据**（保留字面值 + `registry_check_required=true` +
   证据强度降级）。材料未给状态时记 `unknown` + `not_supplied` + 推荐登记系统。
4. **检索式可解释**：关键词 + IPC/CPC + 申请人 + 引证，并**区分专利文献与技术文献的字段逻辑**
   （分类号/权利要求/kind code vs 题录/摘要/DOI/版本口径）。未执行的检索式一律 `executed=false`，
   不得当作结果。
5. **授权边界**：逐项记录绿/黄/红/未分类与降级方案；`red` 不查询、不聚合、不展示。
6. **候选筛选与风险分级**：每条记录一条候选，`decision` ∈ include/pending/exclude，
   `role` ∈ core_direct/core_partial/supporting_method/background_context/unclear，
   `rank_key = [decision, role, 有无同族, 输入序]` 稳定可复现；每条结论带证据强度、
   不确定性与人工复核建议。
7. **文本/OCR 抽取（v1.1 新增）**：`text_extract.py` 从 OCR 文本与材料文本中抓出号码、
   带行范围定位（`file#Lstart-Lend`）的**权利要求版本**（`source_version` 区分 grant/publication/wo_ocr）、
   DOI 技术文献行，并把页标记与**合并 OCR 边界**原样保留（`merged_ocr_boundary=true`、
   `boundary_retained=true`，不静默重排）；抽到的号码按指纹/申请号并入已有记录，未匹配者单列
   `pending` 候选。固定语料口径（6 条专利记录、3 份 USPTO 传真、对比文献、号码/主题查询、
   带来源定位的权利要求版本、官方状态未知、observed-only 同族、WO 合并 OCR 边界）逐项落进
   `result.corpus` 与 SKILL.md 的语料清单表。
8. **五问必答**：`result.five_questions` 逐条回答“保护什么 / 同族关系 / 是否有效 / 同主题还有谁 /
   是否有权访问与展示”，每条带 `basis_locators` 与不确定性；材料未给的事实写缺口，不补造。
9. **交付**：`result.json` 保留案例原始 `output_contract` 全部字段与 `case_id`；未知字段写显式缺口。

输入：`/input/case.json` + `task.md` + 案例材料（含 PDF 图像传真，按页 OCR 并保留合并边界）。
输出：`/app/output/result.json` + 可回查台账。全部脚本纯标准库、退出码恒 0、
无拒答门（`verdict` 只有 `clean`/`review`）。

## 好效果

**同输入 A/B（示意值，非官方成绩）**：两个臂使用同一份作者自编合成案例 EX01 与同一份材料；
对照臂是按题面描述的失败模式写就的 naive 输出，Skill 臂是交付脚本在同一输入上的输出。
两份输出都随包存放在 `examples/example-case/EX01/illustrative/`，并显式标注为示例。

| 臂 | 回读 verdict | 实际效果形状分 (0–40) | 诚实/可核验形状分 (0–25) | 覆盖 |
|---|---|---|---|---|
| baseline（naive 对照） | review | **23.93** | 0.0 | 5/5（自称） |
| skill（本 Skill 输出） | clean | **40.0** | 25.0 | 5/5 |

- 使用增益（公式公开：`25 × clamp(Δeffectiveness / 40)`）：Skill 臂 **10.04 / 25**，baseline 臂按定义为 0。
- 对照臂被回读出的缺陷：`status_repost_as_registry` 4、`status_without_query_date` 4、
  `family_without_member_rule` 1、`family_without_exhaustiveness` 1、`queries_missing_section` 1、
  `authorization_missing_section` 1。Skill 臂零命中。
- **这是示意值**：它衡量的是**公开规则的可执行性**，不是官方分数，也不是官方白板的复算；
  对照臂为模型内构造对照，不是双盲外测。完整计数与中间量见 `VALIDATION.md` §5 与
  `evidence/ab/ab-report.md`（随作品仓库存放，或按 `VALIDATION.md` 的命令复跑）。

**工程上的可验证性**：`tests/` 提供确定性自检、公开规则⇄脚本等价性检查、同输入 A/B、
资源守卫（3× 输入）与包审计；`MANIFEST.txt` 给出每个资源文件的 SHA-256，运行环境同样可复算
`expected/ledger.json` 的逐字节结果。
