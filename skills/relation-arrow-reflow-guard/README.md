# relation-arrow-reflow-guard — 关系图的箭头校正与版面重排（G02）

一个**离线、纯标准库**的 Skill 包：指导 AI 按 `relations.json` 校正关系图中的错误连线
与箭头方向，必要时把横版重排为竖版（或反之），保留全部节点/标签/科学关系，产出真实
可读的 `figure.png`、`changes.md` 与契约化 `result.json`；方向无法判定时诚实弃权。

- 应用对象：科研论文中的流程图、框架图、机制示意图（节点 + 箭头关系图）。
- 运行时输入：`/input/case.json`、`/input/task.md`、`original.png`、`relations.json`、
  `capability_scope.json`（+ 可选 `figure-spec.json`）。
- 运行时输出：`/app/output/figure.png`、`/app/output/changes.md`、`/app/output/result.json`
  与 `/app/work/` 下的 `plan.json`、`prompt.md`、`verification.json`、`readback.json`。
- 适用限制：不做 OCR/目标检测（观察由多模态 Agent 填写）；不负责发现生物机制；不得删除
  节点/标签/关系；PNG 仅支持 8-bit 非隔行子集；图稿先由 `relation_guard render` 确定性
  落盘（纯标准库 PNG），图像模型只在此基础上润色。

## 适用场景（何时加载）

题面给出已有关系图图片、节点与关系清单、正确箭头方向与含义、目标版面要求（横版/竖版）
与允许修改范围，要求「修正错误连线/箭头方向 + 重排版面 + 保留全部科学关系」。典型触发词：
关系图、流程图、机制图、箭头校正、连线连错、箭头画反、横版改竖版、版面重排、遮挡、
relationship diagram, arrow correction, edge direction, layout reflow。

明确不处理：柱状图/热图/显微图的局部改色；成组文字与语言版本排版；重新发现科学机制；
凭空新增节点/关系；删除内容腾空间。

## 调用（7 步，任意 cwd 可运行；所有脚本恒 exit 0）

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/relation_guard.py inventory \
  --input-dir /input --case /input/case.json --out /app/work/inventory.json
# 写 /app/work/observed.json（对原图逐条观察）
python3 /skills/weekly-skill/scripts/relation_guard.py plan \
  --input-dir /input --case /input/case.json --observed /app/work/observed.json \
  --work /app/work --out /app/work/plan.json --prompt-out /app/work/prompt.md
# 图稿落盘：确定性底版（节点框 + 标签 + 全部声明关系/箭头；弃权关系不画箭头）
python3 /skills/weekly-skill/scripts/relation_guard.py render \
  --plan /app/work/plan.json --out /app/output/figure.png --work /app/work
# （可选）把 figure.png 当结构底图交图像模型按 prompt.md 润色后写回；再写 readback.json
python3 /skills/weekly-skill/scripts/reflow_verify.py \
  --case /input/case.json --original /input/original.png --figure /app/output/figure.png \
  --plan /app/work/plan.json --readback /app/work/readback.json \
  --changes /app/output/changes.md --output-dir /app/output \
  --out /app/work/verification.json
python3 /skills/weekly-skill/scripts/relation_guard.py finalize \
  --case /input/case.json --work /app/work --output-dir /app/output
