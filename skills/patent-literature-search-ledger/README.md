# patent-literature-search-ledger — 使用与方法说明

一个可被 Agent 调用的 Skill：把一次**专利与技术文献检索**变成可复核的证据台账 —— 号码规范化、
同族归并（简单族/扩展族）、法律状态来源与查询日期、可解释检索式、授权分级与降级、候选筛选与风险分级。

- 入口：`SKILL.md`（对应 `/app/submission/SKILL.md`，含 `name` / `description` frontmatter）
- 实际挂载位置（评测环境）：`/skills/weekly-skill`
- 纯文本资源，无二进制、无符号链接、无凭据、无预先写好的正式案例答案。

> 边界：不写专利申请文件、不做侵权判定或 FTO 结论、不做专利价值评估，不替代专利律师或法律意见。

## 1. 安装与自检（先跑这个，< 2 秒）

把本目录整体放到宿主期望的位置（评测环境为 `/skills/weekly-skill`），然后：

```bash
python3 /skills/weekly-skill/scripts/precheck.py
```

预期输出形如：

```text
PASS  (< 2000 ms budget, 67/67 checks)
  ok   SKILL.md frontmatter
  ok   present: patent-search-policy.json
  ...
```

`FAIL` 是**安装诊断，不是拒答**：按 `SKILL.md` 与 `resources/search-protocol.md` 的规则人工执行后
**照常交付**。

## 2. 文件分工与版本

