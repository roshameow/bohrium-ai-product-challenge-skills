# figure-table-interpretation-ledger — 使用说明 / README

把「一张原图 + 全部原表」变成可复核的结构化解读结果。所有脚本**只读材料、恒 exit 0**、
没有任何拒答开关；弃权（`pending_recheck` / `unverifiable`）是**被计分的输出**。

## 1. 安装与依赖

| 项目 | 值 |
|---|---|
| 版本 | 1.0.0（policy `schema_version = figure-interpretation-policy/v1`） |
| 依赖 | **Python 3.9+ 标准库**（无 NumPy/SciPy/pandas/PIL）。macOS/Linux 均可 |
| 路径 | Skill 根目录即本目录；被平台加载到 `/skills/weekly-skill/` |
| 安装方式 | 无需安装：脚本用 `python3 -B` 直接运行（`-B` 避免生成 `__pycache__`） |
| 来源 | 本作品自研；阈值与枚举全部来自 `resources/figure-policy.json`（单一常量源） |
| 使用条件 | 输入是 `/input/case.json`、`task.md` 及其指名的图片/表格/图注文本 |

安装自检（< 1 秒，先跑它）：

```bash
python3 /skills/weekly-skill/scripts/precheck.py --json
```

## 2. 一次完整调用

```bash
mkdir -p /app/work /app/output

# ① 先落盘：无 spec 也会产出合法的契约形态 result.json（诚实缺口）
python3 /skills/weekly-skill/scripts/figure_ledger.py \
  --case /input/case.json --input-dir /input \
  --work /app/work --result /app/output/result.json

# ② 清点真实材料 + 核对 scope（图片 sha256、字面表格 id、未提供像素的图缺口）
python3 /skills/weekly-skill/scripts/material_probe.py \
  --input-dir /input --case /input/case.json --out /app/work/probe.json

# ③ Agent 从图中读出元素，写成 /app/work/spec.json（格式见 SKILL.md 与 resources/element-taxonomy.md）

# ④ ⑤ ⑥ 一条命令跑完复检 → 20 条检查 → 严重度/状态 → result.json
python3 /skills/weekly-skill/scripts/figure_ledger.py \
  --case /input/case.json --input-dir /input --spec /app/work/spec.json \
  --work /app/work --result /app/output/result.json

# ⑦ 回读结果本身
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --case /input/case.json --report /app/work/readback.json
```

`figure_ledger.py` 会在需要时自动调用 `material_probe` / `evidence_check` / `consistency_audit` /
`severity_grade`，也可以像上面那样分步单跑（便于定位问题）。

## 3. 输入输出

**输入**：`/input/case.json`（含 `case_id`、`output_contract`、`organizer_supplied_scope`）、`task.md`、
scope 指名的图片（`artifacts/*.png` 等）与 `material.json` / 图注文本 / 表格。
若存在 `environment/resources.yaml`，也一并读取。

**输出**：`/app/output/result.json`（保留契约的每个字段与 `case_id`）+ 同目录
`interpretation-notes.md`；工作产物在 `/app/work/`。

| 文件 | 内容 |
|---|---|
| `result.json` | 契约形态结果：`element_inventory` / `consistency_findings` / `consistency_checks` / `claim_chain` / `coverage` / `gaps` + `claims` + `uncertainties` + `evidence` + `changes` + `contract_conformance` |
| `interpretation-notes.md` | 人类可读的四段：元素清单表、20 条检查表、claim→evidence→implication 表、缺口与不确定 |
| `probe.json` | 材料登记表（path/kind/bytes/sha256/抽取质量/像素尺寸）、scope 保真核对、未提供图缺口 |
| `evidence.json` | 每条锚点的独立复检结果与层级 |
| `findings.json` | 20 条检查的状态与发现（含 `{field, offending_value, limit}`） |
| `grade.json` | 严重度计数、`finding_index`、覆盖度、解读判定、运行状态、缺口 |
| `readback.json` | `result_check.py` 的回读报告（`clean` / `review` + 问题清单） |

## 4. 关键方法（怎么做到可复核）

1. **保真来源核验**：对 scope 的每张图用实际字节重算 SHA-256 并与声明比对；每个字面表格 id 在真实
   JSON 里查找。没有这一步，「我们读的是真材料」就只是自述。
2. **证据锚定 + 独立复检**：文本锚点必须在所引文件里逐字命中（`verified`），否则 `misplaced`/`not_found`；
   栅格图锚点必须「图存在 + sha256 匹配 + 归一化包围盒有效」（`visual_anchored`）。
   未通过者只把**那一行**封顶为待复核，不阻塞运行。
