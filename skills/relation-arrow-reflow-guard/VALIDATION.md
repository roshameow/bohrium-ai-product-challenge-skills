# VALIDATION — 实测回执（全部可复跑）

本文件只写**实际做过并测得的验证**；最终数字与命令回执见工作目录的 `evidence/`。
所有脚本在任意 cwd 下均可运行（含 `python3 -X utf8`），且全部是 advisory、恒 exit 0。

## 1. 门（命令与实测结果）

| 门 | 命令 | 实测结果 |
|---|---|---|
| 安装自检 | `python3 outputs/scripts/precheck.py --json` | **PASS**（检查数与毫秒见 `evidence/precheck.json`） |
| 形状矩阵 | `python3 outputs/tests/case_shape_matrix.py --json` | **PASS 29/29** 断言 / 13 形状 |
| 行为自检 | `python3 outputs/scripts/self_test.py --json` | **PASS 94/94**（端到端 EX01/EX02、8 类 outcome、布局、**render 底版 15 项**、8 失败分支、确定性、advisory） |
| 资源守卫 | `python3 outputs/scripts/resource_guard.py --json` | **PASS**：像素 3.0× / 节点 3.0× / 连线 3.0×；总 0.407 s（限 60）；单步峰值 0.089 s（限 10）；子进程峰值 RSS 26.31 MiB（限 512） |
| 包审计 | `python3 outputs/tests/validate_package.py --json` | **PASS**（文件数/字节/最大文件/MANIFEST 全命中；见 `evidence/validate_package.json`） |
| 题面行缺口矩阵 | `python3 outputs/tests/gap_matrix.py --json` | candidate **35/35**，open **[]**（base 声明式对照 23/35） |
| 平台 preflight | `python3 scripts/boer_preflight.py outputs` | **PASS**（`evidence/preflight.txt`） |
| 确定性 | 两个独立工作目录复跑 EX01 | `verification.json` / `changes.md` / `result.json` / `prompt.md` 逐字节一致 |
| Trace 校验 | `playground trace validate --trace trace/trace.jsonl` | `valid: true`（`evidence/trace-validate.json`） |
| 提交 dry-run | `playground submit … --dry-run` | **rc=0**（`evidence/dry-run-receipt.json`） |

## 2. 示例实测（`examples/*/expected/metrics.json`）

| 指标 | EX01 | EX02 |
|---|---|---|
| status / verdict | `partial` / `review` | `answered` / `clean` |
| 18 检查通过 | 17/18（V14 弃权失败） | 18/18 |
| 成品尺寸 | 320×220（横版） | 240×360（竖版，高/宽 1.5） |
| 空白覆盖率（ink） | 0.135227 | 0.088634 |
| 与原图差异 | 1196 像素 / 0.016989 | 尺寸变化 [340,230] → [240,360] |
| 读回节点/标签覆盖 | 1.0 / 1.0 | 1.0 / 1.0 |
| 读回方向一致比 | 0.833333（6 条中 5 条 ok；E5 unknown 弃权） | 1.0（7/7） |
| 多余连线 / 重叠 | 0 / 0 | 0 / 0 |
| 修正指令 / 弃权 | 5 / 1 | 3 / 0 |
| 契约覆盖 | 1.0 | 1.0 |

## 3. 失败分支（`self_test.py` 覆盖，全部如实 `partial`）

缺成品图（V10 S1，仍写 `changes.md`）、缺 `readback.json`（V13/V14 S1 + `U-readback`）、
成品朝向不符（V12 S1）、成品方向读回错（V14 S1）、读回多余连线（V15 S1）、
读回重叠+缺节点（V16/V13）、契约缺必填字段（V17 S1 + `missing` 列名）、
成品方向 unknown（V14 S1）。缺输入时 `inventory/plan/reflow_verify/finalize/result_check/ab_harness`
全部 exit 0。

## 4. 示意 A/B（`examples/example-case/EX02/illustrative/ab.json`）

同输入 EX02、公开权重（arrow_direction 30 / clarity_layout 25 / content_completeness 30 /
delivery 15）：arm A（未使用 Skill，原图保持不变、不交付契约）47.143 → arm B（实测
verification.json）100.0，delta 52.857。**带 `illustrative: true`，不是官方分数。**

## 5. 图稿底版（`relation_guard render`）实测

| 项 | 实测（作者自编合成案例 SYN-G02-01，6 节点 / 7 关系 / 横改竖） |
|---|---|
| 挂钟 | 236.0 / 238.7 / 269.1 ms（`--text auto`，3 次）；205–220 ms（`--text ascii`） |
| 子进程峰值 RSS | 59.33 MiB（守卫限 512 MiB） |
| 确定性 | 同一 `plan.json` 渲染 3 次 **逐字节一致**（auto 与 ascii 两条路径） |
| 画布 / 朝向 | 600×900（竖版）、900×600（横版）；高宽比 1.5 ≥ `min_orientation_aspect=1.05` |
| 产物 | 16,786 B（PIL 真排中文）/ 6,233 B（纯标准库 5×7 ASCII 字模） |
| 像素实测（自动探针） | 6/6 节点框、6/6 标签墨迹；`ok` 关系箭头 == 观察值；弃权关系两端 3 px（无箭头）；未声明连线已移除；0 重叠 / 0 裁切 |
| 端到端 | 同一合成案例 `reflow_verify` → **18/18 检查通过**、`status=answered`、`verdict=clean` |

`relation_guard render` 的输出是**底版不是读回**：`render_report.json` 明确标 `is_readback: false`，
成品仍必须由 `readback.json` + `reflow_verify.py` 实测。把已判定的箭头从 PNG 抹掉后再测量，
探针会立刻读成 `none`（不会复读渲染报告）。

## 6. V17 契约判定一致性

案例的 `output_contract` 只给**字段名/类型/required**（不给文件名）时，`reflow_verify` 现在与
`finalize` 用同一套名字→路径回退（`figure*/image*→figure.png`、`change*/record*/log*/notes*→changes.md`），
两侧对同一份产物给出同一结论；显式给了 `value` 的案例（如 EX01/EX02）行为**逐字节不变**。
