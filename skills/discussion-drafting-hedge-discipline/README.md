# discussion-drafting-hedge-prevention — 使用说明

一个可被 Agent 调用的 Skill：从研究记录与来源状态明确的讨论提纲起草科研论文讨论正文，
**在起草时就分清已确立事实、待核实问题与未来建议**，并预防无来源的退让与示弱。

- 入口：`SKILL.md`（`/app/submission/SKILL.md`，含 `name` / `description` frontmatter）
- 实际挂载位置（评测环境）：`/skills/weekly-skill`
- 纯文本资源，无二进制、无符号链接、无凭据、无预先写好的正式案例答案。

## 1. 安装与自检（先跑这个，< 1 秒）

把本目录整体放到宿主期望的位置（评测环境为 `/skills/weekly-skill`），然后：

```bash
python3 /skills/weekly-skill/scripts/precheck.py
```

预期输出形如：

```text
PASS  (0.2 s / 1000 ms budget, 5 checks)
  ok   SKILL.md frontmatter
  ok   resources, scripts and required documents present
  ok   policy schema, statuses and published thresholds
  ok   ledger probe on shipped example
  ok   draft_check round trip and advisory probes
```

`FAIL` 是**安装诊断，不是拒答**：按 `SKILL.md` §2–§6 人工判定后照常起草并交付。
运行环境只需要 Python 3 标准库，无第三方依赖、无网络。

## 2. 文件分工与版本

| 路径 | 作用 | 版本/来源 |
|---|---|---|
| `SKILL.md` | 入口：用途与条件、输入输出与异常、七类来源状态、九条硬规则、五步流程、licence 矩阵摘要、三问判定、公开阈值、交付形态、自查清单、限制 | 本作品 v1.0.0 |
| `resources/hedge-policy.json` | **唯一常量源**：状态、声明映射、词表、必须保留角色、阈值、规则编号、白名单/黑名单。两个脚本只从这里读 | 本作品 v1.0.0，schema `discussion-drafting-hedge-policy/v1` |
| `resources/drafting-protocol.md` | 判定协议：licence 矩阵、三问判定、核心反例、六步流程、**公开阈值表**、账本/报告字段、三案走查、常见误判、词表附录 | 本作品 v1.0.0 |
| `scripts/materials_ledger.py` | 建来源状态账本（建议层，退出码恒 0） | 本作品 v1.0.0，Python 3 标准库 |
| `scripts/polarity.py` | 在各分句匹配结果陈述，定位否定口径丢失 | Python 标准库 |
| `scripts/numeric_direction.py` | 对照材料中的单位、正负号和 p 值比较符 | Python 标准库 |
| `selftest.py` | 运行 `python3 -B selftest.py` 检查局部否定和符号 | 合成示例 |
| `scripts/draft_check.py` | 成稿回读（建议层，退出码恒 0） | 本作品 v1.0.0，Python 3 标准库 |
| `scripts/precheck.py` | 安装自检 < 1 s（缺文件/阈值不一致/探针回归时给出诊断） | 本作品 v1.0.0，Python 3 标准库 |
| `examples/example-case/EX01`、`EX03` | 作者自编合成案例：材料 + 账本 golden + illustrative 交付（明示为例） | 作者自编，2026-12-19 |
| `SUBMISSION.md` | 本题要求的提交说明（好任务 / 好作品 / 好效果） | 本作品 v1.0.0 |
| `VALIDATION.md` | 实际跑过的检查与结果（命令、数值、未验证项） | 本作品 v1.0.0 |
| `GITHUB_URL.txt` | 公开作品链接（首行为链接） | 发布脚本写入 |
| `MANIFEST.txt` | 每个文件的 SHA-256 与字节数 | 由 `tests/regen_manifest.py` 重生成 |

**依赖与来源**：全部脚本仅依赖 Python 3 标准库；判定规则的来源是本题题面声明的
「来源状态明确的讨论提纲」与 `common/output-requirements.md`；本包不含任何组织方材料。

## 3. 调用流程（一个案例）

```bash
# 1) 读案例描述与材料：按 input.json 的 materials[] 与 material_base 解析
# 2) 建账本（建议）
python3 /skills/weekly-skill/scripts/materials_ledger.py \
  --case-json /app/input/case.json \
  --out /app/work/ledger.json --markdown /app/work/ledger.md

# 3) 按 SKILL.md §2/§5 的 licence 矩阵起草，正文写入 /app/work/draft.txt
# 4) 成稿回读（建议）
python3 /skills/weekly-skill/scripts/draft_check.py \
  --draft /app/work/draft.txt --ledger /app/work/ledger.json \
  --case-id C03 --word-range 500-700 --report /app/work/report.json

# 5) 交付：主响应 = 完整讨论正文（draft.txt 的内容），不带标签/来源表/自评表
```

