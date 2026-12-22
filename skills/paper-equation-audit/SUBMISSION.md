# SUBMISSION — paper-equation-audit（论文公式解析、解释与校验）

## 好任务

论文里的公式承载了分式层级、上下标、希腊字母、单位与跨公式引用。把它们压成一行文本或一次性
粘贴 LaTeX，读者就无法判断「这个符号到底指什么」「这一步为什么成立」「代入数值后还对不对」。
这道题的真实价值在于：让 Agent 读实际论文材料后，交付**能回到原文定位、能被独立复算**的公式解析
结果，并且对缺失与不确定如实说明，而不是给出看起来完整、实则靠常识猜出来的答案。

## 好作品

一个**离线、纯标准库**的 Skill 包（`SKILL.md` + 12 个脚本 + 单一常量源 + 模板 + 合成示例 + 测试）。
它把「解析—解释—检查—如实报告」做成确定性流水线：

1. `parse`：把 MathML 公式节点（含 `source-formulas.xml` 的分式/上下标/来源 ID）解析成结构 IR，
   渲染 canonical LaTeX，并用「canonical LaTeX 再解析」做结构往返校验；来源写 `source_id`、`xpath`、行号、逐字 quote。
2. `symbols`：建立变量表。每个符号带 `basis`：`original_definition`（必须 quote 在源文件逐字命中，
   否则自动降级为 `context_inference` 并写 finding）、`common_sense_supplement`（必须带 note 标注）、
   或 `unresolved`（字段保持 `null` + uncertainty）。单位与量纲一致性同时核对。
3. `explain`：校验 `derivation-plan.json` 的每一步——必须有 operation 与 attributed basis；
   `verified_transform` 要求 from/to 表达式在固定采样网格上数值等价；`original_text` 要求 quote 命中；
   `assumption` 要求写明假设/近似/边界。同时输出带来源的结构化解释单元。
4. `check`：量纲/单位一致性（加减同量纲、等式两侧同量纲、指数与超越函数自变量无量纲）、
   代数恒等式、显式指标条件、带单位数值代入；每条判定都带 `{field, offending_value, limit}`。
5. `finalize`：按 `case.json` 的 `output_contract` 组装 `result.json`（含 `case_id`），并写人类可读 `result.md`；
   无法映射的必填字段保持 `null` + uncertainty + `status=partial`。

**适用条件**：输入为真实论文材料；公式可以是 MathML 节点、LaTeX 片段或保守的纯文本行；允许只聚焦
一个子场景。**异常处理**：解析失败、缺定义、缺单位、缺数值、缺公式表示、畸形 XML 一律写进
`findings`/`uncertainty` 与 `status`（`answered / partial / insufficient_evidence / unable_to_judge`），
所有脚本恒 exit 0，没有抛错式拒绝门。**输出契约**见 `OUTPUT_CONTRACT.md`，调用方式见 `SKILL.md`。

## 好效果

- **同输入 A/B（示意）**：`scripts/ab_harness.py` 在完全相同的合成输入上实测两臂——
  naive 无 Skill 基线（把 XML 标签剥成扁平文本、变量写占位符、无检查）与加载本 Skill 的流水线。
  实测（`examples/EX01/illustrative/ab.json`）：结构保真 0.167 → 1.0，可追溯定义 0 → 1.0，
  确定性检查覆盖 0 → 1.0，人工重建动作 10 → 0；按 实际效果 40 分权重归一化示意分数
  base ≈ 8.3 → skill ≈ 99.0（**脚本化示意，不是模型运行，也不是官方分数**；正式对照由平台生成）。
- **确定性自检**：`scripts/self_test.py` 248/248 通过（MathML/LaTeX/plain 解析、符号依据降级、
  量纲与代数检查、缺失分支、字节级 determinism、示例与 A/B）。
- **形态与稳定性**：`tests/case_shape_matrix.py` 78/78（17 种输入形态，含矩阵/根式/希腊字母/缺
  失分支/畸形 XML/空输入/不同 cwd）。重复运行 `result.json` 与 `result.md` 逐字节一致。
- **资源守卫**：`scripts/resource_guard.py` 以约 3× 示例规模实测（方程 3.0×、符号 3.8×，
  ~0.2 s、峰值 ~27 MiB，均远低于声明预算）。

## 诚实边界

组织方固定案例、白板对照、官方分数与跨模型运行由平台提供/生成，本包不包含也不猜测；
示例全部是作者自编合成并标注 `illustrative`。真实图像 OCR/PDF 版面解析不在离线脚本内，
需由平台工具完成并把文本写入 `/app/work` 后由本包检索。完整缺口表见包内 `ALIGNMENT.md`
与证据目录 `GAP_TABLE.md`。
