# 缺陷类型库（可复用的审查案例与判定锚点）

本库把 27 条核心检查点与 36 条类型特有检查点最常见的**真实缺陷**写成可复用的条目：
`症状 → 判定（finding_type）→ 严重度锚点（由 severity_matrix 推导）→ 修改模板 → 复算检查`。
它是**分享推广**层面的沉淀物：他人可直接把它当审稿清单使用，也可以据此扩充自己的探针词表。

严重度一律由 `severity_matrix[finding_type][criticality]` 推导，本表只写"落在哪个格"。

## 一、研究设计（D1 / 方法设计面）

| # | 常见真实缺陷 | finding_type | 严重度 | 修改模板 | 复算/机检 |
|---|---|---|---|---|---|
| 1 | 设计类型与所答问题错配（横断面回答因果问题） | `error` | S1 | 把结论改为关联性表述，或改用能回答因果的设计 | D1.1-N1、T-CS.2-N1 |
| 2 | 无对照/比较组，或只与自身前后比较 | `error` | S1（D1.2 为 critical） | 补对照臂或改用单臂的合法用途（如可行性） | D1.2-P1 缺失 + N2 探针 |
| 3 | 未报告随机序列生成与分配隐藏 | `insufficient_evidence` | S2（T-RCT.1 critical） | 报告生成器、区组/分层与隐藏装置 | T-RCT.1-N1 |
| 4 | 开放标签却对主观结局不做盲法评估 | `norm_violation` | S2 | 说明为何无法盲法，并对主观结局加盲法评估 | T-RCT.2-N1、D1.3-N1 |
| 5 | 主要终点事后改变或事后设定 | `error` | S1（D1.4 critical） | 恢复协议中的主要终点，其余改为次要/探索性 | D1.4-N1 + 注册库对照 |
| 6 | 已知混杂未测量/未控制 | `error` | S1（D1.5 critical） | 补测混杂或做定量偏倚分析，并写明残余混杂方向 | D1.5-N1、T-COH.2-N1 |
| 7 | 处理组与对照组非同期（历史对照/自身对照） | `norm_violation` | S2 | 说明可比性，并用同期或可加权的对照复核 | D1.2-N1 |
| 8 | 不死时间偏倚（暴露窗口早于时间零点） | `error` | S1（T-COH.2 critical） | 统一时间零点，使用时依暴露 | T-COH.2-N1 |

## 二、变量定义（D2）

| # | 常见真实缺陷 | finding_type | 严重度 | 修改模板 | 复算/机检 |
|---|---|---|---|---|---|
| 9 | 暴露/干预无操作化定义（剂量、途径、时长缺） | `insufficient_evidence` | S2（D2.1 critical） | 给出可测量的定义：来源、工具、单位、时点、执行者 | D2.1-N1 |
| 10 | 结局未定义或只用替代终点却按临床语言叙述 | `norm_violation` | S2 | 按器械/指标/时点/判定规则定义；说明替代终点的意义 | D2.2-N1 |
| 11 | 逐步回归/单因素筛选后进模型 | `norm_violation` | S3 | 按先验（文献/DAG）固定协变量集 | D2.3-N1 |
| 12 | 切点在同一数据上最优化（ROC 选点后同数据报效应） | `error` | S2（D2.4 standard → S2） | 用协议/文献预设切点；在独立数据验证 | D2.4-N1 |
| 13 | 同一指标两种单位同时印刷而换算不符 | `error` | S2 | 统一单位或核对换算系数 | **N12** `unit_pair_rel_tolerance=0.10` |
| 14 | 缺失值处理未报告 | `insufficient_evidence` | S2（D2.5 critical） | 报缺失率、机制（MCAR/MAR/MNAR）、方法与敏感性分析 | D2.5-N1 |
| 15 | 变量类型与模型不匹配（连续变量按二分类进 logistic） | `insufficient_evidence` | S2 | 说明分类依据或改用匹配的模型族 | D2.5-P2 缺失 |

## 三、统计方法（D3 / 统计报告面）

