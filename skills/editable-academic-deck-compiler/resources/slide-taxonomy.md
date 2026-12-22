# 页型分类（declared slide-type taxonomy）

本 Skill 只承认下面 11 种页型。每个页型绑定一个**叙事角色**（role）与**至少一种必需块**
（required block）。不在表里的页型会被 `plan.py` 记一条 `taxonomy_violation` 观察项并映射到
`content`（不丢页、不拒答，规则 A06）。

| slide_type | 角色 role | 中文 | 必需块 | 何时必须出现 | 典型版式 |
|-|-|-|-|-|-|
| `title` | title | 标题页 | 标题 + 汇报元信息 | 总是 | Title Slide / ctrTitle |
| `agenda` | agenda | 目录/路线 | 要点（≤ hierarchy_levels_max 层） | 总是 | Title and Content |
| `background` | background | 背景与问题 | 要点 | 总是 | Title and Content |
| `methods` | methods | 方法 | 要点（可含表/图） | 总是 | Title and Content / Two Content |
| `results_figure` | results_figure | 结果-图 | 图引用（object_id + caption + locator） | 总是 | Two Content / Picture with Caption |
| `results_table` | results_table | 结果-表 | 表格（真实单元格） | 有表格数据时 | Title and Content / Two Content |
| `results_chart` | results_chart | 结果-数据图 | 图表（真实缓存数据） | 有可读数数值时 | Two Content / Blank |
| `comparison` | comparison | 对比 | 要点（建议两列） | 可选 | Two Content |
| `limitations` | limitations | 限制与不确定性 | 要点（不得为空话） | 总是 | Title and Content |
| `conclusion` | conclusion | 结论 | 要点 | 总是 | Title and Content |
| `content` | content | 其他内容页 | 要点 | 可选 | Title and Content |

## 一页一条主张

`claim` 只允许一句话。机器判定：去掉 `Figure N.` / `Table N.` 这类编号前缀后，
句末标点（`。` 或不含数字的 `. `）计数 > 1 → `single_claim_per_page` 观察项
（basis 里给出实际计数与 limit=1）。

`claim_kind` 决定这条主张需要多硬的证据：

| claim_kind | 允许的证据层级上限 | 说明 |
|-|-|-|
| `reported_fact` | 1 | 原文直接陈述的事实/数字，必须有 locator + 原文切片 |
| `derived_value` | 1 | 由原文数字复算得到的值，必须有 locator + 口径 |
| `interpretation` | 2 | 对原文的解释；允许不挂 locator，但要写明依据 |
| `unknown` | 4 | 材料未支持 → 记 `open_gap`，**不补造**，也不让整次运行失败 |

## 页序

页序按上表顺序（`title → agenda → background → methods → results_figure → results_table →
results_chart → comparison → limitations → conclusion → content`）。`plan.py` 数一遍相邻逆序，
出现逆序记 `narrative_order` 观察项（advisory，不阻断）。

## 机器可检的文本规则（全部来自单一常量源）

| 规则 | 阈值键 | 依据形式 |
|-|-|-|
| 标题长度 | `title_max_chars` = 64 | `{field: title_chars, value: n, limit: 64}` |
| 主张长度 | `claim_max_chars` = 180 | 同上 |
| 要点长度 | `bullet_max_chars` = 120 | 同上 |
| 每页要点数 | `bullets_per_page_max` = 7 | 同上 |
| 层级深度 | `hierarchy_levels_max` = 2 | `{field: bullet_level}` |
| 讲稿长度 | `notes_max_chars` = 1200 | `{field: notes_chars}` |
| 正文最小字号 | `body_min_pt` = 14 | `{field: font_size_pt}`（不得靠缩字掩溢出） |
| 标题最小字号 | `title_min_pt` = 24 | 同上 |
| 溢出比 | `overflow_ratio_warn` = 0.95 / `overflow_ratio_critical` = 1.10 | `{field: overflow_ratio}` |

**说明**：要点文字来自材料原文切片 → 需要按 `bullet_max_chars` 截短时，截短发生在**页面文字**
上；`sources[].quote` 仍然是原文切片，由 `evidence_check.py` 独立复检，所以「页面变短」不会
让证据链变短。

**结构化短引文（规则 A17）**：页型把表格/图页当主要内容时，表行本身可能短于 `quote_min_chars`(24)。
这类**完整结构化单元**（表行/表头/图注/标题）在空白归一化后与引文**完全相等**且长度 ≥
`quote_min_chars_structured`(8) 时仍算 `verified`，因此一张紧凑数据表也能给出已验证据映射，
而不是产出“页面上有映射但检不出来”的假阴性。
