# Nanopublication：可复核的断言—证据绑定 Skill

## 好任务

科研阅读常见的结果是"一段摘要 + 一句结论"，但下游复核需要知道：结论被拆成了哪几条可独立判断真假的断言、每条断言依赖哪一句原文、原文在哪个版本和哪一段、哪些条件限定了结论、断言之间是什么关系、哪些只是推论或尚未解决、哪些候选重复只是字面相似而非真正等价。本题要求把论文阅读结果做成可机器读取、可回到原文逐条核验的 Nanopublication 式结构，并显式区分"引文能定位"与"引文真的支持结论"。

本作品聚焦一个高频且边界清楚的子场景：**阅读 Agent 从真实论文原文提出原子断言、限定条件、置信依据、断言间关系与去重决定，确定性脚本完成按版本隔离的精确证据回溯、政策检查和结构化导出。** 它不声称自动理解论文语义，也不伪造缺失数据。

## 好作品

交付物是可独立安装使用的 Skill 包（入口 `SKILL.md`）：

1. **阅读 Agent 负责语义判断。** 先读取平台实际输入与 `output_contract`，通读原文后提出原子断言：一条断言一个可判断命题，保留 `subject / predicate / object / polarity / claim_type / qualifiers`；逐条给出精确 quote、可选 locator 提示、证据角色和 `support.relation` + rationale；为每条断言给出受控 `confidence.level`、非空 `rationale` 和 `basis`（`directness` 区分直接报告/推论，结合 `evidence_strength`、`consistency`、`scope`）；推论必须标记 `epistemic_type: inference` 并列出 premise 断言 ID；用受控 `assertion_relations` 记录断言间支持、反驳、等价/重复、细化、不同范围/人群关系及方向、理由和已定位 evidence_id；用 `dedup_decisions` 记录审核后的 `kept/merged/rejected`、代表断言、成员与证据；未报告、版本冲突、歧义和无法判断的项写入 `unresolved/uncertainty`。
2. **脚本只做确定性检查，不用关键词猜语义。**
   - `scripts/case_prepare.py`：把平台输入规范化为按 `source_id + version` 隔离的文本块；复制真实元数据，缺失字段保持缺失；扫描版/无文本层、缺文件、不可读编码明确报 ingestion 问题。
   - `bind.py`：仅当 quote 在指定版本中唯一精确出现时返回 `located`、块 locator 和块内 `[start,end)`；跨版本、空引文、重复引文、来源缺失分别返回 `quote_missing / empty_quote / ambiguous / source_missing`，并以诊断字段提示"仅存在于其他版本"或"同版本其他块"，但不把提示当匹配。
   - `scripts/dedup_candidates.py`：从断言字面/结构信号确定性产生去重候选线索（归一化断言、词面相似度、相同 SPO 键、共享引文），仅提示（`candidate_only: true`、`requires_agent_review: true`、`auto_merge_applied: false`），不把相似当等价、不自动合并、不删除断言；否定/不同剂量会以 caution 信号提示人工审核。
   - `scripts/review_export.py`：调用 `bind.py` 逐条绑定证据与限定条件；校验受控词表、推论前提、支持/反驳策略和 `output_contract`；校验置信字段，缺失/非法时不崩溃，应用保守默认值（低/未决 + 保守 basis + 非空默认 rationale）、标记 `honest_partial`、输出诊断并强制 `partial`，同时输出非权威 `confidence.audit` 结构性诊断（不把作者自评当机器证明）；校验断言关系的受控类型、端点存在、禁止自环、rationale 非空、evidence_id 存在/唯一/已定位/属于端点、方向政策（`supports/refutes/refines` 的 from 侧必须已支持且已定位；等价关系检查否定极性和剂量/限定值冲突；`refines` 限定词方向可疑提示）；保留 `inference_premise` 并把有效关系纳入 `result.json`、`nanopub.json`、`relations.csv`；校验去重决定的重复 ID、悬空成员/证据、无依据丢弃/合并、无 rationale、未定位证据、跨否定/不同剂量合并冲突、同一断言多处合并，关系/去重成员断言均不删除；导出 `result.json`、`nanopub.json`（明确标记 `local_draft_not_registered`，不冒充已注册）、`nanopub.trig`、`assertions.csv`、`evidence.csv`、`relations.csv`、`dedup_decisions.csv`、`dedup_candidates.csv`。
   - `scripts/rdf_trig.py`：从已校验/已导出的 result、sources、assertions、evidence、relations、dedup 自动生成确定性的 W3C RDF 1.1 TriG（`nanopub.trig`），使用 nanopublication 标准命名空间 `http://www.nanopub.org/nschema#` 与 `sub:Head / sub:assertion / sub:provenance / sub:pubinfo` 四个 named graph；明确写入 local/unpublished 状态，不声称 DOI、注册、签名或公开发布；IRI 由规范化导出内容哈希派生，重复导出字节稳定（无时间戳、无随机空白节点）；断言文本、SPO、polarity、claim_type、epistemic_type、confidence 及 basis/默认值/审计码、qualifiers、premises/inference 链接、受控 assertion relations（valid 与 rejected 均如实记录）、去重保留/合并映射（`mergedInto`/`mergedMember`，不删除成员）、证据 verbatim quote、source_id/version、locator、字符起止、role、support relation/rationale，以及仅来自输入的原文 title/authors/year/doi 等元数据；复用 `prov:`/`dct:`/`oa:` 标准词表与本地 `npev:` 术语；缺失元数据不造值并显式记录 `missingMetadataField`；未定位证据不写 OA target 且保持原 binding 状态；空结果/failed 也导出诚实状态。阅读 Agent 不需要新增任何手工字段。
   - `scripts/selfcheck.py`：本地测试绑定合同、合成 20 条断言样例与对抗用例（跨版本、重复引文、错误 locator、无证据支持、缺少前提、合同缺字段、无文本层；新增：缺失/非法置信默认与诚实 partial、高置信无定位证据审计、合法关系链、错误方向、自环、悬空端点/证据、未定位证据、否定/不同剂量等价冲突、真重复合并、重复组/成员 ID、无依据合并/丢弃、候选未审核提示、合法与非法去重决定等）。
