# 本地可复核的验证

在目录内按顺序执行 `python3 -B scripts/precheck.py`、`python3 -B scripts/self_test.py`、`python3 -B tests/run_tests.py`、`python3 -B tests/case_shape_matrix.py`、`python3 -B tests/validate_package.py`。这些命令为诊断工具，应读取报告而非只看退出码。`python3 -B selftest.py` 另对跨表身份、符号和单位做断言。

独立合成工业监测长表含 11 行。检查原始记录保留、目标量纲与数值、同条件等价值、相互矛盾值、条件负号、缺失条件、易混站点编号等 12 项，之前 5 项通过、现在 12 项通过。只验证该组数据和脚本行为，未测运行平台的模型对照。缺失条件和无法判断的单位仍需回查原文；保守拆行可能产生更多人工核对项。

示例 EX01 旧检查只按样本键查找并读取最后一个命中值，无法验证同一条件下的两条冲突观测。保持原始表不变，现以来源行号分别断言 E-001 为 12.5、E-005 为 120 mg/L，另保留冲突计数检查。
