# 好任务：为什么值得做

论文里的参数、仓库默认值和实际运行环境常常不一致，数字“看着接近”并不等于复现
成功。真正困难的是把一条结论拆开检查：这个参数是论文写的、代码默认的，还是自己
随手设的？这次运行的 Python、依赖和硬件是什么？实测指标和论文值是同一口径吗？
偏差落在事先约定的容差内吗？如果超了，是环境、数据、实现还是论文没写清楚？

本作品把范围收窄到**参数、代码与指标的核对与差异归因**：读取固定材料，抽取方法
参数并保留出处，实际运行题包内的候选数值方法，记录环境与版本，按事先声明的容差
比较指标，并区分“可解释偏差”和“缺少判断依据的偏差”。这不是复述论文，而是把
“为什么对得上/对不上”变成可复核的记录。

# 好作品：方案与用法

一个纯标准库的 Skill（Python 3.9+，无网络、无安装），按
`inspect -> prepare -> author -> run -> finalize -> validate` 运行：

- `scripts/numerics.py`：主引擎与 CLI。负责合同发现、材料盘点、`ast` 解析候选
  Python 函数、参数/容差/归因的证据解析、容差比较与裕度、容差敏感性重判、
  跨实现对照、收敛阶拟合、合同适配与报告生成。
- `scripts/run_probe.py`：在独立子进程中按路径导入候选代码、设置随机种子、调用
  声明的入口、用确定性 reducer 归约返回值、捕获 stdout/stderr 与异常，并输出
  JSON。候选代码需要 numpy/scipy 时可用；引擎自身不依赖它们。
- `/app/work/spec.json`：由 Agent 依据真实材料填写——每个参数带
  `source_kind` + 证据（path/pointer + locator + 原文摘录），单位不同时记录
  `reported_value/reported_unit/conversion`；每个指标带声明值、容差与证据；
  归因只在材料支持时填写；可选 `cross_checks`（跨实现对照）与 `sweeps`
  （步长收敛研究）。
- `/app/output/result.json`：严格保留题目 `output_contract` 的字段、类型与
  `case_id`；缺失的必填字段置空并记入 `uncertainty.completeness.gaps`，绝不编造，
也不因此把已产出的结果降级。
- `/app/output/material_provenance.json`：每个材料的声明元数据（版本/许可/仓库/
  commit/校验和/需申请）与观察事实（格式、字节数、sha256、PDF 页数与逐页首段、
  候选代码 import）合并在一条记录里；`result.json` 的 `dependencies` 字段给出
  声明依赖与实测环境的对齐结果。

**关键规则**：证据不解析的摘录 → 校验失败；候选没跑成 → `not_run`；没有声明值
→ `no_reference`；有声明值没容差 → `no_tolerance_declared`；超出容差且没有带
证据的归因 → `unexplained_deviation`，绝不写成“已解释”；单位变化没有换算说明
→ 告警；跨实现不一致 → `cross_method_disagreement`；观测收敛阶与论文声明不符
→ `convergence_order_mismatch`。

适用场景：题包给出论文/材料 + 候选数值方法 + 声明的指标与容差，要求核对参数来源、
实际环境与指标差异。不适用：运行原作者全量流水线、访问私有仓库或复现完整公开
基准（这些按题面明确保留为缺失）。

# 好效果：对比与证据

**与基础 Agent 的对照由平台用相同案例、相同条件运行并生成**，本作品不预置隐藏
测试或对照结果。本作品相对基础 Agent 的可验证增益在于把三件事强制成门禁：

1. **参数出处**：基础做法常直接采用仓库默认值或凭记忆填参数；本作品要求每个参数
   达到可解析的原文摘录，论文与代码冲突时保留双方并列。
2. **容差门禁**：基础做法常用“接近”下结论；本作品只有在事先声明的容差内才判
   `within_tolerance`。
3. **归因证据**：基础做法常给出看似合理的解释；本作品的归因只有“受控原因 + 证据
   可解析”才成立，否则保留为 `unexplained_deviation`。

包内自证（`tests/run_tests.py`，**182 项检查全部通过**；
`tests/case_shape_matrix.py`，**32 个案例形态全部通过**）：端到端合成案例（RK4 与
Heun 两个候选积分器）复现出多种判决——RK4 在 1e-7 相对容差内
（`within_tolerance`，裕度约 5.1）、Heun 超出但被“二阶方法”证据解释
（`explained_deviation`）、运行耗时不匹配且无归因证据
（`unexplained_deviation`）；跨实现对照在 1e-4 相对容差内一致
（`within_tolerance`）；步长收敛研究测得观测阶 4.00（RK4，声明 4）与 2.00
（Heun，声明 2），`matched_convention=inverse_param`。同时覆盖
`no_reference`、`no_tolerance_declared`、`not_measured`、`not_run`、超时、
路径逃逸拒绝、单位换算缺失告警、跨实现不一致、收敛阶不符、单点/超长扫描、
必填字段缺失记入完整性缺口等分支。合成案例明确标注为示例，不是正式案例结果，
也不冒充原作者代码或真实实验。

针对真实案例可能的契约形态，本版还覆盖：`properties` / `fields` 列表 /
仅 `required` 的 JSON Schema / `$ref`+`$defs` / 纯字段名列表五种输出契约，均可按
声明的字段名输出且不把 `$ref`、`$defs` 当字段；归因只需给出 `metric_id` 或
`method_id` 之一即可挂到比较上，不再因为省略另一侧而被误判为孤立归因；收敛研究
先看误差趋势，参数增大而误差增大的“发散”不会被当成 p 阶收敛，误差恒为零的精确点
报 `order_match: null` 而不是错报；缺失、矛盾、单位不一致、非收敛、多实现、无可运行
代码、超大/空/畸形材料与畸形 `case.json` 等形态均有矩阵用例。`result.json` 或
`substantive_result.json` 还带有按序的 `change_records` 决策日志。

本作品不宣称已知分数或排名；模型、运行时与官方对照由平台记录。作品本体、来源
规则、容差与归因规则、环境快照、reader 与 reducer 参考、材料阅读与版本/许可
规则以及测试均可被他人复用与复跑。

本版还针对题面“找得齐（代码/数据/参数/依赖/许可证定位到具体版本）”与“证据保留
页码/段落/字段/图表定位”补齐两件事：

1. **论文 PDF 按页阅读**。用纯标准库、有界的 PDF 阅读器逐页抽取文本（支持
   FlateDecode 内容流、对象流、字面量/十六进制字符串、Tj/TJ/Td 等文本算子），
   所以证据不必停留在未校验的 locator：摘录命中某一真实页时记 `level: exact`
   并写入页码（`page`/`pages`），未命中则保留已校验的 locator 并说明原因；加密、
   扫描或 CID 字体 PDF 仍退回 locator 并记录阅读错误，绝不编造内容。
2. **材料版本/许可/仓库/依赖随结果交付**。案例声明的 `version` / `license` /
   `url` / `commit` / 校验和 / `requires_application` 不再丢失，而是进入
   `materials`（材料清单行）、`sources`、`material_provenance.json` 与
   `material_provenance` 字段；案例声明的依赖会与环境快照、候选代码 `ast`
   解析出的 import 对齐，输出 `dependencies`（含 `satisfied` 判定与未声明 import）。
   缺失数据“需向作者申请”也作为显式登记保留。
