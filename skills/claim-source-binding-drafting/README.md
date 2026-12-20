# claim-source-binding-drafting — 安装、调用、限制与自查

一句话：把给定研究材料写成**可编辑章节稿**，并让稿件里每条论断、每个数字、每条引用都能指回
具体材料位置；材料不足以支撑判断的行按 `A0–A3` **分级弃权**（弃权是计分输出，不是拒答）。

## 1. 环境、安装与版本

| 项 | 值 |
|---|---|
| 依赖 | Python 3.9+，**仅标准库**（无 NumPy / SciPy / pandas / 第三方包，无网络） |
| 安装 | 把本包整体放到 `/skills/weekly-skill/`（平台按题面装载；无需 pip、无需编译） |
| 入口 | `/skills/weekly-skill/SKILL.md`；脚本在 `/skills/weekly-skill/scripts/` |
| 版本 | `1.0.0`（`resources/binding-policy.json` 的 `version`，同时写在 `MANIFEST.txt`） |
| 来源 | 全部为作者自编内容与公开可复现规则；不含任何第三方代码或数据 |
| 确定性 | 同一输入重复运行产出**逐字节一致**的 `ledger.json` / `readback.json`（见 `scripts/self_test.py`） |
| 平台预算 | 64 次模型请求 / 900 秒 / 每次回复 16384 tokens（`binding-policy.json` thresholds；包内脚本合计 < 1 秒） |

装完先跑一次安装自检（< 1 s，纯诊断，**不会拒绝任何输入**）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json
```

`verdict` 为 `PASS` / `FAIL`；`FAIL` 是安装诊断（缺文件或常量漂移），不是拒答——仍按 `SKILL.md`
规则照常写稿。全部脚本恒 `exit 0`。

## 2. 文件分工与资源清单

| 路径 | 作用 | 是否必需 |
|---|---|---|
| `SKILL.md` | 入口：用途/条件/调用/输入输出/异常、七类来源状态、写作五步、三问判定、六类规则、公开阈值表、严重度、弃权、交付形态、自查、限制 | 必需 |
| `resources/binding-policy.json` | **唯一常量源**：状态/角色/绑定判定/finding types/严重度矩阵/弃权档/阈值/单位系数/线索词/正则/规则 E01–E14/闸门词表/N04 豁免 | 必需 |
| `resources/writing-protocol.md` | 判定协议：licence 矩阵、三问、论证顺序、数值复算与容差、弃权、阈值表、契约映射、走查、误判对照、字段定义 | 必需 |
| `resources/section-templates.json` | 学科模板注册表（`imrad` / `imrad_clinical` / `review_meta` / `social_science` / `other`）+ 必填声明字段 | 必需 |
| `resources/claim-failure-library.md` | 基础 Agent 写作失误库 F01–F15（机检特征 / 严重度锚点 / 修复模板 / 误判保护） | 必需 |
| `scripts/_policy.py` | 共享加载与文本工具（唯一读取常量源的地方） | 必需 |
| `scripts/build_ledger.py` | 建素材清单 + 来源状态账本；`--result` 先写诚实的中期 `result.json` | 必需 |
| `scripts/numeric_units.py` | N01–N07：计数/单位/区间/许可数值/图表编号复算 | 必需 |
| `scripts/citation_check.py` | 论断 ↔ 引用绑定：bound / partial / unbound / unverifiable + 过引 | 必需 |
| `scripts/section_matrix.py` | 模板要求的章节与声明字段完整性 | 必需 |
| `scripts/draft_check.py` | 成稿回读（合并以上四路）+ 写 `result.json` | 必需 |
| `scripts/result_check.py` | 回读 `result.json` 与输出契约的一致性 | 必需 |
| `scripts/precheck.py` | 安装自检 < 1 s | 必需 |
| `scripts/self_test.py` | 确定性行为自检（约 60 项） | 推荐 |
| `scripts/resource_guard.py` | 约 3× 输入的资源守卫（时间 / 峰值 RSS / 退出码） | 推荐 |
| `scripts/ab_harness.py` | 同输入 A/B 打分（示意值，按公开权重 40/30/20/10） | 推荐 |
| `examples/` | 作者自编合成案例 EX01/EX02（含 golden 账本与示意两臂输出） | 示例 |
| `MANIFEST.txt` | 每个随包资源的 SHA-256 与字节数（不含自身，`shasum -a 256 -c MANIFEST.txt` 可直接校验） | 必需 |

## 3. 最小调用流程（把一个案例跑成一份章节稿 + 结果）

```bash
export PATH=/opt/homebrew/bin:$PATH
mkdir -p /app/work /app/output

# 0) 先落盘：带准确 case_id 与契约字段的中期 result.json 立刻存在
python3 /skills/weekly-skill/scripts/build_ledger.py \
  --case /input/case.json --out /app/work/ledger.json --markdown /app/work/ledger.md \
  --result /app/output/result.json

# 1) 读 /app/work/ledger.md，按 SKILL.md §4 五步把稿件写到 /app/work/draft.md
#    （主交付物；正文不含 JSON / 来源表 / 自评表 / 动作标签）

