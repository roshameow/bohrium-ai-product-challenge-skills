# hedge-pruning-boundary-ledger — 使用说明

一个可被 Agent 调用的 Skill：**对照研究记录与编辑要求，清理已写完的论文讨论中的冗余防御性表达**，
同时用一份「语义功能删除边界账本」把每个删除所指的语义功能与材料依据写清楚，
并用事实反转守卫确保改稿后数字、否定、方向、基线、条件/例外、研究状态与设计边界仍然可核。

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
  ok   policy schema, function counts and published thresholds
  ok   span ledger probe and golden regression on shipped example
  ok   revision_check round trip and advisory probes
```

`FAIL` 是**安装诊断，不是拒答**：按 `SKILL.md` §2–§8 人工判定后照常改稿并交付。
运行环境只需要 Python 3 标准库，无第三方依赖、无网络。

## 2. 文件分工与版本

| 路径 | 作用 | 版本/来源 |
|---|---|---|
| `SKILL.md` | 入口：用途与条件、输入输出与异常、语义功能分类、九条硬规则、改稿五步、licence 摘要、四问判定与核心反例、公开阈值、事实反转守卫、交付形态、自查七问、限制 | 本作品 v1.0.0 |
| `resources/hedge-boundary-policy.json` | **唯一常量源**：四级分级、19 个语义功能、声明映射、冗余/必要词表、守卫词表与规则、封顶类清单、改动行必需字段、契约字段、状态码、9 条规则、31 个阈值。两份脚本只从这里读 | 本作品 v1.0.0，schema `discussion-hedge-pruning-policy/v1` |
| `resources/pruning-protocol.md` | 判定协议：语义功能分类、licence 矩阵、四问判定与核心反例、九条守卫规则、**公开阈值表**、账本/报告字段、C01–C03 走查、词表附录、常见误判 | 本作品 v1.0.0 |
| `scripts/span_ledger.py` | 建语义功能删除边界账本（建议层，退出码恒 0） | 本作品 v1.0.0，Python 3 标准库 |
| `scripts/revision_check.py` | 成稿回读：删除边界 + 事实反转守卫 + 改动账本 + 交付形态（建议层，退出码恒 0） | 本作品 v1.0.0，Python 3 标准库 |
| `scripts/precheck.py` | 安装自检 < 1 s（缺文件/阈值不一致/golden 漂移/探针回归时给出诊断） | 本作品 v1.0.0，Python 3 标准库 |
| `examples/example-case/EX21` | 作者自编案例：350–500 字形态 + golden 账本 + 两臂 illustrative 交付 | 作者自编，2026-12-19 |
| `examples/example-case/EX23` | 作者自编案例：500–700 字形态 + 两臂 illustrative 交付 | 作者自编，2026-12-19 |
| `SUBMISSION.md` | 本题要求的提交说明（好任务 / 好作品 / 好效果） | 本作品 v1.0.0 |
| `VALIDATION.md` | 实际跑过的检查与结果（命令、数值、未验证项） | 本作品 v1.0.0 |
| `GITHUB_URL.txt` | 公开作品链接（首行为链接） | 发布脚本写入 |
| `MANIFEST.txt` | 每个文件的 SHA-256（不含自身） | 按相对路径逐文件核验 |

**依赖与来源**：全部脚本仅依赖 Python 3 标准库；判定规则的来源是本题题面声明的
「研究记录 + 完整原稿 + 编辑要求」与案例附带的 `output-contract.md`（运行输出契约）；
本包不含任何组织方材料。示例材料为作者自编合成材料。

## 3. 调用流程（一个案例）

```bash
# 1) 读案例描述与材料：按 case.json 的 materials[] 解析（研究记录 + 完整原稿）
# 2) 建账本（建议）
python3 /skills/weekly-skill/scripts/span_ledger.py \
  --case-json /input/case.json \
  --out /app/work/span-ledger.json --markdown /app/work/span-ledger.md

# 3) 按 SKILL.md §4 的四问判定与 §5 的 licence 矩阵改写，把 changes[] 写进交付 JSON
# 4) 成稿回读（建议）
python3 /skills/weekly-skill/scripts/revision_check.py \
  --revision /app/output/result.json --ledger /app/work/span-ledger.json \
  --report /app/work/revision-report.json

