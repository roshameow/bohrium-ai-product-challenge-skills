# 示例（examples）

本目录里的每一个输入都是**作者自编的合成材料**，每一个输出都是**实跑得到的示意输出**。
它们**不是**组织方的正式案例，**不是**白板，也**不是**正式答案。

## 目录

```
examples/
  README.md                      # 本文件
  example-case/EX01/
    input.json                   # 合成案例（case_id、mode=generate、固定 9 页、听众/时长）
    material.md                  # 合成科研材料（含 4 处故意写错/不一致的数字）
    artifacts/slide-workorder.json
    illustrative/                # 实跑得到的示意输出（每份都带 _illustrative_notice）
      illustrative-result.json
      illustrative-plan.json
      illustrative-evidence-map.json
      illustrative-figure-migration.json
      illustrative-numeric-audit.json
      illustrative-render-manifest.json
      illustrative-validation-report.json
  ab/                            # 同输入 A/B（示意分，非平台分数）
    ab-report.md
    ab-scores.json
```

## 目标模板从哪来

提交包只收**文本类文件**，所以 `target-template.pptx` 不在包里。它由
`scripts/make_synthetic_case.py` **确定性生成**（一份带 5 个版式的合成母版 + 主题 + 母版 rels），
用于演示与自测；正式案例里的 `target-template.pptx` 由平台提供，`build.py` 对两者走同一条代码路径。

```bash
# 生成合成案例（含 EX01/EX02/EX03）
python3 scripts/make_synthetic_case.py --out /tmp/ea-cases --case all

# 跑 EX01 全流程（示意输出的复现方式）
python3 scripts/ingest.py       --input /tmp/ea-cases/EX01 --case /tmp/ea-cases/EX01/case.json \
                                --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/plan.py         --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/evidence_check.py --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/figures.py      --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/numeric_audit.py --work /tmp/ea-work
python3 scripts/build.py        --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/render.py       --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/validate_deck.py --work /tmp/ea-work --output /tmp/ea-out
python3 scripts/result.py finalize --work /tmp/ea-work --output /tmp/ea-out \
                                --case /tmp/ea-cases/EX01/case.json
python3 scripts/result.py readback  --work /tmp/ea-work --output /tmp/ea-out \
                                --case /tmp/ea-cases/EX01/case.json
```

二进制产物（`presentation.pptx` / `presentation.pdf` / `previews/*.png`）在运行时生成在
`/app/output` 下，**不随包提交**；包里保留的是它们的文字记录（哈希、页数、后端、校验结果）。

## 合成材料里故意写错的地方（用于演示复算与弃权）

| 位置 | 写法 | 机器结论 |
|-|-|-|
| 结果段 | `7/20 (30.0%)` | D01 冲突（7/20 = 35.0%） |
| 结果段 | `18.4% (约 15%)` | D04 冲突（按印象取整） |
| 结果段 | `A 40 人、B 35 人、C 30 人，合计 N = 100` | D12 冲突（40+35+30 = 105） |
| 结果段 | `From 12% to 18%, i.e. 6% increase` | D03 冲突（实为 6 个百分点 / 相对 50%） |
| 结果段 | `126 mg/dL (7.0 mmol/L)`（无分析物名） | D07 **弃权**（歧义单位对，不算冲突） |
| 图注 | `Figure 2 ...` 但材料**没有**图片文件 | `labelled_gap` + `open_gap`，**不生成假曲线** |

这些都被写进 `illustrative-result.json` 的 `exceptions.uncertainties`（id = U3 / U3.rows），
并明确标注"来源不一致，不算页面缺陷"。

## A/B 示意分说明

`examples/ab/` 的两臂使用**同一合成输入**：A 臂是确定性的"基础 Agent 替身"（把材料段落整段塞进
文本框、不建定位、不分离备注、不迁移图表、不复算数字），B 臂运行本 Skill 的完整流水线。
两臂记录都保存在 `ab-scores.json` 里；分值是**按题面公开子权重计算的示意值**，
可在同一合成输入上复跑（`python3 scripts/ab_harness.py --out examples/ab --case all`），
**不是平台分数，也不冒充正式案例结果**。
