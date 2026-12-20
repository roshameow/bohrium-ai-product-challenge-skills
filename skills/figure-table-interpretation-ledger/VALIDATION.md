# VALIDATION — 实际跑过的检查与数字

本文件记录**本作品在本地真实执行过**的门禁与其原始数字。所有命令都可用随包脚本重跑；
数字来自真实运行，不是估计值，也不是平台评分。**官方固定案例、白板与平台评分由平台生成，
本包不含也不冒充。**

## 0. 一键重跑

```bash
cd outputs
python3 -B tests/run_tests.py --json        # 汇总入口（下面 1–5 项）
python3 -B tests/gap_matrix.py              # 题面每行的机检闭合
python3 -B scripts/self_test.py             # 行为套件（含 3 个示例的逐字节复现）
```

## 1. 安装自检 `scripts/precheck.py`

| 项 | 值 |
|---|---|
| verdict | **PASS** |
| checks | **330** 项结构/常量/包体检查 |
| elapsed | **4.4 ms**（预算 1000 ms） |
| 内容 | 必需资源/脚本/文档/示例存在；policy schema 与 30+ 常量镜像一致（漂移检测）；20 条检查的 criticality/finding_type/limit_key 合法；S1–S4 矩阵完整；包体规则（≤50 文件、≤500 KB/文件、≤2 MB、无 `.jsonl`/`.ndjson`/`.sha256`、无符号链接、全 UTF-8）；无拒答开关；关键脚本 `return 0` |

## 2. 题面行缺口矩阵 `tests/gap_matrix.py`

| 项 | 值 |
|---|---|
| candidate 闭合 | **32 / 32**（`T7` 记“不适用”并给出理由，故 applicable **31/31** 闭合） |
| base 闭合（同族已发布作品，声明式对照） | **18 / 32** — 覆盖通用包装/契约行，不覆盖本题图表解析契约行 |
| 未闭合 | 0 |
| 覆盖表 | 提交材料 M1–M4；输出要求 O1–O3；评分维度 D1–D5；GitHub G1；提交说明 S1–S3；Harbor 约定 T1–T16（含组织方修订 v2 的必做对象与缺口行） |
| 判定方式 | 每行一个机检函数，读取随包文件后返回布尔值（`tests/gap_matrix.py --json`） |

## 3. 案例形态矩阵 `tests/case_shape_matrix.py`

**PASS 21/21 断言，覆盖 10 种案例形态**（全部为合成夹具）：

| 形态 | 断言要点 |
|---|---|
| 文本图（SVG）+ scope | rc=0、`answered`、契约字段齐全 |
| 栅格图（真实 PNG 字节）+ 像素锚点 | `visual_anchored`（图存在 + sha256 匹配 + 包围盒有效） |
| 只要字面表格 | `answered`，必做表已解析 |
| 无 scope | 不拒答，状态合法 |
| 只有图注、未给像素 | 列进 `unprovided_figure_gaps`，不构造 |
| 契约含未知字段 | 记进 `contract_conformance.missing`，不编造 |
| 完全没有 spec | 仍落盘契约形态结果，状态非 `answered` |
| sha256 不一致 | 记 `image_sha256_mismatch`，运行仍成功 |
| 双单位表 | 一致的双单位对通过 C13 |
| 多面板 + 对数轴 | C09 抓缺失面板；等比刻度的对数轴通过 C04 |

## 4. 行为自检 `scripts/self_test.py`

| 分组 | 断言数 | 内容 |
|---|---|---|
| examples | 3 案例 × 4 项 | 三个示例的 `result.json` **逐字节**等于 `expected/ledger.json`；两臂对照存在且 skill>baseline |
| determinism | 1 | `PYTHONHASHSEED` 0/1/42 三次运行字节一致 |
| probe | 5 | 真实 PNG 头部尺寸、必做图 sha256 命中、必做表命中、已提供图不算缺口、未提供图算缺口、sha 不一致被抓 |
| evidence | 6 | 逐字切片 `verified` / 异文件 `misplaced` / 不存在 `not_found` / 真实 PNG 像素锚点 `visual_anchored` / `absence_recorded` / 层级 1 vs 2 |
| checks | 20+ | C01–C20 每条都在构造的夹具上触发，并在干净夹具上保持沉默 |
| severity | 4 | 严重度等于公开矩阵格；无漂移；被篡改的严重度会被漂移检查抓出 |
| grading | 7 | 四个状态分支（`input_error`/`partial`/`insufficient_evidence`/`answered`）与覆盖度下限 |
| boundaries | 6 | 无 spec、契约未知字段、`result_check` 对干净臂 `clean`、对篡改臂 `review` |
| advisory | 2 | 无拒答开关；6 个脚本在缺失输入下全部 rc=0 |
| ab | 4 | skill 臂在 `actual_effect` 与可核验性上高于 baseline；ab.json 带示意标注；满分 100 |
| package | 4 | precheck PASS；<1 s；文件数 ≤50；总字节 ≤2 MB |