python3 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json --json
```

快速安装自检：`python3 /skills/weekly-skill/scripts/precheck.py --json`（< 1 s）。

## 输入与输出

| 文件 | 作用 |
|---|---|
| `relations.json` | 唯一事实来源：节点 id/标签、关系 id/端点/方向(`directed|both|none`)/含义 |
| `capability_scope.json` | 允许修改范围与目标版面朝向（`portrait`/`landscape`） |
| `original.png` | 已有关系图（8-bit 非隔行 PNG 可像素实测；其他格式记不可读） |
| `observed.json`（Agent 填） | 原图逐条观察：`drawn_from/drawn_to/arrowhead_at/basis` |
| `readback.json`（Agent 填） | 成品逐条读回：节点/标签/关系方向/重叠 |
| `figure.png`（`render` 底版 / 图像模型润色） | 修正并重排后的真实图稿 |
| `render_report.json` | 底版渲染报告：画了哪些节点/标签/关系、箭头在哪、哪些弃权只画连线 |
| `changes.md` | 实测修改说明（像素/朝向/逐条关系/发现/限制） |
| `result.json` | `case_id` + 案例 `output_contract` 字段 + 测量/发现/不确定性 |

`output_contract` 字段按案例文件适配（缺失列 `contract_conformance.missing` 并降级
`partial`，绝不伪造）。详见 `OUTPUT_CONTRACT.md`、`SKILL.md`。

## 限制

- **不做视觉语义识别**：观察/读回由多模态 Agent 填写并带 `basis`；脚本只审计记录与真实
  像素几何（尺寸、朝向、空白覆盖率、与原图差异）。
- **PNG 子集**：8-bit 非隔行、颜色类型 0/2/3/4/6、滤波 0–4；其余诚实记不可读。
- **不负责发现**生物机制或新科学结论；正确关系完全由输入直接给出。
- **不得删除**节点、标签或关系来腾出空间；读回覆盖检查会暴露删除。
- 脚本是**顾问层**：所有入口恒 exit 0，没有 `strict` 或任何能拒绝合法输入的阈值。
- 运行资源以运行环境中的 `environment/resources.yaml` 为准；参考预算 64 请求 / 900 秒 /
  16384 tokens。
- 凭证纪律：包内任何文件都不含账号、密码、令牌或 API Key。

## 目录

`SKILL.md`（入口）· `SUBMISSION.md` · `VALIDATION.md` · `METHOD.md` · `OUTPUT_CONTRACT.md` ·
`resources/`（单一常量源 policy + 协议/观察/布局/提示词/失败策略）· `scripts/`（10 个纯标准库工具）·
`tests/`（形状矩阵/包审计/缺口矩阵/入口）· `examples/`（作者自编 synthetic 示例，**不是组织方案例，
也不是官方答案**，输出明确标注为示意）。

## 图稿落盘（`relation_guard render`）

`plan.json` 是唯一输入：全部声明节点/标签、全部声明关系逐条出图；
`ok` 保持观察到的方向；`reversed/arrowhead_mismatch/endpoint_wrong/missing_edge` 按修正画出；
`extra_edge` **不画**（按修正移除）；`direction_unknown / observation_missing` **只画连线、
不画箭头**（方向未判定，不猜，`render_report.abstained[]` 记录）；跨层关系走侧边折线
（gutter）以免穿框。画布 600×900（竖版）/ 900×600（横版），高宽比 1.5 ≥ 1.05。
文字：有 PIL + 系统字体时真排中文，否则退化为纯标准库 5×7 ASCII 字模并把未渲染字符
如实记入 `render_report.text.missing_glyphs`。底版是**纯标准库、逐字节确定**的。

## 复用到新案例

1. 新案例的 `relations.json` 可含 `nodes/vertices` + `edges/relations/links`，方向同义词
   `forward/directed/->`、`both/bidirectional/<->`、`none/undirected/line` 都自动适配；
   缺节点条目会按 edge 合成并记 note。
2. 目标朝向取 `capability_scope.json/target_layout`、`case.json` 或 `task.md` 中的
   竖版/portrait、横版/landscape；都没有则默认 landscape 并写明来源。
3. 换 `output_contract` 字段名/路径按 `value` 映射；换阈值只改
   `resources/relation-policy.json`（唯一常量源，`precheck.py` 会抓漂移）。

## 示例（作者自编 synthetic，示意）

- **EX01**（横版保持，含方向弃权）：status=`partial`，17/18 检查通过；V14 因 E5 方向
  不可判定而诚实失败；成品 320×220，相对原图改动 1196 像素（0.016989）。
- **EX02**（横改竖，全部可判定）：status=`answered`，18/18 通过；成品 240×360（高/宽 1.5）；
  读回节点/标签覆盖 1.0、方向一致比 1.0、重叠 0；示意 A/B 47.143 → 100.0（同输入、
  公开权重、**非官方分数**）。

详见 `examples/README.md` 与 `examples/minimal-example.md`。
