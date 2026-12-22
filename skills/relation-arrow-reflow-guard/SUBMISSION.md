# SUBMISSION — 关系图的箭头校正与版面重排（G02）

本文件即提交包根目录固定的 `SUBMISSION.md`（文件名固定、不改名、不放子目录）。

## 好任务

**适用对象与场景**：科研论文中的流程图、框架图、机制示意图——由节点（对象/步骤）和
带箭头的连线（关系/作用方向）构成的**关系图**。典型场景：改图时箭头连错对象或画反方向；
把横版改成竖版（或反之）时节点、连线和文字挤在一起互相遮挡；重排后必须完整保留输入
给定的科学关系。

**典型输入**：已有关系图图片（`original.png`）、节点与关系清单（`relations.json`，含
正确端点、箭头方向 `directed/both/none` 与含义）、允许修改范围与目标版面要求
（`capability_scope.json` / `task.md`）。

**期望产出**：真实可用的修正并重排后的关系图 `figure.png`、逐项实测的修改说明
`changes.md`、符合平台统一约定且包含 `case_id` 与案例 `output_contract` 全部字段的
`result.json`。

**明确不处理**：不负责发现生物机制或判断新的科学结论（正确关系完全由输入直接给出）；
不得靠删除节点、标签或关系腾出空间；不做非关系图（柱状图/热图/显微图）的局部改色；
不做 OCR/目标检测（观察由多模态 Agent 读图填写）；不渲染位图（图稿由图像模型产出）。

**为什么值得做**：箭头方向与端点错误、重排遮挡是科学关系图最常见的两类结构性缺陷，
一旦交付图与正文关系不一致就会误导读者；把「关系核对 → 方向修正 → 确定性重排 → 成品
读回/像素实测 → 诚实弃权」做成可复用 Skill，能把一次性的改图变成可复核、可复跑的交付，
并且在高价值图形题（本题 123 次尝试、中位 98 分）上提供可机检的证据链。

## 好作品

**分工**：

- `SKILL.md`：入口（有效 `name: relation-arrow-reflow-guard` + `description`），给出
  7 步工作流、`observed.json`/`readback.json` 结构、8 类方向 outcome、18 条检查、
  严重度矩阵、公开常量总表、失败策略与限制。
- `resources/relation-policy.json`：**单一常量源**（全部阈值/枚举/严重度矩阵/A-B 权重/
  预算/包体限制/18 条规则 A01–A18）；其余文档只解释不重复定义。
- `resources/relation-protocol.md`、`arrow-observation-rules.md`、
  `layout-reflow-rules.md`、`image-model-prompt-library.md`、`failure-policy.md`：
  判据协议、观察/读回规则、版面重排规则、图像模型提示词模板、失败与弃权处置表。
- `scripts/relation_guard.py`（`inventory / plan / render / finalize / check`）：
  规范化 `relations.json`、按 8 类 outcome 审计原图观察、生成修正指令 + `prompt.md`
  与弃权记录；`render` 把 `plan.json` 确定性地画成 `figure.png`（节点框 + 标签 + 全部
  声明关系与箭头；弃权关系只画连线不画箭头；多余连线移除；跨层关系走侧边折线）；
  按案例 `output_contract` 组装 `result.json`。
- `scripts/layout_engine.py`：确定性分层版面规划（最长路径分层 + 前驱重心排序 +
  标签宽度估算 + 重叠迭代缩小到 0），支持 `portrait`/`landscape`。
- `scripts/reflow_verify.py`：成品像素实测（尺寸/朝向/空白覆盖率/与原图差异）+
  成品读回审计 + 18 检查（每条 finding 带 `{field, offending_value, limit, severity}`）+
  生成 `changes.md` 与 `verification.json`；V17 的契约判定与 `finalize` 共用同一套
  「字段名→产物路径」回退，两处结论一致。
- `scripts/result_check.py`：结果回读（契约字段、产物存在与哈希、status 与证据一致）。
- `scripts/pngkit.py`：纯标准库 PNG 编解码与差异工具（无 NumPy/PIL）。
- `scripts/precheck.py`（<1 s 安装自检，含常量漂移检测）、`self_test.py`（确定性行为
  自检）、`resource_guard.py`（~3× 示例资源守卫）、`ab_harness.py`（同输入示意 A/B）。
- `tests/`：形状矩阵（13 形状）、包审计与 MANIFEST 校验、题面行缺口矩阵、fixtures。
- `examples/`：作者自编 synthetic 示例（EX01 含弃权 / EX02 横改竖），输出标明为示意。