| 路径 | 作用 | 版本/来源 |
|---|---|---|
| `SKILL.md` | 入口：用途与条件、运行契约、六步流程、公开阈值表、输出契约、失败处理、自查 | 本作品 v1.1.0 |
| `resources/patent-search-policy.json` | **唯一常量源**：office/kind code/号码规则/同族规则/状态与来源分级/授权分级/决策与角色/必覆盖 facet/检索字段逻辑/阈值/规则 R01–R10 | 本作品 v1.1.0，schema `patent-literature-search-policy/v1` |
| `resources/search-protocol.md` | 判定协议：规则、licence 矩阵、检索式逻辑、**公开阈值表 §6**、台账/报告字段、EX01 走查、常见误判、自查清单 | 本作品 v1.1.0 |
| `scripts/patent_ledger.py` | 建账本 + 产出契约形态 result.json（建议层，退出码恒 0） | 本作品 v1.1.0，Python 3 标准库 |
| `scripts/text_extract.py` | 文本/OCR 抽取：号码、带行定位的权利要求版本、DOI 技术文献、页/合并 OCR 边界（建议层，退出码恒 0） | 本作品 v1.1.0，Python 3 标准库 |
| `scripts/query_plan.py` | 生成可解释的专利/**技术文献**检索式记录（建议层，退出码恒 0） | 本作品 v1.1.0，Python 3 标准库 |
| `scripts/result_check.py` | 结果回读（建议层，退出码恒 0；`verdict` 只有 `clean`/`review`） | 本作品 v1.1.0，Python 3 标准库 |
| `scripts/precheck.py` | 安装自检 < 2 s（缺文件/阈值不一致/探针回归时给出诊断） | 本作品 v1.1.0，Python 3 标准库 |
| `examples/example-case/EX01/` | 作者自编合成案例：材料 + golden 台账 + 两臂 illustrative **示意输出**（每份输出文件都带 `illustrative_notice` 并标明为示例） | 作者自编，2026-12-19 |
| `SUBMISSION.md` | 本题要求的提交说明（好任务 / 好作品 / 好效果） | 本作品 v1.1.0 |
| `VALIDATION.md` | 实际跑过的检查与结果（命令、数值、未验证项） | 本作品 v1.1.0 |
| `GITHUB_URL.txt` | 公开作品链接（首行链接；第二行为本次提交目录内的相对文件路径） | 由发布流程写入 |
| `MANIFEST.txt` | 每个文件的 SHA-256 与字节数 | 由 `tests/regen_manifest.py` 重生成 |

**依赖与来源**：全部脚本仅依赖 Python 3 标准库，无第三方包、无网络。号码规则、同族口径、状态来源
分级与授权分级的口径来源是本题题面与专利检索通行口径（INPADOC 型同族、kind code、官方登记簿）；
本包不含任何组织方材料。**资源限制**：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总计 ≤2 MB、
无符号链接（平台预检口径）。

## 3. 调用流程（一个案例）

```bash
# 1) 读案例与材料：按 input.json 的 materials[] 与 material_base 解析
python3 /skills/weekly-skill/scripts/patent_ledger.py \
  --case /input/case.json --out /app/work/ledger.json --markdown /app/work/ledger.md \
  --result /app/output/result.json

# 2) 生成可解释检索式记录（可单跑，便于复用）
python3 /skills/weekly-skill/scripts/query_plan.py \
  --brief /input/case.json --out /app/work/query-plan.json --markdown /app/work/query-plan.md

# 3) 人工按 SKILL.md / search-protocol.md 复核号码、同族、状态来源、授权分级
# 4) 回读
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/ledger.json \
  --case /input/case.json --report /app/work/report.json
```

- 图像传真（PDF 无文本层）：用宿主 OCR 工具按页抽取，输出 `stem.txt`（或 `--ocr-dir <dir>`），
  并把抽取质量记为 `ocr`；合并 OCR 的文档保留页边界标记，不静默修补。
- 文本 / OCR 材料会自动进入 `text_extract.py` 的抽取：抓出号码、`What is Claimed Is:` 等权利要求块
  （带 `file#Lstart-Lend` 行范围定位）、DOI 文献行、页标记与合并 OCR 标记；也可单独跑：
  `python3 /skills/weekly-skill/scripts/text_extract.py --case /input/case.json --out /app/work/text-extract.json`。
- `--out-dir` 可以一次写 `ledger.json`；`--result` 单独产出契约形态结果。
- `query_plan.py` 需要 JSON 主题简报（`concepts`/`assignees`/`citation_seeds`/`sources`）；
  非 JSON 简报会退化为“无法结构化解析”的 notes，不报错。

## 4. 脚本输出怎么读

`ledger.json`：`claim_version_ledger` 每条权利要求一个条目（`source_version` = grant/publication/wo_ocr/supplied，
`source_locator`、`line_start`/`line_end`/`page`）；`ocr_boundary_ledger` 每份 OCR/传真材料一条
（`page_markers`、`merged_ocr_boundary`、`boundary_retained`、`boundary_note`）；`five_questions` 给出题面
五问的答案与依据定位；`corpus` 汇总材料/记录/权利要求版本/号码与主题查询/合并 OCR 边界计数。
`identifier_ledger` 每条号码一个条目（`format=canonical|suspect|unparsable` 与 `issues`）；
`family_ledger` 先给 `member_rule`（simple/extended/exhaustiveness/note），再给 `simple_families` 与
`extended_families`；`status_ledger` 每条带 `source_class`、`registry_basis`、
`registry_check_required`、`query_date`、`evidence_strength`；`authorization_ledger` 给分级与降级；
`query_ledger` 给检索式记录；`candidate_ledger` 给 decision/role/rank_key/evidence_locators；
`coverage` 与 `risk` 给覆盖缺口与人工复核建议。

`report.json`：`verdict` 只有 `clean` / `review`；`counts` 是逐规则命中数；`findings[]` 每条给规则名与定位；
`effectiveness_shaped` 给出题面「实际效果 40 分」四个子项的形状分与 `score_inputs` 中间量。

**两类输出都只是提示**：`review` 不等于结果不合格，也不等于要停；按规则逐条核对后**照常交付**。

## 5. 自查与复用

- 交付前按 `resources/search-protocol.md` §12 的八问逐条自查；机器复核用 `result_check.py`。
- 复用到新案例：只需把新案例的材料交给 `patent_ledger.py`；口径、阈值与词表无需改写。
  `query_plan.py` 可直接复用到任何“概念 + 分类号 + 申请人 + 引证”的主题简报。
- 确需增补口径（例如新增 office）：同时更新 `resources/patent-search-policy.json`、
  `resources/search-protocol.md` §6 与 `SKILL.md` 的公开阈值表；`precheck.py` 会核对阈值一致性。
- 可分享价值：本包沉淀的是**可复用的号码规则、同族归并口径、状态来源分级、检索字段逻辑与
  授权降级清单**，可被其他检索/查新流程直接引用。

## 6. 限制

- 三个脚本是**启发式建议层**，只覆盖可机械核对的项（号码规范化、同族分组建、状态来源分类、
  检索记录字段、授权分级存在性与契约字段）；语义终判仍在检索人手里。
- 不联网、不做全球查全、不声称最新覆盖；`exhaustiveness` 一律 `observed_only`。
- 材料 schema 可能变化：抽取器先找命名容器（`patents`/`records`/`papers`/`queries`/`sources`），
  再按对象形状分类；**匹配不上的一律写进 `notes`，绝不静默丢弃**。
- 文本/OCR 抽取是启发式：权利要求块以公开起始标记（`What is Claimed Is:` / `We claim:` / `权利要求`）
  定位，逐条上限 `max_claims_per_document`、号码上限 `max_text_numbers_per_material`、文献上限
  `max_text_papers_per_material`（均在 `patent-search-policy.json` 与协议 §6 公开）；OCR 文本按原样保留
  页边界与合并边界，不做静默重排。
- 官方承认法律状态存在滞后；本 Skill 只记录来源与查询日期并给出核对动作，不替官方下结论。
- 不接受把“检索记录”当“检索结果”交付：未执行的检索式一律 `executed=false`。

## 7. 失败与恢复

| 失败 | 处理 |
|---|---|
| `precheck.py` FAIL | 缺文件或阈值不一致：按输出逐条修包；修不了也照常交付 |
| 材料不可读 / 非 UTF-8 | 记 `extraction_quality=unreadable` 与影响，不推断内容 |
| PDF 无文本层 | 用宿主 OCR 工具按页抽取；标 `ocr` 与合并边界；没有 OCR 就标 `requires_ocr` |
| office 前缀不在公开表 | 保留原号码、`format=suspect`、写入 `manual_review` 请求确认 |
| 号码冲突 | 分开成簇 + `manual_review`，不静默归并 |
| 状态只有转载页 | `registry_basis=false`、`registry_check_required=true`、强度 ≤ `weak` |
| 完全没有状态字段 | `unknown` + `not_supplied` + 推荐登记系统 |
| 需登录/受限库 | `red` 分级：不查询、不聚合、不展示；交持许可账号的人工流程 |
| 检索无命中 | 空结果 + 覆盖缺口，绝不说“没有文献” |
| 契约字段未知 | 保留实质结果，已知字段映射，未知字段写进 `contract_conformance.missing` |

## 8. 运行记录由平台采集（选手不另交）

题面的模型/来源/案例版本、运行时、预算与真实原生日志**由平台记录**；本包不预交任何固定案例答案，
也不伪造运行记录。本包提供的可回查口径是：

- 运行时落 `/app/work/ledger.json`、`/app/work/report.json`（字段见 `resources/search-protocol.md` §7）；
- 包内 `MANIFEST.txt` 给出每个资源文件的 SHA-256 与字节数，可验证“提交资源 == 运行资源”；
- 作者自编示例 EX01 可离线复算：golden 台账逐字节一致、两臂 illustrative 输出可被判为
  `review`/`clean`（复跑命令见 `examples/README.md`）。

## 9. 许可与隐私

本 Skill 为本次比赛作品；示例材料为作者自编合成材料，可随作品一起公开与复现。
包内不含账号、密码、令牌、API Key，也不含组织方案例的材料或答案。
`GITHUB_URL.txt` 指向公开作品目录，提交前应使用未登录窗口确认可访问。
