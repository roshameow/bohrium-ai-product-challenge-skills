# 图像模型局部修改指令库（image-model-prompt-library）

图像模型（生图/改图模型）是**执行者**；本 Skill 是**指挥者**。这一份给出可直接使用的
指令模板、负例与迭代上限，配套 `edit_guard.py plan --prompt-out` 会自动生成同类 prompt。

> 本包不含任何图像模型调用代码，也不假定具体模型；平台测试时由 Agent 调用平台提供的
> 图像模型。生成的图像是**运行期产物**（二进制），不进提交包。

## 1. 主模板（单轮局部修改）

```text
你是科研插图的局部修改执行者。只改指定对象，其他区域必须逐像素保持原样。
Do NOT redraw the whole figure. Preserve canvas size, axes, ticks, legend, scale bar,
panel letters and every object that is not named below.

- figure_title: {title}
- base_version: {version_id}
- base_file: {file}
- base_sha256: {sha256}
- round: {round}

## 本轮修改（targeted edits）
- [E1] 对象={object}｜类型={colour|material|shape|asset_replace}｜{from} → {to}｜说明={instruction}

## 必须保持原样（protected）
- 保护范围：{protect labels and/or normalized coords}
- 画布尺寸与纵横比、坐标轴与刻度、单位与标签、图例、比例尺、面板字母、其他数据对象

## 允许改动的像素范围（allowed change region）
- {target label}：归一化坐标 {coord}

## 连续版本保护（continuity）
- 必须以上面声明的 base_version 为起点，不得使用其他版本，也不得回到未确认的旧版。
- 以下此前已确认的修改必须原样保留：{inherit list}

## 硬性要求（hard constraints）
1. 输出与底图同尺寸；2. 保护范围内像素尽量逐点相同；
3. 目标改动必须落在允许改动范围内；4. 不新增/删除数据对象；
5. 不凭空恢复或捏造原图中不存在的实验细节；
6. 若无法完成，请保留原图并说明原因，不要伪造成已完成。

## 输出
- 生成修改后的图（figure.png）。
```

`plan` 会把上面填好写进 `/app/work/prompt.md`，并可选生成 `/app/work/mask-overlay.png`
（目标区域黄色高亮、保护区域蓝色描边），一起喂给图像模型，**让「改哪里」不靠模型自己猜**。

## 2. 多轮模板（本轮基于已确认的上一版）

在模板的 `## 连续版本保护` 段追加：

```text
- 上一轮已确认的改动（必须保留，禁止回退）：
  - round 1 [E1] {object1} {from1} → {to1}（confirmed=true）
  - round 2 [E2] {object2} {from2} → {to2}（confirmed=true）
- 本轮只动 {object3}；其余对象（含已确认对象）保持与 base 完全一致。
- 如果输入里给了多张图，只用文件名为 {base_file} 且 sha256 为 {base_sha256} 的那一张作底图。
```

**关键**：把「已确认的改动」明确列出来，并要求「其余对象保持与 base 一致」。模型最常犯的
错是「从原始图重新生成」，这一步直接把上一轮的成果丢掉。

## 3. 反例（不要这样写 prompt）

| 反例 | 为什么会失分 | 改成 |
|---|---|---|
| 「把这张图重新画一遍，柱子用蓝色」 | 整图重绘 → 保护范围与继承全崩（V07/V08/V13） | 「只把第 3 根柱改成蓝色，其他对象与画布保持原样」 |
| 「优化一下这张科研图」 | 没有命名对象、没有允许区域，无法判分 | 明确对象 + 归一化区域 + 不要动的清单 |
| 「参考上一版改一下」 | 没说哪一版、没给 sha256 | 写明 `base_version` / `base_file` / `base_sha256` |
| 「如果不清楚就自己补」 | 触发捏造（题面能力边界） | 「无法完成就保留原图并说明」 |
| 输出尺寸被改（导出成 1024×1024） | V04 尺寸冲突，后续像素比对不可做 | 要求「与底图同尺寸同纵横比」 |

## 4. 迭代上限与预算

- 参考执行预算：**64 次模型请求 / 900 秒 / 单次响应含推理 ≤ 16384 tokens**。
- 建议：单轮最多 3 次「生成 → `edit_verify` → 只看 review 项再生成」；每次只修 review
  里的具体字段（例如「保护区域 identity_ratio=0.71 < 0.99」），不要无差别重生成整图。
- 永远先落盘 `result.json`（可先 `partial`），再迭代；不要在预算里反复重画整图。
- 若 3 次仍 `not_applied`，停手，写清楚「未落实」的原因与 `uncertainties`，**不伪造成功**。

## 5. 替换素材（asset_replace）

- 若本轮给的是替换素材（路径 + sha256），在 `edit-spec.replace_asset` 记下它的
  `path` / `sha256`；prompt 里写明「把 {object} 替换为给定素材，尺寸/位置对齐到
  {target coord}」。
- 本包只记录素材的哈希与声明，**不做语义判断**（不知道该素材是否是正确实验对象是评测方的事）。
- `edit_guard.py plan` 会从真实字节重算素材 sha256 并与声明比对，自动把
  `## 替换素材（replace_asset）` 段（素材路径 / 实际 sha256 / 声明 sha256 / fidelity /
  用法与目标区域坐标）写进 `prompt.md`；`edit_verify` 的 `changes.md` 同步给出替换素材表，
  `result.json` 的 `edit_summary.replace_asset` 保留同一记录。

## 6. 与脚本的衔接

1. `plan --prompt-out /app/work/prompt.md --overlay /app/work/mask-overlay.png`
2. 把 `prompt.md` + `mask-overlay.png` + 本轮底图（`base_file`）喂给图像模型，保存为
   `/app/output/figure.png`
3. `edit_verify` 实测；看 `findings` 的 `field / offending_value / limit` 决定要不要重生成。
