---
name: paper-equation-audit
description: >-
  Parse, explain and check equations from real papers into a declared structural
  form: MathML / LaTeX / conservative plain-text equations become a canonical
  AST plus canonical LaTeX with source ids, xpaths and line locators; every
  symbol gets an attributed basis (original_definition with a verbatim-verified
  quote locator, context_inference, labelled common_sense_supplement, or
  unresolved), every derivation step is validated for operation, attributed
  basis and numeric equivalence, and dimensional/unit plus algebraic/numeric
  checks are recorded with {field, offending_value, limit}. Missing formulas,
  definitions, units, values or recomputable data are honest OUTPUTS
  (partial / insufficient_evidence / unable_to_judge with reasons and
  uncertainty), never fabrication, never zero-fill and never a refusal gate.
  Use for 公式解析、公式识别、MathML 解析、变量表、单位与量纲一致性、推导分步解释、
  数值代入复算、论文公式核对、Results 与公式一致性检查, paper equation parsing,
  MathML-to-LaTeX restoration, variable table with provenance, dimensional
  consistency check, derivation step verification, numeric substitution audit.
---

# paper-equation-audit（论文公式解析、解释与校验）

把「读论文里的公式」变成**可复核的确定性交付**：先把公式还原成声明的结构形式
（canonical AST + canonical LaTeX + 来源定位），再给每个符号一条**能指回原文的依据**，
再对可计算对象做**量纲/单位与代数一致性检查**，最后把解析不了、缺定义、缺单位、缺数值、
缺可复算数据的情况**如实写成结果的一部分**（不是拒绝、不是猜、不是填 0）。

决定本题分数的四件事，本 Skill 正好回答这四件：

1. **认得准** → MathML/LaTeX/plain 解析成结构 IR，公式往返（canonical LaTeX 再解析）结构一致；
   上下标、分式、括号层级、希腊字母、矩阵与单位都不丢、不合并（`scripts/eqcore.py`）。
2. **讲得清** → 变量表逐符号带 `basis`：`original_definition` 必须带**原文逐字命中的 quote 定位**，
   否则自动降级并记录 finding（`scripts/eq_symbols.py`）。
3. **推得顺** → `derivation-plan.json` 每步要求 operation + attributed basis；`verified_transform`
   必须有可采样验证的 from/to 表达式，`original_text` 必须 quote 命中，`assumption` 必须写明假设
   （`scripts/eq_explain.py`）。
4. **算得回** → 量纲/单位一致性（`scripts/eq_dimension.py`）与代数恒等式、显式指标条件、
   带单位的数值代入（`scripts/eq_algebra.py`）全部确定性复算，命中问题即写 finding。

## Indexed physical quantities

Check the identity of the full indexed quantity before raising its unit to a power. A bare base symbol is not a licence to fill gaps in a partially specified family. If only some indices have dimensions, leave an undeclared sibling unresolved and request its definition. Distinguish insufficient context from an actual dimensional contradiction.

## 评分维度对齐（与题面计分口径一一对应）

| 题面计分口径 | 本包对应的可实测证据 |
|---|---|
| **实际效果 40**：任务完成度/正确性/完整性/可核验性 | `result.json` 的 `equations[]`（AST+canonical LaTeX+locator）、`variables[]`（定义/单位/量纲/范围/basis）、`derivation.steps[]`、`checks{structure,dimension,algebraic,numeric_substitution,explicit_metrics}`；每个符号定义带 file/line/quote 且 quote 逐字校验（Y04/Y05） |
| **使用增益 25**：质量/效率/可验证性 | `scripts/ab_harness.py` 在同一输入上实测 base（naive 标签剥离）与 skill 两臂的 rubric 分与人工重建动作数，写入 `examples/EX01/illustrative/ab.json`（明确标注 illustrative，非模型运行、非官方分） |
| **创新增益 15**：新增能力/方法/证据 | 纯标准库 MathML→IR→LaTeX；`basis` 分类 + quote 逐字校验的降级阶梯；`{field, offending_value, limit}` 决策记录；单一常量源 `resources/equation-policy.json`；缺失分支的诚实状态机 |
| **可靠体验 10**：调用易用/稳定性/异常 | `SKILL.md` 触发与命令；`tests/case_shape_matrix.py` 覆盖 17 种版式/输入；重复运行 `result.json` 逐字节一致；模糊/截断/歧义/缺单位/代入无解均有 finding 或 uncertainty；所有入口恒 exit 0 |
| **生态贡献 10**：文档/复用/分享 | `README.md`、`METHOD.md`、`OUTPUT_CONTRACT.md`、`VALIDATION.md`、`resources/*.md`；可复用脚本/模板/示例/测试；方法可分享（合成案例标注 illustrative） |
| **GitHub 链接 5** | `GITHUB_URL.txt` 第一行指向本作品精确目录（预检校验） |

