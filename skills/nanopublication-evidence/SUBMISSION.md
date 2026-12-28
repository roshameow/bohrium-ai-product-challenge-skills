# Nanopublication：可复核的断言—证据绑定 Skill

## 好任务

科研阅读常见的结果是"一段摘要 + 一句结论"，但下游复核需要知道：结论被拆成了哪几条可独立判断真假的断言、每条断言依赖哪一句原文、原文在哪个版本和哪一段、哪些条件限定了结论、哪些只是推论或尚未解决。本题要求把论文阅读结果做成可机器读取、可回到原文逐条核验的 Nanopublication 式结构，并显式区分"引文能定位"与"引文真的支持结论"。

本作品聚焦其中一个高频且边界清楚的子场景：**阅读 Agent 从真实论文原文提出原子断言与限定条件，确定性脚本完成按版本隔离的精确证据回溯、政策检查和结构化导出。** 它不声称自动理解论文语义，也不伪造缺失数据。

## 好作品

交付物是可独立安装使用的 Skill 包（入口 `SKILL.md`）：

1. **阅读 Agent 负责语义判断。** 先读取平台实际输入与 `output_contract`，通读原文后提出原子断言：一条断言一个可判断命题，保留 `subject / predicate / object / polarity / claim_type / qualifiers`；逐条给出精确 quote、可选 locator 提示、证据角色和 `support.relation` + rationale；推论必须标记 `epistemic_type: inference` 并列出 premise 断言 ID；未报告、版本冲突、歧义和无法判断的项写入 `unresolved/uncertainty`。
2. **脚本只做确定性检查，不用关键词猜语义。**
   - `scripts/case_prepare.py`：把平台输入规范化为按 `source_id + version` 隔离的文本块；复制真实元数据，缺失字段保持缺失；扫描版/无文本层、缺文件、不可读编码明确报 ingestion 问题。
   - `bind.py`：仅当 quote 在指定版本中唯一精确出现时返回 `located`、块 locator 和块内 `[start,end)`；跨版本、空引文、重复引文、来源缺失分别返回 `quote_missing / empty_quote / ambiguous / source_missing`，并以诊断字段提示"仅存在于其他版本"或"同版本其他块"，但不把提示当匹配。
   - `scripts/review_export.py`：调用 `bind.py` 逐条绑定证据与限定条件；校验受控词表、推论前提、支持/反驳策略（`supported` 必须有已定位 primary 引文，`contradicted` 必须有已定位 contradicting 引文，支持断言的限定条件必须可定位）、`case_id` 和 `output_contract` 必需字段；导出 `result.json`、`nanopub.json`（明确标记 `local_draft_not_registered`，不冒充已注册）、`assertions.csv`、`evidence.csv`。定位状态、语义支持判断和推论分字段保存，拒绝用"表面成功"掩盖缺失。
   - `scripts/selfcheck.py`：本地测试绑定合同、合成 20 条断言样例与对抗用例（跨版本、重复引文、错误 locator、无证据支持、缺少前提、合同缺字段、无文本层等）。
3. **文档与样例。** `references/field_dictionary.md` 定义全部字段、状态、诊断码与本地 nanopublication 形态；`references/review_checklist.md` 给出主体方向、数值/单位、否定、表格行列、限定条件和推论的人工复核表；`examples/synthetic_case.json` 与 `examples/synthetic_assertions_20.json` 是**明确标注的合成样例**（含 20 条断言及 1 条被原文反驳、2 条推论、跨版本/歧义/locator 错误示例），不是真实论文或官方隐藏题答案；`examples/demo_commands.md` 是真实可执行命令与标明的合成示例输出。
4. **适用范围与限制。** 需要可读取的文本层（纯文本/Markdown/JSON/可抽取 PDF）；PDF 抽取依赖可选 `pdftotext`，扫描版无文本层时只能报告阻塞。语义支持仍是阅读 Agent 的附理由判断，需人工抽查；脚本的数值 lint 与复合句提示仅为手工复核标记，不构成语义裁决。

## 好效果

**诚实声明：本隔离候选没有执行平台固定 3 案例，没有与基础 Agent 的官方 A/B 对照或平台评分，也没有已上线的公开 GitHub 链接；不得把这些写成已有成绩。**

已完成的本地验证均为合成/对抗材料上的真实命令运行：

- 原有独立契约测试 `tests/contract.py`：10 项绑定检查通过（仅验证定位，不声称语义支持）。
- `scripts/selfcheck.py`：覆盖绑定合同、20 条合成断言导出、跨版本/歧义/locator 诊断、无证据支持拦截、推论前提校验、合同字段缺失、无文本层识别等；具体通过数见 `evidence/` 中的运行记录。
- 合成 20 条样例实测输出为 `partial`：19/22 条引文精确定位，跨版本 a12、重复引文 a13、locator 错误 a14 被如实标为 `needs_fix/unresolved`，a20 被标为 `contradicted` 而不是支持；没有把部分完成包装为成功。
- 可复现命令见 `examples/demo_commands.md`；平台实测对比需由评测平台用固定案例生成，本包不预置、不伪造。

相比让模型自由输出一段总结，本 Skill 的可验证改进点是：断言粒度与限定条件显式化、每条证据可回到具体版本与字符区间、定位/支持/推论三态分离、异常与未决项强制保留、导出结构可被下游直接解析。实际质量增益与效率增益仍需平台对照实验测量。
