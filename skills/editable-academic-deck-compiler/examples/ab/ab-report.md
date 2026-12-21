# 同输入 A/B 报告（示意，非平台分数）

ILLUSTRATIVE A/B on author-authored synthetic cases; not an organizer case, not an official score.

两个臂使用**完全相同的合成输入**（同一 case 目录、同一 target-template），差别只在于是否运行本 Skill 的流水线。两侧记录都保存在本目录（`ab-scores.json`）。

| case | 基础 Agent（无 Skill） | 加载本 Skill | 差值 |
|-|-|-|-|
| EX01 | 37.836 | 90.788 | +52.952 |
| EX02 | 37.836 | 82.975 | +45.139 |
| EX03 | 37.836 | 83.562 | +45.726 |

## 逐项子权重（题面公开权重 × 机器可核验的分子分母）

| 子项 | 权重 | 基础 Agent | 本 Skill | 依据 |
|-|-|-|-|-|
| effectiveness.task_completion | task_completion | 4.286 | 15.000 | fractions.task_completion / measurements |
| effectiveness.correctness | correctness | 0.000 | 13.833 | fractions.correctness / measurements |
| effectiveness.completeness | completeness | 1.667 | 5.000 | fractions.completeness / measurements |
| effectiveness.verifiability | verifiability | 0.000 | 2.222 | fractions.verifiability / measurements |
| usage_gain.quality_gain | quality_gain | 2.250 | 10.833 | fractions.quality_gain / measurements |
| usage_gain.efficiency_gain | efficiency_gain | 0.000 | 5.000 | fractions.efficiency_gain / measurements |
| usage_gain.gain_verifiability | gain_verifiability | 5.000 | 5.000 | fractions.gain_verifiability / measurements |
| innovation.new_capability | new_capability | 1.500 | 5.000 | fractions.new_capability / measurements |
| innovation.method_improvement | method_improvement | 3.300 | 5.000 | fractions.method_improvement / measurements |
| innovation.innovation_evidence | innovation_evidence | 2.500 | 5.000 | fractions.innovation_evidence / measurements |
| reliability.call_usability | call_usability | 3.000 | 3.000 | fractions.call_usability / measurements |
| reliability.stability | stability | 4.000 | 4.000 | fractions.stability / measurements |
| reliability.exception_handling | exception_handling | 3.000 | 1.900 | fractions.exception_handling / measurements |
| ecosystem.docs | docs | 3.000 | 3.000 | fractions.docs / measurements |
| ecosystem.reusability | reusability | 1.333 | 4.000 | fractions.reusability / measurements |
| ecosystem.sharing | sharing | 3.000 | 3.000 | fractions.sharing / measurements |

## 机器可核验的关键量

| 量 | 基础 Agent | 本 Skill |
|-|-|-|
| page_count | 9 | 9 |
| expected_page_count | 9 | 9 |
| pages_with_verified_slice | 0 | 8 |
| verified_reference_count | 0 | 12 |
| numeric_conflicts_detected | 0 | 4 |
| notes_pages | 0 | 9 |
| rework_pages_manual | 9 | 0 |
| template_inheritance | True | True |
| export_backend | naive_text_pdf | bundled_pdf_writer (reads the built presentation.pptx) |
| pptx_sha256 | 00076067ef7bae8b37363c362a53d7308fcb8515d7c095136630e1e1fa77cd5c | 5a34df4a1b9bdd2d692156fc6c5d38715de20d2531f725c29e256af96f578daf |

### 基础 Agent 的可见缺陷（机器检出，不是自述）


### 本 Skill 声明未验证的部分


## 复跑方式

```bash
python3 scripts/ab_harness.py --out examples/ab --case all --json
# 或者只跑一个案例：
python3 scripts/ab_harness.py --out examples/ab --case EX01
```

示意分只说明**同输入条件下的相对差异**；平台分数由组织方在与本案不同的机器上产生，本文件不冒充。