## 用途与适用对象

**触发（load this Skill when）**：题面给出真实论文的公式（MathML 公式节点、LaTeX 片段、
PDF/图片中的公式文本），要求**还原结构、解释变量、说明推导或核验结果**，并且关键结论需要
回到材料定位。允许只聚焦一个子场景（本包聚焦「结构还原 + 变量依据 + 量纲/代数核验」）。

**Does:**
- 读取 `/input/case.json`、`/input/task.md` 与 `artifacts/**`（含 `source-formulas.xml`、
  `publisher-source.xml`）的真实内容，**只按实际文件判断**，不按标签猜内容。
- 把 MathML 公式节点解析成 IR，保留 `source_id`、`xpath`、行号、逐字 quote；
  渲染 canonical LaTeX 并做往返结构校验。
- 公式编号（MathML 显示编号 `(1)` / LaTeX `\tag{1}`）作为独立的 `equation_number` 保留，
  canonical LaTeX 里回写成 `\tag{...}`，不丢也不并进正文。
- 证据定位除 file/line/xpath/quote 外，在材料确实带页码/图表标注时补充
  `page`/`paragraph`/`figure`/`table`；普通 markdown 不凭空生成页码。
- 建立变量表：名称、定义、单位、量纲、取值范围、`basis`、locator（quote 逐字命中才认 `original_definition`）。
- 校验 `derivation-plan.json` 的每一步（operation、basis、quote、from/to 数值等价），
  并核对声明的跨公式依赖 `depends_on`（无法解析到已解析公式/步骤时记 `R05`）。
- 做量纲/单位一致性、代数恒等式、显式指标条件与带单位的数值代入检查；
  代入检查同时给出逐子表达式的 `intermediate` 数值轨迹与已声明的 `validity_range`。
- 按 `case.json` 的 `output_contract` 组装 `result.json`（含 `case_id`），并写人类可读 `result.md`。
- 明确区分 `answered / partial / insufficient_evidence / unable_to_judge`，缺失项保持 null 并写
  `uncertainty[]`。

**明确不处理（does not）:** 内置 OCR 或 PDF 版面分析（模糊图像与 PDF 文本抽取由平台工具完成，
抽取结果需写到 `/app/work` 上下文文件供本包检索）；不内置符号 CAS（代数等价用固定采样网格数值验证）；
不替作者重做研究、不反推缺失公式、不把未知值填 0、不声称任何官方分数或白板结论。

## Runtime contract（按题面 Harbor 约定）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`、`/input/task.md` |
| 输入材料 | `artifacts/**`（MathML 的 `source-formulas.xml` / `publisher-source.xml` 等）、任何 `.md/.txt/.tex/.json/.xml` |
| 结构化声明（Agent 填） | `/app/work/symbol-notes.json`、`/app/work/derivation-plan.json`、`/app/work/substitutions.json`（见下模板） |
| Work artefacts | `/app/work/`（`inventory.json`、`parse.json`、`variables.json`、`derivation.json`、`checks.json`、`readback.json`） |
| 最终产物 | `/app/output/result.json`、`/app/output/result.md` |
| Mounted Skill | `/skills/weekly-skill/`（提交入口 = 提交包根 `SKILL.md`，本包根目录即 `outputs/`） |
| 提交包形态 | 纯文本 ≤50 个 UTF-8 文件、单文件 ≤500 KB、合计 ≤2,000,000 字节、无符号链接、无 `.jsonl`/`.ndjson`/`.sha256` |
| 依赖 | Python 3.9+ 标准库（无 NumPy/SciPy/PIL/第三方包、无网络） |
| Determinism | 同一输入同一路径重复运行，`result.json` 与 `result.md` 逐字节一致 |
| 资源 | 运行环境以 `environment/resources.yaml` 为准；本包不消耗模型请求 |

## 工作流（逐步命令，均在 `/skills/weekly-skill` 安装后可直接运行）

