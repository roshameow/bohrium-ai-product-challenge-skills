# 修改说明 — EX01

本文件由 `scripts/reflow_verify.py` 依据真实文件与实测像素写出；所有数字均为实测值，未测得的项目明确写「未测得」。

## 1. 结论

- status: **partial**；verdict: **review**
- 目标版面朝向: **landscape**（来源：task.md）
- 成品图稿: `figure.png`；字节 1533；sha256 `e7f968ba5555cb70accaa0e667a83021987e6fa578485d89abf2eebfafe9cf66`；格式 png
- 成品尺寸: 320 × 220 px（高/宽比 0.6875）
- 非空白覆盖率: 0.135227（阈值 [0.002, 0.95]）
- 原图尺寸: 320 × 220 px；sha256 `19375e2491f6b01d`
- 与原图差异: 改动像素 1196 / 占比 0.016989（容差 channel_abs_tolerance=8，阈值 changed_frac_min=0.002），包围盒 [36, 94, 242, 170]

## 2. 箭头校正与验证（逐条关系）

| 关系 id | 端点 | 要求箭头 | 原图诊断 | 修正指令 | 成品读回 | 读回依据 |
|---|---|---|---|---|---|---|
| `E1` | N1 → N3 | to | ok | 无（已一致） | ok | 箭头在 N3 端 |
| `E2` | N2 → N3 | to | reversed | N2 → N3，箭头 to | ok | 已翻转为 N2→N3 |
| `E3` | N3 → N4 | to | endpoint_wrong | N3 → N4，箭头 to | ok | 已重连到声明端点 N4 |
| `E4` | N4 → N5 | to | arrowhead_mismatch | N4 → N5，箭头 to | ok | 已改为单向箭头 |
| `E5` | N1 → N5 | to | direction_unknown | 弃权：保留原方向，不猜测 | direction_unknown | 方向不可判定，按弃权保留原方向 |
| `E6` | N2 → N4 | to | missing_edge | N2 → N4，箭头 to | ok | 已补画声明连线 |

## 3. 弃权（方向不可判定）

- `E5`（direction_unknown）：箭头与连线重叠，方向无法判定

## 4. 内容保留与版面

- 声明节点 5 个、关系 6 条。
- 读回节点覆盖 1.0；标签覆盖 1.0（缺失节点：[]；缺失标签：[]）
- 读回连线方向一致比 0.833333；多余连线 0；重叠/遮挡 0（{'overlap_pairs': [], 'label_clipped': []}）
- 版面规划: landscape / left_to_right；4 层；节点框重叠 0；缩放 1.000；迭代 0 次

## 5. 检查与依据（V01–V18）

| 检查 | 结果 | field | offending_value | limit | 严重度 |
|---|---|---|---|---|---|
| V01 case.json 可解析且含 case_id | PASS | `case_id` | `"EX01"` | `case_id_required=true` | - |
| V02 输入材料清单与 sha256 可核对 | PASS | `inputs.original.png` | `"19375e2491f6b01dc8b5473d3bcf33e420d42c4e2b3c3b32b1ea7ae1efcd7858"` | `input_hash_required=true` | - |
| V03 relations.json 可规范化为节点与关系清单且非空 | PASS | `relations.json` | `{"edges": 6, "nodes": 5}` | `relations_required=true` | - |
| V04 每个声明关系都有观察记录（无遗漏证据） | PASS | `observations.coverage_ratio` | `1.0` | `edge_observation_coverage_min=1.0` | - |
| V05 每条需修正的连线都在提示词中生成明确修正指令 | PASS | `prompt.coverage_ratio` | `1.0` | `prompt_coverage_min=1.0` | - |
| V06 方向不可判定时诚实弃权而非猜测 | PASS | `abstentions` | `[]` | `abstain_required=true` | - |
| V07 观察到的多余连线被标出并安排移除 | PASS | `extra_observed_edges` | `1` | `extra_edge_handling_required=true` | - |
| V08 版面规划节点框与标签框无重叠 | PASS | `layout.overlap_count` | `0` | `overlap_max=0` | - |
| V09 版面规划采用目标朝向与阅读顺序 | PASS | `layout.orientation` | `{"axis": "left_to_right", "orientation": "landscape"}` | `orientation_required=true` | - |
| V10 图稿存在且为可读栅格、非空白 | PASS | `figure.ink_coverage` | `0.135227` | `ink_coverage_min=0.002,max=0.95` | - |
| V11 图稿相对原图确有变化（尺寸或像素） | PASS | `figure.changed_frac_or_dimensions` | `0.016989` | `changed_frac_min=0.002` | - |
| V12 成品朝向符合目标版面要求 | PASS | `figure.orientation` | `{"target": "landscape", "w_over_h": 1.454545}` | `min_orientation_aspect=1.05` | - |
| V13 成品节点与标签完整保留 | PASS | `readback.node_label_coverage` | `{"label_coverage": 1.0, "node_coverage": 1.0}` | `node_coverage_min=1.0,label_coverage_min=1.0` | - |
| V14 成品连线方向与输入语义一致 | FAIL | `readback.edge_direction_match_ratio` | `0.833333` | `edge_direction_match_min=1.0` | S1 |
| V15 成品无多余或捏造连线 | PASS | `readback.extra_edge_count` | `0` | `extra_edge_max=0` | - |
| V16 成品读回无节点/标签重叠遮挡 | PASS | `readback.overlap_count` | `0` | `overlap_max=0` | - |
| V17 output_contract 字段完整且指向真实产物 | PASS | `output_contract.missing` | `[]` | `coverage_min=1.0` | - |
| V18 status 与实际证据一致，不把未验证写成已验证 | PASS | `status` | `"partial"` | `status_evidence_alignment=true` | - |

## 6. 不确定性与限制

- `U-output-direction`：成品中仍有方向不可判定/未观察的连线（诚实弃权）；basis={"field": "readback.edges.arrowhead_at", "limit": "edge_direction_match_min=1.0", "offending_value": "unknown"}
- 本 Skill 不做 OCR/目标检测：观察记录（observed.json / readback.json）由多模态 Agent 读图填写；脚本只审计这些记录与真实像素几何，记录缺失时如实写「未验证」。
