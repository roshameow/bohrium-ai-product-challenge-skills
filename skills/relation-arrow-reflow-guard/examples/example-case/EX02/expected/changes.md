# 修改说明 — EX02

本文件由 `scripts/reflow_verify.py` 依据真实文件与实测像素写出；所有数字均为实测值，未测得的项目明确写「未测得」。

## 1. 结论

- status: **answered**；verdict: **clean**
- 目标版面朝向: **portrait**（来源：task.md）
- 成品图稿: `figure.png`；字节 2109；sha256 `cd4f4901eca65ba706faa5d7fc1979f087183b1f6548ae5bc79049da9468ec8b`；格式 png
- 成品尺寸: 240 × 360 px（高/宽比 1.5000）
- 非空白覆盖率: 0.088634（阈值 [0.002, 0.95]）
- 原图尺寸: 340 × 230 px；sha256 `eefae835b9f31e11`
- 与原图差异: 尺寸变化 [340, 230] → [240, 360]（视为已变化）

## 2. 箭头校正与验证（逐条关系）

| 关系 id | 端点 | 要求箭头 | 原图诊断 | 修正指令 | 成品读回 | 读回依据 |
|---|---|---|---|---|---|---|
| `E1` | N1 → N2 | to | ok | 无（已一致） | ok | 箭头在 N2 端 |
| `E2` | N2 → N3 | to | reversed | N2 → N3，箭头 to | ok | 已翻转：箭头在 N3 端 |
| `E3` | N2 → N4 | to | ok | 无（已一致） | ok | 箭头在 N4 端 |
| `E4` | N3 → N5 | to | endpoint_wrong | N3 → N5，箭头 to | ok | 已重连到 N5 |
| `E5` | N4 → N5 | to | arrowhead_mismatch | N4 → N5，箭头 to | ok | 已改为单向箭头 |
| `E6` | N5 → N6 | to | ok | 无（已一致） | ok | 箭头在 N6 端 |
| `E7` | N1 → N6 | both | ok | 无（已一致） | ok | 两端箭头保持一致 |

## 3. 弃权（方向不可判定）

- 无。

## 4. 内容保留与版面

- 声明节点 6 个、关系 7 条。
- 读回节点覆盖 1.0；标签覆盖 1.0（缺失节点：[]；缺失标签：[]）
- 读回连线方向一致比 1.0；多余连线 0；重叠/遮挡 0（{'overlap_pairs': [], 'label_clipped': []}）
- 版面规划: portrait / top_to_bottom；5 层；节点框重叠 0；缩放 1.000；迭代 0 次

## 5. 检查与依据（V01–V18）

| 检查 | 结果 | field | offending_value | limit | 严重度 |
|---|---|---|---|---|---|
| V01 case.json 可解析且含 case_id | PASS | `case_id` | `"EX02"` | `case_id_required=true` | - |
| V02 输入材料清单与 sha256 可核对 | PASS | `inputs.original.png` | `"eefae835b9f31e11401b01e056751b0d03e67aaf259602b217b0ceda737f5c21"` | `input_hash_required=true` | - |
| V03 relations.json 可规范化为节点与关系清单且非空 | PASS | `relations.json` | `{"edges": 7, "nodes": 6}` | `relations_required=true` | - |
| V04 每个声明关系都有观察记录（无遗漏证据） | PASS | `observations.coverage_ratio` | `1.0` | `edge_observation_coverage_min=1.0` | - |
| V05 每条需修正的连线都在提示词中生成明确修正指令 | PASS | `prompt.coverage_ratio` | `1.0` | `prompt_coverage_min=1.0` | - |
| V06 方向不可判定时诚实弃权而非猜测 | PASS | `abstentions` | `[]` | `abstain_required=true` | - |
| V07 观察到的多余连线被标出并安排移除 | PASS | `extra_observed_edges` | `0` | `extra_edge_handling_required=true` | - |
| V08 版面规划节点框与标签框无重叠 | PASS | `layout.overlap_count` | `0` | `overlap_max=0` | - |
| V09 版面规划采用目标朝向与阅读顺序 | PASS | `layout.orientation` | `{"axis": "top_to_bottom", "orientation": "portrait"}` | `orientation_required=true` | - |
| V10 图稿存在且为可读栅格、非空白 | PASS | `figure.ink_coverage` | `0.088634` | `ink_coverage_min=0.002,max=0.95` | - |
| V11 图稿相对原图确有变化（尺寸或像素） | PASS | `figure.changed_frac_or_dimensions` | `{"dimension_changed": true, "figure": [240, 360], "original": [340, 230]}` | `changed_frac_min=0.002` | - |
| V12 成品朝向符合目标版面要求 | PASS | `figure.orientation` | `{"h_over_w": 1.5, "target": "portrait"}` | `min_orientation_aspect=1.05` | - |
| V13 成品节点与标签完整保留 | PASS | `readback.node_label_coverage` | `{"label_coverage": 1.0, "node_coverage": 1.0}` | `node_coverage_min=1.0,label_coverage_min=1.0` | - |
| V14 成品连线方向与输入语义一致 | PASS | `readback.edge_direction_match_ratio` | `1.0` | `edge_direction_match_min=1.0` | - |
| V15 成品无多余或捏造连线 | PASS | `readback.extra_edge_count` | `0` | `extra_edge_max=0` | - |
| V16 成品读回无节点/标签重叠遮挡 | PASS | `readback.overlap_count` | `0` | `overlap_max=0` | - |
| V17 output_contract 字段完整且指向真实产物 | PASS | `output_contract.missing` | `[]` | `coverage_min=1.0` | - |
| V18 status 与实际证据一致，不把未验证写成已验证 | PASS | `status` | `"answered"` | `status_evidence_alignment=true` | - |

## 6. 不确定性与限制

- 本 Skill 不做 OCR/目标检测：观察记录（observed.json / readback.json）由多模态 Agent 读图填写；脚本只审计这些记录与真实像素几何，记录缺失时如实写「未验证」。