```bash
mkdir -p /app/work /app/output

# 1) 清点输入文件（只读实际文件，记录 sha256/字节）
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py inventory \
  --input /input --work /app/work

# 2) 解析公式 → 结构 IR + canonical LaTeX + 来源定位
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py parse \
  --input /input --work /app/work

# 3) Agent 读 /input/task.md 与材料（必要时用平台工具抽取 PDF/图片文本写入 /app/work/context/）
#    然后写 /app/work/symbol-notes.json 与 /app/work/derivation-plan.json（模板见下）

# 4) 变量表（逐字校验 quote，未命中自动降级并记录 finding）
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py symbols \
  --input /input --work /app/work

# 5) 推导/结构解释（每步 operation + attributed basis 校验）
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py explain \
  --input /input --work /app/work

# 6) 量纲/单位 + 代数/数值代入 + 显式指标检查
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py check \
  --input /input --work /app/work

# 7) 组装契约结果（result.json + result.md）
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py finalize \
  --input /input --work /app/work --output-dir /app/output

# 8) 回读校验（结构、决策字段、诚实性）
python3 -X utf8 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json

# 一步等价替代（同样的确定性结果）
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py run \
  --input /input --work /app/work --output-dir /app/output
```

所有脚本**恒 exit 0**：读不了/解析不了/缺值的情况写进 `findings`/`uncertainty` 与
`status`，而不是让整次运行失败。`status` 本身是输出：`answered`、`partial`、
`insufficient_evidence`、`unable_to_judge`。

## 结构化声明模板

`/app/work/symbol-notes.json`（只用你在材料里真的读到的信息；`original_definition` 必须给
`file`+`quote`，否则会被降级）：

```json
{
  "symbols": [
    {"name": "E_k", "definition": "kinetic energy", "unit": "J", "dimension": "M L^2 T^-2",
     "value_range": "E_k >= 0", "basis": "original_definition",
     "locator": {"file": "task.md", "line": 12, "quote": "The kinetic energy E_k is ..."}},
    {"name": "m", "definition": "mass", "unit": "kg", "dimension": "M",
     "basis": "context_inference", "inference_rule": "appears in a kinetic-energy law with v",
     "locator": {"file": "artifacts/publisher-source.xml", "line": 88, "quote": "..."}},
    {"name": "q", "definition": "beam charge", "basis": "common_sense_supplement",
     "note": "not defined in the supplied material; supplied as domain knowledge and labelled"}
  ]
}
```

`/app/work/derivation-plan.json`：

```json
{"steps": [
  {"step_id": "s1", "equation_id": "eq-002", "from": "(a+b)/2", "to": "a/2 + b/2",
   "operation": "distribute division over the sum", "rule": "distributive property",
   "assumption": "a and b are finite", "approximation": null, "boundary_condition": null,
   "basis": "verified_transform"},
  {"step_id": "s2", "operation": "start from the paper's stated relation", "basis": "original_text",
   "source_locator": {"file": "task.md", "line": 20, "quote": "verbatim sentence from the material"}}
]}
```

`/app/work/substitutions.json`（可选；带单位会按量纲换算，量纲不符记 A05）：

```json
{"m": {"value": 2.0, "unit": "kg"}, "v": {"value": 3.0, "unit": "m/s"}, "E_k": {"value": 9.0, "unit": "J"}}
```

## 输出契约 `result.json`

```json
{
  "schema": "paper-equation-audit/result-v1",
  "skill": {"name": "paper-equation-audit", "version": "1.0.0", "policy_digest": "..."},
  "case_id": "...",
  "status": "answered | partial | insufficient_evidence | unable_to_judge",
  "status_reason": "...",
  "summary": {"equations_parsed": 0, "parse_failures": 0, "symbols_total": 0,
              "unresolved_symbols": 0, "dimension_checks": {}, "algebraic_checks": {},
              "numeric_substitution_checks": {}, "explicit_metric_checks": {},
              "derivation_status": "...", "findings_total": 0, "uncertainty_total": 0},
  "contract": {"case_id": "...", "<原始 output_contract 字段>": "..."},
  "contract_meta": {"declared": true, "fields": 0, "mapped": 0, "unmapped": []},
  "equations": [{"equation_id": "eq-001", "source_id": "...", "origin_format": "mathml",
                 "equation_number": "1",
                 "locator": {"file": "...", "line": 0, "xpath": "...", "quote": "...",
                             "page": 2, "paragraph": 3, "figure": 2, "table": 1},
                 "canonical_latex": "...", "structure_digest": "...", "metrics": {},
                 "checks": {"roundtrip": {"verdict": "pass", "offending_value": null, "limit": "..."}},
                 "ast": {}}],
  "variables": [{"name": "...", "definition": null, "unit": null, "dimension": null,
                 "value_range": null, "basis": "unresolved", "verified": false,
                 "locator": {...}, "occurrences": 0, "equations": []}],
  "derivation": {"status": "steps_verified | partial | not_provided",
                 "reason": "...", "steps": [{"step_id": "...", "basis": "...",
                 "verdict": "pass|fail|skipped", "equivalence": {...}, "findings": []}],
                 "equation_explanations": [{"equation_id": "...", "explanation_units": []}]},
  "checks": {"structure": [], "dimension": [], "algebraic": [], "numeric_substitution": [], "explicit_metrics": []},
  "findings": [{"rule_id": "...", "category": "...", "severity": "...", "field": "...",
                "offending_value": "...", "limit": "...", "message": "..."}],
  "uncertainty": [{"id": "U-SYM-001", "field": "...", "reason": "...", "basis": "unresolved"}],
  "sources": [{"source_id": "...", "file": "...", "line": 0, "quote": "...", "kind": "..."}],
  "change_records": [{"step": "parse", "action": "...", "artifacts": ["work/parse.json"], "note": "..."}],
  "limitations": ["..."]
}
```