**结果：PASS 165 / 165**（耗时 ≈ 3.2 s，全部为确定性计算，无网络）。

## 5. 资源守卫 `scripts/resource_guard.py`

| 项 | 值 | 限值 |
|---|---|---|
| 输入倍数 | **3.0×** 随包最大示例的材料字节 | 目标 3× |
| 总耗时 | **0.12 s** | 60 s |
| 单步最大 | **< 0.05 s**（4 步中最大） | 10 s |
| 峰值子进程 RSS | **17.75 MiB** | 512 MiB |
| 退出码 | 4 步全部 rc=0 | 必须 0 |

## 6. 包审计 `tests/validate_package.py`

| 项 | 值 | 限值 |
|---|---|---|
| 文件数 | **48** | ≤50 |
| 总字节 | **≈ 492 KB**（精确值记在 `evidence/validate_package.json` 的 `bytes`） | ≤2,000,000 |
| 最大单文件 | **36,170**（`resources/figure-policy.json`） | ≤500,000 |
| MANIFEST | 每个文件一条 SHA-256 + 字节数，全命中 | 必须全命中 |
| 违规 | 无（无 `.jsonl`/`.ndjson`/`.sha256`、无 `__pycache__`、无符号链接、全 UTF-8、无绝对 home 路径） | — |

## 7. 两臂对照（示意口径，非官方分数）

`scripts/ab_harness.py`，同输入同任务，满分 100（子权重见 `resources/figure-policy.json → ab_rubric`）：

| 示例 | baseline 臂 | skill 臂 | 差 |
|---|---|---|---|
| EX01 | 26.95 | **84.21** | +57.26 |
| EX02 | 26.95 | **83.79** | +56.84 |
| EX03 | 26.95 | **79.63** | +52.68 |

可机检的差异来源：baseline 臂的结论**没有 `source_id`/`location`**、含被标记为 `fabricated` 的值；
skill 臂每条 claim 四键齐全且锚点通过独立复检，并给出 20 条检查、缺口与不确定清单。
**口径限制**：这是两个确定性示例臂在同一公式下的机械复算，用来证明「更准更全」在结构上可测；
它**不是**官方评分，也不替代平台白板。

## 8. 三个合成示例的确定性结果

| 示例 | 形态 | status | 必做对象覆盖 | 检查覆盖 | 发现 | 未提供图缺口 |
|---|---|---|---|---|---|---|
| EX01 | 柱状图 + 误差线 + 字面表 | answered | 1.00 | 1.00 | C07 S1、C11 S1、C20 S4 | 无 |
| EX02 | 多面板 + 对数轴 + 95% CI | answered | 1.00 | 1.00 | C06 S1、C09 S2、C15 S2 | Figure 3 |
| EX03 | 字面表（n/百分比/双单位） | answered | 1.00 | 1.00 | C12 S2、C13 S2 | Figure 2、Figure 3 |

三条 claim 在每个示例上都覆盖了 `readable`（锚点 verified）、`inferred`（含推理步骤）、
`unverifiable`（带 `absence_check`）。

## 9. 真实轨迹与 dry-run

见工作目录 `evidence/trace-validate.json` 与 `evidence/dry-run-receipt.json`
（`playground trace validate` 与 `playground submit --dry-run` 的原始输出）。
本文件不重复记录平台侧数字，避免与平台记录不一致。

## 10. 未满足 / 明确不做的题面行

1. **`T7`（可编辑 Office/幻灯片/图产物应附真实渲染 PDF/PNG 预览）——不适用**：
   本作品的交付物是文本类（`result.json` + markdown + 脚本 + 资源），不产出可编辑 Office/幻灯片。
2. **官方固定案例、白板、平台评分与排名**——由平台提供/生成；本包不含也不冒充。
3. **像素语义的逐字复现**——本包不重读像素内容（不内置视觉模型），只核验「图存在 + sha256 匹配 +
   包围盒有效」，并用算术/量程一致性交叉复核；灰度内容由宿主视觉/OCR 读取，质量写入 `uncertainties`。
   这是设计取舍，已写在 `SKILL.md §限制与自查`。
