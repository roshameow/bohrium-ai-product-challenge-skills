# VALIDATION — 实际跑过的检查与数字

> 本文件的每个数字都由 `build_validation.py` 从 `evidence/*.json` 读出，没有手写值。
> 命令与原始输出都在 `evidence/` 下。

## 1. 结论表

| 门 | 结果 |
| --- | --- |
| `scripts/precheck.py`（安装 + 常量漂移） | **PASS**  43/43，51.2 ms（预算 1000 ms） |
| `scripts/self_test.py`（行为自检） | **159/159 PASS** |
| `tests/run_tests.py`（示例期望 + 不变量） | **66/66 PASS** |
| `tests/case_shape_matrix.py`（输入形态） | **10 形态 / 50 断言**，失败 0 |
| `tests/validate_package.py`（包体 + MANIFEST） | `package_valid: **PASS**`（31/31 检查） |
| `scripts/resource_guard.py`（3× 示例规模） | **PASS**：总 0.48 s（限 60.0）、单次最大 0.168 s（限 10.0）、峰值子进程 RSS 24.5 MiB（限 512.0）、确定性 True |
| `tests/gap_matrix.py`（题面逐行 vs base） | candidate **30/29 闭合 + 1 声明不适用 + 0 未闭合**；base（同族已发布作品）9/30 闭合 |
| `boer_preflight.py outputs`（平台预检模拟） | **PASS** |
| `playground trace validate` | `valid: **True**`（197 个可用事件） |
| `playground submit --dry-run` | **rc=0**（本包最近一次 dry-run；bundle 摘要与字节数见 `evidence/dry-run-receipt.json`。故意不在此表重复打印摘要：重写本文件本身会改变包摘要，主 Pi 应在最终提交前以冻结后的包再跑一次 dry-run） |

## 2. 包体

| 项 | 实测 | 限制 |
| --- | --- | --- |
| 文件数 | 48        | 50 |
| 合计字节 | 598215    | 2000000 |
| 最大单文件 | examples/example-case/EX01/illustrative/result-skill.json（102558 bytes） | 500000 |
| 符号链接 | 0 | 0 |
| `.jsonl/.ndjson/.sha256` | 0 | 0 |
| `__pycache__`/`.pyc` | 0 | 0 |
| 包 sha256（前 8 位） | 970519b7… | — |

> 自引用说明：`文件数` 与 `合计字节` 是**本文件写定后**当场实测的值（用等长占位符再回填，所以不受重写自身带来的偏移影响；单元格内数字后有padding 空格）。`MANIFEST.txt` 在最后生成时会再重算一遍全部哈希。判定性结论以 `package_valid: PASS` 与 `boer_preflight.py outputs` PASS 为准。

```
[precheck] PASS  43/43 checks  51.5 ms (budget 1000 ms)
```
```
outputs: files=48 bytes=597686 sha256=7d02b75856c65ba2
  PASS precheck simulation
```

## 3. 确定性

- 每个示例在同一进程内连续跑两次：`result.json` 规范化后逐字节一致（`self_test.py` 的 `engine:deterministic:*` 组）。
- 3× 示例规模下两次子进程运行的 `result_sha256` 一致（`resource_guard.py` 的 `deterministic_at_scale`）。
- 输出不含时钟、随机数或作者绝对路径（`_public_path` 只写公开 token）。
- 数值统一按 `max_decimal_places` 收口，抑制浮点噪声。

## 4. 使用增益（同输入两臂对照，示意）

| 维度（每示例均值） | arm A（不加载 Skill） | arm B（加载 Skill） |
| --- | --- | --- |
| 实际效果 | 3.46 / 53 | 35.47 / 53 |
| 使用增益 | 0.00 / 33 | 20.00 / 33 |
| 创新增益 | 0.00 / 20 | 11.67 / 20 |
| 可靠体验 | 0.00 / 13 | 10.00 / 13 |
| 生态贡献 | 0.00 / 13 | 10.00 / 13 |
| **合计（满分 100）** | **3.46** | **87.14** |

