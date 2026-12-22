# 失败与弃权处置（failure-policy）

本 Skill 只有**顾问层**：所有脚本恒 exit 0，没有 `--strict`，没有任何能拒绝合法输入的
阈值。下面的每一条都对应 `findings` / `uncertainties` 里的一个可复核条目，并且**仍产出
契约形态的 `result.json`**。`partial` / `not_applied` / `input_error` 是**诚实输出**，
不是拒答。

| Condition | status | findings / uncertainties | 产出 |
|---|---|---|---|
| `case.json` 缺失或不可解析 | `input_error` | `U-case` | 契约形态空记录 + 已产出的图/对照/记录 |
| 案例没有 `output_contract` | 按其余条件 | `contract_form=default` | 回退本包默认三字段 |
| `output_contract` 必填字段无法产出 | `partial` | V14（missing 列表） | 其余字段照常产出，缺失不编造 |
| `versions.json` 缺失 | 按其余条件 | `U-versions`，`fallback-largest-raster` | 以最大栅格为底图并写明规则 |
| 声明的底图版本找不到 | `partial` | `U-base`，`declared-unknown` | 不假造底图；仍跑完其余步骤 |
| 底图 sha256 与声明不一致 | 按其余条件 | V02 conflict，`fidelity=mismatch` | 仍比对并写明差异 |
| 产物与底图尺寸不一致 | `partial` | V04 S1 | 只出 before｜after 两联对照 |
| 栅格不可读 / 不支持的 PNG 变体 | `partial` | `pixel_metrics.unsupported`、`U-raster` | 仍写 `changes.md` 说明不可计算 |
| 目标区域坐标越界 / 无法归一化 | 按其余条件 | V05 S1 | 目标标 `verifiable=false`；不猜像素 |
| 未声明保护范围 | 按其余条件 | V06 S1 | 继续跑；未触及区域只按目标算 `allowed` |
| 保护范围内出现改动 | `partial`/`not_applied` | V07 S1 | `edit_verdict=review`；numbers 照写 |
| 允许范围外出现改动 | `partial` | V08 / V11 S1 | 写明越界像素数 |
| 目标区域未检出声明改动 | `not_applied` | V09 S2 | 仍写出对照、记录与差异数字 |
| 改动包围盒越出目标容差 | `partial` | V10 S2 | 写 `bbox` 与 limit |
| 连通分量过多（疑似整图重绘） | `partial` | V12 S2 | 写分量数与上限 |
| 选错底图 / 丢失已确认改动 | `partial` | V13 S1 | 写 `still_differs_from_original_ratio` |
| 未提供 round-0 原图 | 按其余条件 | `U-original`，`preserved=null` | 连续性标「未验证」，不冒充足 |
| 回滚请求不存在的版本 | 不变 | `basis`（version_id, limit） | `ok=false`，**不改动目标文件** |
| `status=answered` 但无实测指标 | — | V16 S1 | 回读报 `review` |
| 重复运行 | — | — | 同输入逐字节一致（A14） |
| 随附替换素材找不到 | 按其余条件 | `U-asset-file`（fidelity=absent） | 仍写 prompt/changes，不拒答 |
| 替换素材 sha256 不一致 | 按其余条件 | `U-asset-sha`（fidelity=mismatch） | 仍写 prompt/changes，不拒答 |
| `output_contract` 要求自定义文件名 | 按其余条件 | `U-contract-alias` | 按同一字节复制到契约文件名 |

## 原则

1. **先落盘**：任何一步失败也先把 `result.json`（可为 `partial`）写出来，再迭代改进。
2. **不伪造**：没改好写「未检出」；不可验证写 `null` + `uncertainties`；不凭空恢复或捏造
   原图中不存在的实验细节（题面能力边界）。
3. **可复核**：每条发现都带 `{field, offending_value, limit}` 与由公开矩阵推导的 `severity`，
   第二位复核者重跑即可复现。
4. **不拒答**：任何入口都 exit 0；没有任何输入会让脚本拒绝继续。缺失证据只让某一行弃权。
