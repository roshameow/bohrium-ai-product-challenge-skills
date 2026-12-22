# 方法（METHOD）

## 1. 问题拆解

题面（G02 关系图的箭头校正与版面重排）要求一个可复用 Skill，让 AI 在隐藏案例上：
1. 按输入给定的关系清单修正错误连线与箭头方向（端点 + 方向 + 箭头类型）；
2. 横版/竖版重排，节点与标签清楚不遮挡；
3. 完整保留节点、标签与科学关系，不靠删除腾空间；
4. 产出真实可用的图稿、修改说明与契约化 `result.json`。

关键难点：**AI 不能凭「看起来对」交付**，必须把「关系是否正确 / 内容是否完整 / 版面是否
达标 / 图稿是否可用」变成可复核的证据，并在信息不足时诚实弃权。

## 2. 设计

- **唯一事实来源**：`relations.json` 规范化为 `{nodes:[{id,label}], edges:[{id,source,
  target,direction,meaning}]}`，方向同义词（directed/both/none）统一适配；缺失节点按
  edge 合成并记 note。`capability_scope.json` 只作范围与目标朝向导航。
- **方向语义分类器**：input observation（`observed.json`）逐条与声明比较，8 类 outcome：
  `ok / reversed / arrowhead_mismatch / endpoint_wrong / missing_edge / extra_edge /
  direction_unknown / observation_missing`。端点对按无向集合比较，方向由 `arrowhead_at`
  （to/from/both/none/unknown）决定；`unknown` 只记弃权、不生成修正、提示词要求保留原方向。
- **确定性版面规划**（`layout_engine.py`）：有向边做最长路径分层（Kahn + 字典序），
  层内按前驱重心排序；节点框宽度按标签字符（CJK/ASCII 权重）估算；重叠时按 0.9 逐轮
  缩小（最多 6 轮、下限 0.55），仍重叠则夹到槽格 0.86；`portrait`→top_to_bottom，
  `landscape`→left_to_right；全部归一化坐标，逐字节确定。
- **提示词可执行**：`prompt.md` 列出全部节点/标签、全部关系及要求箭头、逐条修正指令、
  弃权说明、版面坐标与六条硬性约束；`prompt_coverage_ratio` 机检。
- **成品双证据**：`readback.json`（多模态 Agent 对成品的逐条读回）+ 真实 PNG 字节实测
  （存在/可解码/尺寸/朝向/空白覆盖率/与原图差异）。缺 readback 就不通过（`U-readback`）。
- **18 检查 + 公开严重度矩阵 + attributed basis**：每个失败 finding 带
  `{field, offending_value, limit, severity}`；`status` 由证据规则确定性计算。
- **契约适配**：`finalize` 读取案例 `output_contract` 映射字段，缺失列 `missing` 并降级
  `partial`，绝不伪造；`result_check` 回读验证。
- **顾问层**：所有脚本捕获异常并 exit 0；没有 `strict`、没有能拒绝输入的阈值。

## 3. 验证方法（全部可复跑）

| 验证 | 命令 |
|---|---|
| 安装自检 < 1 s | `python3 tests/../scripts/precheck.py --json` |
| 形状矩阵（13 形状 / 29 断言） | `python3 tests/case_shape_matrix.py --json` |
| 行为自检（端到端 EX01/EX02 + 8 outcome + 布局 + 8 失败分支 + 确定性 + advisory） | `python3 scripts/self_test.py --json` |
| 资源守卫（~3× 示例） | `python3 scripts/resource_guard.py --json` |
| 包审计 + MANIFEST | `python3 tests/validate_package.py --json` |
| 题面行缺口矩阵 | `python3 tests/gap_matrix.py --json` |
| 全部一起 | `python3 tests/run_tests.py --json` |

示例数字全部由 `build_examples.py` 在临时目录渲染 synthetic 原图/成品并跑真实流水线后
**实测**写入 `examples/.../expected/metrics.json` 与 `changes.md`；`self_test.py` 在独立
临时目录复跑并逐字段比对。A/B 为同输入、公开权重的**示意**脚本，不是官方分数。