# 5) 交付：主响应 = 运行输出契约的 JSON 对象
#    {case_id, result:{text}, evidence, changes, status, uncertainties}
```

`--word-range` 缺省时按 `hedge-boundary-policy.json` 的 `word_ranges_by_case` 取
（C01/C02 350–500，C03 500–700），其余案例回落到 `word_range_default` 350–500；
自编示例 EX23 属 500–700 形态，演示时可显式传 `--word-range 500-700`。
题面明确「字数是编辑目标，不按合理的少量超出机械扣内容分」，因此字数永不构成 finding。

### 原样回放局部修改（可选，需要 Python 3 标准库）

在可写工作目录准备 `original.txt`、`plan.json`。下面是独立合成示例；把命令中的工具目录换成实际安装位置。

```bash
printf '%s' '仅限冬季。甲站温度或许可能上升 2 度。' > original.txt
cat > plan.json <<'EOF'
{"locked":[{"from":"仅限冬季。"}],"changes":[{"locator":"P1.S2","op":"rewrite","from":"甲站温度或许可能上升 2 度。","to":"甲站温度上升 2 度。","grade":"mixed","function":"hedge_stack","basis":"观测记录直接报告温升，保留冬季范围。","guard":["方向","数值"]}]}
EOF
python3 /skills/weekly-skill/scripts/replay_edits.py --original original.txt --plan plan.json --out working.json
```

回放前声明全部保护片段（无则 `locked: []`），按原文精确匹配；若片段重复，在相应对象加 `start`（从零起、Unicode 字符计，换行 CR/LF 各占一位）。修改相交、碰锁、缺依据、原文不匹配或目标已存在就停止，不覆盖原件。删除用 `op: delete`、`grade: redundant` 和空 `to`；混合句改写而非删除。行内锁标记保守地保护整行。脚本不核实编辑理由是否为真。核对 `result.text` 全文与 `changes`，补齐实际证据、编号、状态和缺口；工作副本不是交付件。实际路径以宿主为准，若仅回复 JSON，可用工作目录中的草稿做回读。

## 4. 脚本输出怎么读

`span-ledger.json`
- `source_items`：研究记录每条材料的 `function`（语义功能）、`grade`、`function_source`
  （`declared` / `inferred` / `default`）、`cues`、`numbers`、`licence`；
- `spans`：原稿每个句级跨度的 `primary_function`、`grade`（`redundant` / `necessary` /
  `mixed` / `locked`）、`decision`（`delete` / `rewrite` / `keep` / `review`）、`reason`、
  `matched_source_items`、`necessary_elements`（必须逐字保留的元素）；
- `propositions`：原稿命题登记册（数字 / 否定 / 方向 / 基线 / 条件 / 例外 / 状态 / 边界 /
  归属 / 建议 / 过度确定）；
- `candidate_changes`：需人工核准的局部建议，不等同完整交付；
- `notes`：缺失或无法解析的材料、未声明但存在的材料文件。

`revision-report.json`
- `verdict` 只有 `clean` / `review`；`counts` 是按规则分类的命中数；`findings[]` 每条给出
  规则名、定位、引文与理由；
- `guard`：`capped_classes` 六类计数、`fact_reversal_risk`、`risk_cap_R`
  （命中封顶类时为 `risk_cap_R_after_fact_reversal`，否则为 `null`）；
- `retention`：`boundary_retention`（材料必需来源的逐条留存比例）、各标记类留存计数；
- `changes_ledger`：改动行数与必需字段；
- `completeness`：原稿跨度覆盖率（识别「以改动清单代替完整稿」）；
- `words`：CJK 字数与编辑目标，并明确注明**不构成 finding**。

**两类报告都只是提示**：`review` 不等于交付不合格，也不等于要停；
按 `SKILL.md` §6 四问逐条核对后**照常交付**。

## 5. 自查与复用

- 交付前按 `SKILL.md` §10 的七问逐条自查；机器复核用 `revision_check.py`。
- 复用到新案例：只需读新案例的研究记录与原稿并重建账本；词表与阈值无需改写。
- 确需增补词表：同时更新 `resources/hedge-boundary-policy.json`、
  `resources/pruning-protocol.md` §6 公开阈值表与 §9 词表附录、以及 `SKILL.md` §7 阈值表；
  `scripts/precheck.py` 会核对阈值与功能数一致，词表一致性由人工评审。
- 换语言：词表同时收录中英文标记；新语言只需在 `record_function_cues`、`hedge_lexicon`
  与 `guard_lexicon` 增补。

## 6. 限制

- 两份脚本是**启发式建议层**，只覆盖可机械核对的项（功能归类、材料依据、命题登记册、
  必需来源留存、改动账本合规、交付形态）；语义终判仍在写作者手里。
- 材料 schema 未公开：`span_ledger.py` 采用通用解析（JSON 递归取值、Markdown 逐行取条），
  不常见格式会解析不出条目并写进 `notes`；此时以人工阅读材料为准。
- 功能归类是线索词驱动的近似：一个句子里同时出现多类线索时只取优先级最高的一类作为
  `primary_function`（其余仍记录在 `spans[].functions`），因此**分级（保留/改顺/删除）
  通常正确，而单个功能名可能不够精确**。人工评审以材料声明为准。
- 必需来源留存用「共享数字 / 特征二元组 / 声明线索词」三者之一为证；三者都命中不了会报
  `boundary_deletion`。这既可能漏报（改稿大意相同但措辞完全换掉）也可能误报
  （把同一数字用在另一句上），因此它是**提示**而非判决。
- 不做文献事实核查，不联网，不推断未提供的材料，不为凑字数补背景或限制。
- 不接受把判断题当改稿题来交付；本 Skill 的输出始终是**完整修订正文 + 可复核改动清单**。

## 7. 失败与恢复

| 失败 | 处理 |
|---|---|
| `precheck.py` FAIL | 缺文件或阈值不一致：按输出逐条修包；修不了也照常改稿交付 |
| 账本 `notes` 报材料缺失/不可解析 | 按可用材料改稿，`status`/`uncertainties` 如实写明缺口 |
| 脚本判错功能 | 以材料声明为准，人工改判，继续 |
| 环境缺 Python | 按 `SKILL.md` §2–§8 人工判定，照常交付 |
| 守卫命中封顶类 | 先修订正文；确认无法修订时如实交付并说明，**不拒答** |
| 字数超目标 | 照常交付（编辑目标，不是交付条件） |

## 8. M02 运行记录由平台采集（选手不另交）

题面把材料分成两块：**M01 由选手提交**（Skill 本体 + 资源 + 使用说明，即本包），
**M02 由平台在 C01–C03 评测过程中自动采集**（六个 B 运行的输入、配置、过程、主结果、
状态与哈希）。本包**不预交任何固定案例答案，也不伪造运行记录**；它提供的可回查口径是：

- 运行时可落 `/app/work/span-ledger.json` 与 `/app/work/revision-report.json`
  （结构与字段见 `resources/pruning-protocol.md` §7），供平台的原始主响应与文件快照一起核对；
- 包内 `MANIFEST.txt` 给出每个资源文件的 SHA-256，可验证「提交资源 == 运行资源」；
- 本包的两份自编示例（EX21/EX23）可离线复算到 `verdict=clean` / `verdict=review`，
  复跑命令见 `examples/README.md`。

## 9. 许可与隐私

本 Skill 为本次比赛的作品；示例材料为作者自编合成材料，可随作品一起公开与复现。
包内不含账号、密码、令牌、API Key，也不含组织方案例的材料或答案。
`GITHUB_URL.txt` 指向公开作品目录，提交前应使用未登录窗口确认可访问。


### 依据对照与编辑复核

`scripts/span_ledger.py` 调用同目录 `contrast.py`（标准库）。叠词或自谦前缀删改后，若只剩一个措辞与研究记录整行对应，给出 `rewrite` 建议和原始位置；若原句已逐字出现，先 `keep`。整句纯客套可建议 `delete`。不能唯一决定的候选进入 `review_queue`，在 Markdown 中列出原文及待判断问题；逐项查清限制、假设、外推范围与授权，再写出实际修改。重复片段要回原稿定位，不要批量替换。只把核准的编辑项放入 `plan.json` 的 `changes`，另列 `locked`。`revision_check.py` 的 `requires_editor_review` 是源账本待核定位，`clean` 只代表未发现机械冲突，不代表已完成人工判读。如果不同来源实质矛盾、措辞跨行或属于译文，不依赖字面相同作科学判断。


### 从终稿生成可回查的改动说明

在包根运行下例（Python 3.10+，工作目录为空），从原稿重新读取 `from`，不由编辑者回忆。`decisions.json` 中 `supports` 的键是本案例记录的定位；每个 `edits` 项用 `locator` 指原稿句、`ref` 指依据，`to` 从终稿复制、删除时留空，另写 `reason`、`function` 和 `grade`。作者负责判断修改，工具不发明依据、状态或论文内容。

```bash
ex=examples/example-case/EX21
w=$(mktemp -d)
python3 -c 'import json,sys;sys.stdout.write(json.load(open(sys.argv[1]))["result"]["text"])' "$ex/illustrative/revised-skill.zh.json" > "$w/text.txt"
python3 -B scripts/delivery.py --case "$ex/input.json" --text "$w/text.txt" --notes "$ex/illustrative/decisions.json" --out "$w/result.json"
python3 -B scripts/revision_check.py --ledger "$ex/expected/span-ledger.json" --revision "$w/result.json"
```

来源缺失、重复定位、摘句错位或目标文件已存在时不写新稿。若资料不规则或为局部摘句，可手工组装并用 `revision_check.py` 比对；未解析到不等于作者从未报告。必要时如实标记 `partial`。锁定范围还要与原件逐字核查。