缺失对象的字段保持 **null** 并写 `uncertainty`；`unresolved` 符号不得带定义/单位/范围；跳过的代入
不得有 lhs/rhs 数值（`result_check.py` 会强制校验）。

## 检查与判定语义

| verdict | 含义 |
|---|---|
| `pass` | 在声明容差内成立（如恒等式在采样网格成立、两侧量纲一致） |
| `fail` | 明确不成立（常量算术矛盾、量纲不一致、代入不成立、声明变换不等价） |
| `skipped` | 证据不足或对象不可判定（例如缺定义、缺数值、方程是定律/定义而非恒等式）；必须带 `reason` |

| status | 含义 |
|---|---|
| `answered` | 声明对象全部解析、有依据、检查完成且无未决问题 |
| `partial` | 有可交付结果，但存在解析失败、定义未决、推导未验证或契约字段不可映射（在 `status_reason` 逐条列出） |
| `insufficient_evidence` | 材料明确缺少公式表示/可复算数据（如题面第三案例），只核对显式指标与条件 |
| `unable_to_judge` | 输入不可读或没有任何可用材料；不猜测、不填值 |

## 失败处理与例外

- 读不到输入文件 → `unable_to_judge` + `H05`（仍写出 `result.json`）。
- XML 畸形 → `P01`，`capabilities.input_errors` 记录，继续用其它真实材料。
- LaTeX 命令未知/括号不闭合/上下标歧义 → `P03`/`P02`/`P05`/`P06`，保留 opaque 节点不丢原文。
- 符号依据的 quote 在源文件中找不到 → `Y05`，basis 降级为 `context_inference`（不假装是原文定义）。
- 单位无法解析（如仿射温标 °C） → `Y02`/`A05`，跳过而非失败；缺单位 → `Y02` + uncertainty。
- 代入值缺失或量纲不符 → `A04`/`A05`，`skipped`，**绝不填 0**。
- 推导步骤缺 operation/依据或 from/to 不等价 → `R01`/`R02`，步骤 `fail`，整体 `derivation.status=partial`。
- `output_contract` 必填字段无法映射 → 值保持 null + `H03` + uncertainty + `status=partial`。
- 所有情况都**不**阻塞运行：脚本恒 exit 0，`advisory`。

## 限制（诚实列出）

- 纯标准库子集：MathML（mrow/mi/mn/mo/mfrac/msup/msub/msubsup/msqrt/mroot/mfenced/mtable/mtext/
  semantics/annotation）；LaTeX 常用子集；plain-text 启发式。未列元素记为 opaque 节点 + `P04`。
- 不做 OCR / PDF 版面分析；模糊图像与 PDF 文本抽取由平台工具完成，抽取结果写到 `/app/work` 后本包会检索。
  图像模糊、权限不足等只能声明为限制或由 Agent 在材料层处理。
- 代数等价用固定采样网格数值验证（无 CAS）；定律/定义型方程**不**被判为恒等式失败，而是 `skipped`；
  真正的等价性只在声明变换（推导步骤）和数值代入处判定。
- 量纲表覆盖常用 SI/派生单位与组合式（`m/s`、`J/(mol K)` 等）；仿射单位与非标准单位如实报错跳过。
- 不声称任何官方案例结果、白板对照或 benchmark 分数；示例全部为作者自编合成并标注 illustrative。

## 自查（其他 Agent/用户可独立复跑）

```bash
python3 -X utf8 /skills/weekly-skill/scripts/precheck.py            # 快速公共预检（<1 s 预算）
python3 -X utf8 /skills/weekly-skill/scripts/self_test.py           # 确定性自检（261 项）
python3 -X utf8 /skills/weekly-skill/tests/case_shape_matrix.py     # 17 种输入形态
python3 -X utf8 /skills/weekly-skill/scripts/resource_guard.py      # ~3× 示例资源守卫
python3 -X utf8 /skills/weekly-skill/tests/validate_package.py      # 包卫生 + MANIFEST
python3 -X utf8 /skills/weekly-skill/tests/gap_matrix.py            # 题面行对齐（base vs candidate）
python3 -X utf8 /skills/weekly-skill/scripts/ab_harness.py          # 同输入 A/B（示意）
```