| # | 常见真实缺陷 | finding_type | 严重度 | 修改模板 | 复算/机检 |
|---|---|---|---|---|---|
| 16 | 对聚类/重复测量数据使用假设独立的检验 | `error` | S1（D3.1 critical） | 给出分析单元，改用混合效应/GEE/聚类稳健方差 | D3.1-N1 |
| 17 | 用参数检验却未检验假设 | `insufficient_evidence` | S3（D3.2 standard） | 报告分布性质与已排除的替代方法 | D3.2-N1 |
| 18 | 多个比较/终点未做任何校正 | `norm_violation` | S2（D3.3 critical → S2） | 命名比较族与校正方法（Holm/Bonferroni/FDR），或说明单一主要对比 | D3.3-N1、**N09** `1−(1−α)^k` |
| 19 | 亚组结果当作结论而不报交互检验 | `norm_violation` | S3 | 标注探索性，报交互检验与检验次数 | D3.4-N1 |
| 20 | 模型选择与拟合诊断未报告 | `insufficient_evidence` | S3 | 报软件/版本、模型族、选择规则、拟合/诊断输出 | D3.5-N1 |
| 21 | 固定效应合并高异质性池 | `error` | S1（T-MA.1 critical） | 改随机效应并报 τ²/I²/Q | T-MA.1-N1 |
| 22 | 纳入研究未做偏倚风险就合并 | `error` | S1（T-SR.3 critical） | 用具名工具评估并让评估进入合成（GRADE 式） | T-SR.3-N1 |
| 23 | 诊断阈值在同一数据最优化 | `error` | S1（T-DA.3 critical） | 预设阈值，报完整 2×2 | T-DA.3-N1 |

## 四、样本量与检验效能（D4 / 论证链面）

| # | 常见真实缺陷 | finding_type | 严重度 | 修改模板 | 复算/机检 |
|---|---|---|---|---|---|
| 24 | 未报样本量/效能计算 | `insufficient_evidence` | S2（D4.1 critical → S2） | 给目标差值（含单位）、来源、SD、α、把握度、失访率与算术 | D4.1-N1 |
| 25 | 声明的 n 与声明的 α/把握度/效应量不自洽 | `error` | S1（D4.1 critical） | 用同一公式展示算术，或改声明 | **N08** ratio < 0.80 |
| 26 | 事后（post hoc）把握度当作设计输入 | `insufficient_evidence` | S2 | 只把事前设计输入写入样本量小节 | D4.2-N1 |
| 27 | 入组与分析的差数无去向说明 | `insufficient_evidence` | S2（D4.3 standard → S3） | 报 CONSORT/STROBE 式流程，逐项给排除理由 | D4.3-N1、**N10** 求和 |
| 28 | 用 `P > 0.05` 证明"无效应" | `error` | S3（D4.4 standard） | 报告区间能排除 / 不能排除的效应 | D4.4-N1 |
| 29 | `borderline significance` 当作趋势结论 | `error` | S3 | 按区间强度表述，不报"接近显著" | D4.4-N1 |

## 五、结果报告（D5 / 事实核验、引用支持、学术规范面）

| # | 常见真实缺陷 | finding_type | 严重度 | 修改模板 | 复算/机检 |
|---|---|---|---|---|---|
| 30 | 只报 P 值不报效应量与区间 | `insufficient_evidence` | S1（D5.1 critical） | 每个效应给点估计、尺度/单位与 95% 区间 | D5.1-N1 |
| 31 | 差值类区间不关于点估计对称 | `error` | S1（D5.1 critical） | 统一区间口径（差值 vs 比值尺度） | **N02** |
| 32 | 比值比区间在 log 尺度不居中 | `error` | S1（D5.1 critical） | 核对点估计与区间出处 | **N07** `ci_log_center_tolerance=0.02` |
| 33 | P 值与统计量/自由度不可复算 | `error` | S2（D5.2 standard） | 按自由度重算并给精确 P | **N05/N04/N06** |
| 34 | 只写 `P<0.05` 而不给精确值与统计量 | `norm_violation` | S3 | 给精确 P、检验统计量与 df | D5.2-N1 |
| 35 | 表格/图与正文的同一数字不一致 | `error` | S1（D5.3 critical） | 让所有数字同源并逐处一致 | 数值登记与 D5.3 |
| 36 | 百分比与 k/n 不一致 | `error` | S2（D5.4 standard） | 同一行百分比由同一组 k/n 计算并标分母 | **N01** `pct_tolerance_pp=0.55` |
| 37 | 明示合计与各部分之和不一致 | `error` | S2 | 核对分母或漏报类别 | **N11** |
| 38 | 未声明适用的报告规范 | `norm_violation` | S3 | 命名 CONSORT/STROBE/PRISMA/STARD/ARRIVE 并附条目级清单 | D5.5-N1 |
| 39 | 观测性设计写因果/指令性结论 | `error` | S1（D5.6 critical） | 按设计与区间强度改写；把因果表述移到设计局限之后 | D5.6-N1 |
| 40 | 结论外推到未测量的结局（如用 RMDQ 数据谈死亡率） | `error` | S1 | 删除未测量结局的表述 | D5.6-N1（扩展分支） |
| 41 | 引用不给被引文献的效应量/区间，无法核对 | `norm_violation` | S3 | 标明被引估计值与区间（含方向与量纲） | D5.7-N1 / agent_finding |
| 42 | 引用不支持所引论断 | `error` | S2（D5.7 standard） | 换成支撑该论断的具体结果，或改写论断 | D5.7-N1 |
| 43 | 缺伦理批准号/知情同意/利益冲突/数据可得性/资助 | `norm_violation` | S3 | 补齐声明项 | D5.8-N1 |
| 44 | 软件与版本未报告 | `insufficient_evidence` | S3 | 报软件与版本 | D5.8-P2 缺失 |