`--word-range` 缺省时按 `hedge-policy.json` 的 `word_ranges_by_case` 取（C01/C02 350–500，
C03 500–700），其余案例回落到 `word_range_default` 350–500；自编示例 EX03 属 500–700，
演示时可显式传 `--word-range 500-700`。

## 4. 脚本输出怎么读

`ledger.json`：每条材料一个 `item`，含 `status`（七类之一）、`status_source`
（`declared` / `inferred` / `default`）、`licence`、`numbers`。`notes` 指出缺失或无法解析的材料。

`report.json`：`verdict` 只有 `clean` / `review`；`counts` 是按规则分类的命中数；
`findings[]` 每条给出规则名、正文定位、引文与理由；`coverage` 给出必须保留角色的覆盖率、
阴性结果留存比例；`words` 给出 CJK 字数与目标区间。

**两类报告都只是提示**：
`review` 不等于稿子不合格，也不等于要停；按 `SKILL.md` §6 三问判定逐条核对后**照常交付**。

## 5. 自查与复用

- 交付前按 `SKILL.md` §9 的六问逐条自查；机器复核用 `draft_check.py`。
- 复用到新案例：只需读新案例的材料并重建账本；词表与阈值无需改写。
- 确需增补词表：同时更新 `resources/hedge-policy.json`、`resources/drafting-protocol.md`
  的 §6 公开阈值表与 §10 词表附录、以及 `SKILL.md` §7 阈值表；`scripts/precheck.py`
  会核对阈值与状态数一致，词表一致性由人工评审。
- 换语言：词表已同时收录中英文标记；新语言只需在 `status_keywords` 与 `declared_status_map` 增补。

## 6. 限制

- 两个脚本是**启发式建议层**，只覆盖可机械核对的项（状态归类、限定来源、数字索引、
  必须保留项、交付形态）；语义终判仍在写作者手里。
- 材料 schema 未公开：`materials_ledger.py` 采用通用解析（JSON 递归取值、Markdown 逐行取条），
  不常见格式会解析不出条目并写进 `notes`；此时以人工阅读材料为准。
- 不做文献事实核查，不联网，不推断未提供的材料，不为凑字数补背景。
- 不接受把判断题当改稿题来交付；本 Skill 的输出始终是**起草后的讨论正文**。

## 7. 失败与恢复

| 失败 | 处理 |
|---|---|
| `precheck.py` FAIL | 缺文件或阈值不一致：按输出逐条修包；修不了也照常起草交付 |
| 账本 `notes` 报材料缺失/不可解析 | 按可用材料起草，正文如实写明缺口与可完成范围 |
| 脚本判错状态 | 以材料声明的状态为准，人工改判，继续 |
| 环境缺 Python | 按 `SKILL.md` §2–§6 人工判定，照常交付 |
| 字数超目标 | 照常交付（编辑目标，不是拒答条件） |

## 8. M02 运行记录由平台采集（选手不另交）

题面把材料分成两块：**M01 由选手提交**（Skill 本体 + 资源 + 使用说明，即本包），
**M02 由平台在 C01–C03 评测过程中自动采集**（六个 B 运行的输入、配置、过程、主结果、
状态与哈希）。本包**不预交任何固定案例答案，也不伪造运行记录**；它提供的可回查口径是：

- 运行时可落 `/app/work/ledger.json` 与 `/app/work/report.json`（结构与字段见
  `resources/drafting-protocol.md` §7），供平台的原始主响应与文件快照一起核对；
- 包内 `MANIFEST.txt` 给出每个资源文件的 SHA-256 与字节数，可验证"提交资源 == 运行资源"；
- 本包的两份自编示例（EX01/EX03）可离线复算到 `verdict=clean` / `verdict=review`，
  复跑命令见 `examples/README.md`。

## 9. 许可与隐私

本 Skill 为本次比赛的作品；示例材料为作者自编合成材料，可随作品一起公开与复现。
包内不含账号、密码、令牌、API Key，也不含组织方案例的材料或答案。
`GITHUB_URL.txt` 指向公开作品目录，提交前应使用未登录窗口确认可访问。
