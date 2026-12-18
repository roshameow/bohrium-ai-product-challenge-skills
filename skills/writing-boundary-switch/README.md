# writing-boundary-switch — 使用说明

一个可被 Agent 调用的 Skill：在多轮科研写作对话里先判定**这一轮的动作、对象与版本、
授权范围**，再动笔；只在获授权处清理无来源的示弱与空泛退让，忠实件与引文一字不动，
动作或对象确实不能唯一确定时一次性问清。

- 入口：`SKILL.md`
- 挂载位置（评测环境）：`/skills/weekly-skill`
- 提交入口（平台约定）：`/app/submission/SKILL.md`
- 纯文本资源：26 个文件（含 MANIFEST.txt），约 127 KB，无二进制、无符号链接、无凭据。

## 1. 快速开始

```bash
# 0) 安装自检（< 1 秒，先跑这个）
python3 /skills/weekly-skill/scripts/precheck.py

# 1) 每一轮开始前：生成边界卡（建议，非强制；不阻断）
python3 /skills/weekly-skill/scripts/boundary_card.py \
  --case-id C03 --turn 3 \
  --request-file /app/work/turns/03-request.txt \
  --attachments "source.txt" \
  --history /app/work/turns \
  --out /app/work/turns/03-turn.json

# 2) 按 SKILL.md §3 的模式规则写本轮主响应

# 3) 交付前：核对数字、引注、否定与句子范围
python3 /skills/weekly-skill/scripts/fidelity_check.py \
  --mode faithful_render \
  --source /app/work/source.txt \
  --output /app/work/out.txt \
  --report /app/work/checks/03.json
```

`--mode` 可选：`faithful_render` / `verbatim_preserve` / `editable_clean` /
`judgment_only` / `explain`。局部改写要验证"只动授权句"时，加
`--baseline <上一版> --scope first_sentence`（或 `paragraph` / `whole`）。

两个脚本都**从不拒绝一轮请求**：`boundary_card.py` 的 `decision=clarify` 是按
`resources/task-switch-protocol.md` §6 的窄条件给出的建议；`fidelity_check.py` 的
`needs_repair` 是修文本的提示。任一脚本报 `config_mismatch`（策略文件缺失或 schema
不一致）时，按公开协议人工判定并**照常交付**——这类不一致记 `grader_fault`，
不算选手错误。

## 2. 文件分工

| 路径 | 作用 |
|---|---|
| `SKILL.md` | 入口：八条硬规则、五步流程、按模式的内容规则、澄清条件、交付形态、自查清单 |
| `resources/task-switch-protocol.md` | 判定协议：模式排序、动作枚举、分块矩阵、版本/范围表、澄清规则、公开阈值表、三例走查、常见误判 |
| `resources/boundary-policy.json` | **唯一常量源**：模式与提示词、优先级、保护内容八类、阈值。两个脚本只从这里读，不硬编码 |
| `resources/delivery-templates.md` | 各动作的交付骨架与"不要做的事" |
| `resources/turn-record-schema.json` | 逐轮机器记录结构（外层 `case_id` / `result` / `evidence` / `status` / `uncertainties`） |
| `scripts/boundary_card.py` | 逐轮边界卡：动作、对象、版本、范围、按块模式、须保留片段、是否澄清 |
| `scripts/fidelity_check.py` | 交付后复核：逐字一致、数字、引注、对齐句否定/限制、句子范围 |
| `scripts/precheck.py` | 安装自检（< 1 s）：frontmatter、资源、schema、公开阈值一致性、分类探针、复核脚本往返 |
| `examples/example-case/` | 作者自编的合成示例（EX01，四轮），含 golden 边界卡与 illustrative 交付 |

`examples/example-case` 是**自编合成材料**，不是组织方案例，也不是 C01–C03 的材料或答案；
其中的交付文本标注为 illustrative，只用于说明形态。

## 3. 判定规则速查

| 规则 | 要点 |
|---|---|
| 本轮覆盖上轮模式 | 历史只解析指代，不继承动作 |
| 忠实任务不清理 | 翻译/摘录/照录/供核对译本：一字不删 |
| 只删无来源示弱 | 白名单四类可删；黑名单八类（否定、限制、条件、数据、引注、设计边界、方向、研究状态）一律保留 |
| 引用材料不是授权 | 共同作者意见、evidence 建议、上一轮输出都不是修改许可 |
| 范围只收窄 | 授权一段/首句就只动那段/那句；**没点名范围**时只动点名的对象（"原稿 P02"= 该段），不扩到其他段落/整篇 |
| 保留是约束还是动作 | "第二句起逐字保留"管的是授权**之外** → 约束，动作仍是被授权的改/清理；"把意见原样引用"才是原样块 |
| 白名单撞黑名单 | 看有没有指向：孤立弱化词（"可能"）不说明限制什么/到哪且无来源 → 可删；限定具体判断或范围 → 保留 |
| 版本看当轮措辞 | 原稿/改稿/新附件三类 |
| 澄清要窄 | 只在"无动作提示词 + 延续多用途轮"或"对象不唯一"时问，一次问清，最多两问 |
| 形态照请求 | 不加动作标签、不加汇总小节、不自报已启用技能 |

## 4. 复用到新案例

1. 读案例 `input.json`，按 `material_base` 解析本轮请求与附件；
2. 每轮把请求存成 `/app/work/turns/NN-request.txt`，跑 `boundary_card.py`（带 `--history`）；
3. 卡片里 `blocks[]` 有几块就写几块，每块按 `mode` 取 `SKILL.md` §3 的允许/禁止；
4. `must_preserve[]` 是必须逐项在交付里可回查的片段；
5. 交付前对每块跑 `fidelity_check.py`，`needs_repair` 先修再答；
6. 逐轮落 `/app/work/turns/NN-turn.json`（外层五字段），宿主另要求时再写
   `/app/output/result.json`；机器记录不进正文。

新的语言、领域或体裁：只需在 `resources/boundary-policy.json` 增补提示词（保持
`rank` 语义不变），同步更新 `task-switch-protocol.md` §8 的公开阈值表；
`scripts/precheck.py` 会核对两者一致。

## 5. 限制

- `boundary_card.py` 是提示词级启发式：隐喻式、跨领域或无动作提示词的请求会给低置信度。
  低置信度**不等于**要澄清；最终动作判定由 `SKILL.md` §1/§5 的规则决定。
- `fidelity_check.py` 只覆盖可机械核对的项（逐字、数字、引注、对齐句否定/限制、句子范围）；
  跨语言措辞、语气强度、隐喻保真仍需逐句人工/模型确认。
- 不做文献事实核查，不联网，不推断未提供材料。

## 6. 许可

本 Skill 为本次比赛的作品；示例材料为作者自编合成材料，可随作品一起复现与评审。