`validate_package.py --write-manifest` 是**最后一次**改动包内文件后要运行的命令（重生成
`MANIFEST.txt`）。

## 公开常量总表（单一常量源：`resources/equation-policy.json`）

> 表中每个键值都与 `resources/equation-policy.json` 一致；`scripts/precheck.py` 内置镜像表逐项比对，
> 漂移即报告 FAIL（同时是 advisory，不阻断运行）。

| 键 | 值 | 说明 |
|---|---|---|
| `skill_name` | `paper-equation-audit` | 技能名（frontmatter name） |
| `skill_version` | `1.0.0` | 包版本 |
| `limits.max_ast_nodes_per_equation` | `2000` |  |
| `limits.max_equations_per_case` | `200` |  |
| `limits.max_symbols_per_case` | `500` |  |
| `limits.max_derivation_steps` | `100` |  |
| `limits.max_findings` | `200` |  |
| `limits.max_uncertainty` | `200` |  |
| `limits.max_input_files_scanned` | `200` |  |
| `limits.max_input_file_bytes` | `5000000` |  |
| `limits.max_text_scan_chars` | `400000` |  |
| `tolerances.numeric_abs_tol` | `1e-09` |  |
| `tolerances.numeric_rel_tol` | `1e-07` |  |
| `tolerances.algebraic_min_pass_ratio` | `1.0` |  |
| `tolerances.algebraic_min_defined_points` | `2` |  |
| `tolerances.numeric_substitution_rel_tol` | `1e-06` |  |
| `tolerances.explicit_metric_rel_tol` | `1e-09` |  |
| `tolerances.unit_rounding_decimals` | `9` |  |
| `sample_grid.seed` | `20261223` |  |
| `precheck.budget_ms` | `1000` |  |
| `precheck.max_package_files` | `50` |  |
| `precheck.max_package_bytes` | `2000000` |  |
| `precheck.max_file_bytes` | `500000` |  |
| `resource_guard.example_multiplier` | `3.0` |  |
| `resource_guard.min_measured_multiplier` | `2.5` |  |
| `resource_guard.max_measured_multiplier` | `4.5` |  |
| `resource_guard.budget_seconds` | `60.0` |  |
| `resource_guard.budget_peak_mib` | `512.0` |  |
| `statuses` | `["answered", "partial", "insufficient_evidence", "unable_to_judge"]` | 四种运行状态 |
| `verdicts` | `["pass", "fail", "skipped"]` | 三态判定 |
| `symbol_bases` | `["original_definition", "context_inference", "common_sense_supplement", "unresolved"]` | 符号依据分类 |
| `derivation_bases` | `["original_text", "verified_transform", "assumption", "unresolved"]` | 推导依据分类 |

## 资源清单

| 路径 | 用途 |
|---|---|
| `scripts/eqcore.py` | AST/IR、MathML/LaTeX/plain 解析、canonical LaTeX、结构签名与度量 |
| `scripts/eq_parse.py` | 输入清点、公式发现、能力/缺失分支判定、显式指标与条件抽取 |
| `scripts/eq_symbols.py` | 变量表、basis 分类、quote 逐字校验、单位/量纲解析 |
| `scripts/eq_dimension.py` | 单位表达式解析与量纲一致性检查 |
| `scripts/eq_algebra.py` | 代数恒等式、显式指标条件、带单位数值代入检查 |
| `scripts/eq_explain.py` | 推导步骤验证与带来源的结构化解释 |
| `scripts/eq_pipeline.py` | inventory/parse/symbols/explain/check/finalize/run 命令行 |
| `scripts/result_check.py` | `result.json` 回读校验 |
| `scripts/precheck.py` | 快速公共预检 + 常量镜像漂移检测 |
| `scripts/self_test.py` | 确定性自检（单元 + 端到端 + 示例 + A/B） |
| `scripts/resource_guard.py` | ~3× 示例资源守卫 |
| `scripts/ab_harness.py` | 同输入 A/B（示意，脚本化） |
| `tests/*.py` | 形状矩阵、包审计 + MANIFEST、题面行对齐 |
| `examples/*` | 作者自编合成示例（明确标注，非组织方案例） |
| `resources/*` | 单一常量源与方法/失败/依据规则说明 |
