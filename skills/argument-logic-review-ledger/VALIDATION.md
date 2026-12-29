# VALIDATION — argument-logic-review-ledger

本文件记录**实际跑过**的检查与数字，全部可在本包内复跑。所有数字取自 2026-12-19 的最后一次运行；
脚本是顾问层，**恒 exit 0**，因此"退出码 0"不构成结论，下面每项都给出断言与观察值。

## 0. 一句话结论

| 项 | 结果 |
|---|---|
| 安装自检 `scripts/precheck.py` | **PASS**（43 项检查，25.7 ms，限 1000 ms） |
| 行为自检 `scripts/self_test.py` | **PASS 119/119** |
| 案例形态矩阵 `tests/case_shape_matrix.py` | **PASS 29/29** 形态断言 |
| 资源守卫 `scripts/resource_guard.py` | **PASS**：总计 0.152 s（限 60 s），峰子进程 RSS 25.6 MiB（限 512 MiB） |
| 包审计 `tests/validate_package.py` | **PASS**（文件数/字节/UTF-8/MANIFEST 哈希一致） |
| 回读 `scripts/result_check.py`（EX01/EX02/EX03） | 三例均 **clean**（problems=[]） |
| 确定性 | 同一输入两次运行 `review.json` 与 `result.json` **逐字节一致** |
| 题面行闭合 `tests/gap_matrix.py` | candidate **29/30 闭合**，1 行声明不适用（T7） |

## 1. 环境

- Python 3.12.7（仅标准库；无 NumPy/SciPy/pandas）。`python3 --version` 与脚本均可在纯净
  `/skills/weekly-skill/` 下运行，无 pip、无编译、无网络。
- 平台预算（公开常量）：每案例 64 次模型请求 / 900 秒 / 每次回复 16384 tokens。
  本包脚本单次运行总计 **0.152 s**（见 `evidence/resource_guard.json`）。

## 2. 命令与原始输出（evidence/）

```bash
python3 scripts/precheck.py       --json > evidence/precheck.json        # PASS
python3 scripts/self_test.py      --json --report evidence/self_test.json
python3 tests/case_shape_matrix.py --json --report evidence/case_shape_matrix.json
python3 scripts/resource_guard.py --json > evidence/resource_guard.json
python3 tests/run_tests.py        --json > evidence/run_tests.json
python3 tests/validate_package.py --json > evidence/validate_package.json
python3 tests/gap_matrix.py --candidate outputs --out-dir evidence
python3 scripts/ab_harness.py --a <case>/illustrative/result-baseline.json \
                              --b <case>/illustrative/result-skill.json --json
python3 scripts/result_check.py --result <case>/illustrative/result-skill.json \
  --ledger <case>/expected/review.json --case <case>/input.json
```

## 3. 行为自检覆盖的内容（119 项断言）

| 组 | 断言数 | 覆盖 |
|---|---|---|
| L01–L14 确定性检查 | 42 | 每项都验证"命中植入缺陷"与"对干净对应物保持安静"或正确弃权 |
| 声音/对照守卫（A11/A12） | 6 | cited_view / assumed_scenario 判定；探针行被降级为 advisory 且记 `misjudgement_guard` |
| 严重度升级（E1） | 3 | 结论层 S2→S1 记 `escalated_from`；正文不升级；S1 不再升 |
| 论证链 | 3 | 节点识别、声音分布守恒、missing_links |
| 片段校验 | 5 | verified / misplaced / not_found / unverifiable / 跨章节边界连续切片 |
| 三案例形态 | 30 | 维度与审查面覆盖、id 唯一、严重度可推导、三行输出、EX01 S1≥3、EX02 弃权且无 S1、EX03 体裁条件不适用 |
| 确定性 | 1 | 两次运行逐字节一致 |
| 回读 | 3 | 三个示例 `clean` |
| 契约映射 | 4 | 必需字段齐全、未知字段披露、`partial`、exit 0 |
| spec 层（Agent 声明） | 3 | 未知检查点被跳过、严重度仍由矩阵推导、exit 0 |
| policy 自洽 | 11 | 单一常量源、27 条、15 条 critical、每项有探针与修订模板、矩阵完整、14/10/10/18 计数 |
| 包卫生 | 6 | 无禁用类型/符号链接/pycache、文件数/总字节/单文件上限 |
| 顾问性 | 9 | 无拒答开关；缺 case / 缺 text 时 exit 0 |

## 4. 三个示例案例的实际结果（合成示例，非官方案例）