对比判据（12 条，逐条见 `scripts/ab_harness.py --json`）：conversion_factor_and_formula_recorded、dirty_numerics_coerced、interval_value_preserved、censored_value_not_a_point、missing_left_blank、duplicates_have_an_explainable_key、per_change_provenance_with_rule_id、unchanged_rows_carry_a_recomputable_proof、unmapped_fields_listed、graded_abstention_queue_present、severity_derived_from_a_published_matrix、evidence_locators_present

> 口径：**结构级**机械评分（字段/证据/判定键/溯源是否存在），不是官方平台评分，也不衡量官方案例上的科学正确性。

## 5. 本机单轮模型对照（辅助证据，不随包发布）

- 模型：本机 Pi provider `opencode-go-3` / `deepseek-v4.1-flash`（当期授权白名单）。
- 两臂 prompt 除“是否附上候选成果的公开判据摘要”外相同，各自隔离工作目录，单轮无工具。
- 原始输出：`evidence/ab/arm-A-output.raw.txt`（28052 字符）、`evidence/ab/arm-B-output.raw.txt`（16440 字符）；stderr 均为空。
- 耗时：`{"A": {"rc": 0, "seconds": 118.9, "stdout_chars": 28052}, "B": {"rc": null, "seconds": 200.0, "stdout_chars": 0, "note": "timeout"}, "B_attempt2": {"rc": 0, "seconds": 170.9, "stdout_chars": 16440}}`

**对照片段（A 与 B 的差异只在两处）**：{"A_baseline_no_skill": {"json_parsed": true, "keys": ["case_id", "cleaned_table", "cleaning_log", "duplicates", "evidence", "field_report", "issues", "manual_review", "notes", "provenance", "run_status", "scientific_conflicts", "severity_counts", "simplified_records", "status", "uncertainties", "unit_conversions", "unmapped_fields"], "required_covered": ["case_id", "cleaned_table"], "required_missing": [], "mentions_rule_ids": 0, "has_formula": true, "has_rule_id_field": true, "has_basis_field": false, "has_decision_key": false, "has_unchanged_proof": false, "names_unmapped_or_notmerged": true, "states_conflict_without_averaging": true, "indicates_nd_left_blank": true, "mentions_severity_ma

**诚实结论**：单轮同模型对照（两臂 prompt 除“是否附上候选成果的公开判据摘要”外相同，各自隔离工作目录、无工具）：两臂都能读出冲突与 ND 并留空，两臂都自造了 formula/rule_id 样式的字段名；**只有加载 Skill 的一臂**额外给出了 basis（依据三元组）与未变行证明，而两臂都没有引用 R01–R27 或 S1–S4。诚实结论：一个强模型在单轮里就能把“看起来像清洗”的 JSON 写出来，因此**使用增益不能靠 prompt 摘要证明**——真正的增益来自随包的确定性引擎、单一常量源、判定键与 result_check 回读（见包内两臂的机械对照与 self_test）。

口径限制：两臂是一次单轮生成（无工具、各自隔离工作目录）；输出被压缩到有限的键集合，因此不衡量官方案例上的科学正确性，也不代表平台评分。第一版 arm B prompt（12 个键）在 200 秒内未产出文本，第二次把键集合压到 6 个后完成（见 arm-times.json）。

> 协作模型原始输出只保留在 `evidence/ab/`，**不随包发布、不提交**；随包发布的是两个引擎臂。

## 6. 未完成 / 需要主 Pi 决策的事

- **正式提交与 GitHub 发布**：本轮按任务要求**未做**；由主 Pi 发布后再用未登录窗口回读链接，并重新导出覆盖最终包的轨迹。
- **轨迹时效**：`trace/trace.jsonl` 是本会话中途导出的真实轨迹（197 事件）；本会话之后仍会增长，主 Pi 应在最终提交前再导一次。
- **官方三案例不可见**：随包三个案例是作者自编合成夹具；官方评分只会在平台的固定案例上产生，本包不做任何预测。
- **`statement_minimum_fields` 的读法**：契约没声明但题面要求时补齐 13 个字段并公开声明（`contract_conformance.extended_fields` + `contract_mapping.json`）。若主 Pi认为应严格只给契约字段，删掉 `lit_engine.STATEMENT_MINIMUM` 即可（但题面自己的输出表会因此缺项）。