**主要步骤与判断规则**：① 清点输入并哈希；② `relations.json` 规范化为唯一事实来源；
③ 观察原图（`arrowhead_at ∈ {to, from, both, none, unknown}`）→ 分类为
`ok / reversed / arrowhead_mismatch / endpoint_wrong / missing_edge / extra_edge /
direction_unknown / observation_missing`；④ 对 `direction_unknown` **只弃权不猜测**；
⑤ 生成版面规划与 `prompt.md`，并用 `relation_guard render` 把 `figure.png` **确定性落盘**
（纯标准库 PNG；图像模型只在此底版上润色，缺模型也能交付）；⑥ 对成品写 `readback.json` 并跑
`reflow_verify.py` 实测；⑦ 按案例 `output_contract` 组装并回读 `result.json`。
严重度由公开矩阵推导；`status` 三值（`answered`/`partial`/`input_error`）与证据严格一致，
所有脚本恒 exit 0（顾问层，无 strict 闸门）。

**如何调用并复用到新案例**：按 `SKILL.md` 7 条命令即可在任意 cwd 运行；新案例换
`relations.json` / `capability_scope.json` / `output_contract` 即自动适配（方向同义词、
节点 dict、缺节点合成、目标朝向来源优先级）；换阈值只改 `resources/relation-policy.json`
（`precheck.py` 抓常量漂移）。

## 好效果

**实际验证过的（均为本包确定性脚本实测，可复跑）**：

| 验证 | 实测结果 |
|---|---|
| `examples/EX01` 端到端（横版保持，E5 方向不可判定） | `status=partial`、17/18 检查；V14 因 E5 诚实弃权而失败（`edge_direction_match_ratio=0.833333`）；成品 320×220，与原图改动 1196 像素（0.016989），非空白覆盖率 0.135227；节点/标签读回覆盖 1.0；5 条修正 + 1 条弃权 + 1 条多余连线移除 |
| `examples/EX02` 端到端（横改竖，7 条关系全部可判定） | `status=answered`、18/18 检查；成品 240×360（高/宽 1.5）；读回节点/标签覆盖 1.0、方向一致比 1.0、多余连线 0、重叠 0 |
| 确定性 | 两个独立工作目录复跑 EX01：`verification.json`/`changes.md`/`result.json`/`prompt.md` 逐字节一致 |
| 失败分支 | 8 个分支（缺图、读回缺失、朝向不符、方向错、多余连线、重叠+缺节点、契约缺字段、成品方向 unknown）全部如实 `partial` 并给出对应 S1/S2 发现；缺输入时所有入口仍 exit 0 |
| 示意 A/B（同输入、公开权重，**非官方分数**） | EX02：arm A 47.143 → arm B 100.0，delta 52.857（`illustrative/ab.json` 标 `illustrative:true`） |
| 安装自检 | `precheck.py` PASS 175/175，< 1 s（见 `VALIDATION.md` 的实测毫秒数） |
| 图稿底版 `render`（作者自编合成案例：6 节点 / 7 关系 / 横改竖） | 600×900 竖版、16,786 B、ink 0.085765；挂钟 236–269 ms、峰值 RSS 59.33 MiB；同一 `plan.json` 3 次渲染**逐字节一致**；端到端 18/18、`status=answered` |
| 弃权底版（同一案例，E6 方向被遮挡） | 探针量到 E6 两端均 3 px（**无箭头**，不猜方向）；`abstentions` 含 E6；17/18、`status=partial`（只 V14 S1） |
| 行为自检 / 形状矩阵 / 资源守卫 / 包审计 / 缺口矩阵 | 见 `VALIDATION.md`（全部为实跑回执） |

**仍会失败或有限制的情况**：

- 不做视觉语义识别：`observed.json`/`readback.json` 必须由多模态 Agent 读图填写；
  缺读回 → V13/V14 失败、`status=partial`（不会伪造通过）。
- 方向不可判定时诚实弃权 → 即使其余全对，成品读回仍有 unknown 时 V14 失败、`status=partial`
  （EX01 即如此），不把未判定写成已通过。
- PNG 仅支持 8-bit 非隔行子集（颜色类型 0/2/3/4/6）；16-bit/隔行/APNG 记不可读、不猜像素。
- 合成示例图是矩形节点+箭头，不代表真实论文插图的视觉复杂性；真实效果依赖图像模型与
  多模态读回质量，本包不声称任何官方分数或隐藏案例结果。
- 底版渲染的文字排版依赖环境字体：有 PIL + CJK 字体时真排中文（记录字体 sha16）；
  否则退化为纯标准库 5×7 ASCII 字模，CJK 标签只保留框体，未渲染字符如实列进
  `render_report.text.missing_glyphs`，由图像模型补排版。
- 未做：图像模型端到端真实调用（示例成品由确定性合成渲染生成并按实测验证）；
  组织方固定案例/白板对照/官方分数（不含、不猜测）；非关系图类型的处理。

**不做未做过的检查**：以上验证全部由包内确定性脚本实跑得到回执；本 SUBMISSION 只写实际做过的验证，**不编造**基准分数，也**不捏造**任何未完成的软件检查或科学数据。

**凭证**：`SUBMISSION.md` 与包内其他任何文件都不含账号、密码、令牌或 API Key。