3. **20 条确定性一致性检查**：单位与标签、10^k 量级、等差/等比刻度、轴方向、量程、误差线语义、
   面板字母、图例↔系列、n 求和、表内算术与百分比、双单位换算、比例尺换算、显著性证据、
   claim 定位、分类顺序、必做对象覆盖、sha256 保真、精度声明。
4. **推导式严重度**：`severity = severity_matrix[finding_type][criticality]`，5×2 全公开，
   `pending_recheck` 不参与索引与状态判定。
5. **四态语义 + 分级弃权**：`readable` / `inferred` / `unverifiable` / `conflict`；
   「材料未报告」用可执行的 `absence_check` 支撑。
6. **缺口与必做对象分列**：scope 内未解析（缺项，`partial`）与 scope 外未提供像素（缺口）分开，
   绝不构造未给像素的图。

## 5. 适用场景与不适用

**适用**：曲线/散点/柱状/箱线/动力学图读数，坐标轴与单位识别，对数轴判别，误差线与显著性语义，
比例尺换算，多子图与图注对应，字面表格提取与复算，双单位换算，像素读数并保留不确定性。

**不适用**：文献检索与综述、全文翻译与润色、代写结论、判定科学结论真假、重建未提供像素的图、
用领域标签补造数据、替作者重画或重测。

## 6. 限制

- 探针是关键字/正则法且限中英文；非常规措辞会让该行弃权（`coverage` 会下降，这是设计取舍）。
- 像素语义的复核边界：本包**不重读像素内容**，只核验图存在 + sha256 + 包围盒有效，并用算术/量程
  一致性交叉复核。灰度内容的 OCR 由宿主工具完成，质量须写进 `uncertainties`。
- 换算表 `unit_conversions` 未收录的单位对一律弃权，不判冲突。
- 20 条检查表中 `criticality` 的划分是公开且可争论的判断（「不满足就会动摇结论」= critical）。
- 官方固定案例、白板与平台评分由平台提供；本包不含也不冒充。

## 7. 失败处理与恢复

| 情形 | 处置 | 恢复 |
|---|---|---|
| 缺少 `/input/case.json` | `status=input_error`，仍产出契约形态空账本 | 修好输入路径后重跑 |
| 某必做图/表未解析 | 该对象 `missing_element`，`status=partial` | 补 `spec.json` 对应元素后重跑 |
| 图片 sha256 不一致 | C19 conflict + `uncertainties` | 核对 scope 声明或材料版本 |
| 契约字段无法映射 | 记进 `contract_conformance.missing`，`status=partial` | 在 `notes` 说明，勿编造字段 |
| 锚点未通过复检 | 该行封顶 `pending_recheck` | 修引文或改为 `unverifiable` + `absence_check` |
| 材料完全不可读 | `status=insufficient_evidence` | 记录抽取质量；用宿主 OCR 后重跑 |

**本包脚本从不因数据问题返回非零退出码**；`precheck` 的 `FAIL` 是安装诊断，不是拒答。

## 8. 复用（别人怎么直接用）

- **换图不换码**：把新图/新表放进 `--input-dir`，按 `resources/element-taxonomy.md` 写 `spec.json`
  即可复用全部 20 条检查与账本。
- **换领域**：阈值集中在 `resources/figure-policy.json`；改一处即全局生效，`precheck` 会报常量漂移。
- **题集与评分口径**：`examples/example-case/EX01…EX03`（合成示例）+ `scripts/ab_harness.py`
  的示意口径可作为新图的对照题集。
- **缺陷库**：`resources/defect-library.md` 按检查点列出高频缺陷与处置，可直接当训练/复核清单。

## 9. 自查

```bash
python3 scripts/precheck.py                 # 安装自检（< 1 s）
python3 tests/case_shape_matrix.py          # 10 种案例形态 × 行为
python3 scripts/self_test.py                # 全量行为套件
python3 scripts/resource_guard.py           # 约 3× 示例的资源守卫
python3 tests/validate_package.py           # 包审计 + MANIFEST 校验
python3 tests/gap_matrix.py                 # 题面每行的机检闭合表
python3 tests/run_tests.py                  # 以上入口汇总
```

`tests/validate_package.py --write-manifest` 可重生成 `MANIFEST.txt`。
`scripts/self_test.py` 会在临时目录里从随包示例输入重跑账本，并逐字节比对
`examples/example-case/*/expected/ledger.json` —— 这就是示例的可复现验证。