3. **文档与样例。** `references/field_dictionary.md` 定义全部字段、置信规则、关系语义、去重流程、状态、诊断码、本地 nanopublication 形态，以及 TriG 的图/术语/字段映射、解析方式与 SPARQL 查询示例；`references/review_checklist.md` 给出主体方向、数值/单位、否定、表格行列、限定条件、置信依据、关系方向和去重审核的人工复核表；`examples/synthetic_case.json` 与 `examples/synthetic_assertions_20.json` 是**明确标注的合成样例**（含 20 条断言及置信块、6 条受控关系、8 条去重决定、1 条被原文反驳、2 条推论、跨版本/歧义/locator 错误示例），不是真实论文或官方隐藏题答案；`examples/demo_commands.md` 是真实可执行命令与标明的合成示例输出（含 `nanopub.trig` 产物与标准库 lint 说明）。
4. **适用范围与限制。** 需要可读取的文本层（纯文本/Markdown/JSON/可抽取 PDF）；PDF 抽取依赖可选 `pdftotext`，扫描版无文本层时只能报告阻塞。`nanopub.trig` 是本地、未发布的 RDF 序列化，不是注册的 nanopublication；隔离环境没有 rdflib 等第三方 RDF 解析器（且禁令禁止联网安装），因此包内只用标准库 tokenizer（`rdf_trig.lint_trig`）做语法结构检查；独立主审另用 rdflib 7.6.0 对合成导出及其测试产物完成解析验证（不是运行依赖，也不改变本地未注册声明）。语义支持、置信等级/依据和关系方向仍是阅读 Agent 的附理由判断，需人工抽查；脚本的数值 lint、复合句提示、关系方向与置信审计仅为复核标记，不构成语义裁决；去重候选只是字面/结构线索，等价/合并决定必须由 Agent 审核并留存理由和已定位证据。

## 好效果

**诚实声明：本作品没有执行平台固定 3 案例，没有与基础 Agent 的官方 A/B 对照或平台评分；公开 GitHub 目录见 `GITHUB_URL.txt`，但公开可访问不代表官方成绩或注册的 nanopublication。**

已完成的本地验证均为合成/对抗材料上的真实命令运行：

- 原有独立契约测试 `tests/contract.py`：10 项绑定检查通过（仅验证定位，不声称语义支持）。
- 新增独立对抗测试 `tests/features_contract.py`：24 项检查通过（置信默认/审计、合法关系链、错误方向/自环/悬空/未定位、真重复合并 vs 否定/不同剂量、重复 ID、无静默删除）。
- `scripts/selfcheck.py`：176 项检查全部通过；覆盖绑定合同、20 条合成断言导出、原对抗用例、置信/关系/去重能力及 TriG 序列化。详见 `evidence/` 运行记录。
- 新增 `tests/trig_contract.py`：65 项检查通过（四图、未发布声明、标识符、字面量转义、证据/关系/去重链接、失败状态与字节稳定）；独立主审用 rdflib 7.6.0 成功解析 20 条断言的合成导出及 34 个已导出测试 TriG，未把本地未发布图写成注册记录。
- 合成 20 条样例实测输出为 `partial`：19/22 条引文精确定位，跨版本 a12、重复引文 a13、locator 错误 a14 被如实标为 `needs_fix/unresolved`，a20 被标为 `contradicted` 而不是支持；20/20 条断言含 authored 置信与 rationale，6/6 条受控关系有效，去重候选 2 簇 9 对全部审核，1 条真重复合并（成员仍保留在导出中）且无自动合并。
- 可复现命令见 `examples/demo_commands.md`；平台实测对比需由评测平台用固定案例生成，本包不预置、不伪造。

相比让模型自由输出一段总结，本 Skill 的可验证改进点是：断言粒度与限定条件显式化、每条证据可回到具体版本与字符区间、定位/支持/推论三态分离、置信依据可复核且缺失时保守降级、断言间受控关系与方向可检查、语义去重候选仅提示且审核决定留痕不删除断言、异常与未决项强制保留、导出结构可被下游直接解析。实际质量增益与效率增益仍需平台对照实验测量。