## 六、按设计剖面追加的类型特有缺陷

| 剖面 | 常见缺陷 | finding_type | 严重度 |
|---|---|---|---|
| randomized_trial | 未报分配隐藏；盲法未分角色；只报符合方案集 | 依次 `insufficient_evidence` / `insufficient_evidence` / `norm_violation` | S2 / S2 / S2 |
| cohort | 随访不完整；时间零点不一；结局仅自报且有差异失访 | `insufficient_evidence` / `error` / `norm_violation` | S2 / S1 / S3 |
| case_control | 对照来源未说明；回忆偏倚未处理；匹配变量未在分析中保留 | `insufficient_evidence` / `norm_violation` / `error` | S2 / S3 / S3 |
| cross_sectional | 抽样框/应答率未报；复杂抽样未加权；时点时序未声明 | `insufficient_evidence` / `norm_violation` / `error` | S2 / S3 / S1 |
| diagnostic_accuracy | 参照标准缺失；两试验非盲法；2×2 缺；阈值事后选取 | `error` / `insufficient_evidence` / `error` / `error` | S1 / S2 / S1 / S1 |
| systematic_review | 检索式不可复现；单人筛选；纳入研究未做偏倚评估 | `insufficient_evidence` / `norm_violation` / `error` | S2 / S2 / S1 |
| meta_analysis | 高异质性用固定效应；未评估发表偏倚；研究数与权重未给 | `error` / `insufficient_evidence` / `norm_violation` | S1 / S3 / S3 |
| qualitative | 饱和标准未说明；编码过程未描述；立场未反思 | `insufficient_evidence` / `insufficient_evidence` / `norm_violation` | S2 / S2 / S3 |
| preclinical_animal | 动物随机化/盲法未报；排除规则未报 | `insufficient_evidence` / `insufficient_evidence` | S2 / S3 |
| modelling_simulation | 参数无来源；未校准/未验证；步长未报 | `insufficient_evidence` / `insufficient_evidence` / `insufficient_evidence` | S2 / S2 / S3 |
| secondary_data | 数据版本/许可未报；变量定义未报；质量处理未报 | `insufficient_evidence` / `insufficient_evidence` / `insufficient_evidence` | S2 / S2 / S3 |
| case_report | 时间线不全；单例写成因果；知情同意缺失 | `insufficient_evidence` / `error` / `insufficient_evidence` | S2 / S1 / S2 |
| other | 设计未声明；无统计学小节 | `insufficient_evidence` / `insufficient_evidence` | S3 / S3 |

## 七、"可接受做法"清单（避免把它判成硬伤）

下列做法**不应**被判为缺陷；若判为 `error` 就是误判，应改为 `checked_pass` 或 `advisory`：

- 队列/横断面研究没有随机化与盲法 → `not_applicable`（A10），不是缺陷；
- 连续结局未做二分类（无切点） → 命中 `D2.4-P3`，判 `checked_pass`；
- 单中心、样本量有限但已在局限段落声明 → `checked_pass` 或 `advisory`；
- 亚组分析已明确标注探索性并报了交互检验 → `checked_pass`；
- 使用稳健方差估计而正态性检验不显著 → `checked_pass`（"无证据反对正态"，不是"数据正态"）；
- 为控制 I 类错误而预设单一主要对比 → `checked_pass`；
- 报 `P = 0.049` 而未写"显著"字样 → 不构成缺陷；
- 未给单位换算因为本来就是同一单位 → `checked_pass`。