# 2) 回读：逐条核对并重写 result.json（会把 findings 映射到 output_contract 字段）
python3 /skills/weekly-skill/scripts/draft_check.py \
  --draft /app/work/draft.md --ledger /app/work/ledger.json \
  --case /input/case.json --report /app/work/readback.json \
  --result /app/output/result.json

# 3) 单项复核（可选，任一脚本都可单独跑）
python3 /skills/weekly-skill/scripts/citation_check.py --ledger /app/work/ledger.json --draft /app/work/draft.md
python3 /skills/weekly-skill/scripts/numeric_units.py  --ledger /app/work/ledger.json --draft /app/work/draft.md
python3 /skills/weekly-skill/scripts/section_matrix.py --draft /app/work/draft.md --template imrad
python3 /skills/weekly-skill/scripts/result_check.py  --result /app/output/result.json \
  --ledger /app/work/ledger.json --case /input/case.json --draft /app/work/draft.md

# 4) 安装自检
python3 /skills/weekly-skill/scripts/precheck.py
```

把最终稿复制到 `/app/output/manuscript.md`（与 `/app/work/draft.md` 逐字一致）。

## 4. 报告怎么读

`readback.json`：

| 字段 | 含义 |
|---|---|
| `verdict` | `clean` / `review` —— 只有这两种，`review` 是复查提示，**不是拒答** |
| `manuscript_verdict` | `no_findings` / `minor_revision` / `major_revision` / `unsound` / `insufficient_evidence` |
| `coverage` | `required_item_coverage`（必保项覆盖率）、`negative_result_coverage`、`finding_coverage` |
| `severity_counts` / `finding_index` | S1–S4 计数与加权指标（S1=8/S2=4/S3=2/S4=1） |
| `findings[]` | 每条含 `finding_type` / `severity` / `criticality` / `criticality_basis` / `quote` / `locator` / `basis{field,value,limit}` / `repair_zh` / `status` / `abstain_grade` |
| `sections` | 模板、命中的章节与声明字段 |

`ledger.json`：`materials[]`（清单）、`items[]`（来源状态条目）、`citations[]`（文献条目）、
`numbers[]`（许可数值集合）、`summary`、`notes`（解析不了或缺失的材料会在这里点名）。

## 5. 自查与复用

- 交付前按 `SKILL.md` §12 的八问自查。
- 机器复核：`scripts/self_test.py`（约 60 项：包卫生、常量一致、golden 账本、三档 hash seed 确定性、
  空稿/垃圾稿不拒答、数值与引用探针、EX02 分级弃权、MANIFEST 完整性）。
- **复用到新案例**：读 `case.json` → `build_ledger.py` → 按 `SKILL.md` §3 矩阵与 §5 三问写稿 →
  `draft_check.py` → 交付 `manuscript.md` + `result.json`。
- **换学科**：改 `template`（`imrad` / `imrad_clinical` / `review_meta` / `social_science` / `other`）。
  增补模板只改 `resources/section-templates.json`。
- **增补规则或阈值**：改 `resources/binding-policy.json`，并同步 `SKILL.md` §7 与
  `writing-protocol.md` §7 的阈值表——`scripts/precheck.py` 会核对三者一致。

## 6. 限制与失败处理

| 情况 | 正确处理 |
|---|---|
| 材料缺失 / 不可解析 | 按可用材料交付；相关行按 `A1_material_absent` 弃权；正文如实写明缺口与可完成范围；不编造 |
| 只有摘要 / 题录 | 层级不足的行按 `A2_verbatim_insufficient` 弃权；不补写方法或结果细节 |
| 材料冲突 | 按来源优先级取高者并显式声明；取不到高者记 `A3_conflict` |
| 稿件完全不可读 | `unable_to_determine`，给诚实空账本，**不写「没有问题」** |
| 无文本层 PDF | 宿主 OCR 按页处理，记 `requires_ocr`，保留页边界，标明抽取质量 |
| 数字无法解析 | 记 `unverifiable` 并弃权，**绝不算作冲突** |
| 脚本不可用 | 按 `SKILL.md` §2–§6 与 `writing-protocol.md` 人工判定，照常交付 |
| `verdict=review` | 按 findings 逐条修订正文，但**不影响交付** |
| 字数超界 | 照常交付（字数是编辑目标，不是拒答条件） |

## 7. 运行记录与官方材料

- 题面要求的三案例 × 三重复的**官方运行记录由平台采集**，选手不另交、不伪造；
  本包只把运行侧记录留在 `/app/work/`，并由 `MANIFEST.txt` 提供资源哈希口径。
- 组织方的固定案例与白板由评测平台提供或生成；本包不预置任何官方案例答案。
  `examples/` 中的 EX01/EX02 是**作者自编合成案例**，已在 `examples/README.md`、
  `VALIDATION.md` 与 `SUBMISSION.md` 三处明示。
- 本包**从不编造**基准分数；`ab_harness.py` 的输出在任何使用场景下都必须标注为示意值。

## 8. 许可

本 Skill 由参赛者自行编写，随本作品一起公开与复现；不含任何受限第三方代码、数据或凭据。
