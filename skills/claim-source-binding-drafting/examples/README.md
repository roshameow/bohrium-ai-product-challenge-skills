# 示例目录（`examples/`）

**这里的 EX01、EX02 是作者自编的合成案例，不是组织方的固定案例，也不是任何官方答案。**
它们只用于演示本 Skill 的接口、形态与回归测试。

| 路径 | 作用 |
|---|---|
| `example-case/EX01/input.json` | 合成案例输入（IMRaD，土壤碳两季先导试验；4 份材料） |
| `example-case/EX01/materials/` | 合成研究记录（JSON + Markdown）、合成文献条目、章节提纲 |
| `example-case/EX01/expected/ledger.json` | golden 账本（回归基准，逐字节比对） |
| `example-case/EX01/illustrative/manuscript-skill.md` | 按本 Skill 规则写出的示意章节稿（回读 `clean`） |
| `example-case/EX01/illustrative/manuscript-baseline.md` | 同一输入、不应用规则的对照初稿（回读 `review`） |
| `example-case/EX01/illustrative/result-{skill,baseline}.json` | 两臂的结构化结果（**示意**，含实际回读计数） |
| `example-case/EX02/...` | 合成案例：材料只给摘要 + 分组表，`materials/methods.md` 声明但未提供 → 演示 `A1_material_absent` 分级弃权（`social_science` 模板） |

**示意输出的标注**：`illustrative/` 下每篇稿件首行都写明「示例：作者自编合成案例……非组织方案例答案；
正式交付时删除本行」；`result-*.json` 里的 severity/coverage 是真实回读计数，但对应的案例是合成材料，
**不是**任何官方评测结果。`ab-scores.json` 里的分数是示意值。

**不要把这些示例当成官方固定案例的答案**：组织方的 3 个固定案例由评测平台提供，
本包不预置、不猜测、也不声称它们的任何结果。

自编示例的复跑：

```bash
python3 scripts/build_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/EX01-ledger.json --json-only
python3 scripts/draft_check.py --draft examples/example-case/EX01/illustrative/manuscript-skill.md \
  --ledger /tmp/EX01-ledger.json --case examples/example-case/EX01/input.json
```