| 案例 | 体裁 | 行数 | 通过 | 问题 | 待复核 | 未检查 | 不适用 | 覆盖度 | 稿件判定 | 确定性冲突 |
|---|---|---|---|---|---|---|---|---|---|---|
| EX01 | empirical_quantitative | 41 | 17 | 24 | 0 | 0 | 0 | 1.000 | `unsound`（S1×12, S2×4, S3×4, S4×4） | 12 |
| EX02 | preprint_protocol | 30 | 1 | 0 | 6 | 19 | 4 | 0.039 | `insufficient_evidence`（无 S1–S4） | 0 |
| EX03 | theoretical_conceptual | 30 | 13 | 12 | 1 | 0 | 4 | 0.962 | `unsound`（S1×1, S2×6, S3×5） | 0 |

EX02 是"材料只有摘要 + 一份声明未提供的全文"的形态：运行状态 `partial`，19 行 `not_checked`、
6 行 `pending_recheck`、**0 条 S1**，判定 `insufficient_evidence`——即**不凭空补齐缺失信息**。
EX03 是理论/概念论文：`Z2.3/Z3.7/Z4.3/Z4.5` 记 `not_applicable`（离开分母），
循环论证与普适量词越界各记一条 error。

## 5. 同输入 A/B（示意值，由 `scripts/ab_harness.py` 机械打分）

两臂使用**同一输入**、同一子权重（抄自题面"评分维度概要"表）：

| 案例 | 基础 Agent 臂 | 本 Skill 臂 | 需人工回查原文的行数（基线 → Skill） |
|---|---|---|---|
| EX01 | 5.50 | 75.37 | 6 → 1 |
| EX02 | 5.50 | 82.06 | 3 → 0 |
| EX03 | 5.50 | 78.06 | 3 → 0 |

**这些是示意值**（`_illustrative_notice` 已写入两臂文件）：它们衡量"覆盖公开清单的比例 + 可被第三方
重新定位的证据比例"，**不是平台分数，不是官方结果，也不是官方白板**。基础臂是作者按"基础 Agent 风格"
写的同输入对照（自由文本意见、单一严重度、只到章节名、无 verbatim 片段），它的低分主要来自
没有可复检的片段与覆盖记录。

## 6. 题面行闭合（`tests/gap_matrix.py`）

- candidate：**29/30 闭合**；未闭合行：**无**；1 行声明不适用：`T7`（可编辑 Office/幻灯片/图预览）。
- base（已发布的同族作品 `methods-statistics-review-ledger`）：2/30 闭合——该作品覆盖了账本侧的
  通用条目，但不覆盖本题要求的论证链抽取、量词/因果/承诺/术语确定性检查、声音/对照/材料三守卫与
  体裁判定。
- 完整对照见 `evidence/GAP_TABLE.md`。

## 7. 未做 / 诚实清单

| 项 | 状态 |
|---|---|
| 官方 3 个固定案例 | **未做**——由平台提供，参赛者不需要（也不允许）预生成正式答案 |
| 官方白板与对照结果 | **未做**——由平台提供/生成 |
| 平台分数与排名 | **未做**——`result.json` 里没有任何基准分数，脚本不编造 |
| 可编辑 Office/幻灯片/图产物与其渲染预览 | **不适用**——本作品交付物是文本类 |
| 跨学科大样本实测 | 只有 3 个作者自编示例 + 13 个生成形态；真实学科分布未验证 |
| 无文本层 PDF / 扫描件 | 只验证了"记 `requires_ocr` 并弃权"这一路径（`tests/case_shape_matrix.py` 的 pdf 形态），未在此环境实测 OCR 质量 |
| 语言混杂材料 | 只验证了非 UTF-8 字节的 `ocr_uncertain` 处置，未实测中英混杂长文 |
| 被引文献外部核验 | 未做——材料内没有的文献一律记 `pending_recheck`（不猜） |

## 8. 复跑方式

```bash
cd outputs
python3 scripts/precheck.py && python3 scripts/self_test.py && \
python3 tests/case_shape_matrix.py && python3 scripts/resource_guard.py && \
python3 tests/validate_package.py && python3 tests/run_tests.py
```

`tests/run_tests.py` 会按顺序跑上面五项并汇总；汇总里出现 `REVIEW` 表示"需要人看一遍"，
不是因为输入非法——所有入口都恒 exit 0。

局部归因对照：17 条中英文工程短文，分别检查 L05 的判断与 Z3.3 的候选定位/守卫，另检查两条同段竞争主张的两层原句，共 38 项。对照含否定、转折、转述、观察性设计和随机分配。旧版 26/38，修订版 38/38。该探针检查候选归因，不替代引文长度与原文回查，也不是实际模型效果。
